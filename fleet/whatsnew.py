#!/usr/bin/env python3
"""What changed in klepsydra, one plain line per merged pull request (#950).

    python3 whatsnew.py installed   # `fleet install`: record the commit, refresh the list
    python3 whatsnew.py stamp       # an app build: print "COMMIT TIME" to build in, refresh the list

klepsydra has two parts that are installed apart: the fleet (scripts and hooks,
by `fleet install`) and the app (built and installed on its own). Each says for
itself which commit of main it holds. The fleet's goes to installed.json here;
the app carries its own, compiled in from `stamp`. The wall works out from the
two what is really there, so either can run without the other.

Both files are in klepsydra's data folder:

  installed.json  the commit `fleet install` put in place, its time, when, and the one before it
  whatsnew.json   the last DAYS days of pull requests merged to main, newest first: number,
                  line, time, the parts it touches, and the face of the session that made it

A line comes from the pull request itself (plain_line), so there is no second
changelog. A pull request already listed is never asked for again. With GitHub
out of reach the line is the commit's subject, and the next run asks again.
"""

import html
import json
import logging
import logging.handlers
import os
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = Path(
    os.environ.get("FLEET_STATE") or Path.home() / ".local/state/fleet-orchestrator"
)
GH = os.environ.get("FLEET_GH", "gh")
DAYS = 30
BATCH = (
    40  # pull requests a query; GitHub allows 500,000 nodes, this asks for about 4,000
)
MAX_LINE = 180
MAX_BLOCK = 2_000  # the characters of a paragraph read for its line
GH_TIMEOUT_S = 60
SHA = 12  # the characters of a commit id the fleet hook's day log keeps

# Files that are no part of what runs.
TESTS = re.compile(r"(^|/)(tests?|fixtures|examples)/|(^|/)test_[^/]*$|\.test\.js$")
# The app's files, and the fleet's. The kourai cast is both: the hooks read a copy of it.
PARTS = {
    "app": re.compile(r"^(src|src-tauri)/|^package\.json$"),
    "fleet": re.compile(r"^(fleet|hooks|statusline)/|^src/fleet/themes/kourai\.json$"),
}


log = logging.getLogger("fleet::whatsnew")


def data_dir() -> Path:
    """The app's data folder, found as the "klepsydra dir" block in hooks/klepsydra-fleet.sh finds it."""
    env = os.environ
    if env.get("KLEPSYDRA_DIR"):
        return Path(env["KLEPSYDRA_DIR"])
    name = "dev.ajsoftworks.klepsydra"
    try:
        kernel = Path("/proc/sys/kernel/osrelease").read_text(encoding="utf-8")
    except OSError:
        kernel = ""
    if "microsoft" in kernel.lower():
        if env.get("USER"):
            return Path("/mnt/c/Users", env["USER"], "AppData/Local", name)
    else:
        data = env.get("XDG_DATA_HOME", "")
        if data.startswith("/"):
            return Path(data, name)
        if env.get("HOME", "").startswith("/"):
            return Path(env["HOME"], ".local/share", name)
    raise OSError("no KLEPSYDRA_DIR, and nothing here says where the app's data is")


class JsonLines(logging.Formatter):
    """The app log's line: ts, level, target, message, then the event's own fields."""

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname.replace("WARNING", "WARN"),
            "target": record.name,
            "message": record.getMessage(),
        }
        line |= getattr(record, "fields", {})
        return json.dumps(line)


def setup_log() -> None:
    term = logging.StreamHandler(sys.stderr)
    term.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(term)
    log.setLevel(logging.INFO)
    folder = STATE / "log"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            folder / "whatsnew.log", maxBytes=1 << 20, backupCount=1
        )
    except OSError as e:
        event(logging.WARNING, f"no log file: {e}")
        return
    handler.setFormatter(JsonLines())
    log.addHandler(handler)


def event(level: int, message: str, **fields: object) -> None:
    log.log(level, message, extra={"fields": fields})


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


def main_tip(repo: Path) -> str:
    """The newest commit of main known here; HEAD in a clone with no origin/main."""
    try:
        return git(repo, "rev-parse", "--verify", "-q", "origin/main^{commit}").strip()
    except subprocess.CalledProcessError:
        return "HEAD"


