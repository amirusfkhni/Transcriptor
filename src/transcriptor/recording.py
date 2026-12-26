"""Record the microphone, the computer's own sound (a call, a video), or both, straight to disk.

Each source is read on its own thread. A mixer keeps them in step and writes one mono file as it
goes, so a crash or a power cut costs a moment at most: the file is a complete WAV after every
write, and recover() finds it the next time the app starts. When recording ends it becomes a small
.m4a. How loud each source was is remembered too, which is how a call's lines are told apart
afterwards: said into the microphone (You) or heard from the computer (Others).
"""

import contextlib
import os
import sys
import threading
import time
import wave
from collections import deque
from pathlib import Path
from typing import Callable, List

import numpy as np

from . import APP_NAME, macos

RATE = 48000
BLOCK = RATE // 10                        # a tenth of a second: the mixer's step, and one loudness value
LATE = 5                                  # blocks to wait for a source that has fallen behind
SUFFIX = ".recording.wav"                 # a recording still being made (or cut off by a crash)
MIC, SYSTEM = "mic", "system"
SILENT_DEVICE = 5.0                       # seconds without an answer before a source is opened again
QUIET = 10 ** (-52 / 20)                  # quieter than this counts as silence


class RecordingError(RuntimeError):
    """Recording couldn't start or go on, with a message meant for people."""


class NoFileError(RecordingError):
    """The recording can't be written where it should go."""


# --------------------------------------------------------------------------- #
# Sound devices
# --------------------------------------------------------------------------- #
def _soundcard():
    """The sound library, ready for this thread. Never call this on the interface's thread: on
    Windows it sets up COM for the thread, in a way the interface's thread can't have."""
    import warnings

    import soundcard  # first: it sets COM up itself, and fails if that's done
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.ole32.CoInitializeEx(None, 0)       # for every later thread; harmless on the first
    warnings.filterwarnings("ignore", module="soundcard")
    return soundcard


def can_record_system() -> bool:
    """Whether this computer's own sound can be recorded. On a Mac it takes the small helper that the
    downloadable app has inside, and the user's permission (macos.sound_access)."""
    return sys.platform != "darwin" or macos.sound_helper() is not None


def _on_thread(fn, seconds: float = 8.0):
    box = {}

    def work():
        try:
            box["value"] = fn()
        except Exception as exc:
            box["error"] = exc
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(seconds)
    if "error" in box:
        raise box["error"]
    if "value" not in box:
        raise RecordingError("The sound devices didn't answer.")
    return box["value"]


def microphones() -> List[tuple]:
    """[(id, name)], the default one first. Empty when there is none (or no sound library)."""
    def look():
        sc = _soundcard()
        found = [(str(m.id), str(m.name)) for m in sc.all_microphones()]
        try:
            best = str(sc.default_microphone().id)
        except Exception:
            best = ""
        return sorted(found, key=lambda m: m[0] != best)
    try:
        return _on_thread(look)
    except Exception:
        return []


def default_speaker() -> str:
    """Where the computer's sound goes now ("" if that can't be told)."""
    try:
        return str(_soundcard().default_speaker().id)
    except Exception:
        return ""


