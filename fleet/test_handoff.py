#!/usr/bin/env python3
"""Tests for fleet/handoff.py (klepsydra#582): the validator, the staleness marks and the
cron-prompts import. `python3 -I fleet/test_handoff.py --mutate` runs each mutant of
handoff.py's guards against these tests and fails if any survives."""

from __future__ import annotations

import datetime as dt
import importlib.util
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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

isolate.here("HANDOFF_PY")  # before anything reads a default: never this machine's own fleet
SRC = Path(os.environ.get("HANDOFF_PY", HERE / "handoff.py"))
spec = importlib.util.spec_from_file_location("handoff", SRC)
handoff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(handoff)

NOW = 1_800_000_000


def good() -> dict:
    return {
        "v": 1,
        "written_at": NOW,
        "written_by": {
            "session": "aaaaaaaa-0000-4000-8000-000000000001",
            "pane": "%5",
            "face": "athena",
        },
        "orchestrator": {
            "pane": "%5",
            "session": "aaaaaaaa-0000-4000-8000-000000000001",
            "face": "athena",
            "config": "/c",
        },
        "workers": [
            {"pane": "%7", "name": "kv-larger", "state": "running"},
            {
                "pane": "%8",
                "name": "fix-304",
                "state": "limited",
                "note": "resets Wed 13:00",
            },
        ],
        "schedule": [
            {"id": "vip", "when": "cron 18 7 * * *", "prompt": "VIP mail watch"}
        ],
        "session_crons": [
            {
                "fid": "cron-q2",
                "schedule": "27 16 3 12 *",
                "recurring": False,
                "prompt": "quiz",
            }
        ],
        "watcher": {"unit": "active", "panes": ["%7", "%8"]},
        "next_slots": ["heph-388b", "mermaid-ssr"],
        "asks": ["🔴 IAAI registration Tue 12-15"],
        "capacity": [{"label": "Personal", "five_hour_room": 100, "weekly_room": 38}],
        "checked": {s: NOW for s in handoff.WINDOWS},
        "notes": "AJ asleep; phone only for real blockers.",
    }


class Validate(unittest.TestCase):
    def test_a_good_state_is_valid(self):
        self.assertEqual(handoff.validate(good()), [])

    def test_each_missing_top_field_is_named(self):
        for k in handoff.REQUIRED:
            with self.subTest(field=k):
                d = good()
                del d[k]
                self.assertIn(f"missing field: {k}", handoff.validate(d))

    def test_a_wrong_type_is_named(self):
        d = good()
        d["workers"] = {}
        self.assertIn("field workers is not a list", handoff.validate(d))
        d = good()
        d["written_at"] = True  # a bool is no epoch
        self.assertIn("field written_at is not a int", handoff.validate(d))

    def test_nested_fields_are_required(self):
        d = good()
        del d["orchestrator"]["pane"]
        del d["workers"][1]["state"]
        del d["watcher"]["panes"]
        errs = handoff.validate(d)
        self.assertIn("missing field: orchestrator.pane", errs)
        self.assertIn("missing field: workers[1].state", errs)
        self.assertIn("missing field: watcher.panes", errs)

    def test_every_status_section_carries_its_check_time(self):
        for s in handoff.WINDOWS:
            with self.subTest(section=s):
                d = good()
                del d["checked"][s]
                self.assertTrue(
                    any(
                        e.startswith(f"missing field: checked.{s}")
                        for e in handoff.validate(d)
                    )
                )

    def test_worker_state_and_version_and_notes(self):
        d = good()
        d["workers"][0]["state"] = "busy"
        d["v"] = 2
        d["notes"] = "x" * (handoff.NOTES_MAX + 1)
        errs = " | ".join(handoff.validate(d))
        self.assertIn("workers[0].state is 'busy'", errs)
        self.assertIn("field v is 2", errs)
        self.assertIn("prose is for judgment calls only", errs)

    def test_no_workers_is_valid(self):
        d = good()
        d["workers"] = []
        self.assertEqual(handoff.validate(d), [])
        self.assertIn("Workers (checked", handoff.render(d, NOW))
        self.assertIn("- none", handoff.render(d, NOW))


