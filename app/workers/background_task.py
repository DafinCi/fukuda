"""Lightweight QThreadPool task runner keeping the PySide6 GUI thread responsive."""

from collections.abc import Callable
from typing import Any, TypeVar

from PySide6.QtCore import QEventLoop, QObject, QRunnable, QThreadPool, Signal

T = TypeVar("T")


class TaskSignals(QObject):
    """Qt signal bridge delivering background worker results back to the GUI thread."""

    succeeded = Signal(object)
    failed = Signal(object)


class CallableTask(QRunnable):
    """Execute a blocking callable on QThreadPool and emit result/error via Qt Signals."""

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self._fn = fn
        self.signals = TaskSignals()
        self.setAutoDelete(False)

    def run(self) -> None:
        try:
            result = self._fn()
        except Exception as exc:
            self.signals.failed.emit(exc)
        else:
            self.signals.succeeded.emit(result)


def run_off_main_thread(
    fn: Callable[[], T],
    *,
    active_loops: set[QEventLoop] | None = None,
    thread_pool: QThreadPool | None = None,
) -> tuple[bool, T | None, Exception | None]:
    """Run ``fn`` on QThreadPool while keeping the Qt event loop alive and responsive.

    Returns ``(completed, result, error)``. ``completed`` is ``False`` only if the
    local event loop was interrupted externally (e.g. window closed while running).
    """
    pool = thread_pool if thread_pool is not None else QThreadPool.globalInstance()
    task = CallableTask(fn)
    loop = QEventLoop()
    state: dict[str, Any] = {"done": False, "result": None, "error": None}

    def _on_ok(value: object) -> None:
        state["done"] = True
        state["result"] = value
        if loop.isRunning():
            loop.quit()

    def _on_err(exc: object) -> None:
        state["done"] = True
        state["error"] = exc if isinstance(exc, Exception) else RuntimeError(str(exc))
        if loop.isRunning():
            loop.quit()

    task.signals.succeeded.connect(_on_ok)
    task.signals.failed.connect(_on_err)

    if active_loops is not None:
        active_loops.add(loop)
    try:
        pool.start(task)
        if not state["done"]:
            loop.exec()
    finally:
        if active_loops is not None:
            active_loops.discard(loop)

    return bool(state["done"]), state["result"], state["error"]
