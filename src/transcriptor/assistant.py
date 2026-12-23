"""The assistant: summaries, chapters, answers and translations of a transcript.

It runs either on this computer (a small Qwen language model through llama.cpp for writing, and
Meta's NLLB model through CTranslate2 for translating) or through the user's own AI account:
Claude, ChatGPT, Gemini, or anything that speaks the common OpenAI-compatible protocol, such as
Ollama or LM Studio. Nothing here knows about the interface; long transcripts are handled in parts
so even the small local model can summarise a two-hour lecture.
"""

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable, List

from . import core
from .i18n import tr

# --------------------------------------------------------------------------- #
# What can run it
# --------------------------------------------------------------------------- #
# key -> (hub repository, file, MB, label, the model thinks out loud unless told not to)
LOCAL_MODELS = {
    "standard": ("unsloth/Qwen3-1.7B-GGUF", "Qwen3-1.7B-Q4_K_M.gguf", 1107, "Standard", True),
    "better": ("unsloth/Qwen3-4B-Instruct-2507-GGUF", "Qwen3-4B-Instruct-2507-Q4_K_M.gguf", 2497, "Better", False),
}
LOCAL_CONTEXT = 8192                 # tokens the local model reads at once
TRANSLATOR = ("JustFrederik/nllb-200-distilled-600M-ct2-int8",
              ("model.bin", "config.json", "shared_vocabulary.txt", "tokenizer.json"), 640)

# key -> (label, protocol, address, needs a key)
SERVICES = {
    "claude": ("Claude (Anthropic)", "anthropic", "", True),
    "openai": ("ChatGPT (OpenAI)", "openai", "https://api.openai.com/v1", True),
    "gemini": ("Google Gemini", "openai", "https://generativelanguage.googleapis.com/v1beta/openai", True),
    "groq": ("Groq", "openai", "https://api.groq.com/openai/v1", True),
    "ollama": ("Ollama (on this computer)", "openai", "http://localhost:11434/v1", False),
    "lmstudio": ("LM Studio (on this computer)", "openai", "http://localhost:1234/v1", False),
    "custom": ("Other (OpenAI-compatible)", "openai", "", False),
}
CLAUDE_MODELS = [("claude-opus-5-5", "Claude Opus 5.5 · best"),
                 ("claude-sonnet-5-5", "Claude Sonnet 5.5 · faster, costs less"),
                 ("claude-haiku-5-5", "Claude Haiku 5.5 · fastest, costs least")]
PRIVACY = {"claude": "Anthropic", "openai": "OpenAI", "gemini": "Google", "groq": "Groq"}


class AssistantError(RuntimeError):
    """Something went wrong, with a message meant for people."""


class Cancelled(core.StopTranscription):
    """The user pressed Stop."""


Text = Callable[[str], None]           # receives the answer as it is written
Progress = Callable[[str, float], None]   # what is happening, 0..1 (or -1: no fraction)


def local_dir(kind: str) -> Path:
    return core.app_data_dir() / "assistant" / kind


def local_ready(model: str) -> bool:
    return core.files_ready(local_dir(model))


def translator_ready() -> bool:
    return core.files_ready(local_dir("translator"))


def _download(kind: str, repo: str, files, progress: Progress | None, cancel, label: str, mb: int) -> Path:
    def show(done, total):
        if progress:
            progress(tr("Downloading {label} ({value:,.0f} of {value2:,.0f} MB, only once)").format(label=label, value=done / 1048576, value2=total / 1048576),
                     done / total if total else -1)
    try:
        return core.download_files(repo, files, local_dir(kind), show, cancel)
    except core.StopTranscription:
        raise Cancelled from None
    except Exception as exc:
        raise AssistantError(tr("Could not download {label} ({mb:,} MB). Check your internet connection and try again; it continues where it stopped.").format(label=label, mb=mb)) from exc


