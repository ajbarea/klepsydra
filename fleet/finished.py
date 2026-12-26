"""finished.py: which worktrees and branches `fleet tidy` may call finished.

techne's hygiene.py (the sisters skill) is the one place that decides it, asked with --no-fetch, so
it writes nothing in any repo. Of its answers only a worktree or a local branch whose own pull
request merged into the default branch is taken; a stash, a closed pull request and a branch on
GitHub are at most named. One check is added here, as it does not make it: a file written in the
last two hours, tracked ones too.

Unknown means keep: a repo it could not read, or an answer that makes no sense, offers nothing.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

QUIET = 2 * 60 * 60  # seconds without a write before a folder counts as left
SURVEY_TIMEOUT = 900  # seconds: some twenty repos, each asking GitHub and reading its worktrees
TAKEN = ("worktree", "local-branch")
UNKNOWN = "cannot tell"  # how a reason of held_by starts that is no verdict
PLUGIN = "techne@techne"


class Unread(RuntimeError):
    """The survey gave no answer, so nothing counts as finished."""


class Found(NamedTuple):
    repo: str
    kind: str
    name: str
    path: str  # of a worktree
    why: str
    branch: str = ""
    sha: str = ""  # its tip
    judged: bool = True  # False: kept only because this file could not read something; techne's own
    # doubts are in its reason


class Survey(NamedTuple):
    finished: list[Found]
    kept: list[Found]  # merged, closed or all in the default branch, and still not taken
    rest: list[Found]  # worktrees and branches not named above: open, unfinished, locked or in use, or
    # not settled, as some branch has changed on GitHub since the last fetch
    remote: int  # branches on GitHub that none of these names; cleanup never touches one
    unread: list[tuple[str, str]]  # (repo, why)
    repos: list[str]  # the others: looked at


def script() -> Path:
    """hygiene.py of the techne in $FLEET_TECHNE (a checkout), else of the installed plugin."""
    inside = "skills/sisters/scripts/hygiene.py"
    if at := os.environ.get("FLEET_TECHNE"):
        return Path(at) / "plugins/techne" / inside
    listed = Path.home() / ".claude/plugins/installed_plugins.json"
    try:
        return Path(json.loads(listed.read_text())["plugins"][PLUGIN][0]["installPath"]) / inside
    except (OSError, ValueError, LookupError, TypeError) as exc:
        raise Unread(f"{listed} names no {PLUGIN}: {exc!r}") from exc


def ask() -> list[dict]:
    """hygiene.py's answer for every active repo. It ends with 1 when one could not be read."""
    asked = script()
    cmd = [sys.executable, "-I", str(asked), "--json", "--no-fetch"]
    try:
        out = subprocess.run(
            cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=SURVEY_TIMEOUT
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unread(f"techne's survey did not answer: {exc}") from exc
    said = out.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["it said nothing"]
    if out.returncode not in (0, 1):
        raise Unread(f"techne's survey ({asked}) ended with {out.returncode}: {said[0]}")
    try:
        repos = json.loads(out.stdout)
    except ValueError as exc:
        raise Unread(f"techne's survey ended with {out.returncode}: {said[0]}") from exc
    if not isinstance(repos, list) or not repos:
        raise Unread("techne's survey named no repo")
    return repos


def locks(repo: str) -> dict[str, str] | None:
    """What `git worktree lock --reason` said of each locked worktree of REPO, by its path. A lock
    is how a finished worktree is kept on purpose. None when git does not answer."""
    cmd = ["git", "--no-optional-locks", "-C", repo, "worktree", "list", "--porcelain", "-z"]
    # git names its own repo in GIT_DIR for what a hook or an alias starts, and that wins over -C.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        out = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode:
        return None
    said, at = {}, ""
    for line in os.fsdecode(out.stdout).split("\0"):
        key, _, value = line.partition(" ")
        if key == "worktree":
            at = value
        elif key == "locked":
            said[at] = value.strip()
    return said


def with_lock(one: Found, said: dict[str, str]) -> Found:
    """ONE, with the words of its lock. A folder that is not there may be on a drive that is out."""
    if one.path not in said:
        return one
    gone = "" if os.path.lexists(one.path) else "; its folder is not there now"
    return one._replace(why=one.why + (f"; the lock says: {said[one.path]}" if said[one.path] else "") + gone)


def last_write(top: Path) -> float:
    """The newest modification time of anything in TOP, links themselves and not their targets.
    Raises OSError for a folder that cannot be read."""

    def stop(exc: OSError) -> None:
        raise exc

    newest = top.lstat().st_mtime
    for folder, subs, files in os.walk(top, onerror=stop):
        for name in (*subs, *files):
            newest = max(newest, os.lstat(os.path.join(folder, name)).st_mtime)
    return newest


def held_by(top: Path, clock: Callable[[], float]) -> str:
    """Why the worktree at TOP stays although its pull request merged, or ""."""
    try:
        if not stat.S_ISREG((top / ".git").lstat().st_mode):
            return "no worktree stands there"
        wrote = last_write(top)  # before the clock: a write during this walk is no future one
    except OSError as exc:
        return f"cannot tell when it was last written to: {exc}"
    ago = clock() - wrote
    if ago < 0:
        return "a file in it is dated in the future"
    return f"written to {int(ago // 60)} min ago" if ago < QUIET else ""


def sound(one: Found) -> bool:
    """ONE names something: a worktree by its full path, a branch by its name."""
    words = all(isinstance(x, str) and x for x in (one.repo, one.kind, one.name, one.why))
    words = words and isinstance(one.branch, str) and isinstance(one.sha, str)
    return words and (one.kind != "worktree" or os.path.isabs(one.path))


def survey(clock: Callable[[], float] = time.time) -> Survey:
    """What techne calls finished now. It goes out of date at once: ask again before acting on it."""
    done, kept, unread, rest, repos, remote = [], [], [], [], [], 0
    try:
        for repo in ask():
            if repo["error"]:
                unread.append((repo["name"], repo["error"]))
                continue
            repos.append(repo["name"])
            said = locks(repo["path"])
            for item in repo["items"]:
                branch = item["name"] if item["kind"] == "local-branch" else item["branch"]
                one = Found(repo["name"], item["kind"], item["name"], item["path"], item["reason"], branch, item["sha"])
                if one.kind in TAKEN and not sound(one):
                    raise ValueError(f"an item that names nothing: {one}")
                one = with_lock(one, said or {})
                if one.kind in TAKEN and item["group"] == "remove" and item["auto"] is True:
                    held = held_by(Path(one.path), clock) if one.kind == "worktree" else ""
                    judged = bool(held) and not held.startswith(UNKNOWN)
                    if one.kind == "worktree" and said is None:
                        held = "; ".join(x for x in (held, "git does not say whether it is locked") if x)
                    elif one.kind == "worktree" and one.path in said:  # techne names an older lock itself
                        held, judged = "locked since the survey began", True
                    if held:
                        kept.append(one._replace(why=f"{one.why}; {held}", judged=judged))
                    else:
                        done.append(one)
                elif one.kind in TAKEN and item["group"] == "remove":
                    kept.append(one._replace(why=f"{one.why}; no merged pull request of its own"))
                elif item["left"] or item["pr_number"]:  # the last: merged, and in use now
                    kept.append(one)
                elif one.kind in TAKEN:
                    rest.append(one)
                elif one.kind == "remote-branch":
                    remote += 1
    except (LookupError, TypeError, AttributeError, ValueError) as exc:
        raise Unread(f"techne's survey answered in a form this does not know: {exc!r}") from exc
    return Survey(done, kept, rest, remote, unread, repos)
