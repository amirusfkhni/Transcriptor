"""Play a recording from any point, for checking a transcript line by line.

Uses Windows' own waveOut audio API through ctypes, so no media framework has to be bundled.
The recording is decoded with the same decoder the transcription uses (16 kHz mono: plenty for
listening to speech). Elsewhere playback is simply unavailable.
"""

import ctypes
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from .. import core

RATE = core.SAMPLE_RATE
AVAILABLE = sys.platform == "win32"


class _WaveOut:
    """The bare minimum of waveOut: one buffer, play, pause, resume, position."""

    def __init__(self):
        from ctypes import wintypes
        self.winmm = ctypes.windll.winmm

        class WAVEFORMATEX(ctypes.Structure):
            _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD),
                        ("nSamplesPerSec", wintypes.DWORD), ("nAvgBytesPerSec", wintypes.DWORD),
                        ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
                        ("cbSize", wintypes.WORD)]

        class WAVEHDR(ctypes.Structure):
            _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),
                        ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_size_t),
                        ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                        ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]

        class MMTIME(ctypes.Structure):
            _fields_ = [("wType", wintypes.UINT), ("u", wintypes.DWORD), ("pad", wintypes.DWORD)]

        self.WAVEHDR, self.MMTIME = WAVEHDR, MMTIME
        fmt = WAVEFORMATEX(1, 1, RATE, RATE * 2, 2, 16, 0)            # PCM, mono, 16-bit
        self.handle = ctypes.c_void_p()
        self.winmm.waveOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.UINT,
                                           ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
        for name in ("waveOutPrepareHeader", "waveOutUnprepareHeader", "waveOutWrite"):
            getattr(self.winmm, name).argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        self.winmm.waveOutGetPosition.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        for name in ("waveOutPause", "waveOutRestart", "waveOutReset", "waveOutClose"):
            getattr(self.winmm, name).argtypes = [ctypes.c_void_p]
        code = self.winmm.waveOutOpen(ctypes.byref(self.handle), 0xFFFFFFFF, ctypes.byref(fmt), 0, 0, 0)
        if code:
            raise OSError(code, "No sound output was found" if code in (2, 6) else f"Sound output error {code}")
        self.header = None
        self._data = None

    def play(self, pcm: bytes) -> None:
        self.reset()
        self._data = ctypes.create_string_buffer(pcm, len(pcm))
        self.header = self.WAVEHDR(ctypes.cast(self._data, ctypes.c_void_p), len(pcm), 0, 0, 0, 0, None, 0)
        size = ctypes.sizeof(self.header)
        self.winmm.waveOutPrepareHeader(self.handle, ctypes.byref(self.header), size)
        self.winmm.waveOutWrite(self.handle, ctypes.byref(self.header), size)

    def pause(self):
        self.winmm.waveOutPause(self.handle)

    def resume(self):
        self.winmm.waveOutRestart(self.handle)

    def played(self) -> float:
        """Seconds played since the last play()."""
        t = self.MMTIME(2, 0, 0)                                      # TIME_SAMPLES
        self.winmm.waveOutGetPosition(self.handle, ctypes.byref(t), ctypes.sizeof(t))
        return t.u / RATE

    def finished(self) -> bool:
        return self.header is None or bool(self.header.dwFlags & 0x1)   # WHDR_DONE

    def reset(self):
        if self.header is not None:
            self.winmm.waveOutReset(self.handle)
            self.winmm.waveOutUnprepareHeader(self.handle, ctypes.byref(self.header), ctypes.sizeof(self.header))
            self.header = self._data = None

    def close(self):
        self.reset()
        self.winmm.waveOutClose(self.handle)


class AudioPlayer(QObject):
    """Loads a recording in the background, then plays it from any second."""

    ready = Signal(str)               # "" when it can play, otherwise why not
    position = Signal(float)          # seconds into the recording, while playing
    playing_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pcm = None
        self._out = None
        self._offset = 0.0
        self._paused = False
        self._load_id = 0                 # a load that finishes after close() is thrown away
        self._timer = QTimer(self, interval=80)
        self._timer.timeout.connect(self._tick)
        self.duration = 0.0

    @property
    def is_playing(self) -> bool:
        return self._timer.isActive() and not self._paused

    def load(self, media: Path) -> None:
        if not AVAILABLE:
            self.ready.emit("Listening is available in the Windows app")
            return
        if not Path(media).exists():
            self.ready.emit("The recording was moved or deleted, so it can't be played")
            return

        self._load_id += 1
        load_id = self._load_id

        def work():
            pcm, out, duration = None, None, 0.0
            try:
                import numpy as np
                audio = core.decode_audio(Path(media))
                pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
                duration = len(audio) / RATE
                out = _WaveOut()
                message = ""
            except OSError as exc:
                message = exc.strerror or str(exc)
            except Exception as exc:
                message = f"The recording can't be played: {exc}"
            if load_id != self._load_id:              # closed meanwhile
                if out is not None:
                    out.close()
                return
            self._pcm, self._out, self.duration = pcm, out, duration
            self.ready.emit(message)

        threading.Thread(target=work, name="audio-load", daemon=True).start()

    def play(self, start: float = 0.0) -> None:
        if self._out is None:
            return
        start = max(0.0, min(start, self.duration))
        self._offset = start
        self._paused = False
        self._out.play(self._pcm[int(start * RATE) * 2:])
        self._timer.start()
        self.playing_changed.emit(True)

    def toggle(self, start: float | None = None) -> None:
        if self._out is None:
            return
        if self.is_playing:
            self._out.pause()
            self._paused = True
            self.playing_changed.emit(False)
        elif self._paused and start is None:
            self._out.resume()
            self._paused = False
            self.playing_changed.emit(True)
        else:
            self.play(start or 0.0)

    def stop(self) -> None:
        if self._out is not None:
            self._out.reset()
        self._timer.stop()
        self._paused = False
        self.playing_changed.emit(False)

    def close(self) -> None:
        self._load_id += 1
        self._timer.stop()
        if self._out is not None:
            self._out.close()
            self._out = None
        self._pcm = None

    def _tick(self):
        if self._out is None or self._out.finished():
            self.stop()
            return
        self.position.emit(self._offset + self._out.played())
