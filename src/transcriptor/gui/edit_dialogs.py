"""Small windows for correcting a transcript: speaker names, line times, subtitle check."""

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from .. import core
from ..i18n import tr
from . import winfx
from .theme import theme
from .widgets import IconButton, label


class _Dialog(QDialog):
    def __init__(self, title, intro="", parent=None, width=460):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(24, 20, 24, 18)
        self.root.setSpacing(8)
        self.root.addWidget(label(title, "title"))
        if intro:
            self.root.addWidget(label(intro, "muted", wrap=True))
        theme.changed.connect(self._style_titlebar)

    def buttons(self, ok_text=None, ok_icon="check", cancel_text=None):
        ok_text = tr("Save") if ok_text is None else ok_text
        cancel_text = tr("Cancel") if cancel_text is None else cancel_text
        foot = QHBoxLayout()
        foot.addStretch()
        if cancel_text:
            cancel = IconButton(cancel_text)
            cancel.clicked.connect(self.reject)
            foot.addWidget(cancel)
        self.ok = IconButton(ok_text, ok_icon, variant="primary", color="on_accent")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        foot.addWidget(self.ok)
        self.root.addSpacing(6)
        self.root.addLayout(foot)

    def _style_titlebar(self):
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)

    def showEvent(self, e):
        super().showEvent(e)
        self._style_titlebar()


class SpeakersDialog(_Dialog):
    """Give each speaker a name; hear one of their lines to tell who is who."""
    play = Signal(float)

    def __init__(self, speakers, names, first_line, parent=None, guesses=()):
        super().__init__(tr("Name the speakers"), tr("Names replace “Speaker 1”, “Speaker 2”… everywhere: in the transcript, the subtitles and the documents. Press play to hear who it is."), parent)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self.fields = {}
        for i, who in enumerate(speakers):
            start, text = first_line.get(who, (-1, ""))
            grid.addWidget(label(tr("Speaker {who}").format(who=who), "label"), i, 0)
            field = QLineEdit(names.get(str(who), ""))
            field.setPlaceholderText(tr("Speaker {who}").format(who=who))
            field.setToolTip(f"“{text[:90]}”" if text else "")
            grid.addWidget(field, i, 1)
            hear = IconButton("", "play", variant="ghost", color="accent", size=15,
                              tooltip=tr("Hear Speaker {who}: “{value}”").format(who=who, value=text[:60]))
            hear.setEnabled(start >= 0)
            hear.clicked.connect(lambda _=False, t=start: self.play.emit(t))
            grid.addWidget(hear, i, 2)
            if str(who) in guesses:
                grid.addWidget(label(tr("suggested"), "caption"), i, 3)
            self.fields[who] = field
        grid.setColumnStretch(1, 1)
        self.root.addLayout(grid)
        self.buttons()

    def names(self) -> dict:
        return {who: f.text().strip() for who, f in self.fields.items()}


def parse_clock(text: str) -> float | None:
    """"1:02:03.5", "2:03.4" or "75.2" -> seconds."""
    text = text.strip().replace(",", ".")
    if not re.fullmatch(r"\d+(:\d{1,2}){0,2}(\.\d+)?", text):
        return None
    total = 0.0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return total


def clock(seconds: float) -> str:
    whole = core.format_clock(seconds)
    return f"{whole}.{int(round((seconds % 1) * 10)) % 10}"


class TimesDialog(_Dialog):
    """When a line starts and ends."""

    def __init__(self, start, end, playhead, parent=None):
        super().__init__(tr("Adjust the line's times"), tr("Type a time such as 1:23.4, or use the moment being played."), parent, 380)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        self.start, self.end = QLineEdit(clock(start)), QLineEdit(clock(end))
        for i, (name, field) in enumerate(((tr("Starts at"), self.start), (tr("Ends at"), self.end))):
            grid.addWidget(label(name, "label"), i, 0)
            grid.addWidget(field, i, 1)
            use = IconButton(tr("Use playhead"), "clock", variant="link", color="accent", size=13,
                             tooltip=tr("Set it to {clock}, where the recording is now").format(clock=clock(playhead)))
            use.clicked.connect(lambda _=False, f=field: f.setText(clock(playhead)))
            grid.addWidget(use, i, 2)
            field.textChanged.connect(self._check)
        self.root.addLayout(grid)
        self.problem = label("", "warn", wrap=True)
        self.root.addWidget(self.problem)
        self.buttons()
        self._check()

    def values(self):
        return parse_clock(self.start.text()), parse_clock(self.end.text())

    def _check(self):
        a, b = self.values()
        msg = (tr("Write the times like 1:23.4") if a is None or b is None else
               tr("The line must end after it starts") if b <= a else "")
        self.problem.setText(msg)
        self.problem.setVisible(bool(msg))
        if hasattr(self, "ok"):
            self.ok.setEnabled(not msg)


class SubtitleCheckDialog(_Dialog):
    """What may make the subtitles hard to read, with a click to hear each place."""
    play = Signal(float)

    def __init__(self, issues, total, parent=None):
        intro = (tr("All {total} subtitles are easy to read.").format(total = total) if not issues else
                 tr("{len} thing{value} to look at in {total} subtitles. Double-click one to hear it; split long lines or shorten fast ones, then check again.").format(len = len(issues), value = 's' if len(issues) != 1 else '', total = total))
        super().__init__(tr("Subtitle check"), intro, parent, 560)
        self.list = QListWidget()
        self.list.setObjectName("IssueList")
        self.list.setVisible(bool(issues))
        self.list.setMinimumHeight(260 if issues else 0)
        for start, _end, _kind, text in issues:
            item = QListWidgetItem(f"{core.format_clock(start)}    {text}")
            item.setData(Qt.UserRole, start)
            self.list.addItem(item)
        self.list.itemDoubleClicked.connect(lambda it: self.play.emit(it.data(Qt.UserRole)))
        self.root.addWidget(self.list, 1)
        self.root.addWidget(label(tr("Checked: reading speed (up to 20 characters a second), time on screen (0.8 to 7 seconds) and overlaps."), "caption", wrap=True))
        self.buttons(tr("Close"), "", cancel_text="")
