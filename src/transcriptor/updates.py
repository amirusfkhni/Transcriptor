"""New versions: is there one, fetching it, and putting it in place of this one.

GitHub is asked quietly in the background. Nothing is downloaded before the user presses Update.
The download must match the SHA-256 GitHub lists for it. How it is installed depends on this copy:

    setup     Windows, installed: the new installer runs by itself and opens the app again
    portable  Windows, unzipped: the new copy replaces the program files; the data folder stays
    mac       the new app takes the old one's place, and the old one comes back if that fails
"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import REPO_URL, __version__, core

ENABLED = True
API = REPO_URL.replace("https://github.com/", "https://api.github.com/repos/") + "/releases?per_page=20"
PAGE = REPO_URL + "/releases/latest"
FILES = REPO_URL + "/releases/download/"
HOUR = 3600
EVERY = 6 * HOUR                         # while the app stays open; and each time it starts, at most hourly
APP_ID = "{6F1E2C1A-4B7D-4E59-9C2A-7A0D3B6E8F21}_is1"      # installer/transcriptor.iss


@dataclass(frozen=True)
class Release:
    version: str
    page: str = PAGE
    notes: str = ""                      # Markdown: what changed since this version
    name: str = ""                       # the file for this copy of the app ("": none that it can install)
    url: str = ""
    size: int = 0
    sha256: str = ""

    @property
    def installable(self) -> bool:
        return bool(self.url and self.sha256)


class UpdateError(RuntimeError):
    """The update couldn't be fetched or installed; the message is for people."""


def parse(version: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3]) or (0,)


def newer(latest: str, current: str = __version__) -> bool:
    return parse(latest) > parse(current)


def due(last_check: float, now: float | None = None, every: float = EVERY) -> bool:
    """Time to ask again? (A clock that was set back must not silence it for good.)"""
    passed = (now or time.time()) - (last_check or 0)
    return ENABLED and not 0 <= passed < every


# --------------------------------------------------------------------------- #
# This copy of the app
# --------------------------------------------------------------------------- #
def _exe() -> Path:
    return Path(sys.executable).resolve()


def _bundle() -> Path | None:
    """The .app this runs from, on a Mac."""
    return next((p for p in _exe().parents if p.suffix == ".app"), None)


def _writable(folder: Path) -> bool:
    probe = folder / f".transcriptor-{os.getpid()}"
    try:
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def kind() -> str:
    """How this copy can update itself: "setup", "portable", "mac" or "" (it can't)."""
    if not getattr(sys, "frozen", False):
        return ""
    if sys.platform == "darwin":
        app = _bundle()                  # not from the disk image, or the hidden copy macOS runs a new download from
        moved = app is None or "/AppTranslocation/" in str(app) or str(app).startswith("/Volumes/")
        return "" if moved or not _writable(app.parent) else "mac"
    if sys.platform == "win32":
        folder = _exe().parent
        if (folder / "unins000.exe").exists():
            return "setup"
        return "portable" if _writable(folder) else ""
    return ""


def _ending() -> str:
    """How the name of the right file ends, for this computer and this kind of copy."""
    import platform
    if sys.platform == "darwin":
        return f"-mac-{'apple-silicon' if platform.machine() == 'arm64' else 'intel'}.dmg"
    return "-portable.zip" if kind() == "portable" else "-setup.exe"


# --------------------------------------------------------------------------- #
# Asking
# --------------------------------------------------------------------------- #
def _notes(body: str) -> str:
    return re.split(r"(?m)^#+ Download\b", body or "")[0].strip()


