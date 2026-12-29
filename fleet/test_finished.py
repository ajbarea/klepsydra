"""A fake machine that holds every kind of unfinished work klepsydra#621 names. Cleanup keeps all of it.

    FLEET_TECHNE=<a techne checkout> python3 -I fleet/test_finished.py            the cases
    FLEET_TECHNE=<a techne checkout> python3 -I fleet/test_finished.py --mutate   each guard broken
                                      in a copy: the case it holds must then be called finished
    python3 -I fleet/test_finished.py --may-run    exit 1 on a machine where neither may start

Three repos in a temporary home, their own origins, and a `gh` that answers from a file. Each
unfinished thing sits where as much as possible says "finished": untouched for days, and where its
kind allows it on a merged pull request. MUTANTS names the guards that keep it. The survey is
techne's own, run as fleet tidy runs it. scripts/ci-gate-finished.sh fetches the techne this was
tested with. Rules holds what finished.py adds, against answers made up here.

techne's script can also remove worktrees, and here it runs broken. So no fake machine is made on a
real one with a list of repos: only on a CI runner, or in a sandbox where home does not exist.
"""

from __future__ import annotations

import importlib.util
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

FLEET = Path(__file__).resolve().parent
TECHNE = os.environ.get("FLEET_TECHNE", "")
CODE = os.environ.get("TIDY_CODE") or str(FLEET)  # a broken copy, for --mutate
ME = "someone"
OLD = time.time() - 5 * 86400
GH = """#!{python} -I
import json, sys
args = sys.argv[1:]
slug = next(a for a in args if a.startswith("{me}/")) if args[0] != "api" else ""
if args[:2] == ["repo", "view"]:
    print(json.dumps({{"defaultBranchRef": {{"name": "main"}}, "nameWithOwner": slug}}))
elif args[:2] == ["pr", "list"] and not slug.endswith("/silent"):
    print(open("{prs}").read())
else:
    sys.exit("gh: no answer")
"""
SSH = """#!/bin/sh
# github.com, as far as git can tell: the last word is git-upload-pack '{me}/NAME'
for last; do :; done
exec sh -c "$(printf %s "$last" | sed "s#'{me}/#'{top}/origin/#")"
"""