# --------------------------------------------------------------------------- #
# Writers: something that answers a conversation
# --------------------------------------------------------------------------- #
class Writer:
    label = ""
    context = LOCAL_CONTEXT           # tokens it can read at once (roughly)
    online = False

    def chat(self, system: str, messages: list, on_text: Text | None = None,
             cancel: threading.Event | None = None, max_tokens: int = 2000) -> str:
        raise NotImplementedError


_loaded: dict = {}                    # the local model stays loaded between requests


def apple_gpu() -> bool:
    """A Mac with Apple Silicon, whose llama.cpp is built with Metal."""
    import platform
    import sys
    return sys.platform == "darwin" and platform.machine() == "arm64"


def cpu_can_run_local() -> bool:
    """The local assistant is built for AVX2 processors (Intel and AMD since about 2013)."""
    import platform
    import sys
    if sys.platform == "win32":
        try:
            import ctypes
            return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))   # PF_AVX2_INSTRUCTIONS_AVAILABLE
        except (AttributeError, OSError):
            return True
    if platform.machine().lower() not in ("x86_64", "amd64"):
        return True
    if sys.platform == "darwin":                  # an Intel Mac
        import subprocess
        try:
            out = subprocess.run(["/usr/sbin/sysctl", "-n", "machdep.cpu.leaf7_features"],
                                 capture_output=True, text=True, timeout=5).stdout
            return "AVX2" in out.upper()
        except (OSError, subprocess.SubprocessError):
            return True
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            return " avx2" in f.read()
    except OSError:
        return True


TOO_OLD = ("This computer's processor is too old for the on-this-computer assistant. Choose “My AI account” in "
           "Settings › Assistant to use Claude, ChatGPT, Gemini or Ollama instead.")


class LocalWriter(Writer):
    def __init__(self, model: str = "better", progress: Progress | None = None, cancel=None):
        if not cpu_can_run_local():
            raise AssistantError(TOO_OLD)
        repo, file, mb, label, thinks = LOCAL_MODELS[model]
        self.label, self.thinks = f"on this computer ({label} model)", thinks
        folder = _download(model, repo, [file], progress, cancel, f"the {label} assistant model", mb)
        if _loaded.get("key") != model:
            if progress:
                progress(tr("Loading the assistant model…"), -1)
            try:
                from llama_cpp import Llama
            except ImportError as exc:
                raise AssistantError(tr("The on-this-computer assistant isn't installed in this copy of Transcriptor.")) from exc
            _loaded.clear()
            try:
                options = dict(model_path=str(folder / file), n_ctx=LOCAL_CONTEXT, n_threads=core.auto_threads(),
                               verbose=False)
                try:                          # Apple Silicon: the whole model on the GPU, through Metal
                    llm = Llama(**options, n_gpu_layers=-1) if apple_gpu() else Llama(**options)
                except ValueError:
                    if not apple_gpu():
                        raise
                    llm = Llama(**options)    # Metal refused (a virtual Mac, say): the processor will do
            except OSError as exc:            # 0xc000001d: an instruction this processor lacks
                raise AssistantError(TOO_OLD) from exc
            except ValueError as exc:
                raise AssistantError(tr("The {label} model couldn't be loaded; it may be damaged. Delete the folder {folder} and try again.").format(label=label, folder=folder)) from exc
            _loaded.update(key=model, llm=llm)
        self.llm = _loaded["llm"]

    def chat(self, system, messages, on_text=None, cancel=None, max_tokens=2000):
        msgs = [{"role": "system", "content": system}] + [dict(m) for m in messages]
        if self.thinks:                                   # Qwen3's switch for a direct answer
            msgs[-1]["content"] += "\n/no_think"
        out, hidden = [], False
        for chunk in self.llm.create_chat_completion(messages=msgs, stream=True, temperature=0.3,
                                                     max_tokens=max_tokens):
            if cancel is not None and cancel.is_set():
                raise Cancelled
            piece = chunk["choices"][0]["delta"].get("content") or ""
            out.append(piece)
            so_far = "".join(out)
            if "<think>" in so_far and "</think>" not in so_far:
                hidden = True                             # don't show the model thinking aloud
                continue
            if hidden:
                hidden = False
                piece = so_far.split("</think>", 1)[1].lstrip()
            if piece and on_text:
                on_text(piece)
        return _strip_thinking("".join(out))


