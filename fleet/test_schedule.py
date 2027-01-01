"""Tests for schedule.py (`fleet schedule`) with a fake `fleet send` and a scratch state folder.
Run: python3 -I fleet/test_schedule.py"""

import datetime as dt
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ["TZ"] = "America/New_York"
time.tzset()
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

isolate.here()  # before anything reads a default: never this machine's own fleet
sys.path.insert(0, str(HERE))
import schedule  # noqa: E402

FAKE_SEND = """#!/usr/bin/env bash
printf '%s\\n' "$1" >>"$SEND_LOG.panes"
cat >>"$SEND_LOG"
printf '\\n---\\n' >>"$SEND_LOG"
[[ -n ${SEND_HOOK:-} ]] && eval "$SEND_HOOK"
echo "${SEND_RESULT:-sent}"
"""
FAKE_SYSTEMCTL = """#!/usr/bin/env bash
exit "${TIMER_RC:-0}"
"""
# lib.sh's orch_runs stand-in: his recorded pane, unless the test says he left it.
FAKE_ORCH = """#!/usr/bin/env bash
[[ -e $FLEET_STATE/not-running ]] && exit 1
cat "$FLEET_STATE/orchestrator.pane"
"""


def at(text: str) -> float:
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M").timestamp()


class Cron(unittest.TestCase):
    def nxt(self, expr: str, after: str) -> str:
        return dt.datetime.fromtimestamp(schedule.next_cron(expr, at(after))).strftime(
            "%Y-%m-%d %H:%M"
        )

    def test_lists_and_hours(self):
        self.assertEqual(
            self.nxt("18 7,10,13,16,19,22 * * *", "2026-12-02 13:18"),
            "2026-12-02 16:18",
        )
        self.assertEqual(
            self.nxt("18 7,10,13,16,19,22 * * *", "2026-12-02 22:30"),
            "2026-12-03 07:18",
        )

    def test_steps_and_ranges(self):
        self.assertEqual(
            self.nxt("*/15 * * * *", "2026-12-02 13:16"), "2026-12-02 13:30"
        )
        self.assertEqual(
            self.nxt("0 9-17/4 * * *", "2026-12-02 13:00"), "2026-12-02 17:00"
        )
        self.assertEqual(
            self.nxt("5/20 * * * *", "2026-12-02 13:30"), "2026-12-02 13:45"
        )

    def test_day_of_week_and_month(self):
        # 2026-12-02 is a Wednesday; 7 is Sunday as 0 is.
        self.assertEqual(
            self.nxt("17 19 * * 6", "2026-12-02 12:00"), "2026-12-05 19:17"
        )
        self.assertEqual(self.nxt("0 8 * * 7", "2026-12-02 12:00"), "2026-12-06 08:00")
        # Both set: either matches (cron's rule), so the 3rd (Thu) comes before Sunday the 6th.
        self.assertEqual(self.nxt("0 8 3 * 0", "2026-12-02 12:00"), "2026-12-03 08:00")
        self.assertEqual(self.nxt("0 8 1 1 *", "2026-12-02 12:00"), "2027-01-01 08:00")

    def test_strictly_after(self):
        self.assertEqual(
            self.nxt("30 13 * * *", "2026-12-02 13:30"), "2026-12-03 13:30"
        )

    def test_fall_back_hour_never_due_in_the_past(self):
        # 2026-11-01 01:05 EST, the second pass of New York's repeated hour.
        after = dt.datetime(2026, 11, 1, 1, 5, fold=1).timestamp()
        self.assertGreater(schedule.next_cron("*/5 * * * *", after), after)

    def test_refused(self):
        for bad in (
            "60 * * * *",
            "* 24 * * *",
            "* * 0 * *",
            "a * * * *",
            "* * * *",
            "*/0 * * * *",
            "5-1 * * * *",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                schedule.parse_cron(bad)
        with self.assertRaises(ValueError):
            schedule.next_cron("0 0 30 2 *", at("2026-12-02 12:00"))

    def test_in_rounds_up_to_the_minute(self):
        base = at("2026-12-02 13:00") + 10
        self.assertEqual(schedule.parse_at("20m", base), at("2026-12-02 13:21"))
        self.assertEqual(
            schedule.parse_at("2026-12-03 16:27", base), at("2026-12-03 16:27")
        )
        with self.assertRaises(ValueError):
            schedule.parse_at("tomorrow", base)


class SendTimeout(unittest.TestCase):
    """#770: a send past SEND_TIMEOUT_S is stopped whole; it says timeout once its paste
    began (FLEET_SEND_MARK written), else timeout-unpasted."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.typed = self.dir / "typed"
        self.saved = (os.environ.get("FLEET_SEND_CMD"), schedule.SEND_TIMEOUT_S, schedule.STATE)
        schedule.STATE = self.dir  # the mark goes here, never in the live state folder
        schedule.SEND_TIMEOUT_S = 0.3

    def tearDown(self):
        cmd, schedule.SEND_TIMEOUT_S, schedule.STATE = self.saved
        if cmd is None:
            os.environ.pop("FLEET_SEND_CMD", None)
        else:
            os.environ["FLEET_SEND_CMD"] = cmd
        self.tmp.cleanup()

    def send_with(self, body: str) -> str:
        send = self.dir / "send"
        send.write_text("#!/usr/bin/env bash\n" + body)
        send.chmod(0o755)
        os.environ["FLEET_SEND_CMD"] = str(send)
        return schedule.send("%1", "x")

    def test_timeout_after_the_paste_began_stops_the_typing_subshell(self):
        # Like send.sh: the typing runs in a subshell under the bash that was started,
        # and deliver_now marks FLEET_SEND_MARK before its paste.
        t0 = time.monotonic()
        got = self.send_with(
            f'got=$( (: >"$FLEET_SEND_MARK"; sleep 1.5; : >\'{self.typed}\'; echo sent) )\necho "$got"\n'
        )
        self.assertEqual(got, "timeout")
        self.assertLess(time.monotonic() - t0, 1.2)
        time.sleep(2)
        self.assertFalse(self.typed.exists(), "the subshell typed after the timeout")
        self.assertEqual(list(self.dir.glob(".send-mark-*")), [])

    def test_timeout_before_the_paste_says_unpasted(self):
        got = self.send_with(
            f'got=$( (sleep 1.5; : >"$FLEET_SEND_MARK"; : >\'{self.typed}\'; echo sent) )\necho "$got"\n'
        )
        self.assertEqual(got, "timeout-unpasted")
        time.sleep(2)
        self.assertFalse(self.typed.exists(), "the subshell typed after the timeout")

    def test_a_send_that_finishes_says_what_it_printed(self):
        self.assertEqual(self.send_with("cat >/dev/null\necho queued\n"), "queued")
        self.assertEqual(list(self.dir.glob(".send-mark-*")), [])


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.state = self.dir / "state"
        self.state.mkdir()
        send = self.dir / "send"
        send.write_text(FAKE_SEND)
        send.chmod(0o755)
        orch = self.dir / "orch"
        orch.write_text(FAKE_ORCH)
        orch.chmod(0o755)
        sc = self.dir / "systemctl"
        sc.write_text(FAKE_SYSTEMCTL)
        sc.chmod(0o755)
        self.log = self.dir / "sent"
        self.env = {
            **os.environ,
            "FLEET_STATE": str(self.state),
            "FLEET_SEND_CMD": str(send),
            "FLEET_ORCH_PANE_CMD": str(orch),
            "FLEET_SYSTEMCTL": str(sc),
            "SEND_LOG": str(self.log),
            "TZ": "America/New_York",
        }
        (self.state / "orchestrator.pane").write_text("%23\n")

    def tearDown(self):
        self.tmp.cleanup()

    def run_(self, *args, now="2026-12-02 13:00", **env):
        e = {**self.env, "FLEET_NOW": str(at(now)), **env}
        return subprocess.run(
            [sys.executable, "-I", str(HERE / "schedule.py"), *args],
            env=e,
            capture_output=True,
            text=True,
        )

    def jobs(self):
        return {
            j["id"]: j
            for j in json.loads((self.state / "schedule.json").read_text())["jobs"]
        }

    def sent(self):
        return self.log.read_text() if self.log.exists() else ""

    def test_add_list_rm(self):
        r = self.run_(
            "add",
            "vip-mail",
            "--cron",
            "18 7,10,13 * * *",
            "--prompt",
            "check VIP mail",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("added vip-mail: next Wed 12-02 13:18", r.stdout)
        r = self.run_(
            "add",
            "vip-mail",
            "--cron",
            "19 7,10,13 * * *",
            "--prompt",
            "check VIP mail",
        )
        self.assertIn("replaced vip-mail", r.stdout)
        self.assertEqual(len(self.jobs()), 1)
        self.run_("add", "quiz", "--at", "2026-12-03 16:27", "--prompt", "quiz watch")
        out = self.run_("list").stdout
        self.assertLess(out.index("vip-mail"), out.index("quiz"))
        self.assertEqual(self.run_("rm", "quiz", "nope").returncode, 1)
        self.assertEqual(list(self.jobs()), ["vip-mail"])

    def test_add_refuses(self):
        self.assertEqual(
            self.run_("add", "Bad Id", "--in", "5m", "--prompt", "x").returncode, 2
        )
        self.assertEqual(
            self.run_(
                "add", "x", "--at", "2026-12-01 10:00", "--prompt", "x"
            ).returncode,
            2,
        )
        self.assertEqual(
            self.run_("add", "x", "--cron", "61 * * * *", "--prompt", "x").returncode, 2
        )
        self.assertEqual(
            self.run_("add", "x", "--in", "5m", "--prompt", "  ").returncode, 2
        )
        self.assertEqual(
            self.run_(
                "add", "x", "--in", "5m", "--prompt-file", "/nonexistent"
            ).returncode,
            2,
        )
        self.assertFalse((self.state / "schedule.json").exists())

    def test_tick_sends_due_jobs_as_one_message(self):
        self.run_(
            "add", "vip", "--cron", "18 13,16 * * *", "--prompt", "check VIP mail"
        )
        self.run_("add", "quiz", "--at", "2026-12-02 13:18", "--prompt", "quiz watch")
        self.run_("add", "later", "--at", "2026-12-02 15:00", "--prompt", "later")
        self.run_("tick", now="2026-12-02 13:17")
        self.assertEqual(self.sent(), "")
        r = self.run_("tick", now="2026-12-02 13:18")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.dir / "sent.panes").read_text(), "%23\n")
        self.assertIn("[fleet schedule: vip] check VIP mail", self.sent())
        self.assertIn("[fleet schedule: quiz] quiz watch", self.sent())
        self.assertNotIn("later", self.sent())
        jobs = self.jobs()
        self.assertNotIn("quiz", jobs)  # a one-shot goes once sent
        self.assertEqual(jobs["vip"]["next"], at("2026-12-02 16:18"))
        self.run_("tick", now="2026-12-02 13:19")
        self.assertEqual(self.sent().count("check VIP mail"), 1)

    def test_held_until_it_reaches_the_pane(self):
        self.run_(
            "add", "vip", "--cron", "18 13,16 * * *", "--prompt", "check VIP mail"
        )
        self.run_("tick", now="2026-12-02 13:18", SEND_RESULT="not-pasted")
        self.assertEqual(self.jobs()["vip"]["held"], "not-pasted")
        self.assertEqual(self.jobs()["vip"]["next"], at("2026-12-02 13:18"))
        # Delivered late, once, and the missed 16:18 collapses into it.
        self.run_("tick", now="2026-12-02 16:40")
        self.assertIn("[fleet schedule: vip, late: due Wed 12-02 13:18]", self.sent())
        self.assertNotIn("held", self.jobs()["vip"])
        self.assertEqual(self.jobs()["vip"]["next"], at("2026-12-03 13:18"))

    def test_left_in_the_box_counts_as_delivered(self):
        for result in ("held", "mixed", "queued", "kept"):
            with self.subTest(result=result):
                self.run_("add", "once", "--at", "2026-12-02 13:18", "--prompt", "x")
                self.run_("tick", now="2026-12-02 13:18", SEND_RESULT=result)
                self.assertNotIn("once", self.jobs())

    def test_a_send_that_timed_out_is_not_sent_again(self):
        # It may have typed the text before the timeout; a resend would deliver it twice.
        self.run_("add", "once", "--at", "2026-12-02 13:18", "--prompt", "x")
        self.run_(
            "add", "vip", "--cron", "18 13,16 * * *", "--prompt", "check VIP mail"
        )
        self.run_("tick", now="2026-12-02 13:18", SEND_RESULT="timeout")
        jobs = self.jobs()
        self.assertNotIn("once", jobs)
        self.assertNotIn("held", jobs["vip"])
        self.assertEqual(jobs["vip"]["next"], at("2026-12-02 16:18"))
        self.run_("tick", now="2026-12-02 13:19")
        self.assertEqual(self.sent().count("check VIP mail"), 1)
        events = [
            json.loads(line).get("event")
            for line in (self.state / "log/fleet.log").read_text().splitlines()
        ]
        self.assertIn("fleet.schedule.timeout", events)
        self.assertNotIn("fleet.schedule.fired", events)

    def test_a_send_stopped_before_its_paste_is_held_and_sent_again(self):
        # Nothing was typed (a tmux call hung before the paste).
        self.run_("add", "once", "--at", "2026-12-02 13:18", "--prompt", "quiz watch")
        self.run_("tick", now="2026-12-02 13:18", SEND_RESULT="timeout-unpasted")
        self.assertEqual(self.jobs()["once"]["held"], "timeout-unpasted")
        self.run_("tick", now="2026-12-02 13:19")
        self.assertNotIn("once", self.jobs())
        self.assertEqual(self.sent().count("quiz watch"), 2)

    def test_no_send_while_a_rotation_waits_for_quiet_or_without_orchestrator(self):
        self.run_("add", "once", "--at", "2026-12-02 13:18", "--prompt", "x")
        sid = "aaaaaaaa-0000-4000-8000-000000000001"
        (self.state / "orchestrator.session").write_text(sid + "\n")
        rotate = self.state / "orchestrator.rotate"
        # A rotation whose move waits for quiet holds every send, so the fleet's
        # own sends never keep that quiet from elapsing.
        rotate.write_text(f"{sid}\tcompaction (auto)\t{int(at('2026-12-02 13:15'))}\thold\n")
        self.run_("tick", now="2026-12-02 13:18")
        self.assertEqual(self.sent(), "")
        self.assertEqual(self.jobs()["once"]["held"], "rotating")
        # A mark for an older session, one an hour old (a service that stopped mid-hold),
        # one merely due (the hook's), and one whose move gave up hold nothing.
        for line in (
            f"aaaaaaaa-0000-4000-8000-0000000000ee\tx\t{int(at('2026-12-02 13:15'))}\thold\n",
            f"{sid}\tx\t{int(at('2026-12-02 12:18'))}\thold\n",
            f"{sid}\tx\t{int(at('2026-12-02 13:15'))}\n",
            f"{sid}\tx\t{int(at('2026-12-02 13:15'))}\tgave-up\n",
        ):
            with self.subTest(mark=line):
                rotate.write_text(line)
                self.run_("tick", now="2026-12-02 13:18", SEND_RESULT="limited")
                self.assertEqual(self.jobs()["once"]["held"], "limited")
        rotate.unlink()
        self.log.unlink()
        Path(f"{self.log}.panes").unlink()
        (self.state / "orchestrator.pane").write_text("not-a-pane\n")
        self.run_("tick", now="2026-12-02 13:19")
        self.assertEqual(self.jobs()["once"]["held"], "no-orchestrator")
        (self.state / "orchestrator.pane").write_text("%30\n")
        # His record names a pane he no longer runs in (a tmux restart gave its id away).
        (self.state / "not-running").write_text("")
        self.run_("tick", now="2026-12-02 13:20")
        self.assertEqual(self.sent(), "")
        self.assertEqual(self.jobs()["once"]["held"], "no-orchestrator")
        (self.state / "not-running").unlink()
        self.run_("tick", now="2026-12-02 13:20")
        self.assertEqual((self.dir / "sent.panes").read_text(), "%30\n")
        self.assertNotIn("once", self.jobs())

    def test_the_hold_counts_the_rotations_earlier_stints(self):
        # The senders' own cap (the service stopped mid-hold) adds HELD,
        # the rotation's earlier stints, to this stint, as the service's give-up does.
        self.run_("add", "once", "--at", "2026-12-02 13:18", "--prompt", "x")
        sid = "aaaaaaaa-0000-4000-8000-000000000001"
        (self.state / "orchestrator.session").write_text(sid + "\n")
        rotate = self.state / "orchestrator.rotate"
        hat = int(at("2026-12-02 13:15"))  # 180 s before the tick
        rotate.write_text(f"{sid}\tx\t{hat - 9000}\thold\t{hat}\t0\t3419\n")
        self.run_("tick", now="2026-12-02 13:18")
        self.assertEqual(self.jobs()["once"]["held"], "rotating")
        rotate.write_text(f"{sid}\tx\t{hat - 9000}\thold\t{hat}\t0\t3420\n")
        self.run_("tick", now="2026-12-02 13:18")
        self.assertNotIn("once", self.jobs())

    def test_a_one_shot_whose_time_passed_is_refused(self):
        # A cron has no year; a one-shot whose date passed would match a year on.
        r = self.run_("add", "q1", "--cron", "5 12 2 12 *", "--once", "--prompt", "x")
        self.assertEqual(r.returncode, 2)
        self.assertIn("a one-shot whose time has passed", r.stderr)
        self.assertEqual(
            self.run_(
                "add", "q2", "--cron", "5 14 2 12 *", "--once", "--prompt", "x"
            ).returncode,
            0,
        )
        self.assertEqual(self.jobs()["q2"]["next"], at("2026-12-02 14:05"))

    def test_a_job_that_does_not_read_is_kept_never_dropped(self):
        # A hand edit that breaks a job leaves it in the file, and list says so.
        bad = {"id": "Bad Id", "prompt": "x", "next": 1.5}
        (self.state / "schedule.json").write_text(
            json.dumps({"version": 1, "jobs": [bad]})
        )
        self.run_("add", "good", "--in", "20m", "--prompt", "x")
        self.run_("tick", now="2026-12-02 13:30")
        kept = json.loads((self.state / "schedule.json").read_text())["jobs"]
        self.assertIn(bad, kept)
        self.assertIn("1 job(s)", self.run_("list").stderr)

    def test_cron_once_is_its_next_match_only(self):
        r = self.run_(
            "add", "quiz", "--cron", "27 16 3 12 *", "--once", "--prompt", "q"
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        j = self.jobs()["quiz"]
        self.assertEqual(
            (j["at"], j["next"], "cron" in j),
            (int(at("2026-12-03 16:27")),) * 2 + (False,),
        )
        r = self.run_("add", "x", "--at", "2026-12-03 16:27", "--once", "--prompt", "q")
        self.assertEqual(r.returncode, 2)

    def test_hand_edited_jobs_never_loop(self):
        # One with no prompt is skipped and kept as it is (never dropped unread); one whose
        # cron never matches again is dropped once sent, not resent every minute.
        jobs = [
            {"id": "noprompt", "next": int(at("2026-12-02 13:00"))},
            {
                "id": "never",
                "prompt": "p",
                "cron": "0 0 30 2 *",
                "next": int(at("2026-12-02 13:00")),
            },
        ]
        (self.state / "schedule.json").write_text(
            json.dumps({"version": 1, "jobs": jobs})
        )
        self.run_("tick", now="2026-12-02 13:01")
        self.assertIn("[fleet schedule: never]", self.sent())
        self.assertNotIn("noprompt", self.sent())
        self.assertEqual(list(self.jobs()), ["noprompt"])

    def test_a_job_replaced_during_the_send_is_kept(self):
        self.run_("add", "vip", "--cron", "18 13,16 * * *", "--prompt", "old")
        hook = f'FLEET_NOW={at("2026-12-02 13:18")} "{sys.executable}" -I "{HERE}/schedule.py" add vip --cron "0 20 * * *" --prompt new >/dev/null'
        self.run_("tick", now="2026-12-02 13:18", SEND_HOOK=hook)
        job = self.jobs()["vip"]
        self.assertEqual((job["cron"], job["prompt"]), ("0 20 * * *", "new"))
        self.assertNotIn("fired", job)

    def test_a_second_pass_at_once_does_nothing(self):
        self.run_("add", "once", "--at", "2026-12-02 13:18", "--prompt", "x")
        with (self.state / ".schedule-tick.lock").open("a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            self.assertEqual(self.run_("tick", now="2026-12-02 13:18").returncode, 0)
        self.assertEqual(self.sent(), "")
        self.assertIn("once", self.jobs())

    def test_doctor(self):
        self.assertEqual(self.run_("--doctor").stdout.split("\t")[0], "ok")
        self.assertTrue(
            self.run_("--doctor", TIMER_RC="3").stdout.startswith(
                "FAIL\ttimer not active"
            )
        )
        self.run_("add", "vip", "--cron", "18 13 * * *", "--prompt", "x")
        self.assertIn("next vip at Wed 12-02 13:18", self.run_("--doctor").stdout)
        self.run_("tick", now="2026-12-02 13:18", SEND_RESULT="limited")
        line = self.run_("--doctor", now="2026-12-02 13:40").stdout
        self.assertTrue(
            line.startswith("warn\tvip overdue since Wed 12-02 13:18 (limited)"), line
        )
        (self.state / "schedule.json").write_text("{")
        self.assertTrue(self.run_("--doctor").stdout.startswith("FAIL"))

    def test_logged_with_events(self):
        self.run_("add", "once", "--at", "2026-12-02 13:18", "--prompt", "x")
        self.run_("tick", now="2026-12-02 13:18", SEND_RESULT="limited")
        self.run_("tick", now="2026-12-02 13:19", SEND_RESULT="limited")
        self.run_("tick", now="2026-12-02 13:20")
        events = [
            json.loads(line).get("event")
            for line in (self.state / "log/fleet.log").read_text().splitlines()
        ]
        self.assertEqual(
            events,
            ["fleet.schedule.added", "fleet.schedule.held", "fleet.schedule.fired"],
        )


if __name__ == "__main__":
    unittest.main()
