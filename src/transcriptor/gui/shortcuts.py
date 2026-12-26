"""Every keyboard shortcut on one page (F1)."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QVBoxLayout

from ..i18n import keys_label, tr
from .widgets import IconButton, label

GROUPS = [
    (tr("Anywhere"), [
        ("Ctrl+O", tr("Add files")), ("Ctrl+Shift+O", tr("Add a folder")),
        ("Ctrl+Shift+S", tr("Add a folder with its subfolders")), ("Ctrl+L", tr("Add a video link")),
        ("Ctrl+Shift+R", tr("Record")), ("Ctrl+M", tr("Mark this moment while recording")),
        ("Ctrl+Enter", tr("Start or stop")), ("Ctrl+H", tr("Library")), ("Ctrl+,", tr("Settings")),
        ("Ctrl+V", tr("Add copied files or a copied link")), ("Esc", tr("Go back")),
        ("Ctrl+Up  Ctrl+Down", tr("Move in the queue")), ("Del", tr("Remove from the list")), ("F1", tr("This page"))]),
    (tr("Reading and listening"), [
        ("Space", tr("Play or pause")), ("Ctrl+Space", tr("Play or pause while typing")),
        ("↑  ↓", tr("Move between lines")), ("M", tr("Mark this moment")), ("H", tr("Highlight the selected lines")),
        ("Ctrl+F", tr("Find")), ("F3  Shift+F3", tr("Find the next or the previous one")),
        ("Ctrl++  Ctrl+−", tr("Larger or smaller text"))]),
    (tr("Correcting"), [
        ("Enter", tr("Correct the line, and keep the change")), ("Tab", tr("Keep it and go to the next line")),
        ("Esc", tr("Leave the line as it was")), ("Ctrl+R", tr("Find and replace")), ("Ctrl+S", tr("Save")),
        ("Ctrl+Z  Ctrl+Y", tr("Undo, redo")), ("Ctrl+E", tr("Export"))]),
]


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Keyboard shortcuts"))
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 20)
        root.setSpacing(16)
        root.addWidget(label(tr("Keyboard shortcuts"), "title"))
        columns = QHBoxLayout()
        columns.setSpacing(36)
        root.addLayout(columns)
        left, right = QVBoxLayout(), QVBoxLayout()               # two columns: three don't fit a small laptop
        for col in (left, right):
            col.setSpacing(18)
            columns.addLayout(col)
        for i, (title, keys) in enumerate(GROUPS):
            grid = QGridLayout()
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(8)
            grid.addWidget(label(title, "label"), 0, 0, 1, 2)
            for row, (key, what) in enumerate(keys, 1):
                grid.addWidget(label("  ".join(keys_label(k) for k in key.split("  ")), "badge"), row, 0, Qt.AlignLeft | Qt.AlignVCenter)
                grid.addWidget(label(what, "muted"), row, 1)
            (right if i else left).addLayout(grid)
        left.addStretch()
        right.addStretch()
        foot = QHBoxLayout()
        foot.addStretch()
        close = IconButton(tr("Close"))
        close.clicked.connect(self.accept)
        foot.addWidget(close)
        root.addLayout(foot)
