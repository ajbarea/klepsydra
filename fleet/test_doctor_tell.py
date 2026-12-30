"""Tests for doctor_tell.py (what fleet doctor tells the orchestrator, and what is put off) and guard_behind.py.

    python3 -I fleet/test_doctor_tell.py            the cases
    python3 -I fleet/test_doctor_tell.py --mutate   each rule broken in a copy: a case must then fail
"""

import contextlib
import fcntl
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tests"))
import isolate  # noqa: E402

CODE = os.environ.get("TELL_CODE") or str(HERE)  # a broken copy, for --mutate
isolate.here()  # before anything reads a default: never this machine's own folders
sys.path.insert(1, CODE)
import doctor_tell as tell  # noqa: E402
import guard_behind  # noqa: E402

T0 = 1_798_030_000  # 2026-12-23, about noon UTC
DAY = 86400


def row(check: str = "briefs", detail: str = "stale: a.src", status: str = "warn", who: str = "orchestrator", do: str = "-", about: str = "") -> str:
    return "\t".join((status, check, who, do, about or detail, detail))


class Case(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.top = Path(tempfile.mkdtemp(prefix="fleet-tell-"))
        self.addCleanup(shutil.rmtree, self.top)
        at = {"STATE": self.top, "SEEN": self.top / "seen.json", "PUT_OFF": self.top / "off.json", "LOCK": self.top / "lock"}
        for patch in (mock.patch.multiple(tell, **at), mock.patch.dict(os.environ, FLEET_NOW=str(T0))):
            patch.start()
            self.addCleanup(patch.stop)

    def at(self, seconds: float) -> None:
        os.environ["FLEET_NOW"] = str(T0 + seconds)

    def run_with(self, *rows: str, lands: bool = True) -> str:
        """One run of the timer: the message it gives, which gets there unless it does not land."""
        said = tell.plan(list(rows))
        if said and lands:
            tell.sent()
        return said

    def main(self, *args: str, stdin: str = "") -> tuple[int, str, str]:
        out, err = (io.TextIOWrapper(io.BytesIO(), encoding="utf-8") for _ in range(2))
        with (
            mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8", "surrogateescape")))),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = tell.main(list(args))
        return code, *(f.buffer.getvalue().decode() if not f.flush() else "" for f in (out, err))


class Told(Case):
    def test_a_new_warning_is_told_at_its_second_run_and_never_again(self):
        self.assertEqual(self.run_with(row()), "")
        self.assertEqual(self.run_with(row()), "fleet-watch: the fleet doctor found 1 new problem:\n- warning, briefs: stale: a.src. For you.")
        for _ in range(3):
            self.assertEqual(self.run_with(row()), "")

    def test_one_run_only_is_not_told(self):
        for _ in range(3):  # and does not add up
            self.assertEqual(self.run_with(row()), "")
            self.assertEqual(self.run_with(), "")
            self.assertEqual(self.run_with(), "")

    def test_two_runs_with_a_good_one_between_are_not_in_a_row(self):
        self.run_with(row())
        self.run_with()
        self.assertEqual(self.run_with(row()), "")

    def test_a_changed_number_is_not_new(self):
        for n in (3, 4, 5):
            said = self.run_with(row(detail=f"last pass {n} s ago", about="last pass ago"))
        self.assertEqual(said, "")

    def test_two_at_once_go_in_one_message_with_the_failure_first(self):
        both = [row(do="fleet brief --refresh a.src"), row("agents", "sessions gone: w: fleet recover", "FAIL", do="fleet recover")]
        self.run_with(*both)
        self.assertEqual(
            self.run_with(*both),
            "fleet-watch: the fleet doctor found 2 new problems:\n"
            "- failure, agents: sessions gone: w. For you: fleet recover\n"
            "- warning, briefs: stale: a.src. For you: fleet brief --refresh a.src",
        )

    def test_a_new_one_beside_an_old_one_is_told_alone(self):
        names = "\x1f".join
        for _ in range(2):
            self.run_with(row("done reports", "unread: a", about="a"))
        self.assertEqual(self.run_with(row("done reports", "unread: a, b", about=names("ab"))), "")
        self.assertEqual(self.run_with(row("done reports", "unread: a, b", about=names("ab"))).count("\n"), 1)
        for left in ("b", "b"):
            self.assertEqual(self.run_with(row("done reports", f"unread: {left}", about=left)), "")

    def test_several_subjects_of_one_line_are_one_problem(self):
        two = row("agents", "gone: a b", "FAIL", about="a\x1fb")
        self.run_with(two)
        self.assertEqual(self.run_with(two), "fleet-watch: the fleet doctor found 1 new problem:\n- failure, agents: gone: a b. For you.")

    def test_a_warning_that_becomes_a_failure_is_told_again_after_two_runs(self):
        for _ in range(2):
            self.run_with(row(about="x"))
        self.assertEqual(self.run_with(row(status="FAIL", about="x")), "")
        self.assertIn("- failure, briefs", self.run_with(row(status="FAIL", about="x")))
        self.assertEqual(self.run_with(row(status="FAIL", about="x")), "")
        self.assertEqual(self.run_with(row(about="x")), "")  # and back is nothing new

    def test_the_end_of_a_failure_is_told_once_after_two_runs(self):
        for _ in range(2):
            self.run_with(row("agents", "gone: a", "FAIL"))
        self.assertEqual(self.run_with(), "")
        self.assertEqual(self.run_with(), "fleet-watch: fleet doctor: no longer failing: agents")
        self.assertEqual(self.run_with(), "")

    def test_an_end_that_got_there_leaves_nothing(self):
        for rows in ([row(status="FAIL")], [row(status="FAIL")], [], []):
            self.run_with(*rows)
        self.assertEqual(tell.problems(), [])

    def test_a_failure_that_returns_once_its_end_was_told_is_new(self):
        bad = row("agents", "gone: a", "FAIL")
        said = [self.run_with(*r) for r in ([bad], [bad], [], [], [bad], [bad])]
        self.assertEqual([bool(x) for x in said], [False, True, False, True, False, True])

    def test_the_end_of_a_warning_is_not_told(self):
        for _ in range(2):
            self.run_with(row())
        self.assertEqual([self.run_with() for _ in range(3)], ["", "", ""])

    def test_a_check_that_still_fails_for_another_reason_has_not_cleared(self):
        for _ in range(2):
            self.run_with(row("agents", "gone: a b", "FAIL", about="a\x1fb"))
        self.assertEqual([self.run_with(row("agents", "gone: b", "FAIL", about="b")) for _ in range(3)], ["", "", ""])

    def test_a_failure_that_blinks_is_neither_cleared_nor_new(self):
        bad = row("phone wall", "no answer", "FAIL")
        for _ in range(2):
            self.run_with(bad)
        self.assertEqual([self.run_with(*r) for r in ([], [bad], [], [bad], [bad])], [""] * 5)

    def test_a_new_one_and_an_end_share_a_message(self):
        for _ in range(2):
            self.run_with(row("agents", "gone: a", "FAIL"))
        self.run_with(row())
        self.assertEqual(
            self.run_with(row()),
            "fleet-watch: the fleet doctor found 1 new problem:\n- warning, briefs: stale: a.src. For you.\n- no longer failing: agents",
        )

    def test_what_did_not_get_there_is_said_again_until_it_does(self):
        self.run_with(row())
        said = [self.run_with(row(), lands=False) for _ in range(3)]
        self.assertEqual(len(set(said)), 1)
        self.assertIn("briefs", said[0])
        self.assertEqual(self.run_with(row()), said[0])
        self.assertEqual(self.run_with(row()), "")

    def test_an_end_that_did_not_get_there_is_said_again_and_dropped_when_it_fails_anew(self):
        bad = row("agents", "gone: a", "FAIL")
        for _ in range(2):
            self.run_with(bad)
        self.run_with()
        for _ in range(3):
            self.assertIn("no longer failing: agents", self.run_with(lands=False))
        self.assertEqual(self.run_with(bad), "")
        self.assertEqual(self.run_with(bad), "")

    def test_one_that_ends_before_it_got_there_is_dropped(self):
        self.run_with(row())
        self.assertTrue(self.run_with(row(), lands=False))
        self.assertEqual([self.run_with(), self.run_with()], ["", ""])

    def test_a_first_run_after_an_install_tells_nothing_and_the_second_all_that_stands(self):
        rows = [row(), row("voices", "off"), row("agents", "gone", "FAIL")]
        self.assertEqual(self.run_with(*rows), "")
        self.assertIn("found 3 new problems", self.run_with(*rows))

    def test_what_passes_by_itself_is_never_told_nor_its_end(self):
        for _ in range(3):
            self.assertEqual(self.run_with(row("remote control %1", "off", "FAIL", who="nobody")), "")
        self.assertEqual([self.run_with() for _ in range(3)], ["", "", ""])

    def test_what_only_the_user_can_do_says_so_with_the_whole_command(self):
        do = "AJ runs, in PowerShell: $env:X=''; wsl.exe " + "y" * 400
        rows = row("fleet guard", "3 commits behind: " + do, who="user", do=do)
        self.run_with(rows)
        self.assertEqual(self.run_with(rows).split("\n")[1], "- warning, fleet guard: 3 commits behind. For AJ: " + do.removeprefix("AJ runs, "))

    def test_a_long_one_is_cut_and_many_are_named(self):
        long = row("a", "z" * 900)
        self.run_with(long)
        self.assertLess(len(self.run_with(long)), 450)
        many = [row(f"check {i}", "bad", "FAIL" if i == 11 else "warn") for i in range(12)]
        self.run_with(*many)
        said = self.run_with(*many).split("\n")
        self.assertEqual(len(said), 10)
        self.assertIn("check 11", said[1])
        self.assertEqual(said[-1], "- and 4 more, which `fleet doctor` spells out: check 7, check 8, check 9, check 10")

    def test_a_code_in_a_name_does_not_reach_the_terminal(self):
        bad = row("x\x1b[2J", "a\x1b]0;t\x07b", do="kill \x1b1")
        self.run_with(bad)
        self.assertTrue(all(c.isprintable() or c == "\n" for c in self.run_with(bad)))

    def test_a_state_that_does_not_read_is_a_first_run(self):
        for bad in ("", "{", "{}", "5", "[1]", '[{"check": "briefs"}]', '[{"check": "briefs", "about": "stale: a.src", "status": 1}]'):
            tell.SEEN.write_text(bad)
            self.assertEqual(self.run_with(row()), "", bad)
            self.assertIn("briefs", self.run_with(row()), bad)

    def test_the_commands_the_doctor_runs(self):
        both = row() + "\n" + row("caf\udce9", "bad") + "\n"  # a byte that is no UTF-8
        self.assertEqual(self.main("plan", stdin=both), (0, "\n", ""))
        self.assertIn("found 2 new", self.main("plan", stdin=both)[1])
        self.assertEqual(self.main("sent"), (0, "", ""))
        self.assertEqual(self.main("plan", stdin=both), (0, "\n", ""))
        self.assertEqual(self.main("plan", stdin="\n"), (0, "\n", ""))  # nothing wrong: one empty line
        self.assertEqual(self.main("else")[0], 2)


    def test_a_check_that_could_not_look_says_nothing_of_what_it_found(self):
        failed, blind = row("failed units", "a.service", "FAIL"), row("failed units", "unknown", about="unread")
        self.run_with(failed)
        self.assertIn("a.service", self.run_with(failed))
        said = [self.run_with(blind) for _ in range(3)]
        self.assertEqual([("unknown" in x, "no longer" in x) for x in said], [(False, False), (True, False), (False, False)])
        self.assertIn(f"since\tfailed units\ta.service\t{T0}\t-", list(tell.given()))
        self.assertEqual([self.run_with(failed) for _ in range(3)], [""] * 3)
        self.assertEqual([bool(self.run_with()) for _ in range(3)], [False, True, False])

    def test_a_failure_that_is_a_warning_again_has_ended_and_can_fail_anew(self):
        bad, less = row("models agy", "old", "FAIL"), row("models agy", "old")
        self.run_with(bad)
        self.run_with(bad)
        self.assertEqual([self.run_with(less) for _ in range(3)], ["", "fleet-watch: fleet doctor: no longer failing: models agy", ""])
        self.assertEqual([bool(self.run_with(bad)) for _ in range(3)], [False, True, False])

    def test_one_that_eases_while_its_check_still_fails_is_told_when_it_fails_anew(self):
        a, b = (row("agents", x, "FAIL") for x in "ab")
        self.run_with(a, b)
        self.run_with(a, b)
        self.assertEqual([self.run_with(a, row("agents", "b")) for _ in range(3)], [""] * 3)
        self.assertEqual([bool(self.run_with(a, b)) for _ in range(3)], [False, True, False])

    def test_an_end_that_did_not_get_there_as_a_warning_is_said_again(self):
        self.run_with(row(status="FAIL"))
        self.run_with(row(status="FAIL"))
        self.run_with(row())
        self.assertTrue(self.run_with(row(), lands=False))
        self.assertIn("no longer failing", self.run_with(row()))
        self.assertEqual(self.run_with(row()), "")

    def test_an_end_waits_for_the_other_failures_of_its_check(self):
        a, b = (row("agents", x, "FAIL") for x in "ab")
        self.run_with(a)
        self.run_with(a)
        self.run_with()
        self.assertEqual(self.run_with(b), "")  # a ended in the run where b failed, once
        self.assertEqual(self.run_with(), "fleet-watch: fleet doctor: no longer failing: agents")
        self.assertEqual(self.run_with(), "")

    def test_one_that_fails_anew_while_another_still_does_is_new(self):
        a, b = (row("failed units", x, "FAIL") for x in ("a.service", "b.service"))
        self.run_with(a, b)
        self.run_with(a, b)
        self.assertEqual([self.run_with(b) for _ in range(3)], [""] * 3)
        self.at(DAY)
        said = [self.run_with(a, b) for _ in range(3)]
        self.assertEqual(["a.service" in x for x in said], [False, True, False])
        self.assertIn(f"since\tfailed units\ta.service\t{T0 + DAY}\t-", list(tell.given()))

    def test_two_failures_of_a_check_have_one_end_after_two_runs_without_either(self):
        a, b = (row("agents", x, "FAIL") for x in "ab")
        end = "fleet-watch: fleet doctor: no longer failing: agents"
        for then, said in (([], ["", end, "", ""]), ([[], [b], [], []], ["", "", "", end])):
            for rows in ([a, b], [a, b], [b], [b]):
                self.run_with(*rows)
            self.assertEqual([self.run_with(*rows) for rows in (then or [[]] * 4)], said)

    def test_an_end_that_waited_for_another_failure_is_not_lost(self):
        a, less, b = row("agents", "a", "FAIL"), row("agents", "a"), row("agents", "b", "FAIL")
        for rows in ([a], [a], [less], [less, b]):
            self.run_with(*rows)
        self.assertIn("no longer failing", self.run_with())
        self.assertEqual([self.run_with() for _ in range(2)], ["", ""])

    def test_an_end_waits_while_the_check_cannot_look(self):
        a, b, blind = row("agents", "a", "FAIL"), row("agents", "b", "FAIL"), row("agents", "unknown", about="unread")
        for rows in ([a], [a], [], [b]):
            self.assertNotIn("no longer", self.run_with(*rows))
        self.assertEqual(self.run_with(blind), "")
        self.assertIn("no longer failing", self.run_with())

    def test_a_run_that_could_not_look_is_not_a_good_one(self):
        self.run_with(row())
        self.run_with(row(detail="unknown", about="unread"))
        self.assertIn("a.src", self.run_with(row()))

    def test_a_warning_that_went_leaves_nothing(self):
        for rows in ([row()], [row()], [], []):
            self.run_with(*rows)
        self.assertEqual(tell.problems(), [])

    def test_an_end_is_owed_across_other_news(self):
        a, back, *others = row("agents", "a", "FAIL"), row("agents", "a"), *(row("agents", x, "FAIL") for x in "bcd")
        for rows in ([a], [a], [], [others[0]], [back, others[1]]):
            self.run_with(*rows)
        said = self.run_with(back, others[2])
        self.assertEqual(("warning, agents: a" in said, "no longer" in said), (True, False))
        self.assertEqual(["no longer failing" in self.run_with() for _ in range(3)], [True, False, False])

    def test_any_sequence_is_told_as_the_rules_say(self):
        """Two subjects of one check over random runs, every message landing."""
        rnd = random.Random(1247)
        for _ in range(120):
            tell.SEEN.unlink(missing_ok=True)
            past: list[dict[str, str]] = []
            open_ = False  # whether the last he heard of the check's failure is that it fails
            for run in range(20):
                now = {} if run >= 16 else {x: st for x in "ab" if (st := rnd.choice(["FAIL", "FAIL", "warn", ""]))}
                past.append(now)
                said = self.run_with(*(row("agents", f"{x} is gone", st, about=x) for x, st in now.items()))
                lately = [{x for x, st in p.items() if st == "FAIL"} for p in past[-2:]]
                both = set.intersection(*lately) if len(lately) == 2 else set()
                if "- failure" in said:
                    self.assertTrue(lately[-1], past)
                    open_ = True
                if "no longer failing" in said:
                    self.assertTrue(open_, ("an end of nothing", past))
                    self.assertFalse(lately[-1], ("an end while it fails", past))
                    self.assertFalse(both, past)
                    open_ = False
                if both:
                    self.assertTrue(open_, ("a failure of two runs untold", past))
            self.assertFalse(open_, ("no end", past))

    def test_a_name_is_told_from_a_longer_one(self):
        first = "agent-10 (" + "x" * 320 + "), agent-1 (y)"
        rows = [row("agents", first, about="agent-1")]
        self.run_with(*rows)
        self.assertIn("… also agent-1. For you", self.run_with(*rows))

    def test_a_cut_hides_no_new_subject(self):
        long = "; ".join(f"{x}.service (for 2 h: {x * 150})" for x in "abc")
        rows = [row("failed units", long, about=f"{x}.service") for x in "abc"]
        self.run_with(*rows, row("hashes", "w" * 400, about="0123456789ab"))
        first, second = self.run_with(*rows, row("hashes", "w" * 400, about="0123456789ab")).splitlines()[1:]
        self.assertIn("… also c.service. For you", first)
        self.assertNotIn("0123", second)

    def test_a_held_lock_is_not_waited_for_without_end(self):
        with tell.LOCK.open("a") as f, mock.patch.object(tell, "WAIT", 0.1):
            fcntl.flock(f, fcntl.LOCK_EX)
            code, _, err = self.main("given")
        self.assertEqual((code, "holds" in err), (1, True))


class PutOff(Case):
    def setUp(self):
        super().setUp()
        self.run_with(row())

    def test_it_is_quiet_until_its_day_and_then_told(self):
        self.assertEqual(self.main("put-off", "Briefs", "2026-12-26", "after", "the talk"), (0, "briefs: put off until 2026-12-26: after the talk\n", ""))
        self.assertEqual(list(tell.given())[0], "put\tbriefs\tstale: a.src\t2026-12-26\tafter the talk")
        for _ in range(3):
            self.assertEqual(self.run_with(row(status="put")), "")
        self.at(3 * DAY)
        self.assertEqual([x for x in tell.given() if x.startswith("put")], [])
        self.assertEqual(self.run_with(row()), "")
        self.assertEqual(json.loads(tell.PUT_OFF.read_text()), [])
        self.assertIn("briefs", self.run_with(row()))

    def test_a_check_that_could_not_look_does_not_end_it(self):
        self.main("put-off", "briefs", "2026-12-26", "later")
        for _ in range(3):
            self.run_with(row(detail="unknown", about="unread"))
        self.assertIn("later", self.main("put-off")[1])

    def test_a_file_that_was_damaged_is_none(self):
        self.main("put-off", "briefs", "2026-12-26", "later")
        rows = json.loads(tell.PUT_OFF.read_text())
        for text in (json.dumps([rows[0] | {"about": [["a"]]}]), "["):
            tell.PUT_OFF.write_text(text)
            self.assertEqual(self.main("put-off"), (0, "nothing is put off\n", ""))
            self.assertEqual(self.main("plan", stdin=row() + "\n")[0], 0)
        with mock.patch.object(json, "loads", side_effect=RecursionError):  # how deep is too deep differs by Python and stack
            self.assertEqual(self.main("put-off"), (0, "nothing is put off\n", ""))

    def test_one_he_was_told_of_comes_back_too(self):
        self.assertTrue(self.run_with(row()))
        self.main("put-off", "briefs", "2026-12-26", "later")
        self.run_with(row(status="put"))
        self.at(3 * DAY)
        self.assertEqual([bool(self.run_with(row())) for _ in range(3)], [False, True, False])

    def test_the_list_and_the_end(self):
        self.assertEqual(self.main("put-off"), (0, "nothing is put off\n", ""))
        self.main("put-off", "briefs", "2026-12-26", "later")
        self.assertEqual(self.main("put-off"), (0, "briefs: put off until 2026-12-26: later\n", ""))
        self.assertEqual(self.main("put-off", "--end", "other")[0], 2)
        self.assertEqual(self.main("put-off", "--end", "BRIEFS")[0], 0)
        self.assertEqual(self.main("put-off"), (0, "nothing is put off\n", ""))
        self.assertEqual(self.main("put-off", "--end", "briefs")[0], 2)

    def test_setting_it_again_replaces_it(self):
        self.main("put-off", "briefs", "2026-12-26", "later")
        self.main("put-off", "briefs", "2026-12-28", "even later")
        self.assertEqual(self.main("put-off")[1], "briefs: put off until 2026-12-28: even later\n")

    def test_what_is_refused(self):
        for args, why in (
            (("briefs", "2026-12-23", "x"), "not after today"),
            (("briefs", "tomorrow", "x"), "year-month-day"),
            (("briefs", "2026-12-26"), "usage"),
            (("briefs", "2026-12-26", " "), "usage"),
            (("--all", "2026-12-26", "x"), "usage"),
            (("--end",), "usage"),
            (("nothing", "2026-12-26", "x"), "it has: briefs"),
        ):
            code, out, err = self.main("put-off", *args)
            self.assertEqual((code, out), (2, ""), args)
            self.assertIn(why, err)
        self.assertFalse(tell.PUT_OFF.exists())

    def test_one_that_has_just_eased_is_said_to_have_ended(self):
        for status in ("FAIL", "FAIL", "warn"):
            self.run_with(row(status=status))
        self.main("put-off", "briefs", "2026-12-26", "later")
        self.assertEqual([self.run_with(row(status="put")) for _ in range(3)], ["fleet-watch: fleet doctor: no longer failing: briefs", "", ""])
        self.at(3 * DAY)
        self.assertEqual([bool(self.run_with(row())) for _ in range(3)], [False, True, False])

    def test_a_failure_cannot_be_put_off(self):
        self.run_with(row("agents", "gone", "FAIL"))
        self.assertIn("only a warning", self.main("put-off", "agents", "2026-12-26", "x")[2])

    def test_one_that_is_gone_cannot_be_put_off(self):
        self.run_with(row())  # told, so it is kept for one more run
        self.run_with()
        self.assertEqual(self.main("put-off", "briefs", "2026-12-26", "x")[0], 2)

    def test_it_ends_with_the_trouble_but_not_at_one_good_run(self):
        self.main("put-off", "briefs", "2026-12-26", "later")
        for rows in ([row(status="put")], [], [row(status="put")], []):
            self.run_with(*rows)
            self.assertIn("later", self.main("put-off")[1])
        self.run_with()
        self.assertEqual(self.main("put-off")[1], "nothing is put off\n")

    def test_a_new_subject_of_the_same_check_is_told(self):
        self.main("put-off", "briefs", "2026-12-26", "later")
        both = [row(status="put"), row(detail="stale: a.src b.src", about="b.src")]
        self.run_with(*both)
        self.assertIn("b.src", self.run_with(*both))

    def test_since_when_each_stands(self):
        self.at(600)
        self.run_with(row(), row("voices", "off"))
        self.assertEqual(list(tell.given()), [f"since\tbriefs\tstale: a.src\t{T0}\t-", f"since\tvoices\toff\t{T0 + 600}\t-"])


OLD = '''"""The guard."""
import os
RULES = ("rm", "git push")
WAYS = {"a": "say it so"}


def way(name):
    """Words."""
    return WAYS[name]


def log_refusal(kind):
    print(kind)


def decide(ctx, cmd):
    """Its rule."""
    if cmd in RULES:
        ctx.deny("rule", way("a"), "more")
        return "rule"


def main(argv):
    got = decide(None, argv[1])
    try:
        log_refusal(got)
    except Exception:
        pass
    return got
'''
SHELL = "#!/bin/bash\n# why\nrecord() {\n  echo x\n}\ngo() {\n  exit 0\n}\ngo\n"


def deciding(old: str, new: str) -> bool:
    return guard_behind.differs("fleet_guard.py", OLD, OLD.replace(old, new))


class Behind(unittest.TestCase):
    def test_what_changes_no_verdict(self):
        for old, new in (
            ('"""Its rule."""', '"""Its own rule."""'),
            ("import os\n", "import os\n# a note\n"),
            ('"say it so"', '"say it otherwise"'),
            ("return WAYS[name]", 'return WAYS[name] + "."'),
            ('way("a"), "more"', 'way("a")'),
            ("print(kind)", "print(kind, 1)"),
            ("log_refusal(got)", "log_refusal(got, 1)"),
            ("def way(", "def unused():\n    return 1\n\n\ndef way("),
        ):
            self.assertIn(old, OLD)
            self.assertFalse(deciding(old, new), new)

    def test_what_can_change_one(self):
        for old, new in (
            ('"git push"', '"git"'),
            ("if cmd in RULES", "if cmd not in RULES"),
            ('ctx.deny("rule"', 'ctx.deny("other"'),
            ('way("a"), "more"', 'way("a"), (cmd := "more")'),
            ("return got", "return None"),
            ("import os", "import os.path"),
            ("RULES = (", "RULES = OTHER = ("),
            ("got = decide(None", "got = decide(1"),
            ("    print(kind)", "    print(kind)\n    sys.exit(0)"),
            ("    print(kind)", "    raise SystemExit"),
            ("    print(kind)", "    print(kind)\n    print(kind)"),
            ("    print(kind)", "    global RULES\n    RULES = ()"),
            ("    print(kind)", "    kind.verdict = None"),
            ("log_refusal(got)", "log_refusal(os._exit(0))"),
            ("    print(kind)", "    print(kind)\n    os.close(1)"),
            ("    print(kind)", "    print(kind)\n    time.sleep(60)"),
            ("    return WAYS[name]", "    raise KeyError"),
            ('way("a")', "quit()"),
        ):
            self.assertIn(old, OLD)
            self.assertTrue(deciding(old, new), new)

    def test_the_library_counts_whole(self):
        a, b = "def used():\n    return 1\n", "def used():\n    return 1\n\n\ndef other():\n    return 2\n"
        self.assertTrue(guard_behind.differs("shellpath.py", a, b))

    def test_the_order_counts(self):
        a, b = "X = 1\nX |= 2\ndef main():\n    return X\n", "X |= 2\nX = 1\ndef main():\n    return X\n"
        self.assertTrue(guard_behind.differs("fleet_guard.py", a, b))

    def test_the_entry_script(self):
        same = lambda new: not guard_behind.differs("fleet-guard.sh", SHELL, new)  # noqa: E731
        self.assertTrue(same(SHELL.replace("# why", "# because")))
        self.assertTrue(same(SHELL.replace("echo x", "echo y")))
        self.assertTrue(same(SHELL.replace("echo x", "local v\n  v=$(set -o pipefail; cat a | wc) && v=1\n  echo x")))
        for more in ("exit 0", "[[ -d x ]] || exit 0", "return 1", "set -e", "set -euo pipefail", "set -o errexit", "read -r payload", "declare -g payload=x", "sleep 60", "echo y", "payload=1", "[[ -d x ]] && tool=1", "cd /"):
            self.assertFalse(same(SHELL.replace("echo x", f"echo x\n  {more}")), more)
        self.assertTrue(guard_behind.differs("fleet-guard.sh", "go\n", "go\r\n"))
        long = SHELL + "run a \\\n  b\n"
        self.assertTrue(guard_behind.differs("fleet-guard.sh", long, long.replace("  b\n", "  # a note\n  b\n")))
        self.assertFalse(same(SHELL.replace("exit 0", "exit 1")))
        self.assertFalse(same(SHELL.replace("#!/bin/bash", "#!/bin/sh")))
        with self.assertRaises(ValueError):
            guard_behind.decides("fleet-guard.sh", SHELL + "record() {\n  exit 1\n}\n")

    def test_a_history(self):
        top = Path(tempfile.mkdtemp(prefix="fleet-behind-"))
        self.addCleanup(shutil.rmtree, top)
        root, lib, cache = top / "repo", top / "lib", top / "cache"
        guard = root / "fleet" / "guard"
        guard.mkdir(parents=True)

        def git(*args: str) -> str:
            who = {f"GIT_{x}_{y}": "t@t" for x in ("AUTHOR", "COMMITTER") for y in ("NAME", "EMAIL")}
            return subprocess.run(["git", "-C", root, *args], check=True, capture_output=True, text=True, env=os.environ | who).stdout.strip()

        def commit(what: str, **files: str) -> str:
            for name, text in files.items():
                (guard / {"py": "fleet_guard.py", "sh": "fleet-guard.sh", "lib": "shellpath.py", "json": "50-fleet-guard.json", "test": "test_guard.py"}[name]).write_text(text)
            git("add", ".")
            git("commit", "-qm", what)
            return git("rev-parse", "HEAD")

        def ask(at: str) -> tuple[int, str]:
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                code = guard_behind.main([str(root), at, str(lib), str(lib), str(cache)])
            return code, out.getvalue()

        git("init", "-q")
        first = commit("first", py=OLD, sh=SHELL, lib="X = 1\n", json="{}\n", test="")
        shutil.copytree(guard, lib)
        self.assertEqual(ask(first)[0], 1)  # nothing is behind
        commit("tests only", test="1")
        commit("a note", py=OLD + "# a note\n")
        self.assertEqual(ask(first), (0, "1\t0\t\n"))
        commit("a rule", py=OLD.replace('"git push"', '"git"') + "# a note\n")
        commit("the settings entry", json='{"a": 1}\n')
        short = git("rev-parse", "--short", "HEAD")
        self.assertEqual(ask(first), (0, f"3\t2\t{short} the settings entry\n"))
        with mock.patch.object(guard_behind, "changes_verdict", side_effect=AssertionError):
            self.assertEqual(ask(first), (0, f"3\t2\t{short} the settings entry\n"))  # kept
        commit("does not parse", py="def (")
        self.assertTrue(ask(first)[1].startswith("4\t3\t"))
        self.assertEqual(ask("0" * 40), (1, ""))
        (lib / "shellpath.py").write_text("X = 2\n")  # not the file of that commit
        self.assertEqual(ask(first), (1, ""))


B = "guard_behind.py"
BROKEN = [
    ("one run is enough", "RUNS = 2", "RUNS = 1"),
    ("three are needed", "RUNS = 2", "RUNS = 3"),
    ("told each run", '(not e["told"] and e["runs"] >= RUNS)', '(e["runs"] >= RUNS)'),
    ("a put-off ends unlooked at", 'if p["check"] not in unread:', "if True:"),
    ("one that could not look has ended", '(e["check"] not in unread)', "1"),
    ("an end while it could not look", "if c not in failing | unread and", "if c not in failing and"),
    ("an end while another fails", "if c not in failing | unread and", "if c not in unread and"),
    ("an end before the other's", "and all(quiet(e) >= RUNS for e in es)", "and any(quiet(e) >= RUNS for e in es)"),
    ("an end at one run", "and all(quiet(e) >= RUNS for e in es)", "and all(quiet(e) for e in es)"),
    ("a warning again is no end", 'return e["gone"] - min(e["fails"], 0)', 'return e["gone"]'),
    ("only a warning is an end", 'return e["gone"] - min(e["fails"], 0)', 'return -min(e["fails"], 0)'),
    ("a cut hides one", "if len(a) <= NAME and stands(a, whole) and not stands(a, what)]", "if False]"),
    ("a cut names what the line does not", "and stands(a, whole) and", "and"),
    ("a cut says its own words again", "len(a) <= NAME and", ""),
    ("a name inside a longer one", "(?![\\w-])", ""),
    ("one that could not look drops what it found", 'if e["check"] in unread or e["owes"]', 'if e["owes"]'),
    ("one that is back is known", '                e |= {"since": at, "runs": 0, "fails": 0, "told": ""}', "                pass"),
    ("one that fails anew is known", '                e["told"] = "warn"  # its end', "                pass  # its end"),
    ("an end not said is new", 'if not e["ending"]:', "if True:"),
    ("a good run between", 'or (e["told"] and e["gone"] < RUNS)', 'or e["gone"] < RUNS'),
    ("a warning is kept for ever", 'or (e["told"] and e["gone"] < RUNS)', 'or e["told"]'),
    ("an owed end is dropped", 'in unread or e["owes"] or', "in unread or"),
    ("one put off is not new on its day", 'e |= {"told": "", "runs": 0}  # new', "pass  # new"),
    ("one put off is told at its first run back", 'e |= {"told": "", "runs": 0}  # new', 'e |= {"told": ""}  # new'),
    ("a put-off one is told", 'if e["status"] == "put":', "if False:"),
    ("eased, its next failure is no news", 'e["told"] = "warn"  # so', "pass  # so"),
    ("an end is owed for ever", '(e["owes"] and not e["ending"])', 'e["owes"]'),
    ("a failure owes no end", 'e["told"] == "FAIL" or (e["owes"]', "(e[\"owes\"]"),
    ("an end he waits for is forgotten", ' or (e["owes"] and not e["ending"])', ""),
    ("the end is kept", 'if e["ending"] and e["gone"]:', "if False:"),
    ("one that is back is still gone", 'f | {"gone": 0, ', "f | {"),
    ("sent before it got there", '            e["sending"] = e["status"]\n', '            e["sending"] = e["told"] = e["status"]\n'),
    ("an old message is said again", 'f | {"gone": 0, "sending": "", ', 'f | {"gone": 0, '),
    ("since the last run", 'e = e or {"since": at', 'e = e or {"since": 0'),
    ("the lock without end", "if time.monotonic() > until:", "if False:"),
    ("a list in a put-off", 'if all(isinstance(a, str) for a in p["about"])', "if True"),
    ("a deep file", "ValueError, RecursionError):\n        return []", "ValueError):\n        return []"),
    ("a failure at one run", '(e["told"] == "warn" and e["fails"] >= RUNS)', '(e["told"] == "warn" and e["fails"])'),
    ("a warning that fails is not told", ' or (e["told"] == "warn" and e["fails"] >= RUNS)', ""),
    ("the count of failures goes on", 'max(e["fails"], 0) + 1 if f["status"] == "FAIL" else min(e["fails"], 0) - 1', 'e["fails"] + 1'),
    ("told what passes by itself", 'elif e["who"] != "nobody" and (', "elif ("),
    ("the failure first", 'key=lambda e: e["status"] != "FAIL"', 'key=lambda e: e["status"] == "FAIL"'),
    ("one line for two subjects", 'lines.setdefault((e["check"], e["detail"]), [])', 'lines.setdefault((e["check"], e["about"]), [])'),
    ("a command said twice", "        what = what.removesuffix(do)\n", "        pass\n"),
    ("a long one", "    if len(what) > WIDTH:", "    if False:"),
    ("the rest is not named", "if rest := told[MOST:]:", "if rest := []:"),
    ("who can act", "'AJ' if e['who'] == 'user' else 'you'", "'you'"),
    ("AJ said twice", ".removeprefix('AJ runs, ')", ""),
    ("no command", '"" if do == "-" else do', "do"),
    ("words told apart by their spaces", '(c if c.isprintable() else " " for c in text).split())', '(c if c.isprintable() else " " for c in text).split(" "))'),
    ("a code in a detail", 'one_line(e["detail"]), one_line(e["do"])', 'e["detail"], e["do"]'),
    ("a code in a check", "{one_line(e['check'])}", "{e['check']}"),
    ("a state of another shape", "all(isinstance(r.get(k), t) for k, t in needs.items())", "True"),
    ("a state that is no list", " if isinstance(rows, list) else []", ""),
    ("a state cut short", "except (OSError, ValueError, RecursionError):\n        return []", "except (OSError, RecursionError):\n        return []"),
    ("a byte that is no text", 'errors="replace"', 'errors="strict"'),
    ("a put-off with no end", '            if p["until"] > today() and p["gone"] < RUNS:', '            if p["gone"] < RUNS:'),
    ("a put-off past its trouble", '            if p["until"] > today() and p["gone"] < RUNS:', '            if p["until"] > today():'),
    ("a put-off ended by one good run", 'p["gone"] < RUNS', 'p["gone"] < 1'),
    ("given past its day", '    for p in put_offs():\n        if p["until"] > today():', "    for p in put_offs():\n        if True:"),
    ("today is a day off", "    if day <= today():", "    if day < today():"),
    ("a failure put off", 'if any(e["status"] == "FAIL" for e in mine):', "if False:"),
    ("one that is gone put off", 'here = [e for e in problems() if not e["gone"]]', "here = problems()"),
    ("a second put-off beside the first", '*(p for p in rows if p["check"] != check), ', "*rows, "),
    ("the case of a name", 'if e["check"].lower() == args[0].lower()', 'if e["check"] == args[0]'),
    ("an end that ends nothing", "if len(left) == len(rows):", "if False:"),
    ("words count", 'and node.func.attr == "deny"', "and False", B),
    ("a name set in the words", "not any(isinstance(x, ast.NamedExpr) for a in said for x in ast.walk(a))", "True", B),
    ("the kind does not count", "node.args[:1], []", "[], []", B),
    ("a docstring counts", "        if isinstance(call, ast.Constant):", "        if False:", B),
    ("the log line counts", "and call.func.id == LOGS", "and False", B),
    ("what nothing uses counts", 'whole=name != "fleet_guard.py"', "whole=True", B),
    ("the library by its use", 'whole=name != "fleet_guard.py"', "whole=False", B),
    ("what is always run does not count", "if not own or kept & set(own)", "if kept & set(own)", B),
    ("only what main names itself", "        while todo:", "        if todo:", B),
    ("record() counts", 'text = text.replace(body, "")', "pass", B),
    ("two record()s", "    if len(logs) > 1:", "    if False:", B),
    ("a shell comment counts", 'not line.lstrip().startswith("#") or', "True or", B),
    ("the shell it runs in", ' or line.startswith("#!")', "", B),
    ("a comment inside a command", ' or before.endswith("\\\\")', "", B),
    ("what the log code brings in", "was != now or bool(can - could)", "was != now", B),
    ("a halt in the log's own arguments", "            self.said.append(call)\n", "", B),
    ("a halt in a refusal's words", "            self.said += said\n", "", B),
    ("a halt in what only the words use", "*(n for own, n in order if only_said & set(own))", "", B),
    ("a global or a raise", "isinstance(x, ast.Raise | ast.Global | ast.Nonlocal) or", "", B),
    ("a field set", " or (isinstance(x, ast.Attribute) and not isinstance(x.ctx, ast.Load))", "", B),
    ("a name set in record()", "if x not in own)", "if False)", B),
    ("its own names", "if x not in own)", "if True)", B),
    ("a shell halt", 'risks = Counter(" ".join(x.split()) for x in re.findall(SHELL_HALTS, bare))', "pass", B),
    ("a CRLF is a newline", 'text.split("\\n"):', "text.splitlines():", B),
    ("an unreadable one is harmless", "        except (SyntaxError, ValueError, RecursionError):\n            return True", "        except (SyntaxError, ValueError, RecursionError):\n            return False", B),
    ("files of another commit", "!= file_at(root, commit, name):", "is None:", B),
    ("nothing is behind", "    if not commits:", "    if False:", B),
    ("asked anew", "        if was == key and", "        if False and", B),
    ("the answer to another question", "        if was == key and", "        if", B),
]  # fmt: skip


def broken(top: str, i: int, name: str, old: str, new: str) -> subprocess.CompletedProcess[str]:
    at = Path(top, str(i))
    (at / "tmp").mkdir(parents=True)  # goes with the mutant, also when its run is killed at the limit
    for f in ("doctor_tell.py", B):
        shutil.copy(HERE / f, at)
    text = (HERE / name).read_text()
    (at / name).write_text(text.replace(old, new) if old else text)
    cmd = [sys.executable, "-I", __file__, "-f"]
    try:
        return subprocess.run(cmd, env=os.environ | {"TELL_CODE": str(at), "TMPDIR": str(at / "tmp")}, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:  # one that waits for ever is caught too
        return subprocess.CompletedProcess(cmd, 1, "", "timed out")


def mutate() -> int:
    """How many of BROKEN no case sees; the unbroken copy must pass them first."""
    rows, bad = [(what, old, new, *(name or ["doctor_tell.py"])) for what, old, new, *name in BROKEN], 0
    for what, old, _, name in rows:
        if (n := (HERE / name).read_text().count(old)) != 1:
            sys.exit(f"{what}: {n} times in {name}: {old}")
    with tempfile.TemporaryDirectory(prefix="fleet-tell-") as top, ThreadPoolExecutor(4) as pool:
        if (run := broken(top, 0, "doctor_tell.py", "", "")).returncode:
            sys.exit(f"the unbroken files fail their own tests:\n{run.stderr[-1500:]}")
        runs = [pool.submit(broken, top, i, name, old, new) for i, (_, old, new, name) in enumerate(rows, 1)]
        for (what, *_), one in zip(rows, runs, strict=True):
            caught = one.result().returncode
            print(f"{'caught  ' if caught else 'SURVIVED'}  {what}", flush=True)
            bad += not caught
    print(f"{len(BROKEN) - bad} of {len(BROKEN)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(mutate()) if "--mutate" in sys.argv else unittest.main()
