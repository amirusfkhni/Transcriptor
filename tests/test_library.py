"""Ask your Library: passages, finding by words and by meaning, answers with sources, folders, and the page."""

import time

import numpy as np
import pytest

from transcriptor import assistant as A
from transcriptor import core, history, library


def entry(name, folder=""):
    return history.Entry(media=f"/rec/{name}.mp3", folder=folder)


def talk(name, lines, folder="", **k):
    return library.passages_of(entry(name, folder), [(i * 20.0, i * 20 + 19.0, t) for i, t in enumerate(lines)], **k)


MEETING = ["Good morning everyone.", "The travel budget goes down this year.", "Ana takes over the website.",
           "The deadline is the twelfth of May."]
LESSON = ["Oggi parliamo della cellula.", "La proteina ferma il ciclo.", "L'esame sarà il venti giugno."]


class FakeMeaning:
    """Knows a few ideas, whatever the language."""
    IDEAS = (("budget", "money", "soldi"), ("exam", "esame"), ("protein", "proteina"))

    def __init__(self, *a):
        self.read = 0

    def vectors(self, texts, kind="passage", tick=None, cancel=None):
        self.read += len(texts) if kind == "passage" else 0
        out = np.full((len(texts), 384), 0.001, dtype=np.float32)
        for i, t in enumerate(texts):
            for k, idea in enumerate(self.IDEAS):
                out[i, k] += any(w in t.lower() for w in idea)
        if tick:
            tick(len(texts))
        return out / np.linalg.norm(out, axis=1, keepdims=True)


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "app_data_dir", lambda: tmp_path / "data")
    library._read.clear()


def test_passages_keep_their_times_and_speakers():
    ps = talk("Meeting", MEETING, speakers=[1, 1, 2, 2], names={"2": "Ana"})
    assert [p.start for p in ps] == [0.0, 60.0]                   # about three quarters of a minute each
    assert ps[0].text.startswith("Speaker 1: Good morning everyone. The travel") and "Ana: Ana takes" in ps[0].text
    assert library.passages_of(entry("x"), [(0, 1, " ")]) == []


def test_words_find_the_line_and_common_words_do_not_count():
    ps = talk("Meeting", MEETING) + talk("Lesson", LESSON)
    hits = library.find(ps, "What is the travel budget?")
    assert len(hits) == 1 and hits[0].start == 20.0 and hits[0].quote.startswith("The travel budget")
    assert library.find(ps, "budgets")[0].start == 20.0           # another form of the word
    assert library.find(ps, "what is the") == [] and library.find([], "budget") == []
    assert library.find(ps, "lesson")[0].title == "Lesson"        # by the recording's name


def test_meaning_finds_other_words_and_other_languages():
    ps = talk("Meeting", MEETING) + talk("Lesson", LESSON)
    hits = library.find(ps, "When is the exam?", FakeMeaning())
    assert (hits[0].title, hits[0].start) == ("Lesson", 40.0)
    assert library.find(ps, "less money", FakeMeaning())[0].start == 20.0


def test_only_changed_transcripts_are_read_again_and_removed_ones_are_forgotten():
    a, b = talk("A", MEETING), talk("B", LESSON)
    m = FakeMeaning()
    first = library._vectors_of(a + b, m)
    assert m.read == len(a + b)
    assert np.allclose(library._vectors_of(a + b, m), first, atol=1e-3) and m.read == len(a + b)
    b[0].text += " Corrected."
    library._vectors_of(a + b, m)
    assert m.read == len(a + b) + len(b)
    files = list(library._cache_dir().iterdir())
    files[0].write_bytes(b"torn")                                 # cut off by a crash: read again
    library._vectors_of(a + b, m)
    library.forget([a[0].entry, b[0].entry])
    assert list(library._cache_dir().iterdir()) == []


class Writer:
    context = 8192

    def chat(self, system, messages, on_text=None, cancel=None, max_tokens=2000):
        self.system, self.messages = system, messages
        text = "It goes down this year [1]. Ana agrees [1, 7]."
        if on_text:
            on_text(text)
        return text


def test_the_answer_sees_numbered_passages_and_fits_the_model():
    w = Writer()
    hits = library.find(talk("Meeting", MEETING), "budget")
    library.answer(w, hits, "And the budget?", [("Who?", "Ana [3].")])
    assert "[1] From “Meeting”, 0:00:" in w.system and w.messages[1]["content"] == "Ana."
    w.context = 2500 + 10
    library.answer(w, hits * 4, "budget")
    assert "[2] From" not in w.system
    with pytest.raises(A.AssistantError):
        library.answer(w, [], "budget")


