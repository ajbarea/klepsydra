#!/usr/bin/env python3
"""fleet trace: one timeline from every log the fleet, its hooks and its helpers write.

Reads (never writes) the fleet log and its rotations, the CI watcher's log and alerts, the
day logs the wall reads, headless jobs, delegates, phylax denials, the hook log, am-auth,
keryx, the done and finished records, ORCHESTRATOR.md, and Claude Code transcripts for the sessions
in view. Each source becomes events with one shape; a subject (a session, an agent or job
name, a PR, a run id) pulls in the events about it and the units it started, never a
launched worker's or a caller's whole life.

  fleet trace [SUBJECT FILTERS] [--since T] [--until T] [--json]
  fleet trace --failures [--hours N]   what went wrong, one incident per cause, repeats folded
  fleet trace --sources                every source, its path, and how much it holds

Run: python3 -I fleet/trace.py --help
"""

from __future__ import annotations

import argparse
import bisect
import datetime as dt
import functools
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from collections.abc import Iterable, Iterator
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # -I leaves it out
from orch_file import state_files  # noqa: E402

HOME = Path.home()


def env_path(name: str, default: Path | str) -> Path:
    return Path(os.environ.get(name) or default)


STATE = env_path("FLEET_STATE", HOME / ".local/state/fleet-orchestrator")
# As in lib.sh: the tests set FLEET_WINDOWS_HOME, the fleet never does (#1118).
WINDOWS_HOME = env_path("FLEET_WINDOWS_HOME", "/mnt/c/Users/ajbar")
KDIR = env_path("KLEPSYDRA_DIR", WINDOWS_HOME / "AppData/Local/dev.ajsoftworks.klepsydra")
PHYLAX = env_path("PHYLAX_STATE_DIR", HOME / ".local/state/phylax")
KERYX_LOG = env_path("KERYX_LOG", HOME / ".local/state/keryx/log/daemon.log")
AM_AUTH_LOG = env_path("AM_AUTH_LOG", HOME / ".local/state/am-auth/log/am-auth.jsonl")
# The prefs hooks write under $XDG_STATE_HOME when it is absolute (the XDG spec), as here.
XDG_STATE = Path(os.environ.get("XDG_STATE_HOME", ""))
HOOK_LOG = env_path(
    "CLAUDE_PREFS_HOOK_LOG",
    (XDG_STATE if XDG_STATE.is_absolute() else HOME / ".local/state")
    / "claude-prefs/log/hooks.jsonl",
)
CLAUDE_DIRS = [
    Path(p)
    for p in (
        os.environ.get("FLEET_CLAUDE_DIRS") or f"{HOME}/.claude:{HOME}/.claude-rit"
    ).split(":")
    if p
]
GH_OWNER = os.environ.get("FLEET_GH_OWNER", "ajbarea")

LEVELS = {
    "TRACE": 0,
    "DEBUG": 1,
    "NOTE": 2,
    "INFO": 3,
    "WARN": 4,
    "WARNING": 4,
    "ERROR": 5,
    "CRITICAL": 6,
}
DELEGATE_ID = re.compile(r"\d{4}-\d{6}-[0-9a-f]{4}")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# Keys that hold a secret are never shown, whatever the source wrote (the logging standard).
# A key is read lowercased with its separators dropped, so passWord, user.pass_word, PGPASSWORD
# and XAPI_KEY all read alike, and is secret when it ends in a credential word (or its plural).
# "tokens" is a count unless a credential word names it (access_tokens), and "jwt" and "pat"
# count only as the key's own last word (compat is no token).
SECRET_ENDS = (
    "password",
    "passwd",
    "passphrase",
    "pwd",
    "secret",
    "credential",
    "authorization",
    "cookie",
    "bearer",
    "apikey",
    "accesskey",
    "privatekey",
    "secretkey",
    "signingkey",
    "sessionkey",
    "sshkey",
    "token",
    "pem",
)
SECRET_LAST = {"jwt", "pat"}
TOKEN_KINDS = {
    "access",
    "refresh",
    "id",
    "gh",
    "github",
    "auth",
    "api",
    "bearer",
    "oauth",
    "session",
}


@functools.lru_cache(
    maxsize=4096
)  # a week of logs asks about a few hundred keys 90k times
def secret_key(key: str) -> bool:
    norm = re.sub(r"[^a-z0-9]", "", key.lower())
    if not norm:
        return False
    words = re.findall(
        r"[a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key).lower()
    )
    if norm.endswith("tokens"):  # a count, unless a credential word names it
        return len(words) > 1 and words[-1] == "tokens" and words[-2] in TOKEN_KINDS
    if norm.endswith(SECRET_ENDS) or (
        norm.endswith("s") and norm[:-1].endswith(SECRET_ENDS)
    ):
        return True
    return words[-1] in SECRET_LAST


# Secrets by their shape, wherever a source put them (a message, a cause, a nested value):
# the token shapes fleet/delegate.sh refuses to send, credentials after Bearer or Basic, a
# URL's user:password; KEY=value pairs are judged by SECRET_KV below.
SECRET_VALUE = re.compile(
    r"AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}"
    r"|glpat-[A-Za-z0-9_-]{20,}|xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}"
    r"|hf_[A-Za-z0-9]{30,}|npm_[A-Za-z0-9]{30,}|GOCSPX-[A-Za-z0-9_-]{20,}"
    r"|ya29\.[A-Za-z0-9_-]{20,}"
    r"|(?<![\w-])sk-[A-Za-z0-9_-]{0,12}[0-9][A-Za-z0-9_-]{12,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----"
    r"|(?i:\b(?:bearer|basic)\s+)[A-Za-z0-9._~+/=-]{16,}+"
    r"|(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"
)

# A JWT (eyJ<header>.eyJ<payload>.<signature>), found by splitting each run of its alphabet
# on its dots once: no segment length cap (an x5c header runs to kilobytes) and no backtracking.
_JWT_RUN = re.compile(r"[A-Za-z0-9_.-]+")


def jwt_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for m in _JWT_RUN.finditer(text):
        run = m.group(0)
        if ".eyJ" not in run:
            continue
        segs = run.split(".")
        offs, o = [], m.start()
        for seg in segs:
            offs.append(o)
            o += len(seg) + 1
        i = 0
        while i + 2 < len(segs):
            a, b = segs[i], segs[i + 1]
            k = a.find("eyJ")
            if k >= 0 and len(a) - k - 3 >= 10 and b.startswith("eyJ") and len(b) >= 13:
                spans.append((offs[i] + k, offs[i + 2] + len(segs[i + 2])))
                i += 3
            else:
                i += 1
    return spans


# A KEY=value or KEY: value anywhere in free text, judged by the same secret_key() as a
# field's key, so a message and a field can never disagree. One pass finds every separator;
# the key is read backwards from it (at most 128 characters), so a key glued to a digit, a
# key inside another secret's value, or one after a literal \n is still found; each secret's
# value is a span of its own and the spans are merged. Every position a value can end at is
# found once up front, so a line of any length is read in linear time.
SECRET_SEP = re.compile(r"=>|:=|\?=|\+=|%3[DdAa]|[=:]")
SECRET_FLAG = re.compile(
    r"(?:(?<![\w-])--?|(?<=\w)--)([A-Za-z_][\w-]{0,63})[ \t]+(?=[^\s-])"
)
AUTH_SCHEMES = {"bearer", "basic", "token", "digest", "negotiate"}
YAML_BLOCK = re.compile(r"[|>][0-9+-]{0,3}")  # |, >-, |2, >+1
_KEY_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.%-[]'\""
)
_NEXT_KEY = re.compile(r"\s*(?:=>|[=:])")


def _after(marks: list[int], i: int) -> int | None:
    k = bisect.bisect_left(marks, i)
    return marks[k] if k < len(marks) else None


class _Marks:
    """Where values can end, found once per text: line ends, whitespace, each quote."""

    def __init__(self, text: str):
        self.n = len(text)
        self.eol = [i for i, c in enumerate(text) if c == "\n"]
        self.ws = [m.start() for m in re.finditer(r"\s", text)]
        self.q = {c: [i for i, x in enumerate(text) if x == c] for c in "\"'"}

    def line_end(self, i: int) -> int:
        e = _after(self.eol, i)
        return self.n if e is None else e

    def word_end(self, i: int) -> int:
        e = _after(self.ws, i)
        return self.n if e is None else e


def _key_before(text: str, sep: int, floor: int = 0) -> str:
    """The key before the separator at SEP, read no further back than FLOOR (the previous
    separator's end), so every character is walked over once per text."""
    j = sep
    while j > floor and (text[j - 1].isspace() or text[j - 1] in "\"'\\"):
        j -= 1
    k = j
    while k > floor and j - k < 128 and text[k - 1] in _KEY_CHARS:
        k -= 1
    key = text[k:j]
    if k >= 1 and text[k - 1] == "\\" and key[:1] in ("n", "t", "r"):
        key = key[1:]  # a literal \n before the key, as a repr writes it
    key = key.strip(".-'\"[]")
    return key if any(c.isalpha() for c in key) else ""


