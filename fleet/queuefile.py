#!/usr/bin/env python3
"""The fleet's queue file (queue.md in the briefing folder): which of its lines the board cannot read whole.

    fleet queue check [FILE]   name each such line and how to fix it; exit 1 when there is one,
                               2 when the file cannot be read
    fleet queue hook           the same after a session's own change to the file: hooks/klepsydra-queue.sh
                               hands it Claude Code's PostToolUse input

docs/fleet.md, "The queue file", says how a line is written. The app reads the same lines
(src-tauri/fleet/src/jobfile.rs) with the same words for a mistake: src-tauri/fleet/tests/fixtures/queue/
cases.json is one table of cases both answer to. Nothing here writes the file.
"""

import datetime as dt
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # -I leaves it out; last, as this folder has a trace.py too
import applog  # noqa: E402
from fleet_version import fleet_version  # noqa: E402

MARKS = ("🔄", "📋", "⏳", "⏸", "✅", "🔴")
FIELDS = ("agent", "craft", "project", "until", "for", "after")
CRAFTS = ("plan", "build", "review", "design", "write")
MAX_BYTES = 256 * 1024  # as the app's (queue.rs)
MAX_BOLD = 200
QUOTE = 40
WS = " \t\r\n"
WORD = re.compile(r"[A-Za-z]*")
ITEM = re.compile(r"(?:[-*+]|[0-9]{1,9}[.)]) +")
HEADING = re.compile(r"(#{1,6})(?=[ \t]|\Z)")
REPO = re.compile(r"[A-Za-z0-9._-]{1,100}\Z")
DAY = re.compile(r"[2-9][0-9]{3}-[0-9]{2}-[0-9]{2}\Z")

NOT_A_LIST = "is not a list line: start it with a dash and a space, at the left edge"
NO_NAME = "has no short name in bold: write it as `- 📋 **short-name: Plain title** ...`"
NOT_CLOSED = "opens its fields with { and never closes them: add } after the last one"
MISPLACED = "has fields that are not read: put the {...} right after the bold name"

# The most lines a session is told of at once, and how fresh a change by a command must be to be its own.
SAY_MOST = 8
FRESH_S = 60


def quoted(s: str) -> str:
    return s if len(s) <= QUOTE else s[:QUOTE] + "…"


def mark(s: str) -> tuple[str | None, str]:
    """The mark S starts with, and what follows it."""
    for m in MARKS:
        if s.startswith(m):
            return m, s[len(m) :].removeprefix("\ufe0f")
    return None, s


def meant_as_job(row: str) -> bool:
    """Whether a line that is no list item reads as a job written wrong."""
    s = row.lstrip(WS)
    rest = (s[1:] if s[:1] in ("-", "+", "*") else s).lstrip(WS)
    return mark(rest)[0] is not None or (s[:1] in ("-", "+") and rest.startswith("**"))


def parse(text: str) -> list[dict]:
    """TEXT's lines, each with its `line`, `kind`, `text` and `notes`; a job's has its fields too.
    A heading that is a section or a group, and the words a section starts with, are none."""
    lines: list[dict] = []
    before = ""  # what the line before was: "item", "item, then a gap", "text" or "intro"
    section = group = None
    section_line = groups = 0
    rows = [r.removesuffix("\r") for r in text.split("\n")]
    closes = max((i for i, r in enumerate(rows) if "-->" in r), default=-1)
    i = 0
    while i < len(rows):
        at, row = i, rows[i]
        i += 1
        if not row.strip(WS):
            before = "item, then a gap" if before.startswith("item") else ""
            continue
        comment, head, item = row.startswith("<!--"), HEADING.match(row), ITEM.match(row)
        if before.startswith("item"):
            runs_on = not item and (row[0] in " \t" or (before == "item" and not head and not comment))
        elif before == "text":
            runs_on = not (item or head or comment or meant_as_job(row))
        else:
            runs_on = False
        if runs_on:
            lines[-1]["text"] += "\n" + row
            continue
        kind, notes = "text", []
        if item:
            kind, before = "job", "item"
        elif comment and closes >= at:
            before = ""
            while "-->" not in rows[i - 1]:
                i += 1
            row = "\n".join(rows[at:i])
            kind = "comment" if row.rstrip(WS).endswith("-->") else "text"
        elif head:
            before, level, title = "", len(head[1]), row[head.end() :].strip(WS)
            if level == 2:
                section, group, section_line, groups = title, None, at + 1, 0
                continue
            if level == 3 and section is not None:
                group, groups = title, groups + 1
                continue
            if level == 1:
                section = group = None
            kind = "heading"
        else:
            meant = meant_as_job(row)
            first = section is not None and not groups and not (lines and lines[-1]["line"] > section_line)
            if first and not meant:
                before = "intro"
                continue
            before = "text"
            if meant:
                notes.append(NOT_A_LIST)
        lines.append({"line": at + 1, "kind": kind, "text": row, "section": section, "group": group, "notes": notes})
    for line in lines:
        if line["kind"] == "job":
            read_job(line)
    relate(lines)
    return lines


