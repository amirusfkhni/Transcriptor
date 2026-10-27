"""Check and correct a finished transcript: click a time to hear that line, edit the text, and save
the changes back into every file the transcript was saved as."""

import bisect
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QStyledItemDelegate,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .. import core
from .player import AudioPlayer
from .theme import theme
from .widgets import IconButton, label


class _Roomy(QStyledItemDelegate):
    """A little air above and below each line."""

    GAP = 14                                     # between the time and the text

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width(), size.height() + 12)

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.column() == 1:
            option.rect = option.rect.adjusted(self.GAP, 0, -6, 0)


class SegmentModel(QAbstractTableModel):
    """Rows of [start, end, text, edited]; the text column is editable."""

    edited = Signal()

    def __init__(self, segments, parent=None, speakers=None):
        super().__init__(parent)
        self.rows = [[s, e, t, False] for s, e, t in segments]
        self.speakers = speakers or []
        self.current = -1                       # the line being played

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 2

    def data(self, index, role=Qt.DisplayRole):
        start, _end, text, edited = self.rows[index.row()]
        col = index.column()
        if role in (Qt.DisplayRole, Qt.EditRole):
            if col == 0:
                return core.format_clock(start) if start >= 0 else ""
            return text
        if role == Qt.ForegroundRole and col == 0:
            return QColor(theme.t.accent)
        if role == Qt.BackgroundRole and index.row() == self.current:
            return theme.t.accent_soft
        if role == Qt.ToolTipRole:
            who = core.speaker_label(self.speakers[index.row()]) if self.speakers else ""
            tip = "Listen from here" if col == 0 and start >= 0 else ("Edited" if edited else "")
            return "  ·  ".join(x for x in (who, tip) if x) or None
        if role == Qt.TextAlignmentRole:
            return int((Qt.AlignRight if col == 0 else Qt.AlignLeft) | Qt.AlignVCenter)
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or index.column() != 1:
            return False
        text = " ".join(str(value).split())
        row = self.rows[index.row()]
        if not text or text == row[2]:
            return False
        row[2], row[3] = text, True
        self.dataChanged.emit(index, index)
        self.edited.emit()
        return True

    def flags(self, index):
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return base | Qt.ItemIsEditable if index.column() == 1 else base

    def set_current(self, row: int):
        if row == self.current:
            return
        old, self.current = self.current, row
        for r in (old, row):
            if 0 <= r < len(self.rows):
                self.dataChanged.emit(self.index(r, 0), self.index(r, 1), [Qt.BackgroundRole])

    @property
    def dirty(self) -> bool:
        return any(r[3] for r in self.rows)


