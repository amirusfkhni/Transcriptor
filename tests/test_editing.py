"""Correcting a finished transcript: speakers, uncertain words, replace, fillers, split and join,
times, moments, audio clips and the subtitle check."""

import json
import wave

import numpy as np
import pytest

from test_review import LINES, WORDS, finished, open_review, pump  # noqa: F401  (fixtures)
from transcriptor import core, editing


# --------------------------------------------------------------------------- #
# Without the interface
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text, lang, expected, n", [
    ("Um, so I think, uh, we should go.", "en", "So I think, we should go.", 2),
    ("Well, I like it.", "en", "Well, I like it.", 0),                  # real words stay
    ("Euh je pense que, euh, oui.", "fr", "Je pense que, oui.", 2),
    ("Ähm, das ist gut.", "de", "Das ist gut.", 1),
    ("Umbrella and hummus.", "en", "Umbrella and hummus.", 0),          # only whole words
])
def test_filler_words_go_and_the_sentence_still_reads(text, lang, expected, n):
    assert editing.remove_fillers(text, lang) == (expected, n)


def test_replace_whole_words_and_case():
    assert editing.replace("Tom met tom at Tomorrow", "tom", "Ann") == ("Ann met Ann at Annorrow", 3)
    assert editing.replace("Tom met tom at Tomorrow", "tom", "Ann", whole_words=True) == ("Ann met Ann at Tomorrow", 2)
    assert editing.replace("Tom met tom", "tom", "Ann", match_case=True) == ("Tom met Ann", 1)


def test_word_timings_survive_a_correction_when_they_still_match():
    words = [(0.0, 0.5, " Um,", 0.9), (0.5, 1.0, " hello", 0.95), (1.0, 1.5, " there.", 0.3)]
    assert editing.realign("Hello there.", words) == [(0.5, 1.0, " Hello", 0.95), words[2]]
    assert editing.realign("hello friend.", words) is None              # a changed word: shared by length
    assert editing.unsure_words(words) == [2]


def test_probabilities_are_kept_in_the_review_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(tmp_path / "data"))
    media = tmp_path / "talk.wav"
    media.write_bytes(b"x")
    txt = tmp_path / "talk.txt"
    txt.write_text("Hello there.\n")
    core.write_review(media, [(0.0, 1.0, "Hello there.")], [[(0.0, 0.5, " Hello", 0.98), (0.5, 1.0, " there.", 0.2)]],
                      None, {"file": "talk.wav"}, [txt])
    found = core.load_review(media, [txt])
    assert found.words[0][1] == (0.5, 1.0, " there.", 0.2)


def test_named_speakers_appear_in_every_format():
    segs = [(0.0, 2.0, "Hi."), (2.0, 4.0, "Hello.")]
    meta = {"speaker_names": {"1": "Ana", "2": "Ben"}}
    assert core.render(segs, "txt", meta, speakers=[1, 2]).startswith("Ana: Hi.")
    assert "<v Ben>" in core.render(segs, "vtt", meta, speakers=[1, 2])
    doc = json.loads(core.render(segs, "json", meta, speakers=[1, 2]))
    assert doc["segments"][1]["speaker"] == "Ben" and doc["segments"][1]["speaker_id"] == 2
    back = core._transcript_from_json(doc)
    assert back.speakers == [1, 2] and core.speaker_names(back.meta) == {"1": "Ana", "2": "Ben"}


def test_the_subtitle_check_finds_what_is_hard_to_read():
    fast = [(0.0, 1.0, "This sentence is far too long to read in a single second on screen.")]
    issues = editing.check_subtitles(fast)
    assert {k for _s, _e, k, _t in issues} >= {"fast"}
    calm = [(0.0, 3.0, "A calm line."), (3.5, 6.5, "And another one.")]
    assert editing.check_subtitles(calm) == []


@pytest.mark.parametrize("ext", [".wav", ".m4a", ".mp3"])
def test_a_line_can_be_saved_as_audio(tmp_path, ext):
    import av
    rate = 44100
    t = np.arange(rate * 6) / rate
    x = (0.3 * np.sin(2 * np.pi * 440 * t) * 32767).astype("<i2")
    src = tmp_path / "talk.wav"
    with wave.open(str(src), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.stack([x, x], 1).tobytes())
    out = editing.export_clip(src, 1.0, 3.5, tmp_path / f"clip{ext}")
    with av.open(str(out)) as c:
        a = c.streams.audio[0]
        assert a.rate == rate and a.channels == 2
        assert float(c.duration / 1e6) == pytest.approx(2.5, abs=0.1)


