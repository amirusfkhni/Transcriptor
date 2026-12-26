"""The History tab: every file transcribed, newest first, grouped by day."""

import contextlib
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QInputDialog,
    QListView,
    QMessageBox,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from .. import core, exports, history, i18n, library, matching
from ..i18n import tr
from . import icons, winfx
from .marks import save_quotes
from .queue import LISTEN_ROOM, ListenMixin, Mirror, listen_rect, paint_listen
from .report_dialog import tell_problem
from .settings_panel import FORMAT_SHORT, LANGUAGE_BY_CODE
from .theme import theme
from .widgets import ComboBox, IconButton, Menu

ROW_ROLE = Qt.UserRole


def day_label(ts: float, today: date | None = None) -> str:
    today = today or date.today()
    d = datetime.fromtimestamp(ts).date()
    if d == today:
        return tr("Today")
    if d == today - timedelta(days=1):
        return tr("Yesterday")
    if i18n.current != "en":                        # weekday and month names in the app's language
        from PySide6.QtCore import QDate, QLocale
        loc, q = QLocale(i18n.current), QDate(d.year, d.month, d.day)
        if today - d < timedelta(days=7):
            return loc.toString(q, "dddd")
        return loc.toString(q, "d MMMM" if d.year == today.year else "d MMMM yyyy")
    if today - d < timedelta(days=7):
        return d.strftime("%A")                     # Monday
    if d.year == today.year:
        return d.strftime("%d %B").lstrip("0")      # 3 October
    return d.strftime("%d %B %Y").lstrip("0")


def describe(e: history.Entry) -> str:
    """'14:32 · medium · English → English · TXT, SRT'"""
    parts = [time.strftime("%H:%M", time.localtime(e.finished))]
    if e.model:
        parts.append(core.model_label(e.model))
    if e.language:
        lang = LANGUAGE_BY_CODE.get(e.language, e.language).split(" (")[0]
        parts.append(lang + (tr(" → English") if e.task == "translate" else ""))
    kinds = [FORMAT_SHORT.get(next((k for k, s, _ in core.FORMATS if s == core.format_suffix(p)), ""), "")
             for p in e.output_paths]
    if any(kinds):
        parts.append(", ".join(k for k in kinds if k))
    return "  ·  ".join(parts)


class _Reader(QObject):
    """Reads transcripts for the search away from the window, which would stand still meanwhile:
    a thousand long ones take ten seconds."""

    more = Signal()                        # some were read
    done = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.busy = False
        self.done.connect(self._on_done)

    def _on_done(self):
        self.busy = False
        self.more.emit()

    def read(self, entries):
        if self.busy:                      # what is still missing is asked for again when it's done
            return
        self.busy = True

        def work():
            told = time.monotonic()
            with contextlib.suppress(RuntimeError):          # the window was closed
                for e in entries:
                    history.text_of(e)
                    if time.monotonic() - told > 0.6:
                        self.more.emit()
                        told = time.monotonic()
                self.done.emit()
        threading.Thread(target=work, name="library-search", daemon=True).start()


