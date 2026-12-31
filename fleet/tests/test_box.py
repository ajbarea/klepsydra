"""box.py: nothing of a run is left however it ends, and nothing else is ever touched.
Run: python3 -I fleet/tests/test_box.py [--mutate]   (--mutate breaks each guard in turn: a test must then fail)

Every test works in a folder of its own, given to the box as TMPDIR. The box under test is BOX_SRC
when that is set, so a mutant runs as a copy.

These tests start real tmux servers and end processes, and a mutant's box ends the wrong ones. Once a
case here ended the live fleet's server (#1182). So the file runs only where it can reach none: in a
bwrap sandbox it starts itself, with its own /tmp and process numbers, on CI too. All that a mutant
leaves running ends with its sandbox."""

import contextlib
import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SRC = Path(os.environ.get("BOX_SRC", HERE / "box.py"))
MUTATE = __name__ == "__main__" and "--mutate" in sys.argv  # starts this file once a mutant, and no test itself


def contain():
    """Start this file again in a sandbox, where the live fleet's processes and sockets are not."""
    sockets = Path(f"/tmp/tmux-{os.getuid()}")
    if MUTATE or (Path("/proc/1/comm").read_text() == "bwrap\n" and not sockets.exists()):
        return
    if __name__ != "__main__" or not shutil.which("bwrap"):
        sys.exit("test_box.py: run it as a program, with bwrap installed: outside a sandbox it could reach live processes")
    own = ["--unshare-pid", "--proc", "/proc", "--die-with-parent"]
    # /run/user has the user's systemd, which tmux asks to move each new pane by its number: here a
    # number of the sandbox, there another process's. /mnt/wslg shows WSL's own /tmp a second time.
    for folder in ("/tmp", "/var/tmp", "/dev/shm", "/run/user", "/mnt/wslg"):
        own += ["--tmpfs", folder] if os.path.isdir(folder) else []
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE", "TMUX_TMPDIR", "TMPDIR", "TEST_BOX")}
    own += ["--ro-bind", str(ROOT), str(ROOT)]  # a checkout may itself be under one of them
    # A script's `&` starts a job with INT and QUIT ignored, nohup with HUP: no shell in a test could trap them then.
    for sig in (signal.SIGINT, signal.SIGQUIT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, signal.SIG_DFL)
    os.execvpe("bwrap", ["bwrap", "--dev-bind", "/", "/", *own, "--ro-bind", str(SRC), str(SRC), sys.executable, "-I", *sys.argv], env)


contain()
spec = importlib.util.spec_from_file_location("box_under_test", SRC)
box = importlib.util.module_from_spec(spec)
spec.loader.exec_module(box)


def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1][0] not in "ZX"
    except OSError:
        return False


def wait_for(what, seconds=10.0):
    until = time.monotonic() + seconds
    while not (got := what()) and time.monotonic() < until:
        time.sleep(0.02)
    return got


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="box-test ")  # a space in every path
        self.addCleanup(tmp.cleanup)
        self.top = Path(os.path.realpath(tmp.name))
        self.tmp = self.top / "tmp"
        self.tmp.mkdir()
        self.mine = self.tmp / "tmp.theirs"  # as another run would leave it
        self.mine.mkdir()
        (self.mine / "file").write_text("keep")
        # TMUX names the caller's server, and tmux takes it before TMUX_TMPDIR.
        env = {k: v for k, v in os.environ.items() if k not in ("TEST_BOX", "TMUX", "TMUX_PANE")}
        self.env = env | {"TMPDIR": str(self.tmp), "OUT": str(self.top)}

    def argv(self, *args):
        return [sys.executable, "-I", str(SRC), *args]

    def box(self, body, *options, **kw):
        """Its output goes to files: a process that a broken box leaves would hold a pipe open, and the test would wait for it."""
        with tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
            r = subprocess.run(self.argv(*options, "bash", "-c", body), **{"env": self.env, "stdout": out, "stderr": err, "text": True, "timeout": 60} | kw)
            for f in (out, err):
                f.seek(0)
            return subprocess.CompletedProcess(r.args, r.returncode, out.read(), err.read())

    def start(self, body, *options, **kw):
        p = subprocess.Popen(self.argv(*options, "bash", "-c", body), env=self.env, stderr=subprocess.PIPE, text=True, **kw)
        self.addCleanup(p.stderr.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertTrue(wait_for((self.top / "up").exists), "the run did not start")
        return p

    def pid(self, name):
        return int((self.top / name).read_text())

    def only_theirs(self):
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["tmp.theirs"])
        self.assertEqual((self.mine / "file").read_text(), "keep")


