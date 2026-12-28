"""Application entry point for the desktop app."""

import faulthandler
import platform
import sys
import threading
import traceback
from pathlib import Path

from .. import APP_NAME, __version__, core
from ..config import AppConfig, config_dir
from ..i18n import tr

_LOG_LIMIT = 2 * 1024 * 1024
_log_file = None


def log_path() -> Path:
    return config_dir() / "transcriptor.log"


def _opened_from_finder() -> bool:
    """A Mac app opened from the Finder or the Dock does have output, but it goes nowhere."""
    import os
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return False
    try:
        return os.fstat(2).st_rdev == os.stat(os.devnull).st_rdev
    except OSError:
        return False


def ensure_stdio() -> None:
    """A windowed .exe has no console: sys.stdout and sys.stderr are None, and any library
    that prints (a progress bar, a warning) would crash with "'NoneType' object has no
    attribute 'write'". Send that output to a log file instead, and enable faulthandler so
    even a native crash leaves a trace behind."""
    global _log_file
    if sys.stdout is not None and sys.stderr is not None:
        if not _opened_from_finder():
            return
        sys.stdout = sys.stderr = None
    try:
        path = log_path()
        if path.exists() and path.stat().st_size > _LOG_LIMIT:
            path.unlink()
        _log_file = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        import os
        _log_file = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = _log_file
    if sys.stderr is None:
        sys.stderr = _log_file
    try:
        faulthandler.enable(_log_file)
    except (RuntimeError, ValueError, OSError):
        pass


def create_app(argv=None):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    from . import icons, winfx
    winfx.set_app_user_model_id("amirusfkhni.Transcriptor")
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("amirusfkhni")
    app.setStyle("Fusion")              # a neutral base that our stylesheet fully controls
    app.setWindowIcon(icons.app_icon())
    return app


def file_opener(app):
    """Listen for the files macOS asks the app to open (see FileOpener below)."""
    from PySide6.QtCore import QEvent, QObject

    class FileOpener(QObject):
        """macOS hands the app the files to open as events, not on the command line: "Open With",
        a double-click on a recording, or files dropped on the Dock icon. Until the window exists
        they are kept for it; after that each one is added to the queue."""

        def __init__(self, app):
            super().__init__(app)
            self.window = None
            self._waiting = []
            app.installEventFilter(self)

        def take(self) -> list:
            out, self._waiting = self._waiting, []
            return out

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.FileOpen:
                path = Path(event.file()) if event.file() else None
                if path and path.exists():
                    if self.window is None:
                        self._waiting += core.find_media_in([path])
                    else:
                        self.window.opened_again([path])
                return True
            return super().eventFilter(obj, event)

    return FileOpener(app)


def install_crash_handler():
    """Log unexpected errors to the settings folder and tell the user."""
    import time

    from PySide6.QtWidgets import QApplication, QMessageBox
    told: dict = {}                                   # where it went wrong -> when it was last said

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            (config_dir() / "error.log").write_text(f"Transcriptor {__version__}\n{text}", encoding="utf-8")
        except OSError:
            pass
        traceback.print_exception(exc_type, exc, tb)      # to the console or the log file
        frames = traceback.extract_tb(tb)
        where = (exc_type, frames[-1].filename, frames[-1].lineno) if frames else (exc_type,)
        again = time.monotonic() - told.get(where, -1e9) < 600   # say, every second from a timer: once is enough
        told[where] = time.monotonic()
        if QApplication.instance() and not again:
            try:
                from .report_dialog import tell_problem
                tell_problem(QApplication.activeWindow(),
                             tr("Something unexpected went wrong: {exc}").format(exc=exc or exc_type.__name__), text)
            except Exception:
                QMessageBox.critical(
                    None, APP_NAME,
                    tr("Something went wrong:\n\n{exc}\n\nDetails were saved to:\n{value}").format(exc=exc, value=config_dir() / 'error.log'))
    sys.excepthook = hook
    # Background threads must not open dialogs; their errors are logged only.
    threading.excepthook = lambda a: traceback.print_exception(a.exc_type, a.exc_value, a.exc_traceback)