def read_job(line: dict) -> None:
    """Add what the list item LINE says of its job; one with no name is text."""
    text, notes = line["text"], line["notes"]
    line["mark"], rest = mark(text[ITEM.match(text).end() :].lstrip(WS))
    bold, closed, after = rest.lstrip(WS).removeprefix("**").partition("**")
    if (
        not rest.lstrip(WS).startswith("**")
        or not closed
        or not bold.strip(WS).rstrip(":")
        or len(bold) > MAX_BOLD
    ):
        line["kind"] = "text"
        notes.append(NO_NAME)
        return
    bold = bold.strip(WS).rstrip(":").strip(WS)
    name, colon, title = bold.partition(": ")
    # A note in brackets may hold a colon of its own; a name holds no bracket.
    if not (colon and name.strip(WS) and "(" not in name):
        name, title = bold, ""
    line |= {"name": name.strip(WS), "title": title.strip(WS) or None}
    line |= {"agents": None, "craft": None, "project": None, "until": None, "for": None, "after": []}
    rest = after.lstrip(WS).removeprefix(":").lstrip(WS)
    if rest.startswith("{"):
        inside, closed, after = rest[1:].partition("}")
        if closed:
            read_fields(line, inside)
            rest = after
        else:
            notes.append(NOT_CLOSED)
            rest = inside
    if misplaced(rest):
        notes.append(MISPLACED)


def read_fields(line: dict, inside: str) -> None:
    """Read `agent: A, B; until: 2027-01-31`: a part is up to a `;` or a `,`, and one with no field
    name goes on with the field before it."""
    notes = line["notes"]
    found: dict[str, list[str]] = {}
    twice = set()
    going, any_field = None, False
    for part in (p.strip(WS) for p in re.split("[;,]", inside)):
        if not part:
            continue
        word = WORD.match(part)[0]
        value = part[len(word) :].lstrip(WS)
        if word and value.startswith(":"):
            any_field, key = True, word.lower()
            if key not in FIELDS:
                going = None
                notes.append(f"has `{quoted(word)}:`, which is not a field: use agent, craft, project, until, for or after")
                continue
            if key in found:
                twice.add(key)
            value = value[1:].strip(WS)
            going = found[key] = [value] if value else []
        elif going is not None:
            going.append(part)
        elif not any_field:
            any_field = True
            notes.append(
                f"has `{quoted(part)}` with no field name: write `agent:`, `craft:`, `project:`, `until:`, `for:` or `after:` before it"
            )
    for key in FIELDS:
        if key in twice:
            notes.append(f"has `{key}:` twice: keep one")
            continue
        if key not in found:
            continue
        values = found[key]
        if not values:
            notes.append(f"has `{key}:` with nothing after it: say it or take it out")
            continue
        whole = ", ".join(values)
        if key == "agent":
            if not any(v.lower() in ("nobody", "none") for v in values):
                line["agents"] = values
            elif len(values) == 1:
                line["agents"] = []
            else:
                notes.append(f"has `agent: {quoted(whole)}`, nobody and somebody: keep one")
        elif key == "craft":
            word = whole.lower()
            line["craft"] = word if word in CRAFTS else "none"
            if word not in CRAFTS:
                notes.append(f"has `craft: {quoted(whole)}`: use one of plan, build, review, design or write")
        elif key == "project" and not REPO.match(whole):
            notes.append(
                f"has `project: {quoted(whole)}`: write the repository's name alone, as in `project: birdsong`"
            )
        elif key == "until" and not is_day(whole):
            notes.append(f"has `until: {quoted(whole)}`, which is no date: write it as 2027-01-31")
        else:
            line[key] = values if key == "after" else whole


def is_day(s: str) -> bool:
    try:
        return bool(DAY.match(s) and dt.date.fromisoformat(s))
    except ValueError:
        return False


def misplaced(rest: str) -> bool:
    """Whether REST holds a `{agent: ...}` where no field is read; one written as code is an example."""
    for brace in re.finditer(r"\{", rest):
        word = WORD.match(rest, re.compile(f"[{WS}]*").match(rest, brace.end()).end())
        if word[0].lower() in FIELDS and rest.startswith(":", word.end()) and rest[: brace.start()][-1:] != "`":
            return True
    return False


