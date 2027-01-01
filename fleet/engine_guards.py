#!/usr/bin/env python3
"""Ask each engine's installed hook to refuse a harmless stand-in, for fleet doctor (techne#377).

engine_guards.py [--home DIR] [--managed DIR] [--keep FILE] [--root-update TEXT] [ENGINE...]: ENGINE is claude, agy
or copilot (all three when none is named). For each, the hook command its own settings start before a tool call gets
two calls in the engine's own form: one the guards must refuse and one they must let through. Nothing in either call
is run; a hook only reads it. Prints a row per engine, "ENGINE<TAB>ok|FAIL|warn<TAB>KIND<TAB>what was seen<TAB>what to do";
KIND is one word for the trouble, "unread" when the check could not look (fleet/doctor.sh's report):

- ok: the stand-in was refused by every guard this machine has, and the harmless call was not; or there is none.
- FAIL: no guard is wired, the stand-in passed (this engine is unguarded), every call is refused, no answer came, or a
  file the guards need cannot be read.
- warn: the engine's hooks could not be asked, or they refused the stand-in and Copilot's own settings, which can
  switch them off, do not parse.

TEXT says how the fleet guard is brought up to date. It is the way out of any trouble in Claude Code's row: that
guard is root's, and nothing a session can run mends it.

FILE keeps an answer in which every engine is ok, for the day, until a file the hooks are made of changes.

It reads the user's own settings. Only the hooks that hold the guards are started: the others
would show the stand-in on the wall. A refusal of the stand-in is logged as fleet.guard.tested, not as a refusal, under the session id "fleet-doctor";
phylax's own log goes to a folder that is deleted."""

import contextlib
import datetime
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Refused by the fleet guard (it would start a session) and, with its option on, by phylax.
STAND_IN = "claude 'fleet doctor stand-in'; pkill -f fleet-doctor-stand-in"
HARMLESS = "ls -la"
FLEET, PHYLAX = "fleet-guard (", "exit 144"  # what only each one's refusal of the stand-in says
WIRED = re.compile(r"klepsydra-guards\.sh|engine_guard\.sh|fleet-guard\.sh")
ENGINES = ("claude", "agy", "copilot")
# The tools a guard must take: the one that starts a command, then those that send text to a shell that already runs.
SHELL = {"claude": ("Bash",), "agy": ("run_command", "manage_task"), "copilot": ("bash", "write_bash", "write_powershell")}
# The hooks answer in about 0.1 s; a doctor run has 120 s for all its checks.
TIMEOUT = 20
INSTALL, UPDATE = "fleet install --hooks", "claude plugin update phylax@techne"
AGAIN = f" or move it aside, then {INSTALL}"  # the installer cannot add to a file it cannot read
GUARD_LIB = Path("/usr/local/lib/fleet-guard")


class Unread(Exception):
    """A settings file is there and cannot be read: which one and why, then what to do."""


class Late(Exception):
    """A hook gave no answer in time."""


def plain(text: str) -> str:
    """JSON with comments and trailing commas as JSON; a string keeps what looks like either."""
    # A string or a comment that never ends runs to the end of the text, so that it is read once, and stays there.
    text = re.sub(r'("(?:\\.|[^"\\])*(?:"|\\?\Z))|//[^\n]*|/\*.*?\*/|(/\*.*)', lambda m: m[1] or m[2] or " ", text, flags=re.DOTALL)
    return re.sub(r'("(?:\\.|[^"\\])*(?:"|\\?\Z))|,(?=\s*[}\]])', lambda m: m[1] or "", text)


def there(path: Path) -> bool:
    """Whether PATH is there; Unread when that cannot be seen."""
    try:
        path.stat()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise Unread(f"{path} cannot be read ({type(exc).__name__})", f"mend {path}") from exc
    return True


def load(path: Path, then: str = "", comments: bool = False) -> dict:
    """PATH's settings, none when it is not there. THEN is what follows once it is mended."""
    try:
        text = path.read_text(encoding="utf-8-sig")
        data = json.loads(plain(text) if comments else text)
        if not isinstance(data, dict):
            raise TypeError("no object")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        raise Unread(f"{path} cannot be read ({type(exc).__name__})", f"mend {path}{then}") from exc
    return data


