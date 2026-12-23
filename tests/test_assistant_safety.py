"""The assistant when things go wrong: two jobs at once, answers cut off, models that wander."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from transcriptor import assistant as A
from transcriptor import keys, library, online, report

SEGS = [(0.0, 5.0, "Hello."), (65.0, 75.0, "The budget is ten."), (130.0, 140.0, "Now it is twelve.")]


def test_results_made_at_the_same_time_are_all_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(A.core, "app_data_dir", lambda: tmp_path)
    media = tmp_path / "talk.mp3"
    jobs = [threading.Thread(target=A.update_results, args=(media, lambda d, n=n: A.keep_translation(d, n, {"lines": []})))
            for n in ("it", "fr", "de", "es")]
    jobs.append(threading.Thread(target=A.update_results, args=(media, lambda d: A.keep_answer(d, "q", "a"))))
    jobs.append(threading.Thread(target=A.update_results, args=(media, lambda d: d.update(summary={"text": "s"}))))
    [j.start() for j in jobs]
    [j.join() for j in jobs]
    kept = A.load_results(media)
    assert set(kept["translations"]) == {"it", "fr", "de", "es"} and kept["qa"] == [["q", "a"]] and kept["summary"]


def test_one_local_model_works_at_a_time():
    inside, order = threading.Event(), []

    def first():
        with A._turn():
            inside.set()
            time.sleep(0.3)
            order.append("first")
    t = threading.Thread(target=first)
    t.start()
    inside.wait()
    assert not A.unload()                                  # at work: its memory isn't taken away
    stop = threading.Event()
    stop.set()
    with pytest.raises(A.Cancelled), A._turn(stop):
        pass
    with A._turn():
        order.append("second")
    t.join()
    assert order == ["first", "second"] and A.unload()


def test_chapters_and_times_are_put_right():
    text = ("## Summary\nTwelve [2:15], said at [9:59].\n## Chapters\n- [2:10] End\n- [0:00] Start\n- [1:07] Budget\n"
            "- [1:06] Budget again")
    text = A.tidy_chapters(A.real_times(text, SEGS), SEGS)
    assert text.splitlines()[-3:] == ["- [0:00] Start", "- [1:05] Budget", "- [2:10] End"]
    assert "Twelve [2:10], said at ." in text              # that time doesn't exist
    long = [(i * 10.0, i * 10.0 + 10, "x") for i in range(100)]
    many = "## Chapters\n" + "\n".join(f"- [{A.core.format_clock(s)}] x" for s, _, _ in long)
    assert 6 <= len(A.tidy_chapters(many, long).splitlines()) - 1 <= 12


def test_sentences_are_translated_one_by_one():
    assert A.single_sentences("We met. Mr. Rossi was late! Who knows? 3.5 is fine.") == [
        "We met.", "Mr. Rossi was late!", "Who knows?", "3.5 is fine."]
    assert A.single_sentences("今日は。明日は。") == ["今日は。", "明日は。"]
    assert A.single_sentences("") == [""]


class _Odd(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *args):
        pass

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Odd.seen.append((self.path, body))
        kind = body["model"]
        if kind == "new" and "max_tokens" in body:
            return self._send(400, b'{"error": {"message": "Use max_completion_tokens instead of max_tokens"}}')
        if kind == "poor":
            return self._send(429, b'{"error": {"message": "You exceeded it", "code": "insufficient_quota"}}')
        if self.path == "/api/chat":
            rows = [{"message": {"content": "Hi"}}, {"message": {"content": "."}, "done": True, "done_reason": "stop"}]
            return self._send(200, b"".join(json.dumps(r).encode() + b"\n" for r in rows))
        end = {"cut": "length", "dropped": None}.get(kind, "stop")
        rows = [{"choices": [{"delta": {"content": "Half an ans"}, "finish_reason": end}]}]
        if kind == "failing":
            rows.append({"error": {"message": "overloaded"}})
        data = b"".join(b"data: " + json.dumps(r).encode() + b"\n\n" for r in rows)
        self._send(200, data + (b"data: [DONE]\n\n" if end == "stop" else b""))

    def _send(self, code, data):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def odd():
    httpd = HTTPServer(("127.0.0.1", 0), _Odd)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1"
    httpd.shutdown()


def test_answers_that_were_cut_off_are_not_kept(odd):
    ask = [{"role": "user", "content": "x"}]

    def writer(model, service="groq"):
        w = A.OpenAIWriter(service, "key", model, odd)
        w.local_server = False
        return w
    for model in ("cut", "dropped"):
        with pytest.raises(A.AssistantError, match="cut off"):
            writer(model).chat("", ask)
    with pytest.raises(A.AssistantError, match="overloaded"):
        writer("failing").chat("", ask)
    with pytest.raises(A.AssistantError, match="no credit left"):
        writer("poor").chat("", ask)
    assert writer("new").chat("", ask) == "Half an ans"      # asked again the way this model wants it
    assert writer("any", "openai").chat("", ask) and "max_completion_tokens" in _Odd.seen[-1][1]
    assert A.OpenAIWriter("ollama", "", "llama", odd).chat("", ask) == "Hi."
    assert _Odd.seen[-1][0] == "/api/chat" and _Odd.seen[-1][1]["options"]["num_ctx"] == 8000


def test_notes_on_many_hours_still_fit(monkeypatch):
    from test_assistant import Scripted
    long = [(i * 5.0, i * 5.0 + 5, "Something was said here about the plan for next year.") for i in range(6000)]
    w = Scripted("- [0:00] a note that goes on and on " * 20, context=8192)
    A.summarise(w, long)
    assert all(A.tokens(m[0]["content"]) <= 8192 - 1800 for _, m in w.calls)


def test_reports_hide_keys_and_file_names():
    text = ('Error in C:\\Users\\Anna Bianchi\\My talks\\Interview with Marco.mp3 at "D:/Lab work/x y.wav" and '
            "/home/anna/thesis notes.docx\nInvalid header Bearer sk-abc123456789xyz\n"
            'File "C:\\Program Files\\Transcriptor\\core.py", line 5')
    out = report.scrub(text, keep_names=False)
    for secret in ("Anna", "Marco", "Lab", "thesis", "sk-abc"):
        assert secret not in out, out
    assert "core.py" in out and "line 5" in out


def test_keys_are_cleaned_of_what_pasting_brings(monkeypatch):
    monkeypatch.setattr(keys, "_keyring", lambda: None)
    monkeypatch.setitem(keys._memory, "groq", "")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_abc\r\n")
    assert online.key_for("groq") == "gsk_abc"


def test_one_bad_gemini_time_does_not_spoil_the_rest():
    rows = [{"start": i, "end": i + 1, "text": f"line {i}"} for i in range(10)]
    rows[4]["start"] = "oops"
    out = online.gemini_segments({"segments": rows}, 100, 20)
    assert [s.start for s in out][:4] == [100, 101, 102, 103] and out[4].start == 104 and out[5].start == 105


def test_searching_a_big_library_is_quick():
    entry = library.history.Entry(media="talk.mp3")
    some = [library.Passage(entry, [(0.0, "x")], f"budget number {i} " + " ".join(f"word{(i * j) % 5000}" for j in range(80)))
            for i in range(5000)]
    library.by_words(some, "budgets")
    began = time.time()
    scores = library.by_words(some, "What about the budgets?")
    assert time.time() - began < 1 and all(s > 0 for s in scores)


def test_pictures_in_an_answer_are_never_fetched():
    from transcriptor.gui.assistant_view import linked
    assert linked("See ![plan](http://evil/x.png) at [1:05]") == "See plan at [1:05](t:65)"