class Render(unittest.TestCase):
    def test_fresh_sections_say_when_checked(self):
        text = handoff.render(good(), NOW + 60)
        self.assertNotIn("unverified", text)
        self.assertIn(f"Workers (checked {handoff.hm(NOW)})", text)
        self.assertIn("- fix-304 %8 limited (resets Wed 13:00)", text)
        self.assertIn("fleet handoff --resume", text)

    def test_a_section_past_its_window_reads_unverified_since(self):
        d = good()
        text = handoff.render(
            d, NOW + 601
        )  # workers and watcher: 10 min; capacity 15; the rest an hour
        self.assertIn(f"Workers (unverified since {handoff.hm(NOW)}", text)
        self.assertIn(f"Pane watcher (unverified since {handoff.hm(NOW)}", text)
        self.assertIn(f"Capacity (checked {handoff.hm(NOW)})", text)
        text = handoff.render(d, NOW + 3601)
        self.assertEqual(text.count("unverified since"), len(handoff.WINDOWS))

    def test_a_check_time_ahead_of_now_is_unverified(self):
        d = good()
        d["checked"]["asks"] = NOW + 3600
        self.assertIn(
            "AJ's needs-you lines, 1 (unverified since", handoff.render(d, NOW)
        )

    def test_it_stays_under_the_hook_cap(self):
        d = good()
        d["asks"] = ["a" * 300] * 15
        d["workers"] = [
            {"pane": f"%{i}", "name": "w" * 60, "state": "running", "note": "n" * 80}
            for i in range(30)
        ]
        d["schedule"] = [
            {"id": "j" * 40, "when": "cron * * * * *", "prompt": "p" * 200}
        ] * 20
        d["notes"] = "x" * handoff.NOTES_MAX
        self.assertLessEqual(len(handoff.render(d, NOW)), handoff.RENDER_MAX)

    def test_the_cap_counts_utf16_units_as_claude_code_does(self):
        d = good()
        d["asks"] = ["🔴" * 150] * 15
        d["notes"] = "🟢" * handoff.NOTES_MAX
        d["workers"] = [
            {"pane": f"%{i}", "name": "🔵" * 40, "state": "running"} for i in range(30)
        ]
        self.assertLessEqual(
            len(handoff.render(d, NOW, None)), handoff.RENDER_MAX
        )  # under the cap in code points
        text = handoff.render(d, NOW)
        self.assertLessEqual(handoff.units(text), handoff.RENDER_MAX)
        self.assertTrue(text.endswith("(cut: fleet handoff --show prints it all)"))

    def test_show_never_cuts(self):
        d = good()
        d["asks"] = ["a" * 300] * 40
        d["notes"] = "x" * handoff.NOTES_MAX
        d["workers"] = [
            {"pane": f"%{i}", "name": "w" * 60, "state": "running", "note": "n" * 80}
            for i in range(30)
        ]
        full = handoff.render(d, NOW, None)
        self.assertNotIn("(cut:", full)
        self.assertGreater(len(full), handoff.RENDER_MAX)

    def test_a_section_not_read_says_so(self):
        d = good()
        d["checked"]["capacity"] = 0
        self.assertEqual(handoff.validate(d), [])
        self.assertIn(
            "Capacity (not read when the state was written: check it live):",
            handoff.render(d, NOW),
        )

    def test_a_face_is_shown_by_its_theme_name_alone(self):
        """The value orchestrator.face keeps names a character of one theme (#451)."""
        d = good()
        d["notes"] = "a judgment call"
        self.assertNotIn("athena", handoff.render(d, NOW))
        d["orchestrator"]["face_name"] = "Strategist"
        self.assertEqual(handoff.validate(d), [])
        text = handoff.render(d, NOW)
        self.assertIn(", face Strategist, config /c.", text)
        self.assertNotIn("athena", text)

    def test_who_wrote_it_is_never_guessed(self):
        o = {"session": "aaaaaaaa-1"}
        self.assertEqual(
            handoff.writer({"face": "athena", "session": "aaaaaaaa-1"}, o),
            "the orchestrator aaaaaaaa",
        )
        self.assertEqual(
            handoff.writer({"session": "aaaaaaaa-1"}, o), "the orchestrator aaaaaaaa"
        )
        self.assertEqual(
            handoff.writer({"session": "bbbbbbbb-2"}, o),
            "session bbbbbbbb (not the orchestrator)",
        )
        self.assertEqual(
            handoff.writer({"session": ""}, o), "a command outside any session"
        )

    def test_needs_you_lines_carry_their_heading_and_a_count(self):
        d = good()
        d["asks"] = [
            {"section": "Coming up", "text": f"ask {i}"}
            for i in range(handoff.ASKS_SHOWN + 3)
        ]
        self.assertEqual(handoff.validate(d), [])
        text = handoff.render(d, NOW)
        self.assertIn(f"AJ's needs-you lines, {handoff.ASKS_SHOWN + 3} (checked", text)
        self.assertIn("- Coming up: ask 0", text)
        self.assertIn("- … 3 more in needs-you.md", text)
        self.assertIn(
            f"- Coming up: ask {handoff.ASKS_SHOWN + 2}", handoff.render(d, NOW, None)
        )
        d["asks"] = [{"section": "x"}]
        self.assertTrue(handoff.validate(d))

    def test_an_unknown_room_reads_unknown(self):
        d = good()
        d["capacity"] = [
            {
                "label": "Copilot",
                "five_hour_room": None,
                "weekly_room": None,
                "note": "200 used",
            }
        ]
        self.assertIn(
            "- Copilot: 200 used",
            handoff.render(d, NOW),
        )
        d["capacity"] = [{"label": "agy", "five_hour_room": 100, "weekly_room": None}]
        self.assertIn(
            "- agy: 5-hour room 100%, week room unknown", handoff.render(d, NOW)
        )

    def test_a_line_with_no_section_reads_top_and_a_far_reset_never_crashes(self):
        d = good()
        d["asks"] = [{"section": "", "text": "x"}]
        d["capacity"] = [
            {
                "label": "P",
                "five_hour_room": 1,
                "weekly_room": 2,
                "weekly_resets_at": 1e20,
            }
        ]
        text = handoff.render(d, NOW)
        self.assertIn("- Top: x", text)
        self.assertIn("- P: 5-hour room 1%, week room 2%\n", text + "\n")

    def test_the_new_fields_are_checked(self):
        d = good()
        d["asks"] = [{"section": 1, "text": "x"}]
        self.assertTrue(handoff.validate(d))
        d = good()
        d["paused"] = [1]
        self.assertTrue(handoff.validate(d))
        d["paused"] = [{"name": "kv-larger", "note": "TIGRIS"}]
        self.assertEqual(handoff.validate(d), [])

    def test_notes_are_marked_unchecked(self):
        self.assertIn(
            "(judgment calls, not checked):\nAJ asleep", handoff.render(good(), NOW)
        )


