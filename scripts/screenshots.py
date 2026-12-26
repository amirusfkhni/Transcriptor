"""Regenerate the README pictures from the real app: every picture in light and dark, twice the size.

    python scripts/screenshots.py [name ...]

Works on any OS, even without a display (QT_QPA_PLATFORM=offscreen). Away from Windows it uses Inter,
a close relative of the Segoe UI font the app shows there. Every person and recording is made up.
"""

import os
import sys
import tempfile
import time
import wave
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_SCALE_FACTOR", "2")

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap  # noqa: E402

from transcriptor import assistant, config, core, history, library  # noqa: E402
from transcriptor.gui import background_page  # noqa: E402
from transcriptor.gui import queue as Q  # noqa: E402
from transcriptor.gui.app import create_app  # noqa: E402
from transcriptor.gui.main_window import MainWindow  # noqa: E402
from transcriptor.gui.theme import theme  # noqa: E402

OUT = ROOT / "docs" / "images"
ACCENT = "#0067C0"
SIZE = (1180, 760)

# --------------------------------------------------------------------------- #
# The recordings: a small research project on night work, a lecture and a talk
# --------------------------------------------------------------------------- #
INTERVIEW = "Interview 07 - Night nurse.mp3"
INTERVIEW_LINES = [  # (start, end, speaker, text)
    (0.0, 6.0, 1, "Thank you for making the time. Could you start by telling me how long you've worked nights?"),
    (6.4, 12.6, 2, "Six years now, mostly in intensive care. Before that I did days for about three years."),
    (13.0, 16.2, 1, "And what changed for you when you switched?"),
    (16.8, 24.5, 2, "Sleep, first of all. I went from seven hours to maybe four and a half, never in one piece."),
    (25.0, 29.4, 2, "You learn to live with it, but your body keeps count."),
    (30.0, 32.4, 1, "What does a good night look like?"),
    (33.0, 40.2, 2, "When the team is steady. If I know who is next to me, I can think ahead."),
    (40.8, 46.0, 2, "A bad one is three strangers and a phone that never stops."),
    (46.6, 51.4, 1, "You mentioned the rota. How far in advance do you see it?"),
    (52.0, 58.6, 2, "Officially four weeks. In practice ten days, and then it changes."),
    (59.0, 66.4, 2, "That is harder than the nights themselves. You can't plan childcare around a maybe."),
    (67.0, 70.2, 1, "Has anyone tried to fix that?"),
    (70.8, 78.0, 2, "Our ward manager lets us swap shifts ourselves now. It helped more than any training."),
    (78.6, 83.0, 1, "Let's stay with that for a moment."),
]
MEETING = "Project meeting - Night work study.m4a"
MEETING_LINES = [
    (0.0, 7.0, 1, "Morning, everyone. Let's go through the interviews first, then the dates."),
    (312.0, 321.0, 2, "Eleven interviews are done. Short notice for the rota comes up in nine of them."),
    (654.0, 663.0, 3, "I'd make it the second chapter, before sleep. It surprised all of us."),
    (1086.0, 1094.0, 1, "Agreed. Rota first, then sleep."),
    (1512.0, 1521.0, 2, "We still need two people from the emergency department."),
    (1968.0, 1977.0, 3, "The ethics form has to be renewed before the fifteenth of March."),
    (2310.0, 2320.0, 1, "Priya, can you send it this week? And Tom, the draft of chapter two by the first."),
]
SUMMARY = """## Summary
Eleven of the thirteen interviews are done, and short notice for the rota comes up in nine of them. The team decided to \
give it its own chapter, ahead of sleep, and settled who does what before the ethics form runs out in March.

## Key points
- Changes to the rota trouble nurses more than the nights themselves.
- Two people from the emergency department are still to be interviewed.

## Decisions and action items
- Chapter 2 is about the rota, chapter 3 about sleep.
- **Priya** renews the ethics form this week.
- **Tom** sends the draft of chapter 2 by the first.

## Chapters
- [0:00] Welcome
- [5:12] What the interviews show
- [18:06] The order of the chapters
- [32:48] Ethics form and next steps"""
FOCUS = "Focus group 2.m4a"
FOCUS_LINES = [
    (0.0, 6.0, 1, "Let's go around the table. What would you change first?"),
    (764.0, 773.0, 2, "Knowing my shifts a month ahead. I missed my sister's wedding over a change on the Friday."),
    (1430.0, 1438.0, 3, "On nights with a full team I go home tired, but not worried."),
]
LECTURE = "Biologia - Lezione 4.mp4"
LECTURE_LINES = [
    (0.0, 4.6, 0, "Buongiorno a tutti. Oggi parliamo di come una cellula controlla la propria divisione."),
    (5.2, 12.4, 0, "Prima di dividersi, la cellula si ferma più volte e verifica che il DNA sia intatto."),
    (13.0, 19.8, 0, "Questi momenti si chiamano punti di controllo, e sono come i controlli di sicurezza in aeroporto."),
    (20.4, 27.0, 0, "Se qualcosa non va, una proteina chiamata p53 blocca tutto e dà il tempo di riparare il danno."),
    (27.6, 34.2, 0, "Quando il danno è troppo grande, la stessa proteina ordina alla cellula di morire."),
    (34.8, 41.0, 0, "In circa la metà dei tumori umani la p53 non funziona più."),
    (41.6, 47.2, 0, "Ecco perché cellule danneggiate continuano a dividersi."),
    (47.8, 53.0, 0, "Tenete a mente questo schema: lo ritroverete all'esame."),
]
LECTURE_EN = [
    "Good morning, everyone. Today we are talking about how a cell controls its own division.",
    "Before dividing, the cell stops several times and checks that its DNA is intact.",
    "These moments are called checkpoints, and they are like security checks at an airport.",
    "If something is wrong, a protein called p53 stops everything and gives time to repair the damage.",
    "When the damage is too great, the same protein orders the cell to die.",
    "In about half of human tumours, p53 no longer works.",
    "That is why damaged cells keep dividing.",
    "Keep this diagram in mind: you will find it in the exam.",
]
SEMINAR = "Seminar - Reading cities.mp4"

