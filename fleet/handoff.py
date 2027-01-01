#!/usr/bin/env python3
"""The orchestrator's handoff state (klepsydra#582): one JSON file a new orchestrator
session is given at its start, so a handover needs no hand steps and no long read.

    handoff.py write OUT        validate the state on stdin, then write it to OUT whole
    handoff.py check FILE       exit 1, naming each missing or mistyped field, unless valid
    handoff.py render FILE      the state as the text a SessionStart hook adds to context
    handoff.py show FILE        the same, never cut
    handoff.py import-crons FILE [IDS]
                                add a cron-prompts JSON list ([{cron, prompt}]) to fleet
                                schedule, each under an id from its content (cron-<sha8>);
                                the one entry on a schedule replaces the one job an earlier
                                list (its ids in IDS) added on it

fleet/handoff.sh gathers the state from the live fleet; this file holds the rules for
what a valid state is and how it reads. Every status section carries the time it was
checked (checked.<section>), and one older than its window renders as "unverified
since HH:MM" (klepsydra#759: a stale line repeated to AJ as fact)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # -I leaves it out; last, as this folder has a trace.py too
import plain_text  # noqa: E402

HERE = Path(__file__).resolve().parent
VERSION = 1
# Each status section, and how long its check stands before it reads as unverified.
WINDOWS = {
    "workers": 600,
    "watcher": 600,
    "capacity": 900,
    "schedule": 3600,
    "session_crons": 3600,
    "next_slots": 3600,
    "asks": 3600,
}
REQUIRED: dict[str, type | tuple[type, ...]] = {
    "v": int,
    "written_at": int,
    "written_by": dict,
    "orchestrator": dict,
    "workers": list,
    "schedule": list,
    "session_crons": list,
    "watcher": dict,
    "next_slots": list,
    "asks": list,
    "capacity": list,
    "checked": dict,
    "notes": str,
}
ITEM_KEYS = {
    "written_by": ("session", "pane", "face"),
    "orchestrator": ("pane", "session", "face", "config"),
    "watcher": ("unit", "panes"),
}
LIST_ITEM_KEYS = {
    "workers": ("pane", "name", "state"),
    "schedule": ("id", "when", "prompt"),
    "session_crons": ("fid", "schedule", "recurring", "prompt"),
    "capacity": ("label", "five_hour_room", "weekly_room"),
}
WORKER_STATES = {"running", "limited", "parked", "dead", "gone"}
NOTES_MAX = 1500
RENDER_MAX = (
    9500  # under Claude Code's 10,000-character cap on hook context, in UTF-16 units
)
EPOCH_MIN, EPOCH_MAX = (
    1_000_000_000,
    4_102_444_800,
)  # 2001 to 2100: a time render can print


def _is(v: object, t: type | tuple[type, ...]) -> bool:
    # A bool is an int to Python; no field here takes a bool where it takes a number.
    if isinstance(v, bool) and t is int:
        return False
    return isinstance(v, t)


def validate(d: object) -> list[str]:
    """Every reason the state is not a valid handoff, or none."""
    if not isinstance(d, dict):
        return ["the state is not a JSON object"]
    errs = []
    for k, t in REQUIRED.items():
        if k not in d:
            errs.append(f"missing field: {k}")
        elif not _is(d[k], t):
            errs.append(f"field {k} is not a {getattr(t, '__name__', t)}")
    if errs:
        return errs
    if d["v"] != VERSION:
        errs.append(f"field v is {d['v']}, this reader takes {VERSION}")
    for k, keys in ITEM_KEYS.items():
        errs += [f"missing field: {k}.{f}" for f in keys if f not in d[k]]
    for k, keys in LIST_ITEM_KEYS.items():
        for i, item in enumerate(d[k]):
            if not isinstance(item, dict):
                errs.append(f"{k}[{i}] is not an object")
                continue
            errs += [f"missing field: {k}[{i}].{f}" for f in keys if f not in item]
    for i, w in enumerate(d["workers"]):
        if isinstance(w, dict) and w.get("state") not in WORKER_STATES:
            errs.append(
                f"workers[{i}].state is {w.get('state')!r}, not one of {sorted(WORKER_STATES)}"
            )
    for s in WINDOWS:
        t = d["checked"].get(s)
        if s not in d["checked"]:
            errs.append(
                f"missing field: checked.{s} (when the {s} section was checked)"
            )
        elif not _is(t, int) or not (t == 0 or EPOCH_MIN <= t <= EPOCH_MAX):
            errs.append(f"field checked.{s} is not epoch seconds (0: not read)")
    if not EPOCH_MIN <= d["written_at"] <= EPOCH_MAX:
        errs.append("field written_at is not epoch seconds")
    errs += [
        f"next_slots[{i}] is not a string"
        for i, x in enumerate(d["next_slots"])
        if not isinstance(x, str)
    ]
    errs += [
        f"asks[{i}] is neither a string nor {{section, text}}"
        for i, x in enumerate(d["asks"])
        if not (
            isinstance(x, str)
            or (
                isinstance(x, dict)
                and isinstance(x.get("text"), str)
                and isinstance(x.get("section", ""), str)
            )
        )
    ]
    paused = d.get("paused", [])
    if not isinstance(paused, list) or not all(
        isinstance(x, dict) and isinstance(x.get("name"), str) for x in paused
    ):
        errs.append("field paused is not a list of {name, note}")
    if not isinstance(d["watcher"].get("panes", []), list):
        errs.append("field watcher.panes is not a list")
    if len(d["notes"]) > NOTES_MAX:
        errs.append(
            f"notes are {len(d['notes'])} characters, over {NOTES_MAX}: prose is for judgment calls only"
        )
    return errs


def hm(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%H:%M")


def stamp(d: dict, section: str, now: float) -> str:
    t = d["checked"][section]
    if t == 0:
        return "not read when the state was written: check it live"
    if now - t > WINDOWS[section] or t - now > 60:
        return f"unverified since {hm(t)}: check it live before repeating it"
    return f"checked {hm(t)}"


def one_line(s: object, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


ASKS_SHOWN = 25


def pct(v: object) -> str:
    """A room as a percent, or unknown."""
    return (
        f"{v}%"
        if isinstance(v, (int, float)) and not isinstance(v, bool)
        else "unknown"
    )


def units(s: str) -> int:
    """Length in UTF-16 code units, as JavaScript counts it."""
    return len(s.encode("utf-16-le")) // 2


def writer(by: dict, o: dict) -> str:
    """Who wrote the state: the orchestrator, another session, or no session."""
    sid = str(by.get("session") or "")
    if by.get("face") or (sid and sid == o.get("session")):
        return f"the orchestrator {sid[:8]}".strip()
    return (
        f"session {sid[:8]} (not the orchestrator)"
        if sid
        else "a command outside any session"
    )


def room_line(a: dict) -> str:
    """One account's room: its windows when it has any, else only what is known."""
    note = f"{one_line(a['note'], 100)}" if a.get("note") else ""
    five, week = a.get("five_hour_room"), a.get("weekly_room")
    if five is None and week is None and note:
        return f"- {a.get('label')}: {note}"
    line = f"- {a.get('label')}: 5-hour room {pct(five)}, week room {pct(week)}"
    if (
        isinstance(a.get("weekly_resets_at"), (int, float))
        and EPOCH_MIN <= a["weekly_resets_at"] <= EPOCH_MAX
    ):
        line += f", week resets {dt.datetime.fromtimestamp(a['weekly_resets_at']).strftime('%a %m-%d %H:%M')}"
    return line + (f"; {note}" if note else "")