class HistoryModel(QAbstractListModel):
    """Rows are ("day", label) headers and ("entry", Entry) items."""

    AT_ONCE = 0.06                         # seconds a search may read files before it goes on in the background

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries: list = []
        self.rows: list = []
        self.query = ""
        self.folder = ""                   # show only this folder ("" = everything)
        self.hidden: set = set()           # entry ids to leave out (still shown in the queue)
        self.snippets: dict = {}           # entry id -> where the search words are in its transcript
        self.unread: list = []             # entries whose words the search hasn't seen yet
        self._until, self._read = 0.0, 0
        self._reader = _Reader(self)
        self._reader.more.connect(self._read_more)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        kind, value = self.rows[index.row()]
        if role == ROW_ROLE:
            return self.rows[index.row()]
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return value if kind == "day" else f"{value.output_paths[0].stem if value.outputs else value.media_path.stem}, " \
                + describe(value)
        if role == Qt.ToolTipRole and kind == "entry":
            lines = [tr("Recording: {media}").format(media = value.media)] + [tr("Transcript: {p}").format(p = p) for p in value.outputs]
            return "\n".join(lines) + tr("\n\nDouble-click to open the transcript")
        return None

    def flags(self, index):
        if index.isValid() and self.rows[index.row()][0] == "entry":
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return Qt.ItemIsEnabled

    def reload(self, hidden=None):
        if hidden is not None:
            self.hidden = set(hidden)
        self.entries = history.load()
        self._rebuild()

    def set_query(self, text: str):
        self.query = matching.fold(text.strip())
        self._rebuild()

    def set_folder(self, name: str):
        if name != self.folder:
            self.folder = name
            self._rebuild()

    def _matches(self, e) -> bool:
        """By name, by tag (#tag), or by what was said (three letters or more)."""
        q = self.query
        if not q:
            return True
        words = q.split()
        tags = [w[1:] for w in words if w.startswith("#") and len(w) > 1]
        rest = " ".join(w for w in words if not w.startswith("#"))
        own = [matching.fold(t) for t in (e.tags or [])]
        if any(not any(t.startswith(x) for t in own) for x in tags):
            return False
        if not rest:
            return True
        if any(rest in matching.fold(Path(p).name) for p in (e.media, *e.outputs)) \
                or any(rest in t for t in own):
            return True
        if len(rest) >= 3:
            said = self._words(e)
            found = rest in history.folded(e, said) and history.snippet(said, rest)
            if found:
                self.snippets[e.id] = found
                return True
        return False

    def _read_more(self):
        """The background read some of the transcripts: list what they add."""
        if self.query:
            self._rebuild(wait=0)

    def _words(self, e) -> str:
        text = history.known_text(e)
        if text is None and self._until and (self._read < 5 or time.monotonic() < self._until):
            self._read += 1
            text = history.text_of(e)
        if text is None:
            self.unread.append(e)
        return text or ""

    def visible_entries(self, wait: float = AT_ONCE):
        self.snippets, self.unread = {}, []
        self._until, self._read = time.monotonic() + wait if wait else 0, 0
        return [e for e in self.entries if e.id not in self.hidden and (not self.folder or e.folder == self.folder)
                and self._matches(e)]

    def content_query(self) -> str:
        """The words searched for inside transcripts, without #tags."""
        return " ".join(w for w in self.query.split() if not w.startswith("#"))

    def _rebuild(self, wait: float = AT_ONCE):
        self.beginResetModel()
        self.rows, last = [], None
        for e in self.visible_entries(wait):
            day = day_label(e.finished)
            if day != last:
                self.rows.append(("day", day))
                last = day
            self.rows.append(("entry", e))
        self.endResetModel()
        if self.unread:
            self._reader.read(self.unread)

    def entry_at(self, row: int):
        if 0 <= row < len(self.rows) and self.rows[row][0] == "entry":
            return self.rows[row][1]
        return None


