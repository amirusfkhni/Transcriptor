"""Text while someone is still speaking.

The sound arrives in small blocks. What hasn't been settled yet is transcribed again and again as it
grows, and shown as a draft; when the speaker pauses (or the draft gets long) it is settled and the
next one begins. This is the quick view: when the recording ends, the whole file is transcribed
again with the chosen quality, which is what gets saved.
"""

import threading
import time
from collections import deque
from typing import Callable

import numpy as np

from . import core, telegram
from .core import SAMPLE_RATE

PAUSE = 0.7                     # seconds of silence that end a line
LONGEST = 24.0                  # Whisper hears at most 30 seconds at once
STEP = 1.0                      # at least this much new sound before looking again
BEHIND = 45.0                   # say so when the text is this far behind the speaker


def pick_model(models_dir=None, gpu: bool = False, wanted: str = "turbo", language: str | None = None) -> str:
    """A model quick enough to keep up: the chosen one on a graphics card. On a processor Telegram's,
    much the quickest, when the language is known (a few words are too little to tell it from): if it
    was chosen or is here, or if there is nothing here yet. Otherwise Base (a 145 MB download), or
    Small if it is already here and the processor is a fast one."""
    if gpu and wanted != telegram.NAME:
        return wanted
    if language in telegram.ONLY_HERE:
        return telegram.NAME
    here = core.model_on_disk("base", models_dir) or core.model_on_disk("small", models_dir)
    if language in telegram.PACK_OF and telegram.program() and (
            wanted == telegram.NAME or not here or telegram.ready(models_dir, language)):
        return telegram.NAME
    return "small" if core.auto_threads() >= 8 and core.model_on_disk("small", models_dir) else "base"


def load(engine, model: str, language: str | None = None, models_dir=None, **options) -> None:
    """Loads *model*; without internet to fetch Telegram's, one that is here."""
    try:
        engine.load(model, models_dir=models_dir, **options, **telegram.spoken(model, language))
    except core.DownloadError:
        here = next((m for m in ("small", "base") if core.model_on_disk(m, models_dir)), None)
        if model != telegram.NAME or here is None or language in telegram.ONLY_HERE:
            raise
        engine.load(here, models_dir=models_dir, **options)


def to_16k(block):
    """48 kHz → 16 kHz: the mean of every three samples (enough for speech recognition)."""
    n = len(block) // 3 * 3
    return block[:n].reshape(-1, 3).mean(axis=1)


class LiveText:
    """Feed it sound with add(); it calls *emit* from its own thread:
    loading(model) · download(done,total) · ready() · line(start,text) · draft(lines) · behind(seconds)
    failed(message)"""

    def __init__(self, emit: Callable, model: str = "small", language: str | None = None, task: str = "transcribe",
                 prompt: str = "", models_dir=None, device: str = "auto", engine=None, speech=None):
        self.emit, self.model, self.language, self.task = emit, model, language, task
        self.prompt, self.models_dir, self.device = prompt, models_dir, device
        self.engine = engine or core.Engine()
        self.speech = speech or speech_spans
        self._in: deque = deque()
        self._stop = threading.Event()
        self._thread = None
        self._over = False
        self._guard = core.Guard()
        self._said = ""                              # the last settled words: context for the next line

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def add(self, block) -> None:
        """A block of 48 kHz mono sound."""
        if not self._over:
            self._in.append(to_16k(block))

    def stop(self, wait: float = 0.0) -> None:
        self._stop.set()
        if wait and self._thread:
            self._thread.join(wait)

    # -- the thread --------------------------------------------------------------- #
    def _run(self) -> None:
        try:
            self.emit("loading", model=self.model)
            load(self.engine, self.model, self.language, device=self.device, models_dir=self.models_dir,
                 cancel=self._stop, progress=lambda done, total: self.emit("download", done=done, total=total))
            self.emit("ready")
            self._listen()
        except core.StopTranscription:
            pass
        except Exception as exc:
            if not self._stop.is_set():
                self.emit("failed", message=str(exc) or type(exc).__name__)
        finally:
            self._over = True                                  # collect no more sound
            self._in.clear()
            self.engine.unload()

    def _listen(self) -> None:
        pending, base = np.zeros(0, dtype=np.float32), 0.0     # unsettled sound, and when it began
        looked, cost, told = 0, 0.0, 0.0
        while not self._stop.is_set():
            fresh = []
            while self._in:
                fresh.append(self._in.popleft())
            if fresh:
                pending = np.concatenate([pending, *fresh])
            window = pending[: int(LONGEST * SAMPLE_RATE)]
            full = len(pending) >= int(LONGEST * SAMPLE_RATE)
            step = max(STEP, min(cost * 1.2, 6.0))             # a slow computer looks less often
            if not full and (len(pending) - looked) / SAMPLE_RATE < step:
                self._stop.wait(0.1)
                continue
            waiting = len(pending) / SAMPLE_RATE
            if waiting > BEHIND and waiting - told > 30:
                told = waiting
                self.emit("behind", seconds=waiting)
            looked = len(pending)
            spans = self.speech(window)
            if not spans:                                      # nobody spoke: keep half a second of run-up
                keep = 0 if full else int(0.5 * SAMPLE_RATE)
                cut = len(window) - keep
                pending, base, looked = pending[cut:], base + cut / SAMPLE_RATE, keep
                self.emit("draft", lines=[])
                continue
            begin = max(spans[0][0] - 0.2, 0.0)
            end = spans[-1][1]
            settled = full or len(window) / SAMPLE_RATE - end >= PAUSE
            t0 = time.monotonic()
            lines = self._hear(window[int(begin * SAMPLE_RATE):], base + begin)
            cost = time.monotonic() - t0
            if self._stop.is_set():
                return
            if not settled:
                self.emit("draft", lines=[(s, text) for s, _, text in lines])
                continue
            cut = min(end + 0.3, len(window) / SAMPLE_RATE)
            if full and len(lines) > 1 and len(window) / SAMPLE_RATE - end < PAUSE:
                cut = lines[-1][0] - base                      # cut in mid-sentence: hear the last line again
                lines = lines[:-1]
            for start, _, text in lines:
                text = self._guard.clean(text)
                if text:
                    self.emit("line", start=start, text=text)
                    self._said = (self._said + " " + text)[-200:]
            n = max(int(cut * SAMPLE_RATE), SAMPLE_RATE // 2)
            pending, base, looked = pending[n:], base + n / SAMPLE_RATE, 0
            self.emit("draft", lines=[])

    def _hear(self, audio, offset: float) -> list:
        segments, info = self.engine._model.transcribe(
            audio, language=self.language, task=self.task, beam_size=1, condition_on_previous_text=False,
            vad_filter=False, without_timestamps=False, **core.said_before(self.engine, self.prompt, self._said))
        out = []
        for s in segments:
            text = s.text.strip()
            if text and not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.8):
                out.append((offset + s.start, offset + s.end, text))
        if self.language is None and info.language_probability > 0.8 and out and len(audio) > 6 * SAMPLE_RATE:
            self.language = info.language                      # sure enough: stop guessing at every line
        return out


def speech_spans(audio) -> list:
    """[(start, end)] in seconds where someone is speaking (the Silero model that comes with faster-whisper)."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    options = VadOptions(min_silence_duration_ms=300, speech_pad_ms=100, min_speech_duration_ms=200)
    return [(t["start"] / SAMPLE_RATE, t["end"] / SAMPLE_RATE) for t in get_speech_timestamps(audio, options)]
