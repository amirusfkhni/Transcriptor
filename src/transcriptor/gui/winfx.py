"""Desktop polish: a themed title bar and a taskbar identity on Windows, staying awake and
showing a file in its folder on Windows and macOS."""

import ctypes
import queue
import sys
import threading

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
_ES_DISPLAY_REQUIRED = 0x00000002


_caffeinate = None                    # macOS: the `caffeinate` process holding off sleep
_screen = False                       # ...and whether it keeps the screen on too
_wanted = (False, False)              # what keep_awake() was last asked for
_holding: set = set()                 # downloads that keep the computer awake as well


def awake_while(what: str, on: bool) -> None:
    """Also stay awake for *what* (a download), whatever starts or ends meanwhile. GUI thread only."""
    (_holding.add if on else _holding.discard)(what)
    keep_awake(*_wanted)


def keep_awake(on: bool, screen: bool = False) -> None:
    """Stop the computer from going to sleep while a batch runs (the screen may still turn off). While
    recording the screen stays on too: many laptops on battery sleep soon after it goes dark.
    Must be called from the GUI thread, which lives as long as the app."""
    global _caffeinate, _screen, _wanted
    _wanted = (on, screen)
    on, screen = on or bool(_holding), on and screen
    if sys.platform == "darwin":
        import os
        import subprocess
        if _caffeinate is not None and (not on or screen != _screen):
            _caffeinate.terminate()
            try:
                _caffeinate.wait(2)
            except subprocess.TimeoutExpired:
                _caffeinate.kill()
            _caffeinate = None
        _screen = screen
        if on and (_caffeinate is None or _caffeinate.poll() is not None):
            try:     # -i: no idle sleep; -w: lets go by itself if the app ever quits without saying so
                _caffeinate = subprocess.Popen(["/usr/bin/caffeinate", "-di" if screen else "-i", "-w", str(os.getpid())],
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                _caffeinate = None
    if sys.platform == "win32":
        try:
            flags = _ES_CONTINUOUS | (_ES_SYSTEM_REQUIRED if on else 0) | (_ES_DISPLAY_REQUIRED if on and screen else 0)
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
        except (OSError, AttributeError):
            pass


def animations_on() -> bool:
    """False when the system is set to show no animations (Windows: Settings › Accessibility › Visual
    effects; Mac: System Settings › Accessibility › Display › Reduce motion)."""
    if sys.platform == "darwin":
        from .. import macos
        return not macos.reduce_motion()
    if sys.platform == "win32":
        try:
            on = ctypes.c_int(1)
            ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)   # SPI_GETCLIENTAREAANIMATION
            return bool(on.value)
        except (OSError, AttributeError):
            pass
    return True


def reveal(path) -> None:
    """Open the folder that holds *path* with the file selected (Explorer on Windows, the
    Finder on a Mac)."""
    import subprocess
    from pathlib import Path

    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    path = Path(path)
    if sys.platform == "win32" and path.exists():
        subprocess.Popen(["explorer", "/select,", str(path)])
    elif sys.platform == "darwin" and path.exists():
        subprocess.Popen(["/usr/bin/open", "-R", str(path)])
    else:
        folder = path if path.is_dir() else path.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class TaskbarProgress:
    """Progress on the app's taskbar button (Windows 7+), through the ITaskbarList3 COM
    interface called with plain ctypes. Does nothing anywhere else, or if COM refuses.

    The COM object lives on its own single-threaded-apartment thread: the GUI thread may
    already be in the multithreaded apartment, where ITaskbarList3 can't be reached."""

    NONE, INDETERMINATE, NORMAL, ERROR, PAUSED = 0, 1, 2, 4, 8

    def __init__(self, window):
        self._obj = None
        self.error = None                     # why COM refused, for diagnostics
        if sys.platform != "win32":
            return
        self._hwnd = ctypes.c_void_p(int(window.winId()))
        self._jobs = queue.Queue()
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), name="taskbar", daemon=True).start()
        ready.wait(3)

    def _run(self, ready):
        try:
            self._create()
        except (OSError, AttributeError, ValueError) as exc:
            self.error, self._obj = exc, None
        finally:
            ready.set()
        while True:
            job = self._jobs.get()
            while not self._jobs.empty():        # only the latest state matters
                self._jobs.task_done()
                job = self._jobs.get()
            try:
                if self._obj:
                    self._apply(*job)
            except (OSError, ValueError) as exc:
                self.error = exc
            finally:
                self._jobs.task_done()

    def _create(self):
        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort),
                        ("d", ctypes.c_ubyte * 8)]

        def guid(text):
            g = GUID()
            ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
            return g

        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx(None, 0x2)                               # COINIT_APARTMENTTHREADED
        ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong,
                                           ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        ole32.CoCreateInstance.restype = ctypes.c_long
        clsid = guid("{56FDF344-FD6D-11d0-958A-006097C9A090}")        # TaskbarList
        iid = guid("{ea1afb91-9e28-4b86-90e9-9e9f8a5eefaf}")          # ITaskbarList3
        obj = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 0x1, ctypes.byref(iid), ctypes.byref(obj))
        if hr < 0 or not obj.value:
            raise OSError(f"CoCreateInstance failed: 0x{hr & 0xFFFFFFFF:08X}")
        self._obj = obj
        hr = self._call(3, ())                                        # HrInit
        if hr < 0:
            self._obj = None
            raise OSError(f"HrInit failed: 0x{hr & 0xFFFFFFFF:08X}")

    def _call(self, index, args):
        """Call vtable slot *index* (IUnknown 0-2, ITaskbarList 3-7, 2: 8, 3: 9-...)."""
        vtable = ctypes.cast(self._obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        types = [type(a) for a in args]
        proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)
        return proto(vtable[index])(self._obj, *args)

    def _apply(self, fraction, state):
        hr = self._call(10, (self._hwnd, ctypes.c_int(state)))                       # SetProgressState
        if hr >= 0 and state in (self.NORMAL, self.ERROR, self.PAUSED):
            done = ctypes.c_ulonglong(int(max(0.0, min(fraction, 1.0)) * 1000))
            hr = self._call(9, (self._hwnd, done, ctypes.c_ulonglong(1000)))         # SetProgressValue
        if hr < 0:
            raise OSError(f"Taskbar call failed: 0x{hr & 0xFFFFFFFF:08X}")

    def set(self, fraction: float, state: int = NORMAL):
        if self._obj:
            self._jobs.put((fraction, state))

    def clear(self):
        self.set(0.0, self.NONE)

    def wait(self):
        """Block until every update so far has reached the taskbar (for tests)."""
        if self._obj:
            self._jobs.join()
