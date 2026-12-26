"""Hiding names in a copy, pauses written into verbatim transcripts, and labelled highlights with
their quotes: the logic and the windows."""

import csv
import io
import json
import re
import time

import pytest

from test_review import LINES, WORDS, finished, open_review, pump  # noqa: F401  (fixtures)
from transcriptor import core, documents, editing, exports, history, names


def timed(texts, gap=0.0):
    """Lines of three seconds a word apart, with word timings."""
    segs, words = [], []
    for i, t in enumerate(texts):
        ws = t.split()
        words.append([(i * 10 + j * 0.5, i * 10 + j * 0.5 + 0.5 - gap, " " + w) for j, w in enumerate(ws)])
        segs.append((i * 10.0, words[-1][-1][1], t))
    return segs, words


# -- hiding names ------------------------------------------------------------------- #
TALK = ["Yesterday Maria Rossi told me about Lucca. She lives in Lucca.", "Maria's sister and MARIA herself met maria.",
        "He said that Will will come. We asked Will about it, and will ask again, if he will.",
        "Write to maria.rossi@example.org or call +39 050 123 4567, open 2019-2020.",
        "However, the NHS was closed. However, we went on Monday."]


def found(lines, *speakers, language="en"):
    return {c.text: c for c in names.find(lines, speakers, language)}


def test_names_places_and_addresses_are_suggested():
    c = found(TALK, "Ana López", "Interviewer", "You")
    assert {"Ana López", "Maria Rossi", "Maria", "Lucca", "maria.rossi@example.org", "+39 050 123 4567"} <= set(c)
    assert all(c[x].ticked for x in ("Ana López", "Maria Rossi", "Maria", "Lucca"))
    assert c["Lucca"].kind == names.PLACE and c["Maria"].person == "Maria Rossi" and c["Maria"].count == 3
    assert not c["NHS"].ticked and not c["Will"].ticked                       # can't be sure: offered, not chosen
    assert not {"However", "Yesterday", "She", "Monday", "Interviewer", "You", "2019-2020"} & set(c)


def test_a_first_name_two_people_share_belongs_to_neither():
    c = names.find(["I saw Maria Rossi and then Maria Bianchi.", "And then Maria left."], (), "en")
    new = names.replacements(c)
    assert len({new["Maria Rossi"], new["Maria Bianchi"], new["Maria"]}) == 3


def test_languages_without_capitals_still_offer_speakers():
    assert set(found(["سلام مریم، حالت چطوره؟"], "مریم", language="fa")) == {"مریم"}
    # Arabic and Hebrew join small words to a name; Chinese has no spaces around it
    assert names.Hider({"מרים": "Person 1"}).hide("דיברתי עם מרים ולמרים") .count("Person 1") == 1
    assert names.Hider({"مريم": "Person 1"}).hide("ذهبت ومريم") == "ذهبت وPerson 1"
    assert names.Hider({"田中": "Person 1"}).hide("昨日田中さんが来た") == "昨日Person 1さんが来た"


@pytest.mark.parametrize("text, hidden", [
    ("Maria's, MARIA and maria", "P's, P and P"), ("Mariana and Annamaria", "Mariana and Annamaria"),
    ("d’Maria’s", "d’P’s"), ("Maria-Rossi", "P-Rossi"), ("Maria\nRossi", "Q")])
def test_whole_words_in_every_form(text, hidden):
    assert names.Hider({"Maria": "P", "Maria Rossi": "Q"}, [text]).hide(text) == hidden


def test_a_name_that_is_also_a_word_keeps_its_capital():
    assert names.Hider({"Will": "P"}, TALK).hide(TALK[2]) == (
        "He said that P will come. We asked P about it, and will ask again, if he will.")


def test_typed_replacements_carry_over_to_the_same_person():
    c = names.find(TALK, (), "en")
    new = names.replacements(c, {"Maria Rossi": "Nurse A"})
    assert new["Maria"] == new["Rossi" if "Rossi" in new else "Maria"] == "Nurse A" and "Person 1" not in new.values()


