"""Recording: two sources mixed in step and always safe on disk, a crash recovered, You and Others,
marked moments, live text settling line by line, and the whole way through the window."""

import threading
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from transcriptor import core, live, recording
from transcriptor.recording import BLOCK, MIC, OTHERS, RATE, SYSTEM, YOU


class Source:
    """A fake sound device: *script* is one loudness per block; it repeats its last value."""

    def __init__(self, script, pace=0.002, dies_at=None):
        self.script, self.pace, self.dies_at, self.n = script, pace, dies_at, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def record(self, frames):
        time.sleep(self.pace)
        if self.dies_at is not None and self.n >= self.dies_at:
            self.dies_at = None
            raise OSError("device unplugged")
        level = self.script[min(self.n, len(self.script) - 1)]
        self.n += 1
        t = np.arange(frames) / RATE
        return (level * np.sin(2 * np.pi * 300 * t)).astype(np.float32).reshape(-1, 1).repeat(2, axis=1)


def opener(**sources):
    def fn(kind, device=""):
        s = sources[kind]
        if isinstance(s, Exception):
            raise s
        return s
    return fn


def until(ok, seconds=30):                  # GitHub's Macs are slow; a quick answer waits for nothing
    end = time.monotonic() + seconds
    while not ok() and time.monotonic() < end:
        time.sleep(0.005)
    assert ok()


def test_a_mac_microphone_is_asked_for_blocks_it_can_give(monkeypatch):
    asked = []

    class Microphone:
        id, most = "a", 512

        def recorder(self, samplerate, blocksize=None):
            asked.append(blocksize)
            if (blocksize or 480) > self.most:
                raise TypeError("blocksize must be between 14.0 and 512")
            return "open"
    mic = Microphone()
    monkeypatch.setattr(recording, "_soundcard", lambda: SimpleNamespace(all_microphones=lambda: [mic], default_microphone=lambda: mic))
    monkeypatch.setattr(recording.sys, "platform", "darwin")
    assert recording.open_source(recording.MIC) == "open" and asked == [512]
    mic.most = 480
    assert recording.open_source(recording.MIC, "a") == "open" and asked[-1] is None
    mic.most = 0
    with pytest.raises(OSError, match="blocksize"):
        recording.open_source(recording.MIC)


def test_two_sources_become_one_file_that_is_whole_at_every_moment(tmp_path, monkeypatch):
    monkeypatch.setattr(recording, "LATE", 1000)               # these sources run 50 times too fast: 10 ms is no delay
    rec = recording.Recorder(tmp_path / "call.m4a", "", True,
                             opener=opener(mic=Source([0.2] * 20 + [0.0]), system=Source([0.0] * 20 + [0.3])))
    rec.start()
    until(lambda: len(rec.loudness[MIC]) >= 40)
    with wave.open(str(rec.file)) as w:                       # still recording, already a complete WAV
        assert w.getnframes() >= 30 * BLOCK and w.getframerate() == RATE
    assert rec.mark() > 0
    file = rec.stop()
    assert len(rec.loudness[MIC]) == len(rec.loudness[SYSTEM]) == rec.frames // BLOCK
    seconds = rec.seconds
    out = recording.finish(file)
    assert out.name == "call.m4a" and not file.exists()
    assert abs(recording._length(out) - seconds) < 0.1 and len(core.decode_audio(out)) > (seconds - 0.2) * 16000
    active = recording.activity(rec.loudness)
    assert active[5] == str(YOU) and active[35] == str(OTHERS)


def test_an_unplugged_device_comes_back_and_the_time_stays_right(tmp_path):
    rec = recording.Recorder(tmp_path / "a.m4a", "headset", True,
                             opener=opener(mic=Source([0.2], dies_at=10), system=Source([0.1])))
    rec.start()
    until(lambda: "mic" in rec.problems)
    before = rec.frames
    until(lambda: rec.frames > before + 10 * BLOCK)            # the other source goes on meanwhile
    until(lambda: "mic" not in rec.problems)
    rec.stop()


def test_one_missing_source_is_no_reason_not_to_record(tmp_path):
    rec = recording.Recorder(tmp_path / "a.m4a", "", True, opener=opener(mic=OSError("no mic"), system=Source([0.1])))
    rec.start()
    assert "no mic" in rec.problems[MIC] and rec.running
    rec.stop()
    with pytest.raises(recording.RecordingError, match="no mic"):
        recording.Recorder(tmp_path / "b.m4a", "", opener=opener(mic=OSError("no mic"))).start()
    assert not (tmp_path / "b.m4a.recording.wav").exists()


