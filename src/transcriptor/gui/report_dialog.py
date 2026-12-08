"""Report a problem: the user reads exactly what will be sent, adds a note, and sends it."""

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
)

from .. import report
from ..config import config_dir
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
        self.setWindowTitle("Report a problem")
        self.setMinimumWidth(560)
        self.message, self.details, self.cfg, self.names = message, details, cfg, list(names)
        self.can_send = bool(report.endpoint())

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(8)
        root.addWidget(label("Report a problem", "title"))
        intro = ("Tell the developer what went wrong. You can read everything that will be sent below; "
                 "your recordings and transcripts are never included.")
        root.addWidget(label(intro, "muted", wrap=True))
        if message:
            root.addSpacing(2)
            root.addWidget(label(message, "warn", wrap=True))
        root.addSpacing(4)
        root.addWidget(label("What were you doing when it happened? (optional)", "label"))
        self.note = QPlainTextEdit()
        self.note.setPlaceholderText("e.g. I added a two-hour MP4 and pressed Start")
        self.note.setFixedHeight(70)
        root.addWidget(self.note)
        root.addWidget(label("Your email, if you'd like a reply (optional)", "label"))
        self.email = QLineEdit()
        self.email.setPlaceholderText("name@example.com")
        root.addWidget(self.email)
        self.keep_names = QCheckBox("Include file names (they can help find the cause)")
        self.keep_names.setChecked(True)
        root.addWidget(self.keep_names)

        root.addSpacing(4)
        root.addWidget(label("What will be sent", "label"))
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMinimumHeight(180)
        self.preview.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        root.addWidget(self.preview, 1)
        self.status = label("" if self.can_send else
                            "Sending isn't set up in this copy yet: copy the report or save it, then send it "
                            "to the developer.", "caption", wrap=True)
        root.addWidget(self.status)

        foot = QHBoxLayout()
        copy = IconButton("Copy", "copy", variant="ghost", color="text2", size=15)
        copy.clicked.connect(self._copy)
        save = IconButton("Save…", "download", variant="ghost", color="text2", size=15)
        save.clicked.connect(self._save)
        foot.addWidget(copy)
        foot.addWidget(save)
        foot.addStretch()
        cancel = IconButton("Close")
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.send_btn = IconButton("Send", "arrow-up", variant="primary", color="on_accent")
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
        self.status.setText("Copied. Paste it into an email to the developer.")

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save the report", str(Path.home() / "Transcriptor report.txt"),
                                              "Text (*.txt)")
        if path:
            try:
                Path(path).write_text(report.as_text(self.data()), encoding="utf-8")
                self.status.setText(f"Saved as {Path(path).name}.")
            except OSError as exc:
                self.status.setText(f"Couldn't save it: {exc.strerror or exc}")

    def _send(self):
        self.send_btn.setEnabled(False)
        self.status.setText("Sending…")
        self.sender_.send(self.data())

    def _sent(self, problem: str):
        self.send_btn.setEnabled(True)
        if problem:
            self.status.setText(problem)
            return
        self.status.setText("Sent. Thank you!")
        self.send_btn.setEnabled(False)
        self.send_btn.setText("Sent")

    def _style_titlebar(self):
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)

    def showEvent(self, e):
        super().showEvent(e)
        self._style_titlebar()
