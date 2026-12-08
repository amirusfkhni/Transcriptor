"""Review a finished transcript against its recording.

Click any word to hear the recording from that moment; the word being spoken is highlighted and
the view follows along. Double-click a line (or press Enter) to correct it while it plays, and
Save writes the corrections into every file the transcript was saved as.
"""

import bisect
import re
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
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
    QKeySequence,
    QPainter,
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

from .. import core
from .assistant_view import SummaryPage, TranslationPage
from .player import RATES, AudioPlayer
from .theme import theme
from .widgets import ComboBox, IconButton, Segmented, label

PAD_X, PAD_Y = 10, 7                 # room around each line's text
RESUME_REWIND = 1.0                  # Play after a pause goes back this far, to catch the last words


def _x(result) -> float:
    """QTextLine.cursorToX returns (x, position) in PySide6, a plain number elsewhere."""
    return float(result[0] if isinstance(result, tuple) else result)


def word_spans(text: str, words, start: float, end: float) -> list:
    """Where each word is in *text* and when it is said: (first char, end char, start, end).
    Uses the word timings while the text still matches them; otherwise (a corrected line, or
    a transcript without word timings) the line's time is shared out by word length."""
    if words:
        spans, pos = [], 0
        for w_start, w_end, word in words:
            word = word.strip()
            if not word:
                continue
            i = text.find(word, pos)
            if i < 0:
                break
            spans.append((i, i + len(word), w_start, w_end))
            pos = i + len(word)
        else:
            if spans:
                return spans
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


class ReviewModel(QAbstractTableModel):
    """One row per transcript line: its time (column 0) and its text (column 1, editable)."""

    edited = Signal()

    def __init__(self, found: core.Transcript, parent=None):
        super().__init__(parent)
        self.rows = []
        for i, (start, end, text) in enumerate(found.segments):
            self.rows.append({
                "start": start, "end": end, "text": text, "edited": False,
                "words": found.words[i] if found.words and i < len(found.words) else None,
                "who": found.speakers[i] if found.speakers and i < len(found.speakers) else 0,
            })
        self.timed = found.timed
        self.meta = dict(found.meta)
        self.starts = [r["start"] for r in self.rows]
        self.current, self.word = -1, -1          # the line and word being played
        self.query = ""                           # text being searched for, highlighted
        self._spans = {}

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
            return "Play from here" + ("  ·  corrected" if row["edited"] else "")
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or index.column() != 1:
            return False
        text = " ".join(str(value).split())
        row = self.rows[index.row()]
        if not text or text == row["text"]:
            return False
        row["text"], row["edited"] = text, True
        self._spans.pop(index.row(), None)
        self.dataChanged.emit(self.index(index.row(), 0), index)
        self.edited.emit()
        return True

    def flags(self, index):
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return base | Qt.ItemIsEditable if index.column() == 1 else base

    # -- timing ---------------------------------------------------------------- #
    def spans(self, row: int) -> list:
        if row not in self._spans:
            r = self.rows[row]
            self._spans[row] = word_spans(r["text"], None if r["edited"] else r["words"], r["start"], r["end"])
        return self._spans[row]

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
        return core.speaker_label(who)

    # -- results --------------------------------------------------------------- #
    @property
    def dirty(self) -> bool:
        return any(r["edited"] for r in self.rows)

    def segments(self):
        return [(r["start"], r["end"], r["text"]) for r in self.rows]

    def words(self):
        if not any(r["words"] for r in self.rows):
            return None
        return [None if r["edited"] else r["words"] for r in self.rows]

    def speakers(self):
        who = [r["who"] for r in self.rows]
        return who if any(who) else None

    def matches(self, query: str) -> list:
        q = query.casefold()
        return [i for i, r in enumerate(self.rows) if q and q in r["text"].casefold()] if q else []


class _Layouts:
    """Lays out a line's text exactly as it is painted, so clicks and highlights find the right word."""

    def __init__(self, view: "ReviewTable"):
        self.view = view

    def make(self, text: str, width: float) -> tuple[QTextLayout, float]:
        layout = QTextLayout(text, self.view.font())
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        opt.setTextDirection(Qt.RightToLeft if _rtl(text) else Qt.LeftToRight)
        layout.setTextOption(opt)
        layout.beginLayout()
        height, leading = 0.0, QFontMetricsF(self.view.font()).leading() + 3
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max(width, 20))
            line.setPosition(QPointF(0, height))
            height += line.height() + leading
        layout.endLayout()
        return layout, max(height - leading, QFontMetricsF(self.view.font()).height())


