"""One setup for every suite: what it starts does not reach this machine's own fleet.

A shell suite:   . "$here/tests/isolate.sh" && isolate "$work" [NAME...] || exit 2
A Python suite:  import isolate; isolate.here(NAME...)

Only the variables in KEEP, and any NAME a suite asks for, stay in the environment. A list of
variables to remove would miss the next new one (#860). HOME moves to the test's folder, and with
it every default built on it: ~/.claude, ~/.local/bin, the fleet's state, the user's units, the
XDG folders. The defaults that are not under HOME are set by name in `settings`.

tmux sockets go in the test's folder too. A tmux in front of the real one stops the suite at any call
on a socket elsewhere, say because the code under test lost its socket's name or TMUX_TMPDIR. Code
that calls tmux by its full path, or sets a PATH of its own, passes it by.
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
    "PATH PWD OLDPWD SHLVL _ TERM COLORTERM LANG LANGUAGE TZ SHELL TMPDIR TEST_BOX CI STRACE "
    "PYTHONDONTWRITEBYTECODE FLEET_HEAVY_HELD GITHUB_ACTIONS GITHUB_WORKSPACE "
    "GITHUB_STEP_SUMMARY GITHUB_OUTPUT RUNNER_TEMP RUNNER_OS".split()
)
READONLY = frozenset(("BASHOPTS", "SHELLOPTS", "BASH_VERSINFO", "EUID", "PPID", "UID"))
LIVE_NAMES = ("klepsydra", "default")  # lib.sh's own default, and tmux's
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
FUNCTION = re.compile(r"BASH_FUNC_(.+)%%")

FRONTS = "fleet-suite-tmux-"  # in the box's folder, one a suite

# tmux for a suite: only a socket in the suite's own folder, and never the live server's name in
# the folder -L uses. The path is worked out as tmux does it (a missing TMUX_TMPDIR means /tmp).
# The suite may be gone and its number another process's, so its start time is compared too.
TMUX = r"""#!/bin/sh
all=$*
refuse() {{
  echo "STOPPED: a test called tmux $1: tmux $all" | tee -a {tripped} >&2
  if read -r line <"/proc/{pid}/stat"; then
    set -- ${{line##*) }}
    shift 19
    [ "$1" != {start} ] || kill -TERM {pid}
  fi 2>/dev/null
  exit 97
}}
sock= name=
look() {{
  while [ $# -gt 0 ]; do
    case $1 in
      -- | -) return ;;
      -*) flags=${{1#-}} ;;
      *) return ;;
    esac
    shift
    while [ -n "$flags" ]; do
      rest=${{flags#?}}
      flag=${{flags%"$rest"}}
      case $flag in
        V) exec {real} -V ;;
        [2CDNUdhlquv]) flags=$rest ;;
        [LSTcf])
          if [ -z "$rest" ]; then
            [ $# -gt 0 ] || refuse "with no value for -$flag"
            rest=$1
            shift
          fi
          case $flag in L) name=$rest ;; S) sock=$rest ;; esac
          flags= ;;
        *) refuse "with -$flag, which its stand-in does not know" ;;
      esac
    done
  done
}}
look "$@"
if [ -z "$sock$name" ]; then sock=${{TMUX%%,*}}; fi
if [ -n "$sock" ]; then
  case $sock in
    */*) dir=${{sock%/*}}/ base=${{sock##*/}} ;;
    *) dir=./ base=$sock ;;
  esac
else
  base=${{name:-default}}
  dir=$TMUX_TMPDIR
  [ -d "$dir" ] || dir=/tmp
  dir=$dir/tmux-{uid}
  case $base in {names} | */*) refuse "on the live server's name ($dir/$base)" ;; esac
fi
if [ -d "$dir" ]; then
  [ "$dir" = {own} ] || dir=$(CDPATH= cd -P -- "$dir" && pwd -P)
else # not made yet: its parent must be real, and the last part a plain name
  last=${{dir%/}} last=${{last##*/}}
  parent=${{dir%/}} parent=${{parent%/*}}
  up=$(CDPATH= cd -P -- "$parent" 2>/dev/null && pwd -P) || up=
  case $last in . | ..) up= ;; esac
  dir=$up/$last
fi
case $dir/ in
  {top}/*) [ ! -L "$dir/$base" ] || refuse "through a link ($dir/$base)" ;;
  *) refuse "on a socket outside the test's folder ($dir/$base)" ;;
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
        "FLEET_WINDOWS_HOME": str(top / "windows"),  # for code that loses the two above
        "FLEET_HEAVY_LOCK": str(top / "heavy.lock"),
        # None, unless the suite makes one: the machine's own ant would ask Anthropic, and on GitHub's
        # runner that name is Apache Ant, which starts Java.
        "FLEET_ANT": str(top / "no-ant"),
        # fleet doctor asks each engine's hook with a stand-in; the real guard would log it here.
        "FLEET_ENGINE_GUARDS": str(Path(__file__).resolve().parent / "engine_guards_ok.py"),
    }


def kept(name: str, extra: Iterable[str]) -> bool:
    return name in KEEP or name in extra or name.startswith("LC_")


def started(pid: int) -> str:
    """When PID started, in clock ticks: with it a process number names one process for good."""
    return Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()[19]


def real_tmux(path: str) -> str | None:
    """The tmux behind any front: a suite that starts a suite has one on its PATH already."""
    folders = [d for d in path.split(os.pathsep) if not Path(d).name.startswith(FRONTS)]
    return shutil.which("tmux", path=os.pathsep.join(folders))


def prepare(top: Path, pid: int, env: Mapping[str, str]) -> dict[str, str]:
    """Make the folders and the tmux in front of the real one; the variables to set."""
    out = settings(top)
    own = top / "tmux" / f"tmux-{os.getuid()}"
    own.mkdir(mode=0o700, parents=True)
    for name in LIVE_NAMES:  # a folder in a socket's place: tmux can neither join nor start one
        (own / name).mkdir()
    (top / "home").mkdir()
    real = real_tmux(env.get("PATH", ""))
    if real:
        q = shlex.quote
        # Beside the suite's temporary folder, so it is there until the box has ended the last
        # process of the run: one that outlived the suite must meet it, not the real tmux.
        front = Path(os.path.realpath(tempfile.mkdtemp(prefix=FRONTS, dir=os.environ["TEST_BOX"]))) / "tmux"
        text = TMUX.format(
            real=q(real),
            uid=os.getuid(),
            top=q(str(top)),
            own=q(str(own)),
            names=" | ".join(LIVE_NAMES),
            pid=pid,
            start=started(pid),
            tripped=q(str(top / "live-tmux")),
        )
        front.write_text(text)
        front.chmod(0o755)
        out["PATH"] = f"{front.parent}:{env['PATH']}"
    return out


def here(*extra: str) -> Path:
    """Isolate this Python process and what it starts; its folder, removed at exit.
    First the program starts again in a box (box.py), which removes the rest."""
    import box  # beside this file, so on the path of a suite that imports it

    box.enter()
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
            # A caller may export a name the suite has given its own value by now (work, here): that
            # one stays the suite's and is only no longer handed on. The fleet's names are capitals.
            own = name != name.upper() or os.environ[name] == str(top)
            lines.append(f"{'export -n' if own else 'unset -v'} {name}")
    # Unset first: HOME and the rest are in both lists.
    return "\n".join(sorted(lines, key=lambda line: line.startswith("export")))


if __name__ == "__main__":
    print(shell(Path(os.path.realpath(sys.argv[1])), int(sys.argv[2]), sys.argv[3:]))
