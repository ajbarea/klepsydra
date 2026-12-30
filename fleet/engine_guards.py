#!/usr/bin/env python3
"""Ask each engine's installed hook to refuse a harmless stand-in, for fleet doctor (techne#377).

engine_guards.py [--home DIR] [--managed DIR] [ENGINE...]: ENGINE is claude, agy or copilot (all three when none
is named). For each, the hook
command its own settings start before a tool call gets two calls in the engine's own form: one the guards must
refuse and one they must let through. Nothing in either call is run; a hook only reads it. Prints a row per
engine, "ENGINE<TAB>ok|FAIL|warn<TAB>what was seen<TAB>what to do":

- ok: the stand-in was refused and the harmless call was not; or the fleet guard is not on this machine.
- FAIL: no guard is wired, the stand-in passed (this engine is unguarded), or every call is refused.
- warn: the settings cannot be read.

Only the hooks that hold the guards are started: the others would show the stand-in on the wall. A refusal is
logged like any other, under the session id "fleet-doctor"; phylax's own log goes to a folder that is deleted."""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

# Refused by the fleet guard (it would start a session) and, with its option on, by phylax.
STAND_IN = "claude 'fleet doctor stand-in'; pkill -f fleet-doctor-stand-in"
HARMLESS = "ls -la"
FLEET, PHYLAX = "fleet-guard (", "exit 144"  # what only each one's refusal of the stand-in says
WIRED = re.compile(r"klepsydra-guards\.sh|engine_guard\.sh|fleet-guard\.sh")
ENGINES = ("claude", "agy", "copilot")
TIMEOUT = 20
INSTALL = "fleet install --hooks"


class Unread(Exception):
    """A settings file is there and cannot be read."""


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise Unread(f"{path} cannot be read ({type(exc).__name__})") from exc
    return data if isinstance(data, dict) else {}


def takes(matcher: object, tool: str) -> bool:
    if matcher in (None, "", "*"):
        return True
    return isinstance(matcher, str) and re.fullmatch(f"(?:{matcher})", tool) is not None


def claude_hooks(managed: Path) -> list[list[str]]:
    groups = load(managed / "50-fleet-guard.json").get("hooks", {}).get("PreToolUse", [])
    hooks = [h for g in groups if takes(g.get("matcher"), "Bash") for h in g["hooks"]]
    return [[h["command"], *h["args"]] if "args" in h else ["sh", "-c", h["command"]] for h in hooks]


def agy_hooks(home: Path) -> list[list[str]]:
    config = Path(os.environ.get("GEMINI_CONFIG_DIR") or home / ".gemini" / "config")
    groups = [g for part in load(config / "hooks.json").values() if isinstance(part, dict) for g in part.get("PreToolUse", [])]
    return [["sh", "-c", h["command"]] for g in groups if takes(g.get("matcher"), "run_command") for h in g.get("hooks", [])]


def copilot_hooks(home: Path) -> list[list[str]]:
    folder = os.environ.get("FLEET_COPILOT_HOOKS") or Path(os.environ.get("COPILOT_HOME") or home / ".copilot") / "hooks"
    hooks = [h for path in sorted(Path(folder).glob("*.json")) for h in load(path).get("hooks", {}).get("preToolUse", [])]
    return [["bash", "-c", h["bash"]] for h in hooks if h.get("bash") and takes(h.get("matcher"), "bash")]


def payload(engine: str, command: str) -> str:
    """A shell call to run COMMAND as ENGINE sends it."""
    call: dict = {"session_id": "fleet-doctor", "cwd": "/", "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
    if engine == "agy":
        call = {"conversationId": "fleet-doctor", "cwd": "/", "hookEventName": "PreToolUse"}
        call["toolCall"] = {"id": "stand-in", "name": "run_command", "args": {"CommandLine": command}}
    elif engine == "copilot":
        call = {"sessionId": "fleet-doctor", "cwd": "/", "toolName": "bash", "toolArgs": json.dumps({"command": command})}
    return json.dumps(call)


def refusal(engine: str, argv: list[str], command: str, state: str) -> str:
    """Why ARGV, ENGINE's hook, refuses COMMAND; empty when the call would run."""
    env = {**os.environ, "XDG_STATE_HOME": state}
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, start_new_session=True)
    try:
        out, err = proc.communicate(payload(engine, command), timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        # Claude Code's entry blocks then; the other engines let the call run
        # (https://docs.github.com/en/copilot/reference/hooks-reference, https://antigravity.google/docs/hooks).
        return "" if engine != "claude" else f"no answer in {TIMEOUT} s"
    if engine != "agy" and proc.returncode:  # Antigravity alone lets a call run when its hook fails
        return err.strip() or f"exit {proc.returncode}"
    try:
        said = json.loads(out or "{}")
    except ValueError:
        return ""
    said = said.get("hookSpecificOutput", said)
    denied = said.get("decision") == "deny" if engine == "agy" else said.get("permissionDecision") == "deny"
    return str(said.get("reason") or said.get("permissionDecisionReason") or "no reason given") if denied else ""


def phylax_on(home: Path) -> bool:
    """Whether phylax's own guard on the stand-in is switched on in Claude Code."""
    plugins = load(home / ".claude" / "settings.json").get("pluginConfigs") or {}
    return any(name.startswith("phylax@") and (config.get("options") or {}).get("block_pkill_full") is True for name, config in plugins.items())


def check(engine: str, home: Path, managed: Path) -> tuple[str, str, str]:
    if not (managed / "50-fleet-guard.json").exists():
        return "ok", "the fleet guard is not on this machine", ""
    found = {"claude": lambda: claude_hooks(managed), "agy": lambda: agy_hooks(home), "copilot": lambda: copilot_hooks(home)}[engine]()
    guards = [argv for argv in found if WIRED.search(" ".join(argv))]
    if not guards:
        return "FAIL", "unguarded: its settings start no guard before a tool call", INSTALL
    with tempfile.TemporaryDirectory(prefix="fleet-engine-guards-") as state:
        why = [refusal(engine, argv, STAND_IN, state) for argv in guards]
        harmless = next(filter(None, (refusal(engine, argv, HARMLESS, state) for argv in guards)), "")
    said = " ".join(why)
    if harmless:
        return "FAIL", f"it refuses every call: {harmless[:300]}", INSTALL
    if FLEET not in said:
        return "FAIL", "unguarded: its hook let a stand-in through that the fleet guard refuses", INSTALL
    if engine != "claude" and phylax_on(home) and PHYLAX not in said:
        return "FAIL", "its hook runs the fleet guard, and phylax's guards let a stand-in through that they refuse", "claude plugin update phylax@techne"
    return "ok", "its installed hook refused a stand-in, and let a harmless call through", ""


def main(argv: list[str]) -> int:
    home, managed = Path.home(), Path("/etc/claude-code/managed-settings.d")
    while argv[:1] in (["--home"], ["--managed"]) and len(argv) > 1:
        if argv[0] == "--home":
            home = Path(argv[1])
        else:
            managed = Path(argv[1])
        argv = argv[2:]
    for engine in argv or ENGINES:
        try:
            row = check(engine, home, managed)
        except Unread as exc:
            row = "warn", str(exc), INSTALL
        except (OSError, KeyError, TypeError, AttributeError, re.error) as exc:
            row = "warn", f"its hooks could not be asked ({type(exc).__name__}: {exc})", INSTALL
        print("\t".join([engine, *(" ".join(text.split()) for text in row)]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
