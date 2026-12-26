"""Recording from inside the app: what to record, the panel while it runs, and the threads behind it."""

import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from .. import calls, core, live, macos, recording
from ..i18n import here, tr
from .theme import theme
from .widgets import ComboBox, IconButton, Segmented, label

WHAT = {  # choice -> (microphone, computer's sound)
    "room": (True, False), "call": (True, True), "computer": (False, True)}


class RecordSession(QObject):
    """One recording at a time. Everything slow happens off the interface's thread."""
    started = Signal()
    failed = Signal(str)                     # it never began
    no_file = Signal(str)                    # nor here: the folder can't be written to
    text_event = Signal(str, dict)           # live.LiveText's events
    saved = Signal(object)                   # the finished recording's path
    unsaved = Signal(str)                    # another program holds the file: it stays as it is for now

    def __init__(self, parent=None, opener=None):
        super().__init__(parent)
        self.opener = opener or recording.open_source
        self.recorder: recording.Recorder | None = None
        self.text: live.LiveText | None = None
        self.starting = self.saving = False

    @property
    def active(self) -> bool:
        return self.recorder is not None or self.starting

    def start(self, path: Path, mic: str | None, system: bool, live_text: live.LiveText | None = None) -> None:
        self.starting, self.text = True, live_text

        def work():
            try:
                rec = recording.Recorder(path, mic, system, live_text.add if live_text else None, self.opener)
                rec.start()
            except recording.NoFileError as exc:
                self.starting, self.text = False, None
                self.no_file.emit(str(exc))
                return
            except Exception as exc:
                self.starting, self.text = False, None
                self.failed.emit(str(exc) or type(exc).__name__)
                return
            self.recorder, self.starting = rec, False
            if live_text:
                live_text.start()
            self.started.emit()
        threading.Thread(target=work, name="record", daemon=True).start()

    def stop(self) -> None:
        """Ends the recording; saved() follows with the file."""
        rec, self.recorder = self.recorder, None
        if rec is None:
            return
        self.saving = True
        if self.text:
            self.text.stop()

        def work():
            try:
                path = recording.finish(rec.stop())
            except Exception as exc:
                self.saving = False
                self.unsaved.emit(str(exc) or type(exc).__name__)
                return
            self.saving = False
            self.saved.emit(path)
        threading.Thread(target=work, name="record-save", daemon=True).start()

    def abandon(self) -> None:
        """The app is closing: end the file where it is. The next start finds it (recording.recover)."""
        if self.text:
            self.text.stop()
        if self.recorder:
            self.recorder.stop()
            self.recorder = None


