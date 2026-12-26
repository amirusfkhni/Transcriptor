"""The file queue: model, painted row delegate and the list view."""

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from PySide6.QtCore import (
    QAbstractListModel,
    QMimeData,
    QModelIndex,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from .. import core
from ..i18n import tr
from . import icons
from .theme import theme

PENDING, RUNNING, DONE, ERROR, SKIPPED = "pending", "running", "done", "error", "skipped"
FINISHED = {DONE, ERROR, SKIPPED}
ITEM_ROLE = Qt.UserRole
MIME = "application/x-transcriptor-rows"


@dataclass(eq=False)
class Item:
    path: Path
    status: str = PENDING
    pct: float = 0.0
    duration: float | None = None      # media length in seconds, once known
    took: float | None = None          # wall time spent transcribing
    note: str = ""                        # skip reason / error text
    details: str = ""                     # the whole error, for a problem report
    resume_at: float | None = None        # seconds: where a stopped run left off
    resume_pct: float = 0.0
    outputs: list = field(default_factory=list)   # transcript files written for this item
    custom_name: str = ""                 # the user's own name for the transcript ("" = the pattern)
    history_id: str = ""                  # its History entry once finished
    engine: str = ""                      # "" = as in Settings, "local", or an online service key

    def reset(self):
        """Back to waiting. Saved progress (resume_at) is kept: Start continues from it."""
        self.status, self.took, self.note, self.outputs, self.history_id = PENDING, None, "", [], ""
        self.pct = self.resume_pct if self.resume_at else 0.0


def spoken_status(it: Item) -> str:
    """What the row shows with colours and a bar, in words for a screen reader."""
    if it.status == PENDING:
        return tr("paused at {time}").format(time=core.format_clock(it.resume_at)) if it.resume_at else tr("waiting")
    name = {RUNNING: tr("transcribing, {pct}%").format(pct=int(it.pct)), DONE: tr("done"), ERROR: tr("failed"),
            SKIPPED: tr("skipped")}[it.status]
    return f"{name}: {it.note}" if it.note and it.status in (ERROR, SKIPPED) else name


def human_size(path: Path) -> str:
    try:
        n = float(path.stat().st_size)
    except OSError:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


class QueueModel(QAbstractListModel):
    """Owns the ordered list of items. ``edited`` fires when the *set or order*
    of files changes (not on progress ticks), so the worker queue can re-sync."""

    edited = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: List[Item] = []
        self.default_engine = ""            # the online service Settings chose ("" = this computer)

    # -- Qt model API ----------------------------------------------------- #
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        if role == ITEM_ROLE:
            return item
        if role == Qt.DisplayRole:
            return item.path.name
        if role == Qt.AccessibleTextRole:
            return f"{item.path.name}, {spoken_status(item)}"
        if role == Qt.ToolTipRole:
            tip = f"{item.path}\n{human_size(item.path)}"
            if item.status == DONE and item.outputs:
                tip += tr("\n\nDouble-click to open the transcript")
            return tip
        return None

    def flags(self, index):
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.isValid() and self.items[index.row()].status == PENDING:
            base |= Qt.ItemIsDragEnabled
        return base

    def mimeTypes(self):
        return [MIME]

    def mimeData(self, indexes):
        data = QMimeData()
        data.setData(MIME, b"rows")
        return data

    def supportedDragActions(self):
        return Qt.CopyAction

    # -- queries ----------------------------------------------------------- #
    def find(self, path: Path) -> Item | None:
        return next((it for it in self.items if it.path == path), None)

    def index_of(self, item: Item) -> QModelIndex:
        return self.index(self.items.index(item)) if item in self.items else QModelIndex()

    def pending_paths(self) -> List[Path]:
        return [it.path for it in self.items if it.status == PENDING]

    def counts(self):
        done = sum(1 for it in self.items if it.status == DONE)
        finished = sum(1 for it in self.items if it.status in FINISHED)
        return len(self.items), done, finished

    def first_pending_row(self, items=None) -> int:
        items = self.items if items is None else items
        return next((i for i, it in enumerate(items) if it.status == PENDING), len(items))

    # -- mutations --------------------------------------------------------- #
    def add_paths(self, paths) -> int:
        known = {it.path for it in self.items}
        fresh = []
        for p in map(Path, paths):
            if p not in known:
                known.add(p)
                fresh.append(Item(p))
        if fresh:
            self.beginInsertRows(QModelIndex(), len(self.items), len(self.items) + len(fresh) - 1)
            self.items.extend(fresh)
            self.endInsertRows()
            self.edited.emit()
        return len(fresh)

    def remove(self, victims) -> None:
        victims = set(victims)
        if not victims:
            return
        self.beginResetModel()
        self.items = [it for it in self.items if it not in victims]
        self.endResetModel()
        self.edited.emit()

    def move(self, chosen, before_row: int) -> None:
        """Put the waiting items in *chosen* before row *before_row* (never above
        a running or finished item)."""
        chosen = [it for it in self.items if it in set(chosen) and it.status == PENDING]
        if not chosen:
            return
        picked = set(chosen)
        before = sum(1 for i, it in enumerate(self.items) if i < before_row and it not in picked)
        rest = [it for it in self.items if it not in picked]
        at = max(before, self.first_pending_row(rest))
        new = rest[:at] + chosen + rest[at:]
        if new != self.items:
            self.beginResetModel()
            self.items = new
            self.endResetModel()
            self.edited.emit()

    def shift(self, chosen, step: int) -> None:
        """Move waiting items one place up (-1) or down (+1)."""
        picked = {it for it in chosen if it.status == PENDING}
        items = self.items[:]
        rng = range(1, len(items)) if step < 0 else range(len(items) - 2, -1, -1)
        for i in rng:
            j = i + step
            if items[i] in picked and items[j] not in picked and items[j].status == PENDING:
                items[i], items[j] = items[j], items[i]
        if items != self.items:
            self.beginResetModel()
            self.items = items
            self.endResetModel()
            self.edited.emit()

    def reset(self, items) -> None:
        for it in items:
            it.reset()
        self.refresh_all()

    def touch(self, item: Item) -> None:
        idx = self.index_of(item)
        if idx.isValid():
            self.dataChanged.emit(idx, idx)

    def refresh_all(self) -> None:
        if self.items:
            self.dataChanged.emit(self.index(0), self.index(len(self.items) - 1))


def listen_rect(row_rect, rtl: bool = False) -> QRectF:
    """The round Listen button on a finished row: at the end of the second line."""
    r = QRectF(row_rect).adjusted(8, 2, -8, -2)
    return Mirror(r, rtl).rect(QRectF(r.right() - 14 - 22, r.top() + 28, 22, 22))


class Mirror:
    """Places drawn inside a row, flipped for right-to-left languages (text itself stays unflipped)."""

    def __init__(self, row: QRectF, rtl: bool):
        self.row, self.rtl = row, rtl

    def rect(self, x: QRectF) -> QRectF:
        if not self.rtl:
            return x
        return QRectF(self.row.left() + self.row.right() - x.right(), x.top(), x.width(), x.height())

    def point(self, p: QPointF) -> QPointF:
        return QPointF(self.row.left() + self.row.right() - p.x(), p.y()) if self.rtl else p

    @staticmethod
    def align(a):
        """Qt already flips left and right alignment for right-to-left text: nothing to do."""
        return a


LISTEN_ROOM = 30                          # the second line's text keeps clear of the Listen button


def paint_listen(p: QPainter, rect: QRectF, playing: bool, hot: bool):
    t = theme.t
    p.setPen(Qt.NoPen)
    fill = QColor(t.accent)
    if not hot:
        fill.setAlphaF(0.14)
    p.setBrush(fill)
    p.drawEllipse(rect)
    color = t.on_accent if hot else t.accent
    size = 12
    px = icons.pixmap("pause" if playing else "play", color, size, 2.0)
    # The play triangle is drawn right of the middle of its 24-unit grid (x 8..19.7): shift it back
    # so the triangle itself is centred, leaving a hair to the right, as the eye expects.
    dx = 0.0 if playing else -(13.85 - 12) / 24 * size + 0.35
    p.drawPixmap(QRectF(rect.center().x() - size / 2 + dx, rect.center().y() - size / 2, size, size), px,
                 QRectF(px.rect()))


class ListenMixin:
    """Lets a list view show a Listen button on finished rows and report clicks on it."""

    def _init_listen(self):
        self.playing_path = None           # the recording being played, if it is in this list
        self._hot_row = -1

    def can_listen(self, row: int) -> bool:
        raise NotImplementedError

    def _listen_at(self, pos) -> int:
        idx = self.indexAt(pos)
        rtl = self.layoutDirection() == Qt.RightToLeft
        if idx.isValid() and self.can_listen(idx.row()) and listen_rect(self.visualRect(idx), rtl).contains(QPointF(pos)):
            return idx.row()
        return -1

    def _listen_press(self, e) -> bool:
        row = self._listen_at(e.position().toPoint())
        if row < 0 or e.button() != Qt.LeftButton:
            return False
        self.listenRequested.emit(row)
        e.accept()
        return True

    def _listen_hover(self, e):
        row = self._listen_at(e.position().toPoint())
        if row != self._hot_row:
            self._hot_row = row
            self.viewport().setCursor(Qt.PointingHandCursor if row >= 0 else Qt.ArrowCursor)
            self.setToolTip(tr("Listen and correct") if row >= 0 else "")
            self.viewport().update()

    def leaveEvent(self, e):
        if self._hot_row >= 0:
            self._hot_row = -1
            self.setToolTip("")
            self.viewport().update()
        super().leaveEvent(e)


class QueueDelegate(QStyledItemDelegate):
    ROW_H = 60

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.ROW_H)

    @staticmethod
    def _font(base: QFont, px: int, weight=QFont.Normal) -> QFont:
        f = QFont(base)
        f.setPixelSize(px)
        f.setWeight(weight)
        return f

    def _where(self, it: Item) -> str:
        """Where a waiting file will be transcribed, when that isn't simply this computer."""
        view = self.parent()
        default = getattr(view.model(), "default_engine", "") if view is not None and view.model() else ""
        engine = it.engine or default
        if engine and engine != "local":
            from .. import online
            return tr(online.label(engine))
        if it.engine == "local" and default:
            return tr("On this computer")
        return ""

    def _status_text(self, it: Item):
        t = theme.t
        if it.status == PENDING and it.resume_at:
            pct = f" ({it.resume_pct:.0f}%)" if it.resume_pct else ""
            return tr("Paused at {format_clock}{pct}  ·  will resume there").format(format_clock = core.format_clock(it.resume_at), pct = pct), t.warning
        if it.status == PENDING:
            text = (tr("Waiting  ·  saves as “{custom_name}”").format(custom_name = it.custom_name) if it.custom_name else tr("Waiting"))
            where = self._where(it)
            return (text + "  ·  " + where if where else text), t.text3
        if it.status == DONE:
            took = f"  ·  {core.format_duration(it.took)}" if it.took else ""
            saved = f"  ·  {Path(it.outputs[0]).name}" if it.outputs else ""
            return tr("Done{took}{saved}").format(took=took, saved=saved), t.success
        if it.status == SKIPPED:
            return tr((it.note or "Skipped").capitalize()), t.text3
        if it.status == ERROR:
            return tr("Failed  ·  {note}").format(note = it.note) if it.note else tr("Failed"), t.error
        return "", t.text2

    def paint(self, p: QPainter, option, index):
        it: Item = index.data(ITEM_ROLE)
        t = theme.t
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(8, 2, -8, -2)
        rtl = option.direction == Qt.RightToLeft
        m = Mirror(r, rtl)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        if selected or hovered:
            p.setPen(Qt.NoPen)
            p.setBrush(t.accent_soft if selected else t.row_hover)
            p.drawRoundedRect(r, 8, 8)
        if selected:                                # Fluent selection pill
            p.setBrush(QColor(t.accent))
            p.drawRoundedRect(m.rect(QRectF(r.left() + 1, r.center().y() - 9, 3, 18)), 1.5, 1.5)

        # status glyph
        c = m.point(QPointF(r.left() + 26, r.center().y()))
        self._glyph(p, it, c, option.widget)

        left = r.left() + 48
        right = r.right() - 14
        view = option.widget
        listen = (selected or hovered) and view is not None and it.status == DONE and bool(it.outputs)
        base = option.font
        # right-hand meta (length, else size)
        meta = core.format_duration(it.duration) if it.duration else human_size(it.path)
        meta_font = self._font(base, 12)
        meta_w = QFontMetrics(meta_font).horizontalAdvance(meta) + 4
        p.setFont(meta_font)
        p.setPen(QColor(t.text2 if selected else t.text3))
        p.drawText(m.rect(QRectF(right - meta_w, r.top() + 9, meta_w, 20)),
                   m.align(Qt.AlignRight | Qt.AlignVCenter), meta)
        # name
        weight = QFont.DemiBold if it.status == RUNNING else QFont.Normal
        name_font = self._font(base, 14, weight)
        p.setFont(name_font)
        p.setPen(QColor(t.text if it.status != SKIPPED else t.text2))
        name = QFontMetrics(name_font).elidedText(it.path.name, Qt.ElideMiddle,
                                                  int(right - meta_w - left - 10))
        p.drawText(m.rect(QRectF(left, r.top() + 9, right - meta_w - left - 6, 20)),
                   m.align(Qt.AlignLeft | Qt.AlignVCenter), name)

        # second line
        y2 = r.top() + 33
        if it.status == RUNNING:
            pct_font = self._font(base, 12)
            p.setFont(pct_font)
            p.setPen(QColor(t.text2))
            pct_txt = f"{it.pct:.0f}%" if it.pct > 0 else tr("Starting…")
            pw = QFontMetrics(pct_font).horizontalAdvance(pct_txt) + 4
            p.drawText(m.rect(QRectF(right - pw, y2 - 4, pw, 16)), m.align(Qt.AlignRight | Qt.AlignVCenter), pct_txt)
            bar = m.rect(QRectF(left, y2 + 3, right - pw - left - 10, 4))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t.track))
            p.drawRoundedRect(bar, 2, 2)
            if it.pct > 0:
                p.setBrush(QColor(t.accent))
                fill = max(4, bar.width() * it.pct / 100)
                p.drawRoundedRect(QRectF(bar.right() - fill if rtl else bar.left(), bar.top(), fill, 4), 2, 2)
        else:
            text, color = self._status_text(it)
            room = right - left - (LISTEN_ROOM if listen else 0)
            f = self._font(base, 12)
            p.setFont(f)
            p.setPen(QColor(t.text2 if selected and color == t.text3 else color))
            p.drawText(m.rect(QRectF(left, y2 - 4, room, 16)), m.align(Qt.AlignLeft | Qt.AlignVCenter),
                       QFontMetrics(f).elidedText(text, Qt.ElideRight, int(room)))
            if listen:
                playing = view.playing_path is not None and view.playing_path == it.path
                paint_listen(p, listen_rect(option.rect, rtl), playing, view._hot_row == index.row())
        p.restore()

    def _glyph(self, p: QPainter, it: Item, c: QPointF, view):
        t, rad = theme.t, 10.0
        circle = QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2)
        p.setBrush(Qt.NoBrush)
        if it.status == PENDING and it.resume_at:        # paused: amber disc with a pause mark
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t.warning))
            p.drawEllipse(circle)
            px = icons.pixmap("pause", "#1A1A1A" if t.dark else "#FFFFFF", 12, 1.8)
            p.drawPixmap(int(c.x() - 6), int(c.y() - 6), px)
        elif it.status == PENDING:
            p.setPen(QPen(QColor(t.control_border), 1.8))
            p.drawEllipse(circle.adjusted(1, 1, -1, -1))
        elif it.status == RUNNING:                     # spinning arc
            p.setPen(QPen(QColor(t.track), 2.4))
            p.drawEllipse(circle.adjusted(1.5, 1.5, -1.5, -1.5))
            pen = QPen(QColor(t.accent), 2.4)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            angle = getattr(view, "spin_angle", 0)
            p.drawArc(circle.adjusted(1.5, 1.5, -1.5, -1.5), int(-angle * 16), 100 * 16)
        else:
            fill, glyph = {DONE: (t.success, "check"), ERROR: (t.error, "alert"),
                           SKIPPED: (t.text3, "minus")}[it.status]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(fill))
            p.drawEllipse(circle)
            px = icons.pixmap(glyph, "#FFFFFF" if not t.dark or it.status != DONE else "#10210E",
                              14, 2.6)
            p.drawPixmap(int(c.x() - 7), int(c.y() - 7), px)


