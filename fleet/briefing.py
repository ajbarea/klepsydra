"""briefing.py: what in the briefing folder looks finished, for `fleet tidy report`.

It only reads. Three things are named, each for a person or an agent to settle by hand:
  - a line of queue.md or needs-you.md that starts with a check mark, and has no open mark
  - a line of queue.md that links issues or pull requests, when GitHub has closed all of them
  - a line of needs-you.md whose own date has passed
and techne's cleanup.py names each file with no owner and expiry date, or past it. A list over the
word budget in its first lines is said too.

Unknown means open: a link that GitHub did not answer for keeps its line out.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import finished

GH = os.environ.get("FLEET_GH", "gh")
GH_TIMEOUT = 60  # seconds: one question for all the links of a list
CHECK_TIMEOUT = 120  # seconds: the folder may be on C:, where a read is slow
# What stays without a date: the lists, and shots/, which `fleet shots` empties.
KEEP = ("README.md", "needs-you.md", "queue.md", "shots/**", ".gitignore", ".gitattributes")
DONE, OPEN = "✅", ("📋", "⏳", "🔄", "🔴")
ITEM = re.compile(r"[-*] +")
LINK = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)")
BUDGET = re.compile(r"<!--\s*budget:\s*([\d,]+)\s*words")
LEAD = re.compile(r"\*\*(.+?)\*\*")
DAY = re.compile(r"(?<![\d-])(\d{1,2})-(\d{2})(?![\d-])")


class Unread(RuntimeError):
    """A part of the briefing could not be looked at, and why."""


class Line(NamedTuple):
    file: str
    number: int
    text: str
    why: str


def folder() -> Path:
    """The briefing: the folder the dispatcher resolved (lib.sh)."""
    named = os.environ.get("BRIEFING_DIR") or os.environ.get("FLEET_BRIEFING")
    if not named or not os.path.isabs(named):
        raise Unread("FLEET_BRIEFING names no folder; run it as `fleet tidy report`")
    if not (Path(named) / "queue.md").is_file() or not (Path(named) / "needs-you.md").is_file():
        raise Unread(f"{named} holds no queue.md and needs-you.md, so it is not the briefing")
    return Path(named)


def items(text: str) -> list[tuple[int, str]]:
    """(line number, text) of each list item at the margin, with the lines that belong to it."""
    out: list[tuple[int, str]] = []
    going = False
    for number, line in enumerate(text.split("\n"), 1):
        line = line.rstrip("\r")
        if ITEM.match(line):
            out.append((number, line))
            going = True
        elif going and line[:1] in (" ", "\t") and line.strip():
            out[-1] = (out[-1][0], f"{out[-1][1]} {line.strip()}")
        elif line.strip():
            going = False
    return out


def checked(text: str) -> bool:
    """The item starts with a check mark, and nothing in it is marked open."""
    return ITEM.sub("", text, count=1).startswith(DONE) and not any(m in text for m in OPEN)


def links(text: str) -> set[tuple[str, int]]:
    return {(slug, int(number)) for slug, number in LINK.findall(text)}


def closed(asked: set[tuple[str, int]]) -> set[tuple[str, int]]:
    """Those of ASKED that GitHub says are closed or merged. One it does not answer for (deleted,
    or not ours to read) is left out; no answer at all raises."""
    if not asked:
        return set()
    names = {f"r{i}": one for i, one in enumerate(sorted(asked))}
    parts = []
    for name, (slug, number) in names.items():
        owner, repo = slug.split("/")
        parts.append(
            f"{name}: repository(owner: {json.dumps(owner)}, name: {json.dumps(repo)}) "
            f"{{ it: issueOrPullRequest(number: {number}) "
            "{ ... on Issue { state } ... on PullRequest { state } } }"
        )
    cmd = [GH, "api", "graphql", "-f", f"query=query {{ {' '.join(parts)} }}"]
    try:
        out = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=GH_TIMEOUT)
        data = json.loads(out.stdout)["data"]  # it ends with 1 when one of them is not there
        return {
            one
            for name, one in names.items()
            if ((data.get(name) or {}).get("it") or {}).get("state") in ("CLOSED", "MERGED")
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unread(f"GitHub was not asked which links are closed: {exc}") from exc
    except (ValueError, LookupError, TypeError, AttributeError) as exc:
        said = out.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["it said nothing"]
        raise Unread(f"GitHub did not say which links are closed: {said[0]}") from exc


def nearest(month: int, day: int, today: dt.date) -> dt.date | None:
    """MONTH-DAY in the year that puts it closest to TODAY: the lists write no year."""
    near = []
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            near.append(dt.date(year, month, day))
        except ValueError:  # no such day that year
            continue
    return min(near, key=lambda d: abs((d - today).days), default=None)


def last_day(text: str, today: dt.date) -> dt.date | None:
    """The last of the dates in the item's first bold words, which is where the lists put them."""
    lead = LEAD.search(text)
    found = [nearest(int(m), int(d), today) for m, d in DAY.findall(lead[1])] if lead else []
    return max((d for d in found if d), default=None)


