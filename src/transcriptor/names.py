"""Hiding names in a copy of a transcript: suggests what may identify someone, and replaces it the same
way everywhere. All of it happens on this computer, without a model: capital letters, the speakers'
names, and the shapes of email addresses and phone numbers. No interface code here."""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from . import core, editing

PERSON, PLACE, ORGANISATION, EMAIL, PHONE, ACCOUNT = "person", "place", "organisation", "email", "phone", "account"
FIXED = {PLACE: "[place]", ORGANISATION: "[organisation]", EMAIL: "[email]", PHONE: "[phone number]", ACCOUNT: "[account]"}
# Written without capital letters: only speakers, emails and numbers can be suggested.
NO_CAPITALS = frozenset("ar fa he ur ps yi sd ja zh yue ko th hi bn ta te ml kn mr gu pa ne si my km lo ka am".split())

_CONNECT = frozenset("de di del della dello dei da do dos du van von der den la le al el bin ibn y".split())
_TOKEN = re.compile(r"[^\W\d_]+(?:[-’'.][^\W\d_]+)*[’']?")
_PLAIN = re.compile(r"\w+")
_EMAIL = re.compile(r"(?<![\w.])[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?<![\w.])[\w.]+ at [\w-]+(?: dot [a-z]{2,})+", re.I)
_PHONE = re.compile(r"(?<![\w.,:/-])\+?\(?\d[\d ().-]{6,20}\d(?!\w)")
_ACCOUNT = re.compile(r"(?<![\w.@])@\w[\w.]*\w")
_YEARS = re.compile(r"(?:1[89]|20)\d\d\D+(?:1[89]|20)\d\d|\d{1,3}(?:[ .]\d{3})+|\d{1,2}[.-]\d{1,2}[.-]\d{4}|\d{4}-\d\d-\d\d")
_STARTS = re.compile(r"(?:^|[.!?…:;¿¡\"“«„(\[–—-])\s*$")
_ROLE = re.compile(r"(?:you|others|speaker|interviewer|interviewee|moderator|participant|respondent|facilitator|host|guest"
                   r"|researcher|teacher|student|lecturer|professor|intervistatore|intervistat[oa]|docente|studente"
                   r"|entrevistador[a]?|entrevistad[oa]|intervieweur|interviewte)(?:\s*\d+)?", re.I)
_TITLES = frozenset("mr mrs ms miss dr prof professor doctor sir madam signor signora signore dott dottor dottoressa"
                    " st herr frau monsieur madame señor señora".split())
# Capitalised, but never someone's name (or too often something else).
_NOT_NAMES = _TITLES - {"st"} | frozenset(
    "i i'm i'll i've i'd ok okay god internet pdf usb tv christmas easter monday tuesday wednesday thursday friday"
    " saturday sunday january february march april may june july august september october november december".split())
_STARTERS = frozenset(
    "the a an and but or so because if when while then there here this that these those it he she we you they my your"
    " his her our their its what which who why how where well yes yeah no not oh ah um uh right now also just maybe"
    " actually basically sometimes however although though after before since until as at in on for from with to of by"
    " do does did is are was were have has had can could would should will let let's thank thanks please hello hi good"
    " great sure exactly like really some many most every all any both one two three first second another other people"
    " everyone everybody nobody something nothing anyway and-so once even still only more very it's that's there's he's"
    " she's we're they're you're don't didn't i'm we've you've they've what's who's how's welcome sorry absolutely"
    " perhaps today yesterday tomorrow next last again look see think know go come take give say".split())
_PLACE_AFTER = {"in", "near", "en", "nach", "w", "v", "в"}
_DETERMINERS = frozenset("der die das den dem des ein eine einen einem einer eines kein keine keinen mein meine meinen"
                         " sein seine ihre unser unsere diese dieser dieses diesen im am zum zur vom beim ins".split())
_ATTACHED = "وفبلكשהבלכמו"                              # Arabic and Hebrew: "and", "in", "to"… joined to the word
_WIDE = core._WIDE


@dataclass
class Candidate:
    """Something in the transcript that may identify someone."""
    text: str
    kind: str = PERSON
    count: int = 0
    ticked: bool = True
    person: str = ""                     # whose name this is part of: they get the same replacement
    example: int = -1                    # a line it is in


def normal(text: str) -> str:
    """One way of writing accents and apostrophes, so a name typed on a Mac finds the same name."""
    return " ".join(unicodedata.normalize("NFC", text).replace("’", "'").split())


def _key(text: str) -> str:
    return normal(text).casefold()


