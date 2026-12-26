"""Which other programs are using the microphone, and when that looks like a call beginning.

Windows and macOS both keep note of it for their own microphone indicators. Reading that note takes
no permission and never opens the microphone. Nothing here records anything.
"""

import ctypes
import os
import re
import sys
import threading
from typing import Callable, List

from . import APP_NAME

EVERY = 4.0                     # seconds between two looks
SURE = 3.5                      # a microphone used for less than this was only being tried
OVER = 120.0                    # out of use this long: the next time counts as another call

# What a program is called in the system's notes -> its name. The first that fits is taken.
_CALLS = [(re.compile(p, re.I), n) for p, n in (
    (r"zoom(?!it)", "Zoom"), (r"teams", "Teams"), (r"webex|cisco-systems\.spark|ciscocollab|atmgr", "Webex"),
    (r"slack", "Slack"), (r"whatsapp", "WhatsApp"), (r"skype|lync", "Skype"), (r"discord", "Discord"),
    (r"telegram", "Telegram"), (r"signal", "Signal"), (r"viber", "Viber"), (r"facetime|avconferenced", "FaceTime"),
    (r"gotomeeting|goto\.|^goto", "GoTo"), (r"ringcentral", "RingCentral"), (r"jitsi", "Jitsi Meet"),
    (r"bluejeans", "BlueJeans"), (r"linphone", "Linphone"), (r"3cx", "3CX"), (r"feishu|lark", "Lark"),
    (r"wechat|weixin|xinwechat", "WeChat"), (r"messenger", "Messenger"), (r"phonelink|yourphone", "Phone Link"),
    (r"msedge|edgemac", "Edge"), (r"chrome", "Chrome"), (r"firefox|mozilla", "Firefox"), (r"brave", "Brave"),
    (r"opera", "Opera"), (r"vivaldi", "Vivaldi"), (r"company\.thebrowser|^arc(\.exe)?$", "Arc"),
    (r"safari|com\.apple\.webkit", "Safari"))]
# Programs that listen for other reasons: recorders, dictation, assistants, the system itself.
_NOT_CALLS = re.compile(
    r"soundrecorder|voicerecorder|voicememos|audacity|obs(32|64)?\.exe|obsproject|reaper|audition|ableton|garageband|"
    r"logic10|quicktime|speech|voiceaccess|dictation|cortana|copilot|siri|narrator|steam|nvidia|"
    r"zoomit|whisper|wispr|chatgpt|windows\.(shellexperiencehost|search|immersive)|^com\.apple\.", re.I)


KNOWN = {name.lower() for _pattern, name in _CALLS}


def available() -> bool:
    return sys.platform in ("win32", "darwin")


def program(ident: str) -> tuple | None:
    """(a key that stays the same from version to version, the name people know) for what the system
    calls a program: an .exe's path, a Windows package or a Mac bundle. None: not worth asking about."""
    last = re.split(r"[#\\/]", ident)[-1]
    if APP_NAME.lower() in last.lower() or last.lower() == os.path.basename(sys.executable).lower():
        return None                                            # Transcriptor itself
    for pattern, name in _CALLS:
        if pattern.search(last):
            return name.lower(), name
    if not last or _NOT_CALLS.search(last):
        return None
    if last.lower().endswith(".exe"):
        name = last[:-4]
    else:                                                      # "5319275A.SomeApp_cv1g1g", "com.maker.SomeApp.helper"
        name = re.sub(r"(\.(helper|xpc|plugin|renderer))+$", "", last.split("_")[0], flags=re.I).split(".")[-1]
    return last.lower().split("_")[0], name[:1].upper() + name[1:]


# --------------------------------------------------------------------------- #
# Windows: the notes behind the microphone sign by the clock
# --------------------------------------------------------------------------- #
CONSENT_STORE = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"


def _windows_users(path: str = CONSENT_STORE) -> List[str]:
    """Programs whose use of the microphone has begun and not ended. Store apps have a key each;
    the others are under NonPackaged, named after their path with # for \\."""
    import winreg
    out = []

    def look(at: str, deeper: bool):
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, at)
        except OSError:
            return
        with key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                try:
                    name = winreg.EnumKey(key, i)
                    if deeper and name == "NonPackaged":
                        look(f"{at}\\{name}", False)
                        continue
                    with winreg.OpenKey(key, name) as one:
                        began = winreg.QueryValueEx(one, "LastUsedTimeStart")[0]
                        if began and winreg.QueryValueEx(one, "LastUsedTimeStop")[0] == 0:
                            out.append(name)
                except OSError:                                # never used it, or gone meanwhile
                    continue
    look(path, True)
    return out


