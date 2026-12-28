"""User preferences, stored as JSON in the per-user config folder."""

import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import APP_NAME, core
from .desktop import Shortcut, default_shortcut

THEMES = ("system", "light", "dark")
PAUSE_LENGTHS = (0.3, 0.5, 1.0, 2.0, 3.0)
RECENT_DIRS = 5


def config_dir() -> Path:
    """Where settings live.

    $TRANSCRIPTOR_CONFIG_DIR if set (handy for tests), the portable 'data' folder next to the
    .exe, otherwise %APPDATA%\\Transcriptor on Windows, ~/Library/Application Support/Transcriptor
    on a Mac and ~/.config/transcriptor elsewhere.
    """
    override = os.environ.get("TRANSCRIPTOR_CONFIG_DIR")
    base = os.environ.get("APPDATA")
    if override:
        folder = Path(override)
    elif core.portable_dir():
        folder = core.portable_dir()
    elif sys.platform == "darwin":
        folder = core.mac_support_dir()
    else:
        folder = Path(base) / APP_NAME if base else Path.home() / ".config" / APP_NAME.lower()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _fits(value, default) -> bool:
    """Is *value* of the kind this setting holds? (A file edited by hand can hold anything.)"""
    if default is None or value is None:
        return default is None
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(value, bool) and isinstance(default, bool)
    if isinstance(default, (int, float)):
        return isinstance(value, (int, float))
    return isinstance(value, type(default))


def _read(path: Path) -> str:
    """The settings file. An antivirus or a backup may hold it for a moment: starting with the usual
    settings then would soon write them over the user's own."""
    for wait in (0.05, 0.2, 0.5):
        try:
            return path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            raise
        except OSError:
            time.sleep(wait)
    return path.read_text(encoding="utf-8-sig")


