"""The window's pages: the start page, the bar on the left, the Settings sections and their search."""

import pytest

pytest.importorskip("PySide6")

from transcriptor import core, history  # noqa: E402


def names(panel):
    return [k for k, page in panel._pages.items() if not page.isHidden()]


def test_the_start_page_makes_way_for_the_queue(window, media_dir):
    assert window.stage.currentWidget() is window.home and not window.run_btn.isEnabled()
    window.add_paths(core.find_media_files(media_dir))
    assert window.stage.currentWidget() is window.split and window.run_btn.isEnabled()
    window.clear_all()
    assert window.stage.currentWidget() is window.home


def test_the_bar_on_the_left(window):
    window.history_tab.click()
    assert window.pages.currentIndex() == 1 and window.stage.currentWidget() is window.split
    assert window.history_tab.isChecked() and not window.queue_tab.isChecked() and window.foot.isHidden()
    window.ask_tab.click()
    assert window.body.currentWidget() is window.library and window.queue_card.isHidden()
    assert window.ask_tab.isChecked() and not window.history_tab.isChecked()
    window.settings_btn.click()
    window.settings_btn.click()                                  # a second click changes nothing
    assert window.stage.currentWidget() is window.settings_panel and window.settings_btn.isChecked()
    window._escape()
    assert window.body.currentWidget() is window.library and window.ask_tab.isChecked()
    window.queue_tab.click()
    assert window.stage.currentWidget() is window.home and window.queue_tab.isChecked()
    assert not window.queue_card.isHidden()


def test_settings_sections_and_search(window):
    panel = window.settings_panel
    window.open_settings("assistant")
    assert names(panel) == ["assistant"]
    panel.search.setText("noise")
    assert names(panel) == ["accuracy"] and panel.prompt.parentWidget().isHidden()
    panel.search.setText("theme")
    assert names(panel) == ["appearance"]
    panel.search.setText("zebra")
    assert names(panel) == [] and not panel.nothing.isHidden()
    panel.search.setText("")
    assert names(panel) == ["assistant"] and panel.nothing.isHidden()
    panel.search.setText("model")
    assert panel.custom_box.isHidden()                           # it doesn't apply, so it isn't found
    panel.preset.set_value("custom", emit=True)
    panel.show_section("transcription")
    assert not panel.custom_box.isHidden() and panel.search.text() == ""


def test_the_choices_beside_start_change_the_settings(window):
    def pick(choice, text):
        menu = choice.build_menu()
        next(a for a in menu.actions() if a.text().startswith(text)).trigger()
    pick(window.quality_choice, "Fast")
    pick(window.language_choice, "Spanish")
    pick(window.format_choice, "SRT")
    assert window.cfg.preset == "fast" and window.cfg.language == "es" and window.cfg.formats == ["txt", "srt"]
    assert window.language_choice.text() == "Spanish" and window.format_choice.text() == "TXT + SRT"
    pick(window.language_choice, "All languages")
    assert window.in_settings and window.settings_panel.section == "transcription"


def test_a_recent_transcript_opens_from_the_start_page(window, media_dir):
    media = media_dir / "a.mp3"
    out = core.output_path(media, None, "txt")
    out.write_text("Hello there.", encoding="utf-8")
    history.add(history.Entry(media=str(media), outputs=[str(out)]))
    window.home.refresh()
    assert [row.text() for row in window.home._made] == ["a"]
    window.home._made[0].click()
    assert window.reviewing and window.shown[0] == media and window.history_tab.isChecked()


def test_a_second_start_hands_its_files_to_the_open_window(window, media_dir, monkeypatch):
    import os
    import subprocess
    import sys
    import time

    from PySide6.QtCore import QCoreApplication

    from transcriptor.gui import single
    monkeypatch.setattr(single, "config_dir", lambda: media_dir)
    assert not single.hand_over([])                              # nobody there yet
    listener = single.Listener()
    listener.opened.connect(window.opened_again)
    window._go(1)
    code = ("import sys; from PySide6.QtCore import QCoreApplication; app = QCoreApplication([]); "
            "from transcriptor.gui import single; sys.exit(0 if single.hand_over(sys.argv[1:]) else 3)")
    env = {**os.environ, "TRANSCRIPTOR_CONFIG_DIR": str(media_dir),
           "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    other = subprocess.Popen([sys.executable, "-c", code, str(media_dir / "a.mp3")], env=env)
    end = time.time() + 30
    while (other.poll() is None or not window.model.items) and time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)
    listener.close()
    assert other.returncode == 0 and [it.path.name for it in window.model.items] == ["a.mp3"]
    assert window.pages.currentIndex() == 0


def test_no_internet_is_not_shown_as_a_crash(window, media_dir):
    window.add_paths(core.find_media_files(media_dir))
    window.on_event("no_model", {"message": "Check your internet connection"})
    assert getattr(window, "_popup", None) is None and window._retry_box.isVisible()
    assert "internet" in window._retry_box.text()
    window._retry_box.close()


def _finish(window, media):
    out = media.with_suffix(".txt")
    out.write_text("Hello there.\n", encoding="utf-8")
    window.on_event("file_start", {"media": media, "name": media.name, "index": 0, "total": 1})
    window.on_event("file_done", {"media": media, "path": out, "paths": [out]})
    return out


