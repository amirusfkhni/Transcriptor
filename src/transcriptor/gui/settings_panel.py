"""The slide-in Settings flyout."""

import os
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from .. import REPO_URL, __version__, core, speakers
from ..config import AppConfig, config_dir
from .widgets import (
    AccentSwatches,
    ChipGroup,
    ComboBox,
    Divider,
    IconButton,
    Segmented,
    ToggleSwitch,
    label,
)

LANGUAGES = core.LANGUAGES
TOP_LANGUAGES = 12                # Auto-detect + common languages, above a separator
LANGUAGE_BY_CODE = {code: name for name, code in LANGUAGES}
FORMAT_SHORT = {"txt": "TXT", "docx": "Word", "pdf": "PDF", "time": "Timestamps", "srt": "SRT",
                "vtt": "VTT", "json": "JSON"}
FORMAT_TIPS = {k: d for k, _, d in core.FORMATS}
MODEL_HINT = dict(core.MODELS)
PRESET_HINT = {
    "fast": "Quickest; fine for clear speech",
    "balanced": "Fast and accurate; right for most recordings",
    "best": "Most accurate, but much slower",
}
TEXT_SIZES = [("13", "Small", ""), ("15", "Medium", ""), ("18", "Large", ""), ("22", "Huge", "")]
ISSUES_URL = REPO_URL + "/issues/new/choose"
RELEASES_URL = REPO_URL + "/releases/latest"


def _hide_layout(layout):
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item.widget():
            item.widget().hide()
        elif item.layout():
            _hide_layout(item.layout())


def human_mb(mb: float) -> str:
    if mb >= 1000:
        return f"{mb / 1024:.1f} GB"
    return f"{mb:.0f} MB" if mb >= 1 else "under 1 MB"


