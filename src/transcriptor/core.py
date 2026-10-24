"""
Transcription engine shared by the GUI and the command line tool.

Built on faster-whisper (CTranslate2): same Whisper models and accuracy as
openai-whisper, but roughly 4x faster on CPU and with far lower memory use.
This module has no GUI dependencies and can be used on its own.

The batch runner reports everything through a plain ``emit(kind, **data)``
callback, so front-ends never have to scrape stdout.
"""

import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Tuple

SUPPORTED_EXTENSIONS = frozenset({
    '.mp3', '.m4a', '.ogg', '.wav', '.flac', '.aac', '.wma', '.alac', '.opus',
    '.mp4', '.mkv', '.mov', '.avi', '.webm', '.wmv', '.m4v', '.flv', '.ts',
})

# Ordered from fastest/least accurate to slowest/most accurate.
MODELS = [
    ('tiny',   'Fastest, lowest accuracy'),
    ('base',   'Very fast, basic accuracy'),
    ('small',  'Fast, decent accuracy'),
    ('medium', 'Slower, good accuracy (default)'),
    ('large',  'Slowest, best accuracy (large-v3)'),
    ('turbo',  'large-v3-turbo: near-large quality, faster'),
]
MODEL_NAMES = [name for name, _ in MODELS]
_MODEL_IDS = {'large': 'large-v3'}   # everything else maps to itself

# key -> (file suffix, description). Distinct suffixes so formats never
# overwrite each other or get mistaken for one another.
FORMATS = [
    ('txt',  '.txt',            'Plain text (readable paragraphs)'),
    ('time', '.timestamps.txt', 'Text with [start --> end] timestamps'),
    ('srt',  '.srt',            'SRT subtitle file'),
]
FORMAT_KEYS = [k for k, _, _ in FORMATS]
_FORMAT_SUFFIX = {k: s for k, s, _ in FORMATS}

Segment = Tuple[float, float, str]   # (start, end, text)


class StopTranscription(Exception):
    """Raised internally when the user asks to stop."""


@dataclass
class Settings:
    model: str = 'medium'
    format: str = 'txt'
    language: str | None = None      # None = auto-detect
    overwrite: bool = False
    out_dir: Path | None = None      # None = next to each media file
    vad: bool = False                   # skip silence: faster, but may drop quiet speech


