#!/usr/bin/env python3
"""Build the water-clock fleet-day JSON: what every fleet agent did over a window.

Reads (read-only) Claude Code transcripts, klepsydra's fleet records, day
ledgers and live wall, the fleet orchestrator's logs, Copilot CLI process logs
and, unless --no-gh, `gh search prs`. Writes one JSON file (schema in
README.md) and prints run counts to stderr. Never copies prompt, reply or
tool text: notes and labels come from fixed vocabularies, public repo names,
PR numbers and an allowlist of command words.

Run: python3 -I extract.py [--out PATH] [--end EPOCH] [--hours 24]
"""

from __future__ import annotations

import argparse
import bisect
import collections
import datetime as dt
import glob
import json
import os
import re
import shlex
import tempfile
import subprocess
import sys
import time
import urllib.request

HOME = os.path.expanduser("~")
STATE = os.path.join(HOME, ".local/state/fleet-orchestrator")
APPDATA = "/mnt/c/Users/ajbar/AppData/Local/dev.ajsoftworks.klepsydra"
BUCKET = 300
TOOL_WAIT_S = 120
WAIT_MSGS = ("heavy.sh: waiting for /tmp/fleet-heavy.lock", "waiting for /tmp/fleet-heavy.lock, held by another job")
# Command words allowed into a tool_wait note; anything else becomes "command".
CMD_WORDS = {
    "git", "gh", "make", "bash", "sh", "python", "python3", "uv", "uvx", "npm", "npx", "node", "cargo", "pytest",
    "sleep", "curl", "timeout", "flock", "heavy.sh", "docker", "tmux", "claude", "agy", "copilot", "jq", "rg",
    "grep", "find", "sed", "awk", "cat", "ls", "wget", "playwright", "latexmk", "pdflatex", "rsync", "tar", "ssh",
    "scp", "fleet", "until", "while", "for", "watch", "wait", "ruff", "ty", "shellcheck", "hyperfine", "mutmut",
    "zensical", "pnpm", "yarn", "tsc", "vitest", "go", "rustc", "ant", "ffmpeg", "magick", "convert", "pdftotext",
    "pdftoppm", "typst", "inotifywait", "tail", "head", "wc", "diff", "test", "echo", "printf", "true", "cp", "mv",
    "rm", "mkdir", "unzip", "zip", "chmod", "ps", "kill", "pkill", "date", "stat", "du", "df", "systemctl",
    "journalctl", "xargs", "env", "nohup", "setsid", "time", "ci_watch.py", "headless.sh", "delegate.sh",
    "launch.sh", "close.sh", "done.sh", "send.sh", "doctor.sh", "brief.sh", "ollama", "keryx",
}
TOOL_NAMES = {"Bash", "Agent", "Task", "Monitor", "WebFetch", "WebSearch", "Skill", "Read", "Write", "Edit",
              "Grep", "Glob", "Workflow", "NotebookEdit", "TaskOutput", "BashOutput", "ToolSearch"}
REVIEW_SKILLS = {"code-review", "techne:elenchus", "elenchus", "security-review", "superpowers:requesting-code-review"}


