"""The Settings page: sections on the left, their cards on the right, and a search over all of them."""

import contextlib
import os
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import (
    REPO_URL,
    __version__,
    assistant,
    core,
    graphics,
    i18n,
    keys,
    online,
    speakers,
    telegram,
    updates,
)
from ..config import AppConfig, config_dir
from ..i18n import here, tr
from . import background_page, icons
from .voice_widgets import PeopleList
from .widgets import (
    AccentSwatches,
    ChipGroup,
    ComboBox,
    IconButton,
    Segmented,
    SettingGroup,
    SettingRow,
    ToggleSwitch,
    label,
)

LANGUAGES = [(tr(name), code) for name, code in core.LANGUAGES]     # in the app's own language
TOP_LANGUAGES = 12                # Auto-detect + common languages, above a separator
LANGUAGE_BY_CODE = {code: name for name, code in LANGUAGES}
FORMAT_SHORT = {"txt": "TXT", "docx": "Word", "pdf": "PDF", "time": "Timestamps", "srt": "SRT",
                "vtt": "VTT", "json": "JSON"}
FORMAT_SHORT = {k: tr(v) for k, v in FORMAT_SHORT.items()}
FORMAT_TIPS = {k: tr(d) for k, _, d in core.FORMATS}
MODEL_HINT = {k: tr(d) for k, d in core.MODELS}
PRESET_HINT = {
    "telegram": tr("Telegram's own small model: by far the quickest, for recordings in one language"),
    "fast": tr("Quickest; fine for clear speech"),
    "balanced": tr("Fast and accurate; right for most recordings"),
    "best": tr("Most accurate, but much slower"),
}
TEXT_SIZES = [("13", tr("Small"), ""), ("15", tr("Medium"), ""), ("18", tr("Large"), ""), ("22", tr("Huge"), "")]
KEY_PAGES = {"claude": "https://console.anthropic.com/settings/keys",
             "openai": "https://platform.openai.com/api-keys",
             "gemini": "https://aistudio.google.com/apikey",
             "groq": "https://console.groq.com/keys"}
ONLINE_HINTS = {
    "openai": tr("Whisper, on OpenAI's servers. Every word is timed, so everything works as usual. Paid per "
                 "minute of audio from your OpenAI API credit: a ChatGPT subscription doesn't include it."),
    "gemini": tr("Lines are timed, single words aren't, so subtitles are a little less precise. Keys from "
                 "Google AI Studio include a free daily allowance. If Google retires the model you chose, a "
                 "current one is used instead."),
    "groq": tr("Whisper large v3, very fast. Every word is timed. A free daily allowance, then a few cents "
               "an hour."),
}


def agree_to_upload(parent, cfg, service: str) -> bool:
    """The one-time notice before recordings are first sent to *service*. True = go ahead."""
    if service in cfg.online_agreed:
        return True
    from PySide6.QtWidgets import QMessageBox
    name = online.name_of(service)
    pay = {"openai": tr("OpenAI charges your API account for it; a ChatGPT Plus subscription doesn't cover it."),
           "gemini": tr("Google charges your account for it, or uses its free daily allowance, in which case "
                        "Google may use the recordings to improve its products."),
           "groq": tr("Groq's free allowance covers a few hours a day; after that it charges your account.")}
    box = QMessageBox(QMessageBox.Question, tr("Transcribe online with {name}?").format(name=name),
                      tr("Your recordings will be uploaded to {name} and transcribed on its servers, with your own "
                         "API key.").format(name=name), QMessageBox.NoButton, parent)
    box.setInformativeText(pay[service] + "\n\n" + tr("What {name} keeps, and for how long, is set by its own "
                                                       "terms. Transcribing on this computer stays free and "
                                                       "private: nothing is uploaded.").format(name=name))
    go = box.addButton(tr("Transcribe online"), QMessageBox.AcceptRole)
    box.addButton(tr("Cancel"), QMessageBox.RejectRole)
    box.setDefaultButton(go)
    box.exec()
    if box.clickedButton() is not go:
        return False
    cfg.online_agreed = list(dict.fromkeys([*cfg.online_agreed, service]))
    cfg.save()
    return True


RELEASES_URL = REPO_URL + "/releases"
GUIDE_URL = REPO_URL + "/blob/main/docs/guide.md"
NOTICES_URL = REPO_URL + "/blob/main/licenses/THIRD-PARTY-NOTICES.md"


def human_mb(mb: float) -> str:
    if mb >= 1000:
        return f"{mb / 1024:.1f} GB"
    return f"{mb:.0f} MB" if mb >= 1 else tr("under 1 MB")


