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
    while other.poll() is None and time.time() < end:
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
