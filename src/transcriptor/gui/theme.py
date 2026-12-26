"""Design system: Fluent-style colour tokens, light/dark handling, one stylesheet.

Colours derive from the system's accent colour, so the app matches the user's
system. ``theme`` is a process-wide singleton; widgets that custom-paint read
``theme.t`` and redraw on ``theme.changed``.
"""

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase, QGuiApplication, QPalette

from . import icons

DEFAULT_ACCENT = "#0067C0"
FONT_CANDIDATES = ("Segoe UI Variable Text", "Segoe UI", "Inter", "Helvetica Neue", "Arial")


_mac_accent = None


def system_accent() -> QColor:
    """The user's Windows or macOS accent colour. Near-grey accents look disabled on
    buttons, so those fall back to Fluent blue (pick a colour in Settings to override)."""
    global _mac_accent
    if sys.platform == "darwin":
        if _mac_accent is None:                    # read once, before the app's own palette replaces it
            _mac_accent = QColor(QGuiApplication.palette().color(QPalette.ColorRole.Accent))
        if _mac_accent.isValid() and _mac_accent.toHsl().hslSaturationF() >= 0.30:
            return QColor(_mac_accent)
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\DWM") as key:
                abgr, _ = winreg.QueryValueEx(key, "AccentColor")
            color = QColor(abgr & 0xFF, (abgr >> 8) & 0xFF, (abgr >> 16) & 0xFF)
            if color.toHsl().hslSaturationF() >= 0.30:
                return color
        except OSError:
            pass
    return QColor(DEFAULT_ACCENT)


def _alpha(c: QColor, a: float) -> QColor:
    out = QColor(c)
    out.setAlphaF(a)
    return out


def _luminance(c: QColor) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c.red()) + 0.7152 * ch(c.green()) + 0.0722 * ch(c.blue())


def contrast(a: QColor, b: QColor) -> float:
    """WCAG contrast of two colours: 4.5 or more is comfortable to read."""
    x, y = sorted((_luminance(QColor(a)), _luminance(QColor(b))), reverse=True)
    return (x + 0.05) / (y + 0.05)


# One colour per speaker, readable as text on the page (tests check it), light and dark.
SPEAKER_COLORS = (("#0B5CAD", "#7DB8F5"), ("#A33E00", "#F5A66E"), ("#0F6E3C", "#6FD39B"), ("#7A35B0", "#C9A0F0"),
                  ("#A81F56", "#F593B8"), ("#5F6200", "#D3D26A"), ("#006B75", "#62D0DC"), ("#7B4A1E", "#DDB38C"))


def speaker_color(who: int, dark: bool) -> QColor:
    return QColor(SPEAKER_COLORS[(who - 1) % len(SPEAKER_COLORS)][dark])


# The six label colours for highlights: their marks on a light and a dark page, and a name for each.
# Behind the text goes the bright one, faint enough to read through (tests check it).
LABEL_COLORS = {"yellow": ("#8A6500", "#F2CF4A"), "green": ("#0F6E3C", "#6FD39B"), "blue": ("#0B5CAD", "#7DB8F5"),
                "purple": ("#7A35B0", "#C9A0F0"), "pink": ("#B3195E", "#F78FBC"), "orange": ("#B54300", "#F79A5B")}


def label_color(key: str, dark: bool) -> QColor:
    return QColor(LABEL_COLORS.get(key, LABEL_COLORS["yellow"])[dark])


def label_tint(key: str, dark: bool) -> QColor:
    return _alpha(label_color(key, True), 0.24 if dark else 0.38)


