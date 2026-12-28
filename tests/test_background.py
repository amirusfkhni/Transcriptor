"""Beside other programs: noticing a call, dictation into any program, and staying when the window closes.
Windows and macOS are played by fakes here; scripts/desktop-check.py tries the real ones on GitHub's machines."""

import ctypes
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from test_recording import Hearing, Source, spans, until
from transcriptor import calls, config, core, desktop, dictation, recording
from transcriptor.desktop import Shortcut


def spin(ok, seconds=30):
    from PySide6.QtWidgets import QApplication
    end = time.monotonic() + seconds
    while not ok() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    assert ok()


# -- who is using the microphone -------------------------------------------------- #
@pytest.mark.parametrize("ident, name", [
    (r"C:#Users#sam#AppData#Roaming#Zoom#bin#Zoom.exe", "Zoom"), ("us.zoom.xos", "Zoom"),
    ("MSTeams_8wekyb3d8bbwe", "Teams"), ("com.microsoft.teams2.modulehost", "Teams"),
    (r"C:#Program Files#Google#Chrome#Application#chrome.exe", "Chrome"), ("com.google.Chrome.helper", "Chrome"),
    ("com.apple.WebKit.GPU", "Safari"), ("91750D7E.Slack_8she8kybcnzg4", "Slack"), ("com.tinyspeck.slackmacgap.helper", "Slack"),
    ("5319275A.WhatsAppDesktop_cv1g1gvanyjgm", "WhatsApp"), ("net.whatsapp.WhatsApp", "WhatsApp"),
    (r"C:#Apps#PhoneThing 2.1#phonething.exe", "Phonething"), ("com.maker.TalkBox.helper", "TalkBox")])
def test_programs_have_the_names_people_know(ident, name):
    assert calls.program(ident)[1] == name


@pytest.mark.parametrize("ident", [
    r"C:#Program Files#Transcriptor#Transcriptor.exe", "io.github.amirusfkhni.transcriptor", "com.apple.CoreSpeech",
    "Microsoft.WindowsSoundRecorder_8wekyb3d8bbwe", "com.apple.VoiceMemos", r"C:#Tools#ZoomIt64.exe",
    r"C:#Program Files#obs-studio#bin#64bit#obs64.exe", sys.executable.replace("/", "#")])
def test_recorders_the_system_and_transcriptor_itself_are_no_calls(ident):
    assert calls.program(ident) is None


def test_a_program_keeps_its_key_when_it_is_updated():
    old, new = (calls.program(rf"C:#Apps#app-{v}#PhoneThing.exe")[0] for v in ("1.0.1", "1.0.2"))
    assert old == new == "phonething.exe"


def test_windows_notes_are_read(monkeypatch):
    tree = {"mic": {"MSTeams_8wekyb3d8bbwe": (5, 0), "Old.App_x": (5, 9), "NonPackaged": {
        "C:#Zoom#Zoom.exe": (7, 0), "C:#never.exe": None, "C:#done.exe": (7, 8)}}}

    class Key:
        def __init__(self, node):
            self.node = node

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def open_key(root, path):
        node = root.node if isinstance(root, Key) else tree
        for part in path.split("\\"):
            if part not in node:
                raise OSError(part)
            node = node[part]
        return Key(node)

    def value(key, name):
        if key.node is None:
            raise OSError(name)
        return key.node[name == "LastUsedTimeStop"], 11
    monkeypatch.setitem(sys.modules, "winreg", SimpleNamespace(
        HKEY_CURRENT_USER=0, OpenKey=open_key, QueryInfoKey=lambda k: (len(k.node), 0, 0),
        EnumKey=lambda k, i: list(k.node)[i], QueryValueEx=value))
    assert sorted(calls._windows_users("mic")) == ["C:#Zoom#Zoom.exe", "MSTeams_8wekyb3d8bbwe"]
    assert calls._windows_users("not there") == []


