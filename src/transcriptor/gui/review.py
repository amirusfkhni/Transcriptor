"""Review a finished transcript against its recording.

Click any word to hear the recording from that moment; the word being spoken is highlighted and
the view follows along. Double-click a line (or press Enter) to correct it while it plays, and
Save writes the corrections into every file the transcript was saved as.
"""

import bisect
import contextlib
import itertools
import re
import shutil
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QKeySequence,
    QPainter,
    QPen,
    QShortcut,
    QTextLayout,
    QTextOption,
)
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QPlainTextEdit,
    QSlider,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionSlider,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .. import core, editing, matching, terms
from ..i18n import keys, keys_label, tr
from . import icons
from .assistant_view import SummaryPage, TranslationPage
from .edit_dialogs import SpeakersDialog, SubtitleCheckDialog, TimesDialog, clock
from .marks import HighlightsDialog, MarkDialog, dot
from .names_dialog import NamesDialog
from .player import RATES, AudioPlayer
from .theme import label_color, label_tint, speaker_color, theme
from .voice_widgets import VoiceBar
from .widgets import ComboBox, Divider, IconButton, Menu, Pivot, label, wheel_steps

PAD_X, PAD_Y = 10, 7                 # room around each line's text
RESUME_REWIND = 1.0                  # Play after a pause goes back this far, to catch the last words


def _x(result) -> float:
    """QTextLine.cursorToX returns (x, position) in PySide6, a plain number elsewhere."""
    return float(result[0] if isinstance(result, tuple) else result)


def word_spans(text: str, words, start: float, end: float) -> list:
    """Where each word is in *text* and when it is said: (first char, end char, start, end).
    Uses the word timings while the text still matches them; otherwise (a corrected line, or
    a transcript without word timings) the line's time is shared out by word length."""
    placed = editing.place_words(text, words)
    if placed:
        return [(a, b, w[0], w[1]) for a, b, w in placed]
    tokens = [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]
    if start < 0:
        return [(a, b, -1.0, -1.0) for a, b in tokens]
    total = sum(b - a + 1 for a, b in tokens) or 1
    spans, t, length = [], start, max(end - start, 0.01)
    for a, b in tokens:
        step = length * (b - a + 1) / total
        spans.append((a, b, t, t + step))
        t += step
    return spans


def mark_text(mark: dict) -> str:
    """A mark in a few words: its label and its note."""
    return "  ·  ".join(x for x in (mark.get("label"), mark["note"]) if x) or tr("Marked")


