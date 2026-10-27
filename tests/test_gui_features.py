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
        (["txt"], "balanced", "auto", 0, 15, "")
    (tmp_path / "settings.json").write_text("[1, 2]")
    assert config.AppConfig.load().model == "turbo"


def test_quality_presets_and_upgrades(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    fresh = config.AppConfig.load()
    assert (fresh.preset, fresh.model, fresh.quality, fresh.guard) == ("balanced", "turbo", "balanced", True)
    # Settings from 1.1 keep the model and speed they had: the preset follows them.
    (tmp_path / "settings.json").write_text(json.dumps({"model": "large", "quality": "accurate"}))
    assert config.AppConfig.load().preset == "best"
    (tmp_path / "settings.json").write_text(json.dumps({"model": "medium"}))
    old = config.AppConfig.load()
    assert (old.preset, old.model, old.quality) == ("custom", "medium", "accurate")
    # Picking a model by hand keeps a preset only while it still matches.
    old.choose_model("small")
    assert old.preset == "custom"
    old.quality = "fast"
    old.choose_model("small")
    assert old.preset == "fast"
    # Translation runs on Large when Turbo is chosen.
    fresh.task = "translate"
    assert fresh.run_model == "large" and fresh.to_core().model == "large"


def test_settings_panel_updates_the_config(window):
    panel = window.settings_panel
    panel.formats._buttons["srt"].click()
    panel.formats._buttons["txt"].click()
    assert window.cfg.formats == ["srt"]
    panel.formats._buttons["srt"].click()                  # the last format can't be switched off
    assert window.cfg.formats == ["srt"]
    assert panel.custom_box.isHidden()
    panel.preset.set_value("fast", emit=True)
    assert (window.cfg.model, window.cfg.quality) == ("small", "fast")
    assert panel.model.currentData() == "small"
    panel.preset.set_value("custom", emit=True)
    assert not panel.custom_box.isHidden() and window.cfg.model == "small"
    panel.model.setCurrentIndex(panel.model.findData("medium"))
    assert (window.cfg.preset, window.cfg.model) == ("custom", "medium")
    panel.task.set_value("translate", emit=True)
    panel.quality.set_value("fast", emit=True)
    panel.prompt.setText("Lucía")
    panel.prompt.editingFinished.emit()
    panel.guard.setChecked(False)
    s = window.cfg.to_core()
    assert (s.task, s.beam_size, s.prompt, s.model, s.guard) == ("translate", 1, "Lucía", "medium", False)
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
    assert "0:01" not in t.plain() and window.cfg.show_times is False
    window.times_btn.setChecked(True)
    assert "0:01" in t.plain()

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
    assert "only once" in window.transcript.toPlainText()      # shown, but never copied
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
    assert window.settings_btn.text().startswith("Balanced")
    window.settings_panel.preset.set_value("custom", emit=True)
    assert window.settings_btn.text().startswith("Turbo")
    assert core.output_stem(core.Path("a.mp3"), "{name} {model}", model="turbo") == "a Turbo"


def test_copy_takes_only_the_transcript(window):
    t = window.transcript
    t.add_meta("Loading the Medium model…")
    t.add_file("talk.mp3")
    t.add_meta("English (98%)  ·  2m 00s")
    t.add_segment(1.0, "Hello everyone.")
    t.add_result("Saved talk.txt", ok=True)
    assert t.plain() == "0:01   Hello everyone."
    t.add_file("call.m4a")
    t.add_segment(3725.0, "Second file.")
    assert t.plain() == "talk.mp3\n0:01   Hello everyone.\n\ncall.m4a\n1:02:05   Second file."


def test_clicking_a_finished_file_shows_its_transcript(window, media_dir):
    media = media_dir / "a.mp3"
    window.add_paths([media])
    srt = media_dir / "a.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:02,500\nBonjour à tous.\n\n2\n00:00:03,000 --> 00:00:04,000\n"
                   "Ciao!\n", encoding="utf-8")
    window.on_event("file_start", {"media": media, "name": "a.mp3", "index": 0, "total": 1})
    window.transcript.add_segment(1.0, "live text")
    window.on_event("file_done", {"media": media, "path": srt, "paths": [srt]})
    window.queue.selectAll()
    assert window.transcript.showing_file and window.view_title.text() == "Transcript"
    assert window.transcript.plain() == "0:01   Bonjour à tous.\n0:03   Ciao!"
    assert not window.live_btn.isHidden()
    window.show_live()
    assert not window.transcript.showing_file and "live text" in window.transcript.plain()


