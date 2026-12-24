"""The version on every line the fleet's Python scripts log: what fleet_version in lib.sh gives
the shell's lines, the app's version and the commit."""

import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def fleet_version() -> str:
    try:
        text = (HERE.parent / "src-tauri/Cargo.toml").read_text(encoding="utf-8")
    except OSError:
        text = ""
    found = re.search(r'^version = "([^"]*)"', text, re.M)
    out = found[1] if found else "0"
    try:
        head = subprocess.run(
            ["git", "-C", str(HERE), "rev-parse", "--verify", "-q", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        head = ""
    return f"{out}+{head[:12]}" if head else out