def over_budget(name: str, text: str) -> str:
    """How far a list is over the word budget it states, or ""."""
    stated = BUDGET.search(text[:500])
    words, most = len(text.split()), int(stated[1].replace(",", "")) if stated else 0
    return f"{name}: {words:,} words, over its budget of {most:,}" if stated and words > most else ""


def queue_lines(text: str) -> list[Line]:
    """The lines of queue.md that look finished. Raises Unread when GitHub does not answer."""
    found = items(text)
    shut = closed(set().union(*(links(t) for _, t in found)))
    out = []
    for number, item in found:
        named = links(item)
        if named and named <= shut:
            said = "marked done" if checked(item) else "not marked done"
            out.append(Line("queue.md", number, item, f"all it links is closed on GitHub; {said}"))
        elif checked(item) and not named:
            out.append(Line("queue.md", number, item, "marked done"))
    return out


def needs_you_lines(text: str, today: dt.date) -> list[Line]:
    """The lines of needs-you.md to look at. The list is its owner's: they are only named."""
    out = []
    for number, item in items(text):
        day = last_day(item, today)
        if checked(item):
            out.append(Line("needs-you.md", number, item, "marked done"))
        elif day and day < today:
            out.append(Line("needs-you.md", number, item, f"its date, {day:%a %m-%d}, has passed"))
    return out


# techne's own functions, in a process of their own: its printed lines are for people. Run with -I.
ASKED = """
import datetime, importlib.util, json, sys
script, at, today, *keep = sys.argv[1:]
spec = importlib.util.spec_from_file_location("cleanup", script)
cleanup = sys.modules["cleanup"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)
at = cleanup.Path(at)
cfg = cleanup.load_config(at)
cfg.transient, cfg.keep = ["**"], [*cfg.keep, *keep]
found = cleanup.transient_status(at, cfg, datetime.date.fromisoformat(today))
print(json.dumps({"bare": found.bare, "stale": found.stale}))
"""


def undated(at: Path, today: dt.date) -> list[str]:
    """Each folder of the briefing with files that have no owner and end date, and each date that
    has passed, as techne's cleanup check judges it. A folder below the second level counts with
    the one above it: a README.md there covers all of it."""
    script = finished.script().parents[3] / "_shared/cleanup.py"
    cmd = [sys.executable, "-I", "-c", ASKED, str(script), str(at), today.isoformat(), *KEEP]
    try:
        out = subprocess.run(
            cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=CHECK_TIMEOUT
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unread(f"techne's cleanup check did not answer: {exc}") from exc
    try:
        said = json.loads(out.stdout)
        counts: dict[str, int] = {}
        for inside, names in said["bare"].items():
            top = "/".join(inside.split("/")[:2]) + "/" if inside else "at the top"
            counts[top] = counts.get(top, 0) + len(names)
        return [f"{top}: {n} file(s) with no owner and end date" for top, n in sorted(counts.items())] + [
            f"{where}: {why}" for where, why in sorted(said["stale"].items())
        ]
    except (ValueError, LookupError, TypeError, AttributeError) as exc:
        why = out.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["it said nothing"]
        raise Unread(f"techne's cleanup check ({script}) did not answer: {why[0]}") from exc


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="surrogateescape")
    except OSError as exc:
        raise Unread(f"{path.name} cannot be read: {exc}") from exc
