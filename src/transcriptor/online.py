"""Transcribing through the user's own online account: OpenAI, Google Gemini or Groq.

OnlineEngine has the same interface as core.Engine, so the batch runner, Stop and Resume, the
Guard, speaker labels and every output format work the same whichever engine wrote the text.
The recording is decoded here, cut into parts at quiet moments, and each part is sent as a small
FLAC file: under every service's size limit, and quick to upload. Every step is reported as it
happens (see OnlineEngine.on_progress), so the app never waits in silence.

OpenAI (whisper-1) and Groq (Whisper large v3) return the time of every word. Gemini returns
lines with their times, so its transcripts can be played line by line but not word by word.
Claude isn't offered: it doesn't accept audio.
"""

import base64
import io
import json
import re
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import List

from . import core
from .telegram import ONLY_HERE

# key -> (name, models, default model, address)
SERVICES = {
    "openai": ("OpenAI", [("whisper-1", "Whisper")], "whisper-1", "https://api.openai.com/v1"),
    "groq": ("Groq", [("whisper-large-v3-turbo", "Whisper large v3 turbo · fastest"),
                      ("whisper-large-v3", "Whisper large v3 · most accurate")],
             "whisper-large-v3-turbo", "https://api.groq.com/openai/v1"),
    # Google retires Gemini models about a year after release (2.5 Flash and Pro on 1 Dec 2026), so
    # the list leads with Google's own "latest" names, which always point to a current model, and the
    # app finds a replacement itself if a chosen model is gone (see Client._replacement).
    "gemini": ("Google Gemini", [("gemini-flash-latest", "Gemini Flash · always the latest"),
                                 ("gemini-pro-latest", "Gemini Pro · always the latest; more accurate, slower"),
                                 ("gemini-3.8-flash", "Gemini 3.8 Flash")],
               "gemini-flash-latest", "https://generativelanguage.googleapis.com/v1beta"),
}
# Models the services have shut down: a choice saved for one of these goes back to the default.
RETIRED = {
    "gemini": {"gemini-1.5-flash", "gemini-1.5-pro", "gemini-1.5-flash-8b", "gemini-2.0-flash",
               "gemini-2.0-flash-lite", "gemini-2.0-flash-001", "gemini-2.5-flash", "gemini-2.5-pro",
               "gemini-2.5-flash-preview-05-20", "gemini-2.5-pro-preview-06-05"},
    "groq": {"distil-whisper-large-v3-en"},
}
# Parts of model names that can't transcribe audio into text (speech output, images, embeddings...).
_NOT_FOR_AUDIO = ("tts", "image", "embedding", "live", "native-audio", "robotics", "computer-use", "aqa",
                  "veo", "imagen", "lyria", "gemma", "learnlm", "guard", "playai", "orpheus", "compound")
WORD_TIMES = {"openai", "groq"}               # services that time every word
PART_SECONDS = 600                            # ten minutes: about 10 MB as FLAC
# How much is sent at a time. OpenAI and Groq only answer once a part is finished, so shorter parts
# bring the first text sooner; Groq is fast and its free keys allow few requests a minute. Gemini
# writes its answer as it goes, and its free keys allow few requests a day, so its parts stay long.
PART_LENGTH = {"openai": 180, "groq": 300, "gemini": 600}
UPLOAD_SHARE = 0.15                           # of a part's progress; the rest is the transcribing
PROMPT_CHARS = 800                            # Whisper reads only the last ~224 tokens of a prompt
RETRIES = (2, 6, 15)                          # seconds to wait before trying a part again


def name_of(service: str) -> str:
    return SERVICES[service][0]


def label(service: str, model: str = "") -> str:
    """How a transcript made online is described: "Online · OpenAI"."""
    return f"Online · {name_of(service)}" if service in SERVICES else "Online"


def engine_key(service: str, model: str = "") -> str:
    """What is stored as the transcript's "model": online:<service>/<model>."""
    return f"online:{service}/{model_id(service, model)}"


