"""Settings › Calls and dictation: what Transcriptor may do beside other programs (gui/background.py)."""

import sys
import threading

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QWidget

from .. import calls, core, desktop, live, recording
from ..i18n import here, tr
from .widgets import ComboBox, IconButton, Segmented, SettingGroup, SettingRow, ToggleSwitch, label


class ShortcutField(QLineEdit):
    """Click it and press the keys. Esc leaves it as it was."""
    chosen = Signal(str, int)                       # the shortcut, and the key's number on this keyboard
    choosing = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignCenter)
        self.setFixedWidth(236)
        self.shortcut: desktop.Shortcut | None = None

    def set_shortcut(self, text: str, code: int):
        self.shortcut = desktop.Shortcut.read(text, code)
        if not self.hasFocus():
            self._show()

    def _show(self):
        self.setText(self.shortcut.shown() if self.shortcut else "")

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.setText(tr("Press the keys…"))
        self.choosing.emit(True)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self._show()
        self.choosing.emit(False)

    def event(self, e):
        if e.type() == QEvent.Type.ShortcutOverride:         # or Ctrl+O would open files
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.clearFocus()
            return
        if e.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            self.focusNextPrevChild(e.key() == Qt.Key_Tab)
            return
        found = pressed(e)
        if found is None:
            return                                           # only Ctrl so far, or a key that types
        self.shortcut = found
        self.chosen.emit(str(found), found.code)
        self.clearFocus()


def pressed(e) -> desktop.Shortcut | None:
    """What these keys are called. Qt calls a Mac's Command key Control, and its Control key Meta."""
    mac, m = sys.platform == "darwin", e.modifiers()
    mods = [name for name, flag in (("Ctrl", Qt.MetaModifier if mac else Qt.ControlModifier), ("Alt", Qt.AltModifier),
                                    ("Shift", Qt.ShiftModifier),
                                    (desktop.WIN, Qt.ControlModifier if mac else Qt.MetaModifier)) if m & flag]
    key = QKeySequence(e.key()).toString().replace(" ", "")
    key = {"PgUp": "PageUp", "PgDown": "PageDown", "Ins": "Insert"}.get(key, key)
    code = e.nativeVirtualKey() if sys.platform in ("win32", "darwin") else -1
    if len(key) == 1 and not key.isalnum() or key not in desktop._WIN_KEYS:       # Option turned a letter into another
        table = desktop._MAC_KEYS if mac else desktop._WIN_KEYS
        key = next((k for k, n in table.items() if n == code), key)
    return desktop.Shortcut.read("+".join([*mods, key]), code)