def open_source(kind: str, device: str = ""):
    """A context manager whose record(n) returns n frames, for the microphone or the computer's sound."""
    if kind == SYSTEM and sys.platform == "darwin":
        return macos.SystemSound()
    sc = _soundcard()
    if kind == SYSTEM:
        source = sc.get_microphone(str(sc.default_speaker().id), include_loopback=True)
    else:
        source = None
        if device:
            source = next((m for m in sc.all_microphones() if str(m.id) == device), None)
        source = source or sc.default_microphone()
    if sys.platform != "darwin":
        return source.recorder(samplerate=RATE, blocksize=BLOCK // 2)
    refused = None
    for size in (512, None, 256, 1024, 4096):            # a Mac takes 512 at most, unless the microphone says otherwise
        try:                                             # (None: what it uses now)
            return source.recorder(samplerate=RATE, blocksize=size)
        except TypeError as exc:
            refused = exc
    raise OSError(str(refused))


# --------------------------------------------------------------------------- #
# Recording
# --------------------------------------------------------------------------- #
def _level(rms: float) -> float:
    """Loudness as a meter shows it, 0..1."""
    return float(min(max((20 * np.log10(max(rms, 1e-6)) + 60) / 50, 0.0), 1.0))


class Listener:
    """How loud a microphone is, before anything is recorded. Nothing it hears is kept."""

    def __init__(self, device: str = "", opener=None):
        self.level, self.problem = 0.0, ""
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._listen, args=(device, opener or open_source), daemon=True)
        self._thread.start()

    def _listen(self, device, opener):
        try:
            with opener(MIC, device) as source:
                while not self._stop.is_set():
                    data = np.asarray(source.record(BLOCK), dtype=np.float32)
                    self.level = _level(float(np.sqrt(np.mean(data ** 2))) if data.size else 0.0)
        except Exception as exc:
            self.level, self.problem = 0.0, str(exc) or type(exc).__name__

    def stop(self, wait: float = 0.0) -> None:
        self._stop.set()
        if wait:
            self._thread.join(wait)


