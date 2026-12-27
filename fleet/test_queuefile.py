"""Tests for queuefile.py, the check of the fleet's queue file (#1174).

    python3 -I fleet/test_queuefile.py            the cases
    python3 -I fleet/test_queuefile.py --mutate   each rule broken in a copy: a case must then fail

The table of cases is the app's too (src-tauri/fleet/src/jobfile.rs). Every job here is made up.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

CODE = os.environ.get("QUEUE_CODE") or str(HERE)  # a broken copy, for --mutate
isolate.here()  # before anything reads a default: never this machine's own fleet
sys.path.insert(1, CODE)
import queuefile  # noqa: E402

CASES = json.loads(
    (HERE.parent / "src-tauri/fleet/tests/fixtures/queue/cases.json").read_text(encoding="utf-8")
)["cases"]
BAD = "## Next\n\n- 📋 **quiet-start: Open without a sound** {agnet: Techne}\n- 📋 **b** {craft: paint}\n"
GOOD = "## Next\n\n- 📋 **quiet-start: Open without a sound** {agent: Techne}\n- 📋 **b** as before\n"


class Lines(unittest.TestCase):
    def test_every_case_of_the_shared_table_reads_as_it_says(self):
        self.assertGreater(len(CASES), 50)
        for case in CASES:
            text = case["text"] + (case["repeat"][0] * case["repeat"][1] if "repeat" in case else "")
            got = queuefile.parse(text)
            self.assertEqual(len(got), len(case["lines"]), case["why"])
            for line, want in zip(got, case["lines"], strict=True):
                for key in want.keys() & {
                    "line", "kind", "text", "section", "group", "mark", "name", "title",
                    "agents", "craft", "project", "until", "for", "after", "notes",
                }:  # fmt: skip
                    self.assertEqual(line.get(key), want[key], f"{case['why']}: {key} of line {line['line']}")

    def test_the_lines_the_docs_show_are_read_whole(self):
        text = (HERE.parent / "docs/fleet.md").read_text(encoding="utf-8")
        shown = text.partition("<!-- queue-example:start -->\n```markdown\n")[2].partition("```\n<!-- queue-example:end -->")[0]
        lines = queuefile.parse(shown)
        self.assertEqual([n["kind"] for n in lines], ["job"] * 6)
        self.assertEqual([n["notes"] for n in lines], [[]] * 6)
        fields = {k for n in lines for k in queuefile.FIELDS if n["agents" if k == "agent" else k] not in (None, [])}
        self.assertEqual(fields, set(queuefile.FIELDS), "each field is shown")

    def test_a_file_at_the_cap_is_read_without_delay(self):
        for shape in ("<!--\n", "- 📋 **a\n", "{", "- 📋 **a** {after: a}\n", "{agent:", "\n", "-", "- 📋 **a** (\n", ";", "word "):
            for head in ("", "- 📋 **x** ", "- 📋 **x** {"):
                text = head + shape * (queuefile.MAX_BYTES // len(shape.encode()))
                started = time.monotonic()
                queuefile.parse(text)
                self.assertLess(time.monotonic() - started, 4, repr(head + shape))


class Check(unittest.TestCase):
    def setUp(self):
        top = tempfile.TemporaryDirectory(prefix="fleet-queue-")
        self.addCleanup(top.cleanup)
        self.at = Path(top.name)
        self.file = self.at / "queue.md"

    def said(self, *args, **env):
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict(os.environ, {"FLEET_QUEUE_MD": str(self.file)} | env),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = queuefile.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_a_bad_line_is_named_with_how_to_fix_it(self):
        self.file.write_text(BAD)
        self.assertEqual(
            self.said("check"),
            (
                1,
                'queue.md: line 3 ("quiet-start") has `agnet:`, which is not a field: use agent, craft, project, until, for or after\n'
                'queue.md: line 4 ("b") has `craft: paint`: use one of plan, build, review, design or write\n'
                "queue.md: 2 jobs, 2 to fix\n",
                "",
            ),
        )
        self.file.write_text("\ufeff" + GOOD)
        self.assertEqual(self.said("check", FLEET_QUEUE_MD="", FLEET_BRIEFING=str(self.at)), (0, "queue.md: 2 jobs, 0 to fix\n", ""))

    def test_a_line_is_quoted_short_and_plain(self):
        self.file.write_text("- 📋 no\x1b[31m name\x07 " + "x" * 90 + "\n")
        self.assertEqual(self.said("check")[1].partition(" has no")[0], 'queue.md: line 1 ("- 📋 no [31m name ' + "x" * 23 + '…")')

    def test_a_file_the_app_does_not_read_is_not_checked(self):
        for why, make in (
            ("No such file", lambda: None),
            ("not a regular file", self.file.mkdir),
            ("over 256 KB", lambda: self.file.write_bytes(b"x" * (queuefile.MAX_BYTES + 1))),
            ("not UTF-8", lambda: self.file.write_bytes(b"caf\xe9")),
            ("not a regular file", lambda: self.file.symlink_to(self.at / "real.md")),
        ):
            make()
            code, out, err = self.said("check")
            self.assertEqual((code, out), (2, ""), why)
            self.assertIn(why, err)
            if self.file.is_dir():
                self.file.rmdir()
            else:
                self.file.unlink(missing_ok=True)
        self.file.write_bytes(b"x" * queuefile.MAX_BYTES)
        self.assertEqual(self.said("check")[0], 0, "the cap itself")

    def test_a_call_of_no_known_shape_says_the_usage(self):
        for args in ((), ("fix",), ("check", "--fix"), ("check", "a", "b")):
            code, out, err = self.said(*args)
            self.assertEqual((code, out, err[:24]), (2, "", "usage: fleet queue check"), args)

    def hook(self, tool_input, **env):
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"tool_input": tool_input}))):
            code, out, err = self.said("hook", **env)
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)["hookSpecificOutput"] if out else None

    def test_a_session_that_changed_the_file_is_told_of_its_bad_lines_alone(self):
        self.file.write_text(BAD)
        edit = {"file_path": str(self.file)}
        said = self.hook(edit)
        self.assertEqual(said["hookEventName"], "PostToolUse")
        self.assertIn('- line 3 ("quiet-start") has `agnet:`', said["additionalContext"])
        command = {"command": f"sed -i s/a/b/ {self.file}"}
        self.assertEqual(self.hook(command), said)
        other = self.at / "other" / "queue.md"
        other.parent.mkdir()
        other.write_text(BAD)
        self.assertIsNone(self.hook({"file_path": str(other)}), "another project's queue.md")
        self.assertIsNone(self.hook({"command": "ls"}))
        self.assertIsNone(self.hook({"file_path": "\0", "command": "x queue.md"}))
        self.file.write_text(GOOD)
        self.assertIsNone(self.hook(edit))

    def test_a_command_that_only_read_the_file_is_told_nothing(self):
        self.file.write_text(BAD)
        old = time.time() - queuefile.FRESH_S - 5
        os.utime(self.file, (old, old))
        self.assertIsNone(self.hook({"command": f"cat {self.file}"}))
        self.assertIsNotNone(self.hook({"file_path": str(self.file)}))

    def test_many_bad_lines_are_told_in_part(self):
        self.file.write_text("".join(f"- 📋 **j{n}** {{who: x}}\n" for n in range(40)))
        said = self.hook({"file_path": str(self.file)})["additionalContext"]
        self.assertEqual(said.count("\n- "), queuefile.SAY_MOST + 1)
        self.assertTrue(said.endswith("- and 32 more: `fleet queue check` lists them"))

    def test_no_input_and_no_fault_stops_a_session(self):
        for raw in ("", "{", "[]", "null", '{"tool_input": 3}', '{"tool_input": {"file_path": 3, "command": []}}'):
            with mock.patch.object(sys, "stdin", io.StringIO(raw)):
                self.assertEqual(self.said("hook")[:2], (0, ""), raw)
        self.file.write_bytes(b"\xff")
        self.assertIsNone(self.hook({"file_path": str(self.file)}), "a file that does not read")

    def test_the_hook_script_and_the_dispatcher_reach_the_check(self):
        self.file.write_text(BAD)
        bin_dir = self.at / "bin"
        bin_dir.mkdir()
        (bin_dir / "fleet").symlink_to(HERE / "fleet")
        env = os.environ | {"FLEET_BIN": str(bin_dir), "FLEET_QUEUE_MD": str(self.file)}
        run = lambda: subprocess.run(  # noqa: E731
            [str(HERE.parent / "hooks/klepsydra-queue.sh")],
            input=json.dumps({"tool_input": {"file_path": str(self.file)}}),
            env=env, capture_output=True, text=True, timeout=60,
        )  # fmt: skip
        got = run()
        self.assertEqual((got.returncode, got.stderr), (0, ""))
        self.assertIn("agnet", json.loads(got.stdout)["hookSpecificOutput"]["additionalContext"])
        (bin_dir / "fleet").unlink()
        got = run()
        self.assertEqual((got.returncode, got.stdout, got.stderr), (0, "", ""), "no fleet command")

    def test_each_rule_to_break_is_in_the_file_once(self):
        text = (HERE / "queuefile.py").read_text()
        for what, old, _ in BROKEN:
            self.assertEqual(text.count(old), 1, what)


BROKEN = [
    ("a mark's emoji sign", '.removeprefix("\\ufe0f")', ""),
    ("a CRLF file", 'r.removesuffix("\\r") for r', "r for r"),
    ("a line that runs on after a gap", 'row[0] in " \\t" or', "False or"),
    ("the next line, not indented", '(before == "item" and not head and not comment)', "False"),
    ("a comment never closed", "elif comment and closes >= at:", "elif comment:"),
    ("text after a comment", 'if row.rstrip(WS).endswith("-->") else "text"', ""),
    ("a group outside a section", "level == 3 and section is not None", "level == 3"),
    ("a group in the next section", "section, group, section_line, groups = title, None, at + 1, 0", "section, section_line, groups = title, at + 1, 0"),
    ("a job written wrong in the intro", "if first and not meant:", "if first:"),
    ("a job written wrong in the text", "or comment or meant_as_job(row))", "or comment)"),
    ("a bold never closed", "or not closed\n", "\n"),
    ("a bold that is too long", "or len(bold) > MAX_BOLD", ""),
    ("an empty bold", 'or not bold.strip(WS).rstrip(":")', ""),
    ("a colon in a note in brackets", ' and "(" not in name', ""),
    ("fields never closed", "            notes.append(NOT_CLOSED)\n", ""),
    ("fields in a second place", "            rest = after\n", '            rest = ""\n'),
    ("fields given as code", ' and rest[: brace.start()][-1:] != "`"', ""),
    ("an unknown field", "            if key not in FIELDS:\n", "            if False:\n"),
    ("a value after an unknown field", "                going = None\n", ""),
    ("a field twice", "                twice.add(key)", "                pass"),
    ("an empty field", "        if not values:\n", "        if False:\n"),
    ("nobody and somebody", "elif len(values) == 1:", "else:\n                line['agents'] = []\n            if False:"),
    ("an unknown craft hides nothing", 'if word in CRAFTS else "none"', ""),
    ("an unknown craft is said", "if word not in CRAFTS:", "if False:"),
    ("a project that is no name", 'key == "project" and not REPO.match(whole)', "False"),
    ("a date that is none", "DAY.match(s) and dt.date.fromisoformat(s)", "DAY.match(s)"),
    ("a date in another form", "DAY.match(s) and dt.date.fromisoformat(s)", "dt.date.fromisoformat(s)"),
    ("two jobs with one name", "        if first is not line:\n", "        if False:\n"),
    ("after a job that is gone", "            if not jobs:\n", "            if False:\n"),
    ("after two of a name", "elif len(jobs) > 1:", "elif False:"),
    ("after itself", "elif jobs[0] is line:", "elif False:"),
    ("a link in the file's place", "path.is_symlink() or", ""),
    ("a file over the cap", "if len(raw) > MAX_BYTES:", "if False:"),
    ("a line's control characters", '[\\s\\x00-\\x1f\\x7f-\\x9f]+', '\\s+'),
    ("another project's file", "return os.path.samefile(name, path)", "return True"),
    ("a command that read it", "abs(time.time() - path.stat().st_mtime) < FRESH_S", "True"),
    ("a command with another file", " or path.name not in command", ""),
    ("many lines", "bad[:SAY_MOST] + more", "bad + more"),
    ("a file with no bad line", "    if not bad:\n        return None\n", ""),
]  # fmt: skip


def broken(top: str, i: int, old: str, new: str) -> subprocess.CompletedProcess[str]:
    at = Path(top, str(i))
    at.mkdir()
    for f in HERE.glob("*.py"):
        shutil.copy(f, at)
    text = (HERE / "queuefile.py").read_text()
    (at / "queuefile.py").write_text(text.replace(old, new) if old else text)
    cmd = [sys.executable, "-I", __file__, "-f"]
    return subprocess.run(cmd, env=os.environ | {"QUEUE_CODE": str(at)}, capture_output=True, text=True, timeout=120)


def mutate() -> int:
    """How many of BROKEN no case sees; the unbroken copy must pass them first."""
    bad = 0
    with tempfile.TemporaryDirectory(prefix="fleet-queue-") as top, ThreadPoolExecutor(2) as pool:
        if (run := broken(top, 0, "", "")).returncode:
            sys.exit(f"the unbroken file fails its own tests:\n{run.stderr[-1500:]}")
        runs = [pool.submit(broken, top, i, old, new) for i, (_, old, new) in enumerate(BROKEN, 1)]
        for (what, *_), one in zip(BROKEN, runs, strict=True):
            caught = one.result().returncode
            print(f"{'caught  ' if caught else 'SURVIVED'}  {what}", flush=True)
            bad += not caught
    print(f"{len(BROKEN) - bad} of {len(BROKEN)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(mutate()) if "--mutate" in sys.argv else unittest.main()