def _bare(token: str) -> tuple:
    """*token* without its possessive or a small word joined to it: (from, to) in the token."""
    a, b = 0, len(token)
    if m := re.match(r"[^\W\d_A-Z]{1,6}['’](?=\w)", token):      # d'Anna, dell'Arno
        a = m.end()
    if m := re.search(r"['’]s?$", token[a:], re.I):               # Maria's
        b = a + m.start()
    return a, b


def _words(text: str) -> list:
    return _PLAIN.findall(_EMAIL.sub(" ", text) if "@" in text else text)


def _phrases(text: str):
    """Runs of capitalised words: ([(start, end, bare word)], is it where a sentence starts)."""
    run, small, first, prev, last = [], [], False, 0, ""
    for m in _TOKEN.finditer(text):
        a, b = _bare(m.group())
        word, a, b = m.group()[a:b], m.start() + a, m.start() + b
        starts = bool(_STARTS.search(text[max(m.start() - 6, 0):m.start()])) and last not in _TITLES
        if run and (starts or text[prev:m.start()] != " "):
            yield run, first
            run, small = [], []
        if word[:1].isupper():
            if not run:
                first = starts
            run, small = [*run, *small, (a, b, word)], []         # "Maria de Rossi": the "de" too
            if b < m.end():                                       # "Maria's Rome" isn't one name
                yield run, first
                run = []
        elif run and word in _CONNECT:
            small.append((a, b, word))
        elif run:
            yield run, first
            run, small = [], []
        prev, last = m.end(), word.casefold()
    if run:
        yield run, first


def find(lines, names=(), language: str | None = None) -> list:
    """What to suggest hiding in *lines*: the speakers' *names*, then what looks like a name, email
    address or phone number, the most frequent first."""
    found: dict = {}

    def add(text, kind=PERSON, ticked=True, person="", line=-1):
        text = text.strip()
        c = found.get(_key(text))
        if c is None:
            c = found[_key(text)] = Candidate(text, kind, 0, ticked, person)
        c.ticked = c.ticked or ticked
        if c.example < 0:
            c.example = line
        return c

    for name in names:
        name = normal(name)
        if name and not _ROLE.fullmatch(name):
            add(name)
    for i, text in enumerate(lines):
        if "@" in text or " at " in text:
            for m in _EMAIL.finditer(text):
                add(m.group().rstrip("."), EMAIL, line=i)
            for m in _ACCOUNT.finditer(text):
                add(m.group(), ACCOUNT, line=i)
        for m in _PHONE.finditer(text) if any(c.isdigit() for c in text) else ():
            digits = re.sub(r"\D", "", m.group())
            if 7 <= len(digits) <= 15 and not _YEARS.fullmatch(m.group()):
                add(m.group(), PHONE, line=i)

    if language not in NO_CAPITALS:
        _by_capitals(lines, language, add)
    said, shared = Counter(w for text in lines for w in _words(text)), set()
    for c in list(found.values()):                               # "Rossi" is Maria Rossi too
        for part in c.text.split() if c.kind == PERSON and " " in c.text else ():
            part, low = part.strip("."), part.strip(".").casefold()
            if len(part) < 2 or not part[:1].isupper() or low in _NOT_NAMES or said[low] > said[part]:
                continue
            one = add(part, ticked=c.ticked)
            if one.person and one.person != c.text:              # two people called Maria: nobody's in particular
                shared.add(low)
            one.person = c.text
    for low in shared:
        found[low].person = ""
    out = list(found.values())
    counts, where = Hider({c.text: "" for c in out}, lines).count(lines)
    for c in out:
        c.count, c.example = counts[_key(c.text)], where.get(_key(c.text), c.example)
    named = {_key(n) for n in names}
    out = [c for c in out if c.count or _key(c.text) in named]
    return sorted(out, key=lambda c: (not c.ticked, _key(c.person or c.text) not in named, -c.count))


