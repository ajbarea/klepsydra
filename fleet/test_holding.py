"""Tests for holding.py and `fleet tidy held | undo`, on throwaway folders on two real drives.

    python3 -I fleet/test_holding.py            the suite
    python3 -I fleet/test_holding.py --mutate   each guard broken in turn must turn a case red
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import importlib.util
import json
import logging
import os
import re
import shutil
import socket
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("TIDY_SRC") or HERE)  # --mutate's broken copy
spec = importlib.util.spec_from_file_location("holding", SRC / "holding.py")
holding = importlib.util.module_from_spec(spec)
sys.modules["holding"] = holding
spec.loader.exec_module(holding)
Refused, Unfinished = holding.Refused, holding.Unfinished

logging.getLogger("fleet::tidy").addHandler(logging.NullHandler())
logging.getLogger("fleet::tidy").propagate = False

SHM = Path(os.environ.get("TIDY_SHM", "/dev/shm"))
NOW = 1_798_000_000.0
OLD = 1_700_000_000_123_456_789  # a time with nanoseconds, which a sloppy copy loses


def snapshot(top: Path) -> dict:
    """Everything about TOP that must come back, read with none of holding.py's code."""
    out = {}
    inodes: dict[int, list[str]] = {}
    todo = [top]
    while todo:
        p = todo.pop()
        st = p.lstat()
        rel = os.path.relpath(p, top)
        seen = [stat.S_IFMT(st.st_mode), stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid]
        seen.append(st.st_mtime_ns)
        seen.append(
            {n: os.getxattr(p, n, follow_symlinks=False) for n in os.listxattr(p, follow_symlinks=False)}
        )
        if p.is_symlink():
            seen.append(os.readlink(p))
        elif p.is_dir():
            todo += [p / n for n in os.listdir(p)]
        else:
            fd = os.open(p, os.O_RDONLY)
            with os.fdopen(fd, "rb") as f:
                seen.append(f.read())
            inodes.setdefault(st.st_ino, []).append(rel)
        out[rel] = seen
    out["hard links"] = sorted(sorted(v) for v in inodes.values() if len(v) > 1)
    return out


def plant(top: Path, small: bool = False) -> Path:
    """A folder with one of everything a copy could get wrong."""
    top.mkdir(parents=True)
    (top / "src").mkdir()
    (top / "src/main.rs").write_text("fn main() {}\n")
    (top / "src/run.sh").write_text("#!/bin/sh\n")
    os.link(top / "src/main.rs", top / "same.rs")
    (top / "to-src").symlink_to("src")
    (top / "to-nowhere").symlink_to("gone/away")
    os.setxattr(top / "src/run.sh", "user.note", b"kept")
    if not small:
        (top / "empty").write_bytes(b"")
        (top / "empty-dir").mkdir()
        (top / "-rf").write_text("a name like an option")
        (top / "two\nlines").write_text("x")
        Path(os.fsdecode(os.fsencode(top) + b"/caf\xe9")).write_text("not UTF-8")
        (top / "big").write_bytes(os.urandom((3 << 20) + 17))
        (top / "secret").write_text("s")
        os.chmod(top / "secret", 0o600)
        os.chmod(top / "src/run.sh", 0o755)
    (top / "locked").mkdir()
    (top / "locked/read-only").write_text("r")
    os.chmod(top / "locked/read-only", 0o444)
    n = 0
    for folder, dirs, files in os.walk(top, topdown=False):
        for name in [*files, *dirs]:
            n += 1
            t = OLD + n * 1_000_000_007
            os.utime(Path(folder, name), ns=(t, t), follow_symlinks=False)
    os.chmod(top / "locked", 0o555)
    os.chmod(top, 0o750)
    os.utime(top, ns=(OLD, OLD))
    return top


def clear(folder: Path) -> None:
    with contextlib.suppress(OSError):
        os.chmod(folder, 0o700)
    for d, inner, _ in os.walk(folder):
        for name in inner:  # before the walk looks into it; one of mode 0 cannot be opened first
            if not os.path.islink(os.path.join(d, name)):
                os.chmod(os.path.join(d, name), 0o700)
    shutil.rmtree(folder, ignore_errors=True)


class Case(unittest.TestCase):
    def setUp(self) -> None:
        # Holding stands on the memory drive, where a flush to disk costs nothing.
        self.tmp = Path(tempfile.mkdtemp(prefix="fleet-tidy-", dir=SHM))
        self.addCleanup(clear, self.tmp)
        self.far = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-tidy-")))
        self.addCleanup(clear, self.far)
        self.assertNotEqual(
            self.tmp.stat().st_dev, self.far.stat().st_dev, "these tests need two drives"
        )
        self.state = self.tmp / "state"
        self.state.mkdir()
        (self.tmp / "home").mkdir()
        (self.tmp / "work").mkdir()
        env = {"FLEET_STATE": str(self.state), "HOME": str(self.tmp / "home")}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

    @property
    def places(self) -> dict[str, Path]:
        return {"one drive": self.tmp / "work", "two drives": self.far}

    def hold(self, path: Path, **kw) -> holding.Entry:
        return holding.hold(path, path.parent, "a test", kw.pop("now", NOW), **kw)

    def refused(self, path: Path, why: str, under: Path | None = None) -> None:
        """Holding PATH is refused for WHY, and PATH and the holding folder stay as they were."""
        before = snapshot(path) if os.path.lexists(path) else None
        with self.assertRaisesRegex(Refused, why):
            holding.hold(path, under or path.parent, "a test", NOW)
        if before is not None:
            self.assertEqual(snapshot(path), before)
        self.assertEqual(self.left(), [])

    def left(self) -> list[str]:
        """Every file in the holding folder but its lock."""
        root = self.state / "holding"
        return [str(p) for p in root.rglob("*") if not p.is_dir() and p.name != ".lock"]


class RoundTrip(Case):
    def test_a_folder_comes_back_exactly(self):
        for name, place in self.places.items():
            with self.subTest(name):
                top = plant(place / "project")
                before = snapshot(top)
                entry = self.hold(top)
                self.assertFalse(os.path.lexists(top))
                self.assertEqual(os.listdir(place), [], "nothing is left beside its old place")
                self.assertEqual(snapshot(entry.item), before)
                self.assertEqual([e.id for e in holding.entries() if e.held], [entry.id])
                _, note = holding.put_back(entry.id, NOW)
                self.assertEqual(note, "" if name == "one drive" else f"the held copy stays at {entry.item}")
                self.assertEqual(snapshot(top), before)
                self.assertEqual(os.listdir(place), ["project"])
                self.assertEqual([e for e in holding.entries() if e.held], [])
                clear(top)

    def test_one_file_and_one_link_come_back(self):
        for name, place in self.places.items():
            for kind in ("file", "link", "dangling"):
                with self.subTest(name, kind=kind):
                    p = place / kind
                    if kind == "file":
                        p.write_text("x")
                        os.chmod(p, 0o640)
                    else:
                        (place / "aim").mkdir(exist_ok=True)
                        (place / "aim/inner").write_text("not to be touched")
                        p.symlink_to("aim" if kind == "link" else "nowhere")
                    os.utime(p, ns=(OLD, OLD), follow_symlinks=False)
                    before = snapshot(p)
                    entry = self.hold(p)
                    self.assertFalse(os.path.lexists(p))
                    if kind != "file":
                        self.assertEqual((place / "aim/inner").read_text(), "not to be touched")
                    holding.put_back(entry.id, NOW)
                    self.assertEqual(snapshot(p), before)

    def test_two_things_of_one_name_never_meet(self):
        top = self.tmp / "work/notes"
        ids = []
        for text in ("first", "second"):
            top.write_text(text)
            ids.append(self.hold(top).id)
        self.assertNotEqual(*ids)
        holding.put_back(ids[0], NOW)
        self.assertEqual(top.read_text(), "first")

    def test_the_record_says_where_when_and_why(self):
        top = self.tmp / "work/x"
        top.write_text("x")
        e = holding.read_entry(self.state / "holding", self.hold(top).id)
        self.assertEqual((e.origin, e.record["why"]), (top, "a test"))
        self.assertEqual(e.record["until"] - e.record["at"], 14 * 86400)
        self.assertTrue(e.id.startswith(time.strftime("%Y-%m-%d/", time.localtime(NOW))))

    def test_only_this_user_can_read_what_is_held(self):
        top = self.tmp / "work/x"
        top.write_text("x")
        e = self.hold(top)
        for folder in (e.folder, e.folder.parent, self.state / "holding"):
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)


