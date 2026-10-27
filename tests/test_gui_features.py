"""Settings, transcript tools, model manager and the frozen-app safeguards."""

import json
import os
import sys
from pathlib import Path

import pytest

from transcriptor import config, core


def test_settings_from_1_0_are_migrated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    (tmp_path / "settings.json").write_text(json.dumps({"model": "small", "format": "srt", "vad": True}))
    cfg = config.AppConfig.load()
    assert cfg.formats == ["srt"] and cfg.model == "small" and cfg.vad
    assert cfg.to_core().all_formats == ["srt"]


def test_bad_values_fall_back_to_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    (tmp_path / "settings.json").write_text(json.dumps(
        {"formats": ["nope"], "quality": "x", "device": "tpu", "threads": -3, "font_size": 99, "prompt": 5}))
    cfg = config.AppConfig.load()
    assert (cfg.formats, cfg.quality, cfg.device, cfg.threads, cfg.font_size, cfg.prompt) == \
        (["txt"], "accurate", "auto", 0, 15, "")
    (tmp_path / "settings.json").write_text("[1, 2]")
    assert config.AppConfig.load().model == "medium"


def test_settings_panel_updates_the_config(window):
    panel = window.settings_panel
    panel.formats._buttons["srt"].click()
    panel.formats._buttons["txt"].click()
    assert window.cfg.formats == ["srt"]
    panel.formats._buttons["srt"].click()                  # the last format can't be switched off
    assert window.cfg.formats == ["srt"]
    panel.task.set_value("translate", emit=True)
    panel.quality.set_value("fast", emit=True)
    panel.prompt.setText("Rahimi")
    panel.prompt.editingFinished.emit()
    s = window.cfg.to_core()
    assert (s.task, s.beam_size, s.prompt) == ("translate", 1, "Rahimi")
    assert "English" in window.settings_btn.text() and "SRT" in window.settings_btn.text()
    saved = json.loads((config.config_dir() / "settings.json").read_text())
    assert saved["formats"] == ["srt"] and saved["task"] == "translate"


def test_settings_are_locked_while_running(window):
    window.settings_panel.set_locked(True)
    assert not window.settings_panel.formats.isEnabled() and not window.settings_panel.manage.isEnabled()
    window.settings_panel.set_locked(False)
    assert window.settings_panel.formats.isEnabled()


def test_transcript_find_zoom_and_timestamps(window):
    t = window.transcript
    t.add_segment(1.0, "Signal processing is fun.")
    t.add_segment(5.0, "More about the signal later.")
    window.open_find()
    window.find_edit.setText("signal")
    assert window.find_count.text() == "1 of 2"
    window._find(next_match=True)
    assert window.find_count.text() == "2 of 2"
    window.find_edit.setText("zebra")
    assert window.find_count.text() == "No matches"
    window.close_find()

    window.times_btn.setChecked(False)
    assert "00:01" not in t.plain() and window.cfg.show_times is False
    window.times_btn.setChecked(True)
    assert "00:01" in t.plain()

    t.zoom(3)
    assert window.cfg.font_size == 18 and t.font_px == 18
    t.zoom(0)
    assert window.cfg.font_size == 15


def test_download_progress_is_shown(window):
    window.runner._thread = type("T", (), {"is_alive": lambda s: True})()
    window.on_event("loading", {"model": "small"})
    window.on_event("download", {"model": "small", "done": 50 << 20, "total": 200 << 20})
    assert "Downloading the Small model" in window.status_label.text()
    assert window.stats_label.text() == "25%" and window.bar.value() == 250
    assert "only once" in window.transcript.plain()
    window.runner._thread = None