class Recorder:
    """Records until stop(). *on_audio* gets each mixed block (float32 mono at RATE) as it is written."""

    def __init__(self, path: Path, mic: str | None = "", system: bool = False,
                 on_audio: Callable | None = None, opener=open_source):
        self.kinds = ([MIC] if mic is not None else []) + ([SYSTEM] if system else [])
        if not self.kinds:
            raise RecordingError("Choose at least one thing to record.")
        self.path = Path(path)
        self.file = self.path.with_name(self.path.name + SUFFIX)
        self.device, self.on_audio, self.opener = mic or "", on_audio, opener
        self.levels = {k: 0.0 for k in self.kinds}            # loudness now, 0..1, for the meters
        self.loudness = {k: [] for k in self.kinds}           # one RMS value per BLOCK written
        self.problems: dict = {}                              # source -> why it isn't being recorded
        self.marks: List[float] = []
        self.frames = 0
        self.error = ""                                       # why recording stopped by itself
        self.paused = False
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._waiting = {k: deque() for k in self.kinds}
        self._turn = {k: 0 for k in self.kinds}               # which reader is the current one
        self._heard_from = {k: time.monotonic() for k in self.kinds}
        self._speaker = ""
        self._threads: list = []
        self._out = None

    # -- control -------------------------------------------------------------- #
    def start(self, wait: float = 6.0) -> None:
        """Begins recording. Raises RecordingError if no source can be opened."""
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            out = wave.open(str(self.file), "wb")
        except OSError as exc:
            raise NoFileError(f"{self.file.parent}: {exc.strerror or exc}") from exc
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        self._speaker = ""
        if SYSTEM in self.kinds and self.opener is open_source and sys.platform != "darwin":
            self._speaker = default_speaker()                 # (a Mac follows it by itself)
        opened = {k: threading.Event() for k in self.kinds}
        for k in self.kinds:
            self._begin_reading(k, opened[k])
        until = time.monotonic() + wait
        for k in self.kinds:
            if not opened[k].wait(max(until - time.monotonic(), 0.1)):
                self.problems.setdefault(k, "it didn't answer")
        if len(self.problems) == len(self.kinds):
            self._stop.set()
            out.close()
            self.file.unlink(missing_ok=True)
            raise RecordingError("; ".join(self.problems.values()))
        self._out = out
        with self._lock:
            for q in self._waiting.values():
                q.clear()
        for work in (self._mix, self._watch):
            t = threading.Thread(target=work, daemon=True)
            t.start()
            self._threads.append(t)

    @property
    def seconds(self) -> float:
        return self.frames / RATE

    @property
    def running(self) -> bool:
        return self._out is not None and not self._stop.is_set()

    def pause(self, on: bool = True) -> None:
        self.paused = on
        if on:
            self.levels = {k: 0.0 for k in self.kinds}

    def mark(self) -> float:
        """Remember this moment."""
        self.marks.append(round(self.seconds, 2))
        self.keep_notes()
        return self.marks[-1]

    def keep_notes(self) -> None:
        """The marks and who was speaking, beside the sound: a crash loses neither."""
        save_notes(self.file, list(self.marks), activity(self.loudness))

    def stop(self) -> Path:
        """Ends the recording. Returns the file as it is now (finish() makes the small one)."""
        self._stop.set()
        until = time.monotonic() + 6                          # a device that hangs isn't waited for
        for t in self._threads:
            if t is not threading.current_thread():
                t.join(3 if t.is_alive() and time.monotonic() < until else 0)
        if self._out is not None:
            self._out.close()
            self._out = None
            self.keep_notes()
        return self.file

    # -- threads ---------------------------------------------------------------- #
    def _begin_reading(self, kind: str, opened: threading.Event | None = None) -> None:
        self._turn[kind] += 1
        self._heard_from[kind] = time.monotonic()
        t = threading.Thread(target=self._read, args=(kind, opened or threading.Event(), self._turn[kind]), daemon=True)
        t.start()
        self._threads.append(t)

    def _read(self, kind: str, opened: threading.Event, turn: int) -> None:
        """Reads one source. A device that goes away (headphones unplugged) is replaced by the
        current default one; until then the mixer writes silence for it."""
        def current():
            return not self._stop.is_set() and self._turn[kind] == turn
        device, tries = self.device if kind == MIC else "", 0
        while current():
            try:
                # after a problem: the chosen device first, then the default one, in turns
                with self.opener(kind, device if tries % 2 == 0 else "") as source:
                    opened.set()
                    while current():
                        data = np.asarray(source.record(BLOCK), dtype=np.float32)
                        if not current():
                            return
                        self.problems.pop(kind, None)
                        self._heard_from[kind] = time.monotonic()
                        if data.ndim > 1:
                            data = data.mean(axis=1)
                        if self.paused:
                            continue
                        with self._lock:
                            self._waiting[kind].append(data)
            except Exception as exc:
                opened.set()
                if not current():
                    return
                self.problems[kind] = str(exc) or type(exc).__name__
                self.levels[kind] = 0.0
                self._heard_from[kind] = time.monotonic()
                tries += 1
                self._stop.wait(1.0)

    def _watch(self) -> None:
        """Notices a source that stopped answering without an error, and the computer's sound moving to
        another device (headphones put in during a call); both are opened afresh."""
        kept = time.monotonic()
        while not self._stop.wait(1.0):
            now = time.monotonic()
            for kind in self.kinds:
                if now - self._heard_from[kind] > SILENT_DEVICE:
                    self.problems[kind] = "it stopped answering"
                    self.levels[kind] = 0.0
                    self._begin_reading(kind)
            if self._speaker:
                speaker = default_speaker()
                if speaker and speaker != self._speaker:
                    self._speaker = speaker
                    self._begin_reading(SYSTEM)
            if now - kept > 20:
                kept = now
                self.keep_notes()

    def _next_blocks(self) -> dict | None:
        """One block from every source, in step; silence for a source with nothing to give."""
        with self._lock:
            have = {k: len(q) for k, q in self._waiting.items()}
            ready = all(have.values()) or max(have.values()) > LATE
            if not ready:
                return None
            least = min(have.values())
            for q in self._waiting.values():                  # clocks drift apart: drop what one is ahead by
                while least and len(q) > least + LATE * 3:    # (all behind together is a slow disk: keep it)
                    q.popleft()
            return {k: (q.popleft() if q else None) for k, q in self._waiting.items()}

    def _mix(self) -> None:
        try:
            while True:
                blocks = self._next_blocks()
                if blocks is None:
                    if self._stop.is_set():
                        return
                    time.sleep(0.02)
                    continue
                mixed = np.zeros(BLOCK, dtype=np.float32)
                for k, data in blocks.items():
                    rms = 0.0
                    if data is not None and len(data):
                        n = min(len(data), BLOCK)
                        mixed[:n] += data[:n]
                        rms = float(np.sqrt(np.mean(data[:n] ** 2)))
                    self.loudness[k].append(rms)
                    level = _level(rms)
                    self.levels[k] = max(level, self.levels[k] * 0.75)
                peak = float(np.abs(mixed).max())
                if peak > 0.98:                               # both at once can be too loud: no clipping
                    mixed *= 0.98 / peak
                self._out.writeframes((mixed * 32767).astype("<i2").tobytes())
                self.frames += BLOCK
                if self.on_audio:
                    self.on_audio(mixed)
        except Exception as exc:                              # a full disk, usually
            self.error = str(exc) or type(exc).__name__
            self._stop.set()