def make_tokens(dark: bool, accent: QColor) -> SimpleNamespace:
    """All colours the UI uses, for one appearance."""
    a = accent.toHsl()
    # Keep the accent readable: darker on light surfaces, lighter on dark ones.
    a.setHslF(a.hslHueF() if a.hslHueF() >= 0 else 0.6, min(a.hslSaturationF(), 0.95),
              max(a.lightnessF(), 0.64) if dark else min(a.lightnessF(), 0.40))
    page = QColor("#2C2E33" if dark else "#F4F5F7")
    while contrast(a.toRgb(), page) < 4.6 and 0.05 < a.lightnessF() < 0.95:      # orange and teal need more
        a.setHslF(max(a.hslHueF(), 0), a.hslSaturationF(), a.lightnessF() + (0.01 if dark else -0.01))
    accent = a.toRgb()
    hover = accent.lighter(112) if dark else accent.darker(112)
    pressed = accent.lighter(125) if dark else accent.darker(128)
    on_accent = max(("#FFFFFF", "#1A1A1A"), key=lambda c: contrast(accent, QColor(c)))

    if dark:
        base = dict(
            window="#1B1C1F", surface="#25272B", surface_alt="#2C2E33",
            border="#34373D", divider="#31343A",
            control="#303339", control_hover="#393C43", control_pressed="#2A2C31",
            control_border="#454951", control_disabled="#282A2E",
            text="#F2F3F5", text2="#C8CCD3", text3="#A3A9B3", text_disabled="#6A6F79",
            track="#42464E", sunken="#1D1F22", raised="#3A3D45", success="#6CCB5F", error="#FF99A4", warning="#F5CF5B",
            danger="#C42B1C", danger_hover="#D23F31", danger_pressed="#A8271A", record="#FF6B5E",
            row_hover=QColor(255, 255, 255, 14), sel_alpha=0.18)
    else:
        base = dict(
            window="#F4F5F7", surface="#FFFFFF", surface_alt="#F8F9FA",
            border="#E4E6EA", divider="#ECEEF1",
            control="#FFFFFF", control_hover="#F4F5F7", control_pressed="#EBEDF0",
            control_border="#D5D8DE", control_disabled="#F4F5F7",
            text="#1A1C20", text2="#4C515A", text3="#636974", text_disabled="#A9AEB8",
            track="#E2E5EA", sunken="#ECEEF2", raised="#FFFFFF", success="#107C10", error="#C42B1C", warning="#8A5200",
            danger="#C42B1C", danger_hover="#B02418", danger_pressed="#962015", record="#C42B1C",
            row_hover=QColor(20, 30, 50, 11), sel_alpha=0.09)
    base.update(
        dark=dark,
        accent=accent.name(), accent_hover=hover.name(), accent_pressed=pressed.name(),
        on_accent=on_accent, accent_qcolor=accent,
        accent_soft=_alpha(accent, base["sel_alpha"]),
        accent_ring=accent)                          # solid: a paler one is hard to see around a button
    return SimpleNamespace(**base)


def css(c) -> str:
    """A QColor as a stylesheet colour (stylesheets can't take QColor objects)."""
    return f"rgba({c.red()},{c.green()},{c.blue()},{c.alphaF():.3f})"


def pick_font_family() -> str:
    if sys.platform == "darwin":                   # San Francisco, the Mac's own interface font
        return QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()
    have = set(QFontDatabase.families())
    return next((f for f in FONT_CANDIDATES if f in have), "Sans Serif")


