"""Odd files, full disks, damaged downloads and settings: what the engine makes of them."""

import errno
import hashlib
import io
import json
import threading
import time
import wave

import numpy as np
import pytest

from transcriptor import assistant, config, core, history, links, speakers


def _wav(path, channels, rate=16000):
    data = (np.stack(channels, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(len(channels))
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())
    return path


def _tone(seconds=2):
    return 0.3 * np.sin(2 * np.pi * 300 * np.arange(16000 * seconds) / 16000)


def _run(files, engine, stop=None, **settings):
    events = []
    core.run_batch(core.Settings(**settings), core.JobQueue(files), lambda k, **d: events.append((k, d)),
                   stop or threading.Event(), engine)
    return events


def _said(events, kind):
    return " ".join(d.get("text") or d.get("message") or "" for k, d in events if k == kind)


# -- sound ------------------------------------------------------------------------ #
def test_opposite_channels_do_not_cancel_out(tmp_path):
    t = _tone()
    assert np.abs(core.decode_audio(_wav(tmp_path / "x.wav", [t, -t]))).max() > 0.25
    assert np.abs(core.decode_audio(_wav(tmp_path / "s.wav", [t * 0, t * 0]))).max() == 0       # silence stays silence


def test_a_silent_first_track_is_passed_over(tmp_path):
    import av
    path = tmp_path / "screen.mkv"
    with av.open(str(path), "w") as c:
        streams = [c.add_stream("pcm_s16le", rate=16000, layout="mono") for _ in range(2)]
        for s, sound in zip(streams, (_tone() * 0, _tone()), strict=True):
            f = av.AudioFrame.from_ndarray((sound * 32767).astype(np.int16).reshape(1, -1), format="s16", layout="mono")
            f.sample_rate = 16000
            for p in s.encode(f) + s.encode(None):
                c.mux(p)
    report = {}
    assert np.abs(core.decode_audio(path, report=report)).max() > 0.25
    assert (report["track"], report["tracks"]) == (2, 2)


def test_unreadable_files_say_why(tmp_path):
    empty = tmp_path / "a.mp3"
    empty.write_bytes(b"")
    with pytest.raises(RuntimeError, match="0 bytes"):
        core.decode_audio(empty)
    with pytest.raises(RuntimeError, match="can't be found"):
        core.decode_audio(tmp_path / "gone.mp3")
    with pytest.raises(RuntimeError, match="nothing was recorded"):
        core.decode_audio(_wav(tmp_path / "header.wav", [np.zeros(0)]))


def test_reading_a_file_can_be_stopped(tmp_path):
    with pytest.raises(core.StopTranscription):
        core.decode_audio(_wav(tmp_path / "a.wav", [_tone()]), stopped=lambda: True)


def test_leftovers_of_a_mac_are_not_recordings(tmp_path):
    for name in ("._talk.mp3", "talk.mp4.part.mp4", "talk.mp3"):
        (tmp_path / name).write_bytes(b"x")
    assert [p.name for p in core.find_media_in([tmp_path])] == ["talk.mp3"]


# -- the batch -------------------------------------------------------------------- #
@pytest.mark.skipif(core.sys.platform == "win32", reason="Windows counts letters, not bytes")
def test_long_names_in_other_scripts_can_be_saved(tmp_path, fake_engine):
    media = tmp_path / ("سخن" * 41 + ".wav")                     # 250 bytes: no room for .timestamps.txt
    media.write_bytes(b"x")
    events = _run([media], fake_engine(), formats=("time", "txt"))
    assert "file_done" in [k for k, _ in events]
    assert [k for k, _ in _run([media], fake_engine(), formats=("time", "txt"))].count("file_skipped") == 1


def test_a_recording_without_speech_says_so(media_dir, fake_engine):
    eng = fake_engine()
    eng.segments = []
    assert "No speech" in _said(_run([media_dir / "a.mp3"], eng), "file_note")


def test_a_full_disk_and_a_closed_folder_are_explained(media_dir, fake_engine, monkeypatch):
    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(core.TranscriptWriter, "add", full)
    assert "disk is full" in _said(_run([media_dir / "a.mp3"], fake_engine()), "file_error")

    def closed(folder):
        raise PermissionError(errno.EACCES, "Permission denied", str(folder))
    monkeypatch.setattr(core, "_check_folder", closed)
    eng = fake_engine()
    assert "isn't allowed to save" in _said(_run([media_dir / "b.wav"], eng), "file_error")
    assert eng.seen == []                                        # before the work, not after it


def test_lack_of_memory_offers_a_smaller_model(media_dir, fake_engine):
    eng = fake_engine()

    def heavy(*a, **k):
        raise MemoryError("Unable to allocate 1.2 GiB")
    eng.transcribe = heavy
    said = _said(_run([media_dir / "a.mp3"], eng, model="large"), "file_error")
    assert "out of memory with the Large model" in said and "smaller model" in said


def test_a_held_progress_file_does_not_spoil_a_finished_transcript(media_dir, fake_engine, monkeypatch):
    unlink = core.Path.unlink

    def held(self, *a, **k):
        if ".resume" in self.name or ".partial" in self.name:
            raise PermissionError("in use")
        return unlink(self, *a, **k)
    monkeypatch.setattr(core.Path, "unlink", held)
    media = media_dir / "a.mp3"
    kinds = [k for k, _ in _run([media], fake_engine())]
    assert "file_done" in kinds and "file_error" not in kinds
    assert core.load_resume(media) is None                       # emptied: never continued from


def test_a_file_taken_off_the_list_while_it_is_read(media_dir, fake_engine):
    eng, jobs, events = fake_engine(), core.JobQueue([media_dir / "a.mp3", media_dir / "b.wav"]), []
    plain = eng.transcribe

    def slow(media, *a, **k):
        if media.name == "a.mp3":
            jobs.cancel(media)
            assert eng.stopped()
            raise core.StopTranscription
        return plain(media, *a, **k)
    eng.transcribe = slow
    core.run_batch(core.Settings(), jobs, lambda k, **d: events.append(k), threading.Event(), eng)
    assert "file_cancelled" in events and "file_done" in events


def test_another_recording_of_the_same_size_starts_afresh(tmp_path):
    media = tmp_path / "a.mp3"
    media.write_bytes(b"a" * 5000)
    w = core.TranscriptWriter(tmp_path / "a.txt", "txt", core.resume_path(media, None), media, 10.0)
    w.add(0.0, 2.0, "Hello")
    w.abort()
    assert core.read_resume(media)[0] == "ok"
    media.write_bytes(b"b" * 5000)
    assert core.read_resume(media)[0] == "stale"
    state = core.resume_path(media, None)                        # progress of 1.13 has no such mark
    head, rest = state.read_text(encoding="utf-8").split("\n", 1)
    old = {k: v for k, v in json.loads(head).items() if k != "mark"}
    state.write_text(json.dumps(old) + "\n" + rest, encoding="utf-8")
    assert core.read_resume(media)[0] == "ok"


def test_foreign_json_beside_a_recording_is_no_crash(tmp_path):
    for text in ('{"segments": ["a"]}', "[]", "null"):
        (tmp_path / "a.json").write_text(text)
        assert core.load_transcript([tmp_path / "a.json"]) is None
        assert core.load_review(tmp_path / "a.mp3", [tmp_path / "a.json"], tmp_path / "a.json") is None


# -- the graphics card ------------------------------------------------------------- #
def test_a_full_graphics_card_gets_a_smaller_kind_before_the_processor(monkeypatch):
    eng, tried = core.Engine(), []

    def create(path, device, compute, threads=0):
        tried.append(compute)
        if compute == "float16":
            raise RuntimeError(why)
        return object()
    monkeypatch.setattr(eng, "_gpu_present", lambda: True)
    monkeypatch.setattr(eng, "_create", create)
    monkeypatch.setattr(eng, "_probe", lambda model: None)
    why = "CUDA failed with error out of memory"
    eng._load_from("x", ("m",), "auto", 1)
    assert eng.device == "cuda/int8_float16"
    tried.clear()
    why = "Library cublas64_12.dll is not found"                 # it would be missing again
    eng._load_from("x", ("m",), "auto", 1)
    assert tried == ["float16", "int8"] and eng.device == "cpu/int8"


# -- downloads ---------------------------------------------------------------------- #
class _Reply(io.BytesIO):
    status, headers = 200, {}


def _refused(url, headers=None, timeout=0):
    from urllib.error import HTTPError
    raise HTTPError(url, 416, "Range Not Satisfiable", {}, None)


def test_a_complete_part_is_checked_before_it_is_used(tmp_path, monkeypatch):
    good, dest = b"g" * 1000, tmp_path / "model.bin"
    digest = hashlib.sha256(good).hexdigest()
    monkeypatch.setattr(core, "_open", _refused)
    for expected in (1000, None):
        (tmp_path / "model.bin.part").write_bytes(b"x" * 1000)
        with pytest.raises(core.IncompleteDownload):
            core._fetch("http://x/f", dest, lambda n: None, None, expected, digest)
        assert not dest.exists() and not (tmp_path / "model.bin.part").exists()
    (tmp_path / "model.bin.part").write_bytes(good)
    core._fetch("http://x/f", dest, lambda n: None, None, None, digest)
    assert dest.read_bytes() == good


def test_an_antivirus_holding_a_download_is_waited_for(tmp_path, monkeypatch):
    (tmp_path / "a").write_bytes(b"x")
    replace, tries = core.os.replace, []

    def held(src, dst):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError("in use")
        replace(src, dst)
    monkeypatch.setattr(core.os, "replace", held)
    monkeypatch.setattr(core.time, "sleep", lambda s: None)
    core._move(tmp_path / "a", tmp_path / "b")
    assert (tmp_path / "b").exists()


def test_speaker_models_ride_out_a_dropped_connection(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path))
    data, calls = b"m" * 5000, []
    monkeypatch.setattr(speakers, "EMBEDDING", ("https://x/e.onnx", "embedding.onnx", hashlib.sha256(data).hexdigest(), 5000))
    monkeypatch.setattr(speakers, "SEGMENTATION", speakers.EMBEDDING)

    def flaky(url, headers=None, timeout=0):
        calls.append(headers)
        if len(calls) == 1:
            r = _Reply(data[:2000])
            r.headers = {"Content-Length": "5000"}
            return r
        r = _Reply(data[2000:])
        r.status, r.headers = 206, {"Content-Range": "bytes 2000-4999/5000"}
        return r
    monkeypatch.setattr(core, "_open", flaky)
    speakers.ensure_models()
    assert (tmp_path / "speakers" / "embedding.onnx").read_bytes() == data and calls[1] == {"Range": "bytes=2000-"}


