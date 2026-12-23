"""Runs core.run_batch on a background thread and forwards its events as Qt signals."""

import threading
import traceback

from PySide6.QtCore import QObject, Signal

from .. import core


class BatchRunner(QObject):
    event = Signal(str, dict)         # (kind, data) - delivered on the GUI thread
    finished = Signal()

    def __init__(self, engine=None, parent=None):
        super().__init__(parent)
        self.engine = engine or core.Engine()      # keeps the model loaded between runs
        self.stop_event = threading.Event()
        self._thread = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, settings: core.Settings, jobs: core.JobQueue) -> None:
        self.stop_event.clear()
        self._thread = threading.Thread(target=self._run, args=(settings, jobs), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.stop_event.set()

    def _emit(self, kind, **data):
        self.event.emit(kind, data)

    def _run(self, settings, jobs):
        try:
            core.run_batch(settings, jobs, self._emit, self.stop_event, self.engine)
        except core.DownloadError as exc:
            self._emit("no_model", message=str(exc))
        except Exception:
            self._emit("fatal", message=traceback.format_exc())
        finally:
            self.finished.emit()
