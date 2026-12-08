"""Small reusable widgets that give the app its Fluent feel."""

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QSplitterHandle,
    QStyledItemDelegate,
    QWidget,
)

from ..i18n import tr
from . import icons
from .theme import system_accent, theme


def _color(spec: str) -> str:
    """'#rrggbb' passes through; anything else is a theme token name."""
    return spec if spec.startswith("#") else getattr(theme.t, spec)


# Variants whose text turns bold when checked (see theme.build_qss).
BOLD_WHEN_CHECKED = ("segment", "chip")


class IconButton(QPushButton):
    """A button whose icon is recoloured automatically when the theme changes.

    Segment and chip buttons turn bold when checked; Qt sizes buttons from the regular
    text, so without the extra room the bold label would spill over both edges."""

    def __init__(self, text="", icon="", variant="", tooltip="", color="text",
                 size=18, parent=None):
        super().__init__(text, parent)
        self._icon_name, self._color, self._size = icon, color, size
        if variant:
            self.setProperty("variant", variant)
        if tooltip:
            self.setToolTip(tooltip)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)           # no focus ring after mouse clicks
        self.setIconSize(QSize(size, size))
        theme.changed.connect(self.refresh_icon)
        self.refresh_icon()

    def _bold_room(self) -> int:
        if self.property("variant") not in BOLD_WHEN_CHECKED or not self.text():
            return 0
        regular = QFont(self.font())
        regular.setWeight(QFont.Normal)
        bold = QFont(self.font())
        bold.setWeight(QFont.DemiBold)
        text = self.text()
        return max(0, QFontMetrics(bold).horizontalAdvance(text)
                   - QFontMetrics(regular).horizontalAdvance(text)) + 4

    def sizeHint(self):                           # noqa: N802 (Qt naming)
        hint = super().sizeHint()
        return QSize(hint.width() + self._bold_room(), hint.height())

    def minimumSizeHint(self):                    # noqa: N802 (Qt naming)
        hint = super().minimumSizeHint()
        return QSize(hint.width() + self._bold_room(), hint.height())

    def set_icon_name(self, name: str, color: str = ""):
        self._icon_name = name
        if color:
            self._color = color
        self.refresh_icon()

    def refresh_icon(self):
        if not self._icon_name:
            return
        ic = QIcon()
        ic.addPixmap(icons.pixmap(self._icon_name, _color(self._color), self._size), QIcon.Normal)
        ic.addPixmap(icons.pixmap(self._icon_name, theme.t.text_disabled, self._size), QIcon.Disabled)
        self.setIcon(ic)


class Menu(QMenu):
    """A QMenu with rounded corners and no stock Windows chrome."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)

    def add(self, text, callback, icon="", shortcut="", enabled=True):
        act = self.addAction(f"{text}\t{shortcut}" if shortcut else text)
        if icon:
            act.setIcon(icons.icon(icon, theme.t.text2, 16))
        act.setEnabled(enabled)
        act.triggered.connect(lambda *_: callback())
        return act


class ComboBox(QComboBox):
    """A QComboBox whose drop-down list is styled (rounded) like the rest of the UI."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(QStyledItemDelegate(self))
        self.setMaxVisibleItems(9)
        # Size from the layout, not from the longest entry ("Norwegian Nynorsk" ...): the
        # drop-down list itself still opens wide enough to show every entry in full.
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(10)
        self.view().setTextElideMode(Qt.ElideNone)
        self.setCursor(Qt.PointingHandCursor)
        popup = self.view().window()
        popup.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        popup.setAttribute(Qt.WA_TranslucentBackground)

    def wheelEvent(self, event):          # don't change values while scrolling a form
        event.ignore()