def relate(lines: list[dict]) -> None:
    """Note a name two jobs share, and an `after:` that names no one job."""
    named: dict[str, list[dict]] = {}
    for line in lines:
        if "name" in line:
            named.setdefault(line["name"].lower(), []).append(line)
    for line in lines:
        if "name" not in line:
            continue
        first = named[line["name"].lower()][0]
        if first is not line:
            line["notes"].append(f"has the name of line {first['line']}: give each job its own")
        for name in line["after"]:
            said, jobs = quoted(name), named.get(name.lower(), [])
            if not jobs:
                line["notes"].append(
                    f"has `after: {said}`, which no job is called: take it out if that job is done, or correct the name"
                )
            elif len(jobs) > 1:
                line["notes"].append(
                    f"has `after: {said}`, a name that more than one job has: give each its own"
                )
            elif jobs[0] is line:
                line["notes"].append(f"has `after: {said}`, which is this job: take it out")


def read(path: Path) -> str:
    """The file's text; OSError or ValueError, saying why, when the app would not read it either."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("it is not a regular file")
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(f"it is over {MAX_BYTES // 1024} KB")
    try:
        return raw.decode().removeprefix("\ufeff")
    except UnicodeDecodeError:
        raise ValueError("it is not UTF-8 text") from None


def called(line: dict) -> str:
    """A line as a note names it: its job's name, else its first words, on one plain line."""
    words = line.get("name") or line["text"]
    return quoted(re.sub(r"[\s\x00-\x1f\x7f-\x9f]+", " ", words).strip())


def notes(lines: list[dict]) -> list[str]:
    return [f'line {n["line"]} ("{called(n)}") {note}' for n in lines for note in n["notes"]]


def default_file() -> Path:
    """The queue file as the fleet's scripts name it (lib.sh sets it; `fleet queue` passes it on)."""
    if given := os.environ.get("FLEET_QUEUE_MD"):
        return Path(given)
    return Path(os.environ.get("FLEET_BRIEFING") or "/mnt/c/Users/ajbar/fleet-briefing") / "queue.md"


def check(path: Path) -> int:
    try:
        lines = parse(read(path))
    except (OSError, ValueError) as e:
        why = e.strerror if isinstance(e, OSError) and e.strerror else e
        print(f"{path}: not checked: {why}", file=sys.stderr)
        return 2
    bad = notes(lines)
    for note in bad:
        print(f"{path.name}: {note}")
    jobs = sum(n["kind"] == "job" for n in lines)
    print(f"{path.name}: {jobs} jobs, {len(bad)} to fix")
    return 1 if bad else 0


def touched(call: object, path: Path) -> bool:
    """Whether the tool CALL, a PostToolUse input, changed the queue file at PATH."""
    call = call if isinstance(call, dict) else {}
    given = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    if isinstance(name := given.get("file_path"), str):
        try:
            return os.path.samefile(name, path)
        except (OSError, ValueError):
            return False
    # A command that names it may only have read it.
    if not isinstance(command := given.get("command"), str) or path.name not in command:
        return False
    try:
        return abs(time.time() - path.stat().st_mtime) < FRESH_S
    except OSError:
        return False


def hook(raw: str, path: Path) -> str | None:
    """What a session that just changed the queue file is told: the answer Claude Code reads, or
    None when it changed another file, or left no line to fix."""
    try:
        if not touched(json.loads(raw), path):
            return None
        bad = notes(parse(read(path)))
    except (OSError, ValueError):
        return None
    if not bad:
        return None
    more = [f"and {len(bad) - SAY_MOST} more: `fleet queue check` lists them"] if len(bad) > SAY_MOST else []
    said = "\n".join(
        [
            "The queue file was saved. The board cannot read these parts of it, and shows each with this note "
            "(the form of a line: docs/fleet.md, \"The queue file\", in klepsydra):",
            *(f"- {b}" for b in bad[:SAY_MOST] + more),
        ]
    )
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": said}})


def main(argv: list[str]) -> int:
    match argv:
        case ["check"]:
            return check(default_file())
        case ["check", file] if not file.startswith("-"):
            return check(Path(file))
        case ["hook"]:
            try:
                if said := hook(sys.stdin.read(), default_file()):
                    print(said)
            except Exception:  # a session's own work never fails on this check
                state = Path(os.environ.get("FLEET_STATE", Path.home() / ".local/state/fleet-orchestrator"))
                applog.setup("fleet", fleet_version(), file=state / "log/fleet.log")
                log = logging.getLogger("fleet::queue")
                applog.event(log, logging.ERROR, "queue.check_failed", "the queue check failed", exc_info=True)
            return 0
    print("usage: fleet queue check [FILE] | hook", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
