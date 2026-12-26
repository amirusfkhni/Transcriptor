"""Look at the built Mac app on a real Mac, after scripts/build-macos.sh. Writes to dist/mac-check:

    report.txt      what the app's own copy of the sound helper records, and what macOS allows
    installer.png   the disk image as the Finder shows it
    app.png         the app, started from that disk image
    desktop.txt     the shortcut, typing and who uses the microphone (scripts/desktop-check.py)
    *.png           pages of the interface, drawn with the Mac's own fonts

With --sound it only plays a tone and stops the build if the app's sound helper records silence.
"""

import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "mac-check"
sys.path.insert(0, str(ROOT / "src"))
lines = []


def say(text):
    print(text, flush=True)
    lines.append(text)
    (OUT / "report.txt").write_text("\n".join(lines) + "\n")


def run(*cmd, timeout=60):
    try:
        p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, repr(exc)


def sound(app: Path) -> float | None:
    """How loud a played tone came through, 0 to 1; None where macOS doesn't allow recording it."""
    from transcriptor import macos, recording
    os.environ["TRANSCRIPTOR_SOUND_HELPER"] = str(app / "Contents" / "Frameworks" / "transcriptor-sound")
    say(f"helper: {macos.sound_helper()}")
    say(f"microphone: {macos.microphone_access()}  computer sound: {macos.sound_access()}")
    say(f"reduce motion: {macos.reduce_motion()}  performance cores: {macos.fast_cores()}")
    say(f"microphones: {recording.microphones()}")
    heard = []

    def microphone():
        try:
            with recording.open_source(recording.MIC) as source:
                heard.append("opened")
                heard.append(f"gave {len(source.record(48000))} of 48000 frames")
        except Exception as exc:
            heard.append(exc)
    listening = threading.Thread(target=microphone, daemon=True)     # without permission it may never answer
    listening.start()
    listening.join(20)
    say(f"microphone recording: {heard}")
    if recording.microphones() and any(isinstance(h, Exception) for h in heard):
        raise SystemExit("The microphone can't be opened")
    tone = Path(tempfile.mkdtemp()) / "tone.wav"
    with wave.open(str(tone), "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", ""))
        w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / 48000)))
                               for i in range(48000 * 6)))
    player = subprocess.Popen(["afplay", str(tone)])
    loudest = 0.0 if macos.sound_access() else None
    try:
        started = time.time()
        with recording.open_source(recording.SYSTEM) as source:
            say(f"computer sound: opened in {time.time() - started:.1f} s")
            loud = [float(abs(source.record(4800)).max()) for _ in range(30)]
            loudest = max(loud)
            say(f"computer sound: 3 s in {time.time() - started:.1f} s, loudest {loudest:.3f}")
    except Exception as exc:
        say(f"computer sound: {exc!r}")
    player.kill()
    return loudest


def installed(dmg: Path):
    code, out = run("hdiutil", "attach", dmg, timeout=180)
    volume = re.search(r"/Volumes/.*", out)
    if code or not volume:
        return say(f"disk image: {out}")
    volume = Path(volume.group(0))
    say(f"disk image: {sorted(p.name for p in volume.iterdir())}")
    run("open", volume)
    time.sleep(6)
    say(f"picture: {run('screencapture', '-x', OUT / 'installer.png')}")
    support = Path.home() / "Library" / "Application Support" / "Transcriptor"
    support.mkdir(parents=True, exist_ok=True)
    if not (support / "settings.json").exists():
        (support / "settings.json").write_text(json.dumps({"theme": "light"}))
    started = time.time()
    say(f"open: {run('open', volume / 'Transcriptor.app')}")
    time.sleep(25)
    say(f"picture after {time.time() - started:.0f} s: {run('screencapture', '-x', OUT / 'app.png')}")
    say(f"running: {run('pgrep', '-fl', 'Transcriptor.app/Contents/MacOS')}")
    run("osascript", "-e", 'quit app "Transcriptor"', timeout=20)
    time.sleep(3)
    run("hdiutil", "detach", "-force", volume)


def pages():
    os.environ["TRANSCRIPTOR_CONFIG_DIR"] = tempfile.mkdtemp()
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QFont
    from PySide6.QtTest import QTest

    from transcriptor.config import AppConfig
    from transcriptor.gui.app import create_app
    from transcriptor.gui.main_window import MainWindow
    from transcriptor.gui.record import RecordDialog
    from transcriptor.gui.shortcuts import ShortcutsDialog
    from transcriptor.gui.theme import theme
    app = create_app([])
    for mode in ("light", "dark"):
        theme.start(app, mode, "system")
        app.setFont(QFont(theme.font_family, 13))
        win = MainWindow(AppConfig(theme=mode))
        win.resize(1120, 740)
        win.move(QPoint(40, 60))
        win.show()

        def take(widget, name, mode=mode):
            QTest.qWait(900)
            widget.grab().save(str(OUT / f"{name}-{mode}.png"))
        take(win, "start")
        for section in ("transcription", "beside", "general", "about"):
            win.open_settings(section)
            take(win, f"settings-{section}")
        win.close_settings()
        for made, name in ((lambda w=win: RecordDialog(w.cfg, w), "record"), (lambda w=win: ShortcutsDialog(w), "shortcuts")):
            try:
                dialog = made()
                dialog.show()
                take(dialog, name)
                dialog.close()
            except Exception as exc:
                say(f"{name}: {exc!r}")
        win.close()
    say("pages: done")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    say(run("sw_vers")[1].replace("\n", "  "))
    if "--sound" in sys.argv:
        loudest = sound(ROOT / "dist" / "Transcriptor.app")
        if loudest is not None and loudest < .05:
            raise SystemExit("The Mac's own sound was recorded as silence")
        return
    sound(ROOT / "dist" / "Transcriptor.app")
    installed(next((ROOT / "dist").glob("Transcriptor-*.dmg")))
    code, out = run(sys.executable, ROOT / "scripts" / "desktop-check.py", "--report", OUT / "desktop.txt", timeout=120)
    say(f"desktop check, ended with {code}:\n{out}")
    pages()


if __name__ == "__main__":
    main()
