import subprocess
import sys
import threading
import time

from ai_scanner_client.interfaces.touch.development import TouchDevelopmentRunner


def test_restart_waits_for_cleanup_recovers_from_failure_and_ignores_logs(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    code = source / "app.py"
    code.write_text("working")
    events = tmp_path / "events.log"
    finish = tmp_path / "finish"
    child_script = tmp_path / "child.py"
    child_script.write_text("""
import signal
import sys
import time
from pathlib import Path

source, events, finish = map(Path, sys.argv[1:])
def log(text):
    with events.open("a") as stream:
        stream.write(text + "\\n")
def close(*args):
    log("closing")
    time.sleep(0.15)
    log("closed")
    sys.exit(0)
signal.signal(signal.SIGTERM, close)
log("started")
if source.read_text() == "broken":
    log("failed")
    sys.exit(2)
while not finish.exists():
    time.sleep(0.02)
log("user-closed")
""")
    original_popen = subprocess.Popen
    launches = []

    def spawn(command, **kwargs):
        launches.append(command)
        return original_popen(
            [sys.executable, str(child_script), str(code), str(events), str(finish)], **kwargs
        )

    monkeypatch.setattr(subprocess, "Popen", spawn)
    runner = TouchDevelopmentRunner(source, fullscreen=False)
    errors = []

    def wait_until(predicate):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.02)
        raise AssertionError("Watcher did not reach expected state")

    def messages():
        return events.read_text().splitlines() if events.exists() else []

    def edit():
        try:
            wait_until(lambda: "started" in messages())
            (source / "touch.log").write_text("not source code")
            time.sleep(0.9)
            assert len(launches) == 1
            code.write_text("broken")
            wait_until(lambda: "failed" in messages())
            assert messages()[:4] == ["started", "closing", "closed", "started"]
            code.write_text("fixed")
            wait_until(lambda: messages().count("started") == 3)
            finish.touch()
        except Exception as error:
            errors.append(error)
            runner.stopping = True

    editor = threading.Thread(target=edit)
    editor.start()
    try:
        assert runner.run() == 0
    finally:
        editor.join(timeout=10)
    assert not editor.is_alive()
    assert not errors
    assert len(launches) == 3
    assert all(command[-1] == "--windowed" for command in launches)
    assert "user-closed" in messages()