def held(repo: Path) -> tuple[str, int]:
    """The commit of main this checkout holds, and its time: a branch holds the one it left main at."""
    base = git(repo, "merge-base", "HEAD", main_tip(repo)).strip()
    return base, int(git(repo, "show", "-s", "--format=%ct", base))


def merged(repo: Path) -> list[dict]:
    """The pull requests merged to main in the last DAYS days, newest first, from git alone."""
    out = git(
        repo,
        "log",
        "--first-parent",
        "--diff-merges=first-parent",
        f"--since={DAYS} days ago",
        "--name-only",
        "--format=%x1e%ct%x1f%s",
        main_tip(repo),
    )
    rows = []
    for entry in out.split("\x1e")[1:]:
        head, _, files = entry.partition("\n")
        at, _, subject = head.partition("\x1f")
        number = re.search(r"\(#(\d+)\)$", subject)
        if number:
            rows.append(
                {
                    "pr": int(number[1]),
                    "at": int(at),
                    "subject": subject,
                    "parts": parts_of(files.split("\n")),
                }
            )
    return rows


def parts_of(files: list[str]) -> list[str]:
    real = [f for f in files if f and not TESTS.search(f)]
    return [p for p, own in PARTS.items() if any(own.search(f) for f in real)]


# --- the line --------------------------------------------------------------------------


def words(md: str) -> str:
    """Markdown as plain words."""
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)
    md = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md)
    # Tags, but not a comparison or what stands in backticks.
    parts = re.split(r"(`[^`]*`)", md)
    md = "".join(
        p if i % 2 else re.sub(r"</?[A-Za-z][^<>]*>", "", p)
        for i, p in enumerate(parts)
    )
    md = re.sub(r"\*\*|__|`", "", md)
    md = re.sub(r"\s+", " ", md)
    ref = r"[\w./-]*#\d+"
    md = re.sub(rf" ?\({ref}(?:(?:, ?| ){ref})*\)", "", md)
    return html.unescape(re.sub(r" ([,;])", r"\1", md)).strip()


def sentences(text: str) -> list[str]:
    """TEXT's sentences; "e.g.", "i.e.", "vs.", "cf.", "U.S." and the "No." of a number end none."""
    return re.split(
        r"(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bvs\.)(?<!\bcf\.)(?<!\b[A-Z]\.[A-Z]\.)(?<=[.!?])(?!(?<=\bNo\.)\s+\d)\s+(?=[\"'“(]?[A-Z0-9])",
        text,
    )


