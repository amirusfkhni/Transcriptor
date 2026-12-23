"""Suggested corrections for the words Whisper wasn't sure of.

The assistant sees each doubtful word in its sentence, with the lines around it, and proposes what
was probably said. It can only touch the marked words, and only with something that is spelled
alike: a language model that may rewrite freely improves the prose and loses what was said.
Nothing is changed without someone accepting it.
"""

import difflib
import re
import unicodedata
from dataclasses import dataclass
from typing import Callable, List

from . import assistant as A
from . import editing

ALIKE = 0.5                      # how similar the letters must be (0 to 1)
BATCH = 8                        # doubtful places per question: small models lose track of more

RULES = (
    "A speech recogniser wrote the transcript below. The words in ⟦double brackets⟧ may be misheard. "
    "For each numbered place, decide from the context which word or name was really said. A misheard word "
    "sounds almost the same as the right one.\n"
    "Answer with one line per number, and nothing else:\n"
    "1: OK            (the word fits, or you are not certain)\n"
    "2: right words   (only what replaces the words in the brackets, in the same language)\n"
    "Most words are right: answer OK unless the word makes no sense there or a name is clearly misspelled. "
    "Never improve the style, the grammar or the punctuation, and never translate.")


@dataclass
class Suggestion:
    row: int                     # the line
    start: int                   # the characters it replaces
    end: int
    old: str
    new: str


def places(text: str, spans) -> List[tuple]:
    """The doubtful words of a line as (start, end), with neighbours joined and punctuation left out."""
    out: List[list] = []
    for a, b in spans:
        while a < b and not text[a].isalnum():
            a += 1
        while b > a and not text[b - 1].isalnum():
            b -= 1
        if a >= b:
            continue
        if out and not text[out[-1][1]:a].strip():
            out[-1][1] = b
        else:
            out.append([a, b])
    return [tuple(p) for p in out]


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in text if c.isalnum())


def _accept(old: str, new: str) -> bool:
    a, b = _plain(old), _plain(new)
    if not a or not b or old == new:
        return False
    if a == b:                                          # only capitals, accents or spaces: a name, perhaps
        return old.casefold() != new.casefold() or new[0].isupper() and old[0].islower()
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= ALIKE


def _read(reply: str) -> dict:
    found = {}
    for line in reply.splitlines():
        m = re.match(r"\W*(\d+)\s*[:.)]\s*(.+?)\s*$", line)
        if m:
            text = re.sub(r"\s*\((?:the|only|or|not|because|sounds)\b.*\)$", "", m.group(2))
            text = text.split("->")[-1].split("→")[-1].strip(" ⟦⟧\"“”*`.")
            found.setdefault(int(m.group(1)), text)
    return found


def suggest(writer, lines: List[str], doubtful: List[list], names: str = "",
            progress: Callable[[int, int], None] | None = None, cancel=None) -> List[Suggestion]:
    """*lines*: the transcript. *doubtful*: per line, the character ranges Whisper wasn't sure of."""
    todo = [(row, a, b) for row, spans in enumerate(doubtful) for a, b in places(lines[row], spans)]
    out: List[Suggestion] = []
    for at in range(0, len(todo), BATCH):
        if cancel is not None and cancel.is_set():
            raise A.Cancelled
        if progress:
            progress(at, len(todo))
        batch = todo[at:at + BATCH]
        rows = {r for row, *_ in batch for r in (row - 1, row, row + 1) if 0 <= r < len(lines)}
        text, last = [], None
        for r in sorted(rows):
            line = lines[r]
            for n, (row, a, b) in reversed(list(enumerate(batch, 1))):
                if row == r:
                    line = f"{line[:a]}⟦{n}: {line[a:b]}⟧{line[b:]}"
            if last is not None and r > last + 1:
                text.append("…")
            text.append(line)
            last = r
        system = RULES + (f"\nNames and terms that may come up: {names}" if names.strip() else "")
        reply = _read(writer.chat(system, [{"role": "user", "content": "\n".join(text)}], None, cancel, 400))
        for n, (row, a, b) in enumerate(batch, 1):
            new, old = reply.get(n, ""), lines[row][a:b]
            if new and new.casefold().strip(".") not in ("ok", "okay") and _accept(old, new):
                out.append(Suggestion(row, a, b, old, new))
    if progress:
        progress(len(todo), len(todo))
    return out


def apply(text: str, chosen: List[Suggestion]) -> str:
    """One line with its accepted suggestions."""
    for s in sorted(chosen, key=lambda s: s.start, reverse=True):
        if text[s.start:s.end] == s.old:
            text = text[:s.start] + s.new + text[s.end:]
    return text


def doubtful_words(text: str, words) -> List[tuple]:
    """Character ranges of the words of a line that Whisper wasn't sure of."""
    out, at = [], 0
    bad = set(editing.unsure_words(words))
    for i, w in enumerate(words or ()):
        token = w[2].strip()
        found = text.find(token, at) if token else -1
        if found < 0:
            continue
        at = found + len(token)
        if i in bad:
            out.append((found, at))
    return out
