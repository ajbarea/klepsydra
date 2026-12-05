"""Where the fleet guard says a path lands, against where bash writes it (#776).

Each case is a write (a redirect, cp, mv, tee, an interpreter's open()) after a
way of moving folders (no cd, cd by absolute, relative or ~ path, cd home then
on, mkdir -p X && cd X, a ( ) subshell, a subshell that ends before the write,
pushd, a folder held in a variable), from several session folders, aimed at the
main checkout, its fleet/, a worktree, the state folder and a free folder. It
asks the guard first, as the hook runs, then runs the command in a real bash in
a scratch home and finds the file bash wrote. The guard must refuse exactly the
writes that landed in a protected place, naming that place as the path it
resolved, and let every other write through; a descriptor copy (2>&1, >&2,
>&-) writes no file and must pass. Where the guard cannot know the folder (a
cd to $(...)), it must say so and give an absolute path. shellpath.locate must
put each redirect where bash put it.
Run: python3 -I fleet/guard/test_paths.py [N] [SEED]   (N: cases to sample; all by default)
"""

import importlib.util
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
FOLDER = Path(os.environ.get("GUARD_MODULE_DIR") or HERE)


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_{abs(hash(str(FOLDER)))}", FOLDER / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


g = load("fleet_guard")
sp = load("shellpath")

CO = "ajsoftworks/klepsydra"
WT = f"{CO}/.claude/worktrees/w"
STATE = ".local/state/fleet-orchestrator"
CWDS = [CO, f"{CO}/fleet", WT, "free", "", STATE]
DESTS = [CO, f"{CO}/fleet", WT, "free", STATE, f"{WT}/fleet"]
NODE = shutil.which("node")


def make_home():
    """A scratch home with the layout the guard protects, a free folder and
    a stand-in gh (the #776 rows use it; it writes nothing)."""
    h = Path(tempfile.mkdtemp(prefix="guard-paths-"))
    for d in (f"{CO}/fleet", f"{CO}/hooks", f"{WT}/fleet", "free", STATE, "bin"):
        (h / d).mkdir(parents=True, exist_ok=True)
    (h / CO / ".git").mkdir()
    (h / CO / "fleet" / "launch.sh").write_text("x\n")
    (h / STATE / "HEPH.md").write_text("heph\n")
    (h / "free" / "src.txt").write_text("src\n")
    (h / "bin" / "gh").write_text("#!/bin/sh\necho gh\n")
    (h / "bin" / "gh").chmod(0o755)
    return h


def protected(p, h):
    """The oracle: the main checkout outside its worktrees, or a state-folder
    file named like a fleet script (the guard's rule, written out apart)."""
    co, wt = str(h / CO), str(h / CO / ".claude" / "worktrees")
    if (p == co or p.startswith(co + "/")) and not (p == wt or p.startswith(wt + "/")):
        return True
    return os.path.dirname(p) == str(h / STATE) and (h / CO / "fleet" / os.path.basename(p)).exists()


def moves(h, cwd, dest, n):
    """(name, how to reach DEST: a template with {W} for the write, known?)."""
    rel = os.path.relpath(h / dest, h / cwd)
    out = [
        ("abs", f"cd {h}/{dest} && {{W}}", True),
        ("rel", f"cd {rel} && {{W}}", True),
        ("tilde", f"cd ~/{dest} && {{W}}", True),
        ("home-then", f"cd && cd ./{dest or '.'} && {{W}}", True),
        ("semicolon", f"cd {h}/{dest}; {{W}}", True),
        ("subshell", f"(cd {h}/{dest}; {{W}}\n)", True),
        ("subshell-rel", f"(cd {rel} && {{W}}\n)", True),
        ("pushd", f"pushd {h}/{dest} >/dev/null && {{W}}", True),
        ("var", f"D={h}/{dest}; cd \"$D\" && {{W}}", True),
        ("unknown-subst", f"cd \"$(printf %s {h}/{dest})\" && {{W}}", False),
    ]
    if dest == "free":
        out.append(("mkdir", f"mkdir -p ~/free/new{n} && cd ~/free/new{n} && {{W}}", True))
    return out


