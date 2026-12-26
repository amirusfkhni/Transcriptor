"""Output formats, several formats per run, engine options and model downloads."""

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from transcriptor import core

SEGS = [(0.0, 2.5, "Hello there."), (3.0, 61.25, "Second line.")]


def collect(events):
    return lambda kind, **d: events.append((kind, d))


def test_vtt_and_json_rendering():
    vtt = core.render(SEGS, "vtt")
    assert vtt.startswith("WEBVTT\n\n00:00:00.000 --> 00:00:02.500\nHello there.\n\n")
    assert "00:00:03.000 --> 00:01:01.250\nSecond line." in vtt
    assert core.render([], "vtt") == "WEBVTT\n"

    doc = json.loads(core.render(SEGS, "json", {"language": "en"}))
    assert doc["language"] == "en" and doc["text"] == "Hello there. Second line."
    assert doc["segments"][1] == {"start": 3.0, "end": 61.25, "text": "Second line."}


def test_several_formats_in_one_run(media_dir, fake_engine):
    media, events = media_dir / "a.mp3", []
    settings = core.Settings(formats=("srt", "txt", "json", "vtt"))
    core.run_batch(settings, core.JobQueue([media]), collect(events), threading.Event(), fake_engine())
    for fmt in ("srt", "txt", "json", "vtt"):
        assert core.output_path(media, None, fmt).exists(), fmt
    done = next(d for k, d in events if k == "file_done")
    assert done["path"].suffix == ".srt" and len(done["paths"]) == 4
    assert json.loads(core.output_path(media, None, "json").read_text(encoding="utf-8"))["file"] == "a.mp3"
    assert not list(media_dir.glob("*.partial.*")) and not list(media_dir.glob("*.resume.jsonl"))


def test_only_missing_formats_are_written(media_dir, fake_engine):
    media = media_dir / "a.mp3"
    core.output_path(media, None, "txt").write_text("keep me")
    events = []
    core.run_batch(core.Settings(formats=("txt", "srt")), core.JobQueue([media]), collect(events),
                   threading.Event(), fake_engine())
    assert core.output_path(media, None, "txt").read_text() == "keep me"
    assert core.output_path(media, None, "srt").exists()

    events = []
    core.run_batch(core.Settings(formats=("txt", "srt")), core.JobQueue([media]), collect(events),
                   threading.Event(), fake_engine())
    assert [k for k, _ in events if k == "file_skipped"]          # nothing left to make


def test_engine_options_reach_the_model(media_dir, fake_engine):
    eng = fake_engine()
    settings = core.Settings(quality="fast", prompt="Lucía, FFT", task="translate", device="cpu",
                             threads=6, models_dir=media_dir / "models")
    core.run_batch(settings, core.JobQueue([media_dir / "a.mp3"]), collect([]), threading.Event(), eng)
    assert eng.options == {"beam_size": 1, "prompt": "Lucía, FFT", "task": "translate", "words": True,
                           "guard": True}
    assert eng.load_options["device"] == "cpu" and eng.load_options["threads"] == 6
    assert eng.load_options["models_dir"] == media_dir / "models"


def test_settings_defaults():
    s = core.Settings()
    assert s.all_formats == ["txt"] and s.beam_size == 3 and s.model == "turbo" and s.guard
    assert core.Settings(task="translate").model == "large"          # Turbo can't translate
    assert core.Settings(task="translate", model="small").model == "small"
    assert not s.subtitles and core.Settings(formats=("txt", "vtt")).subtitles
    assert core.Settings(formats=("srt", "srt", "bogus")).all_formats == ["srt"]
    assert 4 <= core.auto_threads() <= 16


