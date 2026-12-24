"""Update a built copy of the app from inside itself, for real, on a build machine.

    python scripts/update-check.py setup    "C:/.../Transcriptor/Transcriptor.exe"    (installed)
    python scripts/update-check.py portable "C:/.../Transcriptor/Transcriptor.exe"    (unzipped)
    python scripts/update-check.py mac      "/.../Transcriptor.app"

The files in dist/ are offered as version 99.0.0 by a small web server on this computer. The app has to
find, download, check and install that version by itself, clear away the old files, and open again.
"""

import hashlib
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

DIST = Path(__file__).resolve().parent.parent / "dist"
ENDING = {"setup": "-setup.exe", "portable": "-portable.zip", "mac": ".dmg"}


def running(where: Path) -> list:
    """Process ids of the programs started from *where*."""
    if sys.platform == "win32":
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-Process Transcriptor -ErrorAction SilentlyContinue | ForEach-Object { \"$($_.Id) $($_.Path)\" }"],
                             capture_output=True, text=True).stdout
    else:
        out = subprocess.run(["ps", "-axo", "pid=,comm="], capture_output=True, text=True).stdout
    found = [line.strip().split(" ", 1) for line in out.splitlines() if " " in line.strip()]
    return [int(pid) for pid, path in found if str(where).lower() in path.lower() and "transcriptor-sound" not in path]


def main(kind: str, program: Path) -> None:
    file = next(p for p in DIST.iterdir() if p.name.endswith(ENDING[kind]))
    data = file.read_bytes()
    name = re.sub(r"\d+\.\d+\.\d+", "99.0.0", file.name)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            site = f"http://127.0.0.1:{self.server.server_port}/"
            body = data if self.path.endswith(name) else json.dumps([{
                "tag_name": "v99.0.0", "body": "- Test", "html_url": "", "assets": [{
                    "name": name, "size": len(data), "state": "uploaded", "browser_download_url": site + name,
                    "digest": "sha256:" + hashlib.sha256(data).hexdigest()}]}]).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = f"http://127.0.0.1:{server.server_port}/"

    exe = program / "Contents" / "MacOS" / "Transcriptor" if kind == "mac" else program
    home = program if kind == "mac" else program.parent
    old = (program / "Contents" / "Resources" if kind == "mac" else home / "_internal") / "of the old version.txt"
    old.write_text("an update must clear this away")
    env = {**os.environ, "TRANSCRIPTOR_UPDATE_API": site + "releases", "TRANSCRIPTOR_UPDATE_FILES": site}
    if kind != "mac":                                # (macOS opens the app without these)
        env["TRANSCRIPTOR_DATA_DIR"] = str(home / "data" if kind == "portable" else DIST.parent / "build" / "update-check")
    folder = (Path(env["TRANSCRIPTOR_DATA_DIR"]) if kind != "mac" else
              Path.home() / "Library" / "Application Support" / "Transcriptor") / "updates"
    started = time.time()
    code = subprocess.run([str(exe), "--update-now"], env=env, timeout=900).returncode
    log = folder / "update-now.log"
    print(log.read_text(encoding="utf-8") if log.exists() else "no log", flush=True)
    if code:
        raise SystemExit(f"--update-now failed ({code})")
    pids = []
    while time.time() - started < 900 and not pids:
        time.sleep(2)
        pids = [] if old.exists() or not exe.exists() else running(home)
    for extra in ("setup.log", "portable.log"):
        if (folder / extra).exists():
            print(extra, "\n".join((folder / extra).read_text(encoding="utf-8", errors="replace").splitlines()[-25:]))
    if not pids:
        raise SystemExit(f"The new version wasn't put in place and opened (old files gone: {not old.exists()}, "
                         f"program there: {exe.exists()}, running: {running(home)})")
    time.sleep(12)                                   # it stays open, and tidies up after the update
    alive = running(home)
    print(f"updated and open again after {time.time() - started:.0f} s; still open: {bool(alive)}; "
          f"left in {folder}: {[p.name for p in folder.iterdir()] if folder.exists() else []}")
    for pid in alive:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)] if sys.platform == "win32" else ["kill", str(pid)])
    if not alive:
        raise SystemExit("The new version closed by itself")
    time.sleep(3)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]).resolve())