# --------------------------------------------------------------------------- #
# After recording
# --------------------------------------------------------------------------- #
def finish(file: Path) -> Path:
    """Turns "<name>.m4a.recording.wav" into "<name>.m4a" (about 45 MB an hour) and removes the
    WAV. If that can't be done, the WAV is kept as "<name>.wav": the sound is never lost. The small
    file only gets its name when it is whole, so being cut off here leaves the WAV to recover."""
    file = Path(file)
    base = file.with_name(file.name.removesuffix(SUFFIX))
    part = file.with_name(file.name.removesuffix(".wav") + ".part")
    try:
        _encode(file, part)
        if abs(_length(part) - _length(file)) > 1.0:
            raise ValueError("the shorter copy is incomplete")
        out = _free(base.with_suffix(".m4a"))
        os.replace(part, out)
    except Exception:
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
        out = _free(base.with_suffix(".wav"))
        _patiently(lambda: os.replace(file, out))
    else:
        with contextlib.suppress(OSError):
            _patiently(file.unlink)
    _move_notes(file, out)
    return out


def _patiently(do: Callable, tries: int = 6):
    """An antivirus or a synced folder may hold a new file for a moment."""
    for n in range(tries):
        try:
            return do()
        except PermissionError:
            if n == tries - 1:
                raise
            time.sleep(0.5 * (n + 1))


def _free(path: Path) -> Path:
    n, wanted = 2, path
    while path.exists():
        path = wanted.with_name(f"{wanted.stem} ({n}){wanted.suffix}")
        n += 1
    return path


def _length(path: Path) -> float:
    import av
    with av.open(str(path)) as c:
        s = c.streams.audio[0]
        return float(s.duration * s.time_base) if s.duration else float(c.duration or 0) / 1e6


def _encode(src: Path, dst: Path) -> None:
    import av
    with av.open(str(src)) as inp, av.open(str(dst), "w", format="mp4") as out:
        stream = out.add_stream("aac", rate=RATE)
        stream.bit_rate = 96000
        stream.layout = "mono"
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=RATE, frame_size=1024)
        for frame in inp.decode(audio=0):
            for f in resampler.resample(frame):
                out.mux(stream.encode(f))
        for f in resampler.resample(None):
            out.mux(stream.encode(f))
        out.mux(stream.encode(None))


def repair(file: Path) -> bool:
    """Makes a cut-off WAV readable: its header may be one write behind the sound in it."""
    size = Path(file).stat().st_size
    if size <= 44:
        return False
    data = (size - 44) // 2 * 2
    with open(file, "r+b") as f:
        if f.read(4) != b"RIFF":
            return False
        f.seek(4)
        f.write(min(36 + data, 0xFFFFFFFF).to_bytes(4, "little"))
        f.seek(40)
        f.write(min(data, 0xFFFFFFFF).to_bytes(4, "little"))
    return data > RATE                                        # half a second or more


def recover(folder: Path) -> List[Path]:
    """Recordings a crash cut off, made whole and ready to transcribe."""
    out = []
    try:
        files = sorted(Path(folder).glob("*" + SUFFIX))
    except (OSError, ValueError):
        return out
    for file in files:
        try:
            if time.time() - file.stat().st_mtime < 5:        # another window may be recording it now
                continue
            file.with_name(file.name.removesuffix(".wav") + ".part").unlink(missing_ok=True)
            if repair(file):
                out.append(finish(file))
        except OSError:
            continue
    return out


