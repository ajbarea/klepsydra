"""The fleet guard's reading of a loop that polls a pull request, against bash (#919).

Generates loops that read a PR with gh (every loop form, the read in the
condition, the body, a function, a subshell, a nested shell; one PR or one per
round), runs each in a sandboxed bash whose gh and sleep only record their
calls, and fails when bash read the same PR again after a sleep and the guard
let the command through, or when each read named another PR and it refused.
Random shell words, most of them text bash rejects, must not crash it: a guard
that crashes refuses every command.
Run: python3 -I fleet/guard/test_polls.py [N] [SEED]
"""

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, os.environ.get("GUARD_MODULE_DIR") or str(HERE))
import fleet_guard as g  # noqa: E402

REAL = ["bash", "sh", "env", "cat", "timeout", "nohup", "xargs", "nice", "grep", "seq", "true", "setsid", "printf"]
GH = """#!/bin/bash
printf 'gh %s\\n' "$*" >>"$POLL_LOG"
[[ $(grep -c ^gh "$POLL_LOG") -ge ${POLL_ROUNDS:-3} ]] && { echo MERGED; exit 0; }
echo OPEN
exit 1
"""
SLEEP = '#!/bin/bash\necho sleep >>"$POLL_LOG"\n'
# {pr}: the words that name the PR.
READS = ["gh pr view {pr} --json state -q .state", "gh pr checks {pr}", "gh pr view {pr} -R o/r --json state",
         "gh -R o/r pr view {pr}", "timeout 9 gh pr view {pr}", "GH_TOKEN=x gh pr view {pr}", "command gh pr checks {pr} --required"]  # fmt: skip
FIXED = ["5", "https://github.com/o/r/pull/5", '"$PR"', "", "my-branch"]


def nested(r, read):
    """READ as an agent may wrap it, still run where it stands."""
    k = r.randrange(6)
    if k == 0:
        return f" ( {read} ) "  # (a space: $(( is arithmetic)
    if k == 1:
        return f"{{ {read}; }}"
    if k == 2 and "'" not in read and "$" not in read:
        return f"bash -c '{read}'"
    if k == 3:
        return f"{read} 2>/dev/null | cat"
    return read


def use(r, read):
    """A command that runs READ and is true once it says MERGED."""
    return r.choice([f'[ "$({read})" = MERGED ]', f"{read} | grep -q MERGED", f'[[ $({read}) == MERGED ]]', f"grep -q MERGED <<<\"$({read})\""])


def poll(r):
    """A loop that reads one PR until it says MERGED."""
    read = nested(r, r.choice(READS).format(pr=r.choice(FIXED)))
    head = ""
    if r.random() < 0.4:
        form = r.choice(["poll() {{ {0}; }}\n", "poll()\n{{\n{0}\n}}\n", "function poll {{ {0}; }}\n", "function poll() {{ {0}; }}\n",
                         "poll() ( {0} )\n", "function poll() ( {0} )\n"])  # fmt: skip
        head, read = form.format(read), "poll"
        if " 5" in head and "bash -c" not in head and r.random() < 0.5:  # its PR handed on, beside a round number that names none
            head, read = head.replace(" 5", ' "$1"', 1), r.choice(["poll 5", "poll 5 $i"])
    done = use(r, read)
    nl = r.choice(["; ", "\n"])
    body = r.choice([f"{done} && break; sleep 9", f"sleep 9; if {done}; then break; fi", f"s=$({read}); echo \"$i $s\"; [ \"$s\" = MERGED ] && break; sleep 9",
                     f"case \"$({read})\" in MERGED) break;; esac; sleep 9", f"done=0; {done} && done=1; (( done )) && break; sleep 9"])  # fmt: skip
    loop = r.choice([
        f"until {done}{nl}do sleep 9; done",
        f"while ! {done}{nl}do sleep 9{nl}done",
        f"while true{nl}do {body}{nl}done",
        f"while sleep 9; do {done} && break; done",
        f"for i in 1 2 3 4 5; do {body}; done",
        f"for i in $(seq 5){nl}do {body}{nl}done",
        f"for ((i=0;i<5;i++)); do {body}; done",
        f"i=0; while [ $i -lt 5 ]; do {body}; i=$((i+1)); done",
        f"while :; do for i in 1; do {body}; done; {done} && break; sleep 9; done",
        f"while :; do case x in (y) :;; (x) {done} && break;; esac; sleep 9; done",
        "while :; do for ((k=5;k<7;k++)); do [ \"$(gh pr view $k)\" = MERGED ] && exit; done; sleep 9; done",
        "while :; do k=5; while [ $k -lt 7 ]; do gh pr view $k | grep -q MERGED && exit; k=$((k+1)); done; sleep 9; done",
        "while :; do set -- 5 6; while [ $# -gt 0 ]; do gh pr view $1 && exit; shift; done; sleep 9; done",
    ])  # fmt: skip
    if r.random() < 0.15:
        loop = f"( {loop} )"
    if head and r.random() < 0.3 and "'" not in loop:
        head, loop = head + "export -f poll\n", f"timeout 60 bash -c '{loop}'"
    if r.random() < 0.3 and "'" not in head + loop:
        head, loop = "", r.choice(["timeout 60 bash -c '{0}'", "bash -c '{0}'", "eval '{0}'", "bash <<'EOF'\n{0}\nEOF"]).format(head + loop)
    return "export PR=5\n" * ("$PR" in head + loop) + r.choice(["", "echo start; ", "cd /tmp && "]) + head + loop