# --------------------------------------------------------------------------- #
# In the app
# --------------------------------------------------------------------------- #
def test_split_join_retime_and_undo(window, finished):  # noqa: F811
    review = open_review(window, *finished)
    m = review.model
    text = m.rows[0]["text"]                                  # "Hello there, friend."
    review._split(0, text.index("friend"))
    assert [r["text"] for r in m.rows[:2]] == ["Hello there,", "friend."]
    assert m.rows[1]["start"] == pytest.approx(1.2) and m.rows[0]["end"] == pytest.approx(1.2)
    assert m.rows[1]["words"] == [WORDS[0][2]]                # word timings follow the split
    assert m.dirty and not review.save_bar.isHidden() or review.save_bar.isVisibleTo(review)
    review._merge(0)
    assert m.rows[0]["text"] == "Hello there, friend." and len(m.rows) == 3
    review._times(2, start=5.5)
    assert m.rows[2]["start"] == 5.5
    review._times(2, start=1.0)                               # would go before the line above: refused
    assert m.rows[2]["start"] == 5.5
    review.undo()
    review.undo()
    review.undo()
    assert [r["text"] for r in m.rows] == [t for _s, _e, t in LINES] and m.rows[2]["start"] == 6.0
    review.redo()
    assert m.rows[0]["text"] == "Hello there,"


def test_replace_and_fillers_then_save_every_format(window, finished, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QMessageBox
    media, outs = finished
    review = open_review(window, media, outs)
    window.open_replace()
    window.find_edit.setText("tset")
    window.replace_edit.setText("test")
    window._replace_all()
    assert review.model.rows[1]["text"] == "This is a test."
    review.model._set_text(0, "Um, hello there, friend.")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    review.remove_fillers()
    assert review.model.rows[0]["text"] == "Hello there, friend."
    assert review.save()
    assert "This is a test." in outs[0].read_text(encoding="utf-8")
    again = core.load_review(media, outs)
    assert again.words[0] is not None                         # timings kept through the corrections


def test_name_speakers_and_change_who_said_a_line(window, media_dir, monkeypatch):
    from test_review import tone
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(media_dir / "data"))
    media = tone(media_dir / "talk.wav")
    srt = core.output_path(media, None, "srt")
    srt.write_text(core.render(LINES, "srt", speakers=[1, 2, 1]), encoding="utf-8")
    core.write_review(media, LINES, WORDS, [1, 2, 1], {"file": media.name, "language": "en"}, [srt])
    review = open_review(window, media, [srt])
    review.model.rename_speaker(1, "Ana")
    review._set_speaker(2, 2)
    assert review.model.turn(0) == "Ana" and review.model.rows[2]["who"] == 2
    assert review.save()
    text = srt.read_text(encoding="utf-8")
    assert "Ana: Hello" in text and "Speaker 2" in text


def test_moments_are_marked_listed_and_kept(window, finished, monkeypatch):  # noqa: F811
    from transcriptor.gui.marks import MarkDialog
    media, outs = finished
    review = open_review(window, media, outs)
    monkeypatch.setattr(MarkDialog, "exec", lambda self: self.note.setText("Check this name") or 1)
    review.mark_moment(3.0)
    assert review.model.moments == [{"at": 3.0, "note": "Check this name"}]
    assert review.model.moments_in(1) and review.slider.marks == [3000]
    assert review.save()
    assert core.load_review(media, outs).meta["moments"] == [{"at": 3.0, "note": "Check this name"}]


def test_uncertain_words_are_found_for_underlining(window, media_dir, monkeypatch):
    from test_review import tone
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(media_dir / "data"))
    media = tone(media_dir / "talk.wav")
    txt = core.output_path(media, None, "txt")
    txt.write_text("x", encoding="utf-8")
    words = [[(0.0, 0.6, " Hello", 0.99), (0.6, 1.2, " there,", 0.31), (1.2, 2.0, " friend.", 0.9)]]
    core.write_review(media, LINES[:1], words, None, {"file": media.name}, [txt])
    review = open_review(window, media, [txt])
    assert review.model.unsure(0) == [(6, 12)]
    review._toggle_unsure()
    assert window.cfg.highlight_unsure is False


def test_an_error_pops_up_ready_to_report(window, monkeypatch):
    opened = []
    monkeypatch.setattr("transcriptor.gui.main_window.ReportDialog",
                        lambda *a, **k: type("D", (), {"exec": lambda self: opened.append(a)})())
    window.on_event("file_error", {"media": window.cfg and __import__("pathlib").Path("a.mp3"), "name": "a.mp3",
                                   "message": "Unable to allocate 1.59 GiB", "details": "Traceback: MemoryError"})
    popup = window._popup
    assert popup.isVisible() and "a.mp3" in popup.text.text()
    window.problem("Second thing", "more details")
    assert popup.title.text() == "2 things went wrong"                       # one window, not two
    popup.report_btn.click()
    message, details = opened[0][0], opened[0][1]
    assert "a.mp3" in message and "Second thing" in message
    assert "MemoryError" in details and "more details" in details
    assert not popup.isVisible()