def test_nothing_of_a_name_is_left_in_any_format(tmp_path):
    texts = ["I met Maria Rossi today, and then Maria", "Rossi went home with Zoë.", "Rossi"]
    segs, words = timed(texts)
    meta = {"file": "Maria_Rossi 2.wav", "language": "en", "speaker_names": {"1": "Zoë", "2": "Dr Rossi"}, "secret": "Maria",
            "moments": [{"at": 1.0, "note": "Maria again", "label": "Zoë"}], "labels": {"Zoë": "blue"}}
    pairs = {"Maria Rossi": "Person 1", "Maria": "Person 1", "Rossi": "Person 1", "Zoë": "Person 2"}
    copy = names.hidden_copy(pairs, segs, words, [1, 2, 1], meta, "Maria_Rossi 2")
    assert [t for *_x, t in copy.segments] == ["I met Person 1 today, and then Person 1", "went home with Person 2.",
                                               "Person 1"]
    assert copy.meta["speaker_names"] == {"1": "Person 2", "2": "Dr Person 1"}
    assert [w[2].strip() for w in copy.words[0]] == ["I", "met", "Person 1", "today,", "and", "then", "Person 1"]
    assert copy.words[0][2][:2] == (1.0, 2.0)                                 # two words, their time together
    for fmt, suffix, *_ in exports.EXPORTS:
        out = exports.write(fmt, tmp_path / ("x" + suffix), copy.segments, copy.words, copy.speakers, copy.meta)
        text = " ".join(documents.read_docx(out)) if fmt == "docx" else out.read_text("utf-8", "ignore")
        assert not re.search(r"Maria|Rossi|Zoë", text), fmt
        assert fmt == "pdf" or "Person 1" in text.replace("\n", " "), fmt


def test_words_that_do_not_match_their_line_are_left_out():
    segs, _w = timed(["Hello Anna"])
    copy = names.hidden_copy({"Marta": "Person 1"}, segs, [[(0, 1, " Hello"), (1, 2, " Marta")]])
    assert copy.words is None


def test_a_long_transcript_takes_no_time():
    lines = [f"We met Anna{i % 90:02d}x near the old bridge and talked about the plan again." .replace("0", "o")
             for i in range(5000)]
    segs, words = timed(lines)
    t = time.perf_counter()
    copy = names.hidden_copy(names.replacements(names.find(lines, (), "en")), segs, words)
    editing.mark_pauses(segs, words)
    assert time.perf_counter() - t < 4 and copy.replaced


def test_the_window_saves_a_copy_and_leaves_the_transcript_alone(window, finished, monkeypatch):  # noqa: F811
    from transcriptor.gui.names_dialog import NamesDialog
    media, outs = finished
    before = outs[0].read_bytes()
    review = open_review(window, media, outs)
    review.model._set_text(1, "Then Ana Paz saw Ana in Rome.")
    d = NamesDialog(review.export_source(), review.outputs, window.cfg, window)
    m = d.model
    rows = {c.text: i for i, c in enumerate(m.found)}
    assert m.new["Ana"] == m.new["Ana Paz"] == "Person 1" and m.new["Rome"] == "[place]"
    assert m.setData(m.index(rows["Ana Paz"], 2), "Nurse")
    assert m.new["Ana"] == "Nurse"
    d.new.setText("goodbye")
    d.add()
    assert m.found[0].text == "goodbye" and m.found[0].count == 1
    m.set_kind([0], names.ORGANISATION)
    d.new.setText("Zebra")
    d.add()
    assert "Zebra" in d.status.text() and m.found[0].text == "goodbye"
    assert m.setData(m.index(m.found.index(next(c for c in m.found if c.text == "Rome")), 0), 0, 10)     # untick
    d.formats.set_values(["txt", "srt"])
    d.key.setChecked(True)
    d.save()
    pump(lambda: d.worker is None, 10)
    text = (media.parent / "talk (names hidden).txt").read_text(encoding="utf-8")
    assert "Then Nurse saw Nurse in Rome." in text and "[organisation] now." in text
    assert (media.parent / "talk (names hidden).srt").exists() and outs[0].read_bytes() == before
    key = list(csv.reader(io.StringIO((media.parent / "talk (names hidden) - private key.csv").read_text("utf-8-sig"))))
    assert ["Nurse", "Ana Paz", "1"] in key and "3 files" in d.status.text()
    d.path.setText(str(outs[0].with_suffix("")))                              # never over the transcript itself
    d.formats.set_values(["txt"])
    d.save()
    assert d.worker is None and outs[0].read_bytes() == before


