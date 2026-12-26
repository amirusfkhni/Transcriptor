"""Transcribing with an online account (OpenAI, Gemini, Groq): parsing the services' answers, the
requests sent, per-file engines in a batch, retries, and handing over to this computer when the
service can't be used. Nothing here goes online: the HTTP layer is replaced."""

import io
import json
import threading
from urllib.error import HTTPError

import numpy as np
import pytest

from transcriptor import core, online

RATE = core.SAMPLE_RATE


@pytest.fixture
def quiet_audio(monkeypatch):
    """Every file decodes to 30 s of near silence (the test files aren't real audio)."""
    audio = (np.random.default_rng(1).standard_normal(RATE * 30) * 0.001).astype(np.float32)
    monkeypatch.setattr(core, "decode_audio", lambda media, sampling_rate=RATE, report=None, stopped=None: audio)
    return audio


class FakeClient:
    """Answers each part with canned lines; can fail on a given call."""

    def __init__(self, service="openai", lines=None, fail=None, language="es"):
        self.service, self.model = service, online.SERVICES[service][2]
        self.lines = lines or [(0.5, 2.0, "Hola a todos."), (2.5, 5.0, "Empezamos ya.")]
        self.fail, self.language, self.parts = fail or {}, language, []

    def transcribe(self, part):
        self.parts.append(part)
        n = len(self.parts)
        if n in self.fail:
            raise self.fail[n]
        segs = [online._segment(s, e, t, online.spread_words(t, s, e) if self.service != "gemini" else None)
                for s, e, t in self.lines]
        return segs, self.language


def run(settings, media, engine_factory, local=None):
    events, stop = [], threading.Event()
    core.run_batch(settings, core.JobQueue(media), lambda kind, **d: events.append((kind, d)), stop,
                   local, make_online=engine_factory)
    return events


# --------------------------------------------------------------------------- #
# Reading the services' answers
# --------------------------------------------------------------------------- #
def test_whisper_answer_becomes_lines_with_every_word_timed():
    doc = {"language": "english", "text": "Hello, world! It's me.",
           "segments": [{"start": 0.0, "end": 1.0, "text": " Hello, world!", "no_speech_prob": 0.01,
                         "avg_logprob": -0.2},
                        {"start": 1.0, "end": 2.4, "text": " It's me.", "no_speech_prob": 0.02, "avg_logprob": -0.3}],
           "words": [{"word": "Hello", "start": 0.0, "end": 0.4}, {"word": "world", "start": 0.5, "end": 0.9},
                     {"word": "it", "start": 1.0, "end": 1.3}, {"word": "'s", "start": 1.3, "end": 1.6},
                     {"word": "me", "start": 1.7, "end": 2.2}]}
    segs = online.whisper_segments(doc, 600.0, 2.4)
    assert [(s.start, s.end, s.text.strip()) for s in segs] == [(600.0, 601.0, "Hello, world!"),
                                                               (601.0, 602.4, "It's me.")]
    words = segs[1].words
    assert "".join(w.word for w in words).strip() == "It's me."         # so run_batch keeps the timings
    assert (words[0].start, words[0].end) == (601.0, 601.6)
    assert segs[0].no_speech_prob == 0.01 and online._language_code(doc["language"]) == "en"


def test_whisper_answer_without_segments_is_one_line():
    segs = online.whisper_segments({"text": "Just this."}, 0.0, 4.0)
    assert len(segs) == 1 and segs[0].text.strip() == "Just this." and segs[0].end == 4.0


def test_gemini_lines_keep_their_order_and_stay_inside_the_part():
    doc = {"language": "it", "segments": [{"start": 0.4, "end": 2.0, "text": "Ciao."},
                                          {"start": 1.5, "end": 0.0, "text": "Come va?"},       # end before start
                                          {"start": 9.0, "end": 99.0, "text": "Bene."}]}       # past the end
    segs = online.gemini_segments(doc, 10.0, 12.0)
    starts = [s.start for s in segs]
    assert starts == sorted(starts) and all(10.0 <= s.start <= s.end <= 22.0 for s in segs)
    assert segs[1].end > segs[1].start and segs[0].words is None


