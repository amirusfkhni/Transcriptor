"""Remembered voices: naming somebody in one recording can suggest their name in the next.

What is kept is a voiceprint, a list of numbers that says how a voice sounds, never any sound. It is
made only for the people the user asks to remember, stays in the app's data folder, and is thrown away
when the model that made it changes. Nothing here may be logged, reported or exported.
"""

import contextlib
import json
import math
import os
import threading
import time
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List

from . import core, speakers

MODEL = speakers.EMBEDDING[2][:16]       # voiceprints of different models can't be compared
RATE = core.SAMPLE_RATE
# Chosen on real meetings (AMI) and read books (LibriSpeech): strangers reach 0.60 now and then, two similar
# voices in one room 0.73; the same person again is mostly above 0.80, or 0.75 through another microphone.
ALIKE = 0.70                             # how alike two voices must be to suggest a name
MARGIN = 0.10                            # and how much more alike than the next person remembered
STRANGER = 0.40                          # less alike than this: not added to that person's voiceprint
WINDOW = 10.0                            # seconds of speech looked at together
LONGEST = 60.0                           # more speech than this makes it no surer
SHORTEST = 10.0                          # seconds of speech needed to suggest a name
TO_REMEMBER = 20.0                       # and to remember a voice
KEEP = 5                                 # recordings kept in one person's voiceprint, the newest
_lock = threading.Lock()


class VoiceError(Exception):
    """Why a voice couldn't be remembered, for people to read."""


@dataclass
class Person:
    name: str
    prints: List[List[float]] = field(default_factory=list)     # one per recording
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    added: float = field(default_factory=time.time)


# --------------------------------------------------------------------------- #
# The people remembered
# --------------------------------------------------------------------------- #
def path() -> Path:
    return core.app_data_dir() / "voices" / "voices.json"


def _is_print(v) -> bool:
    return (isinstance(v, list) and len(v) > 1 and all(type(x) in (int, float) and math.isfinite(x) for x in v)
            and any(v))


def _read() -> List[Person]:
    """Everyone readable in the file; a damaged entry costs only itself. OSError: it can't be read now."""
    try:
        doc = json.loads(path().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []
    entries = doc.get("people") if isinstance(doc, dict) else None
    out: List[Person] = []
    for p in entries if isinstance(entries, list) else ():
        if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"].strip():
            continue
        prints = [v for v in p.get("prints") or () if _is_print(v)] if isinstance(p.get("prints"), list) else []
        added = p.get("added")
        person = Person(p["name"].strip(), prints if doc.get("model") == MODEL else [],
                        added=added if isinstance(added, (int, float)) else 0.0)
        if isinstance(p.get("id"), str) and p["id"] not in {x.id for x in out}:
            person.id = p["id"]
        out.append(person)
    if doc and out and doc.get("model") != MODEL:              # made by another model: useless, so not kept either
        with contextlib.suppress(OSError):
            _write(out)
    return out


def _write(people: List[Person]) -> None:
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(file.name + ".tmp")
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump({"model": MODEL, "people": [asdict(p) for p in people]}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, file)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


def people() -> List[Person]:
    """Everyone remembered, by name. Someone whose voiceprint an update made useless has none."""
    with _lock:
        try:
            return sorted(_read(), key=lambda p: p.name.casefold())
        except OSError:
            return []


def find(name: str, among: List[Person] | None = None) -> Person | None:
    key = " ".join(name.split()).casefold()
    return next((p for p in (people() if among is None else among) if p.name.casefold() == key), None)


def remember(name: str, voiceprint, new: bool = True) -> Person:
    """Add *voiceprint* to the person called *name*. *new*: they may be somebody not remembered yet."""
    name, v = " ".join(name.split()), _unit([float(x) for x in voiceprint])
    with _lock:
        everyone = _read()
        person = find(name, everyone)
        if not new and not (person and person.prints):         # forgotten meanwhile: stays forgotten
            raise VoiceError(f"{name} isn't remembered.")
        if person is None:
            person = Person(name)
            everyone.append(person)
        elif person.prints and alike(v, person) < STRANGER:
            raise VoiceError(f"This voice doesn't sound like the {person.name} you remembered, so nothing was "
                             "added. If it is somebody else, give them a fuller name.")
        same = [p for p in person.prints if _dot(p, v) > 0.98]          # the same recording again
        person.prints = ([p for p in person.prints if p not in same] + [[round(x, 5) for x in v]])[-KEEP:]
        _write(everyone)
        return person


def rename(person_id: str, name: str) -> bool:
    """False when the name is empty or belongs to somebody else."""
    name = " ".join(name.split())
    with _lock:
        everyone = _read()
        person = next((p for p in everyone if p.id == person_id), None)
        if person is None or not name or find(name, [p for p in everyone if p is not person]):
            return False
        person.name = name
        _write(everyone)
        return True


def forget(person_id: str) -> None:
    with _lock:
        left = [p for p in _read() if p.id != person_id]
        _write(left) if left else _erase()


def forget_all() -> None:
    with _lock:
        _erase()


def _erase() -> None:
    for file in (path(), path().with_name(path().name + ".tmp")):
        file.unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        path().parent.rmdir()


# --------------------------------------------------------------------------- #
# Telling whose voice it is
# --------------------------------------------------------------------------- #
def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False)) if len(a) == len(b) else 0.0


