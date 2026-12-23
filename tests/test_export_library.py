"""1.6: exporting in every format, converting files, subtitled videos, the Library, saved settings,
a video's own subtitles and noise reduction."""

import json
import threading
from pathlib import Path

import numpy as np
import pytest

from test_review import LINES, WORDS, finished, open_review, pump, tone  # noqa: F401  (fixtures)
from transcriptor import core, exports, history, video
from transcriptor.config import AppConfig

META = {"file": "talk.wav", "language": "en", "speaker_names": {"1": "Ana"}}


@pytest.mark.parametrize("fmt", [k for k, *_ in exports.EXPORTS])
def test_every_format_can_be_written(tmp_path, fmt):
    out = exports.write(fmt, tmp_path / ("t" + exports.SUFFIX[fmt]), LINES, WORDS, [1, 2, 1], META)
    data = out.read_bytes()
    assert data
    if fmt in ("srt", "vtt", "ass", "lrc", "time", "tsv", "json", "otr"):
        back = exports.read(out)
        assert back is not None and len(back.segments) >= 2
        assert any("Goodbye" in t for _s, _e, t in back.segments)


def test_formats_carry_names_and_times():
    md = exports.render("md", LINES, None, [1, 2, 1], META)
    assert "**Ana:** Hello there, friend." in md and "**[0:02]**" in md
    assert "[00:02.50]Speaker 2: This is a tset." in exports.render("lrc", LINES, None, [1, 2, 1], META)
    assert "Dialogue: 0,0:00:06.00,0:00:08.00,Default,Ana," in exports.render("ass", LINES, None, [1, 2, 1], META)
    tsv = exports.render("tsv", LINES, None, [1, 2, 1], META).splitlines()
    assert tsv[0] == "start\ttext".replace("\t", "\tend\tspeaker\t") and tsv[2].startswith("2.50\t5.00\tSpeaker 2")
    eaf = exports.render("eaf", LINES, None, [1, 2, 1], META)
    assert 'TIER_ID="Ana"' in eaf and 'TIME_VALUE="6000"' in eaf
    otr = json.loads(exports.render("otr", LINES, None, None, META))
    assert 'data-timestamp="2.5"' in otr["text"]


def test_the_web_page_plays_the_recording(tmp_path):
    media = tone(tmp_path / "talk.wav", secs=3)
    page = exports.render("html", LINES, None, [1, 2, 1], META, media, include_audio=True)
    assert "<audio" in page and "data:audio/mp4;base64," in page and 'data-s="2.50"' in page
    assert "Ana:" in page and "<audio" not in exports.render("html", LINES, None, None, META)


def test_a_video_gets_its_subtitles_burned_in(tmp_path, qapp):
    import av
    src = tmp_path / "clip.mp4"
    with av.open(str(src), "w") as c:
        v = c.add_stream("libx264", rate=25)
        v.width, v.height, v.pix_fmt = 320, 180, "yuv420p"
        for _ in range(50):
            for p in v.encode(av.VideoFrame.from_ndarray(np.zeros((180, 320, 3), np.uint8), format="rgb24")):
                c.mux(p)
        for p in v.encode(None):
            c.mux(p)
    assert video.has_video(src)
    seen = []
    out = video.burn(src, [(0.2, 1.5, "Hello")], tmp_path / "out.mp4", seen.append)
    with av.open(str(out)) as c:
        frames = [f.to_ndarray(format="rgb24") for f in c.decode(video=0)]
    assert len(frames) == 50
    assert frames[20][140:175].max() > 200 and frames[45][140:175].max() < 30     # white text, then none
    stop = threading.Event()
    stop.set()
    with pytest.raises(core.StopTranscription):
        video.burn(src, [(0.2, 1.5, "Hello")], tmp_path / "x.mp4", cancel=stop)
    assert not (tmp_path / "x.mp4").exists()


def test_export_from_the_review_and_convert_a_file(window, finished, monkeypatch):  # noqa: F811
    from transcriptor.gui import export_dialog
    media, outs = finished
    review = open_review(window, media, outs)
    shown = []

    def fake_exec(self):
        shown.append(self)
        row = next(i for i in range(self.list.count()) if self.list.item(i).data(0x0100) == "srt")
        self.list.setCurrentRow(row)
        self.export()
        pump(lambda: self.worker is None, 5)
        return 1
    monkeypatch.setattr(export_dialog.ExportDialog, "exec", fake_exec)
    review.model.rename_speaker(1, "Ana") if review.model.speaker_ids() else None
    window.export_transcript()
    d = shown[0]
    assert d.saved == media.with_suffix(".srt") and "Hello there" in d.saved.read_text(encoding="utf-8")
    assert window.cfg.last_export == "srt"
    # Converting: an SRT made elsewhere becomes another format.
    monkeypatch.setattr("transcriptor.gui.main_window.QFileDialog.getOpenFileName",
                        lambda *a, **k: (str(d.saved), ""))

    def to_md(self):
        row = next(i for i in range(self.list.count()) if self.list.item(i).data(0x0100) == "md")
        self.list.setCurrentRow(row)
        self.export()
        pump(lambda: self.worker is None, 5)
        shown.append(self)
        return 1
    monkeypatch.setattr(export_dialog.ExportDialog, "exec", to_md)
    window.convert_file()
    assert shown[-1].saved.suffix == ".md" and "Goodbye now." in shown[-1].saved.read_text(encoding="utf-8")