def test_gemini_lines_without_usable_times_share_the_part_by_length():
    doc = {"segments": [{"start": 0, "end": 0, "text": "One two three."}, {"start": 0, "end": 0, "text": "Four."}]}
    segs = online.gemini_segments(doc, 0.0, 20.0)
    assert segs[0].start == 0.0 and segs[-1].end == pytest.approx(20.0) and segs[0].end > 10


def test_parts_start_where_a_paused_file_stopped(quiet_audio):
    long = np.zeros(RATE * 1500, dtype=np.float32)
    parts = online.plan_parts(long, start=700)
    assert parts[0][0] == 700 * RATE and parts[-1][1] == len(long)


def test_flac_is_small_and_complete():
    import av
    audio = (np.sin(np.arange(RATE * 5) / 10) * 0.3).astype(np.float32)
    data = online.flac_bytes(audio)
    with av.open(io.BytesIO(data)) as c:
        assert sum(f.samples for f in c.decode(audio=0)) == len(audio)
    assert len(data) < len(audio) * 2                      # smaller than 16-bit WAV


# --------------------------------------------------------------------------- #
# The requests
# --------------------------------------------------------------------------- #
class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def capture(monkeypatch, client, answer):
    sent = []

    def fake_open(req, timeout=600):
        sent.append(req)
        return Response(json.dumps(answer).encode())
    monkeypatch.setattr(client, "_open", fake_open)
    return sent


def test_openai_request_asks_for_word_times(monkeypatch):
    client = online.Client("openai", "sk-test")
    sent = capture(monkeypatch, client, {"language": "spanish", "segments": [], "text": "Hola."})
    segs, lang = client.transcribe(online.Request(b"FLAC", 3.0, "es", "Lucía, Marta", "transcribe"))
    req = sent[0]
    body = req.data.decode("latin-1")
    assert req.full_url == "https://api.openai.com/v1/audio/transcriptions"
    assert req.get_header("Authorization") == "Bearer sk-test"
    for field in ('name="model"\r\n\r\nwhisper-1', 'name="response_format"\r\n\r\nverbose_json',
                  'name="timestamp_granularities[]"\r\n\r\nword', 'name="language"\r\n\r\nes',
                  'name="prompt"\r\n\r\nLucía, Marta'.encode().decode("latin-1"), "FLAC"):
        assert field in body
    assert lang == "es" and segs[0].text.strip() == "Hola."


def test_groq_translates_with_its_translation_model(monkeypatch):
    client = online.Client("groq", "gsk-test")
    sent = capture(monkeypatch, client, {"segments": [{"start": 0, "end": 2, "text": "Hello."}]})
    client.transcribe(online.Request(b"FLAC", 2.0, None, "", "translate"))
    assert sent[0].full_url == "https://api.groq.com/openai/v1/audio/translations"
    assert 'name="model"\r\n\r\nwhisper-large-v3\r\n' in sent[0].data.decode("latin-1")


def test_gemini_request_sends_audio_and_asks_for_timed_lines(monkeypatch):
    client = online.Client("gemini", "AIza-test")
    answer = {"candidates": [{"content": {"parts": [{"text": json.dumps(
        {"language": "fr", "segments": [{"start": 0.2, "end": 1.8, "text": "Bonjour."}]})}]}}]}
    sent = capture(monkeypatch, client, answer)
    segs, lang = client.transcribe(online.Request(b"FLAC", 2.0, None, "", "transcribe"))
    req = sent[0]
    body = json.loads(req.data)
    assert req.full_url.endswith("/models/gemini-flash-latest:streamGenerateContent?alt=sse")
    assert req.get_header("X-goog-api-key") == "AIza-test"
    assert body["contents"][0]["parts"][0]["inline_data"]["mime_type"] == "audio/flac"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert lang == "fr" and segs[0].text.strip() == "Bonjour."


@pytest.mark.parametrize("saved", ["Gemini 3.8 Flash", "gemini 3.8 flash", "models/gemini-3.8-flash",
                                   "  gemini-3.8-flash "])
