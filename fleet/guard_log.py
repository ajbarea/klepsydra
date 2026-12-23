#!/usr/bin/env python3
"""fleet guard: the fleet guard's refusals, and which of them were wrong (#941).

  fleet guard misfire [ID] [--suggestion | --right] [WHY...]
        mark a refusal wrong (ID is in its message; without one, this session's last).
        --suggestion: it was right, but the way it named does not work. --right: neither;
        this takes a mark back. The case is kept for the guard's tests.
  fleet guard misfires [--json]   the marked ones, each judged again by this checkout's guard
  fleet guard log [N]             the last N refusals (20), newest last
  fleet guard stats [--days N] [--json]
        refusals per 100 guarded calls and the share marked, over the last N days (7)

The guard writes each refusal to log/guard-refusals.jsonl in the fleet's state folder; the
marks are in guard-misfires.jsonl beside that folder, each with its whole refusal, so a case
outlives the log. Nothing here runs a refused command: judging again only reads it."""

import argparse
import collections
import datetime as dt
import importlib.util
import json
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path.home()
STATE = Path(os.environ.get("FLEET_STATE") or HOME / ".local/state/fleet-orchestrator")
# The guard writes under the user's own state folder, whatever FLEET_STATE says: it runs with no environment.
LOG = HOME / ".local/state/fleet-orchestrator/log"
MARKS = STATE / "guard-misfires.jsonl"
GUARDED = {"Bash", "Monitor", "Write", "Edit", "MultiEdit", "NotebookEdit"}
ID = re.compile(r"[0-9a-f]{12}")


def rows(path: Path) -> Iterator[dict]:
    """PATH's JSON objects, one a line; a torn line is skipped."""
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    yield d
    except OSError:
        return


def refusals() -> list[dict]:
    """Every refusal on record, oldest first: the full files, then the current one."""
    full = sorted(LOG.glob("guard-refusals_*.jsonl"))
    return [r for f in [*full, LOG / "guard-refusals.jsonl"] for r in rows(f) if r.get("id") and r.get("ts")]


def marks() -> dict[str, dict]:
    """id: its last mark."""
    return {m["id"]: m for m in rows(MARKS) if m.get("id")}


def what(r: dict, width: int = 100) -> str:
    """R's call on one line: its command, or the file it writes."""
    given = r.get("input") or {}
    text = given.get("command") or given.get("file_path") or given.get("notebook_path") or f"({r.get('check')}: no command on record)"
    text = " ".join(str(text).split())
    return text if len(text) <= width else text[: width - 3] + "..."


def misfire(args: argparse.Namespace) -> int:
    words = list(args.words)
    rid = words.pop(0) if words and ID.fullmatch(words[0]) else None
    all_ = refusals()
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if rid:
        found = [r for r in all_ if r["id"] == rid]
        if not found:
            return fail(f"no refusal {rid} on record")
    elif sid:
        found = [r for r in all_ if r.get("session_id") == sid]
        if not found:
            return fail("no refusal of this session on record; name one by its id (fleet guard log)")
    else:
        near = f" The last one is {all_[-1]['id']}: {what(all_[-1])}" if all_ else ""
        return fail(f"outside a session, name the refusal by its id.{near}" if all_ else "no refusal on record")
    r = found[-1]
    mark = "suggestion" if args.suggestion else "right" if args.right else "wrong"
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = json.dumps({"id": r["id"], "ts": now, "mark": mark, "why": " ".join(words), "by": sid or "", "refusal": r})
    MARKS.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(MARKS, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)  # it holds whole commands
    try:
        os.write(fd, (line + "\n").encode())
    finally:
        os.close(fd)
    said = {"wrong": "wrong", "suggestion": "right, with a way that does not work", "right": "right"}[mark]
    print(f"marked {r['id']} ({r['rule']}) {said}: {what(r)}")
    return 0


def judge(r: dict, guard) -> str | None:
    """What this checkout's guard says of R's call now: the rule, or None when it passes."""
    v = guard.decide(json.dumps({"tool_name": r["tool"], "tool_input": r["input"], "cwd": r["cwd"]}), str(HOME))
    return v[0] if v else None


