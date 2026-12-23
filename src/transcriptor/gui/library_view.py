"""Ask your Library: a question to every recording at once, answered with links to the exact moments."""

import re

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QStackedWidget, QWidget

from .. import assistant as A
from .. import core, history, library
from ..i18n import tr
from .assistant_view import Reader, _Page, describe, tidy
from .widgets import ComboBox, IconButton, label

_CITED = re.compile(r"\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]")


def _plain(text: str) -> str:
    """Words said, safe inside Markdown."""
    return re.sub(r"([\\`*_{}\[\]<>#|~])", r"\\\1", " ".join(text.split()))


class LibraryPage(_Page):
    moment = Signal(object, float)           # the Library entry to open, and where to play from
    _found = Signal(object, object)          # job, hits (from its thread)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.talk: list = []                 # [{"q", "a", "hits", "ai", "done"}], oldest first
        self._render_soon = QTimer(self, singleShot=True, interval=120, timeout=self._render)
        self._found.connect(self._on_found)

        self.col.addLayout(self._wrap(self.busy))
        self.col.addLayout(self._wrap(self.problem_bar))
        self.stack = QStackedWidget()
        self.empty = self._empty_state(
            tr("Ask your Library"),
            tr("Ask a question and get an answer from all your recordings, with links that play the exact moment. "
               "It searches by meaning, so the words don't have to match, not even the language."), "", "search", "chat")
        self.empty_go.hide()
        self.examples = QWidget()                      # one click puts one in the box, to finish or to ask
        ex = QHBoxLayout(self.examples)
        ex.setContentsMargins(12, 0, 12, 14)
        ex.setSpacing(8)
        ex.addStretch()
        for text in (tr("What did we decide about…"), tr("Who said that…"), tr("When did we talk about…"),
                     tr("Explain what the lecture says about…")):
            b = IconButton(text, variant="chip")
            b.clicked.connect(lambda _=False, t=text: self._begin_with(t))
            ex.addWidget(b)
        ex.addStretch()
        self.stack.addWidget(self.empty)
        self.view = Reader()
        self.view.setObjectName("AssistantText")
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._on_link)
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.document().setDocumentMargin(16)
        self.view.document().setDefaultStyleSheet("a { text-decoration: none; font-weight: 600; }")
        self.stack.addWidget(self.view)
        self.col.addWidget(self.stack, 1)
        self.col.addWidget(self.examples)

        row = QHBoxLayout()
        row.setContentsMargins(12, 6, 12, 2)
        row.setSpacing(6)
        self.scope = ComboBox()
        self.scope.setToolTip(tr("Which recordings to look in"))
        self.scope.setMinimumContentsLength(12)
        row.addWidget(self.scope)
        self.question = QLineEdit()
        self.question.setPlaceholderText(tr("e.g. “What did we decide about the budget?”"))
        self.question.setClearButtonEnabled(True)
        self.question.returnPressed.connect(self.ask)
        row.addWidget(self.question, 1)
        self.find_btn = IconButton(tr("Find"), "search", size=15, color="text",
                                   tooltip=tr("Only show the matching moments, without a written answer"))
        self.find_btn.clicked.connect(lambda: self.ask(ai=False))
        row.addWidget(self.find_btn)
        self.ask_btn = IconButton(tr("Ask"), "arrow-up", variant="primary", color="on_accent", size=15)
        self.ask_btn.clicked.connect(lambda: self.ask())
        row.addWidget(self.ask_btn)
        self.col.addLayout(row)
        self.note = label("", "caption", wrap=True)
        self.col.addLayout(self._wrap(self.note, 0, 8))

    # -- state ------------------------------------------------------------------------ #
    def open(self, cfg, folder: str | None = None):
        """Show the page; *folder* None keeps the choice made here before."""
        self.cfg = cfg
        folders = history.all_folders(history.load())
        keep = self.scope.currentData() if folder is None else folder
        self.scope.clear()
        self.scope.addItem(tr("All recordings"), "")
        for name in folders:
            self.scope.addItem(name, name)
        self.scope.setCurrentIndex(max(self.scope.findData(keep or ""), 0))
        self.scope.setVisible(bool(folders))
        self.refresh()
        self.question.setFocus()

    def refresh(self):
        if self.cfg is None:
            return
        search = "" if library.meaning_ready() else " " + tr("Search by meaning needs a {mb} MB download the first time.").format(mb=library.MODEL[2])
        if self.cfg.assistant == "account" and A.PRIVACY.get(self.cfg.service):
            who = A.SERVICES[self.cfg.service][0].split(" (")[0]
            text = tr("Searching happens on this computer. Ask sends the passages found to {company} through your "
                      "{who} account; Find sends nothing.").format(company=A.PRIVACY[self.cfg.service], who=who)
        else:
            text = tr("Searching happens on this computer. Answers:") + " " + describe(self.cfg)
        self.note.setText(text + search)
        self._render()

    def _begin_with(self, text: str):
        self.question.setText(text.rstrip("…") + " ")
        self.question.setFocus()

    def _busy_changed(self, busy):
        for b in (self.ask_btn, self.find_btn):
            b.setEnabled(not busy)
        if not busy:
            if self.talk:
                self.talk[-1]["done"] = True
            self.refresh()

    def _render(self):
        self.stack.setCurrentWidget(self.view if self.talk else self.empty)
        self.examples.setVisible(not self.talk)
        out = []
        for n, t in enumerate(self.talk):
            out.append(f"### {_plain(t['q'])}")
            hits = t["hits"]
            if t["a"]:
                out.append(_CITED.sub(lambda m, n=n, hits=hits: self._cite(m, n, hits), t["a"]))
            elif hits is None:
                out.append("*" + (tr("Searching…") if not t["done"] else tr("Stopped.")) + "*")
            elif hits and t["ai"] and not t["done"]:
                out.append("*" + tr("Reading what was found…") + "*")
            if hits:
                out.append("**" + (tr("Where it was said") if t["a"] else tr("Moments that match")) + "**")
                for i, h in enumerate(hits, 1):
                    clock = f" · {core.format_clock(h.start)}" if h.start >= 0 else ""
                    out.append(f"[{i} · {_plain(h.title)}{clock}](m:{n}-{i})  \n{_plain(h.quote)}")
            elif hits is not None:
                out.append(tr("Nothing in these recordings matches. Try other words, or another folder."))
        bar = self.view.verticalScrollBar()
        keep = bar.value()
        self.view.setMarkdown("\n\n".join(out))
        tidy(self.view.document(), 14)
        self._space_out()
        bar.setValue(keep)

    def _space_out(self):
        """Markdown comes out without room between its paragraphs."""
        block = self.view.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            fmt = block.blockFormat()
            fmt.setTopMargin(18 if level and block.previous().isValid() else 0)
            source = re.match(r"\d+ · ", block.text())           # its quote belongs right under it
            fmt.setBottomMargin(6 if level else 1 if source else 10)
            fmt.setLineHeight(130, 1)                          # QTextBlockFormat.ProportionalHeight
            QTextCursor(block).setBlockFormat(fmt)
            block = block.next()

    @staticmethod
    def _cite(m, n, hits) -> str:
        links = []
        for i in (int(x) for x in m.group(1).split(",")):
            links.append(f"[\\[{i}\\]](m:{n}-{i})" if hits and i <= len(hits) else "")   # a number it made up: drop it
        return "".join(links)

    def _show_last(self):
        """Bring the newest question to the top of the view."""
        doc, found = self.view.document(), None
        block = doc.begin()
        while block.isValid():
            if block.blockFormat().headingLevel() == 3:
                found = block
            block = block.next()
        if found is not None:
            self.view.verticalScrollBar().setValue(int(doc.documentLayout().blockBoundingRect(found).top()) - 8)

    # -- asking --------------------------------------------------------------------------- #
    def ask(self, ai: bool = True):
        question = self.question.text().strip()
        if not question or self.cfg is None or self.working:
            return
        folder = self.scope.currentData() or ""
        earlier = [(t["q"], t["a"]) for t in self.talk if t["a"]]
        self.talk = self.talk[-9:] + [{"q": question, "a": "", "hits": None, "ai": ai, "done": False}]
        self.question.clear()

        def work(job):
            job.progress.emit(tr("Searching your Library…"), -1)
            entries = [e for e in history.load() if not folder or e.folder == folder]
            passages = library.collect(entries, job.cancel)
            trouble = ""
            try:
                meaning = library.Meaning(job.progress.emit, job.cancel) if passages else None
            except A.Cancelled:
                raise
            except Exception as exc:                          # no internet yet: words still work
                meaning, trouble = None, str(exc) or type(exc).__name__
            # "And who said that?" says little on its own: search with the question before it too
            asked = f"{earlier[-1][0]} {question}" if earlier and len(question.split()) <= 6 else question
            hits = library.find(passages, asked, meaning, progress=job.progress.emit, cancel=job.cancel)
            self._found.emit(job, hits)
            text = ""
            if ai and hits:
                writer = self._writer(job)
                job.progress.emit(tr("Answering…"), -1)
                text = library.answer(writer, hits, question, earlier, job.text.emit, job.cancel)
            return text, trouble

        def done(result):
            text, trouble = result
            self.talk[-1]["a"] = text
            if trouble:
                self._details = trouble
                self.problem_text.setText(tr("Searched by words only: search by meaning couldn't be downloaded. It "
                                             "is tried again with your next question."))
                self.settings_btn.hide()
                self.problem_bar.show()

        self._start(work, done, on_text=self._on_text)
        self._render()
        self._show_last()

    def _on_found(self, job, hits):
        if job is self.job and self.talk:
            self.talk[-1]["hits"] = hits
            self._render()
            self._show_last()

    def _on_text(self, piece):
        self.talk[-1]["a"] += piece
        if not self._render_soon.isActive():
            self._render_soon.start()

    def _on_link(self, url):
        m = re.fullmatch(r"m:(\d+)-(\d+)", url.toString())
        if not m:
            return
        n, i = int(m.group(1)), int(m.group(2))
        if n < len(self.talk) and self.talk[n]["hits"] and 0 < i <= len(self.talk[n]["hits"]):
            hit = self.talk[n]["hits"][i - 1]
            self.moment.emit(hit.passage.entry, max(hit.start, 0.0))