def _strip_thinking(text: str) -> str:
    return re.sub(r"<think>.*?</think>\s*", "", text, flags=re.S).strip()


class ClaudeWriter(Writer):
    online = True
    context = 400_000

    def __init__(self, key: str, model: str = "claude-opus-5-5"):
        if not key:
            raise AssistantError(tr("Add your Claude API key in Settings › Assistant."))
        try:
            import anthropic
        except ImportError as exc:
            raise AssistantError(tr("The Claude connection isn't installed in this copy of Transcriptor.")) from exc
        self.anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=600)
        self.model = model or CLAUDE_MODELS[0][0]
        self.label = f"with your Claude account ({dict(CLAUDE_MODELS).get(self.model, self.model).split(' · ')[0]})"

    def chat(self, system, messages, on_text=None, cancel=None, max_tokens=2000):
        a = self.anthropic
        params = dict(model=self.model, max_tokens=max(max_tokens, 4000), system=system, messages=messages)
        try:
            if self.model.startswith("claude-haiku"):     # no server-side fallback for Haiku
                stream = self.client.messages.stream(**params)
            else:                                         # a declined request is retried on another model
                stream = self.client.beta.messages.stream(betas=["server-side-fallback-2026-07-01"],
                                                          fallbacks="default", **params)
            with stream as s:
                for text in s.text_stream:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled
                    if on_text:
                        on_text(text)
                final = s.get_final_message()
        except a.AuthenticationError as exc:
            raise AssistantError(tr("Claude didn't accept the API key. Check it in Settings › Assistant.")) from exc
        except a.PermissionDeniedError as exc:
            raise AssistantError(tr("This API key isn't allowed to use that Claude model.")) from exc
        except a.NotFoundError as exc:
            raise AssistantError(tr("Claude doesn't know the model “{model}”. Choose another in Settings.").format(model=self.model)) from exc
        except a.RateLimitError as exc:
            raise AssistantError(tr("Claude is busy or your account's limit was reached. Try again in a minute.")) from exc
        except a.APIStatusError as exc:
            raise AssistantError(tr("Claude reported a problem ({status_code}). Try again later.").format(status_code=exc.status_code)) from exc
        except a.APIConnectionError as exc:
            raise AssistantError(tr("Couldn't reach Claude. Check your internet connection.")) from exc
        if final.stop_reason == "refusal":
            raise AssistantError(tr("Claude declined to work on this transcript."))
        return "".join(b.text for b in final.content if b.type == "text").strip()


class OpenAIWriter(Writer):
    """ChatGPT, Gemini, Ollama, LM Studio and others, through the OpenAI-compatible chat API."""
    online = True

    def __init__(self, service: str, key: str = "", model: str = "", address: str = ""):
        label, _proto, default_address, needs_key = SERVICES[service]
        self.base = (address or default_address).rstrip("/")
        if not self.base:
            raise AssistantError(tr("Enter the service's address in Settings › Assistant."))
        if needs_key and not key:
            raise AssistantError(tr("Add your {value} API key in Settings › Assistant.").format(value=label.split(' (')[0]))
        if not model:
            raise AssistantError(tr("Choose a model in Settings › Assistant."))
        self.key, self.model, self.service = key, model, service
        self.local_server = service in ("ollama", "lmstudio") or self.base.startswith(("http://localhost",
                                                                                        "http://127."))
        self.context = 8000 if self.local_server else 100_000
        self.label = f"with {label.split(' (')[0]} ({model})"

    def _request(self, path: str, body: dict | None = None, timeout: float = 600):
        from urllib.request import Request, urlopen
        headers = {"Content-Type": "application/json", **core._USER_AGENT}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = Request(self.base + path, data=data, headers=headers, method="POST" if body is not None else "GET")
        return urlopen(req, timeout=timeout, context=core._ssl_context() if self.base.startswith("https") else None)

    def models(self) -> List[str]:
        try:
            with self._request("/models", timeout=20) as r:
                data = json.loads(r.read().decode("utf-8"))
        except Exception as exc:
            raise _http_problem(exc, self.service) from exc
        ids = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
        return sorted({i.removeprefix("models/") for i in ids})

    def chat(self, system, messages, on_text=None, cancel=None, max_tokens=2000):
        body = {"model": self.model, "stream": True, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}] + list(messages)}
        out = []
        try:
            with self._request("/chat/completions", body) as r:
                for raw in r:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        choice = json.loads(payload)["choices"][0]
                    except (ValueError, KeyError, IndexError):
                        continue
                    piece = (choice.get("delta") or {}).get("content") or ""
                    if piece:
                        out.append(piece)
                        if on_text:
                            on_text(piece)
        except Cancelled:
            raise
        except Exception as exc:
            raise _http_problem(exc, self.service) from exc
        return _strip_thinking("".join(out))


