"""A test run in a box: one temporary folder for all it makes, and nothing of it left at the end.

  python3 -I fleet/tests/box.py [--check | --alone] [--sigpipe=default] COMMAND [ARGS...]

COMMAND gets TMPDIR, a new empty folder, and no way to the tmux server of the caller: TMUX and
TMUX_PANE are gone, and TMUX_TMPDIR is in the box. However the run ends (passed, failed, TERM, Ctrl-C, or one of
this program's three processes killed), the processes COMMAND left are ended, then the folder is removed.
Only KILL of the inner two at once leaves them (or of one that has not started the next yet),
and no later run looks for them: a box removes no folder but its own. The exit status is COMMAND's own.
Inside a box COMMAND just runs, and the outer box cleans up; with --check or --alone it gets a box of
its own there too, so that no check is skipped in silence.

  --check  a passed run that left a file or a process is a failure (exit 1), and each is named
  --alone  the same, and also for what is new beside the box in /tmp, /var/tmp and /dev/shm. Only
           where nothing else runs, as on CI
  --sigpipe=default  COMMAND starts with SIGPIPE at its default; else it is ignored, as GitHub's
           runner starts every step

Every suite that uses isolate.sh or isolate.py starts itself in a box; the push gate and CI put
each of their checks in one.

What is ended: the processes that descend from COMMAND, and those that carry this box's name in
their environment. A process that outlives its parent stays among them, since the box is their
reaper (PR_SET_CHILD_SUBREAPER). What is removed: the folder this process made, checked right before
(`Box.remove`). Folders of other runs are never looked for. The one thing of an earlier run a box
ends is a tmux server named fleet-test-PID whose suite PID is gone (`end_lost_servers`).

Three processes do this. The outer one is the one the caller knows, and only passes signals on. The
inner one runs COMMAND and cleans up, also when another is killed. The keeper between them cleans up
when the inner one is killed. After KILL of the outer one or the keeper the caller goes on at once, while
the inner one gives COMMAND its time to end. The outer one must not clean: a shell that starts a job and then becomes this
program leaves it that job, so what is below it need not be the run's. The other two begin with no
child, so all that ever comes below them is.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import re
import resource
import secrets
import shutil
import signal
import stat
import sys
import tempfile
import time
import traceback
from pathlib import Path

VAR = "TEST_BOX"  # in the environment of a run in a box: the box's folder
MARK = ".test-box"  # the file in it that says whose it is
GRACE = 10.0  # seconds a stopped run has to end by itself; under fleet heavy's own 30
SETTLE = 2.0  # seconds the last processes of a run that ended have to go
STOPS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
SHARED = ("/tmp", "/var/tmp", "/dev/shm")
LOST = re.compile(r"fleet-test-([1-9][0-9]*)")
# uv's lock on a script's environment, which uv makes and never removes: no test's leftover.
TOOLS = re.compile(r"uv-[0-9a-f]{16}\.lock")
PR_SET_PDEATHSIG, PR_SET_CHILD_SUBREAPER = 1, 36


def say(text: str) -> None:
    if sys.stderr is None:  # closed by the caller: print would then write to stdout
        return
    with contextlib.suppress(OSError, ValueError):  # a reader that is gone does not stop the cleaning
        print(f"box: {text}", file=sys.stderr, flush=True)


def prctl(option: int, value: int) -> None:
    if ctypes.CDLL(None, use_errno=True).prctl(option, value, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), f"prctl({option})")


# --- processes ---------------------------------------------------------------------------


def stat_of(pid: int) -> list[str] | None:
    """The fields of /proc/PID/stat after the name: state, parent, group ... (start time is [19])."""
    try:
        return Path(f"/proc/{pid}/stat").read_text(errors="replace").rsplit(") ", 1)[1].split()
    except (OSError, IndexError):
        return None


def pids() -> list[int]:
    return [int(name) for name in os.listdir("/proc") if name.isdecimal()]


def raw(pid: int, name: str) -> list[bytes]:
    """The NUL-separated parts of /proc/PID/cmdline or environ; none when it cannot be read."""
    try:
        return Path(f"/proc/{pid}/{name}").read_bytes().split(b"\0")
    except OSError:
        return []


def below(root: int) -> set[int]:
    """The live descendants of ROOT."""
    children: dict[int, list[int]] = {}
    dead = set()
    for pid in pids():
        if fields := stat_of(pid):
            children.setdefault(int(fields[1]), []).append(pid)
            if fields[0] in "ZX":
                dead.add(pid)
    found, todo = set(), [root]
    while todo:
        for pid in children.get(todo.pop(), ()):
            if pid not in found:
                found.add(pid)
                todo.append(pid)
    return found - dead


def shown(pid: int) -> str:
    text = " ".join(p.decode(errors="replace") for p in raw(pid, "cmdline") if p)
    return f"{pid} {text[:160] or '(no command line)'}"


class Handle:
    """One process for good: a signal through it can never reach another that got its number."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.fd = os.pidfd_open(pid)

    def send(self, sig: int) -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            signal.pidfd_send_signal(self.fd, sig)

    def close(self) -> None:
        os.close(self.fd)


