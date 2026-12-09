"""Render the Transcriptor promo film (about 56 seconds, 1920x1080, 60 fps) from the real interface.

    QT_QPA_PLATFORM=offscreen python scripts/promo/film.py [out.mp4]

The app is driven step by step (files dropped, a run with live text, the Library, the player, Summary,
Translation, Export, the dark theme); every state is captured and composed with a virtual camera, a
cursor and titles. The soundtrack comes from music.py and is cut to the same beat.
"""

import math
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(HERE))
os.environ.setdefault("QT_SCALE_FACTOR", "3")             # captures sharp enough for close-ups

import music  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

W, H, FPS = 1920, 1080, 60
BEAT = music.BEAT
TB = 34                                                   # the drawn title bar, in window pixels
WIN_W, WIN_H = 1120, 740
TOP = 222                                                 # where the window's top sits under a title

INK = QColor("#1d1d1f")
GREY = QColor("#6e6e73")
PAPER = QColor("#f5f5f7")

# Scenes, in beats (one beat = 0.625 s). Every cut lands on a downbeat of the music.
SCENES = [("intro", 0, 6), ("drop", 6, 14), ("write", 14, 22), ("languages", 22, 30), ("offline", 30, 38),
          ("listen", 38, 46), ("edit", 46, 54), ("summary", 54, 62), ("translate", 62, 70), ("export", 70, 78),
          ("more", 78, 86), ("end", 86, 96)]
TOTAL = 96 * BEAT
FLIP = 2.75                                               # seconds into "more": the switch to dark

DROPPED = [("Interview - Sarah Collins.mp3", "en", 1450), ("Riunione di team.m4a", "it", 2310),
           ("Charlas de café - Episodio 8.mp3", "es", 1985), ("Conférence - Histoire de l'art.mp4", "fr", 3125)]
SPOKEN = {
    "en": ["Thanks for joining us, Sarah. Let's start with the new library downtown.",
           "It's been five years in the making, and honestly, I still can't believe it's open.",
           "What surprised you most on the first day?",
           "The kids. They came straight from school and stayed until closing time.",
           "Some of them read for four hours without looking up once."],
    "it": ["Buongiorno a tutti, iniziamo con gli aggiornamenti della settimana.",
           "Il nuovo sito è quasi pronto: mancano solo le traduzioni."],
    "es": ["Bienvenidos a un nuevo episodio de Charlas de café.",
           "Hoy hablamos de cómo empezar el día con buen pie."],
    "fr": ["Bonjour à tous et bienvenue à cette troisième conférence.",
           "Aujourd'hui, nous allons parler de la peinture impressionniste.",
           "Commençons par un tableau très célèbre : Impression, soleil levant."],
}
NATIVE = {"en": "English", "it": "Italiano", "es": "Español", "fr": "Français"}


# ------------------------------------------------------------------------------------------ easing == #
def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x


def ease(x):                                   # smooth in and out (quintic)
    x = clamp(x)
    return 16 * x ** 5 if x < 0.5 else 1 - (-2 * x + 2) ** 5 / 2


def ease_out(x):
    x = clamp(x)
    return 1 - (1 - x) ** 4


def ease_back(x):                              # a touch of overshoot
    x = clamp(x)
    c1, c3 = 1.4, 2.4
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def lerp(a, b, x):
    return a + (b - a) * x


def keyed(t, keys):
    """Interpolate keyframes [(time, values...)] with smooth easing between each pair."""
    if t <= keys[0][0]:
        return keys[0][1:]
    for (t0, *a), (t1, *b) in zip(keys, keys[1:], strict=False):
        if t <= t1:
            x = ease((t - t0) / (t1 - t0)) if t1 > t0 else 1
            return tuple(lerp(p, q, x) for p, q in zip(a, b, strict=True))
    return keys[-1][1:]


def mix_color(a: QColor, b: QColor, x: float) -> QColor:
    return QColor(int(lerp(a.red(), b.red(), x)), int(lerp(a.green(), b.green(), x)),
                  int(lerp(a.blue(), b.blue(), x)), int(lerp(a.alpha(), b.alpha(), x)))


def top_cam(cx, z, top=TOP):
    """A camera that keeps the window's top edge at *top* (under the title) at zoom *z*."""
    return (cx, (H / 2 - top) / z, z)


OVERVIEW = top_cam(WIN_W / 2, 1.04)


