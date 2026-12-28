"""
Telegram's own speech recognition, TinyASR (https://github.com/dkaraush/tinyasr).

A very small model for each language or family of languages: about 35 MB, against 1.6 GB for Turbo, and
many times quicker on an ordinary processor. It writes punctuation and times every word. What it can't do:
translate, or follow several languages in one recording.

TinyASR is under the GPL, Transcriptor under the MIT licence, so it runs as a program of its own
(installer/tiny) that is only spoken to through a pipe. The models come from Telegram's page at the
Hugging Face hub, at the version this program was made for, each checked against its known SHA-256.
"""

import gzip
import json
import os
import struct
import subprocess
import sys
import threading
import zlib
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from . import core
from .core import SAMPLE_RATE

NAME = "telegram"
REPO, REVISION = "TelegramMessenger/TinyASR", "7a22af6ecb5b28aab96afb92be6b528b079a4d7d"

# file -> (languages it is used for, size, SHA-256). A language that several have is listed where it is best.
PACKS = {
    "am": ("am", 36730123,
        "51a75b6df8bdc1b1d220015c5a9849499dfe63b8e1c59b7e9d4fa5777f6bb827"),
    "ar": ("ar", 31288180,
        "ab77dcb6a17fd2b4b0d0ecf1534f6b1147ab28dbabcd6e5a4c4340bdd5eeb4e3"),
    "be": ("be", 36771925,
        "550c75a2e67f7d9a8f9a294a30d174ea3d4e6823035ce7905581f034c406f744"),
    "bg-sr-hr-bs-sl-mk": ("bg sr hr bs sl mk", 36792910,
        "5a0818f88129b4ca15a6e5684901329a056661d9b8b8025d69ac8bb242d9d189"),
    "bn": ("bn", 35834382,
        "acf676cdf33b97072f83224a5af7af105f1a4d86d7e448b6a4afc5d387cba791"),
    "el": ("el", 35845004,
        "d3f8672c1908d2bcc34c92ee33b32ea89deea0c0e94559b923d5b4a7f3cc2361"),
    "en-es-it-pt": ("en es it pt", 32201841,
        "7f2dcfcf16abd076769291aff538afa48ae08697c1ec69b90c7b9896f28b2e20"),
    "en-ru-uk": ("ru uk", 33400935,
        "5215d4e6c90b9c119f1267862d83833ba5b6ea9c28c5df4ebefe4265e26f2f53"),
    "fa": ("fa", 35815690,
        "88dce8f9af55e337f325834222808017fe5764a35e5a8ac52375b4779808e71f"),
    "fr-de": ("fr de", 32274593,
        "bad824503ae2250abab9004e36e863746e540209e01200a2294314e185a6b226"),
    "en-km": ("km", 30127841,
        "3c967ecf85208ef859f8610084df306b844f01a82f072aeda1413f960774d590"),
    "gu-bn-pa-si-or-as": ("gu pa si or as", 38290793,
        "5199fb8981ed019731d7baa1b078043607814b9c10ee76f0ef741a4583d9c83d"),
    "he": ("he", 37799563,
        "dcda824d137c690816796803af6dfccaab82beb3a1d9387e446803b12aa2d365"),
    "hi-mr-ur": ("hi mr ur", 31845582,
        "e3e961db0dfb0fc7508b70015280a1e7aae97d5a458840ca08b7d475e59a94ed"),
    "hu-fi-et": ("hu fi et", 37774766,
        "1a9748a89206e1dd0d34111d36e9c26e6ce81118da9258287601adcaaebca353"),
    "id-ms": ("id ms", 31307736,
        "5f4dc3a9a59b4ffbac3dfcef3cbd487c1859cb3967f38c1400e7a85230ae7eac"),
    "ja": ("ja", 38764152,
        "a45ae9ceefd835f445129186d305162ee40a2c7603b2c8bd762e4a51cbb303d7"),
    "ka-hy": ("ka hy", 36813389,
        "28977ea8f4dae34968e1bc8f717dc8c34773fdbad97e5991c4fa369e22e5d73b"),
    "kk-ky": ("kk ky", 37766858,
        "9af0bc3bb49824d7c5e02a9f81118b19d5d8984af75479a8ab18e8e0ccc7bd12"),
    "ko": ("ko", 37771646,
        "90628502ceb88b0d06f7d47a0d01f2a2c5be7ff5df940050c8a58837396a24f0"),
    "ku": ("ku ckb", 36787158,
        "142e1985f19571e75761fecd7d40d27d67f6c21090e4245cdebbb28205b08ae8"),
    "lt-lv": ("lt lv", 36807639,
        "908d833e27a77289c20ff114b9567e45836d33eb7b79af037df649906b7d6991"),
    "mn": ("mn", 36715471,
        "4ad0c074a4996f2e7de27a96504b5967fb53dc218b1c701c7c7b34d87f50f295"),
    "my": ("my", 35838550,
        "d0deec7b8c745e5f66424c3b98e745d300b0c5f881372a040216dfcbdffda7ce"),
    "nl-sv-no-da-is-af": ("nl sv no nn da is af", 38278216,
        "f3953e13b986071c11fc333ae6d9ca973fc0a67e9364fb5203e4ac7082e8d234"),
    "pl-cs-sk": ("pl cs sk", 31813763,
        "66ecf9a7b787e9dc77e8b1eb56357e38f309101ea8c531825b34961f8da891fd"),
    "ro-sq": ("ro sq", 36809390,
        "3ded1e7a2330cf38ebabbf1521d90f91ab6f3c32fbf01be009910fc190546d91"),
    "ta-te-kn-ml": ("ta te kn ml", 38749394,
        "650a602c38c3472f0edc7aed79419fa059dc1b8887dc2e49e2333503add04853"),
    "tg": ("tg", 36742394,
        "362f72d70df36b7c7dfeb78b440165d2c3035468dcb39eed0997aa371ebe2f69"),
    "th-lo": ("th lo", 36804870,
        "0293cfe94a3a344c308365e348570427d6436f7bcc737da961d69eedc4c2b7d8"),
    "tk": ("tk", 36778359,
        "17c8a03f92f6a80f3d20536fea81b685b8fe801f7b2226c767cf0f27fb27c967"),
    "tr-az": ("tr az", 31313496,
        "8c24de3262e4615cb0734a32be7ebf9e48eaddf60d9a9bfd4f95d16bb0691a78"),
    "tt-ba": ("tt ba", 37754681,
        "3417ec872ce7cd9fff0935534a01d788d05b66d5c3e1b6c84f2b46d020442052"),
    "uz": ("uz", 34192838,
        "28593eb4d94907077162a508c3953913e25ee1ae7e1c49888812e86e4a955546"),
    "vi": ("vi", 36794068,
        "57435cb0ccc03aabd571b15fe550dcb5474f7abc75d4e7f541aaa7d5cf6d25fe"),
    "yue": ("yue", 39728127,
        "8e7cce5aed5c546930259bb7f0eb5073b72194c2a403775b5b30e00c32fec29e"),
    "zh": ("zh", 37248428,
        "533cd1ccf30fc6f4e0308dfa81f80f0323bacc51a927c1850a24e7a8e176bb59"),
}
SHARED = {
    "silero_vad.onnx.gz": (1936861, "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13"),
    "tinylid.bin.gz": (3877996, "40237963d6012b31ac8a62a3efe887f0a1a1a07ed6dd99bf0b3e48b739029876"),
}

