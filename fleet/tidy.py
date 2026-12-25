"""tidy.py (`fleet tidy`): the fleet's one cleanup.

Usage:
    fleet tidy report        what is finished, and what looks finished but is held; it moves nothing
    fleet tidy held          what cleanup moved to the holding folder, and the command for each
    fleet tidy undo ID ...   put it back exactly where it was; whatever stands there now stays

Cleanup deletes nothing. What it takes away goes to $FLEET_STATE/holding for 14 days (holding.py),
and nothing removes it there yet: a date that passed is only said.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
import time
from pathlib import Path

sys.path.append(
    str(Path(__file__).resolve().parent)
)  # -I leaves it out; last, as this folder has a trace.py too
import applog  # noqa: E402
import finished  # noqa: E402
import holding  # noqa: E402
from fleet_version import fleet_version  # noqa: E402

NOW = float(os.environ.get("FLEET_NOW") or time.time())


def shown(text: object) -> str:
    """TEXT for a terminal: a control character or a byte that is no UTF-8 shows as its code."""
    return "".join(
        c if c.isprintable() else c.encode("unicode_escape", "surrogatepass").decode()
        for c in str(text)
    )


def day(stamp: float) -> str:
    return f"{dt.datetime.fromtimestamp(stamp):%a %m-%d}"


def report() -> int:
    """Print what cleanup would take and what it would leave, and move nothing."""
    try:
        done, kept, rest, remote, unread = finished.survey()
    except finished.Unread as exc:
        print(f"fleet tidy: {shown(exc)}; nothing counts as finished", file=sys.stderr)
        return 1
    print(f"{len(done)} finished" + (":" if done else ""))
    for f in done:
        print(f"  {shown(f.repo)}: {f.kind} {shown(f.name)}: {shown(f.why)}")
    print(f"{len(kept)} kept, though merged, closed, moved or in the default branch" + (":" if kept else ""))
    for f in kept:
        print(f"  {shown(f.repo)}: {f.kind} {shown(f.name)}: {shown(f.why)}")
    print(f"{rest} more worktrees and branches are open, unfinished, in use or not settled")
    print(f"{remote} more branches on GitHub, which this never touches")
    for repo, why in unread:
        print(f"{shown(repo)}: not looked at, so all of it stays: {shown(why)}")
    print("Nothing was moved: this is a report.")
    return 1 if unread else 0


def held() -> int:
    found = holding.entries()
    now_held = [e for e in found if e.held]
    print(f"{len(now_held)} held" + (":" if now_held else ""))
    for e in now_held:
        until = e.record["until"]
        kept = f"kept until {day(until)}" if until > NOW else f"its 14 days ended {day(until)}"
        print(f"  {shown(e.origin)}")
        print(f"    {shown(e.record.get('why', ''))}; {kept}; fleet tidy undo {e.id}")
        if os.path.lexists(e.origin):
            print("    something stands at its old place now, and undo leaves that alone")
    copies = sum("put_back" in e.record and os.path.lexists(e.item) for e in found)
    if copies:
        print(f"  and {copies} copies of things already put back, in {holding.holding_root()}")
    for e in found:
        if e.error:
            print(f"  {e.id}: its record cannot be read ({shown(e.error)}); see {e.folder}")
            continue
        if e.aside:
            print(f"  {e.id}: the original, or part of it, is still at {shown(e.aside)}; look at it")
        for temp in e.temps:
            print(f"  {e.id}: a part copy of a stopped undo is still at {shown(temp)}")
        if os.path.lexists(e.partial):
            print(f"  {e.id}: a copy still running, or stopped; {shown(e.origin)} was not moved")
    return 0


def undo(ids: list[str]) -> int:
    failed = 0
    for entry_id in ids:
        try:
            entry, note = holding.put_back(entry_id, NOW)
        except holding.Refused as exc:
            print(f"not put back: {shown(exc)}", file=sys.stderr)
            failed = 1
        else:
            print(f"back: {shown(entry.origin)}" + (f" ({note})" if note else ""))
    return failed


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="fleet tidy", description="The fleet's one cleanup. It deletes nothing."
    )
    sub = ap.add_subparsers(dest="cmd", metavar="report | held | undo")
    sub.add_parser("report", help="what is finished and what is held; it moves nothing")
    sub.add_parser("held", help="what is in the holding folder, and how to get it back")
    p = sub.add_parser("undo", help="put held items back exactly where they were")
    p.add_argument("ids", nargs="*", metavar="ID")  # "*": an unknown flag is named, not "ID"
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.error("say report, held or undo")
    if args.cmd == "undo" and not args.ids:
        p.error("which one? `fleet tidy held` lists each with its ID")
    try:
        holding.holding_root()  # first: the log would make a state folder that is not there
        applog.setup("fleet", fleet_version(), file=holding.state_dir() / "log/tidy.log")
        if args.cmd == "undo":
            return undo(args.ids)
        return report() if args.cmd == "report" else held()
    except holding.Refused as exc:
        print(f"fleet tidy: {shown(exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