class PutBack(Case):
    def test_whatever_stands_there_now_is_left_alone(self):
        for name, place in self.places.items():
            for now_there in ("file", "folder", "empty folder", "dangling link"):
                with self.subTest(name, there=now_there):
                    top = plant(place / "project")
                    entry = self.hold(top)
                    held = snapshot(entry.item)
                    if now_there == "file":
                        top.write_text("newer")
                    elif now_there == "dangling link":
                        top.symlink_to("nowhere")
                    else:
                        top.mkdir()
                        if now_there == "folder":
                            (top / "new").write_text("newer")
                    newer = snapshot(top)
                    with self.assertRaisesRegex(Refused, "stands at .* now"):
                        holding.put_back(entry.id, NOW)
                    self.assertEqual(snapshot(top), newer)
                    self.assertEqual(snapshot(entry.item), held)
                    self.assertTrue(entry.held)
                    top.unlink() if not top.is_dir() or top.is_symlink() else clear(top)

    def test_something_that_lands_there_at_the_last_moment_is_left_alone(self):
        for name, place in self.places.items():
            for kind in ("file", "folder"):
                with self.subTest(name, kind=kind):
                    top = place / f"late-{kind}"
                    top.write_text("held") if kind == "file" else plant(top, small=True)
                    entry = self.hold(top)
                    real = holding.rename_new

                    def late(old, new):
                        if new == top and not os.path.lexists(top):
                            top.write_text("newer")
                        real(old, new)

                    with mock.patch.object(holding, "rename_new", late):
                        with self.assertRaisesRegex(Refused, "File exists"):
                            holding.put_back(entry.id, NOW)
                    self.assertEqual(top.read_text(), "newer")
                    self.assertTrue(entry.held)
                    beside = [n for n in os.listdir(place) if "undo" in n]
                    self.assertEqual(beside, [], "its own copy is cleared away")
                    top.unlink()

    def test_a_parent_that_is_gone_is_made_again(self):
        for name, place in self.places.items():
            with self.subTest(name):
                top = plant(place / "a/b/project", small=True)
                before = snapshot(top)
                entry = self.hold(top)
                shutil.rmtree(place / "a")
                holding.put_back(entry.id, NOW)
                self.assertEqual(snapshot(top), before)
                clear(place / "a")

    def test_a_parent_that_is_a_link_now_refuses(self):
        top = self.tmp / "work/a/x"
        top.parent.mkdir()
        top.write_text("x")
        entry = self.hold(top)
        top.parent.rmdir()
        (self.tmp / "elsewhere").mkdir()
        top.parent.symlink_to(self.tmp / "elsewhere")
        with self.assertRaisesRegex(Refused, "reached through a link"):
            holding.put_back(entry.id, NOW)
        self.assertEqual(os.listdir(self.tmp / "elsewhere"), [])
        self.assertTrue(entry.held)

    def test_a_refusal_leaves_no_folder_it_made(self):
        top = plant(self.far / "a/b/project", small=True)
        entry = self.hold(top)
        shutil.rmtree(self.far / "a")
        with mock.patch.object(holding, "copy_tree", side_effect=OSError(28, "No space left")):
            with self.assertRaisesRegex(Refused, "No space left.*still held at"):
                holding.put_back(entry.id, NOW)
        self.assertEqual(os.listdir(self.far), [])
        self.assertTrue(entry.held)

    def test_a_held_copy_that_changed_is_not_put_back_as_the_original(self):
        entry = self.hold(plant(self.far / "project"))
        item = entry.item / "src/run.sh"
        st = item.stat()
        item.write_text("#!/bin/SH\n")
        os.utime(item, ns=(st.st_atime_ns, st.st_mtime_ns))  # same size, same time
        with self.assertRaisesRegex(Refused, "changed in holding: src/run.sh"):
            holding.put_back(entry.id, NOW)
        self.assertEqual(os.listdir(self.far), [])

    def test_twice_and_wrong_ids(self):
        top = self.tmp / "work/x"
        top.write_text("x")
        entry = self.hold(top)
        holding.put_back(entry.id, NOW)
        with self.assertRaisesRegex(Refused, "holds nothing now"):
            holding.put_back(entry.id, NOW)
        for bad in ("", "..", "../..", "2026-12-24", f"{entry.id}/..", f"/{entry.id}", entry.id + "\n"):
            with self.subTest(bad), self.assertRaisesRegex(Refused, "is no id"):
                holding.put_back(bad, NOW)
        with self.assertRaisesRegex(Refused, "nothing is held as"):
            holding.put_back("2026-01-01/000000-abcdef", NOW)

    def test_a_record_that_cannot_be_read_is_said_and_kept(self):
        for text in ("", "[]", "{}", '{"from": "x", "at": 1, "until": 2}', "\x00"):
            with self.subTest(text):
                top = self.tmp / "work/x"
                top.write_text("x")
                entry = self.hold(top)
                (entry.folder / "record.json").write_text(text)
                with self.assertRaisesRegex(Refused, "cannot be read"):
                    holding.put_back(entry.id, NOW)
                self.assertEqual(entry.item.read_text(), "x")

    def test_a_drive_that_keeps_whole_seconds_is_said(self):
        top = plant(self.far / "project")
        before = snapshot(top)
        entry = self.hold(top)
        real = os.utime

        def coarse(path, ns, **kw):
            if inside_far(path):
                ns = tuple(t // 10**9 * 10**9 for t in ns)
            real(path, ns=ns, **kw)

        def inside_far(path):
            return str(path).startswith(str(self.far))

        with mock.patch.object(os, "utime", coarse):
            _, note = holding.put_back(entry.id, NOW)
        self.assertIn("steps of 1 s", note)
        after = snapshot(top)
        for rel, seen in before.items():
            if rel != "hard links":
                seen[4] = seen[4] // 10**9 * 10**9
        self.assertEqual(after, before)


class Refusals(Case):
    def test_paths_that_are_not_plain(self):
        d = self.tmp / "work/d"
        d.mkdir()
        back = os.getcwd()
        self.addCleanup(os.chdir, back)
        os.chdir(self.tmp)
        for bad, under in (("work/d", "work"), (f"{d}/../d", f"{d}/.."), ("", ""), (f"{d}\0", d.parent)):
            with self.subTest(bad), self.assertRaisesRegex(Refused, "not a plain absolute path"):
                holding.hold(bad, under, "x", NOW)
            self.assertTrue(d.is_dir())

    def test_only_what_stands_directly_in_the_named_folder(self):
        d = plant(self.tmp / "work/a/b", small=True)
        self.refused(d, "does not stand directly in", under=self.tmp / "work")
        self.refused(d, "does not stand directly in", under=d)
        with self.assertRaisesRegex(Refused, "does not stand directly in"):
            # the check alone: it moves nothing, whatever is broken in it
            holding.check_movable(Path("/"), Path("/"), self.state / "holding")

    def test_a_missing_path(self):
        self.refused(self.tmp / "work/none", "No such file")

    def test_a_folder_reached_through_a_link(self):
        plant(self.tmp / "work/real/project", small=True)
        (self.tmp / "work/alias").symlink_to("real")
        self.refused(self.tmp / "work/alias/project", "reached through a link")

    def test_home_holding_and_the_folder_this_runs_in(self):
        self.refused(self.tmp / "home", "holds your home folder")
        inner = self.tmp / "work/outer/inner"
        inner.mkdir(parents=True)
        back = os.getcwd()
        self.addCleanup(os.chdir, back)
        os.chdir(inner)
        self.refused(self.tmp / "work/outer", "the folder this command runs in")
        os.chdir(back)
        with self.assertRaisesRegex(Refused, "holds the holding folder"):
            holding.hold(self.state, self.tmp, "x", NOW)
        self.assertTrue(self.state.is_dir())
        entry = self.hold(plant(self.tmp / "work/p", small=True))
        with self.assertRaisesRegex(Refused, "in the holding folder already"):
            holding.hold(entry.item, entry.folder, "x", NOW)
        self.assertTrue(entry.held)

    def test_a_drive_mounted_inside(self):
        d = plant(self.tmp / "work/a b", small=True)
        for at in (d, d / "src"):
            with mock.patch.object(holding, "mount_points", return_value=["/", str(at)]):
                self.refused(d, "a drive is mounted")
        with mock.patch.object(holding, "mount_points", return_value=["/", f"{d}2"]):
            self.assertTrue(self.hold(d).held)

    def test_mount_points_reads_this_machine(self):
        self.assertIn("/", holding.mount_points())
        self.assertIn("/dev/shm", holding.mount_points())
        row = "36 35 98:0 /r /mnt/a\\040b rw - ext4 /dev/x rw\n"
        with mock.patch.object(Path, "read_text", return_value=row):
            self.assertEqual(holding.mount_points(), ["/mnt/a b"])
        with mock.patch.object(Path, "read_text", side_effect=OSError(13, "Permission denied")):
            with self.assertRaisesRegex(Refused, "cannot read which drives"):
                holding.mount_points()

    def test_a_git_checkout(self):
        d = plant(self.tmp / "work/repo", small=True)
        (d / ".git").write_text("gitdir: /elsewhere/.git/worktrees/repo\n")
        self.refused(d, "is a git checkout")

    def test_a_worktree_or_a_repository_with_some_deeper_in(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

        def git(*args):
            name = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run(["git", *name, *args], check=True, capture_output=True, env=env)

        for bare in ([], ["--bare"]):
            with self.subTest(bare=bool(bare)):
                work = self.tmp / f"work/{'bare' if bare else 'plain'}"
                repo, tree = work / "a/deep/repo", work / "b/deep/tree"
                source = work / "source"
                git("init", "-q", str(source))
                git("-C", str(source), "commit", "-q", "--allow-empty", "-m", "x")
                git("clone", "-q", *bare, str(source), str(repo))
                alone = snapshot(work / "a")
                entry = self.hold(work / "a")  # a clone by itself moves and comes back
                holding.put_back(entry.id, NOW)
                self.assertEqual(snapshot(work / "a"), alone)
                clear(self.state / "holding")
                git("-C", str(repo), "worktree", "add", "-q", "--detach", str(tree))
                self.refused(work / "b", "tree is a git worktree")
                self.refused(work / "a", "is a git repository with worktrees")

    @unittest.skipIf(os.getuid() == 0, "root reads anything")
    def test_a_folder_that_cannot_be_looked_through(self):
        d = plant(self.tmp / "work/p", small=True)
        os.chmod(d / "src", 0)
        with self.assertRaisesRegex(Refused, "Permission denied at .*src"):
            self.hold(d)
        self.assertTrue(d.is_dir())

    def test_a_socket_or_pipe(self):
        os.mkfifo(self.tmp / "work/pipe")
        with self.assertRaisesRegex(Refused, "no file, folder or link"):
            self.hold(self.tmp / "work/pipe")
        far = plant(self.far / "p", small=True)
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(str(far / "sock"))
            with self.assertRaisesRegex(Refused, "sock is no file, folder or link"):
                self.hold(far)
        self.assertTrue((far / "src/main.rs").is_file())

    def test_a_second_run_is_refused_not_queued(self):
        d = plant(self.tmp / "work/p", small=True)
        entry = self.hold(plant(self.tmp / "work/q", small=True))
        with holding.locked(self.state / "holding"):  # held as another run holds it
            with self.assertRaisesRegex(Refused, "another fleet tidy"):
                self.hold(d)
            with self.assertRaisesRegex(Refused, "another fleet tidy"):
                holding.put_back(entry.id, NOW)
        self.assertTrue(d.is_dir() and entry.held)

    def test_a_holding_folder_that_is_a_link_or_a_missing_state_folder(self):
        d = plant(self.tmp / "work/p", small=True)
        (self.tmp / "else").mkdir()
        (self.state / "holding").symlink_to(self.tmp / "else")
        with self.assertRaisesRegex(Refused, "is not a folder of yours"):
            self.hold(d)
        with mock.patch.dict(os.environ, FLEET_STATE=str(self.tmp / "none")):
            with self.assertRaisesRegex(Refused, "is not there"):
                self.hold(d)
        self.assertTrue(d.is_dir())

    def test_an_empty_FLEET_STATE_is_unset(self):
        with mock.patch.dict(os.environ, FLEET_STATE=""):
            self.assertEqual(
                holding.state_dir(), self.tmp / "home/.local/state/fleet-orchestrator"
            )

    @unittest.skipIf(os.getuid() == 0, "root may write anywhere")
    def test_a_folder_that_may_not_be_moved_stays(self):
        d = self.tmp / "work/shut/x"
        d.mkdir(parents=True)
        os.chmod(d.parent, 0o555)
        self.refused(d, "Permission denied")


class TwoDrives(Case):
    def test_a_file_with_a_name_elsewhere(self):
        d = plant(self.far / "p")
        os.link(d / "secret", self.far / "outside")
        self.refused(d, "also a file outside")

    def test_a_copy_that_does_not_match_removes_nothing(self):
        real = holding.copy_tree

        def spoil(change):
            def copy(src, dst, tree):
                real(src, dst, tree)
                change(dst)

            return copy

        def same_size_and_time(dst):
            p = dst / "src/run.sh"
            st = p.stat()
            p.write_text("#!/bin/SH\n")
            os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))

        def other_target(dst):
            (dst / "to-src").unlink()
            (dst / "to-src").symlink_to("SRC")
            for p, node in ((dst / "to-src", link_time), (dst, OLD)):
                os.utime(p, ns=(node, node), follow_symlinks=False)

        link_time = plant(self.far / "p").joinpath("to-src").lstat().st_mtime_ns
        clear(self.far / "p")
        for what, change in {
            "sha256": same_size_and_time,
            "mode": lambda d: os.chmod(d / "secret", 0o644),
            "mtime_ns": lambda d: os.utime(d / "empty", ns=(OLD, OLD + 1)),
            "xattrs": lambda d: os.removexattr(d / "src/run.sh", "user.note"),
            "missing": lambda d: (d / "empty").unlink(),
            "is new": lambda d: (d / "empty-dir/extra").write_text(""),
            "target": other_target,
        }.items():
            with self.subTest(what):
                d = plant(self.far / "p")
                with mock.patch.object(holding, "copy_tree", spoil(change)):
                    self.refused(d, f"does not match it.*{what}")
                clear(d)

    def test_a_file_written_while_it_is_copied(self):
        for step in ("copy_tree", "checksums"):
            for what in ("a new file", "an edit", "an edit that hides its time"):
                with self.subTest(what, after=step):
                    d = plant(self.far / "p")
                    real = getattr(holding, step)

                    def late(*args):
                        real(*args)
                        if what == "a new file":
                            (d / "src/new").write_text("new")
                            return
                        p = d / "src/run.sh"
                        st = p.stat()
                        p.write_text("#!/bin/SH\n")
                        if "hides" in what:
                            os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))

                    moves = []
                    rename = holding.rename_private

                    def seen(old, new):
                        moves.append(old)
                        rename(old, new)

                    with (
                        mock.patch.object(holding, step, late),
                        mock.patch.object(holding, "rename_private", seen),
                        self.assertRaisesRegex(Refused, "changed while it was copied"),
                    ):
                        self.hold(d)
                    self.assertEqual(moves, [d], "tried once, and never stepped aside")
                    self.assertEqual(self.left(), [])
                    self.assertEqual(os.listdir(self.far), ["p"])
                    new = d / "src/new" if what == "a new file" else d / "src/run.sh"
                    self.assertIn(new.read_text(), ("new", "#!/bin/SH\n"))
                    clear(d)

    def test_a_file_written_as_the_original_steps_aside(self):
        d = plant(self.far / "p")
        real = holding.rename_private

        def late(old, new):
            real(old, new)
            if old == d:
                (new / "src/new").write_text("new")

        with mock.patch.object(holding, "rename_private", late):
            with self.assertRaisesRegex(Refused, "changed while it was copied"):
                self.hold(d)
        self.assertEqual((d / "src/new").read_text(), "new")
        self.assertEqual((os.listdir(self.far), self.left()), (["p"], []))

    def test_a_file_written_as_the_original_is_removed(self):
        for what in ("new", "edited"):
            with self.subTest(what):
                d = plant(self.far / "p")
                before = snapshot(d)
                real = holding.remove_original

                def late(aside, tree):
                    (aside / "src" / ("new" if what == "new" else "run.sh")).write_text("late")
                    real(aside, tree)

                with mock.patch.object(holding, "remove_original", late):
                    with self.assertRaisesRegex(Unfinished, "part of the original is left at"):
                        self.hold(d)
                [entry] = [e for e in holding.entries() if e.held]
                kept = entry.aside / "src" / ("new" if what == "new" else "run.sh")
                self.assertEqual(kept.read_text(), "late")
                holding.put_back(entry.id, NOW)
                self.assertEqual(snapshot(d), before)
                self.assertEqual(kept.read_text(), "late", "undo leaves it for a person")
                clear(self.far / entry.aside.name)
                clear(d)

    def test_the_longest_name_a_drive_takes(self):
        for name in ("n" * 255, "\u00e9" * 127):
            with self.subTest(name[:3]):
                top = plant(self.far / name, small=True)
                before = snapshot(top)
                holding.put_back(self.hold(top).id, NOW)
                self.assertEqual(snapshot(top), before)

    def test_a_full_drive_is_seen_before_the_copy(self):
        d = plant(self.far / "p")
        usage = shutil.disk_usage(self.tmp)._replace(free=holding.RESERVE + (3 << 20))
        with mock.patch.object(shutil, "disk_usage", return_value=usage):
            with mock.patch.object(holding, "copy_tree", side_effect=AssertionError("copied")):
                self.refused(d, "MB are free there")

    @unittest.skipIf(os.getuid() == 0, "root reads anything")
    def test_a_folder_that_cannot_be_read(self):
        d = plant(self.far / "p", small=True)
        os.chmod(d / "src", 0)
        with self.assertRaisesRegex(Refused, "Permission denied at .*src"):
            self.hold(d)
        os.chmod(d / "src", 0o755)
        self.assertTrue((d / "src/main.rs").is_file())
        self.assertEqual(self.left(), [])


