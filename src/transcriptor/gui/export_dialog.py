"""Export a finished transcript (or convert a transcript file) into any format, including a web
page that plays the recording and a video with the subtitles burned in."""

import threading
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from .. import core, exports, video
from ..config import PAUSE_LENGTHS
from ..i18n import here, tr
from . import winfx
from .theme import theme
from .widgets import ComboBox, IconButton, Segmented, label

VIDEO = "video"


@dataclass
class Source:
    """What is exported: a transcript and, if there is one, its recording."""
    segments: list
    words: list | None = None
    speakers: list | None = None
    meta: dict = field(default_factory=dict)
    media: Path | None = None
    name: str = "Transcript"

    @property
    def timed(self) -> bool:
        return bool(self.segments) and all(s >= 0 for s, _e, _t in self.segments)


class _Worker(QObject):
    progress = Signal(float)
    finished = Signal(str, str, str)          # path ("" if not), error message, details

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancel = threading.Event()

    def run(self, work):
        def go():
            try:
                path = work(self.progress.emit, self.cancel)
            except core.StopTranscription:
                self.finished.emit("", "", "")
            except video.VideoError as exc:
                self.finished.emit("", str(exc), traceback.format_exc())
            except Exception as exc:
                self.finished.emit("", tr("The export failed: {exc}").format(exc=exc), traceback.format_exc())
            else:
                self.finished.emit(str(path), "", "")
        threading.Thread(target=go, name="export", daemon=True).start()


