import json
import threading

from transcriptor import core


def collect(events):
    def emit(kind, **data):
        events.append((kind, data))
    return emit


def kinds(events):
    return [k for k, _ in events]


# --------------------------------------------------------------------------- #
# Formatting
# --------------------------------------------------------------------------- #
def test_timestamp_formats():
    assert core.format_timestamp(3.5) == "00:03.50"
    assert core.format_timestamp(75.25) == "01:15.25"
    assert core.format_timestamp(3661.007, srt=True) == "01:01:01,007"


def test_format_duration():
    assert core.format_duration(59) == "0m 59s"
    assert core.format_duration(3725) == "1h 02m 05s"
    assert core.format_duration(-5) == "0m 00s"


def test_render_srt_and_timestamps():
    segs = [(0.0, 2.5, "Hello."), (4.0, 5.0, "World.")]
    srt = core.render(segs, "srt")
    assert srt.startswith("1\n00:00:00,000 --> 00:00:02,500\nHello.\n\n2\n00:00:04,000")
    assert core.render(segs, "time").splitlines()[1] == "[00:04.00 --> 00:05.00] World."


def test_paragraphs_split_on_pause_and_keep_all_text():
    segs = [(0, 2, "One."), (2.2, 4, "Two."), (8.0, 10, "After a pause.")]
    text = core.paragraphs(segs)
    assert text == "One. Two.\n\nAfter a pause."


def test_paragraphs_never_drop_words():
    segs = [(i * 2, i * 2 + 1.5, f"word{i}") for i in range(300)]
    flat = core.paragraphs(segs).split()
    assert flat == [f"word{i}" for i in range(300)]


def test_output_suffixes_never_collide():
    from pathlib import Path
    m = Path("clip.mp3")
    paths = {core.output_path(m, None, f) for f in core.FORMAT_KEYS}
    assert len(paths) == len(core.FORMAT_KEYS)


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #
def test_find_media_files(media_dir):
    names = [f.name for f in core.find_media_files(media_dir)]
    assert names == ["a.mp3", "b.wav", "c.mp4"]


def test_recursive_scan_skips_transcribed(media_dir):
    sub = media_dir / "sub"
    sub.mkdir()
    (sub / "d.m4a").write_bytes(b"x")
    (media_dir / "a.txt").write_text("done")
    todo = [f.name for f in core.find_media_files_recursive(media_dir)]
    assert "a.mp3" not in todo and "d.m4a" in todo
    everything = core.find_media_files_recursive(media_dir, skip_transcribed=False)
    assert len(everything) == 4


# --------------------------------------------------------------------------- #
# Writer
# --------------------------------------------------------------------------- #
def test_writer_streams_then_finalises(tmp_path):
    out = tmp_path / "a.txt"
    w = core.TranscriptWriter(out, "txt")
    w.add(0, 1, "Hello")
    assert core.partial_path(out).exists()          # crash-safe copy exists mid-run
    w.add(1, 2, "world")
    w.finish()
    assert out.read_text(encoding="utf-8").strip() == "Hello world"
    assert not core.partial_path(out).exists()


def test_writer_abort_keeps_partial_only_when_it_has_content(tmp_path):
    empty = core.TranscriptWriter(tmp_path / "e.txt", "txt")
    assert empty.abort() == 0 and not core.partial_path(tmp_path / "e.txt").exists()
    some = core.TranscriptWriter(tmp_path / "s.txt", "txt")
    some.add(0, 1, "kept")
    assert some.abort() == 1 and core.partial_path(tmp_path / "s.txt").exists()


# --------------------------------------------------------------------------- #
# Queue
# --------------------------------------------------------------------------- #
def test_jobqueue_hands_each_path_out_once(tmp_path):
    a, b = tmp_path / "a.mp3", tmp_path / "b.mp3"
    q = core.JobQueue([a, b])
    assert q.pop() == a
    q.set_pending([a, b])                # a stale UI list must not resurrect a
    assert q.pop() == b and q.pop() is None


def test_jobqueue_cancel_only_affects_current(tmp_path):
    a, b = tmp_path / "a.mp3", tmp_path / "b.mp3"
    q = core.JobQueue([a, b])
    q.pop()
    q.cancel(b)
    assert not q.cancelled
    q.cancel(a)
    assert q.cancelled


