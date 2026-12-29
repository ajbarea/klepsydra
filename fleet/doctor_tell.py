#!/usr/bin/env python3
"""What fleet doctor tells the orchestrator by itself (#1247), and the warnings put off until a day (#1223).

fleet doctor put-off                    what is put off, until when and why
fleet doctor put-off CHECK DAY WHY...   that check's warning is quiet until DAY (year-month-day), then comes back
fleet doctor put-off --end CHECK        it comes back now

The rest is for doctor.sh. `given` prints what it needs to know at its start: each put-off, and since when each
problem has stood. `plan` takes the timer's run, one problem a line, and prints the message to send, or nothing;
`sent` says that message got there. Until it did, the next run's plan says it again, with what is true by then.

A problem is a check and what it is about: an agent, a pane, a file, or else its own words without the numbers
that move. It is told once, when two runs in a row have found it, and again when a warning has become a failure.
It is over when two runs in a row did not find it; only the end of a failure is told, be it a warning still. A
check that could not look (about "unread") says nothing of what it found before. The two runs are what
Prometheus calls `for` and `keep_firing_for`: https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/"""

import contextlib
import datetime as dt
import fcntl
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

STATE = Path(os.environ.get("FLEET_STATE") or Path.home() / ".local/state/fleet-orchestrator")
SEEN = STATE / "doctor-told.json"  # the problems that stand, and which of them he was told
PUT_OFF = STATE / "doctor-put-off.json"
LOCK = STATE / ".doctor-tell.lock"
RUNS = 2  # in a row, before a problem is told or counts as over
UNREAD = "unread"  # what a check is about when it could not look
WAIT = 10.0  # seconds for the lock: the timer's run has two minutes for all it does
SEP = "\x1f"  # between what a line is about
MOST = 8  # problems spelled out in one message; the others are named
WIDTH = 320  # characters of what is wrong; a command is never cut
NAME = 80  # and of a name: a longer subject is the line's own words
NAMES = {"warn": "warning", "FAIL": "failure"}


class Refused(Exception):
    """What cannot be done, in words for the one who asked."""


def now() -> float:
    return float(os.environ.get("FLEET_NOW") or time.time())


def today() -> str:
    return dt.date.fromtimestamp(now()).isoformat()


@contextlib.contextmanager
def alone() -> Iterator[None]:
    """One process at a time reads and writes the two files."""
    STATE.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a") as f:
        until = time.monotonic() + WAIT
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > until:
                    raise OSError(f"another fleet doctor holds {LOCK}") from None
                time.sleep(0.05)
        yield


def load(path: Path, needs: dict[str, type]) -> list[dict]:
    """PATH's rows. A row that lacks one of NEEDS is dropped, and a file that does not read has none: a problem
    is then told once too often, which is better than never."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return []
    return [r for r in rows if isinstance(r, dict) and all(isinstance(r.get(k), t) for k, t in needs.items())] if isinstance(rows, list) else []


def problems() -> list[dict]:
    """`told` is what he last heard of it and `owes` whether he is to hear the end of its check's failure; `sending`
    and `ending` are the same for a message on its way."""
    return load(SEEN, {"check": str, "about": str, "status": str, "detail": str, "who": str, "do": str, "since": int, "runs": int, "fails": int, "gone": int, "told": str, "sending": str, "owes": int, "ending": int})


def put_offs() -> list[dict]:
    rows = load(PUT_OFF, {"check": str, "about": list, "until": str, "why": str, "at": int, "gone": int})
    return [p for p in rows if all(isinstance(a, str) for a in p["about"])]


def save(path: Path, rows: list[dict]) -> None:
    fd, tmp = tempfile.mkstemp(dir=STATE, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def one_line(text: str) -> str:
    """TEXT with nothing in it that could move a terminal's cursor or end the line."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


# --- the message ---


def stands(name: str, text: str) -> bool:
    """Whether NAME is in TEXT as a whole word: agent-1 is not in agent-10."""
    return bool(re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text))


