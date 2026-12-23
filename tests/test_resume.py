"""Stop and resume: a stopped file continues from the exact timestamp where it left off."""

import threading

from transcriptor import core

FOUR = [(0.0, 3.0, "A one."), (3.0, 6.0, "B two."), (6.0, 9.0, "C three."), (9.0, 12.0, "D four.")]
ALL = "A one. B two. C three. D four."


def kinds(events):
    return [k for k, _ in events]


def run_until(media, fake_engine, fmt="txt", stop_after=None, **settings):
    """Run one file, optionally pressing Stop after N segments. Returns (events, engine)."""
    stop, events, count = threading.Event(), [], {"n": 0}

    def emit(kind, **data):
        events.append((kind, data))
        if kind == "segment" and data["text"]:
            count["n"] += 1
            if stop_after and count["n"] >= stop_after:
                stop.set()

    eng = fake_engine(segments=FOUR, duration=12.0)
    core.run_batch(core.Settings(format=fmt, **settings), core.JobQueue([media]), emit, stop, eng)
    return events, eng


def test_stop_then_resume_continues_from_the_exact_point(media_dir, fake_engine):
    media = media_dir / "a.mp3"
    events, _ = run_until(media, fake_engine, stop_after=2)
    partial = next(d for k, d in events if k == "file_partial")
    assert partial["resume_at"] == 6.0 and partial["count"] == 2
    saved = core.load_resume(media)
    assert saved.at == 6.0 and [t for _, _, t in saved.segments] == ["A one.", "B two."]
    assert not core.output_path(media, None, "txt").exists()

    events, eng = run_until(media, fake_engine)                       # press Start again
    assert eng.starts == [6.0]                                        # engine asked to begin at 6 s
    resume = next(d for k, d in events if k == "file_resume")
    assert resume["at"] == 6.0 and resume["count"] == 2
    final = core.output_path(media, None, "txt").read_text(encoding="utf-8").strip()
    assert final == ALL                                               # nothing lost, nothing repeated
    assert not core.resume_path(media, None).exists()                 # progress files cleaned up
    assert not core.progress_path(media, None, "txt").exists()


def test_resume_can_change_output_format(media_dir, fake_engine):
    media = media_dir / "a.mp3"
    run_until(media, fake_engine, fmt="txt", stop_after=2)
    run_until(media, fake_engine, fmt="srt")
    srt = core.output_path(media, None, "srt").read_text(encoding="utf-8")
    # Short sentences share cues, across the point where it was resumed.
    assert srt.count(" --> ") == 2 and "00:00:00,000 --> 00:00:06,000\nA one. B two." in srt
    assert "C three. D four." in srt


def test_stopping_again_after_resume_keeps_all_progress(media_dir, fake_engine):
    media = media_dir / "a.mp3"
    run_until(media, fake_engine, stop_after=1)
    run_until(media, fake_engine, stop_after=1)                       # resumes, adds one, stops
    assert [t for _, _, t in core.load_resume(media).segments] == ["A one.", "B two."]
    run_until(media, fake_engine)
    assert core.output_path(media, None, "txt").read_text().strip() == ALL


def test_changed_media_discards_old_progress(media_dir, fake_engine):
    media = media_dir / "a.mp3"
    run_until(media, fake_engine, stop_after=2)
    media.write_bytes(b"a completely different recording")            # same name, new content
    assert core.load_resume(media) is None
    events, eng = run_until(media, fake_engine)
    assert eng.starts == [0.0] and "file_note" in kinds(events) and "file_resume" not in kinds(events)
    assert core.output_path(media, None, "txt").read_text().strip() == ALL


def test_crash_torn_last_line_is_ignored(media_dir, fake_engine):
    media = media_dir / "a.mp3"
    run_until(media, fake_engine, stop_after=2)
    with open(core.resume_path(media, None), "a", encoding="utf-8") as f:
        f.write('[6.0, 9.0, "C thr')                                  # power cut mid-write
    saved = core.load_resume(media)
    assert saved.at == 6.0 and len(saved.segments) == 2


def test_resume_when_everything_was_already_transcribed(media_dir, fake_engine):
    media = media_dir / "a.mp3"
    run_until(media, fake_engine, stop_after=4)                       # stopped on the very last segment
    assert core.load_resume(media).at == 12.0
    events, _ = run_until(media, fake_engine)
    assert kinds(events).count("file_done") == 1                      # finalised without re-transcribing
    assert core.output_path(media, None, "txt").read_text().strip() == ALL