class Ends(Case):
    """However a run ends, its folder and its processes go, and its status is kept."""

    LEAVES = 'mktemp -d >/dev/null; setsid sleep 300 & echo $! >"$OUT/pid"; '

    def test_the_status_is_the_commands(self):
        left = self.LEAVES  # each costs the seconds a box waits for what is left: once is enough for each kind of end
        for body, want in (("exit 0", 0), ("exit 1", 1), (left + "exit 97", 97), (left + "kill -TERM $$", -15), ("kill -KILL $$", -9)):
            with self.subTest(body):
                r = self.box(body)
                self.assertEqual(r.returncode, want, r.stderr)
                if left in body:
                    self.assertFalse(alive(self.pid("pid")))
                self.only_theirs()

    def test_a_command_that_is_not_there(self):
        r = subprocess.run(self.argv("no-such-command"), env=self.env, capture_output=True, text=True)
        self.assertEqual((r.returncode, "cannot run no-such-command" in r.stderr), (127, True))
        self.only_theirs()

    def test_no_command_or_a_wrong_option_runs_nothing(self):
        for args in ((), ("--check",), ("--chek", "true")):
            self.assertEqual(subprocess.run(self.argv(*args), env=self.env, capture_output=True).returncode, 2, args)
        self.only_theirs()

    def test_a_stopped_run_may_end_by_itself_and_then_nothing_is_left(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(sig.name):
                trap = 'trap \'echo tidy >"$OUT/tidy"; exit 7\' TERM INT HUP; '
                p = self.start(trap + self.LEAVES + 'touch "$OUT/up"; while :; do sleep 0.05; done')
                p.send_signal(sig)
                self.assertEqual(p.wait(20), 7)
                self.assertEqual((self.top / "tidy").read_text(), "tidy\n")
                self.assertFalse(alive(self.pid("pid")))
                self.only_theirs()
                for name in ("up", "tidy"):
                    (self.top / name).unlink()

    def test_a_run_that_ignores_the_stop_is_killed(self):
        p = self.start('trap "" TERM; ' + self.LEAVES + 'touch "$OUT/up"; while :; do sleep 0.05; done')
        p.terminate()
        self.assertEqual(p.wait(box.GRACE + 15), -9)
        self.assertFalse(alive(self.pid("pid")))
        self.only_theirs()

    def test_a_killed_box_still_cleans_up(self):
        """The three processes watch each other: KILL of any leaves nothing. timeout -k and the kernel do that."""
        for which in ("outer", "keeper", "inner"):
            with self.subTest(which):
                p = self.start(self.LEAVES + 'echo $PPID >"$OUT/inner"; echo $$ >"$OUT/run"; touch "$OUT/up"; sleep 300', start_new_session=True)
                if which == "outer":
                    os.killpg(p.pid, signal.SIGKILL)
                else:
                    inner = box.Handle(self.pid("inner"))
                    self.addCleanup(inner.close)
                    keeper = box.Handle(int(box.stat_of(inner.pid)[1]))
                    self.addCleanup(keeper.close)
                    self.assertEqual(box.stat_of(keeper.pid)[1], str(p.pid), "not this box's processes")
                    (keeper if which == "keeper" else inner).send(signal.SIGKILL)
                p.wait(20)
                self.assertTrue(wait_for(lambda: len(list(self.tmp.iterdir())) == 1), list(self.tmp.iterdir()))
                self.assertFalse(alive(self.pid("pid")) or alive(self.pid("run")))
                self.only_theirs()
                (self.top / "up").unlink()

    def test_a_process_that_left_the_tree_and_its_environment_is_ended(self):
        for name, body in {
            "orphan": '(setsid sleep 300 & echo $! >"$OUT/pid")',
            "orphan with an empty environment": '(setsid env -i sleep 300 & echo $! >"$OUT/pid")',
            "deaf to TERM": """(setsid bash -c 'trap "" TERM HUP; while :; do sleep 0.1; done' & echo $! >"$OUT/pid")""",
        }.items():
            with self.subTest(name):
                r = self.box(body)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("ended ", r.stderr)
                self.assertFalse(alive(self.pid("pid")))

    def test_an_orphan_that_ends_is_reaped_while_the_run_goes_on(self):
        """A test that waits for a pid to go would else see a zombie for ever."""
        r = self.box('(sleep 0.1 & echo $! >"$OUT/pid"); for _ in {1..50}; do sleep 0.1; [[ -d /proc/$(<"$OUT/pid") ]] || exit 0; done; exit 1')
        self.assertEqual(r.returncode, 0)

    def test_a_process_of_another_run_stays(self):
        other = subprocess.Popen(["sleep", "300"], env={**self.env, "TEST_BOX": str(self.tmp / "test-box-another")})
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.box("exit 0")
        self.assertIsNone(other.poll())

    def test_two_runs_at_once_leave_each_other_alone(self):
        long = self.start('mktemp >"$OUT/file"; touch "$OUT/up"; read -r _; [[ -e $(<"$OUT/file") ]]', stdin=subprocess.PIPE)
        self.box(self.LEAVES)
        self.assertTrue(Path((self.top / "file").read_text().strip()).exists())
        long.communicate("\n")
        self.assertEqual(long.returncode, 0)
        self.only_theirs()

    def test_a_run_in_a_run_uses_the_outer_box(self):
        inner = f'{sys.executable} -I "{SRC}" bash -c \'echo "$TEST_BOX $TMPDIR"\''
        lines = self.box(f'echo "$TEST_BOX $TMPDIR"; {inner}').stdout.splitlines()
        self.assertEqual((len(lines), lines[0]), (2, lines[1]))

    def test_a_checked_run_in_a_run_is_checked(self):
        inner = f'{sys.executable} -I "{SRC}" --check bash -c \'touch "$TMPDIR/planted"; setsid sleep 302 & echo $! >"$OUT/pid"\''
        r = self.box(f'{inner}; rc=$?; [[ -d $TMPDIR && -z $(ls -A "$TMPDIR") ]] && exit "$rc"; exit 9')
        self.assertEqual((r.returncode, "left in its temporary folder: planted" in r.stderr), (1, True), r.stderr)
        self.assertFalse(alive(self.pid("pid")))
        self.only_theirs()

    def test_a_path_that_is_not_utf8(self):
        odd = os.path.join(os.fsencode(self.tmp), b"od\xffd")
        os.mkdir(odd)
        r = self.box(self.LEAVES + "exit 5", env=self.env | {"TMPDIR": os.fsdecode(odd)})
        self.assertEqual((r.returncode, os.listdir(odd)), (5, []), r.stderr)
        self.assertFalse(alive(self.pid("pid")))

    def test_a_box_that_stays_when_its_cleaner_is_killed_is_named(self):
        r = self.box('rm "$TEST_BOX/.test-box"; setsid sleep 305 & echo $! >"$OUT/pid"; kill -9 $PPID; sleep 5')
        self.assertIn("was not removed: its marker is gone", r.stderr)
        self.assertFalse(alive(self.pid("pid")))

    def test_a_run_that_removed_its_box_and_killed_the_cleaner_leaves_no_process(self):
        self.box('rm -rf "${TEST_BOX:?}"; setsid sleep 306 & echo $! >"$OUT/pid"; kill -9 $PPID; sleep 5')
        self.assertFalse(alive(self.pid("pid")))

    def test_a_killed_cleaners_orphan_without_the_name_is_ended(self):
        # It carries the name until env has started sleep, which takes a Rust env a moment longer.
        self.box('(setsid env -i sleep 310 & echo $! >"$OUT/pid"); until [[ $(cat "/proc/$(<"$OUT/pid")/comm") == sleep ]]; do sleep 0.02; done; kill -9 $PPID; sleep 5')
        self.assertFalse(alive(self.pid("pid")))

    def changed(self, change, *command):
        """box.py run after CHANGE, code that sees it as `box`: for what no command can time."""
        code = "import importlib.util, os, signal, sys, time\nspec = importlib.util.spec_from_file_location('box', sys.argv[1])\n"
        code += "box = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(box)\n" + change + "\nbox.leave(box.run(sys.argv[2:]))"
        quiet = subprocess.DEVNULL
        return subprocess.run([sys.executable, "-I", "-c", code, str(SRC), *command], env=self.env, stdin=quiet, stdout=quiet, stderr=quiet, timeout=60, check=False).returncode

    def test_a_fork_that_fails_leaves_no_folder(self):
        for n in (1, 2, 3):  # the keeper's, the inner one's, COMMAND's
            with self.subTest(n):
                self.assertNotEqual(self.changed(f"""
real, left = os.fork, [{n}]
def fork():
    left[0] -= 1
    if left[0] == 0:
        raise BlockingIOError(11, "no process left")
    return real()
os.fork = fork""", "true"), 0)
                self.only_theirs()

    def test_a_parent_killed_before_its_child_watches_it_is_a_stop(self):
        for n in (1, 2):  # the outer one before the keeper watches, the keeper before the inner one does
            with self.subTest(n):
                self.changed(f"""
real, left = box.adopt, [{n}]
def adopt(parent):
    left[0] -= 1
    if left[0] == 0:
        os.kill(parent, signal.SIGKILL)  # the process that has just forked this one
        while os.getppid() == parent:
            time.sleep(0.01)
    return real(parent)
box.adopt = adopt""", "sleep", "311")
                self.assertTrue(wait_for(lambda: len(list(self.tmp.iterdir())) == 1, 20), "the run went on")

    def test_a_signal_the_caller_ignores_does_not_stop_the_run(self):
        p = subprocess.Popen(
            ["bash", "-c", 'trap "" HUP; exec "$@"', "bash", *self.argv("bash", "-c", 'touch "$OUT/up"; sleep 4; touch "$OUT/end"')],
            env=self.env,
        )
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertTrue(wait_for((self.top / "up").exists), "the run did not start")
        p.send_signal(signal.SIGHUP)
        self.assertEqual((p.wait(30), (self.top / "end").exists()), (0, True))

    def test_the_callers_own_jobs_go_on(self):
        """A shell leaves its jobs to what it becomes. "child" has lost its parent when the box cleans."""
        for how, ours in (("exit 125", 0), ("kill -TERM $$", 0), ("kill -9 $PPID; sleep 5", 1), ('rm "$TEST_BOX/.test-box"; kill -9 $PPID; sleep 5', 1)):
            with self.subTest(how):
                run = f"""setsid sleep 307 & echo $! >"$OUT/ours"; sleep 0.6; {how}""" if ours else f"sleep 0.6; {how}"
                body = f"""sleep 308 & echo $! >"$OUT/job"; (sh -c 'echo $$ >"$OUT/child"; exec sleep 309' & sleep 0.3) &
                    until [ -s "$OUT/child" ]; do sleep 0.02; done; exec "{sys.executable}" -I "{SRC}" bash -c '{run}'"""
                quiet = subprocess.DEVNULL
                subprocess.run(["bash", "-c", body], env=self.env, stdin=quiet, stdout=quiet, stderr=quiet, timeout=60, check=False)
                for name in ("job", "child"):
                    self.assertTrue(alive(self.pid(name)), f"the caller's {name} was ended")
                    os.kill(self.pid(name), signal.SIGKILL)  # this test's own, in this suite's sandbox
                    (self.top / name).unlink()
                if ours:
                    self.assertFalse(alive(self.pid("ours")), "the run's own process was left")

    def test_a_closed_stderr_sends_no_word_of_the_box_to_stdout(self):
        # Not through env: a Rust one, as Ubuntu 26.04 has, opens a closed stderr on /dev/null.
        r = self.box(f'exec 2>&-; unset TEST_BOX; "{sys.executable}" -I "{SRC}" --check bash -c \'echo mine; touch "$TMPDIR/planted"\'')
        self.assertEqual((r.returncode, r.stdout), (1, "mine\n"))

    def test_npm_keeps_no_compile_cache(self):
        self.env.pop("NODE_DISABLE_COMPILE_CACHE", None)  # set when this suite is in a box itself
        self.assertEqual(self.box('echo "$NODE_DISABLE_COMPILE_CACHE"').stdout, "1\n")

    def test_a_name_left_from_a_box_that_is_gone_makes_a_new_one(self):
        for old in ("", "/", "x", str(self.tmp / "gone"), str(self.mine)):
            with self.subTest(old):
                r = self.box('echo "$TEST_BOX"', env=self.env | {"TEST_BOX": old})
                self.assertRegex(r.stdout, rf"^{re.escape(str(self.tmp))}/test-box-\w+\n$")
                self.only_theirs()

    def test_the_command_gets_the_signals_and_files_of_the_caller(self):
        """As it would without a box: stdin, SIGPIPE as asked for, no signal held back."""
        r = self.box('cat; grep -E "^Sig(Blk|Ign)" /proc/$$/status', input="in\n")
        self.assertEqual(r.stdout.split(), ["in", "SigBlk:", "0" * 16, "SigIgn:", "0" * 12 + "1000"])
        r = self.box('grep ^SigIgn /proc/$$/status', "--sigpipe=default")
        self.assertEqual(r.stdout.split()[1], "0" * 16)

    def test_the_command_cannot_reach_the_callers_tmux_server(self):
        env = self.env | {"TMUX": "/x/klepsydra,1,0", "TMUX_PANE": "%1", "TMUX_TMPDIR": "/x"}
        r = self.box('echo "${TMUX-none} ${TMUX_PANE-none}"; [[ $TMUX_TMPDIR == "$TEST_BOX"/* && -d $TMUX_TMPDIR ]]', env=env)
        self.assertEqual((r.returncode, r.stdout), (0, "none none\n"))

    def test_a_number_used_again_between_two_looks_is_let_go(self):
        """A process found by its number may end before it is held, and another get the number."""
        stays, reused = (subprocess.Popen(["sleep", "300"]) for _ in range(2))
        for p in (stays, reused):
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
        looks = [{stays.pid, reused.pid}, {stays.pid}]
        held = box.pinned(lambda: looks.pop(0))
        self.assertEqual([h.pid for h in held], [stays.pid])
        held[0].close()

    def test_a_callers_lock_goes_with_the_run(self):
        """The cleaner outlives a killed box by a moment: it must not hold on to the lock of a run that is gone."""
        lock = self.top / "lock"
        with lock.open("w") as f:
            p = self.start('echo $PPID >"$OUT/inner"; touch "$OUT/up"; sleep 300', pass_fds=[f.fileno()])
            inode = os.fstat(f.fileno()).st_ino

            def held(pid):
                out = []
                for fd in Path(f"/proc/{pid}/fd").iterdir():
                    with contextlib.suppress(FileNotFoundError):  # closed while we look
                        out.append(fd.stat().st_ino)
                return out

            inner = self.pid("inner")
            # The run can say it is up a moment before the cleaners have closed their own copies.
            for cleaner in (inner, int(box.stat_of(inner)[1])):
                self.assertTrue(wait_for(lambda pid=cleaner: inode not in held(pid)), "a cleaner holds the lock")
            p.terminate()


class Removal(Case):
    """The table of what the folder may be when it is time to remove it. Only the one this process made goes."""

    def made(self):
        old = tempfile.tempdir
        tempfile.tempdir = str(self.tmp)
        try:
            return box.Box()
        finally:
            tempfile.tempdir = old

    def test_the_folder_it_made_goes(self):
        b = self.made()
        closed = Path(b.tmp) / "closed/inside"
        closed.mkdir(parents=True)
        (closed / "f").write_text("x")
        (Path(b.tmp) / "out").symlink_to(self.mine)
        closed.chmod(0)
        closed.parent.chmod(0o500)
        self.mine.chmod(0o555)  # a link into it must not open it either
        self.assertIsNone(b.remove())
        self.assertEqual(self.mine.stat().st_mode & 0o777, 0o555)
        self.only_theirs()

    def test_its_path_holds_no_word_of_the_guards_fast_path(self):
        """Else every command a guard test makes goes to the full check, and none tests the fast path."""
        b = self.made()
        self.addCleanup(b.remove)
        words = re.search(r"^  words='\(\^\|\[\^[^]]+\]\)\(([^)]+)\)", (ROOT / "fleet/guard/fleet-guard.sh").read_text(), re.M)
        self.assertIn("t", words[1].split("|"))
        for path in (b.tmp, b.sockets):
            self.assertEqual(set(os.path.relpath(path, self.tmp).split("/")) & set(words[1].split("|")), set())

    def test_any_other_path_is_refused(self):
        keep = self.top / "keep"
        keep.mkdir()
        (keep / "file").write_text("keep")
        marked = self.top / "marked"  # another run's box
        marked.mkdir()
        (marked / box.MARK).write_text("another run's token")
        link = self.top / "link"
        plain = self.top / "plain"
        plain.write_text("x")
        for path, why in (
            ("", "not a path of a box"),
            ("/", "not a path of a box"),
            (".", "not a path of a box"),
            ("t", "not a path of a box"),
            ("/home", "another user's"),
            (str(self.top), "another folder"),
            (str(self.tmp), "another folder"),
            (str(self.mine), "another folder"),
            (str(marked), "another folder"),
            (str(plain), "a link or a file"),
            (str(link), "a link or a file"),
        ):
            with self.subTest(path):
                b = self.made()
                real = b.path
                link.unlink(missing_ok=True)
                link.symlink_to(real)
                b.path = path
                self.assertIn(why, b.remove() or "")
                self.assertTrue((keep / "file").exists() and (self.mine / "file").exists() and marked.exists() and Path(real).exists())
                b.path = real
                self.assertIsNone(b.remove())

    def test_what_took_its_place_is_refused(self):
        def swapped(b):
            os.rename(b.path, b.path + ".old")
            shutil.copytree(b.path + ".old", b.path)  # the marker too

        def linked(b):
            os.rename(b.path, b.path + ".old")
            os.symlink(b.path + ".old", b.path)

        def moved_parent(b):
            os.rename(self.tmp, self.top / "tmp2")
            os.symlink(self.top / "tmp2", self.tmp)

        def unmarked(b):
            (Path(b.path) / box.MARK).unlink()

        def remarked(b):
            (Path(b.path) / box.MARK).write_text("x")

        for change, why in ((swapped, "another folder"), (linked, "a link"), (moved_parent, "above it"), (unmarked, "is gone"), (remarked, "another run's")):
            with self.subTest(change.__name__):
                b = self.made()
                (Path(b.tmp) / "f").write_text("x")
                change(b)
                self.assertIn(why, b.remove() or "")
                self.assertTrue((Path(b.path) / "tmp/f").exists())
                if change is moved_parent:
                    self.tmp.unlink()
                    os.rename(self.top / "tmp2", self.tmp)

    def test_a_folder_gone_already_is_no_trouble(self):
        b = self.made()
        shutil.rmtree(b.path)
        self.assertIsNone(b.remove())
        r = self.box('rm -rf -- "${TEST_BOX:?}"', "--check")
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_a_mount_inside_is_refused(self):
        b = self.made()
        real = Path.read_text
        inside = f"36 35 98:0 / {b.tmp}/m rw - ext4 /dev/x rw\n".replace("box-test ", "box-test\\040")
        self.addCleanup(setattr, Path, "read_text", real)
        Path.read_text = lambda p, *a, **k: inside if str(p) == "/proc/self/mountinfo" else real(p, *a, **k)
        self.assertIn("mounted", b.remove() or "")
        Path.read_text = real
        self.assertIsNone(b.remove())

    def test_no_temporary_folder_of_the_caller_is_taken_for_the_box(self):
        """TMPDIR as a caller may have it: the box is a new folder in it, or in /tmp when it is no folder."""
        link = self.top / "link"
        link.symlink_to(self.tmp)
        for value, parent in ((None, "/tmp"), ("", "/tmp"), (str(self.top / "none"), "/tmp"), (str(self.tmp), self.tmp), (str(link), self.tmp)):
            with self.subTest(value):
                env = {k: v for k, v in self.env.items() if k != "TMPDIR"} | ({} if value is None else {"TMPDIR": value})
                path = Path(self.box('echo "$TEST_BOX"; mktemp >/dev/null', env=env).stdout.strip())
                self.assertEqual((path.parent, path.exists()), (Path(parent), False))
                self.only_theirs()


class Check(Case):
    """What fails in CI. Each planted leftover must be caught, and named."""

    def test_a_tidy_run_passes(self):
        for option in ("--check", "--alone"):
            r = self.box('d=$(mktemp -d); touch "$d/x"; sleep 0.1 & rm -rf -- "${d:?}"', option)
            self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_a_planted_folder_file_or_process_fails(self):
        for body, name in (
            ('mkdir "$TMPDIR/planted"', "planted"),
            ('touch "$TMPDIR/planted"', "planted"),
            ('touch "$TMPDIR/.planted"', ".planted"),
            ("(setsid sleep 301 &)", "sleep 301"),
            ('touch "$TMPDIR/planted"; chmod 000 "$TMPDIR"', "cannot be read"),
        ):
            with self.subTest(body):
                self.assertEqual(self.box(body).returncode, 0, "without --check it is only cleaned up")
                r = self.box(body, "--check")
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertIn(name, r.stderr)
                self.only_theirs()

    def test_the_lock_uv_leaves_is_no_leftover(self):
        for option in ("--check", "--alone"):
            for name, want in (("uv-e73e116fa24186dc.lock", 0), ("uv-e73e116fa24186dc.lock.d", 1), ("my-uv-e73e116fa24186dc.lock", 1)):
                with self.subTest(option + name):
                    self.assertEqual(self.box(f'touch "$TMPDIR/{name}"', option).returncode, want)

    def test_a_planted_file_beside_the_box_fails_alone_only(self):
        body = 'touch "$OUT/tmp/beside"'
        self.assertEqual(self.box(body, "--check").returncode, 0, "another run may have made it")
        (self.tmp / "beside").unlink()
        r = self.box(body, "--alone")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(f"left outside its temporary folder: {self.tmp}/beside", r.stderr)
        self.assertTrue((self.tmp / "beside").exists(), "it is named, never removed")

    def test_a_failed_run_keeps_its_own_status(self):
        self.assertEqual(self.box('touch "$TMPDIR/x"; exit 5', "--check").returncode, 5)


REAL_TMUX = shutil.which("tmux", path="/usr/bin:/bin:/usr/local/bin")
if not REAL_TMUX:  # never skipped: these are the cases that keep a live server safe
    sys.exit("test_box.py: tmux is not installed")


class Tmux(Case):
    """Real tmux servers, each proved to be this test's own before anything may end it."""

    def folder(self):
        path = Path(os.path.realpath(tempfile.mkdtemp(prefix="bx", dir="/tmp")))  # a socket's path has room for 107 bytes
        self.addCleanup(shutil.rmtree, path, ignore_errors=True)
        return path

    def setUp(self):
        super().setUp()
        self.sockets = self.folder()

    def new_session(self, env, *args, pane="sleep 400"):
        """Open a session on whatever server ENV and ARGS lead to. Its pid, its pane's pid, its socket,
        and each process there was before the call (number and start time)."""
        before = {(pid, fields[19]) for pid in box.pids() if (fields := box.stat_of(pid))}
        out = subprocess.run([REAL_TMUX, *args, "new-session", "-dP", "-F", "#{pid} #{pane_pid} #{socket_path}", pane], env=env, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        pid, pane, socket = out.stdout.rstrip("\n").split(" ", 2)
        return int(pid), int(pane), socket, before

    def prove(self, pid, socket, before, folder):
        """A handle on server PID, given only when it started after BEFORE and its socket is in FOLDER."""
        handle = box.Handle(pid)  # held first, so what is read next is about this very process
        try:
            fields = box.stat_of(pid)
            self.assertTrue(fields and (pid, fields[19]) not in before, f"server {pid} ran before this test")
            self.assertIn(folder, Path(os.path.realpath(socket)).parents, f"server {pid} has its socket elsewhere")
            self.assertEqual(Path(f"/proc/{pid}/comm").read_text(), "tmux: server\n")
        except BaseException:
            handle.close()
            raise
        return handle

    def end_later(self, handle):
        self.addCleanup(handle.close)
        self.addCleanup(handle.send, signal.SIGKILL)

    def server(self, *args, folder=None, **kw):
        """A real tmux server of this test's own, ended when the test ends; its pid and its pane's."""
        self.assertFalse({"TMUX", "TMUX_PANE"} & self.env.keys(), "TMUX would lead to the caller's server")
        folder = folder or self.sockets
        pid, pane, socket, before = self.new_session(self.env | {"TMUX_TMPDIR": str(folder)}, *args, **kw)
        self.end_later(self.prove(pid, socket, before, folder))
        child = box.Handle(pane)
        if (box.stat_of(pane) or ["", ""])[1] != str(pid):
            child.close()
            self.fail(f"pane {pane} is no child of server {pid}")
        self.end_later(child)
        return pid, pane


class LiveServer(Tmux):
    """What these tests must never do again (#1182): end the server of the fleet that runs them. A
    stand-in plays that server: its socket is outside the test's folder, and TMUX names it. After a
    change to Case or Tmux run it first, and alone: python3 -I fleet/tests/test_box.py LiveServer"""

    def setUp(self):
        super().setUp()
        self.live = self.folder()
        self.socket = self.live / "klepsydra"
        self.stand_in, _ = self.server("-S", str(self.socket), folder=self.live)
        self.tmux = {"TMUX": f"{self.socket},{self.stand_in},0", "TMUX_PANE": "%0"}

    def sessions(self):
        out = subprocess.run([REAL_TMUX, "-S", str(self.socket), "list-sessions"], env=self.env, capture_output=True, text=True)
        return len(out.stdout.splitlines())

    def test_no_test_starts_with_the_callers_server(self):
        """The case that did it: a server with neither -L nor -S, by a test whose caller sits in a pane."""
        os.environ.update(self.tmux)
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in self.tmux])
        other = Tmux()
        other.setUp()
        try:
            self.assertFalse(self.tmux.keys() & other.env.keys())
            pid, pane = other.server()
            self.assertNotEqual(pid, self.stand_in)
        finally:
            other.doCleanups()
        self.assertTrue(wait_for(lambda: not alive(pid) and not alive(pane)))
        self.assertEqual((alive(self.stand_in), self.sessions()), (True, 1))

    def test_a_server_the_test_did_not_start_is_refused_and_lives(self):
        other = Tmux()
        other.setUp()
        before = len(other._cleanups)
        other.env |= self.tmux
        with self.assertRaises(AssertionError):
            other.server()
        self.assertEqual(self.sessions(), 1, "a session was opened on it")
        pid, _pane, socket, ran = other.new_session(other.env | {"TMUX_TMPDIR": str(other.sockets)})
        self.assertEqual((pid, self.sessions()), (self.stand_in, 2), "TMUX was not taken, so this test shows nothing")
        for what, args in {"both": (ran, other.sockets), "it ran before": (ran, self.live), "its socket": (set(), other.sockets)}.items():
            with self.subTest(what), self.assertRaises(AssertionError):
                other.prove(pid, socket, *args)
        with self.assertRaises(AssertionError, msg="this process is no tmux server"):
            other.prove(os.getpid(), socket, set(), self.live)
        self.assertEqual(len(other._cleanups), before, "something would be ended")
        other.doCleanups()
        time.sleep(0.2)
        self.assertEqual((alive(self.stand_in), self.sessions()), (True, 2))

    def test_a_box_leaves_it_alone(self):
        """Started from a pane of it: the look for lost servers, a bare tmux in the run, and the run's end."""
        r = self.box('[[ -z ${TMUX-} ]] && tmux new-session -d "sleep 300"', env=self.env | self.tmux)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((alive(self.stand_in), self.sessions()), (True, 1))


