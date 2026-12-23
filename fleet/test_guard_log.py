"""Tests for `fleet guard` (#941): a refusal marked wrong, the marked ones judged
again, and the rates, on the records the real guard writes.
Run: python3 -I fleet/test_guard_log.py"""

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class GuardLog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.repo = self.home / "ajsoftworks/klepsydra"
        (self.repo / "fleet").mkdir(parents=True)
        (self.repo / "fleet/cap.sh").write_text("x\n")
        self.state = self.home / ".local/state/fleet-orchestrator"
        self.records = self.state / "log/guard-refusals.jsonl"
        self.projects = self.home / ".claude/projects/p"
        self.projects.mkdir(parents=True)

    def refuse(self, cmd="echo x > fleet/cap.sh", sid="s1", cwd=None):
        """CMD through the guard's own entry, which must refuse it. Its record."""
        payload = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(cwd or self.repo), "session_id": sid}
        out = subprocess.run(
            ["env", "-i", "PATH=/usr/bin:/bin", "/bin/bash", str(HERE / "guard/fleet-guard.sh"), "--home", str(self.home)],
            input=json.dumps(payload), capture_output=True, text=True, timeout=30,
        )  # fmt: skip
        self.assertIn('"deny"', out.stdout)
        return json.loads(self.records.read_text().splitlines()[-1])

    def run_cli(self, *args, sid="s1", ok=True):
        env = {"HOME": str(self.home), "PATH": os.environ["PATH"]}
        if sid:
            env["CLAUDE_CODE_SESSION_ID"] = sid
        out = subprocess.run([sys.executable, "-I", str(HERE / "guard_log.py"), *args], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode == 0, ok, out.stdout + out.stderr)
        return out.stdout if ok else out.stderr

    def marks(self):
        f = self.state / "guard-misfires.jsonl"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def calls(self, *rows):
        """A transcript of (when, tool, id) tool calls."""
        with (self.projects / "s1.jsonl").open("a") as f:
            for when, tool, k in rows:
                block = {"type": "tool_use", "id": k, "name": tool, "input": {}}
                f.write(json.dumps({"timestamp": when, "message": {"content": [block]}}) + "\n")

    def test_misfire_marks_the_refusal_named(self):
        first, _ = self.refuse(), self.refuse("rm fleet/cap.sh")
        said = self.run_cli("misfire", first["id"], "it", "writes a scratch file")
        self.assertIn("echo x > fleet/cap.sh", said)
        (m,) = self.marks()
        self.assertEqual((m["id"], m["mark"], m["why"]), (first["id"], "wrong", "it writes a scratch file"))
        self.assertEqual(m["refusal"], first)  # whole: it outlives the log's turnover
        self.assertEqual((self.state / "guard-misfires.jsonl").stat().st_mode & 0o077, 0)

    def test_without_an_id_it_is_this_sessions_last(self):
        mine = self.refuse()
        self.refuse("rm fleet/cap.sh", sid="s2")
        self.run_cli("misfire", "--suggestion", "the worktree was no use")
        self.assertEqual([(m["id"], m["mark"]) for m in self.marks()], [(mine["id"], "suggestion")])

    def test_outside_a_session_it_needs_an_id(self):
        r = self.refuse()
        self.assertIn(r["id"], self.run_cli("misfire", "why", sid=None, ok=False))
        self.assertEqual(self.marks(), [])

    def test_nothing_to_mark(self):
        self.assertIn("no refusal", self.run_cli("misfire", "why", ok=False))
        self.refuse()
        self.assertIn("0123456789ab", self.run_cli("misfire", "0123456789ab", "why", ok=False))
        self.assertIn("no refusal", self.run_cli("misfire", "why", sid="other", ok=False))
        self.assertEqual(self.marks(), [])

    def test_unknown_options_are_refused_not_taken_as_the_why(self):
        self.refuse()
        self.run_cli("misfire", "--sugestion", "x", ok=False)
        self.run_cli("nonsense", ok=False)
        self.assertEqual(self.marks(), [])

    def test_a_refusal_in_a_full_file_is_still_found(self):
        r = self.refuse()
        self.records.rename(self.records.with_name("guard-refusals_20260101T000000.1.jsonl"))
        self.run_cli("misfire", r["id"], "old one")
        self.assertEqual([m["id"] for m in self.marks()], [r["id"]])

    def test_the_last_mark_counts(self):
        r = self.refuse()
        self.run_cli("misfire", r["id"], "first thought")
        self.run_cli("misfire", "--right", r["id"], "it was right after all")
        self.assertEqual(self.run_cli("misfires").strip(), "no refusal is marked wrong")

    def test_misfires_are_judged_again(self):
        still = self.refuse()
        fixed = self.refuse("rm fleet/cap.sh")
        self.run_cli("misfire", still["id"], "a")
        self.run_cli("misfire", "--suggestion", fixed["id"], "b")
        f = self.state / "guard-misfires.jsonl"
        f.write_text(f.read_text().replace("rm fleet/cap.sh", "cat fleet/cap.sh"))  # as if the guard now lets it through
        rows = {r["id"]: r for r in map(json.loads, self.run_cli("misfires", "--json").splitlines())}
        self.assertEqual({k: r["now"] for k, r in rows.items()}, {still["id"]: "protected", fixed["id"]: None})
        text = self.run_cli("misfires")
        self.assertIn("still refused", text)
        self.assertIn("passes now", text)
        self.assertIn("('echo x > fleet/cap.sh', 'ajsoftworks/klepsydra')", text)  # a row for the case table
        self.assertEqual(len(self.records.read_text().splitlines()), 2)  # judging again logs no refusal

    def test_a_cut_call_is_not_judged_again(self):
        r = self.refuse("echo x > fleet/cap.sh; echo " + "y" * 300_000)
        self.run_cli("misfire", r["id"], "long")
        self.assertIn("cut", self.run_cli("misfires"))

    def test_log_lists_the_last_ones_newest_last(self):
        for k in range(4):
            self.refuse(f"echo {k} > fleet/cap.sh")
        out = self.run_cli("log", "2").splitlines()
        self.assertEqual(len(out), 2)
        self.assertIn("echo 3", out[1])
        self.assertIn("check_protected", out[1])
        self.run_cli("log", "0", ok=False)

    def test_stats(self):
        now = dt.datetime.now(dt.timezone.utc)
        at = lambda **ago: (now - dt.timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")  # noqa: E731
        a, b, _ = self.refuse(), self.refuse(), self.refuse(sid="s2")
        self.refuse(sid="")  # a test's own payload: no session, no agent refused
        self.run_cli("misfire", a["id"], "x")
        self.run_cli("misfire", "--suggestion", b["id"], "x")
        old = {**a, "id": "ffffffffffff", "ts": at(days=6)}
        self.records.write_text(json.dumps(old) + "\n" + self.records.read_text())
        rows = [(at(hours=1), "Bash", f"t{k}") for k in range(46)] + [(at(hours=1), "Write", "w1"), (at(hours=1), "Read", "r1")]
        self.calls(*rows, rows[0], (at(days=9), "Bash", "old"), (at(days=5), "Edit", "e"), (at(days=5), "Monitor", "m"), (at(days=5), "Bash", "z"))
        d = json.loads(self.run_cli("stats", "--days", "7", "--json"))
        self.assertEqual((d["calls"], d["refusals"]), (50, 4))  # a call copied into two transcripts counts once; Read is not guarded
        self.assertEqual(d["per_100_calls"], 8.0)
        self.assertEqual((d["marked"], d["by_rule"]), ({"wrong": 1, "suggestion": 1, "right": 0, "unmarked": 2}, {"protected": 4}))
        self.assertEqual(d["misfire_share_at_least"], 0.5)
        text = self.run_cli("stats", "--days", "7")
        self.assertIn("8.0 per 100", text)
        self.assertIn("at least 50%", text)

    def test_stats_counts_no_day_before_the_records_begin(self):
        self.refuse()
        self.calls(((dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S.000Z"), "Bash", "t1"))
        d = json.loads(self.run_cli("stats", "--json"))
        self.assertEqual((d["calls"], d["per_100_calls"]), (0, None))  # the call was made before any record
        self.assertGreater(d["since"], (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S"))
        self.assertIn("no rate", self.run_cli("stats"))

    def test_a_torn_line_is_skipped(self):
        r = self.refuse()
        with self.records.open("a") as f:
            f.write('{"id": "torn\n[1]\n')
        self.run_cli("misfire", "why")
        self.assertEqual([m["id"] for m in self.marks()], [r["id"]])


if __name__ == "__main__":
    unittest.main()