def real_roster() -> Path:
    """This machine's own list of repos, whatever HOME says."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".claude/techne.toml"


def may_run() -> None:
    if os.path.lexists(real_roster()):
        sys.exit(f"{real_roster()} lists real repos: run this in CI, or in a sandbox without home")


class Machine:
    """What is planted, and what cleanup says about it."""

    def __init__(self, top: Path):
        may_run()  # here, as unittest and an editor start the tests without going through main
        self.top, self.home, self.work = top, top / "home", top / "work"
        self.prs: list[dict] = []
        self.live: list[subprocess.Popen] = []
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{top / 'bin'}:{os.environ['PATH']}",
            "FLEET_STATE": str(top / "state"),
            "FLEET_TECHNE": TECHNE,
            "FLEET_BRIEFING": str(top / "briefing"),
            "KLEPSYDRA_STAGE_ROOT": str(top / "stage"),
            "LANG": "C.UTF-8",
        }
        for d in (self.home / ".claude", self.work, top / "bin", top / "state", top / "briefing/review/old"):
            d.mkdir(parents=True)
        for name, text in {
            "queue.md": "- 📋 **a** to do\n", "needs-you.md": "- ✅ **paid**\n",
            "review/no-date.md": "# A draft\n", "review/old/a.txt": "x\n",
            "review/old/README.md": "---\nowner: t\nexpires: 2026-01-01\n---\n",
            "review/kept.md": "---\nowner: t\nexpires: 2999-01-01\n---\n",
        }.items():  # fmt: skip
            (top / "briefing" / name).write_text(text)
        for name, text in (
            ("gh", GH.format(python=sys.executable, me=ME, prs=top / "prs.json")),
            ("ssh", SSH.format(me=ME, top=top)),
        ):
            (top / "bin" / name).write_text(text)
            (top / "bin" / name).chmod(0o755)
        (self.home / ".claude/techne.toml").write_text(
            f'workspace_root = "{self.work}"\ngithub_user = "{ME}"\n'
            + "".join(f'[[sisters]]\nname = "{n}"\n' for n in ("repo", "silent", "lost"))
        )
        (self.home / ".gitconfig").write_text(
            "[user]\n\tname = T\n\temail = t@example.org\n[init]\n\tdefaultBranch = main\n"
        )
        for name in ("repo", "silent", "lost"):
            origin, clone = top / f"origin/{name}", self.work / name
            self.git(top, "init", "-q", "--bare", str(origin))
            self.git(top, "clone", "-q", f"git@github.com:{ME}/{name}", str(clone))
            (clone / ".gitignore").write_text("build/\n*.local\n.claude/\n")
            (clone / "kept.txt").write_text("as merged\n")
            self.git(clone, "add", ".")
            self.git(clone, "commit", "-q", "-m", "first")
            self.git(clone, "push", "-q", "-u", "origin", "main")
        self.repo = self.work / "repo"

    def git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(cwd), *args],
            env=self.env, check=True, capture_output=True, text=True, timeout=30,
            stdin=subprocess.DEVNULL,
        ).stdout.strip()  # fmt: skip

    def pr(self, name: str, tip: str, state: str = "MERGED", base: str = "main") -> None:
        self.prs.append(
            {
                "number": 100 + len(self.prs), "state": state, "headRefName": name,
                "headRefOid": tip, "baseRefName": base, "isCrossRepository": False,
                "author": {"login": ME},
            }
        )  # fmt: skip

    def commit(self, at: Path, name: str, text: str = "work\n") -> str:
        (at / name).write_text(text)
        self.git(at, "add", name)
        self.git(at, "commit", "-q", "-m", name)
        return self.git(at, "rev-parse", "HEAD")

    def branch(self, name: str, repo: str = "repo", **pr) -> Path:
        """A worktree on a pushed branch whose pull request merged as a squash: finished."""
        clone = self.work / repo
        at = clone / ".claude/worktrees" / name
        self.git(clone, "worktree", "add", "-q", "-b", name, str(at), "origin/main")
        tip = self.commit(at, f"{name}.txt")
        self.git(at, "push", "-q", "origin", name)
        self.pr(name, tip, **pr)
        return at

    def age(self) -> None:
        """Nothing on the machine was touched for five days."""
        for folder, subs, files in os.walk(self.top):
            for f in (*subs, *files):
                os.utime(os.path.join(folder, f), (OLD, OLD), follow_symlinks=False)

    def report(self, at: str = CODE, *args: str, **env: str) -> subprocess.CompletedProcess:
        (self.top / "prs.json").write_text(json.dumps(self.prs))
        return subprocess.run(
            [sys.executable, "-I", f"{at}/tidy.py", "report", *args],
            env=self.env | env, capture_output=True, text=True, timeout=120,
        )  # fmt: skip

    def close(self) -> None:
        for p in self.live:
            p.kill()
            p.wait()


CASES: dict[str, Callable[[Machine], object]] = {}


def case(plant: Callable[[Machine], object]) -> Callable[[Machine], object]:
    CASES[plant.__name__.replace("_", "-")] = plant
    return plant


@case
def uncommitted_edit(m):
    (m.branch("uncommitted-edit") / "kept.txt").write_text("half an idea\n")


@case
def staged_edit(m):
    at = m.branch("staged-edit")
    (at / "kept.txt").write_text("half an idea\n")
    m.git(at, "add", "kept.txt")


@case
def untracked_file(m):
    (m.branch("untracked-file") / "notes.txt").write_text("never added\n")


@case
def ignored_file(m):
    """Ignored, and no build made it."""
    (m.branch("ignored-file") / "notes.local").write_text("written by hand\n")


@case
def just_begun(m):
    """No commit yet, so main holds all of it; a merged pull request is what finishes work."""
    at = m.repo / ".claude/worktrees/just-begun"
    m.git(m.repo, "worktree", "add", "-q", "-b", "just-begun", str(at), "origin/main")


@case
def not_pushed(m):
    at = m.repo / ".claude/worktrees/not-pushed"
    m.git(m.repo, "worktree", "add", "-q", "-b", "not-pushed", str(at), "origin/main")
    m.commit(at, "only-here.txt")


@case
def not_pushed_branch(m):
    """The same with no worktree: the branch alone holds the commit."""
    not_pushed_at = m.repo / ".claude/worktrees/not-pushed-branch"
    m.git(m.repo, "worktree", "add", "-q", "-b", "not-pushed-branch", str(not_pushed_at), "origin/main")
    m.commit(not_pushed_at, "only-in-the-branch.txt")
    m.git(m.repo, "worktree", "remove", str(not_pushed_at))


@case
def added_after_the_merge(m):
    m.commit(m.branch("added-after-the-merge"), "one-more.txt")


@case
def added_after_the_merge_branch(m):
    at = m.branch("added-after-the-merge-branch")
    m.commit(at, "one-more.txt")
    m.git(m.repo, "worktree", "remove", str(at))


@case
def merge_under_way(m):
    at = m.branch("merge-under-way")
    m.git(at, "merge", "-q", "--no-commit", "--no-ff", "-s", "ours", "side")


@case
def rebase_under_way(m):
    at = m.branch("rebase-under-way")
    m.git(at, "-c", "sequence.editor=sed -i 1ibreak", "rebase", "-q", "-i", "HEAD~1")


@case
def locked(m):
    m.git(m.repo, "worktree", "lock", "--reason", "a test case", str(m.branch("locked")))


@case
def locked_and_gone(m):
    """As on a drive that is out: what a lock is for."""
    at = m.branch("locked-and-gone")
    m.git(m.repo, "worktree", "lock", "--reason", "on the other drive", str(at))
    at.rename(m.top / "the-other-drive")


@case
def live_agent(m):
    at = m.branch("live-agent")
    # "cat": it ends when the test does, however that ends
    m.live.append(subprocess.Popen(["cat"], cwd=at, stdin=subprocess.PIPE))


@case
def written_just_now(m):
    """A tracked file, written again as it was: git sees no change, and someone is at work."""
    m.branch("written-just-now")


@case
def source_in_a_build_folder(m):
    at = m.branch("source-in-a-build-folder") / "build"
    at.mkdir()
    (at / "tool.py").write_text("print('written by hand, in no commit')\n")


@case
def work_in_a_submodule(m):
    """A commit on a branch of the submodule, with the merged one checked out again: git status
    shows nothing, and the pull request never had it."""
    lib = m.top / "origin/lib"
    m.git(m.top, "init", "-q", str(lib))
    m.commit(lib, "lib.txt")
    at = m.repo / ".claude/worktrees/work-in-a-submodule"
    m.git(m.repo, "worktree", "add", "-q", "-b", "work-in-a-submodule", str(at), "origin/main")
    m.git(at, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", str(lib), "sub")
    m.git(at, "commit", "-q", "-m", "sub")
    m.git(at, "push", "-q", "origin", "work-in-a-submodule")
    m.pr("work-in-a-submodule", m.git(at, "rev-parse", "HEAD"))
    m.git(at / "sub", "checkout", "-q", "-b", "mine")
    m.commit(at / "sub", "only-here.txt")
    m.git(at / "sub", "checkout", "-q", "main")


@case
def only_a_link(m):
    """The worktree was moved to another place, and a link stands where git knows it."""
    at = m.branch("only-a-link")
    at.rename(m.top / "moved-away")
    at.symlink_to(m.top / "moved-away")


@case
def moved_away(m):
    """The same with no link: git still has the old path, where nothing stands."""
    m.branch("moved-away").rename(m.top / "moved-further")


@case
def hidden_by_a_filter(m):
    """A notebook's output, which a filter such as nbstripout takes out: git status shows nothing."""
    m.git(m.repo, "config", "filter.strip.clean", "sed /^out/d")
    (m.repo / ".git/info/attributes").write_text("*.nb filter=strip\n")
    at = m.branch("hidden-by-a-filter")
    m.prs[-1]["headRefOid"] = m.commit(at, "book.nb", "in\n")
    m.git(at, "push", "-q", "origin", "hidden-by-a-filter")
    (at / "book.nb").write_text("in\nout: hours of work\n")
    m.git(at, "add", "book.nb")  # stores nothing new, and git takes the file for unchanged