def build_qss(t, font: str, arrow_png: Path, check_png: Path) -> str:
    arrow, check = arrow_png.as_posix(), check_png.as_posix()
    return f"""
* {{ font-family: "{font}"; font-size: 14px; color: {t.text}; outline: 0; }}
QMainWindow, #Root {{ background: {t.window}; }}
QToolTip {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.control_border};
           border-radius: 6px; padding: 5px 8px; font-size: 12px; }}

#Card {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; }}
#Footer {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; }}
#Divider {{ background: {t.divider}; max-height: 1px; min-height: 1px; border: 0; }}

QLabel {{ background: transparent; }}
QLabel[role="hero"]    {{ font-size: 28px; font-weight: 600; }}
QLabel[role="title"]   {{ font-size: 20px; font-weight: 600; }}
QLabel[role="heading"] {{ font-size: 15px; font-weight: 600; }}
QLabel[role="label"]   {{ font-size: 13px; font-weight: 600; color: {t.text2}; }}
QLabel[role="muted"]   {{ font-size: 13px; color: {t.text3}; }}
QLabel[role="caption"] {{ font-size: 12px; color: {t.text3}; }}
QLabel[role="status"]  {{ font-size: 14px; font-weight: 600; }}

QPushButton {{ background: {t.control}; border: 1px solid {t.control_border}; border-radius: 6px;
              padding: 6px 14px; min-height: 22px; color: {t.text}; }}
QPushButton:hover {{ background: {t.control_hover}; }}
QPushButton:pressed {{ background: {t.control_pressed}; color: {t.text2}; }}
QPushButton:focus {{ border: 1px solid {t.accent}; }}
QPushButton:disabled {{ background: {t.control_disabled}; color: {t.text_disabled};
                        border-color: {t.divider}; }}
QPushButton[variant="primary"] {{ background: {t.accent}; border: 1px solid {t.accent};
                                 color: {t.on_accent}; font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QPushButton[variant="primary"]:pressed {{ background: {t.accent_pressed}; border-color: {t.accent_pressed};
                                         color: {t.on_accent}; }}
QPushButton[variant="primary"]:disabled {{ background: {t.control_disabled}; color: {t.text_disabled};
                                          border-color: {t.divider}; }}
QPushButton[variant="danger"] {{ background: {t.danger}; border: 1px solid {t.danger};
                                color: #FFFFFF; font-weight: 600; }}
QPushButton[variant="danger"]:hover {{ background: {t.danger_hover}; border-color: {t.danger_hover}; }}
QPushButton[variant="danger"]:pressed {{ background: {t.danger_pressed}; border-color: {t.danger_pressed};
                                        color: #FFFFFF; }}
QPushButton[variant="danger"]:disabled {{ background: {t.control_disabled}; color: {t.text_disabled};
                                         border-color: {t.divider}; }}
QPushButton[variant="ghost"] {{ background: transparent; border: 1px solid transparent; }}
QPushButton[variant="ghost"]:hover {{ background: {css(t.row_hover)}; }}
QPushButton[variant="ghost"]:pressed {{ background: {t.control_pressed}; }}
QPushButton[variant="link"] {{ background: transparent; border: 1px solid transparent;
                              color: {t.accent}; padding: 2px 4px; min-height: 18px; font-size: 13px; }}
QPushButton[variant="link"]:hover {{ text-decoration: underline; }}
QPushButton[variant="pill"] {{ border-radius: 17px; padding: 6px 16px 6px 12px; color: {t.text2}; }}
QPushButton[split="left"]  {{ border-top-right-radius: 0; border-bottom-right-radius: 0; }}
QPushButton[split="right"] {{ border-top-left-radius: 0; border-bottom-left-radius: 0;
                              padding: 6px 8px; min-width: 18px; }}
QPushButton[variant="segment"] {{ background: transparent; border: 1px solid transparent;
                                 border-radius: 6px; padding: 4px 10px; color: {t.text2}; }}
QPushButton[variant="segment"]:hover {{ color: {t.text}; }}
QPushButton[variant="segment"]:checked {{ color: {t.text}; font-weight: 600; }}
QPushButton[variant="segment"]:focus {{ border: 1px solid {t.accent}; }}
QPushButton[variant="segment"]:disabled {{ background: transparent; border-color: transparent; color: {t.text_disabled}; }}
QPushButton[variant="chip"]:disabled {{
    background: {t.control_disabled}; color: {t.text_disabled}; border-color: {t.divider}; }}
QPushButton[variant="side"] {{ background: transparent; border: 1px solid transparent; border-radius: 8px;
                              padding: 7px 12px; text-align: left; color: {t.text2}; }}
QPushButton[variant="side"]:hover {{ background: {css(t.row_hover)}; color: {t.text}; }}
QPushButton[variant="side"]:focus {{ border: 1px solid {t.accent}; }}
QPushButton[variant="side"]:checked {{ background: {css(t.accent_soft)}; color: {t.text}; font-weight: 600; }}
QPushButton[variant="chip"] {{ background: {t.control}; border: 1px solid {t.control_border};
                              border-radius: 15px; padding: 5px 11px; min-height: 18px; min-width: 0;
                              font-size: 13px; color: {t.text2}; }}
QPushButton[variant="chip"]:hover {{ background: {t.control_hover}; }}
QPushButton[variant="chip"]:checked {{ background: {css(t.accent_soft)}; border: 1px solid {t.accent};
                                      color: {t.text}; font-weight: 600; }}
QPushButton[variant="tab"] {{ background: transparent; border: 1px solid transparent; border-radius: 7px;
                            padding: 4px 10px; min-height: 20px; font-size: 15px; font-weight: 600;
                            color: {t.text3}; }}
QPushButton[variant="tab"]:hover {{ color: {t.text2}; background: {css(t.row_hover)}; }}
QPushButton[variant="tab"]:checked {{ color: {t.text}; background: {css(t.accent_soft)}; }}
QPushButton[variant="quick"] {{ background: transparent; border: 1px solid transparent; border-radius: 7px;
                              padding: 5px 26px 5px 9px; color: {t.text2}; font-size: 13px; }}
QPushButton[variant="quick"]:hover {{ background: {css(t.row_hover)}; color: {t.text}; }}
QPushButton[variant="quick"]:pressed {{ background: {css(t.accent_soft)}; }}
QPushButton[variant="quick"]:focus {{ border: 1px solid {t.accent}; }}
QPushButton[variant="quick"]:disabled {{ background: transparent; border-color: transparent; color: {t.text_disabled}; }}
QPushButton[variant="pivot"] {{ background: transparent; border: 1px solid transparent; border-radius: 6px;
                              padding: 5px 10px 8px 10px; color: {t.text3}; }}
QPushButton[variant="pivot"]:hover {{ color: {t.text}; }}
QPushButton[variant="pivot"]:focus {{ border: 1px solid {t.accent}; }}
QPushButton[variant="pivot"]:checked {{ color: {t.text}; font-weight: 600; }}
QPushButton[variant="toggle"] {{ background: transparent; border: 1px solid transparent; }}
QPushButton[variant="toggle"]:hover {{ background: {css(t.row_hover)}; }}
QPushButton[variant="toggle"]:checked {{ background: {css(t.accent_soft)}; }}
QPushButton[square="true"] {{ padding: 6px 8px; }}

#SettingGroup {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; }}
#SettingRow {{ background: transparent; border: 0; }}
#DropZone {{ background: {t.surface}; border: 0; }}
#ActionCard {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; }}
#ActionCard:hover {{ background: {t.surface_alt}; border: 1px solid {t.control_border}; }}
#ActionCard:focus {{ border: 1px solid {t.accent}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {t.text3}; border-radius: 4px;
                       background: {t.control}; }}
QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border: 1px solid {t.accent}; }}
QCheckBox::indicator:checked {{ background: {t.accent}; border: 1px solid {t.accent}; image: url({check}); }}
QCheckBox::indicator:disabled {{ background: {t.control_disabled}; border: 1px solid {t.divider}; }}
QCheckBox:disabled {{ color: {t.text_disabled}; }}
QCheckBox:focus {{ text-decoration: underline; }}
QPlainTextEdit {{ background: {t.control}; border: 1px solid {t.control_border}; border-radius: 6px; padding: 4px 6px;
                 selection-background-color: {t.accent}; selection-color: {t.on_accent}; }}
QPlainTextEdit:focus {{ border: 1px solid {t.accent}; }}
#ModelRow {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px; }}
#ModelRow[current="true"] {{ border: 1px solid {t.accent}; }}
#ChoiceCard {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px; }}
#ChoiceCard:hover {{ border: 1px solid {t.control_border}; }}
#ChoiceCard:focus {{ border: 2px solid {t.accent}; }}
#ChoiceCard[selected="true"] {{ background: {css(t.accent_soft)}; border: 1px solid {t.accent}; }}
#FindBar {{ background: transparent; border-top: 1px solid {t.divider}; }}
QLabel[role="badge"] {{ font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 9px;
                       background: {css(t.accent_soft)}; color: {t.text}; }}
QLabel[role="ok"] {{ font-size: 12px; font-weight: 600; color: {t.success}; }}
QLabel[role="warn"] {{ font-size: 12px; color: {t.warning}; }}

QLineEdit {{ background: {t.control}; border: 1px solid {t.control_border};
            border-bottom: 1px solid {t.text3}; border-radius: 6px; padding: 6px 10px;
            selection-background-color: {t.accent}; selection-color: {t.on_accent}; }}
QLineEdit:focus {{ border: 1px solid {t.control_border}; border-bottom: 2px solid {t.accent}; }}
QLineEdit:disabled {{ background: {t.control_disabled}; color: {t.text_disabled};
                      border-bottom: 1px solid {t.divider}; }}

QComboBox {{ background: {t.control}; border: 1px solid {t.control_border}; border-radius: 6px;
            padding: 6px 12px; min-height: 22px; }}
QComboBox:hover {{ background: {t.control_hover}; }}
QComboBox:focus, QComboBox:on {{ border: 1px solid {t.accent}; }}
QComboBox:disabled {{ background: {t.control_disabled}; color: {t.text_disabled};
                      border-color: {t.divider}; }}
QComboBox::drop-down {{ border: 0; width: 30px; }}
QComboBox::down-arrow {{ image: url({arrow}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {t.surface}; border: 1px solid {t.control_border};
                              border-radius: 8px; padding: 4px; selection-background-color: transparent;
                              selection-color: {t.text}; }}
QComboBox QAbstractItemView::item {{ padding: 7px 10px; border-radius: 5px; min-height: 22px; }}
QComboBox QAbstractItemView::item:hover {{ background: {css(t.row_hover)}; }}
QComboBox QAbstractItemView::item:selected {{ background: {css(t.accent_soft)}; color: {t.text}; }}

QMenu {{ background: {t.surface}; border: 1px solid {t.control_border}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 7px 28px 7px 12px; border-radius: 5px; margin: 1px 2px; }}
QMenu::item:selected {{ background: {css(t.accent_soft)}; }}
QMenu::item:disabled {{ color: {t.text_disabled}; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::separator {{ height: 1px; background: {t.divider}; margin: 4px 8px; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.control_border}; border-radius: 3px; min-height: 36px;
                              margin: 0 3px; }}
QScrollBar::handle:vertical:hover {{ background: {t.text3}; margin: 0 2px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ height: 0; }}

QProgressBar {{ background: {t.track}; border: 0; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}

QTextEdit {{ background: transparent; border: 0; selection-background-color: {t.accent};
            selection-color: {t.on_accent}; }}
QListView {{ background: transparent; border: 0; }}
QListWidget#ExportList, QListWidget#IssueList {{ background: {t.surface}; border: 1px solid {t.border};
    border-radius: 8px; padding: 4px; outline: 0; }}
QListWidget#ExportList::item, QListWidget#IssueList::item {{ padding: 7px 10px; border-radius: 6px; color: {t.text}; }}
QListWidget#ExportList::item:hover, QListWidget#IssueList::item:hover {{ background: {css(t.row_hover)}; }}
QListWidget#ExportList::item:selected, QListWidget#IssueList::item:selected {{ background: {css(t.accent_soft)};
    color: {t.text}; }}
QListWidget#ExportList::item:disabled {{ color: {t.text_disabled}; }}
#NamesTable {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; outline: 0;
    selection-background-color: transparent; selection-color: {t.text}; }}
#NamesTable::item {{ padding: 4px 8px; border: 0; }}
#NamesTable::item:selected {{ background: {css(t.accent_soft)}; color: {t.text}; }}
#NamesTable QLineEdit {{ padding: 2px 7px; }}
#NamesTable QHeaderView, #NamesTable QHeaderView::section {{ background: transparent; border: 0; color: {t.text3};
    font-size: 12px; font-weight: 600; padding: 0 3px; }}
#NamesTable::indicator {{ width: 16px; height: 16px; border: 1px solid {t.text3}; border-radius: 4px;
    background: {t.control}; }}
#NamesTable::indicator:checked {{ background: {t.accent}; border: 1px solid {t.accent}; image: url({check}); }}
#ReviewTable {{ background: transparent; border: 0; outline: 0; }}
#ReviewTable {{ selection-background-color: transparent; selection-color: {t.text}; }}
#TranslationTable {{ background: transparent; border: 0; outline: 0; }}
#TranslationTable::item {{ padding: 7px 8px; color: {t.text}; border-bottom: 1px solid {t.divider}; }}
#TranslationTable::item:selected {{ background: transparent; color: {t.text}; }}
#LineEditor {{ background: {t.surface}; border: 1px solid {t.accent}; border-radius: 6px; padding: 2px 4px; }}
#PlayerBar {{ background: transparent; border-top: 1px solid {t.border}; }}
#ReviewBanner {{ background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 8px; }}
#OnlinePanel, #RecordPanel {{ background: transparent; border: 0; border-top: 1px solid {t.divider}; }}
#SaveBar {{ background: {css(t.accent_soft)}; border-radius: 8px; }}
QSlider::groove:horizontal {{ height: 4px; background: {t.control_border}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 2px; margin-left: 2px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
    background: {t.accent}; border: 2px solid {t.surface}; }}
QSlider::handle:horizontal:hover {{ background: {t.accent_hover}; }}
QSlider::handle:horizontal:focus {{ border: 2px solid {t.text}; }}
QSlider::groove:horizontal:disabled {{ background: {t.control_disabled}; }}
QSlider::sub-page:horizontal:disabled {{ background: {t.control_disabled}; }}
QSlider::handle:horizontal:disabled {{ background: {t.text_disabled}; }}

#Toast {{ background: {t.surface}; border: 1px solid {t.control_border}; border-radius: 10px; }}
#Toast QLabel {{ font-size: 14px; }}
#Floating {{ background: {t.surface}; border: 1px solid {t.control_border}; border-radius: 12px; }}

QDialog, QMessageBox {{ background: {t.window}; }}
QMessageBox {{ background: {t.surface}; }}
QMessageBox QLabel {{ font-size: 14px; }}
"""


