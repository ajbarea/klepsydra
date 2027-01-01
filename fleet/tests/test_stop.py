"""`fleet stop --all`, `fleet start` and the check each program that starts or wakes an agent makes, with real
tmux servers and stand-in agents.
Run: python3 -I fleet/tests/test_stop.py [CLASS[.TEST]] [--mutate]   (--mutate breaks each guard in turn)

The command under test ends processes, so the file runs only in the sandbox of sandbox.py: /tmp holds no socket
and /proc no process of the live fleet, the user's systemd cannot be reached, the real home is read-only."""

import contextlib
import fcntl
import json
import os
import pty
import re
import resource
import shlex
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
SRC = Path(os.environ.get("STOP_SRC", ROOT))  # a mutant's copy of fleet/ and hooks/
MUTATE = __name__ == "__main__" and "--mutate" in sys.argv  # starts this file once a mutant, and no test itself
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import sandbox  # noqa: E402

if not MUTATE:
    sandbox.contain(__file__, __name__ == "__main__", ROOT, SRC, hidden=("/mnt",), read_only=(Path.home(),))

TMUX = shutil.which("tmux")
BOOT = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
SIDS = [f"aaaaaaaa-0000-4000-8000-00000000000{n}" for n in range(8)]
SAID = "the fleet is stopped since "


def wait_for(what, seconds=15.0):
    until = time.monotonic() + seconds
    while not (got := what()) and time.monotonic() < until:
        time.sleep(0.02)
    return got


def stat_of(pid):
    return Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()


def running(pid):
    try:
        return stat_of(pid)[0] not in "ZX"
    except OSError:
        return False


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return str(path)


class Case(unittest.TestCase):
    """A fleet of the test's own: its state folder, its tmux server, and a systemd that is a script."""

    def setUp(self):
        self.assertEqual(Path("/proc/1/comm").read_text(), "bwrap\n")
        tmp = tempfile.TemporaryDirectory(prefix="st-", dir="/tmp")  # a socket's path has room for 107 bytes
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.addCleanup(lambda: [os.chmod(d, 0o755) for d in (self.top, self.state) if d.exists()])
        self.home, self.state, self.app = self.top / "home", self.top / "state", self.top / "app"
        for folder in (self.home / ".claude", self.state, self.app / "fleet", self.app / "history", self.top / "sockets", self.top / "units", self.top / "repo", self.top / "tmp"):
            folder.mkdir(parents=True)
        self.stop_file, self.starts, self.log_f = self.state / "stopped", self.top / "starts", self.top / "fleet.log"
        # A scope is a file with the pids in it; each call is on record.
        systemctl = script(
            self.top / "bin/systemctl",
            f"""#!/bin/bash
echo "$*" >>{self.top}/systemctl
[[ $1 == --user ]] && shift
verb=$1; shift
if [[ $verb == list-units ]]; then
  cd {self.top}/units || exit
  for u in *.scope; do
    [[ -f $u ]] && for p in $(cat $u); do grep -qv ') Z ' /proc/$p/stat 2>/dev/null && {{ echo "$u loaded active running x"; break; }}; done
  done
  exit 0
fi
for u in "$@"; do
  [[ $u == *.scope && -f {self.top}/units/$u ]] || continue
  [[ $verb != stop ]] || touch {self.top}/units/$u.stopping
  for p in $(cat {self.top}/units/$u); do
    case $verb in
      show) grep -qv ') Z ' /proc/$p/stat 2>/dev/null && {{ [[ -e {self.top}/units/$u.stopping ]] && echo deactivating || echo active; exit; }} ;;
      stop) kill -TERM $p 2>/dev/null ;;
      kill) kill -KILL $p 2>/dev/null ;;
    esac
  done
done
[[ $verb != show ]] || echo inactive
""",
        )
        keep = ("PATH", "LANG", "LC_ALL", "TZ", "USER", "LOGNAME", "SHELL")
        self.env = {k: v for k, v in os.environ.items() if k in keep} | {
            "HOME": str(self.home),
            "TERM": "xterm-256color",
            "TMPDIR": str(self.top / "tmp"),
            "TMUX_TMPDIR": str(self.top / "sockets"),
            "FLEET_STATE": str(self.state),
            "FLEET_SOCK": "stop-test",
            "KLEPSYDRA_DIR": str(self.app),
            "FLEET_BRIEFING": str(self.top / "briefing"),
            "FLEET_LOG": str(self.log_f),
            "FLEET_SYSTEMCTL": systemctl,
            "FLEET_SYSTEMD_RUN": "/bin/false",
            "FLEET_SCOPE": "0",
            "FLEET_STOP_WAIT_S": "2",
            "FLEET_STOP_SETTLE_S": "0",
            "FLEET_MIN_AVAIL_MB": "1",
            "FLEET_ACCOUNTS": str(self.home / ".claude"),
            "FLEET_PRS": "0",
            "FLEET_VOICES": "0",
            "FLEET_BROWSERS": "0",
        }
        self.addCleanup(self.end_server)

    def reap(self, child):
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)

    def end_server(self):
        if (self.top / "sockets").exists():
            self.tmux("kill-server", check=False)
        for pid in map(int, filter(str.isdigit, os.listdir("/proc"))):
            with contextlib.suppress(OSError):
                if str(self.top).encode() in Path(f"/proc/{pid}/environ").read_bytes() and pid != os.getpid():
                    os.kill(pid, signal.SIGKILL)

    def tmux(self, *args, check=True, sock="stop-test"):
        env = {k: v for k, v in self.env.items() if k not in ("FLEET_STATE", "FLEET_SOCK")}
        out = subprocess.run([TMUX, "-L", sock, *args], env=env, capture_output=True, text=True)
        if check:
            self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.rstrip("\n")

    def window(self, command, name="w", session="fleet", sock="stop-test"):
        """A window of the fleet's session, which its first one starts on the installed conf: (pane, pid)."""
        conf = self.top / "tmux.conf"
        if not conf.exists():
            conf.write_text(f"set -g remain-on-exit failed\nset-hook -g pane-died 'run-shell -b \"echo #{{hook_pane}} >>{self.top}/died\"'\n")
        if self.tmux("list-sessions", "-F", "#{session_name}", check=False, sock=sock).splitlines().count(session):
            args = ["new-window", "-d", "-t", f"={session}:"]
        else:
            args = ["-f", str(conf), "new-session", "-d", "-s", session]
        pane, pid = self.tmux(*args, "-P", "-F", "#{pane_id} #{pane_pid}", "-n", name, "-c", str(self.top), command, sock=sock).split()
        return pane, int(pid)

    def claude(self, name, sid, first="", run="sleep 1000", how=""):
        """A command line as launch.sh's: NAME's Claude Code, after the shell line FIRST."""
        inner = f"{first + '; ' if first else ''}exec -a claude {run}"
        return f"env {f'KLEPSYDRA_AGENT={name} KLEPSYDRA_SESSION={sid} ' if name else ''}TRACEPARENT=x {how}bash -c {shlex.quote(inner)}"

    def agent(self, name, n, first="", **kw):
        pane, pid = self.window(self.claude(name, SIDS[n], first, **kw), name)
        self.assertTrue(wait_for(lambda: Path(f"/proc/{pid}/cmdline").read_bytes().startswith(b"claude\0")), "the stand-in did not start")
        if name == "heph":
            (self.state / "orchestrator.pane").write_text(pane + "\n")
            (self.state / "orchestrator.session").write_text(SIDS[n] + "\n")
        else:
            with (self.state / "panes.tsv").open("a") as f:
                f.write(f"{pane}\t{name}\t{self.brief(name)}\t{SIDS[n]}\t{self.top}\t\n")
        return pane, pid

    def brief(self, name):
        path = self.top / f"{name}.src"
        path.write_text(f"brief of {name}\n")
        return path

    def session(self, sid, pane, pid, start=None, ended=None):
        card = {"v": 1, "session_id": sid, "started_at": int(time.time()), "state": "done", "ended": ended, "host": {"boot": BOOT}}
        card |= {"claude": {"pid": pid, "start": start or int(stat_of(pid)[19])}, "tmux": {"pane": pane, "socket": f"{self.top}/sockets/tmux-{os.getuid()}/stop-test"}}
        (self.app / "fleet" / f"{sid}.json").write_text(json.dumps(card))

    def fleet(self, *args, script="stop.sh", timeout=90, before="", **env):
        """A command of the fleet, as typed in a terminal; BEFORE is a shell line that runs first."""
        argv = ["bash", str(SRC / "fleet" / script), *args]
        if before:
            argv = ["bash", "-c", f'{before}; exec "$@"', "x", *argv]
        return subprocess.run(argv, env=self.env | env, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, cwd=self.top)

    def stop(self, *args, **kw):
        return self.fleet("stop", "--all", *args, **kw)

    def halt(self, why="a test", by="a test"):
        self.stop_file.write_text(f"{int(time.time())}\t{by}\t{why}\n")

    def assertStopped(self, r):
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1][:20]), (0, "the fleet is stopped"), r)

    def panes(self):
        return self.tmux("list-panes", "-a", "-F", "#{pane_id}", check=False).split()


