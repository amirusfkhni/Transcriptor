"""Speaker labels: matching voices to lines, and how each format shows them."""

import json
import threading

from transcriptor import core, speakers

SEGS = [(0.0, 2.0, "Hello, thanks for coming."), (2.2, 4.0, "Thanks for having me."),
        (4.5, 6.0, "Shall we start?"), (6.2, 8.0, "Yes, let's.")]
TURNS = [(0.0, 2.1, 7), (2.1, 4.3, 3), (4.3, 6.1, 7), (6.1, 8.0, 3)]


def test_each_line_goes_to_whoever_talks_most():
    assert speakers.assign(SEGS, TURNS) == [1, 2, 1, 2]           # numbered in order of first words
    assert speakers.assign(SEGS, []) == [0, 0, 0, 0]               # nobody found: no labels
    assert speakers.assign([(10.0, 11.0, "Later.")], [(0.0, 9.5, 4)]) == [1]   # a gap: the nearest voice


def test_formats_show_who_is_talking():
    who = [1, 2, 1, 2]
    txt = core.render(SEGS, "txt", speakers=who)
    assert txt.split("\n\n")[0] == "Speaker 1: Hello, thanks for coming."
    assert txt.count("Speaker 2:") == 2
    vtt = core.render(SEGS, "vtt", speakers=who)
    assert "<v Speaker 1>Hello, thanks for coming." in vtt and "<v Speaker 2>Thanks for having me." in vtt
    srt = core.render(SEGS, "srt", speakers=who)
    assert srt.count(" --> ") == 4 and "Speaker 2: Yes, let's." in srt     # cues never mix speakers
    assert "[00:02.20 --> 00:04.00] Speaker 2: Thanks for having me." in core.render(SEGS, "time", speakers=who)
    doc = json.loads(core.render(SEGS, "json", speakers=who))
    assert doc["segments"][1]["speaker"] == "Speaker 2"
    assert core.render(SEGS, "txt", speakers=[0, 0, 0, 0]) == core.render(SEGS, "txt")   # unknown: as before


def test_labels_survive_reading_back(tmp_path):
    path = tmp_path / "a.json"
    path.write_text(core.render(SEGS, "json", speakers=[1, 2, 1, 1]), encoding="utf-8")
    found = core.load_transcript([path])
    assert found.speakers == [1, 2, 1, 1]
    assert [t for _, _, t in found.labelled()] == ["Speaker 1: Hello, thanks for coming.",
                                                   "Speaker 2: Thanks for having me.",
                                                   "Speaker 1: Shall we start?", "Yes, let's."]


def test_batch_labels_speakers_and_never_loses_text(media_dir, fake_engine, monkeypatch):
    media = media_dir / "a.mp3"
    monkeypatch.setattr(speakers, "available", lambda: True)
    monkeypatch.setattr(speakers, "models_ready", lambda: True)
    monkeypatch.setattr(speakers, "diarize_apart", lambda audio, n, progress=None, cancel=None: TURNS)
    monkeypatch.setattr(core, "decode_audio", lambda m: [0.0])
    events = []
    eng = fake_engine(segments=[(s, e, " " + t) for s, e, t in SEGS])
    core.run_batch(core.Settings(formats=("txt",), speakers=0), core.JobQueue([media]),
                   lambda k, **d: events.append((k, d)), threading.Event(), eng)
    assert core.output_path(media, None, "txt").read_text(encoding="utf-8").startswith("Speaker 1: Hello")
    assert ("file_note", {"media": media, "text": "2 speakers found."}) in events

    def broken(*a, **k):
        raise RuntimeError("model trouble")
    monkeypatch.setattr(speakers, "diarize_apart", broken)
    media2 = media_dir / "b.wav"
    events = []
    core.run_batch(core.Settings(formats=("txt",), speakers=2), core.JobQueue([media2]),
                   lambda k, **d: events.append((k, d)), threading.Event(), eng)
    text = core.output_path(media2, None, "txt").read_text(encoding="utf-8")
    assert "Speaker" not in text and "Hello, thanks for coming." in text            # the transcript is kept
    assert any(k == "file_note" and "skipped" in d["text"] for k, d in events)


def test_command_line_asks_for_speaker_labels(media_dir, monkeypatch):
    from transcriptor import cli
    seen = []
    monkeypatch.setattr(core, "run_batch", lambda settings, *a, **k: seen.append(settings.speakers))
    cli.main([str(media_dir / "a.mp3"), "-q"])
    cli.main([str(media_dir / "a.mp3"), "--speakers", "-q"])
    cli.main(["--speakers", "--people", "2", str(media_dir / "a.mp3"), "-q"])
    assert seen == [-1, 0, 2]


def timed(text, start, each=0.3):
    return [(start + i * each, start + (i + 1) * each, " " + w) for i, w in enumerate(text.split())]


def test_a_line_with_two_voices_is_split_where_the_voice_changes():
    text = "So shall we start? Yes, I have the numbers here."
    ws = timed(text, 0.0)
    line = [(0.0, 3.0, text)]
    parts, words = speakers.split_by_voice(line, [ws], [(0.0, 1.4, 0), (1.5, 3.0, 1)])     # a word late: the
    assert [p[2] for p in parts] == ["So shall we start?", "Yes, I have the numbers here."]    # sentence decides
    assert parts[0][0] == 0.0 and parts[1][1] == 3.0 and parts[0][1] == parts[1][0] == words[1][0][0]
    assert speakers.assign(parts, [(0.0, 1.4, 0), (1.5, 3.0, 1)]) == [1, 2]
    # a blip of another voice, a line without word timings, and corrected text all stay whole
    assert speakers.split_by_voice(line, [ws], [(0.0, 1.2, 0), (1.2, 1.5, 1), (1.5, 3.0, 0)]) == (line, [ws])
    assert speakers.split_by_voice(line, None, [(0.0, 1.4, 0), (1.5, 3.0, 1)]) == (line, [None])
    assert speakers.split_by_voice([(0.0, 3.0, "Other")], [ws], [(0.0, 1.4, 0), (1.5, 3.0, 1)])[0] == [(0.0, 3.0, "Other")]