class ReviewModel(QAbstractTableModel):
    """One row per transcript line: its time (column 0) and its text (column 1, editable)."""

    edited = Signal()
    emptied = Signal(int)                         # everything in a line was deleted

    def __init__(self, found: core.Transcript, parent=None):
        super().__init__(parent)
        self.rows = []
        for i, (start, end, text) in enumerate(found.segments):
            self.rows.append({
                "start": start, "end": end, "text": text,
                "words": found.words[i] if found.words and i < len(found.words) else None,
                "base": found.words[i] if found.words and i < len(found.words) else None,  # as transcribed
                "who": found.speakers[i] if found.speakers and i < len(found.speakers) else 0,
            })
        self.timed = found.timed
        self.meta = dict(found.meta)
        self.starts = [r["start"] for r in self.rows]
        # A row is never changed in place, only replaced by a new one. So what is saved, and every
        # step that can be undone, is just a list of rows; a row that isn't among the saved ones
        # was corrected since.
        self._revisions = itertools.count(1)
        self.revision = 0
        self.touched: set | None = set()          # rows whose height may have changed (None: all of them)
        self.mark_saved()
        self.show_unsure = True
        self._undo, self._redo = [], []
        self.current, self.word = -1, -1          # the line and word being played
        self.query = ""                           # text being searched for, highlighted
        self._spans = {}
        self._marked = None

    # -- Qt model -------------------------------------------------------------- #
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 2

    def data(self, index, role=Qt.DisplayRole):
        row = self.rows[index.row()]
        if role in (Qt.DisplayRole, Qt.EditRole):
            if index.column() == 0:
                return core.format_clock(row["start"]) if row["start"] >= 0 else ""
            return row["text"]
        if role == Qt.ToolTipRole and index.column() == 0 and row["start"] >= 0:
            notes = [f"{core.format_clock(m['at'])}  {mark_text(m)}" for m in self.moments_in(index.row())]
            who = self.names.get(str(row["who"]))
            return "\n".join(([who] if who else []) + [tr("Play from here") + (tr("  ·  corrected") if self.corrected(index.row()) else "")] + notes)
        if role == Qt.ToolTipRole and index.column() == 1 and any(m.get("label") for m in self.moments_in(index.row())):
            return "\n".join(mark_text(m) for m in self.moments_in(index.row()))
        if role == Qt.ToolTipRole and index.column() == 1 and self.show_unsure and self.unsure(index.row()):
            return (tr("Words underlined with dots may be wrong. Click one to hear it; right-click for how the other model "
                       "heard it.") if any(len(w) > 4 for w in self.rows[index.row()]["words"]) else
                    tr("Words underlined with dots may be wrong: the model wasn't sure of them. Click one to hear it."))
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or index.column() != 1:
            return False
        text = " ".join(str(value).split())
        row = self.rows[index.row()]
        if text == row["text"]:
            return False
        if not text:
            self.emptied.emit(index.row())
            return False
        self.remember()
        self._set_text(index.row(), text)
        self.edited.emit()
        return True

    def _set_text(self, i: int, text: str):
        row = self.rows[i]
        self.rows[i] = dict(row, text=text, words=editing.realign(text, row.get("base") or row["words"]))
        self._spans.pop(i, None)
        if self.touched is not None:
            self.touched.add(i)
        self.dataChanged.emit(self.index(i, 0), self.index(i, 1))

    # -- undo -------------------------------------------------------------------- #
    def _snapshot(self):
        return list(self.rows), dict(self.meta), self.revision

    def remember(self):
        """Call before every change, so it can be undone."""
        self._undo.append(self._snapshot())
        del self._undo[:-100]
        self._redo.clear()
        self.revision = next(self._revisions)

    def _restore(self, state):
        rows, meta, self.revision = state
        self.meta = dict(meta)
        self._replace(rows)
        self.edited.emit()

    def mark_saved(self):
        self._saved = self._snapshot()
        self._saved_ids = {id(r) for r in self.rows}

    def corrected(self, row: int) -> bool:
        """Does this line differ from what is saved?"""
        return id(self.rows[row]) not in self._saved_ids

    def discard(self):
        """Back to what is saved (which can be undone too)."""
        self.remember()
        self._restore(self._saved)

    def bring_back(self, draft: core.Transcript):
        """Corrections that were never saved, from before the app was cut off."""
        def key(row):
            return row["start"], row["end"], row["text"], row["who"]
        same = {key(row): row for row in self.rows}
        rows = [same.get(key(row), row) for row in ReviewModel(draft).rows]
        self.remember()
        self.meta = dict(draft.meta)
        self._replace(rows)
        self.edited.emit()

    def _replace(self, rows):
        """Show *rows*, telling the view only about the lines that differ."""
        old, new = self.rows, list(rows)
        a = 0
        while a < min(len(old), len(new)) and old[a] is new[a]:
            a += 1
        z = 0
        while z < min(len(old), len(new)) - a and old[-1 - z] is new[-1 - z]:
            z += 1
        gone, come = len(old) - a - z, len(new) - a - z
        both = min(gone, come)
        end = a + both
        self.rows = old[:a] + new[a:end] + old[end:]
        self._reindex()
        if come > gone:
            self.beginInsertRows(QModelIndex(), end, end + come - gone - 1)
            self.rows = new
            self._reindex()
            self.endInsertRows()
        elif gone > come:
            self.beginRemoveRows(QModelIndex(), end, end + gone - come - 1)
            self.rows = new
            self._reindex()
            self.endRemoveRows()
        if come > 200 or gone > 200:
            self.touched = None
        elif self.touched is not None:                    # the line after may gain or lose its speaker's name
            self.touched.update(range(max(a - 1, 0), min(a + come + 1, len(new))))
        if new:
            self.dataChanged.emit(self.index(0, 0), self.index(len(new) - 1, 1))

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        return True

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def _reindex(self):
        self.starts = [r["start"] for r in self.rows]
        self._spans.clear()
        self.current, self.word = -1, -1

    def _structure(self, change):
        """Apply a change that adds, removes or reorders lines."""
        self.remember()
        rows = list(self.rows)
        change(rows)
        self._replace(rows)
        self.edited.emit()

    # -- editing tools ------------------------------------------------------------- #
    def replace_all(self, query, new, match_case=False, whole_words=False) -> int:
        found = [(i, *editing.replace(r["text"], query, new, match_case, whole_words))
                 for i, r in enumerate(self.rows)]
        found = [(i, t, n) for i, t, n in found if n and " ".join(t.split())]
        if not found:
            return 0
        self.remember()
        for i, text, _n in found:
            self._set_text(i, " ".join(text.split()))
        self.edited.emit()
        return sum(n for _i, _t, n in found)

    def replace_in(self, row, query, new, match_case=False, whole_words=False) -> int:
        text, n = editing.replace(self.rows[row]["text"], query, new, match_case, whole_words)
        if n and " ".join(text.split()):
            self.remember()
            self._set_text(row, " ".join(text.split()))
            self.edited.emit()
        return n

    def fillers(self, language) -> list:
        """Lines that have filler words: (row, new text, how many)."""
        out = []
        for i, r in enumerate(self.rows):
            text, n = editing.remove_fillers(r["text"], language)
            if n and text:
                out.append((i, text, n))
        return out

    def remove_fillers(self, language) -> int:
        found = self.fillers(language)
        if not found:
            return 0
        self.remember()
        for i, text, _n in found:
            self._set_text(i, text)
        self.edited.emit()
        return sum(n for *_x, n in found)

    def split(self, row: int, char: int) -> bool:
        """Split a line in two at character *char*; the time is divided where that word starts."""
        r = self.rows[row]
        text = r["text"]
        left, right = text[:char].strip(), text[char:].strip()
        if not left or not right:
            return False
        at = self.time_at(row, char) if r["start"] >= 0 else -1
        if r["start"] >= 0 and not r["start"] < at < r["end"]:
            at = r["start"] + (r["end"] - r["start"]) * len(left) / max(len(text), 1)
        w1, w2 = editing.split_words(r["words"], at) if at >= 0 else (None, None)

        def change(rows):
            b1, b2 = editing.split_words(r.get("base"), at) if at >= 0 else (None, None)
            first = dict(r, text=left, end=at if at >= 0 else r["end"], words=editing.realign(left, w1), base=b1)
            second = dict(r, text=right, start=at if at >= 0 else r["start"], words=editing.realign(right, w2),
                          base=b2)
            rows[row:row + 1] = [first, second]
        self._structure(change)
        return True

    def merge(self, row: int) -> bool:
        """Join a line with the next one."""
        if not 0 <= row < len(self.rows) - 1:
            return False
        a, b = self.rows[row], self.rows[row + 1]

        def change(rows):
            words = (a["words"] or []) + (b["words"] or []) if a["words"] and b["words"] else None
            base = (a.get("base") or []) + (b.get("base") or []) or None
            joined = dict(a, text=f"{a['text']} {b['text']}", end=max(a["end"], b["end"]), words=words,
                          base=base)
            rows[row:row + 2] = [joined]
        self._structure(change)
        return True

    def delete(self, row: int) -> bool:
        """Take a line out: something nobody said."""
        if len(self.rows) < 2:
            return False
        self._structure(lambda rows: rows.pop(row))
        return True

    def set_times(self, row: int, start: float | None = None, end: float | None = None) -> bool:
        r = self.rows[row]
        start = r["start"] if start is None else max(0.0, start)
        end = r["end"] if end is None else end
        if end <= start:
            return False
        lo = self.rows[row - 1]["start"] if row else 0.0
        hi = self.rows[row + 1]["start"] if row + 1 < len(self.rows) else float("inf")
        if not lo <= start <= hi:
            return False                                  # lines stay in order

        def change(rows):
            rows[row] = dict(r, start=start, end=end,
                             words=[w for w in (r["words"] or []) if start - 0.05 <= w[0] < end] or None,
                             base=[w for w in (r.get("base") or []) if start - 0.05 <= w[0] < end] or None)
        self._structure(change)
        return True

    def set_speaker(self, row: int, who: int):
        if self.rows[row]["who"] == who:
            return
        def change(rows):
            rows[row] = dict(rows[row], who=who)
        self._structure(change)

    @property
    def names(self) -> dict:
        return core.speaker_names(self.meta)

    def rename_speaker(self, who: int, name: str):
        old, guesses = core.speaker_names(self.meta, marked=False), core.speaker_guesses(self.meta)
        names, name = dict(old), name.strip()
        if name and name != f"Speaker {who}":
            names[str(who)] = name
        else:
            names.pop(str(who), None)
        if names == old and str(who) not in guesses:
            return
        self.remember()
        self.meta["speaker_names"] = names
        if guesses:                                   # named by hand, confirmed or taken away
            self.meta["speaker_guesses"] = [g for g in guesses if g != str(who)]
        self.layoutChanged.emit()
        self.edited.emit()

    def speaker_ids(self) -> list:
        return sorted({r["who"] for r in self.rows if r["who"]})

    # -- moments and highlights --------------------------------------------------- #
    def _marks(self) -> tuple:
        """(the marks in order, line -> its marks, label -> colour), worked out once per change."""
        key = (self.meta.get("moments"), self.meta.get("labels"), self.starts)
        if self._marked is None or any(a is not b for a, b in zip(key, self._marked[0], strict=True)):
            marks, rows = editing.marks_of(self.meta), {}
            for m in marks:
                for row in editing.marked_lines(m, self.starts):
                    rows.setdefault(row, []).append(m)
            self._marked = key, (marks, rows, editing.labels_of(self.meta))
        return self._marked[1]

    @property
    def moments(self) -> list:
        return list(self._marks()[0])

    @property
    def labels(self) -> dict:
        return dict(self._marks()[2])

    def mark_color(self, mark: dict) -> str:
        """The colour of a mark's flag, as #rrggbb."""
        name = mark.get("label")
        return label_color(self._marks()[2][name], theme.dark).name() if name else theme.t.warning

    def moments_in(self, row: int) -> list:
        return self._marks()[1].get(row, [])

    def _set_moments(self, marks: list, labels: dict | None = None):
        self.remember()
        self.meta["moments"] = marks
        used = {m["label"] for m in marks if m.get("label")}
        colors = {k: v for k, v in {**self.labels, **(labels or {})}.items() if k in used}
        if colors or "labels" in self.meta:
            self.meta["labels"] = colors
        self.layoutChanged.emit()
        self.edited.emit()

    def add_moment(self, at: float, note: str, name: str = "", color: str = "", end: float | None = None):
        mark = {"at": round(at, 2), "note": note.strip()}
        if name:
            mark["label"] = name
        if end is not None:
            mark["end"] = round(end, 2)
        self._set_moments([*self.moments, mark], {name: color} if name and color else None)

    def change_moment(self, mark: dict, note: str, name: str = "", color: str = ""):
        new = {k: v for k, v in mark.items() if k != "label"} | {"note": note.strip()} | ({"label": name} if name else {})
        self._set_moments([new if m is mark else m for m in self.moments], {name: color} if name and color else None)

    def remove_moment(self, mark: dict):
        self._set_moments([m for m in self.moments if m is not mark])

    def flags(self, index):
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return base | Qt.ItemIsEditable if index.column() == 1 else base

    # -- timing ---------------------------------------------------------------- #
    def spans(self, row: int) -> list:
        if row not in self._spans:
            r = self.rows[row]
            self._spans[row] = word_spans(r["text"], r["words"], r["start"], r["end"])
        return self._spans[row]

    def unsure(self, row: int) -> list:
        """Character ranges of the words that may be wrong."""
        words = self.rows[row]["words"]
        bad = editing.unsure_words(words)
        if not bad:
            return []
        spans = self.spans(row)
        if len(spans) != len([w for w in words if w[2].strip()]):
            return []
        real = [i for i, w in enumerate(words) if w[2].strip()]
        return [spans[real.index(i)][:2] for i in bad if i in real]

    def next_unsure(self, row: int, char: int):
        """The first word to check after character *char* of a line: (row, char), or None. Words the two
        models heard differently count as one, however many they are."""
        for r in range(max(row, 0), len(self.rows)):
            for a, _b in self.unsure(r):
                if r > row or a > char:
                    return r, a
        return None

    def use_second(self, row: int, char: int) -> bool:
        """The second model's words in place of the first's."""
        r = self.rows[row]
        found = editing.use_second(r["text"], r["words"], char)
        if found is None:
            return False
        self.remember()
        self.rows[row] = dict(r, text=found[0], words=found[1], base=None)
        self._spans.pop(row, None)
        if self.touched is not None:
            self.touched.add(row)
        self.dataChanged.emit(self.index(row, 0), self.index(row, 1))
        self.edited.emit()
        return True

    def time_at(self, row: int, char: int) -> float:
        """When the word at character *char* of a line is said (-1 for a transcript without timings)."""
        spans = self.spans(row)
        if not spans:
            return self.rows[row]["start"]
        for _a, b, t0, _t1 in spans:
            if char < b:
                return t0
        return spans[-1][2]

    def locate(self, seconds: float) -> tuple[int, int]:
        """The line and word being said at *seconds*."""
        if not self.rows or not self.timed:
            return -1, -1
        row = max(0, bisect.bisect_right(self.starts, seconds + 1e-3) - 1)
        word = -1
        for i, (_a, _b, t0, _t1) in enumerate(self.spans(row)):
            if t0 <= seconds + 1e-3:
                word = i
        return row, word

    def set_playhead(self, seconds: float) -> bool:
        """Highlight what is being said; True when that moved to another line."""
        row, word = self.locate(seconds)
        if (row, word) == (self.current, self.word):
            return False
        old, moved = self.current, row != self.current
        self.current, self.word = row, word
        for r in {old, row}:
            if 0 <= r < len(self.rows):
                self.dataChanged.emit(self.index(r, 0), self.index(r, 1))
        return moved

    def turn(self, row: int) -> str:
        """The speaker's name where a new speaker starts, else ""."""
        who = self.rows[row]["who"]
        if not who or (row and self.rows[row - 1]["who"] == who):
            return ""
        return self.names.get(str(who)) or tr("Speaker {who}").format(who=who)

    # -- results --------------------------------------------------------------- #
    @property
    def dirty(self) -> bool:
        return self.revision != self._saved[2]

    def segments(self):
        return [(r["start"], r["end"], r["text"]) for r in self.rows]

    def words(self):
        if not any(r["words"] for r in self.rows):
            return None
        return [r["words"] for r in self.rows]

    def speakers(self):
        who = [r["who"] for r in self.rows]
        return who if any(who) else None

    def matches(self, query: str) -> list:
        q = matching.fold(query)
        return [i for i, r in enumerate(self.rows) if q in matching.fold(r["text"])] if q.strip() else []


class _Layouts:
    """Lays out a line's text exactly as it is painted, so clicks and highlights find the right word."""

    def __init__(self, view: "ReviewTable"):
        self.view = view
        self._heights, self._font = {}, None

    def height(self, text: str, width: float) -> float:
        """How tall a line is. Remembered: a new theme or an edit asks again for every line."""
        if self._font != self.view.font() or len(self._heights) > 20000:
            self._heights, self._font = {}, QFont(self.view.font())
        key = (text, width)
        if key not in self._heights:
            self._heights[key] = self.make(text, width)[1]
        return self._heights[key]

    def make(self, text: str, width: float) -> tuple[QTextLayout, float]:
        layout = QTextLayout(text, self.view.font())
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        rtl = _rtl(text)
        opt.setTextDirection(Qt.RightToLeft if rtl else Qt.LeftToRight)
        opt.setAlignment(Qt.AlignRight if rtl else Qt.AlignLeft)
        layout.setTextOption(opt)
        layout.beginLayout()
        fm = QFontMetricsF(self.view.font())
        height, leading = 0.0, fm.leading() + 3
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max(width, 20))
            line.setPosition(QPointF(0, height))
            height += line.height() + leading
        layout.endLayout()
        return layout, max(height - leading, fm.height())