def _pick(releases: list, current: str = __version__) -> Release | None:
    """The newest finished release that has a file for this computer, with what changed since *current*."""
    ending, files, found = _ending(), os.environ.get("TRANSCRIPTOR_UPDATE_FILES") or FILES, []
    for data in releases:
        version = str(data.get("tag_name") or "").lstrip("v")
        if data.get("draft") or data.get("prerelease") or not version:
            continue
        asset = next((a for a in data.get("assets") or [] if str(a.get("name", "")).endswith(ending)
                      and a.get("state", "uploaded") == "uploaded"), None)
        if asset:                                    # (a release without one is no news on this computer)
            found.append((parse(version), version, data, asset))
    if not found:
        return None
    found.sort(key=lambda f: f[0], reverse=True)
    _, version, data, asset = found[0]
    since = [f for f in found if newer(f[1], current)]
    notes = "\n\n".join((f"## {v}\n\n" if len(since) > 1 else "") + _notes(d.get("body")) for _, v, d, _ in since)
    url, digest = str(asset.get("browser_download_url") or ""), str(asset.get("digest") or "")
    sha = digest[7:].lower() if re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest) else ""
    page = str(data.get("html_url") or "")
    ours = bool(kind()) and url.startswith(files)     # only ever a file of this project's own releases
    return Release(version, page if page.startswith(REPO_URL) else PAGE, notes, Path(str(asset["name"])).name,
                   url if ours else "", int(asset.get("size") or 0), sha if ours else "")


def latest(timeout: float = 10) -> Release | None:
    """The newest release, or None when there is none for this computer. Raises OSError when it can't be told."""
    try:
        with core._open(os.environ.get("TRANSCRIPTOR_UPDATE_API") or API,
                        {"Accept": "application/vnd.github+json"}, timeout) as r:
            return _pick(json.loads(r.read(8 << 20).decode("utf-8")))
    except (ValueError, TypeError, AttributeError, KeyError) as exc:      # a hotel's sign-in page, say
        raise OSError("an unexpected answer") from exc


# --------------------------------------------------------------------------- #
# Fetching
# --------------------------------------------------------------------------- #
def folder() -> Path:
    return core.app_data_dir() / "updates"


def tidy(current: str = __version__) -> None:
    """Delete what earlier updates left behind (called after the app has started)."""
    here = folder()
    for path in here.iterdir() if here.is_dir() else ():
        version = re.search(r"-(\d+\.\d+\.\d+)-", path.name)
        if version and newer(version.group(1), current):
            continue                                  # downloaded, not installed yet
        if path.suffix == ".log":
            continue
        shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
    app = _bundle() if kind() == "mac" else None
    if app:
        shutil.rmtree(_beside(app), ignore_errors=True)


def download(release: Release, progress=lambda fraction: None, cancel: threading.Event | None = None) -> Path:
    """Fetch the file for *release* and check it. One that is already here and right is used as it is;
    one that was interrupted continues."""
    if not release.installable:
        raise UpdateError("This copy of Transcriptor can't update itself. Get the new version from the download page.")
    file = folder() / release.name
    part = file.with_name(file.name + ".part")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        if file.exists():
            if core.sha256_of(file, cancel) == release.sha256:
                return file
            file.unlink()
        done = [part.stat().st_size if part.exists() else 0]
        # Unpacked and in place, it takes several times the size of the download.
        core._need_space(file.parent, release.size * 5 - done[0])

        def arrived(count):
            done[0] += count
            progress(min(done[0] / release.size, 1.0) if release.size else 0.0)
        core._with_retries(lambda: core._fetch(release.url, file, arrived, cancel, release.size or None, release.sha256),
                           cancel, moved=lambda: done[0])
        return file
    except core.StopTranscription:
        raise
    except OSError as exc:
        if getattr(exc, "errno", None) == 28:
            raise UpdateError("There isn't enough free disk space for the update. Free about "
                              f"{max(release.size * 5 >> 20, 200):,} MB and try again.") from exc
        raise UpdateError("The update couldn't be downloaded. Check your internet connection and try again.") from exc