class BackgroundPage:
    """The rows of the section and what they do. *changed* is called after every choice."""

    def __init__(self, changed):
        self.changed, self.cfg, self.background = changed, None, None
        self.offer = ToggleSwitch()
        offer = SettingRow(tr("Offer to record calls"),
                           tr("When a call begins in Zoom, Teams, your browser or another program, a small window asks "
                              "whether to record it. Nothing is recorded until you say so."), self.offer,
                           words="meeting meet webex slack whatsapp automatic microphone")
        self.again = IconButton(tr("Ask again"), variant="link", color="accent")
        self.again.clicked.connect(self._forget_never)
        self.never_text = label("", "caption", wrap=True)
        self.never_row = SettingRow(tr("Never asks for"), self.never_text, self.again)

        self.dictate = ToggleSwitch()
        self.dictate_text = label("", "caption", wrap=True)
        dictate = SettingRow(tr("Dictate into any program"), self.dictate_text, self.dictate,
                             words="voice typing speech hotkey global shortcut")
        self.keys = ShortcutField()
        self.taken = label("", "warn", wrap=True)
        self.keys_row = SettingRow(tr("Shortcut"), tr("Click it, then press the keys you want."), self.keys, [self.taken])
        self.how = Segmented([("hold", tr("Hold to talk"), ""), ("press", tr("Press to start"), "")])
        self.how_text = label("", "caption", wrap=True)
        self.how_row = SettingRow(tr("How it works"), self.how_text, self.how)
        self.mic = ComboBox()
        self.mic.addItem(tr("The default microphone"), "")
        self.mic_row = SettingRow(tr("Microphone"), "", self.mic)
        self.language = ComboBox()
        self.language.setMaxVisibleItems(14)
        self.language.addItem(tr("Same as my recordings"), "")
        for name, code in core.LANGUAGES:
            self.language.addItem(tr(name), code or "auto")
        self.language_row = SettingRow(tr("Language you speak"), tr("Choosing it is quicker and surer than detecting it."),
                                       self.language)
        self.allow = IconButton(tr("Allow it…"), variant="link", color="accent")
        self.allow.clicked.connect(self._allow)
        self.allow_row = SettingRow(
            tr("Your Mac's permission to type"),
            tr("macOS lets a program type into others only when you allow it: turn Transcriptor on in System Settings › "
               "Privacy & Security › Accessibility. Transcriptor uses it only to type what you dictate. Until then the "
               "text goes to the clipboard."), self.allow)
        self.sample = QLineEdit()
        self.sample.setPlaceholderText(tr("Click here, then use the shortcut and say something"))
        self.state = label("", "caption", wrap=True)
        self.copy = IconButton(tr("Copy"), "copy", variant="ghost", color="text2", size=15)
        last = QHBoxLayout()
        last.setSpacing(8)
        last.addWidget(self.state, 1)
        last.addWidget(self.copy)
        self.try_row = SettingRow(tr("Try it"), "", None, [self.sample, last])

        self.stay = ToggleSwitch()
        stay = SettingRow(tr("Keep running when I close the window"), here(
            tr("Transcriptor stays as a small icon by the clock, so that calls and dictation keep working. Quit from the "
               "icon's menu."),
            tr("Transcriptor stays as a small icon in the menu bar, so that calls and dictation keep working. Quit from "
               "the icon's menu.")), self.stay, words="tray background close menu bar")
        self.groups = [SettingGroup(tr("Calls"), [offer, self.never_row]),
                       SettingGroup(tr("Dictation"), [dictate, self.keys_row, self.how_row, self.mic_row,
                                                      self.language_row, self.allow_row, self.try_row]),
                       SettingGroup(tr("In the background"), [stay])]
        self._look = QTimer(self.groups[0], interval=2000)     # permission can be given while this page is open
        self._look.timeout.connect(self._refresh_permission)
        self._mics = _Found(self.groups[0])
        self._mics.found.connect(self._fill_mics)
        for w in (self.offer, self.stay):
            w.toggled.connect(self._emit)
        self.dictate.toggled.connect(self._on_dictate)
        self.how.changed.connect(lambda *_: self._emit())
        for w in (self.mic, self.language):
            w.currentIndexChanged.connect(self._emit)
        self.keys.chosen.connect(self._on_keys)
        self.keys.choosing.connect(self._on_choosing)

    def attach(self, background):
        self.background = background
        self.copy.clicked.connect(background.copy_last)

    def load(self, cfg):
        self.cfg = cfg
        widgets = (self.offer, self.dictate, self.how, self.mic, self.language, self.stay)
        for w in widgets:
            w.blockSignals(True)
        self.offer.setChecked(cfg.offer_calls)
        self.dictate.setChecked(cfg.dictate)
        self.stay.setChecked(cfg.background)
        self.keys.set_shortcut(cfg.dictate_keys, cfg.dictate_code)
        self.how.set_value("hold" if cfg.dictate_hold else "press")
        self.mic.setCurrentIndex(max(0, self.mic.findData(cfg.dictate_mic)))
        self.language.setCurrentIndex(max(0, self.language.findData(cfg.dictate_language)))
        for w in widgets:
            w.blockSignals(False)
        self._refresh()

    # -- choices ------------------------------------------------------------------- #
    def _emit(self, *_):
        c = self.cfg
        c.offer_calls, c.dictate, c.background = self.offer.isChecked(), self.dictate.isChecked(), self.stay.isChecked()
        c.dictate_hold = self.how.value() != "press"
        c.dictate_mic, c.dictate_language = self.mic.currentData() or "", self.language.currentData() or ""
        self._refresh()
        self.changed()

    def _on_dictate(self, on: bool):
        self._emit()
        if on and self.background:
            self.background.prepare()

    def _on_keys(self, text: str, code: int):
        self.cfg.dictate_keys, self.cfg.dictate_code = text, code
        self.changed()

    def _on_choosing(self, on: bool):
        if self.background:                                    # or the old keys would start dictation meanwhile
            self.background.pause_shortcut() if on else self.background.refresh()

    def _forget_never(self):
        self.cfg.call_never.clear()
        self._emit()

    def _allow(self):
        if not desktop.may_type(ask=True):
            QDesktopServices.openUrl(QUrl(desktop.ACCESSIBILITY_SETTINGS))

    # -- what is shown ------------------------------------------------------------- #
    def _refresh(self):
        c = self.cfg
        self.never_text.setText(", ".join(sorted(c.call_never.values(), key=str.casefold)))
        self.never_row.setVisible(c.offer_calls and bool(c.call_never))
        model = live.pick_model(c.models_path, language=c.dictating_in)
        self.dictate_text.setText(
            tr("Press a shortcut anywhere, speak, and the text is typed where your cursor is. It is made on this computer.")
            + ("" if core.model_on_disk(model, c.models_path, c.dictating_in) else
               " " + tr("Its quick model ({mb} MB) is downloaded once.").format(mb=round(core.model_size_mb(model)))))
        self.how_text.setText(tr("Hold the shortcut while you speak, and let go.") if c.dictate_hold else
                              tr("Press it to start, and again when you are done."))
        for row in (self.keys_row, self.how_row, self.mic_row, self.language_row, self.try_row):
            row.setVisible(c.dictate)
        if c.dictate and not self._mics.asked:
            self._mics.look()
        self._refresh_permission()
        if self.background:
            self.show_state(self.background)

    def _refresh_permission(self):
        ask = self.cfg.dictate and not desktop.may_type()
        self.allow_row.setVisible(ask)
        self._look.start() if ask else self._look.stop()

    def show_state(self, background):
        self.taken.setText(background.problem)
        self.taken.setVisible(bool(background.problem))
        text = background.last_text
        self.state.setText(background.model_state or (tr("Last: “{text}”").format(
            text=text if len(text) < 200 else text[:199] + "…") if text else ""))
        self.state.setVisible(bool(self.state.text()))
        self.copy.setVisible(bool(text) and not background.model_state)

    def _fill_mics(self, mics: list):
        self.mic.blockSignals(True)
        for ident, name in mics:
            self.mic.addItem(name, ident)
        self.mic.setCurrentIndex(max(0, self.mic.findData(self.cfg.dictate_mic)))
        self.mic.blockSignals(False)


class _Found(QWidget):
    """Looks for microphones off the interface's thread, the first time they are needed."""
    found = Signal(list)

    def __init__(self, parent):
        super().__init__(parent)
        self.hide()
        self.asked = False

    def look(self):
        self.asked = True

        def work():
            try:
                self.found.emit(recording.microphones())
            except RuntimeError:                               # the window is gone
                pass
        threading.Thread(target=work, daemon=True).start()


def available() -> bool:
    return calls.available() and desktop.available()
