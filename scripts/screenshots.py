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
    win._arrange()
    return win


PAST = [  # (recording, hours ago, length, model, language, formats, saved as)
    ("Board meeting October.m4a", 2, 3720, "turbo", "en", ["txt", "srt"], None),
    ("Entrevista con Lucía.mp3", 5, 1260, "medium", "es", ["txt"], "Entrevista - Lucía"),
    ("Lezione 02 - Storia romana.mp4", 26, 3125, "turbo", "it", ["srt"], None),
    ("Appel client 0412.wav", 50, 1525, "small", "fr", ["txt", "json"], None),
    ("Podcast episode 11.wav", 24 * 9, 2710, "large", "en", ["txt", "vtt"], None),
]


INTERVIEW = "Entrevista con Lucía.mp3"
LINES = [  # (start, end, text, speaker): the interview shown in the History screenshot
    (0.0, 4.2, "Gracias por venir hoy, Lucía. Para empezar, ¿cómo llegaste a la fotografía?", 1),
    (4.6, 10.8, "Pues empezó casi por casualidad. Mi abuelo tenía una cámara vieja en el desván "
                "y un verano decidí probarla.", 2),
    (11.2, 14.0, "¿Y cuándo supiste que querías dedicarte a ello?", 1),
    (14.5, 21.0, "Cuando vi mis primeras fotos reveladas. Eran terribles, pero me encantó el proceso.", 2),
    (21.4, 26.0, "Desde entonces no he dejado de fotografiar.", 2),
]


