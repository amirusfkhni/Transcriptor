"""Vector icons drawn as SVG on a 24x24 grid (one stroke weight, rounded caps).

Everything is rendered through QtSvg and recoloured on demand, so icons stay
crisp at any DPI and follow the light/dark theme.
"""

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_STROKE = 'fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"'
_FILL = 'fill="{c}" stroke="none"'

# name -> (style, svg shapes)
_ICONS = {
    "mic":         (_STROKE, '<rect x="9" y="3.5" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3"/>'),
    "plus":        (_STROKE, '<path d="M12 5v14M5 12h14"/>'),
    "close":       (_STROKE, '<path d="M6 6l12 12M18 6L6 18"/>'),
    "check":       (_STROKE, '<path d="M5 12.5l4.5 4.5L19 7.5"/>'),
    "chevron-down": (_STROKE, '<path d="M6 9.5l6 6 6-6"/>'),
    "folder":      (_STROKE, '<path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2.5h7.5A2.5 2.5 0 0 1 21 10v7.5'
                              'a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z"/>'),
    "folder-tree": (_STROKE, '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H8l1.5 2H13a1.5 1.5 0 0 1 1.5 1.5V10"/>'
                             '<path d="M3 6.5V16a1.5 1.5 0 0 0 1.5 1.5H8M8 11h4.5M8 17.5h4.5"/>'
                             '<rect x="12.5" y="8.5" width="8.5" height="5" rx="1.5"/>'
                             '<rect x="12.5" y="15" width="8.5" height="5" rx="1.5"/>'),
    "file-audio":  (_STROKE, '<path d="M6.5 3h7L19 8.5V19a2 2 0 0 1-2 2H6.5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/>'
                             '<path d="M13.5 3v5.5H19M9 17v-4M12 18v-6M15 16.5v-3"/>'),
    "sliders":     (_STROKE, '<path d="M4 7h8M18 7h2M4 17h2M12 17h8"/>'
                             '<circle cx="15" cy="7" r="2.5"/><circle cx="9" cy="17" r="2.5"/>'),
    "play":        (_FILL,   '<path d="M8 5.6v12.8a1 1 0 0 0 1.5.86l10.2-6.4a1 1 0 0 0 0-1.72L9.5 4.74A1 1 0 0 0 8 5.6z"/>'),
    "pause":       (_FILL,   '<rect x="6.5" y="5.5" width="4" height="13" rx="1.6"/>'
                             '<rect x="13.5" y="5.5" width="4" height="13" rx="1.6"/>'),
    "back-5":      (_STROKE, '<path d="M4.5 12a7.5 7.5 0 1 0 2.4-5.5"/><path d="M4.5 3.8v4h4"/>'
                             '<path d="M13.6 9H11l-.4 3.1a2.2 2.2 0 1 1-.2 3.1"/>'),
    "forward-5":   (_STROKE, '<path d="M19.5 12a7.5 7.5 0 1 1-2.4-5.5"/><path d="M19.5 3.8v4h-4"/>'
                             '<path d="M13.6 9H11l-.4 3.1a2.2 2.2 0 1 1-.2 3.1"/>'),
    "repeat":      (_STROKE, '<path d="M4 11V9.5A2.5 2.5 0 0 1 6.5 7H19M16 4l3 3-3 3"/>'
                             '<path d="M20 13v1.5a2.5 2.5 0 0 1-2.5 2.5H5M8 20l-3-3 3-3"/>'),
    "restart":     (_STROKE, '<path d="M4 12a8 8 0 1 1 2.6 5.9"/><path d="M4 19v-5.2h5.2"/>'),
    "stop":        (_FILL,   '<rect x="6.5" y="6.5" width="11" height="11" rx="2.2"/>'),
    "trash":       (_STROKE, '<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l.8 11.2a2 2 0 0 0 2 1.8h5.4a2 2 0 0 0 2-1.8L17.5 7"/>'
                             '<path d="M10 11v5M14 11v5"/>'),
    "copy":        (_STROKE, '<rect x="9" y="9" width="11" height="11" rx="2.2"/>'
                             '<path d="M5.5 15H5a2 2 0 0 1-2-2V5.5a2 2 0 0 1 2-2H12.5a2 2 0 0 1 2 2V6"/>'),
    "more":        (_FILL,   '<circle cx="5.5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/>'
                             '<circle cx="18.5" cy="12" r="1.8"/>'),
    "arrow-up":    (_STROKE, '<path d="M12 19V5M6 11l6-6 6 6"/>'),
    "arrow-down":  (_STROKE, '<path d="M12 5v14M6 13l6 6 6-6"/>'),
    "to-top":      (_STROKE, '<path d="M5 4.5h14M12 20V9M6.5 14.5L12 9l5.5 5.5"/>'),
    "to-bottom":   (_STROKE, '<path d="M5 19.5h14M12 4v11M6.5 9.5L12 15l5.5-5.5"/>'),
    "upload":      (_STROKE, '<path d="M12 15.5V4.5M7 9.5l5-5 5 5M4.5 15v2.5a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V15"/>'),
    "info":        (_STROKE, '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.8v.01"/>'),
    "alert":       (_STROKE, '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.2v.01"/>'),
    "minus":       (_STROKE, '<path d="M6 12h12"/>'),
    "circle":      (_STROKE, '<circle cx="12" cy="12" r="8"/>'),
    "clock":       (_STROKE, '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/>'),
    "sun":         (_STROKE, '<circle cx="12" cy="12" r="4"/>'
                             '<path d="M12 2.8v2M12 19.2v2M2.8 12h2M19.2 12h2M5.5 5.5l1.4 1.4M17.1 17.1l1.4 1.4'
                             'M18.5 5.5l-1.4 1.4M6.9 17.1l-1.4 1.4"/>'),
    "moon":        (_STROKE, '<path d="M20 14.2A8.2 8.2 0 0 1 9.8 4a8.2 8.2 0 1 0 10.2 10.2z"/>'),
    "monitor":     (_STROKE, '<rect x="3" y="4.5" width="18" height="12" rx="2"/><path d="M8.5 20h7M12 16.5V20"/>'),
    "search":      (_STROKE, '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>'),
    "download":    (_STROKE, '<path d="M12 4.5v11M7 10.5l5 5 5-5M4.5 15v2.5a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V15"/>'),
    "external":    (_STROKE, '<path d="M14 4.5h5.5V10M19.5 4.5L11 13"/>'
                             '<path d="M18 14v3.5a2 2 0 0 1-2 2H6.5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2H10"/>'),
    "cpu":         (_STROKE, '<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx=".8"/>'
                             '<path d="M9.5 3v3M14.5 3v3M9.5 18v3M14.5 18v3M3 9.5h3M3 14.5h3M18 9.5h3M18 14.5h3"/>'),
    "box":         (_STROKE, '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>'),
    "globe":       (_STROKE, '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>'),
    "edit":        (_STROKE, '<path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/>'),
    "link":        (_STROKE, '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/>'
                             '<path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>'),
    "text-size":   (_STROKE, '<path d="M3.5 18l5-12 5 12M5.3 14h6.4M14.5 18l3.25-7.5L21 18M15.6 15.5h4.3"/>'),
    "flag":        (_STROKE, '<path d="M5.5 21V4M5.5 4.5h11l-2.5 4 2.5 4h-11"/>'),
    "eye-off":     (_STROKE, '<path d="M4 4l16 16M10 5.2A9.600 9.600 0 0 1 12 5c4.900 0 8.200 4 9 7a12 12 0 0 1-2.700 4.300'
                             'M6.400 7.300A12 12 0 0 0 3 12c.8 3 4.100 7 9 7 1.600 0 3-.4 4.200-1.100"/>'
                             '<path d="M10 10.200a2.800 2.800 0 0 0 3.900 3.900"/>'),
    "scissors":    (_STROKE, '<circle cx="6.5" cy="6.5" r="2.5"/><circle cx="6.5" cy="17.5" r="2.5"/>'
                             '<path d="M8.6 8l11 9.5M8.6 16l11-9.5"/>'),
    "wand":        (_STROKE, '<path d="M4 20L15 9M13 7l2 2M17 3v3M15.5 4.5h3M20 8v3M18.5 9.5h3"/>'),
    "undo":        (_STROKE, '<path d="M9 14L4.5 9.5 9 5"/><path d="M4.5 9.5H14a5.5 5.5 0 0 1 0 11h-3"/>'),
    "redo":        (_STROKE, '<path d="M15 14l4.5-4.5L15 5"/><path d="M19.5 9.5H10a5.5 5.5 0 0 0 0 11h3"/>'),
    "sparkle":     (_STROKE, '<path d="M12 3.5l1.9 5.1 5.1 1.9-5.1 1.9L12 17.5l-1.9-5.1L5 10.5l5.1-1.9z"/>'
                             '<path d="M18.5 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>'),
    "gear":        (_STROKE, '<circle cx="12" cy="12" r="3.1"/><path d="M19.1 14.6a1.5 1.5 0 0 0 .3 1.7l.1.1a1.8 1.8 0 0 1-2.6 '
                             '2.600l-.1-.1a1.5 1.5 0 0 0-2.5 1.100v.2a1.8 1.8 0 0 1-3.7 0v-.1a1.5 1.5 0 0 0-2.6-1.100l-.1.1a1.8 '
                             '1.8 0 1 1-2.6-2.600l.1-.1a1.5 1.5 0 0 0-1.1-2.500h-.2a1.8 1.8 0 0 1 0-3.700h.1a1.5 1.5 0 0 0 1.1-2.600l'
                             '-.1-.1a1.8 1.8 0 1 1 2.6-2.600l.1.1a1.5 1.5 0 0 0 2.5-1.100v-.2a1.8 1.8 0 0 1 3.7 0v.1a1.5 1.5 0 0 0 '
                             '2.6 1.100l.1-.1a1.8 1.8 0 1 1 2.6 2.600l-.1.1a1.5 1.5 0 0 0 1.1 2.500h.2a1.8 1.8 0 0 1 0 3.700h-.1a1.5 '
                             '1.5 0 0 0-1.4.9z"/>'),
    "library":     (_STROKE, '<rect x="3.5" y="4" width="4.5" height="16" rx="1.2"/><rect x="8" y="4" width="4.5" height="16" rx="1.2"/>'
                             '<path d="M14.9 5.600l2.7-.7a1 1 0 0 1 1.2.7l3 12.500a1 1 0 0 1-.7 1.200l-2.7.7a1 1 0 0 1-1.2-.7l-3-12.500a1 1 0 0 1 .7-1.200z"/>'),
    "chat":        (_STROKE, '<path d="M5.5 4.500h13a2 2 0 0 1 2 2v8.500a2 2 0 0 1-2 2H12l-4.5 3.800V17h-2a2 2 0 0 1-2-2V6.500a2 2 0 0 1 2-2z"/>'
                             '<path d="M8 9h8M8 12.500h5"/>'),
    "wave":        (_STROKE, '<path d="M4 10.500v3M8 7.500v9M12 4.500v15M16 8v8M20 10.500v3"/>'),
    "video":       (_STROKE, '<rect x="3" y="6" width="12.5" height="12" rx="2.2"/><path d="M15.5 10.500l5-2.800v8.600l-5-2.8"/>'),
    "target":      (_STROKE, '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r=".8"/>'),
    "palette":     (_STROKE, '<path d="M12 3.500a8.5 8.5 0 0 0 0 17c1.3 0 1.9-.9 1.9-1.8 0-1.3-1-1.6-1-2.7 0-.9.7-1.5 1.7-1.500h2.200a3.7 3.7 0 0 0 '
                             '3.7-3.700c0-4-3.8-7.3-8.5-7.300z"/><circle cx="8" cy="11" r=".9"/><circle cx="11" cy="7.5" r=".9"/><circle cx="15.5" cy="8.5" r=".9"/>'),
    "arrow-left":  (_STROKE, '<path d="M19 12H5M11 5.5L4.5 12l6.5 6.5"/>'),
    "bug":         (_STROKE, '<rect x="7" y="8" width="10" height="12" rx="5"/><path d="M9 8a3 3 0 0 1 6 0M12 12v8'
                             'M3.5 13H7M17 13h3.5M4.5 8.5L7 10M19.5 8.5L17 10M4.5 18.5L7 17M19.5 18.5L17 17"/>'),
    "chevron-up":  (_STROKE, '<path d="M6 14.5l6-6 6 6"/>'),
    "github":      (_STROKE, '<path d="M9 19c-4 1.3-4-2-6-2.5m12 4.5v-3.2a2.8 2.8 0 0 0-.8-2.2c2.7-.3 5.5-1.3 '
                             '5.5-6a4.6 4.6 0 0 0-1.3-3.2 4.3 4.3 0 0 0-.1-3.200s-1-.3-3.3 1.300a11.3 11.3 0 0 0-6 '
                             '0C6.7 4.3 5.7 4.6 5.7 4.600a4.3 4.3 0 0 0-.1 3.200A4.6 4.6 0 0 0 4.3 11c0 4.6 2.8 '
                             '5.6 5.5 6a2.8 2.8 0 0 0-.8 2.200V21"/>'),
}