def _rtl(text: str) -> bool:
    if text.isascii():
        return False
    from .. import documents
    return documents.is_rtl(text)


class TextDelegate(QStyledItemDelegate):
    """Paints a line's text with the word being said highlighted, finds the word under a click,
    and edits the line in place."""

    clicked = Signal(int, int)        # row, character

    def __init__(self, view: "ReviewTable"):
        super().__init__(view)
        self.view = view
        self.layouts = _Layouts(view)
        self.last_char = None

    def _box(self, x: float, width: float, text: str) -> tuple[float, float]:
        """Where a line's text begins and how wide it may be. On a wide window the lines stay short
        enough to read comfortably; Persian and Arabic keep to the right-hand side."""
        room = max(width - 2 * PAD_X, 20)
        wide = min(room, max(self.view.font().pixelSize(), 11) * 56)
        return x + PAD_X + (room - wide if _rtl(text) else 0), wide

    def _width(self) -> float:
        return self._box(0, self.view.columnWidth(1), "")[1]

    def sizeHint(self, option, index):
        width = self._width()
        return QSize(int(width), self.row_height(index.data(), width))

    def row_height(self, text: str, width: float) -> int:
        return int(self.layouts.height(text, width) + 2 * PAD_Y + 1)

    def paint(self, painter: QPainter, option, index):
        model: ReviewModel = index.model()
        row = index.row()
        t = theme.t
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        _paint_background(painter, option, model, row)
        text = index.data()
        x, width = self._box(option.rect.x(), option.rect.width(), text)
        layout, _h = self.layouts.make(text, width)
        origin = QPointF(x, option.rect.y() + PAD_Y)
        names = [m["label"] for m in model.moments_in(row) if m.get("label")]
        if names:                                          # highlighted: its first label's colour behind the text
            colors = model.labels
            self._mark(painter, layout, origin, 0, len(text), label_tint(colors[names[0]], theme.dark))
            painter.setPen(Qt.NoPen)
            for i, name in enumerate(list(dict.fromkeys(names))[:3]):       # and a stripe for each
                painter.setBrush(label_color(colors[name], theme.dark))
                painter.drawRoundedRect(QRectF(option.rect.x() + 3 * i, option.rect.y() + PAD_Y, 2,
                                               option.rect.height() - 2 * PAD_Y), 1, 1)
        if model.query:                                    # what Find is looking for
            for a, b in matching.spans(text, model.query):
                self._mark(painter, layout, origin, a, b, QColor(255, 196, 0, 110))
        if model.show_unsure:                              # words worth checking
            for a, b in model.unsure(row):
                self._underline(painter, layout, origin, a, b, QColor(t.warning))
        if row == model.current and model.word >= 0:      # the word being said
            spans = model.spans(row)
            if model.word < len(spans):
                a, b, _t0, _t1 = spans[model.word]
                accent = QColor(t.accent)
                accent.setAlpha(70 if theme.dark else 55)
                self._mark(painter, layout, origin, a, b, accent)
        painter.setPen(QColor(t.text))
        layout.draw(painter, origin)
        painter.restore()

    @staticmethod
    def _mark(painter, layout, origin, a, b, color):
        for i in range(layout.lineCount()):
            line = layout.lineAt(i)
            lo, hi = line.textStart(), line.textStart() + line.textLength()
            if b <= lo or a >= hi:
                continue
            x1, x2 = _x(line.cursorToX(max(a, lo))), _x(line.cursorToX(min(b, hi)))
            rect = QRectF(min(x1, x2) - 2, line.y(), abs(x2 - x1) + 4, line.height())
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(rect.translated(origin), 4, 4)

    @staticmethod
    def _underline(painter, layout, origin, a, b, color):
        pen = QPen(color, 1.6, Qt.DotLine)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        for i in range(layout.lineCount()):
            line = layout.lineAt(i)
            lo, hi = line.textStart(), line.textStart() + line.textLength()
            if b <= lo or a >= hi:
                continue
            x1, x2 = _x(line.cursorToX(max(a, lo))), _x(line.cursorToX(min(b, hi)))
            y = line.y() + line.ascent() + 3
            painter.drawLine(QPointF(min(x1, x2), y) + origin, QPointF(max(x1, x2), y) + origin)

    def char_at(self, rect, text, pos) -> int:
        x, width = self._box(rect.x(), rect.width(), text)
        layout, _h = self.layouts.make(text, width)
        local = QPointF(pos) - QPointF(x, rect.y() + PAD_Y)
        for i in range(layout.lineCount()):
            line = layout.lineAt(i)
            if local.y() < line.y() + line.height() or i == layout.lineCount() - 1:
                return line.xToCursor(local.x())
        return 0

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            char = self.char_at(option.rect, index.data(), event.position())
            self.last_char = char
            self.clicked.emit(index.row(), char)
        return super().editorEvent(event, model, option, index)

    # -- editing a line -------------------------------------------------------- #
    def createEditor(self, parent, option, index):
        editor = LineEditor(parent)
        editor.setAcceptDrops(False)                     # a file dropped here is for the queue, not the text
        editor.setFont(self.view.font())
        if _rtl(index.data() or ""):
            opt = editor.document().defaultTextOption()
            opt.setTextDirection(Qt.RightToLeft)
            opt.setAlignment(Qt.AlignRight)
            editor.document().setDefaultTextOption(opt)
        editor.submitted.connect(lambda: self._finish(editor))
        editor.moved.connect(lambda step, row=index.row(): self._finish(editor, row + step))
        return editor

    def _finish(self, editor, next_row=None):
        """Keep the change; with *next_row*, go on to correct that line."""
        self.commitData.emit(editor)
        self.closeEditor.emit(editor, QAbstractItemDelegate.NoHint)
        model = self.view.model()
        if next_row is not None and model is not None and 0 <= next_row < model.rowCount():
            index = model.index(next_row, 1)
            self.last_char = None
            self.view.setCurrentIndex(index)
            QTimer.singleShot(0, lambda: next_row < model.rowCount() and self.view.edit(model.index(next_row, 1)))

    def setEditorData(self, editor, index):
        editor.setPlainText(index.data(Qt.EditRole))
        cursor = editor.textCursor()
        cursor.setPosition(min(self.last_char if self.last_char is not None else len(editor.toPlainText()),
                               len(editor.toPlainText())))
        editor.setTextCursor(cursor)

    def setModelData(self, editor, model, index):
        model.setData(index, editor.toPlainText())

    def updateEditorGeometry(self, editor, option, index):
        x, width = self._box(option.rect.x(), option.rect.width(), index.data() or "")
        editor.setGeometry(int(x) - 6, option.rect.y() + 2, int(width) + 12, option.rect.height() - 4)


class TimeDelegate(QStyledItemDelegate):
    """The line's time (click it to play from there) and, where a new speaker starts, their name."""

    clicked = Signal(int)

    def sizeHint(self, option, index):
        return QSize(70, self.row_height(2 if index.model().turn(index.row()) else 1))

    def row_height(self, lines: int) -> int:
        return int(lines * QFontMetricsF(self._font()).height() + 2 * PAD_Y + 2)

    def _font(self, option=None):
        f = QFont(self.parent().font())
        f.setPixelSize(max(11, int(f.pixelSize() * 0.82)) if f.pixelSize() > 0 else 12)
        return f

    def paint(self, painter, option, index):
        model: ReviewModel = index.model()
        row = index.row()
        t = theme.t
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        _paint_background(painter, option, model, row)
        f = self._font(option)
        painter.setFont(f)
        fm = QFontMetricsF(f)
        text_top = option.rect.y() + PAD_Y + (QFontMetricsF(self.parent().font()).ascent() - fm.ascent())
        r = QRectF(option.rect.x(), text_top, option.rect.width() - 8, fm.height())
        painter.setPen(QColor(t.accent))
        painter.drawText(r, Qt.AlignRight | Qt.AlignTop, index.data())
        if model.corrected(row):                      # a small dot: corrected, not saved yet
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(t.accent))
            painter.drawEllipse(QPointF(option.rect.x() + 7, text_top + fm.height() / 2), 2.5, 2.5)
        marks = [m for m in model.moments_in(row) if row == editing.marked_lines(m, model.starts)[0]]
        if marks:                                         # a moment marked here: a flag before the time
            x = r.right() - fm.horizontalAdvance(index.data() or "") - 16
            painter.drawPixmap(int(x), int(text_top + (fm.height() - 12) / 2),
                               icons.pixmap("flag", model.mark_color(marks[0]), 12, 2.0))
        name = model.turn(row)
        if name:
            f.setWeight(QFont.DemiBold)
            painter.setFont(f)
            painter.setPen(speaker_color(model.rows[row]["who"], theme.dark))
            shown = QFontMetricsF(f).elidedText(name, Qt.ElideRight, r.width() - 8)
            painter.drawText(r.translated(0, fm.height()), Qt.AlignRight | Qt.AlignTop, shown)
        view = self.parent()
        if row == view.currentIndex().row() and view.hasFocus():      # where the keyboard is
            painter.fillRect(QRectF(option.rect.x(), option.rect.y() + 3, 3, option.rect.height() - 6), QColor(t.accent))
        painter.restore()

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            self.clicked.emit(index.row())
        return super().editorEvent(event, model, option, index)


def _paint_background(painter, option, model, row):
    t = theme.t
    if row == model.current:
        color = QColor(t.accent)
        color.setAlpha(26 if theme.dark else 18)
        painter.fillRect(option.rect, color)
    elif option.state & (QStyle.State_MouseOver | QStyle.State_Selected):
        painter.fillRect(option.rect, t.row_hover)


class LineEditor(QPlainTextEdit):
    """Corrects one line in place: Enter keeps the change, Esc throws it away, Tab and
    Shift+Tab keep it and go on to the next or previous line."""

    submitted = Signal()
    moved = Signal(int)                      # +1 next line, -1 previous line

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("LineEditor")
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & Qt.ShiftModifier:
            self.submitted.emit()
            return
        super().keyPressEvent(e)

    def event(self, e):
        # Tab never reaches keyPressEvent: the focus chain takes it first
        if e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            self.moved.emit(-1 if e.key() == Qt.Key_Backtab or e.modifiers() & Qt.ShiftModifier else 1)
            return True
        return super().event(e)


