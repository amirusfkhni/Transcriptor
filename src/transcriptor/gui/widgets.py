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
    QVariantAnimation,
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
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from . import icons, winfx
from .theme import system_accent, theme


def _color(spec: str) -> str:
    """'#rrggbb' passes through; anything else is a theme token name."""
    return spec if spec.startswith("#") else getattr(theme.t, spec)


# Variants whose text turns bold when checked (see theme.build_qss).
BOLD_WHEN_CHECKED = ("segment", "chip", "pivot")
GAP = 5                          # between a button's icon and its text


def lasting(duration: int) -> int:
    """A length for an animation: none at all when Windows is set to show no animations."""
    return duration if winfx.animations_on() else 0


def spoken(tooltip: str) -> str:
    """What a screen reader should call a button that is only a picture: its tooltip, without the keys."""
    return tooltip.split("\n")[0].split("  ")[0].strip()


def focus_ring(widget, radius: float, color=None):
    """A clear ring around the button the keyboard is on."""
    p = QPainter(widget)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(color or theme.t.text), 2))
    p.drawRoundedRect(QRectF(widget.rect()).adjusted(1, 1, -1, -1), radius, radius)


class IconButton(QPushButton):
    """A button whose icon is recoloured automatically when the theme changes.

    Segment and chip buttons turn bold when checked; Qt sizes buttons from the regular
    text, so without the extra room the bold label would spill over both edges."""

    def __init__(self, text="", icon="", variant="", tooltip="", color="text",
                 size=18, parent=None):
        super().__init__(text, parent)
        self._icon_name, self._color, self._size = icon, color, size
        self._by_key = False                       # did the keyboard bring the focus here?
        if variant:
            self.setProperty("variant", variant)
        if icon and not text and variant in ("ghost", "toggle"):
            self.setProperty("square", "true")     # only a picture: no side padding, see build_qss
        if tooltip:
            self.setToolTip(tooltip)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)           # no focus ring after mouse clicks
        theme.changed.connect(self.refresh_icon)
        self.refresh_icon()

    def setToolTip(self, text):                   # noqa: N802 (Qt naming)
        super().setToolTip(text)
        if not self.text():
            self.setAccessibleName(spoken(text))

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.hasFocus() and self._by_key:
            focus_ring(self, 15 if self.property("variant") in ("chip", "pill") else 6)

    def focusInEvent(self, e):
        self._by_key = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason)
        super().focusInEvent(e)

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

    def setText(self, text):                      # noqa: N802 (Qt naming)
        had = bool(self.text())
        super().setText(text)
        if had != bool(text):
            self.refresh_icon()

    def refresh_icon(self):
        if not self._icon_name:
            return
        gap = GAP if self.text() else 0
        ic = QIcon()
        for color, mode in ((_color(self._color), QIcon.Normal), (theme.t.text_disabled, QIcon.Disabled)):
            ic.addPixmap(icons.pixmap_beside_text(self._icon_name, color, self._size, gap), mode)
        self.setIconSize(QSize(self._size + gap, self._size))
        self.setIcon(ic)