def _secret_key_any(key: str) -> bool:
    """secret_key on the key as written and percent-decoded (%5Fpassword; x%bearer stays)."""
    return secret_key(key) or ("%" in key and secret_key(urllib.parse.unquote(key)))


def _indent(text: str, i: int) -> int:
    j = i
    while j < len(text) and text[j] in " \t":
        j += 1
    return j - i


def _value_span(
    text: str, vs: int, marks: _Marks, sep: int, covered: int = 0
) -> tuple[int, int] | None:
    """The span of a secret's value starting at VS (after its separator at SEP), or None."""
    n = marks.n
    while (
        vs < n and text[vs].isspace()
    ):  # an empty value takes the next line's word: safe side
        vs += 1
    escaped = vs < n and text[vs] == "\\" and text[vs + 1 : vs + 2] in ('"', "'")
    if escaped:  # double-encoded JSON: its closing quote is escaped too
        vs += 1
    if vs >= n:
        return None
    eol = marks.line_end(vs)
    if text[vs] in "\"'":
        q, start = text[vs], vs + 1
        k = bisect.bisect_left(marks.q[q], start)
        while k < len(marks.q[q]) and (text[marks.q[q][k] - 1] == "\\") != escaped:
            k += 1  # a quote escaped unlike the opening one is part of the value
        end = marks.q[q][k] if k < len(marks.q[q]) else None
        # never closed, or "closed" by the next key's or the next value's quote: to the line's end
        if (
            end is None
            or end > eol
            or _NEXT_KEY.match(text, end + 1)
            or text[end - 1] in "=:"
        ):
            return (start, eol)
        nxt = text[end + 1 : end + 2]
        if nxt and not nxt.isspace() and nxt not in ",;}])\\":
            return (start, marks.word_end(end + 1))  # ab"cd: the quote sits inside it
        if end > start and text[end - 1] == "\\":
            end -= 1
        return (start, end) if end > start else None
    word_end = marks.word_end(vs)
    # only a short word can be a scheme, a YAML indicator or a tag: never copy a long tail
    word = text[vs:word_end] if word_end - vs <= 16 else text[vs : vs + 3]
    if (
        word.lower() in AUTH_SCHEMES
    ):  # Authorization: Bearer <redacted>: the rest of the line
        rest = word_end
        while rest < eol and text[rest] in " \t":
            rest += 1
        return (
            (rest, eol) if rest < eol else (vs, word_end)
        )  # a scheme word alone: hide it
    # a YAML block header: |, >-, |2, or a tag or anchor before one (!!binary |, &a >)
    head = text[
        vs : min(eol, vs + 64)
    ].split()  # a header is short: never copy a long tail
    if head and (
        YAML_BLOCK.fullmatch(head[0])
        or (
            head[0].startswith(("!", "&"))
            and len(head) > 1
            and YAML_BLOCK.fullmatch(head[-1])
        )
    ):
        if sep < covered:
            return (
                None  # a block inside a block already hidden: its lines are hidden too
            )
        k = bisect.bisect_left(marks.eol, sep)
        key_indent = _indent(text, marks.eol[k - 1] + 1 if k else 0)
        end = eol
        while end < n:
            nxt = end + 1
            line_end = marks.line_end(nxt)
            if text[nxt:line_end].strip() and _indent(text, nxt) <= key_indent:
                break
            end = line_end
        return (vs, end)
    if word.startswith(("!!", "&")):  # a YAML tag or anchor: the rest of the line
        return (vs, eol)
    return (vs, word_end)


def pair_spans(text: str) -> list[tuple[int, int]]:
    marks: _Marks | None = None
    spans: list[tuple[int, int]] = []
    floor = covered = 0
    for m in SECRET_SEP.finditer(text):
        key = _key_before(text, m.start(), floor)
        floor = m.end()
        if not key or not _secret_key_any(key):
            continue
        if key == "PWD" and text[m.end() : m.end() + 1] in ("/", "~"):
            continue  # the shell's working folder, not MYSQL_PWD
        marks = marks or _Marks(text)
        if span := _value_span(text, m.end(), marks, m.start(), covered):
            spans.append(span)
            covered = max(covered, span[1])
    for m in SECRET_FLAG.finditer(text):  # --password value, "quoted" too
        if secret_key(m.group(1)):
            marks = marks or _Marks(text)
            if span := _value_span(text, m.end(), marks, m.start(), covered):
                spans.append(span)
                covered = max(covered, span[1])
    return spans


def apply_spans(text: str, spans: list[tuple[int, int]]) -> str:
    """TEXT with each span, merged where they touch, replaced by <redacted>."""
    if not spans:
        return text
    merged: list[list[int]] = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:  # overlapping or touching: one span
            merged[-1][1] = max(merged[-1][1], b)
        elif b > a:
            merged.append([a, b])
    out, pos = [], 0
    for a, b in merged:
        out += [text[pos:a], "<redacted>"]
        pos = b
    return "".join(out) + text[pos:]


def scrub(v: object, depth: int = 0) -> object:
    """V with every secret hidden: a value under a credential key, and any string holding a
    secret's shape, through nested dicts and lists."""
    if isinstance(v, str):
        # every pass reads the text as written; their spans are merged and hidden once, so
        # no pass can hide what another needs to see (a key, a JWT's run, a scheme word)
        spans = [(m.start(), m.end()) for m in SECRET_VALUE.finditer(v)]
        if ".eyJ" in v:
            spans += jwt_spans(v)
        if "=" in v or ":" in v or "-" in v or "%3" in v:
            spans += pair_spans(v)
        return apply_spans(v, spans)
    if isinstance(v, (bytes, bytearray, memoryview)):
        try:
            return scrub(bytes(v).decode("utf-8", "replace"), depth)
        except (
            Exception
        ):  # a released memoryview, a broken __bytes__: nothing safe to show
            return "<unreadable>"
    if depth > 8:
        return "<nested>"
    if isinstance(v, dict):
        out: dict = {}
        dup: dict = {}
        for k, x in v.items():
            nk = scrub(k) if isinstance(k, str) else k
            if nk in out:  # two keys scrubbed alike stay two entries, numbered
                n = dup.get(nk, 1)
                while f"{nk}~{n}" in out:
                    n += 1
                dup[nk] = n + 1
                nk = f"{nk}~{n}"
            out[nk] = "<redacted>" if secret_key(str(k)) else scrub(x, depth + 1)
        return out
    if isinstance(v, (list, tuple, set, frozenset)):
        return [scrub(x, depth + 1) for x in v]
    return v


# Speech runs at about 15 characters a second; a stop sooner than a clip's length cut it.
KERYX_CHARS_PER_SEC = 15.0
# A transcript entry this close before a keryx stop is what stopped it.
CAUSE_WINDOW = 2.0


# --- the event ---


# research(2026-12): one record shape joined by trace id and session, after the OTel logs
# data model (TraceId/SpanId on every record, https://opentelemetry.io/docs/specs/otel/logs/data-model/)
# and the GenAI conventions, where a session id plays gen_ai.conversation.id and a tool call
# is an execute_tool span (https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-spans/,
# status Development). Files are read in place: no collector or daemon for one machine.
def event(
    t: float, src: str, name: str, msg: str = "", level: str = "INFO", **ids
) -> dict:
    """One event. ids: sid, trace, unit, agent, pane, repo, pr, branch, run, reason, approx,
    attrs (a dict of anything else worth showing)."""
    e = {"t": t, "src": src, "event": name, "level": level.upper(), "msg": scrub(msg)}
    for k, v in ids.items():  # every source passes here: one place hides secrets
        if v not in (None, "", {}):
            e[k] = scrub(v)
    if e["level"] == "WARNING":
        e["level"] = "WARN"
    return e


def parse_ts(s: object) -> float | None:
    """Epoch seconds from an ISO timestamp (Z, an offset, or none: local time), or a number."""
    if isinstance(s, (int, float)):
        return float(s)
    if not isinstance(s, str) or not s:
        return None
    s = s.strip()
    if re.fullmatch(r"\d{9,11}(\.\d+)?", s):
        return float(s)
    s = s.replace("Z", "+00:00")
    s = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", s)
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.astimezone()
    return d.timestamp()


def read_jsonl(path: Path) -> Iterator[dict]:
    try:
        with path.open("rb") as f:
            for raw in f:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    yield d
    except OSError:
        return


def rotations(path: Path) -> list[Path]:
    """A log and its renamed copies (name.1, name_<stamp>.log, name.log.2), oldest last."""
    if not path.parent.is_dir():
        return []
    stem = path.name.removesuffix(".log").removesuffix(".jsonl")
    out = [
        p
        for p in path.parent.iterdir()
        if p.name == path.name
        or p.name.startswith(stem + "_")
        or p.name.startswith(path.name + ".")
    ]
    return sorted(out)


def clip(s: object, n: int = 240) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def slug(*parts: str, limit: int = 60) -> str:
    """An event name from free text, cut at a word, never inside one."""
    s = ".".join(re.sub(r"[^a-z0-9]+", "_", p.lower()).strip("_") for p in parts if p)
    if len(s) <= limit:
        return s
    cut = s[: limit + 1]
    return (
        cut[: max(cut.rfind("_"), cut.rfind("."))]
        if re.search(r"[_.]", cut)
        else s[:limit]
    )