def test_files_in_a_subfolder_of_a_hub_repository(tmp_path, monkeypatch):
    seen = []

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'[{"type":"file","path":"onnx/m.onnx","size":3}]'
    monkeypatch.setattr(core, "_open", lambda url, *a, **k: seen.append(url) or Reply())
    monkeypatch.setattr(core, "_fetch", lambda url, path, *a, **k: path.write_bytes(b"abc"))
    core.download_files("x/y", ["onnx/m.onnx"], tmp_path / "t")
    assert seen[0].endswith("?recursive=true") and core.files_ready(tmp_path / "t")


# --------------------------------------------------------------------------- #
# In the window
# --------------------------------------------------------------------------- #
def spin(ok, seconds=8):
    from PySide6.QtCore import QCoreApplication
    end = time.monotonic() + seconds
    while not ok() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    assert ok()


@pytest.fixture
def shelf(window, media_dir, monkeypatch):
    """Two finished recordings in the Library."""
    made = []
    for name, lines in (("a.mp3", MEETING), ("b.wav", LESSON)):
        media = media_dir / name
        out = core.output_path(media, None, "txt")
        segs = [(i * 2.0, i * 2 + 1.9, t) for i, t in enumerate(lines)]
        out.write_text(core.render(segs, "txt"), encoding="utf-8")
        core.write_review(media, segs, None, None, {"file": name, "language": "en"}, [out])
        made.append(history.add(history.Entry(media=str(media), outputs=[str(out)])))
    monkeypatch.setattr(library, "Meaning", FakeMeaning)
    window.show_page(1)
    return window, made


def test_asking_from_the_window_and_jumping_to_the_moment(shelf, monkeypatch):
    window, made = shelf
    writer = Writer()
    monkeypatch.setattr(A, "writer_for", lambda *a, **k: writer)
    window.history.ask_btn.click()
    page = window.library
    assert window.body.currentWidget() is page and window.view_title.text() == "Ask your Library"
    page.question.setText("What about the money?")
    page.ask_btn.click()
    spin(lambda: not page.working)
    text = page.view.toPlainText()
    assert "goes down this year [1]" in text and "7" not in text.split("Where it was said")[0]
    assert "1 · a · 0:02" in text and "travel budget" in text
    from PySide6.QtCore import QUrl
    page._on_link(QUrl("m:0-1"))
    assert window.reviewing and window.shown[0] == made[0].media_path
    assert window.live_btn.text() == "Back to answers"
    window.live_btn.click()
    assert window.body.currentWidget() is page and "goes down" in page.view.toPlainText()
    window.live_btn.click()
    assert window.body.currentWidget() is window.transcript and window.copy_btn.isVisibleTo(window)


def test_find_sends_nothing_and_works_without_the_download(shelf, monkeypatch):
    window, _ = shelf
    monkeypatch.setattr(A, "writer_for", lambda *a, **k: pytest.fail("Find must not call the assistant"))
    monkeypatch.setattr(library, "Meaning", lambda *a: (_ for _ in ()).throw(OSError("offline")))
    window.open_library()
    page = window.library
    page.question.setText("travel budget")
    page.find_btn.click()
    spin(lambda: not page.working)
    assert "Moments that match" in page.view.toPlainText()
    assert page.problem_bar.isVisibleTo(page) and "words only" in page.problem_text.text()


def test_folders_group_recordings_and_narrow_a_question(shelf):
    window, made = shelf
    panel = window.history
    row = next(i for i in range(panel.model.rowCount()) if (e := panel.model.entry_at(i)) and e.id == made[1].id)
    panel.view.setCurrentIndex(panel.model.index(row))
    panel.move_selected(" Biology ")
    assert history.all_folders(history.load()) == ["Biology"]
    panel.folders.setCurrentIndex(panel.folders.findData("Biology"))
    assert [e.id for e in panel.model.visible_entries()] == [made[1].id]
    window.show_live()
    panel.ask_btn.click()
    page = window.library
    assert page.scope.currentData() == "Biology"
    page.question.setText("travel budget")
    page.find_btn.click()
    spin(lambda: not page.working)
    assert "travel" not in page.view.toPlainText().split("\n", 1)[1]
    panel.view.setCurrentIndex(panel.model.index(1))
    panel.move_selected("")                                       # the folder is empty now: it goes away
    spin(lambda: panel.model.folder == "")
    assert panel.folders.count() == 1 and len(panel.model.visible_entries()) == 2
