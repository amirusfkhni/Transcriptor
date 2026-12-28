"""1.15: Telegram's TinyASR, through a stand-in for the helper program."""

import gzip
import hashlib
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from transcriptor import core, dictation, live, telegram
from transcriptor.config import AppConfig

HELPER = r'''
import json, struct, sys
i, o = sys.stdin.buffer, sys.stdout.buffer
def say(line):
    o.write(line.encode() + b"\n"); o.flush()
vad, lid, pack = (i.read(struct.unpack("<I", i.read(4))[0]) for _ in range(3))
if pack == b"broken":
    say("error not a model"); sys.exit()
say("ready en")
while line := i.readline().decode():
    kind, samples, *rest = line.rstrip("\n").split(" ", 4)
    sound = i.read(int(samples) * 4)
    if kind == "language":
        say("language - 0" if not any(sound) else "language no-Bokmål 0.91")
        continue
    code, beam, words = rest
    if words == "crash":
        sys.stderr.write("out of luck"); sys.exit(3)
    say("at 0.5")
    say("piece " + json.dumps([[0.5, 0.9, 0, "Hello", 0.42], [1.0, 1.4, 0, "there"], [1.4, 1.5, 1, "."], [2.0, 2.4, 0, code]]))
    say("piece " + json.dumps([[3.0, 3.5, 0, beam], [3.6, 3.8, 0, words]]))
    say("done")
'''


@pytest.fixture
def helper(tmp_path, monkeypatch):
    path = tmp_path / "helper.py"
    path.write_text(HELPER, encoding="utf-8")
    monkeypatch.setenv("TRANSCRIPTOR_TINY", str(path))
    return path


@pytest.fixture
def hub(tmp_path, monkeypatch):
    """Small files in place of Telegram's; what is asked for is noted."""
    asked = []
    packed = gzip.compress(b"model")
    known = (len(packed), hashlib.sha256(packed).hexdigest())
    monkeypatch.setattr(telegram, "SHARED", dict.fromkeys(telegram.SHARED, known))
    monkeypatch.setattr(telegram, "PACKS", {p: (v[0], *known) for p, v in telegram.PACKS.items()})

    def fetch(url, dest, on_bytes, *_a, **_k):
        asked.append(url)
        dest.write_bytes(packed)
        on_bytes(len(packed))
    monkeypatch.setattr(core, "_fetch", fetch)
    return asked


def test_the_table_of_languages_is_whole():
    assert len(telegram.PACKS) == 37
    codes = [c for codes, _s, _h in telegram.PACKS.values() for c in codes.split()]
    assert len(codes) == len(set(codes)) == len(telegram.PACK_OF)
    assert set(codes) <= set(core.LANGUAGE_NAMES)                    # every one can be chosen
    assert all(len(sha) == 64 and size > 3e7 for _c, size, sha in telegram.PACKS.values())
    assert set(telegram.CODES) <= set(codes)


def test_which_model_runs():
    assert core.model_for("telegram", "transcribe", "fa", special=True) == "telegram"
    assert core.model_for("telegram", "transcribe", None) == "telegram"
    assert core.model_for("telegram", "translate", "fa") == "small"        # it can't translate
    assert core.model_for("telegram", "transcribe", "cy") == "small"       # nor write Welsh
    assert core.model_for("large", "transcribe", "ckb") == "telegram"      # and only it knows Kurdish
    assert core.Settings(model="turbo", language="ku").model == "telegram"
    cfg = AppConfig()
    cfg.preset = "telegram"
    cfg.apply_preset()
    assert cfg.run_model == "telegram" and core.model_label("telegram") == "Telegram"