def test_the_macs_list_is_read(monkeypatch):
    data = {(1, "prs#"): [41, 42, 43], (41, "ppid"): 10, (42, "ppid"): 11, (43, "ppid"): 12,
            (41, "pbid"): 1, (42, "pbid"): 2, (43, "pbid"): 3, (41, "piri"): 1, (42, "piri"): 0, (43, "piri"): 1}
    names = {1: "us.zoom.xos", 2: "com.apple.Music", 3: "us"}

    def find(thing, where):
        code = where._obj.selector.to_bytes(4, "big").decode()
        got = data[thing, code]
        return (ctypes.c_uint32 * 3)(*got) if isinstance(got, list) else \
            {"pbid": ctypes.c_void_p, "ppid": ctypes.c_int32}.get(code, ctypes.c_uint32)(got)

    def size_of(thing, where, _q, _qd, size):
        size._obj.value = ctypes.sizeof(find(thing, where))
        return 0

    def data_of(thing, where, _q, _qd, size, out):
        value = find(thing, where)
        assert size._obj.value == ctypes.sizeof(value)
        ctypes.memmove(ctypes.addressof(getattr(out, "_obj", out)), ctypes.addressof(value), size._obj.value)
        return 0
    lib = SimpleNamespace(AudioObjectGetPropertyDataSize=size_of, AudioObjectGetPropertyData=data_of)
    monkeypatch.setattr(calls, "_text", names.get)
    assert calls._mac_processes(lib) == [(10, "us.zoom.xos", True), (11, "com.apple.Music", False), (12, "us", True)]
    monkeypatch.setattr(calls, "_core_audio", lambda: lib)
    monkeypatch.setattr(calls.os, "getpid", lambda: 12)
    assert calls._mac_users() == ["us.zoom.xos"]                      # not Transcriptor itself


def test_a_call_is_asked_about_once():
    c, zoom = calls.Calls(), {"zoom": "Zoom"}
    assert c.look({}, 0) is None
    assert c.look(zoom, 4) is None                                    # only just: maybe a microphone test
    assert c.look(zoom, 8) == ("zoom", "Zoom")
    assert c.look(zoom, 12) is None and c.look({}, 16) is None
    assert c.look(zoom, 20) is None and c.look(zoom, 40) is None      # muted for a moment: the same call
    assert c.look({}, 44) is None and c.look({}, 200) is None
    assert c.look(zoom, 204) is None and c.look(zoom, 208) == ("zoom", "Zoom")       # the next one


def test_what_must_not_be_asked_about():
    zoom, both = {"zoom": "Zoom"}, {"zoom": "Zoom", "x": "X"}
    c = calls.Calls()
    c.look(zoom, 0)                                                   # already going on when we came
    assert c.look(zoom, 10) is None and c.look(both, 14) is None and c.look(both, 18) == ("x", "X")
    c = calls.Calls()
    c.look({}, 0)
    c.look(zoom, 4, never=("zoom",))
    assert c.look(zoom, 20) is None                                   # "Never for this app"
    c = calls.Calls()
    c.look({}, 0)
    c.look(zoom, 4, busy=True)
    assert c.look(zoom, 20) is None                                   # it was being recorded; not asked afterwards
    c = calls.Calls()
    c.look({}, 0)
    c.look(zoom, 4)
    assert c.look(zoom, 8, wait=True) is None and c.look(zoom, 12) == ("zoom", "Zoom")       # a dialog was open


def test_the_watcher_looks_seldom_and_stops():
    seen = []
    w = calls.Watcher(seen.append, every=0.02, look=lambda: {"zoom": "Zoom"})
    until(lambda: len(seen) > 2)
    w.stop()
    time.sleep(0.05)
    n = len(seen)
    time.sleep(0.08)
    assert len(seen) == n and calls.EVERY >= 3


# -- the shortcut and typing ---------------------------------------------------------- #
def test_shortcuts_are_read_and_shown(monkeypatch):
    s = Shortcut.read("Shift+Ctrl+Space")
    assert str(s) == "Ctrl+Shift+Space" and Shortcut.read("F9") and Shortcut.read("Shift+F9")
    for bad in ("", "A", "Shift+A", "Space", "Ctrl+", "Ctrl", "Ctrl+Nope", "Hyper+A"):
        assert Shortcut.read(bad) is None, bad                        # would swallow ordinary typing, or isn't one
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    assert s.shown() == "Ctrl + Shift + Space" and s.number() == 0x20 and Shortcut.read("Ctrl+A", 81).number() == 81
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    assert s.shown() == "⌃⇧Space" and s.number() == 0x31 and Shortcut.read("Win+A").shown() == "⌘A"
    assert Shortcut.read("Win+A").number() == 0 and Shortcut.read("F5").number() == 0x60
    assert Shortcut.read(desktop.default_shortcut())