def _unit(v) -> List[float]:
    size = math.sqrt(sum(x * x for x in v))
    if not size or not math.isfinite(size):
        raise VoiceError("No voice could be heard there.")
    return [x / size for x in v]


def alike(voiceprint, person: Person) -> float:
    """From -1 to 1: how much *voiceprint* sounds like *person*, over all their recordings."""
    if not person.prints:
        return -1.0
    return _dot(voiceprint, _unit([sum(xs) for xs in zip(*person.prints, strict=False)]))


def match(voiceprints: Dict[int, list], known: List[Person]) -> Dict[int, str]:
    """Speaker number -> name, only where it is clear. Nobody is named twice."""
    claims = []
    for who, v in voiceprints.items():
        scores = sorted(((alike(v, p), p.name) for p in known if p.prints), reverse=True)
        if scores and scores[0][0] >= ALIKE and (len(scores) < 2 or scores[0][0] - scores[1][0] >= MARGIN):
            claims.append((scores[0][0], who, scores[0][1]))
    out: Dict[int, str] = {}
    for _score, who, name in sorted(claims, reverse=True):
        if name not in out.values():
            out[who] = name
    return out


def _windows(audio, spans, longest: float):
    """The speech in *spans*, joined and cut into windows; turns too short to say much are left out."""
    import numpy as np
    parts, left = [], int(longest * RATE)
    for start, end in sorted(spans, key=lambda s: s[0] - s[1]):          # the longest turns first
        part = audio[max(int(start * RATE), 0):int(end * RATE)][:left]
        if len(part) < RATE or left < RATE:
            break
        parts.append(part)
        left -= len(part)
    speech = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    size = int(WINDOW * RATE)
    return [speech[i:i + size] for i in range(0, max(len(speech) - size // 2, 1), size)], len(speech) / RATE


def _embed(windows, cancel=None) -> List[List[float]]:
    import numpy as np
    import sherpa_onnx
    model = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(
        model=str(speakers.models_dir() / speakers.EMBEDDING[1]), num_threads=core.auto_threads()))
    out = []
    for w in windows:
        if cancel is not None and cancel():
            raise core.StopTranscription
        stream = model.create_stream()
        stream.accept_waveform(RATE, np.asarray(w, dtype=np.float32))
        stream.input_finished()
        out.append(_unit(model.compute(stream)))
    return out


def voiceprint(audio, spans, need: float = SHORTEST, cancel=None) -> List[float] | None:
    """How the voice heard in *spans* (start, end) sounds; None with less than *need* seconds of it."""
    windows, seconds = _windows(audio, spans, LONGEST)
    if seconds < need:
        return None
    return _unit([sum(xs) for xs in zip(*_embed(windows, cancel), strict=True)])


def learn(media: Path, spans, name: str, new: bool = True) -> Person:
    """Remember the voice heard in *spans* of *media* as *name*. VoiceError says why not."""
    if not speakers.available():
        raise VoiceError("Remembering voices needs the speaker library, which isn't installed.")
    if not speakers.models_ready():
        speakers.ensure_models()
    found = voiceprint(core.decode_audio(media), spans, TO_REMEMBER)
    if found is None:
        raise VoiceError(f"{name} says too little in this recording to remember the voice: about "
                         f"{TO_REMEMBER:.0f} seconds of speech are needed.")
    return remember(name, found, new)


def alone(turns, who) -> list:
    """When voice *who* talks and nobody else does."""
    out = []
    others = [(s, e) for s, e, w in turns if w != who]
    for start, end, w in turns:
        if w != who:
            continue
        for s, e in others:
            if s < end and e > start:                       # keep the longer side of an interruption
                start, end = (start, s) if s - start >= end - e else (e, end)
        if end > start:
            out.append((start, end))
    return out


def recognise(audio, turns, segments, numbers, cancel=None) -> Dict[int, str]:
    """The names of the remembered people heard in a recording, by the speaker number of their lines."""
    known = [p for p in people() if p.prints]
    if not known:
        return {}
    voices: Dict[int, Counter] = {}
    for (start, end, _text), n in zip(segments, numbers, strict=True):
        if n and (who := speakers._voice(start, end, turns)) is not None:
            voices.setdefault(n, Counter())[who] += end - start
    prints = {}
    for n, heard in voices.items():
        v = voiceprint(audio, alone(turns, heard.most_common(1)[0][0]), cancel=cancel)
        if v is not None:
            prints[n] = v
    return match(prints, known)
