"""The graphics chip's helper, played by a small script: when it is right, wrong, slow, crashes or hangs."""

import struct
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from transcriptor import core, graphics

HELPER = '''
import struct, sys, time
import numpy as np
how, crash_at = {how!r}, {crash_at}
if sys.argv[1] == "--list":
    print("0\\tigpu\\t8000\\tIntel(R) UHD Graphics\\n1\\tgpu\\t4000\\tAMD Radeon(TM) RX 6400\\n2\\tother\\t1\\tSoftware")
    sys.exit(0)
assert sys.argv[1] == "--run" and sys.argv[2] == "1" and sys.argv[3].endswith("model.bin")
if how == "broken":
    sys.exit("this graphics chip can't do MUL_MAT")
if how == "stuck":
    time.sleep(60)
print("ready 4 50 8", flush=True)
n = 0
while head := sys.stdin.buffer.read(4):
    size, = struct.unpack("<I", head)
    x = np.frombuffer(sys.stdin.buffer.read(size * 4), np.float32).reshape(4, 100)
    n += 1
    if n > crash_at:
        if how == "crash":
            sys.exit("the driver crashed")
        if how == "hang":
            time.sleep(60)
    out = np.tile(x[:, ::2].T, 2).astype(np.float32)
    if how == "nonsense":
        out = np.random.default_rng(n).normal(size=out.shape).astype(np.float32)
    if how == "nan":
        out = out * np.nan
    if how == "slow":
        time.sleep(0.6)
    sys.stdout.buffer.write(struct.pack("<I", out.size) + out.tobytes())
    sys.stdout.buffer.flush()
'''


class Whisper:
    """Stands in for faster_whisper.WhisperModel: its encoder is what the fake chip also computes."""

    def __init__(self, pause=0.5):
        self.pause, self.calls = pause, 0

    def feature_extractor(self, sound):
        return np.random.default_rng(1).normal(size=(4, 120)).astype(np.float32)

    def encode(self, features):
        self.calls += 1
        time.sleep(self.pause)
        return np.tile(features.reshape(4, 100)[:, ::2].T, 2).astype(np.float32)[None]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "model.bin").write_bytes(b"model")
    kept = []

    def go(how="right", crash_at=2, **more):
        helper = tmp_path / "helper.py"
        helper.write_text(HELPER.format(how=how, crash_at=crash_at), encoding="utf-8")
        monkeypatch.setenv("TRANSCRIPTOR_GRAPHICS", str(helper))
        graphics.chip.cache_clear()
        engine, whisper = SimpleNamespace(device="cpu/int8", gpu_note=""), Whisper()
        kept.append(graphics.attach(engine, whisper, tmp_path, 4, **more))
        return engine, whisper, kept[-1]
    yield go
    for encoder in filter(None, kept):
        encoder.close()
    graphics.chip.cache_clear()


SOUND = np.random.default_rng(3).normal(size=(4, 100)).astype(np.float32)
RIGHT = np.tile(SOUND[:, ::2].T, 2)[None]


def test_the_chip_listens_and_the_processor_rests(setup):
    engine, whisper, encoder = setup()
    assert engine.device == "graphics/AMD Radeon RX 6400"           # the separate card, not the first or software one
    assert whisper.calls == 1                                         # the check itself asked the processor once
    out = whisper.encode(SOUND[None])
    assert np.allclose(np.array(out), RIGHT) and whisper.calls == 1
    whisper.encode(np.zeros((1, 400), np.float32))                    # a window of another shape: the processor's
    assert whisper.calls == 2 and engine.device.startswith("graphics/")


def test_the_processors_side_of_the_check_runs_once_for_each_model(setup):
    setup()
    _, whisper, encoder = setup()
    assert encoder is not None and whisper.calls == 0


@pytest.mark.parametrize("how, note", [
    ("nonsense", graphics.FAILED), ("nan", graphics.FAILED), ("broken", graphics.FAILED), ("slow", graphics.SLOWER)])
def test_a_chip_that_is_wrong_or_slow_is_not_used(setup, how, note):
    engine, whisper, encoder = setup(how)
    assert (engine.device, engine.gpu_note, encoder) == ("cpu/int8", note, None)
    assert np.allclose(whisper.encode(SOUND), RIGHT)


def test_no_program_means_no_chip(setup, monkeypatch):
    monkeypatch.setattr(graphics, "program", lambda: None)
    engine, _, encoder = setup()
    assert encoder is None and engine.gpu_note == graphics.MISSING