def is_sid(v: object) -> bool:
    return isinstance(v, str) and bool(UUID.fullmatch(v))


# --- sources ---

# The fleet log's own keys, and the event-specific keys that name an id.
CORE = {
    "ts",
    "level",
    "target",
    "message",
    "msg",
    "event",
    "service",
    "version",
    "run_id",
    "ci_run",
    "trace_id",
    "span_id",
    "parent_span_id",
    "logger",
    "caller_session",
}
SID_KEYS = ("session_id", "session", "sid")
NAME_KEYS = ("name", "agent", "job")
REASON_KEYS = ("reason", "error", "said", "why", "test")


def from_structured(d: dict, src_default: str, gh_run: bool = False) -> dict | None:
    """An event from a line in the fleet log's shape (ts, level, target, message, fields)."""
    t = parse_ts(d.get("ts"))
    if t is None:
        return None
    src = str(d.get("target") or d.get("logger") or src_default)
    msg = str(d.get("message") or d.get("msg") or "")
    name = d.get("event") or slug(src.split("::")[-1], msg, limit=48)
    sid = next((d[k] for k in SID_KEYS if is_sid(d.get(k))), None)
    agent = next((str(d[k]) for k in NAME_KEYS if d.get(k)), None)
    reason = next((clip(d[k]) for k in REASON_KEYS if d.get(k)), None)
    if not reason and (kind := d.get("exception.type")):  # the shared logger's keys
        reason = clip(f"{kind}: {d.get('exception.message') or ''}".rstrip(": "))
    attrs = {
        k: v
        for k, v in d.items()
        if k not in CORE
        and k not in SID_KEYS
        and k not in NAME_KEYS
        and k not in ("pane", "repo", "pr", "branch")
    }
    trace = d.get("trace_id")
    # The CI watch's lines name GitHub's run in ci_run. Before #654 they had no service and
    # named it in run_id, which is now the id of the process that wrote the line.
    old_ci = gh_run and "service" not in d
    run = d.get("run_id") if old_ci else d.get("ci_run")
    return event(
        t,
        src,
        str(name),
        msg,
        str(d.get("level") or "INFO"),
        sid=sid,
        agent=agent,
        trace=trace,
        legacy_run=None if old_ci else d.get("run_id"),
        pane=d.get("pane"),
        repo=d.get("repo"),
        pr=_int(d.get("pr")),
        branch=d.get("branch"),
        run=_int(run),
        reason=reason,
        attrs=attrs,
        span=d.get("span_id"),
        parent=d.get("parent_span_id"),
        caller=d.get("caller_session") if is_sid(d.get("caller_session")) else None,
        link_trace=d.get("worker_trace"),
    )


def _int(v: object) -> int | None:
    try:
        return int(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def src_fleet_log() -> Iterator[dict]:
    for p in rotations(STATE / "log" / "fleet.log"):
        for d in read_jsonl(p):
            e = from_structured(d, "fleet")
            if e:
                # a delegate's lines name their lane: they join its unit
                if d.get("target") == "fleet::delegate" and DELEGATE_ID.fullmatch(
                    str(d.get("id") or "")
                ):
                    e.setdefault("unit", f"delegate:{d['id']}")
                yield e


def src_ci_log() -> Iterator[dict]:
    for p in rotations(STATE / "log" / "ci.log"):
        for d in read_jsonl(p):
            e = from_structured(d, "fleet::ci", gh_run=True)
            if e:
                if e.get("run"):
                    e["unit"] = f"ci:{e['run']}"
                yield e


def src_alerts() -> Iterator[dict]:
    for p in rotations(STATE / "ci" / "alerts.jsonl"):
        for d in read_jsonl(p):
            t = parse_ts(d.get("at"))
            if t is None:
                continue
            kind = str(d.get("kind") or "alert")
            level = "INFO" if kind == "withdrawn" else "WARN"
            run = _int(d.get("run_id"))
            yield event(
                t,
                "fleet::ci",
                f"ci.alert.{kind}",
                clip(d.get("text") or kind, 200),
                level,
                repo=d.get("repo"),
                branch=d.get("branch"),
                pr=_int(d.get("pr")),
                run=run,
                unit=f"ci:{run}" if run else None,
                reason=clip(d.get("text") or "", 200),
            )


# The first moment main() asks for, or None: 90 days of day logs are slow to read whole.
DAY_LOGS_SINCE: float | None = None
# Days before it still read: a line there may name the session of a PR or a commit.
DAY_LOGS_BEFORE = 2


def day_log_in_view(name: str) -> bool:
    """Whether a day log, by the UTC date in its name, may hold what is asked for."""
    m = re.search(r"\d{4}-\d{2}-\d{2}", name)
    if DAY_LOGS_SINCE is None or not m:
        return True
    first = dt.datetime.fromtimestamp(DAY_LOGS_SINCE, dt.UTC).date()
    return m[0] >= (first - dt.timedelta(days=DAY_LOGS_BEFORE)).isoformat()


def src_day_logs() -> Iterator[dict]:
    hist = KDIR / "history"
    if not hist.is_dir():
        return
    for p in sorted(hist.glob("*.jsonl")):
        if not day_log_in_view(p.name):
            continue
        writer = p.name.split("-")[0] if not p.name[0].isdigit() else "heavy"
        for d in read_jsonl(p):
            t = parse_ts(d.get("t"))
            if t is None:
                continue
            k, e = d.get("k"), d.get("e")
            sid = d.get("sid") if is_sid(d.get("sid")) else None
            if k == "state":
                s = d.get("s")
                yield event(
                    t,
                    "klepsydra::hook",
                    "session.state",
                    f"state {s}",
                    "WARN" if s == "error" else "INFO",
                    sid=sid,
                    reason=d.get("why"),
                    attrs={"state": s},
                )
            elif k == "lock":
                rc = _int(d.get("rc"))
                # A suite that fails is a worker's ordinary day; one the pool stopped is not.
                killed = e == "ran" and rc in (124, 137, 143)
                yield event(
                    t,
                    "fleet::heavy",
                    f"heavy.{e}",
                    clip(d.get("target") or "", 160),
                    "WARN" if killed else "DEBUG" if rc in (None, 0) else "INFO",
                    sid=sid,
                    reason=f"exit {rc}: stopped by the pool's timeout or a kill"
                    if killed
                    else f"exit {rc}"
                    if rc not in (None, 0)
                    else None,
                    attrs={
                        x: d[x]
                        for x in ("rc", "slot", "peak_mib", "waited_for")
                        if x in d
                    },
                )
            elif k == "ship":
                what = f"#{d['pr']}" if d.get("pr") else str(d.get("sha") or "")[:7]
                yield event(
                    t,
                    f"klepsydra::{writer}",
                    f"ship.{e}",
                    f"{e} {d.get('repo', '')} {what}".strip(),
                    "WARN" if str(e).startswith("ci_red") else "INFO",
                    sid=sid,
                    repo=d.get("repo"),
                    branch=d.get("branch"),
                    pr=_int(d.get("pr")),
                    attrs={"sha": d["sha"]} if d.get("sha") else None,
                )
            elif k == "tool":
                yield event(
                    t,
                    "klepsydra::hook",
                    "tool.long",
                    clip(d.get("tool") or d.get("name") or "tool call", 80),
                    "DEBUG",
                    sid=sid,
                    attrs={
                        x: v for x, v in d.items() if x not in ("v", "t", "k", "sid")
                    },
                )
            else:
                yield event(
                    t,
                    f"klepsydra::{writer}",
                    slug(str(k), str(e or "")),
                    "",
                    "DEBUG",
                    sid=sid,
                    attrs={
                        x: v for x, v in d.items() if x not in ("v", "t", "k", "sid")
                    },
                )


def src_headless() -> Iterator[dict]:
    root = STATE / "headless"
    seen: set[tuple[str, str]] = set()
    jobs = [
        json.loads(p.read_text()) for p in root.glob("*/job.json") if _readable_json(p)
    ]
    jobs += list(read_jsonl(root / "ledger.jsonl"))
    for j in jobs:
        key = (str(j.get("name")), str(j.get("started_at")))
        if key in seen:
            continue
        seen.add(key)
        name = str(j.get("name") or "?")
        unit = f"headless:{name}"
        ids = {
            "unit": unit,
            "agent": name,
            "trace": j.get("trace_id"),
            # A job's own trace joins its session's view; the trace that started it is
            # shown (attrs) but never followed: it is the caller's whole life.
            "link_trace": j.get("trace_id"),
            "sid": j.get("session_id") if is_sid(j.get("session_id")) else None,
            "caller": j.get("caller_session")
            if is_sid(j.get("caller_session"))
            else None,
            "repo": Path(str(j.get("repo") or "")).name or None,
            "branch": j.get("branch"),
        }
        t0 = parse_ts(j.get("started_at"))
        if t0:
            yield event(
                t0,
                "fleet::headless",
                "headless.started",
                f"job {name} on {j.get('model')}",
                attrs={
                    "budget_usd": j.get("budget_usd"),
                    "parent_trace": j.get("parent_trace"),
                },
                **ids,
            )
        t1 = parse_ts(j.get("ended_at"))
        if t1:
            result = str(j.get("result") or j.get("state") or "?")
            ok = result == "success"
            yield event(
                t1,
                "fleet::headless",
                f"headless.{result}",
                f"job {name} ended {result} after {j.get('resumes', 0)} resumes, ${j.get('total_cost_usd', 0):.2f}"
                if isinstance(j.get("total_cost_usd"), (int, float))
                else f"job {name} ended {result}",
                "INFO" if ok else "ERROR",
                reason=None if ok else _headless_said(root / name),
                attrs={"exit": j.get("exit"), "resumes": j.get("resumes")},
                **ids,
            )


def _readable_json(p: Path) -> bool:
    try:
        json.loads(p.read_text())
        return True
    except (OSError, ValueError):
        return False


def _headless_said(d: Path) -> str | None:
    """The job's last words: the runner's last `said=` text, else the stream's last result."""
    try:
        lines = (d / "runner.log").read_text(errors="replace").splitlines()
    except OSError:
        lines = []
    for line in reversed(lines):
        m = re.search(r"said=(.*)$", line)
        if m and m.group(1).strip():
            return "said: " + clip(m.group(1), 200)
    for d2 in reversed(list(read_jsonl(d / "stream.jsonl"))[-50:]):
        if d2.get("type") == "result":
            return "result: " + clip(d2.get("result") or d2.get("subtype") or "", 200)
    return "ended without a FINAL REPORT" if lines else None


def src_delegates() -> Iterator[dict]:
    root = STATE / "delegate"
    if not root.is_dir():
        return
    for d in sorted(root.iterdir()):
        m = re.fullmatch(r"(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)-[0-9a-f]+", d.name)
        meta_p = d / "meta.json"
        if not m or not meta_p.is_file():
            continue
        try:
            meta = json.loads(meta_p.read_text())
            mtime = meta_p.stat().st_mtime
        except (OSError, ValueError):
            continue
        year = dt.datetime.fromtimestamp(mtime).year
        mo, day, hh, mi, ss = (int(x) for x in m.groups())
        try:
            start = dt.datetime(year, mo, day, hh, mi, ss).astimezone().timestamp()
        except ValueError:
            continue
        if start > mtime + 86400:  # a December id read in January
            start = dt.datetime(year - 1, mo, day, hh, mi, ss).astimezone().timestamp()
        unit = f"delegate:{d.name}"
        ids = {
            "unit": unit,
            # The lane's own trace only since it started one (parent_trace beside it); an
            # older record's trace_id is its caller's, the caller's whole life.
            "trace": meta.get("trace_id") if "parent_trace" in meta else None,
            "repo": Path(str(meta.get("dir") or "")).name or None,
            "caller": meta.get("caller_session")
            if is_sid(meta.get("caller_session"))
            else None,
        }
        engine = f"{meta.get('engine', '?')} ({meta.get('model', '?')})"
        yield event(
            start,
            "fleet::delegate",
            "delegate.started",
            f"{meta.get('kind', '?')} for {engine}",
            "INFO",
            **ids,
        )
        status = str(meta.get("status") or "?")
        end = start + float(_int(meta.get("secs")) or 0)
        blocked = _blocked_line(
            d / "answer.md"
        )  # meta's outcome is newer than 12-02; this reads older ones
        outcome = "blocked" if blocked or meta.get("outcome") == "blocked" else status
        bad = outcome not in ("ok",)
        yield event(
            end,
            "fleet::delegate",
            f"delegate.{outcome}",
            f"{engine} answered {outcome}",
            "WARN" if bad else "INFO",
            reason=blocked
            or (f"status {status}, tried {meta.get('tried', '')}" if bad else None),
            attrs={"tried": meta.get("tried")},
            **ids,
        )


def _blocked_line(p: Path) -> str | None:
    """The answer's first 'Blocked' line: an engine that could not do the task says so there."""
    try:
        with p.open(errors="replace") as f:
            head = [next(f, "") for _ in range(12)]
    except OSError:
        return None
    for line in head:
        if re.match(r"\s*(\*\*)?blocked\b", line, re.I):
            return clip(re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line.strip()), 220)
    return None


