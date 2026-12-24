"""Updating from inside the app: finding, fetching, checking and replacing."""

import hashlib
import http.server
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from types import SimpleNamespace

import pytest

from transcriptor import __version__, core, updates

NEW = "99.1.0"


def release(version=NEW, ending="-setup.exe", data=b"new version", **more):
    name = f"Transcriptor-{version}{ending}"
    asset = {"name": name, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
             "state": "uploaded", "browser_download_url": f"{updates.FILES}v{version}/{name}"}
    return {"tag_name": "v" + version, "body": f"- News of {version}\n\n### Download\nFiles", "assets": [asset],
            "html_url": f"{updates.REPO_URL}/releases/tag/v{version}", **more}


@pytest.fixture
def installed(monkeypatch, tmp_path):
    """As if this were the installed Windows app."""
    monkeypatch.setattr(updates, "kind", lambda: "setup")
    monkeypatch.setattr(updates, "_ending", lambda: "-setup.exe")
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path / "data"))


def test_versions():
    assert updates.newer("1.10.0", "1.9.3") and not updates.newer("1.6.0", "1.6.0")


def test_asked_again_after_a_while_even_if_the_clock_was_set_back(monkeypatch):
    monkeypatch.setattr(updates, "ENABLED", True)
    assert updates.due(0) and not updates.due(1000, 1000 + 3600) and updates.due(1000, 1000 + updates.EVERY)
    assert updates.due(last_check=5000, now=1000)


def test_the_newest_finished_release_with_a_file_for_this_computer(installed):
    found = updates._pick([release("1.0.0"), release("98.0.0"), release(), release("99.9.0", draft=True),
                           release("99.8.0", prerelease=True), release("99.7.0", ending=".dmg")])
    assert found.version == NEW and found.installable and found.sha256 == hashlib.sha256(b"new version").hexdigest()
    assert "News of 99.1.0" in found.notes and "News of 98.0.0" in found.notes      # everything since this version
    assert "News of 1.0.0" not in found.notes and "Files" not in found.notes
    assert updates._pick([]) is None


def test_only_this_projects_own_checked_files_are_installed(installed):
    odd = release()
    odd["assets"][0]["browser_download_url"] = "https://example.com/Transcriptor-99.1.0-setup.exe"
    assert not updates._pick([odd]).installable
    unchecked = release()
    del unchecked["assets"][0]["digest"]
    assert not updates._pick([unchecked]).installable
    half = release()
    half["assets"][0]["state"] = "starter"
    assert updates._pick([half]) is None
    with pytest.raises(updates.UpdateError):
        updates.download(updates._pick([odd]))


@pytest.fixture
def server(tmp_path, monkeypatch):
    """Serves tmp_path/web, with ranges, as GitHub does."""
    web = tmp_path / "web"
    web.mkdir()

    class Handler(http.server.BaseHTTPRequestHandler):
        ranges = []

        def do_GET(self):
            data = (web / self.path.strip("/").split("?")[0]).read_bytes()
            start = int((self.headers.get("Range") or "bytes=0-")[6:].split("-")[0])
            Handler.ranges.append(start)
            self.send_response(206 if start else 200)
            if start:
                self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
            self.send_header("Content-Length", str(len(data) - start))
            self.end_headers()
            self.wfile.write(data[start:])

        def log_message(self, *a):
            pass
    http_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http_server.serve_forever, daemon=True).start()
    yield SimpleNamespace(folder=web, url=f"http://127.0.0.1:{http_server.server_port}/", ranges=Handler.ranges)
    http_server.shutdown()


def offered(server, data, ending="-setup.exe"):
    name = f"Transcriptor-{NEW}{ending}"
    (server.folder / name).write_bytes(data)
    return updates.Release(NEW, name=name, url=server.url + name, size=len(data), sha256=hashlib.sha256(data).hexdigest())


def test_an_interrupted_download_continues_and_a_finished_one_is_kept(installed, server):
    data = os.urandom(300_000)
    r = offered(server, data)
    updates.folder().mkdir(parents=True)
    (updates.folder() / (r.name + ".part")).write_bytes(data[:100_000])
    seen = []
    file = updates.download(r, seen.append)
    assert file.read_bytes() == data and server.ranges == [100_000] and seen[-1] == 1.0
    assert updates.download(r) == file and server.ranges == [100_000]              # not fetched twice


def test_a_changed_file_is_never_kept(installed, server):
    r = offered(server, b"x" * 1000)
    (server.folder / r.name).write_bytes(b"y" * 1000)
    with pytest.raises(updates.UpdateError, match="couldn't be downloaded"):
        updates.download(r)
    assert not (updates.folder() / r.name).exists()


