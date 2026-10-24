"""Configuration, CLI and GUI smoke tests (the GUI runs on Qt's offscreen platform)."""



from transcriptor import cli, config, core


def test_config_roundtrip_and_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    cfg = config.AppConfig(model="small", language="fa", theme="dark", accent="#7C4DFF")
    cfg.save()
    loaded = config.AppConfig.load()
    assert (loaded.model, loaded.language, loaded.theme, loaded.accent) == ("small", "fa", "dark", "#7C4DFF")

    (tmp_path / "settings.json").write_text('{"model": "nope", "theme": "neon", "junk": 1}')
    bad = config.AppConfig.load()
    assert bad.model == "medium" and bad.theme == "system"


def test_config_survives_corrupt_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    (tmp_path / "settings.json").write_text("{not json")
    assert config.AppConfig.load().model == "medium"


def test_cli_collects_files_and_folders(media_dir):
    found = cli.collect_files([media_dir, media_dir / "a.mp3"], recursive=False)
    assert [f.name for f in found] == ["a.mp3", "b.wav", "c.mp4"]        # de-duplicated
    assert cli.collect_files([media_dir / "notes.txt"], False) == []


def test_cli_runs_end_to_end_with_fake_engine(media_dir, monkeypatch, fake_engine, capsys):
    monkeypatch.setattr(core, "Engine", fake_engine)
    assert cli.main([str(media_dir), "-f", "srt", "-q"]) == 0
    assert (media_dir / "a.srt").read_text(encoding="utf-8").startswith("1\n00:00:00,000")
    assert "Finished" in capsys.readouterr().out


def test_gui_queue_management(window, media_dir):
    files = core.find_media_files(media_dir)
    assert window.add_paths(files) == 3
    assert window.add_paths(files) == 0                     # no duplicates
    model = window.model
    window.queue.selectAll()
    assert len(window.queue.selected_items()) == 3
    model.move([model.items[2]], 0)                         # move c to the front
    assert [it.path.name for it in model.items] == ["c.mp4", "a.mp3", "b.wav"]
    model.remove([model.items[0]])
    assert len(model.items) == 2 and "2 files" in window.count_label.text()


def test_gui_cannot_move_above_running_item(window, media_dir):
    from transcriptor.gui import queue as Q
    window.add_paths(core.find_media_files(media_dir))
    items = window.model.items
    items[0].status = Q.RUNNING
    window.model.move([items[2]], 0)
    assert window.model.items[0].status == Q.RUNNING        # running file stays first


def test_gui_theme_switch_applies(window):
    from transcriptor.gui.theme import theme
    theme.set_mode("dark")
    assert theme.dark and theme.t.window == "#202020"
    theme.set_mode("light")
    assert not theme.dark


def test_gui_rtl_text_gets_rtl_block(window):
    window.transcript.add_segment(1.0, "سلام دنیا")
    window.transcript.add_segment(2.0, "hello world")
    from PySide6.QtCore import Qt
    doc = window.transcript.document()
    assert doc.firstBlock().blockFormat().layoutDirection() == Qt.RightToLeft
    assert doc.lastBlock().blockFormat().layoutDirection() == Qt.LeftToRight


def test_gui_hint_hidden_when_queue_empty(window, media_dir):
    assert window.queue_hint.isHidden()
    window.add_paths(core.find_media_files(media_dir))
    assert not window.queue_hint.isHidden()


def test_gui_drag_drop_reorders_waiting_files(window, media_dir):
    from PySide6.QtCore import QPoint
    window.add_paths(core.find_media_files(media_dir))
    window.show()
    window.resize(1100, 700)
    view, model = window.queue, window.model
    # a position in the lower half of row 2 means "insert after row 2" (index 3)
    rect = view.visualRect(model.index(2))
    assert view._row_at(QPoint(20, rect.center().y() + 5)) == 3
    assert view._row_at(QPoint(20, rect.top() + 2)) == 2
    # drag the last file to the top
    view.setCurrentIndex(model.index(2))
    view._drop_row = 0
    view.finish_drop()
    assert [it.path.name for it in model.items] == ["c.mp4", "a.mp3", "b.wav"]


def test_gui_queue_changes_sync_to_running_job(window, media_dir):
    window.add_paths(core.find_media_files(media_dir))
    window.jobs = core.JobQueue(window.model.pending_paths())
    first = window.jobs.pop()
    window.model.remove([window.model.items[2]])
    assert window.jobs.remaining() == 1                     # c.mp4 vanished from the live queue
    assert first.name == "a.mp3"