def handles(numbers) -> list[Handle]:
    out = []
    for pid in numbers:
        with contextlib.suppress(OSError):  # gone since
            out.append(Handle(pid))
    return out


def pinned(find) -> list[Handle]:
    """Handles of the processes FIND names. It is asked again once they are held: a number whose
    process ended in between, and which another has now, is let go."""
    held = handles(find())
    still = find()
    for h in held:
        if h.pid not in still:
            h.close()
    return [h for h in held if h.pid in still]


def reap() -> dict[int, int]:
    """Every child that ended, with its status: the box is the parent of what lost its own."""
    out = {}
    with contextlib.suppress(ChildProcessError):
        while True:
            pid, status = os.waitpid(-1, os.WNOHANG)
            if pid == 0:
                break
            out[pid] = status
    return out


# --- a tmux server whose suite is gone -----------------------------------------------------


def socket_name(argv: list[bytes]) -> str | None:
    """The -L name of a tmux command line; None for any line not read with certainty."""
    args = [a.decode(errors="replace") for a in argv]
    if not args or os.path.basename(args[0]) != "tmux":
        return None
    name, i = None, 1
    while i < len(args) and args[i].startswith("-") and args[i] not in ("-", "--"):
        flags, i = args[i][1:], i + 1
        while flags:
            flag, flags = flags[0], flags[1:]
            if flag in "2CDNUdhlquv":
                continue
            if flag not in "LSTcf":
                return None
            if flags:
                value, flags = flags, ""
            elif i < len(args):
                value, i = args[i], i + 1
            else:
                return None
            if flag == "S":
                return None  # a socket by its path, whatever -L says
            if flag == "L":
                name = value
    return name


def lost_server(pid: int) -> bool:
    """Whether PID is a tmux server named fleet-test-N, exactly, whose suite N is gone."""
    try:
        if os.stat(f"/proc/{pid}").st_uid != os.getuid():
            return False
        # In another process namespace N is a number of that namespace, and says nothing here.
        if os.stat(f"/proc/{pid}/ns/pid").st_ino != os.stat("/proc/self/ns/pid").st_ino:
            return False
        if Path(f"/proc/{pid}/comm").read_text().strip() != "tmux: server":
            return False
    except OSError:
        return False
    name = socket_name(raw(pid, "cmdline"))
    match = LOST.fullmatch(name or "")
    server = stat_of(pid)
    if not match or not server:
        return False
    suite = stat_of(int(match[1]))
    # A process that started after the server has the suite's number, and is not the suite.
    return suite is None or int(suite[19]) > int(server[19])


def end_lost_servers() -> None:
    for pid in pids():
        if not lost_server(pid):
            continue
        with contextlib.suppress(OSError):
            server = Handle(pid)
            try:
                if not lost_server(pid):  # asked again now that the handle holds this very process
                    continue
                panes = pinned(lambda: below(pid))
                if not running(server):  # it ended by itself, so its number may be another's, and these that one's
                    for h in panes:
                        h.close()
                    continue
                say(f"ended a tmux server whose suite is gone: {shown(pid)}")
                end([server, *panes])
            finally:
                server.close()


def end(these: list[Handle], wait: float = 2.0) -> None:
    """TERM, then KILL for what is still there after WAIT seconds."""
    for h in these:
        h.send(signal.SIGTERM)
    until = time.monotonic() + wait
    while time.monotonic() < until and any(running(h) for h in these):
        time.sleep(0.02)
    for h in these:
        h.send(signal.SIGKILL)


