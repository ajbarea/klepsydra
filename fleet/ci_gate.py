#!/usr/bin/env python3
"""ci_gate.py: no push leaves the machine unless it passed the fast tier of what CI runs on it (#739, #906).

  ci_gate.py run [--full] [--no-cache]     `make pre-push`: the fast tier of the CI checks
                                           the change reaches (ci-gate.toml), then a stamp on
                                           the tree; --full (FULL=1) runs what CI runs,
                                           but for a check with full = false
  ci_gate.py hook REMOTE URL               git's pre-push hook, the refs on stdin
  ci_gate.py parity [DIR]                  every CI step has its counterpart in ci-gate.toml
  ci_gate.py changed [BASE [HEAD]]         the files BASE..HEAD changes, one a line, as the gate
                                           and CI's change-scoped steps both read them; with no
                                           BASE, the ones a gate run would read now
  ci_gate.py status [DIR]                  whether the worktree's tree carries a passing stamp
  ci_gate.py install DIR...                put the pre-push hook in each repo (all its worktrees)
  ci_gate.py ensure ROOT                   install in ROOT and every repo directly under it
  ci_gate.py doctor ROOT                   worktrees under ROOT whose pushes skip the gate
  ci_gate.py stats DAYS [OWNER/REPO...]    red runs per merged PR, cancelled share, per repo

The stamp is keyed by the tree the gate saw: the worktree as `git add -A` would commit it,
taken before and after the checks (a check that changed the worktree leaves no stamp); with
untracked files about, which checks reading git's own file list cannot see, it does not run.
It measures the branch's tree, not the merge commit CI builds, and only the checks whose
paths the change reaches since the merge base with origin/main.

Two tiers (#906): a check with `fast = false` (with `full = false`, in both) is left to CI, whose required check it is part
of, and one with `fast = "command"` runs that cheaper command here. A stamp says the tier it
came from and what it left to CI; CI reads neither a stamp nor a cached pass. The fast tier
decides a push and CI a merge, so a fast pass right after a red full run replaces its record, with a warning.

The hook accepts a branch push only when the pushed commit's tree carries a passing stamp,
and, when GitHub says a run on the branch's remote head that the push would cancel (its
workflow's concurrency) is still going, only when some run on that head is already red. A
commit without ci-gate.toml is outside the gate: the hook decides that in bash, before
python. When GitHub cannot be asked (gh missing, failing, rate limited, past
FLEET_CI_GATE_TIMEOUT seconds), the push waits only while our own last push of that head is
younger than FLEET_CI_GATE_WINDOW_MIN minutes (a CI run's length here), then goes with a
logged warning: never a silent pass, never a block that outlives the outage.
"""

import contextlib
import datetime
import functools
import hashlib
import json
import logging
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

GATE = Path(__file__).resolve()
MANIFEST = "ci-gate.toml"
ZERO = "0" * 40
GH = os.environ.get("FLEET_GH", "gh")
ASK_S = float(os.environ.get("FLEET_CI_GATE_TIMEOUT", "15"))
WINDOW_MIN = float(os.environ.get("FLEET_CI_GATE_WINDOW_MIN", "30"))
# A run queued or in progress longer than this holds no push: stuck, not running (the
# longest job here, the whole fleet suite, has 75 minutes).
PR_ONLY = "${{ github.event_name == 'pull_request' }}"
STALE_MIN = float(os.environ.get("FLEET_CI_GATE_STALE_MIN", "90"))
KEEP_DAYS = 14  # stamps, cached check results, logs and push records older than this are pruned
# Checks of the fast tier run at once, inside the one heavy slot make pre-push takes.
_jobs = os.environ.get("FLEET_CI_GATE_JOBS", "")
JOBS = max(1, int(_jobs)) if _jobs.isdecimal() else min(4, os.cpu_count() or 1)
RED = {"failure", "timed_out", "startup_failure"}
CLASSES = {"tests", "lint", "format", "types", "shellcheck", "mutation", "bench", "build", "docs", "security"}
MARK = "# fleet ci-gate (klepsydra#739)"
TOP_KEYS = {"base", "setup_uses", "skip_workflows", "check", "skip"}
CHECK_KEYS = {"id", "class", "ci", "paths", "run", "heavy", "requires", "cache", "fast", "full"}
SKIP_KEYS = {"ci", "why"}


class GateError(Exception):
    """A refusal or a broken setup, with the line to print."""


class Refused(GateError):
    """A refused push that is in the log already."""


@functools.cache
def start_log():
    """Log to the fleet's own file. It never rotates it: flog (lib.sh) does, under a lock of its own.
    Set up at the first line there is to log, so a run with nothing to say adds no start and stop."""
    sys.path.append(str(GATE.parent))  # -I leaves it out; last, as this folder has a trace.py too
    import applog
    from fleet_version import fleet_version

    state = Path(os.environ.get("FLEET_STATE", Path.home() / ".local/state/fleet-orchestrator"))
    path = os.environ.get("FLEET_LOG") or str(state / "log/fleet.log")
    # A run the fleet's own script started is part of that script's (lib.sh, FLEET_RUN_ID).
    run = os.environ.get("FLEET_RUN_ID", "") if os.environ.get("TRACEPARENT") else ""
    applog.setup("fleet", fleet_version(), file=False if path == os.devnull else path, stderr=False,
                 max_bytes=1 << 40, run_id=run if len(run) == 12 and run.isalnum() else None)
    return applog


def event(level, name, message, /, **fields):
    """One named line in the fleet log; never fails the caller, as a push must not wait on a log."""
    try:
        start_log().event(logging.getLogger("fleet::ci-gate"), level, name, message, **fields)
    except Exception as e:
        print(f"ci-gate: not in the fleet log ({name}): {type(e).__name__}: {e}", file=sys.stderr)


def ms(began):
    return round((time.monotonic() - began) * 1000, 3)


def git(*args, cwd=None, env=None, check=True, strip=True):
    """git's stdout (stripped unless strip=False); a failure raises GateError with git's
    first stderr line."""
    p = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)
    if check and p.returncode != 0:
        first = (p.stderr.strip().splitlines() or ["no output"])[0]
        raise GateError(f"git {' '.join(args[:3])} failed: {first}")
    if not check:
        return p
    return p.stdout.strip() if strip else p.stdout


def toplevel(cwd="."):
    p = git("rev-parse", "--show-toplevel", cwd=cwd, check=False)
    if p.returncode != 0:
        raise GateError(f"{os.path.abspath(cwd)} is not in a git worktree")
    return Path(p.stdout.strip())


def common_dir(top):
    return Path(git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=top))


def state_dir(top):
    return common_dir(top) / "ci-gate"


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# --- the manifest ---


