"""The model manager: see which models are on disk, download or delete them,
and choose where they are kept."""

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import core, telegram
from ..config import AppConfig
from ..i18n import tr
from . import winfx
from .report_dialog import tell_problem
from .settings_panel import MODEL_HINT, human_mb
from .theme import theme
from .widgets import ElidedLabel, IconButton, label


class Downloads(QObject):
    """Runs model downloads on background threads; signals arrive on the GUI thread.
    Lives as long as the main window, so a download keeps going when the dialog closes."""

    progress = Signal(str, int, int)        # model, bytes done, bytes total
    finished = Signal(str, str)             # model, error message ("" = success, "-" = cancelled)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancel: dict[str, threading.Event] = {}
        self.finished.connect(self._let_sleep)

    @staticmethod
    def _let_sleep(name: str, _error: str):
        winfx.awake_while(f"download {name}", False)

    def active(self, name: str) -> bool:
        return name in self._cancel

    def start(self, name: str, models_dir: Path, language: str | None = None):
        if name in self._cancel:
            return
        cancel = self._cancel[name] = threading.Event()
        winfx.awake_while(f"download {name}", True)

        def work():
            error = ""
            try:
                core.download_model(name, models_dir, lambda d, t: self.progress.emit(name, d, t), cancel,
                                    language=language)
            except core.DownloadCancelled:
                error = "-"
            except Exception as exc:
                error = str(exc)
            self._cancel.pop(name, None)
            self.finished.emit(name, error)

        threading.Thread(target=work, name=f"download-{name}", daemon=True).start()

    def cancel(self, name: str):
        if name in self._cancel:
            self._cancel[name].set()