# The app logo: gradient tile, waveform above three lines of text.
APP_LOGO_SVG = """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#3B82F6"/><stop offset="1" stop-color="#7C4DFF"/>
  </linearGradient></defs>
  <rect x="8" y="8" width="240" height="240" rx="56" fill="url(#g)"/>
  <g fill="#FFFFFF">
    <rect x="52"  y="78" width="16" height="44" rx="8"/>
    <rect x="82"  y="58" width="16" height="84" rx="8"/>
    <rect x="112" y="40" width="16" height="120" rx="8"/>
    <rect x="142" y="62" width="16" height="76" rx="8"/>
    <rect x="172" y="76" width="16" height="48" rx="8"/>
    <rect x="202" y="90" width="16" height="20" rx="8"/>
  </g>
  <g fill="#FFFFFF">
    <rect x="52" y="172" width="152" height="12" rx="6" opacity="0.95"/>
    <rect x="52" y="196" width="108" height="12" rx="6" opacity="0.7"/>
  </g>
</svg>
"""

_cache = {}


def _dpr() -> float:
    screen = QGuiApplication.primaryScreen()
    return max(2.0, screen.devicePixelRatio() if screen else 2.0)


def svg(name: str, color: str, stroke: float = 1.8) -> bytes:
    style, shapes = _ICONS[name]
    attrs = style.format(c=color, w=stroke)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" {attrs}>'
            f'{shapes}</svg>').encode()