class RenameNew(Case):
    """The rename that never lands on anything, with and without RENAME_NOREPLACE."""

    def each(self):
        for name, libc in {
            "renameat2": holding._libc,
            "none": types.SimpleNamespace(),
            "EINVAL": types.SimpleNamespace(renameat2=lambda *a: -1),
        }.items():
            with self.subTest(name), mock.patch.object(holding, "_libc", libc):
                with mock.patch.object(
                    holding.ctypes, "get_errno", return_value=22
                ) if name == "EINVAL" else contextlib.nullcontext():
                    yield self.tmp / "work" / name

    def test_a_free_name(self):
        for d in self.each():
            d.mkdir()
            plant(d / "tree")
            (d / "file").write_text("x")
            (d / "link").symlink_to("nowhere")
            for name in ("tree", "file", "link"):
                before = snapshot(d / name)
                holding.rename_new(d / name, d / f"{name}2")
                self.assertEqual(snapshot(d / f"{name}2"), before)
                self.assertFalse(os.path.lexists(d / name))

    def test_a_taken_name(self):
        for d in self.each():
            d.mkdir()
            for old in ("file", "tree"):
                for new in ("file", "empty folder", "full folder", "link"):
                    a, b = d / f"old {old} {new}", d / f"new {old} {new}"
                    a.write_text("old") if old == "file" else plant(a, small=True)
                    if new == "file":
                        b.write_text("new")
                    elif new == "link":
                        b.symlink_to("nowhere")
                    else:
                        b.mkdir()
                        if new == "full folder":
                            (b / "x").write_text("new")
                    seen = snapshot(a), snapshot(b)
                    with self.assertRaises(FileExistsError):
                        holding.rename_new(a, b)
                    self.assertEqual((snapshot(a), snapshot(b)), seen)

    def test_other_errors_are_not_taken_for_a_missing_flag(self):
        with self.assertRaises(FileNotFoundError):
            holding.rename_new(self.tmp / "none", self.tmp / "b")
        a = self.tmp / "a"
        a.write_text("x")
        denied = SimpleNamespace(renameat2=lambda *_: -1)
        with (
            mock.patch.object(holding, "_libc", denied),
            mock.patch.object(holding.ctypes, "get_errno", return_value=errno.EACCES),
            self.assertRaises(PermissionError),
        ):
            holding.rename_new(a, self.tmp / "b")
        self.assertTrue(a.exists(), "no other way is tried")

    def test_a_private_rename_looks_first(self):
        a, b = self.tmp / "a", self.tmp / "b"
        a.write_text("a")
        b.write_text("b")
        with self.assertRaises(FileExistsError):
            holding.rename_private(a, b)
        self.assertEqual(b.read_text(), "b")

    def test_a_first_name_that_stays_takes_the_second_back_unless_it_is_newer(self):
        a, b = self.tmp / "a", self.tmp / "b"
        for saved in (False, True):
            with self.subTest(saved=saved):
                a.write_text("a")

                def fail(p, saved=saved, real=Path.unlink):
                    if p != a:
                        return real(p)
                    if saved:
                        (self.tmp / "new").write_text("newer")
                        os.replace(self.tmp / "new", b)
                    raise PermissionError(errno.EPERM, "no", str(p))

                with (
                    mock.patch.object(holding, "_libc", SimpleNamespace()),
                    mock.patch.object(Path, "unlink", fail),
                    self.assertRaises(PermissionError),
                ):
                    holding.rename_new(a, b)
                self.assertEqual(b.read_text() if b.exists() else "", "newer" if saved else "")


