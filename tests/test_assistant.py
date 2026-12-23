"""The assistant: summaries, questions and translations, on this computer or with an AI account."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from test_review import finished, open_review, pump  # noqa: F401  (fixtures)
from transcriptor import assistant as A
from transcriptor import core, keys, report
from transcriptor.config import AppConfig

LECTURE = [(0.0, 5.0, "Welcome to today's lecture on photosynthesis."),
           (65.0, 75.0, "Now the light reactions, in the thylakoid membranes."),
           (130.0, 140.0, "For next week, please read chapter four.")]


class Scripted(A.Writer):
    """A writer that answers from a script and remembers what it was asked."""
    label = "with a test writer"

    def __init__(self, answer="## Summary\nShort.", context=A.LOCAL_CONTEXT):
        self.answer, self.context, self.calls = answer, context, []

    def chat(self, system, messages, on_text=None, cancel=None, max_tokens=2000):
        self.calls.append((system, messages))
        text = self.answer(system, messages) if callable(self.answer) else self.answer
        for word in text.split(" "):
            if on_text:
                on_text(word + " ")
        return text


# --------------------------------------------------------------------------- #
# Reading a transcript
# --------------------------------------------------------------------------- #
def test_the_model_reads_times_and_speakers():
    lines = A.transcript_lines(LECTURE, [1, 2, 0])
    assert lines[0] == "[0:00] Speaker 1: Welcome to today's lecture on photosynthesis."
    assert lines[2] == "[2:10] For next week, please read chapter four."
    assert A.transcript_lines([(-1, -1, "No timings.")]) == ["No timings."]


def test_long_transcripts_are_read_in_parts():
    lines = [f"[{i}:00] " + "word " * 100 for i in range(60)]
    groups = A.parts(lines, 2000)
    assert sum(len(g) for g in groups) == 60 and len(groups) > 1
    assert all(sum(A.tokens(x) + 1 for x in g) <= 2000 for g in groups)


def test_a_long_lecture_is_summarised_from_notes_on_each_part():
    long = [(i * 10.0, i * 10.0 + 9, f"Sentence number {i} about topic {i // 50}. " * 6) for i in range(400)]
    writer = Scripted(lambda system, messages: "- [0:00] notes" if "part of a longer" in system
                      else "## Summary\nThe whole thing.\n## Chapters\n- [0:00-1:10] Start")
    steps = []
    text = A.summarise(writer, long, progress=lambda t, f: steps.append(t))
    parts = [c for c in writer.calls if "part of a longer" in c[0]]
    assert len(parts) > 1 and len(writer.calls) == len(parts) + 1
    assert "notes on consecutive parts" in writer.calls[-1][0]
    assert "- [0:00] Start" in text                        # time ranges are trimmed to the start
    assert steps[0].startswith("Reading part 1 of")


def test_a_summary_follows_the_chosen_language():
    writer = Scripted()
    A.summarise(writer, LECTURE, language="de")
    assert "Write in German." in writer.calls[0][0]
    A.summarise(writer, LECTURE, source_language="es")
    assert "Write in Spanish." in writer.calls[-1][0]


def test_local_summaries_in_other_languages_are_written_in_english_then_translated(monkeypatch):
    local = Scripted("## Summary\nThe class reads **chapter four**.\n\n## Chapters\n- [2:10] Homework")
    local.__class__ = type("FakeLocal", (Scripted, A.LocalWriter), {"count": lambda self, t: A.tokens(t)})
    seen = {}

    def fake_translate(lines, source, target, writer=None, progress=None, cancel=None, on_line=None):
        seen.update(lines=lines, source=source, target=target, writer=writer)
        return [f"<{t}>" for t in lines]
    monkeypatch.setattr(A, "translate", fake_translate)
    text = A.summarise(local, LECTURE, language="fa")
    assert "Write in English." in local.calls[0][0]
    assert seen["source"] == "en" and seen["target"] == "fa" and seen["writer"] is None
    assert text.splitlines() == ["## <Summary>", "<The class reads chapter four.>", "", "## <Chapters>",
                                 "- [2:10] <Homework>"]


def test_questions_point_to_the_moment_it_is_said():
    writer = Scripted("Read chapter four [2:10].")
    answer = A.answer(writer, LECTURE, "What is the homework?", history=[("Hi?", "Hello.")])
    system, messages = writer.calls[0]
    assert "[2:10] For next week" in system
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert answer == "Read chapter four [2:10]."


def test_questions_about_a_long_recording_read_the_parts_that_match():
    long = [(i * 5.0, i * 5.0 + 4, f"Filler sentence {i} about nothing much at all, really.") for i in range(3000)]
    long[2500] = (12500.0, 12504.0, "The budget for the bridge is four million.")
    writer = Scripted("Four million [3:28:20].")
    A.answer(writer, long, "What is the bridge budget?")
    system = writer.calls[0][0]
    assert "The budget for the bridge is four million." in system
    assert A.tokens(system) < A.LOCAL_CONTEXT


def test_translating_with_an_account_keeps_every_line_in_place():
    writer = Scripted(lambda system, messages: "1| Hola.\n3| Adiós." if "2|" in messages[0]["content"]
                      else "1| Mundo.")
    out = A.translate(["Hello.", "World.", "Goodbye."], "en", "es", writer)
    assert out == ["Hola.", "Mundo.", "Adiós."]           # the missed line was asked for on its own


def test_the_translation_model_needs_languages_it_knows():
    with pytest.raises(A.AssistantError, match="doesn't know"):
        A.translate(["Hi"], "en", "haw")
    assert A.translate(["Same"], "en", "en") == ["Same"]


def test_results_are_kept_with_the_recording(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path))
    media = tmp_path / "talk.wav"
    A.save_results(media, {"summary": {"text": "Hi"}})
    assert A.load_results(media) == {"summary": {"text": "Hi"}}
    assert A.load_results(tmp_path / "other.wav") == {}
    assert A.fingerprint(LECTURE) != A.fingerprint(LECTURE[:2])


# --------------------------------------------------------------------------- #
# AI accounts
# --------------------------------------------------------------------------- #
class _Server(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):  # noqa: N802
        if self.headers.get("Authorization") != "Bearer good-key":
            self.send_response(401)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"data": [{"id": "models/b-model"}, {"id": "a-model"}]}).encode())

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Server.seen.append(body)
        if body["model"] == "missing":
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for piece in ("<think>hmm</think>", "Hello", " there", "."):
            chunk = {"choices": [{"delta": {"content": piece}}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


@pytest.fixture
def server():
    httpd = HTTPServer(("127.0.0.1", 0), _Server)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1"
    httpd.shutdown()


def test_openai_compatible_services_stream_their_answer(server):
    writer = A.OpenAIWriter("custom", "good-key", "a-model", server)
    pieces = []
    assert writer.chat("Be brief.", [{"role": "user", "content": "Hi"}], pieces.append) == "Hello there."
    assert "".join(pieces).endswith("Hello there.")
    sent = _Server.seen[-1]
    assert sent["stream"] and sent["messages"][0] == {"role": "system", "content": "Be brief."}
    assert writer.models() == ["a-model", "b-model"]
    with pytest.raises(A.AssistantError, match="didn't accept the API key"):
        A.OpenAIWriter("custom", "bad", "a-model", server).models()
    with pytest.raises(A.AssistantError, match="doesn't know that model"):
        A.OpenAIWriter("custom", "good-key", "missing", server).chat("", [{"role": "user", "content": "x"}])


def test_a_service_that_isnt_running_says_so():
    writer = A.OpenAIWriter("ollama", "", "llama3", "http://127.0.0.1:9/v1")
    with pytest.raises(A.AssistantError, match="Make sure it is running"):
        writer.chat("", [{"role": "user", "content": "x"}])


def test_accounts_need_their_key_and_model():
    with pytest.raises(A.AssistantError, match="Add your ChatGPT API key"):
        A.OpenAIWriter("openai", "", "gpt")
    with pytest.raises(A.AssistantError, match="Choose a model"):
        A.OpenAIWriter("ollama", "", "")
    with pytest.raises(A.AssistantError, match="Claude API key"):
        A.ClaudeWriter("")


class _Stream:
    def __init__(self, texts, stop="end_turn"):
        self.text_stream = iter(texts)
        self.final = SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text="".join(texts))])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.final


def test_claude_streams_and_falls_back_on_a_refusal():
    pytest.importorskip("anthropic")
    writer = A.ClaudeWriter("sk-test", "claude-opus-5-6")
    calls = []

    def beta_stream(**kw):
        calls.append(kw)
        return _Stream(["Sum", "mary."])
    writer.client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=beta_stream)))
    pieces = []
    assert writer.chat("sys", [{"role": "user", "content": "x"}], pieces.append) == "Summary."
    assert pieces == ["Sum", "mary."]
    assert calls[0]["fallbacks"] == "default" and calls[0]["betas"] == ["server-side-fallback-2026-07-01"]
    assert calls[0]["model"] == "claude-opus-5-6" and calls[0]["system"] == "sys"

    writer.client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(
        stream=lambda **kw: _Stream([], stop="refusal"))))
    with pytest.raises(A.AssistantError, match="declined"):
        writer.chat("sys", [{"role": "user", "content": "x"}])

    haiku = A.ClaudeWriter("sk-test", "claude-haiku-5-5")         # no fallback for Haiku
    haiku.client = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: _Stream(["Ok"])))
    assert haiku.chat("sys", [{"role": "user", "content": "x"}]) == "Ok"


def test_keys_stay_out_of_the_settings_file(tmp_path, monkeypatch):
    from transcriptor import config
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(keys, "_keyring", lambda: None)
    keys.put("openai", " sk-secret ")
    assert keys.get("openai") == "sk-secret"
    cfg = AppConfig()
    cfg.assistant, cfg.service = "account", "openai"
    cfg.save()
    assert "sk-secret" not in (tmp_path / "settings.json").read_text()
    keys.put("openai", "")


def test_odd_assistant_settings_fall_back_to_safe_ones(tmp_path, monkeypatch):
    from transcriptor import config
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    (tmp_path / "settings.json").write_text(json.dumps({
        "assistant": "cloud", "local_model": "huge", "service": "nope", "service_models": ["x"],
        "summary_language": "xx", "auto_translate": "fa", "auto_summary": "yes"}))
    cfg = AppConfig.load()
    assert (cfg.assistant, cfg.local_model, cfg.service) == ("local", "better", "claude")
    assert cfg.service_models == {} and cfg.summary_language == "" and cfg.auto_translate == "fa"
    assert cfg.auto_summary is False


# --------------------------------------------------------------------------- #
# Problem reports
# --------------------------------------------------------------------------- #
def test_a_report_shows_what_matters_and_hides_names_on_request(tmp_path):
    (tmp_path / "error.log").write_text("Traceback\nMemoryError: in /home/amir/Secret talk.wav\n")
    cfg = AppConfig()
    cfg.prompt = "Dr. Private Name"
    data = report.build("Secret talk.wav couldn't be transcribed", "Traceback: C:\\Users\\amir\\Secret talk.wav",
                        cfg, tmp_path, "I pressed Start", "me@example.com", ["Secret talk.wav"], keep_names=False)
    text = report.as_text(data)
    assert "Secret" not in text and "<file>" in text
    assert "Dr. Private Name" not in text                      # the names-and-terms box is never sent
    assert "Transcriptor" in data["system"]["app"] and data["settings"]["model"] == cfg.model
    assert data["reply to"] == "me@example.com" and "MemoryError" in data["log"]
    kept = report.as_text(report.build("Secret talk.wav failed", "", cfg, tmp_path, names=["Secret talk.wav"]))
    assert "Secret talk.wav" in kept


def test_a_report_is_delivered_as_one_message(monkeypatch):
    got = {}

    class Inbox(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):  # noqa: N802
            got.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")
    httpd = HTTPServer(("127.0.0.1", 0), Inbox)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        report.send({"what happened": "It broke", "reply to": "me@example.com"},
                    f"http://127.0.0.1:{httpd.server_port}/f/test")
    finally:
        httpd.shutdown()
    assert got["email"] == "me@example.com" and "It broke" in got["message"] and "It broke" in got["_subject"]
    monkeypatch.setattr(report, "REPORT_ENDPOINT", "")
    monkeypatch.delenv("TRANSCRIPTOR_REPORT_URL", raising=False)
    with pytest.raises(OSError, match="isn't set up"):
        report.send({"what happened": "x"})


# --------------------------------------------------------------------------- #
# In the app
# --------------------------------------------------------------------------- #
@pytest.fixture
def scripted(monkeypatch):
    writer = Scripted(lambda system, messages: "Read chapter four [0:02]." if "answer questions" in system
                      else "## Summary\nA short talk.\n\n## Chapters\n- [0:00] Hello\n- [0:06] Goodbye")
    monkeypatch.setattr(A, "writer_for", lambda cfg, progress=None, cancel=None: writer)
    return writer


def test_summarise_ask_and_jump_from_the_review(window, finished, scripted):  # noqa: F811
    review = open_review(window, *finished)
    review.show_tab("summary")
    page = review.summary
    assert page.stack.currentWidget() is page.empty and page.empty_note.text().startswith("Runs on this computer")
    page.summarise()
    pump(lambda: not page.working)
    assert "A short talk." in page.view.toPlainText() and page.redo.text() == "Redo"
    assert A.load_results(finished[0])["summary"]["text"].startswith("## Summary")
    page.question.setText("What is the homework?")
    page.ask()
    pump(lambda: not page.working)
    assert page.qa == [["What is the homework?", "Read chapter four [0:02]."]]
    assert "Questions" in page.view.toPlainText()
    page._on_link(__import__("PySide6.QtCore", fromlist=["QUrl"]).QUrl("t:6"))
    pump(lambda: review.player.is_playing, 3)
    assert review.player.current() == pytest.approx(6.0, abs=0.5)
    review.player.pause()
    assert "A short talk." in review.plain_text()               # Copy copies what is on show
    # Correcting the transcript marks the summary as outdated.
    review.show_tab("transcript")
    review.model.setData(review.model.index(1, 1), "This is a test.")
    assert review.save()
    review.show_tab("summary")
    assert "corrected after this summary" in page.made.text() and page.redo.text() == "Update"


def test_translate_from_the_review_and_save_subtitles(window, finished, scripted, monkeypatch):  # noqa: F811
    window.cfg.assistant = "account"
    scripted.answer = lambda system, messages: "\n".join(
        f"{n}| ES {line.split('| ', 1)[1]}" for n, line in enumerate(messages[0]["content"].splitlines(), 1))
    review = open_review(window, *finished)
    review.show_tab("translation")
    page = review.translation
    page.target.setCurrentIndex(page.target.findData("es"))
    assert window.cfg.translate_to == "es"
    page.translate()
    pump(lambda: not page.working)
    assert page.lines == ["ES Hello there, friend.", "ES This is a tset.", "ES Goodbye now."]
    assert page.table.item(1, 2).text() == "ES This is a tset."
    out = finished[0].with_name("talk (Spanish).srt")
    monkeypatch.setattr("transcriptor.gui.assistant_view.QFileDialog.getSaveFileName",
                        lambda *a, **k: (str(out), "SRT subtitles (*.srt)"))
    page.save_as()
    assert "ES Goodbye now." in out.read_text(encoding="utf-8") and "00:00:06,000" in out.read_text()
    page.target.setCurrentIndex(page.target.findData("en"))
    assert not page.go.isEnabled() and "already in this language" in page.made.text()


def test_problems_can_be_reported_from_where_they_appear(window, finished, scripted, monkeypatch):  # noqa: F811
    def broken(*a, **k):
        raise A.AssistantError("Claude didn't accept the API key. Check it in Settings › Assistant.")
    monkeypatch.setattr(A, "writer_for", broken)
    review = open_review(window, *finished)
    review.show_tab("summary")
    review.summary.summarise()
    pump(lambda: not review.summary.working)
    assert not review.summary.problem_bar.isHidden() and not review.summary.settings_btn.isHidden()
    shown = []
    monkeypatch.setattr("transcriptor.gui.main_window.ReportDialog",
                        lambda *a, **k: SimpleNamespace(exec=lambda: shown.append(a)))
    review.summary.report.emit(review.summary.problem_text.text(), "details")
    assert shown and shown[0][0].startswith("Claude didn't accept") and "talk.wav" in shown[0][3]


def test_new_transcripts_are_summarised_automatically(window, finished, scripted):  # noqa: F811
    window.cfg.auto_summary = True
    media, outs = finished
    window.helper.after_transcribing(media, outs)
    pump(lambda: not window.helper.busy)
    assert A.load_results(media)["summary"]["text"].startswith("## Summary")
    review = open_review(window, media, outs)
    review.show_tab("summary")
    assert "A short talk." in review.summary.view.toPlainText()
    # A transcript that was already summarised isn't done again.
    count = len(scripted.calls)
    window.helper.after_transcribing(media, outs)
    pump(lambda: not window.helper.busy)
    assert len(scripted.calls) == count
    assert core.load_review(media, outs) is not None


def test_the_command_line_can_summarise_and_translate_too(media_dir, monkeypatch, fake_engine):
    from transcriptor import cli
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(media_dir / "data"))
    monkeypatch.setattr(core, "Engine", fake_engine)
    monkeypatch.setattr(A, "LocalWriter", type("Local", (Scripted,), {
        "__init__": lambda self, *a, **k: Scripted.__init__(self, "## Summary\nHi.")}))
    monkeypatch.setattr(A, "translate", lambda lines, source, target, *a, **k: [f"FA {t}" for t in lines])
    assert cli.main([str(media_dir / "a.mp3"), "-f", "srt", "-q", "--summary", "--translate-to", "fa"]) == 0
    assert (media_dir / "a summary.md").read_text(encoding="utf-8") == "## Summary\nHi.\n"
    assert "FA Hello there." in (media_dir / "a (Persian).srt").read_text(encoding="utf-8")
    assert cli.main([str(media_dir / "a.mp3"), "--translate-to", "zz"]) == 2


def test_an_old_processor_is_told_to_use_an_account_instead(monkeypatch):
    monkeypatch.setattr(A, "cpu_can_run_local", lambda: False)
    with pytest.raises(A.AssistantError, match="processor is too old"):
        A.LocalWriter("standard")


def test_lines_are_translated_as_whole_sentences():
    segs = [(0.0, 2.0, "Today we are going to talk about"), (2.0, 4.0, "the light reactions, which happen"),
            (4.0, 6.0, "in the thylakoid membranes."), (6.5, 8.0, "Any questions?"),
            (12.0, 13.0, "After a long pause"), (13.0, 14.0, "Okay")]
    groups = A.sentences(segs)
    assert groups == [(0, 2), (3, 3), (4, 5)]          # punctuation, then a 4-second pause
    whole = A.join_sentences(segs, groups)
    assert whole[0] == (0.0, 6.0, "Today we are going to talk about the light reactions, which happen in the "
                                  "thylakoid membranes.")
    assert A.sentences([(0, 1, "x " * 300)] * 3) == [(0, 0), (1, 1), (2, 2)]   # too long: never one huge piece


def test_the_translation_tab_shows_sentences(window, finished, scripted):  # noqa: F811
    media, outs = finished
    window.cfg.assistant = "account"
    split = [(0.0, 1.0, "Hello there,"), (1.0, 2.0, "my friend."), (2.5, 5.0, "This is a tset.")]
    core.write_review(media, split, None, None, {"file": media.name, "language": "en"}, outs)
    outs[0].write_text(core.render(split, "txt"), encoding="utf-8")
    core.write_review(media, split, None, None, {"file": media.name, "language": "en"}, outs)
    scripted.answer = lambda system, messages: "\n".join(
        f"{n}| ES {line.split('| ', 1)[1]}" for n, line in enumerate(messages[0]["content"].splitlines(), 1))
    review = open_review(window, media, outs)
    review.show_tab("translation")
    page = review.translation
    page.target.setCurrentIndex(page.target.findData("es"))
    page.translate()
    pump(lambda: not page.working)
    assert page.lines == ["ES Hello there, my friend.", "ES This is a tset."]
    assert page.table.rowCount() == 2 and page.translated_segments()[0][:2] == (0.0, 2.0)
    assert A.load_results(media)["translations"]["es"]["groups"] == [[0, 1], [2, 2]]
    page.set_playhead(3.0)
    assert [page.table.item(r, 2).data(Qt.BackgroundRole) is not None for r in (0, 1)] == [False, True]