class RecordDialog(QDialog):
    _found = Signal(list)
    _allowed = Signal(bool)                  # a Mac: may its own sound be recorded?

    def __init__(self, cfg, parent=None, live_ok: bool = True, opener=None):
        super().__init__(parent)
        self.cfg, self.no_mic, self.opener = cfg, False, opener
        self.listener: recording.Listener | None = None
        self.no_access = ""
        self.sound_ok = sys.platform != "darwin"
        self.folder = Path(cfg.record_dir) if cfg.record_dir else recording.default_folder()
        self.setWindowTitle(tr("Record"))
        self.setMinimumWidth(620)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(8)
        root.addWidget(label(tr("Record"), "title"))
        root.addWidget(label(tr("What are you recording?"), "label"))
        self.what = Segmented([("room", tr("Lecture or interview"), "mic"), ("call", tr("Online call"), "monitor"),
                               ("computer", tr("Computer sound"), "file-audio")])
        root.addWidget(self.what)
        self.hint = label("", "caption", wrap=True)
        root.addWidget(self.hint)
        self.allow = IconButton(tr("Allow it…"), variant="link", color="accent")
        self.allow.clicked.connect(self._ask_access)
        self.allow.hide()
        root.addWidget(self.allow, 0, Qt.AlignLeft)
        self.mic_box = QWidget()
        box = QVBoxLayout(self.mic_box)
        box.setContentsMargins(0, 4, 0, 0)
        box.setSpacing(6)
        box.addWidget(label(tr("Microphone"), "label"))
        self.mic = ComboBox()
        self.mic.addItem(tr("The computer's default microphone"), "")
        box.addWidget(self.mic)
        hearing = QHBoxLayout()
        hearing.setSpacing(10)
        self.meter = Meter()
        self.heard = label(tr("Say something: the bar moves when you are heard."), "caption")
        hearing.addWidget(self.meter)
        hearing.addWidget(self.heard, 1)
        box.addLayout(hearing)
        root.addWidget(self.mic_box)
        root.addSpacing(4)
        root.addWidget(label(tr("Name (optional)"), "label"))
        self.name = QLineEdit()
        self.name.setAccessibleName(tr("Name of the recording"))
        self.name.setPlaceholderText(tr("e.g. Cell biology, lecture 4"))
        root.addWidget(self.name)
        root.addSpacing(4)
        self.live = QCheckBox(tr("Show the text while recording"))
        self.live.setChecked(cfg.record_live and live_ok)
        self.live.setEnabled(live_ok)
        root.addWidget(self.live)
        root.addWidget(label(tr("A quick preview, made on this computer. When you stop, the recording is transcribed "
                                "again with your chosen quality.") if live_ok else
                             tr("Not while other files are being transcribed. The recording is transcribed when you "
                                "stop."), "caption", wrap=True))
        where = QHBoxLayout()
        self.where = label("", "caption", wrap=True)
        change = IconButton(tr("Change"), variant="link")
        change.clicked.connect(self._change_folder)
        where.addWidget(self.where, 1)
        where.addWidget(change)
        root.addLayout(where)
        root.addWidget(label(tr("Tell everyone they are being recorded. In many places the law requires it."),
                             "warn", wrap=True))
        self.tip = QWidget()                                     # said once: Settings has it from then on
        tip = QHBoxLayout(self.tip)
        tip.setContentsMargins(0, 2, 0, 0)
        self.tip_text = label(tr("New: Transcriptor can offer to record when a call begins, in Zoom, Teams or your "
                                 "browser."), "caption", wrap=True)
        self.tip_on = IconButton(tr("Turn it on"), variant="link", color="accent")
        self.tip_on.clicked.connect(self._offer_calls)
        tip.addWidget(self.tip_text, 1)
        tip.addWidget(self.tip_on)
        root.addWidget(self.tip)
        self.tip.setVisible(calls.available() and not cfg.offer_calls and not cfg.call_tip)
        root.addSpacing(6)
        row = QHBoxLayout()
        row.addStretch()
        cancel = IconButton(tr("Cancel"))
        cancel.clicked.connect(self.reject)
        self.go = IconButton(tr("Start recording"), "mic", variant="danger", color="#FFFFFF", size=16)
        self.go.clicked.connect(self.accept)
        self.go.setDefault(True)
        row.addWidget(cancel)
        row.addWidget(self.go)
        root.addLayout(row)
        self.what.changed.connect(lambda *_: (self._refresh(), self._listen()))
        self.what.set_value(cfg.record_what if recording.can_record_system() else "room")
        self._found.connect(self._fill)
        self.mic.currentIndexChanged.connect(lambda *_: self._listen())
        self._timer = QTimer(self, interval=80)
        self._timer.timeout.connect(self._show_level)
        self._allowed.connect(self._on_allowed)
        self._access = QTimer(self, interval=2000)               # it can be allowed while this window is open
        self._access.timeout.connect(self._check_access)
        self._refresh()
        threading.Thread(target=self._look, daemon=True).start()
        if sys.platform == "darwin":
            self._check_access()
            self._access.start()

    # -- a Mac's permissions ------------------------------------------------------- #
    def _check_access(self, ask: bool = False):
        def work():
            try:
                self._allowed.emit(macos.sound_access(ask))
            except RuntimeError:                             # the window was closed meanwhile
                pass
        threading.Thread(target=work, daemon=True).start()

    def _on_allowed(self, yes: bool):
        mic = self.no_access != "mic" and WHAT[self.what.value() or "room"][0] and macos.microphone_access() == "no"
        if yes != self.sound_ok or mic:                      # macOS asked for the microphone, and the answer was no
            self.sound_ok = yes
            self._refresh()

    def _ask_access(self):
        """macOS asks once by itself; after that only System Settings can change the answer."""
        if self.no_access == "mic":
            QDesktopServices.openUrl(QUrl(macos.MICROPHONE_SETTINGS))
            return
        self._check_access(ask=True)
        QDesktopServices.openUrl(QUrl(macos.SOUND_SETTINGS))

    def _offer_calls(self):
        self.cfg.offer_calls = True
        self.tip_text.setText(tr("It is on. Settings › Calls and dictation turns it off again."))
        self.tip_on.hide()

    def _listen(self):
        """Hears the chosen microphone while this window is open, to show that it works."""
        if self.listener:
            self.listener.stop()
        self.listener = None
        if self.isVisible() and not self.no_mic and WHAT[self.what.value() or "room"][0]:
            self.listener = recording.Listener(self.mic.currentData() or "", self.opener)

    def _show_level(self):
        level = self.listener.level if self.listener else 0.0
        self.meter.level = level if level > self.meter.level else self.meter.level * 0.8
        self.meter.update()
        if self.listener and self.listener.problem:
            self.heard.setText(tr("This microphone doesn't answer. Try another one."))
        elif level > 0.15:
            self.heard.setText(tr("You are heard."))

    def done(self, result):
        if not self.tip.isHidden():
            self.cfg.call_tip = True
            self.cfg.save()
        self._timer.stop()
        self._access.stop()
        if self.listener:
            self.listener.stop(wait=1.0)                     # let go of it before the recording opens it
            self.listener = None
        super().done(result)

    def _look(self):
        try:
            self._found.emit(recording.microphones())
        except RuntimeError:                                 # the window was closed meanwhile
            pass

    def _fill(self, mics: list):
        self.no_mic = not mics
        self._refresh()
        for ident, name in mics:
            self.mic.addItem(name, ident)
        at = self.mic.findData(self.cfg.record_mic)
        if at > 0:
            self.mic.setCurrentIndex(at)                     # listens to it
        else:
            self._listen()

    def _refresh(self):
        what = self.what.value() or "room"
        text = {"room": tr("Records the microphone: people in the same room."),
                "call": tr("Records your microphone and what comes out of the computer (Zoom, Teams, Meet), and tells "
                           "You from Others. Headphones give the best result."),
                "computer": tr("Records only what the computer plays: a webinar, a video, a call you just listen "
                               "to.")}[what]
        self.no_access = ""
        if what != "room" and not recording.can_record_system():
            text = tr("This copy of Transcriptor can't record the Mac's own sound. The downloadable app can.")
        elif WHAT[what][0] and macos.microphone_access() == "no":
            self.no_access = "mic"
            text = tr("macOS doesn't let Transcriptor use the microphone yet. Turn Transcriptor on in System Settings › "
                      "Privacy & Security › Microphone, then open Transcriptor again.")
        elif what != "room" and not self.sound_ok:
            self.no_access = "sound"
            text = tr("macOS needs your permission to record the Mac's own sound: turn Transcriptor on in System "
                      "Settings › Privacy & Security › Screen & System Audio Recording. Only the sound is recorded, "
                      "never the screen.")
        elif self.no_mic and WHAT[what][0]:
            text = here(tr("No microphone was found. Connect one, or let apps use it: Windows Settings › Privacy & "
                           "security › Microphone."), tr("No microphone was found. Connect one and open this window again."))
        self.go.setEnabled((what == "room" or recording.can_record_system()) and not self.no_access)
        self.allow.setVisible(bool(self.no_access))
        self.hint.setText(text)
        self.mic_box.setVisible(WHAT[what][0])
        self.where.setText(tr("Kept in {folder}").format(folder=self.folder))
        self._fit()

    def _fit(self):
        """Tall enough for everything: the wrapped texts make the layout guess too short."""
        self.layout().activate()
        need = self.layout().totalHeightForWidth(max(self.width(), self.minimumWidth()))
        self.setMinimumHeight(need)
        self.resize(max(self.width(), self.minimumWidth()), need)

    def showEvent(self, e):
        super().showEvent(e)
        self._fit()
        self._timer.start()

    def _change_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Where to keep recordings"), str(self.folder))
        if folder:
            self.folder = Path(folder)
            self._refresh()

    def accept(self):
        c = self.cfg
        c.record_what, c.record_mic = self.what.value() or "room", self.mic.currentData() or ""
        if self.live.isEnabled():
            c.record_live = self.live.isChecked()
        c.record_dir = "" if self.folder == recording.default_folder() else str(self.folder)
        c.save()
        super().accept()