PACK_OF = {code: pack for pack, (codes, _size, _sha) in PACKS.items() for code in codes.split()}
ONLY_HERE = frozenset({"ku", "ckb", "ky", "or"})             # languages Whisper doesn't know
# Whisper's language codes -> TinyASR's, where they differ
CODES = {"no": "no-Bokmål", "nn": "no-Nynorsk", "ku": "ku-Kurmanji", "ckb": "ku-Sorani", "zh": "zh-Hans"}
BEAMS = {1: 1, 3: 4, 5: 8}                                    # core.QUALITY's width -> TinyASR's
SURE = 0.8                                                    # of a language: right in 99.7 % of recordings; under
                                                              # it, more of the recording is listened to
MINUTE = 60 * SAMPLE_RATE
SENTENCE_ENDS = tuple(".?!…。？！؟۔।॥።՞։၊။")
LONG, PAUSE = 14.0, 0.8                                       # seconds: a line this long ends at the next pause


class TelegramError(RuntimeError):
    """Said to people as it is."""


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #
def program() -> Path | None:
    """The helper program: in the built app, or build/ when run from source."""
    name = "transcriptor-tiny" + (".exe" if sys.platform == "win32" else "")
    places = [os.environ.get("TRANSCRIPTOR_TINY"), Path(getattr(sys, "_MEIPASS", "/nonexistent")) / name,
              Path(__file__).resolve().parents[2] / "build" / name]
    return next((Path(p) for p in places if p and Path(p).is_file()), None)


def knows(language: str | None) -> bool:
    return not language or language in PACK_OF


def spoken(model: str, language: str | None) -> dict:
    """What Engine.load() has to know besides: which language's file to fetch."""
    return {"language": language} if model == NAME else {}


def folder(models_dir: Path | None = None) -> Path:
    return core.model_dir(NAME, models_dir)


def _parts(language: str | None) -> list:
    """What has to be here: [(folder name, {file: (size, SHA-256)})]."""
    parts = [("shared", SHARED)]
    if language in PACK_OF:
        pack = PACK_OF[language]
        parts.append((pack, {f"{pack}.tzf.gz": PACKS[pack][1:]}))
    return parts