def test_a_download_can_be_cancelled_and_a_full_disk_is_said(installed, server, monkeypatch):
    r = offered(server, b"x" * 1000)
    stop = threading.Event()
    stop.set()
    with pytest.raises(core.StopTranscription):
        updates.download(r, cancel=stop)
    monkeypatch.setattr(core, "_need_space", lambda *a: (_ for _ in ()).throw(OSError(28, "full")))
    with pytest.raises(updates.UpdateError, match="disk space"):
        updates.download(r)


def test_leftovers_go_but_a_waiting_update_stays(installed):
    here = updates.folder()
    (here / "new").mkdir(parents=True)
    for name in ("Transcriptor-1.0.0-setup.exe", f"Transcriptor-{NEW}-setup.exe", "setup.log"):
        (here / name).write_bytes(b"")
    updates.tidy()
    assert sorted(p.name for p in here.iterdir()) == [f"Transcriptor-{NEW}-setup.exe", "setup.log"]


def test_the_installer_runs_by_itself_where_the_app_already_is(tmp_path):
    exe_dir = tmp_path / "My Programs" / "Transcriptor"
    command = updates.setup_command(tmp_path / "s.exe", exe_dir)
    assert {"/SILENT", "/update=1", "/CURRENTUSER", f"/DIR={exe_dir}"} <= set(command)
    assert "/ALLUSERS" in updates.setup_command(tmp_path / "s.exe", exe_dir, everyone=True)


# -- the portable copy ------------------------------------------------------------------ #
def tree(folder, version):
    (folder / "_internal" / "deep").mkdir(parents=True)
    (folder / "Transcriptor.exe").write_text(version)
    (folder / "_internal" / "deep" / f"{version}.dll").write_text(version)
    (folder / "portable.txt").write_text("portable")
    return folder


def test_a_portable_copy_is_replaced_and_its_data_stays(tmp_path):
    old, new = tree(tmp_path / "old", "1"), tree(tmp_path / "new", "2")
    (old / "data").mkdir()
    (old / "data" / "settings.json").write_text("mine")
    (old / "my notes.txt").write_text("mine too")
    updates.replace_files(new, old)
    assert (old / "Transcriptor.exe").read_text() == "2"
    assert [p.name for p in (old / "_internal" / "deep").iterdir()] == ["2.dll"]
    assert (old / "data" / "settings.json").read_text() == "mine" and (old / "my notes.txt").exists()
    assert not (old / ".old-version").exists()


def test_a_failed_replacement_brings_the_old_version_back(tmp_path, monkeypatch):
    old, new = tree(tmp_path / "old", "1"), tree(tmp_path / "new", "2")

    def full(source, target):
        target.mkdir()
        (target / "half").write_text("")
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(shutil, "copytree", full)
    with pytest.raises(OSError):
        updates.replace_files(new, old, patience=0)
    assert (old / "Transcriptor.exe").read_text() == "1"
    assert [p.name for p in (old / "_internal" / "deep").iterdir()] == ["1.dll"]


def test_the_new_portable_copy_waits_for_the_old_one_then_opens(tmp_path, monkeypatch):
    old, new = tree(tmp_path / "old", "1"), tree(tmp_path / "new" / "Transcriptor", "2")
    monkeypatch.setattr(updates, "_exe", lambda: new / "Transcriptor.exe")
    started = []
    monkeypatch.setattr(updates, "_start", lambda command, **k: started.append((command, time.time())))
    running = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])
    threading.Thread(target=running.wait, daemon=True).start()
    begun = time.time()
    assert updates.finish(old, running.pid) == 0
    assert started[0][0] == [old / "Transcriptor.exe"] and started[0][1] - begun > 0.7
    assert (old / "Transcriptor.exe").read_text() == "2"


def test_the_zip_is_unpacked(installed, tmp_path, monkeypatch):
    tree(tmp_path / "zip" / "Transcriptor", "2")
    monkeypatch.setattr(updates, "_exe", lambda: tmp_path / "Transcriptor.exe")
    monkeypatch.setattr(updates, "kind", lambda: "portable")
    file = tmp_path / "t.zip"
    with zipfile.ZipFile(file, "w") as z:
        for p in (tmp_path / "zip").rglob("*"):
            z.write(p, p.relative_to(tmp_path / "zip"))
    how, folder = updates.prepare(file, NEW)
    assert how == "portable" and (folder / "_internal" / "deep" / "2.dll").exists()
    file.write_bytes(b"not a zip")
    with pytest.raises(updates.UpdateError):
        updates.prepare(file, NEW)


