"""One setup for every suite: nothing it starts can reach this machine's own fleet.

A shell suite:   . "$here/tests/isolate.sh"; isolate "$work" [NAME...]
A Python suite:  import isolate; isolate.here(NAME...)

Only the variables in KEEP, and any NAME a suite asks for, stay in the environment. A list of
variables to remove would miss the next new one (#860). HOME moves to the test's folder, and with
it every default built on it: ~/.claude, ~/.local/bin, the fleet's state, the user's units, the
XDG folders. The defaults that are not under HOME are set by name in `settings`.

tmux sockets go in the test's folder too. A call that would still reach the live server, because
the code under test lost its socket's name or TMUX_TMPDIR, stops the suite at once.
"""

from __future__ import annotations

import atexit
import os
import re
import shlex
import shutil
import sys
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path

KEEP = frozenset(
    "PATH PWD OLDPWD SHLVL _ TERM COLORTERM LANG LANGUAGE TZ SHELL TMPDIR CI STRACE "
    "PYTHONDONTWRITEBYTECODE FLEET_HEAVY_HELD GITHUB_ACTIONS GITHUB_WORKSPACE "
    "GITHUB_STEP_SUMMARY GITHUB_OUTPUT RUNNER_TEMP RUNNER_OS".split()
)
READONLY = frozenset(("BASHOPTS", "SHELLOPTS", "BASH_VERSINFO", "EUID", "PPID", "UID"))
LIVE_NAMES = ("klepsydra", "default")  # lib.sh's own default, and tmux's
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
FUNCTION = re.compile(r"BASH_FUNC_(.+)%%")

# tmux, unless the call would reach the live server. Builtins only, then exec: no extra process.
TMUX = """#!/bin/sh
sock= name=
look() {{
  while [ $# -gt 0 ]; do
    case $1 in
      -V) exec {real} -V ;;
      -L) name=$2; shift ;;
      -L*) name=${{1#-L}} ;;
      -S) sock=$2; shift ;;
      -S*) sock=${{1#-S}} ;;
      -[cfT]) shift ;;
      -?*) ;;
      *) return ;;
    esac
    [ $# -eq 0 ] || shift
  done
}}
look "$@"
if [ -z "$sock" ] && [ -z "$name" ] && [ -n "$TMUX" ]; then sock=${{TMUX%%,*}}; fi
[ -n "$sock" ] || sock=${{TMUX_TMPDIR:-/tmp}}/tmux-{uid}/${{name:-default}}
case $sock in
  {live}/* | /tmp/tmux-{uid}/* | {own}/default | {own}/klepsydra)
    echo "STOPPED: a test called tmux on the live server's socket ($sock): tmux $*" | tee -a {tripped} >&2
    kill -TERM {pid}
    exit 97 ;;
esac
exec {real} "$@"
"""


def settings(top: Path) -> dict[str, str]:
    """What a suite with its files in TOP gets, over what it keeps."""
    return {
        "HOME": str(top / "home"),
        "USER": "fleet-test",  # the hooks build /mnt/c/Users/$USER from it
        "LOGNAME": "fleet-test",
        "TMUX_TMPDIR": str(top / "tmux"),
        "KLEPSYDRA_DIR": str(top / "klepsydra"),
        "KLEPSYDRA_STAGE_ROOT": str(top / "stage"),
        "FLEET_BRIEFING": str(top / "briefing"),
        "FLEET_HEAVY_LOCK": str(top / "heavy.lock"),
    }


def kept(name: str, extra: Iterable[str]) -> bool:
    return name in KEEP or name in extra or name.startswith("LC_")


def prepare(top: Path, pid: int, env: Mapping[str, str]) -> dict[str, str]:
    """Make the folders and the tmux in front of the real one; the variables to set."""
    out = settings(top)
    own = top / "tmux" / f"tmux-{os.getuid()}"
    own.mkdir(mode=0o700, parents=True)
    for name in LIVE_NAMES:  # a folder in a socket's place: tmux can neither join nor start one
        (own / name).mkdir()
    (top / "home").mkdir()
    real = shutil.which("tmux", path=env.get("PATH"))
    if real:
        front = top / "isolate-bin"
        front.mkdir()
        q = shlex.quote
        live = f"{env.get('TMUX_TMPDIR') or '/tmp'}/tmux-{os.getuid()}"
        (front / "tmux").write_text(
            TMUX.format(
                real=q(real),
                uid=os.getuid(),
                live=q(live),
                own=q(str(own)),
                pid=pid,
                tripped=q(str(top / "live-tmux")),
            )
        )
        (front / "tmux").chmod(0o755)
        out["PATH"] = f"{front}:{env['PATH']}"
    return out


def here(*extra: str) -> Path:
    """Isolate this Python process and what it starts; its folder, removed at exit."""
    top = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-suite-")))
    atexit.register(shutil.rmtree, top, ignore_errors=True)
    new = prepare(top, os.getpid(), os.environ)
    for name in [n for n in os.environ if not kept(n, extra)]:
        del os.environ[name]
    os.environ.update(new)
    return top


def shell(top: Path, pid: int, extra: Iterable[str]) -> str:
    """The same for a shell, as lines for `eval`."""
    lines = [f"export {n}={shlex.quote(v)}" for n, v in prepare(top, pid, os.environ).items()]
    for name in os.environ:
        if function := FUNCTION.fullmatch(name):
            lines.append(f"unset -f -- {shlex.quote(function[1])}")
        elif NAME.fullmatch(name) and not kept(name, extra) and name not in READONLY:
            lines.append(f"unset -v {name}")
    # Unset first: HOME and the rest are in both lists.
    return "\n".join(sorted(lines, key=lambda line: line.startswith("export")))


if __name__ == "__main__":
    print(shell(Path(os.path.realpath(sys.argv[1])), int(sys.argv[2]), sys.argv[3:]))