# --------------------------------------------------------------------------- #
# Files / paths
# --------------------------------------------------------------------------- #
def is_media(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS


def find_media_files(directory: Path) -> List[Path]:
    """All supported media files directly inside *directory*, sorted by name."""
    return sorted((f for f in directory.iterdir() if is_media(f)),
                  key=lambda f: f.name.lower())


def has_any_transcript(media: Path, out_dir: Path | None = None) -> bool:
    """Return True if *media* already has a transcript file in any format.

    Checks for every known output suffix (.txt, .srt, .timestamps.txt) next to
    the media file **and** inside *out_dir* (if given).  Also considers
    ``.partial.*`` files as *not* transcribed (they are incomplete).
    """
    for _key, suffix, _desc in FORMATS:
        candidate = (out_dir or media.parent) / (media.stem + suffix)
        if candidate.is_file():
            return True
        # Also check next to the media file if out_dir differs
        if out_dir and out_dir != media.parent:
            local = media.parent / (media.stem + suffix)
            if local.is_file():
                return True
    return False


def find_media_files_recursive(directory: Path,
                                out_dir: Path | None = None,
                                skip_transcribed: bool = True) -> List[Path]:
    """Walk *directory* recursively and return all media files.

    When *skip_transcribed* is True (default) media files that already have a
    transcript next to them (or in *out_dir*) are excluded from the result.
    """
    found: List[Path] = []
    for root, _dirs, files in os.walk(directory):
        root_path = Path(root)
        for name in files:
            f = root_path / name
            if not is_media(f):
                continue
            if skip_transcribed and has_any_transcript(f, out_dir):
                continue
            found.append(f)
    found.sort(key=lambda f: str(f).lower())
    return found


def output_path(media: Path, out_dir: Path | None, fmt: str) -> Path:
    return (out_dir or media.parent) / (media.stem + _FORMAT_SUFFIX[fmt])


def partial_path(out_path: Path) -> Path:
    return out_path.with_name(out_path.stem + '.partial' + out_path.suffix)


def resume_path(media: Path, out_dir: Path | None) -> Path:
    """Sidecar that stores finished segments with timestamps so a stopped file can continue
    exactly where it left off. Format-independent: any output format can be rebuilt from it."""
    return (out_dir or media.parent) / (media.stem + '.resume.jsonl')


@dataclass
class Resume:
    at: float                          # seconds into the media where transcription stopped
    segments: List[Segment]            # everything transcribed so far
    duration: float | None = None      # media length, if it was known


def read_resume(media: Path, out_dir: Path | None = None) -> tuple[str, Resume | None]:
    """Inspect saved progress. Returns (status, resume) where status is
    'none' (nothing saved), 'empty' (a progress file with no text in it),
    'stale' (the media file is a different size than when it was paused) or 'ok'.

    Only the file size is compared, not the modified time: cloud-sync tools such as
    OneDrive rewrite timestamps without changing the recording."""
    try:
        lines = resume_path(media, out_dir).read_text(encoding='utf-8').splitlines()
    except OSError:
        return 'none', None
    try:
        head = json.loads(lines[0])
        size = media.stat().st_size
    except (ValueError, IndexError, OSError):
        return 'empty', None
    if not isinstance(head, dict):
        return 'empty', None
    if head.get('size') is not None and head['size'] != size:
        return 'stale', None
    segments: List[Segment] = []
    for line in lines[1:]:
        try:
            start, end, text = json.loads(line)
            segments.append((float(start), float(end), str(text)))
        except (ValueError, TypeError):
            break                      # a line torn by a crash: keep everything before it
    if not segments:
        return 'empty', None
    return 'ok', Resume(at=segments[-1][1], segments=segments, duration=head.get('duration'))


def load_resume(media: Path, out_dir: Path | None = None) -> Resume | None:
    """Saved progress for *media*, or None if there is none or it no longer applies."""
    return read_resume(media, out_dir)[1]


def discard_resume(media: Path, out_dir: Path | None = None) -> None:
    """Forget saved progress for *media* (used by "restart from the beginning")."""
    resume_path(media, out_dir).unlink(missing_ok=True)
    for fmt in FORMAT_KEYS:
        partial_path(output_path(media, out_dir, fmt)).unlink(missing_ok=True)


def format_clock(seconds: float) -> str:
    """12:34, or 1:02:03 for long media: how a position in a recording is shown to people."""
    seconds = int(max(seconds, 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def format_duration(seconds: float) -> str:
    seconds = int(max(seconds, 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m:02d}m {s:02d}s" if h else f"{m}m {s:02d}s"


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def format_timestamp(seconds: float, srt: bool = False) -> str:
    """HH:MM:SS,mmm for SRT, otherwise MM:SS.cc."""
    if srt:
        ms = int(round(seconds * 1000))
        h, ms = divmod(ms, 3600_000)
        m, ms = divmod(ms, 60_000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    m, s = divmod(seconds, 60)
    return f"{int(m):02d}:{s:05.2f}"


def _line(index: int, start: float, end: float, text: str, fmt: str) -> str:
    if fmt == 'srt':
        return (f"{index}\n{format_timestamp(start, True)} --> "
                f"{format_timestamp(end, True)}\n{text}\n\n")
    if fmt == 'time':
        return f"[{format_timestamp(start)} --> {format_timestamp(end)}] {text}\n"
    return text + " "


def paragraphs(segments: List[Segment], pause_gap: float = 1.4,
               max_chars: int = 400) -> str:
    """Join segments into flowing paragraphs. Nothing is dropped; a new
    paragraph starts on a real pause, or at a sentence end once the current
    paragraph is long."""
    out, current, size, prev_end = [], [], 0, None
    for start, end, text in segments:
        gap = start - prev_end if prev_end is not None else 0.0
        sentence_end = bool(current) and current[-1].endswith(('.', '!', '?', '…', '؟', '。'))
        if current and (gap >= pause_gap or (sentence_end and size > max_chars)):
            out.append(" ".join(current))
            current, size = [], 0
        current.append(text)
        size += len(text) + 1
        prev_end = end
    if current:
        out.append(" ".join(current))
    return "\n\n".join(re.sub(r"\s+", " ", p).strip() for p in out)


def render(segments: List[Segment], fmt: str) -> str:
    if fmt == 'txt':
        return paragraphs(segments) + "\n"
    return "".join(_line(i, s, e, t, fmt) for i, (s, e, t) in enumerate(segments, 1))


class TranscriptWriter:
    """Streams every segment to disk the moment it is produced, so a crash, power
    cut or Stop never loses finished work, then atomically writes the final file.

    Two files are kept while a transcription is in progress:
      * ``<name>.partial.<ext>``  readable text in the chosen format
      * ``<name>.resume.jsonl``   timestamps + text, used to continue after a stop
    """

    def __init__(self, out_path: Path, fmt: str, state_path: Path | None = None,
                 media: Path | None = None, duration: float | None = None,
                 resume: Resume | None = None):
        self.out_path, self.fmt = out_path, fmt
        self.partial = partial_path(out_path)
        self.state_path = state_path
        self.segments: List[Segment] = list(resume.segments) if resume else []
        out_path.parent.mkdir(parents=True, exist_ok=True)
        self._f = open(self.partial, 'w', encoding='utf-8')
        for i, (start, end, text) in enumerate(self.segments, 1):   # re-create the readable copy
            self._f.write(_line(i, start, end, text, fmt))
        self._f.flush()
        self._state = None
        if state_path is not None:
            if resume:
                self._state = open(state_path, 'a', encoding='utf-8')
            else:
                self._state = open(state_path, 'w', encoding='utf-8')
                head = {'v': 1, 'duration': duration}
                if media is not None:
                    st = media.stat()
                    head.update(size=st.st_size, mtime=st.st_mtime)
                self._state.write(json.dumps(head) + '\n')
                self._state.flush()

    @property
    def last_end(self) -> float | None:
        return self.segments[-1][1] if self.segments else None

    def add(self, start: float, end: float, text: str) -> None:
        self.segments.append((start, end, text))
        self._f.write(_line(len(self.segments), start, end, text, self.fmt))
        self._f.flush()
        if self._state is not None:
            self._state.write(json.dumps([start, end, text], ensure_ascii=False) + '\n')
            self._state.flush()

    def _close(self) -> None:
        for f in (self._f, self._state):
            try:
                if f:
                    f.close()
            except Exception:
                pass

    def finish(self) -> Path:
        self._close()
        tmp = self.out_path.with_name(self.out_path.name + '.tmp')
        tmp.write_text(render(self.segments, self.fmt), encoding='utf-8')
        os.replace(tmp, self.out_path)
        self.partial.unlink(missing_ok=True)
        if self.state_path is not None:
            self.state_path.unlink(missing_ok=True)
        return self.out_path

    def abort(self) -> int:
        """Close, keeping the saved progress if there is any. Returns #segments."""
        self._close()
        if not self.segments:
            self.partial.unlink(missing_ok=True)
            if self.state_path is not None:
                self.state_path.unlink(missing_ok=True)
        return len(self.segments)


# --------------------------------------------------------------------------- #
# Model wrapper
# --------------------------------------------------------------------------- #
# Messages that mean "the GPU path is unusable" (missing CUDA libraries, too little memory ...).
_GPU_ERRORS = ('cublas', 'cudnn', 'cuda', 'out of memory', 'nvrtc', 'gpu')


def looks_like_gpu_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(word in text for word in _GPU_ERRORS)


class Engine:
    """Lazily loads a faster-whisper model and keeps it between batches.

    A GPU is only used if it passes a real test run; otherwise (missing CUDA libraries,
    too little video memory, ...) the engine quietly uses the CPU instead."""

    def __init__(self):
        self._model = None
        self._name = None
        self.device = None             # e.g. 'cpu/int8' or 'cuda/float16'
        self.gpu_note = ""             # why the GPU was not used, if it was skipped
        self.allow_gpu = True

    @property
    def on_gpu(self) -> bool:
        return bool(self.device and self.device.startswith('cuda'))

    def load(self, name: str) -> None:
        if self._name == name and self._model is not None:
            return
        model_id = _MODEL_IDS.get(name, name)
        self.gpu_note = ""
        if self.allow_gpu and self._gpu_present():
            try:
                model = self._create(model_id, 'cuda', 'float16')
                self._probe(model)                       # a real run: finds missing DLLs now
                self._set(model, name, 'cuda/float16')
                return
            except Exception as exc:
                self.gpu_note = str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__
        self._set(self._create(model_id, 'cpu', 'int8'), name, 'cpu/int8')

    def use_cpu(self) -> None:
        """Switch to the CPU for good (used when the GPU fails part-way through)."""
        name = self._name
        self.allow_gpu = False
        self._model, self._name = None, None
        if name:
            self.load(name)

    @staticmethod
    def _gpu_present() -> bool:
        try:
            import ctranslate2
            return ctranslate2.get_cuda_device_count() > 0
        except Exception:
            return False

    @staticmethod
    def _create(model_id, device, compute):
        from faster_whisper import WhisperModel  # heavy import, do it lazily
        return WhisperModel(model_id, device=device, compute_type=compute)

    @staticmethod
    def _probe(model) -> None:
        """Transcribe one second of silence: exercises the whole GPU stack."""
        import numpy as np
        segments, _ = model.transcribe(np.zeros(16000, dtype=np.float32), language='en',
                                       beam_size=1, without_timestamps=True)
        list(segments)

    def _set(self, model, name, device):
        self._model, self._name, self.device = model, name, device

    def transcribe(self, media: Path, language: str | None, vad: bool, start: float = 0.0):
        """Returns (lazy segment iterator, info). Audio is decoded once.

        With *start* > 0 transcription begins at that second; segment times stay
        relative to the whole file. (faster-whisper ignores VAD for such a run.)"""
        extra = {'clip_timestamps': [float(start)]} if start > 0 else {}
        return self._model.transcribe(
            str(media), language=language, beam_size=5, vad_filter=vad, **extra)


# --------------------------------------------------------------------------- #
# Batch runner
# --------------------------------------------------------------------------- #
class FileCancelled(Exception):
    """The file being transcribed was removed from the queue."""


class JobQueue:
    """Thread-safe, editable work queue.

    The UI may call set_pending()/cancel() at any moment while the worker
    thread is calling pop(), so files can be added, removed and reordered
    mid-run. Each path is handed out at most once per queue, so a stale UI
    list can never cause a file to be transcribed twice.
    """

    def __init__(self, files=()):
        self._lock = threading.Lock()
        self._pending: List[Path] = list(files)
        self._taken = set()
        self._current: Path | None = None
        self._cancel = False

    def set_pending(self, files) -> None:
        """Replace the waiting list (order = processing order)."""
        with self._lock:
            self._pending = [f for f in files if f not in self._taken]

    def pop(self) -> Path | None:
        with self._lock:
            if not self._pending:
                self._current = None
                return None
            self._current = self._pending.pop(0)
            self._taken.add(self._current)
            self._cancel = False
            return self._current

    def remaining(self) -> int:
        with self._lock:
            return len(self._pending)

    def cancel(self, path: Path) -> None:
        """Abort *path* if it is the file being transcribed right now."""
        with self._lock:
            if path == self._current:
                self._cancel = True

    @property
    def cancelled(self) -> bool:
        with self._lock:
            return self._cancel


Emit = Callable[..., None]


def run_batch(settings: Settings, jobs: JobQueue, emit: Emit, stop: threading.Event,
              engine: Engine | None = None) -> None:
    """Work through *jobs* until it is empty (including files added meanwhile).

    Events sent through *emit* (``media`` is always the source Path):
    loading(model) · fatal(message) · nothing()
    file_start(media,name,index,total) · info(language,probability,duration)
    segment(start,end,text,pct) · file_done(media,path)
    file_skipped(media,reason,total) · file_cancelled(media,count,path)
    file_partial(media,count,path,resume_at) · file_error(media,name,message)
    file_resume(media,at,count,tail) · file_note(text[,media]) · device(device,note)
    done(succeeded,total,elapsed,stopped)
    """
    engine = engine or Engine()
    fmt = settings.format
    t0, ok, seen, started, loaded, stopped = time.time(), 0, 0, 0, False, False

    while True:
        if stop.is_set():
            stopped = True
            break
        media = jobs.pop()
        if media is None:
            break
        seen += 1
        total = seen + jobs.remaining()
        out = output_path(media, settings.out_dir, fmt)

        if not media.exists():
            emit('file_skipped', media=media, reason="file no longer exists", total=total)
            continue
        if not settings.overwrite and out.exists():
            emit('file_skipped', media=media, reason="already has a transcript", total=total)
            continue

        if not loaded:                       # load lazily: nothing to do = no wait
            emit('loading', model=settings.model)
            try:
                engine.load(settings.model)
            except Exception as exc:
                emit('fatal', message=f"Could not load model '{settings.model}': {exc}")
                return
            loaded = True
            emit('device', device=engine.device, note=engine.gpu_note)

        emit('file_start', media=media, name=media.name, index=seen - 1, total=total)
        started += 1
        writer = None
        state = resume_path(media, settings.out_dir)
        for attempt in (1, 2):                         # a second try only after a GPU failure
            status, resume = read_resume(media, settings.out_dir)
            if status == 'stale':
                emit('file_note', media=media, text="The file changed since it was paused, "
                                                    "so it is starting from the beginning.")
            if status in ('stale', 'empty'):
                discard_resume(media, settings.out_dir)
            writer, retry = None, False
            try:
                segments, info = engine.transcribe(media, settings.language, settings.vad,
                                                   start=resume.at if resume else 0.0)
                if resume and resume.at > info.duration + 1:      # saved point is past the end
                    emit('file_note', media=media, text="Saved progress does not match this "
                                                        "recording, so it is starting over.")
                    discard_resume(media, settings.out_dir)
                    resume = None
                    segments, info = engine.transcribe(media, settings.language, settings.vad)
                duration = max(info.duration, 0.001)
                emit('info', language=info.language,
                     probability=info.language_probability, duration=info.duration)
                writer = TranscriptWriter(out, fmt, state, media, info.duration, resume)
                if resume:
                    emit('file_resume', media=media, at=resume.at, count=len(resume.segments),
                         tail=resume.segments[-3:])
                    if resume.at >= info.duration - 0.3:   # nothing left to do: just finalise
                        segments = iter(())
                for seg in segments:
                    text = seg.text.strip()
                    if text:
                        writer.add(seg.start, seg.end, text)
                    emit('segment', start=seg.start, end=seg.end, text=text,
                         pct=min(seg.end / duration, 1.0) * 100)
                    if jobs.cancelled:
                        raise FileCancelled
                    if stop.is_set():
                        raise StopTranscription
                emit('file_done', media=media, path=writer.finish())
                ok += 1
            except (StopTranscription, FileCancelled) as why:
                count = writer.abort() if writer else 0
                if isinstance(why, FileCancelled):
                    emit('file_cancelled', media=media, count=count,
                         path=writer.partial if writer else None)
                    break
                if count:
                    emit('file_partial', media=media, count=count, path=writer.partial,
                         resume_at=writer.last_end)
                stopped = True
                break
            except Exception as exc:
                count = writer.abort() if writer else 0
                if attempt == 1 and engine.on_gpu and looks_like_gpu_error(exc):
                    why = str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__
                    engine.use_cpu()                   # keep the progress, carry on with the CPU
                    emit('device', device=engine.device, note=why)
                    retry = True
                else:
                    emit('file_error', media=media, name=media.name, message=str(exc))
                    if count:
                        emit('file_partial', media=media, count=count, path=writer.partial,
                             resume_at=writer.last_end)
            if not retry:
                break
        if stopped:
            break

    if not started and not stopped:
        emit('nothing')
    emit('done', succeeded=ok, total=seen, elapsed=time.time() - t0, stopped=stopped)
