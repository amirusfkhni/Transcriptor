"""Reviewing a finished transcript: listen from any word, follow along, correct, save."""

import threading
import time
import wave

import numpy as np
import pytest

from transcriptor import core
from transcriptor.gui.review import word_spans

LINES = [(0.0, 2.0, "Hello there, friend."), (2.5, 5.0, "This is a tset."), (6.0, 8.0, "Goodbye now.")]
WORDS = [[(0.0, 0.6, " Hello"), (0.6, 1.2, " there,"), (1.2, 2.0, " friend.")],
         [(2.5, 3.0, " This"), (3.0, 3.5, " is"), (3.5, 3.8, " a"), (3.8, 5.0, " tset.")],
         [(6.0, 7.0, " Goodbye"), (7.0, 8.0, " now.")]]


def pump(condition=lambda: False, seconds=5.0):
    from PySide6.QtCore import QCoreApplication
    end = time.time() + seconds
    while time.time() < end and not condition():
        QCoreApplication.processEvents()
        time.sleep(0.01)
    QCoreApplication.processEvents()


def tone(path, secs=10.0, rate=16000):
    t = np.arange(int(rate * secs)) / rate
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((0.2 * np.sin(2 * np.pi * 330 * t) * 32767).astype("<i2").tobytes())
    return path


@pytest.fixture
def finished(media_dir, monkeypatch):
    """A recording with a TXT-only transcript, and the app's own copy of its timings."""
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(media_dir / "data"))
    media = tone(media_dir / "talk.wav")
    txt = core.output_path(media, None, "txt")
    txt.write_text(core.render(LINES, "txt"), encoding="utf-8")
    core.write_review(media, LINES, WORDS, None, {"file": media.name, "language": "en"}, [txt])
    return media, [txt]


def open_review(window, media, outs):
    assert window.show_transcript_of(media, outs)
    assert window.reviewing and window.view_title.text() == media.stem
    pump(lambda: window.review.player.loaded or window.review.banner.isVisible())
    return window.review


def test_words_are_found_in_the_text_and_timed():
    assert word_spans("Hello there, friend.", WORDS[0], 0, 2)[1] == (6, 12, 0.6, 1.2)
    # A corrected line has no word timings: its time is shared out by word length.
    spans = word_spans("Hi there", None, 10.0, 12.0)
    assert spans[0][:3] == (0, 2, 10.0) and spans[1][2] == pytest.approx(10.0 + 2.0 * 3 / 9)
    assert word_spans("No timings", None, -1, -1)[0][2] == -1


def test_every_transcription_keeps_its_timings_privately(media_dir, fake_engine, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(media_dir / "data"))
    media = media_dir / "a.mp3"
    eng = fake_engine(segments=[(s, e, " " + t, w) for (s, e, t), w in zip(LINES, WORDS, strict=True)])
    core.run_batch(core.Settings(formats=("txt",), keep_review=True), core.JobQueue([media]),
                   lambda *a, **k: None, threading.Event(), eng)
    txt = core.output_path(media, None, "txt")
    found = core.load_review(media, [txt])
    assert found.timed and found.words[1][3] == (3.8, 5.0, " tset.")        # word timings, from a TXT run
    renamed = txt.with_name("Talk with Lucía.txt")
    txt.rename(renamed)
    assert core.load_review(media, [renamed]) is not None                    # renaming keeps it
    renamed.write_text("Changed in Notepad.\n", encoding="utf-8")
    assert core.load_review(media, [renamed]) is None                        # edited elsewhere: outdated


def test_click_a_word_to_hear_it(window, finished):
    review = open_review(window, *finished)
    assert review.player.loaded and review.player.duration == pytest.approx(10.0, abs=0.1)
    assert review.model.rowCount() == 3 and review.model.timed
    review.text_delegate.clicked.emit(1, review.model.rows[1]["text"].index("tset"))
    assert review.player.current() == pytest.approx(3.8, abs=0.05)          # from that very word
    pump(lambda: review.player.current() > 4.0, 3)
    assert review.model.current == 1 and review.model.word == 3               # "tset" is highlighted
    review.toggle_play()                                                      # pause
    pump(seconds=0.2)
    paused_at = review.player.current()
    review.toggle_play()                                                      # resume a little earlier
    assert review.player.current() == pytest.approx(max(paused_at - 1.0, 0), abs=0.15)
    review.player.pause()
    review.time_delegate.clicked.emit(2)                                      # the time: the line's start
    assert review.player.current() == pytest.approx(6.0, abs=0.05)