# --------------------------------------------------------------------------- #
# run_batch
# --------------------------------------------------------------------------- #
def test_run_batch_transcribes_everything(media_dir, fake_engine):
    files = core.find_media_files(media_dir)
    events = []
    core.run_batch(core.Settings(model="tiny"), core.JobQueue(files), collect(events),
                   threading.Event(), fake_engine())
    assert kinds(events).count("file_done") == 3
    assert (media_dir / "a.txt").read_text(encoding="utf-8").strip() == "Hello there. This is a test."
    done = events[-1][1]
    assert done["succeeded"] == 3 and not done["stopped"]


def test_run_batch_skips_existing_unless_overwrite(media_dir, fake_engine):
    (media_dir / "a.txt").write_text("old")
    files = core.find_media_files(media_dir)
    events, eng = [], fake_engine()
    core.run_batch(core.Settings(), core.JobQueue(files), collect(events), threading.Event(), eng)
    assert "a.mp3" not in eng.seen and kinds(events).count("file_skipped") == 1
    eng2 = fake_engine()
    core.run_batch(core.Settings(overwrite=True), core.JobQueue(files), collect([]), threading.Event(), eng2)
    assert "a.mp3" in eng2.seen


def test_run_batch_isolates_failures(media_dir, fake_engine):
    files = core.find_media_files(media_dir)
    events = []
    core.run_batch(core.Settings(), core.JobQueue(files), collect(events), threading.Event(),
                   fake_engine(fail_on={"b.wav"}))
    assert kinds(events).count("file_error") == 1 and kinds(events).count("file_done") == 2


def test_run_batch_nothing_to_do_does_not_load_model(media_dir, fake_engine):
    for f in core.find_media_files(media_dir):
        core.output_path(f, None, "txt").write_text("done")
    eng, events = fake_engine(), []
    core.run_batch(core.Settings(), core.JobQueue(core.find_media_files(media_dir)), collect(events),
                   threading.Event(), eng)
    assert eng.loaded is None and "nothing" in kinds(events)


def test_run_batch_live_queue_edits(media_dir, fake_engine):
    """Files can be added, removed and reordered while a batch is running."""
    a, b, c = (media_dir / n for n in ("a.mp3", "b.wav", "c.mp4"))
    d = media_dir / "d.flac"
    d.write_bytes(b"x")
    jobs, order = core.JobQueue([a, b]), []

    def emit(kind, **data):
        if kind == "file_start":
            order.append(data["media"].name)
            if data["media"] == a:
                jobs.set_pending([d, c])          # drop b, add d and c, d first

    core.run_batch(core.Settings(), jobs, emit, threading.Event(), fake_engine())
    assert order == ["a.mp3", "d.flac", "c.mp4"]


def test_run_batch_cancel_running_file_keeps_partial(media_dir, fake_engine):
    a, b = media_dir / "a.mp3", media_dir / "b.wav"
    jobs, events = core.JobQueue([a, b]), []

    def emit(kind, **data):
        events.append(kind)
        if kind == "segment" and data["start"] == 0.0 and "cancelled" not in events:
            jobs.cancel(a)

    core.run_batch(core.Settings(), jobs, emit, threading.Event(), fake_engine())
    assert "file_cancelled" in events and (media_dir / "b.txt").exists()
    assert core.progress_path(a, None, "txt").exists()


def test_run_batch_stop_keeps_partial_and_halts(media_dir, fake_engine):
    files = core.find_media_files(media_dir)
    stop, events = threading.Event(), []

    def emit(kind, **data):
        events.append(kind)
        if kind == "segment":
            stop.set()

    core.run_batch(core.Settings(), core.JobQueue(files), emit, stop, fake_engine())
    assert events[-1] == "done" and "file_partial" in events
    assert not (media_dir / "b.txt").exists()


