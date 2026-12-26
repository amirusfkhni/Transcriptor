"""New versions in the window: the notice, what's new, and the update itself, one click away."""

import threading
import time
import traceback

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QTextBrowser,
    QVBoxLayout,
)

from .. import __version__, core, updates
from ..i18n import tr
from . import icons, winfx
from .assistant_view import tidy
from .theme import theme
from .widgets import IconButton, label


class NewsDialog(QDialog):
    """What changed, in the words of the release notes."""

    def __init__(self, title: str, notes: str, page: str, parent=None, update=None):
        super().__init__(parent)
        self.setWindowTitle(tr("What's new"))
        self.resize(620, 520)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)
        root.addWidget(label(title, "title"))
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        self.text.setMarkdown(notes or tr("The list of changes is on the download page."))
        tidy(self.text.document(), 14)
        root.addWidget(self.text, 1)
        foot = QHBoxLayout()
        more = IconButton(tr("Open the download page"), "link", variant="ghost", color="text2", size=15)
        more.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(page)))
        foot.addWidget(more)
        foot.addStretch()
        close = IconButton(tr("Close"))
        close.clicked.connect(self.reject)
        foot.addWidget(close)
        if update:
            go = IconButton(tr("Update"), "download", variant="primary", color="on_accent", size=14)
            go.setDefault(True)
            go.clicked.connect(lambda: (self.accept(), update()))
            foot.addWidget(go)
        root.addLayout(foot)

    def showEvent(self, e):
        super().showEvent(e)
        winfx.style_titlebar(self, theme.dark, theme.t.window, theme.t.text)