@pytest.mark.skipif(ctypes.sizeof(ctypes.c_void_p) != 8, reason="64-bit sizes")
def test_the_structures_have_the_sizes_windows_and_macos_expect():
    assert ctypes.sizeof(desktop.Input) == 40 and desktop.Input.u.offset == 8
    assert ctypes.sizeof(desktop.Message) == 48 and desktop.Message.wParam.offset == 16
    assert ctypes.sizeof(desktop._EventKind) == ctypes.sizeof(desktop._HotKeyID) == 8
    assert ctypes.sizeof(calls._Address) == 12 and calls.four("prs#") == 0x70727323


class User32:
    """Windows' part: one hot key, keys that are held for a while, and what was typed."""

    def __init__(self, taken=False, held=0, takes=None):
        self.taken, self.held, self.takes = taken, held, takes
        self.sent, self.log, self.wake = [], [], threading.Event()
        self.messages = []

    def PeekMessageW(self, *_):
        return 0

    def RegisterHotKey(self, hwnd, ident, mods, key):
        self.log.append(("register", mods, key))
        return 0 if self.taken else 1

    def UnregisterHotKey(self, *_):
        self.log.append("unregister")
        return 1

    def GetMessageW(self, message, *_):
        while not self.messages:
            self.wake.wait(0.01)
        message._obj.message = self.messages.pop(0)
        return 0 if message._obj.message == 0x12 else 1

    def PostThreadMessageW(self, _thread, message, *_):
        self.messages.append(message)
        return 1

    def GetAsyncKeyState(self, _key):
        self.held -= 1
        return -32768 if self.held >= 0 else 0

    def SendInput(self, n, events, size):
        assert size == ctypes.sizeof(desktop.Input)
        n = n if self.takes is None else min(n, self.takes)
        self.sent += [(e.u.ki.wVk, e.u.ki.wScan, e.u.ki.dwFlags) for e in events[:n]]
        return n