def _http_problem(exc: Exception, service: str) -> AssistantError:
    from urllib.error import HTTPError, URLError
    name = SERVICES[service][0].split(" (")[0]
    if isinstance(exc, HTTPError):
        if exc.code in (401, 403):
            return AssistantError(tr("{name} didn't accept the API key. Check it in Settings › Assistant.").format(name=name))
        if exc.code == 404:
            return AssistantError(tr("{name} doesn't know that model or address. Check Settings › Assistant.").format(name=name))
        if exc.code == 429:
            return AssistantError(tr("{name} is busy or your account's limit was reached. Try again in a minute.").format(name=name))
        return AssistantError(tr("{name} reported a problem ({code}). Try again later.").format(name=name, code=exc.code))
    if isinstance(exc, (URLError, OSError)):
        if service in ("ollama", "lmstudio"):
            return AssistantError(tr("Couldn't reach {name}. Make sure it is running on this computer.").format(name=name))
        return AssistantError(tr("Couldn't reach {name}. Check your internet connection.").format(name=name))
    return AssistantError(f"{name}: {exc}")


def writer_for(cfg, progress: Progress | None = None, cancel=None) -> Writer:
    """The writer the settings ask for (*cfg*: an AppConfig, or anything with the same fields)."""
    if cfg.assistant != "account":
        return LocalWriter(cfg.local_model, progress, cancel)
    from . import keys
    service = cfg.service
    if SERVICES[service][1] == "anthropic":
        return ClaudeWriter(keys.get(service), cfg.service_models.get(service, CLAUDE_MODELS[0][0]))
    model = cfg.service_models.get(service, "")
    if service == "gemini":
        from .online import RETIRED
        if not model or model.removeprefix("models/") in RETIRED["gemini"]:
            model = "gemini-flash-latest"          # Google's name for its current Flash model
    return OpenAIWriter(service, keys.get(service), model, cfg.service_urls.get(service, ""))


# --------------------------------------------------------------------------- #
# Turning a transcript into text a model reads
# --------------------------------------------------------------------------- #
def tokens(text: str) -> int:
    """A cautious estimate of how many tokens a model needs for *text*."""
    return len(text.encode("utf-8")) // 3 + 1


def transcript_lines(segments, speakers=None) -> List[str]:
    """"[12:34] Speaker 1: text" per line (without the time when the transcript has none)."""
    out = []
    for i, (start, _end, text) in enumerate(segments):
        who = speakers[i] if speakers and i < len(speakers) else 0
        stamp = f"[{core.format_clock(start)}] " if start >= 0 else ""
        out.append(f"{stamp}{core.speaker_label(who) + ': ' if who else ''}{text}")
    return out


def parts(lines: List[str], budget: int) -> List[List[str]]:
    """The lines in consecutive groups of at most *budget* tokens each."""
    groups, cur, size = [], [], 0
    for line in lines:
        n = tokens(line) + 1
        if cur and size + n > budget:
            groups.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += n
    if cur:
        groups.append(cur)
    return groups


