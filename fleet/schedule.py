#!/usr/bin/env python3
"""fleet schedule: the orchestrator's recurring checks and one-shots, kept by the fleet (#444).

  fleet schedule add ID (--cron "M H DOM MON DOW" [--once] | --at "YYYY-MM-DD HH:MM" | --in 20m|2h|1d)
                        (--prompt TEXT | --prompt-file FILE)   add a job, or replace ID's
  fleet schedule list [--json]                                 every job and when it is next due
  fleet schedule rm ID...                                      drop jobs
  fleet schedule tick                                          one pass (fleet-schedule.timer, each minute)
  fleet schedule --doctor                                      fleet doctor's line

A job lives in $FLEET_STATE/schedule.json, not in a session, so it outlives every
orchestrator: each pass sends the jobs that are due, as one message, to the pane
orchestrator.pane names, through `fleet send`. One that cannot go (AJ typing in
that pane, a usage limit, an orchestrator move under way or a rotation of his due, no
orchestrator) waits for the next pass and says when it was due. One whose send timed out
after its paste began is not sent again, since it may have reached the pane. A cron job is then due at its next time after
the send, so missed times collapse into one late send; a one-shot is dropped once
sent. Cron fields are numbers, `*`, ranges, lists and steps, in local time; day of
month and day of week match either one when both are set, as cron does.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE))  # -I leaves it out
from stopped import stopped  # noqa: E402

STATE = Path(
    os.environ.get("FLEET_STATE") or Path.home() / ".local/state/fleet-orchestrator"
)
FILE = STATE / "schedule.json"
LOCK = STATE / ".schedule.lock"
OVERDUE_S = 900  # the doctor warns on a job this late
ONCE_MAX_AHEAD_S = 300 * 86400  # a one-shot cron further off than this is a passed date
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,47}$")
FIELDS = (
    ("minute", 0, 59),
    ("hour", 0, 23),
    ("day of month", 1, 31),
    ("month", 1, 12),
    ("day of week", 0, 7),
)
# What `fleet send` printed when the text reached the pane: sent or queued, kept (the
# fleet delivers it itself, once a move of that pane is over), or left in
# its box (held: Enter did not take; mixed: beside text typed meanwhile), where it is
# seen and a second send would only duplicate it (the resume service's inbox rule).
SEND_OK = {"sent", "queued", "kept", "held", "mixed"}
# A send still running at SEND_TIMEOUT_S is stopped with everything it started. Once
# its paste began (lib.sh's deliver_now marks FLEET_SEND_MARK first) it counts as
# possibly delivered (timeout): a second send could deliver it twice. Stopped before
# that (timeout-unpasted), nothing was typed, so it waits for the next pass like any
# other send that did not go. heph_move's 360 s tick-lock wait counts on 180.
SEND_TIMEOUT_S = 180
TICK_LOCK = STATE / ".schedule-tick.lock"


def now() -> float:
    return float(os.environ.get("FLEET_NOW") or time.time())


def flog(level: str, message: str, **kv: object) -> None:
    """One line in the fleet log, written by lib.sh's flog (its fields, rotation and trace ids)."""
    args = [f"{k}={v}" for k, v in kv.items()]
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            [
                "bash",
                "-c",
                'FLEET_TARGET=fleet::schedule; . "$1/lib.sh" && shift && flog "$@"',
                "flog",
                str(HERE),
                level,
                message,
                *args,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )


# --- cron ---


def parse_field(text: str, lo: int, hi: int, name: str) -> set[int]:
    out: set[int] = set()
    for part in text.split(","):
        m = re.fullmatch(r"(\*|\d+(?:-\d+)?)(?:/(\d+))?", part)
        if not m:
            raise ValueError(f"{name}: cannot read {part!r}")
        rng, step = m.group(1), int(m.group(2) or 1)
        if step < 1:
            raise ValueError(f"{name}: step must be 1 or more")
        if rng == "*":
            a, b = lo, hi
        elif "-" in rng:
            a, b = map(int, rng.split("-"))
        else:
            a = b = int(rng)
            if m.group(2):  # "5/15": from 5 to the end, every 15
                b = hi
        if not (lo <= a <= b <= hi):
            raise ValueError(f"{name}: {part!r} is outside {lo}-{hi}")
        out.update(range(a, b + 1, step))
    return out


