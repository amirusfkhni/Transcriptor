"""What an online service is doing right now: the step, the part, how far along, and for how long.

The steps come from online.OnlineEngine.on_progress. OpenAI and Groq say nothing while they work on a
part, so the bar moves on by itself then, at the pace of the parts before, and waits just short of the
part's end until the text really arrives."""

import math
import time

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QProgressBar, QVBoxLayout

from .. import core, online
from ..i18n import tr
from .widgets import label

PACE = {"openai": 0.12, "groq": 0.03, "gemini": 0.12}    # seconds of work per second of audio, to begin with
QUIET = 45                                               # seconds without news before saying it can take a while


def clock(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    return f"{seconds // 60}:{seconds % 60:02d}"


class OnlinePanel(QFrame):
    advanced = Signal(float)                             # the file's progress, 0-100, never going back

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("OnlinePanel")
        col = QVBoxLayout(self)
        col.setContentsMargins(18, 10, 18, 12)
        col.setSpacing(6)
        top = QHBoxLayout()
        self.title = label("", "heading")
        self.percent = label("", "muted")
        top.addWidget(self.title, 1)
        top.addWidget(self.percent)
        col.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        col.addWidget(self.bar)
        self.detail = label("", "caption", wrap=True)
        col.addWidget(self.detail)
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._tick)
        self.pace = dict(PACE)
        self.active = False
        self.reset()

    def reset(self):
        self.stage, self.data, self.pct = "", {}, 0.0
        self.since = self.part_since = time.monotonic()
        self.uploaded = 0

    def begin(self):
        """A file is about to be sent."""
        self.reset()
        self.active = True
        self._timer.start()

    def finish(self):
        self.active = False
        self._timer.stop()
        self.hide()

    def update_stage(self, d: dict):
        """One online_progress event."""
        if not self.active:
            self.begin()
        now = time.monotonic()
        if d["stage"] != self.stage or d.get("part") != self.data.get("part"):
            self.since = now
        if d["stage"] == "working" and self.stage != "working":
            self.part_since = now
        if d["stage"] == "received" and d.get("length") and self.stage in ("working", "writing"):
            self.pace[d["service"]] = max((now - self.part_since) / d["length"], 0.005)
        if d["stage"] == "uploading":
            self.uploaded = d.get("size", 0)
        self.stage, self.data = d["stage"], d
        self._advance(d.get("pct", 0.0))
        self._show()

    def _advance(self, pct: float):
        if pct > self.pct:
            self.pct = min(pct, 100.0)
            self.advanced.emit(self.pct)

    def _tick(self):
        d = self.data
        if self.stage == "working" and d.get("duration"):
            expected = max(self.pace.get(d["service"], 0.1) * d["length"], 2.0)
            share = 1 - math.exp(-1.6 * (time.monotonic() - self.part_since) / expected)   # slows down, never arrives
            whole = d["length"] / d["duration"] * 100
            self._advance(d["pct"] + whole * (0.92 - online.UPLOAD_SHARE) * share)
        self._show()

    def _show(self):
        d, stage = self.data, self.stage
        if not stage:
            return
        name = online.name_of(d["service"])
        spent = time.monotonic() - self.since
        many = d.get("parts", 1) > 1
        where = [tr("Part {part} of {parts}").format(part=d["part"], parts=d["parts"])] if many else []
        if many:
            where.append(f"{core.format_clock(d['start'])} – {core.format_clock(d['start'] + d['length'])}")
        sent = f"{self.uploaded / 1048576:.1f} MB"
        if stage == "reading":
            title, extra = tr("Reading the recording…"), []
        elif stage == "preparing":
            title, extra = tr("Preparing the audio…"), []
        elif stage == "uploading":
            title = tr("Uploading to {name}…").format(name=name)
            extra = [tr("{sent:.1f} of {size:.1f} MB").format(sent=d["sent"] / 1048576, size=d["size"] / 1048576)]
        elif stage == "working":
            title = tr("{name} is transcribing…").format(name=name)
            extra = [tr("{size} uploaded").format(size=sent), clock(spent)]
            if spent > QUIET:
                extra.append(tr("still working, this can take a few minutes"))
        elif stage == "writing":
            title = tr("{name} is writing the text…").format(name=name)
            extra = [tr("up to {time}").format(time=core.format_clock(d["at"]))]
        elif stage == "waiting":
            why = {"network": tr("The connection dropped."),
                   "limit": tr("{name} asked to slow down.").format(name=name)
                   }.get(d.get("reason"), tr("{name} had a hiccup.").format(name=name))
            title = why + " " + tr("Trying again in {seconds} s…").format(
                seconds=max(math.ceil(d["seconds"] - spent), 0))
            extra = [tr("nothing is lost")]
        else:
            title, extra = tr("Text received"), []
        self.title.setText(title)
        self.detail.setText("  ·  ".join(where + extra) or tr("Text appears above as soon as it arrives."))
        self.percent.setText(f"{self.pct:.0f}%")
        self.bar.setValue(int(self.pct * 10))
