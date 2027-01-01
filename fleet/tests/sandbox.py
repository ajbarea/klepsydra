"""The sandbox of the test files that start and end real tmux servers (test_box.py, test_tmux_died.py).

A test once ended the live fleet's own server (#1182). Such a file runs only where it can reach none:
bwrap gives it its own /tmp, where tmux keeps its sockets, and its own process numbers, on CI too. All
that it leaves running ends with its sandbox."""

import os
import shutil
import signal
import sys
from pathlib import Path


def contain(script, is_main, root, *shown, hidden=(), read_only=()):
    """Start SCRIPT again in a sandbox, where the live fleet's processes and sockets are not; return only there.
    ROOT and SHOWN stay visible, read-only; HIDDEN folders are empty in it, READ_ONLY ones cannot be written."""
    sockets = Path(f"/tmp/tmux-{os.getuid()}")
    if Path("/proc/1/comm").read_text() == "bwrap\n" and not sockets.exists():
        # Another sandbox may hide less than this file asks for: then one more goes around it, once.
        if not any(os.path.isdir(f) and os.listdir(f) for f in hidden) and not any(os.access(f, os.W_OK) for f in read_only):
            return
        if "SANDBOX_AGAIN" in os.environ:
            sys.exit(f"{Path(script).name}: the sandbox does not hide {hidden} or protect {[str(f) for f in read_only]}")
        os.environ["SANDBOX_AGAIN"] = "1"
    if not is_main or not shutil.which("bwrap"):
        sys.exit(f"{Path(script).name}: run it as a program, with bwrap installed: outside a sandbox it could reach live processes")
    own = ["--unshare-pid", "--unshare-cgroup-try", "--proc", "/proc", "--die-with-parent"]
    for folder in read_only:
        own += ["--ro-bind", str(folder), str(folder)]
    # /run/user has the user's systemd, which tmux asks to move each new pane by its number: here a
    # number of the sandbox, there another process's. /mnt/wslg shows WSL's own /tmp a second time.
    for folder in ("/tmp", "/var/tmp", "/dev/shm", "/run/user", "/mnt/wslg", *hidden):
        own += ["--tmpfs", folder] if os.path.isdir(folder) else []
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE", "TMUX_TMPDIR", "TMPDIR", "TEST_BOX")}
    for path in (root, *shown):  # a checkout may itself be under one of them
        own += ["--ro-bind", str(path), str(path)]
    # A script's `&` starts a job with INT and QUIT ignored, nohup with HUP: no shell in a test could trap them then.
    for sig in (signal.SIGINT, signal.SIGQUIT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, signal.SIG_DFL)
    os.execvpe("bwrap", ["bwrap", "--dev-bind", "/", "/", *own, sys.executable, "-I", script, *sys.argv[1:]], env)
