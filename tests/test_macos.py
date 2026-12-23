"""What changes on a Mac: where things are kept and how shortcuts are written."""

import sys
from pathlib import Path

from transcriptor import config, core, i18n


def test_a_mac_keeps_everything_in_application_support(monkeypatch, tmp_path):
    monkeypatch.delenv("TRANSCRIPTOR_CONFIG_DIR", raising=False)
    monkeypatch.delenv("TRANSCRIPTOR_DATA_DIR", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    support = tmp_path / "Library" / "Application Support" / "Transcriptor"
    assert config.config_dir() == support
    assert core.app_data_dir() == support
    assert core.default_models_dir() == support / "models"


def test_shortcuts_are_written_the_mac_way():
    assert i18n.mac_keys("Settings  (Ctrl+,)") == "Settings  (⌘,)"
    assert i18n.mac_keys("Ctrl+Shift+O") == "⇧⌘O"
    assert i18n.mac_keys("Start  (Ctrl+Enter)") == "Start  (⌘↩)"
    assert i18n.mac_keys("Ctrl+Up") == "⌘↑"
    assert i18n.mac_keys("Replaced 2 times  ·  Ctrl+Z to undo") == "Replaced 2 times  ·  ⌘Z to undo"
    assert i18n.mac_keys("No shortcut here") == "No shortcut here"


def test_tr_only_rewrites_shortcuts_on_a_mac(monkeypatch):
    monkeypatch.setattr(i18n, "_MAC", False)
    assert i18n.tr("Add files  (Ctrl+O)") == "Add files  (Ctrl+O)"
    assert i18n.keys_label("Ctrl+H") == "Ctrl+H"
    monkeypatch.setattr(i18n, "_MAC", True)
    assert i18n.tr("Add files  (Ctrl+O)") == "Add files  (⌘O)"
    assert i18n.keys_label("Ctrl+Shift+L") == "⇧⌘L"
