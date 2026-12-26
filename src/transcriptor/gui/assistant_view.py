"""The Summary and Translation tabs of a finished transcript."""

import bisect
import re
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QProgressBar,
    QStackedWidget,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import assistant as A
from .. import core
from ..i18n import tr
from .theme import theme
from .widgets import ComboBox, Halo, IconButton, ToggleSwitch, label

RTL = {"ar", "fa", "he", "ur", "ps", "sd", "yi"}
_TIME = re.compile(r"\[(\d{1,2}(?::\d\d){1,2})\]")


def languages(first: str = ""):
    """(name, code) for every language, the commonest first (*first* adds an entry on top)."""
    out = [(first, "")] if first else []
    return out + [(tr(n), c) for n, c in core.LANGUAGES if c]


def describe(cfg) -> str:
    """How the assistant will run, in a few words, with what the user should know about it."""
    if cfg.assistant != "account":
        repo, file, mb, name, _ = A.LOCAL_MODELS[cfg.local_model]
        extra = "" if A.local_ready(cfg.local_model) else tr(" ({value:.1f} GB, downloaded the first time)").format(value = mb / 1024)
        return tr("Runs on this computer with the {name} model{extra}. Nothing leaves your computer.").format(name = name, extra = extra)
    label_ = A.SERVICES[cfg.service][0].split(" (")[0]
    company = A.PRIVACY.get(cfg.service)
    if company:
        return tr("Runs with your {label_} account: the transcript is sent to {company}.").format(label_ = label_, company = company)
    return tr("Runs with {label_}.").format(label_ = label_)


def translator_note(cfg) -> str:
    if cfg.assistant == "account":
        return describe(cfg)
    extra = "" if A.translator_ready() else tr(" ({value} MB, downloaded the first time)").format(value = A.TRANSLATOR[2])
    return tr("Translated on this computer{extra}. Nothing leaves your computer.").format(extra = extra)


def linked(markdown: str) -> str:
    """[m:ss] times become links that play the recording from there."""
    markdown = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", markdown)
    return _TIME.sub(lambda m: f"[{m.group(1)}](t:{_seconds(m.group(1)):.0f})", markdown)


def _seconds(clock: str) -> float:
    total = 0.0
    for part in clock.split(":"):
        total = total * 60 + float(part)
    return total


def plain(markdown: str) -> str:
    """Markdown without its marks, for copying into an email or a document."""
    text = re.sub(r"^#{1,6}\s*", "", markdown, flags=re.M)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"^\s*[-*]\s+", "• ", text, flags=re.M)
    return text.strip()


