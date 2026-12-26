"""
Whisper on ordinary graphics chips: Intel and AMD (Vulkan) on Windows, Apple Silicon (Metal).

The transcription engine only knows NVIDIA cards. Whisper has two halves: the encoder listens to
30 seconds of sound at a time, the decoder writes the words. In the Turbo model the encoder is about
three quarters of the work, and it is the kind of work any graphics chip is good at. So a small program
(installer/graphics) runs just that half on the chip, and everything else stays exactly as it is:
the words, their timings, the vocabulary, the silence handling and resuming.

The program is a separate process: a graphics driver that crashes or hangs can't hurt the app. The
chip has to earn its place each time a model is loaded: its answer must match the processor's, and
come sooner. If anything goes wrong later, the processor takes over from that very window of sound.
"""

import hashlib
import os
import re
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

# What people are told when the processor does the work after all (shown through tr()).
MISSING = "No usable graphics chip was found, so the processor is used."
SLOWER = "The graphics chip is no faster than the processor on this computer, so the processor is used."
FAILED = "The graphics chip didn't work properly, so the processor is used instead."
NOTES = (MISSING, SLOWER, FAILED)

START, FIRST, LEAST = 180.0, 120.0, 20.0      # seconds allowed: to start, for the first window, for any other
ALIKE = 0.9                                   # how alike the two answers must be: right ones measured 0.989 and
                                              # up (the processor rounds more), another sound's answer 0.55
WORTH = 0.8                                   # the chip must need less than this share of the processor's time


class GraphicsError(RuntimeError):
    """The graphics chip can't be used. *note*: the sentence for people."""

    def __init__(self, message: str, note: str = FAILED):
        super().__init__(message)
        self.note = note


@dataclass(frozen=True)
class Chip:
    number: str
    kind: str                                 # gpu (a separate card) / igpu (part of the processor)
    name: str


def program() -> Path | None:
    """The helper program: in the built app, or build/ when run from source."""
    name = "transcriptor-graphics" + (".exe" if sys.platform == "win32" else "")
    places = [os.environ.get("TRANSCRIPTOR_GRAPHICS"), Path(getattr(sys, "_MEIPASS", "/nonexistent")) / name,
              Path(__file__).resolve().parents[2] / "build" / name]
    return next((Path(p) for p in places if p and Path(p).is_file()), None)


def _command(*args) -> list:
    path = program()
    if path is None:
        raise GraphicsError("the graphics program is missing", MISSING)
    return ([sys.executable] if path.suffix == ".py" else []) + [str(path), *map(str, args)]


_QUIET = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


@lru_cache(maxsize=1)
def chip() -> Chip | None:
    """The best graphics chip of this computer, or None. Asks the helper once; takes about a second."""
    try:
        said = subprocess.run(_command("--list"), stdin=subprocess.DEVNULL, capture_output=True, timeout=20, **_QUIET)
    except (OSError, subprocess.SubprocessError, GraphicsError):
        return None
    if said.returncode:
        return None
    found = []
    for line in said.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split("\t")
        if len(parts) == 4 and parts[1] in ("gpu", "igpu"):
            found.append(Chip(parts[0], parts[1], re.sub(r"\((R|TM|C)\)", "", parts[3]).strip()))
    return min(found, key=lambda c: c.kind != "gpu", default=None)       # a separate card first