def render(d: dict, now: float, cap: int | None = RENDER_MAX) -> str:
    """The state as plain statements, under the hook context cap unless CAP is None. A new session
    reads it as it stands, so it is cleaned as a message is."""
    o, by = d["orchestrator"], d["written_by"]
    out = [
        f"Fleet handoff state (klepsydra#582), written {hm(d['written_at'])} by {writer(by, o)}"
        + (f" in pane {by['pane']}." if by.get("pane") else "."),
        f"On record: orchestrator pane {o.get('pane') or 'none'}, session {str(o.get('session'))[:8]}, "
        # The name the theme worn gives his face; the value orchestrator.face keeps is no name to show (#451).
        + (f"face {one_line(o['face_name'], 40)}, " if o.get("face_name") else "")
        + f"config {o.get('config') or 'unknown'}.",
        "`fleet handoff --resume` is a new orchestrator session's first step: it records this session "
        "as the orchestrator, adds the last session's crons to fleet schedule, starts the pane watcher "
        "unit (fleet-watch) and closes the last orchestrator's pane. It is safe to run again.",
        "",
        f"Workers ({stamp(d, 'workers', now)}):",
    ]
    ws = d["workers"]
    out += [
        f"- {w.get('name')} {w.get('pane')} {w.get('state')}"
        + (f" ({one_line(w['note'], 80)})" if w.get("note") else "")
        + (f", config {w['config']}" if w.get("config") else "")
        for w in ws[:30]
    ] or ["- none"]
    wt = d["watcher"]
    out += [
        "",
        f"Pane watcher ({stamp(d, 'watcher', now)}): unit {wt.get('unit')}"
        + (
            f", watching {' '.join(wt['panes'])}"
            if wt.get("panes")
            else ", watching no panes"
        ),
        "",
        f"fleet schedule ({stamp(d, 'schedule', now)}):",
    ]
    out += [
        f"- {j.get('id')}: {j.get('when')}: {one_line(j.get('prompt'), 90)}"
        for j in d["schedule"][:20]
    ] or ["- no jobs"]
    out += [
        "",
        f"Session crons still to add to fleet schedule ({stamp(d, 'session_crons', now)}):",
    ]
    out += [
        f"- {c.get('fid')} ({c.get('schedule')}, {'recurring' if c.get('recurring') else 'once'}): "
        f"{one_line(c.get('prompt'), 90)}"
        for c in d["session_crons"][:20]
    ] or [
        "- none recorded: the orchestrator hook records his session crons at each stop, and "
        "`fleet handoff --resume` adds them to fleet schedule once his pane is gone"
    ]
    cp = d.get("cron_prompts") if isinstance(d.get("cron_prompts"), dict) else {}
    if cp.get("file"):
        out.append(
            f"- cron-prompts: {cp['file']} (the newest), "
            + (
                "added to fleet schedule"
                if cp.get("added")
                else "not added yet: `fleet handoff --resume` adds it"
            )
        )
    out += [
        "",
        f"Next slots, cap.conf order, a guess from finish times ({stamp(d, 'next_slots', now)}): "
        + (", ".join(d["next_slots"][:12]) or "none"),
    ]
    paused = [x for x in d.get("paused") or [] if isinstance(x, dict)]
    out += [
        f"- paused: {x.get('name')} ({one_line(x.get('note'), 120)})"
        for x in paused[:8]
    ]
    out += ["", f"Capacity ({stamp(d, 'capacity', now)}):"]
    out += [room_line(a) for a in d["capacity"][:8]] or ["- unread"]
    # Notes before the asks: past the cap the cut takes the end, and an ask
    # dropped there is still in needs-you.md, a judgment call is nowhere else.
    if d["notes"].strip():
        out += [
            "",
            "Notes from the last orchestrator (judgment calls, not checked):",
            d["notes"].strip(),
        ]
    asks = d["asks"]
    out += ["", f"AJ's needs-you lines, {len(asks)} ({stamp(d, 'asks', now)}):"]
    out += [
        f"- {a.get('section') or 'Top'}: {one_line(a.get('text'), 140)}"
        if isinstance(a, dict)
        else f"- {one_line(a, 140)}"
        for a in (asks if cap is None else asks[:ASKS_SHOWN])
    ] or ["- none"]
    if cap is not None and len(asks) > ASKS_SHOWN:
        out.append(f"- … {len(asks) - ASKS_SHOWN} more in needs-you.md")
    text = plain_text.clean("\n".join(out).encode("utf-8", "surrogatepass"))[0]
    if cap is not None and units(text) > cap:
        tail = "\n… (cut: fleet handoff --show prints it all)"
        lines = text.split("\n")
        while lines and units("\n".join(lines)) + units(tail) > cap:
            lines.pop()
        text = "\n".join(lines) + tail
    return text


