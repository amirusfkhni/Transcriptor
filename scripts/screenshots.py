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

from transcriptor import config, core, history  # noqa: E402
from transcriptor.gui import queue as Q  # noqa: E402
from transcriptor.gui.app import create_app  # noqa: E402
from transcriptor.gui.main_window import MainWindow  # noqa: E402
from transcriptor.gui.theme import theme  # noqa: E402

FILES = ["Interview - Sarah Collins.mp3", "Conférence - Histoire de l'art.mp4", "Riunione di team.m4a",
         "Podcast episodio 12.wav", "Weekly meeting.mkv", "Mémo vocal.m4a"]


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
    t.add_file(FILES[1])
    t.add_meta("French (98%)  ·  52m 05s")
    t.add_segment(12.4, "Bonjour à tous et bienvenue à cette troisième conférence.")
    t.add_segment(16.8, "Aujourd'hui, nous allons parler de la peinture impressionniste et de sa naissance à Paris.")
    t.add_segment(25.0, "Commençons par un tableau très célèbre : Impression, soleil levant.")
    t.add_segment(31.2, "Regardez bien la lumière sur l'eau.")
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


PAST = [  # (recording, hours ago, length, model, language, formats, saved as)
    ("Board meeting October.m4a", 2, 3720, "turbo", "en", ["txt", "srt"], None),
    ("Entrevista con Lucía.mp3", 5, 1260, "medium", "es", ["txt"], "Entrevista - Lucía"),
    ("Lezione 02 - Storia romana.mp4", 26, 3125, "turbo", "it", ["srt"], None),
    ("Appel client 0412.wav", 50, 1525, "small", "fr", ["txt", "json"], None),
    ("Podcast episode 11.wav", 24 * 9, 2710, "large", "en", ["txt", "vtt"], None),
]


SAMPLE = {"Entrevista con Lucía.mp3": (
    "Gracias por venir hoy, Lucía. Para empezar, ¿cómo llegaste a la fotografía?\n\n"
    "Pues empezó casi por casualidad. Mi abuelo tenía una cámara vieja en el desván "
    "y un verano decidí probarla.\n\n"
    "¿Y cuándo supiste que querías dedicarte a ello?\n\n"
    "Cuando vi mis primeras fotos reveladas. Eran terribles, pero me encantó el proceso.\n")}


def seed_history(folder: Path):
    """Fake entries from earlier runs, with real files so they don't show as missing."""
    now = time.time()
    for name, ago, length, model, lang, fmts, saved_as in PAST:
        media = folder / name
        media.write_bytes(b"")
        outs = [core.output_path(media, None, f, saved_as) for f in fmts]
        for o in outs:
            o.write_text(SAMPLE.get(name, ""), encoding="utf-8")
        history.add(history.Entry(media=str(media), outputs=[str(o) for o in outs], finished=now - ago * 3600,
                                  duration=length, model=model, language=lang, session="earlier"))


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
    media = scratch / "Media"
    media.mkdir()
    seed_history(media)
    app = create_app([])
    out = ROOT / "docs"
    out.mkdir(exist_ok=True)
    for mode in ("light", "dark"):
        win = build(app, mode)
        pump(app, 700)
        snap(win, out / f"screenshot-{mode}.png")
        if mode == "light":
            win.show_page(1)
            win.history.view.setCurrentIndex(win.history.model.index(2))
            pump(app, 300)
            snap(win, out / "screenshot-history.png")
            win.show_page(0)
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