class QueueView(ListenMixin, QListView):
    contextRequested = Signal(QPoint)
    deleteRequested = Signal()
    listenRequested = Signal(int)                 # the row whose Listen button was clicked

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName(tr("Queue"))
        self.setItemDelegate(QueueDelegate(self))
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setFrameShape(QListView.NoFrame)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setFocusPolicy(Qt.StrongFocus)
        self.spin_angle = 0
        self._init_listen()
        self._drop_row: int | None = None
        self._spin = QTimer(self, interval=33)
        self._spin.timeout.connect(self._tick)
        theme.changed.connect(self.viewport().update)

    # -- spinner ------------------------------------------------------------ #
    def set_spinning(self, on: bool):
        self._spin.start() if on else self._spin.stop()

    def _tick(self):
        self.spin_angle = (self.spin_angle + 14) % 360
        model = self.model()
        for i, it in enumerate(model.items):
            if it.status == RUNNING:
                self.viewport().update(self.visualRect(model.index(i)))

    # -- selection helpers --------------------------------------------------- #
    def selected_items(self) -> List[Item]:
        rows = sorted(i.row() for i in self.selectionModel().selectedRows())
        return [self.model().items[r] for r in rows]

    def scroll_to_item(self, item: Item):
        idx = self.model().index_of(item)
        if idx.isValid():
            self.scrollTo(idx, QAbstractItemView.EnsureVisible)

    # -- events --------------------------------------------------------------- #
    def can_listen(self, row: int) -> bool:
        items = self.model().items
        return 0 <= row < len(items) and items[row].status == DONE and bool(items[row].outputs)

    def mousePressEvent(self, e):
        if not self._listen_press(e):
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        self._listen_hover(e)
        super().mouseMoveEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Delete or (sys.platform == "darwin" and e.key() == Qt.Key_Backspace):
            self.deleteRequested.emit()
        else:
            super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        idx = self.indexAt(e.pos())
        if idx.isValid() and not self.selectionModel().isSelected(idx):
            self.setCurrentIndex(idx)
        self.contextRequested.emit(e.globalPos())

    def _row_at(self, pos) -> int:
        model = self.model()
        idx = self.indexAt(pos)
        if not idx.isValid():
            return model.rowCount()
        rect = self.visualRect(idx)
        return idx.row() + (1 if pos.y() > rect.center().y() else 0)

    def dragEnterEvent(self, e):
        if e.source() is self:
            e.accept()
        else:
            e.ignore()                    # files from Explorer: let the window handle them

    def dragMoveEvent(self, e):
        if e.source() is not self:
            e.ignore()
            return
        model = self.model()
        row = max(self._row_at(e.position().toPoint()), model.first_pending_row())
        if row != self._drop_row:
            self._drop_row = row
            self.viewport().update()
        e.accept()

    def dragLeaveEvent(self, e):
        self._drop_row = None
        self.viewport().update()
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        if e.source() is self:
            self.finish_drop()
            e.setDropAction(Qt.CopyAction)       # we moved items ourselves
            e.accept()
        self._drop_row = None
        self.viewport().update()

    def finish_drop(self):
        """Move the selected waiting items to where the drop indicator is."""
        if self._drop_row is not None:
            self.model().move(self.selected_items(), self._drop_row)
            self._drop_row = None

    def paintEvent(self, e):
        super().paintEvent(e)
        model, t = self.model(), theme.t
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.viewport().width(), self.viewport().height()
        if model.rowCount() == 0:
            p.drawPixmap(int(w / 2 - 22), int(h / 2 - 74), icons.pixmap("upload", t.text3, 44, 1.5))
            f = self.font()
            f.setPixelSize(16)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            p.setPen(QColor(t.text2))
            p.drawText(QRectF(0, h / 2 - 16, w, 26), Qt.AlignCenter, tr("Drop audio or video files here"))
            f.setPixelSize(13)
            f.setWeight(QFont.Normal)
            p.setFont(f)
            p.setPen(QColor(t.text3))
            p.drawText(QRectF(0, h / 2 + 12, w, 22), Qt.AlignCenter, tr("or click  Add files  ·  Ctrl+O"))
        if self._drop_row is not None:
            if self._drop_row < model.rowCount():
                y = self.visualRect(model.index(self._drop_row)).top()
            elif model.rowCount():
                y = self.visualRect(model.index(model.rowCount() - 1)).bottom()
            else:
                y = 0
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t.accent))
            p.drawRoundedRect(QRectF(16, y - 1, w - 32, 3), 1.5, 1.5)
            p.drawEllipse(QPointF(16, y + 0.5), 4, 4)
        p.end()