class Stop(Case):
    """What fleet stop --all ends, and what it leaves."""

    def headless(self, name="job", first="", state="running", unit=None, runner=True):
        """A headless job as headless.sh records it, with a stand-in for its runner."""
        folder = self.state / "headless" / name
        folder.mkdir(parents=True)
        (folder / "job.json").write_text(json.dumps({"name": name, "state": state, "started_epoch": int(time.time()), "worktree": str(self.top)} | ({"unit": unit} if unit else {})))
        if not runner:
            return None
        inner = f"{first + '; ' if first else ''}sleep 1000 & wait; sleep 1000"
        p = subprocess.Popen(["setsid", "bash", "-c", inner, "headless.sh", "--run", name, "x"], env=self.env, stdin=subprocess.DEVNULL)
        # Its command line reads as the runner's: "headless.sh --run NAME ".
        self.reap(p)
        (folder / "pid").write_text(f"{p.pid}\n")
        return p.pid

    def delegate(self, ident="0101-120000-abcd", unit="", first=""):
        folder = self.state / "delegate" / ident
        folder.mkdir(parents=True)
        p = subprocess.Popen(["bash", "-c", f"{first + '; ' if first else ''}sleep 1000; :"], env=self.env, stdin=subprocess.DEVNULL)
        self.reap(p)
        (folder / "meta.json").write_text(json.dumps({"runner": str(p.pid), "runner_start": stat_of(p.pid)[19], "unit": unit, "status": "running"}))
        return p.pid

    def test_it_ends_every_agent_of_the_fleet_and_no_other_window(self):
        order = self.top / "order"
        # The worker takes a while to go, and the orchestrator's turn comes only after that.
        mark = f"trap 'test -e {self.stop_file} && {{ [[ NAME == heph ]] || sleep 0.7; echo NAME >>{order}; }}; exit 1' TERM; while :; do sleep 0.1; done"
        # A shell named claude can trap the signal: it says that it came, and whether the file was there.
        said = {n: f"exec -a claude bash -c {shlex.quote(mark.replace('NAME', n))}; :" for n in ("w1", "heph")}
        worker, worker_pid = self.agent("w1", 1, said["w1"])
        orch, orch_pid = self.agent("heph", 0, said["heph"])
        headless, delegate = self.headless(), self.delegate()
        (self.state / "delegate/0101-130000-beef").mkdir()
        (self.state / "delegate/0101-130000-beef/meta.json").write_text("{}")
        lane, lane_pid = self.window("env FLEET_DEFAULT_CONFIG=x bash /x/delegate.sh __engine sleep 1000; sleep 1000", "eng-agy-0101-130000-beef", "engines")
        mine = [
            self.window("sleep 1000"),
            self.window(self.claude("", ""), "mine"),
            self.window(f"sleep 1000; grep 'KLEPSYDRA_AGENT=w9 KLEPSYDRA_SESSION={SIDS[7]}' x", "grep"),
            self.window("sleep 1000; : /delegate.sh __engine ", "eng-agy-0101-999999-beef"),
        ]
        rows = (self.state / "panes.tsv").read_text()
        r = self.stop("AJ", "goes", "out")
        self.assertStopped(r)
        for pid in (worker_pid, orch_pid, headless, delegate, lane_pid):
            self.assertFalse(running(pid), r.stdout)
        self.assertEqual(sorted(self.panes()), sorted(p for p, _ in mine))
        for pane, pid in mine:
            self.assertTrue(running(pid), pane)
            self.assertIn(pane, r.stdout.split("left as they are")[1])
        self.assertEqual(order.read_text().split(), ["w1", "heph"], "the file first, and he last")
        for what in (f"worker w1 ({worker}, pid {worker_pid})", "headless job", "delegate 0101-120000-abcd", f"delegate 0101-130000-beef ({lane}", f"orchestrator ({orch}"):
            self.assertIn(f"ending: {what}", r.stdout)
        # No pane stays to look like a crash, and nothing is deleted.
        self.assertFalse((self.top / "died").exists())
        self.assertEqual((self.state / "panes.tsv").read_text(), rows)
        self.assertTrue((self.top / "w1.src").exists() and (self.state / "headless/job/job.json").exists())
        at, by, why = self.stop_file.read_text().rstrip("\n").split("\t")
        self.assertLess(abs(time.time() - int(at)), 60)
        self.assertEqual((by.endswith(" in a terminal"), why), (True, "AJ goes out"))
        self.assertStopped(self.stop("again"))
        self.assertTrue(self.stop_file.read_text().endswith("\tAJ goes out\n"), "the first stop's words stay")

    def test_an_agent_that_ignores_the_signal_is_killed_with_what_it_started(self):
        child = self.top / "child"
        first = f"trap '' TERM HUP; (trap '' TERM HUP; exec sleep 1000) & echo $! >{child}"
        _, pid = self.agent("deaf", 1, first)
        job = self.headless(first="trap '' TERM")
        delegate = self.delegate(first="trap '' TERM")
        r = self.stop()
        self.assertStopped(r)
        self.assertEqual([p for p in (pid, int(child.read_text()), job, delegate) if running(p)], [])

    def test_scopes_are_stopped_by_name_and_only_those_on_record(self):
        out = subprocess.Popen(["sleep", "1000"], env=self.env)  # an engine in its scope, not below its runner
        stranger = subprocess.Popen(["sleep", "1000"], env=self.env)
        for p in (out, stranger):
            self.reap(p)
        (self.top / "units/fleet-delegate-0101-120000-abcd-7.scope").write_text(str(out.pid))
        (self.top / "units/fleet-other-7.scope").write_text(str(stranger.pid))
        self.delegate(unit="fleet-delegate-0101-120000-abcd-7", first=f"while grep -qv ') Z ' /proc/{out.pid}/stat 2>/dev/null; do sleep 0.1; done; exit")
        # A runner that was killed outright leaves its scope; a record may name anything.
        left = subprocess.Popen(["sleep", "1000"], env=self.env)
        self.reap(left)
        (self.top / "units/fleet-headless-dead-7.scope").write_text(str(left.pid))
        self.headless("dead", unit="fleet-headless-dead-7", runner=False)
        (self.state / "headless/dead/pid").write_text("999999\n")
        self.headless("odd", unit="fleet-other-7", runner=False)
        (self.state / "headless/odd/pid").write_text("999999\n")
        r = self.stop()
        self.assertStopped(r)
        self.assertIsNotNone(wait_for(lambda: out.poll() is not None and left.poll() is not None))
        self.assertTrue(running(stranger.pid))
        calls = (self.top / "systemctl").read_text()
        self.assertRegex(calls, r"--user stop --no-block .*fleet-delegate-0101-120000-abcd-7\.scope")
        self.assertNotIn("--signal=KILL", calls, "the delegate's own script had the time to write its end")
        self.assertNotIn("fleet-other", calls)
        # These processes are in the scope of whoever runs the tests, which is no business of the command's.
        self.assertEqual(set(re.findall(r"\S+\.scope", calls)), {"fleet-delegate-0101-120000-abcd-7.scope", "fleet-headless-dead-7.scope"})

    def test_a_process_names_only_its_own_agents_scope(self):
        """A test's panes sit in the scope of the agent that runs the test."""
        code = (SRC / "fleet/stop.sh").read_text()
        code = code[code.index("scopes_of() {") :]
        code = code[: code.index("\n}\n") + 3]
        fake = "TREE=(1:1 2:1 3:1 4:1 5:1); n=(x fleet-w1-17.scope fleet-w1-b-17.scope fleet-headless-w1-17.scope fleet-w1-17.service session-3.scope); proc_cgroup() { echo /user.slice/${n[$1]}; }; "
        r = subprocess.run(["bash", "-uc", f"{fake}{code}scopes_of w1"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.stdout, "fleet-w1-17.scope\n", r.stderr)

    def test_a_window_that_only_names_an_agent_stays(self):
        """Its start command has the agent's variables, its processes do not have them."""
        notes = [
            self.window(f"sleep 1000; : notes on KLEPSYDRA_AGENT=w9 KLEPSYDRA_SESSION={SIDS[7]} here", "mine"),
            # Here they are words of the process's own command line.
            self.window(f"bash -c 'sleep 1000; :' x KLEPSYDRA_AGENT=w9 KLEPSYDRA_SESSION={SIDS[7]} here", "words"),
        ]
        _, worker = self.agent("w1", 1)
        r = self.stop()
        self.assertStopped(r)
        self.assertEqual(([running(pid) for _, pid in notes], running(worker)), ([True, True], False), r.stdout)
        for pane, _ in notes:
            self.assertIn(pane, r.stdout.split("left as they are")[1])

    def test_a_window_that_names_one_agent_and_has_the_names_of_another_stays(self):
        """A server that an agent's shell started gives every window that agent's variables."""
        bare, self.env = self.env, self.env | {"KLEPSYDRA_AGENT": "heph", "KLEPSYDRA_SESSION": SIDS[0]}
        _, pid = self.window(f"sleep 1000; : KLEPSYDRA_AGENT=w9 KLEPSYDRA_SESSION={SIDS[7]} x", "mine")
        self.env = bare
        self.assertIn(f"KLEPSYDRA_SESSION={SIDS[0]}", Path(f"/proc/{pid}/environ").read_text())
        r = self.stop()
        self.assertStopped(r)
        self.assertTrue(running(pid), r.stdout)

    def test_a_window_whose_environment_does_not_read_is_left_and_named(self):
        closed = "import ctypes, time; ctypes.CDLL(None).prctl(4, 0); open('closed', 'w'); time.sleep(1000)"  # PR_SET_DUMPABLE
        pane, pid = self.window(f"{sys.executable} -I -c {shlex.quote(closed)} KLEPSYDRA_AGENT=w9 KLEPSYDRA_SESSION={SIDS[7]} x", "mine")
        self.assertTrue(wait_for((self.top / "closed").exists))
        with self.assertRaises(PermissionError):
            Path(f"/proc/{pid}/environ").read_bytes()
        _, worker = self.agent("w1", 1)
        for args in (("--dry-run",), ()):
            with self.subTest(args):
                r = self.stop(*args, FLEET_STOP_PASSES="2")
                self.assertEqual((r.returncode, running(pid)), (1, True), r)
                self.assertIn(f"{pane} was left: its start command names agent w9, but the environment of process {pid} in it does not read", r.stderr)
                self.assertNotIn("the fleet is stopped", r.stdout)
        self.assertFalse(running(worker))

    def test_an_agent_on_its_way_is_one(self):
        """Its window is open, and no process has its variables yet: systemd-run has not made its scope, or its shell
        has not read its line."""
        slow = script(self.top / "bin/slow-run", "#!/bin/bash\nsleep 1000\n")
        floor = "bash -c 'exec \"$@\"' fleet-oom"
        _, pid = self.window(f"{slow} --user --scope -- {floor} env A=1 KLEPSYDRA_AGENT=w1 KLEPSYDRA_SESSION={SIDS[1]} TRACEPARENT=x sleep 1000", "w1")
        late = self.top / "late"
        _, shell = self.window(f"sleep 1.5; echo >{late}; env KLEPSYDRA_AGENT=w2 KLEPSYDRA_SESSION={SIDS[2]} TRACEPARENT=x sleep 1000", "w2")
        r = self.stop()
        self.assertStopped(r)
        self.assertEqual((running(pid), running(shell), late.exists()), (False, False, True), r.stdout)
        self.assertIn("ending: worker w1", r.stdout)
        self.assertIn("ending: worker w2", r.stdout)

    def launched(self, name, n, first=""):
        """An agent with its session id on its command line, as launch.sh gives it."""
        return self.agent(name, n, first, run=f"bash -c 'sleep 1000; :' x --session-id {SIDS[n]}")

    def test_agents_that_outlive_their_tmux_server_end_too(self):
        """The records do not decide: he ran /clear, and the registry is gone."""
        pids = [self.launched(name, n, "trap '' HUP")[1] for n, name in enumerate(("heph", "w1"))]
        self.session(SIDS[5], "%0", pids[0])
        (self.state / "orchestrator.session").write_text(SIDS[5] + "\n")
        (self.state / "panes.tsv").unlink()
        server = int(self.tmux("display-message", "-p", "#{pid}"))
        os.kill(server, signal.SIGKILL)
        self.assertTrue(wait_for(lambda: not running(server)))
        self.assertEqual([running(p) for p in pids], [True, True])
        r = self.stop("--dry-run")
        self.assertEqual((r.returncode, r.stderr), (0, ""), r)
        for said in (f"orchestrator (pid {pids[0]})", f"worker w1 (pid {pids[1]})"):
            self.assertEqual(r.stdout.count(said), 1, r.stdout)
        r = self.stop()
        self.assertStopped(r)
        self.assertEqual([running(p) for p in pids], [False, False], r.stdout)
        self.assertRegex(r.stdout, "(?s)ending: worker w1.*ending: orchestrator")

    def test_an_agent_in_its_pane_is_named_once(self):
        """Its pane names it, its process does, and its session is on record."""
        pids = []
        for n, name in enumerate(("heph", "w1")):
            pane, pid = self.launched(name, n)
            self.session(SIDS[n], pane, pid)
            pids.append(pid)
        r = self.stop("--dry-run")
        self.assertEqual((r.returncode, r.stderr, [r.stdout.count(f"pid {p}") for p in pids]), (0, "", [1, 1]), r)

    def test_the_orchestrator_goes_last_without_a_server_too(self):
        """Known by the session on record, as a worker who took over, or by his name alone."""
        for what, name, n, other in (("a worker who took over", "w1", 1, "w2"), ("his name alone", "heph", 0, "w1")):
            with self.subTest(what):
                pane, his = self.launched(name, n, "trap '' HUP")
                _, worker = self.launched(other, 2, "trap '' HUP")
                (self.state / "orchestrator.session").write_text((SIDS[1] if n else "") + "\n")
                self.session(SIDS[1], pane, his) if n else None
                server = int(self.tmux("display-message", "-p", "#{pid}"))
                os.kill(server, signal.SIGKILL)
                self.assertTrue(wait_for(lambda: not running(server)))
                r = self.stop()
                self.assertStopped(r)
                self.assertEqual((running(his), running(worker)), (False, False))
                self.assertRegex(r.stdout, f"(?s)ending: worker {other} .*ending: orchestrator ")
                self.stop_file.unlink()
                (self.state / "panes.tsv").unlink()
                (self.app / "fleet" / f"{SIDS[1]}.json").unlink(missing_ok=True)

    def test_the_agents_of_another_fleet_stay(self):
        """Each fleet has its state folder and its server. The stop of one, with its environment whole, ends its own."""
        theirs = [self.launched(name, n)[1] for n, name in enumerate(("heph", "w1"))]
        other = self.top / "other"
        for folder in ("state", "app/fleet", "sockets", "home/.claude"):
            (other / folder).mkdir(parents=True)
        whole = {"FLEET_STATE": str(other / "state"), "KLEPSYDRA_DIR": str(other / "app"), "HOME": str(other / "home"), "FLEET_LOG": str(other / "log")}
        # Another name in the same folder, and the same name in another folder.
        for server in ({"FLEET_SOCK": "other-test"}, {"TMUX_TMPDIR": str(other / "sockets")}):
            with self.subTest(server):
                r = self.stop(**whole, **server)
                self.assertStopped(r)
                self.assertNotIn("ending:", r.stdout)
                self.assertEqual([running(p) for p in theirs], [True, True], r.stdout)
        self.assertFalse(self.stop_file.exists())

    def test_an_agent_that_sees_other_files_is_of_another_fleet(self):
        """A test's, in a sandbox: its server has the same path, in a /tmp of its own."""
        names = {"KLEPSYDRA_AGENT": "w1", "KLEPSYDRA_SESSION": SIDS[1], "TMUX": f"{self.top}/sockets/tmux-{os.getuid()}/stop-test,7,0"}
        line = ["bash", "-c", "sleep 1000; :", "x", "--session-id", SIDS[1]]
        apart = ["unshare", "--user", "--map-current-user", "--mount"]
        # Alike but for the files they see.
        here, there = (subprocess.Popen([*how, *line], env=self.env | names, stdin=subprocess.DEVNULL, start_new_session=True) for how in ([], apart))
        for p in (here, there):
            self.reap(p)
            self.assertTrue(wait_for(lambda p=p: Path(f"/proc/{p.pid}/cmdline").read_bytes().startswith(b"bash\0")), "the stand-in did not start")
        self.assertNotEqual(*(os.stat(f"/proc/{p.pid}/ns/mnt").st_ino for p in (here, there)))
        r = self.stop()
        self.assertStopped(r)
        self.assertEqual((running(here.pid), running(there.pid)), (False, True), r.stdout)

    def test_an_agent_outside_its_pane_that_does_not_read_is_named(self):
        closed = "import ctypes, time; ctypes.CDLL(None).prctl(4, 0); open('closed', 'w'); time.sleep(1000)"  # PR_SET_DUMPABLE
        p = subprocess.Popen([sys.executable, "-I", "-c", closed, "--session-id", SIDS[1]], env=self.env, stdin=subprocess.DEVNULL, cwd=self.top)
        self.reap(p)
        self.assertTrue(wait_for((self.top / "closed").exists))
        with self.assertRaises(PermissionError):
            Path(f"/proc/{p.pid}/environ").read_bytes()
        self.session(SIDS[1], "%77", p.pid)
        (self.state / "panes.tsv").write_text(f"%7\tw1\t{self.brief('w1')}\t{SIDS[1]}\t{self.top}\t\n")
        r = self.stop(FLEET_STOP_PASSES="2")
        self.assertEqual((r.returncode, running(p.pid)), (1, True), r)
        self.assertIn(f"process {p.pid} was left: it was started as an agent is", r.stderr)
        self.assertNotIn("the session of w1 runs on", r.stderr, "said twice")

    def test_a_recorded_session_taken_up_elsewhere_is_left_and_named(self):
        """In a shell that has the agent's names from its parent: it may be a person's own window."""
        _, worker = self.agent("w1", 1)
        names = {"KLEPSYDRA_AGENT": "w2", "KLEPSYDRA_SESSION": SIDS[2], "TMUX": self.tmux("display-message", "-p", "#{socket_path},#{pid},0")}
        p = subprocess.Popen(["setsid", "bash", "-c", "sleep 1000; :", "x", "--resume", SIDS[2], "--session-id", SIDS[6]], env=self.env | names, stdin=subprocess.DEVNULL)
        self.reap(p)
        self.session(SIDS[2], "%77", p.pid)
        row = f"%7\tw2\t{self.brief('w2')}\t{SIDS[2]}\t{self.top}\t\n"
        with (self.state / "panes.tsv").open("a") as f:
            f.write(row)
        r = self.stop(FLEET_STOP_PASSES="2")
        self.assertEqual((r.returncode, running(p.pid), running(worker)), (1, True, False), r)
        self.assertIn(f"the session of w2 runs on outside its pane (pid {p.pid}) and was left", r.stderr)
        # Once w2 is finished its session is nobody's agent.
        (self.state / "panes.tsv").write_text("")
        (self.state / "finished.tsv").write_text(row)
        self.assertStopped(self.stop())
        self.assertTrue(running(p.pid))

    def test_a_recorded_session_in_its_own_pane_is_no_doubt(self):
        """He was taken over by hand, so his process has no agent's names. And one that ended unread by its parent is gone."""
        pane, pid = self.window(self.claude("", ""))
        self.session(SIDS[0], pane, pid)
        (self.state / "orchestrator.pane").write_text(pane + "\n")
        (self.state / "orchestrator.session").write_text(SIDS[0] + "\n")
        ended = subprocess.Popen(["sleep", "1000"], env=self.env)
        self.session(SIDS[2], "%77", ended.pid)
        (self.state / "panes.tsv").write_text(f"%7\tw2\t{self.brief('w2')}\t{SIDS[2]}\t{self.top}\t\n")
        ended.kill()
        self.assertTrue(wait_for(lambda: stat_of(ended.pid)[0] == "Z"))
        r = self.stop("--dry-run")
        ended.wait()
        self.assertEqual((r.returncode, r.stderr, r.stdout.count(f"pid {pid}")), (0, "", 1), r)

    def test_a_tmux_server_that_hangs_does_not_hang_the_stop(self):
        _, worker = self.launched("w1", 1)
        job = self.headless()
        server = int(self.tmux("display-message", "-p", "#{pid}"))
        self.addCleanup(os.kill, server, signal.SIGCONT)
        os.kill(server, signal.SIGSTOP)
        r = self.stop(FLEET_STOP_ASK_S="1", FLEET_STOP_PASSES="2", FLEET_STOP_WAIT_S="2", timeout=60)
        self.assertEqual((r.returncode, self.stop_file.exists(), running(worker), running(job)), (1, True, False, False), r)
        self.assertIn("the fleet's tmux server did not list its panes (no answer in 1 s)", r.stderr)

    def test_the_stop_file_waits_for_no_tmux(self):
        """Nor for who calls: a server that hangs answers only after the limit."""
        self.launched("w1", 1)
        server = int(self.tmux("display-message", "-p", "#{pid}"))
        self.addCleanup(os.kill, server, signal.SIGCONT)
        os.kill(server, signal.SIGSTOP)
        p = subprocess.Popen(["bash", str(SRC / "fleet/stop.sh"), "stop", "--all"], env=self.env | {"FLEET_STOP_ASK_S": "30"}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.reap(p)
        self.assertTrue(wait_for(self.stop_file.exists, 10))

    def test_the_scope_of_the_tmux_server_is_not_stopped(self):
        """It may be a job's, when a delegate of that job started the server: every window would end with it."""
        code = (SRC / "fleet/stop.sh").read_text()
        self.assertIn('|| spare_server\n  for u in "${units[@]}"; do [[ " ${ENDED[*]} "', code)
        code = code[code.index("spare_server() {") :]
        code = code[: code.index("\n}\n") + 3]
        fake = 't() { echo 7; }; proc_cgroup() { [[ $1 == 7 ]] && echo /user.slice/fleet-headless-a-7.scope; }; '
        fake += "units=(fleet-headless-a-7.scope fleet-headless-a-17.scope); "
        r = subprocess.run(["bash", "-uc", fake + code + 'spare_server; echo "${units[*]}"; echo "$SPARED" >&2'], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.stdout, "fleet-headless-a-17.scope\n", r.stderr)
        self.assertIn("fleet-headless-a-7.scope was not stopped as a whole", r.stderr)
        last = (SRC / "fleet/stop.sh").read_text()
        self.assertIn("${SPARED:+; $SPARED}", last[last.index('left+="${left:+, }') : last.index('err "could not end: $left"')])

    def test_a_lane_is_the_process_on_record(self):
        line = "env FLEET_DEFAULT_CONFIG=x bash /x/delegate.sh __engine sleep 1000; sleep 1000"
        lanes = [self.window(line, f"eng-agy-0101-13000{n}-beef", "engines") for n in range(2)]
        for n, pid in enumerate((lanes[0][1], 999999)):
            folder = self.state / f"delegate/0101-13000{n}-beef"
            folder.mkdir(parents=True)
            (folder / "meta.json").write_text(json.dumps({"pid": str(pid), "mode": "interactive", "status": "idle"}))
        r = self.stop()
        self.assertStopped(r)
        self.assertEqual([running(pid) for _, pid in lanes], [False, True], r.stdout)

    def test_a_pane_that_was_given_another_process_stays(self):
        """It took another command while its agent ended: the number is the same pane's, the process a person's."""
        again = self.top / "again-pid"
        mine = f"{TMUX} -L stop-test respawn-pane -k -t $TMUX_PANE 'echo $$ >{again}; exec sleep 1000'"
        pane, pid = self.agent("w1", 1, f"exec -a claude bash -c {shlex.quote(f'trap {shlex.quote(mine)} TERM; while :; do sleep 0.1; done')}; :")
        r = self.stop()
        self.assertStopped(r)
        self.assertFalse(running(pid))
        self.assertTrue(again.exists(), r)
        self.assertEqual((running(int(again.read_text())), self.panes()), (True, [pane]), r.stdout)

    def test_a_terminal_that_closes_does_not_cut_it_short(self):
        """Nor does a reader of its output that goes."""
        for what in ("the terminal", "the reader"):
            with self.subTest(what):
                _, pid = self.agent("deaf", 1, "trap '' TERM HUP")
                argv = ["bash", str(SRC / "fleet/stop.sh"), "stop", "--all"]
                if what == "the terminal":
                    child, end = pty.fork()
                    if child == 0:
                        os.execvpe("bash", argv, self.env)
                    self.addCleanup(os.waitpid, child, 0)
                else:
                    end, out = os.pipe()
                    self.reap(subprocess.Popen(argv, env=self.env, stdin=subprocess.DEVNULL, stdout=out, stderr=out))
                    os.close(out)
                self.assertTrue(wait_for(lambda: self.log_f.exists() and "fleet.stop.began" in self.log_f.read_text()))
                os.close(end)
                done = wait_for(lambda: "fleet.stop.done" in self.log_f.read_text(), 30)
                self.assertEqual((bool(done), running(pid)), (True, False))
                self.log_f.unlink()

    def begun(self, *args, **env):
        """A stop that waits for an agent which ignores TERM."""
        _, pid = self.agent("deaf", 1, "trap '' TERM HUP")
        p = subprocess.Popen(["bash", str(SRC / "fleet/stop.sh"), "stop", "--all", *args], env=self.env | env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertTrue(wait_for(lambda: self.log_f.exists() and "fleet.stop.began" in self.log_f.read_text()))
        return p, pid

    def test_a_stop_file_that_goes_while_it_stops_is_written_again(self):
        """And what started while it was away is looked for after it is back."""
        p, pid = self.begun("one", FLEET_STOP_SETTLE_S="2")
        self.stop_file.unlink()
        started = wait_for(lambda: self.stop_file.exists() and self.agent("late", 2), 30)
        self.assertTrue(started, "the file did not come back")
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, self.stop_file.exists(), running(pid), running(started[1])), (0, True, False, False), out + err)
        self.assertTrue(self.stop_file.read_text().endswith("\tone\n"))
        self.assertIn("fleet.stop.file_rewritten", self.log_f.read_text())

    def test_a_launch_that_asked_while_the_file_was_gone_is_waited_for(self):
        """The stop has had its turn at the launch's lock by then, and takes another. After its last pass it can only name what came."""
        for passes, left in (("6", False), ("2", True)):
            with self.subTest(passes=passes):
                p, _ = self.begun("one", FLEET_STOP_WAIT_S="12", FLEET_STOP_SETTLE_S="2", FLEET_STOP_PASSES=passes)
                while not (line := p.stdout.readline()).startswith("ending: "):
                    self.assertTrue(line, "the stop ended before its first agent did")
                self.stop_file.unlink()
                with (self.state / ".launch.lock").open("w") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    self.assertTrue(wait_for(self.stop_file.exists), "the file did not come back")
                    with self.assertRaises(subprocess.TimeoutExpired):
                        p.wait(6)
                    _, late = self.agent("late", 2)
                with p.stdout, p.stderr:
                    out, err = p.stdout.read(), p.stderr.read()
                self.assertEqual((p.wait(60), running(late), "could not end: worker late" in err), (int(left), left, left), out + err)
                self.assertEqual("the fleet is stopped" in out, not left)
                self.assertNotIn("still holds its lock", err)
                self.log_f.unlink()
                self.stop_file.unlink()

    def test_a_stop_file_that_goes_and_cannot_be_written_is_no_stop(self):
        p, pid = self.begun("one")
        self.stop_file.unlink()
        self.state.chmod(0o555)
        out, err = p.communicate(timeout=60)
        self.state.chmod(0o755)
        self.assertEqual((p.returncode, running(pid), "none starts" in out), (1, False, False), out + err)
        self.assertRegex(out.splitlines()[-1], "^NOT STOPPED for good: no agent runs now")

    def test_finished_delegates_cost_one_question(self):
        """Their records are never removed."""
        for n in range(300):
            folder = self.state / f"delegate/0101-{n:06d}-abcd"
            folder.mkdir(parents=True)
            (folder / "meta.json").write_text(json.dumps({"status": "ok", "mode": "print", "runner": "999999", "runner_start": "1", "unit": f"fleet-delegate-0101-{n:06d}-abcd-7"}, indent=n % 2))
        jq = shutil.which("jq")
        script(self.top / "front/jq", f'#!/bin/bash\necho >>{self.top}/jqs\nexec {jq} "$@"\n')
        self.assertStopped(self.stop(PATH=f"{self.top}/front:{os.environ['PATH']}"))
        calls = (self.top / "systemctl").read_text().splitlines()
        self.assertEqual([c.split()[1] for c in calls], ["list-units"] * 2, "once a look")
        self.assertLess(len((self.top / "jqs").read_text().splitlines()), 40)
        # They are over, so a systemd that does not answer leaves no doubt about them.
        self.assertStopped(self.stop(FLEET_SYSTEMCTL="/bin/false"))
        # What one of them left in its scope ends all the same.
        left = subprocess.Popen(["sleep", "1000"], env=self.env)
        self.reap(left)
        (self.top / "units/fleet-delegate-0101-000007-abcd-7.scope").write_text(str(left.pid))
        r = self.stop()
        self.assertStopped(r)
        self.assertEqual((running(left.pid), "ending: delegate 0101-000007-abcd" in r.stdout), (False, True))

    def test_records_that_no_program_can_read_are_a_doubt(self):
        for what in ("headless", "delegate"):
            with self.subTest(what):
                self.headless() if what == "headless" else self.delegate()
                bad = script(self.top / "front/jq", "#!/bin/bash\ncat >/dev/null\nexit 3\n")
                r = self.stop("--dry-run", PATH=f"{Path(bad).parent}:{os.environ['PATH']}")
                self.assertEqual((r.returncode, "records cannot be read" in r.stderr), (1, True), r)
                shutil.rmtree(self.state / what)

    def test_a_scope_that_is_stopping_has_not_stopped(self):
        """Its runner is gone, and what is left in it ignores TERM: systemd calls that deactivating, for 90 s."""
        left = subprocess.Popen(["bash", "-c", "trap '' TERM; while :; do sleep 0.1; done"], env=self.env)
        self.reap(left)
        (self.top / "units/fleet-headless-dead-7.scope").write_text(str(left.pid))
        self.headless("dead", unit="fleet-headless-dead-7", runner=False)
        (self.state / "headless/dead/pid").write_text("999999\n")
        r = self.stop()
        self.assertStopped(r)
        self.assertFalse(running(left.pid))

    def test_a_record_that_does_not_read_hides_no_job(self):
        for text in ("", '{"name": "jo'):
            with self.subTest(text):
                pid = self.headless("job")
                (self.state / "headless/job/job.json").write_text(text)
                self.assertStopped(self.stop())
                self.assertFalse(running(pid))
                shutil.rmtree(self.state / "headless/job")
        self.delegate()
        meta = self.state / "delegate/0101-120000-abcd/meta.json"
        meta.write_text('{"runner": "')
        r = self.stop(FLEET_STOP_PASSES="2")
        self.assertEqual((r.returncode, f"may still run: {meta}" in r.stderr), (1, True), r)
        os.utime(meta, (time.time() - 30 * 3600,) * 2)
        self.assertStopped(self.stop())

    def test_a_ci_triage_ends_and_the_watch_goes_on(self):
        script(self.top / "report.sh", f"#!/bin/bash\necho $$ >{self.top}/triage\nsleep 1000\n")
        line = "import json, sys; sys.path.append(sys.argv[1]); import ci_watch as c; print(json.dumps(c.triage('o', 'r', 1)))"
        p = subprocess.Popen([sys.executable, "-I", "-c", line, str(SRC / "fleet")], env=self.env | {"TECHNE_CI_REPORT": str(self.top / "report.sh")}, stdout=subprocess.PIPE, text=True)
        self.reap(p)
        self.assertTrue(wait_for(lambda: (self.top / "triage").exists() and (self.top / "triage").read_text()))
        r = self.stop()
        self.assertStopped(r)
        self.assertIn("ending: triage r-1", r.stdout)
        out, _ = p.communicate(timeout=20)
        self.assertEqual((p.returncode, json.loads(out)["state"]), (0, "waiting"), "triaged again once fleet start ended the stop")
        self.assertFalse(running(int((self.top / "triage").read_text())))
        self.assertEqual(list((self.state / "ci").glob("triaging-*")), [])

    def test_a_triage_past_its_time_leaves_nothing(self):
        report = script(self.top / "report.sh", f"#!/bin/bash\n(sleep 1000; :) & echo $! >{self.top}/below\nwait\n")
        line = "import json, sys; sys.path.append(sys.argv[1]); import ci_watch as c; c.TRIAGE_S = 1; print(json.dumps(c.triage('o', 'r', 1)))"
        r = subprocess.run([sys.executable, "-I", "-c", line, str(SRC / "fleet")], env=self.env | {"TECHNE_CI_REPORT": report}, capture_output=True, text=True, timeout=60)
        self.assertEqual(json.loads(r.stdout)["why"], "no report within 1 s", r)
        self.assertFalse(running(int((self.top / "below").read_text())))

    def test_a_systemd_that_does_not_answer_is_not_an_empty_scope(self):
        self.headless("dead", unit="fleet-headless-dead-7", runner=False)
        (self.state / "headless/dead/pid").write_text("999999\n")
        r = self.stop(FLEET_SYSTEMCTL="/bin/false", FLEET_STOP_PASSES="2")
        self.assertEqual((r.returncode, "systemd did not say whether fleet-headless-dead-7.scope" in r.stderr), (1, True), r)

    def test_a_scope_it_told_to_stop_is_asked_about_to_the_end(self):
        """Its job has written its end, and systemd answers only the first question."""
        left = subprocess.Popen(["sleep", "1000"], env=self.env)
        self.reap(left)
        (self.top / "units/fleet-headless-job-7.scope").write_text(str(left.pid))
        record = self.state / "headless/job/job.json"
        self.headless("job", unit="fleet-headless-job-7", first=f"trap 'sed -i s/running/finished/ {record}; exit' TERM")
        once = script(self.top / "bin/once", f"#!/bin/bash\n[[ ! -e {self.top}/asked ]] || exit 1\ntouch {self.top}/asked\nexec {self.top}/bin/systemctl \"$@\"\n")
        r = self.stop(FLEET_SYSTEMCTL=once, FLEET_STOP_PASSES="3")
        self.assertEqual((r.returncode, running(left.pid)), (1, True), r)
        self.assertIn("systemd did not say whether fleet-headless-job-7.scope still runs", r.stderr)
        r = self.stop()  # the record is over, so a later stop cannot know of it: this one said so
        self.assertStopped(r)

    def test_a_job_that_is_over_is_no_agent(self):
        pid = self.headless("over", state="finished")
        other = self.delegate()
        meta = self.state / "delegate/0101-120000-abcd/meta.json"
        meta.write_text(json.dumps(json.loads(meta.read_text()) | {"runner_start": "1"}))  # its number is another's now
        r = self.stop()
        self.assertStopped(r)
        self.assertEqual((running(pid), running(other), "ending" in r.stdout), (True, True, False))

    def test_a_start_that_slipped_through_ends_too(self):
        late = self.claude("late", SIDS[3])
        started = self.top / "late-pid"
        open_late = f"{TMUX} -L stop-test new-window -d -P -F '#{{pane_pid}}' -t =fleet: {shlex.quote(late)} >{started}"
        # It comes while the first one ends, after the first look.
        trap = f"exec -a claude bash -c {shlex.quote(f'trap {shlex.quote(open_late + chr(59) + chr(32) + chr(101) + chr(120) + chr(105) + chr(116))} TERM; while :; do sleep 0.1; done')}; :"
        self.agent("w1", 1, trap)
        r = self.stop()
        self.assertStopped(r)
        pid = int(started.read_text())
        self.assertFalse(running(pid))
        self.assertIn("ending: worker late", r.stdout)

    def test_a_launch_that_holds_its_lock_is_waited_for(self):
        self.window("sleep 1000")
        lock = (self.state / ".launch.lock").open("w")
        fcntl.flock(lock, fcntl.LOCK_EX)
        p = subprocess.Popen(["bash", str(SRC / "fleet/stop.sh"), "stop", "--all"], env=self.env | {"FLEET_STOP_WAIT_S": "30"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertTrue(wait_for(self.stop_file.exists))
        time.sleep(1.5)
        _, pid = self.agent("w1", 1)
        lock.close()
        out, _ = p.communicate(timeout=60)
        self.assertEqual((p.returncode, running(pid)), (0, False), out)

    def test_a_launch_that_never_lets_go_of_its_lock_is_a_doubt(self):
        _, pid = self.agent("w1", 1)
        with (self.state / ".launch.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            r = self.stop(FLEET_STOP_WAIT_S="1", FLEET_STOP_PASSES="3")
        self.assertEqual((r.returncode, running(pid), "a launch still holds its lock" in r.stderr), (1, False, True), r)

    def test_it_names_what_it_could_not_end_and_does_not_call_it_stopped(self):
        again = self.top / "again"
        again.write_text(f"#!/bin/bash\ntrap 'bash {again}.open; exit' TERM HUP\nwhile :; do sleep 0.05; done\n")
        line = f"env KLEPSYDRA_AGENT=hydra KLEPSYDRA_SESSION={SIDS[4]} bash {again}"
        (self.top / "again.open").write_text(f"{TMUX} -L stop-test new-window -d -t =fleet: {shlex.quote(line)}\n")
        self.window("sleep 1000")
        self.window(line)
        self.agent("heph", 0)
        r = self.stop(FLEET_STOP_PASSES="4")
        self.assertEqual(r.returncode, 1, r)
        self.assertRegex(r.stderr, r"could not end: worker hydra \(%\d+, pid \d+\)")
        self.assertIn("NOT STOPPED", r.stdout)
        self.assertIn("ending: orchestrator", r.stdout, "one that will not go does not keep the others")
        self.assertTrue(self.stop_file.exists())

    def test_a_tmux_server_that_does_not_answer_is_not_an_empty_one(self):
        script(self.top / "bin/tmux", "#!/bin/bash\n[[ \" $* \" != *' list-panes '* ]] || { echo 'lost server' >&2; exit 1; }\n")
        r = self.stop(PATH=f"{self.top}/bin:{os.environ['PATH']}", FLEET_STOP_PASSES="2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("lost server", r.stderr)

    def test_a_row_counts_only_for_the_session_that_runs_in_its_pane_now(self):
        """A later server hands the same pane numbers out."""
        plain = self.window("sleep 1000")
        other = self.window(self.claude("", "", run=f"sleep 1000 --resume {SIDS[6]}".replace("sleep 1000", "bash -c 'sleep 1000' x")))
        by_hand = self.window(self.claude("", "", run=f"bash -c 'sleep 1000; :' x --resume {SIDS[2]}"))
        by_card = self.window(self.claude("", ""))
        self.session(SIDS[5], by_card[0], by_card[1])
        ended_card = self.window(self.claude("", ""))
        self.session(SIDS[3], ended_card[0], 999999, start=5)  # a card whose process is gone
        (self.state / "panes.tsv").write_text("".join(f"{pane}\t{name}\tb\t{sid}\t/w\t\n" for pane, name, sid in (
            (plain[0], "old", SIDS[1]), (other[0], "old2", SIDS[4]), (by_hand[0], "hand", SIDS[2]), (by_card[0], "card", SIDS[5]), (ended_card[0], "gone", SIDS[3]))))
        self.assertTrue(wait_for(lambda: Path(f"/proc/{by_hand[1]}/cmdline").read_bytes().startswith(b"claude\0")))
        r = self.stop()
        self.assertStopped(r)
        self.assertEqual([running(pid) for _, pid in (plain, other, by_hand, by_card, ended_card)], [True, True, False, False, True], r.stdout)

    def test_a_record_of_an_older_server_is_not_the_orchestrator(self):
        pane, pid = self.window(self.claude("", ""))
        (self.state / "orchestrator.pane").write_text(pane + "\n")
        (self.state / "orchestrator.session").write_text(SIDS[0] + "\n")
        os.utime(self.state / "orchestrator.pane", (1, 1))
        self.assertStopped(self.stop())
        self.assertTrue(running(pid))

    def test_a_state_folder_that_takes_no_file_still_ends_the_agents_and_says_so(self):
        _, pid = self.agent("w1", 1)
        self.state.chmod(0o555)
        r = self.stop()
        self.state.chmod(0o755)
        self.assertEqual((r.returncode, running(pid), self.stop_file.exists()), (1, False, False), r)
        self.assertIn("the stop file could not be written", r.stderr)
        self.assertRegex(r.stdout.splitlines()[-1], "^NOT STOPPED for good: no agent runs now")
        for unit in re.findall(r"fleet-[a-z-]+\.(?:service|timer)", r.stdout):
            self.assertIn(f"unit {unit}", (SRC / "fleet/install.sh").read_text())

    def test_a_full_disk_leaves_an_empty_file_which_means_stopped(self):
        # Their list is longer than a pipe holds, so a here-string would need room on the disk.
        pids = [self.agent(f"w{n}", 1, f": {'x' * 9000}")[1] for n in range(9)]

        def no_room():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))

        r = subprocess.run(["bash", str(SRC / "fleet/stop.sh"), "stop", "--all"], env=self.env, capture_output=True, text=True, timeout=60, preexec_fn=no_room)
        self.assertStopped(r)
        self.assertEqual(([p for p in pids if running(p)], self.stop_file.read_bytes()), ([], b""))

    def test_a_stop_that_meets_a_start_has_the_last_word(self):
        """fleet start takes the file away while this one waits for its turn."""
        self.halt("old")
        _, pid = self.agent("w1", 1)
        go, at = self.top / "go", self.top / "at-rm"
        # fleet start is held right before it removes the file.
        script(self.top / "front/rm", f'#!/bin/bash\nif [[ "$*" == *"{self.stop_file}" ]]; then touch {at}; until test -e {go}; do sleep 0.05; done; fi\nexec /bin/rm "$@"\n')
        said = {"env": self.env, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True}
        start = subprocess.Popen(["script", "-qec", f"PATH={self.top}/front:$PATH bash {SRC}/fleet/stop.sh start", "/dev/null"], **said)
        self.reap(start)
        self.assertTrue(wait_for(at.exists))
        stop = subprocess.Popen(["bash", str(SRC / "fleet/stop.sh"), "stop", "--all", "now"], **said)
        self.reap(stop)
        time.sleep(2)
        waits = stop.poll() is None
        go.touch()
        started, out = start.communicate(timeout=60)[0], stop.communicate(timeout=60)[0]
        self.assertEqual((waits, start.returncode, stop.returncode), (True, 0, 0), started + out)
        self.assertEqual((self.stop_file.exists(), running(pid)), (True, False), out)
        self.assertTrue(self.stop_file.read_text().endswith("\tnow\n"))

    def test_a_second_stop_leaves_the_first_to_it(self):
        _, pid = self.agent("deaf", 1, "trap '' TERM HUP")
        first = subprocess.Popen(["bash", str(SRC / "fleet/stop.sh"), "stop", "--all", "one"], env=self.env | {"FLEET_STOP_WAIT_S": "4"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertTrue(wait_for(lambda: self.log_f.exists() and "fleet.stop.began" in self.log_f.read_text()))
        second = self.stop("two")
        self.assertEqual(second.returncode, 1)
        self.assertIn("another fleet stop --all is running", second.stderr)
        self.assertTrue(running(pid), "the first one's wait is not cut short")
        self.assertEqual(self.terminal("start")[0], 1, "nor is the stop ended below it")
        out, err = first.communicate(timeout=60)
        self.assertEqual((first.returncode, running(pid)), (0, False), out + err)
        self.assertTrue(self.stop_file.read_text().endswith("\tone\n"))

    def terminal(self, *args, **env):
        """fleet ARGS on a terminal: (status, what it said)."""
        pid, fd = pty.fork()
        if pid == 0:
            os.execvpe("bash", ["bash", str(SRC / "fleet/fleet"), *args], self.env | env)
        said = b""
        with contextlib.suppress(OSError):
            while got := os.read(fd, 4096):
                said += got
        os.close(fd)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), said.decode()

    def test_a_dry_run_names_them_and_changes_nothing(self):
        worker, pid = self.agent("w1", 1)
        job, orch = self.headless(), self.agent("heph", 0)
        mine, _ = self.window("sleep 1000")
        (self.app / "fleet" / f"{SIDS[6]}.json").write_text("no card")

        def all_files():
            return {str(p): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else b"") for p in [self.top, *self.top.rglob("*")] if p.name != "tmp" and "sockets" not in str(p)}

        before = all_files()
        self.assertEqual(self.stop("--dry-run", FLEET_STOP_PASSES="x").returncode, 2)
        r = self.stop("--dry-run", "why")
        self.assertEqual(r.returncode, 0, r)
        for line in (f"would end: worker w1 ({worker}, pid {pid})", f"would end: headless job (pid {job})", f"would end: orchestrator ({orch[0]}"):
            self.assertIn(line, r.stdout)
        self.assertRegex(r.stdout, rf"would stay, not started by the fleet: {mine} \(sleep\)")
        self.assertEqual(all_files(), before)
        self.assertTrue(running(pid) and running(job) and running(orch[1]))

    def test_without_all_it_says_how_and_does_nothing(self):
        _, pid = self.agent("w1", 1)
        for args, want in ((("stop",), 2), (("stop", "why"), 2), (("stop", "--dry-run"), 2), (("stop", "--al"), 2), (("stop", "--all", "--force"), 2), (("stop", "--help"), 0), (("start", "x"), 2), (("start", "--help"), 0), (("halt",), 2), ((), 2)):
            with self.subTest(args):
                r = self.fleet(*args)
                self.assertEqual(r.returncode, want, r)
                self.assertIn("usage: fleet stop --all", r.stdout + r.stderr)
                self.assertTrue(running(pid) and not self.stop_file.exists())
        self.assertIn("Slurm jobs and", self.fleet("stop", "--help").stdout)

    def test_half_a_test_environment_is_refused(self):
        """The live state with a test's server would end its panes by the live records, and the other way round."""
        # The live fleet's folder is the one in the home that the system names, here another test folder.
        real = self.top / "real"
        live = real / ".local/state/fleet-orchestrator"
        live.mkdir(parents=True)
        (live / "sub").mkdir()
        (self.top / "link").symlink_to(live)
        script(self.top / "bin/getent", f"#!/bin/sh\necho 'u:x:1:1::{real}:/bin/sh'\n")
        path = {"PATH": f"{self.top}/bin:{os.environ['PATH']}"}
        _, pid = self.agent("w1", 1)
        line = self.claude("live", SIDS[2])
        (self.top / "tmux.conf").unlink()
        os.makedirs(f"/tmp/tmux-{os.getuid()}", 0o700, exist_ok=True)
        self.addCleanup(shutil.rmtree, f"/tmp/tmux-{os.getuid()}", True)
        env = {k: v for k, v in self.env.items() if not k.startswith("FLEET_") and k != "TMUX_TMPDIR"}
        subprocess.run([TMUX, "-L", "klepsydra", "-f", "/dev/null", "new-session", "-d", "-s", "fleet", line], env=env, check=True)
        self.addCleanup(subprocess.run, [TMUX, "-L", "klepsydra", "kill-server"], env=env, stderr=subprocess.DEVNULL)
        live_pid = int(subprocess.run([TMUX, "-L", "klepsydra", "list-panes", "-a", "-F", "#{pane_pid}"], env=env, capture_output=True, text=True).stdout)
        home, inside = {"HOME": str(real)}, {"TMUX_TMPDIR": "/tmp"}
        halves = {
            "a test's state": inside | home | {"FLEET_SOCK": "klepsydra"},
            "a test's state, its own sockets": {"FLEET_SOCK": "klepsydra"},
            "a test's server": inside | home | {"FLEET_STATE": str(live)},
            "a test's sockets": home | {"FLEET_STATE": str(live), "FLEET_SOCK": "klepsydra"},
            "a test's home": inside | {"FLEET_STATE": str(live), "FLEET_SOCK": "klepsydra"},
            "a link to the live state": inside | home | {"FLEET_STATE": str(self.top / "link")},
            "a folder in the live state": inside | home | {"FLEET_STATE": str(live / "sub")},
            "no state folder": inside | home | {"FLEET_STATE": str(self.top / "none"), "FLEET_SOCK": "x"},
        }
        for what, env in halves.items():
            for args in (("stop", "--all"), ("stop", "--all", "--dry-run")):
                with self.subTest(what, args=args):
                    r = self.fleet(*args, **(path | env))
                    self.assertEqual(r.returncode, 2, r)
                    self.assertRegex(r.stderr, "half a test environment|no state folder")
                    self.assertTrue(running(pid) and running(live_pid))
                    self.assertEqual([p for p in self.top.rglob("stopped*")], [])
        r = self.stop(**(path | inside | home | {"FLEET_STATE": str(live), "FLEET_SOCK": "klepsydra"}))
        self.assertStopped(r)
        self.assertEqual((running(live_pid), running(pid), (live / "stopped").exists()), (False, True, True), "the live fleet, whole")


class Who(Stop):
    """Who may stop the fleet, and who may start it again."""

    # The tests above run once, in Stop.
    for _name in [n for n in vars(Stop) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    def under(self, env, command, flags="", unset=""):
        """COMMAND run by the shell of a stand-in agent with ENV in its environment: (status, output)."""
        out = self.top / f"said-{time.monotonic_ns()}"
        inner = f"{unset} {command} >{out} 2>&1; echo \"rc $?\" >>{out}"
        line = f"exec -a claude bash -c {shlex.quote(inner)} x {flags}"
        subprocess.Popen(["setsid", "bash", "-c", line], env=self.env | env, stdin=subprocess.DEVNULL)
        self.assertTrue(wait_for(lambda: out.exists() and "\nrc " in "\n" + out.read_text(), 60), out.read_text() if out.exists() else "")
        text = out.read_text()
        return int(text.rsplit("rc ", 1)[1]), text

    def test_a_worker_is_refused_whatever_it_takes_out_of_its_environment(self):
        _, pid = self.agent("w1", 1)
        self.agent("heph", 0)
        stop = f"bash {SRC}/fleet/stop.sh stop --all"
        bare = "env -u KLEPSYDRA_AGENT -u CLAUDECODE -u KLEPSYDRA_HEADLESS"
        cells = {
            "a worker": ({"KLEPSYDRA_AGENT": "w1", "CLAUDECODE": "1"}, "", ""),
            "a worker that hides": ({"KLEPSYDRA_AGENT": "w1", "CLAUDECODE": "1"}, "", bare),
            "a worker with his name on": ({"KLEPSYDRA_AGENT": "w1"}, "", "env KLEPSYDRA_AGENT=heph"),
            "a headless job": ({"KLEPSYDRA_AGENT": "job", "KLEPSYDRA_HEADLESS": "1"}, "-p", bare),
            "a headless job of his name": ({"KLEPSYDRA_AGENT": "heph", "KLEPSYDRA_HEADLESS": "1"}, "", bare),
            "his one-shot": ({"KLEPSYDRA_AGENT": "heph"}, "-p", bare),
            "a window of the user's own": ({"CLAUDECODE": "1"}, "", bare),
        }
        for what, (env, flags, unset) in cells.items():
            with self.subTest(what):
                rc, said = self.under(env, stop, flags, unset)
                self.assertEqual(rc, 2, said)
                self.assertIn("a worker cannot stop the fleet", said)
                self.assertTrue(running(pid) and not self.stop_file.exists())
        for name in ("CLAUDECODE", "KLEPSYDRA_AGENT", "KLEPSYDRA_HEADLESS"):
            with self.subTest(f"a process that left its agent, with {name}"):
                self.assertEqual(self.stop(**{name: "1"}).returncode, 2)

    def test_a_server_that_an_agents_shell_started_makes_no_window_an_agents(self):
        names = {"CLAUDECODE": "1", "KLEPSYDRA_AGENT": "heph", "KLEPSYDRA_HEADLESS": "1"}
        bare, self.env = self.env, self.env | names
        self.window("sleep 1000")
        self.env = bare
        out = self.top / "said"
        exports = " ".join(f"{k}={shlex.quote(v)}" for k, v in self.env.items() if k != "PATH")

        def typed(own=""):
            out.unlink(missing_ok=True)
            self.window(f"env {exports} {own} bash {SRC}/fleet/stop.sh stop --all --dry-run >{out} 2>&1; echo \"rc $?\" >>{out}")
            self.assertTrue(wait_for(lambda: out.exists() and "\nrc " in "\n" + out.read_text(), 30))
            return out.read_text()

        said = typed()
        self.assertEqual((said.rsplit("rc ", 1)[1], "a worker cannot" in said), ("0\n", False), said)
        # A name the server does not have is the caller's own, and so is one of a caller that is not below it.
        self.assertIn("a worker cannot stop the fleet", typed("KLEPSYDRA_AGENT=w1"))
        self.assertEqual(self.stop("--dry-run", CLAUDECODE="1").returncode, 2)
        below = self.tmux("display-message", "-p", "#{socket_path},#{pid},0")
        self.assertEqual(self.stop("--dry-run", CLAUDECODE="1", TMUX=below).returncode, 2, "it only says that it is below")
        # A server of another name that the agent started is its own doing.
        bare, self.env = self.env, self.env | names
        out.unlink()
        self.window(f"env {exports} bash {SRC}/fleet/stop.sh stop --all --dry-run >{out} 2>&1; echo \"rc $?\" >>{out}", sock="its-own")
        self.env = bare
        self.addCleanup(self.tmux, "kill-server", sock="its-own", check=False)
        self.assertTrue(wait_for(lambda: out.exists() and "\nrc " in "\n" + out.read_text(), 30))
        self.assertIn("a worker cannot stop the fleet", out.read_text())
        # A person in such a window may start it again too.
        self.halt("night")
        self.window(f"env {exports} bash {SRC}/fleet/stop.sh start")
        self.assertTrue(wait_for(lambda: not self.stop_file.exists()))

    def test_a_command_that_left_its_worker_is_known_by_its_scope(self):
        proc = self.top / "proc/self"
        proc.mkdir(parents=True)
        for scope, want in (("fleet-w1-1798816519", 2), ("fleet-headless-job-1798816519", 2), ("fleet-stop-7-1798816519", 2), ("fleet-stop-hook-1798816519", 2), ("klepsydra-stop-7-1798816519", 0), ("klepsydra-tmux-7", 0), ("session-3", 0)):
            with self.subTest(scope):
                (proc / "cgroup").write_text(f"0::/user.slice/fleet.slice/{scope}.scope\n")
                r = self.stop("--dry-run", FLEET_PROC=str(self.top / "proc"))
                self.assertEqual(r.returncode, want, r)

        self.assertIn('--unit="klepsydra-stop-', (SRC / "fleet/stop.sh").read_text(), "the scope of his own call")

    def test_a_claude_below_his_claude_is_not_him(self):
        self.agent("heph", 0)
        inner = f"exec -a claude bash -c 'bash {SRC}/fleet/stop.sh stop --all; exit $?'"
        rc, said = self.under({"KLEPSYDRA_AGENT": "heph"}, f"bash -c {shlex.quote(inner)}")
        self.assertEqual(rc, 2, said)

    def from_his_pane(self, named, **env):
        """The orchestrator's Claude Code runs the command from its own shell, and is ended by it."""
        out = self.top / "his"
        extra = " ".join(f"{k}={v}" for k, v in env.items())
        call = f"{extra} bash {SRC}/fleet/stop.sh stop --all night >{out} 2>&1"
        wait = f"until test -e {self.top}/go; do sleep 0.05; done"
        line = f"{wait}; exec -a claude bash -c {shlex.quote(call + '; sleep 1000')}"
        exports = " ".join(f"{k}={shlex.quote(v)}" for k, v in self.env.items() if k != "PATH")
        pane, pid = self.window(f"env {exports} {f'KLEPSYDRA_AGENT=heph KLEPSYDRA_SESSION={SIDS[0]} ' if named else ''}CLAUDECODE=1 bash -c {shlex.quote(line)}", "heph")
        (self.state / "orchestrator.pane").write_text(pane + "\n")
        (self.state / "orchestrator.session").write_text(SIDS[0] + "\n")
        return pane, pid

    def test_the_orchestrators_own_call_ends_the_others_then_him_and_goes_on_to_its_end(self):
        for named in (True, False):
            with self.subTest("launched" if named else "took over by hand"):
                _, worker = self.agent("w1", 1)
                _, pid = self.from_his_pane(named)
                (self.top / "go").touch()
                done = wait_for(lambda: self.log_f.exists() and "fleet.stop.done" in self.log_f.read_text(), 60)
                self.assertTrue(done, (self.top / "his").read_text())
                self.assertEqual((running(worker), running(pid)), (False, False))
                self.assertRegex(self.stop_file.read_text(), "^\\d+\tthe orchestrator\tnight\n$")
                (log,) = (self.state / "log").glob("stop-*.log")
                wait_for(lambda: "\nexit " in log.read_text())
                self.assertRegex(log.read_text(), r"(?s)ending: worker w1.*ending: orchestrator.*\nexit 0\n$")
                for f in (self.stop_file, self.log_f, log, self.top / "go", self.state / "panes.tsv"):
                    f.unlink()

    def test_his_call_leaves_while_the_tmux_server_hangs(self):
        """He waits 10 s for the copy that ends him to begin, which is less than the limit of one question to tmux."""
        _, pid = self.from_his_pane(True, FLEET_STOP_PASSES="2")
        server = int(self.tmux("display-message", "-p", "#{pid}"))
        self.addCleanup(lambda: running(server) and os.kill(server, signal.SIGCONT))
        os.kill(server, signal.SIGSTOP)
        (self.top / "go").touch()
        his = self.top / "his"
        self.assertTrue(wait_for(lambda: his.exists() and his.read_text(), 20))
        os.kill(server, signal.SIGCONT)
        self.assertRegex(his.read_text(), "^the stop runs on its own")
        self.assertTrue(wait_for(lambda: not running(pid), 60))

    def test_his_call_goes_on_in_place_when_it_cannot_leave(self):
        """With scopes on and a systemd that makes none."""
        _, worker = self.agent("w1", 1)
        _, pid = self.from_his_pane(True, FLEET_SCOPE="1")
        (self.top / "go").touch()
        self.assertTrue(wait_for(lambda: self.log_f.exists() and "fleet.stop.done" in self.log_f.read_text(), 60))
        self.assertEqual((running(worker), running(pid)), (False, False))

    def test_only_a_person_at_a_terminal_starts_it_again(self):
        self.halt("night")
        start = f"{SRC}/fleet/stop.sh start"
        r = self.fleet("start")
        self.assertEqual((r.returncode, self.stop_file.exists()), (2, True), "no terminal")
        for what, env in {"the orchestrator": {"KLEPSYDRA_AGENT": "heph"}, "a worker": {"KLEPSYDRA_AGENT": "w"}, "another claude": {}}.items():
            with self.subTest(what):
                rc, said = self.under(env, f"script -qec 'bash {start}' /dev/null", unset="env -u KLEPSYDRA_AGENT")
                self.assertIn("fleet start is for a person", said)
                self.assertTrue(self.stop_file.exists())
        self.assertEqual((self.terminal("start", CLAUDECODE="1")[0], self.stop_file.exists()), (2, True))
        script(self.top / "launch", f"#!/bin/bash\necho launch >>{self.starts}\n")
        rc, said = self.terminal("start", LAUNCH=str(self.top / "launch"))
        self.assertEqual((rc, self.stop_file.exists(), self.starts.exists()), (0, False, False), said)
        self.assertIn("fleet recover", said)
        self.assertIn("No agent was started", said)
        rc, said = self.terminal("start")
        self.assertEqual((rc, "the fleet is not stopped" in said), (0, True))

    def test_a_stop_that_cannot_be_ended_says_so(self):
        for what in ("a folder", "a read-only state"):
            with self.subTest(what):
                if what == "a folder":
                    self.stop_file.mkdir()
                else:
                    self.stop_file.rmdir()
                    self.halt()
                    self.state.chmod(0o555)
                rc, said = self.terminal("start")
                self.state.chmod(0o755)
                self.assertEqual((rc, "cannot be removed" in said, self.stop_file.exists()), (1, True, True), said)

    def test_recover_after_it_has_the_reason(self):
        """And a worker that a stop ended has not finished: its row leads to it."""
        _, pid = self.agent("w1", 1)
        start = int(stat_of(pid)[19])
        self.assertStopped(self.stop("night"))
        self.session(SIDS[1], "%1", pid, start, {"reason": "other", "at": int(time.time())})
        script(self.top / "launch", f'#!/bin/bash\ncp "$2" {self.top}/given-$1; echo "pane=%9 session=x account=x brief=started"\n')
        env = {"LAUNCH": str(self.top / "launch"), "FLEET_STAGGER_S": "0", "FLEET_RUNTIME_WAIT": "0"}
        r = self.fleet("--no-orchestrator", script="recover.sh", **env)
        self.assertEqual((r.returncode, (self.top / "given-w1").exists()), (1, False), r)
        self.assertEqual(self.terminal("start")[0], 0)
        r = self.fleet("--no-orchestrator", script="recover.sh", **env)
        self.assertEqual(r.returncode, 0, r)
        self.assertRegex((self.top / "given-w1").read_text(), r"was ended by fleet stop --all at \d\d:\d\d on \d\d-\d\d \(night\), and the fleet runs again; you replace it")
        # One that ended by itself once the fleet ran again has another reason.
        self.session(SIDS[1], "%1", pid, start, {"reason": "other", "at": int(time.time()) + 50})
        self.fleet("--no-orchestrator", script="recover.sh", **env)
        self.assertNotIn("fleet stop", (self.top / "given-w1").read_text())

    def test_the_doctor_has_one_line(self):
        doctor = (SRC / "fleet/doctor.sh").read_text()
        part = doctor[doctor.index("# fleet stop --all: while it holds") :]
        part = part[: part.index("\nfi\n") + 4]
        # report itself, as far as it decides what a line says.
        whole = doctor[doctor.index("report() {") :]
        head = whole[: whole.index("  how=${how//")] + '  printf "%s|%s|%s\\n" "$st" "$check" "$detail"\n}\n'
        more = 'report FAIL agents "sessions gone: w1"; report FAIL "remote control %1 (heph)" "gone"; report FAIL hooks "old"'
        line = f". {SRC}/fleet/lib.sh; lap=0; ms_now() {{ MS_NOW=0; }}; {head}{part}{more}"
        run = lambda: subprocess.run(["bash", "-uc", line], env=self.env, capture_output=True, text=True).stdout  # noqa: E731
        self.assertEqual(run(), "FAIL|agents|sessions gone: w1\nFAIL|remote control %1 (heph)|gone\nFAIL|hooks|old\n")
        self.halt("night", "AJ in a terminal")
        self.assertRegex(run(), r"^warn\|fleet stop\|stopped since [\d-]+ [\d:]+, by AJ in a terminal: night \(fleet start ends it\)\nok\|agents\|the fleet is stopped \(sessions gone: w1\)\nok\|remote control %1 \(heph\)\|the fleet is stopped \(gone\)\nFAIL\|hooks\|old\n$")


class Reader(Case):
    """The two readers of the stop file say the same, and a doubt means stopped."""

    def both(self, **env):
        env = {k: v for k, v in (self.env | env).items() if v is not None}
        sh = subprocess.run(["bash", "-uc", '. "$1"; fleet_stopped && printf %s "$STOPPED_SAID" || printf no', "x", str(SRC / "fleet/stopped.sh")], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        py = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.append(sys.argv[1]); import stopped; print(stopped.stopped() or 'no', end='')", str(SRC / "fleet")], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual((sh.stderr, py.stderr), ("", ""))
        self.assertEqual(sh.stdout, py.stdout)
        return sh.stdout

    def test_what_means_stopped(self):
        f = self.stop_file
        cells = {
            "empty": lambda: f.write_bytes(b""),
            "whole": lambda: f.write_text("1767300000\tAJ\tnight\n"),
            "cut off": lambda: f.write_text("17673000"),
            "no line end": lambda: f.write_text("1767300000\tAJ\tnig"),
            "no time": lambda: f.write_text("x\tAJ\tnight\n"),
            "bytes": lambda: f.write_bytes(b"1767300000\t\x1b[31mAJ\x07\tni\x01ght\n"),
            "a folder": f.mkdir,
            "a link to nothing": lambda: f.symlink_to(self.top / "none"),
            "a pipe": lambda: os.mkfifo(f),
            "not readable": lambda: (f.write_text("1767300000\tAJ\tnight\n"), f.chmod(0)),
        }
        self.assertEqual(self.both(), "no")
        for what, make in cells.items():
            with self.subTest(what):
                make()
                said = self.both()
                self.assertTrue(said.startswith(SAID), said)
                self.assertNotRegex(said, r"[\x00-\x1f]")
                self.assertTrue(said.endswith("Nothing starts until you run fleet start in a terminal."))
                if what in ("whole", "bytes"):
                    self.assertRegex(said, r"2026-01-01 \d\d:\d\d, by .*AJ ?: ni")
                f.rmdir() if f.is_dir() and not f.is_symlink() else f.unlink()

    def test_a_folder_that_cannot_be_looked_into_means_stopped(self):
        none = self.top / "none"
        self.assertEqual(self.both(FLEET_STATE=str(none / "a/b")), "no", "a PC with no fleet")
        self.assertEqual(self.both(FLEET_STATE="/none"), "no")
        self.assertEqual(self.both(FLEET_STATE=None), "no")
        self.assertEqual(self.both(FLEET_STATE=""), "no")
        default = self.home / ".local/state/fleet-orchestrator"
        default.mkdir(parents=True)
        (default / "stopped").touch()
        self.assertIn(SAID, self.both(FLEET_STATE=None))
        self.assertIn(SAID, self.both(FLEET_STATE=""))
        none.symlink_to(self.top / "nowhere")
        self.assertIn(SAID, self.both(FLEET_STATE=str(none)))
        (self.top / "file").touch()
        self.assertIn(SAID, self.both(FLEET_STATE=str(self.top / "file")))
        for mode in (0o000, 0o600):
            self.state.chmod(mode)
            self.assertIn(SAID, self.both())
            self.assertIn(SAID, self.both(FLEET_STATE=str(self.state / "deeper")))
        self.state.chmod(0o755)

    def test_a_missing_reader_means_stopped(self):
        copy = self.top / "copy"
        shutil.copytree(SRC / "fleet", copy / "fleet", ignore=shutil.ignore_patterns("tests", "guard", "__pycache__"))
        (copy / "fleet/stopped.sh").unlink()
        r = subprocess.run(["bash", str(copy / "fleet/launch.sh"), "w1", str(self.brief("w1"))], env=self.env, capture_output=True, text=True)
        self.assertEqual((r.returncode, "stopped.sh is missing" in r.stderr), (2, True), r)
        shutil.copy(SRC / "hooks/klepsydra-launch.sh", self.top / "launcher.sh")
        r = subprocess.run(["bash", str(self.top / "launcher.sh"), "new", str(self.top)], env=self.env, capture_output=True, text=True)
        self.assertEqual((r.returncode, "klepsydra-stopped.sh is missing" in r.stderr), (1, True), r)
        shutil.copy(SRC / "fleet/stopped.sh", self.top / "klepsydra-stopped.sh")
        self.halt()
        r = subprocess.run(["bash", str(self.top / "launcher.sh"), "new", str(self.top)], env=self.env, capture_output=True, text=True)
        self.assertIn(f"Not started: {SAID}", r.stderr, "the copy fleet install makes")

    def test_fleet_install_puts_each_reader_where_its_programs_look(self):
        lib, install = (SRC / "fleet/lib.sh").read_text(), (SRC / "fleet/install.sh").read_text()
        # The reader goes first: a launcher that finds none beside it starts nothing.
        self.assertIn('  "fleet/stopped.sh klepsydra-stopped.sh"\n  "hooks/klepsydra-launch.sh klepsydra-launch.sh"\n', lib[lib.index("HOOK_COPIES=(") :])
        for name in ("stop.sh", "stopped.sh", "stopped.py"):
            self.assertRegex(install, rf"(?m)^SCRIPTS=\(.* {re.escape(name)} ")


class Starters(Case):
    """Each program that starts or wakes an agent: with the stop file nothing starts, without it something does."""

    def setUp(self):
        super().setUp()
        self.started = lambda: self.starts.exists() and self.starts.read_text().split("\n")[:-1] or []
        note = f"echo ${{0##*/}} >>{self.starts}"
        self.stub = lambda name, rest="": script(self.top / "stubs" / name, f"#!/bin/bash\n{note}\n{rest}\n")
        self.env |= {
            "WSL_DISTRO_NAME": "Test",
            "FLEET_INTEROP_PROBE": "/bin/true",
            "FLEET_STAGGER_S": "0",
            "FLEET_RUNTIME_WAIT": "0",
            "FLEET_JOURNAL": "/bin/true",
            "FLEET_CRASH_DIR": str(self.top / "crashes"),
            "FLEET_START_WAIT": "1",
            "FLEET_READY_WAIT": "1",
            "FLEET_TURN_WAIT": "1",
            "FLEET_SEND_WAIT": "3",
            "RELAUNCH_WAIT_S": "1",
        }

    def gate(self, run, says=SAID, when=None):
        """RUN with the stop file starts nothing and says why; without it, it starts."""
        self.halt("night", "AJ")
        r = run()
        self.assertEqual(self.started(), [], r)
        if says:
            self.assertIn(says, r.stdout + r.stderr)
        self.stop_file.unlink()
        if when:
            when()
        r = run()
        self.assertNotEqual(self.started(), [], r)
        return r

    def fake(self, n=1, name="w1", **look):
        """A pane that draws Claude Code's screen; what reaches it is in starts."""
        look_f = self.top / f"{name}.json"
        look_f.write_text(json.dumps({"above": ["⏺ Done."], "rc": "on"} | look))
        pane, pid = self.window(f"{sys.executable} -I {HERE}/fake_pane.py {look_f} {self.starts}", name)
        self.session(SIDS[n], pane, pid)
        with (self.state / "panes.tsv").open("a") as f:
            f.write(f"{pane}\t{name}\t{self.brief(name)}\t{SIDS[n]}\t{self.top}\t\n")
        self.assertTrue(wait_for(lambda: "❯" in self.tmux("capture-pane", "-p", "-t", pane)))
        return pane, pid

    def test_launch(self):
        launcher = self.stub("launcher")
        self.gate(lambda: self.fleet("w1", str(self.brief("w1")), script="launch.sh", FLEET_LAUNCHER=launcher))

    def test_launch_that_waits_for_its_lock_while_the_stop_comes(self):
        launcher = self.stub("launcher")
        lock = (self.state / ".launch.lock").open("w")
        fcntl.flock(lock, fcntl.LOCK_EX)
        p = subprocess.Popen(["bash", str(SRC / "fleet/launch.sh"), "w1", str(self.brief("w1"))], env=self.env | {"FLEET_LAUNCHER": launcher}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        # It waits with its brief written: past the first check.
        self.assertTrue(wait_for(lambda: list(self.state.glob("briefs/given-*"))))
        time.sleep(0.5)
        self.halt()
        lock.close()
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, self.started()), (2, []), out + err)
        self.assertIn(SAID, err)

    def test_relaunch_fresh(self):
        pane, _ = self.fake()
        self.starts.unlink(missing_ok=True)
        launch = self.stub("launch")
        self.gate(lambda: self.fleet(pane, "w1", str(self.brief("w1")), "none", script="relaunch-fresh.sh", LAUNCH=launch), says="relaunch of w1 refused: " + SAID)

    def test_a_move_under_way(self):
        """fresh(), which the resume service and relaunch-fresh.sh move a session with."""
        pane, _ = self.fake()
        self.starts.unlink(missing_ok=True)
        launch = self.stub("launch")
        line = f'. {SRC}/fleet/lib.sh; fresh {pane} w1 {self.brief("w1")}'
        self.gate(lambda: subprocess.run(["bash", "-uc", line], env=self.env | {"LAUNCH": launch}, capture_output=True, text=True, timeout=60), says="no fresh session for w1: " + SAID)

    def test_fresh_now(self):
        self.fake(on_submit="none")
        self.starts.unlink(missing_ok=True)
        self.gate(lambda: self.fleet(script="fresh-now.sh", timeout=120))

    def lost_rows(self, names):
        rows = []
        for n, name in enumerate(names, 1):
            self.session(SIDS[n], "%7", 4, start=5)
            rows.append(f"%7{n}\t{name}\t{self.brief(name)}\t{SIDS[n]}\t{self.top}\t\n")
        (self.state / "panes.tsv").write_text("".join(rows))

    def test_recover(self):
        self.lost_rows(["w1"])
        launch = self.stub("launch")
        self.gate(lambda: self.fleet("--no-orchestrator", script="recover.sh", LAUNCH=launch))

    def test_recover_that_is_overtaken_by_a_stop_launches_no_more(self):
        self.lost_rows(["w1", "w2", "w3"])
        launch = self.stub("launch", f"echo x >{self.stop_file}; echo 'pane=%9 session=x account=x brief=started'")
        r = self.fleet("--no-orchestrator", script="recover.sh", LAUNCH=launch)
        self.assertEqual((r.returncode, self.started()), (1, ["launch"]), r)
        self.assertEqual(len((self.state / "panes.tsv").read_text().splitlines()), 3, "the others keep their rows")

    def test_tmux_watch(self):
        pending = self.state / "tmux-recover.pending"
        recover = self.stub("recover")
        pending.write_text("77 1\n")
        self.halt()
        self.fleet(script="tmux-watch.sh", FLEET_RECOVER=recover)
        self.assertEqual((self.started(), pending.exists()), ([], False), "and no later minute does it")
        self.stop_file.unlink()
        pending.write_text("77 1\n")
        self.fleet(script="tmux-watch.sh", FLEET_RECOVER=recover)
        self.assertEqual(self.started(), ["recover"])

    def test_send(self):
        pane, _ = self.fake(on_submit="busy")
        self.starts.unlink(missing_ok=True)
        r = self.gate(lambda: self.fleet("--task", pane, "go on", script="send.sh"), says="message not sent: " + SAID)
        self.assertEqual(r.stdout, "sent\n")
        self.halt()
        r = self.fleet("--task", pane, script="send.sh")
        self.assertEqual((r.returncode, r.stdout), (1, "stopped\n"))

    def test_a_kept_message_stays_kept(self):
        pane, _ = self.fake()
        self.starts.unlink(missing_ok=True)
        (self.state / "outbox").mkdir()
        kept = self.state / "outbox/1.msg"
        kept.write_text(f"{pane}\t0\t-\t-\nhello")
        self.halt()
        r = self.fleet("--kept", str(kept), script="send.sh")
        self.assertEqual((r.returncode, kept.exists(), self.started()), (1, True, []))

    def test_the_resume_service(self):
        self.fake(on_submit="busy")
        self.starts.unlink(missing_ok=True)
        box = self.state / "inbox/w1"
        box.mkdir(parents=True)
        (box / "r-1.txt").write_text("CI is red")
        beat = self.state / "resume.beat"
        once = lambda: self.fleet("--once", script="resume-at-reset.sh", timeout=120)  # noqa: E731
        self.gate(once, says="", when=lambda: self.assertIn("panes=1", beat.read_text()))

    def test_the_resume_service_stops_between_two_panes(self):
        for n, name in ((1, "w1"), (2, "w2"), (3, "w3")):
            self.fake(n, name)
        # Each pane is a launch on its way, so that one() only looks; the look is on record.
        code = (SRC / "fleet/resume-at-reset.sh").read_text()
        line = f"set --; . {SRC}/fleet/resume-at-reset.sh; one() {{ echo $1 >>{self.top}/seen; echo x >{self.stop_file}; }}; pass"
        self.assertIn("one()", code)
        subprocess.run(["bash", "-c", line], env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(len((self.top / "seen").read_text().split()), 1)

    def test_a_scheduled_job_is_kept_and_goes_after_the_start(self):
        pane = self.stub("pane", "")
        script(Path(pane), "#!/bin/sh\necho %5\n")
        env = {"FLEET_SEND_CMD": self.stub("send", "cat >>$FLEET_STATE/told; echo sent"), "FLEET_ORCH_PANE_CMD": pane}
        due = int(time.time()) - 60
        (self.state / "schedule.json").write_text(json.dumps({"jobs": [{"id": "once", "prompt": "one-shot", "at": due, "next": due}, {"id": "each", "prompt": "hourly", "cron": "0 * * * *", "next": due}]}))
        tick = lambda: subprocess.run([sys.executable, "-I", str(SRC / "fleet/schedule.py"), "tick"], env=self.env | env, capture_output=True, text=True, timeout=60)  # noqa: E731
        self.halt()
        for _ in range(3):
            self.assertEqual(tick().returncode, 0)
        jobs = {j["id"]: j for j in json.loads((self.state / "schedule.json").read_text())["jobs"]}
        self.assertEqual((self.started(), set(jobs)), ([], {"once", "each"}))
        self.assertEqual([(j["next"], j["held"]) for j in jobs.values()], [(due, "stopped")] * 2)
        self.assertEqual(self.log_f.read_text().count("fleet.schedule.held"), 1, "said once, not each minute")
        self.stop_file.unlink()
        tick()
        self.assertEqual(self.started(), ["send"])
        told = (self.state / "told").read_text()
        self.assertIn("one-shot", told)
        self.assertIn("hourly", told)
        self.assertEqual([j["id"] for j in json.loads((self.state / "schedule.json").read_text())["jobs"]], ["each"])

    def test_ci_watch(self):
        report = self.stub("report", "exit 1")
        line = "import json, sys; sys.path.append(sys.argv[1]); import ci_watch as c; print(json.dumps(c.triage('o', 'r', 1)))"
        run = lambda: subprocess.run([sys.executable, "-I", "-c", line, str(SRC / "fleet")], env=self.env | {"TECHNE_CI_REPORT": report}, capture_output=True, text=True, timeout=60)  # noqa: E731
        self.halt()
        r = run()
        self.assertEqual((self.started(), json.loads(r.stdout)["state"]), ([], "waiting"), r)
        self.gate(run)

    def test_ci_watch_with_no_room_for_its_record_says_failed(self):
        report = self.stub("report", "exit 1")
        line = "import json, sys; sys.path.append(sys.argv[1]); import ci_watch as c; print(json.dumps(c.triage('o', 'r', 1)))"
        run = lambda: subprocess.run([sys.executable, "-I", "-c", line, str(SRC / "fleet")], env=self.env | {"TECHNE_CI_REPORT": report}, capture_output=True, text=True, timeout=60)  # noqa: E731
        ci = self.state / "ci"
        ci.mkdir()
        self.addCleanup(ci.chmod, 0o755)
        ci.chmod(0o555)
        r = run()
        self.assertEqual((r.returncode, self.started()), (0, []), r)
        told = json.loads(r.stdout)
        self.assertEqual((told["state"], "PermissionError" in told["why"]), ("failed", True), r)
        self.halt()
        self.assertEqual(json.loads(run().stdout)["state"], "waiting", "asked again after the stop")

    def test_ci_watch_does_not_give_up_on_a_triage_while_stopped(self):
        line = "import json, sys; sys.path.append(sys.argv[1]); import ci_watch as c; k = {'triage': {'state': 'waiting', 'at': 1, 'since': 1}}; c.retriage('o', 'r', 1, k, lambda: None); print(k['triage']['state'])"
        run = lambda: subprocess.run([sys.executable, "-I", "-c", line, str(SRC / "fleet")], env=self.env, capture_output=True, text=True, timeout=60).stdout.strip()  # noqa: E731
        self.halt()
        self.assertEqual(run(), "waiting")
        self.stop_file.unlink()
        self.assertEqual(run(), "failed")

    def test_rotate_and_handoff(self):
        (self.state / "orchestrator.session").write_text(SIDS[0] + "\n")
        mark = self.state / "orchestrator.rotate"
        self.halt()
        r = self.fleet("--now", script="rotate.sh")
        self.assertEqual((r.returncode, mark.exists(), "no rotation: " + SAID in r.stderr), (1, False, True), r)
        r = self.fleet("--resume", script="handoff.sh")
        self.assertEqual((r.returncode, "no handoff taken: " + SAID in r.stderr), (1, True), r)
        self.stop_file.unlink()
        self.assertEqual((self.fleet("--now", script="rotate.sh").returncode, mark.exists()), (0, True))
        self.assertNotIn(SAID, self.fleet("--resume", script="handoff.sh").stderr)

    def test_the_two_trials_with_real_engines_are_refused(self):
        self.halt()
        r = self.fleet(script="attack_live.sh", FLEET_AGY="/bin/false", FLEET_COPILOT="/bin/false")
        self.assertEqual((r.returncode, SAID in r.stderr), (1, True), r)
        demo = ROOT / "scripts/handoff-demo.sh"
        r = subprocess.run(["bash", str(demo)], env=self.env | {"DEMO_DIR": str(self.top / "demo")}, capture_output=True, text=True)
        self.assertEqual((r.returncode, SAID in r.stderr, (self.top / "demo").exists()), (1, True, False), r)

    # --- headless jobs ---

    def credit(self, body):
        """What `fleet headless` needs; BODY is what its claude does. Its name counts up by itself."""
        repo = self.top / "repo"
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run([*git, *args], env=self.env, check=True)
        (self.top / "api").mkdir()
        (self.top / "api/settings.json").write_text('{"apiKeyHelper": "x"}')
        claude = script(self.top / "stubs/claude", f"#!/bin/bash\n[[ $1 != --version ]] || {{ echo '2.1.400 (Claude Code)'; exit; }}\necho claude >>{self.starts}\ncat >/dev/null\n{body}\n")
        ant = script(self.top / "stubs/ant", "#!/bin/bash\necho '{}'; echo token\n")
        env = {"FLEET_CLAUDE": claude, "FLEET_ANT": ant, "FLEET_HEADLESS_CONFIG": str(self.top / "api"), "FLEET_HEADLESS_REAP_S": "1"}
        return lambda name, *more: self.fleet(name, str(self.brief(name)), "--repo", str(repo), *(more or ("--wait",)), script="headless.sh", **env)

    RESULT = """echo '{"type":"result","subtype":"success","total_cost_usd":0.1,"session_id":"s-1","result":"%s"}'"""

    def test_headless(self):
        run = self.credit(self.RESULT % "FINAL REPORT: done")
        names = iter(("a", "b"))
        r = self.gate(lambda: run(next(names)), says="headless job a refused: " + SAID)
        self.assertEqual(r.returncode, 0, r)
        self.assertFalse((self.state / "headless/a").exists())

    def test_headless_is_not_resumed(self):
        """Nor does a runner that starts late begin: each run asks."""
        halt = f"echo x >{self.stop_file}\n"
        run = self.credit(halt + self.RESULT % "Working.")
        r = run("a")
        self.assertEqual((r.returncode, self.started()), (1, ["claude"]), r)
        job = json.loads((self.state / "headless/a/job.json").read_text())
        self.assertEqual((job["state"], job["result"], job["resumes"]), ("finished", "stopped", 1))
        self.stop_file.unlink()
        script(self.top / "stubs/claude", f"#!/bin/bash\n[[ $1 != --version ]] || {{ echo '2.1.400 (Claude Code)'; exit; }}\necho claude >>{self.starts}\n{self.RESULT % 'Working.'}\n")
        run("b")
        self.assertGreater(len(self.started()), 3, "with no stop it is resumed")

    def test_a_real_headless_job_is_ended_with_its_record(self):
        run = self.credit("sleep 1000")
        self.assertEqual(run("a", "--budget", "1").returncode, 0)
        self.assertTrue(wait_for(self.started))
        r = self.stop(FLEET_STOP_WAIT_S="15")
        self.assertStopped(r)
        job = json.loads((self.state / "headless/a/job.json").read_text())
        self.assertEqual((job["state"], job["result"]), ("finished", "stopped"), r.stdout)
        self.assertTrue((self.top / "repo/.claude/worktrees/headless-a").is_dir())
        self.assertEqual(len(self.started()), 1)

    # --- delegate jobs ---

    def engine(self, body="echo ANSWER", **more):
        repo = self.top / "repo"
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run([*git, *args], env=self.env, check=True)
        env = {"FLEET_AGY": self.stub("agy", body), "FLEET_COPILOT": "/none", "FLEET_SYSTEMD_RUN": "none", "FLEET_HOOK_DIR": str(SRC / "hooks")}
        env |= {"FLEET_AGY_MODELS": "gemini-4-hydrogen-high\ngemini-4-hydrogen-medium", "FLEET_DELEGATE_POLL": "0.5", "FLEET_SEND_CMD": "/bin/true"}
        (self.top / "task.md").write_text("Look at it.\n")
        return lambda *args, **e: self.fleet(*(args or ("--engine", "agy", "--kind", "research", "--dir", str(repo), str(self.top / "task.md"))), script="delegate.sh", **(env | more | e))

    def test_delegate(self):
        r = self.gate(self.engine(), says="delegate refused: " + SAID)
        self.assertIn("status=ok", r.stdout)

    def test_a_delegate_whose_copy_is_made_while_the_stop_comes(self):
        git = shutil.which("git")
        delegate = self.engine()
        script(self.top / "front/git", f"#!/bin/bash\necho x >{self.stop_file}\nexec {git} \"$@\"\n")
        for how in ((), ("--interactive", "--engine", "agy", "--kind", "research", "--dir", str(self.top / "repo"), str(self.top / "task.md"))):
            with self.subTest(how[:1]):
                r = delegate(*how, PATH=f"{self.top}/front:{os.environ['PATH']}")
                self.assertEqual(self.started(), [], r)
                self.assertIn(SAID, r.stderr)
                self.assertIn("status=stopped", r.stdout)
                self.stop_file.unlink()

    LANE = r"""rule=$(printf '─%.0s' $(seq 60))
draw() { printf '\033[2J\033[H  Antigravity CLI stub\n%s\n%s\n>\n%s\n? for shortcuts\n' "$1" "$rule" "$rule"; }
draw ''; while IFS= read -r line; do [[ -z $line ]] || { echo line >>STARTS; draw "$rule
> $line
12 in | 7 out
  ANSWER"; }; done"""

    def test_a_lane_is_ended_and_gets_no_message_once_stopped(self):
        delegate = self.engine(self.LANE.replace("STARTS", str(self.starts)))
        r = delegate("--interactive", "--engine", "agy", "--kind", "research", "--dir", str(self.top / "repo"), str(self.top / "task.md"))
        ident = re.search(r"id=(\S+)", r.stdout)[1]
        meta = self.state / "delegate" / ident / "meta.json"
        self.assertTrue(wait_for(lambda: json.loads(meta.read_text()).get("status") == "idle", 30), r)
        time.sleep(1)
        before = self.started()
        self.halt()
        r = delegate("msg", ident, "one more")
        self.assertEqual((r.returncode, r.stdout, self.started()), (1, "stopped\n", before), r)
        self.stop_file.unlink()
        r = delegate("msg", ident, "one more")
        self.assertEqual(r.stdout, "sent\n", r)
        pid = int(self.tmux("list-panes", "-a", "-F", "#{pane_pid}"))
        r = self.stop()
        self.assertStopped(r)
        self.assertEqual((running(pid), f"ending: delegate {ident}" in r.stdout), (False, True))

    # --- the launcher and the app's buttons ---

    def launcher(self, *args, **env):
        env = {"KLEPSYDRA_TMUX_SOCKET": "stop-test", "KLEPSYDRA_TMUX_CONF": "/dev/null", "KLEPSYDRA_CLAUDE": "sleep 1000", "KLEPSYDRA_WT": "/bin/false", "XDG_RUNTIME_DIR": str(self.top / "run")} | env
        r = subprocess.run(["bash", str(SRC / "hooks/klepsydra-launch.sh"), *args], env=self.env | env, capture_output=True, text=True, timeout=90)
        self.starts.write_text("".join(f"{p}\n" for p in self.panes()))
        return r

    def test_the_launcher_starts_no_session(self):
        attached = self.top / "attached"
        for how in ((), ("copilot",), ("agy", "gemini-4-hydrogen-high")):
            with self.subTest(how[:1]):
                self.halt("night", "AJ")
                r = self.launcher("new", str(self.top / "repo"), *how)
                self.assertEqual((r.returncode, self.started()), (1, []), r)
                self.assertRegex(r.stderr, f"^Not started: {SAID}.* by AJ: night")
        self.assertFalse(attached.exists())
        self.stop_file.unlink()
        # The window opens, whatever the terminal tab does after it: the one with no client is undone, so a
        # stand-in client shows the session.
        self.window("sleep 1000")
        client = subprocess.Popen(["script", "-qec", f"{TMUX} -L stop-test attach", "/dev/null"], env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        self.reap(client)
        self.assertTrue(wait_for(lambda: self.tmux("list-clients", "-F", "x")))
        r = self.launcher("new", str(self.top / "repo"))
        self.assertEqual((r.returncode, len(self.started())), (0, 2), r)
        # The stop comes after its first look.
        script(self.top / "front/tmux", f"#!/bin/bash\n[[ \" $* \" != *' has-session '* ]] || echo x >{self.stop_file}\nexec {TMUX} \"$@\"\n")
        r = self.launcher("new", str(self.top / "repo"), PATH=f"{self.top}/front:{os.environ['PATH']}")
        self.assertEqual((r.returncode, len(self.started())), (1, 2), r)
        self.assertIn("Not started: " + SAID, r.stderr)

    def test_a_server_that_an_agent_starts_has_none_of_its_names(self):
        """Every later window copies them, a person's too, and fleet stop would take the person for an agent."""
        names = {"CLAUDECODE": "1", "KLEPSYDRA_AGENT": "heph", "KLEPSYDRA_SESSION": SIDS[0], "KLEPSYDRA_SUCCEEDS": SIDS[1], "KLEPSYDRA_HEADLESS": "1"}
        held = lambda: [n for n in names if f"{n}=" in self.tmux("show-environment", "-g")]  # noqa: E731
        # Its tab attaches, so that the launcher keeps the session it opened.
        tab = script(self.top / "stubs/wt", f"#!/bin/bash\nsetsid script -qec '{TMUX} -L stop-test attach' /dev/null </dev/null >/dev/null 2>&1 &\n")
        (self.top / "run").mkdir()
        r = self.launcher("new", str(self.top / "repo"), KLEPSYDRA_WT=tab, **names)
        self.assertEqual((r.returncode, len(self.started()), held()), (0, 1, []), r)
        self.tmux("kill-server")
        r = subprocess.run(["bash", "-uc", f". {SRC}/fleet/lib.sh; t new-session -d 'sleep 1000'"], env=self.env | names, capture_output=True, text=True)
        self.assertEqual((r.returncode, held()), (0, []), r)

    def test_the_wall_starts_no_wrap_up(self):
        self.halt()
        r = self.launcher("wrapup", "/x", "%1", "1", "1")
        self.assertEqual((r.returncode, "Not started: " + SAID in r.stderr), (1, True), r)
        self.stop_file.unlink()
        self.assertNotIn(SAID, self.launcher("wrapup", "/x", "%1", "1", "1").stderr)

    def test_the_launchers_recover(self):
        fleet = self.top / "fbin/fleet"
        script(fleet, f"#!/bin/bash\n[[ $* == *--dry-run* ]] || echo recover >>{self.top}/recovered\necho plan\n")
        self.halt()
        r = self.launcher("recover", FLEET_BIN=str(fleet.parent))
        self.assertEqual((r.returncode, "Not started: " + SAID in r.stderr), (1, True), r)
        self.stop_file.unlink()
        self.assertEqual(self.launcher("recover", FLEET_BIN=str(fleet.parent)).returncode, 0)
        self.assertTrue(wait_for((self.top / "recovered").exists))
        self.assertEqual((self.top / "recovered").read_text(), "recover\n")


# By the test that catches it: (what breaks, the file, the text, its replacement everywhere in it)
STOP, LIB = "fleet/stop.sh", "fleet/lib.sh"
MUTANTS = {
    "Starters.test_launch": [("launch: no check", "fleet/launch.sh", "stopped_out\n", ":\n")],
    "Starters.test_launch_that_waits_for_its_lock_while_the_stop_comes": [("launch: no second check", "fleet/launch.sh", "stopped_out\nbefore=", "before=")],
    "Starters.test_relaunch_fresh": [("relaunch: no check", "fleet/relaunch-fresh.sh", '! stop_refuses "relaunch of $name refused" || exit 1\n', "")],
    "Starters.test_a_move_under_way": [("fresh: no check", LIB, '  ! stop_refuses "no fresh session for $name" || return 1\n', "")],
    "Starters.test_fresh_now": [("fresh-now: no check", "fleet/fresh-now.sh", '! stop_refuses "no fresh sessions" || exit 1\n', "")],
    "Starters.test_recover": [("recover: no check", "fleet/recover.sh", "! stop_refuses", "! false")],
    "Starters.test_recover_that_is_overtaken_by_a_stop_launches_no_more": [("recover: asked once", "fleet/recover.sh", '! stop_refuses "recover ended early" || exit 1', ":")],
    "Starters.test_tmux_watch": [("tmux-watch: no check", "fleet/tmux-watch.sh", "if fleet_stopped; then", "if false; then")],
    "Starters.test_send": [("send: no check", "fleet/send.sh", 'if stop_refuses "message not sent"; then', "if false; then")],
    "Starters.test_the_resume_service": [("resume: no check", "fleet/resume-at-reset.sh", "fleet_stopped && break; ", "")],
    "Starters.test_the_resume_service_stops_between_two_panes": [("resume: asked once a pass", "fleet/resume-at-reset.sh", "do fleet_stopped && break; one", "do one")],
    "Starters.test_a_scheduled_job_is_kept_and_goes_after_the_start": [
        ("schedule: no check", "fleet/schedule.py", "halted = stopped()", "halted = None"),
        ("schedule: a held job counts as sent", "fleet/schedule.py", 'result = "stopped"', 'result = "kept"'),
    ],
    "Starters.test_ci_watch": [("ci watch: no check", "fleet/ci_watch.py", "if held := halted():", "if held := None:")],
    "Starters.test_ci_watch_does_not_give_up_on_a_triage_while_stopped": [("ci watch: gives up", "fleet/ci_watch.py", "    if stopped():\n        return\n", "")],
    "Starters.test_rotate_and_handoff": [
        ("rotate: no check", "fleet/rotate.sh", '  ! stop_refuses "no rotation" || exit 1\n', ""),
        ("handoff: no check", "fleet/handoff.sh", '    ! stop_refuses "no handoff taken" || exit 1\n', ""),
    ],
    "Starters.test_the_two_trials_with_real_engines_are_refused": [("attack_live: no check", "fleet/attack_live.sh", '! stop_refuses "no engine started" || exit 1\n', "")],
    "Starters.test_headless": [("headless: no check", "fleet/headless.sh", '! stop_refuses "headless job $name refused" || exit 2\n', "")],
    "Starters.test_headless_is_not_resumed": [("headless: resumed", "fleet/headless.sh", 'if stop_refuses "headless job $name does not go on"; then', "if false; then")],
    "Starters.test_delegate": [("delegate: no check", "fleet/delegate.sh", '! stop_refuses "delegate refused" || exit 2\n', "")],
    "Starters.test_a_delegate_whose_copy_is_made_while_the_stop_comes": [
        ("delegate: no second check", "fleet/delegate.sh", 'if stop_refuses "delegate $id not started"; then RUN_STATUS', "if false; then RUN_STATUS"),
        ("delegate: no second check for a lane", "fleet/delegate.sh", 'if stop_refuses "delegate $id not started"; then\n', "if false; then\n"),
    ],
    "Starters.test_a_lane_is_ended_and_gets_no_message_once_stopped": [
        ("delegate: a message goes", "fleet/delegate.sh", '  ! stop_refuses "message to delegate $id not sent" || { echo stopped; return 1; }\n', ""),
        ("a lane is not found", STOP, 'item delegate "$lane" "$id" "$pid" -', ":"),
    ],
    "Starters.test_the_launcher_starts_no_session": [
        ("launcher: no check", "hooks/klepsydra-launch.sh", "  not_stopped\n  [[ -d $dir ]]", "  [[ -d $dir ]]"),
        ("launcher: no second check", "hooks/klepsydra-launch.sh", "  not_stopped # asked again: fleet stop --all may have run since\n", ""),
    ],
    "Starters.test_the_launchers_recover": [("launcher: recovers", "hooks/klepsydra-launch.sh", "  not_stopped\n  if [[ -e $lock ]]", "  if [[ -e $lock ]]")],
    "Reader.test_what_means_stopped": [
        ("sh: only what reads", "fleet/stopped.sh", "if [[ ! -e $f && ! -L $f ]]; then", "if [[ ! -s $f ]]; then"),
        ("py: only what reads", "fleet/stopped.py", "if not os.path.lexists(path):", "if not os.path.isfile(path):"),
        ("sh: a control character told", "fleet/stopped.sh", "why=${why//[[:cntrl:]]/ }", "why=$why"),
    ],
    "Reader.test_a_folder_that_cannot_be_looked_into_means_stopped": [
        ("sh: not seen is not there", "fleet/stopped.sh", "[[ -d $d && -x $d ]] && return 1", "return 1"),
        ("py: not seen is not there", "fleet/stopped.py", "if os.path.isdir(above) and os.access(above, os.X_OK):", "if True:"),
    ],
    "Reader.test_a_missing_reader_means_stopped": [
        ("lib: no reader, not stopped", LIB, 'is missing), so nothing starts."; }', 'is missing), so nothing starts."; return 1; }'),
        ("launcher: no reader, not stopped", "hooks/klepsydra-launch.sh", 'Run: fleet install"; }\n  # shellcheck source=fleet/stopped.sh', 'Run: fleet install"; return 1; }\n  # shellcheck source=fleet/stopped.sh'),
    ],
    "Stop.test_it_ends_every_agent_of_the_fleet_and_no_other_window": [
        ("the file last", STOP, "  local tmp\n  [[ -e $STOP_F", "  local tmp\n  (( ${pass:-0} )) || return 1\n  [[ -e $STOP_F"),
        ("he goes first", STOP, 'if (( ${#others[@]} && pass <= PASSES / 2 )); then end_all "${others[@]}"', "if false; then :"),
        ("a pane stays as a crash", STOP, "remain-on-exit off", "remain-on-exit failed"),
        ("any pane", STOP, 'if [[ -z $name ]]; then OTHERS+=', 'if false; then OTHERS+='),
        ("any window of a lane's name", STOP, " && -f $FLEET_STATE/delegate/${BASH_REMATCH[1]}/meta.json ]]", " ]]"),
        ("headless jobs stay", STOP, "  look_headless\n", ""),
        ("delegate jobs stay", STOP, "  look_delegates\n", ""),
        ("a later stop takes the words", STOP, "[[ -f $STOP_F && ! -s $STOP_F ]]", "[[ -f $STOP_F ]]"),
    ],
    "Stop.test_an_agent_that_ignores_the_signal_is_killed_with_what_it_started": [("no kill", STOP, 'send_sig KILL "${TREE[@]}"', ":")],
    "Stop.test_scopes_are_stopped_by_name_and_only_those_on_record": [
        ("any scope a record names", STOP, "[[ $1 =~ ^fleet-(headless|delegate)-[A-Za-z0-9._-]+-[0-9]+$ ]] || return 1", "[[ $1 != - ]] || return 1"),
        ("no scope stopped", STOP, "--user stop --no-block", "--user show"),
    ],
    "Stop.test_a_scope_it_told_to_stop_is_asked_about_to_the_end": [("forgotten once told", STOP, "  look_loose\n  look_ended\n", "  look_loose\n")],
    "Stop.test_a_triage_past_its_time_leaves_nothing": [("the script alone ends", "fleet/ci_watch.py", '"timeout", "-k", "10"', '"timeout", "--foreground", "-k", "10"')],
    "Stop.test_a_systemd_that_does_not_answer_is_not_an_empty_scope": [("no answer is none", STOP, '|| trouble "systemd did not say whether $1', '|| : "systemd did not say whether $1')],
    "Stop.test_finished_delegates_cost_one_question": [
        ("a question for each record", STOP, "[[ -n $UNITS_SAID ]] || units_now", "units_now"),
        ("a jq for each record", STOP, '    text=""\n', '    text="$(jq . "$f")"\n'),
        ("a finished job is a doubt", STOP, "[[ $2 == 1 || $TROUBLE ==", "[[ $TROUBLE =="),
        ("what a finished job left stays", STOP, 'scope_runs "$unit" "$over" ||', '[[ $over == 0 ]] && scope_runs "$unit" "$over" ||'),
    ],
    "Stop.test_records_that_no_program_can_read_are_a_doubt": [("no reader, no jobs", STOP, "2>/dev/null || printf '!\\n'", "2>/dev/null || :")],
    "Stop.test_a_window_that_only_names_an_agent_stays": [
        ("the start command is enough", STOP, '        1) name="" ;;\n', ""),
        ("any program with the word", STOP, "[[ ${argv[0]##*/} == env ]] ||", "true ||"),
    ],
    "Stop.test_a_window_that_names_one_agent_and_has_the_names_of_another_stays": [
        ("any agent's names do", STOP, """ && $env == *$'\\n'"KLEPSYDRA_SESSION=$2"$'\\n'*""", ""),
    ],
    "Stop.test_agents_that_outlive_their_tmux_server_end_too": [
        ("only panes are looked at", STOP, "  look_triages\n  look_loose\n", "  look_triages\n"),
        ("what was launched counts twice", STOP, '    tree "$pid" && seen_pids+="${TREE[*]%%:*} "\n    kind=worker', "    kind=worker"),
    ],
    "Stop.test_an_agent_in_its_pane_is_named_once": [("a pane's agent counts twice", STOP, '    [[ $seen_pids != *" $pid "* ]] || continue\n    at=', "    at=")],
    "Stop.test_the_orchestrator_goes_last_without_a_server_too": [
        ("only his name", STOP, ' && $pid != "$orch" ]] || kind=orchestrator', " ]] || kind=orchestrator"),
        ("only his record", STOP, '[[ $LAUNCHED != "$FLEET_ORCH_NAME" && $pid != "$orch" ]]', '[[ $pid != "$orch" ]]'),
    ],
    "Stop.test_the_agents_of_another_fleet_stay": [
        ("any fleet's", STOP, 'server_in "$env" >/dev/null && ', ""),
        ("the server's name alone", STOP, '[[ $(readlink -m -- "$sock") == "$SOCK_F" ]]', '[[ ${sock##*/} == "$FLEET_SOCK" ]]'),
    ],
    "Stop.test_an_agent_that_sees_other_files_is_of_another_fleet": [("the path alone", STOP, " && [[ /proc/$1/ns/mnt -ef /proc/self/ns/mnt ]] || return 1", " || return 1")],
    "Stop.test_an_agent_outside_its_pane_that_does_not_read_is_named": [("passed over", STOP, 'env=$(proc_env "$1" /proc) || return 2', 'env=$(proc_env "$1" /proc) || return 1'), ("named twice", STOP, '        seen_pids+="$pid "\n        continue', "        continue")],
    "Stop.test_the_stop_file_waits_for_no_tmux": [("a question first", STOP, "  local v server env=\"\"\n", "  local v server env=\"\"\n  t display-message -p x >/dev/null 2>&1\n")],
    "Who.test_his_call_leaves_while_the_tmux_server_hangs": [("a question first", STOP, "  local v server env=\"\"\n", "  local v server env=\"\"\n  t display-message -p x >/dev/null 2>&1\n")],
    "Stop.test_a_recorded_session_taken_up_elsewhere_is_left_and_named": [
        ("the names are enough", STOP, """  [[ $argv == *$'\\n--session-id\\n'"$sid"$'\\n'* ]]\n}""", "  :\n}"),
        ("left without a word", STOP, '    trouble "the session of', '    : "the session of'),
    ],
    "Stop.test_a_recorded_session_in_its_own_pane_is_no_doubt": [
        ("what was found counts twice", STOP, '    pid=$(session_pid "$sid") && [[ $seen_pids != *" $pid "* ]] || continue\n', '    pid=$(session_pid "$sid") || continue\n'),
        ("a process that ended runs", STOP, "2>/dev/null || continue # ended, and its", "2>/dev/null # ended, and its"),
    ],
    "Stop.test_a_tmux_server_that_hangs_does_not_hang_the_stop": [
        ("its output is waited for", STOP, ' | timeout "$((ASK_S + 2))" cat\n', "\n"),
        ("agents in its panes are missed", STOP, "  look_triages\n  look_loose\n", "  look_triages\n"),
    ],
    "Stop.test_the_scope_of_the_tmux_server_is_not_stopped": [
        ("stops it", STOP, '    if [[ $u == "${srv##*/}" ]]; then', "    if false; then"),
        ("nobody asks", STOP, "  (( ${#units[@]} == 0 )) || spare_server\n", ""),
        ("spared without a word", STOP, "${SPARED:+; $SPARED}", ""),
    ],
    "Stop.test_a_window_whose_environment_does_not_read_is_left_and_named": [
        ("unread is an agent", STOP, "[[ -z $UNREAD ]] || return 2", "[[ -z $UNREAD ]] || return 0"),
        ("unread is not said", STOP, "[[ -z $UNREAD ]] || return 2", "[[ -z $UNREAD ]] || return 1"),
    ],
    "Stop.test_an_agent_on_its_way_is_one": [
        ("only the environment", STOP, "grep -qxF fleet-oom; } && return 0", "grep -qxF fleet-oom; } && :"),
        ("a shell that just began is a person's", STOP, "(( age < 5 )) || return 1", "return 1"),
    ],
    "Stop.test_a_lane_is_the_process_on_record": [("any window of a lane's name and command", STOP, '=~ ^("$pid")?$', "=~ ^")],
    "Stop.test_a_pane_that_was_given_another_process_stays": [("the pane's number is enough", STOP, '"#{==:#{pane_pid},${p#* }}"', '"1"')],
    "Stop.test_a_terminal_that_closes_does_not_cut_it_short": [("HUP ends it", STOP, "trap '' HUP PIPE", "trap '' PIPE"), ("PIPE ends it", STOP, "trap '' HUP PIPE", "trap '' HUP")],
    "Stop.test_a_stop_file_that_goes_while_it_stops_is_written_again": [
        ("not written again", STOP, "  ! stop_there || return 0\n", "  return 0\n"),
        ("no look after", STOP, "event=fleet.stop.file_rewritten file=\"$STOP_F\" 2>/dev/null\n  return 1", "event=fleet.stop.file_rewritten file=\"$STOP_F\" 2>/dev/null\n  return 0"),
    ],
    "Stop.test_a_launch_that_asked_while_the_file_was_gone_is_waited_for": [
        ("one turn at the lock is enough", STOP, "        launched=0 # a launch", "        : # a launch"),
        ("no turn after the last pass", STOP, "    (( launched )) || { launches_done && launched=1; }\n    look\n  fi\n", "    look\n  fi\n"),
    ],
    "Stop.test_a_stop_file_that_goes_and_cannot_be_written_is_no_stop": [("says stopped", STOP, "  if ! stop_there; then", "  if false; then")],
    "Stop.test_a_stop_that_meets_a_start_has_the_last_word": [
        ("a start is another stop", STOP, "for _ in 1 2 3; do\n    flock -n", "for _ in 1; do\n    flock -n"),
        ("no lock that says a start runs", STOP, 'flock -w 5 "$begin"', "false"),
    ],
    "Stop.test_a_process_names_only_its_own_agents_scope": [("any scope a process is in", STOP, '[[ $p == "fleet-$1-"* && ${p#"fleet-$1-"} =~ ^[0-9]+\\.scope$ ]]', "[[ $p == *.scope ]]")],
    "Stop.test_a_scope_that_is_stopping_has_not_stopped": [("stopping is stopped", STOP, "(active|activating|deactivating|reloading)", "(active)"), ("scopes not waited for", STOP, '  if any_alive "${procs[@]}" "${later[@]}" || any_unit "${units[@]}"; then', '  if any_alive "${procs[@]}" "${later[@]}"; then')],
    "Stop.test_a_record_that_does_not_read_hides_no_job": [
        ("an unread record skipped", STOP, 'catch "?\\t\\($f)"', "catch empty"),
        ("an old one is trouble for ever", STOP, "-mmin -1680", ""),
    ],
    "Stop.test_a_ci_triage_ends_and_the_watch_goes_on": [
        ("a triage stays", STOP, "  look_triages\n", ""),
        ("the watch ends too", STOP, '[[ $kind != triage ]] || TREE=', "true || TREE="),
        ("no record of a triage", "fleet/ci_watch.py", "    mark.write_text(", "    str("),
        ("the one it ended has failed", "fleet/ci_watch.py", "if got.returncode and (held := halted()):", "if got.returncode and (held := None):"),
    ],
    "Who.test_a_server_that_an_agents_shell_started_makes_no_window_an_agents": [
        ("the server's names are the caller's", STOP, "[[ -z ${!v:-} || $env == ", "[[ -z ${!v:-} || x == "),
        ("any server", STOP, '[[ -n $server && " ${ABOVE[*]} " == *" $server "* ]] &&', "[[ -n $server ]] &&"),
        ("a server of any name", STOP, '[[ $(readlink -m -- "$sock") == "$SOCK_F" ]] && printf', "printf"),
        ("any name", STOP, '"$v=${!v}"$', '"$v="*$'),
    ],
    "Starters.test_a_server_that_an_agent_starts_has_none_of_its_names": [
        ("launcher: its names stay", "hooks/klepsydra-launch.sh", "unset KERYX_VOICE CLAUDECODE ", "unset KERYX_VOICE "),
        ("launcher: a headless job's stays", "hooks/klepsydra-launch.sh", "KLEPSYDRA_SUCCEEDS KLEPSYDRA_HEADLESS\n", "KLEPSYDRA_SUCCEEDS\n"),
        ("t: its names stay", LIB, "FLEET_RUN_ID CLAUDECODE KLEPSYDRA_AGENT", "FLEET_RUN_ID KLEPSYDRA_AGENT"),
    ],
    "Starters.test_ci_watch_with_no_room_for_its_record_says_failed": [
        ("ci watch: raises", "fleet/ci_watch.py", "    except OSError as e:\n        # No room", "    except ZeroDivisionError as e:\n        # No room"),
        ("ci watch: gives a stopped one up", "fleet/ci_watch.py", "return halted() or {", "return {"),
    ],
    "Who.test_a_command_that_left_its_worker_is_known_by_its_scope": [("its scope not asked", STOP, "${env##*/} == fleet-*.scope", "x == y"), ("his own call refused", STOP, "klepsydra-stop-", "fleet-stop-")],
    "Starters.test_the_wall_starts_no_wrap_up": [("launcher: wraps up", "hooks/klepsydra-launch.sh", "  not_stopped # it starts a turn\n", "")],
    "Stop.test_a_job_that_is_over_is_no_agent": [
        ("every record a job", STOP, 'select(.state == "running") | ', ""),
        ("a number alone", STOP, '[[ $pid =~ ^[1-9][0-9]*$ ]] && alive "$pid:$start" || pid=-', "[[ $pid =~ ^[1-9][0-9]*$ ]] || pid=-"),
    ],
    "Stop.test_a_start_that_slipped_through_ends_too": [("one pass", STOP, "pass <= PASSES; pass++", "pass <= 1; pass++")],
    "Stop.test_a_launch_that_holds_its_lock_is_waited_for": [("no wait for a launch", STOP, 'flock -w "$WAIT_S" "$launches"', ":")],
    "Stop.test_a_launch_that_never_lets_go_of_its_lock_is_a_doubt": [("a launch on its way is no doubt", STOP, '  return "$rc"\n', "  return 0\n")],
    "Stop.test_it_names_what_it_could_not_end_and_does_not_call_it_stopped": [("says stopped", STOP, "  if ! nothing_left; then\n    for it", "  if false; then\n    for it"), ("waits for the others for ever", STOP, "pass <= PASSES / 2", "1")],
    "Stop.test_a_tmux_server_that_does_not_answer_is_not_an_empty_one": [("no answer is none", STOP, '    trouble "the fleet', '    : "the fleet')],
    "Stop.test_a_row_counts_only_for_the_session_that_runs_in_its_pane_now": [
        ("a row is enough", STOP, 'in_pane "$id" "$pid" "$sid" && break', "break"),
        ("a card is enough", STOP, '&& pid=$(session_pid "$3") && tree "$2" && in_tree "$pid"', ""),
        ("no session by hand", STOP, 'runs=$(pane_claude "$1") && [[ $runs == "$3" ]] && return 0', ":"),
    ],
    "Stop.test_a_record_of_an_older_server_is_not_the_orchestrator": [("the record alone", STOP, '[[ -n $orch ]] && orch_runs || orch=""', ":")],
    "Stop.test_a_state_folder_that_takes_no_file_still_ends_the_agents_and_says_so": [
        ("ends at the file", STOP, "    wrote=0\n", "    exit 1\n"),
        ("says stopped", STOP, "  if ! stop_there; then", "  if false; then"),
    ],
    "Stop.test_a_full_disk_leaves_an_empty_file_which_means_stopped": [
        ("a list on the disk", STOP, "done < <(printf '%s\\n' \"$out\")", 'done <<<"$out"'),
        ("written whole or not at all", STOP, '[[ -e $STOP_F || -L $STOP_F ]] || (umask 077; set -C; : >"$STOP_F") 2>/dev/null\n', '[[ -s $STOP_F ]] || (umask 077; set -C; echo x >"$STOP_F") 2>/dev/null || { rm -f "$STOP_F"; return 1; }\n'),
    ],
    "Stop.test_a_second_stop_leaves_the_first_to_it": [("no lock", STOP, '[[ -n $lock ]] && ! stop_lock "$lock"', "false"), ("start below a stop", STOP, '2>/dev/null && ! flock -n "$lock"; then\n    err "fleet stop', '2>/dev/null && false; then\n    err "fleet stop')],
    "Stop.test_a_dry_run_names_them_and_changes_nothing": [("a dry run is one", STOP, "if (( dry )); then", "if false; then"), ("a dry run logs", STOP, "|| FLEET_LOG=/dev/null", "|| :")],
    "Stop.test_without_all_it_says_how_and_does_nothing": [("no --all needed", STOP, '(( all )) || { err "$USAGE"; exit 2; }', ":")],
    "Stop.test_half_a_test_environment_is_refused": [
        ("no check", STOP, "whole_environment || exit 2", ":"),
        ("a link is a test", STOP, '"$(readlink -f -- "$FLEET_STATE")/"', '"$FLEET_STATE/"'),
        ("the server's name alone", STOP, '$FLEET_SOCK == klepsydra && ${TMUX_TMPDIR:-/tmp} -ef /tmp && ', "$FLEET_SOCK == klepsydra && "),
        ("the home not asked", STOP, " && $HOME -ef $home ]]", " ]]"),
        ("a test's state, any server", STOP, "[[ $FLEET_SOCK != klepsydra ]] && return 0", "return 0"),
        ("the live state, any server", STOP, "[[ $FLEET_SOCK == klepsydra && ${TMUX", "[[ ${TMUX"),
    ],
    "Who.test_a_worker_is_refused_whatever_it_takes_out_of_its_environment": [
        ("anyone", STOP, '[[ $CALLER != agent ]] || { err "a worker', '[[ x ]] || { err "a worker'),
        ("who is above not asked", STOP, "mapfile -t above < <(agents_above)", "above=()"),
        ("its environment not asked", STOP, "! agent_names || return", ":"),
        ("his one-shot is him", STOP, "| grep -qxE -- '-p|--print' || ", "| grep -q '^nothing$' || "),
        ("a headless job with his name", STOP, "[[ $env != *$'\\n'KLEPSYDRA_HEADLESS=* ]] || return", ":"),
    ],
    "Who.test_a_claude_below_his_claude_is_not_him": [("any claude below him", STOP, "(( ${#above[@]} == 1 )) || return", ":")],
    "Who.test_the_orchestrators_own_call_ends_the_others_then_him_and_goes_on_to_its_end": [
        ("it ends with him", STOP, '  on_its_own "$why"\n', "  stop_all x y; exit\n"),
        ("by hand is nobody", STOP, 'in_tree "${above[0]}" && CALLER=orchestrator', "false"),
    ],
    "Who.test_only_a_person_at_a_terminal_starts_it_again": [("any caller", STOP, "[[ $CALLER == terminal && -t 0 ]]", "[[ -t 0 ]]"), ("no terminal", STOP, "[[ $CALLER == terminal && -t 0 ]]", "[[ $CALLER == terminal ]]")],
    "Who.test_a_stop_that_cannot_be_ended_says_so": [("not looked at after", STOP, "  if fleet_stopped; then\n    err", "  if false; then\n    err")],
    "Who.test_recover_after_it_has_the_reason": [("no reason kept", STOP, '"$STOP_F.last"', '"$STOP_F.lost"'), ("any end a stop's", LIB, "(( at >= stop_at && at <= stop_end ))", "true")],
    "Who.test_the_doctor_has_one_line": [("no line", "fleet/doctor.sh", "if fleet_stopped; then\n  HALTED", "if false; then\n  HALTED"), ("the gone agents fail", "fleet/doctor.sh", "HALTED=1", "HALTED=")],
}


def mutate():
    """Caught is a mutant the tests ran against and failed on: a run that could not start proves nothing."""
    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    with tempfile.TemporaryDirectory(prefix="stop-mutant-") as d:

        def failed(n, change, tests):
            copy = Path(d) / f"m{n}"
            for folder in ("fleet", "hooks"):
                shutil.copytree(ROOT / folder, copy / folder, ignore=shutil.ignore_patterns("__pycache__", "tests", "guard"))
            if change:
                name, old, new = change
                path = copy / name
                path.write_text(path.read_text().replace(old, new))
            r = subprocess.run([sys.executable, "-I", __file__, "-f", tests], env=os.environ | {"STOP_SRC": str(copy)}, capture_output=True, text=True, timeout=400)
            shutil.rmtree(copy)
            if r.returncode != 0 and "\nFAILED (" not in r.stderr:
                raise RuntimeError(f"the tests did not run: {r.stderr[-2000:]}")
            if r.returncode and not change:
                sys.exit(f"the tests fail with no mutant:\n{r.stderr[-3000:]}")
            return r.returncode != 0

        def one(job):
            n, (tests, (what, name, old, new)) = job
            if old not in (ROOT / name).read_text():
                return f"{what}: its text is not there"
            caught = failed(n, (name, old, new), tests)
            print(f"  {'ok  ' if caught else 'FAIL'} {what}", flush=True)
            return None if caught else f"{what}: no test fails"

        mutants = [(tests, m) for tests, those in MUTANTS.items() for m in those if not only or any(tests.startswith(o) for o in only)]
        with ThreadPoolExecutor(2) as pool:  # each in a sandbox of its own
            survived = [s for s in pool.map(one, enumerate(mutants)) if s]
    print(f"{len(mutants)} mutants, {len(survived)} survived")
    for s in survived:
        print(f"  {s}", file=sys.stderr)
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(mutate()) if MUTATE else unittest.main()
