"""Audio from video links (YouTube and the many other sites yt-dlp supports).

The yt-dlp program is fetched the first time a link is used and keeps itself up to date, so
sites that change their pages keep working without a new Transcriptor release. Only the audio
is downloaded, in a format PyAV decodes directly: no ffmpeg needed.
"""

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, List

from . import core
from .i18n import tr

RELEASES = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
UPDATE_EVERY = 24 * 3600                 # ask the helper to update itself at most once a day
_URL = re.compile(r"^(https?://)?([\w-]+\.)+[a-z]{2,}(/\S*)?$", re.I)
_PROGRESS = re.compile(r"\[download\]\s+([\d.]+)%")


class LinkError(RuntimeError):
    """A link that could not be fetched, with a message meant for people."""


def looks_like_url(text: str) -> bool:
    text = (text or "").strip()
    return bool(text) and " " not in text and bool(_URL.match(text))


def helper_name() -> str:
    return {"win32": "yt-dlp.exe", "darwin": "yt-dlp_macos"}.get(sys.platform, "yt-dlp_linux")


def helper_path() -> Path:
    return core.app_data_dir() / "tools" / helper_name()


def helper_command() -> List[str]:
    """How to run the helper (tests point this at a stand-in)."""
    return [str(helper_path())]


def _hidden():
    """No console window flashing up on Windows."""
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def _published_sum() -> str:
    """The SHA-256 its makers list for the newest helper."""
    with core._open(RELEASES + "SHA2-256SUMS", timeout=30) as r:
        for line in r.read(1 << 20).decode("ascii", "replace").splitlines():
            digest, _, name = line.partition("  ")
            if name.strip().lstrip("*") == helper_name() and re.fullmatch(r"[0-9a-f]{64}", digest):
                return digest
    raise LinkError(tr("Could not check the helper that reads video links. Please try again later."))


def ensure_helper(progress: Callable[[int, int], None] | None = None,
                  cancel: threading.Event | None = None) -> None:
    """Fetch the helper if it isn't there yet, or let it update itself once a day."""
    path = helper_path()
    if path.exists():
        if time.time() - path.stat().st_mtime > UPDATE_EVERY:
            try:
                subprocess.run(helper_command() + ["-U"], capture_output=True, timeout=120, **_hidden())
            except (OSError, subprocess.SubprocessError):
                pass                                   # offline or blocked: the current copy still works
            try:
                os.utime(path)                        # don't ask again today either way
            except OSError:
                pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    try:
        wanted = _published_sum()
        with core._open(RELEASES + helper_name(), timeout=60) as r, open(part, "wb") as f:
            total, done = int(r.headers.get("Content-Length") or 0), 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise core.DownloadCancelled("Cancelled")
                block = r.read(256 * 1024)
                if not block:
                    break
                f.write(block)
                done += len(block)
                if progress:
                    progress(done, total)
        if done < 1_000_000 or (total and done != total):
            raise LinkError(tr("The download of the link helper was cut off. Please try again."))
        if core.sha256_of(part, cancel) != wanted:         # it is a program: run only what its makers published
            part.unlink(missing_ok=True)
            raise LinkError(tr("The link helper arrived damaged. Please try again."))
        if sys.platform != "win32":
            part.chmod(0o755)
        os.replace(part, path)
    except core.DownloadCancelled:
        part.unlink(missing_ok=True)
        raise
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise LinkError(tr("Could not download the helper that reads video links. Check your internet connection and try again.")) from exc