class SeekSlider(QSlider):
    """A time bar that jumps to where it is clicked (and can still be dragged from there), with a
    small mark at each moment the user noted."""

    marks: list = []                         # milliseconds
    colors: list = []                        # and the colour of each

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self.marks or self.maximum() <= 0:
            return
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        groove = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
        handle = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        span = groove.width() - handle.width()
        for ms, color in zip(self.marks, self.colors, strict=True):
            p.setBrush(QColor(color))
            x = groove.x() + handle.width() / 2 + span * min(max(ms / self.maximum(), 0), 1)
            p.drawRoundedRect(QRectF(x - 1.5, groove.center().y() - 8, 3, 5), 1.5, 1.5)
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.isEnabled():
            opt = QStyleOptionSlider()
            self.initStyleOption(opt)
            groove = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
            handle = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
            if not handle.contains(e.position().toPoint()):
                span = groove.width() - handle.width()
                x = e.position().x() - groove.x() - handle.width() / 2
                value = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(x), max(span, 1))
                self.setValue(value)                     # the handle is now under the mouse: drag from here
        super().mousePressEvent(e)


class ReviewTable(QTableView):
    scrolled_by_user = Signal()
    zoom = Signal(int)                       # Ctrl+wheel: larger (+1) or smaller (-1) text
    space_pressed = Signal()                 # play / pause, like any player (Ctrl+Space works while typing)
    menu_requested = Signal(int, int, QPoint)    # row, character, where (right-click on a line)
    mark_pressed = Signal()                  # M: mark this moment
    highlight_pressed = Signal()             # H: highlight the selected lines

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ReviewTable")
        self.horizontalHeader().hide()
        self.verticalHeader().hide()
        self.setShowGrid(False)
        self.setWordWrap(True)
        self.setTabKeyNavigation(False)              # Tab goes on to the player; the arrow keys move between lines
        self.setAccessibleName(tr("Transcript"))
        self.setMouseTracking(True)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ContiguousSelection)     # Shift+click: several lines
        self.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.viewport().setCursor(Qt.PointingHandCursor)
        self._relayout = QTimer(self, singleShot=True, interval=60)
        self._relayout.timeout.connect(self.resizeRowsToContents)

    def resizeRowsToContents(self):
        """What Qt does, without asking about every cell through the model: a long recording has
        thousands of lines, and the window stands still meanwhile."""
        model = self.model()
        if model is None:
            return
        times, texts = self.itemDelegateForColumn(0), self.itemDelegateForColumn(1)
        beside = [0, 0] if self.isColumnHidden(0) else [times.row_height(1), times.row_height(2)]
        width, least = texts._width(), self.verticalHeader().minimumSectionSize()
        for row, line in enumerate(model.rows):
            high = max(texts.row_height(line["text"], width), beside[bool(model.turn(row))], least)
            if high != self.rowHeight(row):
                self.setRowHeight(row, high)

    def keyPressEvent(self, e):
        index = self.currentIndex()
        if e.key() == Qt.Key_Space and not e.modifiers() and self.state() != QAbstractItemView.EditingState:
            self.space_pressed.emit()
            return
        if e.key() == Qt.Key_M and not e.modifiers() and self.state() != QAbstractItemView.EditingState:
            self.mark_pressed.emit()
            return
        if e.key() == Qt.Key_H and not e.modifiers() and self.state() != QAbstractItemView.EditingState:
            self.highlight_pressed.emit()
            return
        if (e.key() in (Qt.Key_Return, Qt.Key_Enter) and index.isValid()
                and self.state() != QAbstractItemView.EditingState):
            self.itemDelegateForColumn(1).last_char = None       # the cursor goes to the end
            self.edit(self.model().index(index.row(), 1))
            return
        super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        index = self.indexAt(e.pos())
        if not index.isValid() or self.model() is None:
            return
        if not self.selectionModel().isRowSelected(index.row(), QModelIndex()):
            self.setCurrentIndex(self.model().index(index.row(), 1))
        char = -1
        if index.column() == 1:
            rect = self.visualRect(index)
            char = self.itemDelegateForColumn(1).char_at(rect, index.data(), e.pos())
        self.menu_requested.emit(index.row(), char, e.globalPos())

    def selected_rows(self) -> list:
        return sorted({i.row() for i in self.selectionModel().selectedRows()}) if self.selectionModel() else []

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            if steps := wheel_steps(self, e):
                self.zoom.emit(steps)
            return
        self.scrolled_by_user.emit()
        super().wheelEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout.start()

    @property
    def editing(self) -> bool:
        return self.state() == QAbstractItemView.EditingState