def src_phylax() -> Iterator[dict]:
    for p in rotations(PHYLAX / "denied-calls.jsonl"):
        for d in read_jsonl(p):
            t = parse_ts(d.get("epoch") or d.get("ts"))
            if t is None:
                continue
            sid = d.get("session_id") if is_sid(d.get("session_id")) else None
            after = (
                d.get("event") == "next_call"
            )  # what the session did next, no refusal
            yield event(
                t,
                "phylax",
                f"phylax.{d.get('event', 'deny')}",
                "the session's next call after a refusal"
                if after
                else f"{d.get('guard', '?')} refused a call",
                "INFO" if after else "WARN",
                sid=sid,
                trace=d.get("trace_id"),
                reason=clip(d.get("reason") or "", 220),
                attrs={"guard": d.get("guard"), "tool_use_id": d.get("tool_use_id")},
            )


def src_structured(path: Path, src: str) -> Iterator[dict]:
    for p in rotations(path):
        for d in read_jsonl(p):
            e = from_structured(d, src)
            if e:
                yield e


KERYX_MSG = re.compile(
    r"^(?P<verb>say|stop|quit|ping|shortened)\s+(?P<label>\S*)\s+(?P<chars>\d+) chars"
    r"(?:.*?session=(?P<sid>[0-9a-f-]{36}))?"
)


def src_keryx() -> Iterator[dict]:
    for p in rotations(KERYX_LOG):
        for d in read_jsonl(p):
            t = parse_ts(d.get("ts"))
            msg = str(d.get("message") or "")
            if t is None:
                continue
            m = KERYX_MSG.match(msg)
            if m and m.group("verb") in ("say", "stop"):
                yield event(
                    t,
                    "keryx",
                    f"keryx.{m.group('verb')}",
                    f"{m.group('verb')} {m.group('label')} {m.group('chars')} chars",
                    "DEBUG",
                    sid=m.group("sid"),
                    attrs={"chars": int(m.group("chars")), "label": m.group("label")},
                )
            elif str(d.get("level", "")).upper() in (
                "WARN",
                "WARNING",
                "ERROR",
                "CRITICAL",
            ):
                yield event(t, "keryx", "keryx.problem", clip(msg), str(d.get("level")))


