"""Details of the window that were wrong once: what it says after a failure, places kept in lists,
keyboard use, long names, colours that can be read, and nothing that makes it stand still."""

import os
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from transcriptor import core, history
from transcriptor.gui import queue as Q
from transcriptor.gui import theme as themes
from transcriptor.gui import widgets
from transcriptor.gui.widgets import ElidedLabel, Toast

LONG = "Interview with the head of the intensive care department about working nights, part 2 of 3 (final) 2026-03-14"


def pump(until, seconds=5.0):
    """Let the window work until something is true: returns whether it became so."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if until():
            return True
        time.sleep(0.005)
    return False


def library(folder, n, text="the cell divides"):
    entries = []
    for i in range(n):
        out = folder / f"talk {i}.txt"
        out.write_text(f"{text} {i}", encoding="utf-8")
        entries.append(history.add(history.Entry(media=str(folder / f"talk {i}.mp3"), outputs=[str(out)],
                                                 finished=time.time() - i)))
    return entries


def pick(window, *ids):
    view, model = window.history.view, window.history.model
    view.clearSelection()
    for row in range(model.rowCount()):
        if (e := model.entry_at(row)) and e.id in ids:
            view.selectionModel().select(model.index(row), view.selectionModel().SelectionFlag.Select)


# -- what a failure looks like ------------------------------------------------------------------- #
def failed_run(window, media_dir, monkeypatch):
    window.add_paths([media_dir / "a.mp3"])
    monkeypatch.setattr(window, "problem", lambda *a: None)
    window.on_event("file_error", {"media": media_dir / "a.mp3", "name": "a.mp3", "message": "damaged"})
    window.on_event("done", {"stopped": False, "succeeded": 0})
    window._update_run_label()


def test_a_run_with_a_failed_file_says_so(window, media_dir, monkeypatch):
    failed_run(window, media_dir, monkeypatch)
    assert "1 file failed" in window.status_label.text()
    assert window.run_btn.text() == "Try again"
    window._idle_status()
    assert "ready" not in window.status_label.text() and "failed" in window.status_label.text()


def test_a_failed_file_can_be_tried_again_from_its_menu(window, media_dir, monkeypatch):
    failed_run(window, media_dir, monkeypatch)
    started = []
    monkeypatch.setattr(window, "start", lambda: started.append(window.model.items[0].status))
    monkeypatch.setattr(window.item_menu, "exec", lambda *a: None)
    window.queue.setCurrentIndex(window.model.index(0))
    window._show_item_menu(QPoint())
    assert window.act_again.isVisible()
    window.act_again.trigger()
    assert started == [Q.PENDING]


def test_clear_finished_keeps_failed_files(window, media_dir, monkeypatch):
    failed_run(window, media_dir, monkeypatch)
    window.add_paths([media_dir / "b.wav"])
    window.model.items[1].status = Q.DONE
    window.clear_finished()
    assert [it.status for it in window.model.items] == [Q.ERROR]


def test_the_queue_has_no_menu_when_nothing_is_selected(window, media_dir, monkeypatch):
    shown = []
    monkeypatch.setattr(window.item_menu, "exec", lambda *a: shown.append(1))
    window._show_item_menu(QPoint())
    assert not shown


# -- places kept --------------------------------------------------------------------------------- #
def test_the_library_keeps_the_selection_when_it_fills_anew(window, tmp_path):
    entries = library(tmp_path, 5)
    window.show_page(1)
    pick(window, entries[2].id)
    window.history.tag_selected("exam")
    assert [e.id for e in window.history.selected()] == [entries[2].id]
    window.refresh_history()                                  # another file finished
    assert [e.id for e in window.history.selected()] == [entries[2].id]
    assert not window.history.actions.isHidden()


def test_removing_from_the_library_can_be_undone(window, tmp_path):
    entries = library(tmp_path, 4)
    entries[1].tags = ["exam"]
    history.update(entries[1])
    window.show_page(1)
    pick(window, entries[1].id)
    assert window.reviewing
    window.history.remove_selected()
    assert len(history.load()) == 3 and not window.reviewing
    row = window.history.view.currentIndex().row()
    assert window.history.model.entry_at(row).id == entries[2].id           # the arrows go on from here
    assert window.toast._action.text() == "Undo"
    window.toast._action.click()
    assert [e.id for e in history.load()] == [e.id for e in entries]
    assert history.load()[1].tags == ["exam"]


def test_the_queue_keeps_its_place(window, media_dir):
    window.add_paths([media_dir / f"{i}.wav" for i in range(6)])
    window.queue.setCurrentIndex(window.model.index(2))
    window.remove_selected()
    assert window.queue.currentIndex().row() == 2 and not window.queue.selected_items()
    window.queue.setCurrentIndex(window.model.index(1))
    window._move("down")
    assert window.queue.currentIndex().row() == 2
    assert [it.path.name for it in window.queue.selected_items()] == ["1.wav"]


def test_browsing_search_results_with_the_arrows(window, tmp_path):
    library(tmp_path, 3)
    window.show()
    window.activateWindow()
    window.show_page(1)
    window.history.model.set_query("divides")
    window.history.view.setCurrentIndex(window.history.model.index(1))
    assert window.reviewing and not window.find_bar.isHidden()
    assert window.focusWidget() is window.history.view         # not in the Find field
    window.show_live()
    assert window.find_bar.isHidden()                          # the search opened it, not the user


# -- searching does not stop the window ------------------------------------------------------------ #
def test_a_large_library_is_searched_in_the_background(window, tmp_path, monkeypatch):
    library(tmp_path, 40)
    history._texts.clear()
    real, on = history.text_of, []

    def slow(entry):
        on.append(threading.current_thread() is threading.main_thread())
        time.sleep(0.08)
        return real(entry)
    monkeypatch.setattr(history, "text_of", slow)
    model = window.history.model
    model.reload()
    t = time.monotonic()
    model.set_query("divides")
    assert time.monotonic() - t < 1.6 and model.unread          # 40 files take 3.2 s
    assert pump(lambda: not model.unread, 30)
    assert len([1 for kind, _ in model.rows if kind == "entry"]) == 40
    assert on.count(True) < 10 and on.count(False) > 25


def test_the_words_found_are_shown_on_one_line():
    assert history.snippet("one two\nthree four", "two") == "one two three four"


def test_heights_of_a_long_transcript_are_worked_out_once(window, tmp_path, monkeypatch):
    out = tmp_path / "long.txt"
    segs = [(i * 2.0, i * 2 + 1.9, f"line {i} " + "word " * (i % 40)) for i in range(400)]
    out.write_text("\n".join(s[2] for s in segs), encoding="utf-8")
    core.write_review(tmp_path / "long.mp3", segs, None, None, {"file": "long.mp3"}, [out])
    window.show()
    assert window.show_transcript_of(tmp_path / "long.mp3", [out])
    table = window.review.table
    pump(lambda: False, 0.2)
    least = table.verticalHeader().minimumSectionSize()
    assert all(table.rowHeight(r) == max(table.sizeHintForRow(r), least) for r in range(400))    # as Qt would
    made = []
    real = window.review.text_delegate.layouts.make
    monkeypatch.setattr(window.review.text_delegate.layouts, "make", lambda *a: made.append(1) or real(*a))
    table.resizeRowsToContents()
    assert not made


# -- long names ---------------------------------------------------------------------------------- #
def test_a_shortened_label_fits_and_tells_the_rest(qapp):
    lb = ElidedLabel(LONG)
    lb.setContentsMargins(20, 0, 0, 0)
    lb.resize(200, 20)
    lb.show()
    shown = super(ElidedLabel, lb).text()
    assert "…" in shown and lb.fontMetrics().horizontalAdvance(shown) <= 180
    assert lb.toolTip() == LONG
    lb.setText("short")
    assert lb.toolTip() == ""
    lb.setToolTip("its own")
    lb.setText(LONG)
    assert lb.toolTip() == "its own"
    lb.close()


@pytest.mark.parametrize("text", [f"“{LONG}” is ready", "x" * 400, "Short"])
def test_a_message_never_leaves_the_window(window, text):
    window.resize(940, 620)
    window.show()
    toast: Toast = window.toast
    toast.show_message(text, "ok", 9000, ("Open", lambda: None))
    pump(lambda: False, 0.05)
    assert toast.x() >= 0 and toast.geometry().right() <= window.width()
    assert toast._text.text().strip("\u200e")[:3] == text[:3]
    assert toast._text.height() >= toast._text.heightForWidth(toast._text.width())
    button = toast._action
    assert not button.isHidden() and button.geometry().right() <= toast.width()


def real_letters():
    """Widths mean nothing where there are no fonts (Qt's offscreen platform on Windows). CI also runs these
    tests on the real Windows display."""
    from transcriptor.gui.theme import pick_font_family
    if pick_font_family() == "Sans Serif":
        if os.environ.get("REQUIRE_REAL_FONTS"):
            pytest.fail("no real UI font found, but this run must check the layout with one")
        pytest.skip("no real UI font on this display platform")


def test_the_library_buttons_fit_the_narrowest_list(window, tmp_path):
    real_letters()
    entries = library(tmp_path, 2)
    window.resize(window.minimumSize())
    window.show()
    window.show_page(1)
    pick(window, entries[0].id)
    pump(lambda: False, 0.05)
    for b in (window.history.open_btn, window.history.out_btn, window.history.in_btn):
        assert b.width() >= b.sizeHint().width(), b.text()


# -- keyboard, screen readers, colours ------------------------------------------------------------- #
def test_enter_in_the_models_window_changes_nothing(window):
    from transcriptor.gui.models_dialog import ModelsDialog
    dialog = ModelsDialog(window.cfg, window.downloads, None, window)
    before = window.cfg.model
    dialog.show()
    pump(lambda: False, 0.05)
    QTest.keyClick(dialog, Qt.Key_Return)
    assert window.cfg.model == before and not dialog.isVisible()


def test_rows_say_their_state_in_words(window, media_dir):
    window.add_paths([media_dir / "a.mp3"])
    it, index = window.model.items[0], window.model.index(0)
    assert index.data(Qt.AccessibleTextRole) == "a.mp3, waiting"
    it.status, it.note = Q.ERROR, "damaged"
    assert index.data(Qt.AccessibleTextRole) == "a.mp3, failed: damaged"
    assert window.queue.accessibleName() and window.history.view.accessibleName() and window.transcript.accessibleName()


def test_the_listen_button_cools_down_when_the_mouse_leaves(window):
    window.queue._hot_row = 3
    window.queue.leaveEvent(QEvent(QEvent.Leave))
    assert window.queue._hot_row == -1


def over(c, bg):
    a, b = c.alphaF(), QColor(bg)
    return QColor(*(round(x * a + y * (1 - a)) for x, y in zip((c.red(), c.green(), c.blue()),
                                                              (b.red(), b.green(), b.blue()), strict=True)))


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("accent", [v for v, _name in widgets.ACCENT_CHOICES if v.startswith("#")])
def test_text_and_focus_rings_can_be_seen(dark, accent):
    t, see = themes.make_tokens(dark, QColor(accent)), themes.contrast
    selected = over(t.accent_soft, t.surface)
    for back in (t.window, t.surface, t.surface_alt, t.sunken, t.raised, over(t.row_hover, t.surface)):
        assert see(QColor(t.text3), QColor(back)) >= 4.5
    for ink in (t.text, t.text2, t.success, t.error, t.warning):
        assert see(QColor(ink), selected) >= 4.5, ink
    assert see(t.accent_ring, QColor(t.window)) >= 3 and see(t.accent_ring, QColor(t.surface)) >= 3
    assert see(QColor(t.record), QColor(t.surface)) >= 3
    assert see(QColor(t.accent), QColor(t.surface_alt)) >= 4.5                # links on a banner
    assert see(QColor("#FFFFFF"), QColor(t.danger_hover)) >= 4.5


def test_menu_icons_follow_the_theme(window):
    def inks():
        window.item_menu.aboutToShow.emit()
        acts = [a for a in window.item_menu.actions() if not a.icon().isNull()]
        images = [a.icon().pixmap(16, 16).toImage() for a in acts]
        return [max((im.pixelColor(x, y) for x in range(im.width()) for y in range(im.height())),
                    key=lambda c: c.alpha()).lightness() for im in images]
    themes.theme.set_mode("light")
    light = inks()
    themes.theme.set_mode("dark")
    dark = inks()
    themes.theme.set_mode("light")
    assert len(light) > 8 and max(light) < 128 < min(dark)


def test_the_shortcuts_page_fits_a_small_laptop(window):
    real_letters()
    from transcriptor.gui.shortcuts import ShortcutsDialog
    size = ShortcutsDialog(window).sizeHint()
    assert size.width() <= 900 and size.height() <= 620


# -- export ---------------------------------------------------------------------------------------- #
def test_export_asks_before_replacing_a_file(window, tmp_path, monkeypatch):
    from transcriptor.gui.export_dialog import ExportDialog, Source
    mine = tmp_path / "talk.docx"
    mine.write_text("edited by hand", encoding="utf-8")
    asked, answer = [], [QMessageBox.No]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or answer[0])
    dialog = ExportDialog(Source([(0, 1, "hello")], media=tmp_path / "talk.mp3"), window)
    dialog.export()
    assert "talk.docx" in asked[0] and dialog.worker is None and mine.read_text(encoding="utf-8") == "edited by hand"
    answer[0] = QMessageBox.Yes
    dialog.export()
    assert pump(lambda: dialog.worker is None, 10) and dialog.saved == mine
    dialog.export()                                            # its own file, just made: no question
    assert pump(lambda: dialog.worker is None, 10) and len(asked) == 2


def test_a_long_name_does_not_crowd_the_export_window(window, tmp_path):
    from transcriptor.gui.export_dialog import ExportDialog, Source
    dialog = ExportDialog(Source([(0, 1, "hello")], media=tmp_path / f"{LONG}.mp3"), window)
    dialog.show()
    pump(lambda: False, 0.05)
    head = next(w for w in dialog.findChildren(widgets.QLabel) if w.text() == "Save as")
    assert head.y() > dialog.list.geometry().bottom()
    dialog.close()