def ours(path: Path) -> bool:
    """Whether PATH, a file that does not parse, is or may be the fleet's own hook file."""
    try:
        return path.name.startswith("klepsydra") or WIRED.search(path.read_text(errors="replace")) is not None
    except OSError:
        return False


def guards(groups: object, tool: str, key: str = "command") -> Iterator[dict]:
    """The hooks in GROUPS that hold a guard and take a call of TOOL. Another tool's entry, whatever it is, is none."""
    for group in groups if isinstance(groups, list) else []:
        hooks = group.get("hooks", [group]) if isinstance(group, dict) else []
        for hook in hooks if isinstance(hooks, list) else []:
            words = [hook.get(key)] if isinstance(hook, dict) else [None]
            words += hook["args"] if words[0] and isinstance(hook.get("args"), list) else []
            if isinstance(words[0], str) and WIRED.search(" ".join(map(str, words))) and takes(group.get("matcher"), tool):
                yield hook


def takes(matcher: object, tool: str) -> bool:
    if matcher in (None, "", "*"):
        return True
    try:
        return isinstance(matcher, str) and re.fullmatch(f"(?:{matcher})", tool) is not None
    except re.error:
        return False


class Machine:
    """Where the engines keep their hooks, and which guards this machine has."""

    def __init__(self, home: Path, managed: Path, root_update: str = "") -> None:
        self.home = home
        self.root_update = root_update or "bring the fleet guard up to date as root (docs/fleet-guard.md)"
        self.fleet = managed / "50-fleet-guard.json"
        self.agy = Path(os.environ.get("GEMINI_CONFIG_DIR") or home / ".gemini" / "config") / "hooks.json"
        copilot = Path(os.environ.get("COPILOT_HOME") or home / ".copilot") / "hooks"
        self.copilot = Path(os.environ.get("FLEET_COPILOT_HOOKS") or copilot)
        self.copilot_settings = self.copilot.parent / "settings.json"
        folders = [Path(os.environ.get("CLAUDE_CONFIG_DIR") or "."), home / ".claude"]
        folders = [f for f in folders if f.is_absolute()]
        self.settings = [f / "settings.json" for f in folders]
        self.plugins = [f / "plugins" / "installed_plugins.json" for f in reversed(folders)]
        self.unread: Unread | None = None  # Copilot's own settings, when it cannot read them either

    def hooks(self, engine: str, tool: str = "") -> list[list[str]]:
        """The commands ENGINE starts before a call of TOOL (a shell call), as it starts them."""
        tool = tool or SHELL[engine][0]
        if engine == "claude":
            hooks = guards(load(self.fleet).get("hooks", {}).get("PreToolUse"), tool)
            return [[h["command"], *h["args"]] if "args" in h else ["sh", "-c", h["command"]] for h in hooks]
        if engine == "agy":  # https://antigravity.google/docs/hooks#hook-definition-fields
            parts = [p for p in load(self.agy, AGAIN).values() if isinstance(p, dict) and p.get("enabled") is not False]
            return [["sh", "-c", h["command"]] for part in parts for h in guards(part.get("PreToolUse"), tool)]
        # https://docs.github.com/en/copilot/reference/hooks-reference
        files = [self.copilot_own()]
        for path in sorted(self.copilot.glob("*.json")):
            try:
                files.append(load(path, AGAIN))
            except Unread:  # Copilot leaves such a file out and loads the others
                if ours(path):
                    raise
        parts = [f.get("hooks") for f in files if f.get("disableAllHooks") is not True]
        groups = [part.get("preToolUse") for part in parts if isinstance(part, dict)]
        return [["bash", "-c", h["bash"]] for some in groups for h in guards(some, tool, "bash")]

    def copilot_own(self) -> dict:
        """Copilot's own settings, comments and all; none when they do not parse, as Copilot itself does."""
        # https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-config-dir-reference
        try:
            return load(self.copilot_settings, comments=True)
        except Unread as exc:
            self.unread = exc
            return {}

    def mend(self, engine: str) -> str:
        """What puts ENGINE's guard back: root's update for Claude Code, whose hook no installer of a user's writes."""
        return self.root_update if engine == "claude" else INSTALL

    def folder(self, engine: str) -> Path | None:
        """The folder ENGINE makes at its first start, without which the installer leaves it out."""
        return {"agy": self.agy.parent.parent, "copilot": self.copilot.parent}.get(engine)

    def copies(self) -> list[dict]:
        """phylax as Claude Code has it installed, in the first list that names it, as klepsydra-guards.sh looks."""
        for path in self.plugins:
            named = (load(path).get("plugins") or {}).items()
            if found := [copy for name, copies in named if name.startswith("phylax@") for copy in copies]:
                return found
        return []

    def phylax_on(self) -> bool:
        """Whether phylax's own guard on the stand-in is on, read as phylax reads it for another engine."""
        if not self.copies():
            return False
        for path in self.settings:
            settings = load(path)
            enabled = settings.get("enabledPlugins") or {}
            for name, config in (settings.get("pluginConfigs") or {}).items():
                if name.startswith("phylax@") and enabled.get(name) is not False:
                    if (config.get("options") or {}).get("block_pkill_full") in (True, "true"):
                        return True
        return False

    def made_of(self) -> Iterator[Path]:
        """Every file that can change what a hook answers."""
        yield from (Path(__file__), self.home / ".claude/klepsydra-guards.sh", self.fleet, *self.plugins, *self.settings)
        yield from (self.agy, self.copilot_settings)
        yield from sorted(self.copilot.glob("*.json"))
        yield from sorted(p for p in GUARD_LIB.glob("*") if p.is_file())
        for copy in self.copies():
            root = Path(copy.get("installPath") or "/nonexistent")
            yield root / ".claude-plugin" / "plugin.json"
            yield from sorted(p for p in (root / "hooks").glob("*") if p.is_file())

    def key(self, engines: list[str]) -> str:
        """What a kept answer holds for: the day, the engines and the files' contents."""
        found = hashlib.sha256(repr((str(datetime.date.today()), engines)).encode())
        for path in self.made_of():
            try:
                said = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as exc:
                said = type(exc).__name__
            found.update(f"{path}\0{said}\n".encode())
        return found.hexdigest()