def src_done() -> Iterator[dict]:
    try:
        lines = (STATE / "done-reports.tsv").read_text(errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        f = line.split("\t")
        if len(f) >= 5 and (t := parse_ts(f[0])):
            yield event(
                t,
                "fleet::done",
                "fleet.done",
                clip(f[4], 200),
                agent=f[1],
                pane=f[2],
                attrs={"delivery": f[3]},
            )
    try:
        lines = (STATE / "finished.tsv").read_text(errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        f = line.split("\t")
        if len(f) >= 7 and (t := parse_ts(f[6])):
            yield event(
                t,
                "fleet::done",
                "fleet.finished",
                f"{f[1]} finished in {f[0]}",
                agent=f[1],
                pane=f[0],
                sid=f[3] if is_sid(f[3]) else None,
            )


HEPH_LINE = re.compile(r"^\s*-\s+(\d\d)-(\d\d)\s+(\d\d):(\d)(\d|x)\b\s*(.*)")


def src_heph() -> Iterator[dict]:
    """The dated bullets of the orchestrator's state file: hand-written, to ten minutes (`03:1x`), so
    shown as approximate. Of two files, one a save through its old name split off, a line both hold is one."""
    lines: dict[str, int] = {}  # each line and its file's year
    for p in state_files(STATE):
        try:
            year = dt.datetime.fromtimestamp(p.stat().st_mtime).year
            for line in p.read_text(errors="replace").splitlines():
                lines.setdefault(line, year)
        except OSError:
            continue
    for line, year in lines.items():
        m = HEPH_LINE.match(line)
        if not m:
            continue
        mo, day, hh, m10, m1, rest = m.groups()
        minute = int(m10) * 10 + (0 if m1 == "x" else int(m1))
        try:
            t = (
                dt.datetime(year, int(mo), int(day), int(hh), minute)
                .astimezone()
                .timestamp()
            )
        except ValueError:
            continue
        prs = [int(x) for x in re.findall(r"#(\d{2,5})\b", rest)]
        yield event(
            t,
            "heph",
            "heph.note",
            clip(rest, 220),
            "NOTE",
            approx=m1 == "x",
            attrs={"mentions": prs} if prs else None,
        )


SOURCES = {
    "fleet": src_fleet_log,
    "ci": src_ci_log,
    "shots": lambda: src_structured(STATE / "log" / "shots.log", "fleet::shots"),
    "whatsnew": lambda: src_structured(
        STATE / "log" / "whatsnew.log", "fleet::whatsnew"
    ),
    "alerts": src_alerts,
    "daylog": src_day_logs,
    "headless": src_headless,
    "delegate": src_delegates,
    "phylax": src_phylax,
    "hooks": lambda: src_structured(HOOK_LOG, "claude-prefs::hook"),
    "am-auth": lambda: src_structured(AM_AUTH_LOG, "am-auth"),
    "keryx": src_keryx,
    "done": src_done,
    "heph": src_heph,
}
SOURCE_PATHS = {
    "fleet": STATE / "log" / "fleet.log",
    "ci": STATE / "log" / "ci.log",
    "shots": STATE / "log" / "shots.log",
    "whatsnew": STATE / "log" / "whatsnew.log",
    "alerts": STATE / "ci" / "alerts.jsonl",
    "daylog": KDIR / "history",
    "headless": STATE / "headless",
    "delegate": STATE / "delegate",
    "phylax": PHYLAX / "denied-calls.jsonl",
    "hooks": HOOK_LOG,
    "am-auth": AM_AUTH_LOG,
    "keryx": KERYX_LOG,
    "done": STATE / "done-reports.tsv",
    "heph": state_files(STATE)[0],
}


# --- transcripts ---

HOOK_REFUSAL = re.compile(
    r"^(PreToolUse|PostToolUse|UserPromptSubmit|Stop)(:\S+)? hook (blocking )?error",
    re.M,
)
# Cheap byte tests before a line is parsed; the parse decides.
FAILURE_MARKS = (
    b'"isApiErrorMessage"',
    b"hook error",
    b"hook blocking error",
    b'"hookErrors"',
)
TURN_MARKS = (
    b'"turnOrigin"',
    b"scheduled_task_fire",
    b'"absorbed_mid_turn"',
    b'"turn_duration"',
)


def transcript_files(sids: Iterable[str] | None, since: float | None) -> list[Path]:
    out = []
    for root in CLAUDE_DIRS:
        proj = root / "projects"
        if not proj.is_dir():
            continue
        if sids is not None:
            for sid in sids:
                out.extend(proj.glob(f"*/{sid}*.jsonl"))
        else:
            for p in proj.glob("*/*.jsonl"):
                try:
                    if since is None or p.stat().st_mtime >= since:
                        out.append(p)
                except OSError:
                    pass
    seen, uniq = set(), []
    for p in out:  # ~/.claude-rit may share folders with ~/.claude
        try:
            key = p.resolve()
        except OSError:
            continue
        if key not in seen:
            seen.add(key)
            uniq.append(p)
    return uniq


def src_transcript(
    path: Path, since: float | None, until: float | None, turns: bool
) -> Iterator[dict]:
    """What a session's transcript shows that no log does: API errors (a usage limit ends a
    turn), hook refusals and hook errors, and, with turns, what started each turn."""
    sid = path.stem
    marks = FAILURE_MARKS + (TURN_MARKS if turns else ())
    try:
        f = path.open("rb")
    except OSError:
        return
    with f:
        for raw in f:
            if not any(m in raw for m in marks):
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            t = parse_ts(d.get("timestamp"))
            if t is None or (since and t < since) or (until and t > until):
                continue
            yield from _transcript_event(d, t, sid, turns)


def _text_of(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            _text_of(
                c.get("content")
                if isinstance(c, dict) and "content" in c
                else c.get("text", "")
                if isinstance(c, dict)
                else c
            )
            for c in content
        )
    return ""


def _transcript_event(d: dict, t: float, sid: str, turns: bool) -> Iterator[dict]:
    kind, sub = d.get("type"), d.get("subtype")
    if d.get("isApiErrorMessage"):
        text = _text_of((d.get("message") or {}).get("content"))
        yield event(
            t,
            "claude",
            "session.api_error",
            f"turn ended by an API error: {d.get('error', '?')}",
            "ERROR",
            sid=sid,
            reason=clip(text or d.get("error") or "", 200),
            attrs={"error": d.get("error"), "status": d.get("apiErrorStatus")},
        )
    elif kind == "system" and sub == "stop_hook_summary" and d.get("hookErrors"):
        yield event(
            t,
            "claude",
            "hook.error",
            "a Stop hook failed",
            "WARN",
            sid=sid,
            reason=clip(json.dumps(d.get("hookErrors"))[:300]),
        )
    elif kind == "user" and isinstance((d.get("message") or {}).get("content"), list):
        for block in d["message"]["content"]:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                text = _text_of(block.get("content"))
                m = HOOK_REFUSAL.search(text)
                if m:
                    first = text[m.start() :].splitlines()
                    yield event(
                        t,
                        "claude",
                        "hook.refused",
                        f"{m.group(1)}{m.group(2) or ''} hook refused a call",
                        "WARN",
                        sid=sid,
                        reason=clip(" ".join(first[:2]), 220),
                        attrs={"tool_use_id": block.get("tool_use_id")},
                    )
    if not turns:
        return
    if kind == "user" and d.get("turnOrigin"):
        yield event(
            t,
            "claude",
            "session.turn_started",
            f"turn started by {d['turnOrigin'].replace('_', ' ')}",
            "DEBUG",
            sid=sid,
            attrs={"origin": d["turnOrigin"]},
        )
    elif kind == "system" and sub == "scheduled_task_fire":
        yield event(
            t,
            "claude",
            "session.scheduled_fire",
            f"scheduled task {d.get('taskId', '')} fired ({d.get('cron', '')})",
            "DEBUG",
            sid=sid,
            attrs={"origin": "scheduled_task"},
        )
    elif kind == "queue-operation" and d.get("reason") == "absorbed_mid_turn":
        yield event(
            t,
            "claude",
            "session.prompt_absorbed",
            "a queued prompt was taken mid-turn",
            "DEBUG",
            sid=sid,
            attrs={"origin": "queued_prompt"},
        )
    elif kind == "system" and sub == "turn_duration":
        yield event(
            t,
            "claude",
            "session.turn_ended",
            f"turn ended after {int(d.get('durationMs') or 0) / 1000:.0f} s",
            "DEBUG",
            sid=sid,
        )


# --- GitHub (only with --gh) ---


class GhUnread(Exception):
    """A gh call that failed; its message is gh's own reason (stderr), already printed."""


def gh(args: list[str], what: str, parse: bool = True) -> object:
    """gh ARGS, its stdout parsed as JSON (or the stripped text). On any failure the reason gh
    gave (a 404, auth, a rate limit, a timeout) is printed as "WHAT not read: ..." and
    GhUnread is raised: no call fails silently."""
    try:
        out = subprocess.run(
            ["gh", *args], capture_output=True, text=True, timeout=60, check=True
        ).stdout
        return json.loads(out) if parse else out.strip()
    except subprocess.CalledProcessError as exc:
        why = (exc.stderr or "").strip() or f"gh exited {exc.returncode}"
    except subprocess.TimeoutExpired as exc:
        why = f"gh timed out after {exc.timeout:.0f} s"
    except (OSError, ValueError) as exc:
        why = str(exc)
    why = str(scrub(why.splitlines()[-1] if why else "?"))[:200]
    print(f"fleet trace: {what} not read: {why}", file=sys.stderr)
    raise GhUnread(why)


def src_github(repo: str, branch: str | None, sha: str | None) -> Iterator[dict]:
    """Every workflow run on a branch or commit, cancelled ones and reruns included: the CI
    watcher logs only the red ones it acts on."""
    args = [
        "run",
        "list",
        "-R",
        f"{GH_OWNER}/{repo}",
        "--limit",
        "60",
        "--json",
        "databaseId,headSha,status,conclusion,createdAt,updatedAt,event,attempt,workflowName,headBranch",
    ]
    if branch:
        args += ["--branch", branch]
    try:
        if sha:  # gh run list matches a full SHA only
            full = gh(
                ["api", f"repos/{GH_OWNER}/{repo}/commits/{sha}", "--jq", ".sha"],
                f"GitHub commit {sha} in {repo}",
                parse=False,
            )
            args += ["--commit", str(full or sha)]
        runs = gh(args, f"GitHub runs for {repo}")
    except GhUnread:
        return
    if not isinstance(runs, list):
        return
    for r in runs:
        if r.get("conclusion") == "skipped":  # a workflow whose condition did not hold
            continue
        run = r.get("databaseId")
        ids = {
            "repo": repo,
            "branch": r.get("headBranch"),
            "run": run,
            "unit": f"ci:{run}",
            "attrs": {
                "sha": str(r.get("headSha", ""))[:7],
                "attempt": r.get("attempt"),
                "workflow": r.get("workflowName"),
            },
        }
        if t := parse_ts(r.get("createdAt")):
            yield event(
                t,
                "github",
                "ci.run.started",
                f"{r.get('workflowName')} run {run} ({r.get('event')})",
                "DEBUG",
                **ids,
            )
        concl = r.get("conclusion") or r.get("status")
        if (t := parse_ts(r.get("updatedAt"))) and r.get("status") == "completed":
            yield event(
                t,
                "github",
                f"ci.run.{concl}",
                f"{r.get('workflowName')} run {run} {concl}",
                "WARN" if concl == "failure" else "INFO",
                **ids,
            )


def src_github_run(repo: str, run: int) -> Iterator[dict]:
    """One run's failed and rerun jobs, attempt by attempt: when each failed job ended, which
    step failed, and when a rerun went green. The watcher sees a run only once it completes."""
    base = ["run", "view", str(run), "-R", f"{GH_OWNER}/{repo}", "--json"]
    try:
        top = gh(
            base + ["attempt,headSha,headBranch,workflowName,createdAt"],
            f"GitHub run {run}",
        )
    except GhUnread:
        return
    if not isinstance(top, dict):
        return
    prev_end = 0.0
    for attempt in range(1, int(top.get("attempt") or 1) + 1):
        try:
            got = gh(
                base + ["jobs", "--attempt", str(attempt)],
                f"GitHub run {run} attempt {attempt}",
            )
        except GhUnread as exc:
            # The run's story stops here: a later attempt read without this one's end time
            # would be told with the wrong start and the red left out.
            yield event(
                prev_end or parse_ts(top.get("createdAt")) or time.time(),
                "github",
                "ci.attempt.unread",
                f"attempt {attempt} and later not read from GitHub",
                "WARN",
                repo=repo,
                branch=top.get("headBranch"),
                run=run,
                unit=f"ci:{run}",
                attrs={"why": str(exc)},
            )
            return
        jobs = got.get("jobs", []) if isinstance(got, dict) else []
        ids = {
            "repo": repo,
            "branch": top.get("headBranch"),
            "run": run,
            "unit": f"ci:{run}",
            "attrs": {"sha": str(top.get("headSha", ""))[:7], "attempt": attempt},
        }
        # A rerun keeps the jobs that passed, with their first attempt's times.
        starts = [
            t for j in jobs if (t := parse_ts(j.get("startedAt"))) and t >= prev_end
        ]
        ends = [t for j in jobs if (t := parse_ts(j.get("completedAt")))]
        if starts:
            actor = None
            if attempt > 1:
                try:
                    actor = gh(
                        [
                            "api",
                            f"repos/{GH_OWNER}/{repo}/actions/runs/{run}/attempts/{attempt}",
                            "--jq",
                            ".triggering_actor.login",
                        ],
                        f"GitHub run {run} attempt {attempt}'s actor",
                        parse=False,
                    )
                except GhUnread:
                    pass
            yield event(
                min(starts),
                "github",
                "ci.attempt.started",
                f"{top.get('workflowName')} attempt {attempt}"
                + (f", rerun by {actor}" if actor else ""),
                "INFO",
                **ids,
            )
        for j in jobs:
            if j.get("conclusion") == "failure" and (
                t := parse_ts(j.get("completedAt"))
            ):
                steps = [
                    x.get("name")
                    for x in j.get("steps", [])
                    if x.get("conclusion") == "failure"
                ]
                yield event(
                    t,
                    "github",
                    "ci.job.failure",
                    f"job '{j.get('name')}' failed (attempt {attempt})",
                    "WARN",
                    reason="failed step: " + ", ".join(steps) if steps else None,
                    **ids,
                )
        if ends:
            prev_end = max(ends)
            bad = any(j.get("conclusion") == "failure" for j in jobs)
            yield event(
                max(ends),
                "github",
                f"ci.attempt.{'failure' if bad else 'success'}",
                f"attempt {attempt} finished {'red' if bad else 'green'}",
                "WARN" if bad else "INFO",
                **ids,
            )


# --- selection ---


def parse_when(s: str, now: float) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd])", s)
    if m:
        return (
            now
            - float(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]
        )
    # Local wall-clock shorthands: HH:MM (today), MM-DD HH:MM (this year), or a date.
    today = dt.datetime.fromtimestamp(now)
    m = re.fullmatch(
        r"(?:(?:(\d{4})-)?(\d{1,2})-(\d{1,2})[ T])?(\d{1,2}):(\d\d)", s.strip()
    )
    if m:
        y, mo, d, hh, mm = m.groups()
        try:
            return dt.datetime(
                int(y or today.year),
                int(mo or today.month),
                int(d or today.day),
                int(hh),
                int(mm),
            ).timestamp()
        except ValueError:
            pass
    t = parse_ts(s)
    if t is None:
        raise ValueError(
            f"not a time: {s!r} (use 12h, 30m, 2d, HH:MM, MM-DD HH:MM or an ISO time)"
        )
    return t


