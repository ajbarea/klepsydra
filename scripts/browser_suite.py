"""What the wall, phone, rooms and games browser suites share in CI (#659).

The wall, rooms and games suites are cut into parts by measured time, so CI runs them side by side
(`test_wall_browser.py --part 2/6`). A part takes whole cases, by name, from the list
in the suite's own main() (rooms: PARTS, games: CASES); scripts/wall-case-seconds.json and its like for rooms and games
only weigh them, so a case with no time yet still runs, in exactly one part. A failed check says so on the pull request
and leaves a picture of every open page in $KLEPSYDRA_FAIL_SHOTS.

    python3 -I scripts/browser_suite.py seconds LOG... > scripts/wall-case-seconds.json

writes the times again from the logs of a whole run's parts.
"""

import functools
import json
import os
import pathlib
import re
import statistics
import struct
import sys
import time
import traceback
import types
import zlib

# Chromium can refuse a page's first screenshot ("Unable to capture screenshot") while a feature
# Playwright turns on is on; this turns it off (microsoft/playwright#44327, their workaround).
os.environ.setdefault("PLAYWRIGHT_LEGACY_SCREENSHOT", "1")


def boxed():
    """Start this suite again in a box (fleet/tests/box.py), first thing: Chromium and Playwright each leave a
    folder in TMPDIR when they are stopped, and pages leave Chromium's own. All of it goes with the box."""
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "fleet/tests"))
    import box
    box.enter()


def times(suite):
    """The seconds each case of a suite that is cut into parts took, by name."""
    return json.loads((pathlib.Path(__file__).resolve().parent / f"{suite}-case-seconds.json").read_text())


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
        return split(names, int(m[2]), times("wall") if seconds is None else seconds)[int(m[1]) - 1]
    unknown = [a for a in argv if a not in names]
    if unknown:
        print(f"no such case: {' '.join(unknown)}", file=sys.stderr)
        raise SystemExit(2)
    return [n for n in names if n in argv]


# How long a wait of a browser suite goes on. It ends as soon as what it waits for holds, so this only says when to give
# up: long past what the slowest runner takes, and one number for all. A wait that runs out is a stall, or waits for a
# state that has passed; it says what it saw.
WAIT_MS = 60_000
ASK_MS = 5000  # for a page that has just let a wait run out: it may not answer at all


def late(ms, *kinds):
    """Hold back each step a test sends the browser by `ms`, as a busy runner does: every public method of `kinds`
    (Playwright's Page, Locator, Mouse ...) but those that send nothing. Playwright's slow_mo delays clicks and keys
    alone, and most steps read the page."""
    nothing = re.compile(r"_|on$|once$|remove_listener$|locator$|frame_locator$|get_by_|set_default_|is_closed$|expect_|filter$|nth$|or_$|and_$")

    def held(step):
        @functools.wraps(step)
        def after(*args, **kwargs):
            time.sleep(ms / 1000)
            return step(*args, **kwargs)
        return after

    for kind in kinds:
        for name, step in list(vars(kind).items()):
            if isinstance(step, types.FunctionType) and not nothing.match(name):
                setattr(kind, name, held(step))


def sides(expression):
    """The arguments of a page's condition and what it compares: "(n) => rows().length === n && open" is
    ("(n) => ", ["rows().length", "n", "open"]). Good enough to say what a wait saw, no parser: a function's body in
    braces has no sides, and a piece that is no expression of its own is left out when the page refuses it."""
    head = re.match(r"\s*(\((?:[^()]|\([^()]*\))*\)|[\w$]+)\s*=>\s*", expression)
    body, found, depth, at, start = expression[head.end():] if head else expression, [], 0, 0, 0
    if head and body.startswith("{"):
        return f"{head[1]} => ", []
    while at < len(body):
        c = body[at]
        if c in "'\"`":
            at += 1
            while at < len(body) and body[at] != c:
                at += 2 if body[at] == "\\" else 1
        depth += (c in "([{") - (c in ")]}")
        cut = depth == 0 and re.compile(r"&&|\|\||[!=]==?|=>|[<>]=?").match(body, at)
        if cut and cut[0] != "=>":
            found.append(body[start:at])
            at = start = cut.end()
        else:
            at += len(cut[0]) if cut else 1
    found.append(body[start:])
    literal = re.compile(r"""-?[\d._]+|true|false|null|undefined|'[^']*'|"[^"]*\"""")
    return f"{head[1]} => " if head else "() => ", [s.strip() for s in found if s.strip() and not literal.fullmatch(s.strip())]