def _by_capitals(lines, language, add):
    mid, at_start, lower, places, articled = Counter(), Counter(), Counter(), Counter(), Counter()
    runs = []
    for i, text in enumerate(lines):
        lower.update(w for w in _words(text) if w.islower())
        for run, first in _phrases(text):
            runs.append((i, run, first))
            for n, (_a, _b, word) in enumerate(run):
                (at_start if first and n == 0 else mid)[word] += 1
            if not first:
                before = _TOKEN.findall(text[max(0, run[0][0] - 24):run[0][0]])
                places[run[0][2]] += bool(before) and before[-1] in _PLACE_AFTER
                articled[run[0][2]] += bool(before) and before[-1].casefold() in _DETERMINERS
    languages = {n.split(" ")[0].casefold() for n in core.LANGUAGE_NAMES.values()}

    def name_like(word):
        low = word.casefold()
        if len(word) < 2 or low in _NOT_NAMES or (language == "de" and articled[word] > mid[word] * 0.3):
            return False
        return mid[word] > 0 and (mid[word] >= lower[low]        # "Will" is a name here, "The" a slip
                                  or (low not in _STARTERS and mid[word] * (20 if mid[word] > 1 else 5) >= lower[low]))

    for i, run, first in runs:
        while run and (run[0][2].casefold().rstrip(".") in _NOT_NAMES or not run[0][2][:1].isupper()
                       or (first and not name_like(run[0][2]))):
            word = run[0][2]
            if first and len(run) == 1 and language != "de" and not lower[word.casefold()] and len(word) > 2 \
                    and at_start[word] >= (2 if language == "en" else 3) \
                    and word.casefold() not in _STARTERS | _NOT_NAMES:
                add(word, ticked=False, line=i)                  # only ever starts a sentence: can't be sure
            run, first = run[1:], False
        while run and not name_like(run[-1][2]):
            run = run[:-1]
        if not run or not all(name_like(w) or not w[:1].isupper() for _a, _b, w in run):
            for _a, _b, word in run:
                if name_like(word):
                    add(word, line=i)
            continue
        word = run[0][2]
        text = lines[i][run[0][0]:run[-1][1]]
        kind = PLACE if len(run) == 1 and places[word] * 2 >= mid[word] and places[word] else PERSON
        sure = not (len(run) == 1 and (word.isupper() or word.casefold() in languages or language == "de"
                                       or lower[word.casefold()] * 5 > mid[word]))
        add(text, kind, sure, line=i)


def replacements(candidates, chosen: dict | None = None) -> dict:
    """{what to hide: what to write instead} for the ticked ones: each person gets a number, in order.
    *chosen* holds what the user typed, by text."""
    chosen, people, out, number = chosen or {}, {}, {}, 0
    taken = {v.casefold() for v in chosen.values()}
    for c in sorted((c for c in candidates if c.text in chosen), key=lambda c: bool(c.person)):
        people.setdefault(_key(c.person or c.text), chosen[c.text])
    for c in candidates:
        if not c.ticked:
            continue
        who = _key(c.person or c.text)
        if c.text in chosen:
            out[c.text] = chosen[c.text]
        elif c.kind in FIXED:
            out[c.text] = FIXED[c.kind]
        else:
            while who not in people:
                number += 1
                if f"person {number}" not in taken:
                    people[who] = f"Person {number}"
            out[c.text] = people[who]
    return out


class Hider:
    """Replaces whole words, whatever their capitals and with their possessives: "Maria", "MARIA" and
    "Maria's". A name that is also an everyday word here ("Will") keeps to its capital letter."""

    def __init__(self, pairs: dict, lines=()):
        pairs = {normal(k): v for k, v in pairs.items() if normal(k)}
        self.first: dict = {}
        self.strict: set = set()
        loose = []
        self.new = {k.casefold(): v for k, v in pairs.items()}
        single = {k.casefold() for k in pairs if " " not in k and k[:1].isupper()}
        low, cap = Counter(), Counter()
        for text in lines:
            for w in _PLAIN.findall(text) if single else ():
                if w.casefold() in single:
                    (low if w.islower() else cap)[w.casefold()] += 1
        for text in sorted(pairs, key=len, reverse=True):
            strict = low[text.casefold()] > cap[text.casefold()]
            if strict:
                self.strict.add(text.casefold())
            body = r"\s+".join(re.escape(w).replace("'", "['’]") for w in text.split(" "))
            if strict:
                pattern = re.compile(rf"(?:{body}|{body.upper()})(?!\w)")
            else:
                pattern = re.compile(body + (r"(?!\w)" if text[-1:].isalnum() and not _WIDE.search(text) else ""), re.I)
            head = _PLAIN.match(text)
            if head and not _WIDE.search(text):
                self.first.setdefault(head.group().casefold(), []).append((pattern, text.casefold()))
            else:
                loose.append((pattern, text.casefold()))
        self.loose = loose

    def spans(self, text: str) -> list:
        """What to replace in *text*: (start, end, which), never overlapping, the longest first."""
        found = [(m.start(), m.end(), key) for pattern, key in self.loose for m in pattern.finditer(text)]
        for m in _PLAIN.finditer(text):
            word, a = m.group().casefold(), m.start()
            if word not in self.first and word[0] in _ATTACHED and word[1:] in self.first:
                word, a = word[1:], a + 1
            for pattern, key in self.first.get(word, ()):
                if hit := pattern.match(text, a):
                    found.append((a, hit.end(), key))
                    break
        out, end = [], 0
        for a, b, key in sorted(found, key=lambda s: (s[0], -s[1])):
            if a >= end:
                out.append((a, b, key))
                end = b
        return out

    def count(self, lines) -> tuple:
        """How often each is found, and the first line with it."""
        counts, where = Counter(), {}
        for i, text in enumerate(lines):
            for _a, _b, key in self.spans(text):
                counts[key] += 1
                where.setdefault(key, i)
        return counts, where

    def hide(self, text: str) -> str:
        out, at = [], 0
        for a, b, key in self.spans(text):
            out += [text[at:a], self.new[key]]
            at = b
        return "".join(out) + text[at:]

    def hide_in_name(self, name: str) -> str:
        """For a file's name, where words are often joined: "Maria_Rossi-2"."""
        name = self.hide(unicodedata.normalize("NFC", name))
        spaced = re.sub(r"[_\-.]+|(?<=[a-z])(?=[A-Z])|(?<=[^\W\d_])(?=\d)", " ", name)
        return self.hide(spaced) if self.spans(spaced) else name


