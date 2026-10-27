"""Watch a folder for new recordings while the app is open."""

import os
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from .. import core

POLL_MS = 3000          # also catches folders that don't report changes (network drives, some sync tools)


class FolderWatcher(QObject):
    """Reports media files that appear in a folder, once they have finished being written: the
    size must stay the same between two looks and the file must open. Files already there when
    watching starts are reported too, unless *is_done* says they need nothing."""

    found = Signal(list)                 # [Path]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.folder: Path | None = None
        self._is_done: Callable[[Path], bool] = lambda p: False
        self._sizes: dict[Path, int] = {}
        self._seen: set[Path] = set()
        self._fs = QFileSystemWatcher(self)
        self._fs.directoryChanged.connect(lambda *_: self._soon.start())
        self._soon = QTimer(self, singleShot=True, interval=400)     # let a burst of changes settle
        self._soon.timeout.connect(self.scan)
        self._poll = QTimer(self, interval=POLL_MS)
        self._poll.timeout.connect(self.scan)

    def watch(self, folder, is_done: Callable[[Path], bool] | None = None) -> None:
        """Start watching *folder* (None or "" stops)."""
        folder = Path(folder) if folder else None
        if is_done is not None:
            self._is_done = is_done
        if folder == self.folder:
            return
        if self._fs.directories():
            self._fs.removePaths(self._fs.directories())
        self.folder, self._sizes, self._seen = folder, {}, set()
        if folder is None or not folder.is_dir():
            self._poll.stop()
            return
        self._fs.addPath(str(folder))
        self._poll.start()
        self.scan()

    @property
    def active(self) -> bool:
        return self.folder is not None and self._poll.isActive()

    def scan(self) -> None:
        if self.folder is None:
            return
        try:
            entries = [Path(e.path) for e in os.scandir(self.folder) if e.is_file()]
        except OSError:
            return                                   # unplugged drive: try again on the next poll
        ready = []
        for path in sorted(entries):
            if path in self._seen or not core.is_media(path):
                continue
            if self._is_done(path):
                self._seen.add(path)
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if size and self._sizes.get(path) == size and _readable(path):
                self._seen.add(path)
                self._sizes.pop(path, None)
                ready.append(path)
            else:
                self._sizes[path] = size             # still growing (or just appeared): look again
        if ready:
            self.found.emit(ready)


def _readable(path: Path) -> bool:
    """Windows won't let us open a file another program is still writing."""
    try:
        with open(path, "rb"):
            return True
    except OSError:
        return False
