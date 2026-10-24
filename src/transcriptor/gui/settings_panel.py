"""The slide-in Settings flyout."""

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from .. import REPO_URL, __version__, core
from ..config import AppConfig
from .widgets import AccentSwatches, ComboBox, Divider, IconButton, Segmented, ToggleSwitch, label

LANGUAGES = [
    ("Auto-detect", None), ("English", "en"), ("Persian (Farsi)", "fa"), ("Arabic", "ar"),
    ("Spanish", "es"), ("French", "fr"), ("German", "de"), ("Italian", "it"),
    ("Portuguese", "pt"), ("Russian", "ru"), ("Turkish", "tr"), ("Chinese", "zh"),
    ("Japanese", "ja"), ("Korean", "ko"), ("Hindi", "hi"), ("Urdu", "ur"), ("Dutch", "nl"),
]
LANGUAGE_BY_CODE = {code: name for name, code in LANGUAGES}
FORMAT_LABEL = {k: d for k, _, d in core.FORMATS}
FORMAT_SHORT = {"txt": "TXT", "time": "Timestamps", "srt": "SRT"}
MODEL_HINT = dict(core.MODELS)


class SettingsPanel(QFrame):
    changed = Signal()                  # any preference changed
    theme_changed = Signal(str)
    accent_changed = Signal(str)
    closed = Signal()

    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self.setObjectName("Flyout")
        self.cfg = cfg
        self.setFixedWidth(380)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(22, 18, 14, 10)
        head.addWidget(label("Settings", "title"))
        head.addStretch()
        close = IconButton("", "close", variant="ghost", tooltip="Close (Esc)", color="text2", size=16)
        close.clicked.connect(self.closed.emit)
        head.addWidget(close)
        root.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(scroll, 1)
        self.content = QWidget()
        scroll.setWidget(self.content)
        col = QVBoxLayout(self.content)
        col.setContentsMargins(22, 4, 22, 22)
        col.setSpacing(6)

        self.lock_note = label("Locked while transcribing. Stop to change these.", "caption", wrap=True)
        col.addWidget(self.lock_note)
        self.lock_note.hide()

        # -- Transcription ------------------------------------------------- #
        col.addWidget(self._section("Transcription"))
        self.model = ComboBox()
        self.model.addItems(core.MODEL_NAMES)
        self.model_hint = label("", "caption", wrap=True)
        col.addWidget(label("Model", "label"))
        col.addWidget(self.model)
        col.addWidget(self.model_hint)

        self.language = ComboBox()
        for name, code in LANGUAGES:
            self.language.addItem(name, code)
        col.addSpacing(8)
        col.addWidget(label("Language", "label"))
        col.addWidget(self.language)

        self.format = ComboBox()
        for key, _, desc in core.FORMATS:
            self.format.addItem(desc, key)
        col.addSpacing(8)
        col.addWidget(label("Output format", "label"))
        col.addWidget(self.format)

        col.addSpacing(8)
        col.addWidget(label("Output folder", "label"))
        out_row = QHBoxLayout()
        out_row.setSpacing(8)
        self.out = QLineEdit()
        self.out.setReadOnly(True)
        self.out.setPlaceholderText("Same folder as each file")
        self.browse = IconButton("Browse", "folder", size=16, color="text")
        self.browse.clicked.connect(self._browse)
        out_row.addWidget(self.out, 1)
        out_row.addWidget(self.browse)
        col.addLayout(out_row)
        self.out_reset = IconButton("Use the same folder as each file", variant="link")
        self.out_reset.clicked.connect(lambda: self._set_out(""))
        col.addWidget(self.out_reset, 0, Qt.AlignLeft)

        # -- Accuracy -------------------------------------------------------- #
        col.addSpacing(10)
        col.addWidget(Divider())
        col.addWidget(self._section("Accuracy"))
        self.overwrite = ToggleSwitch()
        col.addLayout(self._switch_row("Re-transcribe existing",
                                       "Overwrite files that already have a transcript.", self.overwrite))
        col.addSpacing(8)
        self.vad = ToggleSwitch()
        col.addLayout(self._switch_row("Skip silence",
                                       "Faster, but may drop quiet speech. Leave off to lose nothing.",
                                       self.vad))

        # -- Appearance -------------------------------------------------------- #
        col.addSpacing(10)
        col.addWidget(Divider())
        col.addWidget(self._section("Appearance"))
        self.appearance = Segmented([("system", "System", "monitor"), ("light", "Light", "sun"),
                                     ("dark", "Dark", "moon")])
        col.addWidget(self.appearance)
        col.addSpacing(10)
        col.addWidget(label("Accent colour", "label"))
        self.accent = AccentSwatches()
        col.addWidget(self.accent)

        # -- About ---------------------------------------------------------------- #
        col.addSpacing(10)
        col.addWidget(Divider())
        col.addWidget(self._section("About"))
        col.addWidget(label(f"Transcriptor {__version__}  ·  MIT License", "muted"))
        col.addWidget(label("Private and offline. Your audio never leaves this computer.",
                            "caption", wrap=True))
        gh = IconButton("View on GitHub", "github", variant="link", color="accent", size=16)
        gh.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(REPO_URL)))
        col.addWidget(gh, 0, Qt.AlignLeft)
        col.addStretch()

        self.model.currentTextChanged.connect(self._on_model)
        for combo in (self.language, self.format):
            combo.currentIndexChanged.connect(lambda *_: self._emit())
        self.overwrite.toggled.connect(lambda *_: self._emit())
        self.vad.toggled.connect(lambda *_: self._emit())
        self.model.currentTextChanged.connect(lambda *_: self._emit())
        self.appearance.changed.connect(self._on_theme)
        self.accent.changed.connect(self._on_accent)

    # -- building blocks ------------------------------------------------------ #
    @staticmethod
    def _section(text):
        lb = label(text, "heading")
        lb.setContentsMargins(0, 8, 0, 4)
        return lb

    @staticmethod
    def _switch_row(title, desc, switch):
        row = QHBoxLayout()
        row.setSpacing(12)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(title))
        text.addWidget(label(desc, "caption", wrap=True))
        row.addLayout(text, 1)
        row.addWidget(switch, 0, Qt.AlignTop)
        return row

    # -- state <-> widgets ------------------------------------------------------ #
    def load(self, cfg: AppConfig):
        self.cfg = cfg
        self.blockSignals(True)
        for w in (self.model, self.language, self.format, self.overwrite, self.vad):
            w.blockSignals(True)
        self.model.setCurrentText(cfg.model)
        self.language.setCurrentIndex(max(0, self.language.findData(cfg.language)))
        self.format.setCurrentIndex(max(0, self.format.findData(cfg.format)))
        self.overwrite.setChecked(cfg.overwrite)
        self.vad.setChecked(cfg.vad)
        self.out.setText(cfg.out_dir)
        self.appearance.set_value(cfg.theme)
        self.accent.set_value(cfg.accent)
        for w in (self.model, self.language, self.format, self.overwrite, self.vad):
            w.blockSignals(False)
        self.blockSignals(False)
        self._on_model(cfg.model)

    def _emit(self):
        c = self.cfg
        c.model = self.model.currentText()
        c.language = self.language.currentData()
        c.format = self.format.currentData()
        c.overwrite = self.overwrite.isChecked()
        c.vad = self.vad.isChecked()
        self.changed.emit()

    def _on_model(self, name):
        self.model_hint.setText(MODEL_HINT.get(name, ""))

    def _on_theme(self, value):
        self.cfg.theme = value
        self.theme_changed.emit(value)

    def _on_accent(self, value):
        self.cfg.accent = value
        self.accent_changed.emit(value)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose the output folder", self.cfg.out_dir)
        if folder:
            self._set_out(folder)

    def _set_out(self, folder):
        self.cfg.out_dir = folder
        self.out.setText(folder)
        self.changed.emit()

    def set_locked(self, locked: bool):
        """While transcribing, everything except the theme is read-only."""
        for w in (self.model, self.language, self.format, self.out, self.browse,
                  self.out_reset, self.overwrite, self.vad):
            w.setEnabled(not locked)
        self.lock_note.setVisible(locked)

    @property
    def summary(self) -> str:
        c = self.cfg
        lang = "Auto" if not c.language else LANGUAGE_BY_CODE.get(c.language, c.language).split(" (")[0]
        return f"{c.model}   ·   {lang}   ·   {FORMAT_SHORT.get(c.format, c.format)}"