def _rtl(text: str) -> bool:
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

    def _width(self) -> float:
        return self.view.columnWidth(1) - 2 * PAD_X

    def sizeHint(self, option, index):
        _layout, height = self.layouts.make(index.data(), self._width())
        return QSize(int(self._width()), int(height + 2 * PAD_Y + 1))

    def paint(self, painter: QPainter, option, index):
        model: ReviewModel = index.model()
        row = index.row()
        t = theme.t
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        _paint_background(painter, option, model, row)
        text = index.data()
        layout, _h = self.layouts.make(text, option.rect.width() - 2 * PAD_X)
        origin = QPointF(option.rect.x() + PAD_X, option.rect.y() + PAD_Y)
        if model.query:                                    # what Find is looking for
            q, low = model.query.casefold(), text.casefold()
            start = low.find(q)
            while start >= 0:
                self._mark(painter, layout, origin, start, start + len(q), QColor(255, 196, 0, 110))
                start = low.find(q, start + len(q))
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

    def char_at(self, rect, text, pos) -> int:
        layout, _h = self.layouts.make(text, rect.width() - 2 * PAD_X)
        local = QPointF(pos) - QPointF(rect.x() + PAD_X, rect.y() + PAD_Y)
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
        editor.setFont(self.view.font())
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
            QTimer.singleShot(0, lambda: self.view.edit(index))

    def setEditorData(self, editor, index):
        editor.setPlainText(index.data(Qt.EditRole))
        cursor = editor.textCursor()
        cursor.setPosition(min(self.last_char if self.last_char is not None else len(editor.toPlainText()),
                               len(editor.toPlainText())))
        editor.setTextCursor(cursor)

    def setModelData(self, editor, model, index):
        model.setData(index, editor.toPlainText())

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect.adjusted(PAD_X - 6, 2, -(PAD_X - 6), -2))


