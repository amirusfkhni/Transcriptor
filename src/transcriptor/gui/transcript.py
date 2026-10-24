"""The live transcript pane."""

import re

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTextEdit

from .. import core
from . import icons
from .theme import theme

_RTL = re.compile(r"[֐-ࣿיִ-﷿ﹰ-﻿]")   # Hebrew / Arabic / Persian


class TranscriptView(QTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFrameShape(QTextEdit.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(18)
        self._entries = []                     # kept so a theme change can re-colour everything
        theme.changed.connect(self.rerender)

    # -- public API ------------------------------------------------------- #
    def add_segment(self, start: float, text: str):
        self._add(("seg", core.format_timestamp(start)[:5], text))

    def add_meta(self, text: str):
        self._add(("meta", text))

    def add_result(self, text: str, ok: bool = True):
        self._add(("ok" if ok else "err", text))

    def clear_all(self):
        self._entries.clear()
        self.clear()

    def plain(self) -> str:
        return self.toPlainText().strip()

    # -- rendering ---------------------------------------------------------- #
    def _add(self, entry):
        self._entries.append(entry)
        bar = self.verticalScrollBar()
        stick = bar.value() >= bar.maximum() - 6
        self._render(entry, first=len(self._entries) == 1)
        if stick:
            bar.setValue(bar.maximum())

    def rerender(self):
        bar = self.verticalScrollBar()
        stick = bar.value() >= bar.maximum() - 6
        self.clear()
        for i, entry in enumerate(self._entries):
            self._render(entry, first=i == 0)
        if stick:
            bar.setValue(bar.maximum())

    def _render(self, entry, first: bool):
        t = theme.t
        kind = entry[0]
        rtl = kind == "seg" and bool(_RTL.search(entry[2]))
        block = QTextBlockFormat()
        block.setLineHeight(150, QTextBlockFormat.ProportionalHeight.value)
        block.setBottomMargin(10 if kind in ("seg", "ok", "err") else 2)
        block.setTopMargin(10 if kind == "meta" and not first else 0)
        block.setAlignment(Qt.AlignLeading)
        block.setLayoutDirection(Qt.RightToLeft if rtl else Qt.LeftToRight)

        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.End)
        if first:
            cursor.setBlockFormat(block)
        else:
            cursor.insertBlock(block)

        def put(text, color, px=15, weight=QFont.Normal):
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            f = QFont(theme.font_family)
            f.setPixelSize(px)
            f.setWeight(weight)
            fmt.setFont(f)
            cursor.insertText(text, fmt)

        if kind == "seg":
            put(entry[1], t.text3, 13)
            put("   ", t.text3, 13)
            put(entry[2], t.text, 15)
        elif kind == "meta":
            put(entry[1], t.text3, 13)
        else:
            put(entry[1], t.success if kind == "ok" else t.error, 14, QFont.DemiBold)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._entries:
            return
        t = theme.t
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.viewport().width(), self.viewport().height()
        p.drawPixmap(int(w / 2 - 20), int(h / 2 - 58), icons.pixmap("file-audio", t.text3, 40, 1.4))
        f = self.font()
        f.setPixelSize(15)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(t.text2))
        p.drawText(QRectF(0, h / 2 - 8, w, 26), Qt.AlignCenter, "Your transcript will appear here")
        f.setPixelSize(13)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(t.text3))
        p.drawText(QRectF(0, h / 2 + 18, w, 22), Qt.AlignCenter, "Add files, then press Start")
        p.end()
