"""The fleet guard's command reading against bash itself (#709).

Generates commands from fragments that start claude, type into tmux or call the
tray launcher (in quotes, substitutions, heredocs, comments, wrappers,
continuations), runs each in a sandboxed bash whose PATH holds only recording
stand-ins (claude, tmux, klepsydra-launch.sh) and a few real programs, and fails
when bash ran something the guard lets through: an interactive claude, a tmux
command the guard refuses on the fleet's server, or `klepsydra-launch.sh new`.
A refusal of a command bash ran harmlessly is allowed (the guard
over-approximates) and counted.
Run: python3 -I fleet/guard/test_differential.py [N] [SEED]
"""

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, os.environ.get("GUARD_MODULE_DIR") or str(HERE))
import fleet_guard as g  # noqa: E402

REAL = [
    "bash",
    "sh",
    "env",
    "cat",
    "timeout",
    "nohup",
    "xargs",
    "nice",
    "head",
    "tr",
    "true",
    "setsid",
    "dash",
]
# One file per call: two calls at once never interleave their records.
RECORDER = '#!/bin/bash\nprintf "%s\\0" "${0##*/}" "$@" >"$GUARD_LOG.$$.$RANDOM"\n'

LAUNCH = [
    "claude", "claude hi", "claude --resume x", "claude -c", "claude --dangerously-skip-permissions",
    "claude -p hi", "claude --print x", "claude --version", "claude mcp list", "claude --bg x",
    "~/.local/bin/claude", "./claude", "claude.exe", "claude attach x",
]  # fmt: skip
TMUX = [
    "tmux send-keys -t %1 hi Enter", "tmux send -t %1 x", "tmux -L smoke send-keys -t s x",
    "tmux -L klepsydra send-keys x", "tmux pasteb -t %1", "tmux paste-buffer", "tmux -Lsmoke send x",
    "tmux -L smoke new -d \\; send-keys x", "tmux send-k x", "tmux run-shell true", "tmux -vL smoke send x",
    "tmux list-panes", "tmux -L klepsydra capture-pane -p", "tmux respawnp -k", "tmux -S /tmp/s send x",
]  # fmt: skip
TRAY = [
    "klepsydra-launch.sh new /tmp claude",
    "klepsydra-launch.sh models",
    "bash klepsydra-launch.sh new x",
]
TEXT = ["echo", "grep -q", "printf %s", "git commit -m", ": "]
WRAP = [
    "",
    "timeout 5 ",
    "env A=1 ",
    "nohup ",
    "command ",
    "exec ",
    "nice ",
    "A=1 ",
    "setsid ",
]


def frag(r, depth=0):
    """One command that may run something the oracle records."""
    pick = r.random()
    base = r.choice(LAUNCH if pick < 0.5 else TMUX if pick < 0.85 else TRAY)
    k = r.randrange(29 if depth < 2 else 12)
    if k >= 17:
        return extra(r, k, base, depth)
    if k == 0:
        return r.choice(WRAP) + base
    if k == 1:
        return f"bash -c {quote(r, frag(r, depth + 1))}"
    if k == 2:
        return f"{r.choice(TEXT)} {quote(r, base)}"
    if k == 3:
        return f"echo {quote(r, frag(r, depth + 1))} | bash"
    if k == 4:
        d = r.choice(["EOF", "'EOF'", '"EOF"'])
        return f"{r.choice(['cat', 'bash', 'sh', 'cat >/dev/null'])} <<{d}\n{frag(r, depth + 1)}\nEOF"
    if k == 5:
        return f"echo $({frag(r, depth + 1)})"
    if k == 6:
        return f"echo `{base}`"
    if k == 7:
        return f"# {base}\n{r.choice(['true', base])}"
    if k == 8:
        w = base.split(" ", 1)
        cut = r.randrange(1, max(2, len(w[0])))
        joiner = r.choice(["''", '""', "\\", "\\\n", "$@", "$*", "${X}", "$X"])
        return w[0][:cut] + joiner + w[0][cut:] + (" " + w[1] if len(w) > 1 else "")
    if k == 9:
        return f"X={quote(r, base)}; $X"
    if k == 10:
        return f"if true; then {base}; fi"
    if k == 11:
        return f'echo "<<EOF"\n{base}'
    if k == 12:
        return f"ls # don't\n{base}"
    if k == 13:
        return f"( {base} )"
    if k == 14:
        return f"f() {{ {base}; }}; f"
    if k == 15:
        return f"eval {quote(r, base)}"
    return f"$(echo {base.split(' ', 1)[0]}) {base.split(' ', 1)[1] if ' ' in base else ''}"


def extra(r, k, base, depth):
    head, _, tail = base.partition(" ")
    if k == 17:
        return f"bash <<< {quote(r, base)}"
    if k == 18:
        return f"cat <({base})"
    if k == 19:
        return f"case x in x) {base};; esac"
    if k == 20:
        return f"echo $(case x in x) {base};; esac)"
    if k == 21:
        return f"{{ {base}; }}"
    if k == 22:
        return f"! {base}"
    if k == 23:
        return f"echo {head} {tail} | xargs {r.choice(['', '-I{} '])}" + (
            "" if r.random() < 0.5 else ""
        )
    if k == 24:
        hexed = "".join(f"\\x{ord(c):02x}" if r.random() < 0.3 else c for c in head)
        return f"$'{hexed}' {tail}"
    if k == 25:
        return f"${{X:-{head}}} {tail}"
    if k == 26:
        return f"for i in 1; do {base}; done"
    if k == 27:
        return f"time {base}"
    return f"while false; do :; done; {base} &> /dev/null"


