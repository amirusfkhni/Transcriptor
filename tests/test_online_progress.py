"""What is shown while an online service works: every step from the engine, text as Gemini writes it,
Stop taking effect at once, and the panel under the live transcript."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from transcriptor import core, online

RATE = core.SAMPLE_RATE


@pytest.fixture
def server(monkeypatch):
    """A real local web server standing in for the services; .answer(handler) writes the reply."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            box.bodies.append(self.rfile.read(int(self.headers["Content-Length"])))
            box.answer(self)

        def log_message(self, *args):
            pass

    class Box:
        bodies: list = []
        answer = None
    box = Box()
    box.bodies = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    box.url = f"http://127.0.0.1:{httpd.server_port}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(core, "_ssl_context", lambda: None)
    yield box
    httpd.shutdown()
    httpd.server_close()


def audio(monkeypatch, seconds):
    noise = (np.random.default_rng(1).standard_normal(RATE * seconds) * 0.05).astype(np.float32)
    monkeypatch.setattr(core, "decode_audio", lambda media, sampling_rate=RATE, report=None, stopped=None: noise)


def engine(service, server, **kw):
    eng = online.OnlineEngine(service, "key", address=server.url, **kw)
    eng.steps = []
    eng.on_progress = lambda stage, **d: eng.steps.append((stage, d))
    return eng


def test_every_step_is_reported_over_a_real_connection(server, monkeypatch):
    audio(monkeypatch, 400)                               # three parts for OpenAI

    def answer(h):
        body = json.dumps({"language": "english", "segments": [{"start": 1, "end": 2, "text": "Hello."}]}).encode()
        h.send_response(200)
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)
    server.answer = answer
    eng = engine("openai", server)
    segs, info = eng.transcribe(core.Path("x.mp3"), None, False)
    assert len(list(segs)) == len(server.bodies) and info.language == "en"
    stages = [s for s, _ in eng.steps]
    assert stages[0] == "reading"
    parts = eng.steps[-1][1]["parts"]
    assert parts == len(server.bodies) >= 2
    for name in ("preparing", "working", "received"):
        assert stages.count(name) == parts
    up = [d for s, d in eng.steps if s == "uploading" and d["part"] == 1]
    assert len(up) > 10 and up[-1]["sent"] == up[-1]["size"] == len(server.bodies[0])
    pcts = [d["pct"] for _, d in eng.steps]
    assert pcts == sorted(pcts) and pcts[-1] == pytest.approx(100)


def test_gemini_text_is_reported_while_it_is_written(server, monkeypatch):
    audio(monkeypatch, 30)
    pause = threading.Event()
    text = json.dumps({"language": "it", "segments": [{"start": 0.5, "end": 3, "text": "Ciao {a} tutti."},
                                                      {"start": 4, "end": 9, "text": "Cominciamo."}]})
    cut = text.index("Cominc")

    def event(h, piece, **extra):
        doc = {"candidates": [{"content": {"parts": [{"text": piece}]}, **extra}]}
        h.wfile.write(f"data: {json.dumps(doc)}\r\n\r\n".encode())
        h.wfile.flush()

    def answer(h):
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream")
        h.end_headers()
        event(h, text[:cut])
        pause.wait(5)
        event(h, text[cut:], finishReason="STOP")
    server.answer = answer
    eng = engine("gemini", server)
    seen_early = []

    def on_progress(stage, **d):
        eng.steps.append((stage, d))
        if stage == "writing" and not pause.is_set():     # the first line, before the answer is finished
            seen_early.extend(d["lines"])
            pause.set()
    eng.on_progress = on_progress
    segs, info = eng.transcribe(core.Path("x.mp3"), None, False)
    assert seen_early == [(0.5, "Ciao {a} tutti.")]
    assert [s.text.strip() for s in segs] == ["Ciao {a} tutti.", "Cominciamo."] and info.language == "it"