# ------------------------------------------------------------------------------------------ the app == #
class Stage:
    """The real main window, driven into each state the film needs, and captured."""

    def __init__(self):
        import screenshots as shots
        from PySide6.QtWidgets import QApplication  # noqa: F401

        from transcriptor import config
        from transcriptor.gui import queue as Q
        from transcriptor.gui.app import create_app
        from transcriptor.gui.main_window import MainWindow
        from transcriptor.gui.theme import theme

        self.Q, self.theme, self.shots = Q, theme, shots
        scratch = Path(tempfile.mkdtemp())
        config.config_dir = lambda: scratch
        os.environ["TRANSCRIPTOR_DATA_DIR"] = str(scratch)
        self.media = scratch / "Media"
        self.media.mkdir()
        right = list(shots.LINES)
        start, end, text, who = right[3]
        shots.LINES[3] = (start, end, text.replace("fotos", "photos"), who)   # a word Whisper misheard
        shots.UNSURE = ("desván", "photos")
        shots.seed_history(self.media)
        shots.LINES[:] = right
        shots.seed_translation(self.media / shots.INTERVIEW)
        self.app = create_app([])
        cfg = config.AppConfig(theme="light", accent="#0067C0", formats=["txt", "srt"])
        theme.start(self.app, "light", cfg.accent)
        self.app.setFont(QFont(theme.font_family, 10))
        win = self.win = MainWindow(cfg)
        win.resize(WIN_W, WIN_H)
        win.move(0, 0)
        win.show()
        self.toast = win.toast.show_message
        win.toast.show_message = lambda *a, **k: None       # toasts animate in real time: leave them out
        win._record_history = lambda *a, **k: None          # keep the Library as seeded
        win.helper.after_transcribing = lambda *a, **k: None
        self.pump(600)
        self.image = None
        self.dialog = None
        self.dialog_image = None
        self.done = set()
        self.pts = {}
        self.measure()

    def measure(self):
        """Read every place the cursor will go from the real layout, before filming, so nothing jumps."""
        from PySide6.QtWidgets import QScrollArea
        w, shots, pts = self.win, self.shots, self.pts
        pts["run"] = self.at(w.run_btn)
        pts["queue"] = self.at(w.queue, 0.5, 0.42)
        pts["settings"] = self.at(w.settings_btn)
        w.show_page(1)
        self.pump(200)
        pts["library"] = self.at(w.history_tab)
        for name in (shots.INTERVIEW, shots.BOARD):
            pts[name] = self.row_point(name)
        self.open_row(shots.INTERVIEW)
        self.pump(1200)
        self.show_tab("transcript")
        self.pump(200)
        rv = w.review
        for name in ("transcript", "summary", "translation"):
            pts["tab-" + name] = self.tab_point(name)
        pts["export"] = self.at(w.export_btn)
        pts["abuelo"] = self.word_point(1, "abuelo")
        pts["photos"] = self.word_point(3, "photos")
        pts["slider"] = self.rect_in_window(rv.slider)
        pts["body"] = self.rect_in_window(w.body)
        rv.save_bar.show()
        self.pump(150)
        pts["save"] = self.at(rv.save_btn)
        rv.save_bar.hide()
        self.pump(100)
        w.open_settings()
        self.pump(900)
        panel = w.settings_panel
        pts["panel"] = self.rect_in_window(panel)
        pts["panel_x"] = panel.x()
        scroll = self.settings_scroll = panel.findChild(QScrollArea)
        scroll.ensureWidgetVisible(panel.appearance, 0, 80)
        self.pump(150)
        pts["appearance_scroll"] = scroll.verticalScrollBar().value()
        pts["dark"] = self.at(panel.appearance._buttons["dark"])
        scroll.verticalScrollBar().setValue(0)
        w.close_settings()
        self.pump(900)
        w.show_live()
        w.show_page(0)
        self.pump(300)
        self.done.clear()

    # -- plumbing --
    def pump(self, ms):
        end = time.time() + ms / 1000
        while time.time() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.app.processEvents()

    def capture(self):
        if self.win.reviewing:                    # "no speakers found": only true on this headless machine
            self.win.review._hide_banner()
            self.app.processEvents()
        self.image = self.win.grab().toImage()
        if self.dialog is not None:
            self.dialog_image = self.dialog.grab().toImage()

    def once(self, key, fn, ms=60):
        """Run step *key* once (frames arrive in order), then capture the window."""
        if key in self.done:
            return False
        self.done.add(key)
        fn()
        self.pump(ms)
        self.capture()
        return True

    def at(self, widget, x=0.5, y=0.5):
        """A point on *widget*, in film window coordinates (title bar included)."""
        from PySide6.QtCore import QPoint
        p = widget.mapTo(self.win, QPoint(int(widget.width() * x), int(widget.height() * y)))
        return (p.x(), p.y() + TB)

    def rect_in_window(self, widget):
        from PySide6.QtCore import QPoint
        p = widget.mapTo(self.win, QPoint(0, 0))
        return QRectF(p.x(), p.y() + TB, widget.width(), widget.height())

    # -- the run --
    def path(self, name):
        return Path("C:/Users/you/Recordings") / name

    def drop_hover(self, on):
        o = self.win.drop_overlay
        if on:
            o.setGeometry(self.win.centralWidget().rect())
            o.raise_()
            o.show()
        else:
            o.hide()

    def add_dropped(self):
        self.win.drop_overlay.hide()
        self.win.add_paths([self.path(n) for n, _, _ in DROPPED])

    def start_run(self):
        w = self.win
        w.runner._thread = type("T", (), {"is_alive": lambda s: True})()
        w.last_out_dir = self.media
        w.model.reset_all()
        w.transcript.clear_all()
        w.t0 = time.time()
        w.completed = False
        w.loading = w.downloading = False
        w.settings_panel.set_locked(True)
        w.run_btn.setProperty("variant", "danger")
        w.run_btn.setText("Stop")
        w.run_btn.set_icon_name("stop", "#FFFFFF")
        w.run_btn.style().unpolish(w.run_btn)
        w.run_btn.style().polish(w.run_btn)
        w.queue.set_spinning(True)

    def stats(self, frac, left):
        self.win.bar.setValue(int(frac * 1000))
        self.win.stats_label.setText(f"{frac * 100:.0f}%   ·   about {left} left")

    def file_start(self, i):
        name, lang, length = DROPPED[i]
        w = self.win
        w.on_event("file_start", {"media": self.path(name), "name": name})
        w.on_event("info", {"language": lang, "probability": 0.99 if lang == "en" else 0.97, "duration": length})
        self.stats(i / 4 + 0.01, ["9m 40s", "7m 05s", "4m 30s", "2m 10s"][i])

    def segment(self, i, k):
        name, lang, length = DROPPED[i]
        lines = SPOKEN[lang]
        pct = (k + 1) / (len(lines) + 1) * 100
        start = [3.2, 9.8, 16.4, 21.0, 27.5][k]
        self.win.on_event("segment", {"pct": pct, "start": start, "text": lines[k]})
        self.stats((i + pct / 100) / 4, ["9m 10s", "6m 40s", "4m 05s", "1m 40s"][i])

    def file_done(self, i):
        name, lang, length = DROPPED[i]
        out = self.media / (Path(name).stem + ".txt")
        out.write_text("\n".join(SPOKEN[lang]), encoding="utf-8")
        self.win.on_event("file_done", {"media": self.path(name), "path": str(out), "paths": [str(out)]})
        self.stats((i + 1) / 4, ["7m 20s", "5m 00s", "2m 30s", "0s"][i])

    def finish_run(self):
        w = self.win
        self.file_done(3)
        w.runner._thread = None
        w.completed = False                       # nothing left to run: don't start the real engine
        w.on_finished()
        w.status_label.setText("Finished in 9m 52s")          # what the app says when a run ends
        w.stats_label.setText("")
        w.bar.setValue(1000)
        w.queue.set_spinning(False)

    # -- the Library and a finished transcript --
    def library(self):
        self.win.show_page(1)

    def history_row(self, name):
        m = self.win.history.model
        for r, (kind, value) in enumerate(m.rows):
            if kind == "entry" and Path(value.media).name == name:
                return m.index(r)
        raise KeyError(name)

    def open_row(self, name):
        self.win.history.view.setCurrentIndex(self.history_row(name))

    def row_point(self, name, x=0.35):
        view = self.win.history.view
        rect = view.visualRect(self.history_row(name))
        from PySide6.QtCore import QPoint
        p = view.viewport().mapTo(self.win, QPoint(int(rect.left() + rect.width() * x), rect.center().y()))
        return (p.x(), p.y() + TB)

    def tab_point(self, name):
        return self.at(self.win.review.tabs._buttons[name])

    def word_point(self, row, word):
        """Roughly where *word* is drawn in line *row* of the open transcript."""
        rv = self.win.review
        table = rv.table
        idx = rv.model.index(row, 1)
        rect = table.visualRect(idx)
        text = rv.model.rows[row]["text"]
        fm = QFontMetricsF(table.font())
        before = text[: text.index(word)]
        from PySide6.QtCore import QPoint
        x = rect.left() + 10 + fm.horizontalAdvance(before) + fm.horizontalAdvance(word) / 2
        p = table.viewport().mapTo(self.win, QPoint(int(x), rect.top() + 18))
        return (p.x(), p.y() + TB)

    def play_at(self, seconds, playing=True):
        rv = self.win.review
        rv._on_position(seconds)
        rv._on_playing(playing)

    def show_tab(self, name):
        rv = self.win.review
        if name == "translation":
            self.win.cfg.translate_to = "en"
        rv.show_tab(name)
        if name == "translation":
            rv.translation.refresh()
        rv._hide_banner()

    def open_export(self):
        from transcriptor.gui.export_dialog import ExportDialog
        d = ExportDialog(self.win.review.export_source(), None, False, "docx")
        d.resize(600, 560)
        d.path.setText(r"C:\Users\you\Documents\Entrevista con Lucía.docx")
        d.show()
        self.dialog = d

    def close_export(self):
        if self.dialog is not None:
            self.dialog.close()
        self.dialog = None
        self.dialog_image = None

    def dark(self):
        self.theme.set_mode("dark")
        self.win.settings_panel.appearance.set_value("dark")

    # -- correcting a word --
    def slider_point(self, seconds, length=30.0):
        r = self.pts["slider"]
        return (r.left() + 9 + (r.width() - 18) * seconds / length, r.center().y())

    def begin_edit(self, row, word):
        rv = self.win.review
        idx = rv.model.index(row, 1)
        text = rv.model.rows[row]["text"]
        at = text.index(word)
        rv.table.setCurrentIndex(idx)
        rv.text_delegate.last_char = at + len(word)
        rv.table.edit(idx)
        self.pump(80)
        ed = self.editor = rv.table.indexWidget(idx)
        ed.setFocus()
        cur = ed.textCursor()
        cur.setPosition(at)
        cur.setPosition(at + len(word), cur.MoveMode.KeepAnchor)
        ed.setTextCursor(cur)
        self.edit_text, self.edit_at, self.edit_len = text, at, len(word)

    def type_into(self, typed):
        ed, text, at = self.editor, self.edit_text, self.edit_at
        ed.setPlainText(text[:at] + typed + text[at + self.edit_len:])
        cur = ed.textCursor()
        cur.setPosition(at + len(typed))
        ed.setTextCursor(cur)

    def commit_edit(self):
        self.win.review.text_delegate._finish(self.editor)
        self.editor = None

    def save(self):
        w = self.win
        w.toast.show_message = self.toast                  # the real "Saved" message, this once
        w.review.save()
        w.toast.show_message = lambda *a, **k: None

    # -- settings --
    def open_settings(self):
        w = self.win
        w.open_settings()
        w._flyout_anim.stop()
        w.settings_panel.move(w.centralWidget().width(), 12)

    def slide_settings(self, k):
        w = self.win
        start = w.centralWidget().width()
        w.settings_panel.move(int(lerp(start, self.pts["panel_x"], k)), 12)


