"""Hide names: a copy of the transcript with people, places, addresses and numbers replaced."""

from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QTableView,
)

from .. import core, exports, names
from ..i18n import here, tr
from . import winfx
from .edit_dialogs import _Dialog
from .export_dialog import PauseChoice, Source, _Worker
from .theme import theme
from .widgets import ChipGroup, ElidedLabel, IconButton, Menu, label

FORMATS = [("txt", tr("Text")), ("docx", tr("Word")), ("pdf", tr("PDF")), ("md", tr("Markdown")), ("html", tr("Web page")),
           ("srt", tr("SRT")), ("vtt", tr("WebVTT")), ("tsv", tr("Spreadsheet")), ("json", tr("JSON")), ("qda", tr("MAXQDA")),
           ("eaf", tr("ELAN"))]


class NamesModel(QAbstractTableModel):
    """What to replace: ticked or not, how often it is said, and what is written instead."""

    def __init__(self, found: list, parent=None):
        super().__init__(parent)
        self.found, self.chosen = found, {}
        self.refresh()

    def refresh(self):
        self.new = names.replacements(self.found, self.chosen)
        if self.found:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.found) - 1, 2))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.found)

    def columnCount(self, parent=QModelIndex()):
        return 3

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return (tr("In the transcript"), tr("Times"), tr("In the copy"))[section]
        if orientation == Qt.Horizontal and role == Qt.TextAlignmentRole:
            return Qt.AlignVCenter | (Qt.AlignRight if section == 1 else Qt.AlignLeft)
        return None

    def data(self, index, role=Qt.DisplayRole):
        c, col = self.found[index.row()], index.column()
        if role == Qt.CheckStateRole and col == 0:
            return Qt.Checked if c.ticked else Qt.Unchecked
        if role == Qt.DisplayRole:
            return (c.text, str(c.count) if c.count else tr("speaker"),
                    self.new.get(c.text) or tr("stays as it is"))[col]
        if role == Qt.EditRole:
            return self.new.get(c.text, "") if col == 2 else c.text
        if role == Qt.TextAlignmentRole and col == 1:
            return Qt.AlignRight | Qt.AlignVCenter
        if role == Qt.ForegroundRole and (col == 1 or not c.ticked):
            return QColor(theme.t.text3)
        return None

    def setData(self, index, value, role=Qt.EditRole):
        c = self.found[index.row()]
        if role == Qt.CheckStateRole and index.column() == 0:
            c.ticked = Qt.CheckState(value) == Qt.Checked
        elif role == Qt.EditRole and index.column() == 2:
            text = " ".join(str(value).split())
            if text == self.new.get(c.text, ""):
                return False
            if text:                                          # typing one ticks it; emptying it: automatic again
                self.chosen[c.text], c.ticked = text, True
            else:
                self.chosen.pop(c.text, None)
        else:
            return False
        self.refresh()
        return True

    def flags(self, index):
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return base | {0: Qt.ItemIsUserCheckable, 2: Qt.ItemIsEditable}.get(index.column(), Qt.NoItemFlags)

    # -- changing several at once ---------------------------------------------------- #
    def tick(self, rows, on: bool):
        for i in rows:
            self.found[i].ticked = on
        self.refresh()

    def set_kind(self, rows, kind: str):
        for i in rows:
            c = self.found[i]
            tied = [x for x in self.found if x.person == c.text]
            for x in tied:                                     # the others stay together without it
                x.person = "" if x is tied[0] else tied[0].text
            c.kind, c.person, c.ticked = kind, "", True
            self.chosen.pop(c.text, None)
        self.refresh()

    def join(self, rows):
        """All of them are one person: the first one's replacement for each."""
        first = self.found[rows[0]]
        root = first.person or first.text
        for i in rows:
            c = self.found[i]
            for other in self.found:                          # whoever was tied to it moves along
                if other.person == c.text and c.text != root:
                    other.person = root
            c.kind, c.ticked, c.person = names.PERSON, True, "" if c.text == root else root
            if c is not first:
                self.chosen.pop(c.text, None)
        self.refresh()

    def insert(self, new: list):
        self.beginInsertRows(QModelIndex(), 0, len(new) - 1)
        self.found[:0] = new
        self.endInsertRows()
        self.refresh()


