"""Marked moments and highlights: the window to label one, the list of them all, and saving them as
quotes."""

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
)

from .. import core, editing, exports
from ..i18n import here, tr
from . import winfx
from .edit_dialogs import _Dialog
from .theme import label_color, theme
from .widgets import ComboBox, IconButton, label

COLOR_NAMES = {"yellow": tr("Yellow"), "green": tr("Green"), "blue": tr("Blue"), "purple": tr("Purple"),
               "pink": tr("Pink"), "orange": tr("Orange")}
NO_LABEL = object()                      # in the list's filter: the marks without one


def dot(color: str, size: int = 14) -> QIcon:
    """A label's colour as a small round icon."""
    px = QPixmap(size * 3, size * 3)
    px.setDevicePixelRatio(3)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(label_color(color, theme.dark) if color else QColor(theme.t.text_disabled))
    p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    p.end()
    icon = QIcon(px)
    icon.addPixmap(px, QIcon.Selected)                      # the same colour on a selected line
    return icon


def short(text: str, most: int = 180) -> str:
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "…"


class MarkDialog(_Dialog):
    """A note, a label and its colour, for a moment or for a highlighted passage."""

    def __init__(self, title: str, quote: str, labels: dict, mark: dict | None = None, parent=None,
                 on_label: bool = False):
        super().__init__(title, f"“{short(quote)}”" if quote else "", parent, 440)
        mark, self.labels = mark or {}, labels
        self.root.addSpacing(4)
        self.root.addWidget(label(tr("Note (optional)"), "label"))
        self.note = QLineEdit(mark.get("note", ""))
        self.note.setAccessibleName(tr("Note"))
        self.root.addWidget(self.note)
        self.root.addSpacing(4)
        self.root.addWidget(label(tr("Label (optional)"), "label"))
        self.name = ComboBox()
        self.name.setEditable(True)
        self.name.setInsertPolicy(ComboBox.InsertPolicy.NoInsert)
        self.name.setAccessibleName(tr("Label"))
        self.name.addItem("")
        for text, color in labels.items():
            self.name.addItem(dot(color), text)
        self.name.lineEdit().setPlaceholderText(tr("A theme or a code, such as “Night shifts”"))
        self.name.lineEdit().setMaxLength(60)
        self.name.setCurrentText(mark.get("label", ""))
        self.root.addWidget(self.name)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.colors = QButtonGroup(self)
        self.dots = {}
        for key, name in COLOR_NAMES.items():
            b = IconButton("", variant="toggle", tooltip=name)
            b.setCheckable(True)
            b.setIcon(dot(key, 18))
            b.setIconSize(QSize(18, 18))
            b.setFixedSize(36, 32)
            self.colors.addButton(b)
            row.addWidget(b)
            self.dots[key] = b
        row.addStretch()
        self.root.addLayout(row)
        self._auto = editing.next_color(labels)
        self.colors.buttonClicked.connect(lambda *_: setattr(self, "_auto", self.color))
        self.name.currentTextChanged.connect(self._on_name)
        self._on_name()
        self.buttons()
        (self.name if on_label else self.note).setFocus()

    def _on_name(self):
        name = self.values()["label"]
        for b in self.dots.values():
            b.setEnabled(bool(name))
        self.dots[self.labels.get(name, self._auto)].setChecked(True)

    def values(self) -> dict:
        name = " ".join(self.name.currentText().split())
        name = next((x for x in self.labels if x.casefold() == name.casefold()), name)     # one label, however typed
        return {"note": " ".join(self.note.text().split()), "label": name}

    @property
    def color(self) -> str:
        return next(k for k, b in self.dots.items() if b.isChecked())


def save_quotes(parent, quotes: list, stem: Path, title: str, language: str = "") -> Path | None:
    """Ask where, and save *quotes* as Word, CSV or Markdown. Raises OSError if it can't be written."""
    filters = {f"{tr(name)} (*{suffix})": suffix for suffix, name in exports.QUOTE_FORMATS.items()}
    path, chosen = QFileDialog.getSaveFileName(parent, tr("Export quotes"), str(stem) + ".docx", ";;".join(filters))
    if not path:
        return None
    out = Path(path)
    if out.suffix.lower() not in exports.QUOTE_FORMATS:
        out = out.with_name(out.name + filters.get(chosen, ".docx"))
    return exports.write_quotes(out, quotes, title, language)


