"""Audio from video links, with a stand-in for the yt-dlp helper."""

import sys
import time

import pytest

from transcriptor import links

FAKE = r'''
import sys, pathlib
args = sys.argv[1:]
url = args[-1]
if url.endswith("/private"):
    print("ERROR: [youtube] abc: Private video. Sign in if you've been granted access")
    sys.exit(1)
template = args[args.index("-o") + 1]
path = pathlib.Path(template.replace("%(title).120B", "Entrevista con Lucía").replace("%(id)s", "abc")
                    .replace("%(ext)s", "m4a"))
print("title:Entrevista con Lucía", flush=True)
for pct in ("10.0", "55.5", "100.0"):
    print(f"[download]  {pct}% of 3.20MiB at 1.00MiB/s ETA 00:01", flush=True)
path.write_bytes(b"audio")
print(f"file:{path}", flush=True)
'''


@pytest.fixture
def helper(tmp_path, monkeypatch):
    script = tmp_path / "fake_ytdlp.py"
    script.write_text(FAKE, encoding="utf-8")
    monkeypatch.setattr(links, "helper_command", lambda: [sys.executable, str(script)])
    return script


def test_links_are_recognised():
    assert links.looks_like_url("https://www.youtube.com/watch?v=abc")
    assert links.looks_like_url("youtu.be/abc")
    assert not links.looks_like_url("just some words")
    assert not links.looks_like_url("")


def test_audio_is_fetched_with_progress(helper, tmp_path):
    seen = []
    path = links.fetch_audio("https://example.com/v", tmp_path / "out", lambda p, t: seen.append((p, t)))
    assert path.name == "Entrevista con Lucía [abc].m4a" and path.read_bytes() == b"audio"
    assert (55.5, "Entrevista con Lucía") in seen and seen[-1][0] == 100.0


def test_helpful_errors(helper, tmp_path):
    with pytest.raises(links.LinkError, match="sign-in"):
        links.fetch_audio("https://example.com/private", tmp_path)


def test_helper_updates_itself_once_a_day(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path))
    exe = links.helper_path()
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"x")
    calls = []
    monkeypatch.setattr(links.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    links.ensure_helper()
    assert calls == []                                       # fresh copy: nothing to do
    old = time.time() - 2 * links.UPDATE_EVERY
    import os
    os.utime(exe, (old, old))
    links.ensure_helper()
    assert calls and calls[0][-1] == "-U"
    links.ensure_helper()
    assert len(calls) == 1                                   # not again the same day


def test_window_adds_the_downloaded_audio(window, helper, tmp_path, monkeypatch):
    from PySide6.QtCore import QCoreApplication
    monkeypatch.setattr(links, "ensure_helper", lambda *a, **k: None)
    monkeypatch.setattr(links, "default_folder", lambda: tmp_path)
    def wait(condition):
        deadline = time.time() + 10
        while not condition() and time.time() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.02)
        QCoreApplication.processEvents()                      # deliver the last signals

    window.add_link("https://example.com/v")
    wait(lambda: window.model.items and not window.links.busy)
    assert [it.path.name for it in window.model.items] == ["Entrevista con Lucía [abc].m4a"]
    window.add_link("https://example.com/private")
    wait(lambda: not window.links.busy)
    assert len(window.model.items) == 1                       # nothing added, the error is shown instead


def test_network_trouble_is_explained_plainly(tmp_path, monkeypatch):
    script = tmp_path / "offline.py"
    script.write_text('print("ERROR: [youtube] x: Unable to download API page: Tunnel connection failed")\n'
                      'raise SystemExit(1)\n')
    monkeypatch.setattr(links, "helper_command", lambda: [sys.executable, str(script)])
    with pytest.raises(links.LinkError, match="Check your internet connection"):
        links.fetch_audio("https://example.com/v", tmp_path)


def test_only_the_published_helper_is_run(tmp_path, monkeypatch):
    import hashlib
    import io

    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path))
    program = b"p" * 1_200_000
    digest = [hashlib.sha256(program).hexdigest()]

    class Reply(io.BytesIO):
        headers, status = {}, 200

    def answer(url, *a, **k):
        return Reply(f"{digest[0]}  {links.helper_name()}\n".encode() if url.endswith("SUMS") else program)
    monkeypatch.setattr(links.core, "_open", answer)
    links.ensure_helper()
    assert links.helper_path().read_bytes() == program
    links.helper_path().unlink()
    digest[0] = "0" * 64
    with pytest.raises(links.LinkError, match="damaged"):
        links.ensure_helper()
    assert not links.helper_path().exists()