def test_finished_transcripts_are_read_back_from_any_format(tmp_path):
    a = tmp_path / "a.timestamps.txt"
    a.write_text("[00:01.00 --> 00:02.50] One.\n[61:02.25 --> 61:03.00] Two.\n", encoding="utf-8")
    assert core.read_transcript([a]) == [(1.0, 2.5, "One."), (3662.25, 3663.0, "Two.")]
    v = tmp_path / "a.vtt"
    v.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nLine one\nline two\n", encoding="utf-8")
    assert core.read_transcript([v]) == [(1.0, 2.0, "Line one line two")]
    t = tmp_path / "a.txt"
    t.write_text("First paragraph.\n\nSecond paragraph.\n", encoding="utf-8")
    assert core.read_transcript([t]) == [(-1.0, -1.0, "First paragraph."), (-1.0, -1.0, "Second paragraph.")]
    j = tmp_path / "a.json"
    j.write_text(core.render([(0.5, 1.0, "From JSON.")], "json"), encoding="utf-8")
    assert core.read_transcript([t, j]) == [(0.5, 1.0, "From JSON.")]           # JSON is preferred
    assert core.read_transcript([tmp_path / "missing.srt"]) is None


def test_the_cards_can_be_resized_and_reset(window):
    from PySide6.QtWidgets import QApplication
    window.resize(1200, 760)
    window.show()
    QApplication.processEvents()
    assert abs(window.split.share() - 0.4) < 0.03
    window.split.set_share(0.3)
    window._remember_split()
    assert abs(window.cfg.split - 0.3) < 0.02
    window.split.reset_requested.emit()
    assert abs(window.split.share() - 0.4) < 0.03


def test_taskbar_progress_is_safe_everywhere(window):
    from transcriptor.gui import winfx
    window.taskbar.set(0.5)                                   # a no-op off Windows; must never raise
    window.taskbar.set(0, winfx.TaskbarProgress.INDETERMINATE)
    window.taskbar.clear()


def test_taskbar_com_works_on_windows(window):
    """Runs in CI on the real Windows display: the COM interface must really be created."""
    if sys.platform != "win32" or os.environ.get("QT_QPA_PLATFORM") != "windows":
        pytest.skip("needs the real Windows display")
    window.show()
    from transcriptor.gui import winfx
    bar = winfx.TaskbarProgress(window)
    assert bar._obj, f"ITaskbarList3 could not be created: {bar.error}"
    bar.set(0.4)
    bar.wait()
    assert bar.error is None, bar.error
    bar.set(0, winfx.TaskbarProgress.INDETERMINATE)
    bar.clear()
    bar.wait()
    assert bar.error is None, bar.error


def test_the_whole_window_paints(window, media_dir):
    """Render every widget once (hovered handle included): a paint error fails here, not for users."""
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    window.add_paths(core.find_media_files(media_dir))
    window.resize(1120, 740)
    window.show()
    QApplication.processEvents()
    handle = window.split.handle(1)
    QApplication.sendEvent(handle, QEvent(QEvent.Enter))
    assert not window.grab().isNull()
    window.show_page(1)
    window.open_settings()
    assert not window.grab().isNull()


def test_first_run_welcome(window, tmp_path, monkeypatch):
    from transcriptor.gui.welcome import WelcomeDialog
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    monkeypatch.setattr(config, "config_dir", lambda: fresh)
    assert config.AppConfig.load().is_new                       # no settings file yet
    dlg = WelcomeDialog(window.cfg, window)
    dlg.language.setCurrentIndex(dlg.language.findData("it"))
    dlg.cards["best"].clicked.emit("best")
    dlg.accept()
    assert (window.cfg.language, window.cfg.preset, window.cfg.model) == ("it", "best", "large")
    window.cfg.save()
    assert not config.AppConfig.load().is_new
    skipped = WelcomeDialog(config.AppConfig(), window)
    skipped.reject()                                            # Skip keeps the defaults
    assert skipped.cfg.preset == "balanced" and skipped.cfg.language is None