class Job(QObject):
    """Runs an assistant task on a background thread; everything arrives on the GUI thread."""
    progress = Signal(str, float)
    text = Signal(str)
    line = Signal(int, str)
    done = Signal(object)
    failed = Signal(str, str)        # message for people, technical details

    def __init__(self, work, parent=None):
        super().__init__(parent)
        self.cancel = threading.Event()
        self._work = work
        self._thread = threading.Thread(target=self._run, name="transcriptor-job", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self.cancel.set()

    def running(self) -> bool:
        return self._thread.is_alive()

    def _run(self):
        try:
            result = self._work(self)
        except A.Cancelled:
            self.failed.emit("", "")
        except A.AssistantError as exc:
            self.failed.emit(str(exc), "".join(traceback.format_exception(exc)))
        except MemoryError as exc:
            self.failed.emit(tr("There isn't enough free memory. Close other programs, or choose the Standard model in Settings › Assistant."), "".join(traceback.format_exception(exc)))
        except Exception as exc:
            self.failed.emit(tr("Something went wrong: {exc}").format(exc=exc), "".join(traceback.format_exception(exc)))
        else:
            self.done.emit(result)


def tidy(document, size: float):
    """Markdown comes out with huge headings, deep bullets and lines too close; calm it down."""
    document.setIndentWidth(20)
    block = document.begin()
    while block.isValid():
        level = block.blockFormat().headingLevel()
        cursor = QTextCursor(block)
        fmt = block.blockFormat()
        fmt.setLineHeight(130, QTextBlockFormat.ProportionalHeight.value)
        if level:
            fmt.setTopMargin(20 if block.previous().isValid() else 0)
            fmt.setBottomMargin(6)
        else:
            fmt.setTopMargin(0)
            fmt.setBottomMargin(5 if block.textList() else 8)
        cursor.setBlockFormat(fmt)
        if level:
            cursor.select(QTextCursor.BlockUnderCursor)
            char = QTextCharFormat()
            f = QFont(theme.font_family)
            f.setPixelSize(round(size * (1.15 if level <= 2 else 1.05)))
            f.setWeight(QFont.DemiBold)
            char.setFont(f)
            cursor.mergeCharFormat(char)
        block = block.next()


class Reader(QTextBrowser):
    """Shows what a model wrote. It never fetches anything: a picture in the text would make the
    computer ask for a file or an address the model chose."""

    def loadResource(self, _kind, _url):           # noqa: N802 (Qt naming)
        return None


class _Page(QWidget):
    """What both tabs share: the empty state, the busy line and the error line."""
    seek = Signal(float)
    report = Signal(str, str)        # open the report window: message, details
    problem = Signal(str, str)       # something went wrong (the window offers to report it)
    open_settings = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = None
        self.media: Path | None = None
        self.segments, self.speakers, self.language, self.names = [], None, None, {}
        self.results: dict = {}
        self.job: Job | None = None
        self._details = ""

        self.col = QVBoxLayout(self)
        self.col.setContentsMargins(0, 0, 0, 0)
        self.col.setSpacing(0)

        self.busy = QFrame()
        self.busy.setObjectName("ReviewBanner")
        row = QHBoxLayout(self.busy)
        row.setContentsMargins(12, 8, 8, 8)
        row.setSpacing(10)
        self.busy_text = label("", "muted")
        row.addWidget(self.busy_text, 1)
        self.busy_bar = QProgressBar()
        self.busy_bar.setRange(0, 1000)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setFixedWidth(120)
        row.addWidget(self.busy_bar)
        stop = IconButton(tr("Stop"), variant="link")
        stop.clicked.connect(self.stop)
        row.addWidget(stop)
        self.busy.hide()

        self.problem_bar = QFrame()
        self.problem_bar.setObjectName("ReviewBanner")
        row = QHBoxLayout(self.problem_bar)
        row.setContentsMargins(12, 8, 8, 8)
        row.setSpacing(10)
        self.problem_text = label("", "warn", wrap=True)
        row.addWidget(self.problem_text, 1)
        self.settings_btn = IconButton(tr("Settings"), variant="link", color="accent")
        self.settings_btn.clicked.connect(self.open_settings.emit)
        row.addWidget(self.settings_btn, 0, Qt.AlignVCenter)
        report = IconButton(tr("Report this problem"), "bug", variant="link", color="accent", size=14)
        report.clicked.connect(lambda: self.report.emit(self.problem_text.text(), self._details))
        row.addWidget(report, 0, Qt.AlignVCenter)
        self.problem_bar.hide()

    @staticmethod
    def _wrap(widget, top=4, bottom=4):
        box = QHBoxLayout()
        box.setContentsMargins(12, top, 12, bottom)
        box.addWidget(widget)
        return box

    def _empty_state(self, title, text, button, icon, picture="sparkle"):
        page = QWidget()
        outer = QHBoxLayout(page)
        outer.setContentsMargins(24, 24, 24, 24)
        inner = QWidget()
        inner.setMaximumWidth(520)
        outer.addWidget(inner)
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        col.addStretch(2)
        col.addWidget(Halo(picture), 0, Qt.AlignHCenter)
        col.addSpacing(6)
        head = label(title, "heading")
        head.setAlignment(Qt.AlignHCenter)
        col.addWidget(head)
        caption = label(text, "muted", wrap=True)
        caption.setAlignment(Qt.AlignHCenter)
        col.addWidget(caption)
        self.empty_controls = QHBoxLayout()
        self.empty_controls.setSpacing(8)
        self.empty_controls.addStretch()
        self.empty_go = IconButton(button, icon, variant="primary", color="on_accent", size=15)
        self.empty_controls.addWidget(self.empty_go)
        self.empty_controls.addStretch()
        col.addSpacing(6)
        col.addLayout(self.empty_controls)
        self.empty_note = label("", "caption", wrap=True)
        self.empty_note.setAlignment(Qt.AlignHCenter)
        col.addWidget(self.empty_note)
        col.addStretch(3)
        return page

    # -- what it works on ----------------------------------------------------------- #
    def set_source(self, cfg, media, segments, speakers, language, names=None):
        """The transcript on show (call again after it was corrected)."""
        changed = media != self.media
        if changed:
            self.stop()
        self.cfg, self.media = cfg, Path(media) if media else None
        self.segments, self.speakers, self.language, self.names = segments, speakers, language, names or {}
        if changed:
            self.results = A.load_results(self.media) if self.media else {}
            self._hide_problem()
        self.refresh()

    def refresh(self):
        raise NotImplementedError

    def clear(self):
        self.stop()
        self.media, self.segments, self.results = None, [], {}

    @property
    def fingerprint(self) -> str:
        return A.fingerprint(self.segments)

    # -- running ------------------------------------------------------------------- #
    def _start(self, work, on_done, on_text=None, on_line=None):
        self.stop()
        self._hide_problem()
        job = Job(work, self)
        job.progress.connect(self._on_progress)
        def current(fn):                                 # not for a recording that is no longer shown
            return lambda *a: fn(*a) if job is self.job else None
        job.done.connect(current(on_done))
        job.failed.connect(self._on_failed)
        job.done.connect(lambda *_: self._finished(job))
        job.failed.connect(lambda *_: self._finished(job))
        if on_text:
            job.text.connect(current(on_text))
        if on_line:
            job.line.connect(current(on_line))
        self.job = job
        self.busy_text.setText(tr("Starting…"))
        self.busy_bar.setRange(0, 0)
        self.busy.show()
        self._busy_changed(True)
        job.start()

    def stop(self):
        if self.job is not None:
            self.job.stop()
            self.job = None
            self.busy.hide()
            self._busy_changed(False)

    @property
    def working(self) -> bool:
        return self.job is not None

    def _finished(self, job):
        if job is self.job:
            self.job = None
            self.busy.hide()
            self._busy_changed(False)

    def _busy_changed(self, busy: bool):
        pass

    def _on_progress(self, text, frac):
        if self.sender() is not self.job:
            return
        self.busy_text.setText(text)
        if frac < 0:
            self.busy_bar.setRange(0, 0)
        else:
            self.busy_bar.setRange(0, 1000)
            self.busy_bar.setValue(int(frac * 1000))

    def _on_failed(self, message, details):
        if self.sender() is not self.job or not message:
            return
        self._details = details
        self.problem_text.setText(message)
        self.settings_btn.setVisible(any(w in message for w in ("Settings", tr("Settings"))) or "model" in message.lower())
        self.problem_bar.show()
        self.problem.emit(message, details)

    def _hide_problem(self):
        self.problem_bar.hide()

    def _writer(self, job):
        return A.writer_for(self.cfg, job.progress.emit, job.cancel)


class SummaryPage(_Page):
    """A summary with key points, decisions, action items and chapters, and questions about it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stream = ""                 # the answer being written
        self.asking = ""                 # its question
        self._render_soon = QTimer(self, singleShot=True, interval=120, timeout=self._render)

        head = QHBoxLayout()
        head.setContentsMargins(16, 6, 10, 2)
        head.setSpacing(4)
        self.made = label("", "caption")
        self.made.setMinimumWidth(10)
        head.addWidget(self.made, 1)
        self.redo = IconButton(tr("Update"), "restart", variant="ghost", color="text2", size=15,
                               tooltip=tr("Make the summary again"))
        self.redo.clicked.connect(self.summarise)
        self.copy = IconButton("", "copy", variant="ghost", color="text2", size=16,
                               tooltip=tr("Copy the summary"))
        self.copy.clicked.connect(self.copy_text)
        self.export = IconButton("", "download", variant="ghost", color="text2", size=16,
                                 tooltip=tr("Save the summary as a file"))
        self.export.clicked.connect(self.save_as)
        for b in (self.redo, self.copy, self.export):
            head.addWidget(b)
        self.head = QWidget()
        self.head.setLayout(head)
        self.col.addWidget(self.head)
        self.col.addLayout(self._wrap(self.busy))
        self.col.addLayout(self._wrap(self.problem_bar))

        self.stack = QStackedWidget()
        self.empty = self._empty_state(
            tr("Summary and chapters"),
            tr("A short summary, the key points, decisions and action items, and chapters you can click to jump to. Ask questions about the recording below."), tr("Summarise"), "check")
        self.empty_go.clicked.connect(self.summarise)
        self.write_in = ComboBox()
        for name, code in languages(tr("Its own language")):
            self.write_in.addItem(name.split(" (")[0] if code else tr("Write in its own language"), code)
        self.write_in.setToolTip(tr("The language the summary is written in"))
        self.write_in.setMinimumContentsLength(20)
        self.write_in.currentIndexChanged.connect(self._on_write_in)
        self.empty_controls.insertWidget(1, self.write_in)
        self.stack.addWidget(self.empty)
        self.view = Reader()
        self.view.setObjectName("AssistantText")
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._on_link)
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.document().setDocumentMargin(16)
        self.view.document().setDefaultStyleSheet(
            "h1, h2 { font-size: 1.15em; font-weight: 600; margin-top: 14px; margin-bottom: 4px; }"
            "h3 { font-size: 1em; font-weight: 600; margin-top: 10px; margin-bottom: 2px; }"
            "p { margin-top: 2px; margin-bottom: 6px; } li { margin-bottom: 3px; }"
            "a { text-decoration: none; font-weight: 600; }")
        self.stack.addWidget(self.view)
        self.col.addWidget(self.stack, 1)

        ask = QHBoxLayout()
        ask.setContentsMargins(12, 6, 12, 8)
        ask.setSpacing(6)
        self.question = QLineEdit()
        self.question.setPlaceholderText(tr("Ask about this recording, e.g. “What was decided about the budget?”"))
        self.question.setClearButtonEnabled(True)
        self.question.returnPressed.connect(self.ask)
        self.ask_btn = IconButton(tr("Ask"), "arrow-up", variant="primary", color="on_accent", size=15)
        self.ask_btn.clicked.connect(self.ask)
        ask.addWidget(self.question, 1)
        ask.addWidget(self.ask_btn)
        self.col.addLayout(ask)

    # -- state ----------------------------------------------------------------------- #
    def refresh(self):
        if self.cfg is None:
            return
        self.write_in.blockSignals(True)
        self.write_in.setCurrentIndex(max(0, self.write_in.findData(self.cfg.summary_language)))
        self.write_in.blockSignals(False)
        self.empty_note.setText(describe(self.cfg))
        self._render()

    def _on_write_in(self):
        if self.cfg is not None:
            self.cfg.summary_language = self.write_in.currentData() or ""

    @property
    def summary(self) -> dict | None:
        s = self.results.get("summary")
        return s if isinstance(s, dict) and s.get("text") else None

    @property
    def qa(self) -> list:
        return [x for x in self.results.get("qa", []) if isinstance(x, list) and len(x) == 2]

    def _render(self):
        s, qa = self.summary, self.qa
        has = bool(s or qa or self.working)
        self.stack.setCurrentWidget(self.view if has else self.empty)
        parts = []
        if self.working and not self.asking:
            parts.append(self.stream or "*" + tr("Writing…") + "*")
        elif s:
            parts.append(s["text"])
        if qa or self.asking:
            parts.append("## " + tr("Questions"))
            for q, a in qa:
                parts.append(f"**{q}**\n\n{a}")
            if self.asking:
                parts.append(f"**{self.asking}**\n\n{self.stream or '*' + tr('Thinking…') + '*'}")
        bar = self.view.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        keep = bar.value()
        self.view.setMarkdown(linked("\n\n".join(parts)))
        tidy(self.view.document(), 14)
        bar.setValue(bar.maximum() if (self.working and at_end) else keep)
        made = ""
        if s:
            when = time.strftime("%d %b %Y", time.localtime(s.get("when", 0)))
            made = tr("Made {get}  ·  {when}").format(get = s.get('by', ''), when = when)
            if s.get("source") != self.fingerprint:
                made = tr("The transcript was corrected after this summary was made.  Update it to match.")
        self.made.setText(made)
        self.made.setProperty("role", "warn" if s and s.get("source") != self.fingerprint else "caption")
        self.made.style().unpolish(self.made)
        self.made.style().polish(self.made)
        for b in (self.redo, self.copy, self.export):
            b.setVisible(bool(s) and not self.working)
        self.redo.setText(tr("Update") if s and s.get("source") != self.fingerprint else tr("Redo"))
        if not s and qa and not self.working:
            self.redo.setText(tr("Summarise"))
            self.redo.show()
        self.head.setVisible(has)

    def _busy_changed(self, busy):
        self.ask_btn.setEnabled(not busy)
        self.empty_go.setEnabled(not busy)
        if not busy:
            self.asking, self.stream = "", ""
            self._render()

    # -- actions ----------------------------------------------------------------------- #
    def summarise(self):
        if not self.segments or self.cfg is None:
            return
        segments, speakers, names, media = list(self.segments), self.speakers, dict(self.names), self.media
        lang, source = self.cfg.summary_language or None, self.language
        self.stream, self.asking = "", ""

        def work(job):
            writer = self._writer(job)
            text = A.summarise(writer, segments, speakers, lang, source, job.progress.emit, job.text.emit,
                               job.cancel, names)
            return {"text": text, **A.stamp(writer, A.fingerprint(segments)), "language": lang or ""}

        def done(result):
            self.results = A.update_results(media, lambda d: d.update(summary=result))
            self._render()

        self._start(work, done, on_text=self._on_text)
        self._render()

    def ask(self):
        question = self.question.text().strip()
        if not question or not self.segments or self.cfg is None or self.working:
            return
        segments, speakers, history = list(self.segments), self.speakers, list(self.qa)
        names, media = dict(self.names), self.media
        self.asking, self.stream = question, ""
        self.question.clear()

        def work(job):
            writer = self._writer(job)
            job.progress.emit(tr("Reading the transcript…"), -1)
            return A.answer(writer, segments, question, history, speakers, job.text.emit, job.cancel, names)

        def done(text):
            self.results = A.update_results(media, lambda d: A.keep_answer(d, question, text))

        self._start(work, done, on_text=self._on_text)
        self._render()
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_text(self, piece):
        if not self.stream:
            self.busy_text.setText(tr("Writing…") if not self.asking else tr("Answering…"))
            self.busy_bar.setRange(0, 0)
        self.stream += piece
        if not self._render_soon.isActive():
            self._render_soon.start()

    def _on_link(self, url):
        if url.scheme() == "t":
            self.seek.emit(float(url.path() or url.toString()[2:]))

    def text(self) -> str:
        parts = [self.summary["text"]] if self.summary else []
        if self.qa:
            parts.append("## " + tr("Questions") + "\n\n" + "\n\n".join(f"**{q}**\n\n{a}" for q, a in self.qa))
        return "\n\n".join(parts)

    def copy_text(self):
        QGuiApplication.clipboard().setText(plain(self.text()))

    def save_as(self):
        if not self.text():
            return
        stem = self.media.with_name(self.media.stem + tr(" - summary")) if self.media else Path("Summary")
        path, chosen = QFileDialog.getSaveFileName(
            self, tr("Save the summary"), str(stem) + ".docx",
            tr("Word document (*.docx);;Markdown (*.md);;Plain text (*.txt)"))
        if not path:
            return
        path = Path(path)
        try:
            if path.suffix.lower() == ".docx":
                from .. import documents
                paras = [p for p in plain(self.text()).split("\n") if p.strip()]
                path.write_bytes(documents.docx_bytes(paras, {"file": self.media.name if self.media else ""}))
            elif path.suffix.lower() == ".md":
                path.write_text(self.text() + "\n", encoding="utf-8")
            else:
                path.write_text(plain(self.text()) + "\n", encoding="utf-8")
        except OSError as exc:
            self._on_failed_now(tr("Couldn't save the summary: {value}").format(value=exc.strerror or exc))

    def _on_failed_now(self, message):
        self._details = ""
        self.problem_text.setText(message)
        self.settings_btn.hide()
        self.problem_bar.show()

    def set_result(self, results: dict):
        """Results made in the background (automatically after transcribing)."""
        if not self.working:
            self.results = results
            self._render()


class _Row(QStyledItemDelegate):
    """Tints the line being played: the style sheet would paint over an item's own background."""

    def paint(self, painter, option, index):
        tint = index.data(Qt.BackgroundRole)
        if tint is not None:
            painter.fillRect(option.rect, tint)
        super().paint(painter, option, index)

    def sizeHint(self, option, index):
        """Measured here: the style's own guess is a line too many or too few."""
        width = self.parent().columnWidth(index.column()) - 24          # the padding and Qt's own margin
        text = option.fontMetrics.boundingRect(0, 0, max(width, 40), 100000, Qt.TextWordWrap, index.data() or "")
        return QSize(width, text.height() + 24)


class TranslationPage(_Page):
    """The transcript in another language, line by line, with the original beside it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lines: list[str] = []
        self.units: list = []                 # what is translated: whole sentences, with their times
        self._starts: list[float] = []
        self._current = -1

        head = QHBoxLayout()
        head.setContentsMargins(16, 6, 10, 2)
        head.setSpacing(6)
        head.addWidget(label(tr("Into"), "muted"))
        self.target = ComboBox()
        self.target.setMaxVisibleItems(14)
        for name, code in languages():
            self.target.addItem(name, code)
        self.target.setMinimumContentsLength(16)
        self.target.currentIndexChanged.connect(self._on_target)
        head.addWidget(self.target)
        self.go = IconButton(tr("Translate"), "globe", variant="primary", color="on_accent", size=15)
        self.go.clicked.connect(self.translate)
        head.addWidget(self.go)
        self.redo = IconButton("", "restart", variant="ghost", color="text2", size=16,
                               tooltip=tr("Translate again"))
        self.redo.clicked.connect(self.translate)
        head.addWidget(self.redo)
        head.addStretch()
        self.both_switch = ToggleSwitch()
        self.both_switch.setChecked(True)
        self.both_switch.toggled.connect(self._show_original)
        self.both_label = label(tr("Original"), "muted")
        head.addWidget(self.both_label)
        head.addWidget(self.both_switch)
        self.copy = IconButton("", "copy", variant="ghost", color="text2", size=16,
                               tooltip=tr("Copy the translation"))
        self.copy.clicked.connect(self.copy_text)
        self.export = IconButton("", "download", variant="ghost", color="text2", size=16,
                                 tooltip=tr("Save the translation as subtitles, text or a document"))
        self.export.clicked.connect(self.save_as)
        head.addWidget(self.copy)
        head.addWidget(self.export)
        self.col.addLayout(head)
        self.made = label("", "caption")
        made = QHBoxLayout()
        made.setContentsMargins(16, 0, 16, 2)
        made.addWidget(self.made)
        self.col.addLayout(made)
        self.col.addLayout(self._wrap(self.busy))
        self.col.addLayout(self._wrap(self.problem_bar))

        self.stack = QStackedWidget()
        self.empty = self._empty_state(
            tr("Translate this transcript"),
            tr("Every line is translated and keeps its time, so you can listen along, and save the translation as subtitles or a document."), tr("Translate"), "globe", "globe")
        self.empty_go.hide()                      # the header has the button
        self.stack.addWidget(self.empty)
        self.table = QTableWidget(0, 3)
        self.table.setObjectName("TranslationTable")
        self.table.setHorizontalHeaderLabels(["", tr("Original"), tr("Translation")])
        self.table.horizontalHeader().hide()
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setWordWrap(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setFrameShape(QFrame.NoFrame)
        self.table.setTextElideMode(Qt.ElideNone)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 64)
        self.table.cellClicked.connect(self._on_click)
        self.table.setItemDelegate(_Row(self.table))
        self._fit_soon = QTimer(self, singleShot=True, interval=60, timeout=self._fit_rows)
        hh.sectionResized.connect(lambda *_: self._fit_soon.start())      # the texts wrap differently now
        self.stack.addWidget(self.table)
        self.col.addWidget(self.stack, 1)

    @property
    def code(self) -> str:
        return self.target.currentData() or ""

    @property
    def stored(self) -> dict | None:
        t = self.results.get("translations", {}).get(self.code)
        return t if isinstance(t, dict) and isinstance(t.get("lines"), list) else None

    def refresh(self):
        if self.cfg is None:
            return
        code = self.cfg.translate_to or ("en" if self.language != "en" else "fa")
        self.target.blockSignals(True)
        self.target.setCurrentIndex(max(0, self.target.findData(code)))
        self.target.blockSignals(False)
        self._show_stored()

    def _on_target(self):
        if self.cfg is not None:
            self.cfg.translate_to = self.code
        if not self.working:
            self._show_stored()

    def _units_for(self, t) -> list:
        """The sentences a stored translation was made of (older ones went line by line)."""
        groups = t.get("groups") if t else None
        if groups and all(isinstance(g, list) and len(g) == 2 for g in groups) and \
                groups[-1][1] == len(self.segments) - 1:
            return A.join_sentences(self.segments, [tuple(g) for g in groups])
        if t and len(t.get("lines", [])) == len(self.segments):
            return list(self.segments)
        return A.join_sentences(self.segments, A.sentences(self.segments))

    def _show_stored(self):
        t = self.stored
        self.units = self._units_for(t)
        self.lines = list(t["lines"]) if t and len(t["lines"]) == len(self.units) else []
        if not self.lines:
            self.units = A.join_sentences(self.segments, A.sentences(self.segments))
        self._fill()
        if self.lines:
            when = time.strftime("%d %b %Y", time.localtime(t.get("when", 0)))
            note = tr("Translated {get}  ·  {when}").format(get = t.get('by', ''), when = when)
            if t.get("source") != self.fingerprint:
                note = tr("The transcript was corrected after this translation was made. Translate again to match.")
            self.made.setText(note)
        else:
            self.made.setText("")
        self.empty_note.setText(translator_note(self.cfg))
        same = self.code == self.language
        self.go.setVisible(not self.lines)
        self.redo.setVisible(bool(self.lines) and not self.working)
        self.go.setEnabled(not same and not self.working)
        if same:
            self.made.setText(tr("The recording is already in this language."))

    def _fill(self):
        show = bool(self.lines) or self.working
        self.stack.setCurrentWidget(self.table if show else self.empty)
        for w in (self.copy, self.export, self.both_label, self.both_switch):
            w.setVisible(bool(self.lines) and not self.working)
        self.table.setRowCount(len(self.units) if show else 0)
        self._starts = [s for s, _, _ in self.units]
        rtl = self.code in RTL
        for i, (start, _end, text) in enumerate(self.units if show else []):
            when = QTableWidgetItem(core.format_clock(start) if start >= 0 else "")
            when.setTextAlignment(Qt.AlignRight | Qt.AlignTop)
            orig = QTableWidgetItem(text)
            orig.setTextAlignment((Qt.AlignRight if self.language in RTL else Qt.AlignLeft) | Qt.AlignTop)
            self.table.setItem(i, 0, when)
            self.table.setItem(i, 1, orig)
            self._set_line(i, self.lines[i] if i < len(self.lines) else "", rtl)
        self.table.setColumnHidden(1, not self.both_switch.isChecked())
        self._fit_rows()
        self._current = -1

    def _set_line(self, row, text, rtl=None):
        rtl = self.code in RTL if rtl is None else rtl
        item = QTableWidgetItem(text)
        item.setTextAlignment((Qt.AlignRight if rtl else Qt.AlignLeft) | Qt.AlignTop)
        self.table.setItem(row, 2, item)

    def _show_original(self, on):
        self.table.setColumnHidden(1, not on)
        self._fit_rows()

    def _fit_rows(self, rows=None):
        """Tall enough for every wrapped line."""
        for row in (range(self.table.rowCount()) if rows is None else rows):
            self.table.resizeRowToContents(row)

    def _busy_changed(self, busy):
        self.target.setEnabled(not busy)
        if not busy:
            self._show_stored()
        else:
            self.go.setEnabled(False)

    def translate(self):
        if not self.segments or self.cfg is None or not self.code:
            return
        groups = A.sentences(self.segments)               # whole sentences translate far better than pieces
        self.units = A.join_sentences(self.segments, groups)
        texts = [t for _, _, t in self.units]
        source, target, segments, media = self.language or "", self.code, list(self.segments), self.media
        if not source:
            self._on_failed_now(tr("The recording's language isn't known, so it can't be translated. Transcribe it again with its language chosen in Settings."))
            return
        self.lines = []
        self._fill()

        def work(job):
            writer = self._writer(job) if self.cfg.assistant == "account" else None
            lines = A.translate(texts, source, target, writer, job.progress.emit, job.cancel, job.line.emit)
            return {"lines": lines, "groups": [list(g) for g in groups], **A.stamp(writer, A.fingerprint(segments))}

        def done(result):
            self.results = A.update_results(media, lambda d: A.keep_translation(d, target, result))
            self._show_stored()

        self._start(work, done, on_line=self._on_line)
        self._fill()

    def _on_line(self, row, text):
        if row >= self.table.rowCount():
            return
        self._set_line(row, text)
        self._fit_rows([row])

    def _on_failed_now(self, message):
        self._details = ""
        self.problem_text.setText(message)
        self.settings_btn.hide()
        self.problem_bar.show()

    def _on_click(self, row, _col):
        if 0 <= row < len(self._starts) and self._starts[row] >= 0:
            self.seek.emit(self._starts[row])

    def set_playhead(self, seconds: float):
        """Mark the line being played."""
        if not self._starts or self.stack.currentWidget() is not self.table:
            return
        row = max(0, bisect.bisect_right(self._starts, seconds + 0.05) - 1)
        if row != self._current:
            self._mark(self._current, False)
            self._current = row
            self._mark(row, True)

    def _mark(self, row, on):
        if not 0 <= row < self.table.rowCount():
            return
        from .theme import theme
        color = QColor(theme.t.accent)
        color.setAlphaF(0.12)
        for c in range(3):
            item = self.table.item(row, c)
            if item is not None:
                item.setBackground(color if on else QColor(0, 0, 0, 0))

    def translated_segments(self):
        return [(s, e, self.lines[i]) for i, (s, e, _) in enumerate(self.units) if i < len(self.lines)]

    def text(self) -> str:
        return "\n".join(self.lines)

    def copy_text(self):
        QGuiApplication.clipboard().setText(core.paragraphs(self.translated_segments()) if self.lines else "")

    def save_as(self):
        if not self.lines or not self.media:
            return
        name = core.LANGUAGE_NAMES.get(self.code, self.code).split(" (")[0]
        stem = self.media.with_name(f"{self.media.stem} ({name})")
        filters = {"Word document (*.docx)": ".docx", "SRT subtitles (*.srt)": ".srt",
                   "WebVTT subtitles (*.vtt)": ".vtt", "Plain text (*.txt)": ".txt",
                   "Text with timestamps (*.timestamps.txt)": ".timestamps.txt",
                   "Word document, both languages (*.docx)": ".docx", "SRT subtitles, both languages (*.srt)": ".srt",
                   "WebVTT subtitles, both languages (*.vtt)": ".vtt"}
        path, chosen = QFileDialog.getSaveFileName(self, tr("Save the translation"), str(stem) + ".docx",
                                                   ";;".join(filters))
        if not path:
            return
        path = Path(path)
        if not any(path.name.lower().endswith(s) for s in filters.values()):
            path = path.with_name(path.name + filters.get(chosen, ".txt"))
        try:
            if "both languages" in chosen and path.suffix.lower() in (".docx", ".srt", ".vtt"):
                if path.suffix.lower() != ".docx" and any(start < 0 for start, _end, _text in self.units):
                    self._on_failed_now(tr("Subtitles need times, and this transcript has none. Choose Word instead."))
                    return
                self._save_both(path)
                return
            if not path.exists():
                path.touch()
            core.save_transcript([path], self.translated_segments(),
                                 meta={"file": self.media.name, "language": self.code})
        except OSError as exc:
            self._on_failed_now(tr("Couldn't save the translation: {value}").format(value=exc.strerror or exc))

    def _save_both(self, path: Path):
        from .. import bilingual, documents
        if path.suffix.lower() == ".docx":
            path.write_bytes(documents.docx_bytes(bilingual.paragraphs(self.units, self.lines),
                                                  {"file": self.media.name, "both": True}))
        else:
            path.write_text(bilingual.subtitles(self.units, self.lines, path.suffix.lower() == ".vtt"), encoding="utf-8")

    def set_result(self, results: dict):
        if not self.working:
            self.results = results
            self._show_stored()


class Helper(QObject):
    """Summarises and translates new transcripts in the background, one at a time, when the
    settings ask for it. Results are saved with the recording; the review picks them up."""
    result = Signal(object)              # the recording whose results changed
    status = Signal(str)                 # a short line for the status bar ("" = idle)
    failed = Signal(str, str)

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.waiting: list = []
        self.job: Job | None = None

    def after_transcribing(self, media, outputs):
        c = self.cfg
        if not (c.auto_summary or c.auto_translate):
            return
        self.waiting.append((Path(media), list(outputs), c.auto_summary, c.auto_translate))
        self._next()

    def _next(self):
        if self.job is not None or not self.waiting:
            return
        media, outputs, summary, target = self.waiting.pop(0)
        found = core.load_review(media, outputs) or core.load_transcript(outputs)
        if found is None or not found.segments:
            self._next()
            return
        segments, speakers = found.segments, (found.speakers if any(found.speakers or []) else None)
        source, names = found.meta.get("language") or None, core.speaker_names(found.meta)
        cfg = self.cfg

        def work(job):
            results = A.load_results(media)
            fp = A.fingerprint(segments)
            if summary and (results.get("summary") or {}).get("source") != fp:
                writer = A.writer_for(cfg, job.progress.emit, job.cancel)
                job.progress.emit(tr("Summarising {name}…").format(name=media.name), -1)
                text = A.summarise(writer, segments, speakers, cfg.summary_language or None, source,
                                   cancel=job.cancel, names=names)
                made = {"text": text, **A.stamp(writer, fp), "language": cfg.summary_language}
                A.update_results(media, lambda d: d.update(summary=made))
                self.result.emit(media)
            if target and source and target != source and \
                    (results.get("translations", {}).get(target) or {}).get("source") != fp:
                writer = A.writer_for(cfg, job.progress.emit, job.cancel) if cfg.assistant == "account" else None
                job.progress.emit(tr("Translating {name}…").format(name=media.name), -1)
                groups = A.sentences(segments)
                texts = [t for _, _, t in A.join_sentences(segments, groups)]
                lines = A.translate(texts, source, target, writer, cancel=job.cancel)
                translated = {"lines": lines, "groups": [list(g) for g in groups], **A.stamp(writer, fp)}
                A.update_results(media, lambda d: A.keep_translation(d, target, translated))
                self.result.emit(media)

        job = Job(work, self)
        job.progress.connect(lambda text, _f: self.status.emit(text))
        job.done.connect(lambda _r: self._finished())
        job.failed.connect(lambda m, d: (self.failed.emit(m, d) if m else None, self._finished()))
        self.job = job
        job.start()

    def _finished(self):
        self.job = None
        self.status.emit("")
        self._next()

    def stop(self):
        self.waiting.clear()
        if self.job is not None:
            self.job.stop()

    @property
    def busy(self) -> bool:
        return self.job is not None
