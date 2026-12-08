"""1.7: models made for one language."""

from transcriptor import cli, core
from transcriptor.config import AppConfig


def test_a_language_with_its_own_model_uses_it():
    cfg = AppConfig()
    cfg.language = "ja"
    assert cfg.run_model == "ja-kotoba" and cfg.to_core().model == "ja-kotoba"
    cfg.special_model = False
    assert cfg.run_model == cfg.model
    cfg.special_model, cfg.task = True, "translate"            # translating still uses Large
    assert cfg.run_model == "large"
    cfg.task, cfg.language = "transcribe", None                 # auto-detect: the general model
    assert cfg.run_model == cfg.model
    assert core.model_label("fa-whisper") == "Persian Whisper"
    assert core.MODEL_FILES["he-ivrit"][0] == "ivrit-ai/whisper-large-v3-turbo-ct2"


def test_the_settings_offer_the_language_model(window):
    panel = window.settings_panel
    window.cfg.language = "fa"
    panel.load(window.cfg)
    assert not panel.special_box.isHidden() and "experimental" in panel.special_title.text()
    window.cfg.language = "en"
    panel.load(window.cfg)
    assert panel.special_box.isHidden()


def test_the_command_line_picks_the_language_model(media_dir, monkeypatch, fake_engine):
    eng = []
    monkeypatch.setattr(core, "Engine", lambda: eng.append(fake_engine()) or eng[-1])
    cli.main([str(media_dir / "a.mp3"), "-l", "sv", "-q"])
    assert eng[-1].loaded == "sv-kb"
    cli.main([str(media_dir / "b.wav"), "-l", "sv", "-q", "--general-model"])
    assert eng[-1].loaded == "turbo"


def test_an_update_is_offered_once_a_day(window, monkeypatch):
    from transcriptor import updates
    assert not updates.ENABLED                                  # off until the repository is public
    assert updates.newer("1.10.0", "1.9.3") and not updates.newer("1.6.0", "1.6.0")
    monkeypatch.setattr(updates, "ENABLED", True)
    monkeypatch.setattr(updates, "latest", lambda timeout=10: ("99.0.0", "https://example.com/release"))
    window.cfg.last_update_check = 0
    window.check_for_update()
    from test_review import pump
    pump(lambda: not window.update_bar.isHidden(), 3)
    assert "99.0.0" in window.update_bar.text.text()
    assert not updates.due(window.cfg.last_update_check)        # not again today
    window._skip_update("99.0.0")
    window.update_bar.hide()
    window.cfg.last_update_check = 0
    window.check_for_update()
    pump(seconds=0.5)
    assert window.update_bar.isHidden()                          # that version was skipped
