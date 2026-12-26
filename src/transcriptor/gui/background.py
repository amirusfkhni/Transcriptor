"""What Transcriptor does beside other programs, each only when it is turned on: the offer to record a
call that begins, dictation into any program, and the icon that keeps both working with the window closed."""

import contextlib
import sys
import threading
import time

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, calls, desktop, dictation, macos, recording
from ..i18n import here, tr
from . import icons
from .theme import theme
from .widgets import IconButton, Menu, label

OFFER_FOR = 25000                            # ms an offer stays: then it counts as "not now"


# --------------------------------------------------------------------------- #
# Small windows over other programs. They never take the keyboard.
# --------------------------------------------------------------------------- #
class Floating(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.NoDropShadowWindowHint)
        for on in (Qt.WA_ShowWithoutActivating, Qt.WA_TranslucentBackground, Qt.WA_MacAlwaysShowToolWindow):
            self.setAttribute(on)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.setFocusPolicy(Qt.NoFocus)
        around = QVBoxLayout(self)
        around.setContentsMargins(0, 0, 0, 0)
        around.setSizeConstraint(QVBoxLayout.SetFixedSize)       # follows its text at once
        self.card = QFrame()
        self.card.setObjectName("Floating")
        around.addWidget(self.card)
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.hide)

    def button(self, *args, **kwargs) -> IconButton:
        b = IconButton(*args, **kwargs)
        b.setFocusPolicy(Qt.NoFocus)
        return b

    def place(self, corner: bool):
        """In the corner where the system puts its own messages, or low in the middle."""
        self.layout().activate()
        self.adjustSize()
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        r = screen.availableGeometry()
        x = r.right() - self.width() - 16 if corner else r.center().x() - self.width() // 2
        self.move(x, r.top() + 16 if corner and sys.platform == "darwin" else r.bottom() - self.height() - (16 if corner else 40))

    def appear(self, corner: bool, ms: int = 0):
        self.place(corner)
        if not self.isVisible():
            self.show()
            macos.float_over(int(self.winId()))
        self.raise_()
        self._timer.start(ms) if ms else self._timer.stop()


class CallOffer(Floating):
    """A call seems to have started in Zoom: record it?"""
    record, never, stop, show_app = Signal(str, str), Signal(str, str), Signal(), Signal()

    def __init__(self):
        super().__init__()
        self.app = ("", "")
        self.card.setFixedWidth(372)
        col = QVBoxLayout(self.card)
        col.setContentsMargins(16, 13, 14, 12)
        col.setSpacing(4)
        self.title, self.note = label("", "heading", wrap=True), label("", "caption", wrap=True)
        col.addWidget(self.title)
        col.addWidget(self.note)
        col.addSpacing(7)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.record_btn = self.button(tr("Record"), "mic", variant="danger", color="#FFFFFF", size=15)
        self.record_btn.clicked.connect(lambda: (self.hide(), self.record.emit(*self.app)))
        self.not_now = self.button(tr("Not now"))
        self.not_now.clicked.connect(self.hide)
        self.never_btn = self.button("", variant="link")
        self.never_btn.clicked.connect(lambda: (self.hide(), self.never.emit(*self.app)))
        self.open_btn = self.button(tr("Open Transcriptor"))
        self.open_btn.clicked.connect(lambda: (self.hide(), self.show_app.emit()))
        self.stop_btn = self.button(tr("Stop"), variant="link")
        self.stop_btn.clicked.connect(lambda: (self.hide(), self.stop.emit()))
        for b in (self.record_btn, self.not_now, self.open_btn, self.stop_btn, None, self.never_btn):
            row.addWidget(b) if b else row.addStretch()
        col.addLayout(row)

    def _buttons(self, *shown):
        for b in (self.record_btn, self.not_now, self.never_btn, self.open_btn, self.stop_btn):
            b.setVisible(b in shown)

    def ask(self, key: str, name: str):
        self.app = (key, name)
        known = key in calls.KNOWN
        self.title.setText((tr("A call seems to have started in {app}") if known else
                            tr("{app} is using the microphone")).format(app=name))
        self.note.setText(tr("Record it? If you do, tell everyone they are being recorded.") if known else
                          tr("Is it a call? If you record it, tell everyone they are being recorded."))
        self.never_btn.setText(tr("Never for this app"))
        self._buttons(self.record_btn, self.not_now, self.never_btn)
        self.appear(True, OFFER_FOR)

    def recording(self):
        self.title.setText(tr("Recording"))
        self.note.setText(tr("Tell everyone they are being recorded. Press Stop in Transcriptor when the call is over."))
        self._buttons(self.open_btn, self.stop_btn)
        self.appear(True, 9000)