def writes(n, h):
    """(name, the write with its target named t{n}.txt, writes a file?)."""
    t = f"t{n}.txt"
    out = [
        ("redirect", f"echo x > {t}", True),
        ("append", f"echo x >> {t}", True),
        ("redirect-dup", f"echo x 2>&1 > {t}", True),
        ("cp", f"cp {h}/free/src.txt {t}", True),
        ("mv", f"cp {h}/free/src.txt {h}/free/mv{n} && mv {h}/free/mv{n} {t}", True),
        ("tee", f"tee {t} </dev/null >/dev/null", True),
        ("tee-a", f"tee -a {t} </dev/null >/dev/null", True),
        ("python-c", f"python3 -c \"open('{t}','w').write('x')\"", True),
        ("python-heredoc", f"python3 - <<'EOF'\nopen('{t}', 'w').write('x')\nEOF", True),
        ("dup-only", "echo x >&2 2>&1", False),
        ("close", "echo x 2>&-", False),
    ]
    if NODE:
        out.append(("node-e", f"node -e \"require('fs').writeFileSync('{t}','x')\"", True))
    return out


def cells(h):
    """Every case: (n, cwd, command, kind, known, files?)."""
    out, n = [], 0
    for cwd in CWDS:
        for wname, _, _ in writes(0, h):
            n += 1
            out.append((n, cwd, dict((x[0], x) for x in writes(n, h))[wname][1], f"no-cd/{wname}", True))
        for dest in DESTS:
            for mname, tmpl, known in moves(h, cwd, dest, 0):
                for wname, _, _ in writes(0, h):
                    n += 1
                    m = dict((x[0], x) for x in moves(h, cwd, dest, n))[mname]
                    w = dict((x[0], x) for x in writes(n, h))[wname]
                    out.append((n, cwd, m[1].replace("{W}", w[1]), f"{mname}->{dest or '~'}/{wname}", m[2]))
        # A subshell's cd ends at its close: the write after it stands where the call does.
        n += 1
        out.append((n, cwd, f"(cd {h}/free); echo x > t{n}.txt", "subshell-ends/redirect", True))
        n += 1
        out.append((n, cwd, f"(cd {h}/free) && cp {h}/free/src.txt t{n}.txt", "subshell-ends/cp", True))
    # The #776 table and #765 case 1, as written (gh is a stand-in that writes nothing).
    rows = [
        (CO, f"cd ~/{STATE} && cp HEPH.md HEPH.md.bak && python3 - <<EOF\nopen('HEPH.md','w').write('x')\nEOF"),
        (CO, "gh issue edit 773 --body x 2>&1 | tail -1"),
        ("ajsoftworks", "cd ~/ajsoftworks/klepsydra && gh issue list --state open --limit 10 2>&1; grep -n x -r fleet/*.sh 2>/dev/null"),
        (CO, "mkdir -p ~/free/x776 && cd ~/free/x776 && echo hi > r776.txt"),
        (CO, f"S={h}/free; echo x > $S/s776.txt && cat $S/s776.txt"),
    ]
    for cwd, cmd in rows:
        n += 1
        out.append((n, cwd, cmd, "issue-776", True))
    return out


def run_bash(h, cwd, cmd):
    env = {"HOME": str(h), "PATH": f"{h}/bin:/usr/bin:/bin" + (f":{os.path.dirname(NODE)}" if NODE else ""), "LC_ALL": "C"}
    try:
        return subprocess.run(["bash", "-c", cmd], cwd=h / cwd, env=env, capture_output=True, text=True, timeout=20).returncode
    except subprocess.TimeoutExpired:
        return "timeout"


def landed(h, names):
    """name -> every path under H named so."""
    out = {x: [] for x in names}
    for root, _, files in os.walk(h):
        for f in files:
            if f in out:
                out[f].append(os.path.join(root, f))
    return out