# --------------------------------------------------------------------------- #
# Model downloads
# --------------------------------------------------------------------------- #
class FakeHub(BaseHTTPRequestHandler):
    """Serves one model like huggingface.co does: a file listing and ranged downloads."""
    files = {"config.json": b"{}", "tokenizer.json": b"{}", "vocabulary.txt": b"a\nb",
             "model.bin": bytes(range(256)) * 4000, "README.md": b"not needed"}
    requests: list = []
    delay = 0.0
    drops = 0                 # cut the connection this many times part-way through model.bin
    corrupt = 0               # send model.bin with wrong bytes (right length) this many times
    bad_resume = 0            # answer a ranged request from the wrong position this many times

    def log_message(self, *a):
        pass

    def do_GET(self):
        FakeHub.requests.append((self.path, self.headers.get("Range")))
        if self.path.endswith("/tree/main"):
            import hashlib
            entries = []
            for n, b in self.files.items():
                entry = {"type": "file", "path": n, "size": len(b)}
                if n == "model.bin":                     # LFS files carry their SHA-256, like the hub
                    entry["lfs"] = {"oid": hashlib.sha256(b).hexdigest(), "size": len(b)}
                entries.append(entry)
            body = json.dumps(entries + [{"type": "directory", "path": "sub"}]).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)
            return
        name = self.path.rsplit("/", 1)[-1]
        data = self.files[name]
        start = int(self.headers["Range"].split("=")[1].rstrip("-")) if self.headers.get("Range") else 0
        if name == "model.bin" and FakeHub.corrupt > 0 and not start:
            FakeHub.corrupt -= 1
            data = bytes(len(data))                      # right length, wrong bytes
        if start and FakeHub.bad_resume > 0:             # claims a resume but starts elsewhere
            FakeHub.bad_resume -= 1
            self.send_response(206)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Range", f"bytes 0-{len(data) - 1}/{len(data)}")
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(data) - start))
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        self.end_headers()
        cut = None
        if name == "model.bin" and FakeHub.drops > 0:          # the Wi-Fi changes mid-download
            FakeHub.drops -= 1
            cut = start + (len(data) - start) // 3
        for i in range(start, len(data), 64 * 1024):
            time.sleep(self.delay)
            if cut is not None and i >= cut:
                self.wfile.flush()
                self.close_connection = True
                return
            self.wfile.write(data[i:i + 64 * 1024])


@pytest.fixture
def hub(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("HF_ENDPOINT", f"http://127.0.0.1:{server.server_port}")
    FakeHub.requests, FakeHub.delay, FakeHub.drops = [], 0.0, 0
    FakeHub.corrupt = FakeHub.bad_resume = 0
    yield FakeHub
    server.shutdown()


def test_download_model_reports_progress_and_is_idempotent(tmp_path, hub):
    seen = []
    path = core.download_model("tiny", tmp_path, progress=lambda d, t: seen.append((d, t)))
    assert path == tmp_path / "tiny" and core.is_downloaded("tiny", tmp_path)
    assert (path / "model.bin").read_bytes() == hub.files["model.bin"]
    assert not (path / "README.md").exists() and not list(path.glob("*.part"))
    total = sum(len(b) for n, b in hub.files.items() if n != "README.md")
    assert seen[-1] == (total, total)
    hub.requests.clear()
    core.download_model("tiny", tmp_path)                 # already there: nothing is fetched
    assert hub.requests == []
    core.delete_model("tiny", tmp_path)
    assert not core.is_downloaded("tiny", tmp_path)


def test_stopped_download_resumes_where_it_left_off(tmp_path, hub):
    hub.delay = 0.02
    stop = threading.Event()

    def progress(done, total):
        if done > 300_000:
            stop.set()

    with pytest.raises(core.DownloadCancelled):
        core.download_model("base", tmp_path, progress=progress, cancel=stop)
    part = tmp_path / "base" / "model.bin.part"
    assert part.exists() and 0 < part.stat().st_size < len(hub.files["model.bin"])
    assert not core.is_downloaded("base", tmp_path)

    hub.delay, hub.requests[:] = 0.0, []
    core.download_model("base", tmp_path)
    assert (tmp_path / "base" / "model.bin").read_bytes() == hub.files["model.bin"]
    ranged = [r for p, r in hub.requests if p.endswith("model.bin")]
    assert ranged and ranged[0].startswith("bytes=") and ranged[0] != "bytes=0-"


def test_download_errors_are_explained(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_ENDPOINT", "http://127.0.0.1:9")      # nothing listens there
    with pytest.raises(RuntimeError, match="internet connection"):
        core.download_model("small", tmp_path)


def test_stop_while_model_downloads_ends_the_run_quietly(media_dir, fake_engine):
    class Downloading(fake_engine):
        def load(self, name, **options):
            raise core.DownloadCancelled

    events = []
    core.run_batch(core.Settings(), core.JobQueue([media_dir / "a.mp3"]), collect(events),
                   threading.Event(), Downloading())
    assert "fatal" not in [k for k, _ in events]
    assert events[-1] == ("done", events[-1][1]) and events[-1][1]["stopped"]


def test_portable_and_data_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path))
    assert core.default_models_dir() == tmp_path / "models"
    monkeypatch.delenv("TRANSCRIPTOR_DATA_DIR")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Transcriptor.exe"))
    (tmp_path / "portable.txt").write_text("")
    assert core.app_data_dir() == tmp_path / "data"