def saw(ask, expression, arg):
    """What each side of a condition reads now, for a wait that gave up, and how many frames the page draws: a wait looks
    once a frame, so one that draws none misses even what has come. Asked by the clock (polling), not by frames."""
    head, parts = sides(expression)
    try:
        ask(WATCH, arg=None, polling=100, timeout=ASK_MS)
        time.sleep(1)
        said = [f"{ask(WATCHED, polling=100, timeout=ASK_MS).json_value()['frames']} frames drawn in a second"]
    except Exception:
        return "the page did not answer"
    for part in parts or [expression]:
        look = f"{head}({{ is: String(JSON.stringify({part}) ?? {part}).slice(0, 200) }})" if parts else f"(arg) => ({{ is: String(({expression})(arg)) }})"
        try:
            said.append(f"{part if parts else 'it'} = {ask(look, arg=arg, polling=100, timeout=ASK_MS).json_value()['is']}")
        except Exception as exc:
            if type(exc).__name__ == "TimeoutError":
                said.append("the page did not answer")
                break
    return "; ".join(said)


_ran_out = False


def forget_misses():
    """The waits from here on have the whole limit again: at a new case, and once a page was loaded anew."""
    global _ran_out
    _ran_out = False


def patient(page):
    """The page with the one limit on all it waits for; a condition that never holds says what it saw. Once one ran out,
    the rest of the case (to forget_misses) waits ASK_MS: a loop that goes on after each miss would outlast the suite's part."""
    page.set_default_timeout(WAIT_MS)
    ask = page.wait_for_function

    def wait_for_function(expression, **how):
        global _ran_out
        short = _ran_out and "timeout" not in how
        try:
            return ask(expression, **how, **({"timeout": ASK_MS} if short else {}))
        except Exception as exc:
            if type(exc).__name__ != "TimeoutError":
                raise
            _ran_out = True
            size = page.viewport_size
            at = f" in a window of {size['width']}x{size['height']}" if size else ""
            after = " An earlier wait of this case ran out, so this one was short." if short else ""
            raise type(exc)(f"{exc}{after} Waited for: {expression[:300]}{at}. Saw: {saw(ask, expression, how.get('arg'))}") from None

    page.wait_for_function = wait_for_function
    return page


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


# What lies over his art on his card, each in its own ink, as `ringed` looks for it: the words, and the icons beside them.
LEAD_WORDS = ".name, .epithet span, .task, .herald-name, .herald-cry, .herald-epithet, .repo, a.branch span, .browser-chip span, .ask .text > span, .reply, .error, .wrapup"
LEAD_ICONS = ".meta svg, .ask svg"


def lead_pictures(page):
    """The words and icons on the orchestrator's card and where they are, a picture of it as it is, and one of them alone."""
    card = page.locator(".card.orchestrator").bounding_box()
    top, end = max(card["y"], 0), min(card["y"] + card["height"], page.viewport_size["height"])  # a card held sideways may pass the screen
    clip = {"x": card["x"], "y": top, "width": card["width"], "height": end - top}
    texts = page.evaluate("""([q, left, top]) => { const c = document.querySelector('.card.orchestrator'), g = document.createElement('canvas').getContext('2d');
      const drawn = (e) => { const shape = e.querySelector('.shape'); g.fillStyle = shape ? getComputedStyle(shape).fill : getComputedStyle(e).color; g.fillRect(0, 0, 1, 1); return [...g.getImageData(0, 0, 1, 1).data].slice(0, 3); }; // whatever space the colour is written in
      return [...c.querySelectorAll(q)].filter((e) => e.checkVisibility({ opacityProperty: true }) && e.getBoundingClientRect().height > 4 && (e.matches('svg') || e.textContent.trim())).map((e) => { const r = e.getBoundingClientRect(); return {
        k: e.matches('svg') ? `${e.parentElement.className} icon` : e.className || e.parentElement.className, color: drawn(e), box: [r.left - left, r.top - top, r.right - left, r.bottom - top].map((v) => v * devicePixelRatio) }; }); }""", [f"{LEAD_WORDS}, {LEAD_ICONS}", card["x"], top])
    _, _, page_as_is = png_rgb(page.screenshot(clip=clip))
    mask = page.add_style_tag(content=f".card.orchestrator :is({LEAD_WORDS}, {LEAD_ICONS}) {{ color: #f0f !important; text-shadow: none !important; filter: none !important; }} .card.orchestrator .ask .shape {{ fill: #f0f !important; }} .card.orchestrator .look {{ visibility: hidden !important; }}")
    w, h, alone = png_rgb(page.screenshot(clip=clip))
    mask.evaluate("(s) => s.remove()")
    return texts, page_as_is, w, h, alone