def test_repeat_a_hard_line_and_slow_it_down(window, finished):
    review = open_review(window, *finished)
    review.set_rate(0.75)
    assert review.player.rate == 0.75
    review.text_delegate.clicked.emit(0, 0)
    review.repeat_btn.setChecked(True)
    review.player.seek(1.95)
    pump(lambda: review.player.current() < 1.0, 2)
    assert review.player.current() < 1.0                                      # back to the line's start
    review.player.pause()


def test_correct_while_listening_and_save_every_format(window, media_dir, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(media_dir / "data"))
    media = tone(media_dir / "talk.wav")
    outs = [core.output_path(media, None, f) for f in ("json", "srt", "txt", "docx")]
    meta = {"file": media.name, "language": "en"}
    from transcriptor import documents
    for p, fmt in zip(outs[:3], ("json", "srt", "txt"), strict=True):
        p.write_text(core.render(LINES, fmt, meta, WORDS), encoding="utf-8")
    outs[3].write_bytes(documents.docx_bytes(core.paragraphs(LINES).split("\n\n"), meta))
    review = open_review(window, media, outs)
    m = review.model
    assert review.save_bar.isHidden()
    assert m.setData(m.index(1, 1), "This is a test.") and not review.save_bar.isHidden()
    assert not m.setData(m.index(1, 0), "9:99")                               # times can't be typed over
    assert review.save()
    assert review.save_bar.isHidden() and window.reviewing
    for p in outs:                                                            # every format has the fix
        text = " ".join(t for _, _, t in core.load_transcript([p]).segments)
        assert "This is a test." in text and "tset" not in text, p
    again = core.load_review(media, outs)                                     # and so does the app's copy
    assert again.segments[1][2] == "This is a test." and again.words[0] and again.words[1] is None


def test_leaving_with_unsaved_corrections_asks(window, finished, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    media, outs = finished
    review = open_review(window, media, outs)
    review.model.setData(review.model.index(0, 1), "Hello there, my friend.")
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.Cancel)
    window._escape()
    assert window.reviewing and review.dirty                                  # kept: the user cancelled
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.Save)
    window._escape()
    assert not window.reviewing and "my friend" in outs[0].read_text(encoding="utf-8")


def test_old_transcripts_without_timings_offer_to_transcribe_again(window, media_dir):
    media = tone(media_dir / "old.wav")
    txt = core.output_path(media, None, "txt")
    txt.write_text("Just text, no timings.\n\nA second paragraph.\n", encoding="utf-8")
    review = open_review(window, media, [txt])
    assert review.model.rowCount() == 2 and not review.player.loaded
    assert "without timings" in review.banner_text.text() and review.banner_btn.text() == "Transcribe again"
    review.banner_btn.click()
    assert [it.path for it in window.model.items] == [media] and media in window.redo


def test_a_moved_recording_can_be_found_again(window, finished, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    media, outs = finished
    moved = media.with_name("talk (moved).wav")
    media.rename(moved)
    review = open_review(window, media, outs)
    assert "moved or deleted" in review.banner_text.text() and not review.player.loaded
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(moved), ""))
    review.banner_btn.click()
    pump(lambda: review.player.loaded)
    assert review.player.loaded and "moved" not in review.banner_text.text()


def test_find_and_copy_in_a_finished_transcript(window, finished):
    from PySide6.QtGui import QGuiApplication
    review = open_review(window, *finished)
    window.open_find()
    window.find_edit.setText("now")
    assert window.find_count.text() == "1 of 1" and review.table.currentIndex().row() == 2
    window.copy_transcript()
    assert QGuiApplication.clipboard().text().startswith("Hello there, friend.")
    window.close_find()
    assert review.model.query == ""


