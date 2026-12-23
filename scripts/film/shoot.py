"""Drives the real app through every state the film shows and keeps a picture of each.

    QT_QPA_PLATFORM=offscreen QT_SCALE_FACTOR=4 python scripts/film/shoot.py OUTDIR

Writes one PNG per state and plates.json with the places the cursor visits.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_SCALE_FACTOR", "4")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtGui import QFont, QFontMetricsF  # noqa: E402

from transcriptor import assistant, config, core, history, library  # noqa: E402

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
WIN = (1120, 740)

MAYA, BOARD, LUCIA = "Interview with Maya.mp3", "Board meeting October.m4a", "Entrevista con Lucía.mp3"
LECTURE = "Cell biology, lecture 4"
DROPPED = [("Interview with Maya.mp3", "en", 1450), ("Lezione 03 - Storia romana.mp4", "it", 3110),
           ("Charlas de café - Episodio 8.mp3", "es", 1985), ("Conférence - Histoire de l'art.mp4", "fr", 3125)]
SPOKEN = {
    "en": ["Thanks for making the time, Maya. How did you get into photography?",
           "My grandfather kept an old camera in the attic, and one summer I tried it.",
           "The first pictures were terrible. I was hooked."],
    "it": ["Buongiorno a tutti. Oggi parliamo della nascita della Repubblica.",
           "Partiamo da una data che conoscete già: il 509 avanti Cristo."],
    "es": ["Bienvenidos a un nuevo episodio de Charlas de café.",
           "Hoy hablamos de cómo empezar el día con buen pie."],
    "fr": ["Bonjour à tous et bienvenue à cette troisième conférence.",
           "Aujourd'hui, nous allons parler de la peinture impressionniste."],
}
MAYA_LINES = [
    (0.0, 4.4, "Thanks for making the time, Maya. How did you get into photography?", 1),
    (4.8, 9.1, "My grandfather kept an old camera in the addict, and one summer I tried it.", 2),
    (9.6, 13.0, "The first pictures were terrible. I was hooked.", 2),
    (13.4, 16.2, "And when did it stop being a hobby?", 1),
    (16.6, 22.4, "The day a stranger asked if she could buy one. I still have the receipt.", 2),
    (22.9, 27.5, "What do you tell people who are just starting out?", 1),
    (28.0, 33.0, "Take the camera everywhere. The good ones never happen when you plan them.", 2)]
LUCIA_LINES = [
    (0.0, 4.2, "Gracias por venir hoy, Lucía. Para empezar, ¿cómo llegaste a la cocina?", 1),
    (4.6, 10.8, "Pues empezó casi por casualidad. Mi abuela tenía un cuaderno lleno de recetas "
                "y un verano decidí probarlas.", 2),
    (11.2, 14.0, "¿Y cuándo supiste que querías dedicarte a ello?", 1),
    (14.5, 21.0, "Cuando la gente empezó a repetir. Eso no se olvida.", 2),
    (21.4, 26.0, "Desde entonces no he dejado de cocinar.", 2)]
LUCIA_EN = ["Thank you for coming today, Lucía. To begin with, how did you get into cooking?",
            "Well, it started almost by chance. My grandmother had a notebook full of recipes, and one summer I "
            "decided to try them.",
            "And when did you know you wanted to do it for a living?",
            "When people started asking for seconds. You don't forget that.",
            "I haven't stopped cooking since."]
BOARD_LINES = [
    (0.0, 6.0, "Good morning, everyone. Let's start with the quarterly numbers.", 1),
    (312.0, 320.0, "Revenue is up eleven percent, mostly from the new subscription plans.", 2),
    (1104.0, 1112.0, "The Lisbon office needs a decision today: do we sign the lease, or keep working remotely?", 1),
    (1118.0, 1126.0, "The team there has doubled since spring. They need a place to meet.", 3),
    (1980.0, 1983.6, "Then we agree. We sign the lease, starting in January.", 1),
    (2670.0, 2680.0, "On hiring, we'll open two engineering roles and one in support.", 2),
    (3420.0, 3430.0, "Maria will send the budget draft by Friday, and Tom will book the auditors.", 1)]
SUMMARY = """## Summary
The board reviewed a strong quarter, decided to open an office in Lisbon, and agreed on next quarter's hiring.

