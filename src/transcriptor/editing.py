"""Editing a finished transcript: filler words, find and replace, splitting lines, keeping word
timings in step with corrections, a subtitle check, and audio clips. No interface code here."""

import bisect
import re
from pathlib import Path
from typing import List, Tuple

from . import core, matching

UNSURE = 0.5                    # a word Whisper was less sure of than this is highlighted

# Sounds that carry no meaning, per language. Only clear hesitations: words that are sometimes
# fillers and sometimes not ("like", "so", "well") are left alone.
FILLERS = {
    "en": ["um", "umm", "uh", "uhh", "uhm", "erm", "er", "ah", "hmm", "mm", "mhm"],
    "fr": ["euh", "heu", "hum", "bah"],
    "de": ["äh", "ähm", "öh", "öhm", "hm", "hmm"],
    "es": ["eh", "ehm", "em", "mmm", "este…"],
    "it": ["ehm", "eh", "uhm", "mmm"],
    "pt": ["ãh", "hã", "hum", "éé"],
    "nl": ["eh", "ehm", "uh", "uhm"],
    "fa": ["اِم", "اوم", "ام‌م"],
    "ar": ["اممم", "إمم"],
    "tr": ["ıı", "ııı", "eee", "hımm"],
    "ru": ["э", "ээ", "эм", "мм"],
}


def _filler_pattern(language: str | None):
    words = FILLERS.get(language or "", []) + ([] if language == "en" else FILLERS["en"][:6])
    if not words:
        return None
    alt = "|".join(re.escape(w) for w in sorted(set(words), key=len, reverse=True))
    # the filler, the comma or dash that usually follows it, and the space before
    return re.compile(rf"(?<!\w)(?:{alt})(?!\w)[,，、…-]*\s*", re.IGNORECASE)


def remove_fillers(text: str, language: str | None) -> Tuple[str, int]:
    """*text* without hesitations such as "um" and "uh": (new text, how many went)."""
    pattern = _filler_pattern(language)
    if pattern is None:
        return text, 0
    new, count = pattern.subn("", text)
    if not count:
        return text, 0
    new = re.sub(r"\s+([,.!?;:])", r"\1", new)
    new = re.sub(r"^[,;:\s]+", "", " ".join(new.split()))
    if new and text[:1].isupper() and new[:1].islower():
        new = new[:1].upper() + new[1:]                   # the sentence started with the filler
    return new, count


def replace(text: str, query: str, new: str, match_case: bool = False, whole_words: bool = False) -> Tuple[str, int]:
    if not query:
        return text, 0
    if not match_case:                                  # what Find shows is what is replaced
        found = matching.spans(text, query, whole_words)
        for a, b in reversed(found):
            text = text[:a] + new + text[b:]
        return text, len(found)
    pattern = re.escape(query)
    if whole_words:
        pattern = rf"(?<!\w){pattern}(?!\w)"
    return re.subn(pattern, lambda _m: new, text)


def _norm(word: str) -> str:
    return re.sub(r"[^\w]", "", word.casefold())


def realign(text: str, words):
    """Keep the word timings that still match a corrected line, in order (ignoring case and
    punctuation). Returns None when a word of the text has no timing (it was changed): the
    line's time is then shared out by length."""
    if not words:
        return None
    kept, i = [], 0
    for token in text.split():
        key = _norm(token)
        while i < len(words) and _norm(words[i][2]) != key:
            i += 1
        if i == len(words):
            return None
        kept.append((words[i][0], words[i][1], " " + token) + tuple(words[i][3:]))
        i += 1
    return kept or None


def place_words(text: str, words) -> list:
    """Where each timed word is in *text*: (first char, end char, word). Empty when the text no longer
    matches its timings (it was corrected)."""
    placed, pos = [], 0
    for w in words or ():
        word = w[2].strip()
        if word:
            i = text.find(word, pos)
            if i < 0:
                return []
            pos = i + len(word)
            placed.append((i, pos, w))
    return placed


def split_words(words, at: float):
    """The timed words before and after *at* seconds."""
    if not words:
        return None, None
    before = [w for w in words if w[0] < at - 1e-3]
    after = [w for w in words if w[0] >= at - 1e-3]
    return before or None, after or None


def unsure_words(words) -> List[int]:
    """Which of the timed words Whisper was unsure of."""
    return [i for i, w in enumerate(words or ()) if len(w) > 3 and w[3] < UNSURE]


def second_hearing(text: str, words, char: int):
    """How the second model heard the words around character *char* of a line, where the two differed:
    (first char, end char, its text), or None."""
    placed = place_words(text, words)
    for i, (a, _b, w) in enumerate(placed):
        if len(w) > 4:
            count, other = w[4]
            end = placed[min(i + max(count, 1), len(placed)) - 1][1]
            if a <= char <= end:
                return a, end, other
    return None


