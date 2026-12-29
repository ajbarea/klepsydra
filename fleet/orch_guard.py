"""orch_guard.py: what the orchestrator's subagents may not do (klepsydra#781).

hooks/klepsydra-orchestrator.sh runs it on a PreToolUse event of the orchestrator's own
session, never on a worker's. A subagent of his reviews, or looks something up; code is
written by a worker or a free engine, which count toward the worker cap and show in Streams.

  a subagent's Edit or Write   refused in a repo, but for one in scratch, a review worktree
                               or the briefing folder, where reports go
  a subagent's git commit      refused, but in a repo of its own in scratch or a review worktree;
                               so is what else puts commits on a branch (MOVES)
  a subagent's git push        refused, but from a repo of its own in scratch to another there
  his Agent call               refused when it starts a subagent that writes code; any other but a
                               review is refused while `fleet route` names a free engine with room,
                               unless the prompt holds a line "Not free: WHY"

A review worktree is a linked worktree with no branch checked out (git worktree add --detach):
a reviewer breaks code there to see a test fail, and no branch moves.

It is a guard against habit, not against evasion: a script that commits, or a folder named only
at run time, goes through. Reads the event on stdin; prints the refusal, or nothing. Any error is
one line in the fleet log and no refusal: it must never stop the orchestrator.
"""

import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path += [str(HERE), str(HERE / "guard")]  # -I leaves them out; last, as this folder has a trace.py too

WRITES = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
# Agents that are a tool or a skill's own part, not a helper he chose: web-fetch stands in for
# WebFetch, and a plugin's agent (techne:seele-seat) runs only as its skill says.
OWN_PART = {"web-fetch", "statusline-setup"}
# A review as his calls name one: "Fresh review round 2", "Elenchus reader r3", "Last check of ...".
REVIEW = re.compile(
    r"\b(re-?)?review|\bverif|\belenchus\b|\breader\b|\bround \d|\bre-?read\b|\bfact-?check|\baudit\b|\bpass on\b"
    r"|\b(last|final|second|third|fresh|independent|adversarial|blind)\b.{0,20}\b(check|look|read|pass)\b"
    r"|\bcheck\b.*\b(commits?|fix(es)?|diff|delta|edits?|PR)\b",
    re.I,
)
# One that writes code: how its title or its prompt opens, or what the prompt says of its part.
VERB = (
    r"\A\W*(fix|implement|build|add|refactor|port|rebase|migrate|patch|redesign|split|harden|finish|address|resolve"
    r"|speed up|rewrite|rename|remove|repair|upgrade|bump|wire|merge)\b"
)
CODE = re.compile(VERB, re.I)
AUTHOR = re.compile(VERB + r"|\A\W*you (build|write (code|one pull request))\b|\byou are the (sole |only )?author\b|\bup to an open (pull request|PR)\b", re.I)
REVIEWER = re.compile(r"\A.{0,80}\b(review(er)?|verify pass|auditor)\b", re.I | re.S)  # how a review's prompt opens
READ_ONLY = re.compile(r"\bread[- ]only\b", re.I)
NOT_FREE = re.compile(r"^[ \t>*-]*not free:[ \t]*(\S.*)$", re.I | re.M)
NETWORK = re.compile(r"^(?!file:)[^/]+:")  # a URL, or HOST:PATH as git reads it: a colon before any slash

# What puts commits on a branch, and the flags with which it does not.
MOVES = {"commit", "merge", "rebase", "cherry-pick", "revert", "am", "pull"}
HARMLESS = {"--abort", "--quit", "--ff-only", "--dry-run", "--help", "-h"}
PUSH_VALUES = {"-o", "--push-option", "--receive-pack", "--exec"}  # each takes the next word

STATE = os.environ.get("FLEET_STATE") or os.path.expanduser("~/.local/state/fleet-orchestrator")
WORKER = f"`fleet brief NAME FILE`, then `{HERE}/launch.sh NAME {STATE}/task-NAME.src`"
REVIEW_TREE = "git -C REPO worktree add --detach SCRATCH/rev-NAME origin/BRANCH"


def event(level, name, message, /, **fields):
    """One line in the fleet's log, which flog rotates. A log that cannot be written stops nothing."""
    try:
        import applog
        from fleet_version import fleet_version

        applog.setup("fleet", fleet_version(), file=os.environ.get("FLEET_LOG") or f"{STATE}/log/fleet.log", stderr=False, max_bytes=1 << 40)
        applog.event(logging.getLogger("fleet::orch-guard"), level, name, message, **fields)
    except Exception as e:
        print(f"orch_guard: not in the fleet log ({name}): {type(e).__name__}: {e}", file=sys.stderr)


def scratch_roots(call):
    named = os.environ.get("FLEET_ORCH_SCRATCH")  # the tests' own, whose repos stand in /tmp too
    roots = named.split(":") if named else ["/tmp", "/var/tmp", "/dev/shm", os.environ.get("TMPDIR"), call.get("scratchpad_dir")]
    return [os.path.realpath(r) for r in roots if isinstance(r, str) and r.startswith("/")]


