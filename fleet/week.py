"""week.py: the saved reports of `fleet tidy report --save`, and doctor's line about them.

Cleanup may take things away only after a week in which its list was right. So a timer saves the
report once a day, as text and as a record, and each new one names what one of them called finished
and a later one keeps: work someone went on with, or a wrong judgement. Either would have been taken
away. A day that gave no answer is said, never counted as a good one.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).resolve().parent))  # -I leaves it out
import finished  # noqa: E402
import holding  # noqa: E402
import stages  # noqa: E402
from holding import shown  # noqa: E402

KEPT = 30  # reports; the oldest go
LATE = 36 * 60 * 60  # seconds: one is due each day
MEANWHILE = 60 * 60  # seconds: another save may end while this report still runs
NAME = re.compile(r"\d{4}-\d\d-\d\d-\d{6}\.json")
OURS = re.compile(r"\.?(\d{4}-\d\d-\d\d-\d{6})\.(?:txt|json)(?:\.\d+)?")  # a part file too
TREES, BUILDS = "worktrees and branches", "Windows build folders"
OWN = ("worktree", "local-branch", "prune")  # a prune is a worktree whose folder is gone or moved

Record = dict[str, Any]
What = tuple[str, str, str]  # (repo, path, branch); a build folder has only a path


def folder(make: bool = False) -> Path:
    return holding.private("tidy", make)  # the report quotes the private briefing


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
            "repos": work.repos,
        },
        "stages": None if builds is None else [s._asdict() for s in builds],
    }  # fmt: skip


def saved(now: float) -> tuple[list[Record], list[str]]:
    """(every saved record, oldest first; what is wrong with those that do not count)."""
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
            lists = [one["work"][k] for k in ("finished", "kept", "rest", "unread", "repos")] if one["work"] else []
            if not all(isinstance(x, list) for x in (*lists, [] if one["stages"] is None else one["stages"])):
                raise ValueError("a part that is no list")
            if one["work"] and not all(isinstance(x, str) for x in (*one["work"]["unread"], *one["work"]["repos"])):
                raise ValueError("a repo with no name")
            day(one["at"]), stages.size(one["stages"] or []), compare([one, one])  # each reads what it needs
        except (OSError, ValueError, LookupError, TypeError, AttributeError, OverflowError, RecursionError):
            bad.append(f"{name} cannot be read")
            continue
        if one["at"] > now + MEANWHILE:  # a clock that was ahead: it would stay the last, never late
            bad.append(f"{name} is dated in the future")
        elif one["at"] <= now:
            out.append(one)
    return sorted(out, key=lambda one: one["at"]), bad


def blind(one: Record) -> list[str]:
    """What ONE could not look at; a whole report has none."""
    return [
        *([] if one["work"] else [TREES]),
        *(one["work"] or {"unread": []})["unread"],
        *([BUILDS] if one["stages"] is None else []),
        *sorted({some(repo) for repo, _, _ in staying(one, judged=False)}),
    ]


def some(repo: str) -> str:
    return f"some {TREES if repo else BUILDS}"


def unasked(one: Record, repo: str) -> str:
    """Why ONE says nothing about what stands in REPO ("" is C:), or ""."""
    if not repo:
        return BUILDS if one["stages"] is None else ""
    if not one["work"]:
        return TREES
    return "" if repo in one["work"]["repos"] else repo


def taken(one: Record) -> dict[What, str]:
    """{what: how to say it} for all that ONE would have let go."""
    out = {}
    for f in (one["work"] or {"finished": []})["finished"]:
        out[f["repo"], f["path"], f["branch"]] = f"{f['repo']}: {f['kind']} {f['name']}"
    for s in one["stages"] or []:
        if not s["stays"]:
            out["", s["name"], ""] = f"build folder {s['name']}"
    return out


def staying(one: Record, judged: bool = True) -> dict[tuple[str, str, str], str]:
    """{(repo, "at", path) and (repo, "on", branch): what is there and why} for all that ONE keeps,
    or with JUDGED false for what it could not read.
    Work goes on in the same folder, or on the same branch in another place. A branch with a new name,
    and a moved folder with a new branch, are not known again."""
    out = {}
    work = one["work"] or {"rest": [], "kept": []}
    for f in (*work["rest"], *work["kept"]):
        if f["kind"] in OWN and f["judged"] is judged:
            for how, name in (("at", f["path"]), ("on", f["branch"])):
                if name:
                    out[f["repo"], how, name] = f" as {f['kind']} {f['name']}: {f['why']}"
    for s in one["stages"] or []:
        if s["stays"] and s["judged"] is judged:
            out["", "at", s["name"]] = f": {s['why']}"
    return out


def match(what: What, there: dict[tuple[str, str, str], str]) -> str:
    repo, path, branch = what
    return there.get((repo, "at", path)) or there.get((repo, "on", branch)) or ""


def compare(records: list[Record]) -> tuple[list[str], dict[str, int]]:
    """(what one of RECORDS, the oldest first, would have let go and a later one keeps; how many the
    last one cannot speak of, by what it did not look at). What one of them saw gone is no news, and
    neither is new work that has its name later."""
    first: dict[What, tuple[str, float]] = {}
    back: dict[tuple[str, str], str] = {}
    unseen: Counter[str] = Counter()
    for one in records:
        gone, stays, unread = taken(one), staying(one), staying(one, judged=False)
        unseen = Counter()
        for what, (words, at) in list(first.items()):
            repo, path, branch = what
            now, name = match(what, stays), (repo, branch or path)
            if what in gone:
                continue
            if why := unasked(one, repo) or (some(repo) if not now and match(what, unread) else ""):
                unseen[why] += name not in back  # one already named needs no more said
                continue
            if now:
                line = f"{words}: finished on {day(at)}, and on {day(one['at'])} it stays{now}"
                back.setdefault(name, line)
            else:
                del first[what]
        for what, words in gone.items():
            first.setdefault(what, (words, one["at"]))
    return list(back.values()), {why: n for why, n in unseen.items() if n}


def compared(now: Record, earlier: list[Record], bad: list[str]) -> list[str]:
    """What the report says of those before it."""
    every, out = [*earlier, now], []
    if earlier:
        whole = sum(not blind(one) for one in earlier)
        out.append(f"{len(earlier)} earlier reports since {day(earlier[0]['at'])}, {whole} of them whole")
        back, unseen = compare(every)
        trees, builds = (sum(one[half] is not None for one in every) for half in ("work", "stages"))
        if max(trees, builds) < 2:
            out.append("nothing to compare: no two reports looked at the same things")
        else:
            out.append(
                f"{len(back)} called finished by one report and kept by a later one "
                f"({TREES} in {trees} reports, {BUILDS} in {builds})" + (":" if back else "")
            )
            out += [f"  {line}" for line in back]
        out += [f"{n} called finished before are not compared, as this was not looked at now: {what}" for what, n in sorted(unseen.items())]
    return out + [f"not counted: {line}, in {folder()}" for line in bad]


def day(at: float) -> str:
    return f"{dt.datetime.fromtimestamp(at):%a %m-%d %H:%M}"


def save(one: Record, text: str) -> Path:
    """Write the report as text and then its record, whole or not at all, and drop the oldest. What
    a kill leaves behind goes with those of its age."""
    at = folder(make=True)
    stem = f"{dt.datetime.fromtimestamp(one['at']):%Y-%m-%d-%H%M%S}"
    for name, content in ((f"{stem}.txt", text), (f"{stem}.json", json.dumps(one))):
        temp = at / f".{name}.{os.getpid()}"
        try:
            temp.write_text(content, encoding="utf-8", errors="backslashreplace")
            os.replace(temp, at / name)
        finally:
            temp.unlink(missing_ok=True)
    every = os.listdir(at)
    records = sorted(n for n in every if NAME.fullmatch(n) and n[:-5] <= stem)  # none from a clock ahead
    if len(records) > KEPT:
        for name in every:
            if (own := OURS.fullmatch(name)) and own[1] < records[-KEPT][:-5]:
                with contextlib.suppress(IsADirectoryError):  # none of ours
                    (at / name).unlink(missing_ok=True)
    return at / f"{stem}.txt"


def doctor(now: float) -> tuple[str, str]:
    """(ok or warn, what to say) of the saved reports."""
    try:
        records, bad = saved(now)
    except (OSError, holding.Refused) as exc:
        return "warn", f"the saved reports cannot be read: {exc}"
    said, warn = [f"{len(bad)} saved report(s) do not count: {bad[-1]}, in {folder()}"] if bad else [], bool(bad)
    if not records:
        return "warn", "; ".join([*said, "no report yet; `fleet tidy report --save` writes one, and then the timer does each day"])
    last = records[-1]
    days, whole = ({dt.date.fromtimestamp(r["at"]) for r in some} for some in (records, [r for r in records if not blind(r)]))
    said.append(f"{day(last['at'])}, {len(days)} day(s) of reports, {len(whole)} of them whole")
    if last["work"]:
        said.append(f"{len(last['work']['finished'])} worktrees and branches finished, {len(last['work']['kept'])} kept")
    if last["stages"] is not None:
        go = [s for s in last["stages"] if not s["stays"]]
        said.append(
            f"{len(last['stages'])} Windows build folders with {stages.gb(stages.size(last['stages']))}, "
            f"{len(go)} can go ({stages.gb(stages.size(go))})"
        )
    if back := compare(records)[0]:
        said.append(f"{len(back)} called finished by one report and kept by a later one")
    if missing := blind(last):
        said.append(f"not looked at: {', '.join(missing)}")
        warn = True
    if now - last["at"] > LATE:
        said.append("none since: see `systemctl --user status fleet-tidy.service`")
        warn = True
    return "warn" if warn else "ok", "; ".join(said)


if __name__ == "__main__":  # for doctor.sh
    status, detail = doctor(float(os.environ.get("FLEET_NOW") or time.time()))
    print(status, shown(detail), sep="\t")
