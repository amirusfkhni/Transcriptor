"""What changes on a Mac: where things are kept and how shortcuts are written."""

import sys
from pathlib import Path

import pytest

from transcriptor import config, core, i18n, macos, updates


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


def test_keys_that_macos_uses_itself_are_different_ones(monkeypatch):
    monkeypatch.setattr(i18n, "_MAC", False)
    assert i18n.keys("Ctrl+H") == "Ctrl+H" and i18n.here("Windows", "Mac") == "Windows"
    monkeypatch.setattr(i18n, "_MAC", True)
    assert i18n.keys("Ctrl+H") == "Ctrl+Shift+L" and i18n.keys("Ctrl+O") == "Ctrl+O"
    shown = {"Ctrl+H": "⇧⌘L", "Ctrl+M": "⇧⌘M", "Ctrl+Space": "⌘P", "Ctrl+Y": "⇧⌘Z", "F1": "⌘/", "F3": "⌘G",
             "Shift+F3": "⇧⌘G", "Alt+Left": "⌥←", "Ctrl+Shift+F": "⇧⌘F"}
    for written, symbols in shown.items():
        assert i18n.keys_label(written) == symbols, written
    assert i18n.tr("Back 5 seconds  (Alt+Left)") == "Back 5 seconds  (⌥←)"


def _helper(tmp_path, code):
    script = tmp_path / "helper.py"
    script.write_text("import sys, struct, time\n" + code)
    return [sys.executable, "-u", str(script)]


def test_the_macs_sound_comes_in_and_quiet_is_silence(tmp_path):
    source = macos.SystemSound(_helper(tmp_path, """
sys.stderr.write("ready\\n"); sys.stderr.flush()
sys.stdout.buffer.write(struct.pack("<f", 0.5) * 6000); sys.stdout.buffer.flush()
sys.stdin.read()
"""))
    with source:
        first, second = source.record(4800), source.record(4800)
        assert (first == 0.5).all()
        assert (second[:1200] == 0.5).all() and not second[1200:].any()      # nothing plays: silence, on time
        process = source._process
    assert process.poll() is not None                                        # and nothing is left running


def test_the_macs_sound_says_why_it_cant_be_recorded(tmp_path):
    with pytest.raises(RuntimeError, match="not allowed"), \
            macos.SystemSound(_helper(tmp_path, "sys.exit('not allowed')")):
        pass
    source = macos.SystemSound(_helper(tmp_path, "sys.stderr.write('ready\\n')\nsys.exit('the display is gone')"))
    with pytest.raises(RuntimeError), source:                                # it ended while recording
        for _ in range(20):
            source.record(4800)


def test_the_record_window_asks_for_what_macos_wants(window, monkeypatch):
    from transcriptor.gui import record
    allowed, opened = {"sound": False, "mic": "yes"}, []
    monkeypatch.setattr(record.sys, "platform", "darwin")
    monkeypatch.setattr(record.recording, "can_record_system", lambda: True)
    monkeypatch.setattr(record.macos, "sound_access", lambda ask=False: allowed["sound"])
    monkeypatch.setattr(record.macos, "microphone_access", lambda: allowed["mic"])
    monkeypatch.setattr(record.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    dlg = record.RecordDialog(window.cfg, window)
    dlg.what.set_value("call")
    dlg._refresh()
    assert not dlg.go.isEnabled() and not dlg.allow.isHidden() and "Screen & System Audio" in dlg.hint.text()
    dlg.allow.click()
    assert opened == [macos.SOUND_SETTINGS]
    dlg._on_allowed(True)
    assert dlg.go.isEnabled() and dlg.allow.isHidden()
    allowed["mic"] = "no"
    dlg._refresh()
    assert not dlg.go.isEnabled() and "Microphone" in dlg.hint.text()
    dlg.close()


def test_a_mac_has_a_menu_bar_with_every_command(window, monkeypatch):
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QLineEdit

    from transcriptor.gui.menubar import MenuBar
    monkeypatch.setattr(i18n, "_MAC", True)
    names = ["Ctrl+O", "Ctrl+Shift+O", "Ctrl+Shift+S", "Ctrl+L", "Ctrl+Shift+R", "Ctrl+M", "Ctrl+Return", "Ctrl+E",
             "Ctrl+,", "Ctrl+V", "Ctrl+F", "F3", "Shift+F3", "Ctrl+R", "Ctrl+H", "Ctrl++", "Ctrl+-", "Ctrl+0", "F1"]
    done, wanted = [], {n: lambda n=n: done.append(n) for n in names} | {"Escape": None}
    bar = MenuBar(window, wanted)
    assert list(wanted) == ["Escape"]                                         # the rest is in the menus
    items = [a for a in bar.findChildren(QAction) if a.shortcut().toString()]
    used = [a.shortcut().toString() for a in items]
    assert len(used) == len(set(used)), used                                  # no key means two things
    next(a for a in items if a.text() == "Library").trigger()
    paste = next(a for a in items if a.text() == "Paste")
    box = QLineEdit(window)
    monkeypatch.setattr("transcriptor.gui.menubar.QApplication.focusWidget", lambda: None)
    paste.trigger()
    assert done == ["Ctrl+H", "Ctrl+V"]                                       # files, when nothing is typed in
    monkeypatch.setattr("transcriptor.gui.menubar.QApplication.focusWidget", lambda: box)
    paste.trigger()
    assert done == ["Ctrl+H", "Ctrl+V"]


def test_the_update_for_this_kind_of_mac(monkeypatch):
    import platform
    release = {"assets": [{"name": f"Transcriptor-2.0.0-mac-{k}.dmg", "browser_download_url": k}
                          for k in ("intel", "apple-silicon")]}
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    assert updates._mac_file(release) == "apple-silicon"
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    assert updates._mac_file(release) == "intel"
    assert updates._mac_file({"assets": []}) == ""


def test_a_trackpad_changes_the_text_size_step_by_step():
    from types import SimpleNamespace

    from transcriptor.gui.widgets import wheel_steps
    view = SimpleNamespace()

    def turned(y):
        return wheel_steps(view, SimpleNamespace(angleDelta=lambda: SimpleNamespace(y=lambda: y)))
    assert [turned(120), turned(-120)] == [1, -1]                              # a mouse wheel
    assert sum(turned(8) for _ in range(30)) == 2                             # a trackpad: 240 in small bits
    assert turned(0) == 0
