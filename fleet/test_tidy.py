"""Tests for tidy.py (`fleet tidy`) in a scratch state folder and a scratch briefing repo.
Run: python3 -I fleet/test_tidy.py

The queue, expired and report cases need techne's cleanup.py: TECHNE_CLEANUP, else
~/ajsoftworks/techne. Without it they fail, unless KLEPSYDRA_NO_TECHNE=1 declares its absence."""

import atexit
import contextlib
import datetime as dt
import fcntl
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
NOW = time.mktime(time.strptime("2026-11-20 12:00", "%Y-%m-%d %H:%M"))  # a Friday
DAY = 86400
TECHNE = os.environ.get("TECHNE_CLEANUP") or str(
    Path.home() / "ajsoftworks/techne/plugins/techne/_shared/cleanup.py"
)
HAVE_TECHNE = Path(TECHNE).is_file()

# Nothing this suite starts may reach the live fleet: every child, in-process or not, sees a
# gh that records its call and fails, a briefing slug that names no repo, and a shots prune
# that does nothing (a test that needs another sets its own).
SANDBOX = Path(tempfile.mkdtemp(prefix="test-tidy-"))
atexit.register(shutil.rmtree, SANDBOX, ignore_errors=True)
(SANDBOX / "gh").write_text(
    '#!/bin/sh\necho "$@" >> "$(dirname "$0")/gh-calls"\nexit 1\n'
)
(SANDBOX / "gh").chmod(0o755)
(SANDBOX / "shots.py").write_text("raise SystemExit(0)\n")
SAFE_ENV = {
    "FLEET_GH": str(SANDBOX / "gh"),
    "BRIEFING_SLUG": "test/no-such-briefing",
    "FLEET_PRUNE_SHOTS": str(SANDBOX / "shots.py"),
    # lib.sh's WSL clone, missing: a child with no BRIEFING_DIR never reaches the live one.
    "FLEET_WSL_BRIEFING": str(SANDBOX / "no-wsl-briefing"),
}
os.environ.update(SAFE_ENV)
NEEDS_TECHNE = unittest.skipUnless(
    HAVE_TECHNE or os.environ.get("KLEPSYDRA_NO_TECHNE") != "1", "KLEPSYDRA_NO_TECHNE=1"
)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def age(path: Path, seconds: float) -> None:
    os.utime(path, (NOW - seconds, NOW - seconds))


HEPH = """# Heph resume state

Rewritten at each handoff.

## START HERE (Fri 11-20, 05:2x, Athena -> next)
- the current state
- 05:30 still current

## Role
Heph runs the fleet (undated, from 10-27).

## 10-28 00:40
- 00:41 old work
- 09:00 more old work

## 2026-11-14 06:00 RECOVERY
- 06:10 six days ago, with a later date below it: dropped
- 22:00 still the 14th: dropped

## 2026-11-15 day
- 06:10 five days ago, but only the 11-18 date sits below it: kept

## 2026-11-18 06:00 RECOVERY
- 06:10 two days and six hours ago: kept, nothing below proves it older
- 23:50 late on the 18th: kept
- 00:10 the 19th, after midnight: kept
  a continuation line of it
- 13:00 the 19th: kept

### Sub-section with no date
- 14:00 still the 19th: kept
"""


# The fixture's cut: its last lines from "## 2026-11-15 day" down stay; above that, only the
# head, START HERE and the undated Role section do.
HEPH_KEEP = len(HEPH.splitlines()) - HEPH.splitlines().index("## 2026-11-15 day")