class HistoryDelegate(QStyledItemDelegate):
    DAY_H, ROW_H = 34, 60

    def sizeHint(self, option, index):
        kind, _ = index.data(ROW_ROLE)
        return QSize(option.rect.width(), self.DAY_H if kind == "day" else self.ROW_H)

    @staticmethod
    def _font(base, px, weight=QFont.Normal):
        f = QFont(base)
        f.setPixelSize(px)
        f.setWeight(weight)
        return f

    def paint(self, p: QPainter, option, index):
        kind, value = index.data(ROW_ROLE)
        t = theme.t
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(8, 2, -8, -2)
        if kind == "day":
            p.setFont(self._font(option.font, 12, QFont.DemiBold))
            p.setPen(QColor(t.text3))
            p.drawText(r.adjusted(14, 8, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, value)
            p.restore()
            return
        e: history.Entry = value
        m = Mirror(r, option.direction == Qt.RightToLeft)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        if selected or hovered:
            p.setPen(Qt.NoPen)
            p.setBrush(t.accent_soft if selected else t.row_hover)
            p.drawRoundedRect(r, 8, 8)
        if selected:
            p.setBrush(QColor(t.accent))
            p.drawRoundedRect(m.rect(QRectF(r.left() + 1, r.center().y() - 9, 3, 18)), 1.5, 1.5)

        missing = e.existing_output() is None
        centre = m.point(QPointF(r.left() + 26, r.center().y()))
        cx, cy = centre.x(), centre.y()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t.text3 if missing else t.success))
        p.drawEllipse(QRectF(cx - 10, cy - 10, 20, 20))
        glyph = "minus" if missing else "check"
        p.drawPixmap(int(cx - 7), int(cy - 7),
                     icons.pixmap(glyph, "#FFFFFF" if not t.dark or missing else "#10210E", 14, 2.6))

        left, right = r.left() + 48, r.right() - 14
        view = option.widget
        listen = (selected or hovered) and not missing and view is not None
        meta = core.format_duration(e.duration) if e.duration else ""
        meta_font = self._font(option.font, 12)
        meta_w = QFontMetrics(meta_font).horizontalAdvance(meta) + 4
        quiet = QColor(t.text2 if selected else t.text3)
        p.setFont(meta_font)
        p.setPen(quiet)
        p.drawText(m.rect(QRectF(right - meta_w, r.top() + 9, meta_w, 20)), m.align(Qt.AlignRight | Qt.AlignVCenter), meta)

        out = e.existing_output() or (e.output_paths[0] if e.outputs else Path(e.media))
        name_font = self._font(option.font, 14)
        p.setFont(name_font)
        p.setPen(QColor(t.text2 if missing else t.text))
        name = QFontMetrics(name_font).elidedText(Path(e.media).name, Qt.ElideMiddle,
                                                  int(right - meta_w - left - 10))
        p.drawText(m.rect(QRectF(left, r.top() + 9, right - meta_w - left - 6, 20)), m.align(Qt.AlignLeft | Qt.AlignVCenter),
                   name)

        sub = tr("Transcript moved or deleted") if missing else describe(e)
        if not missing and out.stem != Path(e.media).stem:
            sub = tr("Saved as {stem}  ·  ").format(stem = out.stem) + sub
        if e.tags:
            sub = "  ".join(f"#{t}" for t in e.tags) + "  ·  " + sub
        model = index.model()
        if e.folder and not getattr(model, "folder", ""):
            sub = f"{e.folder}  ·  " + sub
        if not missing and getattr(model, "snippets", {}).get(e.id):
            sub = model.snippets[e.id]
        room = right - left - (LISTEN_ROOM if listen else 0)
        f = self._font(option.font, 12)
        p.setFont(f)
        p.setPen(QColor(t.warning) if missing else quiet)
        p.drawText(m.rect(QRectF(left, r.top() + 29, room, 16)), m.align(Qt.AlignLeft | Qt.AlignVCenter),
                   QFontMetrics(f).elidedText(sub, Qt.ElideRight, int(room)))
        if listen:
            playing = view.playing_path is not None and view.playing_path == e.media_path
            paint_listen(p, listen_rect(option.rect, m.rtl), playing, view._hot_row == index.row())
        p.restore()


class HistoryView(ListenMixin, QListView):
    contextRequested = Signal(QPoint)
    deleteRequested = Signal()
    listenRequested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName(tr("Library"))
        self.setItemDelegate(HistoryDelegate(self))
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setFrameShape(QListView.NoFrame)
        self._init_listen()
        theme.changed.connect(self.viewport().update)

    def can_listen(self, row: int) -> bool:
        kind, value = self.model().index(row).data(ROW_ROLE) or (None, None)
        return kind == "entry" and value.existing_output() is not None

    def mousePressEvent(self, e):
        if not self._listen_press(e):
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        self._listen_hover(e)
        super().mouseMoveEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Delete or (sys.platform == "darwin" and e.key() == Qt.Key_Backspace):
            self.deleteRequested.emit()
        else:
            super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        idx = self.indexAt(e.pos())
        if idx.isValid() and not self.selectionModel().isSelected(idx):
            self.setCurrentIndex(idx)
        self.contextRequested.emit(e.globalPos())

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.model().rowCount():
            return
        t = theme.t
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.viewport().width(), self.viewport().height()
        searching, reading = bool(self.model().query), bool(self.model().unread)
        p.drawPixmap(int(w / 2 - 22), int(h / 2 - 74),
                     icons.pixmap("search" if searching else "clock", t.text3, 44, 1.5))
        f = self.font()
        f.setPixelSize(16)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(t.text2))
        p.drawText(QRectF(0, h / 2 - 16, w, 26), Qt.AlignCenter,
                   tr("Searching…") if reading else tr("No matches") if searching else tr("Your Library is empty"))
        f.setPixelSize(13)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(t.text3))
        p.drawText(QRectF(24, h / 2 + 12, w - 48, 44), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                   tr("Looking inside your transcripts") if reading else
                   tr("Try other words, or fewer of them") if searching else
                   tr("Everything you transcribe is kept here"))
        p.end()