def test_files_come_once_from_the_known_version(tmp_path, hub):
    seen = []
    assert not telegram.ready(tmp_path) and core.locate_model("telegram", tmp_path) is None
    core.download_model("telegram", tmp_path, lambda done, total: seen.append((done, total)), language="fa")
    assert [u.rsplit("/", 1)[1] for u in hub] == ["silero_vad.onnx.gz", "tinylid.bin.gz", "fa.tzf.gz"]
    assert all(f"/TelegramMessenger/TinyASR/resolve/{telegram.REVISION}/models/" in u for u in hub)
    assert seen[-1][0] == seen[-1][1] and seen == sorted(seen)
    assert core.model_on_disk("telegram", tmp_path) and core.model_on_disk("telegram", tmp_path, "fa")
    assert not core.model_on_disk("telegram", tmp_path, "de") and telegram.packs_here(tmp_path) == ["fa"]
    core.download_model("telegram", tmp_path, language="fa")
    assert len(hub) == 3
    core.download_model("telegram", tmp_path, language="fr")               # the next language: one file
    assert len(hub) == 4
    core.delete_model("telegram", tmp_path)
    assert core.locate_model("telegram", tmp_path) is None


def test_a_recording_becomes_sentences(tmp_path, helper, hub):
    engine = core.Engine()
    engine.load("telegram", models_dir=tmp_path, language="nn")
    found, info = engine._model.transcribe(np.ones(5 * 16000), language="nn", beam_size=5, hotwords="Ada; Bo,\nAda")
    lines = list(found)
    assert [s.text for s in lines] == [" Hello there.", " no-Nynorsk", " 8 Ada,Bo"]
    assert (lines[0].start, lines[0].end) == (0.5, 1.5) and info.duration == 5
    assert [w.word for w in lines[0].words] == [" Hello", " there", "."]
    assert [w.probability for w in lines[0].words] == [0.42, None, None]
    first = engine._model._helper
    list(engine._model.transcribe(np.ones(16000), language="no")[0])
    assert engine._model._helper is first                                  # same file, same program
    process = first._process
    engine.unload()
    assert process.poll() is not None and engine._model is None


def test_the_language_is_found_out(tmp_path, helper, hub):
    model = telegram.Model(tmp_path)
    found, info = model.transcribe(np.r_[np.zeros(telegram.MINUTE), np.ones(16000)])
    assert (info.language, info.language_probability) == ("no", 0.91)
    assert next(iter(found)).text == " Hello there."
    found.close()                                                          # stopped half-way
    assert model._helper is None
    found, info = model.transcribe(np.zeros(16000))
    assert list(found) == [] and not info.language


def test_later_parts_and_starting_again(tmp_path, helper, hub):
    model = telegram.Model(tmp_path)
    found, _ = model.transcribe(np.ones(60 * 16000), language="en", clip_timestamps=[30.0])
    assert [round(s.start, 1) for s in found] == [30.5, 32.0, 33.0]
    model.close()


def test_what_goes_wrong_is_said(tmp_path, helper, hub, monkeypatch):
    model = telegram.Model(tmp_path)
    with pytest.raises(telegram.TelegramError, match="out of luck"):
        list(model.transcribe(np.ones(16000), language="en", hotwords="crash")[0])
    with pytest.raises(telegram.TelegramError, match="Welsh"):
        model.transcribe(np.ones(16000), language="cy")
    with pytest.raises(telegram.TelegramError, match="translate"):
        model.transcribe(np.ones(16000), language="en", task="translate")
    broken = telegram.folder(tmp_path) / "en-es-it-pt" / "models" / "en-es-it-pt.tzf.gz"
    data = broken.read_bytes()
    broken.write_bytes(data[:-6] + bytes(6))                               # the right size, the wrong content
    with pytest.raises(telegram.TelegramError, match="download"):
        list(model.transcribe(np.ones(16000), language="en")[0])
    assert not telegram.ready(tmp_path, "en")                              # fetched again the next time
    monkeypatch.setattr(telegram, "program", lambda: None)
    with pytest.raises(telegram.TelegramError, match="Install"):
        model.transcribe(np.ones(16000))


def test_long_lines_end_at_a_pause():
    words = [[i, i + 0.5, 0, f"w{i}"] for i in range(16)] + [[17, 17.5, 0, "after"]]
    assert [len(s.words) for s in telegram.lines(words)] == [16, 1]
    assert [s.text for s in telegram.lines([[0, 1, 0, "你"], [1, 2, 1, "好。"], [2, 3, 1, "我"]])] == [" 你好。", "我"]