def test_finished_files_can_be_opened(window, media_dir, monkeypatch):
    from transcriptor.gui import main_window
    opened = []
    monkeypatch.setattr(main_window.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    media = media_dir / "a.mp3"
    window.add_paths([media])
    out = media_dir / "a.srt"
    out.write_text("1")
    window.on_event("file_start", {"media": media, "name": "a.mp3", "index": 0, "total": 1})
    window.on_event("file_done", {"media": media, "path": out, "paths": [out]})
    window.open_transcript(window.model.items[0])
    assert [Path(p) for p in opened] == [out]


def test_models_dialog_lists_models_and_switches(window, tmp_path, monkeypatch):
    from transcriptor.gui.models_dialog import ModelsDialog
    window.cfg.models_dir = str(tmp_path / "models")
    d = tmp_path / "models" / "base"
    d.mkdir(parents=True)
    for f in ("config.json", "model.bin", "tokenizer.json"):
        (d / f).write_text("x")
    dlg = ModelsDialog(window.cfg, window.downloads, None, window)
    dlg.model_chosen.connect(window._on_model_chosen)
    assert set(dlg.rows) == set(core.MODEL_NAMES)
    assert "On this computer" in dlg.rows["base"].state.text()
    assert "Not downloaded" in dlg.rows["large"].state.text()
    dlg.use("base")
    assert window.cfg.model == "base" and window.settings_panel.model.currentData() == "base"
    monkeypatch.setattr("transcriptor.gui.models_dialog.QMessageBox.question",
                        lambda *a, **k: dlg_yes())
    dlg.delete("base")
    assert not core.is_downloaded("base", tmp_path / "models")
    dlg.close()


def dlg_yes():
    from PySide6.QtWidgets import QMessageBox
    return QMessageBox.Yes


def test_windowed_exe_gets_a_log_instead_of_no_stdio(tmp_path, monkeypatch):
    """The 1.0 .exe crashed because a windowed app has no stdout/stderr."""
    from transcriptor.gui import app
    monkeypatch.setattr(app, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    try:
        app.ensure_stdio()
        print("hello from a windowed app")
        sys.stderr.write("progress bar\n")
        sys.stderr.flush()
        text = (tmp_path / "transcriptor.log").read_text(encoding="utf-8")
        assert "hello from a windowed app" in text and "progress bar" in text
    finally:
        import faulthandler
        faulthandler.disable()
        app._log_file.close()


def test_self_test_passes_with_a_working_engine(tmp_path, monkeypatch, fake_engine):
    from transcriptor.gui import app
    monkeypatch.setattr(core, "Engine", fake_engine)
    report = tmp_path / "report.txt"
    assert app.self_test(["x", "--self-test", "--report", str(report)]) == 0
    text = report.read_text(encoding="utf-8")
    assert "PASS" in text and "self test.json: ok" in text


def test_self_test_reports_failures(tmp_path, monkeypatch, fake_engine):
    from transcriptor.gui import app

    class Broken(fake_engine):
        def load(self, name, **options):
            raise RuntimeError("Could not download the 'tiny' model: no network")

    monkeypatch.setattr(core, "Engine", Broken)
    report = tmp_path / "report.txt"
    assert app.self_test(["x", "--self-test", "--report", str(report)]) == 1
    assert "no network" in report.read_text(encoding="utf-8")


def test_files_passed_on_the_command_line_are_queued(media_dir):
    found = core.find_media_in([media_dir, media_dir / "a.mp3", Path("missing.mp3")])
    assert sorted(p.name for p in found) == ["a.mp3", "a.mp3", "b.wav", "c.mp4"]


def test_language_list_matches_whisper():
    """Every language offered must be one Whisper accepts (an unknown code fails every file)."""
    from faster_whisper.tokenizer import _LANGUAGE_CODES

    from transcriptor.gui.settings_panel import LANGUAGES, TOP_LANGUAGES
    codes = [c for _, c in LANGUAGES if c]
    assert set(codes) == set(_LANGUAGE_CODES) and len(codes) == len(set(codes))
    assert LANGUAGES[0] == ("Auto-detect", None) and LANGUAGES[TOP_LANGUAGES - 1][1] == "tr"


def test_stopping_a_download_says_so(window):
    window.runner._thread = type("T", (), {"is_alive": lambda s: True})()
    window.on_event("loading", {"model": "small"})
    window.on_event("download", {"model": "small", "done": 1 << 20, "total": 200 << 20})
    window.on_event("done", {"succeeded": 0, "total": 1, "elapsed": 1.0, "stopped": True})
    assert "Download paused" in window.status_label.text()
    window.runner._thread = None


def test_bold_selected_labels_fit_their_buttons(window):
    """Selected chips and segments turn bold; the bold label must not spill over the edges,
    and no row may be wider than the panel. Checked with the font the app picks on this
    system (Segoe UI on Windows) and, where installed, the wider DejaVu Sans."""
    from PySide6.QtGui import QFontDatabase

    from transcriptor.gui.theme import pick_font_family, theme
    if pick_font_family() == "Sans Serif":
        # e.g. Qt's offscreen platform on Windows, which has no fonts: text is measured with a
        # placeholder twice as wide as real text. CI runs this test on the real Windows display.
        if os.environ.get("REQUIRE_REAL_FONTS"):
            pytest.fail("no real UI font found, but this run must check the layout with one")
        pytest.skip("no real UI font on this display platform")
    fonts = [pick_font_family()] + (["DejaVu Sans"] if "DejaVu Sans" in QFontDatabase.families() else [])
    for family in fonts:
        theme.font_family = family
        theme.apply()
        _check_settings_fit(window)


def _check_settings_fit(window):
    from PySide6.QtGui import QFont, QFontMetrics
    from PySide6.QtWidgets import QApplication

    from transcriptor.gui.widgets import BOLD_WHEN_CHECKED, IconButton
    panel = window.settings_panel
    panel.formats.set_values(core.FORMAT_KEYS)
    window.resize(1120, 740)
    window.show()
    window.open_settings()
    QApplication.processEvents()
    viewport = panel.content.parentWidget()
    if panel.content.width() > viewport.width():
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QWidget
        wide = sorted({(w.metaObject().className(), getattr(w, "text", lambda: "")(),
                        w.mapTo(panel.content, QPoint(w.width(), 0)).x(), w.minimumSizeHint().width())
                       for w in panel.content.findChildren(QWidget)
                       if w.isVisible() and w.mapTo(panel.content, QPoint(w.width(), 0)).x() > viewport.width()},
                      key=lambda t: -t[3])
        raise AssertionError(f"settings {panel.content.width()} px wide in a {viewport.width()} px panel; "
                             f"font {panel.font().family()}; sticking out: {wide[:12]}")
    buttons = [b for b in panel.findChildren(IconButton) if b.property("variant") in BOLD_WHEN_CHECKED]
    assert len(buttons) >= 5 + 3 + 3 + 2 + 4                  # formats, theme, quality, result, text size
    for b in buttons:
        bold = QFont(b.font())
        bold.setWeight(QFont.DemiBold)
        icon = b.iconSize().width() + 4 if not b.icon().isNull() else 0
        needed = QFontMetrics(bold).horizontalAdvance(b.text()) + icon + 2 * 10   # side padding
        assert needed <= b.width(), (b.text(), needed, b.width())


def test_model_names_are_capitalized(window):
    panel = window.settings_panel
    assert [panel.model.itemText(i) for i in range(panel.model.count())] == \
        ["Tiny", "Base", "Small", "Medium", "Turbo", "Large"]
    assert window.settings_btn.text().startswith("Medium")
    assert core.output_stem(core.Path("a.mp3"), "{name} {model}", model="turbo") == "a Turbo"
