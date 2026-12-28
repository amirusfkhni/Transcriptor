"""The main window: layout, queue management and the run/stop workflow."""

import contextlib
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import (
    QItemSelection,
    QItemSelectionRange,
    QPoint,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, assistant, core, exports, history, links, live, online, recording, terms, video
from ..config import AppConfig
from ..graphics import NOTES as GRAPHICS_NOTES
from ..i18n import here, keys, tr
from . import icons, winfx
from .assistant_view import Helper
from .background import Background
from .captions import Captions
from .export_dialog import ExportDialog, Source
from .history_panel import HistoryPanel
from .home import HomePage
from .library_view import LibraryPage
from .link_dialog import LinkDialog, LinkFetcher
from .models_dialog import Downloads, ModelsDialog
from .online_panel import OnlinePanel
from .queue import DONE, ERROR, FINISHED, PENDING, RUNNING, SKIPPED, QueueModel, QueueView
from .record import WHAT, RecordDialog, RecordPanel, RecordSession
from .report_dialog import ProblemPopup, ReportDialog
from .review import ReviewView
from .settings_panel import (
    FORMAT_SHORT,
    LANGUAGE_BY_CODE,
    PRESET_HINT,
    TOP_LANGUAGES,
    SettingsPanel,
    agree_to_upload,
    human_mb,
)
from .theme import theme
from .transcript import TranscriptView
from .updating import UpdateBar, Updater
from .watcher import FolderWatcher
from .widgets import (
    ElidedLabel,
    IconButton,
    Menu,
    NavButton,
    PageFade,
    QuickChoice,
    Splitter,
    Toast,
    label,
)
from .worker import BatchRunner

# Switching to the Library. On a Mac, Command-H hides the app, so it is Shift-Command-L there.

DEFAULT_SPLIT = 0.4                    # the queue's share of the width (the transcript gets the rest)

MEDIA_FILTER = (tr("Audio and video files (") + " ".join(f"*{e}" for e in sorted(core.SUPPORTED_EXTENSIONS))
                + tr(");;All files (*)"))


class DropOverlay(QWidget):
    """Shown while files are dragged over the window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, _):
        t = theme.t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(t.window)
        c.setAlpha(225)
        p.fillRect(self.rect(), c)
        box = QRectF(self.rect()).adjusted(18, 18, -18, -18)
        pen = QPen(QColor(t.accent), 2, Qt.DashLine)
        p.setPen(pen)
        p.setBrush(t.accent_soft)
        p.drawRoundedRect(box, 16, 16)
        p.drawPixmap(int(box.center().x() - 24), int(box.center().y() - 56),
                     icons.pixmap("upload", t.accent, 48, 1.6))
        f = self.font()
        f.setPixelSize(20)
        f.setWeight(f.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(t.text))
        p.drawText(QRectF(box.left(), box.center().y() + 8, box.width(), 32), Qt.AlignCenter,
                   tr("Drop files or folders to add them"))


MAC = sys.platform == "darwin"


class MainWindow(QMainWindow):
    def __init__(self, cfg: AppConfig, initial_paths=()):
        super().__init__()
        self.cfg = cfg
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icons.app_icon())
        self.setAcceptDrops(True)
        self.setMinimumSize(940, 620)
        self.resize(1120, 740)
        if cfg.window and len(cfg.window) == 4:
            x, y, w, h = cfg.window
            if QGuiApplication.screenAt(QPoint(x + 40, y + 40)):
                self.setGeometry(x, y, max(w, 940), max(h, 620))

        self.model = QueueModel(self)
        self.runner = BatchRunner(parent=self)
        self.downloads = Downloads(self)        # model manager downloads outlive its dialog
        self.watcher = FolderWatcher(self)      # Settings > Watch a folder
        self.watcher.found.connect(self._on_watched)
        self.links = LinkFetcher(self)          # audio from video links
        self.links.progress.connect(self._on_link_progress)
        self.links.finished.connect(self._on_link_done)
        self._make_video: dict = {}             # recording -> its video's picture, to subtitle when done
        self._burning: list = []
        self.jobs = None
        self.running = None            # Item being transcribed
        self.loading = False
        self.downloading = False
        self.completed = False
        self.t0 = self.file_t0 = 0.0
        self.last_out_dir = None
        self.paused = None             # item whose progress was saved by the last Stop
        self.custom_names = {}         # media Path -> the user's own transcript name (shared with the worker)
        self.shown = None              # (media, outputs) of the finished transcript on show
        self._ran_with = None          # the output settings of the last run
        self._find_from_search = False
        self._earlier: set = set()     # files that were finished before this run
        self.redo = set()              # media to transcribe again although done ("Transcribe again")
        self.file_lang = ""            # language of the file being transcribed
        self.file_engines = {}         # media Path -> "local" or an online service (shared with the worker)
        self.engine_key = ""           # what is transcribing now: "" = this computer, else online:<service>/<model>
        self._online_failed = None     # an online service that stopped the run, to offer this computer
        self._status_idle = ""

        self._build()
        self._build_menus()
        self._build_shortcuts()
        self.runner.event.connect(self.on_event)
        self.runner.finished.connect(self.on_finished)
        self.model.edited.connect(self._sync_queue)
        for sig in (self.model.rowsInserted, self.model.modelReset, self.model.dataChanged):
            sig.connect(lambda *_: self._refresh_counts())
        theme.changed.connect(self._on_theme)
        for field in self.findChildren(QLineEdit):            # for screen readers
            if not field.accessibleName():
                field.setAccessibleName(field.placeholderText())
        self.review.slider.setAccessibleName(tr("Position in the recording"))

        self.settings_panel.load(cfg)
        self.background.refresh()
        self.model.default_engine = cfg.online
        self.updater = Updater(self, self.update_bar, self._unfinished)
        self.updater.checked.connect(self.settings_panel.say_update)
        self._recovered.connect(self._on_recovered)
        for ms in (1500, 12000):                         # and again: the last moments before a crash look unfinished
            QTimer.singleShot(ms, self, self._recover_recordings)
        self.transcript.set_view(cfg.font_size, cfg.show_times)
        self.times_btn.setChecked(cfg.show_times)
        self._update_summary()
        self._on_theme()
        if initial_paths:
            self.add_paths(initial_paths)
        self._refresh_counts()
        self._refresh_watch()
        self._idle_status()
        self._update_save_button()
        self.refresh_history()

    # ================================================================ layout == #
    def _card(self):
        card = QFrame()
        card.setObjectName("Card")
        return card

    def _build(self):
        central = QWidget()
        central.setObjectName("Root")
        self.setCentralWidget(central)
        across = QHBoxLayout(central)
        across.setContentsMargins(6, 0, 18, 0)
        across.setSpacing(8)
        across.addWidget(self._build_rail())
        root = QVBoxLayout()
        root.setContentsMargins(0, 14, 0, 16)
        root.setSpacing(12)
        across.addLayout(root, 1)

        # the work: queue | transcript, with a draggable gap between them
        self.split = Splitter()
        self.queue_card = self._build_queue_card()
        self.split.addWidget(self.queue_card)
        self.split.addWidget(self._build_transcript_card())
        self.split.setStretchFactor(0, 2)
        self.split.setStretchFactor(1, 3)
        self.split.reset_requested.connect(lambda: self._set_split(DEFAULT_SPLIT))
        self.split.splitterMoved.connect(lambda *_: self._remember_split())

        self.home = HomePage()
        self.home.add_files.connect(self.add_files)
        self.home.add_folder.connect(self.add_folder)
        self.home.record.connect(self.record)
        self.home.add_link.connect(lambda: self.add_link())
        self.home.open_entry.connect(self._open_recent)

        self.settings_panel = SettingsPanel(self.cfg)
        self.settings_panel.report_problem.connect(lambda: self.report_problem())
        self.settings_panel.restart_requested.connect(self.restart)
        self.settings_panel.changed.connect(self._on_settings_changed)
        self.settings_panel.theme_changed.connect(self._on_theme_choice)
        self.settings_panel.accent_changed.connect(self._on_accent_choice)
        self.settings_panel.view_changed.connect(self._on_view_changed)
        self.settings_panel.manage_models.connect(self.open_models)
        self.settings_panel.show_shortcuts.connect(self.show_shortcuts)
        self.settings_panel.check_updates.connect(lambda: self.updater.check(force=True))

        self.stage = QStackedWidget()
        for w in (self.home, self.split, self.settings_panel):
            self.stage.addWidget(w)
        self.in_settings = False
        self.stage_fade = PageFade(self.stage)
        root.addWidget(self.stage, 1)

        self.background = Background(self)
        self.background.changed.connect(lambda: self.settings_panel.beside.show_state(self.background))
        self.settings_panel.beside.attach(self.background)

        self.update_bar = UpdateBar(self)
        root.addWidget(self.update_bar)
        root.addWidget(self._build_footer())
        self.show_page(0)

        self.drop_overlay = DropOverlay(central)
        self.toast = Toast(central)
        self.toast.avoid = [self.foot, self.update_bar, self.record_panel, self.review.player_bar]

    def _build_rail(self):
        """The bar on the left: the places in the app, Record, and Settings at the bottom."""
        rail = QWidget()
        rail.setFixedWidth(80)
        col = QVBoxLayout(rail)
        col.setContentsMargins(2, 16, 2, 14)
        col.setSpacing(4)
        logo = QLabel()
        logo.setPixmap(icons.app_icon().pixmap(QSize(34, 34)))
        logo.setToolTip(APP_NAME)
        col.addWidget(logo, 0, Qt.AlignHCenter)
        col.addSpacing(12)
        self.queue_tab = NavButton(tr("Transcribe"), "wave", tr("Files to transcribe"))
        self.queue_tab.clicked.connect(lambda: self._go(0))
        self.history_tab = NavButton(tr("Library"), "library",
                                     tr("Every file you transcribed: search them, inside too  (Ctrl+H)"))
        self.history_tab.clicked.connect(lambda: self._go(1))
        self.ask_tab = NavButton(tr("Ask"), "chat", tr("Ask a question to all your recordings at once"))
        self.ask_tab.clicked.connect(self._go_ask)
        self.record_btn = NavButton(tr("Record"), "mic", tr("Record a lecture, a meeting or a call  (Ctrl+Shift+R)"),
                                    color="record")
        self.record_btn.clicked.connect(self.record)
        self.settings_btn = NavButton(tr("Settings"), "gear", tr("Settings  (Ctrl+,)"))
        self.settings_btn.clicked.connect(self._go_settings)
        for b in (self.queue_tab, self.history_tab, self.ask_tab):
            col.addWidget(b)
        col.addStretch()
        col.addWidget(self.record_btn)
        col.addWidget(self.settings_btn)
        return rail

    # -- which page is on show ------------------------------------------------------ #
    def _go(self, page: int):
        """The bar on the left: the queue (0) or the Library (1)."""
        self.close_settings()
        elsewhere = self.reviewing and self.shown and not any(it.path == self.shown[0] for it in self.model.items)
        if self.body.currentWidget() is self.library or (page == 0 and elsewhere):
            if not self.show_live():
                self._arrange()                         # unsaved corrections: stayed where it was
                return
        self.show_page(page)

    def _go_ask(self):
        self.close_settings()
        self.open_library()
        self._arrange()

    def _go_settings(self):
        self.open_settings()
        self._arrange()                                 # a second click must not leave the button unlit

    def _open_recent(self, entry):
        """A transcript chosen on the start page: open it where it belongs, in the Library."""
        self.show_page(1)
        for row in range(self.history.model.rowCount()):
            e = self.history.model.entry_at(row)
            if e and e.id == entry.id:
                self.history.view.setCurrentIndex(self.history.model.index(row))
                return
        self.show_transcript_of(entry.media_path, entry.outputs)      # a search or a folder hides it

    def _nothing_yet(self) -> bool:
        """Nothing queued, transcribed, open or being recorded: the start page is of more use."""
        return (self.pages.currentIndex() == 0 and not self.model.items and not self.transcript._entries
                and self.body.currentWidget() is self.transcript and not self.recording.active
                and self.record_panel.isHidden() and not self.runner.is_running())

    def _arrange(self):
        """Put the right page on the stage, and only the tools that make sense there."""
        if not hasattr(self, "stage"):
            return                                      # still building
        asking = self.body.currentWidget() is self.library
        page = (self.settings_panel if self.in_settings else self.home if self._nothing_yet() else self.split)
        if self.stage.currentWidget() is not page:
            self.stage_fade.cover()
            self.stage.setCurrentWidget(page)
            if page is not self.split:
                page.setFocus()                         # not whatever field happens to come first
        library = self.pages.currentIndex() == 1
        running = self.runner.is_running()
        # a recording with nothing queued: the text being said is all there is to see
        only_text = (not asking and not library and not self.model.items and not running
                     and (self.recording.active or not self.record_panel.isHidden()))
        if self.queue_card.isHidden() != (asking or only_text):
            self.queue_card.setVisible(not (asking or only_text))      # asking takes the whole width
        self.settings_btn.setChecked(self.in_settings)
        self.ask_tab.setChecked(asking and not self.in_settings)
        self.history_tab.setChecked(library and not asking and not self.in_settings)
        self.queue_tab.setChecked(not library and not asking and not self.in_settings)
        self.queue_tab.set_dot(running)
        text = self.reviewing or any(e[0] == "seg" for e in self.transcript._entries)
        for w in self._head_tools:
            w.setVisible(text and not asking and (w is not self.times_btn or not self.reviewing
                                                  or self.review.tab == "transcript"))
        self.transcript.set_choosing(library and not running)
        if self.body.currentWidget() is self.transcript:
            self.view_title.setText(tr("Transcript") if library and not self.transcript._entries
                                    else tr("Live transcript"))
            self.file_label.setVisible(not library or bool(self.transcript._entries))
        # the footer: progress while there is some, else the choices for the next files
        links_busy = self.links.busy and not running
        busy = running or links_busy or self.bar.value() > 0 and not self.completed
        self.bar.setVisible(busy)
        self.stats_label.setVisible(busy)
        for w in self._choices:
            w.setVisible(not running)
        self.run_btn.setEnabled(running and self.run_btn.text() != tr("Stopping…") or
                                not running and bool(self.model.items))
        self.foot.setVisible(running or links_busy or not (self.in_settings or asking or library or only_text))

    def _build_queue_card(self):
        card = self._card()
        card.setMinimumWidth(320)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(18, 14, 12, 8)
        head.setSpacing(6)
        self.page_title = label("", "heading")
        head.addWidget(self.page_title)
        head.addStretch()
        self.history_search = QLineEdit()
        self.history_search.setPlaceholderText(tr("Search, or #tag"))
        self.history_search.setToolTip(tr("Search names and what was said in every transcript, or #tags"))
        self.history_search.setClearButtonEnabled(True)
        self.history_search.setMinimumWidth(170)
        head.addWidget(self.history_search, 100)
        self.history_more = IconButton("", "more", variant="ghost", tooltip=tr("More actions"), color="text2", size=18)
        head.addWidget(self.history_more)
        self.add_btn = IconButton(tr("Add files"), "plus", variant="primary", color="on_accent", size=16,
                                  tooltip=tr("Add files  (Ctrl+O)"))
        self.add_btn.setProperty("split", "left")
        self.add_btn.clicked.connect(self.add_files)
        self.add_more = IconButton("", "chevron-down", variant="primary", color="on_accent", size=14,
                                   tooltip=tr("More ways to add"))
        self.add_more.setProperty("split", "right")
        self.add_more.clicked.connect(self._show_add_menu)
        split = QHBoxLayout()
        split.setSpacing(1)
        split.addWidget(self.add_btn)
        split.addWidget(self.add_more)
        head.addLayout(split)
        self.more_btn = IconButton("", "more", variant="ghost", tooltip=tr("More actions"), color="text2", size=18)
        self.more_btn.clicked.connect(self._show_more_menu)
        head.addWidget(self.more_btn)

        self.queue = QueueView()
        self.queue.setModel(self.model)
        self.queue.contextRequested.connect(self._show_item_menu)
        self.queue.listenRequested.connect(self._listen_queue_row)
        self.queue.deleteRequested.connect(self.remove_selected)
        self.queue.doubleClicked.connect(lambda idx: self.open_transcript(self.model.items[idx.row()]))
        self.queue.selectionModel().selectionChanged.connect(lambda *_: self._on_queue_selection())
        self._reopens(self.queue, self._on_queue_selection)
        col.addWidget(self.queue, 1)

        self.queue_hint = label("", "caption")
        self.queue_hint.setAlignment(Qt.AlignCenter)
        self.queue_hint.setWordWrap(True)
        self.queue_hint.setContentsMargins(12, 4, 12, 12)
        col.addWidget(self.queue_hint)

        # The queue and history pages share the card.
        queue_page = QWidget()
        queue_page.setLayout(col)
        self.history = HistoryPanel()
        self.history.requeue.connect(self._requeue)
        self.history.ask_library.connect(self.open_library)
        self.history.message.connect(lambda text, kind: self.toast.show_message(text, kind))
        self.history.renamed.connect(self._on_outputs_renamed)
        self.history.removed.connect(self._on_history_removed)
        self.history.view.selectionModel().selectionChanged.connect(lambda *_: self._on_history_selection())
        self._reopens(self.history.view, self._on_history_selection)
        self.history.view.listenRequested.connect(self._listen_history_row)
        self._search_soon = QTimer(self, singleShot=True, interval=250)        # don't search on every key
        self._search_soon.timeout.connect(lambda: self.history.model.set_query(self.history_search.text()))
        self.history_search.textChanged.connect(lambda *_: self._search_soon.start())
        self.history_more.clicked.connect(self._show_history_menu)
        self.pages = QStackedWidget()
        self.pages.addWidget(queue_page)
        self.pages.addWidget(self.history)
        card_col = QVBoxLayout(card)
        card_col.setContentsMargins(0, 0, 0, 0)
        card_col.setSpacing(0)
        card_col.addLayout(head)
        card_col.addWidget(self.pages, 1)
        return card

    def _build_transcript_card(self):
        card = self._card()
        card.setMinimumWidth(460)
        col = QVBoxLayout(card)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(18, 14, 12, 4)
        head.addStrut(38)                             # as tall with its buttons as without
        head.setSpacing(4)
        self.live_btn = IconButton(tr("Back to live"), "arrow-left", variant="link", color="accent", size=14,
                                   tooltip=tr("Go back  (Esc)"))
        self.live_btn.clicked.connect(self._leave_view)
        self.live_btn.hide()
        head.addWidget(self.live_btn)
        self.view_title = ElidedLabel(tr("Live transcript"), "heading")
        head.addWidget(self.view_title)
        self.file_label = ElidedLabel("", "muted")
        self.file_label.setMinimumWidth(10)
        keep = self.file_label.sizePolicy()
        keep.setRetainSizeWhenHidden(True)               # the title stays beside the arrow, the tools at the right
        self.file_label.setSizePolicy(keep)
        self.file_label.setContentsMargins(6, 0, 0, 0)
        head.addWidget(self.file_label, 1)
        self.find_btn = IconButton("", "search", variant="ghost", tooltip=tr("Find in the transcript  (Ctrl+F)"),
                                   color="text2", size=17)
        self.find_btn.clicked.connect(self.toggle_find)
        head.addWidget(self.find_btn)
        self.times_btn = IconButton("", "clock", variant="toggle", tooltip=tr("Show timestamps"),
                                    color="text2", size=17)
        self.times_btn.setCheckable(True)
        self.times_btn.toggled.connect(self._on_times_toggled)
        head.addWidget(self.times_btn)
        self.copy_btn = IconButton("", "copy", variant="ghost", tooltip=tr("Copy the transcript"),
                                   color="text2", size=16)
        self.copy_btn.clicked.connect(self.copy_transcript)
        head.addWidget(self.copy_btn)
        self.export_btn = IconButton(tr("Export"), "download", variant="ghost", color="text2", size=16,
                                     tooltip=tr("Save as another format: Word, subtitles, a web page, a video…  (Ctrl+E)"))
        self.export_btn.clicked.connect(self.export_transcript)
        self.export_btn.hide()
        head.addWidget(self.export_btn)
        col.addLayout(head)
        self._head_tools = [self.find_btn, self.times_btn, self.copy_btn]
        self.transcript = TranscriptView()
        self.transcript.filled.connect(self._arrange)
        self.transcript.zoomed.connect(self._on_zoomed)
        self.review = ReviewView()             # a finished transcript, with its recording
        self.review.saved.connect(self._on_edits_saved)
        self.review.requeue.connect(lambda media: self._requeue([media]))
        self.review.rate_changed.connect(self._on_rate_changed)
        self.review.zoom.connect(self.transcript.zoom)
        self.review.cfg = self.cfg
        self.helper = Helper(self.cfg, self)
        self.helper.result.connect(self._on_assistant_result)
        self.helper.status.connect(self._on_helper_status)
        self.helper.failed.connect(lambda m, d: self.problem(m, d, settings=any(w in m for w in ("Settings", tr("Settings")))))
        self.review.report.connect(self.report_problem)
        self.review.problem.connect(lambda m, d: self.problem(m, d, settings=any(w in m for w in ("Settings", tr("Settings")))))
        self.review.open_settings.connect(lambda: self.open_settings("assistant"))
        self.review.tab_changed.connect(self._on_review_tab)
        self.review.replace_requested.connect(self.open_replace)
        self.review.toast.connect(lambda text: self.toast.show_message(text))
        self.review.unsure_changed.connect(self._on_unsure_changed)
        self.review.set_show_unsure(self.cfg.highlight_unsure)
        self.review.player.playing_changed.connect(self._on_review_playing)
        self.transcript.line_clicked.connect(self._on_live_line_clicked)
        self.body = QStackedWidget()
        self.body.addWidget(self.transcript)
        self.body.addWidget(self.review)
        self.library = LibraryPage()
        self.library.moment.connect(self._open_moment)
        self.library.open_settings.connect(lambda: self.open_settings("assistant"))
        self.library.report.connect(self.report_problem)
        self.body.addWidget(self.library)
        self.body.currentChanged.connect(lambda *_: self._arrange())
        self._from_library = False                     # the transcript on show was opened from an answer
        col.addWidget(self.body, 1)
        self.online_panel = OnlinePanel()
        self.online_panel.advanced.connect(self._on_online_advanced)
        self.online_panel.hide()
        col.addWidget(self.online_panel)
        self.recording = RecordSession(self)
        self.recording.started.connect(self._on_record_started)
        self.recording.failed.connect(self._on_record_failed)
        self.recording.text_event.connect(self._on_live_text)
        self.recording.saved.connect(self._on_record_saved)
        self.recording.unsaved.connect(self._on_record_unsaved)
        self.recording.no_file.connect(self._on_no_record_file)
        self.record_panel = RecordPanel(self.recording)
        self.record_panel.stop_clicked.connect(self.stop_recording)
        self.captions = Captions(self.cfg, self)
        self.record_panel.captions_clicked.connect(self.toggle_captions)
        self.record_panel.hide()
        col.addWidget(self.record_panel)
        col.addWidget(self._build_find_bar())
        return card

    def _build_find_bar(self):
        bar = QFrame()
        bar.setObjectName("FindBar")
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(14, 8, 10, 10)
        outer.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        outer.addLayout(row)
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText(tr("Find in the transcript"))
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.textChanged.connect(lambda: self._find())
        self.find_edit.returnPressed.connect(lambda: self._find(next_match=True))
        row.addWidget(self.find_edit, 1)
        self.find_count = label("", "caption")
        self.find_count.setMinimumWidth(64)
        self.find_count.setAlignment(Qt.AlignCenter)
        row.addWidget(self.find_count)
        for icon, tip, back in (("chevron-up", tr("Previous  (Shift+F3)"), True), ("chevron-down", tr("Next  (F3)"), False)):
            b = IconButton("", icon, variant="ghost", tooltip=tip, color="text2", size=16)
            b.clicked.connect(lambda _=False, bk=back: self._find(next_match=True, backwards=bk))
            row.addWidget(b)
        close = IconButton("", "close", variant="ghost", tooltip=tr("Close  (Esc)"), color="text2", size=15)
        close.clicked.connect(self.close_find)
        row.addWidget(close)
        self.replace_row = QWidget()
        rrow = QHBoxLayout(self.replace_row)
        rrow.setContentsMargins(0, 0, 0, 0)
        rrow.setSpacing(6)
        self.replace_edit = QLineEdit()
        self.replace_edit.setPlaceholderText(tr("Replace with"))
        self.replace_edit.setClearButtonEnabled(True)
        self.replace_edit.returnPressed.connect(self._replace_one)
        rrow.addWidget(self.replace_edit, 1)
        one = IconButton(tr("Replace"), variant="ghost", color="text", tooltip=tr("Replace this one and go to the next"))
        one.clicked.connect(self._replace_one)
        every = IconButton(tr("Replace all"), variant="ghost", color="text", tooltip=tr("Replace every match"))
        every.clicked.connect(self._replace_all)
        rrow.addWidget(one)
        rrow.addWidget(every)
        self.replace_row.hide()
        outer.addWidget(self.replace_row)
        self.find_bar = bar
        bar.hide()
        return bar

    def _build_footer(self):
        foot = self.foot = QFrame()
        foot.setObjectName("Footer")
        foot.setFixedHeight(72)
        row = QHBoxLayout(foot)
        row.setContentsMargins(20, 0, 14, 0)
        row.setSpacing(4)

        info = QVBoxLayout()
        info.setSpacing(8)
        info.addStretch()
        line = QHBoxLayout()
        self.status_label = ElidedLabel("", "status", elide=Qt.ElideRight)
        self.stats_label = label("", "muted")
        line.addWidget(self.status_label, 1)
        line.addWidget(self.stats_label)
        info.addLayout(line)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        info.addWidget(self.bar)
        info.addStretch()
        row.addLayout(info, 1)
        row.addSpacing(8)

        self.quality_choice = QuickChoice("target", tr("Quality"), self._fill_quality)
        self.language_choice = QuickChoice("globe", tr("Spoken language"), self._fill_languages)
        self.format_choice = QuickChoice("file-audio", tr("Save as"), self._fill_formats)
        self.folder_btn = QuickChoice("folder", tr("Save to"), self._fill_folders)
        self.folder_btn.setMaximumWidth(190)
        self._choices = [self.quality_choice, self.language_choice, self.format_choice, self.folder_btn]
        for w in self._choices:
            row.addWidget(w)
        row.addSpacing(8)
        self.run_btn = IconButton(tr("Start"), "play", variant="primary", color="on_accent", size=16,
                                  tooltip=tr("Start  (Ctrl+Enter)"))
        self.run_btn.setMinimumSize(132, 44)
        self.run_btn.clicked.connect(self.on_run_clicked)
        row.addWidget(self.run_btn)
        return foot

    # -- the settings used most, beside Start ------------------------------------------ #
    def _fill_quality(self, menu):
        panel = self.settings_panel
        if self.cfg.online:
            menu.add(tr("Transcribed online with {name}").format(name=online.name_of(self.cfg.online)),
                     lambda: self.open_settings("transcription"), "globe")
            menu.addSeparator()
        for key in core.PRESETS:
            act = menu.add(f"{tr(core.PRESET_LABELS[key])}  ·  {PRESET_HINT[key]}",
                           lambda k=key: panel.preset.set_value(k, emit=True))
            act.setCheckable(True)
            act.setChecked(self.cfg.preset == key and not self.cfg.online)
        menu.addSeparator()
        menu.add(tr("More choices…"), lambda: self.open_settings("transcription"), "gear")

    def _fill_languages(self, menu):
        box = self.settings_panel.language
        names = [i for i in range(TOP_LANGUAGES)]
        if box.currentIndex() >= TOP_LANGUAGES:
            names.append(box.currentIndex())
        for i in names:
            act = menu.add(box.itemText(i), lambda at=i: box.setCurrentIndex(at))
            act.setCheckable(True)
            act.setChecked(i == box.currentIndex())
        menu.addSeparator()
        menu.add(tr("All languages…"), lambda: self.open_settings("transcription"), "globe")

    def _fill_formats(self, menu):
        chips = self.settings_panel.formats
        for key, text, about in core.FORMATS:
            act = menu.add(FORMAT_SHORT.get(key, tr(text)), lambda k=key: chips._buttons[k].click())
            act.setToolTip(tr(about))
            act.setCheckable(True)
            act.setChecked(key in self.cfg.formats)

    def _build_menus(self):
        self.add_menu = Menu(self)
        self.add_menu.add(tr("Files…"), self.add_files, "file-audio", tr("Ctrl+O"))
        self.add_menu.add(tr("Folder…"), self.add_folder, "folder", tr("Ctrl+Shift+O"))
        self.add_menu.add(tr("Folder with subfolders…"), self.add_folder_recursive, "folder-tree", tr("Ctrl+Shift+S"))
        self.add_menu.addSeparator()
        self.add_menu.add(tr("Record…"), self.record, "mic", tr("Ctrl+Shift+R"))
        self.add_menu.add(tr("Video link…"), self.add_link, "link", tr("Ctrl+L"))
        self.add_menu.addSeparator()
        self.add_menu.add(tr("Convert a transcript or subtitle file…"), self.convert_file, "restart")

        self.more_menu = Menu(self)
        self.more_menu.add(tr("Select all"), self.queue.selectAll, "check", tr("Ctrl+A"))
        self.act_remove = self.more_menu.add(tr("Remove selected"), self.remove_selected, "trash", tr("Del"))
        self.act_clear = self.more_menu.add(tr("Clear finished"), self.clear_finished, "check")
        self.more_menu.add(tr("Clear all"), self.clear_all, "close")

        self.item_menu = Menu(self)
        self.act_next = self.item_menu.add(tr("Run next"), lambda: self._move("top"), "to-top")
        self.act_up = self.item_menu.add(tr("Move up"), lambda: self._move("up"), "arrow-up", tr("Ctrl+Up"))
        self.act_down = self.item_menu.add(tr("Move down"), lambda: self._move("down"), "arrow-down", tr("Ctrl+Down"))
        self.act_last = self.item_menu.add(tr("Run last"), lambda: self._move("bottom"), "to-bottom")
        self.item_menu.addSeparator()
        self.act_open = self.item_menu.add(tr("Open transcript"), lambda: self.open_transcript(), "external")
        self.act_rename = self.item_menu.add(tr("Rename output…"), lambda: self.rename_selected(), "text-size")
        self.act_again = self.item_menu.add(tr("Try again"), self.try_again, "restart")
        self.act_restart = self.item_menu.add(tr("Restart from the beginning"), self.restart_selected, "restart")
        self.act_report = self.item_menu.add(tr("Report this problem…"), self._report_selected, "bug")
        self.engine_menu = Menu(self)
        self.engine_menu.setTitle(tr("Transcribe with"))
        self.engine_acts = {}
        for key, text in [("", tr("As in Settings")), ("local", tr("This computer"))] + [
                (k, f"{tr('Online')} · {v[0]}") for k, v in online.SERVICES.items()]:
            act = self.engine_menu.add(text, lambda k=key: self.set_engine(self.queue.selected_items(), k))
            act.setCheckable(True)
            self.engine_acts[key] = act
        self.act_engine = self.item_menu.addMenu(self.engine_menu)
        self.item_menu.set_icon(self.act_engine, "globe")
        self.item_menu.add(here(tr("Show in folder"), tr("Show in Finder")), self.show_in_folder, "folder")
        self.item_menu.add(tr("Remove"), self.remove_selected, "trash", tr("Del"))

    def show_shortcuts(self):
        from .shortcuts import ShortcutsDialog
        ShortcutsDialog(self).exec()

    def _build_shortcuts(self):
        wanted = {
            "F1": self.show_shortcuts, "Ctrl+V": self.paste, "Ctrl+O": self.add_files, "Ctrl+Shift+O": self.add_folder,
            "Ctrl+Shift+S": self.add_folder_recursive, "Ctrl+L": self.add_link, "Ctrl+Shift+R": self.record,
            "Ctrl+M": self.mark, "Ctrl+,": self.toggle_settings, "Ctrl+Return": self._run_by_key,
            "Ctrl+Enter": self._run_by_key, "Ctrl+Up": lambda: self._move("up"),
            "Ctrl+Down": lambda: self._move("down"), "Escape": self._escape, "Ctrl+F": self.open_find,
            "Ctrl+R": self.open_replace, "Ctrl+E": self.export_transcript,
            "F3": lambda: self._find(next_match=True),
            "Shift+F3": lambda: self._find(next_match=True, backwards=True),
            "Ctrl+=": lambda: self.transcript.zoom(1), "Ctrl++": lambda: self.transcript.zoom(1),
            "Ctrl+-": lambda: self.transcript.zoom(-1), "Ctrl+0": lambda: self.transcript.zoom(0),
            "Ctrl+H": lambda: self._go(0 if self.history_tab.isChecked() else 1)}
        if MAC:
            from .menubar import MenuBar
            self.menu_bar = MenuBar(self, wanted)              # takes the ones it shows
        for shortcut, fn in wanted.items():
            QShortcut(QKeySequence(keys(shortcut)), self, activated=fn)

    def mark(self):
        """Flags this moment: of the recording being made, or of the transcript being played."""
        if self.recording.recorder is not None:
            self.record_panel.mark()
        elif self.reviewing:
            self.review.mark_moment()

    # ============================================================== theming == #
    def _on_theme(self):
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)
        self._refresh_folder_icons()
        self.update()

    def _refresh_folder_icons(self):
        self.queue.viewport().update()

    def _on_theme_choice(self, mode: str):
        self.cfg.theme = mode
        theme.set_mode(mode)
        self.cfg.save()

    def _on_accent_choice(self, value: str):
        self.cfg.accent = value
        theme.set_accent(value)
        self.cfg.save()

    def _set_split(self, share):
        self.split.set_share(share)
        self._remember_split()

    def _restore_split(self):
        """Behind the start page the splitter has no size of its own yet: give it the stage's."""
        self.split.resize(self.stage.size())
        self.split.set_share(self.cfg.split or DEFAULT_SPLIT)

    def _remember_split(self):
        if self.split.isVisible() and not self.queue_card.isHidden():
            self.cfg.split = round(self.split.share(), 4)

    def showEvent(self, e):
        super().showEvent(e)
        if not getattr(self, "_split_restored", False):          # sizes are only known once shown
            self._split_restored = True
            self._restore_split()
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)
        (self.home if self.stage.currentWidget() is self.home else self.queue).setFocus()

    # ============================================================== settings == #
    def toggle_settings(self):
        self.close_settings() if self.in_settings else self.open_settings()

    def open_settings(self, section: str = ""):
        if section:
            self.settings_panel.show_section(section)
        self.in_settings = True
        self._arrange()

    def close_settings(self):
        if not self.in_settings:
            return
        self.in_settings = False
        self._arrange()
        self.cfg.save()

    def _on_settings_changed(self):
        self._sync_engine_default()
        self.background.refresh()
        self._refresh_watch()
        self._attach_resume()
        self._update_summary()
        self._update_save_button()
        self.cfg.save()

    def _update_summary(self):
        c = self.cfg
        quality, language, formats = self.settings_panel.summary_parts
        self.quality_choice.show_value(quality)
        self.quality_choice.set_icon_name("globe" if c.online else "target")
        self.language_choice.show_value(language)
        self.format_choice.show_value(formats)
        self.home.note.setText(
            tr("{name} transcribes your files: they are uploaded, nothing is downloaded.").format(
                name=online.name_of(c.online)) if c.online else
            tr("Everything happens on this computer. Your recordings are never uploaded.") +
            ("" if c.model_here else "\n" + tr(
                "The first run downloads the {model_label} model ({human_mb}) once.").format(
                model_label=core.model_label(c.run_model), human_mb=human_mb(core.model_size_mb(c.run_model)))))
        model = c.run_model
        if c.online:
            self.transcript.empty_hint = tr("Add files, then press Start online. {name} transcribes them: nothing "
                                            "is downloaded.").format(name=online.name_of(c.online))
        elif c.model_here:
            self.transcript.empty_hint = tr("Add files, then press Start")
        else:
            self.transcript.empty_hint = tr("Add files, then press Start. The first run downloads the {model_label} model ({human_mb}) once.").format(model_label = core.model_label(model), human_mb = human_mb(core.model_size_mb(model)))
        self.transcript.viewport().update()

    # -- transcript view ------------------------------------------------------- #
    def _on_view_changed(self):
        self.transcript.set_view(self.cfg.font_size, self.cfg.show_times)
        self.review.set_view(self.cfg.font_size, self.cfg.show_times)
        self.cfg.save()

    def _on_zoomed(self, px):
        self.cfg.font_size = px
        self.settings_panel.set_text_size(px)
        self.review.set_view(px, self.cfg.show_times)
        self.cfg.save()

    def _on_times_toggled(self, on):
        self.cfg.show_times = on
        self.times_btn.setToolTip(tr("Hide timestamps") if on else tr("Show timestamps"))
        self.transcript.set_view(self.cfg.font_size, on)
        self.review.set_view(self.cfg.font_size, on)
        self.cfg.save()

    def toggle_find(self):
        self.open_find() if self.find_bar.isHidden() else self.close_find()

    def open_find(self):
        if self.in_settings:
            self.settings_panel.search.setFocus()
            self.settings_panel.search.selectAll()
            return
        if self.body.currentWidget() is self.library or self.stage.currentWidget() is self.home:
            return
        self._find_from_search = False
        self.find_bar.show()
        self.find_edit.setFocus()
        self.find_edit.selectAll()
        if self.find_edit.text():
            self._find()

    def open_replace(self):
        """Find and replace, in a finished transcript."""
        if not self.reviewing:
            return
        self.review.show_tab("transcript")
        self.replace_row.show()
        self.open_find()

    def _replace_one(self):
        if self.reviewing and self.find_edit.text():
            if not self.review.replace_one(self.find_edit.text(), self.replace_edit.text()):
                self.toast.show_message(tr("No more matches"))
            self._find()

    def _replace_all(self):
        if self.reviewing and self.find_edit.text():
            n = self.review.replace_all(self.find_edit.text(), self.replace_edit.text())
            self.toast.show_message(tr("Replaced {n} time{value}  ·  Ctrl+Z to undo").format(n=n, value='s' if n != 1 else '') if n
                                    else tr("No matches"), "ok" if n else "info")
            self._find()

    # -- export and convert ------------------------------------------------------------- #
    def export_transcript(self):
        if not self.reviewing:
            return
        self._export(self.review.export_source(), converting=False)

    def convert_file(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Convert a transcript or subtitle file"), "",
                                              tr("Transcripts and subtitles ({OPENABLE})").format(OPENABLE=exports.OPENABLE))
        if not path:
            return
        found = exports.read(Path(path))
        if found is None or not found.segments:
            self.problem(tr("“{name}” couldn't be read as a transcript or subtitles.").format(name=Path(path).name), path)
            return
        meta = dict(found.meta, file=Path(path).name, _from=path)
        self._export(Source(found.segments, found.words or None, found.speakers or None, meta, None,
                            Path(path).name), converting=True)

    def _export(self, source, converting):
        d = ExportDialog(source, self, converting, self.cfg.last_export, (self.cfg.mark_pauses, self.cfg.pause_length))
        d.problem.connect(self.problem)
        d.exec()
        self.cfg.last_export = d.chosen
        self.cfg.mark_pauses, self.cfg.pause_length = d.pauses.choice
        self.cfg.save()

    # -- a video's own subtitles, and subtitled videos ------------------------------------ #
    def _from_subtitles(self, media: Path, subs: Path, picture=None) -> bool:
        """Make the transcript from the subtitles a video came with, without transcribing."""
        found = exports.read(subs)
        if found is None or not found.segments:
            return False
        settings = self.cfg.to_core()
        lang = next((p for p in subs.suffixes[:-1] if 2 <= len(p) <= 6), "").lstrip(".").split("-")[0]
        meta = {"file": media.name, "language": lang if lang in core.LANGUAGE_NAMES else (self.cfg.language or ""),
                "source": tr("the video's own subtitles")}
        stem = core.output_stem(media, settings.name_pattern, model="subtitles")
        outs = [core.output_path(media, settings.out_dir, f, stem) for f in settings.formats]
        try:
            for o in outs:
                o.parent.mkdir(parents=True, exist_ok=True)
                o.touch()
            written = core.save_transcript(outs, found.segments, None, meta)
        except OSError as exc:
            self.problem(tr("Couldn't save the transcript from the video's subtitles: {exc}").format(exc=exc), traceback.format_exc())
            return True
        core.write_review(media, found.segments, None, None, meta, written)
        subs.unlink(missing_ok=True)
        self.add_paths([media])
        it = self.model.find(media)
        if it is not None:
            it.status, it.pct, it.outputs, it.note = DONE, 100.0, list(written), ""
            self._record_history(it, written)
            self.transcript.playable.add(media)
            self.model.touch(it)
        self.toast.show_message(tr("Used the video's own subtitles for “{stem}”").format(stem=media.stem), "ok")
        if picture:
            self._burn(media, Path(picture), found.segments, None, None, meta)
        return True

    def _burn(self, media: Path, picture: Path, segments, words, speakers, meta):
        """Make “… (subtitled).mp4” in the background."""
        from .export_dialog import _Worker
        stem = media.stem
        out = media.with_name(f"{stem} (subtitled).mp4")
        cues = video.subtitle_cues(segments, words, speakers, core.speaker_names(meta))
        worker = _Worker(self)
        self._burning.append(worker)

        def progress(frac):
            if not self.runner.is_running():
                self.status_label.setText(tr("Making “{name}”  ·  {value:.0f}%").format(name=out.name, value=frac * 100))

        def done(path, error, details):
            self._burning.remove(worker)
            if path:
                picture.unlink(missing_ok=True)
                self.toast.show_message(tr("Saved “{name}”").format(name=out.name), "ok", 4000)
            elif error:
                self.problem(error, details)
            if not self.runner.is_running():
                self._idle_status()
        worker.progress.connect(progress)
        worker.finished.connect(done)
        worker.run(lambda prog, cancel: video.burn(picture, cues, out, prog, cancel, audio=media))

    def restart(self):
        """Close and open again (to switch the app's language)."""
        if not self.close():
            return
        self.start_again()
        QGuiApplication.quit()

    @staticmethod
    def start_again():
        from PySide6.QtCore import QProcess
        frozen = getattr(sys, "frozen", False)
        args = [] if frozen else ["-c", "from transcriptor.gui.app import main; raise SystemExit(main())"]
        QProcess.startDetached(sys.executable, args)

    def _unfinished(self) -> bool:
        """Is something going on that restarting would interrupt?"""
        return bool(self.runner.is_running() or self.recording.active or self.recording.saving or self.links.busy
                    or self.helper.job or self._burning or self.review.dirty
                    or any(t.name == "transcriptor-job" for t in threading.enumerate()))

    def _on_unsure_changed(self, on: bool):
        self.cfg.highlight_unsure = on
        self.cfg.save()

    def close_find(self):
        self._find_from_search = False
        if self.find_bar.isAncestorOf(self.focusWidget()):
            (self.review.table if self.reviewing else self.transcript).setFocus()
        self.replace_row.hide()
        self.find_bar.hide()
        self.find_count.setText("")
        self.transcript.clear_find()
        self.review.clear_find()

    def _find(self, next_match=False, backwards=False):
        if self.find_bar.isHidden():
            self.open_find()
            return
        query = self.find_edit.text()
        if self.reviewing:
            current, total = self.review.find(query, backwards, again=next_match)
            self.find_count.setText(tr("{current} of {total}").format(current=current, total=total) if total else (tr("No matches") if query else ""))
            return
        if not next_match:                         # typing: search again from the top
            cur = self.transcript.textCursor()
            cur.setPosition(0)
            self.transcript.setTextCursor(cur)
        current, total = self.transcript.find_text(query, backwards)
        self.find_count.setText(tr("{current} of {total}").format(current=current, total=total) if total else (tr("No matches") if query else ""))

    def _escape(self):
        if self.in_settings:
            if self.settings_panel.search.text():
                self.settings_panel.search.clear()
            else:
                self.close_settings()
        elif not self.find_bar.isHidden():
            self.close_find()
        elif self.reviewing or self.body.currentWidget() is self.library:
            self._leave_view()

    # -- a finished file's transcript ------------------------------------------- #
    def _reopens(self, view, chosen):
        """A click or Enter on the row already selected opens its transcript again (after Esc, say)."""
        view.clicked.connect(lambda *_: None if self.reviewing else chosen())
        for key in (Qt.Key_Return, Qt.Key_Enter):
            QShortcut(QKeySequence(key), view, activated=chosen, context=Qt.WidgetShortcut)

    def _on_queue_selection(self):
        sel = self.queue.selected_items()
        if len(sel) == 1 and sel[0].status == DONE and sel[0].outputs:
            self.show_transcript_of(sel[0].path, sel[0].outputs)
        elif self.reviewing and self.pages.currentIndex() == 0 and not self.review.dirty:
            self.show_live()

    def _on_history_selection(self):
        sel = self.history.selected()
        if len(sel) == 1 and sel[0].existing_output():
            if self.show_transcript_of(sel[0].media_path, sel[0].outputs) and sel[0].id in self.history.model.snippets:
                self.find_edit.setText(self.history.model.content_query())   # straight to the words found
                self.open_find()
                self._find_from_search = True
                self.history.view.setFocus()                                 # the arrow keys go on to the next result
        elif self.reviewing and not self.review.dirty:
            self.show_live()

    @property
    def reviewing(self) -> bool:
        """Is a finished transcript on show (rather than the live one)?"""
        return self.body.currentWidget() is self.review

    def open_library(self, folder: str | None = None):
        """Ask a question to every recording at once, in place of the transcript."""
        if not self.show_live():
            return
        self.body.setCurrentWidget(self.library)
        self.online_panel.hide()
        self.view_title.setText(tr("Ask your Library"))
        self.file_label.setText("")
        self.find_bar.hide()
        self._name_live_btn()
        self.live_btn.setVisible(self.runner.is_running())      # else the bar on the left is the way out
        self.library.open(self.cfg, folder)

    def _open_moment(self, entry, start: float):
        """A link in an answer: open that recording's transcript and play from there."""
        self.history.view.clearSelection()             # so choosing the same row later opens it again
        self._listen(entry.media, entry.outputs, start)
        if self.reviewing and self.shown and self.shown[0] == entry.media_path:
            self._from_library = True
            self.live_btn.setText(tr("Back to answers"))

    def _name_live_btn(self):
        running = self.runner.is_running()
        self.live_btn.setText(tr("Back to live") if running else "")
        self.live_btn.setAccessibleName(tr("Go back"))

    def _leave_view(self):
        if self.reviewing and self._from_library:
            self.open_library()
        else:
            self.show_live()

    def show_transcript_of(self, media, outputs) -> bool:
        """Show a finished file's transcript, with its recording to listen along and correct."""
        if self.shown and self.shown[0] == Path(media) and self.reviewing:
            return True                                # already on show
        if self.reviewing and not self.review.confirm_leave():
            return False
        if not self.review.open(media, outputs):
            self.toast.show_message(tr("That transcript was moved or deleted"), "error")
            return False
        self.shown = (Path(media), list(outputs))
        self._from_library = False
        self.review.set_view(self.cfg.font_size, self.cfg.show_times)
        self.review.set_rate(self.cfg.playback_rate)
        self.body.setCurrentWidget(self.review)
        self.online_panel.hide()                       # the recording's panel stays: Stop must be in reach
        self.view_title.setText(Path(media).stem)          # shortened to fit; the full path is in the tooltip
        self.view_title.setToolTip(str(media))
        self.file_label.setText("")
        self._name_live_btn()
        self.live_btn.show()
        self.export_btn.show()
        if not self.find_bar.isHidden():
            self._find()
        return True

    def show_live(self) -> bool:
        if self.reviewing and not self.review.confirm_leave():
            return False
        self.shown = None
        self._from_library = False
        self.review.close()
        self.body.setCurrentWidget(self.transcript)
        self.online_panel.setVisible(self.online_panel.active)
        self.transcript.show_live()
        self.view_title.setToolTip("")
        self.file_label.setText(self.running.path.name if self.running and self.runner.is_running() else "")
        self.live_btn.hide()
        self.export_btn.hide()
        self._arrange()
        if self._find_from_search:                     # opened by the Library's search, not by the user
            self.close_find()
        if not self.find_bar.isHidden():
            self._find()
        return True

    # -- video links ----------------------------------------------------------------- #
    def add_link(self, url: str | None = None):
        """Download the audio of a video link and add it to the queue."""
        out = Path(self.cfg.out_dir) if self.cfg.out_dir and Path(self.cfg.out_dir).is_dir() else None
        folder = out or links.default_folder()
        subs, video_too = (self.cfg.language or "") if self.cfg.link_subs else None, self.cfg.link_video
        if not url:
            dlg = LinkDialog(folder, self, self.cfg.link_subs, self.cfg.link_video)
            ok = dlg.exec() == QDialog.Accepted
            url = dlg.link()
            self.cfg.link_subs, self.cfg.link_video = dlg.use_subs.isChecked(), dlg.make_video.isChecked()
            self.cfg.save()
            subs = (self.cfg.language or "") if self.cfg.link_subs else None
            video_too = self.cfg.link_video
            dlg.deleteLater()
            if not ok:
                return
        if self.links.start(url, folder, subs, video_too):
            self.toast.show_message(tr("Getting the audio from the link…"), "info")

    def _on_link_progress(self, url, pct, title):
        if not self.runner.is_running():
            self.status_label.setText(tr("Getting audio from a link  ·  {pct:.0f}%").format(pct=pct) + (f"  ·  {title}" if title else ""))
            self.bar.setValue(int(pct * 10))
            self._arrange()

    def _on_link_done(self, url, path, error):
        extra = self.links.extras.pop(url, {})
        if path and extra.get("subs") and self._from_subtitles(Path(path), Path(extra["subs"]), extra.get("video")):
            pass
        elif path:
            self.add_paths([path])
            if extra.get("video"):
                self._make_video[Path(path)] = Path(extra["video"])
            self.toast.show_message(tr("Added “{stem}”").format(stem=Path(path).stem), "ok")
        elif error != "-":
            self.problem(error, tr("Link: {url}").format(url=url))
        if not self.runner.is_running():
            self._idle_status()

    # -- recording ---------------------------------------------------------------- #
    def record(self, what: str = ""):
        """Ask what to record, then begin. While recording, the button brings the panel back."""
        if self.recording.active or self.recording.saving:
            self.close_settings()
            self.show_live()
            return
        idle = not self.runner.is_running()
        dlg = RecordDialog(self.cfg, self, live_ok=idle)
        if isinstance(what, str) and what:                   # (a button hands over whether it is checked)
            dlg.what.set_value(what)
            dlg._refresh()
        ok = dlg.exec() == QDialog.Accepted
        title, folder = dlg.name.text(), dlg.folder
        dlg.deleteLater()
        self.settings_panel.beside.load(self.cfg)            # the offer for calls can be turned on there
        self.background.refresh()
        if ok:
            self.begin_recording(recording.new_path(folder, title), idle and self.cfg.record_live)

    def begin_recording(self, path: Path, live_text: bool = True, what: str = ""):
        c = self.cfg
        mic, system = WHAT[what or c.record_what]
        text = None
        if live_text:
            from ..core import gpu_available
            model = live.pick_model(c.models_path, c.device != "cpu" and gpu_available(), c.run_model,
                                    c.language if c.task == "transcribe" else None)
            text = live.LiveText(lambda kind, **d: self.recording.text_event.emit(kind, d), model, c.language, c.task,
                                 c.prompt, c.models_path, c.device)
        self.close_settings()
        if not self.show_live():
            return
        self._record_title = path.stem
        self.record_btn.setEnabled(False)
        self.recording.start(path, c.record_mic if mic else None, system, text)

    def _on_record_started(self):
        self.record_btn.setEnabled(True)
        self.record_btn.setText(tr("Recording"))
        self.record_btn.set_dot(True)
        winfx.keep_awake(True, screen=True)
        if not self.runner.is_running():
            self.transcript.clear_all()
            self.file_label.setText(self._record_title)
            self.transcript.add_file(self._record_title)
        self.captions.clear()
        self.record_panel.begin()
        self.background.recording_began()
        self._arrange()

    def _on_record_failed(self, reason: str):
        self.record_btn.setEnabled(True)
        self.background.recording_ended()
        QMessageBox.warning(self, tr("Couldn't start recording"),
                            here(tr("Check that a microphone is connected, and that Windows lets apps use it: Settings › "
                                    "Privacy & security › Microphone."),
                                 tr("Check that a microphone is connected, and that macOS lets Transcriptor use it: "
                                    "System Settings › Privacy & Security › Microphone.")) + f"\n\n({reason})")

    def _on_no_record_file(self, reason: str):
        self.record_btn.setEnabled(True)
        self.background.recording_ended()
        QMessageBox.warning(self, tr("Couldn't start recording"),
                            tr("The recording can't be written there. Choose another folder in Record › Change.")
                            + f"\n\n({reason})")

    def _on_record_unsaved(self, reason: str):
        self.record_btn.setText(tr("Record"))
        self.record_btn.set_dot(False)
        self.problem(tr("The recording is safe, but another program is holding the file, so it couldn't be finished. "
                        "It is added to the queue the next time you open Transcriptor."), reason)

    def toggle_captions(self):
        self.captions.close() if self.captions.isVisible() else self.captions.open()

    def _on_live_text(self, kind: str, d: dict):
        if not self.recording.active:
            return
        if kind == "line":
            self.captions.line(d["text"])
        elif kind == "draft":
            self.captions.set_draft(" ".join(text for _start, text in d["lines"]))
        if self.runner.is_running():
            return
        panel = self.record_panel
        if kind == "loading":
            panel.live_note = tr("Getting the live text ready…")
        elif kind == "download" and d["total"]:
            panel.live_note = tr("Recording. Live text starts once its model is downloaded: {pct:.0f}%  (only once)"
                                 ).format(pct=d["done"] * 100 / d["total"])
        elif kind == "ready":
            panel.live_note = ""
        elif kind == "behind":
            panel.live_note = tr("The live text is falling behind. The recording is complete, and so will be the "
                                 "transcript.")
        elif kind == "failed":
            panel.live_note = tr("Live text isn't available ({reason}). The recording goes on.").format(
                reason=d["message"].splitlines()[0][:120])
        elif kind == "line":
            self.transcript.clear_drafts()
            self.transcript.add_segment(d["start"], d["text"])
        elif kind == "draft":
            self.transcript.set_drafts(d["lines"])

    def stop_recording(self):
        if self.recording.recorder is None:
            return
        error = self.recording.recorder.error
        self.recording.stop()
        self.captions.close()
        self.record_panel.finish()
        self.background.recording_ended()
        self.transcript.clear_drafts()
        self._arrange()
        self.record_btn.setText(tr("Saving…"))
        winfx.keep_awake(self.runner.is_running() and self.cfg.keep_awake)
        if error:
            self.problem(tr("Recording stopped because of a problem. Everything up to then is kept."), error)

    def _on_record_saved(self, path):
        self.record_btn.setText(tr("Record"))
        self.record_btn.set_dot(False)
        others = any(it.status == PENDING for it in self.model.items)
        self.add_paths([path])
        if self.runner.is_running() or others or self.cfg.online:      # never uploads by itself
            self.toast.show_message(tr("Recording saved. Press Start to transcribe it."), "ok")
        else:
            self.start()

    _recovered = Signal(list)

    def _recover_recordings(self):
        if self.recording.active or self.recording.saving:      # a paused one looks cut off
            return
        folders = {recording.default_folder(), Path(self.cfg.record_dir or recording.default_folder())}

        def work():
            found = [p for folder in folders for p in recording.recover(folder)]
            if found:
                self._recovered.emit(found)
        import threading
        threading.Thread(target=work, daemon=True).start()

    def _on_recovered(self, paths: list):
        self.add_paths(paths)
        self.toast.show_message(tr("Recovered a recording that was cut off: {name}").format(name=paths[0].name), "ok")

    # -- watched folder ----------------------------------------------------------- #
    def _refresh_watch(self):
        folder = self.cfg.watch_dir if self.cfg.watch else None
        if folder and not Path(folder).is_dir():
            self.toast.show_message(tr("The watched folder no longer exists - choose another in Settings"), "error")
            folder = None
        self.watcher.watch(folder, self._needs_nothing)
        if not self.runner.is_running():
            self._idle_status()

    def _needs_nothing(self, path: Path) -> bool:
        """Already queued, or already transcribed: the watched folder leaves it alone."""
        if any(it.path == path for it in self.model.items):
            return True
        out = Path(self.cfg.out_dir) if self.cfg.out_dir else None
        return core.has_any_transcript(path, out, self.cfg.name_pattern)

    def _on_watched(self, paths):
        added = self.model.add_paths(paths)
        if not added:
            return
        self._attach_resume()
        names = [Path(p).name for p in paths]
        self.toast.show_message(tr("New recording: {value}").format(value=names[0]) if added == 1 else tr("{added} new recordings").format(added=added), "ok")
        if self.runner.is_running():
            self._sync_queue()
            self._update_overall()
        elif self.recording.active or self.recording.saving:
            pass                                 # they wait for Start, or for the recording to end
        elif self.cfg.out_dir and not Path(self.cfg.out_dir).is_dir():
            self.toast.show_message(tr("The output folder no longer exists - choose another in Settings"), "error", 4200)
        else:                                    # start right away, leaving finished files as they are
            self.last_out_dir = Path(self.cfg.out_dir) if self.cfg.out_dir else Path(paths[0]).parent
            self.t0 = time.time()
            self._launch()

    def show_welcome(self):
        """The first-run choices: the usual language and Fast / Balanced / Best."""
        from .welcome import WelcomeDialog
        dlg = WelcomeDialog(self.cfg, self)
        dlg.exec()                       # skipped or not, it isn't shown again
        dlg.deleteLater()
        self.cfg.save()
        self.settings_panel.load(self.cfg)
        self._update_summary()

    # -- correcting a transcript ------------------------------------------------ #
    def _on_edits_saved(self, written):
        n = len(written)
        text = tr("Saved your corrections to {n} file{value}").format(n=n, value='s' if n != 1 else '')
        added = []
        if self.cfg.learn_terms and self.review.taught:
            self.cfg.prompt, added = terms.add(self.cfg.prompt, self.review.taught)
        if added:
            self.cfg.save()
            self.settings_panel.prompt.setText(self.cfg.prompt)
            names = ", ".join(added[:3]) + ("…" if len(added) > 3 else "")
            text += "  ·  " + tr("Next time I'll know {names}").format(names=names)
        self.toast.show_message(text, "ok", 4500 if added else 2600)

    def _on_outputs_renamed(self, media, outputs):
        """A transcript's files were renamed: the open review saves under the new names."""
        if self.shown and self.shown[0] == Path(media):
            self.shown = (Path(media), list(outputs))
            if self.reviewing:
                self.review.outputs = [Path(p) for p in outputs]

    def _on_history_removed(self, entries):
        """Taken out of the Library by hand: its transcript closes, and it can be put back."""
        if self.reviewing and self.shown[0] in {e.media_path for e in entries} and not self.review.dirty \
                and self.pages.currentIndex() == 1:
            self.show_live()
        self.home.refresh(self.history.model.entries)

        def undo():
            self.history.put_back(entries)
            self.home.refresh(self.history.model.entries)
        text = (tr("Removed “{name}” from the Library").format(name=entries[0].media_path.stem) if len(entries) == 1
                else tr("Removed {n} recordings from the Library").format(n=len(entries)))
        self.toast.show_message(text, "info", 9000, (tr("Undo"), undo))

    def _on_rate_changed(self, rate: float):
        if rate != self.cfg.playback_rate:
            self.cfg.playback_rate = rate
            self.cfg.save()

    # -- models ---------------------------------------------------------------- #
    def open_models(self):
        busy = self.cfg.run_model if self.runner.is_running() else None
        dlg = ModelsDialog(self.cfg, self.downloads, busy, self)
        dlg.model_chosen.connect(self._on_model_chosen)
        dlg.folder_changed.connect(self._on_models_folder_changed)
        dlg.exec()
        dlg.deleteLater()
        self.settings_panel.refresh_hints()
        self._update_summary()

    def _on_model_chosen(self, name):
        self.settings_panel.load(self.cfg)
        self._update_summary()
        self.cfg.save()

    def _on_models_folder_changed(self):
        self.runner.engine.unload()
        self.cfg.save()

    def release_model(self, name):
        """Unload *name* if it is loaded and idle, so its files can be deleted."""
        if not self.runner.is_running() and self.runner.engine.loaded_model == name:
            self.runner.engine.unload()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        central = self.centralWidget()
        if central is None:
            return
        self.drop_overlay.setGeometry(central.rect())

    # ============================================================ drag & drop == #
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            self.drop_overlay.setGeometry(self.centralWidget().rect())
            self.drop_overlay.raise_()
            self.drop_overlay.show()
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self.drop_overlay.hide()

    def dropEvent(self, e):
        self.drop_overlay.hide()
        found = []
        for url in e.mimeData().urls():
            if url.scheme() in ("http", "https"):          # a link dragged from the browser
                self.add_link(url.toString())
                return
            p = Path(url.toLocalFile())
            if p.is_dir():
                found += core.find_media_files_recursive(p, skip_transcribed=False)
            elif core.is_media(p):
                found.append(p)
        if found:
            self.add_paths(found)
        else:
            self.toast.show_message(tr("No supported audio or video files in that drop"), "error")

    # ================================================================== queue == #
    def add_paths(self, paths):
        added = self.model.add_paths(paths)
        self._attach_resume()
        paused = len(self._paused_items())
        if added:
            note = tr("  ({paused} will resume where it stopped)").format(paused = paused) if paused else ""
            self.toast.show_message(tr("Added {added} file{value}{note}").format(added=added, value='s' if added != 1 else '', note=note), "ok")
        if not self.runner.is_running():
            self._idle_status()
            self._update_run_label()
        else:
            self._update_overall()
        return added

    def paste(self):
        """Files copied in File Explorer or the Finder, or the link of a video."""
        data = QGuiApplication.clipboard().mimeData()
        files = core.find_media_in([u.toLocalFile() for u in data.urls() if u.isLocalFile()])
        text = data.text().strip()
        if files:
            self._go(0)
            self.add_paths(files)
        elif text.startswith(("https://", "http://")) and len(text.split()) == 1:
            self._go(0)
            self.add_link(text)

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr("Add audio or video files"), "", MEDIA_FILTER)
        if files:
            self.add_paths(files)

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Add a folder of media files"))
        if folder:
            found = core.find_media_files(Path(folder))
            if found:
                self.add_paths(found)
            else:
                self.toast.show_message(tr("No supported media files in that folder"), "error")

    def add_folder_recursive(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Add a folder and all its subfolders"))
        if not folder:
            return
        out = Path(self.cfg.out_dir) if self.cfg.out_dir and Path(self.cfg.out_dir).is_dir() else None
        everything = core.find_media_files_recursive(Path(folder), out, skip_transcribed=False)
        todo = core.find_media_files_recursive(Path(folder), out, skip_transcribed=True,
                                               pattern=self.cfg.name_pattern)
        if not everything:
            self.toast.show_message(tr("No supported media files found"), "error")
        elif not todo:
            self.toast.show_message(tr("All {len} files already have transcripts").format(len=len(everything)), "info")
        else:
            self.add_paths(todo)
            if len(everything) > len(todo):
                self.transcript.add_meta(tr("Scanned '{name}': {len} new, {value} already transcribed").format(name = Path(folder).name, len = len(todo), value = len(everything) - len(todo)))

    def remove_selected(self):
        self._remove(self.queue.selected_items())

    def _remove(self, victims):
        if not victims:
            return
        for it in victims:
            if it.status == RUNNING and self.jobs is not None:
                self.jobs.cancel(it.path)          # abort it; finished text stays in .partial
        for it in victims:
            self.custom_names.pop(it.path, None)
            self.redo.discard(it.path)
        row, at = self.model.items.index(victims[0]) if victims[0] in self.model.items else 0, self.queue.verticalScrollBar().value()
        self.model.remove(victims)
        self.queue.verticalScrollBar().setValue(at)
        self._set_current(min(row, len(self.model.items) - 1))
        self.refresh_history()
        if self.runner.is_running():
            self.transcript.add_meta(tr("Removed {len} file(s)").format(len = len(victims)))
            self._update_overall()
        else:
            self._idle_status()

    def clear_finished(self):
        """Failed files stay: they still need something done."""
        self._remove([it for it in self.model.items if it.status in (DONE, SKIPPED)])

    def clear_all(self):
        if self.runner.is_running() and self.model.items and QMessageBox.question(
                self, tr("Clear all"), tr("Remove every file, including the one being transcribed?")
        ) != QMessageBox.Yes:
            return
        self._remove(list(self.model.items))

    def _move(self, how):
        chosen = [it for it in self.queue.selected_items() if it.status == PENDING]
        if not chosen:
            return
        if how in ("up", "down"):
            self.model.shift(chosen, -1 if how == "up" else 1)
        else:
            row = self.model.first_pending_row() if how == "top" else len(self.model.items)
            self.model.move(chosen, row)
        self._reselect(chosen)

    def _reselect(self, items):
        wanted, chosen = {id(it) for it in items}, QItemSelection()
        for row, it in enumerate(self.model.items):
            if id(it) in wanted:
                idx = self.model.index(row)
                chosen.append(QItemSelectionRange(idx, idx))
        sel = self.queue.selectionModel()
        if items:
            self._set_current(self.model.items.index(items[0]))
            self.queue.scroll_to_item(items[0])
        sel.select(chosen, sel.SelectionFlag.ClearAndSelect)

    def _set_current(self, row: int):
        """The arrow keys go on from *row*; nothing is selected or opened."""
        sel = self.queue.selectionModel()
        sel.setCurrentIndex(self.model.index(row), sel.SelectionFlag.NoUpdate)

    def _show_add_menu(self):
        self.add_menu.exec(self.add_btn.mapToGlobal(QPoint(0, self.add_btn.height() + 4)))

    def _show_more_menu(self):
        self.act_remove.setEnabled(bool(self.queue.selected_items()))
        self.act_clear.setEnabled(any(it.status in (DONE, SKIPPED) for it in self.model.items))
        self.more_menu.exec(self.more_btn.mapToGlobal(QPoint(self.more_btn.width() - 180,
                                                             self.more_btn.height() + 4)))

    def _show_item_menu(self, global_pos):
        selected = self.queue.selected_items()
        if not selected:
            return
        one = selected[0] if len(selected) == 1 else None
        self.act_rename.setEnabled(bool(one and (one.status == PENDING or (one.status == DONE and one.outputs))))
        self.act_open.setEnabled(bool(selected) and selected[0].status == DONE and bool(selected[0].outputs))
        pending = any(it.status == PENDING for it in self.queue.selected_items())
        for act in (self.act_next, self.act_up, self.act_down, self.act_last):
            act.setEnabled(pending)
        self.act_restart.setEnabled(any(it.resume_at and it.status == PENDING
                                        for it in self.queue.selected_items()))
        self.act_report.setVisible(bool(one and one.status == ERROR))
        self.act_again.setVisible(any(it.status == ERROR for it in selected))
        self.act_engine.setEnabled(pending)
        chosen = {it.engine for it in selected if it.status == PENDING}
        for key, act in self.engine_acts.items():
            act.setChecked(chosen == {key})
        self.item_menu.exec(global_pos)

    def open_transcript(self, item=None):
        """Open a finished file's transcript in the default app (double-click on a row)."""
        if item is None:
            sel = self.queue.selected_items()
            item = sel[0] if sel else None
        if item is None or item.status != DONE:
            return
        path = next((p for p in item.outputs if Path(p).exists()), None)
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            self.toast.show_message(tr("That transcript is no longer there"), "error")

    def show_in_folder(self):
        sel = self.queue.selected_items()
        if not sel:
            return
        winfx.reveal(sel[0].path)

    # -- queue / history pages -------------------------------------------------------- #
    def show_page(self, page: int):
        """0 = the queue, 1 = the history."""
        self.pages.setCurrentIndex(page)
        self.page_title.setText(tr("Queue") if page == 0 else tr("Library"))
        on_queue = page == 0
        for w in (self.add_btn, self.add_more, self.more_btn):
            w.setVisible(on_queue)
        self.history_search.setVisible(not on_queue)
        self.history_more.setVisible(not on_queue)
        if not on_queue:
            self.refresh_history()
        self._arrange()
        (self.queue if on_queue else self.history.view).setFocus()

    def refresh_history(self):
        """Every finished transcript, those still in the queue included."""
        self.history.model.reload()
        self.home.refresh(self.history.model.entries)

    def _show_history_menu(self):
        menu = Menu(self)
        menu.add(tr("Empty the Library…"), self.history.clear, "trash", enabled=bool(self.history.model.entries))
        menu.exec(self.history_more.mapToGlobal(QPoint(self.history_more.width() - 180,
                                                       self.history_more.height() + 4)))
        menu.deleteLater()

    def _requeue(self, paths):
        """"Transcribe again" from the Library: these run even though a transcript exists."""
        if self.reviewing and self.shown[0] in {Path(p) for p in paths} and not self.show_live():
            return
        self.redo.update(Path(p) for p in paths)
        for it in self.model.items:
            if it.path in self.redo and it.status in FINISHED:       # during a run too: it takes its turn
                it.reset()
        self.model.refresh_all()
        self.add_paths(paths)
        self.show_page(0)

    def _record_history(self, item, outputs):
        entry = history.add(history.Entry(
            media=str(item.path), outputs=[str(p) for p in outputs], duration=item.duration,
            took=item.took, model=self.engine_key or self.cfg.run_model,
            language=self.file_lang or (self.cfg.language or ""),
            task=self.cfg.task))
        item.history_id = entry.id

    # -- naming ------------------------------------------------------------------------ #
    def rename_selected(self, new_name=None):
        """Give one file's transcript its own name (or rename a finished one on disk)."""
        sel = self.queue.selected_items()
        if len(sel) != 1:
            return
        it = sel[0]
        if it.status == DONE and it.outputs:
            current = Path(it.outputs[0]).stem
        else:
            current = it.custom_name or self.cfg.to_core().stem_for(it.path)
        if new_name is None:
            new_name, ok = QInputDialog.getText(
                self, tr("Rename output"), tr("Name for the transcript of {name}:").format(name=it.path.name), text=current)
            if not ok:
                return
        if it.status == DONE and it.outputs:
            try:
                renamed = core.rename_transcripts(it.outputs, new_name)
            except (OSError, ValueError) as exc:
                self.problem(tr("Couldn't rename the transcript: {exc}").format(exc=exc), traceback.format_exc())
                return
            it.outputs = [str(p) for p in renamed]
            self._on_outputs_renamed(it.path, renamed)
            if it.history_id:
                entry = next((e for e in history.load() if e.id == it.history_id), None)
                if entry:
                    entry.outputs = list(it.outputs)
                    history.update(entry)
            self.toast.show_message(tr("Renamed to {name}").format(name=Path(it.outputs[0]).name), "ok")
        elif it.status == PENDING:
            name = core.clean_name(new_name)
            default = core.output_stem(it.path, self.cfg.name_pattern, model=self.cfg.run_model)
            it.custom_name = "" if name in ("", default) else name
            if it.custom_name:
                self.custom_names[it.path] = it.custom_name
            else:
                self.custom_names.pop(it.path, None)
        self.model.touch(it)

    # -- where transcripts go ------------------------------------------------------------ #
    def _update_save_button(self):
        out = self.cfg.out_dir
        text = (Path(out).name or out) if out else tr("Next to originals")
        self.folder_btn.show_value(text)
        self.folder_btn.setToolTip(tr("Transcripts are saved in {out}").format(out=out) if out else
                                   tr("Transcripts are saved next to each original file. Click to change."))

    def _fill_folders(self, menu):
        here = menu.add(tr("Next to each original file"), lambda: self.set_out_dir(""), "file-audio")
        here.setCheckable(True)
        here.setChecked(not self.cfg.out_dir)
        for folder in self.cfg.recent_out_dirs:
            shown = menu.fontMetrics().elidedText(folder, Qt.ElideMiddle, 420)
            act = menu.add(shown, lambda f=folder: self.set_out_dir(f), "folder", enabled=Path(folder).is_dir())
            act.setCheckable(True)
            act.setChecked(folder == self.cfg.out_dir)
        menu.add(tr("Choose a folder…"), self._choose_out_dir, "plus")
        menu.addSeparator()
        menu.add(tr("Open the output folder"), self.open_output, "external")

    def _choose_out_dir(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Choose where transcripts are saved"), self.cfg.out_dir)
        if folder:
            self.set_out_dir(folder)

    def set_out_dir(self, folder: str):
        self.cfg.set_out_dir(folder)
        self.settings_panel.refresh_out()
        self._update_save_button()
        self._on_settings_changed()

    # -- saved progress ------------------------------------------------------------ #
    def _out_dir(self):
        return Path(self.cfg.out_dir) if self.cfg.out_dir else None

    def _paused_items(self):
        return [it for it in self.model.items if it.status == PENDING and it.resume_at]

    def _attach_resume(self):
        """Look for progress saved by an earlier stop and show it on the matching rows."""
        out, changed = self._out_dir(), False
        for it in self.model.items:
            if it.status != PENDING:
                continue
            found = None
            if core.resume_path(it.path, out).exists():
                found = core.load_resume(it.path, out)
            at = found.at if found else None
            if at != it.resume_at:
                changed = True
                it.resume_at = at
                if found and found.duration:
                    it.duration = found.duration
                it.resume_pct = min(at / it.duration * 100, 100) if at and it.duration else 0.0
                it.pct = it.resume_pct
        if changed:
            self.model.refresh_all()
        self._update_run_label()
        if not self.runner.is_running():
            self._idle_status()

    def restart_selected(self):
        """Forget saved progress so the selected files start from the beginning."""
        out = self._out_dir()
        n = 0
        for it in self.queue.selected_items():
            if it.status == PENDING and it.resume_at:
                core.discard_resume(it.path, out)
                it.resume_at, it.resume_pct, it.pct = None, 0.0, 0.0
                n += 1
        if n:
            self.model.refresh_all()
            self._update_run_label(force=True)
            self._idle_status()
            self.toast.show_message(tr("{n} file{value} will start from the beginning").format(n=n, value='s' if n != 1 else ''), "info")

    def try_again(self):
        """Failed files take another turn: at once, or after the ones already waiting in this run."""
        failed = [it for it in self.queue.selected_items() if it.status == ERROR]
        if not failed:
            return
        self.model.reset(failed)
        if self.runner.is_running():                       # on_finished starts what is still waiting
            self._earlier -= {id(it) for it in failed}
            self._update_overall()
        else:
            self.start()

    def _update_run_label(self, force=False):
        """The main button says Resume when there is saved progress to continue, and Start online
        when files will be uploaded."""
        if self.runner.is_running() and not force:
            return
        paused = bool(self._paused_items())
        services = self._online_services()
        if paused:
            self.run_btn.setText(tr("Resume"))
            tip = tr("Continue where it stopped")
        elif services:
            self.run_btn.setText(tr("Start online"))
            tip = tr("Upload the recordings to {names} and transcribe them there").format(
                names=", ".join(online.name_of(sv) for sv in services))
        elif self._only_failed():
            self.run_btn.setText(tr("Try again"))
            tip = tr("Try the files that failed once more")
        else:
            self.run_btn.setText(tr("Start"))
            tip = tr("Start")
        self.run_btn.setToolTip(tip + tr("  (Ctrl+Enter)"))

    def _only_failed(self) -> bool:
        """Every file has had its turn, and some failed."""
        left = {it.status for it in self.model.items}
        return ERROR in left and PENDING not in left

    # -- online or on this computer ------------------------------------------------------ #
    def engine_of(self, item) -> str:
        """"" for this computer, else the online service that will transcribe *item*."""
        choice = item.engine or self.cfg.online or "local"
        return "" if choice == "local" else choice

    def _online_services(self) -> list:
        return list(dict.fromkeys(self.engine_of(it) for it in self.model.items
                                  if it.status == PENDING and self.engine_of(it)))

    def set_engine(self, items, engine: str) -> bool:
        """Transcribe *items* with *engine*: "" as in Settings, "local", or an online service."""
        if engine not in ("", "local") and not agree_to_upload(self, self.cfg, engine):
            return False
        for it in items:
            it.engine = engine
            if engine:
                self.file_engines[it.path] = engine
            else:
                self.file_engines.pop(it.path, None)
        self.model.refresh_all()
        self._update_run_label()
        return True

    def _sync_engine_default(self):
        self.model.default_engine = self.cfg.online
        self.model.refresh_all()
        self._update_run_label()

    def _offer_this_computer(self, failed: dict):
        """An online service stopped the run: offer to finish here, from where it stopped."""
        from PySide6.QtWidgets import QMessageBox
        service = failed["service"]
        name = online.name_of(service)
        box = QMessageBox(QMessageBox.Warning, tr("Couldn't transcribe online"), failed["message"],
                          QMessageBox.NoButton, self)
        box.setInformativeText(tr("You can finish on this computer instead: nothing is uploaded, and it continues "
                                  "from where {name} stopped.").format(name=name))
        here = box.addButton(tr("Finish on this computer"), QMessageBox.AcceptRole)
        settings = box.addButton(tr("Settings…"), QMessageBox.ActionRole) if failed.get("reason") == "key" else None
        box.addButton(tr("Not now"), QMessageBox.RejectRole)
        box.setDefaultButton(here)
        box.exec()
        if box.clickedButton() is here:
            waiting = [it for it in self.model.items if it.status == PENDING and self.engine_of(it) == service]
            self.set_engine(waiting, "local")
            self.start()
        elif settings is not None and box.clickedButton() is settings:
            self.open_settings()

    def _sync_queue(self):
        if self.jobs is not None:
            self.jobs.set_pending(self.model.pending_paths())

    def _refresh_counts(self):
        total, done, _ = self.model.counts()
        count = tr("{done} of {total} done").format(done = done, total = total) if done else f"{total} file{'s' if total != 1 else ''}"
        hints = tr("  ·  drag to reorder  ·  right-click for more") if total > 1 else tr("  ·  right-click for more")
        self.queue_hint.setText(count + hints if total else "")
        self.queue_hint.setVisible(bool(total))
        self._update_run_label()
        self._arrange()

    def copy_transcript(self):
        text = self.review.plain_text() if self.reviewing else self.transcript.plain()
        if text:
            QGuiApplication.clipboard().setText(text)
            self.toast.show_message(tr("Transcript copied to the clipboard"), "ok")
        else:
            self.toast.show_message(tr("Nothing to copy yet"), "info")

    def open_output(self):
        folder = self.last_out_dir or (Path(self.cfg.out_dir) if self.cfg.out_dir else None) or (
            self.model.items[0].path.parent if self.model.items else None)
        if folder and Path(folder).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        else:
            self.toast.show_message(tr("There is no output folder to open yet"), "info")

    # ================================================================== run == #
    def _run_by_key(self):
        """Ctrl+Enter, where Start and Stop can be seen, and not in the middle of typing."""
        if self.foot.isVisible() and not isinstance(self.focusWidget(), (QLineEdit, QPlainTextEdit)):
            self.on_run_clicked()

    def _output_key(self) -> tuple:
        """The settings that decide which files a transcript is saved as."""
        c = self.cfg
        return tuple(c.formats), c.out_dir, c.name_pattern, c.overwrite, c.task

    def _to_do(self) -> list:
        """What Start would transcribe: finished files only if the settings ask for something new."""
        same = self._output_key() == self._ran_with
        return [it for it in self.model.items if it.status != DONE or not same or it.path in self.redo]

    def on_run_clicked(self):
        if self.runner.is_running():
            self.stop()
        else:
            self.start()

    def start(self):
        if self.recording.active:
            self.toast.show_message(tr("Stop the recording first"), "info")
            return
        if not self.model.items:
            self.toast.show_message(tr("Add at least one audio or video file first"), "info")
            return
        if self.cfg.out_dir and not Path(self.cfg.out_dir).is_dir():
            self.toast.show_message(tr("The output folder no longer exists - choose another in Settings"), "error", 4200)
            return
        todo = self._to_do()
        if not todo:
            self.toast.show_message(tr("These files are finished. To do one again, right-click it in the Library."), "info")
            return
        self.cfg.save()
        self.last_out_dir = Path(self.cfg.out_dir) if self.cfg.out_dir else todo[0].path.parent
        self.model.reset(todo)
        self._attach_resume()
        self.transcript.clear_all()
        self.t0 = time.time()
        self._launch()

    def _launch(self):
        self.completed = False
        self.loading = self.downloading = False
        self.paused = None
        self.jobs = core.JobQueue(self.model.pending_paths())
        self._ran_with = self._output_key()
        self._earlier = {id(it) for it in self.model.items if it.status in FINISHED}
        self.settings_panel.set_locked(True)
        self.run_btn.setProperty("variant", "danger")
        self.run_btn.setText(tr("Stop"))
        self.run_btn.setEnabled(True)
        self.run_btn.set_icon_name("stop", "#FFFFFF")
        self.run_btn.setToolTip(tr("Stop  (Ctrl+Enter) - finished text is kept"))
        self.run_btn.style().unpolish(self.run_btn)
        self.run_btn.style().polish(self.run_btn)
        self.queue.set_spinning(True)
        self._update_overall()
        if self.cfg.keep_awake or self.recording.active:
            winfx.keep_awake(True, screen=self.recording.active)
        settings = self.cfg.to_core()
        settings.custom_names = self.custom_names           # renames made while it runs still apply
        settings.engines = self.file_engines                # so do per-file engine choices
        assistant.unload()                       # its gigabytes are better spent on the transcription
        settings.redo = self.redo
        settings.owners = {p: e.media_path for e in history.load() for p in e.output_paths}
        self.runner.start(settings, self.jobs)
        self._arrange()

    def stop(self):
        self.runner.stop()
        self.run_btn.setEnabled(False)
        self.run_btn.setText(tr("Stopping…"))
        self.status_label.setText(tr("Stopping… finished text is kept"))

    def on_finished(self):
        self.jobs = self.running = None
        for it in self.model.items:
            if it.status == RUNNING:
                it.reset()
        self.model.refresh_all()
        if self.completed and any(it.status == PENDING for it in self.model.items):
            self._launch()                        # a file arrived in the last instant
            return
        winfx.keep_awake(self.recording.active, screen=True)
        self.settings_panel.set_locked(False)
        self.run_btn.setProperty("variant", "primary")
        self.run_btn.setEnabled(True)
        self.run_btn.set_icon_name("play", "on_accent")
        self._update_run_label(force=True)
        self.run_btn.style().unpolish(self.run_btn)
        self.run_btn.style().polish(self.run_btn)
        self.queue.set_spinning(False)
        if self.body.currentWidget() is self.library:
            self.live_btn.hide()
        if not self.reviewing:
            self.file_label.setText("")
        elif not self._from_library:
            self._name_live_btn()
        self.setWindowTitle(APP_NAME)
        self._update_overall()
        self._update_summary()                     # the model may have been downloaded meanwhile
        if self._online_failed:
            failed, self._online_failed = self._online_failed, None
            QTimer.singleShot(0, lambda: self._offer_this_computer(failed))

    # ============================================================ run events == #
    def _on_online_progress(self, d: dict):
        """A step of an online service: shown in the panel under the live transcript."""
        self.online_panel.update_stage(d)
        self.online_panel.setVisible(self.body.currentWidget() is self.transcript)
        if d.get("duration") and self.running and not self.running.duration:
            self.running.duration = d["duration"]
        if d["stage"] == "writing":
            for start, text in d["lines"]:
                self.transcript.add_draft(start, text)
        elif d["stage"] != "received":                  # sent again (the real lines clear them otherwise)
            self.transcript.clear_drafts()

    def _on_online_advanced(self, pct: float):
        if self.running and pct > self.running.pct:
            self.running.pct = pct
            self.model.touch(self.running)
            self._update_overall()

    def _run_counts(self) -> tuple[int, int]:
        """How many files this run has, and how many of them are finished."""
        mine = [it for it in self.model.items if id(it) not in self._earlier]
        return len(mine), sum(it.status in FINISHED for it in mine)

    def _fraction(self) -> float:
        total, finished = self._run_counts()
        if not total:
            return 0.0
        cur = self.running.pct / 100 if self.running in self.model.items else 0.0
        return (finished + cur) / total

    @property
    def taskbar(self):
        if getattr(self, "_taskbar", None) is None:           # needs the native window: create late
            self._taskbar = winfx.TaskbarProgress(self)
        return self._taskbar

    def _update_overall(self):
        frac = self._fraction()
        self.bar.setValue(int(frac * 1000))
        if not self.runner.is_running():
            self.taskbar.clear()
            return
        if self.loading and not self.downloading:
            self.taskbar.set(0, winfx.TaskbarProgress.INDETERMINATE)
        elif not self.downloading:
            self.taskbar.set(frac)
        total, finished = self._run_counts()
        if self.downloading:
            return
        if self.loading:
            self.status_label.setText(tr("Loading the model…"))
        elif self.running in self.model.items:
            self.status_label.setText(tr("Transcribing {min} of {total}  ·  {name}").format(min=min(finished + 1, total), total=total, name=self.running.path.name))
        if frac > 0.02:
            eta = core.format_duration((time.time() - self.t0) * (1 - frac) / frac)
            self.stats_label.setText(tr("{value:.0f}%   ·   about {eta} left").format(value=frac * 100, eta=eta))
        else:
            self.stats_label.setText(f"{frac * 100:.0f}%")
        self.setWindowTitle(f"{frac * 100:.0f}%  ·  {APP_NAME}")

    def _idle_status(self):
        failed = sum(it.status == ERROR for it in self.model.items) if self._only_failed() else 0
        n = sum(it.status != DONE for it in self.model.items) - failed
        paused = len(self._paused_items())
        extra = tr("  ·  {paused} paused, will resume").format(paused = paused) if paused else ""
        text = tr("{n} file{value} ready{extra}").format(n = n, value = 's' if n != 1 else '', extra = extra) if n else self._failed_text(failed) if failed else tr("Everything is transcribed. Add more files when you like.") if self.model.items else tr("Add files to begin")
        if self.watcher.active:
            text += tr("  ·  watching “{name}” for new recordings").format(name = self.watcher.folder.name)
        self.status_label.setText(text)
        self.stats_label.setText("")
        self.bar.setValue(0)
        self._arrange()

    def on_event(self, kind: str, d: dict):
        m = self.model
        if kind in ("file_start", "file_done", "file_error", "file_cancelled", "file_partial", "online_failed",
                    "diarizing", "speaker_download", "fatal", "no_model", "done"):
            self.online_panel.finish()
            self.transcript.clear_drafts()
        if kind == "loading":
            self.loading = True
            self.downloading = False
            self.transcript.add_meta(tr("Loading the {model_label} model…").format(model_label = core.model_label(d['model'])))
            self._update_overall()
        elif kind == "checking":
            self.status_label.setText(tr("Checking the {model_label} model…").format(model_label=core.model_label(d['model'])))
            self.stats_label.setText("")
        elif kind == "download_retry":
            self.status_label.setText(tr("Connection lost. Trying again in {delay} s…  (the download continues where it stopped)").format(delay=d['delay']))
        elif kind == "download":
            if not self.downloading:
                self.downloading = True
                self._arrived = []
                self.transcript.add_meta(tr("Downloading the {model_label} model ({human_mb}). This happens only once.").format(model_label = core.model_label(d['model']), human_mb = human_mb(d['total'] / 1048576)))
            frac = d["done"] / d["total"] if d["total"] else 0
            self.bar.setValue(int(frac * 1000))
            self.taskbar.set(frac)
            self.status_label.setText(tr("Downloading the {model_label} model  ·  {value:,.0f} of {value2:,.0f} MB").format(model_label=core.model_label(d['model']), value=d['done'] / 1048576, value2=d['total'] / 1048576))
            left = self._time_left(d["done"], d["total"])
            self.stats_label.setText(f"{frac * 100:.0f}%" + (tr("   ·   about {time} left").format(time=left) if left else ""))
        elif kind == "speaker_download":
            frac = d["done"] / d["total"] if d["total"] else 0
            self.bar.setValue(int(frac * 1000))
            self.status_label.setText(tr("Downloading the speaker models  ·  {done:,.0f} of {total:,.0f} MB  (only once)").format(
                done=d['done'] / 1048576, total=d['total'] / 1048576))
        elif kind == "diarizing":
            self.status_label.setText(tr("Telling the speakers apart  ·  {name}").format(name=d['media'].name))
            self.stats_label.setText(f"{d['pct']:.0f}%")
        elif kind == "nothing":
            self.transcript.add_meta(tr("Nothing to do: every file already has a transcript."))
            self.status_label.setText(tr("Nothing to do"))
        elif kind == "no_model":
            self.transcript.add_result(d["message"], ok=False)
            self.status_label.setText(tr("The model couldn't be downloaded"))
            self._offer_retry(d["message"])
        elif kind == "fatal":
            self.transcript.add_result(d["message"].strip().splitlines()[-1], ok=False)
            self.status_label.setText(tr("Failed"))
            self._tell_problem(tr("Transcribing stopped because of an unexpected error."), d["message"])
        elif kind == "file_start":
            self.loading = self.downloading = False
            self.file_t0 = time.time()
            self.running = m.find(d["media"])
            if self.running:
                self.running.status, self.running.pct = RUNNING, 0.0
                m.touch(self.running)
                self.queue.scroll_to_item(self.running)
            if self.body.currentWidget() is self.transcript:
                self.file_label.setText(d["name"])
            self.transcript.add_file(d["name"], d["media"])
            self._update_overall()
        elif kind == "info":
            self.file_lang = d["language"] or ""
            if self.running:
                self.running.duration = d["duration"]
                m.touch(self.running)
            lang = LANGUAGE_BY_CODE.get(d["language"], d["language"]) or tr("Language not reported")
            sure = f" ({d['probability']:.0%})" if d.get("probability") is not None else ""
            self.transcript.add_meta(f"{lang}{sure}  ·  {core.format_duration(d['duration'])}")
        elif kind == "online_progress":
            self._on_online_progress(d)
        elif kind == "segment":
            if self.running:                           # an online file's bar may already be further on
                self.running.pct = max(self.running.pct, d["pct"])
                m.touch(self.running)
            self.transcript.clear_drafts()
            if d["text"]:
                self.transcript.add_segment(d["start"], d["text"])
            self._update_overall()
        elif kind == "file_done":
            it = m.find(d["media"])
            if it:
                it.status, it.pct, it.took = DONE, 100.0, time.time() - self.file_t0
                it.resume_at, it.resume_pct = None, 0.0
                it.outputs = list(d.get("paths") or [d["path"]])
                if self.reviewing and self.shown[0] == it.path and not self.review.dirty:
                    self.shown = (it.path, list(it.outputs))       # done again: show the new text
                    self.review.open(it.path, it.outputs)
                self._record_history(it, it.outputs)       # on disk now: survives even a crash
                self.transcript.playable.add(it.path)
                m.touch(it)
            self.redo.discard(d["media"])
            if it:
                with contextlib.suppress(OSError):
                    recording.enrich(it.path, it.outputs, tr("You"), tr("Others"))
                self.helper.after_transcribing(it.path, it.outputs)
                picture = self._make_video.pop(it.path, None)
                found = core.load_review(it.path, it.outputs) if picture else None
                if picture and found:
                    self._burn(it.path, picture, found.segments, found.words, found.speakers, found.meta)
            names = ", ".join(Path(p).name for p in (d.get("paths") or [d["path"]]))
            self.transcript.add_result(tr("Saved {names}").format(names = names), ok=True)
            self._update_overall()
        elif kind == "file_skipped":
            it = m.find(d["media"])
            if it:
                it.status, it.note = SKIPPED, d["reason"]
                m.touch(it)
            self.transcript.add_meta(tr("Skipped {name}: {reason}").format(name = d['media'].name, reason = d['reason']))
            self._update_overall()
        elif kind == "file_cancelled":
            self.transcript.add_meta(tr("Stopped {name} (removed)").format(name = d['media'].name)
                                     + (tr("  -  kept {count} segment(s)").format(count = d['count']) if d["count"] else ""))
            self.running = None
            self._update_overall()
        elif kind == "file_resume":
            if self.running:
                if self.running.duration:
                    self.running.pct = min(d["at"] / self.running.duration * 100, 100)
                m.touch(self.running)
            self.transcript.add_meta(tr("Resuming at {format_clock}  ·  {count} segment{value} already saved").format(format_clock = core.format_clock(d['at']), count = d['count'], value = 's' if d['count'] != 1 else ''))
            for start, _end, text in d["tail"]:           # a little context from before the pause
                self.transcript.add_segment(start, text)
        elif kind == "file_note":
            self.transcript.add_meta(d["text"])
        elif kind == "device":
            if d["device"].startswith("online/"):
                _, service, model = d["device"].split("/", 2)
                self.engine_key = online.engine_key(service, model)
                self.transcript.add_meta(tr("Transcribing online with {name} ({model}): the audio is sent to {name}.")
                                         .format(name=online.name_of(service), model=model))
            elif d["device"].startswith("cpu"):
                self.engine_key = ""
                why = tr("  (the graphics card could not be used)") if d["note"] else ""
                self.transcript.add_meta(tr(d["note"]) if d["note"] in GRAPHICS_NOTES
                                         else tr("Using the processor{why}").format(why = why))
            elif d["device"].startswith("graphics/"):
                self.engine_key = ""
                self.transcript.add_meta(tr("Using the graphics chip ({name})").format(name=d["device"].split("/", 1)[1]))
            else:
                self.engine_key = ""
                self.transcript.add_meta(tr("Using the graphics card"))
        elif kind == "online_failed":
            self._online_failed = d
            self.transcript.add_result(d["message"], ok=False)
            self.status_label.setText(tr("Stopped: {name} couldn't be used").format(name=online.name_of(d["service"])))
        elif kind == "file_partial":
            it = m.find(d["media"])
            if it and d.get("resume_at") is not None:
                it.resume_at = d["resume_at"]
                it.resume_pct = min(it.resume_at / it.duration * 100, 100) if it.duration else 0.0
                self.paused = it
                m.touch(it)
            at = tr("  ·  paused at {format_clock}").format(format_clock = core.format_clock(d['resume_at'])) if d.get("resume_at") else ""
            self.transcript.add_meta(tr("Saved {count} segment{value}{at}").format(count = d['count'], value = 's' if d['count'] != 1 else '', at = at))
        elif kind == "file_error":
            it = m.find(d["media"])
            if it:
                it.status, it.note = ERROR, d["message"].splitlines()[0][:80]
                it.details = d.get("details") or d["message"]
                m.touch(it)
            self.transcript.add_result(f"{d['name']}: {d['message']}", ok=False)
            self.problem(tr("“{name}” couldn't be transcribed: {value}").format(name=d['name'], value=d['message'].splitlines()[0]),
                         d.get("details") or d["message"])
            self._update_overall()
        elif kind == "done":
            self.completed = not d["stopped"]
            took = core.format_duration(time.time() - self.t0)
            if d["stopped"]:
                p = self.paused
                if p is not None and p.resume_at is not None:
                    self.status_label.setText(tr("Paused at {time}  ·  {name}").format(time=core.format_clock(p.resume_at), name=p.path.name))
                elif self.downloading:
                    self.status_label.setText(tr("Download paused. Press Start to continue it from where it stopped."))
                    self.bar.setValue(0)
                else:
                    self.status_label.setText(tr("Stopped. Finished text was saved; press Start to continue."))
            else:
                failed = sum(it.status == ERROR and id(it) not in self._earlier for it in self.model.items)
                finished = tr("Finished in {took}").format(took=took)
                self.status_label.setText(f"{self._failed_text(failed)}  ·  {finished}" if failed else finished)
                self.bar.setValue(1000 if self.model.counts()[2] else 0)
                self._notify_done(d["succeeded"], took, failed)
            self.stats_label.setText("")

    # -- the assistant and problem reports ------------------------------------------- #
    # -- listening: from the live transcript, or a row's Listen button ------------- #
    def _on_live_line_clicked(self, media, start: float):
        it = self.model.find(media)
        if it is None or it.status != DONE or not it.outputs:
            if it is not None and it.status in (PENDING, RUNNING):
                self.toast.show_message(tr("You can listen and correct once this file is finished"))
            return
        self._listen(it.path, it.outputs, start)

    def _listen_queue_row(self, row: int):
        it = self.model.items[row]
        self._listen(it.path, it.outputs, None, select=lambda: self.queue.setCurrentIndex(self.model.index(row)))

    def _listen_history_row(self, row: int):
        e = self.history.model.entry_at(row)
        if e is not None:
            self._listen(e.media_path, e.outputs, None,
                         select=lambda: self.history.view.setCurrentIndex(self.history.model.index(row)))

    def _listen(self, media, outputs, start, select=None):
        """Open *media*'s transcript beside its recording and play (from *start*, or toggle)."""
        media = Path(media)
        if self.reviewing and self.shown and self.shown[0] == media:
            if start is None:
                self.review.toggle_play()
            else:
                self.review.play_from(start)
            return
        if select is not None:
            select()                       # selecting a finished row opens its transcript
        if not (self.reviewing and self.shown and self.shown[0] == media):
            if not self.show_transcript_of(media, outputs):
                return
        self.review.show_tab("transcript")
        self.review.play_from(start or 0.0)

    def _on_review_playing(self, playing: bool):
        media = self.shown[0] if (playing and self.shown) else None
        self.queue.playing_path = media
        self.history.view.playing_path = media
        self.queue.viewport().update()
        self.history.view.viewport().update()

    def _on_review_tab(self, tab: str):
        self.times_btn.setVisible(tab == "transcript")

    def _on_helper_status(self, text: str):
        if not self.runner.is_running() and text:
            self.status_label.setText(text)
        elif not self.runner.is_running() and not text:
            self._idle_status()

    def _on_assistant_result(self, media):
        self.review.results_changed(media)

    def report_problem(self, message: str = "", details: str = ""):
        names = []
        for it in self.model.items:
            names += [it.path.name, it.path.stem] + [Path(p).name for p in it.outputs]
        if self.shown:
            names += [self.shown[0].name, self.shown[0].stem] + [Path(p).name for p in self.shown[1]]
        ReportDialog(message, details, self.cfg, names, self).exec()

    def _report_selected(self):
        sel = self.queue.selected_items()
        if sel:
            it = sel[0]
            self.report_problem(tr("{name} couldn't be transcribed: {note}").format(name = it.path.name, note = it.note), it.details or it.note)

    def problem(self, message: str, details: str = "", settings: bool = False):
        """Something went wrong: say so in a small window that offers to report it."""
        popup = getattr(self, "_popup", None)
        if popup is None or not popup.isVisible():
            popup = self._popup = ProblemPopup(self.report_problem, self.open_settings, self)
        popup.add(message, details, settings)
        popup.show()
        popup.raise_()

    def _time_left(self, done: int, total: int) -> str:
        """How long the rest of a download takes at the speed of the last 20 seconds."""
        now = time.monotonic()
        self._arrived = [(t, b) for t, b in self._arrived if now - t < 20 and b <= done] + [(now, done)]
        t0, b0 = self._arrived[0]
        if now - t0 < 4 or done <= b0:
            return ""
        return core.format_duration(max(1, round((total - done) * (now - t0) / (done - b0))))

    def _offer_retry(self, message: str):
        """No internet or no space for a model: nothing is broken, so say what to do and try again."""
        box = self._retry_box = QMessageBox(QMessageBox.Information, tr("The model couldn't be downloaded"), message,
                                            QMessageBox.NoButton, self)
        again = box.addButton(tr("Try again"), QMessageBox.AcceptRole)
        box.addButton(tr("Close"), QMessageBox.RejectRole)
        box.setDefaultButton(again)
        box.setAttribute(Qt.WA_DeleteOnClose)
        again.clicked.connect(lambda: QTimer.singleShot(0, self.start))
        box.open()

    def opened_again(self, paths: list):
        """The app was started again, maybe with files ("Send to"): this window takes them."""
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        files = core.find_media_in(paths)
        if files:
            self._go(0)
            self.add_paths(files)

    def _tell_problem(self, message: str, details: str):
        self.problem(message, details)

    @staticmethod
    def _failed_text(n: int) -> str:
        return tr("1 file failed") if n == 1 else tr("{n} files failed").format(n=n)

    def _notify_done(self, count: int, took: str, failed: int = 0):
        if not count and (not failed or self.isActiveWindow()):     # in the window its row says so already
            return
        ready = [it for it in self.model.items if it.status == DONE and it.outputs and id(it) not in self._earlier]
        self.refresh_history()

        def show():
            self.opened_again([])
            self.close_settings()
            if not ready:
                self._go(0)
                return
            if len(ready) > 1:
                self.show_page(1)
            else:
                self.show_transcript_of(ready[0].path, ready[0].outputs)
        text = (tr("“{name}” is ready").format(name=ready[0].path.stem) if len(ready) == 1 else
                tr("{count} transcripts are ready").format(count=count)) + ("  ·  " + self._failed_text(failed) if failed else "")
        if not count:
            text = self._failed_text(failed)
        if self.isActiveWindow() or not self.cfg.notify:
            already = self.reviewing and ready and self.shown[0] == ready[0].path
            self.toast.show_message(text, "ok", 9000, (tr("Open"), show) if ready and not already else None)
            return
        if MAC:                                             # its Dock icon jumps once
            QApplication.alert(self)
        if self.background.tray:                            # its icon is there already
            self.background.notify(text, show)
            return
        tray = QSystemTrayIcon(icons.app_icon(), self)
        tray.show()
        tray.messageClicked.connect(show)
        tray.activated.connect(show)
        tray.showMessage(APP_NAME, text + "  ·  " + tr("Finished in {took}").format(took=took),
                         QSystemTrayIcon.Information, 6000)
        QTimer.singleShot(60000, tray.deleteLater)          # kept a while: the message can be clicked later

    # ================================================================= close == #
    def close(self) -> bool:
        """Really ends Transcriptor (to restart, for an update), also when closing the window only hides it."""
        self.background.leaving = True
        self.background.leaving = super().close()
        return self.background.leaving

    def close_window(self):
        """What the window's own close button does."""
        super().close()

    def closeEvent(self, e):
        if self.background.stays():
            e.ignore()
            self.review.player.pause()
            self._remember_window()
            self.hide()
            self.background.window_hidden()
            return
        if self.reviewing and not self.review.confirm_leave():
            e.ignore()
            return
        if self.recording.active or self.recording.saving:
            ok = QMessageBox.question(
                self, tr("Quit Transcriptor"),
                tr("Stop recording and quit?\nWhat was recorded is kept, and is added to the queue the next time you "
                   "open Transcriptor.")) == QMessageBox.Yes
            if not ok:
                e.ignore()
                return
        if self.runner.is_running():
            ok = QMessageBox.question(
                self, tr("Quit Transcriptor"),
                tr("A transcription is still running. Quit anyway?\nText finished so far is already saved as a .partial file.")) == QMessageBox.Yes
            if not ok:
                e.ignore()
                return
            self.runner.stop()
        elif self.links.busy and QMessageBox.question(
                self, tr("Quit Transcriptor"),
                tr("A video link is still being downloaded. Quit and cancel it?")) != QMessageBox.Yes:
            e.ignore()
            return
        self.background.close()
        self.library.stop()
        self.captions.close()
        self.recording.abandon()
        self.links.cancel_all()
        self.helper.stop()
        self.updater.stop()
        for worker in self._burning:
            worker.cancel.set()
        winfx.keep_awake(False)
        self._remember_window()
        e.accept()

    def _remember_window(self):
        g = self.normalGeometry() if self.isMaximized() else self.geometry()
        self.cfg.maximized = self.isMaximized()
        self.cfg.window = [g.x(), g.y(), g.width(), g.height()]
        self._remember_split()
        self.cfg.save()