def misfires(args: argparse.Namespace) -> int:
    spec = importlib.util.spec_from_file_location("fleet_guard", HERE / "guard/fleet_guard.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    shown = 0
    for m in marks().values():
        if m.get("mark") not in ("wrong", "suggestion"):
            continue
        shown += 1
        r = m["refusal"]
        whole = isinstance(r.get("input"), dict) and not r.get("cut")
        now = judge(r, guard) if whole else "unknown"
        if args.json:
            print(json.dumps({**m, "now": now}))
            continue
        state = "not judged again: its call is cut or not on record" if not whole else "passes now" if now is None else f"still refused ({now})"
        note = "; its secrets are redacted, so it may read otherwise" if r.get("redacted") else ""
        print(f"{r['id']} {r['ts'][:16]} {r['rule']}/{r['check']} marked {m['mark']}: {state}{note}\n  why: {m.get('why') or '(not said)'}")
        if whole and "command" in r["input"]:
            cwd = r["cwd"]
            cwd = str(Path(cwd).relative_to(HOME)) if cwd and Path(cwd).is_relative_to(HOME) else cwd
            print(f"  case: {(r['input']['command'], '' if cwd == '.' else cwd)!r}")  # test_guard.py's row: the command, the cwd from home
        else:
            print(f"  call: {what(r)}")
    if not shown and not args.json:
        print("no refusal is marked wrong")
    return 0


def log(args: argparse.Namespace) -> int:
    if args.n < 1:
        return fail("fleet guard log takes a count of 1 or more")
    seen = marks()
    for r in refusals()[-args.n :]:
        mark = f" [{seen[r['id']]['mark']}]" if r["id"] in seen else ""
        print(f"{r['id']} {r['ts'][:19]}Z {r['rule']}/{r['check']}{mark} {what(r)}")
    return 0


def guarded_calls(since: str) -> int:
    """The guarded tool calls the transcripts hold since SINCE (UTC, ISO), each counted once
    by its id: a resumed session copies its history, and two config folders share one."""
    dirs = os.environ.get("FLEET_CLAUDE_DIRS") or f"{HOME}/.claude:{HOME}/.claude-rit"
    roots = {Path(d, "projects").resolve() for d in dirs.split(":") if d}
    start = dt.datetime.fromisoformat(since.replace("Z", "+00:00")).timestamp()
    ids = set()
    for f in (f for root in roots for f in root.rglob("*.jsonl")):
        try:
            if f.stat().st_mtime < start:
                continue
            text = f.open(encoding="utf-8", errors="replace")
        except OSError:
            continue
        with text:
            for line in text:
                if '"tool_use"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                message = d.get("message") if isinstance(d, dict) else None
                blocks = message.get("content") if isinstance(message, dict) else None
                if not isinstance(blocks, list) or (d.get("timestamp") or "") < since:
                    continue
                ids.update(b.get("id") for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in GUARDED)
    return len(ids)


def stats(args: argparse.Namespace) -> int:
    if args.days <= 0:
        return fail("--days takes a number above 0")
    # A refusal with no session is a test's own payload, not an agent's call.
    all_ = [r for r in refusals() if r.get("session_id")]
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=args.days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    since = max(since, min((r["ts"] for r in all_), default=since))  # no rate over days before the records begin
    mine = [r for r in all_ if r["ts"] >= since]
    seen = marks()
    kinds = collections.Counter(seen[r["id"]]["mark"] if r["id"] in seen else "unmarked" for r in mine)
    calls = guarded_calls(since)
    bad = kinds["wrong"] + kinds["suggestion"]
    d = {
        "since": since,
        "calls": calls,
        "refusals": len(mine),
        "per_100_calls": round(100 * len(mine) / calls, 1) if calls else None,
        "marked": {k: kinds[k] for k in ("wrong", "suggestion", "right", "unmarked")},
        "misfire_share_at_least": round(bad / len(mine), 3) if mine else None,
        "by_rule": dict(collections.Counter(r["rule"] for r in mine).most_common()),
        "by_check": dict(collections.Counter(r["check"] for r in mine).most_common()),
    }
    if args.json:
        print(json.dumps(d))
        return 0
    rate = f"{d['per_100_calls']} per 100" if calls else "no rate: the transcripts hold no call since then"
    print(f"since {since[:16]}Z: {len(mine)} refusals of {calls} guarded calls ({rate})")
    if mine:
        print("rules: " + ", ".join(f"{k} {n}" for k, n in d["by_rule"].items()))
        # An unmarked refusal may be wrong too, so the share is a floor.
        print(f"marked: {kinds['wrong']} wrong, {kinds['suggestion']} with a way that fails, {kinds['right']} right; {kinds['unmarked']} unmarked. Misfires: at least {100 * bad / len(mine):.0f}%")
    return 0


def fail(why: str) -> int:
    print(f"fleet guard: {why}", file=sys.stderr)
    return 1


def main() -> int:
    p = argparse.ArgumentParser(prog="fleet guard", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("misfire", allow_abbrev=False, help="mark a refusal wrong")
    which = m.add_mutually_exclusive_group()
    which.add_argument("--suggestion", action="store_true", help="the refusal was right, the way it named does not work")
    which.add_argument("--right", action="store_true", help="the refusal and its way were right")
    m.add_argument("words", nargs="*", metavar="[ID] WHY")
    m.set_defaults(run=misfire)
    s = sub.add_parser("misfires", allow_abbrev=False, help="the marked ones, judged again")
    s.add_argument("--json", action="store_true")
    s.set_defaults(run=misfires)
    n = sub.add_parser("log", allow_abbrev=False, help="the last refusals")
    n.add_argument("n", nargs="?", type=int, default=20, metavar="N")
    n.set_defaults(run=log)
    t = sub.add_parser("stats", allow_abbrev=False, help="refusals per 100 calls")
    t.add_argument("--days", type=float, default=7)
    t.add_argument("--json", action="store_true")
    t.set_defaults(run=stats)
    args = p.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