def test_pause_leaves_nothing_in_the_file(tmp_path):
    rec = recording.Recorder(tmp_path / "a.m4a", "", opener=opener(mic=Source([0.2])))
    rec.start()
    until(lambda: rec.frames > 5 * BLOCK)
    rec.pause()
    time.sleep(0.1)
    held = rec.frames
    time.sleep(0.1)
    assert rec.frames == held
    rec.pause(False)
    until(lambda: rec.frames > held)
    rec.stop()


def test_a_recording_cut_off_by_a_crash_is_recovered(tmp_path):
    file = tmp_path / "lecture.m4a.recording.wav"
    with wave.open(str(file), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"\1\2" * RATE * 2)
    with open(file, "r+b") as f:                              # the power went before the header was updated
        f.seek(40)
        f.write((100).to_bytes(4, "little"))
        f.seek(0, 2)
        f.write(b"\1\2" * RATE + b"\1")
    assert recording.recover(tmp_path) == []                  # written just now: maybe still being recorded
    old = time.time() - 60
    import os
    os.utime(file, (old, old))
    out = recording.recover(tmp_path)
    assert [p.name for p in out] == ["lecture.m4a"] and abs(recording._length(out[0]) - 3.0) < 0.1
    assert not file.exists()


def test_the_sound_is_kept_when_it_cannot_be_made_smaller(tmp_path, monkeypatch):
    file = tmp_path / "x.m4a.recording.wav"
    file.write_bytes(b"RIFF")
    monkeypatch.setattr(recording, "_encode", lambda a, b: (_ for _ in ()).throw(OSError("disk full")))
    out = recording.finish(file)
    assert out.name == "x.wav" and out.read_bytes() == b"RIFF"


def test_the_sound_library_is_loaded_before_windows_sound_is_set_up(monkeypatch):
    """The library sets COM up while it loads and gives up if someone already did."""
    import builtins
    import ctypes
    import sys
    order, real = [], builtins.__import__

    def watched(name, *a, **k):
        if name == "soundcard":
            order.append("library")
            return SimpleNamespace()
        return real(name, *a, **k)
    ole32 = SimpleNamespace(CoInitializeEx=lambda *a: order.append("windows"))
    monkeypatch.setattr(builtins, "__import__", watched)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(ole32=ole32), raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    recording._soundcard()
    assert order == ["library", "windows"]


def finished(media, speakers=None):
    out = core.output_path(media, None, "txt")
    segs = [(0.0, 2.0, "Shall we begin?"), (2.0, 4.0, "Yes, go ahead."), (4.0, 6.0, "Great.")]
    out.write_text(core.render(segs, "txt"), encoding="utf-8")
    core.write_review(media, segs, None, speakers, {"file": media.name, "language": "en"}, [out])
    return out


def test_moments_and_who_spoke_reach_the_transcript(media_dir, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(media_dir / "data"))
    monkeypatch.setattr(core, "app_data_dir", lambda: media_dir / "data")
    media = media_dir / "a.mp3"
    out = finished(media)
    recording.save_notes(media, [2.5], str(YOU) * 20 + str(OTHERS) * 20 + str(YOU) * 20)
    assert recording.enrich(media, [out], "Me", "Them")
    found = core.load_review(media, [out])
    assert found.speakers == [YOU, OTHERS, YOU] and found.meta["moments"][0]["at"] == 2.5
    text = out.read_text(encoding="utf-8")
    assert "Me: Shall we begin?" in text and "Them: Yes, go ahead." in text
    assert not recording.enrich(media, [out])                 # once only


def test_voices_already_told_apart_keep_their_labels(media_dir, monkeypatch):
    monkeypatch.setattr(core, "app_data_dir", lambda: media_dir / "data")
    media = media_dir / "a.mp3"
    out = finished(media, [1, 2, 3])
    recording.save_notes(media, [], str(OTHERS) * 20 + str(YOU) * 20 + str(OTHERS) * 20)
    recording.enrich(media, [out], "Me", "Them")
    found = core.load_review(media, [out])
    assert found.speakers == [1, 2, 3] and found.meta["speaker_names"] == {"2": "Me"}


# --------------------------------------------------------------------------- #
# Live text
# --------------------------------------------------------------------------- #
class Hearing:
    """A stand-in for Whisper: every second louder than silence is a word, w0, w1, w2..."""
    on_gpu = False

    def __init__(self):
        self._model = self

    def load(self, *a, **k):
        pass

    def unload(self):
        pass

    def transcribe(self, audio, **options):
        self.options = options
        n = int(np.ceil(len(audio) / 16000 - 0.3))
        text = " ".join(f"w{i}" for i in range(n))
        seg = SimpleNamespace(start=0.0, end=len(audio) / 16000, text=text, no_speech_prob=0.0, avg_logprob=-0.1)
        return iter([seg] if text else []), SimpleNamespace(language="en", language_probability=0.99)


