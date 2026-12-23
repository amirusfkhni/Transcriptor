"""The interface of online transcription: the Settings choice and its notice, per-file choices in
the queue, the Start button, the Library label, and finishing on this computer after a failure."""

from pathlib import Path

import pytest

from transcriptor import core, history


@pytest.fixture
def agree(monkeypatch):
    """Answer the one-time upload notice: True = Transcribe online, False = Cancel."""
    from transcriptor.gui import main_window, settings_panel
    answer = {"value": True, "asked": []}

    def fake(parent, cfg, service):
        answer["asked"].append(service)
        if answer["value"]:
            cfg.online_agreed = list(dict.fromkeys([*cfg.online_agreed, service]))
        return answer["value"]
    monkeypatch.setattr(settings_panel, "agree_to_upload", fake)
    monkeypatch.setattr(main_window, "agree_to_upload", fake)
    return answer


def choose_online(window, service="openai"):
    panel = window.settings_panel
    panel.online_service.setCurrentIndex(panel.online_service.findData(service))
    panel.engine.set_value("online", emit=True)


def test_online_needs_the_notice_first(window, agree):
    agree["value"] = False
    choose_online(window)
    assert window.cfg.online == "" and window.settings_panel.engine.value() == "local"
    agree["value"] = True
    choose_online(window)
    assert window.cfg.online == "openai" and "openai" in window.cfg.online_agreed
    assert window.settings_panel.online_box.isVisibleTo(window.settings_panel)
    assert window.settings_panel.summary.startswith("Online · OpenAI")
    assert window.cfg.to_core().online == "openai"


def test_an_unagreed_service_in_the_settings_file_is_ignored(tmp_path, monkeypatch):
    from transcriptor import config
    monkeypatch.setattr(config, "config_dir", lambda: tmp_path)
    (tmp_path / "settings.json").write_text('{"online": "gemini"}', encoding="utf-8")
    assert config.AppConfig.load().online == ""          # never uploads without the notice


def test_start_says_online_and_rows_say_where(window, agree, media_dir):
    window.add_paths([media_dir / "a.mp3", media_dir / "b.wav"])
    assert window.run_btn.text() == "Start"
    choose_online(window, "groq")
    assert window.run_btn.text() == "Start online" and "Groq" in window.run_btn.toolTip()
    a, b = window.model.items
    assert window.set_engine([b], "local")
    delegate = window.queue.itemDelegate()
    assert "Online · Groq" in delegate._status_text(a)[0]
    assert "On this computer" in delegate._status_text(b)[0]
    window.set_engine([a], "local")
    assert window.run_btn.text() == "Start"              # nothing will be uploaded now


def test_a_file_can_go_online_while_settings_stay_local(window, agree, media_dir):
    window.add_paths([media_dir / "a.mp3"])
    item = window.model.items[0]
    assert window.set_engine([item], "gemini") and agree["asked"] == ["gemini"]
    assert window.file_engines[item.path] == "gemini" and window.run_btn.text() == "Start online"
    settings = window.cfg.to_core()
    settings.engines = window.file_engines
    assert settings.engine_for(item.path) == "gemini"
    window.set_engine([item], "")
    assert item.path not in window.file_engines


def test_the_queue_menu_offers_every_engine(window, agree, media_dir):
    window.add_paths([media_dir / "a.mp3"])
    names = [a.text() for a in window.engine_menu.actions()]
    assert names[:2] == ["As in Settings", "This computer"]
    assert {"Online · OpenAI", "Online · Google Gemini", "Online · Groq"} <= set(names)


def test_after_a_failure_it_offers_to_finish_here(window, agree, media_dir, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    window.add_paths([media_dir / "a.mp3", media_dir / "b.wav"])
    choose_online(window)
    clicked = {}

    def fake_exec(box):
        clicked["text"] = box.text()
        here = next(b for b in box.buttons() if b.text() == "Finish on this computer")
        box.clickedButton = lambda: here
        return 0
    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    started = []
    monkeypatch.setattr(window, "start", lambda: started.append(True))
    window.on_event("online_failed", {"media": media_dir / "a.mp3", "service": "openai",
                                      "message": "Your OpenAI account has no credit left.", "reason": "credit"})
    window._offer_this_computer(window._online_failed)
    assert clicked["text"] == "Your OpenAI account has no credit left." and started
    assert all(it.engine == "local" for it in window.model.items)


def test_transcripts_made_online_are_labelled_in_the_library(window, media_dir):
    window.on_event("device", {"device": "online/openai/whisper-1", "note": ""})
    assert window.engine_key == "online:openai/whisper-1"
    window.add_paths([media_dir / "a.mp3"])
    item = window.model.items[0]
    window._record_history(item, [media_dir / "a.txt"])
    entry = next(e for e in history.load() if Path(e.media).name == "a.mp3")
    assert core.model_label(entry.model) == "Online · OpenAI"
    window.on_event("device", {"device": "cpu/int8", "note": ""})
    assert window.engine_key == ""


def test_language_without_a_confidence_is_shown_plainly(window):
    window.on_event("info", {"language": "es", "probability": None, "duration": 65.0})
    meta = [e[1] for e in window.transcript._live if e[0] == "meta"][-1]
    assert meta.startswith("Spanish") and "%" not in meta


def test_choosing_gemini_in_the_list_saves_the_models_id(window, agree):
    """The editable Gemini list shows names like "Gemini 3.8 Flash"; the id is what must be saved."""
    choose_online(window, "gemini")
    combo = window.settings_panel.online_model
    combo.setCurrentIndex(combo.findData("gemini-pro-latest"))
    assert window.cfg.online_models["gemini"] == "gemini-pro-latest"
    assert window.cfg.to_core().online_model == "gemini-pro-latest"
    combo.setEditText("Gemini 3.8 Flash")
    assert window.cfg.online_models["gemini"] == "gemini-3.8-flash"
    combo.setEditText("gemini-4-flash-preview")              # a newer model, typed in
    assert window.cfg.online_models["gemini"] == "gemini-4-flash-preview"


def test_find_models_fills_the_list_with_what_the_key_can_use(window, agree, monkeypatch, qapp):
    import time

    from transcriptor import online
    choose_online(window, "gemini")
    panel = window.settings_panel
    panel.online_key.setText("AIza-test")
    monkeypatch.setattr(online.Client, "models", lambda self: ["gemini-3.8-flash", "gemini-3.6-pro"])
    panel._online_find_models()
    for _ in range(100):
        qapp.processEvents()
        if panel.online_find.isEnabled():
            break
        time.sleep(0.02)
    combo = panel.online_model
    assert [combo.itemData(i) for i in range(combo.count())] == ["gemini-3.8-flash", "gemini-3.6-pro"]
    assert window.cfg.online_models["gemini"] == "gemini-3.8-flash"
    assert "2 models found" in panel.online_hint.text()
