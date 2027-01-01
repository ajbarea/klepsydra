"""The one reader of the stop file for Python (fleet/stopped.sh is the same rule for the shell).

Every program that starts or wakes an agent asks `stopped()` right before it does, and starts
nothing when it answers. The file is there or it is not: empty, cut off or unreadable, it still
means stopped, and so does a state folder that cannot be looked into."""

from __future__ import annotations

import os
import re
import time


def stop_file() -> str:
    state = os.environ.get("FLEET_STATE") or os.path.join(
        os.path.expanduser("~"), ".local/state/fleet-orchestrator"
    )
    return f"{state}/stopped"


def stopped() -> str | None:
    """The sentence a refusal prints while the fleet is stopped, else None."""
    try:
        return _stopped(stop_file())
    except Exception as e:  # noqa: BLE001 - a reader that fails means stopped
        return _said("an unknown time", "unknown", f"the stop file could not be read ({type(e).__name__})")


def _stopped(path: str) -> str | None:
    if not os.path.lexists(path):
        # Not seen is not the same as not there: the nearest folder above that can be seen must open.
        above = os.path.dirname(path)
        while not os.path.lexists(above) and os.path.dirname(above) not in ("", above):
            above = os.path.dirname(above)
        if os.path.isdir(above) and os.access(above, os.X_OK):
            return None
        if not os.path.lexists(above) and os.access("/", os.X_OK):
            return None
        return _said("an unknown time", "unknown", f"{above} cannot be read, which counts as stopped")
    line = ""
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                line = f.readline(4096).rstrip("\n")
        except OSError:
            pass
    at, by, why = (line.split("\t", 2) + ["", "", ""])[:3]
    when = "an unknown time"
    try:
        stamp = int(at) if re.fullmatch(r"[0-9]{1,12}", at) else os.lstat(path).st_mtime
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))
    except (OSError, ValueError, OverflowError):
        pass
    return _said(when, _plain(by) or "unknown", _plain(why) or "no reason on record")


def _plain(text: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", text)


def _said(when: str, by: str, why: str) -> str:
    return (
        f"the fleet is stopped since {when}, by {by}: {why}. "
        "Nothing starts until you run fleet start in a terminal."
    )
