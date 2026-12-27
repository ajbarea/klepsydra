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
import struct
import sys
import traceback
import zlib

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

# Counts the frames the page draws, and those in which the element of an id has moved. Playwright's own polling runs
# both, and Python times the seconds between them, so neither needs the page's clock or its frames.
WATCH = """(sel) => {
  const box = () => { const r = sel && document.querySelector(sel)?.getBoundingClientRect(); return r ? [r.x, r.y, r.width, r.height].map((v) => Math.round(v * 10) / 10) : null; };
  const w = window.__watch = { frames: 0, moved: 0, first: box(), last: box(), own: !/native code/.test(requestAnimationFrame) };
  const step = () => {
    if (window.__watch !== w) return;
    const now = box(); w.frames++; w.moved += String(now) !== String(w.last); w.last = now; requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
  return true;
}"""
WATCHED = "() => { const w = window.__watch; delete window.__watch; return w; }"


# The app's tooltip (tips.js) as it stands: the element it speaks for (its id, else its value or first class), its words,
# its key and its box; None while none shows.
TIP = """() => { const b = document.querySelector('.tip-box:popover-open'), f = document.querySelector('[data-tip-on]'); if (!b || !f || getComputedStyle(b).visibility !== 'visible') return null;
  const r = b.getBoundingClientRect(), k = b.querySelector('kbd'), all = document.createRange(); all.selectNodeContents(b); const w = all.getBoundingClientRect();
  return { of: f.id || f.dataset.value || f.classList[0], says: b.querySelector('span').innerText, key: k.checkVisibility() ? k.textContent : null, box: [r.left, r.top, r.right, r.bottom], whole: r.left >= 0 && r.top >= 0 && r.right <= document.documentElement.clientWidth && r.bottom <= innerHeight && w.left >= r.left && w.right <= r.right && w.top >= r.top && w.bottom <= r.bottom }; }"""


def tip(page, sel):
    """Rest the pointer on `sel` until its tooltip shows; what it is (TIP)."""
    page.hover(sel)
    page.wait_for_function("(sel) => document.querySelector(sel).matches('[data-tip-on]')", arg=sel)
    return page.evaluate(TIP)


def slid_in(page, drawer):
    """Wait for the side drawer of id `drawer` to stand still: aimed at while it slides in, a press lands 48 px beside its edge."""
    page.wait_for_function("(id) => document.getElementById(id).getAnimations().length === 0", arg=drawer)


def grip(page, drawer, down=250):
    """Where to take hold of the edge of the side drawer of id `drawer`, `down` px from its top, once it stands still."""
    slid_in(page, drawer)
    box = page.locator(f"#{drawer} .side-grip").bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + down


def expand(page, drawer):
    """Press the full screen button of the side drawer of id `drawer` as a pointer does: it shows once its edge is pointed at."""
    slid_in(page, drawer)
    if page.get_attribute(f"#{drawer} .side-expand", "aria-pressed") == "false":
        page.hover(f"#{drawer} .side-edge", position={"x": 9, "y": 200})
    page.click(f"#{drawer} .side-expand")


def never_still(page, got):
    """What the page did in two seconds, when `got` is Playwright's word that an element was found and never seen at
    rest (the same place in two frames running); None for any other failure, a covered or disabled element included."""
    last = re.split(r"waiting for element to be visible(?:, enabled)? and stable", str(got))[1:][-1:]
    if not last or last[0].strip(" \n") and "element is not stable" not in last[0]:
        return None
    found = re.search(r'waiting for locator\("(#[\w-]+)"\)\n', str(got))
    sel = found and found[1]
    try:
        page.wait_for_function(WATCH, arg=sel, polling=100, timeout=5000)
        page.wait_for_timeout(2000)
        w = page.wait_for_function(WATCHED, polling=100, timeout=5000).json_value()
    except Exception as exc:  # a help, as the picture is
        return f"{page.url} could not be watched: {(str(exc).splitlines() or [type(exc).__name__])[0]}"
    said = f"{page.url} drew {w['frames']} frames in 2 s"
    if w["own"]:
        return f"{said}, by a requestAnimationFrame that the case replaced: that says nothing of the page's own drawing"
    if w["frames"] < 2:
        return f"{said}, and nothing is seen at rest without two: its drawing waits, perhaps behind another page's"
    if w["first"] and w["last"]:
        said += f"; {sel} moved in {w['moved']} of them, from {w['first']} to {w['last']} (x, y, width, height)" if w["moved"] else f"; {sel} did not move in them"
    return said


def asked_at():
    """The check under way: its suite's file, line and function (the case's own, when main() reports that it raised), or
    None outside a suite."""
    def place(frame, line):
        name = pathlib.Path(frame.f_code.co_filename).name
        return re.fullmatch(r"test_\w+_browser\.py", name) and frame.f_code.co_name != "check" and (f"scripts/{name}", line, frame.f_code.co_name)
    at = next((p for f, line in traceback.walk_stack(sys._getframe()) if (p := place(f, line))), None)
    if at and at[2] == "main":
        raised = [p for f, line in traceback.walk_tb(sys.exc_info()[2]) if (p := place(f, line)) and p[2] != "main"]
        at = raised[0] if raised else at
    return at


def failed(browser, what, got):
    """A check failed: an annotation on GitHub, and a picture of each open page where asked for."""
    global _shots
    for page in [p for ctx in browser.contexts for p in ctx.pages if not p.is_closed()] if browser else []:
        if why := never_still(page, got):
            print(f"  {why}")
            got = f"{got} ({why})"
    at = asked_at()
    if at:
        print(f"  at {at[0]}:{at[1]} in {at[2]}")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        text = f"{what}: {got}"
        text = (text if len(text) <= 900 else f"{text[:600]} ... {text[-300:]}").replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error {f'file={at[0]},line={at[1]},' if at else ''}title=Browser check failed{f' in {at[2]}' if at else ''}::{text}")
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


def png_rgb(png):
    """A truecolour PNG (a page screenshot) as (width, height, rows of [r, g, b] lists)."""
    at, data, head = 8, b"", None
    while at < len(png):
        size, tag = struct.unpack(">I4s", png[at : at + 8])
        body = png[at + 8 : at + 8 + size]
        if tag == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif tag == b"IDAT":
            data += body
        at += 12 + size
    w, h, depth, kind = head[0], head[1], head[2], head[3]
    assert depth == 8 and kind in (2, 6), head
    n = 3 if kind == 2 else 4
    raw, stride, rows, prev = zlib.decompress(data), w * n, [], bytearray(w * n)
    for y in range(h):
        f, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - n] if i >= n else 0
            b, c = prev[i], prev[i - n] if i >= n else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append([list(line[x * n : x * n + 3]) for x in range(w)])
        prev = line
    return w, h, rows


def luminance(rgb):
    """WCAG 2.2 relative luminance of an sRGB colour."""
    lin = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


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