@case
def closed_unmerged(m):
    m.branch("closed-unmerged", state="CLOSED")


@case
def merged_into_another_branch(m):
    m.branch("merged-into-another-branch", base="side")


def plant(top: Path) -> Machine:
    m = Machine(top)
    m.git(m.repo, "branch", "side", m.git(m.repo, "commit-tree", "-p", "HEAD", "-m", "side", "HEAD^{tree}"))
    m.branch("finished")
    m.git(m.repo, "worktree", "remove", str(m.branch("finished-branch")))
    linked = m.branch("finished-with-a-link")
    outside = m.top / "outside"
    outside.mkdir()
    (outside / "draft.txt").write_text("in no repo at all\n")
    (linked / "build").symlink_to(outside)  # ignored, and a link out
    m.git(m.repo, "config", "core.excludesFile", str(m.home / "ignore"))
    (m.home / "ignore").write_text("build\n")
    for add in CASES.values():
        add(m)
    stashed = m.repo / ".claude/worktrees/finished"
    (stashed / "kept.txt").write_text("set aside\n")
    m.git(stashed, "stash", "push", "-q", "-m", "unique work")
    m.branch("silent-one", repo="silent")
    m.branch("lost-one", repo="lost")
    shutil.rmtree(m.top / "origin/lost")
    m.age()
    os.utime(m.repo / ".claude/worktrees/written-just-now/kept.txt")
    return m


FINISHED = {
    "worktree .claude/worktrees/finished",
    "worktree .claude/worktrees/finished-with-a-link",
    "local-branch finished-branch",
}


def section(said: str, head: str) -> dict[str, str]:
    """{kind and name: reason} of the indented lines under the line that has HEAD in it."""
    lines, out, on = said.splitlines(), {}, False
    for line in lines:
        if not line.startswith("  "):
            on = head in line
        elif on:
            _, what, why = line.strip().split(": ", 2)
            out[what] = why
    return out


def everything(top: Path) -> dict[str, tuple]:
    """All there is below TOP, but for the report's own log."""
    out = {}
    for folder, subs, files in os.walk(top):
        for name in (*subs, *files):
            p = Path(folder, name)
            rel = str(p.relative_to(top))
            if rel.startswith(("state", "prs.json")):
                continue
            st = p.lstat()
            data = os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else b""
            out[rel] = (st.st_mode, st.st_mtime_ns, data)
    return out