def names_index() -> dict[str, set[str]]:
    """Agent or job name -> its Claude session ids, from panes.tsv, finished.tsv, paused.tsv."""
    idx: dict[str, set[str]] = {}
    for f in ("panes.tsv", "finished.tsv", "paused.tsv"):
        try:
            lines = (STATE / f).read_text(errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            parts = line.split("\t")
            if len(parts) >= 4 and is_sid(parts[3]):
                idx.setdefault(parts[1], set()).add(parts[3])
    try:  # the orchestrator's session, one id per line
        for sid in (STATE / "orchestrator.session").read_text().split():
            if is_sid(sid):
                idx.setdefault(os.environ.get("FLEET_ORCH_NAME", "heph"), set()).add(
                    sid
                )
    except OSError:
        pass
    return idx


class Subject:
    """What the user asked to see, grown one hop through the ids its events carry."""

    def __init__(self, a: argparse.Namespace, idx: dict[str, set[str]]):
        self.sids = {s for s in a.session or []}
        self.asked = list(a.session or [])
        self.agents = set(a.name or [])
        self.prs = set(a.pr or [])
        self.repo = a.repo
        self.ids = set(a.run or [])  # a trace id, legacy run id, GitHub run id, or unit
        self.commits = {c.lower() for c in ([a.commit] if a.commit else [])}
        self.branches: set[str] = set()
        self.shas: set[str] = set()  # the heads a PR's runs tested, so its pushes join
        self.runs: set[int] = set()
        self.traces: set[str] = set()
        self.units: set[str] = set()
        for n in self.agents:
            self.sids |= idx.get(n, set())
        for i in self.ids:
            if ":" in i:
                self.units.add(i)
                continue
            if i.isdigit():  # a GitHub run id; a fleet id may be all digits too
                self.runs.add(int(i))
            if not i.isdigit() or re.fullmatch(r"[0-9a-f]{12}|[0-9a-f]{32}", i):
                self.traces.add(i)

    @property
    def empty(self) -> bool:
        return not (self.sids or self.agents or self.prs or self.ids or self.commits)

    def describe(self) -> str:
        parts = [f"session {s[:8]}" for s in self.asked]
        parts += [f"{n}" for n in sorted(self.agents)]
        parts += [f"{self.repo or ''}#{p}" for p in sorted(self.prs)]
        parts += sorted(self.ids) + [f"commit {c[:7]}" for c in sorted(self.commits)]
        return ", ".join(parts) or "everything"

    def _own_sid(self, e: dict) -> bool:
        v = e.get("sid")
        return bool(v) and any(v.startswith(s) for s in self.sids)

    def _caller_sid(self, e: dict) -> bool:
        v = e.get("caller")
        return bool(v) and any(v.startswith(s) for s in self.sids)

    def how(self, e: dict) -> str | None:
        """How event E belongs to the subject: "own" when it is about the subject (its own
        session, name, unit, PR, commit, run or trace), "caller" when only the session that
        ran it is the subject's (a line the orchestrator's command wrote about a worker), "mention" when
        a note only names it; None when it does not belong."""
        if (
            self._own_sid(e)
            or (e.get("agent") in self.agents)
            or (e.get("unit") in self.units)
            or e.get("unit", "").split(":", 1)[-1] in self.agents
        ):
            return "own"
        if e.get("pr") in self.prs and (
            not self.repo or e.get("repo") in (None, self.repo)
        ):
            return "own"
        sha = str((e.get("attrs") or {}).get("sha") or "").lower()
        if len(sha) >= 7 and any(sha[:7] == c[:7] for c in self.commits | self.shas):
            return "own"
        if (
            e.get("run") in self.runs
            or e.get("legacy_run") in self.traces
            or (self.traces & {e.get("trace"), e.get("link_trace")} - {None})
        ):
            return "own"
        unit = str(e.get("unit") or "")
        if unit and any(i and i in (unit, unit.split(":", 1)[-1]) for i in self.ids):
            return "own"  # the unit itself, with or without its kind: never a prefix
        if self._caller_sid(e):
            return "caller"
        if e.get("src") == "heph":
            if self.prs and set((e.get("attrs") or {}).get("mentions", [])) & self.prs:
                return "mention"
            words = (
                [str(r) for r in self.runs]
                + [c[:7] for c in self.commits]
                + [s[:8] for s in self.sids]
            )
            return "mention" if any(w in e["msg"] for w in words) else None
        return None

    def grow(self, events: list[dict]) -> None:
        """One hop: the branches, runs, traces and sessions the direct events name."""
        for e in events:
            kind = self.how(e)
            if kind == "caller":
                # A line the subject's session ran about another unit: shown, and a delegate
                # or job it started joins the view, but never that line's other ids (a
                # launched worker's session or trace is the worker's own life).
                unit = str(e.get("unit") or "")
                if unit.startswith(("delegate:", "headless:")):
                    self.units.add(unit)
                continue
            if kind != "own":
                continue
            if e.get("branch") and self.prs:
                self.branches.add(e["branch"])
            if e.get("run"):
                self.runs.add(e["run"])
            sha = str((e.get("attrs") or {}).get("sha") or "")
            if self.prs and e.get("src") == "github" and len(sha) >= 7:
                self.shas.add(sha.lower())
            # A unit's trace is the unit (a delegate's or a job's lines), but a worker's
            # trace is its whole life: a PR, run or commit grows by its own ids only, and
            # a session's own lines carry many callers' traces.
            unit = str(e.get("unit") or "")
            if e.get("trace") and unit.startswith(("delegate:", "headless:")):
                self.traces.add(e["trace"])  # a unit's own lines carry its own trace
            if e.get("link_trace") and (
                self._own_sid(e) or e.get("agent") in self.agents
            ):
                self.traces.add(
                    e["link_trace"]
                )  # a worker's launch line names its trace
            # A session joins only from a line its own session wrote about itself, or from a
            # unit's own record; a line with no caller (a timer, the watcher, recover, every
            # older line) says nothing about whose it is, so it adds no session.
            about_itself = bool(e.get("caller")) and e.get("caller") == e.get("sid")
            unit_record = str(e.get("unit") or "").startswith(
                ("headless:", "delegate:")
            )
            if (
                e.get("sid")
                and (self.agents or self.units or self.traces)
                and (about_itself or unit_record)
            ):
                self.sids.add(e["sid"])
        # Every head the PR's branch was tested at, green runs too, so each push joins.
        if self.prs and self.branches:
            for e in events:
                sha = str((e.get("attrs") or {}).get("sha") or "")
                if (
                    e.get("src") == "github"
                    and e.get("branch") in self.branches
                    and len(sha) >= 7
                    and (not self.repo or e.get("repo") in (None, self.repo))
                ):
                    self.shas.add(sha.lower())

    def match(self, e: dict) -> bool:
        if self.how(e):
            return True
        if e.get("branch") in self.branches and (
            not self.repo or e.get("repo") in (None, self.repo)
        ):
            return True
        return False


def collect(names: Iterable[str], counts: dict[str, int]) -> list[dict]:
    out: list[dict] = []
    for n in names:
        got = list(SOURCES[n]())
        counts[n] = len(got)
        out.extend(got)
    return out


def error_kind(e: dict) -> str:
    return str((e.get("attrs") or {}).get("exception.type") or "")


def dedupe(events: list[dict]) -> list[dict]:
    """The same line logged twice (runner.log and the fleet log both carry a headless line)."""
    seen, out = set(), []
    for e in events:
        k = (
            int(e["t"]),
            e["src"],
            e["msg"][:80],
            e.get("agent"),
            e.get("sid"),
            e.get("pane"),
            e.get("repo"),
            error_kind(e),
        )
        if k in seen:
            continue
        seen.add(k)
        out.append(e)
    return out


def keryx_cuts(events: list[dict], read: bool = True) -> list[dict]:
    """A keryx clip stopped before it could have finished, and the transcript entry that
    stopped it (keryx#115: a notification turn's prompt hook stops the voice). READ: whether
    the transcripts were."""
    says: dict[str, dict] = {}
    causes = sorted(
        (
            e
            for e in events
            if e["src"] == "claude"
            and e["event"]
            in (
                "session.turn_started",
                "session.scheduled_fire",
                "session.prompt_absorbed",
            )
        ),
        key=lambda e: e["t"],
    )
    cause_ts = [c["t"] for c in causes]
    out = []
    for e in sorted(events, key=lambda e: e["t"]):
        if e["src"] != "keryx" or not e.get("sid"):
            continue
        if e["event"] == "keryx.say":
            says[e["sid"]] = e
        elif e["event"] == "keryx.stop" and (s := says.pop(e["sid"], None)):
            spoke = e["t"] - s["t"]
            needed = s["attrs"]["chars"] / KERYX_CHARS_PER_SEC
            if spoke >= needed:
                continue
            # the latest same-session turn within the window: walk back from e's time
            i = bisect.bisect_right(cause_ts, e["t"])
            cause = None
            while i and e["t"] - cause_ts[i - 1] <= CAUSE_WINDOW:
                i -= 1
                if causes[i]["sid"] == e["sid"]:
                    cause = causes[i]
                    break
            why = (
                f"a {(cause.get('attrs') or {}).get('origin', cause['event']).replace('_', ' ')} turn "
                f"{e['t'] - cause['t']:.2f} s before"
                if cause
                else "nothing in the transcript within 2 s"
            )
            out.append(
                event(
                    e["t"],
                    "keryx",
                    "keryx.clip_cut",
                    f"clip of {s['attrs']['chars']} chars cut after {spoke:.1f} s of ~{needed:.0f} s",
                    "WARN",
                    sid=e["sid"],
                    reason=f"stopped by {why}"
                    if read
                    else "unknown: the transcripts were not read",
                )
            )
    return out


# --- failures ---


def is_failure(e: dict) -> bool:
    return LEVELS.get(e["level"], 3) >= LEVELS["WARN"]


# The wall's own "ci_red" record of a red names the PR and branch, not the run: it joins the
# run whose lines on that branch came this close before it.
SHIP_RED_WINDOW = 1800.0


def incident_key(e: dict, ship_run: dict[int, str] | None = None) -> tuple:
    if e["event"] == "ci.attempt.unread":
        return ("unread", e.get("unit"))  # the tool's gap, never the run's cause
    if str(e.get("unit", "")).startswith("ci:"):
        return ("ci", e["unit"])  # one red run, whatever wrote about it
    if ship_run and id(e) in ship_run:
        return ("ci", ship_run[id(e)])
    subject = (
        e.get("unit")
        or e.get("sid")
        or e.get("agent")
        or e.get("pane")
        or e.get("repo")
        or ""
    )
    if e.get("unit"):
        return (e["event"], subject)
    # One message from several scripts is one incident, unless two kinds of error are behind it.
    return (e["msg"], subject, error_kind(e))


def ship_runs(failures: list[dict]) -> dict[int, str]:
    """Each ship.ci_red (by id()) -> the ci unit of the latest red run on its repo and
    branch at most SHIP_RED_WINDOW before it (failures sorted by time)."""
    last: dict[tuple, tuple[float, str]] = {}
    out: dict[int, str] = {}
    for e in failures:
        where = (e.get("repo"), e.get("branch"))
        if str(e.get("unit", "")).startswith("ci:") and all(where):
            last[where] = (e["t"], e["unit"])
        elif e["event"] == "ship.ci_red" and where in last:
            t, unit = last[where]
            if 0 <= e["t"] - t <= SHIP_RED_WINDOW:
                out[id(e)] = unit
    return out


def incidents(events: list[dict]) -> list[dict]:
    groups: dict[tuple, dict] = {}
    failures = sorted((e for e in events if is_failure(e)), key=lambda e: e["t"])
    ship_run = ship_runs(failures)
    for e in failures:
        k = incident_key(e, ship_run)
        g = groups.get(k)
        if g is None:
            groups[k] = g = {"first": e, "last": e, "count": 1, "reason": None}
        else:
            g["last"], g["count"] = e, g["count"] + 1
            if LEVELS.get(e["level"], 3) > LEVELS.get(g["first"]["level"], 3):
                g["first"] = {**e, "t": g["first"]["t"]}
        g["reason"] = e.get("reason") or g["reason"]  # the latest cause any member gave
    return sorted(groups.values(), key=lambda g: g["first"]["t"])


def enrich_session_errors(events: list[dict]) -> None:
    """A session's `error` state gets the API error its transcript recorded at that moment."""
    errs = [e for e in events if e["event"] == "session.api_error"]
    for e in events:
        if (
            e["event"] == "session.state"
            and e.get("level") == "WARN"
            and not e.get("reason")
        ):
            near = [
                x
                for x in errs
                if x.get("sid") == e.get("sid") and abs(x["t"] - e["t"]) < 120
            ]
            if near:
                e["reason"] = (
                    f"{near[0]['attrs'].get('error')}: {near[0].get('reason', '')}"
                )


# --- output ---


def fmt_time(t: float, utc: bool, day: bool = False) -> str:
    d = (
        dt.datetime.fromtimestamp(t, dt.timezone.utc)
        if utc
        else dt.datetime.fromtimestamp(t).astimezone()
    )
    return (
        d.strftime("%m-%d %H:%M:%S" if day else "%H:%M:%S")
        + f".{int(t * 1000) % 1000:03d}"
    )


SESSION_NAMES: dict[str, str] = {}


def who(e: dict) -> str:
    if e.get("unit"):
        return e["unit"]
    if e.get("agent"):
        return e["agent"] + (f" {e['pane']}" if e.get("pane") else "")
    if e.get("sid") or e.get("caller"):
        sid = e.get("sid") or e["caller"]
        name = SESSION_NAMES.get(sid)
        label = f"{name} ({sid[:8]})" if name else "session " + sid[:8]
        return label if e.get("sid") else "via " + label
    if e.get("repo"):
        return (
            f"{e['repo']}"
            + (f"#{e['pr']}" if e.get("pr") else "")
            + (f" {e['branch']}" if e.get("branch") and not e.get("pr") else "")
        )
    return e.get("pane") or ""


def line(e: dict, utc: bool, day: bool) -> str:
    approx = "≈" if e.get("approx") else " "
    extra = []
    for k in ("repo", "pr", "branch", "run"):
        if e.get(k) and k not in ("repo",) and str(e.get(k)) not in who(e):
            extra.append(f"{k}={e[k]}")
    tail = f"  [{' '.join(extra)}]" if extra else ""
    reason = (
        f"\n{'':>{14 if not day else 20}}  ↳ {e['reason']}"
        if e.get("reason") and e["reason"] != e["msg"]
        else ""
    )
    return (
        f"{approx}{fmt_time(e['t'], utc, day)}  {e['level']:<5} {e['src']:<18} {e['event']:<24} "
        f"{who(e):<26} {e['msg']}{tail}{reason}"
    )


def header(title: str, since: float | None, until: float | None, utc: bool) -> str:
    zone = "UTC" if utc else (dt.datetime.now().astimezone().tzname() or "local")
    span = ""
    if since or until:
        span = f" · {fmt_time(since, utc, True) if since else 'start'} → {fmt_time(until, utc, True) if until else 'now'}"
    return f"fleet trace: {title}{span} ({zone})"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="fleet trace", description=__doc__.split("\n\n")[0]
    )
    p.add_argument(
        "--session",
        action="append",
        metavar="SID",
        help="a Claude session id (8+ characters)",
    )
    p.add_argument(
        "--name", action="append", metavar="NAME", help="an agent or headless job name"
    )
    p.add_argument(
        "--pr", action="append", type=int, metavar="N", help="a pull request number"
    )
    p.add_argument(
        "--repo", help="the repo the PR or --gh reads (klepsydra, techne, ...)"
    )
    p.add_argument(
        "--run",
        action="append",
        metavar="ID",
        help="a trace id, fleet run id, GitHub run id, or unit (delegate:ID, headless:NAME)",
    )
    p.add_argument(
        "--since",
        metavar="T",
        help="12h, 30m, 2d, HH:MM, MM-DD HH:MM (local) or an ISO time (default: 24h without a subject)",
    )
    p.add_argument("--until", metavar="T")
    p.add_argument(
        "--failures",
        action="store_true",
        help="what went wrong: one incident per cause",
    )
    p.add_argument(
        "--hours", type=float, default=12.0, help="--failures window (default 12)"
    )
    p.add_argument(
        "--source",
        action="append",
        choices=[*sorted(SOURCES), "transcripts"],
        help="read only these sources (transcripts: Claude Code's own record of a session, "
        "which also says why a turn failed or a clip was cut)",
    )
    p.add_argument(
        "--gh",
        action="store_true",
        help="also read the PR's or branch's workflow runs from GitHub",
    )
    p.add_argument("--branch", help="with --gh: the branch to read runs for")
    p.add_argument("--commit", help="with --gh: the commit to read runs for")
    p.add_argument(
        "--all",
        action="store_true",
        help="include DEBUG events (tool calls, lock queueing, turns)",
    )
    p.add_argument("--json", action="store_true", help="one JSON event per line")
    p.add_argument("--utc", action="store_true", help="times in UTC (default: local)")
    p.add_argument(
        "--sources",
        action="store_true",
        help="list each source, its path and how many events or files it holds",
    )
    a = p.parse_args(argv)
    for sid in a.session or []:
        if not re.fullmatch(r"[0-9a-f-]{8,36}", sid):
            p.error(
                f"--session takes 8 or more characters of a session id, got {sid!r}"
            )

    now = dt.datetime.now().timestamp()
    try:  # before any log is read, so a typo fails at once
        since = parse_when(a.since, now) if a.since else None
        until = parse_when(a.until, now) if a.until else None
    except ValueError as e:
        p.error(str(e))
    if a.failures and since is None:
        since = now - a.hours * 3600
    if since is None and not a.sources and Subject(a, {}).empty:
        since = now - 86400
    # No log is older than 1970, and a year before 1 has no date to print.
    since, until = (t if t is None else max(t, 0.0) for t in (since, until))
    global DAY_LOGS_SINCE
    DAY_LOGS_SINCE = None if a.sources else since
    counts: dict[str, int] = {}
    names = a.source or list(SOURCES)
    transcripts = not a.source or "transcripts" in a.source
    events = collect([n for n in names if n in SOURCES], counts)
    # A transcript knows its session alone; the logs say which sessions a name or a run has.
    known = events
    if a.source and transcripts and (a.name or a.run):
        known = collect(SOURCES, {})
    idx = names_index()
    for e in known:  # launch and delivery lines pair a name with its session
        if e.get("agent") and e.get("sid") and not e.get("unit"):
            idx.setdefault(e["agent"], set()).add(e["sid"])
    SESSION_NAMES.update({sid: n for n, sids in idx.items() for sid in sids})
    subj = Subject(a, idx)

    if a.sources:
        for n in SOURCES:
            path = SOURCE_PATHS[n]
            state = f"{counts[n]} events" if n in counts else "not read"
            print(f"{n:<11} {state if path.exists() else 'missing':<14} {path}")
        for root in CLAUDE_DIRS:
            path = root / "projects"
            found = len(list(path.glob("*/*.jsonl")))
            state = f"{found} files" if path.is_dir() else "missing"
            print(f"{'transcripts':<11} {state:<14} {path}")
        return 0

    sids_in_view: set[str] | None = None
    if not subj.empty:
        subj.grow(known)
        sids_in_view = set(subj.sids)
        for e in known:
            if subj.match(e) and e.get("sid"):
                sids_in_view.add(e["sid"])
        if a.repo and a.gh:
            if subj.prs or a.commit:
                branch = (
                    a.branch or next(iter(subj.branches), None) if subj.prs else None
                )
                events.extend(src_github(a.repo, branch, a.commit))
                subj.grow(events)
            for run in sorted(subj.runs):
                events.extend(src_github_run(a.repo, run))
            subj.grow(events)
    elif a.gh and a.repo:
        events.extend(src_github(a.repo, a.branch, a.commit))

    turns = sids_in_view is not None
    for path in transcript_files(sids_in_view, since) if transcripts else []:
        events.extend(src_transcript(path, since, until, turns))
    # What started each turn, for the sessions whose voice was stopped.
    if transcripts and not turns:
        spoken = {
            e["sid"]
            for e in events
            if e["event"] == "keryx.stop"
            and e.get("sid")
            and (since is None or e["t"] >= since)
            and (until is None or e["t"] <= until)
        }
        for path in transcript_files(spoken, None):
            events.extend(
                x
                for x in src_transcript(path, since, until, True)
                if x["level"] == "DEBUG"
            )
    events.extend(keryx_cuts(events, transcripts))
    events = dedupe(sorted(events, key=lambda e: e["t"]))
    enrich_session_errors(events)

    window = [
        e
        for e in events
        if (since is None or e["t"] >= since) and (until is None or e["t"] <= until)
    ]
    if not subj.empty:
        subj.grow(window)
        window = [e for e in window if subj.match(e)]
    if not a.all and not a.failures and not a.json:
        window = [
            e
            for e in window
            if LEVELS.get(e["level"], 3) >= LEVELS["NOTE"]
            or e["event"]
            in (
                "session.turn_started",
                "session.scheduled_fire",
                "session.prompt_absorbed",
                "keryx.stop",
                "keryx.say",
                "ci.run.started",
            )
        ]
    day = bool(window) and (
        window[-1]["t"] - window[0]["t"] > 20 * 3600
        or dt.datetime.fromtimestamp(window[0]["t"]).date()
        != dt.datetime.fromtimestamp(window[-1]["t"]).date()
    )

    if a.json:
        for e in window if not a.failures else [e for e in window if is_failure(e)]:
            print(
                json.dumps(
                    {
                        **e,
                        "ts": dt.datetime.fromtimestamp(e["t"], dt.timezone.utc)
                        .isoformat(timespec="milliseconds")
                        .replace("+00:00", "Z"),
                    },
                    default=str,
                )
            )
        return 0

    if a.failures:
        inc = incidents(window)
        print(
            header(
                f"failures, {subj.describe()}" if not subj.empty else "failures",
                since,
                until,
                a.utc,
            )
            + f" · {len(inc)} incidents"
        )
        for i, g in enumerate(inc, 1):
            e, last = g["first"], g["last"]
            times = fmt_time(e["t"], a.utc, day)
            if g["count"] > 1:
                times += f" → {fmt_time(last['t'], a.utc, day)} ×{g['count']}"
            print(
                f"\n{i:>3}. {times}  {e['level']}  {e['src']}  {e['event']}  {who(e)}"
            )
            print(f"     {e['msg']}")
            cause = (
                g["reason"]
                or last.get("reason")
                or e.get("reason")
                or (e.get("attrs") or {}).get("why")
            )
            if cause and cause != e["msg"]:
                print(f"     cause: {cause}")
            follow = (
                f"--run {e['unit']}"
                if e.get("unit")
                else f"--session {e['sid'][:8]}"
                if e.get("sid")
                else f"--name {e['agent']}"
                if e.get("agent")
                else f"--pr {e['pr']} --repo {e['repo']}"
                if e.get("pr") and e.get("repo")
                else ""
            )
            if follow:
                print(f"     more: fleet trace {follow}")
        return 0

    print(header(subj.describe(), since, until, a.utc) + f" · {len(window)} events")
    for e in window:
        print(line(e, a.utc, day))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
