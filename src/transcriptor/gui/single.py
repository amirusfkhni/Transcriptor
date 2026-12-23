"""One Transcriptor window at a time: files opened while it is running go to that window."""

import hashlib
import json
import os
import sys

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from ..config import config_dir

WAIT = 1500                              # ms: a busy window still answers well within this


def _name() -> str:
    """One per settings folder, so an installed and a portable copy can both be open."""
    return "transcriptor-" + hashlib.sha256(str(config_dir().resolve()).lower().encode()).hexdigest()[:20]


def hand_over(paths) -> bool:
    """Give *paths* to the window that is already open. False when there is none."""
    socket = QLocalSocket()
    socket.connectToServer(_name())
    if not socket.waitForConnected(WAIT):
        return False
    if sys.platform == "win32":          # let that window come to the front: only we may, having just been started
        try:
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        except (OSError, AttributeError):
            pass
    socket.write(json.dumps([os.path.abspath(p) for p in paths]).encode("utf-8") + b"\n")
    socket.flush()
    # The answer is what counts: a window that hangs or is closing must not swallow the files.
    ok = socket.waitForReadyRead(WAIT * 2) and bytes(socket.readAll()) == b"ok"
    socket.disconnectFromServer()
    return ok


class Listener(QObject):
    opened = Signal(list)                # the files another start was given (maybe none)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        if not self.server.listen(_name()):
            QLocalServer.removeServer(_name())           # left behind by a crash
            self.server.listen(_name())
        self.server.newConnection.connect(self._connected)

    def close(self):
        self.server.close()

    def _connected(self):
        while (socket := self.server.nextPendingConnection()) is not None:
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)
            self._read(socket)

    def _read(self, socket):
        if not socket.canReadLine():
            return
        try:
            paths = json.loads(bytes(socket.readLine()).decode("utf-8"))
        except ValueError:
            return
        socket.write(b"ok")
        socket.flush()
        self.opened.emit([str(p) for p in paths] if isinstance(paths, list) else [])
