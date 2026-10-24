"""The live transcript pane."""

import re

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import QTextEdit

from .. import core
from . import icons
from .theme import theme

_RTL = re.compile(r"[֐-ࣿיִ-﷿ﹰ-﻿]")   # Hebrew / Arabic / Persian


class TranscriptView(QTextEdit):
    zoomed = Signal(int)                       # new text size in pixels (Ctrl+wheel / Ctrl+plus)
    MIN_PX, MAX_PX = 11, 28

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFrameShape(QTextEdit.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(18)
        self._entries = []                     # kept so a theme change can re-colour everything
        self.font_px = 15
        self.show_times = True
        self.empty_hint = "Add files, then press Start"
        self._query = ""
        theme.changed.connect(self.rerender)

    # -- view options ------------------------------------------------------ #
    def set_view(self, font_px: int, show_times: bool):
        font_px = max(self.MIN_PX, min(self.MAX_PX, int(font_px)))
        if (font_px, show_times) != (self.font_px, self.show_times):
            self.font_px, self.show_times = font_px, show_times
            self.rerender()

    def zoom(self, step: int):
        """Ctrl+plus / Ctrl+minus; step 0 goes back to the default size."""
        px = 15 if step == 0 else max(self.MIN_PX, min(self.MAX_PX, self.font_px + step))
        if px != self.font_px:
            self.set_view(px, self.show_times)
            self.zoomed.emit(px)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.zoom(1 if e.angleDelta().y() > 0 else -1)
            e.accept()
        else:
            super().wheelEvent(e)

    # -- find ----------------------------------------------------------------- #
    def find_text(self, query: str, backwards: bool = False) -> tuple[int, int]:
        """Highlight every match and move to the next one. Returns (current, total)."""
        self._query = query
        doc = self.document()
        selections, matches = [], []
        if query:
            fmt = QTextCharFormat()
            fmt.setBackground(theme.t.accent_soft)
            cur = doc.find(query, 0)
            while not cur.isNull():
                matches.append(cur)
                sel = QTextEdit.ExtraSelection()
                sel.cursor, sel.format = cur, fmt
                selections.append(sel)
                cur = doc.find(query, cur)
        self.setExtraSelections(selections)
        if not matches:
            return 0, 0
        flags = QTextDocument.FindBackward if backwards else QTextDocument.FindFlag(0)
        found = doc.find(query, self.textCursor(), flags)
        if found.isNull():                      # wrap around
            found = matches[-1] if backwards else matches[0]
        self.setTextCursor(found)
        self.ensureCursorVisible()
        index = next((i for i, m in enumerate(matches) if m.position() == found.position()), 0)
        return index + 1, len(matches)

    def clear_find(self):
        self._query = ""
        self.setExtraSelections([])
        cur = self.textCursor()
        cur.clearSelection()
        self.setTextCursor(cur)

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
        ratio = bar.value() / bar.maximum() if bar.maximum() else 0.0
        self.clear()
        for i, entry in enumerate(self._entries):
            self._render(entry, first=i == 0)
        bar.setValue(bar.maximum() if stick else int(ratio * bar.maximum()))
        if self._query:
            self.find_text(self._query)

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

        px = self.font_px
        small = max(11, px - 2)
        if kind == "seg":
            if self.show_times:
                put(entry[1], t.text3, small)
                put("   ", t.text3, small)
            put(entry[2], t.text, px)
        elif kind == "meta":
            put(entry[1], t.text3, small)
        else:
            put(entry[1], t.success if kind == "ok" else t.error, max(12, px - 1), QFont.DemiBold)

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
        p.drawText(QRectF(24, h / 2 + 18, w - 48, 44), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                   self.empty_hint)
        p.end()
