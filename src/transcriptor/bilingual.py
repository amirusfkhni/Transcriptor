"""A transcript and its translation together: subtitles with both languages, or a document to read side by side."""

import math
import textwrap
from typing import List

from . import core

ROOM = core.SUB_LINE * core.SUB_LINES                # characters of one language on screen at once


def _shares(text: str, n: int) -> List[str]:
    """*text* in *n* parts of about the same length, cut between words (between letters where a language
    has no spaces)."""
    if n < 2:
        return [text]
    words = text.split()
    glue = " " if len(words) >= n else ""
    pieces = words if glue else list(text)
    out, total, used, i = [], sum(map(len, pieces)), 0, 0
    for part in range(1, n + 1):
        take = []
        while i < len(pieces) and (part == n or not take or used + len(pieces[i]) / 2 <= total * part / n):
            if part < n and len(pieces) - i <= n - part and take:      # leave a word for every part to come
                break
            take.append(pieces[i])
            used += len(pieces[i])
            i += 1
        out.append(glue.join(take))
    return out


def cues(units, lines) -> list:
    """[(start, end, original, translation)]: long sentences are divided, both languages at the same moments."""
    out = []
    for (start, end, said), line in zip(units, lines, strict=False):
        said, line = " ".join(said.split()), " ".join(line.split())
        n = max(1, math.ceil(max(core._width(said), core._width(line)) / ROOM))
        step = (end - start) / n
        for k, (a, b) in enumerate(zip(_shares(said, n), _shares(line, n), strict=True)):
            if a or b:
                out.append((start + k * step, start + (k + 1) * step, a, b))
    return out


def subtitles(units, lines, vtt: bool = False) -> str:
    dot, blocks = "." if vtt else ",", []

    def clock(t):
        ms = round(max(t, 0) * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}{dot}{ms % 1000:03}"

    def wrapped(text):
        return textwrap.wrap(text, core.SUB_LINE // (2 if core._width(text) > len(text) * 1.5 else 1))
    for i, (start, end, a, b) in enumerate(cues(units, lines), 1):
        blocks.append("\n".join([str(i), f"{clock(start)} --> {clock(end)}", *wrapped(a), *wrapped(b)]))
    return ("WEBVTT\n\n" if vtt else "") + "\n\n".join(blocks) + "\n"


def paragraphs(units, lines) -> List[str]:
    """Each paragraph, then its translation."""
    out, said, line, last = [], [], [], None
    for (start, end, text), other in zip(units, lines, strict=False):
        if said and (start - last > 1.4 or sum(map(len, said)) > 400):
            out += [" ".join(said), " ".join(line)]
            said, line = [], []
        said.append(text.strip())
        line.append(other.strip())
        last = end
    return out + ([" ".join(said), " ".join(line)] if said else [])
