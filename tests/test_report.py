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

