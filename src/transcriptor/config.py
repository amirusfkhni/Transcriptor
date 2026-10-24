"""User preferences, stored as JSON in the per-user config folder."""

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import APP_NAME, core

THEMES = ("system", "light", "dark")


def config_dir() -> Path:
    """Where settings live.

    $TRANSCRIPTOR_CONFIG_DIR if set (handy for portable use and tests), otherwise
    %APPDATA%\\Transcriptor on Windows and ~/.config/transcriptor elsewhere.
    """
    override = os.environ.get("TRANSCRIPTOR_CONFIG_DIR")
    base = os.environ.get("APPDATA")
    if override:
        folder = Path(override)
    else:
        folder = Path(base) / APP_NAME if base else Path.home() / ".config" / APP_NAME.lower()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@dataclass
class AppConfig:
    model: str = "medium"
    format: str = "txt"
    language: str | None = None
    out_dir: str = ""
    overwrite: bool = False
    vad: bool = False
    theme: str = "system"
    accent: str = "system"            # "system" or a #rrggbb colour
    window: list | None = None        # [x, y, width, height]

    @classmethod
    def load(cls) -> "AppConfig":
        cfg = cls()
        try:
            raw = json.loads((config_dir() / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cfg
        known = {f.name for f in fields(cls)}
        for key, value in raw.items():
            if key in known:
                setattr(cfg, key, value)
        # Guard against hand-edited / outdated values.
        if cfg.model not in core.MODEL_NAMES:
            cfg.model = "medium"
        if cfg.format not in core.FORMAT_KEYS:
            cfg.format = "txt"
        if cfg.theme not in THEMES:
            cfg.theme = "system"
        return cfg

    def save(self) -> None:
        try:
            (config_dir() / "settings.json").write_text(
                json.dumps(asdict(self), indent=2), encoding="utf-8")
        except OSError:
            pass

    def to_core(self) -> core.Settings:
        return core.Settings(
            model=self.model, format=self.format, language=self.language,
            overwrite=self.overwrite, vad=self.vad,
            out_dir=Path(self.out_dir) if self.out_dir else None)
