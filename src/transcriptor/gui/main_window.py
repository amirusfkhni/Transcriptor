"""The main window: layout, queue management and the run/stop workflow."""

import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, core
from ..config import AppConfig
from . import icons, winfx
from .queue import DONE, ERROR, FINISHED, PENDING, RUNNING, SKIPPED, QueueModel, QueueView
from .settings_panel import LANGUAGE_BY_CODE, SettingsPanel
from .theme import theme
from .transcript import TranscriptView
from .widgets import IconButton, Menu, Toast, label
from .worker import BatchRunner

MEDIA_FILTER = ("Audio and video files (" + " ".join(f"*{e}" for e in sorted(core.SUPPORTED_EXTENSIONS))
                + ");;All files (*)")


class Scrim(QWidget):
    """Dims the window behind the settings flyout; a click closes it."""

    def __init__(self, parent, on_click):
        super().__init__(parent)
        self._on_click = on_click
        self.hide()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 120 if theme.t.dark else 70))

    def mousePressEvent(self, _):
        self._on_click()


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
                   "Drop files or folders to add them")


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
        self.jobs = None
        self.running = None            # Item being transcribed
        self.loading = False
        self.completed = False
        self.t0 = self.file_t0 = 0.0
        self.last_out_dir = None
        self.paused = None             # item whose progress was saved by the last Stop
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

        self.settings_panel.load(cfg)
        self._update_summary()
        self._on_theme()
        if initial_paths:
            self.add_paths(initial_paths)
        self._refresh_counts()
        self._idle_status()

    # ================================================================ layout == #
    def _card(self):
        card = QFrame()
        card.setObjectName("Card")
        return card

    def _build(self):
        central = QWidget()
        central.setObjectName("Root")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(22, 14, 22, 20)
        root.setSpacing(14)

        # header
        head = QHBoxLayout()
        head.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(icons.app_icon().pixmap(QSize(30, 30)))
        head.addWidget(logo)
        head.addWidget(label(APP_NAME, "title"))
        head.addStretch()
        self.settings_btn = IconButton("", "sliders", variant="pill", tooltip="Settings  (Ctrl+,)",
                                       color="text2", size=18)
        self.settings_btn.clicked.connect(self.toggle_settings)
        head.addWidget(self.settings_btn)
        root.addLayout(head)

        # body: queue | transcript
        body = QHBoxLayout()
        body.setSpacing(16)
        root.addLayout(body, 1)
        body.addWidget(self._build_queue_card(), 2)
        body.addWidget(self._build_transcript_card(), 3)

        root.addWidget(self._build_footer())

        # overlays
        self.scrim = Scrim(central, self.close_settings)
        self.settings_panel = SettingsPanel(self.cfg, central)
        self.settings_panel.hide()
        shadow = QGraphicsDropShadowEffect(self.settings_panel)
        shadow.setBlurRadius(44)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 110))
        self.settings_panel.setGraphicsEffect(shadow)
        self.settings_panel.closed.connect(self.close_settings)
        self.settings_panel.changed.connect(self._on_settings_changed)
        self.settings_panel.theme_changed.connect(self._on_theme_choice)
        self.settings_panel.accent_changed.connect(self._on_accent_choice)
        self._flyout_anim = QPropertyAnimation(self.settings_panel, b"pos", self)
        self._flyout_anim.setDuration(220)
        self._flyout_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._flyout_anim.finished.connect(self._on_flyout_done)
        self._flyout_closing = False
        self.drop_overlay = DropOverlay(central)
        self.toast = Toast(central)

    def _build_queue_card(self):
        card = self._card()
        card.setMinimumWidth(340)
        col = QVBoxLayout(card)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(20, 16, 12, 8)
        head.setSpacing(10)
        head.addWidget(label("Queue", "heading"))
        self.count_label = label("", "muted")
        head.addWidget(self.count_label)
        head.addStretch()
        self.add_btn = IconButton("Add files", "plus", variant="primary", color="on_accent", size=16,
                                  tooltip="Add files  (Ctrl+O)")
        self.add_btn.setProperty("split", "left")
        self.add_btn.clicked.connect(self.add_files)
        self.add_more = IconButton("", "chevron-down", variant="primary", color="on_accent", size=14,
                                   tooltip="More ways to add")
        self.add_more.setProperty("split", "right")
        self.add_more.clicked.connect(self._show_add_menu)
        split = QHBoxLayout()
        split.setSpacing(1)
        split.addWidget(self.add_btn)
        split.addWidget(self.add_more)
        head.addLayout(split)
        self.more_btn = IconButton("", "more", variant="ghost", tooltip="More actions", color="text2", size=18)
        self.more_btn.clicked.connect(self._show_more_menu)
        head.addWidget(self.more_btn)
        col.addLayout(head)

        self.queue = QueueView()
        self.queue.setModel(self.model)
        self.queue.contextRequested.connect(self._show_item_menu)
        self.queue.deleteRequested.connect(self.remove_selected)
        col.addWidget(self.queue, 1)

        self.queue_hint = label("Drag to reorder  ·  right-click for more", "caption")
        self.queue_hint.setAlignment(Qt.AlignCenter)
        self.queue_hint.setContentsMargins(0, 4, 0, 12)
        col.addWidget(self.queue_hint)
        return card

    def _build_transcript_card(self):
        card = self._card()
        card.setMinimumWidth(420)
        col = QVBoxLayout(card)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(20, 16, 12, 4)
        head.setSpacing(10)
        head.addWidget(label("Live transcript", "heading"))
        self.file_label = label("", "muted")
        self.file_label.setMinimumWidth(10)
        head.addWidget(self.file_label, 1)
        self.copy_btn = IconButton("Copy", "copy", variant="ghost", tooltip="Copy the transcript",
                                   color="text2", size=16)
        self.copy_btn.clicked.connect(self.copy_transcript)
        head.addWidget(self.copy_btn)
        col.addLayout(head)
        self.transcript = TranscriptView()
        col.addWidget(self.transcript, 1)
        return card

    def _build_footer(self):
        foot = QFrame()
        foot.setObjectName("Footer")
        row = QHBoxLayout(foot)
        row.setContentsMargins(22, 14, 16, 14)
        row.setSpacing(12)

        info = QVBoxLayout()
        info.setSpacing(8)
        line = QHBoxLayout()
        self.status_label = label("", "status")
        self.stats_label = label("", "muted")
        line.addWidget(self.status_label, 1)
        line.addWidget(self.stats_label)
        info.addLayout(line)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        info.addWidget(self.bar)
        row.addLayout(info, 1)

        self.folder_btn = IconButton("Open folder", "folder", variant="ghost", color="text2",
                                     tooltip="Open the output folder")
        self.folder_btn.clicked.connect(self.open_output)
        row.addWidget(self.folder_btn)
        self.run_btn = IconButton("Start", "play", variant="primary", color="on_accent", size=16,
                                  tooltip="Start  (Ctrl+Enter)")
        self.run_btn.setMinimumSize(150, 44)
        self.run_btn.clicked.connect(self.on_run_clicked)
        row.addWidget(self.run_btn)
        return foot

    def _build_menus(self):
        self.add_menu = Menu(self)
        self.add_menu.add("Files…", self.add_files, "file-audio", "Ctrl+O")
        self.add_menu.add("Folder…", self.add_folder, "folder", "Ctrl+Shift+O")
        self.add_menu.add("Folder with subfolders…", self.add_folder_recursive, "folder-tree", "Ctrl+Shift+S")

        self.more_menu = Menu(self)
        self.more_menu.add("Select all", self.queue.selectAll, "check", "Ctrl+A")
        self.more_menu.add("Remove selected", self.remove_selected, "trash", "Del")
        self.more_menu.add("Clear finished", self.clear_finished, "check")
        self.more_menu.add("Clear all", self.clear_all, "close")

        self.item_menu = Menu(self)
        self.act_next = self.item_menu.add("Run next", lambda: self._move("top"), "to-top")
        self.act_up = self.item_menu.add("Move up", lambda: self._move("up"), "arrow-up", "Ctrl+Up")
        self.act_down = self.item_menu.add("Move down", lambda: self._move("down"), "arrow-down", "Ctrl+Down")
        self.act_last = self.item_menu.add("Run last", lambda: self._move("bottom"), "to-bottom")
        self.item_menu.addSeparator()
        self.act_restart = self.item_menu.add("Restart from the beginning", self.restart_selected, "restart")
        self.item_menu.add("Show in folder", self.show_in_folder, "folder")
        self.item_menu.add("Remove", self.remove_selected, "trash", "Del")

    def _build_shortcuts(self):
        def sc(keys, fn):
            QShortcut(QKeySequence(keys), self, activated=fn)
        sc("Ctrl+O", self.add_files)
        sc("Ctrl+Shift+O", self.add_folder)
        sc("Ctrl+Shift+S", self.add_folder_recursive)
        sc("Ctrl+,", self.toggle_settings)
        sc("Ctrl+Return", self.on_run_clicked)
        sc("Ctrl+Enter", self.on_run_clicked)
        sc("Ctrl+Up", lambda: self._move("up"))
        sc("Ctrl+Down", lambda: self._move("down"))
        sc("Escape", self.close_settings)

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

    def showEvent(self, e):
        super().showEvent(e)
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)
        self.queue.setFocus()

    # ============================================================== settings == #
    def toggle_settings(self):
        self.close_settings() if self.settings_panel.isVisible() else self.open_settings()

    def open_settings(self):
        central = self.centralWidget()
        panel = self.settings_panel
        self.scrim.setGeometry(central.rect())
        self.scrim.show()
        self.scrim.raise_()
        h = central.height() - 24
        panel.setFixedHeight(h)
        end = QPoint(central.width() - panel.width() - 12, 12)
        panel.move(central.width(), 12)
        panel.show()
        panel.raise_()
        self._flyout_closing = False
        self._flyout_anim.stop()
        self._flyout_anim.setStartValue(QPoint(central.width(), 12))
        self._flyout_anim.setEndValue(end)
        self._flyout_anim.start()

    def close_settings(self):
        panel = self.settings_panel
        if not panel.isVisible():
            return
        self.scrim.hide()
        self._flyout_closing = True
        self._flyout_anim.stop()
        self._flyout_anim.setStartValue(panel.pos())
        self._flyout_anim.setEndValue(QPoint(self.centralWidget().width(), 12))
        self._flyout_anim.start()
        self.cfg.save()

    def _on_flyout_done(self):
        if self._flyout_closing:
            self.settings_panel.hide()

    def _on_settings_changed(self):
        self._attach_resume()
        self._update_summary()
        self.cfg.save()

    def _update_summary(self):
        self.settings_btn.setText(self.settings_panel.summary)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        central = self.centralWidget()
        if central is None:
            return
        self.scrim.setGeometry(central.rect())
        self.drop_overlay.setGeometry(central.rect())
        if self.settings_panel.isVisible() and self._flyout_anim.state() != QPropertyAnimation.Running:
            self.settings_panel.setFixedHeight(central.height() - 24)
            self.settings_panel.move(central.width() - self.settings_panel.width() - 12, 12)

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
            p = Path(url.toLocalFile())
            if p.is_dir():
                found += core.find_media_files_recursive(p, skip_transcribed=False)
            elif core.is_media(p):
                found.append(p)
        if found:
            self.add_paths(found)
        else:
            self.toast.show_message("No supported audio or video files in that drop", "error")

    # ================================================================== queue == #
    def add_paths(self, paths):
        added = self.model.add_paths(paths)
        self._attach_resume()
        paused = len(self._paused_items())
        if added:
            note = f"  ({paused} will resume where it stopped)" if paused else ""
            self.toast.show_message(f"Added {added} file{'s' if added != 1 else ''}{note}", "ok")
        if not self.runner.is_running():
            self._idle_status()
        else:
            self._update_overall()
        return added

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add audio or video files", "", MEDIA_FILTER)
        if files:
            self.add_paths(files)

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Add a folder of media files")
        if folder:
            found = core.find_media_files(Path(folder))
            if found:
                self.add_paths(found)
            else:
                self.toast.show_message("No supported media files in that folder", "error")

    def add_folder_recursive(self):
        folder = QFileDialog.getExistingDirectory(self, "Add a folder and all its subfolders")
        if not folder:
            return
        out = Path(self.cfg.out_dir) if self.cfg.out_dir and Path(self.cfg.out_dir).is_dir() else None
        everything = core.find_media_files_recursive(Path(folder), out, skip_transcribed=False)
        todo = core.find_media_files_recursive(Path(folder), out, skip_transcribed=True)
        if not everything:
            self.toast.show_message("No supported media files found", "error")
        elif not todo:
            self.toast.show_message(f"All {len(everything)} files already have transcripts", "info")
        else:
            self.add_paths(todo)
            if len(everything) > len(todo):
                self.transcript.add_meta(f"Scanned '{Path(folder).name}': {len(todo)} new, "
                                         f"{len(everything) - len(todo)} already transcribed")

    def remove_selected(self):
        self._remove(self.queue.selected_items())

    def _remove(self, victims):
        if not victims:
            return
        for it in victims:
            if it.status == RUNNING and self.jobs is not None:
                self.jobs.cancel(it.path)          # abort it; finished text stays in .partial
        self.model.remove(victims)
        if self.runner.is_running():
            self.transcript.add_meta(f"Removed {len(victims)} file(s)")
            self._update_overall()
        else:
            self._idle_status()

    def clear_finished(self):
        self._remove([it for it in self.model.items if it.status in FINISHED])

    def clear_all(self):
        if self.runner.is_running() and self.model.items and QMessageBox.question(
                self, "Clear all", "Remove every file, including the one being transcribed?"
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
        sel = self.queue.selectionModel()
        sel.clearSelection()
        for it in items:
            idx = self.model.index_of(it)
            if idx.isValid():
                sel.select(idx, sel.SelectionFlag.Select)

    def _show_add_menu(self):
        self.add_menu.exec(self.add_btn.mapToGlobal(QPoint(0, self.add_btn.height() + 4)))

    def _show_more_menu(self):
        self.more_menu.exec(self.more_btn.mapToGlobal(QPoint(self.more_btn.width() - 180,
                                                             self.more_btn.height() + 4)))

    def _show_item_menu(self, global_pos):
        pending = any(it.status == PENDING for it in self.queue.selected_items())
        for act in (self.act_next, self.act_up, self.act_down, self.act_last):
            act.setEnabled(pending)
        self.act_restart.setEnabled(any(it.resume_at and it.status == PENDING
                                        for it in self.queue.selected_items()))
        self.item_menu.exec(global_pos)

    def show_in_folder(self):
        sel = self.queue.selected_items()
        if not sel:
            return
        path = sel[0].path
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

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
            self.toast.show_message(f"{n} file{'s' if n != 1 else ''} will start from the beginning", "info")

    def _update_run_label(self, force=False):
        """The main button says Resume when there is saved progress to continue."""
        if self.runner.is_running() and not force:
            return
        paused = bool(self._paused_items())
        self.run_btn.setText("Resume" if paused else "Start")
        self.run_btn.setToolTip(("Continue where it stopped" if paused else "Start") + "  (Ctrl+Enter)")

    def _sync_queue(self):
        if self.jobs is not None:
            self.jobs.set_pending(self.model.pending_paths())

    def _refresh_counts(self):
        total, done, _ = self.model.counts()
        if not total:
            self.count_label.setText("")
        elif done:
            self.count_label.setText(f"{done} of {total} done")
        else:
            self.count_label.setText(f"{total} file{'s' if total != 1 else ''}")
        self.queue_hint.setVisible(total > 1)
        self._update_run_label()

    def copy_transcript(self):
        text = self.transcript.plain()
        if text:
            QGuiApplication.clipboard().setText(text)
            self.toast.show_message("Transcript copied to the clipboard", "ok")
        else:
            self.toast.show_message("Nothing to copy yet", "info")

    def open_output(self):
        folder = self.last_out_dir or (Path(self.cfg.out_dir) if self.cfg.out_dir else None) or (
            self.model.items[0].path.parent if self.model.items else None)
        if folder and Path(folder).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        else:
            self.toast.show_message("There is no output folder to open yet", "info")

    # ================================================================== run == #
    def on_run_clicked(self):
        if self.runner.is_running():
            self.stop()
        else:
            self.start()

    def start(self):
        if not self.model.items:
            self.toast.show_message("Add at least one audio or video file first", "info")
            return
        if self.cfg.out_dir and not Path(self.cfg.out_dir).is_dir():
            self.toast.show_message("The output folder no longer exists - choose another in Settings", "error", 4200)
            return
        self.cfg.save()
        self.last_out_dir = Path(self.cfg.out_dir) if self.cfg.out_dir else self.model.items[0].path.parent
        self.model.reset_all()
        self._attach_resume()
        self.transcript.clear_all()
        self.t0 = time.time()
        self._launch()

    def _launch(self):
        self.completed = False
        self.loading = False
        self.paused = None
        self.jobs = core.JobQueue(self.model.pending_paths())
        self.settings_panel.set_locked(True)
        self.run_btn.setProperty("variant", "danger")
        self.run_btn.setText("Stop")
        self.run_btn.setEnabled(True)
        self.run_btn.set_icon_name("stop", "#FFFFFF")
        self.run_btn.setToolTip("Stop  (Ctrl+Enter) - finished text is kept")
        self.run_btn.style().unpolish(self.run_btn)
        self.run_btn.style().polish(self.run_btn)
        self.queue.set_spinning(True)
        self._update_overall()
        self.runner.start(self.cfg.to_core(), self.jobs)

    def stop(self):
        self.runner.stop()
        self.run_btn.setEnabled(False)
        self.run_btn.setText("Stopping…")
        self.status_label.setText("Stopping… finished text is kept")

    def on_finished(self):
        self.jobs = self.running = None
        for it in self.model.items:
            if it.status == RUNNING:
                it.reset()
        self.model.refresh_all()
        if self.completed and any(it.status == PENDING for it in self.model.items):
            self._launch()                        # a file arrived in the last instant
            return
        self.settings_panel.set_locked(False)
        self.run_btn.setProperty("variant", "primary")
        self.run_btn.setEnabled(True)
        self.run_btn.set_icon_name("play", "on_accent")
        self._update_run_label(force=True)
        self.run_btn.style().unpolish(self.run_btn)
        self.run_btn.style().polish(self.run_btn)
        self.queue.set_spinning(False)
        self.file_label.setText("")
        self.setWindowTitle(APP_NAME)
        self._update_overall()

    # ============================================================ run events == #
    def _fraction(self) -> float:
        total, _, finished = self.model.counts()
        if not total:
            return 0.0
        cur = self.running.pct / 100 if self.running in self.model.items else 0.0
        return (finished + cur) / total

    def _update_overall(self):
        frac = self._fraction()
        self.bar.setValue(int(frac * 1000))
        if not self.runner.is_running():
            return
        total, _, finished = self.model.counts()
        if self.loading:
            self.status_label.setText("Loading the model…")
        elif self.running in self.model.items:
            self.status_label.setText(f"Transcribing {min(finished + 1, total)} of {total}"
                                      f"  ·  {self.running.path.name}")
        if frac > 0.02:
            eta = core.format_duration((time.time() - self.t0) * (1 - frac) / frac)
            self.stats_label.setText(f"{frac * 100:.0f}%   ·   about {eta} left")
        else:
            self.stats_label.setText(f"{frac * 100:.0f}%")
        self.setWindowTitle(f"{frac * 100:.0f}%  ·  {APP_NAME}")

    def _idle_status(self):
        n = len(self.model.items)
        paused = len(self._paused_items())
        extra = f"  ·  {paused} paused, will resume" if paused else ""
        self.status_label.setText(f"{n} file{'s' if n != 1 else ''} ready{extra}" if n else "Add files to begin")
        self.stats_label.setText("")
        self.bar.setValue(0)

    def on_event(self, kind: str, d: dict):
        m = self.model
        if kind == "loading":
            self.loading = True
            self.transcript.add_meta(f"Loading the '{d['model']}' model (first use downloads it)…")
            self._update_overall()
        elif kind == "nothing":
            self.transcript.add_meta("Nothing to do: every file already has a transcript.")
            self.status_label.setText("Nothing to do")
        elif kind == "fatal":
            self.transcript.add_result(d["message"], ok=False)
            QMessageBox.critical(self, APP_NAME, d["message"])
            self.status_label.setText("Failed")
        elif kind == "file_start":
            self.loading = False
            self.file_t0 = time.time()
            self.running = m.find(d["media"])
            if self.running:
                self.running.status, self.running.pct = RUNNING, 0.0
                m.touch(self.running)
                self.queue.scroll_to_item(self.running)
            self.file_label.setText(d["name"])
            self.transcript.add_meta(d["name"])
            self._update_overall()
        elif kind == "info":
            if self.running:
                self.running.duration = d["duration"]
                m.touch(self.running)
            lang = LANGUAGE_BY_CODE.get(d["language"], d["language"])
            self.transcript.add_meta(f"{lang} ({d['probability']:.0%})  ·  "
                                     f"{core.format_duration(d['duration'])}")
        elif kind == "segment":
            if self.running:
                self.running.pct = d["pct"]
                m.touch(self.running)
            if d["text"]:
                self.transcript.add_segment(d["start"], d["text"])
            self._update_overall()
        elif kind == "file_done":
            it = m.find(d["media"])
            if it:
                it.status, it.pct, it.took = DONE, 100.0, time.time() - self.file_t0
                it.resume_at, it.resume_pct = None, 0.0
                m.touch(it)
            self.transcript.add_result(f"Saved {d['path'].name}", ok=True)
            self._update_overall()
        elif kind == "file_skipped":
            it = m.find(d["media"])
            if it:
                it.status, it.note = SKIPPED, d["reason"]
                m.touch(it)
            self.transcript.add_meta(f"Skipped {d['media'].name}: {d['reason']}")
            self._update_overall()
        elif kind == "file_cancelled":
            self.transcript.add_meta(f"Stopped {d['media'].name} (removed)"
                                     + (f"  -  kept {d['count']} segment(s)" if d["count"] else ""))
            self.running = None
            self._update_overall()
        elif kind == "file_resume":
            if self.running:
                if self.running.duration:
                    self.running.pct = min(d["at"] / self.running.duration * 100, 100)
                m.touch(self.running)
            self.transcript.add_meta(f"Resuming at {core.format_clock(d['at'])}  ·  "
                                     f"{d['count']} segment{'s' if d['count'] != 1 else ''} already saved")
            for start, _end, text in d["tail"]:           # a little context from before the pause
                self.transcript.add_segment(start, text)
        elif kind == "file_note":
            self.transcript.add_meta(d["text"])
        elif kind == "device":
            if d["device"].startswith("cpu"):
                why = "  (the graphics card could not be used)" if d["note"] else ""
                self.transcript.add_meta(f"Using the processor{why}")
            else:
                self.transcript.add_meta("Using the graphics card")
        elif kind == "file_partial":
            it = m.find(d["media"])
            if it and d.get("resume_at") is not None:
                it.resume_at = d["resume_at"]
                it.resume_pct = min(it.resume_at / it.duration * 100, 100) if it.duration else 0.0
                self.paused = it
                m.touch(it)
            at = f"  ·  paused at {core.format_clock(d['resume_at'])}" if d.get("resume_at") else ""
            self.transcript.add_meta(f"Saved {d['count']} segment{'s' if d['count'] != 1 else ''}{at}")
        elif kind == "file_error":
            it = m.find(d["media"])
            if it:
                it.status, it.note = ERROR, d["message"].splitlines()[0][:80]
                m.touch(it)
            self.transcript.add_result(f"{d['name']}: {d['message']}", ok=False)
            self._update_overall()
        elif kind == "done":
            self.completed = not d["stopped"]
            took = core.format_duration(time.time() - self.t0)
            if d["stopped"]:
                p = self.paused
                if p is not None and p.resume_at is not None:
                    self.status_label.setText(f"Paused at {core.format_clock(p.resume_at)} in "
                                              f"{p.path.name}. Press Resume to continue from there.")
                else:
                    self.status_label.setText("Stopped. Finished text was saved; press Start to continue.")
            else:
                self.status_label.setText(f"Finished in {took}")
                self.bar.setValue(1000 if self.model.counts()[2] else 0)
                self._notify_done(d["succeeded"], took)
            self.stats_label.setText("")

    def _notify_done(self, count: int, took: str):
        if self.isActiveWindow() or not count:
            return
        tray = QSystemTrayIcon(icons.app_icon(), self)
        tray.show()
        tray.showMessage(APP_NAME, f"Finished {count} file{'s' if count != 1 else ''} in {took}.",
                         QSystemTrayIcon.Information, 6000)
        QTimer.singleShot(9000, tray.hide)

    # ================================================================= close == #
    def closeEvent(self, e):
        if self.runner.is_running():
            ok = QMessageBox.question(
                self, "Quit Transcriptor",
                "A transcription is still running. Quit anyway?\n"
                "Text finished so far is already saved as a .partial file.") == QMessageBox.Yes
            if not ok:
                e.ignore()
                return
            self.runner.stop()
        g = self.geometry()
        self.cfg.window = [g.x(), g.y(), g.width(), g.height()]
        self.cfg.save()
        e.accept()