# -- the Mac app ----------------------------------------------------------------------- #
@pytest.mark.skipif(sys.platform == "win32", reason="a shell script for the Mac")
@pytest.mark.parametrize("staged", [True, False])
def test_the_mac_app_changes_places_or_comes_back(tmp_path, staged):
    app, stage = tmp_path / "My Apps" / "Transcriptor.app", tmp_path / "My Apps" / ".Transcriptor-update"
    app.mkdir(parents=True)
    stage.mkdir()
    (app / "version").write_text("1")
    if staged:
        (stage / "Transcriptor.app").mkdir()
        (stage / "Transcriptor.app" / "version").write_text("2")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "open").write_text(f'#!/bin/sh\necho "$1" >> "{tmp_path}/opened"\n')
    (tmp_path / "bin" / "open").chmod(0o755)
    gone = subprocess.Popen(["true"])
    gone.wait()
    subprocess.run(["/bin/sh", "-c", updates.SWAP, "update", str(gone.pid), str(app), str(stage / "Transcriptor.app"),
                    str(stage / "old.app"), "image.dmg"], env={"PATH": f"{tmp_path}/bin:/usr/bin:/bin"}, timeout=30)
    assert (app / "version").read_text() == ("2" if staged else "1")
    opened = (tmp_path / "opened").read_text().splitlines()
    assert opened == ([str(app)] if staged else ["image.dmg", str(app)])


def test_what_the_starter_of_the_old_copy_left_isnt_passed_on(monkeypatch):
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", "x")
    assert "_PYI_ARCHIVE_FILE" not in updates._clean_env() and "PATH" in updates._clean_env()


# -- in the window -------------------------------------------------------------------- #
def pump(until, seconds=5):
    from PySide6.QtWidgets import QApplication
    end = time.time() + seconds
    while not until() and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert until()


@pytest.fixture
def offer(window, installed, monkeypatch):
    monkeypatch.setattr(updates, "ENABLED", True)
    monkeypatch.setattr(updates, "latest", lambda: updates._pick([release()]))
    window.cfg.last_update_check = 0
    window.show()
    window.updater.start()
    pump(lambda: window.update_bar.isVisible())
    return window


def test_a_new_version_is_offered_and_can_be_skipped(offer):
    bar, cfg = offer.update_bar, offer.cfg
    assert NEW in bar.text.text() and bar.go.text() == "Update" and cfg.last_version == __version__
    assert not updates.due(cfg.last_update_check)
    bar.skip.click()
    cfg.last_update_check = 0
    offer.updater.check()
    pump(lambda: not offer.updater.checking)
    assert bar.isHidden()
    said = []
    offer.updater.checked.connect(said.append)
    offer.updater.check(force=True)                          # asked for in Settings: said even so
    pump(lambda: said)
    assert NEW in said[0] and bar.isVisible()


def test_a_failed_check_is_quiet_and_soon_tried_again(window, installed, monkeypatch):
    monkeypatch.setattr(updates, "ENABLED", True)
    monkeypatch.setattr(updates, "latest", lambda: (_ for _ in ()).throw(OSError("offline")))
    window.updater.start()
    pump(lambda: not window.updater.checking)
    assert window.update_bar.isHidden() and updates.due(window.cfg.last_update_check)
    window.settings_panel._check_updates()
    pump(lambda: "Couldn't reach GitHub" in window.settings_panel.update_status.text())


def test_one_click_downloads_installs_and_opens_again(offer, monkeypatch):
    done, quits = [], []
    monkeypatch.setattr(updates, "download", lambda r, moved, cancel: (moved(0.5), moved(1.0), "file")[-1])
    monkeypatch.setattr(updates, "prepare", lambda file, version: ("setup", file))
    monkeypatch.setattr(updates, "install", lambda ready: done.append((ready, offer.isVisible(), offer.cfg.updating_to)))
    from PySide6.QtWidgets import QApplication
    monkeypatch.setattr(QApplication, "quit", lambda *a: quits.append(1))
    offer.update_bar.go.click()
    pump(lambda: quits)
    assert done == [(("setup", "file"), False, NEW)]        # the window was closed first


def test_it_waits_while_something_is_going_on(offer, monkeypatch):
    done = []
    monkeypatch.setattr(updates, "download", lambda r, moved, cancel: "file")
    monkeypatch.setattr(updates, "prepare", lambda file, version: ("setup", file))
    monkeypatch.setattr(updates, "install", done.append)
    offer.updater.busy = lambda: True
    offer.update_bar.go.click()
    pump(lambda: offer.updater.ready)
    assert not done and offer.isVisible() and offer.update_bar.go.text() == "Restart and update"


def test_a_failed_download_says_so_and_can_be_tried_again(offer, monkeypatch):
    def fail(*a):
        raise updates.UpdateError("The update couldn't be downloaded.")
    monkeypatch.setattr(updates, "download", fail)
    offer.update_bar.go.click()
    pump(lambda: "couldn't be downloaded" in offer.update_bar.text.text())
    assert offer.update_bar.go.text() == "Try again" and not offer.updater.working


def test_after_an_update_it_says_whether_it_worked(window, monkeypatch):
    window.show()
    window.cfg.updating_to = NEW
    window.updater.start()
    assert "didn't finish" in window.update_bar.text.text() and window.cfg.updating_to == ""
    window.update_bar.hide()
    window.cfg.last_version = "1.0.0"
    window.updater.start()
    assert __version__ in window.toast._text.text()
