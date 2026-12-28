"""Dictation: a few spoken sentences become text, on this computer, as soon as the speaker stops.

The microphone is open only between start() and finish(). The model is loaded while the first words
are being said and kept for a while afterwards, so that the next time is quicker still. The sound is
never written anywhere.
"""

import threading
from typing import Callable

import numpy as np

from . import core, live, recording
from .core import SAMPLE_RATE

KEEP = 600.0                    # seconds the model stays in memory after it was last needed
TOO_SHORT = 0.35                # seconds: the shortcut was only touched
LONGEST = 300.0                 # seconds, then it ends by itself: it was probably forgotten
SETTLE = 15.0                   # with more sound than this, what came before a pause is written already


class Dictation:
    """One dictation at a time. Calls *emit(kind, **details)* from its own threads:
    listening() · download(done,total) · thinking() · then one of text(text), short(), nothing(), failed(message)"""

    def __init__(self, emit: Callable, opener=None, engine=None, speech=None, keep: float = KEEP):
        self.emit, self.opener, self.keep = emit, opener or recording.open_source, keep
        self.engine, self.speech = engine or core.Engine(), speech or live.speech_spans
        self.level = 0.0                                       # loudness now, for the moving bars
        self._talk: _Talk | None = None
        self._lock = threading.Lock()                          # the model: used by one thread, or let go of
        self._release: threading.Timer | None = None
        self._closed = threading.Event()

    @property
    def active(self) -> bool:
        return self._talk is not None

    def start(self, device: str = "", language: str | None = None, prompt: str = "", models_dir=None,
              compute: str = "auto", model: str = "") -> bool:
        """Opens the microphone. False while the last dictation is still being written."""
        if self._talk is not None:
            return False
        if self._release:
            self._release.cancel()
        talk = self._talk = _Talk()
        threading.Thread(target=self._listen, args=(talk, device), name="dictation", daemon=True).start()
        threading.Thread(target=self._write, args=(talk, language, prompt, models_dir, compute, model),
                         name="dictation-text", daemon=True).start()
        return True

    def prepare(self, models_dir=None, compute: str = "auto", model: str = "",
                language: str | None = None) -> None:
        """Downloads (once) and loads the model ahead of the first use: download(done,total), then ready()
        or failed(message)."""
        def work():
            kind, details = "ready", {}
            try:
                with self._lock:
                    self._load(models_dir, compute, model, self._closed, language)
            except core.StopTranscription:
                return
            except Exception as exc:
                kind, details = "failed", {"message": str(exc) or type(exc).__name__}
            self._keep_for_a_while()
            self.emit(kind, **details)
        threading.Thread(target=work, name="dictation-model", daemon=True).start()

    def _load(self, models_dir, compute, model, cancel, language=None):
        if not model:                                          # the big one only where it is quick and already here
            big = compute != "cpu" and core.model_on_disk("turbo", models_dir) and core.gpu_available()
            model = live.pick_model(models_dir, big, language=language)
        live.load(self.engine, model, language, device=compute, models_dir=models_dir, cancel=cancel,
                  progress=lambda done, total: self.emit("download", done=done, total=total))

    def _keep_for_a_while(self):
        if self._release:
            self._release.cancel()
        self._release = threading.Timer(0 if self._closed.is_set() else self.keep, self._let_go)
        self._release.daemon = True
        self._release.start()

    def finish(self) -> None:
        """The speaker is done: the text follows."""
        if self._talk:
            self._talk.ended.set()

    def cancel(self) -> None:
        """Forget what was said."""
        if self._talk:
            self._talk.cancelled.set()
            self._talk.ended.set()

    def close(self) -> None:
        """No more dictation; the model goes as soon as nothing uses it."""
        self._closed.set()
        self.cancel()
        self._keep_for_a_while()

    def _let_go(self) -> None:
        with self._lock:
            if self._talk is None:
                self.engine.unload()

    # -- the microphone ------------------------------------------------------------ #
    def _listen(self, talk, device):
        try:
            with self.opener(recording.MIC, device) as source:
                self.emit("listening")
                last = False
                while not last:
                    last = talk.ended.is_set()                 # one tenth of a second more: the end of the last word
                    data = np.asarray(source.record(recording.BLOCK), dtype=np.float32)
                    if data.ndim > 1:
                        data = data.mean(axis=1)
                    block = live.to_16k(data)
                    talk.blocks.append(block)
                    talk.seconds += len(data) / recording.RATE
                    self.level = recording._level(float(np.sqrt(np.mean(data ** 2))) if data.size else 0.0)
                    if talk.seconds >= LONGEST:
                        talk.ended.set()
        except Exception as exc:
            talk.problem = str(exc) or type(exc).__name__
            talk.ended.set()
        finally:
            self.level = 0.0
            talk.closed.set()

    # -- the text -------------------------------------------------------------------- #
    def _write(self, talk, language, prompt, models_dir, compute, model):
        kind, details = "nothing", {}
        try:
            with self._lock:
                self._load(models_dir, compute, model, talk.cancelled, language)
                kind, details = self._hear_all(talk, language, prompt)
        except core.StopTranscription:
            pass
        except Exception as exc:
            kind, details = "failed", {"message": str(exc) or type(exc).__name__}
        talk.ended.set()
        self._talk = None
        self._keep_for_a_while()
        if not talk.cancelled.is_set():
            self.emit(kind, **details)

    def _hear_all(self, talk, language, prompt) -> tuple:
        said, pending, looked = [], np.zeros(0, dtype=np.float32), 0
        while not talk.ended.is_set():                         # a long dictation: write as it goes
            pending = talk.take(pending)
            if len(pending) - looked < SETTLE * SAMPLE_RATE:
                talk.ended.wait(0.1)
                continue
            looked = len(pending)
            spans = self.speech(pending)
            cut = max((end for (_, end), (begin, _) in zip(spans, spans[1:], strict=False) if begin - end >= 0.4),
                      default=0.0)
            if cut or not spans:                               # up to the last pause; silence is dropped
                n = int((cut + 0.2) * SAMPLE_RATE) if cut else len(pending) - SAMPLE_RATE // 2
                said += self._hear(pending[:n], spans, language, prompt, said) if cut else []
                pending, looked = pending[n:], 0
        self.emit("thinking") if not talk.cancelled.is_set() else None
        talk.closed.wait(2)
        pending = talk.take(pending)
        if talk.cancelled.is_set():
            return "nothing", {}
        if talk.problem and not talk.seconds:
            return "failed", {"message": talk.problem}
        if talk.seconds < TOO_SHORT:
            return "short", {}
        said += self._hear(pending, self.speech(pending), language, prompt, said)
        text = " ".join(said).strip()
        return ("text", {"text": text}) if text else ("nothing", {})

    def _hear(self, audio, spans, language, prompt, said) -> list:
        spans = [s for s in spans if s[0] < len(audio) / SAMPLE_RATE]
        if not spans:
            return []
        begin = int(max(spans[0][0] - 0.2, 0) * SAMPLE_RATE)
        audio = audio[begin:int((spans[-1][1] + 0.3) * SAMPLE_RATE)]
        found, _info = self.engine._model.transcribe(
            audio, language=language, beam_size=1, condition_on_previous_text=False,
            vad_filter=False, without_timestamps=len(audio) < 25 * SAMPLE_RATE,
            **core.said_before(self.engine, prompt, " ".join(said)[-200:]))
        texts = [s.text.strip() for s in found if not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.8)]
        return [t for t in map(core.Guard().clean, texts) if t]


class _Talk:
    """What belongs to one dictation."""

    def __init__(self):
        self.blocks: list = []
        self.seconds, self.problem = 0.0, ""
        self.ended, self.cancelled, self.closed = threading.Event(), threading.Event(), threading.Event()

    def take(self, pending):
        blocks = self.blocks[:]                                # the microphone's thread may add one meanwhile:
        del self.blocks[:len(blocks)]                          # it stays for the next time
        return np.concatenate([pending, *blocks]) if blocks else pending
