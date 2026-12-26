"""stages.py: which Windows build folders `fleet tidy report` may call finished.

scripts/build-windows.sh copies the repo to C:\\Users\\<you>\\klepsydra-build-<name> for each branch
that builds there. Such a folder can go when every source file in it is in main's history or in a
merged pull request, whatever its name or its age; what a build makes again does not count. This
only reads. Unknown means keep. Every question to git, GitHub and du has a time limit; a plain read
of C: has none, so a drive that hangs holds the report until it answers.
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
BUILD = REPO / "scripts/build-windows.sh"
GH = os.environ.get("FLEET_GH", "gh")
LIMIT = 60  # seconds, for each question to git or GitHub
SIZE_LIMIT = 300  # seconds: 20 GB of compiled output takes one
CHUNK = 1 << 24  # bytes read at once; nearly every file fits
WORKERS = 16  # they wait for C:, which answers slowly, and use little of the processor
REUSED = ("klepsydra-build", "klepsydra-build-deploy")  # the default folder, and each install's
NAME = re.compile(r"klepsydra-build(-|$)")
RECORD = ".klepsydra-stage"  # build-windows.sh writes the branch it copied here
TARGET = "src-tauri/target"
# Made again by a build, a test or a linter: the folders of these names anywhere, and these paths.
MADE = {"node_modules", "__pycache__", ".ruff_cache", ".pytest_cache", ".venv"}
MADE_AT = {TARGET, "src-tauri/gen/schemas", "fleet/tests/shards", "package-lock.json", RECORD, ".git"}


class Stage(NamedTuple):
    name: str
    why: str
    stays: bool
    source: int  # bytes
    target: int | None  # bytes of compiled output; None when it could not be measured
    judged: bool = True  # False: it stays only because something could not be read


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
        if not all(isinstance(p["number"], int) for p in found):
            raise ValueError("a pull request without a number")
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


def kind(at: Path) -> int:
    """The mode of what stands at AT, 0 for nothing. Only "no such file" is nothing: os.path.lexists
    says no to any error, so one failed look at C: would hide a checkout or a build."""
    try:
        return os.lstat(at).st_mode
    except FileNotFoundError:
        return 0


def is_checkout(top: Path) -> bool:
    """The rule build-windows.sh refuses a folder by: a .git of any kind that is not shown to be a
    stale copy. An older build brought the .git file of the worktree it copied."""
    if not kind(top / ".git"):
        return False
    # Only 1 is its no: 127 is a script without that rule.
    ask = '. "$1" || exit; git_is_live "$2" "$3" && echo yes || { [[ $? == 1 ]] && echo no; }'
    cmd = ["bash", "-c", ask, "bash", str(BUILD), str(top), str(REPO)]
    return run(cmd, "nobody said whether it is a git checkout") != b"no\n"


def blob(path: str, told: os.stat_result) -> str:
    """The id git gives the content at PATH; a link's content is where it points."""
    if stat.S_ISLNK(told.st_mode):
        data = os.fsencode(os.readlink(path))
    elif stat.S_ISREG(told.st_mode):
        done = hashlib.sha1(b"blob %d\0" % told.st_size, usedforsecurity=False)
        with open(path, "rb", buffering=0) as f:  # fewer questions to C: than a buffered read
            while data := f.read(CHUNK):
                done.update(data)
        return done.hexdigest()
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
            if is_folder and name in files:  # os.walk could not see what it is, and never enters it
                raise OSError(f"{path} was not looked into")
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


def compiled(top: Path) -> tuple[int | None, float]:
    """The bytes of its compiled output, None when du did not say, and when any of it last changed:
    a build started by hand writes nowhere else."""
    at = top / TARGET
    try:
        if not kind(at):
            return 0, 0
        out = subprocess.run(
            ["du", "-s", "-B1", "--apparent-size", "--time", "--time-style=+%s", "--", str(at)],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=SIZE_LIMIT,
        )  # fmt: skip
        size, newest = out.stdout.split()[:2]
        # It ends with 1 when a file goes while it looks, as in a build: the time still counts.
        return None if out.returncode else int(size), int(newest)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None, 0


def branch_of(top: Path) -> str:
    """The branch the build recorded, or "": none was, or it built a bare commit."""
    at = top / RECORD
    try:
        if not stat.S_ISREG(os.lstat(at).st_mode):  # reading a pipe would wait for a writer
            raise OSError(f"{at} is no file")
        return at.read_text().strip()
    except FileNotFoundError:
        return ""


def judge(top: Path, asked: list[dict], known: set[str], now: Callable[[], float]) -> Stage | None:
    """What to say about TOP; None when it is no folder."""
    why, doubt, size, made, stays = [], [], 0, None, True
    try:
        mode = os.lstat(top).st_mode
        if stat.S_ISLNK(mode):
            return Stage(top.name, "a link", True, 0, 0)
        if not stat.S_ISDIR(mode):
            return None
        made, built = compiled(top)
        if made is None:
            doubt.append("its compiled output could not be measured")
        if is_checkout(top):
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
        ago = now() - max(newest, built)
        if ago < 0:
            why.append("a file in it is dated in the future")
        elif ago < QUIET:
            why.append(f"changed {int(ago // 60)} min ago")
        if not ids:
            why.append("it holds no source file")
        if not why and not doubt:
            stays = False
            why.append("all its source files are merged" + (f", with {branch}" if own else ""))
    except (Unread, OSError, UnicodeError) as exc:
        doubt.append(f"it cannot be read: {exc}")
    return Stage(top.name, "; ".join(why + doubt), stays, size, made, bool(why))


def survey(now: Callable[[], float] = time.time) -> list[Stage]:
    """Every build folder. It goes out of date at once: ask again before acting on it."""
    at = root()
    try:
        tops = sorted(p for p in at.iterdir() if NAME.match(p.name))
    except FileNotFoundError:
        if "microsoft" in os.uname().release.lower() and not at.parent.is_dir():
            raise Unread(f"{at} is not there; C: is not mounted") from None  # no answer, not "none"
        return []
    except OSError as exc:
        raise Unread(f"{at}: {exc}") from exc
    if not tops:
        return []
    asked = pulls()
    known = merged_blobs(asked)
    with ThreadPoolExecutor(WORKERS) as pool:
        return [s for s in pool.map(lambda top: judge(top, asked, known, now), tops) if s]
