#!/usr/bin/env bash
set -euo pipefail

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python3 - "$project_dir" <<'PY'
import os
import shutil
import subprocess
import sys
from pathlib import Path

project = Path(sys.argv[1])
home = Path.home()
desktop = home / "Desktop"
if shutil.which("xdg-user-dir"):
    result = subprocess.run(
        ["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, check=False
    )
    if result.returncode == 0 and result.stdout.strip():
        desktop = Path(result.stdout.strip())
applications = Path(os.environ.get("XDG_DATA_HOME", str(home / ".local/share"))) / "applications"


def desktop_string(value):
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")


def exec_argument(value):
    # Exec quoting is separate from desktop-entry string escaping. Percent signs
    # must be doubled so paths cannot be interpreted as desktop field codes.
    value = str(value).replace("%", "%%")
    for character in ("\\", '"', "`", "$"):
        value = value.replace(character, "\\" + character)
    return desktop_string('"' + value + '"')


entry = (
    "[Desktop Entry]\n"
    "Version=1.0\n"
    "Type=Application\n"
    "Name=AI Scanner Touch\n"
    "Comment=Open de scanner op het touchdisplay\n"
    f"Exec={exec_argument(project / 'start-touch.sh')}\n"
    f"Path={desktop_string(project)}\n"
    "Icon=camera-photo\n"
    "Terminal=false\n"
    "Categories=Utility;\n"
    "StartupNotify=false\n"
)
for directory in dict.fromkeys([applications, desktop]):
    directory.mkdir(parents=True, exist_ok=True)
    shortcut = directory / "ai-scanner-touch.desktop"
    if shortcut.exists() and shortcut.read_text() != entry:
        raise SystemExit(f"Bestaande afwijkende snelkoppeling behouden: {shortcut}")
    shortcut.write_text(entry)
    shortcut.chmod(0o755)
    if shutil.which("gio"):
        subprocess.run(
            ["gio", "set", str(shortcut), "metadata::trusted", "true"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
    print(f"Snelkoppeling: {shortcut}")
PY
