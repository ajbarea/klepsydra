"""What the wall, phone and rooms browser suites share in CI (#659).

The wall suite is cut into parts by measured time, so CI runs them side by side
(`test_wall_browser.py --part 2/6`). A part takes whole cases, by name, from the list
in the suite's own main(); scripts/wall-case-seconds.json only weighs them, so a case with no
time yet still runs, in exactly one part. A failed check says so on the pull request
and leaves a picture of every open page in $KLEPSYDRA_FAIL_SHOTS.

    python3 -I scripts/browser_suite.py seconds LOG... > scripts/wall-case-seconds.json

writes the times again from the logs of a whole run's parts.
"""

import json
import os
import pathlib
import re
import statistics
import sys

# Chromium can refuse a page's first screenshot ("Unable to capture screenshot") while a feature
# Playwright turns on is on; this turns it off (microsoft/playwright#44327, their workaround).
os.environ.setdefault("PLAYWRIGHT_LEGACY_SCREENSHOT", "1")

SECONDS = pathlib.Path(__file__).resolve().parent / "wall-case-seconds.json"
SHOTS_KEPT = 60  # a broken page fails hundreds of checks; the first pictures say why


def split(names, parts, seconds):
    """`names` in `parts` lists of about equal time: the longest first, each to the lightest list.
    A name with no time weighs the median. Every list keeps the order of `names`."""
    usual = statistics.median(seconds.values()) if seconds else 1.0
    cost = {n: seconds.get(n, usual) for n in names}
    lists, load = [set() for _ in range(parts)], [0.0] * parts
    for n in sorted(cost, key=lambda n: (-cost[n], n)):
        i = load.index(min(load))
        lists[i].add(n)
        load[i] += cost[n]
    return [[n for n in names if n in part] for part in lists]


def chosen(names, argv, seconds=None):
    """The cases `argv` asks for: all, the ones named, or `--part K/N`. An argument that names no
    case, or no part, ends the run with exit 2: it must never pass by running nothing."""
    if len(set(names)) != len(names):
        raise SystemExit("two cases share a name, so a part cannot tell them apart")
    if not argv:
        return list(names)
    if argv[0] == "--part":
        m = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", argv[1]) if len(argv) == 2 else None
        if not m or int(m[1]) > int(m[2]):
            print(f"--part takes K/N, as 2/6; got {argv[1:]}", file=sys.stderr)
            raise SystemExit(2)
        return split(names, int(m[2]), json.loads(SECONDS.read_text()) if seconds is None else seconds)[int(m[1]) - 1]
    unknown = [a for a in argv if a not in names]
    if unknown:
        print(f"no such case: {' '.join(unknown)}", file=sys.stderr)
        raise SystemExit(2)
    return [n for n in names if n in argv]


_shots = 0


def failed(browser, what, got):
    """A check failed: an annotation on GitHub, and a picture of each open page where asked for."""
    global _shots
    if os.environ.get("GITHUB_ACTIONS") == "true":
        text = f"{what}: {got}"[:900].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error title=Browser check failed::{text}")
    folder = os.environ.get("KLEPSYDRA_FAIL_SHOTS")
    if not folder or browser is None:
        return
    pathlib.Path(folder).mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", what).strip("-")[:90]
    for page in [p for ctx in browser.contexts for p in ctx.pages if not p.is_closed()]:
        if _shots >= SHOTS_KEPT:
            return
        _shots += 1
        try:
            page.screenshot(path=str(pathlib.Path(folder) / f"{_shots:02}-{slug}.png"), timeout=5000)
        except Exception as exc:  # the picture is a help, the failure is already counted
            print(f"  no picture of {what}: {(str(exc).splitlines() or [type(exc).__name__])[0]}", file=sys.stderr)


def verdict(passed, failed):
    """A suite's last line and its exit code: red when a check failed, and when none ran at all."""
    print(f"{passed} passed, {failed} failed")
    if not passed and not failed:
        print("no check ran, so nothing was tested", file=sys.stderr)
    return 0 if passed and not failed else 1


def main(argv):
    if len(argv) < 2 or argv[0] != "seconds":
        print(__doc__, file=sys.stderr)
        return 2
    took = {}
    for log in argv[1:]:
        for name, s in re.findall(r"case (\w+) took ([\d.]+) s\b", pathlib.Path(log).read_text(errors="replace")):
            took.setdefault(name, []).append(float(s))
    if not took:
        print("no case times in these logs", file=sys.stderr)
        return 1
    print(json.dumps({n: round(statistics.median(s), 1) for n, s in sorted(took.items())}, indent=0))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
