"""Try what works beside other programs on a real Windows or Mac desktop: who uses the microphone, the
shortcut that is heard everywhere, typing into the program in front, and a window that takes no focus.

    python scripts/desktop-check.py [--report file.txt]

It types only into a window of its own. Each line says ok, FAILED, or why it couldn't be tried here.
Ends with an error if anything FAILED.
"""

import ctypes
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ["TRANSCRIPTOR_CONFIG_DIR"] = tempfile.mkdtemp()

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget  # noqa: E402

from transcriptor import calls, desktop, macos  # noqa: E402

TEXT = "Grüße, 世界 😀 and a line long enough for more than one piece. "
WINDOWS, lines = sys.platform == "win32", []


def say(text: str):
    print(text, flush=True)
    lines.append(text)


def wait(ok, seconds=5.0) -> bool:
    end = time.monotonic() + seconds
    while not ok() and time.monotonic() < end:
        QTest.qWait(20)
    return bool(ok())


def microphone_users():
    if WINDOWS:
        import winreg
        root = r"Software\Transcriptor-self-test"                    # the same shape as Windows' own notes
        made = {r"\Some.App_x": (5, 0), r"\Quiet.App_x": (5, 6), r"\NonPackaged\C:#Zoom#Zoom.exe": (5, 0),
                r"\NonPackaged\C:#done.exe": (5, 6)}
        try:
            for path, (began, ended) in made.items():
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root + path) as key:
                    winreg.SetValueEx(key, "LastUsedTimeStart", 0, winreg.REG_QWORD, began)
                    winreg.SetValueEx(key, "LastUsedTimeStop", 0, winreg.REG_QWORD, ended)
            found = sorted(calls._windows_users(root))
        finally:
            for path in (*made, r"\NonPackaged", ""):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, root + path)
        assert found == ["C:#Zoom#Zoom.exe", "Some.App_x"], found
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, calls.CONSENT_STORE) as key:
                there = f"{winreg.QueryInfoKey(key)[0]} programs have notes"
        except OSError as exc:
            there = f"Windows' own notes aren't there: {exc!r}"
        return f"{there}; in use now: {calls._windows_users()}"
    from transcriptor import recording
    before = calls._mac_processes()
    said = ["the microphone never answered"]

    def use():                                                       # our own use must show up, and be left out
        try:
            with recording.open_source(recording.MIC) as source:
                source.record(4800)
                own = [listening for pid, _bundle, listening in calls._mac_processes() if pid == os.getpid()]
                source.record(4800)
            said[0] = f"our own use of the microphone shows as {own}, reported {calls._mac_users()}"
        except Exception as exc:
            said[0] = f"no microphone to try it with ({exc!r})"
    user = threading.Thread(target=use, daemon=True)
    user.start()
    user.join(15)
    own = said[0]
    return f"{len(before)} programs listed, e.g. {[b for _p, b, _l in before if b][:3]}; {own}"


def keys_down() -> str:
    """What Windows thinks is held: now, and as far as this thread's messages have come."""
    if not WINDOWS:
        return ""
    lib, names = desktop._user32(), {"Shift": 0x10, "Ctrl": 0x11, "Alt": 0x12, "Space": 0x20}
    lib.GetKeyState.restype = ctypes.c_int16
    return (f"held now {[n for n, k in names.items() if lib.GetAsyncKeyState(k) & 0x8000]}, "
            f"for this thread {[n for n, k in names.items() if lib.GetKeyState(k) & 0x8000]}")


def tap(shortcut, held=0.3):
    """Presses the shortcut the way a keyboard does, holds it, and lets go."""
    if WINDOWS:
        lib = desktop._user32()
        numbers = [{"Ctrl": 0x11, "Alt": 0x12, "Shift": 0x10, "Win": 0x5B}[m] for m in shortcut.keys] + [shortcut.number()]

        def key(number, up):
            desktop._press(lib, [desktop.Input(1, desktop._AnyInput(ki=desktop._KeyInput(number, 0, 2 if up else 0, 0, 0)))])
    else:
        lib = desktop._quartz()
        masks = {"Ctrl": (0x3B, 0x40000), "Alt": (0x3A, 0x80000), "Shift": (0x38, 0x20000), "Win": (0x37, 0x100000)}
        numbers = [masks[m][0] for m in shortcut.keys] + [shortcut.number()]
        flags = sum(masks[m][1] for m in shortcut.keys)

        def key(number, up):
            event = lib.CGEventCreateKeyboardEvent(None, number, not up)
            lib.CGEventSetFlags(event, 0 if up and number != shortcut.number() else flags)
            lib.CGEventPost(0, event)
            lib.CFRelease(event)
    for n in numbers:
        key(n, False)
        QTest.qWait(20)
    began, seen = time.monotonic(), []
    while time.monotonic() - began < held:
        if not seen or seen[-1][1] != keys_down():
            seen.append((round(time.monotonic() - began, 2), keys_down()))
        QTest.qWait(10)
    if WINDOWS:
        say(f"  while held: {seen}")
    for n in reversed(numbers):
        key(n, True)
        QTest.qWait(20)