def test_joining_people_in_the_window(qapp):
    from transcriptor.gui.names_dialog import NamesModel
    m = NamesModel(names.find(["Then Ana Paz saw Bea and Carl.", "And Ana met Bea."], (), "en"))
    at = {c.text: i for i, c in enumerate(m.found)}
    m.join(sorted([at["Bea"], at["Ana Paz"]]))
    assert m.new["Bea"] == m.new["Ana Paz"] == m.new["Ana"] != m.new["Carl"]
    m.set_kind([at["Bea"]], names.PERSON)
    assert m.new["Bea"] != m.new["Ana"]
    m.tick(range(m.rowCount()), False)
    assert m.new == {}


# -- pauses ------------------------------------------------------------------------- #
def test_pauses_between_words_and_lines():
    words = [[(0, 0.5, " Well"), (1.2, 1.5, " I"), (3.6, 4.0, " know.")], [(9, 9.5, " Good."), (9.7, 10, " Bye.")]]
    segs = [(0, 4.5, "Well I know."), (8, 10, "Good. Bye.")]
    assert [t for *_x, t in editing.mark_pauses(segs, words, 0.5)] == ["Well (.) I (2 s) know. (5 s)", "Good. Bye."]
    assert [t for *_x, t in editing.mark_pauses(segs, words, 3)] == ["Well I know. (5 s)", "Good. Bye."]
    assert editing.mark_pauses(segs, None, 1)[0][2] == "Well I know. (4 s)"   # only the lines are timed: 3.5 s
    corrected = [(0, 4.5, "Oh I know."), segs[1]]
    assert editing.mark_pauses(corrected, words, 1)[0][2] == "Oh I know. (5 s)"
    assert editing.mark_pauses([(-1, -1, "No times.")], None, 1) == [(-1, -1, "No times.")]
    assert editing.mark_pauses([(0, 2, "昨日来た")], [[(0, 0.5, "昨日"), (1.6, 2, "来た")]], 1)[0][2] == "昨日 (1 s) 来た"


@pytest.mark.parametrize("fmt", [k for k, *_ in exports.EXPORTS])
def test_pauses_only_where_text_is_for_reading(fmt, qapp):
    plain = exports.render(fmt, LINES, WORDS, None, {"file": "talk.wav"})
    marked = exports.render(fmt, LINES, WORDS, None, {"file": "talk.wav"}, pauses=0.5)
    if fmt not in ("docx", "pdf", "eaf"):                                      # these carry the time they were made
        assert ("(.)" in marked) == (marked != plain) == (fmt in exports.PAUSES)
        assert "(.)" not in plain
    assert not {"srt", "vtt", "ass", "lrc", "json"} & exports.PAUSES


def test_a_pause_does_not_change_where_paragraphs_begin():
    segs = [(i * 5.0, i * 5 + 4.2, "This is a sentence of quite ordinary length, more or less.") for i in range(30)]
    a, b = core.paragraphs(segs), core.paragraphs(editing.mark_pauses(segs, None, 0.5))
    assert "(.)" in b and a == b.replace(" (.)", "") and a.count("\n\n") > 2


def test_export_remembers_the_pauses(window, finished, monkeypatch):  # noqa: F811
    from transcriptor.gui import export_dialog
    media, outs = finished
    open_review(window, media, outs)
    seen = []

    def run(self):
        for i in range(self.list.count()):
            self.list.setCurrentRow(i)
            assert self.pauses.isVisibleTo(self) == (self.fmt in exports.PAUSES)
        seen.append(self.pauses.on.isChecked())
        self.list.setCurrentRow(next(i for i in range(self.list.count()) if self.list.item(i).data(0x0100) == "md"))
        self.pauses.on.setChecked(True)
        self.export()
        pump(lambda: self.worker is None, 5)
        return 1
    monkeypatch.setattr(export_dialog.ExportDialog, "exec", run)
    monkeypatch.setattr(export_dialog.QMessageBox, "question", lambda *a, **k: export_dialog.QMessageBox.Yes)  # replace it
    window.export_transcript()
    assert "friend. (.)" in media.with_suffix(".md").read_text(encoding="utf-8")
    window.export_transcript()
    assert seen == [False, True]                                              # off until asked for


# -- highlights ---------------------------------------------------------------------- #
OLD = {"moments": [{"at": 7.0, "note": "Old"}, {"at": 3.0}, "junk", {"at": "x"}, {"at": 1, "label": 5, "end": "y"}]}