def tidy(line: str) -> str:
    """A line as the list shows it: a capital first, no full stop, cut at a word."""
    line = line.strip().rstrip(".:").strip()
    line = line[:1].upper() + line[1:]
    if len(line) > MAX_LINE:
        line = line[: MAX_LINE - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"
    return line


LABEL = re.compile(
    r"^(?:#+\s*([^\n]+?)\s*#*(?:\n+|$)|\*\*([^*\n]+?)[.:]?\*\*[.:]?[ \t]*\n?)"
)
WHAT = re.compile(r"^what( changed| changes)?$", re.I)
# A sentence that leans on the one before it says nothing alone.
LEANS = re.compile(
    r"^(It|Its|They|Their|This|That|These|Those|Now|Then|Here|There|Both|Each|So|But|And|Also|Before|Since|Until)\b"
)


def visible(body: str) -> str:
    """BODY's short top as GitHub shows it: no HTML comment (one left open hides the
    rest), and nothing from the first folded section on. What stands in backticks is text."""
    held = "\x00"  # a "<" in backticks, until the cuts are made
    md = re.sub(r"`[^`\n]*`", lambda m: m[0].replace("<", held), body)
    md = re.sub(r"<!---?>", "", md)  # a whole comment, though empty
    kept, _, rest = md.partition("<!--")
    while rest:
        more, _, rest = rest.partition("-->")[2].partition("<!--")
        kept += more
    return kept.partition("<details")[0].replace(held, "<")


def prose(block: str) -> str:
    """A block's words; none for a table, a list, code, a quote or a picture."""
    return (
        "" if re.match(r"\s*(\||[-*+] |\d+[.)] |```|>|!\[|<)", block) else words(block)
    )


def plain_line(title: str, body: str) -> str:
    """What the pull request did, in one line, from its own short top.

    Its What sentence; with none, a sentence of its opening that says how
    things are now; else its title, without the commit prefix."""
    top = visible(body.replace("\r\n", "\n"))
    what, opening = "", []
    label = ""
    for block in re.split(r"\n\s*\n", top):
        block = block.strip()[:MAX_BLOCK]
        found = LABEL.match(block)
        if found:
            label = (found[1] or found[2]).strip(" .:")
            block = block[found.end() :]
        text = prose(block)
        if not text:
            continue
        if WHAT.match(label):
            what = what or sentences(text)[0]
        elif not label:
            opening += sentences(text)
    if what and not LEANS.match(what):
        return tidy(what)
    for s in opening:
        if re.search(r"\b(now|no longer)\b", s, re.I) and not LEANS.match(s):
            return tidy(s)
    return tidy(re.sub(r"^[a-z][\w-]*(\([^)]*\))*!?:\s+", "", words(title)))


def dependencies(title: str, author: str) -> bool:
    """Whether a pull request only moves dependencies."""
    return author.startswith("dependabot") or bool(
        re.match(r"^\w+\(deps[^)]*\)", title)
    )


# --- GitHub ------------------------------------------------------------------------------


def slug(repo: Path) -> str:
    """OWNER/NAME of origin on GitHub, or "" for any other remote."""
    try:
        url = git(repo, "remote", "get-url", "origin").strip()
    except subprocess.CalledProcessError:
        return ""
    m = re.search(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url)
    return f"{m[1]}/{m[2]}" if m else ""


def ask_batch(name: str, numbers: list[int]) -> dict[int, dict]:
    """What GitHub says of NUMBERS; {} for one that is no pull request (a commit may
    end in an issue's number), and nothing for one it did not answer for."""
    owner, _, repo = name.partition("/")
    fields = "title body author{login} commits(first:100){nodes{commit{oid}}}"
    each = " ".join(f"p{n}:pullRequest(number:{n}){{{fields}}}" for n in numbers)
    query = f"query($o:String!,$r:String!){{repository(owner:$o,name:$r){{{each}}}}}"
    try:
        done = subprocess.run(
            [GH, "api", "graphql", "-f", f"query={query}"]
            + ["-f", f"o={owner}", "-f", f"r={repo}"],
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT_S,
        )
        # One number that is no pull request makes gh exit 1, with the others' answers printed.
        try:
            said = json.loads(done.stdout)
            got = said["data"]["repository"].items()
        except (ValueError, KeyError, TypeError, AttributeError):
            done.check_returncode()
            raise
        absent = {
            e["path"][-1]
            for e in said.get("errors") or []
            if e.get("type") == "NOT_FOUND" and e.get("path")
        }
        return {int(k[1:]): v or {} for k, v in got if v or k in absent}
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as e:
        event(
            logging.WARNING,
            "pull requests not read; their lines are the commit subjects until the next run",
            prs=len(numbers),
            error=f"{type(e).__name__}: {getattr(e, 'stderr', None) or e}"[:300],
        )
        return {}


def ask_github(name: str, numbers: list[int]) -> dict[int, dict]:
    """Title, body, author and commit ids of pull requests NUMBERS, those that came."""
    batches = [numbers[i : i + BATCH] for i in range(0, len(numbers), BATCH)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        return {
            n: pr
            for got in pool.map(lambda b: ask_batch(name, b), batches)
            for n, pr in got.items()
        }


# --- who made it --------------------------------------------------------------------------


def makers(history: Path) -> dict[str, str]:
    """Commit id (its first SHA characters) to the face of the session that made it, from the day logs."""
    by_session: dict[str, str] = {}
    session: dict[str, str] = {}
    for path in sorted(history.glob("*.jsonl")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if '"commit"' not in line and '"who"' not in line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict) or not isinstance(r.get("sid"), str):
                continue
            if r.get("k") == "who" and isinstance(r.get("face"), str):
                by_session[r["sid"]] = r["face"]
            elif r.get("e") == "commit" and isinstance(r.get("sha"), str):
                session[r["sha"][:SHA]] = r["sid"]
    return {sha: by_session[sid] for sha, sid in session.items() if sid in by_session}


def maker(commits: list[str], faces: dict[str, str]) -> str | None:
    """The face behind most of COMMITS; a tie goes to the later one."""
    known = [faces[c[:SHA]] for c in commits if c[:SHA] in faces]
    if not known:
        return None
    count = Counter(known)
    return max(reversed(known), key=count.__getitem__)


# --- the files ----------------------------------------------------------------------------


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def read(path: Path) -> dict:
    try:
        v = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return v if isinstance(v, dict) else {}


def listed(path: Path, name: str) -> dict[int, dict]:
    """The changes of repository NAME in the list at PATH that GitHub answered for, by number."""
    old = read(path)
    changes = old.get("changes")
    if old.get("repo") != name or not isinstance(changes, list):
        return {}
    kinds = {"pr": int, "at": int, "line": str, "parts": list, "deps": bool}
    return {
        c["pr"]: c
        for c in changes
        if isinstance(c, dict)
        and c.get("asked") is True
        and all(isinstance(c.get(k), kind) for k, kind in kinds.items())
        and isinstance(c.get("face"), str | None)
    }


def refresh(repo: Path, folder: Path, now: int) -> dict:
    """Write whatsnew.json for main as this checkout knows it."""
    path = folder / "whatsnew.json"
    name = slug(repo)
    known = listed(path, name)
    rows = merged(repo)
    missing = [r["pr"] for r in rows if r["pr"] not in known]
    got = ask_github(name, missing) if missing and name else {}
    faces = makers(folder / "history") if got else {}
    changes = []
    for r in rows:
        if r["pr"] in known:
            changes.append(known[r["pr"]])
            continue
        pr = got.get(r["pr"])
        title = pr["title"] if pr else r["subject"]
        author = ((pr or {}).get("author") or {}).get("login") or ""
        nodes = pr["commits"]["nodes"] if pr else []
        changes.append(
            {
                "pr": r["pr"],
                "at": r["at"],
                "line": plain_line(title, (pr or {}).get("body") or ""),
                "parts": r["parts"],
                "deps": dependencies(title, author),
                "face": maker([n["commit"]["oid"] for n in nodes], faces),
                "asked": r["pr"] in got,
            }
        )
    # Read again: an install and a build at once each keep what the other was told, and a
    # clone that has not fetched lately takes nothing newer away.
    known = listed(path, name)
    changes = [c if c["asked"] else known.get(c["pr"], c) for c in changes]
    here = {c["pr"] for c in changes}
    tip = max((c["at"] for c in changes), default=now - DAYS * 86400)
    changes += [c for pr, c in known.items() if pr not in here and tip < c["at"] <= now]
    changes.sort(key=lambda c: -c["at"])
    data = {"v": 1, "repo": name, "written_at": now, "changes": changes}
    write_json(path, data)
    event(
        logging.INFO,
        "what's new written",
        listed=len(changes),
        read=len(got),
        unread=len(missing) - len(got),
    )
    return data


def record(repo: Path, folder: Path, now: int) -> dict:
    """Write installed.json: the commit in place now, and the last different one before it."""
    commit, at = held(repo)
    path = folder / "installed.json"
    last = read(path).get("fleet")
    last = last if isinstance(last, dict) else None
    same = last and last.get("commit") == commit
    if last and not same:
        last = {k: last.get(k) for k in ("commit", "committed_at", "installed_at")}
    fleet = {
        "commit": commit,
        "committed_at": at,
        "installed_at": now,
        "previous": last.get("previous") if last and same else last,
    }
    write_json(path, {"v": 1, "fleet": fleet})
    event(logging.INFO, "install recorded", commit=commit[:SHA], committed_at=at)
    return fleet


def main(argv: list[str]) -> int:
    if argv not in (["installed"], ["stamp"]):
        print("usage: whatsnew.py installed | stamp", file=sys.stderr)
        return 2
    setup_log()
    repo = Path(os.environ.get("WHATSNEW_REPO") or HERE.parent)
    now = int(time.time())
    try:
        # First, and whatever follows: a list that cannot be written costs a build no stamp.
        if argv == ["stamp"]:
            print(*held(repo), flush=True)
        folder = data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        if argv == ["installed"]:
            record(repo, folder, now)
        refresh(repo, folder, now)
    except (
        Exception
    ) as e:  # said in the log and by the exit code; an install or a build goes on
        event(
            logging.ERROR,
            "what's new not written",
            error=f"{type(e).__name__}: {getattr(e, 'stderr', None) or e}"[:300],
        )
        return 0 if argv == ["stamp"] else 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