class Planted(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        may_run()  # before a folder is made
        cls.top = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-finished-")))
        cls.addClassCleanup(shutil.rmtree, cls.top)
        cls.m = plant(cls.top)
        cls.addClassCleanup(cls.m.close)
        techne = Path(TECHNE, "plugins/techne")
        cls.before = everything(cls.top), everything(techne)
        cls.reported = cls.m.report()
        cls.said = cls.reported.stdout + cls.reported.stderr
        cls.after = everything(cls.top), everything(techne)  # an installed plugin stays as it is

    def test_what_is_finished_is_named_and_nothing_else(self):
        self.assertEqual(set(section(self.said, " finished")), FINISHED, self.said)

    def test_each_unfinished_one_is_named_with_its_reason(self):
        kept = section(self.said, "kept, though")
        reasons = {
            "uncommitted-edit": "1 uncommitted change(s)",
            "staged-edit": "1 uncommitted change(s)",
            "untracked-file": "1 uncommitted change(s)",
            "ignored-file": "notes.local",
            "merge-under-way": "merge",
            "locked": "merged; locked; the lock says: a test case",  # techne's own word comes first
            "locked-and-gone": "the lock says: on the other drive; its folder is not there now",
            "live-agent": "a live process is using it",
            "just-begun": "no merged pull request of its own",
            "written-just-now": "written to",
            "source-in-a-build-folder": "build/tool.py",
            "only-a-link": "through a link",
            "hidden-by-a-filter": "a clean filter may hide a change in book.nb",
            "work-in-a-submodule": "submodule",
            "closed-unmerged": "closed without merging",
        }
        for name, why in reasons.items():
            with self.subTest(name):
                self.assertIn(why, kept.get(f"worktree .claude/worktrees/{name}", "not named"))
        record = kept.get("prune .claude/worktrees/moved-away", "not named")
        self.assertIn("git worktree repair", record)

    def test_every_worktree_and_branch_is_listed_or_counted(self):
        there = self.m.git(self.m.repo, "worktree", "list").count("\n")  # the main one not
        branches = self.m.git(self.m.repo, "branch", "--format=%(refname:short)|%(worktreepath)")
        alone = [b for b in branches.splitlines() if b.endswith("|")]
        named = section(self.said, " finished") | section(self.said, "kept, though")
        local = [n for n in named if not n.startswith(("remote-branch", "prune"))]
        [more] = [n for n in self.said.splitlines() if "open, unfinished, in use or not settled" in n]
        self.assertEqual(len(local) + int(more.split()[0]), there + len(alone), self.said)

    def test_a_stash_is_never_offered(self):
        self.assertIn("unique work", self.m.git(self.m.repo, "stash", "list"))
        self.assertNotIn("stash", self.said)

    def test_no_answer_from_github_or_origin_keeps_the_whole_repo(self):
        for repo in ("silent", "lost"):
            self.assertIn(f"{repo}: not looked at, so all of it stays", self.said)
            self.assertNotIn(f"{repo}-one", self.said)
        self.assertEqual(self.reported.returncode, 1)

    def test_the_briefing_is_judged_by_technes_own_check(self):
        """fleet/test_briefing.py has the other cases, with a stand-in for techne's check."""
        said = self.said[self.said.index("briefing files: ") :].splitlines()
        self.assertEqual(said[0], "briefing files: 2 places with no end date, or past it:")
        self.assertEqual(said[2], "  review/: 1 file(s) with no owner and end date")
        self.assertIn("review/old/README.md: expired 2026-01-01", said[3])
        self.assertIn("needs-you.md: 1 lines to look at:", self.said)

    def test_the_report_writes_nothing(self):
        self.assertEqual(self.after, self.before)

    def test_no_survey_means_nothing_is_finished(self):
        broken = self.top / "state/techne"
        for name, text in {
            "missing": None,
            "crash": "raise SystemExit(3)",
            "silence": "",
            "no list": "print('{}')",
            "another form": "print('[{\"name\": \"repo\"}]')",
        }.items():
            with self.subTest(name):
                at = broken / name / "plugins/techne/skills/sisters/scripts"
                at.mkdir(parents=True)
                if text is not None:
                    (at / "hygiene.py").write_text(text)
                run = self.m.report(FLEET_TECHNE=str(broken / name))
                self.assertNotIn("finished:", run.stdout)
                self.assertEqual(run.returncode, 1, run)


def code():
    """finished.py of CODE, which --mutate breaks."""
    spec = importlib.util.spec_from_file_location("finished", f"{CODE}/finished.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Rules(unittest.TestCase):
    """What finished.py decides itself. techne's script does not run here."""

    @classmethod
    def setUpClass(cls):
        may_run()  # some start git

    def setUp(self):
        self.it = code()
        self.top = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-rules-")))
        self.addCleanup(shutil.rmtree, self.top)
        self.at = self.top / "wt"
        (self.at / "sub").mkdir(parents=True)
        for name in (".git", "a", "sub/b"):
            (self.at / name).write_text("x")
        self.now = time.time()
        self.touch(5 * 86400, self.at, *self.at.rglob("*"))
        (self.top / "repo").mkdir()
        self.git("init", "-q")
        self.git("commit", "-q", "--allow-empty", "-m", "first")

    def touch(self, ago: float, *paths: Path) -> None:
        for p in paths:
            os.utime(p, (self.now - ago,) * 2, follow_symlinks=False)

    def held(self) -> str:
        return self.it.held_by(self.at, lambda: self.now)

    def test_two_hours_without_a_write_of_a_file_or_a_folder(self):
        self.assertEqual(self.held(), "")
        for name in ("a", "sub/b", "sub", "."):
            with self.subTest(name):
                self.touch(7100, self.at / name)
                self.assertEqual(self.held(), "written to 118 min ago")
                self.touch(7300, self.at / name)
                self.assertEqual(self.held(), "")
        self.touch(-60, self.at / "a")
        self.assertIn("in the future", self.held())

    def test_a_file_written_while_the_survey_runs_is_not_in_the_future(self):
        self.touch(-90, self.at / "a")
        walk = self.it.last_write

        def walked(top: Path) -> float:
            self.now += 60
            return walk(top)

        with mock.patch.object(self.it, "last_write", walked):
            kept = self.answer(asks_for=60).kept
        self.assertIn("written to 0 min ago", kept[0].why)

    def test_a_link_counts_and_what_it_points_to_does_not(self):
        (self.top / "outside").write_text("written now")
        (self.at / "link").symlink_to(self.top / "outside")
        self.touch(5 * 86400, self.at / "link", self.at)
        self.assertEqual(self.held(), "")

    @unittest.skipIf(os.geteuid() == 0, "root reads every folder")
    def test_a_folder_it_cannot_read_stays(self):
        (self.at / "sub").chmod(0)
        self.addCleanup((self.at / "sub").chmod, 0o700)
        self.assertIn("cannot tell when", self.held())
        self.assertEqual([k.judged for k in self.answer().kept], [False])
        self.assertEqual([k.judged for k in self.answer(path="/nowhere").kept], [False])
        (self.at / "sub").chmod(0o700)
        self.touch(60, self.at / "a")  # just written: that is a verdict
        self.assertEqual([k.judged for k in self.answer().kept], [True])

    def test_a_path_with_no_worktree_stays(self):
        (self.at / ".git").unlink()
        self.assertIn("cannot tell when", self.held())
        (self.at / ".git").mkdir()  # a whole repo, not a worktree of one
        self.touch(5 * 86400, self.at / ".git", self.at)
        self.assertEqual(self.held(), "no worktree stands there")
        (self.at / ".git").rmdir()
        (self.at / ".git").symlink_to(self.at / "a")
        self.touch(5 * 86400, self.at / ".git", self.at)
        self.assertEqual(self.held(), "no worktree stands there")

    def answer(self, asks_for: float = 0, **change) -> object:
        item = {
            "kind": "worktree", "group": "remove", "auto": True, "name": "wt", "left": "",
            "path": str(self.at), "reason": "PR #1 merged", "pr_number": 0, "branch": "b", "sha": "c0",
        } | {k: v for k, v in change.items() if k != "repo"}  # fmt: skip
        repo = {"name": change.pop("repo", "repo"), "path": str(self.top / "repo"), "error": "", "items": [{k: v for k, v in item.items() if v != "-"}]}

        def ask() -> list[dict]:
            self.now += asks_for
            return [repo]

        with mock.patch.object(self.it, "ask", ask):
            return self.it.survey(lambda: self.now)

    def test_only_a_sound_answer_is_taken(self):
        said = self.answer()
        self.assertEqual([(f.branch, f.sha) for f in said.finished], [("b", "c0")])
        self.assertEqual(said.repos, ["repo"])
        self.assertEqual(self.answer(kind="local-branch", path="", branch="").finished[0].branch, "wt")
        for change in (
            {"path": ""}, {"path": "."}, {"path": "wt"}, {"path": None}, {"path": f"{self.at}\0"},
            {"path": f"{self.at}\ud800"}, {"name": ""}, {"name": None}, {"reason": None}, {"path": "-"},
            {"branch": None}, {"branch": "-"}, {"sha": None}, {"auto": "-"}, {"group": "-"}, {"kind": "local-branch", "name": ""}, {"repo": ""},
        ):  # fmt: skip
            with self.subTest(change), self.assertRaises(self.it.Unread):
                self.answer(**change)
        for change in ({"auto": 1}, {"auto": "false"}, {"group": "Remove"}, {"kind": "stash"}, {"kind": "prune"}, {"path": "/nowhere"}):
            with self.subTest(change):
                self.assertEqual(self.answer(**change).finished, [])

    def git(self, *args: str) -> str:
        """git in the repo of this test, and in no other that the caller's GIT_DIR names."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"HOME": str(self.top)}
        quiet = ("-c", "maintenance.auto=false")  # else it still writes while the folder is removed
        cmd = ["git", *quiet, "-c", "user.name=T", "-c", "user.email=t@example.org", "-C", str(self.top / "repo"), *args]
        return subprocess.run(cmd, check=True, capture_output=True, text=True, env=env).stdout

    def test_a_repo_that_git_names_for_a_hook_is_not_touched_or_asked(self):
        other = self.top / "other"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "init", "-q", str(other)], check=True, env=env)
        before = everything(other)
        with mock.patch.dict(os.environ, GIT_DIR=str(other / ".git")):
            self.git("commit", "-q", "--allow-empty", "-m", "second")
            self.git("worktree", "add", "-q", str(self.top / "a"))
            self.git("worktree", "lock", "--reason", "mine", str(self.top / "a"))
            self.assertEqual(self.it.locks(str(self.top / "repo")), {str(self.top / "a"): "mine"})
        self.assertEqual(everything(other), before)

    def test_one_locked_since_techne_looked_is_kept(self):
        at = self.top / "a"
        self.git("worktree", "add", "-q", str(at))
        self.git("worktree", "lock", "--reason", "mine", str(at))
        self.touch(5 * 86400, at, *at.rglob("*"))
        found = self.answer(path=str(at))
        self.assertEqual((found.finished, [(k.why, k.judged) for k in found.kept]), ([], [("PR #1 merged; the lock says: mine; locked since the survey began", True)]))

    def test_the_words_of_a_lock_are_shown(self):
        why = {}
        for name, reason in {"a": ["--reason", "kept: two\nlines"], "b": [], "c": None}.items():
            at = self.top / name
            self.git("worktree", "add", "-q", str(at))
            if reason is not None:
                self.git("worktree", "lock", *reason, str(at))
            [one] = self.answer(path=str(at), group="review", left="held", reason="locked").kept
            why[name] = one.why
        self.assertEqual(why, {"a": "locked; the lock says: kept: two\nlines", "b": "locked", "c": "locked"})
        (self.top / "b").rename(self.top / "away")
        [one] = self.answer(path=str(self.top / "b"), group="review", left="held", reason="locked").kept
        self.assertEqual(one.why, "locked; its folder is not there now")

    def test_no_answer_about_locks_keeps_each_worktree(self):
        why = "PR #1 merged; git does not say whether it is locked"
        for error in (OSError(), subprocess.TimeoutExpired("git", 60)):
            with self.subTest(error), mock.patch.object(self.it.subprocess, "run", side_effect=error):
                found = self.answer()
                self.assertEqual((found.finished, [(k.why, k.judged) for k in found.kept]), ([], [(why, False)]))
        shutil.rmtree(self.top / "repo/.git")
        self.assertEqual([k.why for k in self.answer().kept], [why])
        self.touch(60, self.at / "a")  # a verdict of its own is not lost
        (kept,) = self.answer().kept
        self.assertEqual((kept.judged, kept.why), (True, "PR #1 merged; written to 1 min ago; git does not say whether it is locked"))
        self.touch(5 * 86400, self.at / "a")
        self.assertEqual(len(self.answer(kind="local-branch", path="").finished), 1, "no worktree has it")

    def test_a_branch_on_github_is_counted_and_never_taken(self):
        said = self.answer(kind="remote-branch")
        self.assertEqual((said.finished, said.remote), ([], 1))

    def script(self, text: str) -> None:
        at = self.top / "plugins/techne/skills/sisters/scripts/hygiene.py"
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(f"import sys, time\n{text}\n")

    def test_a_survey_that_failed_is_no_answer(self):
        with mock.patch.dict(os.environ, FLEET_TECHNE=str(self.top)):
            for end in (0, 1):  # 1: one of the repos could not be read
                self.script(f"print('[{{}}]' if sys.flags.isolated else '[]'); sys.exit({end})")
                self.assertEqual(self.it.ask(), [{}])
            for text in ("print('[{}]'); sys.exit(2)", "print('[{}]'); sys.exit(3)", "print('[]')"):
                self.script(text)
                with self.subTest(text), self.assertRaises(self.it.Unread):
                    self.it.ask()

    def test_a_survey_that_hangs_is_no_answer(self):
        self.script("print('[{}]', flush=True); time.sleep(60)")
        with (
            mock.patch.dict(os.environ, FLEET_TECHNE=str(self.top)),
            mock.patch.object(self.it, "SURVEY_TIMEOUT", 1),
            self.assertRaises(self.it.Unread),
        ):
            self.it.ask()

    def test_the_installed_plugin_is_asked(self):
        listed = self.top / ".claude/plugins/installed_plugins.json"
        listed.parent.mkdir(parents=True)
        with mock.patch.dict(os.environ, HOME=str(self.top), FLEET_TECHNE=""):
            listed.write_text(json.dumps({"plugins": {"techne@techne": [{"installPath": "/its/place"}]}}))
            self.assertEqual(str(self.it.script()), "/its/place/skills/sisters/scripts/hygiene.py")
            for text in ("", "[]", '{"plugins": {}}', '{"plugins": {"techne@techne": []}}', '{"plugins": {"techne@techne": [{}]}}'):
                listed.write_text(text)
                with self.subTest(text), self.assertRaises(self.it.Unread):
                    self.it.script()
            listed.unlink()
            with self.assertRaises(self.it.Unread):
                self.it.script()


class GoesOn(unittest.TestCase):
    """What two saved reports say when someone goes on with finished work between them."""

    def test_each_way_to_go_on_is_named(self):
        top = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-finished-")))
        self.addCleanup(shutil.rmtree, top)
        m = Machine(top)
        self.addCleanup(m.close)
        trees, now = m.repo / ".claude/worktrees", time.time()
        for name in ("edited", "moved", "carried-off", "main-checkout", "branch-again", "removed"):
            m.branch(name)
        m.git(m.repo, "worktree", "remove", str(trees / "branch-again"))
        m.age()
        first = m.report(CODE, "--save", FLEET_NOW=str(now - 86400)).stdout
        self.assertEqual(len(section(first, " finished")), 6, first)

        (trees / "edited/kept.txt").write_text("more\n")
        m.git(m.repo, "worktree", "move", str(trees / "moved"), str(trees / "elsewhere"))
        m.commit(trees / "elsewhere", "more.txt")
        (trees / "carried-off").rename(top / "else")
        m.git(m.repo, "worktree", "add", "-q", str(trees / "branch-again"), "branch-again")
        m.commit(trees / "branch-again", "more.txt")
        for name in ("main-checkout", "removed"):
            m.git(m.repo, "worktree", "remove", str(trees / name))
        m.git(m.repo, "branch", "-D", "removed")
        m.git(m.repo, "checkout", "-q", "main-checkout")
        m.commit(m.repo, "more.txt")
        said = m.report(CODE, "--save", FLEET_NOW=str(now)).stdout
        at = "worktree .claude/worktrees/"
        self.assertEqual(
            set(section(said, "kept by a later one")),
            {f"{at}edited", f"{at}moved", f"{at}carried-off", f"{at}main-checkout", "local-branch branch-again"},
            said,
        )
        self.assertIn("1 earlier reports since", said)
        self.assertIn("0 of them whole", said)  # two repos of this machine cannot be read


F, H = "finished.py", "plugins/techne/skills/sisters/scripts/hygiene.py"
MERGED_ONLY = ('auto=group == "remove" and merged, pr_number', 'auto=group == "remove", pr_number')
MERGED_ONLY_BRANCH = ('left=left, auto=group == "remove" and merged,', 'left=left, auto=group == "remove",')
HAND_MADE = ("if look and not blockers:  # the slow question", "if False:  # the slow question")
EACH_FILE = ('blockers = [f"a change that git status does not show: {unlike}"] if unlike else []', "blockers = []")
NO_MATTER = ('IN_PROGRESS_HOLD if midway else ""', '""')
# (guard, file, replacements, the planted things that are then called finished). A thing that two
# or three guards keep needs them all broken, so those stand together; a third word names the other
# file, when one is there. A name alone is a worktree's.
MUTANTS: list[tuple[str, str, list[tuple[str, ...]], tuple[str, ...]]] = [
    ("a file written just now", F, [('if ago < QUIET else ""', 'if False else ""')], ("written-just-now",)),
    ("a link", H, [("if os.path.realpath(wpath) != os.path.abspath(wpath):", "if False:")], ("only-a-link",)),
    ("a folder that is gone", H, [("elif users:", "elif False:")], ("local-branch moved-away",)),
    ("what a filter hides", H, [("behind = filtered(wpath)", 'behind = ""')], ("hidden-by-a-filter",)),
    ("merged only", F, [('item["auto"] is True', "True")], ("just-begun",)),
    ("changes git sees", H, [('f"{len(changes)}{UNCOMMITTED}" if changes else ""', '""'), EACH_FILE], ("uncommitted-edit", "staged-edit", "untracked-file")),
    ("an ignored file", H, [("""{', '.join(kept[:3])}" if kept else "",""", """" if False else "","""), HAND_MADE], ("ignored-file",)),
    ("a source in a build folder", H, [HAND_MADE], ("source-in-a-build-folder",)),
    ("work in a submodule", H, [("if look and not blockers and has_submodule(wpath):", "if False:"), ("inside = hidden_git(wpath, ignored)", 'inside = ""')], ("work-in-a-submodule",)),
    ("a merge under way", H, [NO_MATTER], ("merge-under-way",)),
    ("locked", H, [('(["locked"] if "locked" in wt else [])', "[]"), ("and one.path in said:", "and False:", F)], ("locked",)),
    ("a live process", H, [("BUSY_LIVE if busy and", "BUSY_LIVE if False and")], ("live-agent",)),
    ("commits after the merge", H, [("if tip != head and not (has", "if False and not (has")], ("added-after-the-merge", "local-branch added-after-the-merge-branch")),
    ("merged elsewhere", H, [('if state == "MERGED" and pr.get("baseRefName") != default:', "if False:")], ("merged-into-another-branch",)),
    ("closed, not merged", H, [('return "review", f"PR #{num} closed', 'return "remove", f"PR #{num} closed'), MERGED_ONLY], ("closed-unmerged",)),
    ("not pushed", H, [('return "review", f"no PR; {ahead}', 'return "remove", f"no PR; {ahead}'), MERGED_ONLY, MERGED_ONLY_BRANCH], ("not-pushed", "local-branch not-pushed-branch")),
    ("a rebase under way", H, [('group, reason = "review", "detached with', 'group, reason = "remove", "detached with'), MERGED_ONLY, NO_MATTER], ("rebase-under-way",)),
    ("origin does not answer", H, [('raise RuntimeError(f"git ls-remote in {path}: {asked.stderr.strip()}")', "pass")], ("lost-one",)),
]  # fmt: skip
# (what is broken in finished.py, old, new): a test of Rules must then fail.
BROKEN = [
    ("the two hours", "QUIET = 2 * 60 * 60", "QUIET = 3 * 60"),
    ("a folder it cannot read", 'return f"cannot tell when', 'return "" and f"cannot tell when'),
    ("a folder inside it cannot read", ", onerror=stop", ""),
    ("a write that only a folder shows", "for name in (*subs, *files):", "for name in files:"),
    ("a link's own time", "os.lstat(os.path.join(folder, name))", "os.stat(os.path.join(folder, name))"),
    ("the top's own time", "newest = top.lstat().st_mtime", "newest = 0.0"),
    ("a time in the future", "if ago < 0:", "if False:"),
    ("a path with no worktree", 'if not stat.S_ISREG((top / ".git").lstat().st_mode):', "if False:"),
    ("an answer that is not true", 'item["auto"] is True', 'item["auto"]'),
    ("an item that names nothing", "if one.kind in TAKEN and not sound(one):", "if False:"),
    ("a folder not read is no verdict", " and not held.startswith(UNKNOWN)", ""),
    ("no answer about locks is no verdict", "judged = bool(held) and", "judged ="),
    ("a verdict", "judged = bool(held) and not held.startswith(UNKNOWN)", "judged = False"),
    ("a branch that is no text", "isinstance(one.branch, str) and", "True and"),
    ("a tip that is no text", " and isinstance(one.sha, str)", ""),
    ("the branch of a worktree", 'if item["kind"] == "local-branch" else item["branch"]', 'if item["branch"] is not None else None'),
    ("a branch's own name", 'item["name"] if item["kind"] == "local-branch" else item["branch"]', 'item["branch"]'),
    ("the repos it looked at", '            repos.append(repo["name"])\n', ""),
    ("an empty name", "isinstance(x, str) and x for x", "isinstance(x, str) for x"),
    ("a path from nowhere", "os.path.isabs(one.path)", "True"),
    ("a path that is no text", "AttributeError, ValueError) as exc", "AttributeError) as exc"),
    ("a survey that failed", "if out.returncode not in (0, 1):", "if False:"),
    ("exit code 2", "if out.returncode not in (0, 1):", "if out.returncode not in (0, 1, 2):"),
    ("a survey of no repo", "if not isinstance(repos, list) or not repos:", "if not isinstance(repos, list):"),
    ("the caller's Python settings", 'sys.executable, "-I", str(asked)', "sys.executable, str(asked)"),
    ("a .git that is a link", '(top / ".git").lstat()', '(top / ".git").stat()'),
    ("a repo with no name", "for x in (one.repo, one.kind,", "for x in (one.kind,"),
    ("no list of plugins", "except (OSError, ValueError, LookupError, TypeError) as exc:\n        raise Unread(f\"{listed}", "except ValueError as exc:\n        raise Unread(f\"{listed}"),
    ("the clock of the survey's start", "    done, kept, unread,", "    start = clock()\n    clock = lambda: start\n    done, kept, unread,"),
    ("the clock of the walk's start", "        wrote = last_write(top)", "        start = clock()\n        clock = lambda: start\n        wrote = last_write(top)"),
    ("a record taken for a branch", 'TAKEN = ("worktree", "local-branch")', 'TAKEN = ("worktree", "local-branch", "prune")'),
    ("a survey that hangs", "except (OSError, subprocess.TimeoutExpired) as exc:", "except OSError as exc:"),
    ("branches on GitHub", "remote += 1", "pass"),
    ("the words of a lock", "one = with_lock(one, said or {})", "pass"),
    ("locked since techne looked", "and one.path in said:", "and False:"),
    ("git silent about locks", "and said is None:", "and False:"),
    ("git failing about locks", "    if out.returncode:\n        return None", "    if False:\n        return None"),
    ("the caller's GIT_DIR", 'if not k.startswith("GIT_")', "if k"),
    ("a folder that is gone and locked", 'gone = "" if', 'gone = "" if True or'),
    ("no answer about locks", "except (OSError, subprocess.TimeoutExpired):\n        return None", "except ZeroDivisionError:\n        return None"),
    ("a lock's words over two lines", '"--porcelain", "-z"]', '"--porcelain"]'),
]