class PauseChoice(QWidget):
    """Whether to write the pauses in, and how long they must be."""

    def __init__(self, pauses: tuple = (False, 0.5), parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.on = QCheckBox(tr("Mark pauses"))
        self.on.setToolTip(tr("For verbatim transcripts: (.) is a pause under a second, (2 s) a longer one"))
        self.on.setChecked(pauses[0])
        self.length = ComboBox()
        self.length.setAccessibleName(tr("Shortest pause to mark"))
        for seconds in PAUSE_LENGTHS:
            self.length.addItem(tr("of {seconds:g} s or longer").format(seconds=seconds), seconds)
        self.length.setCurrentIndex(max(self.length.findData(pauses[1]), 0))
        self.length.setMinimumContentsLength(15)
        self.length.setEnabled(pauses[0])
        self.on.toggled.connect(self.length.setEnabled)
        row.addWidget(self.on)
        row.addWidget(self.length)
        row.addStretch()

    @property
    def choice(self) -> tuple:
        return self.on.isChecked(), self.length.currentData()

    @property
    def seconds(self) -> float:
        return self.length.currentData() if self.on.isChecked() and self.isEnabled() else 0


class ExportDialog(QDialog):
    problem = Signal(str, str)

    def __init__(self, source: Source, parent=None, converting: bool = False, last: str = "docx",
                 pauses: tuple = (False, 0.5)):
        super().__init__(parent)
        self.src = source
        title = tr("Convert a transcript") if converting else tr("Export")
        self.setWindowTitle(title)
        self.setMinimumWidth(640)
        self.chosen = last
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(8)
        root.addWidget(label(title, "title"))
        intro = (tr("“{name}” as another kind of file. Everything is kept: the text, the times and the speakers.").format(name = source.name) if converting else
                 tr("Save “{name}” as it is now, with your corrections and speakers' names.").format(name = source.name))
        root.addWidget(label(intro, "muted", wrap=True))

        self.list = QListWidget()
        self.list.setObjectName("ExportList")
        self.list.setMinimumHeight(260)
        self.list.setAccessibleName(tr("Kind of file"))
        self.can_video = bool(source.media and source.timed and video.has_video(source.media))
        for key, _suffix, name, desc in exports.EXPORTS + [(VIDEO, ".mp4", tr("Video with subtitles"), "")]:
            if key == VIDEO and not self.can_video:
                continue
            item = QListWidgetItem(tr("{name}  —  {desc}").format(
                name=tr(name), desc=tr(desc) if desc else tr("the video, with the subtitles burned in")))
            item.setData(Qt.UserRole, key)
            if key in exports.NEEDS_TIMES and not source.timed:
                item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
                item.setToolTip(tr("This transcript has no times, which this format needs."))
            self.list.addItem(item)
        self.list.currentItemChanged.connect(lambda *_: self._on_format())
        root.addWidget(self.list, 1)

        self.audio = QCheckBox(tr("Include the recording, so the page plays it (adds about 3 MB for 10 minutes)"))
        self.audio.setChecked(True)
        self.audio.toggled.connect(lambda *_: None)
        root.addWidget(self.audio)
        self.pauses = PauseChoice(pauses)
        self.pauses.setEnabled(source.timed)
        root.addWidget(self.pauses)
        self.size_row = QHBoxLayout()
        self.size_label = label(tr("Subtitle size"), "label")
        self.size = Segmented([("0.045", tr("Small"), ""), ("0.055", tr("Medium"), ""), ("0.07", tr("Large"), "")])
        self.size.set_value("0.055")
        self.size_row.addWidget(self.size_label)
        self.size_row.addWidget(self.size, 1)
        root.addLayout(self.size_row)

        root.addWidget(label(tr("Save as"), "label"))
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setAccessibleName(tr("Save as"))
        self._agreed = ""                                # a file the user already said may be replaced
        browse = IconButton(tr("Browse"), "folder", size=16, color="text")
        browse.clicked.connect(self._browse)
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        root.addLayout(row)

        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.hide()
        root.addWidget(self.bar)
        self.status = label("", "caption", wrap=True)
        root.addWidget(self.status)

        foot = QHBoxLayout()
        self.show_btn = IconButton(here(tr("Show in folder"), tr("Show in Finder")), "folder", variant="ghost", color="text2", size=15)
        self.show_btn.clicked.connect(self._show)
        self.show_btn.hide()
        foot.addWidget(self.show_btn)
        foot.addStretch()
        self.close_btn = IconButton(tr("Close"))
        self.close_btn.clicked.connect(self._close)
        foot.addWidget(self.close_btn)
        self.go = IconButton(tr("Export"), "download", variant="primary", color="on_accent")
        self.go.setDefault(True)
        self.go.clicked.connect(self.export)
        foot.addWidget(self.go)
        root.addLayout(foot)

        self.worker: _Worker | None = None
        self.saved: Path | None = None
        start = next((i for i in range(self.list.count())
                      if self.list.item(i).data(Qt.UserRole) == last and self.list.item(i).flags() & Qt.ItemIsEnabled),
                     0)
        self.list.setCurrentRow(start)
        theme.changed.connect(self._style_titlebar)

    # -- choices ----------------------------------------------------------------- #
    @property
    def fmt(self) -> str:
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else "txt"

    def _suffix(self, fmt) -> str:
        return ".mp4" if fmt == VIDEO else exports.SUFFIX[fmt]

    def _default_path(self, fmt) -> Path:
        base = self.src.media if self.src.media else Path(self.src.meta.get("_from") or Path.home() / "Transcript")
        stem = Path(base).stem
        if fmt == VIDEO:
            stem += " (subtitled)"
        out = Path(base).with_name(stem + self._suffix(fmt))
        if self.src.meta.get("_from") and out == Path(self.src.meta["_from"]):
            out = out.with_name(stem + " (converted)" + self._suffix(fmt))
        return out

    def _on_format(self):
        fmt = self.fmt
        self.chosen = fmt
        self.audio.setVisible(fmt == "html" and self.src.media is not None and self.src.media.exists())
        self.pauses.setVisible(fmt in exports.PAUSES)
        for w in (self.size_label, self.size):
            w.setVisible(fmt == VIDEO)
        current = Path(self.path.text()) if self.path.text() else None
        if current is None or current.parent == Path("."):
            self.path.setText(str(self._default_path(fmt)))
        else:
            name = current.name
            for suffix in sorted([*exports.SUFFIX.values(), ".mp4"], key=len, reverse=True):    # .qda.txt before .txt
                if name.endswith(suffix):
                    name = name[: -len(suffix)]
                    break
            if fmt == VIDEO and not name.endswith(" (subtitled)"):
                name += " (subtitled)"
            elif fmt != VIDEO:
                name = name.removesuffix(" (subtitled)")
            self.path.setText(str(current.with_name(name + self._suffix(fmt))))
        self.status.setText(tr("Making the video takes about as long as playing it, or less.") if fmt == VIDEO else "")
        self._fit()

    def _fit(self):
        """Tall enough for a long name, which takes two lines."""
        if self.isVisible():
            self.layout().activate()
            self.setMinimumHeight(self.layout().totalHeightForWidth(self.width()))

    def _browse(self):
        fmt = self.fmt
        path, _ = QFileDialog.getSaveFileName(self, tr("Save as"), self.path.text(), f"*{self._suffix(fmt)}")
        if path:
            if not path.endswith(self._suffix(fmt)):
                path += self._suffix(fmt)
            self.path.setText(path)
            self._agreed = path                          # the system's own window has asked

    # -- exporting ------------------------------------------------------------------ #
    def export(self):
        out = Path(self.path.text().strip())
        if not self.path.text().strip():
            return
        if out.exists() and out != self.saved and str(out) != self._agreed and QMessageBox.question(
                self, tr("Export"), tr("“{name}” already exists. Replace it?").format(name=out.name)) != QMessageBox.Yes:
            return
        fmt, src = self.fmt, self.src
        include_audio = self.audio.isVisible() and self.audio.isChecked()
        size, pauses = float(self.size.value() or 0.055), self.pauses.seconds

        def work(progress, cancel):
            out.parent.mkdir(parents=True, exist_ok=True)
            if fmt == VIDEO:
                cues = video.subtitle_cues(src.segments, src.words, src.speakers, core.speaker_names(src.meta))
                return video.burn(src.media, cues, out, progress, cancel, size)
            progress(-1)
            return exports.write(fmt, out, src.segments, src.words, src.speakers, src.meta, src.media, include_audio,
                                 pauses)

        self.go.setEnabled(False)
        self.list.setEnabled(False)
        self.bar.show()
        self.bar.setRange(0, 0 if fmt != VIDEO else 1000)
        self.bar.setValue(0)
        self.status.setText(tr("Making the video…") if fmt == VIDEO else tr("Saving…"))
        self.show_btn.hide()
        self.close_btn.setText(tr("Stop") if fmt == VIDEO else tr("Close"))
        self.worker = _Worker(self)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(self._done)
        self.worker.run(work)

    def _on_progress(self, frac):
        if frac < 0:
            self.bar.setRange(0, 0)
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(frac * 1000))
            self.status.setText(tr("Making the video…  {value:.0f}%").format(value=frac * 100))

    def _done(self, path, error, details):
        self.worker = None
        self.go.setEnabled(True)
        self.list.setEnabled(True)
        self.bar.hide()
        self.close_btn.setText(tr("Close"))
        if path:
            self.saved = Path(path)
            self.status.setText(tr("Saved “{name}”.").format(name=self.saved.name))
            self.show_btn.show()
        elif error:
            self.status.setText(error)
            self.problem.emit(error, details)
        else:
            self.status.setText(tr("Stopped."))

    def _close(self):
        if self.worker is not None:
            self.worker.cancel.set()
            return
        self.accept()

    def reject(self):
        if self.worker is not None:
            self.worker.cancel.set()
        super().reject()

    def _show(self):
        if not self.saved:
            return
        winfx.reveal(self.saved)

    def _style_titlebar(self):
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)

    def showEvent(self, e):
        super().showEvent(e)
        self._fit()
        self._style_titlebar()
