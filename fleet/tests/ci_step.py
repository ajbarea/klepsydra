"""One CI step's command: a check that skips itself fails it, and what failed leaves its logs (#1282).

  python3 -I fleet/tests/ci_step.py COMMAND [ARGS...]

box.sh runs every CI step this way, inside the step's box; no run on a person's machine goes through it. The
command's output passes on as it comes, stderr with it, and the exit status is the command's own, but for:

  a skip   a line that says a check did not run. In CI nothing may be missing, so the step fails and names it,
           unless ci-skips.txt, beside this file, has a line for it with the reason.
  a fail   the suite's own logs are left in RUNNER_TEMP/suite-logs, for the job's last step to upload. A suite
           removes its folder when it ends; isolate.sh and isolate.py copy the logs in it first (`keep`),
           when TEST_LOGS names a folder. The repository is public, so nothing gets from there into
           suite-logs but through trace.py's scrub, which the guard's log passes too (`publish`).
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
VAR = "TEST_LOGS"  # the folder the copies go in: set here alone, for the suites a step starts
STOPS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# How the suites say it: their own line, unittest's count, node's and cargo's.
SKIPPED = re.compile(
    r"\s*(?:skip|SKIP|Skip|skipped|skipping|Skipping)\b.*"
    r"|(?!\s*(?:ok|FAIL|caught|killed|SURVIVED|\u2714|\u2716)\s)[^:]{1,60}: skipped\b.*"
    r"|(?:OK|FAILED) \(.*\bskipped=[1-9].*"
    r"|\s*(?:#|\u2139) skipped [1-9].*"
    r"|test result: .* [1-9][0-9]* ignored;.*"
)
LEFT = 2.0  # seconds a process the command left may hold its output, as long as box.py gives it to end
LOGS = re.compile(r".+\.(?:log|jsonl|err|out|txt|tsv|json)|log")
UNNAMED = re.compile(r'[":<>|*?\r\n]')  # what actions/upload-artifact takes in no file's name
MOST, LARGEST = 300, 256 * 1024  # files of one suite; bytes of one file, its end
CASES = 20  # failed cases of one Python suite whose logs are copied
LINE = 4096  # bytes of a line with no end yet: a skip is known by its start
A_LINE_A_RECORD = re.compile(r".+\.(?:log|jsonl)|log")  # may be cut: no secret of theirs is named on another line
# A private key, by the lines that name it: in a record or a repr the rest of it stands on the same line.
KEY = re.compile(r"(BEGIN|END) [A-Z0-9 ]{0,40}PRIVATE KEY")
KEY_LINE = re.compile(r"[A-Za-z0-9+/=]{16,}\W*\Z")  # how a line of one ends, whatever stands before it
KEY_LAST = re.compile(r"\s*(?!(?:[A-Za-z]{4})*[A-Za-z]{0,2}=\s*\Z)(?=[a-z]*[A-Z0-9+/=])[A-Za-z0-9+/=]+\s*")  # and its last one, if short: no plain word, nor a name
# A name whose value is a record, a list or an object, or stands on the lines below it.
NAMED = re.compile(r"""([\w.-]{1,80})(?:\\*["'])?\s{0,4}[:=]>?\s{0,20}([\w.]{0,80}[\[{(]|[|>]?[+-]?\s*\Z)""")
DEEP = 8  # texts inside texts that are read as records
VAIN = 16 * LARGEST  # characters read as records that were none, for one text: then the rest is read as text
STALL = 30.0  # seconds more for a step whose own reader is slow
DECODER = json.JSONDecoder()


# --- skips -------------------------------------------------------------------------------


def allowed(text: str) -> list[tuple[re.Pattern, str]]:
    """ci-skips.txt: a line's whole text as a regular expression, a tab, and why CI may skip it."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        what, _, why = line.partition("\t")
        if not what.strip() or len(why.split()) < 3:
            raise ValueError(f"ci-skips.txt line {n}: TEXT, a tab and a reason in words: {line!r}")
        out.append((re.compile(what), why.strip()))
    return out


class Skips:
    """Reads the output as it passes, and keeps the skips no line of the list allows."""

    def __init__(self, listed: list[tuple[re.Pattern, str]]) -> None:
        self.listed = listed
        self.rest = b""
        self.found: list[str] = []

    def feed(self, data: bytes) -> None:
        *lines, self.rest = re.split(rb"[\r\n]", self.rest + data)
        for line in lines:
            self.line(line)
        self.rest = self.rest[:LINE]

    def end(self) -> list[str]:
        self.line(self.rest)
        self.rest = b""
        return self.found

    def line(self, raw: bytes) -> None:
        text = ANSI.sub("", raw.decode("utf-8", "replace"))
        if SKIPPED.fullmatch(text) and not any(what.fullmatch(text.strip()) for what, _ in self.listed):
            self.found.append(text.strip())


# --- the logs of a failed suite ----------------------------------------------------------


def tracer():
    """trace.py: `scrub` hides a credential in a text, or under its name in a record; `secret_key` knows such a name."""
    spec = importlib.util.spec_from_file_location("trace_for_logs", HERE.parent / "trace.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look themselves up
    spec.loader.exec_module(module)
    return module


def inside(found, trace, depth: int):
    """A record with each text in it read as a log of its own: before its fields are hidden, which may cut into one."""
    if isinstance(found, dict):
        return {k: inside(v, trace, depth) for k, v in found.items()}
    if isinstance(found, list):
        return [inside(v, trace, depth) for v in found]
    return clean(found, trace, depth + 1) if isinstance(found, str) and re.search(r"[\[{\n]", found) else found


def no_keys(text: str) -> str:
    """TEXT without its private keys: each line that names one, and the lines of one beside it."""
    if "PRIVATE KEY" not in text:
        return text
    lines = text.split("\n")
    marks = [(i, names[0], names[-1]) for i, line in enumerate(lines) if (names := KEY.findall(line))]
    of_one = {i for i, line in enumerate(lines) if KEY_LINE.search(line[-80:])}
    gone = set()
    for n, (i, first, last) in enumerate(marks):
        if last == "BEGIN":
            upto, then = marks[n + 1][:2] if n + 1 < len(marks) else (len(lines), "")
            for j in range(i + 1, upto):
                if j in of_one:
                    gone.add(j)
                elif then != "END" and (j - 1 in gone or j > i + 6):  # cut off: its end, or (after a few header lines) none
                    if KEY_LAST.fullmatch(lines[j]) and j - 1 in gone:
                        gone.add(j)
                    break
        if first == "END":
            j = i - 1
            if j >= 0 and (KEY_LAST.fullmatch(lines[j]) or j - 1 in of_one):  # its last line may be short
                gone.add(j)
                j -= 1
            while j in of_one and j not in gone:
                gone.add(j)
                j -= 1
    for i in gone:
        lines[i] = ""
    for i, *_ in marks:
        lines[i] = "<redacted: a private key>"
    return "\n".join(lines)


def clean(text: str, trace, depth: int = 0) -> str:
    """TEXT with its secrets hidden: private keys whole, each JSON record in it by its fields, then all as text."""
    text = no_keys(ANSI.sub("", text))
    out, at, past, vain = [], 0, 0, 0
    for m in re.finditer(r"[\[{]", text) if depth < DEEP else ():
        if m.start() < past:  # in a record that was read whole
            continue
        try:
            found, end = DECODER.raw_decode(text, m.start())
            safe = trace.scrub(inside(found, trace, depth))
        except ValueError as e:  # no record, or one with a number too long to read
            vain += max(getattr(e, "pos", 0) - m.start(), 1)
            if vain > VAIN:
                break
            continue
        except RecursionError:  # as deep as that is no record, and each try costs
            break
        past = end
        if safe != found:  # one with nothing to hide stays as it was written
            out += [text[at : m.start()], json.dumps(safe, ensure_ascii=False)]
            at = end
    text = "".join(out) + text[at:]
    # What is left is no whole record: a secret's value that opens one goes to the end of its line, and with it the
    # lines below that stand deeper.
    lines, under, listed = text.split("\n"), None, False
    for i, line in enumerate(lines):
        indent = len(line) - len(line.lstrip())
        if under is not None and (indent > under or not line.strip() or (listed and indent == under and line.lstrip().startswith("- "))):
            lines[i] = ""
            continue
        under = None
        for m in NAMED.finditer(line):
            if trace.secret_key(m[1]):
                listed = not m[2].strip()
                below = next((x for x in lines[i + 1 : i + 20] if x.strip()), "") if listed else ""
                deep = len(below) - len(below.lstrip())
                if listed and deep <= indent and not (deep == indent and below.lstrip().startswith("- ")):
                    break  # its value is the next word, which the scrub below takes
                lines[i], under = line[: m.start(2)] + "<redacted>", indent
                break
    return trace.scrub("\n".join(lines))


def keep(work: str, dest: str, suite: str) -> int:
    """Copy the logs in WORK to DEST/SUITE as they are; how many. Follows no link."""
    count = 0
    for folder, inside, files in os.walk(work):
        inside[:] = sorted(d for d in inside if d not in (".git", "node_modules") and Path(folder, d) != Path(dest))
        for name in sorted(files):
            if count >= MOST:
                return count
            if not LOGS.fullmatch(name):
                continue
            path = Path(folder, name)
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as f:
                    now = os.fstat(fd)
                    if not stat.S_ISREG(now.st_mode) or not now.st_size:
                        continue
                    cut = now.st_size > LARGEST
                    if cut and not A_LINE_A_RECORD.fullmatch(name):
                        continue
                    f.seek(max(0, now.st_size - LARGEST))
                    raw = f.read(LARGEST)
                if cut:  # from a whole line on: half a secret has no shape to know it by
                    raw = raw.partition(b"\n")[2]
                    # Nor may it start inside a block, whose name is above the cut.
                    raw = re.sub(rb"\A(?:[ \t\]})][^\n]*(?:\n|\Z))+", b"", raw)
                if not raw or b"\0" in raw:  # no text, or in an encoding the scrub cannot read
                    continue
                to = Path(dest, suite, path.relative_to(work))
                to.parent.mkdir(parents=True, exist_ok=True)
                to.write_bytes(raw)
            except OSError:
                continue
            count += 1
    return count


def publish(kept: Path, logs: Path) -> int:
    """Write what `keep` copied to LOGS, its secrets hidden, names of files too; how many files."""
    trace, count = tracer(), 0
    for path in sorted(p for p in kept.rglob("*") if p.is_file()):
        name = UNNAMED.sub("_", trace.scrub(str(path.relative_to(kept))))
        to = logs / name
        try:
            text = clean(path.read_text(encoding="utf-8", errors="replace"), trace)
            to.parent.mkdir(parents=True, exist_ok=True)
            while to.exists():  # two names the change above made one
                to = to.with_name(f"again-{to.name}")
            to.write_text(text, encoding="utf-8", errors="backslashreplace")  # half an emoji has no bytes
        except Exception as e:  # that log's alone
            print(f"a log is not kept: {name}: {type(e).__name__}", flush=True)
            continue
        count += 1
    return count


def watch_cases(work: str, dest: str) -> None:
    """In a Python suite: a case that failed has the logs in WORK copied before its own cleanup removes them."""
    name, real, seen = f"{Path(sys.argv[0]).name}-{os.getpid()}", unittest.TestCase.doCleanups, []

    def clean_up(case):
        # unittest runs it with the case's outcome at hand; a Python that names it another way copies each case's.
        if not getattr(getattr(case, "_outcome", None), "success", False) and len(seen) < CASES:
            seen.append(case)
            keep(work, dest, f"{name}/{len(seen)}-{type(case).__name__}.{case._testMethodName}")
        return real(case)

    unittest.TestCase.doCleanups = clean_up
    hook = sys.excepthook

    def stopped(*what):  # a stop (GitHub sends INT first) skips the cases' cleanups, and their folders go at exit
        keep(work, dest, f"{name}/stopped")
        hook(*what)

    sys.excepthook = stopped


# --- the step ----------------------------------------------------------------------------


def holders(pipe: int) -> str:
    """The processes that hold PIPE, but this one: their numbers and commands, as box.py names what it ends."""
    found = []
    for fd in Path("/proc").glob("[0-9]*/fd/*"):
        with contextlib.suppress(OSError):
            pid = fd.parts[2]
            if int(pid) != os.getpid() and os.readlink(fd) == f"pipe:[{pipe}]" and pid not in (one.split()[0] for one in found):
                said = Path("/proc", pid, "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
                found.append(f"{pid} {said.strip()[:80]}".replace("%", "%25").replace("\n", " "))
    return ", ".join(found[:5]) or "it"


def run(command: list[str], skips: Skips, env: dict[str, str]) -> int:
    """COMMAND's exit status. Its output passes on unchanged."""
    # The box stops the whole group, this one with it: it stays to pass on what the suite still says.
    for sig in STOPS:
        if signal.getsignal(sig) != signal.SIG_IGN:
            signal.signal(sig, lambda *_: None)
    # The signals as the box set them (box.py `begin`): Python would put SIGPIPE back, and ignores SIGXFSZ.
    child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, restore_signals=False,
                             preexec_fn=lambda: signal.signal(signal.SIGXFSZ, signal.SIG_DFL))
    fd = child.stdout.fileno()
    ended = held = stalled = 0.0  # when it was first seen ended; how long this one's own reader kept it since
    while True:
        if not ended and child.poll() is not None:
            ended = time.monotonic()
        if ended and time.monotonic() - ended - min(stalled, STALL) >= LEFT:
            held = 1
            who = holders(os.fstat(fd).st_ino)
            break
        if select.select([fd], [], [], 0.1)[0]:
            if not (data := os.read(fd, 65536)):
                break
            began = time.monotonic()
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
            stalled += time.monotonic() - began if ended else 0
            skips.feed(data)
    code = child.wait()
    code = 128 - code if code < 0 else code
    if held:  # not left to the box: this end closes the pipe, and the process may be gone before the box looks
        print(f"::error title=A step left a process::{who} still held the step's output {LEFT:.0f} s after the step's end", flush=True)
    return code or int(held)


