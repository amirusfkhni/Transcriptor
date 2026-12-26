"""Both languages in one file, and the live captions window."""

import re
import zipfile

from transcriptor import bilingual

UNITS = [(0.0, 3.0, "Good morning, everyone."),
         (3.0, 15.0, "Today we look at how the results of the second study differ from those of the first one, and what "
                     "that means for the people who took part in it, in every one of the five countries."),
         (20.0, 22.0, "Thank you.")]
LINES = ["صبح همگی بخیر.", "امروز می‌بینیم که نتایج مطالعهٔ دوم چه تفاوتی با مطالعهٔ اول دارد و این برای شرکت‌کنندگان در هر "
         "یک از پنج کشور چه معنایی دارد.", "ممنون."]


def test_subtitles_in_both_languages():
    made = bilingual.cues(UNITS, LINES)
    assert made[0] == (0.0, 3.0, UNITS[0][2], LINES[0])
    assert " ".join(a for _s, _e, a, _b in made) == " ".join(t for _s, _e, t in UNITS)      # nothing is lost
    assert " ".join(b for _s, _e, _a, b in made) == " ".join(LINES)
    assert all(len(a) <= 100 and len(b) <= 100 and a and b for _s, _e, a, b in made)
    assert all(x[1] <= y[0] + 1e-9 for x, y in zip(made, made[1:], strict=False))
    srt = bilingual.subtitles(UNITS, LINES)
    blocks = srt.strip().split("\n\n")
    assert blocks[0].split("\n") == ["1", "00:00:00,000 --> 00:00:03,000", UNITS[0][2], LINES[0]]
    assert len(blocks) == len(made) and max(len(line) for line in srt.splitlines()) <= 42
    assert bilingual.subtitles(UNITS, LINES, vtt=True).startswith("WEBVTT\n\n1\n00:00:00.000 -->")


def test_a_language_without_spaces():
    said = "今日は二つ目の研究の結果が一つ目とどう違うのか、そしてそれが参加した人々にとって何を意味するのかを見ていきます。" * 3
    made = bilingual.cues([(0.0, 20.0, said)], ["word " * 50])
    assert "".join(a for _s, _e, a, _b in made) == said and all(a and b for _s, _e, a, b in made)


def test_a_document_in_both_languages(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    page = window.review.translation
    page.media, page.units, page.lines = tmp_path / "talk.mp3", UNITS, LINES
    out = tmp_path / "both.docx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), "Word document, both languages (*.docx)"))
    page.save_as()
    xml = zipfile.ZipFile(out).read("word/document.xml").decode()
    paras = re.findall(r"<w:p>.*?</w:p>", xml, re.S)
    assert ["<w:bidi/>" in p for p in paras[2:]] == [False, True, False, True]
    out = tmp_path / "both.srt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), "SRT subtitles, both languages (*.srt)"))
    page.save_as()
    assert LINES[2] in out.read_text(encoding="utf-8") and UNITS[2][2] in out.read_text(encoding="utf-8")
    page.units = [(-1.0, -1.0, t) for _s, _e, t in UNITS]
    page.save_as()
    assert "Subtitles need times" in page.problem_text.text()


def test_live_captions(window, monkeypatch):
    window.show()
    c = window.captions
    monkeypatch.setattr(type(window.recording), "active", property(lambda self: True))
    window.toggle_captions()
    assert c.isVisible()
    window._on_live_text("line", {"start": 0.0, "text": "Hello everyone."})
    window._on_live_text("draft", {"lines": [(2.0, "And wel")]})
    assert (c.said, c.draft) == ("Hello everyone.", "And wel")
    c.grab()
    window._on_live_text("line", {"start": 2.0, "text": "And welcome."})
    assert (c.said, c.draft) == ("Hello everyone. And welcome.", "")
    size = window.cfg.captions_size
    c.resize_text(1)
    assert window.cfg.captions_size > size
    c.move(120, 90)
    window.toggle_captions()
    assert not c.isVisible() and window.cfg.captions_at[:2] == [120, 90]
    window.cfg.captions_at = [90000, 90000, 400, 100]             # that screen is gone
    c.open()
    assert window.screen().availableGeometry().contains(c.geometry().center())
    monkeypatch.undo()                                            # or closing would ask about the recording