class ToggleSwitch(QAbstractButton):
    """Fluent on/off switch with an animated thumb."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(44, 24)
        self._t = 0.0
        self._anim = QPropertyAnimation(self, b"thumb", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on):
        self._anim.stop()
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def setChecked(self, on):             # no animation for programmatic changes
        super().setChecked(on)
        self._anim.stop()
        self._t = 1.0 if on else 0.0
        self.update()

    def _get(self):
        return self._t

    def _set(self, v):
        self._t = v
        self.update()

    thumb = Property(float, _get, _set)

    def paintEvent(self, _):
        t = theme.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(1.0 if self.isEnabled() else 0.4)
        track = QRectF(1, 2, self.width() - 2, self.height() - 4)
        r = track.height() / 2
        if self._t > 0.5:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t.accent))
        else:
            p.setPen(QPen(QColor(t.text2), 1.2))
            p.setBrush(Qt.NoBrush if t.dark else QColor(t.control))
        p.drawRoundedRect(track, r, r)
        radius = 5.5 + 1.0 * self._t
        x0, x1 = track.left() + r, track.right() - r
        cx = x0 + (x1 - x0) * self._t
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t.on_accent) if self._t > 0.5 else QColor(t.text2))
        p.drawEllipse(QRectF(cx - radius, track.center().y() - radius, radius * 2, radius * 2))
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(t.accent_ring, 2))
            p.drawRoundedRect(track.adjusted(-2, -2, 2, 2), r + 2, r + 2)


class Segmented(QWidget):
    """A row of mutually exclusive buttons (e.g. System / Light / Dark).

    The buttons share the row equally whatever their size hints say: on Windows the style
    asks for far more width than the short labels need, which used to push the whole
    Settings panel wider than its frame."""

    changed = Signal(str)

    def __init__(self, options, parent=None):
        """options: list of (value, label, icon_name)."""
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6 if len(options) < 4 else 4)
        self._buttons = {}
        for value, label, icon in options:
            b = IconButton(label, icon, variant="segment", color="text2", size=16)
            b.setCheckable(True)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, v=value: self.set_value(v, emit=True))
            lay.addWidget(b, 1)
            self._buttons[value] = b

    def set_value(self, value, emit=False):
        for v, b in self._buttons.items():
            b.setChecked(v == value)
        if emit:
            self.changed.emit(value)

    def value(self):
        return next((v for v, b in self._buttons.items() if b.isChecked()), None)


class FlowLayout(QLayout):
    """Lays widgets out left to right, wrapping onto a new row when the width runs out."""

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self._items = []
        self._gap = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, move=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect, move):
        x, y, row = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x > rect.x() and x + hint.width() > rect.right() + 1:
                x, y, row = rect.x(), y + row + self._gap, 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._gap
            row = max(row, hint.height())
        return y + row - rect.y()


class ChipGroup(QWidget):
    """Toggle chips where several can be on at once; the last one can't be switched off."""

    changed = Signal(list)

    def __init__(self, options, parent=None):
        """options: list of (value, label, tooltip)."""
        super().__init__(parent)
        lay = FlowLayout(self)
        self._buttons = {}
        for value, text, tip in options:
            b = IconButton(text, variant="chip", tooltip=tip)
            b.setCheckable(True)
            b.clicked.connect(lambda on, v=value: self._clicked(v, on))
            lay.addWidget(b)
            self._buttons[value] = b

    def _clicked(self, value, on):
        if not on and not self.values():
            self._buttons[value].setChecked(True)      # keep at least one
            return
        self.changed.emit(self.values())

    def set_values(self, values):
        for v, b in self._buttons.items():
            b.setChecked(v in values)

    def values(self):
        return [v for v, b in self._buttons.items() if b.isChecked()]


ACCENT_CHOICES = [("system", tr("System accent")), ("#0067C0", tr("Blue")), ("#7C4DFF", tr("Violet")),
                  ("#0E9F8E", tr("Teal")), ("#2E9E4F", tr("Green")), ("#E8590C", tr("Orange")),
                  ("#D6336C", tr("Pink"))]


class AccentSwatches(QWidget):
    """A row of colour dots for choosing the accent colour."""

    changed = Signal(str)
    STEP, RADIUS = 38, 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value = "system"
        self.setFixedHeight(36)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        theme.changed.connect(self.update)

    def set_value(self, value):
        self.value = value
        self.update()

    def _index_at(self, x):
        i = int((x - 4) // self.STEP)
        return i if 0 <= i < len(ACCENT_CHOICES) else None

    def mouseMoveEvent(self, e):
        i = self._index_at(e.position().x())
        self.setToolTip(ACCENT_CHOICES[i][1] if i is not None else "")

    def mousePressEvent(self, e):
        i = self._index_at(e.position().x())
        if i is not None:
            self.value = ACCENT_CHOICES[i][0]
            self.update()
            self.changed.emit(self.value)

    def paintEvent(self, _):
        t = theme.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for i, (val, _name) in enumerate(ACCENT_CHOICES):
            cx, cy = 4 + self.RADIUS + 3 + i * self.STEP, self.height() / 2
            color = system_accent() if val == "system" else QColor(val)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawEllipse(QRectF(cx - self.RADIUS, cy - self.RADIUS, self.RADIUS * 2, self.RADIUS * 2))
            if val == "system":
                p.drawPixmap(int(cx - 8), int(cy - 8), icons.pixmap("monitor", "#FFFFFF", 16, 1.8))
            if val == self.value:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(t.text), 2))
                r = self.RADIUS + 4
                p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
                if val != "system":
                    p.drawPixmap(int(cx - 8), int(cy - 8), icons.pixmap("check", "#FFFFFF", 16, 2.4))