def test_real_clicks_find_the_word_and_edit_the_line(window, finished):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    window.resize(1120, 740)
    window.show()
    review = open_review(window, *finished)
    pump(seconds=0.3)
    table, delegate = review.table, review.text_delegate
    rect = table.visualRect(review.model.index(0, 1))
    layout, _h = delegate.layouts.make(review.model.rows[0]["text"], rect.width() - 20)
    line = layout.lineAt(0)
    x = line.cursorToX(review.model.rows[0]["text"].index("friend") + 2)
    x = x[0] if isinstance(x, tuple) else x
    point = QPoint(int(rect.x() + 10 + x), int(rect.y() + 7 + line.height() / 2))
    QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, point)
    pump(lambda: review.player.current() >= 1.2, 1)
    assert review.player.current() == pytest.approx(1.2, abs=0.1)            # "friend." starts at 1.2 s
    review.player.pause()
    QTest.mouseDClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, point)
    pump(seconds=0.2)
    assert table.editing
    editor = table.indexWidget(table.currentIndex())
    QTest.keyClicks(editor, "ly")                                             # typed where it was clicked
    QTest.keyClick(editor, Qt.Key_Return)
    pump(seconds=0.2)
    assert not table.editing and review.model.rows[0]["text"] == "Hello there, frlyiend."
    assert review.dirty


def test_clicking_a_finished_file_in_the_queue_opens_it(window, finished):
    media, outs = finished
    window.add_paths([media])
    window.on_event("file_start", {"media": media, "name": media.name, "index": 0, "total": 1})
    window.transcript.add_segment(1.0, "live text")
    window.on_event("file_done", {"media": media, "path": outs[0], "paths": outs})
    window.queue.selectAll()
    assert window.reviewing and window.view_title.text() == media.stem and not window.live_btn.isHidden()
    pump(lambda: window.review.player.loaded)
    window.review.table.setFocus()
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    window.review.table.setCurrentIndex(window.review.model.index(1, 1))
    QTest.keyClick(window.review.table, Qt.Key_Space)                         # Space plays the chosen line
    assert window.review.player.is_playing and window.review.player.current() >= 2.4
    window.show_live()
    assert not window.reviewing and "live text" in window.transcript.plain()
    assert not window.review.player.loaded                                    # the file is let go


def test_an_empty_transcript_says_so(window, media_dir):
    media = tone(media_dir / "silence.wav")
    j = core.output_path(media, None, "json")
    j.write_text(core.render([], "json"), encoding="utf-8")
    review = open_review(window, media, [j])
    assert "empty" in review.banner_text.text() and review.model.rowCount() == 0


def test_tab_keeps_a_correction_and_goes_on_to_the_next_line(window, finished):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    window.show()
    review = open_review(window, *finished)
    table = review.table
    table.setCurrentIndex(review.model.index(0, 1))
    table.setFocus()
    QTest.keyClick(table, Qt.Key_Return)                                     # Enter: correct this line
    pump(seconds=0.2)
    QTest.keyClicks(table.indexWidget(table.currentIndex()), " Welcome!")
    QTest.keyClick(table.indexWidget(table.currentIndex()), Qt.Key_Tab)
    pump(seconds=0.2)
    assert review.model.rows[0]["text"] == "Hello there, friend. Welcome!"
    assert table.editing and table.currentIndex().row() == 1                 # already on the next line
    QTest.keyClick(table.indexWidget(table.currentIndex()), Qt.Key_Escape)   # Esc: leave it unchanged
    pump(seconds=0.2)
    assert not table.editing and review.model.rows[1]["text"] == "This is a tset."