def within(path, roots):
    return any(path == r or path.startswith(r + "/") for r in roots)


def repo_of(path):
    """(git folder, common git folder) of the repo PATH stands in, or would once made; None for none.
    Read from the files git keeps, so it costs no process."""
    d = os.path.realpath(path)
    while True:
        dot = os.path.join(d, ".git")
        if os.path.isdir(dot):
            return dot, dot
        if os.path.isfile(dot):
            text = Path(dot).read_text(encoding="utf-8", errors="replace")
            git = os.path.realpath(os.path.join(d, text.removeprefix("gitdir:").strip()))
            try:
                common = Path(git, "commondir").read_text(encoding="utf-8").strip()
            except OSError:  # a submodule: a repo of its own
                return git, git
            return git, os.path.realpath(os.path.join(git, common))
        if os.path.isfile(os.path.join(d, "HEAD")) and os.path.isdir(os.path.join(d, "objects")):  # a bare repo
            return d, d
        if d == "/":
            return None
        d = os.path.dirname(d)


def review_tree(repo):
    """Whether REPO is a linked worktree with no branch: not checked out, nor held by a rebase."""
    git, common = repo
    if git == common:
        return False
    for x in ("rebase-merge", "rebase-apply"):
        if os.path.exists(f"{git}/{x}"):
            try:
                if Path(git, x, "head-name").read_text(encoding="utf-8").strip() != "detached HEAD":
                    return False
            except OSError:  # a stopped git am names none, and leaves HEAD on its branch
                continue
    return not Path(git, "HEAD").read_text(encoding="utf-8").startswith("ref:")


def briefing():
    """The briefing folder, a repo of reports and notes: FLEET_BRIEFING, else where fleet/lib.sh looks by default."""
    named = os.environ.get("FLEET_BRIEFING")
    return [os.path.realpath(d) for d in ([named] if named else ["/mnt/c/Users/ajbar/fleet-briefing", os.path.expanduser("~/fleet-briefing")])]


def may_write(path, roots):
    path = os.path.realpath(path)
    if within(path, roots + briefing()):
        return True
    repo = repo_of(os.path.dirname(path))
    return repo is None or review_tree(repo)  # in no repo: a report, a note, a skill's answer


def leaves_scratch(folder, args, roots):
    """Whether a push of ARGS from FOLDER may reach a repo outside scratch: where the remote or URL
    it names leads, or with none named, any remote's."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def remote(*words):
        got = subprocess.run(["git", "-C", folder, "remote", *words], capture_output=True, text=True, timeout=3, env=env)
        return got.stdout.split("\n")[:-1]

    named = next((a for n, a in enumerate(args) if not a.startswith("-") and (n == 0 or args[n - 1] not in PUSH_VALUES)), None)
    remotes = remote()
    if named is None or named in remotes:
        urls = [u for r in ([named] if named else remotes) for u in remote("get-url", "--push", "--all", r)]
    else:
        urls = [named]
    return any(NETWORK.match(u) or not within(os.path.realpath(os.path.join(folder, u.removeprefix("file://"))), roots) for u in urls)


def refused(sub, folder, args, roots):
    """Whether git SUB (push, or one of MOVES) in FOLDER is refused. In no repo git itself fails."""
    repo = repo_of(folder)
    if repo is None:
        return False
    own = within(repo[1], roots)
    if sub == "push":
        return not own or leaves_scratch(folder, args, roots)
    return not own and not review_tree(repo)


def git_writes(command, cwd, home, depth=0):
    """Each git push and each of MOVES that COMMAND runs, as (subcommand, its arguments, the folders it may run in)."""
    import fleet_guard as fg
    import shellpath as sp

    segs, whole = sp.lex(command)
    if not whole:
        return
    walk = sp.walk(segs, [cwd], home)
    for s in segs:
        pi = sp.program_index(s.words)
        folders, env = walk.where[id(s)], walk.env_at.get(id(s), walk.env)
        if depth < 3:
            for code in fg.shell_code(s.words, pi):
                for folder in folders:
                    yield from git_writes(code, folder, home, depth + 1)
        i = sp.effective_index(s.words, pi)
        if i >= len(s.words) or sp.base(s.words[i]) != "git":
            continue
        rest = s.words[i + 1 :]
        k = fg.git_split(rest)
        if k is None or k >= len(rest) or rest[k] not in MOVES | {"push"}:
            continue
        for n, w in enumerate(rest[:k]):
            if w == "-C" and n + 1 < k:
                folders = sp.resolve(rest[n + 1], folders, home, env)
        yield rest[k], rest[k + 1 :], folders


def git_refusal(command, cwd, roots):
    """(subcommand, folder) of the first git call COMMAND may not run, or None."""
    for sub, args, folders in git_writes(command, cwd, os.path.expanduser("~")):
        if HARMLESS & set(args) or (sub == "push" and "-n" in args):  # (commit -n skips the hooks)
            continue
        # After `test -d X && cd X; git commit` the reader gives both folders, the last the one where every
        # cd worked: the one meant. One the command alone does not tell ($1, $(...)) is no evidence.
        folder = folders[-1] if folders else ""
        # Nor is one that is not there: the reader made it up from a cd it could not follow.
        if not os.path.isdir(folder):
            continue
        if refused(sub, folder, args, roots):
            return sub, folder
    return None


def route(kind):
    """`fleet route KIND`'s answer; {} when it cannot be read."""
    cmd = os.environ.get("FLEET_ROUTE")
    argv = [cmd] if cmd else ["bash", str(HERE / "route.sh")]
    try:
        got = subprocess.run([*argv, kind, "--json"], capture_output=True, text=True, timeout=5)
        out = json.loads(got.stdout)
        return out if isinstance(out, dict) else {}
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        event(logging.WARNING, "fleet.orch_guard.no_rooms", "the rooms could not be read", kind=kind, error=str(e))
        return {}