def shortcut():
    heard, wanted = [], desktop.Shortcut.read(desktop.default_shortcut())
    key = desktop.Hotkey(wanted, lambda: heard.append(("down", time.monotonic())), lambda: heard.append(("up", time.monotonic())))
    try:
        if WINDOWS:
            try:
                desktop.Hotkey(wanted, None, None)
                raise AssertionError("the same shortcut could be taken twice")
            except desktop.ShortcutTaken:
                pass
        if not desktop.may_type():
            return "registered; not pressed, macOS doesn't let this program press keys"
        tap(wanted)
        if not wait(lambda: len(heard) == 2, 3):
            raise AssertionError(f"registered, but pressing it gave {heard}")
        long = heard[1][1] - heard[0][1]
        assert 0.25 < long < 1, f"held for {long:.2f} s, 0.3 meant"
        return f"pressed, held for {long:.2f} s (0.3 meant) and let go"
    finally:
        key.stop()
        desktop.Hotkey(wanted, None, None).stop()                    # free again


class Field(QLineEdit):
    """Remembers what reached it, for when something didn't."""

    def __init__(self):
        super().__init__()
        self.got = []

    def keyPressEvent(self, e):
        self.got.append((e.text(), e.modifiers().value, e.nativeVirtualKey()))
        super().keyPressEvent(e)


def native_typing():
    """Into a text box of Windows itself, as in Notepad."""
    if not WINDOWS:
        return "only on Windows"
    lib, ptr = desktop._user32(), ctypes.c_void_p
    window = QWidget()
    window.resize(500, 60)
    window.show()
    window.activateWindow()
    if not wait(lambda: window.isActiveWindow() and desktop.front() == int(window.winId()), 6):
        return "not tried: our window didn't come to the front"
    lib.CreateWindowExW.restype = lib.SetFocus.restype = ptr
    lib.CreateWindowExW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32, *[ctypes.c_int] * 4,
                                    ptr, ptr, ptr, ptr]
    lib.SetFocus.argtypes, lib.GetWindowTextW.argtypes = [ptr], [ptr, ctypes.c_wchar_p, ctypes.c_int]
    edit = lib.CreateWindowExW(0, "EDIT", "", 0x50000080, 0, 0, 480, 40, int(window.winId()), None, None, None)
    lib.SetFocus(edit)
    box, text = [], ctypes.create_unicode_buffer(500)
    threading.Thread(target=lambda: box.append(desktop.type_text(TEXT)), daemon=True).start()
    wait(lambda: lib.GetWindowTextW(edit, text, 500) and box and len(text.value) >= len(TEXT))
    assert box == [True] and text.value == TEXT, (box, text.value, keys_down())
    return "typed into a Windows text box, letter for letter"


def typing():
    field, text = Field(), TEXT.replace("\U0001f600", "")          # Qt puts an emoji before the letters still waiting
    field.setWindowTitle("Transcriptor desktop check")
    field.resize(500, 60)
    field.show()
    field.raise_()
    field.activateWindow()
    if not desktop.may_type():
        return "not tried: macOS doesn't let this program type (Accessibility)"
    if not wait(lambda: field.isActiveWindow() and field.hasFocus() and desktop.front(), 6):
        return f"not tried: our window didn't come to the front ({desktop.front()=})"
    front = desktop.front()
    if WINDOWS and front != int(field.winId()):
        return f"not tried: {front} is in front, not our {int(field.winId())}"
    if WINDOWS:
        assert not desktop._raised(os.getpid()), "our own program counts as out of reach"
        assert desktop.obstacle(front) == "", desktop.obstacle(front)
    before, box = keys_down(), []
    threading.Thread(target=lambda: box.append(desktop.type_text(text)), daemon=True).start()
    wait(lambda: box and len(field.text()) >= len(text))
    assert box == [True] and field.text() == text, (box, field.text(), before, keys_down(), field.got[:8])
    return "typed into our own window, letter for letter"


def floating():
    from transcriptor.gui.background import DictationBubble
    field = QLineEdit()
    field.show()
    field.activateWindow()
    wait(field.isActiveWindow, 3)
    before, bubble = desktop.front(), DictationBubble(lambda: 0.5)
    bubble.work("Listening")
    QTest.qWait(500)
    after = desktop.front()
    assert bubble.isVisible() and before == after, (before, after)
    assert WINDOWS or macos.float_over(int(bubble.winId())), "the window would bring Transcriptor to the front"
    kept = "with" if field.isActiveWindow() else "(our window never had the focus, so this says little) with"
    bubble.hide()
    return f"shown {kept} the focus left where it was"


def main() -> int:
    from transcriptor.gui.app import create_app
    from transcriptor.gui.theme import theme
    app = create_app([])
    theme.start(app, "light", "system")
    say(f"desktop check on {sys.platform}, Qt on {QApplication.platformName()}")
    say(f"may type: {desktop.may_type()}  in front: {desktop.front()}")
    bad = 0

    def run():
        nonlocal bad
        for test in (microphone_users, typing, native_typing, shortcut, typing, floating):
            try:
                say(f"{test.__name__.replace('_', ' ')}: ok, {test()}")
            except Exception as exc:
                bad += 1
                say(f"{test.__name__.replace('_', ' ')}: FAILED {exc!r}\n{traceback.format_exc()}")
        app.quit()
    QTimer.singleShot(500, run)
    QTimer.singleShot(90000, lambda: os._exit(3))                    # never hold a build machine
    app.exec()
    if "--report" in sys.argv:
        Path(sys.argv[sys.argv.index("--report") + 1]).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.platform not in ("win32", "darwin"):
        raise SystemExit("Only on Windows and macOS")
    raise SystemExit(main())