def test_marks_of_older_transcripts_still_read():
    assert editing.marks_of(OLD) == [{"at": 1, "note": "", "label": "5"}, {"at": 3.0, "note": ""}, {"at": 7.0, "note": "Old"}]
    assert editing.marks_of({"moments": "x"}) == editing.marks_of(None) == []
    assert editing.labels_of({**OLD, "labels": {"5": "no such colour"}}) == {"5": "yellow"}
    starts = [2.0, 5.0, 9.0]
    assert list(editing.marked_lines({"at": 0.5}, starts)) == [0]             # before anyone spoke: the first line
    assert list(editing.marked_lines({"at": 2.0, "end": 8.0}, starts)) == [0, 1]
    assert list(editing.marked_lines({"at": 5.0}, starts)) == [1]


def test_label_colours_are_readable():
    from PySide6.QtGui import QColor

    from transcriptor.gui import theme as T
    assert tuple(T.LABEL_COLORS) == editing.LABEL_KEYS
    for dark in (False, True):
        t = T.make_tokens(dark, QColor(T.DEFAULT_ACCENT))
        page = QColor(t.surface)
        for key in editing.LABEL_KEYS:
            assert T.contrast(T.label_color(key, dark), page) >= 4.5, (key, dark)
            tint = T.label_tint(key, dark)
            a = tint.alphaF()
            mixed = QColor(*(round(x * a + y * (1 - a)) for x, y in zip(tint.getRgb()[:3], page.getRgb()[:3], strict=True)))
            assert T.contrast(QColor(t.text), mixed) >= 7, (key, dark)


def test_highlight_label_undo_and_keep(window, finished, monkeypatch):  # noqa: F811
    from transcriptor.gui.marks import MarkDialog
    media, outs = finished
    review = open_review(window, media, outs)
    window.show()

    def label_it(self):
        self.name.setCurrentText("Theme A")
        self.dots["blue"].click()
        self.note.setText("Nice")
        return 1
    monkeypatch.setattr(MarkDialog, "exec", label_it)
    review.highlight([0, 1])
    m = review.model
    assert m.moments == [{"at": 0.0, "note": "Nice", "label": "Theme A", "end": 5.0}] and m.labels == {"Theme A": "blue"}
    assert m.moments_in(0) and m.moments_in(1) and not m.moments_in(2)
    assert window.cfg.labels == {"Theme A": "blue"}                           # offered in the next transcript
    window.grab()                                                             # painted without an error
    review.highlight([2], "Theme B", "pink")
    assert m.labels == {"Theme A": "blue", "Theme B": "pink"}
    review.highlight([2], "Theme B", "pink")                                  # again: off
    assert m.labels == {"Theme A": "blue"} and not m.moments_in(2)
    review.undo()
    assert m.moments_in(2) and m.labels["Theme B"] == "pink"
    assert review.save()
    again = core.load_review(media, outs).meta
    assert len(again["moments"]) == 2 and again["labels"] == {"Theme A": "blue", "Theme B": "pink"}
    m.split(0, 6)
    assert m.moments_in(0) and m.moments_in(1) and m.moments_in(2)            # both halves stay highlighted


def test_two_marks_at_the_same_time_are_removed_one_by_one(window, finished):  # noqa: F811
    review = open_review(window, *finished)
    review.highlight([1], "A", "blue")
    review.highlight([1], "B", "pink")
    review._remove_moment(review.model.moments_in(1)[0])
    assert [m["label"] for m in review.model.moments] == ["B"]


def test_marking_without_the_recording_uses_the_chosen_line(window, finished, monkeypatch):  # noqa: F811
    from transcriptor.gui.marks import MarkDialog
    media, outs = finished
    media.unlink()
    review = open_review(window, media, outs)
    monkeypatch.setattr(MarkDialog, "exec", lambda self: 1)
    review.table.selectRow(2)
    review.mark_moment()
    assert review.model.moments == [{"at": 6.0, "note": ""}]


META = {"file": "talk.wav", "speaker_names": {"1": "Ana"}, "labels": {"B": "blue"}, "moments": [
    {"at": 0.0, "end": 5.0, "label": "B", "note": "=1+1"}, {"at": 6.5, "note": ""}, {"at": 2.6, "label": "a", "note": ""}]}