class TranscriptEditor(QWidget):
    saved = Signal(list)                 # the files written
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Editor")
        self.model = None
        self.found = None
        self.outputs, self.media = [], None
        self.player = AudioPlayer(self)
        self.player.ready.connect(self._on_ready)
        self.player.position.connect(self._on_position)
        self.player.playing_changed.connect(self._on_playing)

        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(16, 6, 12, 8)
        bar.setSpacing(10)
        self.play_btn = IconButton("Play", "play", size=15, color="text", tooltip="Play or pause  (Ctrl+Space)")
        self.play_btn.clicked.connect(self.toggle_play)
        bar.addWidget(self.play_btn)
        self.clock = label("", "muted")
        bar.addWidget(self.clock)
        bar.addStretch(1)
        cancel = IconButton("Cancel", variant="link", tooltip="Close without saving  (Esc)")
        cancel.clicked.connect(self.cancel)
        bar.addWidget(cancel)
        self.save_btn = IconButton("Save", "check", variant="primary", color="on_accent", size=15,
                                   tooltip="Save the changes into every file  (Ctrl+S)")
        self.save_btn.clicked.connect(self.save)
        bar.addWidget(self.save_btn)
        col.addLayout(bar)
        self.hint = label("", "caption", wrap=True)
        self.hint.setContentsMargins(18, 0, 16, 8)
        col.addWidget(self.hint)

        self.table = QTableView()
        self.table.setObjectName("EditorTable")
        self.table.horizontalHeader().hide()
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setWordWrap(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.SelectedClicked)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.setItemDelegate(_Roomy(self.table))
        self.table.clicked.connect(self._clicked)
        col.addWidget(self.table, 1)

        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Ctrl+Space"), self, activated=self.toggle_play,
                  context=Qt.WidgetWithChildrenShortcut)

    # -- opening ------------------------------------------------------------- #
    def open(self, media: Path | None, outputs) -> bool:
        found = core.load_transcript(outputs)
        if found is None or not found.segments:
            return False
        self.found, self.media = found, Path(media) if media else None
        self.outputs = [Path(p) for p in outputs if Path(p).exists()]
        self.model = SegmentModel(found.segments, self, found.speakers)
        self.model.edited.connect(self._refresh)
        self.table.setModel(self.model)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 64 if found.timed else 0)
        self.table.setColumnHidden(0, not found.timed)
        self._starts = [s for s, _, _ in found.segments]
        self.play_btn.setEnabled(False)
        self.clock.setText("")
        if found.timed and self.media is not None:
            self.hint.setText("Loading the recording…")
            self.player.load(self.media)
        else:
            self.play_btn.hide()
            self.hint.setText("Double-click a line to correct it. This transcript has no timings to play along to.")
        self._refresh()
        self.table.setFocus()
        return True

    def _on_ready(self, problem: str):
        if self.model is None:
            return
        self.play_btn.show()
        self.play_btn.setEnabled(not problem)
        self.hint.setText(problem or "Click a time to listen from there  ·  double-click a line to correct it")
        self._show_clock(0.0)

    # -- listening ----------------------------------------------------------- #
    def _clicked(self, index):
        if index.column() == 0 and self.play_btn.isEnabled():
            self.player.play(self.model.rows[index.row()][0])

    def toggle_play(self):
        if not self.play_btn.isEnabled():
            return
        row = self.table.currentIndex().row()
        if self.player.is_playing or row < 0 or row == self.model.current:
            self.player.toggle()
        else:
            self.player.toggle(self.model.rows[row][0])

    def _on_position(self, seconds: float):
        row = max(0, bisect.bisect_right(self._starts, seconds + 0.05) - 1)
        self.model.set_current(row)
        if self.table.state() != QAbstractItemView.EditingState:
            self.table.scrollTo(self.model.index(row, 1), QAbstractItemView.EnsureVisible)
        self._show_clock(seconds)

    def _on_playing(self, playing: bool):
        self.play_btn.setText("Pause" if playing else "Play")
        self.play_btn.set_icon_name("pause" if playing else "play")

    def _show_clock(self, seconds: float):
        if self.player.duration:
            self.clock.setText(f"{core.format_clock(seconds)} / {core.format_clock(self.player.duration)}")

    # -- saving -------------------------------------------------------------- #
    def _refresh(self):
        self.save_btn.setEnabled(bool(self.model and self.model.dirty))

    def _commit(self):
        """Finish the edit in progress, if any, so it is part of what gets saved."""
        index = self.table.currentIndex()
        if self.table.state() == QAbstractItemView.EditingState and index.isValid():
            self.table.setCurrentIndex(self.model.index(index.row(), 0))
            self.table.setCurrentIndex(index)

    def save(self):
        self._commit()
        if not self.model or not self.model.dirty:
            return
        rows = self.model.rows
        segments = [(s, e, t) for s, e, t, _ in rows]
        words = None
        if self.found.words:
            words = [None if rows[i][3] else w for i, w in enumerate(self.found.words)]
        try:
            written = core.save_transcript(self.outputs, segments, words, self.found.meta or
                                           {"file": self.media.name if self.media else ""}, self.found.speakers)
        except OSError as exc:
            QMessageBox.warning(self, "Couldn't save", f"The changes could not be saved:\n{exc}")
            return
        self.close_editor()
        self.saved.emit(written)

    def cancel(self):
        self._commit()
        if self.model and self.model.dirty and QMessageBox.question(
                self, "Discard changes", "Close without saving your corrections?") != QMessageBox.Yes:
            return
        self.close_editor()
        self.closed.emit()

    def close_editor(self):
        self.player.close()
        self.model = None
        self.table.setModel(None)