# --- cron-prompts files ---

ONCE_RE = re.compile(r"^\s*\S+\s+\S+\s+\d{1,2}\s+\d{1,2}\s+\S+\s*$")


def cron_id(cron: str, prompt: str) -> str:
    h = hashlib.sha256(
        f"{' '.join(cron.split())}\n{prompt.strip()}".encode()
    ).hexdigest()[:8]
    return f"cron-{h}"


def import_crons(path: Path, ids_path: Path | None = None) -> int:
    """Add each {cron, prompt} of PATH to fleet schedule; a fixed day and month is a one-shot.

    Each face writes its own list, mostly the same jobs under its own name. An entry
    that is the only one on its schedule (a one-shot: on its time), where exactly one
    job an earlier list added (its id in IDS_PATH) runs, replaces that job; every
    other entry is added beside what runs, so two jobs on one schedule stay two. A
    one-shot whose time has passed is skipped, not refused."""
    try:
        items = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        print(f"handoff: {path} does not read: {e}", file=sys.stderr)
        return 1
    if not isinstance(items, list):
        print(f"handoff: {path} is not a list of {{cron, prompt}}", file=sys.stderr)
        return 1
    sched = [sys.executable, "-I", str(HERE / "schedule.py")]

    def run(args: list[str]) -> subprocess.CompletedProcess[str] | None:
        # schedule.py waits up to 120 s for its lock.
        try:
            return subprocess.run(
                sched + args, capture_output=True, text=True, timeout=150, check=False
            )
        except (OSError, subprocess.SubprocessError):
            return None

    def listed() -> list[dict] | None:
        r = run(["list", "--json"])
        try:
            return (
                [j for j in json.loads(r.stdout or "[]") if isinstance(j, dict)]
                if r and r.returncode == 0
                else None
            )
        except ValueError:
            return None

    def key(j: dict) -> str:
        # A recurring job by its cron fields, a one-shot by the time it fires.
        return (
            f"cron {' '.join(str(j['cron']).split())}"
            if j.get("cron")
            else f"at {j.get('at') or j.get('next')}"
        )

    jobs = listed()
    if jobs is None:
        print("handoff: fleet schedule list failed", file=sys.stderr)
        return 1
    ours: set[str] = set()
    if ids_path is not None and (ids_path.exists() or ids_path.is_symlink()):
        try:
            ours = set(ids_path.read_text().split())
        except OSError as e:
            print(
                f"handoff: {ids_path} does not read ({e}); nothing added",
                file=sys.stderr,
            )
            return 1
    earlier: dict[str, list[str]] = {}
    for job in jobs:
        if job.get("id") in ours:
            earlier.setdefault(key(job), []).append(job["id"])
    have = {job.get("id") for job in jobs}
    rc = 0
    # (fid, cron, kind, prompt) of each entry now in fleet schedule, and those added now.
    placed: list[tuple[str, str, str, str]] = []
    added_now: set[str] = set()
    # Keys an entry's add failed on (any one-shot: "at"): nothing is replaced there,
    # since the failed entry may be the old job's twin.
    failed: set[str] = set()
    for i, it in enumerate(items):
        cron = it.get("cron") if isinstance(it, dict) else None
        prompt = it.get("prompt") if isinstance(it, dict) else None
        if (
            not isinstance(cron, str)
            or not isinstance(prompt, str)
            or not prompt.strip()
        ):
            print(f"refused: entry {i}: no cron or prompt")
            rc = 1
            continue
        fid = cron_id(cron, prompt)
        once = it.get("recurring") is False or (
            it.get("recurring") is None and bool(ONCE_RE.match(cron))
        )
        kind = "once" if once else "recurring"
        if fid in have:
            if fid not in added_now:
                print(f"there: {fid} ({cron})")
            ours.add(fid)
            if all(e[0] != fid for e in placed):
                placed.append((fid, cron, kind, prompt))
            continue
        r = run(
            [
                "add",
                fid,
                "--cron",
                cron,
                *(["--once"] if once else []),
                "--prompt",
                prompt,
            ]
        )
        if r is None or r.returncode != 0:
            why = ((r.stderr.strip().splitlines() if r else []) or ["no reason given"])[
                -1
            ]
            why = why.removeprefix("fleet schedule: ")
            if once and "has passed" in why:
                print(
                    f"skipped: {fid} ({cron}): its time has passed: {one_line(prompt, 60)}"
                )
                continue
            print(f"refused: {fid} ({cron}): {why}: {one_line(prompt, 60)}")
            rc = 1
            failed.add("at" if once else f"cron {' '.join(cron.split())}")
            continue
        have.add(fid)
        ours.add(fid)
        added_now.add(fid)
        placed.append((fid, cron, kind, prompt))

    def save_ids() -> None:
        if ids_path is not None:
            tmp = ids_path.with_name(f".{ids_path.name}.{os.getpid()}")
            tmp.write_text("".join(f"{x}\n" for x in sorted(ours)))
            os.replace(tmp, ids_path)

    now = listed()
    if now is None:
        for e in placed:
            if e[0] in added_now:
                print(f"added: {e[0]} ({e[1]}, {e[2]}): {one_line(e[3], 60)}")
        print("handoff: fleet schedule list failed; nothing replaced", file=sys.stderr)
        save_ids()  # the adds are this list's, so a newer list replaces them
        return 1
    by_id = {job.get("id"): job for job in now}
    mine: dict[str, list[tuple[str, str, str, str]]] = {}
    for e in placed:
        if e[0] in by_id:
            mine.setdefault(key(by_id[e[0]]), []).append(e)
    # Each schedule (a one-shot: its time) where this list has one entry and an
    # earlier list left exactly one other job: that job is this entry's, and goes.
    for k, entries in mine.items():
        fid, cron, kind, prompt = entries[0]
        olds = [o for o in earlier.get(k, []) if o != fid and o in by_id]
        held = k in failed or (k.startswith("at ") and "at" in failed)
        if len(entries) == 1 and len(olds) > 1 and not held:
            print(
                f"kept: {' '.join(olds)} ({cron}) run beside {fid}, all added by earlier lists; this list has one job there: fleet schedule rm the ones it replaces"
            )
        if len(entries) == 1 and len(olds) == 1 and not held:
            r = run(["rm", olds[0]])
            if r is not None and r.returncode == 0:
                ours.discard(olds[0])
                print(
                    f"replaced: {olds[0]} by {fid} ({cron}, {kind}): {one_line(prompt, 60)}"
                )
                continue
            # Kept in IDS, so the next run tries again.
            print(
                f"refused: {olds[0]} ({cron}) runs beside {fid} and would not go; kept in the ids, so a rerun of this list tries again"
            )
            rc = 1
        for e in entries:
            if e[0] in added_now:
                print(f"added: {e[0]} ({e[1]}, {e[2]}): {one_line(e[3], 60)}")
    save_ids()
    return rc