def write_interview(media: Path, outs):
    """A real (quiet) recording and the app's timing copy, so the review view can play along."""
    import wave

    import numpy as np
    rate = 16000
    t = np.arange(rate * 30) / rate
    with wave.open(str(media), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((0.05 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2").tobytes())
    segs = [(s, e, x) for s, e, x, _ in LINES]
    words = []
    for s, e, x, _ in LINES:
        ws = x.split()
        step = (e - s) / len(ws)
        words.append([(s + i * step, s + (i + 1) * step, " " + w, 0.35 if w.startswith("desván") else 0.97)
                      for i, w in enumerate(ws)])
    who = [w for *_, w in LINES]
    meta = {"file": media.name, "language": "es", "speaker_names": {"1": "Marta", "2": "Lucía"},
            "moments": [{"at": 14.6, "note": "A good quote for the article"}]}
    for o in outs:
        o.write_text(core.render(segs, "txt", meta, speakers=who), encoding="utf-8")
    core.write_review(media, segs, words, who, meta, outs)


BOARD = "Board meeting October.m4a"
BOARD_LINES = [
    (0.0, 6.0, "Good morning, everyone. Let's start with the quarterly numbers."),
    (312.0, 320.0, "Revenue is up eleven percent, mostly from the new subscription plans."),
    (1104.0, 1112.0, "The Lisbon office needs a decision today: lease or keep working remotely."),
    (1980.0, 1990.0, "Then we agree: we sign the lease, starting in January."),
    (2670.0, 2680.0, "On hiring, we'll open two engineering roles and one in support."),
    (3420.0, 3430.0, "Maria will send the budget draft by Friday, and Tom will book the auditors."),
]
BOARD_SUMMARY = """## Summary
The board reviewed a strong quarter, decided to open an office in Lisbon, and agreed on next quarter's hiring.

## Key points
- Revenue grew 11%, driven mainly by the new subscription plans.
- Remote work stays the norm; Lisbon gets a small shared office.
- Three new roles: two in engineering, one in support.

## Decisions and action items
- Sign the Lisbon lease, starting in January.
- Maria sends the budget draft by Friday.
- Tom books the auditors.

## Chapters
- [0:00] Quarterly numbers
- [18:24] The Lisbon office
- [44:30] Hiring plans
- [57:00] Next steps"""


def write_board(media: Path, outs):
    import wave

    import numpy as np
    with wave.open(str(media), "wb") as w:                      # a quiet stand-in for the meeting
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes((np.zeros(8000 * 60)).astype("<i2").tobytes())
    segs = [(s, e, x) for s, e, x in BOARD_LINES]
    for o in outs:
        o.write_text(core.render(segs, "srt" if o.suffix == ".srt" else "txt"), encoding="utf-8")
    core.write_review(media, segs, None, None, {"file": media.name, "language": "en"}, outs)
    from transcriptor import assistant
    assistant.save_results(media, {
        "summary": {"text": BOARD_SUMMARY, "by": "on this computer (Better model)", "when": time.time() - 7000,
                    "source": assistant.fingerprint(segs)},
        "qa": [["Who is booking the auditors?", "Tom will book the auditors [57:00]."]]})


def seed_history(folder: Path):
    """Fake entries from earlier runs, with real files so they don't show as missing."""
    now = time.time()
    for name, ago, length, model, lang, fmts, saved_as in PAST:
        media = folder / name
        media.write_bytes(b"")
        outs = [core.output_path(media, None, f, saved_as) for f in fmts]
        for o in outs:
            o.write_text("", encoding="utf-8")
        if name == INTERVIEW:
            write_interview(media, outs)
        if name == BOARD:
            write_board(media, outs)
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


INTERVIEW_EN = ["Thank you for coming today, Lucía. To begin with, how did you get into photography?",
                "It started almost by chance. My grandfather had an old camera in the attic, and one summer I "
                "decided to try it.",
                "And when did you know you wanted to do it for a living?",
                "When I saw my first developed photos. They were terrible, but I loved the process.",
                "I haven't stopped taking pictures since."]


def seed_translation(media: Path):
    from transcriptor import assistant
    segs = [(s, e, x) for s, e, x, _ in LINES]
    groups = assistant.sentences(segs)
    assistant.save_results(media, {"translations": {"en": {
        "lines": INTERVIEW_EN, "groups": [list(g) for g in groups], "by": "on this computer (translation model)",
        "when": time.time() - 3600, "source": assistant.fingerprint(segs)}}})


def main():
    """Every screenshot at twice the size, so they stay sharp on high-resolution screens."""
    os.environ.setdefault("QT_SCALE_FACTOR", "2")
    scratch = Path(tempfile.mkdtemp())
    config.config_dir = lambda: scratch                        # never touch the real settings
    os.environ["TRANSCRIPTOR_DATA_DIR"] = str(scratch)
    media = scratch / "Media"
    media.mkdir()
    seed_history(media)
    seed_translation(media / INTERVIEW)
    app = create_app([])
    out = ROOT / "docs"
    out.mkdir(exist_ok=True)
    theme.start(app, "light", "#0067C0")
    app.setFont(QFont(theme.font_family, 10))
    win = MainWindow(config.AppConfig(theme="light", accent="#0067C0", formats=["txt", "srt"]))
    win.resize(1120, 780)
    win.show()
    pump(app, 700)
    snap(win, out / "screenshot-start.png")
    win.close()
    for mode in ("light", "dark"):
        win = build(app, mode)
        pump(app, 700)
        if mode == "light":
            win.show_page(1)
            win.history.view.setCurrentIndex(win.history.model.index(2))
            pump(app, 1200)
            win.review.player.seek(7.4)                         # "una": the word being said
            win.review._hide_banner()                            # "no speakers": only this headless machine
            pump(app, 300)
            snap(win, out / "screenshot-review.png")
            win.review.show_tab("translation")
            win.cfg.translate_to = "en"
            win.review.translation.refresh()
            win.review.player.seek(5.0)
            pump(app, 500)
            snap(win, out / "screenshot-translation.png")
            win.review.show_tab("transcript")
            from transcriptor.gui.export_dialog import ExportDialog
            dialog = ExportDialog(win.review.export_source(), win, False, "html")
            dialog.resize(600, 600)
            dialog.path.setText(r"C:\Users\you\Documents\Entrevista con Lucía.html")
            dialog.show()
            pump(app, 500)
            snap(dialog, out / "screenshot-export.png")
            dialog.close()
            win.history.view.setCurrentIndex(win.history.model.index(1))
            pump(app, 900)
            win.review.show_tab("summary")
            win.review._hide_banner()
            pump(app, 300)
            snap(win, out / "screenshot-summary.png")
            win.review.close()
            win.show_page(0)
        if mode == "dark":
            snap(win, out / "screenshot-dark.png")
            win.runner._thread = None
            win.settings_panel.set_locked(False)
            win.open_settings("accuracy")
            pump(app, 700)
            snap(win, out / "screenshot-settings.png")
        win.runner._thread = None
        win.close()
    QApplication.quit()


if __name__ == "__main__":
    main()
