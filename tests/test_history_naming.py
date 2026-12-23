"""Transcript naming, renaming, the History tab and the quick 'Save to' choice."""

import threading
from pathlib import Path

import pytest

from transcriptor import config, core, history


def collect(events):
    return lambda kind, **d: events.append((kind, d))


# --------------------------------------------------------------------------- #
# Naming
# --------------------------------------------------------------------------- #
def test_name_pattern_tokens():
    when = 1792850000.0                     # a fixed moment
    stem = core.output_stem(Path("Talk.mp3"), "{date} {name} ({model})", model="small", when=when)
    import time
    assert stem == time.strftime("%Y-%m-%d", time.localtime(when)) + " Talk (Small)"
    assert core.output_stem(Path("Talk.mp3"), "{name} - transcript") == "Talk - transcript"
    assert core.output_stem(Path("Talk.mp3"), "", custom="My notes") == "My notes"
    assert core.output_stem(Path("Talk.mp3"), "{unknown}") == "{unknown}"   # left as typed


def test_names_are_made_safe_for_windows():
    assert core.clean_name('a<b>c:d"e/f\\g|h?i*j') == "abcdefghij"
    assert core.clean_name("  trailing dots... ") == "trailing dots"
    assert core.clean_name("CON") == "CON_"
    assert core.output_stem(Path("Talk.mp3"), "???") == "Talk"            # nothing left: fall back


def test_pattern_and_custom_names_are_used_by_a_run(media_dir, fake_engine):
    a, b = media_dir / "a.mp3", media_dir / "b.wav"
    settings = core.Settings(formats=("txt", "srt"), name_pattern="{name} - transcript",
                             custom_names={b: "Board meeting"})
    core.run_batch(settings, core.JobQueue([a, b]), collect([]), threading.Event(), fake_engine())
    assert (media_dir / "a - transcript.txt").exists() and (media_dir / "a - transcript.srt").exists()
    assert (media_dir / "Board meeting.txt").exists() and (media_dir / "Board meeting.srt").exists()
    assert not list(media_dir.glob("*.partial.*"))


def test_renamed_output_still_resumes(media_dir, fake_engine):
    """The in-progress copy keeps the recording's name, so Stop/Resume works with any name."""
    media, stop = media_dir / "a.mp3", threading.Event()
    eng = fake_engine(segments=[(0.0, 2.0, "One."), (2.0, 4.0, "Two."), (4.0, 6.0, "Three.")])
    events = []

    def emit(kind, **d):
        events.append(kind)
        if kind == "segment" and events.count("segment") == 2:
            stop.set()

    settings = core.Settings(name_pattern="{name} notes")
    core.run_batch(settings, core.JobQueue([media]), emit, stop, eng)
    assert core.read_resume(media)[0] == "ok"
    core.run_batch(settings, core.JobQueue([media]), collect([]), threading.Event(), eng)
    assert (media_dir / "a notes.txt").read_text(encoding="utf-8").strip() == "One. Two. Three."


def test_skip_check_understands_the_pattern(media_dir):
    (media_dir / "a - transcript.txt").write_text("done")
    found = core.find_media_files_recursive(media_dir, pattern="{name} - transcript")
    assert [f.name for f in found] == ["b.wav", "c.mp4"]


def test_rename_transcripts_keeps_each_format(tmp_path):
    files = [tmp_path / "Talk.txt", tmp_path / "Talk.timestamps.txt", tmp_path / "Talk.srt"]
    for f in files:
        f.write_text("x")
    renamed = core.rename_transcripts(files, "Keynote")
    assert sorted(p.name for p in renamed) == ["Keynote.srt", "Keynote.timestamps.txt", "Keynote.txt"]
    (tmp_path / "Other.srt").write_text("x")
    with pytest.raises(FileExistsError):
        core.rename_transcripts(renamed, "Other")
    assert (tmp_path / "Keynote.txt").exists()                           # nothing half-renamed
    with pytest.raises(ValueError):
        core.rename_transcripts(renamed, "///")