def running(h: Handle) -> bool:
    fields = stat_of(h.pid)
    if not fields or fields[0] in "ZX":
        return False
    try:
        signal.pidfd_send_signal(h.fd, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


# --- the box -------------------------------------------------------------------------------


def current() -> Path | None:
    """The box this process runs in, when there is one: a name left over from a box now gone is none."""
    name = os.environ.get(VAR, "")
    if not os.path.isabs(name):
        return None
    try:
        return Path(name) if (Path(name) / MARK).is_file() else None
    except OSError:
        return None


class Box:
    def __init__(self) -> None:
        # Its real path: tmux and the suites compare paths as text.
        self.path = os.path.realpath(tempfile.mkdtemp(prefix="test-box-"))
        self.token = secrets.token_hex(16)
        (Path(self.path) / MARK).write_text(self.token)
        # In every path a test uses, so no word the fleet's guard looks for: a folder t was its tmux wrapper.
        self.tmp = os.path.join(self.path, "tmp")
        os.mkdir(self.tmp, 0o700)
        self.sockets = os.path.join(self.path, "s")  # beside it: a tmux folder there is no leftover
        os.mkdir(self.sockets, 0o700)
        made = os.lstat(self.path)
        self.id = (made.st_dev, made.st_ino)

    def why_not(self) -> str | None:
        """Why the folder may not be removed; None when it is the one this process made."""
        path = self.path
        if not path or not os.path.isabs(path) or os.path.dirname(path) == path:
            return "that is not a path of a box"
        try:
            now = os.lstat(path)
        except FileNotFoundError:
            return "it is gone already"
        except OSError as e:
            return f"it cannot be looked at ({e.strerror})"
        if not stat.S_ISDIR(now.st_mode):
            return "it is a link or a file, not a folder"
        if now.st_uid != os.getuid():
            return "it is another user's"
        if (now.st_dev, now.st_ino) != self.id:
            return "another folder stands in its place"
        if os.path.realpath(path) != path:
            return "a folder above it became a link"
        try:
            if (Path(path) / MARK).read_text() != self.token:
                return "its marker is another run's"
        except OSError:
            return "its marker is gone"
        try:
            mounts = Path("/proc/self/mountinfo").read_text(errors="surrogateescape").splitlines()
        except OSError:
            return "the mounts cannot be read"
        inside = path.replace("\\", "\\134").replace(" ", "\\040").replace("\t", "\\011").replace("\n", "\\012")
        if any(m.split()[4].startswith(inside + "/") or m.split()[4] == inside for m in mounts):
            return "something is mounted in it"
        return None

    def remove(self) -> str | None:
        """Remove the folder this process made; else why not. A folder that is gone is no trouble."""
        if why := self.why_not():
            return None if why == "it is gone already" else why

        try:
            for folder, inside, _files in os.walk(self.path):  # follows no link
                for name in inside:  # one a test closed is opened, or it could not be emptied
                    entry = os.path.join(folder, name)
                    if stat.S_ISDIR(mode := os.lstat(entry).st_mode) and mode & 0o700 != 0o700:
                        os.chmod(entry, 0o700)
            shutil.rmtree(self.path)
        except OSError as e:
            return f"{e.strerror}: {e.filename}"
        return None

    @contextlib.contextmanager
    def unless_none(self):
        """No process could be started: nothing else will remove the folder."""
        try:
            yield
        except OSError:
            self.remove()
            raise

    def members(self) -> set[int]:
        """The live processes of this run, this one and its parent aside."""
        named = os.fsencode(f"{VAR}={self.path}")  # a path need not be UTF-8
        found = below(os.getpid())
        for pid in pids():
            if pid not in found and named in raw(pid, "environ") and (fields := stat_of(pid)) and fields[0] not in "ZX":
                found.add(pid)
        return found - {os.getpid(), os.getppid()}

    def end_members(self, settle: float) -> list[str]:
        """End what the run left running; a line for each that was still there after SETTLE seconds."""
        until = time.monotonic() + settle
        while (left := self.members()) and time.monotonic() < until:
            reap()
            time.sleep(0.05)
        seen = [shown(pid) for pid in sorted(left)]
        until = time.monotonic() + 10
        while left and time.monotonic() < until:  # again, for what one of them started meanwhile
            these = pinned(self.members)
            end(these)
            for h in these:
                h.close()
            reap()
            left = self.members()
        return seen

    def close(self, settle: float) -> tuple[list[str], list[str], bool]:
        """(processes that were left, files that were left, whether all of it is gone now)."""
        ran = self.end_members(settle)
        try:
            files = sorted(name for name in os.listdir(self.tmp) if not TOOLS.fullmatch(name))
        except FileNotFoundError:
            files = []
        except OSError as e:
            files = [f"what it holds cannot be read ({e.strerror})"]
        # The folder holds the tmux that keeps a stray process off the live server: it goes last,
        # and not at all under a process that would not end.
        if still := self.members():
            say(f"{self.path} stays: these did not end: {'; '.join(map(shown, sorted(still)))}")
            return ran, files, False
        if why := self.remove():
            say(f"{self.path} was not removed: {why}")
            return ran, files, False
        return ran, files, True


def new_beside(before: dict[str, set[str]]) -> list[str]:
    out = []
    for folder, names in before.items():
        for name in sorted(n for n in listed(folder) - names if not TOOLS.fullmatch(n)):
            with contextlib.suppress(OSError):
                if os.lstat(os.path.join(folder, name)).st_uid == os.getuid():
                    out.append(os.path.join(folder, name))
    return out


def listed(folder: str) -> set[str]:
    try:
        return set(os.listdir(folder))
    except OSError:
        return set()


def begin(command: list[str], box: Box, mask, sigpipe: int, ignored: set[int]) -> int:
    """Start COMMAND in a process group of its own."""
    pid = os.fork()
    if pid:
        with contextlib.suppress(OSError):  # it may have done so itself, and moved on
            os.setpgid(pid, pid)
        return pid
    try:
        os.setpgid(0, 0)
        for sig in STOPS:
            signal.signal(sig, signal.SIG_IGN if sig in ignored else signal.SIG_DFL)
        signal.signal(signal.SIGPIPE, sigpipe)  # Python ignores these two for itself
        signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}  # tmux takes TMUX before TMUX_TMPDIR
        # npm turns on Node's compile cache, a folder in TMPDIR that nothing removes (nodejs.org/api/module.html).
        env |= {"TMPDIR": box.tmp, "TMUX_TMPDIR": box.sockets, "NODE_DISABLE_COMPILE_CACHE": "1", VAR: box.path}
        os.execvpe(command[0], command, env)
    except OSError as e:
        say(f"cannot run {command[0]}: {e.strerror}")
        os._exit(126 if isinstance(e, PermissionError) else 127)
    finally:
        os._exit(127)