def parse_cron(expr: str) -> list[set[int]]:
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError(
            "a cron expression has 5 fields: minute hour day-of-month month day-of-week"
        )
    sets = [
        parse_field(p, lo, hi, n) for p, (n, lo, hi) in zip(parts, FIELDS, strict=True)
    ]
    if 7 in sets[4]:
        sets[4] = (sets[4] - {7}) | {0}
    return sets


def day_matches(expr: str, sets: list[set[int]], day: dt.date) -> bool:
    if day.month not in sets[3]:
        return False
    dom_any, dow_any = expr.split()[2].startswith("*"), expr.split()[4].startswith("*")
    dom = day.day in sets[2]
    dow = (day.isoweekday() % 7) in sets[4]
    if dom_any or dow_any:
        return dom and dow
    return dom or dow


def next_cron(expr: str, after: float) -> float:
    """The first time after AFTER (epoch) that EXPR matches, in local time."""
    sets = parse_cron(expr)
    start = dt.datetime.fromtimestamp(after).replace(
        second=0, microsecond=0
    ) + dt.timedelta(minutes=1)
    hours, minutes = sorted(sets[1]), sorted(sets[0])
    for d in range(0, 366 * 5):
        day = start.date() + dt.timedelta(days=d)
        if not day_matches(expr, sets, day):
            continue
        for h in hours:
            for mi in minutes:
                t = dt.datetime.combine(day, dt.time(h, mi))
                # In the hour a fall-back repeats, a wall time can map before AFTER.
                if t >= start and t.timestamp() > after:
                    return t.timestamp()
    raise ValueError(f"{expr!r} never matches")