class HighlightsDialog(_Dialog):
    """Every mark in the transcript, to filter by label, hear, change and export."""
    play = Signal(float)

    def __init__(self, view):
        super().__init__(tr("Highlights"), tr("The moments you marked and the lines you highlighted. Double-click one to "
                                              "hear it."), view, 620)
        self.view, self.saved = view, None
        self.filter = ComboBox()
        self.filter.setAccessibleName(tr("Which to show"))
        self.filter.setMinimumContentsLength(22)
        self.filter.currentIndexChanged.connect(lambda *_: self._fill())
        row = QHBoxLayout()
        row.addWidget(self.filter)
        row.addStretch()
        self.root.addLayout(row)
        self.list = QListWidget()
        self.list.setObjectName("IssueList")
        self.list.setWordWrap(True)
        self.list.setIconSize(QSize(14, 14))
        self.list.setMinimumHeight(240)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.itemDoubleClicked.connect(lambda *_: self.play.emit(self._current()["at"]))
        self.list.currentItemChanged.connect(lambda *_: self._refresh())
        self.root.addWidget(self.list, 1)
        self.status = label("", "caption", wrap=True)
        self.root.addWidget(self.status)
        self.buttons(tr("Export quotes…"), "download", tr("Close"))
        self.ok.clicked.disconnect()
        self.ok.clicked.connect(self.export)
        foot: QHBoxLayout = self.root.itemAt(self.root.count() - 1).layout()
        self.edit = IconButton(tr("Change…"), "edit", variant="ghost", color="text2", size=15)
        self.edit.clicked.connect(self._edit)
        self.remove = IconButton(tr("Remove"), "trash", variant="ghost", color="text2", size=15)
        self.remove.clicked.connect(self._remove)
        self.show_btn = IconButton(here(tr("Show in folder"), tr("Show in Finder")), "folder", variant="ghost",
                                   color="text2", size=15)
        self.show_btn.clicked.connect(lambda: self.saved and winfx.reveal(self.saved))
        self.show_btn.hide()
        for i, b in enumerate((self.edit, self.remove, self.show_btn)):
            foot.insertWidget(i, b)
        self.reload()

    def reload(self):
        """Read the marks again, keeping the filter."""
        meta, keep = self.view.model.meta, self.filter.currentData()
        self.quotes = exports.quotes_of(self.view.model.segments(), self.view.model.speakers(), meta, self.view.media.stem)
        self.marks = self.view.model.moments
        self.colors = editing.labels_of(meta)
        self.filter.blockSignals(True)
        self.filter.clear()
        self.filter.addItem(tr("All ({n})").format(n=len(self.marks)), None)
        for name in sorted(self.colors, key=str.casefold):
            self.filter.addItem(dot(self.colors[name]), f"{name} ({sum(m.get('label') == name for m in self.marks)})", name)
        bare = sum("label" not in m for m in self.marks)
        if bare and self.colors:
            self.filter.addItem(dot(""), tr("No label ({n})").format(n=bare), NO_LABEL)
        at = next((i for i in range(self.filter.count()) if self.filter.itemData(i) == keep), 0)
        self.filter.setCurrentIndex(at)
        self.filter.setVisible(bool(self.colors))
        self.filter.blockSignals(False)
        self._fill()

    def _shown(self) -> list:
        want = self.filter.currentData()
        return [(m, q) for m, q in zip(self.marks, self.quotes, strict=True)
                if want is None or m.get("label") == (None if want is NO_LABEL else want)]

    def _current(self) -> dict:
        return self._shown()[self.list.currentRow()][0]

    def _fill(self):
        row = self.list.currentRow()
        self.list.setUpdatesEnabled(False)
        self.list.clear()
        for _m, q in self._shown():
            head = "  ·  ".join(x for x in (core.format_clock(q.at), q.label, q.who) if x)
            item = QListWidgetItem(dot(self.colors.get(q.label, "")),
                                   f"{head}\n“{short(q.text)}”" + (f"\n{q.note}" if q.note else ""))
            self.list.addItem(item)
        self.list.setCurrentRow(min(max(row, 0), self.list.count() - 1))
        self.list.setUpdatesEnabled(True)
        self._refresh()

    def _refresh(self):
        one = self.list.currentItem() is not None
        self.edit.setEnabled(one)
        self.remove.setEnabled(one)
        self.ok.setEnabled(self.list.count() > 0)

    def _edit(self):
        if self.view.change_mark(self._current(), self):
            self.reload()

    def _remove(self):
        self.view._remove_moment(self._current())
        self.reload()

    def export(self):
        media = self.view.media
        name = self.filter.currentData()
        stem = media.stem + tr(" - quotes") + (f" ({core.clean_name(name)})" if isinstance(name, str) else "")
        try:
            out = save_quotes(self, [q for _m, q in self._shown()], media.with_name(stem), media.stem,
                              self.view.language or "")
        except OSError as exc:
            self.status.setText(tr("Couldn't save the quotes: {reason}").format(reason=exc.strerror or exc))
            return
        if out:
            self.saved = out
            self.status.setText(tr("Saved “{name}”.").format(name=out.name))
            self.show_btn.show()