def spelled(e: dict, about: list[str]) -> str:
    """One problem: the check, what is wrong, who can act and how. ABOUT is what is new in it: a cut never hides one."""
    what, do = one_line(e["detail"]), one_line(e["do"])
    if do:
        what = what.removesuffix(do)
    what = what.rstrip(" :.")
    if len(what) > WIDTH:
        whole, what = what, what[: WIDTH - 1] + "…"
        if hid := [a for a in map(one_line, about) if len(a) <= NAME and stands(a, whole) and not stands(a, what)]:
            what += f" also {', '.join(hid[:MOST])}" + (f" and {len(hid) - MOST} more" if len(hid) > MOST else "")
    return f"- {NAMES[e['status']]}, {one_line(e['check'])}: {what}. For {'AJ' if e['who'] == 'user' else 'you'}" + (f": {do.removeprefix('AJ runs, ')}" if do else ".")


def message(new: list[dict], over: list[str]) -> str:
    """NEW are the problems to tell, OVER the checks whose failure ended. "fleet-watch: " marks the fleet's own
    words (lib.sh, FLEET_PROMPT_RE)."""
    lines: dict[tuple[str, str], list[dict]] = {}  # one check may find the same thing about several agents: one line
    for e in sorted(new, key=lambda e: e["status"] != "FAIL"):
        lines.setdefault((e["check"], e["detail"]), []).append(e)
    told = list(lines.values())
    out = []
    if told:
        out = [f"fleet-watch: the fleet doctor found {len(told)} new problem{'s' if len(told) > 1 else ''}:", *(spelled(es[0], [e["about"] for e in es]) for es in told[:MOST])]
        if rest := told[MOST:]:
            out.append(f"- and {len(rest)} more, which `fleet doctor` spells out: {', '.join(dict.fromkeys(es[0]['check'] for es in rest))}")
    if over:
        out.append(("- " if out else "fleet-watch: fleet doctor: ") + f"no longer failing: {', '.join(over)}")
    return "\n".join(out)


# --- a run of the timer ---


def quiet(e: dict) -> int:
    """For how many runs a failure has been none: a warning, or not found."""
    return e["gone"] - min(e["fails"], 0)


def plan(rows: list[str]) -> str:
    """The message this run gives, and the state it leaves. Each row: STATUS CHECK WHO DO ABOUT DETAIL, with tabs
    between and "-" for no command; STATUS is warn, FAIL, or put for a warning that is put off."""
    found: dict[tuple[str, str], dict] = {}
    for row in rows:
        status, check, who, do, about, detail = row.split("\t")
        for a in about.split(SEP):
            if (e := found.get((check, a))) is None or (status == "FAIL" and e["status"] != "FAIL"):
                found[check, a] = {"check": check, "about": a, "status": status, "detail": detail, "who": who, "do": "" if do == "-" else do}
    at, kept = int(now()), []
    known = {(e["check"], e["about"]): e for e in problems()}
    for key, f in found.items():
        e = known.pop(key, None)
        e = e or {"since": at, "runs": 0, "fails": 0, "told": "", "owes": 0, "ending": 0, "gone": 0}
        if not e["ending"]:  # with its end unsaid it is the same failure still
            if e["gone"] >= RUNS:
                e |= {"since": at, "runs": 0, "fails": 0, "told": ""}
            elif e["told"] == "FAIL" and f["status"] == "FAIL" and quiet(e) >= RUNS:
                e["told"] = "warn"  # its end waits for another's, and it fails anew
        e |= f | {"gone": 0, "sending": "", "ending": 0, "runs": e["runs"] + 1}
        # Runs in a row as a failure, or below 0 as none.
        e["fails"] = max(e["fails"], 0) + 1 if f["status"] == "FAIL" else min(e["fails"], 0) - 1
        if e["status"] == "put":
            e |= {"told": "", "runs": 0}  # new on the day it comes back
        elif e["who"] != "nobody" and ((not e["told"] and e["runs"] >= RUNS) or (e["told"] == "warn" and e["fails"] >= RUNS)):
            e["sending"] = e["status"]
        kept.append(e)
    unread = {check for check, about in found if about == UNREAD}
    failing = {e["check"] for e in kept if e["status"] == "FAIL"}
    for e in known.values():
        e |= {"gone": e["gone"] + (e["check"] not in unread), "sending": "", "ending": 0}
        # What he was not told of is dropped at once, but for the end of a failure he is owed.
        if e["check"] in unread or e["owes"] or (e["told"] and e["gone"] < RUNS):
            kept.append(e)
    # The end of a check's failure is one line, when all he was told of have been quiet and nothing in it fails.
    owed: dict[str, list[dict]] = {}
    for e in kept:
        if e["owes"]:
            owed.setdefault(e["check"], []).append(e)
    over = [c for c, es in owed.items() if c not in failing | unread and all(quiet(e) >= RUNS for e in es)]
    for e in (e for c in over for e in owed[c]):
        e["ending"] = 1
    save(SEEN, kept)
    if PUT_OFF.exists():
        standing, left = {k for k, f in found.items() if f["status"] == "put"}, []
        for p in put_offs():
            if p["check"] not in unread:
                p["gone"] = 0 if any((p["check"], a) in standing for a in p["about"]) else p["gone"] + 1
            if p["until"] > today() and p["gone"] < RUNS:
                left.append(p)
        save(PUT_OFF, left)
    return message([e for e in kept if e["sending"] in NAMES], over)


