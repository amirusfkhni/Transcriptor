"""Problem reports: what went wrong, put together so the user can read it before sending.

A report holds the error, the technical details, the app and system versions, the relevant
settings and the last lines of the log. Never recordings, transcripts, API keys or the words
typed in "Names and terms". File names are included only if the user leaves them in.
"""

import json
import os
import platform
import re
import sys
import time
from pathlib import Path

from . import __version__

# Where reports are delivered: a form endpoint (e.g. https://formspree.io/f/xxxxxxx) that forwards
# each report to the developer's inbox. Empty: reports can be copied or saved, not sent.
REPORT_ENDPOINT = "https://formspree.io/f/xaejnkon"
LOG_LINES = 60
LIMIT = 60_000                           # characters of log and details: plenty, and never refused for its size
SETTINGS = ("preset", "model", "quality", "language", "task", "device", "threads", "formats", "vad", "guard",
            "speakers", "speaker_count", "assistant", "local_model", "service", "auto_summary", "auto_translate",
            "theme", "playback_rate", "online", "online_models", "denoise")


def endpoint() -> str:
    return os.environ.get("TRANSCRIPTOR_REPORT_URL", REPORT_ENDPOINT).strip()


def system_info() -> dict:
    info = {"app": f"Transcriptor {__version__}" + (" (installed)" if getattr(sys, "frozen", False) else
                                                     " (from source)"),
            "windows" if sys.platform == "win32" else "macos" if sys.platform == "darwin" else "system":
                platform.platform(),
            "python": platform.python_version(), "processor": platform.processor() or platform.machine(),
            "cores": os.cpu_count()}
    memory = _memory_gb()
    if memory:
        info["memory"] = f"{memory:.1f} GB"
    return info


def _memory_gb() -> float:
    if sys.platform != "win32":
        try:
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3
        except (ValueError, OSError, AttributeError):
            return 0.0
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("avail", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong),
                    ("page_avail", ctypes.c_ulonglong), ("virt_total", ctypes.c_ulonglong),
                    ("virt_avail", ctypes.c_ulonglong), ("ext", ctypes.c_ulonglong)]
    s = Status()
    s.length = ctypes.sizeof(Status)
    try:
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
        return s.total / 1024 ** 3
    except (AttributeError, OSError):
        return 0.0