class UpdateBar(QFrame):
    """A quiet line under the page: a new version is out, how far its download is, or what went wrong."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ReviewBanner")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 8, 8, 8)
        row.setSpacing(8)
        self.icon = QLabel()
        row.addWidget(self.icon)
        self.text = label("", "", wrap=True)
        row.addWidget(self.text, 1)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(160, 6)
        self.progress.setAccessibleName(tr("Update progress"))
        row.addWidget(self.progress)
        self.news = IconButton(tr("What's new"), variant="link")
        self.skip = IconButton(tr("Skip this version"), variant="link")
        self.later = IconButton(tr("Not now"), variant="link")
        self.page = IconButton(tr("Download page"), variant="link")
        self.go = IconButton(tr("Update"), "download", variant="primary", color="on_accent", size=14)
        for button in (self.news, self.skip, self.page, self.later, self.go):
            row.addWidget(button)
        self.hide()
        theme.changed.connect(self._draw)
        self._draw()

    def _draw(self):
        self.icon.setPixmap(icons.pixmap("sparkle", theme.t.accent, 17))

    def say(self, text: str, *buttons, go: str = "", later: str = "", progress: float | None = None, tip: str = ""):
        """Show *text* with just these buttons."""
        self.text.setText(text)
        self.text.setToolTip(tip)
        for button in (self.news, self.skip, self.page):
            button.setVisible(button in buttons)
        self.later.setVisible(bool(later))
        self.later.setText(later)
        self.go.setVisible(bool(go))
        self.go.setText(go)
        self.progress.setVisible(progress is not None)
        self.progress.setValue(int((progress or 0) * 1000))
        self.show()


class Updater(QObject):
    """Looks for new versions while the app is open, and updates it when the user says so."""
    checked = Signal(str)                      # how a check asked for in Settings went
    _found = Signal(object, str, bool)         # release (or None), problem, asked for
    _moved = Signal(float)
    _ready = Signal(object, str, str)          # what install() needs (or None), problem, details

    def __init__(self, window, bar: UpdateBar, busy):
        super().__init__(window)
        self.window, self.bar, self.busy, self.cfg = window, bar, busy, window.cfg
        self.release, self.ready, self.checking = None, None, False
        self.cancel = threading.Event()
        self.working = False
        self._found.connect(self._on_found)
        self._moved.connect(self._on_moved)
        self._ready.connect(self._on_ready)
        bar.go.clicked.connect(self._go)
        bar.later.clicked.connect(self._later)
        bar.skip.clicked.connect(self._skip)
        bar.news.clicked.connect(self.show_news)
        bar.page.clicked.connect(self.open_page)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.start(updates.HOUR * 1000)
        QTimer.singleShot(4000, self, self.start)

    # -- looking ---------------------------------------------------------------------- #
    def start(self):
        """Once the window is up: say how the last update went, clear up after it, and look for the next."""
        before, wanted = self.cfg.last_version, self.cfg.updating_to
        if before != __version__ or wanted:
            self.cfg.last_version, self.cfg.updating_to = __version__, ""
            self.cfg.save()
        threading.Thread(target=self._tidy, name="tidy", daemon=True).start()
        if wanted and updates.newer(wanted):
            self.release = updates.Release(wanted)
            self.bar.say(tr("The update to version {version} didn't finish, so you still have {current}.").format(
                version=wanted, current=__version__), self.bar.page, later=tr("Close"), go=tr("Try again"))
            return
        if before and updates.newer(__version__, before):
            self.window.toast.show_message(tr("Transcriptor is now version {version}").format(version=__version__), "ok",
                                           9000, (tr("What's new"), self.open_page))
        self.check(every=updates.HOUR)

    @staticmethod
    def _tidy():
        try:
            updates.tidy()
        except OSError:
            pass

    def check(self, force: bool = False, every: float = updates.EVERY):
        """Ask GitHub in the background. *force*: the user asked, so the answer is always said."""
        if self.working or self.ready or self.checking or not (
                force or (self.cfg.check_updates and updates.due(self.cfg.last_update_check, every=every))):
            if force:
                self.checked.emit(tr("An update is on its way.") if self.working else "")
            return
        self.checking = True

        def ask():
            try:
                self._found.emit(updates.latest(), "", force)
            except OSError:
                self._found.emit(None, tr("Couldn't reach GitHub. Check your internet connection."), force)
            except RuntimeError:                       # the window is gone
                pass
        threading.Thread(target=ask, name="update check", daemon=True).start()

    def _on_found(self, release, problem: str, asked: bool):
        self.checking = False
        if problem:                                    # quietly tried again within the hour
            if asked:
                self.checked.emit(problem)
            return
        self.cfg.last_update_check = time.time()
        self.cfg.save()
        if release is None or not updates.newer(release.version):
            if asked:
                self.checked.emit(tr("You have the newest version, {version}.").format(version=__version__))
            return
        if asked:
            self.checked.emit(tr("Version {version} is available.").format(version=release.version))
        if asked or release.version != self.cfg.skipped_version:
            self.release = release
            self.offer()
            if self.window.background.tray and not self.window.isVisible():     # only its icon is on screen (Settings › Calls and dictation)
                self.window.background.notify(tr("Version {version} is available. Open Transcriptor to update.").format(
                    version=release.version))

    def offer(self):
        r = self.release
        self.bar.say(tr("Version {version} is available").format(version=r.version), self.bar.news, self.bar.skip,
                     later=tr("Not now"), go=tr("Update") if r.installable else tr("Download"),
                     tip=tr("You have {version__}. Your settings, Library and models are kept when you update.").format(
                         version__=__version__))

    def show_news(self):
        r = self.release
        go = self._go if r.installable and not self.working and not self.ready else None
        NewsDialog(tr("What's new in version {version}").format(version=r.version), r.notes, r.page, self.window, go).exec()

    def open_page(self):
        QDesktopServices.openUrl(QUrl(self.release.page if self.release else updates.PAGE))

    # -- updating ----------------------------------------------------------------------- #
    def _go(self):
        if self.ready:
            self.install()
        elif self.release and not self.release.url and not self.release.notes and updates.kind():
            self.bar.hide()                            # "Try again" after a failed update: look it up first
            self.check(force=True)
        elif not self.release.installable:
            self.open_page()
            self.bar.hide()
        elif not self.working:
            self._download()

    def _download(self):
        self.working = True
        self.cancel = cancel = threading.Event()
        release, last = self.release, [0.0]
        self._on_moved(0.0)

        def moved(fraction):
            if fraction >= 1 or fraction - last[0] >= 0.004 or fraction < last[0]:
                last[0] = fraction
                self._moved.emit(fraction)

        def work():
            try:
                file = updates.download(release, moved, cancel)
                self._moved.emit(1.0)
                ready = updates.prepare(file, release.version)
                if cancel.is_set():
                    raise core.StopTranscription
                self._ready.emit(ready, "", "")
            except core.StopTranscription:
                self._ready.emit(None, "", "")
            except updates.UpdateError as exc:
                self._ready.emit(None, str(exc), traceback.format_exc())
            except Exception as exc:
                self._ready.emit(None, tr("The update couldn't be fetched: {exc}").format(exc=exc), traceback.format_exc())
        threading.Thread(target=work, name="update", daemon=True).start()

    def _on_moved(self, fraction: float):
        if not self.working:
            return
        version = self.release.version
        text = (tr("Preparing version {version}…").format(version=version) if fraction >= 1 else
                tr("Downloading version {version}… {percent}%").format(version=version, percent=int(fraction * 100)))
        self.bar.say(text, later=tr("Cancel"), progress=fraction)

    def _on_ready(self, ready, problem: str, details: str):
        self.working = False
        if problem:
            traceback_line = details.strip().splitlines()[-1] if details else ""
            print(f"update: {problem} {traceback_line}")
            self.bar.say(problem, self.bar.page, later=tr("Close"), go=tr("Try again"), tip=traceback_line)
        elif ready is None:                            # cancelled: what has arrived is kept for the next try
            self.bar.hide()
        else:
            self.ready = ready
            if self.busy() or QApplication.activeModalWidget():
                self.bar.say(tr("Version {version} is ready. Finish what you're doing, then restart Transcriptor to "
                                "update it.").format(version=self.release.version), self.bar.news,
                             later=tr("Not now"), go=tr("Restart and update"))
            else:
                self.install()

    def install(self):
        """Close the app (it asks first if something is unfinished) and let the new version take over."""
        app = QApplication.instance()
        quits = app.quitOnLastWindowClosed()
        app.setQuitOnLastWindowClosed(False)
        if not self.window.close():
            app.setQuitOnLastWindowClosed(quits)
            return
        self.cfg.updating_to = self.release.version
        self.cfg.save()
        try:
            updates.install(self.ready)
        except OSError:
            traceback.print_exc()
            self.window.start_again()                  # open as it was; it says that the update didn't finish
        app.quit()

    def _later(self):
        if self.working:
            self.cancel.set()
        self.bar.hide()

    def _skip(self):
        self.cfg.skipped_version = self.release.version
        self.cfg.save()
        self.bar.hide()

    def stop(self):
        self.cancel.set()
        self.timer.stop()
