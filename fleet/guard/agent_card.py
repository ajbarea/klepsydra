#!/usr/bin/env python3
"""The agent card: the command forms the fleet guard passes, told to each agent before its first call (#1011).

  python3 -I fleet/guard/agent_card.py           print the card
  python3 -I fleet/guard/agent_card.py --write   write it to hooks/klepsydra-agent-card.md

One row a kind of refusal that made up at least 2% of a week's, most frequent first. A command the
guard names as the way out stands in the card as the guard writes it. test_agent_card.py judges each
row's examples with the guard, so a rule that changes fails there until its row changes too.
hooks/klepsydra-agent-card.sh prints the written file at SessionStart and SubagentStart."""

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CARD = HERE.parent.parent / "hooks" / "klepsydra-agent-card.md"
MAX_CHARS = 3000  # Claude Code takes 10,000 of additionalContext; an agent reads this one each time

MAIN_DIR, OTHER = "ajsoftworks/klepsydra", "ajsoftworks/other"  # where the examples run, from the home folder


def load_guard():
    """fleet_guard.py beside this file (python -I leaves its folder off the path)."""
    sys.path.insert(0, str(HERE))
    spec = importlib.util.spec_from_file_location("fleet_guard", HERE / "fleet_guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def table(g) -> list[dict]:
    """The card's rows: what a line says, commands it promises pass, and one of the kind that is
    refused, each with its folder; the refused one with its rule. "never": what a line names only
    to warn of it; every other thing it spells out is a promise."""
    return [
        {
            "say": f"Read lines: the Read tool, or `{g.READ_LINES[2]}` with the numbers written in. For a script that must hold a variable, `sed --sandbox \"s/^/$r: /\"`.",
            "pass": [(g.READ_LINES[2], MAIN_DIR), ('f=/tmp/a.py; sed -n 1,40p "$f"', OTHER), ('sed --sandbox "s/^/$r: /" /tmp/a.txt', OTHER), ('git log | sed --sandbox "s/^/$r: /"', OTHER)],
            "refuse": [('git log | sed "s/^/$r: /"', OTHER, "malformed")],
        },
        {
            "say": f"The main checkout `{g.MAIN}` only follows main: read there, never write or run tests. Work in a worktree: `{g.CHANGE[2]}`. Update it with `{g.UPDATE_MAIN[2]}`.",
            "never": [g.MAIN],  # (to write in)
            "pass": [(g.CHANGE[2], OTHER), (g.UPDATE_MAIN[2], OTHER), (f"cat {g.MAIN}/fleet/cap.sh", OTHER), ("git log --oneline -3", MAIN_DIR)],
            "refuse": [(f"echo x > {g.MAIN}/fleet/cap.sh", OTHER, "protected"), ("git checkout -b x", MAIN_DIR, "protected"), ("fleet heavy make test", MAIN_DIR, "protected")],
        },
        {
            "say": "Name folders and programs in full: `git -C /full/path status`, `python3 /full/path/x.py`. A write is refused when its folder is known only at run time, and so is a program held in a variable the command does not set. A loop's variable counts as unknown for both.",
            "pass": [
                ("git -C /full/path status", OTHER), ("python3 /full/path/x.py", OTHER), ("git -C ~/ajsoftworks/klepsydra/.claude/worktrees/w status -sb", OTHER),
                ("P=python3; $P /tmp/x.py", OTHER), ('git -C "$(cat where)" status', OTHER),
            ],
            "refuse": [
                ('cd "$(cat where)" && echo x > a.md', OTHER, "protected"), ('"$TOOL" --version', OTHER, "launch"),
                ("for p in python3 python3.12; do $p --version; done", OTHER, "launch"), ("for d in /tmp/a /tmp/b; do cd $d && echo x > a; done", OTHER, "protected"),
            ],
        },
        {
            "say": "Run git without `GIT_DIR`, `GIT_CONFIG*` or `HOME` set in front of it.",
            "pass": [("git -C ~/ajsoftworks/klepsydra fetch -q origin", OTHER)],
            "refuse": [("GIT_CONFIG_GLOBAL=/dev/null git fetch", MAIN_DIR, "protected")],
        },
        {
            "say": "A whole test suite, or tests on more than 2 workers, goes through the heavy pool: `fleet heavy make test`. A few named test files need no slot.",
            "pass": [("fleet heavy make test", OTHER), ("fleet heavy uv run pytest", OTHER), ("uv run pytest tests/test_a.py", OTHER)],
            "refuse": [("uv run pytest", OTHER, "heavy")],
        },
        {
            "say": "Wait for a pull request's CI with `fleet pr-wait N --repo OWNER/REPO` in the background (`gh pr checks --watch` can end before the test jobs are listed), never with a loop around `gh pr view` or `gh pr checks`.",
            "never": ["gh pr view", "gh pr checks"],  # (in a loop)
            "pass": [("fleet pr-wait N --repo OWNER/REPO", OTHER), ("fleet pr-wait 7 --repo o/r", MAIN_DIR), ("gh pr checks N --repo OWNER/REPO --watch", OTHER)],
            "refuse": [("until gh pr checks 7; do sleep 30; done", OTHER, "poll"), ("while sleep 60; do gh pr view 7 --json state; done", OTHER, "poll")],
        },
        {
            "say": "Tell another session something with `fleet send PANE 'TEXT'`, never tmux send-keys. For a test, use a tmux server of your own: `tmux -L NAME`.",
            "pass": [("fleet send PANE 'TEXT'", OTHER), ("fleet send %3 'TEXT'", OTHER), ("tmux -L NAME new-session -d -s a", OTHER)],
            "refuse": [("tmux send-keys -t %3 hello Enter", OTHER, "send")],
        },
        {
            "say": "Do not start `claude` from a command: ask the orchestrator for a worker.",
            "never": ["claude"],
            "pass": [],
            "refuse": [("claude 'fix the bug'", OTHER, "launch")],
        },
    ]


# Rules of the phylax plugin (ajbarea/techne), which this guard cannot judge.
PHYLAX = [
    "Give any wait loop a limit: `timeout 300 bash -c 'until TEST; do sleep 5; done'`.",
    "Find a process with `pgrep -x NAME` or `ps -eo pid,args`: `pgrep -f` and `pkill -f` match their own command line.",
    "Commits and pull requests carry no AI attribution lines or session links.",
]

HEAD = "How to run commands on this PC. Guards check every Bash call before it runs; these forms pass the first time."
MISFIRE = "fleet guard misfire ID 'why'"
FOOT = (
    "If a call is refused, use the way the message names; do not send the same shape again. "
    f"If a refusal is wrong, run `{MISFIRE}` with the id it shows, so the guard gets fixed."
)


def card(g) -> str:
    lines = [r["say"] for r in table(g)] + PHYLAX
    return f"{HEAD}\n\n" + "\n".join(f"- {x}" for x in lines) + f"\n\n{FOOT}\n"


def main() -> int:
    text = card(load_guard())
    if sys.argv[1:] == ["--write"]:
        CARD.write_text(text, encoding="utf-8")
    elif sys.argv[1:]:
        print(__doc__, file=sys.stderr)
        return 2
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