class NamesDialog(_Dialog):
    problem = Signal(str, str)

    def __init__(self, source: Source, outputs=(), cfg=None, parent=None):
        super().__init__(tr("Hide names"), tr("Saves a copy of the transcript with names and places replaced. Your "
                                              "transcript and the recording stay as they are."), parent, 640)
        self.src, self.cfg, self.outputs = source, cfg, [Path(p) for p in outputs]
        self.lines = [t for _s, _e, t in source.segments]
        language = source.meta.get("language")
        speakers = core.speaker_names(source.meta, marked=False)
        used = {str(w) for w in source.speakers or ()}
        self.model = NamesModel(names.find(self.lines, [n for k, n in speakers.items() if k in used], language), self)

        self.table = QTableView()
        self.table.setObjectName("NamesTable")
        self.table.setModel(self.model)
        self.table.setShowGrid(False)
        self.table.setAccessibleName(tr("What to replace"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.SelectedClicked)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setTabKeyNavigation(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(32)
        head = self.table.horizontalHeader()
        head.setFixedHeight(30)
        head.setHighlightSections(False)
        head.setSectionsClickable(False)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        head.setSectionResizeMode(1, QHeaderView.Fixed)
        head.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 76)
        self.table.setMinimumHeight(150)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._on_select())
        self.root.addWidget(self.table, 1)
        self.example = ElidedLabel("", "caption")
        self.root.addWidget(self.example)

        row = QHBoxLayout()
        self.new = QLineEdit()
        self.new.setPlaceholderText(tr("Add another name, place or word…"))
        self.new.returnPressed.connect(self.add)
        self.add_btn = IconButton(tr("Add"), "plus", size=15, color="text")
        self.add_btn.setAutoDefault(False)
        self.add_btn.clicked.connect(self.add)
        self.change_btn = IconButton(tr("Change"), "sliders", size=15, color="text",
                                     tooltip=tr("What the selected ones are: a person, a place, the same person…"))
        self.change_btn.setAutoDefault(False)
        self.change_btn.clicked.connect(self._show_menu)
        row.addWidget(self.new, 1)
        row.addWidget(self.add_btn)
        row.addWidget(self.change_btn)
        self.root.addLayout(row)

        warning = QFrame()
        warning.setObjectName("ReviewBanner")
        box = QHBoxLayout(warning)
        box.setContentsMargins(12, 8, 12, 8)
        text = tr("Suggestions can miss names, and people can also be recognised by what they say. Read the copy through "
                  "before you share it.")
        if language in names.NO_CAPITALS:
            text = tr("This language has no capital letters to tell names by, so add them here yourself.") + " " + text
        box.addWidget(label(text, "warn", wrap=True))
        self.root.addWidget(warning)

        self.root.addWidget(label(tr("Save the copy as"), "label"))
        usable = [(k, text, "") for k, text in FORMATS if source.timed or k not in exports.NEEDS_TIMES]
        self.formats = ChipGroup(usable)
        have = {core.format_suffix(p) for p in self.outputs}
        self.formats.set_values([k for k, *_ in usable if exports.SUFFIX[k] in have] or ["docx"])
        self.formats.changed.connect(lambda *_: self._on_formats())
        self.root.addWidget(self.formats)
        self.pauses = PauseChoice((cfg.mark_pauses, cfg.pause_length) if cfg else (False, 0.5))
        self.pauses.setEnabled(source.timed)
        self.root.addWidget(self.pauses)
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setAccessibleName(tr("Where to save it"))
        self.path.textEdited.connect(lambda *_: setattr(self, "_typed", True))
        browse = IconButton(tr("Folder"), "folder", size=16, color="text")
        browse.setAutoDefault(False)
        browse.clicked.connect(self._browse)
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        self.root.addLayout(row)
        self.key = QCheckBox(tr("Also save a list of who is who, to keep private"))
        self.key.setToolTip(tr("A separate spreadsheet with every replacement. Don't share it with the copy."))
        self.root.addWidget(self.key)
        self.status = label(tr("The copy holds only the transcript: no summary, answers, translation, marks or sound."),
                            "caption", wrap=True)
        self.root.addWidget(self.status)

        self.buttons(tr("Save the copy"), "check", tr("Close"))
        self.ok.clicked.disconnect()
        self.ok.clicked.connect(self.save)
        self.show_btn = IconButton(here(tr("Show in folder"), tr("Show in Finder")), "folder", variant="ghost", color="text2",
                                   size=15)
        self.show_btn.clicked.connect(lambda: self.saved and winfx.reveal(self.saved[0]))
        self.show_btn.hide()
        self.root.itemAt(self.root.count() - 1).layout().insertWidget(0, self.show_btn)
        self.worker, self.saved, self._typed = None, [], False
        self.folder = self.outputs[0].parent if self.outputs else Path(source.media or Path.home() / "x").parent
        self.model.dataChanged.connect(lambda *_: self._refresh())
        self._on_formats()
        self._refresh()
        if self.model.found:
            self.table.selectRow(0)
        self.resize(660, min(780, self.screen().availableGeometry().height() - 60))

    def resizeEvent(self, e):
        super().resizeEvent(e)                                    # wrapped text needs more height when narrow
        self.setMinimumHeight(self.root.minimumHeightForWidth(self.width()))

    # -- choosing -------------------------------------------------------------------- #
    def _rows(self) -> list:
        return sorted({i.row() for i in self.table.selectionModel().selectedRows()})

    def _on_formats(self):
        self.pauses.setVisible(bool(exports.PAUSES & set(self.formats.values())))

    def _refresh(self):
        self.ok.setEnabled(bool(self.model.new) and self.worker is None)
        if not self._typed:                                       # the file's own name may hold a name
            stem = names.Hider(self.model.new).hide_in_name(self.src.name)
            self.path.setText(str(self.folder / (core.clean_name(stem) + tr(" (names hidden)"))))
        self._on_select()

    def _on_select(self):
        rows = self._rows()
        self.change_btn.setEnabled(bool(rows))
        c = self.model.found[rows[0]] if rows and rows[0] < len(self.model.found) else None
        text = ""
        if c and c.example >= 0:
            line = self.lines[c.example]
            at = max(line.casefold().find(c.text.casefold()) - 50, 0)
            text = ("…" if at else "") + line[at:]
            start = self.src.segments[c.example][0]
            text = (f"{core.format_clock(start)}   " if start >= 0 else "") + f"“{text}”"
        self.example.setText(text)

    def add(self):
        typed = names.normal(self.new.text())
        if not typed:
            return
        have = {names.normal(c.text).casefold(): i for i, c in enumerate(self.model.found)}
        at = have.get(typed.casefold())
        if at is None:
            counts, where = names.Hider({typed: ""}, self.lines).count(self.lines)
            if not counts:
                self.status.setText(tr("“{text}” isn't in the transcript.").format(text=typed))
                return
            made = [names.Candidate(typed, count=counts[typed.casefold()], example=where[typed.casefold()])]
            parts = [p for p in typed.split() if " " in typed and len(p) > 2 and p[:1].isupper() and p.casefold() not in have]
            if parts:                                          # "Maria Rossi": is she also called just Maria?
                counts, where = names.Hider({t: "" for t in [typed, *parts]}, self.lines).count(self.lines)
                made += [names.Candidate(p, count=counts[p.casefold()], example=where[p.casefold()], person=typed)
                         for p in parts if counts[p.casefold()]]
            self.model.insert(made)
            at = 0
        else:
            self.model.tick([at], True)
        self.new.clear()
        self.status.setText("")
        self.table.selectRow(at)
        self.table.scrollTo(self.model.index(at, 0))

    def _show_menu(self):
        rows, m = self._rows(), Menu(self)
        m.add(tr("A person"), lambda: self.model.set_kind(rows, names.PERSON))
        m.add(tr("The same person"), lambda: self.model.join(rows), enabled=len(rows) > 1)
        m.add(tr("A place"), lambda: self.model.set_kind(rows, names.PLACE))
        m.add(tr("An organisation"), lambda: self.model.set_kind(rows, names.ORGANISATION))
        m.addSeparator()
        m.add(tr("Tick"), lambda: self.model.tick(rows, True))
        m.add(tr("Untick"), lambda: self.model.tick(rows, False))
        m.add(tr("Tick all"), lambda: self.model.tick(range(self.model.rowCount()), True))
        m.add(tr("Untick all"), lambda: self.model.tick(range(self.model.rowCount()), False))
        m.exec(self.change_btn.mapToGlobal(self.change_btn.rect().bottomLeft()))

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Choose a folder"), str(self.folder))
        if folder:
            self.folder = Path(folder)
            self.path.setText(str(self.folder / Path(self.path.text()).name))

    # -- saving ------------------------------------------------------------------------- #
    def targets(self) -> dict:
        """{format: file}, and "key" for the list of replacements."""
        base = Path(self.path.text().strip())
        out = {f: base.with_name(base.name + exports.SUFFIX[f]) for f in self.formats.values()}
        if self.key.isChecked():
            out["key"] = base.with_name(base.name + tr(" - private key") + ".csv")
        return out

    def save(self):
        if self.worker is not None or not Path(self.path.text().strip()).name:
            return
        targets = self.targets()
        mine = {core._norm_path(p) for p in self.outputs}
        if any(core._norm_path(p) in mine for p in targets.values()):
            self.status.setText(tr("That is the transcript itself. Give the copy another name."))
            return
        there = [p.name for p in targets.values() if p.exists()]
        if there and QMessageBox.question(self, tr("Replace files"), tr("Replace “{names}”?").format(
                names="”, “".join(there))) != QMessageBox.Yes:
            return
        if self.cfg is not None and not self.pauses.isHidden():
            self.cfg.mark_pauses, self.cfg.pause_length = self.pauses.choice
            self.cfg.save()
        src, pairs, seconds = self.src, dict(self.model.new), self.pauses.seconds
        key_rows = [(tr("In the copy"), tr("In the transcript"), tr("Times"))]
        key_rows += [(pairs[c.text], c.text, c.count) for c in self.model.found if c.text in pairs]
        made = {}

        def work(_progress, _cancel):
            copy = names.hidden_copy(pairs, src.segments, src.words, src.speakers, src.meta, src.name)
            made["n"] = copy.replaced
            for fmt, path in targets.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                if fmt == "key":
                    exports.put(path, exports.sheet(key_rows))
                else:                                             # no recording: its file name could be a name
                    exports.write(fmt, path, copy.segments, copy.words, copy.speakers, copy.meta, pauses=seconds)
            return next(iter(targets.values()))

        self.worker = _Worker(self)
        self.worker.finished.connect(lambda path, error, details: self._done(path, error, details, targets, made))
        self.ok.setEnabled(False)
        self.status.setText(tr("Saving…"))
        self.worker.run(work)

    def _done(self, path, error, details, targets, made):
        self.worker = None
        self.ok.setEnabled(True)
        if error:
            self.status.setText(error)
            self.problem.emit(error, details)
            return
        self.saved = list(targets.values())
        self.status.setText(tr("Saved {files} file{s}, with {n} replacement{s2}. Now read the copy through.").format(
            files=len(self.saved), s="s" if len(self.saved) != 1 else "", n=made["n"], s2="s" if made["n"] != 1 else ""))
        self.show_btn.show()

    def reject(self):
        if self.worker is None:                                   # it takes a moment: let it finish
            super().reject()
