"""What only a Mac has: permission to use the microphone and to record the Mac's own sound, and
settings of the system the interface follows. Everything here is harmless elsewhere."""

import collections
import contextlib
import ctypes
import ctypes.util
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

RATE = 48000
SETTINGS = "x-apple.systempreferences:com.apple.preference.security?"
MICROPHONE_SETTINGS = SETTINGS + "Privacy_Microphone"
SOUND_SETTINGS = SETTINGS + "Privacy_ScreenCapture"


# --------------------------------------------------------------------------- #
# Asking the system (Objective-C, through ctypes)
# --------------------------------------------------------------------------- #
def _objc():
    lib = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    lib.objc_getClass.restype = lib.sel_registerName.restype = ctypes.c_void_p
    lib.objc_getClass.argtypes = lib.sel_registerName.argtypes = [ctypes.c_char_p]
    return lib


def _send(lib, target, selector: str, result=ctypes.c_void_p, *args):
    """[target selector: args...]; *args* are (ctype, value) pairs."""
    call = ctypes.CFUNCTYPE(result, ctypes.c_void_p, ctypes.c_void_p, *(t for t, _ in args))(
        ctypes.cast(lib.objc_msgSend, ctypes.c_void_p).value)
    return call(target, lib.sel_registerName(selector.encode()), *(v for _, v in args))


def microphone_access() -> str:
    """"yes", "no", or "ask" when macOS will ask as soon as the microphone is used."""
    if sys.platform != "darwin":
        return "yes"
    try:
        lib = _objc()
        ctypes.CDLL("/System/Library/Frameworks/AVFoundation.framework/AVFoundation")
        text = _send(lib, lib.objc_getClass(b"NSString"), "stringWithUTF8String:", ctypes.c_void_p,
                     (ctypes.c_char_p, b"soun"))                       # AVMediaTypeAudio
        status = _send(lib, lib.objc_getClass(b"AVCaptureDevice"), "authorizationStatusForMediaType:",
                       ctypes.c_long, (ctypes.c_void_p, text))
        return {0: "ask", 3: "yes"}.get(status, "no")
    except (OSError, AttributeError, ValueError):
        return "yes"


def reduce_motion() -> bool:
    """System Settings › Accessibility › Display › Reduce motion."""
    if sys.platform != "darwin":
        return False
    try:
        lib = _objc()
        ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
        space = _send(lib, lib.objc_getClass(b"NSWorkspace"), "sharedWorkspace")
        return bool(_send(lib, space, "accessibilityDisplayShouldReduceMotion", ctypes.c_bool))
    except (OSError, AttributeError, ValueError):
        return False


def fast_cores() -> int:
    """How many performance cores an Apple Silicon Mac has (0: another computer, or unknown).
    The efficiency cores only hold the others up."""
    if sys.platform != "darwin":
        return 0
    try:
        out = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.perflevel0.physicalcpu"], capture_output=True, text=True,
                             timeout=5).stdout
        return int(out)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


# --------------------------------------------------------------------------- #
# The Mac's own sound
# --------------------------------------------------------------------------- #
def sound_helper() -> Path | None:
    """The small program that hands over the Mac's sound (installer/macos/system-sound.swift). None
    when this copy of the app comes without it."""
    if sys.platform != "darwin":
        return None
    places = [os.environ.get("TRANSCRIPTOR_SOUND_HELPER"),
              Path(getattr(sys, "_MEIPASS", "/nonexistent")) / "transcriptor-sound",
              Path(__file__).resolve().parents[2] / "build" / "transcriptor-sound"]
    return next((Path(p) for p in places if p and Path(p).is_file()), None)


def sound_access(ask: bool = False) -> bool:
    """Whether macOS lets Transcriptor record the Mac's sound. *ask*: show macOS's question first."""
    helper = sound_helper()
    if helper is None:
        return False
    try:
        out = subprocess.run([str(helper), "ask" if ask else "check"], capture_output=True, text=True, timeout=10)
        return out.stdout.strip() == "yes"
    except (OSError, subprocess.SubprocessError):
        return False


