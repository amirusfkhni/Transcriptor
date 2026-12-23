"""Is there a newer Transcriptor? Asks GitHub at most once a day, and stays silent when it can't."""

import json
import re
import sys
import time

from . import REPO_URL, __version__

# GitHub only answers for public repositories (this one is public since 1.8.0).
ENABLED = True
API = REPO_URL.replace("https://github.com/", "https://api.github.com/repos/") + "/releases/latest"
DAY = 24 * 3600


def parse(version: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3]) or (0,)


def newer(latest: str, current: str = __version__) -> bool:
    return parse(latest) > parse(current)


def due(last_check: float, now: float | None = None) -> bool:
    return ENABLED and (now or time.time()) - (last_check or 0) >= DAY


def _mac_file(data: dict) -> str:
    """The address of the disk image for this kind of Mac ("" when the release has none)."""
    import platform
    kind = "apple-silicon" if platform.machine() == "arm64" else "intel"
    return next((str(a.get("browser_download_url") or "") for a in data.get("assets") or []
                 if str(a.get("name", "")).endswith(f"-mac-{kind}.dmg")), "")


def latest(timeout: float = 10) -> tuple[str, str] | None:
    """(version, page) of the newest release, or None when it can't be told."""
    from urllib.request import Request, urlopen

    from .core import _USER_AGENT, _ssl_context
    try:
        req = Request(API, headers={"Accept": "application/vnd.github+json", **_USER_AGENT})
        with urlopen(req, timeout=timeout, context=_ssl_context()) as r:
            data = json.loads(r.read().decode("utf-8"))
        tag = str(data.get("tag_name") or "").lstrip("v")
        if sys.platform == "darwin":                        # the right file; a release without one is no news here
            page = _mac_file(data)
            return (tag, page) if tag and page else None
        return (tag, str(data.get("html_url") or REPO_URL + "/releases/latest")) if tag else None
    except Exception:
        return None
