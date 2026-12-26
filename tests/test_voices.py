"""Remembered voices: what is kept, whose voice it is, and that nothing is kept or claimed too easily."""

import json
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from transcriptor import cli, core, report, speakers, voices

ANA, BEN, EVA = [1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0]
SEGS = [(0.0, 12.0, "Hello, thanks for coming."), (12.2, 24.0, "Thanks for having me."), (24.5, 26.0, "Shall we start?")]
TURNS = [(0.0, 12.1, 7), (12.1, 24.3, 3), (24.3, 26.1, 7)]


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path / "data"))
    return tmp_path / "data"


def like(*parts):
    """A voice made of others: like((ANA, .9), (BEN, .1))."""
    v = np.sum([np.array(p) * w for p, w in parts], axis=0)
    return list(v / np.linalg.norm(v))


# -- what is kept --------------------------------------------------------------- #
def test_people_are_kept_renamed_and_forgotten(data):
    assert voices.people() == []
    ana = voices.remember(" Ana  Ruiz ", ANA)
    voices.remember("Ben", BEN)
    assert [p.name for p in voices.people()] == ["Ana Ruiz", "Ben"]
    voices.remember("ana ruiz", like((ANA, .9), (EVA, .3)))                  # another recording of the same person
    assert [len(p.prints) for p in voices.people()] == [2, 1]
    assert not voices.rename(ana.id, "ben") and not voices.rename(ana.id, " ")
    assert voices.rename(ana.id, "Ana") and voices.find("ANA").id == ana.id
    voices.forget(ana.id)
    assert [p.name for p in voices.people()] == ["Ben"]
    voices.forget_all()
    assert voices.people() == [] and not voices.path().parent.exists()       # nothing left behind


