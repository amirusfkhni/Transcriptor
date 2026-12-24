"""Search that finds a word however it is written: capitals, accents (café, cafe), the Arabic and the
Persian ي/ی and ك/ک, the half-space, vowel marks, and digits of any script."""

import re
import unicodedata

_SAME = {"ي": "ی", "ى": "ی", "ئ": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه", "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ؤ": "و",
         "’": "'", "‘": "'", "ʼ": "'", "“": '"', "”": '"', "\u00a0": " ", "ı": "i"}
_NOTHING = re.compile("[\u00ad\u0300-\u036f\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7\u0610-\u061a\u0640"
                      "\u064b-\u065f\u0670\u06d6-\u06ed\u200b-\u200f\u2060\ufeff]")


def _make(c: str) -> str:
    if c in _SAME:
        return _SAME[c]
    digit = unicodedata.digit(c, None)
    if digit is not None:
        return str(digit)
    if c < "\u2000" or "\ufb00" <= c <= "\ufdff" or "\ufe70" <= c <= "\uffef":     # (not Korean or Japanese syllables)
        c = "".join(_SAME.get(p, p) for p in unicodedata.normalize("NFKD", c))
    return _NOTHING.sub("", c.casefold())


class _Table(dict):
    """For str.translate: works each letter out once."""

    def __missing__(self, code: int) -> str:
        made = self[code] = _make(chr(code))
        return made


_table = _Table()


def _char(c: str) -> str:
    return _table[ord(c)]


def fold(text: str) -> str:
    """*text* with every way of writing a letter made the same."""
    return text.lower() if text.isascii() else text.translate(_table)


def spans(text: str, query: str, whole_words: bool = False) -> list:
    """Where *query* is in *text*: [(start, end)], in the text as it is written."""
    wanted = fold(query)
    if not wanted.strip():
        return []
    folded = fold(text)
    if wanted not in folded:                          # nearly always: quick
        return []
    if text.isascii():
        where = range(len(text) + 1)
    else:
        where = [i for i, c in enumerate(text) for _ in _char(c)] + [len(text)]
    out, i = [], folded.find(wanted)
    while i >= 0:
        a, b = where[i], where[i + len(wanted) - 1] + 1
        while b < len(text) and not _char(text[b]):    # the accents and marks that belong to the last letter
            b += 1
        inside = (a and (text[a - 1].isalnum() or text[a - 1] == "_"), b < len(text) and (text[b].isalnum() or text[b] == "_"))
        if not (whole_words and any(inside)) and (not out or a >= out[-1][1]):
            out.append((a, b))
        i = folded.find(wanted, i + len(wanted))
    return out