class ModelRow(QFrame):
    def __init__(self, name: str, dialog: "ModelsDialog"):
        super().__init__()
        self.setObjectName("ModelRow")
        self.name, self.dialog = name, dialog
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 12, 12)
        lay.setSpacing(12)

        text = QVBoxLayout()
        text.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(label(core.model_label(name), "heading"))
        self.badge = label(tr("In use"), "badge")
        top.addWidget(self.badge)
        top.addStretch()
        text.addLayout(top)
        lang = next((code for code, v in core.SPECIAL_MODELS.items() if v[0] == name), None)
        self.special = lang is not None or name in core.RETIRED_MODELS
        if name in core.RETIRED_MODELS:
            hint = tr("No longer used: it is no better than Turbo. You can delete it.")
        elif self.special:
            note = core.SPECIAL_MODELS[lang]
            hint = (tr("Used automatically when the spoken language is {language}  ·  {licence} licence").format(
                language=tr(core.LANGUAGE_NAMES[lang].split(' (')[0]), licence=note[2]) + (tr("  ·  experimental") if note[3] else ""))
        else:
            hint = MODEL_HINT[name]
        text.addWidget(label(hint, "caption", wrap=True))
        self.state = label("", "caption")
        text.addWidget(self.state)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.hide()
        text.addWidget(self.bar)
        lay.addLayout(text, 1)

        self.use_btn = IconButton(tr("Use"), "check", size=15, color="text", tooltip=tr("Make this the model to use"))
        self.use_btn.clicked.connect(lambda: dialog.use(name))
        self.get_btn = IconButton(tr("Download"), "download", color="accent", size=15)
        self.get_btn.clicked.connect(lambda: dialog.download(name))
        self.cancel_btn = IconButton(tr("Cancel"), "close", size=15, color="text")
        self.cancel_btn.clicked.connect(lambda: dialog.downloads.cancel(name))
        self.del_btn = IconButton("", "trash", variant="ghost", color="text2", size=17, tooltip=tr("Delete from disk"))
        self.del_btn.clicked.connect(lambda: dialog.delete(name))
        for b in (self.use_btn, self.get_btn, self.cancel_btn, self.del_btn):
            lay.addWidget(b, 0, Qt.AlignVCenter)

    def refresh(self, busy_model: str | None):
        cfg = self.dialog.cfg
        where = core.locate_model(self.name, cfg.models_path)
        have = where is not None
        shared = have and where != core.model_dir(self.name, cfg.models_path)
        downloading = self.dialog.downloads.active(self.name)
        partial = 0 if have else core.folder_size(core.model_dir(self.name, cfg.models_path))
        current = cfg.run_model == self.name
        size = human_mb(core.model_size_mb(self.name))
        self.setProperty("current", "true" if current else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.badge.setVisible(current)
        if downloading:
            self.state.setText(tr("Downloading…  ({size})").format(size=size))
        elif have:
            on_disk = human_mb(core.folder_size(where) / 1048576)
            self.state.setText(tr("On this computer  ·  {on_disk}").format(on_disk=on_disk) + (tr("  ·  shared Hugging Face folder") if shared else ""))
            self.state.setToolTip(str(where))
        elif partial:
            pct = min(99, int(partial * 100 / (core.model_size_mb(self.name) << 20)))
            self.state.setText(tr("Download paused at {pct}%  ·  {size}").format(pct=pct, size=size))
        else:
            self.state.setText(tr("Not downloaded  ·  {size}").format(size=size))
        wanted = have
        if self.name == telegram.NAME and not downloading:
            languages = [tr(core.LANGUAGE_NAMES[c].split(" (")[0]) for p in telegram.packs_here(cfg.models_path)
                         for c in telegram.PACKS[p][0].split() if c in core.LANGUAGE_NAMES]
            language = self.dialog._language()
            wanted = have and core.model_on_disk(self.name, cfg.models_path, language)
            named = tr(core.LANGUAGE_NAMES[language].split(" (")[0])
            self.state.setText(self.state.text() + "  ·  " + ", ".join(dict.fromkeys(languages)) if have else
                                tr("Not downloaded  ·  about {size} for {language}").format(size=size, language=named))
            self.get_btn.setToolTip(tr("Get the file for {language}").format(language=named))
        self.get_btn.setText(tr("Resume") if partial and not have else tr("Download"))
        self.state.setProperty("role", "ok" if have and not downloading else "caption")
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)
        self.bar.setVisible(downloading)
        self.get_btn.setVisible(not wanted and not downloading)
        self.cancel_btn.setVisible(downloading)
        self.use_btn.setVisible(not current and not self.special)
        in_use = busy_model == self.name
        self.del_btn.setVisible(have and not downloading)
        self.del_btn.setEnabled(not in_use)
        self.del_btn.setToolTip(tr("In use by the current transcription") if in_use else tr("Delete from disk"))

    def show_progress(self, done: int, total: int):
        self.bar.setValue(int(done * 1000 / total) if total else 0)
        self.state.setText(tr("Downloading…  {value:,.0f} of {value2:,.0f} MB").format(value=done / 1048576, value2=total / 1048576))