## Key points
- Revenue grew 11%, driven by the new subscription plans.
- The Lisbon team has doubled since spring.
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
QUESTION = "What did we decide about the Lisbon office?"
ANSWER = ("You decided to **sign the lease, starting in January** [1]. The reason was that the team there has doubled "
          "since spring and needs a place to meet [2].")
PAST = [(BOARD, 2, 3720, "turbo", "en", ["txt", "docx"]), (MAYA, 4, 1450, "turbo", "en", ["txt", "docx"]),
        (LUCIA, 26, 1260, "turbo", "es", ["txt", "srt"]), ("Lezione 02 - Storia romana.mp4", 28, 3125, "turbo", "it", ["srt"]),
        ("Cell biology, lecture 3.m4a", 50, 4470, "turbo", "en", ["txt"]),
        ("Podcast episode 11.wav", 24 * 6, 2710, "large", "en", ["txt", "vtt"])]
LIVE = [(0.0, "Photosynthesis happens in two stages."), (3.0, "First, light is turned into energy."),
        (5.4, "Then the plant uses that energy to make sugar.")]


def silent(path: Path, seconds: float):
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * int(8000 * seconds))


def spoken_words(start, end, text, own=None):
    ws = text.split()
    if own:
        return [(start + a, start + b, " " + w, 0.35 if w.startswith("addict") else 0.97)
                for w, (_, a, b) in zip(ws, own, strict=True)]
    step = (end - start) / len(ws)
    return [(start + i * step, start + (i + 1) * step, " " + w, 0.97) for i, w in enumerate(ws)]


def seed(folder: Path, heard: dict):
    now = time.time()
    for name, ago, length, model, lang, fmts in PAST:
        media = folder / name
        silent(media, {MAYA: 36, LUCIA: 36, BOARD: 3720}.get(name, 1))
        outs = [core.output_path(media, None, f, None) for f in fmts]
        for o in outs:
            o.write_bytes(b"")
        lines, names = {MAYA: (MAYA_LINES, {"1": "Daniel", "2": "Maya"}), LUCIA: (LUCIA_LINES, {"1": "Marta", "2": "Lucía"}),
                        BOARD: (BOARD_LINES, {"1": "Helen", "2": "Omar", "3": "Priya"})}.get(name, (None, None))
        if lines:
            segs = [(s, e, x) for s, e, x, _ in lines]
            words = [spoken_words(s, e, x, heard["maya"] if "addict" in x else heard["board"] if x.startswith("Then we agree")
                                  else None) for s, e, x, _ in lines]
            core.write_review(media, segs, words, [w for *_, w in lines],
                              {"file": name, "language": lang, "speaker_names": names}, outs)
            if name == BOARD:
                assistant.save_results(media, {"summary": {"text": SUMMARY, "by": "on this computer (Better model)",
                                                           "when": now - 7000, "source": assistant.fingerprint(segs)}})
            if name == LUCIA:
                assistant.save_results(media, {"translations": {"en": {
                    "lines": LUCIA_EN, "groups": [list(g) for g in assistant.sentences(segs)],
                    "by": "on this computer", "when": now - 3600, "source": assistant.fingerprint(segs)}}})
        history.add(history.Entry(media=str(media), outputs=[str(o) for o in outs], finished=now - ago * 3600,
                                  duration=length, model=model, language=lang, session="earlier"))