PAST = [  # recording, hours ago, seconds long, model, language, formats, folder, lines, names
    (MEETING, 0.7, 2530, "turbo", "en", ["docx", "txt"], "Night work study", MEETING_LINES,
     {"1": "Elena", "2": "Tom", "3": "Priya"}),
    (INTERVIEW, 3.2, 2058, "large", "en", ["docx", "txt"], "Night work study", INTERVIEW_LINES,
     {"1": "Interviewer", "2": "Nurse 7"}),
    (LECTURE, 27.4, 3125, "turbo", "it", ["txt", "srt"], "Biology", LECTURE_LINES, {}),
    (FOCUS, 30.1, 3310, "large", "en", ["docx"], "Night work study", FOCUS_LINES, {}),
    (SEMINAR, 74.6, 4385, "turbo", "en", ["txt", "srt"], "Urban history", [(0.0, 5.0, 0, "Welcome back.")], {}),
    ("Supervisor call.wav", 98.3, 1525, "turbo", "en", ["txt"], "Night work study",
     [(0.0, 5.0, 0, "Shall we look at chapter two?")], {}),
]
QUEUE = [("Interview 08 - Midwife.mp3", 1890), ("Conférence - Histoire de l'art.mp4", 3125), ("Focus group 3.m4a", 3020),
         ("Interview 09 - Paramedic.mp3", 2215), ("Weekly meeting.mkv", 2700), ("Voice memo.m4a", 74)]


def _recording(path: Path, seconds: int):
    """A silent stand-in, as long as the real thing."""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(b"\x80" * 8000 * seconds)


