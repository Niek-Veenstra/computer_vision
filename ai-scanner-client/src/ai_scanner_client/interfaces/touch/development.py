"""Development restarts without importing Qt or inference libraries in the watcher."""

import signal
import subprocess
import sys
import time
from pathlib import Path


class TouchDevelopmentRunner:
    def __init__(self, source: Path | None = None, fullscreen: bool = True) -> None:
        self.source = source or Path(__file__).resolve().parents[2]
        self.fullscreen = fullscreen
        self.stopping = False

    def snapshot(self) -> dict[Path, tuple[int, int]]:
        files = {}
        for path in self.source.rglob("*"):
            if path.suffix not in {".py", ".qss", ".tcss"}:
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue  # Editors can replace files atomically while we scan.
            files[path] = (stat.st_mtime_ns, stat.st_size)
        return files

    def _stop(self, *_args) -> None:
        self.stopping = True

    @staticmethod
    def stop_child(child: subprocess.Popen) -> None:
        if child.poll() is None:
            print("[touch-dev] Camera en achtergrondwerk afsluiten…", flush=True)
            child.terminate()
            # Never overlap camera owners or kill an in-flight backend request.
            child.wait()

    def run(self) -> int:
        previous = {sig: signal.signal(sig, self._stop) for sig in (signal.SIGINT, signal.SIGTERM)}
        child = None
        snapshot = self.snapshot()
        changed_at = None
        reported_failure = False
        command = [
            sys.executable,
            "-m",
            "ai_scanner_client",
            "touch",
            "--fullscreen" if self.fullscreen else "--windowed",
        ]
        try:
            print(f"[touch-dev] Automatisch herstarten actief: {self.source}", flush=True)
            child = subprocess.Popen(command, start_new_session=True)
            while not self.stopping:
                current = self.snapshot()
                if current != snapshot:
                    snapshot = current
                    changed_at = time.monotonic()
                if changed_at is not None and time.monotonic() - changed_at >= 0.5:
                    print("[touch-dev] Code gewijzigd; app herstarten…", flush=True)
                    self.stop_child(child)
                    if self.stopping:
                        break
                    child = subprocess.Popen(command, start_new_session=True)
                    changed_at = None
                    reported_failure = False
                result = child.poll()
                if result == 0 and changed_at is None:
                    return 0  # Clicking Afsluiten also stops the watcher.
                if result is not None and not reported_failure:
                    print(
                        "[touch-dev] App gestopt met een fout; wacht op codewijzigingen.",
                        flush=True,
                    )
                    reported_failure = True
                time.sleep(0.2)
            return 0
        finally:
            if child is not None:
                self.stop_child(child)
            for sig, handler in previous.items():
                signal.signal(sig, handler)


class TouchShutdownSignals:
    """Translate POSIX signals into normal Qt close events on the GUI thread."""

    def __init__(self, window) -> None:
        from PySide6.QtCore import QTimer

        self.window = window
        self.requested = False
        self.previous = {
            sig: signal.signal(sig, self.request) for sig in (signal.SIGINT, signal.SIGTERM)
        }
        self.timer = QTimer(window)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    def request(self, *_args) -> None:
        self.requested = True

    def poll(self) -> None:
        if self.requested:
            self.requested = False
            self.window.close()

    def restore(self) -> None:
        self.timer.stop()
        for sig, handler in self.previous.items():
            signal.signal(sig, handler)
