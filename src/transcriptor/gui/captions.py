"""Live captions: what is being said, in large letters, in a small window that stays above the others."""

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QTextLayout, QTextOption
from PySide6.QtWidgets import QHBoxLayout, QSizeGrip, QVBoxLayout, QWidget

from .. import macos
from ..documents import is_rtl
from ..i18n import tr
from .theme import theme
from .widgets import IconButton

SIZES = (16, 20, 24, 30, 36, 44, 54)
KEEP = 1200                              # characters: more than ever fits


class Captions(QWidget):
    closed = Signal()

    def __init__(self, cfg, window):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.cfg, self.window_ = cfg, window              # not its parent: it stays when that one is minimised
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.said, self.draft = "", ""
        self._grab: QPoint | None = None
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)       # also while another program is in front
        self.setWindowTitle(tr("Live captions"))
        self.setAccessibleName(tr("Live captions"))
        self.setMinimumSize(320, 96)
        self.setCursor(Qt.SizeAllCursor)
        col = QVBoxLayout(self)
        col.setContentsMargins(8, 6, 6, 4)
        self.bar = QWidget()                                # over the text, on a ground of its own
        self.bar.setObjectName("CaptionTools")
        self.bar.setAttribute(Qt.WA_StyledBackground)
        self.bar.setStyleSheet("#CaptionTools { background: #2A2E37; border-radius: 8px; }")
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        for icon, tip, act in (("minus", tr("Smaller text"), lambda: self.resize_text(-1)),
                               ("plus", tr("Larger text"), lambda: self.resize_text(1)),
                               ("close", tr("Close the captions"), self.close)):
            button = IconButton("", icon, variant="ghost", color="#FFFFFF", size=14, tooltip=tip)
            button.setAccessibleName(tip)
            button.setCursor(Qt.ArrowCursor)
            button.clicked.connect(act)
            row.addWidget(button)
        col.addWidget(self.bar, 0, Qt.AlignRight)
        col.addStretch()
        col.addWidget(QSizeGrip(self), 0, Qt.AlignRight | Qt.AlignBottom)
        self.bar.hide()

    # -- what it says ------------------------------------------------------------- #
    def clear(self):
        self.said, self.draft = "", ""
        self.update()

    def line(self, text: str):
        self.said, self.draft = f"{self.said} {text}".strip()[-KEEP:], ""
        self.update()

    def set_draft(self, text: str):
        if text != self.draft:
            self.draft = text[-KEEP:]
            self.update()

    # -- where it is ---------------------------------------------------------------- #
    def open(self):
        free = self.window_.screen().availableGeometry()
        at = QRect(*self.cfg.captions_at) if len(self.cfg.captions_at) == 4 else QRect()
        if not any(s.availableGeometry().contains(at.center()) for s in QGuiApplication.screens()) or at.isEmpty():
            w, h = min(900, free.width() - 80), 150             # along the bottom, as on television
            at = QRect(free.center().x() - w // 2, free.bottom() - h - 60, w, h)
        self.setGeometry(at)
        self.show()
        macos.float_over(int(self.winId()))                     # over a full-screen call too

    def resize_text(self, step: int):
        now = min(range(len(SIZES)), key=lambda i: abs(SIZES[i] - self.cfg.captions_size))
        self.cfg.captions_size = SIZES[max(0, min(len(SIZES) - 1, now + step))]
        self.update()

    def closeEvent(self, e):
        g = self.geometry()
        self.cfg.captions_at = [g.x(), g.y(), g.width(), g.height()]
        self.cfg.save()
        super().closeEvent(e)
        self.closed.emit()

    def enterEvent(self, e):
        self.bar.show()

    def leaveEvent(self, e):
        self.bar.hide()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            handle = self.windowHandle()
            if handle is None or not handle.startSystemMove():
                self._grab = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self._grab is not None:
            self.move(e.globalPosition().toPoint() - self._grab)

    def mouseReleaseEvent(self, e):
        self._grab = None

    # -- how it looks ----------------------------------------------------------------- #
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(255, 255, 255, 40))
        p.setBrush(QColor(12, 14, 18, 225))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 14, 14)
        text = f"{self.said} {self.draft}".strip() or tr("Listening…")
        font = QFont(theme.font_family)
        font.setPixelSize(self.cfg.captions_size)
        font.setWeight(QFont.Medium)
        box = self.rect().adjusted(22, 14, -22, -14)
        height = QFontMetrics(font).lineSpacing()
        rows = max(1, box.height() // height)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        if is_rtl(text[-200:]):
            option.setTextDirection(Qt.RightToLeft)
            option.setAlignment(Qt.AlignLeft)                 # (the leading side, for this direction)
        layout = QTextLayout(text, font)
        layout.setTextOption(option)
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(box.width())
        layout.endLayout()
        count = layout.lineCount()
        settled = len(text) - len(self.draft)
        p.setClipRect(box)
        for i in range(max(0, count - rows), count):          # only the last lines, from the top down
            line = layout.lineAt(i)
            y = box.top() + (i - max(0, count - rows)) * height
            p.setPen(QColor(255, 255, 255, 255 if line.textStart() < settled or not self.said else 190))
            line.draw(p, QPoint(box.left(), y - int(line.y())))