def fingerprint(segments) -> str:
    """Changes whenever the transcript's text does (so saved results can say they're outdated)."""
    return hashlib.sha1("\n".join(t for _, _, t in segments).encode("utf-8")).hexdigest()[:16]


def language_name(code: str | None) -> str:
    return core.LANGUAGE_NAMES.get(code or "", "").split(" (")[0] if code else ""


# --------------------------------------------------------------------------- #
# Summaries
# --------------------------------------------------------------------------- #
SUMMARY_RULES = (
    "Use Markdown with exactly these four sections, in this order:\n"
    "## Summary\nThree to six sentences on what the recording is about and its main conclusions.\n"
    "## Key points\nBullet points with the most important facts, ideas and arguments.\n"
    "## Decisions and action items\nBullet points. A decision is anything agreed or changed (such as a new "
    "date). An action item is any task someone is asked to do, including tasks given to the audience such as "
    "reading, homework or preparation, with the deadline and who does it when said. Write 'None' only if "
    "there are none.\n"
    "## Chapters\nOne bullet per topic, in order, each starting with the time the topic starts, copied from "
    "the transcript, then a short title of a few words in your own words, for example:\n"
    "- [0:00] Introduction\n- [4:12] How the light reactions work\n"
    "Group the lines into 3 to 12 topics; never one chapter per line.\n"
    "Only state what the recording says; never invent facts, names or numbers.")


def tidy(text: str) -> str:
    """Small models sometimes write time ranges, [0:05-0:12] (keep the start only), or repeat a line."""
    out = []
    for line in text.splitlines():
        if not (out and line.strip() and line.strip() == out[-1].strip()):
            out.append(line)
    text = "\n".join(out)
    return re.sub(r"\[(\d{1,2}:\d\d(?::\d\d)?)\s*[-–—]\s*\d{1,2}:\d\d(?::\d\d)?\]", r"[\1]", text)


def _write_in(language: str | None, source_language: str | None) -> str:
    target = language_name(language) or language_name(source_language)
    return f"Write in {target}." if target else "Write in the language of the transcript."


def summarise(writer: Writer, segments, speakers=None, language: str | None = None,
              source_language: str | None = None, progress: Progress | None = None,
              on_text: Text | None = None, cancel=None) -> str:
    """The summary, key points, decisions and action items, and chapters, as Markdown.

    The small local models write English far better than other languages, so on this computer a
    summary in another language is written in English and then translated by the translation
    model, line by line, keeping its headings, bullets and times."""
    target = language or source_language
    if isinstance(writer, LocalWriter) and target and target != "en" and target in NLLB:
        def note(text, frac):
            if progress:
                progress(text.replace("Writing the summary", "Writing the summary in English first, then "
                                      f"translating it into {language_name(target)}"), frac)
        english = _summarise(writer, segments, speakers, "en", source_language, note, on_text, cancel)
        return translate_markdown(english, target, progress, cancel)
    return _summarise(writer, segments, speakers, language, source_language, progress, on_text, cancel)


def translate_markdown(text: str, target: str, progress: Progress | None = None, cancel=None) -> str:
    """Translate Markdown from English line by line, keeping the marks and [m:ss] times."""
    keep = re.compile(r"^(\s*(?:#{1,6}\s+|[-*]\s+|\d+\.\s+)?(?:\[\d{1,2}(?::\d\d){1,2}\]\s*)?)(.*)$")
    lines = text.splitlines()
    parts = [keep.match(line).groups() for line in lines]
    todo = [i for i, (_, rest) in enumerate(parts) if re.search(r"\w", rest)]
    if progress:
        progress(tr("Translating the summary into {language_name}…").format(language_name=language_name(target)), -1)
    done = translate([parts[i][1].replace("**", "") for i in todo], "en", target, None, None, cancel)
    out = [prefix + rest for prefix, rest in parts]
    for i, t in zip(todo, done, strict=True):
        out[i] = parts[i][0] + t
    return "\n".join(out)