def test_a_voiceprint_takes_only_what_fits(data):
    voices.remember("Ana", ANA)
    voices.remember("Ana", ANA)                                              # the same recording again
    assert len(voices.find("Ana").prints) == 1
    with pytest.raises(voices.VoiceError, match="doesn't sound like"):
        voices.remember("Ana", BEN)
    for i in range(8):
        voices.remember("Ana", like((ANA, 1), (BEN, .4 * (i % 3 - 1)), (EVA, .4 * (i // 3 - 1))))
    assert len(voices.find("Ana").prints) == voices.KEEP
    voices.forget_all()
    with pytest.raises(voices.VoiceError):                                   # forgotten meanwhile: stays forgotten
        voices.remember("Ana", ANA, new=False)
    assert voices.people() == []


def test_a_damaged_file_costs_only_what_is_damaged(data):
    voices.remember("Ana", ANA)
    voices.remember("Ben", BEN)
    doc = json.loads(voices.path().read_text(encoding="utf-8"))
    doc["people"] += [None, {"name": 3}, {"name": "Eva", "prints": [["x"], [], [float("nan"), 1], EVA]}, {"name": "Tom", "prints": 5}]
    voices.path().write_text(json.dumps(doc), encoding="utf-8")
    assert {p.name: len(p.prints) for p in voices.people()} == {"Ana": 1, "Ben": 1, "Eva": 1, "Tom": 0}
    for junk in ("", "{", "[1]", '{"people": 4}', "\x00\x00"):
        voices.path().write_text(junk, encoding="utf-8")
        assert voices.people() == []
    voices.path().write_bytes(b"\xff\xfe\x00")
    assert voices.people() == []
    voices.remember("Ana", ANA)                                              # and it works again
    assert [p.name for p in voices.people()] == ["Ana"]


def test_a_file_that_cannot_be_read_is_never_replaced(data, monkeypatch):
    voices.remember("Ana", ANA)
    kept = voices.path().read_bytes()
    monkeypatch.setattr(type(voices.path()), "read_text", lambda *a, **k: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(OSError):
        voices.remember("Ben", BEN)
    assert voices.path().read_bytes() == kept


def test_another_voice_model_drops_the_voiceprints_but_not_the_names(data, monkeypatch):
    voices.remember("Ana", ANA)
    monkeypatch.setattr(voices, "MODEL", "another")
    assert [(p.name, p.prints) for p in voices.people()] == [("Ana", [])]
    assert json.loads(voices.path().read_text(encoding="utf-8"))["people"][0]["prints"] == []   # gone from the disk too
    voices.remember("Ana", BEN)
    assert voices.find("Ana").prints == [BEN]


# -- whose voice it is ---------------------------------------------------------- #
def test_a_name_is_only_given_when_it_is_clear():
    ana, ben = voices.Person("Ana", [ANA]), voices.Person("Ben", [BEN])
    far = like((ANA, voices.ALIKE - .02), (EVA, 1 - (voices.ALIKE - .02) ** 2))
    assert voices.match({1: ANA, 2: BEN}, [ana, ben]) == {1: "Ana", 2: "Ben"}
    assert voices.match({1: EVA}, [ana, ben]) == {}                          # nobody we know
    assert voices.alike(like((ANA, .5), (EVA, .9)), ana) < voices.ALIKE
    assert voices.match({1: like((ANA, .5), (EVA, .9))}, [ana, ben]) == {}   # not alike enough
    assert voices.match({1: like((ANA, 1), (BEN, .97))}, [ana, ben]) == {}   # it could be either
    assert voices.match({1: like((ANA, 1), (BEN, .97))}, [ana]) == {1: "Ana"}
    assert voices.match({1: ANA}, [voices.Person("Ana", [])]) == {}
    assert far


def test_two_speakers_never_get_the_same_name():
    ana = voices.Person("Ana", [ANA])
    assert voices.match({1: like((ANA, .9), (EVA, .3)), 2: ANA, 3: like((ANA, .9), (BEN, .2))}, [ana]) == {2: "Ana"}


def test_only_speech_nobody_talks_over_is_used():
    turns = [(0, 10, 1), (8, 12, 2), (20, 30, 1), (22, 23, 2)]
    assert voices.alone(turns, 1) == [(0, 8), (23, 30)]
    assert voices.alone(turns, 2) == [(10, 12)]


def test_too_little_speech_makes_no_voiceprint(monkeypatch):
    seen = []
    monkeypatch.setattr(voices, "_embed", lambda ws, cancel=None: [seen.append(len(w)) or ANA for w in ws])
    audio = np.zeros(200 * voices.RATE, dtype=np.float32)
    assert voices.voiceprint(audio, [(0, 4), (5, 5.5), (6, 6.4)]) is None and not seen
    assert voices.voiceprint(audio, [(0, 12), (20, 32)], need=30) is None
    assert voices.voiceprint(audio, [(0, 150)]) == ANA and sum(seen) == voices.LONGEST * voices.RATE


# -- in a transcription --------------------------------------------------------- #
@pytest.fixture
def heard(data, monkeypatch):
    """Transcribing hears Ana (voice 7) and Ben (voice 3)."""
    monkeypatch.setattr(speakers, "available", lambda: True)
    monkeypatch.setattr(speakers, "models_ready", lambda: True)
    for name in ("diarize", "diarize_apart"):
        monkeypatch.setattr(speakers, name, lambda audio, n, progress=None, cancel=None: TURNS, raising=False)
    monkeypatch.setattr(core, "decode_audio", lambda m, **k: np.zeros(30 * voices.RATE, dtype=np.float32))
    monkeypatch.setattr(voices, "voiceprint", lambda audio, spans, need=0, cancel=None:
                        ANA if any(s < 1 for s, _ in spans) else BEN)


def transcribe(media, engine, **settings):
    notes = []
    core.run_batch(core.Settings(speakers=0, keep_review=True, **settings), core.JobQueue([media]),
                   lambda k, **d: notes.append(d["text"]) if k == "file_note" else None, threading.Event(), engine)
    return notes


def test_a_remembered_voice_is_suggested_in_every_file(media_dir, heard, fake_engine):
    voices.remember("Ana", ANA)
    engine = fake_engine(segments=[(s, e, " " + t) for s, e, t in SEGS], duration=26.0)
    media = media_dir / "a.mp3"
    notes = transcribe(media, engine, voices=True, formats=("txt", "docx", "json"))
    assert notes == ["2 speakers found. 1 recognised by voice: please check."]         # no name: this can be logged
    text = core.output_path(media, None, "txt").read_text(encoding="utf-8")
    assert text.startswith("Ana?: Hello") and "Speaker 2: Thanks" in text              # marked as a suggestion
    from transcriptor import documents
    assert documents.read_docx(core.output_path(media, None, "docx"))[0].startswith("Ana?: Hello")
    raw = core.output_path(media, None, "json").read_text(encoding="utf-8")
    assert "prints" not in raw and "speaker_guesses" in raw
    # turned off: nothing is recognised
    media = media_dir / "b.wav"
    assert transcribe(media, engine) == ["2 speakers found."]
    assert core.output_path(media, None, "txt").read_text(encoding="utf-8").startswith("Speaker 1: Hello")


def test_trouble_with_voices_never_costs_the_transcript(media_dir, heard, fake_engine, monkeypatch):
    voices.remember("Ana", ANA)
    monkeypatch.setattr(voices, "voiceprint", lambda *a, **k: 1 / 0)
    engine = fake_engine(segments=[(s, e, " " + t) for s, e, t in SEGS], duration=26.0)
    assert transcribe(media_dir / "a.mp3", engine, voices=True) == ["2 speakers found."]


def test_the_command_line_asks_for_known_voices(media_dir, monkeypatch):
    seen = []
    monkeypatch.setattr(core, "run_batch", lambda settings, *a, **k: seen.append((settings.speakers, settings.voices)))
    cli.main([str(media_dir / "a.mp3"), "--speakers", "-q"])
    cli.main([str(media_dir / "a.mp3"), "--known-voices", "-q"])
    assert seen == [(0, False), (0, True)]                                   # it needs the speakers told apart


# -- in the window -------------------------------------------------------------- #
@pytest.fixture
def review(window, media_dir, heard, monkeypatch):
    """A transcript of Ana and Ben, open, with the feature on."""
    window.cfg.remember_voices = True
    media = media_dir / "a.mp3"

    def show(meta):
        out = core.output_path(media, None, "txt")
        segs = [(0.0, 30.0, "Hello."), (40.0, 70.0, "Hi."), (80.0, 81.0, "So.")]
        out.write_text(core.render(segs, "txt", meta, None, [1, 2, 1]), encoding="utf-8")
        core.write_review(media, segs, None, [1, 2, 1], meta, [out])
        window.review.open(media, [out])
        return window.review
    return show


def wait_for(check):
    from PySide6.QtWidgets import QApplication
    end = time.time() + 10
    while not check() and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert check()


def name_them(monkeypatch, review, **names):
    from transcriptor.gui import review as module
    monkeypatch.setattr(module, "SpeakersDialog", lambda ids, had, *a, **k: SimpleNamespace(
        play=SimpleNamespace(connect=lambda f: None), exec=lambda: True,
        names=lambda: {w: names.get(f"s{w}", had.get(str(w), "")) for w in ids}))
    review.name_speakers()


def test_a_suggestion_is_confirmed_or_taken_away_in_one_click(review):
    voices.remember("Ana", like((ANA, 1), (EVA, .4)))
    guessed = {"speaker_names": {"1": "Ana", "2": "Ben"}, "speaker_guesses": ["1", "2"]}
    r = review(guessed)
    bar = r.voice_bar
    assert not bar.isHidden() and "Speaker 1 sounds like Ana" in bar.text.text()
    assert r.model.names == {"1": "Ana?", "2": "Ben?"} and r.model.turn(0) == "Ana?"
    bar.yes.click()
    assert r.model.names == {"1": "Ana", "2": "Ben?"} and "Speaker 2 sounds like Ben" in bar.text.text()
    bar.no.click()
    assert r.model.names == {"1": "Ana"} and bar.isHidden() and r.dirty
    wait_for(lambda: not bar._learners)
    assert len(voices.find("Ana").prints) == 2 and voices.find("Ben") is None    # confirmed: better known; Ben: never
    r.undo()
    assert r.model.names == {"1": "Ana", "2": "Ben?"} and not bar.isHidden()     # undone: asked again


def test_naming_offers_to_remember_and_never_does_so_by_itself(review, monkeypatch):
    r = review({})
    name_them(monkeypatch, r, s1="Ana", s2="Ben")
    bar = r.voice_bar
    assert "Remember Ana's voice" in bar.text.text() and voices.people() == [] and not bar._learners
    bar.no.click()
    assert "Remember Ben's voice" in bar.text.text()
    bar.yes.click()
    wait_for(lambda: not bar._learners)
    assert [p.name for p in voices.people()] == ["Ben"] and bar.isHidden()
    name_them(monkeypatch, r, s1="Ben", s2="")                                    # known already: more of the voice
    assert "Use this recording too" in bar.text.text()
    r.cfg.remember_voices = False
    r.close()
    r = review({})
    name_them(monkeypatch, r, s1="Tom")
    assert r.voice_bar.isHidden()                                                 # off: not a word about it


def test_settings_list_the_people_and_ask_when_turned_off(window, data, monkeypatch):
    from PySide6.QtWidgets import QMessageBox, QPushButton

    from transcriptor.gui import voice_widgets
    panel = window.settings_panel
    assert not window.cfg.remember_voices and not panel.voices.isChecked()        # off by default
    window.cfg.speakers = True
    panel.load(window.cfg)
    asked = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: asked.append(box) or 0)
    panel.voices.setChecked(True)
    panel.voices.setChecked(False)
    assert not asked                                                              # nobody remembered: nothing to ask
    voices.remember("Ana", ANA)
    voices.remember("Ben", BEN)
    panel.voices.setChecked(True)
    panel.people.refresh()
    assert window.cfg.remember_voices and not panel.people_row.isHidden() and len(panel.people.people) == 2
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    panel.people.forget(voices.find("Ana"))
    assert [p.name for p in panel.people.people] == ["Ben"]
    monkeypatch.setattr(voice_widgets.QInputDialog, "getText", lambda *a, **k: ("Benedict", True))
    panel.people.rename(voices.find("Ben"))
    assert [p.name for p in voices.people()] == ["Benedict"]
    panel.voices.setChecked(False)                                                # asks; Keep is the safe answer
    assert len(asked) == 1 and voices.people() and not panel.people_row.isHidden()
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda box: next(
        b for b in box.findChildren(QPushButton) if b.text() == "Delete them"))
    panel.voices.setChecked(True)
    panel.voices.setChecked(False)
    assert voices.people() == [] and not voices.path().exists()


def test_reports_never_mention_the_people(data, tmp_path):
    from transcriptor.config import AppConfig
    voices.remember("Ana Ruiz", ANA)
    cfg = AppConfig(remember_voices=True)
    assert "Ana" not in report.as_text(report.build("x", "y", cfg, tmp_path))
    assert "Ana" not in json.dumps(cfg.__dict__) and cfg.to_core().voices
