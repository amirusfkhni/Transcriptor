"""
Transcription engine shared by the GUI and the command line tool.

Built on faster-whisper (CTranslate2): same Whisper models and accuracy as
openai-whisper, but roughly 4x faster on CPU and with far lower memory use.
This module has no GUI dependencies and can be used on its own.

The batch runner reports everything through a plain ``emit(kind, **data)``
callback, so front-ends never have to scrape stdout.
"""

import contextlib
import errno
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Tuple

SUPPORTED_EXTENSIONS = frozenset({
    '.mp3', '.m4a', '.ogg', '.wav', '.flac', '.aac', '.wma', '.alac', '.opus', '.amr', '.aiff',
    '.mp4', '.mkv', '.mov', '.avi', '.webm', '.wmv', '.m4v', '.flv', '.ts', '.3gp', '.mpg', '.mpeg',
})

# Ordered from fastest/least accurate to slowest/most accurate.
MODELS = [
    ('telegram', 'By far the quickest, and small; for one language at a time'),
    ('tiny',   'Fastest, lowest accuracy'),
    ('base',   'Very fast, basic accuracy'),
    ('small',  'Fast, decent accuracy'),
    ('medium', 'Slower, good accuracy'),
    ('turbo',  'Close to Large, and much faster'),
    ('large',  'Slowest, best accuracy'),
]
MODEL_NAMES = [name for name, _ in MODELS]


def models_for(model: str, second: bool, task: str = 'transcribe', language: str | None = None,
               special: bool = False) -> Tuple[str, bool]:
    """The model that runs, and whether Telegram's listens as well: one of the two must be a Whisper
    model, and the language one that Telegram's knows."""
    from . import telegram
    second = second and task == 'transcribe' and telegram.knows(language) and language not in telegram.ONLY_HERE
    if second:
        model, special = 'turbo' if model == telegram.NAME else model, special and language in SPECIAL_MODELS
    return model_for(model, task, language, special), second


def model_label(name: str) -> str:
    """How a model is named to people: 'Medium' for the key 'medium'."""
    if name in SPECIAL_LABELS:
        return SPECIAL_LABELS[name]
    if isinstance(name, str) and name.startswith("online:"):      # made with an online account
        from .online import label, parse_key
        found = parse_key(name)
        return label(found[0]) if found else "Online"
    return (name or "").capitalize()


# Models trained further for one language: noticeably more accurate for it. language ->
# (key, name, licence note, experimental). Used instead of the general model when the spoken
# language is set to that language (Settings › Spoken language).
SPECIAL_MODELS = {
    "ja": ("ja-kotoba", "Kotoba Whisper (Japanese)", "MIT", False),
    "he": ("he-ivrit", "ivrit.ai Whisper (Hebrew)", "Apache 2.0", False),
    "sv": ("sv-kb", "KB Whisper (Swedish)", "Apache 2.0", False),
}
# Languages where Turbo made more than twice the mistakes of Telegram's model: chosen the same way.
TELEGRAM_BEST = {"fa", "hi", "kk", "az", "ta"}
# No longer used (it turned out no better than Turbo), but it may still be on a computer.
RETIRED_MODELS = {"fa-whisper": "Persian Whisper"}
SPECIAL_LABELS = {key: name for key, name, _l, _e in SPECIAL_MODELS.values()} | RETIRED_MODELS

# name -> (Hugging Face repository, approximate download size in MB)
MODEL_FILES = {
    'telegram': ('TelegramMessenger/TinyASR', 42),              # for one language: see telegram.py
    'tiny':   ('Systran/faster-whisper-tiny', 75),
    'base':   ('Systran/faster-whisper-base', 145),
    'small':  ('Systran/faster-whisper-small', 484),
    'medium': ('Systran/faster-whisper-medium', 1530),
    'turbo':  ('mobiuslabsgmbh/faster-whisper-large-v3-turbo', 1620),
    'large':  ('Systran/faster-whisper-large-v3', 3090),
    'ja-kotoba': ('kotoba-tech/kotoba-whisper-v2.0-faster', 1447),
    'he-ivrit':  ('ivrit-ai/whisper-large-v3-turbo-ct2', 1548),
    'sv-kb':     ('KBLab/kb-whisper-large', 2950),
    'fa-whisper': ('AmirMohseni/whisper-large-v3-persian-ct2-int8', 1485),
}

# key -> (file suffix, description). Distinct suffixes so formats never
# overwrite each other or get mistaken for one another.
FORMATS = [
    ('txt',  '.txt',            'Plain text (readable paragraphs)'),
    ('docx', '.docx',           'Word document'),
    ('pdf',  '.pdf',            'PDF document'),
    ('time', '.timestamps.txt', 'Text with [start --> end] timestamps'),
    ('srt',  '.srt',            'SRT subtitles'),
    ('vtt',  '.vtt',            'WebVTT subtitles'),
    ('json', '.json',           'JSON (segments with timestamps)'),
]
FORMAT_KEYS = [k for k, _, _ in FORMATS]
DOCUMENT_FORMATS = ('docx', 'pdf')       # binary files, written once at the end
_FORMAT_SUFFIX = {k: s for k, s, _ in FORMATS}

DEVICES = ('auto', 'cpu', 'cuda', 'graphics')
# Speed vs accuracy: the beam search width handed to Whisper.
QUALITY = {'fast': 1, 'balanced': 3, 'accurate': 5}
TASKS = ('transcribe', 'translate')
# The one choice most people make: preset -> (model, QUALITY key). "custom" leaves both as chosen.
PRESETS = {
    'fast':     ('small', 'fast'),
    'balanced': ('turbo', 'balanced'),
    'best':     ('large', 'accurate'),
    'telegram': ('telegram', 'balanced'),
}
PRESET_LABELS = {'fast': 'Fast', 'balanced': 'Balanced', 'best': 'Best', 'telegram': 'Telegram', 'custom': 'Custom'}


def preset_for(model: str, quality: str) -> str:
    """The preset a model + speed pair corresponds to, or 'custom'."""
    return next((k for k, v in PRESETS.items() if v == (model, quality)), 'custom')


def model_for(model: str, task: str, language: str | None = None, special: bool = False) -> str:
    """The model that actually runs: Turbo was trained without translation, so Large translates;
    with *special*, the model that is best for the spoken *language*. Telegram's model knows
    neither translation nor every language (Small helps out), but some that only it knows."""
    from . import telegram
    if task == 'transcribe' and language in telegram.ONLY_HERE:
        return telegram.NAME
    if model == telegram.NAME:
        return model if task == 'transcribe' and telegram.knows(language) else 'small'
    if special and task == 'transcribe' and language in SPECIAL_MODELS:
        return SPECIAL_MODELS[language][0]
    if special and task == 'transcribe' and language in TELEGRAM_BEST:
        return telegram.NAME
    return 'large' if task == 'translate' and model == 'turbo' else model

# Common languages first, then every other language Whisper knows, alphabetically.
LANGUAGES = [
    ("Auto-detect", None), ("English", "en"), ("Persian (Farsi)", "fa"), ("Arabic", "ar"),
    ("Spanish", "es"), ("French", "fr"), ("German", "de"), ("Chinese", "zh"), ("Hindi", "hi"),
    ("Portuguese", "pt"), ("Russian", "ru"), ("Turkish", "tr"), ("Afrikaans", "af"), ("Albanian", "sq"),
    ("Amharic", "am"), ("Armenian", "hy"), ("Assamese", "as"), ("Azerbaijani", "az"), ("Bashkir", "ba"),
    ("Basque", "eu"), ("Belarusian", "be"), ("Bengali", "bn"), ("Bosnian", "bs"), ("Breton", "br"),
    ("Bulgarian", "bg"), ("Burmese", "my"), ("Cantonese", "yue"), ("Catalan", "ca"), ("Croatian", "hr"),
    ("Czech", "cs"), ("Danish", "da"), ("Dutch", "nl"), ("Estonian", "et"), ("Faroese", "fo"),
    ("Finnish", "fi"), ("Galician", "gl"), ("Georgian", "ka"), ("Greek", "el"), ("Gujarati", "gu"),
    ("Haitian Creole", "ht"), ("Hausa", "ha"), ("Hawaiian", "haw"), ("Hebrew", "he"), ("Hungarian", "hu"),
    ("Icelandic", "is"), ("Indonesian", "id"), ("Italian", "it"), ("Japanese", "ja"), ("Javanese", "jw"),
    ("Kannada", "kn"), ("Kazakh", "kk"), ("Khmer", "km"), ("Korean", "ko"), ("Kurdish (Kurmanji)", "ku"),
    ("Kurdish (Sorani)", "ckb"), ("Kyrgyz", "ky"), ("Lao", "lo"), ("Latin", "la"),
    ("Latvian", "lv"), ("Lingala", "ln"), ("Lithuanian", "lt"), ("Luxembourgish", "lb"),
    ("Macedonian", "mk"), ("Malagasy", "mg"), ("Malay", "ms"), ("Malayalam", "ml"), ("Maltese", "mt"),
    ("Maori", "mi"), ("Marathi", "mr"), ("Mongolian", "mn"), ("Nepali", "ne"), ("Norwegian", "no"),
    ("Norwegian Nynorsk", "nn"), ("Occitan", "oc"), ("Odia", "or"), ("Pashto", "ps"), ("Polish", "pl"), ("Punjabi", "pa"),
    ("Romanian", "ro"), ("Sanskrit", "sa"), ("Serbian", "sr"), ("Shona", "sn"), ("Sindhi", "sd"),
    ("Sinhala", "si"), ("Slovak", "sk"), ("Slovenian", "sl"), ("Somali", "so"), ("Sundanese", "su"),
    ("Swahili", "sw"), ("Swedish", "sv"), ("Tagalog", "tl"), ("Tajik", "tg"), ("Tamil", "ta"),
    ("Tatar", "tt"), ("Telugu", "te"), ("Thai", "th"), ("Tibetan", "bo"), ("Turkmen", "tk"),
    ("Ukrainian", "uk"), ("Urdu", "ur"), ("Uzbek", "uz"), ("Vietnamese", "vi"), ("Welsh", "cy"),
    ("Yiddish", "yi"), ("Yoruba", "yo"),
]
LANGUAGE_NAMES = {code: name for name, code in LANGUAGES if code}

Segment = Tuple[float, float, str]   # (start, end, text)
Word = Tuple[float, float, str]      # (start, end, word); the word keeps its leading space. Then maybe how sure it is
# (0 to 1), and how a second model heard it: (words it stands for, their text), see pair.py


class StopTranscription(Exception):
    """Raised internally when the user asks to stop."""


@dataclass
class Settings:
    model: str = 'turbo'
    format: str = 'txt'
    formats: tuple = ()                 # several formats at once; overrides `format` when set
    language: str | None = None      # None = auto-detect
    overwrite: bool = False
    out_dir: Path | None = None      # None = next to each media file
    vad: bool = False                   # skip silence: faster, but may drop quiet speech
    device: str = 'auto'                # auto / cpu / cuda / graphics (see graphics.py)
    threads: int = 0                    # CPU threads, 0 = automatic
    quality: str = 'balanced'           # a QUALITY key
    prompt: str = ''                    # names / jargon that help recognition
    task: str = 'transcribe'            # or 'translate' (into English)
    models_dir: Path | None = None   # None = default_models_dir()
    name_pattern: str = '{name}'        # transcript file name, see output_stem()
    custom_names: dict = field(default_factory=dict)   # media Path -> its own file name
    redo: set = field(default_factory=set)              # media to re-transcribe even if done
    guard: bool = True                  # drop text Whisper invents from silence and noise
    speakers: int = -1                  # label speakers: -1 off, 0 work out how many, n = n people
    voices: bool = False                # suggest the names of people whose voice is remembered
    keep_review: bool = False           # keep a private copy of the timings (see write_review)
    denoise: bool = False               # turn down steady background noise first
    online: str = ''                    # '' = on this computer, else an online.SERVICES key
    online_model: str = ''              # that service's model ('' = its default)
    engines: dict = field(default_factory=dict)         # media Path -> 'local' or a service, per file
    owners: dict = field(default_factory=dict)          # transcript Path -> the recording it was made from

    second: bool = False                # a second model listens too, and their differences are judged (pair.py)

    def __post_init__(self):
        self.model, self.second = models_for(self.model, self.second, self.task, self.language)

    def engine_for(self, media: Path) -> str:
        """'' to transcribe *media* on this computer, else the online service to use."""
        choice = self.engines.get(media, self.online or 'local')
        return '' if choice in ('', 'local') else choice

    @property
    def subtitles(self) -> bool:
        return bool({'srt', 'vtt'} & set(self.all_formats))

    def stem_for(self, media: Path, when: float | None = None) -> str:
        """The transcript's file name (without extension) for *media*."""
        return output_stem(media, self.name_pattern, self.custom_names.get(media), self.model, when)

    @property
    def all_formats(self) -> List[str]:
        chosen = [f for f in dict.fromkeys(self.formats) if f in _FORMAT_SUFFIX]
        return chosen or [self.format]

    @property
    def beam_size(self) -> int:
        return QUALITY.get(self.quality, 5)


# --------------------------------------------------------------------------- #
# Files / paths
# --------------------------------------------------------------------------- #
def is_media(path: Path) -> bool:
    if path.name.endswith(('.recording.wav', '.part.mp4')):     # still being recorded, or made
        return False
    if path.name.startswith('._'):                        # what a Mac leaves beside each file on a USB stick
        return False
    return path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS


def find_media_files(directory: Path) -> List[Path]:
    """All supported media files directly inside *directory*, sorted by name."""
    return sorted((f for f in directory.iterdir() if is_media(f)),
                  key=lambda f: f.name.lower())


