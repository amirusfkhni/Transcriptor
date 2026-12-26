"""The start page: what to do when nothing is in the queue yet."""

from pathlib import Path

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from .. import core, history
from ..i18n import tr
from . import icons
from .history_panel import day_label
from .theme import theme
from .widgets import IconButton, label


class DropZone(QFrame):
    """The big dashed field: drop files on it, or click anywhere to choose them."""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(190)
        self.setMaximumHeight(290)
        col = QVBoxLayout(self)
        col.setContentsMargins(20, 20, 20, 22)
        col.setSpacing(4)
        col.addStretch()
        col.addSpacing(66)                                   # the picture, painted below
        title = label(tr("Drop audio or video files here"), "heading")
        title.setAlignment(Qt.AlignCenter)
        col.addWidget(title)
        kinds = label(tr("MP3, M4A, WAV, MP4, MKV and most other formats, or whole folders"), "caption")
        kinds.setAlignment(Qt.AlignCenter)
        col.addWidget(kinds)
        col.addSpacing(12)
        self.button = IconButton(tr("Choose files"), "plus", variant="primary", color="on_accent", size=16,
                                 tooltip=tr("Add files  (Ctrl+O)"))
        self.button.clicked.connect(self.clicked.emit)
        col.addWidget(self.button, 0, Qt.AlignHCenter)
        col.addStretch()
        self._title = title
        theme.changed.connect(self.update)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _):
        t = theme.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hot = self.underMouse()
        p.setPen(QPen(QColor(t.accent if hot else t.control_border), 1.6, Qt.CustomDashLine))
        pen = p.pen()
        pen.setDashPattern([5, 4])
        p.setPen(pen)
        p.setBrush(QColor(t.surface))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 16, 16)
        cx, top = self.width() / 2, self._title.y() - 66
        p.setPen(Qt.NoPen)
        p.setBrush(t.accent_soft)
        p.drawEllipse(QRectF(cx - 27, top, 54, 54))
        p.drawPixmap(int(cx - 13), int(top + 14), icons.pixmap("upload", t.accent, 26, 1.7))


class ActionCard(QAbstractButton):
    """A way to begin: a tinted icon, its name and a line about it."""

    def __init__(self, text, about, icon, color="accent", tooltip="", parent=None):
        super().__init__(parent)
        self.setText(text)
        self._about, self._icon, self._color = about, icon, color
        self.setToolTip(tooltip)
        self.setAccessibleName(f"{text}. {about}")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(68)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        theme.changed.connect(self.update)

    def paintEvent(self, _):
        t = theme.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hot = self.underMouse() and self.isEnabled()
        p.setPen(QPen(QColor(t.accent if self.hasFocus() else t.control_border if hot else t.border), 1))
        p.setBrush(QColor(t.surface_alt if hot else t.surface))
        p.drawRoundedRect(box, 12, 12)
        color = QColor(getattr(t, self._color))
        soft = QColor(color)
        soft.setAlphaF(0.20 if t.dark else 0.10)
        p.setPen(Qt.NoPen)
        p.setBrush(soft)
        p.drawRoundedRect(QRectF(14, 15, 38, 38), 10, 10)
        if t.dark:
            color = color.lighter(135)
        p.drawPixmap(23, 24, icons.pixmap(self._icon, color.name(), 20, 1.8))
        f = self.font()
        room = self.width() - 64 - 10
        for text, y, px, weight, ink in ((self.text(), 14, 14, f.Weight.DemiBold, t.text),
                                         (self._about, 35, 12, f.Weight.Normal, t.text3)):
            f.setPixelSize(px)
            f.setWeight(weight)
            p.setFont(f)
            p.setPen(QColor(ink))
            p.drawText(QRectF(64, y, room, 18), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(text, Qt.ElideRight, room))


