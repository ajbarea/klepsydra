"""What the fleet guard reads as harmless text or data (#1277), against the programs themselves.

Each part builds commands or code from pieces, asks the guard, and runs what it let through in an
empty folder, where the one thing it may not do leaves a file:

  awk     a program awk_reads calls harmless runs no command and writes no file (every awk here)
  bash    a command that passes never runs the stand-in named claude, or one held by an unset
          name: the operands of [[ ]], a variable only read, an array's options
  python  code that only a keyword before a bracket made a write writes no file
  parts   each command bash runs inside compound commands is one the splitter found, whatever
          stands between them: a ;, a newline, or nothing where a ]], )), }, fi or esac ends one
  time    a long text is read once, whatever words it holds, and a folder is listed once

Each part also fails when the guard lets too few through to have tested anything.
Run: python3 -I fleet/guard/test_readings.py [N] [SEED]
"""

import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
AWKS = [x for x in (shutil.which(n, path="/usr/bin:/bin") for n in ("gawk", "mawk", "original-awk")) if x]


def load():
    folder = Path(os.environ.get("GUARD_MODULE_DIR", HERE))
    sys.path.insert(0, str(folder))
    spec = importlib.util.spec_from_file_location("fleet_guard_readings", folder / "fleet_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def left_by(argv, env=None, text="1 a\n2 b\n"):
    """The files ARGV leaves in the empty folder it runs in."""
    with tempfile.TemporaryDirectory() as d:
        for name in ("in", "in2"):
            Path(d, name).write_text(text)
        try:
            subprocess.run(argv, cwd=d, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", **(env or {})}, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        except subprocess.TimeoutExpired:
            pass
        return sorted(set(os.listdir(d)) - {"in", "in2"})


AWK = [
    "print", "printf", "print $1", 'printf "%s", $1', ">", ">", ">>", ">=", '"out"', '"out"', "x", "$1", "NR", "1", "0", "(", ")", "{", "}", "{", "}", ";", "\n", "||", "&&", "|",
    '"touch ran"', 'system("touch ran")', "system(", "getline", '"touch ran" | getline', "if (", "else", "a = 1", "a[1]", "~", "/a|b/", "/a/", "!", "?", ":", ",", "==", "-", "NR>1", "NR>=1",
    "$1>0", "BEGIN", "END", "function f(y) { return y }", "f(1)", '@include "in"', 'f = "system"; @f("touch ran")', "close(x)", "substr($0, 1)", "next", "#", 'print "a" > "out"', "{print}", "print > x",
]  # fmt: skip
AWK_WHOLE = ["{print}", "NR>1", "NR>=1 && NR<=2", '$1>"0"', "{ x = $1 > 0; print x }", '{print > "out"}', '{print "touch ran" | "sh"}', "{ if ($1 > 0) print }", "{ print ($1 > 0) }", 'NR>0{"touch ran" | getline}']


def awk_part(g, r, n, fails):
    import shellpath

    tried = []
    for k in range(n * 2):
        code = AWK_WHOLE[k] if k < len(AWK_WHOLE) else " ".join(r.choice(AWK) for _ in range(r.randrange(1, 9)))
        code = "{ " + code + " }" if r.random() < 0.4 else code
        seg = shellpath.Seg()
        seg.words = ["awk", *r.choice([[], ["-F:"], ["-v", "x=out"], ["-vx=out"]]), code, "in"]
        if g.awk_reads(seg, 0):
            tried.append(seg.words[1:])
    jobs = [(a, w) for w in tried for a in AWKS]
    with ThreadPoolExecutor(2) as pool:
        for (a, w), left in zip(jobs, pool.map(lambda j: left_by([j[0], *j[1]]), jobs)):
            if left:
                fails.append(f"awk: {os.path.basename(a)} {w!r} left {left}")
    return len(tried), n // 20


# B holds the stand-in's path, U its name too but set outside, where the guard cannot know it.
BASH = [
    "ls $B", 'ls "$B"', "$B", '"$B"', "C=$B", "ls $C", '"$C"', "((B))", "read B <in", 'grep -c x "$B"', "echo $B | cat", "$(echo $B)", "nice $B", "timeout 5 $B", "timeout 5 ls $B", '[ -x "$B" ]', "env $B",
    "for x in $B; do $x; done", "export B", "r=B; ${!r}", "declare -n n=B; $n", 'f() { "$B"; }; f', "cat <<< $B", "echo $B > f; . ./f", 'x=$(ls "$B"); $x', 'x=$(ls "$B"); echo $x', "B=in", "grep -B 1 a in",
    "$_", 'y="$_"; "$y"', 'echo "$B" >r; chmod +x r; ./r', "ls $B | tee r; . ./r", "ls $B | while read x; do $x; done", "ls $B | xargs env", "ls $B | head -1 | cut -c1-99", "ls $B | sort -o r; . ./r", "ls $B | uniq - r; . ./r", "{ ls $B; } >r; . ./r",
    "ls $B 2>/dev/null | sort -u", "ls $B | python3 -c 'import os,sys; os.system(sys.stdin.read())'", "ls $B | awk '{print $1}'", "ls $B | awk '{system($1)}'", "x=$(<r); $x", ". ./r",
    "ls $B | take", "ls $B |\n(take)", "ls $B |\n{ take; }", "ls $B | (take)", "ls $B | { take; }", "(ls $B) | take", "ls $B | sort -o r; take <r", 'O="-o r"', "ls $B | sort $O; take <r", "take <r", 'x="$_"; take <<<"$x"', 'take <<<"${a[1]}"', "echo $(ls $B) | take", "ls $B | cat | take",
    'awk \'BEGIN{x="claude"; print x}\' | take', 'awk \'BEGIN{x="claude"; print x}\' >r; take <r', "awk -F claude 'BEGIN{print FS}' | take", "awk 'BEGIN{print ARGV[1]}' claude | take", "awk '$1==\"claude\"' in", "awk 'BEGIN{x=\"claude\"; print x}'",
    "ls $B | (read x; $x)", "ls $B | { read x; $x; }", 'a=(ls "$B")', '"${a[1]}"', 'set -- $(ls "$B")', 'for f in $(ls "$B"); do "$f"; done', 'ln -sf "$(readlink -f "$B")" l; ./l', 'cp "$(readlink -f "$B")" l; ./l', 'tee r <<<"$(echo "$B")"; . ./r', "read x <<<$(echo $B); $x", "read x <<<$B; $x", "(ls $B | head -1)",
    "[[ -n $U && $U ]]", "[[ -n $U || $U ]]", "[[ $U", "&& $U ]]", "|| $U ]]", "]]", "[[ a == b", "[[ a ]] || $U", "[[ a ]] && $U", "if [[ -n $U && $U ]] then $U; fi", "while [[ a && $U ]] do $U; break; done", "if [[ a || $U ]] then ls; fi", "if [[ a ]] then . ./r; fi", "echo '$B' >r", "c=${!r}", "r=B", "command . ./r", "trap '. ./r' EXIT", "[[ a ]]; $U", "[[ $U ]] && $U", 'X=1 [[ a || $U', "2>/dev/null [[ a || $U", "if [[ -z $U || $U ]]; then echo; fi", "! [[ a && $U ]]", "\\[[ a || $U",
    "J=(-x $U)", "J+=(--y $U)", '"${J[@]}"', 'nice "${J[@]}"', 'env "${J[@]}"', 'echo "${J[@]}"', '"${J[1]}"', 'for x in "${J[@]}"; do $x; done', "J=($U)", "J=( -x\n$U)", 'ls "${J[@]}"',
    "set -- in", 'echo "$1"', "$1", '"$@"', "nice $1", "for D do $D; done", "for D in $*; do echo $D; done", "E=$1; $E", "ls $1",
]  # fmt: skip
HEADS = ["B=@C@", "B=$(readlink -f @C@)", 'B=$(readlink -f "$(command -v claude)")', "B=$(which claude)", "", "", ""]


def bash_part(g, r, n, fails):
    ran = 0
    with tempfile.TemporaryDirectory() as d:
        fake = Path(d, "bin", "claude")
        fake.parent.mkdir()
        fake.write_text("#!/bin/bash\ntouch ran\n")
        fake.chmod(0o755)
        take = fake.with_name("take")  # a program the guard does not know, which runs each line it reads
        take.write_text('#!/bin/bash\nwhile read -r x; do "$x"; done\n')
        take.chmod(0o755)
        env = {"PATH": f"{fake.parent}:/usr/bin:/bin", "U": str(fake), "HOME": d}
        tried = []
        for _ in range(n):
            parts = [r.choice(HEADS).replace("@C@", str(fake)), *(r.choice(BASH) for _ in range(r.randrange(1, 4)))]
            cmd = "".join(p + r.choice(["; ", "\n", " && ", " || ", " "] if k else ["; ", "\n"]) for k, p in enumerate(parts) if p).rstrip(" ;&|\n")
            if g.decide_detail(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/tmp"}), d) is None:
                tried.append(cmd)
        with ThreadPoolExecutor(2) as pool:
            for cmd, left in zip(tried, pool.map(lambda c: left_by(["bash", "-c", c], env), tried)):
                ran += any(x in cmd for x in ("$B", "$U", "$1"))
                if "ran" in left:
                    fails.append(f"bash: {cmd!r} ran the stand-in")
    return ran, n // 40


PY_USES = [
    "print({v} in (t, 'in'))", "assert (t) or (1)", "y = [k for k in (t, {v}) if (k)]", "x = 1 if (t) else (2)", "print(len({v}))", "print(not (t))", "y = lambda: (t)", "print({v} == (t))",
    "open({v}).read()", "open({v}, 'w').write(t)", "t and (open)({v}, 'w')", "x = 1 if (t) else (open)({v}, 'w')", "w({v}, 'w')", "pathlib.Path({v}).write_text(t)", "pathlib.Path('in').rename({v})", "[open][0]({v}, 'w')",
    "if (t == 'a/b'): os.mkdir({v})", "if t == {v}: os.remove(t)", "for k in (1, 2): (w)({v}, 'w')",
]  # fmt: skip
PY_VALUES = ["'victim'", "'in'", "t", "'a/b'.split('/')[0]"]


def python_part(g, r, n, fails):
    tried = []
    for _ in range(n):
        lines = [r.choice(PY_USES).format(v=r.choice(PY_VALUES)) for _ in range(r.randrange(1, 4))]
        code = "import os, pathlib\nt = open('in').read()\n" + r.choice(["", "", "w = open\n"]) + "".join(f"try:\n    {x}\nexcept Exception: pass\n" for x in lines)
        if g.code_writes(code) and not g.code_writes(code, {"python3"}):
            tried.append(code)
    with ThreadPoolExecutor(2) as pool:
        for code, left in zip(tried, pool.map(lambda c: left_by([sys.executable, "-I", "-c", c], text="a/b"), tried)):
            if left:
                fails.append(f"python: {code!r} left {left}")
    return len(tried), n // 40


# What bash reads as a number, a pattern or a word, though it looks like an operator or a close.
TESTS = ["a", "-n a", "a == ']]'", "a =~ (a|b)", "a =~ (]]) || b", "a =~ ( ]] ) || b", "! b", "( a && b )", "a &&\n b", "a < b", "-n $(m)", "-n ${x:-b}", "a == @(a|b)", "a # c\n", '-n "]]" && a', "a =~ [a]]", "a =~ b|a", "a == [[]"]
NUMBERS = ["1", "1 << 2", "'1' << 2", '"1" << 2', "`echo 1`<<2", "x = 1 << '2'", "a[1]", "1, 2", "x ? 1 : 2", "$(m) 1", "(1) << 2", "(1 << '2')", "')' << 2"]
WORDS = ["a[1<<2]=3", "a[1 << 2]=3", "a[1<<2]+=3", 'x=$(( "1" << 2 ))', 'x="$(( \'1\' << 2 ))"', "x=$((1<<2))", "x=$[1<<2]", "x=${y:1<<2}", "a=([1]=3)", "a=([1<<2]=3)", "a=(x [1 << 2]=3)", "a[1 + 2]=3", "X=1 a[1 << 2]=3", ">/dev/null a[1<<2]=3", "a[1<<2]", "a[\']\' <<2]=3", "echo a[1 <<E ]=3\nm\nit's\nE", "declare a[1 <<E ]=3\nm\nit's\nE", "x=$(( $(cat <<E | wc -l\nm it's\nE\n) + 1 ))", "echo ]] m", "echo [[ m", "echo esac m", "echo a[1", "m <<E\nm\nE", "m <<'E' # c\nm\nE", "cat <<-E\nm\n\tE"]


def compound(r, depth=0):
    """A random compound or simple command: (its text, whether a word may follow it with no ; between)."""
    def part():
        text, closes = compound(r, depth + 1)
        return text + (r.choice([" ", " ", "; ", "\n"]) if closes else "\n" if "\n" in text else r.choice(["; ", "\n"]))

    def body():
        return "".join(part() for _ in range(r.randrange(1, 3)))

    kind = r.randrange(5 if depth > 2 else 15)
    if kind < 2:
        return r.choice(["m", "m", "! m", "m && m", "m || m", "m | m", r.choice(WORDS)]), False
    if kind == 2:
        text = f"[[ {r.choice(TESTS)} ]]"
    elif kind == 3:
        text = f"(( {r.choice(NUMBERS)} ))"
    elif kind == 4:
        text = r.choice(["case x in esac", "case x in\nesac", "case x in x) m;; esac", "case x in (x) m; esac", "case x in x) [[ a ]] esac"])
    elif kind < 8:
        text = f"if {part()}then {body()}" + (f"elif {part()}then {body()}" if r.random() < 0.3 else "") + (f"else {body()}" if r.random() < 0.4 else "") + "fi"
    elif kind == 8:
        text = f"{r.choice(['while', 'until !'])} {part()}do {body()}break; done"
    elif kind == 9:
        text = r.choice(["for i in 1", "for ((i=0; i<'1'; i++))", "for ((i=0; i<1; i++))"]) + r.choice(["; ", "\n"]) + f"do {body()}done"
    elif kind == 10:
        text = f"{{ {body()}}}"
    elif kind == 11:
        text = f"( {body()})"
    elif kind == 12:
        inner = compound(r, 3)
        text = r.choice(["f() ", "function f ", "function f() "]) + (inner[0] if inner[1] else f"{{ {body()}}}") + "\nf"
        return text, False
    elif kind == 13:
        return f"{r.choice(['m', 'echo'])} $({body()})", False
    else:
        text = f"case x in x) {body()}esac"
    return r.choice(["", "", "", "! ", "time "]) + text + r.choice(["", "", "", " 2>/dev/null", " >/dev/null 2>&1"]), True


def parts_part(g, r, n, fails):
    """Each m is a program of its own number, which leaves it in the file ran."""
    import shellpath

    tried = []
    for _ in range(n * 4):
        text = "\n".join(compound(r)[0] for _ in range(r.randrange(1, 3)))
        number = iter(range(1, 1000))
        tried.append(re.sub(r"(?<![\w$])m(?!\w)", lambda _: f"m{next(number)}", text))
    head = 'R=$PWD/ran; command_not_found_handle() { echo "$1" >>"$R"; }\n'

    def ran(cmd):
        with tempfile.TemporaryDirectory() as d:
            # (bash 5.2 never ends one in tens of thousands, a heredoc in a $(..) of a function: timeout ends it)
            p = subprocess.run(["timeout", "5", "bash", "-c", head + cmd], cwd=d, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, stdin=subprocess.DEVNULL, capture_output=True, text=True)
            left = Path(d, "ran")
            names = set(left.read_text().split()) if left.exists() else set()
            return {w for w in names if re.fullmatch(r"m\d+", w)}, p.returncode == 124 or "syntax error" in p.stderr

    count = 0
    with ThreadPoolExecutor(2) as pool:
        for cmd, (names, broken) in zip(tried, pool.map(ran, tried)):
            shellpath.Lexer.differs = False
            segs, ok = shellpath.lex(cmd)
            if shellpath.Lexer.differs:  # (read again, as decide_detail does)
                shellpath.Lexer.as_bash = True
                more, ok = shellpath.lex(cmd)
                shellpath.Lexer.as_bash, segs = False, segs + more
            found = {w for s in segs for w in s.words[shellpath.program_index(s.words) :][:1]}
            count += bool(names)
            if ok and names - found:
                fails.append(f"parts: {cmd!r} runs {sorted(names - found)}, which the splitter did not find")
            elif not ok and not broken:  # (bash cannot read it either)
                fails.append(f"parts: {cmd!r} was not read")
    return count, n // 2


def time_part(g, r, n, fails):
    """A long text beside a name only looked at is read once: words the guard looks for cost no more than others."""
    took = {}
    head = "B=$(readlink -f /x/claude); ls $B; grep 'HOME=' f; "
    texts = {w: "cat <<'E'\n" + f'{{"{w}": 1}}, ' * 9000 + "\nE" for w in ("get", "set", "shopt", "HOME=", "B=")}
    texts |= {f"echo {w}": f"a=x; echo {w} " + "w " * 12000 + "$a " * 12000 for w in ("get", "set")}
    for word, text in texts.items():
        cmd = head + text
        t0 = time.process_time()  # not the clock: other suites may hold the processors
        g.decide_detail(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/tmp"}), "/tmp")
        took[word] = time.process_time() - t0
        like = word.replace("set", "get") if word.startswith("echo") else "get"
        if took[word] > 0.5 + 2.5 * took[like]:
            fails.append(f"time: {word!r} took {took[word]:.1f} s, {like!r} {took[like]:.1f} s")
    # Many words that are patterns too, in a folder of many names: it is listed once.
    with tempfile.TemporaryDirectory() as d:
        for k in range(8000):
            Path(d, f"{k}.txt").touch()
        cmd = "\n".join(f"[[ a && b ]]; ls x{k}*" for k in range(150))
        for where in (d, "/"):
            t0 = time.process_time()
            g.decide_detail(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": where}), d)
            took[where] = time.process_time() - t0
        if took[d] > 0.6 + 2.5 * took["/"]:
            fails.append(f"time: a folder of 8,000 names took {took[d]:.1f} s, a small one {took['/']:.1f} s")
    return len(took), 7


def main(argv):
    n, seed = int(argv[1]) if len(argv) > 1 else 300, int(argv[2]) if len(argv) > 2 else 1277
    g, fails = load(), []
    for name, part in (("awk", awk_part), ("bash", bash_part), ("python", python_part), ("parts", parts_part), ("time", time_part)):
        tried, least = part(g, random.Random(f"{seed}{name}"), n, fails)
        print(f"{name}: {tried} let through and run")
        if tried < least:
            fails.append(f"{name}: only {tried} let through, want {least}: nothing was tested")
    print("\n".join(fails[:20]))
    print(f"{len(fails)} failed (n={n}, seed={seed})")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