@dataclass
class AppConfig:
    is_new = False                    # no settings file yet: the first run (not saved)

    # transcription
    preset: str = "balanced"          # fast / balanced / best set model + speed; "custom" leaves them
    model: str = "turbo"
    second_model: bool = False        # Telegram's listens too, and the differences are judged
    language: str | None = None
    task: str = "transcribe"          # or "translate" (into English)
    prompt: str = ""                  # names and terms that help recognition
    learn_terms: bool = True          # add the names corrected in a transcript to that list
    guard: bool = True                # drop text Whisper makes up over silence and noise
    denoise: bool = False             # turn down steady background noise before transcribing
    special_model: bool = True        # use a model made for the spoken language, when there is one
    check_updates: bool = True        # now and then, ask GitHub whether a newer version is out
    ui_language: str = ""             # the app's own language ("" = the same as the system)
    last_update_check: float = 0.0
    last_version: str = ""            # the version that ran last, to say when it has been updated
    updating_to: str = ""             # set while an update takes over; still there afterwards = it failed
    skipped_version: str = ""         # "not this one" for an update notice
    speakers: bool = False            # label who speaks (models downloaded on first use)
    remember_voices: bool = False     # offer to remember named speakers, and suggest their names later
    speaker_count: int = 0            # how many people speak; 0 = work it out
    record_what: str = "room"         # room (microphone) / call (microphone + computer) / computer
    record_mic: str = ""              # the microphone's id ("" = the default one)
    record_live: bool = True          # show text while recording
    captions_at: list = field(default_factory=list)      # the live captions window: x, y, width, height
    captions_size: int = 24
    record_dir: str = ""              # where recordings are kept ("" = Documents)
    online: str = ""                  # "" = on this computer, else an online.SERVICES key
    online_models: dict = field(default_factory=dict)     # online service -> model
    online_agreed: list = field(default_factory=list)     # services the user agreed to upload to
    # beside other programs (Settings > Calls and dictation)
    offer_calls: bool = False         # ask whether to record when a call seems to begin
    call_never: dict = field(default_factory=dict)        # programs not to ask about: key -> name
    call_tip: bool = False            # the Record window has mentioned that offer
    dictate: bool = False             # the shortcut below types what is said into any program
    dictate_keys: str = field(default_factory=default_shortcut)
    dictate_code: int = -1            # the key's number on this keyboard (-1: go by its name)
    dictate_hold: bool = True         # hold the keys while speaking; else press to start and to stop
    dictate_mic: str = ""             # the microphone's id ("" = the default one)
    dictate_language: str = ""        # "" = like the recordings, "auto" = detect, or a language
    background: bool = False          # closing the window leaves an icon, and all this goes on
    background_told: bool = False     # ...which was explained once
    # output
    formats: list = field(default_factory=lambda: ["txt"])
    out_dir: str = ""
    recent_out_dirs: list = field(default_factory=list)   # last few "Save to" folders
    name_pattern: str = "{name}"      # transcript file name, see core.output_stem
    overwrite: bool = False
    # performance
    quality: str = "balanced"         # fast / balanced / accurate (beam size)
    device: str = "auto"              # auto / cpu / cuda / graphics
    threads: int = 0                  # 0 = automatic
    vad: bool = False
    models_dir: str = ""              # "" = default location
    # behaviour
    keep_awake: bool = True           # stop the computer from sleeping mid-batch
    notify: bool = True               # desktop notification when a batch finishes
    watch: bool = False               # transcribe new recordings saved to watch_dir (while open)
    watch_dir: str = ""
    # assistant
    assistant: str = "local"          # "local" (on this computer) or "account" (the user's AI service)
    local_model: str = "better"       # see assistant.LOCAL_MODELS
    service: str = "claude"           # see assistant.SERVICES
    service_models: dict = field(default_factory=dict)    # service -> model
    service_urls: dict = field(default_factory=dict)      # service -> address (local servers, other)
    summary_language: str = ""        # "" = the recording's own language
    translate_to: str = ""            # the last language translated into
    auto_summary: bool = False        # summarise each new transcript
    auto_translate: str = ""          # translate each new transcript into this language ("" = off)
    # appearance
    theme: str = "system"
    accent: str = "system"            # "system" or a #rrggbb colour
    font_size: int = 15               # transcript text, in pixels
    show_times: bool = True           # timestamps in the live transcript
    playback_rate: float = 1.0        # listening speed when checking a transcript
    highlight_unsure: bool = True     # underline words Whisper wasn't sure of
    last_export: str = "docx"         # the format chosen last time in Export
    mark_pauses: bool = False         # Export: write the pauses in
    pause_length: float = 0.5         # the shortest pause written, in seconds
    labels: dict = field(default_factory=dict)            # labels for highlights used lately -> their colour
    link_subs: bool = False           # links: use the video's own subtitles when it has them
    link_video: bool = False          # links: also make a copy of the video with subtitles
    saved_presets: dict = field(default_factory=dict)     # name -> the settings below, saved by the user
    window: list | None = None        # [x, y, width, height]
    maximized: bool = False
    split: float | None = None        # the queue's share of the window width (None = default)

    @classmethod
    def load(cls) -> "AppConfig":
        cfg = cls()
        path = config_dir() / "settings.json"
        try:
            raw = json.loads(_read(path))
        except (OSError, ValueError):
            cfg.is_new = not path.exists()
            return cfg
        if not isinstance(raw, dict):
            return cfg
        if "format" in raw and "formats" not in raw:      # settings from 1.0
            raw["formats"] = [raw["format"]]
        if "preset" not in raw and "model" in raw:        # settings from 1.1: keep their choice
            raw["preset"] = core.preset_for(raw.get("model"), raw.get("quality", "accurate"))
            raw.setdefault("quality", "accurate")
        known = {f.name for f in fields(cls)}
        for key, value in raw.items():
            if key in known and _fits(value, getattr(cfg, key)):
                setattr(cfg, key, value)
        cfg._validate()
        return cfg

    def _validate(self) -> None:
        """Guard against hand-edited / outdated values."""
        d = AppConfig()
        if self.model not in core.MODEL_NAMES:
            self.model = d.model
        if not isinstance(self.formats, list):
            self.formats = d.formats
        self.formats = [f for f in dict.fromkeys(self.formats) if f in core.FORMAT_KEYS] or d.formats
        if self.language is not None and self.language not in list(core.LANGUAGE_NAMES):
            self.language = None
        if not (isinstance(self.window, list) and len(self.window) == 4
                and all(isinstance(v, int) and abs(v) < 100_000 for v in self.window)):
            self.window = None
        if self.theme not in THEMES:
            self.theme = d.theme
        if self.task not in core.TASKS:
            self.task = d.task
        if self.quality not in core.QUALITY:
            self.quality = d.quality
        if self.preset != "custom":           # hand-edited or old files: the model and speed win
            self.preset = core.preset_for(self.model, self.quality)
        if not isinstance(self.learn_terms, bool):
            self.learn_terms = d.learn_terms
        if not isinstance(self.guard, bool):
            self.guard = d.guard
        if self.device not in core.DEVICES:
            self.device = d.device
        if not isinstance(self.threads, int) or not 0 <= self.threads <= 64:
            self.threads = d.threads
        if self.playback_rate not in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            self.playback_rate = 1.0
        if self.split is not None and (not isinstance(self.split, (int, float)) or not 0.1 <= self.split <= 0.9):
            self.split = None
        if not isinstance(self.font_size, int) or not 11 <= self.font_size <= 28:
            self.font_size = d.font_size
        if not isinstance(self.speakers, bool):
            self.speakers = False
        if self.record_what not in ("room", "call", "computer"):
            self.record_what = "room"
        if not isinstance(self.record_live, bool):
            self.record_live = True
        if self.speaker_count not in (0, 2, 3, 4, 5, 6):
            self.speaker_count = 0
        if not isinstance(self.watch, bool):
            self.watch = False
        for name in ("prompt", "out_dir", "models_dir", "name_pattern", "watch_dir", "record_mic", "record_dir"):
            if not isinstance(getattr(self, name), str):
                setattr(self, name, "")
        if not self.name_pattern.strip():
            self.name_pattern = d.name_pattern
        if not Shortcut.read(self.dictate_keys):
            self.dictate_keys, self.dictate_code = d.dictate_keys, -1
        if self.dictate_language not in ("", "auto", *core.LANGUAGE_NAMES):
            self.dictate_language = ""
        self.call_never = {str(k): v for k, v in self.call_never.items() if isinstance(v, str)}
        from .assistant import LOCAL_MODELS, SERVICES
        if self.assistant not in ("local", "account"):
            self.assistant = d.assistant
        if self.local_model not in LOCAL_MODELS:
            self.local_model = d.local_model
        if self.service not in SERVICES:
            self.service = d.service
        for name in ("service_models", "service_urls"):
            value = getattr(self, name)
            setattr(self, name, {k: v for k, v in value.items() if isinstance(v, str)}
                    if isinstance(value, dict) else {})
        for name in ("summary_language", "translate_to", "auto_translate"):
            if getattr(self, name) not in core.LANGUAGE_NAMES:
                setattr(self, name, "")
        if not isinstance(self.saved_presets, dict):
            self.saved_presets = {}
        self.saved_presets = {str(k): v for k, v in self.saved_presets.items() if isinstance(v, dict)}
        if not isinstance(self.special_model, bool):
            self.special_model = True
        if not isinstance(self.denoise, bool):
            self.denoise = False
        if not isinstance(self.highlight_unsure, bool):
            self.highlight_unsure = True
        if not isinstance(self.mark_pauses, bool):
            self.mark_pauses = False
        if self.pause_length not in PAUSE_LENGTHS:
            self.pause_length = d.pause_length
        from .editing import LABEL_KEYS
        self.labels = {k: v for k, v in self.labels.items() if v in LABEL_KEYS} if isinstance(self.labels, dict) else {}
        if not isinstance(self.auto_summary, bool):
            self.auto_summary = False
        from .online import SERVICES as ONLINE
        from .online import model_id
        if self.online not in ONLINE:
            self.online = ""
        if not isinstance(self.online_models, dict):
            self.online_models = {}
        self.online_models = {k: model_id(k, v) for k, v in self.online_models.items()   # a shown name: its id
                              if k in ONLINE and isinstance(v, str)}
        if not isinstance(self.online_agreed, list):
            self.online_agreed = []
        self.online_agreed = [k for k in self.online_agreed if k in ONLINE]
        if self.online and self.online not in self.online_agreed:      # never upload without the notice
            self.online = ""
        if not isinstance(self.recent_out_dirs, list):
            self.recent_out_dirs = []
        self.recent_out_dirs = [p for p in self.recent_out_dirs if isinstance(p, str) and p][:RECENT_DIRS]

    PRESET_FIELDS = ("preset", "model", "quality", "second_model", "language", "task", "prompt", "guard", "denoise", "special_model", "speakers",
                     "speaker_count", "formats", "out_dir", "name_pattern", "vad", "auto_summary", "auto_translate",
                     "online")

    def save_preset(self, name: str) -> None:
        """Remember the current transcription and output settings under *name*."""
        self.saved_presets[name] = {k: getattr(self, k) for k in self.PRESET_FIELDS}

    def use_preset(self, name: str) -> bool:
        values = self.saved_presets.get(name)
        if not isinstance(values, dict):
            return False
        for k in self.PRESET_FIELDS:
            if k in values and _fits(values[k], getattr(AppConfig, k, None)):
                setattr(self, k, values[k])
        self._validate()
        return True

    def apply_preset(self) -> None:
        """Fast, Balanced and Best each stand for a model and a speed."""
        if self.preset in core.PRESETS:
            self.model, self.quality = core.PRESETS[self.preset]

    def choose_model(self, name: str) -> None:
        """A model picked by hand (in Manage models): keep the preset only if it still fits."""
        self.model = name
        self.preset = core.preset_for(name, self.quality)

    @property
    def run_model(self) -> str:
        """The model that will actually run (translation needs Large rather than Turbo; a language
        with a model of its own uses that one, when chosen)."""
        return self._models[0]

    @property
    def two_models(self) -> bool:
        """Do two models really work together on the next run?"""
        return self._models[1]

    @property
    def _models(self) -> tuple:
        return core.models_for(self.model, self.second_model, self.task, self.language, self.special_model)

    @property
    def model_here(self) -> bool:
        """Does the next run need no download?"""
        return core.model_on_disk(self.run_model, self.models_path, self.language) and (
            not self.two_models or core.model_on_disk("telegram", self.models_path, self.language))

    @property
    def dictating_in(self) -> str | None:
        """The language to dictate in; None: found out each time."""
        return {"": self.language, "auto": None}.get(self.dictate_language, self.dictate_language)

    def save(self) -> None:
        try:
            path = config_dir() / "settings.json"
            tmp = path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps(asdict(self), indent=2))
                f.flush()
                os.fsync(f.fileno())
            core._move(tmp, path, 3)            # never leave a half-written settings file
        except OSError:
            pass

    def set_out_dir(self, folder: str) -> None:
        """Choose where transcripts go ("" = next to each recording) and remember it."""
        self.out_dir = folder
        if folder:
            norm = os.path.normcase(os.path.abspath(folder))
            rest = [p for p in self.recent_out_dirs if os.path.normcase(os.path.abspath(p)) != norm]
            self.recent_out_dirs = [folder] + rest[:RECENT_DIRS - 1]

    @property
    def models_path(self) -> Path:
        return Path(self.models_dir) if self.models_dir else core.default_models_dir()

    def to_core(self) -> core.Settings:
        return core.Settings(
            model=self.run_model, second=self.two_models, formats=tuple(self.formats), language=self.language,
            overwrite=self.overwrite, vad=self.vad, device=self.device, threads=self.threads,
            quality=self.quality, prompt=self.prompt, task=self.task, name_pattern=self.name_pattern,
            guard=self.guard, denoise=self.denoise, speakers=self.speaker_count if self.speakers else -1,
            voices=self.remember_voices, keep_review=True,
            online=self.online, online_model=self.online_models.get(self.online, ""),
            out_dir=Path(self.out_dir) if self.out_dir else None,
            models_dir=Path(self.models_dir) if self.models_dir else None)