def test_cli_takes_several_formats(media_dir, monkeypatch, fake_engine):
    from transcriptor import cli
    monkeypatch.setattr(core, "Engine", fake_engine)
    assert cli.main(["-f", "srt,vtt", "-f", "json", str(media_dir / "a.mp3"), "-q"]) == 0
    assert all(core.output_path(media_dir / "a.mp3", None, f).exists() for f in ("srt", "vtt", "json"))
    with pytest.raises(SystemExit):
        cli.main(["-f", "rtf", str(media_dir)])


def test_cli_lists_models(tmp_path, capsys):
    from transcriptor import cli
    assert cli.main(["--models", "--models-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert str(tmp_path) in out and "Turbo" in out and "1,620 MB" in out


# --------------------------------------------------------------------------- #
# Real audio decoding (faster-whisper's own decoder breaks on new PyAV)
# --------------------------------------------------------------------------- #
def _tone(path, rate=44100, secs=2.0, channels=2):
    import wave

    import numpy as np
    t = np.arange(int(rate * secs)) / rate
    mono = (0.3 * np.sin(2 * np.pi * 440 * t) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.repeat(mono, channels).tobytes())
    return path


def test_decode_audio_resamples_to_16k_mono(tmp_path):
    audio = core.decode_audio(_tone(tmp_path / "stereo 44k.wav"))
    assert audio.dtype.name == "float32" and audio.ndim == 1
    assert abs(len(audio) / core.SAMPLE_RATE - 2.0) < 0.05
    assert 0.25 < float(abs(audio).max()) < 0.35


def test_decode_audio_rejects_files_without_sound(tmp_path):
    bad = tmp_path / "broken.mp3"
    bad.write_bytes(b"definitely not audio")
    with pytest.raises(RuntimeError, match="Can't read this file"):
        core.decode_audio(bad)


def test_engine_hands_decoded_audio_to_the_model(tmp_path):
    import numpy as np
    seen = {}

    class Model:
        def transcribe(self, audio, **kw):
            seen["audio"], seen["kw"] = audio, kw
            return iter(()), None

    eng = core.Engine()
    eng._model = Model()
    eng.transcribe(_tone(tmp_path / "a.wav", rate=16000, channels=1), "en", False, start=1.0,
                   beam_size=3, prompt=" Lucía ", task="translate")
    assert isinstance(seen["audio"], np.ndarray) and len(seen["audio"]) == 32000
    assert seen["kw"] == {"language": "en", "beam_size": 3, "vad_filter": False, "task": "translate",
                          "clip_timestamps": [1.0], "initial_prompt": "Lucía", "word_timestamps": False}

    # With the guard each window is decoded afresh, so the prompt goes in as hotwords (every window).
    eng.transcribe(tmp_path / "a.wav", None, True, prompt="Lucía", words=True, guard=True)
    assert seen["kw"] == {"language": None, "beam_size": 5, "vad_filter": True, "task": "transcribe",
                          "word_timestamps": True, "condition_on_previous_text": False,
                          "hallucination_silence_threshold": 2.0, "hotwords": "Lucía"}


def test_installer_open_with_list_matches_the_app():
    import re
    from pathlib import Path
    iss = (Path(__file__).parent.parent / "installer" / "transcriptor.iss").read_text(encoding="utf-8")
    listed = {"." + e for e in re.findall(r'SupportedTypes"; ValueType: string; ValueName: "\.(\w+)"', iss)}
    assert listed == core.SUPPORTED_EXTENSIONS - {".alac"}       # ALAC lives in .m4a files


# --------------------------------------------------------------------------- #
# Dropped connections, damaged copies, models from earlier versions
# --------------------------------------------------------------------------- #
def test_a_dropped_connection_is_resumed_not_saved_as_complete(tmp_path, hub):
    """The reported bug: switching networks mid-download left a cut-off model.bin that
    looked finished ("File model.bin is incomplete")."""
    hub.drops = 2
    retries = []
    core.download_model("turbo", tmp_path, on_retry=lambda n, d, e: retries.append(n))
    assert (tmp_path / "turbo" / "model.bin").read_bytes() == hub.files["model.bin"]
    assert len(retries) == 2 and core.is_downloaded("turbo", tmp_path)
    ranged = [r for p, r in hub.requests if p.endswith("model.bin")]
    assert ranged[0] is None and all(r and r != "bytes=0-" for r in ranged[1:])   # resumed


def test_a_connection_that_keeps_dropping_gives_up_cleanly(tmp_path, hub):
    hub.drops = 99
    with pytest.raises(RuntimeError, match="internet connection"):
        core.download_model("turbo", tmp_path)
    folder = tmp_path / "turbo"
    assert not (folder / "model.bin").exists() and (folder / "model.bin.part").exists()
    assert not core.is_downloaded("turbo", tmp_path) and not core.model_on_disk("turbo", tmp_path)
    hub.drops = 0
    core.download_model("turbo", tmp_path)                       # next time it just continues
    assert core.is_downloaded("turbo", tmp_path)


def _damaged_copy(folder, hub):
    """What an interrupted download left on disk before this fix: no completion record."""
    folder.mkdir(parents=True)
    for name in ("config.json", "tokenizer.json", "vocabulary.txt"):
        (folder / name).write_bytes(hub.files[name])
    (folder / "model.bin").write_bytes(hub.files["model.bin"][:300_000])


def test_engine_repairs_a_cut_off_model(tmp_path, hub, monkeypatch):
    _damaged_copy(tmp_path / "turbo", hub)
    loads = []

    def create(path, device, compute, threads=0):
        data = (Path(path) / "model.bin").read_bytes()
        loads.append(len(data))
        if data != hub.files["model.bin"]:
            raise RuntimeError("File model.bin is incomplete: failed to read a buffer of size 1327 at position 233")
        return object()

    eng = core.Engine()
    monkeypatch.setattr(eng, "_gpu_present", lambda: False)
    monkeypatch.setattr(eng, "_create", create)
    eng.load("turbo", models_dir=tmp_path)
    assert loads == [300_000, len(hub.files["model.bin"])] and eng.device == "cpu/int8"
    assert core.is_downloaded("turbo", tmp_path)
    ranged = [r for p, r in hub.requests if p.endswith("model.bin")]
    assert ranged == ["bytes=300000-"]                           # only the missing part was fetched


def test_a_damaged_copy_of_the_right_size_is_fetched_again(tmp_path, hub):
    folder = tmp_path / "base"
    _damaged_copy(folder, hub)
    (folder / "model.bin").write_bytes(b"\0" * len(hub.files["model.bin"]))
    core.download_model("base", tmp_path, repair=True)
    assert (folder / "model.bin").read_bytes() == hub.files["model.bin"]


def test_an_older_complete_copy_still_works_offline(tmp_path, monkeypatch):
    folder = tmp_path / "small"
    folder.mkdir()
    for name in ("config.json", "model.bin", "tokenizer.json"):
        (folder / name).write_text("x")
    monkeypatch.setenv("HF_ENDPOINT", "http://127.0.0.1:9")     # offline
    assert core.model_on_disk("small", tmp_path)
    assert core.download_model("small", tmp_path) == folder


def _hf_cache_copy(cache, repo):
    snap = cache / ("models--" + repo.replace("/", "--")) / "snapshots" / "abc123"
    snap.mkdir(parents=True)
    for name in ("config.json", "model.bin", "tokenizer.json"):
        (snap / name).write_text("x")
    (snap.parent.parent / "refs").mkdir()
    (snap.parent.parent / "refs" / "main").write_text("abc123")
    return snap


def test_models_from_the_shared_hugging_face_cache_are_reused(tmp_path, monkeypatch):
    """Transcriptor 1.0 kept models in ~/.cache/huggingface/hub: don't download them again."""
    cache = tmp_path / "hf"
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    snap = _hf_cache_copy(cache, core.MODEL_FILES["medium"][0])
    models = tmp_path / "models"
    assert core.locate_model("medium", models) == snap and core.model_on_disk("medium", models)
    assert not core.model_on_disk("large", models)
    assert core.Engine._resolve("medium", models, None, None) == str(snap)   # no download
    core.delete_model("medium", models)
    assert not core.model_on_disk("medium", models) and not snap.exists()


def test_hf_cache_locations(monkeypatch, tmp_path):
    monkeypatch.setenv("HF_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("HF_HUB_CACHE", raising=False)
    monkeypatch.delenv("HUGGINGFACE_HUB_CACHE", raising=False)
    dirs = core.hf_cache_dirs()
    assert dirs[0] == tmp_path / "home" / "hub" and dirs[-1] == Path.home() / ".cache" / "huggingface" / "hub"


def test_a_damaged_copy_falls_back_to_a_good_shared_one(tmp_path, monkeypatch):
    cache = tmp_path / "hf"
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    monkeypatch.setenv("HF_ENDPOINT", "http://127.0.0.1:9")         # no download needed (or possible)
    good = _hf_cache_copy(cache, core.MODEL_FILES["turbo"][0])
    mine = tmp_path / "models" / "turbo"
    mine.mkdir(parents=True)
    for name in ("config.json", "model.bin", "tokenizer.json"):
        (mine / name).write_text("broken")
    used = []

    def create(path, device, compute, threads=0):
        used.append(Path(path))
        if Path(path) == mine:
            raise RuntimeError("File model.bin is incomplete: failed to read a buffer")
        return object()

    eng = core.Engine()
    monkeypatch.setattr(eng, "_gpu_present", lambda: False)
    monkeypatch.setattr(eng, "_create", create)
    eng.load("turbo", models_dir=tmp_path / "models")
    assert used == [mine, good]


def test_a_damaged_download_is_caught_by_its_checksum(tmp_path, hub):
    """Right length, wrong bytes: only the SHA-256 notices. Reported as
    "Variable 'decoder/embeddings/weight' has an invalid payload size"."""
    hub.corrupt = 1
    checks = []
    core.download_model("turbo", tmp_path, on_check=lambda: checks.append(1))
    assert (tmp_path / "turbo" / "model.bin").read_bytes() == hub.files["model.bin"]
    assert len(checks) == 2                              # the bad copy and the good one were checked
    import json as _json
    manifest = _json.loads((tmp_path / "turbo" / core.MANIFEST).read_text())
    assert len(manifest["sha256"]["model.bin"]) == 64


def test_a_resume_at_the_wrong_position_starts_the_file_again(tmp_path, hub):
    hub.drops, hub.bad_resume = 1, 1
    core.download_model("turbo", tmp_path)
    assert (tmp_path / "turbo" / "model.bin").read_bytes() == hub.files["model.bin"]


def test_engine_repairs_a_corrupt_model_of_the_right_size(tmp_path, hub, monkeypatch):
    folder = tmp_path / "turbo"
    _damaged_copy(folder, hub)
    (folder / "model.bin").write_bytes(b"\1" * len(hub.files["model.bin"]))     # same size, garbage
    loads = []

    def create(path, device, compute, threads=0):
        data = (Path(path) / "model.bin").read_bytes()
        loads.append(data == hub.files["model.bin"])
        if data != hub.files["model.bin"]:
            raise RuntimeError("Variable 'decoder/embeddings/weight' has an invalid payload size")
        return object()

    eng = core.Engine()
    monkeypatch.setattr(eng, "_gpu_present", lambda: False)
    monkeypatch.setattr(eng, "_create", create)
    eng.load("turbo", models_dir=tmp_path)
    assert loads == [False, True] and core.is_downloaded("turbo", tmp_path)


def test_a_good_copy_that_fails_for_another_reason_is_not_downloaded_again(tmp_path, hub, monkeypatch):
    core.download_model("base", tmp_path)
    hub.requests.clear()
    eng = core.Engine()
    monkeypatch.setattr(eng, "_gpu_present", lambda: False)

    def create(path, device, compute, threads=0):
        raise RuntimeError("failed to load model.bin: not enough memory")

    monkeypatch.setattr(eng, "_create", create)
    with pytest.raises(RuntimeError, match="not enough memory"):
        eng.load("base", models_dir=tmp_path)
    assert not [p for p, _ in hub.requests if p.endswith("model.bin")]     # checksum matched: kept


def test_gpu_library_errors_are_not_mistaken_for_a_damaged_model():
    exc = RuntimeError("Failed to load library cublas64_12.dll")
    assert core.looks_like_gpu_error(exc)
    assert core.looks_like_damaged_model(RuntimeError("Variable 'x' has an invalid payload size"))


def test_long_recordings_are_transcribed_in_parts(monkeypatch):
    """A 90-minute lecture made faster-whisper ask for 1.6 GB in one block: it now gets ten
    minutes at a time, cut where it is quiet, and the times still count from the start."""
    from dataclasses import dataclass

    import numpy as np

    @dataclass
    class Word:
        start: float
        end: float
        word: str

    @dataclass
    class Seg:
        start: float
        end: float
        text: str
        words: list

    @dataclass
    class Info:
        duration: float
        language: str
        language_probability: float

    calls = []

    class Model:
        def transcribe(self, audio, **kw):
            calls.append((len(audio), kw.get("language"), kw.get("clip_timestamps")))
            secs = len(audio) / core.SAMPLE_RATE
            return iter([Seg(1.0, 2.0, "Hi.", [Word(1.0, 2.0, " Hi.")])]), Info(secs, "it", 0.9)

    rate = core.SAMPLE_RATE
    audio = np.full(rate * 25 * 60, 0.3, dtype=np.float32)      # 25 minutes of steady sound
    audio[rate * 603: rate * 603 + rate // 2] = 0                  # a pause 3 s after the 10-minute mark
    monkeypatch.setattr(core, "decode_audio", lambda media, report=None, stopped=None: audio)
    eng = core.Engine()
    eng._model = Model()
    segments, info = eng.transcribe(core.Path("lecture.m4a"), None, False, words=True)
    got = list(segments)
    assert info.duration == pytest.approx(25 * 60) and info.language == "it"
    assert len(calls) == 2 and calls[1][1] == "it"                  # the first part's language is kept
    cut = calls[0][0] / rate
    assert 603 <= cut <= 603.5                                      # cut in the pause, not mid-word
    assert [s.start for s in got] == [1.0, pytest.approx(cut + 1.0)]
    assert got[1].words[0].start == pytest.approx(cut + 1.0)        # word times move too

    calls.clear()                                                   # resuming in the second part
    segments, _ = eng.transcribe(core.Path("lecture.m4a"), None, False, start=700.0)
    list(segments)
    assert len(calls) == 1 and calls[0][2] == [pytest.approx(700.0 - cut)]


def test_short_recordings_are_one_part():
    import numpy as np
    assert core.split_points(np.zeros(core.SAMPLE_RATE * 60 * 14, dtype=np.float32)) == [(0, core.SAMPLE_RATE * 840)]


def test_a_weak_connection_that_keeps_moving_never_gives_up(monkeypatch):
    monkeypatch.setattr(core, "RETRY_DELAYS", (0.0, 0.0))
    got = [0]

    def drops():
        got[0] += 5 << 20
        if got[0] < 60 << 20:
            raise core.IncompleteDownload("dropped")
        return "done"
    assert core._with_retries(drops, None, None, lambda: got[0]) == "done"
    tries = []

    def dead():
        tries.append(1)
        raise core.IncompleteDownload("dropped")
    with pytest.raises(core.IncompleteDownload):
        core._with_retries(dead, None, None, lambda: 0)
    assert len(tries) == 3


def test_a_download_that_cannot_fit_stops_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(core.shutil, "disk_usage", lambda p: type("U", (), {"free": 100 << 20})())
    with pytest.raises(OSError, match="No space"):
        core._need_space(tmp_path, 1 << 30)