def test_watched_folder_picks_up_finished_recordings(window, tmp_path, monkeypatch):
    from transcriptor.gui.watcher import FolderWatcher
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "old.mp3").write_bytes(b"x" * 10)
    (inbox / "old.txt").write_text("already transcribed")
    (inbox / "waiting.m4a").write_bytes(b"x" * 10)          # arrived while the app was closed
    (inbox / "notes.docx").write_bytes(b"not media")
    w = FolderWatcher()
    got = []
    w.found.connect(got.extend)
    w.watch(inbox, lambda p: core.has_any_transcript(p))
    assert got == []                                          # seen once: may still be growing
    w.scan()
    assert [p.name for p in got] == ["waiting.m4a"]
    (inbox / "new.wav").write_bytes(b"x" * 5)
    w.scan()
    (inbox / "new.wav").write_bytes(b"x" * 50)                # still being written
    w.scan()
    assert [p.name for p in got] == ["waiting.m4a"]
    w.scan()
    assert [p.name for p in got] == ["waiting.m4a", "new.wav"]
    w.scan()
    assert len(got) == 2                                      # each file only once
    w.watch(None)
    assert not w.active

    # In the window: new recordings join the queue and transcription starts by itself.
    started = []
    monkeypatch.setattr(window, "_launch", lambda: started.append(True))
    window.cfg.watch, window.cfg.watch_dir = True, str(inbox)
    window._refresh_watch()
    assert window.watcher.active and "watching" in window.status_label.text()
    window._on_watched([inbox / "new.wav"])
    assert [it.path.name for it in window.model.items] == ["new.wav"] and started
    assert window._needs_nothing(inbox / "new.wav") and window._needs_nothing(inbox / "old.mp3")


def test_edit_a_finished_transcript_and_save_every_format(window, media_dir):
    media = media_dir / "a.mp3"
    outs = [core.output_path(media, None, f) for f in ("json", "srt", "txt", "docx")]
    segs = [(0.0, 2.0, "Hello there."), (2.5, 5.0, "This is a tset."), (6.0, 8.0, "Goodbye.")]
    words = [[(0.0, 1.0, " Hello"), (1.0, 2.0, " there.")], None, None]
    meta = {"file": "a.mp3", "language": "en"}
    from transcriptor import documents
    for p, fmt in zip(outs[:3], ("json", "srt", "txt"), strict=True):
        p.write_text(core.render(segs, fmt, meta, words), encoding="utf-8")
    outs[3].write_bytes(documents.docx_bytes(core.paragraphs(segs).split("\n\n"), meta))
    assert window.show_transcript_of(media, outs) and not window.edit_btn.isHidden()
    window.edit_transcript()
    assert window.editing and window.editor.model.rowCount() == 3
    assert window.editor.found.words[0][0] == (0.0, 1.0, " Hello")      # word timings came from the JSON
    assert not window.editor.save_btn.isEnabled()
    m = window.editor.model
    assert m.setData(m.index(1, 1), "This is a test.") and window.editor.save_btn.isEnabled()
    assert not m.setData(m.index(1, 0), "9:99")                          # times can't be typed over
    window.editor.save()
    assert not window.editing and window.transcript.showing_file
    for p in outs:                                                       # every format has the fix
        text = " ".join(t for _, _, t in core.load_transcript([p]).segments)
        assert "This is a test." in text and "tset" not in text, p
    reloaded = core.load_transcript([outs[0]])
    assert reloaded.words[0] and reloaded.words[1] is None               # the edited line lost its word timings only


def test_cancelling_edits_asks_first(window, media_dir, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    media = media_dir / "a.mp3"
    out = core.output_path(media, None, "srt")
    out.write_text(core.render([(0.0, 2.0, "One.")], "srt"), encoding="utf-8")
    window.show_transcript_of(media, [out])
    window.edit_transcript()
    window.editor.model.setData(window.editor.model.index(0, 1), "Two.")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    window._escape()
    assert window.editing                                                # kept: the user said no
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    window._escape()
    assert not window.editing and "One." in out.read_text(encoding="utf-8")


def test_player_on_windows(window, tmp_path):
    """Real waveOut calls on Windows: plays, or says plainly that there is no sound output (CI machines)."""
    import time

    from PySide6.QtCore import QCoreApplication

    from test_options import _tone
    from transcriptor.gui import player
    p = player.AudioPlayer()
    problems = []
    p.ready.connect(problems.append)
    if not player.AVAILABLE:
        p.load(tmp_path / "x.wav")
        assert problems == ["Listening is available in the Windows app"]
        return
    p.load(_tone(tmp_path / "tone.wav", secs=3.0))
    deadline = time.time() + 20
    while not problems and time.time() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert problems, "the recording never finished loading"
    if problems[0]:
        assert problems[0] == "No sound output was found", problems[0]
        return
    positions = []
    p.position.connect(positions.append)
    p.play(1.0)
    deadline = time.time() + 2
    while time.time() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    p.close()
    assert positions and positions[-1] > 1.0