# --------------------------------------------------------------------------- #
# History store
# --------------------------------------------------------------------------- #
@pytest.fixture
def hist(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    return tmp_path


def test_history_is_written_immediately_and_survives_torn_lines(hist):
    first = history.add(history.Entry(media="C:/a.mp3", outputs=["C:/a.txt"], finished=100.0))
    history.add(history.Entry(media="C:/b.mp3", finished=200.0))
    with open(history.path(), "a", encoding="utf-8") as f:
        f.write('{"media": "C:/c.mp3", "fini')                # the app was killed mid-write
    entries = history.load()
    assert [Path(e.media).name for e in entries] == ["b.mp3", "a.mp3"]   # newest first
    assert entries[1].session == history.SESSION and entries[1].id == first.id
    history.remove([first.id])
    assert [Path(e.media).name for e in history.load()] == ["b.mp3"]
    history.clear()
    assert history.load() == []


def test_history_keeps_a_bounded_size(hist, monkeypatch):
    monkeypatch.setattr(history, "LIMIT", 3)
    for i in range(5):
        history.add(history.Entry(media=f"C:/{i}.mp3", finished=float(i + 1)))
    assert [Path(e.media).stem for e in history.load()] == ["4", "3", "2"]
    assert len(history.path().read_text().splitlines()) == 3


# --------------------------------------------------------------------------- #
# GUI
# --------------------------------------------------------------------------- #
def finish(window, media, out):
    out.write_text("x")
    window.on_event("file_start", {"media": media, "name": media.name, "index": 0, "total": 1})
    window.on_event("info", {"language": "de", "probability": 0.9, "duration": 30.0})
    window.on_event("file_done", {"media": media, "path": out, "paths": [out]})


def test_finished_files_are_in_the_library_at_once(window, media_dir):
    """The Library is the one place with everything, also what is still in the queue."""
    media = media_dir / "a.mp3"
    window.add_paths([media])
    finish(window, media, media_dir / "a.txt")
    saved = history.load()
    assert len(saved) == 1 and saved[0].language == "de"                 # already on disk
    window.show_page(1)
    assert [e.id for e in window.history.model.visible_entries()] == [saved[0].id]
    window.show_page(0)
    window.clear_finished()
    assert [e.id for e in window.history.model.visible_entries()] == [saved[0].id]


def test_history_from_an_earlier_run_is_listed(window, media_dir):
    history.add(history.Entry(media=str(media_dir / "b.wav"), outputs=[str(media_dir / "b.txt")],
                              session="an earlier run"))
    window.refresh_history()
    assert len(window.history.model.visible_entries()) == 1
    window.history_search.setText("zzz")
    window._search_soon.timeout.emit()                 # searching waits a moment after typing
    assert window.history.model.visible_entries() == []
    window.history_search.setText("b.w")
    window._search_soon.timeout.emit()
    assert len(window.history.model.visible_entries()) == 1


def test_history_actions(window, media_dir, monkeypatch):
    from transcriptor.gui import history_panel
    out = media_dir / "b.txt"
    out.write_text("x")
    history.add(history.Entry(media=str(media_dir / "b.wav"), outputs=[str(out)], session="old"))
    window.show_page(1)
    panel = window.history
    panel.view.setCurrentIndex(panel.model.index(1))                    # row 0 is the "Today" header
    revealed, opened = [], []
    monkeypatch.setattr(history_panel.winfx, "reveal", lambda p: revealed.append(Path(p)))
    monkeypatch.setattr(history_panel.QDesktopServices, "openUrl", lambda u: opened.append(Path(u.toLocalFile())))
    assert panel.open_btn.isEnabled() and panel.out_btn.isEnabled() and panel.in_btn.isEnabled()
    panel.open_selected()
    panel.reveal_output()
    panel.reveal_input()
    assert opened == [out] and revealed == [out, media_dir / "b.wav"]

    panel.rename_selected("Budget call")
    assert (media_dir / "Budget call.txt").exists() and not out.exists()
    assert history.load()[0].outputs == [str(media_dir / "Budget call.txt")]

    panel.view.setCurrentIndex(panel.model.index(1))
    panel.transcribe_again()
    assert window.pages.currentIndex() == 0 and window.model.items[-1].path == media_dir / "b.wav"


def test_renaming_a_waiting_file(window, media_dir):
    media = media_dir / "a.mp3"
    window.add_paths([media])
    window.queue.selectAll()
    window.rename_selected("Kickoff meeting")
    it = window.model.items[0]
    assert it.custom_name == "Kickoff meeting" and window.custom_names[media] == "Kickoff meeting"
    settings = window.cfg.to_core()
    settings.custom_names = window.custom_names
    assert core.output_path(media, None, "txt", settings.stem_for(media)).name == "Kickoff meeting.txt"
    window.rename_selected("a")                                           # back to the default name
    assert it.custom_name == "" and media not in window.custom_names


def test_renaming_a_finished_file_renames_it_on_disk(window, media_dir):
    media = media_dir / "a.mp3"
    window.add_paths([media])
    finish(window, media, media_dir / "a.txt")
    window.queue.selectAll()
    window.rename_selected("Final notes")
    assert (media_dir / "Final notes.txt").exists()
    assert window.model.items[0].outputs == [str(media_dir / "Final notes.txt")]
    assert history.load()[0].outputs == [str(media_dir / "Final notes.txt")]


def test_save_to_choice_from_the_main_window(window, tmp_path):
    folder = tmp_path / "Transcripts"
    folder.mkdir()
    assert "Next to originals" in window.folder_btn.text()
    window.set_out_dir(str(folder))
    assert window.cfg.out_dir == str(folder) and window.cfg.recent_out_dirs[0] == str(folder)
    assert "Transcripts" in window.folder_btn.text() and window.settings_panel.out.text() == str(folder)
    window.set_out_dir("")
    assert window.cfg.out_dir == "" and window.cfg.recent_out_dirs == [str(folder)]


def test_name_pattern_setting(window):
    panel = window.settings_panel
    panel.name_edit.setText("{name} - notes")
    panel.name_edit.editingFinished.emit()
    assert window.cfg.name_pattern == "{name} - notes"
    assert "Interview - notes.txt" in panel.formats_hint.text()
    panel._insert_token("{date}")
    assert window.cfg.name_pattern.endswith("{date}")
    panel.name_edit.setText("")
    panel.name_edit.editingFinished.emit()
    assert window.cfg.name_pattern == "{name}"


def test_cli_name_pattern(media_dir, monkeypatch, fake_engine):
    from transcriptor import cli
    monkeypatch.setattr(core, "Engine", fake_engine)
    assert cli.main([str(media_dir / "a.mp3"), "--name", "{name} (notes)", "-q"]) == 0
    assert (media_dir / "a (notes).txt").exists()


def test_transcribe_again_redoes_a_finished_file(media_dir, fake_engine):
    media = media_dir / "a.mp3"
    core.output_path(media, None, "txt").write_text("old")
    events = []
    core.run_batch(core.Settings(redo={media}), core.JobQueue([media]), collect(events),
                   threading.Event(), fake_engine())
    assert "file_done" in [k for k, _ in events]
    assert core.output_path(media, None, "txt").read_text(encoding="utf-8") != "old"


def test_transcribe_again_from_history_queues_it(window, media_dir):
    media = media_dir / "a.mp3"
    window._requeue([media])
    assert window.model.items[0].path == media and media in window.redo
    assert window.cfg.to_core().redo == set()          # only the running batch gets it


def test_a_list_that_cannot_be_read_is_never_overwritten(monkeypatch):
    history.clear()
    one = history.add(history.Entry(media="a.mp3"))
    history.add(history.Entry(media="b.mp3"))
    with open(history.path(), "ab") as f:
        f.write('{"media": "پ'.encode()[:-1])                          # a crash in the middle of a letter
    history.add(history.Entry(media="c.mp3"))
    assert {e.media for e in history.load()} == {"a.mp3", "b.mp3", "c.mp3"}
    real = history.Path.read_text

    def locked(self, *a, **k):
        if self.name == "history.jsonl":
            raise PermissionError("in use")
        return real(self, *a, **k)
    monkeypatch.setattr(history.Path, "read_text", locked)
    history.remove([one.id])
    monkeypatch.setattr(history.Path, "read_text", real)
    assert len(history.load()) == 3
