"""Application entry point for the desktop app."""

import sys
import traceback
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from .. import APP_NAME, core
from ..config import AppConfig, config_dir
from . import icons, winfx
from .main_window import MainWindow
from .theme import theme


def create_app(argv=None):
    winfx.set_app_user_model_id("amirusfkhni.Transcriptor")
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("amirusfkhni")
    app.setStyle("Fusion")              # a neutral base that our stylesheet fully controls
    app.setWindowIcon(icons.app_icon())
    return app


def install_crash_handler():
    """Log unexpected errors to %APPDATA%/Transcriptor/error.log and tell the user."""
    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            (config_dir() / "error.log").write_text(text, encoding="utf-8")
        except OSError:
            pass
        sys.__excepthook__(exc_type, exc, tb)
        if QApplication.instance():
            QMessageBox.critical(
                None, APP_NAME,
                f"Something went wrong:\n\n{exc}\n\nDetails were saved to:\n{config_dir() / 'error.log'}")
    sys.excepthook = hook


def smoke_test() -> int:
    """Start the whole stack headlessly and exit; used by CI to vet the built .exe."""
    try:
        import av  # noqa: F401
        import ctranslate2  # noqa: F401
        import faster_whisper  # noqa: F401
        import onnxruntime  # noqa: F401

        app = create_app([])
        theme.start(app, "system", "system")
        window = MainWindow(AppConfig())
        window.show()
        QTimer.singleShot(800, app.quit)
        app.exec()
        return 0
    except Exception:
        try:
            (config_dir() / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        return 1


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--smoke-test" in argv:
        return smoke_test()
    app = create_app(argv)
    install_crash_handler()
    cfg = AppConfig.load()
    theme.start(app, cfg.theme, cfg.accent)
    app.setFont(QFont(theme.font_family, 10))

    paths = [Path(a) for a in argv[1:] if Path(a).exists()]
    files = []
    for p in paths:                      # "Open with Transcriptor" / drag onto the .exe
        files += core.find_media_files(p) if p.is_dir() else ([p] if core.is_media(p) else [])
    window = MainWindow(cfg, files)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