def load(path: Path) -> object:
    return json.loads(path.read_text())


def main(argv: list[str]) -> int:
    cmds = ("write", "check", "render", "show", "import-crons")
    if (
        len(argv) not in (3, 4)
        or argv[1] not in cmds
        or (len(argv) == 4 and argv[1] != "import-crons")
    ):
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    cmd, arg = argv[1], Path(argv[2])
    if cmd == "import-crons":
        return import_crons(arg, Path(argv[3]) if len(argv) == 4 else None)
    if cmd == "write":
        try:
            d = json.loads(sys.stdin.read())
        except ValueError as e:
            print(f"handoff: refused: the state does not read: {e}", file=sys.stderr)
            return 1
    else:
        try:
            d = load(arg)
        except (OSError, ValueError) as e:
            print(f"handoff: {arg} does not read: {e}", file=sys.stderr)
            return 1
    now = float(os.environ.get("FLEET_NOW") or dt.datetime.now().timestamp())
    errs = validate(d)
    if not errs:
        # Valid means it renders: what check accepts the hook can give.
        try:
            text = render(d, now, None if cmd == "show" else RENDER_MAX)
        except (
            TypeError,
            ValueError,
            KeyError,
            AttributeError,
            OverflowError,
            OSError,
        ) as e:
            errs = [f"the state does not render: {type(e).__name__}: {e}"]
    if errs:
        print(f"handoff: refused ({len(errs)}): " + "; ".join(errs), file=sys.stderr)
        return 1
    if cmd == "write":
        tmp = arg.with_name(f".{arg.name}.{os.getpid()}")
        tmp.write_text(json.dumps(d, indent=1) + "\n")
        os.replace(tmp, arg)
    elif cmd in ("render", "show"):
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