def packs_here(models_dir: Path | None = None) -> list:
    return [p for p in PACKS if core.files_ready(folder(models_dir) / p)]


def ready(models_dir: Path | None = None, language: str | None = None) -> bool:
    """Is all that *language* needs on this computer? (None: enough for some language.)"""
    where = folder(models_dir)
    return all(core.files_ready(where / name) for name, _ in _parts(language)) \
        and (language in PACK_OF or bool(packs_here(models_dir)))


def download(models_dir: Path | None = None, language: str | None = None, progress=None, cancel=None,
             on_retry=None, on_check=None) -> Path:
    """Fetches what is missing for *language* (None: what every language needs)."""
    where = folder(models_dir)
    missing = [(name, files) for name, files in _parts(language) if not core.files_ready(where / name)]
    total, before = sum(size for _, files in missing for size, _ in files.values()), 0
    for name, files in missing:
        try:
            core.download_files(REPO, [f"models/{f}" for f in files], where / name,
                                (lambda done, _t, before=before: progress(before + done, total)) if progress else None,
                                cancel, on_retry, on_check, revision=REVISION,
                                known=[(f"models/{f}", size, sha) for f, (size, sha) in files.items()])
        except core.StopTranscription:
            raise
        except Exception as exc:
            raise core.DownloadError(core._friendly_download_error(NAME, exc)) from exc
        before += sum(size for size, _ in files.values())
    return where


