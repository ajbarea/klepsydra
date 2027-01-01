"""An event that finds the fleet lock busy is kept, then put on its card (#1275).

Fires the real hook (hooks/klepsydra-fleet.sh) in a folder of its own while this
process holds the fleet lock, and compares each card with the one the same event
leaves when the lock is free.

Run:     python3 -I hooks/test_kept.py [CASE...]
Mutants: python3 -I hooks/test_kept.py --mutate
"""

import concurrent.futures
import contextlib
import fcntl
import json
import os
import pathlib
import re
import select
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "fleet" / "tests"))
import isolate  # noqa: E402

HOOK = ROOT / "hooks" / "klepsydra-fleet.sh"
BOOT = "0b6e1c5a-1111-4222-8333-444455556666"
A, B, C = (f"{n}1111111-2222-4333-8444-555555555555" for n in "123")
T = 1_800_000_000
SECRET = "SECRET-of-a-tool"


class Broken(Exception):
    """A case did not hold."""


def same(what, got, want):
    if got != want:
        raise Broken(f"{what}: got {got!r}, want {want!r}")


class World:
    """One machine as the hook sees it: a data folder, a state folder and a /proc."""

    def __init__(self, hook, fleet=True):
        self.tmp = tempfile.TemporaryDirectory(prefix="kept-")
        # Every process started here inherits the pipe's end, and the hook's own do too: when it closes, all have ended.
        self.over, end = os.pipe()
        self.alive = fcntl.fcntl(end, fcntl.F_DUPFD_CLOEXEC, 200)  # past the numbers the hook opens itself
        os.close(end)
        self.work = pathlib.Path(self.tmp.name)
        self.hook = hook
        self.dir = self.work / "dev.ajsoftworks.klepsydra"
        (self.dir / "fleet").mkdir(parents=True)
        self.cwd = self.work / "project"
        self.cwd.mkdir()
        (self.work / "state").mkdir(mode=0o700)
        (self.work / "boot").write_text(BOOT + "\n")
        (self.work / "host").write_text("testhost\n")
        self.run = self.work / "state" / f"run-testhost-{BOOT}"
        self.run.mkdir(mode=0o700)
        self.kept = self.run / "kept"
        self.lib = ROOT / "fleet" / "lib.sh" if fleet else self.work / "none"
        self.proc(1, 0, "systemd")
        for pid in (100, 200, 300):
            self.proc(pid, 1, "claude")
            self.proc(pid + 1, pid, "bash")
        self.pid = {A: 100, B: 200, C: 300}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        os.close(self.alive)
        select.select([self.over], [], [], 30)  # a log line may still be on its way, and would make its folder again
        os.close(self.over)
        self.tmp.cleanup()

    def proc(self, pid, parent, comm):
        d = self.work / "proc" / str(pid)
        d.mkdir(parents=True, exist_ok=True)
        (d / "stat").write_text(f"{pid} ({comm}) S {parent} 1 1 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 {pid * 10} 1000 100\n")
        (d / "comm").write_text(comm + "\n")
        (d / "cmdline").write_bytes(comm.encode() + b"\0")

    def gone(self, sid):
        """The session's process has ended."""
        (self.work / "proc" / str(self.pid[sid]) / "stat").unlink()

    def env(self, now, wait=1, **extra):
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.work),
            "TMPDIR": str(self.work),
            "KLEPSYDRA_DIR": str(self.dir),
            "KLEPSYDRA_STATE": str(self.work / "state"),
            "KLEPSYDRA_PROC": str(self.work / "proc"),
            "KLEPSYDRA_CAST": str(ROOT / "src" / "fleet" / "themes" / "kourai.json"),
            "KLEPSYDRA_BOOT_ID": str(self.work / "boot"),
            "KLEPSYDRA_HOSTNAME": str(self.work / "host"),
            "KLEPSYDRA_ASK_WATCH": "0",
            "KLEPSYDRA_FLEET_LIB": str(self.lib),
            "FLEET_STATE": str(self.work / "fleet-state"),
            "FLEET_LOG": str(self.work / "fleet-state" / "fleet.log"),
        }
        if wait:
            env["KLEPSYDRA_LOCK_WAIT_S"] = str(wait)
        if now is not None:
            env["KLEPSYDRA_NOW"] = str(now)
        return env | extra

    def changed(self, old, new):
        """The hook with one text changed, as a file of this world's."""
        source = pathlib.Path(self.hook).read_text()
        same(f"{old!r} is in the hook once", source.count(old), 1)
        copy = self.work / f"{uuid.uuid4()}.sh"
        copy.write_text(source.replace(old, new))
        return copy

    def start(self, event, now, sid=A, wait=1, extra_env=None, hook=None, transcript=None, **fields):
        """The hook on EVENT, running; its input is written."""
        if transcript:
            path = self.work / "transcript.jsonl"
            path.write_text("".join(json.dumps(line, separators=(",", ":")) + "\n" for line in transcript))
            fields["transcript_path"] = str(path)
        payload = {"session_id": sid, "hook_event_name": event, "cwd": str(self.cwd), "transcript_path": "", **fields}
        env = self.env(now, wait, KLEPSYDRA_PID=str(self.pid[sid] + 1), **(extra_env or {}))
        p = subprocess.Popen(["bash", str(hook or self.hook)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, pass_fds=(self.alive,))
        p.stdin.write(json.dumps(payload).encode())
        p.stdin.close()
        return p

    def fire(self, event, now, sid=A, **kw):
        p = self.start(event, now, sid, **kw)
        out = p.stdout.read()
        same(f"{event} says and returns nothing", (p.wait(timeout=60), out), (0, b""))

    def look(self, now, wait=1, hook=None):
        """The resume pass."""
        subprocess.run(["bash", str(hook or self.hook), "mark-gone"], env=self.env(now, wait), pass_fds=(self.alive,), check=True, timeout=60, capture_output=True)

    @contextlib.contextmanager
    def busy(self):
        with (self.run / f"klepsydra-fleet-{os.getuid()}.lock").open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def waiting(self, count=1):
        """The kept files, once COUNT of them are whole."""
        for _ in range(400):
            files = self.files()
            if len(files) >= count and all(f.read_bytes().endswith(b"klepsydra-kept-1\0") for f in files):
                return files
            time.sleep(0.02)
        raise Broken(f"{len(self.files())} events kept, want {count}")

    def files(self):
        return sorted(self.kept.glob("[!.]*")) if self.kept.is_dir() else []

    @contextlib.contextmanager
    def aside(self, count=1):
        """The kept files out of sight, as when their hooks write them only after a newer event has the lock."""
        moved = [(f, self.work / f.name) for f in self.waiting(count)]
        for f, away in moved:
            f.rename(away)
        yield
        for f, away in moved:
            away.rename(f)

    @contextlib.contextmanager
    def passed(self, event, now, sid=A, **fields):
        """EVENT, of time NOW, which what happens meanwhile passes; then the next look puts it on its card."""
        with self.busy():
            self.fire(event, now, sid, **fields)
        with self.aside():
            yield
        self.look(T + 90)

    def registry(self, then=""):
        """A fleet registry that notes what it hears, then does THEN; returns how to read it."""
        fleet = self.work / "fleet-state"
        fleet.mkdir(exist_ok=True)
        (fleet / "panes.tsv").write_text("%1\tx\n")
        (fleet / "registry-event.sh").write_text(f'echo "$1 $2" >>"$FLEET_STATE/heard"\n{then}\n')
        heard = fleet / "heard"
        return lambda: heard.read_text().splitlines() if heard.exists() else []

    def card(self, sid=A):
        f = self.dir / "fleet" / f"{sid}.json"
        return json.loads(f.read_text()) if f.exists() else None

    def said(self, count=0):
        """What the fleet log holds, by event, once it has COUNT lines: no hook waits for its line."""
        log = self.work / "fleet-state" / "fleet.log"
        lines = []
        for _ in range(100):
            lines = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
            if len(lines) >= count:
                break
            time.sleep(0.1)
        return [(line.get("event"), line.get("attributes", line)) for line in lines]

    def day(self, sid=A):
        lines = [json.loads(x) for f in sorted((self.dir / "history").glob("hook-*")) for x in f.read_text().splitlines()]
        return [(x["t"], x["s"]) for x in lines if x["k"] == "state" and x["sid"] == sid]


def begun(w, sid=A, at=T):
    w.fire("SessionStart", at, sid, source="startup")
    w.fire("UserPromptSubmit", at + 10, sid, prompt="do the work")


STOP = {"last_assistant_message": "All done."}
BASH = {"tool_name": "Bash", "tool_input": {"command": f"echo {SECRET}"}, "tool_response": {"stdout": SECRET, "interrupted": False}}
CHARS = int(re.search(r"^PROMPT_CHARS=(\d+)$", HOOK.read_text(), re.M)[1])  # as many letters as a card's file holds of a prompt
LONG = "a word " * (CHARS // 5)  # past them
OVER = f"<task-notification><task-id>b1</task-id><summary>{SECRET}</summary></task-notification>"
SHELL = BASH | {"tool_input": {"command": "sleep 9", "run_in_background": True}, "tool_response": {"backgroundTaskId": "b1"}}
AT = "2027-01-15T08:00:50Z"  # within T + 60
CLAUDE_LINE = {"type": "assistant", "timestamp": AT, "message": {"content": [{"type": "text", "text": "I look at it."}, {"type": "tool_use", "input": {"command": SECRET}}]}}
AGY_LINE = {"type": "PLANNER_RESPONSE", "content": "I look at it.", "tool_calls": [{"args": {"CommandLine": SECRET}}]}
REMOTE_LINE = {"type": "system", "subtype": "bridge_status", "url": "https://claude.ai/code/session_abc", "timestamp": AT, "note": SECRET}
# Every event main takes, after what it needs before it: (before, event, its fields).
EVENTS = {
    "start": ([], "SessionStart", {"source": "startup"}),
    "resume": ([("SessionEnd", {"reason": "other"})], "SessionStart", {"source": "resume"}),
    "prompt": ([], "UserPromptSubmit", {"prompt": "one\ntwo, 'three' \"four\" \\ five é"}),
    "ask": ([], "PermissionRequest", BASH),
    "question": ([], "PreToolUse", {"tool_name": "AskUserQuestion", "tool_input": {"questions": [SECRET]}}),
    "idle": ([], "Notification", {"notification_type": "idle_prompt"}),
    "tool": ([("PermissionRequest", BASH)], "PostToolUse", BASH),
    "shell": ([], "PostToolUse", BASH | {"tool_input": {"command": "sleep 9", "run_in_background": True}, "tool_response": {"backgroundTaskId": "b1", "stdout": SECRET}}),
    "watcher": ([], "PostToolUse", BASH | {"tool_input": {"command": "bash /x/watch-panes.sh %3 %4", "run_in_background": True}, "tool_response": {"backgroundTaskId": "b2"}}),
    "agent": ([], "PostToolUse", {"tool_name": "Agent", "tool_input": {"prompt": SECRET}, "tool_response": {"isAsync": True, "agentId": "a1", "outputFile": SECRET}}),
    "task stop": ([("SubagentStart", {"agent_id": "a1"})], "PostToolUse", {"tool_name": "TaskStop", "tool_input": {"task_id": "a1"}, "tool_response": {"task_id": "a1"}}),
    "failed tool": ([("PermissionRequest", BASH)], "PostToolUseFailure", {**BASH, "error": SECRET}),
    "subagent": ([], "SubagentStart", {"agent_id": "a1", "agent_type": "Explore"}),
    "subagent's end": ([("SubagentStart", {"agent_id": "a1"})], "SubagentStop", {"agent_id": "a1"}),
    "stop": ([], "Stop", STOP),
    "stop with work out": ([], "Stop", STOP | {"background_tasks": [{"id": "b1", "type": "shell", "status": "running", "command": SECRET, "description": SECRET},
                                                                     {"id": "b2", "type": "shell", "status": "running", "command": "watch-panes.sh %7"},
                                                                     {"id": "a9", "type": "subagent", "status": "completed"}]}),
    "failed stop": ([], "StopFailure", {"error": "rate_limit", "error_details": "429", "last_assistant_message": ""}),
    "end": ([], "SessionEnd", {"reason": "prompt_input_exit"}),
    "a watcher's name in a command": ([], "PostToolUse", SHELL | {"tool_input": {"command": f"TOKEN={SECRET} grep x watch-panes.sh", "run_in_background": True}}),
    "its name in a task": ([], "Stop", STOP | {"background_tasks": [{"id": "b1", "type": "shell", "status": "running", "command": f"{SECRET}; cat watch-panes.sh"}]}),
    "narration": ([], "PostToolUse", BASH | {"transcript": [CLAUDE_LINE, REMOTE_LINE]}),
    "agy's narration": ([], "PostToolUse", BASH | {"engine": "agy", "transcript": [AGY_LINE]}),
    "long narration": ([], "PostToolUse", BASH | {"last_assistant_message": "é" * 8000 + SECRET}),
    "a subagent's tool": ([], "PostToolUse", BASH | {"agent_id": "a1", "last_assistant_message": SECRET, "transcript": [CLAUDE_LINE]}),
    "a prompt's narration": ([], "UserPromptSubmit", {"prompt": "go", "transcript": [CLAUDE_LINE, REMOTE_LINE]}),
    "long prompt": ([], "UserPromptSubmit", {"prompt": LONG + SECRET}),
    "long prompt in lines": ([], "UserPromptSubmit", {"prompt": LONG + "\n" + SECRET}),
    "long heading": ([], "UserPromptSubmit", {"prompt": "\n ## Task: " + "é" * (CHARS - 5) + "x" * 40 + SECRET + "\r\n \r\n" + SECRET}),
    "long heading, no gap": ([], "UserPromptSubmit", {"prompt": "# " + "y" * (CHARS + 100) + SECRET + "\n  " + SECRET}),
    "heading as long as the cut": ([], "UserPromptSubmit", {"prompt": "# " + "y" * (CHARS - 2) + "\nmore " + SECRET}),
    "heading, then a long text": ([], "UserPromptSubmit", {"prompt": "# Fix it\n\n" + LONG + SECRET}),
    "heading cut at a space": ([], "UserPromptSubmit", {"prompt": "# " + "y" * (CHARS - 1) + " " + "z" * 40 + SECRET}),
    "long heading, a lone CR": ([], "UserPromptSubmit", {"prompt": "# " + "y" * (CHARS + 100) + "\r" + SECRET}),
    "heading, a lone CR after spaces": ([], "UserPromptSubmit", {"prompt": "# " + "y" * (CHARS - 1) + "\n  \r" + SECRET}),
    "a task not over": ([("PostToolUse", SHELL)], "UserPromptSubmit", {"prompt": "see <task-notification><task-id>b1</task-id> " + LONG + SECRET}),
    "late brief": ([], "UserPromptSubmit", {"prompt": LONG + SECRET + " Read your brief at /W/brief.md. " + SECRET}),
    "early brief": ([], "UserPromptSubmit", {"prompt": "  Read your brief at `/W/brief.md`\n" + LONG + SECRET}),
    "a task over": ([("PostToolUse", SHELL)], "UserPromptSubmit", {"prompt": OVER}),
    "a task over, after a text": ([("PostToolUse", SHELL)], "UserPromptSubmit", {"prompt": LONG + SECRET + " " + OVER}),
    "agy goes on": ([("UserPromptSubmit", {"prompt": LONG, "engine": "agy"})], "UserPromptSubmit", {"prompt": LONG + SECRET, "engine": "agy"}),
    "long reply": ([], "Stop", {"last_assistant_message": "é" * 8000 + SECRET}),
    "subagent's words": ([("SubagentStart", {"agent_id": "a1"})], "SubagentStop", {"agent_id": "a1", "last_assistant_message": SECRET}),
    "long failure": ([], "StopFailure", {"error": "server_error", "error_details": "z" * CHARS + SECRET, "last_assistant_message": ""}),
    "text for an object": ([("PermissionRequest", BASH)], "PostToolUse", {"tool_name": "Bash", "tool_input": "text", "tool_response": "text"}),
}  # fmt: skip


def cards_agree(hook, only=None):
    """Each event kept and applied later leaves the card and the day log it leaves with a free lock."""
    for name, (before, event, fields) in EVENTS.items():
        if only and name not in only:
            continue
        ends = []
        for held in (False, True):
            with World(hook) as w:
                begun(w)
                (w.work / "brief.md").write_text("# The brief's title\n")
                here = fields | ({"prompt": fields["prompt"].replace("/W/", f"{w.work}/")} if "prompt" in fields else {})
                for i, (e, f) in enumerate(before):
                    w.fire(e, T + 20 + i, **f)
                if held:
                    was = w.card()
                    with w.busy():
                        w.fire(event, T + 60, **here)
                    same(f"{name}: nothing is written without the lock", w.card(), was)
                    text = b"".join(f.read_bytes() for f in w.waiting())
                    same(f"{name}: no tool's words are kept", SECRET.encode() in text, False)
                    w.look(T + 90)
                    same(f"{name}: applied once", w.files(), [])
                else:
                    w.fire(event, T + 60, **here)
                card = w.card()
                for field in ("kept_last", "written_at", "turns_at"):  # when and how it was written
                    card.pop(field, None)
                card = json.dumps(card).replace(str(w.work), "/W")
                ends.append((json.loads(card), w.day()))
        (kept, kept_day), (free, free_day) = ends[1], ends[0]
        same(f"{name}: kept, then applied", *({k: c.get(k) for k in kept.keys() | free if kept.get(k) != free.get(k)} for c in (kept, free)))
        same(f"{name}: the day log", kept_day, free_day)


def one_line(hook):
    """The log says which event of which session waited, and for how long; then that it was applied."""
    with World(hook) as w:
        begun(w)
        with w.busy():
            began = time.monotonic()
            w.fire("Stop", T + 60, wait=None, **STOP)  # the hook's own limit
            took = time.monotonic() - began
            same("the hook waits 5 s and no longer", 4.8 < took < 9, True)
            events = w.said(1)
            same("one line", [e for e, _ in events], ["fleet.hook.kept"])
            line = json.dumps(events[0][1])
            for part in ('"Stop"', f'"{A}"', '"waited_s": 5'):
                same(f"the line holds {part}", part in line, True)
        mode = [oct(p.stat().st_mode & 0o777) for p in (w.kept, w.files()[0])]
        same("only its owner can read what is kept", mode, ["0o700", "0o600"])
        w.look(T + 90)
        same("the card", (w.card()["state"], w.card()["state_at"]), ("done", T + 60))
        same("the log says it was late", [e for e, _ in w.said(2)], ["fleet.hook.kept", "fleet.hook.applied_late"])


def next_event(hook):
    """The next event of any session applies it first, in the order they happened."""
    with World(hook) as w:
        begun(w)
        begun(w, B)
        with w.busy():
            w.fire("Stop", T + 60, **STOP)
            w.fire("SessionEnd", T + 61, B, reason="other")
        w.fire("UserPromptSubmit", T + 70, prompt="and now this")
        c = w.card()
        same("the prompt after a kept Stop", (c["state"], c["state_at"], c["turns"], c["reply"]["text"], c["prompt"]["text"]),
             ("working", T + 70, 1, "All done.", "and now this"))  # fmt: skip
        same("the other session's end", w.card(B)["ended"], {"reason": "other", "at": T + 61})
        same("the day log has each state", w.day(), [(T, "new"), (T + 10, "working"), (T + 60, "done"), (T + 70, "working")])
        same("nothing is left", w.files(), [])


def late(hook):
    """A kept event that a newer one has passed changes no state, and still adds what only it knows."""
    newer = [
        ("UserPromptSubmit", {"prompt": "newer"}, "working"),
        ("PermissionRequest", BASH, "needs_you"),
        ("StopFailure", {"error": "server_error", "last_assistant_message": "API Error"}, "error"),
        ("SessionStart", {"source": "resume"}, "done"),
    ]
    older = {
        "Stop": STOP,
        "UserPromptSubmit": {"prompt": "older"},
        "SessionEnd": {"reason": "other"},
        "StopFailure": {"error": "rate_limit"},
        "PermissionRequest": BASH,
        "SessionStart": {"source": "resume"},
        "Notification": {"notification_type": "idle_prompt"},
    }
    for event, fields in older.items():
        for next_one, next_fields, state in newer:
            with World(hook) as w:
                begun(w)
                w.fire("SubagentStart", T + 20, agent_id="a1")
                with w.busy():
                    w.fire(event, T + 60, **fields)
                with w.aside():
                    w.fire(next_one, T + 70, **next_fields)
                    was = w.card()
                w.look(T + 90)
                c, what = w.card(), f"{event} after {next_one}"
                if event == "SessionEnd" and next_one in ("PermissionRequest", "StopFailure"):
                    # Neither says that the session goes on in a new process: it has ended.
                    same(what, (c["state"], c["reason"], c["ended"]), ("ended", "stopped", {"reason": "other", "at": T + 60}))
                    continue
                same(f"{what}: the newer state", (c["state"], c["reason"], c["state_at"], c["needs"], c["error"], c["ended"]),
                     (state, *(was[k] for k in ("reason", "state_at", "needs", "error", "ended"))))  # fmt: skip
                same(f"{what}: work still out", c.get("background"), was.get("background"))
                same(f"{what}: the newer prompt", c["prompt"], was["prompt"] if next_one == "UserPromptSubmit" or event != "UserPromptSubmit" else {"text": "older", "at": T + 60})
                same(f"{what}: the card's time is the write's", c["written_at"] == was["written_at"] or c["written_at"] - T in range(90, 100), True)
                same(f"{what}: turns", c["turns"], int(event == "Stop"))
                same(f"{what}: reply", (c["reply"] or {}).get("text"), "All done." if event == "Stop" else None)
                same(f"{what}: gone from the folder", w.files(), [])


def late_registry(hook):
    """The fleet's registry hears a kept start or end only while it still holds, and hears it once."""
    end, start = ("SessionEnd", {"reason": "prompt_input_exit"}), ("SessionStart", {"source": "resume"})
    for first, then, state in ((end, start, "done"), (start, end, "ended"), (end, None, "ended"), (start, None, "done")):
        with World(hook) as w:
            begun(w)
            heard = w.registry()
            with w.busy():
                w.fire(first[0], T + 60, **first[1])
            with w.aside():
                if then:
                    w.fire(then[0], T + 70, **then[1])
            w.look(T + 90)
            what = f"{first[0]}, then {then[0] if then else 'nothing'}"
            same(f"{what}: the card", w.card()["state"], state)
            same(f"{what}: the registry", heard(), [f"{(then or first)[0]} {A}"])


def late_end(hook):
    """An end from before the session's newest start ends nothing, though that start changed no state."""
    with World(hook) as w:
        begun(w)
        w.fire("Stop", T + 50, **STOP)
        with w.busy():
            w.fire("SessionEnd", T + 60, reason="other")
        with w.aside():
            w.fire("SessionStart", T + 70, source="resume")
        w.look(T + 90)
        same("the resumed session", (w.card()["state"], w.card()["ended"]), ("done", None))
        with w.busy():
            w.fire("SessionStart", T + 100, source="resume")
        with w.aside():
            w.proc(100, 1, "claude")
            (w.work / "proc" / "100" / "stat").write_text("100 (claude) S 1 1 1 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 7777 1000 100\n")
            w.fire("SessionStart", T + 110, source="resume")
        w.look(T + 120)
        same("an older start names no process", w.card()["claude"], {"pid": 100, "start": 7777})


def slow_hook(hook):
    """A hook slow before the lock, which it then finds free, is as late as a kept one."""
    gate = '  { exec {lock}>>"$LOCK"; } 2>/dev/null || { lock_trace "cannot open $LOCK"; return 0; }\n  if ! flock -n'
    prompt, stop, ask = ("UserPromptSubmit", {"prompt": "slow"}), ("Stop", STOP), ("PermissionRequest", BASH)
    for slow, quick, state in ((prompt, stop, "done"), (stop, prompt, "working"), (("PostToolUse", None), ask, "needs_you")):
        with World(hook) as w:
            repo = w.work / "repo"
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
            edit = {"tool_name": "Edit", "tool_input": {"file_path": str(repo / "x.py")}, "last_assistant_message": "I edit it."}
            w.fire("SessionStart", None, source="startup")
            w.fire("UserPromptSubmit", None, prompt="first")
            time.sleep(1.1)  # a card also counts in seconds
            copy = w.changed(gate, '  : >"$HOME/there"; for _ in {1..600}; do [[ -e $HOME/go ]] && break; sleep 0.05; done\n' + gate)
            p = w.start(slow[0], None, hook=copy, **(slow[1] or edit))
            for _ in range(400):
                if (w.work / "there").exists():
                    break
                time.sleep(0.02)
            time.sleep(1.1)
            w.fire(quick[0], None, **quick[1])
            (w.work / "go").touch()
            same("the slow hook ends well", p.wait(timeout=60), 0)
            p.stdout.close()
            c, what = w.card(), f"{slow[0]}, slow, and {quick[0]}"
            same(what, (c["state"], c["turns"]), (state, int(state != "needs_you")))
            if slow is prompt:
                same(f"{what}: the prompt is known", c["prompt"]["text"], "slow")
            if state == "needs_you":
                same(f"{what}: where it works, and what it said", (c["where"]["by"], c["where"]["repo"], c["said"]["text"]), ("edit", "repo", "I edit it."))


def clock_back(hook):
    """A card written before the clock was set back holds no event up, whether the lock is free or busy."""
    for held in (False, True):
        with World(hook) as w:
            begun(w, at=T + 90)
            if held:
                with w.busy():
                    w.fire("Stop", T + 40, **STOP)
                w.look(T + 45)
            else:
                w.fire("Stop", T + 40, **STOP)
            same(f"held {held}", (w.card()["state"], w.card()["state_at"], w.card()["turns"], w.card()["written_at"] < T + 60), ("done", T + 40, 1, True))


def ended_between(hook):
    """A hook killed after it wrote a card, before the event's file is gone: the event is applied once, and still told."""
    rename = '    mv -f -- "$1" "$to" 2>/dev/null &&'
    end, stop = ("SessionEnd", {"reason": "other"}), ("Stop", STOP)
    for (event, fields), old, new, name in (
        (stop, '  rm -f -- "${1:?}"\n}', '  kill -KILL "$BASHPID"\n}', f"{T + 60}000000"),
        (end, rename, '    kill -KILL "$BASHPID"\n' + rename, f"{T + 60}000000"),
        (end, "  after_events\n  kept_lines\n  return 0\n}\n\nif [[", '  kill -KILL "$BASHPID"\n  after_events\n  kept_lines\n  return 0\n}\n\nif [[', "after."),
    ):
        with World(hook) as w:
            begun(w)
            heard = w.registry()
            with w.busy():
                w.fire(event, T + 60, **fields)
            w.look(T + 80, hook=w.changed(old, new))
            what = f"{event}, {name}"
            same(f"{what}: written, its file still there", (w.card()["state"] != "working", [f.name.startswith(name) for f in w.files()]), (True, [True]))
            same(f"{what}: not told", heard(), [])
            w.look(T + 90)
            same(f"{what}: once", (w.card()["turns"], w.files()), (int(event == "Stop"), []))
            same(f"{what}: one line a state in the day log", w.day(), [(T, "new"), (T + 10, "working"), (T + 60, w.card()["state"])])
            same(f"{what}: the registry", heard(), [f"SessionEnd {A}"] if event == "SessionEnd" else [])


def told_again(hook):
    """A pass killed while it tells the registry of one end loses no other's; what a hook is still telling is left to it."""
    with World(hook) as w:
        for sid in (A, B, C):
            begun(w, sid)
        heard = w.registry(then='[[ -e $FLEET_STATE/killed ]] || { : >"$FLEET_STATE/killed"; kill -KILL "$PPID"; }')
        with w.busy():
            for i, sid in enumerate((A, B, C)):
                w.fire("SessionEnd", T + 60 + i, sid, reason="other")
        w.look(T + 80)
        same("the pass was killed at the first", (heard(), len(w.files())), ([f"SessionEnd {A}"], 3))
        same("each card is written", [w.card(x)["state"] for x in (A, B, C)], ["ended"] * 3)
        for f in w.files():
            f.rename(w.kept / f"after.{os.getpid()}.{f.name.split('.', 2)[2]}")
        w.look(T + 90)
        same("their hook still runs", (heard(), len(w.files())), ([f"SessionEnd {A}"], 3))
        w.look(T + 1000)
        same("that number is another's by now", (sorted(set(heard())), w.files()), (sorted(f"SessionEnd {x}" for x in (A, B, C)), []))


def told_once_on_card(hook):
    """An event whose file outlived its hook is not applied again after another event of the session."""
    with World(hook) as w:
        begun(w)
        with w.busy():
            w.fire("Stop", T + 50, **STOP)
            w.fire("Stop", T + 60, **STOP)
        first, second = w.waiting(2)
        whole = second.read_bytes()
        first.rename(w.work / first.name)
        w.look(T + 80)
        (w.work / first.name).rename(first)
        w.look(T + 81)
        second.write_bytes(whole)
        w.look(T + 82)
        same("two turns", (w.card()["turns"], w.files()), (2, []))


def found_gone(hook):
    """A start proves its process: only an end that was meant, or a newer event, stands against it."""
    for reason, state in (("gone", "done"), ("exited", "done"), ("closed", "ended")):
        with World(hook) as w:
            begun(w, B)
            heard = w.registry()
            stat = w.work / "proc" / "200" / "stat"
            was = stat.read_text()
            with w.passed("SessionStart", T + 20, B, source="resume"):
                w.gone(B)
                w.fire("SessionStart", T + 21, source="startup")  # its look finds B's old process gone
                stat.write_text(was)
                same("B is taken for gone", (w.card(B)["state"], w.card(B)["ended"]["reason"]), ("ended", "gone"))
                card = w.dir / "fleet" / f"{B}.json"
                card.write_text(card.read_text().replace('"gone"', f'"{reason}"'))
            same(f"{reason}: B resumed before that look", (w.card(B)["state"], f"SessionStart {B}" in heard()), (state, state == "done"))
            w.fire("UserPromptSubmit", T + 100, B, prompt="go on")
            same(f"{reason}: B works", w.card(B)["state"], "working" if state == "done" else "ended")


def open_ask(hook):
    """A late ask that nothing has closed since is on the card; one its own agent has gone on from is not."""
    ask, tool = "PermissionRequest", "PostToolUse"
    a1, a2 = {"agent_id": "a1"}, {"agent_id": "a2"}
    out = {"background_tasks": [{"id": x, "type": "subagent", "status": "running"} for x in ("a1", "a2")]}
    other = [(ask, 20, BASH | a1), (tool, 30, BASH | a1)]
    for what, newer, late_one, want, then in (
        ("another's answer", other, BASH | a2, ("needs_you", "a2", None), ("working", None)),
        ("the turn's end", [("Stop", 30, STOP | out)], BASH | a1, ("needs_you", "a1", True), ("working", "background")),
        ("the turn's end, with no list", [("Stop", 30, STOP)], BASH | a1, ("needs_you", "a1", True), ("working", "background")),
        ("the turn's end, none out", [("Stop", 30, STOP | {"background_tasks": []})], BASH | a1, ("needs_you", "a1", True), ("done", None)),
        ("its own answer", other, BASH | a1, ("working", None, None), None),
        ("its own next tool", other, {"tool_name": "Read"} | a1, ("needs_you", "a1", None), None),
        ("its own end", [*other, ("SubagentStop", 31, a2)], BASH | a2, ("working", None, None), None),
        ("a prompt", [("UserPromptSubmit", 30, {"prompt": "go on"})], BASH | a2, ("working", None, None), None),
        ("a prompt, then another's answer", [("UserPromptSubmit", 27, {"prompt": "go on"}), *[(e, at + 10, f) for e, at, f in other]], BASH | a2, ("working", None, None), None),
        ("a new process", [("SessionStart", 30, {"source": "resume"})], BASH | a2, ("done", None, None), None),
        ("a failed turn", [("StopFailure", 30, {"error": "rate_limit"})], BASH | a2, ("error", None, None), None),
    ):  # fmt: skip
        with World(hook) as w:
            begun(w)
            for i, who in enumerate((a1, a2)):
                w.fire("SubagentStart", T + 11 + i, **who)
            with w.passed(ask, T + 25, **late_one):
                for event, at, fields in newer:
                    w.fire(event, T + at, **fields)
            c = w.card()
            needs = c["needs"] or {}
            same(f"a late ask after {what}", (c["state"], needs.get("by"), needs.get("turn_over")), want)
            if then:
                w.fire(tool, T + 100, **late_one)
                same(f"a late ask after {what}, answered", (w.card()["state"], w.card()["reason"]), then)


def two_late(hook):
    """A late event that changes no state leaves on the card who set it, for the next late one."""
    with World(hook) as w:
        begun(w)
        w.fire("SubagentStart", T + 11, agent_id="a1")
        with w.busy():
            w.fire("Stop", T + 22, **STOP)
            w.fire("UserPromptSubmit", T + 23, prompt="more")
            w.fire("PermissionRequest", T + 25, **BASH)
        with w.aside(3):
            w.fire("PermissionRequest", T + 30, **BASH, agent_id="a1")
            w.fire("PostToolUse", T + 35, **BASH, agent_id="a1")
            by = w.card()["state_by"]
        first, second, third = w.files()
        third.rename(w.work / third.name)
        w.look(T + 80)
        same("who set the state", (w.card()["state"], w.card()["state_by"]), ("working", by))
        (w.work / third.name).rename(third)
        w.look(T + 90)
        same("the session's own ask is open", (w.card()["state"], (w.card()["needs"] or {}).get("by")), ("needs_you", ""))


def applied_by_another(hook):
    """A hook that gets the lock once another has put its event on the card does nothing with it."""
    with World(hook) as w:
        begun(w)
        heard = w.registry()
        wait = '    if ! LC_ALL=C flock -w "$ms" "$lock"; then'
        with w.busy():
            p = w.start("SessionEnd", T + 60, wait=20, hook=w.changed(wait, '    : >"$HOME/there"; for _ in {1..600}; do [[ -e $HOME/go ]] && break; sleep 0.05; done\n' + wait), reason="other")
            w.waiting()
        w.look(T + 61)
        same("the pass told it", (w.card()["state"], heard()), ("ended", [f"SessionEnd {A}"]))
        (w.work / "go").touch()
        same("its hook ends well", p.wait(timeout=60), 0)
        p.stdout.close()
        same("it is told once", heard(), [f"SessionEnd {A}"])


def late_stop(hook):
    """A Stop that a helper's ask or its answer has passed still ends the turn, and its list of tasks holds."""
    ask, answer, a1 = "PermissionRequest", "PostToolUse", {"agent_id": "a1"}
    a1_out = {"background_tasks": [{"id": "a1", "type": "subagent", "status": "running"}]}
    for listed, end in ((a1_out, ("working", "background")), ({"background_tasks": []}, ("done", None))):
        for answered_first in (False, True):
            with World(hook) as w:
                begun(w)
                w.fire("SubagentStart", T + 11, **a1)
                with w.passed("Stop", T + 25, **STOP, **listed):
                    w.fire(ask, T + 30, **BASH, **a1)
                    if answered_first:
                        w.fire(answer, T + 35, **BASH, **a1)
                what = f"answered {'before' if answered_first else 'after'} the Stop landed, {len(listed['background_tasks'])} out"
                if not answered_first:
                    same(f"{what}: it still asks", (w.card()["state"], w.card()["needs"]["turn_over"]), ("needs_you", True))
                    w.fire(answer, T + 100, **BASH, **a1)
                c = w.card()
                same(what, (c["state"], c["reason"], c["turns"], c.get("background_listed")), (*end, 1, True))
    with World(hook) as w:
        begun(w)
        w.fire("SubagentStart", T + 11, **a1)
        with w.passed("Stop", T + 25, **STOP, **a1_out):
            w.fire("SubagentStop", T + 30, **a1)
            w.fire("SubagentStart", T + 31, agent_id="a2")
            w.fire(ask, T + 32, **BASH, agent_id="a2")
        same("who ended since is out no more, who began since is", [x["id"] for x in w.card()["background"]], ["a2"])
    with World(hook) as w:
        begun(w)
        w.fire("SubagentStart", T + 11, **a1)
        with w.passed("Stop", T + 25, **STOP, **a1_out):
            w.fire("UserPromptSubmit", T + 30, prompt="more")
            w.fire(ask, T + 31, **BASH, **a1)
            w.fire(answer, T + 32, **BASH, **a1)
        same("a new turn runs on", (w.card()["state"], w.card()["reason"], w.card().get("background_listed")), ("working", None, None))


def written_when(hook):
    """The reader takes a card written more than 2 s after its written_at for one of another clock: an event may be late, a write not."""
    with World(hook) as w:
        w.fire("SessionStart", None, source="startup")
        w.fire("UserPromptSubmit", None, prompt="first")
        with w.busy():
            w.fire("Stop", None, **STOP)
        time.sleep(3)
        w.look(int(time.time()))
        c, wrote = w.card(), int((w.dir / "fleet" / f"{A}.json").stat().st_mtime)
        same("the write's time", (abs(wrote - c["written_at"]) <= 2, c["turns_at"] == c["written_at"]), (True, True))
        same("the event's", (c["state"], wrote - c["state_at"] >= 3), ("done", True))


def late_prompt(hook):
    """A prompt that a helper's ask or its answer has passed still begins its turn."""
    a1 = {"agent_id": "a1"}
    for tasks, answered_first in (("a1", False), ("a1", True), (None, True)):
        with World(hook) as w:
            begun(w)
            w.fire("SubagentStart", T + 11, **a1)
            w.fire("Stop", T + 15, **STOP, background_tasks=[{"id": tasks, "type": "subagent", "status": "running"}] if tasks else [])
            with w.passed("UserPromptSubmit", T + 25, prompt="more"):
                w.fire("PermissionRequest", T + 30, **BASH, **a1)
                if answered_first:
                    w.fire("PostToolUse", T + 35, **BASH, **a1)
            if not answered_first:
                same("it still asks, in a turn that runs", (w.card()["state"], w.card()["needs"].get("turn_over")), ("needs_you", None))
                w.fire("PostToolUse", T + 100, **BASH, **a1)
            c = w.card()
            same(f"{tasks} out, answered first {answered_first}", (c["state"], c["reason"], c.get("background_listed"), c["prompt"]["text"]), ("working", None, None, "more"))


def start_and_prompt(hook):
    """A prompt whose hook began just before its start's is that start's; one of another day is not."""
    start = '  hook_clock\n  input=$(cat)'
    for back, state in ((5000, "working"), (5000000, "new")):
        with World(hook) as w:
            w.fire("SessionStart", T + 10, source="startup")
            same("a new session", w.card()["state"], "new")
            slow = w.changed(start, f"  hook_clock\n  stamp=$(( 10#$stamp - {back} )) now=$(( (10#$stamp - {back}) / 1000000 ))\n  input=$(cat)")
            w.fire("UserPromptSubmit", T + 10, prompt="go", hook=slow)
            same(f"a prompt {back} us before it", w.card()["state"], state)


def older_card(hook):
    """A card an older hook wrote names no start: a late prompt is late there too."""
    with World(hook) as w:
        begun(w)
        with w.passed("UserPromptSubmit", T + 40, prompt="late"):
            w.fire("Stop", T + 50, **STOP)
            card = w.dir / "fleet" / f"{A}.json"
            old = {k: v for k, v in w.card().items() if k not in ("state_us", "begun_us", "state_by", "turn_us")}
            card.write_text(json.dumps(old, separators=(",", ":")) + "\n")
        same("the turn stays over", w.card()["state"], "done")


def watcher_first(hook):
    """A Stop in the second in which the watcher saw the ask answered still ends the turn."""
    with World(hook) as w:
        begun(w)
        w.fire("PermissionRequest", T + 20, **BASH)
        with w.passed("Stop", T + 30, **STOP):
            source = pathlib.Path(hook).read_text()
            lib = w.work / "watcher.sh"
            lib.write_text(source.replace('if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then', f'ask_answered "{w.dir}/fleet/{A}.json" {T + 20} {T + 31}\nif false; then'))
            subprocess.run(["bash", str(lib)], env=w.env(T + 31), pass_fds=(w.alive,), check=True, timeout=60)
            same("the watcher's word", (w.card()["state"], w.card()["state_by"]["event"]), ("working", "answered"))
        same("the turn is over", (w.card()["state"], w.card()["turns"]), ("done", 1))


def day_after_kill(hook):
    """A hook killed between the card and the day log: the next pass writes the line, once."""
    with World(hook) as w:
        begun(w)
        with w.busy():
            w.fire("Stop", T + 60, **STOP)
        w.look(T + 80, hook=w.changed("\n  history_lines\n", '\n  kill -KILL "$BASHPID"\n'))
        same("on the card, not in the log", (w.card()["state"], w.day()[-1][1]), ("done", "working"))
        w.look(T + 90)
        same("in the log", w.day(), [(T, "new"), (T + 10, "working"), (T + 60, "done")])
    with World(hook) as w:
        begun(w)
        with w.busy():
            w.fire("Stop", T + 60, **STOP)
        w.look(T + 80, hook=w.changed("\n  history_lines\n", '\n  kill -KILL "$BASHPID"\n'))
        card = w.dir / "fleet" / f"{A}.json"
        closed = w.card() | {"state": "ended", "reason": "closed", "ended": {"reason": "closed", "at": T + 70}, "state_at": T + 70}
        card.write_text(json.dumps(closed, separators=(",", ":")) + "\n")
        w.look(T + 90)
        same("no state of another writer's under its time", w.day(), [(T, "new"), (T + 10, "working")])


def slow_pass(hook):
    """The resume pass gives the time it began at: what came since is newer all the same."""
    with World(hook) as w:
        w.fire("SessionStart", None, source="startup")
        w.fire("UserPromptSubmit", None, prompt="first")
        with w.busy():
            w.fire("Stop", None, **STOP)
        with w.aside():
            time.sleep(1.1)
            w.fire("UserPromptSubmit", None, prompt="second")
        w.look(int(time.time()) - 30)
        same("the newer prompt's state", (w.card()["state"], w.card()["turns"], w.files()), ("working", 1, []))


def half_written(hook):
    """What a hook that was killed while it wrote left goes with a later pass; one being written stays."""
    with World(hook) as w:
        begun(w)
        w.kept.mkdir(mode=0o700)
        old, young, other = (w.kept / f".{x}" for x in (f"{T}000000-{A}-7", f"{T + 80}000000-{A}-8", "notes"))
        for f in (old, young, other):
            f.write_text("half")
        w.look(T + 90)
        same("only the old one goes", [f.exists() for f in (old, young, other)], [False, True, True])


def told_in_time(hook):
    """The log tells of an event applied after its hook gave up, by a hook that began to wait before that."""
    with World(hook) as w:
        w.fire("SessionStart", None, source="startup")
        w.fire("UserPromptSubmit", None, prompt="go")
        with w.busy():
            stop = w.start("Stop", None, wait=8, **STOP)
            w.waiting()
            time.sleep(0.3)
            p = subprocess.Popen(["bash", str(w.hook), "mark-gone"], env=w.env(None, 8), pass_fds=(w.alive,))
            same("the Stop's hook gives up", stop.wait(timeout=60), 0)
            stop.stdout.close()
        same("the pass", p.wait(timeout=60), 0)
        same("both lines", sorted(e for e, _ in w.said(2)), ["fleet.hook.applied_late", "fleet.hook.kept"])


def long_prompt(hook):
    """A pasted prompt of 300 KB costs its hook no seconds (jq's gsub: its time grew with the square)."""
    with World(hook) as w:
        begun(w)
        began = time.monotonic()
        w.fire("UserPromptSubmit", T + 20, prompt="a pasted line, é\n" * 18000)
        same("under 5 s", time.monotonic() - began < 5, True)
        same("the prompt", w.card()["prompt"]["at"], T + 20)


def late_agent(hook):
    """A subagent's end that a newer event has passed still ends it, and a start names its process."""
    with World(hook) as w:
        begun(w)
        w.fire("SubagentStart", T + 20, agent_id="a1")
        with w.busy():
            w.fire("SubagentStop", T + 60, agent_id="a1")
            w.fire("SessionStart", T + 61, B, source="resume")
        moved = [(f, w.work / f.name) for f in w.waiting(2)]
        for f, aside in moved:
            f.rename(aside)
        w.fire("PermissionRequest", T + 70, **BASH)
        card = w.dir / "fleet" / f"{B}.json"
        card.write_text(json.dumps({"v": 1, "session_id": B, "state": "working", "reason": None, "needs": None, "state_at": T + 65, "started_at": T,
                                    "written_at": T + 65, "turns": 0, "touched": [], "where": None, "claude": {"pid": 9, "start": 9}}) + "\n")  # fmt: skip
        for f, aside in moved:
            aside.rename(f)
        w.look(T + 90)
        with w.passed("PermissionRequest", T + 62, C, **BASH):
            begun(w, C)
            theirs = w.dir / "fleet" / f"{C}.json"
            seen = json.loads(theirs.read_text())
            theirs.write_text(json.dumps(seen | {"state": "done", "state_at": T + 65}, separators=(",", ":")) + "\n")
        same("a state set by a writer that counts in seconds", w.card(C)["state"], "done")
        same("the subagent is out no more", (w.card().get("background"), w.card()["state"]), (None, "needs_you"))
        same("the resumed session's process", (w.card(B)["claude"], w.card(B)["state"]), ({"pid": 200, "start": 2000}, "working"))


def within_a_second(hook):
    """Two events of one second keep their order: the card holds the time in microseconds."""
    for _ in range(10):
        with World(hook) as w:
            w.fire("SessionStart", None, source="startup")
            w.fire("UserPromptSubmit", None, prompt="quick")
            while time.time() % 1 > 0.1:
                time.sleep(0.01)
            with w.busy():
                p = w.start("Stop", None, wait=20, **STOP)
                f = w.waiting()[0]
                aside = w.work / f.name
                f.rename(aside)
            # Its hook finds the file gone, as when another hook has applied it, and leaves the card alone.
            same("the hook ends well", p.wait(timeout=60), 0)
            p.stdout.close()
            same("the Stop is not on the card yet", w.card()["turns"], 0)
            w.fire("UserPromptSubmit", None, prompt="queued")
            at = w.card()["state_at"]
            aside.rename(f)
            w.look(None)
            if at != int(f.name[:10]):
                continue  # a slow machine: the prompt came in the next second
            same("a prompt just after a kept Stop", (w.card()["state"], w.card()["turns"]), ("working", 1))
            return
    raise Broken("no two events fell in one second in 10 tries")


def got_the_lock(hook):
    """A lock let go within the wait: applied once, by whichever hook comes first, with no line in the log."""
    with World(hook) as w:
        begun(w)
        begun(w, B)
        with w.busy():
            runs = [w.start("Stop", T + 60 + i, wait=20, last_assistant_message=f"reply {i}") for i in range(4)]
            runs.append(w.start("SessionEnd", T + 70, B, wait=20, reason="other"))
            w.waiting(5)
        for p in runs:
            same("each hook ends well", p.wait(timeout=60), 0)
            p.stdout.close()
        same("each turn is counted once", (w.card()["turns"], w.card()["reply"]["text"]), (4, "reply 3"))
        same("the other session ended", w.card(B)["state"], "ended")
        time.sleep(1)  # a line is written in the background
        same("nothing is left, and no line is due", (w.files(), w.said()), ([], []))


def killed(hook):
    """A hook ended while it waits (its engine quit, or ran out of patience) has lost nothing."""
    with World(hook) as w:
        begun(w)
        with w.busy():
            p = w.start("Stop", T + 60, wait=60, **STOP)
            w.waiting()
            subprocess.run(["pkill", "-KILL", "-P", str(p.pid)], check=False)
            p.kill()
            p.wait()
            p.stdout.close()
        w.look(T + 90)
        same("its event is on the card", (w.card()["state"], w.card()["turns"]), ("done", 1))


def end_before_gone(hook):
    """A session's own end, kept, is told as it was, not as a process found gone."""
    for how in ("pass", "start"):
        with World(hook) as w:
            begun(w)
            with w.busy():
                w.fire("SessionEnd", T + 60, reason="prompt_input_exit")
            w.gone(A)
            if how == "pass":
                w.look(T + 90)
            else:
                w.fire("SessionStart", T + 90, B, source="startup")
            same(f"{how}: how it ended", (w.card()["reason"], w.card()["ended"]), ("exited", {"reason": "prompt_input_exit", "at": T + 60}))
    with World(hook) as w:  # kept after this start's own time, so the start leaves it
        begun(w)
        with w.busy():
            w.fire("SessionEnd", T + 95, reason="prompt_input_exit")
        w.gone(A)
        w.fire("SessionStart", T + 90, B, source="startup")
        same("a start leaves a session whose end waits", w.card()["ended"], None)
        w.look(T + 120)
        same("until the pass", w.card()["ended"], {"reason": "prompt_input_exit", "at": T + 95})


def own_first(hook):
    """Out of time for others' events, a hook still applies its own session's before its own."""
    with World(hook) as w:
        begun(w)
        begun(w, B)
        with w.busy():
            w.fire("Stop", T + 60, B, **STOP)
            w.fire("Stop", T + 61, **STOP)
        slow = w.work / "slow.sh"
        slow.write_text(re.sub(r"(?m)^KEPT_OTHERS_US=\d+$", "KEPT_OTHERS_US=0", pathlib.Path(w.hook).read_text(), count=1))
        w.hook, fast = slow, w.hook
        w.fire("UserPromptSubmit", T + 70, prompt="next")
        same("its own", (w.card()["turns"], w.card()["state"]), (1, "working"))
        same("the other's waits", (w.card(B)["turns"], len(w.files())), (0, 1))
        w.hook = fast
        w.look(T + 90)
        same("for the next", (w.card(B)["turns"], w.files()), (1, []))


def own_limit(hook):
    """With no time for all its session's older events, a hook leaves its own behind them, in their order."""
    for engine in ("claude", "agy"):
        with World(hook) as w:
            begun(w)
            with w.busy():
                w.fire("Stop", T + 60, engine=engine, **STOP)
            none = w.changed("KEPT_OWN_US=4000000", "KEPT_OWN_US=0")
            w.fire("UserPromptSubmit", T + 70, engine=engine, prompt="next", hook=none)
            same(f"{engine}: both wait", (w.card()["state_at"], len(w.waiting(2))), (T + 10, 2))
            w.look(T + 90)
            same(f"{engine}: in their order", (w.card()["turns"], w.card()["state"], w.card()["state_at"], w.files()), (1, "working", T + 70, []))


def engine_waits(hook):
    """agy and Copilot wait for their hook, so it applies its own session's events and no other's."""
    for engine in ("agy", "copilot"):
        with World(hook) as w:
            begun(w)
            begun(w, B)
            with w.busy():
                w.fire("Stop", T + 60, B, **STOP)
                w.fire("Stop", T + 61, engine=engine, **STOP)
            w.fire("UserPromptSubmit", T + 70, engine=engine, prompt="next")
            same(f"{engine}: its own, then the prompt", (w.card()["turns"], w.card()["state"]), (1, "working"))
            same(f"{engine}: the other's waits", (w.card(B)["turns"], len(w.files())), (0, 1))
            w.fire("UserPromptSubmit", T + 71, C, prompt="hello")
            same(f"{engine}: a Claude Code session's hook takes it", (w.card(B)["turns"], w.files()), (1, []))


def damaged(hook):
    """What is no whole event is never applied, stays while it may be being written, then goes; nothing else is touched."""
    with World(hook) as w:
        begun(w)
        with w.busy():
            w.fire("Stop", T + 60, **STOP)
        f = w.waiting()[0]
        whole = f.read_bytes()
        was = w.card()
        outside = w.work / "outside"
        outside.write_bytes(whole)
        link = w.kept / f"{T + 61}000000-{A}-9"
        link.symlink_to(outside)
        other = w.kept / "notes.txt"
        other.write_text("mine")
        for name, text in {"cut": whole[:-20], "cut in its last word": whole[:-3], "empty": b"", "another's name": whole.replace(A.encode(), B.encode()), "an older hook's": whole + b"more\0"}.items():
            f.write_bytes(text)
            w.look(T + 60)
            same(f"{name}: young, it stays", (f.exists(), w.card()), (True, was))
            w.look(T + 90)
            same(f"{name}: old, it goes", (f.exists(), w.card()), (False, was))
        same("a link and a stranger stay", (link.is_symlink(), outside.exists(), other.exists()), (True, True, True))
        same("each is told", [e for e, _ in w.said(6)].count("fleet.hook.kept_unusable"), 5)


def cannot_keep(hook):
    """With no room to keep it the log says the event is lost; with no fleet, lock-refused says it."""
    for fleet in (True, False):
        with World(hook, fleet) as w:
            begun(w)
            w.kept.mkdir(mode=0o700)
            for i in range(500):
                (w.kept / f"x{i}").touch()
            with w.busy():
                w.fire("Stop", T + 60, **STOP)
            same("no more are kept", len(w.files()), 500)
            if fleet:
                same("the log", [e for e, _ in w.said(1)], ["fleet.hook.lost"])
            else:
                trace = w.dir / "lock-refused"
                for _ in range(100):
                    if trace.exists() and trace.read_text():
                        break
                    time.sleep(0.1)
                line = trace.read_text()
                same("the trace", all(x in line for x in (str(T + 60), "Stop", A, "waited_s:=1")), True)
    with World(hook, fleet=False) as w:
        begun(w)
        with w.busy():
            w.fire("Stop", T + 60, **STOP)
        w.look(T + 90)
        time.sleep(1)
        same("with no fleet, an event that is not lost leaves no trace of one", (w.card()["state"], (w.dir / "lock-refused").exists()), ("done", False))
    with World(hook) as w:
        begun(w)
        target = w.work / "elsewhere"
        target.mkdir()
        w.kept.symlink_to(target)
        with w.busy():
            w.fire("Stop", T + 60, **STOP)
        same("a link for the folder takes nothing", list(target.iterdir()), [])


def busy_pass(hook):
    """A resume pass that finds the lock busy says so and leaves all to the next."""
    with World(hook) as w:
        begun(w)
        w.gone(A)
        with w.busy():
            w.look(T + 60)
        same("the line", [e for e, _ in w.said(1)], ["fleet.hook.mark_gone_skipped"])
        w.look(T + 61)
        same("the next pass", w.card()["reason"], "gone")


def another_folder(hook):
    """A kept event goes to the data folder its own hook wrote to, whoever applies it."""
    with World(hook) as w:
        begun(w)
        other = w.work / "other" / "dev.ajsoftworks.klepsydra"
        (other / "fleet").mkdir(parents=True)
        with w.busy():
            w.fire("Stop", T + 60, **STOP)
        subprocess.run(["bash", str(w.hook), "mark-gone"], env=w.env(T + 90, KLEPSYDRA_DIR=str(other)), pass_fds=(w.alive,), check=True, timeout=60)
        same("its own card", (w.card()["state"], list((other / "fleet").iterdir())), ("done", []))


def fields_kept(hook):
    """Every field the card's program reads from an event is one a kept event keeps."""
    text = pathlib.Path(hook).read_text()
    program = text[text.index("read -r -N 200000 APPLY") : text.index("\nAPPLY=")]
    keeps = text[text.index("read -r -N 200000 KEPT_EVENT") : text.index("# Keeps main's event")]
    read = set(re.findall(r"\$ev\.(\w+)", program))
    same("fields read and not kept", {f for f in read if f'"{f}"' not in keeps}, set())
    same("the count is not zero", len(read) > 15, True)
    inner = {x: set(re.findall(rf"\${x}(?: \| objects)?(?: \| )?\.(\w+)", program)) for x in ("in", "out")}
    same("a tool's fields read and not kept", {f for s in inner.values() for f in s if not re.search(rf"\b{f}\b", keeps)}, set())
    same("neither count is zero", all(inner.values()), True)
    # What the locked half reads of main's is kept too: with no KEPT_VARS entry it would be this hook's own.
    body = text[text.index("\napply_event() {") : text.index("\nafter_events() {")]
    main = text[text.index("\nmain() {") : text.index("  if ! flock -n")]
    names = set(re.findall(r"KEPT_VARS=\(([^)]*)\)", text)[0].split())
    own = {n for line in re.findall(r"\blocal (.*)", body) for n in re.findall(r"\b(\w+)(?==| |;|$)", line)}
    set_in_main = {n for line in re.findall(r"\blocal (.*)", main) for n in re.findall(r"(?:^| )(\w+)(?==| |$)", line)}
    used = {n for n in set_in_main if re.search(rf"\$\{{?{n}\b", body)} - own - {"kept_as", "skew"}
    same("main's variables used under the lock and not kept", used - names, set())


CASES = {f.__name__: f for f in (
    cards_agree, one_line, next_event, late, late_registry, late_end, late_agent, slow_hook, clock_back, within_a_second, got_the_lock, killed, ended_between,
    told_again, told_once_on_card, found_gone, open_ask, two_late, applied_by_another, late_stop, written_when, late_prompt, start_and_prompt, older_card, watcher_first, day_after_kill, slow_pass, half_written, told_in_time, long_prompt, end_before_gone, own_first, own_limit, engine_waits, damaged,
    cannot_keep, busy_pass, another_folder, fields_kept,
)}  # fmt: skip

# Each row breaks one part of the hook: (what, its text, the broken text, the case that must notice).
MUTANTS = [
    ("an event is not kept", "    keep_event\n", "    :\n", "next_event"),
    ("a late event sets the state", "if $late then late($was; $event; $us; $agent; $ev.tool_name) else . end", ".", "late"),
    ("a late event is judged by the second", "numbers; . > $us and", "numbers; (. / 1000000 | floor) > ($us / 1000000 | floor) and", "within_a_second"),
    ("a card's seconds alone are not enough", "else [$was.state_us, ($was.state_at | numbers * 1000000), ", "else [$was.state_us, ", "late_agent"),
    ("a time still to come counts", ". > $us and . <= $clock", ". > $us", "clock_back"),
    ("the card's time is one still to come", "numbers | select(. * 1000000 <= $clock)", "numbers", "clock_back"),
    ("a newer state undoes an end", 'if $event == "SessionEnd" then [$was.begun_us, ', 'if $event == "SessionEnd" then [$was.state_us, ', "late"),
    ("a start's time is not kept", ".remote_since = $rc_since | .begun_us = $us else", ".remote_since = $rc_since else", "late_end"),
    ("a start from before a newer one names the process", 'or ($event == "SessionStart" and ($was.begun_us // 0) > $us)', "", "late_end"),
    ("where a late edit was is forgotten", 'keep(["state", "reason",', 'keep(["where", "state", "reason",', "slow_hook"),
    ("an event is applied again", '  [[ -n $kept_as && $old == *"\\"$kept_as', '  [[ -z x && $old == *"\\"$kept_as', "ended_between"),
    ("a card does not name what it holds", 'if $kept_as != "" then .kept_last = ([.kept_last[]? | strings] + [$kept_as])[-4:] else . end', ".", "ended_between"),
    ("a card names only the last", "([.kept_last[]? | strings] + [$kept_as])[-4:]", "[$kept_as]", "told_once_on_card"),
    ("a file goes before its end is told", "  if (( ${#AFTER[@]} > $2 )); then", "  if false; then", "told_again"),
    ("a told end's file stays", '    [[ -z ${11} ]] || rm -f -- "${11:?}"', "    :", "ended_between"),
    ("what another hook is telling is told", '&& kill -0 "$pid" 2>/dev/null && continue', "&& false && continue", "told_again"),
    ("a number in use holds an end back for good", "(( age < 600000000 )) && ", "", "told_again"),
    ("a look that finds a process gone undoes its start", 'if $was.state == "ended" and $was.ended.reason != "closed" then null else', "if false then null else", "found_gone"),
    ("a start undoes a close", 'if $was.state == "ended" and $was.ended.reason != "closed" then null else', 'if $was.state == "ended" then null else', "found_gone"),
    ("a late ask is dropped", 'if ($was.state | IN("working", "done")) and $r.state == "needs_you"', "if false", "open_ask"),
    ("an answered ask is open again", 'and ($by.agent != $agent or (($by.event', 'and (true or (($by.event', "open_ask"),
    ("the ask of one that ended is open", " and (any($was.background_stopped[]?; .id == $agent and .at >= $now) | not) then", " then", "open_ask"),
    ("a late ask forgets that the turn is over", '(if $was.state == "done" then {turn_over: true} else {} end)', "{}", "open_ask"),
    ("a late event signs for the state", '"state_us", "state_by", "error"', '"state_us", "error"', "two_late"),
    ("a prompt since does not count", "if ($was.turn_us // (($was.turn_at // 0) * 1000000)) > $us or", "if", "open_ask"),
    ("a start since does not count", " or ($was.begun_us // 0) > $us then .\n", " then .\n", "open_ask"),
    ("a late Stop ends no turn a helper asked in", '          elif $event == "Stop" then\n            ([$was', '          elif false then\n            ([$was', "late_stop"),
    ("a late Stop brings back who ended since", "| select(.id | IN($over[]) | not)]) as $listed", "]) as $listed", "late_stop"),
    ("a late Stop drops who began since", "+ [$was.background[]? | select(.at > $now and", "+ [$was.background[]? | select(false and", "late_stop"),
    ("the pass's clock is its start", "  (( skew < 0 && skew > -600000000 )) && skew=0\n", "", "slow_pass"),
    ("half a file stays", '&& rm -f -- "${f:?}"\n  done\n  mark_gone', "&& :\n  done\n  mark_gone", "half_written"),
    ("a file being written goes", "(( 10#$stamp - 10#${BASH_REMATCH[1]} > 60000000 )) && rm", "true && rm", "half_written"),
    ("an event's age is taken at the hook's start", "age=$(( 10#$REPLY + skew - 10#$at ))", "age=$(( 10#$stamp - 10#$at ))", "told_in_time"),
    ("no limit on its own session's", "(( REPLY < $3 )) || { own_left=1; continue; }", ":", "own_limit"),
    ("its own is applied before its older ones", "  if (( own_left )) && {", "  if false && {", "own_limit"),
    ("what is not lost is told as lost", "  [[ $1 != ERROR ]] || lock_trace", "  lock_trace", "cannot_keep"),
    ("a long prompt takes the square of its time", """FIELDS_LITE='def s: if type == "string" then split("\\u001f") | join(" ") | split("\\n") | join(" ")""", """FIELDS_LITE='def s: if type == "string" then gsub("[\\u001f\\n]"; " ")""", "long_prompt"),
    ("a command that names the watcher is kept", "def watch: if watcher then", 'def watch: if type == "string" and contains("watch-panes.sh") then', "cards_agree"),
    ("the whole transcript line is kept", """assistant_text($parts[1]) else null end | upto($whole) | if . == null then "" else {type: "PLANNER_RESPONSE", content: .} | tojson end""", """$parts[1] else "" end""", "cards_agree"),
    ("a remote line is kept whole", "         | {type, subtype, timestamp, url,", "         | . + {type, subtype, timestamp, url,", "cards_agree"),
    ("a subagent's words are kept", "else del(.last_assistant_message) end)", "else . end)", "cards_agree"),
    ("a prompt is kept whole", "then .prompt |= asked_part else", "then . else", "cards_agree"),
    ("a long first line loses what follows it", 'else $p[:$line.offset + $line.length] end) + $after)', "else $p[:$line.offset + $line.length] end))", "cards_agree"),
    ("a line cut at a space ends there", 'then "." else "" end)\n', 'then "" else "" end)\n', "cards_agree"),
    ("a lone CR ends the prompt", '| if . == "" then . else . + "." end)', ")", "cards_agree"),
    ("a task not over is ended", '(if $ids != [] then', "(if true then", "cards_agree"),
    ("the end of a task is forgotten", 'then "\\n\\n" + $over else', 'then "" else', "cards_agree"),
    ("the prompt is kept beside the event", 'local input prompt="" ', 'local input prompt=$prompt ', "cards_agree"),
    ("a kept event is taken to have happened when it is applied", '--argjson now "$now" --argjson us', '--argjson now "$EPOCHSECONDS" --argjson us', "cards_agree"),
    ("a late event dates the write", "([$wall, ($was.written_at", "([$now, ($was.written_at", "written_when"),
    ("a late prompt begins no turn", 'elif $event == "UserPromptSubmit" and ($was.reply.at // 0) <= $now then', "elif false then", "late_prompt"),
    ("a prompt before its start is an old one", 'elif $event == "UserPromptSubmit" and $was.state_us == $was.begun_us', 'elif false and $was.state_us == $was.begun_us', "start_and_prompt"),
    ("any prompt before a start is its own", "and ($was.begun_us // 0) - $us < 1000000 then []", "then []", "start_and_prompt"),
    ("a card with no start takes any prompt", " and $was.begun_us != null and", " and", "older_card"),
    ("another writer's state is logged as the event's", ' && $old == *"\\"state_at\\":$now,"* ]] &&', " ]] &&", "day_after_kill"),
    ("the watcher's word outlasts the turn", ' or $by.event == "answered") then\n', ") then\n", "watcher_first"),
    ("a line the day log lacks stays out", '    [[ $old == *"\\"state_us\\":$((10#$stamp)),"* && ', "    [[ -z x && ", "day_after_kill"),
    ("a line is written twice", 'grep -qsxF -- "$line" "${KLEPSYDRA_DIR:-}"/history/hook-* ||', "false ||", "ended_between"),
    ("others' events are not applied", "      (( REPLY < $4 )) || continue\n", "      continue\n", "next_event"),
    ("its own session's wait their turn too", "    if [[ $sid == \"$2\" ]]; then\n", "    if false; then\n", "own_first"),
    ("agy waits for others' events", "[[ -z $engine || $engine == claude ]] || others=0", ":", "engine_waits"),
    ("newer events are applied first", "    [[ -z $1 || $at < $1 ]] || continue\n", "", "end_before_gone"),
    ("an applied event stays", '  rm -f -- "${1:?}"\n}', "  :\n}", "cards_agree"),
    ("its own file is not removed", '    [[ -z $kept_file ]] || settle "$kept_file" "$told"\n', "", "got_the_lock"),
    ("an event another hook applied is applied again", "elif [[ -z $kept_file || -e $kept_file ]]; then", "elif true; then", "applied_by_another"),
    ("a session whose end waits is marked gone", '    kept_for "${f%.json}" && continue', "    :", "end_before_gone"),
    ("the pass applies nothing", '  drain_kept "" "" 0 "$(( REPLY + KEPT_OWN_US ))"\n', "", "cards_agree"),
    ("a cut file is applied", '|| [[ ${vals[-1]} != "$KEPT_END" ]]', "", "damaged"),
    ("a file under another name is applied", '[[ $name == "$stamp-$session-"* && ', "[[ ", "damaged"),
    ("a link is followed", "$name =~ $KEPT_RE && -f $f && ! -L $f &&", "$name =~ $KEPT_RE && -f $f &&", "damaged"),
    ("a file being written is removed", "    elif (( age > LOCK_WAIT_S * 1000000 )); then", "    else", "damaged"),
    ("a link for the folder is written through", "  [[ -d $KEPT && ! -L $KEPT ]] || return 1\n", "", "cannot_keep"),
    ("there is no limit", "  (( ${#have[@]} < KEPT_MAX )) || return 1\n", "", "cannot_keep"),
    ("anyone can read it", "    umask 077\n    for v", "    for v", "one_line"),
    ("a tool's words are kept", "(objects | {backgroundTaskId,", "(objects | . + {backgroundTaskId,", "cards_agree"),
    ("what a tool was given is kept", "(objects | {run_in_background,", "(objects | . + {run_in_background,", "cards_agree"),
    ("nothing says it was kept", "      if [[ -n $kept_file ]]; then\n        flog WARN", "      if [[ -n $kept_file ]]; then\n        : WARN", "one_line"),
    ("nothing says it was lost", "        flog ERROR", "        : ERROR", "cannot_keep"),
    ("a busy pass says nothing", '    flog WARN "the fleet lock stayed busy; the next pass', '    : "the fleet lock stayed busy; the next pass', "busy_pass"),
    ("a late subagent's end is forgotten", 'if $event == "SubagentStop" or ($was', 'if false or ($was', "late_agent"),
    ("an overtaken end ends a running agent", """        SessionEnd:?*) heard="" ;;\n""", "", "late_registry"),
    ("an overtaken start drops a finish", """        SessionStart:*'"state":"ended"'*) heard="" ;;\n""", "", "late_registry"),
    ("a kept end is never told", """        SessionEnd:*'"state":"ended"'*) ;;\n""", "", "late_registry"),
    ("a late start names no process", 'keep(["browser"])', 'keep(["browser", "claude"])', "late_agent"),
    ("a late Stop's reply is forgotten", "if ($r.reply.at // 0) > ($was.reply.at // 0) then .", "if false then .", "late"),
    ("a late Stop's turn is not counted", '"ended", "background_listed"', '"ended", "turns", "background_listed"', "late"),
    ("text for an object drops the event", "(($ev.tool_input | objects) // {}) as $in", "($ev.tool_input // {}) as $in", "text"),
    ("text for an object ends the field reader", '(if (.tool_input | type) == "object" then . else .tool_input = {} end)', ".", "text"),
    ("the event goes to this hook's folder", "KEPT_VARS=(KLEPSYDRA_DIR CAST", "KEPT_VARS=(CAST", "another_folder"),
]  # fmt: skip


def text(hook):
    """#116, alone: an event with text where an object belongs still ends the wait."""
    with World(hook) as w:
        begun(w)
        for i, (tool, fields) in enumerate({"Bash": {"tool_input": "text"}, "Agent": {"tool_response": "text"}, "TaskStop": {"tool_input": "text"}}.items()):
            w.fire("PermissionRequest", T + 20 + 2 * i, tool_name=tool)
            w.fire("PostToolUse", T + 21 + 2 * i, tool_name=tool, **fields)
            same(f"{tool} with text", w.card()["state"], "working")
        w.fire("StopFailure", T + 40, error={"type": "x"})
        same("an object for the error's name", w.card()["state"], "error")
        w.fire("UserPromptSubmit", T + 41, prompt=[{"type": "text"}])
        same("a list for the prompt", w.card()["state"], "working")


CASES["text"] = text


def run(name, hook=HOOK):
    try:
        CASES[name](hook)
        return None
    except (Broken, subprocess.SubprocessError, LookupError, TypeError, ValueError, OSError) as e:
        return f"{type(e).__name__}: {e}"


def mutate(pool, mutants):
    source, survived = HOOK.read_text(), 0
    with tempfile.TemporaryDirectory(prefix="kept-mutants-") as tmp:
        runs = []
        for what, old, new, case in mutants:
            if source.count(old) != 1:
                sys.exit(f"mutant {what!r}: its text is in the hook {source.count(old)} times: {old!r}")
            hook = pathlib.Path(tmp) / f"{uuid.uuid4()}.sh"
            hook.write_text(source.replace(old, new))
            runs.append((what, pool.submit(run, case, hook)))
        for what, done in runs:
            broke = done.result()
            survived += broke is None
            print(f"{'killed  ' if broke else 'SURVIVED'} {what}" + (f"  ({broke[:160]})" if broke else ""), flush=True)
    print(f"{len(mutants) - survived} of {len(mutants)} killed")
    return survived


def main():
    isolate.here()
    failures = 0
    # --part=K/N: every Nth case and mutant from the Kth on, so that CI can share them among N machines.
    k, n = next((map(int, a[7:].split("/")) for a in sys.argv[1:] if a.startswith("--part=")), (1, 1))
    if not 1 <= k <= n:
        sys.exit(f"no such part: {k}/{n}")
    names = [a for a in sys.argv[1:] if not a.startswith("-")] or list(CASES)[k - 1 :: n]
    if unknown := set(names) - CASES.keys():
        sys.exit(f"no such case: {', '.join(sorted(unknown))}")
    with concurrent.futures.ThreadPoolExecutor(min(2, os.cpu_count() or 1)) as pool:
        for name, broke in zip(names, pool.map(run, names), strict=True):
            failures += broke is not None
            print(f"{'FAIL' if broke else 'ok  '} {name}" + (f": {broke}" if broke else ""), flush=True)
        if "--mutate" in sys.argv and not failures:
            failures = mutate(pool, MUTANTS[k - 1 :: n])
    return failures


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
