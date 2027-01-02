#!/usr/bin/env python3
"""check_log_events.py [--format github] [DIR]: every log call in the shell and Python files names its event.

An event's name is fixed text beside the message (techne's logging standard), so a filter outlives
the wording: `fleet.send.not_sent`, never a value. The name is what a search, `fleet trace` and a
count go by, so a call without one is refused here.

  shell   flog LEVEL "message" event=fleet.AREA.WHAT [KEY=VALUE...]    (and ilog, install.sh's;
          flog_change KEY WHY and flog_change_end KEY take the same after their own words)
  Python  applog.event(log, level, "area.what", "message", ...), applog.unit(log, "area.what", ...),
          or a function of the same file that hands its own `name` or `event` on to one of them.
          log.info(...) and its like have no event, so they are refused.

service, version and run_id need no check: flog and applog put them on every line. The Rust
calls have a test of their own (logfmt.rs, every_log_call_of_the_app_names_its_event). Tests,
applog.py (techne's file) and what git does not track are not read. Prints one line a finding and
exits 1, or 0 when there is none.

What it does not see: a logger under a name that says nothing of it (it knows log, logger, _log and
their like, a name given getLogger's answer, and applog and logging under an alias), one passed as an
argument or read with getattr, a shell writer called through eval, xargs or an alias, or through a
variable when no plain level follows, and a call inside quotes: a trap's, or another script's.
The text of a here-document is read as if it were the script's own.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

# Shell functions that take LEVEL MESSAGE KEY=VALUE..., after this many words of their own.
WRITERS = {"flog": 0, "ilog": 0, "flog_change": 2, "flog_change_end": 1}
SHELL_NAME = re.compile(r"fleet(\.[a-z][a-z0-9_]*){2,}")
NAME = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+")
LEVELS = ("DEBUG", "INFO", "WARN", "ERROR", "CRITICAL")
CALL = re.compile(rf"(?<![\w$./\"'-])([\"']?)({'|'.join(WRITERS)})\1(?=[ \t]|\\\n)")
HIDDEN = re.compile(rf"(?<![\w$\"'])(\"?\$\{{?\w+\}}?\"?)[ \t]+(?:{'|'.join(LEVELS)})[ \t]")
REDIRECT = re.compile(r"(?:\d*|&|\{\w+\})(?:<<<|>>|<<|[<>])[&|]?")
# What can stand between that and the command's name: blanks, a continued line, X=y, X=$(..), >file, 2>&1.
AHEAD = re.compile(r"""(?:[ \t] | \\\n | (?<![^\s;&|({!]) (?: \w+= (?:"[^"]*"|'[^']*'|\$\((?:[^()]|\([^()]*\))*\)|[^\s()"'])* | (?:\d*|&|\{\w+\})(?:>>|[<>])&?[ \t]*[^\s()<>&;|]+ ) (?=[ \t]) )+$""", re.X)
# What a command can follow on its line: an operator, a keyword, or the pattern of a case.
BEFORE = re.compile(r"(?:^|[;&|{!]|(?<!=)\(|\b(?:if|elif|while|until|then|do|else|time)|(?:^|;;|\bin)[ \t]*\(?[^\s()$;][^()$;]*\))$")
FUNCTION = re.compile(r"^([ \t]*)(?:function[ \t]+)?(\w+)[ \t]*(?:\(\))?[ \t]*\{(.*)$", re.M)
LOGGERS = {"log", "logger", "logging", "LOG", "LOGGER", "_log", "_logger", "_LOG", "_LOGGER"}
PLAIN = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
Finding = tuple[int, str]


def scan(text: str, at: int) -> Iterator[tuple[int, str, bool]]:
    """Each character from AT on that no backslash covers: its place, the quote it stands in, if any,
    and whether a $(...) begun since AT is open."""
    quote, outer = "", []
    while at < len(text):
        yield at, quote, bool(outer)
        c = text[at]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            at += 1
        elif text.startswith("$(", at):
            outer.append(quote)
            quote = ""
            at += 1
        elif not quote and c == "(" and outer:
            outer.append("")
        elif not quote and c == ")" and outer:
            quote = outer.pop()
        elif quote:
            quote = "" if c == quote else quote
        elif c in "\"'":
            quote = c
        at += 1


def word_end(text: str, at: int) -> int:
    """Where the shell word that starts at AT ends: at a space or an operator that no quote,
    backslash or $(...) covers. The & of 2>&1 is no operator."""
    for i, quote, inner in scan(text, at):
        if not quote and not inner and text[i] in " \t\n;&|()" and not (text[i] == "&" and i > at and text[i - 1] in "<>"):
            return i
    return len(text)


def words(text: str, at: int) -> list[str]:
    """The words of the simple command that goes on at AT."""
    out = []
    while at < len(text):
        if text[at] in " \t":
            at += 1
        elif text.startswith("\\\n", at):
            at += 2
        elif text[at] in "\n;&|()#":
            break
        else:
            end = word_end(text, at)
            out.append(text[at:end])
            at = end
    # Less what sends its output elsewhere: 2>/dev/null, or > and the file after it.
    return [w for n, w in enumerate(out) if not REDIRECT.match(w) and not (n and REDIRECT.fullmatch(out[n - 1]))]


def stands_in(line: str, at: int) -> str:
    """What column AT of LINE is: code, quotes or a comment, as far as the line alone can tell."""
    for i, quote, _ in scan(line, 0):
        if i >= at:
            return "quotes" if quote else "code"
        if not quote and line[i] == "#" and (i == 0 or line[i - 1] in " \t;"):
            return "comment"
    return "code"


def starts_command(text: str, at: int) -> bool:
    """Whether the word at AT is a command's first: not an argument on a continued line, nor in an array."""
    before = AHEAD.sub("", text[max(0, at - 2000) : at])
    array = before.rfind("=(")
    return bool(BEFORE.search(before[before.rfind("\n") + 1 :])) and (array < 0 or ")" in before[array:])


def function_at(text: str, at: int) -> str:
    """The function whose body holds AT: one written on a line ends with it, another at the } under its name."""
    name = ""
    for f in FUNCTION.finditer(text, 0, at):
        end = f.end() if f[3].rstrip().endswith("}") else text.find(f"\n{f[1]}}}", f.end())
        if end < 0 or at <= end:
            name = f[2]
    return name


def shell(text: str) -> Iterator[Finding]:
    for m in HIDDEN.finditer(text):
        begin = text.rfind("\n", 0, m.start(1)) + 1
        if starts_command(text, m.start(1)) and stands_in(text[begin:].split("\n", 1)[0], m.start(1) - begin) == "code":
            yield text.count("\n", 0, m.start(1)) + 1, f"{m[1]} hides which log function this is: call it by its name"
    for m in CALL.finditer(text):
        begin = text.rfind("\n", 0, m.start()) + 1
        line = text[begin:].split("\n", 1)[0]
        if stands_in(line, m.start() - begin) == "comment":
            continue
        got = words(text, m.end())
        if got[:1] == ['"$@"'] and function_at(text, m.start()) in WRITERS:
            continue  # a writer that hands its arguments on: its callers are read
        got = got[WRITERS[m[2]] :]
        if m[2] == "flog_change_end" and not got:
            continue  # its own line, whose name it holds
        n = text.count("\n", 0, m.start()) + 1
        if not got or not (got[0] in LEVELS or got[0].startswith('"$')):
            yield n, f"{m[2]} takes a level first ({', '.join(LEVELS)}), not {got[0] if got else 'nothing'}"
        names = [w.removeprefix("event=") for w in got[1:] if w.startswith("event=")]
        if len(names) != 1:
            yield n, f"{m[2]} has {'no' if not names else 'more than one'} event: add event=fleet.AREA.WHAT after the message"
        elif not SHELL_NAME.fullmatch(names[0]):
            yield n, f"event={names[0]} is no fixed name of the form fleet.AREA.WHAT (lower case, words joined by _)"


def names_of(tree: ast.Module) -> tuple[set[str], set[str], dict[str, tuple[int | None, str]], set[str]]:
    """What this file calls a logger, applog, applog's two writers, and logging's own plain ones."""
    makers = {"getLogger"}
    loggers, applogs, writers, plain = set(LOGGERS), {"applog", "start_log"}, {}, set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                {"logging": loggers, "applog": applogs}.get(a.name, set()).add(a.asname or a.name)
        elif isinstance(node, ast.ImportFrom) and node.module in ("applog", "logging"):
            for a in node.names:
                name = a.asname or a.name
                if a.name == "getLogger":
                    makers.add(name)
                if node.module == "applog" and a.name in ("event", "unit"):
                    writers[name] = (2 if a.name == "event" else 1, "")
                elif node.module == "logging" and a.name in PLAIN:
                    plain.add(name)
        elif isinstance(node, ast.Assign | ast.AnnAssign) and isinstance(node.value, ast.Call):
            f = node.value.func
            if (f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None) in makers:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                loggers |= {t.id if isinstance(t, ast.Name) else t.attr for t in targets if isinstance(t, ast.Name | ast.Attribute)}
    return loggers, applogs, writers, plain


def is_logger(node: ast.expr, loggers: set[str]) -> bool:
    if isinstance(node, ast.Call):
        node = node.func
        return (node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None) == "getLogger"
    return (node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None) in loggers


def given(call: ast.Call, place: int | None, keyword: str) -> ast.expr | None:
    """The argument CALL passes at PLACE, or by KEYWORD."""
    for k in call.keywords:
        if k.arg == keyword:
            return k.value
    if place is None or len(call.args) <= place or any(isinstance(a, ast.Starred) for a in call.args[: place + 1]):
        return None
    return call.args[place]


def fixed(node: ast.expr | None) -> bool:
    """Whether NODE is a name written out, or a choice between such names."""
    if isinstance(node, ast.IfExp):
        return fixed(node.body) and fixed(node.orelse)
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and bool(NAME.fullmatch(node.value))


def python(text: str) -> Iterator[Finding]:
    tree = ast.parse(text)
    inside: dict[ast.AST, ast.FunctionDef] = {}
    for f in ast.walk(tree):  # outer functions first, so the innermost one stays
        if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef):
            for node in ast.walk(f):
                inside[node] = f
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    # What takes an event's name, and where: applog's two, a flog of the file's own (it is the
    # shell's), and each function found to hand its parameter on to one of them.
    loggers, applogs, takes, plain = names_of(tree)
    for f in ast.walk(tree):
        if isinstance(f, ast.FunctionDef) and f.name == "flog":
            takes["flog"] = (None, "event")
    told: dict[int, str] = {}
    before = -1
    while before != len(takes):
        before = len(takes)
        told.clear()
        for call in calls:
            f = call.func
            if isinstance(f, ast.Attribute) and f.attr in ("event", "unit") and not is_logger(f.value, loggers):
                whose = f.value.func if isinstance(f.value, ast.Call) else f.value
                if not (isinstance(whose, ast.Name) and whose.id in applogs):
                    continue
                name = given(call, 2 if f.attr == "event" else 1, "")
            elif isinstance(f, ast.Name) and f.id in takes:
                name = given(call, *takes[f.id])
            elif (isinstance(f, ast.Attribute) and f.attr in PLAIN and is_logger(f.value, loggers)) or (isinstance(f, ast.Name) and f.id in plain):
                told[call.lineno] = f"{ast.unparse(f)}(...) has no event: use applog.event(log, level, \"area.what\", ...)"
                continue
            else:
                continue
            if fixed(name):
                continue
            owner = inside.get(call)
            if isinstance(name, ast.Name) and owner is not None and owner.name != "flog":
                params = [a.arg for a in (*owner.args.posonlyargs, *owner.args.args)]
                if name.id in params or name.id in [a.arg for a in owner.args.kwonlyargs]:
                    takes[owner.name] = (params.index(name.id) if name.id in params else None, name.id)
                    continue
            told[call.lineno] = "this log call has no event" if name is None else f"the event {ast.unparse(name)} is no fixed name of the form area.what"
    yield from sorted(told.items())


def files(root: Path) -> list[Path]:
    # Without git's own variables (GIT_DIR, set by an alias or `git rebase --exec`), which name another repo.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    said = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, text=True, check=True, env=env).stdout
    out = []
    for name in filter(None, said.split("\0")):
        p = Path(name)
        if p.name.startswith("test_") or {"tests", "fixtures"} & set(p.parts) or p.name == "applog.py" or not (root / p).is_file():
            continue
        if p.suffix in (".sh", ".py") or (not p.suffix and (root / p).read_bytes()[:40].startswith((b"#!/bin/bash", b"#!/usr/bin/env bash"))):
            out.append(p)
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Every log call names its event.")
    p.add_argument("--format", choices=("text", "github"), default="text")
    p.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parent.parent)
    a = p.parse_args(argv)
    found = 0
    for f in files(a.root):
        text = (a.root / f).read_text(encoding="utf-8")
        for line, what in (python if f.suffix == ".py" else shell)(text):
            found += 1
            print(f"::error file={f},line={line},title=log event::{what}" if a.format == "github" else f"{f}:{line}: {what}")
    print(f"{found} log calls to name" if found else "every log call names its event")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