class QuickChoice(IconButton):
    """A setting shown by its value; a click opens the other choices. *fill*(menu) adds them."""

    def __init__(self, icon, title, fill, parent=None):
        super().__init__("", icon, variant="quick", color="text3", size=16, parent=parent)
        self._title, self._fill = title, fill
        self.clicked.connect(self._open)

    def show_value(self, text: str, long: str = ""):
        self.setText(text)
        self.setToolTip(f"{self._title}: {long or text}")
        self.setAccessibleName(f"{self._title}: {long or text}")

    def build_menu(self) -> "Menu":
        menu = Menu(self)
        head = menu.addAction(self._title)
        head.setEnabled(False)
        self._fill(menu)
        return menu

    def _open(self):
        menu = self.build_menu()
        menu.exec(self.mapToGlobal(QPoint(0, self.height() + 4)))
        menu.deleteLater()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        color = theme.t.text3 if self.isEnabled() else theme.t.text_disabled
        p.drawPixmap(self.width() - 20, (self.height() - 12) // 2, icons.pixmap("chevron-down", color, 12, 2.2))


class NavButton(QAbstractButton):
    """One place in the bar on the left: an icon above its name."""

    def __init__(self, text, icon, tooltip="", color="", parent=None):
        """color: for an action rather than a place, e.g. "record" for Record."""
        super().__init__(parent)
        self.setText(text)
        self._icon, self._color = icon, color
        self._dot = False
        self.setCheckable(not color)
        self.setToolTip(tooltip)
        self.setAccessibleName(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedSize(76, 60)
        theme.changed.connect(self.update)

    def set_dot(self, on: bool):
        """A dot by the icon: something is going on there."""
        if on != self._dot:
            self._dot = on
            self.update()

    def paintEvent(self, _):
        t = theme.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(4, 2, -4, -2)
        on = self.isChecked()
        p.setPen(Qt.NoPen)
        if on or self.underMouse():
            p.setBrush(t.accent_soft if on else t.row_hover)
            p.drawRoundedRect(box, 10, 10)
        if on:
            p.setBrush(QColor(t.accent))
            p.drawRoundedRect(QRectF(0, box.center().y() - 10, 3, 20), 1.5, 1.5)
        color = getattr(t, self._color) if self._color else t.accent if on else t.text2
        if not self.isEnabled():
            color = t.text_disabled
        x, y = int(self.width() / 2 - 11), 10
        p.drawPixmap(x, y, icons.pixmap(self._icon, color, 22, 1.7))
        if self._dot:
            p.setBrush(QColor(getattr(t, self._color or "accent")))
            p.setPen(QPen(QColor(t.window), 2))
            p.drawEllipse(QRectF(x + 16, y - 3, 10, 10))
        f = self.font()
        f.setPixelSize(12)
        f.setWeight(QFont.DemiBold if on else QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(t.text if on else t.text2))
        p.drawText(QRectF(0, 35, self.width(), 18), Qt.AlignCenter, self.text())
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(t.accent_ring, 2))
            p.drawRoundedRect(box, 10, 10)


class Pivot(QWidget):
    """Tabs over a page: plain names, with a line that slides under the open one."""

    changed = Signal(str)

    def __init__(self, options, parent=None):
        """options: list of (value, label, icon_name)."""
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self._buttons = {}
        self._line = QRectF()
        for value, text, icon in options:
            b = IconButton(text, icon, variant="pivot", color="text3", size=16)
            b.setCheckable(True)
            b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, v=value: self.set_value(v, emit=True))
            lay.addWidget(b)
            self._buttons[value] = b
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(lasting(160))
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._slide)
        theme.changed.connect(self.update)

    def _slide(self, rect):
        self._line = QRectF(rect)
        self.update()

    def _target(self) -> QRectF:
        b = self._buttons.get(self.value())
        return QRectF(b.x() + 10, self.height() - 3, b.width() - 20, 3) if b else QRectF()

    def set_value(self, value, emit=False):
        for v, b in self._buttons.items():
            b.setChecked(v == value)
            b.set_icon_name(b._icon_name, "accent" if v == value else "text3")
        if self.isVisible() and not self._line.isNull():
            self._anim.stop()
            self._anim.setStartValue(self._line)
            self._anim.setEndValue(self._target())
            self._anim.start()
        if emit:
            self.changed.emit(value)

    def value(self):
        return next((v for v, b in self._buttons.items() if b.isChecked()), None)

    def paintEvent(self, _):
        if self._anim.state() != QVariantAnimation.Running:
            self._line = self._target()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.t.accent))
        p.drawRoundedRect(self._line, 1.5, 1.5)