class ReviewOne(Case):
    """What the first review of #621 broke."""

    def test_a_save_as_a_single_file_steps_aside_is_kept(self):
        """An editor writes a new file and renames it over the old one."""
        for flag in (True, False):
            with self.subTest(noreplace=flag):
                f = self.far / "notes.md"
                f.write_text("old")
                real = os.rename

                def save_first(a, b, *rest, **kw):
                    if Path(a) == f:
                        (self.far / "new").write_text("NEW TEXT")
                        real(self.far / "new", f)
                    real(a, b, *rest, **kw)

                libc = holding._libc if flag else SimpleNamespace()
                with (
                    mock.patch.object(holding, "_libc", libc),
                    mock.patch.object(os, "rename", save_first),
                    mock.patch.object(holding, "flush_drive", lambda _: None),
                    self.assertRaisesRegex(Refused, "changed while it was copied"),
                ):
                    self.hold(f)
                self.assertEqual(f.read_text(), "NEW TEXT")

    def test_a_program_still_writing_stops_a_copy(self):
        d = plant(self.far / "p", small=True)
        before = snapshot(d)
        with open(d / "src/main.rs", "a"):
            with self.assertRaisesRegex(Refused, "(main|same).rs is open for writing"):
                self.hold(d)
            self.assertEqual(snapshot(d), before)
        with open(d / "src/main.rs"):  # a reader is no danger
            entry = self.hold(d)
        self.assertTrue(entry.held)

    def test_a_drive_without_leases_does_not_stop_a_copy(self):
        d = plant(self.far / "p", small=True)
        real = fcntl.fcntl

        def none(fd, cmd, *rest):
            if cmd == fcntl.F_SETLEASE:
                raise OSError(errno.EINVAL, "Invalid argument")
            return real(fd, cmd, *rest)

        rename = holding.rename_private

        def as_on_c(old, new):  # which cannot find a file under a new name while it is open
            for fd in os.listdir("/proc/self/fd"):
                with contextlib.suppress(OSError):
                    self.assertNotEqual(os.readlink(f"/proc/self/fd/{fd}"), str(old))
            rename(old, new)

        with (
            mock.patch.object(fcntl, "fcntl", none),
            mock.patch.object(holding, "rename_private", as_on_c),
        ):
            self.assertTrue(self.hold(d).held)

    def test_something_made_at_the_old_place_meanwhile_is_never_replaced(self):
        d = plant(self.far / "p", small=True)
        before = snapshot(d)

        def changed(where, tree):
            if where == d:
                return
            d.mkdir()
            (d / "new").write_text("new")
            raise Refused("main.rs is open for writing")

        with (
            mock.patch.object(holding, "in_use", changed),
            self.assertRaisesRegex(holding.Unfinished, "it is whole at"),
        ):
            self.hold(d)
        self.assertEqual((d / "new").read_text(), "new")
        [entry] = holding.entries()
        self.assertEqual(snapshot(entry.aside), before)
        self.assertTrue(entry.held, "and its record stays")

    def test_ctrl_c_after_the_original_stepped_aside_keeps_record_and_copy(self):
        d = plant(self.far / "p", small=True)
        before = snapshot(d)
        with (
            mock.patch.object(holding, "remove_original", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.hold(d)
        [entry] = holding.entries()
        self.assertTrue(entry.held)
        self.assertEqual(snapshot(entry.item), before)

    def test_a_folder_above_that_gives_its_acl_to_what_is_made_in_it(self):
        place = self.far / "acl"
        place.mkdir()
        d = plant(place / "p", small=True)
        before = snapshot(d)
        entry = self.hold(d)
        # version 2; user::rwx, user:0:rwx, group::r-x, mask::rwx, other::r-x
        rows = ((1, 7, -1), (2, 7, 0), (4, 5, -1), (16, 7, -1), (32, 5, -1))
        acl = struct.pack("<I", 2) + b"".join(struct.pack("<HHi", *r) for r in rows)
        os.setxattr(place, "system.posix_acl_default", acl)
        holding.put_back(entry.id, NOW)
        self.assertEqual(snapshot(d), before)

    def test_a_read_only_file_with_an_attribute_and_two_names(self):
        d = plant(self.far / "p", small=True)
        os.link(d / "src/main.rs", d / "again")
        os.setxattr(d / "again", "user.note", b"x")
        os.chmod(d / "again", 0o444)
        before = snapshot(d)
        holding.put_back(self.hold(d).id, NOW)
        self.assertEqual(snapshot(d), before)

    def test_a_hole_in_a_file_stays_a_hole(self):
        f = self.far / "sparse"
        with open(f, "wb") as out:
            out.write(b"head")
            out.seek(64 << 20)
            out.write(b"tail")
            out.truncate(96 << 20)
        want = hashlib.sha256(f.read_bytes()).digest()
        entry = self.hold(f)
        self.assertLess(entry.item.lstat().st_blocks * 512, 8 << 20)
        holding.put_back(entry.id, NOW)
        self.assertEqual(hashlib.sha256(f.read_bytes()).digest(), want)

    def test_drives_with_coarse_clocks(self):
        real = os.utime
        for grain in (10**7, 2 * 10**9):
            with self.subTest(grain=grain):

                def coarse(p, ns, follow_symlinks=True, grain=grain):
                    if Path(p).is_relative_to(self.far):
                        ns = tuple(t // grain * grain for t in ns)
                    real(p, ns=ns, follow_symlinks=follow_symlinks)

                f = self.far / "f"
                f.write_text("x")
                entry = self.hold(f)
                with mock.patch.object(os, "utime", coarse):
                    _, note = holding.put_back(entry.id, NOW)
                self.assertIn(f"steps of {grain / 1e9:g} s", note)
                self.assertIn("the held copy stays at", note)
                f.unlink()

    def test_a_damaged_list_or_record_is_a_reason_not_a_crash(self):
        entry = self.hold(plant(self.far / "p", small=True))
        (entry.folder / "manifest.json").write_text('{"": {"kind": 3}}')
        with self.assertRaisesRegex(Refused, "is damaged"):
            holding.put_back(entry.id, NOW)
        good = json.loads((entry.folder / "record.json").read_text())
        for bad in ({"until": 1e300}, {"aside": 3}, {"from": "p"}, {"at": None}):
            with self.subTest(bad):
                (entry.folder / "record.json").write_text(json.dumps(good | bad))
                [e] = holding.entries()
                self.assertTrue(e.error)

    def test_an_open_holding_folder_is_closed_to_others(self):
        (self.state / "holding").mkdir(mode=0o755)
        self.hold(plant(self.tmp / "work/p", small=True))
        self.assertEqual(stat.S_IMODE((self.state / "holding").stat().st_mode), 0o700)

    def test_no_chmod_through_a_link(self):
        away = self.tmp / "away"
        away.mkdir(mode=0o755)
        (self.tmp / "link").symlink_to(away)
        with self.assertRaises(OSError):
            holding.open_folder(self.tmp / "link", 0o700)
        self.assertEqual(stat.S_IMODE(away.stat().st_mode), 0o755)


class ReviewTwo(Case):
    """What the second review of #621 broke."""

    def hold_with(self, d: Path, name: str, instead) -> None:
        with mock.patch.object(holding, name, instead):
            self.hold(d)

    def test_a_program_that_opens_a_file_while_the_original_goes(self):
        """At every file of the removal, before it and as it is checked."""
        for moment in ("before", "while"):
            with self.subTest(moment):
                d = plant(self.far / "p", small=True)
                real_remove, real_lease, late = holding.remove_file, holding.lease, []

                def late_open(path):
                    if path.name == "run.sh" and not late:
                        code = "import sys; f = open(sys.argv[1], 'a'); print(flush=True); input(); f.write('LATE')"
                        late.append(
                            subprocess.Popen(
                                [sys.executable, "-c", code, path],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            )
                        )  # fmt: skip
                        if moment == "before":
                            late[0].stdout.readline()  # it has the file open

                def remove(path, node, aside):
                    if moment == "before":
                        late_open(path)
                    real_remove(path, node, aside)

                def lease(fd, name):
                    got = real_lease(fd, name)
                    if moment == "while" and name.startswith("/") and name.endswith("run.sh"):
                        late_open(Path(name))
                        end = time.monotonic() + 10
                        while fcntl.fcntl(fd, fcntl.F_GETLEASE) == fcntl.F_RDLCK:
                            self.assertLess(time.monotonic(), end, "the writer never came")
                            time.sleep(0.01)
                    return got

                with (
                    mock.patch.object(holding, "remove_file", remove),
                    mock.patch.object(holding, "lease", lease),
                    self.assertRaisesRegex(holding.Unfinished, "is left at"),
                ):
                    self.hold(d)
                late[0].communicate(b"\n", timeout=10)
                [entry] = holding.entries()
                self.assertTrue(entry.held)
                left = entry.aside / "src/run.sh"
                self.assertTrue(left.read_text().endswith("LATE"), "its text is in a file")
                _, note = holding.put_back(entry.id, NOW)
                self.assertIn(f"{entry.aside} and may be newer", note)
                clear(d)
                clear(entry.aside)
                clear(self.state / "holding")

    def test_a_kill_while_a_refused_copy_is_cleared_leaves_nothing_listed_as_held(self):
        d = plant(self.far / "p", small=True)
        with open(d / "src/main.rs", "a"):
            with (
                mock.patch.object(holding, "discard", side_effect=KeyboardInterrupt),
                self.assertRaises(KeyboardInterrupt),
            ):
                self.hold(d)
        [entry] = holding.entries()
        self.assertFalse(entry.held)
        self.assertTrue(entry.partial.is_dir())

    def test_ctrl_c_as_the_original_steps_aside(self):
        """Before the step the copy goes and nothing is left; after it the record stays, also when
        another program has made the folder again."""
        for after in (False, True):
            with self.subTest(after=after):
                d = plant(self.far / "p", small=True)
                before = snapshot(d)
                real = holding.rename_private

                def stop(old, new, after=after, d=d):
                    if old != d or new.parent != d.parent:
                        return real(old, new)
                    if after:
                        real(old, new)
                        d.mkdir()
                    raise KeyboardInterrupt

                with self.assertRaises(KeyboardInterrupt):
                    self.hold_with(d, "rename_private", stop)
                if after:
                    [entry] = holding.entries()
                    self.assertTrue(entry.held)
                    self.assertEqual(snapshot(entry.aside), before)
                else:
                    self.assertEqual(snapshot(d), before)
                    self.assertEqual(holding.entries(), [])
                clear(d)

    def test_ctrl_c_just_after_the_move_on_one_drive_keeps_the_record(self):
        d = plant(self.tmp / "work/p", small=True)
        before = snapshot(d)
        real = holding.rename_private

        def stop(old, new):
            real(old, new)
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.hold_with(d, "rename_private", stop)
        [entry] = holding.entries()
        self.assertTrue(entry.held)
        holding.put_back(entry.id, NOW)
        self.assertEqual(snapshot(d), before)

    def test_a_record_that_knows_an_aside_is_kept(self):
        d = plant(self.far / "p", small=True)
        entry = holding.new_entry(holding.holding_root(make=True), d, "x", NOW)
        entry.record["aside"] = str(d)
        entry.save()
        holding.forget(entry)
        self.assertEqual([e.id for e in holding.entries()], [entry.id])

    def test_an_acl_that_denies_writing_goes_on_after_the_users_attributes(self):
        f = self.far / "f"
        f.write_text("x")
        os.setxattr(f, "user.note", b"kept")
        # user::r--, user:0:r--, group::r--, mask::r--, other::---
        rows = ((1, 4, -1), (2, 4, 0), (4, 4, -1), (16, 4, -1), (32, 0, -1))
        acl = struct.pack("<I", 2) + b"".join(struct.pack("<HHi", *r) for r in rows)
        os.setxattr(f, "system.posix_acl_access", acl)
        before = snapshot(f)
        holding.put_back(self.hold(f).id, NOW)
        self.assertEqual(snapshot(f), before)

    def test_a_holding_folder_that_cannot_be_used_is_a_reason(self):
        d = plant(self.tmp / "work/p", small=True)
        (self.state / "holding/.lock").mkdir(parents=True)
        with self.assertRaisesRegex(Refused, "holding"):
            self.hold(d)
        clear(self.state / "holding")
        os.chmod(self.state, 0o500)
        try:
            with self.assertRaisesRegex(Refused, "holding"):
                self.hold(d)
        finally:
            os.chmod(self.state, 0o700)
        self.assertTrue(d.is_dir())

    def test_a_list_that_is_no_list_of_files(self):
        entry = self.hold(plant(self.far / "p", small=True))
        (entry.folder / "manifest.json").write_text("[]")
        with self.assertRaisesRegex(Refused, "is damaged"):
            holding.put_back(entry.id, NOW)

    def test_private_folders_above_come_back_private(self):
        above = self.tmp / "work/private"
        d = plant(above / "team/p", small=True)
        above.chmod(0o700)
        (above / "team").chmod(0o770)
        entry = self.hold(d)
        clear(above)
        holding.put_back(entry.id, NOW)
        modes = [stat.S_IMODE(p.stat().st_mode) for p in (above, above / "team")]
        self.assertEqual(modes, [0o700, 0o770])

    def test_a_pipe_in_a_files_place_does_not_stop_the_command(self):
        d = plant(self.far / "p", small=True)
        tree = holding.scan(d)
        (d / "src/run.sh").unlink()
        os.mkfifo(d / "src/run.sh")

        def late(*_):
            raise AssertionError("it waited at the pipe")

        was = signal.signal(signal.SIGALRM, late)
        self.addCleanup(signal.signal, signal.SIGALRM, was)
        self.addCleanup(signal.alarm, 0)
        signal.alarm(5)
        with contextlib.suppress(Refused, OSError):
            holding.in_use(d, tree)
        with self.assertRaises(Refused):
            holding.read_file(d / "src/run.sh", tree["src/run.sh"])

    def test_the_list_names_what_a_killed_undo_left(self):
        d = plant(self.far / "p", small=True)
        entry = self.hold(d)
        with (
            mock.patch.object(holding, "discard"),
            mock.patch.object(holding, "rename_new", side_effect=[OSError(errno.EXDEV, ""), KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            holding.put_back(entry.id, NOW)
        [entry] = holding.entries()
        self.assertTrue(entry.held)
        self.assertEqual([t.is_dir() for t in entry.temps], [True])


class ReviewThree(Case):
    @contextlib.contextmanager
    def killed_undo(self):
        with (
            mock.patch.object(holding, "discard"),
            mock.patch.object(holding, "rename_new", side_effect=[OSError(errno.EXDEV, ""), KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            yield

    def test_a_write_through_a_map_that_moves_no_time_is_kept(self):
        """On a memory drive a dirty page of the map tells nothing. Here the time is put back by
        hand, which looks the same to the code; a third reviewer lost text with a real map."""
        for where in (self.far, self.tmp / "work"):
            with self.subTest(str(where)):
                d = plant(where / "p", small=True)
                real = holding.remove_original

                def late(aside, tree):
                    p = aside / "src/run.sh"
                    st = p.stat()
                    p.write_text("#!/bin/SH\n")
                    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
                    real(aside, tree)

                rename = holding.rename_private

                def other_drive(old, new):
                    if new.name == "item" and old == d:
                        raise OSError(errno.EXDEV, "")
                    rename(old, new)

                with (
                    mock.patch.object(holding, "remove_original", late),
                    mock.patch.object(holding, "rename_private", other_drive),
                    self.assertRaisesRegex(Unfinished, "changed after it was copied"),
                ):
                    self.hold(d)
                [entry] = holding.entries()
                self.assertEqual((entry.aside / "src/run.sh").read_text(), "#!/bin/SH\n")
                clear(entry.aside)
                clear(self.state / "holding")

    def test_every_part_copy_of_a_killed_undo_is_named(self):
        d = plant(self.far / "p", small=True)
        entry = self.hold(d)
        for _ in range(2):
            with self.killed_undo():
                holding.put_back(entry.id, NOW)
        aside = self.far / "aside"
        aside.mkdir()
        entry = holding.entries()[0]
        entry.record["aside"] = str(aside)
        entry.save()
        holding.put_back(entry.id, NOW)
        left = sorted(self.far.glob(".fleet-tidy-undo-*"))
        self.assertEqual(len(left), 2)
        p = Command.tidy(self, "held")
        for path in (*left, aside):
            self.assertIn(f"still at {path}", p.stdout)

    def test_a_save_by_rename_at_any_moment_of_a_removal_is_kept(self):
        """It breaks no lease, and an open file still gives the old one's bytes and times."""
        for name in ("src/run.sh", "to-src"):
            for moment in ("before its name is taken", "after", "both"):
                with self.subTest(name, moment=moment):
                    d = plant(self.far / "p", small=True)
                    real, late = holding.rename_private, []

                    def save(folder):
                        late.append(f"save {len(late)}")
                        (folder / "new").write_text(late[-1])
                        os.replace(folder / "new", folder / Path(name).name)

                    def rename(old, new):
                        here = old.name == Path(name).name and new.parent == old.parent
                        if here and not late and moment != "after":
                            save(old.parent)
                        real(old, new)
                        if here and len(late) < (2 if moment == "both" else 1):
                            save(old.parent)

                    with (
                        mock.patch.object(holding, "rename_private", rename),
                        self.assertRaisesRegex(Unfinished, "is left at") as said,
                    ):
                        self.hold(d)
                    [entry] = holding.entries()
                    self.assertEqual((entry.aside / name).read_text(), late[-1])
                    if moment == "both":
                        [first] = (entry.aside / name).parent.glob(".fleet-tidy-*")
                        self.assertEqual(first.read_text(), "save 0")
                        self.assertIn(str(first), str(said.exception))
                    self.assertTrue(entry.held)
                    clear(entry.aside)
                    clear(self.state / "holding")

    def test_a_lone_file_goes_from_the_name_its_record_holds(self):
        f = self.far / "alone"
        f.write_text("x")
        real, there = Path.unlink, []

        def unlink(path, missing_ok=False):
            if path.parent == self.far:
                there.append((path, holding.entries()[0].aside))
            real(path, missing_ok=missing_ok)

        with mock.patch.object(Path, "unlink", unlink):
            self.hold(f)
        [(gone, named)] = there
        self.assertEqual(gone, named)

    def test_an_edit_at_the_last_moment_where_no_lease_tells(self):
        d = plant(self.far / "p", small=True)
        real, late = holding.rename_private, []

        def rename(old, new):
            if old.name == "run.sh":
                late.append(old.write_text("edited in place"))
            real(old, new)

        with (
            mock.patch.object(holding, "lease", lambda fd, name: False),
            mock.patch.object(holding, "rename_private", rename),
            self.assertRaisesRegex(Unfinished, "changed after it was copied"),
        ):
            self.hold(d)
        [entry] = holding.entries()
        self.assertEqual((entry.aside / "src/run.sh").read_text(), "edited in place")

    def test_the_contents_are_read_under_the_lease(self):
        """What is written before it, with the old time put back, shows in the contents alone."""
        d = plant(self.far / "p", small=True)
        real = holding.lease

        def lease(fd, name):
            if name.startswith("/") and name.endswith("run.sh"):  # the removal's, by full path
                st = os.stat(name)
                Path(name).write_bytes(b"#" * st.st_size)
                os.utime(name, ns=(st.st_atime_ns, st.st_mtime_ns))
            return real(fd, name)

        with (
            mock.patch.object(holding, "lease", lease),
            self.assertRaisesRegex(Unfinished, "changed after it was copied"),
        ):
            self.hold(d)
        [entry] = holding.entries()
        self.assertEqual(set((entry.aside / "src/run.sh").read_bytes()), {ord("#")})

    def test_a_writer_that_opens_a_file_just_before_its_name_is_taken(self):
        d = plant(self.far / "p", small=True)
        real, real_lease, leased, late = holding.rename_private, holding.lease, [], []

        def lease(fd, name):
            leased.append(fd)
            return real_lease(fd, name)

        def rename(old, new):
            if old.name == "run.sh":
                code = "import sys; f = open(sys.argv[1], 'a'); f.write('LATE')"
                late.append(subprocess.Popen([sys.executable, "-c", code, old]))
                end = time.monotonic() + 10
                while fcntl.fcntl(leased[-1], fcntl.F_GETLEASE) == fcntl.F_RDLCK:
                    self.assertLess(time.monotonic(), end, "the writer never came")
                    time.sleep(0.01)
            real(old, new)

        with (
            mock.patch.object(holding, "lease", lease),
            mock.patch.object(holding, "rename_private", rename),
            self.assertRaisesRegex(Unfinished, "opening it for writing"),
        ):
            self.hold(d)
        late[0].wait(10)
        [entry] = holding.entries()
        self.assertTrue((entry.aside / "src/run.sh").read_text().endswith("LATE"))

    def test_a_kill_while_a_refused_one_is_dropped_leaves_a_readable_record(self):
        d = plant(self.far / "p", small=True)
        entry = self.hold(d)
        clear(entry.item)
        real, gone = Path.unlink, []

        def unlink(path, missing_ok=False):
            real(path, missing_ok=missing_ok)
            gone.append(path.name)
            if path.name == "manifest.json":
                raise KeyboardInterrupt

        with mock.patch.object(Path, "unlink", unlink), self.assertRaises(KeyboardInterrupt):
            holding.forget(entry)
        self.assertEqual([e.error for e in holding.entries()], [""])

    def test_undo_waits_for_the_drive_it_came_from(self):
        """Unmounted, its place is an empty folder on this drive, and the drive would cover it."""
        entry = self.hold(plant(self.far / "p", small=True))
        mount = self.tmp / "mount"
        mount.mkdir()
        entry.record["from"] = str(mount / "above/p")
        entry.save()
        with self.assertRaisesRegex(Refused, "is not there"):
            holding.put_back(entry.id, NOW)
        self.assertTrue(holding.entries()[0].held)
        self.assertEqual(list(mount.iterdir()), [])

    def test_a_way_back_that_fails_says_why(self):
        d = plant(self.far / "p", small=True)

        def refuse(old, new):
            raise PermissionError(errno.EACCES, "Permission denied", str(new))

        def digest_then_edit(old, new):
            if old.name == "run.sh":
                old.write_text("edited in place")
            os.rename(old, new)

        with (
            mock.patch.object(holding, "lease", lambda fd, name: False),
            mock.patch.object(holding, "rename_private", digest_then_edit),
            mock.patch.object(holding, "rename_new", refuse),
            self.assertRaisesRegex(Unfinished, r"cannot go back \(Permission denied\): the one"),
        ):
            self.hold(d)

    def test_a_refusal_keeps_its_reason_when_the_record_cannot_go(self):
        d = plant(self.far / "p", small=True)
        real = Path.unlink

        def unlink(path, missing_ok=False):
            if path.name == "record.json":
                raise OSError(errno.EROFS, "Read-only file system", str(path))
            real(path, missing_ok=missing_ok)

        with open(d / "src/main.rs", "a"), mock.patch.object(Path, "unlink", unlink):
            with self.assertRaisesRegex(Refused, "writing"):
                self.hold(d)
        self.assertTrue((d / "src/main.rs").exists())

    def test_an_undo_killed_as_it_asks_for_the_time_step_names_its_file(self):
        entry = self.hold(plant(self.far / "p", small=True))
        with mock.patch.object(os, "utime", side_effect=KeyboardInterrupt):
            with mock.patch.object(Path, "unlink"), self.assertRaises(KeyboardInterrupt):
                holding.put_back(entry.id, NOW)
        [left] = self.far.iterdir()
        self.assertEqual(holding.entries()[0].temps, [left])

    def test_undo_checks_its_own_copy(self):
        d = plant(self.far / "p", small=True)
        entry = self.hold(d)
        real = holding.copy_tree

        def spoil(src, dst, tree):
            real(src, dst, tree)
            st = (dst / "src/run.sh").stat()
            (dst / "src/run.sh").write_text("#!/bin/SH\n")
            os.utime(dst / "src/run.sh", ns=(st.st_atime_ns, st.st_mtime_ns))

        with (
            mock.patch.object(holding, "copy_tree", spoil),
            self.assertRaisesRegex(Refused, "does not match what is held: src/run.sh: its sha256"),
        ):
            holding.put_back(entry.id, NOW)
        self.assertEqual(os.listdir(self.far), [])
        self.assertTrue(entry.held)

    def test_only_the_very_link_and_file_that_were_copied_are_removed(self):
        for name in ("to-src", "src/run.sh"):
            with self.subTest(name):
                d = plant(self.far / "p", small=True)
                real = holding.remove_original

                def late(aside, tree):
                    """Another one in its place, alike in all but its inode (and a link's target)."""
                    p = aside / name
                    st, new = p.lstat(), aside.parent / "new"
                    if p.is_symlink():
                        new.symlink_to("SRC")
                    else:
                        shutil.copy2(p, new)
                    os.utime(new, ns=(st.st_atime_ns, st.st_mtime_ns), follow_symlinks=False)
                    os.replace(new, p)
                    real(aside, tree)

                with (
                    mock.patch.object(holding, "remove_original", late),
                    self.assertRaisesRegex(Unfinished, "changed after it was copied"),
                ):
                    self.hold(d)
                [entry] = holding.entries()
                self.assertTrue(os.path.lexists(entry.aside / name))
                clear(entry.aside)
                clear(self.state / "holding")

    def test_the_list_while_a_refused_hold_drops_its_folder(self):
        entry = self.hold(plant(self.tmp / "work/p", small=True))
        gone = entry.folder.parent / "000000-abcdef"
        with mock.patch.object(Path, "glob", return_value=[gone, entry.folder]):
            self.assertEqual([e.id for e in holding.entries()], [entry.id])
        real = holding.read_entry

        def dropped(root, entry_id):
            clear(entry.folder)
            return real(root, entry_id)

        with mock.patch.object(holding, "read_entry", dropped):
            self.assertEqual(holding.entries(), [], "gone after it was found, before it was read")

    def test_a_kill_before_the_first_record_leaves_nothing_to_list(self):
        d = plant(self.tmp / "work/p", small=True)
        with mock.patch.object(os, "replace", side_effect=KeyboardInterrupt):
            with mock.patch.object(holding, "forget"), self.assertRaises(KeyboardInterrupt):
                self.hold(d)
        self.assertEqual([Path(p).name for p in self.left()], ["record.json.tmp"])
        self.assertEqual(holding.entries(), [])

    def test_a_program_that_is_writing_never_sees_the_folder_leave_its_place(self):
        d = plant(self.far / "p", small=True)
        moves, rename = [], holding.rename_private

        def seen(old, new):
            moves.append(old)
            rename(old, new)

        with open(d / "src/run.sh", "a"), mock.patch.object(holding, "rename_private", seen):
            self.refused(d, "run.sh is open for writing")
        self.assertEqual(moves, [d], "tried once, and never stepped aside")

    def test_a_program_that_opens_a_file_as_the_original_steps_aside(self):
        d = plant(self.far / "p", small=True)
        opened, rename = [], holding.rename_private

        def late(old, new):
            rename(old, new)
            if old == d:
                opened.append(open(new / "src/run.sh", "a"))  # noqa: SIM115

        with mock.patch.object(holding, "rename_private", late):
            self.refused(d, "run.sh is open for writing")
        opened[0].close()

    def test_a_drive_mounted_inside_after_the_first_look(self):
        d = plant(self.far / "p", small=True)
        real = holding.mount_points
        looks = []

        def later():
            looks.append(1)
            aside = [str(p / "src") for p in self.far.glob(".fleet-tidy-*")]
            return real() + aside

        with mock.patch.object(holding, "mount_points", later):
            self.refused(d, "a drive was mounted inside it")
        self.assertEqual(len(looks), 2)

    def test_an_original_that_is_moved_away_meanwhile(self):
        d = plant(self.far / "p", small=True)
        real = holding.checksums

        def late(top, tree):
            real(top, tree)
            d.rename(self.far / "elsewhere")

        with (
            mock.patch.object(holding, "checksums", late),
            self.assertRaisesRegex(Refused, "what was copied of it is in ") as said,
        ):
            self.hold(d)
        [entry] = holding.entries()
        self.assertIn(str(entry.folder), str(said.exception))
        self.assertTrue(entry.partial.is_dir())

    def test_a_drive_that_begins_inside(self):
        d = plant(self.far / "p", small=True)
        real = Path.lstat

        def other(path):
            st = real(path)
            if path.name != "src":
                return st
            keep = {k: getattr(st, k) for k in dir(st) if k.startswith("st_")}
            return SimpleNamespace(**keep | {"st_dev": st.st_dev + 1})

        with mock.patch.object(Path, "lstat", other), self.assertRaisesRegex(Refused, "on another drive"):
            holding.scan(d)

    def test_a_file_that_ends_early_or_goes_on(self):
        d = plant(self.far / "p", small=True)
        for more in (-1, 1):
            node = holding.scan(d)["src/run.sh"]
            node.size += more
            with self.assertRaisesRegex(Refused, "changed while it was copied"):
                holding.read_file(d / "src/run.sh", node)

    def test_the_copy_is_on_the_drive_before_the_original_goes(self):
        steps = []

        def noted(name):
            real = getattr(holding, name)

            def call(*args):
                steps.append(name)
                return real(*args)

            return mock.patch.object(holding, name, call)

        with noted("flush_drive"), noted("remove_original"):
            self.hold(plant(self.far / "p", small=True))
        self.assertEqual(steps, ["flush_drive", "remove_original"])


class Killed(Case):
    """The process is killed at every step that changes a drive, one step a run. Nothing may be
    lost: the original is whole at its place, or an item is held that undo puts back whole."""

    STEPS = {
        "open", "os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.link", "os.symlink",
        "os.chmod", "os.utime", "os.setxattr", "shutil.rmtree",
    }  # fmt: skip

    def killed_at(self, n: int, work) -> bool:
        """Run WORK in a child killed at its Nth step. Whether it was killed before the end."""
        pid = os.fork()
        if pid == 0:
            left = [n]

            def step(event="", args=()):
                if event in self.STEPS:
                    left[0] -= 1
                    if left[0] == 0:
                        os._exit(9)

            for name in ("rename_new", "rename_private"):

                def rename(old, new, real=getattr(holding, name)):
                    step("os.rename")
                    real(old, new)
                    step("os.rename")

                setattr(holding, name, rename)
            sys.addaudithook(step)
            try:
                work()
            except BaseException:
                os._exit(1)
            os._exit(0)
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        self.assertIn(code, (0, 9), "the work itself failed")
        return code == 9

    def test_while_holding(self):
        for name, place in self.places.items():
            n, held = 0, 0
            while True:
                n += 1
                top = plant(place / "p", small=True)
                before = snapshot(top)
                killed = self.killed_at(n, lambda: self.hold(top))
                with self.subTest(name, step=n):
                    for e in holding.entries():
                        if e.held:
                            self.assertEqual(snapshot(e.item), before, "listed, so whole")
                    if os.path.lexists(top):
                        self.assertEqual(snapshot(top), before)
                    else:
                        [entry] = [e for e in holding.entries() if e.held]
                        holding.put_back(entry.id, NOW)
                        self.assertEqual(snapshot(top), before)
                        held += killed
                clear(place / "p")
                for rest in place.iterdir():
                    clear(rest)
                clear(self.state / "holding")
                if not killed:
                    break
            self.assertGreater(n, 5 if name == "one drive" else 60, "steps were seen")
            self.assertGreater(held, 0, "some kills came after the move")

    def test_while_refusing(self):
        """A program writes as the original steps aside: refused after the copy was named."""
        place, n, refused = self.places["two drives"], 0, 0
        while True:
            n += 1
            top = plant(place / "p", small=True)
            before = snapshot(top)

            def work(top=top):
                real = holding.in_use

                def writing(where, tree):
                    if where == top:
                        return real(where, tree)
                    with open(where / "src/main.rs", "a"):
                        return real(where, tree)

                holding.in_use = writing  # in this child alone
                with contextlib.suppress(Refused):
                    self.hold(top)

            killed = self.killed_at(n, work)
            with self.subTest(step=n):
                for e in holding.entries():
                    if e.held:
                        self.assertEqual(snapshot(e.item), before, "listed, so whole")
                if os.path.lexists(top):
                    self.assertEqual(snapshot(top), before)
                else:
                    [entry] = [e for e in holding.entries() if e.held]
                    self.assertEqual(snapshot(entry.aside), before)
                    refused += 1
            clear(place / "p")
            for rest in place.iterdir():
                clear(rest)
            clear(self.state / "holding")
            if not killed:
                break
        self.assertGreater(refused, 0, "some kills came while it stood aside")

    def test_while_putting_back(self):
        for name, place in self.places.items():
            n = 0
            while True:
                n += 1
                top = plant(place / "p", small=True)
                before = snapshot(top)
                entry = self.hold(top)
                killed = self.killed_at(n, lambda: holding.put_back(entry.id, NOW))
                with self.subTest(name, step=n):
                    if not os.path.lexists(top):
                        holding.put_back(entry.id, NOW)
                    self.assertEqual(snapshot(top), before)
                for rest in place.iterdir():
                    clear(rest)
                clear(self.state / "holding")
                if not killed:
                    break
            self.assertGreater(n, 2 if name == "one drive" else 30, "steps were seen")


class KilledWithoutTheFlag(Killed):
    """The same on a drive like /mnt/c, that knows no RENAME_NOREPLACE."""

    def setUp(self) -> None:
        super().setUp()
        patch = mock.patch.object(holding, "_libc", SimpleNamespace())
        patch.start()
        self.addCleanup(patch.stop)
        flush = mock.patch.object(holding, "flush_drive", lambda _: None)
        flush.start()
        self.addCleanup(flush.stop)


class Command(Case):
    """`fleet tidy`, through the dispatcher the way a person runs it."""

    def tidy(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        cmd = [sys.executable, "-I", str(SRC / "tidy.py"), *args]
        if SRC == HERE:
            cmd = ["bash", str(HERE / "fleet"), "tidy", *args]
        return subprocess.run(
            cmd, capture_output=True, text=True, env=os.environ | {"FLEET_NOW": str(NOW)} | env
        )

    def test_held_then_undo(self):
        top = plant(self.tmp / "work/pro\x1bject")
        before = snapshot(top)
        entry = self.hold(top)
        p = self.tidy("held")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("1 held:", p.stdout)
        self.assertIn("work/pro\\x1bject", p.stdout)
        undo = re.search(r"fleet tidy undo (\S+)", p.stdout)[1]
        p = self.tidy("undo", undo)
        self.assertEqual((p.returncode, p.stdout), (0, f"back: {self.tmp}/work/pro\\x1bject\n"))
        self.assertEqual(snapshot(top), before)
        self.assertIn("0 held", self.tidy("held").stdout)
        lines = (self.state / "log/tidy.log").read_text()
        self.assertIn('"tidy.put_back"', lines)
        self.assertNotEqual(entry.id, "")

    def test_a_refusal_exits_1_and_says_why_on_stderr(self):
        top = self.tmp / "work/x"
        top.write_text("old")
        entry = self.hold(top)
        top.write_text("newer")
        p = self.tidy("undo", entry.id)
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertIn("is left alone", p.stderr)
        self.assertEqual(top.read_text(), "newer")

    def test_a_date_that_passed_is_said_and_nothing_goes(self):
        top = self.tmp / "work/x"
        top.write_text("x")
        entry = self.hold(top)
        p = self.tidy("held", FLEET_NOW=str(NOW + 15 * 86400))
        self.assertIn("its 14 days ended", p.stdout)
        self.assertTrue(entry.held)

    def test_leftovers_are_named(self):
        top = plant(self.far / "p", small=True)

        def late(aside, tree):
            raise OSError(16, "Device or resource busy", str(aside / "x"))

        with mock.patch.object(holding, "remove_original", late):
            with self.assertRaises(Unfinished):
                self.hold(top)
        [entry] = holding.entries()
        self.assertIn(f"is still at {entry.aside}", self.tidy("held").stdout)
        broken = self.hold(plant(self.tmp / "work/q", small=True))
        (broken.folder / "record.json").write_text("{")
        p = self.tidy("held")
        self.assertIn(f"{broken.id}: its record cannot be read", p.stdout)
        self.assertEqual((p.returncode, p.stderr), (0, ""))

    def test_nothing_held_yet_and_wrong_use(self):
        p = self.tidy("held")
        self.assertEqual((p.returncode, p.stdout), (0, "0 held\n"))
        self.assertFalse((self.state / "holding").exists(), "looking makes no folder")
        gone = self.tmp / "no-state"
        p = self.tidy("held", FLEET_STATE=str(gone))
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertIn(f"{gone} is not there", p.stderr)
        self.assertFalse(gone.exists(), "and none is made")
        for args in ([], ["empty"], ["undo"], ["--apply"]):
            with self.subTest(args):
                self.assertEqual(self.tidy(*args).returncode, 2)
        self.assertEqual(self.tidy("--help").returncode, 0)


# Each mutant: what it breaks, the file, its text, the broken text. A mutant no case notices is a
# guard no case covers.
H, T = "holding.py", "tidy.py"
MUTANTS = [
    ("a relative path passes", H, "if not os.path.isabs(p) or os.path.normpath(p) != p or", "if"),
    ("any folder may be named", H, "if path.parent != under or path == under:", "if False:"),
    ("the root folder passes", H, "path.parent != under or path == under", "path.parent != under"),
    ("a link on the way passes", H, "if os.path.realpath(under) != str(under):", "if False:"),
    ("holding can hold itself", H, "if inside(p, str(root)):", "if False:"),
    ("home, holding, cwd pass", H, "if stat.S_ISDIR(st.st_mode) and inside(keep, p):", "if False:"),
    ("a mount inside passes", H, "if any(inside(m, p) for m in mount_points()):", "if False:"),
    ("a name that only starts alike counts as inside", H, 'folder.rstrip("/") + "/")', 'folder.rstrip("/"))'),
    ("a git checkout passes", H, 'if os.path.lexists(top / ".git"):', "if False:"),
    ("a worktree deeper in passes", H, 'if inner.get(".git") is False:', "if False:"),
    ("a repository with worktrees passes", H, 'if {"HEAD", "objects", "worktrees"} <= inner.keys() and', "if False and"),
    ("only the top is looked through for git", H, "        todo += [f", "        [f"),
    ("mount names stay escaped", H, "chr(int(m[1], 8))", "m[0]"),
    ("a rename lands on what is there", H, "AT_FDCWD, RENAME_NOREPLACE = -100, 1", "AT_FDCWD, RENAME_NOREPLACE = -100, 0"),
    ("the folder fallback does not look first", H, "        if os.path.lexists(new):\n            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(new))\n        # Fails", "        # Fails"),
    ("a single file steps aside in two steps", H, "        rename_private(path, aside)", "        os.link(path, aside); os.rename(path, str(path) + '~'); os.unlink(str(path) + '~')"),
    ("an open writer moves the folder", H, "        in_use(path, tree)  # before it steps aside, so that a refusal never moves it\n", ""),
    ("a writer that comes as it steps aside", H, "        in_use(aside, tree)\n", ""),
    ("a file with other contents is removed", H, "if digest_of(fd) != node.sha256:", "if False:"),
    ("a save at the last moment is removed", H, "if (st.st_dev, st.st_ino, st.st_mtime_ns) != (*node.seen[:2], node.mtime_ns):", "if False:"),
    ("a file is known by its time alone", H, "if (st.st_dev, st.st_ino, st.st_mtime_ns) != (*", "if (*node.seen[:2], st.st_mtime_ns) != (*"),
    ("a file stays open where that hides it", H, "            os.close(fd)\n            fd = -1", "            pass"),
    ("a file goes under its own name", H, "        rename_private(path, away)\n    try:\n        st = away.lstat()", "        away = path\n    try:\n        st = away.lstat()"),
    ("what was not removed keeps the private name", H, "                rename_new(away, path)", "                pass"),
    ("the way back goes over a newer save", H, "                rename_new(away, path)", "                os.rename(away, path)"),
    ("undo lands under an unmounted drive", H, "if copied and origin.parent.stat().st_dev == entry.folder.stat().st_dev:", "if False:"),
    ("undo to the same drive is refused", H, "if copied and origin.parent.stat()", "if origin.parent.stat()"),
    ("a failed way back reads as a newer save", H, "newer = isinstance(back, FileExistsError)", "newer = True"),
    ("a record that stays hides the reason", H, "        with contextlib.suppress(OSError):  # what is left is listed; why it was refused matters more\n            (entry.folder / name)", "        if True:\n            (entry.folder / name)"),
    ("the one before is not named", H, "if isinstance(exc, OSError) and os.path.lexists(away):", "if False:"),
    ("a lone file gets a name no record holds", H, "    if path != aside:", "    if True:"),
    ("the time is not looked at again", H, "if (st.st_dev, st.st_ino, st.st_mtime_ns) != (*node.seen[:2], node.mtime_ns):", "if (st.st_dev, st.st_ino) != node.seen[:2]:"),
    ("the contents are read before the lease", H, "        leased = lease(fd, str(path))\n        # A write through a memory map need not move a memory drive's times, so its contents too.\n        if digest_of(fd) != node.sha256:", "        early = digest_of(fd)\n        leased = lease(fd, str(path))\n        if early != node.sha256:"),
    ("a dropped one loses its record first", H, '("manifest.json.tmp", "manifest.json", "record.json.tmp", "record.json")', '("record.json", "manifest.json.tmp", "manifest.json", "record.json.tmp")'),
    ("the time file has no name", H, "    grain = time_grain(temp)", '    grain = time_grain(temp.with_name(".fleet-tidy-time"))'),
    ("one that goes meanwhile is listed", H, "if not e.error or begun(e.folder)", "if True"),
    ("undo does not check its copy", H, "wrong = difference(tree, copied, grain)", 'wrong = ""'),
    ("a second killed undo hides the first", H, "for t in (*entry.temps, temp)", "for t in (temp,)"),
    ("a part copy is hidden behind an aside", T, "        for temp in e.temps:", "        for temp in [] if e.aside else e.temps:"),
    ("a folder that goes stops the list", H, "    except (FileNotFoundError, NotADirectoryError):\n        return False", "    except ZeroDivisionError:\n        return False"),
    ("a folder with no record is listed", H, ' - {"record.json.tmp"}', ""),
    ("a late mount is not seen", H, "if any(inside(m, str(aside)) for m in mount_points()):", "if False:"),
    ("a copy that stays is not said", H, '            if os.path.lexists(entry.folder / "record.json"):', "            if False:"),
    ("another drive inside passes", H, "if st.st_dev != dev:", "if False:"),
    ("a file of another length passes", H, "if total != node.size:", "if False:"),
    ("the copy is not flushed", H, "    flush_drive(dst.parent)\n", ""),
    ("a wrong FLEET_STATE is made", T, "        holding.holding_root()  # first: the log would make a state folder that is not there\n", ""),
    ("a drive without leases stops the copy", H, "if exc.errno in (errno.EINVAL, errno.ENOTSUP):", "if False:"),
    ("a writer that comes later is not seen", H, "        leased = lease(fd, str(path))", "        leased = False"),
    ("a writer that waits is not seen", H, "if leased and fcntl.fcntl(fd, fcntl.F_GETLEASE) != fcntl.F_RDLCK:", "if False:"),
    ("a waiting writer ends the command", H, "signal.SIGURG)", "0)"),
    ("a refused copy is cleared under the name item", H, "        rename_private(entry.item, entry.partial)\n    discard(entry.partial)", "        discard(entry.item)"),
    ("a new folder is taken for the original", H, "if os.path.lexists(path) and not entry.aside:", "if os.path.lexists(path):"),
    ("the copy stays though nothing moved", H, "        if os.path.lexists(path) and not entry.aside:\n            discard_copy(entry)", "        if False:\n            pass"),
    ("a record that knows an aside is dropped", H, " or entry.aside:\n        return", ":\n        return"),
    ("undo is silent on what may be newer", H, "        if entry.aside:\n            also", "        if False:\n            also"),
    ("a private rename does not look", H, "    if os.path.lexists(new):\n        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(new))\n    os.rename", "    os.rename"),
    ("an ACL goes on first", H, 'key=lambda n: not n.startswith("user.")', 'key=lambda n: n.startswith("user.")'),
    ("a lock that cannot be opened crashes", H, '    except OSError as exc:\n        raise Refused(f"{root}: {said(exc)}") from None\n    try:', "    except ZeroDivisionError:\n        raise\n    try:"),
    ("a list that is no list crashes", H, "except (ValueError, TypeError, AttributeError) as exc:", "except (ValueError, TypeError) as exc:"),
    ("a second name stays behind", H, "if os.path.samestat(new.lstat(), old.lstat()):", "if False:"),
    ("a newer version is taken back", H, "if os.path.samestat(new.lstat(), old.lstat()):", "if True:"),
    ("folders above come back open", H, "folder.chmod(modes.get(folder, 0o700) | 0o700)", "folder.chmod(0o755)"),
    ("a pipe stops the command", H, "os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC", "os.O_NOFOLLOW | os.O_CLOEXEC"),
    ("a stopped undo is not named", H, "    entry.save()  # so that a kill", "    # so that a kill"),
    ("the way back replaces what was made", H, "            rename_new(aside, path)", "            shutil.rmtree(path, ignore_errors=True); os.rename(aside, path)"),
    ("the record of a held item is dropped", H, "    if os.path.lexists(entry.item) or os.path.lexists(entry.partial) or entry.aside:", "    if entry.aside:"),
    ("an inherited ACL stays", H, "for name in read_xattrs(path).keys() - want.keys():", "for name in ():"),
    ("a file with two names is dressed twice", H, 'if tree[rel].twin in ("", rel):', "if True:"),
    ("holes are filled", H, "if out is not None and chunk.count(0) == len(chunk):", "if False:"),
    ("chmod goes through a link", H, "os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC", "os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC"),
    ("others can read holding", H, "        os.chmod(root, 0o700)", "        pass"),
    ("the file fallback lands on what is there", H, "    os.link(old, new, follow_symlinks=False)\n    try:\n        old.unlink()", "    os.replace(old, new)\n    try:\n        pass"),
    ("another error is taken for a missing flag", H, "if code not in (errno.EINVAL, errno.ENOSYS):", "if False:"),
    ("a name outside is not seen", H, "if len(names[key]) != count:", "if False:"),
    ("a socket inside passes", H, '            raise Refused(f"{path} is no file, folder or link")\n        tree', '            pass\n        tree'),
    ("a full drive is not seen", H, "if need + RESERVE > free:", "if False:"),
    ("no check of the copy", H, "        wrong = difference(tree, copied)\n        if wrong:", "        wrong = difference(tree, copied)\n        if False:"),
    ("contents are not compared", H, 'if field == "sha256" and not checksum:', 'if field == "sha256":'),
    ("a change during the copy passes", H, "        wrong = untouched(tree, scan(path))\n        if wrong:", "        wrong = ''\n        if wrong:"),
    ("a hidden change passes", H, "if a.seen[:keep] != after[rel].seen[:keep]:", "if False:"),
    ("a change as it steps aside passes", H, "wrong = untouched(tree, scan(aside), moved=True)", "wrong = ''"),
    ("a folder with a new file is removed", H, "path.rmdir()  # refuses a folder that holds anything", "shutil.rmtree(path)"),
    ("the copy counts as held before it is checked", H, "copy_tree(path, entry.partial, tree)", "copy_tree(path, entry.item, tree); os.rename(entry.item, entry.partial)"),
    ("a changed held copy goes back", H, '        if wrong:\n            raise Refused(f"the held copy', '        if False:\n            raise Refused(f"the held copy'),
    ("undo does not look first", H, "        if os.path.lexists(origin):\n", "        if False:\n"),
    ("undo goes through a link", H, "if os.path.realpath(origin.parent) != str(origin.parent):", "if False:"),
    ("undo leaves folders it made", H, "            for folder in reversed(made):", "            for folder in ():"),
    ("undo leaves its own copy", H, "    except BaseException:\n        discard(temp)", "    except BaseException:"),
    ("undo takes any id", H, "if not ID.fullmatch(entry_id):", "if False:"),
    ("two runs at once", H, "fcntl.LOCK_EX | fcntl.LOCK_NB", "fcntl.LOCK_SH | fcntl.LOCK_NB"),
    ("holding may be a link", H, "if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():", "if False:"),
    ("an empty FLEET_STATE counts", H, 'os.environ.get("FLEET_STATE") or', 'os.environ.get("FLEET_STATE") if "FLEET_STATE" in os.environ else'),
    ("no record before the move", H, "            entry.save()\n            try:\n                rename_private", "            try:\n                rename_private"),
    ("times are not put on", H, "    os.utime(path, ns=(node.mtime_ns, node.mtime_ns), follow_symlinks=False)\n", ""),
    ("the coarse drive is not said", H, "finer = any(n.mtime_ns % grain for n in tree.values())", "finer = False"),
    ("a control character reaches the terminal", H, "c if c.isprintable() else", "c if True else"),
    ("a refused undo exits 0", T, 'not put back: {shown(exc)}", file=sys.stderr)\n            failed = 1', 'not put back: {shown(exc)}", file=sys.stderr)\n            failed = 0'),
    ("leftovers are not named", T, "if e.aside:", "if False:"),
]  # fmt: skip


class MutantTexts(unittest.TestCase):
    def test_each_is_in_its_file_once(self):
        for name, file, old, _ in MUTANTS:
            with self.subTest(name):
                self.assertEqual((HERE / file).read_text(encoding="utf-8").count(old), 1)


def mutate(only: list[str]) -> int:
    """Each mutant (those whose name holds a word of ONLY, or all), four at a time, must turn a
    case red. The whole copy runs first: red there, every mutant would read as caught."""
    texts = {n: (HERE / n).read_text(encoding="utf-8") for n in (H, T)}

    def suite(file: str = "", old: str = "", new: str = "") -> subprocess.CompletedProcess:
        # What a run leaves that a mutant ended midway goes too, on either drive.
        with tempfile.TemporaryDirectory(prefix="fleet-tidy-mutant-") as d, tempfile.TemporaryDirectory(prefix="fleet-tidy-mutant-", dir=SHM) as shm:
            (Path(d) / "tmp").mkdir()
            for f in HERE.glob("*.py"):  # all: a list would miss the next one tidy.py imports
                shutil.copy(f, d)
            if old:
                broken = texts[file].replace(old, new)
                (Path(d) / file).write_text(broken, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-I", __file__, "--fast"],
                env=os.environ | {"TIDY_SRC": d, "TIDY_SHM": shm, "TMPDIR": f"{d}/tmp"},
                capture_output=True,
                text=True,
                timeout=120,
            )

    def one(mutant: tuple[str, str, str, str]) -> tuple[bool, str]:
        name, file, old, new = mutant
        if (n := texts[file].count(old)) != 1:
            at = [texts[file][: m.start()].count("\n") + 1 for m in re.finditer(re.escape(old), texts[file])]
            said = f"{name}: its text is in {file} {n} times" + (f", at lines {at}" if at else "")
            # GitHub shows such a line beside the change; anywhere else it is only noise.
            mark = f"::error file=fleet/{file},line={(at or [1])[0]}::{said}\n" if os.environ.get("GITHUB_ACTIONS") else ""
            return False, f"{mark}BAD       {said}"
        try:
            caught = suite(file, old, new).returncode != 0
        except subprocess.TimeoutExpired:  # no answer is no proof, and the others still count
            return False, f"HUNG      {name}"
        return caught, f"{'caught  ' if caught else 'SURVIVED'}  {name}"

    whole = suite()
    if whole.returncode:
        print(f"the whole copy fails, so no mutant means anything:\n{whole.stderr[-3000:]}")
        return 1
    chosen = [m for m in MUTANTS if not only or any(w in m[0] for w in only)]
    caught = 0
    with ThreadPoolExecutor(4) as pool:
        for ok, line in pool.map(one, chosen):
            print(line, flush=True)
            caught += ok
    print(f"{caught} of {len(chosen)} caught")
    return 0 if chosen and caught == len(chosen) else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--mutate"]:
        sys.exit(mutate(sys.argv[2:]))
    # --fast, a mutant's run: the kills at every step last, as one failure ends it.
    slow_last = ["RoundTrip", "PutBack", "Refusals", "TwoDrives", "RenameNew", "ReviewOne", "ReviewTwo", "ReviewThree", "Command", "Killed", "KilledWithoutTheFlag"]
    fast = sys.argv[1:] == ["--fast"]
    unittest.main(argv=[sys.argv[0], *(slow_last if fast else [])], failfast=fast)
