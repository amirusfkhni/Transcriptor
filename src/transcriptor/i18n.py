"""The app in the user's language.

Every piece of interface text goes through tr(): English is the original, and each language has a
table in locales/<code>.json mapping the English text to its translation. Text with a value in it
is written with {placeholders}, so translators can move the value where their grammar needs it:
tr("Saved {name}").format(name=...). Text without a translation simply stays in English.
"""

import json
import locale
import os
import sys
from pathlib import Path

# code -> (name in English, name in the language itself)
LANGUAGES = {
    "en": ("English", "English"),
}
_table: dict = {}
current = "en"


def tr(text: str) -> str:
    return _table.get(text, text) if _table else text


def folder() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    here = Path(__file__).resolve().parent / "locales"
    return here if here.is_dir() else base / "transcriptor" / "locales"


def system_language() -> str:
    """The language Windows (or the system) shows its own menus in, if the app has it."""
    code = ""
    if sys.platform == "win32":
        try:
            import ctypes
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            code = locale.windows_locale.get(lang_id, "")
        except (AttributeError, OSError):
            code = ""
    if not code:
        code = os.environ.get("LANG", "") or (locale.getlocale()[0] or "")
    code = code.split("_")[0].split(".")[0].lower()
    return code if code in LANGUAGES else "en"


def set_language(code: str | None) -> str:
    """Use *code* ("" or None: the system's language). Returns the language now in use."""
    global current, _table
    code = code or system_language()
    if code not in LANGUAGES:
        code = "en"
    _table = {}
    if code != "en":
        try:
            data = json.loads((folder() / f"{code}.json").read_text(encoding="utf-8"))
            _table = {k: v for k, v in data.items() if isinstance(v, str) and v.strip()}
        except (OSError, ValueError):
            code = "en"
    current = code
    return code