class Menu(QMenu):
    """A QMenu with rounded corners and no stock Windows chrome."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._icons = []                              # (action, icon name): in the colours of the theme it opens in
        self.aboutToShow.connect(self._paint_icons)

    def _paint_icons(self):
        for act, name in self._icons:
            act.setIcon(icons.icon(name, theme.t.text2, 16))

    def set_icon(self, act, name: str):
        self._icons.append((act, name))
        act.setIcon(icons.icon(name, theme.t.text2, 16))

    def add(self, text, callback, icon="", shortcut="", enabled=True):
        text = text.replace("&", "&&")                       # a folder's name, not a key to press
        act = self.addAction(f"{text}\t{shortcut}" if shortcut else text)
        if icon:
            self.set_icon(act, icon)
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


def wheel_steps(widget, event) -> int:
    """Whole steps of a turned wheel, up or down. A trackpad sends a stream of tiny ones: they add up."""
    turned = getattr(widget, "_turned", 0) + event.angleDelta().y()
    steps = int(turned / 120)
    widget._turned = turned - steps * 120
    return steps


class ToggleSwitch(QAbstractButton):
    """Fluent on/off switch with an animated thumb."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(44, 24)
        self._t = 0.0
        self._anim = QPropertyAnimation(self, b"thumb", self)
        self._anim.setDuration(lasting(140))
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
    """A row of mutually exclusive buttons (e.g. System / Light / Dark) on one track; a raised
    tile slides to the chosen one.

    The buttons share the row equally whatever their size hints say: on Windows the style
    asks for far more width than the short labels need, which used to push the whole
    Settings panel wider than its frame."""

    changed = Signal(str)

    def __init__(self, options, parent=None):
        """options: list of (value, label, icon_name)."""
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self._buttons = {}
        self._tile = QRectF()
        for value, text, icon in options:
            b = IconButton(text, icon, variant="segment", color="text2", size=16)
            b.setCheckable(True)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, v=value: self.set_value(v, emit=True))
            lay.addWidget(b, 1)
            self._buttons[value] = b
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(lasting(150))
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._slide)
        theme.changed.connect(self.update)

    def _slide(self, rect):
        self._tile = QRectF(rect)
        self.update()

    def _target(self) -> QRectF:
        b = self._buttons.get(self.value())
        return QRectF(b.geometry()) if b else QRectF()

    def set_value(self, value, emit=False):
        for v, b in self._buttons.items():
            b.setChecked(v == value)
        self._anim.stop()
        if self.isVisible() and not self._tile.isNull() and not self._target().isNull():
            self._anim.setStartValue(self._tile)
            self._anim.setEndValue(self._target())
            self._anim.start()
        self.update()
        if emit:
            self.changed.emit(value)

    def value(self):
        return next((v for v, b in self._buttons.items() if b.isChecked()), None)

    def paintEvent(self, _):
        t = theme.t
        if self._anim.state() != QVariantAnimation.Running:
            self._tile = self._target()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t.sunken))
        p.drawRoundedRect(QRectF(self.rect()), 9, 9)
        if self._tile.isNull():
            return
        p.setOpacity(1.0 if self.isEnabled() else 0.5)
        p.setPen(QPen(QColor(t.control_border), 1))
        p.setBrush(QColor(t.raised))
        p.drawRoundedRect(self._tile.adjusted(0.5, 0.5, -0.5, -0.5), 6.5, 6.5)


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
        self.setFocusPolicy(Qt.TabFocus)
        theme.changed.connect(self.update)

    def set_value(self, value):
        self.value = value
        name = next((n for v, n in ACCENT_CHOICES if v == value), "")
        self.setAccessibleName(tr("Accent colour") + (f": {name}" if name else ""))
        self.update()

    def keyPressEvent(self, e):
        step = {Qt.Key_Left: -1, Qt.Key_Up: -1, Qt.Key_Right: 1, Qt.Key_Down: 1}.get(e.key())
        if step is None:
            super().keyPressEvent(e)
            return
        at = next((i for i, (v, _n) in enumerate(ACCENT_CHOICES) if v == self.value), 0)
        self.set_value(ACCENT_CHOICES[(at + step) % len(ACCENT_CHOICES)][0])
        self.changed.emit(self.value)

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
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(t.text), 2))
            p.drawRoundedRect(QRectF(1, 1, 4 + len(ACCENT_CHOICES) * self.STEP, self.height() - 2), 8, 8)


class Divider(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Divider")
        self.setFixedHeight(1)


class Halo(QWidget):
    """A picture on a soft round tile, for pages with nothing on them yet."""

    def __init__(self, icon: str, size=54, parent=None):
        super().__init__(parent)
        self._icon = icon
        self.setFixedSize(size, size)
        theme.changed.connect(self.update)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.t.accent_soft)
        p.drawEllipse(self.rect())
        px = self.width() * 24 // 54
        at = (self.width() - px) // 2
        p.drawPixmap(at, at, icons.pixmap(self._icon, theme.t.accent, px, 1.7))


