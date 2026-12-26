"""List every piece of interface text, to translate: writes locales/<code>.json with the English text as keys,
keeping translations already there.

    python scripts/strings.py fa        # then translate the empty values in src/transcriptor/locales/fa.json
"""

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "transcriptor"
sys.path.insert(0, str(SRC.parent))


def found_in_code() -> list:
    out = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr"
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                out.append(node.args[0].value)
    return out


def found_in_tables() -> list:
    """Text the code passes to tr() from a table (names of formats, presets, models, exports)."""
    from transcriptor import core, exports, graphics
    out = [d for _k, d in core.MODELS] + list(core.PRESET_LABELS.values()) + [n for n, _c in core.LANGUAGES]
    out += [d for _k, _s, d in core.FORMATS]
    out += graphics.NOTES
    for _k, _s, name, desc in exports.EXPORTS:
        out += [name, desc]
    out += ["Skipped", "Already has a transcript", "File no longer exists"]      # core's reasons, capitalised
    return out


def main(code: str):
    path = SRC / "locales" / f"{code}.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    keys = list(dict.fromkeys(found_in_code() + found_in_tables()))
    data = {k: old.get(k, "") for k in keys}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    missing = sum(1 for v in data.values() if not v)
    print(f"{path.relative_to(ROOT)}: {len(data)} texts, {missing} to translate")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "fa")