# --------------------------------------------------------------------------- #
# The helper program
# --------------------------------------------------------------------------- #
class Helper:
    """The program, running with one model (or, without one, only telling languages apart)."""

    def __init__(self, where: Path, pack: str | None, threads: int, detect: bool = False):
        path = program()
        if path is None:
            raise TelegramError("The part that runs the Telegram model is missing. Install Transcriptor again.")
        self.pack, self._said = pack, deque(maxlen=20)
        self._process = subprocess.Popen(
            ([sys.executable] if path.suffix == ".py" else []) + [str(path), str(threads)], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._listener = threading.Thread(target=lambda: self._said.extend(self._process.stderr), daemon=True)
        self._listener.start()
        try:
            for file in (where / "shared/models/silero_vad.onnx.gz",
                         where / "shared/models/tinylid.bin.gz" if detect else None,
                         where / pack / f"models/{pack}.tzf.gz" if pack else None):
                data = _unpacked(file) if file else b""
                self._send(struct.pack("<I", len(data)), data)
            self._answer("ready")
        except BaseException:
            self.close()
            raise

    def _send(self, *data) -> None:
        try:
            for d in data:
                self._process.stdin.write(d)
            self._process.stdin.flush()
        except OSError as exc:
            raise self._stopped() from exc

    def _stopped(self) -> TelegramError:
        self._listener.join(1)
        why = b" ".join(self._said).decode("utf-8", "replace").strip()
        return TelegramError("The Telegram model stopped unexpectedly" + (f": {why}" if why else "."))

    def _answer(self, *kinds) -> tuple:
        line = self._process.stdout.readline().decode("utf-8", "replace").rstrip("\r\n")
        kind, _, rest = line.partition(" ")
        if kind in kinds:
            return kind, rest
        raise TelegramError(f"The Telegram model can't do this: {rest}") if kind == "error" else self._stopped()

    def language(self, audio) -> tuple:
        """(TinyASR's code or "", how sure) for the speech in *audio*."""
        self._send(f"language {len(audio)} \n".encode(), audio.tobytes())
        code, sure = self._answer("language")[1].rsplit(" ", 1)
        return ("" if code == "-" else code), float(sure)

    def text(self, audio, code: str, beam: int, words: str):
        """Yields lists of [start, end, joined to the word before, text, how sure]."""
        self._send(f"text {len(audio)} {code} {beam} {words or '-'}\n".encode(), audio.tobytes())
        while True:
            kind, rest = self._answer("piece", "at", "done")
            if kind == "done":
                return
            if kind == "piece":
                yield json.loads(rest)

    def close(self) -> None:
        try:
            self._process.kill()
            self._process.wait(5)
            for pipe in (self._process.stdin, self._process.stdout):
                pipe.close()
        except (OSError, subprocess.SubprocessError):
            pass


def _unpacked(file: Path) -> bytes:
    try:
        with gzip.open(file) as f:
            return f.read()
    except (EOFError, OSError, ValueError, zlib.error) as exc:
        if isinstance(exc, PermissionError):
            raise
        (file.parent.parent / core.MANIFEST).unlink(missing_ok=True)        # fetched again the next time
        file.unlink(missing_ok=True)
        raise TelegramError("A file of the Telegram model was damaged. Press Start again to download it "
                            "once more.") from exc


# --------------------------------------------------------------------------- #
# The model, used like faster-whisper's
# --------------------------------------------------------------------------- #
@dataclass
class Word:
    start: float
    end: float
    word: str
    probability: float | None = None


@dataclass
class Segment:
    start: float
    end: float
    text: str
    words: list = field(default_factory=list)
    no_speech_prob: float = 0.0
    avg_logprob: float = 0.0


@dataclass
class Info:
    language: str
    language_probability: float | None
    duration: float


class Model:
    """Offers the part of faster_whisper.WhisperModel.transcribe() that Transcriptor uses. The files a
    language needs are fetched when it is first heard."""

    def __init__(self, models_dir: Path | None = None, threads: int = 0, **fetching):
        self.models_dir, self.threads = models_dir, min(threads or core.auto_threads(), 8)
        self.fetching = fetching                              # download()'s progress, cancel, on_retry, on_check
        self._helper = None

    def fetch(self, language: str | None) -> None:
        download(self.models_dir, language, **self.fetching)

    def close(self) -> None:
        if self._helper is not None:
            self._helper.close()
            self._helper = None

    def _with(self, pack: str) -> Helper:
        if self._helper is None or self._helper.pack != pack:
            self.close()
            self._helper = Helper(folder(self.models_dir), pack, self.threads)
        return self._helper

    def detect(self, audio) -> tuple:
        """(language code or "", how sure): from the first minute with clear speech, of ten at most."""
        self.fetch(None)
        helper = Helper(folder(self.models_dir), None, self.threads, detect=True)
        try:
            best = ("", 0.0)
            for at in range(0, max(len(audio), 1), MINUTE):
                best = max(best, helper.language(audio[at:at + MINUTE]), key=lambda found: found[1])
                if best[1] >= SURE or (best[0] and at >= 9 * MINUTE):
                    break
            code, sure = best
            return next((ours for ours, theirs in CODES.items() if theirs == code), code.split("-")[0]), sure
        finally:
            helper.close()

    def transcribe(self, audio, language: str | None = None, task: str = "transcribe", beam_size: int = 5,
                   hotwords: str | None = None, clip_timestamps=None, **_whisper):
        """(iterator of Segment, Info). Whisper's other options have no meaning here."""
        import numpy as np
        if task != "transcribe":
            raise TelegramError("The Telegram model can't translate. Choose another quality in Settings.")
        audio = np.ascontiguousarray(audio, dtype=np.float32)
        begin = float(clip_timestamps[0]) if isinstance(clip_timestamps, list) and clip_timestamps else 0.0
        rest, sure = audio[int(begin * SAMPLE_RATE):], 1.0
        if not language:
            language, sure = self.detect(rest)
        info = Info(language, sure, len(audio) / SAMPLE_RATE)
        if not language:                                      # nobody speaks
            return iter(()), info
        if language not in PACK_OF:
            name = core.LANGUAGE_NAMES.get(language)
            raise TelegramError(f"The Telegram model doesn't know {name or 'the language of this recording'}. Choose "
                                "another quality in Settings.")
        self.fetch(language)
        return self._lines(rest, begin, language, BEAMS.get(beam_size, 4), _names(hotwords)), info

    def _lines(self, audio, offset, language, beam, names):
        helper, whole = self._with(PACK_OF[language]), False
        try:
            for piece in helper.text(audio, CODES.get(language, language), beam, names):
                yield from lines(piece, offset)
            whole = True
        finally:
            if not whole:                                     # stopped half-way: the rest of the answer is unwanted
                helper.close()
                if self._helper is helper:
                    self._helper = None


def _names(prompt: str | None) -> str:
    """Names and terms as the program wants them: on one line, separated by commas."""
    names = [" ".join(n.split()) for n in (prompt or "").replace(";", ",").replace("\n", ",").split(",")]
    return ",".join(n for n in dict.fromkeys(names) if n)


def lines(piece: list, offset: float = 0.0):
    """One piece (up to 20 seconds) as sentences; a very long one is split at its pauses."""
    line = []
    for i, (start, end, joined, text, *sure) in enumerate(piece):
        if not text.strip():
            continue
        line.append(Word(offset + start, offset + max(end, start), text if joined else " " + text,
                         *sure))
        following = piece[i + 1][0] if i + 1 < len(piece) else None
        if following is None or text.rstrip("\"'”’»)」』").endswith(SENTENCE_ENDS) \
                or (end - (line[0].start - offset) >= LONG and following - end >= PAUSE):
            yield Segment(line[0].start, line[-1].end, "".join(w.word for w in line), line)
            line = []
    if line:
        yield Segment(line[0].start, line[-1].end, "".join(w.word for w in line), line)