class SettingsPanel(QFrame):
    changed = Signal()                  # any transcription/output preference changed
    theme_changed = Signal(str)
    accent_changed = Signal(str)
    view_changed = Signal()             # transcript text size
    manage_models = Signal()
    show_shortcuts = Signal()
    report_problem = Signal()
    check_updates = Signal()
    restart_requested = Signal()
    closed = Signal()
    _chip_found = Signal(object)        # the graphics chip (or None), from the thread that looks for it

    SECTIONS = {"transcription": (tr("Transcription"), "wave"), "accuracy": (tr("Accuracy"), "target"),
                "output": (tr("Files"), "file-audio"), "beside": (tr("Calls and dictation"), "mic"),
                "assistant": (tr("Assistant"), "sparkle"),
                "general": (tr("General"), "sliders"), "appearance": (tr("Appearance"), "palette"),
                "about": (tr("About"), "info")}

    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self.setObjectName("Root")
        self.cfg = cfg
        self._gpu = None                # detected lazily: importing CUDA bits is slow
        self._chip = self._chip_search = None
        self._ai_job = None
        self.setFocusPolicy(Qt.ClickFocus)
        self.section = "transcription"

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(26)
        root.addLayout(self._build_side())

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(self.scroll, 1)
        self.content = QWidget()
        self.scroll.setWidget(self.content)
        outer = QHBoxLayout(self.content)
        outer.setContentsMargins(0, 2, 14, 24)
        page = QWidget()
        page.setMaximumWidth(760)
        outer.addWidget(page, 100)
        outer.addStretch(1)
        self._col = QVBoxLayout(page)
        self._col.setContentsMargins(0, 0, 0, 0)
        self._col.setSpacing(0)

        self.lock_note = label(tr("Locked while transcribing. Stop to change these."), "warn", wrap=True)
        self.lock_note.setContentsMargins(4, 0, 0, 12)
        self._col.addWidget(self.lock_note)
        self.lock_note.hide()
        self._pages = {}
        self.beside = background_page.BackgroundPage(self.changed.emit)
        for key, groups in (("transcription", self._transcription()), ("accuracy", self._accuracy()),
                            ("output", self._output()), ("beside", self.beside.groups), ("assistant", self._assistant()),
                            ("general", self._general()), ("appearance", self._appearance()),
                            ("about", self._about())):
            self._pages[key] = self._page(self.SECTIONS[key][0], groups)
            self._col.addWidget(self._pages[key])
        self.nothing = label(tr("No setting matches that. Try another word."), "muted")
        self.nothing.setContentsMargins(4, 6, 0, 0)
        self._col.addWidget(self.nothing)
        self._col.addStretch(1)

        self._connect()
        self.show_section(self.section)

    # -- finding the way -------------------------------------------------------- #
    def _build_side(self):
        side = QVBoxLayout()
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(3)
        head = label(tr("Settings"), "title")
        head.setContentsMargins(4, 2, 0, 10)
        side.addWidget(head)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search settings"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(196)
        self.search.textChanged.connect(self._search)
        side.addWidget(self.search)
        side.addSpacing(9)
        self._side = {}
        for key, (text, icon) in self.SECTIONS.items():
            b = IconButton(text, icon, variant="side", color="text2", size=17)
            b.setCheckable(True)
            b.setFixedWidth(196)
            b.clicked.connect(lambda _=False, k=key: self.show_section(k))
            side.addWidget(b)
            self._side[key] = b
        self._side["beside"].setVisible(background_page.available())
        side.addStretch()
        return side

    @staticmethod
    def _page(title, groups):
        page = QWidget()
        page.groups = groups
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 22)
        col.setSpacing(18)
        head = label(title, "title")
        head.setContentsMargins(4, 0, 0, 0)
        col.addWidget(head)
        for g in groups:
            col.addWidget(g)
        return page

    def show_section(self, key: str):
        self.section = key if key in self.SECTIONS else "transcription"
        if self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        self._arrange()
        self.scroll.verticalScrollBar().setValue(0)

    def _search(self, *_):
        self._arrange()
        self.scroll.verticalScrollBar().setValue(0)

    def _arrange(self):
        """The open section, or everything that matches the search."""
        words = self.search.text().casefold().split()
        any_found = False
        for key, page in self._pages.items():
            whole = bool(words) and all(w in self.SECTIONS[key][0].casefold() for w in words)
            found = [g.match([] if whole else words) for g in page.groups]
            on = any(found) if words else key == self.section
            on = on and (key != "beside" or background_page.available())
            page.setVisible(on)
            any_found = any_found or on
            self._side[key].setChecked(not words and key == self.section)
            self._side[key].set_icon_name(self.SECTIONS[key][1], "accent" if self._side[key].isChecked() else "text2")
        self.nothing.setVisible(not any_found)

    # -- the sections ------------------------------------------------------------- #
    @staticmethod
    def _line(*parts, spacing=6):
        """Widgets side by side; None is a stretch, the first field takes the room."""
        row = QHBoxLayout()
        row.setSpacing(spacing)
        for part in parts:
            if part is None:
                row.addStretch()
            else:
                row.addWidget(part, 1 if isinstance(part, (QLineEdit, ComboBox)) else 0)
        return row

    @staticmethod
    def _key_row(key_label, get_key):
        row = QHBoxLayout()
        row.addWidget(key_label)
        row.addStretch()
        row.addWidget(get_key)
        return row

    def _transcription(self):
        self.engine = Segmented([("local", tr("This computer"), "cpu"), ("online", tr("Online account"), "globe")])
        self.engine.setMinimumWidth(320)
        engine = SettingRow(tr("Transcribe on"), tr("On this computer nothing is uploaded. An online account sends the "
                                                    "audio to OpenAI, Google or Groq to transcribe it."),
                            below=[self.engine], words="online cloud api openai gemini groq private offline")
        self.online_service = ComboBox()
        for key, (name, *_rest) in online.SERVICES.items():
            self.online_service.addItem(name, key)
        self.online_get_key = IconButton(tr("Get a key"), "external", variant="link", color="accent", size=13)
        self.online_get_key.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(KEY_PAGES[self.online_service.currentData()])))
        self.online_key = QLineEdit()
        self.online_key.setEchoMode(QLineEdit.Password)
        self.online_key.setPlaceholderText(tr("Paste your API key"))
        self.online_model = ComboBox()
        self.online_find = IconButton(tr("Find models"), "restart", variant="ghost", color="text2", size=15,
                                      tooltip=tr("Ask the service which models your key can use"))
        self.online_find.clicked.connect(self._online_find_models)
        self.online_hint = label("", "caption", wrap=True)
        self.online_privacy = label("", "warn", wrap=True)
        self.online_box = SettingRow(below=[
            label(tr("Service"), "label"), self.online_service, self.online_hint,
            self._key_row(label(tr("API key"), "label"), self.online_get_key), self.online_key,
            label(tr("Model"), "label"), self._line(self.online_model, self.online_find), self.online_privacy])

        self.manage = IconButton(tr("Manage models"), "box", variant="link", color="accent", size=14)
        self.manage.clicked.connect(self.manage_models.emit)
        self.preset = Segmented([(k, tr(core.PRESET_LABELS[k]), "") for k in (*core.PRESETS, "custom")])
        self.preset_hint = label("", "caption", wrap=True)
        self.local_note = label(tr("The quality below is used for files you transcribe on this computer."),
                                "caption", wrap=True)
        quality = SettingRow(tr("Quality"), self.local_note, self.manage, [self.preset, self.preset_hint],
                             words="speed accuracy model")
        self.model = ComboBox()          # Custom: the model and the speed, chosen by hand
        for name, _desc in core.MODELS:
            self.model.addItem(core.model_label(name), name)
        self.model_hint = label("", "caption", wrap=True)
        self.quality = Segmented([("fast", tr("Fastest"), ""), ("balanced", tr("Balanced"), ""),
                                  ("accurate", tr("Accurate"), "")])
        self.custom_box = SettingRow(tr("Model"), self.model_hint, self.model,
                                     [label(tr("Speed or accuracy"), "label"), self.quality])

        self.second = ToggleSwitch()
        self.second_desc = label("", "caption", wrap=True)
        second = SettingRow(tr("Check with a second model"), self.second_desc, self.second,
                            words="two both telegram whisper compare combine errors mistakes accurate")

        self.language = ComboBox()
        self.language.setMaxVisibleItems(14)
        for name, code in LANGUAGES:
            self.language.addItem(name, code)
        self.language.insertSeparator(TOP_LANGUAGES)
        language = SettingRow(tr("Spoken language"), tr("Choosing it is a little faster and surer than detecting it."),
                              self.language)
        self.special = ToggleSwitch()
        self.special_title = label("")
        self.special_desc = label("", "caption", wrap=True)
        self.special_box = SettingRow(self.special_title, self.special_desc, self.special)
        self.task = Segmented([("transcribe", tr("Same language"), ""), ("translate", tr("In English"), "")])
        self.task_hint = label("", "caption", wrap=True)
        task = SettingRow(tr("Write the text"), self.task_hint, self.task, words="translate translation result english")

        self.presets = ComboBox()
        self.presets.activated.connect(self._use_preset)
        self.preset_save = IconButton(tr("Save as…"), "plus", size=15, color="text",
                                      tooltip=tr("Save the settings on this page and the next two under a name, to "
                                                 "switch back in one click"))
        self.preset_save.clicked.connect(self._save_preset)
        self.preset_delete = IconButton("", "trash", variant="ghost", color="text2", size=15,
                                        tooltip=tr("Delete this saved setting"))
        self.preset_delete.clicked.connect(self._delete_preset)
        saved = SettingRow(tr("Saved settings"), tr("Keep a set for each kind of recording, e.g. lectures or "
                                                    "interviews, and switch in one click."),
                           below=[self._line(self.presets, self.preset_save, self.preset_delete)], words="preset profile")
        return [SettingGroup("", [engine, self.online_box]), SettingGroup("", [quality, self.custom_box, second]),
                SettingGroup(tr("Language"), [language, self.special_box, task]), SettingGroup("", [saved])]

    def _accuracy(self):
        self.prompt = QLineEdit()
        self.prompt.setPlaceholderText(tr("e.g. names, places, technical terms"))
        self.prompt.setClearButtonEnabled(True)
        terms = SettingRow(tr("Names and terms"), tr("Helps spell names, places and jargon that appear in the "
                                                     "recordings."), below=[self.prompt], words="prompt vocabulary words")
        self.learn_terms = ToggleSwitch()
        learn = SettingRow(tr("Learn from my corrections"),
                           tr("When you correct a name in a transcript, it is added to the list above."), self.learn_terms)
        self.speakers = ToggleSwitch()
        self.speakers_row = SettingRow(
            tr("Label speakers"), tr("Marks who is talking: Speaker 1, Speaker 2… The first time, {DOWNLOAD_MB} MB is "
                                     "downloaded.").format(DOWNLOAD_MB=speakers.DOWNLOAD_MB), self.speakers,
            words="who voice diarization")
        self.speaker_count = ComboBox()
        for n in speakers.COUNTS:
            self.speaker_count.addItem(tr("Work it out") if n == 0 else str(n), n)
        self.speaker_box = SettingRow(tr("People speaking"), tr("Give the number if you know it: the labels are surer."),
                                      self.speaker_count)
        self.voices = ToggleSwitch()
        self.voices_row = SettingRow(
            tr("Remember voices"), tr("When you name a speaker, you can choose to remember the voice, and later "
                                      "recordings suggest the name. A voiceprint is personal data: it stays on this "
                                      "computer, and the person should have agreed."), self.voices,
            words="recognise recognize voiceprint people")
        self.people = PeopleList()
        self.people.changed.connect(self.refresh_hints)
        self.people_row = SettingRow(tr("Remembered voices"), below=[self.people], words="forget delete voiceprint")
        self._speakers_ok = speakers.available()    # False e.g. in a source install without the library
        if not self._speakers_ok:
            self.speakers_row.hide()
        self.guard = ToggleSwitch()
        guard = SettingRow(tr("Remove made-up text"),
                           tr("Skips lines Whisper invents over silence or music, like “Thanks for watching”."),
                           self.guard, words="hallucination")
        self.denoise = ToggleSwitch()
        denoise = SettingRow(tr("Reduce background noise"),
                             tr("Turns down a steady hum, fan, hiss or room noise first. Leave it off for clear "
                                "recordings."), self.denoise)
        self.vad = ToggleSwitch()
        vad = SettingRow(tr("Skip silence"),
                         tr("Faster on recordings with long pauses, but may drop very quiet speech."), self.vad)
        return [SettingGroup(tr("Words"), [terms, learn]), SettingGroup(tr("Speakers"), [
                    self.speakers_row, self.speaker_box, self.voices_row, self.people_row]),
                SettingGroup(tr("Sound"), [guard, denoise, vad])]

    def _output(self):
        self.formats = ChipGroup([(k, FORMAT_SHORT[k], FORMAT_TIPS[k]) for k in core.FORMAT_KEYS])
        formats = SettingRow(tr("Save as"), tr("Choose one or more. Every format can be made later too, with Export."),
                             below=[self.formats], words="format subtitles srt word pdf")
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("{name}")
        self.name_edit.setToolTip(tr("How transcripts are named. {name} is the recording's own name."))
        self._token_buttons = []
        for token, tip in (("{name}", tr("The recording's name")), ("{date}", tr("Today's date, e.g. 2026-10-24")),
                           ("{time}", tr("The time, e.g. 14-32")), ("{model}", tr("The model used, e.g. turbo"))):
            b = IconButton(token, variant="link", tooltip=tip)
            b.clicked.connect(lambda _=False, t=token: self._insert_token(t))
            self._token_buttons.append(b)
        self.formats_hint = label("", "caption", wrap=True)
        self.name_reset = IconButton(tr("Use the recording's name"), variant="link")
        self.name_reset.clicked.connect(lambda: self._set_pattern("{name}"))
        name = SettingRow(tr("File name"), self.formats_hint, below=[
            self.name_edit, self._line(label(tr("Insert:"), "caption"), *self._token_buttons, None, self.name_reset,
                                       spacing=2)])
        self.out = QLineEdit()
        self.out.setReadOnly(True)
        self.out.setPlaceholderText(tr("Same folder as each file"))
        self.browse = IconButton(tr("Browse"), "folder", size=16, color="text")
        self.browse.clicked.connect(self._browse)
        self.out_reset = IconButton(tr("Use the same folder as each file"), variant="link")
        self.out_reset.clicked.connect(lambda: self._set_out(""))
        out = SettingRow(tr("Save to"), below=[self._line(self.out, self.browse, spacing=8),
                                               self._line(self.out_reset, None)], words="folder location output")
        self.overwrite = ToggleSwitch()
        again = SettingRow(tr("Re-transcribe existing"), tr("Replace transcripts that already exist."), self.overwrite,
                           words="overwrite")
        self.watch = ToggleSwitch()
        watch = SettingRow(tr("Watch a folder"), tr("New recordings saved there are transcribed automatically while "
                                                    "Transcriptor is open."), self.watch, words="automatic")
        self.watch_dir = QLineEdit()
        self.watch_dir.setReadOnly(True)
        self.watch_browse = IconButton(tr("Change"), "folder", size=16, color="text")
        self.watch_browse.clicked.connect(self._browse_watch)
        self.watch_row = SettingRow(below=[self._line(self.watch_dir, self.watch_browse, spacing=8)])
        return [SettingGroup(tr("Transcripts"), [formats, name, out, again]),
                SettingGroup(tr("New recordings"), [watch, self.watch_row])]

    def _assistant(self):
        self.ai_where = Segmented([("local", tr("On this computer"), "cpu"), ("account", tr("My AI account"), "globe")])
        where = SettingRow(tr("Where it works"), tr("Summaries, chapters, answers to your questions and translations of "
                                                    "finished transcripts."), below=[self.ai_where],
                           words="ai chatgpt claude gemini api")
        self.ai_model = Segmented([(k, v[3], "") for k, v in assistant.LOCAL_MODELS.items()])
        self.ai_model_hint = label("", "caption", wrap=True)
        self.ai_local = SettingRow(tr("Model"), "", self.ai_model, [self.ai_model_hint])

        self.ai_service = ComboBox()
        for key, (name, *_rest) in assistant.SERVICES.items():
            self.ai_service.addItem(name, key)
        self.ai_url_label = label(tr("Address"), "label")
        self.ai_url = QLineEdit()
        self.ai_url.setPlaceholderText(tr("e.g. http://localhost:8080/v1"))
        self.ai_key_label = label(tr("API key"), "label")
        self.ai_get_key = IconButton(tr("Get a key"), "external", variant="link", color="accent", size=13)
        self.ai_get_key.clicked.connect(self._open_key_page)
        self.ai_key = QLineEdit()
        self.ai_key.setEchoMode(QLineEdit.Password)
        self.ai_key.setPlaceholderText(tr("Paste your API key"))
        self.ai_service_model = ComboBox()
        self.ai_service_model.setEditable(True)
        self.ai_service_model.lineEdit().setPlaceholderText(tr("Choose or type a model name"))
        self.ai_list = IconButton("", "restart", variant="ghost", color="text2", size=16,
                                  tooltip=tr("Look up the models this service offers"))
        self.ai_list.clicked.connect(self._list_models)
        self.ai_account_hint = label("", "caption", wrap=True)
        self.ai_account = SettingRow(below=[
            label(tr("Service"), "label"), self.ai_service, self.ai_url_label, self.ai_url,
            self._key_row(self.ai_key_label, self.ai_get_key), self.ai_key,
            label(tr("Model"), "label"), self._line(self.ai_service_model, self.ai_list), self.ai_account_hint])

        self.ai_auto = ToggleSwitch()
        auto = SettingRow(tr("Summarise new transcripts"),
                          tr("Each finished transcript gets its summary and chapters right away."), self.ai_auto)
        self.ai_auto_translate = ComboBox()
        self.ai_auto_translate.setMaxVisibleItems(14)
        self.ai_auto_translate.addItem(tr("Don't translate"), "")
        for name, code in LANGUAGES:
            if code:
                self.ai_auto_translate.addItem(name, code)
        translate = SettingRow(tr("Translate new transcripts"), tr("Each finished transcript is translated into this "
                                                                   "language right away."), self.ai_auto_translate)
        return [SettingGroup("", [where, self.ai_local, self.ai_account]),
                SettingGroup(tr("When a transcript is finished"), [auto, translate])]

    def _general(self):
        self.device = ComboBox()
        self.device.addItem(tr("Automatic"), "auto")
        self.device.addItem(tr("Processor (CPU)"), "cpu")
        if sys.platform != "darwin":                          # no Mac has one
            self.device.addItem(tr("Graphics card (NVIDIA)"), "cuda")
        self._chip_found.connect(self._show_chip)
        self.device_hint = label("", "caption", wrap=True)
        device = SettingRow(tr("Run on"), self.device_hint, self.device, words="gpu cuda performance speed")
        self.threads = ComboBox()
        self.threads.addItem(tr("Automatic ({auto_threads})").format(auto_threads=core.auto_threads()), 0)
        cores = os.cpu_count() or 8
        for n in sorted({1, 2, 4, 6, 8, 12, 16, 24, 32} | {cores}):
            if n <= cores:
                self.threads.addItem(str(n), n)
        threads = SettingRow(tr("Processor threads"), tr("Fewer leaves more of the computer for your other programs."),
                             self.threads, words="performance speed")
        self.keep_awake = ToggleSwitch()
        awake = SettingRow(tr("Keep the computer awake"),
                           tr("Don't let the computer sleep while files are being transcribed."), self.keep_awake)
        self.notify = ToggleSwitch()
        notify = SettingRow(tr("Notify me when done"),
                            tr("Show a desktop notification when a batch finishes in the background."), self.notify)
        self.updates = ToggleSwitch()
        self.updates_row = SettingRow(tr("Tell me when a new version is out"),
                                      tr("Asks GitHub now and then. Nothing about you or your files is sent."), self.updates)
        if not updates.ENABLED:                        # not until the app is published
            self.updates_row.hide()
        return [SettingGroup(tr("While transcribing"), [awake, notify]),
                SettingGroup(tr("Performance"), [device, threads]), SettingGroup(tr("Updates"), [self.updates_row])]

    def _appearance(self):
        self.appearance = Segmented([("system", tr("System"), "monitor"), ("light", tr("Light"), "sun"),
                                     ("dark", tr("Dark"), "moon")])
        look = SettingRow(tr("Theme"), below=[self.appearance], words="dark light mode colour")
        self.accent = AccentSwatches()
        accent = SettingRow(tr("Accent colour"), tr("Buttons, links and whatever is selected."), below=[self.accent],
                            words="color")
        self.text_size = Segmented(TEXT_SIZES)
        size = SettingRow(tr("Transcript text size"), here(tr("Ctrl and the mouse wheel changes it too."),
                                                                     tr("⌘ and the scroll wheel changes it too.")),
                          below=[self.text_size], words="font zoom")
        self.ui_language = ComboBox()
        self.ui_language.addItem(here(tr("Same as Windows"), tr("Same as macOS")), "")
        for code, (_english, own) in i18n.LANGUAGES.items():
            self.ui_language.addItem(own, code)
        self.ui_language.currentIndexChanged.connect(self._on_ui_language)
        language = SettingRow(tr("Language of the app"), "", self.ui_language)
        restart = IconButton(tr("Restart now"), "restart", variant="link", color="accent", size=14)
        restart.clicked.connect(self.restart_requested.emit)
        self.restart_row = SettingRow("", tr("Restart Transcriptor to switch the language."), restart)
        self.restart_row.hide()
        if len(i18n.LANGUAGES) < 2:                    # only English for now: nothing to choose
            language.hide()
        return [SettingGroup("", [look, accent, size]), SettingGroup("", [language, self.restart_row])]

    def _about(self):
        def button(text, icon, act):
            b = IconButton(text, icon, color="text", size=15)
            b.clicked.connect(lambda *_: act())
            return b

        def page(url):
            return lambda: QDesktopServices.openUrl(QUrl(url))
        logo = QLabel()
        logo.setPixmap(icons.app_icon().pixmap(QSize(44, 44)))
        name = QVBoxLayout()
        name.setSpacing(1)
        name.addWidget(label("Transcriptor", "heading"))
        name.addWidget(label(tr("Version {version__}  ·  free and open source, MIT License").format(version__=__version__),
                             "caption"))
        top = QHBoxLayout()
        top.setSpacing(14)
        top.addWidget(logo)
        top.addLayout(name, 1)
        self.update_status = label(tr("Transcriptor tells you by itself when there is one."), "caption", wrap=True)
        self.update_check = IconButton(tr("Check now"), "restart", color="text", size=15)
        self.update_check.clicked.connect(self._check_updates)
        about = SettingRow(below=[top, label(tr("Transcribing happens on this computer. Your recordings only leave it if "
                                                "you choose an online account."), "caption", wrap=True)])
        return [SettingGroup("", [
            about,
            SettingRow(tr("New versions"), self.update_status, self.update_check, words="update upgrade newest"),
            SettingRow(tr("What's new"), tr("Every version, with its changes and downloads."),
                       button(tr("Open"), "download", page(RELEASES_URL)), words="changelog history download"),
            SettingRow(tr("Source code"), tr("The project's page on GitHub."),
                       button(tr("Open"), "github", page(REPO_URL))),
            SettingRow(tr("Licences"), tr("The open-source software and models Transcriptor is built on."),
                       button(tr("Open"), "file-audio", self._open_licences), words="license credits")]),
            SettingGroup(tr("Help"), [
                SettingRow(tr("User guide"), tr("Every feature explained, with shortcuts and troubleshooting."),
                           button(tr("Open"), "file-audio", page(GUIDE_URL)), words="help manual documentation shortcuts"),
                SettingRow(tr("Keyboard shortcuts"), tr("All of them on one page. F1 opens it anywhere."),
                           button(tr("Show"), "info", self.show_shortcuts.emit), words="keys hotkeys"),
                SettingRow(tr("Report a problem"), tr("Tell the developer what went wrong. You see everything that is sent."),
                           button(tr("Report"), "bug", self.report_problem.emit), words="bug help"),
                SettingRow(tr("Settings and log folder"), tr("Where Transcriptor keeps its settings, library and log."),
                           button(tr("Open"), "folder",
                                  lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(config_dir())))))])]

    def _check_updates(self):
        self.update_check.setEnabled(False)
        self.update_status.setText(tr("Checking…"))
        self.check_updates.emit()

    def say_update(self, text: str):
        self.update_check.setEnabled(True)
        self.update_status.setText(text or tr("Transcriptor tells you by itself when there is one."))

    @staticmethod
    def _open_licences():
        here = Path(getattr(sys, "_MEIPASS", "")) / "licenses" / "THIRD-PARTY-NOTICES.md"
        if getattr(sys, "frozen", False) and here.parent.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(here.parent)))
        else:
            QDesktopServices.openUrl(QUrl(NOTICES_URL))

    def _connect(self):
        self.ai_where.changed.connect(lambda *_: self._ai_emit())
        self.ai_model.changed.connect(lambda *_: self._ai_emit())
        self.ai_service.currentIndexChanged.connect(lambda *_: self._ai_service_changed())
        self.ai_service_model.currentTextChanged.connect(lambda *_: self._ai_emit())
        self.ai_url.editingFinished.connect(self._ai_emit)
        self.ai_key.editingFinished.connect(self._ai_key_changed)
        self.ai_auto.toggled.connect(lambda *_: self._ai_emit())
        self.ai_auto_translate.currentIndexChanged.connect(lambda *_: self._ai_emit())
        self.engine.changed.connect(lambda *_: self._online_changed())
        self.online_service.currentIndexChanged.connect(lambda *_: self._online_changed(service_changed=True))
        self.online_model.currentTextChanged.connect(lambda *_: self._online_emit())
        self.online_key.editingFinished.connect(
            lambda: keys.put(self.online_service.currentData(), self.online_key.text()) or self._online_refresh())
        self.model.currentIndexChanged.connect(lambda *_: self._emit())
        for combo in (self.language, self.device, self.threads, self.speaker_count):
            combo.currentIndexChanged.connect(lambda *_: self._emit())
        for switch in (self.learn_terms, self.overwrite, self.vad, self.keep_awake, self.notify, self.guard, self.speakers,
                       self.denoise, self.special):
            switch.toggled.connect(lambda *_: self._emit())
        self.voices.toggled.connect(self._on_voices)
        self.task.changed.connect(lambda *_: self._emit())
        self.quality.changed.connect(lambda *_: self._emit())
        self.preset.changed.connect(lambda *_: self._emit())
        self.formats.changed.connect(lambda *_: self._emit())
        self.prompt.editingFinished.connect(self._emit)
        self.name_edit.textEdited.connect(lambda *_: self._refresh_names())
        self.name_edit.editingFinished.connect(lambda: self._set_pattern(self.name_edit.text()))
        self.watch.toggled.connect(self._on_watch)
        self.updates.toggled.connect(self._on_updates)
        self.appearance.changed.connect(self._on_theme)
        self.accent.changed.connect(self._on_accent)
        self.text_size.changed.connect(self._on_text_size)

    # -- state <-> widgets ------------------------------------------------------ #
    def _inputs(self):
        return (self.model, self.language, self.device, self.threads, self.overwrite, self.vad,
                self.keep_awake, self.notify, self.task, self.quality, self.formats, self.prompt,
                self.name_edit, self.preset, self.learn_terms, self.guard, self.speakers, self.speaker_count, self.denoise,
                self.special)

    def load(self, cfg: AppConfig):
        self.cfg = cfg
        for w in self._inputs():
            w.blockSignals(True)
        self.model.setCurrentIndex(max(0, self.model.findData(cfg.model)))
        self.language.setCurrentIndex(max(0, self.language.findData(cfg.language)))
        if cfg.device == "graphics":
            self._offer_graphics()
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
        self.learn_terms.setChecked(cfg.learn_terms)
        self.denoise.setChecked(cfg.denoise)
        self.special.setChecked(cfg.special_model)
        self.second.setChecked(cfg.second_model)
        self.ui_language.blockSignals(True)
        self.ui_language.setCurrentIndex(max(0, self.ui_language.findData(cfg.ui_language)))
        self.ui_language.blockSignals(False)
        self.updates.blockSignals(True)
        self.updates.setChecked(cfg.check_updates)
        self.updates.blockSignals(False)
        self.speakers.setChecked(cfg.speakers)
        self.voices.blockSignals(True)
        self.voices.setChecked(cfg.remember_voices)
        self.voices.blockSignals(False)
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
        self._ai_load()
        self._online_load()
        self.beside.load(cfg)
        self._fill_presets()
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
        c.learn_terms = self.learn_terms.isChecked()
        c.denoise = self.denoise.isChecked()
        c.special_model = self.special.isChecked()
        c.second_model = self.second.isChecked()
        c.speakers = self.speakers.isChecked() and self._speakers_ok
        c.speaker_count = self.speaker_count.currentData()
        c.formats = self.formats.values() or ["txt"]
        c.prompt = self.prompt.text().strip()
        self.refresh_hints()
        self._fill_presets()
        self.changed.emit()

    def _on_voices(self, on: bool):
        self.cfg.remember_voices = on
        self.changed.emit()
        if not on:
            self.people.ask_when_off()
        self.refresh_hints()

    def refresh_hints(self):
        """The small explanatory lines under each control."""
        c = self.cfg
        model = c.run_model

        def state(name):
            if core.model_on_disk(name, c.models_path, c.language):
                return tr("on this computer")
            return tr("{human_mb}, downloaded on first use").format(human_mb = human_mb(core.model_size_mb(name)))
        self.model_hint.setText(f"{MODEL_HINT.get(c.model, '')}  ·  {state(c.model)}")
        self.preset_hint.setText(tr("{get}\n{model_label} model  ·  {state}").format(get=PRESET_HINT.get(c.preset, ''), model_label=core.model_label(model), state=state(model)))
        if c.model == telegram.NAME and model != c.model:
            why = (tr("A second model checks it") if c.two_models else
                   tr("It can't translate") if c.task == "translate" else
                   tr("It doesn't know {lang}").format(lang=tr(core.LANGUAGE_NAMES[c.language].split(" (")[0])))
            self.preset_hint.setText(tr("{why}, so the {model} model is used for this  ·  {state}").format(
                why=why, model=core.model_label(model), state=state(model)))
        self.custom_box.setVisible(c.preset == "custom")
        special = core.SPECIAL_MODELS.get(c.language or "")
        lang = tr(core.LANGUAGE_NAMES[c.language].split(" (")[0]) if c.language else ""
        self.second_desc.setText(
            tr("Not while the text is written in English: Telegram's model can't translate.") if c.task == "translate" else
            tr("Only Telegram's model knows {lang}, so there is nothing to compare it with.").format(lang=lang)
            if c.language in telegram.ONLY_HERE else
            tr("Telegram's model doesn't know {lang}, so one model is used.").format(lang=lang)
            if not telegram.knows(c.language) else
            tr("Whisper and Telegram's model both listen. Where they differ, the better one for the language is "
               "followed and the words are underlined; right-click to see the other version. Takes a little longer")
            + "  ·  " + state(telegram.NAME) + ".")
        best = c.language in core.TELEGRAM_BEST and not c.two_models
        self.special_box.setVisible(bool(special or best) and c.task == "transcribe" and c.model != telegram.NAME)
        if best:
            self.special_title.setText(tr("Use Telegram's model for {lang}").format(lang=lang))
            self.special_desc.setText(tr("In our comparison, Whisper made more than twice as many mistakes in {lang}  ·  "
                                         "{state}.").format(lang=lang, state=state(telegram.NAME)))
        if special:
            key, name, _lic, experimental = special
            lang = core.LANGUAGE_NAMES[c.language].split(" (")[0]
            self.special_title.setText(tr("Use the {lang} model").format(lang=lang) + (tr("  (experimental)") if experimental else ""))
            self.special_desc.setText(tr("{name}, trained further for {lang}: usually more accurate than the general model  ·  {state}.").format(name=name, lang=lang, state=state(key))
                                      + (tr(" Still being tested; turn it off if results look worse.") if experimental
                                         else ""))
        self.speaker_box.setVisible(c.speakers and self._speakers_ok)
        self.voices_row.setVisible(self._speakers_ok and (c.speakers or c.remember_voices))
        self.people_row.setVisible(c.remember_voices or bool(self.people.people))
        self.preset_hint.setVisible(c.preset != "custom")
        if c.task == "translate":
            note = tr("Speech in any language is written in English.")
            if model != c.model and c.model != telegram.NAME:
                note += tr(" Turbo can't translate, so the {model_label} model is used for this.").format(model_label = core.model_label(model))
            self.task_hint.setText(note)
            self.task_hint.show()
        else:
            self.task_hint.hide()
        self._refresh_names()
        self.out_reset.setVisible(bool(c.out_dir))
        self._refresh_device_hint()

    # -- saved settings ------------------------------------------------------------------ #
    def _matching_preset(self) -> str:
        c = self.cfg
        now = {k: getattr(c, k) for k in c.PRESET_FIELDS}
        return next((n for n, v in c.saved_presets.items() if all(v.get(k) == now[k] for k in v)), "")

    def _fill_presets(self):
        self.presets.blockSignals(True)
        self.presets.clear()
        names = sorted(self.cfg.saved_presets, key=str.casefold)
        match = self._matching_preset()
        self.presets.addItem(tr("Your own settings") if not match else "", "")
        for n in names:
            self.presets.addItem(n, n)
        if match:
            self.presets.removeItem(0)
            self.presets.setCurrentIndex(self.presets.findData(match))
        else:
            self.presets.setCurrentIndex(0)
        self.presets.setEnabled(bool(names))
        if not names:
            self.presets.setItemText(0, tr("None saved yet"))
        self.preset_delete.setEnabled(bool(match))
        self.presets.blockSignals(False)

    def _use_preset(self, _index=None):
        name = self.presets.currentData()
        if name and self.cfg.use_preset(name):
            self.load(self.cfg)
            self.changed.emit()

    def _save_preset(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, tr("Save settings"), tr("A name for these settings, e.g. “Lectures” or “Interviews”:"), text=self._matching_preset())
        name = " ".join(name.split())
        if ok and name:
            self.cfg.save_preset(name)
            self._fill_presets()
            self.changed.emit()

    def _delete_preset(self):
        name = self._matching_preset()
        if name:
            self.cfg.saved_presets.pop(name, None)
            self._fill_presets()
            self.changed.emit()

    # -- online transcription -------------------------------------------------------- #
    def _online_widgets(self):
        return (self.engine, self.online_service, self.online_model, self.online_key)

    def _online_load(self):
        c = self.cfg
        for w in self._online_widgets():
            w.blockSignals(True)
        self.engine.set_value("online" if c.online else "local")
        shown = c.online or next(iter(c.online_models), "openai")
        self.online_service.setCurrentIndex(max(0, self.online_service.findData(shown)))
        self._online_fill()
        for w in self._online_widgets():
            w.blockSignals(False)
        self._online_refresh()

    def _online_fill(self):
        """The key and models of the service shown."""
        service = self.online_service.currentData()
        self.online_key.setText(keys.get(service))
        self.online_model.clear()
        for model, text in online.SERVICES[service][1]:
            self.online_model.addItem(tr(text), model)
        editable = service == "gemini"                   # Google adds models often: any name works
        self.online_model.setEditable(editable)
        chosen = self.cfg.online_models.get(service, online.SERVICES[service][2])
        at = self.online_model.findData(chosen)
        if at < 0:                                       # one found with "Find models", or typed in
            self.online_model.addItem(chosen, chosen)
            at = self.online_model.count() - 1
        self.online_model.setCurrentIndex(at)

    def _online_changed(self, service_changed=False):
        c, service = self.cfg, self.online_service.currentData()
        if service_changed:
            for w in (self.online_model, self.online_key):
                w.blockSignals(True)
            self._online_fill()
            for w in (self.online_model, self.online_key):
                w.blockSignals(False)
        wants = self.engine.value() == "online"
        if wants and not agree_to_upload(self.window(), c, service):
            self.engine.blockSignals(True)
            self.engine.set_value("local")
            self.engine.blockSignals(False)
            wants = False
        c.online = service if wants else ""
        self._online_emit()

    def _online_emit(self):
        c, service = self.cfg, self.online_service.currentData()
        # Gemini's list can be typed in, so its text is read; the text of an item in the
        # list is the name shown ("Gemini 2.5 Flash"), so the item's own id is kept instead.
        text = self.online_model.currentText().strip()
        at = self.online_model.findText(text)
        model = self.online_model.itemData(at) if at >= 0 else text
        model = online.model_id(service, model) if model else ""
        if model and model != online.SERVICES[service][2]:
            c.online_models[service] = model
        else:
            c.online_models.pop(service, None)
        self._online_refresh()
        self.changed.emit()

    def _online_find_models(self):
        """Fill the list with the models the service offers this key, best first."""
        from .assistant_view import Job
        service = self.online_service.currentData()
        key = self.online_key.text().strip()
        if not key:
            self.online_hint.setText(tr("Paste your API key first."))
            return
        keys.put(service, key)

        def work(_job):
            try:
                return online.Client(service, key).models()
            except Exception as exc:
                raise assistant.AssistantError(str(online._problem(service, exc))) from exc

        def done(names):
            self.online_find.setEnabled(True)
            if not names:
                self.online_hint.setText(tr("{name} didn't list any model for transcribing with this key.")
                                         .format(name=online.name_of(service)))
                return
            current = self.online_model.currentData() or self.online_model.currentText().strip()
            self.online_model.blockSignals(True)
            known = dict(online.SERVICES[service][1])
            self.online_model.clear()
            for n in names:
                self.online_model.addItem(tr(known[n]) if n in known else n, n)
            at = self.online_model.findData(current)
            self.online_model.setCurrentIndex(at if at >= 0 else 0)
            self.online_model.blockSignals(False)
            self._online_emit()
            self.online_hint.setText(tr("{n} models found; the best one for transcribing is first.")
                                     .format(n=len(names)))

        def failed(message, _details):
            self.online_find.setEnabled(True)
            self.online_hint.setText(message)

        self.online_find.setEnabled(False)
        self.online_hint.setText(tr("Looking up models…"))
        self._online_job = Job(work, self)
        self._online_job.done.connect(done)
        self._online_job.failed.connect(failed)
        self._online_job.start()

    def _online_refresh(self):
        c, service = self.cfg, self.online_service.currentData()
        on = bool(c.online)
        self.online_box.setVisible(on)
        self.local_note.setVisible(on)
        name = online.name_of(service)
        self.online_hint.setText(ONLINE_HINTS[service])
        if on and not keys.get(service):
            self.online_privacy.setText(tr("Paste your {name} API key above to transcribe online.").format(name=name))
        else:
            self.online_privacy.setText(tr("Recordings are uploaded to {name}. To keep one on this computer, "
                                           "right-click it in the queue › Transcribe with › This computer.")
                                        .format(name=name))

    # -- assistant --------------------------------------------------------------------- #
    def _ai_widgets(self):
        return (self.ai_where, self.ai_model, self.ai_service, self.ai_service_model, self.ai_url, self.ai_key,
                self.ai_auto, self.ai_auto_translate)

    def _ai_load(self):
        c = self.cfg
        for w in self._ai_widgets():
            w.blockSignals(True)
        self.ai_where.set_value(c.assistant)
        self.ai_model.set_value(c.local_model)
        self.ai_service.setCurrentIndex(max(0, self.ai_service.findData(c.service)))
        self.ai_auto.setChecked(c.auto_summary)
        self.ai_auto_translate.setCurrentIndex(max(0, self.ai_auto_translate.findData(c.auto_translate)))
        self._ai_fill_service()
        for w in self._ai_widgets():
            w.blockSignals(False)
        self._ai_refresh()

    def _ai_fill_service(self):
        """The address, key and model fields for the chosen service."""
        c, service = self.cfg, self.ai_service.currentData()
        _name, proto, address, needs_key = assistant.SERVICES[service]
        self.ai_url.setText(c.service_urls.get(service, address))
        self.ai_key.setText(keys.get(service))
        self.ai_service_model.clear()
        if proto == "anthropic":
            for model, text in assistant.CLAUDE_MODELS:
                self.ai_service_model.addItem(text, model)
            self.ai_service_model.setEditable(False)
            chosen = c.service_models.get(service, assistant.CLAUDE_MODELS[0][0])
            self.ai_service_model.setCurrentIndex(max(0, self.ai_service_model.findData(chosen)))
        else:
            self.ai_service_model.setEditable(True)
            self.ai_service_model.lineEdit().setPlaceholderText(tr("Choose or type a model name"))
            chosen = c.service_models.get(service, "")
            if chosen:
                self.ai_service_model.addItem(chosen, chosen)
            self.ai_service_model.setEditText(chosen)

    def _ai_service_changed(self):
        self.cfg.service = self.ai_service.currentData()
        for w in (self.ai_service_model, self.ai_url, self.ai_key):
            w.blockSignals(True)
        self._ai_fill_service()
        for w in (self.ai_service_model, self.ai_url, self.ai_key):
            w.blockSignals(False)
        self._ai_emit()

    def _ai_emit(self):
        c, service = self.cfg, self.ai_service.currentData()
        c.assistant = self.ai_where.value() or "local"
        c.local_model = self.ai_model.value() or "better"
        c.service = service
        if assistant.SERVICES[service][1] == "anthropic":
            c.service_models[service] = self.ai_service_model.currentData() or assistant.CLAUDE_MODELS[0][0]
        else:
            text = self.ai_service_model.currentText().strip()
            if text:
                c.service_models[service] = text
            else:
                c.service_models.pop(service, None)
        url = self.ai_url.text().strip()
        if url and url != assistant.SERVICES[service][2]:
            c.service_urls[service] = url
        else:
            c.service_urls.pop(service, None)
        c.auto_summary = self.ai_auto.isChecked()
        c.auto_translate = self.ai_auto_translate.currentData() or ""
        self._ai_refresh()
        self.changed.emit()

    def _ai_key_changed(self):
        keys.put(self.ai_service.currentData(), self.ai_key.text())
        self._ai_refresh()

    def _ai_refresh(self):
        c = self.cfg
        local = c.assistant != "account"
        self.ai_local.setVisible(local)
        self.ai_account.setVisible(not local)
        mb = assistant.LOCAL_MODELS[c.local_model][2]
        about = {"standard": tr("Quicker and lighter, but it can mix up who decided what: check its summaries."),
                 "better": tr("Clearer summaries and better answers; needs about 4 GB of free memory.")}
        state = tr("on this computer") if assistant.local_ready(c.local_model) else \
            tr("{human_mb}, downloaded the first time").format(human_mb = human_mb(mb))
        self.ai_model_hint.setText(tr("{get}  ·  {state}. Translation uses its own {value} MB model. Nothing leaves your computer.").format(get=about.get(c.local_model, ''), state=state, value=assistant.TRANSLATOR[2]))
        service = c.service
        _name, proto, address, needs_key = assistant.SERVICES[service]
        self.ai_key_label.setText(tr("API key") if needs_key else tr("API key (if it needs one)"))
        self.ai_get_key.setVisible(service in KEY_PAGES)
        show_url = service in ("ollama", "lmstudio", "custom")
        self.ai_url_label.setVisible(show_url)
        self.ai_url.setVisible(show_url)
        self.ai_list.setVisible(proto != "anthropic")
        company = assistant.PRIVACY.get(service)
        hint = (tr("Transcripts are sent to {company} when you use the assistant.").format(company = company) if company
                else tr("Transcripts are sent to the address above."))
        if needs_key and not keys.stored_safely():
            hint += tr(" The key is kept only until Transcriptor closes.")
        elif needs_key:
            hint += (tr(" The key is kept safely in your Mac's keychain.") if sys.platform == "darwin"
                     else tr(" The key is kept safely in Windows Credential Manager."))
        self.ai_account_hint.setText(hint)

    def _open_key_page(self):
        QDesktopServices.openUrl(QUrl(KEY_PAGES[self.ai_service.currentData()]))

    def _list_models(self):
        from .assistant_view import Job
        keys.put(self.ai_service.currentData(), self.ai_key.text())
        service = self.ai_service.currentData()
        url = self.ai_url.text().strip()

        def work(_job):
            writer = assistant.OpenAIWriter(service, keys.get(service), "list", url)
            return writer.models()

        def done(names):
            current = self.ai_service_model.currentText()
            self.ai_service_model.blockSignals(True)
            self.ai_service_model.clear()
            for n in names:
                self.ai_service_model.addItem(n, n)
            self.ai_service_model.setEditText(current if current else (names[0] if names else ""))
            self.ai_service_model.blockSignals(False)
            self.ai_account_hint.setText(tr("{len} models found.").format(len=len(names)) if names else tr("No models found."))
            self._ai_emit()
            self.ai_list.setEnabled(True)

        def failed(message, _details):
            self.ai_account_hint.setText(message)
            self.ai_list.setEnabled(True)

        self.ai_list.setEnabled(False)
        self.ai_account_hint.setText(tr("Looking up models…"))
        self._ai_job = Job(work, self)
        self._ai_job.done.connect(done)
        self._ai_job.failed.connect(failed)
        self._ai_job.start()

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
        self.formats_hint.setText(tr("Interview.mp3  →  ") + ",  ".join(names))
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

    def _look_for_chip(self):
        """Look for an ordinary graphics chip, once, without holding up the window."""
        if self._chip_search is None and graphics.program() is not None:
            def work():
                found = graphics.chip()
                with contextlib.suppress(RuntimeError):        # the window has closed meanwhile
                    self._chip_found.emit(found)
            self._chip_search = threading.Thread(target=work, name="graphics-chip", daemon=True)
            self._chip_search.start()

    def _show_chip(self, chip):
        self._chip = chip
        if chip is not None:
            self._offer_graphics()
        self._refresh_device_hint()

    def _offer_graphics(self):
        if self.device.findData("graphics") < 0:
            self.device.addItem(tr("Graphics chip (experimental)"), "graphics")

    def _refresh_device_hint(self):
        c = self.cfg
        if self._gpu is None and not self.isVisible():
            self.device_hint.setText("")
            return
        if self._gpu is None:
            self._gpu = core.gpu_available()
        if c.run_model == telegram.NAME and not c.online:
            text = tr("The Telegram model always runs on the processor, where it is quick enough.")
        elif c.device == "graphics":
            text = (tr("{name} helps with the listening, mostly with the Turbo and Large models. It is tested first, "
                       "and used only if it is faster and works well here.").format(name=self._chip.name)
                    if self._chip else tr("Used only if a working graphics chip is found; if not, the processor is used."))
        elif sys.platform == "darwin":
            text = tr("Transcribes on the Mac's own processor.")
        elif c.device == "cpu":
            text = tr("Works on every computer.")
        elif self._gpu:
            text = tr("An NVIDIA graphics card was found; it is used if its CUDA libraries are installed.")
        else:
            text = (tr("No NVIDIA graphics card found, so the processor is used.")
                    if c.device == "auto" else tr("No NVIDIA graphics card found: the processor will be used."))
        self.device_hint.setText(text)

    def showEvent(self, e):
        super().showEvent(e)
        self.people.refresh()                     # somebody may have been remembered from a transcript
        self._look_for_chip()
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

    def _on_ui_language(self, *_):
        code = self.ui_language.currentData() or ""
        if code != self.cfg.ui_language:
            self.cfg.ui_language = code
            self.changed.emit()
        shown = i18n.current
        wanted = code or i18n.system_language()
        self.restart_row.setVisible(wanted != shown)

    def _on_updates(self, on):
        self.cfg.check_updates = on
        self.changed.emit()

    def _on_watch(self, on):
        if on and not self.cfg.watch_dir and not self._browse_watch():
            self.watch.setChecked(False)            # no folder chosen: stay off
            return
        self.cfg.watch = on
        self._refresh_watch()
        self.changed.emit()

    def _browse_watch(self) -> bool:
        folder = QFileDialog.getExistingDirectory(self, tr("Choose a folder to watch for new recordings"),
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
        folder = QFileDialog.getExistingDirectory(self, tr("Choose where transcripts are saved"), self.cfg.out_dir)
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
        for w in (self.engine, self.online_service, self.online_model, self.online_key,
                  self.model, self.language, self.out, self.browse, self.out_reset, self.overwrite,
                  self.vad, self.task, self.quality, self.formats, self.prompt, self.device,
                  self.preset, self.guard, self.speakers, self.speaker_count, self.voices, self.denoise, self.special, self.second,
                  self.presets, self.preset_save, self.preset_delete,
                  self.threads, self.manage, self.name_edit, self.name_reset, *self._token_buttons):
            w.setEnabled(not locked)
        self.lock_note.setVisible(locked)

    @property
    def summary(self) -> str:
        return "   ·   ".join(self.summary_parts)

    @property
    def summary_parts(self) -> tuple:
        """The quality, the language and the formats, each in a word or two."""
        c = self.cfg
        lang = tr("Auto") if not c.language else LANGUAGE_BY_CODE.get(c.language, c.language).split(" (")[0]
        if c.task == "translate":
            lang += tr(" → English")
        fmts = " + ".join(FORMAT_SHORT.get(f, f) for f in c.formats[:3]) + ("…" if len(c.formats) > 3 else "")
        quality = tr(core.PRESET_LABELS[c.preset]) if c.preset != "custom" else core.model_label(c.run_model)
        if c.two_models:
            quality = tr("{quality} + check").format(quality=core.model_label(c.run_model) if c.preset == "telegram" else quality)
        if c.online:
            quality = online.label(c.online)
        return quality, lang, fmts