def smoke_test() -> int:
    """Start the whole stack headlessly and exit; used by CI to vet the built .exe."""
    import os
    import tempfile
    os.environ["TRANSCRIPTOR_CONFIG_DIR"] = tempfile.mkdtemp(prefix="transcriptor-smoke-")  # keep real settings
    try:
        import av  # noqa: F401
        import ctranslate2  # noqa: F401
        import faster_whisper  # noqa: F401
        import onnxruntime  # noqa: F401
        from PySide6.QtCore import QTimer

        from .main_window import MainWindow
        from .theme import theme

        app = create_app([])
        theme.start(app, "system", "system")
        window = MainWindow(AppConfig())
        window.show()
        window.toggle_settings()
        QTimer.singleShot(800, app.quit)
        app.exec()
        return 0
    except Exception:
        _write_error(traceback.format_exc())
        return 1


def self_test(argv) -> int:
    """End-to-end check of the real engine, run against the built .exe in CI: download the
    tiny model, then transcribe a generated recording into every format, with "skip
    silence" on so the VAD (onnxruntime) is exercised too. Writes a report to --report."""
    import tempfile
    import time
    import wave

    report = Path(argv[argv.index("--report") + 1]) if "--report" in argv else None
    lines = [f"Transcriptor {__version__} self-test", f"python {sys.version.split()[0]}",
             f"frozen={getattr(sys, 'frozen', False)}"]
    ok, work = False, None
    try:
        import os

        import numpy as np
        work = Path(tempfile.mkdtemp(prefix="transcriptor-selftest-"))
        os.environ["HF_HUB_CACHE"] = str(work / "no-shared-models")     # always test the real download
        rate, secs = 16000, 4
        t = np.arange(rate * secs) / rate
        tone = (0.25 * np.sin(2 * np.pi * 220 * t) * (t % 1 < 0.6) * 32767).astype("<i2")
        media = work / "self test.wav"
        with wave.open(str(media), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(tone.tobytes())

        events = []
        settings = core.Settings(model="tiny", formats=tuple(core.FORMAT_KEYS), vad=True,
                                 models_dir=work / "models", device="cpu")
        t0 = time.time()
        core.run_batch(settings, core.JobQueue([media]), lambda k, **d: events.append((k, d)),
                       threading.Event())
        kinds = [k for k, _ in events]
        lines.append(f"events: {' '.join(dict.fromkeys(kinds))}")
        lines += [f"{k}: {d.get('message')}" for k, d in events if k in ("fatal", "file_error")]
        made = [core.output_path(media, None, f) for f in core.FORMAT_KEYS]
        def check(p):
            if not p.exists():
                return "MISSING"
            head = p.read_bytes()[:5]
            if p.suffix == ".pdf" and head != b"%PDF-" or p.suffix == ".docx" and head[:2] != b"PK":
                return "BROKEN"
            return "ok"
        results = {p: check(p) for p in made}
        lines += [f"{p.name}: {r}" for p, r in results.items()]
        try:                                     # the graphics chip's helper came along, and is right
            from .. import graphics
            if not getattr(sys, "frozen", False):
                helper = True
                lines.append("graphics program: only checked in the built app")
            elif graphics.program() is None:
                helper = sys.platform == "darwin" and platform.machine() != "arm64"      # not made for Intel Macs
                lines.append("graphics program: " + ("not on Intel Macs" if helper else "MISSING"))
            else:
                lines.append(graphics.self_test(core.locate_model("tiny", work / "models"), "cpu"))
                helper = True
                chip = graphics.chip()
                lines.append(f"graphics chip: {chip.name if chip else 'none here'}")
        except Exception as exc:
            helper = False
            lines.append(f"graphics program: FAILED {exc!r}")
        try:                                     # Telegram's model: its program came along and runs
            from .. import telegram
            if telegram.program() is None and not getattr(sys, "frozen", False):
                telegram_ok = True
                lines.append("telegram: only checked in the built app")
            else:
                began, model = time.time(), telegram.Model(work / "models")
                sound = core.decode_audio(media)
                found, about = model.transcribe(sound, language="en")
                heard, (told, _sure) = "".join(s.text for s in found), model.detect(sound)
                model.close()
                telegram_ok = True
                lines.append(f"telegram: ok ({time.time() - began:.1f} s, {about.duration:.1f} s of sound, "
                             f"heard {heard!r} {told!r})")
        except Exception as exc:
            telegram_ok = False
            lines.append(f"telegram: FAILED {exc!r}")
        try:                                     # speaker labels: a real model download and run
            from .. import speakers
            os.environ["TRANSCRIPTOR_DATA_DIR"] = str(work / "data")
            speakers.ensure_models()
            turns = speakers.diarize_apart(core.decode_audio(media), 0)
            labelled = True
            lines.append(f"speaker labels: ok ({len(turns)} turns in a beep)")
        except Exception as exc:
            labelled = False
            lines.append(f"speaker labels: FAILED {exc!r}")
        try:                                     # listening along: Qt's media player in the built app
            from PySide6.QtCore import QCoreApplication

            from .. import documents
            from .player import AudioPlayer
            documents._qt()                      # an application object for Qt
            player, answers = AudioPlayer(), []
            player.ready.connect(answers.append)
            player.load(media)
            end = time.time() + 20
            while not answers and time.time() < end:
                QCoreApplication.processEvents()
                time.sleep(0.02)
            player.seek(2.0)
            playable = answers == [""] and abs(player.duration - secs) < 0.2 and abs(player.current() - 2.0) < 0.1
            lines.append(f"player: {'ok' if playable else 'FAILED'} ({answers}, {player.duration:.2f} s)")
            player.close()
        except Exception as exc:
            playable = False
            lines.append(f"player: FAILED {exc!r}")
        try:                                     # the assistant: translation, llama.cpp, the key store
            from .. import assistant, keys
            text = assistant.translate(["Good morning, everyone."], "en", "fr")[0]
            tiny = core.download_files("ggml-org/stories15M_MOE", ["stories15M_MOE-Q8_0.gguf"], work / "tiny")
            from llama_cpp import Llama
            from llama_cpp.llama_chat_format import Jinja2ChatFormatter
            llm = Llama(model_path=str(tiny / "stories15M_MOE-Q8_0.gguf"), n_ctx=256, n_threads=2, verbose=False)
            chunks = llm.create_chat_completion(messages=[{"role": "user", "content": "Once upon a time"}],
                                                max_tokens=8, stream=True)      # as the assistant asks
            story = "".join(c["choices"][0]["delta"].get("content") or "" for c in chunks)
            template = ("{% for m in messages %}<|im_start|>{{ m.role }}\n{{ m.content }}<|im_end|>\n"
                        "{% endfor %}<|im_start|>assistant\n")                  # Qwen's kind of chat template
            chat = Jinja2ChatFormatter(template=template, eos_token="<|im_end|>", bos_token="")(
                messages=[{"role": "user", "content": "Hi"}]).prompt
            story = story if "<|im_start|>user\nHi" in chat else ""
            import anthropic  # noqa: F401
            safe = keys.stored_safely() or sys.platform not in ("win32", "darwin")
            if safe and sys.platform in ("win32", "darwin"):
                keys.put("self-test", "x")
                safe = keys.get("self-test") == "x"
                keys.put("self-test", "")
            helped = bool(text.strip()) and "bonjour" in text.lower() and bool(story.strip()) and safe
            lines.append(f"assistant: {'ok' if helped else 'FAILED'} (translation {text!r}, llama.cpp "
                         f"{story!r}, keys {'safe' if safe else 'NOT SAFE'})")
        except Exception as exc:
            helped = False
            lines.append(f"assistant: FAILED {exc!r}")
        try:                                     # a video with subtitles burned in (H.264 + AAC)
            import av
            import numpy as np

            from .. import exports, video
            clip = work / "clip.mp4"
            with av.open(str(clip), "w") as c:
                v = c.add_stream("libx264", rate=25)
                v.width, v.height, v.pix_fmt = 320, 180, "yuv420p"
                for _ in range(25):
                    for p in v.encode(av.VideoFrame.from_ndarray(np.zeros((180, 320, 3), np.uint8), format="rgb24")):
                        c.mux(p)
                for p in v.encode(None):
                    c.mux(p)
            made = video.burn(clip, [(0.1, 0.9, "Hello")], work / "subtitled.mp4", audio=media)
            with av.open(str(made)) as c:
                kinds_out = sorted(s.type for s in c.streams)
            page = exports.render("html", [(0.0, 1.0, "Hello")], media=media, include_audio=True)
            filmed = kinds_out == ["audio", "video"] and "data:audio/mp4" in page
            lines.append(f"video and exports: {'ok' if filmed else 'FAILED'} ({kinds_out})")
        except Exception as exc:
            filmed = False
            lines.append(f"video and exports: FAILED {exc!r}")
        try:                                             # no sound devices in CI: only that it loads and answers
            from .. import recording
            recording._on_thread(recording._soundcard)
            mics = recording.microphones()
            records = recording.can_record_system() or not getattr(sys, "frozen", False)   # a Mac's helper
            lines.append(f"recording: {'ok' if records else 'FAILED'} ({len(mics)} microphones)")
        except Exception as exc:                         # Linux without a sound server can't load it: not a fault
            records = sys.platform not in ("win32", "darwin")
            lines.append(f"recording: {'not available' if records else 'FAILED'} {exc!r}")
        try:                                             # beside other programs: the real calls, harmlessly
            from .. import calls, desktop
            beside = "not on this system"
            if desktop.available():
                desktop.Hotkey(desktop.Shortcut.read("Ctrl+Alt+Shift+F9"), lambda: None, lambda: None).stop()
                users = calls._windows_users() if sys.platform == "win32" else calls._mac_processes()
                beside = f"ok (shortcut, {len(users)} programs with the microphone or sound, may type: {desktop.may_type()})"
            lines.append(f"calls and dictation: {beside}")
        except Exception as exc:                         # said, but no reason to stop a release: both are extras
            lines.append(f"calls and dictation: FAILED {exc!r}")
        ok = (records and "file_done" in kinds and all(r == "ok" for r in results.values()) and labelled and playable
              and helper and helped and telegram_ok and filmed)
        lines.append(f"took {time.time() - t0:.1f}s")
    except Exception:
        lines.append(traceback.format_exc())
    finally:
        if work is not None:                             # models and test files: several hundred MB
            import shutil
            shutil.rmtree(work, ignore_errors=True)
    lines.append("PASS" if ok else "FAIL")
    text = "\n".join(lines) + "\n"
    print(text)
    if report:
        report.write_text(text, encoding="utf-8")
    return 0 if ok else 1


def _write_error(text: str) -> None:
    try:
        (config_dir() / "error.log").write_text(text, encoding="utf-8")
    except OSError:
        pass


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    ensure_stdio()
    if "--version" in argv:
        print(f"{APP_NAME} {__version__}")
        return 0
    if "--self-test" in argv or "--smoke-test" in argv:
        # Checks run by CI: if one hangs (say, on a dialog nobody can click), print where every
        # thread is stuck and exit, rather than hold the build machine until it gives up.
        faulthandler.dump_traceback_later(1200 if "--self-test" in argv else 240, exit=True)
        return self_test(argv) if "--self-test" in argv else smoke_test()
    if "--finish-update" in argv:                    # started by the old version, from the new one's folder
        from .. import updates
        at = argv.index("--finish-update")
        return updates.finish(Path(argv[at + 1]), int(argv[at + 2]))
    if "--update-now" in argv:
        from .. import updates
        return updates.update_now()
    if "--forget-keys" in argv:                     # the uninstaller, when asked to remove everything
        from .. import assistant, keys, online
        for service in {**assistant.SERVICES, **online.SERVICES}:
            keys.put(service, "")
        return 0

    from PySide6.QtGui import QFont

    from .. import i18n
    cfg = AppConfig.load()
    i18n.set_language(cfg.ui_language)              # before the interface is built

    from .main_window import MainWindow
    from .theme import theme

    app = create_app(argv)
    from . import single
    given = [a for a in argv[1:] if not a.startswith("--") and Path(a).exists()]
    if single.hand_over(given):
        return 0
    install_crash_handler()
    from .. import report
    crash = report.started(config_dir(), log_path() if _log_file else None)
    app.aboutToQuit.connect(lambda: report.closed(config_dir()))
    theme.start(app, cfg.theme, cfg.accent)
    app.setFont(QFont(theme.font_family, 13 if sys.platform == "darwin" else 10))   # a Mac point is smaller

    # "Open with Transcriptor", a drag onto the .exe or the "Send to" menu
    opener = file_opener(app)                         # the Mac way: files dropped on the Dock icon, Open With
    files = list(core.find_media_in(given)) + opener.take()
    window = MainWindow(cfg, files)
    opener.window = window
    window.showMaximized() if cfg.maximized else window.show()
    listener = single.Listener(app)
    listener.opened.connect(window.opened_again)
    app.aboutToQuit.connect(listener.close)            # not when the window only hides (Settings › Calls and dictation)
    from PySide6.QtCore import QTimer
    if crash:
        QTimer.singleShot(1200, lambda: window.problem(
            tr("Transcriptor closed unexpectedly the last time. Your recordings and finished transcripts are safe."), crash))
    if cfg.is_new:
        QTimer.singleShot(300, window.show_welcome)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