def test_windows_shortcut_press_hold_and_release(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    lib, said = User32(held=3), []
    key = desktop._WindowsHotkey(Shortcut.read("Ctrl+Alt+Space"), lambda: said.append("down"), lambda: said.append("up"), lib)
    assert lib.log == [("register", 0x4003, 0x20)]                    # Ctrl, Alt, and no repeats
    lib.messages.append(0x312)
    until(lambda: said == ["down", "up"])
    assert lib.held < 0 and [v for v, _, _ in lib.sent] == [0xE8, 0xE8]      # letting go of Alt opens no menu
    key.stop()
    assert lib.log[-1] == "unregister" and not key._thread.is_alive()
    with pytest.raises(desktop.ShortcutTaken):
        desktop._WindowsHotkey(Shortcut.read("F9"), None, None, User32(taken=True))


def test_windows_typing(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    lib = User32(held=4)                                              # the shortcut is still being let go of
    assert desktop.type_text("Hé 😀", lib)
    raw = b"".join(scan.to_bytes(2, "little") for vk, scan, flags in lib.sent if not flags & 2)
    assert raw.decode("utf-16-le") == "Hé 😀" and all(vk == 0 and flags & 4 for vk, _, flags in lib.sent)
    assert len(lib.sent) == 2 * 5
    assert not desktop.type_text("Hello", User32(takes=0))            # Windows didn't let it through
    monkeypatch.setattr(desktop, "_hands_off", lambda held: False)
    lib = User32()
    assert not desktop.type_text("Hello", lib) and not lib.sent       # Ctrl still down: letters would be commands


class Carbon:
    def __init__(self, status=0):
        self.status, self.log = status, []

    def GetApplicationEventTarget(self):
        return 7

    def InstallEventHandler(self, target, handler, n, kinds, _data, _ref):
        self.handler, self.kinds = handler, [(k.eventClass, k.eventKind) for k in kinds]
        _ref._obj.value = 9
        return 0

    def RegisterEventHotKey(self, code, mods, _ident, target, _options, ref):
        self.log.append((code, mods, target))
        ref._obj.value = None if self.status else 8
        return self.status

    def GetEventKind(self, event):
        return event

    def UnregisterEventHotKey(self, ref):
        self.log.append(("unregister", ref.value))

    def RemoveEventHandler(self, ref):
        self.log.append(("remove", ref.value))


def test_mac_shortcut(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    lib, said = Carbon(), []
    key = desktop._MacHotkey(Shortcut.read("Ctrl+Shift+Space"), lambda: said.append("down"), lambda: said.append("up"), lib)
    assert lib.log == [(0x31, 0x1200, 7)] and lib.kinds == [(0x6B657962, 5), (0x6B657962, 6)]
    assert lib.handler(None, 5, None) == 0 and lib.handler(None, 6, None) == 0 and said == ["down", "up"]
    key.stop()
    key.stop()                                                        # twice does no harm
    assert lib.log[1:] == [("unregister", 8), ("remove", 9)]
    with pytest.raises(desktop.ShortcutTaken):
        desktop._MacHotkey(Shortcut.read("F9"), None, None, Carbon(status=-9878))


def test_mac_typing(monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    typed, flags = [], iter([0x40000, 0x100, 0x100])                  # Control is let go of; 0x100 is no key

    class Quartz:
        CGEventSourceFlagsState = staticmethod(lambda _s: next(flags))
        CGEventCreateKeyboardEvent = staticmethod(lambda _s, _k, down: SimpleNamespace(down=down))
        CGEventSetFlags = CFRelease = staticmethod(lambda *_: None)

        @staticmethod
        def CGEventKeyboardSetUnicodeString(event, n, units):
            event.units = list(units)[:n]

        @staticmethod
        def CGEventPost(_tap, event):
            if event.down:
                typed.extend(event.units)
    text = "Nineteen letters ab😀 and more."                          # the smile would be cut in two at 20
    assert desktop.type_text(text, Quartz) and all(len(p) <= 20 for p in desktop.pieces(text))
    assert b"".join(u.to_bytes(2, "little") for u in typed).decode("utf-16-le") == text
    assert not any(0xD800 <= p[-1] < 0xDC00 for p in desktop.pieces(text))


def test_nothing_is_typed_where_it_cant_go(monkeypatch):
    assert desktop.obstacle(0) == "nowhere"
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(desktop, "may_type", lambda ask=False: False)
    assert desktop.obstacle(5) == "permission"
    monkeypatch.setattr(desktop, "may_type", lambda ask=False: True)
    assert desktop.obstacle(5) == "" and desktop.obstacle(desktop.os.getpid()) == "nowhere"
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    window = SimpleNamespace(name="Notepad", GetWindowThreadProcessId=lambda _w, pid: setattr(pid._obj, "value", 77),
                             GetClassNameW=lambda _w, room, _n: setattr(room, "value", window.name))
    monkeypatch.setattr(desktop, "_user32", lambda: window)
    monkeypatch.setattr(desktop, "_raised", lambda pid: pid == 77)
    assert desktop.obstacle(5) == "administrator"
    monkeypatch.setattr(desktop, "_raised", lambda pid: False)
    assert desktop.obstacle(5) == ""
    window.name = "Progman"
    assert desktop.obstacle(5) == "nowhere"


# -- from speech to text ----------------------------------------------------------------- #
class Talker:
    """A Dictation with a fake microphone and model, and what it said."""

    def __init__(self, script, engine=None, speech=spans, keep=60, pace=0.002):
        self.said, self.engine = [], engine or Hearing()
        self.engine.unloaded = 0
        self.engine.unload = lambda: setattr(self.engine, "unloaded", self.engine.unloaded + 1)
        self.d = dictation.Dictation(lambda kind, **d: self.said.append((kind, d)), engine=self.engine, speech=speech,
                                     opener=lambda _kind, _dev: Source(script, pace=pace), keep=keep)

    def kinds(self):
        return [k for k, _ in self.said]

    def run(self, blocks, **options):
        assert self.d.start(model="tiny", **options)
        until(lambda: self.d._talk is None or self.d._talk.seconds * 10 >= blocks)
        self.d.finish()
        until(lambda: not self.d.active)
        until(lambda: self.kinds()[-1] not in ("listening", "thinking"))
        return self.said[-1]


def pauses(audio):
    """Every stretch of sound by itself, like the real speech detector."""
    loud = np.abs(audio[: len(audio) // 1600 * 1600]).reshape(-1, 1600).max(axis=1) > 0.01
    edges = np.flatnonzero(np.diff([0, *loud.astype(int), 0]))
    return [(a / 10, b / 10) for a, b in zip(edges[::2], edges[1::2], strict=True)]


def test_what_is_said_becomes_text():
    t = Talker([0.0] * 3 + [0.3] * 20 + [0.0])
    kind, d = t.run(25)
    assert kind == "text" and d["text"] and t.kinds() == ["listening", "thinking", "text"]
    assert t.d.level == 0 and t.engine.unloaded == 0


def test_silence_a_tap_a_cancel_and_a_missing_microphone():
    assert Talker([0.0]).run(10)[0] == "nothing"
    assert Talker([0.3], pace=0.05).run(0)[0] == "short"
    t = Talker([0.3])
    t.d.start(model="tiny")
    until(lambda: "listening" in t.kinds())
    t.d.cancel()
    until(lambda: not t.d.active)
    time.sleep(0.05)
    assert not {"text", "nothing", "short", "failed"} & set(t.kinds())       # as if it hadn't been
    t = Talker([0.3])
    t.d.opener = lambda *_: (_ for _ in ()).throw(OSError("no such device"))
    assert t.run(1) == ("failed", {"message": "no such device"})


def test_a_long_dictation_is_written_while_it_goes_on(monkeypatch):
    monkeypatch.setattr(dictation, "SETTLE", 3.0)
    heard = []

    class Slow(Hearing):
        def transcribe(self, audio, **options):
            heard.append(len(audio) / 16000)
            return super().transcribe(audio, **options)
    engine = Slow()
    engine._model = engine
    script = ([0.3] * 20 + [0.0] * 8) * 6 + [0.0]
    t = Talker(script, engine=engine, speech=pauses, pace=0.01)
    kind, _ = t.run(170)
    assert kind == "text" and len(heard) >= 2 and max(heard) < 12            # not 17 seconds at the end
    assert sum(heard) > 11                                                   # and nothing of the 12 s was left out


def test_no_sound_is_lost_while_the_text_is_being_written(monkeypatch):
    real, talk = dictation.live.to_16k, dictation._Talk()

    def slow(data):                                              # the writer takes what there is, right here
        taken.append(len(talk.take(np.zeros(0, dtype=np.float32))))
        return real(data)
    monkeypatch.setattr(dictation.live, "to_16k", slow)
    taken, left = [], iter(range(5))

    class Source5(Source):
        def record(self, n):
            if next(left) == 3:
                talk.ended.set()
            return np.zeros(n, dtype=np.float32)
    d = dictation.Dictation(lambda *a, **k: None, opener=lambda *_: Source5([]), engine=Hearing())
    d._listen(talk, "")
    taken.append(len(talk.take(np.zeros(0, dtype=np.float32))))
    assert sum(taken) / 16000 == pytest.approx(talk.seconds, abs=0.01) and talk.seconds > 0.3


def test_the_model_stays_a_while_and_then_goes():
    t = Talker([0.3] * 10, keep=0.15)
    t.run(8)
    assert t.engine.unloaded == 0
    until(lambda: t.engine.unloaded == 1)
    t = Talker([0.3] * 10)
    t.d.prepare(model="tiny")
    until(lambda: t.kinds() == ["ready"])
    t.d.close()
    until(lambda: t.engine.unloaded == 1)


def test_a_forgotten_dictation_ends_by_itself(monkeypatch):
    monkeypatch.setattr(dictation, "LONGEST", 1.0)
    t = Talker([0.3])
    t.d.start(model="tiny")
    until(lambda: not t.d.active)
    assert t.d.level == 0


# -- in the window ------------------------------------------------------------------------- #
class Keys:
    """desktop.Hotkey, pressed by the test."""
    made: list = []
    taken = False

    def __init__(self, shortcut, pressed, released):
        if Keys.taken:
            raise desktop.ShortcutTaken
        self.shortcut, self.pressed, self.released, self.stopped = shortcut, pressed, released, False
        Keys.made.append(self)

    def stop(self):
        self.stopped = True


@pytest.fixture
def beside(window, monkeypatch):
    """The window's background part, on a computer where everything is possible."""
    from transcriptor.gui import background
    Keys.made, Keys.taken = [], False
    monkeypatch.setattr(calls, "available", lambda: True)
    monkeypatch.setattr(desktop, "available", lambda: True)
    monkeypatch.setattr(desktop, "Hotkey", Keys)
    monkeypatch.setattr(dictation.Dictation, "prepare", lambda *_, **_k: None)      # no download
    monkeypatch.setattr(calls, "using_microphone", lambda: {})
    monkeypatch.setattr(recording, "microphones", lambda: [("a", "Headset")])
    monkeypatch.setattr(background.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    monkeypatch.setattr(background.macos, "sound_access", lambda *_: True)       # a real Mac would ask somebody
    monkeypatch.setattr(background.macos, "microphone_access", lambda: "yes")
    window.background._sound_ok = True
    window.show()
    yield window.background
    window.recording.recorder = None
    window.cfg.background = False


def test_with_everything_off_nothing_runs(window, beside):
    c = window.cfg
    assert not (c.offer_calls or c.dictate or c.background)
    window.background.refresh()
    assert beside.watcher is beside.dictation is beside.hotkey is beside.tray is None and not Keys.made


def test_the_offer_starts_a_recording_only_when_asked(window, beside, monkeypatch, tmp_path):
    begun = []
    monkeypatch.setattr(window, "begin_recording", lambda path, live_text, what: begun.append((path, what)))
    window.cfg.record_dir = str(tmp_path)
    window.settings_panel.beside.offer.setChecked(True)
    assert beside.watcher
    clock = iter(range(0, 10000, 4))
    monkeypatch.setattr("transcriptor.gui.background.time", SimpleNamespace(monotonic=lambda: next(clock)))
    beside._on_programs({})
    beside._on_programs({"zoom": "Zoom"})
    assert beside.offer is None
    beside._on_programs({"zoom": "Zoom"})
    offer = beside.offer
    assert offer.isVisible() and "Zoom" in offer.title.text() and "tell everyone" in offer.note.text() and not begun
    from PySide6.QtCore import Qt
    assert offer.windowFlags() & Qt.WindowDoesNotAcceptFocus and offer.testAttribute(Qt.WA_ShowWithoutActivating)
    offer.record_btn.click()
    (path, what), = begun
    assert what == "call" and path.name.startswith("Zoom call ") and window.cfg.record_what == "room"
    beside.recording_began()
    assert offer.isVisible() and offer.stop_btn.isVisible() and not offer.record_btn.isVisible()
    beside.recording_ended()
    assert not offer.isVisible()


def test_not_now_never_and_a_call_that_ends(window, beside, monkeypatch):
    window.cfg.offer_calls = True
    beside.refresh()
    clock = iter(range(0, 100000, 4))
    monkeypatch.setattr("transcriptor.gui.background.time", SimpleNamespace(monotonic=lambda: next(clock)))

    def in_use(*names, n=2):
        for _ in range(n):
            beside._on_programs({x.lower(): x for x in names})
    in_use(n=1)
    in_use("Zoom")
    beside.offer.not_now.click()
    in_use("Zoom", n=5)
    assert not beside.offer.isVisible()
    in_use("Zoom", "Slack")
    assert beside.offer.isVisible() and beside.offer.app == ("slack", "Slack")
    beside.offer.never_btn.click()
    assert window.cfg.call_never == {"slack": "Slack"}
    page = window.settings_panel.beside
    page.load(window.cfg)
    assert "Slack" in page.never_text.text() and not page.never_row.isHidden()
    page.again.click()
    assert window.cfg.call_never == {} and page.never_row.isHidden()
    in_use("Zoom", "Slack", "Webex")
    assert beside.offer.app[0] == "webex" and beside.offer.isVisible()
    in_use("Zoom", n=1)
    assert not beside.offer.isVisible()                               # the call was over before an answer
    window.recording.recorder = SimpleNamespace(error="")
    in_use("Teams", n=4)
    window.recording.recorder = None
    in_use("Teams", n=4)
    assert not beside.offer.isVisible()                               # it was being recorded already
    page.offer.setChecked(False)
    assert beside.watcher is None


@pytest.fixture
def dictating(window, beside, monkeypatch):
    """Dictation is on; its model "hears" what the test says."""
    window.settings_panel.beside.dictate.setChecked(True)
    beside.dictation.close()
    started = []

    class Fake:
        active, level = False, 0.5

        def start(self, *args):
            self.active = True
            started.append(args)
            return True

        def finish(self):
            self.active = False
            beside._heard.emit("thinking", {})

        def cancel(self):
            self.active = False

        def prepare(self, *_, **_k):
            pass
        close = cancel
    beside.dictation, beside.started = Fake(), started
    return beside


def press(beside, text=None):
    Keys.made[-1].pressed()
    beside._heard.emit("listening", {})
    Keys.made[-1].released()
    if text:
        beside._heard.emit("text", {"text": text})


def test_dictation_types_into_the_program_in_front(window, dictating, monkeypatch):
    from PySide6.QtWidgets import QApplication
    typed = []
    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: None))
    monkeypatch.setattr(desktop, "front", lambda: 5)
    monkeypatch.setattr(desktop, "obstacle", lambda target: "")
    monkeypatch.setattr(desktop, "type_text", lambda text: typed.append(text) or True)
    QApplication.clipboard().setText("mine")
    window.cfg.language, window.cfg.dictate_language, window.cfg.prompt = "fr", "", "Priya"
    press(dictating, "Good morning.")
    spin(lambda: dictating.bubble.copy_btn.isVisible())
    assert typed == ["Good morning. "] and QApplication.clipboard().text() == "mine"
    assert dictating.started[0][:3] == ("", "fr", "Priya")
    dictating.bubble.copy_btn.click()
    assert QApplication.clipboard().text() == "Good morning."
    window.cfg.dictate_language = "auto"
    press(dictating)
    assert dictating.started[1][1] is None


@pytest.mark.parametrize("why", ["permission", "administrator", "nowhere", "moved", "failed"])
def test_text_that_cant_be_typed_is_on_the_clipboard(window, dictating, monkeypatch, why):
    from PySide6.QtWidgets import QApplication
    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: None))
    fronts = iter([5, 6 if why == "moved" else 5])
    monkeypatch.setattr(desktop, "front", lambda: next(fronts))
    monkeypatch.setattr(desktop, "obstacle", lambda target: "" if why in ("failed", "moved") else why)
    monkeypatch.setattr(desktop, "type_text", lambda text: False)
    press(dictating, f"Kept {why}.")
    spin(lambda: QApplication.clipboard().text() == f"Kept {why}.")
    assert "clipboard" in dictating.bubble.text.text()


def test_dictation_into_transcriptor_itself(window, dictating, monkeypatch):
    from PySide6.QtWidgets import QApplication, QLineEdit
    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: window))
    monkeypatch.setattr(desktop, "type_text", lambda text: pytest.fail("typed like another program"))
    field = window.settings_panel.beside.sample
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: field))
    press(dictating, "First.")
    press(dictating, "Second.")
    spin(lambda: field.text() == "First. Second.")
    key = window.settings_panel.online_key
    assert key.echoMode() == QLineEdit.Password
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: key))
    before = key.text()
    press(dictating, "My secret plan.")
    spin(lambda: QApplication.clipboard().text() == "My secret plan.")
    assert key.text() == before                                       # never into a key or password