class ReviewView(QWidget):
    """A finished transcript with its recording: listen, follow along, correct, save."""

    saved = Signal(list)              # the files written
    zoom = Signal(int)
    requeue = Signal(object)          # the recording, to transcribe again
    rate_changed = Signal(float)
    report = Signal(str, str)         # open the report window: message, details
    problem = Signal(str, str)        # something went wrong: message, details
    open_settings = Signal()
    tab_changed = Signal(str)
    replace_requested = Signal()      # Ctrl+R: the find bar, with Replace
    unsure_changed = Signal(bool)
    toast = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.model: ReviewModel | None = None
        self.media: Path | None = None            # the recording, as the history knows it
        self._prints: dict = {}                   # the transcript files as they were when opened
        self._draft_timer = QTimer(self, singleShot=True)
        self._draft_timer.timeout.connect(self._keep_draft)
        self.playing_from: Path | None = None     # where it was found, if it moved
        self.outputs: list[Path] = []
        self.follow = True
        self._loop_row = -1
        self._checked = None                               # the word next_unsure() went to: (row, char)
        self._matches, self._match = [], -1
        self.player = AudioPlayer(self)
        self._view = None
        self._new_theme = QTimer(self, singleShot=True, interval=0, timeout=lambda: self.set_view(*self._view))
        theme.changed.connect(self._on_theme)
        self.player.ready.connect(self._on_ready)
        self.player.position.connect(self._on_position)
        self.player.playing_changed.connect(self._on_playing)
        self.player.output_changed.connect(self._on_output)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        tabs = QHBoxLayout()
        tabs.setContentsMargins(10, 0, 12, 0)
        self.tabs = Pivot([("transcript", tr("Transcript"), ""), ("summary", tr("Summary"), ""),
                               ("translation", tr("Translation"), "")])
        self.tabs.set_value("transcript")
        self.tabs.changed.connect(self.show_tab)
        tabs.addWidget(self.tabs)
        tabs.addStretch()
        self.undo_btn = IconButton("", "undo", variant="ghost", color="text2", size=16, tooltip=tr("Undo  (Ctrl+Z)"))
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn = IconButton("", "redo", variant="ghost", color="text2", size=16, tooltip=tr("Redo  (Ctrl+Y)"))
        self.redo_btn.clicked.connect(self.redo)
        self.tools_btn = IconButton(tr("Edit"), "wand", variant="ghost", color="text2", size=15,
                                    tooltip=tr("Tools for correcting the transcript"))
        self.tools_btn.clicked.connect(self._show_tools)
        for b in (self.undo_btn, self.redo_btn, self.tools_btn):
            tabs.addWidget(b)
        outer.addLayout(tabs)
        outer.addWidget(Divider())
        outer.addSpacing(6)
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.cfg = None
        self.language = None
        self.transcript_page = QWidget()
        self.pages.addWidget(self.transcript_page)
        self.summary = SummaryPage()
        self.translation = TranslationPage()
        for page in (self.summary, self.translation):
            page.seek.connect(self._play_at)
            page.report.connect(self.report.emit)
            page.problem.connect(self.problem.emit)
            page.open_settings.connect(self.open_settings.emit)
            self.pages.addWidget(page)
        col = QVBoxLayout(self.transcript_page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        self.save_bar = QFrame()
        self.save_bar.setObjectName("SaveBar")
        bar = QHBoxLayout(self.save_bar)
        bar.setContentsMargins(14, 6, 8, 6)
        self.save_note = label("")
        bar.addWidget(self.save_note, 1)
        discard = IconButton(tr("Discard"), variant="link", tooltip=tr("Throw away the corrections"))
        discard.clicked.connect(self.discard)
        bar.addWidget(discard)
        self.save_btn = IconButton(tr("Save"), "check", variant="primary", color="on_accent", size=15,
                                   tooltip=tr("Save the corrections into every file  (Ctrl+S)"))
        self.save_btn.clicked.connect(self.save)
        bar.addWidget(self.save_btn)
        wrap = QHBoxLayout()
        wrap.setContentsMargins(12, 4, 12, 4)
        wrap.addWidget(self.save_bar)
        col.addLayout(wrap)
        self.save_bar.hide()

        self.banner = QFrame()
        self.banner.setObjectName("ReviewBanner")
        row = QHBoxLayout(self.banner)
        row.setContentsMargins(12, 8, 8, 8)
        row.setSpacing(10)
        self.banner_text = label("", "muted", wrap=True)
        row.addWidget(self.banner_text, 1)
        self.banner_btn = IconButton("", variant="link", color="accent")
        self.banner_btn.clicked.connect(self._banner_action)
        row.addWidget(self.banner_btn, 0, Qt.AlignVCenter)
        wrap = QHBoxLayout()
        wrap.setContentsMargins(12, 4, 12, 6)
        wrap.addWidget(self.banner)
        col.addLayout(wrap)
        self.banner.hide()
        self._banner_kind = ""

        self.voice_bar = VoiceBar()
        self.voice_bar.play.connect(self._play_at)
        self.voice_bar.changed.connect(self._changed)
        self.voice_bar.toast.connect(self.toast.emit)
        wrap = QHBoxLayout()
        wrap.setContentsMargins(12, 4, 12, 6)
        wrap.addWidget(self.voice_bar)
        col.addLayout(wrap)

        self.table = ReviewTable()
        self.text_delegate = TextDelegate(self.table)
        self.time_delegate = TimeDelegate(self.table)
        self.table.setItemDelegateForColumn(1, self.text_delegate)
        self.table.setItemDelegateForColumn(0, self.time_delegate)
        self.text_delegate.clicked.connect(self._word_clicked)
        self.time_delegate.clicked.connect(lambda row: self._word_clicked(row, 0))
        self.table.verticalScrollBar().sliderPressed.connect(self._user_scrolled)
        self.table.scrolled_by_user.connect(self._user_scrolled)
        self.table.space_pressed.connect(self.toggle_play)
        self.table.menu_requested.connect(self._line_menu)
        self.table.mark_pressed.connect(self.mark_moment)
        self.table.highlight_pressed.connect(lambda: self.highlight(self.table.selected_rows()))
        self.table.zoom.connect(self.zoom.emit)
        self.back_to_line = IconButton(tr("Back to the playing line"), "arrow-down", variant="primary",
                                       color="on_accent", size=14, parent=self.table)
        self.back_to_line.clicked.connect(self.follow_playhead)
        self.back_to_line.hide()
        self.table.verticalScrollBar().valueChanged.connect(lambda *_: self._refresh_back_button())
        self._pending_play: float | None = None
        col.addWidget(self.table, 1)
        outer.addWidget(self._build_player_bar())

        actions = (("Ctrl+Space", self.toggle_play), ("Alt+Left", lambda: self._skip(-5)),
                             ("Alt+Right", lambda: self._skip(5)), ("Ctrl+S", self.save),
                             ("Ctrl+1", lambda: self.show_tab("transcript")), ("Ctrl+2", lambda: self.show_tab("summary")),
                             ("Ctrl+3", lambda: self.show_tab("translation")), ("F8", self.next_unsure))
        if sys.platform != "darwin":                         # there the menu bar has them
            actions += (("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo))
        for shortcut, action in {keys(k): fn for k, fn in actions}.items():
            QShortcut(QKeySequence(shortcut), self, activated=action, context=Qt.WidgetWithChildrenShortcut)

    def _build_player_bar(self):
        bar = QFrame()
        bar.setObjectName("PlayerBar")
        bar.setLayoutDirection(Qt.LeftToRight)         # time runs left to right in every language
        row = QHBoxLayout(bar)
        row.setContentsMargins(12, 8, 12, 10)
        row.setSpacing(6)
        self.back_btn = IconButton("", "back-5", variant="ghost", color="text2", size=18,
                                   tooltip=tr("Back 5 seconds  (Alt+Left)"))
        self.back_btn.clicked.connect(lambda: self._skip(-5))
        self.play_btn = IconButton("", "play", variant="ghost", color="accent", size=20,
                                   tooltip=tr("Play or pause  (Space, or Ctrl+Space while typing)"))
        self.play_btn.clicked.connect(self.toggle_play)
        self.fwd_btn = IconButton("", "forward-5", variant="ghost", color="text2", size=18,
                                  tooltip=tr("Forward 5 seconds  (Alt+Right)"))
        self.fwd_btn.clicked.connect(lambda: self._skip(5))
        for b in (self.back_btn, self.play_btn, self.fwd_btn):
            b.setFixedSize(36, 34)
        self.clock = label("0:00", "muted")
        self.clock.setMinimumWidth(92)
        self.clock.setAlignment(Qt.AlignCenter)
        self.slider = SeekSlider(Qt.Horizontal)
        self.slider.setCursor(Qt.PointingHandCursor)
        self.slider.setToolTip(tr("Click or drag to jump to any moment"))
        self.slider.sliderReleased.connect(lambda: self._seek(self.slider.value() / 1000))
        self.slider.sliderMoved.connect(lambda v: self.clock.setText(self._clock_text(v / 1000)))
        self.repeat_btn = IconButton("", "repeat", variant="toggle", color="text2", size=17,
                                     tooltip=tr("Repeat the line being played"))
        self.repeat_btn.setCheckable(True)
        self.repeat_btn.setFixedSize(36, 34)
        self.repeat_btn.toggled.connect(self._on_repeat)
        self.speed = ComboBox()
        for r in RATES:
            self.speed.addItem(f"{r:g}×", r)
        self.speed.setToolTip(tr("Playback speed (the voice keeps its pitch)"))
        self.speed.setMinimumContentsLength(4)
        self.speed.setFixedWidth(84)
        self.speed.currentIndexChanged.connect(self._on_speed)
        transport = QHBoxLayout()
        transport.setSpacing(2)
        for w in (self.back_btn, self.play_btn, self.fwd_btn):
            transport.addWidget(w)
        row.setSpacing(8)
        row.addLayout(transport)
        row.addWidget(self.clock)
        row.addWidget(self.slider, 1)
        self.mark_btn = IconButton("", "flag", variant="ghost", color="text2", size=17,
                                   tooltip=tr("Mark this moment with a note  (M)  ·  your marked moments"))
        self.mark_btn.setFixedSize(36, 34)
        self.mark_btn.clicked.connect(self._show_moments)
        row.addWidget(self.mark_btn)
        row.addWidget(self.repeat_btn)
        row.addWidget(self.speed)
        self.player_controls = [self.mark_btn, self.back_btn, self.play_btn, self.fwd_btn, self.slider, self.repeat_btn,
                                self.speed]
        self._enable_player(False)
        self.player_bar = bar
        return bar

    # -- opening --------------------------------------------------------------- #
    def open(self, media, outputs) -> bool:
        """Show *media*'s transcript. Uses the review copy (exact word timings) when it still
        matches the files, else reads the files themselves."""
        media = Path(media)
        found = core.load_review(media, outputs) or core.load_transcript(outputs)
        if found is None:
            return False
        self.close()
        self.media, self.playing_from = media, media
        self.outputs = [Path(p) for p in outputs if Path(p).exists()]
        self.language = found.meta.get("language") or None
        self._as_saved = [t for _, _, t in found.segments]      # what a save teaches is measured from here
        self.model = ReviewModel(found, self)
        self.model.edited.connect(self._changed)
        self.model.show_unsure = getattr(self, "_show_unsure", True)
        self.model.emptied.connect(self._delete, Qt.QueuedConnection)       # once the editor has closed
        self.model.query = ""
        self.table.setModel(self.model)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._fit_names()
        self.table.setColumnHidden(0, not found.timed)
        self.table.scrollToTop()
        self.model.touched = None
        self._prints = {}
        for p in self.outputs:
            with contextlib.suppress(OSError):
                self._prints[p] = core._fingerprint(p)
        draft = core.load_review(media, outputs, core.draft_path(media))
        if draft is not None and draft.segments:
            self.model.bring_back(draft)
            QTimer.singleShot(400, self, lambda: self.toast.emit(
                tr("The corrections you hadn't saved are back. Save them, or press Discard.")))
        self.voice_bar.open(self.model, media, self.cfg)
        self._changed()
        self._loop_row = -1
        self.follow = True
        if not found.segments:
            self._show_banner("empty", tr("This transcript is empty: no speech was found in the recording."), "")
        elif not found.timed:
            self._show_banner("untimed", tr("This transcript was saved without timings, so it can't play along. Transcribe it again to listen while you correct it."),
                              tr("Transcribe again") if media.exists() else "")
        else:
            self._hide_banner()
            self.player.load(media)
        self._feed_pages()
        return True

    def close(self):
        self._draft_timer.stop()
        self._pending_play = None
        self.back_to_line.hide()
        self.summary.clear()
        self.translation.clear()
        self.player.close()
        self._enable_player(False)
        self.model = None
        self.voice_bar.close_transcript()
        self.table.setModel(None)
        self.save_bar.hide()
        self._hide_banner()

    @property
    def is_open(self) -> bool:
        return self.model is not None

    # -- summary and translation ------------------------------------------------ #
    def _feed_pages(self):
        if self.model is None or self.cfg is None:
            return
        for page in (self.summary, self.translation):
            page.set_source(self.cfg, self.media, self.model.segments(), self.model.speakers(), self.language,
                            dict(self.model.names))

    def show_tab(self, name: str):
        self.commit_typing()
        if name != "transcript":
            self._feed_pages()
        self.tabs.set_value(name)
        self.pages.setCurrentWidget({"summary": self.summary, "translation": self.translation}.get(
            name, self.transcript_page))
        for b in (self.undo_btn, self.redo_btn, self.tools_btn):
            b.setVisible(name == "transcript")
        self._refresh_back_button()
        if name == "translation":
            self.translation.set_playhead(self.playhead)
        self.tab_changed.emit(name)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._refresh_back_button()

    @property
    def tab(self) -> str:
        return self.tabs.value() or "transcript"

    def results_changed(self, media):
        """Results made in the background for *media* (after it was transcribed)."""
        if self.media is not None and core._norm_path(media) == core._norm_path(self.media):
            from .. import assistant
            results = assistant.load_results(self.media)
            self.summary.set_result(results)
            self.translation.set_result(results)

    def _play_at(self, seconds: float):
        if self.player.loaded:
            self.follow = True
            self.player.play(seconds)

    @property
    def dirty(self) -> bool:
        return bool(self.model and self.model.dirty)

    def _on_ready(self, problem: str):
        if self.model is None:
            return
        if problem == "missing":
            self._show_banner("missing", tr("The recording “{name}” was moved or deleted, so it can't be played.").format(name=self.media.name), tr("Find it…"))
            return
        if problem:
            self._show_banner("problem", problem, "")
            return
        if self.player.no_speakers:
            self._show_banner("speakers", tr("No speakers or headphones found: it plays, but you won't hear it."), "")
        self._enable_player(True)
        self.slider.setRange(0, int(self.player.duration * 1000))
        self._on_position(0.0)
        if self._pending_play is not None:
            at, self._pending_play = self._pending_play, None
            self.play_from(at)

    def _enable_player(self, on: bool):
        for w in self.player_controls:
            w.setEnabled(on)
        self.clock.setText(self._clock_text(0.0) if on else "")

    def _show_banner(self, kind, text, action):
        self._banner_kind = kind
        self.banner_text.setText(text)
        self.banner_btn.setText(action)
        self.banner_btn.setVisible(bool(action))
        self.banner.show()

    def _hide_banner(self):
        self._banner_kind = ""
        self.banner_text.setText("")             # nothing stale left behind for screen readers (or tests)
        self.banner.hide()

    def _banner_action(self):
        if self._banner_kind == "untimed" and self.media:
            self.requeue.emit(self.media)
        elif self._banner_kind == "missing":
            start = str(self.media.parent) if self.media and self.media.parent.exists() else ""
            path, _ = QFileDialog.getOpenFileName(self, tr("Where is “{name}”?").format(name=self.media.name), start)
            if path:
                self.playing_from = Path(path)
                self._hide_banner()
                self.player.load(self.playing_from)

    # -- listening ------------------------------------------------------------- #
    def _word_clicked(self, row: int, char: int):
        if self.model is None or not self.player.loaded:
            return
        at = self.model.time_at(row, char)
        if at < 0:
            return
        self._loop_row = row
        self.follow = True
        self.player.play(at)

    def toggle_play(self):
        if not self.player.loaded:
            return
        if self.player.is_playing:
            self.player.pause()
            return
        row = self.table.currentIndex().row()
        if row >= 0 and row != self.model.current:       # another line was chosen: play from it
            self._loop_row = row
            self.player.play(self.model.rows[row]["start"])
        else:                                            # resume, a little before where it paused
            self.player.toggle(rewind=RESUME_REWIND)
        self.follow_playhead()

    def play_from(self, seconds: float):
        """Play from *seconds*, showing that line (waits for the recording if it is still loading)."""
        if self.model is None:
            return
        if not self.player.loaded:
            self._pending_play = seconds
            return
        row = self.model.locate(seconds)[0]
        if row >= 0:
            self.table.setCurrentIndex(self.model.index(row, 1))
            self._loop_row = row
        self.player.play(seconds)
        self.follow_playhead(seconds)

    def _skip(self, delta: float):
        if self.player.loaded:
            self.player.skip(delta)
            self.follow_playhead(self.player.current())

    def _seek(self, seconds: float):
        self.player.seek(seconds)
        self.follow_playhead(seconds)

    def follow_playhead(self, seconds: float | None = None):
        """Follow the recording again and bring the line being played into view."""
        self.follow = True
        if self.model is None:
            return
        if seconds is not None:
            self.model.set_playhead(seconds)
        if self.model.current >= 0 and not self.table.editing:
            self.table.scrollTo(self.model.index(self.model.current, 1), QAbstractItemView.PositionAtCenter)
        self._refresh_back_button()

    def _refresh_back_button(self):
        """Offer the way back to the playing line while the user looks elsewhere."""
        b = self.back_to_line
        show = False
        if (self.model is not None and not self.follow and self.player.loaded and self.model.current >= 0
                and self.pages.currentWidget() is self.transcript_page):
            rect = self.table.visualRect(self.model.index(self.model.current, 1))
            show = not self.table.viewport().rect().intersects(rect)
            if show:
                below = rect.top() >= self.table.viewport().height()
                b.set_icon_name("arrow-down" if below else "arrow-up", "on_accent")
        if show:
            b.adjustSize()
            vp = self.table.viewport().geometry()
            b.move(vp.x() + (vp.width() - b.width()) // 2, vp.bottom() - b.height() - 14)
            b.raise_()
        b.setVisible(show)

    def _on_position(self, seconds: float):
        if self.model is None:
            return
        if (self.repeat_btn.isChecked() and self.player.is_playing and 0 <= self._loop_row < len(self.model.rows)):
            r = self.model.rows[self._loop_row]
            if seconds >= r["end"] - 0.03 or seconds < r["start"] - 0.5:
                self.player.seek(r["start"])
                return
        moved = self.model.set_playhead(seconds)
        self.translation.set_playhead(seconds)
        if moved and self.follow and not self.table.editing and self.model.current >= 0:
            self.table.scrollTo(self.model.index(self.model.current, 1), QAbstractItemView.EnsureVisible)
        if moved and not self.follow:
            self._refresh_back_button()
        if not self.slider.isSliderDown():
            self.slider.blockSignals(True)
            self.slider.setValue(int(seconds * 1000))
            self.slider.blockSignals(False)
            self.clock.setText(self._clock_text(seconds))

    def _on_output(self, name: str):
        if self._banner_kind == "speakers" and not self.player.no_speakers:
            self._hide_banner()
        if name:
            self.toast.emit(tr("Playing through {name}").format(name=name))

    def _on_playing(self, playing: bool):
        self.play_btn.set_icon_name("pause" if playing else "play")

    def _on_repeat(self, on: bool):
        if on and self.model is not None and self._loop_row < 0:
            self._loop_row = max(self.model.current, self.table.currentIndex().row(), 0)
        self.repeat_btn.setToolTip(tr("Stop repeating this line") if on else tr("Repeat the line being played"))

    def _on_speed(self):
        rate = self.speed.currentData()
        self.player.set_rate(rate)
        self.rate_changed.emit(rate)

    def set_rate(self, rate: float):
        i = self.speed.findData(rate)
        self.speed.setCurrentIndex(i if i >= 0 else self.speed.findData(1.0))

    def _user_scrolled(self):
        self.follow = False                              # until the next click, seek or Play
        QTimer.singleShot(0, self, self._refresh_back_button)

    def _clock_text(self, seconds: float) -> str:
        return f"{core.format_clock(seconds)} / {core.format_clock(self.player.duration)}"

    # -- view ------------------------------------------------------------------ #
    def _on_theme(self):
        """A new style sheet resets the table's font: put the chosen text size back."""
        if self.model is not None:
            self.slider.colors = [self.model.mark_color(m) for m in self.model.moments]
        if self._view:
            self._new_theme.start()

    def set_view(self, font_px: int, show_times: bool):
        self._view = (font_px, show_times)
        f = QFont(self.font())
        f.setPixelSize(font_px)
        self.table.setFont(f)
        if self.model is not None:
            self.table.setColumnHidden(0, not (show_times and self.model.timed))
            self.table.resizeRowsToContents()

    def plain_text(self) -> str:
        if self.model is None:
            return ""
        if self.tab == "summary":
            from .assistant_view import plain
            return plain(self.summary.text())
        if self.tab == "translation" and self.translation.lines:
            return core.paragraphs(self.translation.translated_segments())
        if self.model.timed:
            return core.paragraphs(self.model.segments(), speakers=self.model.speakers())
        return "\n\n".join(r["text"] for r in self.model.rows)

    def find(self, query: str, backwards: bool = False, again: bool = False) -> tuple[int, int]:
        """Highlight *query* and go to the next line that has it: (this one, how many)."""
        if self.model is None:
            return 0, 0
        if self.tab != "transcript":
            self.show_tab("transcript")
        self.model.query = query
        if not again:
            self._matches, self._match = self.model.matches(query), -1
        if self._matches:
            step = -1 if backwards else 1
            self._match = (self._match + step) % len(self._matches) if self._match >= 0 else (
                len(self._matches) - 1 if backwards else 0)
            row = self._matches[self._match]
            self.table.setCurrentIndex(self.model.index(row, 1))
            self.table.scrollTo(self.model.index(row, 1), QAbstractItemView.PositionAtCenter)
            self.follow = False
        self.table.viewport().update()
        return (self._match + 1 if self._matches else 0), len(self._matches)

    def clear_find(self):
        if self.model is not None:
            self.model.query = ""
            self.table.viewport().update()

    def export_source(self):
        """The transcript as it is shown, with its recording, for Export."""
        from .export_dialog import Source
        m = self.model
        meta = dict(m.meta or {})
        meta.setdefault("file", self.media.name)
        if self.language:
            meta.setdefault("language", self.language)
        if self.tab == "translation" and self.translation.lines:
            segs = self.translation.translated_segments()
            meta["language"] = self.translation.code
            return Source(segs, None, m.speakers(), meta, self.playing_from or self.media,
                          f"{self.media.stem} ({core.LANGUAGE_NAMES.get(self.translation.code, '')})")
        media = self.playing_from or self.media
        return Source(m.segments(), m.words(), m.speakers(), meta, media if media and media.exists() else None,
                      self.media.stem)

    # -- correcting tools ---------------------------------------------------------- #
    def _changed(self):
        """After any edit: the save bar, undo buttons and the other tabs follow."""
        moments = self.model.moments if self.model else []
        self.slider.marks = [int(m["at"] * 1000) for m in moments]
        self.slider.colors = [self.model.mark_color(m) for m in moments]
        self.slider.update()
        self._refresh_save()
        self._refresh_undo()
        if self.model is None:
            return
        self._fit_names()
        self.voice_bar.refresh()
        touched, self.model.touched = self.model.touched, set()
        if touched is None or len(touched) > 200:
            self.table.resizeRowsToContents()
        else:
            for row in touched:
                self.table.resizeRowToContents(row)
        self._draft_timer.start(2000 if len(self.model.rows) < 3000 else 8000)

    def _fit_names(self):
        """The time column is wide enough for the speakers' names, within reason."""
        ids = self.model.speaker_ids()
        f = QFont(self.table.font())
        f.setPixelSize(max(11, int(f.pixelSize() * 0.82)) if f.pixelSize() > 0 else 12)
        f.setWeight(QFont.DemiBold)
        fm = QFontMetricsF(f)
        need = max((fm.horizontalAdvance(self.model.names.get(str(w)) or tr("Speaker {who}").format(who=w))
                    for w in ids), default=0) + 22
        width = int(min(max(need, 92), 190)) if ids else 70
        if width != self.table.columnWidth(0):
            self.table.setColumnWidth(0, width)

    def _keep_draft(self):
        """Corrections not saved yet are kept aside, so a crash or a power cut doesn't lose them."""
        self._draft_timer.stop()
        if self.model is None or self.media is None:
            return
        if self.model.dirty:
            core.write_review(self.media, self.model.segments(), self.model.words(), self.model.speakers(),
                              self.model.meta, self.outputs, core.draft_path(self.media))
        else:
            self._drop_draft()

    def _drop_draft(self):
        self._draft_timer.stop()
        if self.media is not None:
            with contextlib.suppress(OSError):
                core.draft_path(self.media).unlink(missing_ok=True)

    def _delete(self, row):
        self.commit_typing()
        if self.model is not None and row < len(self.model.rows) and self.model.delete(row):
            self.table.setCurrentIndex(self.model.index(min(row, len(self.model.rows) - 1), 1))
            self.toast.emit(tr("Line deleted. Ctrl+Z brings it back."))

    def _refresh_undo(self):
        has = self.model is not None
        self.undo_btn.setEnabled(has and self.model.can_undo)
        self.redo_btn.setEnabled(has and self.model.can_redo)

    def undo(self):
        if self.model is not None and not self.table.editing and self.model.undo():
            self._changed()

    def redo(self):
        if self.model is not None and not self.table.editing and self.model.redo():
            self._changed()

    @property
    def playhead(self) -> float:
        return self.player.current() if self.player.loaded else 0.0

    def _show_tools(self):
        if self.model is None:
            return
        m = Menu(self)
        m.add(tr("Undo"), self.undo, "undo", tr("Ctrl+Z"), enabled=self.model.can_undo)
        m.add(tr("Redo"), self.redo, "redo", keys_label("Ctrl+Y"), enabled=self.model.can_redo)
        m.addSeparator()
        m.add(tr("Find and replace…"), self.replace_requested.emit, "search", tr("Ctrl+R"))
        m.add(tr("Remove filler words…"), self.remove_fillers, "wand")
        m.add(tr("Name the speakers…"), self.name_speakers, "edit", enabled=bool(self.model.speaker_ids()))
        m.add(tr("Hide names…"), self.hide_names, "eye-off", enabled=bool(self.model.rows))
        m.add(tr("Next word to check"), self.next_unsure, "arrow-down", tr("F8"), enabled=self.model.next_unsure(-1, -1) is not None)
        act = m.add(tr("Underline words that may be wrong"), self._toggle_unsure, "info")
        act.setCheckable(True)
        act.setChecked(self.model.show_unsure)
        m.addSeparator()
        m.add(tr("Highlights and quotes…"), self.show_highlights, "flag", enabled=bool(self.model.moments))
        m.add(tr("Check the subtitles…"), self.check_subtitles, "check", enabled=self.model.timed)
        rows = self.table.selected_rows()
        m.add(tr("Save the selected lines as audio…") if len(rows) > 1 else tr("Save this line as audio…"),
              self.save_clip, "scissors", enabled=bool(rows) and self.player.loaded)
        m.exec(self.tools_btn.mapToGlobal(self.tools_btn.rect().bottomLeft()))

    def _toggle_unsure(self):
        if self.model is not None:
            self.model.show_unsure = not self.model.show_unsure
            self.unsure_changed.emit(self.model.show_unsure)
            self.table.viewport().update()

    def set_show_unsure(self, on: bool):
        self._show_unsure = on
        if self.model is not None:
            self.model.show_unsure = on
            self.table.viewport().update()

    def _line_menu(self, row: int, char: int, where):
        if self.model is None:
            return
        r, timed = self.model.rows[row], self.model.timed
        m = Menu(self)
        if char >= 0 and (found := editing.second_hearing(r["text"], r["words"], char)):
            a, b, other = found
            m.add(tr("The other model heard “{other}”").format(other=other), lambda: self._use_second(row, char), "wand",
                  tr("Use it"))
            m.add(tr("Listen to it"), lambda: self._play_at(max(self.model.time_at(row, a) - 0.3, 0)), "play",
                  enabled=timed and self.player.loaded)
            m.addSeparator()
        m.add(tr("Play from here"), lambda: self._play_at(r["start"]), "play", enabled=timed and self.player.loaded)
        m.add(tr("Correct this line"), lambda: self._edit_row(row, char), "edit", tr("Enter"))
        m.addSeparator()
        m.add(tr("Split the line here"), lambda: self._split(row, char), "scissors",
              enabled=0 < char < len(r["text"]))
        m.add(tr("Join with the next line"), lambda: self._merge(row), "arrow-down",
              enabled=row + 1 < len(self.model.rows))
        m.add(tr("Delete this line"), lambda: self._delete(row), "trash", enabled=len(self.model.rows) > 1)
        if timed:
            here = self.playhead
            m.add(tr("Start it at {clock}").format(clock=clock(here)), lambda: self._times(row, start=here), "clock",
                  enabled=self.player.loaded)
            m.add(tr("End it at {clock}").format(clock=clock(here)), lambda: self._times(row, end=here), "clock",
                  enabled=self.player.loaded)
            m.add(tr("Adjust the times…"), lambda: self._times_dialog(row), "sliders")
        ids = self.model.speaker_ids()
        if ids:
            m.addSeparator()
            sub = m.addMenu(tr("Speaker"))
            for who in ids + [max(ids) + 1]:
                name = (self.model.names.get(str(who)) or tr("Speaker {who}").format(who=who)) + \
                    (tr("  (new)") if who not in ids else "")
                act = sub.addAction(name, lambda w=who: self._set_speaker(row, w))
                act.setCheckable(True)
                act.setChecked(r["who"] == who)
            sub.addSeparator()
            sub.addAction(tr("Name the speakers…"), self.name_speakers)
        m.addSeparator()
        m.add(tr("Mark this moment…"), lambda: self.mark_moment(r["start"] if not self.player.loaded or
                                                            not r["start"] <= self.playhead < r["end"]
                                                            else self.playhead), "flag", "M")
        rows = self.table.selected_rows() or [row]
        if timed:
            sub = m.addMenu(icons.icon("wand", theme.t.text2, 16), tr("Highlight as"))
            has = {x.get("label") for x in self.model.moments_in(row)}
            for name, color in self._known_labels().items():
                sub.addAction(dot(color), f"{name}\t✓" if name in has else name,
                              lambda n=name, c=color: self.highlight(rows, n, c))
            sub.addSeparator()
            sub.addAction(tr("New label…") + "\tH", lambda: self.highlight(rows))
        for mark in self.model.moments_in(row):
            text = mark_text(mark)
            what = f"{core.format_clock(mark['at'])} ({text[:30] + '…' if len(text) > 30 else text})"
            m.add(tr("Change the mark at {what}…").format(what=what), lambda x=mark: self.change_mark(x), "edit")
            m.add(tr("Remove the mark at {what}").format(what=what), lambda x=mark: self._remove_moment(x), "close")
        m.add(tr("Save the selected lines as audio…") if len(rows) > 1 else tr("Save this line as audio…"),
              self.save_clip, "scissors", enabled=timed and self.player.loaded)
        m.exec(where)

    def _use_second(self, row, char):
        self.commit_typing()
        if self.model.use_second(row, char):
            self._changed()

    def next_unsure(self):
        """To the next word worth checking, and play it."""
        if self.model is None or self.table.editing:
            return
        at = self._checked if self._checked and self._checked[0] == self.table.currentIndex().row() else \
            (self.table.currentIndex().row(), -1)
        found = self.model.next_unsure(*at)
        if found is None:
            self.toast.emit(tr("No more words to check after this line"))
            self._checked = None
            return
        row, char = self._checked = found
        self.table.setCurrentIndex(self.model.index(row, 1))
        if self.model.timed and self.player.loaded:
            self._play_at(max(self.model.time_at(row, char) - 0.5, 0))

    def _edit_row(self, row, char):
        index = self.model.index(row, 1)
        self.text_delegate.last_char = char if char >= 0 else None
        self.table.setCurrentIndex(index)
        self.table.edit(index)

    def _split(self, row, char):
        self.commit_typing()
        if self.model.split(row, char):
            self._changed()
            self.table.setCurrentIndex(self.model.index(row + 1, 1))

    def _merge(self, row):
        self.commit_typing()
        if self.model.merge(row):
            self._changed()
            self.table.setCurrentIndex(self.model.index(row, 1))

    def _times(self, row, start=None, end=None):
        if not self.model.set_times(row, start, end):
            self.toast.emit(tr("That would put the line out of order, or make it end before it starts"))
            return
        self._changed()

    def _times_dialog(self, row):
        r = self.model.rows[row]
        d = TimesDialog(r["start"], r["end"], self.playhead, self)
        if d.exec():
            start, end = d.values()
            self._times(row, start, end)

    def _set_speaker(self, row, who):
        self.model.set_speaker(row, who)
        self._changed()

    def name_speakers(self):
        if self.model is None or not self.model.speaker_ids():
            return
        first = {}
        for r in self.model.rows:
            if r["who"] and r["who"] not in first:
                first[r["who"]] = (r["start"], r["text"])
        before, guesses = core.speaker_names(self.model.meta, marked=False), core.speaker_guesses(self.model.meta)
        d = SpeakersDialog(self.model.speaker_ids(), before, first, self, guesses)
        d.play.connect(self._play_at)
        if d.exec():
            for who, name in d.names().items():
                self.model.rename_speaker(who, name)
            self._changed()
            self.voice_bar.named(before, guesses)
        self.player.pause()

    def remove_fillers(self):
        if self.model is None:
            return
        found = self.model.fillers(self.language)
        if not found:
            QMessageBox.information(self, tr("Remove filler words"), tr("No filler words such as “um” or “uh” were found."))
            return
        count, lines = sum(n for *_x, n in found), len(found)
        ok = QMessageBox.question(
            self, tr("Remove filler words"),
            tr("Remove {count} filler word{s} such as “um” and “uh” from {lines} line{s2}?\n\nYou can undo it with Ctrl+Z, and nothing is saved until you press Save.").format(
                count=count, s='s' if count != 1 else '', lines=lines, s2='s' if lines != 1 else ''))
        if ok == QMessageBox.Yes:
            self.model.remove_fillers(self.language)
            self._changed()

    def replace_one(self, query: str, new: str) -> int:
        """Replace *query* in the line Find is on, then go on to the next match."""
        if self.model is None or not query:
            return 0
        row = self.table.currentIndex().row()
        if row < 0 or matching.fold(query) not in matching.fold(self.model.rows[row]["text"]):
            self.find(query, again=True)
            row = self.table.currentIndex().row()
        n = self.model.replace_in(row, query, new) if row >= 0 else 0
        if n:
            self._changed()
            self.find(query)
        return n

    def replace_all(self, query: str, new: str) -> int:
        if self.model is None or not query:
            return 0
        n = self.model.replace_all(query, new)
        if n:
            self._changed()
            self.find(query)
        return n

    def _known_labels(self) -> dict:
        """The labels of this transcript, then those used in others lately."""
        return dict(list({**self.model.labels, **{k: v for k, v in (self.cfg.labels if self.cfg else {}).items()
                                                  if k not in self.model.labels}}.items())[:20])

    def _ask_mark(self, title: str, at: float, end=None, mark=None, parent=None, on_label=False) -> MarkDialog | None:
        """The window for a mark's note and label; the recording waits meanwhile."""
        rows = editing.marked_lines(mark or {"at": at, **({"end": end} if end else {})}, self.model.starts)
        quote = " ".join(self.model.rows[i]["text"] for i in rows)
        playing = self.player.is_playing
        self.player.pause()
        d = MarkDialog(title, quote, self._known_labels(), mark, parent or self, on_label)
        ok = d.exec()
        if playing:
            self.player.play(self.player.current())
        if ok and d.values()["label"]:
            self._remember_label(d.values()["label"], d.color)
        return d if ok else None

    def _remember_label(self, name: str, color: str):
        if self.cfg is not None and next(iter(self.cfg.labels.items()), None) != (name, color):
            self.cfg.labels = dict([(name, color), *((k, v) for k, v in self.cfg.labels.items() if k != name)][:20])
            self.cfg.save()

    def mark_moment(self, at: float | None = None):
        if self.model is None or not self.model.timed:
            return
        if at is None or isinstance(at, bool):
            row = max(self.table.currentIndex().row(), 0)      # without its recording there is no playhead
            at = self.playhead if self.player.loaded else self.model.rows[row]["start"]
        if d := self._ask_mark(tr("Mark {clock}").format(clock=clock(at)), at):
            self.model.add_moment(at, d.values()["note"], d.values()["label"], d.color)
            self._changed()

    def highlight(self, rows: list, name: str = "", color: str = ""):
        """Give lines a label; the same label a second time takes it off again."""
        if self.model is None or not self.model.timed or not rows:
            return
        start, end = self.model.rows[rows[0]]["start"], self.model.rows[rows[-1]]["end"]
        note = ""
        if not name:
            d = self._ask_mark(tr("Highlight"), start, end, on_label=True)
            if d is None:
                return
            note, name, color = d.values()["note"], d.values()["label"], d.color
        else:
            lines = range(rows[0], rows[-1] + 1)
            same = next((m for m in self.model.moments_in(rows[0]) if m.get("label") == name
                         and editing.marked_lines(m, self.model.starts) == lines), None)
            if same:
                self._remove_moment(same)
                return
            self._remember_label(name, color)
        self.model.add_moment(start, note, name, color, end)
        self._changed()

    def change_mark(self, mark: dict, parent=None) -> bool:
        d = self._ask_mark(tr("Change the mark at {clock}").format(clock=clock(mark["at"])), mark["at"], mark=mark,
                           parent=parent)
        if d is None:
            return False
        self.model.change_moment(mark, d.values()["note"], d.values()["label"], d.color)
        self._changed()
        return True

    def _remove_moment(self, mark: dict):
        self.model.remove_moment(mark)
        self._changed()

    def _show_moments(self):
        if self.model is None:
            return
        m = Menu(self)
        m.add(tr("Mark this moment…"), lambda: self.mark_moment(), "flag", "M", enabled=self.model.timed)
        moments = self.model.moments
        if moments:
            m.add(tr("Highlights and quotes…"), self.show_highlights, "download")
            m.addSeparator()
            near = max(bisect.bisect_right([x["at"] for x in moments], self.playhead) - 6, 0)     # a menu has room for a few
            near = min(near, max(len(moments) - 12, 0))
            for x in moments[near:near + 12]:
                act = m.add(f"{core.format_clock(x['at'])}   {mark_text(x)[:48]}", lambda a=x["at"]: self._play_at(a))
                act.setIcon(icons.icon("flag", self.model.mark_color(x), 16))
        m.exec(self.mark_btn.mapToGlobal(self.mark_btn.rect().topLeft()) - QPoint(0, m.sizeHint().height()))

    def show_highlights(self):
        if self.model is None or not self.model.moments:
            return
        self.commit_typing()
        d = HighlightsDialog(self)
        d.play.connect(self._play_at)
        d.exec()

    def hide_names(self):
        """Save a copy of the transcript with names and places replaced."""
        if self.model is None:
            return
        self.commit_typing()
        d = NamesDialog(self.export_source(), self.outputs, self.cfg, self)
        d.problem.connect(self.problem.emit)
        d.exec()

    def check_subtitles(self):
        if self.model is None or not self.model.timed:
            return
        segs, words = self.model.segments(), self.model.words()
        issues = editing.check_subtitles(segs, words)
        d = SubtitleCheckDialog(issues, len(core.subtitle_cues(segs, words)), self)
        d.play.connect(self._play_at)
        d.exec()

    def save_clip(self):
        if self.model is None or not self.player.loaded:
            return
        rows = self.table.selected_rows() or ([self.model.current] if self.model.current >= 0 else [])
        if not rows:
            return
        start, end = self.model.rows[rows[0]]["start"], self.model.rows[rows[-1]]["end"]
        stem = f"{self.media.stem} {core.format_clock(start).replace(':', '.')}"
        path, chosen = QFileDialog.getSaveFileName(
            self, tr("Save as audio"), str(self.media.with_name(stem + ".m4a")),
            tr("M4A audio (*.m4a);;MP3 audio (*.mp3);;WAV audio (*.wav)"))
        if not path:
            return
        out = Path(path)
        if out.suffix.lower() not in editing.CLIP_FORMATS:
            out = out.with_suffix(".mp3" if "MP3" in chosen else ".wav" if "WAV" in chosen else ".m4a")
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            editing.export_clip(self.playing_from or self.media, start - 0.1, end + 0.15, out)
        except Exception as exc:
            QGuiApplication.restoreOverrideCursor()
            self.problem.emit(tr("Couldn't save the audio: {exc}").format(exc=exc), traceback.format_exc())
            return
        QGuiApplication.restoreOverrideCursor()
        self.toast.emit(tr("Saved {name}").format(name=out.name))

    # -- saving ---------------------------------------------------------------- #
    def _refresh_save(self):
        n = sum(map(self.model.corrected, range(len(self.model.rows)))) if self.model else 0
        dirty = bool(self.model and self.model.dirty)
        self.save_note.setText(tr("{n} line{value} changed, not saved yet").format(n=n, value='s' if n != 1 else '') if n
                               else tr("Changes not saved yet"))
        self.save_bar.setVisible(dirty)
        self.table.viewport().update()

    def save(self) -> bool:
        """Write the corrections into every file the transcript was saved as."""
        self.commit_typing()
        if self.model is None or not self.model.dirty:
            return True
        segments, words, speakers = self.model.segments(), self.model.words(), self.model.speakers()
        meta = self.model.meta or {"file": self.media.name}
        outputs = [p for p in self.outputs if p.exists()]       # never re-create a renamed or deleted file
        if not outputs:
            self.problem.emit(tr("Couldn't save: the transcript files were moved, renamed or deleted, so the corrections have nowhere to go. Open the transcript again from the Library."), "")
            return False
        kept = [copy for p in outputs if (copy := self._keep_other_version(p))]
        try:
            written = core.save_transcript(outputs, segments, words, meta, speakers)
        except core.SaveError as exc:
            for p in exc.written:
                self._prints[p] = core._fingerprint(p)
            core.write_review(self.media, segments, words, speakers, meta, outputs)
            self._keep_draft()
            names = ", ".join(p.name for p in exc.failed)
            if exc.locked:
                self.problem.emit(tr("“{names}” is open in another program, so it couldn't be updated. Close it there, "
                                     "then press Save again. Your corrections are kept.").format(names=names), str(exc))
            else:
                self.problem.emit(tr("“{names}” couldn't be saved: {exc}").format(names=names, exc=exc), str(exc))
            return False
        core.write_review(self.media, segments, words, speakers, meta, written)
        for p in written:
            self._prints[p] = core._fingerprint(p)
        self.model.mark_saved()
        self._drop_draft()
        self._refresh_save()
        self._feed_pages()
        now = [t for _, _, t in segments]
        self.taught = terms.learned(self._as_saved, now, self.language)
        self._as_saved = now
        self.saved.emit(written)
        if kept:
            self.toast.emit(tr("The file had been changed in another program. That version is kept as “{name}”").format(
                name=kept[0].name))
        return True

    def _keep_other_version(self, path: Path) -> Path | None:
        """A transcript changed in another program since it was opened here is copied before the
        corrections replace it."""
        try:
            if path not in self._prints or core._fingerprint(path) == self._prints[path]:
                return None
            suffix = core.format_suffix(path) or path.suffix
            stem, n = path.name.removesuffix(suffix), 1
            while (copy := path.with_name(f"{stem} (other version{f' {n}' if n > 1 else ''}){suffix}")).exists():
                n += 1
            shutil.copy2(path, copy)
            return copy
        except OSError:
            return None

    def commit_typing(self):
        """Keep the line being typed, if one is open in the editor."""
        if self.table.editing:
            editor = self.table.indexWidget(self.table.currentIndex())
            if editor is not None:
                self.text_delegate.commitData.emit(editor)
                self.text_delegate.closeEditor.emit(editor, QAbstractItemDelegate.NoHint)

    def discard(self):
        if self.model is not None and self.model.dirty:
            if self.table.editing:
                self.text_delegate.closeEditor.emit(self.table.indexWidget(self.table.currentIndex()),
                                                    QAbstractItemDelegate.RevertModelCache)
            self.model.discard()
            self._drop_draft()
            self.toast.emit(tr("Corrections thrown away. Ctrl+Z brings them back."))

    def confirm_leave(self) -> bool:
        """Before showing something else: save or drop unsaved corrections. False = stay."""
        self.commit_typing()
        if not self.dirty:
            return True
        box = QMessageBox(QMessageBox.Question, tr("Unsaved corrections"),
                          tr("Save your corrections to “{name}”?").format(name=self.media.name),
                          QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, self)
        box.setDefaultButton(QMessageBox.Save)
        answer = box.exec()
        if answer == QMessageBox.Save:
            return self.save()
        if answer == QMessageBox.Discard:
            self._drop_draft()
        return answer == QMessageBox.Discard