# --------------------------------------------------------------------------- #
# Putting it in place
# --------------------------------------------------------------------------- #
def _clean_env() -> dict:
    """The environment without what PyInstaller's starter leaves for this copy, which would confuse a new one."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "_MEI"))}


def _start(command: list, **options) -> None:
    """Start a program that outlives this one."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)       # it must not load this copy's libraries
        options.setdefault("creationflags", 0x00000008 | 0x00000200)     # detached, a group of its own
    else:
        options.setdefault("start_new_session", True)
    subprocess.Popen([str(c) for c in command], env=_clean_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True, **options)


def _for_everyone(exe_dir: Path) -> bool:
    """Was this copy installed for all users (so that updating it needs an administrator)?"""
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\" + APP_ID,
                            0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            return Path(winreg.QueryValueEx(key, "InstallLocation")[0]).resolve() == exe_dir
    except OSError:
        return False


def setup_command(file: Path, exe_dir: Path, everyone: bool = False) -> list:
    """The installer, showing only its progress; /update=1 has it open the app again (see the .iss)."""
    return [str(file), "/SILENT", "/SP-", "/NOCANCEL", "/NORESTART", "/CLOSEAPPLICATIONS", "/update=1",
            "/ALLUSERS" if everyone else "/CURRENTUSER", f"/DIR={exe_dir}", f"/LOG={file.with_name('setup.log')}"]


def _as_administrator(command: list) -> None:
    import ctypes
    from ctypes import wintypes
    run = ctypes.windll.shell32.ShellExecuteW
    run.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int]
    run.restype = ctypes.c_void_p
    if (run(None, "runas", command[0], subprocess.list2cmdline(command[1:]), None, 1) or 0) <= 32:
        raise OSError("the administrator's permission wasn't given")


def prepare(file: Path, version: str) -> tuple:
    """Everything that can be done while the app is still open. Returns what install() needs."""
    import zipfile
    how = kind()
    try:
        if how == "portable":
            return how, _unpack(file)
        if how == "mac":
            return how, _stage_mac(file, version), file
        return how, file
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        raise UpdateError(f"The update couldn't be unpacked ({exc}). Try again, or get the new version from the "
                          "download page.") from exc


def install(ready: tuple) -> None:
    """Hand over to whatever replaces this copy and opens the new one. The app must quit right after."""
    how, pid = ready[0], os.getpid()
    if how == "setup":
        exe_dir = _exe().parent
        everyone = _for_everyone(exe_dir)
        command = setup_command(ready[1], exe_dir, everyone)
        _as_administrator(command) if everyone else _start(command, creationflags=0)
    elif how == "portable":
        _start([ready[1] / _exe().name, "--finish-update", _exe().parent, pid], cwd=str(ready[1]))
    elif how == "mac":
        app = _bundle()
        _start(["/bin/sh", "-c", SWAP, "update", pid, app, ready[1], _beside(app) / "old.app", ready[2]], cwd="/")
    else:
        raise OSError("this copy can't update itself")


def _unpack(file: Path) -> Path:
    """The portable zip, unpacked beside the download; the folder that holds the program."""
    import zipfile
    out = file.parent / "new"
    shutil.rmtree(out, ignore_errors=True)
    if out.exists():                                    # an earlier try is still being used
        out = file.parent / f"new-{int(time.time())}"
    with zipfile.ZipFile(file) as z:
        z.extractall(out)
    exe = next(out.rglob(_exe().name), None)
    if exe is None:
        raise ValueError("the program isn't in it")
    return exe.parent


