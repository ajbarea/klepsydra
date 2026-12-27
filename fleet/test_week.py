"""Tests for week.py and `fleet tidy report --save`, with made-up surveys.

    python3 -I fleet/test_week.py            the cases
    python3 -I fleet/test_week.py --mutate   each rule broken in a copy: a case must then fail
"""

import contextlib
import datetime as dt
import io
import json
import os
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

CODE = os.environ.get("TIDY_CODE") or str(HERE)  # a broken copy, for --mutate
isolate.here()  # before anything reads a default: never this machine's own folders
sys.path.insert(1, CODE)
import finished  # noqa: E402
import holding  # noqa: E402
import stages  # noqa: E402
import tidy  # noqa: E402
import week  # noqa: E402

T0 = 1_798_000_000.0
DAY = 86400.0


def tree(name: str, why: str = "merged", at: str = "", kind: str = "worktree") -> finished.Found:
    return finished.Found("repo", kind, name, at or f"/w/{name}", why, "" if kind == "prune" else name)


def branch(name: str, why: str = "merged", repo: str = "repo") -> finished.Found:
    return finished.Found(repo, "local-branch", name, "", why, name)


def work(done=(), kept=(), rest=(), unread=(), repos=("repo", "other")) -> finished.Survey:
    return finished.Survey(list(done), list(kept), list(rest), 0, list(unread), list(repos))


def build(name: str, stays: bool, source: int = 10, target: int | None = 0) -> stages.Stage:
    return stages.Stage(name, "its reason", stays, source, target)


