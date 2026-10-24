"""Windows-only polish: a themed title bar, a taskbar identity, staying awake."""

import ctypes
import sys

_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36


def _colorref(hex_color: str) -> int:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r | (g << 8) | (b << 16)


def style_titlebar(window, dark: bool, caption: str, text: str) -> None:
    """Dark/light title bar tinted to match the window background (Windows 11)."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(window.winId())
        dwm = ctypes.windll.dwmapi

        def put(attr, value):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))

        put(_DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if dark else 0)
        put(_DWMWA_CAPTION_COLOR, _colorref(caption))
        put(_DWMWA_TEXT_COLOR, _colorref(text))
    except (OSError, AttributeError, ValueError):
        pass          # older Windows: keep the default title bar


def set_app_user_model_id(app_id: str) -> None:
    """Give the process its own taskbar identity (own icon, not python.exe's)."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except (OSError, AttributeError):
            pass


_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001


def keep_awake(on: bool) -> None:
    """Stop Windows from going to sleep while a batch runs (the screen may still turn off).
    Must be called from the GUI thread, which lives as long as the app."""
    if sys.platform == "win32":
        try:
            flags = _ES_CONTINUOUS | (_ES_SYSTEM_REQUIRED if on else 0)
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
        except (OSError, AttributeError):
            pass


def reveal(path) -> None:
    """Open the folder that holds *path* with the file selected (Explorer on Windows)."""
    import subprocess
    from pathlib import Path

    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    path = Path(path)
    if sys.platform == "win32" and path.exists():
        subprocess.Popen(["explorer", "/select,", str(path)])
    else:
        folder = path if path.is_dir() else path.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
