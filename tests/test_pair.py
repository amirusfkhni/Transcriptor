"""1.15: two models for one transcript."""

import threading
from types import SimpleNamespace

import numpy as np
import pytest

from transcriptor import core, editing, pair, telegram
from transcriptor.config import AppConfig


def said(text, start=0.0, sure=0.9, line=0):
    return [SimpleNamespace(start=start + i, end=start + i + 0.8, word=" " + t, probability=sure, line=line)
            for i, t in enumerate(text.split())]


def runs(a, b):
    return [(" ".join(w.word.strip() for w in x), " ".join(w.word.strip() for w in y), same)
            for x, y, same in pair.align(said(a), said(b))]


def test_the_same_words_are_found_however_they_are_written():
    assert all(same for *_, same in runs("Hello, there Ana.", "hello there ana"))
    assert all(same for *_, same in runs("می‌شود کتاب", "ميشود كتاب"))
    assert runs("an ice cream now", "an icecream now")[1] == ("ice cream", "icecream", True)
    assert runs("one two four", "one two three four")[2] == ("", "three", False)
    assert runs("the cat sat", "the hat sat")[1] == ("cat", "hat", False)
    assert runs("", "only here") == [("", "only here", False)]
    assert pair.align([], []) == []


def test_the_better_model_spells_and_whisper_ends_the_sentence():
    words, n = pair.combine(said("او می رود."), said("او می‌رود"), "telegram")
    assert "".join(w.word for w in words) == " او می‌رود." and n == 0
    assert pair.plain("கி") != pair.plain("கு") and pair.plain("कि।") == pair.plain("कि")
    assert pair.combine(said("कि।"), said("कि"), "telegram")[0][0].word == " कि।"


def test_words_far_apart_are_not_the_same():
    found = pair.align(said("yes"), said("yes", start=30))
    assert len(found) == 1 and not found[0][2]


def test_agreement_is_sure_and_differences_keep_both():
    words, n = pair.combine(said("Take the rat now."), said("take the red now"))
    assert "".join(w.word for w in words) == " Take the rat now." and n == 1
    assert [w.probability for w in words] == [pair.AGREED, pair.AGREED, pair.DOUBTED, pair.AGREED]
    assert [w.other for w in words] == [None, None, (1, "red"), None]
    words, _ = pair.combine(said("Rat, now."), said("red now"), "telegram")
    assert "".join(w.word for w in words) == " Red, now." and words[0].other == (1, "Rat,")


def test_words_only_one_model_heard_can_be_seen():
    for lead, first, second in (("whisper", "one two", "one more two"), ("telegram", "one more two", "one two")):
        words, n = pair.combine(said(first), said(second), lead)
        assert "".join(w.word for w in words) == " one two" and n == 1
        assert [w.other for w in words] == [(1, "one more"), None] and words[0].probability == pair.DOUBTED
    words, _ = pair.combine(said("one") + said("two", 7), said("one here a whole lot is missing two"))
    assert "".join(w.word for w in words) == " one here a whole lot is missing two"
    assert [w.word for w in pair.combine([], said("all of it here"))[0]] == [" all", " of", " it", " here"]


def test_the_better_model_of_a_language_leads():
    assert pair.leader("turbo", "en") == pair.leader("large", "de") == pair.leader("small", "en") == "whisper"
    assert pair.leader("ja-kotoba", "ja") == pair.leader("turbo", "it") == "whisper"
    assert pair.leader("turbo", "fa") == pair.leader("small", "de") == pair.leader("base", "en") == "telegram"


class Whisper:
    device, on_gpu, gpu_note, loaded_model, damage = "cpu/int8", False, "", "turbo", {}
    lines = [(0.0, 3.0, "We saw the rat."), (3.5, 6.0, "It ran."), (100.0, 103.0, "Then home we")]
    language = "en"

    def __init__(self):
        self.last_audio, self.stopped, self.loads = None, None, []

    def load(self, name, **options):
        self.loads.append(name)

    def unload(self):
        self.loads.clear()

    def transcribe(self, media, language, vad, start=0.0, **options):
        assert options["words"]
        self.last_audio = np.ones(120 * 16000, dtype=np.float32)
        return (SimpleNamespace(start=a, end=b, text=" " + t, no_speech_prob=0, avg_logprob=0, words=said(t, a))
                for a, b, t in self.lines if a >= start), SimpleNamespace(language=self.language, duration=120.0,
                                                                         language_probability=1.0)


class Telegram:
    lines = [(0.0, "we saw the red"), (3.5, "it ran"), (100.0, "then home we went")]

    def __init__(self, *_a, **_k):
        self.fetched, self.closed = [], False

    def fetch(self, language):
        self.fetched.append(language)

    def close(self):
        self.closed = True

    def transcribe(self, audio, language=None, **_k):
        begin = 120 - len(audio) / 16000
        return (telegram.Segment(0, 1, t, [telegram.Word(w.start - begin, w.end - begin, w.word) for w in said(t, a)])
                for a, t in self.lines if a >= begin), None