def child(work) -> int:
    """A process that does WORK and ends as the wait status WORK returns, or with 125 when it fails."""
    pid = os.fork()
    if pid:
        return pid
    try:
        leave(work())
    except BaseException:
        traceback.print_exc()
    finally:
        os._exit(125)


def adopt(parent: int) -> bool:
    """Make this new process one that cleans; whether PARENT is gone already."""
    os.setsid()  # out of reach of a signal to the caller's group, which would end the cleaning
    prctl(PR_SET_CHILD_SUBREAPER, 1)
    prctl(PR_SET_PDEATHSIG, signal.SIGTERM)
    return os.getppid() != parent


def let_go() -> None:
    """A caller's lock is COMMAND's to hold, never a cleaner's."""
    for fd in listed("/proc/self/fd"):
        if int(fd) > 2:
            with contextlib.suppress(OSError):
                os.close(int(fd))


def relay(pid: int, ignored: set[int]) -> int:
    """Pass each stop on to PID until it ends; its wait status."""
    while True:
        got = signal.sigwait({signal.SIGCHLD, *STOPS})
        if (status := reap().get(pid)) is not None:
            return status
        if got in STOPS and got not in ignored:
            os.kill(pid, got)


def keep(box: Box, outer: int, supervised) -> int:
    """The keeper: SUPERVISED in a child, and what that child left undone; its wait status."""
    stopped = adopt(outer)
    me = os.getpid()
    with box.unless_none():
        inner = child(lambda: supervised(me))
    let_go()
    if stopped:
        os.kill(me, signal.SIGTERM)
    status = relay(inner, set())
    # The inner one may have been killed, or have failed (125), before it ended the run's processes or
    # said a word. COMMAND's own signal or 125 looks the same: then this only looks once more.
    silent = os.WIFSIGNALED(status) or os.waitstatus_to_exitcode(status) == 125
    if silent or (os.path.lexists(box.path) and box.why_not() is None):
        box.close(0)
    return status