def _render(data: bytes, size: int) -> QPixmap:
    dpr = _dpr()
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.transparent)
    painter = QPainter(px)
    painter.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(data)).render(painter, QRectF(0, 0, size, size))
    painter.end()
    return px


def pixmap(name: str, color: str, size: int = 18, stroke: float = 1.8) -> QPixmap:
    key = ("px", name, color, size, stroke)
    if key not in _cache:
        _cache[key] = _render(svg(name, color, stroke), size)
    return _cache[key]


def pixmap_beside_text(name: str, color: str, size: int, gap: int) -> QPixmap:
    """The icon with *gap* empty pixels after it: button styles put the text right against it."""
    key = ("gap", name, color, size, gap)
    if key not in _cache:
        dpr = _dpr()
        wide = QPixmap(int((size + gap) * dpr), int(size * dpr))
        wide.setDevicePixelRatio(dpr)
        wide.fill(Qt.transparent)
        p = QPainter(wide)
        p.drawPixmap(0, 0, pixmap(name, color, size))
        p.end()
        _cache[key] = wide
    return _cache[key]


def icon(name: str, color: str, size: int = 18, stroke: float = 1.8) -> QIcon:
    return QIcon(pixmap(name, color, size, stroke))


def app_icon() -> QIcon:
    ic = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(_render(APP_LOGO_SVG.encode(), size))
    return ic


def write_support_icons(folder: Path, color: str, name: str = "chevron-down") -> Path:
    """PNGs that the stylesheet references by file path (e.g. combo arrows). The colour is
    part of the file name: Qt caches stylesheet images by path, so a theme switch needs a new one."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}-{color.lstrip('#').lower()}.png"
    if path.exists():
        return path
    img = QImage(48, 48, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(svg(name, color, 2.2 if name == "chevron-down" else 3.0))).render(painter, QRectF(0, 0, 48, 48))
    painter.end()
    img.save(str(path))
    return path