def test_press_to_start_and_press_to_stop(window, dictating):
    window.cfg.dictate_hold = False
    press(dictating)
    assert dictating.dictation.active and "again" in dictating.bubble.text.text()
    press(dictating)
    assert not dictating.dictation.active
    window.cfg.dictate_hold = True
    dictating._heard.emit("short", {})
    assert "Hold" in dictating.bubble.text.text()
    dictating._heard.emit("nothing", {})
    assert "Nothing" in dictating.bubble.text.text()
    dictating._heard.emit("failed", {"message": "no device\nmore"})
    assert "no device" in dictating.bubble.text.text() and "more" not in dictating.bubble.text.text()


def test_choosing_a_shortcut(window, beside, monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    page = window.settings_panel.beside
    page.dictate.setChecked(True)
    first = Keys.made[-1]
    assert str(first.shortcut) == window.cfg.dictate_keys and not page.keys_row.isHidden()
    page.keys.choosing.emit(True)
    assert first.stopped                                              # its own keys can be pressed again

    def key(code, mods):
        page.keys.keyPressEvent(QKeyEvent(QEvent.KeyPress, code, mods))
    before = window.cfg.dictate_keys
    key(Qt.Key_Control, Qt.ControlModifier)
    key(Qt.Key_A, Qt.NoModifier)
    assert window.cfg.dictate_keys == before                          # not a letter alone
    key(Qt.Key_D, Qt.ControlModifier | Qt.ShiftModifier)
    assert Shortcut.read(window.cfg.dictate_keys).key == "D"
    page.keys.choosing.emit(False)
    assert str(Keys.made[-1].shortcut) == window.cfg.dictate_keys and not Keys.made[-1].stopped
    Keys.taken = True
    key(Qt.Key_F9, Qt.NoModifier)
    assert "Another program" in page.taken.text() and not page.taken.isHidden()
    page.dictate.setChecked(False)
    assert beside.dictation is None and page.keys_row.isHidden()


def test_the_record_window_mentions_the_offer_once(window, beside):
    from transcriptor.gui.record import RecordDialog
    dlg = RecordDialog(window.cfg, window)
    assert not dlg.tip.isHidden()
    dlg.reject()
    assert window.cfg.call_tip and not window.cfg.offer_calls
    dlg = RecordDialog(window.cfg, window)
    assert dlg.tip.isHidden()
    window.cfg.call_tip = False
    dlg = RecordDialog(window.cfg, window)
    dlg.tip_on.click()
    dlg.reject()
    assert window.cfg.offer_calls


def test_closing_the_window_can_leave_it_running(window, beside):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QCloseEvent
    from PySide6.QtWidgets import QApplication

    def by_hand():
        e = QCloseEvent()
        QApplication.sendEvent(window, e)
        return e.isAccepted()
    window.settings_panel.beside.stay.setChecked(True)
    assert beside.tray and not QApplication.quitOnLastWindowClosed()
    assert not by_hand() and window.isHidden() and window.cfg.background_told
    beside.show_window()
    assert window.isVisible()
    by_hand()
    stopped = []
    window.recording.abandon = lambda: stopped.append(1)
    QApplication.sendEvent(QApplication.instance(), QEvent(QEvent.Quit))      # Quit in the menu, or Command-Q
    assert stopped and beside.tray is None and QApplication.quitOnLastWindowClosed()


def test_an_update_or_restart_really_ends_it(window, beside):
    window.settings_panel.beside.stay.setChecked(True)
    assert window.close() and beside.tray is None


def test_quitting_can_still_be_refused(window, beside, monkeypatch):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication, QMessageBox
    window.settings_panel.beside.stay.setChecked(True)
    window.hide()
    window.recording.recorder = SimpleNamespace(error="", stop=lambda: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    QApplication.sendEvent(QApplication.instance(), QEvent(QEvent.Quit))
    assert window.isVisible() and beside.tray and beside.stays()              # asked in the window, and it stays


def test_settings_survive_and_nonsense_is_put_right(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    config.AppConfig(dictate=True, dictate_keys="Ctrl+F8", dictate_code=119, call_never={"zoom": "Zoom"}).save()
    c = config.AppConfig.load()
    assert (c.dictate, c.dictate_keys, c.dictate_code, c.call_never) == (True, "Ctrl+F8", 119, {"zoom": "Zoom"})
    (tmp_path / "settings.json").write_text('{"dictate_keys": "A", "dictate_code": 3, "dictate_language": "zz", '
                                            '"call_never": {"a": 1}}')
    c = config.AppConfig.load()
    assert (c.dictate_keys, c.dictate_code, c.dictate_language, c.call_never) == (desktop.default_shortcut(), -1, "", {})


def test_the_quick_model(monkeypatch):
    here = {"turbo"}
    monkeypatch.setattr(core, "model_on_disk", lambda name, _dir=None, _lang=None: name in here)
    monkeypatch.setattr(core, "gpu_available", lambda: True)
    loaded = []
    engine = SimpleNamespace(load=lambda name, **_: loaded.append(name), unload=lambda: None)
    d = dictation.Dictation(None, engine=engine)
    d._load(None, "auto", "", None)
    here.clear()
    d._load(None, "auto", "", None)                                   # never a big download for a few words
    assert loaded == ["turbo", "base"] and np.isfinite(dictation.KEEP)
