"""Tests for `fleet guard` (#941): a refusal marked wrong, the marked ones judged
again, and the rates, on the log lines the real guard writes and a transcript of the
calls it refused.
Run: python3 -I fleet/test_guard_log.py"""

import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
S1, S2 = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"


class GuardLog(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.repo = self.home / "ajsoftworks/klepsydra"
        (self.repo / "fleet").mkdir(parents=True)
        (self.repo / "fleet/cap.sh").write_text("x\n")
        self.state = self.home / ".local/state/fleet-orchestrator"
        self.log = self.state / "log/fleet.log"
        self.n = 0
        self.projects = self.home / ".claude/projects/p"
        self.projects.mkdir(parents=True)

    def refuse(self, cmd="echo x > fleet/cap.sh", sid=S1, agent="", tool="Bash", kept=True):
        """CMD (a command, or another tool's input) through the guard's own entry, which must
        refuse it; the session's transcript holds the call, unless not KEPT. Its log line."""
        self.n += 1
        call = {"id": f"toolu_{self.n}", "name": tool, "input": {"command": cmd} if tool == "Bash" else cmd}
        payload = {"tool_name": tool, "tool_input": call["input"], "cwd": str(self.repo), "session_id": sid, "tool_use_id": call["id"], "agent_id": agent}
        out = subprocess.run(
            ["env", "-i", "PATH=/usr/bin:/bin", "/bin/bash", str(HERE / "guard/fleet-guard.sh"), "--home", str(self.home)],
            input=json.dumps(payload), capture_output=True, text=True, timeout=30,
        )  # fmt: skip
        self.assertIn('"deny"', out.stdout)
        if kept:
            f = self.projects / (f"{sid}/subagents/agent-{agent}.jsonl" if agent else f"{sid}.jsonl")
            f.parent.mkdir(parents=True, exist_ok=True)
            now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.999Z")
            with f.open("a") as h:
                h.write(json.dumps({"timestamp": now, "cwd": str(self.repo), "message": {"content": [{"type": "tool_use", **call}]}}) + "\n")
        return json.loads(self.log.read_text().splitlines()[-1])

    def run_cli(self, *args, sid=S1, ok=True):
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
        with (self.projects / "calls.jsonl").open("a") as f:
            for when, tool, k in rows:
                block = {"type": "tool_use", "id": k, "name": tool, "input": {}}
                f.write(json.dumps({"timestamp": when, "message": {"content": [block]}}) + "\n")

    def test_misfire_marks_the_refusal_named(self):
        long = "echo x > fleet/cap.sh; echo " + "word " * 5000 + "end"
        first, _ = self.refuse(long), self.refuse("rm fleet/cap.sh")
        said = self.run_cli("misfire", first["run_id"], "it writes", "a scratch file")
        self.assertIn("echo x > fleet/cap.sh", said)
        (m,) = self.marks()
        self.assertEqual((m["id"], m["mark"], m["why"]), (first["run_id"], "wrong", "it writes a scratch file"))
        self.assertEqual(m["refusal"], first)  # it outlives the log's turnover
        self.assertEqual(m["call"], {"tool": "Bash", "input": {"command": long}, "cwd": str(self.repo)})  # whole
        self.assertFalse(m["redacted"])
        self.assertEqual((self.state / "guard-misfires.jsonl").stat().st_mode & 0o077, 0)

    def test_a_subagents_call_is_found(self):
        r = self.refuse(agent="a1b2")
        self.run_cli("misfire", r["run_id"], "it was a test")
        self.assertEqual(self.marks()[0]["call"]["input"], {"command": "echo x > fleet/cap.sh"})

    def test_the_flag_goes_before_or_after_the_id(self):
        r = self.refuse()
        for args in (("--suggestion", r["run_id"], "no such pane"), (r["run_id"], "--suggestion", "no such pane"), (r["run_id"], "no such pane", "--suggestion")):
            self.run_cli("misfire", *args)
            self.assertEqual((self.marks()[-1]["id"], self.marks()[-1]["mark"], self.marks()[-1]["why"]), (r["run_id"], "suggestion", "no such pane"))
        self.run_cli("misfire", "--right", "--suggestion", r["run_id"], ok=False)

    def test_a_mistyped_id_marks_nothing(self):
        r = self.refuse()
        for bad in (r["run_id"][:-1], r["run_id"].upper() + "0", "../../x", "0123456789ab"):
            self.assertIn(bad, self.run_cli("misfire", bad, "why it was wrong", ok=False))
        self.assertEqual(self.marks(), [])

    def test_a_marks_secrets_are_redacted(self):
        spec = importlib.util.spec_from_file_location("test_guard", HERE / "guard/test_guard.py")
        shapes = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shapes)
        marks = self.state / "guard-misfires.jsonl"
        for cmd in shapes.secret_shapes():
            with self.subTest(cmd[:60]):
                r = self.refuse(f"{cmd}; echo x > fleet/cap.sh")
                self.run_cli("misfire", r["run_id"], f"it only sent {cmd}")
                text = marks.read_text()
                for leak in ("SSSS", "horse", "battery"):
                    self.assertNotIn(leak, text)
                self.assertTrue(self.marks()[0]["redacted"])
                self.assertNotIn("<redacted>", text)  # two redirects, to a shell
                marks.unlink()

    def test_a_long_call_is_marked_in_time(self):
        r = self.refuse("echo x > fleet/cap.sh; echo " + "eyJ" * 66_000)
        t = time.monotonic()
        self.run_cli("misfire", r["run_id"], "it is one long word")
        self.assertLess(time.monotonic() - t, 5)

    def test_the_call_is_read_where_its_folder_is_known(self):
        r = self.refuse()
        f = self.projects / f"{S1}.jsonl"
        line = json.loads(f.read_text())
        blob = {k: v for k, v in line.items() if k != "cwd"}  # an API request's copy of the call
        f.write_text(json.dumps(blob) + "\n" + json.dumps(line) + "\n")
        self.run_cli("misfire", r["run_id"], "it was a test")
        self.assertEqual(self.marks()[0]["call"]["cwd"], str(self.repo))

    def test_without_an_id_it_is_this_sessions_last(self):
        mine = self.refuse()
        self.refuse("rm fleet/cap.sh", sid=S2)
        self.run_cli("misfire", "--suggestion", "the worktree was no use")
        self.assertEqual([(m["id"], m["mark"]) for m in self.marks()], [(mine["run_id"], "suggestion")])

    def test_outside_a_session_it_needs_an_id(self):
        r = self.refuse()
        self.assertIn(r["run_id"], self.run_cli("misfire", "it was text", sid=None, ok=False))
        self.assertEqual(self.marks(), [])

    def test_nothing_to_mark(self):
        self.assertIn("no refusal", self.run_cli("misfire", "it was text", ok=False))
        self.refuse()
        self.assertIn("no refusal", self.run_cli("misfire", "it was text", sid=S2, ok=False))
        self.assertEqual(self.marks(), [])

    def test_unknown_options_are_refused_not_taken_as_the_why(self):
        self.refuse()
        self.run_cli("misfire", "--sugestion", "it was text", ok=False)
        self.run_cli("nonsense", ok=False)
        self.assertEqual(self.marks(), [])

    def test_a_refusal_in_a_full_file_is_still_found(self):
        r = self.refuse()
        self.log.rename(self.log.with_name("fleet_20260101T000000.1Z.log"))
        self.run_cli("misfire", r["run_id"], "old one")
        self.assertEqual([m["id"] for m in self.marks()], [r["run_id"]])

    def test_the_last_mark_counts(self):
        r = self.refuse()
        self.run_cli("misfire", r["run_id"], "first thought")
        self.run_cli("misfire", "--right", r["run_id"], "it was right after all")
        self.assertEqual(self.run_cli("misfires").strip(), "no refusal is marked wrong")

    def test_misfires_are_judged_again(self):
        still = self.refuse()
        fixed = self.refuse("rm fleet/cap.sh")
        self.run_cli("misfire", still["run_id"], "a")
        self.run_cli("misfire", "--suggestion", fixed["run_id"], "b")
        f = self.state / "guard-misfires.jsonl"
        f.write_text(f.read_text().replace("rm fleet/cap.sh", "cat fleet/cap.sh"))  # as if the guard now lets it through
        rows = {r["id"]: r for r in map(json.loads, self.run_cli("misfires", "--json").splitlines())}
        self.assertEqual({k: r["now"] for k, r in rows.items()}, {still["run_id"]: "protected", fixed["run_id"]: None})
        text = self.run_cli("misfires")
        self.assertIn("still refused", text)
        self.assertIn("passes now", text)
        self.assertIn("('echo x > fleet/cap.sh', 'ajsoftworks/klepsydra')", text)  # a row for the case table
        self.assertEqual(self.log.read_text().count("fleet.guard.refused"), 2)  # judging again logs no refusal

    def test_a_call_no_transcript_holds_is_marked_but_not_judged(self):
        r = self.refuse(kept=False)
        self.run_cli("misfire", r["run_id"], "it was a test")
        self.assertIsNone(self.marks()[0]["call"])
        out = self.run_cli("misfires")
        self.assertIn("no transcript", out)
        self.assertIn("echo x > fleet/cap.sh", out)

    def test_a_refusal_with_no_call_id_names_the_old_guard(self):
        r = self.refuse(kept=False)
        self.log.write_text(self.log.read_text().replace(f'"tool_use_id": "{r["tool_use_id"]}"', '"tool_use_id": ""'))
        self.run_cli("misfire", r["run_id"], "it was a test")
        out = self.run_cli("misfires")
        self.assertIn("the installed guard is older than #941; it needs an update (docs/fleet-guard.md, Install)", out)
        self.assertNotIn("no transcript", out)

    def test_odd_records_do_not_stop_the_lists(self):
        r = self.refuse("echo x > fleet/cap.sh; echo '\x1b[2J'")
        self.run_cli("misfire", r["run_id"], "it was a test")
        with (self.state / "guard-misfires.jsonl").open("a") as f:
            f.write('{"id": "0123456789ab", "mark": "wrong"}\n{"id": "0123456789ac", "mark": "wrong", "refusal": 3, "call": {"tool": 1}}\n')
        for args in (("misfires",), ("log",)):
            self.assertNotIn("\x1b", self.run_cli(*args))

    def test_log_lists_the_last_ones_newest_last(self):
        for k in range(4):
            self.refuse(f"echo {k} > fleet/cap.sh")
        out = self.run_cli("log", "2").splitlines()
        self.assertEqual(len(out), 2)
        self.assertIn("echo 3", out[1])
        self.assertIn("check_protected", out[1])
        self.run_cli("log", "0", ok=False)

    def test_log_says_which_piece_was_refused_and_where(self):
        r = self.refuse("ls\necho x > fleet/cap.sh; echo done")
        self.assertEqual((r["matched"], r["at"]), ("echo x > fleet/cap.sh", "2:1"))
        self.assertIn(" at 2:1: echo x > fleet/cap.sh | in: ls", self.run_cli("log", "1"))
        # a line of a guard older than the two fields is listed as it was
        old = {k: v for k, v in r.items() if k not in ("matched", "at")}
        self.log.write_text(json.dumps(old) + "\n")
        out = self.run_cli("log", "1")
        self.assertNotIn("| in:", out)
        self.assertIn("echo x > fleet/cap.sh", out)

    def test_stats(self):
        now = dt.datetime.now(dt.timezone.utc)
        at = lambda **ago: (now - dt.timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")  # noqa: E731
        a, b, _ = self.refuse(), self.refuse(), self.refuse(sid=S2)
        self.refuse(sid="s")  # a test's own payload: no session, no agent refused
        self.run_cli("misfire", a["run_id"], "it was text")
        self.run_cli("misfire", "--suggestion", b["run_id"], "no such pane")
        lines = [{"ts": at(days=20), "message": "the log goes back past the window"}, {**a, "run_id": "f" * 12, "ts": at(days=6)}, {**a, "run_id": "e" * 12, "ts": at(days=8)}]
        self.log.write_text("".join(json.dumps(x) + "\n" for x in lines) + self.log.read_text())
        # 4 refused calls are in the transcripts already
        rows = [(at(hours=1), "Bash", f"t{k}") for k in range(42)] + [(at(hours=1), "Write", "w1"), (at(hours=1), "Read", "r1")]
        self.calls(*rows, rows[0], (at(days=9), "Bash", "old"), (at(days=5), "Edit", "e"), (at(days=5), "Monitor", "m"), (at(days=5), "Bash", "z"))
        d = json.loads(self.run_cli("stats", "--days", "7", "--json"))
        self.assertEqual((d["calls"], d["refusals"]), (50, 4))  # a call copied into two transcripts counts once; Read is not guarded
        self.assertEqual(d["per_100_calls"], 8.0)
        self.assertEqual((d["marked"], d["by_rule"]), ({"wrong": 1, "suggestion": 1, "right": 0, "unmarked": 2}, {"protected": 4}))
        self.assertEqual(d["misfire_share_at_least"], 0.5)
        text = self.run_cli("stats", "--days", "7")
        self.assertIn("8.0 per 100", text)
        self.assertIn("at least 50%", text)

    def helper(self, name, *said, root=".claude", start="2099-01-01T00:00:00.000Z"):
        """Helper NAME's transcript: one Bash call for each of SAID, a hook's message or None for a call that ran."""
        f = self.home / root / f"projects/p/{S1}/subagents/agent-{name}.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a") as h:
            for i, text in enumerate(said):
                tid = f"toolu_{name}_{i}"
                h.write(json.dumps({"timestamp": start, "message": {"content": [{"type": "tool_use", "id": tid, "name": "Bash", "input": {}}]}}) + "\n")
                result = {"type": "tool_result", "tool_use_id": tid, "is_error": text is not None, "content": text or "PreToolUse:Bash hook error: only quoted"}
                h.write(json.dumps({"timestamp": start, "message": {"content": [result]}}) + "\n")

    def test_stats_of_helpers(self):
        self.refuse()
        sed = "<tool_use_error>PreToolUse:Bash hook error: fleet-guard (malformed): this sed script has a word the guard cannot read: {} is built"
        loop = "PreToolUse:Bash hook error: phylax: this loop has no limit"
        self.helper("a", sed.format("$x"), sed.format("/tmp/$y"), None, loop)
        self.helper("b", sed.format("$z"), None)
        self.helper("c", None)
        self.helper("a", sed.format("$x"), root=".claude-rit")  # a copy of a's first call
        self.helper("old", loop, start="2000-01-01T00:00:00.000Z")
        f = self.home / f".claude/projects/p/{S1}/subagents/agent-reader.jsonl"  # it made no guarded call
        f.write_text(json.dumps({"timestamp": "2099-01-01T00:00:00.000Z", "message": {"content": [{"type": "tool_use", "id": "toolu_r", "name": "Read", "input": {}}]}}) + "\n" + json.dumps({"timestamp": "2099-01-01T00:00:00.000Z", "message": None}) + "\n")
        got = json.loads(self.run_cli("stats", "--json"))
        d = got["helpers"]
        self.assertEqual({k: d[k] for k in ("agents", "refused", "refusals", "per_agent", "repeats")}, {"agents": 4, "refused": 2, "refusals": 4, "per_agent": 1.0, "repeats": 1})
        self.assertEqual(d["share_refused"], 0.5)
        self.assertEqual([(k["agents"], k["repeats"]) for k in d["kinds"]], [(2, 1), (1, 0)])
        self.assertIn("fleet-guard (malformed): this sed script", d["kinds"][0]["kind"])
        self.assertEqual((got["sessions"]["agents"], got["sessions"]["refusals"]), (1, 0))  # (its transcript here holds no result)
        text = self.run_cli("stats")
        self.assertIn("helpers, by any guard: 2 of 4 refused at least once; 4 refusals, 1.0 each, 1 of them a kind it had met", text)
        self.assertIn("sessions, by any guard: 0 of 1", text)

    def test_stats_with_no_helper(self):
        self.refuse()
        d = json.loads(self.run_cli("stats", "--json"))["helpers"]
        self.assertEqual((d["agents"], d["share_refused"], d["per_agent"]), (0, None, None))
        self.assertNotIn("helpers", self.run_cli("stats"))

    def test_stats_counts_no_day_before_the_log_begins(self):
        self.calls(((dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S.000Z"), "Bash", "t1"))
        self.refuse(kept=False)
        d = json.loads(self.run_cli("stats", "--json"))
        self.assertEqual((d["calls"], d["per_100_calls"]), (0, None))  # the call was made before the log
        self.assertGreater(d["since"], (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S"))
        self.assertIn("no rate", self.run_cli("stats"))

    def test_stats_has_no_rate_without_a_log(self):
        self.calls((dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"), "Bash", "t1"))
        self.assertIn("no fleet log", self.run_cli("stats", ok=False))
        for bad in ("nan", "inf", "0", "-1", "x"):
            self.assertNotIn("Traceback", self.run_cli("stats", "--days", bad, ok=False))

    def test_a_torn_line_is_skipped(self):
        r = self.refuse()
        with self.log.open("a") as f:
            f.write('{"event": "fleet.guard.refused", "run_id": "torn\n["fleet.guard.refused"]\n{"event": "fleet.guard.refused"}\n')
        self.run_cli("misfire", "it was text")
        self.assertEqual([m["id"] for m in self.marks()], [r["run_id"]])


if __name__ == "__main__":
    unittest.main()
