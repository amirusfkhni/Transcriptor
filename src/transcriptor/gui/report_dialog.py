"""Report a problem: the user reads exactly what will be sent, adds a note, and sends it."""

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QSizePolicy,
    QVBoxLayout,
)

from .. import report
from ..config import config_dir
from ..i18n import tr
from . import winfx
from .theme import theme
from .widgets import IconButton, label


class _Sender(QObject):
    finished = Signal(str)               # "" = sent, else what went wrong

    def send(self, data: dict):
        def work():
            try:
                report.send(data)
            except OSError as exc:
                self.finished.emit(str(exc))
            else:
                self.finished.emit("")
        threading.Thread(target=work, name="report", daemon=True).start()


class ReportDialog(QDialog):
    def __init__(self, message: str = "", details: str = "", cfg=None, names=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Report a problem"))
        self.setMinimumWidth(560)
        self.message, self.details, self.cfg, self.names = message, details, cfg, list(names)
        self.can_send = bool(report.endpoint())

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(8)
        root.addWidget(label(tr("Report a problem"), "title"))
        intro = tr("Tell the developer what went wrong. You can read everything that will be sent below; your recordings and transcripts are never included. It is delivered by a form service, Formspree.")
        root.addWidget(label(intro, "muted", wrap=True))
        if message:
            root.addSpacing(2)
            root.addWidget(label(message, "warn", wrap=True))
        root.addSpacing(4)
        root.addWidget(label(tr("What were you doing when it happened? (optional)"), "label"))
        self.note = QPlainTextEdit()
        self.note.setPlaceholderText(tr("e.g. I added a two-hour MP4 and pressed Start"))
        self.note.setFixedHeight(70)
        root.addWidget(self.note)
        root.addWidget(label(tr("Your email, if you'd like a reply (optional)"), "label"))
        self.email = QLineEdit()
        self.email.setPlaceholderText(tr("name@example.com"))
        root.addWidget(self.email)
        self.keep_names = QCheckBox(tr("Include file names (they can help find the cause)"))
        self.keep_names.setChecked(True)
        root.addWidget(self.keep_names)

        root.addSpacing(4)
        root.addWidget(label(tr("What will be sent"), "label"))
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMinimumHeight(140)
        self.preview.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        root.addWidget(self.preview, 1)
        self.status = label("" if self.can_send else
                            tr("Sending isn't set up in this copy yet: copy the report or save it, then send it to the developer."), "caption", wrap=True)
        # Room for two lines is kept, so a longer message never runs over the box above it
        # (a wrapped label is otherwise given the height of one line when the dialog is laid out).
        self.status.setMinimumHeight(2 * self.status.fontMetrics().lineSpacing() + 4)
        self.status.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self.status.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        root.addSpacing(2)
        root.addWidget(self.status)

        foot = QHBoxLayout()
        copy = IconButton(tr("Copy"), "copy", variant="ghost", color="text2", size=15)
        copy.clicked.connect(self._copy)
        save = IconButton(tr("Save…"), "download", variant="ghost", color="text2", size=15)
        save.clicked.connect(self._save)
        foot.addWidget(copy)
        foot.addWidget(save)
        foot.addStretch()
        cancel = IconButton(tr("Close"))
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.send_btn = IconButton(tr("Send"), "arrow-up", variant="primary", color="on_accent")
        self.send_btn.clicked.connect(self._send)
        self.send_btn.setVisible(self.can_send)
        self.send_btn.setDefault(True)
        foot.addWidget(self.send_btn)
        root.addLayout(foot)

        self.sender_ = _Sender(self)
        self.sender_.finished.connect(self._sent)
        self.note.textChanged.connect(self._refresh)
        self.email.textChanged.connect(self._refresh)
        self.keep_names.toggled.connect(self._refresh)
        self._refresh()
        theme.changed.connect(self._style_titlebar)

    def data(self) -> dict:
        return report.build(self.message, self.details, self.cfg, config_dir(), self.note.toPlainText(),
                            self.email.text(), self.names, self.keep_names.isChecked())

    def _refresh(self):
        self.preview.setPlainText(report.as_text(self.data()))

    def _copy(self):
        QGuiApplication.clipboard().setText(report.as_text(self.data()))
        self._say(tr("Copied. Paste it into an email to the developer."))

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Save the report"), str(Path.home() / tr("Transcriptor report.txt")),
                                              tr("Text (*.txt)"))
        if path:
            try:
                Path(path).write_text(report.as_text(self.data()), encoding="utf-8")
                self._say(tr("Saved as {name}.").format(name=Path(path).name))
            except OSError as exc:
                self._say(tr("Couldn't save it: {value}").format(value=exc.strerror or exc))

    def _send(self):
        if not report.address_ok(self.email.text()):
            self._say(tr("Check your email address, or leave it empty."))
            self.email.setFocus()
            return
        self.send_btn.setEnabled(False)
        self._say(tr("Sending…"))
        self.sender_.send(self.data())

    def _sent(self, problem: str):
        self.send_btn.setEnabled(True)
        if problem:
            self._say(problem)
            return
        self._say(tr("Sent. Thank you!"))
        self.send_btn.setEnabled(False)
        self.send_btn.setText(tr("Sent"))

    def _say(self, text: str):
        """Show *text* under the report, making the window taller if it needs more lines."""
        self.status.setText(text)
        self.layout().activate()
        need = self.layout().totalHeightForWidth(self.width()) if self.layout().hasHeightForWidth() \
            else self.layout().totalMinimumSize().height()
        if need > self.height():
            self.resize(self.width(), need)

    def _style_titlebar(self):
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)

    def showEvent(self, e):
        super().showEvent(e)
        self._style_titlebar()


