"""The transcript pane: the live log of a batch, or one finished file's transcript."""

import re

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextOption,
)
from PySide6.QtWidgets import QTextEdit

from .. import core
from ..i18n import tr
from . import icons
from .theme import theme
from .widgets import wheel_steps

_RTL = re.compile(r"[֐-ࣿיִ-﷿ﹰ-﻿]")   # Hebrew / Arabic / Persian


class TranscriptView(QTextEdit):
    zoomed = Signal(int)                       # new text size in pixels (Ctrl+wheel / Ctrl+plus)
    line_clicked = Signal(object, float)       # a finished recording's line: (recording, its start)
    filled = Signal()                          # the first line arrived, or everything was cleared
    MIN_PX, MAX_PX = 11, 28

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setAccessibleName(tr("Live transcript"))
        self.setFrameShape(QTextEdit.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(18)
        self._live = []                        # the batch log, kept so it can be re-coloured
        self.font_px = 15
        self.show_times = True
        self.empty_hint = tr("Add files, then press Start")
        self.choosing = False                  # nothing open yet, beside the Library's list
        self._query = ""
        self.playable: set = set()             # recordings whose lines open for listening when clicked
        self.viewport().setMouseTracking(True)
        theme.changed.connect(self.rerender)

    def set_choosing(self, on: bool):
        if on != self.choosing:
            self.choosing = on
            self.viewport().update()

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
            if steps := wheel_steps(self, e):         # (a step of 0 would mean the default size)
                self.zoom(steps)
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
    @property
    def _entries(self):
        return self._live

    def add_file(self, name: str, media=None):
        """A heading for the next recording in the live log."""
        self._add(("file", name, media))

    def add_segment(self, start: float, text: str):
        self._add(("seg", start, text.strip()))

    def add_draft(self, start: float, text: str):
        """A line still being written by an online service: shown greyed until the real one replaces it."""
        self._add(("draft", start, text.strip()))

    def set_drafts(self, lines):
        """Replace the draft with *lines*: [(start, text)]."""
        self.clear_drafts()
        for start, text in lines:
            self.add_draft(start, text)

    def clear_drafts(self):
        if any(e[0] == "draft" for e in self._live):
            self._live[:] = [e for e in self._live if e[0] != "draft"]
            self.rerender()

    def add_meta(self, text: str):
        self._add(("meta", text))

    def add_result(self, text: str, ok: bool = True):
        self._add(("ok" if ok else "err", text))

    def clear_all(self):
        self._live.clear()
        self.clear()
        self.filled.emit()

    def show_live(self):
        """Back from a finished transcript: the log, scrolled to its newest lines."""
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())

    def plain(self) -> str:
        """Only the transcript, as shown: no status lines; timestamps only when they are visible.
        Recording names head each part when the live log holds more than one."""
        entries = self._entries
        several = sum(1 for e in entries if e[0] == "file") > 1
        out = []
        for e in entries:
            if e[0] == "file" and several:
                out.append(("\n" if out else "") + e[1])
            elif e[0] == "seg":
                stamp = core.format_clock(e[1]) + "   " if self.show_times and e[1] >= 0 else ""
                out.append(stamp + e[2])
        return "\n".join(out).strip()

    # -- clicking a line --------------------------------------------------------- #
    def _line_at(self, pos):
        """(recording, start) of the transcript line under *pos*, if its recording can be played."""
        block = self.cursorForPosition(pos).block()
        rect = self.document().documentLayout().blockBoundingRect(block)
        if not rect.contains(rect.center().x(), pos.y() + self.verticalScrollBar().value()):
            return None                            # below the last line
        i = block.blockNumber()
        entries = self._entries
        if not 0 <= i < len(entries) or entries[i][0] != "seg" or entries[i][1] < 0:
            return None
        media = next((e[2] for e in reversed(entries[:i]) if e[0] == "file"), None)
        return (media, entries[i][1]) if media is not None else None

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        hit = self._line_at(e.position().toPoint())
        ok = hit is not None and hit[0] in self.playable
        self.viewport().setCursor(Qt.PointingHandCursor if ok else Qt.IBeamCursor)
        self.viewport().setToolTip(tr("Click to listen from here and correct") if ok else "")

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if e.button() != Qt.LeftButton or self.textCursor().hasSelection():
            return                                 # selecting text to copy, not clicking
        hit = self._line_at(e.position().toPoint())
        if hit is not None:
            self.line_clicked.emit(*hit)

    # -- rendering ---------------------------------------------------------- #
    def _add(self, entry):
        first = len(self._live) == 0 or entry[0] == "seg" and not any(e[0] == "seg" for e in self._live)
        self._live.append(entry)
        bar = self.verticalScrollBar()
        stick = bar.value() >= bar.maximum() - 6
        self._render(entry, first=len(self._live) == 1)
        if stick:
            bar.setValue(bar.maximum())
        if first:
            self.filled.emit()

    def rerender(self):
        bar = self.verticalScrollBar()
        stick = bar.value() >= bar.maximum() - 6
        ratio = bar.value() / bar.maximum() if bar.maximum() else 0.0
        self.setUpdatesEnabled(False)
        self.clear()
        for i, entry in enumerate(self._entries):
            self._render(entry, first=i == 0)
        self.setUpdatesEnabled(True)
        bar.setValue(bar.maximum() if stick else int(ratio * bar.maximum()))
        if self._query:
            self.find_text(self._query)

    def _render(self, entry, first: bool):
        t = theme.t
        kind = entry[0]
        rtl = kind in ("seg", "draft") and bool(_RTL.search(entry[2]))
        block = QTextBlockFormat()
        block.setLineHeight(150, QTextBlockFormat.ProportionalHeight.value)
        block.setBottomMargin(10 if kind in ("seg", "draft", "ok", "err") else 2)
        block.setTopMargin(14 if kind == "file" and not first else 10 if kind == "meta" and not first else 0)
        block.setAlignment(Qt.AlignLeading)
        block.setLayoutDirection(Qt.RightToLeft if rtl else Qt.LeftToRight)

        stamp = ""
        if kind in ("seg", "draft") and self.show_times and entry[1] >= 0:
            stamp = core.format_clock(entry[1])
            f = QFont(theme.font_family)
            f.setPixelSize(max(11, self.font_px - 2))
            room = QFontMetricsF(f).horizontalAdvance("00:00" if entry[1] < 3600 else "0:00:00") + 14
            block.setTabPositions([QTextOption.Tab(room, QTextOption.LeftTab)])
            block.setLeftMargin(0 if rtl else room)            # wrapped lines stay under the text, not the time
            block.setRightMargin(room if rtl else 0)
            block.setTextIndent(-room)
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
        if kind in ("seg", "draft"):
            if stamp:
                put(stamp + "\t", t.text3, small)
            put(entry[2], t.text if kind == "seg" else t.text3, px)
        elif kind == "file":
            put(entry[1], t.text2, small, QFont.DemiBold)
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
        p.drawPixmap(int(w / 2 - 20), int(h / 2 - 58), icons.pixmap("library" if self.choosing else "file-audio", t.text3, 40, 1.4))
        f = self.font()
        f.setPixelSize(15)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(t.text2))
        p.drawText(QRectF(0, h / 2 - 8, w, 26), Qt.AlignCenter, tr("Choose a recording to read it") if self.choosing
                   else tr("Your transcript will appear here"))
        f.setPixelSize(13)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(t.text3))
        p.drawText(QRectF(24, h / 2 + 18, w - 48, 44), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                   tr("Listen along, correct it, summarise it, translate it") if self.choosing else self.empty_hint)
        p.end()