@dataclass
class Copy:
    """A transcript with names replaced: only its text, times and speakers."""
    segments: list
    words: list | None
    speakers: list | None
    meta: dict
    replaced: int


def hidden_copy(pairs: dict, segments, words=None, speakers=None, meta: dict | None = None, name: str = "") -> Copy:
    """A copy of a transcript with *pairs* replaced: in the lines, in the timed words, in the speakers'
    names and in its title. Marks, notes and everything else about the recording are left out."""
    meta = meta or {}
    segments = [(s, e, unicodedata.normalize("NFC", t)) for s, e, t in segments]
    texts = [t for _s, _e, t in segments]
    hider = Hider(pairs, texts)
    # One long text, because a name can begin on one line and end on the next.
    begins, at = [], 0
    for t in texts:
        begins.append(at)
        at += len(t) + 1
    cuts: list = [[] for _ in texts]                             # per line: (from, to, replacement)
    replaced = i = 0
    for a, b, key in hider.spans("\n".join(texts)):
        while i + 1 < len(texts) and begins[i + 1] <= a:
            i += 1
        replaced += 1
        new, j = hider.new[key], i
        while j < len(texts) and begins[j] < b:
            cuts[j].append((max(a - begins[j], 0), min(b - begins[j], len(texts[j])), new))
            new, j = "", j + 1
    out, out_words, out_who = [], [], []
    for i, (s, e, t) in enumerate(segments):
        own = words[i] if words and i < len(words) else None
        text = _splice(t, 0, len(t), cuts[i]).strip()
        if not text:                                             # the whole line was the end of a name
            continue
        out.append((s, e, text))
        out_words.append(_splice_words(t, own, cuts[i]) if own else None)
        out_who.append(speakers[i] if speakers and i < len(speakers) else 0)
    keep = {k: meta[k] for k in ("language", "duration", "task") if meta.get(k)}
    if called := core.speaker_names(meta, marked=False):
        keep["speaker_names"] = {k: hider.hide(normal(v)) for k, v in called.items()}
    keep["file"] = hider.hide_in_name(name) + ".x"               # the documents' title is the name without its ending
    for i, own in enumerate(out_words):                          # never a name in the words that isn't in the text
        if own and hider.spans(" ".join(w[2].strip() for w in own)):
            out_words[i] = None
    return Copy(out, out_words if any(out_words) else None, out_who if any(out_who) else None, keep, replaced)


def _splice(text: str, a: int, b: int, cuts) -> str:
    out = []
    for x, y, new in cuts:
        if a <= x and y <= b:
            out += [text[a:x], new]
            a = y
    return "".join(out) + text[a:b]


def _splice_words(text: str, words, cuts) -> list | None:
    """The timed words with the same replacements: words that make up one name become one."""
    placed = editing.place_words(text, words)
    if not placed:                                               # they don't match: they may hold a name
        return None
    out, i = [], 0
    while i < len(placed):
        a, b, w = placed[i]
        end, sure = w[1], list(w[3:4])
        grown = True
        while grown:                                             # take in every word a replacement touches
            grown = False
            for x, y, _new in cuts:
                if x < b and y > a and (y > b or x < a):
                    a, b, grown = min(a, x), max(b, y), True
            while i + 1 < len(placed) and placed[i + 1][0] < b:
                i += 1
                b, end = max(b, placed[i][1]), placed[i][2][1]
                sure = [min(sure[0], placed[i][2][3])] if sure and len(placed[i][2]) > 3 else []
                grown = True
        new = _splice(text, a, b, cuts)
        if new.strip():
            out.append((w[0], end, w[2][: len(w[2]) - len(w[2].lstrip())] + new.strip(), *sure))
        i += 1
    return out or None