def model_id(service: str, model: str = "") -> str:
    """The API's own name for *model*, which may have been saved as the name shown in the
    list ("Gemini 2.5 Flash", or its translation) rather than the id ("gemini-2.5-flash").
    A name typed in that isn't in the list is tidied into id form, since no service's
    model ids have spaces in them."""
    from .i18n import tr
    name = (model or "").strip()
    if name.startswith("models/"):                 # how Gemini's own model list writes them
        name = name[len("models/"):]
    if not name or name.casefold() in RETIRED.get(service, ()):
        return SERVICES[service][2]
    wanted = name.casefold()
    for key, text in SERVICES[service][1]:
        shown = {key, text, text.split(" · ")[0], tr(text), tr(text).split(" · ")[0]}
        if wanted in {s.strip().casefold() for s in shown}:
            return key
    if " " in name:
        name = re.sub(r"\s+", "-", name.split(" · ")[0].strip()).lower()
    return SERVICES[service][2] if name.casefold() in RETIRED.get(service, ()) else name


def parse_key(model: str) -> tuple[str, str] | None:
    """(service, model) for a key made by engine_key, else None."""
    if not isinstance(model, str) or not model.startswith("online:"):
        return None
    service, _, name = model[len("online:"):].partition("/")
    return (service, name) if service in SERVICES else None


class OnlineError(RuntimeError):
    """The service couldn't be used (key, credit, limits, connection). *kind* says which, so the
    app can offer to carry on on this computer; the message is meant for people."""

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind


# --------------------------------------------------------------------------- #
# Audio → small FLAC parts
# --------------------------------------------------------------------------- #
def flac_bytes(samples) -> bytes:
    """16 kHz mono float samples as a FLAC file in memory."""
    import av
    import numpy as np
    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1, 1) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with av.open(buf, "w", format="flac") as out:
        stream = out.add_stream("flac", rate=core.SAMPLE_RATE)
        stream.layout = "mono"
        step = 4608
        for i in range(0, max(len(pcm), 1), step):
            chunk = pcm[i:i + step]
            if not len(chunk):
                chunk = np.zeros(1, dtype=np.int16)
            frame = av.AudioFrame.from_ndarray(chunk.reshape(1, -1), format="s16", layout="mono")
            frame.sample_rate = core.SAMPLE_RATE
            frame.pts = i
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return buf.getvalue()