# ------------------------------------------------------------------------------------------ drawing == #
class Painter:
    def __init__(self):
        from PySide6.QtGui import QFontDatabase  # noqa: F401
        self.icon = QImage(str(ROOT / "assets" / "icon.png"))
        self.shadow = self._shadow()

    @staticmethod
    def font(size, weight=QFont.Bold, display=True):
        f = QFont("Inter Display" if display else "Inter")
        f.setPixelSize(int(size))
        f.setWeight(weight)
        f.setLetterSpacing(QFont.PercentageSpacing, 98 if size >= 48 else 100)
        f.setHintingPreference(QFont.PreferNoHinting)
        return f

    def _shadow(self):
        """A soft drop shadow for the window, blurred once."""
        from scipy.ndimage import gaussian_filter
        pad = 90
        w, h = WIN_W + 2 * pad, WIN_H + TB + 2 * pad
        a = np.zeros((h, w), np.float32)
        a[pad + 18:pad + WIN_H + TB + 18, pad:pad + WIN_W] = 1
        a = gaussian_filter(a, 34) * 0.28 + gaussian_filter(a, 6) * 0.10
        img = np.zeros((h, w, 4), np.uint8)
        img[..., 3] = (np.clip(a, 0, 1) * 255).astype(np.uint8)
        q = QImage(img.data, w, h, w * 4, QImage.Format_ARGB32).copy()
        return q, pad

    # -- background --
    def background(self, p, base: QColor, glow=True):
        p.fillRect(0, 0, W, H, base)
        if glow and base.lightness() > 128:
            g = QRadialGradient(W * 0.5, H * 0.35, W * 0.7)
            g.setColorAt(0, QColor(255, 255, 255, 200))
            g.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillRect(0, 0, W, H, g)

    # -- the window --
    def window(self, p, img, cam, opacity=1.0, dark=False, dim=0.0, lift=0.0, pressed=()):
        cx, cy, z = cam
        p.save()
        p.setOpacity(opacity)
        p.translate(W / 2, H / 2 + lift)
        p.scale(z, z)
        p.translate(-cx, -cy)
        shadow, pad = self.shadow
        p.drawImage(QRectF(-pad, -pad, shadow.width(), shadow.height()), shadow)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, WIN_W, WIN_H + TB), 10, 10)
        p.setClipPath(clip)
        bar = QColor("#202020") if dark else QColor("#f3f3f3")
        p.fillRect(QRectF(0, 0, WIN_W, TB), bar)
        self._controls(p, dark)
        p.drawImage(QRectF(0, TB, WIN_W, WIN_H), img)
        for rect, k in pressed:
            self._press(p, img, rect, k, dark)
        if dim > 0:
            p.fillRect(QRectF(0, 0, WIN_W, WIN_H + TB), QColor(0, 0, 0, int(90 * dim)))
        p.setClipping(False)
        p.setPen(QPen(QColor(0, 0, 0, 40 if not dark else 90), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(0, 0, WIN_W, WIN_H + TB), 10, 10)
        p.restore()

    def _controls(self, p, dark):
        ink = QColor("#e8e8e8") if dark else QColor("#1f1f1f")
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(ink, 1.1))
        y = TB / 2
        x = WIN_W - 46 * 3 + 23                       # minimise, maximise, close
        p.drawLine(QPointF(x - 5, y), QPointF(x + 5, y))
        x += 46
        p.drawRect(QRectF(x - 5, y - 5, 10, 10))
        x += 46
        p.drawLine(QPointF(x - 5, y - 5), QPointF(x + 5, y + 5))
        p.drawLine(QPointF(x - 5, y + 5), QPointF(x + 5, y - 5))
        p.drawImage(QRectF(12, y - 8, 16, 16), self.icon)
        p.setFont(self.font(12, QFont.Normal, display=False))
        p.drawText(QRectF(36, 0, 300, TB), Qt.AlignVCenter, "Transcriptor")
        p.restore()

    def dialog(self, p, img, cam, center, scale=1.0, opacity=1.0, size=(600, 560)):
        cx, cy, z = cam
        p.save()
        p.setOpacity(opacity)
        p.translate(W / 2, H / 2)
        p.scale(z, z)
        p.translate(-cx, -cy)
        p.translate(*center)
        p.scale(scale, scale)
        w, h = size
        r = QRectF(-w / 2, -h / 2, w, h)
        for i in range(14, 0, -1):                     # shadow
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 5))
            p.drawRoundedRect(r.adjusted(-i * 2, -i * 2 + 10, i * 2, i * 2 + 10), 14 + i, 14 + i)
        clip = QPainterPath()
        clip.addRoundedRect(r, 10, 10)
        p.setClipPath(clip)
        p.drawImage(r, img)
        p.restore()

    # -- cursor --
    def cursor(self, p, cam, pos, opacity=1.0, press=0.0):
        if opacity <= 0:
            return
        cx, cy, z = cam
        x = W / 2 + (pos[0] - cx) * z
        y = H / 2 + (pos[1] - cy) * z
        s = 1.35 * (0.55 + 0.45 * z) * (1 - 0.12 * press)
        path = QPainterPath()
        pts = [(0, 0), (0, 17), (4.2, 13.2), (7.2, 20), (9.6, 19), (6.7, 12.3), (12.2, 12.3)]
        path.moveTo(*pts[0])
        for q in pts[1:]:
            path.lineTo(*q)
        path.closeSubpath()
        p.save()
        p.setOpacity(opacity)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(x, y)
        p.scale(s, s)
        p.translate(1.0, 1.6)
        p.fillPath(path, QColor(0, 0, 0, 50))
        p.translate(-1.0, -1.6)
        p.setPen(QPen(QColor("#000000"), 1.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#ffffff"))
        p.drawPath(path)
        p.restore()

    def _press(self, p, img, rect, k, dark):
        """A button pushed in: it dips a little and darkens, then springs back."""
        if k <= 0:
            return
        sc = img.width() / WIN_W
        src = QRectF(rect.left() * sc, (rect.top() - TB) * sc, rect.width() * sc, rect.height() * sc)
        edge = img.pixelColor(int(max(src.left() - 3 * sc, 0)), int(src.center().y()))
        p.save()
        path = QPainterPath()
        path.addRoundedRect(rect, 7, 7)
        p.fillPath(path, edge)
        p.translate(rect.center())
        f = 1 - 0.045 * k
        p.scale(f, f)
        p.translate(-rect.center())
        p.drawImage(rect, img, src)
        p.fillPath(path, QColor(255, 255, 255, int(40 * k)) if dark else QColor(0, 0, 0, int(26 * k)))
        p.restore()

    def ripple(self, p, cam, pos, age, color=QColor(0, 103, 192)):
        """A soft ring that spreads from the click and fades."""
        if not 0 <= age <= 0.6:
            return
        cx, cy, z = cam
        x = W / 2 + (pos[0] - cx) * z
        y = H / 2 + (pos[1] - cy) * z
        k = ease_out(age / 0.6)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        fill = QColor(color)
        fill.setAlpha(int(46 * (1 - k)))
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        r = (6 + 16 * k) * z
        p.drawEllipse(QPointF(x, y), r, r)
        ring = QColor(color)
        ring.setAlpha(int(150 * (1 - k) ** 1.5))
        p.setPen(QPen(ring, 1.6 * z))
        p.setBrush(Qt.NoBrush)
        r = (8 + 30 * k) * z
        p.drawEllipse(QPointF(x, y), r, r)
        p.restore()

    def scrim(self, p, base: QColor, strength):
        """Fades the interface out under the title so the words stay easy to read."""
        if strength <= 0:
            return
        g = QLinearGradient(0, 0, 0, 300)
        a = QColor(base)
        a.setAlphaF(0.94 * strength)
        b = QColor(base)
        b.setAlphaF(0.82 * strength)
        c = QColor(base)
        c.setAlphaF(0)
        g.setColorAt(0, a)
        g.setColorAt(0.55, b)
        g.setColorAt(1, c)
        p.fillRect(0, 0, W, 300, g)

    # -- type --
    def title(self, p, text, t, start, end=None, y=112, size=70, color=INK, weight=QFont.Bold, stagger=0.06):
        """Words rise and fade in one after another; all fade up together at *end*."""
        if t < start:
            return
        out = 0.0 if end is None else clamp((t - end) / 0.35)
        if out >= 1:
            return
        f = self.font(size, weight)
        fm = QFontMetricsF(f)
        words = text.split(" ")
        space = fm.horizontalAdvance(" ")
        widths = [fm.horizontalAdvance(w) for w in words]
        x = W / 2 - (sum(widths) + space * (len(words) - 1)) / 2
        p.save()
        p.setFont(f)
        p.setRenderHint(QPainter.TextAntialiasing)
        for i, (w, wd) in enumerate(zip(words, widths, strict=True)):
            k = ease_out((t - start - i * stagger) / 0.6)
            a = k * (1 - ease(out))
            if a > 0:
                c = QColor(color)
                c.setAlphaF(c.alphaF() * a)
                p.setPen(c)
                dy = (1 - k) * size * 0.42 - ease(out) * 14
                p.drawText(QPointF(x, y + fm.ascent() / 2 - fm.descent() / 2 + dy), w)
            x += wd + space
        p.restore()

    def text(self, p, text, t, start, end=None, y=170, size=30, color=GREY, weight=QFont.Medium):
        if t < start:
            return
        out = 0.0 if end is None else clamp((t - end) / 0.35)
        k = ease_out((t - start) / 0.7)
        a = k * (1 - ease(out))
        if a <= 0:
            return
        f = self.font(size, weight, display=size >= 40)
        p.save()
        p.setFont(f)
        c = QColor(color)
        c.setAlphaF(c.alphaF() * a)
        p.setPen(c)
        fm = QFontMetricsF(f)
        dy = (1 - k) * 16 - ease(out) * 10
        p.drawText(QRectF(0, y - fm.height() / 2 + dy, W, fm.height()), Qt.AlignCenter, text)
        p.restore()

    def files(self, p, cam, pos, t, gone=0.0):
        """The little stack of recordings carried by the cursor."""
        if gone >= 1:
            return
        cx, cy, z = cam
        x = W / 2 + (pos[0] - cx) * z
        y = H / 2 + (pos[1] - cy) * z
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(x + 18 * z, y + 22 * z)
        p.scale(z * (1 - 0.4 * gone), z * (1 - 0.4 * gone))
        p.setOpacity(1 - gone)
        for i, (name, _lang, _len) in reversed(list(enumerate(DROPPED))):
            p.save()
            p.translate(i * 7, i * 9)
            p.rotate((i - 1.5) * 2.2)
            r = QRectF(0, 0, 250, 46)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 28))
            p.drawRoundedRect(r.translated(0, 4), 10, 10)
            p.setBrush(QColor("#ffffff"))
            p.setPen(QPen(QColor(0, 0, 0, 30), 1))
            p.drawRoundedRect(r, 10, 10)
            p.setBrush(QColor("#0067C0") if name.endswith((".mp3", ".m4a")) else QColor("#8e44ad"))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(10, 9, 28, 28), 7, 7)
            self._note(p, QPointF(24, 23), name.endswith(".mp4"))
            p.setPen(INK)
            p.setFont(self.font(13, QFont.Medium, display=False))
            fm = QFontMetricsF(p.font())
            p.drawText(QRectF(48, 0, 196, 46), Qt.AlignVCenter, fm.elidedText(name, Qt.ElideRight, 192))
            p.restore()
        if t >= 0:
            badge = QRectF(232, -10, 26, 26)
            p.setBrush(QColor("#0067C0"))
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawEllipse(badge)
            p.setPen(QColor("#ffffff"))
            p.setFont(self.font(13, QFont.Bold, display=False))
            p.drawText(badge, Qt.AlignCenter, str(len(DROPPED)))
        p.restore()

    @staticmethod
    def _note(p, c, video=False):
        p.save()
        p.setPen(QPen(QColor("#ffffff"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        if video:
            path = QPainterPath()
            path.moveTo(c.x() - 4, c.y() - 6)
            path.lineTo(c.x() + 6, c.y())
            path.lineTo(c.x() - 4, c.y() + 6)
            path.closeSubpath()
            p.setBrush(QColor("#ffffff"))
            p.drawPath(path)
        else:
            for dx in (-5, -1, 3, 7):
                h = {-5: 4, -1: 9, 3: 6, 7: 3}[dx]
                p.drawLine(QPointF(c.x() + dx - 1, c.y() - h), QPointF(c.x() + dx - 1, c.y() + h))
        p.restore()

    def wifi_off(self, p, center, size, t, color=INK):
        """The Wi-Fi symbol, then a line drawn through it."""
        x, y = center
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        appear = ease_out(t / 0.6)
        p.setOpacity(appear)
        p.translate(x, y + (1 - appear) * 24)
        pen = QPen(color, size * 0.085, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        for r in (0.95, 0.66, 0.37):
            rr = size * r
            p.drawArc(QRectF(-rr, -rr + size * 0.42, rr * 2, rr * 2), 45 * 16, 90 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(0, size * 0.36), size * 0.075, size * 0.075)
        k = ease((t - 0.7) / 0.45)
        if k > 0:
            a = QPointF(-size * 0.62, -size * 0.55)
            b = QPointF(size * 0.62, size * 0.55)
            end = a + (b - a) * k
            p.setPen(QPen(PAPER, size * 0.2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(a, end)
            p.setPen(QPen(color, size * 0.085, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(a, end)
        p.restore()

    def download_card(self, p, t):
        """A model download that finishes once, then says it is ready offline."""
        card = QRectF(W / 2 - 400, 470, 800, 170)
        rise = ease_out(t / 0.6)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(rise)
        p.translate(0, (1 - rise) * 40)
        for i in range(12, 0, -1):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 4))
            p.drawRoundedRect(card.adjusted(-i * 2, -i * 2 + 12, i * 2, i * 2 + 12), 24 + i, 24 + i)
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(card, 24, 24)
        prog = ease((t - 0.4) / 1.35)
        ready = ease_out((t - 1.85) / 0.4)
        blue, green = QColor("#0067C0"), QColor("#1a7f37")
        circle = QRectF(card.left() + 40, card.top() + 45, 80, 80)
        p.setBrush(mix_color(QColor("#e8f1fb"), QColor("#e6f4ea"), ready))
        p.drawEllipse(circle)
        c = circle.center()
        ink = mix_color(blue, green, ready)
        p.setPen(QPen(ink, 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if ready < 0.5:
            p.setOpacity(rise * (1 - ready * 2))
            p.drawLine(QPointF(c.x(), c.y() - 18), QPointF(c.x(), c.y() + 14))
            p.drawLine(QPointF(c.x() - 12, c.y() + 3), QPointF(c.x(), c.y() + 15))
            p.drawLine(QPointF(c.x() + 12, c.y() + 3), QPointF(c.x(), c.y() + 15))
            p.drawLine(QPointF(c.x() - 16, c.y() + 24), QPointF(c.x() + 16, c.y() + 24))
        else:
            p.setOpacity(rise * (ready - 0.5) * 2)
            k = ease_back((ready - 0.5) * 2)
            p.drawPolyline([QPointF(c.x() - 16 * k, c.y() + 1), QPointF(c.x() - 4 * k, c.y() + 13 * k),
                            QPointF(c.x() + 18 * k, c.y() - 12 * k)])
        p.setOpacity(rise)
        left = card.left() + 150
        p.setPen(INK)
        p.setFont(self.font(30, QFont.DemiBold, display=True))
        p.drawText(QPointF(left, card.top() + 72), "Speech model  ·  Balanced")
        p.setFont(self.font(21, QFont.Medium, display=False))
        p.setPen(mix_color(GREY, green, ready))
        sub = "Ready. Works without internet." if ready > 0.5 else f"Downloading once  ·  {prog * 1.6:.1f} of 1.6 GB"
        p.drawText(QPointF(left, card.top() + 108), sub)
        bar = QRectF(left, card.top() + 128, card.width() - 190, 8)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#e5e5ea"))
        p.drawRoundedRect(bar, 4, 4)
        p.setBrush(ink)
        p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * prog, bar.height()), 4, 4)
        p.restore()


# ------------------------------------------------------------------------------------------- scenes == #
class Click:
    """A mouse click: where, when, what gets pressed, and what it does (just after the press)."""

    def __init__(self, at, point, rect=None, action=None, wait=80, after=None):
        self.at, self.point, self.rect, self.action, self.wait, self.after = at, point, rect, action, wait, after


def arc(t, keys, bend=0.12):
    """The cursor's path: smooth stops, and a gentle curve between them, like a hand on a mouse."""
    if t <= keys[0][0]:
        return keys[0][1:]
    for (t0, x0, y0), (t1, x1, y1) in zip(keys, keys[1:], strict=False):
        if t <= t1:
            k = ease((t - t0) / (t1 - t0)) if t1 > t0 else 1
            x, y = lerp(x0, x1, k), lerp(y0, y1, k)
            dx, dy = x1 - x0, y1 - y0
            bow = math.sin(math.pi * k) * bend
            return (x - dy * bow, y + dx * bow)
    return keys[-1][1:]


class Film:
    def __init__(self):
        self.stage = Stage()
        self.paint = Painter()
        self.clicks = []                    # film times of mouse clicks, for the soundtrack
        self.cam = OVERVIEW
        self.vel = (0.0, 0.0, 0.0)
        self.cursor_pos = (WIN_W + 200, WIN_H + 200)
        self.scene_start = 0.0
        self.base = PAPER

    # -- camera --
    def follow(self, pos, z, lead=(0, 0)):
        """A camera centred on *pos* at zoom *z*, kept inside the window where it can be."""
        cx, cy = pos[0] + lead[0], pos[1] + lead[1]
        hw, hh = W / 2 / z, H / 2 / z
        full_w, full_h = WIN_W, WIN_H + TB
        m = 40
        cx = WIN_W / 2 if 2 * hw >= full_w + 2 * m else clamp(cx, hw - m, full_w - hw + m)
        cy = full_h / 2 if 2 * hh >= full_h + 2 * m else clamp(cy, hh - m - 60, full_h - hh + m)
        return (cx, cy, z)

    def steer(self, target, snap=False, stiffness=5.5):
        """Glide the camera toward *target* like a spring: no sudden stops, no wobble."""
        if snap:
            self.cam, self.vel = target, (0.0, 0.0, 0.0)
            return target
        dt = 1 / FPS
        k = stiffness
        cam, vel = [], []
        for x, v, goal in zip(self.cam, self.vel, target, strict=True):
            a = (goal - x) * k * k - 2 * k * v
            v += a * dt
            cam.append(x + v * dt)
            vel.append(v)
        self.cam, self.vel = tuple(cam), tuple(vel)
        return self.cam

    def punch(self, cam, t, clicks):
        """The camera leans in a touch on every click."""
        bump = 0.0
        for c in clicks:
            u = (t - c.at) / 0.45
            if 0 <= u <= 1:
                bump = max(bump, math.sin(math.pi * u) * (1 - u) ** 0.5)
        return (cam[0], cam[1], cam[2] * (1 + 0.01 * bump))

    # -- clicks --
    def run_clicks(self, t, clicks):
        """Perform each click's action once, just after the button is pressed. Returns (pressed, press)."""
        s = self.stage
        pressed, press = [], 0.0
        for i, c in enumerate(clicks):
            key = f"{self.scene}-click-{i}"
            if t >= c.at and key + "-heard" not in s.done:
                s.done.add(key + "-heard")
                self.clicks.append(self.scene_start + c.at)
            k = 1 - clamp(abs(t - (c.at + 0.02)) / 0.11)
            press = max(press, k)
            if c.rect is not None and k > 0:
                pressed.append((c.rect, k))
            if c.action and t >= c.at + 0.12:
                if s.once(key, c.action, c.wait) and c.after:
                    c.after()
        return pressed, press

    def ripples(self, p, cam, t, clicks):
        for c in clicks:
            self.paint.ripple(p, cam, c.point, t - c.at)

    def scrim_for(self, cam, t=0.0, shown=(0.0, None)):
        """How much to fade the interface under the title: only while a title is on screen, and only as much
        as the window reaches into the title area."""
        cx, cy, z = cam
        top = H / 2 - cy * z
        start, end = shown
        on = clamp((t - start + 0.15) / 0.3) * (1.0 if end is None else 1 - clamp((t - end) / 0.4))
        return clamp((TOP + 6 - top) / 70) * on

    # -- scenes: draw(p, t, d), t seconds into the scene of length d --
    def intro(self, p, t, d):
        P = self.paint
        P.background(p, QColor("#ffffff"), glow=False)
        out = ease((t - (d - 0.45)) / 0.45)
        k = ease_back((t - 0.15) / 0.75)
        a = clamp((t - 0.15) / 0.4) * (1 - out)
        size = 190 * (0.82 + 0.18 * k)
        p.save()
        p.setOpacity(a)
        y = 430 - 40 * ease((t - 1.0) / 0.7) - out * 30
        p.drawImage(QRectF(W / 2 - size / 2, y - size / 2, size, size), P.icon)
        p.restore()
        P.title(p, "Meet Transcriptor.", t, 1.15, d - 0.45, y=615, size=92)
        P.text(p, "Your recordings, as text. Right on your computer.", t, 1.75, d - 0.45, y=705, size=34)

    def drop(self, p, t, d):
        s, P = self.stage, self.paint
        if not s.image:
            s.capture()
        run = s.at(s.win.run_btn)
        target = s.at(s.win.queue, 0.5, 0.42)
        if t >= 1.75:
            s.once("hover", lambda: s.drop_hover(True))
        if t >= 2.45:
            s.once("dropped", s.add_dropped, 120)
            if "drop-heard" not in s.done:
                s.done.add("drop-heard")
                self.clicks.append(self.scene_start + 2.45)
        far = (WIN_W + 300, WIN_H + 120)
        pos = arc(t, [(0.7, *far), (2.3, *target), (2.75, *target), (4.4, run[0] - 6, run[1] + 4),
                      (d, run[0] - 6, run[1] + 4)], bend=0.1)
        enter = ease_out(t / 0.8)
        if t < 1.35:
            goal = OVERVIEW
        elif t < 2.9:
            goal = self.follow(pos, 1.32, lead=(-40, 0))
        else:
            goal = self.follow(((run[0] + target[0]) / 2, (run[1] + target[1]) / 2 - 40), 1.34)
        cam = self.steer(goal, snap=self.first)
        P.background(p, PAPER)
        P.window(p, s.image, cam, opacity=enter, lift=(1 - enter) * 140)
        P.scrim(p, PAPER, self.scrim_for(cam, t, (0.3, 2.5)))
        P.title(p, "Drop in any recording.", t, 0.3, 2.5)
        P.text(p, "Audio or video, any length. Or paste a video link.", t, 0.85, 2.5)
        if t > 0.7 and t < 2.8:
            P.files(p, cam, pos, t, clamp((t - 2.45) / 0.3))
        P.cursor(p, cam, pos, opacity=clamp((t - 0.7) / 0.2))
        self.cursor_pos = pos

    def write(self, p, t, d):
        s, P = self.stage, self.paint
        run = s.at(s.win.run_btn)
        clicks = [Click(0.35, run, s.rect_in_window(s.win.run_btn),
                        lambda: (s.start_run(), s.file_start(0)), 80)]
        pressed, press = self.run_clicks(t, clicks)
        for k, at in enumerate((0.95, 1.6, 2.3, 3.05, 3.8)):
            if t >= at:
                s.once(f"en{k}", lambda k=k: s.segment(0, k), 40)
        area = s.rect_in_window(s.win.transcript)
        newest = len([a for a in (0.95, 1.6, 2.3, 3.05, 3.8) if t >= a])
        pos = arc(t, [(0, *self.cursor_pos), (0.3, *run), (0.75, *run), (1.6, run[0] + 160, run[1] + 120)])
        if t < 0.7:
            queue = s.at(s.win.queue, 0.5, 0.42)
            goal = self.follow(((run[0] + queue[0]) / 2, (run[1] + queue[1]) / 2 - 40), 1.34)
        else:
            goal = (area.left() + 330, area.top() + 120 + 27 * newest, 2.0)
        cam = self.punch(self.steer(goal, stiffness=4.2 if t > 0.7 else 5.5), t, clicks)
        P.background(p, PAPER)
        P.window(p, s.image, cam, pressed=pressed)
        self.ripples(p, cam, t, clicks)
        P.scrim(p, PAPER, self.scrim_for(cam, t, (0.9, 3.2)))
        P.title(p, "Watch it write.", t, 0.9, 3.2)
        P.text(p, "Every word appears as it's heard.", t, 1.4, 3.2)
        P.cursor(p, cam, pos, opacity=1 - clamp((t - 0.9) / 0.4), press=press)

    def languages(self, p, t, d):
        s, P = self.stage, self.paint
        plan = [(0.15, "done", 0), (0.5, "start", 1), (0.8, "seg", (1, 0)), (1.25, "seg", (1, 1)),
                (1.65, "done", 1), (1.9, "start", 2), (2.2, "seg", (2, 0)), (2.65, "seg", (2, 1)),
                (3.05, "done", 2), (3.3, "start", 3), (3.6, "seg", (3, 0)), (4.0, "seg", (3, 1)),
                (4.4, "seg", (3, 2))]
        for at, kind, arg in plan:
            if t >= at:
                fn = {"done": s.file_done, "start": s.file_start}.get(kind)
                s.once(f"lang-{kind}-{arg}", (lambda a=arg, f=fn: f(a)) if fn else (lambda a=arg: s.segment(*a)), 40)
        area = s.rect_in_window(s.win.transcript)
        goal = (WIN_W / 2 + 30, (WIN_H + TB) / 2 + 40 - 30 * ease(t / d), 1.3) if t > 0.2 else self.cam
        cam = self.steer(goal, stiffness=3.6)
        P.background(p, PAPER)
        P.window(p, s.image, cam)
        P.scrim(p, PAPER, self.scrim_for(cam, t, (0.35, None)))
        P.title(p, "Around 100 languages.", t, 0.35, y=104)
        names = [(0.5, "it"), (1.9, "es"), (3.3, "fr")]
        for i, (a, n) in enumerate(names):
            nxt = names[i + 1][0] if i + 1 < len(names) else 99
            P.text(p, NATIVE[n], t, a, nxt - 0.3, y=172, size=38, color=QColor("#0067C0"), weight=QFont.DemiBold)
        del area

    def offline(self, p, t, d):
        P = self.paint
        P.background(p, PAPER)
        half = 2.4
        if t < half:
            P.wifi_off(p, (W / 2, 360), 170, t + 0.15)
            P.title(p, "No internet. No uploads.", t, 0.45, half - 0.35, y=640, size=80)
            P.text(p, "Your recordings never leave your computer.", t, 0.9, half - 0.35, y=730, size=36)
        else:
            u = t - half
            P.title(p, "The speech model downloads once.", u, 0.0, None, y=230, size=74)
            P.title(p, "After that, no internet needed.", u, 0.35, None, y=325, size=74, color=GREY)
            P.download_card(p, u - 0.05)

    def plan(self, t, keys):
        """A planned camera path (keyframes), smoothed by the spring so moves start and land softly."""
        return self.steer(keyed(t, keys), stiffness=6.0)

    def listen(self, p, t, d):
        s, P, pts = self.stage, self.paint, self.stage.pts
        if self.first:
            s.once("finished", s.finish_run, 80)
            self.cursor_pos = (WIN_W * 0.55, WIN_H * 0.7)
        lib, row, word = pts["library"], pts[s.shots.INTERVIEW], pts["abuelo"]

        def opened():
            s.play_at(0.0, False)

        clicks = [Click(0.75, lib, s.rect_in_window(s.win.history_tab), s.library, 150),
                  Click(1.55, row, None, lambda: (s.open_row(s.shots.INTERVIEW), s.show_tab("transcript")),
                        1200, opened),
                  Click(2.6, word)]
        pressed, press = self.run_clicks(t, clicks)
        if t >= 2.72:
            media_t = 4.6 + (t - 2.72) * 1.05
            s.once(f"play-{int(media_t * 8)}", lambda: s.play_at(media_t), 15)
        pos = arc(t, [(0, *self.cursor_pos), (0.6, *lib), (0.95, *lib), (1.4, *row), (1.7, *row),
                      (2.45, *word), (d, word[0] + 22, word[1] + 30)])
        wide = top_cam(WIN_W / 2, 1.12)
        left = self.follow((lib[0] + 150, (lib[1] + row[1]) / 2 + 60), 1.4)
        close = self.follow((word[0] - 40, word[1] + 30), 1.8)
        cam = self.punch(self.steer(wide, snap=True) if self.first else
                         self.plan(t, [(0, *wide), (0.35, *wide), (1.0, *left), (1.75, *left), (2.55, *close),
                                       (d, close[0] + 10, close[1], 1.83)]), t, clicks)
        P.background(p, PAPER)
        P.window(p, s.image, cam, pressed=pressed)
        self.ripples(p, cam, t, clicks)
        P.scrim(p, PAPER, self.scrim_for(cam, t, (2.75, None)))
        P.title(p, "Click a word. Hear it.", t, 2.75)
        P.text(p, "Every word lights up as it's spoken.", t, 3.2)
        P.cursor(p, cam, pos, press=press)
        self.cursor_pos = pos

    def edit(self, p, t, d):
        s, P, pts = self.stage, self.paint, self.stage.pts
        here = 4.6 + (6 * BEAT - 2.72) * 1.05            # where playback had got to
        grab, drop = 0.75, 2.05
        a, b = here + 0.25 * 1.05, 15.4
        knob_a, knob_b = s.slider_point(a), s.slider_point(b)
        word, save = pts["photos"], pts["save"]
        if t < grab:
            m = here + t * 1.05
            s.once(f"edit-play-{int(m * 8)}", lambda: s.play_at(m), 15)
        elif t <= drop + 0.05:
            m = lerp(a, b, ease((t - grab) / (drop - grab)))
            s.once(f"scrub-{int(m * 10)}", lambda: s.play_at(m, False), 15)
        clicks = [Click(grab, knob_a),
                  Click(2.55, word), Click(2.69, word, None, lambda: s.begin_edit(3, "photos"), 60),
                  Click(4.15, save, s.rect_in_window(s.win.review.save_btn), s.save, 450)]
        pressed, press = self.run_clicks(t, clicks)
        for k, at in enumerate((3.0, 3.1, 3.2, 3.3, 3.4)):
            if t >= at:
                s.once(f"type-{k}", lambda k=k: s.type_into("fotos"[:k + 1]), 20)
        if t >= 3.65:
            s.once("commit", s.commit_edit, 120)
        if t >= d - 0.12:
            s.once("toast-gone", lambda: s.win.toast.hide(), 20)
        if grab <= t <= drop:
            press = 1.0                                     # held down while dragging
        knob = s.slider_point(lerp(a, b, ease((t - grab) / (drop - grab))))
        pos = arc(t, [(0, *self.cursor_pos), (0.6, *knob_a), (grab, *knob_a)], bend=0.08) if t < grab else (
            knob if t <= drop else arc(t, [(drop, *knob_b), (2.45, *word), (3.8, *word), (4.05, *save),
                                           (d, save[0] + 30, save[1] + 40)], bend=0.08))
        sl = pts["slider"]
        bar = self.follow((sl.center().x(), sl.top() - 170), 1.5)
        fix = self.follow((word[0] - 30, word[1] - 10), 1.75)
        keep = self.follow(((word[0] + save[0]) / 2 - 40, (word[1] + save[1]) / 2 + 10), 1.62)
        cam = self.punch(self.plan(t, [(0, *self.cam), (0.7, *bar), (drop, bar[0] + 20, bar[1], bar[2]),
                                       (2.6, *fix), (3.75, *fix), (4.2, *keep), (d, *keep)]), t, clicks)
        P.background(p, PAPER)
        P.window(p, s.image, cam, pressed=pressed)
        self.ripples(p, cam, t, clicks)
        P.scrim(p, PAPER, self.scrim_for(cam, t, (1.15, None)))
        P.title(p, "Slide to any moment. Fix any word.", t, 1.15)
        P.text(p, "The text follows you. Save, and every file is corrected.", t, 1.6)
        P.cursor(p, cam, pos, press=press)
        self.cursor_pos = pos

    def summary(self, p, t, d):
        s, P, pts = self.stage, self.paint, self.stage.pts
        row, tab, body = pts[s.shots.BOARD], pts["tab-summary"], pts["body"]
        clicks = [Click(1.0, row, None, lambda: (s.open_row(s.shots.BOARD), s.show_tab("transcript")), 900),
                  Click(1.8, tab, s.rect_in_window(s.win.review.tabs._buttons["summary"]),
                        lambda: s.show_tab("summary"), 500)]
        pressed, press = self.run_clicks(t, clicks)
        pos = arc(t, [(0, *self.cursor_pos), (0.85, *row), (1.15, *row), (1.65, *tab), (2.2, *tab),
                      (3.3, tab[0] + 140, tab[1] + 320)])
        both = self.follow(((row[0] + tab[0]) / 2, (row[1] + tab[1]) / 2 + 40), 1.3)
        read = (body.center().x() - 10, body.top() + 240, 1.6)
        cam = self.punch(self.plan(t, [(0, *self.cam), (0.8, *both), (2.0, *both), (3.0, *read),
                                       (d, read[0], read[1] + 14, 1.62)]), t, clicks)
        P.background(p, PAPER)
        P.window(p, s.image, cam, pressed=pressed)
        self.ripples(p, cam, t, clicks)
        P.scrim(p, PAPER, self.scrim_for(cam, t, (2.3, None)))
        P.title(p, "The gist, in seconds.", t, 2.3)
        P.text(p, "A summary, key points, decisions and chapters you can click.", t, 2.75)
        P.cursor(p, cam, pos, opacity=1 - clamp((t - 2.9) / 0.4), press=press)
        self.cursor_pos = pos

    def translate(self, p, t, d):
        s, P, pts = self.stage, self.paint, self.stage.pts
        row, tab, body = pts[s.shots.INTERVIEW], pts["tab-translation"], pts["body"]

        def shown():
            s.play_at(5.2, False)
            s.pump(40)
            s.capture()

        clicks = [Click(0.95, row, None, lambda: (s.open_row(s.shots.INTERVIEW), s.show_tab("transcript")), 900),
                  Click(1.75, tab, s.rect_in_window(s.win.review.tabs._buttons["translation"]),
                        lambda: s.show_tab("translation"), 600, shown)]
        pressed, press = self.run_clicks(t, clicks)
        pos = arc(t, [(0, *self.cursor_pos), (0.8, *row), (1.1, *row), (1.6, *tab), (2.2, *tab),
                      (3.3, tab[0] + 160, tab[1] + 320)])
        both = self.follow(((row[0] + tab[0]) / 2, (row[1] + tab[1]) / 2 + 40), 1.3)
        read = (body.center().x() - 10, body.top() + 220, 1.6)
        cam = self.punch(self.plan(t, [(0, *self.cam), (0.8, *both), (1.95, *both), (2.95, *read),
                                       (d, read[0], read[1] + 12, 1.62)]), t, clicks)
        P.background(p, PAPER)
        P.window(p, s.image, cam, pressed=pressed)
        self.ripples(p, cam, t, clicks)
        P.scrim(p, PAPER, self.scrim_for(cam, t, (2.25, None)))
        P.title(p, "Translated, sentence by sentence.", t, 2.25)
        P.text(p, "Into dozens of languages, side by side, ready as subtitles.", t, 2.7)
        P.cursor(p, cam, pos, opacity=1 - clamp((t - 2.9) / 0.4), press=press)
        self.cursor_pos = pos

    def export(self, p, t, d):
        s, P, pts = self.stage, self.paint, self.stage.pts
        if self.first:
            s.once("transcript-tab", lambda: s.show_tab("transcript"), 300)
        btn = pts["export"]
        center = (WIN_W / 2, TB + WIN_H / 2 + 10)
        dlg = s.dialog

        def item_point(i):
            if dlg is None:
                return (center[0] - 140, center[1] - 150 + 31 * i)
            from PySide6.QtCore import QPoint
            r = dlg.list.visualItemRect(dlg.list.item(i))
            q = dlg.list.viewport().mapTo(dlg, QPoint(r.left() + 120, r.center().y()))
            return (center[0] - 300 + q.x(), center[1] - 280 + q.y())

        if dlg is not None and not hasattr(self, "export_word"):
            self.export_word = item_point(1)                  # measured once the window is open
        if dlg is not None and t >= 3.65 and not hasattr(self, "export_last"):
            from PySide6.QtCore import QPoint
            vp = dlg.list.viewport()
            last = dlg.list.row(dlg.list.itemAt(QPoint(vp.width() // 2, vp.height() // 2 + 40)))
            self.export_last = (last, item_point(last))       # after the list has scrolled
        word = getattr(self, "export_word", item_point(1))
        last, web = getattr(self, "export_last", (1, word))

        def pick(i):
            dlg.list.setCurrentRow(i)

        clicks = [Click(0.7, btn, s.rect_in_window(s.win.export_btn), s.open_export, 400),
                  Click(1.6, word, None, lambda: pick(1), 30),
                  Click(4.0, web, None, lambda: pick(last), 30)]
        pressed, press = self.run_clicks(t, clicks)
        if dlg is not None:
            bar = dlg.list.verticalScrollBar()
            want = int(bar.maximum() * ease((t - 2.0) / 1.6))
            if bar.value() != want:
                bar.setValue(want)
                s.pump(5)
                s.capture()
        if t >= 4.55:
            s.once("close-export", s.close_export, 50)
        pos = arc(t, [(0, *self.cursor_pos), (0.5, *btn), (0.85, *btn), (1.4, *word), (1.75, *word),
                      (3.65, *word), (3.95, *web), (d, web[0] + 30, web[1] + 60)])
        near = self.follow((btn[0] - 220, btn[1] + 160), 1.4)
        dialog = (center[0], center[1] - 18, 1.38)
        cam = self.punch(self.plan(t, [(0, *self.cam), (0.55, *near), (0.85, *near), (1.4, *dialog),
                                       (4.35, *dialog), (d, *OVERVIEW)]), t, clicks)
        P.background(p, PAPER)
        show = clamp((t - 0.82) / 0.35) * (1 - clamp((t - 4.4) / 0.3))
        P.window(p, s.image, cam, dim=show, pressed=pressed)
        if s.dialog_image is not None and show > 0:
            P.dialog(p, s.dialog_image, cam, center, scale=0.94 + 0.06 * ease_out((t - 0.82) / 0.35),
                     opacity=show)
        self.ripples(p, cam, t, clicks)
        P.scrim(p, PAPER, self.scrim_for(cam, t, (1.15, None)))
        P.title(p, "Word. PDF. Subtitles. And more.", t, 1.15)
        P.text(p, "Export with your corrections and the speakers' names.", t, 1.6)
        P.cursor(p, cam, pos, opacity=1 - clamp((t - 4.4) / 0.4), press=press)
        self.cursor_pos = pos

    def more(self, p, t, d):
        s, P, pts = self.stage, self.paint, self.stage.pts
        gear, panel, dark = pts["settings"], pts["panel"], pts["dark"]
        flip = FLIP
        clicks = [Click(0.6, gear, s.rect_in_window(s.win.settings_btn), s.open_settings, 30),
                  Click(flip, dark)]
        pressed, press = self.run_clicks(t, clicks)
        if 0.72 <= t <= 1.15:
            k = ease_out((t - 0.72) / 0.4)
            s.once(f"slide-{int(k * 40)}", lambda: s.slide_settings(k), 5)
        if t > 1.15:
            s.once("slide-end", lambda: s.slide_settings(1.0), 10)
        if 1.45 <= t <= 2.45:
            bar = s.settings_scroll.verticalScrollBar()
            want = int(pts["appearance_scroll"] * ease((t - 1.45) / 0.95))
            if bar.value() != want:
                s.once(f"scroll-{want}", lambda: bar.setValue(want), 5)
        if t >= flip + 0.12 and not hasattr(self, "dark_image"):
            self.light_image = s.image
            s.dark()
            s.pump(400)
            s.capture()
            self.dark_image = s.image
        x = clamp((t - flip - 0.12) / 1.45) if hasattr(self, "dark_image") else 0.0
        k = x * x * (3 - 2 * x)                             # a slow, even dissolve into dark
        leave = ease((t - (d - 0.8)) / 0.8)                 # the window settles into the black
        inside = (panel.center().x() - 30, panel.top() + 260, 1.42)
        pos = arc(t, [(0, *self.cursor_pos), (0.45, *gear), (0.75, *gear),
                      (1.4, panel.center().x() + 40, panel.top() + 300), (2.35, panel.center().x() + 40,
                                                                         panel.top() + 330),
                      (2.62, *dark), (d, dark[0] + 26, dark[1] + 36)])
        cam = self.punch(self.plan(t, [(0, *self.cam), (0.5, *self.follow((gear[0] - 200, gear[1] + 170), 1.4)),
                                       (1.3, *inside), (3.1, inside[0], inside[1] + 20, inside[2]),
                                       (d, *top_cam(WIN_W / 2 + 120, 1.12))]), t, clicks)
        P.background(p, mix_color(PAPER, QColor("#000000"), k), glow=k < 0.5)
        p.save()
        p.setOpacity(1 - leave)
        P.window(p, self.light_image if k > 0 else s.image, cam, pressed=pressed)
        if k > 0:
            p.setOpacity(k * (1 - leave))
            P.window(p, self.dark_image, cam, dark=True)
        p.restore()
        self.ripples(p, cam, t, clicks)
        P.scrim(p, mix_color(PAPER, QColor("#000000"), k), self.scrim_for(cam, t, (1.2, d - 0.7)))
        P.title(p, "Make it yours.", t, 1.2, d - 0.7, color=mix_color(INK, QColor("#f5f5f7"), k))
        P.text(p, "Light or dark, quality, languages, formats. And much more to explore.", t, 1.65, d - 0.7,
               color=mix_color(GREY, QColor("#a1a1a6"), k))
        P.cursor(p, cam, pos, opacity=1 - clamp((t - 3.5) / 0.5), press=press)

    def end(self, p, t, d):
        P = self.paint
        P.background(p, QColor("#000000"), glow=False)
        x = clamp((t - (d - 2.0)) / 2.0)
        fade = 1 - x * x * (3 - 2 * x)                      # fades with the music's last chord
        k = ease_back((t - 0.2) / 0.9)
        a = ease_out((t - 0.2) / 0.6) * fade
        size = 170 * (0.85 + 0.15 * k)
        p.save()
        p.setOpacity(a)
        p.drawImage(QRectF(W / 2 - size / 2, 400 - size / 2, size, size), P.icon)
        p.restore()
        white, grey = QColor("#f5f5f7"), QColor("#86868b")
        white.setAlphaF(fade)
        grey.setAlphaF(fade)
        P.title(p, "Transcriptor", t, 0.65, y=590, size=96, color=white)
        P.text(p, "Private transcription. Free for Windows.", t, 1.2, y=680, size=38, color=grey,
               weight=QFont.Medium)

    # -------------------------------------------------------------------------------- render == #
    def frames(self):
        img = QImage(W, H, QImage.Format_RGB32)
        n = int(TOTAL * FPS)
        for i in range(n):
            t = i / FPS
            for name, b0, b1 in SCENES:
                if b0 * BEAT <= t < b1 * BEAT or (name == "end" and t >= b0 * BEAT):
                    break
            self.first = name != getattr(self, "scene", None)
            self.scene, self.scene_start = name, b0 * BEAT
            local = round(t - b0 * BEAT, 6)
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.setRenderHint(QPainter.TextAntialiasing)
            getattr(self, name)(p, local, (b1 - b0) * BEAT)
            p.end()
            yield i, n, img


def soundtrack(clicks):
    flip = dict((n, b0) for n, b0, _ in SCENES)["more"] * BEAT + FLIP
    return music.compose(TOTAL, clicks=clicks, breakdown=(30, 38), drums_from=6, hats_from=14, end_at=86,
                         whooshes=[flip + 0.35], fade_out=3.4)


def encode(out: Path, only=None):
    import av
    film = Film()
    container = av.open(str(out), "w")
    v = container.add_stream("libx264", rate=FPS)
    v.width, v.height, v.pix_fmt = W, H, "yuv420p"
    v.options = {"crf": "19", "preset": "slow", "tune": "animation", "movflags": "+faststart"}
    a = container.add_stream("aac", rate=music.RATE)
    a.bit_rate = 192000
    a.layout = "stereo"
    t0 = time.time()
    for i, n, img in film.frames():
        if only and not (only[0] <= i / FPS < only[1]):
            continue
        rgb = img.convertToFormat(QImage.Format_RGB888)
        arr = np.frombuffer(rgb.constBits(), np.uint8).reshape(H, rgb.bytesPerLine())[:, : W * 3]
        frame = av.VideoFrame.from_ndarray(arr.reshape(H, W, 3), format="rgb24")
        for packet in v.encode(frame):
            container.mux(packet)
        if i % 300 == 0:
            print(f"frame {i}/{n}  {time.time() - t0:.0f}s", flush=True)
    for packet in v.encode():
        container.mux(packet)
    audio = soundtrack(film.clicks)
    if only:
        audio = audio[int(only[0] * music.RATE):int(only[1] * music.RATE)]
    pcm = np.ascontiguousarray(audio.T)
    step = 1024
    for k in range(0, pcm.shape[1], step):
        chunk = np.ascontiguousarray(pcm[:, k:k + step])
        f = av.AudioFrame.from_ndarray(chunk, format="fltp", layout="stereo")
        f.sample_rate = music.RATE
        f.pts = k
        for packet in a.encode(f):
            container.mux(packet)
    for packet in a.encode():
        container.mux(packet)
    container.close()
    print("wrote", out, f"in {time.time() - t0:.0f}s")


def stills(folder: Path, times):
    """Save single frames at *times* (seconds), to check the look without encoding."""
    folder.mkdir(parents=True, exist_ok=True)
    want = sorted(times)
    film = Film()
    for i, _n, img in film.frames():
        t = i / FPS
        while want and t >= want[0]:
            img.save(str(folder / f"t{want[0]:05.2f}.png"))
            want.pop(0)
        if not want:
            break


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--stills":
        stills(Path(args[1]), [float(x) for x in args[2:]])
    else:
        encode(Path(args[0]) if args else ROOT / "transcriptor-intro.mp4")
