"""Tests for week.py and `fleet tidy report --save`, with made-up surveys.

    python3 -I fleet/test_week.py            the cases
    python3 -I fleet/test_week.py --mutate   each rule broken in a copy: a case must then fail
"""

import contextlib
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
import stages  # noqa: E402
import tidy  # noqa: E402
import week  # noqa: E402

T0 = 1_798_000_000.0
DAY = 86400.0


def tree(name: str, why: str = "merged") -> finished.Found:
    return finished.Found("repo", "worktree", name, f"/w/{name}", why)


def branch(name: str, why: str = "merged", repo: str = "repo") -> finished.Found:
    return finished.Found(repo, "local-branch", name, "", why)


def work(done=(), kept=(), rest=(), unread=()) -> finished.Survey:
    return finished.Survey(list(done), list(kept), list(rest), 0, list(unread))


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

    def back(self, now, *earlier) -> list[str]:
        records = [week.record(T0 + i * DAY, *e) for i, e in enumerate(earlier)]
        return week.taken_back(week.record(T0 + 9 * DAY, *now), json.loads(json.dumps(records)))

    def test_what_is_worked_on_again_is_named_with_its_reason_now(self):
        before = work([tree("a"), tree("b"), tree("c"), branch("d"), tree("e")]), [build("x", False), build("y", False), build("z", True)]
        now = (
            work([tree("e")], kept=[tree("a", "2 uncommitted changes")], rest=[branch("d", "open")]),
            [build("x", True), build("y", False), build("z", True)],
        )  # b and c are gone
        when = week.day(T0)
        self.assertEqual(
            self.back(now, before),
            [
                f"repo: worktree a: finished on {when}, and now: 2 uncommitted changes",
                f"repo: local-branch d: finished on {when}, and now: open",
                f"build folder x: finished on {when}, and now: its reason",
            ],
        )

    def test_each_is_named_once_with_the_first_report(self):
        one = work([tree("a")]), []
        self.assertEqual(
            self.back((work(rest=[tree("a", "open")]), []), one, one),
            [f"repo: worktree a: finished on {week.day(T0)}, and now: open"],
        )

    def test_the_same_name_elsewhere_is_another_thing(self):
        now = work(rest=[branch("a", repo="other"), branch("t"), finished.Found("repo", "worktree", "t", "/else/t", "w")])
        self.assertEqual(self.back((now, []), (work([branch("a"), tree("t")]), [])), [])

    def test_a_half_with_no_answer_takes_nothing_back(self):
        full = work([tree("a")]), [build("x", False)]
        self.assertEqual(self.back((None, None), full), [])
        self.assertEqual(self.back((work(rest=[tree("a")]), [build("x", True)]), (None, None)), [])

    def test_a_saved_report_is_read_back(self):
        one = week.record(T0, work([tree("a\udcff")], unread=[("r", "no")]), [build("x", True, target=None)])
        said = week.save(one, "line \udcff\n")
        self.assertEqual((said.parent, said.read_text()), (self.at, "line \\udcff\n"))
        self.assertEqual(week.saved(), ([one], []))
        self.assertEqual(one["work"]["unread"], ["r"])
        self.assertEqual(self.at.stat().st_mode & 0o777, 0o700)
        self.assertEqual(len(list(self.at.iterdir())), 2)  # no part file is left

    def test_two_in_one_day_are_both_kept_and_the_oldest_go(self):
        self.at.mkdir(parents=True)
        others = {"2020-01-01.json", "notes.txt", "x2020-01-01-000000.json"}
        for name in others:
            (self.at / name).write_text("mine")
        with mock.patch.object(week, "KEPT", 3):
            for i in range(5):
                week.save(week.record(T0 + i * 60, None, None), "x")
        self.assertEqual([r["at"] for r in week.saved()[0]], [T0 + 120, T0 + 180, T0 + 240])
        self.assertEqual(len(list(self.at.glob("*.txt"))), 4)
        self.assertTrue(others <= {p.name for p in self.at.iterdir()})

    def test_a_write_that_fails_leaves_no_part(self):
        with mock.patch.object(os, "replace", side_effect=OSError(28, "full")), self.assertRaises(OSError):
            week.save(week.record(T0, None, None), "x")
        self.assertEqual(list(self.at.iterdir()), [])

    def test_a_record_that_cannot_be_read_is_named(self):
        week.save(week.record(T0, work(), []), "x")
        whole = json.loads(next(self.at.glob("*.json")).read_text())
        bad = [
            "{", "[]", "3", "{}", json.dumps(whole | {"v": 2}), json.dumps(whole | {"at": "x"}), json.dumps(whole | {"at": 1e300}),
            json.dumps(whole | {"work": {"finished": [{}]}}), json.dumps(whole | {"work": {"finished": []}}), json.dumps(whole | {"stages": [1]}),
        ]  # fmt: skip
        for i, text in enumerate(bad):
            (self.at / f"2020-01-01-00000{i}.json").write_text(text)
        (self.at / "2020-01-02-000000.json").mkdir()
        good, named = week.saved()
        self.assertEqual((len(good), len(named)), (1, len(bad) + 1), named)
        self.assertEqual(week.doctor(T0)[0], "warn")
        self.assertIn(f"{len(bad) + 1} saved report(s)", week.doctor(T0)[1])

    def test_the_doctors_line(self):
        self.assertEqual(week.doctor(T0)[0], "warn")
        self.assertIn("no report yet", week.doctor(T0)[1])
        week.save(week.record(T0, work([tree("a"), tree("b")]), [build("x", False)]), "x")
        week.save(week.record(T0 + 60, work([tree("a")]), []), "x")  # the same day
        builds = [build("x", True, 1_000_000, 3_000_000_000), build("y", False, 5_000_000, None), build("z", False, 6_000_000)]
        week.save(week.record(T0 + DAY, work([tree("b")], [tree("a"), tree("c")]), builds), "x")
        when = week.day(T0 + DAY)
        self.assertEqual(
            week.doctor(T0 + DAY + 36 * 3600),
            ("ok", f"{when}, 2 day(s) of reports; 1 worktrees and branches finished, 2 kept; "
             "3 Windows build folders with 3.0 GB, 2 can go (11 MB); 2 called finished before are not now"),
        )  # fmt: skip
        st, said = week.doctor(T0 + DAY + 36 * 3600 + 1)
        self.assertEqual((st, said.rpartition("; ")[2]), ("warn", "none since: see `systemctl --user status fleet-tidy.service`"))
        week.save(week.record(T0 + 2 * DAY, work(unread=[("talks", "why")]), None), "x")
        st, said = week.doctor(T0 + 2 * DAY)
        self.assertEqual((st, said.rpartition("; ")[2]), ("warn", "not looked at: talks, the Windows build folders"))
        week.save(week.record(T0 + 3 * DAY, None, []), "x")
        st, said = week.doctor(T0 + 3 * DAY)
        self.assertEqual((st, said.rpartition("; ")[2]), ("warn", "not looked at: worktrees and branches"))

    def test_the_line_doctor_sh_reads(self):
        said = subprocess.run(
            [sys.executable, "-I", f"{CODE}/week.py"], env=os.environ | {"FLEET_NOW": str(T0)}, capture_output=True, text=True, check=True
        ).stdout  # fmt: skip
        self.assertEqual((said[:20], said.count("\t"), said.count("\n")), ("warn\tno report yet; ", 1, 1))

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
        (self.top / "state").mkdir()
        self.assertEqual(self.run_tidy("report")[0], 0)
        self.assertFalse(self.at.exists())
        code, said = self.run_tidy("report", "--save", found=work([tree("a")]), builds=[build("x", False)])
        text = next(self.at.glob("*.txt"))
        self.assertEqual((code, said), (0, text.read_text() + f"Saved as {text}\n"))
        self.assertNotIn("called finished by", said)
        code, said = self.run_tidy("report", found=work(rest=[tree("a", "op\x1ben")]), builds=[build("x", True)], at=T0 + DAY)
        self.assertEqual(code, 0)
        self.assertIn(
            "2 called finished by one of 1 earlier reports, and not now:\n"
            f"  repo: worktree a: finished on {week.day(T0)}, and now: op\\x1ben\n"
            f"  build folder x: finished on {week.day(T0)}, and now: its reason\n",
            said,
        )
        self.assertEqual(len(week.saved()[0]), 1)

    def test_a_half_that_fails_is_saved_as_no_answer(self):
        (self.top / "state").mkdir()
        self.assertEqual(self.run_tidy("report", "--save", found=finished.Unread("no"))[0], 1)
        self.assertEqual(self.run_tidy("report", "--save", builds=finished.Unread("no"), at=T0 + 1)[0], 1)
        self.assertEqual([(r["work"] is None, r["stages"] is None) for r in week.saved()[0]], [(True, False), (False, True)])
        self.assertIn("no worktree or branch counts as finished", sorted(self.at.glob("*.txt"))[0].read_text())

    def test_what_cannot_be_saved_or_read_ends_with_1(self):
        (self.top / "state").mkdir()
        with mock.patch.object(week, "save", side_effect=OSError(28, "full")):
            code, said = self.run_tidy("report", "--save")
        self.assertEqual((code, "the report was not saved" in said, "Nothing was moved" in said), (1, True, True))
        self.at.mkdir()
        (self.at / "2020-01-01-000000.json").write_text("{")
        code, said = self.run_tidy("report")
        self.assertEqual((code, f"2020-01-01-000000.json in {self.at} cannot be read" in said), (1, True))
        shutil.rmtree(self.at)
        self.at.write_text("a file")
        code, said = self.run_tidy("report")
        self.assertEqual((code, "earlier reports: not looked at" in said), (1, True))

    def test_each_mutants_text_is_in_its_file_once(self):
        for what, old, _, *file in BROKEN:
            with self.subTest(what):
                self.assertEqual((HERE / (file or ["week.py"])[0]).read_text().count(old), 1)