def use_second(text: str, words, char: int):
    """The line with the second model's words there instead: (text, words), or None. What stood there
    before can be chosen again."""
    found = second_hearing(text, words, char)
    if found is None:
        return None
    a, b, other = found
    placed = place_words(text, words)
    first = next(i for i, p in enumerate(placed) if p[0] == a)
    last = next(i for i, p in enumerate(placed) if p[1] == b)
    start, end = placed[first][2][0], placed[last][2][1]
    new, before = other.split(), text[a:b]
    step = (end - start) / max(len(new), 1)
    made = [(start + k * step, start + (k + 1) * step, " " + t, 1.0) + (((len(new), before),) if not k else ())
            for k, t in enumerate(new)]
    kept = [w for *_, w in placed]
    line = " ".join((text[:a].rstrip() + " " + other + " " + text[b:].lstrip()).split())
    return line, kept[:first] + made + kept[last + 1:]


# --------------------------------------------------------------------------- #
# Pauses
# --------------------------------------------------------------------------- #
def pause_mark(seconds: float) -> str:
    """How transcription conventions write a pause: (.) under a second, else (2 s)."""
    return "(.)" if seconds < 1 else f"({int(seconds + 0.5)} s)"


def mark_pauses(segments, words=None, shortest: float = 0.5) -> list:
    """The lines with every pause of at least *shortest* seconds written in: between words where they
    are timed, and at the end of the line before a pause between lines."""
    if not segments or any(s < 0 for s, _e, _t in segments):
        return list(segments)
    shortest = max(shortest, 0.05) - 1e-3
    texts, begins, ends = [], [], []
    for i, (start, end, text) in enumerate(segments):
        placed = place_words(text, words[i] if words and i < len(words) else None)
        covers = placed and not re.search(r"\w", text[:placed[0][0]] + text[placed[-1][1]:])
        begins.append(placed[0][2][0] if covers else start)
        ends.append(placed[-1][2][1] if covers else end)
        joined, tight = [], core._unspaced(text)              # Chinese and Japanese have no spaces
        at = 0
        for (_a, _b, before), (a, _b2, word) in zip(placed, placed[1:], strict=False):
            gap = word[0] - before[1]
            if gap >= shortest and (tight or text[a - 1:a].isspace()):
                joined += [text[at:a].rstrip(), pause_mark(gap)]
                at = a
        texts.append(" ".join([*joined, text[at:]]))
    for i in range(len(texts) - 1):
        gap = begins[i + 1] - ends[i]
        if gap >= shortest:
            texts[i] += " " + pause_mark(gap)
    return [(s, e, t) for (s, e, _t), t in zip(segments, texts, strict=True)]


# --------------------------------------------------------------------------- #
# Marked moments and highlights: {"at": seconds, "note": text}, and for highlights also "label" and
# "end" (seconds). They live in the transcript's "moments", and the colours in its "labels".
# --------------------------------------------------------------------------- #
LABEL_KEYS = ("yellow", "green", "blue", "purple", "pink", "orange")


def marks_of(meta) -> list:
    """The marks of a transcript in order, whichever version of the app wrote them."""
    out, found = [], (meta or {}).get("moments")
    for x in found if isinstance(found, list) else ():
        if not isinstance(x, dict) or isinstance(x.get("at"), bool) or not isinstance(x.get("at"), (int, float)):
            continue
        m = dict(x, note=str(x.get("note") or ""))
        label = " ".join(str(m.pop("label", None) or "").split())
        if label:
            m["label"] = label
        if not isinstance(m.get("end", 0), (int, float)):
            del m["end"]
        out.append(m)
    return sorted(out, key=lambda m: m["at"])


def labels_of(meta) -> dict:
    """The labels a transcript uses and their colours: {"Theme A": "yellow"}."""
    chosen = (meta or {}).get("labels")
    chosen = chosen if isinstance(chosen, dict) else {}
    out = {}
    for m in marks_of(meta):
        name = m.get("label")
        if name and name not in out:
            out[name] = chosen[name] if chosen.get(name) in LABEL_KEYS else next_color(out)
    return out


def next_color(labels: dict) -> str:
    """The colour used least so far."""
    used = list(labels.values())
    return min(LABEL_KEYS, key=used.count)


def marked_lines(mark: dict, starts: list) -> range:
    """The lines a mark is about: the one being said then, or all those a highlight covers."""
    if not starts:
        return range(0)
    first = max(bisect.bisect_right(starts, mark["at"] + 1e-3) - 1, 0)
    return range(first, max(bisect.bisect_left(starts, mark.get("end", 0) - 1e-3), first + 1))