def load_manifest(top, text=None):
    """ci-gate.toml as a dict, validated; GateError names the first problem."""
    import tomllib  # here, so the hook runs on a python3 older than 3.11

    try:
        m = tomllib.loads(text if text is not None else (top / MANIFEST).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise GateError(f"no {MANIFEST} in {top}: this repo has no CI gate yet") from None
    except tomllib.TOMLDecodeError as e:
        raise GateError(f"{MANIFEST} does not parse: {e}") from None
    bad = set(m) - TOP_KEYS
    if bad:
        raise GateError(f"{MANIFEST}: unknown key(s) {sorted(bad)}; known: {sorted(TOP_KEYS)}")
    ids = set()
    for c in m.setdefault("check", []):
        bad = set(c) - CHECK_KEYS
        if bad:
            raise GateError(f"{MANIFEST}: check {c.get('id', '?')!r} has unknown key(s) {sorted(bad)}")
        for k in ("id", "class", "ci", "run"):
            if not c.get(k):
                raise GateError(f"{MANIFEST}: check {c.get('id', '?')!r} needs {k!r}")
        if c["id"] in ids:
            raise GateError(f"{MANIFEST}: check id {c['id']!r} appears twice")
        ids.add(c["id"])
        if c["class"] not in CLASSES:
            raise GateError(f"{MANIFEST}: check {c['id']!r} has class {c['class']!r}; known: {sorted(CLASSES)}")
        if not isinstance(c.get("cache", True), bool) or not isinstance(c.get("heavy", False), bool):
            raise GateError(f"{MANIFEST}: check {c['id']!r}: cache and heavy are true or false")
        if "fast" in c and c["fast"] is not False and not (isinstance(c["fast"], str) and c["fast"].strip()):
            raise GateError(f"{MANIFEST}: check {c['id']!r}: fast is false (left to CI) or the command to run instead")
        if "full" in c and (c["full"] is not False or c.get("fast") is not False):
            raise GateError(f"{MANIFEST}: check {c['id']!r}: full is only ever false (left to CI in both tiers), beside fast = false")
        if "{files}" in c["run"] + str(c.get("fast", "")) and not c.get("paths"):
            raise GateError(f"{MANIFEST}: check {c['id']!r} runs on {{files}} but names no paths")
        if not all(isinstance(x, str) and x for x in c["ci"] + c.get("paths", []) + c.get("requires", [])):
            raise GateError(f"{MANIFEST}: check {c['id']!r}: ci, paths and requires are lists of strings")
    for s in m.setdefault("skip", []):
        bad = set(s) - SKIP_KEYS
        if bad:
            raise GateError(f"{MANIFEST}: a skip has unknown key(s) {sorted(bad)}")
        if not s.get("ci") or not str(s.get("why", "")).strip():
            raise GateError(f"{MANIFEST}: every skip names its ci steps and a why: {s}")
    m.setdefault("setup_uses", [])
    m.setdefault("skip_workflows", {})
    m.setdefault("base", "origin/main")
    return m


# --- parity: the workflows against the manifest ---


def workflow_events(wf):
    """The events a parsed workflow runs on; YAML 1.1 reads a bare `on:` key as True."""
    on = wf.get("on", wf.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return {str(e) for e in on}
    if isinstance(on, dict):
        return {str(e) for e in on}
    return set()


def step_label(step):
    if step.get("name"):
        return str(step["name"])
    if step.get("uses"):
        return str(step["uses"])
    return (str(step.get("run", "")).strip().splitlines() or ["(empty step)"])[0]


def ci_steps(top):
    """{key: [uses-or-None, one per step of that label]} for every step of every workflow a push or pull request runs, the
    set of workflow files that run on neither, and the keys two steps share. Key:
    FILE/JOB/STEP-LABEL. Parity is by step, not by command: a step whose run changes under
    its name keeps its counterpart, which the diff's reviewer judges (ci.yml and
    ci-gate.toml sit side by side in every such change)."""
    try:
        import yaml
    except ImportError:
        raise GateError(
            "PyYAML is missing, so the workflows cannot be read: install python3-yaml (apt) "
            "or run with uv run --no-project --with pyyaml"
        ) from None
    steps, other, dups = {}, set(), []
    wdir = top / ".github/workflows"
    files = sorted(list(wdir.glob("*.yml")) + list(wdir.glob("*.yaml"))) if wdir.is_dir() else []
    for f in files:
        try:
            wf = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as e:
            raise GateError(f"{f.name} does not parse as YAML: {e}") from None
        if not workflow_events(wf) & {"push", "pull_request", "pull_request_target"}:
            other.add(f.name)
            continue
        for job_id, job in (wf.get("jobs") or {}).items():
            if not isinstance(job, dict):
                continue
            if job.get("uses"):  # a reusable workflow: one step, its own name
                steps.setdefault(f"{f.name}/{job_id}/{job['uses']}", []).append(None)
                continue
            for step in job.get("steps") or []:
                key = f"{f.name}/{job_id}/{step_label(step)}"
                if key in steps:  # a second step of one name would hide behind the first
                    dups.append(key)
                steps.setdefault(key, []).append(step.get("uses"))
    return steps, other, dups


def parity_problems(top, manifest=None):
    """What keeps the manifest from covering CI, one line each (empty: in parity)."""
    m = manifest or load_manifest(top)
    steps, other, dups = ci_steps(top)
    named = {}
    for kind, entries in (("check", m["check"]), ("skip", m["skip"])):
        for e in entries:
            for key in e["ci"]:
                if key in named:
                    named[key].append(kind)
                else:
                    named[key] = [kind]
    gated_files = {k.split("/", 1)[0] for k in steps}
    setup = set(m["setup_uses"])

    def all_setup(key):  # every step of the label is runner setup, which needs no counterpart
        return all(u and u.split("@")[0] in setup for u in steps[key])

    out = [f"CI has two steps labelled {key!r} in one job: name each step apart, so each has its counterpart"
           for key in dups if not all_setup(key)]
    for key in steps:
        if key in named or all_setup(key):
            continue
        out.append(f"CI runs {key!r}, which {MANIFEST} neither checks nor skips with a why")
    for key, kinds in named.items():
        if len(kinds) > 1:
            out.append(f"{MANIFEST} names {key!r} {len(kinds)} times; name each CI step once")
        if key not in steps:
            out.append(f"{MANIFEST} names {key!r}, which no workflow a push or pull request runs has")
    for wf in m["skip_workflows"]:
        if wf not in other and wf not in gated_files:
            out.append(f"{MANIFEST} skips workflow {wf!r}, which does not exist")
        elif wf in gated_files:
            out.append(f"{MANIFEST} skips workflow {wf!r}, but it runs on a push or pull request")
    for wf in sorted(other - set(m["skip_workflows"])):
        out.append(f"workflow {wf!r} runs on no push or pull request: list it under [skip_workflows] with a why")
    return out


# --- the tree the gate sees ---


def worktree_tree(top):
    """The tree `git add -A` would commit now, written with a scratch index (the real one
    is left alone)."""
    index = Path(git("rev-parse", "--path-format=absolute", "--git-path", "index", cwd=top))
    fd, tmp = tempfile.mkstemp(prefix="ci-gate-index.", dir=index.parent)
    os.close(fd)
    try:
        if index.exists():
            shutil.copyfile(index, tmp)
        else:
            os.unlink(tmp)
        env = {**os.environ, "GIT_INDEX_FILE": tmp}
        git("add", "-A", "--", ".", cwd=top, env=env)
        return git("write-tree", cwd=top, env=env)
    finally:
        Path(tmp).unlink(missing_ok=True)


def pathspecs(paths):
    return [p if p.startswith(":") else f":(glob){p}" for p in paths]


def empty_tree(top):
    return git("hash-object", "-t", "tree", "/dev/null", cwd=top)


def changed_files(top, base, tree):
    """Files that differ between BASE and TREE, deletions included; with no base, every
    file of TREE. NUL-separated, so a name git would quote (non-ASCII, a tab) comes whole."""
    out = git("diff", "--name-only", "-z", "--no-renames", base or empty_tree(top), tree, cwd=top, strip=False)
    return [f for f in out.split("\0") if f]


def changed_status(top, base, tree, paths):
    """(reached, files, gone) for one check: whether any file under PATHS differs between BASE
    and TREE, those that still exist, and those deleted. One git process."""
    out = git("diff", "--name-status", "-z", "--no-renames", base or empty_tree(top), tree, "--", *pathspecs(paths),
              cwd=top, strip=False)
    parts = out.split("\0")
    rows = list(zip(parts[0::2], parts[1::2]))  # -z --name-status: STATUS NUL PATH NUL ...
    return bool(rows), [f for st, f in rows if f and st != "D"], [f for st, f in rows if f and st == "D"]


def resolve_base(top, ref):
    p = git("merge-base", ref, "HEAD", cwd=top, check=False)
    return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else None


def tool_marks(names, top=None):
    """Each command's resolved file, size and time: a new version of a tool is a new mark. A
    rustup proxy (cargo) is one file whatever toolchain it runs, so its version is asked in TOP."""
    out = []
    for name in names:
        path = shutil.which(name)
        try:
            st = os.stat(path) if path else None
        except OSError:
            st = None
        out.append([name, os.path.realpath(path), st.st_size, st.st_mtime_ns] if st else [name, None])
        if st and os.path.basename(out[-1][1]) == "rustup":
            p = subprocess.run([path, "-vV"], cwd=top, capture_output=True, text=True, stdin=subprocess.DEVNULL)
            out[-1].append([p.returncode, p.stdout])
    return out


def check_tools(top, check):
    # The first mark is run_check's: a pass from a run with SIGPIPE at its default is not one.
    return [["SIGPIPE", "ignored"], *tool_marks(["bash", "git", "python3", *check.get("requires", [])], top)]


def check_key(top, tree, check, files, gone):
    """What a cached pass of CHECK is valid for: its definition with the command this tier ran
    (a fast pass never answers for CI's command), the tools it names, the content of every file
    under its paths in TREE, the changed files it was given, and the ones deleted under its
    paths (a check may read CI_GATE_CHANGED_FILE, deletions included, to choose what it runs)."""
    listing = tree
    if check.get("paths"):  # every file under the paths with its blob: the diff from the empty tree
        listing = git("diff", "--raw", "--no-renames", "--no-abbrev", empty_tree(top), tree, "--", *pathspecs(check["paths"]), cwd=top)
    h = hashlib.sha256()
    for part in (json.dumps([check, check_tools(top, check)], sort_keys=True), listing, "\n".join(files), "\n".join(gone)):
        h.update(part.encode())
        h.update(b"\0")
    return h.hexdigest()


def prune(sd):
    cutoff = time.time() - KEEP_DAYS * 86400
    for sub in ("trees", "checks", "logs", "pushes", "changed", "shards"):
        d = sd / sub
        if not d.is_dir():
            continue
        for f in d.iterdir():
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError:
                pass


# --- run: make pre-push ---


def for_tier(check, full):
    """CHECK as this tier runs it: `run` is the command, CI's own or the fast one; None when
    the tier leaves it to CI."""
    if check.get("full") is False:
        return None
    fast = check.get("fast")
    if full or fast is None:
        return check
    return {**check, "run": fast, "heavy": False} if fast else None


# What make hands its children: `make pre-push FULL=1` would reach every make a check runs.
MAKE_ENV = ("FULL", "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "MAKELEVEL")


def run_check(top, check, base, tree, files, changed_file, logpath, use_cache=True, stream=True):
    """Run one check, its output to LOGPATH and (STREAM) to the terminal; its exit status."""
    missing = [r for r in check.get("requires", []) if shutil.which(r) is None]
    if missing:
        msg = f"needs {', '.join(missing)} on PATH, as CI has; install it and run make pre-push again\n"
        if stream:
            sys.stdout.write(msg)
        logpath.write_text(msg, encoding="utf-8")
        return 127
    cmd = check["run"].replace("{files}", " ".join(shlex.quote(f) for f in files))
    # In a box: what the check leaves in its temporary folder, or running, is removed and fails it,
    # as in CI (fleet/tests/box.py). Its path is relative: heavy.sh knows a command by its words, and
    # what it learned of one's memory in one worktree must count in the next.
    argv = [sys.executable, "-I", os.path.relpath(GATE.parent / "tests/box.py", top), "--check", "bash", "-c", cmd]
    fleet = os.environ.get("FLEET_CMD") or shutil.which("fleet")
    if check.get("heavy") and os.environ.get("FLEET_HEAVY_HELD") != "1" and fleet:
        argv = [fleet, "heavy", *argv]
    # GitHub's runner starts every step with SIGPIPE ignored, which each child inherits, so a
    # writer whose reader left early gets an error there ("write error: Broken pipe") and dies
    # unseen here (#1019, PR #1022). subprocess gives its children the default back, so bash
    # ignores it again on the way to the check, in the same process.
    argv = ["bash", "-c", "trap '' PIPE; exec \"$@\"", "ci-gate", *argv]
    # CI's shell has no BASH_ENV or ENV; a fleet worker's (oom-tool.sh) would run in every
    # shell a check starts. The rank they set is inherited anyway.
    # git sets GIT_DIR and the like for what `git rebase --exec` or an alias starts, and a suite
    # that plants a repo of its own would then write into this one.
    of_git = git("rev-parse", "--local-env-vars", cwd=top).split()
    env = {k: v for k, v in os.environ.items() if k not in ("BASH_ENV", "ENV", *MAKE_ENV, *of_git)}
    # The changed list goes in a file: one environment string holds at most 128 KiB.
    env |= {"CI_GATE_BASE": base or "", "CI_GATE_TREE": tree, "CI_GATE_CHANGED_FILE": str(changed_file)}
    # What a check's own record of passes (ci-gate-shards.sh) is keyed by, beside the tree.
    env["CI_GATE_TOOLS"] = hashlib.sha256(json.dumps(check_tools(top, check)).encode()).hexdigest()[:12]
    if not use_cache:  # a check's own record of passes (ci-gate-shards.sh) is not read either
        env["CI_GATE_NO_CACHE"] = "1"
    with logpath.open("w", encoding="utf-8") as lf:
        if not stream:
            return subprocess.run(argv, cwd=top, env=env, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT).returncode
        p = subprocess.Popen(argv, cwd=top, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in p.stdout:
            sys.stdout.write(line)
            lf.write(line)
        return p.wait()


SHOWN = 60  # lines of a failed check's log shown when checks run at once; the log has the rest


def cmd_run(args):
    bad = [a for a in args if a not in ("--no-cache", "--full")]
    if bad:
        raise GateError(f"usage: ci_gate.py run [--full] [--no-cache] (not {' '.join(bad)})")
    began = time.monotonic()
    use_cache, full = "--no-cache" not in args, "--full" in args
    top = toplevel()
    m = load_manifest(top)
    sd = state_dir(top)
    problems = parity_problems(top, m)
    if problems:
        print("ci-gate: ci-gate.toml is out of step with CI, so nothing is stamped:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        event(logging.WARNING, "fleet.ci_gate.not_run", "pre-push gate not run: ci-gate.toml is out of step with CI", problems=problems[:5])
        return 1
    untracked = [f for f in git("ls-files", "--others", "--exclude-standard", "-z", cwd=top, strip=False).split("\0") if f]
    if untracked:
        listed = ", ".join(untracked[:5]) + (f" and {len(untracked) - 5} more" if len(untracked) > 5 else "")
        print(f"ci-gate: untracked files ({listed}) would be in the stamped tree, but checks that read git's files "
              "(git grep, git ls-files) cannot see them; git add them, or ignore them, then run make pre-push again",
              file=sys.stderr)
        event(logging.WARNING, "fleet.ci_gate.not_run", "pre-push gate not run: untracked files", files=untracked[:5], count=len(untracked))
        return 1
    tree = worktree_tree(top)
    head = git("rev-parse", "HEAD", cwd=top)
    base = resolve_base(top, m["base"])
    changed = changed_files(top, base, tree)
    tier = "full" if full else "fast"
    print(f"ci-gate: tree {tree[:12]}, {len(changed)} file(s) changed since {base[:12] if base else 'the start'}; {tier} tier", flush=True)
    changed_file = sd / "changed" / f"{tree[:12]}-{os.getpid()}.txt"
    changed_file.parent.mkdir(parents=True, exist_ok=True)
    changed_file.write_text("".join(f + "\n" for f in changed), encoding="utf-8")
    # The full tier's checks take heavy slots, so they run one at a time, output as it comes.
    jobs = 1 if full else JOBS
    stream = jobs == 1
    total = len(m["check"])
    said = threading.Lock()

    def one(n, listed):
        reached, files, gone = changed_status(top, base, tree, listed["paths"]) if listed.get("paths") else (True, [], [])
        c = for_tier(listed, full)
        row = {"id": listed["id"], "class": listed["class"], "rerun": (c or listed)["run"]}
        if not reached:
            return {**row, "status": "not reached"}
        if c is None:
            return {**row, "status": "left to CI"}
        if "{files}" in c["run"] and not files:
            return {**row, "status": "not reached"}
        name = f"── [{n}/{total}] {c['id']} ({c['class']})"
        did = f"{name}: {c['run']}"
        key = check_key(top, tree, c, files, gone)
        # A cache = false check never writes an entry, and its key names that, so none is found.
        if use_cache and (sd / "checks" / key).exists():
            print(f"{name}: passed before on these files", flush=True)
            return {**row, "status": "cached"}
        if stream:
            print(did, flush=True)
        logpath = sd / "logs" / f"{tree[:12]}-{c['id']}.log"
        logpath.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        rc = run_check(top, c, base, tree, files, changed_file, logpath, use_cache, stream)
        row |= {"rc": rc, "secs": round(time.monotonic() - t0, 1), "log": str(logpath)}
        # Cached at once while the tree is unmoved, so a run stopped midway (a timeout, ^C)
        # resumes past the checks it already passed.
        if rc == 0 and c.get("cache", True) and worktree_tree(top) == tree:
            write_atomic(sd / "checks" / key, tree + "\n")
        elif rc != 0:  # the newer answer: an older pass on these files no longer stands
            (sd / "checks" / key).unlink(missing_ok=True)
        if not stream:
            text = f"{did}: {'passed' if rc == 0 else 'FAILED'} in {row['secs']:.0f} s"
            if rc != 0:
                tail = logpath.read_text(encoding="utf-8", errors="replace").splitlines()
                cut = f"   (last {SHOWN} of {len(tail)} lines)" if len(tail) > SHOWN else ""
                text += "\n".join([cut, *tail[-SHOWN:]])
            with said:
                print(text, flush=True)
        return {**row, "status": "passed" if rc == 0 else "failed"}

    pool = ThreadPoolExecutor(max_workers=jobs)
    try:
        started = [pool.submit(one, n, c) for n, c in enumerate(m["check"], 1)]
        results = [f.result() for f in started]
    finally:  # ^C or an error: the checks not started yet never start
        pool.shutdown(cancel_futures=True)
    changed_file.unlink(missing_ok=True)
    ran = sum(r["status"] in ("passed", "failed") for r in results)
    old = read_json(sd / "trees" / f"{tree}.json") or {}
    after = worktree_tree(top)
    failed = [r for r in results if r["status"] == "failed"]
    ci_only = [r["id"] for r in results if r["status"] == "left to CI"]
    rec = {"tree": tree, "head": head, "base": base, "at": time.time(), "tier": tier, "left_to_ci": ci_only, "results": results}
    if after != tree:
        moved = changed_files(top, tree, after)
        print(f"ci-gate: the worktree changed while the checks ran ({', '.join(moved[:5])}), so nothing is stamped; run make pre-push again", file=sys.stderr)
        rec["passed"] = False
        rec["moved"] = moved
        event(logging.WARNING, "fleet.ci_gate.failed", "pre-push gate: the worktree changed while the checks ran", outcome="failure",
              duration_ms=ms(began), tree=tree, tier=tier, moved=moved[:5])
        write_atomic(sd / "trees" / f"{tree}.json", json.dumps(rec, indent=1))
        return 1
    rec["passed"] = not failed
    write_atomic(sd / "trees" / f"{tree}.json", json.dumps(rec, indent=1))
    prune(sd)
    cached = sum(r["status"] == "cached" for r in results)
    unreached = sum(r["status"] == "not reached" for r in results)
    if failed:
        print(f"ci-gate: FAILED {len(failed)} check(s), {ran} run; this tree cannot be pushed:", file=sys.stderr)
        for r in failed:
            print(f"  - {r['id']} ({r['class']}): rerun with: {r['rerun']}   log: {r['log']}", file=sys.stderr)
        event(logging.WARNING, "fleet.ci_gate.failed", "pre-push gate failed", outcome="failure", duration_ms=ms(began), tree=tree, tier=tier, repo=str(top),
              failed=",".join(r["id"] for r in failed), logs=[str(r["log"]) for r in failed])
        return 1
    print(f"ci-gate: passed ({ran} run, {cached} passed before, {unreached} not reached, {len(ci_only)} left to CI); tree {tree[:12]} stamped")
    if ci_only:
        print(f"ci-gate: not run here, CI's required checks run them: {', '.join(ci_only)}"
              + ("" if full else " (make pre-push FULL=1 runs them too, but for what may only run in CI)"))
    # What this run did not run as CI does: left to CI, or by its cheaper command.
    lesser = {r["id"] for r, c in zip(results, m["check"]) if r["status"] == "left to CI" or r["rerun"] != c["run"]}
    red = [r["id"] for r in old.get("results", []) if old.get("tier") == "full" and r["status"] == "failed" and r["id"] in lesser]
    if red:
        print(f"ci-gate: WARNING: make pre-push FULL=1 found {', '.join(red)} red on this same tree; CI decides, and will block the merge if it agrees")
    if tree != git("rev-parse", "HEAD^{tree}", cwd=top):
        print("ci-gate: the stamp is for your working tree, which is not committed yet: commit all of it as it is, and the push is accepted")
    event(logging.INFO, "fleet.ci_gate.passed", "pre-push gate passed", outcome="success", duration_ms=ms(began), tree=tree, tier=tier, ran=ran, cached=cached, left_to_ci=len(ci_only))
    return 0


def cmd_status(args):
    top = toplevel(args[0] if args else ".")
    tree = worktree_tree(top)
    rec = read_json(state_dir(top) / "trees" / f"{tree}.json")
    if rec and rec.get("passed"):
        left = rec.get("left_to_ci") or []
        print(f"stamped: tree {tree[:12]} passed make pre-push" + (f"; left to CI: {', '.join(left)}" if left else ""))
        return 0
    why = "failed" if rec else "has not run"
    print(f"not stamped: make pre-push {why} on tree {tree[:12]}")  # logcheck: ignore[stderr-for-errors] # the answer `status` was asked for
    return 1


# --- hook: git's pre-push ---


def gh_slug(url):
    """OWNER/REPO of a GitHub remote URL (https, ssh, scp form; any case), else None."""
    import re

    u = url.lower().rstrip("/")
    m = re.search(r"github\.com(?::[0-9]+)?[:/]+([^/]+)/([^/]+)$", u)
    if not m:
        return None
    name = m.group(2)
    return f"{m.group(1)}/{name[:-4] if name.endswith('.git') else name}"


def gh_json(*args, timeout=None):
    """gh's JSON; raises GateError naming why GitHub could not be asked."""
    if shutil.which(GH) is None:
        raise GateError(f"no {GH} on PATH")
    try:
        p = subprocess.run([GH, *args], capture_output=True, text=True, timeout=timeout or ASK_S, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise GateError(f"{GH} gave no answer in {timeout or ASK_S:g} s") from None
    if p.returncode != 0:
        first = (p.stderr.strip().splitlines() or [f"exit {p.returncode}"])[0][:200]
        raise GateError(f"{GH} {args[0]} {args[1]} failed: {first}")
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise GateError(f"{GH} {args[0]} {args[1]} printed no JSON") from None


def age_min(run):
    """Minutes since RUN started (a re-run starts afresh), else since it was created; 0 when
    GitHub gave no readable time."""
    try:
        started = datetime.datetime.fromisoformat(str(run.get("startedAt") or run["createdAt"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return 0.0
    if started.tzinfo is None:
        started = started.replace(tzinfo=datetime.timezone.utc)
    return max(0.0, (datetime.datetime.now(datetime.timezone.utc) - started).total_seconds() / 60)


def workflow_concurrency(lsha):
    """{workflow name: [concurrency blocks]} for the workflows in commit LSHA (the workflow's
    own and each job's), or None when they cannot be read (then every run counts as one a
    push cancels)."""
    try:
        import yaml
    except ImportError:
        return None
    names = git("ls-tree", "--name-only", "-z", f"{lsha}:.github/workflows", check=False)
    if names.returncode != 0:
        return None
    out = {}
    for f in [n for n in names.stdout.split("\0") if n.endswith((".yml", ".yaml"))]:
        try:
            wf = yaml.safe_load(git("show", f"{lsha}:.github/workflows/{f}", strip=False)) or {}
        except (GateError, yaml.YAMLError):
            return None
        blocks = [wf.get("concurrency")] + [j.get("concurrency") for j in (wf.get("jobs") or {}).values() if isinstance(j, dict)]
        out[str(wf.get("name") or f)] = [b for b in blocks if b is not None]
    return out


def cancels(run, workflows):
    """Whether a push to the branch cancels RUN: some concurrency block of its workflow sets
    cancel-in-progress true, or to an expression that holds for the run's event. Unknown
    workflows count as cancelled, so the push waits rather than guesses."""
    if workflows is None or run.get("workflowName") not in workflows:
        return True
    for block in workflows[run["workflowName"]]:
        c = block.get("cancel-in-progress", False) if isinstance(block, dict) else False
        if c is True:
            return True
        if isinstance(c, str):
            # One expression is read, whitespace aside: ci.yml's own. Any other may hold for
            # the run, so it counts as cancelling.
            if " ".join(c.split()) == PR_ONLY:
                if run.get("event") == "pull_request":
                    return True
                continue
            return True
    return False


def ci_verdict(slug, branch, rsha, lsha):
    """None when a push may go, else the refusal: a run on the remote head RSHA that the push
    of LSHA would cancel is still going, and none on RSHA is red. GateError when GitHub
    cannot be asked."""
    runs = gh_json(
        "run", "list", "-R", slug, "--branch", branch, "--limit", "30",
        "--json", "databaseId,status,conclusion,headSha,workflowName,event,createdAt,startedAt,url",
    )
    if not isinstance(runs, list):
        raise GateError(f"{GH} run list printed no list")
    mine = [r for r in runs if isinstance(r, dict) and r.get("headSha") == rsha]
    # Queued or running, and not stuck: a run that waits on an approval (waiting, requested,
    # pending) or has gone on past STALE_MIN would hold every push until someone acts.
    going = [r for r in mine if r.get("status") in ("queued", "in_progress") and age_min(r) < STALE_MIN]
    if going:
        workflows = workflow_concurrency(lsha)
        going = [r for r in going if cancels(r, workflows)]
    if not going:
        return None
    if any(r.get("conclusion") in RED for r in mine if r.get("status") == "completed"):
        return None
    for r in going:
        view = gh_json("run", "view", str(r.get("databaseId")), "-R", slug, "--json", "jobs")
        jobs = view.get("jobs") if isinstance(view, dict) else None
        if not isinstance(jobs, list):
            raise GateError(f"{GH} run view printed no jobs")
        if any(isinstance(j, dict) and j.get("conclusion") in RED for j in jobs):
            return None
    r = going[0]
    age = f", started {int(age_min(r))} min ago" if age_min(r) > 0 else ""
    return (
        f"CI run {r.get('workflowName', '?')} #{r.get('databaseId')} on {rsha[:12]} is still going{age} "
        f"({r.get('url', '')}), and a push now cancels it. Put every fix in one commit and push once that run "
        f"ends or turns red; check it with: {GH} run list -R {slug} --branch {branch}"
    )


def push_record(sd, slug, branch):
    return sd / "pushes" / (hashlib.sha256(f"{slug}\0{branch}".encode()).hexdigest()[:24] + ".json")


def offline_verdict(sd, slug, branch, rsha, why):
    """GitHub could not be asked: wait only while our own push of RSHA is younger than the
    window a CI run takes; past it, go with a warning."""
    rec = read_json(push_record(sd, slug, branch)) or {}
    since = (time.time() - float(rec.get("at", 0))) / 60
    if rec.get("sha") == rsha and since < WINDOW_MIN:
        until = time.strftime("%H:%M", time.localtime(float(rec["at"]) + WINDOW_MIN * 60))
        event(logging.WARNING, "fleet.ci_gate.push_held", "push held: GitHub unreachable inside the CI window", branch=branch, why=why)
        return (
            f"cannot ask GitHub whether CI still runs on {rsha[:12]} ({why}), and this machine pushed it "
            f"{int(since)} min ago, inside the {WINDOW_MIN:g} min a CI run takes here; push after {until}, "
            "or as soon as gh answers again"
        )
    print(
        f"ci-gate: warning: cannot ask GitHub whether CI runs on {branch} ({why}); "
        "the push goes on the stamp alone",
        file=sys.stderr,
    )
    event(logging.WARNING, "fleet.ci_gate.push_unchecked", "push let through: GitHub unreachable", branch=branch, why=why)
    return None


def drops_manifest(top, remote, lsha):
    """Whether LSHA lacks the manifest its merge base with REMOTE's main or master carries
    (origin's, for a push to a URL or a remote without them), as the hook's bash reads it."""
    for b in (f"{remote}/main", f"{remote}/master", "origin/main", "origin/master"):
        mb = git("merge-base", lsha, f"refs/remotes/{b}", cwd=top, check=False)
        if mb.returncode == 0 and git("cat-file", "-e", f"{mb.stdout.strip()}:{MANIFEST}", cwd=top, check=False).returncode == 0:
            return True
    return False


def refuse(branch, why):
    event(logging.WARNING, "fleet.ci_gate.push_refused", "push refused", branch=branch, why=why)
    raise Refused(f'refused: push to "{branch}": {why}')


def cmd_hook(args):
    remote = args[0] if args else ""
    url = args[1] if len(args) > 1 else ""
    top = Path.cwd()  # git runs the hook in the worktree's top, or a bare repo's folder
    sd = state_dir(top)
    raw = git("config", "--get", f"remote.{remote}.pushurl", cwd=top, check=False).stdout.strip()
    raw = raw or git("config", "--get", f"remote.{remote}.url", cwd=top, check=False).stdout.strip() or remote
    slug = gh_slug(raw) or gh_slug(url)
    updates = []
    for _lref, lsha, rref, rsha in parse_refs(sys.stdin.buffer.read()):
        if not rref.startswith("refs/heads/") or lsha == ZERO:
            continue  # a tag or a deletion: no CI tree
        updates.append((rref.removeprefix("refs/heads/"), lsha, rsha))
    want = os.environ.get("CI_GATE_GATED")
    if want and not any(lsha == want for _b, lsha, _r in updates):
        raise GateError(f"refused: the hook found {want[:12]} gated, but its refs did not read the same here")
    gated = []
    for branch, lsha, rsha in updates:
        if git("cat-file", "-e", f"{lsha}:{MANIFEST}", cwd=top, check=False).returncode != 0:
            if drops_manifest(top, remote, lsha):
                refuse(branch, f"{lsha[:12]} drops {MANIFEST}, which its base carries; while CI runs the gate's parity step it fails there. Restore {MANIFEST} (retiring the gate is a person's push, hook and all)")
            continue  # this commit has no CI gate
        tree = git("rev-parse", f"{lsha}^{{tree}}", cwd=top)
        rec = read_json(sd / "trees" / f"{tree}.json")
        if not rec:
            refuse(branch, f"make pre-push has not run on the tree of {lsha[:12]}, so it may fail in CI. Run: make pre-push")
        if not rec.get("passed"):
            bad = [r for r in rec.get("results", []) if r.get("status") == "failed"]
            if bad:
                lines = "; ".join(f"{r['id']} ({r['class']}), rerun with: {r['rerun']}" for r in bad)
                refuse(branch, f"make pre-push failed on the tree of {lsha[:12]}: {lines}. Fix it, then run: make pre-push")
            refuse(branch, f"make pre-push did not stamp the tree of {lsha[:12]} (the worktree changed while it ran). Run: make pre-push")
        gated.append((branch, lsha, rsha))
    for branch, lsha, rsha in gated:
        if not slug or rsha == ZERO:
            continue  # not on GitHub, or a new branch: no run to cancel
        try:
            why = ci_verdict(slug, branch, rsha, lsha)
        except GateError as e:
            why = offline_verdict(sd, slug, branch, rsha, str(e))
        if why:
            refuse(branch, why)
    for branch, lsha, _rsha in gated:
        if slug:
            write_atomic(push_record(sd, slug, branch), json.dumps({"sha": lsha, "at": time.time()}))
    return 0


# --- install, ensure, doctor ---


def stable_gate():
    """The gate a hook should call: FLEET_CI_GATE_PATH, else the installed fleet's (the main
    checkout `fleet install` linked), else this file. Never a worktree that may be removed."""
    if os.environ.get("FLEET_CI_GATE_PATH"):
        return Path(os.environ["FLEET_CI_GATE_PATH"]).resolve()
    fleet = Path(os.environ.get("FLEET_BIN", Path.home() / ".local/bin")) / "fleet"
    installed = fleet.resolve().parent / "ci_gate.py"
    return installed if fleet.exists() and installed.is_file() else GATE


# Each line of git's pre-push stdin as "LSHA RREF". git writes the local ref as typed, so it
# may hold spaces (HEAD@{1 hour ago}); the three fixed fields are read from the right.
# parse_refs() is its python twin; a differential test holds them to one answer.
BASH_REFS = """ci_gate_refs() {
  local -a f; local n
  while read -r -a f; do
    n=${#f[@]}; (( n >= 3 )) || continue  # a local ref of blanks is no field to read
    printf '%s %s\\n' "${f[n-3]}" "${f[n-2]}"
  done
}"""

# The block a repo's own pre-push (or its core.hooksPath folder's) carries at its top, as is:
# it finds the gate's wrapper through git (so a clone without it pushes as before), quotes
# it, stops the push when the gate refuses, and hands git's stdin on to the rest of the hook.
REPO_BLOCK = """# >>> fleet ci-gate (klepsydra#739): the CI gate runs first; keep this block as it is
ci_gate_w="$(git rev-parse --git-common-dir)/ci-gate/pre-push"
if [ -x "$ci_gate_w" ]; then
  ci_gate_refs=$(cat)
  if [ -n "$ci_gate_refs" ]; then
    printf '%s\\n' "$ci_gate_refs" | "$ci_gate_w" "$@" || exit 1
    exec 0<<CI_GATE_REFS
$ci_gate_refs
CI_GATE_REFS
  else
    exec 0</dev/null
  fi
fi
# <<< fleet ci-gate"""


def parse_refs(data):
    """git's pre-push stdin (bytes) as (lref, lsha, rref, rsha) rows. Lines end only at a newline,
    git's own delimiter (str.splitlines would also end one at U+2028, which a branch name may
    hold). GateError on a line that does not read, so an unknown shape refuses, never passes."""
    rows = []
    for raw in data.split(b"\n"):
        if not raw.strip():
            continue
        parts = raw.decode("utf-8", "surrogateescape").rsplit(" ", 3)
        if len(parts) != 4:
            raise GateError(f"refused: the push's ref line {raw[:200]!r} does not read as git's pre-push format")
        rows.append(tuple(parts))
    return rows


def hook_text(gate=None):
    gate = shlex.quote(str(gate or stable_gate()))
    return f"""#!/usr/bin/env bash
{MARK}: written by fleet ci-gate install.
# A branch push of a commit carrying {MANIFEST} passes the CI gate first; any other push never
# starts python, so a gate that is gone or broken holds only gated pushes.
gate={gate}
refs=$(cat; echo .); refs=${{refs%.}}
{BASH_REFS}
gated=""
while read -r lsha rref; do
  [[ $rref == refs/heads/* && ! $lsha =~ ^0+$ ]] || continue
  if git cat-file -e "$lsha:{MANIFEST}" 2>/dev/null; then gated=$lsha; break; fi
  # A commit that drops {MANIFEST} from a base carrying it fails CI's parity step: gated too.
  # The remote's main or master; origin's when the push names a URL or a remote without them.
  for b in "$1/main" "$1/master" origin/main origin/master; do
    mb=$(git merge-base "$lsha" "refs/remotes/$b" 2>/dev/null) && git cat-file -e "$mb:{MANIFEST}" 2>/dev/null && {{ gated=$lsha; break 2; }}
  done
done < <(ci_gate_refs <<<"$refs")
if [[ -n $gated ]]; then
  [[ -r $gate ]] || {{ echo "refused: the CI gate $gate is gone, and $gated is gated ({MANIFEST} in it or its base); run fleet ci-gate ensure" >&2; exit 1; }}
  # The commit bash found gated: python refuses unless it reads the same refs.
  printf '%s' "$refs" | CI_GATE_GATED=$gated python3 -I "$gate" hook "$@" || exit 1
fi
exit 0
"""


def is_ours(path):
    try:
        return MARK in Path(path).read_text(encoding="utf-8", errors="replace")[:400]
    except OSError:
        return False


def in_linked_worktree(path):
    p = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"],
                       cwd=Path(path).parent, capture_output=True, text=True)
    dirs = p.stdout.split()
    return p.returncode == 0 and len(dirs) == 2 and dirs[0] != dirs[1]


def wrapper_path(common):
    """The gate's own copy of the hook, which a repo's own pre-push (or its core.hooksPath
    folder's) runs first."""
    return common / "ci-gate" / "pre-push"


def write_hook(path, text):
    """Whether PATH had to be written: another text stood there, or none, or it could not run."""
    try:
        if path.read_text(encoding="utf-8") == text and os.access(path, os.X_OK):
            return False
    except OSError:
        pass
    write_atomic(path, text)
    path.chmod(0o755)
    return True


def install_one(top):
    """Put the hook in the repo's shared hooks folder; the problem when it would not run."""
    gate = stable_gate()
    if not os.environ.get("FLEET_CI_GATE_PATH") and in_linked_worktree(gate):
        return f"the gate {gate} sits in a git worktree, which goes away; install from the main checkout (fleet install), or name the gate in FLEET_CI_GATE_PATH"
    common = common_dir(top)
    text = hook_text()
    wrapper = wrapper_path(common)
    rewrapped = write_hook(wrapper, text)
    advice = f"open it with this block, right under its #! line, as it is:\n{REPO_BLOCK}"
    shared = git("config", "--file", str(common / "config"), "--get", "core.hooksPath", cwd=top, check=False).stdout.strip()
    glob_hp = git("config", "--global", "--get", "core.hooksPath", cwd=top, check=False).stdout.strip()
    for scope, hp in (("this repo's config", shared), ("the global git config", glob_hp)):
        if hp and not hp.rstrip("/").endswith("fleet-hooks"):
            where = ".husky/pre-push (husky's stubs in .husky/_ run it)" if hp.rstrip("/").endswith(".husky/_") else f"{hp}/pre-push"
            return f"{scope} sets core.hooksPath={hp}, so git runs hooks from there; {where}: {advice}"
    hooks = common / "hooks"
    target = hooks / "pre-push"
    if hooks.resolve().is_relative_to(top.resolve()) and not hooks.resolve().is_relative_to(common.resolve()):
        return f"{hooks} resolves inside the worktree (a tracked hooks folder), so the gate's hook would be a change to the repo"
    if (target.exists() or target.is_symlink()) and not is_ours(target):
        # Never moved aside: a hook that finds its job through its own name ($0, as husky's do) would stop working.
        return f"{target} is the repo's own hook: {advice}"
    if write_hook(target, text) or rewrapped:
        event(logging.INFO, "fleet.ci_gate.hook_installed", "ci gate hook installed", repo=str(top), gate=str(gate))
    return None


def repo_gated(top):
    """Whether any worktree's HEAD or the remote's main carries the manifest."""
    heads = [line[5:] for line in git("worktree", "list", "--porcelain", cwd=top, check=False).stdout.splitlines()
             if line.startswith("HEAD ")]
    for ref in [*heads, "refs/remotes/origin/main", "refs/remotes/origin/master"]:
        if git("cat-file", "-e", f"{ref}:{MANIFEST}", cwd=top, check=False).returncode == 0:
            return True
    return False


def repos_under(root):
    root = Path(root)
    out = [root] if (root / ".git").exists() else []
    if root.is_dir():
        out += sorted(d for d in root.iterdir() if d.is_dir() and (d / ".git").is_dir())
    return out


def cmd_install(args):
    if not args:
        raise GateError("usage: ci_gate.py install DIR...")
    rc = 0
    for d in args:
        try:
            why = install_one(toplevel(d))
        except (GateError, OSError) as e:
            why = str(e)
        if why:
            print(f"ci-gate: not installed in {d}: {why}", file=sys.stderr)
            rc = 1
        else:
            print(f"ci-gate: hook on in {toplevel(d)}")
    return rc


def cmd_ensure(args):
    root = args[0] if args else os.environ.get("FLEET_DIR", str(Path.home() / "ajsoftworks"))
    rc = 0
    for top in repos_under(root):
        try:
            why = install_one(top)
        except (GateError, OSError) as e:  # one repo's unwritable hooks folder stops no other
            why = str(e)
        # A repo with no gate yet is installed where it can be, and is no problem where it cannot.
        if why and repo_gated(top):
            print(f"ci-gate: {top}: {why}", file=sys.stderr)
            rc = 1
    return rc


def worktrees(top):
    out = git("worktree", "list", "--porcelain", cwd=top, check=False).stdout
    return [Path(line[9:]) for line in out.splitlines() if line.startswith("worktree ") and Path(line[9:]).is_dir()]


def opens_with_block(text):
    """Whether a hook runs the block before anything else: its first lines, under at most a
    #! line, are the block whole (after an exit, a stdin reader or an `if`, it may never run)."""
    body = text.split("\n", 1)[1] if text.startswith("#!") else text
    return (body + "\n").startswith(REPO_BLOCK + "\n")


def guarded_hooks(wt, fleet_hooks):
    """The hooks folder the review guard's wrapper runs after its own check, found as its
    RESOLVE (fleet/push-guard.sh) finds it: the worktree-scoped folder it replaced
    (.prev-wt), else the last core.hooksPath that is no fleet-hooks, else the shared hooks;
    a relative one from the worktree's top."""
    try:
        prev = (fleet_hooks / ".prev-wt").read_text(encoding="utf-8").split("\n", 1)[0]
    except OSError:
        prev = ""
    if not prev:
        paths = git("config", "--path", "--get-all", "core.hooksPath", cwd=wt, check=False).stdout.splitlines()
        prev = next((p for p in reversed(paths) if p and not p.endswith("/fleet-hooks")), "")
    if not prev:
        return common_dir(wt) / "hooks"
    return Path(prev) if prev.startswith("/") else Path(wt) / prev


def hooks_problem(wt):
    """Why a push from worktree WT would skip the gate, or None: judged by what git runs
    (the hook file, executable) and where the gate sits in it, never by text alone."""
    hooks = Path(git("rev-parse", "--path-format=absolute", "--git-path", "hooks", cwd=wt))
    if hooks.name == "fleet-hooks":  # the review guard (#596), which runs the repo's pre-push after its own
        hooks = guarded_hooks(wt, hooks)
    hook = hooks / "pre-push"
    try:
        text = hook.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return f"{hook} is missing"
    if not os.access(hook, os.X_OK):
        return f"{hook} is not executable, so git skips it"
    gate_file = hook
    if MARK not in text[:400]:
        # The repo's own hook passes when it opens with the block as it is. husky's hooks
        # folder (.husky/_) holds stubs that run .husky/pre-push, where the block goes.
        if hooks.name == "_" and hooks.parent.name == ".husky":
            hook = hooks.parent / "pre-push"
            try:
                text = hook.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
        wrapper = wrapper_path(common_dir(wt))
        if not opens_with_block(text):
            return f"{hook} neither is the gate's nor opens with its block (fleet ci-gate install names it)"
        if not os.access(wrapper, os.X_OK):
            return f"{wrapper}, which the block runs, is missing or not executable: run fleet ci-gate ensure"
        gate_file = wrapper
    text = gate_file.read_text(encoding="utf-8", errors="replace")
    try:
        gate = next((shlex.split(line[5:])[0] for line in text.splitlines() if line.startswith("gate=")), "")
    except (ValueError, IndexError):  # gate= with nothing, or an unclosed quote
        gate = ""
    if not gate or not Path(gate).is_file():
        return f"{gate_file} calls {gate or 'no gate'}, which is gone, so every push of a gated commit is refused: run fleet ci-gate ensure"
    # The gate's own files are judged whole: what install writes for that gate, and nothing else.
    if text != hook_text(gate):
        return f"{gate_file} is not what fleet ci-gate install writes: run fleet ci-gate ensure"
    return None


def cmd_doctor(args):
    root = args[0] if args else os.environ.get("FLEET_DIR", str(Path.home() / "ajsoftworks"))
    bad = []
    n = 0
    for top in repos_under(root):
        if not repo_gated(top):
            continue  # nothing there is gated yet
        for wt in worktrees(top):
            n += 1
            try:
                why = hooks_problem(wt)
            except (GateError, OSError, ValueError, IndexError) as e:  # a hand-mangled hook stops no other
                why = f"{type(e).__name__}: {e}"
            if why:
                bad.append(f"{wt}: {why}")
    for b in bad:
        print(b)
    print(f"ci-gate hook: {n - len(bad)} of {n} worktree(s) of gated repos push through it")
    return 1 if bad else 0


# --- stats: red runs per merged PR, cancelled share ---


def repo_slugs(root):
    out = []
    for top in repos_under(root):
        if not (top / ".github/workflows").is_dir():
            continue
        url = git("config", "--get", "remote.origin.url", cwd=top, check=False).stdout.strip()
        s = gh_slug(url)
        if s:
            out.append(s)
    return out


STATS_SLICE_DAYS = 3  # GitHub returns at most 1,000 runs per filtered listing: ask in slices
LIST_CAP = 1000


def cmd_stats(args):
    if not args or not args[0].isdigit() or int(args[0]) < 1:
        raise GateError("usage: ci_gate.py stats DAYS [OWNER/REPO...]")
    days = int(args[0])
    today = datetime.datetime.now(datetime.timezone.utc).date()
    start = today - datetime.timedelta(days=days)
    since = start.isoformat()
    slugs = args[1:] or repo_slugs(os.environ.get("FLEET_DIR", str(Path.home() / "ajsoftworks")))
    w = max([len(x) for x in slugs] + [4])
    print(f"CI since {since} ({days} days): pull request runs that finished (skipped and running ones left out)")
    print(f"{'repo':{w}} {'runs':>5} {'red':>5} {'cancelled':>10} {'merged PRs':>11} {'red/merged':>11}")
    for slug in slugs:
        try:
            runs, cut = [], False
            day = start
            while day <= today:
                end = min(day + datetime.timedelta(days=STATS_SLICE_DAYS - 1), today)
                part = gh_json("run", "list", "-R", slug, "--created", f"{day.isoformat()}..{end.isoformat()}",
                               "--event", "pull_request", "--limit", str(LIST_CAP), "--json", "conclusion,status",
                               timeout=120)
                cut = cut or len(part) >= LIST_CAP
                runs += part
                day = end + datetime.timedelta(days=1)
            prs = gh_json("pr", "list", "-R", slug, "--state", "merged", "--search", f"merged:>={since}",
                          "--limit", str(LIST_CAP), "--json", "number", timeout=120)
        except GateError as e:
            print(f"{slug:{w}} cannot read: {e}")
            continue
        done = [r for r in runs if r.get("status") == "completed" and r.get("conclusion") != "skipped"]
        red = sum(r.get("conclusion") in RED for r in done)
        cancelled = sum(r.get("conclusion") == "cancelled" for r in done)
        share = f"{100 * cancelled / len(done):.0f}%" if done else "n/a"
        per = f"{red / len(prs):.2f}" if prs else "n/a"
        mark = "  (truncated: a slice reached GitHub's 1,000-run cap)" if cut or len(prs) >= LIST_CAP else ""
        print(f"{slug:{w}} {len(done):>5} {red:>5} {share:>10} {len(prs):>11} {per:>11}{mark}")
    return 0


def cmd_changed(args):
    """`changed [BASE [HEAD]]`: one list producer for the gate and CI (renames as both names, no
    quoting), so a change-scoped CI step and its gate check choose from the same files."""
    if len(args) > 2:
        print("usage: ci_gate.py changed [BASE [HEAD]]", file=sys.stderr)
        return 2
    top = toplevel(".")
    base = args[0] if args else resolve_base(top, load_manifest(top)["base"])
    tree = args[1] if len(args) > 1 else "HEAD" if args else worktree_tree(top)
    sys.stdout.write("".join(f + "\n" for f in changed_files(top, base, tree)))
    return 0


def main(argv):
    cmds = {"run": cmd_run, "hook": cmd_hook, "parity": None, "status": cmd_status, "install": cmd_install,
            "ensure": cmd_ensure, "doctor": cmd_doctor, "stats": cmd_stats, "changed": cmd_changed}
    if not argv or argv[0] not in cmds:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    try:
        if argv[0] == "parity":
            top = toplevel(argv[1] if len(argv) > 1 else ".")
            problems = parity_problems(top)
            for p in problems:
                print(p)
            if not problems:
                print(f"{MANIFEST} covers every CI step")
            return 1 if problems else 0
        return cmds[argv[0]](argv[1:])
    except GateError as e:
        print(e, file=sys.stderr)
        if argv[0] == "hook" and not isinstance(e, Refused):
            event(logging.WARNING, "fleet.ci_gate.push_refused", "push refused", why=str(e))
        return 1
    except Exception:
        with contextlib.suppress(Exception):
            start_log()  # its hook logs what goes on from here, with the traceback
        raise


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
