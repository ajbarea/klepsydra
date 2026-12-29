#!/usr/bin/env python3
"""How far the installed fleet guard is behind this checkout, for fleet doctor (#1223).

guard_behind.py ROOT COMMIT LIB MANAGED CACHE: ROOT is the checkout, COMMIT the commit the installed files came
from, LIB and MANAGED the folders they are in, CACHE a file that keeps the answer until either side moves. Prints "BEHIND<TAB>DECIDING<TAB>THE NEWEST DECIDING ONE": how many of
ROOT's commits since COMMIT changed an installed file, and how many of those can change a verdict. Fails, with
the reason on stderr, when that cannot be told; the caller then warns as for any difference.

A commit changes no verdict when what decides is the same before and after it. What decides is the parsed code
without its comments and docstrings, without what a refusal says after its kind (ctx.deny's further arguments),
without the line it writes to the log (log_refusal), and without every function and constant that only those
used. A change there counts only when it brings in a known way to stop the guard, print or change what it holds
(HALTS). Any change elsewhere counts as one that can, so there a mistake warns too often, never too seldom."""

import ast
import contextlib
import hashlib
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

LIB_FILES = ("fleet-guard.sh", "fleet_guard.py", "shellpath.py")
MANAGED_FILES = ("50-fleet-guard.json",)
ENTRY = "main"  # what fleet-guard.sh runs
LOGS = "log_refusal"


# What the logging code may not newly do: a verdict is printed after it, on the same output. These are names, so
# another way to stop, stall or print (an endless loop, os.write(1, ...)) is not seen: the guard's review is for that.
HALTS = {"exit", "_exit", "quit", "abort", "kill", "killpg", "raise_signal", "alarm", "SystemExit", "BaseException", "KeyboardInterrupt"}
HALTS |= {"execv", "execve", "execvp", "print", "stdout", "stdin", "dup2", "setattr", "delattr", "globals", "chdir", "putenv", "settrace"}
HALTS |= {"close", "closerange", "sleep", "system", "popen", "Popen", "run", "call", "check_call", "check_output"}
SHELL_HALTS = r"(?<![\w.$/-])(?:exit|exec|kill|trap|eval|source|unset|return|shopt|cd|echo|printf|read|declare|typeset|export|sleep|set\s+(?!-o pipefail\b)\S+)(?![\w.=-])"
SHELL_SETS = r"(?:^|[;&|{(]|\bdo|\bthen|\belse)\s*([A-Za-z_]\w*)(?:\[[^]]*\])?\+?="


class Unsaid(ast.NodeTransformer):
    """The code without what it only says, which is kept in `said`."""

    def __init__(self) -> None:
        self.said: list[ast.AST] = []

    def visit_Expr(self, node: ast.Expr) -> ast.AST | None:
        call = node.value
        if isinstance(call, ast.Constant):
            return ast.Pass()  # a docstring
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == LOGS:
            self.said.append(call)
            return ast.Pass()
        return self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        said = [*node.args[1:], *(k.value for k in node.keywords)]
        # An argument that sets a name decides more than the words.
        if isinstance(node.func, ast.Attribute) and node.func.attr == "deny" and not any(isinstance(x, ast.NamedExpr) for a in said for x in ast.walk(a)):
            self.said += said
            node.args, node.keywords = node.args[:1], []
        return self.generic_visit(node)


def names(node: ast.AST) -> set[str]:
    return {x.id if isinstance(x, ast.Name) else x.attr for x in ast.walk(node) if isinstance(x, ast.Name | ast.Attribute)}


def halts(node: ast.AST) -> Iterator[str]:
    """What in NODE could stop the guard, print, or change what it holds."""
    for x in ast.walk(node):
        if isinstance(x, ast.Raise | ast.Global | ast.Nonlocal) or (isinstance(x, ast.Attribute) and not isinstance(x.ctx, ast.Load)):
            yield type(x).__name__
        elif (name := x.id if isinstance(x, ast.Name) else x.attr if isinstance(x, ast.Attribute) else "") in HALTS:
            yield name


def python_decides(text: str, whole: bool) -> tuple[str, Counter[str]]:
    """The parts of TEXT that decide, in their order (with WHOLE every one, else what ENTRY reaches), and what
    in the others could stop them."""
    code, parts, order = Unsaid(), {}, []
    for node in code.visit(ast.parse(text)).body:
        own = []
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            own = [node.name]
        elif isinstance(node, ast.Assign) and all(isinstance(t, ast.Name) for t in node.targets):
            own = [t.id for t in node.targets if isinstance(t, ast.Name)]
        order.append((own, node))
        for name in own:
            parts.setdefault(name, []).append(node)

    def reached(start: set[str]) -> set[str]:
        got, todo = set(), start & set(parts)
        while todo:
            got |= todo
            todo = (set().union(*(names(n) for name in todo for n in parts[name])) & set(parts)) - got
        return got

    if not whole and ENTRY not in parts:
        raise ValueError(f"the guard has no {ENTRY}()")
    kept = set(parts) if whole else reached({ENTRY}.union(*(names(n) for own, n in order if not own)))
    only_said = reached({LOGS}.union(*(names(n) for n in code.said))) - kept
    risks = Counter(x for n in (*code.said, *(n for own, n in order if only_said & set(own))) for x in halts(n))
    return "\n".join(ast.dump(n) for own, n in order if not own or kept & set(own)), risks