# --------------------------------------------------------------------------- #
# Subtitle check
# --------------------------------------------------------------------------- #
MAX_CPS = 20                    # characters per second most people can read comfortably
MIN_SECONDS = 0.8
MAX_SECONDS = 7.0
MIN_GAP = 0.08                  # cues closer than this flicker


def check_subtitles(segments, words=None, speakers=None, names=None) -> List[Tuple[float, float, str, str]]:
    """Problems in the subtitles this transcript makes: (start, end, kind, explanation)."""
    cues = core.subtitle_cues(segments, words)
    issues = []
    for i, (start, end, text) in enumerate(cues):
        dur = end - start
        plain = text.replace("\n", " ")
        cps = len(plain) / dur if dur > 0 else 99
        if cps > MAX_CPS:
            issues.append((start, end, "fast", f"Too fast to read: {cps:.0f} characters a second "
                                               f"(comfortable is up to {MAX_CPS}). “{plain[:60]}”"))
        if dur < MIN_SECONDS:
            issues.append((start, end, "short", f"On screen only {dur:.1f} s. “{plain[:60]}”"))
        if dur > MAX_SECONDS:
            issues.append((start, end, "long", f"On screen for {dur:.0f} s; consider splitting the line. "
                                               f"“{plain[:60]}”"))
        if i and start < cues[i - 1][1] - 1e-3:
            issues.append((start, end, "overlap", "Overlaps the subtitle before it."))
        elif i and start - cues[i - 1][1] < MIN_GAP and start > cues[i - 1][1]:
            issues.append((start, end, "gap", "Follows the one before too closely; it may flicker."))
    return issues


# --------------------------------------------------------------------------- #
# Audio clips
# --------------------------------------------------------------------------- #
CLIP_FORMATS = {".wav": ("pcm_s16le", "wav"), ".m4a": ("aac", "ipod"), ".mp3": ("libmp3lame", "mp3")}


def export_clip(media: Path, start: float, end: float, out: Path) -> Path:
    """Cut *start*..*end* seconds of *media*'s audio into *out* (.wav, .m4a or .mp3), keeping the
    original quality."""
    import av
    import numpy as np

    codec, container = CLIP_FORMATS.get(out.suffix.lower(), CLIP_FORMATS[".wav"])
    start, end = max(0.0, start), max(start + 0.05, end)
    tmp = out.with_name(out.name + ".tmp")
    with av.open(str(media)) as src:
        stream = src.streams.audio[0]
        rate = stream.rate or stream.codec_context.sample_rate or 44100
        layout = "stereo" if (stream.channels or 1) >= 2 else "mono"
        src.seek(int(max(0.0, start - 1.0) / stream.time_base), stream=stream)
        resampler = av.AudioResampler(format="s16", layout=layout, rate=rate)
        chunks = []
        for frame in src.decode(stream):
            if frame.pts is None:
                continue
            t0 = float(frame.pts * stream.time_base)
            if t0 > end:
                break
            for f in resampler.resample(frame):
                data = f.to_ndarray().reshape(-1, 2 if layout == "stereo" else 1)
                f_start = float(f.pts * f.time_base) if f.pts is not None else t0
                a = int(max(0.0, start - f_start) * rate)
                b = int(max(0.0, end - f_start) * rate)
                if b > 0 and a < len(data):
                    chunks.append(data[a:min(b, len(data))])
    if not chunks:
        raise ValueError("That part of the recording has no sound to cut.")
    pcm = np.concatenate(chunks)
    channels = pcm.shape[1]
    try:
        with av.open(str(tmp), "w", format=container) as dst:
            st = dst.add_stream(codec, rate=rate, layout=layout)
            st.codec_context.format = "s16" if codec == "pcm_s16le" else st.codec_context.format
            size = st.codec_context.frame_size or 4096          # AAC and MP3 take fixed-size frames
            resample = av.AudioResampler(format=st.codec_context.format.name, layout=layout, rate=rate)
            for i in range(0, len(pcm), size):
                block = np.ascontiguousarray(pcm[i:i + size].reshape(1, -1))
                frame = av.AudioFrame.from_ndarray(block, format="s16", layout=layout)
                frame.sample_rate, frame.pts = rate, i
                for f in resample.resample(frame):
                    for packet in st.encode(f):
                        dst.mux(packet)
            for f in resample.resample(None):
                for packet in st.encode(f):
                    dst.mux(packet)
            for packet in st.encode(None):
                dst.mux(packet)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    del channels
    return out