class TimeDelegate(QStyledItemDelegate):
    """The line's time (click it to play from there) and, where a new speaker starts, their name."""

    clicked = Signal(int)

    def sizeHint(self, option, index):
        fm = QFontMetricsF(self._font(option))
        model: ReviewModel = index.model()
        lines = 2 if model.turn(index.row()) else 1
        return QSize(70, int(lines * fm.height() + 2 * PAD_Y + 2))

    def _font(self, option):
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
        if model.rows[row]["edited"]:                      # a small dot: corrected, not saved yet
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(t.accent))
            painter.drawEllipse(QPointF(option.rect.x() + 7, text_top + fm.height() / 2), 2.5, 2.5)
        name = model.turn(row)
        if name:
            f.setWeight(QFont.DemiBold)
            painter.setFont(f)
            painter.setPen(QColor(t.text2))
            painter.drawText(r.translated(0, fm.height()), Qt.AlignRight | Qt.AlignTop, name)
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
    """A time bar that jumps to where it is clicked (and can still be dragged from there)."""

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

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ReviewTable")
        self.horizontalHeader().hide()
        self.verticalHeader().hide()
        self.setShowGrid(False)
        self.setWordWrap(True)
        self.setMouseTracking(True)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.viewport().setCursor(Qt.PointingHandCursor)
        self._relayout = QTimer(self, singleShot=True, interval=60)
        self._relayout.timeout.connect(self.resizeRowsToContents)

    def keyPressEvent(self, e):
        index = self.currentIndex()
        if e.key() == Qt.Key_Space and not e.modifiers() and self.state() != QAbstractItemView.EditingState:
            self.space_pressed.emit()
            return
        if (e.key() in (Qt.Key_Return, Qt.Key_Enter) and index.isValid()
                and self.state() != QAbstractItemView.EditingState):
            self.itemDelegateForColumn(1).last_char = None       # the cursor goes to the end
            self.edit(self.model().index(index.row(), 1))
            return
        super().keyPressEvent(e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.zoom.emit(1 if e.angleDelta().y() > 0 else -1)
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
    report = Signal(str, str)         # a problem to report: message, details
    open_settings = Signal()
    tab_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.model: ReviewModel | None = None
        self.media: Path | None = None            # the recording, as the history knows it
        self.playing_from: Path | None = None     # where it was found, if it moved
        self.outputs: list[Path] = []
        self.follow = True
        self._loop_row = -1
        self._matches, self._match = [], -1
        self.player = AudioPlayer(self)
        self.player.ready.connect(self._on_ready)
        self.player.position.connect(self._on_position)
        self.player.playing_changed.connect(self._on_playing)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        tabs = QHBoxLayout()
        tabs.setContentsMargins(12, 0, 12, 4)
        self.tabs = Segmented([("transcript", "Transcript", "text-size"), ("summary", "Summary", "sparkle"),
                               ("translation", "Translation", "globe")])
        self.tabs.setFixedWidth(400)
        self.tabs.set_value("transcript")
        self.tabs.changed.connect(self.show_tab)
        tabs.addWidget(self.tabs)
        tabs.addStretch()
        outer.addLayout(tabs)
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
        discard = IconButton("Discard", variant="link", tooltip="Throw away the corrections")
        discard.clicked.connect(self.discard)
        bar.addWidget(discard)
        self.save_btn = IconButton("Save", "check", variant="primary", color="on_accent", size=15,
                                   tooltip="Save the corrections into every file  (Ctrl+S)")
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
        self.table.zoom.connect(self.zoom.emit)
        self.back_to_line = IconButton("Back to the playing line", "arrow-down", variant="primary",
                                       color="on_accent", size=14, parent=self.table)
        self.back_to_line.clicked.connect(self.follow_playhead)
        self.back_to_line.hide()
        self.table.verticalScrollBar().valueChanged.connect(lambda *_: self._refresh_back_button())
        self._pending_play: float | None = None
        col.addWidget(self.table, 1)
        outer.addWidget(self._build_player_bar())

        for keys, action in (("Ctrl+Space", self.toggle_play), ("Alt+Left", lambda: self._skip(-5)),
                             ("Alt+Right", lambda: self._skip(5)), ("Ctrl+S", self.save),
                             ("Ctrl+1", lambda: self.show_tab("transcript")), ("Ctrl+2", lambda: self.show_tab("summary")),
                             ("Ctrl+3", lambda: self.show_tab("translation"))):
            QShortcut(QKeySequence(keys), self, activated=action, context=Qt.WidgetWithChildrenShortcut)

    def _build_player_bar(self):
        bar = QFrame()
        bar.setObjectName("PlayerBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(12, 8, 12, 10)
        row.setSpacing(6)
        self.back_btn = IconButton("", "back-5", variant="ghost", color="text2", size=18,
                                   tooltip="Back 5 seconds  (Alt+Left)")
        self.back_btn.clicked.connect(lambda: self._skip(-5))
        self.play_btn = IconButton("", "play", variant="ghost", color="accent", size=20,
                                   tooltip="Play or pause  (Space, or Ctrl+Space while typing)")
        self.play_btn.clicked.connect(self.toggle_play)
        self.fwd_btn = IconButton("", "forward-5", variant="ghost", color="text2", size=18,
                                  tooltip="Forward 5 seconds  (Alt+Right)")
        self.fwd_btn.clicked.connect(lambda: self._skip(5))
        for b in (self.back_btn, self.play_btn, self.fwd_btn):
            b.setFixedSize(36, 34)
        self.clock = label("0:00", "muted")
        self.clock.setMinimumWidth(92)
        self.clock.setAlignment(Qt.AlignCenter)
        self.slider = SeekSlider(Qt.Horizontal)
        self.slider.setCursor(Qt.PointingHandCursor)
        self.slider.setToolTip("Click or drag to jump to any moment")
        self.slider.sliderReleased.connect(lambda: self._seek(self.slider.value() / 1000))
        self.slider.sliderMoved.connect(lambda v: self.clock.setText(self._clock_text(v / 1000)))
        self.repeat_btn = IconButton("", "repeat", variant="toggle", color="text2", size=17,
                                     tooltip="Repeat the line being played")
        self.repeat_btn.setCheckable(True)
        self.repeat_btn.setFixedSize(36, 34)
        self.repeat_btn.toggled.connect(self._on_repeat)
        self.speed = ComboBox()
        for r in RATES:
            self.speed.addItem(f"{r:g}×", r)
        self.speed.setToolTip("Playback speed (the voice keeps its pitch)")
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
        row.addWidget(self.repeat_btn)
        row.addWidget(self.speed)
        self.player_controls = [self.back_btn, self.play_btn, self.fwd_btn, self.slider, self.repeat_btn,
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
        self.model = ReviewModel(found, self)
        self.model.edited.connect(self._refresh_save)
        self.model.edited.connect(lambda: self.table.resizeRowToContents(self.table.currentIndex().row()))
        self.model.query = ""
        self.table.setModel(self.model)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 92 if found.speakers else 70)
        self.table.setColumnHidden(0, not found.timed)
        self.table.resizeRowsToContents()
        self.table.scrollToTop()
        self._refresh_save()
        self._loop_row = -1
        self.follow = True
        if not found.segments:
            self._show_banner("empty", "This transcript is empty: no speech was found in the recording.", "")
        elif not found.timed:
            self._show_banner("untimed", "This transcript was saved without timings, so it can't play along. "
                              "Transcribe it again to listen while you correct it.",
                              "Transcribe again" if media.exists() else "")
        else:
            self._hide_banner()
            self.player.load(media)
        self._feed_pages()
        return True

    def close(self):
        self._pending_play = None
        self.back_to_line.hide()
        self.summary.clear()
        self.translation.clear()
        self.player.close()
        self._enable_player(False)
        self.model = None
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
            page.set_source(self.cfg, self.media, self.model.segments(), self.model.speakers(), self.language)

    def show_tab(self, name: str):
        self.commit_typing()
        if name != "transcript":
            self._feed_pages()
        self.tabs.set_value(name)
        self.pages.setCurrentWidget({"summary": self.summary, "translation": self.translation}.get(
            name, self.transcript_page))
        self._refresh_back_button()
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
            self._show_banner("missing", f"The recording “{self.media.name}” was moved or deleted, so it "
                              "can't be played.", "Find it…")
            return
        if problem:
            self._show_banner("problem", problem, "")
            return
        if self.player.no_speakers:
            self._show_banner("speakers", "No speakers or headphones found: it plays, but you won't hear it.", "")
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
        self.banner.hide()

    def _banner_action(self):
        if self._banner_kind == "untimed" and self.media:
            self.requeue.emit(self.media)
        elif self._banner_kind == "missing":
            start = str(self.media.parent) if self.media and self.media.parent.exists() else ""
            path, _ = QFileDialog.getOpenFileName(self, f"Where is “{self.media.name}”?", start)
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

    def _on_playing(self, playing: bool):
        self.play_btn.set_icon_name("pause" if playing else "play")

    def _on_repeat(self, on: bool):
        if on and self.model is not None and self._loop_row < 0:
            self._loop_row = max(self.model.current, self.table.currentIndex().row(), 0)
        self.repeat_btn.setToolTip("Stop repeating this line" if on else "Repeat the line being played")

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
    def set_view(self, font_px: int, show_times: bool):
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

    # -- saving ---------------------------------------------------------------- #
    def _refresh_save(self):
        n = sum(r["edited"] for r in self.model.rows) if self.model else 0
        self.save_note.setText(f"{n} line{'s' if n != 1 else ''} corrected, not saved yet")
        self.save_bar.setVisible(bool(n))
        self.table.viewport().update()

    def save(self) -> bool:
        """Write the corrections into every file the transcript was saved as."""
        if self.model is None or not self.model.dirty:
            return True
        self.commit_typing()
        segments, words, speakers = self.model.segments(), self.model.words(), self.model.speakers()
        meta = self.model.meta or {"file": self.media.name}
        outputs = [p for p in self.outputs if p.exists()]       # never re-create a renamed or deleted file
        if not outputs:
            QMessageBox.warning(self, "Couldn't save", "The transcript files were moved, renamed or deleted, "
                                "so the corrections have nowhere to go. Open the transcript again from History.")
            return False
        try:
            written = core.save_transcript(outputs, segments, words, meta, speakers)
        except OSError as exc:
            QMessageBox.warning(self, "Couldn't save", f"The corrections could not be saved:\n{exc}")
            return False
        core.write_review(self.media, segments, words, speakers, meta, written)
        for r in self.model.rows:
            if r["edited"]:
                r["edited"], r["words"] = False, None
        self._refresh_save()
        self._feed_pages()
        self.saved.emit(written)
        return True

    def commit_typing(self):
        """Keep the line being typed, if one is open in the editor."""
        if self.table.editing:
            editor = self.table.indexWidget(self.table.currentIndex())
            if editor is not None:
                self.text_delegate.commitData.emit(editor)
                self.text_delegate.closeEditor.emit(editor, QAbstractItemDelegate.NoHint)

    def discard(self):
        if self.media is not None:
            self.open(self.media, self.outputs)

    def confirm_leave(self) -> bool:
        """Before showing something else: save or drop unsaved corrections. False = stay."""
        self.commit_typing()
        if not self.dirty:
            return True
        box = QMessageBox(QMessageBox.Question, "Unsaved corrections",
                          f"Save your corrections to “{self.media.name}”?",
                          QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, self)
        box.setDefaultButton(QMessageBox.Save)
        answer = box.exec()
        if answer == QMessageBox.Save:
            return self.save()
        return answer == QMessageBox.Discard
