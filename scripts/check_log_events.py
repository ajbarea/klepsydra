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
"""

from __future__ import annotations

import argparse
import ast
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
CALL = re.compile(rf"(?<![\w$./-])({'|'.join(WRITERS)})(?=[ \t])")
FUNCTION = re.compile(r"^([ \t]*)(?:function[ \t]+)?(\w+)[ \t]*(?:\(\))?[ \t]*\{(.*)$", re.M)
LOGGERS = {"log", "logger", "logging", "LOG", "LOGGER"}
PLAIN = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
Finding = tuple[int, str]


def word_end(text: str, at: int) -> int:
    """Where the shell word that starts at AT ends: at a space or an operator that no quote,
    backslash or $(...) covers."""
    quote, outer = "", []
    while at < len(text):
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
        elif not outer and c in " \t\n;&|()":
            return at
        at += 1
    return at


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
    return out


def in_comment(line: str, at: int) -> bool:
    """Whether column AT of LINE stands in a comment, as far as the line alone can tell."""
    quote = ""
    for i, c in enumerate(line[:at]):
        if quote:
            quote = "" if c == quote and line[i - 1 : i] != "\\" else quote
        elif c in "\"'" and line[i - 1 : i] != "\\":
            quote = c
        elif c == "#" and (i == 0 or line[i - 1] in " \t;"):
            return True
    return False


def function_at(text: str, at: int) -> str:
    """The function whose body holds AT: one written on a line ends with it, another at the } under its name."""
    name = ""
    for f in FUNCTION.finditer(text, 0, at):
        end = f.end() if f[3].rstrip().endswith("}") else text.find(f"\n{f[1]}}}", f.end())
        if end < 0 or at <= end:
            name = f[2]
    return name


def shell(text: str) -> Iterator[Finding]:
    for m in CALL.finditer(text):
        begin = text.rfind("\n", 0, m.start()) + 1
        line = text[begin:].split("\n", 1)[0]
        if in_comment(line, m.start() - begin):
            continue
        got = words(text, m.end())
        if got[:1] == ['"$@"'] and function_at(text, m.start()) in WRITERS:
            continue  # a writer that hands its arguments on: its callers are read
        got = got[WRITERS[m[1]] :]
        if m[1] == "flog_change_end" and not got:
            continue  # its own line, whose name it holds
        n = text.count("\n", 0, m.start()) + 1
        if not got or not (got[0] in LEVELS or got[0].startswith('"$')):
            yield n, f"{m[1]} takes a level first ({', '.join(LEVELS)}), not {got[0] if got else 'nothing'}"
        names = [w.removeprefix("event=") for w in got[1:] if w.startswith("event=")]
        if len(names) != 1:
            yield n, f"{m[1]} has {'no' if not names else 'more than one'} event: add event=fleet.AREA.WHAT after the message"
        elif not SHELL_NAME.fullmatch(names[0]):
            yield n, f"event={names[0]} is no fixed name of the form fleet.AREA.WHAT (lower case, words joined by _)"


def is_logger(node: ast.expr) -> bool:
    if isinstance(node, ast.Call):
        node = node.func
        return isinstance(node, ast.Attribute) and node.attr == "getLogger"
    return isinstance(node, ast.Name) and node.id in LOGGERS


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
    takes: dict[str, tuple[int | None, str]] = {}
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
            if isinstance(f, ast.Attribute) and f.attr in ("event", "unit") and not is_logger(f.value):
                whose = f.value.func if isinstance(f.value, ast.Call) else f.value
                if not (isinstance(whose, ast.Name) and whose.id in ("applog", "start_log")):
                    continue
                name = given(call, 2 if f.attr == "event" else 1, "")
            elif isinstance(f, ast.Name) and f.id in takes:
                name = given(call, *takes[f.id])
            elif isinstance(f, ast.Attribute) and f.attr in PLAIN and is_logger(f.value):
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
    said = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, text=True, check=True).stdout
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