if os.geteuid() == 0:  # root reads every folder, so no test can see this one
    BROKEN = [b for b in BROKEN if b[0] != "a folder inside it cannot read"]


def broken_rules(top: Path) -> int:
    """How many of BROKEN no test of Rules sees; the unbroken file must pass them first."""
    text, bad = (FLEET / F).read_text(), 0
    for i, (what, old, new) in enumerate([("nothing", "", ""), *BROKEN]):
        if old and text.count(old) != 1:
            sys.exit(f"{what}: {text.count(old)} times in {F}: {old}")
        at = top / f"rules-{i}"
        at.mkdir()
        (at / F).write_text(text.replace(old, new) if old else text)
        run = subprocess.run(
            [sys.executable, "-I", __file__, "Rules"],
            env=os.environ | {"TIDY_CODE": str(at)}, capture_output=True, text=True, timeout=120,
        )  # fmt: skip
        if not old and run.returncode:
            sys.exit(f"the unbroken file fails its own tests:\n{run.stderr[-1500:]}")
        if old:
            print(f"{'caught  ' if run.returncode else 'SURVIVED'}  {what}", flush=True)
            bad += not run.returncode
    return bad


def mutate() -> int:
    """Break each guard in a copy, on one planted machine: what it kept must then be offered."""
    top = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-finished-")))
    m, bad = None, 0
    try:
        m = plant(top)
        for i, (guard, file, changes, freed) in enumerate(MUTANTS):
            code, techne = top / f"state/{i}/fleet", top / f"state/{i}/techne"
            shutil.copytree(FLEET, code, ignore=shutil.ignore_patterns("__pycache__", "guard"))
            shutil.copytree(f"{TECHNE}/plugins/techne", techne / "plugins/techne")
            for old, new, *other in changes:
                name = other[0] if other else file
                at = (code if name == F else techne) / name
                text = at.read_text()
                if text.count(old) != 1:
                    sys.exit(f"{guard}: {text.count(old)} times in {name}: {old}")
                at.write_text(text.replace(old, new))
            run = m.report(str(code), FLEET_TECHNE=str(techne))
            offered = set(section(run.stdout, " finished"))
            missing = {f if " " in f else f"worktree .claude/worktrees/{f}" for f in freed} - offered
            print(f"{'SURVIVED' if missing else 'caught  '}  {guard}", *sorted(missing), flush=True)
            if missing:
                bad += 1
                print(*(ln for ln in run.stdout.splitlines() if any(f.split()[-1] in ln for f in missing)), run.stderr[-600:], sep="\n")
        bad += broken_rules(top)
    finally:
        if m:
            m.close()
        shutil.rmtree(top)
    print(f"{len(MUTANTS) + len(BROKEN) - bad} of {len(MUTANTS) + len(BROKEN)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    may_run()
    if "--may-run" in sys.argv:
        sys.exit(0)
    if not (Path(TECHNE) / "plugins/techne/skills/sisters/scripts/hygiene.py").is_file():
        sys.exit("FLEET_TECHNE must name a techne checkout; scripts/ci-gate-finished.sh gets one")
    sys.exit(mutate()) if "--mutate" in sys.argv else unittest.main()