def git_refusal(path):
    """Why writing PATH could publish it, or None: it lies in a git work tree that
    tracks it or does not ignore it, or git could not say (missing, or refusing
    the folder). Only "not a git repository" lets a path outside any repo pass."""
    folder = os.path.dirname(os.path.abspath(path))
    while folder and not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    # git's own variables (set inside hooks, rebase --exec, bisect run) would point it elsewhere.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k == "GIT_DISCOVERY_ACROSS_FILESYSTEM"} | {"LC_ALL": "C"}
    try:
        inside = subprocess.run(["git", "-C", folder, "rev-parse", "--is-inside-work-tree"],
                                capture_output=True, text=True, timeout=10, env=env)
        if inside.returncode != 0:
            return None if "not a git repository" in inside.stderr else f"git could not check the folder: {inside.stderr.strip()}"
        # Without --no-index: a tracked file counts as tracked, whatever the ignore rules say.
        ignored = subprocess.run(["git", "-C", folder, "check-ignore", "-q", os.path.abspath(path)],
                                 capture_output=True, text=True, timeout=10, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return f"git could not check it: {e}"
    if ignored.returncode == 0:
        return None
    if ignored.returncode == 1:
        return "git would track it (name it *.local.json, or write outside the repo)"
    return f"git could not check it: {(ignored.stderr.strip().splitlines() or ['exit ' + str(ignored.returncode)])[0]}"


def write_private(path, data):
    """Write DATA to PATH through a temp file git ignores like the result (*.local.json),
    refusing any PATH (or temp name) git_refusal() names a reason for."""
    folder = os.path.dirname(os.path.abspath(path)) or "."
    why = git_refusal(path)
    if why:
        sys.exit(f"extract.py: refusing to write {path}: {why}")
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".fleet-day.", suffix=".local.json")
    try:
        why = git_refusal(tmp)
        if why:
            sys.exit(f"extract.py: refusing to write {tmp}: {why}")
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def iso(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


class Stats(collections.Counter):
    pass


ST = Stats()


# ---------------------------------------------------------------- repos ----
def repo_of_path(path, public):
    """(name, is_public) of the repo a path sits in, or (None, False)."""
    if not path:
        return None, False
    p = path.replace(HOME, "~")
    m = re.search(r"~/ajsoftworks/(?:classes/)?([^/]+)", p)
    name = None
    if m:
        name = m.group(1)
        if "/classes/" in p:
            return "private", False
    elif "/fleet-briefing" in p:
        name = "fleet-briefing"
    elif re.search(r"~/claude-prefs(/|$)", p):
        name = "claude-prefs"
    if not name:
        return None, False
    return name, name in public


def safe_repo(name, public):
    if not name:
        return None
    return name if name in public else "private repo"


def pr_ref(url_or_repo, number, public):
    repo = url_or_repo
    m = re.search(r"github\.com/[^/]+/([^/]+)/pull/(\d+)", url_or_repo or "")
    if m:
        repo, number = m.group(1), m.group(2)
    if repo and repo in public:
        return f"{repo}#{number}" if number else repo
    return "private repo"


# -------------------------------------------------------------- commands ---
HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1[^\n]*\n.*?^\s*\2\s*$", re.S | re.M)
FLOCK_WAIT = {}  # command -> its flock -w seconds, filled by heavy_target
SEPS = {";", "&&", "||", "|", "&", "\n", "(", ")", "{", "}", ";;", "|&"}
WRAPPERS = {"timeout", "env", "nice", "exec", "setsid", "nohup", "time", "command", "stdbuf", "setpriv", "then", "do",
            "else", "!"}


def simple_commands(cmd):
    """Token lists of the simple commands in a shell string (quotes kept whole, heredoc bodies dropped)."""
    text = HEREDOC_RE.sub("<<HEREDOC\n", cmd or "")
    lex = shlex.shlex(text, posix=True, punctuation_chars=";&|(){}\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    out, cur = [], []
    try:
        toks = list(lex)
    except ValueError:
        toks = text.split()
    for tok in toks + [";"]:
        if tok in SEPS or set(tok) <= set(";&|\n"):
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(tok)
    res = []
    for toks in out:
        while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
            toks = toks[1:]
        while toks and toks[0] in WRAPPERS:
            w = toks.pop(0)
            if w == "timeout":
                while toks and (toks[0].startswith("-") or re.match(r"^\d+[smhd]?$", toks[0])):
                    toks.pop(0)
            elif w == "env":
                while toks and (toks[0].startswith("-") or "=" in toks[0]):
                    t = toks.pop(0)
                    if t in ("-u", "--unset") and toks:
                        toks.pop(0)
            else:
                while toks and toks[0].startswith("-"):
                    toks.pop(0)
        if toks:
            res.append(toks)
    return res


def first_word(cmd):
    for toks in simple_commands(cmd):
        w = os.path.basename(toks[0])
        if w in ("cd", "export", "set", "source", ".", "mkdir", "local", "declare"):
            continue
        return w if w in CMD_WORDS else "command"
    return "command"


def cmd_dir(cmd, cwd):
    m = re.search(r"\bgit\s+-C\s+(\S+)", cmd or "") or re.search(r"(?:^|&&|;)\s*cd\s+(\S+)", cmd or "") \
        or re.search(r"\bmake\s+(?:\S+\s+)*?-C\s+(\S+)", cmd or "")
    if m:
        d = m.group(1).strip("'\"").replace("~", HOME, 1)
        return d if d.startswith("/") else os.path.join(cwd or "/", d)
    return cwd


def git_gh_actions(cmd, cwd, public):
    """(action, repo label, PR number) for each git commit/push and gh pr create/merge/review run as a command."""
    out, here = [], cwd
    for toks in simple_commands(cmd):
        t0 = os.path.basename(toks[0])
        if t0 == "cd" and len(toks) > 1:
            d = toks[1].replace("~", HOME, 1)
            here = d if d.startswith("/") else os.path.join(here or "/", d)
            continue
        if t0 == "git":
            d, i = here, 1
            while i < len(toks) and toks[i].startswith("-"):
                if toks[i] in ("-C", "-c") and i + 1 < len(toks):
                    if toks[i] == "-C":
                        d = toks[i + 1].replace("~", HOME, 1)
                    i += 2
                else:
                    i += 1
            if i < len(toks) and toks[i] in ("commit", "push"):
                name, _ = repo_of_path(d, public)
                out.append((toks[i], safe_repo(name, public) or "unknown repo", None))
        elif t0 == "gh" and len(toks) > 2 and toks[1] == "pr" and toks[2] in ("create", "merge", "review"):
            rest = toks[3:]
            if toks[2] == "merge" and any(x == "--auto" for x in rest):
                continue
            repo = None
            for k, x in enumerate(rest):
                if x in ("-R", "--repo") and k + 1 < len(rest):
                    repo = rest[k + 1].split("/")[-1]
                elif x.startswith("--repo="):
                    repo = x.split("=", 1)[1].split("/")[-1]
            num = next((m.group(1) for x in rest for m in [re.search(r"(?:^|/pull/)(\d+)$", x)] if m), None)
            if repo is None:
                repo = repo_of_path(here, public)[0]
            act = {"create": "pr_open", "merge": "pr_merge", "review": "review"}[toks[2]]
            out.append((act, safe_repo(repo, public) or "unknown repo", num))
    return out


def heavy_target(cmd, cwd, heavy_make, public):
    """A short public-safe name for a command that takes the heavy lock, else None."""
    for toks in simple_commands(cmd):
        t0 = os.path.basename(toks[0])
        rest = toks[1:]
        if t0 in ("bash", "sh") and rest and os.path.basename(rest[0]) == "heavy.sh":
            t0, rest = "heavy.sh", rest[1:]
        if t0 == "heavy.sh":
            inner = first_word(" ".join(shlex.quote(x) for x in rest)) if rest else "command"
            return f"heavy.sh {inner}"
        if t0 == "flock" and any("fleet-heavy.lock" in x for x in rest):
            i = next(i for i, x in enumerate(rest) if "fleet-heavy.lock" in x)
            inner = rest[i + 1:]
            for j, x in enumerate(rest[:i]):
                if x in ("-w", "--timeout", "--wait") and j + 1 < i and re.match(r"^\d+$", rest[j + 1]):
                    FLOCK_WAIT[cmd] = int(rest[j + 1])
            return "flock " + (first_word(" ".join(shlex.quote(x) for x in inner)) if inner else "command")
        if t0 == "make":
            targets = [x for x in rest if not x.startswith("-") and "=" not in x]
            d = cmd_dir(cmd, cwd)
            if "-C" in rest:
                i = rest.index("-C")
                if i + 1 < len(rest):
                    d = rest[i + 1].replace("~", HOME, 1)
                    targets = [x for x in targets if x != rest[i + 1]]
            repo, _ = repo_of_path(d, public)
            for t in targets:
                if (repo, t) in heavy_make or (repo == "techne" and t.startswith("quality")):
                    return f"make {t}" if repo in public else "make (private repo)"
        if any(x.endswith("quality/run.py") for x in [toks[0]] + rest):
            return "quality run.py"
    return None


# ------------------------------------------------------------ transcript ---
class Session:
    def __init__(self, sid, path):
        self.sid = sid
        self.path = path
        self.first = None
        self.last = None
        self.cwd = None
        self.cwd0 = None
        self.branch = None
        self.starts = []        # (t, origin)
        self.activity_t = []    # sorted times of activity lines (assistant, tool_result, system end markers)
        self.turn_end_marks = []
        self.tools = {}         # tool_use_id -> dict
        self.msg_out = {}       # message id -> (t, output_tokens)
        self.texts = []         # (t, endswith_question)
        self.asks = []          # times of AskUserQuestion / ExitPlanMode
        self.api_err = []       # (t, final:bool, kind)
        self.compactions = []
        self.events = []        # (t, kind, label)
        self.bg_heavy = 0


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(x.get("text", "") for x in content if isinstance(x, dict) and x.get("type") == "text")
    return ""


def parse_transcript(path, sid, t_from, sub=False, into=None):
    s = into or Session(sid, path)
    try:
        f = open(path, errors="replace")
    except OSError:
        ST["transcript_unreadable"] += 1
        return s
    with f:
        for raw in f:
            if '"timestamp"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                ST["lines_unparsed"] += 1
                continue
            t = iso(d.get("timestamp"))
            if t is None or t < t_from:
                continue
            typ = d.get("type")
            if typ not in ("user", "assistant", "system"):
                continue
            if not sub:
                s.first = t if s.first is None else min(s.first, t)
                s.last = t if s.last is None else max(s.last, t)
                s.cwd = d.get("cwd") or s.cwd
                s.cwd0 = s.cwd0 or d.get("cwd")
                if d.get("gitBranch") and d.get("gitBranch") != "HEAD":
                    s.branch = d["gitBranch"]
            msg = d.get("message") or {}
            content = msg.get("content")
            if typ == "user":
                blocks = content if isinstance(content, list) else []
                results = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_result"]
                if results:
                    if not sub:
                        s.activity_t.append(t)
                    tur = d.get("toolUseResult") if isinstance(d.get("toolUseResult"), dict) else {}
                    for b in results:
                        tu = s.tools.get(b.get("tool_use_id"))
                        if not tu:
                            ST["tool_results_unmatched"] += 1
                            continue
                        tu["t_res"] = t
                        tu["err"] = bool(b.get("is_error"))
                        txt = text_of(b.get("content"))
                        tu["wait_msg"] = any(m in txt for m in WAIT_MSGS)
                        tu["exit75"] = bool(re.search(r"(?:[Ee]xit(?: code| status)?[ =:]*|rc[ =:]*|status[ =:]*)75\b", txt))
                        tu["commit_ok"] = not re.search(r"nothing to commit|no changes added to commit|nothing added to commit", txt)
                        m = re.search(r"https://github\.com/[^/\s]+/[^/\s]+/pull/\d+", txt)
                        tu["pr_url"] = m.group(0) if m else None
                        tu["git_op"] = tur.get("gitOperation")
                    continue
                if sub or d.get("isCompactSummary"):
                    continue
                if d.get("turnOrigin") is None and d.get("isMeta"):
                    continue
                origin = d.get("turnOrigin") or d.get("promptSource") or "human"
                s.starts.append((t, origin))
            elif typ == "assistant":
                if not sub:
                    s.activity_t.append(t)
                mid = msg.get("id")
                out = (msg.get("usage") or {}).get("output_tokens") or 0
                if mid:
                    prev = s.msg_out.get(mid)
                    s.msg_out[mid] = (t, max(out, prev[1] if prev else 0))
                if d.get("isApiErrorMessage"):
                    if not sub:
                        s.api_err.append((t, True, str(d.get("error") or "api_error")))
                    continue
                for b in content if isinstance(content, list) else []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        inp = b.get("input") or {}
                        s.tools[b.get("id")] = {
                            "t_use": t, "name": b.get("name") or "", "cmd": inp.get("command") if isinstance(inp.get("command"), str) else "",
                            "bg": bool(inp.get("run_in_background")), "skill": inp.get("skill") or "",
                            "desc": (inp.get("description") or "") + " " + (inp.get("subagent_type") or ""),
                            "cwd": d.get("cwd"), "sub": sub, "t_res": None,
                        }
                        if not sub and b.get("name") in ("AskUserQuestion", "ExitPlanMode"):
                            s.asks.append(t)
                    elif b.get("type") == "text" and not sub:
                        tail = (b.get("text") or "").strip()[-300:]
                        s.texts.append((t, "?" in tail.split("\n\n")[-1]))
            elif typ == "system" and not sub:
                st = d.get("subtype")
                if st in ("turn_duration", "stop_hook_summary"):
                    s.activity_t.append(t)
                    if st == "turn_duration":
                        s.turn_end_marks.append(t)
                elif st == "api_error":
                    s.activity_t.append(t)
                    s.api_err.append((t, False, "api_error"))
                elif st == "compact_boundary":
                    s.compactions.append(t)
    return s


# ---------------------------------------------------------------- painter --
class Timeline:
    """Non-overlapping [start, end) intervals; later paints overwrite earlier ones."""

    def __init__(self, start, end, state="idle", note="", source="transcript"):
        self.segs = [[start, end, state, note, source]] if end > start else []

    def paint(self, a, b, state, note="", source="transcript"):
        if b <= a:
            return
        out = []
        for s in self.segs:
            if s[1] <= a or s[0] >= b:
                out.append(s)
                continue
            if s[0] < a:
                out.append([s[0], a] + s[2:])
            if s[1] > b:
                out.append([b, s[1]] + s[2:])
        lo = max(a, self.segs[0][0]) if self.segs else a
        hi = min(b, self.segs[-1][1]) if self.segs else b
        if hi > lo:
            out.append([lo, hi, state, note, source])
        out.sort(key=lambda s: s[0])
        self.segs = out

    def export(self, w0, w1):
        res = []
        for s in self.segs:
            a, b = max(s[0], w0), min(s[1], w1)
            a, b = int(round(a)), int(round(b))
            if res:
                a = res[-1]["end"]
            if b <= a:
                continue
            if res and res[-1]["state"] == s[2] and res[-1]["note"] == s[3] and res[-1]["source"] == s[4]:
                res[-1]["end"] = b
                continue
            res.append({"start": a, "end": b, "state": s[2], "source": s[4], "note": s[3]})
        return res


# ------------------------------------------------------------------ main ---
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "fleet-day.local.json"))
    ap.add_argument("--end", type=float, default=None, help="window end, epoch seconds (default now)")
    ap.add_argument("--hours", type=float, default=24)
    ap.add_argument("--fleet-dir", default=os.path.join(APPDATA, "fleet"))
    ap.add_argument("--ledger-dir", default=os.path.join(APPDATA, "ledger"))
    ap.add_argument("--wall-url", default="http://127.0.0.1:8318/fleet.json")
    ap.add_argument("--projects", nargs="*", default=sorted(glob.glob(os.path.join(HOME, ".claude*/projects"))))
    ap.add_argument("--account-label", action="append", default=[],
                    help="CONFIG_DIR=LABEL for sessions with no fleet record (default: ~/.claude-api=API)")
    ap.add_argument("--orch-dir", default=STATE)
    ap.add_argument("--headless-config", default=os.path.join(HOME, ".claude-api"),
                    help="config folder of `fleet headless` jobs (one-shot claude -p runs)")
    ap.add_argument("--cast", default=os.path.join(HOME, ".claude/klepsydra-cast.json"))
    ap.add_argument("--klepsydra-dir", default=os.path.join(HOME, "ajsoftworks/klepsydra"))
    ap.add_argument("--copilot-logs", default=os.path.join(HOME, ".copilot/logs"))
    ap.add_argument("--public-repos", default="klepsydra,techne,talks")
    ap.add_argument("--heavy-make", default="klepsydra:test-fleet,klepsydra:test-launch,klepsydra:test-delegate,"
                    "klepsydra:test-heavy-lock,klepsydra:test-slice,klepsydra:shellcheck,klepsydra:test-shellcheck",
                    help="REPO:TARGET pairs whose recipe runs under fleet/heavy.sh")
    ap.add_argument("--gh-owner", default="ajbarea")
    ap.add_argument("--no-gh", action="store_true")
    a = ap.parse_args()
    # Before the extraction runs, not after: a refused path costs nothing.
    why = git_refusal(a.out)
    if why:
        sys.exit(f"extract.py: refusing to write {a.out}: {why}")

    now = time.time()
    W1 = a.end or now
    W0 = W1 - a.hours * 3600
    public = set(x for x in a.public_repos.split(",") if x)
    heavy_make = {tuple(x.split(":", 1)) for x in a.heavy_make.split(",") if ":" in x}
    labels_by_dir = {os.path.realpath(os.path.join(HOME, ".claude-api")): "API"}
    for kv in a.account_label:
        k, _, v = kv.partition("=")
        labels_by_dir[os.path.realpath(os.path.expanduser(k))] = v
    gaps = []

    # ---- cast
    cast = load_json(a.cast, {}) or {}
    chars = cast.get("characters") or {}
    faces_dir = os.path.join(a.klepsydra_dir, "src/fleet/faces", cast.get("faces") or "kourai")
    port_dir = os.path.join(a.klepsydra_dir, "assets/portraits")

    def who(voice):
        c = chars.get(voice) if voice else None
        if not c:
            return None, None, None
        face = c.get("face")
        portrait = None
        for cand in (os.path.join(port_dir, f"{face}.jpg"), os.path.join(faces_dir, f"{face}-full.webp")):
            if face and os.path.exists(cand):
                portrait = cand
                break
        return c.get("name"), portrait, c.get("accent")

    # ---- fleet records
    records = {}
    for p in glob.glob(os.path.join(a.fleet_dir, "*.json")):
        if os.path.basename(p).startswith("."):
            continue
        r = load_json(p)
        if isinstance(r, dict) and r.get("session_id"):
            records[r["session_id"]] = r
        else:
            ST["fleet_records_unreadable"] += 1

    # ---- wall
    wall = {}
    try:
        with urllib.request.urlopen(a.wall_url, timeout=5) as resp:
            for s in json.load(resp).get("sessions", []):
                wall[s.get("session_id")] = s
    except (OSError, ValueError):
        gaps.append("live wall not reachable: card picks and titles from records and ledgers only")

    # ---- day ledgers
    picks, ledger_labels, ledger_voices, ledger_tel = {}, {}, {}, collections.defaultdict(dict)
    d0 = dt.date.fromtimestamp(W0)
    while d0 <= dt.date.fromtimestamp(W1):
        led = load_json(os.path.join(a.ledger_dir, f"{d0.isoformat()}.json"), {}) or {}
        picks.update(led.get("picks") or {})
        ledger_labels.update(led.get("labels") or {})
        ledger_voices.update(led.get("voices") or {})
        for sid, tel in (led.get("sessions") or {}).items():
            ledger_tel[sid][d0.isoformat()] = tel
        d0 += dt.timedelta(days=1)

    # ---- orchestrator logs
    def log_lines(pattern):
        for p in sorted(glob.glob(os.path.join(a.orch_dir, "log", pattern))):
            try:
                with open(p, errors="replace") as f:
                    for raw in f:
                        try:
                            yield json.loads(raw)
                        except ValueError:
                            continue
            except OSError:
                continue

    delegates, refused = [], 0
    ci_routed = []
    for d in log_lines("fleet*.log"):
        t = iso(d.get("ts"))
        if t is None or t < W0 - 3600 or t > W1:
            continue
        if d.get("target") == "fleet::delegate" and d.get("message") == "delegate call":
            secs = float(d.get("secs") or 0)
            if t >= W0:
                delegates.append({"id": d.get("id"), "engine": d.get("engine"), "kind": d.get("kind"),
                                  "status": d.get("status"), "start": t - secs, "end": t})
        elif d.get("target") == "fleet::delegate" and d.get("message") == "delegate refused" and t >= W0:
            refused += 1
    for d in log_lines("ci.log*"):
        t = iso(d.get("ts"))
        if t and W0 <= t <= W1 and d.get("message") == "red run routed":
            ci_routed.append((t, d.get("repo"), d.get("to")))
    for dl in delegates:
        meta = load_json(os.path.join(a.orch_dir, "delegate", dl["id"] or "", "meta.json"), {}) or {}
        dl["dir"] = meta.get("dir")

    headless = []
    for raw in open(os.path.join(a.orch_dir, "headless/ledger.jsonl"), errors="replace") if os.path.exists(
            os.path.join(a.orch_dir, "headless/ledger.jsonl")) else []:
        try:
            headless.append(json.loads(raw))
        except ValueError:
            pass
    headless_by_wt = {os.path.realpath(h.get("worktree") or ""): h for h in headless}
    for jp in glob.glob(os.path.join(a.orch_dir, "headless/*/job.json")):
        j = load_json(jp, {}) or {}
        wt = os.path.realpath(j.get("worktree") or "")
        if wt and wt not in headless_by_wt:
            headless_by_wt[wt] = j

    fleet_name_to_sid = {}
    for sid, r in records.items():
        if r.get("fleet_name"):
            fleet_name_to_sid[r["fleet_name"]] = sid
    for p in ("finished.tsv", "panes.tsv"):
        try:
            for line in open(os.path.join(a.orch_dir, p)):
                f = line.rstrip("\n").split("\t")
                if len(f) >= 4 and f[1] and re.match(r"^[0-9a-f-]{36}$", f[3]):
                    fleet_name_to_sid.setdefault(f[1], f[3])
        except OSError:
            pass

    # ---- transcripts
    seen, main_files = set(), {}
    for root in a.projects:
        rr = os.path.realpath(root)
        if rr in seen or not os.path.isdir(rr):
            continue
        seen.add(rr)
        for p in glob.glob(os.path.join(rr, "*", "*.jsonl")):
            try:
                if os.path.getmtime(p) < W0:
                    continue
            except OSError:
                continue
            sid = os.path.basename(p)[:-6]
            if re.match(r"^[0-9a-f-]{36}$", sid):
                main_files[sid] = (p, os.path.dirname(rr))
    sessions = {}
    for sid, (p, cfg) in main_files.items():
        s = parse_transcript(p, sid, W0 - 12 * 3600)
        if s.last is None or s.last < W0:
            ST["transcripts_outside_window"] += 1
            continue
        s.cfg = cfg
        for sp in glob.glob(os.path.join(os.path.dirname(p), sid, "subagents", "*.jsonl")):
            if os.path.getmtime(sp) >= W0:
                parse_transcript(sp, sid, W0, sub=True, into=s)
                ST["subagent_transcripts"] += 1
        sessions[sid] = s
    ST["claude_sessions"] = len(sessions)

    # ---- lock holds and explicit waits from every session's tool calls
    holds, waits = [], []
    unknown_release = 0
    for sid, s in sessions.items():
        for tid, tu in s.tools.items():
            if tu["name"] != "Bash" or not tu["cmd"]:
                continue
            tgt = heavy_target(tu["cmd"], tu["cwd"], heavy_make, public)
            if not tgt:
                continue
            if tu["bg"]:
                ST["heavy_background_dropped"] += 1
                continue
            if tu["t_res"] is None:
                ST["heavy_no_result_dropped"] += 1
                continue
            h = {"start": tu["t_use"], "end": tu["t_res"], "agent_id": sid, "target": tgt,
                 "wait_msg": tu.get("wait_msg"), "tid": tid, "sub": tu["sub"], "w": FLOCK_WAIT.get(tu["cmd"])}
            if tu.get("exit75") and "flock" in tgt and tu["t_res"] - tu["t_use"] < (FLOCK_WAIT.get(tu["cmd"]) or 0) - 5:
                ST["heavy_exit75_too_short_dropped"] += 1
                continue
            if tu.get("exit75") and "flock" in tgt:
                waits.append({"start": h["start"], "end": h["end"], "agent_id": sid, "tid": tid, "sub": tu["sub"]})
                ST["lock_wait_timeouts"] += 1
                continue
            holds.append(h)
    # same-agent nesting: merge overlapping holds of one agent
    holds.sort(key=lambda h: (h["agent_id"], h["start"]))
    merged = []
    for h in holds:
        if merged and merged[-1]["agent_id"] == h["agent_id"] and h["start"] < merged[-1]["end"]:
            merged[-1]["end"] = max(merged[-1]["end"], h["end"])
            merged[-1]["wait_msg"] = merged[-1]["wait_msg"] or h["wait_msg"]
            ST["lock_holds_nested_merged"] += 1
            continue
        merged.append(h)
    holds = sorted(merged, key=lambda h: h["start"])
    # one holder at a time: a hold that starts while another agent holds the lock waited for it
    free_at, contradictions = -1e18, 0
    out_holds = []
    for h in holds:
        acq = max(h["start"], free_at)
        if acq >= h["end"] and h["w"] and h["end"] - h["start"] >= h["w"] - 5:
            # a `flock -w N` call that spent at least N seconds inside another agent's hold: a silent timeout
            waits.append({"start": h["start"], "end": h["end"], "agent_id": h["agent_id"], "tid": h["tid"], "sub": h["sub"]})
            ST["lock_wait_timeouts_inferred"] += 1
            continue
        if acq >= h["end"]:
            contradictions += 1
            acq = h["start"]
        if acq > h["start"] + 1:
            waits.append({"start": h["start"], "end": acq, "agent_id": h["agent_id"], "tid": h["tid"], "sub": h["sub"]})
            ST["lock_waits_inferred"] += 1
        elif h["wait_msg"]:
            waits.append({"start": h["start"], "end": h["end"], "agent_id": h["agent_id"], "tid": h["tid"], "sub": h["sub"]})
            unknown_release += 1
            continue
        out_holds.append({"start": acq, "end": h["end"], "agent_id": h["agent_id"], "target": h["target"]})
        free_at = max(free_at, h["end"])
    ST["lock_hold_overlap_contradictions"] = contradictions
    ST["lock_waits_explicit_unknown_release"] = unknown_release

    # ---- agents
    agents = []

    def add_activity(buckets, t, calls=0, toks=0):
        if W0 <= t < W1:
            b = int(t // BUCKET * BUCKET)
            buckets[b][0] += calls
            buckets[b][1] += toks

    for sid, s in sessions.items():
        rec = records.get(sid, {})
        w = wall.get(sid, {})
        is_headless = os.path.realpath(s.cfg) == os.path.realpath(os.path.expanduser(a.headless_config))
        hl = headless_by_wt.get(os.path.realpath(s.cwd0 or "")) if is_headless and s.cwd0 else None
        if is_headless and not hl:
            ST["headless_without_job_record"] += 1
        repo_name, repo_pub = repo_of_path((rec.get("where") or {}).get("dir") or s.cwd0 or s.cwd, public)
        if (rec.get("where") or {}).get("repo") and not repo_name:
            repo_name = rec["where"]["repo"]
            repo_pub = repo_name in public
        # life
        life0 = s.first
        if hl and iso(hl.get("started_at")):
            life0 = min(life0, iso(hl["started_at"]))
        live = rec and not rec.get("ended") and rec.get("state") not in (None, "ended")
        if rec.get("ended"):
            life1 = float(rec["ended"].get("at") or s.last)
        elif hl and iso(hl.get("ended_at")):
            life1 = iso(hl["ended_at"])
        elif live:
            life1 = W1
        else:
            life1 = s.last
            ST["claude_exit_unknown"] += 1
        life1 = max(life1, s.last if not live else life1)
        tl = Timeline(life0, life1)
        # turns
        starts = sorted(s.starts)
        act = sorted(s.activity_t)
        tool_list = sorted((tu for tu in s.tools.values() if not tu["sub"]), key=lambda x: x["t_use"])
        events = []
        for i, (t0, origin) in enumerate(starts):
            nxt = starts[i + 1][0] if i + 1 < len(starts) else life1
            j = bisect.bisect_left(act, nxt) - 1
            t_end = act[j] if j >= 0 and act[j] >= t0 else t0
            last_turn = i + 1 == len(starts)
            if last_turn and live and rec.get("state") == "working":
                t_end = life1
            # a tool call still open at the end of the last live turn
            if is_headless:
                note = "brief" if i == 0 else "resume"
            elif origin == "task_notification":
                note = "background result"
            elif origin == "scheduled":
                note = "scheduled"
            elif i == 0 and rec.get("fleet_name"):
                note = "brief"
            else:
                note = "prompt"
            tl.paint(t0, max(t_end, t0 + 1), "working", note)
            if t0 >= W0:
                events.append((t0, "prompt", note))
            # after the turn
            errs = [e for e in s.api_err if t0 <= e[0] <= t_end + 1]
            final_err = bool(errs) and errs[-1][1]
            asked = any(t0 <= x <= t_end for x in s.asks)
            texts = [x for x in s.texts if t0 <= x[0] <= t_end + 1]
            question = bool(texts and texts[-1][1])
            gap_end = nxt if not last_turn else life1
            if final_err:
                tl.paint(t_end, gap_end, "error", "API error")
            elif (asked or question) and not is_headless:
                tl.paint(t_end, gap_end, "waiting_you", "question")
            else:
                tl.paint(t_end, gap_end, "idle", "")
            if not final_err and not (last_turn and t_end >= life1) and W0 <= t_end <= W1:
                mins = max(1, int(round((t_end - t0) / 60)))
                events.append((t_end, "reply", f"turn end ({mins} min)"))
            # API retry stretches inside the turn
            retry = [e for e in errs if not e[1]]
            if retry:
                r0 = retry[0][0]
                k = bisect.bisect_right(act, retry[-1][0])
                r1 = min(act[k] if k < len(act) else t_end, t_end)
                if r1 > r0:
                    tl.paint(r0, r1, "error", "API retry")
                events.append((r0, "error", "API retry"))
            if final_err:
                events.append((errs[-1][0], "error", "API error"))
        if live and rec.get("needs"):
            tl.paint(float(rec.get("state_at") or life1), life1, "waiting_you", "needs flag")
        # long tool calls
        for tu in tool_list:
            t1 = tu["t_res"]
            if t1 is None:
                ST["tool_calls_no_result"] += 1
                continue
            if t1 - tu["t_use"] >= TOOL_WAIT_S:
                held = heavy_target(tu["cmd"], tu["cwd"], heavy_make, public) if tu["name"] == "Bash" else None
                word = held.split()[0] if held else first_word(tu["cmd"]) if tu["name"] == "Bash" else (
                    tu["name"] if tu["name"] in TOOL_NAMES else ("MCP tool" if tu["name"].startswith("mcp__") else "tool"))
                tl.paint(tu["t_use"], t1, "tool_wait", word)
        for wt in waits:
            if wt["agent_id"] == sid and not wt["sub"]:
                tl.paint(wt["start"], wt["end"], "lock_wait", "heavy lock")
                if wt["start"] >= W0:
                    events.append((wt["start"], "lock_wait", "heavy lock"))
        # fleet done / exit
        if rec.get("state") == "done" and rec.get("state_at"):
            tl.paint(float(rec["state_at"]), life1, "done", "reported done")
        segs = tl.export(W0, W1)
        if life1 < W1 - 1 and segs:
            segs.append({"start": segs[-1]["end"], "end": int(round(W1)), "state": "ended", "source": "record" if rec else "transcript",
                         "note": "exited" if (rec.get("ended") or hl) else "last transcript line"})
        if hl:
            res = hl.get("result")
            if life1 <= W1:
                events.append((life1, "done" if res == "success" else "error", f"job {res or 'ended'}"))
        elif rec.get("ended") and life1 <= W1:
            events.append((life1, "done", "session closed"))
        if rec.get("state") == "done" and rec.get("state_at") and W0 <= float(rec["state_at"]) <= W1:
            events.append((float(rec["state_at"]), "done", "reported done"))
        for t in s.compactions:
            if W0 <= t <= W1:
                events.append((t, "compaction", "compaction"))
        # git / PR / review events from tool calls (main thread and subagents)
        buckets = collections.defaultdict(lambda: [0, 0])
        for tid, tu in s.tools.items():
            add_activity(buckets, tu["t_use"], calls=1)
            t = tu["t_res"] or tu["t_use"]
            if not (W0 <= t <= W1):
                continue
            cmd, op = tu["cmd"], tu.get("git_op") or {}
            ok = tu["name"] == "Bash" and not tu.get("err") and tu["t_res"]
            acts = git_gh_actions(cmd, tu["cwd"], public) if tu["name"] == "Bash" else []
            pr = op.get("pr") if isinstance(op, dict) else None
            if ok:
                for act, repo, num in acts:
                    if act == "commit" and tu.get("commit_ok"):
                        events.append((t, "commit", repo))
                    elif act == "push" and "push" not in op:
                        events.append((t, "push", repo))
                    elif act == "pr_open" and not pr and tu.get("pr_url"):
                        events.append((t, "pr_open", pr_ref(tu["pr_url"], None, public)))
                    elif act == "pr_merge" and not pr:
                        events.append((t, "pr_merge", repo if num is None or repo == "private repo" else f"{repo}#{num}"))
                    elif act == "review":
                        events.append((t, "review", "review posted"))
            if "push" in op:
                events.append((t, "push", safe_repo(repo_of_path(cmd_dir(cmd, tu["cwd"]), public)[0], public) or "unknown repo"))
            if isinstance(pr, dict) and pr.get("action") == "created":
                events.append((t, "pr_open", pr_ref(pr.get("url"), pr.get("number"), public)))
            if isinstance(pr, dict) and pr.get("action") == "merged":
                events.append((t, "pr_merge", pr_ref(pr.get("url"), pr.get("number"), public)))
            if tu["name"] == "Skill" and tu["skill"] in REVIEW_SKILLS:
                events.append((tu["t_use"], "review", "review skill"))
            elif tu["name"] in ("Agent", "Task") and re.search(r"review|elenchus", tu["desc"], re.I):
                events.append((tu["t_use"], "review", "review agent"))
        for mid, (t, toks) in s.msg_out.items():
            add_activity(buckets, t, toks=toks)
        for t, repo, to in ci_routed:
            if fleet_name_to_sid.get(to) == sid:
                events.append((t, "ci_red", f"{safe_repo(repo, public)} CI red" if repo else "CI red"))
        # identity
        # klepsydra's card identity: the orchestrator's face; else the wall's crate pick, the
        # day ledger's pick, then the session's own cast voice.
        if rec.get("orchestrator"):
            voice = rec.get("orchestrator_face") or w.get("pick") or picks.get(sid)
        else:
            voice = next((v for v in (w.get("pick"), picks.get(sid), w.get("voice"), ledger_voices.get(sid),
                                      rec.get("voice")) if v in chars), None)
        name, portrait, accent = who(voice) if voice else (None, None, None)
        if is_headless:
            job = (hl or {}).get("name") or os.path.basename(s.cwd0 or "").replace("headless-", "")
            title = job if repo_pub else f"{re.split(r'[-_]', job)[0] if re.split(r'[-_]', job)[0] in ('review', 'fix', 'verify', 'rebase', 'feat') else 'headless'} job (private repo)"
        else:
            title = (w.get("name") or ledger_labels.get(sid) or rec.get("name") or rec.get("fleet_name") or "session") if repo_pub else "session (private repo)"
        account = (rec.get("account") or {}).get("label") or labels_by_dir.get(os.path.realpath(s.cfg)) or None
        if account is None:
            ST["claude_account_unknown"] += 1
        agents.append({
            "id": sid, "character": name, "title": title, "engine": "claude", "account": account,
            "repo": safe_repo(repo_name, public), "branch": (s.branch or (rec.get("where") or {}).get("branch")) if repo_pub else None,
            "portrait": portrait, "accent": accent, "role": "orchestrator" if rec.get("orchestrator") else "worker",
            "segments": segs,
            "events": [{"at": int(round(t)), "kind": k, "label": lab} for t, k, lab in sorted(set(events))],
            "activity": [[b, v[0], v[1]] for b, v in sorted(buckets.items()) if v[0] or v[1]],
        })

    # ---- non-Claude engines (coarse)
    def coarse_agent(aid, title, engine, account, repo, voice, life0, life1, paint, events, role="worker"):
        tl = Timeline(life0, life1, "idle", "", "coarse")
        for a0, a1, st, note in paint:
            tl.paint(a0, a1, st, note, "coarse")
        segs = tl.export(W0, W1)
        if life1 < W1 - 1 and segs:
            segs.append({"start": segs[-1]["end"], "end": int(round(W1)), "state": "ended", "source": "coarse", "note": "exited"})
        name, portrait, accent = who(voice)
        agents.append({"id": aid, "character": name, "title": title, "engine": engine, "account": account,
                       "repo": repo, "branch": None, "portrait": portrait, "accent": accent, "role": role,
                       "segments": segs,
                       "events": [{"at": int(round(t)), "kind": k, "label": lab} for t, k, lab in sorted(events) if W0 <= t <= W1],
                       "activity": []})

    used_records = set(sessions)
    # Copilot process logs
    cp_procs = []
    for p in glob.glob(os.path.join(a.copilot_logs, "process-*.log")):
        m = re.search(r"process-(\d+)-(\d+)\.log$", p)
        if not m or os.path.getmtime(p) < W0:
            continue
        first = last = None
        act, comp = [], []
        with open(p, errors="replace") as f:
            for raw in f:
                t = iso(raw[:24])
                if t is None:
                    continue
                first = t if first is None else first
                last = t
                if re.search(r"rewind|Shell comma|Model provider request|api_compaction|tool_handlers", raw):
                    act.append(t)
                if "Persisted compaction" in raw:
                    comp.append(t)
        if first is None:
            continue
        pid = int(m.group(2))
        alive = os.path.exists(f"/proc/{pid}") and "copilot" in open(f"/proc/{pid}/cmdline", errors="replace").read() \
            if os.path.exists(f"/proc/{pid}/cmdline") else False
        cp_procs.append({"first": first, "last": last, "act": act, "comp": comp, "alive": alive, "pid": pid, "used": False})
    # delegates
    for dl in delegates:
        drepo, dpub = repo_of_path(dl.get("dir"), public)
        rlabel = safe_repo(drepo, public) if drepo else None
        title = f"{dl['engine']} {dl['kind']}" + (f" ({rlabel})" if rlabel else "")
        rec_sid = next((sid for sid, r in records.items() if dl["id"] and dl["id"] in (r.get("launch_dir") or "")), None)
        for cp in cp_procs:
            if dl["engine"] == "copilot" and abs(cp["first"] - dl["start"]) < 20 and abs(cp["last"] - dl["end"]) < 20:
                cp["used"] = True
        rec = records.get(rec_sid, {})
        ok = dl["status"] == "ok"
        ev = [(dl["start"], "prompt", "brief"), (dl["end"], "done" if ok else "error", f"delegate {dl['status']}")]
        paint = [(dl["start"], dl["end"], "working" if ok else "error", f"delegate {dl['kind']}")]
        account = (rec.get("account") or {}).get("label") or ("Google AI Pro" if dl["engine"] == "agy" else "Copilot")
        coarse_agent(rec_sid or f"delegate:{dl['id']}", title, dl["engine"], account, rlabel,
                     rec.get("voice") if rec else None, dl["start"], dl["end"], paint, ev)
        if rec_sid:
            used_records.add(rec_sid)
        ST[f"delegate_{dl['engine']}"] += 1
    ST["delegates_refused_dropped"] = refused
    # other agy / copilot fleet records (interactive free-engine sessions)
    for sid, r in records.items():
        if sid in used_records or r.get("engine") == "claude":
            continue
        start = float(r.get("started_at") or 0)
        end = float((r.get("ended") or {}).get("at") or 0) or None
        pid = (r.get("claude") or {}).get("pid")
        alive = bool(pid) and os.path.exists(f"/proc/{pid}")
        life1 = end or (W1 if alive else float(r.get("state_at") or start))
        if life1 < W0 or start > W1:
            continue
        last_turn = float(r.get("turns_at") or r.get("turn_at") or start)
        paint = [(start, last_turn, "working", "turns (coarse)")]
        ev = [(start, "prompt", "brief"), (last_turn, "reply", f"last of {r.get('turns') or 0} turns")]
        if r.get("state") == "done" and r.get("state_at"):
            paint.append((float(r["state_at"]), life1, "done", "reported done"))
            ev.append((float(r["state_at"]), "done", "reported done"))
        rname = (r.get("where") or {}).get("repo")
        title = r.get("name") if rname in public and r.get("name") else f"{r.get('engine')} session"
        if (r.get("where") or {}).get("worktree") and rname in public:
            title = (r["where"] or {}).get("worktree")
        coarse_agent(sid, title, r.get("engine") or "agy", (r.get("account") or {}).get("label"),
                     safe_repo(rname, public), r.get("voice"), start, life1, paint, ev)
        ST[f"record_{r.get('engine')}"] += 1
    # Copilot interactive workers: long processes no delegate call explains
    for cp in sorted(cp_procs, key=lambda c: c["first"]):
        if cp["used"]:
            continue
        dur = cp["last"] - cp["first"]
        if dur < 300:
            ST["copilot_short_runs_dropped"] += 1
            continue
        life1 = W1 if cp["alive"] else cp["last"]
        paint, run0, prev = [], None, None
        for t in cp["act"]:
            if run0 is None:
                run0 = prev = t
            elif t - prev > 300:
                paint.append((run0, prev + 60, "working", "activity in log"))
                run0 = t
            prev = t
        if run0 is not None:
            paint.append((run0, prev + 60, "working", "activity in log"))
        ev = [(cp["first"], "prompt", "brief")] + [(t, "compaction", "compaction") for t in cp["comp"]]
        coarse_agent(f"copilot-pid:{cp['pid']}", "copilot write-lane worker", "copilot", "Copilot", None, None,
                     cp["first"], life1, paint, ev)
        ST["copilot_workers"] += 1

    # ---- reviews: open non-draft PRs over the window
    reviews = []
    if not a.no_gh:
        try:
            def gh(*args):
                out = subprocess.run(["gh", "search", "prs", "--owner", a.gh_owner, "--limit", "1000",
                                      "--json", "number,repository,createdAt,closedAt,isDraft,state", *args],
                                     capture_output=True, text=True, timeout=60, check=True).stdout
                return json.loads(out)
            day0 = dt.datetime.fromtimestamp(W0, dt.timezone.utc).date().isoformat()
            prs = gh("--state", "open") + gh("--closed", f">={day0}")
            pts = []
            base = 0
            for pr in prs:
                if pr.get("isDraft"):
                    continue
                c = iso(pr.get("createdAt"))
                x = iso(pr.get("closedAt")) if pr.get("state") != "open" else None
                if c is None or c > W1 or (x is not None and x < W0):
                    continue
                if c <= W0:
                    base += 1
                else:
                    pts.append((c, 1))
                if x is not None and x <= W1:
                    pts.append((x, -1))
            n = base
            reviews.append([int(W0), n])
            for t, dlt in sorted(pts):
                n += dlt
                reviews.append([int(round(t)), n])
            ST["review_prs_counted"] = len({(p["repository"]["name"], p["number"]) for p in prs})
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            gaps.append("gh not available: reviews left empty")

    # ---- cross-check against the day ledger
    led_out = collections.Counter()
    for sid, days in ledger_tel.items():
        for day, tel in days.items():
            led_out[sid] += (tel.get("tokens") or {}).get("output") or 0
    missing = [sid for sid in ledger_tel if sid not in sessions and any(
        (tel.get("updated_at") or 0) >= W0 for tel in ledger_tel[sid].values())]
    ST["ledger_sessions_without_transcript"] = len(missing)

    gaps += [
        "agy and Copilot keep no Claude transcript: their segments are coarse (delegate log, fleet record, Copilot process log)",
        "heavy.sh and flock do not log when the lock is acquired: wait ends are inferred from the previous holder's end",
        f"{ST['heavy_background_dropped']} heavy commands ran in the background: hold end unknown, dropped",
        f"{unknown_release} explicit lock waits had no recorded holder: wait shown as the whole call, no hold",
        "a hold is the whole tool call that ran a locked command (an upper bound: the call may also run setup or "
        "several locked commands in turn)",
        f"{contradictions} holds overlap another agent's hold with no visible wait; kept as recorded",
        f"lock waits: {ST['lock_wait_timeouts']} flock timeouts seen in output, {ST['lock_wait_timeouts_inferred']} "
        f"silent flock timeouts and {ST['lock_waits_inferred']} waits inferred from one holder at a time",
        "holds by agy/Copilot sessions and by commands outside Claude transcripts are not visible",
        "waiting_you is a heuristic: the turn used AskUserQuestion, or its last text paragraph has a question mark",
        "free-engine interactive sessions show one working block from start to last turn; idle gaps inside are unknown",
        f"{ST['copilot_short_runs_dropped']} short Copilot processes (under 5 min) matched no delegate call and were dropped",
        f"{refused} delegate calls were refused before running and were dropped",
        "reviews counts open non-draft PRs in the owner's repos (gh search), not their review state",
        "closed sessions whose fleet record is gone have no character pick unless a day ledger kept it",
        "activity is empty for coarse agents; Claude activity includes subagent tool calls and tokens",
    ]
    if missing:
        gaps.append(f"{len(missing)} ledger sessions in the window had no transcript on this machine")

    agents.sort(key=lambda g: (g["role"] != "orchestrator", g["segments"][0]["start"] if g["segments"] else 0))
    lock_waits = [{"start": int(round(max(w["start"], W0))), "end": int(round(min(w["end"], W1))), "agent_id": w["agent_id"]}
                  for w in waits if w["end"] >= W0 and w["start"] <= W1]
    lock_holds = [{"start": int(round(max(h["start"], W0))), "end": int(round(min(h["end"], W1))), "agent_id": h["agent_id"],
                   "target": h["target"]} for h in out_holds if h["end"] >= W0 and h["start"] <= W1]
    out = {
        "window": {"start": int(W0), "end": int(W1), "tz": "America/New_York", "generated_at": int(now)},
        "agents": agents,
        "lock": {"holds": sorted(lock_holds, key=lambda x: x["start"]), "waits": sorted(lock_waits, key=lambda x: x["start"])},
        "reviews": reviews,
        "gaps": gaps,
    }
    write_private(a.out, out)
    ST["agents"] = len(agents)
    ST["lock_holds"] = len(lock_holds)
    ST["lock_waits"] = len(lock_waits)
    ST["bytes"] = os.path.getsize(a.out)
    # output tokens on the window's last ledger day: transcript (main thread + subagents) vs ledger
    day = dt.date.fromtimestamp(W1).isoformat()
    midnight = dt.datetime.combine(dt.date.fromtimestamp(W1), dt.time()).timestamp()
    for sid, days in ledger_tel.items():
        if sid in sessions and day in days:
            mine = sum(v for t, v in sessions[sid].msg_out.values() if t >= midnight)
            led = (days[day].get("tokens") or {}).get("output") or 0
            print(f"tokcheck {sid[:8]} {day}: transcript={mine} ledger={led}", file=sys.stderr)
    for k in sorted(ST):
        print(f"{k}: {ST[k]}", file=sys.stderr)


if __name__ == "__main__":
    main()
