"""A record of every file Transcriptor has finished, kept in the settings folder.

Each finished file is appended to ``history.jsonl`` the moment it is saved and flushed to
disk, so the record survives even if the app is killed. One JSON object per line; a line
torn by a crash is simply skipped.
"""

import contextlib
import json
import math
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List

from . import config, core, matching

LIMIT = 5000                         # oldest entries are dropped beyond this


@dataclass
class Entry:
    media: str                                    # the recording
    outputs: list = field(default_factory=list)  # transcript files written
    finished: float = 0.0                         # time.time() when it was saved
    duration: float | None = None                 # recording length, seconds
    took: float | None = None                     # how long transcribing took, seconds
    model: str = ""
    language: str = ""                            # detected (or chosen) language code
    task: str = "transcribe"
    session: str = ""                             # which run of the app made it
    tags: list = field(default_factory=list)      # the user's own labels, e.g. "lectures"
    folder: str = ""                              # a course or project it belongs to
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def media_path(self) -> Path:
        return Path(self.media)

    @property
    def output_paths(self) -> List[Path]:
        return [Path(p) for p in self.outputs]

    def existing_output(self) -> Path | None:
        return next((p for p in self.output_paths if p.exists()), None)


# A new id every time the app starts: entries made by this run are told apart from older ones.
SESSION = uuid.uuid4().hex


def path() -> Path:
    return config.config_dir() / "history.jsonl"


def add(entry: Entry) -> Entry:
    """Append *entry* and flush it to disk right away."""
    if not entry.session:
        entry.session = SESSION
    if not entry.finished:
        entry.finished = time.time()
    try:
        torn = False
        with contextlib.suppress(OSError), open(path(), "rb") as f:      # a crash cut the last line?
            f.seek(-1, os.SEEK_END)
            torn = f.read(1) != b"\n"
        with open(path(), "a", encoding="utf-8") as f:
            f.write(("\n" if torn else "") + json.dumps(asdict(entry), ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        pass
    return entry


def load() -> List[Entry]:
    """All entries, newest first."""
    try:
        return _read()
    except OSError:
        return []


def _read() -> List[Entry]:
    """All entries, newest first. Raises OSError if the list exists but can't be read just now
    (a virus scanner or a backup holds it): that is not the same as an empty list."""
    for wait in (0.05, 0.2, 0.5, None):
        try:
            lines = path().read_text(encoding="utf-8", errors="replace").split("\n")
            break
        except FileNotFoundError:
            return []
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)
    known = set(Entry.__dataclass_fields__)
    entries = []
    for line in lines:
        try:
            raw = json.loads(line)
            if isinstance(raw, dict) and isinstance(raw.get("media"), str):
                entries.append(Entry(**{k: v for k, v in raw.items() if k in known and _fits(k, v)}))
        except (ValueError, TypeError):
            continue                               # a line torn by a crash
    entries.sort(key=lambda e: e.finished, reverse=True)
    if len(entries) > LIMIT:
        entries = entries[:LIMIT]
        _write(entries)
    return entries


def _fits(name: str, value) -> bool:
    """Is *value* the kind of thing an entry's *name* holds? One odd line must not hide the whole Library."""
    if name in ("outputs", "tags"):
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    if name in ("finished", "duration", "took"):
        return (isinstance(value, (int, float)) and math.isfinite(value)) or (value is None and name != "finished")
    return isinstance(value, str)


def _write(entries: List[Entry]) -> None:
    """Replace the whole file (oldest first, as appended) atomically."""
    try:
        tmp = path().with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            for e in sorted(entries, key=lambda e: e.finished):
                f.write(json.dumps(asdict(e), ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())                   # the only copy: whole before it replaces the old one
        core._move(tmp, path(), 4)
    except OSError:
        pass


def _change(how) -> None:
    """Rewrite the list with *how*(entries). If it can't be read, nothing is written over it."""
    with contextlib.suppress(OSError):
        _write(how(_read()))


def remove(ids) -> None:
    ids = set(ids)
    _change(lambda entries: [e for e in entries if e.id not in ids])


def restore(gone) -> None:
    """Put removed entries back, as they were."""
    gone = {e.id: e for e in gone}
    _change(lambda entries: [e for e in entries if e.id not in gone] + list(gone.values()))


def update(entry: Entry) -> None:
    """Save changes to an existing entry (for example after its transcript was renamed)."""
    _change(lambda entries: [entry if e.id == entry.id else e for e in entries])


def update_many(entries) -> None:
    changed = {e.id: e for e in entries}
    _change(lambda entries: [changed.get(e.id, e) for e in entries])


def clear() -> None:
    _write([])


def all_tags(entries) -> List[str]:
    return sorted({t for e in entries for t in (e.tags or [])}, key=str.casefold)


def all_folders(entries) -> List[str]:
    return sorted({e.folder for e in entries if e.folder}, key=str.casefold)


def clean_tags(text: str) -> List[str]:
    """"lectures, #exam  week" -> ["lectures", "exam week"]"""
    out = []
    for part in text.replace("#", ",").split(","):
        tag = " ".join(part.split())
        if tag and tag.casefold() not in {t.casefold() for t in out}:
            out.append(tag[:40])
    return out


_texts: dict = {}                                # transcript file -> (its size and time, its text)


def _print_of(entry: Entry):
    """The transcript file of *entry* with its size and time, or None if there is none to read."""
    for p in entry.outputs:
        with contextlib.suppress(OSError):
            st = os.stat(p)
            return p, (st.st_size, st.st_mtime_ns)
    return None


def known_text(entry: Entry) -> str | None:
    """The words of *entry*'s transcript if they were read before; None = its file must be read."""
    found = _print_of(entry)
    if found is None:
        return ""
    cached = _texts.get(found[0])
    return cached[1] if cached and cached[0] == found[1] else None


def text_of(entry: Entry) -> str:
    """The words of *entry*'s transcript (cached until the file changes)."""
    text = known_text(entry)
    if text is not None:
        return text
    found = _print_of(entry)
    if found is None:
        return ""
    text = None
    if core.format_suffix(Path(found[0])) == ".txt":     # the words alone: no need to read every word's time
        with contextlib.suppress(OSError, ValueError):
            text = " ".join(Path(found[0]).read_text(encoding="utf-8-sig").split())
    if text is None:
        text = ""
        with contextlib.suppress(Exception):         # a file that can't be read has no words to find
            said = core.load_review(entry.media_path, entry.output_paths) or core.load_transcript(entry.output_paths)
            text = " ".join(t for _s, _e, t in said.segments) if said else ""
    _texts[found[0]] = (found[1], text)
    return text


_folded: dict = {}                       # recording -> (what was said, the same ready for searching)


def folded(entry, text: str) -> str:
    """*text* as matching.fold makes it, kept: every letter typed in the search box asks for all of them."""
    kept = _folded.get(entry.media)
    if kept is None or kept[0] is not text:
        kept = _folded[entry.media] = (text, matching.fold(text))
    return kept[1]


def snippet(text: str, query: str, width: int = 70) -> str:
    """The words around the first place *query* appears in *text*."""
    found = matching.spans(text, query)
    if not found:
        return ""
    i = found[0][0]
    a = max(0, i - width // 3)
    b = min(len(text), i + len(query) + width)
    if a:
        a = text.find(" ", a) + 1 or a
    return ("…" if a else "") + " ".join(text[a:b].split()) + ("…" if b < len(text) else "")