T = "tidy.py"
# (what is broken, old, new, in tidy.py and not week.py): a case must then fail.
BROKEN = [
    ("what is kept now", '(*work["rest"], *work["kept"])', 'work["rest"]'),
    ("what is open now", '(*work["rest"], *work["kept"])', 'work["kept"]'),
    ("a build folder that stays", 'if s["stays"]:', "if False:"),
    ("a build folder that can go", 'if not s["stays"]:\n            out', "if True:\n            out"),
    ("the first report", "out.setdefault(what, ", "out.__setitem__(what, "),
    ("a worktree by its path", 'out[f["repo"], f["kind"], f["path"] or f["name"]] = f["why"]', 'out[f["repo"], f["kind"], f["name"]] = f["why"]'),
    ("another version", 'if one["v"] != 1:', "if False:"),
    ("a time that is none", 'staying(one), day(one["at"])', "staying(one)"),
    ("a record with a part missing", "taken(one), staying(one), ", "taken(one), "),
    ("a time out of range", ", OverflowError", ""),
    ("the private folder", "mode=0o700, ", ""),
    ("a byte that is no text", 'errors="backslashreplace"', 'errors="strict"'),
    ("a part file", "temp.unlink(missing_ok=True)", "pass"),
    ("the oldest", "[:-KEPT]", "[:0]"),
    ("the oldest's text", '        (at / old).with_suffix(".txt").unlink(missing_ok=True)\n', ""),
    ("someone's own file", "sorted(n for n in os.listdir(at) if NAME.fullmatch(n))", 'sorted(n for n in os.listdir(at) if n.endswith(".json"))'),
    ("two in one day", "%Y-%m-%d-%H%M%S", "%Y-%m-%d-000000"),
    ("one that cannot be read", "    if bad:\n        return", "    if False:\n        return"),
    ("a late one", "> LATE", "> 2 * LATE"),
    ("not yet late", "> LATE", "> LATE / 2"),
    ("a repo not looked at", '*(last["work"] or {"unread": []})["unread"],', ""),
    ("build folders not looked at", 'if last["stages"] is None else []),\n    ]', "if False else []),\n    ]"),
    ("worktrees not looked at", '*([] if last["work"] else ["worktrees and branches"]),', ""),
    ("no answer is no empty list", "None if builds is None else [", "[] if builds is None else ["),
    ("the days", "dt.date.fromtimestamp(r[\"at\"])", 'r["at"]'),
    ("the report before", "taken_back(last, records[:-1])", "taken_back(last, records[-1:])"),
    ("a half with no answer", 'week.record(NOW, seen.get("work"), seen.get("stages")), said', "week.record(NOW, seen.get(\"work\"), seen.get(\"stages\") or []), said", T),
    ("a report that was not saved", "        print(f\"fleet tidy: the report was not saved: {shown(exc)}\", file=sys.stderr)\n        return 1", "        print(f\"fleet tidy: the report was not saved: {shown(exc)}\", file=sys.stderr)", T),
    ("the end of a saved report", "    return failed\n\n\ndef before", "    return 0\n\n\ndef before", T),
    ("a code in a reason", 'print(f"  {shown(line)}")', 'print(f"  {line}")', T),
    ("earlier ones not read", "    return 1 if bad else 0\n\n\ndef stages", "    return 0\n\n\ndef stages", T),
    ("a folder not read", "        print(f\"earlier reports: not looked at: {shown(exc)}\")\n        return 1", "        print(f\"earlier reports: not looked at: {shown(exc)}\")\n        return 0", T),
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
