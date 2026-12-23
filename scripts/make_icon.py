"""Render the app logo into assets/icon.svg, assets/icon.png, a multi-size assets/icon.ico and the
Mac app's assets/icon.icns.

    python scripts/make_icon.py
"""

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

from transcriptor.gui.icons import APP_LOGO_SVG  # noqa: E402


def render(size: int, scale: float = 1.0) -> Image.Image:
    """The logo on a transparent square; *scale* < 1 leaves a margin around it."""
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    side = size * scale
    QSvgRenderer(QByteArray(APP_LOGO_SVG.encode())).render(
        painter, QRectF((size - side) / 2, (size - side) / 2, side, side))
    painter.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    image.save(buf, "PNG")
    return Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA")


def main():
    QGuiApplication([])
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "icon.svg").write_text(APP_LOGO_SVG.strip() + "\n", encoding="utf-8")
    render(512).save(assets / "icon.png")
    sizes = [16, 24, 32, 48, 64, 128, 256]
    render(256).save(assets / "icon.ico", sizes=[(s, s) for s in sizes])
    # macOS draws app icons on a grid where the rounded square is 824 of 1024 points wide; the
    # logo's own square is 240 of 256, so scale it to match the other icons in the Dock.
    render(1024, (824 / 1024) / (240 / 256)).save(assets / "icon.icns")
    print("wrote", ", ".join(p.name for p in sorted(assets.glob("icon.*"))))


if __name__ == "__main__":
    main()