class RecentRow(QAbstractButton):
    """A transcript made lately."""

    def __init__(self, entry, parent=None):
        super().__init__(parent)
        self.entry = entry
        self.setText(Path(entry.media).stem)
        self.setToolTip(tr("Open the transcript"))
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(34)

    def paintEvent(self, _):
        t = theme.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.underMouse() or self.hasFocus():
            p.setPen(Qt.NoPen)
            p.setBrush(t.row_hover)
            p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(t.accent_ring, 2))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 7, 7)
        p.drawPixmap(12, 9, icons.pixmap("file-audio", t.text3, 16, 1.7))
        f = self.font()
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(t.text3))
        about = day_label(self.entry.finished)
        if self.entry.duration:
            about = f"{core.format_duration(self.entry.duration)}  ·  {about}"
        w = p.fontMetrics().horizontalAdvance(about) + 4
        p.drawText(QRectF(self.width() - w - 12, 0, w, self.height()), Qt.AlignRight | Qt.AlignVCenter, about)
        f.setPixelSize(14)
        p.setFont(f)
        p.setPen(QColor(t.text))
        room = self.width() - w - 62
        p.drawText(QRectF(38, 0, room, self.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.text(), Qt.ElideMiddle, room))


class HomePage(QWidget):
    add_files = Signal()
    add_folder = Signal()
    record = Signal()
    add_link = Signal()
    open_entry = Signal(object)              # a recent transcript
    RECENT = 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.ClickFocus)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        page = QWidget()
        page.setMaximumWidth(820)
        outer.addStretch(1)
        outer.addWidget(page, 100)
        outer.addStretch(1)
        col = QVBoxLayout(page)
        col.setContentsMargins(4, 0, 4, 0)
        col.setSpacing(0)
        col.addStretch(1)
        title = label(tr("What would you like to transcribe?"), "hero")
        title.setAlignment(Qt.AlignCenter)
        col.addWidget(title)
        col.addSpacing(6)
        self.note = label("", "muted")
        self.note.setAlignment(Qt.AlignCenter)
        self.note.setWordWrap(True)
        col.addWidget(self.note)
        col.addSpacing(20)
        self.drop = DropZone()
        self.drop.clicked.connect(self.add_files.emit)
        col.addWidget(self.drop, 6)
        col.addSpacing(14)
        cards = QHBoxLayout()
        cards.setSpacing(12)
        for text, about, icon, color, tip, sig in (
                (tr("Record"), tr("A lecture, meeting or call"), "mic", "record", tr("Ctrl+Shift+R"), self.record),
                (tr("Video link"), tr("From YouTube and other sites"), "link", "accent", tr("Ctrl+L"), self.add_link),
                (tr("Folder"), tr("Every recording in it"), "folder", "accent", tr("Ctrl+Shift+O"), self.add_folder)):
            card = ActionCard(text, about, icon, color, tip)
            card.clicked.connect(lambda _=False, s=sig: s.emit())
            cards.addWidget(card, 1)
        col.addLayout(cards)
        self.recent = QWidget()
        self._rows = QVBoxLayout(self.recent)
        self._rows.setContentsMargins(0, 18, 0, 0)
        self._rows.setSpacing(1)
        head = label(tr("Recent"), "label")
        head.setContentsMargins(12, 0, 0, 4)
        self._rows.addWidget(head)
        self._made = []
        col.addWidget(self.recent)
        col.addStretch(1)

    def refresh(self, entries=None):
        """Show the newest transcripts that still exist."""
        entries = history.load() if entries is None else entries
        for row in self._made:
            row.hide()
            row.deleteLater()
        self._made = []
        for e in entries:
            if len(self._made) == self.RECENT:
                break
            if e.existing_output() is None:
                continue
            row = RecentRow(e)
            row.clicked.connect(lambda _=False, entry=e: self.open_entry.emit(entry))
            self._rows.addWidget(row)
            self._made.append(row)
        self._fit()

    def _fit(self):
        self.recent.setVisible(bool(self._made) and self.height() > 540)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()