def _summarise(writer: Writer, segments, speakers=None, language: str | None = None,
               source_language: str | None = None, progress: Progress | None = None,
               on_text: Text | None = None, cancel=None) -> str:
    lines = transcript_lines(segments, speakers)
    system = ("You summarise transcripts of recordings: lectures, meetings, interviews and talks. "
              + _write_in(language, source_language) + "\n" + SUMMARY_RULES)
    budget = writer.context - 2500
    if tokens("\n".join(lines)) <= budget:
        if progress:
            progress(tr("Writing the summary…"), -1)
        return tidy(writer.chat(system, [{"role": "user", "content": "Transcript:\n" + "\n".join(lines)}],
                                on_text, cancel, max_tokens=1800))
    # Too long to read at once: take notes on each part, then summarise the notes.
    groups = parts(lines, min(budget, 6000))
    notes = []
    note_system = ("You take notes on one part of a longer transcript. " + _write_in(language, source_language)
                   + " Write concise bullet points: topics with the [m:ss] time where each starts, key facts, "
                   "decisions, tasks and deadlines. Only what this part says.")
    for i, group in enumerate(groups, 1):
        if progress:
            progress(tr("Reading part {i} of {len}…").format(i=i, len=len(groups)), (i - 1) / (len(groups) + 1))
        notes.append(writer.chat(note_system, [{"role": "user", "content": "\n".join(group)}],
                                 None, cancel, max_tokens=900))
    if progress:
        progress(tr("Writing the summary…"), len(groups) / (len(groups) + 1))
    joined = "\n\n".join(f"Notes on part {i} of {len(notes)}:\n{n}" for i, n in enumerate(notes, 1))
    return tidy(writer.chat(system + "\nYou are given notes on consecutive parts of one recording, not the transcript "
                       "itself; summarise the whole recording.",
                            [{"role": "user", "content": joined}], on_text, cancel, max_tokens=1800))


# --------------------------------------------------------------------------- #
# Questions
# --------------------------------------------------------------------------- #
def _relevant(lines: List[str], question: str, budget: int) -> List[str]:
    """The parts of a long transcript that best match *question*, kept in order."""
    words = {w for w in re.findall(r"\w{3,}", question.lower())}
    groups = parts(lines, 700)
    scored = sorted(range(len(groups)), key=lambda i: -sum(
        line.lower().count(w) for line in groups[i] for w in words))
    chosen, size = set(), 0
    for i in scored:
        n = sum(tokens(line) for line in groups[i])
        if size + n > budget:
            break
        chosen.add(i)
        size += n
    return [line for i in sorted(chosen) for line in groups[i]]


def answer(writer: Writer, segments, question: str, history=(), speakers=None,
           on_text: Text | None = None, cancel=None) -> str:
    """Answer a question about the recording, pointing to [m:ss] times."""
    lines = transcript_lines(segments, speakers)
    budget = writer.context - 2500
    whole = tokens("\n".join(lines)) <= budget
    context = lines if whole else _relevant(lines, question, budget)
    system = ("You answer questions about a recording, using only its transcript below. Answer in the language "
              "of the question. Be concise. After each fact, cite the time it is said as [m:ss], copied exactly "
              "from the transcript. If the transcript doesn't say, answer that it isn't mentioned.\n\n"
              + ("Transcript:\n" if whole else "Parts of the transcript that match the question:\n")
              + "\n".join(context))
    messages = []
    for q, a in list(history)[-4:]:
        messages += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    messages.append({"role": "user", "content": question})
    return tidy(writer.chat(system, messages, on_text, cancel, max_tokens=900))