@pytest.fixture
def two(monkeypatch):
    monkeypatch.setattr(telegram, "Model", Telegram)
    engine = pair.Pair(Whisper())
    engine.load("turbo", language=None, models_dir=None, threads=2)
    return engine


def test_lines_stay_whispers(two):
    segments, info = two.transcribe("x.mp3", None, False)
    lines = list(segments)
    assert [s.text.strip() for s in lines] == ["We saw the rat.", "It ran.", "Then home we"]
    assert two.differences == 2 and lines[2].words[-1].other == (1, "we went") and lines[0].words[-1].other == (1, "red")
    assert two.second.fetched == [None, "en"] and two.device == "cpu/int8"
    assert [s.text.strip() for s in two.transcribe("x.mp3", "en", False, start=50.0)[0]] == ["Then home we"]
    two.stopped = 1
    assert two.engine.stopped == 1
    second = two.second
    two.unload()
    assert second.closed and two.engine.loads == []


def test_a_language_telegram_does_not_know_is_left_to_whisper(two):
    two.engine.language = "cy"
    assert [s.text for s in two.transcribe("x.mp3", None, False)[0]][0] == " We saw the rat."


def test_when_two_models_work_together():
    assert core.models_for("turbo", True, "transcribe", "fa") == ("turbo", True)
    assert core.models_for("telegram", True, "transcribe", None) == ("turbo", True)
    assert core.models_for("telegram", False) == ("telegram", False)
    assert core.models_for("turbo", True, "translate", "fa") == ("large", False)
    assert core.models_for("small", True, "transcribe", "cy") == ("small", False)
    assert core.models_for("small", True, "transcribe", "ku") == ("telegram", False)
    assert core.models_for("turbo", True, "transcribe", "ja", special=True) == ("ja-kotoba", True)
    cfg = AppConfig(second_model=True)
    assert cfg.two_models and cfg.to_core().second
    cfg.task = "translate"
    assert not cfg.two_models and not cfg.to_core().second


def test_a_whole_run_keeps_the_other_version(two, tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path / "data"))
    media, events = tmp_path / "talk.mp3", []
    media.write_bytes(b"x")
    settings = core.Settings(second=True, formats=("txt", "json"), keep_review=True, language="en")
    core.run_batch(settings, core.JobQueue([media]), lambda k, **d: events.append((k, d)), threading.Event(), Whisper())
    assert "We saw the rat. It ran." in (tmp_path / "talk.txt").read_text(encoding="utf-8")
    notes = [d["text"] for k, d in events if k == "file_note"]
    assert any("differed in 2 places" in n for n in notes), events
    for back in (core.load_review(media, [tmp_path / "talk.txt"]), core.load_transcript([tmp_path / "talk.json"])):
        assert back.words[0][-1][3:] == (pair.DOUBTED, (1, "red"))


def test_the_other_version_can_be_chosen_and_taken_back():
    words = [(0, 1, " Take", 0.99), (1, 2, " the", 0.99), (2, 3, " rat", 0.3, (2, "red one")), (3, 4, " trap", 0.3), (4, 5, " now.", 0.9)]
    text = "Take the rat trap now."
    assert editing.second_hearing(text, words, 1) is None
    assert editing.second_hearing(text, words, 14) == (9, 17, "red one")
    line, new = editing.use_second(text, words, 14)
    assert line == "Take the red one now." and new[2] == (2.0, 3.0, " red", 1.0, (2, "rat trap"))
    assert editing.unsure_words(new) == [] and len(new) == 5
    line, again = editing.use_second(line, new, 10)
    assert line == text and [w[2] for w in again] == [w[2] for w in words]
    assert editing.use_second(text, words, 0) is None


def test_checking_in_the_window():
    from transcriptor.gui.review import ReviewModel
    words = [[(0, 1, " Hello", 0.9), (1, 2, " wold", 0.3, (1, "world"))], [(3, 4, " Good", 0.99)], [(5, 6, " by", 0.2)]]
    model = ReviewModel(core.Transcript([(0, 2, "Hello wold"), (3, 4, "Good"), (5, 6, "by")], words, {}, []))
    assert model.next_unsure(-1, -1) == (0, 6) and model.next_unsure(0, 6) == (2, 0) and model.next_unsure(2, 0) is None
    assert model.use_second(0, 7) and model.rows[0]["text"] == "Hello world"
    assert model.next_unsure(-1, -1) == (2, 0) and model.can_undo and model.undo()
    assert model.rows[0]["text"] == "Hello wold" and not model.use_second(1, 0)


def test_the_settings_explain_it(window):
    panel = window.settings_panel
    panel.second.setChecked(True)
    panel._emit()
    assert window.cfg.two_models and "check" in panel.summary_parts[0] and "both listen" in panel.second_desc.text()
    for language, words in (("cy", "doesn't know Welsh"), ("ku", "Only Telegram")):
        window.cfg.language = language
        panel.load(window.cfg)
        assert words in panel.second_desc.text() and not window.cfg.two_models