class Encoder:
    """The helper program, running with one model."""

    def __init__(self, on: Chip, model: Path, cancel: threading.Event | None = None):
        self.chip, self.patience, self.cancel = on, FIRST, cancel
        self._said = b""
        self._process = subprocess.Popen(_command("--run", on.number, model), stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, **_QUIET)
        self._listener = threading.Thread(target=self._listen, daemon=True)
        self._listener.start()
        try:
            words = self._within(START, self._process.stdout.readline).split()
            if len(words) != 4 or words[0] != b"ready":
                raise GraphicsError(self._why())
            self.mels, self.frames, self.width = map(int, words[1:])
        except BaseException:
            self.close()
            raise

    def _listen(self) -> None:
        for line in self._process.stderr:
            self._said = (self._said + line)[-2000:]

    def _why(self) -> str:
        self._listener.join(1)
        return self._said.decode("utf-8", "replace").strip() or "the graphics program stopped"

    def _within(self, seconds: float, work):
        """work(), but never waiting longer than *seconds*: a driver can hang in the middle of anything."""
        result, done = [], threading.Event()

        def go():
            try:
                result.append(work())
            except (OSError, ValueError):                # the pipe broke: the program has stopped
                pass
            done.set()
        threading.Thread(target=go, name="graphics", daemon=True).start()
        end = time.monotonic() + seconds
        while not done.wait(0.1):
            if self.cancel is not None and self.cancel.is_set():
                from .core import StopTranscription
                raise StopTranscription
            if time.monotonic() > end:
                raise GraphicsError(f"no answer within {seconds:.0f} seconds")
        if not result or not result[0]:
            raise GraphicsError(self._why())
        return result[0]

    def encode(self, sound):
        """The encoder's output for one window (mels x 2*frames): an array of 1 x frames x width."""
        import numpy as np
        count = self.frames * self.width

        def exchange():
            data = np.ascontiguousarray(sound, dtype=np.float32)
            self._process.stdin.write(struct.pack("<I", data.size) + data.tobytes())
            self._process.stdin.flush()
            head = self._process.stdout.read(4)
            if len(head) < 4 or struct.unpack("<I", head)[0] != count:
                return None
            body = self._process.stdout.read(count * 4)
            return bytearray(body) if len(body) == count * 4 else None      # CTranslate2 wants a writable one
        out = np.frombuffer(self._within(self.patience, exchange), dtype=np.float32)
        if not np.isfinite(out).all() or float(out.std()) < 1e-3:
            raise GraphicsError("the answer was nonsense")
        return out.reshape(1, self.frames, self.width)

    def close(self) -> None:
        try:
            self._process.kill()
            self._process.wait(5)
        except (OSError, subprocess.SubprocessError):
            pass


# --------------------------------------------------------------------------- #
# The check
# --------------------------------------------------------------------------- #
def _test_sound():
    """Thirty seconds of a made-up voice: a gliding hum with syllables, pauses and a little hiss."""
    import numpy as np
    rate, t = 16000, np.arange(480000) / 16000
    pitch = 2 * np.pi * np.cumsum(130 + 30 * np.sin(2 * np.pi * 0.4 * t)) / rate
    voice = sum(np.sin(k * pitch) * (0.6 + 0.4 * np.sin(2 * np.pi * (0.7 + k * 0.13) * t)) / k for k in range(1, 20))
    beat = np.clip(np.sin(2 * np.pi * 3.1 * t) + 0.3, 0, 1) * (np.sin(2 * np.pi * 0.17 * t) > -0.6)
    hiss = np.random.default_rng(7).normal(0, 0.004, len(t))
    return (0.15 * voice * beat + hiss).astype(np.float32)


def _likeness(a, b) -> float:
    """How alike two answers are: the middle cosine of their frames (rounding upsets a few in the pauses)."""
    import numpy as np
    size = np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1)
    return float(np.median((a * b).sum(axis=-1) / np.maximum(size, 1e-9)))


def _reference(whisper, sound, model: Path, threads: int):
    """(some frames of the processor's own answer, the seconds it took). Kept on disk, so this slow
    part of the check runs only once for each model."""
    import numpy as np

    from .core import app_data_dir
    size = model.stat()
    key = hashlib.sha256(f"1|{model}|{size.st_size}|{size.st_mtime_ns}|{threads}".encode()).hexdigest()[:16]
    kept = app_data_dir() / "graphics" / f"{key}.npz"
    try:
        with np.load(kept) as f:
            return f["frames"], float(f["seconds"])
    except (OSError, ValueError, KeyError, EOFError):
        pass
    except Exception:                                   # a damaged file (zipfile.BadZipFile): work it out again
        kept.unlink(missing_ok=True)
    began = time.monotonic()
    frames = np.array(whisper.encode(sound))[0, ::25]
    seconds = time.monotonic() - began
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        np.savez(kept, frames=frames, seconds=seconds)
    except OSError:
        pass
    return frames, seconds