def rooms(answer):
    return f"Rooms now: {answer.get('rooms') or 'unknown'}."


def to_worker(answer):
    first = "an agy worker in a worktree of its own (as the state folder's briefs-free/start-*.sh), else " if answer.get("pick") == "agy" else ""
    return f"Code goes to {first}a worker of the fleet: {WORKER}. {rooms(answer)}"


def judge_agent(call, given):
    """(rule, reason) when the orchestrator's Agent call may not start, else None."""
    kind, title, prompt = (str(given.get(k) or "") for k in ("subagent_type", "description", "prompt"))
    read_only = READ_ONLY.search(title)
    writes = not read_only and (CODE.match(title) or (AUTHOR.search(prompt) and not REVIEW.search(title)))
    # ("Fix the round 6 findings" is no review.)
    if kind in OWN_PART or ":" in kind or (not writes and (REVIEW.search(title) or REVIEWER.search(prompt))):
        return None
    if writes or given.get("isolation"):
        return "code", (
            f'"{title}" starts a subagent that writes code, which the orchestrator\'s may not. {to_worker(route("code"))} '
            'If it only reads, put "read only" in its description and give it no isolation; start a review\'s with "Review".'
        )
    why = NOT_FREE.search(prompt)
    if why:
        event(logging.INFO, "fleet.orch_guard.not_free", "a subagent started for a stated reason", title=title, reason=why[1].strip())
        return None
    answer = route("research")
    if answer.get("free") is not True:
        return None
    engine = str(answer["pick"])
    return "free-engine", (
        f'"{title}" would spend Claude usage while {engine} has room, and free engines go first. Write the task to a file and run '
        f"`fleet delegate --engine {engine.lower()} --kind research TASK-FILE` (or --kind draft). {rooms(answer)} "
        f'If {engine} cannot do it, add a line "Not free: WHY" to the prompt. A review starts its description with "Review".'
    )


def judge(call):
    """(rule, reason, what it was about) when CALL is refused, else None."""
    tool, given = call.get("tool_name"), call.get("tool_input")
    if not isinstance(given, dict):
        raise ValueError("the event's tool_input is no object")
    if tool == "Agent":
        got = judge_agent(call, given)
        return got and (*got, str(given.get("description")))
    # Any other tool: the hook asks only about a subagent's call (agent_id), never his own.
    roots, cwd = scratch_roots(call), call.get("cwd") or "/"
    if tool in WRITES:
        path = given.get("notebook_path" if tool == "NotebookEdit" else "file_path")
        if not isinstance(path, str) or not path:
            raise ValueError("the event names no file")
        if ":" in str(call.get("agent_type")):  # a plugin's agent: its answer goes where its skill says
            return None
        path = os.path.join(cwd, os.path.expanduser(path))
        if may_write(path, roots):
            return None
        rule, what, about = "write", f"this {tool} of {path}", path
    elif tool == "Bash":
        got = git_refusal(str(given.get("command") or ""), cwd, roots)
        if got is None:
            return None
        rule, what, about = got[0], f"git {got[0]} in {got[1]}", got[1]
    else:
        return None
    return (
        rule,
        (
            f"{what} is refused: a subagent of the orchestrator reviews or looks up, and writes no code (klepsydra#781). "
            f"To break code for a review, use a worktree of your own with no branch: {REVIEW_TREE}. "
            f"Otherwise stop here and report what should change. {to_worker(route('code'))}"
        ),
        about,
    )


def main():
    call = {}
    try:
        call = json.load(sys.stdin)
        got = judge(call)
    except Exception as e:
        tool = call.get("tool_name") if isinstance(call, dict) else None
        event(logging.WARNING, "fleet.orch_guard.unread", "a call went through unchecked", tool=tool, error=f"{type(e).__name__}: {e}")
        return
    if got is None:
        return
    rule, reason, about = got
    who = {k: call.get(k) for k in ("session_id", "agent_id", "tool_use_id")}
    event(logging.WARNING, "fleet.orch_guard.refused", "refused a call of the orchestrator's", rule=rule, tool=call["tool_name"], about=about, **who)
    out = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": out}))


if __name__ == "__main__":
    main()
