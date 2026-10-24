"""Render the app logo into assets/icon.svg, assets/icon.png and a multi-size assets/icon.ico.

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


def render(size: int) -> Image.Image:
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(APP_LOGO_SVG.encode())).render(painter, QRectF(0, 0, size, size))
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
    print("wrote", ", ".join(p.name for p in sorted(assets.glob("icon.*"))))


if __name__ == "__main__":
    main()