class Divider(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Divider")
        self.setFixedHeight(1)


def label(text="", role="", wrap=False, parent=None) -> QLabel:
    lb = QLabel(text, parent)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    return lb


class ElidedLabel(QLabel):
    """A one-line label that shortens its text in the middle when there isn't room, instead of clipping it."""

    def __init__(self, text="", role="", parent=None):
        super().__init__(parent)
        if role:
            self.setProperty("role", role)
        self._full = text
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        super().setText(text)

    def setText(self, text):
        self._full = text
        self._fit()

    def text(self):
        return self._full

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setWidth(self.fontMetrics().horizontalAdvance(self._full) + 4)
        return hint

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(40)
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        shown = self.fontMetrics().elidedText(self._full, Qt.ElideMiddle, max(self.width(), 40))
        if shown != super().text():
            super().setText(shown)


class Toast(QFrame):
    """A transient message that fades in over the window, then disappears."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.hide()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 18, 10)
        lay.setSpacing(10)
        self._icon = QLabel()
        self._text = QLabel()
        lay.addWidget(self._icon)
        lay.addWidget(self._text)
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self._fade = QPropertyAnimation(self._fx, b"opacity", self)
        self._fade.finished.connect(self._on_fade_done)
        self._hiding = False
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._fade_out)

    def show_message(self, text: str, kind: str = "info", ms: int = 2600):
        color = {"info": theme.t.accent, "ok": theme.t.success, "error": theme.t.error}[kind]
        glyph = {"info": "info", "ok": "check", "error": "alert"}[kind]
        self._icon.setPixmap(icons.pixmap(glyph, color, 18, 2.0))
        self._text.setText(text)
        self.adjustSize()
        p = self.parentWidget()
        self.move((p.width() - self.width()) // 2, p.height() - self.height() - 118)
        self.raise_()
        self.show()
        self._fade.stop()
        self._fade.setDuration(160)
        self._fade.setStartValue(self._fx.opacity())
        self._fade.setEndValue(1.0)
        self._hiding = False
        self._fade.start()
        self._timer.start(ms)

    def _fade_out(self):
        self._hiding = True
        self._fade.stop()
        self._fade.setDuration(260)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _on_fade_done(self):
        if self._hiding:
            self.hide()


class _SplitHandle(QSplitterHandle):
    """The gap between the two cards: invisible until hovered, then a slim accent grip.
    Double-click puts the cards back to their default widths."""

    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.setMouseTracking(True)
        self._hover = self._pressed = False
        self.setToolTip(tr("Drag to resize  ·  double-click to reset"))

    def mousePressEvent(self, e):
        self._pressed = True
        self.update()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(e)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.splitter().reset_requested.emit()

    def paintEvent(self, _):
        if not (self._hover or self._pressed):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.t.accent))
        h = min(48, self.height() - 16)
        p.drawRoundedRect(QRectF(self.width() / 2 - 2, (self.height() - h) / 2, 4, h), 2, 2)


class Splitter(QSplitter):
    """A horizontal splitter whose handle is the 16 px gap between two cards."""

    reset_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setHandleWidth(16)
        self.setChildrenCollapsible(False)

    def createHandle(self):                       # noqa: N802 (Qt naming)
        return _SplitHandle(self.orientation(), self)

    def share(self) -> float:
        """The first card's part of the width (0..1)."""
        a, b = self.sizes()[:2]
        return a / (a + b) if a + b else 0.4

    def set_share(self, share: float):
        total = sum(self.sizes()[:2]) or max(self.width() - self.handleWidth(), 1)
        first = int(total * min(max(share, 0.15), 0.85))
        self.setSizes([first, total - first])


class UpdateBar(QFrame):
    """A quiet line saying a newer version is out, with the way to get it."""
    skipped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ReviewBanner")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 8, 8, 8)
        row.setSpacing(8)
        self.text = label("", "")
        row.addWidget(self.text, 1)
        self.get = IconButton(tr("Download"), "download", variant="primary", color="on_accent", size=14)
        later = IconButton(tr("Not now"), variant="link")
        skip = IconButton(tr("Skip this version"), variant="link")
        row.addWidget(skip)
        row.addWidget(later)
        row.addWidget(self.get)
        self.get.clicked.connect(self._open)
        later.clicked.connect(self.hide)
        skip.clicked.connect(lambda: (self.skipped.emit(self.version), self.hide()))
        self.version, self.page = "", ""
        self.hide()

    def show_update(self, version: str, page: str):
        from .. import __version__
        self.version, self.page = version, page
        self.text.setText(tr("Transcriptor {version} is out (you have {version__}). Your settings, history and models are kept when you update.").format(version=version, version__=__version__))
        self.show()

    def _open(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(self.page))
        self.hide()