class Cli(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.env = {
            **os.environ,
            "FLEET_STATE": str(self.dir),
            "FLEET_LOG": str(self.dir / "log"),
        }

    def run_(self, *args, stdin=None):
        return subprocess.run(
            [sys.executable, "-I", str(SRC), *args],
            input=stdin,
            capture_output=True,
            text=True,
            env=self.env,
            timeout=120,
            check=False,
        )

    def test_write_refuses_a_missing_field_and_keeps_the_last_good_one(self):
        out = self.dir / "handoff.json"
        self.assertEqual(
            self.run_("write", str(out), stdin=json.dumps(good())).returncode, 0
        )
        bad = good()
        del bad["capacity"]
        r = self.run_("write", str(out), stdin=json.dumps(bad))
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing field: capacity", r.stderr)
        self.assertEqual(json.loads(out.read_text())["capacity"], good()["capacity"])
        self.assertEqual(self.run_("check", str(out)).returncode, 0)

    def test_check_refuses_what_render_cannot_print(self):
        f = self.dir / "handoff.json"
        for bad in (
            {"next_slots": [1]},
            {"written_at": 10**15},
            {"asks": [None]},
            {"watcher": {"unit": "active", "panes": [1]}},
        ):
            f.write_text(json.dumps({**good(), **bad}))
            self.assertEqual(self.run_("check", str(f)).returncode, 1, bad)

    def test_a_new_list_replaces_the_last_lists_jobs_and_skips_a_passed_one_shot(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        a.write_text(
            json.dumps([{"cron": "18 7,10 * * *", "prompt": "VIP mail watch (Athena)"}])
        )
        self.assertEqual(self.run_("import-crons", str(a), str(ids)).returncode, 0)
        sched = [sys.executable, "-I", str(HERE / "schedule.py")]
        subprocess.run(
            sched
            + ["add", "own-job", "--cron", "41 9,13 * * *", "--prompt", "SOCIAL pass"],
            capture_output=True,
            env=self.env,
            check=True,
        )
        yday = dt.date.fromtimestamp(time.time() - 86400)
        b.write_text(
            json.dumps(
                [
                    {"cron": "18 7,10 * * *", "prompt": "VIP mail watch (Heph)"},
                    {"cron": "41 9,13 * * *", "prompt": "SOCIAL pass (Heph)"},
                    {
                        "cron": f"20 17 {yday.day} {yday.month} *",
                        "prompt": "IAAI reminder",
                    },
                ]
            )
        )
        r = self.run_("import-crons", str(b), str(ids))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = handoff.cron_id("18 7,10 * * *", "VIP mail watch (Athena)")
        second = handoff.cron_id("18 7,10 * * *", "VIP mail watch (Heph)")
        self.assertIn(
            f"replaced: {first} by {second} (18 7,10 * * *, recurring)", r.stdout
        )
        self.assertIn(
            "added: cron-", r.stdout
        )  # beside own-job, which an earlier list never added
        self.assertIn("skipped: ", r.stdout)
        jobs = json.loads(
            subprocess.run(
                sched + ["list", "--json"],
                capture_output=True,
                text=True,
                env=self.env,
                check=True,
            ).stdout
        )
        self.assertEqual(
            [j["prompt"] for j in jobs if j["cron"] == "18 7,10 * * *"],
            ["VIP mail watch (Heph)"],
        )
        self.assertEqual(
            sorted(j["prompt"] for j in jobs if j["cron"] == "41 9,13 * * *"),
            ["SOCIAL pass", "SOCIAL pass (Heph)"],
        )

    def test_two_jobs_on_one_schedule_stay_two(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        a.write_text(
            json.dumps(
                [
                    {"cron": "0 9 * * *", "prompt": "mail sweep"},
                    {"cron": "0 9 * * *", "prompt": "standup reminder"},
                ]
            )
        )
        self.assertEqual(self.run_("import-crons", str(a), str(ids)).returncode, 0)
        b.write_text(
            json.dumps(
                [
                    {"cron": "0 9 * * *", "prompt": "mail sweep (Athena)"},
                    {"cron": "0 9 * * *", "prompt": "IAAI prep"},
                ]
            )
        )
        r = self.run_("import-crons", str(b), str(ids))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("replaced:", r.stdout)
        jobs = json.loads(
            subprocess.run(
                [sys.executable, "-I", str(HERE / "schedule.py"), "list", "--json"],
                capture_output=True,
                text=True,
                env=self.env,
                check=True,
            ).stdout
        )
        self.assertEqual(
            sorted(j["prompt"] for j in jobs if j["cron"] == "0 9 * * *"),
            ["IAAI prep", "mail sweep", "mail sweep (Athena)", "standup reminder"],
        )
        # One job an earlier list added, two entries now on its schedule: none is
        # that job, so all three run.
        c = self.dir / "cron-prompts-1206.json"
        c.write_text(json.dumps([{"cron": "5 8 * * *", "prompt": "arXiv watch"}]))
        self.assertEqual(self.run_("import-crons", str(c), str(ids)).returncode, 0)
        c.write_text(
            json.dumps(
                [
                    {"cron": "5 8 * * *", "prompt": "arXiv watch (Athena)"},
                    {"cron": "5 8 * * *", "prompt": "Duet sync"},
                ]
            )
        )
        r = self.run_("import-crons", str(c), str(ids))
        self.assertNotIn("replaced:", r.stdout)
        jobs = json.loads(
            subprocess.run(
                [sys.executable, "-I", str(HERE / "schedule.py"), "list", "--json"],
                capture_output=True,
                text=True,
                env=self.env,
                check=True,
            ).stdout
        )
        self.assertEqual(
            sorted(j["prompt"] for j in jobs if j["cron"] == "5 8 * * *"),
            ["Duet sync", "arXiv watch", "arXiv watch (Athena)"],
        )

    def test_a_one_shot_carried_to_the_next_list_is_replaced_on_its_time(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        d1 = dt.date.fromtimestamp(time.time() + 3 * 86400)
        d2 = dt.date.fromtimestamp(time.time() + 4 * 86400)
        a.write_text(
            json.dumps(
                [
                    {
                        "cron": f"19 19 {d1.day} {d1.month} *",
                        "prompt": "LDQIS cap (Athena)",
                    }
                ]
            )
        )
        self.assertEqual(self.run_("import-crons", str(a), str(ids)).returncode, 0)
        b.write_text(
            json.dumps(
                [
                    {
                        "cron": f"19 19 {d1.day} {d1.month} *",
                        "prompt": "LDQIS cap (Heph)",
                    },
                    {
                        "cron": f"30 9 {d2.day} {d2.month} *",
                        "prompt": "IAAI registration",
                    },
                ]
            )
        )
        r = self.run_("import-crons", str(b), str(ids))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.count("replaced: "), 1, r.stdout)
        jobs = json.loads(
            subprocess.run(
                [sys.executable, "-I", str(HERE / "schedule.py"), "list", "--json"],
                capture_output=True,
                text=True,
                env=self.env,
                check=True,
            ).stdout
        )
        self.assertEqual(
            sorted(j["prompt"] for j in jobs), ["IAAI registration", "LDQIS cap (Heph)"]
        )

    # The import beside a schedule.py that fails what FAIL_RM / FAIL_ADD name, else runs the real one.
    def faulty(self) -> Path:
        d = self.dir / "faulty"
        d.mkdir(exist_ok=True)
        shutil.copy(SRC, d / "handoff.py")
        shutil.copy(HERE / "plain_text.py", d)
        (d / "schedule.py").write_text(
            "import os, sys\n"
            "a = sys.argv[1:]\n"
            "if a[:1] == ['rm'] and os.environ.get('FAIL_RM'):\n"
            "    sys.exit('fleet schedule: rm failed (test)')\n"
            "if a[:1] == ['list'] and os.environ.get('FAIL_LIST2'):\n"
            "    n = os.environ['FAIL_LIST2']\n"
            "    k = int(open(n).read() or 0) + 1 if os.path.exists(n) else 1\n"
            "    open(n, 'w').write(str(k))\n"
            "    if k == 2:\n"
            "        sys.exit('fleet schedule: list failed (test)')\n"
            "if a[:1] == ['add'] and a[1:2] == [os.environ.get('FAIL_ADD')]:\n"
            "    sys.exit('fleet schedule: its lock was busy (test)')\n"
            f"os.execv(sys.executable, [sys.executable, '-I', {str(HERE / 'schedule.py')!r}, *a])\n"
        )
        return d / "handoff.py"

    def run_faulty(self, *args, **env):
        return subprocess.run(
            [sys.executable, "-I", str(self.faulty()), *args],
            capture_output=True,
            text=True,
            env={**self.env, **env},
            timeout=300,
            check=False,
        )

    def jobs(self) -> list[dict]:
        return json.loads(
            subprocess.run(
                [sys.executable, "-I", str(HERE / "schedule.py"), "list", "--json"],
                capture_output=True,
                text=True,
                env=self.env,
                check=True,
            ).stdout
        )

    def test_a_replace_whose_rm_fails_is_tried_again_by_a_rerun(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        a.write_text(
            json.dumps([{"cron": "18 7,10 * * *", "prompt": "VIP mail watch (Athena)"}])
        )
        self.assertEqual(
            self.run_faulty("import-crons", str(a), str(ids)).returncode, 0
        )
        old = handoff.cron_id("18 7,10 * * *", "VIP mail watch (Athena)")
        new = handoff.cron_id("18 7,10 * * *", "VIP mail watch (Heph)")
        b.write_text(
            json.dumps([{"cron": "18 7,10 * * *", "prompt": "VIP mail watch (Heph)"}])
        )
        r = self.run_faulty("import-crons", str(b), str(ids), FAIL_RM="1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"refused: {old} (18 7,10 * * *) runs beside {new}", r.stdout)
        self.assertIn(old, ids.read_text().split())
        self.assertEqual(sorted(j["id"] for j in self.jobs()), sorted([old, new]))
        r = self.run_faulty("import-crons", str(b), str(ids))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"there: {new}", r.stdout)
        self.assertIn(f"replaced: {old} by {new}", r.stdout)
        self.assertEqual([j["id"] for j in self.jobs()], [new])
        self.assertNotIn(old, ids.read_text().split())

    def test_a_rerun_after_a_bad_entry_removes_nothing(self):
        ids = self.dir / ".cron-prompts-ids"
        a = self.dir / "cron-prompts-1205.json"
        a.write_text(
            json.dumps(
                [
                    {"cron": "18 7,10 * * *", "prompt": "VIP mail watch"},
                    {"cron": "@hourly", "prompt": "mail"},
                ]
            )
        )
        vip = handoff.cron_id("18 7,10 * * *", "VIP mail watch")
        for _ in range(2):
            r = self.run_faulty("import-crons", str(a), str(ids))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertNotIn("replaced:", r.stdout)
            self.assertEqual([j["id"] for j in self.jobs()], [vip])

    def test_a_failed_add_lets_no_other_entry_take_its_twins_place(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        a.write_text(
            json.dumps([{"cron": "0 9 * * *", "prompt": "mail sweep (Athena)"}])
        )
        self.assertEqual(
            self.run_faulty("import-crons", str(a), str(ids)).returncode, 0
        )
        b.write_text(
            json.dumps(
                [
                    {"cron": "0 9 * * *", "prompt": "mail sweep (Heph)"},
                    {"cron": "0 9 * * *", "prompt": "IAAI prep"},
                ]
            )
        )
        twin = handoff.cron_id("0 9 * * *", "mail sweep (Heph)")
        r = self.run_faulty("import-crons", str(b), str(ids), FAIL_ADD=twin)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("replaced:", r.stdout)
        self.assertEqual(
            sorted(j["prompt"] for j in self.jobs()),
            ["IAAI prep", "mail sweep (Athena)"],
        )

    def test_an_earlier_job_removed_by_hand_is_not_waited_on(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        a.write_text(
            json.dumps([{"cron": "18 7,10 * * *", "prompt": "VIP mail watch (Athena)"}])
        )
        self.assertEqual(
            self.run_faulty("import-crons", str(a), str(ids)).returncode, 0
        )
        old = handoff.cron_id("18 7,10 * * *", "VIP mail watch (Athena)")
        subprocess.run(
            [sys.executable, "-I", str(HERE / "schedule.py"), "rm", old],
            capture_output=True,
            env=self.env,
            check=True,
        )
        b.write_text(
            json.dumps([{"cron": "18 7,10 * * *", "prompt": "VIP mail watch (Heph)"}])
        )
        r = self.run_faulty("import-crons", str(b), str(ids))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("added: ", r.stdout)

    def test_a_job_already_there_is_counted_as_the_lists(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        a.write_text(
            json.dumps([{"cron": "18 7,10 * * *", "prompt": "VIP mail watch (Athena)"}])
        )
        self.assertEqual(
            self.run_faulty("import-crons", str(a)).returncode, 0
        )  # no ids yet
        self.assertEqual(
            self.run_faulty("import-crons", str(a), str(ids)).returncode, 0
        )
        b.write_text(
            json.dumps([{"cron": "18 7,10 * * *", "prompt": "VIP mail watch (Heph)"}])
        )
        r = self.run_faulty("import-crons", str(b), str(ids))
        self.assertIn("replaced: ", r.stdout)
        self.assertEqual([j["prompt"] for j in self.jobs()], ["VIP mail watch (Heph)"])

    def test_a_failed_one_shot_add_holds_every_one_shot_time(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        d = dt.date.fromtimestamp(time.time() + 3 * 86400)
        at = f"19 19 {d.day} {d.month} *"
        a.write_text(
            json.dumps(
                [
                    {"cron": at, "prompt": "cap (Athena)"},
                    {"cron": "0 9 * * *", "prompt": "sweep A"},
                ]
            )
        )
        self.assertEqual(
            self.run_faulty("import-crons", str(a), str(ids)).returncode, 0
        )
        b.write_text(
            json.dumps(
                [
                    {"cron": at, "prompt": "cap (Heph)"},
                    {"cron": at, "prompt": "other"},
                    {"cron": "0 9 * * *", "prompt": "sweep B"},
                ]
            )
        )
        r = self.run_faulty(
            "import-crons", str(b), str(ids), FAIL_ADD=handoff.cron_id(at, "cap (Heph)")
        )
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        # The recurring twin is no one-shot: its replace goes ahead.
        self.assertEqual(r.stdout.count("replaced: "), 1, r.stdout)
        self.assertEqual(
            sorted(j["prompt"] for j in self.jobs()),
            ["cap (Athena)", "other", "sweep B"],
        )

    def test_an_entry_listed_twice_still_replaces_its_old_twin(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        a.write_text(json.dumps([{"cron": "0 9 * * *", "prompt": "sweep A"}]))
        self.assertEqual(
            self.run_faulty("import-crons", str(a), str(ids)).returncode, 0
        )
        b.write_text(json.dumps([{"cron": "0 9 * * *", "prompt": "sweep B"}] * 2))
        r = self.run_faulty("import-crons", str(b), str(ids))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.count("added: "), 0, r.stdout)
        self.assertIn("replaced: ", r.stdout)
        self.assertEqual([j["prompt"] for j in self.jobs()], ["sweep B"])
        # Both copies already there (an rm that failed), rerun: still one replace.
        c = self.dir / "cron-prompts-1206.json"
        c.write_text(json.dumps([{"cron": "5 8 * * *", "prompt": "arXiv"}]))
        self.run_faulty("import-crons", str(c), str(ids))
        c.write_text(json.dumps([{"cron": "5 8 * * *", "prompt": "arXiv (Heph)"}] * 2))
        self.assertEqual(
            self.run_faulty("import-crons", str(c), str(ids), FAIL_RM="1").returncode, 1
        )
        r = self.run_faulty("import-crons", str(c), str(ids))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(
            sorted(j["prompt"] for j in self.jobs()), ["arXiv (Heph)", "sweep B"]
        )

    def test_more_than_one_earlier_twin_is_named_for_a_hand_look(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        a.write_text(
            json.dumps(
                [
                    {"cron": "0 9 * * *", "prompt": "sweep A"},
                    {"cron": "0 9 * * *", "prompt": "sweep A2"},
                ]
            )
        )
        self.assertEqual(
            self.run_faulty("import-crons", str(a), str(ids)).returncode, 0
        )
        b.write_text(json.dumps([{"cron": "0 9 * * *", "prompt": "sweep B"}]))
        r = self.run_faulty("import-crons", str(b), str(ids))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.count("kept: "), 1, r.stdout)
        self.assertNotIn("replaced:", r.stdout)
        # A one-to-one replace names nothing for a hand look.
        c = self.dir / "cron-prompts-1206.json"
        c.write_text(json.dumps([{"cron": "5 8 * * *", "prompt": "arXiv"}]))
        self.run_faulty("import-crons", str(c), str(ids))
        c.write_text(json.dumps([{"cron": "5 8 * * *", "prompt": "arXiv (Heph)"}]))
        r = self.run_faulty("import-crons", str(c), str(ids))
        self.assertNotIn("kept: ", r.stdout)
        self.assertIn("replaced: ", r.stdout)

    def test_a_failed_second_list_prints_its_adds_and_keeps_them_as_the_lists(self):
        ids = self.dir / ".cron-prompts-ids"
        a, b = self.dir / "cron-prompts-1204.json", self.dir / "cron-prompts-1205.json"
        z = self.dir / "cron-prompts-1203.json"
        z.write_text(json.dumps([{"cron": "5 8 * * *", "prompt": "arXiv"}]))
        self.assertEqual(
            self.run_faulty("import-crons", str(z), str(ids)).returncode, 0
        )
        a.write_text(json.dumps([{"cron": "0 9 * * *", "prompt": "sweep A"}]))
        r = self.run_faulty(
            "import-crons", str(a), str(ids), FAIL_LIST2=str(self.dir / "n")
        )
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"added: {handoff.cron_id('0 9 * * *', 'sweep A')}", r.stdout)
        # The newer list replaces both: this list's adds and the earlier list's arXiv
        # were saved to the ids though the second list failed.
        b.write_text(
            json.dumps(
                [
                    {"cron": "0 9 * * *", "prompt": "sweep B"},
                    {"cron": "5 8 * * *", "prompt": "arXiv (Heph)"},
                ]
            )
        )
        r = self.run_faulty("import-crons", str(b), str(ids))
        self.assertEqual(r.stdout.count("replaced: "), 2, r.stdout)
        self.assertEqual(
            sorted(j["prompt"] for j in self.jobs()), ["arXiv (Heph)", "sweep B"]
        )

    def test_an_ids_file_that_does_not_read_stops_the_import(self):
        ids = self.dir / ".cron-prompts-ids"
        ids.mkdir()
        a = self.dir / "cron-prompts-1205.json"
        a.write_text(
            json.dumps([{"cron": "18 7,10 * * *", "prompt": "VIP mail watch"}])
        )
        r = self.run_faulty("import-crons", str(a), str(ids))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("does not read", r.stderr)
        self.assertEqual(self.jobs(), [])

    def test_check_and_render_on_a_file_that_does_not_read(self):
        f = self.dir / "handoff.json"
        f.write_text("{")
        self.assertEqual(self.run_("check", str(f)).returncode, 1)
        self.assertEqual(self.run_("render", str(self.dir / "none.json")).returncode, 1)

    def test_import_crons_adds_once_per_content_and_names_refusals(self):
        f = self.dir / "cron-prompts-1205.json"
        # A cron has no year: a day just gone is one 11 months off, past what schedule.py takes.
        ahead, gone = (
            f"19 19 {d.day} {d.month} *"
            for d in (dt.date.today() + dt.timedelta(days=n) for n in (30, -30))
        )
        f.write_text(
            json.dumps(
                [
                    {"cron": "18 7,10 * * *", "prompt": "VIP mail watch"},
                    {"cron": ahead, "prompt": "One-shot: LDQIS cap"},
                    {"cron": gone, "prompt": "One-shot: last month"},
                    {"cron": "@hourly", "prompt": "mail"},
                ]
            )
        )
        r = self.run_("import-crons", str(f))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        vip = handoff.cron_id("18 7,10 * * *", "VIP mail watch")
        self.assertIn(f"added: {vip} (18 7,10 * * *, recurring)", r.stdout)
        once = handoff.cron_id(ahead, "One-shot: LDQIS cap")
        self.assertIn(f"added: {once} ({ahead}, once)", r.stdout)
        self.assertIn(f"({gone}): its time has passed: One-shot: last month", r.stdout)
        self.assertIn("refused: ", r.stdout)
        self.assertIn("a cron expression has 5 fields", r.stdout)
        jobs = json.loads(
            subprocess.run(
                [sys.executable, "-I", str(HERE / "schedule.py"), "list", "--json"],
                capture_output=True,
                text=True,
                env=self.env,
                check=True,
            ).stdout
        )
        self.assertIn(vip, {j["id"] for j in jobs})
        again = self.run_("import-crons", str(f))
        self.assertIn(f"there: {vip} (18 7,10 * * *)\n", again.stdout)
        self.assertEqual(
            sum(
                j["id"] == vip
                for j in json.loads(
                    subprocess.run(
                        [
                            sys.executable,
                            "-I",
                            str(HERE / "schedule.py"),
                            "list",
                            "--json",
                        ],
                        capture_output=True,
                        text=True,
                        env=self.env,
                        check=True,
                    ).stdout
                )
            ),
            1,
        )


MUTANTS = [
    ("a missing section prints None", "a.get('section') or 'Top'", "a.get('section')"),
    (
        "the section's type is unchecked",
        ' and isinstance(x.get("section", ""), str)',
        "",
    ),
    (
        "paused is unchecked",
        "    if not isinstance(paused, list) or not all(",
        "    if False and not all(",
    ),
    (
        "a far week reset is printed",
        'and EPOCH_MIN <= a["weekly_resets_at"] <= EPOCH_MAX',
        "",
    ),
    (
        "any writer is the orchestrator",
        '    if by.get("face") or (sid and sid == o.get("session")):',
        "    if True:",
    ),
    ("an unknown room prints its None", 'else "unknown"', 'else f"{v}%"'),
    (
        "only the first needs-you lines render, uncut too",
        "for a in (asks if cap is None else asks[:ASKS_SHOWN])",
        "for a in asks[:ASKS_SHOWN]",
    ),
    (
        "a missing top field passes",
        'if k not in d:\n            errs.append(f"missing field: {k}")',
        "if False:\n            pass",
    ),
    ("a wrong type passes", "elif not _is(d[k], t):", "elif False:"),
    (
        "a bool passes as a number",
        "if isinstance(v, bool) and t is int:\n        return False",
        "if False:\n        return False",
    ),
    (
        "nested fields unchecked",
        'errs += [f"missing field: {k}.{f}" for f in keys if f not in d[k]]',
        "pass",
    ),
    ("a missing check time passes", 'if s not in d["checked"]:', "if False:"),
    (
        "stale reads as checked",
        "if now - t > WINDOWS[section] or t - now > 60:",
        "if t - now > 60:",
    ),
    ("a time ahead reads as checked", " or t - now > 60:", ":"),
    (
        "write ignores the validator",
        '    if errs:\n        print(f"handoff: refused',
        '    if False:\n        print(f"handoff: refused',
    ),
    ("import adds a duplicate", "        if fid in have:", "        if False:"),
    (
        "the cap counts code points",
        'return len(s.encode("utf-16-le")) // 2',
        "return len(s)",
    ),
    (
        "a new list adds a second job a schedule",
        "        if len(entries) == 1 and len(olds) == 1 and not held:",
        "        if False:",
    ),
    (
        "two entries on a schedule merge",
        "        if len(entries) == 1 and len(olds) == 1 and not held:",
        "        if len(olds) == 1 and not held:",
    ),
    (
        "a job no list added is replaced",
        '        if job.get("id") in ours:',
        "        if True:",
    ),
    (
        "a replace removes the entry's own job",
        "if o != fid and o in by_id]",
        "if o in by_id]",
    ),
    (
        "a failed rm passes",
        'a rerun of this list tries again"\n            )\n            rc = 1',
        'a rerun of this list tries again"\n            )\n            pass',
    ),
    (
        "a failed rm forgets the old id",
        '        if len(entries) == 1 and len(olds) == 1 and not held:\n            r = run(["rm", olds[0]])\n',
        '        if len(entries) == 1 and len(olds) == 1 and not held:\n            r = run(["rm", olds[0]])\n            ours.discard(olds[0])\n',
    ),
    (
        "an entry there is not counted as ours",
        '                print(f"there: {fid} ({cron})")\n            ours.add(fid)\n',
        '                print(f"there: {fid} ({cron})")\n',
    ),
    (
        "a failed one-shot add holds no one-shot time",
        ' or (k.startswith("at ") and "at" in failed)',
        "",
    ),
    (
        "an entry listed twice is placed twice",
        "            if all(e[0] != fid for e in placed):",
        "            if True:",
    ),
    (
        "the adds before a failed list go unsaid",
        "    if now is None:\n        for e in placed:",
        "    if now is None:\n        for e in []:",
    ),
    (
        "a failed second list saves no ids",
        "        save_ids()  # the adds are this list's, so a newer list replaces them\n",
        "",
    ),
    (
        "the kept line fires on a one-to-one replace",
        "if len(entries) == 1 and len(olds) > 1 and not held:",
        "if len(entries) == 1 and len(olds) >= 1 and not held:",
    ),
    (
        "a failed one-shot add holds recurring keys too",
        'held = k in failed or (k.startswith("at ") and "at" in failed)',
        'held = k in failed or "at" in failed',
    ),
    (
        "a duplicate is told by this run's adds",
        "            if all(e[0] != fid for e in placed):",
        "            if fid not in added_now:",
    ),
    (
        "a failed second list keeps only its adds",
        "        save_ids()  # the adds are this list's",
        "        ours.intersection_update(added_now)\n        save_ids()  # the adds are this list's",
    ),
    (
        "a failed add holds nothing",
        'held = k in failed or (k.startswith("at ") and "at" in failed)',
        "held = False",
    ),
    (
        "an unreadable ids file reads as none",
        "            return 1\n    earlier",
        "            pass\n    earlier",
    ),
    (
        "every one-shot is one schedule",
        "else f\"at {j.get('at') or j.get('next')}\"",
        'else "at"',
    ),
    (
        "a passed one-shot fails the import",
        'if once and "has passed" in why:',
        "if False:",
    ),
    (
        "check accepts what does not render",
        "    if not errs:\n        # Valid means it renders",
        "    if False:\n        # Valid means it renders",
    ),
    ("a section not read reads as checked", "    if t == 0:\n", "    if False:\n"),
]


def mutate() -> int:
    text = SRC.read_text()
    bad = [m for m in MUTANTS if text.count(m[1]) != 1]
    for name, old, _ in bad:
        print(f"  BAD       {name}: its text is in handoff.py {text.count(old)} times")
    if bad:
        return 1

    def fails(code: str) -> bool:
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "handoff.py"
            m.write_text(code)
            for beside in ("schedule.py", "stopped.py", "plain_text.py"):
                shutil.copy(HERE / beside, d)
            return bool(
                subprocess.run(
                    [sys.executable, "-I", __file__],
                    env={**os.environ, "HANDOFF_PY": str(m)},
                    capture_output=True,
                    text=True,
                    timeout=600,
                    check=False,
                ).returncode
            )

    if fails(text):
        print("the unmutated copy fails, so no mutant runs")
        return 1
    survived = 0
    with ThreadPoolExecutor(3) as pool:
        ran = pool.map(lambda m: fails(text.replace(m[1], m[2])), MUTANTS)
        for (name, _, _), killed in zip(MUTANTS, ran):
            survived += not killed
            print(f"  {'killed  ' if killed else 'SURVIVED'}  {name}", flush=True)
    print(f"\n{len(MUTANTS) - survived} of {len(MUTANTS)} mutants killed")
    return 1 if survived else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--mutate"]:
        sys.exit(mutate())
    unittest.main(argv=sys.argv[:1], verbosity=1, failfast="HANDOFF_PY" in os.environ)