def sent() -> None:
    kept = []
    for e in problems():
        if e["ending"] and e["gone"]:
            continue
        if e["sending"]:
            e["told"] = e["sending"]
        elif e["ending"] and e["told"] == "FAIL":
            e["told"] = "warn"  # so its next failure is news
        kept.append(e | {"owes": int(e["told"] == "FAIL" or (e["owes"] and not e["ending"])), "sending": "", "ending": 0})
    save(SEEN, kept)


def given() -> Iterator[str]:
    for p in put_offs():
        if p["until"] > today():
            yield from ("\t".join(("put", p["check"], str(a), p["until"], p["why"])) for a in p["about"])
    yield from ("\t".join(("since", e["check"], e["about"], str(e["since"]), "-")) for e in problems() if e["gone"] < RUNS)


# --- put-off, for people and agents ---


def put_off(args: list[str]) -> str:
    rows = [p for p in put_offs() if p["until"] > today()]
    if not args:
        return "\n".join(f"{p['check']}: put off until {p['until']}: {p['why']}" for p in rows) or "nothing is put off"
    if args[0] == "--end":
        if len(args) != 2:
            raise Refused("usage: fleet doctor put-off --end CHECK")
        left = [p for p in rows if p["check"].lower() != args[1].lower()]
        if len(left) == len(rows):
            raise Refused(f"{args[1]} is not put off" + (f"; these are: {', '.join(p['check'] for p in rows)}" if rows else "; nothing is"))
        save(PUT_OFF, left)
        return f"{args[1]}: no longer put off; the next fleet doctor shows it again if it still stands"
    if args[0].startswith("-") or len(args) < 3 or not (why := one_line(" ".join(args[2:]))):
        raise Refused("usage: fleet doctor put-off [CHECK DAY WHY... | --end CHECK]")
    try:
        day = dt.date.fromisoformat(args[1]).isoformat()
    except ValueError:
        raise Refused(f"the day is written year-month-day, such as {today()}: {args[1]}") from None
    if day <= today():
        raise Refused(f"{day} is not after today, {today()}")
    here = [e for e in problems() if not e["gone"]]
    mine = [e for e in here if e["check"].lower() == args[0].lower()]
    if not mine:
        names = ", ".join(dict.fromkeys(e["check"] for e in here))
        raise Refused(f"fleet doctor's last timed run has no warning named {args[0]}" + (f"; it has: {names}" if names else "; it has none"))
    if any(e["status"] == "FAIL" for e in mine):
        raise Refused(f"{mine[0]['check']} is failing: only a warning can be put off")
    check = mine[0]["check"]
    save(PUT_OFF, [*(p for p in rows if p["check"] != check), {"check": check, "about": [e["about"] for e in mine], "until": day, "why": why[:200], "at": int(now()), "gone": 0}])
    return f"{check}: put off until {day}: {why[:200]}"


def main(argv: list[str]) -> int:
    for stream in (sys.stdin, sys.stdout):  # a file name in a problem can hold any byte
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        with alone():
            match argv:
                case ["given"]:
                    print(*given(), sep="\n")
                case ["plan"]:
                    print(plan([x for x in sys.stdin.read().split("\n") if x]))
                case ["sent"]:
                    sent()
                case ["put-off", *args]:
                    print(put_off(args))
                case _:
                    print(__doc__, file=sys.stderr)
                    return 2
    except (Refused, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2 if isinstance(exc, Refused) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