def parse_at(text: str, base: float) -> float:
    m = re.fullmatch(r"(\d+)([mhd])", text.strip())
    if m:
        secs = int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)]
        return float(int((base + secs + 59) // 60) * 60)
    try:
        return dt.datetime.strptime(text.strip(), "%Y-%m-%d %H:%M").timestamp()
    except ValueError:
        raise ValueError(
            f"cannot read the time {text!r}: give YYYY-MM-DD HH:MM"
        ) from None


# --- the file ---


@contextlib.contextmanager
def locked() -> Iterator[None]:
    STATE.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a") as fh:
        deadline = time.monotonic() + 120
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    sys.exit(
                        "fleet schedule: another pass held the lock for 2 min; try again"
                    )
                time.sleep(0.2)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def load() -> list[dict]:
    try:
        data = json.loads(FILE.read_text())
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError) as e:
        sys.exit(
            f"fleet schedule: {FILE} does not read as JSON ({e}); fix or remove it"
        )
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        sys.exit(f"fleet schedule: {FILE} has no jobs list; fix or remove it")
    # A job a hand edit left without its prompt or due time is skipped, never sent,
    # and kept as it is by save: nothing is dropped unread.
    good = [j for j in jobs if readable(j)]
    UNREADABLE[:] = [j for j in jobs if not readable(j)]
    return good


def readable(j: object) -> bool:
    return (
        isinstance(j, dict)
        and bool(ID_RE.match(str(j.get("id", ""))))
        and isinstance(j.get("prompt"), str)
        and isinstance(j.get("next"), int)
    )


UNREADABLE: list = []  # the jobs the last load() skipped, written back by save()


def save(jobs: list[dict]) -> None:
    tmp = FILE.with_name(f"{FILE.name}.{os.getpid()}")
    tmp.write_text(
        json.dumps({"version": 1, "jobs": jobs + UNREADABLE}, indent=1) + "\n"
    )
    tmp.replace(FILE)


def when(t: float | None) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%a %m-%d %H:%M") if t else "-"


# --- commands ---


def cmd_add(a: argparse.Namespace) -> int:
    if not ID_RE.match(a.id):
        print(
            f"fleet schedule: an id is lowercase letters, digits, . _ - (up to 48): {a.id!r}",
            file=sys.stderr,
        )
        return 2
    try:
        prompt = a.prompt if a.prompt is not None else Path(a.prompt_file).read_text()
    except OSError as e:
        print(f"fleet schedule: cannot read the prompt file: {e}", file=sys.stderr)
        return 2
    if not prompt.strip():
        print("fleet schedule: the prompt is empty", file=sys.stderr)
        return 2
    if a.once and not a.cron:
        print("fleet schedule: --once goes with --cron", file=sys.stderr)
        return 2
    t0 = now()
    try:
        job: dict = {"id": a.id, "prompt": prompt.strip(), "added": int(t0)}
        if a.cron:
            parse_cron(a.cron)
            first = int(next_cron(a.cron, t0))
            if a.once:  # its next match only: a session cron that was a one-shot
                # A cron has no year: a one-shot whose date passed (it fired in the
                # last session, or its time fell inside the move) would next match a
                # year on. Refused, so the move hands it to the new face to judge.
                if first - t0 > ONCE_MAX_AHEAD_S:
                    print(
                        f"fleet schedule: a one-shot whose time has passed (its next match is {when(first)})",
                        file=sys.stderr,
                    )
                    return 2
                job |= {"at": first, "next": first}
            else:
                job |= {"cron": " ".join(a.cron.split()), "next": first}
        else:
            at = parse_at(a.at or a.in_, t0)
            if at <= t0 - 60:
                print(f"fleet schedule: {when(at)} has passed", file=sys.stderr)
                return 2
            job |= {"at": int(at), "next": int(at)}
    except ValueError as e:
        print(f"fleet schedule: {e}", file=sys.stderr)
        return 2
    with locked():
        jobs = load()
        old = next((j for j in jobs if j["id"] == a.id), None)
        jobs = [j for j in jobs if j["id"] != a.id] + [job]
        save(jobs)
    verb = "replaced" if old else "added"
    flog(
        "INFO",
        f"schedule job {verb}",
        event="fleet.schedule.added",
        job=a.id,
        kind="cron" if a.cron else "at",
        next=when(job["next"]),
    )
    print(f"{verb} {a.id}: next {when(job['next'])}")
    return 0


def cmd_rm(a: argparse.Namespace) -> int:
    with locked():
        jobs = load()
        gone = [j["id"] for j in jobs if j["id"] in a.ids]
        save([j for j in jobs if j["id"] not in a.ids])
    for i in a.ids:
        print(f"removed {i}" if i in gone else f"no job {i}")
    if gone:
        flog(
            "INFO",
            "schedule jobs removed",
            event="fleet.schedule.removed",
            jobs=" ".join(gone),
        )
    return 0 if len(gone) == len(a.ids) else 1


def cmd_list(a: argparse.Namespace) -> int:
    jobs = sorted(load(), key=lambda j: j.get("next", 0))
    if UNREADABLE:
        print(
            f"fleet schedule: {len(UNREADABLE)} job(s) in {FILE} do not read (an id, prompt or next "
            "a hand edit broke); kept, never sent: fix or remove them",
            file=sys.stderr,
        )
    if a.json:
        json.dump(jobs, sys.stdout, indent=1)
        print()
        return 0
    if not jobs:
        print("no scheduled jobs")
        return 0
    for j in jobs:
        kind = f"cron {j['cron']}" if "cron" in j else f"once {when(j.get('at'))}"
        late = f" (held: {j['held']})" if j.get("held") else ""
        prompt = " ".join(j["prompt"].split())
        print(
            f"{j['id']}\t{kind}\tnext {when(j.get('next'))}{late}\t{prompt[:90]}{'…' if len(prompt) > 90 else ''}"
        )
    return 0


def orchestrator_pane() -> str | None:
    """His pane, only while he still runs in it (lib.sh's orch_runs, keepalive's test): a
    record from before a tmux restart can name a pane id another agent now holds."""
    cmd = os.environ.get("FLEET_ORCH_PANE_CMD")
    argv = (
        [cmd]
        if cmd
        else [
            "bash",
            "-c",
            '. "$1/lib.sh" && orch_runs && orchestrator',
            "orch",
            str(HERE),
        ]
    )
    try:
        r = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    p = r.stdout.strip()
    return p if r.returncode == 0 and re.fullmatch(r"%\d+", p) else None


def rotation_hold(t: float) -> bool:
    """lib.sh's rotation_hold (#444): the orchestrator's rotation waits for quiet, so the
    fleet's own senders hold. Asked of lib.sh itself, the one copy of the rule keepalive
    also calls; an unreadable answer holds nothing."""
    try:
        r = subprocess.run(
            ["bash", "-c", '. "$1/lib.sh" && rotation_hold', "hold", str(HERE)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            env={**os.environ, "FLEET_NOW": str(int(t))},
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def send(pane: str, text: str) -> str:
    cmd = os.environ.get("FLEET_SEND_CMD")
    argv = [cmd] if cmd else ["bash", str(HERE / "send.sh")]
    mark = STATE / f".send-mark-{os.getpid()}"
    mark.unlink(missing_ok=True)
    try:
        # Its own process group: a timeout then stops the subshell that types, which
        # outlives the bash that started it.
        proc = subprocess.Popen(
            [*argv, pane, "-"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            start_new_session=True,
            env={**os.environ, "FLEET_SEND_MARK": str(mark)},
        )
    except OSError as e:
        return f"error: {e}"
    try:
        out, _ = proc.communicate(text, timeout=SEND_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.SubprocessError):
            proc.communicate(timeout=10)
        pasted = mark.exists()
        mark.unlink(missing_ok=True)
        return "timeout" if pasted else "timeout-unpasted"
    mark.unlink(missing_ok=True)
    lines = out.strip().splitlines()
    return lines[-1].strip() if lines else f"exit {proc.returncode}"


def message(due: list[dict], t: float) -> str:
    parts = []
    for j in due:
        late = f", late: due {when(j['next'])}" if t - j["next"] > 120 else ""
        parts.append(f"[fleet schedule: {j['id']}{late}] {j['prompt']}")
    return "\n\n".join(parts)


def cmd_tick(_: argparse.Namespace) -> int:
    """Send what is due. The job file's lock is held only to read and to write back, never
    across the send (an add would wait on it); a second pass at once does nothing."""
    t = now()
    STATE.mkdir(parents=True, exist_ok=True)
    with TICK_LOCK.open("a") as tick:
        try:
            fcntl.flock(tick, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        with locked():
            due = sorted(
                (j for j in load() if j.get("next", 0) <= t), key=lambda j: j["next"]
            )
        if not due:
            return 0
        # Decided under the tick lock, which a move of the orchestrator holds throughout:
        # the pane read here is the one on record once any move has finished.
        halted = stopped()  # fleet stop --all: the jobs are kept, and go after fleet start
        due_rotation = not halted and rotation_hold(t)
        pane = None if halted or due_rotation else orchestrator_pane()
        if halted:
            result = "stopped"
        elif due_rotation:
            result = "rotating"
        elif pane is None:
            result = "no-orchestrator"
        else:
            result = send(pane, message(due, t))
        sent_next = {j["id"]: j["next"] for j in due}
        newly_held: list[str] = []
        with locked():
            jobs = load()
            kept = []
            for j in jobs:
                # A job added, replaced or removed during the send is left as it now is.
                if sent_next.get(j["id"]) != j.get("next"):
                    kept.append(j)
                    continue
                if result in SEND_OK or result == "timeout":
                    j.pop("held", None)
                    j["fired"] = int(t)
                    if "cron" in j:
                        try:
                            j["next"] = int(next_cron(j["cron"], t))
                        except (
                            ValueError
                        ) as e:  # never again in 5 years: dropped, not resent
                            flog(
                                "WARN",
                                "schedule job dropped",
                                event="fleet.schedule.dropped",
                                job=j["id"],
                                why=str(e),
                            )
                            continue
                        kept.append(j)
                else:
                    if j.get("held") != result:
                        newly_held.append(j["id"])
                    j["held"] = result
                    kept.append(j)
            save(kept)
        # One log line a tick, outside the job file's lock (each flog starts a bash).
        if newly_held:
            flog(
                "WARN",
                "schedule jobs held",
                event="fleet.schedule.held",
                jobs=" ".join(sorted(newly_held)),
                due=when(min(sent_next[i] for i in newly_held)),
                result=result,
            )
    if result == "timeout":
        flog(
            "WARN",
            "schedule send timed out; its jobs may have reached the pane, so none is sent again",
            event="fleet.schedule.timeout",
            jobs=" ".join(sorted(sent_next)),
            pane=pane or "",
            timeout_s=SEND_TIMEOUT_S,
        )
    elif result in SEND_OK:
        flog(
            "INFO",
            "schedule jobs sent",
            event="fleet.schedule.fired",
            jobs=" ".join(sorted(sent_next)),
            pane=pane or "",
            result=result,
        )
    return 0


def doctor_line() -> str:
    t = now()
    try:
        jobs = load()
    except SystemExit as e:
        return f"FAIL\t{e}"
    sc = os.environ.get("FLEET_SYSTEMCTL", "systemctl")
    try:
        active = (
            subprocess.run(
                [sc, "--user", "is-active", "--quiet", "fleet-schedule.timer"],
                check=False,
                timeout=10,
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        active = False
    if not active:
        return "FAIL\ttimer not active: fleet install, then fleet cutover" + (
            f"; {len(jobs)} jobs wait" if jobs else ""
        )
    if not jobs:
        return "ok\ttimer active; no jobs"
    over = [j for j in jobs if t - j.get("next", t) > OVERDUE_S]
    nxt = min(jobs, key=lambda j: j.get("next", 0))
    if over:
        j = over[0]
        return f"warn\t{j['id']} overdue since {when(j['next'])} ({j.get('held', 'not sent')}); {len(jobs)} jobs"
    return f"ok\ttimer active; {len(jobs)} jobs; next {nxt['id']} at {when(nxt.get('next'))}"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["--doctor"]:
        print(doctor_line())
        return 0
    ap = argparse.ArgumentParser(
        prog="fleet schedule", description=__doc__.split("\n\n")[0]
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add", help="add a job, or replace one with the same id")
    p.add_argument("id")
    when_g = p.add_mutually_exclusive_group(required=True)
    when_g.add_argument("--cron", help='"M H DOM MON DOW", local time')
    when_g.add_argument("--at", help='"YYYY-MM-DD HH:MM", local time, once')
    p.add_argument(
        "--once", action="store_true", help="with --cron: its next match only"
    )
    when_g.add_argument(
        "--in", dest="in_", metavar="N[m|h|d]", help="once, this long from now"
    )
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--prompt")
    what.add_argument("--prompt-file")
    p.set_defaults(fn=cmd_add)
    p = sub.add_parser("list", help="every job and when it is next due")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("rm", help="drop jobs")
    p.add_argument("ids", nargs="+")
    p.set_defaults(fn=cmd_rm)
    p = sub.add_parser("tick", help="one pass: send the jobs that are due")
    p.set_defaults(fn=cmd_tick)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
