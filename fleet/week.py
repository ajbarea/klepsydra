"""week.py: the saved reports of `fleet tidy report --save`, and doctor's line about the last one.

Cleanup may take things away only after a week in which its list was right. So a timer saves the
report once a day, as text and as a record, and each new one names what an earlier one called
finished and this one does not: work someone went on with, or a wrong judgement. Either would have
been taken away.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).resolve().parent))  # -I leaves it out
import finished  # noqa: E402
import holding  # noqa: E402
import stages  # noqa: E402

KEPT = 30  # reports; the oldest go
LATE = 36 * 60 * 60  # seconds: one is due each day
NAME = re.compile(r"\d{4}-\d\d-\d\d-\d{6}\.json")

Record = dict[str, Any]


def folder() -> Path:
    return holding.state_dir() / "tidy"


def record(at: float, work: finished.Survey | None, builds: list[stages.Stage] | None) -> Record:
    """What one report found; None for a half that gave no answer."""

    def named(found: list[finished.Found]) -> list[dict[str, str]]:
        return [f._asdict() for f in found]

    return {
        "v": 1,
        "at": at,
        "work": work and {
            "finished": named(work.finished),
            "kept": named(work.kept),
            "rest": named(work.rest),
            "unread": [repo for repo, _ in work.unread],
        },
        "stages": None if builds is None else [s._asdict() for s in builds],
    }  # fmt: skip


def saved() -> tuple[list[Record], list[str]]:
    """(every saved record, oldest first; the names of those that cannot be read)."""
    out, bad = [], []
    try:
        names = sorted(n for n in os.listdir(folder()) if NAME.fullmatch(n))
    except FileNotFoundError:
        return [], []
    for name in names:
        try:
            one = json.loads((folder() / name).read_text())
            if one["v"] != 1:
                raise ValueError("another version")
            taken(one), staying(one), day(one["at"])  # each reads what it needs
            out.append(one)
        except (OSError, ValueError, LookupError, TypeError, AttributeError, OverflowError):
            bad.append(name)
    return out, bad


def taken(one: Record) -> dict[tuple[str, str, str], str]:
    """{what: how to say it} for all that ONE would have let go."""
    out = {}
    for f in (one["work"] or {"finished": []})["finished"]:
        out[f["repo"], f["kind"], f["path"] or f["name"]] = f"{f['repo']}: {f['kind']} {f['name']}"
    for s in one["stages"] or []:
        if not s["stays"]:
            out["", "build folder", s["name"]] = f"build folder {s['name']}"
    return out


def staying(one: Record) -> dict[tuple[str, str, str], str]:
    """{what: why} for all that ONE leaves where it is."""
    out = {}
    work = one["work"] or {"rest": [], "kept": []}
    for f in (*work["rest"], *work["kept"]):
        out[f["repo"], f["kind"], f["path"] or f["name"]] = f["why"]
    for s in one["stages"] or []:
        if s["stays"]:
            out["", "build folder", s["name"]] = s["why"]
    return out


def taken_back(now: Record, earlier: list[Record]) -> list[str]:
    """What an earlier report would have let go and NOW keeps. What is gone since is no news."""
    stays, out = staying(now), {}
    for one in earlier:  # the oldest first, and it is the one named
        for what, words in taken(one).items():
            if what in stays:
                out.setdefault(what, f"{words}: finished on {day(one['at'])}, and now: {stays[what]}")
    return list(out.values())


def day(at: float) -> str:
    return f"{dt.datetime.fromtimestamp(at):%a %m-%d %H:%M}"


def save(one: Record, text: str) -> Path:
    """Write the report as text and its record, whole or not at all, and drop the oldest."""
    at = folder()
    at.mkdir(mode=0o700, parents=True, exist_ok=True)  # it quotes the private briefing
    stem = f"{dt.datetime.fromtimestamp(one['at']):%Y-%m-%d-%H%M%S}"
    for name, content in ((f"{stem}.txt", text), (f"{stem}.json", json.dumps(one))):
        temp = at / f".{name}.{os.getpid()}"
        try:
            temp.write_text(content, encoding="utf-8", errors="backslashreplace")
            os.replace(temp, at / name)
        finally:
            temp.unlink(missing_ok=True)
    for old in sorted(n for n in os.listdir(at) if NAME.fullmatch(n))[:-KEPT]:
        (at / old).unlink(missing_ok=True)
        (at / old).with_suffix(".txt").unlink(missing_ok=True)
    return at / f"{stem}.txt"


def doctor(now: float) -> tuple[str, str]:
    """(ok or warn, what to say) of the last saved report."""
    records, bad = saved()
    if bad:
        return "warn", f"{len(bad)} saved report(s) in {folder()} cannot be read: {bad[-1]}"
    if not records:
        return "warn", "no report yet; `fleet tidy report --save` writes one, and then the timer does each day"
    last = records[-1]
    days = len({dt.date.fromtimestamp(r["at"]) for r in records})
    said, warn = [f"{day(last['at'])}, {days} day(s) of reports"], False
    if last["work"]:
        said.append(f"{len(last['work']['finished'])} worktrees and branches finished, {len(last['work']['kept'])} kept")
    if last["stages"] is not None:
        go = [s for s in last["stages"] if not s["stays"]]
        said.append(
            f"{len(last['stages'])} Windows build folders with {stages.gb(stages.size(last['stages']))}, "
            f"{len(go)} can go ({stages.gb(stages.size(go))})"
        )
    if back := taken_back(last, records[:-1]):
        said.append(f"{len(back)} called finished before are not now")
    blind = [
        *([] if last["work"] else ["worktrees and branches"]),
        *(last["work"] or {"unread": []})["unread"],
        *(["the Windows build folders"] if last["stages"] is None else []),
    ]
    if blind:
        said.append(f"not looked at: {', '.join(blind)}")
        warn = True
    if now - last["at"] > LATE:
        said.append("none since: see `systemctl --user status fleet-tidy.service`")
        warn = True
    return "warn" if warn else "ok", "; ".join(said)


if __name__ == "__main__":  # for doctor.sh
    status, detail = doctor(float(os.environ.get("FLEET_NOW") or time.time()))
    print(status, " ".join(detail.split()), sep="\t")