def test_gemini_is_asked_for_the_model_by_its_id_not_its_shown_name(monkeypatch, saved):
    """The reported bug: the name shown in the list ("Gemini 2.5 Flash") was saved and put in the
    address, which can't hold spaces, so every Gemini transcription failed before it was sent."""
    client = online.Client("gemini", "AIza-test", saved)
    sent = capture(monkeypatch, client, {"candidates": [{"content": {"parts": [{"text": '{"segments": []}'}]}}]})
    client.transcribe(online.Request(b"FLAC", 2.0, None, "", "transcribe"))
    assert sent[0].full_url.endswith("/v1beta/models/gemini-3.8-flash:streamGenerateContent?alt=sse")


def test_every_service_maps_its_shown_names_to_ids():
    for service, (_name, models, default, _address) in online.SERVICES.items():
        assert online.model_id(service, "") == default
        for model, text in models:
            assert online.model_id(service, text) == model
            assert online.model_id(service, text.split(" · ")[0]) == model
            assert online.model_id(service, model) == model
            assert online.engine_key(service, text) == f"online:{service}/{model}"
    assert online.model_id("gemini", "Gemini 4 Pro Preview") == "gemini-4-pro-preview"   # typed in
    assert online.model_id("gemini", "gemini-3.8-flash-lite") == "gemini-3.8-flash-lite"


def test_a_shown_name_saved_by_an_earlier_version_is_repaired(tmp_path):
    from transcriptor.config import AppConfig
    cfg = AppConfig(online_models={"gemini": "Gemini 3.8 Flash", "groq": "whisper-large-v3"})
    cfg._validate()
    assert cfg.online_models == {"gemini": "gemini-3.8-flash", "groq": "whisper-large-v3"}
    for retired in ("gemini-2.5-flash", "Gemini 2.5 Flash", "Gemini 2.5 Pro · more accurate, slower"):
        assert online.model_id("gemini", retired) == "gemini-flash-latest"   # shut down by Google


GEMINI_MODELS = {"models": [
    {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent", "countTokens"]},
    {"name": "models/gemini-3.5-flash", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-3.9-flash-preview", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-3.8-flash-tts", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-3.8-flash-lite", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-3.6-pro", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemma-3-27b-it", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-embedding-001", "supportedGenerationMethods": ["embedContent"]}]}


def test_the_models_a_gemini_key_can_use_are_listed_best_first(monkeypatch):
    client = online.Client("gemini", "AIza-test")
    sent = capture(monkeypatch, client, GEMINI_MODELS)
    names = client.models()
    assert names[0] == "gemini-3.8-flash"
    assert set(names) == {"gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.9-flash-preview",
                          "gemini-3.8-flash-lite", "gemini-3.6-pro"}            # no speech output, Gemma, embeddings
    assert sent[0].get_header("X-goog-api-key") == "AIza-test" and "pageSize=1000" in sent[0].full_url


def test_a_retired_gemini_model_is_replaced_by_a_current_one(monkeypatch):
    """The reported problem: Google shut down Gemini 2.5 on 1 December 2026, so every request for
    it failed with 404 "doesn't offer that model", whichever model was picked in Settings."""
    from urllib.error import HTTPError
    client = online.Client("gemini", "AIza-test", "gemini-3.1-flash")       # gone, and not in RETIRED
    sent = []
    answer = {"candidates": [{"content": {"parts": [{"text": '{"segments": [{"start": 0, "end": 1, "text": "Hi."}]}'}]}}]}

    def fake_open(req, timeout=600):
        sent.append(req.full_url)
        if "/models?" in req.full_url:
            return Response(json.dumps(GEMINI_MODELS).encode())
        if "gemini-3.1-flash:" in req.full_url:
            raise HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(
                b'{"error": {"code": 404, "message": "models/gemini-3.1-flash is not found for API version v1beta"}}'))
        return Response(json.dumps(answer).encode())
    monkeypatch.setattr(client, "_open", fake_open)
    segs, _ = client.transcribe(online.Request(b"FLAC", 2.0, None, "", "transcribe"))
    assert segs[0].text.strip() == "Hi." and client.model == "gemini-3.8-flash"
    assert client.replaced == ("gemini-3.1-flash", "gemini-3.8-flash")
    assert sent[-1].endswith("/models/gemini-3.8-flash:streamGenerateContent?alt=sse")


