"""Tests for stages.py and its part of `fleet tidy report`, with a small repo and a fake gh.

    python3 -I fleet/test_stages.py            the cases
    python3 -I fleet/test_stages.py --mutate   each rule broken in a copy: a case must then fail
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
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
import stages  # noqa: E402
import tidy  # noqa: E402


def everything(top: Path) -> dict[str, tuple]:
    return {
        str(p): (p.lstat().st_mtime_ns, p.lstat().st_mode, p.read_bytes() if p.is_file() else b"")
        for p in sorted(top.rglob("*"))
    }


class Stages(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.top = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-stages-")))
        self.addCleanup(shutil.rmtree, self.top)
        self.repo, self.c = self.top / "repo", self.top / "c"
        self.c.mkdir()
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.main = self.commit({"a.txt": "one\n", "src-tauri/Cargo.toml": "[x]\n"})
        self.git("update-ref", "refs/remotes/origin/main", self.main)
        self.pulls = [
            {"number": 7, "state": "MERGED", "headRefName": "fix/done", "headRefOid": self.main},
            {"number": 8, "state": "OPEN", "headRefName": "fix/open", "headRefOid": self.main},
            {"number": 9, "state": "CLOSED", "headRefName": "fix/closed", "headRefOid": self.main},
        ]
        self.later = 86400.0  # a change time cannot be set back, so the clock goes ahead
        env = mock.patch.dict(os.environ, KLEPSYDRA_STAGE_ROOT=str(self.c))
        env.start()
        self.addCleanup(env.stop)
        for name, value in (("REPO", self.repo), ("GH", str(self.top / "gh"))):
            patch = mock.patch.object(stages, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def git(self, *args: str) -> str:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"HOME": str(self.top)}
        quiet = ("-c", "maintenance.auto=false")  # else it still writes while the folder is removed
        cmd = ["git", *quiet, "-c", "user.name=T", "-c", "user.email=t@example.org", "-C", str(self.repo), *args]
        return subprocess.run(cmd, check=True, capture_output=True, text=True, env=env).stdout.strip()

    def commit(self, files: dict[str, str]) -> str:
        for name, text in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "more")
        return self.git("rev-parse", "HEAD")

    def stage(self, name: str = "x", branch: str | None = None, **files: str) -> Path:
        at = self.c / f"klepsydra-build-{name}"
        for path, text in ({"a.txt": "one\n", "src-tauri/Cargo.toml": "[x]\n"} | files).items():
            (at / path).parent.mkdir(parents=True, exist_ok=True)
            (at / path).write_text(text)
        if branch is not None:
            (at / ".klepsydra-stage").write_text(branch)
        return at

    def ask(self, gh: str | None = None) -> list[stages.Stage]:
        said = gh or f"#!/bin/sh\ncat <<'END'\n{json.dumps(self.pulls)}\nEND\n"
        (self.top / "gh").write_text(said)
        (self.top / "gh").chmod(0o755)
        return stages.survey(lambda: time.time() + self.later)

    def why(self) -> tuple[bool, str]:
        (one,) = self.ask()
        return one.stays, one.why

    def test_one_with_merged_files_only_can_go(self):
        self.stage()
        self.assertEqual(self.why(), (False, "all its source files are merged"))

    def test_what_a_build_makes_again_does_not_count(self):
        made = ("src-tauri/target/release/x.exe", "src-tauri/gen/schemas/s.json", "fleet/tests/shards/a.sh", "package-lock.json",
                "node_modules/m/i.js", "fleet/__pycache__/x.pyc", ".venv/bin/python", ".ruff_cache/1", ".pytest_cache/2")  # fmt: skip
        self.stage(**dict.fromkeys(made, "made"))
        self.assertEqual(self.why(), (False, "all its source files are merged"))
        shutil.rmtree(self.c / "klepsydra-build-x")
        self.stage(**{"docs/target/note.md": "mine", "docs/gen": "mine", "docs/package-lock.json": "mine"})
        self.assertIn("3 file(s) in no merged work this clone has: docs/gen, docs/package-lock.json, docs/target/note.md", self.why()[1])
        shutil.rmtree(self.c / "klepsydra-build-x")
        self.stage(**{"src-tauri/gen/android/Main.kt": "mine", ".venv": "a file"})
        self.assertIn("2 file(s) in no merged work this clone has: .venv, src-tauri/gen/android/Main.kt", self.why()[1])

    def test_a_file_of_its_own_keeps_it(self):
        self.stage(**{"src/new.js": "mine\n", "a.txt": "changed\n"})
        self.assertEqual(self.why(), (True, "2 file(s) in no merged work this clone has: a.txt, src/new.js"))

    def test_only_a_commit_is_not_merged_yet(self):
        self.commit({"b.txt": "on a branch\n"})
        self.stage(**{"b.txt": "on a branch\n"})
        self.assertTrue(self.why()[0])

    def test_a_merged_pull_request_counts_when_main_has_other_commits(self):
        head = self.commit({"b.txt": "squashed later\n"})
        self.stage(**{"b.txt": "squashed later\n"})
        self.pulls[2]["headRefOid"] = head  # closed: not merged
        self.assertTrue(self.why()[0])
        self.pulls[0]["headRefOid"] = head
        self.assertFalse(self.why()[0])

    def test_a_merged_head_that_this_clone_has_not_stops_nothing(self):
        self.pulls[0]["headRefOid"] = "1" * 40
        self.stage()
        self.assertFalse(self.why()[0])

    def test_a_head_that_only_the_commit_graph_still_has_stops_nothing(self):
        head = self.commit({"b.txt": "x\n"})
        self.git("commit-graph", "write", "--reachable")
        for name in (head, self.git("rev-parse", "HEAD^{tree}")):
            (self.repo / ".git/objects" / name[:2] / name[2:]).unlink()
        self.git("update-ref", "refs/heads/main", self.main)
        self.pulls[0]["headRefOid"] = head
        self.stage()
        self.assertFalse(self.why()[0])

    def test_the_branch_it_was_copied_from(self):
        for branch, want in (
            ("fix/done\n", (False, "all its source files are merged, with fix/done")),
            ("main\n", (False, "all its source files are merged")),
            ("", (False, "all its source files are merged")),
            ("fix/open\n", (True, "#8 of fix/open is open")),
            ("fix/closed\n", (True, "fix/closed has no merged pull request")),
            ("fix/new\n", (True, "fix/new has no merged pull request")),
        ):
            with self.subTest(branch):
                self.stage(branch=branch)
                self.assertEqual(self.why(), want)
        self.pulls.append(self.pulls[1] | {"headRefName": "fix/done"})  # used again
        self.stage(branch="fix/done")
        self.assertEqual(self.why(), (True, "#8 of fix/done is open"))

    def test_one_just_built_stays_though_its_files_are_old(self):
        at = self.stage()
        for p in (*at.rglob("*"), at):
            os.utime(p, (1e9, 1e9))  # as rsync does
        self.later = 600
        self.assertEqual(self.why(), (True, "changed 10 min ago"))
        self.later = -600
        self.assertEqual(self.why(), (True, "a file in it is dated in the future"))

    def test_a_build_started_by_hand_is_seen(self):
        at = self.stage(**{"src-tauri/target/release/deps/x.o": "0"})
        soon = time.time() + self.later - 600  # only this file is new: cargo writes far below target
        os.utime(at / "src-tauri/target/release/deps/x.o", (soon, soon))
        self.assertRegex(self.why()[1], r"^changed (9|10) min ago$")

    def test_the_folders_of_every_build_stay(self):
        self.stage("deploy")
        (self.c / "klepsydra-build-deploy").rename(self.c / "klepsydra-build")
        self.stage("deploy")
        self.stage("deploys")
        (self.c / "klepsydra-builder").mkdir()  # not one of them
        (self.c / "klepsydra-build-notes.txt").touch()
        self.assertEqual([s.stays for s in self.ask()], [True, True, False])

    def test_a_checkout_and_a_link_stay(self):
        (self.stage("clone") / ".git").mkdir()
        self.git("worktree", "add", "-q", "--detach", str(self.c / "klepsydra-build-tree"))
        (self.stage("stale") / ".git").write_text("gitdir: /nowhere\n")  # an older build brought it
        (self.c / "klepsydra-build-link").symlink_to(self.c / "klepsydra-build-stale")
        self.git("clone", "-q", str(self.repo), str(self.top / "other"))
        for repo, name in ((self.top / "other", "others"), (self.repo, "moved")):
            self.git("-C", str(repo), "worktree", "add", "-q", "--detach", str(self.c / f"klepsydra-build-{name}"))
        (self.c / "klepsydra-build-moved").rename(self.c / "klepsydra-build-moved2")  # git lists the old place
        checkout = "a git checkout stands there"
        self.assertEqual(
            {s.name[16:]: s.why for s in self.ask()},
            {"clone": checkout, "link": "a link", "moved2": checkout, "others": checkout,
             "stale": "all its source files are merged", "tree": checkout},
        )  # fmt: skip
        with mock.patch.object(stages, "BUILD", self.top / "none.sh"):  # nobody to ask
            self.assertEqual([s.name[16:] for s in self.ask() if not s.stays], [])
        for text in ("", "git_is_live() { return 1; }\nif\n"):  # without the rule, or cut off after it
            (self.top / "half.sh").write_text(text)
            with self.subTest(text), mock.patch.object(stages, "BUILD", self.top / "half.sh"):
                self.assertEqual([s.name[16:] for s in self.ask() if not s.stays], [])

    def test_a_git_file_below_the_top_counts(self):
        self.stage(**{"sub/.git": "gitdir: /nowhere\n"})
        self.assertEqual(self.why(), (True, "1 file(s) in no merged work this clone has: sub/.git"))

    def test_the_repo_that_is_built_is_asked_about_its_worktrees(self):
        at = self.c / "klepsydra-build-edited"
        self.git("worktree", "add", "-q", "--detach", str(at))
        (at / ".git").write_text("gitdir: /nowhere\n")  # git still lists it: only this repo can say so
        self.assertEqual(self.why(), (True, "a git checkout stands there"))

    def test_one_failed_look_at_the_drive_keeps_it(self):
        merged, look = stages.read(self.stage()), os.lstat  # each later look works: only its files are read
        for name in (".git", "target"):

            def lstat(path, name=name, **more):
                if os.path.basename(path) == name:
                    raise OSError(5, "no", str(path))
                return look(path, **more)

            with self.subTest(name), mock.patch.object(stages, "read", return_value=merged):
                self.assertFalse(self.why()[0])
                with mock.patch.object(os, "lstat", lstat):
                    self.assertTrue(self.why()[0])

    def test_a_folder_that_was_taken_for_a_file_keeps_it(self):
        self.stage(**{"src/new.js": "mine"})
        real = os.walk

        def walk(top, **more):
            for folder, subs, files in real(top, **more):
                files += [s for s in subs if s == "src"]  # what os.walk does when it cannot see the kind
                subs[:] = [s for s in subs if s != "src"]
                yield folder, subs, files

        with mock.patch.object(os, "walk", walk):
            self.assertRegex(self.why()[1], "^it cannot be read: .*/src was not looked into$")

    def test_a_large_file_is_read_in_parts(self):
        self.stage()
        with mock.patch.object(stages, "CHUNK", 3):
            self.assertFalse(self.why()[0])

    def test_a_link_in_it_is_what_it_points_to_as_text(self):
        at = self.stage()
        (at / "to").symlink_to(self.repo)  # a folder with files of its own, never walked
        self.assertEqual(self.why()[1], "1 file(s) in no merged work this clone has: to")
        (self.repo / "to").symlink_to(self.repo)
        self.git("add", "to")
        self.git("commit", "-q", "-m", "link")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertFalse(self.why()[0])

    def test_one_that_cannot_be_read_stays_and_hides_no_other(self):
        at = self.stage("a")
        self.stage("b")
        os.mkfifo(at / "pipe")
        self.assertEqual([(s.stays, s.judged, s.why.partition(":")[0]) for s in self.ask()][0], (True, False, "it cannot be read"))
        self.assertTrue(self.ask()[1].judged)
        (at / ".git").mkdir()  # a verdict all the same
        self.assertEqual((self.ask()[0].judged, self.ask()[0].why.partition(";")[0]), (True, "a git checkout stands there"))
        (at / ".git").rmdir()
        (at / "pipe").unlink()
        (at / ".klepsydra-stage").write_bytes(b"\xff")
        self.assertEqual([s.stays for s in self.ask()], [True, False])
        (at / ".klepsydra-stage").unlink()
        os.mkfifo(at / ".klepsydra-stage")  # never opened: it would wait for a writer
        over = threading.Event()
        self.addCleanup(over.set)

        def let_go() -> None:  # a reader that waits there gets an empty file, so a broken copy fails and ends
            while not over.wait(0.05):
                with contextlib.suppress(OSError):  # nobody reads
                    os.close(os.open(at / ".klepsydra-stage", os.O_WRONLY | os.O_NONBLOCK))

        threading.Thread(target=let_go, daemon=True).start()
        self.assertEqual([s.stays for s in self.ask()], [True, False])
        over.set()
        (at / ".klepsydra-stage").unlink()
        look = os.lstat

        def lstat(path, **more):
            if str(path).endswith("klepsydra-build-a"):
                raise PermissionError(13, "no", path)
            return look(path, **more)

        with mock.patch.object(os, "lstat", lstat):  # as Windows does with one it is deleting
            self.assertEqual([s.stays for s in self.ask()], [True, False])
        real = os.scandir

        def scandir(path):
            if str(path).endswith("a/src-tauri"):
                raise PermissionError(13, "no", path)
            return real(path)

        with mock.patch.object(os, "scandir", scandir):
            self.assertEqual([s.stays for s in self.ask()], [True, False])

    def test_an_empty_one_is_not_called_merged(self):
        (self.c / "klepsydra-build-empty").mkdir()
        self.assertEqual(self.why(), (True, "it holds no source file"))

    def test_no_answer_means_no_folder_can_go(self):
        self.stage()
        for gh in ("#!/bin/sh\necho no login >&2; exit 4\n", "#!/bin/sh\necho '{}x'\n", "#!/bin/sh\necho '[{\"number\": 1}]'\n",
                   "#!/bin/sh\necho '" + json.dumps([self.pulls[0] | {"number": None}]) + "'\n"):  # fmt: skip
            with self.subTest(gh), self.assertRaises(stages.Unread):
                self.ask(gh)
        with mock.patch.object(stages, "LIMIT", 0.2), self.assertRaises(stages.Unread):
            self.ask("#!/bin/sh\nexec sleep 60\n")
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        with self.assertRaises(stages.Unread):
            self.ask()

    def test_a_repo_that_git_names_for_a_hook_is_not_asked(self):
        self.stage()
        with mock.patch.dict(os.environ, GIT_DIR=str(self.top / "nothing")):
            self.assertFalse(self.why()[0])

    def said(self, gh: str | None = None) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), ThreadPoolExecutor(1) as pool:
            code = tidy.stages_report(pool.submit(self.ask, gh))
        return code, out.getvalue()

    def test_the_report(self):
        self.assertEqual(self.said("#!/bin/sh\nexit 9\n"), (0, f"Windows build folders: none in {self.c}\n"))
        wsl, plain = "6.18-microsoft-standard-WSL2", "7.0.0-generic"  # named here, as CI has no WSL kernel
        for kernel, at, want in (
            (wsl, "/nowhere", (0, "Windows build folders: none in /nowhere, which is not there\n")),
            (wsl, "/nowhere/me", (1, "Windows build folders: not looked at, so all stay: /nowhere/me is not there; C: is not mounted\n")),
            (plain, "/nowhere/me", (0, "Windows build folders: none in /nowhere/me, which is not there\n")),  # no Windows side
        ):
            system = mock.patch.object(os, "uname", return_value=mock.Mock(release=kernel))
            with self.subTest(kernel, at=at), system, mock.patch.dict(os.environ, KLEPSYDRA_STAGE_ROOT=at):
                self.assertEqual(self.said(), want)
        self.stage("a\x1b[2J", **{"new": "mine"})
        self.stage("b", **{"src-tauri/target/x": ""})
        os.truncate(self.c / "klepsydra-build-b/src-tauri/target/x", 280_000_000)
        self.stage("c", **{"a.txt": "one\n" * 1_000_000})
        code, said = self.said()
        self.assertEqual(
            (code, said.splitlines()),
            (0, [
                "Windows build folders: 3 with 0.3 GB, of it 0.3 GB compiled output:",
                "  klepsydra-build-b (0.3 GB): can go: all its source files are merged",
                "  klepsydra-build-a\\x1b[2J (0 MB): stays: 1 file(s) in no merged work this clone has: new",
                "  klepsydra-build-c (4 MB): stays: 1 file(s) in no merged work this clone has: a.txt",
            ]),
        )  # fmt: skip
        unread = "klepsydra-build-b (0 MB and more): stays: its compiled output could not be measured\n"
        with mock.patch.object(stages, "SIZE_LIMIT", 0):
            self.assertIn(unread, self.said()[1])
            self.assertEqual([s.judged for s in self.ask()], [True, False, True])
        (self.top / "bin").mkdir()
        (self.top / "bin/du").write_text("#!/bin/sh\necho 5 5; exit 1\n")  # a folder it may not read
        (self.top / "bin/du").chmod(0o755)
        with mock.patch.dict(os.environ, PATH=f"{self.top}/bin:{os.environ['PATH']}"):
            self.assertIn(unread, self.said()[1])
            (self.top / "bin/du").write_text(f"#!/bin/sh\necho 5 {int(time.time() + self.later - 600)}; exit 1\n")  # a build runs
            one = self.ask()[1]
            self.assertTrue(one.judged)
            self.assertRegex(one.why, "^changed (9|10) min ago; its compiled output could not be measured$")
        with mock.patch.object(stages, "pulls", side_effect=OSError("n\x1bo")):
            self.assertEqual(self.said(), (1, "Windows build folders: not looked at, so all stay: n\\x1bo\n"))
        with mock.patch.dict(os.environ, USER="me"):
            os.environ.pop("KLEPSYDRA_STAGE_ROOT")
            self.assertEqual(stages.root(), Path("/mnt/c/Users/me"))
        code, said = self.said("#!/bin/sh\necho no login >&2; exit 4\n")
        self.assertEqual((code, said), (1, "Windows build folders: not looked at, so all stay: GitHub did not list the pull requests: no login\n"))

    def test_it_writes_nothing(self):
        self.stage(branch="fix/done", **{"src-tauri/target/x": "0", "new": "mine"})
        self.ask()  # the fake gh is written here
        before = everything(self.c), everything(self.repo)
        self.ask()
        self.assertEqual((everything(self.c), everything(self.repo)), before)

    def test_each_mutants_text_is_in_its_file_once(self):
        for what, old, _, *file in BROKEN:
            with self.subTest(what):
                self.assertEqual((HERE / (file or ["stages.py"])[0]).read_text().count(old), 1)


# (what is broken in stages.py, old, new): a case must then fail.
BROKEN = [
    ("a file in no merged work", "if one not in known)", "if False)"),
    ("a closed pull request", 'if p["state"] == "MERGED"]\n    # The', "]\n    # The"),
    ("the merged heads", "[main, *heads]", "[main]"),
    ("only main", "[main, *heads]", '["--all", *heads]'),
    ("a head that is not here", '"--ignore-missing", ', ""),
    ("a main that is not here", '    run([*git, "rev-parse"', '    ([*git, "rev-parse"'),
    ("the commit graph", "core.commitGraph=false", "core.commitGraph=true"),
    ("an open pull request", 'if p["state"] == "OPEN"]', "if False]"),
    ("a branch with none merged", 'not any(p["state"] == "MERGED" for p in own)', "False"),
    ("a build of main", 'elif branch not in ("", "main")', 'elif branch not in ("",)'),
    ("the time of the change itself", "told.st_mtime, told.st_ctime", "told.st_mtime"),
    ("a future date", "if ago < 0:", "if False:"),
    ("one just built", "elif ago < QUIET:", "elif False:"),
    ("the folders of every build", "if top.name in REUSED:", "if False:"),
    ("another folder", '(-|$)")', '")'),
    ("a checkout", "if is_checkout(top):", "if False:"),
    ("one failed look", "    except FileNotFoundError:\n        return 0", "    except OSError:\n        return 0"),
    ("C: not mounted", 'if "microsoft" in os.uname().release.lower() and not at.parent.is_dir():', "if False:"),
    ("a machine with no Windows side", 'if "microsoft" in os.uname().release.lower() and', "if"),
    ("a user with no folder on C:", " and not at.parent.is_dir():", ":"),
    ("a build script without the rule", "[[ $? == 1 ]] && echo no;", "echo no;"),
    ("the worktrees of this repo", "str(top), str(REPO)]", "str(top)]"),
    ("a folder taken for a file", "if is_folder and name in files:", "if False:"),
    ("a file larger than one read", "while data := f.read(CHUNK):", "if data := f.read(CHUNK):"),
    ("every .git is a checkout", ') != b"no\\n"', ") != b''"),
    ("a build script that is cut off", '. "$1" || exit; ', '. "$1"; '),
    ("a build script that says nothing", 'raise Unread(f"{what}: {said[0]}")', 'return b"no\\n"'),
    ("one that nobody can judge", "except (Unread, OSError, UnicodeError)", "except (OSError, UnicodeError)"),
    ("a link to a folder", "if stat.S_ISLNK(mode):", "if False:"),
    ("a file of that name", "if not stat.S_ISDIR(mode):", "if False:"),
    ("a build started by hand", "max(newest, built)", "newest"),
    ("a folder with no verdict", "size, made, bool(why))", "size, made, True)"),
    ("a doubt is no yes", "if not why and not doubt:", "if not why:"),
    ("output not measured", "if made is None:", "if False:"),
    ("a file named like a made folder", "(is_folder and name in MADE)", "(name in MADE)"),
    ("a record that is no file", "except FileNotFoundError:\n        return \"\"", "except OSError:\n        return \"\""),
    ("a record that is a pipe", "if not stat.S_ISREG(os.lstat(at).st_mode):", "if False:"),
    ("a pull request with no number", 'if not all(isinstance(p["number"], int) for p in found):', "if False:"),
    ("a link in it", "if stat.S_ISLNK(told.st_mode):", "if False:"),
    ("a pipe", "        raise OSError(f\"{path} is no file\")", '        data = b"one\\n"'),
    ("a folder that cannot be read", "onerror=stop", "onerror=None"),
    ("a record that cannot be read", "(Unread, OSError, UnicodeError)", "(Unread, OSError)"),
    ("an empty one", "if not ids:", "if False:"),
    ("a made name elsewhere", "if at in MADE_AT or", "if name in {os.path.basename(m) for m in MADE_AT} or"),
    ("a git that fails", "    if out.returncode:\n        said", "    if False:\n        said"),
    ("a GitHub that hangs", "except (OSError, subprocess.TimeoutExpired) as exc:\n        raise Unread(f\"{what}", "except OSError as exc:\n        raise Unread(f\"{what"),
    ("the caller's GIT_DIR", 'if not k.startswith("GIT_")', "if k"),
    ("a size not measured", "return None if out.returncode", "return 0 if out.returncode"),
    *((f"made again: {m}", f'"{m}"', '"-"') for m in ("node_modules", "__pycache__", ".ruff_cache", ".pytest_cache", ".venv", "src-tauri/gen/schemas", "fleet/tests/shards", "package-lock.json")),
]  # fmt: skip


def broken(top: str, i: int, old: str, new: str) -> subprocess.CompletedProcess[str]:
    at = Path(top, str(i))
    at.mkdir()
    for f in HERE.glob("*.py"):
        shutil.copy(f, at)
    text = (HERE / "stages.py").read_text()
    (at / "stages.py").write_text(text.replace(old, new) if old else text)
    env = os.environ | {"TIDY_CODE": str(at)}
    cmd = [sys.executable, "-I", __file__, "-f"]
    return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)


def mutate() -> int:
    """How many of BROKEN no case sees; the unbroken copy must pass them first."""
    text, bad = (HERE / "stages.py").read_text(), 0
    for what, old, _ in BROKEN:
        if text.count(old) != 1:
            sys.exit(f"{what}: {text.count(old)} times in stages.py: {old}")
    with tempfile.TemporaryDirectory(prefix="fleet-stages-") as top, ThreadPoolExecutor(4) as pool:
        Path(top, "scripts").mkdir()  # each copy is beside it, as fleet/ is
        shutil.copy(HERE.parent / "scripts/build-windows.sh", Path(top, "scripts"))
        if (run := broken(top, 0, "", "")).returncode:
            sys.exit(f"the unbroken file fails its own tests:\n{run.stderr[-1500:]}")
        runs = [pool.submit(broken, top, i, old, new) for i, (_, old, new) in enumerate(BROKEN, 1)]
        for (what, _, _), one in zip(BROKEN, runs, strict=True):
            caught = one.result().returncode
            print(f"{'caught  ' if caught else 'SURVIVED'}  {what}", flush=True)
            bad += not caught
    print(f"{len(BROKEN) - bad} of {len(BROKEN)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(mutate()) if "--mutate" in sys.argv else unittest.main()
