"""Working beside other programs: one shortcut that is heard everywhere, and typing into the
program in front. Windows and macOS each have their own way; both are kept thin here, behind
Hotkey, front(), obstacle() and type_text()."""

import contextlib
import ctypes
import os
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable

from . import macos

ACCESSIBILITY_SETTINGS = macos.SETTINGS + "Privacy_Accessibility"
WIN = "Win"                                  # the Windows key, and Command on a Mac
MODIFIERS = ("Ctrl", "Alt", "Shift", WIN)


class ShortcutTaken(RuntimeError):
    """Another program (or the system) already uses these keys."""


def available() -> bool:
    return sys.platform in ("win32", "darwin")


# --------------------------------------------------------------------------- #
# The shortcut: "Ctrl+Alt+Space", by the names printed on the keys
# --------------------------------------------------------------------------- #
_WIN_KEYS = {"Space": 0x20, "Insert": 0x2D, "Home": 0x24, "End": 0x23, "PageUp": 0x21, "PageDown": 0x22, "Pause": 0x13,
             **{f"F{n}": 0x6F + n for n in range(1, 25)}, **{c: ord(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}}
_MAC_KEYS = {"Space": 0x31, "Home": 0x73, "End": 0x77, "PageUp": 0x74, "PageDown": 0x79,
             **dict(zip((f"F{n}" for n in range(1, 21)), (0x7A, 0x78, 0x63, 0x76, 0x60, 0x61, 0x62, 0x64, 0x65, 0x6D, 0x67,
                                                          0x6F, 0x69, 0x6B, 0x71, 0x6A, 0x40, 0x4F, 0x50, 0x5A), strict=True)),
             **dict(zip("ASDFHGZXCV", range(10), strict=True)), "B": 0x0B, "Q": 0x0C, "W": 0x0D, "E": 0x0E, "R": 0x0F,
             "Y": 0x10, "T": 0x11, "1": 0x12, "2": 0x13, "3": 0x14, "4": 0x15, "6": 0x16, "5": 0x17, "9": 0x19, "7": 0x1A,
             "8": 0x1C, "0": 0x1D, "O": 0x1F, "U": 0x20, "I": 0x22, "P": 0x23, "L": 0x25, "J": 0x26, "K": 0x28,
             "N": 0x2D, "M": 0x2E}


@dataclass(frozen=True)
class Shortcut:
    keys: tuple                              # some of MODIFIERS, in that order
    key: str
    code: int = -1                           # the key's number on this keyboard, when it was pressed to choose it

    @classmethod
    def read(cls, text: str, code: int = -1) -> "Shortcut | None":
        """None when *text* isn't a shortcut that can be used everywhere: it takes Ctrl, Alt or Win
        (Command), or a key that types nothing."""
        *mods, key = text.split("+")
        ok = key in _WIN_KEYS and set(mods) <= set(MODIFIERS) and (set(mods) - {"Shift"} or key[1:].isdigit() or key == "Pause")
        return cls(tuple(m for m in MODIFIERS if m in mods), key, code) if ok else None

    def __str__(self):
        return "+".join((*self.keys, self.key))

    def shown(self) -> str:
        if sys.platform == "darwin":
            return "".join({"Ctrl": "\u2303", "Alt": "\u2325", "Shift": "\u21e7", WIN: "\u2318"}[m] for m in self.keys) + self.key
        return " + ".join((*self.keys, self.key))

    def number(self) -> int:
        table = _MAC_KEYS if sys.platform == "darwin" else _WIN_KEYS
        return self.code if self.code >= 0 else table.get(self.key, -1)


def default_shortcut() -> str:
    """Free in most programs, and easy to hold. (On a Mac, Control-Option belongs to VoiceOver.)"""
    return "Ctrl+Shift+Space" if sys.platform == "darwin" else "Ctrl+Alt+Space"


# --------------------------------------------------------------------------- #
# Windows
# --------------------------------------------------------------------------- #
class _MouseInput(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32), ("mouseData", ctypes.c_uint32),
                ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class _KeyInput(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_uint16), ("wScan", ctypes.c_uint16), ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class _AnyInput(ctypes.Union):
    _fields_ = [("mi", _MouseInput), ("ki", _KeyInput)]       # the mouse's is the largest: it sets the size


class Input(ctypes.Structure):                                # INPUT: 40 bytes on 64-bit Windows
    _fields_ = [("type", ctypes.c_uint32), ("u", _AnyInput)]


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


class Message(ctypes.Structure):                              # MSG: 48 bytes on 64-bit Windows
    _fields_ = [("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint32), ("wParam", ctypes.c_size_t),
                ("lParam", ctypes.c_ssize_t), ("time", ctypes.c_uint32), ("pt", _Point)]


_KEYUP, _UNICODE = 0x2, 0x4
_WM_HOTKEY, _WM_QUIT = 0x312, 0x12
_NOTHING = 0xE8                                               # a key number no keyboard has
_HELD = (0x10, 0x11, 0x12, 0x5B, 0x5C)                        # Shift, Ctrl, Alt, both Windows keys
_DESKTOP = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd")


def _user32():
    lib = ctypes.WinDLL("user32", use_last_error=True)
    ptr, u32, i32 = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32
    for name, result, args in (
            ("RegisterHotKey", i32, [ptr, i32, u32, u32]), ("UnregisterHotKey", i32, [ptr, i32]),
            ("GetMessageW", i32, [ctypes.POINTER(Message), ptr, u32, u32]),
            ("PeekMessageW", i32, [ctypes.POINTER(Message), ptr, u32, u32, u32]),
            ("PostThreadMessageW", i32, [u32, u32, ctypes.c_size_t, ctypes.c_ssize_t]),
            ("GetAsyncKeyState", ctypes.c_int16, [i32]), ("SendInput", u32, [u32, ctypes.POINTER(Input), i32]),
            ("GetForegroundWindow", ptr, []), ("GetWindowThreadProcessId", u32, [ptr, ctypes.POINTER(u32)]),
            ("GetClassNameW", i32, [ptr, ctypes.c_wchar_p, i32])):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    return lib


def key_events(text: str) -> list:
    """The Input for every UTF-16 unit of *text*, down and up: Unicode, whatever the keyboard."""
    raw = text.encode("utf-16-le", "surrogatepass")
    units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
    return [Input(1, _AnyInput(ki=_KeyInput(0, u, _UNICODE | up, 0, 0))) for u in units for up in (0, _KEYUP)]


def _press(lib, events: list) -> int:
    return lib.SendInput(len(events), (Input * len(events))(*events), ctypes.sizeof(Input)) if events else 0


def _raised(pid: int) -> bool:
    """Runs as administrator while we don't: Windows silently drops whatever we would type into it."""
    kernel, security = ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32")
    ptr, u32, i32 = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32
    kernel.OpenProcess.restype, kernel.OpenProcess.argtypes = ptr, [u32, i32, u32]
    kernel.GetCurrentProcess.restype, kernel.GetCurrentProcess.argtypes = ptr, []
    kernel.CloseHandle.restype, kernel.CloseHandle.argtypes = i32, [ptr]
    security.OpenProcessToken.restype = i32
    security.OpenProcessToken.argtypes = [ptr, u32, ctypes.POINTER(ptr)]
    security.GetTokenInformation.restype = i32
    security.GetTokenInformation.argtypes = [ptr, i32, ptr, u32, ctypes.POINTER(u32)]

    def elevated(process) -> bool:
        token, on, size = ptr(), u32(1), u32()
        if not process or not security.OpenProcessToken(process, 0x8, ctypes.byref(token)):          # TOKEN_QUERY
            return True                                       # not even that much may be asked
        security.GetTokenInformation(token, 20, ctypes.byref(on), 4, ctypes.byref(size))             # TokenElevation
        kernel.CloseHandle(token)
        return bool(on.value)
    if elevated(kernel.GetCurrentProcess()):
        return False
    process = kernel.OpenProcess(0x1000, 0, pid)              # PROCESS_QUERY_LIMITED_INFORMATION
    try:
        return elevated(process)
    finally:
        if process:
            kernel.CloseHandle(process)


class _WindowsHotkey:
    """RegisterHotKey, on a thread of its own that waits for Windows to call. Windows only tells of the
    press, so the key is watched for as long as it is held."""

    def __init__(self, shortcut: Shortcut, pressed: Callable, released: Callable, lib=None):
        self._lib, self._stop, self._thread_id = lib or _user32(), threading.Event(), 0
        ready, box = threading.Event(), []
        self._thread = threading.Thread(target=self._run, args=(shortcut, pressed, released, ready, box), name="hotkey",
                                        daemon=True)
        self._thread.start()
        ready.wait(5)
        if box:
            raise ShortcutTaken(str(shortcut))

    def _run(self, shortcut, pressed, released, ready, box):
        lib, message = self._lib, Message()
        self._thread_id = threading.get_native_id()
        lib.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)            # gives this thread its message queue
        mods = sum({"Alt": 1, "Ctrl": 2, "Shift": 4, WIN: 8}[m] for m in shortcut.keys) | 0x4000        # no repeats
        if not lib.RegisterHotKey(None, 1, mods, shortcut.number()):
            box.append(1)
            ready.set()
            return
        ready.set()
        try:
            while not self._stop.is_set() and lib.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message != _WM_HOTKEY:
                    continue
                # Alt or the Windows key going up alone would open a menu: another key in between prevents it
                _press(lib, [Input(1, _AnyInput(ki=_KeyInput(_NOTHING, 0, up, 0, 0))) for up in (0, _KEYUP)])
                pressed()
                while lib.GetAsyncKeyState(shortcut.number()) & 0x8000 and not self._stop.wait(0.015):
                    pass
                released()
        finally:
            lib.UnregisterHotKey(None, 1)

    def stop(self):
        self._stop.set()
        self._lib.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
        if threading.current_thread() is not self._thread:
            self._thread.join(2)


# --------------------------------------------------------------------------- #
# macOS
# --------------------------------------------------------------------------- #
class _EventKind(ctypes.Structure):                           # EventTypeSpec
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


class _HotKeyID(ctypes.Structure):                            # EventHotKeyID
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


def _carbon():
    lib = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
    ptr, u32, i32 = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32
    for name, result, args in (
            ("GetApplicationEventTarget", ptr, []), ("GetEventKind", u32, [ptr]),
            ("InstallEventHandler", i32, [ptr, _HANDLER, ctypes.c_ulong, ctypes.POINTER(_EventKind), ptr, ctypes.POINTER(ptr)]),
            ("RemoveEventHandler", i32, [ptr]),
            ("RegisterEventHotKey", i32, [u32, u32, _HotKeyID, ptr, u32, ctypes.POINTER(ptr)]),
            ("UnregisterEventHotKey", i32, [ptr])):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    return lib


class _MacHotkey:
    """Carbon's hot keys: the one way that needs no permission. On the main thread only."""

    def __init__(self, shortcut: Shortcut, pressed: Callable, released: Callable, lib=None):
        self._lib = lib = lib or _carbon()
        self._handler, self._key = ctypes.c_void_p(), ctypes.c_void_p()

        def heard(_next, event, _data):
            (pressed if lib.GetEventKind(event) == 5 else released)()
            return 0
        self._heard = _HANDLER(heard)                         # kept: the system holds on to it
        key, target = int.from_bytes(b"keyb", "big"), lib.GetApplicationEventTarget()
        kinds = (_EventKind * 2)(_EventKind(key, 5), _EventKind(key, 6))                    # pressed, released
        lib.InstallEventHandler(target, self._heard, 2, kinds, None, ctypes.byref(self._handler))
        mods = sum({WIN: 0x100, "Shift": 0x200, "Alt": 0x800, "Ctrl": 0x1000}[m] for m in shortcut.keys)
        ident = _HotKeyID(int.from_bytes(b"TRSC", "big"), 1)
        if shortcut.number() < 0 or lib.RegisterEventHotKey(shortcut.number(), mods, ident, target, 0,
                                                            ctypes.byref(self._key)):
            self._key = None
            self.stop()
            raise ShortcutTaken(str(shortcut))

    def stop(self):
        if self._key:
            self._lib.UnregisterEventHotKey(self._key)
        if self._handler:
            self._lib.RemoveEventHandler(self._handler)
        self._key = self._handler = None


def _quartz():
    lib = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    ptr = ctypes.c_void_p
    for name, result, args in (
            ("CGEventCreateKeyboardEvent", ptr, [ptr, ctypes.c_uint16, ctypes.c_bool]),
            ("CGEventKeyboardSetUnicodeString", None, [ptr, ctypes.c_ulong, ctypes.POINTER(ctypes.c_uint16)]),
            ("CGEventSetFlags", None, [ptr, ctypes.c_uint64]), ("CGEventPost", None, [ctypes.c_uint32, ptr]),
            ("CGEventSourceFlagsState", ctypes.c_uint64, [ctypes.c_int32]),
            ("AXIsProcessTrusted", ctypes.c_ubyte, []), ("AXIsProcessTrustedWithOptions", ctypes.c_ubyte, [ptr]),
            ("CFDictionaryCreate", ptr, [ptr, ctypes.POINTER(ptr), ctypes.POINTER(ptr), ctypes.c_long, ptr, ptr]),
            ("CFRelease", None, [ptr])):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    return lib


def pieces(text: str, most: int = 20) -> list:
    """*text* as lists of UTF-16 units, at most *most* each (macOS takes no more in one event), never
    parting the two halves of one character."""
    out = [[]]
    for c in text:
        raw = c.encode("utf-16-le", "surrogatepass")
        units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
        if len(out[-1]) + len(units) > most:
            out.append([])
        out[-1] += units
    return [p for p in out if p]


def may_type(ask: bool = False) -> bool:
    """macOS only lets a program type into others once it is allowed under Accessibility. *ask*: let
    macOS show its question, which leads there."""
    if sys.platform != "darwin":
        return True
    try:
        lib = _quartz()
        if not ask:
            return bool(lib.AXIsProcessTrusted())
        prompt = ctypes.c_void_p.in_dll(lib, "kAXTrustedCheckOptionPrompt")
        yes = ctypes.c_void_p.in_dll(lib, "kCFBooleanTrue")
        options = lib.CFDictionaryCreate(None, ctypes.byref(prompt), ctypes.byref(yes), 1, None, None)
        try:
            return bool(lib.AXIsProcessTrustedWithOptions(options))
        finally:
            lib.CFRelease(options)
    except (OSError, AttributeError, ValueError):
        return False


# --------------------------------------------------------------------------- #
# The same for both
# --------------------------------------------------------------------------- #
def Hotkey(shortcut: Shortcut, pressed: Callable, released: Callable):          # noqa: N802 (one of two classes)
    """Listens until its stop(). *pressed* and *released* may be called on another thread. Raises
    ShortcutTaken."""
    if sys.platform == "win32":
        return _WindowsHotkey(shortcut, pressed, released)
    if sys.platform == "darwin":
        return _MacHotkey(shortcut, pressed, released)
    raise ShortcutTaken("not on this system")


def front() -> int:
    """The window (Windows) or program (Mac) that gets what is typed now; 0: none. On the main thread."""
    with contextlib.suppress(OSError, AttributeError, ValueError):
        if sys.platform == "win32":
            return _user32().GetForegroundWindow() or 0
        if sys.platform == "darwin":
            return macos.front_program()
    return 0


def obstacle(target: int) -> str:
    """Why nothing can be typed into *target*: "" (it can), "permission", "administrator" or "nowhere"."""
    if not target:
        return "nowhere"
    try:
        if sys.platform == "darwin":
            return "nowhere" if target == os.getpid() else "" if may_type() else "permission"
        if sys.platform == "win32":
            lib, name, pid = _user32(), ctypes.create_unicode_buffer(64), ctypes.c_uint32()
            lib.GetClassNameW(target, name, 64)
            if name.value in _DESKTOP:
                return "nowhere"
            lib.GetWindowThreadProcessId(target, ctypes.byref(pid))
            return "administrator" if _raised(pid.value) else ""
    except (OSError, AttributeError, ValueError):
        pass
    return "nowhere"


def _hands_off(held: Callable, wait: float = 2.0) -> bool:
    """Waits until Ctrl, Alt and the like are let go: typed with them, letters would be commands."""
    until = time.monotonic() + wait
    while held():
        if time.monotonic() > until:
            return False
        time.sleep(0.01)
    return True


def type_text(text: str, lib=None) -> bool:
    """Types *text* where the cursor is, in whatever program is in front. False if it wasn't typed.
    Not on the interface's thread: it may wait for keys to be let go."""
    try:
        if sys.platform == "win32":
            lib = lib or _user32()
            if not _hands_off(lambda: any(lib.GetAsyncKeyState(k) & 0x8000 for k in _HELD)):
                return False
            events = key_events(text)
            return _press(lib, events) == len(events) > 0
        if sys.platform == "darwin":
            lib = lib or _quartz()
            if not _hands_off(lambda: lib.CGEventSourceFlagsState(0) & 0x1E0000):      # shift, control, option, command
                return False
            for piece in pieces(text):
                units = (ctypes.c_uint16 * len(piece))(*piece)
                for down in (True, False):
                    event = lib.CGEventCreateKeyboardEvent(None, 0, down)
                    if not event:
                        return False
                    lib.CGEventSetFlags(event, 0)
                    lib.CGEventKeyboardSetUnicodeString(event, len(piece), units)
                    lib.CGEventPost(0, event)
                    lib.CFRelease(event)
                time.sleep(0.004)                             # some programs lose letters that come all at once
            return True
    except (OSError, AttributeError, ValueError):
        pass
    return False