def test_pick_model_keeps_the_kind_that_was_chosen():
    names = ["gemini-3.8-flash", "gemini-3.8-flash-lite", "gemini-3.6-pro", "gemini-3.9-pro-preview"]
    assert online.pick_model(names, "gemini-2.5-pro") == "gemini-3.6-pro"          # stable before preview
    assert online.pick_model(names, "gemini-2.0-flash-lite") == "gemini-3.8-flash-lite"
    assert online.pick_model(names + ["gemini-flash-latest"], "gemini-2.5-flash") == "gemini-flash-latest"
    assert online.pick_model(["gemma-3", "gemini-3.8-flash-tts"]) is None


@pytest.mark.parametrize("code, body, kind, words", [
    (429, '{"error": {"message": "Quota exceeded. Check your plan and billing details.", '
          '"status": "RESOURCE_EXHAUSTED"}}', "limit", "limit"),
    (429, '{"error": {"code": "insufficient_quota", "message": "You exceeded your current quota"}}', "credit",
     "no credit"),
    (400, '{"error": {"message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}',
     "key", "API key"),
    (400, '{"error": {"message": "User location is not supported for the API use.", '
          '"status": "FAILED_PRECONDITION"}}', "other", "country"),
    (403, '{"error": {"message": "Generative Language API has not been used in project 1 before or it is '
          'disabled.", "status": "PERMISSION_DENIED"}}', "key", "refused"),
    (404, '{"error": {"message": "models/x is not found"}}', "model", "Find models"),
])
def test_gemini_errors_say_what_happened_and_quote_google(code, body, kind, words):
    from urllib.error import HTTPError
    err = online._problem("gemini", HTTPError("u", code, "x", {}, io.BytesIO(body.encode())))
    assert err.kind == kind and words in str(err)
    assert json.loads(body)["error"]["message"][:30] in str(err)       # Google's own words are shown


def test_a_missing_key_is_explained():
    with pytest.raises(online.OnlineError) as e:
        online.Client("openai", "")
    assert e.value.kind == "key" and "Settings" in str(e.value)


@pytest.mark.parametrize("code,body,kind", [
    (401, "", "key"),
    (429, '{"error": {"code": "insufficient_quota"}}', "credit"),
    (429, '{"error": {"message": "Rate limit"}}', "limit"),
    (503, "", "server"),
])
def test_service_errors_become_plain_messages(code, body, kind):
    exc = HTTPError("https://x", code, "x", {}, io.BytesIO(body.encode()))
    err = online._problem("openai", exc)
    assert err.kind == kind and "OpenAI" in str(err)


def test_connection_problems_are_tried_again(quiet_audio):
    flaky = FakeClient(fail={1: online.OnlineError("down", "network")})
    eng = online.OnlineEngine("openai", "k", client=flaky, sleep=lambda s: None)
    segs, info = eng.transcribe(core.Path("x.mp3"), None, False)
    assert [s.text.strip() for s in segs] == ["Hola a todos.", "Empezamos ya."] and len(flaky.parts) == 2


# --------------------------------------------------------------------------- #
# In a batch
# --------------------------------------------------------------------------- #
def test_a_batch_transcribed_online(media_dir, quiet_audio):
    client = FakeClient()
    events = run(core.Settings(online="openai"), [media_dir / "a.mp3"],
                 lambda s, m: online.OnlineEngine(s, "k", m, client=client))
    out = core.output_path(media_dir / "a.mp3", None, "txt")
    assert "Hola a todos. Empezamos ya." in out.read_text(encoding="utf-8")
    assert ("device", {"device": "online/openai/whisper-1", "note": ""}) in events
    assert next(d for k, d in events if k == "info")["language"] == "es"
    assert "loading" not in [k for k, _ in events]                 # no model to load
    review = core.load_review(media_dir / "a.mp3", [out])
    assert review is None or review.meta.get("model", "").startswith("online:")