class ThemeManager(QObject):
    """Holds the current appearance and applies it to the whole application."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.mode = "system"
        self.dark = False
        self.accent = QColor(DEFAULT_ACCENT)
        self.t = make_tokens(False, self.accent)
        self.font_family = "Segoe UI"
        self._asset_dir = Path(tempfile.gettempdir()) / "transcriptor-assets"

    def set_accent(self, choice: str):
        """'system' or a '#rrggbb' colour."""
        self.accent_choice = choice
        self.accent = system_accent() if choice == "system" else QColor(choice)
        self.apply()

    def start(self, app, mode: str, accent: str = "system"):
        self.font_family = pick_font_family()
        self.accent_choice = accent
        self.accent = system_accent() if accent == "system" else QColor(accent)
        app.styleHints().colorSchemeChanged.connect(lambda *_: self._on_system_change())
        self.set_mode(mode)

    def _on_system_change(self):
        if self.mode == "system":
            self.apply()

    def set_mode(self, mode: str):
        self.mode = mode if mode in ("system", "light", "dark") else "system"
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "setColorScheme"):           # Qt >= 6.8: also fixes native bits
            hints.setColorScheme({"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark
                                  }.get(self.mode, Qt.ColorScheme.Unknown))
        self.apply()

    def apply(self):
        app = QGuiApplication.instance()
        if self.mode == "system":
            self.dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        else:
            self.dark = self.mode == "dark"
        self.t = make_tokens(self.dark, self.accent)
        arrow = icons.write_support_icons(self._asset_dir, self.t.text2)
        check = icons.write_support_icons(self._asset_dir, self.t.on_accent, "check")
        qss = build_qss(self.t, self.font_family, arrow, check)
        if qss != app.styleSheet():                    # half a second of work: not for the same look again
            app.setStyleSheet(qss)
        self._apply_palette(app)
        self.changed.emit()

    def _apply_palette(self, app):
        t, pal = self.t, QPalette()
        for role, color in (
            (QPalette.Window, t.window), (QPalette.WindowText, t.text), (QPalette.Base, t.surface),
            (QPalette.AlternateBase, t.surface_alt), (QPalette.Text, t.text),
            (QPalette.Button, t.control), (QPalette.ButtonText, t.text),
            (QPalette.ToolTipBase, t.surface), (QPalette.ToolTipText, t.text),
            (QPalette.Highlight, t.accent), (QPalette.HighlightedText, t.on_accent),
            (QPalette.PlaceholderText, t.text3), (QPalette.Link, t.accent),
        ):
            pal.setColor(role, QColor(color))
        app.setPalette(pal)


theme = ThemeManager()