def _wait_for(pid: int, seconds: float = 120) -> None:
    """Until the program *pid* has ended."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype, k.OpenProcess.argtypes = wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.WaitForSingleObject.argtypes, k.CloseHandle.argtypes = [wintypes.HANDLE, wintypes.DWORD], [wintypes.HANDLE]
        handle = k.OpenProcess(0x00100000, False, pid)      # SYNCHRONIZE
        if handle:
            k.WaitForSingleObject(handle, int(seconds * 1000))
            k.CloseHandle(handle)
        return
    end = time.time() + seconds
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.1)


def _patiently(action, seconds: float = 30):
    """Antivirus programs hold new files for a moment: try again for a while."""
    end = time.monotonic() + seconds
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.5)


def replace_files(new: Path, target: Path, patience: float = 30) -> None:
    """Put the program files of *new* in *target*. Whatever else is there (data, the user's own files)
    stays. If anything fails, *target* is as it was."""
    names = [p.name for p in new.iterdir() if p.name not in ("data", "portable.txt")]
    old = target / ".old-version"
    shutil.rmtree(old, ignore_errors=True)
    old.mkdir(exist_ok=True)
    moved, placed = [], []
    try:
        for name in names:
            if (target / name).exists():
                _patiently(lambda n=name: os.replace(target / n, old / n), patience)
                moved.append(name)
        for name in names:
            placed.append(name)
            source = new / name
            if source.is_dir():
                shutil.copytree(source, target / name)
            else:
                shutil.copy2(source, target / name)
    except BaseException:
        for name in placed:
            path = target / name
            shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
        for name in moved:
            _patiently(lambda n=name: os.replace(old / n, target / n), patience)
        raise
    finally:
        shutil.rmtree(old, ignore_errors=True)


def finish(target: Path, pid: int) -> int:
    """Run by the new portable copy (--finish-update): take the old one's place, then open it there."""
    code = 0
    try:
        _wait_for(pid)
        replace_files(_exe().parent, target)
    except Exception:
        import traceback
        code = 1
        (_exe().parent.parent / "portable.log").write_text(traceback.format_exc(), encoding="utf-8")
    _start([target / _exe().name], cwd=str(target))         # the old one, if it didn't work: it says so
    return code


def _beside(app: Path) -> Path:
    return app.parent / f".{app.stem}-update"              # the same disk, so that moving is instant


# $1 this process, $2 the app, $3 the new app, $4 where the old one goes, $5 the disk image
SWAP = """
n=0
while kill -0 "$1" 2>/dev/null && [ $n -lt 600 ]; do sleep 0.2; n=$((n+1)); done
rm -rf "$4"
if mv "$2" "$4"; then
    if mv "$3" "$2"; then rm -rf "$(dirname "$4")"; else mv "$4" "$2"; open "$5"; fi
else
    open "$5"
fi
open "$2"
"""


def _stage_mac(file: Path, version: str) -> Path:
    """The new app out of its disk image, beside the old one, checked and proven to start."""
    app = _bundle()
    stage, mount = _beside(app), file.parent / "mounted"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    mount.mkdir(exist_ok=True)

    def run(*command, timeout=300):
        done = subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, env=_clean_env())
        if done.returncode:
            raise OSError((done.stderr or done.stdout).strip()[-200:] or f"{command[0]} failed")
        return done.stdout
    run("/usr/bin/hdiutil", "attach", file, "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", mount)
    try:
        source = next(mount.glob("*.app"), None)
        if source is None:
            raise ValueError("the app isn't in it")
        new = stage / app.name
        run("/usr/bin/ditto", source, new)
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", "-force", str(mount)], capture_output=True, timeout=60)
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", new)
    said = run(new / "Contents" / "MacOS" / _exe().name, "--version", timeout=120)
    if os.environ.get("TRANSCRIPTOR_UPDATE_API") is None and version not in said:
        raise OSError("the new version doesn't start on this Mac")
    return new


def update_now() -> int:
    """Check, fetch and install without a window (--update-now; the builds are tested with it)."""
    lines = []
    try:
        release = latest()
        if release is None or not newer(release.version):
            lines.append("up to date")
            return 0
        lines.append(f"found {release.version}: {release.name}")
        ready = prepare(download(release), release.version)
        lines.append(f"ready: {ready[0]}")
        install(ready)
        lines.append("handed over")
        return 0
    except Exception as exc:
        lines.append(f"failed: {exc!r}")
        return 1
    finally:
        folder().mkdir(parents=True, exist_ok=True)
        (folder() / "update-now.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines))