class Bars(QWidget):
    """The voice while listening, a slow wave while the text is being made."""

    def __init__(self, level):
        """*level()*: how loud it is now, 0 to 1."""
        super().__init__()
        self.setFixedSize(26, 20)
        self.heights, self.level, self.thinking, self._n = [0.0] * 5, level, False, 0

    def step(self):
        self._n += 1
        if self.thinking:
            self.heights = [0.55 if (self._n // 4) % 5 == i else 0.2 for i in range(5)]
        else:
            self.heights = [*self.heights[1:], self.level()]
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.t.accent if self.thinking else theme.t.danger))
        for i, value in enumerate(self.heights):
            h = max(4.0, value * self.height())
            p.drawRoundedRect(QRectF(i * 5.5, (self.height() - h) / 2, 3.5, h), 1.75, 1.75)


class DictationBubble(Floating):
    """Listening, thinking, done, nothing heard."""
    cancel, copy = Signal(), Signal()

    def __init__(self, level):
        super().__init__()
        row = QHBoxLayout(self.card)
        row.setContentsMargins(16, 8, 10, 8)
        row.setSpacing(11)
        self.card.setMinimumHeight(50)
        self.bars, self.icon, self.text = Bars(level), QLabel(), label("")
        self.copy_btn = self.button(tr("Copy the text"), variant="link", color="accent")
        self.copy_btn.clicked.connect(lambda: (self.copy.emit(), self.say("check", tr("Copied"), 1200)))
        self.close_btn = self.button("", "close", variant="ghost", color="text2", size=13, tooltip=tr("Cancel"))
        self.close_btn.setFixedSize(32, 32)
        self.close_btn.clicked.connect(self.cancel)
        for w in (self.bars, self.icon, self.text, self.copy_btn, self.close_btn):
            row.addWidget(w)
        self._beat = QTimer(self, interval=70)
        self._beat.timeout.connect(self.bars.step)

    def work(self, text: str, thinking: bool = False):
        """Listening, or thinking."""
        self.bars.thinking = thinking
        self._show(text, bars=True, close=not thinking)
        self._beat.start()

    def say(self, icon: str, text: str, ms: int, copy: bool = False):
        color = {"check": theme.t.success, "alert": theme.t.warning}.get(icon, theme.t.text2)
        self.icon.setPixmap(icons.pixmap(icon, color, 18, 2.0))
        self._show(text, copy=copy, ms=ms)
        self._beat.stop()

    def _show(self, text, bars=False, close=False, copy=False, ms=0):
        for w, on in ((self.bars, bars), (self.icon, not bars), (self.copy_btn, copy), (self.close_btn, close)):
            w.setVisible(on)
        self.text.setText(text)
        self.appear(False, ms)

    def hideEvent(self, e):
        self._beat.stop()
        super().hideEvent(e)


def insert_here(widget, text: str) -> bool:
    """Puts dictated *text* into one of Transcriptor's own fields: never where a password or a key goes."""
    if isinstance(widget, QLineEdit):
        if widget.echoMode() != QLineEdit.Normal or widget.isReadOnly() or not widget.isEnabled():
            return False
        before = widget.text()[:widget.selectionStart() if widget.hasSelectedText() else widget.cursorPosition()]
        widget.insert((" " if before[-1:].strip() else "") + text)
        return True
    if isinstance(widget, (QPlainTextEdit, QTextEdit)) and not widget.isReadOnly() and widget.isEnabled():
        cursor = widget.textCursor()
        before = widget.toPlainText()[:cursor.selectionStart()]
        cursor.insertText((" " if before[-1:].strip() else "") + text)
        return True
    return False


