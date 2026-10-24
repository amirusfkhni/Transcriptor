"""Windows-only polish: make the native title bar follow the app's theme."""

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