class SystemSound:
    """The Mac's sound as a source for the Recorder: a context manager whose record(n) returns n
    frames. macOS may give nothing while nothing plays; that time is silence."""

    def __init__(self, command=None):
        self.command = command or [str(sound_helper()), "record"]
        self._have = collections.deque()             # blocks of float32 samples
        self._count = 0
        self._new = threading.Condition()
        self._said, self._works, self._answered = "", False, threading.Event()

    def __enter__(self):
        self._process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, bufsize=0)
        for work in (self._listen, self._read):
            threading.Thread(target=work, daemon=True).start()
        self._answered.wait(10)
        if not self._works:
            self.__exit__()
            raise RuntimeError(self._said or "it didn't answer")
        self._until = time.monotonic()
        return self

    def __exit__(self, *_exc):
        with contextlib.suppress(OSError):
            self._process.stdin.close()              # it ends by itself then
        try:
            self._process.wait(2)
        except subprocess.TimeoutExpired:
            self._process.kill()

    def _listen(self):
        for line in self._process.stderr:
            text = line.decode("utf-8", "replace").strip()
            if text == "ready":
                self._works = True
                self._answered.set()
            elif text:
                self._said = text
        self._answered.set()

    def _read(self):
        import numpy as np
        rest = b""
        while data := self._process.stdout.read(16384):
            data = rest + data
            whole = len(data) // 4 * 4
            rest = data[whole:]
            with self._new:
                self._have.append(np.frombuffer(data[:whole], dtype="<f4"))
                self._count += whole // 4
                self._new.notify_all()
        with self._new:
            self._new.notify_all()

    def record(self, frames: int):
        import numpy as np
        # what is there, waiting at most until it should have been there, and a little longer
        self._until = max(self._until, time.monotonic() - 1.0) + frames / RATE
        with self._new:
            while self._count < frames and self._process.poll() is None:
                left = self._until + 0.4 - time.monotonic()
                if left <= 0:
                    break
                self._new.wait(left)
            if self._count < frames and self._process.poll() is not None:
                raise RuntimeError(self._said or "the sound ended")
            out, at = np.zeros(frames, dtype=np.float32), 0
            while at < frames and self._have:
                block = self._have.popleft()
                n = min(len(block), frames - at)
                out[at:at + n] = block[:n]
                if n < len(block):
                    self._have.appendleft(block[n:])
                at += n
            self._count -= at
        return out


# --------------------------------------------------------------------------- #
# Beside other programs (the call offer and dictation)
# --------------------------------------------------------------------------- #
def front_program() -> int:
    """The process id of the program in front (0: none). On the main thread."""
    lib = _objc()
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    space = _send(lib, lib.objc_getClass(b"NSWorkspace"), "sharedWorkspace")
    program = _send(lib, space, "frontmostApplication")
    return _send(lib, program, "processIdentifier", ctypes.c_int32) if program else 0


def float_over(view: int) -> bool:
    """Shows the window of *view* (Qt's winId) on every desktop and over a full-screen program, and lets
    it be clicked without bringing Transcriptor to the front."""
    from PySide6.QtGui import QGuiApplication
    if sys.platform != "darwin" or QGuiApplication.platformName() != "cocoa":       # (tests: no real window)
        return False
    try:
        lib = _objc()
        window = _send(lib, view, "window")
        mask = _send(lib, window, "styleMask", ctypes.c_ulong)
        _send(lib, window, "setStyleMask:", None, (ctypes.c_ulong, mask | 1 << 7))              # nonactivating panel
        _send(lib, window, "setCollectionBehavior:", None, (ctypes.c_ulong, 1 << 0 | 1 << 8))   # all desktops, full screen
        return bool(_send(lib, window, "styleMask", ctypes.c_ulong) & 1 << 7)
    except (OSError, AttributeError, ValueError):
        return False