class Tidy(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.state = self.tmp / "state"
        self.state.mkdir()
        (self.state / "panes.tsv").write_text("")
        self.brief = self.tmp / "brief"
        self.brief.mkdir()
        git(self.brief, "init", "-q")
        (self.brief / "README.md").write_text("# briefing\n")
        (self.brief / "queue.md").write_text("# Queue\n")
        (self.brief / "needs-you.md").write_text("# Needs you\n")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "init")
        self.shots = self.tmp / "shots.py"
        self.shots.write_text("raise SystemExit(0)\n")

    def tidy(
        self,
        *args: str,
        now: float = NOW,
        dry_first: bool = True,
        cwd: Path | None = None,
        **env: str | None,
    ) -> subprocess.CompletedProcess:
        """Run tidy as the fleet does (an ENV value of None unsets that key). --apply goes
        only after a dry run of the same parts (the guard tested in
        test_apply_drops_only_what_the_dry_run_listed)."""
        if "--apply" in args and dry_first:
            self.tidy(
                *(a for a in args if a != "--apply"),
                now=now,
                dry_first=False,
                cwd=cwd,
                **env,
            )
        e = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("GIT_", "FLEET_", "BRIEFING_", "TECHNE_"))
        }
        e |= SAFE_ENV | {
            "FLEET_HEPH_KEEP": str(HEPH_KEEP),
            "FLEET_STATE": str(self.state),
            "BRIEFING_DIR": str(self.brief),
            "FLEET_NOW": str(now),
            "FLEET_PRUNE_SHOTS": str(self.shots),
            "TECHNE_CLEANUP": TECHNE,
            "HOME": str(self.tmp),
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
        }
        e |= env
        e = {k: v for k, v in e.items() if v is not None}
        return subprocess.run(
            [sys.executable, "-I", str(HERE / "tidy.py"), *args],
            capture_output=True,
            text=True,
            env=e,
            cwd=cwd,
            timeout=60,
            check=False,
        )

    # --- HEPH.md ------------------------------------------------------------------------

    def heph(self, text: str = HEPH, written: float = 3600) -> Path:
        p = self.state / "HEPH.md"
        p.write_text(text)
        age(p, written)
        return p

    def test_heph_keeps_the_head_start_here_and_its_last_lines(self):
        p = self.heph()
        before = p.stat().st_mtime_ns
        r = self.tidy("--apply", "heph")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        kept = p.read_text()
        self.assertIn("Rewritten at each handoff.", kept)
        self.assertIn("- 05:30 still current", kept)
        for line in (
            "late on the 18th",
            "after midnight",
            "a continuation line",
            "13:00 the 19th",
            "14:00 still",
            "five days ago",
            "06:10 two days",
        ):
            self.assertIn(line, kept)
        for line in (
            "old work",
            "six days ago",
            "still the 14th",
            "## 10-28",
            "## 2026-11-14",
        ):
            self.assertNotIn(line, kept)
        self.assertIn("## Role", kept)  # an undated section is kept whole
        self.assertIn("Heph runs the fleet (undated, from 10-27).", kept)
        self.assertEqual(
            p.stat().st_mtime_ns, before, "fleet recover reads HEPH.md's time"
        )
        self.assertIn("drops", r.stdout)

    def test_heph_dry_run_changes_nothing(self):
        p = self.heph()
        r = self.tidy("heph")
        self.assertEqual(r.returncode, 0)
        self.assertIn("would drop", r.stdout)
        self.assertEqual(p.read_text(), HEPH)

    def refused(self, text: str, why: str, **kw) -> None:
        p = self.heph(text, **kw)
        r = self.tidy("--apply", "heph")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(why, r.stdout)
        self.assertEqual(p.read_text(), text)

    def test_heph_refuses_without_start_here(self):
        self.refused(HEPH.replace("## START HERE", "## Now"), "no ## START HERE block")

    def test_heph_refuses_while_just_written(self):
        self.refused(HEPH, "was written 30 s ago", written=30)

    def test_heph_refuses_while_another_process_has_it_open(self):
        p = self.heph()
        holder = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import sys,time; f=open(sys.argv[1]); print('ready', flush=True); time.sleep(60)",
                str(p),
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            self.assertEqual(holder.stdout.readline().strip(), "ready")
            r = self.tidy("--apply", "heph")
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn(f"open in pid {holder.pid}", r.stdout)
            self.assertEqual(p.read_text(), HEPH)
        finally:
            holder.kill()
            holder.wait()

    def test_heph_that_is_a_link_is_refused(self):
        real = self.tmp / "real.md"
        real.write_text(HEPH)
        (self.state / "HEPH.md").symlink_to(real)
        r = self.tidy(
            "--apply", "heph"
        )  # its dry run first, so the list gate is passed
        self.assertEqual(r.returncode, 1)
        self.assertIn("heph: refused: HEPH.md is not a regular file", r.stdout)
        self.assertEqual(real.read_text(), HEPH)
        self.assertTrue((self.state / "HEPH.md").is_symlink())

    def test_nothing_happens_outside_the_state_folder(self):
        (self.state / "panes.tsv").unlink()
        brief = self.state / "task-gone.src"
        brief.write_text("x")
        age(brief, 30 * DAY)
        r = self.tidy("--apply", "briefs")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not the fleet's state folder", r.stdout)
        self.assertTrue(brief.exists())

    # --- briefs ---------------------------------------------------------------------------

    def test_briefs_of_live_paused_and_recent_agents_stay(self):
        old = 30 * DAY
        names = {
            "task-live.src": old,  # in panes.tsv
            "fresh-live-20261101-0900.src": old,
            "task-paused.src": old,  # paused.tsv names it
            "task-paused2.src": old,  # named only inside the paused row
            "fresh-paused2-20261101-0900.src": old,  # same agent; the row lists only task-
            "task-recent-finish.src": old,  # finished 2 days ago
            "task-old-finish.src": old,  # finished 9 days ago: goes
            "fresh-gone-20261101-0900-recover.src": old,  # goes
            "fresh-gone.src": old,  # goes
            "task-new.src": 2 * DAY,  # no registry row: waits for a launch
            "fresh-new-20261118-0900.src": 2 * DAY,  # written lately: stays
            "task-mentioned.src": old,  # its path is a panes.tsv field
            "task-unpaused.src": old,  # unpaused.tsv names it
            "fresh-unpaused-20261101-0900.src": old,  # and its fresh brief
            "task-oddtime.src": old,  # finished, with a time that cannot be read
            "fresh-oddtime-20261101-0900.src": old,  # and its fresh brief: kept as recent
            "notes.md": old,  # not a brief
        }
        for n, a in names.items():
            (self.state / n).write_text("x")
            age(self.state / n, a)
        s = self.state
        (s / "panes.tsv").write_text(
            f"%1\tlive\t{s}/task-live.src\tsid1\n%2\tother\t{s}/task-mentioned.src\tsid2\n"
        )
        (s / "paused.tsv").write_text(
            f"paused\tPAUSED 11-01: why\nx\tPAUSED: y\t%9\tpaused2\t{s}/task-paused2.src\tsid\n"
        )
        recent = dt.datetime.fromtimestamp(NOW - 2 * DAY).isoformat()
        older = dt.datetime.fromtimestamp(NOW - 9 * DAY).isoformat()
        (s / "finished.tsv").write_text(
            f"%3\trecent-finish\tb\ts\tw\tc\t{recent}\n%4\told-finish\tb\ts\tw\tc\t{older}\n"
            "%5\toddtime\tb\ts\tw\tc\tyesterday-ish\n"
            # Each protected agent also finished long ago, so only its protection keeps it.
            + "".join(
                f"%6\t{n}\tb\ts\tw\tc\t{older}\n"
                for n in ("live", "paused", "paused2", "mentioned", "unpaused")
            )
        )
        (s / "unpaused.tsv").write_text("unpaused\tsid\t2026-11-01T00:00:00\n")
        r = self.tidy("--apply", "briefs")
        self.assertEqual(r.returncode, 0, r.stdout)
        left = {p.name for p in s.iterdir()}
        gone = {
            "task-old-finish.src",
            "fresh-gone-20261101-0900-recover.src",
            "fresh-gone.src",
        }
        self.assertEqual(gone & left, set())
        self.assertEqual(set(names) - gone - left, set(), r.stdout)

    def test_a_linked_brief_is_never_followed(self):
        target = self.tmp / "elsewhere.src"
        target.write_text("keep")
        (self.state / "fresh-link.src").symlink_to(target)
        os.utime(
            self.state / "fresh-link.src", (NOW - 30 * DAY,) * 2, follow_symlinks=False
        )
        self.tidy("--apply", "briefs")
        self.assertEqual(target.read_text(), "keep")
        self.assertTrue(
            (self.state / "fresh-link.src").is_symlink(), "a link is skipped"
        )

    # --- archive --------------------------------------------------------------------------

    def test_archive_keeps_what_was_touched_inside_the_week(self):
        arc = self.state / "archive"
        (arc / "old").mkdir(parents=True)
        (arc / "old" / "a.md").write_text("x")
        (arc / "recent").mkdir()
        (arc / "recent" / "b.md").write_text("x")
        (arc / "old.tgz").write_text("x")
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "keep.md").write_text("keep")
        (arc / "link").symlink_to(outside)
        for p in (arc / "old" / "a.md", arc / "old", arc / "recent", arc / "old.tgz"):
            age(p, 30 * DAY)
        age(arc / "recent" / "b.md", DAY)
        os.utime(arc / "link", (NOW - 30 * DAY,) * 2, follow_symlinks=False)
        r = self.tidy("--apply", "archive")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(sorted(p.name for p in arc.iterdir()), ["recent"])
        self.assertEqual((outside / "keep.md").read_text(), "keep")

    def test_an_archive_that_is_a_link_is_left_alone(self):
        real = self.tmp / "real-archive"
        real.mkdir()
        (real / "x").write_text("x")
        age(real / "x", 30 * DAY)
        (self.state / "archive").symlink_to(real)
        self.tidy("--apply", "archive")
        self.assertTrue((real / "x").exists())

    # --- the briefing ---------------------------------------------------------------------

    @NEEDS_TECHNE
    def test_queue_drops_done_lines_from_before_this_week(self):
        q = (
            "# Queue\n\n## Running now\n- ✅ **Mon 11-09:** running lines stay\n\n"
            "## Done since 11-09\n"
            "- ✅ **Wed 11-18:** this week stays\n"
            "- ✅ **Sun 11-15:** last week goes\n  its continuation goes too\n"
            "- ✅ undated line stays\n"
            "- ✅ **Mon 11-16:** Monday stays\n"
            "\n## Next\n- 11-01 next items stay\n"
        )
        (self.brief / "queue.md").write_text(q)
        r = self.tidy("--apply", "queue")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        got = (self.brief / "queue.md").read_text()
        self.assertNotIn("last week goes", got)
        self.assertNotIn("its continuation", got)
        for keep in (
            "this week stays",
            "undated line stays",
            "Monday stays",
            "next items stay",
            "running lines stay",
        ):
            self.assertIn(keep, got)
        self.assertIn("## Done since 11-16", got)
        self.assertIn("1 undated lines stay", r.stdout)

    def test_done_files_are_removed_in_one_commit(self):
        (self.brief / "done").mkdir()
        (self.brief / "done" / "2026-W45.md").write_text("x")
        (self.brief / "done" / "README.md").write_text("x")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "done")
        r = self.tidy("--apply", "done")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertFalse((self.brief / "done").exists())
        self.assertIn("Retire done/", git(self.brief, "log", "-1", "--format=%s"))
        self.assertEqual(git(self.brief, "status", "--porcelain"), "")

    def test_done_files_with_edits_are_refused(self):
        (self.brief / "done").mkdir()
        (self.brief / "done" / "2026-W45.md").write_text("x")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "done")
        (self.brief / "done" / "2026-W45.md").write_text("edited")
        r = self.tidy("--apply", "done")
        self.assertEqual(r.returncode, 1)
        self.assertEqual((self.brief / "done" / "2026-W45.md").read_text(), "edited")

    @NEEDS_TECHNE
    def test_expired_removes_what_an_expired_owner_governs(self):
        fm = "---\nowner: heph\nexpires: {}\n---\n"
        files = {
            "review/old/README.md": fm.format("2026-11-01"),
            "review/old/a.png": "x",
            "review/live/README.md": fm.format("2026-12-01"),
            "review/live/b.png": "x",
            "review/note.md": fm.format("2026-11-19"),
            "review/bare.md": "no frontmatter: reported, never deleted",
        }
        for rel, text in files.items():
            (self.brief / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.brief / rel).write_text(text)
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "review")
        r = self.tidy("--apply", "expired")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        left = sorted(git(self.brief, "ls-files").split())
        self.assertEqual(
            left,
            [
                "README.md",
                "needs-you.md",
                "queue.md",
                "review/bare.md",
                "review/live/README.md",
                "review/live/b.png",
            ],
        )

    @NEEDS_TECHNE
    def test_report_says_what_is_left(self):
        (self.brief / "done").mkdir()
        (self.brief / "done" / "W1.md").write_text("x")
        (self.brief / "review").mkdir()
        (self.brief / "review" / "draft.md").write_text("x")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "x")
        self.heph()
        self.shots.write_text(
            "import sys; print('gh down', file=sys.stderr); raise SystemExit(3)\n"
        )
        out = self.tmp / "report.json"
        r = self.tidy("--report", str(out))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(out.read_text())
        self.assertEqual(data["shots_rc"], 3)
        self.assertIn("gh down", data["shots_said"])
        self.assertEqual(data["done_files"], 1)
        self.assertIn("review/", data["unowned"])
        self.assertIn("done/", data["unowned"])
        self.assertEqual(data["ts"], int(NOW))
        self.assertGreater(data["heph_bytes"], 0)

    def test_report_without_techne_says_so(self):
        out = self.tmp / "report.json"
        r = self.tidy("--report", str(out), TECHNE_CLEANUP=str(self.tmp / "missing.py"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNone(json.loads(out.read_text())["techne"])

    def test_unknown_part_is_refused(self):
        r = self.tidy("everything")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown part", r.stderr)


def load_tidy(state: Path, brief: Path, now: float = NOW):
    """tidy.py imported in this process, reading STATE, BRIEFING and NOW from the environment."""
    import importlib.util

    keys = ("FLEET_STATE", "BRIEFING_DIR", "FLEET_NOW", "FLEET_HEPH_KEEP")
    old = {k: os.environ.get(k) for k in keys}
    os.environ |= {
        "FLEET_STATE": str(state),
        "BRIEFING_DIR": str(brief),
        "FLEET_NOW": str(now),
        "FLEET_HEPH_KEEP": str(HEPH_KEEP),
    }
    try:
        spec = importlib.util.spec_from_file_location("tidy_t", HERE / "tidy.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return mod


class ReviewRound1(unittest.TestCase):
    """The shapes and guards the first review found untested (Tidy's fixtures, not its tests)."""

    setUp = Tidy.setUp
    tidy = Tidy.tidy
    heph = Tidy.heph

    def plan(self, text: str, keep_last: int = 2):
        mod = load_tidy(self.state, self.brief)
        return mod.plan_heph(text, keep_last)

    HEAD = "# H\n## START HERE\n- now\n## 2026-11-15 RECOVERY\n- 09:00 old\n"

    def test_an_unreadable_registry_protects_by_refusing(self):
        old = 30 * DAY
        (self.state / "task-parked.src").write_text("x")
        age(self.state / "task-parked.src", old)
        (self.state / "paused.tsv").write_text("parked\tPAUSED: why\n")
        os.chmod(self.state / "paused.tsv", 0)
        try:
            r = self.tidy("--apply", "briefs")
        finally:
            os.chmod(self.state / "paused.tsv", 0o600)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("briefs: refused: paused.tsv:", r.stdout)
        self.assertTrue((self.state / "task-parked.src").exists())
        (self.state / "paused.tsv").unlink()
        (
            self.state / "paused.tsv"
        ).mkdir()  # a folder by that name is no registry either
        r = self.tidy("--apply", "briefs")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue((self.state / "task-parked.src").exists())

    def test_a_held_registry_lock_refuses_the_briefs(self):
        (self.state / "fresh-gone.src").write_text("x")
        age(self.state / "fresh-gone.src", 30 * DAY)
        with open(self.state / ".registry.lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            r = self.tidy("--apply", "briefs", FLEET_REGISTRY_WAIT="0.3")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("the registry lock was held", r.stdout)
        self.assertTrue((self.state / "fresh-gone.src").exists())
        r = self.tidy("--apply", "briefs", FLEET_REGISTRY_WAIT="0.3")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertFalse((self.state / "fresh-gone.src").exists())

    def test_a_later_start_here_is_judged_by_position_alone(self):
        """No date decides: a later START HERE among the kept lines stays, one far above the cut
        goes like any old section, and one just above the cut (START_MARGIN) refuses."""
        mod = load_tidy(self.state, self.brief)

        def doc(gap: int) -> str:  # GAP lines between the later START HERE and the cut
            return (
                "# H\n## START HERE (11-20)\n- top\n## 2026-01-01 log\n"
                + "".join(f"- a {k}\n" for k in range(150 - gap))
                + "## START HERE (12-30 handoff)\n- later\n## 2026-01-02 log\n"
                + "".join(f"- b {k}\n" for k in range(gap))
                + "".join(f"- kept {k}\n" for k in range(5))
            )

        kept, _ = mod.plan_heph(doc(140), 5)  # far above the cut: an old section
        self.assertNotIn("- later\n", kept)
        self.assertIn("- top\n", kept)
        with self.assertRaisesRegex(
            ValueError, "START HERE block just above the kept lines"
        ):
            mod.plan_heph(doc(20), 5)
        # doc(g)'s later block (heading, one line) ends g + 1 lines above the cut: the
        # margin's far edge is where that end first reaches into the START_MARGIN lines.
        with self.assertRaisesRegex(
            ValueError, "START HERE block just above the kept lines"
        ):
            mod.plan_heph(doc(mod.START_MARGIN - 2), 5)
        mod.plan_heph(doc(mod.START_MARGIN - 1), 5)  # one line further up: no refusal
        kept, _ = mod.plan_heph(doc(20), 40)  # among the kept lines: it stays
        self.assertIn("- later\n", kept)
        kept, _ = mod.plan_heph(doc(20), 28)  # it is the first kept line: no refusal
        # An undated later block refuses in the margin too, and far above it stays whole.
        undated = {
            g: doc(g).replace("## START HERE (12-30 handoff)", "## START HERE")
            for g in (20, 140)
        }
        with self.assertRaisesRegex(
            ValueError, "START HERE block just above the kept lines"
        ):
            mod.plan_heph(undated[20], 5)
        kept, _ = mod.plan_heph(undated[140], 5)
        self.assertIn("- later\n", kept)

    def test_standing_rules_in_old_sections_stay(self):
        # Shapes from the live HEPH.md, in every case it uses.
        rules = [
            "- 10:00 AJ (STANDING ROUTING): free capacity first",
            "- 10:05 AJ GRANT (10-28, standing until he says otherwise)",
            "- 10:10 AJ RULE (11-01, permanent): the two orchestrators are equal",
            "- 10:15 AJ standing rule: perf #1",
            "- 10:20 (standing for MSR Stage 1)",
            "- 10:25 AJ (BINDING): trust order",
            "- 10:30 binding from 10-28",
        ]
        noise = [
            "- 09:00 old work",
            "- 11:00 a standingdesk note",
            "- 11:05 two outstanding PRs",
        ]
        text = (
            "# H\n## START HERE\n- now\n## 2026-11-10 day\n"
            + "".join(f"{ln}\n" for ln in noise[:1] + rules + noise[1:])
            + "## 2026-11-20 day\n- 09:00 x\n"
        )
        kept, s = self.plan(text)
        for ln in rules:
            self.assertIn(ln + "\n", kept)
        for ln in noise:
            self.assertNotIn(ln + "\n", kept)
        self.assertIn("## 2026-11-10 day\n", kept)
        self.assertEqual(s["standing"], len(rules))

    def test_the_registry_wait_reads_like_lib_sh(self):
        mod = load_tidy(self.state, self.brief)
        for raw, want in (
            (None, 60.0),
            ("", 60.0),
            ("x", 60.0),
            ("nan", 60.0),
            ("inf", 60.0),
            ("-1", 60.0),
            ("0", 0.0),
            ("2.5", 2.5),
        ):
            self.assertEqual(mod.wait_seconds(raw), want, raw)

    def test_heph_keeps_exactly_its_last_lines(self):
        mod = load_tidy(self.state, self.brief)
        head = "# H\n## START HERE\n- now\n## 2026-11-01 log\n"
        body = [f"- line {k}\n" for k in range(10)]
        for keep in (1, 4, 10, 50):
            kept, _ = mod.plan_heph(head + "".join(body), keep)
            got = [ln for ln in body if ln in kept]
            self.assertEqual(
                got, body[max(0, len(body) + 4 - keep - 4) :][-keep:], keep
            )
        self.assertEqual(mod.keep_lines(None), 600)
        for raw, want in (("", 600), ("x", 600), ("0", 600), ("-3", 600), ("25", 25)):
            self.assertEqual(mod.keep_lines(raw), want, raw)

    def test_a_section_cut_in_two_keeps_its_heading(self):
        text = "# H\n## START HERE\n- now\n## 2026-11-01 log\n- a\n- b\n- c\n"
        kept, _ = self.plan(text, keep_last=2)
        self.assertEqual(
            "".join(kept), "# H\n## START HERE\n- now\n## 2026-11-01 log\n- b\n- c\n"
        )

    def test_the_last_lines_stay_even_above_start_here(self):
        text = "# H\n## 2026-11-20 09:00 note above\n- AJ: newest order\n## START HERE\n- now\n"
        kept, _ = self.plan(text, keep_last=600)
        self.assertEqual("".join(kept), text)

    def test_an_undated_section_is_read_from_its_heading_alone(self):
        """Only a ## heading opens or ends a kept-whole section, by its text, never a clock."""
        mod = load_tidy(self.state, self.brief)
        text = (
            "# H\n## START HERE\n- now\n## Rules\n- r1\n### 11-15 additions\n- r2\n"
            "## Limits: at most 10-12 PRs\n- l1\n## Typo 2026-02-30 notes\n- t1\n## 2026-11-19 log\n- x\n"
        )
        got = "".join(mod.plan_heph(text, 1)[0])  # no clock is read at all
        self.assertIn("- r1\n### 11-15 additions\n- r2\n", got)
        self.assertNotIn("- l1\n", got)  # a date-shaped heading: by position
        self.assertNotIn("- t1\n", got)  # even one that is no real date

    def test_odd_line_breaks_never_shift_the_kept_lines(self):
        """Heph's review r4: split at \\n alone, so a form feed, U+2028 or a lone \\r inside a
        line never turns one line into two and pushes a newest line past the cut."""
        mod = load_tidy(self.state, self.brief)
        head = "# H\n## START HERE\n- now\n## 2026-11-01 log\n"
        for odd in ("\x0c", "\u2028", "\x85", "\r", "\v"):
            with self.subTest(odd=repr(odd)):
                text = head + "- old\n" + f"- a{odd}b{odd}c\n" + "- newest order\n"
                kept, _ = mod.plan_heph(text, 2)
                self.assertEqual(kept[-2:], [f"- a{odd}b{odd}c\n", "- newest order\n"])
                self.assertNotIn("- old\n", kept)

    def test_crlf_lines_are_kept_byte_for_byte(self):
        text = HEPH.replace("\n", "\r\n")
        p = self.state / "HEPH.md"
        p.write_bytes(text.encode())
        age(p, 3600)
        r = self.tidy("--apply", "heph")
        self.assertEqual(r.returncode, 0, r.stdout)
        out = p.read_bytes()
        self.assertTrue(out.endswith(text.encode()[-200:]))
        self.assertNotIn(b"\n", out.replace(b"\r\n", b""))

    def test_the_report_counts_what_a_tidy_would_drop(self):
        self.heph()
        r = self.tidy("--report", str(self.tmp / "r.json"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        got = json.loads((self.tmp / "r.json").read_text())
        _, s = load_tidy(self.state, self.brief).plan_heph(HEPH)
        self.assertEqual(got["heph_drop"], s["lines"] - s["kept"])
        self.assertGreater(got["heph_drop"], 0)
        self.assertTrue(got["heph_due"])  # the fixture drops more than half its keep
        self.tidy("--apply", "heph")
        self.tidy("--report", str(self.tmp / "r.json"))
        self.assertEqual(json.loads((self.tmp / "r.json").read_text())["heph_drop"], 0)

    def test_a_tidy_is_due_only_for_a_batch(self):
        """Heph's review r4 verify: a file that only grows would warn again after one line."""
        head = "# H\n## START HERE\n- now\n## 2026-11-01 log\n"
        for extra, due in ((1, False), (4, False), (5, True)):
            with self.subTest(extra=extra):
                self.heph(head + "".join(f"- l{k}\n" for k in range(10 + extra)))
                r = self.tidy(
                    "--report", str(self.tmp / "r.json"), FLEET_HEPH_KEEP="10"
                )
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                got = json.loads((self.tmp / "r.json").read_text())
                # The section's heading stays with its kept lines.
                self.assertEqual(got["heph_drop"], extra, got)
                self.assertIs(got["heph_due"], due, got)

    def test_the_report_names_a_margin_refusal_only_when_a_batch_is_due(self):
        head = "# H\n## START HERE (11-20)\n- top\n## START HERE (11-10)\n- later\n## 2026-11-01 log\n"
        for extra, due in ((3, False), (30, True)):
            with self.subTest(extra=extra):
                self.heph(head + "".join(f"- l{k}\n" for k in range(extra + 20)))
                self.tidy("--report", str(self.tmp / "r.json"), FLEET_HEPH_KEEP="20")
                got = json.loads((self.tmp / "r.json").read_text())
                self.assertIs(got["heph_due"], due, got)
                self.assertEqual("heph_refused" in got, due, got)

    def test_the_report_names_why_a_tidy_would_refuse(self):
        self.heph("# H\n## Notes\n- x\n")
        self.tidy("--report", str(self.tmp / "r.json"))
        got = json.loads((self.tmp / "r.json").read_text())
        self.assertEqual(got.get("heph_refused"), "HEPH.md has no ## START HERE block")

    def test_an_empty_heading_just_below_the_cut_stays(self):
        text = "# H\n## START HERE\n- now\n## 2026-11-17 old\n- 09:00 x\n## 2026-11-20 just opened\n"
        kept, _ = self.plan(text, keep_last=1)
        self.assertIn("## 2026-11-20 just opened\n", kept)
        self.assertNotIn("- 09:00 x\n", kept)

    def test_start_here_is_found_in_any_case(self):
        """Heph's review r5, S1: the words count in any case, at the top and lower down."""
        for top in ("## Start Here", "## start here", "## START HERE"):
            with self.subTest(top=top):
                kept, _ = self.plan(
                    f"# H\n{top}\n- now\n## 2026-11-01 log\n- a\n- b\n", 1
                )
                self.assertIn("- now\n", kept)

    def test_a_dated_start_here_block_reaching_the_margin_refuses(self):
        """Heph's review r5, N1: the whole block counts, not only its heading."""
        mod = load_tidy(self.state, self.brief)
        body = "".join(f"- old {k}\n" for k in range(200))
        text = (
            "# H\n## START HERE (11-20)\n- top\n## START HERE (11-10)\n"
            + body
            + "".join(f"- new {k}\n" for k in range(50))
        )
        cut = len(text.split("\n")) - 1 - 120  # keep 120: the block straddles the cut
        self.assertLess(
            3, cut - mod.START_MARGIN
        )  # its heading is far above the margin
        with self.assertRaisesRegex(ValueError, "line 4 is a START HERE block"):
            mod.plan_heph(text, 120)

    def test_heph_with_bytes_that_are_no_utf8_plans(self):
        p = self.state / "HEPH.md"
        p.write_bytes(HEPH.encode() + b"- a stray \xff\xfe byte\n")
        age(p, 3600)
        r = self.tidy("heph")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("would drop", r.stdout)
        self.tidy("--report", str(self.tmp / "r.json"))
        got = json.loads((self.tmp / "r.json").read_text())
        self.assertIsNone(got.get("error"), got)
        self.assertGreater(got["heph_drop"], 0, got)

    def test_no_clock_can_drop_the_newest_line(self):
        """Heph's review r3: position alone decides. Whatever FLEET_NOW reads, the last lines
        stay and only lines with that many newer ones below them go."""
        text = (
            "# H\n## START HERE (11-19 06:00)\n- now\n## 2026-11-17 06:50\n- 06:55 a\n"
            "- 07:30 Heph: written Thu 11-19 07:30\n- 07:45 AJ: STOP merging #601 until Ben replies\n"
        )
        for now in (NOW, NOW + 400 * DAY, NOW - 400 * DAY):
            with self.subTest(now=now):
                p = self.heph(text)
                r = self.tidy("--apply", "heph", now=now, FLEET_HEPH_KEEP="2")
                self.assertIn("STOP merging #601", p.read_text())
                if now < NOW:  # the clock behind the file's time: refused, nothing lost
                    self.assertIn("is later than the clock (2025-", r.stdout)
                    self.assertIn("`touch` HEPH.md and run it again", r.stdout)
                    continue
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertIn("07:30 Heph", p.read_text())
                self.assertNotIn("06:55 a", p.read_text())

    def test_the_report_prunes_the_shots_of_its_own_briefing(self):
        mod = load_tidy(self.state, self.brief)
        seen = self.tmp / "env.txt"
        self.shots.write_text(
            "import os, pathlib\n"
            f"pathlib.Path({str(seen)!r}).write_text(os.environ['BRIEFING_DIR'] + '|' + os.environ['FLEET_STATE'])\n"
        )
        with mock.patch.dict(os.environ, {"FLEET_PRUNE_SHOTS": str(self.shots)}):
            os.environ.pop("BRIEFING_DIR", None)
            with contextlib.redirect_stdout(io.StringIO()):
                mod.report(self.tmp / "report.json")
        self.assertEqual(seen.read_text(), f"{self.brief}|{self.state}")

    def test_the_real_shots_prune_under_the_suite_reaches_no_live_repo(self):
        mod = load_tidy(self.state, self.brief)
        calls = SANDBOX / "gh-calls"
        calls.unlink(missing_ok=True)
        with mock.patch.dict(
            os.environ, {"FLEET_PRUNE_SHOTS": str(HERE / "prune_shots.py")}
        ):
            with contextlib.redirect_stdout(io.StringIO()):
                mod.report(self.tmp / "report.json")
        made = calls.read_text() if calls.exists() else ""
        self.assertIn(
            "issue list -R test/no-such-briefing", made
        )  # it did ask gh, the stub
        self.assertNotIn("ajbarea/fleet-briefing", made)
        self.assertTrue(
            all("test/no-such-briefing" in c for c in made.splitlines()), made
        )

    def test_the_report_keeps_the_last_line_of_a_failed_prune(self):
        mod = load_tidy(self.state, self.brief)
        self.shots.write_text(
            "import sys\nsys.stderr.write('Traceback\\n  ' + 'x' * 400 + '\\nCalledProcessError: gh failed\\n')\nsys.exit(1)\n"
        )
        out = self.tmp / "report.json"
        with (
            mock.patch.dict(os.environ, {"FLEET_PRUNE_SHOTS": str(self.shots)}),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            mod.report(out)
        self.assertEqual(
            json.loads(out.read_text())["shots_said"], "CalledProcessError: gh failed"
        )

    def test_a_queued_task_brief_stays_and_a_finished_one_is_shelved(self):
        s = self.state
        for n in ("task-queued.src", "task-done.src"):
            (s / n).write_text("x")
            age(s / n, 30 * DAY)
        older = dt.datetime.fromtimestamp(NOW - 9 * DAY).isoformat()
        (s / "finished.tsv").write_text(f"%4\tdone\tb\ts\tw\tc\t{older}\n")
        r = self.tidy("--apply", "briefs")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(
            (s / "task-queued.src").exists(), "a brief waiting to launch stays"
        )
        self.assertFalse((s / "task-done.src").exists())
        shelved = list((s / "archive" / "briefs").glob("task-done.src.tidy-*"))
        self.assertEqual(len(shelved), 1)
        self.assertGreaterEqual(shelved[0].stat().st_mtime, time.time() - 60)
        r = self.tidy("--apply", "archive")
        self.assertTrue(shelved[0].exists(), "the archive keeps it 7 more days")

    def test_a_rebriefed_name_keeps_its_new_task_brief(self):
        s = self.state
        (s / "task-reused.src").write_text("x")
        age(s / "task-reused.src", 8 * DAY)  # written after the old run finished
        older = dt.datetime.fromtimestamp(NOW - 9 * DAY).isoformat()
        oldest = dt.datetime.fromtimestamp(NOW - 20 * DAY).isoformat()
        (s / "finished.tsv").write_text(
            # The newer run first: the last finish counts, not the last row.
            f"%5\treused\tb\ts\tw\tc\t{older}\n%4\treused\tb\ts\tw\tc\t{oldest}\n"
        )
        self.assertEqual(self.tidy("--apply", "briefs").returncode, 0)
        self.assertTrue((s / "task-reused.src").exists())
        age(
            s / "task-reused.src", 10 * DAY
        )  # the brief of the run that finished 9 days ago
        self.assertEqual(self.tidy("--apply", "briefs").returncode, 0)
        self.assertFalse((s / "task-reused.src").exists())

    def test_a_resume_brief_of_a_live_agent_stays(self):
        s = self.state
        (s / "fresh-live-20261101-0900-resume.src").write_text("x")
        age(s / "fresh-live-20261101-0900-resume.src", 30 * DAY)
        (s / "panes.tsv").write_text(f"%1\tlive\t{s}/task-live.src\tsid1\n")
        self.assertEqual(self.tidy("--apply", "briefs").returncode, 0)
        self.assertTrue((s / "fresh-live-20261101-0900-resume.src").exists())

    def test_the_dry_run_lists_everything_it_would_drop(self):
        s = self.state
        names = [f"fresh-gone{i}.src" for i in range(7)]
        for n in names:
            (s / n).write_text("x")
            age(s / n, 30 * DAY)
        self.heph()
        r = self.tidy("heph", "briefs")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("... and 2 more", r.stdout)
        listed = (s / "tidy-preview.md").read_text()
        self.assertIn(f"the full list is in {s / 'tidy-preview.md'}", r.stdout)
        for n in names:
            self.assertIn(f"\n{n}\n", listed)
        for line in ("- 00:41 old work", "- 22:00 still the 14th: dropped"):
            self.assertIn(f"\n{line}\n", listed)
        self.assertTrue(
            all((s / n).exists() for n in names), "a dry run removes nothing"
        )
        self.assertEqual(self.tidy("--apply", "briefs", dry_first=False).returncode, 0)
        left = (s / "tidy-preview.md").read_text()
        self.assertNotIn("## briefs", left, "an applied part clears its own list")
        self.assertIn("## heph", left, "and leaves the others")

    def test_a_preview_that_cannot_be_written_leaves_no_temp_file(self):
        mod = load_tidy(self.state, self.brief)
        mod.PREVIEW["briefs"] = ["fresh-x.src"]

        def fail(src, dst):
            raise OSError("disk full")

        out = io.StringIO()
        with (
            mock.patch.object(mod.os, "replace", fail),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(mod.write_preview(["briefs"]), "the full list is above")
        self.assertIn("fresh-x.src", out.getvalue())
        self.assertEqual(list(self.state.glob(".tidy-preview.*")), [])

    def test_apply_drops_only_what_the_dry_run_listed(self):
        """Heph's review r2, N5: --apply goes only when each thing it would drop was shown."""
        s = self.state
        (s / "fresh-a.src").write_text("x")
        age(s / "fresh-a.src", 30 * DAY)
        r = self.tidy("--apply", "briefs", dry_first=False)  # no dry run at all
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("briefs: refused: 1 of 1 not in the dry run's list", r.stdout)
        self.assertTrue((s / "fresh-a.src").exists())
        self.tidy("briefs")
        (s / "fresh-b.src").write_text("x")  # eligible after the dry run
        age(s / "fresh-b.src", 30 * DAY)
        r = self.tidy("--apply", "briefs", dry_first=False)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("1 of 2 not in the dry run's list", r.stdout)
        self.assertTrue((s / "fresh-a.src").exists() and (s / "fresh-b.src").exists())
        self.tidy("briefs")
        self.heph()
        self.tidy("heph")  # another part's dry run keeps the briefs list
        r = self.tidy("--apply", "briefs", dry_first=False)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertFalse((s / "fresh-a.src").exists() or (s / "fresh-b.src").exists())

    def test_the_saved_list_round_trips_any_line(self):
        import random

        mod = load_tidy(self.state, self.brief)
        rng = random.Random(5141)
        alphabet = [
            "a",
            " ",
            "#",
            "## x (3)",
            "\r",
            "\u2028",
            "\x0c",
            "\x85",
            "\x1c",
            "\v",
            "é",
            "\udcff",
        ]
        for _ in range(200):
            items = [
                "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 6)))
                for _ in range(rng.randint(1, 6))
            ]
            mod.PREVIEW.clear()
            mod.PREVIEW["heph"] = items
            mod.write_preview(["heph"])
            self.assertEqual(mod.read_preview(), {"heph": items}, items)

    def test_the_queue_list_holds_every_line_it_drops(self):
        q = (
            "# Queue\n\n## Done since 11-09\n- ✅ **Sun 11-15:** last week\n"
            "  LESSON: keep the continuation\n- ✅ **Fri 11-20:** this week\n"
        )
        (self.brief / "queue.md").write_text(q)
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "q")
        r = self.tidy("queue")
        self.assertIn("would drop 1 Done items (2 lines)", r.stdout)
        listed = (self.state / "tidy-preview.md").read_text()
        self.assertIn("  LESSON: keep the continuation\n", listed)

    def test_the_saved_list_reads_blank_and_heading_items(self):
        mod = load_tidy(self.state, self.brief)
        mod.PREVIEW["heph"] = ["## 10-28 00:40", "", "- 00:41 old work"]
        mod.write_preview(["heph"])
        self.assertEqual(
            mod.read_preview(), {"heph": ["## 10-28 00:40", "", "- 00:41 old work"]}
        )
        (self.state / "tidy-preview.md").write_text(
            mod.PREVIEW_HEAD + "## heph (5)\nx\n"
        )
        self.assertEqual(mod.read_preview(), {}, "a list cut short is no list")

    def test_a_refused_apply_keeps_its_list(self):
        p = self.heph()
        self.tidy("heph")
        age(p, 30)  # written just now: the apply waits
        r = self.tidy("--apply", "heph", dry_first=False)
        self.assertIn("was written 30 s ago", r.stdout)
        self.assertIn("## heph", (self.state / "tidy-preview.md").read_text())
        age(p, 3600)
        r = self.tidy("--apply", "heph", dry_first=False)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_apply_without_a_listed_dry_run_refuses_every_part(self):
        """Heph's review r3, S2: each part's --apply refuses without a saved list."""
        p = self.heph()
        (self.brief / "queue.md").write_text(
            "# Queue\n\n## Done since 11-09\n- ✅ **Sun 11-15:** x\n"
        )
        (self.brief / "done").mkdir()
        (self.brief / "done" / "W1.md").write_text("x")
        (self.brief / "review").mkdir()
        (self.brief / "review" / "old.md").write_text(
            "---\nowner: heph\nexpires: 2026-01-01\n---\n"
        )
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "parts")
        head = git(self.brief, "rev-parse", "HEAD")
        queue = (self.brief / "queue.md").read_text()
        for part in ("heph", "queue", "done", "expired"):
            with self.subTest(part=part):
                r = self.tidy("--apply", part, dry_first=False)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(f"{part}: refused: ", r.stdout)
                self.assertIn("not in the dry run's list", r.stdout)
        self.assertEqual(p.read_text(), HEPH)
        self.assertEqual((self.brief / "queue.md").read_text(), queue)
        self.assertEqual(git(self.brief, "rev-parse", "HEAD"), head)
        self.assertTrue((self.brief / "done" / "W1.md").exists())
        self.assertTrue((self.brief / "review" / "old.md").exists())

    def test_the_list_counts_copies_of_one_text(self):
        text = HEPH.replace("- 00:41 old work\n", "- none\n").replace(
            "- 09:00 more old work\n", "- none\n"
        )
        p = self.heph(text)
        self.tidy("heph")
        listed = (self.state / "tidy-preview.md").read_text()
        self.assertEqual(listed.splitlines().count("- none"), 2)
        mod = load_tidy(self.state, self.brief)
        got = mod.read_preview()
        got["heph"].remove("- none")  # the list shows one copy; the tidy would drop two
        mod.save_preview(got)
        r = self.tidy("--apply", "heph", dry_first=False)
        self.assertIn("heph: refused: 1 of", r.stdout)
        self.assertEqual(p.read_text(), text)

    def test_a_list_without_its_header_is_no_list(self):
        mod = load_tidy(self.state, self.brief)
        (self.state / "tidy-preview.md").write_text("x\ny\n## heph (1)\n- z\n")
        self.assertEqual(mod.read_preview(), {})

    def test_a_briefing_only_run_takes_the_tidy_lock(self):
        with open(self.state / ".tidy.lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            r = self.tidy("done")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("refused: another fleet tidy is running", r.stdout)

    def test_a_queue_line_is_dated_by_its_own_house_date(self):
        q = (
            "# Queue\n\n## Done since 11-09\n- ✅ v1-20 schema shipped **Thu 11-19**\n"
            "- ✅ **Sun 11-15:** last week\n"
        )
        (self.brief / "queue.md").write_text(q)
        r = self.tidy("queue")
        self.assertIn("would drop 1 Done items (1 lines)", r.stdout)
        self.assertNotIn("v1-20 schema", (self.state / "tidy-preview.md").read_text())

    def test_the_queue_keeps_its_line_endings(self):
        q = (
            "# Queue\r\n\r\n## Done since 11-09\r\n- ✅ **Fri 11-20:** keep\r\n"
            "- ✅ **Sun 11-15:** last week\r\n"
        )
        path = self.brief / "queue.md"
        path.write_bytes(q.encode())
        r = self.tidy("--apply", "queue")
        self.assertEqual(r.returncode, 0, r.stdout)
        out = path.read_bytes().decode()
        self.assertIn("- ✅ **Fri 11-20:** keep\r\n", out)
        self.assertNotIn("last week", out)
        self.assertNotIn("\n", out.replace("\r\n", ""))

    def test_a_queue_with_a_stray_byte_applies_byte_for_byte(self):
        q = b"# Queue\n\n## Done since 11-09\n- \xe2\x9c\x85 **Fri 11-20:** keep \xff\n- \xe2\x9c\x85 **Sun 11-15:** old\n"
        path = self.brief / "queue.md"
        path.write_bytes(q)
        r = self.tidy("--apply", "queue")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        want = q.replace(b"- \xe2\x9c\x85 **Sun 11-15:** old\n", b"").replace(
            b"since 11-09", b"since 11-16"
        )
        self.assertEqual(path.read_bytes(), want)  # the stray byte back as it was

    def test_a_queue_line_break_other_than_newline_refuses(self):
        q = "# Queue\n\n## Done since 11-09\n- ✅ **Fri 11-20:** keep\u2028- ✅ **Sun 11-15:** tail\n"
        path = self.brief / "queue.md"
        path.write_text(q)
        r = self.tidy("--apply", "queue")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(
            "queue: refused: queue.md holds a line break other than", r.stdout
        )
        self.assertEqual(path.read_text(), q)
        r = self.tidy("--report", str(self.tmp / "r.json"))
        got = json.loads((self.tmp / "r.json").read_text())
        self.assertEqual(got.get("queue_old"), 0, got)
        self.assertIsNone(got.get("error"), got)
        self.assertIn("holds a line break other than", got.get("queue_refused", ""))

    def test_an_ignored_untracked_path_is_never_removed(self):
        mod = load_tidy(self.state, self.brief)
        (self.brief / ".gitignore").write_text("done/W9.md\n")
        (self.brief / "done").mkdir()
        (self.brief / "done" / "W9.md").write_text("x")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(mod.git_remove("done", ["done/W9.md"], "m"), 1)
        self.assertIn(
            "refused: changed or untracked since the scan: done/W9.md", out.getvalue()
        )
        self.assertTrue((self.brief / "done" / "W9.md").exists())

    def test_a_second_tidy_is_refused(self):
        self.heph()
        with open(self.state / ".tidy.lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            r = self.tidy("--apply", "heph")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("refused: another fleet tidy is running", r.stdout)
        self.assertEqual((self.state / "HEPH.md").read_text(), HEPH)

    def test_heph_refuses_an_archive_that_is_a_link_or_a_file(self):
        p = self.heph()
        outside = self.tmp / "outside"
        outside.mkdir()
        (self.state / "archive").symlink_to(outside)
        r = self.tidy("--apply", "heph")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("archive/ is a link or no folder", r.stdout)
        self.assertEqual(p.read_text(), HEPH)
        self.assertEqual(list(outside.iterdir()), [])
        (self.state / "archive").unlink()
        (self.state / "archive").write_text("a file")
        r = self.tidy("--apply", "heph")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(p.read_text(), HEPH)

    def test_found_paths_outside_the_part_s_folder_are_refused(self):
        mod = load_tidy(self.state, self.brief)
        stray = self.tmp / "stray.src"
        stray.write_text("x")
        out = io.StringIO()
        with (
            mock.patch.object(
                mod, "preview", return_value=True
            ),  # past the list's gate
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(mod.tidy_found("archive", [stray], True), 1)
        self.assertIn(
            f"refused: {self.tmp} is not {self.state / 'archive'}", out.getvalue()
        )
        self.assertTrue(stray.exists())

    def test_shelve_refuses_a_path_outside_its_folder(self):
        mod = load_tidy(self.state, self.brief)
        stray = self.tmp / "stray.src"
        stray.write_text("x")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(mod.shelve([stray], self.state), 1)
        self.assertIn(f"refused: {stray} is not in {self.state}", out.getvalue())
        self.assertTrue(stray.exists())

    def test_the_preview_is_printed_when_state_is_no_state_folder(self):
        (self.brief / "done").mkdir()
        (self.brief / "done" / "W1.md").write_text("x")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "d")
        (self.state / "panes.tsv").unlink()
        r = self.tidy("done")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("## done (1)\ndone/W1.md\n", r.stdout)
        self.assertIn("the full list is above", r.stdout)
        self.assertFalse((self.state / "tidy-preview.md").exists())

    def test_shapes_that_must_never_lose_recent_lines(self):
        cases = {
            "undated newest section": "## Heph takeover (after shutdown)\n- 16:30 newest work\n",
            "a heading with only a time": "## 16:2x Heph takeover\n- 16:30 newest work\n",
            "a number range in a heading": "## Slices 1-3 plan\n- 11:00 newest work\n",
            "a future date named in a line": "## 2026-11-20 RECOVERY\n- 11-25 13:00 RIT resets\n- 09:00 newest work\n",
            "a long gap with no new date": "## 2026-11-19 day\n- 20:00 late\n- 16:00 newest work\n",
        }
        for name, tail in cases.items():
            with self.subTest(name):
                kept, _ = self.plan(self.HEAD + tail, keep_last=len(tail.splitlines()))
                self.assertIn("newest work", "".join(kept))

    def test_heph_keeps_what_it_drops_for_a_week(self):
        p = self.heph()
        r = self.tidy("--apply", "heph")
        self.assertEqual(r.returncode, 0, r.stdout)
        copies = list((self.state / "archive").glob("HEPH-dropped-*.md"))
        self.assertEqual(len(copies), 1)
        self.assertIn("00:41 old work", copies[0].read_text())
        self.assertNotIn("00:41 old work", p.read_text())

    def test_heph_changed_mid_tidy_is_refused(self):
        p = self.heph()
        self.tidy("heph")  # the dry run --apply needs
        mod = load_tidy(self.state, self.brief)
        real = mod.open_elsewhere

        def touch(path):
            p.write_text(HEPH + "- 11:59 a new line\n")
            return real(path)

        mod.open_elsewhere = touch
        self.assertEqual(mod.tidy_heph(True), 1)
        self.assertIn("a new line", p.read_text())
        arc = self.state / "archive"
        self.assertEqual(list(arc.glob("HEPH-dropped-*")) if arc.exists() else [], [])

    def test_remove_refuses_a_path_outside_its_folder(self):
        mod = load_tidy(self.state, self.brief)
        outside = self.tmp / "keep.src"
        outside.write_text("x")
        self.assertEqual(mod.remove([outside], self.state), 1)
        self.assertTrue(outside.exists())

    def test_a_folder_named_like_a_brief_is_left_alone(self):
        d = self.state / "task-folder.src"
        d.mkdir()
        (d / "x").write_text("x")
        os.utime(d, (NOW - 30 * DAY,) * 2)
        self.tidy("--apply", "briefs")
        self.assertTrue((d / "x").exists())

    def test_archive_briefs_age_one_by_one(self):
        b = self.state / "archive" / "briefs"
        b.mkdir(parents=True)
        (b / "old.src").write_text("x")
        (b / "new.src").write_text("x")
        age(b / "old.src", 30 * DAY)
        r = self.tidy("--apply", "archive")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(sorted(p.name for p in b.iterdir()), ["new.src"])

    def test_an_untracked_path_is_never_removed(self):
        mod = load_tidy(self.state, self.brief)
        (self.brief / "done").mkdir()
        (self.brief / "done" / "W1.md").write_text("x")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(mod.git_remove("done", ["done/W1.md"], "m"), 1)
        self.assertTrue((self.brief / "done" / "W1.md").exists())
        self.assertIn(
            "refused: changed or untracked since the scan: done/W1.md", out.getvalue()
        )

    def test_a_path_changed_since_the_scan_is_refused_before_git_rm(self):
        (self.brief / "done").mkdir()
        f = self.brief / "done" / "W1.md"
        f.write_text("orig")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "d")
        f.write_text("edited after the scan")
        mod = load_tidy(self.state, self.brief)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(mod.git_remove("done", ["done/W1.md"], "m"), 1)
        self.assertEqual(f.read_text(), "edited after the scan")
        self.assertIn(
            "refused: changed or untracked since the scan: done/W1.md", out.getvalue()
        )

    def test_a_failed_git_rm_keeps_an_edit_saved_meanwhile(self):
        (self.brief / "done").mkdir()
        f = self.brief / "done" / "W1.md"
        f.write_text("orig")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "d")
        mod = load_tidy(self.state, self.brief)
        real = mod.git

        def racing(*args, **kw):
            if "rm" in args:
                f.write_text("edited meanwhile")
            return real(*args, **kw)

        mod.git = racing
        self.assertEqual(mod.git_remove("done", ["done/W1.md"], "m"), 1)
        self.assertEqual(f.read_text(), "edited meanwhile")

    @NEEDS_TECHNE
    def test_queue_changed_mid_tidy_is_refused(self):
        q = "# Queue\n\n## Done since 11-09\n- ✅ **Sun 11-15:** last week\n"
        path = self.brief / "queue.md"
        path.write_text(q)
        self.tidy("queue")  # the dry run --apply needs
        mod = load_tidy(self.state, self.brief)
        real = mod.FileLock.__enter__

        def enter(lock):
            got = real(lock)
            path.write_text(q + "- a line added meanwhile\n")
            return got

        # FileLock is prune_shots' class, shared by every load: restore it after.
        with mock.patch.object(mod.FileLock, "__enter__", enter):
            self.assertEqual(mod.tidy_queue(True, mod.techne_cleanup()), 1)
        self.assertIn("added meanwhile", path.read_text())

    @NEEDS_TECHNE
    def test_expired_never_removes_what_is_only_stale(self):
        fm = "---\nowner: heph\nreviewed: 2020-01-01\n---\n"
        (self.brief / "review").mkdir()
        (self.brief / "review" / "README.md").write_text(fm)
        (self.brief / "review" / "a.png").write_text("x")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "r")
        r = self.tidy("--apply", "expired")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue((self.brief / "review" / "a.png").exists())

    def test_report_survives_a_prune_that_hangs(self):
        mod = load_tidy(self.state, self.brief)
        real = mod.subprocess.run

        def hang(cmd, *a, **k):
            if "--apply" in cmd:
                raise mod.subprocess.TimeoutExpired(cmd, 540)
            return real(cmd, *a, **k)

        mod.subprocess.run = hang
        out = self.tmp / "r.json"
        try:
            self.assertEqual(mod.report(out), 0)
        finally:
            mod.subprocess.run = real
        data = json.loads(out.read_text())
        self.assertEqual((data["shots_rc"], data["briefing"]), (124, str(self.brief)))
        self.assertIn("timed out", data["shots_said"])

    def test_report_on_a_missing_briefing_prunes_nothing_and_says_why(self):
        mod = load_tidy(self.state, self.tmp / "no-briefing")
        ran = self.tmp / "ran"
        self.shots.write_text(f"import pathlib; pathlib.Path({str(ran)!r}).touch()\n")
        out = self.tmp / "r.json"
        with mock.patch.dict(os.environ, {"FLEET_PRUNE_SHOTS": str(self.shots)}):
            self.assertEqual(mod.report(out), 0)
        data = json.loads(out.read_text())
        self.assertEqual((data["shots_rc"], data["briefing"]), (None, None))
        self.assertIn("no folder", data["briefing_said"])
        self.assertFalse(ran.exists())

    def test_report_names_a_crash(self):
        mod = load_tidy(self.state, self.brief)

        def boom():
            raise RuntimeError("roster broke")

        mod.stale_briefs = boom
        out = self.tmp / "r.json"
        self.assertEqual(mod.report(out), 0)
        self.assertIn("roster broke", json.loads(out.read_text())["error"])


def make_briefing(path: Path, done: bool = True) -> Path:
    """A briefing clone at PATH (queue.md, needs-you.md, one done/ file), committed."""
    path.mkdir(parents=True)
    git(path, "init", "-q")
    (path / "queue.md").write_text("# Queue\n")
    (path / "needs-you.md").write_text("# Needs you\n")
    if done:
        (path / "done").mkdir()
        (path / "done" / "W1.md").write_text("x")
    git(path, "add", "-A")
    git(path, "commit", "-qm", "init")
    return path


class BriefingPath(unittest.TestCase):
    """B1/B2/S3 of the review at 46fbd19: which folder is the briefing, the refusal of any
    other, and the sync lock's bounded wait."""

    setUp = Tidy.setUp
    tidy = Tidy.tidy
    heph = Tidy.heph

    def resolve(self, env: dict, home: Path) -> str:
        sys.path.insert(0, str(HERE))
        try:
            import prune_shots
        finally:
            sys.path.pop(0)
        return str(prune_shots.briefing_dir(env, home))

    def lib_sh(self, env: dict, home: Path) -> str:
        e = {"PATH": os.environ["PATH"], "HOME": str(home)} | env
        return subprocess.run(
            ["bash", "-c", f'. {str(HERE / "lib.sh")!r}; printf %s "$FLEET_BRIEFING"'],
            env=e,
            capture_output=True,
            text=True,
            check=True,
            cwd=self.tmp,
        ).stdout

    def test_the_order_is_briefing_dir_then_fleet_briefing_and_empty_is_unset(self):
        home = self.tmp / "home"  # no fleet-briefing in it
        wsl = "/mnt/c/Users/ajbar/fleet-briefing"
        cells = [
            ({}, wsl),
            ({"BRIEFING_DIR": ""}, wsl),
            ({"BRIEFING_DIR": "", "FLEET_BRIEFING": ""}, wsl),
            ({"FLEET_BRIEFING": "/b"}, "/b"),
            ({"BRIEFING_DIR": "/d"}, "/d"),
            ({"BRIEFING_DIR": "/d", "FLEET_BRIEFING": "/b"}, "/d"),
            ({"BRIEFING_DIR": "", "FLEET_BRIEFING": "/b"}, "/b"),
        ]
        for env, want in cells:
            with self.subTest(env=env):
                got = self.resolve(env, home)
                self.assertEqual(got, want)
                self.assertNotIn(got, ("", "."))

    def test_the_default_matches_lib_sh_in_every_cell(self):
        # FLEET_BRIEFING unset, empty or set; the WSL clone and ~/fleet-briefing each there or not.
        for fb in (None, "", "/elsewhere"):
            for wsl_there in (True, False):
                for home_there in (True, False):
                    cell = self.tmp / f"c-{fb!r}-{wsl_there}-{home_there}".replace(
                        "/", "_"
                    )
                    wsl, home = cell / "wsl", cell / "home"
                    home.mkdir(parents=True)
                    if wsl_there:
                        wsl.mkdir()
                    if home_there:
                        (home / "fleet-briefing").mkdir()
                    env = {"FLEET_WSL_BRIEFING": str(wsl)}
                    if fb is not None:
                        env["FLEET_BRIEFING"] = fb
                    with self.subTest(fb=fb, wsl=wsl_there, home=home_there):
                        self.assertEqual(
                            self.resolve(env, home), self.lib_sh(env, home)
                        )

    def test_unset_reaches_home_fleet_briefing_when_no_wsl_clone(self):
        native = make_briefing(self.tmp / "fleet-briefing")  # HOME is self.tmp
        r = self.tidy("--apply", "done", BRIEFING_DIR=None)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((native / "done").exists())

    def test_fleet_briefing_alone_is_honoured(self):
        other = make_briefing(self.tmp / "other")
        r = self.tidy("--apply", "done", BRIEFING_DIR=None, FLEET_BRIEFING=str(other))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((other / "done").exists())

    def test_briefing_dir_alone_is_honoured(self):
        other = make_briefing(self.tmp / "other")
        r = self.tidy("--apply", "done", BRIEFING_DIR=str(other))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((other / "done").exists())

    def test_briefing_dir_wins_over_fleet_briefing(self):
        d = make_briefing(self.tmp / "d")
        b = make_briefing(self.tmp / "b")
        r = self.tidy("--apply", "done", BRIEFING_DIR=str(d), FLEET_BRIEFING=str(b))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((d / "done").exists())
        self.assertTrue((b / "done" / "W1.md").exists())

    def test_an_empty_briefing_dir_never_acts_on_the_current_folder(self):
        here = make_briefing(self.tmp / "cwd")  # looks like a briefing, and is the cwd
        before = git(here, "rev-parse", "HEAD")
        for env in ({"BRIEFING_DIR": ""}, {"BRIEFING_DIR": "", "FLEET_BRIEFING": ""}):
            with self.subTest(env=env):
                r = self.tidy("--apply", "done", cwd=here, **env)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("so it is not the briefing", r.stdout)
                self.assertTrue((here / "done" / "W1.md").exists())
                self.assertEqual(git(here, "rev-parse", "HEAD"), before)

    def test_a_relative_briefing_dir_is_refused(self):
        here = make_briefing(self.tmp / "cwd")
        r = self.tidy("--apply", "done", cwd=here, BRIEFING_DIR=".")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("is not an absolute path", r.stdout)
        self.assertTrue((here / "done" / "W1.md").exists())

    def refused(self, brief: Path, why: str, *parts: str) -> None:
        heph = self.heph()
        heph_before = heph.read_text()
        r = self.tidy("--apply", *parts, BRIEFING_DIR=str(brief))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(why, r.stdout)
        self.assertIn("nothing changed", r.stdout)
        self.assertEqual(heph.read_text(), heph_before)  # refused before any write

    def test_a_repo_that_is_not_the_briefing_is_refused(self):
        other = self.tmp / "other"
        other.mkdir()
        git(other, "init", "-q")
        (other / "queue.md").write_text("# Queue\n")  # no needs-you.md
        (other / "done").mkdir()
        (other / "done" / "W1.md").write_text("x")
        git(other, "add", "-A")
        git(other, "commit", "-qm", "init")
        self.refused(other, "holds no queue.md and needs-you.md", "heph", "done")
        self.assertTrue((other / "done" / "W1.md").exists())
        self.assertEqual(git(other, "status", "--porcelain"), "")

    def test_a_missing_briefing_is_refused(self):
        self.refused(self.tmp / "gone", "is no folder", "heph", "queue")

    def test_a_briefing_that_is_no_git_repo_is_refused(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "queue.md").write_text("# Queue\n")
        (plain / "needs-you.md").write_text("# Needs you\n")
        self.refused(plain, "is not a git repository", "heph", "expired")

    def test_a_briefing_inside_another_repo_is_refused(self):
        outer = make_briefing(self.tmp / "outer")
        inner = outer / "inner"
        inner.mkdir()
        (inner / "queue.md").write_text("# Queue\n")
        (inner / "needs-you.md").write_text("# Needs you\n")
        (inner / "done").mkdir()
        (inner / "done" / "W2.md").write_text("x")
        git(outer, "add", "-A")
        git(outer, "commit", "-qm", "inner")
        before = git(outer, "rev-parse", "HEAD")
        self.refused(inner, "is not the top of its git repository", "heph", "done")
        self.assertEqual(git(outer, "rev-parse", "HEAD"), before)
        self.assertTrue((inner / "done" / "W2.md").exists())

    def test_heph_alone_needs_no_briefing(self):
        r = self.tidy("heph", BRIEFING_DIR=str(self.tmp / "gone"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_report_on_a_repo_that_is_not_the_briefing_prunes_nothing(self):
        other = self.tmp / "other"
        other.mkdir()
        git(other, "init", "-q")
        ran = self.tmp / "ran"
        self.shots.write_text(f"import pathlib; pathlib.Path({str(ran)!r}).touch()\n")
        out = self.tmp / "report.json"
        r = self.tidy("--report", str(out), BRIEFING_DIR=str(other))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(out.read_text())
        self.assertIsNone(data["briefing"])
        self.assertIn("holds no queue.md", data["briefing_said"])
        self.assertFalse(ran.exists())

    # --- S3: the sync lock ----------------------------------------------------------------

    @contextlib.contextmanager
    def sync_lock_held(self):
        with open(self.brief / ".git" / "fleet-sync.lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def test_a_held_sync_lock_skips_done_within_the_wait(self):
        (self.brief / "done").mkdir()
        (self.brief / "done" / "W1.md").write_text("x")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "d")
        self.tidy("done")  # the dry run, outside the lock
        before = git(self.brief, "rev-parse", "HEAD")
        with self.sync_lock_held():
            t0 = time.monotonic()
            r = self.tidy("--apply", "done", dry_first=False, FLEET_SYNC_WAIT="1")
            took = time.monotonic() - t0
        self.assertEqual(r.returncode, 75, r.stdout + r.stderr)
        self.assertLess(took, 15)
        self.assertIn(
            "done: skipped: the briefing sync held its lock for 1 s", r.stdout
        )
        self.assertTrue((self.brief / "done" / "W1.md").exists())
        self.assertEqual(git(self.brief, "rev-parse", "HEAD"), before)
        self.assertEqual(git(self.brief, "status", "--porcelain"), "")
        self.assertIn("done", (self.state / "tidy-preview.md").read_text())  # list kept

    @NEEDS_TECHNE
    def test_a_held_sync_lock_skips_the_queue_with_nothing_written(self):
        q = "# Queue\n\n## Done since 11-09\n- ✅ **Sun 11-15:** last week\n"
        (self.brief / "queue.md").write_text(q)
        self.tidy("queue")
        with self.sync_lock_held():
            t0 = time.monotonic()
            r = self.tidy("--apply", "queue", dry_first=False, FLEET_SYNC_WAIT="1")
            took = time.monotonic() - t0
        self.assertEqual(r.returncode, 75, r.stdout + r.stderr)
        self.assertLess(took, 15)
        self.assertEqual((self.brief / "queue.md").read_text(), q)
        self.assertEqual(
            sorted(
                x.name for x in self.brief.iterdir() if x.name.startswith(".queue.")
            ),
            [],
        )

    def test_a_failure_outranks_a_busy_lock(self):
        (self.brief / "done").mkdir()
        (self.brief / "done" / "W1.md").write_text("x")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "d")
        self.heph("# H\n## 2026-11-01\n- x\n")  # no START HERE: heph refuses
        self.tidy("done")
        with self.sync_lock_held():
            r = self.tidy(
                "--apply", "heph", "done", dry_first=False, FLEET_SYNC_WAIT="0"
            )
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("done: skipped", r.stdout)

    def test_a_freed_sync_lock_lets_done_go(self):
        (self.brief / "done").mkdir()
        (self.brief / "done" / "W1.md").write_text("x")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "d")
        holder = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import fcntl, sys, time; f = open(sys.argv[1], 'a'); "
                "fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True); time.sleep(1.5)",
                str(self.brief / ".git" / "fleet-sync.lock"),
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            self.tidy("done")
            r = self.tidy("--apply", "done", dry_first=False, FLEET_SYNC_WAIT="20")
        finally:
            holder.wait(timeout=30)
            holder.stdout.close()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.brief / "done").exists())

    # --- report() writing its file ----------------------------------------------------------

    def test_a_report_that_cannot_be_written_says_so_and_leaves_no_temp(self):
        for out, why in (
            (self.tmp / "no-folder" / "r.json", "No such file"),
            (self.tmp / "a-folder", "could not write"),
        ):
            with self.subTest(out=out):
                if why == "could not write":
                    out.mkdir()
                r = self.tidy("--report", str(out))
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("report: could not write", r.stderr)
                self.assertIn(why, r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertEqual([x.name for x in self.tmp.rglob("*.tmp")], [])


# HEPH.md as the orchestrator writes it (11-30): START HERE first with bold paragraphs, older
# handoffs kept as PREVIOUS START HERE sections, then every log line under one undated heading.
REAL_HEPH_HEAD = """## START HERE (Sun 11-29 10:0x, Heph 24dcc544 on Personal; written before a shutdown)

**Sun 11-29 13:5x update (Heph 315ee84e, pane %1):** the current state.
**Resume steps:** (1) orchestrator.pane = your own. (2) read queue.md.

## PREVIOUS START HERE (Fri 11-27 17:2x, Heph 24dcc544 pane %1; replaced at each handover)

**Crons (this session):** Duet 067ef5bf; stall sweep paused while idle.

## PREVIOUS START HERE (Fri 11-27 12:2x, Heph ec770f57 pane %0; replaced at each handover)

**AJ 11-27 12:3x (standing until he says otherwise):** at most two workers at once.

## Log (append below)
- 13:3x ROTATION Athena 2fa9e91a (%95, ctx 34%) -> Heph.
- 11-27 12:2x RECOVER Heph ec770f57 (%0): orchestrator.pane set.
"""


def real_heph(extra: int, start: tuple[int, int] = (11, 28)) -> str:
    """REAL_HEPH_HEAD plus EXTRA log lines "- MM-DD HH:Mx ...", one day per 10 lines from
    START, rolling over the year end."""
    day = dt.date(2026, *start)
    out = []
    for i in range(extra):
        d = day + dt.timedelta(days=i // 10)
        out.append(f"- {d:%m-%d} {i % 24:02d}:{i % 6}x entry {i}\n")
    return REAL_HEPH_HEAD + "".join(out)


class Round1(unittest.TestCase):
    """The review of c4c32dd: HEPH.md's real undated log, inherited GIT_* variables, the
    restore after a failed commit, and an empty FLEET_STATE."""

    setUp = Tidy.setUp
    tidy = Tidy.tidy
    heph = Tidy.heph
    plan = ReviewRound1.plan

    # --- 1. the undated log section is cut by position ----------------------------------

    def test_the_real_log_section_shrinks_to_its_last_lines(self):
        text = real_heph(3000)
        kept, s = self.plan(text, 600)
        joined = "".join(kept)
        self.assertLess(
            s["kept"], 640, s["kept"]
        )  # 600 + START HERE + headings + standing
        self.assertIn("## START HERE (Sun 11-29", joined)
        self.assertIn("**Resume steps:**", joined)
        self.assertIn("## Log (append below)\n", joined)
        self.assertIn("entry 2999\n", joined)
        self.assertIn("entry 2400\n", joined)  # the 600th line from the end
        self.assertNotIn("entry 2399\n", joined)
        self.assertNotIn("- 13:3x ROTATION", joined)  # the oldest log line goes
        self.assertIn(
            "standing until he says otherwise", joined
        )  # a standing rule stays
        self.assertEqual(s["standing"], 1)

    def test_a_short_real_log_keeps_everything(self):
        text = real_heph(100)
        kept, s = self.plan(text, 600)
        self.assertEqual("".join(kept), text)

    def test_the_log_is_cut_by_position_across_the_year_end(self):
        # 12-28 .. 01-06: MM-DD carries no year, so position alone says 01-02 is newer.
        text = real_heph(100, start=(12, 28))
        kept, _ = self.plan(text, 40)
        log = [ln for ln in kept if ln.startswith("- ") and "entry" in ln]
        self.assertEqual(
            [ln.split()[-1] for ln in log], [str(i) for i in range(60, 100)]
        )
        self.assertEqual({ln[2:7] for ln in log}, {"01-03", "01-04", "01-05", "01-06"})
        self.assertFalse(any(ln[2:4] == "12" for ln in kept if ln.startswith("- ")))

    def test_an_undated_section_that_is_no_log_stays_whole(self):
        text = (
            "## START HERE\n- now\n"
            "## Role\nHeph runs the fleet.\n- rule one\n- rule two\n"
            "## Log (append below)\n- 13:3x one\n- 11-27 12:2x two\n- 11-28 09:00 three\n"
        )
        kept, _ = self.plan(text, 1)
        self.assertEqual(
            "".join(kept),
            "## START HERE\n- now\n## Role\nHeph runs the fleet.\n- rule one\n- rule two\n"
            "## Log (append below)\n- 11-28 09:00 three\n",
        )

    def test_apply_shrinks_a_real_shaped_heph_and_the_report_says_it_is_due(self):
        p = self.heph(real_heph(1500))
        out = self.tmp / "report.json"
        r = self.tidy("--report", str(out), FLEET_HEPH_KEEP="600")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(json.loads(out.read_text())["heph_due"])
        r = self.tidy("--apply", "heph", FLEET_HEPH_KEEP="600")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(len(p.read_text().splitlines()), 640)

    # --- 2. inherited GIT_* variables never aim git at another repository -----------------

    def decoy(self) -> Path:
        d = make_briefing(self.tmp / "decoy")
        (d / "done" / "DECOY.md").write_text("x")
        git(d, "add", "-A")
        git(d, "commit", "-qm", "decoy")
        return d

    def git_env(self, d: Path) -> dict:
        return {
            "GIT_DIR": str(d / ".git"),
            "GIT_WORK_TREE": str(d),
            "GIT_INDEX_FILE": str(d / ".git" / "index"),
            "GIT_OBJECT_DIRECTORY": str(d / ".git" / "objects"),
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "core.hooksPath",
            "GIT_CONFIG_VALUE_0": str(self.tmp / "no-hooks"),
        }

    def test_done_ignores_an_inherited_git_dir_and_index(self):
        d = self.decoy()
        (self.brief / "done").mkdir()
        (self.brief / "done" / "W1.md").write_text("x")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "d")
        before = git(d, "rev-parse", "HEAD")
        r = self.tidy("--apply", "done", **self.git_env(d))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.brief / "done").exists())
        self.assertIn("Retire done/", git(self.brief, "log", "-1", "--format=%s"))
        self.assertEqual(git(self.brief, "status", "--porcelain"), "")
        self.assertEqual(git(d, "rev-parse", "HEAD"), before)
        self.assertTrue((d / "done" / "DECOY.md").exists())
        self.assertEqual(git(d, "status", "--porcelain"), "")

    def test_the_identity_check_ignores_an_inherited_git_dir(self):
        d = self.decoy()
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "queue.md").write_text("# Queue\n")
        (plain / "needs-you.md").write_text("# Needs you\n")
        env = self.git_env(d) | {"GIT_WORK_TREE": str(plain)}
        r = self.tidy("--apply", "done", BRIEFING_DIR=str(plain), **env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("is not a git repository", r.stdout)
        self.assertTrue((d / "done" / "DECOY.md").exists())

    # --- 3. a failed commit puts back what git rm removed --------------------------------

    def test_a_commit_refused_by_a_hook_restores_the_removed_files(self):
        (self.brief / "done").mkdir()
        (self.brief / "done" / "W1.md").write_text("x")
        git(self.brief, "add", "-A")
        git(self.brief, "commit", "-qm", "d")
        hook = self.brief / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho refused by hook >&2\nexit 1\n")
        hook.chmod(0o755)
        before = git(self.brief, "rev-parse", "HEAD")
        r = self.tidy("--apply", "done")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("failed, nothing removed", r.stdout)
        self.assertEqual((self.brief / "done" / "W1.md").read_text(), "x")
        self.assertEqual(git(self.brief, "rev-parse", "HEAD"), before)
        self.assertEqual(git(self.brief, "status", "--porcelain"), "")

    # --- 4. an empty FLEET_STATE is unset, never the current folder ---------------------

    def test_an_empty_fleet_state_never_tidies_the_current_folder(self):
        cwd = self.tmp / "cwd"
        cwd.mkdir()
        (cwd / "panes.tsv").write_text("")
        heph = cwd / "HEPH.md"
        heph.write_text(HEPH)
        age(heph, 3600)
        before = heph.read_text()
        r = self.tidy("--apply", "heph", cwd=cwd, FLEET_STATE="")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(".local/state/fleet-orchestrator holds no panes.tsv", r.stdout)
        self.assertEqual(heph.read_text(), before)
        self.assertFalse((cwd / "tidy-preview.md").exists())

    def test_state_dir_reads_empty_as_unset(self):
        sys.path.insert(0, str(HERE))
        try:
            import prune_shots
        finally:
            sys.path.pop(0)
        default = Path.home() / ".local/state/fleet-orchestrator"
        self.assertEqual(prune_shots.state_dir({"FLEET_STATE": ""}), default)
        self.assertEqual(prune_shots.state_dir({}), default)
        self.assertEqual(prune_shots.state_dir({"FLEET_STATE": "/s"}), Path("/s"))


HANDOVER = (
    "## START HERE (handover: Athena -> Heph)\n"
    "- 13:5x cp42 running on RIT, watcher on %2\n"
    "- 13:5x read queue.md before anything else\n"
    "## Log (append below)\n"
)


def log_lines(a: int, b: int) -> str:
    return "".join(f"- 11-29 {k % 24:02d}:{k % 6}x entry {k}\n" for k in range(a, b))


class Round2(unittest.TestCase):
    """The review of 4466862: an undated handover block, entries cut and kept whole, a
    dead trim made visible by size, and FLEET_HEPH."""

    setUp = Tidy.setUp
    tidy = Tidy.tidy
    heph = Tidy.heph
    plan = ReviewRound1.plan

    def handover_doc(self, below: int) -> str:
        """The real shape with an undated handover block, then BELOW log lines under it."""
        return (
            REAL_HEPH_HEAD + log_lines(0, 900) + HANDOVER + log_lines(900, 900 + below)
        )

    # --- 1. an undated START HERE block is never cut as a log ------------------------------

    def test_an_undated_handover_just_above_the_cut_refuses_end_to_end(self):
        p = self.heph(self.handover_doc(640))  # its end sits 40 lines above the cut
        before = p.read_text()
        out = self.tmp / "report.json"
        r = self.tidy("--report", str(out), FLEET_HEPH_KEEP="600")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(out.read_text())
        self.assertTrue(data["heph_due"])
        self.assertIn(
            "START HERE block just above the kept lines", data["heph_refused"]
        )
        r = self.tidy("--apply", "heph", FLEET_HEPH_KEEP="600")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("refused", r.stdout)
        self.assertEqual(p.read_text(), before)

    def test_an_undated_handover_far_above_the_cut_stays_whole(self):
        p = self.heph(self.handover_doc(900))
        r = self.tidy("--apply", "heph", FLEET_HEPH_KEEP="600")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = p.read_text()
        self.assertIn(HANDOVER.split("## Log")[0], text)  # heading and both bullets
        self.assertNotIn("entry 899\n", text)  # the log above it still goes
        self.assertLess(len(text.splitlines()), 640)

    # --- 2. an entry goes or stays whole ----------------------------------------------------

    def test_an_entry_reaching_the_cut_stays_whole(self):
        text = (
            "## START HERE\n- now\n## Log (append below)\n- 11-27 09:00 one\n"
            "- 11-27 12:3x two, written\n  over two lines\n- 11-28 09:00 three\n"
        )
        kept, s = self.plan(text, 2)  # the cut falls on "over two lines"
        joined = "".join(kept)
        self.assertIn("- 11-27 12:3x two, written\n  over two lines\n", joined)
        self.assertNotIn("one\n", joined)
        self.assertNotIn("- 11-27 12:3x two", "".join(s["dropped_lines"]))

    def test_a_standing_entry_keeps_its_continuation(self):
        text = (
            "## START HERE\n- now\n## Log (append below)\n"
            "- 11-27 12:3x AJ (standing): max two workers,\n  one job each\n"
            "- 11-27 12:4x other\n  its detail\n- 11-28 09:00 last\n"
        )
        kept, s = self.plan(text, 1)
        joined = "".join(kept)
        self.assertIn("(standing): max two workers,\n  one job each\n", joined)
        self.assertNotIn("other", joined)
        self.assertNotIn("its detail", joined)  # no orphaned continuation line
        self.assertEqual(s["standing"], 1)

    # --- 4. FLEET_HEPH, as lib.sh -----------------------------------------------------------

    def test_fleet_heph_names_the_file_and_empty_is_unset(self):
        own = self.heph(real_heph(1500))
        own_before = own.read_text()
        other = self.tmp / "elsewhere" / "HEPH.md"
        other.parent.mkdir()
        other.write_text(real_heph(1500))
        age(other, 3600)
        r = self.tidy("--apply", "heph", FLEET_HEPH_KEEP="600", FLEET_HEPH=str(other))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(len(other.read_text().splitlines()), 640)
        self.assertEqual(own.read_text(), own_before)
        r = self.tidy("--apply", "heph", FLEET_HEPH_KEEP="600", FLEET_HEPH="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(len(own.read_text().splitlines()), 640)

    def test_a_relative_fleet_heph_is_refused(self):
        cwd = self.tmp / "cwd"
        cwd.mkdir()
        (cwd / "HEPH.md").write_text(real_heph(1500))
        before = (cwd / "HEPH.md").read_text()
        r = self.tidy("--apply", "heph", cwd=cwd, FLEET_HEPH="HEPH.md")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("is not an absolute path", r.stdout)
        self.assertEqual((cwd / "HEPH.md").read_text(), before)

    def test_the_report_sizes_fleet_heph(self):
        other = self.tmp / "elsewhere.md"
        other.write_text("x" * 5000)
        out = self.tmp / "report.json"
        r = self.tidy("--report", str(out), FLEET_HEPH=str(other))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(out.read_text())["heph_bytes"], 5000)


if __name__ == "__main__":
    unittest.main()
