"""
Two models for one transcript, with fewer mistakes than either makes alone.

A Whisper model and Telegram's (telegram.py) are built and trained differently, so they often make
different mistakes. Where they differ, the one that is better in that language is believed, and the words are
marked as worth a look, with the other version kept beside them.

Pair is used like core.Engine. Whisper's lines lead: they give the times and the punctuation, and arrive
one after the other as always; Telegram's words for the same stretch are heard just before each.
"""

import re
import unicodedata
from dataclasses import replace
from types import SimpleNamespace

from . import core, telegram
from .matching import fold

STRETCH = 45.0              # seconds of lines compared together, so that a word at a line's edge finds its twin
APART = 1.5                 # seconds between two words that can't be the same one
MISSED = 4                  # words in a row that only Telegram's heard: Whisper skipped them, for Telegram's makes nothing up
AGREED, DOUBTED = 0.99, 0.3 # how sure a word is when both heard it, and when they didn't (see editing.UNSURE)
INDIC = re.compile("[\u0900-\u0dff]")

# Turbo made fewer mistakes than Telegram's, or about as many (id, ro, uk, vi), in short recordings of these.
# Not compared, but Whisper is known to be good at them: those of the last line. In all others, Telegram's leads.
_LARGE = {"en", "de", "fr", "es", "ru", "pt", "tr", "pl", "nl", "sv", "ja", "id", "ro", "uk", "vi",
          "it", "cs", "sk", "el", "hu", "fi", "no", "nn", "bg", "hr", "zh"}
WHISPER_LEADS = {"turbo": _LARGE, "large": _LARGE, "medium": _LARGE, "small": {"en"},
                 "ja-kotoba": {"ja"}, "he-ivrit": {"he"}, "sv-kb": {"sv"}}


def plain(word: str) -> str:
    """*word* without capitals, punctuation and ways of writing the same letter."""
    if INDIC.search(word):                                     # there the marks on a letter are its vowel
        return "".join(c for c in unicodedata.normalize("NFC", word) if unicodedata.category(c)[0] in "LMN")
    return re.sub(r"[\W_]", "", fold(word))


def align(a: list, b: list) -> list:
    """Two lists of timed words as [(words of a, words of b, the same?)], in order."""
    x, y = [plain(w.word) for w in a], [plain(w.word) for w in b]
    n, m = len(a), len(b)
    cost = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        cost[i][0] = i
    for j in range(1, m + 1):
        cost[0][j] = j
    for i in range(1, n + 1):
        row, above, word, at = cost[i], cost[i - 1], x[i - 1], a[i - 1]
        for j in range(1, m + 1):
            change = above[j - 1] + _unlike(word, y[j - 1], at, b[j - 1])
            row[j] = min(change, above[j] + 1, row[j - 1] + 1)
    runs, i, j = [], n, m
    while i or j:
        if i and j and cost[i][j] == cost[i - 1][j - 1] + _unlike(x[i - 1], y[j - 1], a[i - 1], b[j - 1]):
            i, j = i - 1, j - 1
            runs.append(([a[i]], [b[j]], x[i] == y[j]))
        elif i and cost[i][j] == cost[i - 1][j] + 1:
            i -= 1
            runs.append(([a[i]], [], not x[i]))
        else:
            j -= 1
            runs.append(([], [b[j]], not y[j]))
    joined = []
    for left, right, same in reversed(runs):
        if joined and not same and not joined[-1][2]:
            joined[-1] = (joined[-1][0] + left, joined[-1][1] + right, False)
        else:
            joined.append((left, right, same))
    return [(left, right, same or _one_word_or_two(left, right)) for left, right, same in joined]


def _one_word_or_two(left: list, right: list) -> bool:
    """"ice cream" and "icecream" are the same."""
    return len(left) != len(right) and bool(left and right) and abs(left[0].start - right[0].start) <= APART \
        and "".join(plain(w.word) for w in left) == "".join(plain(w.word) for w in right)


def _unlike(x: str, y: str, a, b) -> float:
    if abs(a.start - b.start) > APART and min(abs(a.end - b.start), abs(b.end - a.start)) > APART:
        return 9.0
    if x == y:
        return 0.0
    return 1.0 if x and y and (x[0] == y[0] or x[-1] == y[-1]) else 1.2


def leader(model: str, language: str | None) -> str:
    """Which model to believe where the two differ, "whisper" or "telegram": the one that made fewer
    mistakes in *language* when they were compared. (Finer rules, from how sure each is of a word to
    asking either again, were tried on the same recordings, and none did better.)"""
    return "whisper" if language in WHISPER_LEADS.get(model, ()) else "telegram"


def combine(whisper: list, tele: list, lead: str = "whisper") -> tuple:
    """The two models' timed words as one list, and how many stretches they differed in. A word keeps
    which of Whisper's lines it belongs to in *line*, if the words given have one."""
    runs, out, differences = align(whisper, tele), [], 0
    for k, (left, right, same) in enumerate(runs):
        if same:
            if left and right and lead == "telegram":          # spelled as the better one spells
                out += [_word(w, AGREED, line=getattr(left[min(n, len(left) - 1)], "line", 0))
                        for n, w in enumerate(right)]
                _dress(out[-len(right):], left)
            else:
                out += [_word(w, AGREED if right else w.probability) for w in left]
            continue
        differences += 1
        theirs = lead == "telegram" or (not left and len(right) >= MISSED)
        chosen, other = (right, left) if theirs else (left, right)
        heard = "".join(w.word for w in other)
        if not chosen:                                         # left out, but to be seen at the word before
            if out and out[-1].other is None:
                out[-1].probability, out[-1].other = DOUBTED, (1, (out[-1].word + heard).strip())
            continue
        after = next((w for run in runs[k + 1:] for w in run[0]), None)
        for n, w in enumerate(chosen):
            near = left or (out[-1:] if out else [after] if after else [])
            out.append(_word(w, DOUBTED, (len(chosen), heard.strip()) if not n and heard.strip() else None,
                             getattr(near[min(n, len(near) - 1)], "line", 0) if near else 0))
        if theirs and left:                                    # the sentence goes on as Whisper wrote it
            _dress(out[-len(right):], left)
    return out, differences