def test_each_file_can_use_its_own_engine(media_dir, quiet_audio, fake_engine):
    client, local = FakeClient(), fake_engine()
    a, b = media_dir / "a.mp3", media_dir / "b.wav"
    run(core.Settings(online="openai", engines={b: "local"}), [a, b],
        lambda s, m: online.OnlineEngine(s, "k", m, client=client), local)
    assert local.seen == ["b.wav"] and len(client.parts) == 1        # a went online, b stayed here


def test_failure_keeps_the_progress_and_offers_this_computer(media_dir, monkeypatch):
    audio = np.zeros(RATE * 1300, dtype=np.float32)                  # long: three parts
    monkeypatch.setattr(core, "decode_audio", lambda media, sampling_rate=RATE, report=None, stopped=None: audio)
    client = FakeClient(fail={2: online.OnlineError("Your OpenAI account has no credit left.", "credit")})
    media = media_dir / "a.mp3"
    events = run(core.Settings(online="openai"), [media, media_dir / "b.wav"],
                 lambda s, m: online.OnlineEngine(s, "k", m, client=client))
    kinds = [k for k, _ in events]
    failed = next(d for k, d in events if k == "online_failed")
    assert failed["reason"] == "credit" and failed["service"] == "openai" and failed["media"] == media
    partial = next(d for k, d in events if k == "file_partial")
    assert partial["count"] == 2 and core.load_resume(media).at == partial["resume_at"]
    assert "file_error" not in kinds and kinds[-1] == "done" and events[-1][1]["stopped"]
    assert [d["media"].name for k, d in events if k == "file_start"] == ["a.mp3"]   # b wasn't tried


def test_an_online_failure_reaches_the_app_without_crashing_it(media_dir, quiet_audio):
    """The reported crash: the failure was passed on as emit(..., kind=...), which clashes with
    the first parameter of the app's own emit(kind, **data) and turned a clear message about the
    service into "TypeError: got multiple values for argument 'kind'"."""
    from transcriptor.gui.worker import BatchRunner
    events = []

    def emit(kind, **data):                      # the same shape as BatchRunner._emit
        events.append((kind, data))
    client = FakeClient("gemini", fail={1: online.OnlineError("Google Gemini: the model wasn't found.", "other")})
    core.run_batch(core.Settings(online="gemini"), core.JobQueue([media_dir / "a.mp3"]), emit,
                   threading.Event(), None,
                   make_online=lambda s, m: online.OnlineEngine(s, "k", m, client=client))
    failed = next(d for k, d in events if k == "online_failed")
    assert failed["message"] == "Google Gemini: the model wasn't found." and failed["reason"] == "other"
    assert "file_error" not in [k for k, _ in events]
    import inspect
    assert list(inspect.signature(BatchRunner._emit).parameters)[:2] == ["self", "kind"]


def test_no_key_stops_before_anything_is_sent(media_dir, quiet_audio):
    def no_key(service, model):
        raise online.OnlineError("Add your OpenAI API key in Settings › Transcription.", "key")
    events = run(core.Settings(online="openai"), [media_dir / "a.mp3"], no_key)
    assert [k for k, _ in events] == ["online_failed", "done"]


def test_online_keys_round_trip():
    assert online.parse_key(online.engine_key("groq")) == ("groq", "whisper-large-v3-turbo")
    assert online.parse_key("turbo") is None and online.label("gemini") == "Online · Google Gemini"


def test_command_line_transcribes_online(media_dir, quiet_audio, monkeypatch, capsys):
    from transcriptor import cli
    client = FakeClient()
    monkeypatch.setattr(online, "engine_for", lambda s, m="", key=None: online.OnlineEngine(s, "k", m, client=client))
    assert cli.main([str(media_dir / "a.mp3"), "--online", "openai", "-q"]) == 0
    printed = capsys.readouterr().out
    assert "Transcribing online with OpenAI (whisper-1)" in printed
    assert "Hola a todos." in core.output_path(media_dir / "a.mp3", None, "txt").read_text(encoding="utf-8")


def test_the_key_can_come_from_the_environment(monkeypatch):
    from transcriptor import keys
    monkeypatch.setattr(keys, "get", lambda service: "")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-env")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert online.key_for("groq") == "gsk-env" and online.key_for("openai") == ""
