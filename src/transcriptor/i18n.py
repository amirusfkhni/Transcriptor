"""The app in the user's language.

Every piece of interface text goes through tr(): English is the original, and each language has a
table in locales/<code>.json mapping the English text to its translation. Text with a value in it
is written with {placeholders}, so translators can move the value where their grammar needs it:
tr("Saved {name}").format(name=...). Text without a translation simply stays in English.
"""

import json
import locale
import os
import re
import sys
from pathlib import Path

# code -> (name in English, name in the language itself)
LANGUAGES = {
    "en": ("English", "English"),
}
_table: dict = {}
current = "en"


def tr(text: str) -> str:
    text = _table.get(text, text) if _table else text
    return mac_keys(text) if _MAC and ("Ctrl+" in text or "Alt+" in text or text == "Del") else text


_MAC = sys.platform == "darwin"
# Shortcuts that mean something else on a Mac (hide, minimise, Spotlight) or have a Mac's own form.
_MAC_OWN = {"Ctrl+H": "Ctrl+Shift+L", "Ctrl+M": "Ctrl+Shift+M", "Ctrl+Space": "Ctrl+P", "Ctrl+Y": "Ctrl+Shift+Z",
            "F1": "Ctrl+/", "F3": "Ctrl+G", "Shift+F3": "Ctrl+Shift+G"}
_MAC_MODIFIERS = {"Ctrl": "\u2318", "Shift": "\u21e7", "Alt": "\u2325"}      # command, shift, option
_MAC_KEYS = {"Enter": "\u21a9", "Return": "\u21a9", "Up": "\u2191", "Down": "\u2193", "Left": "\u2190",
             "Right": "\u2192", "Delete": "\u232b", "Del": "\u232b"}
_SHORTCUT = re.compile(r"\b(?:Ctrl|Alt|Shift)\+(?:(?:Shift|Alt)\+)*[^\s)]+?(?=[\s)]|$)|^(?:F1|F3|Del|Delete|Enter)$")


def here(windows: str, mac: str) -> str:
    """The wording for this system: *mac* on a Mac, *windows* anywhere else."""
    return mac if _MAC else windows


def keys(shortcut: str) -> str:
    """The keys (in Qt's words) that *shortcut* has on this system. Qt itself already turns the
    Ctrl of every shortcut into the Command key on a Mac."""
    return _MAC_OWN.get(shortcut, shortcut) if _MAC else shortcut


def keys_label(keys: str) -> str:
    """A shortcut such as "Ctrl+H" the way this system writes it."""
    return mac_keys(keys) if _MAC else keys


def mac_keys(text: str) -> str:
    """Shortcuts as a Mac shows them: "Ctrl+Shift+O" becomes "⇧⌘O" (Qt already turns the Ctrl
    of every shortcut into the Command key there)."""
    def one(m):
        found = re.fullmatch(r"((?:(?:Ctrl|Alt|Shift)\+)*)(.+)", _MAC_OWN.get(m.group(0), m.group(0)))
        mods = found.group(1).split("+")
        return "".join(_MAC_MODIFIERS[k] for k in ("Alt", "Shift", "Ctrl") if k in mods) + \
            _MAC_KEYS.get(found.group(2), found.group(2))
    return _SHORTCUT.sub(one, text)


def folder() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    here = Path(__file__).resolve().parent / "locales"
    return here if here.is_dir() else base / "transcriptor" / "locales"


def system_language() -> str:
    """The language the system shows its own menus in, if the app has it."""
    code = ""
    if sys.platform == "win32":
        try:
            import ctypes
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            code = locale.windows_locale.get(lang_id, "")
        except (AttributeError, OSError):
            code = ""
    elif sys.platform == "darwin":
        try:                                     # apps opened from the Finder have no $LANG
            from PySide6.QtCore import QLocale
            code = (QLocale.system().uiLanguages() or [""])[0].replace("-", "_")
        except Exception:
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