def _checked(whisper, model: Path, threads: int, cancel) -> Encoder:
    """A running encoder that has proved it is right, and worth it, on this computer."""
    on = chip()
    if on is None:
        raise GraphicsError("no graphics chip", MISSING)
    encoder = Encoder(on, model, cancel)
    try:
        sound = whisper.feature_extractor(_test_sound())[:, :2 * encoder.frames]
        encoder.encode(sound)                            # the first one also prepares the chip
        began = time.monotonic()
        ours = encoder.encode(sound)[0, ::25]
        took = time.monotonic() - began
        theirs, seconds = _reference(whisper, sound, model, threads)
        alike = _likeness(ours, theirs) if ours.shape == theirs.shape else 0.0
        if alike < ALIKE:
            raise GraphicsError(f"the answer was wrong (likeness {alike:.3f})")
        if took > WORTH * seconds:
            raise GraphicsError(f"{took:.2f} s, the processor {seconds:.2f} s", SLOWER)
        encoder.patience = max(LEAST, 10 * took)
        encoder.cancel = None                            # from here on Stop waits for the window, as ever
        return encoder
    except BaseException:
        encoder.close()
        raise


def self_test(folder, number: str) -> str:
    """For the builds: run the helper with a real model on chip *number* ("cpu": without any graphics)
    and compare its answer. Returns what to print; raises GraphicsError when it is wrong."""
    import numpy as np
    from faster_whisper import WhisperModel
    whisper = WhisperModel(str(folder), device="cpu", compute_type="int8")
    encoder = Encoder(Chip(number, "", ""), Path(folder) / "model.bin")
    try:
        sound = whisper.feature_extractor(_test_sound())[:, :2 * encoder.frames]
        began = time.monotonic()
        ours = encoder.encode(sound)
        took = time.monotonic() - began
        alike = _likeness(ours, np.array(whisper.encode(sound)))
    finally:
        encoder.close()
    if alike < ALIKE:
        raise GraphicsError(f"wrong answer on {number} (likeness {alike:.3f})")
    return f"graphics program on {number}: ok (likeness {alike:.3f}, {took:.2f} s)"


def attach(engine, whisper, folder, threads: int = 0, cancel: threading.Event | None = None) -> Encoder | None:
    """Let the graphics chip do the encoder's work of *whisper* (a faster_whisper.WhisperModel loaded
    from *folder*). Sets engine.device, or engine.gpu_note when the processor does it all after all."""
    try:
        encoder = _checked(whisper, Path(folder) / "model.bin", threads, cancel)
    except (GraphicsError, OSError) as exc:
        engine.gpu_note = getattr(exc, "note", FAILED)
        _log(exc)
        return None
    on_processor, state = whisper.encode, {"works": True}

    def encode(features):
        window = (encoder.mels, 2 * encoder.frames)
        if state["works"] and features.shape in (window, (1, *window)):
            try:
                from faster_whisper.transcribe import get_ctranslate2_storage
                return get_ctranslate2_storage(encoder.encode(features))
            except Exception as exc:                     # for good: this window, and all that follow
                state["works"] = False
                encoder.close()
                engine.device, engine.gpu_note = "cpu/int8", FAILED
                _log(exc)
        return on_processor(features)
    whisper.encode = encode
    engine.device = f"graphics/{encoder.chip.name}"
    return encoder


def _log(exc: BaseException) -> None:
    """The technical reason, for problem reports."""
    if sys.stderr is not None:
        print(f"Graphics chip not used: {exc}", file=sys.stderr)
