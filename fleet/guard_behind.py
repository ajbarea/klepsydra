#!/usr/bin/env python3
"""How far the installed fleet guard is behind this checkout, for fleet doctor (#1223).

guard_behind.py ROOT COMMIT LIB MANAGED CACHE: ROOT is the checkout, COMMIT the commit the installed files came
from, LIB and MANAGED the folders they are in, CACHE a file that keeps the answer until either side moves. Prints "BEHIND<TAB>DECIDING<TAB>THE NEWEST DECIDING ONE": how many of
ROOT's commits since COMMIT changed an installed file, and how many of those can change a verdict. Fails, with
the reason on stderr, when that cannot be told; the caller then warns as for any difference.

A commit changes no verdict when what decides is the same before and after it. What decides is the parsed code
without its comments and docstrings, without what a refusal says after its kind (ctx.deny's further arguments),
without the line it writes to the log (log_refusal), and without every function and constant that only those
used. Any other change counts as one that can, so a mistake here warns too often, never too seldom."""

import ast
import contextlib
import hashlib
import re
import subprocess
import sys
from pathlib import Path

LIB_FILES = ("fleet-guard.sh", "fleet_guard.py", "shellpath.py")
MANAGED_FILES = ("50-fleet-guard.json",)
ENTRY = "main"  # what fleet-guard.sh runs
LOGS = "log_refusal"


class Unsaid(ast.NodeTransformer):
    """The code without what it only says."""

    def visit_Expr(self, node: ast.Expr) -> ast.AST | None:
        call = node.value
        if isinstance(call, ast.Constant):
            return ast.Pass()  # a docstring
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == LOGS:
            return ast.Pass()
        return self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        said = [*node.args[1:], *(k.value for k in node.keywords)]
        # An argument that sets a name decides more than the words.
        if isinstance(node.func, ast.Attribute) and node.func.attr == "deny" and not any(isinstance(x, ast.NamedExpr) for a in said for x in ast.walk(a)):
            node.args, node.keywords = node.args[:1], []
        return self.generic_visit(node)


def names(node: ast.AST) -> set[str]:
    return {x.id if isinstance(x, ast.Name) else x.attr for x in ast.walk(node) if isinstance(x, ast.Name | ast.Attribute)}


def python_decides(text: str, whole: bool) -> str:
    """The parts of TEXT that decide: with WHOLE every top-level one, else what ENTRY reaches."""
    parts: dict[str, list[ast.stmt]] = {}
    always: list[ast.stmt] = []
    for node in Unsaid().visit(ast.parse(text)).body:
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            own = [node.name]
        elif isinstance(node, ast.Assign) and all(isinstance(t, ast.Name) for t in node.targets):
            own = [t.id for t in node.targets if isinstance(t, ast.Name)]
        else:
            always.append(node)
            continue
        for name in own:
            parts.setdefault(name, []).append(node)
    if whole:
        kept = set(parts)
    else:
        if ENTRY not in parts:
            raise ValueError(f"the guard has no {ENTRY}()")
        kept, todo = set(), {ENTRY}.union(*(names(n) for n in always)) & set(parts)
        while todo:
            kept |= todo
            todo = (set().union(*(names(n) for name in todo for n in parts[name])) & set(parts)) - kept
    return "\n".join([*(ast.dump(n) for n in always), *(ast.dump(n) for name in sorted(kept) for n in parts[name])])


def shell_decides(text: str) -> str:
    """The entry script without its comment lines and record(), which only writes the log."""
    text, found = re.subn(r"(?ms)^record\(\) \{.*?^\}\n", "", text)
    if found > 1:
        raise ValueError("the entry script has more than one record()")
    return "\n".join(x for x in text.splitlines() if x.strip() and (not x.lstrip().startswith("#") or x.startswith("#!")))


def decides(name: str, text: str) -> str:
    if name.endswith(".py"):
        # shellpath.py is a library: all of it counts, as only fleet_guard.py knows what it uses.
        return python_decides(text, whole=name != "fleet_guard.py")
    return shell_decides(text) if name.endswith(".sh") else text


def git(root: str, *args: str) -> str:
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=True, timeout=20).stdout


def file_at(root: str, commit: str, name: str) -> str:
    """The guard's file NAME at COMMIT, empty where it had none."""
    path = f"fleet/guard/{name}"
    return git(root, "show", f"{commit}:{path}") if git(root, "ls-tree", "--name-only", commit, "--", path).strip() else ""


def changes_verdict(root: str, commit: str) -> bool:
    for name in (*LIB_FILES, *MANAGED_FILES):
        before, after = (file_at(root, c, name) for c in (f"{commit}^", commit))
        try:
            if before != after and (not before or not after or decides(name, before) != decides(name, after)):
                return True
        except (SyntaxError, ValueError, RecursionError):
            return True
    return False


def behind(root: str, commit: str, lib: str, managed: str, cache: Path) -> str:
    for folder, files in ((lib, LIB_FILES), (managed, MANAGED_FILES)):
        for name in files:
            if (Path(folder) / name).read_text(encoding="utf-8") != file_at(root, commit, name):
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