# --------------------------------------------------------------------------- #
# Translation
# --------------------------------------------------------------------------- #
# Whisper's language codes -> NLLB's (only the languages NLLB knows)
NLLB = {
    "af": "afr_Latn", "am": "amh_Ethi", "ar": "arb_Arab", "as": "asm_Beng", "az": "azj_Latn", "ba": "bak_Cyrl",
    "be": "bel_Cyrl", "bg": "bul_Cyrl", "bn": "ben_Beng", "bo": "bod_Tibt", "bs": "bos_Latn", "ca": "cat_Latn",
    "cs": "ces_Latn", "cy": "cym_Latn", "da": "dan_Latn", "de": "deu_Latn", "el": "ell_Grek", "en": "eng_Latn",
    "es": "spa_Latn", "et": "est_Latn", "eu": "eus_Latn", "fa": "pes_Arab", "fi": "fin_Latn", "fo": "fao_Latn",
    "fr": "fra_Latn", "gl": "glg_Latn", "gu": "guj_Gujr", "ha": "hau_Latn", "he": "heb_Hebr", "hi": "hin_Deva",
    "hr": "hrv_Latn", "ht": "hat_Latn", "hu": "hun_Latn", "hy": "hye_Armn", "id": "ind_Latn", "is": "isl_Latn",
    "it": "ita_Latn", "ja": "jpn_Jpan", "jw": "jav_Latn", "ka": "kat_Geor", "kk": "kaz_Cyrl", "km": "khm_Khmr",
    "kn": "kan_Knda", "ko": "kor_Hang", "lb": "ltz_Latn", "ln": "lin_Latn", "lo": "lao_Laoo", "lt": "lit_Latn",
    "lv": "lvs_Latn", "mg": "plt_Latn", "mi": "mri_Latn", "mk": "mkd_Cyrl", "ml": "mal_Mlym", "mn": "khk_Cyrl",
    "mr": "mar_Deva", "ms": "zsm_Latn", "mt": "mlt_Latn", "my": "mya_Mymr", "ne": "npi_Deva", "nl": "nld_Latn",
    "nn": "nno_Latn", "no": "nob_Latn", "oc": "oci_Latn", "pa": "pan_Guru", "pl": "pol_Latn", "ps": "pbt_Arab",
    "pt": "por_Latn", "ro": "ron_Latn", "ru": "rus_Cyrl", "sa": "san_Deva", "sd": "snd_Arab", "si": "sin_Sinh",
    "sk": "slk_Latn", "sl": "slv_Latn", "sn": "sna_Latn", "so": "som_Latn", "sq": "als_Latn", "sr": "srp_Cyrl",
    "su": "sun_Latn", "sv": "swe_Latn", "sw": "swh_Latn", "ta": "tam_Taml", "te": "tel_Telu", "tg": "tgk_Cyrl",
    "th": "tha_Thai", "tk": "tuk_Latn", "tl": "tgl_Latn", "tr": "tur_Latn", "tt": "tat_Cyrl", "uk": "ukr_Cyrl",
    "ur": "urd_Arab", "uz": "uzn_Latn", "vi": "vie_Latn", "yi": "ydd_Hebr", "yo": "yor_Latn", "yue": "yue_Hant",
    "zh": "zho_Hans",
}

_translator: dict = {}


def _local_translator(progress: Progress | None, cancel):
    folder = _download("translator", TRANSLATOR[0], TRANSLATOR[1], progress, cancel,
                       "the translation model", TRANSLATOR[2])
    if "model" not in _translator:
        import ctranslate2
        from tokenizers import Tokenizer
        _translator["model"] = ctranslate2.Translator(str(folder), device="cpu", compute_type="int8",
                                                      intra_threads=core.auto_threads())
        _translator["tok"] = Tokenizer.from_file(str(folder / "tokenizer.json"))
    return _translator["model"], _translator["tok"]


_SENTENCE_END = (".", "!", "?", "…", "؟", "。", "！", "？", "۔")


def sentences(segments, max_chars: int = 400, max_gap: float = 2.0) -> List[tuple]:
    """Consecutive lines that make up one sentence, as (first, last) line numbers. Whisper cuts lines
    by time, often mid-sentence; translated on their own, the pieces lose their meaning. A sentence
    ends with its punctuation, a long pause, or once it grows past *max_chars*."""
    groups, first, size = [], 0, 0
    for i, (_s, end, text) in enumerate(segments):
        size += len(text) + 1
        tail = text.rstrip().rstrip("\"'”’»)]")
        last = i == len(segments) - 1
        pause = not last and end >= 0 and segments[i + 1][0] - end > max_gap
        if last or tail.endswith(_SENTENCE_END) or pause or size >= max_chars:
            groups.append((first, i))
            first, size = i + 1, 0
    return groups