class Week(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.top = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-week-")))
        self.addCleanup(shutil.rmtree, self.top)
        env = mock.patch.dict(os.environ, FLEET_STATE=str(self.top / "state"))
        env.start()
        self.addCleanup(env.stop)
        self.at = self.top / "state/tidy"
        self.at.parent.mkdir()

    def back(self, *found) -> list[str]:
        """What a series of reports, a day apart, says was finished and then kept."""
        return week.compare(self.series(*found))[0]

    def series(self, *found) -> list[week.Record]:
        return json.loads(json.dumps([week.record(T0 + i * DAY, *one) for i, one in enumerate(found)]))

    def test_what_is_worked_on_again_is_named_with_its_reason_now(self):
        before = work([tree("a"), tree("b"), tree("c"), branch("d"), tree("e")]), [build("x", False), build("y", False), build("z", True)]
        now = (
            work([tree("e")], kept=[tree("a", "2 uncommitted changes")], rest=[branch("d", "open")]),
            [build("x", True), build("y", False), build("z", True)],
        )  # b and c are gone
        when = f"finished on {week.day(T0)}, and on {week.day(T0 + DAY)} it stays"
        self.assertEqual(
            self.back(before, now),
            [
                f"repo: worktree a: {when} as worktree a: 2 uncommitted changes",
                f"repo: local-branch d: {when} as local-branch d: open",
                f"build folder x: {when}: its reason",
            ],
        )

    def test_work_goes_on_in_another_place_or_kind(self):
        """fleet/test_finished.py has the same with real repos."""
        for one, later in (
            (branch("a"), tree("a", "open")),
            (tree("a"), tree("a", "open", at="/else/a")),
            (tree("a"), tree("a", "gone or moved", kind="prune")),
            (tree("a"), branch("a", "open")),
            (tree("a"), tree("b", "open", at="/w/a")),  # another branch in the same folder
        ):
            with self.subTest(one=one.kind, later=later):
                (line,) = self.back((work([one]), []), (work(rest=[later]), []))
                self.assertIn(f"it stays as {later.kind} {later.name}: {later.why}", line)

    def test_each_is_named_once_and_still_when_it_is_finished_again(self):
        one, other = (work([tree("a")]), []), (work(rest=[tree("a", "open")]), [])
        want = [f"repo: worktree a: finished on {week.day(T0 + DAY)}, and on {week.day(T0 + 3 * DAY)} it stays as worktree a: open"]
        self.assertEqual(self.back(other, one, one, other, other, one), want)
        self.assertEqual(self.back((work([tree("a"), branch("a")]), []), (work(rest=[tree("a", "open")]), []))[1:], [])

    def test_what_is_another_thing_or_no_news(self):
        for later in (
            work(rest=[branch("a", repo="other"), tree("t", at="/else/x")._replace(branch="u")]),
            work(kept=[finished.Found("repo", "remote-branch", "a", "", "w", "a"), finished.Found("repo", "pr", "#1", "", "w", "a")]),
            work([tree("t")], rest=[tree("t2")._replace(branch="t")]),  # still finished itself
            work(rest=[branch("z")]),  # neither has a path
        ):
            with self.subTest(later):
                self.assertEqual(self.back((work([branch("a"), tree("t")]), []), (later, [])), [])

    def test_new_work_with_the_name_of_what_is_gone_is_no_news(self):
        full, gone, new = (work([tree("a")]), [build("x", False)]), (work(), []), (work(rest=[tree("a", "open")]), [build("x", True)])
        self.assertEqual(self.back(full, gone, new), [])
        self.assertEqual(len(self.back(full, gone, full, new)), 2)
        self.assertEqual(len(self.back(full, (None, None), new)), 2)

    def test_what_could_not_be_read_is_not_judged(self):
        full, new = (work([tree("a")]), [build("x", False)]), (work(rest=[tree("a", "open")]), [build("x", True)])
        blur = work(kept=[tree("a", "cannot tell")._replace(judged=False)]), [build("x", True)._replace(judged=False)]
        some = {"some worktrees and branches": 1, "some Windows build folders": 1}
        self.assertEqual(week.compare(self.series(full, blur)), ([], some))
        self.assertEqual(week.compare(self.series(full, blur, full)), ([], {}))
        self.assertEqual([len(x) for x in week.compare(self.series(full, blur, new))], [2, 0])
        self.assertEqual(week.compare(self.series((work(), []), blur)), ([], {}))
        self.assertEqual(week.compare([]), ([], {}))
        self.assertEqual([len(x) for x in week.compare(self.series(full, new, blur))], [2, 0])
        self.assertEqual([week.blind(one) for one in self.series(full, blur)], [[], sorted(some)])
        two = work(rest=[tree("a", "open")], kept=[tree("b", at="/w/b")._replace(branch="a", judged=False)]), []
        self.assertEqual(len(self.back((work([tree("a")]), []), two)), 1)

    def test_no_answer_is_no_news_and_is_said(self):
        full, none = (work([tree("a"), branch("b", repo="other")]), [build("x", False)]), (None, None)
        unread = work(unread=[("repo", "no")], repos=["other"]), []
        for now, unseen in (
            (none, {week.TREES: 2, week.BUILDS: 1}), (unread, {"repo": 1}), (full, {}),
            ((work(repos=["other"]), []), {"repo": 1}),  # a repo it does not even name
        ):  # fmt: skip
            with self.subTest(unseen):
                self.assertEqual(week.compare(self.series(full, now)), ([], unseen))
        gone = work(), []
        self.assertEqual(week.compare(self.series(full, gone, none)), ([], {}))
        self.assertEqual(len(self.back(full, none, (work(rest=[tree("a")]), [build("x", True)]))), 2)

    def test_what_the_report_says_of_those_before(self):
        full, none = (work([tree("a")]), [build("x", False)]), (None, None)
        part = work(unread=[("repo", "no")], repos=[]), []

        def said(*found) -> list[str]:
            *earlier, now = self.series(*found)
            return week.compared(now, earlier, [])

        since = f"earlier reports since {week.day(T0)}"
        self.assertEqual(said(full), [])
        self.assertEqual(said(full, full), [
            f"1 {since}, 1 of them whole",
            "0 called finished by one report and kept by a later one (worktrees and branches in 2 reports, Windows build folders in 2)",
        ])  # fmt: skip
        self.assertEqual(said(full, none), [
            f"1 {since}, 1 of them whole", "nothing to compare: no two reports looked at the same things",
            "1 called finished before are not compared, as this was not looked at now: Windows build folders",
            "1 called finished before are not compared, as this was not looked at now: worktrees and branches",
        ])  # fmt: skip
        self.assertIn("in 2 reports, Windows build folders in 0)", said((work(), None), (work(), None))[1])
        self.assertEqual(said(none, none, full)[:2], [f"2 {since}, 0 of them whole", "nothing to compare: no two reports looked at the same things"])
        self.assertEqual(said(full, (None, []), part), [
            f"2 {since}, 1 of them whole",
            "0 called finished by one report and kept by a later one (worktrees and branches in 2 reports, Windows build folders in 3)",
            "1 called finished before are not compared, as this was not looked at now: repo",
        ])  # fmt: skip

    def test_a_saved_report_is_read_back(self):
        one = week.record(T0, work([tree("a\udcff")._replace(sha="c0")], unread=[("r", "no")]), [build("x", True, target=None)])
        said = week.save(one, "line \udcff\n")
        self.assertEqual((said.parent, said.read_text()), (self.at, "line \\udcff\n"))
        self.assertEqual(week.saved(T0), ([one], []))
        self.assertEqual((one["work"]["finished"][0]["branch"], one["work"]["finished"][0]["sha"]), ("a\udcff", "c0"))
        self.assertEqual(one["work"]["unread"], ["r"])
        self.assertEqual(self.at.stat().st_mode & 0o777, 0o700)
        self.assertEqual(len(list(self.at.iterdir())), 2)  # no part file is left

    def test_two_in_one_day_are_both_kept_and_the_oldest_go(self):
        self.at.mkdir()
        copy = f"{dt.datetime.fromtimestamp(T0 + 180):%Y-%m-%d-%H%M%S}-copy.json"  # among the newest by its name
        others = {"2020-01-01.json", "notes.txt", "x2020-01-01-000000.json", copy}
        for name in others:
            (self.at / name).write_text("mine")
        with mock.patch.object(week, "KEPT", 3):
            for i in range(5):
                week.save(week.record(T0 + i * 60, None, None), "x")
                self.assertEqual(len(week.saved(T0 + 240)[0]), min(i + 1, 3))
        self.assertEqual([r["at"] for r in week.saved(T0 + 240)[0]], [T0 + 120, T0 + 180, T0 + 240])
        self.assertEqual(len(list(self.at.glob("*.txt"))), 4)
        self.assertTrue(others <= {p.name for p in self.at.iterdir()})

    def test_a_write_that_fails_leaves_no_part(self):
        with mock.patch.object(os, "replace", side_effect=OSError(28, "full")), self.assertRaises(OSError):
            week.save(week.record(T0, None, None), "x")
        self.assertEqual(list(self.at.iterdir()), [])
        real = os.replace
        with mock.patch.object(os, "replace", side_effect=[mock.DEFAULT, OSError(28, "full")], wraps=real), self.assertRaises(OSError):
            week.save(week.record(T0, None, None), "x")
        self.assertEqual([p.suffix for p in self.at.iterdir()], [".txt"])  # no record without its text

    def test_what_a_kill_left_goes_with_its_age(self):
        self.at.mkdir()
        left = ("2020-01-01-000000.txt", ".2020-01-01-000000.json.77", ".2020-01-01-000000.txt.7")
        for name in left:
            (self.at / name).write_text("x")
        (self.at / "2020-01-02-000000.json").mkdir()  # none of ours
        with mock.patch.object(week, "KEPT", 2):
            week.save(week.record(T0, None, None), "x")
            self.assertTrue(set(left) <= {p.name for p in self.at.iterdir()})  # another save may run now
            week.save(week.record(T0 + 60, None, None), "x")
        self.assertEqual([p.name for p in self.at.iterdir() if p.name.startswith((".", "2020"))], ["2020-01-02-000000.json"])

    def test_an_open_folder_is_closed_and_a_link_refused(self):
        self.at.mkdir(mode=0o755)
        week.save(week.record(T0, None, None), "x")
        self.assertEqual(self.at.stat().st_mode & 0o777, 0o700)
        self.at.rename(self.top / "else")
        self.at.symlink_to(self.top / "else")
        with self.assertRaises(holding.Refused):
            week.save(week.record(T0, None, None), "x")
        self.assertEqual(week.doctor(T0)[0], "warn")

    def test_the_order_is_the_time_and_not_the_name(self):
        for i, name in enumerate(("2026-01-01-030000", "2026-01-01-020000")):  # a clock set back an hour
            self.at.mkdir(exist_ok=True)
            (self.at / f"{name}.json").write_text(json.dumps(week.record(T0 + i, work(), [])))
        self.assertEqual([r["at"] for r in week.saved(T0 + 9)[0]], [T0, T0 + 1])

    def test_one_that_ends_while_another_runs_is_no_fault(self):
        week.save(week.record(T0 + 90, work(), []), "x")
        self.assertEqual(week.saved(T0), ([], []))
        self.assertEqual(len(week.saved(T0 + 90)[0]), 1)
        self.assertEqual(week.saved(T0 + 90 - 3600), ([], []))
        self.assertEqual(len(week.saved(T0 + 90 - 3601)[1]), 1)

    def test_records_from_a_clock_ahead_take_no_place(self):
        with mock.patch.object(week, "KEPT", 2):
            for i in range(3):
                week.save(week.record(T0 + (90 + i) * DAY, None, None), "x")
            for i in range(3):
                self.assertTrue(week.save(week.record(T0 + i, None, None), "x").is_file())
        self.assertEqual([r["at"] for r in week.saved(T0 + 9)[0]], [T0 + 1, T0 + 2])

    def test_it_is_saved_though_nobody_reads_it_to_its_end(self):
        class Closed(io.StringIO):
            def write(self, text):
                raise BrokenPipeError(32, "closed")

        seen = mock.patch.multiple(tidy, work_report=lambda _: 0, stages_report=lambda *_: 0, before_report=lambda _: 0, briefing_report=lambda: 0)
        with seen, mock.patch.object(stages, "survey", return_value=[]), contextlib.redirect_stdout(Closed()), self.assertRaises(BrokenPipeError):
            tidy.save_report()
        self.assertEqual(len(list(self.at.glob("*.json"))), 1)

    def test_a_report_that_breaks_off_shows_what_it_had(self):
        def breaks(_):
            print("so far")
            raise RuntimeError("a bug")

        out = io.StringIO()
        with mock.patch.object(tidy, "report", breaks), contextlib.redirect_stdout(out), self.assertRaisesRegex(RuntimeError, "a bug"):
            tidy.save_report()
        self.assertEqual((out.getvalue(), self.at.exists()), ("so far\n", False))

    def test_a_clock_that_was_ahead(self):
        for at in (T0, T0 + 90 * DAY):
            week.save(week.record(at, work(), []), "x")
        self.assertEqual([r["at"] for r in week.saved(T0 + 60)[0]], [T0])
        st, said = week.doctor(T0 + 60 * DAY)
        self.assertEqual(st, "warn")
        self.assertRegex(said, r"^1 saved report\(s\) do not count: \S+ is dated in the future, in .*none since")
        code, said = self.run_tidy("report", at=T0 + DAY)
        self.assertEqual((code, "is dated in the future" in said, "1 earlier reports since" in said), (1, True, True))

    def test_a_record_that_cannot_be_read_is_named(self):
        week.save(week.record(T0, work(), []), "x")
        whole = json.loads(next(self.at.glob("*.json")).read_text())
        bad = [
            "{", "[]", "3", "{}", json.dumps(whole | {"v": 2}), json.dumps(whole | {"at": "x"}), json.dumps(whole | {"at": 1e300}),
            json.dumps(whole | {"work": {"finished": [{}]}}), json.dumps(whole | {"work": {"finished": []}}), json.dumps(whole | {"stages": [1]}),
            *(json.dumps(whole | {"work": {k: v for k, v in whole["work"].items() if k != part}}) for part in whole["work"]),
            json.dumps(whole | {"stages": [{"name": "x", "why": "w", "stays": True, "judged": True}]}), "[" * 100_000,
            *(json.dumps(whole | {"stages": no}) for no in ({}, "", False)),
            *(json.dumps(whole | {"work": whole["work"] | {part: "text"}}) for part in ("repos", "unread")),
            *(json.dumps(whole | {"work": whole["work"] | {part: [{}]}}) for part in whole["work"]),
            *(json.dumps(whole | {"work": whole["work"] | {part: {}}}) for part in whole["work"]),
        ]  # fmt: skip
        for i, text in enumerate(bad):
            (self.at / f"2020-01-01-0000{i:02}.json").write_text(text)
        (self.at / "2020-01-02-000000.json").mkdir()
        good, named = week.saved(T0)
        self.assertEqual((len(good), len(named)), (1, len(bad) + 1), named)
        self.assertEqual(week.doctor(T0)[0], "warn")
        self.assertIn(f"{len(bad) + 1} saved report(s) do not count: 2020-01-02-000000.json cannot be read, in {self.at}; {week.day(T0)}, 1 day(s)", week.doctor(T0)[1])
        with mock.patch.object(json, "loads", side_effect=RecursionError):  # how deep is too deep differs by Python and stack
            self.assertEqual([len(x) for x in week.saved(T0)], [0, len(bad) + 2])

    def test_the_doctors_line(self):
        self.assertEqual(week.doctor(T0)[0], "warn")
        self.assertIn("no report yet", week.doctor(T0)[1])
        week.save(week.record(T0, work([tree("a"), tree("b")]), [build("x", False)]), "x")
        week.save(week.record(T0 + 60, work([tree("a")]), [build("x", False)]), "x")  # the same day
        builds = [build("x", True, 1_000_000, 3_000_000_000), build("y", False, 5_000_000, None), build("z", False, 6_000_000)]
        week.save(week.record(T0 + DAY, work([tree("b")], [tree("a"), tree("c")]), builds), "x")
        when = week.day(T0 + DAY)
        self.assertEqual(
            week.doctor(T0 + DAY + 36 * 3600),
            ("ok", f"{when}, 2 day(s) of reports, 2 of them whole; 1 worktrees and branches finished, 2 kept; "
             "3 Windows build folders with 3.0 GB, 2 can go (11 MB); 2 called finished by one report and kept by a later one"),
        )  # fmt: skip
        st, said = week.doctor(T0 + DAY + 36 * 3600 + 1)
        self.assertEqual((st, said.rpartition("; ")[2]), ("warn", "none since: see `systemctl --user status fleet-tidy.service`"))
        week.save(week.record(T0 + 2 * DAY, work(unread=[("talks", "why")]), None), "x")
        st, said = week.doctor(T0 + 2 * DAY)
        self.assertEqual((st, said.rpartition("; ")[2]), ("warn", "not looked at: talks, Windows build folders"))
        self.assertIn("3 day(s) of reports, 2 of them whole", said)
        week.save(week.record(T0 + 3 * DAY, None, []), "x")
        st, said = week.doctor(T0 + 3 * DAY)
        self.assertEqual((st, said.rpartition("; ")[2]), ("warn", "not looked at: worktrees and branches"))

    def test_the_line_doctor_sh_reads(self):
        said = subprocess.run(
            [sys.executable, "-I", f"{CODE}/week.py"], env=os.environ | {"FLEET_NOW": str(T0)}, capture_output=True, text=True, check=True
        ).stdout  # fmt: skip
        self.assertEqual((said[:20], said.count("\t"), said.count("\n")), ("warn\tno report yet; ", 1, 1))
        week.save(week.record(T0, work(unread=[("r\x1b[2J\n", "why")]), []), "x")
        said = subprocess.run(
            [sys.executable, "-I", f"{CODE}/week.py"], env=os.environ | {"FLEET_NOW": str(T0)}, capture_output=True, text=True, check=True
        ).stdout  # fmt: skip
        self.assertEqual(said.rpartition("; ")[2], "not looked at: r\\x1b[2J\\n\n")

    def run_tidy(self, *args: str, found=None, builds=(), at: float = T0) -> tuple[int, str]:
        """`fleet tidy ARGS` on a machine where the surveys answer FOUND and BUILDS, or raise."""

        def answer(what):
            return {"side_effect": what} if isinstance(what, Exception) else {"return_value": what}

        out = io.StringIO()
        with (
            mock.patch.object(finished, "survey", **answer(found if found is not None else work())),
            mock.patch.object(stages, "survey", **answer(builds if isinstance(builds, Exception) else list(builds))),
            mock.patch.object(tidy, "briefing_report", return_value=0),
            mock.patch.object(tidy, "NOW", at),
            mock.patch.object(tidy.applog, "setup"),  # one process sets it up once
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(out),
        ):  # fmt: skip
            code = tidy.main(list(args))
        return code, out.getvalue()

    def test_only_save_writes_a_report(self):
        self.assertEqual(self.run_tidy("report")[0], 0)
        self.assertFalse(self.at.exists())
        code, said = self.run_tidy("report", "--save", found=work([tree("a")]), builds=[build("x", False)])
        text = next(self.at.glob("*.txt"))
        self.assertEqual((code, said), (0, text.read_text() + f"Saved as {text}\n"))
        self.assertNotIn("earlier reports", said)
        code, said = self.run_tidy("report", found=work(rest=[tree("a", "op\x1ben")]), builds=[build("x", True)], at=T0 + DAY)
        self.assertEqual(code, 0)
        self.assertIn(
            f"1 earlier reports since {week.day(T0)}, 1 of them whole\n"
            "2 called finished by one report and kept by a later one (worktrees and branches in 2 reports, Windows build folders in 2):\n"
            f"  repo: worktree a: finished on {week.day(T0)}, and on {week.day(T0 + DAY)} it stays as worktree a: op\\x1ben\n"
            f"  build folder x: finished on {week.day(T0)}, and on {week.day(T0 + DAY)} it stays: its reason\n",
            said,
        )
        self.assertEqual(len(week.saved(T0 + DAY)[0]), 1)

    def test_a_half_that_fails_is_saved_as_no_answer(self):
        self.assertEqual(self.run_tidy("report", "--save", found=finished.Unread("no"))[0], 1)
        self.assertEqual(self.run_tidy("report", "--save", builds=finished.Unread("no"), at=T0 + 1)[0], 1)
        self.assertEqual([(r["work"] is None, r["stages"] is None) for r in week.saved(T0 + 1)[0]], [(True, False), (False, True)])
        self.assertIn("no worktree or branch counts as finished", sorted(self.at.glob("*.txt"))[0].read_text())

    def test_what_cannot_be_saved_or_read_ends_with_1(self):
        with mock.patch.object(week, "save", side_effect=OSError(28, "full")):
            code, said = self.run_tidy("report", "--save")
        self.assertEqual((code, "the report was not saved" in said, "Nothing was moved" in said), (1, True, True))
        self.at.mkdir()
        (self.at / "2020-01-01-000000.json").write_text("{")
        code, said = self.run_tidy("report")
        self.assertEqual((code, f"not counted: 2020-01-01-000000.json cannot be read, in {self.at}" in said), (1, True))
        shutil.rmtree(self.at)
        self.at.write_text("a file")
        code, said = self.run_tidy("report")
        self.assertEqual((code, "earlier reports: not looked at" in said), (1, True))

    def test_each_mutants_text_is_in_its_file_once(self):
        for what, old, _, *file in BROKEN:
            with self.subTest(what):
                self.assertEqual((HERE / (file or ["week.py"])[0]).read_text().count(old), 1)


T = "tidy.py"
# (what is broken, old, new, T when it is in tidy.py and not in week.py): a case must then fail.
BROKEN = [
    ("what is kept now", '(*work["rest"], *work["kept"])', 'work["rest"]'),
    ("what is open now", '(*work["rest"], *work["kept"])', 'work["kept"]'),
    ("a branch on GitHub", 'if f["kind"] in OWN and', "if"),
    ("a folder that is gone or moved", '"local-branch", "prune")', '"local-branch")'),
    ("the same folder", 'there.get((repo, "at", path)) or ', ""),
    ("the same branch", ' or there.get((repo, "on", branch))', ""),
    ("still finished itself", "            if what in gone:\n                continue\n", ""),
    ("no answer is no news", "if why := unasked(one, repo) or (", "if why := ("),
    ("not judged is no news", "(some(repo) if not now and match(what, unread) else \"\")", '""'),
    ("judged in one place", "if not now and match(", "if match("),
    ("a worktree not judged", ' and f["judged"] is judged', ""),
    ("a build folder not judged", ' and s["judged"] is judged', ""),
    ("a day with some not judged", "        *sorted({some(repo) for repo, _, _ in staying(one, judged=False)}),\n", ""),
    ("new work with an old name", "                del first[what]\n", "                pass\n"),
    ("what was not looked at now", "unseen[why] += name not in back", "pass"),
    ("one already named", "unseen[why] += name not in back", "unseen[why] += 1"),
    ("a repo it does not name", '"" if repo in one["work"]["repos"] else repo', '""'),
    ("every day of the series", "for one in records:\n        gone", "for one in (records[0], records[-1]):\n        gone"),
    ("a day with a gap", "sum(not blind(one) for one in earlier)", "len(earlier)"),
    ("nothing to compare", "if max(trees, builds) < 2:", "if False:"),
    ("one half compared", "if max(trees, builds) < 2:", "if min(trees, builds) < 2:"),
    ("a build folder that stays", '        if s["stays"] and', "        if False and"),
    ("a build folder that can go", 'if not s["stays"]:\n            out', "if True:\n            out"),
    ("the first report", "first.setdefault(what, (words, one[\"at\"]))", "first[what] = (words, one[\"at\"])"),
    ("named once", "back.setdefault(name, line)", "back.setdefault(what, line)"),
    ("another version", 'if one["v"] != 1:', "if False:"),
    ("a time that is none", 'day(one["at"]), ', ""),
    ("a part that is no list", "if not all(isinstance(x, list)", "if not all(True"),
    ("a part that is an empty object", '("finished", "kept", "rest", "unread", "repos")', '("unread", "repos")'),
    ("a repo with no name", "not all(isinstance(x, str) for x in", "not all(True for x in"),
    ("a longer allowance", "MEANWHILE = 60 * 60", "MEANWHILE = 61 * 60"),
    ("a record with no size", 'stages.size(one["stages"] or []), compare', "compare"),
    ("a record with a part missing", ", compare([one, one])", ""),
    ("a record with no list of repos", ', "unread", "repos")', ', "unread")'),
    ("a time out of range", ", OverflowError", ""),
    ("one nested too deep", ", RecursionError", ""),
    ("a clock that was ahead", 'if one["at"] > now + MEANWHILE:', "if False:"),
    ("one that ended meanwhile", "now + MEANWHILE:", "now:"),
    ("one that is later still", 'elif one["at"] <= now:', "else:"),
    ("the order of time", 'return sorted(out, key=lambda one: one["at"]), bad', "return out, bad"),
    ("a branch has no path", "                if name:\n", "                if True:\n"),
    ("a clock ahead takes places", " and n[:-5] <= stem)", ")"),
    ("the oldest's text", "(?:txt|json)", "(?:json)"),
    ("someone's own file", "if NAME.fullmatch(n) and", 'if n.endswith(".json") and'),
    ("the private folder", 'holding.private("tidy", make)', 'holding.state_dir() / "tidy"'),
    ("a byte that is no text", 'errors="backslashreplace"', 'errors="strict"'),
    ("a part file", "temp.unlink(missing_ok=True)", "pass"),
    ("the text first", '((f"{stem}.txt", text), (f"{stem}.json", json.dumps(one)))', '((f"{stem}.json", json.dumps(one)), (f"{stem}.txt", text))'),
    ("the oldest", "if len(records) > KEPT:", "if False:"),
    ("another save that runs", "if len(records) > KEPT:", "if len(records) >= 1:"),
    ("one too many", "< records[-KEPT][:-5]", "<= records[-KEPT][:-5]"),
    ("what a kill left", 'r"\\.?(', 'r"('),
    ("a folder that is none of ours", "contextlib.suppress(IsADirectoryError)", "contextlib.suppress(ZeroDivisionError)"),
    ("two in one day", "%Y-%m-%d-%H%M%S", "%Y-%m-%d-000000"),
    ("one that cannot be read", "if bad else [], bool(bad)", "if bad else [], False"),
    ("a late one", "> LATE", "> 2 * LATE"),
    ("not yet late", "> LATE", "> LATE / 2"),
    ("a repo not looked at", '*(one["work"] or {"unread": []})["unread"],', ""),
    ("build folders not looked at", '*([BUILDS] if one["stages"] is None else []),', ""),
    ("worktrees not looked at", '*([] if one["work"] else [TREES]),', ""),
    ("no answer is no empty list", "None if builds is None else [", "[] if builds is None else ["),
    ("the days", "dt.date.fromtimestamp(r[\"at\"])", 'r["at"]'),
    ("the whole days", "[r for r in records if not blind(r)]", "records"),
    ("a code in a repo's name", "shown(detail)", "detail"),
    ("a folder doctor cannot read", "except (OSError, holding.Refused) as exc:\n        return \"warn\"", "except OSError as exc:\n        return \"warn\""),
    ("a half with no answer", "seen.get('stages')), said", "seen.get('stages') or []), said", T),
    ("a report that was not saved", "            failed = 1\n    finally:", "    finally:", T),
    ("a report nobody reads to its end", "    try:\n        with contextlib.redirect_stdout(said):\n            failed = report(seen)\n", "    try:\n        with contextlib.redirect_stdout(said):\n            failed = report(seen)\n        print(said.getvalue())\n", T),
    ("a report that breaks off", "    finally:\n        print(said.getvalue() + end, end=\"\")\n", "    finally:\n        pass\n    print(said.getvalue() + end, end=\"\")\n", T),
    ("the end of a saved report", "    return failed\n\n\ndef before", "    return 0\n\n\ndef before", T),
    ("a code in a reason", "print(shown(line))", "print(line)", T),
    ("earlier ones not read", "    return 1 if bad else 0\n\n\ndef stages", "    return 0\n\n\ndef stages", T),
    ("a folder not read", "        print(f\"earlier reports: not looked at: {shown(exc)}\")  # logcheck: ignore[stderr-for-errors] # a line of the report, which --save keeps\n        return 1", "        print(f\"earlier reports: not looked at: {shown(exc)}\")  # logcheck: ignore[stderr-for-errors] # a line of the report, which --save keeps\n        return 0", T),
    ("only --save saves", "save_report() if args.save else report()", "save_report()", T),
]  # fmt: skip


def broken(top: str, i: int, name: str, old: str, new: str) -> subprocess.CompletedProcess[str]:
    at = Path(top, str(i))
    at.mkdir()
    for f in HERE.glob("*.py"):
        shutil.copy(f, at)
    text = (HERE / name).read_text()
    (at / name).write_text(text.replace(old, new) if old else text)
    cmd = [sys.executable, "-I", __file__, "-f"]
    return subprocess.run(cmd, env=os.environ | {"TIDY_CODE": str(at)}, capture_output=True, text=True, timeout=120)


def mutate() -> int:
    """How many of BROKEN no case sees; the unbroken copy must pass them first."""
    rows, bad = [(what, old, new, *(name or ["week.py"])) for what, old, new, *name in BROKEN], 0
    for what, old, _, name in rows:
        if (n := (HERE / name).read_text().count(old)) != 1:
            sys.exit(f"{what}: {n} times in {name}: {old}")
    with tempfile.TemporaryDirectory(prefix="fleet-week-") as top, ThreadPoolExecutor(4) as pool:
        if (run := broken(top, 0, "week.py", "", "")).returncode:
            sys.exit(f"the unbroken file fails its own tests:\n{run.stderr[-1500:]}")
        runs = [pool.submit(broken, top, i, name, old, new) for i, (_, old, new, name) in enumerate(rows, 1)]
        for (what, *_), one in zip(rows, runs, strict=True):
            caught = one.result().returncode
            print(f"{'caught  ' if caught else 'SURVIVED'}  {what}", flush=True)
            bad += not caught
    print(f"{len(BROKEN) - bad} of {len(BROKEN)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(mutate()) if "--mutate" in sys.argv else unittest.main()