def test_stop_does_not_wait_for_the_service(server, monkeypatch):
    audio(monkeypatch, 5)
    asked, let_go = threading.Event(), threading.Event()

    def answer(h):
        asked.set()
        let_go.wait(10)
    server.answer = answer
    eng = engine("groq", server)
    eng.cancel = threading.Event()
    threading.Thread(target=lambda: (asked.wait(5), eng.cancel.set()), daemon=True).start()
    t0 = time.monotonic()
    with pytest.raises(core.StopTranscription):
        eng.transcribe(core.Path("x.mp3"), None, False)
    assert time.monotonic() - t0 < 4
    let_go.set()


def test_a_retry_says_why_and_how_long():
    class Flaky:
        model, calls = "whisper-1", 0

        def transcribe(self, part):
            self.calls += 1
            if self.calls == 1:
                raise online.OnlineError("slow down", "limit")
            return [], "en"
    eng = online.OnlineEngine("openai", "k", client=Flaky(), sleep=lambda s: None)
    steps = []
    eng.on_progress = lambda stage, **d: steps.append((stage, d))
    eng._send(online.Request(b"", 1.0, None, "", "transcribe"), {"part": 1, "parts": 1, "start": 0, "length": 1,
                                                                "duration": 1})
    waiting = next(d for s, d in steps if s == "waiting")
    assert waiting["seconds"] == online.RETRIES[0] and waiting["reason"] == "limit" and steps[-1][0] == "received"


def step(window, media, stage, **d):
    base = dict(media=media, service="gemini", part=1, parts=2, start=0.0, length=60.0, duration=120.0, pct=0.0)
    window.on_event("online_progress", {**base, "stage": stage, **d})


def test_the_panel_follows_the_service(window, media_dir):
    media = media_dir / "a.mp3"
    window.add_paths([media])
    window.on_event("file_start", {"media": media, "name": "a.mp3", "index": 0, "total": 1})
    panel, item = window.online_panel, window.model.items[0]
    window.on_event("online_progress", {"media": media, "service": "gemini", "stage": "reading", "pct": 0.0})
    assert panel.isVisibleTo(window) and panel.title.text().startswith("Reading")
    step(window, media, "uploading", sent=1048576, size=2097152, pct=4.0)
    assert "Uploading to Google Gemini" in panel.title.text() and "1.0 of 2.0 MB" in panel.detail.text()
    assert "Part 1 of 2" in panel.detail.text() and item.pct == 4.0
    step(window, media, "working", pct=7.5)
    panel.part_since -= 30                                # half a minute later the bar has moved by itself
    panel._tick()
    assert 7.5 < item.pct < 50 and "transcribing" in panel.title.text()
    moved = item.pct
    step(window, media, "writing", at=20.0, lines=[(0.0, "A first line.")], pct=20.0)
    assert item.pct == max(moved, 20.0)                   # never backwards
    assert ("draft", 0.0, "A first line.") in window.transcript._live
    assert "A first line." not in window.transcript.plain()        # not copied or saved until it is final
    step(window, media, "received", pct=50.0)
    window.on_event("segment", {"start": 0.0, "end": 5.0, "text": "A first line.", "pct": 4.0})
    assert not any(e[0] == "draft" for e in window.transcript._live) and item.pct >= 50
    assert "A first line." in window.transcript.plain()
    window.on_event("online_failed", {"media": media, "service": "gemini", "message": "No.", "reason": "limit"})
    window._online_failed = None
    assert not panel.active and panel.isHidden() and not panel._timer.isActive()


def test_the_wait_before_a_retry_counts_down(window, media_dir):
    media = media_dir / "a.mp3"
    window.add_paths([media])
    window.on_event("file_start", {"media": media, "name": "a.mp3", "index": 0, "total": 1})
    step(window, media, "waiting", seconds=15, reason="network")
    panel = window.online_panel
    assert "connection dropped" in panel.title.text() and "15 s" in panel.title.text()
    panel.since -= 5
    panel._tick()
    assert "10 s" in panel.title.text()