def default_folder() -> Path:
    docs = Path.home() / "Documents"
    return (docs if docs.is_dir() else Path.home()) / f"{APP_NAME} recordings"


def new_path(folder: Path, title: str = "") -> Path:
    from .core import clean_name
    stamp = time.strftime("%Y-%m-%d %H.%M")
    name = clean_name(title) if title.strip() else ""
    return _free(Path(folder) / (f"{name} {stamp}.m4a" if name else f"Recording {stamp}.m4a"))


# --------------------------------------------------------------------------- #
# Who said it: You (the microphone) or Others (the computer's sound), and marked moments
# --------------------------------------------------------------------------- #
YOU, OTHERS = 1, 2


def activity(loudness: dict) -> str:
    """One digit per BLOCK: 0 silence, 1 YOU, 2 OTHERS; "" unless both sources were recorded. The
    microphone also hears a call played on loudspeakers, so whenever the computer is making sound,
    that is who counts as talking."""
    mic, system = loudness.get(MIC) or [], loudness.get(SYSTEM) or []
    return "".join(str(OTHERS) if s > QUIET else str(YOU) if m > QUIET else "0"
                   for m, s in zip(mic, system, strict=False))


def who_spoke(active: str, segments) -> List[int]:
    """YOU, OTHERS or 0 for each (start, end, text)."""
    per, out = RATE / BLOCK, []
    for start, end, _ in segments:
        a = int(start * per)
        part = active[a:max(int(end * per), a + 1)]
        you, others = part.count(str(YOU)), part.count(str(OTHERS))
        out.append(0 if not you and not others else OTHERS if others > you else YOU)
    return out


def _notes_path(media: Path) -> Path:
    import hashlib

    from . import core
    key = hashlib.sha1(core._norm_path(media).encode("utf-8")).hexdigest()[:20]
    return core.app_data_dir() / "recordings" / f"{key}.json"


def save_notes(media: Path, marks, active: str) -> None:
    """Kept until the recording is transcribed, even if that is after the app was closed."""
    import json
    if not marks and not active:
        return
    try:
        path = _notes_path(media)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")                    # a crash while writing leaves the earlier ones
        tmp.write_text(json.dumps({"marks": list(marks), "active": active}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _move_notes(old: Path, new: Path) -> None:
    with contextlib.suppress(OSError):
        os.replace(_notes_path(old), _notes_path(new))


def enrich(media: Path, outputs, you: str = "You", others: str = "Others") -> bool:
    """Adds what the recording knew to its finished transcript: the moments marked while recording,
    and who was speaking. Voices already told apart keep their labels; the one heard mostly through
    the microphone is named *you*."""
    import json

    from . import core
    path = _notes_path(media)
    try:
        notes = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(notes, dict):
        return False
    found = core.load_review(media, outputs)
    if not found or not found.segments:
        return False
    marks, who = notes.get("marks") or [], who_spoke(notes.get("active") or "", found.segments)
    if marks:
        found.meta["moments"] = [{"at": m, "note": ""} for m in marks]
    if any(who):
        names = dict(found.meta.get("speaker_names") or {})
        if any(found.speakers):
            share: dict = {}
            for voice, source in zip(found.speakers, who, strict=False):
                if voice and source:
                    share.setdefault(voice, []).append(source == YOU)
            best = max(share, key=lambda v: sum(share[v]) / len(share[v]), default=0)
            if best and sum(share[best]) / len(share[best]) >= 0.6:
                names.setdefault(str(best), you)
        elif len(set(who) - {0}) > 1:                     # one side only: nothing to tell apart
            found.speakers = who
            names.update({str(YOU): you, str(OTHERS): others})
        found.meta["speaker_names"] = names
    written = core.save_transcript(outputs, found.segments, found.words, found.meta, found.speakers)
    core.write_review(media, found.segments, found.words, found.speakers, found.meta, written)
    path.unlink(missing_ok=True)
    return True