def fetch_subtitles(url: str, folder: Path, language: str | None = None,
                    cancel: threading.Event | None = None) -> Path | None:
    """The subtitles the video's makers added (not automatic ones), as WebVTT, in *language* when it
    has them, otherwise in the video's own language or the first there is. None if it has none."""
    folder.mkdir(parents=True, exist_ok=True)
    before = {p: p.stat().st_mtime_ns for p in folder.glob("*.vtt")}
    langs = f"{language},{language}-.*" if language else "all,-live_chat"
    try:
        _run(url, folder, ["--skip-download", "--write-subs", "--sub-format", "vtt/best", "--sub-langs", langs,
                           "--print", "before_dl:lang:%(language)s",
                           "-o", str(folder / "%(title).120B [%(id)s].%(ext)s")], None, cancel)
    except LinkError:
        return None
    found = sorted(folder.glob("*.vtt"), key=lambda p: p.stat().st_mtime, reverse=True)
    vid = _video_id(url)
    # only this video's: just written, or fetched earlier under its own number; never another video's
    found = [p for p in found if (f"[{vid}]" in p.name if vid else p.stat().st_mtime_ns != before.get(p))]
    if not found:
        return None
    if language:
        return next((p for p in found if f".{language}" in p.name), found[0])
    return found[0]


def _video_id(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{6,})", url)
    return m.group(1) if m else ""


def fetch_video(url: str, folder: Path, on_progress: Callable[[float, str], None] | None = None,
                cancel: threading.Event | None = None) -> Path:
    """The picture of *url* (without sound: the audio is downloaded on its own), up to 1080p."""
    return _run(url, folder, ["-f", "bestvideo[ext=mp4][vcodec^=avc1][height<=1080]/bestvideo[ext=mp4][height<=1080]/"
                                    "bestvideo[height<=1080]/best[height<=1080]",
                              "-o", str(folder / "%(title).120B [%(id)s].picture.%(ext)s"),
                              "--print", "before_dl:title:%(title)s", "--print", "after_move:file:%(filepath)s"],
                on_progress, cancel, what="the video")


def fetch_audio(url: str, folder: Path, on_progress: Callable[[float, str], None] | None = None,
                cancel: threading.Event | None = None) -> Path:
    """Download the audio of *url* into *folder*; returns the file. *on_progress*(percent, title)."""
    return _run(url, folder, ["-f", "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best",
                              "-o", str(folder / "%(title).120B [%(id)s].%(ext)s"),
                              "--print", "before_dl:title:%(title)s", "--print", "after_move:file:%(filepath)s"],
                on_progress, cancel)


def _run(url, folder, args, on_progress, cancel, what="the audio") -> Path | None:
    folder.mkdir(parents=True, exist_ok=True)
    cmd = helper_command() + ["--no-playlist", "--no-part", "--newline", "--no-mtime", "--encoding", "utf-8"] + \
        args + [url.strip()]
    skipping = "--skip-download" in args
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace",
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"}, **_hidden())
    except OSError as exc:
        raise LinkError(tr("The link helper could not be started.")) from exc
    title, path, errors = "", None, []
    for line in proc.stdout:
        line = line.strip()
        if cancel is not None and cancel.is_set():
            proc.kill()
            raise core.DownloadCancelled("Cancelled")
        if line.startswith("title:"):
            title = line[6:]
            if on_progress:
                on_progress(0.0, title)
        elif line.startswith("file:"):
            path = Path(line[5:])
        elif line.startswith("ERROR:"):
            errors.append(line[6:].strip())
        else:
            m = _PROGRESS.search(line)
            if m and on_progress:
                on_progress(float(m.group(1)), title)
    proc.wait()
    if skipping and proc.returncode == 0:
        return None
    if proc.returncode != 0 or path is None or not path.exists():
        detail = errors[-1] if errors else ""
        if "Unsupported URL" in detail:
            raise LinkError(tr("That link isn't a page with a video or recording on it."))
        if any(k in detail for k in ("Private video", "Sign in", "members-only", "confirm your age")):
            raise LinkError(tr("That video needs a sign-in, so it can't be downloaded."))
        if any(k in detail for k in ("Unable to download", "Unable to connect", "timed out", "getaddrinfo",
                                     "Connection refused", "Network is unreachable")):
            raise LinkError(tr("Could not reach that site. Check your internet connection and try again."))
        raise LinkError(tr("Could not get {what} from that link.").format(what=what) + (f" ({detail[:160]})" if detail else ""))
    return path


def default_folder() -> Path:
    """Where downloaded audio goes: the user's Downloads folder, or the home folder."""
    downloads = Path.home() / "Downloads"
    return downloads if downloads.is_dir() else Path.home()