def test_start_leaves_finished_files_alone(window, media_dir, monkeypatch):
    launched = []
    monkeypatch.setattr(window.runner, "start", lambda settings, jobs: launched.append(window.model.pending_paths()))
    a, b = media_dir / "a.mp3", media_dir / "b.wav"
    window.add_paths([a])
    window.start()
    _finish(window, a)
    window.add_paths([b])
    window.start()
    first = window.model.find(a)
    assert launched[-1] == [b] and first.status == "done" and first.outputs
    assert window._run_counts() == (1, 0)                       # the bar is about this run only
    window.model.find(b).status = "done"
    count = len(launched)
    window.start()
    assert len(launched) == count                               # nothing left to do
    window.cfg.formats = ["txt", "srt"]
    window.start()
    assert set(launched[-1]) == {a, b}                          # another format was asked for


def test_a_finished_file_offers_to_open(window, media_dir):
    a = media_dir / "a.mp3"
    window.add_paths([a])
    window.cfg.notify = False                                   # as when the window is in front
    out = _finish(window, a)
    window.on_event("done", {"stopped": False, "succeeded": 1})
    assert "a" in window.toast._text.text() and not window.toast._action.isHidden()
    window.toast._action.click()
    assert window.reviewing and window.shown == (a, [out])


def test_transcribing_again_shows_the_new_text(window, media_dir):
    a = media_dir / "a.mp3"
    window.add_paths([a])
    out = _finish(window, a)
    window.show_transcript_of(a, [out])
    out.write_text("Quite different now.\n", encoding="utf-8")
    window.on_event("file_done", {"media": a, "path": out, "paths": [out]})
    assert window.review.model.rows[0]["text"] == "Quite different now."


def test_ctrl_enter_does_nothing_while_typing(window, media_dir, monkeypatch):
    pressed = []
    monkeypatch.setattr(window, "on_run_clicked", lambda: pressed.append(1))
    window.add_paths([media_dir / "a.mp3"])
    window.show()
    window._run_by_key()
    window.open_settings()
    window._run_by_key()
    assert pressed == [1]


def test_escape_clears_the_settings_search_first(window):
    window.open_settings()
    window.settings_panel.search.setText("lang")
    window._escape()
    assert window.in_settings and not window.settings_panel.search.text()
    window._escape()
    assert not window.in_settings


def test_a_recent_transcript_opens_even_when_the_library_is_filtered(window, media_dir):
    a = media_dir / "a.mp3"
    out = media_dir / "a.txt"
    out.write_text("Hello there.\n", encoding="utf-8")
    entry = history.add(history.Entry(media=str(a), outputs=[str(out)]))
    window.refresh_history()
    window.history_search.setText("zzz")
    window._search_soon.timeout.emit()
    window._open_recent(entry)
    assert window.reviewing and window.shown[0] == a


def test_every_accent_and_speaker_colour_can_be_read():
    from PySide6.QtGui import QColor

    from transcriptor.gui import theme, widgets
    for dark in (False, True):
        for value, _ in widgets.ACCENT_CHOICES[1:]:
            t = theme.make_tokens(dark, QColor(value))
            assert theme.contrast(t.accent_qcolor, QColor(t.surface)) >= 4.5, (value, dark)
            assert theme.contrast(t.accent_qcolor, QColor(t.on_accent)) >= 4.5, (value, dark)
        for who in range(1, 9):
            assert theme.contrast(theme.speaker_color(who, dark), QColor(t.surface)) >= 4.5, (who, dark)


def test_buttons_with_only_a_picture_have_names(window):
    from PySide6.QtWidgets import QLineEdit

    from transcriptor.gui.widgets import IconButton
    asks = window.review.voice_bar                         # its buttons get their words with the question
    nameless = [b.toolTip() or b._icon_name for b in window.findChildren(IconButton)
                if not b.text() and not b.accessibleName() and not b.isHidden() and b is not window.review.banner_btn
                and not asks.isAncestorOf(b)]
    assert not nameless
    assert not [f for f in window.findChildren(QLineEdit) if f.placeholderText() and not f.accessibleName()]


def test_persian_lines_keep_to_the_right(window, media_dir):
    out = media_dir / "a.srt"
    out.write_text("1\n00:00:00,000 --> 00:00:02,000\nسلام دوستان\n\n2\n00:00:02,000 --> 00:00:04,000\nHello friends\n",
                   encoding="utf-8")
    window.show()
    window.show_transcript_of(media_dir / "a.mp3", [out])
    d, wide = window.review.text_delegate, 1400
    x, room = d._box(0, wide, "سلام دوستان")
    layout, _ = d.layouts.make("سلام دوستان", room)
    line = layout.lineAt(0)
    assert x + line.naturalTextRect().right() > wide - 30               # against the right-hand side
    x, room = d._box(0, wide, "Hello friends")
    assert x < 20 and room < 1000                                       # and no line is a metre long


def test_pasting_a_file_adds_it(window, media_dir):
    from PySide6.QtCore import QMimeData, QUrl
    from PySide6.QtGui import QGuiApplication
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(media_dir / "a.mp3"))])
    QGuiApplication.clipboard().setMimeData(data)
    window.paste()
    QGuiApplication.clipboard().clear()                         # not left for Qt to delete at exit
    assert [it.path.name for it in window.model.items] == ["a.mp3"]


def test_the_shortcuts_page_opens(window):
    from transcriptor.gui.shortcuts import ShortcutsDialog
    ShortcutsDialog(window).show()