def seed_library(folder: Path):
    now = time.time()
    for name, ago, length, model, lang, fmts, group, lines, names in PAST:
        media = folder / name
        _recording(media, length)
        segs, who = [(s, e, x) for s, e, _, x in lines], [w for *_, w, _ in lines]
        meta = {"file": name, "language": lang, "speaker_names": names}
        if name == INTERVIEW:
            meta["moments"] = [{"at": 59.2, "note": "Quote for chapter 2"}]
        words = []
        for s, e, x in segs:
            ws = x.split()
            step = (e - s) / len(ws)
            words.append([(s + i * step, s + (i + 1) * step, " " + w, 0.35 if w.startswith("childcare") else 0.97)
                          for i, w in enumerate(ws)])
        outs = [core.output_path(media, None, f, None) for f in fmts]
        for o in outs:
            o.write_text(core.render(segs, "srt" if o.suffix == ".srt" else "txt", meta), encoding="utf-8")
        core.write_review(media, segs, words, who if any(who) else None, meta, outs)
        history.add(history.Entry(media=str(media), outputs=[str(o) for o in outs], finished=now - ago * 3600,
                                  duration=length, model=model, language=lang, folder=group, session="earlier"))
        if name == MEETING:
            assistant.save_results(media, {"summary": {
                "text": SUMMARY, "by": "on this computer (Better model)", "when": now - 1800,
                "source": assistant.fingerprint(segs)}})
        if name == LECTURE:
            assistant.save_results(media, {"translations": {"en": {
                "lines": LECTURE_EN, "groups": [list(g) for g in assistant.sentences(segs)],
                "by": "on this computer (translation model)", "when": now - 3600,
                "source": assistant.fingerprint(segs)}}})