def spans(audio):
    loud = np.abs(audio[: len(audio) // 1600 * 1600]).reshape(-1, 1600).max(axis=1) > 0.01
    at = np.flatnonzero(loud)
    return [(at[0] / 10, (at[-1] + 1) / 10)] if len(at) else []


def tone(seconds, level=0.3):
    return (level * np.sin(np.arange(int(RATE * seconds)) / 20)).astype(np.float32)


def test_live_text_drafts_while_speaking_and_settles_at_a_pause():
    events = []
    text = live.LiveText(lambda k, **d: events.append((k, d)), engine=Hearing(), speech=spans)
    text.start()
    text.add(tone(0.0 + 3))
    until(lambda: any(k == "draft" and d["lines"] for k, d in events))
    assert not any(k == "line" for k, _ in events)
    text.add(np.zeros(RATE * 2, dtype=np.float32))
    until(lambda: any(k == "line" for k, _ in events))
    line = next(d for k, d in events if k == "line")
    assert line["start"] == pytest.approx(0.0, abs=0.3) and line["text"].startswith("w0 w1 w2")
    text.add(np.zeros(RATE * 3, dtype=np.float32))
    text.add(tone(2))
    text.add(np.zeros(RATE * 2, dtype=np.float32))
    until(lambda: sum(k == "line" for k, _ in events) == 2)
    second = [d for k, d in events if k == "line"][1]
    assert second["start"] == pytest.approx(8.0, abs=0.4)     # the silence between still counts as time
    text.stop(2)
    assert not text._thread.is_alive()


def test_live_text_trouble_never_reaches_the_recording():
    class Broken(Hearing):
        def load(self, *a, **k):
            raise OSError("no internet")
    events, done = [], threading.Event()
    text = live.LiveText(lambda k, **d: (events.append((k, d)), k == "failed" and done.set()), engine=Broken())
    text.start()
    assert done.wait(3) and events[-1][1]["message"] == "no internet"
    text.add(tone(1))


# --------------------------------------------------------------------------- #
# In the window
# --------------------------------------------------------------------------- #
def spin(ok, seconds=8):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + seconds
    while not ok() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    assert ok()


def test_recording_from_the_window(window, tmp_path, monkeypatch):
    window.recording.opener = opener(mic=Source([0.2]), system=Source([0.1]))
    monkeypatch.setattr(core, "app_data_dir", lambda: tmp_path / "data")
    started = []
    monkeypatch.setattr(window, "start", lambda: started.append(True))
    window.cfg.record_what = "call"
    window.begin_recording(tmp_path / "Lecture 4.m4a", live_text=False)
    spin(lambda: window.record_panel._timer.isActive())
    rec = window.recording.recorder
    assert rec.kinds == [MIC, SYSTEM] and window.record_panel.isVisibleTo(window)
    assert window.queue_card.isHidden() and window.foot.isHidden()      # only the text being said
    window.show_page(1)
    assert not window.queue_card.isHidden()                             # the Library stays within reach
    window.show_page(0)
    spin(lambda: rec.frames > 10 * BLOCK)
    window.record_panel.mark()
    window._on_live_text("draft", {"lines": [(0.0, "Good mor")]})
    window._on_live_text("draft", {"lines": [(0.0, "Good morning")]})
    assert [e for e in window.transcript._live if e[0] == "draft"] == [("draft", 0.0, "Good morning")]
    window._on_live_text("line", {"start": 0.0, "text": "Good morning."})
    assert window.transcript.plain().endswith("Good morning.")
    window.record_panel.toggle_pause()
    assert rec.paused and window.record_panel.title.text() == "Paused"
    window.stop_recording()
    spin(lambda: started)
    item = window.model.items[0]
    assert item.path.name == "Lecture 4.m4a" and item.path.exists() and window.record_btn.text() == "Record"
    assert recording._notes_path(item.path).exists()


def test_an_online_setting_never_uploads_a_recording_by_itself(window, media_dir, monkeypatch):
    started = []
    monkeypatch.setattr(window, "start", lambda: started.append(True))
    window.cfg.online, window.cfg.online_agreed = "openai", ["openai"]
    window._on_record_saved(media_dir / "a.mp3")
    assert not started and len(window.model.items) == 1


def test_no_microphone_is_explained(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    told = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: told.append(a[2]))
    window.recording.opener = opener(mic=OSError("nothing there"))
    window.begin_recording(tmp_path / "a.m4a", live_text=False)
    spin(lambda: told)
    assert "microphone" in told[0] and "nothing there" in told[0] and not window.recording.active


def test_closing_while_recording_keeps_it_for_next_time(tmp_path):
    from transcriptor.gui.record import RecordSession
    session = RecordSession(opener=opener(mic=Source([0.2])))
    session.start(Path(tmp_path / "a.m4a"), "", False)
    until(lambda: session.recorder and session.recorder.frames > 12 * BLOCK)
    session.abandon()
    file = tmp_path / "a.m4a.recording.wav"
    import os
    os.utime(file, (1, 1))
    assert [p.name for p in recording.recover(tmp_path)] == ["a.m4a"]


def test_the_dialog_remembers_the_choice(window, tmp_path, monkeypatch):
    from transcriptor.gui.record import RecordDialog
    monkeypatch.setattr(recording, "microphones", lambda: [("m1", "Desk mic"), ("m2", "Headset")])
    dlg = RecordDialog(window.cfg, window)
    spin(lambda: dlg.mic.count() == 3)
    dlg.what.set_value("call", emit=True)
    dlg.mic.setCurrentIndex(2)
    dlg.accept()
    assert window.cfg.record_what == "call" and window.cfg.record_mic == "m2"
    dlg.what.set_value("computer", emit=True)
    assert not dlg.mic_box.isVisibleTo(dlg)
    dlg.deleteLater()


def test_the_dialog_shows_that_you_are_heard(window, monkeypatch):
    from transcriptor.gui.record import RecordDialog
    monkeypatch.setattr(recording, "microphones", lambda: [("m1", "Desk mic"), ("m2", "Broken")])

    def opener(kind, device=""):
        if device == "m2":
            raise OSError("no such device")
        return Source([0.3])
    dlg = RecordDialog(window.cfg, window, opener=opener)
    dlg.show()
    spin(lambda: dlg.meter.level > 0.5)
    assert dlg.meter.level > 0.5 and "heard" in dlg.heard.text()
    dlg.mic.setCurrentIndex(2)
    spin(lambda: "Try another" in dlg.heard.text())
    assert "Try another" in dlg.heard.text()
    dlg.mic.setCurrentIndex(1)
    thread = dlg.listener._thread
    dlg.reject()
    assert not thread.is_alive()                 # it lets go of the microphone
    dlg.deleteLater()


class Hangs(Source):
    """A sound device that stops answering, without an error."""
    def __init__(self, after=3):
        super().__init__([0.1])
        self.after, self.gave = after, 0

    def record(self, n):
        self.gave += 1
        while self.gave > self.after:
            time.sleep(0.05)
        return super().record(n)


def test_a_device_that_hangs_is_noticed_and_opened_again(tmp_path, monkeypatch):
    monkeypatch.setattr(recording, "SILENT_DEVICE", 1.0)
    opens = []

    def open_it(kind, device):
        opens.append(kind)
        return Hangs() if len(opens) == 1 else Source([0.1])
    rec = recording.Recorder(tmp_path / "a.m4a", "", opener=open_it)
    rec.start()
    spin(lambda: len(opens) > 1 and rec.seconds > 1.0, 8)
    assert len(opens) == 2 and rec.seconds > 1.0 and not rec.problems
    rec.stop()


def test_a_slow_disk_loses_no_sound(tmp_path):
    rec = recording.Recorder(tmp_path / "a.m4a", "", True, opener=opener())
    for k in rec.kinds:
        rec._waiting[k].extend([np.zeros(recording.BLOCK, dtype=np.float32)] * 60)
    given = 0
    while rec._next_blocks():
        given += 1
    assert given == 60                                   # everything waited for its turn
    rec._waiting[MIC].extend([np.zeros(1)] * 60)
    rec._waiting[SYSTEM].extend([np.zeros(1)] * 5)
    rec._next_blocks()
    assert len(rec._waiting[MIC]) <= 5 + recording.LATE * 3       # one clock running ahead is still trimmed


def test_marks_survive_a_crash(tmp_path, monkeypatch):
    import json
    import os
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path / "data"))
    rec = recording.Recorder(tmp_path / "a.m4a", "", opener=opener(mic=Source([0.1])))
    rec.start()
    spin(lambda: rec.seconds > 1.0, 5)
    at = rec.mark()
    rec._stop.set()                                      # the app is gone: stop() never ran
    time.sleep(0.3)
    rec._out.close()
    os.utime(rec.file, (time.time() - 60,) * 2)
    (tmp_path / "a.m4a.recording.part").write_bytes(b"half")
    out = recording.recover(tmp_path)
    assert [p.name for p in out] == ["a.m4a"] and not list(tmp_path.glob("*.part"))
    assert json.loads(recording._notes_path(out[0]).read_text())["marks"] == [at]


def test_a_folder_that_cannot_be_written_to(tmp_path):
    (tmp_path / "file").write_text("x")
    with pytest.raises(recording.NoFileError):
        recording.Recorder(tmp_path / "file" / "a.m4a", "", opener=opener(mic=Source([0.1]))).start()


def test_a_recording_in_progress_is_not_a_file_to_transcribe(tmp_path):
    from transcriptor import core
    (tmp_path / "a.m4a.recording.wav").write_bytes(b"x")
    assert not core.find_media_files(tmp_path)