class SettingsPanel(QFrame):
    changed = Signal()                  # any transcription/output preference changed
    theme_changed = Signal(str)
    accent_changed = Signal(str)
    view_changed = Signal()             # transcript text size
    manage_models = Signal()
    closed = Signal()

    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self.setObjectName("Flyout")
        self.cfg = cfg
        self.setFixedWidth(440)
        self._gpu = None                # detected lazily: importing CUDA bits is slow

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(20, 18, 14, 10)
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
        col.setContentsMargins(20, 4, 20, 22)
        col.setSpacing(6)
        self._col = col

        self.lock_note = label("Locked while transcribing. Stop to change these.", "warn", wrap=True)
        col.addWidget(self.lock_note)
        self.lock_note.hide()

        # -- Transcription ------------------------------------------------- #
        col.addWidget(self._section("Transcription"))
        model_head = QHBoxLayout()
        model_head.addWidget(label("Quality", "label"))
        model_head.addStretch()
        self.manage = IconButton("Manage models", "box", variant="link", color="accent", size=14)
        self.manage.clicked.connect(self.manage_models.emit)
        model_head.addWidget(self.manage)
        col.addLayout(model_head)
        self.preset = Segmented([(k, core.PRESET_LABELS[k], "") for k in ("fast", "balanced", "best", "custom")])
        col.addWidget(self.preset)
        self.preset_hint = label("", "caption", wrap=True)
        col.addWidget(self.preset_hint)

        self.custom_box = QWidget()          # Custom: the model and the speed, chosen by hand
        custom = QVBoxLayout(self.custom_box)
        custom.setContentsMargins(0, 2, 0, 0)
        custom.setSpacing(6)
        custom.addWidget(label("Model", "label"))
        self.model = ComboBox()
        for name, _desc in core.MODELS:
            self.model.addItem(core.model_label(name), name)
        custom.addWidget(self.model)
        self.model_hint = label("", "caption", wrap=True)
        custom.addWidget(self.model_hint)
        custom.addSpacing(2)
        custom.addWidget(label("Speed or accuracy", "label"))
        self.quality = Segmented([("fast", "Fastest", ""), ("balanced", "Balanced", ""),
                                  ("accurate", "Accurate", "")])
        custom.addWidget(self.quality)
        col.addWidget(self.custom_box)

        self.language = ComboBox()
        self.language.setMaxVisibleItems(14)
        for name, code in LANGUAGES:
            self.language.addItem(name, code)
        self.language.insertSeparator(TOP_LANGUAGES)
        self._field("Spoken language", self.language)

        col.addSpacing(8)
        col.addWidget(label("Result", "label"))
        self.task = Segmented([("transcribe", "Same language", "file-audio"),
                               ("translate", "In English", "globe")])
        col.addWidget(self.task)
        self.task_hint = label("", "caption", wrap=True)
        col.addWidget(self.task_hint)

        self.prompt = QLineEdit()
        self.prompt.setPlaceholderText("e.g. names, places, technical terms")
        self.prompt.setClearButtonEnabled(True)
        self._field("Names and terms (optional)", self.prompt,
                    "Helps spell names, places and jargon that appear in the recordings.")
        col.addSpacing(8)
        self.guard = ToggleSwitch()
        col.addLayout(self._switch_row("Remove made-up text",
                                       "Skips lines Whisper invents over silence or music, like "
                                       "“Thanks for watching”.", self.guard))
        col.addSpacing(8)
        self.speakers = ToggleSwitch()
        self.speakers_row = self._switch_row(
            "Label speakers", f"Marks who is talking: Speaker 1, Speaker 2… The first time, "
            f"{speakers.DOWNLOAD_MB} MB is downloaded.", self.speakers)
        col.addLayout(self.speakers_row)
        self.speaker_box = QWidget()
        box = QHBoxLayout(self.speaker_box)
        box.setContentsMargins(0, 2, 0, 0)
        box.setSpacing(8)
        box.addWidget(label("People speaking", "label"))
        self.speaker_count = ComboBox()
        for n in speakers.COUNTS:
            self.speaker_count.addItem("Work it out" if n == 0 else str(n), n)
        box.addWidget(self.speaker_count, 1)
        col.addWidget(self.speaker_box)
        self._speakers_ok = speakers.available()    # False e.g. in a source install without the library
        if not self._speakers_ok:
            _hide_layout(self.speakers_row)

        # -- Output ---------------------------------------------------------- #
        self._divider()
        col.addWidget(self._section("Output"))
        col.addWidget(label("Save as", "label"))
        self.formats = ChipGroup([(k, FORMAT_SHORT[k], FORMAT_TIPS[k]) for k in core.FORMAT_KEYS])
        col.addWidget(self.formats)

        col.addSpacing(8)
        col.addWidget(label("File name", "label"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("{name}")
        self.name_edit.setToolTip("How transcripts are named. {name} is the recording's own name.")
        col.addWidget(self.name_edit)
        tokens = QHBoxLayout()
        tokens.setSpacing(2)
        tokens.addWidget(label("Insert:", "caption"))
        self._token_buttons = []
        for token, tip in (("{name}", "The recording's name"), ("{date}", "Today's date, e.g. 2026-10-24"),
                           ("{time}", "The time, e.g. 14-32"), ("{model}", "The model used, e.g. turbo")):
            b = IconButton(token, variant="link", tooltip=tip)
            b.clicked.connect(lambda _=False, t=token: self._insert_token(t))
            tokens.addWidget(b)
            self._token_buttons.append(b)
        tokens.addStretch()
        col.addLayout(tokens)
        self.formats_hint = label("", "caption", wrap=True)
        col.addWidget(self.formats_hint)
        self.name_reset = IconButton("Use the recording's name", variant="link")
        self.name_reset.clicked.connect(lambda: self._set_pattern("{name}"))
        col.addWidget(self.name_reset, 0, Qt.AlignLeft)

        col.addSpacing(8)
        col.addWidget(label("Save to", "label"))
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

        col.addSpacing(4)
        self.overwrite = ToggleSwitch()
        col.addLayout(self._switch_row("Re-transcribe existing",
                                       "Replace transcripts that already exist.", self.overwrite))

        # -- Performance ------------------------------------------------------- #
        self._divider()
        col.addWidget(self._section("Performance"))
        self.device = ComboBox()
        self.device.addItem("Automatic", "auto")
        self.device.addItem("Processor (CPU)", "cpu")
        self.device.addItem("Graphics card (NVIDIA)", "cuda")
        self._field("Run on", self.device)
        self.device_hint = label("", "caption", wrap=True)
        col.addWidget(self.device_hint)

        self.threads = ComboBox()
        self.threads.addItem(f"Automatic ({core.auto_threads()})", 0)
        cores = os.cpu_count() or 8
        for n in sorted({1, 2, 4, 6, 8, 12, 16, 24, 32} | {cores}):
            if n <= cores:
                self.threads.addItem(str(n), n)
        self._field("Processor threads", self.threads)

        col.addSpacing(6)
        self.vad = ToggleSwitch()
        col.addLayout(self._switch_row("Skip silence",
                                       "Faster on recordings with long pauses, but may drop very quiet "
                                       "speech.", self.vad))

        # -- General ---------------------------------------------------------- #
        self._divider()
        col.addWidget(self._section("General"))
        self.keep_awake = ToggleSwitch()
        col.addLayout(self._switch_row("Keep the computer awake",
                                       "Don't let Windows sleep while files are being transcribed.",
                                       self.keep_awake))
        col.addSpacing(8)
        self.notify = ToggleSwitch()
        col.addLayout(self._switch_row("Notify me when done",
                                       "Show a desktop notification when a batch finishes in the "
                                       "background.", self.notify))
        col.addSpacing(8)
        self.watch = ToggleSwitch()
        col.addLayout(self._switch_row("Watch a folder",
                                       "New recordings saved there are transcribed automatically "
                                       "while Transcriptor is open.", self.watch))
        self.watch_row = QWidget()
        watch_row = QHBoxLayout(self.watch_row)
        watch_row.setContentsMargins(0, 2, 0, 0)
        watch_row.setSpacing(8)
        self.watch_dir = QLineEdit()
        self.watch_dir.setReadOnly(True)
        self.watch_browse = IconButton("Change", "folder", size=16, color="text")
        self.watch_browse.clicked.connect(self._browse_watch)
        watch_row.addWidget(self.watch_dir, 1)
        watch_row.addWidget(self.watch_browse)
        col.addWidget(self.watch_row)

        # -- Appearance -------------------------------------------------------- #
        self._divider()
        col.addWidget(self._section("Appearance"))
        self.appearance = Segmented([("system", "System", "monitor"), ("light", "Light", "sun"),
                                     ("dark", "Dark", "moon")])
        col.addWidget(self.appearance)
        col.addSpacing(10)
        col.addWidget(label("Accent colour", "label"))
        self.accent = AccentSwatches()
        col.addWidget(self.accent)
        col.addSpacing(6)
        col.addWidget(label("Transcript text size", "label"))
        self.text_size = Segmented(TEXT_SIZES)
        col.addWidget(self.text_size)

        # -- About ---------------------------------------------------------------- #
        self._divider()
        col.addWidget(self._section("About"))
        col.addWidget(label(f"Transcriptor {__version__}  ·  MIT License", "muted"))
        col.addWidget(label("Private and offline. Your recordings never leave this computer.",
                            "caption", wrap=True))
        links = [("View on GitHub", "github", REPO_URL), ("Check for updates", "download", RELEASES_URL),
                 ("Report a problem", "bug", ISSUES_URL)]
        for text, icon, url in links:
            b = IconButton(text, icon, variant="link", color="accent", size=15)
            b.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            col.addWidget(b, 0, Qt.AlignLeft)
        logs = IconButton("Open the settings and log folder", "folder", variant="link", color="accent", size=15)
        logs.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(config_dir()))))
        col.addWidget(logs, 0, Qt.AlignLeft)
        col.addStretch()

        self.model.currentIndexChanged.connect(lambda *_: self._emit())
        for combo in (self.language, self.device, self.threads, self.speaker_count):
            combo.currentIndexChanged.connect(lambda *_: self._emit())
        for switch in (self.overwrite, self.vad, self.keep_awake, self.notify, self.guard, self.speakers):
            switch.toggled.connect(lambda *_: self._emit())
        self.task.changed.connect(lambda *_: self._emit())
        self.quality.changed.connect(lambda *_: self._emit())
        self.preset.changed.connect(lambda *_: self._emit())
        self.formats.changed.connect(lambda *_: self._emit())
        self.prompt.editingFinished.connect(self._emit)
        self.name_edit.textEdited.connect(lambda *_: self._refresh_names())
        self.name_edit.editingFinished.connect(lambda: self._set_pattern(self.name_edit.text()))
        self.watch.toggled.connect(self._on_watch)
        self.appearance.changed.connect(self._on_theme)
        self.accent.changed.connect(self._on_accent)
        self.text_size.changed.connect(self._on_text_size)

    # -- building blocks ------------------------------------------------------ #
    @staticmethod
    def _section(text):
        lb = label(text, "heading")
        lb.setContentsMargins(0, 8, 0, 4)
        return lb

    def _divider(self):
        self._col.addSpacing(10)
        self._col.addWidget(Divider())

    def _field(self, title, widget, hint=""):
        self._col.addSpacing(8)
        self._col.addWidget(label(title, "label"))
        self._col.addWidget(widget)
        if hint:
            self._col.addWidget(label(hint, "caption", wrap=True))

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
    def _inputs(self):
        return (self.model, self.language, self.device, self.threads, self.overwrite, self.vad,
                self.keep_awake, self.notify, self.task, self.quality, self.formats, self.prompt,
                self.name_edit, self.preset, self.guard, self.speakers, self.speaker_count)

    def load(self, cfg: AppConfig):
        self.cfg = cfg
        for w in self._inputs():
            w.blockSignals(True)
        self.model.setCurrentIndex(max(0, self.model.findData(cfg.model)))
        self.language.setCurrentIndex(max(0, self.language.findData(cfg.language)))
        self.device.setCurrentIndex(max(0, self.device.findData(cfg.device)))
        threads = self.threads.findData(cfg.threads)
        if threads < 0:
            self.threads.addItem(str(cfg.threads), cfg.threads)
            threads = self.threads.count() - 1
        self.threads.setCurrentIndex(threads)
        self.overwrite.setChecked(cfg.overwrite)
        self.vad.setChecked(cfg.vad)
        self.keep_awake.setChecked(cfg.keep_awake)
        self.notify.setChecked(cfg.notify)
        self.task.set_value(cfg.task)
        self.quality.set_value(cfg.quality)
        self.preset.set_value(cfg.preset)
        self.guard.setChecked(cfg.guard)
        self.speakers.setChecked(cfg.speakers)
        self.speaker_count.setCurrentIndex(max(0, self.speaker_count.findData(cfg.speaker_count)))
        self.formats.set_values(cfg.formats)
        self.prompt.setText(cfg.prompt)
        self.name_edit.setText(cfg.name_pattern)
        self.out.setText(cfg.out_dir)
        self.watch.blockSignals(True)
        self.watch.setChecked(cfg.watch and bool(cfg.watch_dir))
        self.watch.blockSignals(False)
        self._refresh_watch()
        for w in self._inputs():
            w.blockSignals(False)
        self.appearance.set_value(cfg.theme)
        self.accent.set_value(cfg.accent)
        self.set_text_size(cfg.font_size)
        self.refresh_hints()

    def _emit(self):
        c = self.cfg
        preset = self.preset.value() or "balanced"
        if preset != c.preset:                       # picking a preset sets the model and speed
            c.preset = preset
            c.apply_preset()
            self._show_choice()
        else:
            c.model = self.model.currentData()
            c.quality = self.quality.value() or "accurate"
            c.preset = preset if preset == "custom" else core.preset_for(c.model, c.quality)
        c.language = self.language.currentData()
        c.device = self.device.currentData()
        c.threads = self.threads.currentData()
        c.overwrite = self.overwrite.isChecked()
        c.vad = self.vad.isChecked()
        c.keep_awake = self.keep_awake.isChecked()
        c.notify = self.notify.isChecked()
        c.task = self.task.value() or "transcribe"
        c.guard = self.guard.isChecked()
        c.speakers = self.speakers.isChecked() and self._speakers_ok
        c.speaker_count = self.speaker_count.currentData()
        c.formats = self.formats.values() or ["txt"]
        c.prompt = self.prompt.text().strip()
        self.refresh_hints()
        self.changed.emit()

    def refresh_hints(self):
        """The small explanatory lines under each control."""
        c = self.cfg
        model = c.run_model

        def state(name):
            if core.model_on_disk(name, c.models_path):
                return "on this computer"
            return f"{human_mb(core.model_size_mb(name))}, downloaded on first use"
        self.model_hint.setText(f"{MODEL_HINT.get(c.model, '')}  ·  {state(c.model)}")
        self.preset_hint.setText(f"{PRESET_HINT.get(c.preset, '')}\n{core.model_label(model)} model  ·  {state(model)}")
        self.custom_box.setVisible(c.preset == "custom")
        self.speaker_box.setVisible(c.speakers and self._speakers_ok)
        self.preset_hint.setVisible(c.preset != "custom")
        if c.task == "translate":
            note = "Speech in any language is written in English."
            if model != c.model:
                note += f" Turbo can't translate, so the {core.model_label(model)} model is used for this."
            self.task_hint.setText(note)
            self.task_hint.show()
        else:
            self.task_hint.hide()
        self._refresh_names()
        self.out_reset.setVisible(bool(c.out_dir))
        self._refresh_device_hint()

    def _show_choice(self):
        """Point the Custom controls at the model and speed a preset just chose."""
        for w in (self.model, self.quality):
            w.blockSignals(True)
        self.model.setCurrentIndex(max(0, self.model.findData(self.cfg.model)))
        self.quality.set_value(self.cfg.quality)
        for w in (self.model, self.quality):
            w.blockSignals(False)

    def _refresh_names(self):
        """Live example of the file names, as the pattern is typed."""
        c = self.cfg
        pattern = self.name_edit.text() or "{name}"
        stem = core.output_stem(Path("Interview.mp3"), pattern, model=c.run_model)
        names = [core.output_path(Path("Interview.mp3"), None, f, stem).name for f in c.formats]
        self.formats_hint.setText("Interview.mp3  →  " + ",  ".join(names))
        self.name_reset.setVisible(pattern.strip() != "{name}")

    def _insert_token(self, token):
        self.name_edit.insert(token)
        self.name_edit.setFocus()
        self._set_pattern(self.name_edit.text())

    def _set_pattern(self, text):
        text = text.strip() or "{name}"
        if self.name_edit.text() != text:
            self.name_edit.setText(text)
        if text != self.cfg.name_pattern:
            self.cfg.name_pattern = text
            self.changed.emit()
        self._refresh_names()

    def _refresh_device_hint(self):
        c = self.cfg
        if self._gpu is None and not self.isVisible():
            self.device_hint.setText("")
            return
        if self._gpu is None:
            self._gpu = core.gpu_available()
        if c.device == "cpu":
            text = "Works on every computer."
        elif self._gpu:
            text = "An NVIDIA graphics card was found; it is used if its CUDA libraries are installed."
        else:
            text = ("No NVIDIA graphics card found, so the processor is used."
                    if c.device == "auto" else "No NVIDIA graphics card found: the processor will be used.")
        self.device_hint.setText(text)

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh_hints()

    def _on_theme(self, value):
        self.cfg.theme = value
        self.theme_changed.emit(value)

    def _on_accent(self, value):
        self.cfg.accent = value
        self.accent_changed.emit(value)

    def _on_text_size(self, value):
        self.cfg.font_size = int(value)
        self.view_changed.emit()

    def set_text_size(self, px: int):
        """Highlight the preset that matches *px* (none, if it was zoomed to another size)."""
        self.text_size.set_value(str(px))

    def _on_watch(self, on):
        if on and not self.cfg.watch_dir and not self._browse_watch():
            self.watch.setChecked(False)            # no folder chosen: stay off
            return
        self.cfg.watch = on
        self._refresh_watch()
        self.changed.emit()

    def _browse_watch(self) -> bool:
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder to watch for new recordings",
                                                  self.cfg.watch_dir)
        if not folder:
            return False
        self.cfg.watch_dir = folder
        self._refresh_watch()
        self.changed.emit()
        return True

    def _refresh_watch(self):
        self.watch_dir.setText(self.cfg.watch_dir)
        self.watch_row.setVisible(self.watch.isChecked())

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose where transcripts are saved", self.cfg.out_dir)
        if folder:
            self._set_out(folder)

    def _set_out(self, folder):
        self.cfg.set_out_dir(folder)
        self.refresh_out()
        self.changed.emit()

    def refresh_out(self):
        """Show the current output folder (it can also be changed from the main window)."""
        self.out.setText(self.cfg.out_dir)
        self.out_reset.setVisible(bool(self.cfg.out_dir))

    def set_locked(self, locked: bool):
        """While transcribing, everything except the look and feel is read-only."""
        for w in (self.model, self.language, self.out, self.browse, self.out_reset, self.overwrite,
                  self.vad, self.task, self.quality, self.formats, self.prompt, self.device,
                  self.preset, self.guard, self.speakers, self.speaker_count,
                  self.threads, self.manage, self.name_edit, self.name_reset, *self._token_buttons):
            w.setEnabled(not locked)
        self.lock_note.setVisible(locked)

    @property
    def summary(self) -> str:
        c = self.cfg
        lang = "Auto" if not c.language else LANGUAGE_BY_CODE.get(c.language, c.language).split(" (")[0]
        if c.task == "translate":
            lang += " → English"
        fmts = " + ".join(FORMAT_SHORT.get(f, f) for f in c.formats[:3]) + ("…" if len(c.formats) > 3 else "")
        quality = core.PRESET_LABELS[c.preset] if c.preset != "custom" else core.model_label(c.run_model)
        return f"{quality}   ·   {lang}   ·   {fmts}"