def plan_parts(audio, start: float = 0.0, part: float = PART_SECONDS) -> List[tuple]:
    """Sample ranges to send, from *start* seconds on, each ending at a quiet moment."""
    rate = core.SAMPLE_RATE
    ranges = [(a, b) for a, b in core.split_points(audio, part) if b / rate > start + 0.05]
    if not ranges:
        return []
    a, b = ranges[0]
    ranges[0] = (max(a, int(start * rate)), b)
    return [(a, b) for a, b in ranges if b - a > rate // 10]


# --------------------------------------------------------------------------- #
# Words and lines from the services' answers
# --------------------------------------------------------------------------- #
def _bare(token: str) -> str:
    return re.sub(r"[^\w]", "", token.lower())


def attach_words(text: str, words, start: float, end: float) -> List[SimpleNamespace]:
    """Time every word of a line's *text* (which keeps its punctuation) from the service's
    word list (which may not), so the words joined give back the text exactly."""
    tokens = text.split()
    if not tokens:
        return []
    timed = [w for w in words if w is not None]
    out, j = [], 0
    for tok in tokens:
        key, found = _bare(tok), None
        for k in range(j, min(j + 4, len(timed))):      # allow a few unmatched words in between
            for n in (1, 2, 3):                          # "it's" may come back as "it" + "'s"
                if key and k + n <= len(timed) and "".join(_bare(w[2]) for w in timed[k:k + n]) == key:
                    found = (k, k + n - 1)
                    break
            if found:
                break
        if found is not None:
            s, e = timed[found[0]][0], timed[found[1]][1]
            j = found[1] + 1
        else:
            s = out[-1].end if out else start
            e = timed[j][0] if j < len(timed) else s
        out.append(SimpleNamespace(start=float(s), end=float(max(e, s)), word=" " + tok, probability=None))
    if not any(_bare(t) for t in tokens) or len([w for w in out if w.end > w.start]) < len(out) / 2:
        return spread_words(text, start, end)            # too little matched: share the line evenly
    return out


def spread_words(text: str, start: float, end: float) -> List[SimpleNamespace]:
    """Words timed by their length across the line: rough, but keeps subtitles readable."""
    tokens = text.split()
    total = sum(len(t) + 1 for t in tokens) or 1
    out, at, span = [], start, max(end - start, 0.0)
    for t in tokens:
        d = span * (len(t) + 1) / total
        out.append(SimpleNamespace(start=at, end=at + d, word=" " + t, probability=None))
        at += d
    return out


def _language_code(value) -> str | None:
    """"english", "English" or "en" → "en"."""
    if not value:
        return None
    value = str(value).strip().lower()
    if value in core.LANGUAGE_NAMES:
        return value
    for name, code in core.LANGUAGES:
        if code and name.lower() == value:
            return code
    return None


def _segment(start, end, text, words=None, no_speech=0.0, logprob=0.0):
    return SimpleNamespace(start=float(start), end=float(end), text=" " + text.strip(), words=words,
                           no_speech_prob=no_speech, avg_logprob=logprob)


def whisper_segments(doc: dict, offset: float, length: float) -> List[SimpleNamespace]:
    """OpenAI / Groq verbose_json → segments with words, moved to the recording's time."""
    words = [(float(w.get("start", 0)), float(w.get("end", 0)), str(w.get("word", "")))
             for w in doc.get("words") or []]
    out = []
    for seg in doc.get("segments") or []:
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        s, e = float(seg.get("start", 0)), float(seg.get("end", 0))
        s, e = min(max(s, 0.0), length), min(max(e, s), length)
        mine = [w for w in words if s - 0.2 <= (w[0] + w[1]) / 2 <= e + 0.2]
        timed = attach_words(text, mine, s, e) if mine else spread_words(text, s, e)
        for w in timed:
            w.start, w.end = w.start + offset, w.end + offset
        out.append(_segment(s + offset, e + offset, text, timed, float(seg.get("no_speech_prob") or 0.0),
                            float(seg.get("avg_logprob") or 0.0)))
    if not out and str(doc.get("text", "")).strip():         # no segments at all: one line
        text = str(doc["text"]).strip()
        out.append(_segment(offset, offset + length, text, spread_words(text, offset, offset + length)))
    return out


def gemini_segments(doc: dict, offset: float, length: float) -> List[SimpleNamespace]:
    """Gemini's JSON lines → segments in the recording's time, with times kept in order and
    inside the part. If the times are missing or make no sense, lines share the part by length."""
    rows = []
    for item in doc.get("segments") or []:
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        try:
            s, e = float(item.get("start", 0)), float(item.get("end", 0))
        except (TypeError, ValueError):
            s = e = -1.0
        rows.append([s, e, text])
    if not rows:
        return []
    good = [0 <= r[0] <= length + 2 for r in rows]
    usable = sum(good) >= 0.8 * len(rows) and any(r[0] > 0 or r[1] > 0 for r in rows)
    if usable:                                     # one bad time doesn't spoil the others
        for i, r in enumerate(rows):
            if not good[i]:
                r[0] = r[1] = min(rows[i - 1][1], length) if i else 0.0
    if not usable:
        total = sum(len(r[2]) for r in rows) or 1
        at = 0.0
        for r in rows:
            d = length * len(r[2]) / total
            r[0], r[1], at = at, at + d, at + d
    out, last = [], 0.0
    for i, (s, e, text) in enumerate(rows):
        s = min(max(s, last), length)
        nxt = rows[i + 1][0] if i + 1 < len(rows) else length
        if e <= s:
            e = min(max(nxt, s + 0.5), length)
        e = min(e, length)
        last = s
        out.append(_segment(s + offset, e + offset, text, None))
    return out


class LineReader:
    """Picks the finished lines out of Gemini's JSON answer while it is still being written."""

    def __init__(self):
        self.text, self.at = "", -1

    def feed(self, piece: str) -> List[dict]:
        self.text += piece
        if self.at < 0:
            found = re.search(r'"segments"\s*:\s*\[', self.text)
            if not found:
                return []
            self.at = found.end()
        out, decoder = [], json.JSONDecoder()
        while True:
            while self.at < len(self.text) and self.text[self.at] in " \r\n\t,":
                self.at += 1
            if self.at >= len(self.text) or self.text[self.at] != "{":
                return out
            try:
                item, self.at = decoder.raw_decode(self.text, self.at)
            except ValueError:                       # the line isn't complete yet
                return out
            if isinstance(item, dict):
                out.append(item)


# --------------------------------------------------------------------------- #
# Talking to the services
# --------------------------------------------------------------------------- #
class Upload(io.BytesIO):
    """A request body that reports how much of it has been sent, about once per percent."""

    def __init__(self, data: bytes, report):
        super().__init__(data)
        self.total, self.report, self.said = len(data), report, 0

    def read(self, size=-1):
        block = super().read(size)
        sent = self.tell()
        if not block:
            self.report("working")
        elif sent == self.total or sent - self.said >= self.total / 100:
            self.said = sent
            self.report("uploading", sent=sent, size=self.total)
        return block


def _multipart(fields: list, file_name: str, data: bytes, mime: str) -> tuple[bytes, str]:
    boundary = "----transcriptor" + uuid.uuid4().hex
    out = io.BytesIO()
    for name, value in fields:
        out.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n".encode())
        out.write(str(value).encode("utf-8") + b"\r\n")
    out.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{file_name}\"\r\n"
              f"Content-Type: {mime}\r\n\r\n".encode())
    out.write(data + b"\r\n" + f"--{boundary}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={boundary}"


def _problem(service: str, exc: Exception) -> OnlineError:
    """A failed request → a message people understand, and what kind of problem it is."""
    from http.client import HTTPException
    from urllib.error import HTTPError, URLError
    name = name_of(service)
    if isinstance(exc, OnlineError):
        return exc
    if isinstance(exc, HTTPError):
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        text = body.lower()
        detail = _detail(body)
        said = f" {name} said: “{detail}”" if detail else ""
        if "insufficient_quota" in text or exc.code == 402:
            return OnlineError(f"Your {name} account has no credit left. Add credit on {name}'s website, "
                               "or transcribe on this computer." + said, "credit")
        if exc.code == 429:
            return OnlineError(f"{name}'s limit for your account was reached (on a free key, a limit per minute "
                               "or per day). Try again later, or transcribe on this computer." + said, "limit")
        if "location" in text and ("not supported" in text or "region" in text or "country" in text):
            return OnlineError(f"{name} isn't available in your country or region." + said, "other")
        if exc.code == 401 or (exc.code in (400, 403) and ("api key" in text or "api_key" in text)):
            return OnlineError(f"{name} didn't accept the API key. Check it in Settings › Transcription." + said,
                               "key")
        if exc.code == 403:
            return OnlineError(f"{name} refused the request: the key may not be allowed to use this service "
                               "or model." + said, "key")
        if exc.code == 404:
            return OnlineError(f"{name} doesn't offer the model you chose (it may have been retired). Press "
                               "“Find models” in Settings › Transcription to see the ones your key can use."
                               + said, "model")
        if exc.code == 413:
            return OnlineError(f"{name} found a part of the recording too large." + said, "other")
        return OnlineError(f"{name} reported a problem ({exc.code})." + said,
                           "server" if exc.code >= 500 else "other")
    if isinstance(exc, (URLError, TimeoutError, ConnectionError, OSError, HTTPException)):
        return OnlineError(f"Couldn't reach {name}. Check your internet connection, "
                           "or transcribe on this computer.", "network")
    return OnlineError(f"{name}: {exc}", "other")


def _detail(body: str) -> str:
    """The service's own explanation, from an error answer: {"error": {"message": ...}}."""
    try:
        err = json.loads(body).get("error")
    except (ValueError, AttributeError):
        return ""
    message = err.get("message") if isinstance(err, dict) else err
    return " ".join(str(message or "").split())[:300]


def _version(model: str) -> tuple:
    found = re.search(r"(\d+(?:\.\d+)?)", model)
    return (float(found.group(1)) if found else 0.0,)


def pick_model(available: List[str], wanted: str = "") -> str | None:
    """The best model in *available* for transcribing, of the same kind as *wanted* (Flash, Pro,
    Lite): a stable release before a preview, then the newest."""
    usable = [m for m in available if m.startswith("gemini-") and not any(x in m for x in _NOT_FOR_AUDIO)]
    if not usable:
        return None
    kind = next((k for k in ("lite", "pro", "flash") if k in wanted), "flash")

    def score(m):
        same = kind in m and (kind == "lite" or "lite" not in m)
        alias = m.endswith("-latest")
        stable = not re.search(r"preview|exp", m)
        return (same, alias, stable, _version(m), -len(m))
    return max(usable, key=score)


def _asked_to_wait(exc) -> float:
    """The seconds a busy service asked to be left alone (Retry-After), up to two minutes."""
    try:
        return min(float(exc.headers.get("Retry-After") or 0), 120.0)
    except (AttributeError, TypeError, ValueError):
        return 0.0


def _transient(err: OnlineError) -> bool:
    return err.kind in ("network", "limit", "server")


@dataclass
class Request:
    """One part to transcribe."""
    data: bytes                    # FLAC
    length: float                  # seconds
    language: str | None
    prompt: str
    task: str                      # transcribe / translate


class Client:
    """Sends one part to a service and returns its answer as segments (times from 0)."""

    def __init__(self, service: str, key: str, model: str = "", address: str = ""):
        if service not in SERVICES:
            raise OnlineError(f"Unknown online service: {service}")
        if not key:
            raise OnlineError(f"Add your {name_of(service)} API key in Settings › Transcription.", "key")
        self.service, self.key = service, key
        self.model = model_id(service, model)
        self.replaced = None                             # (retired model, the one used instead)
        self.base = (address or SERVICES[service][3]).rstrip("/")
        self.progress = None                             # progress(stage, **data) while a part is sent

    def _open(self, req, timeout: float = 600):
        from urllib.request import urlopen
        if isinstance(req.data, bytes) and self.progress:
            size, req.data = len(req.data), Upload(req.data, self.progress)
            req.add_unredirected_header("Content-length", str(size))
        return urlopen(req, timeout=timeout, context=core._ssl_context())

    def transcribe(self, part: Request) -> tuple[List[SimpleNamespace], str | None]:
        if self.service != "gemini":
            return self._whisper(part)
        try:
            return self._gemini(part)
        except Exception as exc:
            from urllib.error import HTTPError
            if not (isinstance(exc, HTTPError) and exc.code == 404) or self.replaced:
                raise
            better = self._replacement()
            if not better:
                raise
            self.replaced = (self.model, better)      # the chosen model was retired: use a current one
            self.model = better
            return self._gemini(part)

    def _replacement(self) -> str | None:
        try:
            available = self.models()
        except Exception:
            return None
        better = pick_model(available, self.model)
        return better if better and better != self.model else None

    def models(self) -> List[str]:
        """The models this key can use for transcribing, best first."""
        from urllib.request import Request as HttpRequest
        if self.service == "gemini":
            names, token = [], ""
            for _ in range(10):                          # pages of up to 1000
                req = HttpRequest(f"{self.base}/models?pageSize=1000" + (f"&pageToken={token}" if token else ""),
                                  headers={"x-goog-api-key": self.key, **core._USER_AGENT})
                with self._open(req, timeout=20) as r:
                    doc = json.loads(r.read().decode("utf-8"))
                for m in doc.get("models") or []:
                    if "generateContent" in (m.get("supportedGenerationMethods") or []):
                        names.append(str(m.get("name", "")).removeprefix("models/"))
                token = doc.get("nextPageToken") or ""
                if not token:
                    break
            usable = [n for n in names if n.startswith("gemini-") and not any(x in n for x in _NOT_FOR_AUDIO)]
            best = pick_model(usable)
            return sorted(usable, key=lambda m: (m != best, not m.endswith("-latest"),
                                                 "preview" in m or "exp" in m, [-x for x in _version(m)], m))
        req = HttpRequest(self.base + "/models", headers={"Authorization": f"Bearer {self.key}",
                                                          **core._USER_AGENT})
        with self._open(req, timeout=20) as r:
            doc = json.loads(r.read().decode("utf-8"))
        ids = [str(m.get("id", "")) for m in doc.get("data") or []]
        return sorted(i for i in ids if "whisper" in i)

    # -- OpenAI and Groq: the Whisper API --
    def _whisper(self, part: Request):
        from urllib.request import Request as HttpRequest
        translate = part.task == "translate"
        model = self.model
        if translate and self.service == "groq":
            model = "whisper-large-v3"                  # Groq translates with this one only
        fields = [("model", model), ("response_format", "verbose_json"), ("temperature", "0")]
        if not translate:
            fields += [("timestamp_granularities[]", "word"), ("timestamp_granularities[]", "segment")]
            if part.language and part.language not in ONLY_HERE:       # Whisper refuses those
                fields.append(("language", part.language))
        if part.prompt.strip():
            fields.append(("prompt", part.prompt.strip()[-PROMPT_CHARS:]))
        body, kind = _multipart(fields, "part.flac", part.data, "audio/flac")
        path = "/audio/translations" if translate else "/audio/transcriptions"
        req = HttpRequest(self.base + path, data=body, method="POST",
                          headers={"Authorization": f"Bearer {self.key}", "Content-Type": kind, **core._USER_AGENT})
        with self._open(req) as r:
            doc = json.loads(r.read().decode("utf-8"))
        return whisper_segments(doc, 0.0, part.length), _language_code(doc.get("language"))

    # -- Gemini: audio in, lines with times out (as JSON) --
    def _gemini(self, part: Request):
        from urllib.request import Request as HttpRequest
        ask = ("Transcribe this recording word for word, in the language spoken"
               + (f" (language code {part.language})" if part.language else "")
               + (". Then give the English translation instead of the original words" if part.task == "translate"
                  else "")
               + ". Split it into short lines of one sentence or less, the way subtitles are cut, each with its "
                 "start and end time in seconds from the beginning of this recording, which is "
               + f"{part.length:.0f} seconds long. Keep every word, including repetitions; leave out sounds that "
                 "aren't speech, and write nothing for silence. Also give the ISO 639-1 code of the language "
                 "spoken.")
        if part.prompt.strip():
            ask += " Names and terms that may come up: " + part.prompt.strip()[:PROMPT_CHARS]
        schema = {"type": "OBJECT", "properties": {
            "language": {"type": "STRING"},
            "segments": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                "start": {"type": "NUMBER"}, "end": {"type": "NUMBER"}, "text": {"type": "STRING"}},
                "required": ["start", "end", "text"]}}},
            "required": ["segments"]}
        body = {"contents": [{"parts": [
                    {"inline_data": {"mime_type": "audio/flac", "data": base64.b64encode(part.data).decode()}},
                    {"text": ask}]}],
                "generationConfig": {"responseMimeType": "application/json",   # Gemini 3 wants its own temperature
                                     "responseSchema": schema, "maxOutputTokens": 32768}}
        from urllib.parse import quote
        req = HttpRequest(f"{self.base}/models/{quote(self.model, safe='-._~')}:streamGenerateContent?alt=sse",
                          method="POST", data=json.dumps(body).encode("utf-8"),
                          headers={"x-goog-api-key": self.key, "Content-Type": "application/json",
                                   **core._USER_AGENT})
        text, finish, blocked, answered = "", None, None, False
        lines, length = LineReader(), max(part.length, 0.001)
        with self._open(req) as r:
            for doc in self._events(r):
                if doc.get("error"):                     # a failure after the answer had begun
                    err = doc["error"]
                    code = err.get("code") if isinstance(err, dict) else None
                    from urllib.error import HTTPError
                    raise HTTPError(req.full_url, int(code or 500), "", {},
                                    io.BytesIO(json.dumps(doc).encode("utf-8")))
                blocked = (doc.get("promptFeedback") or {}).get("blockReason") or blocked
                for candidate in (doc.get("candidates") or [])[:1]:
                    answered = True
                    finish = candidate.get("finishReason") or finish
                    piece = "".join(p.get("text", "") for p in (candidate.get("content") or {}).get("parts") or []
                                    if not p.get("thought"))
                    text += piece
                    fresh = lines.feed(piece)
                    if fresh and self.progress:
                        shown = gemini_segments({"segments": fresh}, 0.0, length)
                        if shown:
                            self.progress("writing", at=shown[-1].end,
                                          lines=[(seg.start, seg.text.strip()) for seg in shown])
        if not answered:
            raise OnlineError(f"Gemini didn't transcribe this part{f' ({blocked})' if blocked else ''}.", "other")
        try:
            answer = json.loads(text)
        except ValueError as exc:
            if finish == "MAX_TOKENS":
                raise OnlineError("Gemini's answer was cut off. Try a shorter recording, or another model.",
                                  "other") from exc
            raise OnlineError("Gemini's answer couldn't be read. Try again, or transcribe on this computer.",
                              "other") from exc
        return gemini_segments(answer, 0.0, part.length), _language_code(answer.get("language"))

    @staticmethod
    def _events(response):
        """The JSON documents of a streamed answer ("data: {...}" lines), or of a plain one."""
        plain = []
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("data:"):
                if line[5:].strip() not in ("", "[DONE]"):
                    yield json.loads(line[5:])
            elif line and not line.startswith((":", "event:", "id:", "retry:")):
                plain.append(line)
        if plain:
            doc = json.loads("\n".join(plain))
            yield from doc if isinstance(doc, list) else [doc]

    def check(self) -> None:
        """A quick request that only checks the key works (no audio is sent)."""
        from urllib.request import Request as HttpRequest
        if self.service == "gemini":
            req = HttpRequest(f"{self.base}/models?pageSize=1", headers={"x-goog-api-key": self.key,
                                                                         **core._USER_AGENT})
        else:
            req = HttpRequest(self.base + "/models", headers={"Authorization": f"Bearer {self.key}",
                                                              **core._USER_AGENT})
        try:
            with self._open(req, timeout=20) as r:
                r.read()
        except Exception as exc:
            raise _problem(self.service, exc) from exc


