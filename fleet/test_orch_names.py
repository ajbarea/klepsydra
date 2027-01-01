"""No text the fleet ships names the orchestrator by a character (klepsydra#451): each theme gives
that role another one, so a message says "the orchestrator".

Every line of fleet/ and hooks/ counts, comments too, since `fleet help` and each usage text are
comments. ALLOWED holds what has to know a name: the values kept in files and the old forms that
readers still take. A line it no longer matches fails as well, so the list cannot outlive its reason.

Run: python3 -I fleet/test_orch_names.py"""

import json
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE / "tests"))
import isolate  # noqa: E402

isolate.here()
ROOT = HERE.parent
VOICES = ("am_michael", "bf_emma")  # the two the orchestrator speaks in (hooks/klepsydra-fleet.sh)
SHIPPED = {"", ".sh", ".py", ".md", ".jq", ".json"}
# "Max" is a character of one theme and a word of plans and effort levels: no name to look for.
WORDS = {"Max"}
# A quoted text on a line that prints or logs one: there the kept values are names as well.
SAYS = re.compile(r"\b(?:echo|printf|err|die|fail|report|flog|ilog|print)\b.*?([\"'].*)")
VALUE = re.compile(r"(?<![$\w./-])(?:heph|athena|hephaestus)(?![\w./-])")

# File, a part of the line, and why it may stay.
ALLOWED = [
    ("fleet/install.sh", "state file, HEPH.md until #451", "the move"),
    ("fleet/install.sh", "HEPH.md stays as a link to it", "the move"),
    ("fleet/launch.sh", "athena|Athena) voice=bf_emma", "a launch name"),
    ("fleet/lib.sh", "FLEET_PROMPT_RE=", "what earlier notes said"),
    ("fleet/lib.sh", "HEPH.md, its name before, a link to it", "the state file's old name"),
    ("fleet/lib.sh", "ORCH_FILE_OLD=$FLEET_STATE/HEPH.md", "the state file's old name"),
    ("fleet/lib.sh", "link=$FLEET_STATE/.HEPH.md.link", "the state file's old name"),
    ("fleet/orch_cost.py", '"ORCHESTRATOR READY", or "HEPH READY"', "old transcripts"),
    ("fleet/orch_cost.py", '"Heph ..." or "Athena ..." before #451', "old transcripts"),
    ("fleet/orch_cost.py", "FACE_ID = ", "old transcripts"),
    ("fleet/orch_cost.py", "READY = ", "old transcripts"),
    ("fleet/orch_cost.py", '("HEPH.md", "Bash:read-state")', "old transcripts"),
    ("fleet/orch_file.py", "or HEPH.md, its name before", "the state file's old name"),
    ("fleet/orch_file.py", 'state / "HEPH.md"', "the state file's old name"),
    ("fleet/voices.sh", "case $(prefs_get voices) in", "the mode as prefs.json keeps it"),
    ("hooks/klepsydra-fleet.sh", "# Hephaestus's and Athena's faces", "which face is whose"),
    ("hooks/klepsydra-fleet.sh", "# Hephaestus's.", "which face is whose"),
    ("hooks/klepsydra-orchestrator.sh", "# Exactly heph, as launch.sh", "the agent's kept name"),
]


def names() -> set[str]:
    """What the themes call the orchestrator, and the short name the fleet used."""
    got = {"Heph"}
    for theme in (ROOT / "src/fleet/themes").glob("*.json"):
        characters = json.loads(theme.read_text(encoding="utf-8"))["characters"]
        got |= {characters[v]["name"] for v in VOICES if v in characters}
    return got - WORDS


NAMES = names()
NAME = re.compile(rf"\b(?:{'|'.join(sorted(map(re.escape, NAMES | {n.upper() for n in NAMES})))})\b")


def named(line: str) -> bool:
    says = SAYS.search(line)
    return bool(NAME.search(line) or (says and VALUE.search(says[1])))


def shipped() -> list[Path]:
    return [
        p
        for top in ("fleet", "hooks")
        for p in sorted((ROOT / top).rglob("*"))
        if p.is_file()
        and p.suffix in SHIPPED
        and not p.name.startswith("test_")
        and not {"tests", "fixtures", "shards", "__pycache__"} & set(p.relative_to(ROOT).parts)
    ]


class Names(unittest.TestCase):
    def test_no_shipped_text_names_a_character(self):
        used, hits = set(), []
        for path in shipped():
            file = path.relative_to(ROOT).as_posix()
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if not named(line):
                    continue
                why = {a for a in ALLOWED if a[0] == file and a[1] in line}
                used |= why
                if not why:
                    hits.append(f"{file}:{n}: {line.strip()[:160]}")
        self.assertEqual(hits, [], 'say "the orchestrator" here, or add what must know a name to ALLOWED')
        self.assertEqual(sorted(set(ALLOWED) - used), [], "ALLOWED lines that match nothing any more")

    def test_it_sees_a_name(self):
        for line in (
            '  echo "none is on record as Heph"',
            "# fleet recover   relaunch every agent, and Heph",
            'printf "%s READY" ATHENA',
            'flog INFO "the Foreman took over"',
            'report warn "x" "held by heph"',
            "print(f'notes from athena')",
        ):
            self.assertTrue(named(line), line)
        for line in (
            'asks=$(heph_asks "$2")',
            'echo "$heph_pane"',
            "heph) want_only=1 ;;",
            'echo "$FLEET_HEPH"',
            'echo "the Max plan"',
            'echo "the orchestrator"',
        ):
            self.assertFalse(named(line), line)

    def test_it_reads_every_theme_and_the_files_that_speak(self):
        self.assertTrue({"Hephaestus", "Athena", "Foreman", "Strategist", "Gwen"} <= NAMES, NAMES)
        files = {p.relative_to(ROOT).as_posix() for p in shipped()}
        self.assertTrue({"fleet/fleet", "fleet/brief-tail.md", "fleet/recover.sh", "hooks/klepsydra-orchestrator.sh"} <= files)


if __name__ == "__main__":
    unittest.main()