class LostServers(Tmux):
    """A server is ended only when it is named fleet-test-PID and that PID is gone."""

    def setUp(self):
        super().setUp()
        gone = subprocess.Popen(["true"])
        gone.wait()
        self.gone = gone.pid

    def test_a_server_whose_suite_is_gone_goes_with_its_panes(self):
        pid, pane = self.server("-L", f"fleet-test-{self.gone}")
        r = self.box("exit 0")
        self.assertEqual(r.returncode, 0)
        self.assertIn(f"ended a tmux server whose suite is gone: {pid} {REAL_TMUX} ", r.stderr)
        self.assertTrue(wait_for(lambda: not alive(pid) and not alive(pane)))

    def test_a_pane_that_ignores_the_hangup_goes_too(self):
        _, pane = self.server("-L", f"fleet-test-{self.gone}", pane="trap '' HUP TERM; touch \"$OUT/up\"; while :; do sleep 0.1; done")
        self.assertTrue(wait_for((self.top / "up").exists))
        self.box("exit 0")
        self.assertTrue(wait_for(lambda: not alive(pane)))

    def test_a_server_that_ends_during_the_look_takes_no_other_with_it(self):
        """Its number may be another's by then, and what is below that number is not its panes."""
        pid, _ = self.server("-L", f"fleet-test-{self.gone}")
        other = subprocess.Popen(["sleep", "300"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)

        def reused(_find):
            server = box.Handle(pid)
            server.send(signal.SIGKILL)
            wait_for(lambda: not box.running(server))
            server.close()
            return box.handles([other.pid])

        self.addCleanup(setattr, box, "pinned", box.pinned)
        box.pinned = reused
        box.end_lost_servers()
        time.sleep(0.2)
        self.assertIsNone(other.poll())

    def test_every_other_server_stays(self):
        n = self.gone
        kept = {
            "its suite runs": ("-L", f"fleet-test-{os.getpid()}"),
            "the fleet's own": ("-L", "klepsydra"),
            "another suite's": ("-L", f"kl-test-{n}"),
            "a longer name": ("-L", f"fleet-test-{n}x"),
            "a name before it": ("-L", f"my-fleet-test-{n}"),
            "no number": ("-L", "fleet-test-"),
            "zero": ("-L", "fleet-test-0"),
            "a path": ("-S", str(self.sockets / f"fleet-test-{n}")),
            "a path, and a name": ("-S", str(self.sockets / "s"), "-L", f"fleet-test-{n}"),
            "the default": (),
        }
        up = {what: self.server(*args)[0] for what, args in kept.items()}
        self.box("exit 0")
        self.assertEqual({w: alive(p) for w, p in up.items()}, dict.fromkeys(kept, True))

    def test_the_name_is_read_from_the_options_only(self):
        n = f"fleet-test-{self.gone}".encode()
        read = box.socket_name
        for argv in ([b"tmux", b"-L", n], [b"/usr/bin/tmux", b"-L" + n, b"new"], [b"tmux", b"-2uL", n], [b"tmux", b"-f", b"x", b"-L", n, b"new", b""]):
            self.assertEqual(read(argv), n.decode(), argv)
        for argv in ([], [b""], [b"bash", b"-L", n], [b"tmux", b"new", b"-L", n], [b"tmux", b"--", b"-L", n], [b"tmux", b"-Z", b"-L", n], [b"tmux", b"-L"],
                     [b"tmux", b"-f", b"-L", n], [b"tmux", b"-S", b"x", b"-L", n]):
            self.assertIsNone(read(argv), argv)

    def test_a_number_used_again_is_not_the_suite(self):
        """The suite is gone, and its number belongs to a process that started after the server."""
        pid, _ = self.server("-L", f"fleet-test-{self.gone}")
        real = box.stat_of
        self.addCleanup(setattr, box, "stat_of", real)
        later = [*real(pid)]
        for started, lost in ((int(later[19]) + 1, True), (int(later[19]) - 1, False)):
            later[19] = str(started)
            box.stat_of = lambda p: later if p == self.gone else real(p)
            self.assertEqual(box.lost_server(pid), lost, started)

    def test_a_server_of_another_process_namespace_stays(self):
        """There its suite may run under that very number."""
        pid, _ = self.server("-L", f"fleet-test-{self.gone}")
        self.assertTrue(box.lost_server(pid))
        real = os.stat
        self.addCleanup(setattr, box.os, "stat", real)
        box.os.stat = lambda p, *a, **k: real("/proc/self/ns/mnt" if p == f"/proc/{pid}/ns/pid" else p, *a, **k)
        self.assertFalse(box.lost_server(pid))

    def test_a_process_that_only_looks_like_one_stays(self):
        p = subprocess.Popen(["tmux", "-L", f"fleet-test-{self.gone}"], executable=shutil.which("sleep"), stderr=subprocess.DEVNULL)
        p.wait()  # sleep refuses the options: what counts is the check of its name, asked of this process
        fake = subprocess.Popen(["bash", "-c", f'exec -a tmux python3 -c "import time; time.sleep(60)" -L fleet-test-{self.gone}'])
        self.addCleanup(fake.wait)
        self.addCleanup(fake.kill)
        self.box("exit 0")
        self.assertIsNone(fake.poll())


class Wired(unittest.TestCase):
    """Each place that starts suites uses it."""

    def test_every_ci_job_that_runs_suites_has_the_box_as_its_shell(self):
        text = (ROOT / ".github/workflows/ci.yml").read_text()
        jobs = dict(re.findall(r"^  ([a-z][a-z-]*):\n((?:(?:    .*)?\n|  #.*\n)+)", text.split("\njobs:\n", 1)[1], re.M))
        self.assertGreater(len(jobs), 12)
        shell = "        shell: bash fleet/tests/box.sh {0}\n"
        without = {name for name, body in jobs.items() if shell not in body}
        # They run no suite, or (rust, root-helpers) one that is not this repository's shell or Python:
        # Rust's, on two systems, and root's, on a machine thrown away.
        self.assertEqual(without, {"shards", "browser", "root-helpers", "gate", "rust"})
        for name in jobs.keys() - without:
            for step in jobs[name].split("\n      - ")[1:]:
                if "shell: bash" in step:
                    self.assertRegex(step, r"^name: (Set Git's default branch name|Is this shard needed)\n", name)

    def test_a_ci_step_is_checked_in_a_box(self):
        with tempfile.TemporaryDirectory() as d:
            step = Path(d) / "step.sh"
            for body, want in (("true", 0), ("false; true", 1), ('touch "$TMPDIR/planted"', 1), ('[[ $TMPDIR == "$TEST_BOX"/* ]]', 0)):
                step.write_text(body)
                self.assertEqual(subprocess.run(["bash", str(HERE / "box.sh"), str(step)], capture_output=True).returncode, want, body)

    def test_shellcheck_reads_the_steps_of_every_workflow(self):
        """actionlint gives it only the blocks whose shell is named bash or sh, and says nothing of the others."""
        shells = [s for f in (ROOT / ".github/workflows").glob("*.yml") for s in re.findall(r"^\s+(?:- )?shell: (.*)$", f.read_text(), re.M)]
        self.assertGreater(len(shells), 10)
        self.assertEqual([s for s in shells if not re.match(r"(bash|sh|pwsh)\b", s)], [])

    def test_the_gate_and_the_make_targets_use_it(self):
        self.assertIn('"tests/box.py", top), "--check", "bash", "-c", cmd]', (ROOT / "fleet/ci_gate.py").read_text())
        for target in ("test-guard", "test-shellcheck"):
            out = subprocess.run(["make", "-n", "--no-print-directory", target], cwd=ROOT, capture_output=True, text=True).stdout
            self.assertIn("fleet/tests/box.py bash ", out, target)


# By the class whose tests catch it: (what breaks, the text, its replacement)
MUTANTS = {
    "LostServers": [
        ("any name of a server", "LOST.fullmatch", "LOST.search"),
        ("a server of a suite that runs", "return suite is None or ", "return True or "),
        ("a number used again", "int(suite[19]) > int(server[19])", "False"),
        ("another process namespace", 'if os.stat(f"/proc/{pid}/ns/pid").st_ino != os.stat("/proc/self/ns/pid").st_ino:', "if False:"),
        ("a process that is no server", '.strip() != "tmux: server"', '.strip() == ""'),
        ("a socket by its path", '            if flag == "S":\n                return None', '            if flag == "S":\n                continue'),
        ("panes of a lost server", "panes = pinned(lambda: below(pid))", "panes = []"),
        ("a server that ended meanwhile", "if not running(server):", "if False:"),
    ],
    "Ends": [
        ("a number used again between two looks", "return [h for h in held if h.pid in still]", "return held"),
        ("the caller's tmux server", 'if k not in ("TMUX", "TMUX_PANE")}', "}"),
        ("the caller's tmux folder", '"TMUX_TMPDIR": box.sockets, ', ""),
        ("npm's cache", '"NODE_DISABLE_COMPILE_CACHE": "1", ', ""),
        ("a check in a box", "if current() is not None and not (check or alone):", "if current() is not None:"),
        ("a path that is not UTF-8", 'os.fsencode(f"{VAR}={self.path}")', 'f"{VAR}={self.path}".encode()'),
        ("a closed stderr", "    if sys.stderr is None:", "    if False:"),
        ("orphans", "    prctl(PR_SET_CHILD_SUBREAPER, 1)", "    pass"),
        ("a killed box", "prctl(PR_SET_PDEATHSIG, signal.SIGTERM)", "pass"),
        ("a killed cleaner", "    if silent or (os.path.lexists(box.path) and box.why_not() is None):", "    if False:"),
        ("a killed cleaner that says nothing", "if silent or (os.path.lexists(box.path) and box.why_not() is None):", "if os.path.lexists(box.path) and box.why_not() is None:"),
        ("the keeper keeps the lock", "        inner = child(lambda: supervised(me))\n    let_go()", "        inner = child(lambda: supervised(me))"),
        ("a killed cleaner's orphans", "    stopped = adopt(outer)", "    stopped = adopt(outer)\n    prctl(PR_SET_CHILD_SUBREAPER, 0)"),
        ("a caller gone at once", "    if stopped:\n        os.kill(me, signal.SIGTERM)", "    if False:\n        pass"),
        ("a keeper gone at once", "    if stopped:\n        os.kill(os.getpid(), signal.SIGTERM)", "    if False:\n        pass"),
        ("a signal the caller ignores", "if got in STOPS and got not in ignored:", "if got in STOPS:"),
        ("a fork that fails", "        except OSError:\n            self.remove()", "        except OSError:"),
        ("the caller's own jobs", "    return relay(keeper, ignored)", "    return (relay(keeper, ignored), box.close(0))[0]"),
        ("a killed cleaner whose folder is gone", "if silent or (os.path.lexists(box.path) and box.why_not() is None):", "if os.path.lexists(box.path):"),
        ("its own session", "    os.setsid()  #", "    pass  #"),
        ("deaf processes", "        h.send(signal.SIGKILL)", "        pass"),
        ("a deaf run", "os.killpg(pid, signal.SIGKILL)", "pass"),
        ("the stop passed on", "os.killpg(pid, got.si_signo)", "pass"),
        ("a caller's lock", "if int(fd) > 2:", "if False:"),
        ("SIGPIPE", "signal.signal(signal.SIGPIPE, sigpipe)  # Python", "pass  # Python"),
        ("held signals", "signal.pthread_sigmask(signal.SIG_SETMASK, mask)", "pass"),
        ("a stale name", '(Path(name) / MARK).is_file() else None', "True else None"),
    ],
    "Removal": [
        ("the root folder", "if not path or not os.path.isabs(path) or os.path.dirname(path) == path:", "if False:"),
        ("a link in its place", "if not stat.S_ISDIR(now.st_mode):", "if False:"),
        ("another user's", "if now.st_uid != os.getuid():", "if False:"),
        ("another folder in its place", "if (now.st_dev, now.st_ino) != self.id:", "if False:"),
        ("a link above it", "if os.path.realpath(path) != path:", "if False:"),
        ("another run's marker", "read_text() != self.token:", 'read_text() == "":'),
        ("no marker", '            return "its marker is gone"', "            pass"),
        ("a mount inside", 'm.split()[4].startswith(inside + "/")', "False"),
        ("a mount under a path with a space", '.replace(" ", "\\\\040")', ""),
        ("a closed folder", "os.chmod(entry, 0o700)", "pass"),
        ("a link opened", "stat.S_ISDIR(mode := os.lstat(entry).st_mode)", "stat.S_ISDIR(mode := os.stat(entry).st_mode)"),
    ],
    "Check": [
        ("a file left", "if check and (ran or files or beside or not clean):", "if check and (ran or beside or not clean):"),
        ("a folder that cannot be read", 'files = [f"what it holds', 'files = [] and [f"what it holds'),
        ("a process left", "if check and (ran or files or beside or not clean):", "if check and (files or beside or not clean):"),
        ("a file beside", "if check and (ran or files or beside or not clean):", "if check and (ran or files or not clean):"),
        ("the status of a failed run", "    if status != 0:\n        return status", "    if False:\n        return status"),
        ("any file taken for uv's lock", r'r"uv-[0-9a-f]{16}\.lock"', '".*"'),
    ],
}


def mutate():
    """Caught is a mutant the tests ran against and failed on: a run that could not start proves nothing."""
    source = SRC.read_text()
    with tempfile.TemporaryDirectory(prefix="box-mutant-") as d:

        def failed(n, text, *tests):
            copy = Path(d) / f"box{n}.py"
            # Short, for the mutants that wait it out; a loaded PC needs over 1 s to run a stopped run's trap.
            copy.write_text(text.replace("GRACE = 10.0", "GRACE = 2.0").replace("SETTLE = 2.0", "SETTLE = 1.0"))
            r = subprocess.run([sys.executable, "-I", __file__, "-f", *tests], env=os.environ | {"BOX_SRC": str(copy)}, capture_output=True, text=True, timeout=600)
            if r.returncode != 0 and "\nFAILED (" not in r.stderr:
                raise RuntimeError(f"the tests did not run: {r.stderr[-2000:]}")
            if r.returncode and text == source:
                sys.exit(f"the tests fail with no mutant:\n{r.stderr[-3000:]}")
            return r.returncode != 0

        mutants = [(tests, m) for tests, those in MUTANTS.items() for m in those]
        failed("", source)

        def one(job):
            n, (tests, (what, old, new)) = job
            if source.count(old) != 1:
                return f"{what}: its text is there {source.count(old)} times"
            caught = failed(n, source.replace(old, new), tests)
            print(f"  {'ok  ' if caught else 'FAIL'} {what}", flush=True)
            return None if caught else f"{what}: no test fails"

        with ThreadPoolExecutor(4) as pool:  # each in a sandbox of its own; most of a run is waiting
            survived = [s for s in pool.map(one, enumerate(mutants)) if s]
    print(f"{len(mutants)} mutants, {len(survived)} survived")
    for s in survived:
        print(f"  {s}", file=sys.stderr)
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(mutate()) if "--mutate" in sys.argv else unittest.main()
