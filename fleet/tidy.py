"""tidy.py (`fleet tidy`): the fleet's one cleanup.

Usage:
    fleet tidy report        what is finished, what looks finished but is held, which Windows
                             build folders can go, and what in the briefing is done or has no
                             end date; it moves nothing. With --save (the daily timer) it is
                             also kept in $FLEET_STATE/tidy, and compared with those before
    fleet tidy held          what cleanup moved to the holding folder, and the command for each
    fleet tidy undo ID ...   put it back exactly where it was; whatever stands there now stays

Cleanup deletes nothing. What it takes away goes to $FLEET_STATE/holding for 14 days (holding.py),
and nothing removes it there yet: a date that passed is only said.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import os
import sys
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

sys.path.append(
    str(Path(__file__).resolve().parent)
)  # -I leaves it out; last, as this folder has a trace.py too
import applog  # noqa: E402
import briefing  # noqa: E402
import finished  # noqa: E402
import holding  # noqa: E402
import queuefile  # noqa: E402
import stages  # noqa: E402
import week  # noqa: E402
from fleet_version import fleet_version  # noqa: E402
from holding import shown  # noqa: E402

NOW = float(os.environ.get("FLEET_NOW") or time.time())


def day(stamp: float) -> str:
    return f"{dt.datetime.fromtimestamp(stamp):%a %m-%d}"


def cut(text: str, most: int = 90) -> str:
    return text if len(text) <= most else f"{text[:most].rstrip()}..."


def briefing_report() -> int:
    """Print what in the briefing looks finished or has no end date. Each part stands alone: one
    that cannot be read says so and hides no other."""
    failed = 0
    unread = (briefing.Unread, finished.Unread, OSError, ValueError)  # lists written by hand
    try:
        at = briefing.folder()
    except unread as exc:
        print(f"briefing: not looked at: {shown(exc)}")  # logcheck: ignore[stderr-for-errors] # a line of the report, which --save keeps
        return 1
    today = dt.datetime.fromtimestamp(NOW).date()
    for name, find in (
        ("queue.md", briefing.queue_lines),
        ("needs-you.md", lambda text: briefing.needs_you_lines(text, today)),
    ):
        try:
            text = briefing.read(at / name)
            if over := briefing.over_budget(name, text):
                print(over)
            if name == "queue.md":
                for note in queuefile.notes(queuefile.parse(text)):
                    print(f"{name}: {shown(note)}")
            found = find(text)
        except unread as exc:
            print(f"{name}: not looked at: {shown(exc)}")
            failed = 1
            continue
        print(f"{name}: {len(found)} lines to look at" + (":" if found else ""))
        for line in found:
            print(f"  line {line.number}: {shown(line.why)}: {shown(cut(line.text))}")
    try:
        files, shut = briefing.undated(at, today)
    except unread as exc:
        print(f"briefing files: not looked at: {shown(exc)}")  # logcheck: ignore[stderr-for-errors] # a line of the report, which --save keeps
        return 1
    print(f"briefing files: {len(files)} places with no end date, or past it" + (":" if files else ""))
    if files:
        print("  (a README.md with `owner:` and `expires:` covers its folder; or move the files to their repo)")
    for said in files:
        print(f"  {shown(said)}")
    for said in shut:
        print(f"briefing files: not looked at: {shown(said)}")
    return 1 if shut else failed


def report(seen: dict | None = None) -> int:
    """Print what cleanup would take and what it would leave, and move nothing. SEEN is given what
    each half found."""
    seen = {} if seen is None else seen
    with ThreadPoolExecutor(1) as pool:  # each of the two takes a minute or more
        asked = pool.submit(stages.survey)
        failed = work_report(seen)
        failed |= stages_report(asked, seen)
    failed |= before_report(seen)
    failed |= briefing_report()
    print("Nothing was moved: this is a report.")
    return failed


def save_report() -> int:
    """The same, kept with those of the days before."""
    seen: dict = {}
    said, end = io.StringIO(), ""
    try:
        with contextlib.redirect_stdout(said):
            failed = report(seen)
        try:  # before it is printed, as nobody may read that to its end
            end = f"Saved as {shown(week.save(week.record(NOW, seen.get('work'), seen.get('stages')), said.getvalue()))}\n"
        except (OSError, holding.Refused) as exc:
            print(f"fleet tidy: the report was not saved: {shown(exc)}", file=sys.stderr)
            failed = 1
    finally:
        print(said.getvalue() + end, end="")
    return failed


def before_report(seen: dict) -> int:
    """What one of the saved reports called finished and a later one, or this one, keeps."""
    try:
        earlier, bad = week.saved(NOW)
        for line in week.compared(week.record(NOW, seen.get("work"), seen.get("stages")), earlier, bad):
            print(shown(line))
    except (OSError, holding.Refused) as exc:
        print(f"earlier reports: not looked at: {shown(exc)}")  # logcheck: ignore[stderr-for-errors] # a line of the report, which --save keeps
        return 1
    return 1 if bad else 0


def stages_report(asked: Future[list[stages.Stage]], seen: dict | None = None) -> int:
    """The Windows build folders on C:."""
    try:
        found = asked.result()
    except (finished.Unread, OSError, ValueError) as exc:
        print(f"Windows build folders: not looked at, so all stay: {shown(exc)}")  # logcheck: ignore[stderr-for-errors] # a line of the report, which --save keeps
        return 1
    if seen is not None:
        seen["stages"] = found
    if not found:
        there = "" if stages.root().is_dir() else ", which is not there"  # C: may not be mounted
        print(f"Windows build folders: none in {shown(stages.root())}{there}")
        return 0
    made = sum(s.target or 0 for s in found)
    size = sum(s.source for s in found) + made
    print(f"Windows build folders: {len(found)} with {stages.gb(size)}, of it {stages.gb(made)} compiled output:")
    for s in sorted(found, key=lambda s: s.stays):
        big = f"{stages.gb(s.source + (s.target or 0))}{'' if s.target is not None else ' and more'}"
        print(f"  {shown(s.name)} ({big}): {'stays' if s.stays else 'can go'}: {shown(s.why)}")
    return 0


def work_report(seen: dict) -> int:
    """The worktrees and branches of every repo."""
    try:
        seen["work"] = found = finished.survey()
    except finished.Unread as exc:
        print(f"fleet tidy: {shown(exc)}; no worktree or branch counts as finished")  # logcheck: ignore[stderr-for-errors] # a line of the report, which --save keeps
        return 1
    done, kept, rest, remote, unread, _ = found
    print(f"{len(done)} finished" + (":" if done else ""))
    for f in done:
        print(f"  {shown(f.repo)}: {f.kind} {shown(f.name)}: {shown(f.why)}")
    print(f"{len(kept)} kept, though merged, closed, moved or in the default branch" + (":" if kept else ""))
    for f in kept:
        print(f"  {shown(f.repo)}: {f.kind} {shown(f.name)}: {shown(f.why)}")
    print(f"{len(rest)} more worktrees and branches are open, unfinished, in use or not settled")
    print(f"{remote} more branches on GitHub, which this never touches")
    for repo, why in unread:
        print(f"{shown(repo)}: not looked at, so all of it stays: {shown(why)}")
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
    p = sub.add_parser("report", help="what is finished and what is held; it moves nothing")
    p.add_argument("--save", action="store_true", help="keep it, as the daily timer does")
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
        if args.cmd == "report":
            return save_report() if args.save else report()
        return held()
    except holding.Refused as exc:
        print(f"fleet tidy: {shown(exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