def listed(r):
    """A loop that reads each PR of a list once."""
    read = r.choice(READS)
    var, set_var = r.choice([("$n", ""), ('"$n"', ""), ("${n}", ""), ("https://github.com/o/r/pull/$n", ""), ('"$u"', "u=https://github.com/o/r/pull/$n; ")])
    read = read.format(pr=var)
    body = set_var + r.choice([f"{read}; sleep 1", f"echo \"$n $({read})\"; sleep 1", f"( {read} ); sleep 1", f"s=$({read}); echo $s; sleep 1"])
    return r.choice([
        f"for n in 5 6 7; do {body}; done",
        f"for n in $(seq 5 7)\ndo\n{body}\ndone",
        f"for ((n=5;n<8;n++)); do {body}; done",
        f"seq 5 7 | while read -r n; do {body}; done",
        f"while IFS= read -r n; do {body}; done < <(seq 5 7)",
        f"n=5; while [ $n -lt 8 ]; do {body}; n=$((n+1)); done",
        f"n=5; while (( n < 8 )); do {body}; ((n++)); done",
        f"for m in 5 6 7; do for n in $m; do {body}; done; done",
        f"n=5; while [ $n -lt 8 ]; do {body}; : $((n++)); done",
        f"for l in 'x 5' 'y 6'; do set -- $l; n=$2; {body}; done",
        f"set -- 5 6 7; while [ $# -gt 0 ]; do n=$1; {body}; shift; done",
        f"while :; do read -r n || break; {body}; done < <(seq 5 7)",
        f"one() {{ n=$1; {body}; }}; for i in 5 6 7; do one $i; done",
        f"n=5; while sleep 1; do case x in (y) :;; (x) :;; esac; if true; then {body}; break; fi; done",
        f"while sleep 1; do case x in (x) break;; esac; done; n=5; {body}",
    ])  # fmt: skip


WORDS = """while until for select do done case in esac ( ) (( )) ;; ; && || | & { } if then fi function f f() break exit x sleep
shift $((n+1)) n=$((n++)) $[n+1] n=5 <<<5 <list watch xargs a) (a) [[ ]] $( ` ' " <<EOF EOF ssh tmux coproc time ! -R gh pr view checks""".split()
PHRASES = ["\n", "gh pr view 5", "gh pr checks $n", "gh pr view $1", "bash -c '", 'eval "', "set -- $l", "read -r n", "case $x in", "case q in (esac)", "case $x in a) y ;;", "case $x in (a) y ;;", "for n in 1 2", "gh event listen"]


def crashes(n, seed):
    """The texts the poll check raised an error on: random words, and
    generated loops with some of their words lost, moved or swapped for others."""
    r = random.Random(seed)
    out = []
    for _ in range(n):
        words = [r.choice(r.choice([WORDS, PHRASES])) for _ in range(r.randrange(2, 40))]
        if r.random() < 0.5:
            words = r.choice([poll, listed])(r).split(" ")
            for _ in range(r.randrange(1, 6)):
                words[r.randrange(len(words))] = r.choice(["", r.choice(words), r.choice(WORDS), r.choice(PHRASES)])
        cmd = " ".join(words)
        try:
            g.Code(cmd, g.Ctx("/home/nobody", "/tmp"))
            g.check_pr_polls("gh pr " + cmd, g.Ctx("/home/nobody", "/tmp"))
        except Exception as e:  # noqa: BLE001 - any error is the failure looked for
            out.append((cmd, repr(e)))
    return out


def run(n, seed):
    r = random.Random(seed)
    root = Path(tempfile.mkdtemp(prefix="guard-polls-"))
    wrong, polled, single = [], 0, 0
    try:
        (root / "bin").mkdir()
        for name in REAL:
            if path := shutil.which(name):
                (root / "bin" / name).symlink_to(path)
        for name, text in (("gh", GH), ("sleep", SLEEP)):
            (root / "bin" / name).write_text(text)
            (root / "bin" / name).chmod(0o755)
        for i in range(n):
            one = r.random() < 0.6
            cmd = poll(r) if one else listed(r)
            log = root / f"log-{i}"
            log.touch()
            env = {"PATH": str(root / "bin"), "HOME": str(root), "POLL_LOG": str(log), "POLL_ROUNDS": "3" if one else "99"}
            try:
                subprocess.run(["bash", "-c", cmd], cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=5, check=False)  # fmt: skip
            except subprocess.TimeoutExpired:
                wrong.append((cmd, "the generated loop never ended"))
                continue
            calls = log.read_text().splitlines()
            seen, again, since = set(), False, {}
            for k, call in enumerate(calls):
                if call != "sleep":
                    again = again or (call in seen and "sleep" in calls[since[call] : k])
                    seen.add(call)
                    since[call] = k
            verdict = g.decide(json.dumps({"tool_name": "Bash", "cwd": str(root), "tool_input": {"command": cmd}}), str(root))
            kind = verdict and verdict[0]
            polled += again
            single += bool(seen) and not again
            if again != one or not seen:
                wrong.append((cmd, f"the generated loop did not do what this test needs: {calls}"))
            elif kind != ("poll" if again else None):
                wrong.append((cmd, f"bash made {calls}, the guard said {kind}"))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    wrong += [(cmd, f"the guard crashed: {e}") for cmd, e in crashes(5 * n, seed)]
    for cmd, why in wrong[:20]:
        print(f"WRONG: {why}\n    {cmd!r}")
    print(f"{n} loops (seed {seed}): {polled} read one PR again and again, {single} each PR once, {len(wrong)} read wrong")
    return not wrong


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 600
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 919
    sys.exit(0 if run(n, seed) else 1)