def supervise(command: list[str], box: Box, check: bool, before: dict, mask, sigpipe: int, ignored: set[int], keeper: int) -> int:
    """The inner process: run COMMAND, clean up after it; its wait status, or a failed check's (exit 1)."""
    stopped = adopt(keeper)
    pid = begin(command, box, mask, sigpipe, ignored)
    let_go()
    status, until = None, None
    if stopped:
        os.kill(os.getpid(), signal.SIGTERM)
    while True:
        got = signal.sigtimedwait({signal.SIGCHLD, *STOPS}, 0.5 if until is None else 0.1)
        status = reap().get(pid)
        if status is not None:
            break
        if got and got.si_signo in STOPS:
            stopped = True
            until = until or time.monotonic() + GRACE
            with contextlib.suppress(OSError):
                os.killpg(pid, got.si_signo)
        elif until and time.monotonic() > until:
            with contextlib.suppress(OSError):
                os.killpg(pid, signal.SIGKILL)
    ran, files, clean = box.close(0 if stopped else SETTLE)
    beside = new_beside(before)
    if ran and not stopped:
        say(f"ended {len(ran)} process(es) the run left: {'; '.join(ran)}")
    if status != 0:
        return status
    if check and (ran or files or beside or not clean):
        for name in files:
            say(f"left in its temporary folder: {name}")
        for path in beside:
            say(f"left outside its temporary folder: {path}")
        say("FAILED: the run passed, but left the above behind. A test removes what it makes, and ends what it starts")
        return 1 << 8
    return 0


def run(command: list[str], check: bool = False, alone: bool = False, sigpipe: int = signal.SIG_IGN) -> int:
    """Run COMMAND in a box; its wait status."""
    ignored = {s for s in STOPS if signal.getsignal(s) == signal.SIG_IGN}  # nohup, a script's & job
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGCHLD, *STOPS})
    end_lost_servers()
    before = {f: listed(f) for f in {*map(os.path.realpath, SHARED), os.path.realpath(tempfile.gettempdir())}} if alone else {}
    box = Box()
    me = os.getpid()
    with box.unless_none():
        keeper = child(lambda: keep(box, me, lambda parent: supervise(command, box, check or alone, before, mask, sigpipe, ignored, parent)))
    return relay(keeper, ignored)


def leave(status: int) -> None:
    """End this process as COMMAND ended."""
    if sig := status & 0x7F:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))  # COMMAND's core file is enough
        if sig != signal.SIGKILL:
            signal.signal(sig, signal.SIG_DFL)
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {sig})
        os.kill(os.getpid(), sig)
        os._exit(128 + sig)
    os._exit(status >> 8)


def enter() -> None:
    """For a Python suite: start this program again in a box, unless it is in one."""
    if current() is None:
        file = getattr(sys.modules["__main__"], "__file__", None)
        if sys.argv[0] != "-c" and not (file and os.path.isfile(file)):  # it is read again from its first line
            say("run the suite as a file, not from a pipe or stdin")
            sys.exit(2)
        os.execv(sys.executable, [sys.executable, "-I", os.path.abspath(__file__), *sys.orig_argv])
    # In CI (ci_step.py) a failed case's logs are copied; not those of a suite that this one starts.
    if logs := os.environ.pop("TEST_LOGS", ""):
        import ci_step

        ci_step.watch_cases(os.environ["TMPDIR"], logs)


def main(argv: list[str]) -> int:
    check = alone = False
    sigpipe = signal.SIG_IGN
    while argv and argv[0].startswith("-"):
        option = argv.pop(0)
        if option == "--check":
            check = True
        elif option == "--alone":
            alone = True
        elif option == "--sigpipe=default":
            sigpipe = signal.SIG_DFL
        elif option == "--ready":  # isolate.sh asks before it hands itself over
            print("box")
            return 0
        else:
            say(f"no such option: {option}")
            return 2
    if not argv:
        say("usage: box.py [--check | --alone] [--sigpipe=default] COMMAND [ARGS...]")
        return 2
    if current() is not None and not (check or alone):
        signal.signal(signal.SIGPIPE, sigpipe)
        signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
        try:
            os.execvp(argv[0], argv)
        except OSError as e:
            say(f"cannot run {argv[0]}: {e.strerror}")
            return 127
    leave(run(argv, check, alone, sigpipe))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