def _word(w, probability, other=None, line=None):
    return SimpleNamespace(start=w.start, end=w.end, word=w.word, probability=probability, other=other,
                           line=getattr(w, "line", 0) if line is None else line)


def _ending(word: str) -> tuple:
    """*word* without the punctuation after it, and that punctuation."""
    n = len(word)
    while n and unicodedata.category(word[n - 1])[0] == "P":
        n -= 1
    return word[:n], word[n:]


def _dress(new: list, old: list) -> None:
    """Gives *new* words the punctuation after, and the capital at the start, that *old* had."""
    new[-1].word = _ending(new[-1].word)[0] + _ending(old[-1].word)[1]
    first, was = new[0].word.lstrip(), old[0].word.strip()
    if first[:1].isalpha() and was[:1].isalpha() and was[:1].isupper() and first[:1].islower():
        new[0].word = new[0].word.replace(first[0], first[0].upper(), 1)


class Pair:
    """core.Engine and Telegram's model, used as one engine."""

    def __init__(self, engine):
        self.engine, self.second, self.differences, self.lead = engine, None, 0, "whisper"

    def __getattr__(self, name):                               # device, damage, last_audio, on_gpu, use_cpu...
        return getattr(self.__dict__["engine"], name)

    @property
    def stopped(self):
        return self.engine.stopped

    @stopped.setter
    def stopped(self, asked):
        self.engine.stopped = asked

    @property
    def last_audio(self):
        return self.engine.last_audio

    @last_audio.setter
    def last_audio(self, audio):
        self.engine.last_audio = audio

    def load(self, name, language=None, **options):
        fetching = {k: options[k] for k in ("progress", "cancel", "on_retry", "on_check") if k in options}
        if self.second is None:
            self.second = telegram.Model(options.get("models_dir"), options.get("threads", 0), **fetching)
        self.second.fetching = fetching
        self.second.fetch(language)                            # the small one first
        self.engine.load(name, **options)

    def unload(self):
        self.close()
        self.engine.unload()

    def close(self):
        if self.second is not None:
            self.second.close()
            self.second = None

    def transcribe(self, media, language, vad, start=0.0, **options):
        self.differences = 0
        segments, info = self.engine.transcribe(media, language, vad, start=start, **{**options, "words": True})
        if info.language not in telegram.PACK_OF:
            return segments, info
        self.second.fetch(info.language)
        self.lead = leader(self.engine.loaded_model, info.language)
        return self._lines(segments, self._second(start, info.language, options), info.duration), info

    def _second(self, start, language, options):
        """Telegram's words, a piece at a time, so that they are only heard as Whisper gets there."""
        audio = self.engine.last_audio
        for a, b in core.split_points(audio):
            if b / core.SAMPLE_RATE <= start + 0.05:
                continue
            a = max(a, int(start * core.SAMPLE_RATE))
            found, _ = self.second.transcribe(audio[a:b], language=language, beam_size=options.get("beam_size", 5),
                                              hotwords=options.get("prompt"))
            for line in found:
                for w in line.words:
                    yield replace(w, start=w.start + a / core.SAMPLE_RATE, end=w.end + a / core.SAMPLE_RATE)

    def _lines(self, segments, second, duration):
        waiting, ahead, more = [], [], True                   # Whisper's lines; Telegram's words not used yet

        def settle(lines, until):
            nonlocal ahead, more
            while more and (not ahead or ahead[-1].start < until):
                word = next(second, None)
                more = word is not None
                if more:
                    ahead.append(word)
            now, ahead = [w for w in ahead if (w.start + w.end) / 2 < until], \
                [w for w in ahead if (w.start + w.end) / 2 >= until]
            return self._join(lines, now)
        for seg in segments:
            if waiting and seg.start - waiting[0].start > STRETCH and seg.start - waiting[-1].end > 0.3:
                yield from settle(waiting, (waiting[-1].end + seg.start) / 2)
                waiting = []
            waiting.append(seg)
        yield from settle(waiting, duration + 60)

    def _join(self, lines, theirs):
        """Whisper's *lines* and Telegram's words for the same time, as lines."""
        ours = [SimpleNamespace(start=w.start, end=w.end, word=w.word, probability=w.probability, line=n)
                for n, s in enumerate(lines) for w in s.words or ()]
        if not theirs or (lines and not ours):
            return lines
        words, differences = combine(ours, theirs, self.lead)
        self.differences += differences
        out = []
        for n in range(max(len(lines), 1)):
            mine = [w for w in words if w.line == n]
            if not mine:
                continue
            text = "".join(w.word for w in mine)
            s = lines[n] if lines else SimpleNamespace(no_speech_prob=0.0, avg_logprob=0.0)
            out.append(SimpleNamespace(start=mine[0].start, end=mine[-1].end, text=text, words=mine,
                                       no_speech_prob=s.no_speech_prob, avg_logprob=s.avg_logprob))
        return out
