"""A record of every file Transcriptor has finished, kept in the settings folder.

Each finished file is appended to ``history.jsonl`` the moment it is saved and flushed to
disk, so the record survives even if the app is killed. One JSON object per line; a line
torn by a crash is simply skipped.
"""

import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List

from . import config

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
        with open(path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        pass
    return entry


def load() -> List[Entry]:
    """All entries, newest first."""
    try:
        lines = path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    known = set(Entry.__dataclass_fields__)
    entries = []
    for line in lines:
        try:
            raw = json.loads(line)
            if isinstance(raw, dict) and "media" in raw:
                entries.append(Entry(**{k: v for k, v in raw.items() if k in known}))
        except (ValueError, TypeError):
            continue                               # a line torn by a crash
    entries.sort(key=lambda e: e.finished, reverse=True)
    if len(entries) > LIMIT:
        entries = entries[:LIMIT]
        _write(entries)
    return entries


def _write(entries: List[Entry]) -> None:
    """Replace the whole file (oldest first, as appended) atomically."""
    try:
        tmp = path().with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            for e in sorted(entries, key=lambda e: e.finished):
                f.write(json.dumps(asdict(e), ensure_ascii=False) + "\n")
        os.replace(tmp, path())
    except OSError:
        pass


def remove(ids) -> None:
    ids = set(ids)
    _write([e for e in load() if e.id not in ids])


def update(entry: Entry) -> None:
    """Save changes to an existing entry (for example after its transcript was renamed)."""
    _write([entry if e.id == entry.id else e for e in load()])


def clear() -> None:
    _write([])