# --------------------------------------------------------------------------- #
# macOS: Core Audio's list of the programs that use sound (macOS 14 and later)
# --------------------------------------------------------------------------- #
class _Address(ctypes.Structure):                              # AudioObjectPropertyAddress
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]


def four(code: str) -> int:
    """'prs#' as Apple's headers mean it."""
    return int.from_bytes(code.encode("ascii"), "big")


def _core_audio():
    lib = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
    lib.AudioObjectGetPropertyDataSize.argtypes = [
        ctypes.c_uint32, ctypes.POINTER(_Address), ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    lib.AudioObjectGetPropertyData.argtypes = [
        ctypes.c_uint32, ctypes.POINTER(_Address), ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_void_p]
    lib.AudioObjectGetPropertyDataSize.restype = lib.AudioObjectGetPropertyData.restype = ctypes.c_int32
    return lib


def _property(lib, thing: int, selector: str, kind):
    """One property of an audio object as a *kind*, or None."""
    where, value = _Address(four(selector), four("glob"), 0), kind()
    size = ctypes.c_uint32(ctypes.sizeof(value))
    if lib.AudioObjectGetPropertyData(thing, ctypes.byref(where), 0, None, ctypes.byref(size), ctypes.byref(value)):
        return None
    return value.value


def _text(ref) -> str:
    """A CFString that was given to us, as text; it is let go of."""
    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
    cf.CFStringGetCString.restype = ctypes.c_bool
    cf.CFRelease.argtypes, cf.CFRelease.restype = [ctypes.c_void_p], None
    room = ctypes.create_string_buffer(1024)
    ok = cf.CFStringGetCString(ref, room, len(room), 0x08000100)          # UTF-8
    cf.CFRelease(ref)
    return room.value.decode("utf-8", "replace") if ok else ""


def _mac_processes(lib=None) -> List[tuple]:
    """[(process id, bundle, uses a microphone now)] for every program Core Audio knows."""
    lib = lib or _core_audio()
    where, size = _Address(four("prs#"), four("glob"), 0), ctypes.c_uint32()
    if lib.AudioObjectGetPropertyDataSize(1, ctypes.byref(where), 0, None, ctypes.byref(size)):
        raise OSError("Core Audio doesn't list programs")
    things = (ctypes.c_uint32 * (size.value // 4))()
    if lib.AudioObjectGetPropertyData(1, ctypes.byref(where), 0, None, ctypes.byref(size), things):
        raise OSError("Core Audio doesn't list programs")
    out = []
    for thing in things[:size.value // 4]:
        ref = _property(lib, thing, "pbid", ctypes.c_void_p)
        out.append((_property(lib, thing, "ppid", ctypes.c_int32) or 0, _text(ref) if ref else "",
                    bool(_property(lib, thing, "piri", ctypes.c_uint32))))
    return out


def _mac_users() -> List[str]:
    return [bundle for pid, bundle, listening in _mac_processes() if listening and bundle and pid != os.getpid()]


# --------------------------------------------------------------------------- #
# Is it a call?
# --------------------------------------------------------------------------- #
def using_microphone() -> dict:
    """{key: name} of the other programs using a microphone now that may be holding a call."""
    try:
        found = _windows_users() if sys.platform == "win32" else _mac_users() if sys.platform == "darwin" else []
    except (OSError, AttributeError):
        found = []
    return dict(filter(None, map(program, found)))


class Calls:
    """Tells a call that begins from everything else. Fed with what is in use now, over and over."""

    def __init__(self):
        self._began: dict = {}                     # key -> when it was first seen in use
        self._settled: dict | None = None          # asked about, or not to be: key -> when last seen in use

    def look(self, users: dict, now: float, never=(), busy: bool = False, wait: bool = False) -> tuple | None:
        """The (key, name) to ask about, once per call. *busy*: we are recording already, so what is in
        use now needs no question later either. *wait*: this isn't the moment, ask again next time."""
        if self._settled is None:                  # already going on when we came: not the start of a call
            self._settled = dict.fromkeys(users, now)
        self._settled = {k: now if k in users else t for k, t in self._settled.items() if k in users or now - t < OVER}
        self._began = {k: self._began.get(k, now) for k in users}
        for key, name in users.items():
            if key in self._settled:
                continue
            if busy or key in never:
                self._settled[key] = now
            elif now - self._began[key] >= SURE and not wait:
                self._settled[key] = now
                return key, name
        return None


class Watcher:
    """Looks every few seconds, on its own thread, and hands over what it sees."""

    def __init__(self, tell: Callable, every: float = EVERY, look: Callable = using_microphone):
        self._stop = threading.Event()

        def work():
            while not self._stop.is_set():
                try:
                    tell(look())
                except RuntimeError:               # the window is gone
                    return
                self._stop.wait(every)
        threading.Thread(target=work, name="calls", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
