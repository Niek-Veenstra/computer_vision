from collections.abc import Callable

from PySide6.QtCore import QThread, Signal


class ServiceTask(QThread):
    """One serialized command; only run() executes outside the GUI thread."""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, operation: Callable[[], object], format_error: Callable[[Exception], str]):
        super().__init__()
        self._operation = operation
        self._format_error = format_error

    def run(self) -> None:
        try:
            result = self._operation()
        except Exception as error:
            self.failed.emit(self._format_error(error))
        else:
            self.succeeded.emit(result)