class Meter(QWidget):
    """How loud a source is right now."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.level = 0.0

    def sizeHint(self):
        return QSize(90, 8)

    minimumSizeHint = sizeHint

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        r = QRectF(0, self.height() / 2 - 3, self.width(), 6)
        p.setBrush(QColor(theme.t.track))
        p.drawRoundedRect(r, 3, 3)
        if self.level > 0.02:
            p.setBrush(QColor(theme.t.success))
            p.drawRoundedRect(QRectF(r.left(), r.top(), max(r.width() * self.level, 6), 6), 3, 3)


class RecordPanel(QFrame):
    """Under the live transcript while recording: time, levels, and Pause, Mark and Stop."""
    stop_clicked = Signal()
    captions_clicked = Signal()

    def __init__(self, session: RecordSession, parent=None):
        super().__init__(parent)
        self.session = session
        self.setObjectName("RecordPanel")
        col = QVBoxLayout(self)
        col.setContentsMargins(18, 10, 14, 12)
        col.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.dot = label("●", "")
        self.title = label(tr("Recording"), "heading")
        self.time = label("0:00", "heading")
        row.addWidget(self.dot)
        row.addWidget(self.title)
        row.addWidget(self.time)
        row.addStretch()
        self.mark_btn = IconButton(tr("Mark"), "flag", variant="ghost", color="text2", size=16,
                                   tooltip=tr("Remember this moment: it is flagged in the transcript  (Ctrl+M)"))
        self.mark_btn.clicked.connect(self.mark)
        self.pause_btn = IconButton(tr("Pause"), "pause", variant="ghost", color="text2", size=16)
        self.pause_btn.clicked.connect(self.toggle_pause)
        self.stop_btn = IconButton(tr("Stop"), "stop", variant="danger", color="#FFFFFF", size=16)
        self.stop_btn.clicked.connect(self.stop_clicked)
        self.captions_btn = IconButton(tr("Captions"), "chat", variant="ghost", color="text2", size=16,
                                       tooltip=tr("The live text in large letters, in a window that stays above the others"))
        self.captions_btn.clicked.connect(self.captions_clicked)
        for b in (self.captions_btn, self.mark_btn, self.pause_btn, self.stop_btn):
            row.addWidget(b)
        col.addLayout(row)
        meters = QHBoxLayout()
        meters.setSpacing(8)
        self.meters = {}
        for kind, name in ((recording.MIC, tr("Microphone")), (recording.SYSTEM, tr("Computer"))):
            text, meter = label(name, "caption"), Meter()
            meters.addWidget(text)
            meters.addWidget(meter)
            meters.addSpacing(8)
            self.meters[kind] = (text, meter)
        meters.addStretch()
        col.addLayout(meters)
        self.note = label("", "caption", wrap=True)
        col.addWidget(self.note)
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self._tick)
        self._blink = 0
        self._quiet_since = 0.0
        self.live_note = ""

    def begin(self):
        rec = self.session.recorder
        for kind, widgets in self.meters.items():
            for w in widgets:
                w.setVisible(kind in rec.kinds)
        self.captions_btn.setVisible(self.session.text is not None)
        self.pause_btn.setText(tr("Pause"))
        self.pause_btn.set_icon_name("pause", "text2")
        self.title.setText(tr("Recording"))
        self._quiet_since, self.live_note, self._heard_mic = 0.0, "", False
        self._timer.start()
        self._tick()
        self.show()

    def finish(self):
        self._timer.stop()
        self.hide()

    def mark(self):
        rec = self.session.recorder
        if rec:
            at = rec.mark()
            self.live_note = tr("Marked {time}").format(time=core.format_clock(at))

    def toggle_pause(self):
        rec = self.session.recorder
        if rec:
            rec.pause(not rec.paused)
            self.pause_btn.setText(tr("Continue") if rec.paused else tr("Pause"))
            self.pause_btn.set_icon_name("play" if rec.paused else "pause", "text2")
            self.title.setText(tr("Paused") if rec.paused else tr("Recording"))

    def _tick(self):
        rec = self.session.recorder
        if rec is None:
            return
        self._blink = (self._blink + 1) % 16
        on = not rec.paused and self._blink < 10
        self.dot.setStyleSheet(f"color: {theme.t.record if on else theme.t.track};")
        self.time.setText(core.format_clock(rec.seconds))
        for kind, (_text, meter) in self.meters.items():
            level = rec.levels.get(kind, 0.0)
            if level != meter.level:
                meter.level = level
                meter.update()
        if rec.error:                                        # it stopped by itself: keep what there is
            self.stop_clicked.emit()
            return
        loud = max(rec.levels.values(), default=0) > 0.05
        self._quiet_since = rec.seconds if loud or rec.paused else self._quiet_since
        self._heard_mic = self._heard_mic or rec.levels.get(recording.MIC, 1.0) > 0.05
        missing = [name.text() for kind, (name, _m) in self.meters.items() if kind in rec.problems]
        if missing:
            note = tr("{source} isn't being recorded. Trying again…").format(source=" + ".join(missing))
        elif rec.seconds - self._quiet_since > 10:
            note = tr("Nothing is being heard. Check the microphone, or the call's sound.")
        elif not self._heard_mic and rec.seconds > 20:
            note = tr("The microphone hasn't picked anything up yet. If you have been speaking, check it.")
        else:
            note = self.live_note
        self.note.setText(note)
        self.note.setVisible(bool(note))