def test_renaming_while_reviewing_saves_under_the_new_name(window, finished):
    media, outs = finished
    window.add_paths([media])
    item = window.model.items[0]
    from transcriptor.gui.queue import DONE
    item.status, item.outputs = DONE, [str(p) for p in outs]
    review = open_review(window, media, outs)
    window.queue.setCurrentIndex(window.model.index(0))
    window.rename_selected("Talk with Lucía")
    review.model.setData(review.model.index(2, 1), "Goodbye for now.")
    assert review.save()
    new = media.with_name("Talk with Lucía.txt")
    assert "Goodbye for now." in new.read_text(encoding="utf-8") and not outs[0].exists()


def test_one_click_on_the_time_bar_jumps_there(window, finished):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    review = open_review(window, *finished)
    window.resize(1100, 700)
    window.show()
    pump(seconds=0.3)
    bar = review.slider
    QTest.mouseClick(bar, Qt.LeftButton, Qt.NoModifier, QPoint(int(bar.width() * 0.75), bar.height() // 2))
    pump(seconds=0.2)
    assert review.player.current() == pytest.approx(7.5, abs=0.6)
    assert review.model.current == 2                                          # the line being said there
    window.hide()


def test_after_scrolling_away_the_playing_line_can_be_found_again(window, finished):
    many = [(i * 0.3, i * 0.3 + 0.25, f"Line number {i} of a long talk.") for i in range(32)]
    media, outs = finished
    outs[0].write_text(core.render(many, "txt"), encoding="utf-8")
    core.write_review(media, many, None, None, {"file": media.name, "language": "en"}, outs)
    review = open_review(window, media, outs)
    window.resize(900, 420)
    window.show()
    pump(seconds=0.3)
    review._seek(0.0)
    review._user_scrolled()                                                    # the mouse wheel
    review.table.scrollToBottom()
    pump(seconds=0.1)
    assert not review.follow and not review.back_to_line.isHidden()
    review.back_to_line.click()
    assert review.follow and review.back_to_line.isHidden()
    review._user_scrolled()
    review.table.scrollToTop()
    review._seek(9.0)                                                          # seeking follows again too
    assert review.follow and review.model.current == 30
    assert review.table.viewport().rect().intersects(review.table.visualRect(review.model.index(30, 1)))
    window.hide()


def test_clicking_a_line_of_a_finished_file_in_the_live_transcript_plays_it(window, finished):
    from transcriptor.gui.queue import DONE
    media, outs = finished
    window.add_paths([media])
    it = window.model.items[0]
    it.status, it.outputs = DONE, outs
    window.transcript.add_file(media.name, media)
    for s, _e, text in LINES:
        window.transcript.add_segment(s, text)
    window.transcript.playable.add(media)
    window.transcript.line_clicked.emit(media, 2.5)
    pump(lambda: window.review.player.is_playing, 5)
    assert window.reviewing and window.review.model.current == 1
    assert window.review.player.current() == pytest.approx(2.5, abs=0.4)
    assert window.queue.playing_path == media
    window.review.player.pause()


def test_the_listen_button_on_a_finished_row(window, finished):
    from transcriptor.gui.queue import DONE
    media, outs = finished
    window.add_paths([media])
    it = window.model.items[0]
    it.status, it.outputs = DONE, outs
    assert window.queue.can_listen(0)
    window.queue.listenRequested.emit(0)
    pump(lambda: window.review.player.is_playing, 5)
    assert window.reviewing and window.shown[0] == media
    window.queue.listenRequested.emit(0)                                       # again: pause
    assert not window.review.player.is_playing


def test_new_headphones_are_used_without_restarting(window, finished):
    review = open_review(window, *finished)
    out = review.player._output
    told = []
    review.toast.connect(told.append)

    class Device:                                       # what Windows now plays through
        def isNull(self):
            return False

        def id(self):
            return b"headphones"

        def description(self):
            return "Bluetooth headphones"
    import PySide6.QtMultimedia as qm
    real = qm.QMediaDevices.defaultAudioOutput
    used = []
    try:
        qm.QMediaDevices.defaultAudioOutput = staticmethod(lambda: Device())
        out.setDevice = used.append
        review.player._follow_default_output()
    finally:
        qm.QMediaDevices.defaultAudioOutput = real
    assert used and used[0].description() == "Bluetooth headphones"
    assert told == ["Playing through Bluetooth headphones"]


def _correct(view, row, text):
    view.model.setData(view.model.index(row, 1), text)


def test_undo_after_saving_can_be_saved_too(window, finished, monkeypatch):
    media, outs = finished
    view = open_review(window, media, outs)
    before = view.model.rows[0]["text"]
    _correct(view, 0, "Something else.")
    assert view.save() and not view.dirty
    view.undo()
    assert view.dirty and view.model.rows[0]["text"] == before and view.model.corrected(0)
    assert view.save() and before in outs[0].read_text(encoding="utf-8")
    view.redo()
    assert view.dirty
    view.undo()
    assert not view.dirty                               # back to what is saved


def test_unsaved_corrections_survive_a_crash(window, finished):
    media, outs = finished
    view = open_review(window, media, outs)
    count = view.model.rowCount()
    view._split(0, view.model.rows[0]["text"].index(" "))
    _correct(view, 0, "Well")
    view._keep_draft()                                  # and here the power goes
    from transcriptor.gui.review import ReviewView
    again = ReviewView()
    again.open(media, outs)
    assert again.dirty and again.model.rowCount() == count + 1 and again.model.rows[0]["text"] == "Well"
    again.discard()
    assert not again.dirty and again.model.rowCount() == count and not core.draft_path(media).exists()
    again.undo()
    assert again.dirty and again.model.rows[0]["text"] == "Well"      # Discard by mistake: Ctrl+Z
    again.deleteLater()


def test_one_locked_file_does_not_stop_the_others(window, finished, monkeypatch):
    import os
    media, outs = finished
    for fmt in ("srt", "vtt"):
        outs = [*outs, core.output_path(media, None, fmt)]
        outs[-1].write_text(core.render(LINES, fmt), encoding="utf-8")
    core.write_review(media, LINES, WORDS, None, {"file": media.name, "language": "en"}, outs)
    view = open_review(window, media, outs)
    said, real = [], os.replace
    monkeypatch.setattr(window, "problem", lambda message, *_, **k: said.append(message))

    def locked(a, b):
        if str(b).endswith(".srt"):
            raise PermissionError(13, "Permission denied")
        real(a, b)
    monkeypatch.setattr(core.os, "replace", locked)
    _correct(view, 0, "Corrected now.")
    assert not view.save() and view.dirty and "another program" in said[0]
    assert "Corrected now." in outs[2].read_text(encoding="utf-8")
    assert not list(media.parent.glob("*.tmp"))
    monkeypatch.setattr(core.os, "replace", real)
    assert view.save() and "Corrected now." in outs[1].read_text(encoding="utf-8")
    assert not list(media.parent.glob("*other version*"))


def test_notes_added_in_another_program_are_kept(window, finished):
    media, outs = finished
    view = open_review(window, media, outs)
    outs[0].write_text("my own notes", encoding="utf-8")
    _correct(view, 0, "Corrected now.")
    assert view.save()
    copies = list(media.parent.glob("*other version*"))
    assert len(copies) == 1 and copies[0].read_text(encoding="utf-8") == "my own notes"
    assert "Corrected now." in outs[0].read_text(encoding="utf-8")


def test_emptying_a_line_deletes_it(window, finished):
    view = open_review(window, *finished)
    count, second = view.model.rowCount(), view.model.rows[1]["text"]
    _correct(view, 0, "   ")
    pump(seconds=0.1)
    assert view.model.rowCount() == count - 1 and view.model.rows[0]["text"] == second
    view.undo()
    assert view.model.rowCount() == count and not view.dirty


def test_a_new_theme_keeps_the_text_size(window, finished):
    from transcriptor.gui.theme import theme
    media, outs = finished
    review = open_review(window, media, outs)
    review.set_view(22, True)
    mode = theme.mode
    try:
        theme.set_mode("light" if theme.dark else "dark")
        pump(lambda: review.table.font().pixelSize() == 22)
    finally:
        theme.set_mode(mode)