def test_a_crash_or_a_hang_halfway_costs_nothing(setup, monkeypatch):
    monkeypatch.setattr(graphics, "LEAST", 0.7)
    for how in ("crash", "hang"):
        engine, whisper, encoder = setup(how, crash_at=3)
        encoder.patience = 0.7
        assert np.allclose(np.array(whisper.encode(SOUND)), RIGHT) and engine.device.startswith("graphics/")
        calls, began = whisper.calls, time.monotonic()
        assert np.allclose(whisper.encode(SOUND), RIGHT)              # this very window, from the processor
        assert whisper.calls == calls + 1 and time.monotonic() - began < 10
        assert (engine.device, engine.gpu_note) == ("cpu/int8", graphics.FAILED)
        assert encoder._process.poll() is not None                    # nothing left running
        whisper.encode(SOUND)
        assert whisper.calls == calls + 2


def test_stop_while_the_chip_is_starting(setup):
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    began = time.monotonic()
    with pytest.raises(core.StopTranscription):
        setup("stuck", cancel=stop)
    assert time.monotonic() - began < 8


def test_an_old_stop_does_not_stop_the_next_file(setup):
    stop = threading.Event()
    engine, whisper, _ = setup(cancel=stop)
    stop.set()                                                        # that run was stopped; the model stays loaded
    assert np.allclose(np.array(whisper.encode(SOUND)), RIGHT) and engine.device.startswith("graphics/")


def test_the_engine_uses_the_chip_only_when_asked(monkeypatch, tmp_path):
    asked, closed = [], []
    monkeypatch.setattr(core.Engine, "_resolve", staticmethod(lambda *a, **k: str(tmp_path)))
    monkeypatch.setattr(core.Engine, "_gpu_present", staticmethod(lambda: False))
    monkeypatch.setattr(core.Engine, "_create", staticmethod(lambda *a: SimpleNamespace()))
    monkeypatch.setattr(graphics, "attach", lambda engine, *a: asked.append(a) or SimpleNamespace(
        close=lambda: closed.append(1)))
    engine = core.Engine()
    for device in ("auto", "cpu", "cuda"):
        engine.load("tiny", device)
    assert not asked
    engine.load("tiny", "graphics")
    assert len(asked) == 1 and not closed
    engine.unload()
    assert closed == [1]


def test_giving_up_is_said_once_in_the_middle_of_the_file(media_dir, fake_engine):
    engine, events = fake_engine(), []
    engine.device = "graphics/Iris"
    listen = engine.transcribe

    def transcribe(*args, **options):
        segments, info = listen(*args, **options)

        def heard():
            for i, segment in enumerate(segments):
                if i == 1:
                    engine.device, engine.gpu_note = "cpu/int8", graphics.FAILED
                yield segment
        return heard(), info
    engine.transcribe = transcribe
    files = sorted(media_dir.glob("*.mp3"))[:2]
    core.run_batch(core.Settings(device="graphics"), core.JobQueue(files), lambda k, **d: events.append((k, d)),
                   threading.Event(), engine)
    said = [(d["device"], d["note"]) for k, d in events if k == "device"]
    assert said == [("graphics/Iris", ""), ("cpu/int8", graphics.FAILED)]
    assert sum(k == "file_done" for k, _ in events) == len(files)


def test_settings_offer_the_chip_only_when_there_is_one(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from transcriptor.config import AppConfig
    from transcriptor.gui.settings_panel import SettingsPanel
    app = QApplication.instance() or QApplication(sys.argv)
    monkeypatch.setattr(core, "gpu_available", lambda: False)
    panel = SettingsPanel(AppConfig())
    panel.load(panel.cfg)
    assert panel.cfg.device == "auto" and panel.device.findData("graphics") < 0
    panel._show_chip(None)
    assert panel.device.findData("graphics") < 0
    panel._show_chip(graphics.Chip("0", "igpu", "Iris Xe"))
    assert panel.device.findData("graphics") > 0 and panel.cfg.device == "auto"     # offered, never chosen for you
    panel.device.setCurrentIndex(panel.device.findData("graphics"))
    assert panel.cfg.device == "graphics"
    panel.show()
    app.processEvents()
    assert "Iris Xe" in panel.device_hint.text()
    again = SettingsPanel(AppConfig())
    again.load(AppConfig(device="graphics"))                         # kept, before the chip has been looked for
    assert again.device.currentData() == "graphics"
    panel.close()
    again.close()


def test_the_protocol_sizes_match_the_program():
    """The helper's source and this module must agree on the messages."""
    source = (graphics.Path(__file__).parents[1] / "installer/graphics/encoder.cpp").read_text(encoding="utf-8")
    assert 'printf("ready %d %d %d\\n"' in source and "uint32_t count" in source and struct.calcsize("<I") == 4
