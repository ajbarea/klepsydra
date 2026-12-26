"""stages.py: which Windows build folders `fleet tidy report` may call finished.

scripts/build-windows.sh copies the repo to C:\\Users\\<you>\\klepsydra-build-<name> for each branch
that builds there. Such a folder can go when every source file in it is in main's history or in a
merged pull request, whatever its name or its age; what a build makes again does not count. This
only reads. Unknown means keep.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import re
import stat
import subprocess
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from finished import QUIET, Unread

REPO = Path(__file__).resolve().parent.parent
GH = os.environ.get("FLEET_GH", "gh")
LIMIT = 60  # seconds, for each question to git or GitHub
SIZE_LIMIT = 300  # seconds: 20 GB of compiled output takes one
WORKERS = 16  # they wait for C:, which answers slowly, and use little of the processor
REUSED = ("klepsydra-build", "klepsydra-build-deploy")  # the default folder, and each install's
NAME = re.compile(r"klepsydra-build(-|$)")
RECORD = ".klepsydra-stage"  # build-windows.sh writes the branch it copied here
TARGET = "src-tauri/target"
# Made again by a build, a test or a linter: the folders of these names anywhere, and these paths.
MADE = {"node_modules", "__pycache__", ".ruff_cache", ".pytest_cache", ".venv"}
MADE_AT = {TARGET, "src-tauri/gen", "fleet/tests/shards", "package-lock.json", RECORD, ".git"}


class Stage(NamedTuple):
    name: str
    why: str
    stays: bool
    source: int  # bytes
    target: int | None  # bytes of compiled output; None when it could not be measured


def root() -> Path:
    """Where build-windows.sh puts them."""
    at = os.environ.get("KLEPSYDRA_STAGE_ROOT")
    return Path(at) if at else Path("/mnt/c/Users") / (os.environ.get("USER") or getpass.getuser())


def run(cmd: list[str], what: str, given: str = "") -> bytes:
    # git names its own repo in GIT_DIR for what a hook or an alias starts, and that wins over -C.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        out = subprocess.run(
            cmd, input=given.encode(), capture_output=True, timeout=LIMIT, env=env, cwd=REPO
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unread(f"{what}: {exc}") from exc
    if out.returncode:
        said = out.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["it said nothing"]
        raise Unread(f"{what}: {said[0]}")
    return out.stdout


def pulls() -> list[dict]:
    """Every pull request of this repo."""
    fields = "number,state,headRefName,headRefOid"
    cmd = [GH, "pr", "list", "--state", "all", "--limit", "10000", "--json", fields]
    said = run(cmd, "GitHub did not list the pull requests")
    try:
        found = json.loads(said)
        if not all(isinstance(p[k], str) for p in found for k in fields.split(",")[1:]):
            raise ValueError("a pull request without a branch")
        return found
    except (ValueError, LookupError, TypeError) as exc:
        raise Unread(f"GitHub listed the pull requests in a form this does not know: {exc!r}") from exc


def merged_blobs(asked: list[dict]) -> set[str]:
    """The id of every file in main's history or in a merged pull request, as far as this clone has
    them: GitHub keeps both for good, unlike a branch."""
    heads = [p["headRefOid"] for p in asked if p["state"] == "MERGED"]
    # The commit graph still lists commits that gc removed, and git then stops at the first.
    git = ["git", "-C", str(REPO), "-c", "core.commitGraph=false"]
    cmd = [*git, "rev-list", "--objects", "--ignore-missing", "--stdin"]
    main = "refs/remotes/origin/main"
    run([*git, "rev-parse", "--verify", f"{main}^{{commit}}"], "main is not known here")  # said by none below
    said = run(cmd, "git did not list what is merged", "\n".join([main, *heads]))
    return {line[:40].decode() for line in said.splitlines()}


def worktrees() -> set[str]:
    cmd = ["git", "-C", str(REPO), "worktree", "list", "--porcelain", "-z"]
    said = run(cmd, "git did not list the worktrees").split(b"\0")
    return {os.path.realpath(os.fsdecode(x[9:])) for x in said if x.startswith(b"worktree ")}


def blob(path: str, told: os.stat_result) -> str:
    """The id git gives the content at PATH; a link's content is where it points."""
    if stat.S_ISLNK(told.st_mode):
        data = os.fsencode(os.readlink(path))
    elif stat.S_ISREG(told.st_mode):
        with open(path, "rb", buffering=0) as f:  # fewer questions to C: than a buffered read
            data = f.read()
    else:
        raise OSError(f"{path} is no file")
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def read(top: Path) -> tuple[dict[str, str], int, float]:
    """(path: id) of every source file in TOP, their bytes, and when something there last changed.
    rsync keeps the old modification times, so the time of the change itself counts too."""

    def stop(exc: OSError) -> None:
        raise exc

    ids, size, newest = {}, 0, 0.0
    for folder, subs, files in os.walk(top, onerror=stop):
        inside = os.path.relpath(folder, top)
        for name in (*subs, *files):
            path = os.path.join(folder, name)
            at = os.path.normpath(os.path.join(inside, name))
            told = os.lstat(path)
            is_folder = stat.S_ISDIR(told.st_mode)
            newest = max(newest, told.st_mtime, told.st_ctime)
            if at in MADE_AT or (is_folder and name in MADE):
                continue
            if not is_folder:
                ids[at] = blob(path, told)
                size += told.st_size
        subs[:] = [s for s in subs if s not in MADE and os.path.normpath(os.path.join(inside, s)) not in MADE_AT]
    return ids, size, newest


