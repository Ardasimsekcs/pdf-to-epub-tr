from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import QObject, Qt, pyqtSignal


class GuiPost(QObject):
    """The ``post`` for background jobs: runs calls in the thread that created it, in order."""

    _call = pyqtSignal(object, object)

    def __init__(self) -> None:
        super().__init__()
        self._call.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def __call__(self, function: Callable[..., object], *args: object) -> None:
        self._call.emit(function, args)

    def _run(self, function: Callable[..., object], args: tuple[object, ...]) -> None:
        function(*args)
