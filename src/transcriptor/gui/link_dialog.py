"""Add the audio of a video link to the queue."""

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLineEdit, QVBoxLayout

from .. import core, links
from . import winfx
from .theme import theme
from .widgets import IconButton, label


class LinkFetcher(QObject):
    """Downloads the audio of links on background threads; signals arrive on the GUI thread."""

    progress = Signal(str, float, str)       # url, percent, title (or what is happening)
    finished = Signal(str, str, str)         # url, file ("" on failure), error message

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancel: dict[str, threading.Event] = {}
        self.extras: dict[str, dict] = {}           # url -> {"subs": file, "video": file}

    @property
    def busy(self) -> bool:
        return bool(self._cancel)

    def start(self, url: str, folder: Path, subtitles: str | None = None, video: bool = False) -> bool:
        """*subtitles*: None to transcribe; a language code, or "" for any, to use the video's own."""
        if url in self._cancel:
            return False
        cancel = self._cancel[url] = threading.Event()

        def work():
            path, error = "", ""
            try:
                links.ensure_helper(lambda d, t: self.progress.emit(url, d * 100 / t if t else 0,
                                                                    "Getting ready to read links"), cancel)
                path = str(links.fetch_audio(url, folder, lambda pct, title: self.progress.emit(url, pct, title),
                                             cancel))
                extra = {}
                if subtitles is not None:
                    self.progress.emit(url, 100, "Looking for the video's own subtitles")
                    extra["subs"] = links.fetch_subtitles(url, folder, subtitles or None, cancel)
                if video:
                    extra["video"] = links.fetch_video(
                        url, folder, lambda pct, title: self.progress.emit(url, pct, "The picture, for the "
                                                                                     "subtitled video"), cancel)
                self.extras[url] = extra
            except core.DownloadCancelled:
                error = "-"
            except Exception as exc:                 # LinkError carries a message meant for people
                error = str(exc) or "Could not get the audio from that link."
            self._cancel.pop(url, None)
            self.finished.emit(url, path, error)

        threading.Thread(target=work, name="link", daemon=True).start()
        return True

    def cancel_all(self):
        for event in self._cancel.values():
            event.set()


class LinkDialog(QDialog):
    def __init__(self, folder: Path, parent=None, use_subs: bool = False, make_video: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Add from a link")
        self.setMinimumWidth(600)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(8)
        root.addWidget(label("Add from a link", "title"))
        root.addWidget(label("Paste a link to a video or recording on YouTube or most other video sites. "
                             "Only the audio is downloaded.", "muted", wrap=True))
        root.addSpacing(6)
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://…")
        self.url.setClearButtonEnabled(True)
        clip = QGuiApplication.clipboard().text().strip()
        if links.looks_like_url(clip):
            self.url.setText(clip)
            self.url.selectAll()
        root.addWidget(self.url)
        root.addWidget(label(f"The audio is saved in “{folder.name or folder}”, and the transcript next to it "
                             "unless Settings say otherwise.", "caption", wrap=True))
        root.addSpacing(4)
        self.use_subs = QCheckBox("Use the video's own subtitles when it has them, instead of transcribing")
        self.use_subs.setToolTip("Quicker, when the video's makers added subtitles. Automatic captions are "
                                 "not used: Transcriptor's own transcript is better than those.")
        self.use_subs.setChecked(use_subs)
        self.make_video = QCheckBox("Also make a copy of the video with the subtitles on it")
        self.make_video.setToolTip("Downloads the picture too, and saves “… (subtitled).mp4” when the "
                                   "transcript is ready.")
        self.make_video.setChecked(make_video)
        root.addWidget(self.use_subs)
        root.addWidget(self.make_video)
        root.addSpacing(8)
        foot = QHBoxLayout()
        foot.addStretch()
        cancel = IconButton("Cancel")
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.ok = IconButton("Add", "plus", variant="primary", color="on_accent")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        foot.addWidget(self.ok)
        root.addLayout(foot)
        self.url.textChanged.connect(lambda t: self.ok.setEnabled(links.looks_like_url(t)))
        self.ok.setEnabled(links.looks_like_url(self.url.text()))
        theme.changed.connect(self._style_titlebar)

    def link(self) -> str:
        return self.url.text().strip()

    def _style_titlebar(self):
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)

    def showEvent(self, e):
        super().showEvent(e)
        self._style_titlebar()