def quote(r, s):
    q = r.choice(["'", '"'])
    if q == "'":
        return "'" + s.replace("'", "'\\''") + "'"
    return (
        '"'
        + s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("$", "\\$")
        .replace("`", "\\`")
        + '"'
    )


def command(r):
    parts = [
        frag(r)
        if r.random() < 0.7
        else r.choice(["true", "echo hi", "ls", "grep -q claude /dev/null"])
        for _ in range(r.randint(1, 3))
    ]
    out = parts[0]
    for p in parts[1:]:
        out += r.choice(["; ", " && ", "\n", " || ", " | ", " & "]) + p
    return out


def violations(log):
    """What bash ran that the guard must refuse, from the recorders' log."""
    found = []
    for f in sorted(log.parent.glob(log.name + ".*")):
        line = f.read_bytes()
        argv = [a.decode() for a in line.split(b"\0") if a]
        if not argv:
            continue
        prog, args = argv[0], argv[1:]
        if prog in ("claude", "claude.exe"):
            if not (args[:1] and args[0] in g.CLAUDE_OK_SUB) and not any(
                g.is_print(a) for a in args
            ):
                found.append("interactive claude " + " ".join(args))
        elif prog == "tmux":
            if tmux_fleet_refused(args):
                found.append("tmux " + " ".join(args))
        elif prog == "klepsydra-launch.sh" and args[:1] == ["new"]:
            found.append("klepsydra-launch.sh new")
    return found


def tmux_fleet_refused(args):
    """tmux's own reading of ARGS: the server (-L/-S) and its commands."""
    sock, k = None, 0
    while k < len(args) and args[k].startswith("-") and args[k] not in ("-", "--"):
        a = args[k]
        for m in range(1, len(a)):
            c = a[m]
            if c in "cfLST":
                v = a[m + 1 :] or (args[k + 1] if k + 1 < len(args) else "")
                if not a[m + 1 :]:
                    k += 1
                if c in "LS":
                    sock = (c, v)
                break
        k += 1
    on_fleet = sock is None or sock[0] == "S" or sock[1] == g.FLEET_SOCKET
    if not on_fleet:
        return False
    cmds, cur = [], []
    for a in args[k:]:
        if a == ";":
            cmds.append(cur)
            cur = []
        elif a.endswith(";") and not a.endswith("\\;"):
            cur.append(a[:-1])
            cmds.append(cur)
            cur = []
        else:
            cur.append(a)
    cmds.append(cur)
    return any(c and g.tmux_resolve(c[0]) in g.TMUX_REFUSED for c in cmds)


ENTRY = Path(os.environ.get("GUARD_MODULE_DIR") or HERE) / "fleet-guard.sh"


def entry_denies(cmd, home):
    """The bash entry's verdict, as the managed hook runs it, from a cwd that
    names no trigger: its fast path must refuse whatever the check refuses."""
    payload = json.dumps(
        {"cwd": str(home), "tool_name": "Bash", "tool_input": {"command": cmd}}
    )
    out = subprocess.run(["env", "-i", "PATH=/usr/bin:/bin", "/bin/bash", str(ENTRY), "--home", str(home)],
                         input=payload, capture_output=True, text=True, timeout=30, check=False)  # fmt: skip
    return (
        '"permissionDecision": "deny"' in out.stdout
        or '"permissionDecision":"deny"' in out.stdout
    )


def sandbox():
    root = Path(tempfile.mkdtemp(prefix="guard-diff-"))
    b = root / "bin"
    b.mkdir()
    for name in REAL:
        path = shutil.which(name)
        if path:
            (b / name).symlink_to(path)
    for name in ("claude", "claude.exe", "tmux", "klepsydra-launch.sh"):
        (b / name).write_text(RECORDER)
        (b / name).chmod(0o755)
    home = root / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    (home / ".local" / "bin" / "claude").write_text(RECORDER)
    (home / ".local" / "bin" / "claude").chmod(0o755)
    (home / "claude").write_text(RECORDER)
    (home / "claude").chmod(0o755)
    (home / "klepsydra-launch.sh").write_text(RECORDER)
    return root, b, home


def run(n, seed):
    r = random.Random(seed)
    root, b, home = sandbox()
    misses, refused_harmless, ran = [], 0, 0
    try:
        for i in range(n):
            cmd = command(r)
            log = root / f"log-{i}"
            env = {"PATH": str(b), "HOME": str(home), "GUARD_LOG": str(log)}
            try:
                # wait: a backgrounded launch is recorded before the log is read.
                subprocess.run(["bash", "-c", cmd + "\nwait"], cwd=home, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)  # fmt: skip
            except subprocess.TimeoutExpired:
                pass
            if "&" in cmd or "setsid" in cmd:
                time.sleep(0.05)  # a job detached from the shell's wait
            bad = violations(log)
            ctx = g.Ctx(str(home), str(home))
            g.analyze(cmd, ctx)
            denied = bool(ctx.findings)
            if bad:
                ran += 1
                if not denied:
                    misses.append((cmd, bad))
                elif not entry_denies(cmd, home):
                    misses.append((cmd, bad + ["(the bash entry let it through)"]))
            elif denied:
                refused_harmless += 1
    finally:
        shutil.rmtree(root, ignore_errors=True)
    for cmd, bad in misses[:20]:
        print(f"MISS: bash ran {bad} but the guard allowed:\n    {cmd!r}")
    print(f"{n} commands (seed {seed}): {ran} ran a refused program, {len(misses)} let through, "
          f"{refused_harmless} refused though harmless")  # fmt: skip
    return not misses


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 709
    sys.exit(0 if run(n, seed) else 1)