def find_media_in(paths) -> List[Path]:
    """Expand a mix of files and folders (folders recursively) into media files."""
    found: List[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            found += find_media_files_recursive(p, skip_transcribed=False)
        elif is_media(p):
            found.append(p)
    return found


def has_any_transcript(media: Path, out_dir: Path | None = None, pattern: str = '{name}') -> bool:
    """Return True if *media* already has a transcript file in any format.

    Checks for every known output suffix (.txt, .srt, .timestamps.txt) next to
    the media file **and** inside *out_dir* (if given).  Also considers
    ``.partial.*`` files as *not* transcribed (they are incomplete).
    """
    stems = {media.stem}
    if not any(t in pattern for t in ('{date}', '{time}')):   # names that change every run can't match
        stems.add(output_stem(media, pattern))
    for _key, suffix, _desc in FORMATS:
        for stem in stems:
            candidate = (out_dir or media.parent) / (stem + suffix)
            if candidate.is_file():
                return True
            # Also check next to the media file if out_dir differs
            if out_dir and out_dir != media.parent and (media.parent / (stem + suffix)).is_file():
                return True
    return False


def find_media_files_recursive(directory: Path,
                                out_dir: Path | None = None,
                                skip_transcribed: bool = True,
                                pattern: str = '{name}') -> List[Path]:
    """Walk *directory* recursively and return all media files.

    When *skip_transcribed* is True (default) media files that already have a
    transcript next to them (or in *out_dir*) are excluded from the result.
    """
    found: List[Path] = []
    for root, _dirs, files in os.walk(directory):
        root_path = Path(root)
        for name in files:
            f = root_path / name
            if not is_media(f):
                continue
            if skip_transcribed and has_any_transcript(f, out_dir, pattern):
                continue
            found.append(f)
    found.sort(key=lambda f: str(f).lower())
    return found


NAME_TOKENS = ('{name}', '{date}', '{time}', '{model}')
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}


NAME_BYTES = 230                         # a Mac and Linux count bytes, up to 255: room for ".timestamps.txt.tmp"


def _short(name: str, most: int = NAME_BYTES) -> str:
    """*name* cut to *most* bytes, never in the middle of a letter. (Windows counts letters.)"""
    if sys.platform == 'win32':
        return name
    return name.encode('utf-8', 'surrogatepass')[:most].decode('utf-8', 'ignore') if len(name) * 4 > most else name


def clean_name(text: str) -> str:
    """Make *text* usable as a Windows file name (no extension): drop forbidden characters,
    trailing dots and spaces, and names Windows reserves. Returns '' if nothing is left."""
    name = _BAD_CHARS.sub('', text).strip().rstrip('. ')
    if name.upper() in _RESERVED:
        name += '_'
    return _short(name[:180])


def output_stem(media: Path, pattern: str = '{name}', custom: str | None = None,
                model: str = '', when: float | None = None) -> str:
    """The transcript's file name without extension: *custom* if given, otherwise *pattern*
    with {name} (the recording's name), {date} (2026-10-24), {time} (14-32) and {model}."""
    if custom and clean_name(custom):
        return clean_name(custom)
    t = time.localtime(when if when is not None else time.time())
    name = (pattern or '{name}').replace('{name}', media.stem).replace('{date}', time.strftime('%Y-%m-%d', t))
    name = name.replace('{time}', time.strftime('%H-%M', t)).replace('{model}', model_label(model) or 'Whisper')
    return clean_name(name) or _short(media.stem)


def output_path(media: Path, out_dir: Path | None, fmt: str, stem: str | None = None) -> Path:
    return (out_dir or media.parent) / ((stem or media.stem) + _FORMAT_SUFFIX[fmt])


def format_suffix(path: Path) -> str:
    """'.timestamps.txt' for 'Talk.timestamps.txt', '.srt' for 'Talk.srt' (longest match first)."""
    name = path.name.lower()
    return next((s for s in sorted(_FORMAT_SUFFIX.values(), key=len, reverse=True) if name.endswith(s)),
                path.suffix)


def rename_transcripts(paths, new_name: str) -> List[Path]:
    """Rename finished transcript files to *new_name*, keeping each one's format suffix.
    Nothing is renamed if any target already exists. Returns the new paths."""
    stem = clean_name(new_name)
    if not stem:
        raise ValueError("Please enter a file name.")
    moves = []
    for p in map(Path, paths):
        if not p.exists():
            continue
        target = p.with_name(stem + format_suffix(p))
        if target != p and target.exists():
            raise FileExistsError(f"'{target.name}' already exists in that folder.")
        moves.append((p, target))
    for src, dst in moves:
        if src != dst:
            os.replace(src, dst)
    return [dst for _, dst in moves]


def partial_path(out_path: Path) -> Path:
    return out_path.with_name(out_path.stem + '.partial' + out_path.suffix)


def _progress_name(media: Path, out_dir: Path | None) -> str:
    """The start of the names of *media*'s progress files: its whole name, so talk.mp3 and talk.wav
    each keep their own, and its folder's mark when recordings of several folders end up in one."""
    name = media.name
    if len(name) > 150 or name != _short(name, 220) or (out_dir is not None and _norm_path(out_dir) != _norm_path(media.parent)):
        mark = hashlib.sha1(_norm_path(media).encode('utf-8', 'surrogatepass')).hexdigest()[:6]
        name = f"{_short(name[:150], 200)}.{mark}"
    return name


def resume_path(media: Path, out_dir: Path | None) -> Path:
    """Sidecar that stores finished segments with timestamps so a stopped file can continue
    exactly where it left off. Format-independent: any output format can be rebuilt from it."""
    return (out_dir or media.parent) / (_progress_name(media, out_dir) + '.resume.jsonl')


def progress_path(media: Path, out_dir: Path | None, fmt: str) -> Path:
    """The readable copy of a transcription that isn't finished yet."""
    return partial_path((out_dir or media.parent) / (_progress_name(media, out_dir) + _FORMAT_SUFFIX[fmt]))


def _adopt_old_progress(media: Path, out_dir: Path | None) -> None:
    """Until 1.11 progress was kept as talk.resume.jsonl, whatever the recording's extension."""
    old, new = (out_dir or media.parent) / (media.stem + '.resume.jsonl'), resume_path(media, out_dir)
    try:
        if new.exists() or not old.exists():
            return
        with open(old, encoding='utf-8', errors='replace') as f:
            if json.loads(f.readline()).get('size') != media.stat().st_size:
                return                                        # another recording's
        os.replace(old, new)
        for fmt in FORMAT_KEYS:
            partial_path(output_path(media, out_dir, fmt)).unlink(missing_ok=True)
    except (OSError, ValueError, AttributeError):
        pass


@dataclass
class Resume:
    at: float                          # seconds into the media where transcription stopped
    segments: List[Segment]            # everything transcribed so far
    duration: float | None = None      # media length, if it was known
    words: list = field(default_factory=list)   # per segment: its words, or None
    task: str = ''                     # how it was begun: 'transcribe' or 'translate' ...
    chosen: str | None = None          # ... the language chosen in Settings (None = work it out) ...
    language: str = ''                 # ... and the language it turned out to be


def _mark(media: Path, size: int) -> str:
    """Tells recordings of the same size apart: a hash of the first and the last megabyte."""
    with open(media, 'rb') as f:
        h = hashlib.sha1(f.read(1 << 20))
        f.seek(max(size - (1 << 20), 0))
        h.update(f.read(1 << 20))
    return h.hexdigest()


def read_resume(media: Path, out_dir: Path | None = None) -> tuple[str, Resume | None]:
    """Inspect saved progress. Returns (status, resume) where status is
    'none' (nothing saved), 'empty' (a progress file with no text in it),
    'stale' (the media file isn't the one that was paused) or 'ok'.

    Its size and contents are compared, not the modified time: cloud-sync tools such as
    OneDrive rewrite timestamps without changing the recording."""
    _adopt_old_progress(media, out_dir)
    try:                               # a crash can cut a line, even in the middle of a letter
        lines = resume_path(media, out_dir).read_text(encoding='utf-8', errors='replace').split('\n')
    except OSError:
        return 'none', None
    try:
        head = json.loads(lines[0])
        size = media.stat().st_size
    except (ValueError, IndexError, OSError):
        return 'empty', None
    if not isinstance(head, dict):
        return 'empty', None
    if head.get('size') is not None and head['size'] != size:
        return 'stale', None
    try:                               # (not known in progress saved until 1.13)
        if head.get('mark') and head['mark'] != _mark(media, size):
            return 'stale', None
    except OSError:
        pass                           # it can't be read just now: that will be said when it is its turn
    segments: List[Segment] = []
    words = []
    for line in lines[1:]:
        try:
            row = json.loads(line)
            start, end, text = row[:3]
            segments.append((float(start), float(end), str(text)))
            words.append([(float(w[0]), float(w[1]), str(w[2])) + word_extras(w[3:])
                          for w in row[3]] if len(row) > 3 else None)
        except (ValueError, TypeError):
            if len(words) > len(segments):
                words.pop()
            elif len(segments) > len(words):
                segments.pop()
            break                      # a line torn by a crash: keep everything before it
    if not segments:
        return 'empty', None
    return 'ok', Resume(at=segments[-1][1], segments=segments, duration=head.get('duration'), words=words,
                        task=head.get('task') or '', chosen=head.get('chosen'), language=head.get('language') or '')


def load_resume(media: Path, out_dir: Path | None = None) -> Resume | None:
    """Saved progress for *media*, or None if there is none or it no longer applies."""
    return read_resume(media, out_dir)[1]


def discard_resume(media: Path, out_dir: Path | None = None) -> None:
    """Forget saved progress for *media* (used by "restart from the beginning")."""
    resume_path(media, out_dir).unlink(missing_ok=True)
    for fmt in FORMAT_KEYS:
        with contextlib.suppress(OSError):               # open in another program: only a copy
            progress_path(media, out_dir, fmt).unlink(missing_ok=True)