class SettingRow(QFrame):
    """One setting: its name and a line about it, with the control beside or underneath.

    It is on show when it applies (setVisible) and when it matches the search."""

    def __init__(self, title="", desc="", control=None, below=(), words=""):
        """title and desc: text, or a label that already exists. below: widgets under them."""
        super().__init__()
        self.setObjectName("SettingRow")
        self._wanted = self._matches = True
        self._words = words
        col = QVBoxLayout(self)
        col.setContentsMargins(18, 13, 18, 14)
        col.setSpacing(9)
        self._title = label(title) if isinstance(title, str) else title
        self._desc = label(desc, "caption", wrap=True) if isinstance(desc, str) else desc
        if title or desc or control is not None:
            row = QHBoxLayout()
            row.setSpacing(18)
            text = QVBoxLayout()
            text.setSpacing(3)
            for part, given in ((self._title, title), (self._desc, desc)):
                if given:
                    text.addWidget(part)
            row.addLayout(text, 1)
            if control is not None:
                if isinstance(control, (QComboBox, Segmented)):
                    control.setFixedWidth(236 if isinstance(control, QComboBox) else 300)
                row.addWidget(control, 0, Qt.AlignVCenter)
                self._name_control(control)
            col.addLayout(row)
        for w in below:
            col.addWidget(w) if isinstance(w, QWidget) else col.addLayout(w)

    def _name_control(self, control):
        """For screen readers, which read a control without the words beside it."""
        title = self._title.text()
        if isinstance(control, Segmented):
            for b in control._buttons.values():
                b.setAccessibleName(f"{title}: {b.text()}")
        elif isinstance(control, IconButton) and control.text():
            control.setAccessibleName(f"{control.text()}: {title}")
        elif not control.accessibleName():
            control.setAccessibleName(title)
        control.setAccessibleDescription(self._desc.text())

    def setVisible(self, on):                     # noqa: N802 (Qt naming)
        self._wanted = on
        super().setVisible(on and self._matches)

    def match(self, words: list) -> bool:
        """Leave the row out unless it has every one of *words*."""
        have = self.text()
        self._matches = all(w in have for w in words)
        super().setVisible(self._wanted and self._matches)
        return self._wanted and self._matches

    def text(self) -> str:
        parts = [self._words]
        for w in self.findChildren(QWidget):
            if isinstance(w, (QLabel, QPushButton)):
                parts.append(w.text())
        return " ".join(parts).casefold()


class SettingGroup(QWidget):
    """Settings that belong together: a small heading over a card with one row each."""

    def __init__(self, title="", rows=()):
        super().__init__()
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.title = label(title, "label")
        self.title.setContentsMargins(4, 0, 0, 0)
        if title:
            col.addWidget(self.title)
        self.card = _RowCard()
        inner = QVBoxLayout(self.card)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(0)
        self.rows = list(rows)
        for row in self.rows:
            inner.addWidget(row)
        self.card.rows = self.rows
        col.addWidget(self.card)

    def match(self, words: list) -> bool:
        if words and all(w in self.title.text().casefold() for w in words):
            words = []                                # the whole group is what was looked for
        found = [row.match(words) for row in self.rows]
        self.setVisible(any(found))
        return any(found)


class _RowCard(QFrame):
    """The card of a SettingGroup, with a hairline between the rows on show."""

    def __init__(self):
        super().__init__()
        self.setObjectName("SettingGroup")
        self.rows = []

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setPen(QPen(QColor(theme.t.divider), 1))
        for row in [r for r in self.rows if not r.isHidden()][1:]:
            p.drawLine(18, row.y(), self.width() - 18, row.y())


class PageFade(QWidget):
    """Softens a change of page: the old one, as a picture, fades away over the new one."""

    def __init__(self, target: QWidget):
        super().__init__(target)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._picture, self._left = None, 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(lasting(160))
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._step)
        self._anim.finished.connect(self._done)
        self.hide()

    def cover(self):
        """Call before the change."""
        target = self.parentWidget()
        if not target.isVisible():
            return
        self._anim.stop()
        self.hide()
        self._picture, self._left = target.grab(), 1.0
        self.setGeometry(target.rect())
        self.show()
        self.raise_()
        self._anim.start()

    def _step(self, left):
        self._left = left
        self.update()

    def _done(self):
        self.hide()
        self._picture = None

    def paintEvent(self, _):
        if self._picture is not None:
            p = QPainter(self)
            p.setOpacity(self._left)
            p.drawPixmap(0, 0, self._picture)