def test_stop_works_while_a_link_says_nothing(tmp_path, monkeypatch):
    import sys
    script = tmp_path / "hang.py"
    script.write_text("import time\ntime.sleep(30)\n")
    monkeypatch.setattr(links, "helper_command", lambda: [sys.executable, str(script)])
    cancel, t0 = threading.Event(), time.time()
    threading.Timer(0.3, cancel.set).start()
    with pytest.raises(core.DownloadCancelled):
        links.fetch_audio("https://example.com/v", tmp_path, None, cancel)
    assert time.time() - t0 < 10


def test_downloads_keep_the_computer_awake(monkeypatch):
    winfx = pytest.importorskip("transcriptor.gui.winfx")
    monkeypatch.setattr(winfx.sys, "platform", "win32")
    flags = []
    kernel = type("K", (), {"SetThreadExecutionState": staticmethod(flags.append)})
    monkeypatch.setattr(winfx.ctypes, "windll", type("W", (), {"kernel32": kernel}), raising=False)
    winfx.awake_while("download x", True)
    winfx.keep_awake(False)                                       # a run ends meanwhile
    assert flags[-1] & winfx._ES_SYSTEM_REQUIRED
    winfx.awake_while("download x", False)
    assert not flags[-1] & winfx._ES_SYSTEM_REQUIRED