# --------------------------------------------------------------------------- #
# Made-up text and readable subtitles
# --------------------------------------------------------------------------- #
def test_guard_drops_credits_signoffs_and_loops():
    g = core.Guard()
    assert g.clean("Subtitles by the Amara.org community") == ""
    assert g.clean("Sous-titres réalisés par la communauté d'Amara.org") == ""
    assert g.clean("Thank you.", no_speech=0.7) == ""             # said over silence
    assert g.clean("Thank you.", no_speech=0.05) == "Thank you."  # really said
    assert g.clean("We talked about the subtitles by the river for an hour, then we went home "
                   "and talked some more about everything.")      # long, real speech stays
    lines = [g.clean("Let's begin.") for _ in range(5)]
    assert lines == ["Let's begin.", "Let's begin.", "", "", ""]  # a line twice is fine, not five times
    assert g.clean("Next topic.") == "Next topic."


def test_real_speech_is_not_taken_for_made_up_text():
    g = core.Guard()
    assert g.clean("This lecture was transcribed by Maria last week.", 0.0, -0.1)
    assert [g.clean("Yes.") for _ in range(4)] == ["Yes."] * 4
    assert core.collapse_loops("5 5 5 5 1 2") == "5 5 5 5 1 2"


def test_japanese_subtitles_fit_and_names_count():
    text = "今日は皆さんにとても大切なお話をしたいと思います、最後まで聞いていただければうれしいです。"
    top, bottom = core.wrap_cue(text).split("\n")
    assert top.endswith("、") and bottom
    segs = [(0, 4, "We will now look at the figures for the last quarter, which are good."), (3.5, 5, "Great.")]
    srt = core.render(segs, "srt", {"speaker_names": {"1": "Alexandra Papadopoulos"}}, None, [1, 2])
    assert max(map(len, srt.splitlines())) <= 46 and "Alexandra Papadopoulos: We" in srt.replace("\n", " ")
    assert "00:00:03,500 --> " in srt and "--> 00:00:04,000" not in srt      # one at a time


def test_repeated_phrases_collapse():
    assert core.collapse_loops("I see. I see. I see. I see. I see. Right.") == "I see. Right."
    assert core.collapse_loops("no, no, no. Fine") == "no, no, no. Fine"   # three times is speech
    assert core.collapse_loops("one two") == "one two"


def test_subtitles_follow_sentences_and_fit_two_lines():
    segs = [(0, 3, "Hello everyone and welcome to this lecture about the history of art in Paris."),
            (3.2, 8, "Today we will talk about Monet, Renoir and the other impressionists who changed "
                     "painting forever."),
            (8.2, 9, "Ready?"), (9.1, 10, "Let us go."), (12, 12.3, "Yes.")]
    cues = core.subtitle_cues(segs)
    for _, _, text in cues:
        lines = text.split("\n")
        assert len(lines) <= 2 and all(len(line) <= core.SUB_LINE for line in lines), text
        assert lines[0].split()[-1].lower() not in ("the", "and", "of")    # no dangling little words
    texts = [t.replace("\n", " ") for _, _, t in cues]
    assert texts[1].endswith("Monet,")                                     # long sentence: split at the comma
    assert "Ready? Let us go." in texts                                    # short ones share a cue
    assert cues[-1][1] - cues[-1][0] >= core.SUB_MIN_SECONDS               # short cues stay readable
    assert " ".join(texts) == " ".join(t for _, _, t in segs)              # nothing lost


def test_subtitles_use_word_timings_when_there_are_some():
    segs = [(0.0, 10.0, "Short one. And then a long silence before this.")]
    words = [[(0.0, 0.4, " Short"), (0.4, 0.9, " one."), (6.0, 6.3, " And"), (6.3, 6.6, " then"),
              (6.6, 6.7, " a"), (6.7, 7.0, " long"), (7.0, 7.4, " silence"), (7.4, 7.8, " before"),
              (7.8, 8.2, " this.")]]
    cues = core.subtitle_cues(segs, words)
    assert [(c[0], c[2]) for c in cues] == [(0.0, "Short one."), (6.0, "And then a long silence before this.")]
    doc = json.loads(core.render(segs, "json", words=words))
    assert doc["segments"][0]["words"][0] == {"start": 0.0, "end": 0.4, "word": "Short"}


def test_long_cues_wrap_into_balanced_lines():
    text = core.wrap_cue("Today we will talk about Monet, Renoir and the other painters")
    top, bottom = text.split("\n")
    assert top.endswith("Monet,") or abs(len(top) - len(bottom)) <= 12
    assert core.wrap_cue("Short line.") == "Short line."