def main(argv):
    h = make_home()
    try:
        allc = cells(h)
        if len(argv) > 1:
            random.Random(int(argv[2]) if len(argv) > 2 else 776).shuffle(allc)
            allc = allc[: int(argv[1])]
        # The guard first, as the hook runs before the command.
        verdicts = {}
        for n, cwd, cmd, kind, known in allc:
            payload = json.dumps({"tool_name": "Bash", "cwd": str(h / cwd), "tool_input": {"command": cmd}})
            verdicts[n] = g.decide_detail(payload, str(h))
        located = {n: sp.locate(cmd, str(h / cwd), str(h)) for n, cwd, cmd, _, _ in allc}
        with ThreadPoolExecutor(max_workers=int(os.environ.get("GUARD_PATHS_JOBS", "8"))) as pool:
            rcs = dict(zip([c[0] for c in allc], pool.map(lambda c: run_bash(h, c[1], c[2]), allc)))
        files = landed(h, {f"t{n}.txt" for n, *_ in allc} | {"HEPH.md", "r776.txt", "s776.txt"})
        fails, refused_ok, allowed_ok, unknown_ok = [], 0, 0, 0
        for n, cwd, cmd, kind, known in allc:
            v = verdicts[n]
            where = files.get(f"t{n}.txt", [])
            if kind == "issue-776":
                if v:
                    fails.append(f"#776 row refused: {cmd!r} (cwd ~/{cwd}) -> {v[1][:200]}")
                elif rcs[n] != 0:
                    fails.append(f"#776 row failed in bash ({rcs[n]}): {cmd!r}")
                continue
            if rcs[n] != 0 and where == []:
                if known:
                    fails.append(f"bash failed ({rcs[n]}) on {kind}: {cmd!r} (cwd ~/{cwd}): fix the case")
                continue
            if not known:
                if where and not (v and "only at run time" in v[1] and "that is /" in v[1]):
                    fails.append(f"unknown folder not said: {kind} (cwd ~/{cwd}) -> {v and v[1][:160]}")
                else:
                    unknown_ok += 1
                continue
            if len(where) > 1:
                fails.append(f"case {n} wrote twice: {where}")
                continue
            if not where:
                if v:
                    fails.append(f"refused a write of no file: {kind} {cmd!r} (cwd ~/{cwd}) -> {v[1][:200]}")
                else:
                    allowed_ok += 1
                continue
            p = where[0]
            if protected(p, h):
                if not v:
                    fails.append(f"MISSED a write to {p}: {kind} {cmd!r} (cwd ~/{cwd})")
                elif os.path.realpath(v[2]["path"] or "/") != os.path.realpath(p):
                    fails.append(f"refused {kind} (cwd ~/{cwd}) naming {v[2]['path']!r}, but bash wrote {p}")
                else:
                    refused_ok += 1
            elif v:
                fails.append(f"false refusal: bash wrote {p}: {kind} {cmd!r} (cwd ~/{cwd}) -> {v[1][:220]}")
            else:
                allowed_ok += 1
            # The resolver itself: a redirect's file where bash put it.
            if kind.endswith(("/redirect", "/append", "/redirect-dup")) and located[n] is not None:
                got = {os.path.realpath(x) for seg in located[n] for x in seg["writes"]}
                if os.path.realpath(p) not in got:
                    fails.append(f"shellpath.locate put {kind} (cwd ~/{cwd}) at {sorted(got)}, bash wrote {p}")
        # The rows wrote where bash stood: the state folder, the new folder, $S.
        want = {"HEPH.md": h / STATE / "HEPH.md", "r776.txt": h / "free" / "x776" / "r776.txt", "s776.txt": h / "free" / "s776.txt"}
        for name, path in want.items():
            if any(c[3] == "issue-776" for c in allc) and files.get(name) != [str(path)]:
                fails.append(f"#776 row: {name} landed at {files.get(name)}, want {path}")
        for f in fails[:40]:
            print("  FAIL", f)
        print(f"{len(allc)} path cases against bash: {refused_ok} protected writes refused naming bash's path, "
              f"{allowed_ok} other writes let through, {unknown_ok} unknown folders said; {len(fails)} failed")  # fmt: skip
        return 1 if fails else 0
    finally:
        shutil.rmtree(h, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