def join_sentences(segments, groups) -> List[tuple]:
    """The sentences as segments: (start of the first line, end of the last, the whole text)."""
    return [(segments[a][0], segments[b][1], " ".join(t.strip() for _s, _e, t in segments[a:b + 1]))
            for a, b in groups]


def translate(lines: List[str], source: str, target: str, writer: Writer | None = None,
              progress: Progress | None = None, cancel=None, on_line: Callable[[int, str], None] | None = None
              ) -> List[str]:
    """Translate each line from *source* to *target* (Whisper language codes). Locally with NLLB
    when *writer* is None, otherwise with the user's AI account. The lines stay lines, so a
    translated transcript keeps every timing and becomes subtitles as easily as the original."""
    if source == target:
        return list(lines)
    out: List[str] = []
    batch = 16 if writer is None else 40
    if writer is None:
        if source not in NLLB or target not in NLLB:
            name = language_name(target if target not in NLLB else source) or "that language"
            raise AssistantError(tr("The translation model doesn't know {name}. Use your AI account for it instead.").format(name=name))
        model, tok = _local_translator(progress, cancel)
    for i in range(0, len(lines), batch):
        if cancel is not None and cancel.is_set():
            raise Cancelled
        if progress:
            progress(tr("Translating… {i:,} of {len:,} lines").format(i=i, len=len(lines)), i / max(len(lines), 1))
        chunk = lines[i:i + batch]
        done = (_nllb(model, tok, chunk, NLLB[source], NLLB[target]) if writer is None
                else _llm_translate(writer, chunk, source, target, cancel))
        for j, text in enumerate(done):
            out.append(text)
            if on_line:
                on_line(i + j, text)
    return out


def _nllb(model, tok, lines, src, tgt) -> List[str]:
    batch = [[src] + tok.encode(t, add_special_tokens=False).tokens[:400] + ["</s>"] for t in lines]
    results = model.translate_batch(batch, target_prefix=[[tgt]] * len(batch), beam_size=2,
                                    max_decoding_length=512, repetition_penalty=1.1)
    out = []
    for r in results:
        ids = [tok.token_to_id(t) for t in r.hypotheses[0][1:]]
        out.append(tok.decode([i for i in ids if i is not None], skip_special_tokens=True).strip())
    return out


def _llm_translate(writer: Writer, lines, source, target, cancel) -> List[str]:
    numbered = "\n".join(f"{n}| {t}" for n, t in enumerate(lines, 1))
    system = (f"Translate each numbered line from {language_name(source) or 'the original language'} into "
              f"{language_name(target)}. Keep the numbering: answer with exactly one line per input line, "
              "'number| translation', and nothing else. Translate faithfully; keep names as they are.")
    text = writer.chat(system, [{"role": "user", "content": numbered}], None, cancel, max_tokens=4000)
    found = {}
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\s*[|:.)-]\s*(.*)", line)
        if m:
            found[int(m.group(1))] = m.group(2).strip()
    out = []
    for n, original in enumerate(lines, 1):
        if n not in found:                               # missed a line: ask for that one alone
            single = writer.chat(system, [{"role": "user", "content": f"1| {original}"}], None, cancel, 400)
            found[n] = re.sub(r"^\s*1\s*[|:.)-]\s*", "", single.strip().splitlines()[0] if single.strip() else "")
        out.append(found[n])
    return out


# --------------------------------------------------------------------------- #
# Where results are kept
# --------------------------------------------------------------------------- #
def results_path(media: Path) -> Path:
    return core.review_path(media).parent.parent / "assistant-results" / core.review_path(media).name


def load_results(media: Path) -> dict:
    try:
        data = json.loads(results_path(media).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_results(media: Path, data: dict) -> None:
    try:
        path = results_path(media)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def stamp(writer: Writer, source: str) -> dict:
    return {"by": writer.label if writer else "on this computer (translation model)", "when": time.time(),
            "source": source}
