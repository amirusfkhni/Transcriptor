"""Regenerate the README screenshots from the real UI.

    python scripts/screenshots.py

Works on any OS, even without a display (QT_QPA_PLATFORM=offscreen). Run it on Windows
to get the Segoe UI font the app uses there.
"""

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from transcriptor import config  # noqa: E402
from transcriptor.gui import queue as Q  # noqa: E402
from transcriptor.gui.app import create_app  # noqa: E402
from transcriptor.gui.main_window import MainWindow  # noqa: E402
from transcriptor.gui.theme import theme  # noqa: E402

FILES = ["Interview with Dr. Rahimi.mp3", "Lecture 03 - Signal Processing.mp4", "Team call 2026-09-30.m4a",
         "Podcast Episode 12.wav", "Meeting notes.mkv", "Voice memo.m4a"]


def build(app, mode: str) -> MainWindow:
    cfg = config.AppConfig(theme=mode, accent="#0067C0", formats=["txt", "srt"])
    theme.start(app, mode, cfg.accent)
    app.setFont(QFont(theme.font_family, 10))
    win = MainWindow(cfg)
    win.resize(1120, 740)
    win.move(40, 40)
    win.show()
    win.model.add_paths([Path("C:/Media") / n for n in FILES])
    items = win.model.items
    items[0].status, items[0].took, items[0].duration = Q.DONE, 133, 1260
    items[1].status, items[1].pct, items[1].duration = Q.RUNNING, 42, 3125
    items[4].status, items[4].note = Q.SKIPPED, "already has a transcript"
    win.running = items[1]
    win.model.refresh_all()
    win.queue.setCurrentIndex(win.model.index(2))
    win.file_label.setText(FILES[1])
    t = win.transcript
    t.add_meta(FILES[1])
    t.add_meta("English (99%)  ·  52m 05s")
    t.add_segment(12.4, "Welcome everyone to the third lecture of the series.")
    t.add_segment(16.8, "Today we will cover the basics of signal processing and how it applies to speech recognition.")
    t.add_segment(25.0, "سلام و وقت بخیر، امروز درباره پردازش سیگنال صحبت می‌کنیم.")
    t.add_segment(31.2, "Let's start with a simple example before we go further.")
    # Present the window as "running" without starting a real job.
    win.runner._thread = type("T", (), {"is_alive": lambda s: True})()
    win.run_btn.setProperty("variant", "danger")
    win.run_btn.setText("Stop")
    win.run_btn.set_icon_name("stop", "#FFFFFF")
    win.run_btn.style().unpolish(win.run_btn)
    win.run_btn.style().polish(win.run_btn)
    win.settings_panel.set_locked(True)
    win.queue.set_spinning(True)
    win.status_label.setText(f"Transcribing 2 of 6  ·  {FILES[1]}")
    win.stats_label.setText("26%   ·   about 6m 12s left")
    win.bar.setValue(260)
    return win


def pump(app, ms):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def snap(win, path: Path):
    win.grab().save(str(path))
    print("wrote", path.relative_to(ROOT))


def main():
    scratch = Path(tempfile.mkdtemp())
    config.config_dir = lambda: scratch                        # never touch the real settings
    os.environ["TRANSCRIPTOR_DATA_DIR"] = str(scratch)
    app = create_app([])
    out = ROOT / "docs"
    out.mkdir(exist_ok=True)
    for mode in ("light", "dark"):
        win = build(app, mode)
        pump(app, 700)
        snap(win, out / f"screenshot-{mode}.png")
        if mode == "dark":
            win.runner._thread = None
            win.settings_panel.set_locked(False)
            win.open_settings()
            pump(app, 700)
            snap(win, out / "screenshot-settings.png")
        win.runner._thread = None
        win.close()
    QApplication.quit()


if __name__ == "__main__":
    main()