class Shoot:
    def __init__(self, mode="light"):
        from transcriptor.gui.app import create_app
        from transcriptor.gui.main_window import MainWindow
        from transcriptor.gui.theme import theme
        scratch = Path(tempfile.mkdtemp())
        config.config_dir = lambda: scratch
        os.environ["TRANSCRIPTOR_DATA_DIR"] = str(scratch)
        self.media = scratch / "Media"
        self.media.mkdir()
        self.heard = json.loads((OUT.parent / "words.json").read_text())
        seed(self.media, self.heard)
        core.model_on_disk = lambda *a, **k: True                  # nor is the speech model still to come
        library.meaning_ready = lambda: True                       # downloaded already, as after the first question
        assistant.local_ready = assistant.translator_ready = lambda *a: True
        self.theme, self.app = theme, create_app([])
        cfg = config.AppConfig(theme=mode, accent="#0067C0", formats=["txt", "docx"], translate_to="en")
        theme.start(self.app, mode, cfg.accent)
        self.app.setFont(QFont(theme.font_family, 10))
        w = self.w = MainWindow(cfg)
        w.resize(*WIN)
        w.move(0, 0)
        w.show()
        w.toast.show_message = lambda *a, **k: None
        w._record_history = lambda *a, **k: None
        w.helper.after_transcribing = lambda *a, **k: None
        self.pts, self.size = {}, {}
        self.pump(900)

    def pump(self, ms):
        end = time.time() + ms / 1000
        while time.time() < end:
            self.app.processEvents()
            time.sleep(0.004)
        self.app.processEvents()

    def take(self, name, widget=None, ms=250):
        self.pump(ms)
        img = (widget or self.w).grab().toImage()
        img.save(str(OUT / f"{name}.png"), "PNG", 90)
        self.size[name] = (img.width(), img.height())
        print(name, flush=True)

    def mark(self, name, widget, x=0.5, y=0.5):
        a = widget.mapTo(widget.window(), QPoint(0, 0))
        self.pts[name] = [a.x() + widget.width() * x, a.y() + widget.height() * y]
        self.pts[name + "_r"] = [a.x(), a.y(), widget.width(), widget.height()]

    def row(self, name):
        m = self.w.history.model
        return next(m.index(r) for r, (k, v) in enumerate(m.rows) if k == "entry" and Path(v.media).name == name)

    def mark_row(self, name):
        v = self.w.history.view
        r = v.visualRect(self.row(name))
        p = v.viewport().mapTo(self.w, QPoint(int(r.left() + r.width() * 0.4), r.center().y()))
        self.pts["row " + name] = [p.x(), p.y()]

    def mark_word(self, name, row, word):
        rv = self.w.review
        idx = rv.model.index(row, 1)
        r = rv.table.visualRect(idx)
        text, fm = rv.model.rows[row]["text"], QFontMetricsF(rv.table.font())
        line = fm.boundingRect(QRect(0, 0, 10000, 100), 0, text[:text.index(word)] + word).width()
        p = rv.table.viewport().mapTo(self.w, QPoint(int(r.left() + 10 + line - fm.horizontalAdvance(word) / 2), r.top() + 18))
        self.pts[name] = [p.x(), p.y()]

    def path(self, name):
        return Path("C:/Users/you/Recordings") / name

    def _run_button(self, running):
        w = self.w
        w.run_btn.setProperty("variant", "danger" if running else "primary")
        w.run_btn.setText("Stop" if running else "Start")
        w.run_btn.set_icon_name("stop" if running else "play", "#FFFFFF" if running else "on_accent")
        w.run_btn.style().unpolish(w.run_btn)
        w.run_btn.style().polish(w.run_btn)

    # -- the scenes --------------------------------------------------------------------------- #
    def start_page(self):
        w = self.w
        self.take("start")
        for n in ("queue_tab", "history_tab", "ask_tab", "record_btn", "settings_btn"):
            self.mark(n, getattr(w, n))
        w.drop_overlay.setGeometry(w.centralWidget().rect())
        w.drop_overlay.raise_()
        w.drop_overlay.show()
        self.take("start-hover")
        w.drop_overlay.hide()
        w.add_paths([self.path(n) for n, _, _ in DROPPED])
        self.take("queued", ms=500)
        self.mark("run", w.run_btn)
        self.mark("queue", w.queue)
        self.mark("live", w.transcript)

    def running(self):
        w = self.w
        w.runner._thread = type("T", (), {"is_alive": lambda s: True})()
        w.last_out_dir = self.media
        w.model.reset(w.model.items)
        w.transcript.clear_all()
        w.t0, w.completed, w.loading, w.downloading = time.time(), False, False, False
        w.settings_panel.set_locked(True)
        self._run_button(True)
        w.queue.set_spinning(True)
        n = 0
        left = iter(["9m 40s", "9m 05s", "8m 10s", "7m 20s", "6m 50s", "6m 05s", "5m 10s", "4m 20s", "3m 30s", "2m 20s",
                     "1m 50s", "1m 10s", "50s", "30s"])

        def stats(frac):
            w.bar.setValue(int(frac * 1000))
            w.stats_label.setText(f"{frac * 100:.0f}%   ·   about {next(left)} left")
        for i, (name, lang, length) in enumerate(DROPPED):
            w.on_event("file_start", {"media": self.path(name), "name": name})
            w.on_event("info", {"language": lang, "probability": 0.99, "duration": length})
            stats(i / 4 + 0.01)
            self.take(f"run{n:02d}")
            n += 1
            for k, text in enumerate(SPOKEN[lang]):
                pct = (k + 1) / (len(SPOKEN[lang]) + 1) * 100
                w.on_event("segment", {"pct": pct, "start": [0.4, 4.8, 9.6][k], "text": text})
                stats((i + pct / 100) / 4)
                self.take(f"run{n:02d}")
                n += 1
            out = self.media / (Path(name).stem + ".txt")
            out.write_text("x", encoding="utf-8")
            w.on_event("file_done", {"media": self.path(name), "path": str(out), "paths": [str(out)]})
            w.model.items[i].took = (74, 162, 101, 158)[i]
            w.model.touch(w.model.items[i])
        w.runner._thread = None
        w.completed = False
        w.on_finished()
        w.queue.set_spinning(False)
        self._run_button(False)
        self.pump(200)

    def record(self):
        from transcriptor import recording
        from transcriptor.gui import record as R
        w = self.w
        w._remove(list(w.model.items))
        w.transcript.clear_all()
        w.bar.setValue(0)
        w.stats_label.setText("")
        w.completed = True
        w._go(0)
        w._idle_status()
        self.take("before-record")
        recording.microphones = lambda: [("a", "Microphone (USB audio)")]
        recording.default_folder = lambda: Path("C:/Users/you/Documents/Recordings")
        recording.can_record_system = lambda: True

        class Hears:
            level, problem = 0.55, ""
            def __init__(self, *a): pass
            def stop(self, wait=0): pass
        recording.Listener = Hears
        w.cfg.record_what = "room"
        d = R.RecordDialog(w.cfg, w)
        d.name.setText(LECTURE)
        d.show()
        self.pump(500)
        d.where.setText("Kept in C:\\Users\\you\\Documents\\Recordings")
        d.go.setFocus()
        self.take("dialog", d)
        self.pts["dialog_size"] = [d.width(), d.height()]
        g = d.go.mapTo(d, QPoint(0, 0))
        self.pts["go"] = [g.x() + d.go.width() / 2, g.y() + d.go.height() / 2]
        self.pts["go_r"] = [g.x(), g.y(), d.go.width(), d.go.height()]
        d.close()
        rec = type("Rec", (), {})()
        rec.kinds, rec.seconds, rec.levels = (recording.MIC,), 0.0, {recording.MIC: 0.1}
        rec.paused, rec.problems, rec.error = False, {}, ""
        w.recording.recorder = rec
        w._record_title = LECTURE
        w._on_record_started()
        w.record_panel._timer.stop()
        base = 0.0
        heard = self.heard["lecture"]
        import math
        text = [x.split() for _, x in LIVE]
        flat = [(li, wi) for li, ws in enumerate(text) for wi in range(len(ws))]
        for k in range(len(flat) + 1):                     # a plate for every word said
            t = heard[k - 1][1] if k else 0
            rec.seconds, rec.levels = base + t, {recording.MIC: 0.35 + 0.4 * abs(math.sin(k * 2.1)) if k else 0.05}
            w.record_panel._blink = 0
            w.record_panel._tick()
            done = flat[k - 1][0] if k else 0
            w.transcript.clear_drafts()
            if k and flat[k - 1][1] == 0 and done:
                w.transcript.add_segment(*LIVE[done - 1])
            if k:
                w.transcript.set_drafts([(LIVE[done][0], " ".join(text[done][:flat[k - 1][1] + 1]))])
            self.take(f"rec{k:02d}", ms=60)
        self.mark("rec_live", w.transcript)
        self.mark("rec_mark", w.record_panel.mark_btn)
        w.transcript.clear_drafts()
        w.transcript.add_segment(*LIVE[-1])
        self.take("rec-end")
        w.recording.recorder = None
        w.record_panel.finish()
        w.record_btn.setText("Record")
        w.record_btn.set_dot(False)
        w.transcript.clear_all()

    def open(self, name, tab="transcript"):
        w = self.w
        w.show_page(1)
        w.history.view.setCurrentIndex(self.row(name))
        self.pump(900)
        w.review.show_tab(tab)
        w.review._hide_banner()
        self.pump(250)

    def review(self):
        w = self.w
        rv = w.review
        w._go(1)
        self.pump(300)
        self.take("library")
        for n in (MAYA, BOARD, LUCIA):
            self.mark_row(n)
        self.open(MAYA)
        rv._on_position(0.0)
        self.take("maya")
        self.mark("export", w.export_btn)
        for n in ("transcript", "summary", "translation"):
            self.mark("tab " + n, rv.tabs._buttons[n])
        self.mark_word("word grandfather", 1, "grandfather")
        self.mark_word("word addict", 1, "addict")
        rv._on_playing(True)
        for k, (_, a, b) in enumerate(self.heard["maya"]):
            rv._on_position(4.8 + (a + b) / 2)
            self.take(f"play{k:02d}", ms=60)
        rv._on_playing(False)
        self.take("play-end")
        idx = rv.model.index(1, 1)
        text = rv.model.rows[1]["text"]
        at = text.index("addict")
        rv.table.setCurrentIndex(idx)
        rv.text_delegate.last_char = at + 6
        rv.table.edit(idx)
        self.pump(120)
        ed = rv.table.indexWidget(idx)
        ed.setFocus()
        c = ed.textCursor()
        c.setPosition(at)
        c.setPosition(at + 6, c.MoveMode.KeepAnchor)
        ed.setTextCursor(c)
        self.take("edit-sel")
        for k in range(1, 6):
            ed.setPlainText(text[:at] + "attic"[:k] + text[at + 6:])
            c = ed.textCursor()
            c.setPosition(at + k)
            ed.setTextCursor(c)
            self.take(f"edit{k}", ms=60)
        rv.text_delegate._finish(ed)
        self.take("edited", ms=400)
        self.mark("save", rv.save_btn)
        rv.save()
        self.take("saved", ms=700)

    def summary(self):
        self.open(BOARD, "summary")
        self.take("summary")
        view = self.w.review.summary.view
        bar = view.verticalScrollBar()
        self.pts["summary_scroll"] = [bar.maximum(), view.width()]
        for k in range(1, 25):                              # a scroll, picture by picture
            x = k / 24
            bar.setValue(round(bar.maximum() * x))
            self.take(f"summary{k:02d}", ms=30)
        self.mark("summary_view", view)

    def ask(self):
        w = self.w
        w.open_library()
        w._arrange()
        lib = w.library
        self.take("ask", ms=500)
        self.mark("question", lib.question)
        self.mark("ask_btn", lib.ask_btn)
        lib.question.setFocus()
        for k in range(1, len(QUESTION) + 1):
            lib.question.setText(QUESTION[:k])
            self.take(f"ask-t{k:02d}", ms=12)
        entries = {Path(e.media).name: e for e in history.load()}
        e = entries[BOARD]
        found = library.passages_of(e, [(s, t, x) for s, t, x, _ in BOARD_LINES], [n for *_, n in BOARD_LINES],
                                    {1: "Helen", 2: "Omar", 3: "Priya"})
        p = found[0]
        hits = [library.Hit(p, 1980.0, BOARD_LINES[4][2], 1.0), library.Hit(p, 1118.0, BOARD_LINES[3][2], 0.9)]
        lib.question.clear()
        turn = {"q": QUESTION, "a": "", "hits": None, "ai": True, "done": False}
        lib.talk = [turn]
        lib._render()
        self.take("ask-search")
        turn["hits"] = hits
        lib._render()
        self.take("ask-found")
        words = ANSWER.split(" ")
        for k in range(1, len(words) + 1):
            part = " ".join(words[:k])
            if part.count("**") % 2:
                part += "**"
            turn["a"] = part
            turn["done"] = k == len(words)
            lib._render()
            self.take(f"ask-a{k:02d}", ms=30)
        doc = lib.view.document()
        c = doc.find("1 · ")
        r = lib.view.cursorRect(c)
        q = lib.view.viewport().mapTo(w, r.center())
        self.pts["moment"] = [q.x() + 60, q.y()]
        self.mark("ask_view", lib.view)
        w._open_moment(e, 1980.0)
        self.pump(900)
        w.review._hide_banner()
        w.review.table.setFocus()
        w.review._on_playing(True)
        for k, (_, a, b) in enumerate(self.heard["board"]):
            w.review._on_position(1980.0 + (a + b) / 2)
            self.take(f"moment{k:02d}", ms=60)
        w.review._on_playing(False)
        lib.talk = []

    def translation(self):
        self.open(LUCIA)
        self.w.review.player.seek(5.2)
        self.pump(200)
        self.w.review._on_position(5.2)
        self.take("lucia")
        self.w.review.show_tab("translation")
        self.pump(200)
        self.w.review._on_position(5.2)
        self.take("translation", ms=500)
        self.mark("export", self.w.export_btn)
        self.mark("tab transcript", self.w.review.tabs._buttons["transcript"])
        self.mark("table", self.w.review.translation.table)

    def export(self):
        from transcriptor.gui.export_dialog import ExportDialog
        w = self.w
        w.review.show_tab("transcript")
        d = ExportDialog(w.review.export_source(), None, False, "docx")
        d.resize(600, 600)
        d.path.setText("C:\\Users\\you\\Documents\\Entrevista con Lucía.docx")
        d.show()
        self.take("export", d, ms=400)
        self.pts["export_size"] = [d.width(), d.height()]

    def dark(self):
        rows = self.w.review
        self.open(MAYA)                                           # corrected by now, as in the scene before
        rows.model.setData(rows.model.index(1, 1), MAYA_LINES[1][2].replace("addict", "attic"))
        rows.save()
        self.pump(700)
        w = self.w
        w.review._on_position(7.4)
        self.take("final-light")
        self.theme.set_mode("dark")
        self.pump(600)
        w.review._hide_banner()
        w.review._on_position(7.4)
        self.take("final-dark", ms=500)


def main():
    s = Shoot()
    only = sys.argv[2:]
    for name in ("start_page", "running", "record", "review", "summary", "ask", "translation", "export", "dark"):
        if not only or name in only:
            getattr(s, name)()
            (OUT / f"plates-{only[0] if only else 'all'}.json").write_text(json.dumps({"pts": s.pts, "size": s.size}, indent=1))
    os._exit(0)


if __name__ == "__main__":
    main()