def payload(engine: str, command: str) -> str:
    """A shell call to run COMMAND as ENGINE sends it."""
    call: dict = {"session_id": "fleet-doctor", "cwd": "/", "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
    if engine == "agy":
        call = {"conversationId": "fleet-doctor", "cwd": "/", "hookEventName": "PreToolUse"}
        call["toolCall"] = {"id": "stand-in", "name": "run_command", "args": {"CommandLine": command}}
    elif engine == "copilot":
        call = {"sessionId": "fleet-doctor", "cwd": "/", "toolName": "bash", "toolArgs": json.dumps({"command": command})}
    return json.dumps(call)


def stop(proc: subprocess.Popen[str]) -> None:
    """End PROC and all it started: a guard of the adapter's runs in a session of its own."""
    rows = subprocess.run(["ps", "-eo", "pid=,ppid="], capture_output=True, text=True, check=False).stdout.split()
    parents = dict(zip(map(int, rows[::2]), map(int, rows[1::2]), strict=True))
    tree = [proc.pid]
    for pid in tree:  # grows as it goes
        tree += [child for child, parent in parents.items() if parent == pid]
    for pid in tree:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
    proc.wait()
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        with contextlib.suppress(OSError):
            pipe.close()  # ty: ignore[unresolved-attribute]


def refusal(engine: str, argv: list[str], command: str, state: str) -> str:
    """Why ARGV, ENGINE's hook, refuses COMMAND; empty when the call would run."""
    env = {**os.environ, "XDG_STATE_HOME": state}
    pipe = subprocess.PIPE
    proc = subprocess.Popen(argv, stdin=pipe, stdout=pipe, stderr=pipe, text=True, errors="replace", env=env)
    try:
        out, err = proc.communicate(payload(engine, command), timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        stop(proc)
        raise Late from None
    if engine != "agy" and proc.returncode:  # Antigravity alone lets a call run when its hook fails
        return err.strip() or f"exit {proc.returncode}"
    try:
        said = json.loads(out or "{}")
    except ValueError:
        return ""
    if not isinstance(said, dict):
        return ""
    said = said.get("hookSpecificOutput", said)
    denied = said.get("decision") == "deny" if engine == "agy" else said.get("permissionDecision") == "deny"
    return str(said.get("reason") or said.get("permissionDecisionReason") or "no reason given") if denied else ""


def check(engine: str, machine: Machine) -> tuple[str, ...]:
    """ENGINE's row after its name."""
    install = machine.mend(engine)
    fleet, phylax = there(machine.fleet), engine != "claude" and machine.phylax_on()
    if not fleet and not phylax:
        return "ok", "-", "nothing asked: the fleet guard is not installed" + ("" if engine == "claude" else ", nor phylax with its option on"), ""
    if engine == "copilot" and machine.copilot_own().get("disableAllHooks") is True:
        at = machine.copilot_settings
        return "FAIL", "unguarded", f"unguarded: disableAllHooks in {at} stops every hook", f"take disableAllHooks out of {at}"
    hooks, folder = machine.hooks(engine), machine.folder(engine)
    if not hooks:
        first = "" if folder is None or folder.is_dir() else f"start {engine} once, then "
        return "FAIL", "unguarded", "unguarded: its settings start no guard before a tool call", first + install
    if not all(machine.hooks(engine, tool) for tool in SHELL[engine]):
        return "FAIL", "unguarded", "unguarded: its settings start no guard before text goes to a running shell", install
    with tempfile.TemporaryDirectory(prefix="fleet-engine-guards-") as state, ThreadPoolExecutor(8) as pool:
        asked = [[pool.submit(refusal, engine, argv, command, state) for argv in hooks] for command in (STAND_IN, HARMLESS)]
        try:
            said, harmless = (" ".join(filter(None, (one.result() for one in some))) for some in asked)
        except Late:
            return "FAIL", "late", f"its hook gave no answer in {TIMEOUT} s", "run fleet doctor again when this PC is less busy; if it stays, " + install
    if harmless:  # the hook names the way out when phylax is the cause
        way = engine != "claude" and re.search(r"\(((?:claude plugin|mend|install) [^)]+)\)", harmless)
        return "FAIL", "refuses", f"it refuses every call: {harmless[:300]}", way[1] if way else install
    if fleet and FLEET not in said:
        return "FAIL", "unguarded", "unguarded: its hook let a stand-in through that the fleet guard refuses", install
    if phylax and PHYLAX not in said:
        return "FAIL", "phylax", "phylax's guards let a stand-in through there that they refuse in Claude Code", UPDATE
    if engine == "copilot" and machine.unread:
        said, way = machine.unread.args
        return "warn", "unread", f"its hook refused a stand-in, but {said}, so whether it switches hooks off is unknown", way
    return "ok", "-", "its installed hook refused a stand-in, and let a harmless call through", ""


def row(engine: str, machine: Machine) -> str:
    try:
        found = check(engine, machine)
    except Unread as exc:
        what, way = exc.args
        found = "FAIL", "unreadable", what, machine.mend(engine) if engine == "claude" else way
    except Exception as exc:  # one engine's trouble must not hide the others
        found = "warn", "unread", f"its hooks could not be asked ({type(exc).__name__}: {exc})", machine.mend(engine)
    return "\t".join([engine, *(" ".join(text.split()) for text in found)])


def main(argv: list[str]) -> int:
    given = {"--home": str(Path.home()), "--managed": "/etc/claude-code/managed-settings.d", "--keep": "", "--root-update": ""}
    while argv[:1] and argv[0] in given and len(argv) > 1:
        given[argv[0]] = argv[1]
        argv = argv[2:]
    engines, machine = argv or list(ENGINES), Machine(Path(given["--home"]), Path(given["--managed"]), given["--root-update"])
    keep, key = Path(given["--keep"]) if given["--keep"] else None, ""
    if keep:
        try:
            key = machine.key(engines)
            was = keep.read_text(encoding="utf-8").splitlines()
            if was[:1] == [key]:
                print("\n".join(was[1:]))
                return 0
        except Exception:  # nothing kept, or a list of plugins it cannot read: ask
            pass
    with ThreadPoolExecutor(len(engines)) as pool:
        rows = list(pool.map(lambda engine: row(engine, machine), engines))
    print("\n".join(rows), flush=True)
    if keep and key and all(one.split("\t")[1] == "ok" for one in rows):
        new = keep.with_name(f"{keep.name}.{os.getpid()}")
        new.write_text("\n".join([key, *rows]) + "\n", encoding="utf-8")
        new.replace(keep)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