def shell_decides(text: str) -> tuple[str, Counter[str]]:
    """The entry script without its comment lines and record(), which only writes the log, and what in record()
    could stop the script, print, or set what is not its own."""
    logs = re.findall(r"(?ms)^record\(\) \{.*?^\}\n", text)
    if len(logs) > 1:
        raise ValueError("the entry script has more than one record()")
    risks: Counter[str] = Counter()
    kept, before = [], ""
    for body in logs:
        text = text.replace(body, "")
        bare = "\n".join(x for x in body.split("\n") if not x.lstrip().startswith("#"))
        own = {w.split("=")[0] for line in re.findall(r"(?m)^\s*local (.*)$", bare) for w in line.split("#")[0].split()}
        risks = Counter(" ".join(x.split()) for x in re.findall(SHELL_HALTS, bare))
        risks.update(f"{x}=" for x in re.findall(SHELL_SETS, bare, re.MULTILINE) if x not in own)
    for line in text.split("\n"):
        # After a \ a # line ends the command, so it is no mere comment.
        if line.strip() and (not line.lstrip().startswith("#") or line.startswith("#!") or before.endswith("\\")):
            kept.append(line)
        before = line
    return "\n".join(kept), risks


def decides(name: str, text: str) -> tuple[str, Counter[str]]:
    if name.endswith(".py"):
        # shellpath.py is a library: all of it counts, as only fleet_guard.py knows what it uses.
        return python_decides(text, whole=name != "fleet_guard.py")
    return shell_decides(text) if name.endswith(".sh") else (text, Counter())


def differs(name: str, before: str, after: str) -> bool:
    """Whether AFTER can give another verdict than BEFORE."""
    if before == after:
        return False
    if not before or not after:
        return True
    (was, could), (now, can) = decides(name, before), decides(name, after)
    return was != now or bool(can - could)


def git(root: str, *args: str) -> str:
    # Bytes, as text would turn a CRLF into a newline, and a shell does not.
    return subprocess.run(["git", "-C", root, *args], capture_output=True, check=True, timeout=20).stdout.decode()


def file_at(root: str, commit: str, name: str) -> str:
    """The guard's file NAME at COMMIT, empty where it had none."""
    path = f"fleet/guard/{name}"
    return git(root, "show", f"{commit}:{path}") if git(root, "ls-tree", "--name-only", commit, "--", path).strip() else ""


def changes_verdict(root: str, commit: str) -> bool:
    for name in (*LIB_FILES, *MANAGED_FILES):
        before, after = (file_at(root, c, name) for c in (f"{commit}^", commit))
        try:
            if differs(name, before, after):
                return True
        except (SyntaxError, ValueError, RecursionError):
            return True
    return False


def behind(root: str, commit: str, lib: str, managed: str, cache: Path) -> str:
    for folder, files in ((lib, LIB_FILES), (managed, MANAGED_FILES)):
        for name in files:
            if (Path(folder) / name).read_bytes().decode() != file_at(root, commit, name):
                raise ValueError(f"the installed {name} is not the one of commit {commit[:12]}")
    paths = [f"fleet/guard/{name}" for name in (*LIB_FILES, *MANAGED_FILES)]
    commits = git(root, "log", "--first-parent", "--format=%H", f"{commit}..HEAD", "--", *paths).split()
    if not commits:
        raise ValueError("no commit since then changed it")
    key = f"{commit} {commits[0]} {hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}"
    try:
        was, said = cache.read_text(encoding="utf-8").split("\n", 1)
        if was == key and re.fullmatch(r"\d+\t\d+\t.*", said):
            return said
    except (OSError, ValueError):
        pass
    deciding = [c for c in commits if changes_verdict(root, c)]
    newest = " ".join(git(root, "log", "-1", "--format=%h %s", deciding[0]).split()) if deciding else ""
    said = f"{len(commits)}\t{len(deciding)}\t{newest}"
    with contextlib.suppress(OSError):  # the answer stands without it
        cache.write_text(f"{key}\n{said}", encoding="utf-8")
    return said


def main(argv: list[str]) -> int:
    if len(argv) != 5:
        print("usage: guard_behind.py ROOT COMMIT LIB MANAGED CACHE", file=sys.stderr)
        return 2
    try:
        print(behind(*argv[:4], Path(argv[4])))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"cannot tell how far the installed guard is behind: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