def main(argv: list[str]) -> int:
    if len(argv) >= 4 and argv[0] == "--keep":  # isolate.sh, as a suite ends
        keep(*argv[1:4])
        return 0
    if not argv:
        print("usage: ci_step.py COMMAND [ARGS...]", file=sys.stderr)
        return 2
    skips = Skips(allowed((HERE / "ci-skips.txt").read_text(encoding="utf-8")))
    env, temp = dict(os.environ), os.environ.get("RUNNER_TEMP")
    env.pop(VAR, None)
    if temp:
        env[VAR] = str(kept := Path(temp, "suite-logs-as-written"))
    try:
        code = run(argv, skips, env)
        found = skips.end()
        for text in found:
            said = text.replace("%", "%25")
            print(f"::error title=A check skipped itself::{said} (make it run here, or give fleet/tests/ci-skips.txt its text and why)", flush=True)
        code = code or (1 if found else 0)
        if temp and code and kept.is_dir():
            try:
                print(f"{publish(kept, Path(temp, 'suite-logs'))} log(s) of this step kept for the upload", flush=True)
            except Exception as e:  # the step's own result stands
                print(f"::warning title=The step's logs are not kept::{type(e).__name__}", flush=True)
    finally:
        if temp:
            shutil.rmtree(kept, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
