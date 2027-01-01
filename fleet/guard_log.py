#!/usr/bin/env python3
"""fleet guard: the fleet guard's refusals, and which of them were wrong (#941).

  fleet guard misfire [ID] [--suggestion | --right] [WHY...]
        mark a refusal wrong (ID is in its message; without one, this session's last).
        Quote WHY: a first word on its own is read as an ID.
        --suggestion: it was right, but the way it named does not work. --right: neither;
        this takes a mark back. The case is kept for the guard's tests.
  fleet guard misfires [--json]   the marked ones, each judged again by this checkout's guard
  fleet guard log [N]             the last N refusals (20), newest last
  fleet guard stats [--days N] [--json]
        refusals per 100 guarded calls and the share marked, over the last N days (7); then for
        helpers and for sessions, refusals by any guard: each one's, the share refused, repeats of a kind (#1011)

The guard writes one fleet.guard.refused line to the fleet log per refusal; the session's
transcript holds the call whole. A mark copies both, secrets redacted, to guard-misfires.jsonl
in the fleet's state folder, so a case outlives them. Nothing here runs a refused command:
judging again only reads it."""

import argparse
import collections
import datetime as dt
import importlib.util
import json
import math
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
SESSION = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")  # a test's payload has another


def load(path: str):
    """The module at PATH beside this file (python -I leaves its folder off the path)."""
    spec = importlib.util.spec_from_file_location(Path(path).stem, HERE / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rows(path: Path, *having: str) -> Iterator[dict]:
    """PATH's JSON objects, one a line, of the lines HAVING any of those texts; a torn line is skipped."""
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                if having and not any(x in line for x in having):
                    continue
                try:
                    d = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(d, dict):
                    yield d
    except OSError:
        return


def log_files() -> list[Path]:
    """The fleet log's files, oldest first: the full ones, then the current one."""
    return [f for f in (*sorted(LOG.glob("fleet_*.log")), LOG / "fleet.log") if f.is_file()]


def refusals() -> list[dict]:
    """Every refusal the fleet log holds, oldest first."""
    found = (r for f in log_files() for r in rows(f, "fleet.guard.refused"))
    return [r for r in found if r.get("event") == "fleet.guard.refused" and all(isinstance(r.get(k), str) for k in ("run_id", "ts", "rule"))]


def projects() -> set[Path]:
    """Each config folder's transcripts, once: two folders may share them."""
    return {d.resolve() for d in HOME.glob(".claude*/projects") if d.is_dir()}


def tool_calls(d: dict) -> list[dict]:
    """The tool calls one transcript line holds."""
    message = d.get("message")
    blocks = message.get("content") if isinstance(message, dict) else None
    return [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use"] if isinstance(blocks, list) else []


def call_of(r: dict) -> dict | None:
    """The call R refused, whole, from its session's transcript or a subagent's."""
    sid, tid = r.get("session_id") or "", r.get("tool_use_id") or ""
    if not SESSION.fullmatch(sid) or not tid:
        return None
    for root in projects():
        for f in (*root.glob(f"*/{sid}.jsonl"), *root.glob(f"*/{sid}/**/*.jsonl")):
            for d in rows(f, tid):
                if not d.get("cwd"):  # an API request's copy of the call: its folder is not known
                    continue
                for b in tool_calls(d):
                    if b.get("id") == tid and isinstance(b.get("input"), dict):
                        return {"tool": str(b.get("name")), "input": b["input"], "cwd": str(d["cwd"])}
    return None


def marks() -> dict[str, dict]:
    """id: its last mark."""
    return {m["id"]: m for m in rows(MARKS) if isinstance(m.get("id"), str) and isinstance(m.get("refusal"), dict)}


def plain(text: object) -> str:
    """TEXT as one line a terminal only prints: no escape in it reaches the terminal."""
    return "".join(c if c.isprintable() else "?" for c in " ".join(str(text).split()))


def what(r: dict, width: int = 100) -> str:
    """R's call on one line: its command, or the file it writes."""
    text = plain(r.get("command") or f"({r.get('check') or r.get('rule')}: no command in the log)")
    return text if len(text) <= width else text[: width - 3] + "..."


def clean(held: dict) -> dict:
    """HELD with its secrets redacted: by the guard's patterns (a key block, curl -u) first,
    then by trace.py's, which know what a key's name says of its value."""
    redact = load("guard/fleet_guard.py").redact

    def each(x: object) -> object:
        if isinstance(x, dict):
            return {redact(str(k)): each(v) for k, v in x.items()}
        return [each(v) for v in x] if isinstance(x, list) else redact(x) if isinstance(x, str) else x

    # Their mark would read as two redirects in a command judged again.
    return json.loads(json.dumps(load("trace.py").scrub(each(held))).replace("<redacted>", "REDACTED"))


def misfire(args: argparse.Namespace) -> int:
    words = list(args.words)
    rid = words.pop(0) if words and not re.search(r"\s", words[0]) else None
    all_ = refusals()
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if rid:
        found = [r for r in all_ if r["run_id"] == rid]
        if not found:
            return fail(f"no refusal {plain(rid)} on record. An id has 12 characters; quote the reason: fleet guard misfire ID 'why'")
    elif sid:
        found = [r for r in all_ if r.get("session_id") == sid]
        if not found:
            return fail("no refusal of this session on record; name one by its id (fleet guard log)")
    else:
        near = f"outside a session, name the refusal by its id. The last one is {all_[-1]['run_id']}: {what(all_[-1])}" if all_ else ""
        return fail(near or "no refusal on record")
    r = found[-1]
    mark = "suggestion" if args.suggestion else "right" if args.right else "wrong"
    call = call_of(r)
    safe = clean({"why": " ".join(words), "refusal": r, "call": call})
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = json.dumps({"id": r["run_id"], "ts": now, "mark": mark, "by": sid or "", **safe, "redacted": safe["call"] != call})
    MARKS.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(MARKS, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)  # it holds whole commands
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    said = {"wrong": "wrong", "suggestion": "right, with a way that does not work", "right": "right"}[mark]
    print(f"marked {r['run_id']} ({r['rule']}) {said}: {what(r)}")
    return 0


def judge(call: dict, guard) -> str | None:
    """What this checkout's guard says of CALL now: the rule, or None when it passes."""
    v = guard.decide(json.dumps({"tool_name": call["tool"], "tool_input": call["input"], "cwd": call["cwd"]}), str(HOME))
    return v[0] if v else None


def misfires(args: argparse.Namespace) -> int:
    guard = load("guard/fleet_guard.py")
    shown = 0
    for m in marks().values():
        if m.get("mark") not in ("wrong", "suggestion"):
            continue
        shown += 1
        r, call = m["refusal"], m.get("call")
        whole = isinstance(call, dict) and all(isinstance(call.get(k), t) for k, t in (("tool", str), ("input", dict), ("cwd", str)))
        now = judge(call, guard) if whole else "unknown"
        if args.json:
            print(json.dumps({**m, "now": now}))
            continue
        lost = "no transcript held its call" if r.get("tool_use_id") else "its log line names no call: the installed guard is older than #941; it needs an update (docs/fleet-guard.md, Install)"
        state = f"not judged again: {lost}" if not whole else "passes now" if now is None else f"still refused ({now})"
        note = "; its secrets are redacted, so it may read otherwise" if m.get("redacted") else ""
        print(f"{m['id']} {plain(r.get('ts'))[:16]} {r.get('rule')}/{r.get('check')} marked {m['mark']}: {state}{note}\n  why: {plain(m.get('why') or '(not said)')}")
        if whole and "command" in call["input"]:
            cwd = call["cwd"]
            cwd = str(Path(cwd).relative_to(HOME)) if cwd and Path(cwd).is_relative_to(HOME) else cwd
            print(f"  case: {(call['input']['command'], '' if cwd == '.' else cwd)!r}")  # test_guard.py's row: the command, the cwd from home
        else:
            print(f"  call: {what(r)}")
    if not shown and not args.json:
        print("no refusal is marked wrong")  # logcheck: ignore[refusal-without-inputs] # the empty list's answer: nothing was refused
    return 0


def log(args: argparse.Namespace) -> int:
    if args.n < 1:
        return fail("fleet guard log takes a count of 1 or more")
    seen = marks()
    for r in refusals()[-args.n :]:
        mark = f" [{seen[r['run_id']].get('mark')}]" if r["run_id"] in seen else ""
        rule = f"{r['rule']}/{r['check']}" if r.get("check") else r["rule"]  # the check is on record since #941
        at = f" at {plain(r['at'])}: {plain(r['matched'])} | in:" if r.get("at") and r.get("matched") else ""
        print(f"{plain(r['run_id'])} {plain(r['ts'])[:19]}Z {plain(rule)}{mark}{at} {what(r)}")
    return 0


REFUSED = re.compile(r"(?:<tool_use_error>)?PreToolUse:\w+ hook error: (.*)", re.S)


def refused_kind(block: object) -> str | None:
    """What a tool result BLOCK was refused for, as one text for every call of that kind: the
    message's first words with the names in it left out. None when no hook refused it."""
    if not isinstance(block, dict) or block.get("type") != "tool_result" or not block.get("is_error"):
        return None
    m = REFUSED.match(block["content"]) if isinstance(block.get("content"), str) else None
    if not m:
        return None
    rule = re.match(r"fleet-guard \([\w-]+\): ", m[1])  # (its rule is in brackets, as a name may be)
    head = rule[0] if rule else ""
    return head + " ".join(re.sub(r"`[^`]*`|\([^)]*\)?|\S*[/$~'\"\d]\S*", "_", m[1][len(head) : len(head) + 200]).split()[:8])


def transcripts(since: str) -> tuple[int, dict[str, dict[str, collections.Counter]]]:
    """What the transcripts hold since SINCE (UTC, ISO): how many guarded calls, each counted once
    by its id (a resumed session copies its history), and for each agent that made any call, a
    helper or a session, how often a hook refused it, by kind. A helper's own file holds its calls."""
    start = dt.datetime.fromisoformat(since.replace("Z", "+00:00")).timestamp()
    ids, refused = set(), set()
    agents: dict[str, dict[str, collections.Counter]] = {"helpers": {}, "sessions": {}}
    for f in (f for root in projects() for f in root.rglob("*.jsonl")):
        try:
            if f.stat().st_mtime < start:
                continue
        except OSError:
            continue
        mine = agents["helpers" if "subagents" in f.parts else "sessions"]
        for d in rows(f, '"tool_use"', "hook error: "):
            if not isinstance(d.get("timestamp"), str) or d["timestamp"] < since:
                continue
            called = tool_calls(d)
            ids.update(b["id"] for b in called if b.get("name") in GUARDED and isinstance(b.get("id"), str))
            if called:
                mine.setdefault(f.stem, collections.Counter())
            content = d["message"].get("content") if isinstance(d.get("message"), dict) else None
            for b in content if isinstance(content, list) else ():
                if (kind := refused_kind(b)) and b.get("tool_use_id") not in refused:
                    refused.add(b.get("tool_use_id"))
                    mine.setdefault(f.stem, collections.Counter())[kind] += 1
    return len(ids), agents


def agent_stats(agents: dict[str, collections.Counter]) -> dict:
    """The numbers the agent card is judged by (#1011): how many refusals an agent meets, how many
    agents meet any, and how often one meets a kind again."""
    total, met = sum(c.total() for c in agents.values()), sum(1 for c in agents.values() if c)
    again = collections.Counter()
    first = collections.Counter()
    for c in agents.values():
        first.update(c.keys())
        again.update({k: n - 1 for k, n in c.items() if n > 1})
    kinds = sorted(first, key=lambda k: (-first[k] - again[k], k))[:10]
    return {
        "agents": len(agents),
        "refused": met,
        "share_refused": round(met / len(agents), 3) if agents else None,
        "refusals": total,
        "per_agent": round(total / len(agents), 2) if agents else None,
        "repeats": again.total(),
        "kinds": [{"kind": k, "agents": first[k], "repeats": again[k]} for k in kinds],
    }


def stats(args: argparse.Namespace) -> int:
    first = next((r["ts"] for f in log_files() for r in rows(f) if isinstance(r.get("ts"), str)), None)
    if first is None:
        return fail(f"no fleet log in {LOG}, so no refusal to count")
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=args.days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    since = max(since, first)  # no rate over days before the log begins
    mine = [r for r in refusals() if r["ts"] >= since and SESSION.fullmatch(r.get("session_id") or "")]
    seen = marks()
    kinds = collections.Counter(seen[r["run_id"]].get("mark") if r["run_id"] in seen else "unmarked" for r in mine)
    calls, agents = transcripts(since)
    met = {who: agent_stats(agents[who]) for who in ("helpers", "sessions")}
    bad = kinds["wrong"] + kinds["suggestion"]
    d = {
        "since": since,
        "calls": calls,
        "refusals": len(mine),
        "per_100_calls": round(100 * len(mine) / calls, 1) if calls else None,
        "marked": {k: kinds[k] for k in ("wrong", "suggestion", "right", "unmarked")},
        "misfire_share_at_least": round(bad / len(mine), 3) if mine else None,
        "by_rule": dict(collections.Counter(r["rule"] for r in mine).most_common()),
        **met,
        "by_check": dict(collections.Counter(r["check"] for r in mine if r.get("check")).most_common()),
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
    for who, m in met.items():
        # Often repeated: an unclear message or a wrong rule. Met once by many: a line for the agent card.
        if m["agents"]:
            print(f"{who}, by any guard: {m['refused']} of {m['agents']} refused at least once; {m['refusals']} refusals, {m['per_agent']} each, {m['repeats']} of them a kind it had met")
        for k in m["kinds"][:5]:
            print(f"  {k['agents']} {who}, {k['repeats']} repeats: {plain(k['kind'])}")
    return 0


def fail(why: str) -> int:
    print(f"fleet guard: {why}", file=sys.stderr)
    return 1


def days(text: str) -> float:
    n = float(text)
    if not (math.isfinite(n) and 0 < n <= 3650):
        raise ValueError(text)
    return n


def main() -> int:
    p = argparse.ArgumentParser(prog="fleet guard", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("misfire", allow_abbrev=False, help="mark a refusal wrong")
    which = m.add_mutually_exclusive_group()
    which.add_argument("--suggestion", action="store_true", help="the refusal was right, the way it named does not work")
    which.add_argument("--right", action="store_true", help="the refusal and its way were right")
    m.add_argument("words", nargs="*", metavar="[ID] WHY")
    s = sub.add_parser("misfires", allow_abbrev=False, help="the marked ones, judged again")
    s.add_argument("--json", action="store_true")
    s.set_defaults(run=misfires)
    n = sub.add_parser("log", allow_abbrev=False, help="the last refusals")
    n.add_argument("n", nargs="?", type=int, default=20, metavar="N")
    n.set_defaults(run=log)
    t = sub.add_parser("stats", allow_abbrev=False, help="refusals per 100 calls")
    t.add_argument("--days", type=days, default=7)
    t.add_argument("--json", action="store_true")
    t.set_defaults(run=stats)
    if sys.argv[1:2] == ["misfire"]:  # its flags may stand between the id and the reason
        return misfire(m.parse_intermixed_args(sys.argv[2:]))
    args = p.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