class HistoryPanel(QWidget):
    """The list plus an action bar for the selected entry."""

    requeue = Signal(list)                 # media paths to transcribe again
    message = Signal(str, str)             # toast text, kind
    removed = Signal(list)                 # entries taken out, so they can be put back
    renamed = Signal(object, list)         # recording, its transcript files under their new names
    ask_library = Signal(str)              # ask a question to the folder on show ("" = everything)

    def __init__(self, parent=None):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.model = HistoryModel(self)
        self.view = HistoryView()
        self.view.setModel(self.model)
        self.top = QWidget()                       # only once there are folders to choose from
        top = QHBoxLayout(self.top)
        top.setContentsMargins(14, 2, 14, 4)
        top.setSpacing(6)
        self.folders = ComboBox()
        self.folders.setToolTip(tr("Folders for a course or a project. Right-click a recording to put it in one."))
        self.folders.currentIndexChanged.connect(self._on_folder)
        top.addWidget(self.folders, 1)
        self.ask_btn = IconButton(tr("Ask all"), "chat", size=15, color="accent",
                                  tooltip=tr("Ask a question to every recording listed here"))
        self.ask_btn.clicked.connect(lambda: self.ask_library.emit(self.model.folder))
        top.addWidget(self.ask_btn)
        col.addWidget(self.top)
        col.addWidget(self.view, 1)

        self.actions = QWidget()                   # for the recording selected
        bar = QHBoxLayout(self.actions)
        bar.setContentsMargins(8, 8, 8, 12)
        bar.setSpacing(4)
        self.open_btn = IconButton(tr("Open file"), "external", size=15, color="text", tooltip=tr("Open the transcript in its own program"))
        self.out_btn = IconButton(tr("Folder"), "folder", size=15, color="text",
                                  tooltip=tr("Show the transcript in its folder"))
        self.in_btn = IconButton(tr("Recording"), "file-audio", size=15, color="text",
                                 tooltip=tr("Show the original recording in its folder"))
        self.open_btn.clicked.connect(lambda: self.open_selected())
        self.out_btn.clicked.connect(lambda: self.reveal_output())
        self.in_btn.clicked.connect(lambda: self.reveal_input())
        for b in (self.open_btn, self.out_btn, self.in_btn):
            b.setProperty("square", "true")                 # all three fit the narrowest list
            bar.addWidget(b)
        bar.addStretch()
        col.addWidget(self.actions)

        self.menu = Menu(self)
        self.act_open = self.menu.add(tr("Open file"), lambda: self.open_selected(), "external")
        self.act_out = self.menu.add(tr("Show transcript in folder"), lambda: self.reveal_output(), "folder")
        self.act_in = self.menu.add(tr("Show recording in folder"), lambda: self.reveal_input(), "file-audio")
        self.menu.addSeparator()
        self.act_again = self.menu.add(tr("Transcribe again"), self.transcribe_again, "restart")
        self.act_rename = self.menu.add(tr("Rename transcript…"), lambda: self.rename_selected(), "text-size")
        self.menu.add(tr("Folder…"), lambda: self.move_selected(), "folder")
        self.menu.add(tr("Tags…"), self.tag_selected, "flag")
        self.menu.add(tr("Export quotes…"), self.export_quotes, "download")
        self.menu.add(tr("Remove from the Library"), self.remove_selected, "trash", tr("Del"))

        self.view.doubleClicked.connect(lambda idx: self.open_selected(self.model.entry_at(idx.row())))
        self.view.contextRequested.connect(self._show_menu)
        self.view.deleteRequested.connect(self.remove_selected)
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._update_buttons())
        self._kept = (set(), None)
        self.model.modelAboutToBeReset.connect(self._keep_place)
        self.model.modelReset.connect(self._back_to_place)
        self.model.modelReset.connect(self._update_buttons)
        self.model.modelReset.connect(self._fill_folders)
        self._update_buttons()

    # -- the place in the list -------------------------------------------------------- #
    def _keep_place(self):
        """A tag, a rename or a finished file fills the list anew: remember what was selected."""
        at = self.model.entry_at(self.view.currentIndex().row())
        self._kept = ({e.id for e in self.selected()}, at.id if at else None)

    def _back_to_place(self):
        chosen, at = self._kept
        sel, current = QItemSelection(), QModelIndex()
        for row, (kind, e) in enumerate(self.model.rows):
            if kind == "entry" and e.id in chosen:
                sel.select(self.model.index(row), self.model.index(row))
            if kind == "entry" and e.id == at:
                current = self.model.index(row)
        model = self.view.selectionModel()
        model.blockSignals(True)                            # nothing new was chosen: don't open it again
        model.setCurrentIndex(current, QItemSelectionModel.NoUpdate)
        model.select(sel, QItemSelectionModel.ClearAndSelect)
        model.blockSignals(False)
        self.view.viewport().update()

    # -- folders -------------------------------------------------------------------- #
    def _fill_folders(self):
        names = history.all_folders(self.model.entries)
        self.top.setVisible(bool(names))
        if [self.folders.itemData(i) for i in range(self.folders.count())] == ["", *names]:
            return
        self.folders.blockSignals(True)
        self.folders.clear()
        self.folders.addItem(tr("All recordings"), "")
        for name in names:
            self.folders.addItem(name, name)
        at = self.folders.findData(self.model.folder)
        self.folders.setCurrentIndex(max(at, 0))
        self.folders.blockSignals(False)
        if at < 0:                                          # its last recording moved out: show everything
            QTimer.singleShot(0, self, self._on_folder)

    def _on_folder(self, *_):
        self.model.set_folder(self.folders.currentData() or "")
        self.ask_btn.setText(tr("Ask this folder") if self.model.folder else tr("Ask all"))

    def move_selected(self, name=None):
        """Put the selected recordings in a folder of the Library (the files stay where they are)."""
        sel = self.selected()
        if not sel:
            return
        if name is None:
            known = history.all_folders(self.model.entries)
            current = sel[0].folder if len({e.folder for e in sel}) == 1 else ""
            choices = ["", *known]
            name, ok = QInputDialog.getItem(
                self, tr("Folder"), tr("Choose a folder or type a new name. Leave it empty for no folder.\n"
                                       "Your files stay where they are."), choices,
                choices.index(current) if current in choices else 0, True)
            if not ok:
                return
        name = " ".join(name.split())[:60]
        name = next((f for f in history.all_folders(self.model.entries) if f.casefold() == name.casefold()), name)
        for e in sel:
            e.folder = name
        history.update_many(sel)
        self.model.reload()
        self.message.emit(tr("Moved to {name}").format(name=name) if name else tr("Taken out of its folder"), "ok")

    # -- selection ------------------------------------------------------------------ #
    def selected(self):
        rows = sorted(i.row() for i in self.view.selectionModel().selectedRows())
        return [e for e in (self.model.entry_at(r) for r in rows) if e]

    def _update_buttons(self):
        sel = self.selected()
        one = sel[0] if len(sel) == 1 else None
        self.open_btn.setEnabled(bool(one and one.existing_output()))
        self.out_btn.setEnabled(bool(one and one.existing_output()))
        self.in_btn.setEnabled(bool(one and one.media_path.exists()))
        self.actions.setVisible(one is not None)

    def _show_menu(self, pos):
        sel = self.selected()
        if not sel:
            return
        one = sel[0] if len(sel) == 1 else None
        self.act_open.setEnabled(bool(one and one.existing_output()))
        self.act_out.setEnabled(bool(one and one.existing_output()))
        self.act_in.setEnabled(bool(one and one.media_path.exists()))
        self.act_rename.setEnabled(bool(one and one.existing_output()))
        self.act_again.setEnabled(any(e.media_path.exists() for e in sel))
        self.menu.exec(pos)

    # -- actions --------------------------------------------------------------------- #
    def open_selected(self, entry=None):
        entry = entry or next(iter(self.selected()), None)
        if entry is None:
            return
        out = entry.existing_output()
        if out:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))
        else:
            self.message.emit(tr("That transcript was moved or deleted"), "error")

    def reveal_output(self):
        entry = next(iter(self.selected()), None)
        out = entry.existing_output() if entry else None
        if out:
            winfx.reveal(out)

    def reveal_input(self):
        entry = next(iter(self.selected()), None)
        if entry and entry.media_path.exists():
            winfx.reveal(entry.media_path)
        elif entry:
            self.message.emit(tr("The original recording was moved or deleted"), "error")

    def transcribe_again(self):
        paths = [e.media_path for e in self.selected() if e.media_path.exists()]
        if paths:
            self.requeue.emit(paths)

    def rename_selected(self, new_name=None):
        entry = next(iter(self.selected()), None)
        out = entry.existing_output() if entry else None
        if out is None:
            return
        if new_name is None:
            new_name, ok = QInputDialog.getText(self, tr("Rename transcript"), tr("New name:"), text=out.stem)
            if not ok:
                return
        try:
            renamed = core.rename_transcripts(entry.output_paths, new_name)
        except (OSError, ValueError) as exc:
            tell_problem(self, tr("Couldn't rename the transcript: {exc}").format(exc = exc))
            return
        entry.outputs = [str(p) for p in renamed]
        history.update(entry)
        self.model.reload()
        self.renamed.emit(entry.media_path, list(renamed))
        self.message.emit(tr("Renamed to {clean_name}").format(clean_name=core.clean_name(new_name)), "ok")

    def tag_selected(self, text=None):
        """Give the selected transcripts labels, to find them again with #tag."""
        sel = self.selected()
        if not sel:
            return
        if text is None:
            known = history.all_tags(self.model.entries)
            hint = tr("\n\nTags you've used: {join}").format(join = ', '.join(known)) if known else ""
            current = ", ".join(sel[0].tags or []) if len(sel) == 1 else ""
            text, ok = QInputDialog.getText(self, tr("Tags"), tr("Tags, separated by commas (search for them with #tag):") + hint, text=current)
            if not ok:
                return
        tags = history.clean_tags(text)
        for e in sel:
            e.tags = tags if len(sel) == 1 else list(dict.fromkeys((e.tags or []) + tags))
        history.update_many(sel)
        self.model.reload()

    def export_quotes(self):
        """The highlights of the selected recordings together, grouped by label."""
        sel = self.selected()
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            quotes = exports.quotes_from(sel)
        finally:
            QGuiApplication.restoreOverrideCursor()
        if not quotes:
            self.message.emit(tr("Nothing is highlighted there yet. Open a transcript, right-click a line and choose "
                                 "Highlight as."), "info")
            return
        one = len({q.recording for q in quotes}) == 1
        title = quotes[0].recording if one else self.model.folder or tr("Quotes")
        stem = title + tr(" - quotes") if one or self.model.folder else title
        try:
            out = save_quotes(self, quotes, sel[0].media_path.with_name(core.clean_name(stem)), title)
        except OSError as exc:
            tell_problem(self, tr("Couldn't save the quotes: {reason}").format(reason=exc.strerror or exc))
            return
        if out:
            self.message.emit(tr("Saved {name}").format(name=out.name), "ok")

    def remove_selected(self):
        sel = self.selected()
        if not sel:
            return
        row = self.view.selectionModel().selectedRows()[0].row()
        history.remove(e.id for e in sel)
        library.forget(sel)
        self.model.reload()
        near = next((r for r in (*range(row, len(self.model.rows)), *range(row, -1, -1)) if self.model.entry_at(r)), -1)
        self.view.selectionModel().setCurrentIndex(self.model.index(near), QItemSelectionModel.NoUpdate)   # arrows go on from here
        self.removed.emit(sel)

    def put_back(self, entries):
        history.restore(entries)
        self.model.reload()

    def clear(self):
        if not self.model.entries:
            return
        if QMessageBox.question(self, tr("Empty the Library"),
                                tr("Remove everything from the Library, with its folders, tags and summaries?\nYour recordings and transcripts are not deleted.")) \
                == QMessageBox.Yes:
            library.forget(self.model.entries)
            history.clear()
            self.model.reload()
