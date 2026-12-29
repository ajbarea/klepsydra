#!/usr/bin/env python3
"""The agent card says only what the guard does (#1011): each command it promises passes, a refused
one of each kind is refused under its rule, and the file the hook prints is the card as built now."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import agent_card  # noqa: E402
from test_guard import make_home  # noqa: E402


def hook_prints(text) -> list[str]:
    """What the start hook gives an agent: the card at the two start events, and nothing, with no
    error, at another event, on no JSON, or without its card."""
    fails = []
    with tempfile.TemporaryDirectory() as d:
        hook = Path(shutil.copy(agent_card.CARD.with_suffix(".sh"), d))

        def run(said):
            r = subprocess.run(["bash", str(hook)], input=said, capture_output=True, text=True, timeout=30)
            return r.returncode, r.stdout, r.stderr

        def start(event):
            return json.dumps({"hook_event_name": event, "session_id": "s"})

        if (got := run(start("SessionStart"))) != (0, "", ""):
            fails.append(f"the hook without its card: {got}")
        hook.with_suffix(".md").write_text(text, encoding="utf-8")
        for event in ("SessionStart", "SubagentStart"):
            code, out, err = run(start(event))
            want = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}
            if code or err or json.loads(out or "null") != want:
                fails.append(f"the hook at {event}: exit {code}, {out[:80]!r} {err[:80]!r}")
        for said in (start("PreToolUse"), "not json", ""):
            if (got := run(said)) != (0, "", ""):
                fails.append(f"the hook on {said[:40]!r}: {got}")
    return fails


def main() -> int:
    g = agent_card.load_guard()
    fails = []
    home = make_home()
    try:
        def judge(cmd, cwd):
            v = g.decide(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(home / cwd)}), str(home))
            return v and v[0]

        for row in agent_card.table(g):
            for cmd, cwd in row["pass"]:
                if got := judge(cmd, cwd):
                    fails.append(f"the card promises a command the guard refuses ({got}): {cmd!r} in ~/{cwd}")
            for cmd, cwd, rule in row["refuse"]:
                if (got := judge(cmd, cwd)) != rule:
                    fails.append(f"the card warns of a command the guard does not refuse as {rule} (got {got}): {cmd!r} in ~/{cwd}")
            # A command the line spells out is a promise, so the guard judges it as written, in each
            # folder the line's examples run in; one it names to warn of stands in a refused example.
            folders = sorted({agent_card.OTHER, *(cwd for _, cwd in row["pass"])})
            for said in re.findall(r"`([^`]+)`", row["say"]):
                if said in row.get("never", ()):
                    if not any(said in cmd for cmd, *_ in row["refuse"]):
                        fails.append(f"the card warns of a command no refused example holds: {said!r}")
                    continue
                for cwd in folders:
                    if got := judge(said, cwd):
                        fails.append(f"the card spells out a command the guard refuses ({got}): {said!r} in ~/{cwd}")
            if not row["refuse"]:
                fails.append(f"a row with no refused example: {row['say'][:60]}")
        if got := judge(agent_card.MISFIRE, agent_card.OTHER):
            fails.append(f"the card's last line names a command the guard refuses ({got})")
    finally:
        shutil.rmtree(home)
    text = agent_card.card(g)
    if len(text) > agent_card.MAX_CHARS:
        fails.append(f"the card has {len(text)} characters, over {agent_card.MAX_CHARS}")
    if left := re.findall(r"/home/\w+", text):
        fails.append(f"the card names a home folder: {left}")
    if not agent_card.CARD.is_file() or agent_card.CARD.read_text(encoding="utf-8") != text:
        fails.append("hooks/klepsydra-agent-card.md is not the card as built now: python3 -I fleet/guard/agent_card.py --write")
    fails += hook_prints(text)
    for f in fails:
        print(f"FAIL {f}")
    print(f"agent card: {'FAILED ' + str(len(fails)) if fails else 'ok'}, {len(text)} characters")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