# --------------------------------------------------------------------------- #
# The engine
# --------------------------------------------------------------------------- #
class OnlineEngine:
    """Transcribes with an online service. Drop-in for core.Engine in run_batch."""

    on_gpu = False
    allow_gpu = False
    gpu_note = ""

    def __init__(self, service: str, key: str, model: str = "", address: str = "", client: Client | None = None,
                 sleep=time.sleep):
        self.client = client or Client(service, key, model, address)
        self.service, self.model = service, self.client.model
        self.device = f"online/{service}/{self.model}"
        self.last_audio = None
        self._sleep = sleep
        self.stopped = None                         # asked now and then: True means the file was taken off the list
        self.cancel = None                          # a threading.Event: stop at once, even mid-request
        # on_progress(stage, **data) while a file is transcribed. Stages, in order:
        #   reading: the recording is being opened       preparing: a part is being made ready
        #   uploading(sent,size)                         working: the service is listening to the part
        #   writing(at,lines): text as it is written     waiting(seconds,reason): before trying again
        #   received: the part is done
        # All but reading also carry part, parts, start, length (seconds) and pct of the whole file.
        self.on_progress = None

    @property
    def loaded_model(self) -> str:
        return engine_key(self.service, self.model)

    @property
    def word_times(self) -> bool:
        return self.service in WORD_TIMES

    def load(self, *args, **kwargs) -> None:       # nothing to download or load
        return None

    def unload(self) -> None:
        self.last_audio = None

    def use_cpu(self) -> None:
        return None

    def _report(self, where: dict, stage: str, **data):
        if not self.on_progress:
            return
        start, length = where.get("start", 0.0), where.get("length", 0.0)
        done = {"uploading": UPLOAD_SHARE * data.get("sent", 0) / max(data.get("size", 1), 1),
                "working": UPLOAD_SHARE, "received": 1.0,
                "writing": UPLOAD_SHARE + (0.95 - UPLOAD_SHARE) * min(data.get("at", 0) / max(length, 0.001), 1),
                }.get(stage, 0.0)
        if stage == "writing":                       # times in the recording, not in the part
            data["at"] += start
            data["lines"] = [(t + start, text) for t, text in data["lines"]]
        pct = min((start + length * done) / max(where.get("duration", 0), 0.001), 1.0) * 100 if where else 0.0
        self.on_progress(stage, pct=pct, **where, **data)

    def _stopped(self) -> bool:
        return (self.cancel is not None and self.cancel.is_set()) or bool(self.stopped and self.stopped())

    def _attempt(self, part: Request, where: dict):
        """One request, on a thread of its own so that Stop doesn't have to wait for the answer."""
        box, live = {}, [True]

        def report(stage, **data):
            if live[0]:
                self._report(where, stage, **data)

        def work():
            try:
                box["result"] = self.client.transcribe(part)
            except BaseException as exc:
                box["error"] = exc
        self.client.progress = report
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        while thread.is_alive():
            thread.join(0.1)
            if self._stopped():
                live[0] = False
                raise core.StopTranscription
        if "error" in box:
            raise box["error"]
        return box["result"]

    def _send(self, part: Request, where: dict | None = None):
        """One part, tried again after a short wait if the connection or the service hiccups."""
        where = where or {}
        for wait in (*RETRIES, None):
            try:
                result = self._attempt(part, where)
                if getattr(self.client, "replaced", None) and self.model != self.client.model:
                    self.model = self.client.model      # a retired model was replaced: say which is used
                    self.device = f"online/{self.service}/{self.model}"
                self._report(where, "received")
                return result
            except core.StopTranscription:
                raise
            except Exception as exc:
                err = _problem(self.service, exc)
                if wait is None or not _transient(err):
                    raise err from exc
                wait = max(wait, _asked_to_wait(exc))
                self._report(where, "waiting", seconds=wait, reason=err.kind)
                for _ in range(int(wait * 10)):
                    if self._stopped():
                        raise core.StopTranscription from exc
                    self._sleep(0.1)
        raise OnlineError("unreachable")            # pragma: no cover

    def transcribe(self, media: Path, language: str | None, vad: bool, start: float = 0.0, beam_size: int = 5,
                   prompt: str = "", task: str = "transcribe", words: bool = False, guard: bool = False,
                   denoise: bool = False):
        """Returns (lazy segment iterator, info), like core.Engine.transcribe. Parts are sent one at a
        time as the segments are read, and on_progress hears about every step."""
        self._report({}, "reading")
        self.damage = {}
        audio = core.decode_audio(media, report=self.damage, stopped=self._stopped)
        self.last_audio = audio                     # for telling speakers apart afterwards
        if denoise:
            from .denoise import reduce_noise
            audio = reduce_noise(audio)
        rate = core.SAMPLE_RATE
        duration = len(audio) / rate
        parts = plan_parts(audio, start, PART_LENGTH.get(self.service, PART_SECONDS))
        info = SimpleNamespace(language=language, language_probability=None, duration=duration)
        if not parts:
            return iter(()), info

        def send(n, language):
            a, b = parts[n]
            where = dict(part=n + 1, parts=len(parts), start=a / rate, length=(b - a) / rate, duration=duration)
            self._report(where, "preparing")
            return self._send(Request(flac_bytes(audio[a:b]), (b - a) / rate, language, prompt, task), where)

        # The first part is sent now, so the language is known before the first line is shown.
        first, found = send(0, language)
        info.language = language or found
        lang = info.language

        def shifted(segs, offset):
            for s in segs:
                s.start += offset
                s.end += offset
                for w in s.words or ():
                    w.start += offset
                    w.end += offset
                yield s

        def all_parts():
            yield from shifted(first, parts[0][0] / rate)
            for n in range(1, len(parts)):
                segs, _ = send(n, lang)
                yield from shifted(segs, parts[n][0] / rate)
        return all_parts(), info


ENV_KEYS = {"openai": ("OPENAI_API_KEY",), "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
            "groq": ("GROQ_API_KEY",)}


def key_for(service: str) -> str:
    """The key saved in the app for *service*, else the usual environment variable."""
    import os

    from . import keys
    found = keys.get(service) or next((os.environ[v] for v in ENV_KEYS.get(service, ()) if os.environ.get(v)), "")
    return "".join(c for c in found if "!" <= c <= "~")             # nothing a request can't carry


def engine_for(service: str, model: str = "", key: str | None = None) -> OnlineEngine:
    """An engine using the key saved for *service*."""
    return OnlineEngine(service, key_for(service) if key is None else key, model)