def test_the_library_finds_what_was_said_and_tags(window, finished):  # noqa: F811
    media, outs = finished
    history.add(history.Entry(media=str(media), outputs=[str(o) for o in outs], session="earlier"))
    history.add(history.Entry(media=str(media.with_name("other.wav")), outputs=[], session="earlier"))
    window.refresh_history()
    model = window.history.model
    model.set_query("goodbye")
    found = model.visible_entries()
    assert [e.media for e in found] == [str(media)] and "Goodbye now." in model.snippets[found[0].id]
    window.history.view.setCurrentIndex(model.index(1))
    window.history.tag_selected("Lectures, #week 3")
    assert history.load()[-1].tags == ["Lectures", "week 3"] or history.load()[0].tags == ["Lectures", "week 3"]
    model.set_query("#lect")
    assert len(model.visible_entries()) == 1
    model.set_query("#nothing")
    assert model.visible_entries() == []


def test_saved_settings_switch_in_one_click(tmp_path, monkeypatch):
    from transcriptor import config
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    cfg = AppConfig()
    cfg.language, cfg.formats, cfg.speakers = "fa", ["srt", "docx"], True
    cfg.save_preset("Interviews")
    cfg.language, cfg.formats, cfg.speakers = None, ["txt"], False
    cfg.save()
    again = AppConfig.load()
    assert again.use_preset("Interviews")
    assert (again.language, again.formats, again.speakers) == ("fa", ["srt", "docx"], True)
    assert not again.use_preset("Nope")


def test_a_videos_own_subtitles_are_used_instead_of_transcribing(window, media_dir, monkeypatch):
    monkeypatch.setenv("TRANSCRIPTOR_DATA_DIR", str(media_dir / "data"))
    media = tone(media_dir / "Talk [abc].m4a")
    subs = media_dir / "Talk [abc].es.vtt"
    subs.write_text("WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nHola a todos.\n\n"
                    "00:00:02.500 --> 00:00:04.000\n<v Ana>Gracias.\n", encoding="utf-8")
    window.cfg.formats = ["txt", "srt"]
    assert window._from_subtitles(media, subs)
    it = window.model.find(media)
    assert it.status == "done" and [Path(p).suffix for p in it.outputs] == [".txt", ".srt"]
    assert "Gracias." in Path(it.outputs[1]).read_text(encoding="utf-8")
    found = core.load_review(media, it.outputs)
    assert found.timed and found.meta["language"] == "es"


def test_noise_is_turned_down_and_speech_kept():
    from transcriptor.denoise import reduce_noise
    sr = 16000
    t = np.arange(sr * 20) / sr
    talk = np.sin(2 * np.pi * 0.5 * t) > 0
    speech = (0.3 * np.sin(2 * np.pi * 300 * t) * talk).astype(np.float32)
    rng = np.random.default_rng(1)
    noisy = speech + (0.05 * rng.standard_normal(len(t))).astype(np.float32)
    clean = reduce_noise(noisy)
    assert len(clean) == len(noisy)
    assert np.mean(clean[~talk] ** 2) < np.mean(noisy[~talk] ** 2) / 2.5          # quiet parts much quieter
    assert np.corrcoef(clean[talk], speech[talk])[0, 1] > 0.97                   # speech untouched


def test_noise_reduction_reaches_the_engine(media_dir, fake_engine):
    eng = fake_engine()
    core.run_batch(core.Settings(formats=("txt",), denoise=True), core.JobQueue([media_dir / "a.mp3"]),
                   lambda *a, **k: None, threading.Event(), eng)
    assert eng.options.get("denoise") is True


def test_interviews_go_to_qualitative_analysis_programs():
    text = exports.render("qda", [(0, 2, "Hello."), (2, 4.2, "Welcome."), (5, 3661.5, "Thank you.")], None, [1, 1, 2],
                          {"speaker_names": {"1": "Ana", "2": "Ben"}})
    assert text == "Ana: Hello. Welcome. #00:00:04-2#\n\nBen: Thank you. #01:01:01-5#\n"