# --------------------------------------------------------------------------- #
# Putting it together
# --------------------------------------------------------------------------- #
class Background(QObject):
    """Owned by the main window. refresh() makes everything follow the settings; with all of them off,
    nothing here runs."""
    changed = Signal()                        # something the Settings page shows: a download, the last text
    _seen = Signal(object)                    # programs using the microphone, from the watcher's thread
    _keys = Signal(bool)                      # the shortcut went down (True) or up
    _heard = Signal(str, dict)                # dictation.Dictation's events
    _typed = Signal(bool, str)
    _mac_sound = Signal(bool)

    def __init__(self, window):
        super().__init__(window)
        self.window, self.cfg = window, window.cfg
        self.calls, self.watcher = calls.Calls(), None
        self.dictation = self.hotkey = self.tray = None
        self.offer: CallOffer | None = None
        self.bubble: DictationBubble | None = None
        self.last_text = self.model_state = self.problem = ""
        self.leaving = False                  # really quitting, not only closing the window
        self._registered = ""                 # what the hotkey was made from
        self._target, self._offered, self._sound_ok = 0, False, sys.platform != "darwin"
        self._on_message = None
        self._seen.connect(self._on_programs)
        self._keys.connect(self._on_keys)
        self._heard.connect(self._on_heard)
        self._typed.connect(self._on_typed)
        self._mac_sound.connect(self._on_mac_sound)
        app = QApplication.instance()
        app.applicationStateChanged.connect(self._on_state)
        app.commitDataRequest.connect(self._session_ends)

    def refresh(self):
        c = self.cfg
        if c.offer_calls and calls.available():
            if self.watcher is None:
                self.calls = calls.Calls()
                self.watcher = calls.Watcher(self._seen.emit)
        elif self.watcher:
            self.watcher.stop()
            self.watcher = None
            if self.offer:
                self.offer.hide()
        self._refresh_hotkey()
        self._refresh_tray()

    # -- the offer to record a call ------------------------------------------------- #
    def _on_programs(self, users: dict):
        session = self.window.recording
        busy = session.active or session.saving
        found = self.calls.look(users, time.monotonic(), self.cfg.call_never, busy=busy,
                                wait=QApplication.activeModalWidget() is not None)
        if self.offer and self.offer.isVisible() and self.offer.record_btn.isVisible() and (
                busy or self.offer.app[0] not in users):
            self.offer.hide()                                  # over already, or being recorded
        if found and self.watcher:
            if self.offer is None:
                self.offer = CallOffer()
                self.offer.record.connect(self._record_call)
                self.offer.never.connect(self._never)
                self.offer.stop.connect(self.window.stop_recording)
                self.offer.show_app.connect(self.show_window)
            if sys.platform == "darwin":                       # asked now, so that Record answers at once
                threading.Thread(target=lambda: self._mac_sound.emit(macos.sound_access()), daemon=True).start()
            self.offer.ask(*found)

    def _on_mac_sound(self, ok: bool):
        self._sound_ok = ok

    def _record_call(self, _key: str, name: str):
        w = self.window
        if w.recording.active or w.recording.saving:
            return
        if not self._sound_ok or macos.microphone_access() == "no":      # macOS has to be asked first
            self.show_window()
            w.record("call")
            return
        if w.reviewing and w.review.dirty:                     # it will ask what to do with the corrections
            self.show_window()
        self._offered = True
        folder = self.cfg.record_dir or recording.default_folder()
        w.begin_recording(recording.new_path(folder, tr("{app} call").format(app=name)),
                          self.cfg.record_live and not w.runner.is_running(), "call")

    def recording_began(self):
        if self._offered and self.offer:
            self.offer.recording()
        self._offered = False
        self._refresh_icon()

    def recording_ended(self):
        if self._offered:                                      # it never began, and a message says why
            self._offered = False
            self.show_window()
        if self.offer:
            self.offer.hide()
        self._refresh_icon()

    def _never(self, key: str, name: str):
        self.cfg.call_never[key] = name
        self.cfg.save()
        self.changed.emit()

    # -- dictation --------------------------------------------------------------------- #
    def _refresh_hotkey(self):
        c = self.cfg
        wanted = f"{c.dictate_keys}/{c.dictate_code}" if c.dictate and desktop.available() else ""
        if wanted == self._registered and (wanted or self.dictation is None):
            return
        self.pause_shortcut()
        self.problem = ""
        if not wanted:
            if self.dictation:
                self.dictation.close()
                self.dictation = None
            if self.bubble:
                self.bubble.hide()
            return
        if self.dictation is None:
            self.dictation = dictation.Dictation(self._tell)
        shortcut = desktop.Shortcut.read(c.dictate_keys, c.dictate_code)
        try:
            self.hotkey = desktop.Hotkey(shortcut, lambda: self._keys.emit(True), lambda: self._keys.emit(False))
            self._registered = wanted
        except (desktop.ShortcutTaken, OSError, AttributeError):
            self.problem = tr("Another program already uses this shortcut. Choose another one.")
        self.changed.emit()

    def _tell(self, kind: str, **d):
        with contextlib.suppress(RuntimeError):                # the app was closed meanwhile
            self._heard.emit(kind, d)

    def pause_shortcut(self):
        """While a new one is being chosen; refresh() brings it back."""
        if self.hotkey:
            self.hotkey.stop()
        self.hotkey, self._registered = None, ""

    def prepare(self):
        """Dictation was just turned on: get its model now, not in the middle of the first sentence."""
        if self.dictation:
            self.model_state = tr("Getting its model ready…")
            self.dictation.prepare(self.cfg.models_path, self.cfg.device)
            self.changed.emit()

    def _on_keys(self, down: bool):
        d = self.dictation
        if d is None:
            return
        if not down:
            if self.cfg.dictate_hold:
                d.finish()
            return
        if d.active:
            if not self.cfg.dictate_hold:
                d.finish()
            return
        c = self.cfg
        language = c.language if not c.dictate_language else None if c.dictate_language == "auto" else c.dictate_language
        if d.start(c.dictate_mic, language, c.prompt, c.models_path, c.device):
            if self.bubble is None:
                self.bubble = DictationBubble(lambda: self.dictation.level if self.dictation else 0.0)
                self.bubble.cancel.connect(self._cancel)
                self.bubble.copy.connect(self.copy_last)
            self.bubble.work(tr("One moment…"))

    def _cancel(self):
        if self.dictation:
            self.dictation.cancel()
        self.bubble.hide()

    def _on_heard(self, kind: str, d: dict):
        if self.dictation is None:
            return
        if kind == "download" and d["total"]:
            self.model_state = tr("Downloading its model: {pct:.0f}%").format(pct=d["done"] * 100 / d["total"])
            if self.dictation.active and self.bubble:
                self.bubble.work(tr("Listening. {state} (only once)").format(state=self.model_state), thinking=False)
            self.changed.emit()
            return
        if kind == "ready" or kind == "failed" and not self.dictation.active and self.bubble is None:
            self.model_state = "" if kind == "ready" else tr("Its model couldn't be loaded: {reason}").format(
                reason=d["message"].splitlines()[0][:160])
            self.changed.emit()
            return
        if self.bubble is None:
            return
        if kind == "listening":
            self.bubble.work(tr("Listening") if self.cfg.dictate_hold else tr("Listening. Press the shortcut again to stop."))
        elif kind == "thinking":
            self._target = desktop.front()                     # the text belongs where they were when they stopped
            self.bubble.work(tr("Writing…"), thinking=True)
        elif kind == "short":
            self.bubble.say("info", tr("Hold the shortcut while you speak, then let go.") if self.cfg.dictate_hold
                            else tr("That was too short."), 3000)
        elif kind == "nothing":
            silent = sys.platform == "darwin" and macos.microphone_access() == "no"
            self.bubble.say("alert" if silent else "info", tr("macOS doesn't let Transcriptor use the microphone: System "
                                                              "Settings › Privacy & Security › Microphone.") if silent
                            else tr("Nothing was heard"), 6000 if silent else 2500)
        elif kind == "failed":
            self.bubble.say("alert", tr("Dictation didn't work: {reason}").format(
                reason=d["message"].splitlines()[0][:120]), 7000)
        elif kind == "text":
            self.model_state = ""
            self.deliver(d["text"])

    def deliver(self, text: str):
        """Types it into the program in front, or keeps it safe on the clipboard and says so."""
        self.last_text = text
        self.changed.emit()
        if QApplication.activeWindow() is not None:            # Transcriptor itself
            if insert_here(QApplication.focusWidget(), text):
                self.bubble.hide()
            else:
                self._keep(tr("There is no text field to type into here."))
            return
        target = desktop.front()
        why = "moved" if target != self._target else desktop.obstacle(target)
        if why:
            self._keep({"moved": tr("You went to another window."),
                        "permission": tr("macOS doesn't let Transcriptor type for you yet: see Settings › Calls and "
                                         "dictation."),
                        "administrator": tr("That program runs as administrator, so nothing can be typed into it."),
                        }.get(why, tr("There is nothing to type into.")))
            return

        def work():
            with contextlib.suppress(RuntimeError):            # the app was closed meanwhile
                self._typed.emit(desktop.type_text(text + " "), text)
        threading.Thread(target=work, name="typing", daemon=True).start()

    def _on_typed(self, ok: bool, text: str):
        if self.bubble is None:
            return
        if ok:
            self.bubble.say("check", tr("Done"), 3500, copy=True)
        else:
            self.last_text = text
            self._keep(tr("The text couldn't be typed."))

    def _keep(self, why: str):
        QGuiApplication.clipboard().setText(self.last_text)
        self.bubble.say("copy", why + "\n" + here(tr("It is on the clipboard: press Ctrl+V where you want it."),
                                                  tr("It is on the clipboard: press ⌘V where you want it.")), 7000)

    def copy_last(self):
        if self.last_text:
            QGuiApplication.clipboard().setText(self.last_text)

    # -- the icon by the clock (Windows) or in the menu bar (Mac) ---------------------- #
    def _refresh_tray(self):
        on = self.cfg.background and QSystemTrayIcon.isSystemTrayAvailable()
        if on == (self.tray is not None):
            return
        QApplication.setQuitOnLastWindowClosed(not on)
        if not on:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None
            QApplication.instance().removeEventFilter(self)
            return
        self.tray = QSystemTrayIcon(self)
        self.tray.setToolTip(APP_NAME)
        self.menu = Menu()
        self.menu.add(tr("Open Transcriptor"), self.show_window)
        self.record_act = self.menu.add(tr("Record…"), self._record_from_menu)
        self.copy_act = self.menu.add(tr("Copy the last dictated text"), self.copy_last)
        self.menu.addSeparator()
        self.menu.add(tr("Quit Transcriptor"), self.quit)
        self.menu.aboutToShow.connect(self._refresh_menu)
        self.tray.setContextMenu(self.menu)
        self.tray.messageClicked.connect(self._message_clicked)
        if sys.platform != "darwin":                           # there a click opens the menu
            self.tray.activated.connect(lambda why: self.show_window() if why == QSystemTrayIcon.Trigger else None)
        self._refresh_icon()
        self.tray.show()
        QApplication.instance().installEventFilter(self)       # hears of a real Quit

    def _refresh_icon(self):
        if self.tray is None:
            return
        on = self.window.recording.active
        self.tray.setToolTip(tr("Transcriptor is recording") if on else APP_NAME)
        if sys.platform == "darwin":
            icon = QIcon(icons.pixmap("wave", theme.t.danger if on else "#000000", 18, 2.0))
            icon.setIsMask(not on)                             # black or white, as the menu bar needs
        else:
            icon = icons.app_icon()
            if on:
                picture = QPixmap(icon.pixmap(32, 32))
                p = QPainter(picture)
                p.setRenderHint(QPainter.Antialiasing)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.t.danger))
                p.drawEllipse(QRectF(17, 17, 14, 14))
                p.end()
                icon = QIcon(picture)
        self.tray.setIcon(icon)

    def _refresh_menu(self):
        self.record_act.setText(tr("Stop recording") if self.window.recording.active else tr("Record…"))
        self.copy_act.setVisible(bool(self.last_text))

    def _record_from_menu(self):
        if self.window.recording.active:
            self.window.stop_recording()
        else:
            self.show_window()
            self.window.record()

    def _message_clicked(self):
        do, self._on_message = self._on_message or self.show_window, None
        do()

    def notify(self, text: str, clicked=None):
        self._on_message = clicked
        self.tray.showMessage(APP_NAME, text, QSystemTrayIcon.Information, 6000)

    def show_window(self):
        self.window.opened_again([])

    def stays(self) -> bool:
        """The window is being closed: does Transcriptor go on in the background?"""
        return self.tray is not None and not self.leaving

    def window_hidden(self):
        if self.window.recording.active:
            self.notify(tr("Transcriptor is still recording. Open it, or use this icon, to stop."))
        elif not self.cfg.background_told:
            self.cfg.background_told = True
            self.cfg.save()
            self.notify(tr("Transcriptor is still here. To quit it, use this icon's menu."))

    def quit(self):
        QApplication.quit()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Quit and not self.leaving:
            w = self.window
            if not w.isVisible() and (w.recording.active or w.recording.saving or w.runner.is_running() or w.links.busy
                                      or w.review.dirty):
                self.show_window()                             # there is something to ask first
            if not w.close():
                return True                                    # and they chose to stay
        return super().eventFilter(obj, event)

    def _session_ends(self, _manager):
        self.leaving = True

    def _on_state(self, state):
        """A click on the Dock icon brings a closed window back."""
        if sys.platform == "darwin" and self.tray and state == Qt.ApplicationActive and not self.window.isVisible() \
                and not self.leaving and not (self.offer and self.offer.underMouse()):
            self.show_window()

    def close(self):
        """Transcriptor is quitting."""
        self.leaving = True
        if self.watcher:
            self.watcher.stop()
            self.watcher = None
        self.pause_shortcut()
        if self.dictation:
            self.dictation.close()
            self.dictation = None
        for w in (self.offer, self.bubble):
            if w:
                w.hide()
                w.deleteLater()
        self.offer = self.bubble = None
        if self.tray:
            self.tray.hide()
            self.tray = None
            QApplication.instance().removeEventFilter(self)
            QApplication.setQuitOnLastWindowClosed(True)