def ringed(page):
    """The least contrast of each word and icon on the orchestrator's card against what touches it, his art behind it
    (test_wall_browser.py text_reads does it frame by frame for the nameplate): the letters are drawn alone to find them,
    then the pixels beside a wholly inked one are read in the page as it is."""
    where = f"[...document.querySelectorAll('.card.orchestrator, .card.orchestrator :is({LEAD_WORDS}, {LEAD_ICONS})')].map((e) => Object.values(e.getBoundingClientRect().toJSON()).join()).join()"
    page.evaluate("document.querySelector('.card.orchestrator').scrollIntoView({ block: 'center' })")
    for _ in range(5):  # two pictures of one page: taken again when it moved between them
        page.wait_for_timeout(200)
        was, (texts, page_as_is, w, h, alone) = page.evaluate(where), lead_pictures(page)
        if page.evaluate(where) == was:
            break
    least = {}
    for t in texts:
        # Two pixels wider than its box: a letter that ends on the box's edge (an underscore) would else be read as its own background.
        x0, y0, x1, y1 = (int(v) + d for v, d in zip(t["box"], (-2, -2, 2, 2)))
        ink = {(i, j): min(alone[j][i][0], alone[j][i][2]) - alone[j][i][1] for j in range(max(0, y0), min(h, y1)) for i in range(max(0, x0), min(w, x1))}
        ink = {p: v for p, v in ink.items() if v > 24}
        beside = {(i + di, j + dj) for (i, j), v in ink.items() if v > 224 for di in (-1, 0, 1) for dj in (-1, 0, 1)} - ink.keys()
        fore = luminance(t["color"])
        ratios = [(max(fore, back) + 0.05) / (min(fore, back) + 0.05) for i, j in beside if 0 <= i < w and 0 <= j < h for back in [luminance(page_as_is[j][i])]]
        least[t["k"]] = round(min(ratios), 2) if len(ratios) > 20 else None
    return least


def run_cases(run, cases, before=None):
    """Run each of `cases` (its name: a call with no arguments). Its name is printed first, so the log of a run that hangs
    ends in the case it was in, and then how long it took, for `seconds`. `before` comes ahead of each. One that raises, or that checks nothing, is a failed check, and those after it still run."""
    for name, case in cases.items():
        checked, began = run.passed + run.failed, time.monotonic()
        print(f"case {name} begins", flush=True)
        forget_misses()
        try:
            if before:
                before()
            case()
            if run.passed + run.failed == checked:
                run.check(False, f"{name} checks something", "no check ran")
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            run.check(False, f"{name} raised {type(exc).__name__}", str(exc))
        finally:
            print(f"case {name} took {time.monotonic() - began:.1f} s", flush=True)
            for page in [p for ctx in run.browser.contexts for p in ctx.pages if not p.is_closed()]:
                page.close()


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
        for name, s in re.findall(r"case ([\w-]+) took ([\d.]+) s\b", pathlib.Path(log).read_text(errors="replace")):
            took.setdefault(name, []).append(float(s))
    if not took:
        print("no case times in these logs", file=sys.stderr)
        return 1
    print(json.dumps({n: round(statistics.median(s), 1) for n, s in sorted(took.items())}, indent=0))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
