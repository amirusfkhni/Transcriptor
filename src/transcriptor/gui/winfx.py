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


class TaskbarProgress:
    """Progress on the app's taskbar button (Windows 7+), through the ITaskbarList3 COM
    interface called with plain ctypes. Does nothing anywhere else, or if COM refuses."""

    NONE, INDETERMINATE, NORMAL, ERROR, PAUSED = 0, 1, 2, 4, 8

    def __init__(self, window):
        self._window = window
        self._obj = None
        self.error = None                     # why COM refused, for diagnostics
        if sys.platform != "win32":
            return
        try:
            class GUID(ctypes.Structure):
                _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort),
                            ("d", ctypes.c_ubyte * 8)]

            def guid(text):
                g = GUID()
                ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
                return g

            ole32 = ctypes.windll.ole32
            ole32.CoInitialize(None)                                  # harmless if already done
            ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong,
                                               ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            ole32.CoCreateInstance.restype = ctypes.c_long
            clsid = guid("{56FDF344-FD6D-11d0-958A-006097C9A090}")    # TaskbarList
            iid = guid("{ea1afb91-9e28-4b86-90e9-9e9f8a5eee84}")      # ITaskbarList3
            obj = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 0x1 | 0x4,   # in-process or local
                                        ctypes.byref(iid), ctypes.byref(obj))
            if hr < 0 or not obj.value:
                raise OSError(f"CoCreateInstance failed: 0x{hr & 0xFFFFFFFF:08X}")
            self._obj = obj
            hr = self._call(3, ())                                    # HrInit
            if hr < 0:
                raise OSError(f"HrInit failed: 0x{hr & 0xFFFFFFFF:08X}")
        except (OSError, AttributeError, ValueError) as exc:
            self.error = exc
            self._obj = None

    def _call(self, index, args):
        """Call vtable slot *index* (IUnknown 0-2, ITaskbarList 3-7, 2: 8, 3: 9-...)."""
        vtable = ctypes.cast(self._obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        types = [type(a) for a in args]
        proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)
        return proto(vtable[index])(self._obj, *args)

    def _hwnd(self):
        return ctypes.c_void_p(int(self._window.winId()))

    def set(self, fraction: float, state: int = NORMAL):
        if not self._obj:
            return
        try:
            self._call(10, (self._hwnd(), ctypes.c_int(state)))                      # SetProgressState
            if state in (self.NORMAL, self.ERROR, self.PAUSED):
                done = ctypes.c_ulonglong(int(max(0.0, min(fraction, 1.0)) * 1000))
                self._call(9, (self._hwnd(), done, ctypes.c_ulonglong(1000)))        # SetProgressValue
        except (OSError, ValueError):
            pass

    def clear(self):
        self.set(0.0, self.NONE)