def format_clock(seconds: float) -> str:
    """12:34, or 1:02:03 for long media: how a position in a recording is shown to people."""
    seconds = int(max(seconds, 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def format_duration(seconds: float) -> str:
    seconds = int(max(seconds, 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    from .i18n import tr  # "1h 02m 00s", in the app's language
    return (tr("{h}h {m:02d}m {s:02d}s").format(h=h, m=m, s=s) if h
            else tr("{m}m {s:02d}s").format(m=m, s=s))


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def format_timestamp(seconds: float, srt: bool = False, sep: str = ',') -> str:
    """HH:MM:SS,mmm for SRT (HH:MM:SS.mmm with sep='.' for WebVTT), otherwise MM:SS.cc."""
    if srt:
        ms = int(round(max(seconds, 0) * 1000))
        h, ms = divmod(ms, 3600_000)
        m, ms = divmod(ms, 60_000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"
    m, cs = divmod(int(round(max(seconds, 0) * 100)), 6000)
    return f"{m:02d}:{cs // 100:02d}.{cs % 100:02d}"


def _line(index: int, start: float, end: float, text: str, fmt: str) -> str:
    """One segment as it appears in the streamed .partial copy (and in the final file,
    for the line-based formats)."""
    if fmt == 'srt':
        return (f"{index}\n{format_timestamp(start, True)} --> "
                f"{format_timestamp(end, True)}\n{text}\n\n")
    if fmt == 'vtt':
        head = "WEBVTT\n\n" if index == 1 else ""
        return (f"{head}{format_timestamp(start, True, '.')} --> "
                f"{format_timestamp(end, True, '.')}\n{text}\n\n")
    if fmt == 'time':
        return f"[{format_timestamp(start)} --> {format_timestamp(end)}] {text}\n"
    if fmt == 'json':                  # JSON lines while in progress; a real document at the end
        return json.dumps({'start': round(start, 3), 'end': round(end, 3), 'text': text},
                          ensure_ascii=False) + "\n"
    return text + " "


def speaker_label(n, names=None) -> str:
    """"Speaker 2", or the name the user gave them (*names*: {"2": "Lucía"})."""
    if not n:
        return ""
    return (names or {}).get(str(n)) or f"Speaker {n}"


def speaker_names(meta, marked: bool = True) -> dict:
    """{"2": "Lucía"}. A name suggested by voice that nobody confirmed yet is *marked*: "Lucía?"."""
    names = (meta or {}).get("speaker_names")
    names = {str(k): str(v) for k, v in names.items() if str(v).strip()} if isinstance(names, dict) else {}
    return names | {k: names[k] + "?" for k in speaker_guesses(meta) if k in names} if marked else names


def speaker_guesses(meta) -> list:
    """The speakers whose name was only recognised by voice (see voices.py)."""
    found = (meta or {}).get("speaker_guesses")
    return [str(x) for x in found] if isinstance(found, list) else []


_PAUSE = re.compile(r" \((?:\.|\d+ s)\)$")               # a pause written after a sentence: see editing.mark_pauses


def paragraphs(segments: List[Segment], pause_gap: float = 1.4,
               max_chars: int = 400, speakers=None, names=None) -> str:
    """Join segments into flowing paragraphs. Nothing is dropped; a new
    paragraph starts on a real pause, or at a sentence end once the current
    paragraph is long. With *speakers* (a number per segment) each change of
    speaker starts a paragraph that opens with their name."""
    out, current, size, prev_end, prev_who = [], [], 0, None, None
    for i, (start, end, text) in enumerate(segments):
        who = speakers[i] if speakers and i < len(speakers) else None
        gap = start - prev_end if prev_end is not None else 0.0
        sentence_end = bool(current) and _PAUSE.sub("", current[-1]).endswith(('.', '!', '?', '…', '؟', '。'))
        turn = bool(who) and who != prev_who
        if current and (turn or gap >= pause_gap or (sentence_end and size > max_chars)):
            out.append(" ".join(current))
            current, size = [], 0
        if turn:
            text = f"{speaker_label(who, names)}: {text}"
        if who:
            prev_who = who
        current.append(text)
        size += len(text) + 1
        prev_end = end
    if current:
        out.append(" ".join(current))
    return "\n\n".join(re.sub(r"\s+", " ", p).strip() for p in out)


# Subtitles people can read: the usual broadcast limits.
SUB_LINE = 42                 # characters per line
SUB_LINES = 2                 # lines per cue
SUB_SECONDS = 7.0             # longest a cue stays on screen
SUB_MIN_SECONDS = 1.0         # shortest, when the next cue leaves room
_SENTENCE_END = ('.', '!', '?', '…', '؟', '。', '！', '？')
_CLAUSE_END = (',', ';', ':', '،', '、', '，', '—')
# Little words a subtitle line shouldn't end on (they belong with what follows).
_LEADING_WORDS = frozenset(
    "a an the and or but of to in on at for with from by as that "
    "le la les un une des de du et ou à au en "
    "el los las un una y o del al con por para "
    "il lo gli i di da e o con per su "
    "der die das ein eine und oder zu mit von".split())


def _timed_words(segments: List[Segment], words=None):
    """Every word with its timing. Segments without word timings (an older resume file, or text
    the guard rewrote) share their time out among their words by length."""
    for i, (start, end, text) in enumerate(segments):
        own = words[i] if words and i < len(words) else None
        if own:
            yield from (w for w in own if w[2].strip())
            continue
        parts = text.split()
        total = sum(len(p) + 1 for p in parts) or 1
        t = start
        for p in parts:
            step = (end - start) * (len(p) + 1) / total
            yield (t, t + step, " " + p)
            t += step


# Chinese and Japanese: written without spaces, each character as wide as two Latin letters.
_WIDE = re.compile("[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uff60]")
_NOT_FIRST = "、。，．！？!?)」』】…ーっゃゅょッャュョ"          # never at the start of a line


def _width(text: str) -> int:
    """How wide *text* is on screen, in Latin letters."""
    return len(text) + len(_WIDE.findall(text))


def _unspaced(text: str) -> bool:
    return len(_WIDE.findall(text)) * 2 > len(text)


def wrap_cue(text: str, width: int = SUB_LINE) -> str:
    """Break a cue into two balanced lines, preferably after punctuation."""
    if _unspaced(text) and _width(text) > width:
        cuts = [i for i in range(1, len(text)) if text[i] not in _NOT_FIRST] or [len(text) // 2]
        i = min(cuts, key=lambda i: abs(_width(text[:i]) - _width(text[i:]))
                - (12 if text[i - 1] in "、。，！？ " else 0))
        return text[:i].rstrip() + "\n" + text[i:].lstrip()
    words = text.split(" ")
    if len(text) <= width or len(words) < 2:
        return text
    best, best_score = text, None
    for i in range(1, len(words)):
        top, bottom = " ".join(words[:i]), " ".join(words[i:])
        score = (max(len(top), len(bottom)) > width,
                 abs(len(top) - len(bottom)) - (8 if top.endswith(_SENTENCE_END + _CLAUSE_END) else 0))
        if best_score is None or score < best_score:
            best, best_score = top + "\n" + bottom, score
    return best


def subtitle_cues(segments: List[Segment], words=None, width: int = SUB_LINE, lines: int = SUB_LINES,
                  seconds: float = SUB_SECONDS) -> List[Segment]:
    """Regroup a transcript into subtitle cues of at most *lines* x *width* characters and
    *seconds* on screen. Cues follow sentences: short ones share a cue, long ones are split
    into even parts, preferably at a comma or a pause."""
    limit = width * lines

    def text_of(ws):
        return "".join(w[2] for w in ws).strip()

    def fits(ws):
        size = _width(text_of(ws))   # a few slow words stay together however long they take
        return size <= limit and (ws[-1][1] - ws[0][0] <= seconds or size <= width)

    def split(ws):
        if len(ws) < 2 or fits(ws):
            return [ws]
        total = len(text_of(ws))
        best, best_cost = 1, None
        for k in range(1, len(ws)):
            left = len(text_of(ws[:k]))
            cost = abs(2 * left - total) / total
            end = ws[k - 1][2].strip()
            if end.endswith(_SENTENCE_END + _CLAUSE_END):
                cost -= 0.4
            elif end.lower() in _LEADING_WORDS:
                cost += 0.3
            if ws[k][0] - ws[k - 1][1] > 0.3:
                cost -= 0.15
            if best_cost is None or cost < best_cost:
                best, best_cost = k, cost
        return split(ws[:best]) + split(ws[best:])

    sentences, cur = [], []
    for word in _timed_words(segments, words):
        if cur and word[0] - cur[-1][1] > 1.0:             # a pause ends a sentence too
            sentences.append(cur)
            cur = []
        cur.append(word)
        if word[2].strip().endswith(_SENTENCE_END):
            sentences.append(cur)
            cur = []
    if cur:
        sentences.append(cur)

    groups, whole = [], False                              # whole: the last group is whole sentences
    for sentence in sentences:
        last = groups[-1] if groups else None
        both = last + sentence if whole else None
        if both and sentence[0][0] - last[-1][1] <= 1.0 and _width(text_of(both)) <= limit \
                and both[-1][1] - both[0][0] <= seconds:
            last.extend(sentence)                          # short sentences share a cue
            continue
        parts = split(sentence)
        groups.extend(parts)
        whole = len(parts) == 1
    cues = [(g[0][0], g[-1][1], text_of(g)) for g in groups if text_of(g)]
    out = []
    for i, (start, end, text) in enumerate(cues):            # give short cues time to be read
        nxt = cues[i + 1][0] if i + 1 < len(cues) else start + SUB_MIN_SECONDS
        out.append((start, max(end, min(start + SUB_MIN_SECONDS, nxt)), wrap_cue(text, width)))
    return out


def _speaker_turns(segments, words, speakers):
    """Runs of consecutive segments by the same speaker: (speaker, segments, words)."""
    runs = []
    for i, seg in enumerate(segments):
        who = speakers[i] if i < len(speakers) else 0
        w = words[i] if words and i < len(words) else None
        if runs and runs[-1][0] == who:
            runs[-1][1].append(seg)
            runs[-1][2].append(w)
        else:
            runs.append((who, [seg], [w]))
    return runs


def render(segments: List[Segment], fmt: str, meta: dict | None = None, words=None, speakers=None) -> str:
    """A finished transcript in *fmt*. *words*: per segment, its timed words (or None).
    *speakers*: per segment, the speaker's number (0 = unknown), or None."""
    speakers = speakers if speakers and any(speakers) else None
    names = speaker_names(meta)
    if fmt == 'txt':
        return paragraphs(segments, speakers=speakers, names=names) + "\n"
    if fmt == 'json':
        doc = dict(meta or {})
        doc['text'] = paragraphs(segments, speakers=speakers, names=names)
        doc['segments'] = []
        for i, (s, e, t) in enumerate(segments):
            item = {'start': round(s, 3), 'end': round(e, 3), 'text': t}
            if speakers and speakers[i]:
                item['speaker'] = speaker_label(speakers[i], names)
                item['speaker_id'] = speakers[i]
            if words and i < len(words) and words[i]:
                item['words'] = [{'start': round(w[0], 3), 'end': round(w[1], 3), 'word': w[2].strip(),
                                  **({'probability': round(w[3], 3)} if len(w) > 3 else {}),
                                  **({'other': list(w[4])} if len(w) > 4 else {})} for w in words[i]]
            doc['segments'].append(item)
        return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    if fmt in ('srt', 'vtt'):
        if speakers:                       # cues never mix two speakers; each turn is named
            cues = []
            for who, segs, ws in _speaker_turns(segments, words, speakers):
                name = speaker_label(who, names)
                if name and fmt == 'srt':          # said before the cues are cut, so they still fit
                    first = [w for w in _timed_words([segs[0]], ws[:1])]
                    if first:                      # never parted from the first word
                        w = first[0]
                        ws = [[(w[0], w[1], f" {name}: {w[2].strip()}")] + first[1:]] + ws[1:]
                for s, e, t in subtitle_cues(segs, ws if any(ws) else None):
                    cues.append((s, e, f"<v {name}>{t}" if name and fmt == 'vtt' else t))
            segments = [(s, min(e, cues[i + 1][0]) if i + 1 < len(cues) and cues[i + 1][0] > s else e, t)
                        for i, (s, e, t) in enumerate(cues)]
        else:
            segments = subtitle_cues(segments, words)
        if fmt == 'vtt' and not segments:
            return "WEBVTT\n"
    elif fmt == 'time' and speakers:
        segments = [(s, e, f"{speaker_label(speakers[i], names)}: {t}" if speakers[i] else t)
                    for i, (s, e, t) in enumerate(segments)]
    return "".join(_line(i, s, e, t, fmt) for i, (s, e, t) in enumerate(segments, 1))


def printable(text: str) -> str:
    """Without the control characters that Word, ELAN and browsers refuse in a file (pasting from
    Word brings some)."""
    return re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", " ", text)


def _parse_clock(text: str) -> float:
    """'01:02:03,450', '01:02:03.450', '62:03.45' or '03.45' -> seconds."""
    parts = text.strip().replace(',', '.').split(':')
    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + float(part)
    return seconds


@dataclass
class Transcript:
    """A finished transcript read back from its files."""
    segments: List[Segment]
    words: list = field(default_factory=list)      # per segment: its timed words, or None
    meta: dict = field(default_factory=dict)       # what a JSON transcript says about the recording
    speakers: list = field(default_factory=list)   # per segment: speaker number (0 = unknown)

    def labelled(self) -> List[Segment]:
        """The segments, each change of speaker opening with their name."""
        out, prev = [], None
        for i, (s, e, t) in enumerate(self.segments):
            who = self.speakers[i] if i < len(self.speakers) else 0
            out.append((s, e, f"{speaker_label(who, speaker_names(self.meta))}: {t}" if who and who != prev else t))
            prev = who or prev
        return out

    @property
    def timed(self) -> bool:
        return bool(self.segments) and all(start >= 0 for start, _, _ in self.segments)


def _by_format(paths) -> dict:
    found = {}
    for p in map(Path, paths):
        suffix = format_suffix(p)
        fmt = next((k for k, s, _ in FORMATS if s == suffix), None)
        if fmt and p.is_file():
            found.setdefault(fmt, p)
    return found


def word_extras(extras) -> tuple:
    """What a stored timed word has after its text: how sure, and how a second model heard it."""
    return tuple(float(x) for x in extras[:1]) + tuple((int(x[0]), str(x[1])) for x in extras[1:2])


def _transcript_from_json(doc: dict) -> Transcript:
    segs = doc["segments"]
    words = [[(float(w["start"]), float(w["end"]), " " + str(w["word"]))
              + word_extras([w["probability"], *([w["other"]] if "other" in w else [])] if "probability" in w else [])
              for w in s["words"]]
             if s.get("words") else None for s in segs]
    meta = {k: v for k, v in doc.items() if k not in ("text", "segments", "media", "outputs")}
    who = [int(s["speaker_id"]) if isinstance(s.get("speaker_id"), int) else
           int(m.group(1)) if (m := re.match(r"Speaker (\d+)$", str(s.get("speaker", "")))) else 0
           for s in segs]
    return Transcript([(float(s["start"]), float(s["end"]), str(s["text"])) for s in segs],
                      words if any(words) else [], meta, who if any(who) else [])


# --------------------------------------------------------------------------- #
# Review copies: every transcript's timings, kept privately whatever formats were chosen,
# so a finished transcript can always be played along to and corrected.
# --------------------------------------------------------------------------- #
def review_path(media: Path) -> Path:
    key = hashlib.sha1(_norm_path(media).encode("utf-8", "surrogatepass")).hexdigest()[:20]
    return app_data_dir() / "reviews" / f"{key}.json"


def draft_path(media: Path) -> Path:
    """Corrections to *media*'s transcript that aren't saved yet."""
    return review_path(media).with_suffix(".draft.json")


def _norm_path(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def _fingerprint(p: Path) -> list:
    st = Path(p).stat()
    return [st.st_size, st.st_mtime_ns]


def write_review(media: Path, segments: List[Segment], words=None, speakers=None, meta: dict | None = None,
                 outputs=(), path: Path | None = None) -> None:
    """Keep *media*'s timings (lines, words, speakers) with a fingerprint of the transcript files
    they belong to. Never fails a transcription: problems only cost the review copy."""
    try:
        doc = json.loads(render(segments, "json", meta, words, speakers))
        doc["media"] = str(media)
        doc["outputs"] = {_norm_path(p): _fingerprint(p) for p in outputs if Path(p).exists()}
        path = path or review_path(media)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except (OSError, ValueError):
        pass


def load_review(media: Path, outputs, path: Path | None = None) -> Transcript | None:
    """The review copy of *media*'s transcript, unless the transcript files were changed since
    (edited in another program, or transcribed again elsewhere): then None."""
    try:
        doc = json.loads((path or review_path(media)).read_text(encoding="utf-8"))
        listed = doc.get("outputs") or {}
        given = [Path(p) for p in outputs if Path(p).exists()]
        matched = False
        for p in given:
            fp = listed.get(_norm_path(p))
            if fp is not None:
                if _fingerprint(p) != list(fp):
                    return None                       # changed since the review copy was made
                matched = True
        if not matched:                               # renamed since? the same kind and size
            known = {(format_suffix(Path(k)), v[0]) for k, v in listed.items()}
            if not any((format_suffix(p), p.stat().st_size) in known for p in given):
                return None
        return _transcript_from_json(doc)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def load_transcript(paths) -> Transcript | None:
    """Load a finished transcript back from whichever of its files is best: JSON, timestamps,
    SRT, WebVTT, plain text or Word (in that order). Plain text and Word have no timings: their
    paragraphs come back with start = end = -1. Returns None if none of the files can be read."""
    by_fmt = _by_format(paths)
    for fmt in ("json", "time", "srt", "vtt", "txt", "docx"):
        path = by_fmt.get(fmt)
        if path is None:
            continue
        try:
            if fmt == "docx":
                from . import documents
                return Transcript([(-1.0, -1.0, p) for p in documents.read_docx(path)])
            text = path.read_text(encoding="utf-8-sig")
            if fmt == "json":
                return _transcript_from_json(json.loads(text))
            if fmt in ("srt", "vtt"):
                cues = []
                for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
                    lines = [ln for ln in block.strip().split("\n") if ln.strip()]
                    for i, line in enumerate(lines):
                        m = re.match(r"\s*([\d:.,]+)\s*-->\s*([\d:.,]+)", line)
                        if m:
                            body = " ".join(lines[i + 1:]).strip()
                            if body:
                                cues.append((_parse_clock(m.group(1)), _parse_clock(m.group(2)), body))
                            break
                return Transcript(cues)
            if fmt == "time":
                return Transcript([(_parse_clock(m.group(1)), _parse_clock(m.group(2)), m.group(3).strip())
                                   for m in re.finditer(r"^\[([\d:.]+)\s*-->\s*([\d:.]+)\]\s*(.*)$", text, re.M)])
            return Transcript([(-1.0, -1.0, para.strip()) for para in re.split(r"\n\s*\n", text) if para.strip()])
        except (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile):
            continue
    return None


def read_transcript(paths) -> List[Segment] | None:
    """Just the segments of load_transcript()."""
    found = load_transcript(paths)
    return found.segments if found else None


class SaveError(OSError):
    """Some of a transcript's files couldn't be written; the others were."""

    def __init__(self, failed: dict, written: List[Path]):
        super().__init__("; ".join(f"{p.name}: {e.strerror or e}" for p, e in failed.items()))
        self.failed, self.written = failed, written

    @property
    def locked(self) -> bool:
        """Open in another program (Word, usually), rather than a full or missing disk."""
        return all(isinstance(e, PermissionError) for e in self.failed.values())


def save_transcript(paths, segments: List[Segment], words=None, meta: dict | None = None,
                    speakers=None) -> List[Path]:
    """Write an edited transcript back into each of *paths*, every file in its own format.
    Returns the files written (formats that need timings are skipped when there are none).
    Raises SaveError, after trying every file, if some couldn't be written."""
    timed = bool(segments) and all(start >= 0 for start, _, _ in segments)
    texts = [t for _, _, t in segments]
    written, failed = [], {}
    for path in map(Path, paths):
        fmt = next((k for k, s, _ in FORMATS if s == format_suffix(path)), None)
        if fmt is None or (not timed and fmt not in ('txt',) + DOCUMENT_FORMATS):
            continue
        tmp = path.with_name(path.name + '.tmp')
        try:
            if fmt in DOCUMENT_FORMATS:
                from . import documents
                paras = (paragraphs(segments, speakers=speakers, names=speaker_names(meta)).split("\n\n")
                         if timed else texts)
                tmp.write_bytes((documents.docx_bytes if fmt == 'docx' else documents.pdf_bytes)(paras, meta or {}))
            elif fmt == 'txt' and not timed:
                tmp.write_text("\n\n".join(texts) + "\n", encoding='utf-8')
            else:
                tmp.write_text(render(segments, fmt, meta, words, speakers), encoding='utf-8')
            os.replace(tmp, path)
            written.append(path)
        except OSError as exc:
            failed[path] = exc
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
    if failed:
        raise SaveError(failed, written)
    return written


# --------------------------------------------------------------------------- #
# Made-up text
# --------------------------------------------------------------------------- #
# Whisper learned from subtitled videos, so over silence, music or noise it sometimes writes
# their credits and sign-offs, or gets stuck repeating itself.
_CREDITS = re.compile(                    # as a line of their own: people do say "transcribed by" too
    r".*amara\.org|\W*(subtitles? (by|created by)|captions? by|transcri(bed|ption) by|"
    r"sous-titr(es|age) (réalisés|par)|sottotitoli (creati|a cura)|subtítulos (realizados|por)|"
    r"untertitel (im auftrag|von)|legendas pela comunidade|ترجمة نانسي)", re.I)
_SIGN_OFFS = re.compile(
    r"^(thanks? (you )?(so much |very much )?for watching|please (like and )?subscribe|"
    r"don't forget to (like|subscribe)|see you (in the )?next (time|video)|thank you\.?|thanks\.?|you|bye\.?|"
    r"merci d'avoir regardé|gracias por ver|grazie per la visione|danke fürs zuschauen|"
    r"obrigado por assistir|продолжение следует|ご視聴ありがとうございました)[.!]*$", re.I)


def _norm(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def collapse_loops(text: str, most: int = 3) -> str:
    """Cut a phrase repeated more than *most* times in a row down to one occurrence."""
    words = text.split()
    if len(words) <= most:
        return text
    keys = [_norm(w) for w in words]
    out, i = [], 0
    while i < len(words):
        step = 1
        for n in range(1, min(10, (len(words) - i) // (most + 1)) + 1):   # phrases of up to ten words
            unit, reps = keys[i:i + n], 1
            while keys[i + reps * n:i + (reps + 1) * n] == unit:
                reps += 1
            if reps > most and not all(re.sub(r"\W", "", k).isdigit() for k in unit):   # numbers do repeat
                step = reps * n
                break
        out.extend(words[i:i + (n if step > 1 else 1)])
        i += step
    return " ".join(out)


class Guard:
    """Drops text Whisper invents: subtitle credits, sign-offs said over silence, and the same
    line over and over. Ordinary speech passes through untouched."""

    def __init__(self):
        self._last, self._repeats = None, 0

    def clean(self, text: str, no_speech: float = 0.0, logprob: float = 0.0) -> str:
        text = text.strip()
        if not text:
            return ""
        if len(text.split()) <= 15 and _CREDITS.match(text):
            return ""
        unsure = no_speech >= 0.4 or logprob < -1.0
        if unsure and _SIGN_OFFS.match(text):
            return ""
        text = collapse_loops(text)
        key = _norm(text)
        self._repeats = self._repeats + 1 if key and key == self._last else 0
        self._last = key
        # a line said twice is fine, a third time isn't; "Yes." can be said a few times in a row
        most = 5 if len(key.split()) == 1 and not unsure else 2
        return "" if self._repeats >= most else text


class TranscriptWriter:
    """Streams every segment to disk the moment it is produced, so a crash, power
    cut or Stop never loses finished work, then atomically writes the final file.

    Two files are kept while a transcription is in progress:
      * ``<name>.partial.<ext>``  readable text in the chosen format
      * ``<name>.resume.jsonl``   timestamps + text, used to continue after a stop
    """

    def __init__(self, out_path: Path, fmt: str, state_path: Path | None = None,
                 media: Path | None = None, duration: float | None = None,
                 resume: Resume | None = None, extra=(), meta: dict | None = None,
                 partial: Path | None = None, review_media: Path | None = None, chosen: str | None = None):
        """*extra*: further (path, format) pairs written by finish(); *meta* goes into JSON;
        *partial*: where the in-progress copy goes (default: next to *out_path*);
        *review_media*: keep a review copy of the timings for this recording."""
        self.out_path, self.fmt = out_path, fmt
        self.stream_fmt = fmt if fmt not in DOCUMENT_FORMATS else 'txt'   # the in-progress copy's format
        self.extra = list(extra)
        self.meta = meta or {}
        self.partial = partial or partial_path(out_path)
        self.state_path = state_path
        self.segments: List[Segment] = list(resume.segments) if resume else []
        self.words: list = list(resume.words) if resume else []
        self.words += [None] * (len(self.segments) - len(self.words))
        self.speakers = None             # per segment, set once speakers are told apart
        self.review_media = review_media
        out_path.parent.mkdir(parents=True, exist_ok=True)
        self.partial.parent.mkdir(parents=True, exist_ok=True)
        self._f = open(self.partial, 'w', encoding='utf-8')
        for i, (start, end, text) in enumerate(self.segments, 1):   # re-create the readable copy
            self._f.write(_line(i, start, end, text, self.stream_fmt))
        self._f.flush()
        self._state = None
        if state_path is not None:
            head = {'v': 1, 'duration': duration, 'task': self.meta.get('task'), 'chosen': chosen,
                    'language': self.meta.get('language')}
            if media is not None:
                st = media.stat()
                head.update(size=st.st_size, mtime=st.st_mtime, mark=_mark(media, st.st_size))
            # Written afresh, also when continuing: a line cut by a crash would hide all that follows it.
            tmp = state_path.with_name(state_path.name + '.tmp')
            with open(tmp, 'w', encoding='utf-8') as f:
                f.write(json.dumps(head) + '\n')
                for (start, end, text), ws in zip(self.segments, self.words, strict=True):
                    f.write(self._row(start, end, text, ws))
                f.flush()
                os.fsync(f.fileno())           # hours of earlier work may be in it
            os.replace(tmp, state_path)
            self._state = open(state_path, 'a', encoding='utf-8')

    @staticmethod
    def _row(start, end, text, words) -> str:
        row = [start, end, text] + ([[[round(w[0], 3), round(w[1], 3), *w[2:]] for w in words]] if words else [])
        return json.dumps(row, ensure_ascii=False) + '\n'

    @property
    def last_end(self) -> float | None:
        return self.segments[-1][1] if self.segments else None

    def add(self, start: float, end: float, text: str, words: List[Word] | None = None) -> None:
        self.segments.append((start, end, text))
        self.words.append(words or None)
        self._f.write(_line(len(self.segments), start, end, text, self.stream_fmt))
        self._f.flush()
        if self._state is not None:
            self._state.write(self._row(start, end, text, words))
            self._state.flush()

    def _close(self) -> None:
        for f in (self._f, self._state):
            try:
                if f:
                    f.close()
            except Exception:
                pass

    def finish(self) -> Path:
        """Write every requested format atomically; returns the main output file."""
        self._close()
        for path, fmt in [(self.out_path, self.fmt)] + self.extra:
            path.parent.mkdir(parents=True, exist_ok=True)
            if fmt in DOCUMENT_FORMATS:
                from . import documents
                make = documents.docx_bytes if fmt == 'docx' else documents.pdf_bytes
                data = make(paragraphs(self.segments, speakers=self.speakers,
                                       names=speaker_names(self.meta)).split("\n\n"), self.meta)
            else:
                data = render(self.segments, fmt, self.meta, self.words, self.speakers).encode('utf-8')
            tmp = path.with_name(path.name + '.tmp')
            try:
                with open(tmp, 'wb') as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())           # on the disk before the progress file goes
                os.replace(tmp, path)
            except OSError as exc:
                with contextlib.suppress(OSError):
                    tmp.unlink(missing_ok=True)
                if isinstance(exc, PermissionError):
                    raise RuntimeError(f"“{path.name}” can't be written. If it is open in another program, close it "
                                       "there and press Start: everything transcribed so far is kept.") from exc
                raise
        if self.review_media is not None:
            write_review(self.review_media, self.segments, self.words, self.speakers, self.meta,
                         [self.out_path] + [p for p, _ in self.extra])
        self._forget()
        return self.out_path

    def _forget(self) -> None:
        """Removes the progress files. The transcript is safe by now, so one held open by another program
        is no reason to fail; an emptied one is never continued from."""
        for path in filter(None, (self.partial, self.state_path)):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                with contextlib.suppress(OSError):
                    path.write_bytes(b"")

    def abort(self) -> int:
        """Close, keeping the saved progress if there is any. Returns #segments."""
        self._close()
        if not self.segments:
            self._forget()
        return len(self.segments)


# --------------------------------------------------------------------------- #
# Models on disk
# --------------------------------------------------------------------------- #
_MODEL_PATTERNS = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]
_locks: dict = {}                        # model folder -> Lock: one download per folder at a time
_locks_guard = threading.Lock()
_USER_AGENT = {"User-Agent": "Transcriptor (https://github.com/amirusfkhni/Transcriptor)"}


class DownloadCancelled(StopTranscription):
    """The user stopped while a model was downloading (the download resumes next time)."""


def app_data_dir() -> Path:
    """Large per-user data (models). $TRANSCRIPTOR_DATA_DIR, a portable 'data' folder next to
    the .exe, %LOCALAPPDATA%\\Transcriptor, ~/Library/Application Support/Transcriptor on a Mac,
    or ~/.local/share/transcriptor."""
    override = os.environ.get("TRANSCRIPTOR_DATA_DIR")
    if override:
        return Path(override)
    portable = portable_dir()
    if portable:
        return portable
    if sys.platform == "darwin":
        return mac_support_dir()
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "Transcriptor"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "transcriptor"


def mac_support_dir() -> Path:
    """Where a Mac app keeps its settings and downloads: ~/Library/Application Support/Transcriptor."""
    return Path.home() / "Library" / "Application Support" / "Transcriptor"


def portable_dir() -> Path | None:
    """The frozen app is portable when a 'portable.txt' file sits next to the .exe:
    settings and models then live in a 'data' folder beside it."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "portable.txt").exists():
            return exe_dir / "data"
    return None


def default_models_dir() -> Path:
    return app_data_dir() / "models"


def model_dir(name: str, models_dir: Path | None = None) -> Path:
    return Path(models_dir or default_models_dir()) / name


_REQUIRED = ("config.json", "model.bin", "tokenizer.json")
MANIFEST = ".transcriptor.json"          # written once every file of a model is verified


def _has_files(folder: Path) -> bool:
    return all((folder / f).is_file() for f in _REQUIRED)


def _manifest_ok(folder: Path) -> bool:
    """True when the completion record exists and every file still has its recorded size."""
    try:
        files = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))["files"]
        return all((folder / n).stat().st_size == size for n, size in files.items() if size)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def is_downloaded(name: str, models_dir: Path | None = None) -> bool:
    """A complete, verified copy is in Transcriptor's own models folder."""
    d = model_dir(name, models_dir)
    return _has_files(d) and _manifest_ok(d)


def hf_cache_dirs() -> List[Path]:
    """Where the Hugging Face hub keeps downloads. Transcriptor 1.0 (and other faster-whisper
    apps) stored models there, so they can be reused instead of downloaded again."""
    env = os.environ
    dirs = [env.get("HF_HUB_CACHE"), env.get("HUGGINGFACE_HUB_CACHE"),
            env.get("HF_HOME") and str(Path(env["HF_HOME"]) / "hub"),
            env.get("XDG_CACHE_HOME") and str(Path(env["XDG_CACHE_HOME"]) / "huggingface" / "hub"),
            str(Path.home() / ".cache" / "huggingface" / "hub")]
    seen, out = set(), []
    for d in dirs:
        if d and os.path.normcase(os.path.abspath(d)) not in seen:
            seen.add(os.path.normcase(os.path.abspath(d)))
            out.append(Path(d))
    return out


def find_cached_model(name: str) -> Path | None:
    """A complete copy of model *name* in the Hugging Face cache, or None."""
    repo = MODEL_FILES[name][0]
    for cache in hf_cache_dirs():
        root = cache / ("models--" + repo.replace("/", "--"))
        snapshots = root / "snapshots"
        if not snapshots.is_dir():
            continue
        candidates = []
        try:
            ref = (root / "refs" / "main").read_text(encoding="utf-8").strip()
            candidates.append(snapshots / ref)
        except OSError:
            pass
        try:
            candidates += sorted((d for d in snapshots.iterdir() if d.is_dir()),
                                 key=lambda d: d.stat().st_mtime, reverse=True)
        except OSError:
            continue
        for snap in candidates:
            if _has_files(snap):
                return snap
    return None


def locate_model(name: str, models_dir: Path | None = None, language: str | None = None) -> Path | None:
    """Where a usable copy of *name* is: Transcriptor's own folder first, then the shared
    Hugging Face cache. A copy in our folder from before completion records existed counts
    too: if it turns out to be damaged, Engine.load repairs it. *language*: the Telegram model has
    a file for each."""
    if name == 'telegram':
        from . import telegram
        return telegram.folder(models_dir) if telegram.ready(models_dir, language) else None
    d = model_dir(name, models_dir)
    if is_downloaded(name, models_dir) or (_has_files(d) and not (d / MANIFEST).exists()
                                           and not list(d.glob("*.part"))):
        return d
    return find_cached_model(name)


def model_on_disk(name: str, models_dir: Path | None = None, language: str | None = None) -> bool:
    return locate_model(name, models_dir, language) is not None


def folder_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def model_size_mb(name: str) -> int:
    return MODEL_FILES[name][1]


def _lock_for(folder: Path) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(str(folder), threading.Lock())


def delete_model(name: str, models_dir: Path | None = None) -> None:
    """Remove *name* from this computer: Transcriptor's copy and any copy in the shared
    Hugging Face cache (so it really is gone from the list)."""
    d = model_dir(name, models_dir)
    lock = _lock_for(d)
    if not lock.acquire(blocking=False):
        raise RuntimeError("This model is downloading right now.")
    try:
        shutil.rmtree(d, ignore_errors=True)
        cached = find_cached_model(name)
        if cached is not None:
            shutil.rmtree(cached.parent.parent, ignore_errors=True)      # models--org--name
    finally:
        lock.release()


def _hub() -> str:
    return os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")


def _ssl_context():
    """The system's certificates plus certifi's, so a fresh Windows install that has not
    fetched every root certificate yet still connects."""
    import ssl
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return ctx


def _open(url: str, headers: dict | None = None, timeout: float = 30):
    from urllib.request import Request, urlopen
    return urlopen(Request(url, headers={**_USER_AGENT, **(headers or {})}), timeout=timeout,
                   context=_ssl_context() if url.startswith("https") else None)


def _model_files(repo: str) -> List[Tuple[str, int | None, str | None]]:
    """(file name, size in bytes, SHA-256 or None) of the files a model needs, from the hub's
    file listing. Large files (model.bin) are stored with Git LFS, whose id is their SHA-256."""
    from fnmatch import fnmatch
    with _open(f"{_hub()}/api/models/{repo}/tree/main") as r:
        listing = json.loads(r.read().decode("utf-8"))
    files = []
    for entry in listing:
        name = entry.get("path", "")
        if entry.get("type") == "file" and any(fnmatch(name, p) for p in _MODEL_PATTERNS):
            lfs = entry.get("lfs") or {}
            sha = lfs.get("oid") or lfs.get("sha256")
            sha = sha if isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha) else None
            files.append((name, lfs.get("size") or entry.get("size"), sha))
    if not any(n == "model.bin" for n, _, _ in files):
        raise RuntimeError(f"{repo} does not look like a Whisper model")
    return files


def sha256_of(path: Path, cancel: threading.Event | None = None) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise DownloadCancelled
            block = f.read(8 << 20)
            if not block:
                return h.hexdigest()
            h.update(block)


class DownloadError(RuntimeError):
    """A model couldn't be fetched for an everyday reason (no internet, no space); the message says
    what to do about it, so it is shown as it is, not as a fault in the app."""


class IncompleteDownload(ConnectionError):
    """The connection ended before the whole file arrived (the .part file is kept)."""


def _fetch(url: str, dest: Path, on_bytes: Callable[[int], None], cancel: threading.Event | None,
           expected: int | None = None, sha256: str | None = None, on_check=None) -> None:
    """Download *url* to *dest* through a resumable '.part' file.

    The file only gets its real name once its size matches what the server announced (and
    *expected*, the size in the hub's listing). A dropped connection can look like a normal
    end of data -- urllib's read1() just returns b"" -- so the size check is what keeps a
    half-downloaded file from ever being taken for a complete one. A resumed download must
    continue at exactly the right byte, and with *sha256* the finished file must match it:
    a file of the right length with the wrong bytes is thrown away and fetched again."""
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if expected and have > expected:              # can't be right: start this file again
        part.unlink()
        on_bytes(-have)
        have = 0
    if not (expected and have == expected):       # (all of it is here: only the check was missing)
        total = _receive(url, dest, part, have, on_bytes, cancel, expected)
    else:
        total = expected
    size = part.stat().st_size
    if total and size != total:
        raise IncompleteDownload(f"{dest.name}: got {size:,} of {total:,} bytes")
    if expected and size != expected:
        part.unlink()
        on_bytes(-size)
        raise IncompleteDownload(f"{dest.name}: unexpected size {size:,} (should be {expected:,})")
    if sha256:
        if on_check:
            on_check()
        if sha256_of(part, cancel) != sha256:
            part.unlink()
            on_bytes(-size)
            raise IncompleteDownload(f"{dest.name} arrived damaged; downloading it again")
    _move(part, dest)


def _receive(url, dest, part, have, on_bytes, cancel, expected) -> int | None:
    """The transfer itself: what is missing of *part*, from byte *have* on. Returns the size the whole
    file should have, if the server says."""
    from urllib.error import HTTPError
    try:
        resp = _open(url, {"Range": f"bytes={have}-"} if have else None, timeout=60)
    except HTTPError as exc:
        if exc.code != 416 or not have:
            raise
        m = re.search(r"/(\d+)\s*$", (exc.headers or {}).get("Content-Range") or "")
        if not expected and (not m or int(m.group(1)) == have):       # nothing after it: it is complete
            return have
        part.unlink(missing_ok=True)                                  # longer than the file there is now
        on_bytes(-have)
        raise IncompleteDownload(f"{dest.name}: the server couldn't continue it; starting it again") from exc
    with resp:
        total = expected
        if resp.status == 206:                    # "Content-Range: bytes 1000-1999/2000"
            rng = resp.headers.get("Content-Range", "")
            start = re.match(r"\s*bytes\s+(\d+)-", rng)
            if start and int(start.group(1)) != have:     # resumed in the wrong place
                part.unlink(missing_ok=True)
                on_bytes(-have)
                raise IncompleteDownload(f"{dest.name}: the server resumed at the wrong position")
            m = re.search(r"/(\d+)\s*$", rng)
            total = int(m.group(1)) if m else total
        else:
            if have:                              # the server ignored the range: start over
                on_bytes(-have)
                have = 0
            length = resp.headers.get("Content-Length")
            total = int(length) if length and length.isdigit() else total
        with open(part, "ab" if have else "wb") as f:
            while True:
                if cancel is not None and cancel.is_set():
                    raise DownloadCancelled
                chunk = resp.read1(256 << 10)    # whatever has arrived: smooth progress, quick Stop
                if not chunk:
                    break
                f.write(chunk)
                on_bytes(len(chunk))
            f.flush()
            os.fsync(f.fileno())                 # on the disk before it gets its real name
    return total


def _move(src: Path, dst: Path, tries: int = 8) -> None:
    """os.replace, for a file just written: an antivirus may still be reading it for a moment."""
    for n in range(tries):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if n == tries - 1:
                raise
            time.sleep(0.25 * (n + 1))


def _retryable(exc: BaseException) -> bool:
    """Network trouble worth another try (not 'file not found' or 'no disk space')."""
    from http.client import HTTPException
    from urllib.error import HTTPError
    if isinstance(exc, HTTPError):
        return exc.code >= 500 or exc.code in (408, 429)
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == 28:     # disk full
        return False
    return isinstance(exc, (OSError, HTTPException))


RETRY_DELAYS = (2, 4, 8, 15)              # seconds: rides out a Wi-Fi switch or a short outage


def _with_retries(action, cancel: threading.Event | None, on_retry=None, moved: Callable[[], int] | None = None):
    """Run *action*, retrying network errors with growing pauses (Stop still works). With *moved*
    (bytes so far), an attempt that got further starts the count again: a weak connection that
    keeps dropping still finishes a big download."""
    attempt = 0
    while True:
        before = moved() if moved else 0
        try:
            return action()
        except StopTranscription:
            raise
        except Exception as exc:
            if moved and moved() > before + (1 << 20):
                attempt = 0
            delay = RETRY_DELAYS[attempt] if attempt < len(RETRY_DELAYS) else None
            if delay is None or not _retryable(exc):
                raise
            attempt += 1
            if on_retry:
                on_retry(attempt, delay, exc)
            end = time.monotonic() + delay
            while time.monotonic() < end:
                if cancel is not None and cancel.is_set():
                    raise DownloadCancelled from None
                time.sleep(0.2)


def _need_space(folder: Path, size: int) -> None:
    """Stop before a download that can't fit (*size* bytes still to come), not at 95% of it."""
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return
    if size and free < size + (200 << 20):
        raise OSError(28, f"No space left on device: {free >> 20} MB free, {(size >> 20) + 200} MB needed")


def _friendly_download_error(name: str, exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    low = text.lower()
    if isinstance(exc, ConnectionError) or any(w in low for w in (
            "connect", "resolve", "timed out", "timeout", "network", "proxy", "offline", "ssl",
            "max retries", "getaddrinfo", "incomplete")):
        return (f"Could not download the {model_label(name)} model ({model_size_mb(name)} MB). Check your internet "
                "connection and try again. A model is only downloaded once; after that "
                "Transcriptor works fully offline.")
    if "no space" in low or "errno 28" in low:
        return (f"Not enough disk space to download the {model_label(name)} model ({model_size_mb(name)} MB). "
                "Free some space, or choose a smaller model or another models folder in Settings.")
    return f"Could not download the {model_label(name)} model: {text}"


def download_model(name: str, models_dir: Path | None = None,
                   progress: Callable[[int, int], None] | None = None,
                   cancel: threading.Event | None = None, repair: bool = False,
                   on_retry=None, on_check=None, language: str | None = None) -> Path:
    """Make sure model *name* is on disk and return its folder.

    The few files a model consists of are fetched straight from the Hugging Face hub into
    '.part' files: progress is exact, Stop takes effect within a second, and an interrupted
    download continues where it left off. Network errors are retried with growing pauses.
    Every file is checked against the hub's listing (size, and SHA-256 for model.bin); only
    then is the completion record written. *repair*: the copy on disk failed to load, so
    re-check it and replace what is wrong. *on_check* is called before a checksum is computed.
    If the same model is already downloading (say, from the model manager), this waits for
    that download instead of starting another."""
    if name == 'telegram':
        from . import telegram
        return telegram.download(models_dir, language or 'en', progress, cancel, on_retry, on_check)
    target = model_dir(name, models_dir)
    if is_downloaded(name, models_dir) and not repair:
        return target
    repo, size_mb = MODEL_FILES[name]
    lock = _lock_for(target)
    while not lock.acquire(timeout=0.4):          # someone else is downloading it
        if progress:
            progress(min(folder_size(target), size_mb << 20), size_mb << 20)
        if cancel is not None and cancel.is_set():
            raise DownloadCancelled
    try:
        if is_downloaded(name, models_dir) and not repair:
            return target
        try:
            target.mkdir(parents=True, exist_ok=True)
            (target / MANIFEST).unlink(missing_ok=True)
            try:
                files = _with_retries(lambda: _model_files(repo), cancel, on_retry)
            except StopTranscription:
                raise
            except Exception:
                if _has_files(target) and not repair:    # offline, but an older complete-looking copy
                    return target
                raise
            for fname, size, sha in files:               # check what is already there
                path, part = target / fname, target / (fname + ".part")
                if path.exists() and size and path.stat().st_size != size:
                    if path.stat().st_size < size and not part.exists():
                        os.replace(path, part)           # a cut-off copy: resume it
                    else:
                        path.unlink()
                elif path.exists() and repair and fname == "model.bin":
                    # Right size but it would not load: keep it only if its checksum is right.
                    if sha:
                        if on_check:
                            on_check()
                        if sha256_of(path, cancel) != sha:
                            path.unlink()
                    else:
                        path.unlink()
            total = sum(size or 0 for _, size, _ in files) or size_mb << 20
            done = [sum((target / n).stat().st_size for n, _, _ in files if (target / n).exists())
                    + sum((target / (n + ".part")).stat().st_size for n, _, _ in files
                          if (target / (n + ".part")).exists())]

            def on_bytes(n):
                done[0] += n
                if progress:
                    progress(min(done[0], total), total)

            on_bytes(0)
            _need_space(target, total - done[0])
            for fname, size, sha in sorted(files, key=lambda f: f[0] == "model.bin"):
                if not (target / fname).exists():
                    url = f"{_hub()}/{repo}/resolve/main/{fname}"
                    _with_retries(lambda u=url, f=fname, sz=size, h=sha:
                                  _fetch(u, target / f, on_bytes, cancel, sz, h, on_check),
                                  cancel, on_retry, lambda: done[0])
            (target / MANIFEST).write_text(json.dumps(
                {"repo": repo, "files": {f: s for f, s, _ in files},
                 "sha256": {f: h for f, _, h in files if h}}, indent=1), encoding="utf-8")
        except StopTranscription:
            raise
        except Exception as exc:
            raise DownloadError(_friendly_download_error(name, exc)) from exc
        if not is_downloaded(name, models_dir):
            raise DownloadError(f"The {model_label(name)} model download is incomplete. Please try again.")
        return target
    finally:
        lock.release()


def hub_files(repo: str, names) -> List[Tuple[str, int | None, str | None]]:
    """(file name, size, SHA-256 or None) of the named files of a hub repository."""
    deep = "?recursive=true" if any("/" in n for n in names) else ""
    with _open(f"{_hub()}/api/models/{repo}/tree/main{deep}") as r:
        listing = {e.get("path"): e for e in json.loads(r.read().decode("utf-8")) if e.get("type") == "file"}
    out = []
    for name in names:
        entry = listing.get(name)
        if entry is None:
            raise RuntimeError(f"{repo} has no file {name}")
        lfs = entry.get("lfs") or {}
        sha = lfs.get("oid") or lfs.get("sha256")
        sha = sha if isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha) else None
        out.append((name, lfs.get("size") or entry.get("size"), sha))
    return out


def files_ready(target: Path) -> bool:
    """Has download_files() finished *target* (and are its files still whole)?"""
    return _manifest_ok(target)


def download_files(repo: str, names, target: Path, progress: Callable[[int, int], None] | None = None,
                   cancel: threading.Event | None = None, on_retry=None, on_check=None, revision: str = 'main',
                   known: list | None = None) -> Path:
    """Fetch the named files of a hub repository into *target*, the same careful way as the
    speech models: resumable, retried, size- and checksum-verified, then marked complete.
    *known*: what hub_files() would say about them, when that is certain (a fixed *revision*)."""
    if files_ready(target):
        return target
    lock = _lock_for(target)
    with lock:
        if files_ready(target):
            return target
        target.mkdir(parents=True, exist_ok=True)
        files = known or _with_retries(lambda: hub_files(repo, names), cancel, on_retry)
        total = sum(size or 0 for _, size, _ in files)
        done = [0]

        def on_bytes(n):
            done[0] += n
            if progress:
                progress(max(done[0], 0), total)

        _need_space(target, total - folder_size(target))
        for name, size, sha in files:
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and size and path.stat().st_size == size:
                on_bytes(size)
                continue
            path.unlink(missing_ok=True)
            part = path.with_name(path.name + ".part")
            if part.exists():
                on_bytes(part.stat().st_size)
            url = f"{_hub()}/{repo}/resolve/{revision}/{name}"
            _with_retries(lambda u=url, p=path, n=size, h=sha: _fetch(u, p, on_bytes, cancel, n, h, on_check),
                          cancel, on_retry, lambda: done[0])
        (target / MANIFEST).write_text(json.dumps({"repo": repo, "files": {n: s for n, s, _ in files}}),
                                       encoding="utf-8")
    return target


def auto_threads() -> int:
    """About one thread per physical core: more only adds contention."""
    from .macos import fast_cores
    return max(4, min(16, fast_cores() or (os.cpu_count() or 8) // 2))


# --------------------------------------------------------------------------- #
# Audio
# --------------------------------------------------------------------------- #
SAMPLE_RATE = 16000


SILENT = 1e-3                 # quieter than this on average (-60 dB): there may be sound elsewhere in the file


def decode_audio(media: Path, sampling_rate: int = SAMPLE_RATE, report: dict | None = None, stopped=None):
    """Any audio or video file -> mono float32 samples at 16 kHz (what Whisper expects).

    Usually its first sound track, with the channels mixed. When that is silent, the sound is looked for
    in each channel (two that are opposites cancel out when mixed) and in the other tracks (screen
    recorders keep the microphone in one of its own). *report* gets 'tracks', how many there are, and
    'track', the one used, from 1. *stopped*() is asked now and then; True ends it (StopTranscription)."""
    report = {} if report is None else report
    out = _decode(media, sampling_rate, report, stopped)
    report['track'], loudest = 1, _loudness(out)
    if not len(out) and report['tracks'] == 1:
        raise RuntimeError("There is no sound in this file: nothing was recorded in it.")
    if loudest >= SILENT:
        return out
    for track in range(report['tracks']):
        channels = report['channels'] if track == 0 else 1
        for channel in ([None] if track else []) + ([0, 1] if channels > 1 else []):
            other: dict = {}
            sound = _decode(media, sampling_rate, other, stopped, track, channel)
            loudness = _loudness(sound)
            if loudness > max(4 * loudest, 1e-4):
                out, loudest = sound, loudness
                report.update(lost=other['lost'], track=track + 1)
    return out


def _loudness(sound) -> float:
    import numpy as np
    return float(np.sqrt(np.dot(sound, sound) / len(sound))) if len(sound) else 0.0


def _unreadable(media: Path, exc) -> RuntimeError:
    """Why a recording can't be opened, in plain words."""
    try:
        if not os.path.exists(media):
            text = "This file can't be found any more. If it is on a USB stick or a network drive, connect it again."
        elif os.path.getsize(media) == 0:
            text = "This file is empty (0 bytes). It may not have been copied or downloaded completely."
        elif isinstance(exc, PermissionError):
            text = ("This file can't be opened: it may be in use by another program, or you may not have permission "
                    "to read it.")
        else:
            why = getattr(exc, 'strerror', None) or exc
            text = f"Can't read this file. It may be damaged, or not an audio or video file. ({why})"
    except OSError:
        text = "This file can't be reached just now."
    return RuntimeError(text)


def _decode(media: Path, sampling_rate: int, report: dict, stopped=None, track: int = 0, channel: int | None = None):
    """One sound track as mono float32 samples: its channels mixed, or just one of the first two.

    Every sound stays at its own time: where the file has none (a video whose sound starts late, a
    damaged stretch) there is silence. *report* gets 'lost', the seconds damage has cost, 'tracks' and 'channels'.

    Mirrors faster_whisper.decode_audio, which passes ``metadata_errors=`` to av.open():
    PyAV 15+ no longer accepts that argument, so every file failed with
    "open() got an unexpected keyword argument 'metadata_errors'". Decoding here keeps
    working with old and new PyAV alike."""
    import gc

    import av
    import numpy as np

    try:
        try:
            container = av.open(str(media), mode="r", metadata_errors="ignore")
        except TypeError:
            container = av.open(str(media), mode="r")
    except av.error.FFmpegError as exc:
        raise _unreadable(media, exc) from exc
    chunks, fifo, resampler, kind = [], None, None, None
    at, bad, lost = 0.0, 0, 0.0                    # seconds written; damaged packets since; seconds they cost

    def flush(end=False):
        if fifo is not None and fifo.samples:
            _resample_into(chunks, resampler, fifo.read(), channel)
        if end and resampler is not None:
            _resample_into(chunks, resampler, None, channel)

    with container:
        if not container.streams.audio:
            raise RuntimeError("This file has no audio track.")
        stream = container.streams.audio[track]
        report.update(tracks=len(container.streams.audio), channels=stream.codec_context.channels or 1)
        begin = (container.start_time or 0) / 1e6
        longest = container.duration / 1e6 + 1 if container.duration else 0
        broken = 0
        packets = container.demux(stream)
        while True:
            if stopped is not None and stopped():
                raise StopTranscription
            try:
                packet = next(packets)
                broken = 0
            except StopIteration:
                break
            except av.error.EOFError:
                break
            except av.error.FFmpegError:           # damage between packets: read on after it
                bad, broken = bad + 1, broken + 1
                if broken > 200:
                    break
                packets = container.demux(stream)
                continue
            try:
                frames = packet.decode()
            except av.error.FFmpegError:           # a damaged packet: skip it, keep the rest
                bad += 1
                continue
            for frame in frames:
                gap = frame.time - begin - at if frame.time is not None else 0.0
                if 0.2 < gap and at + gap <= longest:
                    flush()
                    chunks.append(np.zeros(int(gap * sampling_rate), dtype=np.int16))
                    at += gap
                    lost += gap if bad else 0.0
                bad = 0
                if kind != (frame.format.name, frame.layout.name, frame.sample_rate):
                    flush(end=True)                # the first sound, or files of two kinds joined together
                    kind = (frame.format.name, frame.layout.name, frame.sample_rate)
                    fifo = av.audio.fifo.AudioFifo()
                    resampler = av.audio.resampler.AudioResampler(
                        format="s16p", layout="mono" if channel is None else "stereo", rate=sampling_rate)
                at += frame.samples / frame.sample_rate
                frame.pts = None
                fifo.write(frame)
                if fifo.samples >= 500_000:
                    flush()
        flush(end=True)
    if longest and longest - 1 - at > 0.5:
        if not os.path.exists(media):              # its drive was taken out half-way: not a short recording
            raise _unreadable(media, None)
        lost += longest - 1 - at if bad else 0.0   # nothing readable after the last damage
    report['lost'] = lost
    resampler = fifo = None
    gc.collect()                                   # PyAV resamplers hold memory until collected
    out = np.empty(sum(map(len, chunks)), dtype=np.float32)
    n = 0
    for i, chunk in enumerate(chunks):             # let go of each part as it is copied: hours of sound are big
        out[n:n + len(chunk)] = chunk
        n += len(chunk)
        chunks[i] = None
    out /= 32768.0
    return out


def _resample_into(chunks: list, resampler, frame, channel: int | None = None) -> None:
    for out in resampler.resample(frame):
        chunks.append(out.to_ndarray()[channel or 0].copy())


# --------------------------------------------------------------------------- #
# Model wrapper
# --------------------------------------------------------------------------- #
# Messages that mean "the GPU path is unusable" (missing CUDA libraries, too little memory ...).
_GPU_ERRORS = ('cublas', 'cudnn', 'cuda', 'out of memory', 'nvrtc', 'gpu')


def looks_like_damaged_model(exc: BaseException) -> bool:
    """CTranslate2's complaints about a cut-off or corrupt model file, such as
    "File model.bin is incomplete: failed to read a buffer of size ..."."""
    low = str(exc).lower()
    return any(w in low for w in ("is incomplete", "failed to read", "corrupt", "unable to open file",
                                  "unexpected end of file", "invalid model", "payload size",
                                  "invalid payload", "variable '", "unsupported model",
                                  "failed to load", "unable to load", "model.bin", "vocabulary",
                                  "tokenizer.json", "config.json", "unexpected eof"))


def looks_like_gpu_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(word in text for word in _GPU_ERRORS)


# How the model is kept on the graphics card: full size first, then in half the memory; older cards know
# only the last.
GPU_TYPES = ('float16', 'int8_float16', 'int8_float32')


def looks_like_no_memory(exc: BaseException) -> bool:
    low = str(exc).lower()
    return isinstance(exc, MemoryError) or any(w in low for w in ('out of memory', 'bad_alloc', 'bad allocation',
                                                                  'unable to allocate', 'failed to allocate'))


def _worth_smaller(exc: BaseException) -> bool:
    """Might the card manage a smaller kind of numbers? (It is full, or doesn't know this kind.)"""
    return looks_like_no_memory(exc) or 'compute type' in str(exc).lower()


def gpu_available() -> bool:
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


class Engine:
    """Lazily loads a faster-whisper model and keeps it between batches.

    A GPU is only used if it passes a real test run; otherwise (missing CUDA libraries,
    too little video memory, ...) the engine quietly uses the CPU instead."""

    def __init__(self):
        self._model = None
        self._key = None               # (name, device preference, threads, models folder)
        self.device = None             # e.g. 'cpu/int8', 'cuda/float16' or 'graphics/<the chip>'
        self.gpu_note = ""             # why the GPU was not used, if it was skipped
        self.allow_gpu = True
        self.stopped = None            # asked while a recording is read: True ends it at once
        self._graphics = self._cancel = None    # the graphics chip's helper (graphics.py); stops its start

    @property
    def on_gpu(self) -> bool:
        return bool(self.device and self.device.startswith('cuda'))

    @property
    def loaded_model(self) -> str | None:
        return self._key[0] if self._model is not None and self._key else None

    def load(self, name: str, device: str = 'auto', threads: int = 0, models_dir: Path | None = None,
             progress=None, cancel=None, on_retry=None, on_check=None, language: str | None = None) -> None:
        if name == 'telegram':
            return self._load_telegram(threads, models_dir, language, progress=progress, cancel=cancel,
                                       on_retry=on_retry, on_check=on_check)
        key = (name, device, threads, str(models_dir or ''))
        if self._key == key and self._model is not None:
            return
        self.unload()
        self._cancel = cancel
        path = self._resolve(name, models_dir, progress, cancel, on_retry, on_check)
        threads = threads or auto_threads()
        try:
            self._load_from(path, key, device, threads)
        except Exception as exc:
            if not looks_like_damaged_model(exc) or looks_like_gpu_error(exc):
                raise
            # A cut-off or corrupt copy (say, a download interrupted by an older version).
            # Use a good copy from the shared Hugging Face cache if there is one; otherwise
            # check our copy against the hub, fetch what is wrong, and try once more.
            cached = find_cached_model(name)
            if cached is not None and str(cached) != str(path):
                try:
                    self._load_from(str(cached), key, device, threads)
                    return
                except Exception as again:
                    if not looks_like_damaged_model(again):
                        raise
            path = str(download_model(name, models_dir, progress, cancel, repair=True, on_retry=on_retry,
                                      on_check=on_check))
            self._load_from(path, key, device, threads)

    def _load_telegram(self, threads, models_dir, language, **fetching) -> None:
        """Telegram's model: a file for each language, fetched now when *language* is known, else when
        it has been heard. Runs on the processor, which is quick enough."""
        from . import telegram
        key = (telegram.NAME, 'cpu', threads, str(models_dir or ''))
        if self._key != key or self._model is None:
            self.unload()
            self._set(telegram.Model(models_dir, threads), key, 'cpu/int4')
        self.gpu_note, self._model.fetching = "", fetching
        self._model.fetch(language)

    def _load_from(self, path, key, device, threads) -> None:
        self.gpu_note = ""
        if device not in ('cpu', 'graphics') and self.allow_gpu and self._gpu_present():
            for compute in GPU_TYPES:
                model = None
                try:
                    model = self._create(path, 'cuda', compute, threads)
                    self._probe(model)                   # a real run: finds missing DLLs now
                    self._set(model, key, f'cuda/{compute}')
                    return
                except Exception as exc:
                    if looks_like_damaged_model(exc) and not looks_like_gpu_error(exc):
                        raise                            # not the graphics card's fault
                    self.gpu_note = self.gpu_note or (str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__)
                    if not _worth_smaller(exc):          # a missing library: it would be missing again
                        break
            model = None                                 # its memory goes before the processor takes over
        elif device == 'cuda':
            self.gpu_note = "No compatible NVIDIA graphics card was found"
        self._set(self._create(path, 'cpu', 'int8', threads), key, 'cpu/int8')
        if device == 'graphics':
            from . import graphics
            self._graphics = graphics.attach(self, self._model, path, threads, self._cancel)

    def unload(self) -> None:
        """Free the model's memory (it is loaded again on the next run)."""
        if self.loaded_model == 'telegram':
            self._model.close()                          # a program of its own
        self._model, self._key = None, None
        if self._graphics is not None:
            self._graphics.close()
            self._graphics = None

    def use_cpu(self) -> None:
        """Switch to the CPU for good (used when the GPU fails part-way through)."""
        key = self._key
        self.allow_gpu = False
        self.unload()
        if key:
            name, _device, threads, models_dir = key
            self.load(name, 'cpu', threads, Path(models_dir) if models_dir else None)

    @staticmethod
    def _resolve(name, models_dir, progress, cancel, on_retry=None, on_check=None) -> str:
        """A copy already on this computer (ours or the shared Hugging Face cache), or a fresh download."""
        found = locate_model(name, models_dir)
        return str(found) if found else str(download_model(name, models_dir, progress, cancel,
                                                           on_retry=on_retry, on_check=on_check))

    @staticmethod
    def _gpu_present() -> bool:
        return gpu_available()

    @staticmethod
    def _create(model_path, device, compute, threads=0):
        from faster_whisper import WhisperModel  # heavy import, do it lazily
        return WhisperModel(model_path, device=device, compute_type=compute, cpu_threads=threads)

    @staticmethod
    def _probe(model) -> None:
        """Transcribe one second of silence: exercises the whole GPU stack."""
        import numpy as np
        segments, _ = model.transcribe(np.zeros(16000, dtype=np.float32), language='en',
                                       beam_size=1, without_timestamps=True)
        list(segments)

    def _set(self, model, key, device):
        self._model, self._key, self.device = model, key, device

    def transcribe(self, media: Path, language: str | None, vad: bool, start: float = 0.0,
                   beam_size: int = 5, prompt: str = '', task: str = 'transcribe',
                   words: bool = False, guard: bool = False, denoise: bool = False):
        """Returns (lazy segment iterator, info). Audio is decoded once.

        With *start* > 0 transcription begins at that second; segment times stay
        relative to the whole file. (faster-whisper ignores VAD for such a run.)
        *words*: time every word. *guard*: decode each window afresh, so one mistake can't
        start a loop, and skip text found in long silences.

        Long recordings are transcribed in parts of about PART_SECONDS, cut at a quiet moment:
        faster-whisper analyses everything it is given at once, which for a 90-minute lecture
        needs well over a gigabyte of memory in one block."""
        from .telegram import ONLY_HERE
        if task == 'translate' and language in ONLY_HERE:
            raise RuntimeError(f"No model here can write {LANGUAGE_NAMES[language]} in English while it listens. Choose "
                               "“Same language” in Settings and translate the finished transcript.")
        extra = {}
        if guard:
            extra['condition_on_previous_text'] = False
            if words:
                extra['hallucination_silence_threshold'] = 2.0
        if prompt.strip():
            # Without the previous text, the prompt is only remembered as hotwords (every window).
            extra['hotwords' if guard or self.loaded_model == 'telegram' else 'initial_prompt'] = prompt.strip()
        self.damage = {}
        self.last_audio = audio = decode_audio(media, report=self.damage, stopped=self.stopped)   # kept for telling speakers apart
        if denoise:
            from .denoise import reduce_noise
            audio = reduce_noise(audio)
        options = dict(beam_size=beam_size, vad_filter=vad, task=task if task in TASKS else 'transcribe',
                       word_timestamps=words, **extra)
        parts = [(a, b) for a, b in split_points(audio) if b / SAMPLE_RATE > start + 0.05]
        if not parts:                                    # resuming at the very end
            parts = [(max(len(audio) - SAMPLE_RATE, 0), len(audio))]
        first_a, first_b = parts[0]
        offset = first_a / SAMPLE_RATE
        clip = {'clip_timestamps': [float(start - offset)]} if start > offset else {}
        segments, info = self._model.transcribe(audio[first_a:first_b], language=language, **options, **clip)
        info = _with_duration(info, len(audio) / SAMPLE_RATE)
        if len(parts) == 1 and offset == 0:
            return segments, info
        language = language or info.language             # one language for the whole recording

        def all_parts():
            yield from _shifted(segments, offset)
            for a, b in parts[1:]:
                more, _ = self._model.transcribe(audio[a:b], language=language, **options)
                yield from _shifted(more, a / SAMPLE_RATE)
        return all_parts(), info


def said_before(engine, prompt: str, said: str) -> dict:
    """How to tell the engine's model the names to expect and what was *said* just before, when a
    recording comes in small pieces."""
    if getattr(engine, 'loaded_model', None) == 'telegram':            # it takes only names
        return {'hotwords': prompt.strip() or None}
    return {'initial_prompt': " ".join(p for p in (prompt.strip(), said.strip()) if p) or None}


PART_SECONDS = 600            # long recordings are transcribed ten minutes at a time
PART_SEARCH = 15              # looking this far either side of the cut for a quiet moment


def split_points(audio, part: float = PART_SECONDS, search: float = PART_SEARCH) -> List[Tuple[int, int]]:
    """Sample ranges of about *part* seconds covering *audio*, each cut at the quietest
    50 ms within *search* seconds of the nominal boundary, so no word is cut in half."""
    import numpy as np
    n, size = len(audio), int(part * SAMPLE_RATE)
    if n <= size * 1.5:
        return [(0, n)]
    cuts, at = [0], size
    hop = SAMPLE_RATE // 20
    while at < n - size // 2:
        lo, hi = max(at - int(search * SAMPLE_RATE), cuts[-1] + hop), min(at + int(search * SAMPLE_RATE), n - hop)
        window = np.asarray(audio[lo:hi], dtype=np.float32)
        frames = len(window) // hop
        if frames:
            energy = (window[:frames * hop].reshape(frames, hop) ** 2).mean(axis=1)
            at = lo + int(energy.argmin()) * hop + hop // 2
        cuts.append(at)
        at += size
    cuts.append(n)
    return list(zip(cuts[:-1], cuts[1:], strict=True))


def _shifted(segments, offset: float):
    """faster-whisper segments with their (and their words') times moved by *offset* seconds."""
    from dataclasses import replace
    for seg in segments:
        if not offset:
            yield seg
            continue
        moved = [replace(w, start=w.start + offset, end=w.end + offset) for w in seg.words] if seg.words else seg.words
        yield replace(seg, start=seg.start + offset, end=seg.end + offset, words=moved)


def _with_duration(info, duration: float):
    """The info of the first part, but with the whole recording's length."""
    from dataclasses import is_dataclass, replace
    if info is None:
        return info
    if is_dataclass(info):
        return replace(info, duration=duration)
    info.duration = duration
    return info


# --------------------------------------------------------------------------- #
# Batch runner
# --------------------------------------------------------------------------- #
def plain_problem(exc: BaseException, media: Path, folder: Path, model: str = '') -> str:
    """What went wrong with *media*, and what to do about it. *folder*: where its transcript goes."""
    kept = "Everything transcribed so far is kept."
    if looks_like_no_memory(exc):
        smaller = "choose a smaller model" if model not in ('tiny', 'base') else "split the recording"
        return (f"This computer ran out of memory{f' with the {model_label(model)} model' if model else ''}. Close other "
                f"programs, or {smaller}, and press Start again. {kept}")
    if not isinstance(exc, OSError):
        return str(exc) or type(exc).__name__
    if exc.errno == errno.ENOSPC or getattr(exc, 'winerror', None) in (39, 112):
        return f"The disk is full, so the transcript can't be saved in “{folder}”. Free some space and press Start. {kept}"
    if not os.path.exists(media):
        return "This file can't be found any more. If it is on a USB stick or a network drive, connect it again."
    if not os.path.isdir(folder):
        return (f"The folder “{folder}” can't be reached. If it is on a USB stick or a network drive, connect it again; "
                "otherwise choose another folder to save in.")
    if exc.errno == errno.ENAMETOOLONG or (sys.platform == 'win32' and len(str(exc.filename or '')) > 250):
        return ("The name of the file and its folders together are too long to save the transcript. Shorten the file's "
                "name, or choose another folder to save in.")
    if isinstance(exc, PermissionError) or exc.errno == errno.EROFS:
        return f"Transcriptor isn't allowed to save in “{folder}”. Choose another folder to save in and press Start."
    return f"The transcript can't be saved in “{folder}”: {exc.strerror or exc}."


def _check_folder(folder: Path) -> None:
    """Fails now if nothing can be written there, not after minutes of work."""
    folder.mkdir(parents=True, exist_ok=True)
    probe = folder / f".transcriptor-{uuid.uuid4().hex[:8]}.tmp"
    with contextlib.suppress(OSError):
        with open(probe, 'wb'):
            pass
        probe.unlink()
        return
    with open(probe, 'wb'):                    # once more: a folder just synced or scanned can refuse once
        pass
    probe.unlink(missing_ok=True)


class FileCancelled(Exception):
    """The file being transcribed was removed from the queue."""


class JobQueue:
    """Thread-safe, editable work queue.

    The UI may call set_pending()/cancel() at any moment while the worker
    thread is calling pop(), so files can be added, removed and reordered
    mid-run. Each path is handed out at most once per queue, so a stale UI
    list can never cause a file to be transcribed twice.
    """

    def __init__(self, files=()):
        self._lock = threading.Lock()
        self._pending: List[Path] = list(files)
        self._taken = set()
        self._current: Path | None = None
        self._cancel = False

    def set_pending(self, files) -> None:
        """Replace the waiting list (order = processing order)."""
        with self._lock:
            self._pending = [f for f in files if f not in self._taken]

    def pop(self) -> Path | None:
        with self._lock:
            if not self._pending:
                self._current = None
                return None
            self._current = self._pending.pop(0)
            self._taken.add(self._current)
            self._cancel = False
            return self._current

    def remaining(self) -> int:
        with self._lock:
            return len(self._pending)

    def cancel(self, path: Path) -> None:
        """Abort *path* if it is the file being transcribed right now."""
        with self._lock:
            if path == self._current:
                self._cancel = True

    @property
    def cancelled(self) -> bool:
        with self._lock:
            return self._cancel


Emit = Callable[..., None]


def _label_speakers(settings: Settings, writer: TranscriptWriter, engine, media: Path, emit: Emit,
                    stop: threading.Event) -> None:
    """Tell the speakers apart and attach their numbers to the writer's segments. Problems only
    cost the labels, never the transcript."""
    from . import speakers
    stopped = getattr(engine, 'stopped', None) or stop.is_set
    if not speakers.available():
        emit('file_note', media=media, text="Speaker labels need the speaker library, which isn't installed.")
        return
    try:
        if not speakers.models_ready():
            speakers.ensure_models(lambda d, t: emit('speaker_download', done=d, total=t), stop)
        emit('diarizing', media=media, pct=0.0)
        audio = getattr(engine, 'last_audio', None)
        if audio is None:
            audio = decode_audio(media)
        turns = speakers.diarize_apart(audio, settings.speakers,
                                       lambda f: emit('diarizing', media=media, pct=f * 100), stopped)
    except StopTranscription:
        raise
    except Exception as exc:
        why = exc
        if 'load model' in str(exc).lower():               # damaged on the disk since it was checked
            why = "their models were damaged. They are downloaded again the next time."
            for file in speakers.models_dir().glob('*.onnx'):
                with contextlib.suppress(OSError):
                    file.unlink()
        emit('file_note', media=media, text=f"Speaker labels were skipped: {why}")
        return
    if stopped():
        raise StopTranscription
    writer.segments, writer.words = speakers.split_by_voice(writer.segments, writer.words, turns)
    writer.speakers = speakers.assign(writer.segments, turns)
    found = len(set(writer.speakers) - {0})
    named = _suggest_names(writer, audio, turns, stopped) if settings.voices and found else 0
    known = f" {named} recognised by voice: please check." if named else ""         # no names: this is logged
    emit('file_note', media=media, text=f"{found} speaker{'s' if found != 1 else ''} found.{known}" if found
         else "No speakers could be told apart in this recording.")


def _suggest_names(writer: TranscriptWriter, audio, turns, stopped: Callable[[], bool]) -> int:
    """Name the speakers whose voice is remembered, as suggestions. Returns how many."""
    from . import voices
    try:
        names = voices.recognise(audio, turns, writer.segments, writer.speakers, stopped)
    except StopTranscription:
        raise
    except Exception:                                      # only a convenience: never in the way
        return 0
    if names:
        writer.meta['speaker_names'] = {str(n): name for n, name in sorted(names.items())}
        writer.meta['speaker_guesses'] = [str(n) for n in sorted(names)]
    return len(names)


def run_batch(settings: Settings, jobs: JobQueue, emit: Emit, stop: threading.Event,
              engine: Engine | None = None, make_online=None) -> None:
    """Work through *jobs* until it is empty (including files added meanwhile).

    Events sent through *emit* (``media`` is always the source Path):
    loading(model) · download(model,done,total) · download_retry(model,attempt,delay) · checking(model)
    fatal(message) · nothing()
    file_start(media,name,index,total) · info(language,probability,duration)
    segment(start,end,text,pct) · file_done(media,path,paths)
    file_skipped(media,reason,total) · file_cancelled(media,count,path)
    file_partial(media,count,path,resume_at) · file_error(media,name,message,details)
    file_resume(media,at,count,tail) · file_note(text[,media]) · device(device,note)
    online_progress(media,service,stage,pct,...): see online.OnlineEngine.on_progress
    online_failed(media,service,message,reason) · done(succeeded,total,elapsed,stopped)

    Each file is transcribed on this computer or with the online service settings.engine_for()
    names. If an online service can't be used (key, credit, limits, connection), the batch stops
    with the file's progress kept, and online_failed lets the app offer to finish it here.
    *make_online*(service, model) builds an online engine (tests pass their own).
    """
    from . import online as online_mod
    from . import telegram
    local = engine or Engine()
    if settings.second:
        from .pair import Pair
        local = Pair(local)
    onlines = {}
    make_online = make_online or online_mod.engine_for
    shown_engine = [None]
    t0, ok, seen, started, loaded, stopped = time.time(), 0, 0, 0, False, False

    claimed = {_norm_path(p): m for p, m in settings.owners.items()}     # transcript -> whose it is

    def stem_of(media):
        """Its transcript's name; another recording's transcript of that name is never taken for its own."""
        stem = settings.stem_for(media)
        names = [stem] + ([f"{stem} ({media.suffix[1:].lower()})"] if media.stem in stem and media.suffix else []) \
            + [f"{stem} ({n})" for n in range(2, 1000)]
        for name in names:
            paths = [_norm_path(output_path(media, settings.out_dir, f, name)) for f in FORMAT_KEYS]
            others = [claimed[p] for p in paths if p in claimed and _norm_path(claimed[p]) != _norm_path(media)]
            if not any(os.path.exists(m) for m in others):
                break
        claimed.update((p, media) for p in paths)
        return name

    last_step = [-1]

    def on_download(done, size):
        step = int(done * 200 / size) if size else 0      # at most ~200 updates per download
        if step != last_step[0]:
            last_step[0] = step
            emit('download', model=settings.model, done=done, total=size)

    while True:
        if stop.is_set():
            stopped = True
            break
        media = jobs.pop()
        if media is None:
            break
        seen += 1
        total = seen + jobs.remaining()
        stem = stem_of(media)
        wanted = [(output_path(media, settings.out_dir, f, stem), f) for f in settings.all_formats]
        redo = settings.overwrite or media in settings.redo
        todo = [(p, f) for p, f in wanted if redo or not os.path.exists(p)]     # (never fails)

        if not os.path.exists(media):
            emit('file_skipped', media=media, reason="file no longer exists", total=total)
            continue
        if not todo:
            emit('file_skipped', media=media, reason="already has a transcript", total=total)
            continue
        out, fmt = todo[0]

        service = settings.engine_for(media)
        if service:
            try:
                if service not in onlines:
                    model = settings.online_model if service == settings.online else ''
                    onlines[service] = make_online(service, model)
                    onlines[service].cancel = stop
                engine = onlines[service]
            except online_mod.OnlineError as exc:
                emit('online_failed', media=media, service=service, message=str(exc), reason=exc.kind)
                stopped = True
                break
            if shown_engine[0] != engine.device:
                shown_engine[0] = engine.device
                emit('device', device=engine.device, note='')
        else:
            engine = local
        if not service and not loaded:       # load lazily: nothing to do = no wait
            emit('loading', model=settings.model)
            try:
                engine.load(settings.model, device=settings.device, threads=settings.threads,
                            models_dir=settings.models_dir, progress=on_download, cancel=stop,
                            on_retry=lambda n, delay, exc: emit('download_retry', model=settings.model,
                                                               attempt=n, delay=delay),
                            on_check=lambda: emit('checking', model=settings.model),
                            **telegram.spoken(telegram.NAME if settings.second else settings.model,
                                              settings.language))
            except StopTranscription:
                stopped = True
                break
            except Exception as exc:
                msg = (plain_problem(exc, media, media.parent, settings.model) if looks_like_no_memory(exc) else str(exc)
                       if "model" in str(exc) else f"Could not load the {model_label(settings.model)} model: {exc}")
                emit('fatal', message=msg)
                return
            loaded = True
            shown_engine[0] = engine.device
            emit('device', device=engine.device, note=engine.gpu_note)
        elif not service and shown_engine[0] != engine.device:
            shown_engine[0] = engine.device
            emit('device', device=engine.device, note=engine.gpu_note)

        emit('file_start', media=media, name=media.name, index=seen - 1, total=total)
        if service:
            engine.on_progress = lambda stage, media=media, service=service, **d: emit(
                'online_progress', media=media, service=service, stage=stage, **d)
        engine.stopped = lambda: stop.is_set() or jobs.cancelled
        started += 1
        writer = None
        state = resume_path(media, settings.out_dir)
        for attempt in (1, 2):                         # a second try only after a GPU failure
            writer, retry, resume, task, language = None, False, None, settings.task, settings.language
            opts = dict(beam_size=settings.beam_size, prompt=settings.prompt,
                        **({'denoise': True} if settings.denoise else {}),
                        words=(settings.subtitles or settings.guard or settings.keep_review
                               or settings.speakers >= 0), guard=settings.guard)
            guard = Guard() if settings.guard else None
            try:
                _check_folder(out.parent)
                status, resume = read_resume(media, settings.out_dir)
                if status == 'stale':
                    emit('file_note', media=media, text="The file changed since it was paused, "
                                                        "so it is starting from the beginning.")
                if resume and resume.task == 'translate' != task and model_for(settings.model, 'translate') \
                        != settings.model:
                    status, resume = 'changed', None
                    emit('file_note', media=media, text="It was being translated when it was paused, which this "
                                                        "model can't do, so it is starting from the beginning.")
                if status in ('stale', 'empty', 'changed'):
                    discard_resume(media, settings.out_dir)
                if resume:                                # it ends as it began, never half in another language
                    before = (task, language)
                    task = resume.task or task
                    language = resume.chosen or resume.language or language
                    if task != before[0] or (before[1] and language != before[1]):
                        emit('file_note', media=media, text="It continues with the language settings it was begun "
                                                            "with. To use the new ones, choose Restart from the "
                                                            "beginning.")
                opts['task'] = task
                segments, info = engine.transcribe(media, language, settings.vad,
                                                   start=resume.at if resume else 0.0, **opts)
                if resume and resume.at > info.duration + 1:      # saved point is past the end
                    emit('file_note', media=media, text="Saved progress does not match this "
                                                        "recording, so it is starting over.")
                    discard_resume(media, settings.out_dir)
                    resume = None
                    segments, info = engine.transcribe(media, language, settings.vad, **opts)
                lost = (getattr(engine, 'damage', None) or {}).get('lost', 0)
                if lost > 0.5:
                    emit('file_note', media=media, text=f"The file is damaged: about {format_duration(max(lost, 1))} "
                                                        "of it can't be read and is missing from the transcript.")
                heard = getattr(engine, 'damage', None) or {}
                if heard.get('track', 1) > 1:
                    emit('file_note', media=media, text=f"The first sound track is silent, so track {heard['track']} "
                                                        "is transcribed.")
                elif heard.get('tracks', 1) > 1:
                    emit('file_note', media=media, text=f"This file has {heard['tracks']} sound tracks; the first one "
                                                        "is transcribed.")
                duration = max(info.duration, 0.001)
                emit('info', language=info.language,
                     probability=info.language_probability, duration=info.duration)
                meta = {'file': media.name, 'model': engine.loaded_model if service else settings.model,
                        'task': task,
                        'language': info.language, 'duration': round(info.duration, 3)}
                # The in-progress copy keeps the recording's own name, so Stop/Resume and
                # "Restart from the beginning" find it whatever the transcript is called.
                writer = TranscriptWriter(out, fmt, state, media, info.duration, resume,
                                          extra=todo[1:], meta=meta,
                                          partial=progress_path(
                                              media, settings.out_dir, fmt if fmt not in DOCUMENT_FORMATS else 'txt'),
                                          chosen=language if settings.language or (resume and resume.chosen) else None,
                                          review_media=media if settings.keep_review else None)
                if resume:
                    emit('file_resume', media=media, at=resume.at, count=len(resume.segments),
                         tail=resume.segments[-3:])
                    if resume.at >= info.duration - 0.3:   # nothing left to do: just finalise
                        segments = iter(())
                for seg in segments:
                    text = seg.text.strip()
                    if guard is not None:
                        text = guard.clean(text, getattr(seg, 'no_speech_prob', 0.0) or 0.0,
                                           getattr(seg, 'avg_logprob', 0.0) or 0.0)
                    timed = [(w.start, w.end, w.word) + ((round(float(w.probability), 3),)
                                                         if getattr(w, 'probability', None) is not None else ())
                             + ((w.other,) if getattr(w, 'other', None) else ())
                             for w in getattr(seg, 'words', None) or ()]
                    if timed and "".join(w[2] for w in timed).strip() != text:
                        timed = None                   # the guard rewrote it: timings no longer match
                    if text:
                        writer.add(seg.start, seg.end, text, timed or None)
                    emit('segment', start=seg.start, end=seg.end, text=text,
                         pct=min(seg.end / duration, 1.0) * 100)
                    if not service and shown_engine[0] != engine.device:   # the graphics chip gave up
                        shown_engine[0] = engine.device
                        emit('device', device=engine.device, note=engine.gpu_note)
                    if jobs.cancelled:
                        raise FileCancelled
                    if stop.is_set():
                        raise StopTranscription
                if settings.speakers >= 0 and writer.segments:
                    _label_speakers(settings, writer, engine, media, emit, stop)
                if not writer.segments:
                    emit('file_note', media=media, text="No speech was found in this recording, so its transcript "
                                                        "is empty.")
                if not service and settings.second and local.differences:
                    n = local.differences
                    emit('file_note', media=media, text=f"The two models differed in {n} place{'s' * (n > 1)}. The words "
                                                        "are underlined: right-click one to see the other version.")
                main = writer.finish()
                emit('file_done', media=media, path=main, paths=[main] + [p for p, _ in todo[1:]])
                ok += 1
            except (StopTranscription, FileCancelled) as why:
                count = writer.abort() if writer else 0
                if isinstance(why, FileCancelled) or (jobs.cancelled and not stop.is_set()):
                    emit('file_cancelled', media=media, count=count,
                         path=writer.partial if writer else None)
                    break
                if count:
                    emit('file_partial', media=media, count=count, path=writer.partial,
                         resume_at=writer.last_end)
                stopped = True
                break
            except online_mod.OnlineError as exc:
                count = writer.abort() if writer else 0     # kept: it can resume, here or online
                if count:
                    emit('file_partial', media=media, count=count, path=writer.partial,
                         resume_at=writer.last_end)
                emit('online_failed', media=media, service=service, message=str(exc), reason=exc.kind)
                stopped = True
                break
            except Exception as exc:
                count = writer.abort() if writer else 0
                if attempt == 1 and engine.on_gpu and looks_like_gpu_error(exc):
                    why = str(exc).splitlines()[0][:160] if str(exc) else type(exc).__name__
                    engine.use_cpu()                   # keep the progress, carry on with the CPU
                    emit('device', device=engine.device, note=why)
                    retry = True
                else:
                    import traceback
                    emit('file_error', media=media, name=media.name, message=plain_problem(exc, media, out.parent, '' if service else settings.model),
                         details=traceback.format_exc())
                    if count:
                        emit('file_partial', media=media, count=count, path=writer.partial,
                             resume_at=writer.last_end)
            if not retry:
                break
        if getattr(engine, 'last_audio', None) is not None:
            engine.last_audio = None                       # hours of sound: hundreds of megabytes
        if stopped:
            break

    if settings.second:
        local.close()                                      # the engine itself may be used again
    if not started and not stopped:
        emit('nothing')
    emit('done', succeeded=ok, total=seen, elapsed=time.time() - t0, stopped=stopped)
