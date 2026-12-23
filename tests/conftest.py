import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")     # GUI tests need no display


class FakeEngine:
    """Stands in for the Whisper model: yields canned segments instantly."""

    def __init__(self, segments=None, duration=10.0, fail_on=()):
        self.segments = segments or [(0.0, 3.0, " Hello there. "), (3.5, 6.0, " This is a test. ")]
        self.duration = duration
        self.fail_on = set(fail_on)
        self.loaded = None
        self.seen = []
        self.device, self.gpu_note, self.on_gpu = "cpu/int8", "", False

    def load(self, name, **options):
        self.loaded = name
        self.load_options = options

    def use_cpu(self):
        self.on_gpu, self.device = False, "cpu/int8"

    def transcribe(self, media, language, vad, start=0.0, **options):
        self.seen.append(media.name)
        self.options = options
        self.starts = getattr(self, "starts", []) + [start]
        if media.name in self.fail_on:
            raise RuntimeError("boom")
        segs = [SimpleNamespace(start=seg[0], end=seg[1], text=seg[2], no_speech_prob=0.0, avg_logprob=-0.2,
                                words=[SimpleNamespace(start=a, end=b, word=w) for a, b, w in seg[3]]
                                if len(seg) > 3 else None)
                for seg in self.segments if seg[0] >= start]
        info = SimpleNamespace(duration=self.duration, language=language or "en", language_probability=0.99)
        return iter(segs), info


@pytest.fixture(autouse=True)
def fail_on_qt_callback_errors(monkeypatch):
    """PySide only prints exceptions raised inside Qt callbacks (paintEvent, signal slots):
    collect them and fail the test, so a crash in a paint method can't hide."""
    import sys
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: errors.append(exc))
    yield
    if errors:
        import traceback
        raise AssertionError("an error happened inside a Qt callback:\n"
                             + "".join(traceback.format_exception(*errors[0])))


@pytest.fixture(autouse=True)
def no_real_reports(monkeypatch):
    """Tests never deliver a problem report to the real inbox."""
    monkeypatch.setenv("TRANSCRIPTOR_REPORT_URL", "")


@pytest.fixture(autouse=True)
def no_real_update_checks(monkeypatch):
    """Tests never ask GitHub for the latest version (a test that wants it turns it back on)."""
    from transcriptor import updates
    monkeypatch.setattr(updates, "ENABLED", False)


@pytest.fixture(autouse=True)
def quick_retries(monkeypatch):
    """Network retries pause for seconds in the app; not in tests."""
    from transcriptor import core
    monkeypatch.setattr(core, "RETRY_DELAYS", (0.01, 0.01))


@pytest.fixture
def fake_engine():
    return FakeEngine


@pytest.fixture
def qapp():
    """The application object, as the app itself creates it."""
    pytest.importorskip("PySide6")
    from transcriptor.gui.app import create_app
    return create_app([])


@pytest.fixture
def window(tmp_path, monkeypatch):
    """A real MainWindow on Qt's offscreen platform, with settings redirected to a temp folder."""
    pytest.importorskip("PySide6")
    from transcriptor import config
    from transcriptor.gui.app import create_app
    from transcriptor.gui.main_window import MainWindow
    from transcriptor.gui.theme import theme
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    app = create_app([])
    theme.start(app, "light", "system")
    win = MainWindow(config.AppConfig())
    yield win
    win.runner._thread = None
    win.review.close()                     # unsaved corrections would ask before closing
    win.close()
    win.deleteLater()                      # or its theme connections pile up across tests
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


@pytest.fixture
def media_dir(tmp_path):
    for name in ("a.mp3", "b.wav", "c.mp4"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("not media")
    return tmp_path