# -- speakers apart ------------------------------------------------------------------- #
def test_speaker_labels_run_in_a_process_of_their_own_and_stop_at_once(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path))     # no models there: the helper says so
    with pytest.raises(RuntimeError):
        speakers.diarize_apart(np.zeros(16000, dtype=np.float32))
    with pytest.raises(core.StopTranscription):
        speakers.diarize_apart(np.zeros(16000, dtype=np.float32), cancel=lambda: True)


# -- settings and the Library ----------------------------------------------------------- #
def test_odd_settings_and_library_lines_are_survived(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    (tmp_path / "settings.json").write_text(json.dumps({"window": 5, "language": "zz", "font_size": 18, "saved_presets": {
        "a": {"model": [], "quality": {}, "formats": "x"}}}))
    cfg = config.AppConfig.load()
    assert (cfg.window, cfg.language, cfg.font_size) == (None, None, 18) and cfg.use_preset("a")
    (tmp_path / "history.jsonl").write_text('{"media": "a.mp3", "finished": "x", "outputs": null}\n{"media": 5}\n'
                                            '{"media": "b.mp3", "finished": 2}\n')
    assert [e.media for e in history.load()] == ["b.mp3", "a.mp3"] and history.load()[1].output_paths == []


def test_settings_held_for_a_moment_are_not_replaced_by_the_usual_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    (tmp_path / "settings.json").write_text('{"font_size": 20}')
    read, tries = config.Path.read_text, []

    def held(self, *a, **k):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError("in use")
        return read(self, *a, **k)
    monkeypatch.setattr(config.Path, "read_text", held)
    assert config.AppConfig.load().font_size == 20


def test_a_model_on_this_computer_is_asked_without_the_proxy(monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Hub(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"data": [{"id": "qwen"}]}')

        def log_message(self, *a):
            pass
    server = HTTPServer(("127.0.0.1", 0), Hub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")        # nothing answers there
    try:
        w = assistant.OpenAIWriter("ollama", model="qwen", address=f"http://127.0.0.1:{server.server_port}/v1")
        assert w.models() == ["qwen"]
    finally:
        server.shutdown()
        server.server_close()
