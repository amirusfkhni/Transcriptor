"""The menu bar at the top of a Mac's screen, where Mac users look for everything an app can do."""

from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QLineEdit, QMenuBar, QPlainTextEdit, QTextEdit

from .. import REPO_URL
from ..i18n import keys, tr

GUIDE_URL = REPO_URL + "/blob/main/docs/guide.md"
_EDIT = {"cut": Qt.Key_X, "copy": Qt.Key_C, "paste": Qt.Key_V, "selectAll": Qt.Key_A}


def _typing(widget) -> bool:
    return isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit)) and not widget.isReadOnly()


class MenuBar(QMenuBar):
    """*wanted*: the window's shortcuts, {keys: action}. The ones shown here are taken out of it: the
    same keys in two places would work in neither."""

    def __init__(self, window, wanted: dict):
        super().__init__(window)
        self.window_ = window

        def add(menu, text, fn, shortcut="", role=QAction.MenuRole.NoRole):
            act = QAction(text, self)
            act.setMenuRole(role)
            if shortcut:
                act.setShortcut(QKeySequence(keys(shortcut)))
            act.triggered.connect(lambda _=False: fn())
            menu.addAction(act)
            return act

        def take(menu, text, shortcut, role=QAction.MenuRole.NoRole):
            return add(menu, text, wanted.pop(shortcut), shortcut, role)

        file = self.addMenu(tr("File"))
        take(file, tr("Add Files…"), "Ctrl+O")
        take(file, tr("Add Folder…"), "Ctrl+Shift+O")
        take(file, tr("Add Folder with Subfolders…"), "Ctrl+Shift+S")
        take(file, tr("Add Video Link…"), "Ctrl+L")
        file.addSeparator()
        take(file, tr("Record…"), "Ctrl+Shift+R")
        take(file, tr("Mark This Moment"), "Ctrl+M")
        file.addSeparator()
        take(file, tr("Start or Stop"), "Ctrl+Return")
        take(file, tr("Export…"), "Ctrl+E")
        add(file, tr("Convert a Transcript or Subtitle File…"), window.convert_file)
        file.addSeparator()
        add(file, tr("Close Window"), window.close_window, "Ctrl+W")
        # macOS moves these two to the Transcriptor menu
        take(file, tr("Settings…"), "Ctrl+,", QAction.MenuRole.PreferencesRole)
        add(file, tr("About Transcriptor"), lambda: window.open_settings("about"), role=QAction.MenuRole.AboutRole)

        edit = self.addMenu(tr("Edit"))
        add(edit, tr("Undo"), lambda: self._history("undo"), "Ctrl+Z")
        add(edit, tr("Redo"), lambda: self._history("redo"), "Ctrl+Y")
        edit.addSeparator()
        self._paste_files = wanted.pop("Ctrl+V")
        for name, text, shortcut in (("cut", tr("Cut"), "Ctrl+X"), ("copy", tr("Copy"), "Ctrl+C"),
                                     ("paste", tr("Paste"), "Ctrl+V"), ("selectAll", tr("Select All"), "Ctrl+A")):
            add(edit, text, lambda n=name: self._edit(n), shortcut)
        edit.addSeparator()
        take(edit, tr("Find…"), "Ctrl+F")
        take(edit, tr("Find Next"), "F3")
        take(edit, tr("Find Previous"), "Shift+F3")
        take(edit, tr("Find and Replace…"), "Ctrl+R")

        view = self.addMenu(tr("View"))
        add(view, tr("Transcribe"), lambda: window._go(0))
        take(view, tr("Library"), "Ctrl+H")
        add(view, tr("Ask"), window._go_ask)
        view.addSeparator()
        take(view, tr("Larger Text"), "Ctrl++")
        take(view, tr("Smaller Text"), "Ctrl+-")
        take(view, tr("Default Text Size"), "Ctrl+0")
        view.addSeparator()

        win = self.addMenu(tr("Window"))
        add(win, tr("Minimise"), window.showMinimized).setShortcut(QKeySequence("Ctrl+M"))
        add(win, tr("Zoom"), lambda: window.showNormal() if window.isMaximized() else window.showMaximized())

        help_ = self.addMenu(tr("Help"))
        add(help_, tr("Transcriptor Guide"), lambda: QDesktopServices.openUrl(QUrl(GUIDE_URL)))
        take(help_, tr("Keyboard Shortcuts"), "F1")
        add(help_, tr("Report a Problem…"), lambda: window.report_problem())

    def _history(self, what: str):
        focus = QApplication.focusWidget()
        if _typing(focus):
            getattr(focus, what)()
        elif self.window_.reviewing:
            getattr(self.window_.review, what)()

    def _edit(self, what: str):
        focus = QApplication.focusWidget()
        if what == "paste" and not _typing(focus):
            self._paste_files()
        elif hasattr(focus, what):
            getattr(focus, what)()
        elif focus is not None:                          # a list handles the keys itself
            for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QApplication.sendEvent(focus, QKeyEvent(kind, _EDIT[what], Qt.ControlModifier))