def log_tail(folder: Path, lines: int = LOG_LINES) -> str:
    out = []
    for name in ("error.log", "transcriptor.log"):
        try:
            if name == "error.log" and time.time() - (folder / name).stat().st_mtime > 2 * 86400:
                continue                             # an old problem would only mislead
            text = (folder / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        tail = [line[-2000:] for line in text.splitlines()[-lines:]]
        if tail:
            out.append(f"--- {name} ---\n" + "\n".join(tail))
    return "\n".join(out)


def address_ok(email: str) -> bool:
    """Empty, or something mail can be sent to (the form service refuses the whole report otherwise)."""
    return not email.strip() or bool(re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>.]+(\.[^@\s,;<>.]+)+", email.strip()))


# --------------------------------------------------------------------------- #
# A crash that takes the whole app down can only be told the next time
# --------------------------------------------------------------------------- #
_FATAL = re.compile(r"^(Fatal Python error|Windows fatal exception|libc\+\+abi: terminating)", re.M)


def started(folder: Path, log: Path | None = None) -> str:
    """Note that the app is open. Returns what the log says about a crash that ended the last session
    ("" when it closed as it should, or when only the computer was switched off)."""
    mark, crash = folder / "running", ""
    try:
        if mark.exists() and log is not None and log.exists():
            last = log.read_text(encoding="utf-8", errors="replace").rpartition(mark.read_text(encoding="utf-8"))
            found = _FATAL.search(last[2]) if last[1] else None
            crash = last[2][found.start():][:LIMIT] if found else ""
        line = f"--- Transcriptor {__version__} opened {time.strftime('%Y-%m-%d %H:%M:%S')} ({os.getpid()}) ---"
        mark.write_text(line, encoding="utf-8")
        if log is not None and sys.stderr is not None and getattr(sys.stderr, "name", "") == str(log):
            print(line, file=sys.stderr, flush=True)
    except OSError:
        pass
    return crash


def closed(folder: Path) -> None:
    (folder / "running").unlink(missing_ok=True)


def settings_of(cfg) -> dict:
    return {k: getattr(cfg, k) for k in SETTINGS if hasattr(cfg, k)}


# A path, up to its last extension (names hold spaces), or to the end of its line when there is none.
_PATH = re.compile(r"(?:\b[A-Za-z]:[\\/]|\\\\[^\s\\]|~[\\/]|file:/+|/(?:home|Users|mnt|media|tmp|Volumes)/)"
                   r"(?:[^\n\r\"'<>|*?“”]*\.\w{1,5}(?!\w)|[^\n\r\"'<>|*?“”]*)")
_KEYS = re.compile(r"\b(?:sk|gsk|pk|rk|xai|key)[-_][\w-]{8,}|\bAIza[\w-]{10,}|(?i:(?<=bearer ))[^\s\"']+")


def _no_path(m) -> str:
    code = re.search(r"([\w.]+\.py)$", m.group(0))             # the app's own files say nothing about the user
    return f"<path>/{code.group(1)}" if code else "<path>"


def scrub(text: str, names=(), keep_names: bool = True) -> str:
    """Hide the user's name in paths and, unless *keep_names*, every file name and path."""
    text = _KEYS.sub("<key>", text)
    if not keep_names:                                       # before anything else changes how paths look
        text = _PATH.sub(_no_path, text)
    home = str(Path.home())
    if home and len(home) > 3:
        text = text.replace(home, "~")
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    if len(user) > 2:
        text = re.sub(rf"(?i)(\\Users\\|/home/|/Users/){re.escape(user)}", r"\1<user>", text)
    if not keep_names:
        for name in sorted({n for n in names if n and len(n) > 2}, key=len, reverse=True):
            text = text.replace(name, "<file>")
    return text


def build(message: str, details: str = "", cfg=None, folder: Path | None = None, note: str = "",
          email: str = "", names=(), keep_names: bool = True) -> dict:
    """Everything the report will contain, ready to show and to send."""
    report = {"what happened": message.strip() or "(reported from Settings)",
              "what the user was doing": note.strip(),
              "reply to": email.strip(),
              "system": system_info(),
              "settings": settings_of(cfg) if cfg is not None else {},
              "details": details.strip(),
              "log": log_tail(folder) if folder else ""}
    for key in ("what happened", "details", "log", "what the user was doing"):
        report[key] = scrub(report[key][-LIMIT:], names, keep_names)
    return {k: v for k, v in report.items() if v not in ("", {}, None)}


def as_text(report: dict) -> str:
    parts = []
    for key, value in report.items():
        if isinstance(value, dict):
            value = "\n".join(f"  {k}: {v}" for k, v in value.items())
            parts.append(f"{key.capitalize()}:\n{value}")
        elif "\n" in str(value):
            parts.append(f"{key.capitalize()}:\n{value}")
        else:
            parts.append(f"{key.capitalize()}: {value}")
    return "\n\n".join(parts) + "\n"


def send(report: dict, url: str | None = None, timeout: float = 30) -> None:
    """Deliver the report. Raises OSError with a message for people if it can't."""
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen

    from .core import _USER_AGENT, _ssl_context
    url = url or endpoint()
    if not url:
        raise OSError("Sending isn't set up in this copy of Transcriptor. Copy the report or save it instead.")
    body = {"_subject": f"Transcriptor {__version__}: " + report.get("what happened", "")[:80],
            "message": as_text(report)}
    if report.get("reply to"):
        body["email"] = report["reply to"]
    data = json.dumps(body).encode("utf-8")
    for attempt in (1, 2):                           # once more after a dropped connection
        req = Request(url, data=data, method="POST",
                      headers={"Content-Type": "application/json", "Accept": "application/json",
                               **_USER_AGENT})               # the default "Python-urllib" is refused
        try:
            with urlopen(req, timeout=timeout, context=_ssl_context()) as r:
                r.read()
            return
        except HTTPError as exc:
            why = ("is busy or has reached its limit for now. Try again later, or" if exc.code == 429 or exc.code >= 500
                   else f"refused it ({exc.code}).")
            raise OSError(f"The report service {why} copy the report or save it instead.".replace(
                ". copy", ". Copy")) from exc
        except (URLError, OSError) as exc:
            if attempt == 1 and not _is_certificate_problem(exc):
                time.sleep(1.5)
                continue
            raise OSError(f"Couldn't reach the report service ({_reason(exc)}). Check your internet "
                          "connection, or copy the report or save it instead.") from exc


def _is_certificate_problem(exc: BaseException) -> bool:
    import ssl
    return isinstance(getattr(exc, "reason", exc), ssl.SSLCertVerificationError)


def _reason(exc: BaseException) -> str:
    """A few words on why a connection failed, so a report about reports can be acted on."""
    import socket
    import ssl
    why = getattr(exc, "reason", exc)                # URLError wraps the real problem
    if isinstance(why, ssl.SSLCertVerificationError):
        return "its security certificate couldn't be checked: a VPN, proxy or antivirus may be in the way"
    if isinstance(why, ssl.SSLError):
        return "the secure connection was interrupted"
    if isinstance(why, (TimeoutError, socket.timeout)):
        return "no answer in time"
    if isinstance(why, socket.gaierror):
        return "its address couldn't be looked up"
    if isinstance(why, ConnectionRefusedError):
        return "the connection was refused"
    if isinstance(why, (ConnectionResetError, ConnectionAbortedError)):
        return "the connection was cut off"
    text = str(why).strip() or type(why).__name__
    return text[:120]