class ProblemPopup(QDialog):
    """Tells the user something went wrong, with the way to report it one click away. While it is
    open, further problems are added to it rather than stacking windows."""

    def __init__(self, report, settings=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Something went wrong"))
        self.setMinimumWidth(460)
        self._report, self._settings = report, settings
        self.problems: list = []                  # (message, details)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(8)
        self.title = label(tr("Something went wrong"), "title")
        root.addWidget(self.title)
        self.text = label("", "", wrap=True)
        root.addWidget(self.text)
        self.more = label("", "caption", wrap=True)
        root.addWidget(self.more)
        root.addWidget(label(tr("If you think this is a bug, send a report: it takes a moment, and the error is already filled in."), "muted", wrap=True))
        root.addSpacing(6)
        foot = QHBoxLayout()
        self.settings_btn = IconButton(tr("Open Settings"), "sliders", variant="ghost", color="text2", size=15)
        self.settings_btn.clicked.connect(self._open_settings)
        foot.addWidget(self.settings_btn)
        foot.addStretch()
        close = IconButton(tr("Close"))
        close.clicked.connect(self.close)
        foot.addWidget(close)
        self.report_btn = IconButton(tr("Report this problem"), "bug", variant="primary", color="on_accent", size=15)
        self.report_btn.setDefault(True)
        self.report_btn.clicked.connect(self._open_report)
        foot.addWidget(self.report_btn)
        root.addLayout(foot)
        theme.changed.connect(self._style_titlebar)

    def add(self, message: str, details: str = "", settings: bool = False):
        self.problems.append((message.strip(), details.strip()))
        n = len(self.problems)
        self.title.setText(tr("Something went wrong") if n == 1 else tr("{n} things went wrong").format(n=n))
        self.text.setText(message.strip())
        self.more.setText("" if n == 1 else tr("The latest is shown; the report includes all of them."))
        self.more.setVisible(n > 1)
        self.settings_btn.setVisible(settings and self._settings is not None)

    def _open_report(self):
        self.close()
        if len(self.problems) == 1:
            message, details = self.problems[0]
        else:
            message = "; ".join(m for m, _ in self.problems)[:400]
            details = "\n\n".join(f"{m}\n{d}" if d else m for m, d in self.problems)
        self._report(message, details)

    def _open_settings(self):
        self.close()
        if self._settings:
            self._settings()

    def _style_titlebar(self):
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)

    def showEvent(self, e):
        super().showEvent(e)
        self._style_titlebar()


def tell_problem(widget, message: str, details: str = ""):
    """Show *message* in the main window's problem window (or a window of its own)."""
    from PySide6.QtWidgets import QApplication
    candidates = [widget] if widget is not None else []
    candidates += QApplication.topLevelWidgets() if QApplication.instance() else []
    for w in candidates:
        while w is not None:
            if callable(getattr(w, "problem", None)) and hasattr(w, "report_problem"):
                w.problem(message, details)
                return
            w = w.parentWidget()
    popup = ProblemPopup(lambda m, d: ReportDialog(m, d, None, (), None).exec(), None, None)
    popup.add(message, details)
    popup.exec()