# --------------------------------------------------------------------------- #
# Pictures
# --------------------------------------------------------------------------- #
def pump(app, ms):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def framed(shot: QPixmap, title: str, dialog: bool = False) -> QImage:
    """*shot* in a window like Windows draws it, with a soft shadow on a transparent background."""
    k, bar, side, top, foot, radius = 2, 34, 42, 28, 58, 9
    w, h = shot.width() / k, shot.height() / k + bar
    img = QImage(round((w + 2 * side) * k), round((h + top + foot) * k), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    p.scale(k, k)
    p.setPen(Qt.NoPen)
    layers = 40
    for i in range(layers):                                   # each a little smaller: together a soft edge
        grow = 42 * (1 - i / layers) ** 1.8
        p.setBrush(QColor(0, 0, 0, 1))
        p.drawRoundedRect(QRectF(side - grow, top + 14 - grow, w + 2 * grow, h + 2 * grow - 4), radius + grow, radius + grow)
    frame = QRectF(side, top, w, h)
    path = QPainterPath()
    path.addRoundedRect(frame, radius, radius)
    p.setClipPath(path)
    p.fillRect(frame, QColor(theme.t.window))
    raw = QPixmap(shot)
    raw.setDevicePixelRatio(1)
    p.drawPixmap(QRectF(side, top + bar, w, h - bar), raw, QRectF(raw.rect()))
    x = side + 14
    if not dialog:
        icon = QPixmap(str(ROOT / "assets" / "icon.png"))
        p.drawPixmap(QRectF(x, top + 9, 16, 16), icon, QRectF(icon.rect()))
        x += 25
    font = QFont(theme.font_family)
    font.setPixelSize(12)
    p.setFont(font)
    p.setPen(QColor(theme.t.text))
    p.drawText(QRectF(x, top, w, bar), Qt.AlignVCenter | Qt.AlignLeft, title)
    p.setPen(QPen(QColor(theme.t.text), 1))
    y, right = top + bar / 2, side + w - 23
    p.drawLine(QPointF(right - 5, y - 5), QPointF(right + 5, y + 5))
    p.drawLine(QPointF(right - 5, y + 5), QPointF(right + 5, y - 5))
    if not dialog:
        p.drawRoundedRect(QRectF(right - 51, y - 5, 10, 10), 1.5, 1.5)
        p.drawLine(QPointF(right - 97, y), QPointF(right - 87, y))
    p.setClipping(False)
    p.setPen(QPen(QColor(255, 255, 255, 46) if theme.dark else QColor(0, 0, 0, 38), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(frame, radius, radius)
    p.end()
    return img


class Studio:
    """Sets up a window for each picture."""

    def __init__(self, app, mode: str, only):
        self.app, self.mode, self.only = app, mode, only
        theme.start(app, mode, ACCENT)
        app.setFont(QFont(theme.font_family, 10))

    def wants(self, *names) -> bool:
        return not self.only or any(n in self.only for n in names)

    def window(self) -> MainWindow:
        win = MainWindow(config.AppConfig(theme=self.mode, accent=ACCENT, formats=["docx", "txt"], speakers=True))
        win.resize(*SIZE)
        win.show()
        pump(self.app, 500)
        return win

    def snap(self, widget, name: str, title: str = "Transcriptor", dialog: bool = False):
        if not self.wants(name):
            return
        pump(self.app, 450)
        path = OUT / f"{name}-{self.mode}.webp"
        framed(widget.grab(), title, dialog).save(str(path), "WEBP", 93)
        print("wrote", path.relative_to(ROOT), path.stat().st_size // 1024, "KB")

    def open(self, win, name: str):
        """The recording *name*, opened from the Library."""
        win.show_page(1)
        model = win.history.model
        for r in range(model.rowCount()):
            entry = model.entry_at(r)
            if entry and entry.media.endswith(name):
                win.history.view.setCurrentIndex(model.index(r))
        pump(self.app, 1200)
        win.review._hide_banner()                              # "no sound": only a machine without speakers

    def library(self):
        if not self.wants("review", "translation", "summary", "export", "ask"):
            return
        win = self.window()
        self.open(win, INTERVIEW)
        win.review.player.seek(53.4)
        self.snap(win, "review")
        from transcriptor.gui.export_dialog import ExportDialog
        dialog = ExportDialog(win.review.export_source(), win, False, "html")
        dialog.resize(620, 600)
        dialog.path.setText(r"C:\Users\you\Documents\Interview 07 - Night nurse.html")
        dialog.show()
        self.snap(dialog, "export", "Export", True)
        dialog.close()
        self.open(win, LECTURE)
        win.cfg.translate_to = "en"
        win.review.show_tab("translation")
        pump(self.app, 300)
        win.review.translation.refresh()
        win.review.player.seek(21.0)
        self.snap(win, "translation")
        win.review.show_tab("transcript")
        self.open(win, MEETING)
        win.review.show_tab("summary")
        win.review._hide_banner()
        self.snap(win, "summary")
        win.review.show_tab("transcript")
        self.ask(win)
        win.close()

    def ask(self, win):
        win.resize(SIZE[0], 680)
        win.open_library()
        page, passages = win.library, library.collect(history.load())

        def hit(name, start):
            p = next(p for p in passages if p.entry.media.endswith(name) and any(s == start for s, _ in p.lines))
            at = next(i for i, (s, _) in enumerate(p.lines) if s == start)
            return library.Hit(p, start, p.lines[at][1], 1.0)
        page.talk = [{"q": "What makes night shifts hard, according to the nurses?", "ai": True, "done": True, "a": (
            "Mostly the short notice, more than the nights themselves. The rota arrives about ten days ahead and still "
            "changes, so childcare and family events can't be planned [1][2]. It comes up in nine of the eleven "
            "interviews [3]. A steady team makes a shift easier, and people go home less worried [4]."),
            "hits": [hit(INTERVIEW, 59.0), hit(FOCUS, 764.0), hit(MEETING, 312.0), hit(FOCUS, 1430.0)]}]
        page.refresh()
        self.snap(win, "ask")

    def start(self):
        if self.wants("start"):
            win = self.window()
            self.snap(win, "start")
            win.close()

    def queue(self):
        if not self.wants("queue", "settings"):
            return
        win = self.window()
        win.show_page(0)
        win.model.add_paths([Path("C:/Recordings") / n for n, _ in QUEUE])
        items = win.model.items
        for item, (_, length) in zip(items, QUEUE, strict=True):
            item.duration = length
        items[0].status, items[0].took = Q.DONE, 198
        items[1].status, items[1].pct = Q.RUNNING, 42
        items[4].status, items[4].note = Q.SKIPPED, "already has a transcript"
        win.running = items[1]
        win.model.refresh_all()
        win.file_label.setText(QUEUE[1][0])
        t = win.transcript
        t.add_file(QUEUE[1][0])
        t.add_meta("French (98%)  ·  52m 05s")
        for at, text in (
                (1204.2, "Regardez maintenant la lumière sur l'eau, elle change à chaque coup de pinceau."),
                (1211.0, "Monet ne peint pas le port, il peint l'impression que le port lui laisse ce matin-là."),
                (1219.6, "Le mot vient d'ailleurs d'un critique qui voulait se moquer."),
                (1226.1, "Les peintres l'ont gardé, avec beaucoup d'humour."),
                (1232.8, "Passons à la deuxième exposition, celle de 1876."),
                (1238.5, "Cette fois, le public commence à regarder autrement."),
                (1246.0, "On ne cherche plus le dessin parfait, on cherche un instant."),
                (1253.4, "Et c'est exactement ce que la photographie faisait au même moment.")):
            t.add_segment(at, text)
        win.runner._thread = SimpleNamespace(is_alive=lambda: True)      # looks busy without a real job
        win.run_btn.setProperty("variant", "danger")
        win.run_btn.setText("Stop")
        win.run_btn.set_icon_name("stop", "#FFFFFF")
        win.run_btn.style().unpolish(win.run_btn)
        win.run_btn.style().polish(win.run_btn)
        win.settings_panel.set_locked(True)
        win.queue.set_spinning(True)
        win.status_label.setText(f"Transcribing 2 of 6  ·  {QUEUE[1][0]}")
        win.stats_label.setText("26%   ·   about 18m left")
        win.bar.setValue(260)
        win._arrange()
        self.snap(win, "queue")
        win.runner._thread = None
        win.settings_panel.set_locked(False)
        win.open_settings("transcription")
        self.snap(win, "settings")
        win.close()

    def record(self):
        if not self.wants("record"):
            return
        win = self.window()
        win.show_live()
        win._record_title = "Seminar - Reading cities, week 5"
        win.recording.recorder = SimpleNamespace(kinds=["mic"], levels={"mic": 0.62}, seconds=1163.0, paused=False,
                                                 error="", problems={}, mark=lambda: 1163.0, stop=lambda: None)
        win.recording.text = SimpleNamespace(stop=lambda *_: None)     # with live text
        win._on_record_started()
        t = win.transcript
        for at, text in ((1102.0, "So a street is also a text, and people read it every day without noticing."),
                         (1109.4, "Take the name on a corner. Somebody chose it, and somebody else was left out."),
                         (1117.0, "In the nineteenth century the city renamed whole districts in a single year."),
                         (1125.2, "Shopkeepers kept using the old names for decades, and that is what the letters show."),
                         (1133.8, "For next week, please read chapter three and bring one example from your own town."),
                         (1142.1, "Yes, a photograph is fine, as long as you can say where it was taken.")):
            t.add_segment(at, text)
        t.set_drafts([(1151.0, "And if you find a street that changed its name twice")])
        self.snap(win, "record")
        win.record_panel.finish()
        win.recording.recorder = win.recording.text = None
        win.close()


def main():
    only = set(sys.argv[1:])
    scratch = Path(tempfile.mkdtemp())
    config.config_dir = lambda: scratch                        # never touch the real settings
    os.environ["TRANSCRIPTOR_DATA_DIR"] = str(scratch)
    assistant.local_ready = assistant.translator_ready = library.meaning_ready = lambda *_: True  # as after a first use
    background_page.available = lambda: True                    # as on Windows and on a Mac
    media = scratch / "Recordings"
    media.mkdir()
    seed_library(media)
    app = create_app([])
    OUT.mkdir(parents=True, exist_ok=True)
    for mode in ("light", "dark"):
        studio = Studio(app, mode, only)
        studio.start()
        studio.library()
        studio.queue()
        studio.record()
    sys.stdout.flush()
    os._exit(0)                                                # the pretend jobs have nothing to finish


if __name__ == "__main__":
    main()
