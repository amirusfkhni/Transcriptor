"""Problem reports: sending them, saying why they couldn't be sent, and the dialog's layout."""

import ssl
from urllib.error import URLError

import pytest

from transcriptor import report


def test_a_dropped_connection_is_tried_again(monkeypatch):
    calls = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"

    def fake_urlopen(req, timeout=30, context=None):
        calls.append(req)
        if len(calls) == 1:
            raise URLError(ConnectionResetError(10054, "reset"))
        return Answer()
    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr(report.time, "sleep", lambda s: None)
    report.send({"what happened": "x"}, url="https://example.invalid/f/abc")
    assert len(calls) == 2 and calls[1].get_header("User-agent").startswith("Transcriptor")


@pytest.mark.parametrize("problem, words", [
    (URLError(ConnectionResetError(10054, "reset")), "cut off"),
    (URLError(TimeoutError("timed out")), "no answer in time"),
    (URLError(ssl.SSLCertVerificationError(1, "unable to get local issuer certificate")), "certificate"),
    (URLError(ssl.SSLEOFError(8, "EOF")), "secure connection"),
])
def test_why_it_couldnt_be_sent_is_said(monkeypatch, problem, words):
    def fake_urlopen(req, timeout=30, context=None):
        raise problem
    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr(report.time, "sleep", lambda s: None)
    with pytest.raises(OSError) as err:
        report.send({"what happened": "x"}, url="https://example.invalid/f/abc")
    assert "Couldn't reach the report service" in str(err.value) and words in str(err.value)


def test_the_status_line_never_runs_over_the_report(qapp):
    """The reported bug: a two-line message under "What will be sent" was drawn over the box."""
    from transcriptor.gui.report_dialog import ReportDialog
    dialog = ReportDialog("Transcribing stopped because of an unexpected error.", "details")
    dialog.show()
    dialog.resize(dialog.width(), dialog.minimumSizeHint().height())
    dialog._sent("Couldn't reach the report service (the connection was cut off). Check your internet "
                 "connection, or copy the report or save it instead.")
    qapp.processEvents()
    status, preview = dialog.status, dialog.preview
    assert status.geometry().top() >= preview.geometry().bottom()
    assert status.height() >= status.heightForWidth(status.width())
    dialog.close()



def test_a_mistyped_address_is_said_before_sending(qapp, monkeypatch):
    """The form service refuses the whole report for it (422)."""
    from transcriptor.gui.report_dialog import ReportDialog
    assert all(report.address_ok(a) for a in ("", " me@example.com ", "a.b+c@mail.example.co.uk"))
    assert not any(report.address_ok(a) for a in ("me", "me@", "me@example", "me @example.com", "a@b.c, d@e.f"))
    monkeypatch.setenv("TRANSCRIPTOR_REPORT_URL", "https://example.invalid/f")
    dialog, sent = ReportDialog("x"), []
    monkeypatch.setattr(dialog.sender_, "send", sent.append)
    dialog.email.setText("me@example")
    dialog.send_btn.click()
    assert not sent and "email address" in dialog.status.text() and dialog.send_btn.isEnabled()
    dialog.email.setText("me@example.com")
    dialog.send_btn.click()
    assert sent[0]["reply to"] == "me@example.com"


@pytest.mark.parametrize("code, words", [(429, "Try again later, or copy"), (403, "refused it (403). Copy")])
def test_a_refusal_says_what_to_do(monkeypatch, code, words):
    from urllib.error import HTTPError

    def refuse(req, timeout=30, context=None):
        raise HTTPError(req.full_url, code, "no", {}, None)
    monkeypatch.setattr("urllib.request.urlopen", refuse)
    with pytest.raises(OSError) as err:
        report.send({"what happened": "x"}, url="https://example.invalid/f")
    assert words in str(err.value)


def test_a_crash_is_told_the_next_time_and_a_power_cut_isnt(tmp_path, monkeypatch):
    log = tmp_path / "transcriptor.log"

    def session(says="", close=False):
        with open(log, "a", encoding="utf-8") as f:
            monkeypatch.setattr(report.sys, "stderr", f)
            f.write("Windows fatal exception: code 0x8001010d\n" if says == "before" else "")
            crash = report.started(tmp_path, log)
            f.write(says)
        monkeypatch.undo()
        if close:
            report.closed(tmp_path)
        return crash
    assert session("Fatal Python error: Segmentation fault\n  in spam\n") == ""
    assert "in spam" in session()                    # this session then ends without a word (the power went)
    assert session("Windows fatal exception: code 0x800706ba\n", close=True) == ""     # it went on, and closed well
    assert session() == ""


def test_an_error_that_keeps_happening_is_told_once(qapp, monkeypatch, tmp_path):
    import sys

    from transcriptor.gui import app, report_dialog
    told = []
    monkeypatch.setattr(app, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(report_dialog, "tell_problem", lambda w, message, details: told.append(message))
    monkeypatch.setattr(sys, "excepthook", None)
    monkeypatch.setattr(app.threading, "excepthook", None)
    app.install_crash_handler()

    def fail(n):
        if n:
            raise ValueError("again")
        raise KeyError("another")
    for n in (1, 1, 1, 0):
        try:
            fail(n)
        except Exception:
            sys.excepthook(*sys.exc_info())
    assert len(told) == 2 and "again" in told[0]


def test_a_huge_log_stays_small_enough_to_send(tmp_path):
    (tmp_path / "transcriptor.log").write_text("x" * 5_000_000 + "\nthe end\n")
    made = report.build("m", "d" * 1_000_000, None, tmp_path)
    assert len(report.as_text(made)) < 200_000 and "the end" in made["log"]