def test_quotes_are_grouped_by_label_and_saved(tmp_path):
    quotes = exports.quotes_of(LINES, [1, 2, 1], META, "talk")
    assert [(q.label, q.who, q.text) for q in quotes] == [
        ("B", "Ana, Speaker 2", "Ana: Hello there, friend. Speaker 2: This is a tset."), ("a", "Speaker 2", "This is a tset."),
        ("", "Ana", "Goodbye now.")]
    assert [label for label, _q in exports.by_label(quotes)] == ["a", "B", ""]
    rows = list(csv.reader(io.StringIO(exports.write_quotes(tmp_path / "q.csv", quotes, "talk").read_text("utf-8-sig"))))
    assert rows[0] == ["Label", "Quote", "Speaker", "Time", "Note", "Recording"]
    assert rows[2][0] == "B" and rows[2][3:] == ["0:00", "'=1+1", "talk"] and rows[3][0] == ""
    md = exports.write_quotes(tmp_path / "q.md", quotes, "talk").read_text(encoding="utf-8")
    assert md.index("## a (1)") < md.index("## B (1)") < md.index("## No label (1)") and "> Ana  ·  0:06" in md
    paras = documents.read_docx(exports.write_quotes(tmp_path / "q.docx", quotes, "talk"))
    assert paras[:3] == ["a (1)", "“This is a tset.”", "Speaker 2  ·  0:02"]


def test_the_highlights_window_filters_and_exports(window, finished, monkeypatch):  # noqa: F811
    from transcriptor.gui import marks
    media, outs = finished
    review = open_review(window, media, outs)
    review.highlight([0], "A", "blue")
    review.highlight([1], "B", "pink")
    review.highlight([2], "A", "blue")
    d = marks.HighlightsDialog(review)
    assert d.list.count() == 3
    d.filter.setCurrentIndex(d.filter.findData("A"))
    assert d.list.count() == 2 and "Goodbye now." in d.list.item(1).text()
    heard = []
    d.play.connect(heard.append)
    d.list.setCurrentRow(1)
    d.list.itemDoubleClicked.emit(d.list.item(1))
    assert heard == [6.0]
    monkeypatch.setattr(marks.QFileDialog, "getSaveFileName",
                        lambda *a: (str(media.parent / "mine"), "Markdown (*.md)"))
    d.export()
    text = (media.parent / "mine.md").read_text(encoding="utf-8")
    assert "Hello there" in text and "tset" not in text and "mine.md" in d.status.text()
    d._remove()
    assert d.list.count() == 1 and len(review.model.moments) == 2


def test_quotes_of_several_recordings_from_the_library(window, finished, monkeypatch):  # noqa: F811
    from transcriptor.gui import marks
    media, outs = finished
    entries = [history.Entry(media=str(media), outputs=[str(outs[0])], finished=1.0)]
    core.write_review(media, LINES, WORDS, None, META, outs)
    other = media.with_name("other.wav")
    old = core.output_path(other, None, "json")                               # only its JSON file is left
    old.write_text(core.render(LINES, "json", META), encoding="utf-8")
    entries.append(history.Entry(media=str(other), outputs=[str(old)], finished=2.0))
    entries.append(history.Entry(media=str(media.with_name("none.wav")), outputs=[], finished=3.0))
    assert [q.recording for q in exports.quotes_from(entries)] == ["talk"] * 3 + ["other"] * 3
    monkeypatch.setattr(window.history, "selected", lambda: entries)
    monkeypatch.setattr(marks.QFileDialog, "getSaveFileName", lambda *a: (str(media.parent / "all.md"), ""))
    window.history.export_quotes()
    assert "other  ·  0:06" in (media.parent / "all.md").read_text(encoding="utf-8")


def test_settings_keep_the_new_choices(tmp_path, monkeypatch):
    from transcriptor import config
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    (tmp_path / "settings.json").write_text(json.dumps({"labels": {"A": "blue", "B": "x"}, "pause_length": 9,
                                                        "mark_pauses": "yes"}))
    cfg = config.AppConfig.load()
    assert (cfg.labels, cfg.pause_length, cfg.mark_pauses) == ({"A": "blue"}, 0.5, False)


def test_a_name_only_suggested_by_voice_is_hidden_too():
    from transcriptor import core
    meta = {"file": "talk.mp3", "speaker_names": {"1": "Ana Paz"}, "speaker_guesses": ["1"]}
    called = core.speaker_names(meta, marked=False)
    assert core.speaker_names(meta) == {"1": "Ana Paz?"} and called == {"1": "Ana Paz"}
    pairs = names.replacements(names.find(["Then Ana spoke."], called.values(), "en"))
    copy = names.hidden_copy(pairs, [(0, 1, "Then Ana spoke.")], None, [1], meta, "talk")
    assert "Ana" not in str((copy.segments, copy.meta)) and "speaker_guesses" not in copy.meta