def test_error_midway_keeps_a_resume_point(media_dir, fake_engine):
    media = media_dir / "a.mp3"

    class Flaky(fake_engine):
        def transcribe(self, media, language, vad, start=0.0, **options):
            segs, info = super().transcribe(media, language, vad, start)

            def gen():
                for i, s in enumerate(segs):
                    if i == 2:
                        raise RuntimeError("disk hiccup")
                    yield s
            return gen(), info

    events = []
    core.run_batch(core.Settings(), core.JobQueue([media]), lambda k, **d: events.append((k, d)),
                   threading.Event(), Flaky(segments=FOUR, duration=12.0))
    assert "file_error" in kinds(events)
    assert core.load_resume(media).at == 6.0


def test_discard_resume_removes_everything(media_dir, fake_engine):
    media = media_dir / "a.mp3"
    run_until(media, fake_engine, stop_after=2)
    core.discard_resume(media)
    assert core.load_resume(media) is None
    assert not core.progress_path(media, None, "txt").exists()


def test_resume_progress_follows_the_output_folder(media_dir, tmp_path_factory, fake_engine):
    out = tmp_path_factory.mktemp("elsewhere")
    media = media_dir / "a.mp3"
    run_until(media, fake_engine, stop_after=2, out_dir=out)
    assert core.resume_path(media, out).exists() and not core.resume_path(media, None).exists()
    assert core.load_resume(media, out).at == 6.0


def test_format_clock():
    assert core.format_clock(754) == "12:34"
    assert core.format_clock(3723) == "1:02:03"


# --------------------------------------------------------------------------- #
# GUI
# --------------------------------------------------------------------------- #
def pause_a_file(media, fake_engine):
    """Leave saved progress behind, exactly as pressing Stop would."""
    stop, n = threading.Event(), {"i": 0}

    def emit(kind, **_):
        if kind == "segment":
            n["i"] += 1
            if n["i"] >= 2:
                stop.set()
    eng = fake_engine(segments=[(0, 30, "one"), (30, 60, "two"), (60, 90, "three")], duration=120.0)
    core.run_batch(core.Settings(), core.JobQueue([media]), emit, stop, eng)


def test_gui_shows_paused_files_and_offers_resume(window, media_dir, fake_engine):
    from transcriptor.gui.queue import QueueDelegate
    media = media_dir / "a.mp3"
    pause_a_file(media, fake_engine)
    window.add_paths([media, media_dir / "b.wav"])
    paused, fresh = window.model.items
    assert paused.resume_at == 60.0 and round(paused.resume_pct) == 50 and fresh.resume_at is None
    text, _ = QueueDelegate()._status_text(paused)
    assert text.startswith("Paused at 1:00") and "(50%)" in text
    assert window.run_btn.text() == "Resume"
    assert "1 paused" in window.status_label.text()


def test_gui_restart_from_beginning_clears_saved_progress(window, media_dir, fake_engine):
    media = media_dir / "a.mp3"
    pause_a_file(media, fake_engine)
    window.add_paths([media])
    window.queue.selectAll()
    window.restart_selected()
    assert window.model.items[0].resume_at is None
    assert core.load_resume(media) is None
    assert window.run_btn.text() == "Start"


def test_gui_button_says_start_when_nothing_is_paused(window, media_dir):
    window.add_paths(core.find_media_files(media_dir))
    assert window.run_btn.text() == "Start"


def test_word_timings_survive_a_stop_and_shape_the_subtitles(media_dir):
    from conftest import FakeEngine
    media = media_dir / "a.mp3"
    words = [(0.0, 0.5, " Short"), (0.5, 1.0, " one."), (8.0, 8.5, " Later"), (8.5, 9.0, " on.")]
    segs = [(0.0, 9.0, " Short one. Later on.", words),
            (9.5, 10.0, " Subtitles by the Amara.org community"),       # made up: dropped
            (10.0, 12.0, " The end.", [(10.0, 11.0, " The"), (11.0, 12.0, " end.")])]

    class Engine(FakeEngine):
        def __init__(self, **_):
            super().__init__(segments=segs, duration=12.0)

    run_until(media, Engine, fmt="srt", stop_after=1)
    saved = core.load_resume(media)
    assert saved.words[0][2] == (8.0, 8.5, " Later")                    # kept with the progress
    run_until(media, Engine, fmt="srt")
    srt = core.output_path(media, None, "srt").read_text(encoding="utf-8")
    assert "Amara" not in srt
    assert "00:00:08,000 --> " in srt and "\nLater on." in srt          # cue starts when the words do


# -- progress is never lost, mixed up or finished in another language ------------------------ #
def _stop_after(n, stop):
    seen = []

    def emit(kind, **d):
        seen.append((kind, d))
        if kind == "segment" and sum(k == "segment" for k, _ in seen) >= n:
            stop.set()
    return emit, seen