def label(text="", role="", wrap=False, parent=None) -> QLabel:
    lb = QLabel(text, parent)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    return lb


class ElidedLabel(QLabel):
    """A one-line label that shortens its text when there isn't room, instead of clipping it."""

    def __init__(self, text="", role="", parent=None, elide=Qt.ElideMiddle):
        super().__init__(parent)
        if role:
            self.setProperty("role", role)
        self._full, self._tip, self._elide = text, "", elide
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
        room = self.contentsRect().width() - 2 * self.margin()
        shown = self.fontMetrics().elidedText(self._full, self._elide, max(room, 30))
        if shown != super().text():
            super().setText(shown)
        tip = self._full if shown != self._full else ""        # shortened: the whole text is in the tooltip
        if self.toolTip() == self._tip and tip != self._tip:   # unless it has a tooltip of its own
            self.setToolTip(tip)
            self._tip = tip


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
        self._action = IconButton("", variant="link")
        self._action.clicked.connect(self._act)
        self._action.hide()
        lay.addWidget(self._action)
        self._do = None
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self._fade = QPropertyAnimation(self._fx, b"opacity", self)
        self._fade.finished.connect(self._on_fade_done)
        self._hiding = False
        self.avoid: list = []                          # what it must not cover, along the bottom
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._fade_out)

    def _act(self):
        do, self._do = self._do, None
        self.hide()
        if do:
            do()

    def show_message(self, text: str, kind: str = "info", ms: int = 2600, action: tuple | None = None):
        """*action*: (label, what to do) for a button in the message."""
        self._do = action[1] if action else None
        self._action.setText(action[0] if action else "")
        self._action.setVisible(bool(action))
        color = {"info": theme.t.accent, "ok": theme.t.success, "error": theme.t.error}[kind]
        glyph = {"info": "info", "ok": "check", "error": "alert"}[kind]
        self._icon.setPixmap(icons.pixmap(glyph, color, 18, 2.0))
        p = self.parentWidget()
        self._fit("\u200e" + text, p.width() - 32)      # left to right, also around a Persian file name
        bottom = min([p.height()] + [y for w in self.avoid if w.isVisible()
                                     and (y := w.mapTo(p, QPoint(0, 0)).y()) > p.height() / 2])
        self.move((p.width() - self.width()) // 2, bottom - self.height() - 14)
        self.raise_()
        self.show()
        self._fade.stop()
        self._fade.setDuration(lasting(160))
        self._fade.setStartValue(self._fx.opacity())
        self._fade.setEndValue(1.0)
        self._hiding = False
        self._fade.start()
        self._timer.start(ms)

    def _fit(self, text: str, room: int):
        """No wider than the window: long messages wrap, and very long names are shortened."""
        self._text.ensurePolished()
        fm, gaps = self._text.fontMetrics(), self.layout().contentsMargins()
        room -= gaps.left() + gaps.right() + 18 + self.layout().spacing() + 2
        if not self._action.isHidden():
            room -= self._action.sizeHint().width() + self.layout().spacing()
        room = max(min(room, 620), 120)
        text = "\n".join(" ".join(fm.elidedText(w, Qt.ElideMiddle, room) for w in line.split(" "))
                         for line in text.split("\n"))
        wide = max(fm.horizontalAdvance(line) for line in text.split("\n")) + 4
        self._text.setText(text)
        self._text.setWordWrap(wide > room)
        self._text.setFixedWidth(min(wide, room))
        self._text.setFixedHeight(self._text.heightForWidth(room) if wide > room else self._text.sizeHint().height())
        self.layout().activate()
        self.resize(self.sizeHint())

    def _fade_out(self):
        self._hiding = True
        self._fade.stop()
        self._fade.setDuration(lasting(260))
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
        self.text.setText(tr("Version {version} is available").format(version=version))
        self.text.setToolTip(tr("You have {version__}. Your settings, Library and models are kept when you update.")
                             .format(version__=__version__))
        self.show()

    def _open(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(self.page))
        self.hide()
