"""Play a recording inside the app, from any moment and at any speed, for checking a transcript
against what was actually said.

Built on Qt's media player, which reads every format Transcriptor transcribes (audio, or the sound
of a video) and keeps the voice's pitch when it is slowed down or sped up. The position it reports
is smoothed between its own updates, so the word being spoken can be followed as it is heard.
"""

import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, QUrl, Signal

from ..i18n import tr

RATES = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)


def available() -> bool:
    """Is Qt's media player installed? (It comes with the PySide6-Addons package.)"""
    try:
        from PySide6 import QtMultimedia  # noqa: F401
        return True
    except ImportError:
        return False


class AudioPlayer(QObject):
    ready = Signal(str)               # "" when the recording can play, otherwise why not
    position = Signal(float)          # seconds into the recording: often while playing, once on a seek
    playing_changed = Signal(bool)
    output_changed = Signal(str)      # the sound now goes to this device (headphones plugged in…)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._player = self._output = None
        self.media: Path | None = None
        self.duration = 0.0
        self.rate = 1.0
        self.loaded = False
        self._loading = False         # between load() and ready(): only then does "loaded" count
        self.no_speakers = False      # no sound device found: it plays, silently
        self._anchor = (0.0, time.monotonic())     # last position the player reported, and when
        self._timer = QTimer(self, interval=30)
        self._timer.timeout.connect(self._tick)

    # -- loading ------------------------------------------------------------- #
    def load(self, media) -> None:
        """Open *media*; ready() follows once it can play (or with the reason it can't)."""
        self.close()
        self.media = Path(media)
        if not available():
            self.ready.emit(tr("Listening needs Qt's media player (the PySide6-Addons package)"))
            return
        if not self.media.exists():
            self.ready.emit("missing")
            return
        from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
        if self._player is None:
            self._player = QMediaPlayer(self)
            self._output = QAudioOutput(self)
            self._player.setAudioOutput(self._output)
            self._player.mediaStatusChanged.connect(self._on_status)
            self._player.errorOccurred.connect(self._on_error)
            self._player.positionChanged.connect(self._on_position)
            self._player.durationChanged.connect(lambda ms: setattr(self, "duration", ms / 1000))
            self._player.playbackStateChanged.connect(self._on_state)
            self._devices = QMediaDevices(self)
            self._devices.audioOutputsChanged.connect(self._follow_default_output)
        self._output.setDevice(QMediaDevices.defaultAudioOutput())
        self.no_speakers = not QMediaDevices.audioOutputs()
        self._loading = True
        self._player.setSource(QUrl.fromLocalFile(str(self.media)))
        self.set_rate(self.rate)

    def _follow_default_output(self):
        """Headphones connected or removed while the app is open: play through whatever Windows now
        uses, as every other player does, without losing the place."""
        from PySide6.QtMultimedia import QMediaDevices
        if self._output is None:
            return
        device = QMediaDevices.defaultAudioOutput()
        self.no_speakers = not QMediaDevices.audioOutputs()
        if device.isNull() or device.id() == self._output.device().id():
            return
        self._output.setDevice(device)
        self.output_changed.emit(device.description())

    def _on_status(self, status):
        from PySide6.QtMultimedia import QMediaPlayer
        if status == QMediaPlayer.LoadedMedia and self._loading:
            self._loading, self.loaded = False, True
            self.duration = self._player.duration() / 1000
            self.ready.emit("")
        elif status == QMediaPlayer.InvalidMedia and self._loading:
            self._loading = False
            self.ready.emit(tr("This recording can't be played"))
        elif status == QMediaPlayer.EndOfMedia:
            self._timer.stop()
            self.position.emit(self.duration)

    def _on_error(self, _error, message):
        if self._loading:
            self._loading = False
            self.ready.emit(tr("This recording can't be played ({message})").format(message=message) if message
                            else tr("This recording can't be played"))

    def _on_position(self, ms):
        self._anchor = (ms / 1000, time.monotonic())
        if not self.is_playing:
            self.position.emit(ms / 1000)

    def _on_state(self, _state):
        playing = self.is_playing
        if playing:
            self._anchor = (self._player.position() / 1000, time.monotonic())
            self._timer.start()
        else:
            self._timer.stop()
        self.playing_changed.emit(playing)

    # -- playing ------------------------------------------------------------- #
    @property
    def is_playing(self) -> bool:
        if self._player is None:
            return False
        from PySide6.QtMultimedia import QMediaPlayer
        return self._player.playbackState() == QMediaPlayer.PlayingState

    def current(self) -> float:
        """Where it is now, in seconds (smoothed while playing)."""
        if self._player is None:
            return 0.0
        at, then = self._anchor
        if self.is_playing:
            at += (time.monotonic() - then) * self.rate
        return max(0.0, min(at, self.duration or at))

    def play(self, at: float | None = None) -> None:
        if not self.loaded:
            return
        if at is not None:
            self.seek(at)
        self._player.play()

    def pause(self) -> None:
        if self.loaded:
            self._player.pause()

    def toggle(self, rewind: float = 0.0) -> None:
        """Play or pause. Resuming goes back *rewind* seconds, to catch the words just before."""
        if self.is_playing:
            self.pause()
        else:
            self.play(max(0.0, self.current() - rewind) if rewind else None)

    def seek(self, seconds: float) -> None:
        if not self.loaded:
            return
        seconds = max(0.0, min(seconds, max(self.duration - 0.05, 0.0)))
        self._player.setPosition(int(seconds * 1000))
        self._anchor = (seconds, time.monotonic())
        self.position.emit(seconds)

    def skip(self, delta: float) -> None:
        self.seek(self.current() + delta)

    def set_rate(self, rate: float) -> None:
        """Slower or faster, keeping the voice's pitch where the player can."""
        self._anchor = (self.current(), time.monotonic())
        self.rate = rate
        if self._player is not None:
            from PySide6.QtMultimedia import QMediaPlayer
            if (hasattr(self._player, "setPitchCompensation")         # Qt 6.10 and later
                    and self._player.pitchCompensationAvailability()
                    != QMediaPlayer.PitchCompensationAvailability.Unavailable):
                self._player.setPitchCompensation(True)
            self._player.setPlaybackRate(rate)

    def close(self) -> None:
        """Stop and let go of the file (so it can be moved or deleted)."""
        self._timer.stop()
        self.loaded = self._loading = False
        self.duration = 0.0
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl())

    def _tick(self):
        self.position.emit(self.current())