class ModelsDialog(QDialog):
    """Opened from Settings. *busy_model* is the model a running transcription is using."""

    model_chosen = Signal(str)
    folder_changed = Signal()

    def __init__(self, cfg: AppConfig, downloads: Downloads, busy_model=None, parent=None):
        super().__init__(parent)
        self.cfg, self.downloads, self.busy_model = cfg, downloads, busy_model
        self.setWindowTitle(tr("Models"))
        self.setMinimumSize(560, 620)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        root.addWidget(label(tr("Models"), "title"))
        root.addWidget(label(tr("Bigger models are more accurate but slower. Each one is downloaded once; after that everything runs offline."), "caption", wrap=True))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 4, 4, 4)
        col.setSpacing(8)
        self.rows = {name: ModelRow(name, self) for name in core.MODEL_NAMES}
        for row in self.rows.values():
            col.addWidget(row)
        col.addSpacing(6)
        col.addWidget(label(tr("For one language"), "heading"))
        col.addWidget(label(tr("Models trained further for a single language: noticeably more accurate for it. Choose the language under Settings › Spoken language."), "caption", wrap=True))
        retired = [k for k in core.RETIRED_MODELS if core.is_downloaded(k, cfg.models_path)]
        for key in [v[0] for v in core.SPECIAL_MODELS.values()] + retired:
            self.rows[key] = ModelRow(key, self)
            col.addWidget(self.rows[key])
        col.addStretch()
        scroll.setWidget(holder)
        root.addWidget(scroll, 1)

        root.addWidget(label(tr("Stored in"), "label"))
        where = QHBoxLayout()
        where.setSpacing(8)
        self.folder = ElidedLabel("", "muted")
        where.addWidget(self.folder, 1)
        change = IconButton(tr("Change…"), "folder", size=15, color="text")
        change.clicked.connect(self.change_folder)
        where.addWidget(change)
        open_btn = IconButton("", "external", variant="ghost", color="text2", size=16, tooltip=tr("Open the folder"))
        open_btn.clicked.connect(self.open_folder)
        where.addWidget(open_btn)
        root.addLayout(where)
        self.reset_folder = IconButton(tr("Use the default location"), variant="link")
        self.reset_folder.clicked.connect(lambda: self._set_folder(""))
        root.addWidget(self.reset_folder, 0, Qt.AlignLeft)

        foot = QHBoxLayout()
        self.total = label("", "caption")
        foot.addWidget(self.total, 1)
        close = IconButton(tr("Close"), variant="primary", color="on_accent")
        close.clicked.connect(self.accept)
        close.setDefault(True)                       # Enter closes, instead of choosing the first model listed
        foot.addWidget(close)
        root.addLayout(foot)

        downloads.progress.connect(self._on_progress)
        downloads.finished.connect(self._on_finished)
        theme.changed.connect(self._style_titlebar)
        self.refresh()

    def _style_titlebar(self):
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)

    def showEvent(self, e):
        super().showEvent(e)
        self._style_titlebar()

    def refresh(self):
        for row in self.rows.values():
            row.refresh(self.busy_model)
        path = self.cfg.models_path
        self.folder.setText(str(path))
        self.folder.setToolTip(str(path))
        self.reset_folder.setVisible(bool(self.cfg.models_dir))
        used = sum(core.folder_size(w) for w in (core.locate_model(n, path) for n in core.MODEL_FILES) if w)
        self.total.setText(tr("{human_mb} used by models").format(human_mb=human_mb(used / 1048576)) if used else tr("No models downloaded yet"))

    # -- actions --------------------------------------------------------------- #
    def download(self, name):
        self.downloads.start(name, self.cfg.models_path, self._language())
        self.refresh()

    def _language(self) -> str:
        """Which language's file of the Telegram model to offer."""
        return self.cfg.language if self.cfg.language in telegram.PACK_OF else "en"

    def use(self, name):
        self.cfg.choose_model(name)
        self.model_chosen.emit(name)
        self.refresh()

    def delete(self, name):
        size = human_mb(core.folder_size(core.model_dir(name, self.cfg.models_path)) / 1048576)
        shared = core.find_cached_model(name) is not None
        if QMessageBox.question(self, tr("Delete model"),
                                tr("Delete the {model_label} model ({size})?\nIt will be downloaded again the next time it is needed.").format(model_label=core.model_label(name), size=size) +
                                ("\n\n" + tr("Other programs that use Whisper share this copy; it is deleted for them too.")
                                 if shared else "")) != QMessageBox.Yes:
            return
        if self.parent() is not None and hasattr(self.parent(), "release_model"):
            self.parent().release_model(name)          # free the file so Windows lets us delete it
        try:
            core.delete_model(name, self.cfg.models_path)
        except (OSError, RuntimeError) as exc:
            tell_problem(self, tr("The model couldn't be deleted: {exc}").format(exc = exc))
        self.refresh()

    def change_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Choose where models are kept"), str(self.cfg.models_path))
        if folder:
            self._set_folder(folder)

    def _set_folder(self, folder):
        if any(self.downloads.active(n) for n in core.MODEL_FILES):
            QMessageBox.information(self, tr("Models"), tr("Please wait for the download to finish first."))
            return
        self.cfg.models_dir = folder
        self.folder_changed.emit()
        self.refresh()

    def open_folder(self):
        path = self.cfg.models_path
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _on_progress(self, name, done, total):
        if name in self.rows:
            self.rows[name].show_progress(done, total)

    def _on_finished(self, name, error):
        self.refresh()
        if error and error != "-" and self.isVisible():
            tell_problem(self, tr("The model couldn't be downloaded: {error}").format(error = error))