def test_a_whole_run(tmp_path, helper, hub, monkeypatch):
    media = tmp_path / "talk.mp3"
    media.write_bytes(b"x")
    monkeypatch.setattr(core, "decode_audio", lambda *_a, **_k: np.ones(5 * 16000, dtype=np.float32))
    events = []
    core.run_batch(core.Settings(model="telegram", formats=("txt", "srt"), models_dir=tmp_path / "m", language="sv"),
                   core.JobQueue([media]), lambda k, **d: events.append((k, d)), threading.Event(), core.Engine())
    assert [k for k, _ in events][-2:] == ["file_done", "done"]
    assert "Hello there." in (tmp_path / "talk.txt").read_text(encoding="utf-8")
    assert "00:00:00,500 --> " in (tmp_path / "talk.srt").read_text(encoding="utf-8")


def test_live_text_and_dictation_use_it(tmp_path, helper, monkeypatch):
    here = set()
    monkeypatch.setattr(core, "model_on_disk", lambda name, _dir=None, _lang=None: name in here)
    assert live.pick_model(tmp_path, language="fa") == "telegram"
    assert live.pick_model(tmp_path) == "base"                              # a few words are too little to tell
    assert live.pick_model(tmp_path, gpu=True, wanted="turbo", language="fa") == "turbo"
    assert live.pick_model(tmp_path, language="cy") == "base"
    loaded = []

    def load(name, **options):
        loaded.append((name, options.get("language")))
        if name == "telegram":
            raise core.DownloadError("no internet")
    d = dictation.Dictation(None, engine=SimpleNamespace(load=load, unload=lambda: None))
    with pytest.raises(core.DownloadError):
        d._load(None, "cpu", "", None, "fa")
    here.add("base")
    live.load(d.engine, "telegram", "fa")                                   # without internet: what is here
    assert loaded == [("telegram", "fa"), ("telegram", "fa"), ("base", None)]
    whisper, tiny = SimpleNamespace(loaded_model="base"), SimpleNamespace(loaded_model="telegram")
    assert core.said_before(whisper, "Ada", "and then") == {"initial_prompt": "Ada and then"}
    assert core.said_before(tiny, "Ada", "and then") == {"hotwords": "Ada"}


def test_the_settings_say_what_happens(window, monkeypatch):
    panel = window.settings_panel
    panel.preset.set_value("telegram", emit=True)
    assert window.cfg.model == "telegram" and "Telegram model" in panel.preset_hint.text()
    window.cfg.language = "cy"
    panel.load(window.cfg)
    assert "doesn't know Welsh" in panel.preset_hint.text() and "Small" in panel.preset_hint.text()
    window.cfg.language, window.cfg.task = "fa", "translate"
    panel.load(window.cfg)
    assert "can't translate" in panel.preset_hint.text() and "Turbo can't" not in panel.task_hint.text()
    window.cfg.task = "transcribe"
    panel.load(window.cfg)
    assert panel.special_box.isHidden()


def test_the_models_window_lists_its_languages(window, tmp_path, hub, monkeypatch):
    from transcriptor.gui.models_dialog import ModelsDialog
    window.cfg.models_dir, window.cfg.language = str(tmp_path / "m"), "fa"
    dialog = ModelsDialog(window.cfg, window.downloads)
    row = dialog.rows["telegram"]
    assert "Persian" in row.state.text() and not row.get_btn.isHidden()
    core.download_model("telegram", tmp_path / "m", language="fa")
    dialog.refresh()
    assert row.state.text().endswith("Persian") and row.get_btn.isHidden()
    window.cfg.language = "de"
    dialog.refresh()
    assert not row.get_btn.isHidden() and not row.del_btn.isHidden()
    dialog.deleteLater()


def test_the_real_program(tmp_path):
    """With the built helper and downloaded files, when both are here (see docs/development.md)."""
    import os
    models = os.environ.get("TRANSCRIPTOR_TINY_MODELS")
    if not models or telegram.program() is None:
        pytest.skip("needs the helper and its files")
    model = telegram.Model(Path(models))
    found, info = model.transcribe(np.zeros(16000 * 3))
    assert list(found) == [] and not info.language
    model.close()