def size(found: Iterable[dict]) -> int:
    """The bytes of FOUND, each a Stage as a dict; what could not be measured counts as none."""
    return sum(s["source"] + (s["target"] or 0) for s in found)


def gb(size: int) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e8 else f"{size / 1e6:.0f} MB"


def compiled(top: Path) -> int | None:
    at = top / TARGET
    if not os.path.lexists(at):
        return 0
    try:
        out = subprocess.run(
            ["du", "-s", "-B1", "--apparent-size", "--", str(at)],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=SIZE_LIMIT,
        )  # fmt: skip
        return None if out.returncode else int(out.stdout.split()[0])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return None


def branch_of(top: Path) -> str:
    """The branch the build recorded, or "": none was, or it built a bare commit."""
    try:
        return (top / RECORD).read_text().strip()
    except FileNotFoundError:
        return ""


def judge(top: Path, asked: list[dict], known: set[str], trees: set[str], now: Callable[[], float]) -> Stage:
    why, size, stays = [], 0, True
    try:
        if top.is_symlink():
            return Stage(top.name, "a link", True, 0, 0)
        if (top / ".git").is_dir() or os.path.realpath(top) in trees:
            why.append("a git checkout stands there")
        if top.name in REUSED:
            why.append("it is built in again and again")
        ids, size, newest = read(top)
        branch = branch_of(top)
        own = [p for p in asked if p["headRefName"] == branch] if branch not in ("", "main") else []
        if still := [p for p in own if p["state"] == "OPEN"]:
            why.append(f"#{still[0]['number']} of {branch} is open")
        elif branch not in ("", "main") and not any(p["state"] == "MERGED" for p in own):
            why.append(f"{branch} has no merged pull request")
        if new := sorted(at for at, one in ids.items() if one not in known):
            some = ", ".join(new[:3]) + (", ..." if len(new) > 3 else "")
            why.append(f"{len(new)} file(s) in no merged work this clone has: {some}")
        ago = now() - newest
        if ago < 0:
            why.append("a file in it is dated in the future")
        elif ago < QUIET:
            why.append(f"changed {int(ago // 60)} min ago")
        if not ids:
            why.append("it holds no source file")
        if not why:
            stays = False
            why.append("all its source files are merged" + (f", with {branch}" if own else ""))
    except (OSError, UnicodeError) as exc:
        why.append(f"it cannot be read: {exc}")
    return Stage(top.name, "; ".join(why), stays, size, compiled(top))


def survey(now: Callable[[], float] = time.time) -> list[Stage]:
    """Every build folder. It goes out of date at once: ask again before acting on it."""
    at = root()
    try:
        tops = sorted(p for p in at.iterdir() if NAME.match(p.name) and p.is_dir())
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise Unread(f"{at}: {exc}") from exc
    if not tops:
        return []
    asked = pulls()
    known, trees = merged_blobs(asked), worktrees()
    with ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(lambda top: judge(top, asked, known, trees, now), tops))