def _run(files, engine, n=99, **settings):
    stop = threading.Event()
    emit, seen = _stop_after(n, stop)
    core.run_batch(core.Settings(**settings), core.JobQueue(files), emit, stop, engine)
    return seen


def test_a_torn_line_hides_nothing_written_after_it(media_dir, fake_engine):
    media, engine = media_dir / "a.mp3", fake_engine([(i, i + 1, f" متن {i}.") for i in range(8)], duration=8)
    _run([media], engine, 3)
    state = core.resume_path(media, None)
    state.write_bytes(state.read_bytes()[:-9])                      # cut inside a Persian letter
    assert len(core.load_resume(media).segments) == 2
    _run([media], engine, 2)
    assert len(core.load_resume(media).segments) == 4               # and not still 2
    _run([media], engine)
    assert core.output_path(media, None, "txt").read_text(encoding="utf-8").count("متن") == 8


def test_it_ends_in_the_language_it_began_in(media_dir, fake_engine):
    media, engine = media_dir / "a.mp3", fake_engine([(i, i + 1, f"Line {i}.") for i in range(6)], duration=6)
    asked = []
    whole = engine.transcribe
    engine.transcribe = lambda m, language, vad, **o: (asked.append((language, o["task"])), whole(m, language, vad, **o))[1]
    _run([media], engine, 2, language="fr")
    seen = _run([media], engine, language="it", task="translate")
    assert asked == [("fr", "transcribe"), ("fr", "transcribe")]
    assert any(k == "file_note" and "Restart from the beginning" in d["text"] for k, d in seen)


def test_recordings_with_the_same_name_keep_their_own(media_dir, tmp_path, fake_engine):
    a, b = media_dir / "talk.mp3", media_dir / "talk.wav"
    a.write_bytes(b"one")
    b.write_bytes(b"two!")
    seen = _run([a, b], fake_engine())
    assert [k for k, _ in seen].count("file_done") == 2
    assert (media_dir / "talk.txt").exists() and (media_dir / "talk (wav).txt").exists()
    assert core.resume_path(a, None) != core.resume_path(b, None)
    # two folders, one place for the transcripts
    other = tmp_path / "other"
    other.mkdir()
    c = other / "talk.mp3"
    c.write_bytes(b"three")
    out = tmp_path / "out"
    assert core.resume_path(a, out) != core.resume_path(c, out)
    seen = _run([a, c], fake_engine(), out_dir=out)
    assert sorted(p.name for p in out.glob("*.txt")) == ["talk (mp3).txt", "talk.txt"]
    # the same recording again: its own transcript is there already
    owners = {out / "talk.txt": a, out / "talk (mp3).txt": c}
    seen = _run([a, c], fake_engine(), out_dir=out, owners=owners)
    assert [k for k, _ in seen].count("file_skipped") == 2


def test_progress_saved_by_an_older_version_is_found(media_dir, fake_engine):
    media = media_dir / "a.mp3"
    _run([media], fake_engine(), 1)
    core.resume_path(media, None).rename(media_dir / "a.resume.jsonl")
    assert core.load_resume(media).at == 3.0
    (media_dir / "a.wav").write_bytes(b"another recording")
    assert core.load_resume(media_dir / "a.wav") is None


def test_the_sound_after_a_damaged_stretch_is_kept(tmp_path):
    import av
    import numpy as np
    path = tmp_path / "x.mp3"
    with av.open(str(path), "w") as c:
        stream = c.add_stream("mp3", rate=16000, layout="mono")
        t = np.arange(16000 * 60) / 16000
        frame = av.AudioFrame.from_ndarray((np.sin(t * 2000) * 9000).astype(np.int16)[None], format="s16", layout="mono")
        frame.sample_rate = 16000
        fifo = av.AudioFifo()
        fifo.write(frame)
        resampler = av.AudioResampler(format=stream.codec_context.format or "s16p", layout="mono", rate=16000,
                                      frame_size=stream.codec_context.frame_size or 576)
        for f in resampler.resample(fifo.read()) + resampler.resample(None):
            c.mux(stream.encode(f))
        c.mux(stream.encode(None))
    raw = bytearray(path.read_bytes())
    whole = len(core.decode_audio(path))
    at = len(raw) // 4
    raw[at:at + 3000] = np.random.default_rng(1).integers(0, 256, 3000, dtype=np.uint8).tobytes()
    path.write_bytes(raw)
    audio = core.decode_audio(path)
    assert abs(len(audio) - whole) < 16000 * 3
    assert np.abs(audio[16000 * 50:16000 * 55]).max() > 0.1          # sound right up to the end
