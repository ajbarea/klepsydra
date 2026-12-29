"""The wall in a real browser: its fit, and Auto's density as things change.

Maximised on a 1920x1080 screen the wall's content is about 1920x1000, and
snapped to half the screen about 945x1000 (the taskbar, title bar and frame
take the rest). In Auto, sixteen demo cards fit the first and seven the
second, compact, in four and two columns, with no vertical scrollbar. An MCP ask cut short loses its middle, never the tool's
own name. Comfortable holds the orchestrator's row and two full cards at half the screen
and eight maximised, and Auto keeps it there. Auto never leaves a comfortable wall scrolling: not when a
card grows, not at an exact fit, not where the comfortable bar is taller than
the compact one. A note on a compact card never covers its exchange. The ledger line and
chip fit the compact foot slot, and the ledger drawer opens, closes and gives
focus back. Ending a session: the card's menu, the confirm dialog and the 5 s
undo window run against a stubbed `window.__TAURI__` that records every invoke,
and only the full deliberate path sends end_session, not a single click or key
or any shorter run of them. Wrapping up: the confirm's groups, each card's line
in both densities, the bar's count, Stop wrap-up and Safe to restart, and End
all ready sessions… under the same rule as End. With no sessions, or only
ended ones, the empty state stands in the wall's place, in view and
unscrolled, and its buttons send only recover_fleet, launch_session and
clear_session for the ended ids; set $KLEPSYDRA_EMPTY_SHOT to a path for a 1920x1000
screenshot of it.
The Queue panel docks beside the wall at 1920 and is a modal dialog at 945,
resizes from the keyboard, renders the sample file as text only, copies code
and links, and follows the app's queue_subscribe channel.
The Fleet button shows fleet doctor's checks, failing first; set
$KLEPSYDRA_HEALTH_SHOT to a path stem for a screenshot of it.

    uv run -q --no-project --with playwright python -I scripts/test_wall_browser.py

Needs Playwright's Chromium (`uvx playwright install chromium`), or a Chrome
at $KLEPSYDRA_CHROME.
"""

import base64
import contextlib
import functools
import http.server
import json
import math
import re
import os
import pathlib
import struct
import sys
import threading
import time
import traceback
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import browser_suite  # noqa: E402  (before Playwright starts: it sets its environment)
from browser_suite import luminance, png_rgb, ringed  # noqa: E402

from playwright.sync_api import TimeoutError as PlaywrightTimeout, sync_playwright  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
SETTLE_MS = 350  # past the wall's resize settle and a frame
FIT = [  # (width, height, cards, columns)
    (1920, 1000, 16, 4),
    (945, 1000, 7, 2),  # the orchestrator's row, then three of two (#951)
]

STATE = """() => {
  const wall = document.getElementById('wall');
  return {
    cards: wall.querySelectorAll(':scope > .card').length,
    density: wall.dataset.density,
    columns: getComputedStyle(wall).gridTemplateColumns.split(' ').length,
    scrolls: document.documentElement.scrollHeight > innerHeight,
    bottom: Math.max(...[...wall.querySelectorAll(':scope > .card')].map((c) => c.getBoundingClientRect().bottom)),
  };
}"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle(self):
        """A page closed while a file is on its way is no error: its traceback would bury a real one."""
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass


def choose(page, row, value):
    """Choose `value` on the settings page's `row`, then go back to the wall, as a user would."""
    page.evaluate(
        """([row, value]) => {
          const calls = window.__calls?.length;
          document.getElementById('settings-open').click();
          window.__calls?.splice(calls); // the reads the page makes as it opens are not what a test counts
          document.querySelector(`#row-${row} [data-value="${value}"]`).click();
          document.getElementById('settings-back').click();
        }""",
        [row, value],
    )


def pick(page, density):
    """Set the card density."""
    choose(page, "card_density", density)


def wear(page, theme):
    """Set the character theme."""
    choose(page, "character_theme", theme)


def wear_scheme(page, scheme):
    """Wear the light palette, Paper, or the default dark one, as the app's word would."""
    page.evaluate(
        """(id) => window.__palette ? window.__palette.onmessage(id)
          : import('/src/fleet/palette.js').then((m) => void m.wear(document.documentElement, id))""",
        "paper" if scheme == "light" else "gray",
    )


def watch(page):
    """Keep what a page asked for and said, so an open that never paints can name why."""
    seen = {"asked": [], "done": set(), "said": []}
    page.on("request", lambda r: seen["asked"].append(r.url))
    page.on("requestfinished", lambda r: seen["done"].add(r.url))
    page.on("requestfailed", lambda r: seen["said"].append(f"failed {r.url}: {r.failure}"))
    page.on("console", lambda m: m.type in ("error", "warning") and seen["said"].append(f"{m.type}: {m.text}"[:300]))
    page.on("pageerror", lambda e: seen["said"].append(f"pageerror: {e}"[:300]))
    page.seen = seen


def painted(page, expression):
    """Wait for `expression`; on a timeout, print what the page still waited on, then fail as before."""
    try:
        return page.wait_for_function(expression)
    except Exception:
        seen = getattr(page, "seen", None)
        if seen and any("ERR_NETWORK_CHANGED" in m for m in seen["said"]):  # the PC's network, not the page: Chromium drops what it was loading
            print(f"  the network changed under an open, loaded again: {seen['said'][:8]}", file=sys.stderr)
            seen["said"].clear()
            page.reload()
            return page.wait_for_function(expression)
        if seen:
            pending = [u.split("/", 3)[-1] for u in seen["asked"] if u not in seen["done"]]
            print(f"  open never painted: pending {pending[:10]}, said {seen['said'][:8]}", file=sys.stderr)
        raise


def as_served(page):
    """The page marks itself served, as scheme.js marks the phone server's, from before its first script reads it."""
    page.add_init_script("""new MutationObserver(() => { const c = document.documentElement?.classList; if (c && !c.contains('served')) c.add('served'); })
      .observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ['class'] })""")


def laid(page):
    """Three frames on: a resize or a scroll has reached the page, however slow the machine."""
    page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r))))")


def resized(page, width, height):
    """Resize the window and wait for Auto's own look at it, not for a time: a timer set in the page once the new size has
    reached it, and due after the wall's own (RESIZE_SETTLE_MS, 100), runs after the look, however slow the machine."""
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_function(f"innerWidth === {width} && innerHeight === {height}")
    laid(page)
    page.evaluate("() => new Promise((r) => setTimeout(r, 120))")
    laid(page)


def drawn(page):
    """Wait for the slide or fade that is running, if any, to end. With motion on, a snapshot that reorders the
    cards, or a palette pick, changes the page inside a view transition: a moment later, on a busy machine more."""
    page.wait_for_function("!document.activeViewTransition")


class Wall:
    def __init__(self, browser, port):
        self.browser, self.port, self.failed, self.passed = browser, port, 0, 0

    def open(self, width, height, cards, fixture=None, ledger=None, query="", scale=1):
        page = self.browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=scale)
        watch(page)
        self.ledger_requests = 0

        def count(route):
            self.ledger_requests += 1
            if ledger is None:
                route.continue_()
            else:
                route.fulfill(
                    status=200, content_type="application/json", body=ledger
                )

        page.route("**/ledger-demo.json", count)
        if fixture:
            page.route(
                "**/fleet-demo.json",
                lambda r: r.fulfill(
                    status=200, content_type="application/json", body=fixture
                ),
            )
        page.goto(f"http://127.0.0.1:{self.port}/src/wall.html?demo={cards}{query}")
        painted(page, f"document.querySelectorAll('#wall > .card').length === {cards}")
        # In the app the bar shows + New session with its caret and an account badge; the fit must hold with them.
        page.evaluate(
            "document.getElementById('new-session').hidden = false;"
            " document.getElementById('new-kind').hidden = false;"
            " Object.assign(document.querySelector('#new-session .mono'), { hidden: false, textContent: 'RIT' });"
            " dispatchEvent(new Event('resize'))"
        )
        page.wait_for_timeout(SETTLE_MS)
        return page

    def check(self, ok, what, got):
        self.passed += bool(ok)
        self.failed += not ok
        print(f"{'ok' if ok else 'FAIL'} {what}: {got}")
        if not ok:
            browser_suite.failed(self.browser, what, got)

    def resize(self, page, width, height):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(SETTLE_MS)
        return page.evaluate(STATE)


def comfortable_height(wall, width, cards):
    """The height the comfortable wall needs at `width`, bar included, and the
    queue file's folded line under it when it shows, as Auto counts it."""
    page = wall.open(width, 2000, cards)
    pick(page, "comfortable")
    page.wait_for_timeout(SETTLE_MS)
    need = page.evaluate(
        "Math.ceil(Math.max(...['wall', 'queue-file'].map((id) => document.getElementById(id))"
        ".filter((e) => e && e.checkVisibility()).map((e) => e.getBoundingClientRect().bottom)))"
    )
    page.close()
    return need


def fit(wall):
    for width, height, cards, columns in FIT:
        page = wall.open(width, height, cards)
        got = page.evaluate(STATE)
        want = {
            "cards": cards,
            "density": "compact",
            "columns": columns,
            "scrolls": False,
        }
        ok = {k: got[k] for k in want} == want and got["bottom"] <= height
        wall.check(ok, f"fit {width}x{height}", got)
        page.close()


def grows(wall):
    """What a card has to say never resizes the wall (#968): a long note keeps to two lines, and a card too full for its words shows
    them smaller. Smaller cards show only where full ones could not read."""
    page = wall.open(945, 1000, 4)
    sizes = "[...document.querySelectorAll('#wall > .card')].map((c) => { const r = c.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round).join(); })"
    before, was = page.evaluate(STATE), page.evaluate(sizes)
    page.evaluate("() => { document.querySelector('.card .note').textContent = 'A long note. '.repeat(120); }")
    page.wait_for_timeout(SETTLE_MS)
    after = page.evaluate(STATE)
    wall.check(before["density"] == after["density"] == "comfortable" and not after["scrolls"] and page.evaluate(sizes) == was, "a card with a long note moves nothing", [before, after])
    page.close()


def never_scrolls_comfortable(wall):
    """Down then up through the boundary a pixel at a time: Auto may show
    comfortable only where it does not scroll, and settles on one density."""
    # 1030 px: the comfortable bar is a line taller than the compact one, and
    # five cards leave room in the last row for the spare card Auto asks for.
    for width, cards in ((945, 4), (1030, 5), (850, 4)):
        need = comfortable_height(wall, width, cards)
        page = wall.open(width, need + 40, cards)
        bad = []
        heights = list(range(need + 30, need - 30, -1))
        for h in heights + heights[::-1]:
            got = wall.resize(page, width, h)
            if got["density"] == "comfortable" and got["scrolls"]:
                bad.append(h)
            page.wait_for_timeout(120)
            if (
                page.evaluate("document.getElementById('wall').dataset.density")
                != got["density"]
            ):
                bad.append(f"{h} flips")
        wall.check(
            not bad, f"comfortable never scrolls at {width} (needs {need})", bad[:8]
        )
        page.close()


def groups_pack_before_cards_shrink(wall):
    """#968: where the wall groups its cards by state, each group starts a row, which leaves holes. In Auto the cards fill one
    grid, in the groups' order and without their names, at any height; a Comfortable wall that must scroll is read by its names."""
    look = """() => { const w = document.getElementById('wall'), cards = [...w.querySelectorAll(':scope > .card')].filter((c) => c.offsetHeight);
      return { density: w.dataset.density, brief: w.dataset.fit === 'brief', order: cards.map((c) => c.dataset.key), scrolls: document.documentElement.scrollHeight > innerHeight,
        heads: [...w.querySelectorAll(':scope > .lane-head')].filter((h) => h.offsetHeight).length, named: w.hasAttribute('data-lanes'),
        empty: innerHeight - Math.max(...cards.map((c) => c.getBoundingClientRect().bottom)) }; }"""
    page = wall.browser.new_page(viewport={"width": 1920, "height": 3000}, reduced_motion="reduce")
    page.add_init_script("localStorage.setItem('klepsydra.needs.layout', 'B')")
    watch(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8")
    painted(page, "document.querySelectorAll('#wall > .card').length === 8")
    page.wait_for_timeout(SETTLE_MS)
    tall = page.evaluate(look)
    wall.check(not tall["heads"] and not tall["named"] and tall["density"] == "comfortable" and not tall["scrolls"] and tall["empty"] < 100, "a tall window is filled, with no group's name in it", tall)
    page.set_viewport_size({"width": 1920, "height": 1000})
    page.wait_for_timeout(SETTLE_MS)
    packed = page.evaluate(look)
    wall.check(not packed["heads"] and not packed["named"] and not packed["brief"] and not packed["scrolls"] and packed["order"] == tall["order"] and packed["empty"] < 400,
               "eight cards at 1920x1000 pack, in the groups' order, and none is shown at its smallest", packed)
    pick(page, "comfortable")
    page.set_viewport_size({"width": 960, "height": 700})
    page.wait_for_timeout(SETTLE_MS)
    long = page.evaluate(look)
    wall.check(long["scrolls"] and long["heads"] >= 3 and long["density"] == "comfortable", "a Comfortable wall that must scroll is read by its groups' names", long)
    pick(page, "auto")
    page.set_viewport_size({"width": 1920, "height": 3000})
    page.wait_for_timeout(SETTLE_MS)
    back = page.evaluate(look)
    wall.check(back == tall, "and the full wall comes back with the room", [back, tall])
    page.close()


def picks_alike(wall, width):
    """#968: the size Auto picks for a window does not hang on the one shown before it. A wall that shows smaller cards
    rules a size far too tall out in one layout, which must never rule out one that fits: so just where each size of
    full card begins to fit, and a little over it, a wall that grew to that height wears what one that shrank to it
    wears."""
    look = "(() => { const w = document.getElementById('wall'); return [w.dataset.density, w.dataset.fit ?? '', w.hasAttribute('data-lanes'), w.dataset.cols, w.dataset.fold ?? '0'].join(' '); })()"

    def at(height, first):
        """What the wall wears at `height`, coming from `first`."""
        for h in (first, height):
            resized(page, width, h)
            if h == 300:  # it did shrink first, or growing proves nothing
                page.wait_for_function("document.getElementById('wall').dataset.density === 'compact'", timeout=5000)
        return page.evaluate(look)

    holds = {"full cards": lambda worn: worn.startswith("comfortable")}
    page = app_wall(wall, width, 3000, crowd(3), "B")
    for n in (3, 8):
        for lead in (True, False):
            snap = crowd(n)
            snap["sessions"][0]["orchestrator"] = lead
            refill(page, snap)
            bad, found = [], []
            for what, still in holds.items():
                # The least height they still show at, within 12 px, coming down from a tall window.
                low, high = 300, 2800  # three of the picked full cards still fit 420
                found.append(still(at(high, 3000)) and not still(at(low, 3000)))
                while high - low > 12:
                    mid = (low + high) // 2
                    low, high = (low, mid) if still(at(mid, 3000)) else (mid, high)
                for over in (0, 20, 60):
                    shrank, grew = at(high + over, 3000), at(high + over, 300)
                    if shrank != grew:
                        bad.append((what, high + over, shrank, grew))
            wall.check(all(found) and not bad, f"{n} cards at {width} px, {'with' if lead else 'without'} the orchestrator: grown to a height or shrunk to it, the wall wears the same", [found, bad])
    page.close()


def picks_alike_1280(wall):
    picks_alike(wall, 1280)


def picks_alike_1920(wall):
    picks_alike(wall, 1920)


# What the wall never does in Auto (#968): scroll, cut a card, or leave one that needs AJ out.
FITTED = """() => {
  const wall = document.getElementById('wall');
  const shown = (el) => el.checkVisibility({ visibilityProperty: true });
  const cards = [...wall.querySelectorAll(':scope > .card')];
  const seen = cards.filter(shown);
  const box = (el) => el.getBoundingClientRect();
  const holds = (c) => [...c.querySelectorAll('.name, .task, .pill, .jump, .ask, .reply, .error, .menu, .clear, .actions')]
    .filter((el) => shown(el) && box(el).width && (box(el).right > box(c).right + 0.5 || box(el).bottom > box(c).bottom + 0.5 || box(el).left < box(c).left - 0.5));
  const text = (c, sel) => { const el = c.querySelector(sel); return el && shown(el) && box(el).width ? el : null; };
  const strip = document.getElementById('done-strip');
  const folded = cards.filter((c) => !shown(c));
  // One grid (#968): no empty cell, every worker's card one size, the first over the cells to spare, and the lot down to the window's foot.
  const cols = getComputedStyle(wall).gridTemplateColumns.split(' ').length, rows = new Set(seen.map((c) => Math.round(box(c).top))).size;
  const span = (v) => Number(/span (\\d+)/.exec(v)?.[1] ?? 1), cells = (c) => span(getComputedStyle(c).gridColumn) * span(getComputedStyle(c).gridRow);
  const rest = seen.filter((c) => !c.hasAttribute('data-spare')).map(box), even = wall.hasAttribute('data-own-rows') ? ['width'] : ['width', 'height'], spread = (k) => (rest.length ? Math.max(...rest.map((r) => r[k])) - Math.min(...rest.map((r) => r[k])) : 0);
  const below = [strip, document.getElementById('queue-file')].filter((e) => e && shown(e)).reduce((n, e) => n + box(e).height, 0);
  // The orchestrator's marks, none of which needs a figure: the crest's word whole and clear of his name, a frame of three px or more that is not amber, a ground no other card has.
  const lead = seen.find((c) => c.classList.contains('orchestrator')), marks = [];
  if (lead) {
    const css = getComputedStyle(lead), crest = text(lead, '.crest'), name = text(lead, '.name');
    const over = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 4;
    if (seen[0] !== lead) marks.push('not first');
    if (!crest || crest.textContent !== 'Orchestrator' || crest.scrollWidth > crest.clientWidth + 1 || box(crest).right > box(lead).right) marks.push('crest');
    else if (name && over(box(crest), box(name))) marks.push('crest over the name');
    if (parseFloat(css.borderTopWidth) * (lead.currentCSSZoom ?? 1) < 2.9 || getComputedStyle(lead, '::after').borderTopStyle !== 'solid') marks.push('frame');
    if (seen.some((c) => c !== lead && (getComputedStyle(c).borderTopColor === css.borderTopColor || getComputedStyle(c).backgroundColor === css.backgroundColor))) marks.push('ground');
    if (rest.some((r) => r.width > box(lead).width + 1 || r.height > box(lead).height + 1)) marks.push('smaller than a worker');
  }
  return {
    holes: cols * rows - seen.reduce((n, c) => n + cells(c), 0),
    uneven: Math.max(...even.map(spread)) > 1 ? even.map(spread) : 0,
    short: Math.max(0, Math.round(innerHeight - below - Math.max(...seen.map((c) => box(c).bottom))) - 40),
    marks: marks.length ? marks : 0,
    n: cards.length,
    fit: `${wall.dataset.density}${wall.dataset.fit ? '/' + wall.dataset.fit : ''}`,
    columns: getComputedStyle(wall).gridTemplateColumns.split(' ').length,
    width: Math.round(box(seen.find((c) => !c.classList.contains('orchestrator')) ?? seen[0]).width),
    scrolls: document.documentElement.scrollHeight > innerHeight,
    wide: document.documentElement.scrollWidth > innerWidth,
    under: Math.max(...seen.map((c) => Math.round(box(c).bottom))) - innerHeight,
    spill: seen.filter((c) => holds(c).length).map((c) => `${c.querySelector('.name').textContent}: ${holds(c).map((el) => el.className)}`),
    // A name or a state is never cut, across or down: its box holds its words.
    cut: seen.flatMap((c) => ['.name', '.pill .label'].map((sel) => text(c, sel)).filter((el) => el && el.clientWidth && (el.scrollWidth > el.clientWidth + 1 || el.clientHeight < 0.9 * (parseFloat(getComputedStyle(el).lineHeight) || 0))).map((el) => el.textContent)),
    small: seen.flatMap((c) => ['.name', '.task', '.label', '.reply', '.ask'].map((sel) => text(c, sel)).filter((el) => el && parseFloat(getComputedStyle(el).fontSize) < 12).map((el) => el.className)),
    folded: folded.length,
    live: folded.filter((c) => c.matches('.asking, .tone-working, .tone-needs, .tone-error, .orchestrator')).length,
    said: strip && shown(strip) ? strip.textContent.replace(/\\s+/g, ' ').trim() : null,
  };
}"""

LINE = "Running the sweep on seed 3 of 5 across all corpora; the median holds and the range is narrower than the last run by a third. "


def crowd(n, long=False):
    """`n` sessions as a busy day has them, orchestrator first: working, asking, done, in error, idle.
    `long`: every text runs past its card."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    base = [s for s in demo["sessions"] if s["session_id"] != "demo-14-medallion"]
    lead, rest = base[0], base[1:]
    states = ("working", "working", "needs_you", "done", "working", "new", "working", "done")
    out = [lead]
    for i in range(n - 1):
        s, status = rest[i % len(rest)], states[i % len(states)]
        one = {**s, "session_id": f"crowd-{i}", "status": status, "orchestrator": False, "quiet_since": None,
               "reason": "approve Bash" if status == "needs_you" else None, "error": None}
        if long:
            one |= {"name": "A session name long enough to run past the nameplate", "reply": {"text": LINE * 6, "at": demo["at"] - 60}, "said": None,
                    "where": {**s["where"], "worktree": "comfortable-density-four-and-eight", "branch": "feat/comfortable-density-four-and-eight"}}
        out.append(one)
    return shifted({"at": demo["at"], "sessions": out[:n], "speaking": None}, int(time.time()) - demo["at"])


def app_wall(wall, width, height, snapshot, layout, motion="reduce"):
    """The wall as the app runs it, on `snapshot`: the next ones go in through window.__channel. Nothing moves, unless `motion` lets it."""
    page = wall.browser.new_page(viewport={"width": width, "height": height}, reduced_motion=motion)
    watch(page)
    page.add_init_script(f"window.__layout = '{layout}';")
    page.add_init_script(TAURI_STUB % json.dumps(snapshot))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
    painted(page, "document.querySelectorAll('#wall > .card').length > 0")
    page.wait_for_timeout(SETTLE_MS)
    return page


GRID = ("scrolls", "wide", "spill", "cut", "small", "live", "holes", "uneven", "short", "marks")  # what is wrong with a wall, by FITTED


def never_scrolls(wall, width, height):
    """Auto sizes 1 to 24 cards so the wall never scrolls (#968), with short text and with long text under status
    lanes, cards arriving one at a time and leaving again. The cards fill one grid down to the window's foot, no cell
    empty and every worker's card one size, and the orchestrator keeps his marks. A name, a state or the smallest size of
    its words is never the price, and only finished and resting cards ever fold. With short text the Needs you panel is docked
    where the window has room for it."""
    for long in (False, True):
        page = app_wall(wall, width, height, crowd(1, long), "B" if long else "E")
        bad, sizes = [], []
        for n in (*range(1, 25), 16, 8, 3):
            page.evaluate("(snap) => window.__channel.onmessage(snap)", crowd(n, long))
            page.wait_for_function(f"document.querySelectorAll('#wall > .card').length === {n}")
            drawn(page)
            laid(page)
            got = page.evaluate(FITTED)
            sizes.append((n, got["fit"], got["columns"], got["width"], got["folded"]))
            wrong = {k: got[k] for k in GRID if got[k]}
            if wrong or got["under"] > 0:
                bad.append((n, got["fit"], got["columns"], wrong or got["under"]))
        words = "long" if long else "short"
        wall.check(not bad, f"{width}x{height}, {words} text: 1 to 24 cards never scroll", bad[:6] or sizes[::4])
        wall.check(sizes[0][3] >= sizes[23][3], f"{width}x{height}, {words} text: fewer cards are never smaller cards", [sizes[0], sizes[23]])
        page.close()


FOCUS = "(() => { const a = document.activeElement; return [a.closest('.card')?.dataset.key ?? null, a.id || a.className || a.tagName, a.checkVisibility()]; })()"
OVER = "document.documentElement.scrollHeight - innerHeight"


def with_done(n):
    """`n` sessions, the first worker finished."""
    snap = crowd(n)
    snap["sessions"][1] |= {"status": "done", "reason": None}
    return snap


def refill(page, snapshot):
    page.evaluate("(s) => window.__channel.onmessage(s)", snapshot)
    page.wait_for_function(f"document.querySelectorAll('#wall > .card').length === {len(snapshot['sessions'])}")
    drawn(page)
    page.wait_for_timeout(300)


# Where each card stands on the wall, in shares of the room the cards fill, and the scale its figure and words are drawn at.
PLACES = """() => { const w = document.getElementById('wall'), cards = [...w.querySelectorAll(':scope > .card')], box = (e) => e.getBoundingClientRect();
  const all = cards.map(box), left = Math.min(...all.map((r) => r.left)), right = Math.max(...all.map((r) => r.right)), top = Math.min(...all.map((r) => r.top)), bottom = Math.max(...all.map((r) => r.bottom));
  const share = (v, a, b) => +((v - a) / (b - a)).toFixed(2);
  return { density: w.dataset.density, room: [Math.round(left), Math.round(innerWidth - right), Math.round(innerHeight - bottom)],
    at: all.map((r) => [share(r.left, left, right), share(r.top, top, bottom), share(r.right, left, right), share(r.bottom, top, bottom)]),
    px: all.map((r) => [r.left, r.top, r.width, r.height].map(Math.round).join()),
    fig: cards.map((c) => [c.querySelector('video.loop'), c.querySelector('.figure')].find((e) => e?.checkVisibility())).map((e) => (e ? +box(e).width.toFixed(1) : 0)),
    words: cards.map((c) => +(parseFloat(getComputedStyle(c.querySelector('.task')).fontSize) * c.currentCSSZoom).toFixed(2)) }; }"""


def cards_take_the_table(wall):
    """#968 (AJ, 12-26): where 1 to 6 cards stand. A whole window: one fills it; two side by side, the orchestrator's
    wider (3 to 2); three and five with him down the left, the others in even rows beside him; four two by two; six
    three by two. Half a window: he goes across the top for three and five. In each shape he is the largest or level."""
    even = lambda cols, rows: [(c / cols, q / rows, (c + 1) / cols, (q + 1) / rows) for q in range(rows) for c in range(cols)]  # noqa: E731
    table = {
        1920: {1: [(0, 0, 1, 1)], 2: [(0, 0, 0.6, 1), (0.6, 0, 1, 1)], 3: [(0, 0, 0.5, 1), (0.5, 0, 1, 0.5), (0.5, 0.5, 1, 1)], 4: even(2, 2),
               5: [(0, 0, 1 / 3, 1), (1 / 3, 0, 2 / 3, 0.5), (2 / 3, 0, 1, 0.5), (1 / 3, 0.5, 2 / 3, 1), (2 / 3, 0.5, 1, 1)], 6: even(3, 2)},
        945: {1: [(0, 0, 1, 1)], 2: even(2, 1), 3: [(0, 0, 1, 0.5), (0, 0.5, 0.5, 1), (0.5, 0.5, 1, 1)], 4: even(2, 2),
              5: [(0, 0, 1, 1 / 3), *[(c / 2, q / 3, (c + 1) / 2, (q + 1) / 3) for q in (1, 2) for c in (0, 1)]], 6: even(2, 3)},
    }
    for width, shapes in table.items():
        page, last = app_wall(wall, width, 1000, crowd(1), "B"), None
        for n, want in shapes.items():
            page.evaluate("(snap) => window.__channel.onmessage(snap)", crowd(n))
            page.wait_for_function(f"document.querySelectorAll('#wall > .card').length === {n}")
            laid(page)
            got = page.evaluate(PLACES)
            near = all(abs(a - b) < 0.06 for one, box in zip(got["at"], want) for a, b in zip(one, box))  # a gap between two cards is under a tenth of the room
            sizes = len(set(got["fig"][1:])) <= 1 and len(set(got["words"][1:])) <= 1
            grown = last is None or min(got["fig"][1:] or [0]) <= last + 0.1
            wall.check(got["density"] == "comfortable" and near and sizes and grown and max(got["room"]) <= 30, f"{n} cards at {width}: AJ's shape, every worker's figure and words at one size", [got, want])
            last = got["fig"][1] if n > 1 else None
        six = page.evaluate(PLACES)["px"]
        for n in (7, 6):
            refill(page, crowd(n))
        wall.check(page.evaluate(PLACES)["px"] == six, f"{width}: a seventh card that comes and goes leaves six in AJ's shape", [six, page.evaluate(PLACES)["px"]])
        for n, why in ((2, None), (2, "overloaded"), (2, "authentication failed"), (4, "rate limit"), (6, "overloaded")) if width == 945 else ():
            snap = crowd(n)
            if why:
                snap["sessions"][0] |= {"status": "error", "error": f"API Error: {why}", "reason": why}
            refill(page, snap)
            page.locator("#wall > .card.orchestrator .menu").click()
            page.locator('#session-menu [data-act="end"]').click()
            page.wait_for_selector(".end-confirm:not([aria-disabled='true'])")
            page.wait_for_timeout(600)
            page.locator(".end-confirm").click()
            page.wait_for_timeout(300)
            got = [page.locator("#wall .undo:visible").count(), page.evaluate(FITTED)["cut"]]
            wall.check(got == [1, []], f"{n} at half a window, {why or 'asking'}: his state is whole while his End may be undone", got)
            page.locator("#wall > .card.orchestrator .undo").click()
            page.wait_for_timeout(300)
        page.close()


def cards_fill_with_nobody_leading(wall):
    """#968: with no orchestrator running the wall has no hole either: the first card takes the cells to spare, and its
    figure and words stay at the size every worker's have (#824)."""
    for width, height in ((700, 1000), (960, 1000), (1280, 800), (1920, 1000), (2560, 1300)):
        bad = []
        page = app_wall(wall, width, height, crowd(1), "E")
        for n in (1, 2, 3, 5, 7, 8, 11, 17, 24):
            snap = crowd(n)
            for one in snap["sessions"]:
                one.update(orchestrator=False, face="af_bella" if one["face"] == "am_michael" else one["face"])
            page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
            page.wait_for_function(f"document.querySelectorAll('#wall > .card').length === {n}")
            laid(page)
            got, at = page.evaluate(FITTED), page.evaluate(PLACES)
            wrong = {k: got[k] for k in GRID if got[k]}
            if at["density"] == "comfortable" and (len(set(at["fig"])) > 1 or len(set(at["words"])) > 1):
                wrong["scale"] = [at["fig"], at["words"]]
            if wrong:
                bad.append((n, got["fit"], got["columns"], wrong))
        wall.check(not bad, f"{width}x{height}, no orchestrator: no hole, one size, never a scrollbar", bad[:4])
        page.close()


def at_rest(page):
    """The wall as it stays: read again until two looks 300 ms apart are the same, for a machine that is busy."""
    read = "(() => { const w = document.getElementById('wall'); return w.getAttribute('style') + JSON.stringify(w.dataset) + [...w.children].map((c) => c.dataset.tight + c.offsetHeight + ',' + c.offsetWidth).join(); })()"
    last = None
    for _ in range(20):
        now = page.evaluate(read)
        if now == last:
            return
        last = now
        page.wait_for_timeout(300)


def cards_beside_a_drawer(wall):
    """#968: with the Ledger docked the cards fill what it leaves, and fill the window again once it is shut."""
    for width, height in ((1920, 1000), (2560, 1300)):
        for n in (2, 3, 5, 9, 16):
            page = wall.open(width, height, n)
            pick(page, "auto")
            page.wait_for_timeout(SETTLE_MS)
            start, was = page.evaluate(WEARS), page.evaluate(PLACES)
            press_ledger(page)
            page.wait_for_selector(LEDGER_READ)
            page.wait_for_timeout(SETTLE_MS * 2)
            at_rest(page)
            got, at = page.evaluate(FITTED), page.evaluate(PLACES)
            edge = page.evaluate("document.querySelector('#ledger').getBoundingClientRect().left")
            wrong = {k: got[k] for k in GRID if got[k]}
            clear = at["room"][1] >= width - edge
            press_ledger(page)
            try:  # in its own time on a busy machine; the check says if it never does
                page.wait_for_function(f"(start) => {WEARS} === start", arg=start, timeout=5000)
            except PlaywrightTimeout:
                pass
            back = page.evaluate(WEARS)
            wall.check(edge < width - 300 and not wrong and clear and back == start, f"{n} cards at {width} beside the Ledger: the room it leaves is filled, and all of it once it shuts", [wrong, edge, at["room"], was["room"], start, back])
            page.close()


def cards_fill_odd_windows(wall):
    """#968: the grid holds in the windows and looks the sweep of never_scrolls leaves out: themes of round portraits,
    windows low or nearly square, the smallest cards at their narrowest, and the last folds, whose cards say no message."""
    def wrong_with(page, n):
        refill(page, crowd(n))
        got = page.evaluate(FITTED)
        return {k: got[k] for k in GRID if got[k]}

    for theme in ("professions", "dicebear"):
        bad = []
        for width, height in ((1920, 1000), (945, 1000), (1280, 800)):
            page = open_app(wall, width, height, theme=theme, motion="reduce", init="window.__layout = 'B';")
            for n in (1, 2, 3, 5, 8):
                if wrong := wrong_with(page, n):
                    bad.append((width, n, wrong))
            page.close()
        wall.check(not bad, f"{theme}: 1 to 8 cards fill the window and never scroll", bad[:4])
    bad = []
    for width, height, counts in ((1280, 1000, (5,)), (1100, 850, (5,)), (1280, 1300, (9,)), (1920, 600, (1,)), (1100, 720, (20,)), (1360, 700, (20, 24)), (880, 1000, (20,)), (820, 850, (24,)), (700, 850, (24,)), (1100, 600, (20, 24)), (945, 600, (16,))):
        page = app_wall(wall, width, height, crowd(1), "B")
        for n in counts:
            wrong = wrong_with(page, n)
            fold, said = page.evaluate("[Number(document.getElementById('wall').dataset.fold ?? 0), [...document.querySelectorAll('#wall > .card:not(.tone-error) .said')].filter((e) => e.checkVisibility()).length]")
            if wrong or (fold >= 3 and said):
                bad.append((width, height, n, wrong, fold, said))
        page.close()
    wall.check(not bad, "low, square and narrow windows: no scrollbar, no name or crest cut, no message past the third fold", bad[:4])
    # Where the bar takes two rows over full cards and one over small ones, the small ones are measured under their own.
    small = []
    for width, height, n, want in ((1100, 900, 8, ["compact", None, None]), (1100, 720, 20, ["compact", "brief", None])):
        page = app_wall(wall, width, height, crowd(n), "B")
        if (got := page.evaluate("(() => { const d = document.getElementById('wall').dataset; return [d.density, d.fit ?? null, d.fold ?? null]; })()")) != want:
            small.append((width, height, n, got))
        page.close()
    wall.check(not small, "the small cards are measured under the bar they stand under", small)
    # Two accounts: a card is fitted by its account's whole label, so the form it then wears never pushes its bar out.
    bad = []
    for width, height, counts in ((1440, 900, (6, 8)), (1360, 900, (8,)), (1100, 850, (5, 6)), (1620, 800, (8,)), (1920, 900, (9,)), (1080, 1000, (5,))):
        for n in counts:
            snap = crowd(n)
            for i, one in enumerate(snap["sessions"]):
                one["account"] = {"id": "ab"[i % 2], "label": ("Personal", "RIT")[i % 2]}
            page = app_wall(wall, width, height, snap, "B")
            shown = page.locator("#wall .acct:visible").count()
            for to in (width, 1920, width):
                page.set_viewport_size({"width": to, "height": height})
                page.wait_for_timeout(300)
                got = page.evaluate(FITTED)
                if not shown or got["spill"] or got["scrolls"]:
                    bad.append((width, height, n, to, shown, got["spill"]))
            page.close()
    wall.check(not bad, "two accounts: every card's bar stays inside its frame", bad[:4])


def one_card_shrinks_no_wall(wall):
    """#968: one long error, or one long ask under a long task, leaves every card the size it had: that card gives up
    its own lines first. And what stands under the wall takes only its own room: the queue file's problem line, or its list."""
    size = "(() => { const w = document.getElementById('wall').dataset; return [w.density, w.fit ?? '', w.fold ?? ''].join('/'); })()"
    asks = {"status": "needs_you", "reason": "approve mcp__plugin_playwright_playwright__browser_take_screenshot_of_page",
            "task": "Reconcile the ledger rows with the exported telemetry and check that every account matches its own reading in all windows"}
    shrunk = []
    for width, height, counts in ((1920, 1000, (10, 12)), (1600, 900, (7,)), (960, 1000, (5,)), (1280, 800, (5, 22)), (1440, 900, (10,)), (945, 900, (5, 6))):
        page = app_wall(wall, width, height, crowd(1), "B")
        for n in counts:
            for what, change in (("an error", {"status": "error", "error": LINE * 2, "reason": None}), ("an ask", asks)):
                calm, loud = crowd(n), crowd(n)
                for one in (*calm["sessions"][1:], *loud["sessions"][1:]):
                    one.update(status="working", reason=None)
                loud["sessions"][1] |= change
                refill(page, calm)
                was = page.evaluate(size)
                refill(page, loud)
                now = page.evaluate(size)
                if now != was or page.evaluate(OVER) > 0:
                    shrunk.append((width, n, what, was, now))
        page.close()
    wall.check(not shrunk, "one card's error or ask shrinks no other card", shrunk[:4])
    # In the small sizes the error takes its second line wherever its card has the room, a message beside it or none.
    short = []
    for width, height, n in ((1280, 800, 14), (1440, 900, 10), (1440, 900, 24), (700, 850, 14), (1920, 1000, 16), (1440, 930, 10), (1920, 930, 16), (945, 965, 8)):
        page = app_wall(wall, width, height, crowd(1), "B")
        for reply, clip in ((None, None), (None, int(time.time()) - 50), ({"text": "Read the plan.", "at": time.time() - 60}, None)):
            snap = crowd(n)
            snap["sessions"][1] |= {"status": "error", "error": LINE, "reason": None, "said": None, "reply": reply, "reply_at": clip}
            refill(page, snap)
            got = page.evaluate("""() => { const c = document.querySelector('#wall > .card.tone-error'), box = (q) => c.querySelector(q).getBoundingClientRect(), e = c.querySelector('.error'), lh = parseFloat(getComputedStyle(e).lineHeight);
              return [document.getElementById('wall').dataset.placed, Math.round(box('.error').height / lh * 10) / 10, Math.round((box('.said').bottom - box('.error').bottom) / lh * 10) / 10]; }""")
            if got[0] != "filled" or got[1] not in (1, 2) or got[2] < -0.1 or (got[1] == 1 and got[2] >= 1):
                short.append((width, height, n, bool(reply), bool(clip), got))
        page.close()
    wall.check(not short, "an error in a small card is cut only where its card has no line left", short[:4])
    over = []
    for width in (1920, 945):
        for n in (1, 5, 16):
            page = app_wall(wall, width, 1000, crowd(n), "B")
            for view in ({"text": None, "problem": "No queue yet"}, {"text": "# Q\n\n- one", "problem": "The queue file could not be read"}, {"text": "# Q\n\n- one", "problem": None}):
                page.evaluate("(v) => window.__queue.onmessage({ path: 'C:/q.md', kept_by: null, kept_voice: null, ...v })", view)
                page.wait_for_timeout(300)
                at_rest(page)
                if page.evaluate(OVER) > 0:
                    over.append((width, n, view, page.evaluate(OVER)))
            page.close()
    wall.check(not over, "the queue file's line under the wall never makes it scroll", over[:4])


def cards_hold_still(wall):
    """#968: what a card says never moves another. A long message, a note and an ask come and go with every card in its
    place; a session that arrives and leaves changes the wall once each way and leaves it as it was, the same cards
    sliding to their places, or there at once with reduced motion."""
    for motion in ("no-preference", "reduce"):
        page = wall.browser.new_page(viewport={"width": 1920, "height": 1000}, reduced_motion=motion)
        watch(page)
        page.add_init_script("window.__layout = 'B'; window.__slides = 0; { const start = Document.prototype.startViewTransition; Document.prototype.startViewTransition = function (f) { window.__slides++; return start.call(this, f); }; }")
        page.add_init_script(TAURI_STUB % json.dumps(crowd(5)))
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
        painted(page, "document.querySelectorAll('#wall > .card').length === 5")
        page.wait_for_timeout(SETTLE_MS * 2)

        def tell(snap):
            page.evaluate("(s) => window.__channel.onmessage(s)", snap)
            page.wait_for_function(f"document.querySelectorAll('#wall > .card').length === {len(snap['sessions'])}")
            page.wait_for_timeout(700)
            return page.evaluate(PLACES)["px"]

        still, moved = page.evaluate(PLACES)["px"], []
        for what, change in (("a long message", {"reply": {"text": LINE * 6, "at": time.time() - 5}}), ("an ask", {"status": "needs_you", "reason": "approve mcp__claude_ai_Gmail__apply_sensitive_message_label"}),
                             ("an error", {"status": "error", "error": LINE * 2})):
            snap = crowd(5)
            snap["sessions"][2] |= change
            if sorted(tell(snap)) != sorted(still) or sorted(tell(crowd(5))) != sorted(still):
                moved.append(what)
        page.evaluate("() => { document.querySelector('#wall > .card:not(.orchestrator) .note').textContent = 'A long note. '.repeat(40); }")
        page.wait_for_timeout(300)
        if page.evaluate(PLACES)["px"] != still:
            moved.append("a note")
        tell(crowd(5))
        wall.check(not moved, f"{motion}: what a card says moves no card", moved)
        page.evaluate("() => { window.__slides = 0; for (const c of document.querySelectorAll('#wall > .card')) c.__same = true; }")
        page.evaluate(HERO_CHANGES)
        six = tell(crowd(6))
        came = page.evaluate("[window.__heroes.length, window.__slides, [...document.querySelectorAll('#wall > .card')].filter((c) => c.__same).length]")
        five = tell(crowd(5))
        went = page.evaluate("[window.__heroes.length, window.__slides, [...document.querySelectorAll('#wall > .card')].filter((c) => c.__same).length]")
        slides = 0 if motion == "reduce" else 1
        wall.check(six != still and five == still and came == [1, slides, 5] and went == [2, 2 * slides, 5], f"{motion}: a session that comes and goes changes the wall once each way, with the same cards", [came, went, five == still])
        page.close()


def fold_spares_the_busy(wall):
    """A finished card folds away only when nothing on it is under way: its open menu and its End with Undo stay in
    sight, the line under the wall counts only what it holds, and focus never falls to the page."""
    page = app_wall(wall, 958, 700, with_done(4), "B")
    key = with_done(4)["sessions"][1]["session_id"]
    card = page.locator(f'#wall > .card[data-key="{key}"]')
    card.locator(".menu").click()
    refill(page, with_done(24))
    held = [card.is_visible(), page.locator("#session-menu").is_visible(), page.locator("#done-strip .fold-count").inner_text()]
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    after = [card.is_visible(), page.evaluate(FOCUS), page.locator("#done-strip .fold-count").inner_text()]
    wall.check(held[:2] == [True, True] and not after[0] and after[1][2] and held[2] != after[2], "a finished card folds only once its menu is shut, and the focus goes to the line", [held, after])
    refill(page, with_done(4))
    card.locator(".menu").click()
    page.locator('#session-menu [data-act="end"]').click()
    page.wait_for_selector(".end-confirm:not([aria-disabled='true'])")
    page.wait_for_timeout(600)
    page.locator(".end-confirm").click()
    page.wait_for_timeout(200)
    refill(page, with_done(24))
    undo = card.locator(".undo")
    seen = undo.is_visible()
    if seen:
        undo.click()
    page.wait_for_timeout(200)
    undone = [card.is_visible(), page.evaluate(FOCUS)]
    wall.check(not undone[0] and undone[1][2], "its End undone, it folds with no word of it, and the focus goes to the line", undone)
    page.wait_for_timeout(5400)
    sent = page.evaluate("window.__calls.filter(([c]) => c === 'end_session').length")
    wall.check(seen and sent == 0, "an End under way keeps its card and its Undo in sight as the wall fills", [seen, sent])
    # A failure's words stay 8 s; then it folds, and the line counts it with no snapshot to tell it to.
    refill(page, with_done(4))
    page.evaluate("window.__fails = { jump_to_terminal: 'No terminal tab shows it.' }")
    card.locator(".jump").click()
    page.wait_for_timeout(200)
    refill(page, with_done(24))
    counted = "[[...document.querySelectorAll('#wall > .card.tone-done')].filter((c) => !c.checkVisibility()).length, parseInt(document.querySelector('#done-strip .fold-count').textContent)]"
    kept = [card.is_visible(), *page.evaluate(counted)]
    page.wait_for_function("(key) => !document.querySelector(`#wall > .card[data-key='${key}']`).checkVisibility()", arg=key, timeout=10000)
    page.wait_for_timeout(50)
    gone = page.evaluate(counted)
    want = {"with its note": {"card shown": True, "cards folded": 5, "line counts": 5}, "note run out": {"cards folded": 6, "line counts": 6}}
    got = {"with its note": dict(zip(["card shown", "cards folded", "line counts"], kept, strict=True)), "note run out": dict(zip(["cards folded", "line counts"], gone, strict=True))}
    wall.check(got == want, "a finished card whose note runs out joins the line, which counts it at once", {"got": got, "expected": want})
    page.close()


def fold_opens_and_shuts(wall):
    """The finished cards' line gives back what opening it took, on the PC and on a tablet's page."""
    page = app_wall(wall, 1280, 720, crowd(24), "B")
    look = "(() => { const w = document.getElementById('wall'); return [w.dataset.density, w.dataset.fit ?? '', w.dataset.cols, w.dataset.fold ?? '0', [...w.querySelectorAll(':scope > .card .said')].filter((e) => e.checkVisibility()).length].join(' '); })()"
    was = page.evaluate(look)
    page.click("#done-strip")
    page.wait_for_timeout(300)
    opened = page.evaluate(look)
    page.click("#done-strip")
    page.wait_for_timeout(300)
    shut = page.evaluate(look)
    wall.check(shut == was and opened != was, "the finished cards' line, opened and shut, leaves the wall as it was", [was, opened, shut])
    page.close()
    page = wall.browser.new_page(viewport={"width": 820, "height": 480})
    watch(page)
    as_served(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.wait_for_timeout(500)
    got = page.evaluate("(() => { const w = document.getElementById('wall'), s = document.getElementById('done-strip'); return [w.dataset.fold ?? '0', [...w.querySelectorAll(':scope > .card')].filter((e) => !e.checkVisibility()).length, s.checkVisibility()]; })()")
    wall.check(got[1] > 0 and got[2], "on a tablet's page the folded cards leave their line in sight", got)
    page.close()


def fit_keeps_focus_and_stop(wall):
    """A card that turns smaller keeps the focus that was in it, and the Stop of the reply it is reading."""
    page = app_wall(wall, 1280, 800, crowd(5), "B")
    for sel in (".gh", ".chip", ".menu", ".jump"):
        refill(page, crowd(5))
        at = page.locator(f"#wall > .card:not(.orchestrator, .tone-done) {sel}:visible").first
        if not at.count():
            continue
        at.evaluate("(e) => { e.tabIndex = 0; e.focus(); }")
        refill(page, crowd(20))
        got = page.evaluate(FOCUS)
        wall.check(got[0] is not None and got[2], f"focus on a card's {sel} stays with the card as it shrinks", got)
    refill(page, crowd(20))
    page.evaluate("() => { const p = document.querySelector('#wall > .card:not(.orchestrator, .tone-done, .tone-error, .dim) .play'); p.hidden = false; p.classList.add('playing'); }")
    page.wait_for_timeout(100)
    got = [page.locator("#wall .play.playing").first.is_visible(), page.evaluate("[document.getElementById('wall').dataset.fit, document.getElementById('wall').dataset.fold ?? '0']")]
    wall.check(got[0] and got[1][0] == "brief", "a reply being read keeps its Stop on the smallest card", got)
    page.close()


def fit_with_scrollbars(wall):
    """With the scrollbars Windows shows, which a headless browser hides: a wall that fits lets go of the bar an
    earlier, shorter window left, and the narrow page fits over its tabs."""
    seen = wall.browser.browser_type.launch(executable_path=os.environ.get("KLEPSYDRA_CHROME") or None, ignore_default_args=["--hide-scrollbars"])
    beside = Wall(seen, wall.port)
    try:
        page = app_wall(beside, 880, 400, crowd(16), "B")
        stuck = []
        for width in (880, 1316):
            for height in range(400, 801, 80):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(500)  # the look waits 100 ms for the drag to pause
                fits, over = page.evaluate(f"[document.documentElement.hasAttribute('data-wall-fits'), {OVER}]")
                if fits and over > 0:
                    stuck.append([width, height, over])
        wall.check(not stuck, "a wall that fits keeps no scrollbar", stuck)
        page.close()
        page = app_wall(beside, 600, 1000, crowd(6), "B")
        fits, over = page.evaluate(f"[document.documentElement.hasAttribute('data-wall-fits'), {OVER}]")
        wall.check(not fits or over <= 0, "the narrow page counts the room its tabs take", [fits, over])
        page.close()
    finally:
        seen.close()


def arrival_shows_no_scrollbar(wall):
    """A card arriving with its whole show of light never makes a wall that fits scroll."""
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000})
    watch(page)
    page.add_init_script("window.__layout = 'B';")
    page.add_init_script(TAURI_STUB % json.dumps(crowd(6)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
    painted(page, "document.querySelectorAll('#wall > .card').length > 0")
    page.wait_for_timeout(3600)
    page.evaluate("() => { window.__bars = []; const t0 = performance.now(); (function look() { const o = getComputedStyle(document.documentElement).overflowY; if (document.documentElement.scrollHeight > innerHeight && o !== 'hidden') window.__bars.push(Math.round(performance.now() - t0)); requestAnimationFrame(look); })(); }")
    for n in (7, 9):
        page.evaluate("() => { window.__bars.length = 0; }")
        page.evaluate("(s) => window.__channel.onmessage(s)", crowd(n))
        painted(page, "document.querySelectorAll('.card.arriving').length > 0")
        painted(page, "document.querySelectorAll('.card.arriving').length === 0")
        page.wait_for_timeout(200)
        bars = page.evaluate("[window.__bars.length, window.__bars.slice(0, 3)]")
        wall.check(bars[0] == 0, f"card {n} arrives with no scrollbar flashing", bars)
    page.close()
    # A finished card that comes in on a full wall folds at once: its arrival is over, and never plays when the line opens.
    page = wall.browser.new_page(viewport={"width": 1280, "height": 720})
    watch(page)
    page.add_init_script("window.__layout = 'B';")
    page.add_init_script(TAURI_STUB % json.dumps(crowd(23)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
    painted(page, "document.querySelectorAll('#wall > .card').length === 23")
    more = crowd(23)
    more["sessions"].append({**more["sessions"][4], "session_id": "crowd-late", "status": "done"})
    page.evaluate("(s) => window.__channel.onmessage(s)", more)
    painted(page, "document.querySelectorAll('#wall > .card').length === 24")
    page.wait_for_timeout(400)
    late = page.evaluate("(() => { const c = document.querySelector('#wall > .card[data-key=\"crowd-late\"]'); return [c.checkVisibility(), c.classList.contains('arriving')]; })()")
    wall.check(late == [False, False], "a card that folds as it arrives has arrived", late)
    page.close()


def auto_names_what_it_measured(wall):
    """In Settings, from Compact back to Auto: it names the size Auto last measured, never Compact's own."""
    page = app_wall(wall, 1920, 1000, crowd(4), "B")
    page.click("#settings-open")
    auto = page.locator('#row-card_density [data-value="auto"]')
    first = auto.inner_text()
    page.click('#row-card_density [data-value="compact"]')
    auto.click()
    page.wait_for_timeout(200)
    then = auto.inner_text()
    wall.check(first == then == "Auto (Comfortable)", "Auto in Settings names the size it measured", [first, then])
    page.close()


def served_lead_card_spans(wall):
    """The phone server's page at tablet widths (#967): the orchestrator's text runs the card's inner width, with no
    empty column at its right, and his epithet sits between his name and his task."""
    for width in (700, 860, 900, 960, 1000, 1240, 1400):
        page = wall.browser.new_page(viewport={"width": width, "height": 1000})
        watch(page)
        as_served(page)
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8")
        painted(page, "document.querySelectorAll('#wall > .card').length === 8")
        page.evaluate("""() => { const w = document.getElementById('wall'); w.dataset.density = 'compact';
          for (const a of ['data-cols', 'data-fit', 'data-fold']) w.removeAttribute(a);
          document.querySelector('.card.orchestrator .phone-acts .remote').hidden = false; }""")
        got = page.evaluate("""() => { const c = document.querySelector('.card.orchestrator'); const s = getComputedStyle(c);
          const box = c.getBoundingClientRect(); const inner = box.right - parseFloat(s.paddingRight) - parseFloat(s.borderRightWidth);
          const at = (q) => c.querySelector(q).getBoundingClientRect(); const e = at('.epithet');
          return { short: Math.round(inner - at('.said').right), epithet: !e.height || (e.top >= at('.name').bottom - 3 && e.bottom <= at('.task').top + 3),
            tracks: s.gridTemplateColumns, foot: Math.round(box.bottom - at('.remote').bottom) }; }""")
        wall.check(abs(got["short"]) <= 1 and got["epithet"] and got["foot"] >= 0, f"served, {width} px: the orchestrator's text runs the card's width", got)
        page.close()


def wall_never_scrolls_700(wall):
    never_scrolls(wall, 700, 1000)


def wall_never_scrolls_960(wall):
    never_scrolls(wall, 960, 1000)


def wall_never_scrolls_1280(wall):
    never_scrolls(wall, 1280, 800)  # the panel leaves the cards 790 by 700 px


def wall_never_scrolls_1920(wall):
    never_scrolls(wall, 1920, 1000)


def wall_never_scrolls_2560(wall):
    never_scrolls(wall, 2560, 1300)


def wall_fits_while_dragged(wall):
    """An edge dragged across the breakpoints with 3, 7, 16 and 24 cards: the wall never runs wide or shows a hole on the
    way, settles with nothing wrong with it (GRID), and a second look at the same size changes nothing."""
    for n in (3, 7, 16, 24):
        page = app_wall(wall, 700, 1000, crowd(n), "B")
        # Every frame painted wider than the window, the one right after a resize too: the settled look comes 100 ms later.
        page.evaluate("""() => { window.__wide = []; addEventListener('resize', () => requestAnimationFrame(() => setTimeout(() => {
          const d = document.documentElement, w = document.getElementById('wall').dataset; if (d.scrollWidth > innerWidth) window.__wide.push([innerWidth, d.scrollWidth, w.placed, w.cols]); }))); }""")
        bad = []
        for width in [*range(700, 1960, 60), *range(1920, 690, -90), 1920, 960, 700, 1920, 700]:  # dragged there and back, then snapped
            page.set_viewport_size({"width": width, "height": 1000})
            laid(page)
            if wide := page.evaluate("window.__wide.splice(0)"):
                bad.append((width, "runs wide on the way", wide[0]))
            on = page.evaluate(FITTED)
            if on["holes"] or on["uneven"]:
                bad.append((width, "on the way", on["holes"], on["uneven"]))
            page.wait_for_timeout(130)
            laid(page)
            got = page.evaluate(FITTED)
            page.evaluate("dispatchEvent(new Event('resize'))")
            page.wait_for_timeout(130)
            again = page.evaluate(FITTED)
            wrong = {k: got[k] for k in GRID if got[k]}
            if wrong:
                bad.append((width, got["fit"], got["columns"], wrong))
            if [got[k] for k in ("fit", "columns", "folded")] != [again[k] for k in ("fit", "columns", "folded")]:
                bad.append((width, got["fit"], again["fit"], "changed on a second look"))
        wall.check(not bad, f"{n} cards, an edge dragged from 700 to 1920 and back: never a scrollbar, never a second thought", bad[:6])
        page.close()
    over = []
    for width, n in ((945, 8), (945, 14), (1920, 5), (1920, 14)):
        page = app_wall(wall, width, 1000, crowd(n), "B")
        page.evaluate("() => { window.__over = []; addEventListener('resize', () => requestAnimationFrame(() => setTimeout(() => { if (document.documentElement.scrollHeight > innerHeight) window.__over.push([innerHeight, document.documentElement.scrollHeight]); }))); }")
        for height in (*range(1000, 895, -5), *range(900, 1001, 20)):
            page.set_viewport_size({"width": width, "height": height})
            laid(page)
        if got := page.evaluate("window.__over"):
            over.append((width, n, len(got), got[0]))
        page.close()
    wall.check(not over, "the foot dragged up 100 px and back: the cards follow it, with no scrollbar on the way", over)



def same_cards(n):
    """The demo with `n` copies of its speaking session: every card alike, so
    the spare card Auto asks for adds no height of its own."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    one = next(s for s in demo["sessions"] if s["session_id"] == "demo-9-bm_fable")
    sessions = [{**one, "session_id": f"same-{i}"} for i in range(n)]
    return json.dumps({"at": demo["at"], "sessions": sessions, "speaking": None})


def bar_heights(page, width):
    """[comfortable, compact]: the bar's height in each size at `width`. Each size is picked, as in Settings, so the
    page fits the bar to it before the height is read: one size's fit says nothing of the other's (#1214)."""
    page.set_viewport_size({"width": width, "height": 2000})
    page.wait_for_function(f"innerWidth === {width}")
    tall = []
    for density in ("comfortable", "compact"):
        pick(page, density)
        tall.append(page.evaluate("Math.round(document.querySelector('.bar').getBoundingClientRect().height)"))
    return tall


def bar_of_comfortable(wall):
    """Auto measures the comfortable wall under the comfortable bar, which can
    be a line taller than the compact one it is looking at."""
    cards, body = 5, same_cards(5)
    page = wall.open(1400, 2000, cards, body)
    seen, width = [], None
    for w in range(700, 1500, 5):
        tall = bar_heights(page, w)
        if not seen or seen[-1][1:] != tall:
            seen.append([w, *tall])
        if tall[0] > tall[1] + 10:
            width = w
            break
    page.close()
    if width is None:
        wall.check(False, "a width where the comfortable bar is taller: from each width, [width, comfortable, compact]", seen)
        return
    page = wall.open(width, 2000, cards, body)
    pick(page, "auto")
    low, need, bad = 600, 2000, set()

    def worn(height):
        """What Auto wears in a window this tall, over four frames: read under the wrong bar, it goes back and forth."""
        resized(page, width, height)
        got = [page.evaluate(STATE)]
        for _ in range(3):
            page.evaluate("() => new Promise((r) => requestAnimationFrame(r))")
            got.append(page.evaluate(STATE))
        full = [g for g in got if g["density"] == "comfortable"]
        if any(g["scrolls"] for g in full):
            bad.add(height)
        return "comfortable" if full else "compact"

    ends = [worn(low), worn(need)]
    if ends != ["compact", "comfortable"]:
        wall.check(False, f"Auto goes from compact to comfortable between {low} and {need} px at {width}", ends)
        page.close()
        return
    # To the lowest window Auto wears comfortable in: read under too low a bar, the cards scroll there.
    while need - low > 2:
        mid = (low + need) // 2
        low, need = (low, mid) if worn(mid) == "comfortable" else (mid, need)
    for h in range(need, need + 41, 8):  # and on, past a row of the bar
        worn(h)
    wall.check(
        not bad,
        f"the comfortable bar decides, {cards} cards at {width} (from {need} px, bars {tall})",
        sorted(bad),
    )
    page.close()


def note_clear_of_exchange(wall):
    """A button's note on a compact card covers none of its text."""
    page = wall.open(945, 1000, 7)
    overlaps = page.evaluate(
        """() => {
      const hit = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
      const out = [];
      for (const card of document.querySelectorAll('.card')) {
        const note = card.querySelector('.note');
        note.textContent = 'Error: no tmux window named this session in the fleet session, so nothing was selected';
        const n = note.getBoundingClientRect();
        for (const el of card.querySelectorAll('.said p, .ask, .meta, .name, .task, .pill, .jump')) {
          const r = el.getBoundingClientRect();
          if (r.height && getComputedStyle(el).display !== 'none' && hit(n, r)) out.push(card.querySelector('.name').textContent + ' ' + el.className);
        }
        if (n.bottom > card.getBoundingClientRect().bottom) out.push(card.querySelector('.name').textContent + ' outside');
      }
      return out;
    }"""
    )
    got = page.evaluate(STATE)
    wall.check(
        not overlaps and not got["scrolls"], "compact notes clear of the text", overlaps
    )
    page.close()


DRAWER_OPEN = "document.getElementById('ledger').open"
# Shut, and its close event has run: focus moves in that event, a task after .open turns false.
DRAWER_SHUT = "!document.getElementById('ledger').open && !document.getElementById('ledger').contains(document.activeElement)"
ACTIVE = """() => {
  const a = document.activeElement;
  const card = a.closest('.card');
  return { id: a.id, cls: a.className, card: card ? card.querySelector('.name').textContent : null };
}"""


def ledger_view(**changes):
    """The ledger sample as a string, with `changes` laid over it."""
    view = json.loads((ROOT / "scripts/fixtures/ledger-demo.json").read_text())
    view.update(changes)
    return json.dumps(view)


def open_drawer(page):
    press_ledger(page)
    page.wait_for_selector("#ledger .ledger-content table, #ledger .empty-state")


def ledger_line_clear_of_text(wall):
    """A compact card's ledger line shows only for an exception mark (a
    guardrail chip or missed telemetry, #248), sits in the foot slot clear of
    every text and inside the card, and is gone while a note shows."""
    page = wall.open(1920, 1000, 16)
    got = page.evaluate(
        """() => {
      const hit = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
      const out = { lines: 0, marked: 0, overlaps: [], tall: new Set(), long: 0, chips: 0 };
      for (const card of document.querySelectorAll('.card')) {
        const line = card.querySelector('.ledger-line');
        out.tall.add(card.getBoundingClientRect().height.toFixed(1));
        if (line.querySelector('.chip:not([hidden]), .partial:not([hidden])')) out.marked++;
        if (getComputedStyle(line).display === 'none' || line.hidden) continue;
        out.lines++;
        const l = line.getBoundingClientRect();
        if (l.bottom > card.getBoundingClientRect().bottom) out.overlaps.push('outside');
        for (const el of card.querySelectorAll('.said p, .ask, .meta, .name, .task, .pill, .jump')) {
          const r = el.getBoundingClientRect();
          if (r.height && getComputedStyle(el).display !== 'none' && hit(l, r)) out.overlaps.push(el.className);
        }
        const short = card.querySelector('.r-short').textContent;
        if (short.split(' \u00b7 ').length > 3) out.long++;
        if (!card.querySelector('.chip').hidden) out.chips++;
        // A note takes the slot.
        card.querySelector('.note').textContent = 'Opened';
        if (getComputedStyle(line).display !== 'none') out.overlaps.push('shown with a note');
        card.querySelector('.note').textContent = '';
      }
      out.tall = [...out.tall];
      return out;
    }"""
    )
    ok = (
        got["lines"] == got["marked"] >= 4
        and not got["overlaps"]
        and got["long"] == 0
        and got["chips"] >= 3
    )
    wall.check(ok, "compact ledger lines clear of the text", got)
    page.close()


def receipt_text(wall):
    """Comfortable cards say the whole receipt; compact ones the top three;
    an all-zero session has no line."""
    page = wall.open(1920, 2000, 16)
    pick(page, "comfortable")
    page.wait_for_timeout(SETTLE_MS)
    got = page.evaluate(
        """() => {
      // A card by its name, or by its session (one with no face shows a medallion).
      const find = (name) => [...document.querySelectorAll('.card')].find((c) => c.querySelector('.name').textContent === name || c.dataset.key === name);
      const text = (name) => find(name).querySelector('.r-full').textContent;
      const visible = (name) => !find(name).querySelector('.ledger-line').hidden && getComputedStyle(find(name).querySelector('.ledger-line')).display !== 'none';
      return {
        hephaestus: text('Hephaestus'),
        techne: text('Techne'),
        zero: visible('Dokimasia'),
        none: visible('demo-14-medallion'),
        shortHidden: getComputedStyle(find('Techne').querySelector('.r-short')).display,
      };
    }"""
    )
    ok = (
        got["hephaestus"]
        == "+312 \u221240 lines \u00b7 2 commits \u00b7 1 PR \u00b7 1.2M tokens (86% cached)"
        and got["techne"].startswith("+1.5k \u2212310 lines \u00b7 6 commits \u00b7 2 PRs")
        and got["zero"] is False
        and got["none"] is False
        and got["shortHidden"] == "none"
    )
    wall.check(ok, "receipt lines: full when comfortable, absent when all zero", got)
    page.close()


PARTIAL_SENTENCE = "Some telemetry for this session was not received: klepsydra was not running for part of it."
PARTIAL_STATE = """() => {
  const marks = [...document.querySelectorAll('.partial')].filter((m) => !m.hidden);
  return marks.map((m) => {
    const line = m.closest('.ledger-line').getBoundingClientRect();
    const r = m.getBoundingClientRect();
    const card = m.closest('.card');
    return {
      text: m.textContent, tip: m.dataset.tip, label: m.getAttribute('aria-label'), role: m.getAttribute('role'),
      inside: r.width > 0 && r.left >= line.left - 0.5 && r.right <= line.right + 0.5,
      clipped: m.scrollWidth > m.clientWidth,
      oneLine: r.height < 24,
      cardTall: card.getBoundingClientRect().height.toFixed(1),
    };
  });
}"""


def partial_mark(wall):
    """A session whose ledger_partial is set wears a short mark, named in full,
    inside its ledger line in both densities; the rest wear none."""
    page = wall.open(1920, 2000, 16)
    for density in ("compact", "comfortable"):
        pick(page, density)
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(PARTIAL_STATE)
        one = len(got) == 1
        ok = (
            one
            and got[0]["text"] == "partial"
            and got[0]["tip"] == PARTIAL_SENTENCE
            and got[0]["label"] == PARTIAL_SENTENCE
            and got[0]["role"] == "img"
            and got[0]["inside"]
            and not got[0]["clipped"]
            and got[0]["oneLine"]
        )
        wall.check(ok, f"the partial mark is short, named in full and fits ({density})", got)
    page.close()


def chip_name(wall):
    """The chip's accessible name says what was refused; its short text is hidden from readers."""
    page = wall.open(1920, 1000, 16)
    chip = page.get_by_role("button", name="3 refused: tool calls a hook or config rule turned down")
    one = page.get_by_role("button", name="1 refused: tool call a hook or config rule turned down")
    got = page.evaluate(
        """() => [...document.querySelectorAll('.chip')].map((c) => [c.querySelector('.c-short').textContent, c.querySelector('.c-short').getAttribute('aria-hidden')])"""
    )
    four = page.get_by_role("button", name="4 refused: tool calls a hook or config rule turned down")
    ok = chip.count() == 1 and one.count() == 1 and four.count() == 1 and all(h == "true" for _, h in got)
    wall.check(ok, "the guardrail chip is named in full", [chip.count(), one.count(), got[:3]])
    page.close()


# The browser chip on each card: shown, its word, its tooltip, and whether it
# or the repo and branch chips beside it are cut.
BROWSER_CHIPS = """() => [...document.querySelectorAll('#wall > .card')].map((c) => {
  const chip = c.querySelector('.browser-chip');
  const cut = (sel) => [...c.querySelectorAll(sel)].filter((e) => e.checkVisibility()).some((e) => e.scrollWidth > e.clientWidth + 1);
  return {
    id: c.dataset.key,
    shown: chip.checkVisibility(),
    text: chip.textContent,
    title: chip.dataset.tip,
    cut: cut('.browser-chip span') || cut('.repo') || cut('.branch span'),
    inside: chip.getBoundingClientRect().right <= c.querySelector('.where').getBoundingClientRect().right + 0.5,
  };
})"""


def browser_chip(wall):
    """A card whose session holds the shared browser open shows a "browser" chip
    with its tooltip, uncut and leaving the repo and branch chips whole, at
    1920 comfortable and 945 compact; it goes when the mark does (#533)."""
    for width in (1920, 945):
        page = open_app(wall, width, 1000)
        held = page.snapshot["sessions"][0]["session_id"]
        snap = json.loads(json.dumps(page.snapshot))
        snap["sessions"][0]["browser"] = True
        if width == 945:
            snap["sessions"] = snap["sessions"][:6]  # more take the smallest card, which leaves its place to the session view
        send(page, snap)
        got = page.evaluate(BROWSER_CHIPS)
        mine = [g for g in got if g["id"] == held]
        others = [g for g in got if g["id"] != held]
        density = page.evaluate("document.getElementById('wall').dataset.density")
        ok = (len(mine) == 1 and mine[0]["shown"] and mine[0]["text"] == "browser"
              and mine[0]["title"] == "Using the shared Playwright browser"
              and not mine[0]["cut"] and mine[0]["inside"] and not any(g["shown"] for g in others))
        wall.check(ok, f"the holder's card alone shows the browser chip, whole, at {width} ({density})", [mine, density])
        snap["sessions"][0].pop("browser")
        send(page, snap)
        wall.check(not any(g["shown"] for g in page.evaluate(BROWSER_CHIPS)), f"the chip goes with the mark at {width}", None)
        page.close()


def drawer_opens_and_returns_focus(wall):
    """The header button and a chip open the Ledger; Esc and Close shut it
    and focus goes back to the opener."""
    page = comfortable(wall, 1920, 16)  # the smallest cards have no chip
    page.focus("#ledger-open")
    page.keyboard.press("Enter")
    page.wait_for_selector("#ledger .ledger-content table")
    first = page.evaluate("document.activeElement.id")
    wall.check(first == "ledger-title", "the drawer opens with focus on its title", first)
    named = page.get_by_role("dialog", name="Ledger").count()
    docked = page.evaluate("document.querySelector('#ledger:modal') === null && document.getElementById('ledger').dataset.mode === 'docked'")
    page.keyboard.press("Escape")
    page.wait_for_function(DRAWER_SHUT)
    from_button = page.evaluate(ACTIVE)
    wall.check(
        named == 1 and docked and from_button["id"] == "ledger-open",
        "the Ledger button opens a named panel, docked at 1920; Esc returns focus to it",
        [named, docked, from_button],
    )

    chip = page.locator(".card[data-key='demo-2-af_bella'] .chip")
    chip.focus()
    page.keyboard.press("Enter")
    page.wait_for_selector("#ledger .scope")
    scope = page.inner_text("#ledger .scope")
    blocked = page.locator("#ledger-blocked-table tbody tr")
    who = {c.inner_text() for c in page.locator("#ledger-blocked-table tbody tr td:nth-child(2)").all()}
    page.click("#ledger .side-close")
    page.wait_for_function(DRAWER_SHUT)
    from_chip = page.evaluate(ACTIVE)
    ok = (
        "Showing Kallos only" in scope
        and blocked.count() == 3
        and who == {"Kallos"}
        and from_chip["card"] == "Kallos"
        and "chip" in from_chip["cls"]
    )
    wall.check(ok, "a chip opens the ledger for its session; Close returns focus", [scope, blocked.count(), who, from_chip])

    chip.click()
    page.wait_for_selector("#ledger .scope")
    page.focus("#ledger .scope button")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelectorAll('#ledger-blocked-table tbody tr').length === 5")
    inside = page.evaluate("document.getElementById('ledger').contains(document.activeElement) && document.activeElement.id")
    wall.check(inside == "ledger-title", "Show all keeps focus inside the dialog, on its title", inside)
    page.keyboard.press("Escape")
    page.wait_for_function(DRAWER_SHUT)

    # An opener that stops being drawn while the drawer is open (a compact
    # card's note hides its ledger line) hands focus to the Ledger button.
    chip.click()
    page.wait_for_selector("#ledger .scope")
    page.evaluate("[...document.querySelectorAll('.card')].find(c => c.dataset.key === 'demo-2-af_bella').querySelector('.ledger-line').style.setProperty('display', 'none')")
    page.keyboard.press("Escape")
    page.wait_for_function(DRAWER_SHUT)
    fallback = page.evaluate(ACTIVE)
    wall.check(fallback["id"] == "ledger-open", "a hidden opener gives focus to the Ledger button", fallback)
    page.close()


def drawer_tables(wall):
    """Every chart has its table: tokens by character is one table whose bar
    is decoration; attribution, the guardrail log and the figures are text."""
    page = wall.open(960, 1000, 16)
    open_drawer(page)
    got = page.evaluate(
        """() => {
      const d = document.getElementById('ledger');
      const t = document.getElementById('ledger-characters-table');
      const heads = [...t.tHead.rows[0].cells].map((c) => [c.textContent, c.getAttribute('aria-hidden')]);
      const rows = [...t.tBodies[0].rows].map((r) => [r.cells[0].textContent, r.cells[1].getAttribute('aria-hidden'), r.cells[1].querySelectorAll('.fill').length, r.cells[2].textContent]);
      const tables = [...d.querySelectorAll('table')].map((x) => [x.querySelector('caption').textContent, [...x.querySelectorAll('thead th')].map((h) => h.textContent)]);
      const colour = getComputedStyle(d.querySelector('.fill')).backgroundColor;
      const textOnAccent = [...d.querySelectorAll('td, th, dd, dt, p, h3')].some((e) => getComputedStyle(e).color === colour && colour !== getComputedStyle(d).color);
      const fills = [...d.querySelectorAll('.fill')].map((f) => f.getBoundingClientRect().height);
      return { heads, rows, tables, textOnAccent, fills, links: d.querySelectorAll('a, [href]').length,
               cost: [...d.querySelectorAll('.cost')].map((c) => c.textContent),
               scrollsX: d.scrollWidth > d.clientWidth };
    }"""
    )
    names = [t[0] for t in got["tables"]]
    ok = (
        got["heads"][0] == ["Character", None]
        and got["heads"][1][1] == "true"
        and got["heads"][2][0] == "Tokens"
        and len(got["rows"]) >= 10
        and all(r[1] == "true" and r[2] == 1 and r[3].replace(",", "").isdigit() for r in got["rows"])
        and "Tokens today by character" in names
        and "Tokens today by model" in names
        and "Tokens today by skill" in names
        and "Tokens today by plugin" in names
        and "Tokens today by MCP server" in names
        and "Tool calls refused today, one a row" in names
        and all(h for t in got["tables"] for h in t[1][:1])
        and not got["textOnAccent"]
        and set(got["fills"]) == {8}
        and got["links"] == 0
        and len(got["cost"]) == 1
        and got["cost"][0].startswith("\u2248 $")
        and "not your bill" in got["cost"][0]
        and "local list-price estimate" in got["cost"][0]
        and "Console usage page or claude.ai usage settings" in got["cost"][0]
        and not got["scrollsX"]
    )
    wall.check(ok, "the drawer's tables, bars and cost line", {k: got[k] for k in ("heads", "cost", "textOnAccent", "links")} | {"tables": names, "rows": len(got["rows"])})
    # Each row's name as a reader hears it (the visually hidden text, else the
    # cell's), the words on screen, and the tooltip.
    rows = page.evaluate(
        """() => [...document.querySelectorAll('#ledger-characters-table tbody tr')].map((r) => {
      const c = r.cells[0];
      const shown = c.querySelector('[aria-hidden="true"]');
      return [c.querySelector('.visually-hidden')?.textContent ?? c.textContent, shown ? shown.textContent : c.textContent, c.querySelector('[data-tip]')?.dataset.tip ?? null];
    })"""
    )
    # Every session counts under its face's row; only the earlier one with no face and no card is Other.
    other = "Other sessions: 1 with no character"
    names = [r[0] for r in rows]
    cdp = page.context.new_cdp_session(page)
    tree = [n for n in cdp.send("Accessibility.getFullAXTree")["nodes"] if not n.get("ignored")]
    cdp.detach()
    cells = [n.get("name", {}).get("value", "") for n in tree if n.get("role", {}).get("value") == "cell"]
    # The tooltip sits on hidden words, so it is never read again as a description.
    described = [n.get("description", {}).get("value") for n in tree]
    ok = (
        rows[-1] == [other, "Other sessions", other]
        and names.count(other) == 1
        and cells.count(other) == 1
        and other not in described
        and not any(" :" in c or c.count("Other sessions") > 1 for c in cells)
        and not any("Earlier" in n for n in names)
        and "Techne" in names
        and "Aidos" in names
    )
    wall.check(ok, "tokens by character: a row a face, one Other sessions row last, named once", [rows, [c for c in cells if "Other" in c]])
    models = page.evaluate(
        """() => [...document.querySelectorAll('#ledger-models-table tbody tr')].map((r) => [...r.cells].map((c) => c.textContent))"""
    )
    heads = page.evaluate("[...document.querySelectorAll('#ledger-models-table thead th')].map((h) => h.textContent)")
    ok = (
        heads == ["Model", "Tokens", "Estimate"]
        and [m[0] for m in models] == ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5"]
        and all(m[1].replace(",", "").isdigit() and m[2].startswith("$") for m in models)
    )
    wall.check(ok, "tokens by model: a real table, largest first, with an estimate", [heads, models])
    text = page.inner_text("#ledger")
    labels = (
        "third-party (names redacted by Claude Code)" in text
        and "custom (names redacted by Claude Code)" in text
        and "\u2014" not in text
    )
    wall.check(labels, "redacted attribution names are labelled, no em-dash", labels)
    page.close()


def faces_in_the_ledger(wall):
    """Tokens by character: sessions of one face share its row, and a session
    keeps its character's row after its card leaves the wall (today's file
    keeps each session's face)."""
    fleet = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    cast = json.loads((ROOT / "src/fleet/themes/kourai.json").read_text())["characters"]
    gone, twin = (fleet["sessions"][n] for n in (1, 2))
    twin["face"] = gone["face"]
    view = json.loads(ledger_view())
    view["day"]["faces"][twin["session_id"]] = gone["face"]
    tokens = [sum(view["day"]["sessions"][s["session_id"]]["tokens"].values()) for s in (gone, twin)]
    view["guardrails"] = [{"at": view["guardrails"][0]["at"], "session_id": gone["session_id"], "tool_name": "Bash", "source": "hook"}]
    view["guardrails_total"] = 1
    fleet["sessions"].remove(gone)
    page = wall.open(960, 1000, 8, fixture=json.dumps(fleet), ledger=json.dumps(view))
    open_drawer(page)
    rows = page.evaluate(
        """() => [...document.querySelectorAll('#ledger-characters-table tbody tr')].map((r) =>
          [r.cells[0].querySelector('.visually-hidden')?.textContent ?? r.cells[0].textContent, r.cells[2].textContent])"""
    )
    blocked = page.locator("#ledger-blocked-table tbody tr td:nth-child(2)").all_inner_texts()
    page.close()
    name = cast[gone["face"]]["name"]
    ok = min(tokens) > 0 and [r for r in rows if r[0].startswith(name)] == [[name, f"{sum(tokens):,}"]] and blocked == [name]
    wall.check(ok, "sessions of one face share its Ledger row, one gone from the wall included", [rows, blocked, tokens])


def drawer_states(wall):
    """No tokens today: the empty state names the README section and links
    nowhere. A taken port: the notice shows the receiver's error."""
    empty = ledger_view(
        day={"version": 1, "day": "2026-10-21", "sessions": {}, "guardrails": [], "attribution": {}, "no_session": 0},
        guardrails=[],
        guardrails_total=0,
    )
    # No receipts on the cards either: nothing has ever been exported.
    fleet = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    for session in fleet["sessions"]:
        session.pop("ledger", None)
    page = wall.open(960, 1000, 8, fixture=json.dumps(fleet), ledger=empty)
    open_drawer(page)
    text = page.inner_text("#ledger .ledger-content")
    links = page.locator("#ledger a, #ledger [href]").count()
    tables = page.locator("#ledger-characters-table").count()
    ok = "\u201cThe ledger\u201d" in text and "README" in text and links == 0 and tables == 0
    wall.check(ok, "empty state names the README section, no link", [text[:120], links, tables])
    page.close()

    # An empty day, but the cards' receipts show telemetry worked before (the next morning).
    page = wall.open(960, 1000, 8, ledger=empty)
    open_drawer(page)
    text = page.inner_text("#ledger .ledger-content")
    ok = "No token counts yet today." in text and "README" not in text
    wall.check(ok, "an empty morning with earlier receipts gives no setup advice", text[:120])
    page.close()

    error = "Only one usage of each socket address is normally permitted. (os error 10048)"
    taken = ledger_view(receiver={"addr": "127.0.0.1:4318", "listening": False, "error": error})
    page = wall.open(960, 1000, 8, ledger=taken)
    open_drawer(page)
    notice = page.inner_text("#ledger .notice")
    ok = "127.0.0.1:4318" in notice and error in notice and "not receiving" in notice
    wall.check(ok, "a taken port shows the receiver's error", notice)
    page.close()

    no_tokens = ledger_view(
        day={"version": 1, "day": "2026-10-21", "sessions": {}, "guardrails": [], "attribution": {}, "no_session": 0},
    )
    page = wall.open(960, 1000, 8, ledger=no_tokens)
    open_drawer(page)
    text = page.inner_text("#ledger .ledger-content")
    ok = "No token counts yet today." in text and "README" not in text and page.locator("#ledger-blocked-table").count() == 1
    wall.check(ok, "blocked calls but no tokens: no telemetry-off advice", text[:160])
    page.close()

    # Blocked calls from sessions no longer on the wall: a recorded face
    # still names its character; with none the row says "Earlier session".
    view = json.loads(ledger_view())
    day = view["day"]
    for id_, face in (("cleared-0001", "af_heart"), ("gone-0002", None)):
        day["sessions"][id_] = {"tokens": {"input": 5}}
        if face:
            day["faces"][id_] = face
    view["guardrails"] = [
        {"at": 1792530000 + i, "session_id": id_, "tool_name": "Bash", "source": "config"}
        for i, id_ in enumerate(("cleared-0001", "gone-0002"))
    ]
    view["guardrails_total"] = 2
    page = wall.open(960, 1000, 8, ledger=json.dumps(view))
    open_drawer(page)
    who = sorted(c.inner_text() for c in page.locator("#ledger-blocked-table tbody tr td:nth-child(2)").all())
    wall.check(who == ["Cupid", "Earlier session"], "a cleared session's blocked calls keep its character", who)
    page.close()

    # A read that fails after Show all keeps focus in the dialog too.
    page = comfortable(wall, 1920, 16)  # the smallest cards have no chip
    page.locator(".card[data-key='demo-2-af_bella'] .chip").click()
    page.wait_for_selector("#ledger-show-all")
    page.unroute("**/ledger-demo.json")
    page.route("**/ledger-demo.json", lambda r: r.abort())
    page.focus("#ledger-show-all")
    page.keyboard.press("Enter")
    page.wait_for_selector("#ledger .ledger-content .notice")
    kept = page.evaluate("document.activeElement.id")
    wall.check(kept == "ledger-title", "a failed read keeps focus in the dialog", kept)
    page.close()

    page = wall.open(960, 1000, 8)
    open_drawer(page)
    quiet = page.locator("#ledger .notice").count() == 0
    wall.check(quiet, "no notice while the receiver is listening", quiet)
    page.close()


def drawer_follows_snapshots(wall):
    """Each snapshot reads the ledger again while the drawer is open, and not once it is shut."""
    page = wall.open(960, 1600, 8)  # tall enough that no card folds or hides its ledger line
    open_drawer(page)
    seen = wall.ledger_requests
    deadline = 20000
    waited = 0
    while wall.ledger_requests <= seen and waited < deadline:
        page.wait_for_timeout(250)
        waited += 250
    again = wall.ledger_requests > seen
    page.keyboard.press("Escape")
    page.wait_for_function(DRAWER_SHUT)

    # A repaint keeps focus where it was inside the drawer.
    page.locator(".card[data-key='demo-2-af_bella'] .chip").click()
    page.wait_for_selector("#ledger-show-all")
    page.focus("#ledger-show-all")
    seen = wall.ledger_requests
    waited = 0
    while wall.ledger_requests <= seen and waited < deadline:
        page.wait_for_timeout(250)
        waited += 250
    page.wait_for_timeout(300)
    kept = page.evaluate("document.activeElement?.id")
    wall.check(wall.ledger_requests > seen and kept == "ledger-show-all", "a snapshot keeps focus inside the open drawer", [seen, wall.ledger_requests, kept])
    page.keyboard.press("Escape")
    page.wait_for_function(DRAWER_SHUT)
    shut = wall.ledger_requests
    page.wait_for_timeout(6000)
    wall.check(again and wall.ledger_requests == shut, "an open drawer refetches on a snapshot, a shut one does not", [seen, shut, wall.ledger_requests])
    page.close()


# A card's visible portrait button: its figure (or idle loop), or in Compact its face.
OPENER = ".card .look:visible"


def comfortable(wall, width, cards):
    """A Comfortable wall too low for its cards, which scrolls: each card as tall as its content (#968)."""
    page = wall.open(width, 500, cards)
    page.set_default_timeout(5000)
    pick(page, "comfortable")
    page.wait_for_timeout(SETTLE_MS)
    return page


# Every line of words and button mark on the cards, from two screenshots: as they are, and with the words clear. The second
# is what each stands on; where the two are the same along a line, something covers it. What reads under its least contrast
# (4.5, large text and marks 3), is covered, or is off the page, as [card, what, words, contrast or why].
CARDS_READ = """async ([shot, inked]) => {
  const bitmap = async (b64) => createImageBitmap(await (await fetch(`data:image/png;base64,${b64}`)).blob());
  const img = await bitmap(shot);
  const make = (w, h) => Object.assign(document.createElement('canvas'), { width: w, height: h }).getContext('2d', { willReadFrequently: true });
  const c = make(img.width, img.height), dot = make(1, 1);
  c.drawImage(img, 0, 0);
  const ink = make(img.width, img.height);
  ink.drawImage(await bitmap(inked), 0, 0);
  // The longest stretch of a line in which the words change nothing, in px.
  const blank = (r) => {
    const x = Math.floor(r.left), y = Math.floor(r.top), w = Math.ceil(r.right) - x, h = Math.max(1, Math.ceil(r.bottom) - y);
    const a = c.getImageData(x, y, w, h).data, b = ink.getImageData(x, y, w, h).data;
    let run = 0, most = 0;
    for (let i = 0; i < w; i++) {
      let drawn = false;
      for (let j = 0; j < h && !drawn; j++) { const k = (j * w + i) * 4; drawn = Math.abs(a[k] - b[k]) + Math.abs(a[k + 1] - b[k + 1]) + Math.abs(a[k + 2] - b[k + 2]) > 24; }
      run = drawn ? 0 : run + 1;
      most = Math.max(most, run);
    }
    return most;
  };
  const rgb = (color) => { dot.clearRect(0, 0, 1, 1); dot.fillStyle = color; dot.fillRect(0, 0, 1, 1); return dot.getImageData(0, 0, 1, 1).data; };
  const lin = (v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  const over = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  const low = [];
  let seen = 0;
  const test = (card, what, words, color, rect, least) => {
    if (rect.right - rect.left < 3 || rect.bottom - rect.top < 3) return;
    if (rect.left < 0 || rect.top < 0 || rect.right > img.width || rect.bottom > img.height) return void low.push([card.dataset.key, what, words.slice(0, 24), 'off the page']);
    const [x0, x1, y0, y1] = [rect.left, rect.right, rect.top, rect.bottom];
    seen++;
    const own = lum(rgb(color)), got = [];
    for (let i = 0; i <= 12; i++) for (const f of [0.25, 0.5, 0.75]) {
      const x = Math.min(img.width - 1, Math.floor(x0 + ((x1 - x0 - 1) * i) / 12)), y = Math.floor(y0 + (y1 - y0) * f);
      got.push(over(own, lum(c.getImageData(x, y, 1, 1).data)));
    }
    got.sort((a, b) => a - b);
    const r = got[Math.floor(got.length * 0.1)]; // a line or an edge under a word or two is no ground
    if (r < least) low.push([card.dataset.key + ' ' + card.className.match(/tone-\\w+/)[0], what, words.slice(0, 24), +r.toFixed(2)]);
  };
  for (const card of document.querySelectorAll('#wall > .card')) {
    if (!card.checkVisibility()) continue;
    // On the smallest card a note, an End to undo or a wrap-up line lies over its rows, by design.
    const lid = document.querySelector('#wall[data-fit="brief"]') && [...card.querySelectorAll('.note, .ending, .wrapup')].find((e) => e.checkVisibility() && e.textContent.trim());
    const under = lid?.getBoundingClientRect(), lines = [];
    const overArt = card.matches('.wall:not([data-density="compact"]) > .orchestrator.has-stand:not(.slim)'); // ringed, as `ringed` reads them (lead_reads)
    const keys = [...card.querySelectorAll('button:not(.look)')].filter((b) => b.checkVisibility({ visibilityProperty: true, opacityProperty: true })).map((el) => { const { left, right, top, bottom } = el.getBoundingClientRect(); return { el, left, right, top, bottom }; });
    const walk = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const el = n.parentElement, s = getComputedStyle(el), size = parseFloat(s.fontSize);
      if (!n.data.trim() || !el.checkVisibility({ visibilityProperty: true, opacityProperty: true }) || size < 6 || el.closest('.visually-hidden, .crew-line, svg')) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      let clip = { left: -Infinity, right: Infinity, top: -Infinity, bottom: Infinity };
      for (let p = el; p && p !== card.parentElement; p = p.parentElement) {
        if (getComputedStyle(p).overflowX === 'visible' || getComputedStyle(p).display === 'contents') continue;
        const b = p.getBoundingClientRect();
        clip = { left: Math.max(clip.left, b.left), right: Math.min(clip.right, b.right), top: Math.max(clip.top, b.top), bottom: Math.min(clip.bottom, b.bottom) };
      }
      const large = size >= 24 || (size >= 18.66 && +s.fontWeight >= 700);
      for (const line of range.getClientRects()) {
        const box = { left: Math.max(clip.left, line.left), right: Math.min(clip.right, line.right), top: Math.max(clip.top, line.top), bottom: Math.min(clip.bottom, line.bottom) };
        if (box.bottom - box.top < size * 0.8 || box.right - box.left < size * 0.3) continue; // a line the clamp hides, or a sliver of one
        if (lid && !lid.contains(el) && box.bottom > under.top && box.right > under.left && box.left < under.right) continue;
        if (!(overArt && el.closest('header, .meta, .ask, .said, .wrapup, .herald'))) test(card, el.className || el.tagName, n.data.trim(), s.color, box, large ? 3 : 4.5);
        // Two words in one place garble each other, whatever each reads at alone.
        const on = lines.find((l) => l.el !== el && Math.min(l.right, box.right) - Math.max(l.left, box.left) > 4 && Math.min(l.bottom, box.bottom) - Math.max(l.top, box.top) > 5);
        if (on) low.push([card.dataset.key, el.className || el.tagName, n.data.trim().slice(0, 24), `over ${on.el.className || on.el.tagName}`]);
        lines.push({ el, ...box });
        const key = keys.find((k) => !k.el.contains(el) && Math.min(k.right, box.right) - Math.max(k.left, box.left) > 3 && Math.min(k.bottom, box.bottom) - Math.max(k.top, box.top) > 3);
        if (key) low.push([card.dataset.key, el.className || el.tagName, n.data.trim().slice(0, 24), `over the button ${key.el.className}`]);
        const gap = box.left < 0 || box.right > img.width || box.top < 0 || box.bottom > img.height ? 0 : blank(box);
        if (gap > Math.max(3 * size, 18)) low.push([card.dataset.key, el.className || el.tagName, n.data.trim().slice(0, 24), `${gap} px of ${Math.round(box.right - box.left)} not drawn`]);
      }
    }
    for (const b of card.querySelectorAll('.ask .badge, .pill .badge')) {
      const shape = b.querySelector('.shape');
      if (b.checkVisibility() && shape && !(overArt && b.closest('.ask'))) test(card, 'badge in ' + b.closest('.ask, .pill').className, '', getComputedStyle(shape).fill, { left: b.getBoundingClientRect().left - 5, right: b.getBoundingClientRect().left - 1, top: b.getBoundingClientRect().top, bottom: b.getBoundingClientRect().bottom }, card.matches('.dim') ? 0 : 1.5); // its words say it too: it only has to show
    }
    for (const b of card.querySelectorAll('button.menu, button.play, .jump')) {
      const svg = b.querySelector('svg');
      if (!b.checkVisibility({ visibilityProperty: true, opacityProperty: true })) continue;
      if (svg) test(card, 'mark of ' + b.className, '', getComputedStyle(b).color, svg.getBoundingClientRect(), 3);
      else if (parseFloat(getComputedStyle(b).fontSize) === 0) test(card, 'mark of ' + b.className, '', getComputedStyle(b).color, b.getBoundingClientRect(), 3);
    }
  }
  return { seen, low };
}"""
# With the words clear, a screenshot is what they stand on.
WORDS_CLEAR = "#wall * { -webkit-text-fill-color: transparent !important; text-shadow: none !important; transition: none !important; } #wall button svg, #wall .jump::before { visibility: hidden !important; }"


def every_kind(lead, speaker=0):
    """One card of each kind, the orchestrator first and `lead` in state: with a crew of seven, refused calls and missed
    telemetry. The one at `speaker` is being read aloud."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    by = {s["session_id"]: s for s in demo["sessions"]}
    crew = {"agents": 4, "shells": 3}
    chips = {"ledger_partial": True}
    refused = {**by["demo-11-am_fenrir"]["ledger"], "guardrail_rejects": 3}
    states = {"needs_you": {"reason": "approve Bash"}, "error": {"reason": "overloaded", "error": "API error: overloaded (529). The turn stopped."}, "working": {"reason": None}}
    out = [
        {**by["demo-1-am_michael"], "status": lead, "background": crew, "ledger": refused, **chips, **states[lead]},
        {**by["demo-11-am_fenrir"], "background": crew, "ledger": refused, **chips},
        {**by["demo-15-af_heart"], "name": None, "tmux": None},
        {**by["demo-6-af_nova"], "tmux": {**by["demo-6-af_nova"]["tmux"], "socket": by["demo-2-af_bella"]["tmux"]["socket"]}, "background": crew, "ledger": refused, **chips},
        {**by["demo-2-af_bella"], "ledger": refused, **chips},
        by["demo-5-bf_isabella"], by["demo-7-af_aoede"], by["demo-8-am_puck"], by["demo-14-medallion"],
    ]
    snap = shifted({"at": demo["at"], "sessions": out, "speaking": None}, int(time.time()) - demo["at"])
    now = time.time()
    return snap | {"speaking": {"session_id": out[speaker]["session_id"], "envelope": [0.5] * 6000, "started_at": now, "ends_at": now + 300}}


def ringed_low(page, need="task"):
    """What on the orchestrator's card reads too low over his art: 4.5:1, the name and the icons 3:1. Too few words found, or none
    of `need`, is low too. An icon's thin strokes ink no whole pixel at 1x, so there it is not read; at 2x it must be."""
    got = ringed(page)
    if page.evaluate("devicePixelRatio") < 2:
        got = {k: v for k, v in got.items() if v or not k.endswith(" icon")}
    low = {k: v for k, v in got.items() if not v or v < (3 if k in ("name", "herald-name") or k.endswith(" icon") else 4.5)}
    low.pop("mark icon", None)  # the sign beside a question has an edge of its own, and the words say it (test_phone_browser.py check_lead)
    return low or ({} if len(got) >= 5 and need in got else {"found": got})


def cards_read(wall, look):
    """In `look`, every word and mark of every kind of card reads on the pixels under it (4.5:1, large text and marks 3:1),
    dark and light, with a menu hovered, a refused chip hovered, an End that may be undone and a note. The state is the
    card's own surface, the task leads, and the focus rings show."""
    width, height = {"brief": (960, 640)}.get(look, (1920, 1400))
    for theme in ("kourai", "professions", "dicebear"):
        page = wall.browser.new_page(viewport={"width": width, "height": height}, reduced_motion="reduce")
        watch(page)
        page.add_init_script(f"window.__layout = 'E'; window.__savedTheme = '{theme}';")
        page.add_init_script(TAURI_STUB % json.dumps(every_kind("needs_you")))
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
        painted(page, "document.querySelectorAll('#wall > .card').length === 9")
        if look != "brief":
            pick(page, look)
        page.wait_for_timeout(SETTLE_MS)
        asking, failed = (f'#wall > .card[data-key="{k}"]' for k in ("demo-11-am_fenrir", "demo-6-af_nova"))

        def show(lead, speaker=0, asked=None):
            """`lead`'s wall; a new ask may open Needs you over a narrow one, which Escape shuts."""
            snap = every_kind(lead, speaker)
            page.evaluate("(s) => window.__channel.onmessage(s)", with_wrapup(snap, asked) if asked else snap)
            drawn(page)
            page.wait_for_timeout(200)
            if page.evaluate("document.getElementById('needs').matches(':modal')"):
                page.keyboard.press("Escape")
                page.wait_for_function("!document.getElementById('needs').open")
                page.wait_for_timeout(250)

        def lead_reads(at, need="task"):
            """The words on the orchestrator's full card lie over his art, each letter ringed: they are read with the ring."""
            if look == "comfortable" and page.evaluate("Boolean(document.querySelector('#wall > .card.orchestrator.has-stand:not(.slim)'))"):
                low = ringed_low(page, need)
                wall.check(not low, f"{look}, {theme}, {at}: every word on his card reads over his art", low)

        def read(at, held=False):
            """What reads too low on the wall as it is; with `held`, its stopped animations stay where they are."""
            moving = "allow" if held else "disabled"
            page.wait_for_timeout(60)
            still = page.add_style_tag(content="#wall * { transition: none !important; text-shadow: none !important; } .tip-box { display: none !important; }")  # a tooltip may lie over words
            inked = base64.b64encode(page.screenshot(animations=moving)).decode()
            clear = page.add_style_tag(content=WORDS_CLEAR)
            shot = base64.b64encode(page.screenshot(animations=moving)).decode()
            for style in (clear, still):
                style.evaluate("(s) => s.remove()")
            got = page.evaluate(CARDS_READ, [shot, inked])
            wall.check(got["seen"] > 30 and not got["low"], f"{look}, {theme}, {at}: every word and mark on the cards reads", got["low"] or got["seen"])

        for scheme in ("dark", "light"):
            wear_scheme(page, scheme)
            show("needs_you")
            read(scheme)
            lead_reads(scheme)
            fit = page.evaluate("document.getElementById('wall').dataset.fit ?? null")
            if look == "brief":
                wall.check(fit == "brief", f"{theme}: the smallest cards are the ones read", fit)
            if theme == "kourai":
                show("error")
                read(f"{scheme}, the orchestrator in error")
                lead_reads(f"{scheme}, the orchestrator in error", "error")
                card_signs(wall, page, look, scheme, asking, failed)
                for speaker, card in ((1, asking), (3, failed)):
                    show("error", speaker)
                    crew_signs(wall, page, look, scheme, card)
                show("needs_you", asked=WRAPUP_SAMPLE["answers"])
                read(f"{scheme}, wrapping up")
                lead_reads(f"{scheme}, wrapping up", "wrapup")
                show("needs_you")
                # An arrival as the app plays it, with motion and without, stopped halfway: what it hides, it hides itself.
                for motion in ("no-preference", "reduce"):
                    page.emulate_media(reduced_motion=motion)
                    held = page.evaluate("""() => { const wall = document.getElementById('wall');
                      for (const c of wall.querySelectorAll(':scope > .card')) { c.querySelector('.herald-name').textContent ||= c.querySelector('.name').textContent; c.classList.add('arriving'); }
                      for (const a of wall.getAnimations({ subtree: true })) { a.pause(); a.currentTime = 1500; }
                      return [...wall.querySelectorAll('.herald')].filter((h) => h.checkVisibility() && getComputedStyle(h).opacity === '1').length; }""")
                    read(f"{scheme}, arriving, {motion}", held=True)
                    if motion != "reduce":  # the same banner, which a calm arrival has put away by the time it is read
                        lead_reads(f"{scheme}, arriving", "herald-epithet")
                    wall.check(held >= 9, f"{look}, {scheme}, {motion}: the banners were up", held)
                    page.evaluate("() => { for (const c of document.querySelectorAll('#wall > .arriving')) c.classList.remove('arriving'); }")
            if look == "comfortable" and scheme == "light":
                # Every name of the cast arrives whole on the narrowest cards, clear of the menu button.
                cast = [c["name"] for c in json.loads((ROOT / f"src/fleet/themes/{theme}.json").read_text())["characters"].values()]
                for narrow in (960, 420):
                    page.set_viewport_size({"width": narrow, "height": height})
                    page.wait_for_timeout(SETTLE_MS)
                    got = page.evaluate("""(cast) => { const cards = [...document.querySelectorAll('#wall > .card.has-menu')], cut = [];
                      for (const c of cards) { const name = c.querySelector('.herald-name'), was = name.textContent; c.classList.add('arriving');
                        const past = c.querySelector('.herald').getBoundingClientRect().right - c.querySelector('button.menu').getBoundingClientRect().left;
                        for (const n of cast) { name.textContent = n; if (name.scrollWidth > name.clientWidth || past > 0) cut.push([n, c.offsetWidth, name.scrollWidth, name.clientWidth, Math.round(past)]); }
                        name.textContent = was; c.classList.remove('arriving'); }
                      return { cards: cards.length, cut }; }""", cast)
                    wall.check(got["cards"] >= 5 and len(cast) >= 5 and not got["cut"], f"{theme}, {narrow}: every name of the cast arrives whole, clear of the card's menu", [got["cards"], len(cast), got["cut"][:4]])
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(SETTLE_MS)
            for card in (asking, failed):
                page.locator(f"{card} .menu").hover()
                read(f"{scheme}, {'asking' if card == asking else 'in error'}, its menu hovered")
                if look != "brief":
                    page.locator(f"{card} .chip").hover()
                    read(f"{scheme}, {'asking' if card == asking else 'in error'}, its chip hovered")
            page.mouse.move(2, 2)
        for card in (asking, failed):
            page.locator(f"{card} .menu").click()
            page.locator('#session-menu [data-act="end"]').click()
            page.wait_for_selector("#end-dialog .end-confirm:not([aria-disabled='true'])")
            page.wait_for_timeout(600)
            page.locator("#end-dialog .end-confirm").click()
            page.wait_for_selector(f"{card} .undo", state="visible")
            read(f"light, {'asking' if card == asking else 'in error'}, its End to undo")
            page.locator(f"{card} .undo").click()
            page.evaluate("(q) => { document.querySelector(q + ' .note').textContent = 'That window is gone'; }", card)
            page.wait_for_timeout(SETTLE_MS)  # the undo's own line is off the screen by then, on a busy machine too
            read(f"light, {'asking' if card == asking else 'in error'}, a note")
            # The app clears a note after 8 s, which on a busy machine fell into the next card's reading.
            page.evaluate("(q) => { document.querySelector(q + ' .note').textContent = ''; }", card)
        page.close()


def card_signs(wall, page, look, scheme, asking, failed):
    """What carries a card's state, which text leads, and that a focus ring shows on the card, in it, and on the wall."""
    got = page.evaluate("""([look, asking, failed]) => {
      const dot = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
      const rgb = (color) => { dot.clearRect(0, 0, 1, 1); dot.fillStyle = color; dot.fillRect(0, 0, 1, 1); return [...dot.getImageData(0, 0, 1, 1).data]; };
      const lin = (v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
      const lum = (color) => { const [r, g, b] = rgb(color); return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b); };
      const over = (a, b) => +((Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05)).toFixed(2);
      const root = getComputedStyle(document.documentElement), css = (e) => getComputedStyle(e), at = (q) => document.querySelector(q);
      const sign = (q) => css(look === 'comfortable' ? at(q + ' > .actions') : at(q)).backgroundColor;
      const size = (e) => parseFloat(css(e).fontSize);
      const ring = (e, ground) => { e.focus({ focusVisible: true }); return css(e).outlineStyle === 'none' || parseFloat(css(e).outlineWidth) < 1 ? 0 : over(css(e).outlineColor, ground); };
      const off = at('#wall > .card[data-key="demo-15-af_heart"] .jump');
      const lead = at('#wall > .card.orchestrator'), marks = lead.querySelector('.marks'), more = lead.querySelector('.more'), waves = lead.querySelector('.waves circle');
      const shown = (e) => Boolean(e?.checkVisibility() && e.getBoundingClientRect().width > 4);
      return {
        amber: rgb(sign(asking)).join() === rgb(root.getPropertyValue('--fill-needs')).join(), red: rgb(sign(failed)).join() === rgb(root.getPropertyValue('--danger-bg')).join(),
        tint: rgb(css(lead).backgroundColor).join() !== rgb(root.getPropertyValue('--card-bg')).join() && rgb(css(lead).backgroundColor).join() !== rgb(sign(failed)).join(),
        sizes: [asking, failed].map((q) => [size(at(q + ' .name')), size(at(q + ' .task')), Math.max(...[...at(q).querySelectorAll('.reply, .error, .ask .text, .pill .label, .where')].filter(shown).map(size))]),
        rings: [asking, failed].flatMap((q) => [ring(at(q), css(document.body).backgroundColor === 'rgba(0, 0, 0, 0)' ? root.getPropertyValue('--wall-bg') : css(document.body).backgroundColor), ring(at(q + ' .jump'), sign(q)), ring(at(q + ' .menu'), look === 'comfortable' ? root.getPropertyValue('--card-bg') : sign(q))]),
        off: [off.getAttribute('aria-disabled'), rgb(css(off).backgroundColor)[3]],
        menu: (() => { const m = lead.querySelector('.menu').getBoundingClientRect(); return [...lead.querySelectorAll('.ledger-line, .wrapup, .note, .why')].filter(shown).filter((e) => { const r = e.getBoundingClientRect(); return r.left < m.right && m.left < r.right && r.top < m.bottom && m.top < r.bottom; }).map((e) => e.className); })(),
        around: ['.portrait', 'video.loop'].map((q) => { const r = lead.querySelector(q).getBoundingClientRect(); return [r.left, r.top, r.width].map(Math.round); }),
        crew: shown(marks) || shown(more), voice: shown(waves), inside: [marks, waves].filter(shown).every((e) => { const a = e.getBoundingClientRect(), b = lead.getBoundingClientRect(); return a.left >= b.left - 12 && a.bottom <= b.bottom + 1; }),
      };
    }""", [look, asking, failed])
    at = f"{look}, {scheme}"
    wall.check(got["amber"] and got["red"], f"{at}: a card that asks is amber and one in error is red", got)
    if look == "comfortable":
        wall.check(all(abs(name - task) <= 1 and task > rest for name, task, rest in got["sizes"]), f"{at}: the name is the task's size, and both lead", got["sizes"])
    else:
        wall.check(all(task > name and task > rest for name, task, rest in got["sizes"]), f"{at}: the task is the largest line", got["sizes"])
    wall.check(all(r >= 3 for r in got["rings"]), f"{at}: a focus ring shows on the card, its button and its menu", got["rings"])
    wall.check(got["off"] == ["true", 0], f"{at}: an Open terminal that is off is no filled button", got["off"])
    wall.check(got["crew"] and got["voice"] and got["inside"], f"{at}: the orchestrator's crew and voice show on his card", got)
    wall.check(not got["menu"], f"{at}: his menu button covers no line of his card", got["menu"])
    if look != "comfortable":
        wall.check(got["tint"], f"{at}: the orchestrator's own card is tinted by its state, not filled", got)
        wall.check(got["around"][0] == got["around"][1], f"{at}: his voice's ring keeps to his figure, wherever he stands", got["around"])


def crew_signs(wall, page, look, scheme, card):
    """The crew's arcs and the voice's ring of a card in a state's own colour show on it (3:1), in Compact, where they lie on it."""
    if look == "comfortable":
        return
    page.wait_for_function("(q) => document.querySelector(q + ' .waves circle')", arg=card)
    got = page.evaluate("""(q) => {
      const dot = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
      const lum = (color) => { dot.clearRect(0, 0, 1, 1); dot.fillStyle = color; dot.fillRect(0, 0, 1, 1);
        const [r, g, b] = [...dot.getImageData(0, 0, 1, 1).data].map((v) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
      const card = document.querySelector(q), on = lum(getComputedStyle(card).backgroundColor);
      return [...card.querySelectorAll('.ring .seg, .waves circle')].map((e) => { const l = lum(getComputedStyle(e).stroke); return [e.getAttribute('class'), +((Math.max(l, on) + 0.05) / (Math.min(l, on) + 0.05)).toFixed(2)]; });
    }""", card)
    wall.check(len(got) >= 6 and all(r >= 3 for _, r in got), f"{look}, {scheme}: the crew's arcs and the voice show on {card.split(chr(34))[1]}", got)


def cards_read_comfortable(wall):
    cards_read(wall, "comfortable")


def cards_read_compact(wall):
    cards_read(wall, "compact")


def cards_read_brief(wall):
    cards_read(wall, "brief")


# What the open session view shows and whether any of it is cut or off the page.
VIEW = """() => {
  const v = document.getElementById('portrait');
  const box = (el) => el.getBoundingClientRect();
  const shown = (el) => el.checkVisibility() && box(el).width > 0;
  const text = (q) => { const el = v.querySelector(q); return el && shown(el) ? el.textContent : null; };
  const pane = v.querySelector('.view-text');
  const parts = [...v.querySelectorAll('.view-text *, .view-acts button, .view-acts a')].filter((el) => shown(el) && !el.closest('.visually-hidden'));
  const art = [...v.querySelectorAll('.full')].find((el) => shown(el));
  return { open: v.open, name: text('#portrait-name'), state: text('.view-state .words'), task: text('.view-task'), ask: text('.view-ask'),
    message: text('.view-message'), prompt: text('.view-prompt'), facts: [...v.querySelectorAll('.view-facts dt')].map((d) => d.textContent),
    // Cut: words past their own box, or a box past the view's side.
    cut: parts.filter((el) => el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflow !== 'visible' || box(el).right > box(v).right + 0.5 || box(el).left < box(v).left - 0.5).map((el) => el.className || el.tagName),
    side: pane.scrollWidth > pane.clientWidth + 1,
    acts: [...v.querySelectorAll('.view-acts button, .view-acts a')].filter(shown).every((el) => box(el).bottom <= box(v).bottom + 0.5 && box(el).top >= box(pane).bottom - 1),
    art: art ? { left: box(art).right <= box(pane).left + 1, above: box(art).bottom <= box(pane).top + 1, wide: +(box(art).width / box(v).width).toFixed(2) } : null,
    inside: box(v).left >= 0 && box(v).top >= 0 && box(v).right <= innerWidth && box(v).bottom <= innerHeight,
    moving: v.getAnimations().length, focus: document.activeElement.className || document.activeElement.id }; }"""


# A transcript of 90 turns behind `session_chat`, in pieces of 20 entries as chat.rs gives them; an offset is an index in `t`.
CHAT = """([message, prompt]) => {
  const t = window.__talk = [];
  for (let i = 0; i < 90; i++) t.push({ kind: 'you', text: `Question ${i}`, at: null }, { kind: 'tools', count: 1 + i % 3 }, { kind: 'agent', text: `Answer ${i}. ` + 'Some more words of it. '.repeat(3 + i * 7 % 40), at: null });
  t.push({ kind: 'you', text: prompt, at: null }, { kind: 'tools', count: 6 }, { kind: 'agent', text: message, at: null });
  window.__reads = [];
  window.__answers = { ...window.__answers, session_chat: async ({ id, before, after }) => {
    window.__reads.push([before ?? null, after ?? null]);
    if (window.__late) await new Promise((r) => setTimeout(r, window.__late));
    if (window.__noFile) return null;
    if (window.__broken) throw new Error('not read');
    if (after !== null && after !== undefined) return { said: t.slice(after), older: null, newer: t.length, more: false, anew: false };
    const end = before ?? t.length, from = Math.max(0, end - 20);
    return { said: t.slice(from, end), older: from || null, newer: end, more: false, anew: false };
  } };
}"""
CHAT_AT = """() => {
  const v = document.getElementById('portrait'), pane = v.querySelector('.view-text'), p = pane.getBoundingClientRect();
  const head = v.querySelector('.view-head').getBoundingClientRect(), newest = v.querySelector('.view-newest'), chat = v.querySelector('.view-chat');
  const at = (el) => Math.round(el.getBoundingClientRect().top - p.top);
  const words = [...v.querySelectorAll('.chat-words, .chat-tools, .view-message')].filter((el) => el.checkVisibility());
  const line = words.find((el) => el.getBoundingClientRect().bottom > head.bottom + 1);
  return { chat: chat.checkVisibility(), said: chat.children.length, line: line && [line.textContent.slice(0, 14), at(line)], message: at(v.querySelector('.view-message')), head: Math.round(head.bottom - p.top), headAt: Math.round(head.top - p.top),
    newest: newest.checkVisibility() ? newest.textContent : null, reads: window.__reads.length, side: pane.scrollWidth > pane.clientWidth + 1, all: words.map((el) => el.textContent.slice(0, 14)), tops: words.map(at), from: words.length - words.indexOf(line) };
}"""


def chat_in_the_view(wall):
    """#1172: the session view scrolls back through the conversation. It opens on the current message as it does without one;
    older messages come in pieces and never move what is read; a new message is counted, not jumped to; a session with no
    file to read keeps the view it had, and a shut view reads nothing."""
    for width, height in ((1920, 1000), (960, 1000), (700, 900)):
        snap = crowd(4)
        now = int(time.time())
        card = snap["sessions"][1]
        card |= {"reply": {"text": "The current answer.", "at": now - 60}, "said": None, "prompt": {"text": "The current question", "at": now - 90}}
        page = app_wall(wall, width, height, snap, "E")
        page.evaluate("() => { window.__noFile = true; }")
        page.evaluate(CHAT, ["The current answer.", "The current question"])
        opens = lambda: page.evaluate("(k) => [...document.querySelectorAll('#wall > .card')].find((c) => c.dataset.key === k).querySelector('.task').click()", card["session_id"])  # noqa: E731
        opens()
        page.wait_for_function("window.__reads.length === 1")
        drawn(page)
        plain = page.evaluate(CHAT_AT)
        wall.check(not plain["chat"] and plain["newest"] is None and plain["headAt"] > 0, f"{width}: a session with no file to read keeps the view it had", plain)
        page.keyboard.press("Escape")
        page.evaluate("() => { window.__noFile = false; window.__reads.length = 0; }")
        opens()
        page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
        drawn(page)
        got = page.evaluate(CHAT_AT)
        wall.check(got["chat"] and got["message"] >= got["head"] and got["message"] - got["head"] < 60 and got["newest"] == "Earlier messages" and not got["side"] and "The current ans" not in got["all"][:-1],
                   f"{width}: the view opens on the current message, said once, with the older ones above", got)

        page.locator(".view-newest").click()
        drawn(page)
        up = page.evaluate(CHAT_AT)
        wall.check(up["newest"] == "Jump to newest" and up["message"] > got["message"] + 200 and up["line"][0] != "The current an", f"{width}: Earlier messages takes one up, the current one still in sight", [up["message"], up["line"], up["newest"]])

        # A piece that cannot be read is asked for once, not without end, and again when one turns the wheel.
        page.evaluate("() => { window.__broken = true; window.__reads.length = 0; document.querySelector('.view-text').scrollTop = 0; }")
        page.wait_for_function("window.__reads.length > 0")
        page.wait_for_timeout(300)
        failed = page.evaluate("[window.__reads.length, document.querySelector('.view-chat').children.length]")
        page.evaluate("() => { window.__broken = false; document.querySelector('.view-text').dispatchEvent(new WheelEvent('wheel', { deltaY: -100 })); }")
        page.wait_for_function("(n) => document.querySelector('.view-chat').children.length > n", arg=failed[1])
        wall.check(failed[0] <= 2 and failed[1] > 5, f"{width}: a piece that cannot be read is not asked for without end, and the rest stays", failed)

        # Up to the first message, a wheel's turn at a time: what is at the top of the text stays there while a piece comes in.
        moved, seen, turns = [], set(), 0
        while turns < 400 and not page.evaluate("document.querySelector('.view-chat').dataset.start === 'true' && document.querySelector('.view-text').scrollTop === 0"):
            turns += 1
            page.evaluate("() => { document.querySelector('.view-text').scrollTop -= 500; }")
            before = page.evaluate(CHAT_AT)
            page.evaluate("() => new Promise((r) => setTimeout(r, 0))")
            drawn(page)
            after = page.evaluate(CHAT_AT)
            seen |= {before["said"], after["said"]}
            if after["said"] != before["said"]:
                same = [after["all"][-before["from"]], after["tops"][-before["from"]]]  # counted from the end: a piece comes in above
                if same[0] != before["line"][0] or abs(same[1] - before["line"][1]) > 1:
                    moved.append((before["line"], same))
        top = page.evaluate(CHAT_AT)
        said = [w for w in top["all"] if not w.startswith("ran ")]
        want = [w[:14] for i in range(90) for w in (f"Question {i}", f"Answer {i}. Some more")]
        wall.check(not moved and len(seen) >= 5, f"{width}: an older piece moves nothing that is read", [moved[:3], sorted(seen), turns])
        wall.check(said[: len(want)] == want and top["newest"] == "Jump to newest", f"{width}: every message is there once and in order, back to the first", [said[:4], len(said), top["newest"]])

        # A new message while one reads further up.
        page.evaluate("() => { document.querySelector('.view-text').scrollTop = 1200; }")
        drawn(page)
        before = page.evaluate(CHAT_AT)
        card["reply"] = {"text": "A newer answer.", "at": now + 5}
        page.evaluate("(m) => { window.__talk.push({ kind: 'tools', count: 2 }, { kind: 'agent', text: m, at: null }); }", "A newer answer.")
        page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
        page.wait_for_function("document.querySelector('.view-newest').textContent.includes('1 new')")
        drawn(page)
        after = page.evaluate(CHAT_AT)
        wall.check(after["line"] == before["line"] and after["newest"] == "Jump to newest (1 new)" and after["all"].count("The current an") == 1, f"{width}: a new message moves nothing and is counted", [before["line"], after["line"], after["newest"]])
        page.locator(".view-newest").click()
        drawn(page)
        back = page.evaluate(CHAT_AT)
        wall.check(back["newest"] == "Earlier messages" and back["message"] >= back["head"] and back["message"] - back["head"] < 60, f"{width}: Jump to newest goes to it", back)

        # One arrives while the current one is read: it goes up into the conversation where it stood.
        card["reply"] = {"text": "The newest answer of all.", "at": now + 9}
        page.evaluate("(m) => { window.__talk.push({ kind: 'agent', text: m, at: null }); }", "The newest answer of all.")
        page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
        page.wait_for_function("document.querySelector('.view-message').textContent === 'The newest answer of all.' && document.querySelector('.view-newest').textContent.startsWith('Jump')")
        drawn(page)
        kept = page.evaluate(CHAT_AT)
        wall.check(kept["line"][0] == "A newer answer" and abs(kept["line"][1] - back["message"]) <= 1, f"{width}: the message one reads keeps its place when the next comes", [kept["line"], back["message"], kept["newest"]])

        page.evaluate("() => { window.__copied = []; Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (t) => { window.__copied.push(t); } } }); }")
        page.evaluate("[...document.querySelectorAll('.chat-agent')].at(-1).querySelector('.chat-copy').click()")
        page.wait_for_function("document.querySelector('.view-acts .note').textContent !== ''")
        wall.check(page.evaluate("[window.__copied, document.querySelector('.view-acts .note').textContent]") == [["A newer answer."], "Copied."], f"{width}: a button copies that answer", page.evaluate("window.__copied"))
        page.keyboard.press("Escape")
        page.wait_for_function("!document.getElementById('portrait').open")
        reads = page.evaluate("window.__reads.length")
        card["reply"] = {"text": "While it is shut.", "at": now + 20}
        page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
        drawn(page)
        page.wait_for_function("document.querySelector('.view-chat').children.length === 0")  # the browser tells of the close a moment after it
        shut = page.evaluate("[window.__reads.length, document.querySelector('.view-chat').children.length]")
        wall.check(shut == [reads, 0], f"{width}: a shut view reads nothing and keeps nothing", [reads, shut])
        page.close()


def chat_keeps_its_place(wall):
    """#1172: what one reads in the session view stays where it is while the view opens, turns narrow or wide, hides its words
    behind the character, or a prompt or an answer comes in; and no read outlives the opening that asked for it."""
    now = int(time.time())

    def made(motion="reduce", late=0):
        snap = crowd(4)
        card = snap["sessions"][1]
        card |= {"reply": {"text": "The current answer.", "at": now - 60}, "said": None, "prompt": {"text": "The current question", "at": now - 90}}
        page = app_wall(wall, 1920, 1000, snap, "E", motion)
        page.evaluate(CHAT, ["The current answer.", "The current question"])
        page.evaluate("(ms) => { window.__late = ms; }", late)
        return page, snap, card

    def opens(page, card):
        page.evaluate("(k) => [...document.querySelectorAll('#wall > .card')].find((c) => c.dataset.key === k).querySelector('.task').click()", card["session_id"])

    def here(got):
        return got["chat"] and got["newest"] == "Earlier messages" and 0 <= got["message"] - got["head"] < 60

    def settled(page):
        page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 30))))")

    def up(page, by):
        page.evaluate("(y) => { document.querySelector('.view-text').scrollTop -= y; }", by)
        settled(page)

    def sends(page, snap):
        page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)

    # Opening: the view grows out of its card for 240 ms, and the first piece comes in during it.
    for late in (0, 60, 120, 400):
        page, snap, card = made("no-preference", late)
        opens(page, card)
        page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
        page.wait_for_timeout(500)
        got = page.evaluate(CHAT_AT)
        wall.check(here(got), f"with motion, a first piece after {late} ms: the view opens on the current message", [got["message"], got["head"], got["newest"]])
        page.close()

    page, snap, card = made()
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    settled(page)
    # Another shape: on the current message, then on an old one.
    bad = []
    for width in (1100, 700, 1920):
        page.set_viewport_size({"width": width, "height": 1000})
        settled(page)
        got = page.evaluate(CHAT_AT)
        if not here(got):
            bad.append((width, got["message"], got["head"], got["newest"]))
    wall.check(not bad, "another width of the window leaves the current message where it is", bad)
    bad = []
    for height in (1300, 700, 1000):  # a taller one makes the browser scroll by itself, before the view knows of its new shape
        page.set_viewport_size({"width": 1920, "height": height})
        settled(page)
        got = page.evaluate(CHAT_AT)
        if not here(got):
            bad.append((height, got["message"], got["head"], got["newest"]))
    wall.check(not bad, "and so does another height", bad)
    up(page, 900)
    line = page.evaluate(CHAT_AT)["line"]
    bad = []
    for width in (1300, 1000, 1920):
        page.set_viewport_size({"width": width, "height": 1000})
        settled(page)
        got = page.evaluate(CHAT_AT)["line"]
        if got[0] != line[0]:
            bad.append((width, line, got))
    wall.check(not bad and abs(got[1] - line[1]) <= 2, "another width of the window leaves an old message one reads at the top", [bad, line, got])
    # A shorter text makes the browser move it, and it can tell of that before the view's own observer runs: not a scroll of the reader's.
    line = page.evaluate(CHAT_AT)["line"]
    page.evaluate("() => { const t = document.querySelector('.view-text'); t.style.width = `${t.clientWidth - 60}px`; t.scrollTop += 300; t.dispatchEvent(new Event('scroll')); }")
    settled(page)
    got = page.evaluate(CHAT_AT)["line"]
    page.evaluate("() => { document.querySelector('.view-text').style.width = ''; }")
    settled(page)
    wall.check(got[0] == line[0] and page.evaluate(CHAT_AT)["line"][0] == line[0], "what the browser scrolls while the view changes its shape is taken back", [line, got])
    page.locator("#portrait .view-grip").focus()
    for _ in range(6):
        page.keyboard.press("ArrowLeft")
    settled(page)
    got = page.evaluate(CHAT_AT)["line"]
    wall.check(got[0] == line[0], "so does the line between the two sides", [line, got])

    # The character alone, with a question that waits: the words are hidden, so nothing is read, and they come back as they were.
    card |= {"status": "needs_you", "reason": "approve Bash"}
    sends(page, snap)
    settled(page)
    was, reads = page.evaluate(CHAT_AT)["line"], page.evaluate("window.__reads.length")
    page.locator("#portrait .view-grip").focus()
    for _ in range(3):  # past its limit, the character stands alone
        page.keyboard.press("End")
    page.wait_for_function("document.getElementById('portrait').dataset.only === 'figure'")
    page.wait_for_timeout(400)
    alone = page.evaluate("[window.__reads.length, Math.round(document.querySelector('.view-now').getBoundingClientRect().height), document.querySelector('.view-chat').checkVisibility()]")
    card["reply"] = {"text": "Said meanwhile.", "at": now + 3}
    page.evaluate("() => { window.__talk.push({ kind: 'agent', text: 'Said meanwhile.', at: null }); }")
    sends(page, snap)
    page.wait_for_timeout(200)
    page.locator("#portrait .view-back").click()
    settled(page)
    wall.check(page.locator(".view-newest").text_content() == "Jump to newest (1 new)", "what came meanwhile is counted", page.locator(".view-newest").text_content())
    back = page.evaluate(CHAT_AT)["line"]
    wall.check(page.locator(".view-ask").is_visible() or page.evaluate("!document.querySelector('.view-ask').hidden"), "the question is there to wait for", alone)
    wall.check(alone[0] == reads and alone[1] < 200 and not alone[2] and back == was, "the character alone reads nothing on, and the words come back where they were", [reads, alone, was, back])
    page.close()

    # A new prompt while one reads up: the last one is shown in its place again, and nothing else moves or changes its words.
    page, snap, card = made()
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    page.evaluate("() => { const t = window.__talk; t.splice(-3, 0, ...[1, 2, 3].map((i) => ({ kind: 'agent', text: `Late step ${i}. ` + 'More words. '.repeat(40), at: null }))); }")
    page.keyboard.press("Escape")
    page.wait_for_function("document.querySelector('.view-chat').children.length === 0")
    page.evaluate("() => { const t = window.__talk, q = t.splice(t.findLastIndex((e) => e.kind === 'you'), 1)[0]; t.splice(-5, 0, q); }")
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    settled(page)
    up(page, 150)
    was = page.evaluate(CHAT_AT)["line"]
    card["prompt"] = {"text": "And another thing", "at": now + 5}
    page.evaluate("() => { window.__talk.push({ kind: 'you', text: 'And another thing', at: null }); }")
    sends(page, snap)
    page.wait_for_function("[...document.querySelectorAll('.chat-you')].at(-1).textContent.includes('The current question')")
    settled(page)
    got = page.evaluate(CHAT_AT)
    wall.check(got["line"][0] == was[0] and abs(got["line"][1] - was[1]) <= 1 and was[0].startswith("Late step"), "a new prompt moves nothing one reads and changes none of its words", [was, got["line"]])
    page.close()

    # The card is ahead of the file: the message one reads stays, though the file does not hold it yet, and is there once after.
    page, snap, card = made()
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    settled(page)
    at = page.evaluate(CHAT_AT)["message"]
    for text in ("Second answer.", "Third answer."):
        card["reply"] = {"text": text, "at": card["reply"]["at"] + 9}
        sends(page, snap)
        settled(page)
        if text == "Second answer.":
            page.locator(".view-newest").click()
            settled(page)
    got = page.evaluate(CHAT_AT)
    wall.check(got["line"] == ["Second answer.", at], "a message the file does not hold yet stays under one's eyes when the next comes", [got["line"], at])
    page.evaluate("() => { for (const t of ['Second answer.', 'Third answer.']) window.__talk.push({ kind: 'agent', text: t, at: null }); }")
    card["reply"] = {"text": "Third answer.", "at": card["reply"]["at"] + 1}
    sends(page, snap)
    page.wait_for_function("document.querySelector('.view-newest').textContent.includes('new)')")
    settled(page)
    after = page.evaluate(CHAT_AT)
    wall.check(after["line"] == got["line"] and [after["all"].count(w) for w in ("The current an", "Second answer.", "Third answer.")] == [1, 1, 1], "and is there once when the file has it", [after["line"], after["all"][-5:]])

    # A question that comes while the current message is read from its start stands over it, in sight.
    page.locator(".view-newest").click()
    settled(page)
    card |= {"status": "needs_you", "reason": "approve Bash"}
    sends(page, snap)
    settled(page)
    ask = page.evaluate("[document.querySelector('.view-ask').getBoundingClientRect().top, document.querySelector('.view-head').getBoundingClientRect().bottom]")
    wall.check(ask[0] >= ask[1] - 1, "a question that comes stands in sight, not under the head", ask)
    card |= {"status": "working", "reason": None}
    sends(page, snap)
    settled(page)

    # One read at a time: a message that comes while an older piece is read is asked for after it.
    page.evaluate("() => { window.__late = 300; document.querySelector('.view-text').scrollTop = 0; }")
    settled(page)
    count = page.evaluate("window.__reads.length")
    card["reply"] = {"text": "Fourth answer.", "at": card["reply"]["at"] + 9}
    page.evaluate("() => { window.__talk.push({ kind: 'agent', text: 'Fourth answer.', at: null }); }")
    sends(page, snap)
    page.wait_for_function("(n) => window.__reads.slice(n).some((r) => r[1] !== null)", arg=count)
    page.close()
    wall.check(True, "a message that comes during an older read is asked for after it", count)

    # While a tool runs the file is ahead of the card. The view goes with the card: each message is there once, in its place.
    page, snap, card = made()
    stamp = "new Date(%d * 1000 + 500).toISOString()"
    page.evaluate("() => { const t = window.__talk; t.at(-1).at = " + stamp % (now - 60) + "; t.push({ kind: 'you', text: 'Next question', at: " + stamp % (now - 50) + " }, { kind: 'agent', text: 'Narration one.', at: " + stamp % (now - 40) + " }, { kind: 'tools', count: 1 }); }")
    card["prompt"] = {"text": "Next question", "at": now - 50}
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 3")
    settled(page)
    first = page.evaluate(CHAT_AT)
    card["said"] = {"text": "Narration one.", "at": now - 38}
    sends(page, snap)
    settled(page)
    second = page.evaluate(CHAT_AT)
    page.evaluate("() => { window.__talk.push({ kind: 'agent', text: 'Narration two.', at: " + stamp % (now - 30) + " }); }")
    card["said"] = {"text": "Narration two.", "at": now - 29}
    sends(page, snap)
    page.wait_for_function("document.querySelector('.view-newest').textContent.includes('(2 new)')")
    settled(page)
    third = page.evaluate(CHAT_AT)
    wall.check(first["all"][-2:] == ["ran 6 commands", "The current an"] and here(first), "a file ahead of its card: the current message is there once", first["all"][-4:])
    wall.check([second["line"], third["line"]] == [["The current an", first["message"]]] * 2 and third["all"][-4:] == ["The current an", "Narration one.", "ran 1 command", "Narration two."] and second["newest"] == "Jump to newest (1 new)",
               "and it stays under one's eyes, in its place, as the card goes on", [first["message"], second["line"], second["newest"], third["line"], third["all"][-5:]])
    page.close()

    # Deep in a long message when the next one comes; and more came in than one read brings.
    page, snap, card = made()
    long = "\n\n".join(f"Paragraph {i}. " + "Words of a long answer. " * 12 for i in range(30))
    card["reply"] = {"text": long, "at": now - 60}
    page.evaluate("(t) => { window.__talk.at(-1).text = t; }", long)
    sends(page, snap)
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    settled(page)
    up(page, -1500)
    deep = "(() => { const e = [...document.querySelectorAll('.chat-words, .view-message')].find((e) => e.textContent.startsWith('Paragraph 0')); return Math.round(e.getBoundingClientRect().top * 10) / 10; })()"
    read = "(() => { const b = document.querySelector('.view-head').getBoundingClientRect(), e = document.querySelector('.view-message'), at = document.caretPositionFromPoint(e.getBoundingClientRect().left + 5, b.bottom + 12); if (!at || !e.contains(at.offsetNode)) return null; const r = document.createRange(); r.setStart(e, 0); r.setEnd(at.offsetNode, at.offset); return r.toString().split('Paragraph').length - 1; })()"
    paragraph = [page.evaluate(read)]
    for width in (480, 1920):
        page.set_viewport_size({"width": width, "height": 1000})
        settled(page)
        paragraph.append(page.evaluate(read))
    wall.check(None not in paragraph and paragraph[0] > 5 and max(paragraph) - min(paragraph) <= 1, "a long message whose lines break elsewhere stays at the paragraph one reads", paragraph)
    was = page.evaluate(deep)
    page.evaluate("""() => { const f = window.__answers.session_chat; let cut = true;
      window.__answers.session_chat = async (a) => { const p = await f(a); if (a.after === null || a.after === undefined || !cut) return p; cut = false; return { ...p, said: p.said.slice(0, 1), newer: a.after + 1, more: true }; };
      window.__talk.push({ kind: 'agent', text: 'In between.', at: null }, { kind: 'agent', text: 'And another.', at: null }, { kind: 'agent', text: 'After the long one.', at: null }); }""")
    card["reply"] = {"text": "After the long one.", "at": now + 4}
    sends(page, snap)
    page.wait_for_function("document.querySelector('.view-newest').textContent.includes('(3 new)')")
    settled(page)
    got = page.evaluate(CHAT_AT)
    wall.check(abs(page.evaluate(deep) - was) <= 1 and got["all"][-3:] == ["In between.", "And another.", "After the long"], "deep in a long message the next one moves nothing, and a second read brings what the first did not", [was, page.evaluate(deep), got["all"][-3:]])
    page.locator(".view-newest").click()
    settled(page)
    up(page, 700)
    wall.check(page.locator(".view-newest").text_content() == "Jump to newest", "what one has seen is new no more", page.locator(".view-newest").text_content())
    page.close()

    # The first piece could not be read: the next message asks for it again. Then another file takes the place of the first.
    page, snap, card = made()
    page.evaluate("() => { window.__broken = true; }")
    opens(page, card)
    page.wait_for_function("window.__reads.length === 1")
    settled(page)
    page.evaluate("() => { window.__broken = false; window.__talk.push({ kind: 'agent', text: 'Later.', at: null }); }")
    card["reply"] = {"text": "Later.", "at": now + 4}
    sends(page, snap)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    page.evaluate("""() => { const t = window.__talk; t.splice(0, t.length, { kind: 'agent', text: 'A new file', at: null }, { kind: 'agent', text: 'Its first answer.', at: null }, { kind: 'agent', text: 'One between them.', at: null }, { kind: 'agent', text: 'Its second answer.', at: null });
      const f = window.__answers.session_chat; window.__anew = true; window.__answers.session_chat = async (a) => { if (!window.__anew) return f(a); window.__anew = false; return { ...(await f({ ...a, before: null, after: null })), anew: true }; }; }""")
    card["reply"] = {"text": "Its second answer.", "at": now + 9}
    sends(page, snap)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length === 3")
    settled(page)
    got = page.evaluate(CHAT_AT)["all"]
    many = "() => { const t = window.__talk; t.splice(0, t.length); for (let i = 0; i < 30; i++) t.push({ kind: 'agent', text: `Third file ${i}. ` + 'Some of its words. '.repeat(60), at: null }); }"
    page.evaluate("() => { document.querySelector('.view-text').scrollTop = 0; }")
    settled(page)
    page.evaluate(many)
    page.evaluate("() => { window.__anew = true; }")
    card["reply"] = {"text": "Third file 29. " + "Some of its words. " * 60, "at": now + 12}
    sends(page, snap)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length >= 19")
    settled(page)
    wall.check(page.locator(".view-newest").text_content() == "Jump to newest (20 new)", "what came with another file is new", [page.locator(".view-newest").text_content(), page.evaluate(CHAT_AT)["said"]])
    wall.check(got == ["A new file", "Its first answ", "One between th", "Its second ans"], "a first piece that failed is asked for with the next message, and another file replaces the first whole", got)
    page.close()

    # A turn of several messages, read from the middle. A prompt sent now takes the last one off the card (the hook drops `said`),
    # which shows the turn before again: nothing one reads goes away, and what is whole stays whole.
    where = "(t) => { const e = [...document.querySelectorAll('.chat-words, .view-message')].find((e) => e.checkVisibility() && e.textContent.startsWith(t)); return e ? Math.round(e.getBoundingClientRect().top) : null; }"
    page, snap, card = made()
    told = [f"Narration {i}. " + "Words of it. " * 60 for i in range(12)]
    page.evaluate("(told) => { window.__answers.session_message = () => told.at(-1); window.__talk.at(-1).at = " + stamp % (now - 60) + "; told.forEach((t, i) => window.__talk.push({ kind: 'agent', text: t, at: new Date((" + str(now - 45) + " + i) * 1000 + 500).toISOString() }, { kind: 'tools', count: 1 })); }", told)
    card["said"] = {"text": told[-1][:300], "at": now - 33}
    sends(page, snap)
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5 && document.querySelector('.view-message').textContent.length > 700")
    settled(page)
    up(page, 1300)
    line = "Narration 8"
    was = [page.evaluate(where, line), page.locator(".view-message").text_content()]
    page.evaluate("() => { window.__talk.push({ kind: 'you', text: 'And this', at: " + stamp % (now - 10) + " }); }")
    card |= {"prompt": {"text": "And this", "at": now - 10}, "said": None}
    sends(page, snap)
    settled(page)
    sent = [page.evaluate(where, line), page.locator(".view-message").text_content()]
    page.evaluate("() => { window.__answers.session_message = () => new Promise(() => {}); }")  # the words said again are whole before the app has read them again
    card["said"] = {"text": told[-1][:300], "at": now - 2}
    sends(page, snap)
    settled(page)
    ended = [page.evaluate(where, line), page.locator(".view-message").text_content()]
    wall.check(was[0] is not None and 100 < was[0] < 900 and was == sent == ended, "a prompt sent while the turn runs moves nothing, and takes nothing back", [line, was[0], sent[0], ended[0], [len(w[1]) for w in (was, sent, ended)]])
    page.close()

    # One snapshot clears the question over a message and brings the next message: the message one reads stays.
    page, snap, card = made()
    card |= {"reply": {"text": long, "at": now - 60}, "status": "needs_you", "reason": "approve Bash"}
    page.evaluate("(t) => { window.__talk.at(-1).text = t; }", long)
    sends(page, snap)
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    settled(page)
    was = [page.evaluate(where, "Paragraph 0"), page.locator(".view-ask").is_visible()]
    page.evaluate("() => { window.__talk.push({ kind: 'agent', text: 'The next step.', at: null }); }")
    card |= {"status": "working", "reason": None, "said": {"text": "The next step.", "at": now - 5}}
    sends(page, snap)
    page.wait_for_function("document.querySelector('.view-message').textContent === 'The next step.'")
    settled(page)
    got = [page.evaluate(where, "Paragraph 0"), page.locator(".view-newest").text_content()]
    wall.check(was[1] and abs(got[0] - was[0]) <= 1 and got[1] == "Jump to newest (1 new)", "an answered question moves nothing: the message under it stays", [was, got])
    page.close()

    # Said again in the same words, each time new; and what the file lacks for a while is matched one for one, in order.
    page, snap, card = made()
    card["reply"] = {"text": "Done.", "at": now - 60}
    page.evaluate("() => { window.__talk.at(-1).text = 'Done.'; }")
    sends(page, snap)
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    settled(page)
    up(page, 700)
    counts = []
    for i in range(3):
        page.evaluate("() => { window.__talk.push({ kind: 'agent', text: 'Done.', at: null }); }")
        card["said"] = {"text": "Done.", "at": now - 50 + i}
        sends(page, snap)
        page.wait_for_timeout(150)
        counts.append(page.locator(".view-newest").text_content())
    wall.check(counts == [f"Jump to newest ({i} new)" for i in (1, 2, 3)], "the same short answer said again counts each time", counts)
    for i, words in enumerate(("Fixed.", "Tested.", "Fixed.", "Now the last one.")):
        card["said"] = {"text": words, "at": now - 40 + i}
        sends(page, snap)
        page.wait_for_timeout(60)
    page.evaluate("() => { for (const text of ['Fixed.', 'Tested.']) window.__talk.push({ kind: 'agent', text, at: null }); }")
    card["prompt"] = {"text": "Another prompt", "at": now - 30}
    sends(page, snap)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-copy').length > 0")
    settled(page)
    some = page.evaluate(CHAT_AT)["all"][-4:]
    # The file words one of them otherwise: known by its time once the file holds the next.
    page.evaluate("() => { window.__talk.push({ kind: 'agent', text: 'Mended, as the file has it.', at: " + stamp % (now - 38) + " }, { kind: 'agent', text: 'Now the last one.', at: " + stamp % (now - 37) + " }); }")
    card["prompt"] = {"text": "One more prompt", "at": now - 20}
    sends(page, snap)
    page.wait_for_function("[...document.querySelectorAll('.chat-words')].some((e) => e.textContent.startsWith('Mended'))")
    settled(page)
    every = page.evaluate(CHAT_AT)["all"][-4:]
    wall.check(some == ["Fixed.", "Tested.", "Fixed.", "Now the last o"] and every == ["Fixed.", "Tested.", "Mended, as the", "Now the last o"], "messages the file gets late are matched one for one, by words and then by time", [some, every])

    # What one saw before the file had it is not new when the file gets it, but the same words said after it are.
    page.locator(".view-newest").click()
    settled(page)
    counts = []
    for i, (words, filed) in enumerate((("Done.", []), ("Checked.", []), ("Merged.", []), ("Done.", ["Done.", "Checked.", "Merged.", "Done."]))):
        page.evaluate("(filed) => { for (const text of filed) window.__talk.push({ kind: 'agent', text, at: null }); }", filed)
        card["said"] = {"text": words, "at": now - 19 + i}
        sends(page, snap)
        settled(page)
        if i == 0:
            page.locator(".view-newest").evaluate("(b) => { if (b.textContent.startsWith('Jump')) b.click(); }")
            settled(page)
            up(page, 700)
        counts.append(page.locator(".view-newest").text_content())
    wall.check(counts == ["Jump to newest", *(f"Jump to newest ({i} new)" for i in (1, 2, 3))], "what one saw before the file had it is not counted, all that came after it is", counts)

    # The words hidden: what comes is read once they are back.
    page.locator("#portrait .view-grip").focus()
    for _ in range(3):  # past its limit, the character stands alone
        page.keyboard.press("End")
    page.wait_for_function("document.getElementById('portrait').dataset.only === 'figure'")
    page.wait_for_timeout(200)
    reads = page.evaluate("window.__reads.length")
    for i in range(3):
        page.evaluate("(i) => { window.__talk.push({ kind: 'agent', text: `Unseen ${i}.`, at: null }); }", i)
        card["said"] = {"text": f"Unseen {i}.", "at": now - 15 + i}
        sends(page, snap)
        page.wait_for_timeout(100)
    hidden = page.evaluate("window.__reads.length") - reads
    page.locator("#portrait .view-back").click()
    page.wait_for_function("(n) => window.__reads.length > n", arg=reads)
    settled(page)
    every = page.evaluate(CHAT_AT)["all"][-4:]
    wall.check(hidden == 0 and every == ["Done.", "Unseen 0.", "Unseen 1.", "Unseen 2."], "with the words hidden nothing is read; then all of it, once", [hidden, every])
    page.close()

    # The character alone while the next message comes: the words come back where they stood, from the middle or the first line, and
    # with a question over them that waits or is answered.
    bad = []
    for by, ask, waits in ((-700, False, False), (-700, True, False), (-700, True, True), (0, True, False), (0, True, True), (0, False, False)):
        page, snap, card = made()
        card |= {"reply": {"text": long, "at": now - 60}, **({"status": "needs_you", "reason": "approve Bash"} if ask else {})}
        page.evaluate("(t) => { window.__talk.at(-1).text = t; }", long)
        sends(page, snap)
        opens(page, card)
        page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
        settled(page)
        up(page, by)
        page.locator("#portrait .view-grip").focus()
        page.keyboard.press("End")  # to its limit first: the words are as narrow as when they come back
        settled(page)
        was = page.evaluate(where, "Paragraph 0")
        for _ in range(2):
            page.keyboard.press("End")
        page.wait_for_function("document.getElementById('portrait').dataset.only === 'figure'")
        for i in range(2):
            page.evaluate("(i) => { window.__talk.push({ kind: 'agent', text: `Step ${i}.`, at: null }); }", i)
            card |= {"said": {"text": f"Step {i}.", "at": now - 5 + i}, **({} if waits or not ask else {"status": "working", "reason": None})}
            sends(page, snap)
            page.wait_for_timeout(100)
        page.locator("#portrait .view-back").click()
        page.wait_for_function("document.querySelector('.view-newest').textContent.includes('(2 new)')", timeout=5000)
        settled(page)
        got = page.evaluate(where, "Paragraph 0")
        if abs(got - was) > 1:
            bad.append((by, ask, waits, was, got))
        page.close()
    wall.check(not bad, "messages that come while the character stands alone leave the words where they stood", bad)

    # The character alone while nothing is said, only shown anew, or a question comes and goes: the first line comes back where it stood.
    # So it does where the first piece came while the words were hidden, and a little above the message when the next one comes.
    bad, opened = [], None
    for case in ("shown anew", "a question came and went", "an error", "first piece while hidden", "a little above"):
        page, snap, card = made()
        if case == "first piece while hidden":
            page.evaluate("() => { window.__late = 1200; }")
        opens(page, card)
        first = "The current an"
        if case != "first piece while hidden":
            page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
        settled(page)
        if case == "a little above":
            up(page, 32)
        if case != "a little above":
            page.locator("#portrait .view-grip").focus()
            page.keyboard.press("End")  # to its limit first: the words are as narrow as when they come back
            settled(page)
        was = page.evaluate(where, first)
        if case != "a little above":
            for _ in range(2):
                page.keyboard.press("End")
            page.wait_for_function("document.getElementById('portrait').dataset.only === 'figure'")
        if case == "a little above":
            page.evaluate("() => { window.__talk.push({ kind: 'agent', text: 'Step.', at: null }); }")
            card["said"] = {"text": "Step.", "at": now - 5}
        elif case == "a question came and went":
            card |= {"status": "needs_you", "reason": "approve Bash"}
            sends(page, snap)
            page.wait_for_timeout(100)
            card |= {"status": "working", "reason": None}
        elif case == "an error":
            card |= {"status": "error", "error": "It stopped."}
        sends(page, snap)
        page.wait_for_timeout(100)
        if case == "first piece while hidden":
            page.wait_for_function("document.querySelector('.view-chat').children.length > 5")
        if case != "a little above":
            page.locator("#portrait .view-back").click()
        settled(page)
        got = page.evaluate("() => Math.round((document.querySelector('.view-error').checkVisibility() ? document.querySelector('.view-error') : [...document.querySelectorAll('.chat-words, .view-message')].find((e) => e.textContent.startsWith('The current an'))).getBoundingClientRect().top)")
        opened = was if case == "shown anew" else opened
        if abs(got - (opened if case == "first piece while hidden" else was)) > 1:  # it opens there once the head is pinned
            bad.append((case, was, got, opened))
        page.close()
    wall.check(not bad, "the words come back, and a message goes up, with the first line where it stood", bad)

    # The first read failed and the words are hidden: nothing is asked for until they are back.
    page, snap, card = made()
    page.evaluate("() => { window.__broken = true; }")
    opens(page, card)
    page.wait_for_function("window.__reads.length === 1")
    settled(page)
    page.locator("#portrait .view-grip").focus()
    for _ in range(3):
        page.keyboard.press("End")
    page.wait_for_function("document.getElementById('portrait').dataset.only === 'figure'")
    page.evaluate("() => { window.__broken = false; }")
    for i in range(3):
        page.evaluate("(i) => { window.__talk.push({ kind: 'agent', text: `Step ${i}.`, at: null }); }", i)
        card["said"] = {"text": f"Step {i}.", "at": now - 5 + i}
        sends(page, snap)
        page.wait_for_timeout(80)
    hidden = page.evaluate("window.__reads.length")
    page.locator("#portrait .view-back").click()
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    settled(page)
    wall.check(hidden == 1 and page.evaluate(CHAT_AT)["all"][-1] == "Step 2.", "a first read that failed is asked for again only once the words are back", hidden)
    page.evaluate("() => { document.querySelector('.view-text').scrollTop = 0; }")
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 12", timeout=5000)  # and the older ones come as ever
    page.close()

    # Shut and opened again while an older piece is on its way: it belongs to the opening that asked for it.
    page, snap, card = made()
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    page.evaluate("() => { window.__late = 1500; document.querySelector('.view-text').scrollTop = 0; }")
    page.wait_for_function("window.__reads.length > 1")
    page.keyboard.press("Escape")
    page.wait_for_function("document.querySelector('.view-chat').children.length === 0")
    page.evaluate("() => { window.__late = 0; }")
    opens(page, card)
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 5")
    page.evaluate("() => { document.querySelector('.view-text').scrollTop = 0; }")
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length > 12")  # the same piece, read by this opening
    page.wait_for_timeout(1500)
    said = [w for w in page.evaluate(CHAT_AT)["all"] if not w.startswith("ran ")]
    wall.check(len(said) > 12 and len(said) == len(set(said)), "a read left over from the last opening adds nothing", [len(said), len(set(said))])

    # From the keyboard: a page up leaves no line unread, what has the focus is never under the head, and Tab goes to the view's buttons first.
    page.locator(".view-newest").evaluate("(b) => { if (b.textContent.startsWith('Jump')) b.click(); }")
    page.locator("#portrait .view-text").focus()
    page.keyboard.press("Tab")
    first = page.evaluate("document.activeElement.className")
    page.locator("#portrait .view-text").focus()
    a = page.evaluate("document.querySelector('.view-text').scrollTop")
    page.keyboard.press("PageUp")
    page.wait_for_timeout(400)
    moved = page.evaluate("[document.querySelector('.view-text').scrollTop, document.querySelector('.view-text').clientHeight - document.querySelector('.view-head').offsetHeight, window.__reads.length]")
    wall.check("chat-copy" not in first and 0 < a - moved[0] <= moved[1], "Tab goes from the current message to the view's buttons, and a page up skips nothing", [first, a, moved])
    page.evaluate("[...document.querySelectorAll('.chat-copy')].at(-1).focus()")
    settled(page)  # the scroll that brings it in sight puts the buttons in the Tab order
    under = []
    for _ in range(6):
        page.keyboard.press("Shift+Tab")
        settled(page)
        r = page.evaluate("(() => { const e = document.activeElement; return e.classList.contains('chat-copy') ? [Math.round(e.getBoundingClientRect().top), Math.round(document.querySelector('.view-head').getBoundingClientRect().bottom), e.getAttribute('aria-label')] : null; })()")
        if r and r[0] < r[1] - 1:
            under.append(r)
    wall.check(r and r[2].startswith("Copy the answer: Answer") and not under, "a button in the conversation that has the focus is never under the head, and says which answer it copies", [r, under])
    page.close()


def chat_markdown_350(wall):
    """#1224 at 350 px, light and dark: tables, escaped pipes, code blocks with pipes, raw HTML/comments,
    lists, safe links, copy, and wide-table horizontal scroll inside its own box reachable by keyboard."""
    for scheme in ("dark", "light"):
        snap = crowd(4)
        now = int(time.time())
        older_md = (
            "# Heading one\n\n"
            "## Heading two\n\n"
            "See [guide](https://example.org/docs) and [a very long inline link label that definitely wraps across more than one line at 350 px](https://example.org/wrap) and [bad](javascript:alert(1)).\n\n"
            "| Key | Value |\n|---|---|\n| a\\|b | ok |\n\n"
            "- one\n\n  second para\n  - nested\n3. three\n\n"
            "> quote one\n>\n> quote two\n\n"
            "```sh\n| pipe | code |\n|---|---|\n```\n\n"
            "inline <b>raw</b> <!-- keep-comment -->\n\n"
            "<script>alert(1)</script>"
        )
        wide_md = (
            "### Wide report\n\n"
            "| Repo | Metric | Before | After | Margin | Notes |\n"
            "|---|---|---|---|---|---|\n"
            "| klepsydra | Render | 165 ms | 163 ms | a\\|b | Wraps prose cleanly inside cells |\n"
            "| sessionview | Scroll | 5274 ms | 3834 ms | c\\|d | Scrolls horizontally at 350 px |\n"
            "| queuepanel | Repaint | 14 ms | 11 ms | e\\|f | Preserves focus and horizontal scroll |\n\n"
            "```sh\necho view\n```\n"
        )
        typed = "| not | table |\n|---|---|\n| **raw** | `code` |"
        card = snap["sessions"][1]
        card |= {"reply": {"text": wide_md[:300], "at": now - 60}, "said": None, "prompt": {"text": typed, "at": now - 90}}
        page = app_wall(wall, 350, 900, snap, "E")
        if scheme == "light":
            wear_scheme(page, "light")
            laid(page)
        page.evaluate(
            """([older, wide, typed]) => {
              const t = [
                { kind: 'you', text: typed, at: null },
                { kind: 'agent', text: older, at: null },
                { kind: 'you', text: typed, at: null },
                { kind: 'agent', text: wide, at: null },
              ];
              window.__copied = [];
              Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (v) => { window.__copied.push(v); } } });
              window.__answers = {
                ...window.__answers,
                session_message: async () => wide,
                session_chat: async ({ after }) => after != null ? { said: [], older: null, newer: t.length, more: false, anew: false } : { said: t, older: null, newer: t.length, more: false, anew: false },
              };
            }""",
            [older_md, wide_md, typed],
        )
        page.evaluate("(k) => [...document.querySelectorAll('#wall > .card')].find((c) => c.dataset.key === k).querySelector('.task').click()", card["session_id"])
        page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length === 1 && document.querySelectorAll('.view-message table').length === 1")
        laid(page)

        got = page.evaluate("""(typed) => {
          const pane = document.querySelector('#portrait .view-text');
          const msg = document.querySelector('#portrait .view-message');
          const agent = document.querySelector('#portrait .chat-agent .chat-words');
          const you = document.querySelector('#portrait .chat-you .chat-words');
          const prompt = document.querySelector('#portrait .view-prompt');
          const wrap = msg.querySelector('.q-table');
          const taskFs = parseFloat(getComputedStyle(document.querySelector('#portrait .view-task')).fontSize);
          const h3 = agent.querySelector('h3');
          const h3Fs = h3 ? parseFloat(getComputedStyle(h3).fontSize) : null;
          const th = msg.querySelector('th');
          const td = msg.querySelector('td');
          const pre = agent.querySelector('pre');
          return {
            paneScroll: pane.scrollWidth <= pane.clientWidth + 1,
            docScroll: document.documentElement.scrollWidth <= innerWidth + 1,
            wrapScrolls: wrap.scrollWidth > wrap.clientWidth + 1,
            wrapAttrs: [wrap.tabIndex, wrap.getAttribute('role'), wrap.getAttribute('aria-label')],
            agentCells: [...agent.querySelectorAll('td')].map((c) => c.textContent),
            msgCells: [...msg.querySelectorAll('td')].map((c) => c.textContent),
            codeBlocks: [...agent.querySelectorAll('pre code')].map((c) => c.textContent),
            agentTables: agent.querySelectorAll('table').length,
            lists: [agent.querySelectorAll('ul').length, agent.querySelectorAll('ol').length, agent.querySelector('ol')?.getAttribute('start')],
            unsafe: document.querySelectorAll('#portrait .md :is(a, b, script, [href])').length,
            htmlText: agent.textContent.includes('<b>raw</b>') && agent.textContent.includes('<!-- keep-comment -->') && agent.textContent.includes('<script>alert(1)</script>'),
            links: [...agent.querySelectorAll('.q-link')].map((l) => [l.textContent, l.getAttribute('data-tip'), l.getAttribute('role'), l.getAttribute('aria-label'), l.getClientRects().length]),
            copyLinkBtns: [...agent.querySelectorAll('button.q-copy')].filter((b) => b.textContent === 'Copy link').length,
            youPlain: [you.querySelectorAll('table, strong, code').length === 0 && you.textContent === typed, prompt.querySelectorAll('table, strong, code').length === 0 && prompt.textContent.length > 0],
            headingSmall: h3Fs !== null && h3Fs <= taskFs,
            thColor: th && getComputedStyle(th).color,
            tdColor: td && getComputedStyle(td).color,
            preBg: pre && getComputedStyle(pre).backgroundColor,
            codeCopyPos: [agent.querySelector('.q-code'), msg.querySelector('.q-code')].map((box) => {
              const [first, second] = box ? [...box.children] : [];
              const r0 = first?.getBoundingClientRect();
              const r1 = second?.getBoundingClientRect();
              return box ? [first?.className, second?.tagName, r0 && r1 ? Math.round(r1.top - r0.bottom) : null] : null;
            }),
            paraGaps: [agent.querySelectorAll('li > p'), agent.querySelectorAll('blockquote > p')].map((ps) =>
              ps.length >= 2 ? Math.round(ps[1].getBoundingClientRect().top - ps[0].getBoundingClientRect().bottom) : null,
            ),
          };
        }""", typed)
        # Keyboard focus and scroll on the overflowing wide table, then grow the reply below it
        page.locator("#portrait .view-message .q-table").focus()
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowRight")
        laid(page)
        scrolled = page.evaluate("document.querySelector('#portrait .view-message .q-table').scrollLeft")
        page.evaluate("""([snap, grown]) => {
          window.__keptWrap = document.querySelector('#portrait .view-message .q-table');
          window.__answers.session_message = async () => grown;
          snap.sessions[1].reply.at += 1;
          window.__channel.onmessage(snap);
        }""", [snap, wide_md + "\n\nMore words after the table."])
        page.wait_for_function("document.querySelector('#portrait .view-message').textContent.includes('More words after the table.')")
        laid(page)
        after_grow = page.evaluate("""() => {
          const w = document.querySelector('#portrait .view-message .q-table');
          return { same: w === window.__keptWrap, scrollLeft: w.scrollLeft, focused: document.activeElement === w };
        }""")
        # Copy raw markdown, code block, and link (via keyboard Enter on the link itself)
        page.evaluate("document.querySelector('#portrait .chat-agent .chat-copy').click()")
        page.evaluate("document.querySelector('#portrait .chat-agent .q-code .q-copy').click()")
        page.locator("#portrait .chat-agent .q-link").first.focus()
        page.keyboard.press("Enter")
        page.wait_for_function("window.__copied.length === 3")
        copied = page.evaluate("window.__copied")
        note_text = page.evaluate("document.querySelector('#portrait .view-acts .note').textContent")

        wall.check(
            got["paneScroll"] and got["docScroll"] and got["wrapScrolls"] and got["wrapAttrs"] == [0, "region", "Table: Repo, Metric, Before"] and scrolled > 0 and after_grow == {"same": True, "scrollLeft": scrolled, "focused": True},
            f"350 {scheme}: wide table scrolls inside its own box by keyboard and keeps focus and scroll when reply grows",
            [got["paneScroll"], got["docScroll"], got["wrapScrolls"], got["wrapAttrs"], scrolled, after_grow],
        )
        wall.check(
            got["agentCells"] == ["a|b", "ok"] and "a|b" in got["msgCells"] and got["codeBlocks"] == ["| pipe | code |\n|---|---|"] and got["agentTables"] == 1,
            f"350 {scheme}: escaped pipe stays in cell, code block with pipes stays code",
            [got["agentCells"], got["codeBlocks"], got["agentTables"]],
        )
        wall.check(
            got["lists"] == [2, 1, "3"] and got["unsafe"] == 0 and got["htmlText"] and got["copyLinkBtns"] == 0
            and got["links"][0][:4] == ["guide", "https://example.org/docs", "button", "Copy link: guide"]
            and got["links"][1][4] > 1
            and got["headingSmall"] and got["youPlain"] == [True, True],
            f"350 {scheme}: lists, raw HTML/comments, clickable wrapping links, small headings, and user text as typed",
            got,
        )
        wall.check(
            copied == [older_md, "| pipe | code |\n|---|---|", "https://example.org/docs"] and note_text == "Copied." and got["thColor"] != got["tdColor"] and got["preBg"]
            and got["codeCopyPos"] == [["q-copy", "PRE", 4], ["q-copy", "PRE", 4]]
            and all(isinstance(g, int) and g > 0 for g in got["paraGaps"]),
            f"350 {scheme}: copy gives raw reply, code text, and link URL with Copied feedback; table and code colours applied; Copy sits 4 px above pre; paragraphs in list/quote spaced",
            [copied, note_text, got["thColor"], got["tdColor"], got["preBg"], got["codeCopyPos"], got["paraGaps"]],
        )
        page.close()


def chat_markdown_1920(wall):
    """#1224 at 1920 px: normal tables fit without scroll stop, very wide tables scroll in box,
    cut-off and streaming replies render cleanly without DOM churn on unchanged entries."""
    snap = crowd(4)
    now = int(time.time())
    normal_md = "| Check | Status |\n|---|---|\n| Lint | **ok** |\n| Tests | `158` |"
    wide_md = (
        "| C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | C9 | C10 |\n"
        "|---|---|---|---|---|---|---|---|---|---|\n"
        "| alpha_identifier | beta_identifier | gamma_identifier | delta_identifier | epsilon_identifier | zeta_identifier | eta_identifier | theta_identifier | iota_identifier | kappa_identifier |\n"
    )
    cut_md = "| File | Note |\n|---|---|\n| `a.js` | ok\n| `b.js` |"
    full_md = "| File | Note |\n|---|---|\n| `a.js` | ok |\n| `b.js` | **done** |"
    card = snap["sessions"][1]
    card |= {"reply": {"text": cut_md, "at": now - 60}, "said": None, "prompt": {"text": "Run checks", "at": now - 90}}
    page = app_wall(wall, 1920, 1000, snap, "E")
    page.evaluate(
        """([normal, wide, cut, full]) => {
          const t = [
            { kind: 'agent', text: normal, at: null },
            { kind: 'agent', text: wide, at: null },
            { kind: 'you', text: 'Run checks', at: null },
            { kind: 'agent', text: cut, at: null },
          ];
          window.__whole = null;
          window.__answers = {
            ...window.__answers,
            session_message: async () => window.__whole,
            session_chat: async ({ after }) => after != null ? { said: [], older: null, newer: t.length, more: false, anew: false } : { said: t, older: null, newer: t.length, more: false, anew: false },
          };
        }""",
        [normal_md, wide_md, cut_md, full_md],
    )
    page.evaluate("(k) => [...document.querySelectorAll('#wall > .card')].find((c) => c.dataset.key === k).querySelector('.task').click()", card["session_id"])
    page.wait_for_function("document.querySelectorAll('.view-chat .chat-agent').length === 2 && document.querySelectorAll('.view-message table').length === 1")
    laid(page)

    got = page.evaluate("""() => {
      const pane = document.querySelector('#portrait .view-text');
      const wraps = [...document.querySelectorAll('#portrait .view-chat .q-table')];
      window.__kept = [wraps[0].querySelector('table'), document.querySelector('#portrait .view-message table')];
      return {
        paneScroll: pane.scrollWidth <= pane.clientWidth + 1,
        normalScrolls: wraps[0].scrollWidth > wraps[0].clientWidth + 1,
        normalTab: wraps[0].getAttribute('tabindex'),
        wideScrolls: wraps[1].scrollWidth > wraps[1].clientWidth + 1,
        wideTab: wraps[1].getAttribute('tabindex'),
        cutRows: document.querySelectorAll('#portrait .view-message tbody tr').length,
      };
    }""")
    # Click "Earlier messages" so the wide table in chat history becomes keyboard-reachable, and scroll it
    page.locator("#portrait .view-newest").click()
    laid(page)
    wide_tab = page.evaluate("document.querySelectorAll('#portrait .view-chat .q-table')[1].getAttribute('tabindex')")
    page.locator("#portrait .view-chat .q-table").nth(1).focus()
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    laid(page)
    wide_scrolled = page.evaluate("document.querySelectorAll('#portrait .view-chat .q-table')[1].scrollLeft")
    # Jump back down to newest, then resend identical snapshot -> unchanged DOM tables must not be redrawn
    page.locator("#portrait .view-newest").click()
    laid(page)
    page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
    laid(page)
    same = page.evaluate("window.__kept[0] === document.querySelector('#portrait .view-chat .q-table table') && window.__kept[1] === document.querySelector('#portrait .view-message table')")

    # Live streaming update on current message grows cleanly without throwing
    card["reply"] = {"text": full_md, "at": now - 55}
    page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
    page.wait_for_function("document.querySelector('#portrait .view-message strong')?.textContent === 'done'")
    laid(page)
    grown = page.evaluate("document.querySelectorAll('#portrait .view-message tbody tr').length")

    wall.check(
        got["paneScroll"] and not got["normalScrolls"] and got["normalTab"] is None and got["wideScrolls"] and got["wideTab"] == "-1" and wide_tab == "0" and wide_scrolled > 0 and got["cutRows"] == 2,
        "1920: normal table needs no scroll tab stop, wide table scrolls in box when active, cut-off table renders",
        [got, wide_tab, wide_scrolled],
    )
    wall.check(same and grown == 2, "1920: unchanged messages keep their DOM nodes, and live updates redraw cleanly", [same, grown])
    page.close()


def session_view(wall):
    """A click on a card opens its session (#968): the figure beside every text the card holds, uncut, its whole message
    read from the app, repainted by each snapshot; Escape gives focus back. A card's own controls open nothing else."""
    whole = "First paragraph of a long answer. " * 40 + "\n\n- the **last** item"
    for width, height in ((1920, 1000), (960, 1000), (420, 900), (900, 420)):
        snap = crowd(8, long=True)
        snap["sessions"][0] |= {"reply": {"text": LINE * 6, "at": int(time.time()) - 60}, "said": None}  # crowd leaves the orchestrator's words short
        page = app_wall(wall, width, height, snap, "E")
        shown = {s["session_id"]: max((s.get("reply"), s.get("said")), key=lambda m: m["at"] if m else -1) for s in snap["sessions"]}
        page.evaluate("([shown, t]) => { window.__answers = { ...window.__answers, session_message: ({ id }) => (shown[id]?.text ?? '') + t }; }", [shown, whole])
        ids = page.evaluate("[...document.querySelectorAll('#wall > .card')].filter((c) => c.checkVisibility()).map((c) => c.dataset.key)")
        bad = []
        for key in ids:
            page.evaluate("(k) => [...document.querySelectorAll('#wall > .card')].find((c) => c.dataset.key === k).querySelector('.task').click()", key)
            page.wait_for_function("document.querySelector('.view-message').textContent.includes('the last item') || !document.getElementById('portrait').open", timeout=5000)
            got = page.evaluate(VIEW)
            card = page.evaluate("(k) => { const c = [...document.querySelectorAll('#wall > .card')].find((c) => c.dataset.key === k); return { name: c.querySelector('.name').textContent, task: c.querySelector('.task').textContent, asking: c.classList.contains('asking') }; }", key)
            placed = got["art"] is None or height < 520 or (got["art"]["above"] if width <= 760 else got["art"]["left"])
            if not (got["open"] and got["name"] == card["name"] and got["task"] == card["task"] and bool(got["ask"]) == card["asking"] and "the last item" in got["message"]
                    and page.locator("#portrait .view-message li").last.text_content() == "the last item"
                    and {"Repo", "Branch"} <= set(got["facts"]) and not got["cut"] and not got["side"] and got["acts"] and got["inside"] and placed and got["moving"] == 0):
                bad.append((key, {**got, "message": got["message"][-30:]}))
            page.keyboard.press("Escape")
            page.wait_for_function("!document.getElementById('portrait').open && !document.getElementById('portrait').contains(document.activeElement)")
            back = page.evaluate("[document.activeElement.className, document.activeElement.closest('.card')?.dataset.key]")
            if back != ["look", key]:
                bad.append((key, back))
        wall.check(len(ids) >= 5 and not bad, f"{width}x{height}: each card opens whole, nothing cut, and gives focus back", bad[:2])
        page.close()

    page = app_wall(wall, 1920, 1000, crowd(4), "E")
    page.locator("#wall > .card .task").nth(1).click()
    snap = crowd(4)
    snap["sessions"][1] |= {"name": "A new task came in", "reply": {"text": "The newest words", "at": int(time.time()) + 5}, "said": None}
    page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
    page.wait_for_function("document.querySelector('.view-task').textContent === 'A new task came in'")
    live = page.evaluate(VIEW)
    asked = page.evaluate("window.__calls.filter(([c]) => c === 'session_message').length")
    wall.check(live["message"] == "The newest words" and asked == 0, "an open view follows its session; a message the card holds whole is never asked for", [live["message"], asked])
    snap["sessions"].pop(1)
    page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
    page.wait_for_function("document.querySelectorAll('#wall > .card').length === 3")
    left = page.evaluate(VIEW)
    gone = page.evaluate("[document.querySelector('.view-state .words').textContent, document.querySelector('.view-jump').getAttribute('aria-disabled')]")
    wall.check(left["open"] and left["message"] == "The newest words" and gone == ["left the wall", "true"], "its card gone, the view keeps its last words, says so and has nothing left to press", [left["message"], gone])
    page.keyboard.press("Escape")

    page.evaluate("window.__calls.length = 0")
    page.locator("#wall > .card .jump:visible").first.click()
    wall.check(not page.evaluate("document.getElementById('portrait').open") and page.evaluate("window.__calls.some(([c]) => c === 'jump_to_terminal')"),
               "a card's own button does its own work and opens no view", page.evaluate("window.__calls"))
    page.evaluate("getSelection().selectAllChildren(document.querySelector('#wall > .card .reply'))")
    page.evaluate("document.querySelector('#wall > .card .reply').click()")
    wall.check(not page.evaluate("document.getElementById('portrait').open"), "a click that ends a selection opens nothing", page.evaluate("getSelection().toString().length"))
    page.evaluate("getSelection().removeAllRanges()")
    for control in (".menu", ".jump"):
        page.evaluate("(q) => [...document.querySelectorAll('#wall > .card ' + q)].find((b) => b.checkVisibility()).dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 }))", control)
        wall.check(not page.evaluate("document.getElementById('portrait').open"), f"{control} opens no view", control)
        page.keyboard.press("Escape")
    # A press on Open terminal that slides off it before it is let go is taken back: it does nothing at all.
    page.evaluate("window.__calls.length = 0")
    at = [page.locator(f"#wall > .card:nth-of-type(2) {q}").bounding_box() for q in (".jump", ".task")]
    page.mouse.move(at[0]["x"] + 8, at[0]["y"] + 8)
    page.mouse.down()
    page.mouse.move(at[1]["x"] + 8, at[1]["y"] + 8, steps=4)
    page.mouse.up()
    slid = page.evaluate("[document.getElementById('portrait').open, window.__calls.some(([c]) => c === 'jump_to_terminal'), getSelection().isCollapsed]")
    wall.check(slid == [False, False, True], "a press on Open terminal let go over the task opens nothing", slid)
    # A double click by the card's outer edge, where the view leaves its backdrop, opens the view and keeps it.
    edge = page.locator("#wall > .card").nth(1).bounding_box()
    page.mouse.dblclick(edge["x"] + edge["width"] - 6, edge["y"] + 6)
    twice = page.evaluate("document.getElementById('portrait').open")
    wall.check(twice, "a double click opens the view once and leaves it open", twice)
    page.keyboard.press("Escape")
    # However slow its second click: here on Open terminal, where the view has put it.
    page.locator("#wall > .card .task").first.click()
    jump = page.locator("#portrait .view-jump").bounding_box()
    page.evaluate("window.__calls.length = 0")
    page.wait_for_timeout(700)
    page.mouse.move(jump["x"] + jump["width"] / 2, jump["y"] + jump["height"] / 2)
    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)
    late = page.evaluate("[document.getElementById('portrait').open, window.__calls.some(([c]) => c === 'jump_to_terminal')]")
    wall.check(late == [True, False], "a slow second click presses nothing in the view it opened", late)
    for _ in range(2):  # Shift, held until it repeats
        page.keyboard.down("Shift")
    page.mouse.down(click_count=3)
    page.mouse.up(click_count=3)
    page.keyboard.up("Shift")
    held = page.evaluate("[document.getElementById('portrait').open, window.__calls.some(([c]) => c === 'jump_to_terminal')]")
    wall.check(held == [True, False], "nor does one with a modifier key held: only a key that does something ends a double click", held)
    # A key between two clicks makes them two: the view shut by Escape opens again at once.
    page.keyboard.press("Escape")
    again = page.locator("#wall > .card .task").first.bounding_box()
    page.mouse.move(again["x"] + 4, again["y"] + 4)
    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)
    back = page.evaluate("document.getElementById('portrait').open")
    wall.check(back, "a click right after Escape opens the view again", back)
    page.mouse.move(jump["x"] + jump["width"] / 2, jump["y"] + jump["height"] / 2)
    page.evaluate("window.__calls.length = 0")
    page.mouse.down(click_count=3)
    page.mouse.up(click_count=3)
    third = page.evaluate("[document.getElementById('portrait').open, window.__calls.some(([c]) => c === 'jump_to_terminal')]")
    wall.check(third == [True, False], "and the click that makes it a double one presses nothing in it", third)
    # A double click outside shuts the view, and its second click does nothing beneath: not on the figure, Open terminal or the
    # menu, and not on a card's words, which would open a view again. Each at a place the view leaves clear.
    for control in (".look", ".jump", ".menu", ":is(.task, .name, .reply, .where)"):
        if not page.evaluate("document.getElementById('portrait').open"):
            page.locator("#wall > .card .task").first.click()
        page.wait_for_timeout(350)  # it has grown to its place
        at = page.evaluate("""(q) => { const v = document.getElementById('portrait').getBoundingClientRect();
          return [...document.querySelectorAll('#wall > .card ' + q)].filter((b) => b.checkVisibility()).map((b) => b.getBoundingClientRect())
            .map((r) => [r.x + r.width / 2, r.y + r.height / 2]).find(([x, y]) => (x < v.left - 4 || x > v.right + 4 || y < v.top - 4 || y > v.bottom + 4) && x > 0 && y > 0 && x < innerWidth && y < innerHeight) ?? null; }""", control)
        page.evaluate("window.__calls.length = 0")
        if at:
            page.mouse.dblclick(*at)
        done = at and page.evaluate("[document.getElementById('portrait').open, window.__calls.some(([c]) => c === 'jump_to_terminal'), document.querySelector('.menu[aria-expanded=true]') !== null]")
        wall.check(done == [False, False, False], f"a double click outside, over {control}, only shuts the view", [at, done])
    page.evaluate("getSelection().removeAllRanges()")
    # Nor does one that shuts something else: a double click on Cancel, whose second click falls on what its dialog
    # covered, a card's words and then its figure.
    for under in (".task", ".look"):
        page.evaluate("getSelection().removeAllRanges()")
        page.locator("#wall > .card:not(.orchestrator) .menu:visible").first.click()
        page.get_by_role("menuitem", name="End session…").click()
        page.wait_for_function("document.getElementById('end-dialog').open")
        at = page.evaluate("""(q) => { const mid = (el) => { const r = el.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; };
          const d = document.getElementById('end-dialog'), to = mid(document.querySelector('#wall > .card ' + q)), from = mid(d.querySelector('.end-cancel'));
          d.style.translate = `${to[0] - from[0]}px ${to[1] - from[1]}px`;
          return to; }""", under)
        page.mouse.dblclick(*at)
        left = page.evaluate("([x, y, q]) => [document.getElementById('end-dialog').open, document.getElementById('portrait').open, document.elementFromPoint(x, y)?.closest('#wall > .card ' + q) !== null]", [*at, under])
        page.evaluate("document.getElementById('end-dialog').style.translate = ''")
        wall.check(left == [False, False, True], f"a double click on Cancel over a card's {under} shuts its dialog and opens no session", left)
        page.evaluate("document.getElementById('portrait').close()")
    page.evaluate("getSelection().removeAllRanges()")
    # A mark is no control: a click on it opens the session as one beside it does.
    page.evaluate("() => { const m = document.querySelector('#wall > .card .partial'); m.hidden = false; m.closest('.ledger-line').hidden = false; m.textContent = 'partial'; }")
    page.locator("#wall > .card .partial").first.click()
    marked = page.evaluate("document.getElementById('portrait').open")
    wall.check(marked, "a click on a card's mark opens its session", marked)
    page.keyboard.press("Escape")
    page.evaluate("getSelection().removeAllRanges()")
    page.locator(OPENER).first.focus()
    page.keyboard.press("Enter")
    # A selection dragged past the view's edge leaves it open; a press on the backdrop shuts it.
    box = page.locator("#portrait .view-task").bounding_box()
    page.mouse.move(box["x"] + 5, box["y"] + 5)
    page.mouse.down()
    page.mouse.move(4, 4, steps=4)
    page.mouse.up()
    still = page.evaluate("document.getElementById('portrait').open")
    page.mouse.click(4, 4)
    wall.check(still and not page.evaluate("document.getElementById('portrait').open"), "a selection dragged out of the view keeps it, a click outside shuts it", still)
    page.locator(OPENER).first.focus()
    page.keyboard.press("Enter")
    page.evaluate("window.__calls.length = 0")
    page.click("#portrait .view-jump")
    wall.check(page.evaluate("window.__calls.some(([c]) => c === 'jump_to_terminal')"), "Enter on the figure opens the view, whose Open terminal reaches the session", page.evaluate("window.__calls"))
    page.close()

    # The whole message: a read that failed is asked again, another message's is never shown, a view opens at its top.
    snap = crowd(4, long=True)
    card = snap["sessions"][1]
    words = "The same first words. " * 20
    card |= {"reply": {"text": words[:300], "at": int(time.time()) - 60}, "said": None}
    page = app_wall(wall, 1920, 1000, snap, "E")
    page.evaluate("() => { window.__whole = () => Promise.reject('gone'); window.__answers = { ...window.__answers, session_message: () => window.__whole() }; }")
    says = "document.querySelector('.view-message').textContent"
    page.locator("#wall > .card .task").nth(1).click()
    page.wait_for_function("window.__calls.some(([c]) => c === 'session_message')")
    page.wait_for_timeout(50)
    failed = page.evaluate("[document.querySelector('.view-message').textContent, document.querySelector('#portrait .view-cut').hidden, document.querySelector('#portrait .view-cut').textContent, document.querySelector('#portrait .view-cut').getAttribute('aria-label')]")
    page.evaluate("(t) => { window.__whole = () => t; }", words + "First ending. " + "More of it. " * 300)
    page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
    page.wait_for_function(f"{says}.includes('First ending.')")
    cut_gone = page.evaluate("document.querySelector('#portrait .view-cut').hidden")
    page.evaluate("document.querySelector('.view-text').scrollTop = 400")
    page.keyboard.press("Escape")
    card["reply"]["at"] += 30
    page.evaluate("(t) => { window.__whole = () => t; }", words + "Second ending. " + "More of it. " * 300)  # long enough to scroll
    page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
    page.locator("#wall > .card .task").nth(1).click()
    page.wait_for_function(f"{says}.includes('Second ending.')")
    top = page.evaluate("document.querySelector('.view-text').scrollTop")
    page.keyboard.press("Escape")
    card["reply"]["at"] += 30
    page.evaluate("() => { window.__whole = () => 'Words of another message altogether'; window.__calls.length = 0; }")
    page.evaluate("(snap) => window.__channel.onmessage(snap)", snap)
    page.locator("#wall > .card .task").nth(1).click()
    page.wait_for_function("window.__calls.some(([c]) => c === 'session_message')")
    page.wait_for_timeout(50)
    other = page.evaluate(says)
    wall.check(failed == [words[:300], False, "\u2026Message truncated", None] and cut_gone and top == 0 and other.startswith("The same first words.") and "another" not in other,
               "a failed read is asked again, a newer message with the same start shows its own end, and another message's words never show", [failed[0][-20:], failed[1:], cut_gone, top, other[-40:]])
    page.close()

    page = wall.open(1920, 1000, 8)
    page.locator("#wall > .card .task").nth(1).click()
    grows = page.evaluate("document.getElementById('portrait').getAnimations().map((a) => [a.effect.getTiming().duration, a.effect.getKeyframes()[0].transform !== 'none'])")
    wall.check(grows == [[240, True]], "with motion allowed the view grows out of its card, once", grows)
    page.close()


# The session view's split (#1171): the picture's column, its handle's place and values, and what is kept.
SPLIT = """() => {
  const v = document.getElementById('portrait'), g = v.querySelector('.view-grip'), s = v.querySelector('.stands').getBoundingClientRect(), t = v.querySelector('.view-text').getBoundingClientRect(), r = g.getBoundingClientRect();
  const art = [...v.querySelectorAll('.full')].find((el) => el.checkVisibility()), a = art?.getBoundingClientRect();
  return { open: v.open, picture: Math.round(s.width), words: Math.round(t.width), view: v.clientWidth, high: Math.round(s.height), stacked: s.bottom <= t.top + 1,
    handle: g.checkVisibility() ? [Math.round(r.width), Math.round((r.left + r.right) / 2 - s.right)] : null, value: ['min', 'now', 'max'].map((k) => Number(g.getAttribute('aria-value' + k))),
    filled: Boolean(a) && Math.abs(a.width - s.width) < 1 && Math.abs(a.height - s.height) < 1 && getComputedStyle(art).objectFit === 'cover',
    kept: localStorage.getItem('klepsydra.session.split'), focus: document.activeElement.classList[0] ?? null, tip: g.matches('[data-tip-on]') };
}"""

TWO_FRAMES = "() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))"


def handle_at(page, down=300):
    """The middle of the session view's handle, `down` px from its top."""
    box = page.locator("#portrait .view-grip").bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + down


# The session view with one side alone: which, how much of the picture shows and how it lies in its side, and what is in sight.
ALONE = """() => { const v = document.getElementById('portrait'), q = (s) => v.querySelector(s), r = (e) => e.getBoundingClientRect(), shown = (e) => Boolean(e?.checkVisibility());
  const inside = (e) => { const b = r(e), k = r(v); return shown(e) && b.left >= k.left - 1 && b.right <= k.right + 1 && b.top >= k.top - 1 && b.bottom <= k.bottom + 1; };
  const pic = [...v.querySelectorAll('.full')].find(shown), side = q('.stands'), grip = q('.view-grip'), back = q('.view-back');
  let art = null;
  if (pic) { const a = r(pic), of = pic.matches('video') ? 1 : pic.naturalWidth / pic.naturalHeight, high = Math.min(a.height, a.width / of), s = r(side);
    art = { fit: getComputedStyle(pic).objectFit, high: Math.round(high), wide: Math.round(high * of), room: [Math.round(s.width), Math.round(s.height)], in: a.left >= s.left - 1 && a.right <= s.right + 1 && a.top >= s.top - 1 && a.bottom <= s.bottom + 1, backdrop: getComputedStyle(side, '::before').backgroundImage !== 'none' || getComputedStyle(side).backgroundImage !== 'none' }; }
  return { open: v.open, only: v.dataset.only ?? null, art, words: shown(q('.view-message')) ? Math.round(r(q('.view-text')).width) : 0, view: v.clientWidth, line: Math.round(r(q('.view-message')).width),
    ask: q('.view-ask').hidden ? null : inside(q('.view-ask')), acts: [q('.view-jump'), q('.view-acts .close')].every(inside), back: shown(back) && inside(back) ? back.textContent : null, hint: shown(q('.view-hint')) ? q('.view-hint').textContent : null,
    grip: grip.hidden ? null : [r(grip).left >= r(v).left, r(grip).right <= r(v).right + 1, grip.getAttribute('aria-valuetext')], focus: document.activeElement.className, moves: v.getAnimations({ subtree: true }).filter((a) => a.effect.target.matches?.('.stands, .told')).length,
    kept: [localStorage.getItem('klepsydra.session.split'), localStorage.getItem('klepsydra.session.words')] }; }"""


def session_split_ends(wall):
    """The line goes all the way (#1189): let go well past a limit, the words or the character stand alone, by pointer and by key, with
    every way back; a waiting question and the buttons stay in sight, and a character alone is whole in every theme."""
    page = app_wall(wall, 1920, 1050, crowd(6, long=True), "E")

    def open_card(n):
        page.locator("#wall > .card .task").nth(n).click()
        page.wait_for_function("document.getElementById('portrait').getAnimations().length === 0")

    def drag(to, let_go=True):
        x, y = handle_at(page)
        page.mouse.move(x, y + 200)
        page.mouse.down()
        page.mouse.move(to, y + 200, steps=5)
        page.evaluate(TWO_FRAMES)
        during = page.evaluate(ALONE)
        if let_go:
            page.mouse.up()
        return during, page.evaluate(ALONE)

    open_card(0)  # he waits for an answer
    split = page.evaluate(SPLIT)["picture"]
    left, right = page.evaluate("(() => { const r = document.getElementById('portrait').getBoundingClientRect(); return [r.left, r.right]; })()")
    near = drag(left + 200, let_go=False)[0]
    far = drag(left + 60)
    wall.check([near["only"], near["hint"], far[0]["only"], far[0]["hint"]] == [None, "Further left for words only", None, "Let go for words only"], "a drag past a limit says what letting go does, and hides nothing before", [near, far[0]])
    words = far[1]
    wall.check(words["open"] and words["only"] == "words" and words["art"] is None and words["words"] >= words["view"] - 2 and words["ask"] and words["acts"] and words["back"] == "Show character" and words["hint"] is None and words["grip"] == [True, True, "Words only"] and words["moves"] == 0,
               "let go there, the words stand alone over the whole width, with the question, the buttons and a way back, and nothing moves where motion is reduced", words)
    page.keyboard.press("Escape")
    open_card(1)
    again = page.evaluate(ALONE)
    page.locator("#portrait .view-back").click()
    back = page.evaluate(ALONE)
    wall.check(again["only"] == "words" and again["focus"] == "view-text" and back["only"] is None and page.evaluate(SPLIT)["picture"] == split and back["focus"] == "view-text", "the next view opens so too; the button brings the character back at the split it had", [again, back])
    page.keyboard.press("Escape")

    open_card(0)
    during, alone = drag(right + 300)  # past the view, over the backdrop
    wall.check(during["hint"] == "Let go for the character only" and alone["open"] and alone["only"] == "figure" and alone["words"] == 0 and alone["ask"] and alone["acts"] and alone["back"] == "Show words" and alone["grip"] == [True, True, "Character only"] and alone["focus"] == "view-text",
               "let go past the other, the character stands alone, with the question, the buttons and a way back, and the question keeps the focus", [during, alone])
    stops = []
    for _ in range(6):
        page.keyboard.press("Tab")
        page.evaluate("dispatchEvent(new Event('resize'))")  # what a repaint does too: it lays the two out again
        stops.append(page.evaluate("document.activeElement.className"))
    wall.check("view-jump" in stops and "close" in stops, "with a question waiting, Tab goes on to every button, whatever is painted meanwhile", stops)
    drag(right - 500)
    returned = page.evaluate(ALONE)
    wall.check(returned["only"] is None and returned["words"] >= 400 and returned["focus"] == "view-text", "a drag back brings the words, and they have the focus", returned)
    page.keyboard.press("Escape")
    open_card(1)  # nothing is asked here
    bare = drag(right + 300)[1]
    wall.check(bare["only"] == "figure" and bare["ask"] is None and bare["focus"] == "view-back", "with no question the way back has the focus", bare)
    page.keyboard.press("Escape")
    open_card(1)
    fresh = page.evaluate(ALONE)
    wall.check(fresh["only"] is None and fresh["words"] >= 400 and fresh["kept"][1] is None and fresh["focus"] == "view-text", "the character alone lasts only until the view closes, and the next opens with the focus on its words", fresh)
    page.focus("#portrait .view-grip")
    ways = []
    for key in ("Home", "Home", "Enter", "End", "End", "Enter", "Enter"):
        page.keyboard.press(key)
        s = page.evaluate(ALONE)
        ways.append([s["only"], s["focus"].split()[-1]])
    wall.check(ways == [[o, "view-grip"] for o in (None, "words", None, None, "figure", None, "words")], "Home or End once more goes to the end, Enter hides the character and brings it back, and the handle keeps the focus", ways)
    page.mouse.dblclick(*handle_at(page))
    first = page.evaluate(ALONE)
    wall.check(first["only"] is None and first["kept"] == [None, None], "a double click puts the first split back", first)
    page.close()

    # Alone, every theme's picture is whole: neither cut nor stretched, on a backdrop that fills its side.
    for theme in ("kourai", "dicebear", "professions"):
        bad = []
        for width, height in ((1920, 1050), (945, 1050), (1280, 640)):
            page = app_wall(wall, width, height, crowd(5), "E")
            page.evaluate("(t) => window.__theme.onmessage(t)", theme)
            page.wait_for_function("(t) => [...document.querySelectorAll('#wall > .card img')].some((i) => i.src.includes(`/faces/${t}/`))", arg=theme)
            for n in range(3):
                open_card(n)
                page.focus("#portrait .view-grip")
                page.keyboard.press("End")
                page.keyboard.press("End")
                page.wait_for_function("[...document.querySelectorAll('#portrait .full')].some((e) => e.checkVisibility() && (e.matches('video') || e.naturalWidth))")  # a loop at rest shows its square poster
                got = page.evaluate(ALONE)
                a = got["art"]
                if not (got["only"] == "figure" and a["fit"] == "contain" and a["in"] and a["backdrop"] and (a["high"] >= a["room"][1] - 2 or a["wide"] >= a["room"][0] - 2) and got["acts"] and got["ask"] is not False):
                    bad.append((width, n, got))
                page.keyboard.press("Escape")
            page.close()
        wall.check(not bad, f"{theme}: a character alone is whole, as large as its side allows, on a backdrop", bad[:2])

    # Where motion is allowed the side fades in, and a figure that moves is never loaded again.
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1050})
    watch(page)
    page.add_init_script("window.__layout = 'E';")
    page.add_init_script(TAURI_STUB % json.dumps(crowd(3)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
    painted(page, "document.querySelectorAll('#wall > .card').length > 0")
    page.locator("#wall > .card .task").first.click()
    page.wait_for_function("(() => { const v = document.querySelector('#portrait video'); return v && !v.hidden && v.currentTime > 0.3; })()")
    page.evaluate("() => { const v = document.querySelector('#portrait video'); window.__loads = 0; window.__was = v; window.__src = v.currentSrc; v.addEventListener('loadstart', () => window.__loads++); v.addEventListener('emptied', () => window.__loads++); }")
    page.focus("#portrait .view-grip")
    page.keyboard.press("Enter")
    fades = page.evaluate(ALONE)["moves"]
    page.keyboard.press("Enter")
    page.keyboard.press("End")
    page.keyboard.press("End")
    page.wait_for_function("(() => { const v = document.querySelector('#portrait video'); const at = window.__at ??= v.currentTime; return v.currentTime !== at && !v.paused; })()")
    still = page.evaluate("[window.__loads, window.__was === document.querySelector('#portrait video'), window.__src === window.__was.currentSrc]")
    wall.check(fades == 2 and still == [0, True, True], "where motion is allowed it fades, and the moving figure goes on, never loaded again", [fades, still])
    page.close()


def session_split(wall):
    """The line between the figure and the words slides (#1171): by pointer and by key, between limits that keep a face whole
    and the words readable, for every character's picture; kept as a share; the first split by a double click."""
    opened = "document.getElementById('portrait').getAnimations().length === 0"

    def open_card(page, n):
        page.locator("#wall > .card .task").nth(n).click()
        page.wait_for_function(opened)
        return page.evaluate(SPLIT)

    page = app_wall(wall, 1920, 1050, crowd(6, long=True), "E")
    first = open_card(page, 1)
    plain = page.evaluate("() => { const v = document.getElementById('portrait'), was = v.style.getPropertyValue('--figure-w'); v.style.removeProperty('--figure-w'); const w = v.querySelector('.stands').getBoundingClientRect().width; v.style.setProperty('--figure-w', was); return w; }")
    wall.check(abs(first["picture"] - plain) <= 1 and first["handle"] == [24, 0] and first["kept"] is None and first["focus"] == "view-text" and first["filled"],
               "the view opens as it did, a handle on its line, the focus on the words", [first, plain])
    x, y = handle_at(page)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 60, y, steps=3)
    page.mouse.move(x + 100, y + 40)
    page.evaluate(TWO_FRAMES)
    during = page.evaluate(SPLIT)
    page.mouse.up()
    after = page.evaluate(SPLIT)
    wall.check(during["picture"] == after["picture"] == first["picture"] + 100 and during["kept"] is None and abs(float(after["kept"]) - after["picture"] / after["view"]) < 0.001,
               "the picture follows the pointer, and is kept as a share of the view once it is let go", [first["picture"], during, after])
    # Let go past its limit, and not so far that a side goes (session_split_ends): it stands at the limit; and so at the other.
    ends = {}
    for name, to in (("widest", 1350), ("narrowest", 490)):
        x, y = handle_at(page)
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(to, y, steps=6)
        page.mouse.up()
        ends[name] = {**page.evaluate(SPLIT), **{k: v for k, v in page.evaluate(VIEW).items() if k in ("cut", "side", "acts", "inside")}}
    ok = all(e["open"] and e["filled"] and not e["cut"] and not e["side"] and e["acts"] and e["inside"] and e["words"] >= 400 for e in ends.values())
    wall.check(ok and ends["widest"]["value"][1] == ends["widest"]["value"][2] and ends["narrowest"]["value"][1] == ends["narrowest"]["value"][0] and ends["narrowest"]["picture"] < first["picture"] < ends["widest"]["picture"],
               "let go a little past a limit, it stops there with every word and button in sight", ends)
    page.mouse.move(*handle_at(page))
    page.mouse.down()
    page.mouse.move(900, 400, steps=3)
    page.keyboard.press("Escape")
    back = page.evaluate(SPLIT)
    page.mouse.up()
    wall.check(back["open"] and back["picture"] == ends["narrowest"]["picture"] and page.evaluate(SPLIT) == back, "Escape during a drag puts it back and closes nothing", back)
    page.mouse.dblclick(*handle_at(page))
    reset = page.evaluate(SPLIT)
    wall.check(reset["picture"] == first["picture"] and reset["kept"] is None, "a double click puts the first split back", reset)
    page.mouse.move(5, 5)
    page.locator("#portrait .view-text").focus()
    page.keyboard.press("Shift+Tab")
    on = page.evaluate(SPLIT)
    said = page.evaluate(browser_suite.TIP)
    steps = []
    for key in ("ArrowRight", "ArrowLeft", "Home", "End"):
        page.keyboard.press(key)
        steps.append(page.evaluate(SPLIT)["picture"])
    wall.check(on["focus"] == "grip" and on["tip"] and said and said["whole"] and "Double-click" in said["says"] and steps == [first["picture"] + 16, first["picture"], ends["narrowest"]["picture"], ends["widest"]["picture"]],
               "Tab reaches it, its tooltip says the double click, and the arrows, Home and End move it", [on, said, steps])
    page.keyboard.press("Escape")  # the tip
    page.keyboard.press("Escape")
    # One split for every character, and one that a smaller window shows less of keeps it.
    other = open_card(page, 2)
    page.set_viewport_size({"width": 945, "height": 1050})
    page.evaluate(TWO_FRAMES)  # the page hears of its new size as it draws
    half = page.evaluate(SPLIT)
    page.set_viewport_size({"width": 740, "height": 1050})
    page.evaluate(TWO_FRAMES)
    stacked = page.evaluate(SPLIT)
    page.set_viewport_size({"width": 1920, "height": 1050})
    page.evaluate(TWO_FRAMES)
    again = page.evaluate(SPLIT)
    wall.check(other["picture"] == again["picture"] == ends["widest"]["picture"] and half["handle"] and half["words"] >= 400 and stacked["handle"] is None and stacked["stacked"] and other["kept"] == again["kept"],
               "every character opens at it; half a screen holds it to its own limit, a narrow window stacks the two with no handle, and neither forgets it", [other, half, stacked, again])
    page.keyboard.press("Escape")
    # A double click on a card whose second click lands on the handle the first one brought there: slide the line over a card's words first.
    spot = page.evaluate("() => [...document.querySelectorAll('#wall > .card .task')].map((t) => t.getBoundingClientRect()).map((r) => [Math.round(r.x + 30), Math.round(r.y + 8)]).find(([x, y]) => x > 620 && x < 1160 && y > 120 && y < 930) ?? null")
    open_card(page, 1)
    page.mouse.move(*handle_at(page))
    page.mouse.down()
    page.mouse.move(spot[0], 500, steps=4)
    page.mouse.up()
    line = page.evaluate(SPLIT)
    page.keyboard.press("Escape")
    page.mouse.dblclick(*spot)
    landed = [page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.classList.contains('view-grip') ?? false", spot), page.evaluate(SPLIT)]
    wall.check(landed[0] and landed[1]["open"] and landed[1]["picture"] == line["picture"] and landed[1]["kept"] == line["kept"], "a double click on a card does not press the handle that comes under it", [spot, line, landed])
    page.close()

    # A finger that takes the handle while a palm rests on the page is not the browser's primary one: it drags as any other, and lets go.
    context = wall.browser.new_context(viewport={"width": 1920, "height": 1050}, has_touch=True)
    page = context.new_page()
    watch(page)
    page.add_init_script("window.__layout = 'E';")
    page.add_init_script(TAURI_STUB % json.dumps(crowd(3)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
    painted(page, "document.querySelectorAll('#wall > .card').length > 0")
    was = open_card(page, 1)
    x, y = handle_at(page)
    cdp = context.new_cdp_session(page)

    def touch(kind, *points):
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": px, "y": py, "id": i} for i, px, py in points]})

    palm = (0, 1300, 700)
    touch("touchStart", palm)
    touch("touchStart", palm, (1, x, y))
    for step in (40, 80, 120):
        touch("touchMove", palm, (1, x + step, y))
    touch("touchEnd", palm)
    touch("touchEnd")
    slid = page.evaluate(SPLIT)
    page.mouse.move(x - 100, y, steps=4)
    page.evaluate(TWO_FRAMES)
    wall.check(slid["picture"] == was["picture"] + 120 and slid["kept"] and page.evaluate(SPLIT)["picture"] == slid["picture"], "a finger drags it with a palm on the page, and nothing holds it after", [was, slid, page.evaluate(SPLIT)])
    context.close()

    # High contrast draws no backgrounds of the page's: the line still shows at rest.
    page = app_wall(wall, 1920, 1050, crowd(3), "E")
    page.emulate_media(forced_colors="active")
    open_card(page, 1)
    page.mouse.move(5, 5)
    line = page.evaluate("() => { const of = (e, p) => getComputedStyle(e, p).backgroundColor, g = document.querySelector('#portrait .view-grip'); return [of(g, '::after'), of(document.querySelector('#portrait .told')), of(document.getElementById('portrait'))]; }")
    wall.check(line[0] not in line[1:], "high contrast shows the line at rest", line)
    page.close()

    # Every theme's pictures at both limits: they fill their column, which never cuts a face that fills its picture to less than half the height.
    for theme, least in (("kourai", 0.3), ("dicebear", 0.5), ("professions", 0.5)):
        for width in (1920, 945):
            page = app_wall(wall, width, 1050, crowd(5), "E")
            page.evaluate("(t) => window.__theme.onmessage(t)", theme)
            page.wait_for_function("(t) => [...document.querySelectorAll('#wall > .card img')].some((i) => i.src.includes(`/faces/${t}/`))", arg=theme)
            bad = []
            for n in range(5):
                open_card(page, n)
                page.focus("#portrait .view-grip")
                for key in ("End", "Home"):  # a picture may open at its least already, and Home once more would hide it
                    page.keyboard.press(key)
                    got = page.evaluate(SPLIT)
                    if not (got["filled"] and got["words"] >= 400 and got["picture"] <= got["high"] + 4 and got["picture"] >= least * got["high"] - 1):
                        bad.append((n, key, got))
                page.keyboard.press("Escape")
                page.wait_for_function("!document.getElementById('portrait').open")
            wall.check(not bad, f"{theme} at {width}: no picture leaves a band, loses its face or takes the words' room", bad[:2])
            page.close()

    # A moving figure keeps moving: the same video, never loaded again, while its line slides.
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1050})
    watch(page)
    page.add_init_script("window.__layout = 'E';")
    page.add_init_script(TAURI_STUB % json.dumps(crowd(3)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
    painted(page, "document.querySelectorAll('#wall > .card').length > 0")
    open_card(page, 0)
    page.wait_for_function("() => { const v = document.querySelector('#portrait video.full'); return v.checkVisibility() && v.currentTime > 0.1; }")
    page.evaluate("() => { const v = window.__v = document.querySelector('#portrait video.full'); window.__again = []; for (const t of ['emptied', 'loadstart', 'pause', 'seeking']) v.addEventListener(t, () => window.__again.push(t)); window.__src = v.currentSrc; }")
    x, y = handle_at(page)
    page.mouse.move(x, y)
    page.mouse.down()
    for i in range(30):
        page.mouse.move(x + 10 * i, y)
        page.wait_for_timeout(16)
    page.mouse.up()
    got = page.evaluate("[window.__v === document.querySelector('#portrait video.full'), window.__v.currentSrc === window.__src, window.__v.paused, window.__again.filter((t) => t !== 'seeking')]")
    wall.check(got == [True, True, False, []], "a moving figure plays on while the line slides", got)
    page.close()


def portrait_dialog(wall):
    """The figure opens the full portrait: Enter, Space and a click open it;
    Escape, Close and the backdrop close it; focus goes back to the figure,
    or to the wall once its card has gone. In Compact the face opens it."""
    page = comfortable(wall, 1920, 8)
    state = """() => ({
      open: document.getElementById('portrait').open,
      focus: document.activeElement.id || document.activeElement.className,
      name: document.getElementById('portrait-name').textContent,
    })"""
    look = page.locator(OPENER).first
    who = look.get_attribute("aria-label")
    opener = look.get_attribute("class")
    for key, closer in [("Enter", "Escape"), ("Space", "close"), ("click", "backdrop")]:
        if key == "click":
            look.click()
        else:
            look.focus()
            page.keyboard.press(key)
        opened = page.evaluate(state)
        if closer == "Escape":
            page.keyboard.press("Escape")
        elif closer == "close":
            page.click("#portrait .close")
        else:
            page.mouse.click(4, 4)
        page.wait_for_function("!document.getElementById('portrait').open && !document.getElementById('portrait').contains(document.activeElement)")
        closed = page.evaluate(state)
        wall.check(
            opened["open"] and who == f"Open {opened['name']}'s session" and not closed["open"] and closed["focus"] == opener,
            f"{key} opens, {closer} closes, focus returns",
            [opened, closed],
        )
    look.click()
    page.evaluate("document.querySelector('.card').remove()")
    page.keyboard.press("Escape")
    # Focus moves in the close event, a task after .open turns false.
    page.wait_for_function("!document.getElementById('portrait').open && !document.getElementById('portrait').contains(document.activeElement)")
    gone = page.evaluate(state)
    wall.check(gone["focus"] == "wall", "a card gone while open hands focus to the wall", gone)
    page.close()
    page = wall.open(945, 1000, 8)
    page.locator(OPENER).first.click()
    compact = page.evaluate(state)
    wall.check(compact["open"], "the compact face opens it", compact)
    page.close()


# What the open portrait shows: a loop character's moving portrait (its still, the poster),
# else the still portrait; as [file, width, name].
PORTRAIT_SHOWN = """(() => { const v = document.querySelector('#portrait video.full-loop'); const i = document.querySelector('#portrait img.full');
  const moving = v && !v.hidden; return [moving ? v.getAttribute('poster') : i.getAttribute('src'), moving ? v.videoWidth : i.naturalWidth, document.getElementById('portrait-name').textContent]; })()"""


def portrait_file(theme, ch):
    """The file a cast character's open portrait shows: its loop's still when it has a loop."""
    return f"fleet/faces/{theme}/{ch['face']}-idle-full.webp" if "idle" in ch else f"fleet/faces/{theme}/{ch['face']}-full.webp"


# Each idle loop on the wall: its state, its card, and where it and the speaking waves sit.
LOOPS = """() => [...document.querySelectorAll('.card')].filter((c) => c.querySelector('video.loop')).map((c) => {
  const v = c.querySelector('video.loop');
  const [card, vid, face] = [c, v, c.querySelector('.portrait')].map((e) => e.getBoundingClientRect());
  const name = c.querySelector('.name');
  return {
    key: c.dataset.key, paused: v.paused, t: v.currentTime, ready: v.readyState, muted: v.muted, loop: v.loop,
    src: v.currentSrc.split('/').pop(), poster: v.poster.split('/').pop(), shown: v.checkVisibility(),
    autoplay: v.hasAttribute('autoplay'), preload: v.getAttribute('preload'),
    over: card.top - vid.top, past: card.left - vid.left, below: vid.bottom - card.top, vid: [vid.width, vid.height],
    head: [face.left + face.width / 2 - vid.left, face.top + face.height / 2 - vid.top],
    figure: c.querySelector('.figure').checkVisibility(), nameWhole: name.scrollWidth <= name.clientWidth,
  };
})"""


def pixel(page, x, y):
    """The page's colour at (x, y) as [r, g, b], from a 1 px screenshot."""
    return png_rgb(page.screenshot(clip={"x": x, "y": y, "width": 1, "height": 1}))[2][0][0]


def text_reads(wall, page, lane):
    """The text around a loop card reads with him there. His smoke drifts on
    behind the nameplate (AJ, 12-03), so the name, epithet and task hold their
    contrast over the brightest of what lies behind them, halo included, in
    frames across the loop: 4.5:1, or 3:1 for large text
    (WCAG 2.2, 1.4.3); a worker-sized card shows no epithet, each glyph ringed so what touches it is the plate; and
    the smoke is really there behind the name. The lane's name and count above the card,
    which step aside for him, lie over none of the loop: the decoded alpha
    under each stays near 0. The state's base is solid, and lies over his foot (#968)."""
    got = page.evaluate("""async (lane) => {
      const v = document.querySelector('video.loop'); const card = v.closest('.card'); v.pause();
      const top = card.getBoundingClientRect().top;
      const head = lane ? [...document.querySelectorAll('.lane-head')].find((h) => { const b = h.getBoundingClientRect().bottom; return b <= top + 1 && b > top - 120; }) : null;
      const boxes = head ? [...head.querySelectorAll('.lane-name, .lane-count')] : [];
      // The smoke beside the nameplate: the loop's 48 px left of the name, down the nameplate's lines.
      const [n, t] = ['header .name', 'header .task'].map((q) => card.querySelector(q).getBoundingClientRect());
      const beside = { className: 'beside', getBoundingClientRect: () => ({ left: n.left - 48, right: n.left, top: n.top, bottom: t.bottom }) };
      boxes.push(beside);
      const c = Object.assign(document.createElement('canvas'), { width: v.videoWidth, height: v.videoHeight });
      const g = c.getContext('2d', { willReadFrequently: true });
      const out = Object.fromEntries(boxes.map((b) => [b.className, 0]));
      for (const t of [0, 0.5, 0.8, 1, 1.5, 2, 2.4]) {
        await new Promise((r) => { v.addEventListener('seeked', r, { once: true }); v.currentTime = t; });
        g.clearRect(0, 0, c.width, c.height); g.drawImage(v, 0, 0);
        const vr = v.getBoundingClientRect(); const sx = c.width / vr.width; const sy = c.height / vr.height;
        for (const b of boxes) {
          const r = b.getBoundingClientRect();
          const x0 = Math.max(0, Math.floor((r.left - vr.left) * sx)), x1 = Math.min(c.width, Math.ceil((r.right - vr.left) * sx));
          const y0 = Math.max(0, Math.floor((r.top - vr.top) * sy)), y1 = Math.min(c.height, Math.ceil((r.bottom - vr.top) * sy));
          if (x1 <= x0 || y1 <= y0) continue;
          const d = g.getImageData(x0, y0, x1 - x0, y1 - y0).data;
          for (let i = 3; i < d.length; i += 4) out[b.className] = Math.max(out[b.className], d[i]);
        }
      }
      return out; }""", lane)
    plate = got.pop("beside", None)
    if lane:
        wall.check(len(got) == 2 and max(got.values()) <= 24, "nothing of him or his smoke under the lane's name and count (alpha under each, of 255)", got)
    # The smoke is not cut off at the nameplate; it rises on behind the name.
    wall.check(plate is not None and plate >= 64, "his smoke rises beside the nameplate's lines, not cut off at them (alpha, of 255)", plate)
    # The nameplate: where each box's glyphs lie (drawn magenta, with no shadow and no loop), then
    # (in its box and 3 px around it, where a box that clips its own shadow would cut the ring)
    # in each frame the brightest pixel touching their strokes: a neighbour of a pixel the glyph
    # covers whole (as a contrast checker samples solid ink), itself outside the glyph's
    # antialiased fringe.
    texts = page.evaluate("""() => { const card = document.querySelector('video.loop').closest('.card');
      return ['name', 'epithet', 'task'].filter((k) => card.querySelector('header .' + k).checkVisibility()).map((k) => { const e = card.querySelector('header .' + k); const r = e.getBoundingClientRect();
        const cs = getComputedStyle(e), size = parseFloat(cs.fontSize);
        return { k, least: size >= 24 || (size >= 18.66 && cs.fontWeight >= 700) ? 3 : 4.5, color: getComputedStyle(e.matches('.epithet') ? e.querySelector('span') : e).color.match(/[0-9.]+/g).slice(0, 3).map(Number),
                 box: [Math.floor(r.left) - 3, Math.floor(r.top) - 3, Math.ceil(r.width) + 7, Math.ceil(r.height) + 7] }; }); }""")
    probe = page.add_style_tag(content="header .laurel { visibility: hidden !important; }")
    mask = page.add_style_tag(content="header :is(.name, .epithet span, .task) { color: #f0f !important; text-shadow: none !important; } video.loop { visibility: hidden !important; }")
    glyphs = {}
    for t in texts:
        x, y, w, h = t["box"]
        _, _, rows = png_rgb(page.screenshot(clip={"x": x, "y": y, "width": w, "height": h}))
        ink = {(i, j): min(r, b) - g for j, row in enumerate(rows) for i, (r, g, b) in enumerate(row) if r - g > 24 and b - g > 24}
        solid = [p for p, v in ink.items() if v > 224]
        glyphs[t["k"]] = {(i + di, j + dj) for i, j in solid for di in (-1, 0, 1) for dj in (-1, 0, 1)} - ink.keys()
    mask.evaluate("(s) => s.remove()")
    worst = {t["k"]: 99.0 for t in texts}
    for at in (0, 0.5, 0.8, 1, 1.5, 2, 2.4):
        page.evaluate("""(t) => new Promise((r) => { const v = document.querySelector('video.loop'); v.addEventListener('seeked', r, { once: true }); v.currentTime = t; })""", at)
        page.wait_for_timeout(60)  # the seeked frame reaches the compositor
        for t in texts:
            x, y, w, h = t["box"]
            _, _, rows = png_rgb(page.screenshot(clip={"x": x, "y": y, "width": w, "height": h}))
            back = max(luminance(rows[j][i]) for i, j in glyphs[t["k"]] if 0 <= j < len(rows) and 0 <= i < len(rows[0]))
            fore = luminance(t["color"])
            hi, lo = max(back, fore), min(back, fore)
            worst[t["k"]] = min(worst[t["k"]], round((hi + 0.05) / (lo + 0.05), 2))
    probe.evaluate("(s) => s.remove()")
    wall.check(all(len(g) > 20 for g in glyphs.values()), "the pixels touching the nameplate's glyphs were found", {k: len(g) for k, g in glyphs.items()})
    wall.check({"name", "task"} <= worst.keys() and all(worst[t["k"]] >= t["least"] for t in texts),
               "over his smoke the name, epithet and task keep 4.5:1 (3:1 where large) against what touches their letters, in every frame", worst)


def waves_move_again_once_shown(wall):
    """A reply that starts while the wall rests (#388: hidden here; covered
    takes the same rule, rest.js) shows the still ring, and moving waves once
    the page shows again, as before the wall could rest."""
    import time

    waves = """(() => { const s = [...document.querySelectorAll('.waves')].find((x) => x.childElementCount);
      return s ? s.firstElementChild.getAttribute('class') : 'none'; })()"""
    page = open_app(wall, 1920, 1000)
    snap = page.snapshot
    now = time.time()
    line = {"session_id": snap["sessions"][0]["session_id"], "envelope": [0.5] * 200, "started_at": now, "ends_at": now + 8}
    page.evaluate("Object.defineProperty(document, 'hidden', { configurable: true, get: () => true }); document.dispatchEvent(new Event('visibilitychange'))")
    page.evaluate("(s) => window.__channel.onmessage(s)", {**snap, "speaking": line})
    page.wait_for_timeout(300)
    hidden = page.evaluate(waves)
    page.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_function(f"{waves} === 'wave'", timeout=3000)
    shown = page.evaluate(waves)
    wall.check([hidden, shown] == ["still", "wave"], "a reply begun while the wall rests moves again once it shows", [hidden, shown])
    page.close()


def hero_takes_the_room(wall):
    """#388 (AJ, 12-04), #968: Heph stands at least as wide as any worker's figure, in every shape the wall takes, with no scroll:
    whole, his name past his art, or in a card no wider than theirs cut by the bar as they are, his name past his head (#1186)."""
    for width, height, cards, body in ((1920, 1080, 4, None), (1920, 1000, 8, busy(8)), (1920, 1000, 2, None), (1920, 1000, 5, None), (945, 1000, 3, None), (945, 1000, 5, None)):
        page = wall.open(width, height, cards, body)
        pick(page, "auto")
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate("""() => { const c = document.querySelector('.card.has-loop'), box = (e) => e.getBoundingClientRect();
          const v = box(c.querySelector('video.loop')), n = box(c.querySelector('header .name')), base = box(c.querySelector('.actions'));
          const others = [...document.querySelectorAll('#wall > .card:not(.orchestrator) .figure')].map((f) => box(f).width);
          const like = box(c).width < 1.2 * Math.max(...[...document.querySelectorAll('#wall > .card:not(.orchestrator)')].map((k) => box(k).width)); // on the screen: each card has its own zoom
          const edge = like ? v.left + (parseFloat(getComputedStyle(c).getPropertyValue('--stand-hx')) + 0.1) * v.width : v.right - 24;
          return { density: document.getElementById('wall').dataset.density, his: Math.round(v.width), theirs: Math.round(Math.max(...others)), clear: n.left >= edge || n.bottom <= v.top + 24, whole: like || v.bottom <= base.top + 12, like,
            scroll: document.scrollingElement.scrollHeight - innerHeight }; }""")
        wall.check(got["density"] == "comfortable" and got["his"] >= got["theirs"] * 0.99 and got["clear"] and got["whole"] and got["scroll"] <= 0,
                   f"{cards} {'asking ' if body else ''}cards at {width}x{height}: the hero no smaller than a worker, clear of his name, and whole where his card is the wider", got)
        page.close()


def split_fixture(heph="working"):
    """AJ's split-screen wall (#821): Aletheia stopped on a rate limit with 14 calls
    blocked, Hephaestus `heph` (working, or done as a slim card) and Elpis done."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    by = {s["face"]: dict(s) for s in demo["sessions"]}
    aletheia, hephaestus, elpis = by["af_nova"], by["am_michael"], by["af_alloy"]
    aletheia.update(status="error", reason="rate limit", name="Phylax gh target guard PR 304",
                    error="You've hit your 5-hour limit · resets 4am (America/New_York)",
                    reply={"text": "Round 25 (/code-review medium) found two Should-fix items in the guard.", "at": demo["at"] - 200},
                    ledger={**aletheia["ledger"], "guardrail_rejects": 14})
    hephaestus.update(status=heph, reason=None, name="Heph orchestrator handoff",
                      reply={"text": "klepsydra's main branch CI went red, but it looks like a test that flakes under load.", "at": demo["at"] - 150})
    elpis.update(name="Qwen3-14B KV-cache smoke and Llama port", ledger={**elpis["ledger"], "guardrail_rejects": 2},
                 reply={"text": "The Qwen3-14B full run is still going and should finish around 4am.", "at": demo["at"] - 100})
    return json.dumps({**demo, "sessions": [aletheia, hephaestus, elpis]})


# Per comfortable card: the gap between its last text and its footer, the flex gap it should be,
# what is left below its footer past its padding, and whether its min-height (the figure) sets
# its height. For a full stand card (the cast and the hero): where its figure ends inside the
# card, and where each of its rows and its footer starts.
UNDER_FIGURES = """() => [...document.querySelectorAll('#wall > .card')].map((c) => {
  const r = c.getBoundingClientRect(), cs = getComputedStyle(c), foot = c.querySelector('.actions').getBoundingClientRect();
  // Every row of the card's flow but the footer, by where it sits, not by name: a new row is counted too.
  const rowEls = [...c.querySelectorAll(':scope > :not(header, .flare, .meta, .actions), :scope > .meta > *')]
    .filter((e) => e.getClientRects().length && ['static', 'relative'].includes(getComputedStyle(e).position) && getComputedStyle(e).display !== 'inline');
  const text = rowEls.map((e) => e.getBoundingClientRect());
  // Each step down from one row to the next is the row gap (4 px less onto .also and .crew-line).
  const steps = rowEls.slice(1).map((e, i) => Math.round(e.getBoundingClientRect().top - text[i].bottom) + (e.matches('.also, .crew-line') ? 4 : 0));
  const art = [...c.querySelectorAll('video.loop, .figure')].find((e) => getComputedStyle(e).display !== 'none')?.getBoundingClientRect()
    ?? { left: r.left, right: r.left, top: r.top, bottom: r.top, width: 0 };
  const stand = c.matches('.has-stand:not(.slim)');
  // In a card no wider than theirs the orchestrator's anvil and smoke may pass behind his words (#1186): what keeps to its column is his head.
  const like = c.matches('.orchestrator') && r.width < 1.2 * Math.max(...[...document.querySelectorAll('#wall > .card:not(.orchestrator)')].map((k) => k.getBoundingClientRect().width));
  const edge = like ? art.left + (parseFloat(cs.getPropertyValue('--stand-hx')) + 0.1) * art.width : art.right;
  const got = { name: c.querySelector('header .name').textContent.trim(), stand,
    gap: Math.round(foot.top - Math.max(...text.map((t) => t.bottom))), rows: parseFloat(cs.rowGap),
    byFigure: r.height <= parseFloat(cs.minHeight) + 1, under: Math.round(foot.top - art.bottom),
    tail: Math.round(r.bottom - foot.bottom - parseFloat(cs.paddingBottom) - parseFloat(cs.borderBottomWidth)),
    band: Math.round(c.querySelector('header').getBoundingClientRect().left - r.left - c.clientLeft), steps };
  // The play button stays in its reply's row, never hanging into the row below.
  const play = c.querySelector('.said .play'), line = c.querySelector('.reply-line');
  got.playOver = play.getClientRects().length ? Math.round(play.getBoundingClientRect().bottom - line.getBoundingClientRect().bottom) : 0;
  if (!stand) return got;
  // The text's one column, past the figure from the card's top to its base (#877, undoing #821's wrap), which spans the card (#968).
  return { ...got, artRight: Math.round(edge - r.left), from: text.map((t) => Math.round(t.left - r.left)), base: Math.round(Math.max(foot.left - r.left, r.right - foot.right)) };
})"""


def figure_stands_on_its_card(wall):
    """#821 (AJ, 12-10) and #877 (12-16): no card on the comfortable wall is
    stretched to a taller row-mate. In AJ's split screen (944 and 960 px) and at
    1280 and 1920, every card is as tall as its own content (a slim done card
    beside a stand stays slim), unless its figure sets its height and fills it.
    A full stand card's text keeps one column past its figure, from the band to
    the card's base: every row starts at one left edge, the figure's right or
    past it (the #821 wrap under the figure's feet is gone), and the base, the
    card's state (#968), spans the card.
    On every card the band spans the card and each row sits a row's gap under
    the last. Eight cards all asking (the tallest), the 16-card demo (its short
    texts) and Full text opened on long replies hold the same."""
    # Windows too low for the cards to fill (#968): there they are as tall as their content, and the wall scrolls.
    runs = [(w, 400, 3, split_fixture(), False) for w in (944, 960, 1280)] + [(1920, 280, 3, split_fixture(), False)]
    runs += [(1920, 280, 3, split_fixture("done"), False), (1920, 500, 8, busy(8), False)]
    runs += [(w, 1000, 16, None, False) for w in (960, 1920)]
    runs += [(960, 400, 3, split_fixture(), True), (1920, 280, 4, None, True)]
    columns = 0
    for width, height, cards, body, full in runs:
        if full:  # every stand with a long reply, its Full text opened as a user does
            demo = json.loads(body or (ROOT / "scripts/fixtures/fleet-demo.json").read_text())
            for s in demo["sessions"]:
                s["reply"] = {"text": "A reply long enough to run well past the figure. " * 12, "at": demo["at"] - 60}
            body = json.dumps(demo)
        page = wall.open(width, height, cards, body)
        pick(page, "comfortable")
        if full:
            page.evaluate("() => { for (const c of document.querySelectorAll('#wall > .card.has-stand:not(.slim)')) c.querySelector('.unfold').click(); }")
        page.wait_for_timeout(SETTLE_MS)
        for got in page.evaluate(UNDER_FIGURES):
            rows = got["band"] == 0 and all(abs(x - got["rows"]) <= 1 for x in got["steps"]) and got["playOver"] <= 0
            ok = rows and got["tail"] <= 1 and (0 <= got["gap"] <= got["rows"] + 1 or (got["byFigure"] and got["under"] <= 4))
            if got["stand"]:
                columns += 1
                ok = ok and max(got["from"]) - min(got["from"]) <= 1 and min(got["from"]) >= got["artRight"] - 1 and got["base"] <= 3  # the orchestrator's frame is 3 px
            wall.check(ok, f"{got['name']} at {width}x{height} ({cards} cards{', Full text' if full else ''}): as tall as its content{', one text column past the figure' if got['stand'] else ''}", got)
        page.close()
    wall.check(columns >= 30, "the column checks ran on every run's stand cards", columns)


# The shared canvas every worker is drawn on (#824): 9:16, the head at 48% across and 18% down, painted to its foot.
CANVAS = [0.5625, 0.48, 0.18]


def flat_png(width, height, rgba):
    """A `width` x `height` PNG of one colour, for a stand-in picture."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = (b"\0" + bytes(rgba) * width) * height
    head = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def on_canvas(wall, body):
    """The wall at 1920 with sixteen cards, every still figure a stand-in painted over the whole shared canvas."""
    theme = json.loads((ROOT / "src/fleet/themes/kourai.json").read_text())
    for c in theme["characters"].values():
        if "idle" not in c:
            c["stand"] = CANVAS
    art, theme = flat_png(220, 391, (176, 128, 64, 255)), json.dumps(theme)
    plain = wall.browser.new_page

    def new_page(*args, **kwargs):
        page = plain(*args, **kwargs)
        page.route("**/*-stand*.webp", lambda r: r.fulfill(status=200, content_type="image/png", body=art))
        page.route("**/themes/kourai.json", lambda r: r.fulfill(status=200, content_type="application/json", body=theme))
        return page

    wall.browser.new_page = new_page
    try:
        page = wall.open(1920, 1000, 16, body)
    finally:
        wall.browser.new_page = plain
    pick(page, "comfortable")
    return page


WORKERS = """() => [...document.querySelectorAll('#wall > .card.has-stand:not(.slim, .orchestrator)')].map((c) => {
  const r = c.getBoundingClientRect(), f = c.querySelector('.figure').getBoundingClientRect(), look = c.querySelector('.look').getBoundingClientRect();
  const base = c.querySelector('.actions').getBoundingClientRect(); // the state's base, which cuts the figure (#968)
  return { name: c.querySelector('.name').textContent, w: +f.width.toFixed(2), rise: +(r.top - f.top).toFixed(1), tall: Math.round(r.height), past: Math.round(f.bottom - base.top),
    foot: +(base.top - look.bottom).toFixed(1), base: base.height, clipped: getComputedStyle(c.querySelector('.look')).clipPath !== 'none',
    faded: getComputedStyle(c.querySelector('.figure')).maskImage !== 'none' };
})"""


PLAY_ON_LINE = """() => [...document.querySelectorAll('#wall > .card.has-stand:is(.asking, .tone-error):not(.slim, .orchestrator)')].map((c) => {
  const play = c.querySelector('.play'), line = c.querySelector(c.classList.contains('asking') ? '.ask' : '.error');
  if (!c.dataset.tight || play.hidden) return null;
  play.scrollIntoView({ block: 'center' }); // clear of the narrow wall's own tabs, fixed at its foot
  const p = play.getBoundingClientRect(), l = line.getBoundingClientRect(), hit = document.elementFromPoint(p.x + p.width / 2, p.y + p.height / 2);
  const words = [...line.querySelectorAll('.ask-lead, .ask-keep')].map((e) => e.getBoundingClientRect()).filter((r) => r.width);
  const on = p.top >= l.top - 4 && p.bottom <= l.bottom + 4 && p.right <= l.right + 1 && words.every((r) => r.right <= p.left + 1 || r.bottom <= p.top + 1);
  return on && (play.contains(hit) || p.bottom > innerHeight) ? null : { name: c.querySelector('.name').textContent, play: [p.left, p.top, p.right, p.bottom], line: [l.left, l.top, l.right, l.bottom], hit: hit?.className };
}).filter(Boolean)"""


# The rows of each worker's card that run into the row above them. An ask's own Play sits on its line.
ROWS_APART = """() => [...document.querySelectorAll('#wall > .card.has-stand:not(.slim, .orchestrator)')].flatMap((c) => {
  const boxes = ['header', '.where', '.ask', '.said .reply', '.said .error', '.wrapup', '.actions'].map((q) => c.querySelector(q))
    .filter((e) => e && e.checkVisibility() && e.offsetWidth > 1).map((e) => [e.className || e.tagName, e.getBoundingClientRect()]);
  const apart = boxes.slice(1).filter(([, r], i) => r.top < boxes[i][1].bottom - 0.5).map(([q]) => `${c.querySelector('.name').textContent}: ${q}`);
  const lead = c.querySelector('.ask-lead'); // an ask keeps some of its words, however tight the card
  return lead?.checkVisibility() && lead.textContent && lead.getBoundingClientRect().width < 24 ? [...apart, `${c.querySelector('.name').textContent}: no words of the ask`] : apart;
})"""


def workers_at_one_scale(wall):
    """#824 (AJ, 12-23): every worker's figure is one size, whatever its card's
    width, height or words, and reaches the card's foot, which cuts it. With
    pictures on the shared canvas no figure stops short in any window from 420
    to 2560 px: as the demo is, all asking, all in error, with a wrap-up's line
    on each, or a note. The figure's size follows the window's edge with no
    step while it is dragged. A card taller than its figure (Full text open)
    fades the figure's foot rather than show a straight cut."""
    widths = (405, 420, 450, 500, 700, 855, 912, 930, 960, 1280, 1348, 1800, 1920, 2560)  # 405: the narrowest window less a scrollbar
    wrapup = "Not ready: the sweep is still running and two pull requests wait for a review that has not started yet"
    silent = json.loads(busy(16))
    for s in silent["sessions"]:
        s.pop("reply_at", None)  # no spoken reply kept: no Play button
    silent = json.dumps(silent)
    states = (
        ("demo", None, None),
        ("asking", busy(16), None),
        ("error", busy(16, "error"), None),
        ("asking, wrapping up", busy(16), "wrapup"),
        ("error, wrapping up", busy(16, "error"), "wrapup"),
        ("asking, with a note", busy(16), "note"),
        ("error, with a note", busy(16, "error"), "note"),
        ("demo, wrapping up, with a note", None, "wrapup note"),
        ("asking, wrapping up, with a note", busy(16), "wrapup note"),
        ("error, wrapping up, with a note", busy(16, "error"), "wrapup note"),
        ("asking with no clip", silent, None),
        ("asking with no clip, wrapping up", silent, "wrapup"),
        ("asking in layout D, with a note", busy(16), "D wrapup note"),
    )
    for name, body, extra in states:
        page = on_canvas(wall, body)
        page.evaluate("""([extra, wrapup]) => {
          if (extra?.includes('D')) for (const b of document.querySelectorAll('#wall > .card .to-needs')) b.hidden = false; for (const c of document.querySelectorAll('#wall > .card')) {
          if (extra?.includes('wrapup')) Object.assign(c.querySelector('.wrapup'), { hidden: false, textContent: wrapup });
          if (extra?.includes('note')) c.querySelector('.note').textContent = 'That terminal is on another desktop.';
        } }""", [extra, wrapup])
        for width in widths:
            page.set_viewport_size({"width": width, "height": 1000})
            laid(page)
            got = page.evaluate(WORKERS)
            sizes, rises = {g["w"] for g in got}, {g["rise"] for g in got}
            ok = len(got) >= 9 and len(sizes) == 1 and max(rises) - min(rises) <= 1.1  # a needs-you border is a pixel wider
            ok = ok and all(g["past"] >= 0 and g["clipped"] and -g["base"] <= g["foot"] <= 1 and (g["past"] <= 3 or not g["faded"]) for g in got)
            # What the foot cuts off adds no height: the page is as tall with every figure as without.
            past = page.evaluate("""() => { const tall = () => document.documentElement.scrollHeight; const looks = [...document.querySelectorAll('#wall .look, #wall .aura')];
              const full = tall(); for (const el of looks) el.style.display = 'none';
              const bare = tall(); for (const el of looks) el.style.display = ''; return full - bare; }""")
            ok = ok and past <= 1
            wall.check(ok, f"{name} at {width}: {len(got)} workers at one size ({sorted(sizes)}), each cut by its card's foot",
                       min(got, key=lambda g: g["past"], default=None))
            if name != "demo" and width in (420, 930, 1920):
                lost = page.evaluate(PLAY_ON_LINE) + page.evaluate(ROWS_APART)
                wall.check(not lost, f"{name} at {width}: no row runs into another, and a reply that gave way left Play on its card's own line", lost[:3])
        page.close()
    page = on_canvas(wall, None)
    page.set_viewport_size({"width": 420, "height": 1000})
    laid(page)
    bad, last, card = [], None, None
    CARD = "() => { const c = document.querySelector('#wall > .card:not(.orchestrator)'), r = c.getBoundingClientRect(); return { left: r.left, width: r.width, cols: getComputedStyle(c.parentElement).gridTemplateColumns.split(' ').length }; }"
    for width in range(405, 1000, 4):  # the window's edge dragged, one frame a step, no settle
        page.set_viewport_size({"width": width, "height": 1000})
        got = page.evaluate(WORKERS)
        sizes, short = {g["w"] for g in got}, min(g["past"] for g in got)
        size = max(sizes)
        if len(sizes) != 1 or short < 0 or (last is not None and not -0.01 <= size - last <= 2.2):
            bad.append([width, sorted(sizes), last, short])
        now = page.evaluate(CARD)
        if card and card["cols"] == now["cols"] and (abs(now["left"] - card["left"]) > 2.1 or not -0.1 <= now["width"] - card["width"] <= 4.1):
            bad.append([width, card, now])
        last, card = size, now
    wall.check(not bad, "the figures follow a dragged window edge with no step back and no jump, each reaching its card's foot", bad[:5])
    page.set_viewport_size({"width": 1920, "height": 1000})
    laid(page)
    for _ in range(5):  # the demo's next beat puts the short reply back: then once more
        page.evaluate("""() => { for (const c of document.querySelectorAll('#wall > .card.has-stand:not(.slim, .orchestrator)')) {
          c.querySelector('.reply').textContent = 'A reply long enough to run well past the figure. '.repeat(12); if (!c.classList.contains('open-text')) c.querySelector('.unfold').click(); } }""")
        laid(page)
        got = page.evaluate(WORKERS)
        tall = [g for g in got if g["past"] < 0]
        if tall:
            break
    wall.check(bool(tall) and all(g["faded"] for g in tall), "a card taller than its figure fades the figure's foot", got[:3])
    # An arriving figure leaps past its card's top: at the leap's height the clip still holds all of it.
    cut = page.evaluate("""() => [...document.querySelectorAll('#wall > .card.has-stand:not(.slim, .orchestrator, .has-loop)')].map((c) => {
      c.classList.add('arriving');
      for (const a of c.getAnimations({ subtree: true })) { a.pause(); a.currentTime = 396; }
      const clip = getComputedStyle(c.querySelector('.look')).clipPath, px = clip.match(/-?[\\d.]+px/g).map(parseFloat);
      const [top, side] = clip.startsWith('shape') ? [px[1], px[0]] : px; // shape(from x y, ...) or inset(top side bottom)
      const look = c.querySelector('.look').getBoundingClientRect(), art = c.querySelector('.figure').getBoundingClientRect();
      c.classList.remove('arriving');
      return { name: c.querySelector('.name').textContent, over: Math.round(look.top - art.top), left: Math.round(look.left - art.left), top, side };
    }).filter((g) => g.over < 1 || g.over > -g.top || g.left > -g.side)""")
    wall.check(not cut, "an arriving figure is whole at the top of its leap", cut[:3])
    page.close()


def tight_cards_give_and_take(wall):
    """#824: a card too tall for its figure gives up rows as its words change,
    with no resize, and has them back after. A phone or tablet's page, whose
    cards are not cut to a figure, keeps every row."""
    # The picked cards (#968) fit their figures at every width but with the longest notes on the narrowest wall, so
    # the figures are made this small, where a card gives up its first row and still shows its repo.
    small = ".wall > .card:not(.orchestrator) { --stand-w: 144px !important; }"
    # A note speaks and falls silent with no paint of its card.
    page = on_canvas(wall, busy(16))
    page.add_style_tag(content=small)
    page.set_viewport_size({"width": 930, "height": 1000})
    laid(page)
    TIGHT = "() => [...document.querySelectorAll('#wall > .card')].map((c) => c.dataset.tight ?? '')"
    # One card's note, beside a taller row-mate, so the wall's own size never changes.
    page.evaluate("() => { document.querySelectorAll('#wall > .card')[1].style.minHeight = '560px'; }")
    laid(page)
    say = "(text) => { document.querySelectorAll('#wall > .card')[2].querySelector('.note').textContent = text; }"
    before = page.evaluate(TIGHT)
    page.evaluate(say, "That terminal is on another desktop. Bring it here, or open the session in a new one.")
    laid(page)
    spoke, short = page.evaluate(TIGHT), [g for g in page.evaluate(WORKERS)[1:2] if g["past"] < 0]
    page.evaluate(say, "")
    laid(page)
    wall.check(spoke != before and not short, "a card makes room for a note as it appears", [before, spoke, short[:2]])
    wall.check(page.evaluate(TIGHT) == before, "and has its rows back when the note goes", [before, page.evaluate(TIGHT)])
    # So does the Undo window, which no paint announces either.
    page.evaluate("""() => { const e = document.querySelectorAll('#wall > .card')[2].querySelector('.ending');
      e.querySelector('.ending-text').textContent = 'Ending the session in 5 s'; e.hidden = false; }""")
    laid(page)
    ending, short = page.evaluate(TIGHT), [g for g in page.evaluate(WORKERS)[1:2] if g["past"] < 0]
    wall.check(ending != before and not short, "a card makes room for the Undo window", [before, ending, short[:2]])
    page.evaluate("() => { document.querySelectorAll('#wall > .card')[2].querySelector('.ending').hidden = true; }")
    laid(page)
    wall.check(page.evaluate(TIGHT) == before, "and has its rows back when it shuts", [before, page.evaluate(TIGHT)])
    # The repo's name, pressed by keyboard, is answered by a long note: it keeps the focus and its place.
    held = page.evaluate("""async () => {
      const cards = [...document.querySelectorAll('#wall > .card.has-stand:not(.orchestrator, .slim)')].slice(0, 6), lost = [];
      let pressed = 0;
      for (const c of cards) {
        const name = c.querySelector('.where .repo');
        if (!name.checkVisibility()) continue; // a card already as tight as that shows none to press
        pressed++;
        name.tabIndex = 0;
        name.focus();
        c.querySelector('.note').textContent = 'The folder /home/aj/ajsoftworks/klepsydra is not there any more. Open it from the terminal, or end the session.';
        await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r))));
        if (document.activeElement !== name || !name.checkVisibility()) lost.push(c.dataset.key);
        c.querySelector('.note').textContent = '';
      }
      return [pressed, lost];
    }""")
    wall.check(held[0] >= 3 and not held[1], "a pressed repo name keeps the focus while its answer shows", held)
    # The mouse goes from that name to Open terminal: the button is still under the pointer as it is let go.
    lost, tried = [], 0
    page.evaluate("""() => { window.__opened = []; addEventListener('click', (e) => { const j = e.target.closest?.('.jump');
      if (j) { window.__opened.push(j.closest('.card').dataset.key); e.preventDefault(); e.stopImmediatePropagation(); } }, true); }""")
    for key in page.evaluate("[...document.querySelectorAll('#wall > .card.has-stand:not(.orchestrator, .slim)')].slice(0, 6).map((c) => c.dataset.key)"):
        card = page.locator(f"#wall > .card[data-key='{key}']")
        if not card.locator(".where .repo").is_visible():
            continue
        tried += 1
        card.scroll_into_view_if_needed()
        card.locator(".where .repo").evaluate("(n) => { n.tabIndex = 0; n.focus({ preventScroll: true }); }")
        card.locator(".note").evaluate("(n) => { n.textContent = 'The folder /home/aj/ajsoftworks/klepsydra is not there any more. Open it from the terminal, or end the session.'; }")
        laid(page)
        card.locator(".jump").scroll_into_view_if_needed()
        box = card.locator(".jump").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.evaluate("dispatchEvent(new Event('resize'))")  # a refit inside the press moves nothing
        page.wait_for_timeout(250)
        page.mouse.up()
        if key not in page.evaluate("window.__opened"):
            lost.append(key)
        page.evaluate("() => { document.activeElement.blur(); dispatchEvent(new Event('resize')); }")
        page.wait_for_timeout(250)
        laid(page)
        if page.evaluate("document.querySelector('[data-keeps-where]') !== null"):
            lost.append(f"{key} keeps its row for good")
        card.locator(".note").evaluate("(n) => { n.textContent = ''; }")
        laid(page)
    wall.check(tried >= 3 and not lost, "a click on Open terminal lands after a pressed repo name's answer", [tried, lost])
    page.close()
    # A long note, on every card at once: no figure ends above its card's foot.
    for width, kind in [(w, k) for w in (420, 454, 930, 1348, 1784, 1920) for k in ("asking", "error")]:
        page = on_canvas(wall, busy(16, kind))
        page.set_viewport_size({"width": width, "height": 1000})
        laid(page)
        page.evaluate("""() => { for (const n of document.querySelectorAll('#wall > .card .note'))
          n.textContent = 'WSL did not answer within 15 seconds. The window may still come forward; if it does not, try again.'; }""")
        laid(page)
        short = [g for g in page.evaluate(WORKERS) if g["past"] < 0]
        wall.check(not short, f"{width}, {kind}: a long note leaves no figure short", short[:3])
        page.close()
    # Compact chosen on a wall with tight cards on it: compact cards wear no step. A figure this small has every full card over it.
    page = on_canvas(wall, busy(16))
    page.add_style_tag(content=small.replace("144px", "104px"))
    page.set_viewport_size({"width": 930, "height": 1000})
    laid(page)
    tall = page.evaluate(TIGHT)
    # With nothing changed, a look measures no tight card again, on the wall or on its unseen copy.
    page.evaluate("""() => { window.__fits = []; new MutationObserver((m) => window.__fits.push(...m.map((x) => x.target.dataset.key)))
      .observe(document.body, { subtree: true, attributes: true, attributeFilter: ['data-tight'] });
      window.__copies = 0; new MutationObserver(() => { window.__copies++; }).observe(document.body, { childList: true });
      dispatchEvent(new Event('resize')); }""")
    page.wait_for_function("window.__copies > 0")
    laid(page)
    again = page.evaluate("[window.__copies, window.__fits]")
    wall.check(any(tall) and not again[1], "an unchanged wall fits no card again", [again[0], again[1][:4]])
    pick(page, "compact")
    painted(page, "document.getElementById('wall').dataset.density === 'compact'")
    laid(page)
    wall.check(any(tall) and not any(page.evaluate(TIGHT)), "a card that turns compact has every row back", [tall, page.evaluate(TIGHT)])
    page.close()
    page = wall.browser.new_page(viewport={"width": 1280, "height": 900}, has_touch=True)
    watch(page)
    as_served(page)
    page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=busy(16)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.evaluate("document.getElementById('wall').dataset.density = 'comfortable'")
    page.set_viewport_size({"width": 940, "height": 900})
    laid(page)
    wall.check(not any(page.evaluate(TIGHT)), "a served page's cards give up no row", page.evaluate(TIGHT))
    page.close()


def twins(width, chip=163, partial=False, why=False):
    """Two working row-mates alike but for the guardrail chip (and, with `partial`, the partial mark;
    with `why`, neither card has a name or pane yet, so Open terminal says why it is off), both Kallos."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    base = {**next(s for s in demo["sessions"] if s["session_id"] == "demo-2-af_bella"), "status": "working", "reason": None, "error": None}
    one = {**base, "session_id": "demo-2-af_bella", "ledger": {**base["ledger"], "guardrail_rejects": chip}, "ledger_partial": partial}
    two = {**base, "session_id": "demo-3-af_bella", "ledger": {**base["ledger"], "guardrail_rejects": 0}, "ledger_partial": False}
    if why:
        for s in (one, two):
            s.update(name=None, tmux=None)
    return json.dumps({**demo, "sessions": [one, two], "speaking": None})


CHIP_ROW = """() => [...document.querySelectorAll('#wall > .card')].map((c) => {
  const box = (sel) => { const e = c.querySelector(sel); return e && e.checkVisibility() ? e.getBoundingClientRect() : null; };
  const r = c.getBoundingClientRect(), foot = box('.actions'), jump = box('.jump'), chip = box('.chip'), partial = box('.partial');
  const inFoot = (b) => !b || (b.top >= foot.top - 0.5 && b.bottom <= foot.bottom + 0.5 && b.left >= foot.left - 0.5 && b.right <= foot.right + 0.5);
  const word = c.querySelector('.chip .c-short');
  return { key: c.dataset.key, top: Math.round(r.top), height: +r.height.toFixed(1), chip: Boolean(chip), partial: Boolean(partial),
    cut: chip ? word.scrollWidth > word.clientWidth : null,
    beside: chip ? chip.right <= jump.left && chip.bottom > jump.top && chip.top < jump.bottom : null,
    overlap: [chip, partial].some((b) => b && b.right > jump.left && b.bottom > jump.top && b.top < jump.bottom),
    inFoot: [chip, partial, jump].every(inFoot), jumpTall: Math.round(jump.height / c.querySelector('.jump').currentCSSZoom), jumpRight: Math.round(foot.right - jump.right),
    label: c.querySelector('.jump').getAttribute('aria-label'),
    markClear: c.querySelector('.jump').dataset.kind === 'accent' ? (() => { const s = getComputedStyle(c.querySelector('.jump')); const pad = parseFloat(s.paddingLeft) + parseFloat(s.paddingRight);
      const plain = 2 * parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--space-3')); // an unmarked button's padding
      return pad === plain ? parseFloat(s.paddingLeft) - (parseFloat(s.getPropertyValue('--mark-w')) || 0) : -1; })() : null,
    note: box('.note') && c.querySelector('.note').textContent ? Math.round(box('.note').width) : null, why: box('.why') ? { cut: c.querySelector('.why').scrollWidth > c.querySelector('.why').clientWidth, clear: box('.why').right <= jump.left + 0.5, tall: Math.round(box('.why').height / c.querySelector('.why').currentCSSZoom) } : null };
})"""


def chip_costs_no_row(wall):
    """#877 (AJ, 12-16): the "N blocked" chip rides the footer, left of Open
    terminal on its line, so a card with it ends level with a row-mate alike
    but for it, at AJ's split widths and maximised. A long count ("163
    blocked") shows whole and never pushes Open terminal to a second line or
    out of the card; with the partial mark too the marks stack on the
    footer's left, Open terminal still one line at the footer's right, nothing
    overlapping it. A five-digit count may cut its word, never cover the button."""
    for width in (944, 960, 1920):
        for partial in (False, True):
            page = wall.open(width, 1000, 2, twins(width, partial=partial))
            pick(page, "comfortable")
            page.wait_for_timeout(SETTLE_MS)
            got = page.evaluate(CHIP_ROW)
            a, b = (next(g for g in got if g["key"] == k) for k in ("demo-2-af_bella", "demo-3-af_bella"))
            ok = (a["chip"] and not b["chip"] and a["partial"] == partial and a["top"] == b["top"] and a["beside"] and not a["cut"]
                  and not a["overlap"] and a["inFoot"] and a["jumpTall"] <= 30 and a["jumpRight"] == b["jumpRight"] and a["markClear"] >= 4)
            if not partial:
                ok = ok and abs(a["height"] - b["height"]) <= 0.5
            wall.check(ok, f"the chip costs no row at {width}{' (with the partial mark)' if partial else ''}", got)
            page.close()
    # A count past three digits may cut the chip's word, never cover Open terminal or leave the footer.
    page = wall.open(944, 1000, 2, twins(944, chip=12345, partial=True))
    pick(page, "comfortable")
    page.wait_for_timeout(SETTLE_MS)
    a = next(g for g in page.evaluate(CHIP_ROW) if g["key"] == "demo-2-af_bella")
    wall.check(a["chip"] and not a["overlap"] and a["inFoot"] and a["jumpTall"] <= 30, "a five-digit chip at 944 stays clear of Open terminal", a)
    page.close()
    # An action's answer (a note, for a few seconds) takes the footer's left from the marks while it
    # speaks, with the room it has on main beside Open terminal; the marks come back after.
    page = wall.open(944, 1000, 2, twins(944, partial=True))
    pick(page, "comfortable")
    page.wait_for_timeout(SETTLE_MS)
    note = "document.querySelector('#wall > .card[data-key=\"demo-2-af_bella\"] .note').textContent = "
    page.evaluate(note + "'Interrupt sent: the session stops after its current tool call.'")
    page.wait_for_timeout(SETTLE_MS)
    a = next(g for g in page.evaluate(CHIP_ROW) if g["key"] == "demo-2-af_bella")
    page.evaluate(note + "''")
    page.wait_for_timeout(SETTLE_MS)
    back = next(g for g in page.evaluate(CHIP_ROW) if g["key"] == "demo-2-af_bella")
    ok = not a["chip"] and not a["partial"] and (a["note"] or 0) >= 80 and a["jumpTall"] <= 30 and a["inFoot"] and back["chip"] and back["partial"] and not back["cut"]
    wall.check(ok, "at 944 a note takes the footer's left while it speaks, wide enough to read; the marks come back after", [a, back])
    page.close()
    # Open terminal off, with its reason. Beside the marks the reason gives up its slot (the button's
    # name keeps it): the chip keeps its word, Open terminal its line. Alone it keeps one line, clear
    # of the button.
    for width in (944, 1920):
        page = wall.open(width, 1000, 2, twins(width, partial=True, why=True))
        pick(page, "comfortable")
        page.wait_for_timeout(SETTLE_MS)
        a, b = (next(g for g in page.evaluate(CHIP_ROW) if g["key"] == k) for k in ("demo-2-af_bella", "demo-3-af_bella"))
        ok = a["chip"] and a["partial"] and not a["cut"] and not a["overlap"] and a["inFoot"] and a["jumpTall"] <= 30 and a["why"] is None
        ok = ok and "unavailable: no session name yet" in a["label"]
        ok = ok and b["why"] is not None and b["why"]["clear"] and b["why"]["tall"] <= 18 and b["jumpTall"] <= 30
        wall.check(ok, f"Open terminal off at {width}: beside the marks its reason gives way to its name, alone it keeps one line", [a, b])
        page.close()


def slim_row(width):
    """Five standing working cards, then four slim done ones: at 1920 (four columns) and 960 (two)
    a row of stands, a row with both, and a row of slim cards under one with a stand."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    cast = [s for s in demo["sessions"] if s["face"] and s["face"] != "am_michael"][:9]
    for i, s in enumerate(cast):
        s.update(status="working" if i < 5 else "done", reason=None)
    return json.dumps({**demo, "sessions": cast, "speaking": None})


ROW_GAPS = """() => {
  const cards = [...document.querySelectorAll('#wall > .card')].map((c) => {
    const r = c.getBoundingClientRect();
    const art = [...c.querySelectorAll('video.loop, .figure')].find((e) => e.checkVisibility())?.getBoundingClientRect();
    // A card's row is its grid track (its top less its margin): a row whose cards were lifted
    // unlike each other still reads as one row, and fails "level".
    const track = c.offsetTop - parseFloat(getComputedStyle(c).marginTop);
    return { name: c.querySelector('.name').textContent, slim: c.matches('.slim'), track, top: r.top, bottom: r.bottom, left: r.left, right: r.right, artTop: art ? art.top : r.top };
  });
  const rows = [];
  for (const c of cards) (rows.find((row) => Math.abs(row[0].track - c.track) <= 1) ?? rows[rows.push([]) - 1]).push(c);
  rows.sort((x, y) => x[0].track - y[0].track);
  const wall = document.getElementById('wall'), gap = parseFloat(getComputedStyle(wall).rowGap);
  // Each lane's name by its visible text (a box stretched in its grid row would hold it apart from its row).
  const heads = [...wall.querySelectorAll(':scope > .lane-head')].map((h) => {
    const r = h.getBoundingClientRect(), text = h.querySelector('.lane-name').getBoundingClientRect(), first = h.nextElementSibling;
    const art = [...first.querySelectorAll('video.loop, .figure')].find((e) => e.checkVisibility())?.getBoundingClientRect();
    const ft = first.getBoundingClientRect().top;
    return { top: text.top, bottom: text.bottom, box: r.height, lane: h.dataset.lane, firstTop: ft, firstRise: art ? Math.max(0, ft - art.top) : 0, stand: first.matches('.has-stand:not(.slim)') };
  });
  const rise = (row) => Math.round(Math.max(...row.map((c) => c.top - c.artTop)));
  // The least clear any of a row's figures keeps from a card above it.
  const clearOf = (row, above) => Math.round(Math.min(99, ...row.flatMap((c) => above.filter((u) => u.left < c.right && c.left < u.right).map((u) => c.artTop - u.bottom))));
  const css = getComputedStyle(wall);
  return { gap, space6: parseFloat(css.getPropertyValue('--space-6')), space5: parseFloat(css.getPropertyValue('--space-5')),
    rows: rows.slice(1).map((row, i) => {
      const above = rows[i], aboveEnd = Math.max(...above.map((c) => c.bottom));
      // A lane's name between this row and the one above: the lanes below judge that space.
      const lane = heads.some((h) => h.top >= aboveEnd - 0.5 && h.bottom <= row[0].top + 0.5);
      return { names: row.map((c) => c.name), slim: row.every((c) => c.slim), mixed: row.some((c) => c.slim) && !row.every((c) => c.slim), lane,
        level: row.every((c) => Math.abs(c.top - row[0].top) < 0.5), space: Math.round(row[0].top - aboveEnd), clear: clearOf(row, above), rise: rise(row) };
    }),
    // Each lane's name: how far above its first row, that row's rise, its figures' clear of every card above the
    // name, and the space between those cards and the name (null for the wall's first name).
    lanes: heads.map((h) => {
      const row = rows.find((r) => Math.abs(r[0].top - h.firstTop) < 0.5), before = cards.filter((c) => c.bottom <= h.top + 0.5);
      return { lane: h.lane, stand: h.stand, dist: Math.round(h.firstTop - h.bottom), line: +(h.bottom - h.top).toFixed(1), box: +h.box.toFixed(1), firstRise: Math.round(h.firstRise), rise: rise(row),
        slim: row.every((c) => c.slim), clear: clearOf(row, before), above: before.length ? Math.round(h.top - Math.max(...before.map((c) => c.bottom))) : null };
    }) };
}"""


def lanes_fixture():
    """Nine cast cards in four lanes (layout D): standing working cards, then slim done ones, then a
    standing figure first in Needs you and in Errors, each lane after another. (A lane opened by a
    card with no standing figure beside a standing row-mate: fleet-rowlift.test.js.)"""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    cast = [s for s in demo["sessions"] if s["face"] and s["face"] != "am_michael"][:9]
    states = ["working", "working", "working", "done", "done", "needs_you", "needs_you", "error", "done"]
    for s, state in zip(cast, states):
        s.update(status=state, reason="approve Bash" if state == "needs_you" else None)
    return json.dumps({**demo, "sessions": cast, "speaking": None})

def working_wall(wall, n, width, height, density="auto", theme="kourai", scheme="dark", face="am_michael", scale=1):
    """The orchestrator with a question and `n` - 1 workers at work, in a room that may fill the window ("auto") or scroll."""
    page = open_app(wall, width, height, motion="reduce", theme=theme, scheme=scheme, scale=scale, keep=lambda s: False,
                    init=f"window.__answers = {{ ...window.__answers, get_wall_density: '{density}' }};")
    him, *rest = page.snapshot_all
    him["face"] = face
    page.crew = [him] + [{**s, "session_id": f"w{k}", "status": "working", "reason": None} for k, s in enumerate(rest[:n - 1] if len(rest) >= n - 1 else rest)]
    send(page, {"sessions": page.crew, "speaking": None})
    page.wait_for_function("(n) => document.querySelectorAll('#wall > .card').length === n", arg=len(page.crew))
    page.evaluate("document.getElementById('needs').open && document.getElementById('needs-pill').click()")  # his question opened it over the cards
    page.wait_for_function("!document.getElementById('needs').open")
    page.mouse.move(1, 1)
    # Their arrivals over: the banner lies over the words while it shows.
    page.evaluate("() => { for (const a of document.getAnimations()) if (a.effect?.getComputedTiming().iterations !== Infinity) a.finish(); }")
    page.wait_for_function("![...document.querySelectorAll('#wall .herald')].some((h) => h.checkVisibility())")
    laid(page)
    return page


# Each figure's height as it shows over the bar, and its whole picture's; what of his words lies on his head; the wide card, of more columns than theirs.
# None where the wall shows small cards, which have no such figures.
FIGURES = """() => { if (document.getElementById('wall').dataset.density === 'compact') return null; const r = (e) => e.getBoundingClientRect(); const shown = (e) => e?.checkVisibility();
  const cards = [...document.querySelectorAll('#wall > .card')].map((c) => {
    const art = [...c.querySelectorAll('video.loop, .figure, .portrait')].find((e) => shown(e) && r(e).height > 20), a = r(art), bar = r(c.querySelector('.actions'));
    return { c, a, lead: c.matches('.orchestrator'), left: r(c).left, wide: r(c).width, high: r(c).height, shows: Math.min(bar.top, a.bottom) - a.top, whole: a.height }; });
  const him = cards.find((x) => x.lead), css = getComputedStyle(him.c), of = (p) => parseFloat(css.getPropertyValue(p)) || 0.5;
  const x = him.a.left + of('--stand-hx') * him.a.width, y = him.a.top + of('--stand-hy') * him.a.height, half = 0.07 * him.a.height;
  const words = [...him.c.querySelectorAll('.name, .crest, .task, .where > *, .ask .text, .reply')].filter((e) => shown(e) && e.textContent.trim());
  return { him: { shows: him.shows, whole: him.whole }, them: cards.filter((x) => !x.lead).map(({ shows, whole, high }) => ({ shows, whole, high })), stands: him.c.matches('.has-stand'),
    wide: him.wide > 1.4 * Math.min(...cards.filter((x) => !x.lead).map((x) => x.wide)), columns: new Set(cards.map((x) => Math.round(x.left))).size,
    face: words.filter((e) => { const b = r(e); return b.left < x + half && b.right > x - half && b.top < y + half && b.bottom > y - half; }).map((e) => e.className),
    placed: document.getElementById('wall').dataset.placed ?? 'scroll', past: Math.max(0, him.a.left < 0 ? -him.a.left : 0) }; }"""


def orchestrator_as_large_as_they(wall):
    """#1186: his picture holds an anvil and smoke, so fitted to a narrow card's width he was the smallest on the wall. He shows at
    least as tall as every worker, and his picture is at least at their scale, face included, but on a card wider than theirs, which
    shows all of him. No word lies on his face, and each keeps its contrast over his art."""
    small, faces, seen = {}, {}, set()

    def look(page, way):
        laid(page)
        s = page.evaluate(FIGURES)
        if not s:
            return
        seen.add((s["placed"], min(s["columns"], 3), s["stands"]))
        shows, whole = (max(w[k] for w in s["them"]) for k in ("shows", "whole"))
        if s["him"]["shows"] < shows - 1 or (not s["wide"] and s["him"]["whole"] < whole - 1):
            small[way] = [s["him"], round(shows), round(whole)]
        if s["face"]:
            faces[way] = s["face"]

    # One page for each, its window's edge moved as Windows' divider moves it: cards that fill the window, then cards that scroll.
    grown = ((961, 1030), (1100, 1030), (870, 1030), (961, 800), (1280, 800), (1440, 900), (1920, 1000))
    scrolls = ((700, 1000), (961, 800), (1280, 800))
    for theme in ("kourai", "professions", "dicebear"):
        for n in (4, 5, 6):
            for density, windows in (("auto", grown if theme == "kourai" else grown[::3]), ("comfortable", scrolls if theme == "kourai" else scrolls[:1])):
                page = working_wall(wall, n, *windows[0], density, theme)
                for width, height in windows:
                    resized(page, width, height)
                    look(page, f"{theme}, {n} cards, {density}, {width}x{height}")
                page.close()
    for n, width, height in ((4, 961, 1030), (6, 961, 1030), (2, 1700, 1300), (3, 1440, 900)):
        page = working_wall(wall, n, width, height, face="bf_emma")
        look(page, f"Athena, {n} cards, {width}x{height}")
        page.close()
    wall.check({(p, c) for p, c, _ in seen} >= {("scroll", 1), ("scroll", 2), ("grown", 2), ("grown", 3)}, "one, two and three columns were seen, scrolling and filling the window", sorted(seen))
    wall.check(not small, "the orchestrator is at least as tall as every worker, and his face at their scale", small)
    wall.check(not faces, "and no word lies on his face", faces)

    poor, plain = {}, []
    for scheme in ("dark", "light"):
        for n, width, height, density, face in ((6, 961, 1030, "auto", "am_michael"), (4, 961, 1030, "auto", "bf_emma"), (4, 1280, 800, "auto", "am_michael"), (4, 700, 1000, "comfortable", "am_michael")):
            page = working_wall(wall, n, width, height, density, scheme=scheme, face=face, scale=2)
            low = ringed_low(page)
            if low:
                poor[f"{face}, {n} cards, {scheme}, {width}x{height}"] = low
            if "gradient" not in page.evaluate("getComputedStyle(document.querySelector('.card.orchestrator .ask')).backgroundImage"):
                plain.append([scheme, n, width])
            page.close()
    wall.check(not poor, "each word on his card keeps 4.5:1 over his art (the name and the icons 3:1)", poor)
    wall.check(not plain, "his question keeps its tinted box over the art", plain)


def his_card_keeps_its_parts(wall):
    """#1186: his picture may run past its column, and nothing else on his card moves for it: an arrival's banner lies on his nameplate,
    a tight card with a question gives his message up, and where his card is wider than theirs the whole picture stands beside his words."""
    BOXES = """() => { const c = document.querySelector('#wall > .card.orchestrator'), of = (q) => { const r = c.querySelector(q).getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top - c.getBoundingClientRect().top, bottom: r.bottom - c.getBoundingClientRect().top, width: r.width, high: r.height }; };
      const art = [...c.querySelectorAll('video.loop, .figure')].find((e) => e.checkVisibility()).getBoundingClientRect();
      const rule = c.appendChild(Object.assign(document.createElement('i'), { style: 'position: absolute; width: var(--stand-w)' })), stand = rule.getBoundingClientRect().width; // the width his column is made for
      rule.remove();
      return { grown: art.width - stand, herald: of('.herald'), name: of('.name'), bar: of('.actions'), said: of('.said'), tight: c.dataset.tight ?? '', line: parseFloat(getComputedStyle(c.querySelector('.said')).borderLeftWidth), art: { left: art.left, right: art.right }, wide: c.offsetWidth, lanes: document.getElementById('wall').hasAttribute('data-lanes') }; }"""
    off, lines = {}, {}
    for n, width, height, density in ((4, 700, 1000, "comfortable"), (4, 1400, 800, "comfortable"), (4, 961, 1030, "auto"), (3, 1920, 1000, "auto"), (1, 961, 1030, "auto")):
        page = working_wall(wall, n, width, height, density)
        page.emulate_media(reduced_motion="no-preference")
        page.evaluate("""() => { const c = document.querySelector('#wall > .card.orchestrator'); c.querySelector('.herald-name').textContent = c.querySelector('.name').textContent; c.classList.add('arriving');
          for (const a of c.getAnimations({ subtree: true })) { a.pause(); a.currentTime = 1500; } }""")
        got = page.evaluate(BOXES)
        if not (got["herald"]["top"] < got["name"]["bottom"] and got["herald"]["bottom"] > got["name"]["top"] and got["herald"]["bottom"] < got["bar"]["top"]):
            off[f"{n} cards, {density}, {width}x{height}"] = [got["herald"], got["name"], got["bar"]]
        if page.evaluate("document.getElementById('wall').dataset.first") == "pair":
            lines[n] = [got["line"], got["art"]["right"] > got["said"]["left"] + 4]
        page.close()
    wall.check(not off, "his arrival's banner lies on his nameplate, clear of the bar", off)
    wall.check(sorted(lines) == [1, 3] and lines[3] == [0, True] and lines[1][0] > 0 and not lines[1][1], "the line between him and his words is drawn only where his picture ends at it", lines)

    kept, tight = {}, 0
    page = working_wall(wall, 6, 961, 1030)
    him, *rest = page.crew
    asks = {**him, "reply_at": None, "name": "A session name long enough to run past the nameplate and then some"}
    for width, height in ((961, 1030), (961, 940), (1280, 800), (1440, 900)):
        resized(page, width, height)
        send(page, {"sessions": [asks, *rest], "speaking": None})
        laid(page)
        got = page.evaluate(BOXES)
        if got["tight"]:
            tight += 1
            if got["said"]["high"] > 1:  # for a screen reader alone, out of the flow
                kept[f"{width}x{height}"] = got["said"]
    page.close()
    wall.check(tight and not kept, "a tight card with a question and no Play gives his message up", [tight, kept])

    past, rows = {}, []
    page = working_wall(wall, 5, 1000, 800, "comfortable")
    got = page.evaluate(BOXES)
    if got["art"]["right"] > got["name"]["left"] + 24 or abs(got["grown"]) > 1:
        past["two columns"] = [got["art"], got["name"]["left"], got["grown"]]
    page.close()
    page = open_app(wall, 1000, 900, motion="reduce", theme="kourai", scheme="dark", keep=lambda s: False, init="window.__layout = 'B'; window.__answers = { ...window.__answers, get_wall_density: 'comfortable' };")
    him, *rest = page.snapshot_all
    him = {**him, "status": "working", "reason": None}
    crowd = [{**s, "session_id": f"w{k}"} for k, s in enumerate((rest * 3)[:15])]
    for n, width, height in ((9, 1000, 900), (9, 1340, 900), (16, 1920, 1000)):
        send(page, {"sessions": [him, *crowd[:n - 1]], "speaking": None})
        page.wait_for_function("(n) => document.querySelectorAll('#wall > .card').length === n", arg=n)
        resized(page, width, height)
        got = page.evaluate(BOXES)
        rows.append(got["lanes"])
        if got["art"]["right"] > got["name"]["left"] + 24 or abs(got["grown"]) > 1:
            past[width] = [got["art"], got["name"]["left"], got["wide"]]
    page.close()
    wall.check(all(rows) and not past, "in a row of his own his whole picture stands beside his words", [rows, past])


def glow_behind_the_figure(wall):
    """#1199: a worker's card has a soft glow of its character's colour. Where the figure stands under the words the wash ended at the
    padding, a strip at the left edge: it is behind the figure now, gone at the words, which all read. Beside the words it stays a wash."""
    ground = """([shot]) => new Promise((done) => { const img = new Image(); img.onload = () => {
        const g = Object.assign(document.createElement('canvas'), { width: img.width, height: img.height }).getContext('2d'); g.drawImage(img, 0, 0);
        const c = document.querySelector('#wall > .card:not(.orchestrator)'), k = c.getBoundingClientRect(), look = c.querySelector('.look').getBoundingClientRect(), task = c.querySelector('.task').getBoundingClientRect();
        const at = (x, y) => [...g.getImageData(Math.round(x), Math.round(y), 1, 1).data].slice(0, 3), mid = look.top + look.height / 2;
        const far = (a, b) => Math.hypot(...a.map((v, i) => v - b[i]));
        const plain = at(k.right - 6, task.top + 2);
        done({ glow: far(at(look.left - 4, mid), plain), left: far(at(k.left + 4, task.top + 2), plain), words: far(at(task.left + 2, task.top + 2), plain), paint: getComputedStyle(c).backgroundImage.split('(')[0] }); };
        img.src = `data:image/png;base64,${shot}`; })"""
    wrong, low = {}, {}
    for scheme in ("dark", "light"):
        for width, height, paint in ((961, 1030, "radial-gradient"), (1920, 1050, "linear-gradient")):
            page = working_wall(wall, 2, width, height, scheme=scheme)
            still = page.add_style_tag(content="#wall * { transition: none !important; text-shadow: none !important; } .tip-box { display: none !important; }")
            inked = base64.b64encode(page.screenshot(animations="disabled")).decode()
            clear = page.add_style_tag(content=WORDS_CLEAR)
            shot = base64.b64encode(page.screenshot(animations="disabled")).decode()
            for style in (clear, still):
                style.evaluate("(s) => s.remove()")
            read = page.evaluate(CARDS_READ, [shot, inked])
            if read["low"] or read["seen"] < 10:
                low[f"{scheme}, {width}"] = read
            got = page.evaluate(ground, [shot])
            under = paint == "radial-gradient"
            if got["paint"] != paint or (under and (got["glow"] < 12 or got["left"] > 4 or got["words"] > 4)):
                wrong[f"{scheme}, {width}"] = got
            page.close()
    wall.check(not wrong, "the glow is behind a figure under the words and gone at them, a wash beside them", wrong)
    wall.check(not low, "and every word on the cards reads", low)


def few_words_show_the_figure(wall):
    """#1188: a working card with no session name and no message cut its figure at the collarbone. It shows the waist at least, and
    is as high before its first words as with them; a finished card stays small."""
    cut, moved, slim = {}, {}, {}
    for theme in ("kourai", "professions", "dicebear"):
        for n in (4, 5, 6):
            page = working_wall(wall, n, 700, 900, "comfortable", theme)
            words = page.crew
            bare = [words[0]] + [{**s, "name": None, "reply": None, "prompt": None} for s in words[1:]]
            for width, height in ((700, 900), (961, 700), (1400, 500)):
                send(page, {"sessions": bare, "speaking": None})
                resized(page, width, height)
                laid(page)
                s = page.evaluate(FIGURES)
                way = f"{theme}, {n} cards, {width}x{height} ({s['placed']})"
                if any(w["shows"] < (0.6 if s["stands"] else 1) * w["whole"] - 1 for w in s["them"]):
                    cut[way] = [[round(w["shows"]), round(w["whole"])] for w in s["them"]]
                if s["stands"] and s["placed"] == "scroll":
                    send(page, {"sessions": [bare[0]] + [{**b, "reply": {"text": "On it.", "at": b["status_at"]}} for b in bare[1:]], "speaking": None})
                    laid(page)
                    then = page.evaluate(FIGURES)
                    if [w["high"] for w in s["them"]] != [w["high"] for w in then["them"]]:
                        moved[way] = [[round(w["high"]) for w in x["them"]] for x in (s, then)]
                    send(page, {"sessions": [bare[0], {**bare[1], "status": "done"}, *bare[2:]], "speaking": None})
                    laid(page)
                    low = page.evaluate("(() => { const c = document.querySelector('#wall > .card.slim'); return c && c.getBoundingClientRect().height; })()")
                    if not low or low > min(w["high"] for w in s["them"]) - 24:
                        slim[way] = low
            page.close()
    wall.check(not cut, "a working card with no words shows its figure to the waist, a round portrait whole", cut)
    wall.check(not moved, "and its first words change no card's height", moved)
    wall.check(not slim, "a finished card stays small", slim)


def row_gap_by_its_figures(wall):
    """#877 (AJ, 12-16): each comfortable row leaves above it what its own
    figures rise past its top, and 8 px clear, never less than the wall's row
    gap: a row of slim done cards under a row of standing figures sits under
    30 px below it, at 960 and 1920, while every figure stays 8 px clear of the
    cards above it and a row's cards keep level tops; in status lanes, a lane's
    name keeps to its own first row the same way, and leaves above it only
    --space-5 past the row gap or what its own figures need: a lane of slim
    cards sits as close to the lane above as any lane."""
    for width in (960, 1920):
        page = wall.open(width, 500, 9, slim_row(width))
        pick(page, "comfortable")
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(ROW_GAPS)
        slim = [r for r in got["rows"] if r["slim"]]
        mixed = [r for r in got["rows"] if r["mixed"]]  # level tops there need one lift per row, not per card
        ok = bool(slim) and bool(mixed) and all(r["space"] < 30 for r in slim)
        ok = ok and all(r["level"] and r["clear"] >= 7 and r["space"] <= max(got["gap"], r["rise"] + 8) + 1 for r in got["rows"])
        wall.check(ok, f"each row's gap follows its own figures at {width}", got)
        page.close()
        # In status lanes: a lane's name sits --space-6 over a first card whose figure stands beside
        # it, else clear of that card's art; above it, --space-5 past the row gap or what its row's
        # figures rise past it and 8 px. So each name sits nearer its own lane than the lane above,
        # its box no taller than its text. Working, done; then working, done, needs you, error.
        for fixture in (slim_row(width), lanes_fixture()):
            page = wall.open(width, 500, len(json.loads(fixture)["sessions"]), fixture, query="&layout=D")
            pick(page, "comfortable")
            page.wait_for_timeout(SETTLE_MS)
            got = page.evaluate(ROW_GAPS)
            s6, lanes = got["space6"], got["lanes"]
            ok = len(lanes) >= 2 and any(not h["stand"] for h in lanes) and any(h["slim"] and h["above"] is not None for h in lanes)
            if fixture != slim_row(width):  # a standing lane after another
                ok = ok and any(h["stand"] and h["above"] is not None for h in lanes)
            for h in lanes:
                want = s6 if h["stand"] else max(s6, h["firstRise"] + 8)
                ok = ok and abs(h["dist"] - want) <= 1 and h["clear"] >= 7 and abs(h["box"] - h["line"]) <= 1
                room = max(got["gap"] + got["space5"], h["rise"] - h["dist"] - h["line"] + 8)
                ok = ok and (h["above"] is None or (abs(h["above"] - room) <= 1.5 and h["dist"] < h["above"]))
            ok = ok and all(r["level"] and r["clear"] >= 7 and (r["lane"] or r["space"] <= max(got["gap"], r["rise"] + 8) + 1) for r in got["rows"])
            wall.check(ok, f"each lane's name sits by its own first row, its figures clear of the lane above, at {width} ({len(lanes)} lanes)", got)
            page.close()


def rows_follow_a_change_of_kind(wall):
    """#877: a card that turns from working to done (or back) changes its row's
    figures with no resize; the next snapshot re-spaces the rows, so a row that
    gains a standing figure leaves it room and a row that loses one closes up,
    in the snapshot's own frame. A resize regroups the rows with no snapshot,
    and re-spaces them too."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    ids = [s["session_id"] for s in demo["sessions"] if s["face"] and s["face"] != "am_michael"][:9]
    # No 15 s tick to re-space the rows behind the test, and no slide: a snapshot renders at once.
    no_tick = "{ const every = setInterval; window.setInterval = (f, ms, ...a) => (ms === 15000 ? 0 : every(f, ms, ...a)); }"
    page = open_app(wall, 960, 1000, keep=lambda s: s["session_id"] in ids, motion="reduce", init=no_tick)
    pick(page, "comfortable")

    def fed(working):
        snap = json.loads(json.dumps(page.snapshot))
        for s in snap["sessions"]:
            s.update(status="working" if ids.index(s["session_id"]) < working else "done", reason=None)
        # Measured in the snapshot's own task: before the wall's ResizeObserver could look again.
        return page.evaluate(f"(s) => {{ window.__channel.onmessage(s); return ({ROW_GAPS})(); }}", snap)

    for working in (5, 9, 5):
        got = fed(working)
        ok = all(r["level"] and r["clear"] >= 7 and r["space"] <= max(got["gap"], r["rise"] + 8) + 1 for r in got["rows"])
        if working == 5:
            ok = ok and any(r["slim"] and r["space"] < 30 for r in got["rows"])
        wall.check(ok, f"rows re-spaced after a snapshot with {working} of 9 working", got)
    # A resize regroups the rows with no snapshot: each new row still leaves its own figures' room.
    for width in (1920, 1280, 960):
        page.set_viewport_size({"width": width, "height": 1000})
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(ROW_GAPS)
        ok = all(r["level"] and r["clear"] >= 7 and r["space"] <= max(got["gap"], r["rise"] + 8) + 1 for r in got["rows"])
        wall.check(ok, f"rows re-spaced after a resize to {width}", got)
    page.close()

# What the wall wears: its size, and where the cards fill it their columns, rows and a worker's figure in px, else how the hero stands.
WEARS = "((w) => `${w.dataset.density}/${w.dataset.placed === 'grown' ? [w.dataset.cols, w.style.getPropertyValue('--rows'), w.style.getPropertyValue('--spare-cols'), w.style.getPropertyValue('--spare-rows'), w.style.getPropertyValue('--cell-fig')].join(' ') : w.dataset.hero}`)(document.getElementById('wall'))"
HERO_CHANGES = f"""() => {{ window.__heroes = [];
  new MutationObserver(() => {{ const now = {WEARS}; if (window.__heroes.at(-1) !== now) window.__heroes.push(now); }})
    .observe(document.getElementById('wall'), {{ attributes: true, attributeFilter: ['data-density', 'data-hero', 'data-placed', 'style'] }}); }}"""


def settled_in(page, snapshot=None):
    """The wall at rest, every card that came in arrived. `snapshot`, sent once more, paints the resting cards of a wall
    that just stopped filling its window: until their next paint they keep the full form."""
    if snapshot:
        refill(page, snapshot)
    page.wait_for_function("!document.querySelector('#wall > .card.arriving')")
    at_rest(page)


def frame_seen(page):
    """How much of the frame's inner line shows on the orchestrator's card, in px: all of it, what something other than
    his figure cuts, and what he hides. The line is drawn white, then black, on a page that stands still: a px that changes
    fully is line, and one that does not has something over it."""
    page.evaluate("() => { for (const v of document.querySelectorAll('video')) v.pause(); }")
    box = page.locator("#wall > .card.orchestrator").bounding_box()
    clip = {"x": int(box["x"]), "y": max(0, int(box["y"])), "width": int(box["width"]) + 1, "height": int(box["height"]) + 1}

    shots = []
    for more in ("#wall > .card.orchestrator > * { visibility: hidden !important; }", "#wall > .card.orchestrator .look { visibility: hidden !important; }", ""):
        for ink in ("#fff", "#000"):
            tag = page.add_style_tag(content=f"* {{ animation: none !important; transition: none !important; }} #wall .crest {{ visibility: hidden !important; }} #wall > .card.orchestrator::after {{ border-color: {ink} !important; }} {more}")
            shots.append(base64.b64encode(page.screenshot(clip=clip)).decode())
            tag.evaluate("(e) => e.remove()")
    return page.evaluate("""async (shots) => {
      const px = await Promise.all(shots.map(async (s) => { const i = new Image(); i.src = 'data:image/png;base64,' + s; await i.decode();
        const c = new OffscreenCanvas(i.width, i.height).getContext('2d'); c.drawImage(i, 0, 0); return { w: i.width, d: c.getImageData(0, 0, i.width, i.height).data }; }));
      const [line, bare, seen] = [0, 2, 4].map((k) => (at) => px[k].d[at] - px[k + 1].d[at]), got = { line: 0, cut: 0, at: [], hidden: 0 };
      for (let at = 0; at < px[0].d.length; at += 4) {
        if (line(at) < 250) continue;
        got.line++;
        if (bare(at) < 250) { got.cut++; if (got.at.length < 3) got.at.push([(at / 4) % px[0].w, Math.floor(at / 4 / px[0].w)]); } // not his doing: the bar, a plaque
        else if (seen(at) < 60) got.hidden++;
      }
      return got;
    }""", shots)


def frame_passes_behind_him(wall):
    """#1153: both lines of the orchestrator's frame pass behind his figure, and nothing but the crest, which stands on the
    frame, cuts them: his head, over the card's edge on a grown card and on a scrolling one, hides the inner line, moving
    or still, dark or light."""
    for motion, scheme in (("reduce", "dark"), ("no-preference", "light")):
        page = open_app(wall, 945, 510, motion=motion, scheme=scheme, init="window.__layout = 'B';")
        for width, height, n, density, over in ((945, 510, 1, "auto", True), (945, 1000, 3, "auto", True), (1020, 1050, 3, "auto", True), (1920, 1000, 5, "auto", False), (1920, 1000, 16, "comfortable", True), (945, 1000, 5, "compact", False), (1920, 1000, 20, "auto", False)):
            page.set_viewport_size({"width": width, "height": height})
            pick(page, density)
            snap = crowd(n)
            snap["sessions"][0]["background"] = {"agents": 2, "shells": 1}
            refill(page, snap)
            settled_in(page, snap)
            worn = page.evaluate("(() => { const w = document.getElementById('wall').dataset; return [w.density, w.placed ?? '', w.fit ?? '', w.first ?? '']; })()")
            got = frame_seen(page)
            wall.check(got["line"] > 500 and not got["cut"] and (not over or got["hidden"] > 40), f"{n} at {width}x{height}, {density}, {motion}, {scheme}: the frame's line passes behind him and is whole elsewhere", [worn, got])
        page.close()


def bar_clears_the_ring(wall):
    """#1175: the orchestrator's bar is cut inside his card's frame; the focus ring of every button in it stays whole."""
    for width, height, n, density in ((1920, 1000, 16, "comfortable"), (1020, 1050, 3, "comfortable"), (1920, 1000, 5, "auto")):
        page = open_app(wall, width, height, init="window.__layout = 'B';")
        pick(page, density)
        snap = crowd(n)
        refill(page, snap)
        settled_in(page, snap)
        got = page.evaluate("""() => {
          const bar = document.querySelector('.card.orchestrator > .actions'), r = bar.getBoundingClientRect();
          const clip = getComputedStyle(bar).clipPath, cut = clip === 'none' ? 0 : parseFloat(clip.match(/inset\\(\\S+ \\S+ (\\S+)/)[1]);
          return [...bar.querySelectorAll('button')].filter((b) => b.checkVisibility()).map((b) => {
            b.focus({ focusVisible: true });
            const s = getComputedStyle(b), ring = parseFloat(s.outlineWidth) + parseFloat(s.outlineOffset);
            return [b.className, s.outlineStyle, Math.round((r.bottom - cut - b.getBoundingClientRect().bottom - ring) * 10) / 10];
          });
        }""")
        wall.check(got and all(style == "solid" and room >= 0 for _, style, room in got), f"{n} at {width}x{height}, {density}: the bar's buttons keep their whole focus ring", got)
        page.close()


def hero_comes_back_from_compact(wall):
    """#388, #968: a wall shown compact (a short window) turns to full cards again once the window grows enough, in one
    step: no size in between is ever painted. Choosing Comfortable from Compact is one step too."""
    for cards, start, steps in ((8, 400, (1000, 1200)), (4, 1080, (1080,))):
        page = wall.open(1920, start, cards)
        pick(page, "auto" if start == 400 else "compact")
        page.wait_for_timeout(SETTLE_MS)
        before = page.evaluate(WEARS)
        page.evaluate(HERO_CHANGES)
        if start == 400:
            page.set_viewport_size({"width": 1920, "height": steps[-1]})
        else:
            pick(page, "comfortable")
        page.wait_for_timeout(SETTLE_MS + 300)
        after, now = page.evaluate("window.__heroes"), page.evaluate(WEARS)
        after = after[after[:1] == [before]:]  # the compact cards fill the taller window until the look
        wall.check(before.startswith("compact/") and after == [now] and now.startswith("comfortable/") and " " in now,
                   f"{cards} cards, from compact at {start} px high: grown to fill the window in one step", [before, after])
        page.close()


def hero_survives_rooms(wall):
    """#388: going to Needs you or Today, which hide the wall, the limits and
    the queue file, and back paints the wall as it left it, hero and density,
    whatever the wall decided while hidden (a resize there included). The
    demo's 4 cards and queue file in layout B, at heights where the hero
    stands short, where it stands tall, and in between."""
    for view in ("needs", "day"):
        for height in (1000, 1020, 1040, 1060, 1100):
            page = wall.open(1920, height, 4, query="&layout=B")
            pick(page, "auto")
            page.wait_for_timeout(SETTLE_MS)
            start = page.evaluate(WEARS)
            page.evaluate(HERO_CHANGES)
            page.evaluate(f"document.querySelector('#phone-tabs [data-view={view}]').click()")
            page.evaluate("dispatchEvent(new Event('resize'))")  # a decision asked for while hidden
            page.wait_for_timeout(SETTLE_MS)
            page.evaluate("document.querySelector('#phone-tabs [data-view=agents]').click()")
            page.wait_for_timeout(SETTLE_MS)
            seen = page.evaluate("window.__heroes")
            wall.check(all(h == start for h in seen), f"to {view} and back at 1920x{height}: the wall stays {start}", [start, seen])
            page.close()


FRAMES = f"""() => {{ window.__frames = [];
  let n = 0; const tick = () => {{ window.__frames.push({WEARS}); if (++n < 8) requestAnimationFrame(tick); }};
  requestAnimationFrame(tick); document.querySelector('#phone-tabs [data-view=agents]').click(); }}"""


def resized_away(wall):
    """#388: a window resized while Needs you or Today hides the wall comes
    back deciding before its first frame: every frame after the click is what
    a fresh load at the new size shows, the cards' places and their size."""
    for view, frm, to in (("needs", 700, 1100), ("needs", 1100, 700), ("needs", 1100, 400), ("needs", 400, 1100), ("day", 700, 1100)):
        fresh = wall.open(1920, to, 4, query="&layout=B")
        pick(fresh, "auto")
        fresh.wait_for_timeout(SETTLE_MS)
        want = fresh.evaluate(WEARS)
        fresh.close()
        page = wall.open(1920, frm, 4, query="&layout=B")
        pick(page, "auto")
        page.wait_for_timeout(SETTLE_MS)
        start = page.evaluate(WEARS)
        page.evaluate(f"document.querySelector('#phone-tabs [data-view={view}]').click()")
        page.wait_for_timeout(100)
        page.set_viewport_size({"width": 1920, "height": to})
        page.wait_for_timeout(SETTLE_MS * 2)
        page.evaluate(FRAMES)  # the sampler and the click in one task: its first frame is the first paint back
        page.wait_for_timeout(SETTLE_MS * 2)
        frames = page.evaluate("window.__frames")
        wall.check(start != want and frames and all(f == want for f in frames),
                   f"{view}, 1920x{frm} to {to} while away: every frame back is {want}", [start, frames])
        page.close()


def density_picked_in_room(wall):
    """#388: Compact picked from the gear while Needs you hides the wall turns
    the bar compact there and then, and the wall is compact back on Agents."""
    page = wall.open(1920, 1080, 4, query="&layout=B")
    pick(page, "auto")
    page.wait_for_timeout(SETTLE_MS)
    page.evaluate("document.querySelector('#phone-tabs [data-view=needs]').click()")
    page.wait_for_timeout(100)
    pick(page, "compact")
    page.wait_for_timeout(SETTLE_MS)
    there = page.evaluate("document.querySelector('.bar').dataset.density")
    page.evaluate("document.querySelector('#phone-tabs [data-view=agents]').click()")
    page.wait_for_timeout(SETTLE_MS)
    back = page.evaluate(WEARS)
    wall.check(there == "compact" and back.startswith("compact/"), "Compact picked in Needs you: the bar turns compact there, the wall back on Agents", [there, back])
    page.close()


def hero_loop_by_size(wall):
    """#388: the hero's loop is the copy for the size it is drawn at, in device
    pixels, the card's own scale counted in: the 1x copy (292 px tall) up to 1.25x its height, the 2x past it."""
    played = set()
    for scale, height, cards in ((1, 1080, 4), (1, 1000, 9), (1.25, 1080, 4), (1.25, 1000, 9), (1.5, 1080, 4), (1.5, 1000, 9)):
        page = wall.open(1920, height, cards, busy(9) if cards == 9 else None, scale=scale)
        pick(page, "auto")
        page.wait_for_timeout(SETTLE_MS)
        try:  # the observer starts it in its own time; the check says if it never does
            page.wait_for_function("!document.querySelector('.card.has-loop video.loop').paused", timeout=3000)
        except PlaywrightTimeout:
            pass
        got = page.evaluate("""() => { const v = document.querySelector('.card.has-loop video.loop');
          return { tall: Math.round(v.getBoundingClientRect().height * devicePixelRatio), src: v.querySelector('source')?.getAttribute('src') ?? '', px: Number(v.dataset.px), paused: v.paused }; }""")
        want = "-idle-1x.webm" if got["tall"] <= 292 * 1.25 else "-idle.webm"
        played.add(want)
        # A new source loads and pauses the video: it plays again.
        wall.check(got["src"].endswith(want) and abs(got["px"] - got["tall"]) <= 1 and not got["paused"], f"{cards} cards at 1920x{height}, {scale}x: the hero, {got['tall']} px tall, plays {want}", got)
        page.close()
    wall.check(len(played) == 2, "both copies were called for", sorted(played))


def hero_arrives_scaled(wall):
    """#388: Heph arriving at 1.5x is measured by his layout box, not mid
    arrival (its scale runs 0.55 to 1.16): he plays the 2x copy."""
    page = open_app(wall, 1920, 1080, keep=lambda s: s["status"] == "working" and s["face"] != "am_michael", scale=1.5)
    pick(page, "auto")
    page.wait_for_timeout(SETTLE_MS)
    heph = next(s for s in page.snapshot_all if s["face"] == "am_michael")
    others = page.snapshot["sessions"][:3]
    send(page, {"sessions": [heph] + others, "speaking": None})
    try:  # the observer starts it in its own time; the check says if it never does
        page.wait_for_function("!document.querySelector('.card.has-loop video.loop').paused", timeout=3000)
    except PlaywrightTimeout:
        pass
    got = page.evaluate("""() => { const v = document.querySelector('.card.has-loop video.loop');
      return { tall: Math.round(v.offsetHeight * v.currentCSSZoom * devicePixelRatio), src: v.querySelector('source')?.getAttribute('src') ?? '', px: Number(v.dataset.px), paused: v.paused }; }""")
    wall.check(got["tall"] > 400 and got["src"].endswith("-idle.webm") and got["px"] == got["tall"] and not got["paused"],
               "Heph arriving at 1.5x plays the 2x copy", got)
    page.close()


def portrait_outlives_card(wall):
    """#388: his portrait open when his card leaves, then the wall covered or
    uncovered, or reduced motion changed: nothing throws."""
    errors = []
    page = open_app(wall, 1920, 1080)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.wait_for_function("document.querySelector('.card.has-loop .look') && !document.querySelector('.card.arriving')")
    page.click(".card.has-loop .look")
    page.wait_for_function("document.getElementById('portrait').open")
    send(page, {"sessions": [s for s in page.snapshot["sessions"] if s["face"] != "am_michael"], "speaking": None})
    page.evaluate("document.dispatchEvent(new Event('restchange'))")
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_timeout(300)
    wall.check(errors == [], "his card gone under an open portrait, a rest change and reduced motion throw nothing", errors)
    page.close()


def second_hero_wakes(wall):
    """#388: a second card wearing a loop character that wakes while the first
    already stands re-runs Auto: its loop is measured for its drawn size."""
    first4 = {s["session_id"] for s in json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())["sessions"][:4]}
    page = open_app(wall, 1920, 1080, keep=lambda s: s["session_id"] in first4)
    painted(page, "document.querySelectorAll('#wall > .card').length === 4")
    pick(page, "auto")
    page.wait_for_timeout(SETTLE_MS)
    snap = json.loads(json.dumps(page.snapshot))
    face = next(s["face"] for s in snap["sessions"] if s["session_id"] == page.evaluate("document.querySelector('.card.has-loop').dataset.key"))
    second = snap["sessions"][3]
    second.update({"face": face, "status": "silent"})
    send(page, snap)
    before = page.evaluate("[...document.querySelectorAll('.card.has-loop')].map((c) => [c.classList.contains('dim'), c.querySelector('video.loop')?.dataset.px ?? null])")
    second["status"] = "working"
    send(page, snap)
    after = page.evaluate("[...document.querySelectorAll('.card.has-loop')].map((c) => [c.classList.contains('dim'), c.querySelector('video.loop')?.dataset.px ?? null])")
    wall.check(len(after) == 2 and any(d for d, _ in before) and all(not d and px for d, px in after),
               "a second hero waking is measured for its size", [before, after])
    page.close()


def portrait_moves(wall):
    """#388 (AJ, 12-03): his portrait opens as the whole figure moving, muted
    and looping, and rests on its first frame once closed; under reduced
    motion it is that still, and no video is fetched; a character with no
    loop opens to its still portrait as before."""
    state = """() => { const v = document.querySelector('#portrait video.full-loop'); const i = document.querySelector('#portrait img.full');
      return { open: document.getElementById('portrait').open, shown: !v.hidden && v.checkVisibility(), img: !i.hidden, paused: v.paused, t: v.currentTime,
               muted: v.muted, loop: v.loop, src: v.currentSrc.split('/').pop(), poster: v.poster.split('/').pop(), label: v.getAttribute('aria-label') }; }"""
    for motion in ("no-preference", "reduce"):
        page = wall.browser.new_page(viewport={"width": 1920, "height": 1080}, reduced_motion=motion)
        watch(page)
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=4")
        page.wait_for_function("document.querySelector('.card.has-loop .look') && !document.querySelector('.card.arriving')")
        page.click(".card.has-loop .look")
        if motion == "reduce":
            page.wait_for_timeout(SETTLE_MS + 800)
            s = page.evaluate(state)
            fetched = [u for u in page.seen["asked"] if u.endswith((".webm", ".mp4")) and "idle-full" in u]
            wall.check(s["open"] and s["shown"] and not s["img"] and s["paused"] and s["t"] == 0 and s["poster"] == "hephaestus-idle-full.webp" and not fetched,
                       "reduced motion: his portrait is the loop's still, and no video is fetched", [s, fetched])
        else:
            page.wait_for_function("document.querySelector('#portrait video.full-loop').currentTime > 0.5")
            s = page.evaluate(state)
            wall.check(s["open"] and s["shown"] and not s["img"] and not s["paused"] and s["muted"] and s["loop"] and s["src"] == "hephaestus-idle-full.webm"
                       and s["label"] == "Hephaestus's portrait", "his portrait opens as the whole figure moving, muted and looping", s)
            page.keyboard.press("Escape")
            # The dialog closed, the loops controller sees it leave the screen and rests it.
            page.wait_for_function("!document.getElementById('portrait').open && document.querySelector('#portrait video.full-loop').paused")
            closed = page.evaluate(state)
            wall.check(closed["paused"] and closed["t"] == 0, "closed, it rests on its first frame", closed)
            other = page.locator(".card:not(.has-loop).has-figure .look").first
            other.click()
            page.wait_for_timeout(SETTLE_MS)
            o = page.evaluate(state)
            wall.check(o["open"] and o["img"] and not o["shown"] and o["paused"], "a character with no loop opens to its still portrait", o)
        page.close()
    # Neither source playable: the still stays and it is said once, as for a card's loop.
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.route("**/*-idle-full.*", lambda r: r.abort() if r.request.url.endswith((".webm", ".mp4")) else r.continue_())
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=4")
    page.wait_for_function("document.querySelector('.card.has-loop .look') && !document.querySelector('.card.arriving')")
    page.click(".card.has-loop .look")
    page.wait_for_function("document.querySelector('#portrait video.full-loop').dataset.broken !== undefined")
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(300)
    said = [x for x in page.seen["said"] if "idle loop did not play" in x and "idle-full" in x]
    v = page.evaluate(state)
    wall.check(len(said) == 1 and v["poster"] == "hephaestus-idle-full.webp", "no playable portrait source: its still, said once", [said, v])
    page.close()


def idle_loop_beside(wall):
    """#388: with Hephaestus beside another card (second in his row), his loop
    leans only into the gap between them: every press on the neighbour's
    controls reaches the neighbour, and none of his art lies over it."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    sessions = demo["sessions"]
    heph = next(s for s in sessions if s["face"] == "am_michael")
    heph.update(status="working", reason=None, orchestrator=False)  # a worker's card, sorted among them
    for key in ("ask", "tool"):
        heph.pop(key, None)
    sessions.remove(heph)
    sessions.insert(3, heph)
    for layout in ("E", "D"):
        page = wall.browser.new_page(viewport={"width": 2560, "height": 2400})  # four columns
        watch(page)
        page.add_init_script(f"try {{ localStorage.setItem('klepsydra.needs.layout', '{layout}'); }} catch {{}}")
        page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(demo)))
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8")
        pick(page, "comfortable")
        page.wait_for_function("document.querySelector('video.loop')?.readyState >= 2 && !document.querySelector('.card.arriving')")
        got = page.evaluate("""async () => {
          const v = document.querySelector('video.loop'); const card = v.closest('.card'); v.pause();
          const r = card.getBoundingClientRect();
          const left = [...document.querySelectorAll('.card')].find((c) => { const o = c.getBoundingClientRect(); return c !== card && Math.abs(o.top - r.top) < 2 && o.right <= r.left && o.right > r.left - 40; });
          if (!left) return { left: null };
          const o = left.getBoundingClientRect();
          // Presses over the neighbour's right part, its menu and pill included.
          let astray = 0, tried = 0;
          for (let x = o.right - 30; x < o.right - 0.5; x += 3) for (let y = o.top + 4; y < o.top + 120; y += 6) {
            tried++; if (document.elementFromPoint(x, y)?.closest('.card') === card) astray++; // its rounded corner may miss it, never land on him
          }
          const c = Object.assign(document.createElement('canvas'), { width: v.videoWidth, height: v.videoHeight });
          const g = c.getContext('2d', { willReadFrequently: true }); let alpha = 0;
          for (const t of [0, 0.8, 1.6, 2.4]) {
            await new Promise((res) => { v.addEventListener('seeked', res, { once: true }); v.currentTime = t; });
            g.clearRect(0, 0, c.width, c.height); g.drawImage(v, 0, 0);
            const vr = v.getBoundingClientRect(); const sx = c.width / vr.width;
            const x1 = Math.ceil((o.right - vr.left) * sx);
            if (x1 > 0) { const d = g.getImageData(0, 0, Math.min(x1, c.width), c.height).data; for (let i = 3; i < d.length; i += 4) alpha = Math.max(alpha, d[i]); }
          }
          return { left: left.dataset.key, astray, tried, alpha };
        }""")
        wall.check(got["left"] and got["tried"] > 50 and got["astray"] == 0 and got["alpha"] <= 24,
                   f"{layout}: beside another card, every press on it reaches it and none of his art lies over it", got)
        page.close()


HOLES = """() => { const w = document.getElementById('wall'), cols = getComputedStyle(w).gridTemplateColumns.split(' ').length;
  const shown = [...w.querySelectorAll(':scope > .card')].filter((c) => c.checkVisibility());
  const span = (v) => Number(/span (\\d+)/.exec(v)?.[1] ?? 1), wide = (c) => (getComputedStyle(c).gridColumnEnd === '-1' ? cols : span(getComputedStyle(c).gridColumn));
  const heroes = [...w.querySelectorAll(':scope > .card.has-loop')];
  const out = { cols, heroes: heroes.length, index: heroes.map((c) => shown.indexOf(c)) };
  if (w.dataset.placed) return { ...out, holes: cols * new Set(shown.map((c) => Math.round(c.getBoundingClientRect().top))).size - shown.reduce((n, c) => n + wide(c) * span(getComputedStyle(c).gridRow), 0) };
  // Empty cells before each lane's last row: every row but the last takes every column.
  const lanes = [[]]; for (const el of w.children) { if (el.classList.contains('card')) lanes.at(-1).push(el); else if (lanes.at(-1).length) lanes.push([]); }
  let holes = 0;
  for (const lane of lanes) { const rows = new Map();
    for (const e of lane) { const t = Math.round(e.getBoundingClientRect().top); rows.set(t, (rows.get(t) ?? 0) + wide(e)); }
    holes += [...rows.entries()].sort((x, y) => x[0] - y[0]).slice(0, -1).reduce((n, [, k]) => n + cols - k, 0); }
  return { ...out, holes }; }"""


def no_orchestrator(page):
    """Serves the demo with nobody holding the orchestrator's role, so Hephaestus's card, loop and
    all, is a worker's, sorted into its lane (the orchestrator's sits above them, #951)."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    for s in demo["sessions"]:
        s["orchestrator"] = False
    page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(demo)))


def hero_fixture(at, heroes=1):
    """The demo with Heph working at `at` among the working, and with heroes=2 a second
    working Heph (an orchestrator on another account, started earlier) right after him."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    sessions = [dict(s) for s in demo["sessions"]]
    heph = next(s for s in sessions if s["face"] == "am_michael")
    heph.update(status="working", reason=None, started_at=demo["at"] - 7200)
    for key in ("ask", "tool"):
        heph.pop(key, None)
    sessions.remove(heph)
    working = [i for i, s in enumerate(sessions) if s["status"] == "working"]
    where = working[at] if at < len(working) else len(sessions)
    sessions.insert(where, heph)
    if heroes == 2:
        sessions.insert(where + 1, {**heph, "session_id": heph["session_id"] + "-2", "started_at": 1})
    return json.dumps({**demo, "sessions": sessions})


def hero_leaves_no_hole(wall):
    """#388, #951, #968: the orchestrator's card comes first and takes the cells to spare, so no cell is left empty: in
    every layout, wherever the app's order puts him, alone or with a second Heph (not the role's holder) after him, on a
    wall the cards fill and on a Comfortable one that scrolls."""
    bad, seen = [], 0
    for layout in ("E", "D", "B"):
        for width, height in ((1000, 2400), (1400, 2400), (2560, 2400), (1000, 500), (1920, 500)):
            for at, heroes in ((0, 1), (3, 1), (1, 2)):
                page = wall.open(width, height, 9, hero_fixture(at, heroes), query=f"&layout={layout}")
                pick(page, "comfortable")
                page.wait_for_timeout(SETTLE_MS)
                got = page.evaluate(HOLES)
                seen += 1
                if got["holes"] or got["heroes"] != heroes or got["index"][0] != 0:
                    bad.append((layout, width, height, heroes, at, got))
                page.close()
    wall.check(not bad and seen == 45, "the hero first and no empty cell in layouts E, D and B, wherever the sort puts him", bad[:4])


RANK = {"needs_you": 0, "error": 1, "working": 2, "done": 3, "new": 4, "silent": 5}  # view.rs snapshot(): the reader's order


def role_fixture(face="am_michael", status="working", age=60, workers=5, body=None):
    """The orchestrator (`face`, in `status` for `age` seconds) among `workers`, in the order the app
    sorts them, on two accounts. `body` takes busy()'s sessions as the workers."""
    demo = json.loads(body) if body else json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    at = demo["at"]
    lead = next(dict(s) for s in json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())["sessions"] if s["face"] == "am_michael")
    lead.update(face=face, status=status, reason="approve Bash" if status == "needs_you" else None, status_at=at - age, started_at=at - 7200,
                orchestrator=True, name="Orchestrator: hand the night queue over", background={"agents": 3, "shells": 3},
                where={**lead["where"], "repo": "klepsydra", "worktree": None, "branch": "fix/sync-alert-932"}, account={"id": "a", "label": "Personal"},
                reply={"text": "klepsydra's main branch CI went red, but it looks like a test that flakes under load. I reran it and it passed, so the queue moves on to the next review.", "at": at - 90})
    rest = [dict(s) for s in demo["sessions"] if s["face"] not in ("am_michael", None) and s["status"] != "ended"][:workers]
    for i, s in enumerate(rest):
        s.update(account={"id": "b", "label": "RIT"}, status_at=at - 300 * (i + 1))
    sessions = sorted([*rest, lead], key=lambda s: (RANK[s["status"]], -s["status_at"]))
    return json.dumps({**demo, "sessions": sessions, "speaking": None})


ROLE = """() => { const w = document.getElementById('wall'), cards = [...w.querySelectorAll(':scope > .card')], c = w.querySelector(':scope > .card.orchestrator');
  const style = getComputedStyle(w), r = c.getBoundingClientRect(), workers = cards.filter((o) => o !== c).map((o) => o.getBoundingClientRect());
  // Cut: text wider than its own box (the summary: taller), or past the card's edge.
  const cut = [['epithet', '.epithet > span'], ['name', '.name'], ['task', '.task'], ['repo', '.repo'], ['branch', '.branch span'], ['account', '.acct span:last-child'], ['summary', '.said .reply']].filter(([, sel]) => {
    const e = c.querySelector(sel), b = e.getBoundingClientRect();
    return !e.checkVisibility() || !b.width || e.scrollWidth > e.clientWidth || (sel === '.said .reply' && e.scrollHeight > e.clientHeight + 1) || b.right > r.right;
  }).map(([what, sel]) => (c.querySelector(sel).checkVisibility() ? what : `no ${what}`));
  const art = [c.querySelector('video.loop'), c.querySelector('.figure'), c.querySelector('.face')].find((e) => e?.checkVisibility()).getBoundingClientRect();
  return { density: w.dataset.density, shrunk: w.dataset.fit === 'brief' || Number(w.dataset.fold) >= 2, hero: w.dataset.hero, cols: style.gridTemplateColumns.split(' ').length, first: cards.indexOf(c), roles: w.querySelectorAll('.orchestrator').length,
    corner: workers.every((o) => r.top < o.top + 1 && (r.left < o.left || r.bottom <= o.top)), row: Math.round(r.width) === Math.round(w.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)),
    size: [Math.round(r.width), Math.round(r.height)], workers: [Math.round(Math.max(...workers.map((o) => o.width))), Math.round(Math.max(...workers.map((o) => o.height)))],
    beside: workers.filter((o) => o.top < r.bottom - 1).length, under: Math.round((w.dataset.density === 'compact' ? r.bottom : c.querySelector('.actions').getBoundingClientRect().top) - art.bottom), art: Math.round(art.width), cut }; }"""


def orchestrator_pinned(wall):
    """#951 (AJ, 12-22), #968: the orchestrator's card is first, whichever of the two wears it, idle, the oldest or the
    newest at work, no smaller than any worker's and with no cell left empty, comfortable or compact; its name, task and
    repo are whole."""
    states = [("done", 5000), ("working", 9000), ("working", 5), ("new", 5)]
    runs = [(w, face, s, d, None) for w in (960, 1920) for face in ("am_michael", "bf_emma") for s in states[: 4 if face == "am_michael" else 2] for d in ("comfortable", "compact")]
    # Workers at their tallest: all asking a long MCP tool, all in a long error.
    runs += [(960, "bf_emma", ("done", 5000), d, busy(8, shape)) for shape in ("asking", "error") for d in ("comfortable", "compact")]

    def pinned(got, holes):
        """His card's place and size, and that what names him and his work is not cut."""
        whole = not {"name", "task", "repo", "no task"} & set(got["cut"]) and ("no name" not in got["cut"] or got["shrunk"])
        return got["first"] == 0 and got["roles"] == 1 and got["corner"] and holes == 0 and whole and all(a >= b - 1 for a, b in zip(got["size"], got["workers"]))

    for width, face, (status, age), density, body in runs:
        page = wall.open(width, 1000, 6, role_fixture(face, status, age, body=body))
        pick(page, density)
        page.wait_for_timeout(SETTLE_MS)
        got, holes = page.evaluate(ROLE), page.evaluate(HOLES)["holes"]
        wall.check(pinned(got, holes) and got["density"] == density, f"{face} {status} {age} s at {width} {density}{', workers at their tallest' if body else ''}: first, no smaller than a worker, no cell empty", [got, holes])
        page.close()
    for density in ("comfortable", "compact"):  # at any width a window's edge is dragged to
        page = wall.open(960, 1000, 6, role_fixture())
        pick(page, density)
        bad = []
        for width in (640, 780, 880, 1000, 1290, 1340, 1500, 2200):
            page.set_viewport_size({"width": width, "height": 1000})
            page.wait_for_timeout(SETTLE_MS)
            got, holes = page.evaluate(ROLE), page.evaluate(HOLES)["holes"]
            if not pinned(got, holes):
                bad.append((width, got, holes))
        wall.check(not bad, f"{density}, at any width: first, no smaller than a worker, no cell empty", bad[:3])
        page.close()
    for layout in ("B", "D"):  # a Comfortable wall that must scroll keeps the groups' names: he is above them all, counted in none
        page = wall.open(1920, 500, 6, role_fixture("bf_emma", "done", 5000), query=f"&layout={layout}")
        pick(page, "comfortable")
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate("() => { const w = document.getElementById('wall'); return { first: w.firstElementChild.className, counted: [...w.querySelectorAll('.lane-count')].reduce((n, e) => n + Number(e.textContent), 0) }; }")
        role = page.evaluate(ROLE)
        wall.check("orchestrator" in got["first"] and got["counted"] == 5 and role["row"] and role["size"][1] >= role["workers"][1], f"lanes {layout}: the orchestrator's row above every lane, no shorter than a worker's card", [got, role])
        page.close()
    for theme in ("professions", "dicebear"):  # portraits with no standing figure
        for density in ("comfortable", "compact"):
            page = wall.open(960, 1000, 6, role_fixture("bf_emma", "done", 5000), query=f"&theme={theme}")
            pick(page, density)
            page.wait_for_timeout(SETTLE_MS)
            got, holes = page.evaluate(ROLE), page.evaluate(HOLES)["holes"]
            wall.check(pinned(got, holes), f"{theme} {density} at 960: first, no smaller than a worker, no cell empty", [got, holes])
            page.close()


HANDOVER = """() => ({ order: [...document.querySelectorAll('#wall > .card')].map((c) => c.querySelector('.name').textContent),
  role: [...document.querySelectorAll('#wall > .card.orchestrator')].map((c) => [c.querySelector('.name').textContent, c.style.viewTransitionName]),
  arriving: document.querySelectorAll('#wall > .card.arriving').length, slides: window.__slides,
  kept: document.querySelector('#queue-file .list-kept').textContent })"""


def orchestrator_handover(wall):
    """#951: the role passes while both run (Hephaestus, then Athena, started later): she takes the
    pinned place in one crossfade, with no arrival banner, and none of it under reduced motion; he
    becomes a worker's card; and the queue file's footer, recorded as kept by "Heph
    (orchestrator)", names her, also once neither runs."""
    spy = """window.__slides = []; { const start = Document.prototype.startViewTransition;
      if (start) Document.prototype.startViewTransition = function (f) { const t = start.call(this, f);
        t.ready.then(() => window.__slides.push(document.getAnimations().filter((a) => /view-transition-(old|new)\\(card-orchestrator\\)/.test(a.effect.pseudoElement ?? '')).map((a) => [a.effect.pseudoElement, a.effect.getTiming().duration]))).catch(() => {});
        return t; }; }"""
    for motion in ("no-preference", "reduce"):
        page = open_app(wall, 960, 1000, keep=lambda s: s["face"] in ("am_michael", "af_bella", "af_sarah"), motion=motion, init=spy)
        page.wait_for_function("window.__queue !== undefined")
        page.evaluate("window.__queue.onmessage({path: 'C:/q.md', text: '# Q', problem: null, kept_by: 'Heph (orchestrator)', kept_voice: null})")
        both = json.loads(json.dumps(page.snapshot))
        heph = next(s for s in both["sessions"] if s["face"] == "am_michael")
        heph.update(orchestrator=True, status="working", reason=None, started_at=heph["status_at"] - 7200)
        send(page, both)
        before = page.evaluate(HANDOVER)
        athena = {**heph, "session_id": "demo-99-bf_emma", "face": "bf_emma", "name": "Athena orchestrator handoff", "started_at": heph["started_at"] + 7000, "status": "new"}
        both["sessions"].append(athena)  # last in the app's order
        page.evaluate("window.__slides.length = 0")
        send(page, both)
        after = page.evaluate(HANDOVER)
        still = motion == "reduce"
        fades = {pseudo.split("(")[0]: ms for pseudo, ms in (after["slides"][0] if after["slides"] else [])}
        ok = before["role"] == [["Hephaestus", "card-orchestrator"]] and before["kept"] == "Kept by Hephaestus (orchestrator)"
        ok = ok and after["order"][0] == "Athena" and "Hephaestus" in after["order"][1:] and after["role"] == [["Athena", "card-orchestrator"]] and after["arriving"] == 0
        ok = ok and after["kept"] == "Kept by Athena (orchestrator)"
        ok = ok and (after["slides"] == [] if still else set(fades) == {"::view-transition-old", "::view-transition-new"} and max(fades.values()) <= 400)
        wall.check(ok, f"the role passes ({motion}): Athena in the pinned place, {'no motion' if still else 'one short crossfade'}, the footer names her", [before, after])
        both["sessions"] = [s for s in both["sessions"] if not s.get("orchestrator")]
        send(page, both)
        gone = page.evaluate(HANDOVER)
        wall.check(gone["role"] == [] and gone["kept"] == "Kept by Athena (orchestrator)", f"between two orchestrators ({motion}) the footer keeps the last one's name", gone)
        page.close()


def idle_loop(wall):
    """#388: Hephaestus's card plays his idle loop, muted, a cut-out standing
    where his figure does: over the card's top edge and past its left
    border, with no box around him; only his card has one. It rests on its
    first frame, the poster, when the page is hidden, the card is off screen,
    in compact density, or the reader asks for less motion, where it never
    even loads; it keeps playing past its loop point; a missing source is said
    once; another theme takes it away."""
    page = comfortable(wall, 1920, 8)
    page.wait_for_function("document.querySelector('video.loop')?.currentTime > 0.3")
    got = page.evaluate(LOOPS)
    wall.check([g["key"] for g in got] == ["demo-1-am_michael"], "only Hephaestus has a loop", [g["key"] for g in got])
    h = got[0]
    others = page.evaluate("[...document.querySelectorAll('.card:not(.has-loop).has-figure .figure')].filter((f) => f.checkVisibility() && f.complete && f.naturalWidth > 0).length")
    wall.check(others == 7, "every other character keeps its still figure", others)
    wall.check(not h["paused"] and h["muted"] and h["loop"] and h["src"] == ("hephaestus-idle-1x.webm" if h["vid"][1] <= 292 * 1.25 else "hephaestus-idle.webm") and h["poster"] == "hephaestus-idle.webp"
               and not h["autoplay"] and h["preload"] == "none" and not h["figure"], "it plays muted and looping in the figure's place, started by play(), never autoplay", h)
    stand = json.loads((ROOT / "src/fleet/themes/kourai.json").read_text())["characters"]["am_michael"]["stand"]
    wall.check(h["over"] >= 48 and 6 <= h["past"] <= 16 and abs(h["vid"][0] / h["vid"][1] - stand[0]) < 0.01 and h["vid"][1] >= 172,
               "he stands over the card's top edge and past its left border within the gap between columns, at his stand's aspect", [h["over"], h["past"], h["vid"]])
    want = [stand[1] * h["vid"][0], stand[2] * h["vid"][1]]  # the waves ride the stand's head
    # Within the band's 2 px rule, as a still figure's waves are.
    wall.check(all(abs(a - b) <= 2.5 for a, b in zip(h["head"], want)), "the speaking waves sit on his head in the loop", [h["head"], want])
    # No box: a clear corner of the loop, over the wall above the card, is the wall's own colour. The wall is dark until
    # a light palette is chosen, so this half wears Paper.
    wear_scheme(page, "light")
    page.wait_for_function("getComputedStyle(document.documentElement).colorScheme === 'light'")
    page.wait_for_timeout(SETTLE_MS)
    box = page.evaluate("""() => { const v = document.querySelector('video.loop').getBoundingClientRect();
      return { x: Math.round(v.right - 6), y: Math.round(v.top + 4), far: 3 }; }""")
    near = lambda a, b: max(abs(p - q) for p, q in zip(a, b)) <= 6  # noqa: E731
    corner, wall_bg = pixel(page, box["x"], box["y"]), pixel(page, box["far"], box["y"])
    wall.check(near(corner, wall_bg) and sum(wall_bg) > 600, "light: no box around him, the light wall shows through", [corner, wall_bg])
    wear_scheme(page, "dark")
    # Past the loop point it keeps going: the clock wraps back and the video never stalls.
    seen = page.evaluate("""() => new Promise((done) => { const v = document.querySelector('video.loop'); let last = v.currentTime, wraps = 0, frames = 0;
      const step = () => { frames++; if (v.currentTime < last) wraps++; last = v.currentTime; if (performance.now() - t0 > 6000) done({ wraps, frames, paused: v.paused }); else v.requestVideoFrameCallback(step); };
      const t0 = performance.now(); v.requestVideoFrameCallback(step); })""")
    wall.check(seen["wraps"] >= 2 and not seen["paused"], "it loops on, twice in 6 s", seen)
    # A hidden page rests it on its first frame; shown, it plays again.
    page.evaluate("Object.defineProperty(document, 'hidden', { configurable: true, get: () => true }); document.dispatchEvent(new Event('visibilitychange'))")
    rest = page.evaluate(LOOPS)[0]
    page.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_function("!document.querySelector('video.loop').paused")
    wall.check(rest["paused"] and rest["t"] == 0, "a hidden window rests it on its first frame", rest)
    # Scrolled off screen, it rests.
    page.set_viewport_size({"width": 1920, "height": 180})  # two rows of cards: the first scrolls out
    page.evaluate("[...document.querySelectorAll('.card')].at(-1).scrollIntoView({ block: 'end' })")
    try:  # the observer hears of it in its own time; the check below says if it never does
        page.wait_for_function("document.querySelector('.card.has-loop video.loop').paused", timeout=3000)
    except PlaywrightTimeout:
        pass
    off = page.evaluate(LOOPS)[0]
    bottom = page.evaluate("document.querySelector('.card.has-loop video.loop').getBoundingClientRect().bottom")
    wall.check(bottom < 0 and off["paused"], "off screen it rests", [bottom, off])
    page.evaluate("document.querySelector('.card.has-loop').scrollIntoView({ block: 'end' })")
    page.wait_for_function("!document.querySelector('video.loop').paused")
    # Another theme takes the loop away.
    wear(page, "professions")
    page.wait_for_timeout(SETTLE_MS)
    gone = page.evaluate("[document.querySelectorAll('.card video').length, document.querySelectorAll('.card.has-loop').length]")
    wall.check(gone == [0, 0], "another theme has no loop", gone)
    page.close()
    # A slim card (a done or dim worker's) keeps its still figure, the loop at rest.
    page = comfortable(wall, 1920, 8)
    try:  # the observer hears of it in its own time; the check below says if it never does
        # Dressed again at each look: the demo's next beat paints the card as it was.
        page.wait_for_function("(() => { const c = document.querySelector('.card.has-loop'); c.classList.remove('orchestrator'); c.classList.add('slim', 'tone-done'); return c.querySelector('video.loop').paused; })()", timeout=3000)
    except PlaywrightTimeout:
        pass
    slim = page.evaluate(LOOPS)[0]
    wall.check(not slim["shown"] and slim["paused"] and slim["figure"] and slim["nameWhole"], "a slim card keeps its still figure; the loop rests", slim)
    page.close()
    # Not a straight cut anywhere: the decoded frames are clear along every edge but the foot.
    page = comfortable(wall, 1920, 8)
    page.wait_for_function("document.querySelector('video.loop')?.readyState >= 2")
    edges = page.evaluate("""async () => {
      const v = document.querySelector('video.loop'); v.pause();
      const c = Object.assign(document.createElement('canvas'), { width: v.videoWidth, height: v.videoHeight });
      const g = c.getContext('2d', { willReadFrequently: true }); const out = { top: 0, left: 0, right: 0, frames: 0 };
      for (let t = 0; t < v.duration; t += 0.125) {
        await new Promise((r) => { v.addEventListener('seeked', r, { once: true }); v.currentTime = t; });
        g.clearRect(0, 0, c.width, c.height); g.drawImage(v, 0, 0); out.frames++;
        const max = (x, y, w, h) => { const d = g.getImageData(x, y, w, h).data; let m = 0; for (let i = 3; i < d.length; i += 4) m = Math.max(m, d[i]); return m; };
        const b = Math.max(2, Math.round(c.width / 160)); // the outer 2 px of the 1x copy, 3 of the 2x
        out.top = Math.max(out.top, max(0, 0, c.width, b)); out.left = Math.max(out.left, max(0, 0, b, c.height));
        out.right = Math.max(out.right, max(c.width - b, 0, b, c.height));
      }
      return out; }""")
    # A straight cut is 255 there; the fades end near 0, less VP9's rounding of the alpha plane.
    wall.check(edges["frames"] >= 20 and max(edges["top"], edges["left"], edges["right"]) <= 64, "every edge but the foot fades out, in every frame", edges)
    # The nameplate reads over his smoke, and the pill stays clear of him, in every frame.
    text_reads(wall, page, lane=False)
    page.close()
    # With status lanes (the app's default layout), the lane's head above his card too.
    page = wall.browser.new_page(viewport={"width": 1920, "height": 500})  # too low to fill: the lanes keep their names
    page.add_init_script("try { localStorage.setItem('klepsydra.needs.layout', 'D'); } catch {}")
    no_orchestrator(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8")
    pick(page, "comfortable")
    page.wait_for_function("document.querySelector('video.loop')?.readyState >= 2")
    page.evaluate("document.querySelector('.card.has-loop').scrollIntoView({ block: 'center' })")
    text_reads(wall, page, lane=True)
    page.close()
    # A loop with no playable source (missing file, no codec) shows its poster and says so, once.
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000})
    watch(page)
    page.route("**/*-idle*.webm", lambda r: r.abort())
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=4")
    page.wait_for_function("document.querySelector('video.loop')?.dataset.broken !== undefined")
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(300)
    said = [x for x in page.seen["said"] if "idle loop did not play" in x]
    nosrc = page.evaluate(LOOPS)[0]
    wall.check(len(said) == 1 and "no playable source" in said[0] and nosrc["paused"], "no playable source: paused on its poster, said once", [said, nosrc["paused"]])
    page.close()
    # Dark scheme, on a 2x display: still no box, over the dark wall, from the sharper copy.
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000}, color_scheme="dark", device_scale_factor=2)
    watch(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=4")
    page.wait_for_function("document.querySelector('video.loop')?.currentTime > 0.2")
    box = page.evaluate("""() => { const v = document.querySelector('video.loop').getBoundingClientRect();
      return { x: Math.round(v.right - 6), y: Math.round(v.top + 4), far: 3 }; }""")
    corner, wall_bg = pixel(page, box["x"], box["y"]), pixel(page, box["far"], box["y"])
    wall.check(near(corner, wall_bg) and sum(wall_bg) < 150, "dark: no box around him, the dark wall shows through", [corner, wall_bg])
    src2x = page.evaluate(LOOPS)[0]["src"]
    wall.check(src2x == "hephaestus-idle.webm", "a 2x display plays the 2x copy, a 1x one the 1x copy", src2x)
    page.close()
    # One column, under 500 px and wider: he stands whole there too, the lane's name past him, the
    # waves on his head, the nameplate reading over his smoke and the pill clear of him.
    stand = json.loads((ROOT / "src/fleet/themes/kourai.json").read_text())["characters"]["am_michael"]["stand"]
    for width in (440, 600):
        page = wall.browser.new_page(viewport={"width": width, "height": 2400})  # his card wholly on screen, on a wall that scrolls
        page.add_init_script("try { localStorage.setItem('klepsydra.needs.layout', 'D'); } catch {}")
        no_orchestrator(page)
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=14")
        pick(page, "comfortable")
        page.wait_for_function("document.querySelector('video.loop') && !document.querySelector('.card.arriving')")
        page.wait_for_timeout(SETTLE_MS)
        n = page.evaluate(LOOPS)[0]
        geo = page.evaluate("""() => { const card = document.querySelector('.card.has-loop'); const top = card.getBoundingClientRect().top;
          const head = [...document.querySelectorAll('.lane-head')].find((h) => { const b = h.getBoundingClientRect().bottom; return b <= top + 1 && b > top - 120; });
          const look = card.querySelector('.look').getBoundingClientRect(); const v = card.querySelector('video.loop').getBoundingClientRect();
          const p = card.querySelector('.portrait').getBoundingClientRect();
          return { pad: head && parseFloat(getComputedStyle(head).paddingLeft), inCard: look.width, face: [p.left + p.width / 2 - v.left, p.top + p.height / 2 - v.top], vid: [v.width, v.height] }; }""")
        want = [stand[1] * geo["vid"][0], stand[2] * geo["vid"][1]]
        wall.check(n["shown"] and not n["figure"] and not n["paused"] and abs(geo["pad"] - geo["inCard"] - 8) < 0.5
                   and all(abs(a - b) <= 2.5 for a, b in zip(geo["face"], want)),
                   f"{width} px: the loop plays whole, the lane's name past it, the waves on his head", [n, geo, want])
        page.wait_for_function("document.querySelector('video.loop').readyState >= 2")
        page.evaluate("document.querySelector('.card.has-loop').scrollIntoView({ block: 'center' })")
        text_reads(wall, page, lane=True)
        page.close()
    # Compact: his figure, smaller, at the card's side.
    page = wall.open(1920, 1000, 16)
    pick(page, "compact")
    page.wait_for_timeout(SETTLE_MS)
    c = page.evaluate(LOOPS)[0]
    wall.check(c["shown"] and not c["paused"], "in Compact the orchestrator still moves (#968)", c)
    page.close()
    # Reduced motion: the poster, and nothing loaded.
    page = wall.browser.new_page(viewport={"width": 1920, "height": 500}, reduced_motion="reduce")
    watch(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8")
    pick(page, "comfortable")
    page.wait_for_timeout(SETTLE_MS + 1000)
    r = page.evaluate(LOOPS)[0]
    fetched = [u for u in page.seen["asked"] if u.endswith(".webm")]
    wall.check(r["shown"] and r["paused"] and r["ready"] == 0 and r["t"] == 0 and r["over"] >= 48 and not fetched,
               "reduced motion shows the still pose, already out of the frame, and loads no video", [r, fetched])
    page.close()


def arrival_once(wall):
    """A card arrives once: one that arrived while Compact showed does not
    replay its arrival when the wall turns Comfortable."""
    page = open_app(wall, keep=lambda s: s["status"] == "working" and s["face"] != "am_michael")
    pick(page, "compact")
    page.wait_for_timeout(SETTLE_MS)
    heph = next(s for s in page.snapshot_all if s["face"] == "am_michael")
    send(page, {"sessions": [heph] + page.snapshot["sessions"], "speaking": None})
    page.wait_for_timeout(400)
    came = page.evaluate("document.querySelectorAll('.card.arriving').length")
    page.wait_for_timeout(4200)
    pick(page, "comfortable")
    page.wait_for_timeout(SETTLE_MS)
    left = page.evaluate("document.querySelectorAll('.card.arriving').length")
    wall.check(came == 1 and left == 0, "an arrival seen in Compact does not replay on a switch to Comfortable", [came, left])
    page.close()


def slim_portrait_fits(wall):
    """A slim card (done, not started, silent, ended) in a theme with no
    figures keeps its portrait inside the 72 px band, clear of the repo line
    and the task."""
    probe = """() => [...document.querySelectorAll('.card:is(.tone-done,.dim):not(.has-figure)')].map((c) => {
      const R = (s) => c.querySelector(s).getBoundingClientRect();
      const p = R('.portrait'), h = R('header'), repo = R('.where'), task = R('header .task');
      return { name: c.querySelector('.name').textContent, below: Math.round(p.bottom - h.bottom), overRepo: p.bottom > repo.top, intoTask: Math.round(p.right - task.left) };
    })"""
    for theme in ("professions", "dicebear"):
        page = open_app(wall, 1920, 1000, theme=theme)
        pick(page, "comfortable")
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(probe)
        wall.check(got and all(g["below"] <= 0 and not g["overRepo"] and g["intoTask"] <= 0 for g in got),
                   f"{theme}: each slim card's portrait stays in its band, off the repo line and the task", got)
        # An arrival animates the portrait's transform: the slim scale must hold through it.
        page.evaluate("document.querySelector('.card:is(.tone-done,.dim):not(.has-figure)').classList.add('arriving')")
        mid = []
        for wait in (300, 600, 1100):
            page.wait_for_timeout(wait)
            mid.append(page.evaluate(probe)[0])
        wall.check(all(g["below"] <= 0 and not g["overRepo"] for g in mid), f"{theme}: it stays in the band while it arrives", mid)
        page.close()


def dialog_backdrop_only(wall):
    """In a short window only the backdrop closes the portrait, never a click
    inside the dialog beside the image."""
    page = wall.open(1280, 360, 4)
    pick(page, "comfortable")
    page.wait_for_timeout(SETTLE_MS)
    page.locator(OPENER).first.click()
    box = page.evaluate(
        "(() => { const d = document.getElementById('portrait').getBoundingClientRect(); const i = document.querySelector('#portrait .full:not([hidden])').getBoundingClientRect(); return [d.left, d.top, d.right, i.right, i.bottom]; })()"
    )
    inside = [(box[3] + box[2]) / 2, (box[1] + box[4]) / 2] if box[2] - box[3] > 4 else [box[0] + 4, box[1] + 4]
    page.mouse.click(*inside)
    still = page.evaluate("document.getElementById('portrait').open")
    wall.check(still, "a click inside the dialog keeps it open", box)
    page.close()


def compact_look_on_face(wall):
    """In Compact the portrait button covers the round face exactly; the orchestrator's, his moving figure."""
    page = wall.open(945, 1000, 8)
    off = page.evaluate(
        """() => [...document.querySelectorAll('.card')].filter((c) => !c.querySelector('.look').hidden).map((c) => {
          if (c.matches('.orchestrator.has-loop')) return c.querySelector('.look').getBoundingClientRect().width - c.querySelector('video.loop').getBoundingClientRect().width;
          const [l, f] = [c.querySelector('.look'), c.querySelector('.portrait')].map((e) => e.getBoundingClientRect());
          return Math.max(...['left', 'top', 'width', 'height'].map((k) => Math.abs(l[k] - f[k])));
        }).filter((d) => d > 0.5)"""
    )
    wall.check(not off, "the compact look button sits on the face", off)
    page.close()


# Each shown needs-you line: its two parts, whether each is cut, and whether it stays in its card.
ASKS = """() => [...document.querySelectorAll('.card .ask')].filter((a) => !a.hidden).map((ask) => {
  const [lead, keep] = ['.ask-lead', '.ask-keep'].map((s) => ask.querySelector(s));
  const [a, c, k, l] = [ask, ask.closest('.card'), keep, lead].map((e) => e.getBoundingClientRect());
  return {
    keep: keep.textContent,
    keepWhole: keep.scrollWidth <= keep.clientWidth,
    // Wrapped, the name breaks only after its own "_", "-" or ".": each piece between them on one line.
    piecesWhole: [...keep.childNodes].filter((n) => n.nodeType === 3).every((t) => { const r = document.createRange(); r.selectNodeContents(t); return new Set([...r.getClientRects()].map((q) => Math.round(q.top))).size <= 1; }),
    leadCut: lead.scrollWidth > lead.clientWidth,
    // An ellipsis draws only on a block box: a flex or inline lead clips mid-letter instead.
    ellipsis: [lead, keep].every((e) => getComputedStyle(e).textOverflow === 'ellipsis' && getComputedStyle(e).display === 'block'),
    allShown: (() => { const words = document.createRange(); words.selectNodeContents(ask.querySelector('.text')); return [...words.getClientRects()].every((q) => q.right <= Math.min(a.right, c.right) + 1 && q.bottom <= Math.min(a.bottom, c.bottom) + 1) && lead.scrollWidth <= lead.clientWidth; })(),
    leadWidth: Math.round(l.width),
    inside: a.right <= c.right + 0.5 && k.right <= a.right + 0.5 && ask.scrollWidth <= ask.clientWidth + 1,
    whole: ask.querySelector('.text[data-tip-whole]').textContent.startsWith('Waiting for you to approve mcp__'), // what its tooltip says when it is cut
    unfold: [...document.querySelectorAll('.unfold')].some((b) => b.checkVisibility()),
  };
})"""


def ask_keeps_the_tool_name(wall):
    """An MCP ask says all its words where the card has the lines; cut short, it loses its middle, not the tool's own
    name: at 1920 and 945, in either density, the lead takes the ellipsis and
    browser_run_code_unsafe shows whole after it, inside the card; the line's
    text, which its tooltip says, holds all of it. The desktop wall has no Full text.
    Comfortable, beside a figure, real tools' names of 23 to 31 characters stay
    whole (wrapping after their own "_", "-" or ".") at the narrowest card of
    every column count too: one column at 420 and 470, and the windows where a
    second, third and fourth column start (912, 1348, 1784)."""
    for width, cards in ((1920, 8), (945, 4)):
        for density in ("comfortable", "compact"):
            page = wall.open(width, 1000, cards, busy(cards))
            pick(page, density)
            page.wait_for_timeout(SETTLE_MS)
            asks = page.evaluate(ASKS)
            ok = len(asks) == cards and all(
                a["keep"] == "browser_run_code_unsafe" and a["keepWhole"] and (a["allShown"] or (a["leadCut"] and a["ellipsis"])) and a["inside"] and a["whole"] and not a["unfold"]
                for a in asks
            )
            wall.check(ok, f"an MCP ask keeps its tool's name, {density} at {width}", asks)
            page.close()
    names = {
        "browser_run_code_unsafe": "mcp__plugin_playwright_playwright__browser_run_code_unsafe",
        "browser_console_messages": "mcp__plugin_playwright_playwright__browser_console_messages",
        "apply_sensitive_thread_label": "mcp__claude_ai_Gmail__apply_sensitive_thread_label",
        "get-create-design-async-job": "mcp__claude_ai_Canva__get-create-design-async-job",
        "weave_get_model_run_output.v2": "mcp__claude_ai_Figma__weave_get_model_run_output.v2",
    }
    bad = []
    for width, cards in ((420, 4), (470, 4), (912, 4), (945, 4), (1348, 6), (1784, 8), (1920, 8)):
        for keep, tool in names.items():
            page = wall.open(width, 1000, cards, busy(cards, reason=f"approve {tool}"))
            pick(page, "comfortable")
            page.wait_for_timeout(SETTLE_MS)
            asks = page.evaluate(ASKS)
            if len(asks) != cards or not all(a["keep"] == keep and a["keepWhole"] and a["piecesWhole"] and a["inside"] and a["whole"] and (a["allShown"] or a["leadCut"]) for a in asks):
                bad.append((width, keep, [a for a in asks if not (a["keepWhole"] and a["piecesWhole"] and a["inside"])][:1]))
            page.close()
    wall.check(not bad, "beside a figure, each real tool's name stays whole at the narrowest card of every column count", bad)


def long_tool_stays_in_card(wall):
    """A needs-you line whose tool name alone is wider than the card stays
    inside it at either density. Compact, the name is cut too, and the lead
    keeps four characters before its ellipsis; comfortable, beside a figure, the
    name wraps whole after its own underscores, inside the card."""
    reason = "approve mcp__claude_ai_Gmail__apply_sensitive_message_label_and_then_some_more_words_without_breaks"
    for density in ("comfortable", "compact"):
        page = wall.open(945, 1000, 4, busy(4, reason=reason))
        pick(page, density)
        page.wait_for_timeout(SETTLE_MS)
        asks = page.evaluate(ASKS)
        cut = lambda a: a["leadCut"] and a["ellipsis"] and a["leadWidth"] >= 20  # noqa: E731
        ok = len(asks) == 4 and all(a["inside"] and (cut(a) or (density == "comfortable" and a["keepWhole"] and a["allShown"])) for a in asks) and (density == "compact" or all(a["keepWhole"] for a in asks[1:]))
        wall.check(ok, f"a long tool name stays in its {density} card", asks)
        page.close()


def dialog_caption_fits(wall):
    """In a short window the dialog's caption is never cut off: it fits or scrolls."""
    page = wall.open(1280, 300, 4)
    pick(page, "comfortable")
    page.wait_for_timeout(SETTLE_MS)
    cut = []
    for i in range(page.locator(OPENER).count()):
        page.locator(OPENER).nth(i).click()
        cut += page.evaluate(
            """() => {
          const d = document.getElementById('portrait');
          const r = d.getBoundingClientRect();
          const out = [];
          for (const el of d.querySelectorAll('.caption h2, .caption .epithet, .caption .voice, .caption .close')) {
            const e = el.getBoundingClientRect();
            if (e.right > r.right + 0.5 || el.scrollWidth > el.clientWidth + 1) out.push(el.textContent + ' wide');
          }
          if (getComputedStyle(d).overflowY !== 'auto' && d.scrollHeight > d.clientHeight) out.push('clipped below');
          return out;
        }"""
        )
        page.keyboard.press("Escape")
    wall.check(not cut, "the dialog caption fits or scrolls at 1280x300", cut)
    page.close()


def band_clear(wall):
    """At a card's top nothing covers the nameplate, and nothing but
    the figure (and its clipped aura) leaves the card's top edge, by no more
    than the figure's overshoot."""
    for width in (1920, 945):
        page = comfortable(wall, width, 16)
        bad = page.evaluate(
            """() => {
          const hit = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
          const shown = (el) => el && !el.hidden && getComputedStyle(el).display !== 'none' && el.getBoundingClientRect().height > 0;
          const out = [];
          for (const card of document.querySelectorAll('.card')) {
            const name = card.querySelector('.name').textContent;
            const c = card.getBoundingClientRect();
            const text = [...card.querySelectorAll('header .name, header .epithet, header .task')].filter(shown);
            // The portrait's waves reach 12/80 of it past its edge; the aura only clips them.
            const grow = (r, by) => ({ left: r.left - by, right: r.right + by, top: r.top - by, bottom: r.bottom + by });
            for (const el of ['.look', '.marks', '.portrait']) {
              const e = card.querySelector(el);
              if (!shown(e)) continue;
              const box = e.getBoundingClientRect();
              const r = el === '.portrait' ? grow(box, box.width * 12 / 80) : box;
              // His ring is cut out where his words are, which no box says: his_ring_is_seen reads its pixels there.
              const cut = el === '.portrait' && card.matches('.orchestrator.has-figure');
              for (const t of cut ? [] : text) if (hit(r, t.getBoundingClientRect())) out.push(`${name}: ${el} covers ${t.className}`);
              const top = el === '.portrait' && card.classList.contains('has-figure') ? card.querySelector('.aura').getBoundingClientRect().top : r.top;
              // The figure breaks the frame by its overshoot (#247): --fig less the band's height.
              const head = card.querySelector('header');
              const allow = card.matches('.has-stand:not(.slim)') ? Math.max(...[...card.querySelectorAll('.figure, video.loop')].map((e) => e.offsetWidth)) * 13 / 55 + 6 // --stand-over, and the waves' reach
                : Math.max(14.5, parseFloat(getComputedStyle(head).getPropertyValue('--fig')) - head.getBoundingClientRect().height + 2.5);
              if (top < c.top - allow) out.push(`${name}: ${el} ${(c.top - top).toFixed(1)} px over the top`);
            }
            const [n, pill] = [card.querySelector('.name'), card.querySelector('.pill')].map((e) => e.getBoundingClientRect());
            if (hit(n, pill)) out.push(`${name}: name under the pill`);
          }
          return out;
        }"""
        )
        wall.check(not bad, f"band clear at {width}", bad)
        page.close()
    page = wall.open(945, 1000, 16)
    shown = page.evaluate(
        "[...document.querySelectorAll('.marks, .stage, .card:not(.orchestrator) .epithet')].filter((e) => e.getBoundingClientRect().height > 0).length"
    )
    wall.check(shown == 0, "a compact card shows no band or plinth, and no epithet but the orchestrator's", shown)
    page.close()


# Split mode on a 1920x1080 screen leaves the wall about 945 to 958 px wide;
# maximised, 1920. Either way about 1000 px tall under the taskbar.
COMFORTABLE_FIT = [  # (width, height, cards, the columns and rows it may take); split, the orchestrator's row comes first (#951)
    (945, 1000, 3, {(2, 2)}),
    (958, 1000, 3, {(2, 2)}),
    (1920, 1000, 8, {(3, 3), (4, 2)}),  # the widest cards, unless their asks need the height
]


OTHER_REPOS = ["kourai-khryseai", "papers", "ajsoftworks", "talks", "techne", "claude-prefs", "keryx",
               "pharos", "sphragis", "ariadne", "ldqis", "agones", "askesis", "epistole"]
LONG = "Re-running the sweep over five seeds, then redrawing the bars with the median and range before the deck refresh picks them up. " * 2


def busy(n, shape="asking", reason="approve mcp__plugin_playwright_playwright__browser_run_code_unsafe"):
    """The demo's first `n` sessions, each as full as a live card gets outside
    a wrap-up: a long session name, worktree and branch, twelve other repos
    touched, a crew, a long prompt and reply, a ledger line with a blocked
    chip, and quiet ten minutes, so "updated" shows. `shape` "asking" waits
    on AJ to approve a long MCP tool; "error" ends on a long API error."""
    demo = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    at, ledger = demo["at"], demo["sessions"][0]["ledger"]
    states = {
        "asking": {"status": "needs_you", "reason": reason, "error": None},
        "error": {"status": "error", "reason": None, "error": "API Error: 529 overloaded_error, the request was retried three times and failed. " * 3},
    }
    sessions = []
    for s in demo["sessions"][:n]:
        sessions.append({
            **s,
            **states[shape],
            "quiet_since": None,
            "name": "A session name long enough to run past the nameplate",
            "status_at": at - 600,
            "updated_at": at - 600,
            "where": {**s["where"], "worktree": "comfortable-density-four-and-eight", "branch": "feat/comfortable-density-four-and-eight"},
            "touched": [{"repo": r, "at": at - 900} for r in OTHER_REPOS if r != s["where"]["repo"]][:12],
            "background": {"agents": 2, "shells": 1},
            "prompt": {"text": LONG, "at": at - 660},
            "reply": {"text": LONG, "at": at - 600},
            "ledger": {**(s.get("ledger") or ledger), "guardrail_rejects": 3},
        })
    return json.dumps({**demo, "sessions": sessions, "speaking": None})


FITS = """() => {
  const d = document.documentElement;
  const wall = document.getElementById('wall');
  const bar = document.querySelector('.bar').getBoundingClientRect();
  const cards = [...wall.querySelectorAll(':scope > .card')];
  const rows = [...new Set(cards.map((c) => Math.round(c.getBoundingClientRect().top)))].sort((a, b) => a - b);
  // Each figure breaks its card's top edge, and stays clear of the bar and of the row above.
  // An idle loop (#388) breaks it in the figure's place.
  const breakout = cards.filter((c) => c.classList.contains('has-figure') && !c.hasAttribute('data-spare')).map((c) => {
    const fig0 = [c.querySelector('video.loop'), c.querySelector('.figure')].find((e) => e?.checkVisibility());
    const [card, fig] = [c, fig0].map((e) => e.getBoundingClientRect());
    const above = cards.map((o) => o.getBoundingClientRect()).filter((o) => o.bottom <= card.top && o.left < card.right && card.left < o.right);
    const floor = Math.max(bar.bottom, ...above.map((o) => o.bottom));
    return { over: card.top - fig.top, clear: fig.top - floor };
  });
  return {
    density: wall.dataset.density,
    scrollHeight: d.scrollHeight,
    clientHeight: d.clientHeight,
    columns: getComputedStyle(wall).gridTemplateColumns.split(' ').length,
    rows: rows.length,
    cards: cards.map((c) => Math.round(c.getBoundingClientRect().height)),
    breakout: breakout.length ? [Math.min(...breakout.map((b) => b.over)), Math.min(...breakout.map((b) => b.clear))] : null,
    jump: [...new Set(cards.map((c) => c.querySelector('.jump')).map((b) => +(b.getBoundingClientRect().height / b.currentCSSZoom).toFixed(1)))], // the bar grows with its card
  };
}"""


# What the speaking waves change in the picture: from two screenshots, with them and without, the pixels in all and on his words.
RING_SEEN = """async ([on, off, [ox, oy]]) => {
  const pixels = async (b64) => {
    const img = await createImageBitmap(await (await fetch(`data:image/png;base64,${b64}`)).blob());
    const c = Object.assign(document.createElement('canvas'), { width: img.width, height: img.height }).getContext('2d', { willReadFrequently: true });
    c.drawImage(img, 0, 0);
    return c.getImageData(0, 0, img.width, img.height);
  };
  const [a, b] = [await pixels(on), await pixels(off)], card = document.querySelector('.card.orchestrator');
  const words = [...card.querySelectorAll('header .name, header .epithet, header .task, header .crest, .meta > *, .ask, .said .text, .wrapup')].filter((el) => el.checkVisibility()).map((el) => el.getBoundingClientRect());
  let [seen, over] = [0, 0];
  for (let i = 0; i < a.data.length; i += 4) {
    if (Math.max(...[0, 1, 2].map((k) => Math.abs(a.data[i + k] - b.data[i + k]))) <= 20) continue;
    seen++;
    const x = i / 4 % a.width + 0.5 + ox, y = Math.floor(i / 4 / a.width) + 0.5 + oy;
    if (words.some((w) => x > w.left && x < w.right && y > w.top && y < w.bottom)) over++;
  }
  const top = (q) => card.querySelector(q).getBoundingClientRect().top;
  return { seen, over, words: words.length, ring: card.querySelector('.portrait').getBoundingClientRect().width, cut: Math.max(0, top('.aura') - top('.waves')) };
}"""


def his_ring_is_seen(wall):
    """#1186: his picture is as tall as a worker's, and the ring that says he speaks stands round his head at any width, not
    behind it, and ends where his words begin: the still ring, and the waves at their loudest, which nothing cuts flat at the top."""
    now = int(time.time())
    forms = set()
    for width, height, cards, layout, face in (*((*w, "am_michael") for w in ((1920, 700, 12, "E"), (1920, 700, 12, "B"), (1000, 700, 12, "E"), (700, 700, 12, "E"), (420, 700, 12, "E"),
                                         (1920, 700, 3, "E"), (2560, 700, 3, "E"), (1920, 700, 6, "E"), (1920, 1000, 3, "E"), (1920, 1000, 7, "E"),
                                         (1000, 1000, 2, "E"), (700, 1000, 2, "E"), (1400, 900, 1, "E"), (2560, 1300, 4, "E"))),
                                               (1650, 700, 4, "E", "bf_emma"), (1000, 1000, 6, "E", "bf_emma")):  # Athena, her crest on the frame's edge
        snap = crowd(cards)
        snap["sessions"][0]["face"] = face
        snap["speaking"] = {"session_id": snap["sessions"][0]["session_id"], "envelope": [0.5] * 6000, "started_at": now, "ends_at": now + 300}
        page = app_wall(wall, width, height, snap, layout)
        pick(page, "comfortable")
        page.wait_for_timeout(SETTLE_MS)
        page.wait_for_function("document.querySelector('.card.orchestrator .waves circle')")
        page.evaluate("scrollTo(0, 0)")
        x, y, size, form = page.evaluate("(() => { const p = document.querySelector('.card.orchestrator .portrait').getBoundingClientRect(), w = document.getElementById('wall').dataset; return [p.left, p.top, p.width, w.placed === 'grown' ? w.first ?? 'side' : 'scrolls']; })()")
        forms.add(form)
        at = [max(0, math.floor(x - size * 0.2)), max(0, math.floor(y - size * 0.2))]
        clip = {"x": at[0], "y": at[1], "width": min(math.ceil(size * 1.45), width - at[0]), "height": min(math.ceil(size * 1.45), height - at[1])}
        where = f"{face} at {width}x{height}, {cards} cards, layout {layout}, {form}"

        def look(clip=clip, page=page, at=at):
            shots = []
            for shown in ("visible", "hidden"):
                page.evaluate("(v) => { document.querySelector('.card.orchestrator .waves').style.visibility = v; }", shown)
                shots.append(base64.b64encode(page.screenshot(clip=clip)).decode())
            return page.evaluate(RING_SEEN, [*shots, at])

        still = look()
        # The still ring is drawn 85 / 80 of the box across and 4 / 80 of it wide; his shoulders and head hide about half.
        whole = 3.1416 * still["ring"] * 85 / 80 * still["ring"] * 4 / 80
        wall.check(whole * 0.35 < still["seen"] < whole * 0.75 and still["words"] >= 2 and not still["over"], f"{where}: his ring is seen round his head, behind him, clear of his words", [still, round(whole)])
        page.evaluate("""async () => { const { waves } = await import('/src/fleet/speaking.js'), svg = document.querySelector('.card.orchestrator .waves');
          svg.replaceChildren(...waves(1, 1, 1250).map((w) => { const c = document.createElementNS('http://www.w3.org/2000/svg', 'circle'); for (const [k, v] of Object.entries({ cx: 40, cy: 40, r: w.r, stroke: w.color ?? '#ffc832', 'stroke-width': w.width, 'stroke-opacity': 1 })) c.setAttribute(k, v); return c; })); }""")
        loud = look()
        wall.check(loud["seen"] > still["seen"] and not loud["over"] and loud["cut"] <= 0.5, f"{where}: his loudest waves are whole at the top and end where his words begin", loud)
        page.close()
    wall.check(len(forms) >= 4, "every form he stands in was seen", sorted(forms))


def comfortable_fits(wall):
    """Comfortable holds the orchestrator's row and two workers in split mode and eight cards maximised
    (4x2) with no vertical scrollbar, the demo as it is and with every card
    full, all asking or all in error; Auto stays comfortable there. Each figure breaks
    the card's top edge cleanly: above it, yet clear of the bar and the row
    above. Open terminal is 24 to 28 px tall. Beside a figure a real tool's
    name too long for one line wraps whole (#388), a line taller: four such asks
    in split mode may not fit comfortable, and then Auto goes compact rather
    than leave the comfortable wall scrolling."""
    long = "approve mcp__claude_ai_Gmail__apply_sensitive_message_label"
    for width, height, cards in ((945, 1000, 4), (958, 1000, 4)):
        page = wall.open(width, height, cards, busy(cards, reason=long))
        pick(page, "auto")
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(STATE)
        wall.check(got["density"] == "compact" or not got["scrolls"],
                   f"{cards} cards asking for a long tool at {width}x{height}: Auto never leaves comfortable scrolling", got)
        page.close()
    def nobody_leads(body):  # no orchestrator running: every card is a worker's
        demo = json.loads(body or (ROOT / "scripts/fixtures/fleet-demo.json").read_text())
        return json.dumps({**demo, "sessions": [{**s, "orchestrator": False} for s in demo["sessions"]]})

    runs = [(*row, "", lambda body: body) for row in COMFORTABLE_FIT]
    runs += [(width, 1000, 4, {(2, 2)}, ", no orchestrator", nobody_leads) for width in (945, 958)]
    for width, height, cards, grids, who, led in runs:
        for fleet, body in (("demo", led(None)), ("asking", led(busy(cards))), ("error", led(busy(cards, "error")))):
            for density in ("comfortable", "auto"):
                page = wall.open(width, height, cards, body)
                pick(page, density)
                page.wait_for_timeout(SETTLE_MS)
                got = page.evaluate(FITS)
                over, clear = got["breakout"] or (0, 0)
                ok = (
                    got["density"] == "comfortable"
                    and got["scrollHeight"] <= got["clientHeight"]
                    and (got["columns"], got["rows"]) in grids
                    and over >= 4
                    and clear >= 4
                    and all(24 <= h <= 28 for h in got["jump"])  # the 24 px minimum (WCAG 2.2, 2.5.8), no taller than compact's
                )
                wall.check(ok, f"{cards} {fleet} cards fit {density} at {width}x{height}{who}", got)
                page.close()


# ---- Ending a session -------------------------------------------------------

TIMES = {"status_at", "active_at", "updated_at", "quiet_since", "at", "started_at", "ends_at", "until", "settled_at", "turn_at"}


def shifted(value, by):
    """The demo snapshot with its times moved up to now, as feed.js does in a browser."""
    if isinstance(value, list):
        return [shifted(v, by) for v in value]
    if not isinstance(value, dict):
        return value
    return {
        k: v + by if k in TIMES and isinstance(v, (int, float)) else shifted(v, by)
        for k, v in value.items()
    }


# Stands in for the Tauri runtime. In the app the wall's only feed is
# fleet_subscribe, which hands a Channel the snapshot (ipc.js `follow`); the
# queue file's queue_subscribe gets nothing; every other command is recorded
# in window.__calls and answers "ok", or nothing where the app says nothing of what worked (#1177).
TAURI_STUB = """
window.__calls = [];
window.__TAURI__ = { core: {
  Channel: class { },
  invoke: (cmd, args) => {
    if (cmd === 'fleet_subscribe') {
      window.__channel = args.onMessage;
      setTimeout(() => args.onMessage.onmessage(%s), 0);
      return Promise.resolve();
    }
    if (cmd === 'queue_subscribe') { window.__queue = args.onMessage; return Promise.resolve(); }
    if (cmd === 'needs_subscribe') { window.__needs = args.onMessage; return Promise.resolve(); }
    if (cmd === 'ci_subscribe') { window.__ci = args.onMessage; return Promise.resolve(); }
    if (cmd === 'health_subscribe') { window.__health = args.onMessage; return Promise.resolve(); }
    if (cmd === 'whatsnew_subscribe') { window.__whatsnew = args.onMessage; return Promise.resolve(); }
    if (cmd === 'split_subscribe') { window.__split = args.onMessage; return Promise.resolve(); }
    if (cmd === 'meter_subscribe') { window.__meter = args.onMessage; setTimeout(() => args.onMessage.onmessage(window.__meterShown ?? true), 0); return Promise.resolve(); }
    if (cmd === 'theme_subscribe') {
      window.__theme = args.onMessage;
      setTimeout(() => args.onMessage.onmessage(window.__savedTheme ?? 'kourai'), window.__themeDelay ?? 0);
      return Promise.resolve();
    }
    if (cmd === 'palette_subscribe') {
      window.__palette = args.onMessage;
      setTimeout(() => args.onMessage.onmessage(window.__savedPalette ?? null), 0);
      return Promise.resolve();
    }
    if (cmd === 'opacity_subscribe') {
      window.__opacity = args.onMessage;
      setTimeout(() => args.onMessage.onmessage(window.__savedOpacity ?? 80), 0);
      return Promise.resolve();
    }
    // A test's own answers by command (settings rows): a function gets the args, may reject.
    if (window.__answers && cmd in window.__answers) {
      window.__calls.push([cmd, args]);
      const a = window.__answers[cmd];
      return typeof a === 'function' ? Promise.resolve().then(() => a(args)) : Promise.resolve(a);
    }
    if (cmd === 'get_wall_density' || cmd === 'get_streams_density') return Promise.resolve('auto');
    if (cmd === 'get_needs_layout') return Promise.resolve(window.__layout ?? 'E');
    // The front end's log lines, apart from the actions.
    if (cmd === 'plugin:log|log') { (window.__logs ??= []).push(args); return Promise.resolve(); }
    if (cmd === 'agy_models') { window.__calls.push([cmd, args]); return window.__agy ? Promise.resolve(window.__agy) : Promise.reject(window.__agyError ?? 'agy (Antigravity CLI) was not found on PATH.'); }
    if (cmd === 'read_usage') { window.__calls.push([cmd, args]); return Promise.resolve(window.__usage ?? []); }
    if (cmd === 'engines_status') { window.__calls.push([cmd, args]); return Promise.resolve(window.__enginesHold).then(() => window.__engines ?? { claude: [], agy: false, copilot: false }); }
    if (cmd === 'launch_session' && window.__launchHold) { window.__calls.push([cmd, args]); return window.__launchHold; }
    if (cmd === 'new_session_prefs') { window.__calls.push([cmd, args]); return Promise.resolve(window.__nsprefs ?? { default: null, last: null }); }
    if (cmd === 'recover_fleet' && window.__recover) { window.__calls.push([cmd, args ?? null]); return window.__recover; }
    if (cmd === 'set_theme' && window.__setThemeFails) { window.__calls.push([cmd, args]); return Promise.reject(window.__setThemeFails); }
    if (window.__fails && window.__fails[cmd]) { window.__calls.push([cmd, args]); return Promise.reject(window.__fails[cmd]); }
    if (cmd === 'end_session' && window.__hold) { window.__calls.push([cmd, args]); return window.__hold; }
    window.__calls.push([cmd, args]);
    if (['jump_to_terminal', 'launch_session', 'set_split_mode'].includes(cmd)) return Promise.resolve('');
    if (['cancel_wrapup', 'clear_session', 'end_session', 'open_folder', 'open_github'].includes(cmd)) return Promise.resolve(null);
    if (cmd === 'start_wrapup') return Promise.resolve(window.__asked ?? []);
    if (cmd === 'reply_clip') return window.__clip ? Promise.resolve(window.__clip()) : Promise.reject('No reply to play.');
    return Promise.resolve('ok');
  },
} };
"""
ENDS = "window.__calls.filter(([c]) => c === 'end_session')"
# The wall's read-only queries on load; any other recorded call is an action.
QUERIES = ["agy_models", "read_usage", "engines_status", "new_session_prefs", "signins_check"]
ACTIONS = f"window.__calls.filter(([c]) => !c.startsWith('get_') && !c.endsWith('_subscribe') && !{json.dumps(QUERIES)}.includes(c))"
WORKING_CARD = ".card:has(.pill .label:text-is('working')):has(.menu:not([hidden]))"


NEEDS_MANY = "# Needs you\n\n## Today\n\n" + "".join(f"- 📋 **Ask {n}:** choose one of the two before the demo run goes on\n" for n in range(1, 25))
ON_WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36 Edg/152.0.0.0"

WINDOW_BAR = """() => { const bar = document.querySelector('.bar'), box = document.querySelector('.caption-buttons'), cap = box.getBoundingClientRect(), b = bar.getBoundingClientRect();
  const region = (e) => getComputedStyle(e).getPropertyValue('app-region') || getComputedStyle(e).getPropertyValue('-webkit-app-region');
  const parts = [...bar.querySelectorAll('button, a, .tally > *')].filter((e) => e.checkVisibility()).map((e) => ({ id: e.id || e.textContent.trim().slice(0, 16), press: e.matches('button, a'), region: region(e), r: e.getBoundingClientRect() }));
  // Rows are parts clear of one another, one under the next: what stands centred beside two rows is no third.
  let rows = 0, foot = -Infinity; for (const { r } of [...parts].sort((x, y) => x.r.bottom - y.r.bottom)) if (r.top >= foot - 2) { rows++; foot = r.bottom; }
  // What a press can hold the window by, along the middle of the strip: the bar is on top there, and Chromium's own sum, box after
  // box in the page's order whatever lies over what (LocalFrameView::CollectDraggableRegions), leaves it in the drag area.
  const drags = new Uint8Array(innerWidth);
  for (const e of document.querySelectorAll('body *')) { const m = region(e); if ((m !== 'drag' && m !== 'no-drag') || getComputedStyle(e).visibility !== 'visible') continue;
    for (const r of e.getClientRects()) if (r.top <= 16 && r.bottom > 16) drags.fill(m === 'drag' ? 1 : 0, Math.max(0, Math.round(r.left)), Math.max(0, Math.round(r.right))); }
  let free = 0; for (let x = 1; x < cap.left; x += 2) { const e = document.elementFromPoint(x, 16); if (e && region(e) === 'drag' && drags[x]) free += 2; }
  const over = (p) => p.r.right > cap.left && p.r.top < cap.bottom;
  return { rows, tall: Math.round(b.height), free, drags: drags.slice(0, cap.left).reduce((a, b) => a + b, 0), under: parts.filter(over).map((p) => p.id), out: parts.filter((p) => p.r.right > innerWidth || p.r.left < 0).map((p) => p.id),
    held: parts.filter((p) => p.press && p.region !== 'no-drag').map((p) => p.id), cap: [Math.round(innerWidth - cap.right), cap.top, cap.width, cap.height],
    named: [...box.children].map((e) => e.getAttribute('aria-label')), sideways: document.documentElement.scrollWidth > innerWidth }; }"""


def one_bar(wall):
    """#1051: the app on Windows has one bar, its own title bar. Its counts and buttons take one row
    from 1440 px and two at 960 and 1280, none of them lies under the window's buttons or takes the
    drag, and at every width part of the strip is free to move the window by. The page draws the
    window's buttons as caption.rs says they look."""
    plain = wall.browser.new_page
    wall.browser.new_page = lambda *a, **k: plain(*a, **{"user_agent": ON_WINDOWS, **k})
    try:
        for width in (420, 480, 600, 760, 960, 1080, 1280, 1359, 1360, 1440, 1920, 2560):
            page = open_app(wall, width, 1000, motion="reduce")
            page.wait_for_timeout(200)
            for view in ("agents", "day") if width >= 760 else ("agents",):
                if view == "day":
                    page.click("#day-pill")
                    page.wait_for_timeout(400)
                got = page.evaluate(WINDOW_BAR)
                most = 1 if width >= 1440 else 2 if width >= 960 else 9
                wall.check(got["rows"] <= most, f"{width}, {view}: the bar takes at most {most} rows", got)
                wall.check(not got["under"] and not got["out"] and not got["sideways"], f"{width}, {view}: nothing of the bar lies under the window's buttons or past the window", got)
                wall.check(got["free"] >= 60 and not got["held"], f"{width}, {view}: the window has a place to drag it by, and no control is one", [got["free"], got["held"]])
                tall = 46 if width >= 1360 else 32
                wall.check(got["cap"] == [0, 0, 138, tall] and got["named"] == ["Minimize", "Maximize", "Close"], f"{width}, {view}: the window's three buttons stand whole in the corner", [got["cap"], got["named"]])
            page.close()
        page = open_app(wall, 960, 700)
        placed = page.evaluate("window.__calls.filter(([c]) => c === 'caption_place').map(([, a]) => a)")
        wall.check(placed == [{"scale": 1, "height": 32, "right": 0}], "the app hears where the buttons are, once", placed)
        page.set_viewport_size({"width": 1500, "height": 700})
        page.wait_for_function("window.__calls.filter(([c]) => c === 'caption_place').length > 1")
        page.wait_for_timeout(200)  # and no more than once
        placed = page.evaluate("window.__calls.filter(([c]) => c === 'caption_place').map(([, a]) => a)")
        wall.check(placed[1:] == [{"scale": 1, "height": 46, "right": 0}], "and again as they grow with the bar", placed)
        page.evaluate("document.querySelector('[data-caption=close]').click()")
        pressed = page.evaluate("window.__calls.filter(([c]) => c === 'caption_press').map(([, a]) => a)")
        wall.check(pressed == [{"button": "close"}], "a screen reader's press on Close reaches the app", pressed)
        # The cards scroll under the bar, which stays and is solid once they do.
        page.set_viewport_size({"width": 700, "height": 360})  # too low for the cards, so the page scrolls
        page.wait_for_timeout(300)
        page.evaluate("scrollTo(0, 400)")
        page.wait_for_function("!getComputedStyle(document.querySelector('.bar')).backgroundColor.endsWith(', 0)')")  # drawn, however slow the machine
        stays = page.evaluate("""() => { const b = document.querySelector('.bar'), r = b.getBoundingClientRect(); const c = document.elementFromPoint(20, r.bottom - 2);
          return { y: scrollY, top: r.top, ground: getComputedStyle(b).backgroundColor, on: b.contains(c) || c === b }; }""")
        wall.check(stays["y"] > 100 and stays["top"] == 0 and stays["on"] and not stays["ground"].endswith(", 0)"), "the bar stays at the top as the cards scroll, and hides what passes under it", stays)
        page.close()
        # The bar is part of the page now, so Auto sizes the cards for what it leaves (#968).
        for width, height in ((960, 1000), (1280, 900), (1920, 1000)):
            page = app_wall(wall, width, height, crowd(1), "B")
            bad = []
            for n in (1, 5, 8, 12, 16):
                refill(page, crowd(n))
                got = page.evaluate(FITTED)
                if got["scrolls"] or got["cut"]:
                    bad.append((n, got["fit"], got["scrolls"], got["cut"]))
            wall.check(not bad, f"{width}x{height}: under the one bar 1 to 16 cards never scroll", bad)
            # A session opened from its card stays clear of the window's buttons.
            page.locator("#wall > .card .task").first.click()
            page.wait_for_selector("#portrait[open]")
            page.wait_for_timeout(300)
            clear = page.evaluate("() => { const v = document.getElementById('portrait').getBoundingClientRect(), c = document.querySelector('.caption-buttons').getBoundingClientRect(); return [v.top >= c.bottom || v.right <= c.left, v.top, v.bottom <= innerHeight]; }")
            wall.check(clear[0] and clear[2], f"{width}x{height}: an open session keeps clear of the window's buttons", clear)
            page.close()
        # Needs you as a page of its own passes under the bar, and the window still moves by all of it.
        for width in (620, 960, 1280, 1920):
            page = open_app(wall, width, 700, motion="reduce", init="window.__layout = 'B';")
            page.evaluate("(text) => window.__needs.onmessage({ path: 'C:/demo/needs-you.md', text, problem: null })", NEEDS_MANY)
            page.click("#needs-pill" if width > 640 else ".phone-tabs [data-view=needs]")
            page.wait_for_selector("#needs-room:not([hidden]) .ny-row")
            page.wait_for_timeout(200)
            top = page.evaluate(WINDOW_BAR)["free"]
            page.evaluate("scrollTo(0, 300)")
            page.wait_for_timeout(200)
            under = page.evaluate(WINDOW_BAR)["free"]
            wall.check(page.evaluate("scrollY") >= 200 and top >= 60 and under == top, f"{width}: with Needs you scrolled under it the bar moves the window as before", [page.evaluate("scrollY"), top, under])
            page.close()
        # A docked drawer stands under the bar, whose buttons keep their places; a full one leaves nothing of the bar.
        page = open_app(wall, 1440, 900, motion="reduce")
        page.evaluate("(text) => window.__needs.onmessage({ path: 'C:/demo/needs-you.md', text, problem: null })", NEEDS_MANY)
        places = "[...document.querySelectorAll('.bar button')].filter((e) => e.checkVisibility()).map((e) => { const r = e.getBoundingClientRect(); return [e.id, Math.round(r.left), Math.round(r.top)]; })"
        before = page.evaluate(places)
        page.click("#needs-pill")
        page.wait_for_selector("body.side-docked")
        page.wait_for_timeout(300)
        got = page.evaluate("document.getElementById('needs').getBoundingClientRect().top - document.querySelector('.bar').getBoundingClientRect().bottom")
        wall.check(len(before) > 5 and page.evaluate(places) == before and abs(got) <= 1, "a docked drawer stands right under the bar and moves none of its buttons", [before, page.evaluate(places), got])
        for width in (1440, 1000):
            page.set_viewport_size({"width": width, "height": 300})  # too low for the cards, so the page scrolls
            page.wait_for_timeout(300)
            page.evaluate("scrollTo(0, 85)")
            page.evaluate("document.querySelector('#needs .side-expand').click()")
            page.wait_for_function("(document.getElementById('needs').dataset.snap ?? document.getElementById('needs').dataset.mode) === 'full'")
            page.wait_for_timeout(300)
            got = page.evaluate("""() => { const cap = document.querySelector('.caption-buttons').getBoundingClientRect(), room = document.getElementById('needs').getBoundingClientRect();
              return { bar: [...document.querySelectorAll('.bar button')].filter((e) => e.checkVisibility({ visibilityProperty: true })).length, seen: [innerWidth > 1300 || scrollY > 50, getComputedStyle(document.querySelector('.caption-grip')).backgroundColor === getComputedStyle(document.body).backgroundColor, getComputedStyle(document.getElementById('needs'), '::backdrop').backgroundColor], top: room.top - cap.bottom, left: room.left, right: innerWidth - room.right }; }""")
            drags = page.evaluate(WINDOW_BAR)["drags"]
            wall.check(got == {"bar": 0, "seen": [True, True, "rgba(0, 0, 0, 0)"], "top": 0, "left": 0, "right": 0} and drags >= width - 138 - 4, f"{width}: a full panel covers all but the buttons' strip, which stays lit and moves the window", [got, drags])
            shut = page.evaluate("() => { const r = document.getElementById('needs'); r.dataset.snap = 'shut'; const seen = document.getElementById('needs-pill').checkVisibility({ visibilityProperty: true }); delete r.dataset.snap; return seen; }")
            wall.check(shut, f"{width}: the bar is there again as the panel's edge is dragged shut", shut)
            page.evaluate("document.querySelector('#needs .side-expand').click()")
            page.wait_for_timeout(300)
            back = page.locator("#needs-pill").is_visible()
            wall.check(back, f"{width}: and the bar is back when the panel is not full", back)
        # A full drawer on a window made as narrow as a phone is a page like any other there: the bar stays, and it starts right under it.
        page.evaluate("document.querySelector('#needs .side-expand').click()")
        page.set_viewport_size({"width": 620, "height": 700})
        page.evaluate("scrollTo(0, 0)")
        page.wait_for_timeout(300)
        gap = page.evaluate("[document.getElementById('needs').open, document.getElementById('needs-room').getBoundingClientRect().top - document.querySelector('.bar').getBoundingClientRect().bottom, getComputedStyle(document.querySelector('.bar')).visibility]")
        wall.check(gap[0] is False and abs(gap[1]) <= 1 and gap[2] == "visible", "620: a full Needs you is a page right under the bar", gap)
        page.close()
        # The Ledger, docked, full and over a narrow wall: its own list scrolled takes nothing from what moves the window.
        for width in (1440, 1000):
            page = open_app(wall, width, 900, motion="reduce")
            press_ledger(page)
            page.wait_for_selector("#ledger[open]")
            for size in ("as opened", "full"):
                if size == "full":
                    page.evaluate("document.querySelector('#ledger .side-expand').click()")
                    page.wait_for_function("document.getElementById('ledger').dataset.mode === 'full'")
                page.evaluate("""() => { const b = document.querySelector('#ledger .side-body'); if (!document.getElementById('tall')) { const t = document.createElement('div'); t.id = 'tall'; t.innerHTML = '<p>a line</p>'.repeat(200); b.append(t); } b.scrollTop = 0; }""")
                page.wait_for_timeout(300)
                top = page.evaluate(WINDOW_BAR)["drags"]
                page.evaluate("document.querySelector('#ledger .side-body').scrollTop = 400")
                page.wait_for_timeout(200)
                got = page.evaluate("[document.querySelector('#ledger .side-body').scrollTop, getComputedStyle(document.querySelector('.bar')).visibility]")
                under = page.evaluate(WINDOW_BAR)["drags"]
                wall.check(got[0] == 400 and under == top >= (width - 142 if size == "full" else 60), f"{width}: the Ledger {size}, scrolled, leaves the window its strip", [got, top, under])
                wall.check(got[1] == ("hidden" if size == "full" else "visible"), f"{width}: the bar beside the Ledger {size}", got)
            page.evaluate("document.querySelector('#ledger .side-expand').click()")
            page.wait_for_timeout(200)
            back = page.evaluate("getComputedStyle(document.querySelector('.bar')).visibility")
            wall.check(back == "visible", f"{width}: the bar is back when the Ledger is not full", back)
            page.close()
    finally:
        wall.browser.new_page = plain
    beside_a_scrollbar(wall)
    # Anywhere else the page draws no window buttons.
    page = open_app(wall, 1280, 800)
    off = page.evaluate("[document.documentElement.classList.contains('own-bar'), document.querySelector('.caption-buttons').checkVisibility(), document.querySelector('.caption-grip').checkVisibility()]")
    wall.check(off == [False, False, False], "off Windows the window keeps the system's title bar", off)
    page.close()


def beside_a_scrollbar(wall):
    """#1051 with the scrollbars Windows shows, which a headless browser hides: the app hears where the
    buttons are beside one, and nothing that is pointed at, tabbed to or stuck lies behind the bar."""
    seen = wall.browser.browser_type.launch(executable_path=os.environ.get("KLEPSYDRA_CHROME") or None, ignore_default_args=["--hide-scrollbars"])
    beside = Wall(seen, wall.port)
    plain = seen.new_page

    def on_windows(*args, **kwargs):
        page = plain(*args, **{"user_agent": ON_WINDOWS, **kwargs})
        page.add_init_script("window.__layout ??= 'E';")
        return page

    seen.new_page = on_windows
    told = """() => { const { right, height } = window.__calls.filter(([c]) => c === 'caption_place').at(-1)[1], b = document.querySelector('.caption-buttons').getBoundingClientRect();
      return { told: right, drawn: innerWidth - b.right, tall: [height, b.height], bar: innerWidth - document.documentElement.clientWidth }; }"""
    try:
        for width, low in ((700, 420), (1280, 420), (1920, 260)):  # low enough that even the smallest cards scroll
            page = open_app(beside, width, low, motion="reduce")
            page.wait_for_timeout(300)
            got = page.evaluate(told)
            wall.check(got["bar"] > 8 and got["told"] == got["drawn"] == got["bar"] and got["tall"][0] == got["tall"][1], f"{width}: beside a scrollbar the app hears where the buttons are", got)
            page.set_viewport_size({"width": width, "height": 6000})
            page.wait_for_timeout(300)
            got = page.evaluate(told)
            wall.check(got["bar"] == got["told"] == got["drawn"] == 0, f"{width}: and again as the scrollbar goes", got)
            # Tabbed back to from below, a card's control stops under the bar.
            page.set_viewport_size({"width": width, "height": low})
            page.wait_for_timeout(200)
            hid = page.evaluate("""async () => { const out = [], all = [...document.querySelectorAll('#wall > .card button')].filter((e) => e.checkVisibility()).reverse();
              for (const e of all) { e.focus(); await new Promise(requestAnimationFrame); const r = e.getBoundingClientRect(), foot = document.querySelector('.bar').getBoundingClientRect().bottom; if (r.top < foot - 1) out.push([e.textContent.trim().slice(0, 20), Math.round(r.top), Math.round(foot)]); }
              return [all.length, out]; }""")
            wall.check(hid[0] > 3 and not hid[1], f"{width}: nothing tabbed to lies behind the bar", hid)
            page.close()
        for width, height in ((820, 900), (1280, 900), (1920, 1000)):
            page = open_app(beside, width, height, motion="reduce")
            page.evaluate("location.hash = '#settings'")
            page.wait_for_selector(".set-stage", state="visible")
            page.wait_for_timeout(400)
            got = page.evaluate(told)
            wall.check(got["bar"] > 8 and got["told"] == got["drawn"] == got["bar"], f"{width}: in Settings too the app hears where the buttons are", got)
            page.evaluate("scrollTo(0, 900)")
            page.wait_for_timeout(300)
            stuck = page.evaluate("[document.querySelector('.set-stage'), document.querySelector('.settings-nav')].map((e) => e.getBoundingClientRect()).map((r) => [r.top, r.bottom])")
            wall.check(stuck[0][0] >= stuck[1][1] - 5, f"{width}: the preview stays clear of the section tabs", stuck)
            page.close()
        # A menu that opens upward lies over the bar, and its first row takes the press.
        page = open_app(beside, 1280, 420, motion="reduce")
        page.evaluate("() => { const m = document.getElementById('session-menu'); m.hidden = false; m.querySelectorAll('button').forEach((b) => (b.hidden = false)); Object.assign(m.style, { left: '300px', top: '20px' }); }")
        over = page.evaluate("() => { const b = [...document.querySelectorAll('#session-menu button')].find((e) => e.checkVisibility()), r = b.getBoundingClientRect(); return [document.elementFromPoint(r.left + 9, r.top + 9) === b, r.top, document.querySelector('.bar').getBoundingClientRect().bottom]; }")
        wall.check(over[0] and over[1] < over[2], "a card's menu lies over the bar", over)
        page.close()
    finally:
        seen.close()


def open_app(wall, width=1920, height=1000, keep=None, motion="no-preference", theme=None, init=None, before=None, scale=1, scheme="light", path="src/wall.html", touch=False):
    """The demo wall as the app would feed it, with invokes recorded; `keep`
    picks which demo sessions the snapshot carries, `theme` the saved theme."""
    import time

    fixture = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    at = fixture.pop("at")
    snapshot = shifted(fixture, int(time.time()) - at)
    if keep is not None:
        snapshot["sessions"] = [s for s in snapshot["sessions"] if keep(s)]
        snapshot["speaking"] = None
    page = wall.browser.new_page(
        viewport={"width": width, "height": height}, reduced_motion=motion, device_scale_factor=scale, color_scheme=scheme, has_touch=touch
    )
    if scheme == "light":
        page.add_init_script("window.__savedPalette ??= 'paper';")
    page.snapshot = snapshot
    page.snapshot_all = shifted(json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text()), int(time.time()) - at)["sessions"]
    watch(page)
    page.add_init_script(TAURI_STUB % json.dumps(snapshot))
    if theme is not None:
        page.add_init_script(f"window.__savedTheme = {json.dumps(theme)};")
    if init is not None:
        page.add_init_script(init)
    if before is not None:
        before(page)
    page.goto(f"http://127.0.0.1:{wall.port}/{path}")
    if snapshot["sessions"] and keep is None:
        painted(page, "document.querySelectorAll('#wall > .card').length > 0")
    else:
        painted(page, "window.__channel !== undefined")
    page.wait_for_timeout(SETTLE_MS)
    return page


EMPTY = """() => {
  const empty = document.getElementById('empty');
  const box = (sel) => {
    const el = document.querySelector(sel);
    if (!el || !el.checkVisibility()) return null;
    const r = el.getBoundingClientRect();
    return [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)];
  };
  return {
    empty: empty.checkVisibility(),
    wall: document.getElementById('wall').checkVisibility(),
    start: box('#start-session') && document.getElementById('start-session').textContent,
    clear: box('#clear-ended') && document.getElementById('clear-ended').textContent,
    keeper: box('.keeper'),
    title: box('#empty-title'),
    button: box('#start-session'),
    scrolls: document.documentElement.scrollHeight > innerHeight,
    wide: document.documentElement.scrollWidth > innerWidth,
    alt: document.querySelector('.keeper').getAttribute('alt'),
    animation: getComputedStyle(empty).animationName,
  };
}"""


def inside(box, width, height):
    return box is not None and box[0] >= 0 and box[1] >= 0 and box[2] <= width and box[3] <= height


def send(page, snapshot):
    page.evaluate("(s) => window.__channel.onmessage(s)", snapshot)
    drawn(page)
    page.wait_for_timeout(SETTLE_MS)


def empty_state(wall):
    """No sessions: Hesychia, the title and Ignite the forge in place of the
    wall, in view and unscrolled at 1920x1000 and 945x1000; the button runs
    fleet recover and + New session a launch (#626); the fade is off under
    reduced motion."""
    for width, height in ((1920, 1000), (945, 1000)):
        page = open_app(wall, width, height, keep=lambda s: False)
        got = page.evaluate(EMPTY)
        laid_out = all(inside(got[k], width, height) for k in ("keeper", "title", "button"))
        wall.check(
            got["empty"] and not got["wall"] and laid_out and not got["scrolls"] and not got["wide"],
            f"the empty state stands in the wall's place, in view at {width}x{height}",
            got,
        )
        if width == 1920:
            wall.check(
                got["start"] == IGNITE and got["clear"] is None and got["alt"] == "",
                "it offers to ignite the forge and nothing to clear, and its portrait is decoration",
                [got["start"], got["clear"], got["alt"]],
            )
            wall.check(got["animation"] == "empty-fade", "it fades in", got["animation"])
            shot = os.environ.get("KLEPSYDRA_EMPTY_SHOT")
            if shot:
                page.wait_for_timeout(500)
                page.screenshot(path=shot)
            page.evaluate("window.__recover = Promise.resolve('would start: orchestrator (no Heph on record)')")
            page.locator("#start-session").click()
            page.wait_for_timeout(200)
            lit = [page.evaluate(ACTIONS), page.locator("#room-toast .rt-text").all_inner_texts()]
            wall.check(
                lit == [[["recover_fleet", None]], ["The forge is lit: Heph starts fresh."]],
                "Ignite the forge runs fleet recover once and nothing else, and its note says what it does",
                lit,
            )
            page.locator("#new-session").click()
            page.wait_for_timeout(200)
            sent = [page.evaluate(ACTIONS)[1:], page.locator("#room-toast .rt-text").all_inner_texts()]
            wall.check(sent == [[["launch_session", {}]], []], "+ New session sends one launch, and one that worked leaves no message, nor Ignite's", sent)
        page.close()
    page = open_app(wall, keep=lambda s: False, motion="reduce")
    got = page.evaluate(EMPTY)
    wall.check(got["empty"] and got["animation"] == "none", "no fade under reduced motion", got["animation"])
    page.close()


IGNITE = "Ignite the forge"


def long_folder_fits(wall):
    """In a narrow window and at half a screen the start button and the clear link stay inside its width and the
    page never scrolls sideways. (The button named the launch folder, long ones too, until #626.)"""
    for width, height in ((420, 320), (945, 1000)):
        page = open_app(wall, width, height, keep=lambda s: s["status"] == "ended")
        got = page.evaluate(EMPTY)
        link = page.evaluate("(() => { const r = document.getElementById('clear-ended').getBoundingClientRect(); return [Math.round(r.left), Math.round(r.right)]; })()")
        row = page.evaluate("Math.round(document.querySelector('.empty-actions').getBoundingClientRect().width)")
        fits = not got["wide"] and got["button"] and got["button"][0] >= 0 and got["button"][2] <= width and 0 <= link[0] < link[1] <= width
        wall.check(
            fits and got["start"] == IGNITE,
            f"at {width}x{height}: Start and Clear inside the window's width, no sideways scroll",
            {"start": got["start"], "button": got["button"], "link": link, "row": row, "wide": got["wide"]},
        )
        page.close()


def reveal_density(wall):
    """Ended cards that arrive behind the empty state are laid out once they
    show: a focus request for the last of twenty (too many for the
    comfortable wall, its slim rows close since #877) finds the wall compact,
    the card in view and focused, and no card left to arrive."""
    page = open_app(wall, keep=lambda s: False)
    import time

    fixture = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    at = fixture.pop("at")
    one = next(s for s in shifted(fixture, int(time.time()) - at)["sessions"] if s["status"] == "ended")
    rows = [{**one, "session_id": f"demo-ended-{i}"} for i in range(20)]
    send(page, {"sessions": rows, "speaking": None})
    behind = page.evaluate("[document.getElementById('wall').hidden, document.querySelectorAll('#wall .arriving').length]")
    target = rows[-1]["session_id"]
    # Auto measures as the wall shows, before the card is scrolled to, not a frame later.
    at_once = page.evaluate(
        "(id) => { window.__channel.onmessage({focus: id}); return document.getElementById('wall').dataset.density; }", target
    )
    page.wait_for_timeout(SETTLE_MS * 2)
    got = page.evaluate(
        """(id) => { const el = document.querySelector(`.card[data-key="${id}"]`); const r = el.getBoundingClientRect();
        return {density: document.getElementById('wall').dataset.density, scrolls: document.documentElement.scrollHeight > innerHeight,
          inView: r.top >= 0 && r.bottom <= innerHeight, focus: document.activeElement.dataset.key ?? null,
          arriving: document.querySelectorAll('#wall .arriving').length}; }""",
        target,
    )
    wall.check(
        behind == [True, 0] and at_once == "compact" and got == {"density": "compact", "scrolls": False, "inView": True, "focus": target, "arriving": 0},
        "twenty ended cards shown by a focus request: compact, in view, focused, none arriving",
        [behind, at_once, got],
    )
    page.close()


def separate_notes(wall):
    """Start and the clear link each answer in their own note."""
    page = open_app(wall, keep=lambda s: s["status"] == "ended")
    page.evaluate(
        """() => { const inv = window.__TAURI__.core.invoke; window.__TAURI__.core.invoke = (c, a) => {
          if (c === 'recover_fleet') return new Promise((r, j) => setTimeout(() => j('no distro'), 300));
          if (c === 'clear_session') return Promise.reject('running again');
          return inv(c, a); }; }"""
    )
    page.locator("#start-session").click()
    page.locator("#clear-ended").click()
    page.wait_for_timeout(500)
    got = page.evaluate("[document.querySelector('#room-toast .rt-text')?.textContent ?? '', document.getElementById('clear-note').textContent]")
    wall.check(got == ["no distro", "1 of 1 not cleared: running again"], "Start's note and the clear link's note stay apart", got)
    page.close()


def launch_note_outlives_empty_state(wall):
    """A launch's answer shows where it stays in view once the empty state gives way."""
    page = open_app(wall, keep=lambda s: False)
    page.evaluate(
        """() => { const inv = window.__TAURI__.core.invoke; window.__TAURI__.core.invoke = (c, a) => {
          if (c === 'recover_fleet') return new Promise((r, j) => { window.__fail = j; });
          return inv(c, a); }; }"""
    )
    page.locator("#start-session").click()
    working = next(s for s in page.snapshot_all if s["status"] == "working")
    send(page, {"sessions": [working], "speaking": None})
    page.evaluate("window.__fail('The terminal tab has not attached yet.')")
    page.wait_for_timeout(200)
    got = page.evaluate(
        "[document.getElementById('empty').checkVisibility(), [...document.querySelectorAll('#room-toast .rt-item[role=alert] .rt-text')].map((n) => n.textContent)]"
    )
    wall.check(got == [False, ["The terminal tab has not attached yet."]], "a late launch error shows after the empty state gives way", got)
    page.close()


def one_launch_at_a_time(wall):
    """While one start button's launch runs, the other is off and sends nothing, whichever was first."""
    for first, second in (("start-session", "new-session"), ("new-session", "start-session")):
        page = open_app(wall, keep=lambda s: False)
        page.evaluate(
            """() => { const inv = window.__TAURI__.core.invoke; window.__TAURI__.core.invoke = (c, a) => {
              if (c === 'launch_session' || c === 'recover_fleet') { window.__calls.push([c, a ?? null]); return new Promise((r) => { window.__done = r; }); }
              return inv(c, a); }; }"""
        )
        off = f"document.getElementById('{second}').getAttribute('aria-disabled')"
        page.locator(f"#{first}").click()
        page.wait_for_timeout(100)
        held = page.evaluate(off)
        page.locator(f"#{second}").click(force=True)
        page.wait_for_timeout(100)
        sent = len(calls(page, "launch_session")) + len(calls(page, "recover_fleet"))
        page.evaluate("window.__done('ok')")
        page.wait_for_timeout(100)
        back = page.evaluate(off)
        wall.check([held, sent, back] == ["true", 1, None], f"one launch at a time across both start buttons, {first} first", [held, sent, back])
        page.close()


def cleared_link_waits(wall):
    """After a clear succeeds the link stays away until the snapshot drops the cards."""
    page = open_app(wall, keep=lambda s: s["status"] == "ended")
    page.locator("#clear-ended").click()
    page.wait_for_timeout(200)
    got = page.evaluate("document.getElementById('clear-ended').checkVisibility()")
    send(page, {"sessions": [], "speaking": None})
    after = page.evaluate("[document.getElementById('clear-ended').checkVisibility(), document.getElementById('empty').checkVisibility()]")
    wall.check([got, after] == [False, [False, True]], "a cleared link stays off until its cards leave", [got, after])
    page.close()


def stale_focus_never_reveals(wall):
    """A focus request for a card not drawn waits one snapshot; later it cannot reveal ended cards."""
    page = open_app(wall, keep=lambda s: s["status"] == "working")
    ghost = next(s for s in page.snapshot_all if s["status"] == "ended")
    page.evaluate("(id) => window.__channel.onmessage({focus: id})", ghost["session_id"])
    send(page, page.snapshot)
    send(page, {"sessions": [ghost], "speaking": None})
    got = page.evaluate("[document.getElementById('empty').checkVisibility(), document.querySelectorAll('#wall > .card').length]")
    wall.check(got == [True, 0], "a stale focus request leaves the quiet wall alone", got)
    page.close()


# The views that open over the cards on the PC (the other menus and popovers match the same selector, dom.js OVERLAYS), and how: a click made in the page, since a slide under way takes the pointer's.
OVER_THE_CARDS = {
    "a session": "document.querySelector('#wall > .card:not(.orchestrator) .task').click()",
    "Needs you": "document.getElementById('needs-pill').click()",
    "the ledger": "document.getElementById('ledger-open').click()",
    "Open work": "document.getElementById('work-open').click()",
    "What's new": "document.getElementById('whatsnew-open').click()",
    "a card's menu": "document.querySelector('#wall > .card:not(.orchestrator) .menu').click()",
    "the end question": "document.querySelector('#wall > .card:not(.orchestrator) .menu').click(); [...document.querySelectorAll('#session-menu [role=menuitem]')].find((b) => b.textContent.startsWith('End')).click()",
    "the keyboard sheet": "document.body.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true }))",
    "the settings": "document.getElementById('settings-open').click()",
}
# The transition stands still halfway, so a picture shows what a person sees for a moment.
HELD_SLIDE = """window.__slides = 0; window.__groups = []; { const start = Document.prototype.startViewTransition;
  Document.prototype.startViewTransition = function (f) { window.__slides++; const t = start.call(this, f);
    t.ready.then(() => { const all = document.getAnimations().filter((a) => /view-transition/.test(a.effect.pseudoElement ?? ''));
      window.__groups = [...new Set(all.map((a) => /\\((.*)\\)/.exec(a.effect.pseudoElement)[1]))];
      for (const a of all) { a.pause(); a.currentTime = 120; } }, () => {});
    return t; }; }
  window.__moving = false; window.__answers = { ...window.__answers, get_character_motion: false };"""
OVER_NOW = "document.querySelector(\"dialog[open]:modal, [role='menu']:not([hidden]), .settings-view:not([hidden])\")"
# How many of two pictures' pixels differ, of how many.
PIXELS_APART = """async (urls) => { const [a, b] = await Promise.all(urls.map(async (u) => { const i = new Image(); i.src = 'data:image/png;base64,' + u; await i.decode();
  const c = new OffscreenCanvas(i.width, i.height).getContext('2d'); c.drawImage(i, 0, 0); return c.getImageData(0, 0, i.width, i.height).data; }));
  let n = 0; for (let k = 0; k < a.length; k += 4) if (Math.abs(a[k] - b[k]) + Math.abs(a[k + 1] - b[k + 1]) + Math.abs(a[k + 2] - b[k + 2]) > 24) n++;
  return [n, a.length / 4]; }"""


def views_stay_on_top(wall):
    """#1190: a slide is painted over the whole page, open dialogs included. With a view open the cards change places behind
    it with none, and the view's own pixels stay as they are; a view that opens during a slide ends it; with nothing open the
    cards slide. A new palette fades the page as one picture, never the cards over the settings."""
    def fed(width=1000):
        page = open_app(wall, width, 900, scheme="dark", init=HELD_SLIDE, keep=lambda s: s["status"] == "working")
        page.wait_for_function("document.querySelectorAll('#wall > .card').length > 4")
        page.evaluate("(v) => window.__whatsnew.onmessage(v)", json.loads((ROOT / "scripts/fixtures/whatsnew-demo.json").read_text()))
        laid(page)
        return page

    def tell(page, ss):
        page.evaluate("(s) => window.__channel.onmessage({ sessions: s, speaking: null })", ss)
        # A slide draws its cards a frame or two on, and stands still once it is ready.
        page.wait_for_function("(n) => document.querySelectorAll('#wall > .card').length === n", arg=len(ss))
        page.wait_for_function("!document.activeViewTransition || window.__groups.length > 0")
        laid(page)

    def still(page):
        page.evaluate("() => { for (const a of document.getAnimations()) if (a.effect?.getComputedTiming().iterations !== Infinity && !/view-transition/.test(a.effect.pseudoElement ?? '')) a.finish(); }")
        laid(page)

    page, apart, slid = fed(), {}, {}
    # Only a card with a real session's id, a UUID, can slide (model.js transitionName); the demo's have none.
    first = [{**s, "session_id": f"0e000000-0000-4000-8000-{k:012d}"} for k, s in enumerate(page.snapshot["sessions"])]
    newcomer = {**first[1], "session_id": "0e000000-0000-4000-8000-000000000099", "name": "A newcomer"}
    orders = {"change order": [first[0], *first[1:][::-1]], "gain one": [first[0], newcomer, *first[1:][::-1]], "lose one": [first[0], *first[1:-1]]}
    for view, opens in OVER_THE_CARDS.items():
        tell(page, first)
        page.evaluate("() => document.activeViewTransition?.skipTransition()")
        page.evaluate(f"() => {{ {opens}; }}")
        page.wait_for_function(f"() => !!{OVER_NOW}")
        still(page)
        page.mouse.move(1, 899)
        box = page.evaluate(f"() => {{ const r = {OVER_NOW}.getBoundingClientRect(); return {{ x: Math.max(0, r.x) + 2, y: Math.max(0, r.y) + 2, width: Math.min(innerWidth, r.right) - Math.max(0, r.x) - 4, height: Math.min(innerHeight, r.bottom) - Math.max(0, r.y) - 4 }}; }}")
        page.evaluate("window.__slides = 0")
        before = base64.b64encode(page.screenshot(clip=box)).decode()
        for how, ss in orders.items():
            page.evaluate("window.__groups = []")
            tell(page, ss)
            n, of = page.evaluate(PIXELS_APART, [before, base64.b64encode(page.screenshot(clip=box)).decode()])
            page.evaluate("() => document.activeViewTransition?.skipTransition()")
            if n > of * 0.002:
                apart[f"{view}, the cards {how}"] = f"{100 * n / of:.1f}%"
        slid[view] = page.evaluate("window.__slides")
        page.keyboard.press("Escape")
        page.wait_for_function(f"() => !{OVER_NOW}")
        laid(page)
    wall.check(not apart, "cards that change places behind an open view change none of its pixels", apart)
    wall.check(set(slid.values()) == {0}, "and start no slide", slid)

    kept = {}
    for view, opens in OVER_THE_CARDS.items():
        tell(page, first)
        page.evaluate("() => { document.activeViewTransition?.skipTransition(); window.__groups = []; window.__slides = 0; }")
        laid(page)
        tell(page, orders["change order"])
        running = page.evaluate("[window.__slides, !!document.activeViewTransition, window.__groups.length > 2]")
        page.evaluate(f"() => {{ {opens}; }}")
        laid(page)
        now = page.evaluate(f"[!!{OVER_NOW}, !!document.activeViewTransition]")
        if running != [1, True, True] or now != [True, False]:
            kept[view] = [running, now]
        page.evaluate("() => document.activeViewTransition?.skipTransition()")
        page.keyboard.press("Escape")
        page.wait_for_function(f"() => !{OVER_NOW}")
        laid(page)
    wall.check(not kept, "with nothing open the cards slide, and a view that opens ends the slide", kept)

    wide = fed(1920)
    tell(wide, first)
    wide.evaluate("() => { document.activeViewTransition?.skipTransition(); window.__groups = []; window.__slides = 0; document.getElementById('ledger-open').click(); }")
    wide.wait_for_function("document.getElementById('ledger').open")
    still(wide)
    wide.mouse.move(1, 899)
    box = wide.evaluate("() => { const r = document.getElementById('ledger').getBoundingClientRect(); return { x: r.x + 2, y: r.y + 2, width: r.width - 4, height: r.height - 4 }; }")
    before = base64.b64encode(wide.screenshot(clip=box)).decode()
    tell(wide, orders["change order"])
    n, of = wide.evaluate(PIXELS_APART, [before, base64.b64encode(wide.screenshot(clip=box)).decode()])
    wall.check(wide.evaluate("window.__slides") == 1 and n <= of * 0.002, "a drawer beside the wall covers no card: they slide, and none reaches it", [wide.evaluate("window.__slides"), n, of])
    wide.close()

    # Where drawers dock, the slide was drawn on the whole width, so its cards would cross the new drawer.
    docked = {}
    for button in ("needs-pill", "ledger-open", "work-open", "whatsnew-open"):
        wide = fed(1300)
        tell(wide, first)
        wide.evaluate("() => { document.activeViewTransition?.skipTransition(); window.__groups = []; window.__slides = 0; }")
        laid(wide)
        tell(wide, orders["change order"])
        running = wide.evaluate("!!document.activeViewTransition")
        wide.evaluate("(id) => document.getElementById(id).click()", button)
        laid(wide)
        now = wide.evaluate("[!!document.querySelector('dialog[open]:not(:modal)'), !!document.activeViewTransition]")
        # The next cards slide beside it.
        wide.evaluate("() => { window.__groups = []; }")
        tell(wide, first)
        beside = wide.evaluate("!!document.activeViewTransition")
        if [running, *now, beside] != [True, True, False, True]:
            docked[button] = [running, now, beside]
        wide.close()
    # A docked drawer dragged out over the page is still docked until the edge is let go.
    wide = fed(1300)
    tell(wide, first)
    wide.evaluate("() => { document.activeViewTransition?.skipTransition(); document.getElementById('ledger-open').click(); }")
    wide.wait_for_function("document.getElementById('ledger').open")
    laid(wide)
    wide.mouse.move(*ledger_grip(wide))
    wide.mouse.down()
    wide.mouse.move(5, 450, steps=8)
    wide.wait_for_function("document.getElementById('ledger').dataset.snap === 'full'")
    wide.evaluate("window.__slides = 0")
    tell(wide, orders["change order"])
    if wide.evaluate("window.__slides"):
        docked["dragged out over the page"] = "cards slid over it"
    wide.mouse.up()
    wide.close()
    wall.check(not docked, "a drawer that docks during a slide ends it, and the next cards slide beside it", docked)

    # A view in the very task of a snapshot ends a slide that has not begun. HELD_SLIDE waits for `ready`, so it would hide the error.
    bare, errors = open_app(wall, 1000, 900, scheme="dark", keep=lambda s: s["status"] == "working"), []
    bare.on("pageerror", lambda e: errors.append(str(e)))
    bare.evaluate("(ss) => window.__channel.onmessage({ sessions: ss, speaking: null })", first)
    bare.wait_for_function("!document.activeViewTransition")
    bare.evaluate("(ss) => { window.__channel.onmessage({ sessions: ss, speaking: null }); window.__began = !!document.activeViewTransition; document.getElementById('settings-open').click(); }", orders["change order"])
    laid(bare)
    wall.check([bare.evaluate("window.__began"), bare.evaluate("!!document.activeViewTransition"), errors] == [True, False, []], "a view in the same task as the snapshot ends the slide before it begins, with no error", errors)
    bare.close()

    page.evaluate("document.getElementById('settings-open').click()")
    page.wait_for_function(f"() => !!{OVER_NOW}")
    page.evaluate("() => { window.__groups = []; window.__slides = 0; }")
    page.wait_for_selector("#row-palette [data-value=light]", state="attached")
    page.evaluate("document.querySelector('#row-palette [data-value=light]').click()")
    page.wait_for_function("window.__groups.length > 0")
    wall.check(page.evaluate("[window.__slides, window.__groups]") == [1, ["root"]], "a palette's fade is one picture of the page, with no card over the settings", page.evaluate("window.__groups"))
    page.evaluate("() => document.activeViewTransition?.skipTransition()")
    laid(page)
    wall.check(page.evaluate("getComputedStyle(document.querySelector('#wall > .card')).viewTransitionName") != "none", "and the cards can slide again after it", None)
    page.close()


def reveal_race(wall):
    """A snapshot that slides the cards, then a focus request for an ended card
    in the same task: the ended cards show and that card has focus, whichever
    runs first."""
    for same in (False, True):
        page = open_app(wall, keep=lambda s: s["status"] in ("ended", "working"))
        ss = page.snapshot["sessions"]
        ended = [s for s in ss if s["status"] == "ended"]
        now_ended = ended + [{**s, "status": "ended"} for s in ss if s["status"] == "working"]
        target = ended[0]["session_id"]
        if same:
            page.evaluate("([s, id]) => window.__channel.onmessage({sessions: s, speaking: null, focus: id})", [now_ended, target])
        else:
            page.evaluate("([s, id]) => { window.__channel.onmessage({sessions: s, speaking: null}); window.__channel.onmessage({focus: id}); }", [now_ended, target])
        drawn(page)
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(
            "[document.getElementById('empty').checkVisibility(), document.querySelectorAll('#wall > .card').length, document.activeElement.dataset.key ?? document.activeElement.id]"
        )
        wall.check(got == [False, len(now_ended), target], f"a reordering snapshot and a focus request {'in one message' if same else 'back to back'}: the ended cards show, that one focused", got)
        page.close()


def arrival_is_an_event(wall):
    """#373: a session's first appearance is an event, once. Its card wears
    .arriving with a banner naming it, the live region says it arrived, and
    nothing replays on a reload; reduced motion keeps the banner as a
    crossfade, and Compact arrives too."""
    for motion, density in (("no-preference", "comfortable"), ("reduce", "comfortable"), ("no-preference", "compact")):
        page = open_app(wall, keep=lambda s: s["status"] == "working" and s["face"] != "am_michael", motion=motion)
        pick(page, density)
        page.wait_for_timeout(SETTLE_MS)
        quiet = page.evaluate("document.querySelectorAll('#wall .arriving').length")
        heph = next(s for s in page.snapshot_all if s["face"] == "am_michael")
        send(page, {"sessions": [heph] + page.snapshot["sessions"], "speaking": None})
        page.wait_for_timeout(400)
        got = page.evaluate("""(id) => { const c = document.querySelector(`#wall .card[data-key="${id}"]`); const h = c.querySelector('.herald');
          return { arriving: c.classList.contains('arriving'), shown: h.checkVisibility(), name: h.querySelector('.herald-name').textContent,
            anim: getComputedStyle(h).animationName, live: document.getElementById('live').textContent,
            others: document.querySelectorAll('#wall .arriving').length }; }""", heph["session_id"])
        calm = "herald-calm" if motion == "reduce" else "herald"
        wall.check(
            quiet == 0 and got["arriving"] and got["shown"] and got["name"] == "Hephaestus" and got["anim"] == calm and got["others"] == 1
            and "Hephaestus has arrived, Master of the Forge" in got["live"],
            f"{density}, motion {motion}: the new session arrives once, named and announced",
            [quiet, got],
        )
        page.wait_for_timeout(4200)
        done = page.evaluate("document.querySelectorAll('#wall .arriving').length")
        send(page, {"sessions": [heph] + page.snapshot["sessions"], "speaking": None})
        again = page.evaluate("document.querySelectorAll('#wall .arriving').length")
        wall.check(done == 0 and again == 0, f"{density}, motion {motion}: it settles and a later snapshot does not replay it", [done, again])
        page.close()


def reveal_does_not_arrive(wall):
    """Cards shown again are not new: an ended card a focus request shows, or
    one shown again when a live session starts, does not play the arrival; the
    new session's card does."""
    page = open_app(wall, keep=lambda s: s["status"] == "ended")
    ended = page.snapshot["sessions"]
    send(page, {"focus": ended[0]["session_id"]})
    revealed = page.evaluate("[document.getElementById('wall').dataset.density, document.querySelectorAll('#wall .arriving').length]")
    send(page, {"sessions": [], "speaking": None})
    send(page, {"sessions": ended, "speaking": None})
    working = next(s for s in page.snapshot_all if s["status"] == "working")
    send(page, {"sessions": [working] + ended, "speaking": None})
    page.wait_for_timeout(50)
    arriving = page.evaluate("[...document.querySelectorAll('#wall .arriving')].map((c) => c.dataset.key)")
    wall.check(revealed == ["comfortable", 0], "an ended card a focus request shows does not arrive", revealed)
    wall.check(arriving == [working["session_id"]], "with a live session the ended cards show without arriving", arriving)
    page.close()


def bar_follows_empty_state(wall):
    """Auto measures what is on screen: a compact wall that empties has a comfortable bar."""
    page = open_app(wall, 945, 1000)
    was = page.evaluate("[document.querySelector('.bar').dataset.density, document.getElementById('wall').dataset.density]")
    send(page, {"sessions": [], "speaking": None})
    now = page.evaluate("[document.querySelector('.bar').dataset.density, document.getElementById('empty').checkVisibility()]")
    wall.check(was == ["compact", "compact"] and now == ["comfortable", True], "the bar turns comfortable when the wall empties", [was, now])
    page.close()


def launch_dir_follows_prefs(wall):
    """The start button names no folder since #626, so a window that regains focus reads none and the label stays."""
    page = open_app(wall, keep=lambda s: False)
    before = page.evaluate(ACTIONS)
    page.evaluate("dispatchEvent(new Event('focus')); document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(200)
    got = [page.locator("#start-session").inner_text(), calls(page, "get_launch_dir"), page.evaluate(ACTIONS) == before]
    wall.check(got == [IGNITE, [], True], "a window that regains focus reads no launch folder, and the start label stays", got)
    page.close()


def browser_hides_app_actions(wall):
    """Outside the app Start, the clear link and New stay hidden: each needs the app."""
    page = wall.browser.new_page(viewport={"width": 1280, "height": 800})
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo&ended")
    page.wait_for_function("document.getElementById('empty').checkVisibility()")
    got = page.evaluate("['start-session', 'clear-ended', 'new-session'].map((id) => document.getElementById(id).checkVisibility())")
    wall.check(got == [False, False, False], "outside the app the empty state offers no button", got)
    page.close()


def landmarks(wall):
    """One main landmark shown (the settings page's own waits hidden), one level-one heading, the empty state inside main."""
    for keep in (lambda s: False, None):
        page = open_app(wall, keep=keep)
        got = page.evaluate(
            """({main: document.querySelectorAll(':is(main, [role=main]):not([hidden])').length, h1: document.querySelectorAll('h1').length,
              wall: !!document.getElementById('wall').closest('main'), empty: !!document.getElementById('empty').closest('main')})"""
        )
        wall.check(got == {"main": 1, "h1": 1, "wall": True, "empty": True}, "one main, one h1, the wall and the empty state inside it", got)
        page.close()


NARROW = """() => {
  const cw = document.documentElement.clientWidth;
  const r = (e) => e.getBoundingClientRect();
  const cards = [...document.querySelectorAll('#wall > .card')].filter((c) => c.checkVisibility());
  // Every control inside its own card (the portrait's look button breaks the frame by
  // design, #247: inside the window is its bound), and every card inside the window.
  const out = cards.flatMap((c) => [...c.querySelectorAll('button, a')]
      .filter((e) => e.checkVisibility() && (e.classList.contains('look')
        ? r(e).right > cw + 0.5 || r(e).left < -0.5
        : r(e).right > r(c).right + 0.5 || r(e).left < r(c).left - 0.5))
      .map((e) => (e.getAttribute('aria-label') || e.className || e.tagName).toString().slice(0, 30)))
    .concat(cards.filter((c) => r(c).right > cw + 0.5).map(() => 'card'));
  // A label wider than its button spills out though the button's own box fits. The portrait's
  // button holds no label: an idle loop's art is wider than its box by design (#388).
  const cut = cards.flatMap((c) => [...c.querySelectorAll('button:not(.look)')])
    .filter((b) => b.checkVisibility() && b.scrollWidth > b.clientWidth + 1).map((b) => b.textContent.trim().slice(0, 30));
  // No two header controls overlap (a pill running under Open terminal, #505; name and pill/menu, #535).
  const hit = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  const overlap = cards.flatMap((c) => {
    const els = ['.name', '.pill', '.jump', '.clear', 'button.menu'].map((q) => c.querySelector(q)).filter((e) => e && e.checkVisibility());
    return els.flatMap((a, i) => els.slice(i + 1).filter((b) => hit(r(a), r(b))).map((b) => `${a.className}/${b.className}`));
  });
  // A name keeps its whole width, or 90 px before it ellipsizes: never squeezed to a letter.
  const squeezed = cards.map((c) => c.querySelector('.name')).filter((n) => n && n.checkVisibility()
      && n.clientWidth < Math.min(n.scrollWidth, 90)).map((n) => `${n.textContent} ${n.clientWidth}px`);
  const jumps = cards.map((c) => c.querySelector('.jump')).filter((b) => b && b.checkVisibility())
    .map((b) => b.textContent.trim());
  // A pill's time cut short or to nothing; checkVisibility() is true for a 0 px span.
  const isCut = (e) => e.checkVisibility() && e.textContent.trim() && e.scrollWidth > e.clientWidth + 1;
  const whenCut = cards.flatMap((c) => [...c.querySelectorAll('.pill .when')]).filter(isCut)
    .map((w) => `${w.closest('.card').querySelector('.name')?.textContent} ${w.clientWidth}px`);
  // Who gives way first (#535): a time is cut only once its name is down to its floor,
  // its own text width or 90 px, and a label only once its time is gone.
  const range = document.createRange();
  const textW = (e) => { range.selectNodeContents(e); return range.getBoundingClientRect().width; };
  // Only where name and pill share a line: a stacked card (#505) gives the name a line of its own.
  const mid = (e) => { const b = r(e); return b.top + b.height / 2; };
  const nameAboveFloor = cards.filter((c) => {
    const w = c.querySelector('.pill .when'), n = c.querySelector('.name');
    return w && n && isCut(w) && Math.abs(mid(n) - mid(w.closest('.pill'))) < 12
      && n.clientWidth > Math.ceil(Math.min(textW(n), 90)) + 1;
  }).map((c) => `${c.querySelector('.name').textContent} ${c.querySelector('.name').clientWidth}px`);
  const labelFirst = cards.filter((c) => {
    const l = c.querySelector('.pill .label'), w = c.querySelector('.pill .when');
    if (!l || !isCut(l)) return false;
    // A cut label runs to the pill's padding: no space is left standing beside it.
    const p = l.closest('.pill'), edge = r(p).right - parseFloat(getComputedStyle(p).paddingRight);
    return (w && w.checkVisibility() && w.textContent.trim() && r(w).width > 0.5) || edge - r(l).right > 1;
  }).map((c) => c.querySelector('.name').textContent);
  // A pill's content stays inside its padding box: no label running on under Open terminal.
  const inner = (p) => { const b = r(p), st = getComputedStyle(p);
    return { left: b.left + parseFloat(st.paddingLeft), right: b.right - parseFloat(st.paddingRight) }; };
  const pillSpill = cards.map((c) => c.querySelector('.pill')).filter((p) => p && p.checkVisibility()
      && [...p.children].some((k) => k.checkVisibility() && r(k).width > 0
        && (r(k).right > inner(p).right + 0.5 || r(k).left < inner(p).left - 0.5)))
    .map((p) => p.closest('.card').querySelector('.name').textContent);
  const calcRules = [...document.styleSheets].flatMap((sh) => { try { return [...sh.cssRules]; } catch { return []; } })
    .filter((rule) => rule.cssText.includes('calc-size(')).length;
  return { cards: cards.length, wide: document.documentElement.scrollWidth > cw, out, cut, squeezed, overlap,
           calcSize: CSS.supports('min-width: calc-size(max-content, size)'), calcRules,
           density: document.getElementById('wall').dataset.density, jumps: [...new Set(jumps)], whenCut,
           nameAboveFloor, labelFirst, pillSpill };
}"""


NO_CALC_SIZE = """(() => {
  const supports = CSS.supports.bind(CSS);
  CSS.supports = (...a) => !a.join(' ').includes('calc-size(') && supports(...a);
})();"""


def without_calc_size(page):
    """An engine without calc-size() (WebKit, Gecko), in Chromium, whose
    runtime flag for it is gone: every stylesheet loses calc-size(), so a
    declaration using it drops and an @supports on it fails, and
    CSS.supports() denies it."""

    def rewrite(route):
        got = route.fetch()
        route.fulfill(response=got, body=got.text().replace("calc-size(", "calc-size-unsupported("))

    page.route("**/*.css", rewrite)
    page.add_init_script(NO_CALC_SIZE)


def narrow_window_keeps_cards_inside(wall):
    """#505/#535: a desktop wall window narrower than a card's 420 px minimum keeps
    every card inside the window and every button and link inside its card,
    with no sideways scroll, in both densities and with a shut panel tab's padding;
    no name is squeezed and Open terminal reads whole; a compact pill's time
    is cut only once its name is at its floor, its label only once the time is
    gone, and its content stays in its box. All of it holds with calc-size()
    and without it (#535: one floor for every engine). At full width the
    columns are as before."""
    widths = ((360, False), (390, False), (390, True), (420, True), (450, False), (470, False), (520, False), (530, False),
              (880, False), (900, False), (945, False), (1280, False), (1920, False))
    for engine, before in (("", None), (" without calc-size()", without_calc_size)):
        for density in ("compact", "comfortable"):
            for width, tabbed in widths:
                page = open_app(wall, width=width, height=900 if width < 1000 else 1000, before=before)
                pick(page, density)
                if tabbed:
                    page.evaluate("document.body.classList.add('side-tabbed')")
                page.wait_for_timeout(1500)  # past an arrival's spring over the frame
                got = page.evaluate(NARROW)
                tab = " with a panel tab" if tabbed else ""
                # The app never shows a comfortable wall under 420 px: its window's minimum, and the phone wall is compact.
                names_ok = (density == "comfortable" and width < 420) or not got["squeezed"]
                # Where main shows every compact pill's time whole, the name's floor cuts none.
                whens_ok = not (density == "compact" and width in (945, 1280, 1920)) or not got["whenCut"]
                forced = not before or (not got["calcSize"] and got["calcRules"] == 0)
                wall.check(got["density"] == density and got["cards"] > 0 and not got["wide"] and not got["out"]
                           and not got["cut"] and not got["overlap"] and names_ok and got["jumps"] in ([], ["Open terminal"])
                           and whens_ok and not got["nameAboveFloor"] and not got["labelFirst"] and not got["pillSpill"] and forced,
                           f"{density} at {width} px{tab}{engine}: cards in the window, controls in their card and apart, no name squeezed,"
                           " Open terminal whole, a time cut only with its name at the floor, every pill's content in its box", got)
                page.close()
    page = open_app(wall, width=1920, height=1000)
    cols = page.evaluate("getComputedStyle(document.getElementById('wall')).gridTemplateColumns.split(' ').length")
    wall.check(cols == 4, "at 1920 px the wall still has four columns", cols)
    page.close()
    # The phone wall (.served) keeps its own one-line compact header: none of the stacking reaches it.
    for engine, before in (("", None), (" without calc-size()", without_calc_size)):
        page = wall.browser.new_page(viewport={"width": 390, "height": 900})
        watch(page)
        if before:
            before(page)
        as_served(page)
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8")
        painted(page, "document.querySelectorAll('#wall > .card').length === 8")
        page.wait_for_timeout(1500)
        phone = page.evaluate("""() => {
          // Served from this path the page is not the phone's to wall.js, so its fit comes off by hand.
          const w = document.getElementById('wall');
          for (const a of ['data-cols', 'data-fit', 'data-fold']) w.removeAttribute(a);
          const c = [...document.querySelectorAll('#wall > .card')].find((e) => e.checkVisibility() && e.querySelector('.pill'));
          const p = c.querySelector('.pill'), n = c.querySelector('.name');
          const mid = (e) => { const r = e.getBoundingClientRect(); return r.top + r.height / 2; };
          return { margin: getComputedStyle(p).marginLeft, sameLine: Math.abs(mid(p) - mid(n)) < 12 };
        }""")
        wall.check(phone["margin"] == "8px" and phone["sameLine"], f"the phone wall at 390 px{engine} keeps the pill beside the name, as before", phone)
        got = page.evaluate(NARROW)
        wall.check(not got["whenCut"] and not got["squeezed"] and not got["pillSpill"],
                   f"the phone wall at 390 px{engine} cuts no pill's time and squeezes no name (#535)", got)
        page.close()


def ended_only(wall):
    """Only ended cards, at 1920x1000 and 945x1000: the empty state with a
    link that clears exactly them; a live session brings the wall back, and a
    focus request for an ended card shows the ended cards."""
    for width, height in ((1920, 1000), (945, 1000)):
        ended_only_at(wall, width, height)


def ended_only_at(wall, width, height):
    at = f" at {width}x{height}"
    page = open_app(wall, width, height, keep=lambda s: s["status"] in ("ended", "working"))
    ended = next(s for s in page.snapshot["sessions"] if s["status"] == "ended")
    working = [s for s in page.snapshot["sessions"] if s["status"] == "working"]
    second = {**ended, "session_id": "demo-ended-2"}
    mixed = page.evaluate(EMPTY)
    wall.check(not mixed["empty"] and mixed["wall"], "ended beside working: the cards show" + at, mixed)
    # The last working session ends while one of its buttons has focus.
    page.locator(f'.card[data-key="{working[0]["session_id"]}"] .jump').focus()
    send(page, {"sessions": [ended, second] + [{**s, "status": "ended"} for s in working[:1]], "speaking": None})
    focus = page.evaluate("document.activeElement.id")
    send(page, {"sessions": [ended, second], "speaking": None})
    got = page.evaluate(EMPTY)
    wall.check(
        got["empty"] and not got["wall"] and got["clear"] == "Clear 2 ended sessions",
        "only ended cards: the empty state offers to clear both" + at,
        got,
    )
    wall.check(focus == "empty-title", "focus in a card that gives way goes to the empty state's title" + at, focus)
    page.locator("#clear-ended").click()
    page.wait_for_timeout(200)
    sent = page.evaluate(ACTIONS)
    wall.check(
        sent == [["clear_session", {"id": ended["session_id"]}], ["clear_session", {"id": "demo-ended-2"}]],
        "the link clears each ended session and nothing else" + at,
        sent,
    )
    send(page, {"focus": ended["session_id"]})
    shown = page.evaluate(EMPTY)
    focus = page.evaluate("document.activeElement.dataset.key")
    wall.check(
        not shown["empty"] and shown["wall"] and focus == ended["session_id"],
        "a focus request for an ended card shows the ended cards, that one focused" + at,
        [shown["empty"], shown["wall"], focus],
    )
    send(page, {"sessions": [], "speaking": None})
    got = page.evaluate(EMPTY)
    wall.check(got["empty"] and not got["wall"] and got["clear"] is None, "all cleared: the empty state, nothing to clear" + at, got)
    send(page, {"sessions": [working[0]], "speaking": None})
    got = page.evaluate(EMPTY)
    wall.check(not got["empty"] and got["wall"], "a live session takes the empty state's place" + at, got)
    page.close()


def menu_of(card):
    return card.locator(".menu")


def open_menu(page, card):
    menu_of(card).click()
    page.wait_for_selector("#session-menu:not([hidden])")


def confirm_end(page, name):
    """Click the dialog's End once it wakes, as a deliberate second step would."""
    page.wait_for_selector(".end-confirm:not([aria-disabled='true'])")
    page.get_by_role("button", name=f"End {name}").click()


def calls(page, cmd):
    return page.evaluate(f"window.__calls.filter(([c]) => c === '{cmd}')")


def menu_shown_only_where_it_acts(wall):
    page = open_app(wall)
    got = page.evaluate(
        """() => Object.fromEntries([...document.querySelectorAll('.card')].map((c) => [
          c.dataset.key, !c.querySelector('.menu').hidden]))"""
    )
    shown = {k for k, v in got.items() if v}
    ended = "demo-8-am_puck"  # ended
    other_socket = "demo-6-af_nova"  # a tmux server that is not klepsydra's
    no_claude = "demo-12-af_alloy"  # no Claude process recorded
    new = "demo-7-af_aoede"  # no tmux
    ok = (
        shown
        and not shown & {ended, other_socket, no_claude, new}
        and "demo-2-af_bella" in shown
    )
    wall.check(ok, "the menu shows only for live sessions in klepsydra's tmux with a Claude process", sorted(shown))
    card = page.locator(WORKING_CARD).first
    btn = menu_of(card)
    name = card.locator(".name").inner_text()
    attrs = btn.evaluate(
        "b => [b.getAttribute('aria-haspopup'), b.getAttribute('aria-expanded'), b.getAttribute('aria-label')]"
    )
    wall.check(attrs == ["menu", "false", f"Session actions for {name}"], "the menu button's ARIA", attrs)
    btn.click()
    items = page.evaluate(
        "[...document.querySelectorAll('#session-menu [role=menuitem]')].filter((i) => !i.hidden).map((i) => i.textContent.trim())"
    )
    expanded = btn.get_attribute("aria-expanded")
    focused = page.evaluate("document.activeElement.textContent.trim()")
    wall.check(
        items == ["Interrupt", "End session…"] and expanded == "true" and focused == "Interrupt",
        "a working card's menu holds Interrupt then End session…, with the first item focused",
        [items, expanded, focused],
    )
    page.keyboard.press("ArrowDown")
    down = page.evaluate("document.activeElement.textContent.trim()")
    page.keyboard.press("ArrowDown")
    wrap = page.evaluate("document.activeElement.textContent.trim()")
    page.keyboard.press("End")
    end = page.evaluate("document.activeElement.textContent.trim()")
    page.keyboard.press("Home")
    home = page.evaluate("document.activeElement.textContent.trim()")
    wall.check([down, wrap, end, home] == ["End session…", "Interrupt", "End session…", "Interrupt"], "arrow keys, Home and End move through the items", [down, wrap, end, home])
    page.keyboard.press("Escape")
    back = page.evaluate("[document.activeElement === document.querySelector('.menu[aria-expanded=false]:focus'), document.getElementById('session-menu').hidden]")
    wall.check(back == [True, True], "Esc closes the menu and returns focus to its button", back)
    # Tab closes the menu and lets focus move on from the button (APG), never trapped or lost to the body.
    for key_, want in (("Tab", "after"), ("Shift+Tab", "before")):
        open_menu(page, card)
        page.keyboard.press(key_)
        moved = page.evaluate(
            """() => {
          const b = document.querySelector('.menu[aria-expanded=false]');
          const a = document.activeElement;
          return [document.getElementById('session-menu').hidden, a !== document.body, a.isConnected && !a.closest('#session-menu'), a.className || a.tagName];
        }"""
        )
        button_class = page.evaluate("document.activeElement.className")
        wall.check(moved[0] and moved[1] and moved[2] and button_class != "menu", f"{key_} closes the menu and focus moves on from its button", moved)
    btn.click()
    page.mouse.click(5, 5)
    shut = page.evaluate("document.getElementById('session-menu').hidden")
    wall.check(shut and btn.get_attribute("aria-expanded") == "false", "a click outside closes the menu", shut)
    idle = page.locator(".card:has(.pill .label:text-is('done')):has(.menu:not([hidden]))").first
    open_menu(page, idle)
    items = page.evaluate(
        "[...document.querySelectorAll('#session-menu [role=menuitem]')].filter((i) => !i.hidden).map((i) => i.textContent.trim())"
    )
    wall.check(items == ["End session…"], "Interrupt is offered only while the card reads working", items)
    page.close()


def one_click_or_key_never_ends(wall):
    """The hard rule: nothing short of confirm, then the full 5 s, sends end_session."""
    page = open_app(wall)
    card = page.locator(WORKING_CARD).first
    key = card.evaluate("c => c.dataset.key")
    log = []

    def step(what):
        log.append(what)

    # A single click on the menu button.
    open_menu(page, card)
    step("click menu button")
    page.keyboard.press("Escape")
    # A single click on End session…
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").click()
    page.wait_for_function("document.getElementById('end-dialog').open")
    step("click End session…")
    focus = page.evaluate("document.activeElement.className")
    wall.check(focus == "end-cancel", "Cancel has focus when the confirm opens", focus)
    page.keyboard.press("Escape")
    page.wait_for_function("!document.getElementById('end-dialog').open")
    # Enter and Space on the focused card.
    card.evaluate("c => c.focus()")
    page.keyboard.press("Enter")
    page.keyboard.press("Space")
    step("Enter and Space on the card")
    # Enter on the menu button opens the menu; Enter on its End item opens the dialog.
    menu_of(card).focus()
    page.keyboard.press("Enter")
    page.wait_for_selector("#session-menu:not([hidden])")
    step("Enter on the menu button")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")  # on End session…
    page.wait_for_function("document.getElementById('end-dialog').open")
    step("Enter on End session…")
    page.keyboard.press("Enter")  # right after the dialog opens: Cancel
    page.wait_for_function("!document.getElementById('end-dialog').open")
    step("Enter right after the dialog opened")
    # Space right after opening, the same way.
    menu_of(card).focus()
    page.keyboard.press("Space")
    page.wait_for_selector("#session-menu:not([hidden])")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Space")
    page.wait_for_function("document.getElementById('end-dialog').open")
    page.keyboard.press("Space")
    page.wait_for_function("!document.getElementById('end-dialog').open")
    step("Space right after the dialog opened")
    # A click on the backdrop, once the dialog is past a double-click's reach, cancels too.
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").click()
    page.wait_for_selector(".end-confirm:not([aria-disabled='true'])")
    page.mouse.click(5, 5)
    page.wait_for_function("!document.getElementById('end-dialog').open")
    step("backdrop click")
    page.wait_for_timeout(6500)
    ended = page.evaluate(ENDS)
    showing = page.evaluate("[...document.querySelectorAll('.ending')].some((e) => !e.hidden)")
    wall.check(not ended and not showing, "no single click or key sends end_session or starts the undo window", [ended, showing, log])
    page.close()
    return key


def deliberate_end_sends_once(wall):
    page = open_app(wall)
    card = page.locator(WORKING_CARD).first
    key = card.evaluate("c => c.dataset.key")
    name = card.locator(".name").inner_text()
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").click()
    page.wait_for_function("document.getElementById('end-dialog').open")
    title = page.locator("#end-title").inner_text()
    text = page.locator("#end-text").inner_text()
    wall.check(
        title == f"End {name}'s session?" and "as if you typed /exit" in text and "mid-turn" in text,
        "the confirm names the character and says a working card is mid-turn",
        [title, text],
    )
    confirm_end(page, name)
    page.wait_for_timeout(500)
    shown = card.locator(".ending-text").inner_text()
    focus = page.evaluate("document.activeElement.className")
    sent_early = page.evaluate(ENDS)
    wall.check(
        shown.startswith(f"Ending {name} in ") and focus == "undo" and not sent_early,
        "confirming shows the countdown with focus on Undo and sends nothing yet",
        [shown, focus, sent_early],
    )
    page.wait_for_timeout(4000)
    still = page.evaluate(ENDS)
    page.wait_for_timeout(1500)
    sent = page.evaluate(ENDS)
    wall.check(not still and sent == [["end_session", {"id": key}]], "after 5 s exactly one end_session goes out, with the card's id", [still, sent])
    note = card.locator(".note").inner_text()
    wall.check(note == "", "its card says that it ended, and no note does", note)
    page.close()


# A dialog's close event comes a task after it has shut, later on a busy machine: held here until __tellClosed().
LATE_CLOSE = """window.__held = [];
  addEventListener('close', (e) => { if (e.isTrusted) { e.stopImmediatePropagation(); __held.push(e.target); } }, true);
  window.__tellClosed = () => { for (const d of __held.splice(0)) d.dispatchEvent(new Event('close')); };"""


def menu_keeps_its_focus(wall):
    """#983: a card's menu opened by key, mouse or touch right after a dialog shut: that dialog's late close event
    leaves the focus in the menu, so Down and Enter open End session's question and never send Interrupt. With no menu
    open the event still hands the focus back. A portrait or an End question opened again since is not the one that closed."""
    page = open_app(wall, 1000, 900, init=LATE_CLOSE, touch=True, motion="reduce")
    card = page.locator(WORKING_CARD).first
    key = card.evaluate("c => c.dataset.key")
    card.scroll_into_view_if_needed()
    menu = menu_of(card)
    asked = "document.getElementById('end-dialog').open"
    focus = "[document.activeElement.dataset.act ?? (document.activeElement.id || document.activeElement.className), document.activeElement.closest('.card')?.dataset.key ?? null]"

    def shuts():
        """Escape shuts the dialog on top; its close event is held."""
        page.keyboard.press("Escape")
        page.wait_for_function("window.__held.length === 1")

    def question():
        open_menu(page, card)
        page.get_by_role("menuitem", name="End session…").click()
        page.wait_for_function(asked)

    def portrait():
        card.locator(".look").click()
        page.wait_for_function("document.getElementById('portrait').open")

    def ledger():
        press_ledger(page)
        page.wait_for_function("document.querySelector('#ledger').matches(':modal')")

    def by_key():
        menu.focus()
        page.keyboard.press("Enter")

    for shut, opened in (("the End question", question), ("the portrait", portrait), ("the Ledger", ledger)):
        for how, press in (("a key", by_key), ("the mouse", menu.click), ("touch", menu.tap)):
            opened()
            shuts()
            press()
            page.wait_for_selector("#session-menu:not([hidden])")
            page.evaluate("window.__tellClosed()")
            page.keyboard.press("ArrowDown")
            page.keyboard.press("Enter")
            page.wait_for_timeout(50)
            got = {"asked": page.evaluate(asked), "interrupts": len(calls(page, "interrupt_session"))}
            wall.check(got == {"asked": True, "interrupts": 0}, f"after {shut}, a menu opened by {how}: Down and Enter ask to end the session", got)
            if got["asked"]:
                shuts()
            page.evaluate("() => { window.__tellClosed(); window.__calls.length = 0; }")
            page.keyboard.press("Escape")
    # Nothing opened since: the focus goes back where it was.
    for shut, opened, want in (("the End question", question, ["menu", key]), ("the portrait", portrait, ["look", key]), ("the Ledger", ledger, ["ledger-open", None])):
        opened()
        shuts()
        page.evaluate("() => { document.activeElement.blur(); window.__tellClosed(); }")
        got = page.evaluate(focus)
        wall.check(got == want, f"{shut} shut and the focus lost: it goes back to what opened it", got)
    # Moved on by keyboard, to another card's menu button: it stays there.
    other = page.locator(WORKING_CARD).nth(1)
    there = ["menu", other.evaluate("c => c.dataset.key")]
    for shut, opened in (("the End question", question), ("the portrait", portrait), ("the Ledger", ledger)):
        opened()
        shuts()
        menu_of(other).focus()
        page.evaluate("window.__tellClosed()")
        got = page.evaluate(focus)
        wall.check(got == there, f"{shut} shut and another card's menu button focused since: the focus stays there", got)
    # The portrait opened again before its first close is told of: it still knows whose it is.
    portrait()
    shuts()
    portrait()
    page.evaluate("window.__tellClosed()")
    shuts()
    page.evaluate("() => { document.activeElement.blur(); window.__tellClosed(); }")
    got = page.evaluate(focus)
    wall.check(got == ["look", key], "the portrait shut, opened again, shut and the focus lost: it goes back to its card", got)
    # Asked again before the first close is told of: the question open now still works.
    question()
    shuts()
    question()
    page.evaluate("window.__tellClosed()")
    name = card.evaluate("c => c.querySelector('.name').textContent.trim()")
    confirm_end(page, name)
    page.wait_for_function("window.__held.length === 1")
    page.evaluate("window.__tellClosed()")
    got = [card.locator(".undo").is_visible(), page.evaluate(focus)]
    wall.check(got == [True, ["undo", key]], "a question asked again before the first one's close is told of still ends its session, the focus on Undo", got)
    page.keyboard.press("Enter")
    # Confirmed, and another card's menu opened before the close is told of: the end begins, the focus stays in the menu.
    question()
    confirm_end(page, name)
    page.wait_for_function("window.__held.length === 1")
    menu_of(other).focus()
    page.keyboard.press("Enter")
    page.wait_for_selector("#session-menu:not([hidden])")
    page.evaluate("window.__tellClosed()")
    got = [card.locator(".undo").is_visible(), page.evaluate(focus)[0]]
    wall.check(got == [True, "interrupt"], "an end confirmed and another card's menu opened since: the end begins, the focus stays in the menu", got)
    page.close()


def menu_keeps_its_items(wall):
    """#983: a card that starts or stops working while its menu is open changes no item's place: End session stays where
    it was for keys, mouse and touch, and an Interrupt that no longer applies stays in place, off, and sends nothing."""
    page = open_app(wall, 1000, 900, touch=True, motion="reduce")
    card = page.locator(WORKING_CARD).first
    key = card.evaluate("c => c.dataset.key")
    card = page.locator(f'.card[data-key="{key}"]')
    card.scroll_into_view_if_needed()
    asked = "document.getElementById('end-dialog').open"
    items = """[...document.querySelectorAll('#session-menu [role="menuitem"]')].filter((i) => !i.hidden).map((i) => [i.dataset.act, i.getAttribute('aria-disabled')])"""

    def reads(status):
        snap = json.loads(json.dumps(page.snapshot))
        next(s for s in snap["sessions"] if s["session_id"] == key).update(status=status, reason=None)
        send(page, snap)

    def by_key(_):
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")

    for how, press in (("Down and Enter", by_key), ("a click", lambda at: page.mouse.click(*at)), ("a tap", lambda at: page.touchscreen.tap(*at))):
        reads("done")
        open_menu(page, card)
        box = page.get_by_role("menuitem", name="End session…").bounding_box()
        reads("working")
        shown = page.evaluate(items)
        press((box["x"] + box["width"] / 2, box["y"] + box["height"] / 2))
        page.wait_for_timeout(50)
        got = {"items": shown, "asked": page.evaluate(asked), "interrupts": len(calls(page, "interrupt_session"))}
        wall.check(got == {"items": [["end", None]], "asked": True, "interrupts": 0}, f"a card that starts working under its open menu: {how} still asks to end the session", got)
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        page.evaluate("window.__calls.length = 0")
        page.wait_for_function(f"!{asked}")
    # The menu's own button takes the focus while the menu is open (a right click, or a press dragged off it): Down goes
    # into the menu as it stands, and does not open it afresh.
    at = menu_of(card).bounding_box()
    x, y = at["x"] + at["width"] / 2, at["y"] + at["height"] / 2

    def right_click():
        page.mouse.click(x, y, button="right")

    def drag_off():
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x - 200, y)
        page.mouse.up()

    for how, move in (("a right click", right_click), ("a press dragged off", drag_off)):
        reads("done")
        open_menu(page, card)
        move()
        on = page.evaluate("document.activeElement.className")
        reads("working")
        by_key(None)
        page.wait_for_timeout(50)
        got = [on, page.evaluate(asked), len(calls(page, "interrupt_session"))]
        wall.check(got == ["menu", True, 0], f"{how} on the open menu's button, then the card starts working: Down and Enter ask to end the session", got)
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        page.evaluate("window.__calls.length = 0")
        page.wait_for_function(f"!{asked}")
    # It stops working: Interrupt stays, off, with the focus; Enter and a click send nothing; Down reaches End session.
    open_menu(page, card)
    reads("done")
    shown = page.evaluate(items)
    page.keyboard.press("Enter")
    page.locator("#session-menu [data-act=interrupt]").click(force=True)
    held = [page.evaluate("document.activeElement.dataset.act ?? null"), len(calls(page, "interrupt_session"))]
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    got = [shown, held, page.evaluate(asked)]
    wall.check(got == [[["interrupt", "true"], ["end", None]], ["interrupt", 0], True], "a card that stops working under its open menu: Interrupt stays in place, off, and End session is one down", got)
    page.keyboard.press("Escape")
    page.wait_for_function(f"!{asked}")
    # The next opening shows what applies then.
    seen = []
    for status in ("done", "working"):
        reads(status)
        open_menu(page, card)
        seen.append(page.evaluate(items))
        page.keyboard.press("Escape")
        page.wait_for_selector("#session-menu", state="hidden")
    wall.check(seen == [[["end", None]], [["interrupt", None], ["end", None]]], "opened again, the menu holds what applies now", seen)

    def hold_enter():
        """Enter held down: the first press, then the keyboard's own repeats."""
        for _ in range(12):
            page.keyboard.down("Enter")
            page.wait_for_timeout(35)
        page.keyboard.up("Enter")

    menu_of(card).focus()
    hold_enter()
    got = [page.locator("#session-menu").is_visible(), len(calls(page, "interrupt_session"))]
    wall.check(got == [True, 0], "Enter held on the menu's button opens the menu and presses nothing in it", got)
    page.keyboard.press("ArrowDown")
    hold_enter()
    got = [page.locator("#session-menu").is_visible(), len(calls(page, "interrupt_session")), page.evaluate(ENDS)]
    wall.check(got == [False, 0, []], "Enter held on End session… never reaches Interrupt and ends nothing", got)
    page.close()


def menu_off_until_the_call_answers(wall):
    """The card's menu stays disabled from the undo window's end until end_session answers."""
    page = open_app(wall)
    page.evaluate("() => { window.__hold = new Promise((r) => { window.__release = r; }); }")
    card = page.locator(WORKING_CARD).first
    key = card.evaluate("c => c.dataset.key")
    name = card.locator(".name").inner_text()
    card = page.locator(f'.card[data-key="{key}"]')
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").click()
    confirm_end(page, name)
    page.wait_for_timeout(5600)
    def state():
        return page.evaluate(
            f"""() => {{
      const c = document.querySelector('.card[data-key="{key}"]');
      return [c.querySelector('.menu').getAttribute('aria-disabled'), c.querySelector('.ending').hidden, c.querySelector('.note').textContent];
    }}"""
        )

    sent = state()
    menu_of(card).click(force=True)
    opened = page.evaluate("!document.getElementById('session-menu').hidden")
    wall.check(
        sent[0] == "true" and sent[1] and sent[2] == f"Ending {name}…" and not opened and len(page.evaluate(ENDS)) == 1,
        "while end_session runs the card's menu stays disabled and will not open",
        [sent, opened],
    )
    page.evaluate("window.__release(null)")
    page.wait_for_timeout(400)
    after = state()
    wall.check(after[0] in (None, "false") and after[2] == "", "the menu comes back once end_session answers, and Ending… goes", after)
    page.close()


def double_click_never_confirms(wall):
    """A click on End right after the dialog opens, as a double-click's second, does nothing."""
    page = open_app(wall)
    card = page.locator(WORKING_CARD).first
    name = card.locator(".name").inner_text()
    results = []
    for attempt in ("first open", "reopened"):
        open_menu(page, card)
        page.get_by_role("menuitem", name="End session…").click()
        page.wait_for_function("document.getElementById('end-dialog').open")
        box = page.locator(".end-confirm").bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.wait_for_timeout(150)
        results.append(
            page.evaluate(
                """() => [document.getElementById('end-dialog').open,
                document.querySelector('.end-confirm').getAttribute('aria-disabled'),
                [...document.querySelectorAll('.ending')].some((e) => !e.hidden)]"""
            )
        )
        page.keyboard.press("Escape")
        page.wait_for_function("!document.getElementById('end-dialog').open")
    wall.check(
        all(r == [True, "true", False] for r in results) and not page.evaluate(ENDS),
        "End ignores a click in its first second, on every opening",
        results,
    )
    # A double-click on End session…: its second click lands on the dialog or its backdrop, and closes nothing.
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").dblclick()
    page.wait_for_timeout(150)
    still = page.evaluate("[document.getElementById('end-dialog').open, document.querySelector('.end-confirm').getAttribute('aria-disabled')]")
    wall.check(still == [True, "true"], "a double-click on End session… leaves the dialog open with End still off", still)
    page.keyboard.press("Escape")
    page.wait_for_function("!document.getElementById('end-dialog').open")
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").click()
    page.wait_for_timeout(1200)
    armed = page.evaluate("document.querySelector('.end-confirm').getAttribute('aria-disabled')")
    page.get_by_role("button", name=f"End {name}").click()
    page.wait_for_timeout(300)  # the dialog's close event runs as its own task
    started = page.evaluate("[...document.querySelectorAll('.ending')].some((e) => !e.hidden)")
    page.keyboard.press("Enter")  # Undo has focus
    wall.check(armed in (None, "false") and started and not page.evaluate(ENDS), "after a second End wakes, and its click starts the undo window", [armed, started])
    page.close()


AWAY_PX = 48  # twice the 24 px target


def end_sits_away(wall):
    """AJ's rule: the menu that holds End, shut or open, keeps clear of Open terminal and Clear,
    its own card's and every other card's: the open list stays inside its own card."""
    page = open_app(wall)
    found = {}
    silent = json.loads(json.dumps(page.snapshot))
    fleet_rows = [r for r in silent["sessions"] if (r.get("tmux") or {}).get("socket", "").endswith("/klepsydra") and r["status"] != "ended"]
    for r in fleet_rows[:2]:
        r["status"] = "silent"  # Clear shows beside the menu
    for density in ("compact", "comfortable"):
        pick(page, density)
        for label, snap in (("demo", page.snapshot), ("two silent", silent)):
            send(page, snap)
            rows = []
            cards = page.locator(".card:has(.menu:not([hidden]))")
            for i in range(cards.count()):
                card = cards.nth(i)
                card.scroll_into_view_if_needed()
                page.wait_for_timeout(100)  # a scroll closes the menu; let it land first
                open_menu(page, card)
                rows.append(
                    card.evaluate(
                        """(c) => {
              const box = (el) => el.getBoundingClientRect();
              const shown = (el) => el && el.checkVisibility() && box(el).width > 0;
              const gap = (a, b) => Math.hypot(Math.max(0, a.left - b.right, b.left - a.right), Math.max(0, a.top - b.bottom, b.top - a.bottom));
              const list = box(document.getElementById('session-menu'));
              const mine = [box(c.querySelector('.menu')), list];
              const buttons = [...document.querySelectorAll('.card .jump, .card .clear')].filter(shown);
              const own = buttons.filter((b) => c.contains(b)).map(box);
              const cb = box(c);
              const inside = !document.getElementById('session-menu').hidden && list.left >= cb.left && list.right <= cb.right && list.top >= cb.top && list.bottom <= cb.bottom;
              const others = buttons.filter((b) => !c.contains(b)).map(box);
              return [
                Math.min(Infinity, ...mine.flatMap((m) => own.map((o) => gap(m, o)))),
                inside,
                Math.min(Infinity, ...mine.flatMap((m) => others.map((o) => gap(m, o)))),
                own.length,
              ];
            }"""
                    )
                )
                page.keyboard.press("Escape")
            found[f"{density}, {label}"] = {
                "cards": len(rows),
                "own": min(r[0] for r in rows),
                "inside": all(r[1] for r in rows),
                "others": min(r[2] for r in rows),
                "with Clear": sum(r[3] > 1 or False for r in rows),
            }
    wall.check(
        all(f["cards"] > 0 and f["own"] >= AWAY_PX and f["inside"] and f["others"] > 0 for f in found.values())
        and all(found[f"{d}, two silent"]["with Clear"] > 0 for d in ("compact", "comfortable")),
        f"in both densities the actions menu stays {AWAY_PX} px or more from its card's Open terminal and Clear, and the open list stays inside its own card",
        found,
    )
    page.close()

def undo_sends_nothing(wall):
    page = open_app(wall)
    card = page.locator(WORKING_CARD).first
    name = card.locator(".name").inner_text()
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").click()
    confirm_end(page, name)
    page.wait_for_timeout(2000)
    card.locator(".undo").click()
    page.wait_for_timeout(6000)
    sent = page.evaluate(ENDS)
    gone = card.locator(".ending").is_hidden()
    note = card.locator(".note").text_content()
    back = page.evaluate("document.activeElement === document.querySelector('.card .menu:focus')")
    wall.check(not sent and gone and note == "" and back, "Undo within 5 s sends nothing, hands focus back to the menu and needs no message", [sent, gone, note, back])
    page.close()


def stray_enter_on_undo_undoes(wall):
    page = open_app(wall)
    card = page.locator(WORKING_CARD).first
    name = card.locator(".name").inner_text()
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").click()
    confirm_end(page, name)
    page.wait_for_timeout(300)
    page.keyboard.press("Enter")
    page.wait_for_timeout(6000)
    sent = page.evaluate(ENDS)
    wall.check(not sent, "a stray Enter after confirming lands on Undo and cancels the end", sent)
    page.close()


def interrupt_sends_once(wall):
    page = open_app(wall)
    card = page.locator(WORKING_CARD).first
    key = card.evaluate("c => c.dataset.key")
    open_menu(page, card)
    page.get_by_role("menuitem", name="Interrupt").click()
    page.wait_for_timeout(600)
    sent = calls(page, "interrupt_session")
    ended = page.evaluate(ENDS)
    note = card.locator(".note").inner_text()
    wall.check(sent == [["interrupt_session", {"id": key}]] and not ended and note == "ok", "Interrupt sends one interrupt_session and shows its line in the note", [sent, ended, note])
    page.close()


def end_cancelled_when_the_session_ends(wall):
    """A snapshot that ends the session while its undo window runs cancels the end."""
    page = open_app(wall)
    card = page.locator(WORKING_CARD).first
    key = card.evaluate("c => c.dataset.key")
    name = card.locator(".name").inner_text()
    card = page.locator(f'.card[data-key="{key}"]')  # by id: the working-card locator moves on once this one ends
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").click()
    confirm_end(page, name)
    page.wait_for_timeout(500)
    # Feed the same fleet with this session ended and the card's window still running.
    snapshot = json.loads(json.dumps(page.snapshot))
    for row in snapshot["sessions"]:
        if row["session_id"] == key:
            row["status"] = "ended"
    send(page, snapshot)
    hidden = card.locator(".ending").is_hidden()
    focus = page.evaluate("document.activeElement.dataset.key ?? document.activeElement.className")
    page.wait_for_timeout(5500)
    sent = page.evaluate(ENDS)
    menu_gone = menu_of(card).is_hidden()
    wall.check(hidden and not sent and menu_gone, "a session that ends during its undo window cancels the pending end", [hidden, sent, menu_gone])
    wall.check(focus == key, "focus on Undo moves to the card when its session ends", focus)
    # And a card that leaves the wall does too.
    card = page.locator(WORKING_CARD).first
    key = card.evaluate("c => c.dataset.key")
    name = card.locator(".name").inner_text()
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").click()
    confirm_end(page, name)
    page.wait_for_timeout(300)
    snapshot["sessions"] = [r for r in snapshot["sessions"] if r["session_id"] != key]
    send(page, snapshot)
    focus = page.evaluate("document.activeElement.id")
    page.wait_for_timeout(5500)
    sent = page.evaluate(ENDS)
    wall.check(not sent, "a card that leaves the wall during its undo window cancels the pending end", sent)
    wall.check(focus == "wall", "focus on Undo moves to the wall when its card leaves", focus)
    # A session that ends while its confirm is open closes it, and focus goes to the card.
    card = page.locator(WORKING_CARD).first
    key = card.evaluate("c => c.dataset.key")
    open_menu(page, card)
    page.get_by_role("menuitem", name="End session…").click()
    page.wait_for_function("document.getElementById('end-dialog').open")
    for row in snapshot["sessions"]:
        if row["session_id"] == key:
            row["status"] = "ended"
    send(page, snapshot)
    after = page.evaluate("[document.getElementById('end-dialog').open, document.activeElement.dataset.key ?? document.activeElement.className]")
    wall.check(after == [False, key], "a session that ends while its confirm is open closes it and focus goes to the card", after)
    page.close()


# ---- Wrapping up -------------------------------------------------------------

WRAPUP_SAMPLE = json.loads((ROOT / "scripts/fixtures/wrapup-demo.json").read_text())
BY_HAND = "Ask by hand: type /klepsydra-wrapup in its terminal"
# The demo fleet by route (wrapup.rs route() of each session's status, reason and place), in wall order;
# demo-8 has ended. Working with work out after its turn (9, 13, 14) sits idle at its prompt: typed now.
ROUTED = [
    ("Typed now", ["demo-9-bm_fable", "demo-5-bf_isabella", "demo-13-af_nicole", "demo-14-medallion"]),
    ("At the end of its turn", ["demo-2-af_bella", "demo-3-af_sarah", "demo-4-bf_alice", "demo-10-bm_george", "demo-16-af_kore"]),
    ("After you answer", ["demo-1-am_michael", "demo-11-am_fenrir", "demo-15-af_heart"]),
    (BY_HAND, ["demo-6-af_nova", "demo-7-af_aoede", "demo-12-af_alloy"]),
]
LIVE = [k for _, keys in ROUTED for k in keys]
# Live, in klepsydra's tmux with a Claude process: what End all ready can end.
ENDABLE = sorted(set(LIVE) - {"demo-6-af_nova", "demo-7-af_aoede", "demo-12-af_alloy"})
SHOWN = "() => Object.fromEntries([...document.querySelectorAll('.card')].map((c) => [c.dataset.key, c.querySelector('.wrapup').hidden ? null : c.querySelector('.wrapup').textContent]))"
BAR = """() => {
  const vis = (sel) => { const e = document.querySelector(sel); return !e.closest('[hidden]') && e.getBoundingClientRect().height > 0; };
  return { bar: vis('.wrapup-bar'), count: document.querySelector('.wrapup-count').textContent, safe: vis('.wrapup-safe'), stop: vis('#wrapup-stop'), endAll: vis('#end-ready') };
}"""


def with_wrapup(snapshot, answers, until_in=300):
    """`snapshot` with a request made five minutes ago, `until_in` s left to answer, and `answers` (id -> answer) on its sessions."""
    import time

    now = int(time.time())
    snap = json.loads(json.dumps(snapshot))
    live = [r["session_id"] for r in snap["sessions"] if r["status"] != "ended"]
    snap["wrapup"] = {"id": str(now * 1000), "at": now - 300, "until": now + until_in, "ids": live}
    for row in snap["sessions"]:
        row.pop("wrapup", None)
        if row["session_id"] in answers:
            answer = answers[row["session_id"]]
            # A settled answer's turn ended just now, after its prompt.
            row["wrapup"] = {**answer, "at": now, **({"settled_at": now} if "settled_at" in answer else {})}
    return snap


def calm(snapshot):
    """`snapshot` with every live session idle at its prompt: only those can count ready."""
    snap = json.loads(json.dumps(snapshot))
    for row in snap["sessions"]:
        if row["status"] != "ended":
            row.update({"status": "done", "reason": None})
    return snap


def arrived(snapshot, key="demo-99-new"):
    """`snapshot` with one more live session, unasked and unready."""
    snap = json.loads(json.dumps(snapshot))
    row = json.loads(json.dumps(next(r for r in snap["sessions"] if r["session_id"] == "demo-2-af_bella")))
    row.update({"session_id": key, "name": "late arrival"})
    row.pop("wrapup", None)
    snap["sessions"].append(row)
    return snap


def feed(page, snapshot):
    page.evaluate("(s) => window.__channel.onmessage(s)", snapshot)
    drawn(page)
    page.wait_for_timeout(200)


def all_ready():
    return {k: {"state": "ready", "settled_at": 0} for k in LIVE}


def names_by_key(page):
    """Each card as the confirms list it: its name, and its repo."""
    repos = {r["session_id"]: (r.get("where") or {}).get("repo") for r in page.snapshot["sessions"]}
    names = page.evaluate("() => Object.fromEntries([...document.querySelectorAll('.card')].map((c) => [c.dataset.key, c.querySelector('.name').textContent]))")
    return {k: f"{n} in {repos[k]}" if repos.get(k) else n for k, n in names.items()}


DIALOG = """() => {
  const d = document.getElementById('end-dialog');
  return {
    open: d.open, kind: d.dataset.kind, role: d.getAttribute('role'),
    title: document.getElementById('end-title').textContent,
    text: d.querySelector('.end-what').textContent,
    groups: [...d.querySelectorAll('.end-list ul')].map((ul) => [ul.previousElementSibling?.tagName === 'H3' ? ul.previousElementSibling.textContent : null, [...ul.children].map((li) => li.textContent)]),
    confirm: d.querySelector('.end-confirm').textContent,
    armed: d.querySelector('.end-confirm').getAttribute('aria-disabled') !== 'true',
    focus: document.activeElement.className,
  };
}"""


NATIVE_KEYS = ("demo-1-am_michael", "demo-2-af_bella", "demo-5-bf_isabella")  # needs_you, working, done


def native_flag_reaches_the_cards(wall):
    """A native Linux snapshot (native: true) offers its null-distro sessions End, Interrupt and an
    unnamed Jump styled like any other; the same snapshot with native false (what Windows sends) or
    without the flag (an older app) offers none of them."""
    page = open_app(wall, keep=lambda s: s["session_id"] in NATIVE_KEYS)
    base = json.loads(json.dumps(page.snapshot))
    for row in base["sessions"]:
        row["distro"] = None  # the hook records none on native Linux
        if row["session_id"] != "demo-2-af_bella":
            row["name"] = None  # unnamed: Jump finds it by its pane alone
    state = """() => Object.fromEntries([...document.querySelectorAll('.card')].map((c) => [c.dataset.key, {
      menu: !c.querySelector('.menu').hidden,
      jump: !('off' in c.querySelector('.jump').dataset),
      kind: c.querySelector('.jump').dataset.kind,
    }]))"""
    for native in (True, False, None):
        snap = json.loads(json.dumps(base))
        if native is not None:
            snap["native"] = native
        at = " (flag missing)" if native is None else f" (native: {native})"
        send(page, snap)
        got = page.evaluate(state)
        kinds = {k: got[k]["kind"] for k in NATIVE_KEYS}
        menus = {k: got[k]["menu"] for k in NATIVE_KEYS}
        jumps = {k: got[k]["jump"] for k in ("demo-1-am_michael", "demo-5-bf_isabella")}
        if native:
            wall.check(all(menus.values()), "every null-distro session in klepsydra's tmux gets the actions menu" + at, menus)
            wall.check(all(jumps.values()) and kinds["demo-1-am_michael"] == "needs" and kinds["demo-5-bf_isabella"] in ("accent", "plain"),
                       "an unnamed session's Open terminal is on, filled when it needs you, marked otherwise" + at, [jumps, kinds])
            open_menu(page, page.locator(".card[data-key='demo-2-af_bella']"))
            items = page.evaluate(
                "[...document.querySelectorAll('#session-menu [role=menuitem]')].filter((i) => !i.hidden).map((i) => i.textContent.trim())"
            )
            page.keyboard.press("Escape")
            wall.check(items == ["Interrupt", "End session…"], "a working null-distro card offers Interrupt and End" + at, items)
        else:
            wall.check(not any(menus.values()), "through wsl.exe a session with no distro gets no actions menu" + at, menus)
            wall.check(not any(jumps.values()) and kinds["demo-1-am_michael"] == "off" and kinds["demo-5-bf_isabella"] == "off",
                       "through wsl.exe an unnamed session with no distro cannot be jumped to" + at, [jumps, kinds])
    page.close()


def wrapup_dialogs_close_on_change(wall):
    """A confirm that no longer describes the wall closes: a session arrives, or one stops being ready."""
    page = open_app(wall)
    closed = "!document.getElementById('end-dialog').open"
    snap = with_wrapup(calm(page.snapshot), all_ready())
    feed(page, snap)
    page.click("#end-ready")
    page.wait_for_function("document.getElementById('end-dialog').open")
    late = arrived(snap)
    feed(page, late)
    page.wait_for_selector('.card[data-key="demo-99-new"]', state="attached")  # it slides in: the page changes once the old frame is captured
    gone = [page.evaluate(closed), page.evaluate(BAR)["endAll"]]
    lines = page.evaluate(SHOWN)
    wall.check(gone == [True, False] and lines["demo-99-new"] == "Not asked", "End all ready closes when an unasked, unready session arrives, and is no longer offered", [gone, lines["demo-99-new"]])
    feed(page, snap)
    page.click("#end-ready")
    page.wait_for_function("document.getElementById('end-dialog').open")
    again = json.loads(json.dumps(snap))
    for row in again["sessions"]:
        if row["session_id"] == "demo-5-bf_isabella":
            row["prompt"] = {"text": "one more thing", "at": row["wrapup"]["at"] + 5}
    feed(page, again)
    stale = [page.evaluate(closed), page.evaluate(SHOWN)["demo-5-bf_isabella"], page.evaluate(BAR)["safe"]]
    wall.check(stale == [True, "Worked since it answered; once idle, ask again: /klepsydra-wrapup", False], "a ready session prompted again says to ask again, closes End all ready and withdraws Safe to restart", stale)
    page.wait_for_timeout(5600)
    wall.check(not page.evaluate(ENDS), "none of it sent end_session", page.evaluate(ENDS))
    page.close()
    # Its button goes away with it: the focus goes to a card, where Enter does nothing.
    page = open_app(wall, motion="reduce")
    snap = with_wrapup(calm(page.snapshot), all_ready())
    feed(page, snap)
    page.click("#end-ready")
    page.wait_for_function("document.getElementById('end-dialog').open")
    feed(page, arrived(snap))
    got = [page.evaluate(closed), page.evaluate("document.activeElement.classList.contains('card')")]
    wall.check(got == [True, True], "End all ready closed by itself leaves the focus on a card", got)
    page.close()


def wrapup_cards_and_bar(wall):
    """Each card's line, in both densities and clear of its text; the bar's count, Stop wrap-up and Safe to restart."""
    page = open_app(wall)
    feed(page, with_wrapup(page.snapshot, WRAPUP_SAMPLE["answers"]))
    lines = page.evaluate(SHOWN)
    reason = WRAPUP_SAMPLE["answers"]["demo-4-bf_alice"]["reason"]
    want = {
        "demo-5-bf_isabella": "Ready",
        "demo-2-af_bella": "Finishing its turn",
        "demo-9-bm_fable": "Ready once its background work ends",
        "demo-3-af_sarah": "Wrapping up…",
        "demo-4-bf_alice": f"Not ready: {reason}",
        "demo-1-am_michael": "Answer it first; it wraps up after",
        "demo-10-bm_george": "Wraps up when this turn ends",
        "demo-6-af_nova": "Ask by hand: /klepsydra-wrapup",
        "demo-8-am_puck": None,
    }
    wall.check(all(lines[k] == v for k, v in want.items()), "each card reads its answer, its route or nothing once ended", {k: lines[k] for k in want})
    label = page.evaluate("document.querySelector('.card[data-key=\"demo-4-bf_alice\"]').getAttribute('aria-label')")
    wall.check(label.endswith(f"Not ready: {reason}"), "the line is in the card's accessible name", label)
    bar = page.evaluate(BAR)
    wall.check(bar == {"bar": True, "count": "1 of 15 ready", "safe": False, "stop": True, "endAll": False}, "the bar counts only settled, idle sessions and offers Stop wrap-up only", bar)
    for density in ("compact", "comfortable"):
        pick(page, density)
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(
            """() => {
          const hit = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
          const out = { shown: 0, bad: [] };
          for (const card of document.querySelectorAll('.card')) {
            const line = card.querySelector('.wrapup');
            if (line.hidden) continue;
            const l = line.getBoundingClientRect();
            if (!l.height || getComputedStyle(line).display === 'none') { out.bad.push(card.dataset.key + ' unseen'); continue; }
            out.shown++;
            if (l.bottom > card.getBoundingClientRect().bottom + 0.5) out.bad.push(card.dataset.key + ' outside');
            for (const el of card.querySelectorAll('.said p, .ask, .meta, .name, .task, .pill, .jump, .ledger-line, .why, .note')) {
              const r = el.getBoundingClientRect();
              if (r.width && r.height && getComputedStyle(el).display !== 'none' && hit(l, r)) out.bad.push(card.dataset.key + ' ' + el.className);
            }
          }
          return out;
        }"""
        )
        wall.check(got["shown"] == 15 and not got["bad"], f"every live card's line shows {density}, clear of its text", got)
    page.click("#wrapup-stop")
    page.wait_for_timeout(200)
    wall.check(len(calls(page, "cancel_wrapup")) == 1, "Stop wrap-up calls cancel_wrapup once", calls(page, "cancel_wrapup"))
    feed(page, with_wrapup(calm(page.snapshot), all_ready()))
    bar = page.evaluate(BAR)
    said = page.evaluate("document.getElementById('live').textContent")
    wall.check(bar == {"bar": True, "count": "15 of 15 ready", "safe": True, "stop": True, "endAll": True} and "Safe to restart" in said, "every live card ready: Safe to restart, announced, and End all ready sessions…", [bar, said])
    one = dict(all_ready())
    one["demo-3-af_sarah"] = {"state": "blocked", "reason": "a build", "settled_at": 0}
    feed(page, with_wrapup(calm(page.snapshot), one))
    bar = page.evaluate(BAR)
    wall.check(not bar["safe"] and not bar["endAll"] and bar["count"] == "14 of 15 ready", "one not ready takes both away", bar)
    feed(page, with_wrapup(page.snapshot, WRAPUP_SAMPLE["answers"], until_in=-10))
    lines = page.evaluate(SHOWN)
    bar = page.evaluate(BAR)
    wall.check(
        not bar["stop"] and lines["demo-3-af_sarah"] == "No answer" and lines["demo-1-am_michael"] == "No answer" and lines["demo-5-bf_isabella"] == "Ready",
        "past its window no Stop wrap-up, and silence reads No answer, never ready",
        [bar, lines["demo-3-af_sarah"], lines["demo-5-bf_isabella"]],
    )
    snap = json.loads(json.dumps(page.snapshot))
    feed(page, snap)
    wall.check(page.evaluate(BAR)["bar"] is False and not any(page.evaluate(SHOWN).values()), "with no request the bar and the cards say nothing of it", page.evaluate(BAR))
    page.close()


def wrapup_demo_in_browser(wall):
    """?demo&wrapup shows the sample request outside the app; its buttons stay with the app."""
    page = wall.open(1920, 1000, 16, query="&wrapup")
    bar = page.evaluate(BAR)
    lines = page.evaluate(SHOWN)
    wall.check(bar["count"] == "1 of 15 ready" and not bar["stop"] and lines["demo-4-bf_alice"].startswith("Not ready: ") and lines["demo-5-bf_isabella"] == "Ready", "the demo carries a request and its answers", [bar, lines["demo-4-bf_alice"]])
    page.close()


def end_all_ready(wall):
    """One confirm names every session it ends; each card then runs its own undo window."""
    page = open_app(wall)
    feed(page, with_wrapup(calm(page.snapshot), all_ready()))
    names = names_by_key(page)
    page.click("#end-ready")
    page.wait_for_function("document.getElementById('end-dialog').open")
    got = page.evaluate(DIALOG)
    order = [k for k in LIVE if k in ENDABLE]
    wall_order = page.evaluate("[...document.querySelectorAll('.card')].map((c) => c.dataset.key)")
    want = [names[k] for k in wall_order if k in ENDABLE]
    wall.check(
        got["kind"] == "end" and got["title"] == "End 12 sessions?" and got["confirm"] == "End 12 sessions" and got["groups"] == [[None, want]]
        and "Not listed: 3 sessions outside klepsydra's tmux" in got["text"] and got["focus"] == "end-cancel" and not got["armed"] and len(order) == 12,
        "End all ready names each session it ends and the rest it cannot, Cancel focused",
        got,
    )
    page.wait_for_selector(".end-confirm:not([aria-disabled='true'])")
    page.get_by_role("button", name="End 12 sessions").click()
    page.wait_for_timeout(300)
    state = page.evaluate("() => [...document.querySelectorAll('.card')].filter((c) => !c.querySelector('.ending').hidden).map((c) => c.dataset.key).sort()")
    focus = page.evaluate("document.activeElement.className")
    wall.check(state == ENDABLE and not page.evaluate(ENDS) and focus == "undo" and not page.evaluate(BAR)["endAll"], "confirming opens every card's own undo window, sends nothing yet, and puts focus on an Undo", [len(state), focus])
    page.locator('.card[data-key="demo-2-af_bella"] .undo').click()
    page.wait_for_timeout(5300)
    sent = sorted(a["id"] for _, a in page.evaluate(ENDS))
    wall.check(sent == [k for k in ENDABLE if k != "demo-2-af_bella"], "after 5 s each end goes out once; the one undone stays", sent)
    page.close()


def ended(snapshot):
    """`snapshot` with every session ended, as after End all ready sessions."""
    snap = json.loads(json.dumps(snapshot))
    for row in snap["sessions"]:
        row.update({"status": "ended", "reason": "exited"})
    return snap


def wrapup_after_every_end(wall):
    """Once every session has ended under a request, the bar says so and keeps
    Safe to restart beside the empty state, never "0 of 0 ready"."""
    want = {"bar": True, "count": "Every session has ended", "safe": True, "stop": True, "endAll": False}
    page = open_app(wall)
    snap = with_wrapup(calm(page.snapshot), all_ready())
    feed(page, snap)
    feed(page, ended(snap))
    bar = page.evaluate(BAR)
    empty = page.evaluate("document.getElementById('empty').checkVisibility()")
    wall.check(bar == want and empty, "End all ready, then every card ends: Safe to restart stays beside the empty state", [bar, empty])
    feed(page, {**snap, "sessions": []})
    wall.check(page.evaluate(BAR) == want, "and stays once the ended cards are cleared", page.evaluate(BAR))
    page.close()
    page = open_app(wall)
    snap = with_wrapup(page.snapshot, WRAPUP_SAMPLE["answers"])
    feed(page, snap)
    feed(page, ended(snap))
    said = page.evaluate("document.getElementById('live').textContent")
    wall.check(page.evaluate(BAR) == want and "Every session has ended. Safe to restart" in said, "sessions that end before they are ready: the live region says Safe to restart", said)
    page.close()


# A third of a second of 24 kHz silence, as keryx keeps a reply clip.
WAV_JS = """() => {
  const n = 8000, b = new DataView(new ArrayBuffer(44 + n * 2));
  const s = (o, t) => [...t].forEach((c, i) => b.setUint8(o + i, c.charCodeAt(0)));
  s(0, 'RIFF'); b.setUint32(4, 36 + n * 2, true); s(8, 'WAVEfmt '); b.setUint32(16, 16, true);
  b.setUint16(20, 1, true); b.setUint16(22, 1, true); b.setUint32(24, 24000, true); b.setUint32(28, 48000, true);
  b.setUint16(32, 2, true); b.setUint16(34, 16, true); s(36, 'data'); b.setUint32(40, n * 2, true);
  return b.buffer;
}"""


def reply_buttons(wall):
    """A card keryx kept a reply for has a play button by its reply; a press
    reads that session's clip through reply_clip and plays it, Stop while it
    plays, Play again once it ends or is pressed; a card without one has none."""
    page = open_app(wall)
    page.evaluate(f"window.__clip = {WAV_JS}")
    page.evaluate("""() => {
      const audio = document.getElementById('reply-audio');
      window.__audioPlayed = false;
      audio.play = () => { window.__audioPlayed = true; return Promise.resolve(); };
      audio.pause = () => {};
    }""")
    want = sorted(s["session_id"] for s in page.snapshot["sessions"] if "reply_at" in s)
    shown = page.evaluate("[...document.querySelectorAll('.card')].filter((c) => c.querySelector('.play').checkVisibility()).map((c) => c.dataset.key).sort()")
    wall.check(shown == want and len(want) == 10, "a play button on exactly the cards keryx kept a reply for", [len(shown), len(want)])
    key = want[0]
    button = page.locator(f'.card[data-key="{key}"] .play')
    name = page.locator(f'.card[data-key="{key}"] .name').text_content()
    before = button.get_attribute("aria-label")
    button.click()
    page.wait_for_function("window.__audioPlayed")
    page.wait_for_selector(f'.card[data-key="{key}"] .play.playing')
    during = button.get_attribute("aria-label")
    sent = page.evaluate("window.__calls.filter(([c]) => c === 'reply_clip')")
    src = page.evaluate("document.getElementById('reply-audio').src")
    # Read before `ended`, which revokes the URL: the blob is the clip's WAV.
    blob = page.evaluate("""async (src) => {
      const b = await (await fetch(src)).blob();
      const head = new Uint8Array(await b.slice(0, 12).arrayBuffer());
      return [b.type, String.fromCharCode(...head.subarray(0, 4)), String.fromCharCode(...head.subarray(8, 12))];
    }""", src)
    page.evaluate("document.getElementById('reply-audio').dispatchEvent(new Event('ended'))")
    page.wait_for_selector(f'.card[data-key="{key}"] .play:not(.playing)')
    wall.check(
        before == f"Play {name}'s last reply"
        and during == f"Stop {name}'s reply"
        and sent == [["reply_clip", {"id": key}]]
        and src.startswith("blob:")
        and blob == ["audio/wav", "RIFF", "WAVE"],
        "a press reads that session's clip and calls play() on its WAV, Stop while it plays, Play once it ends",
        [before, during, sent, src, blob],
    )
    page.evaluate("window.__clip = null")
    button.click()
    page.wait_for_function(f"document.querySelector('.card[data-key=\"{key}\"] .note').textContent.startsWith('Could not play')")
    wall.check(not page.locator(f'.card[data-key="{key}"] .play.playing').count(), "a clip that cannot be read says so and plays nothing", page.locator(f'.card[data-key="{key}"] .note').text_content())
    none = next(s["session_id"] for s in page.snapshot["sessions"] if "reply_at" not in s and s.get("reply"))
    line = page.evaluate(f"[document.querySelector('.card[data-key=\"{none}\"] .play').checkVisibility(), document.querySelector('.card[data-key=\"{none}\"] .reply').checkVisibility()]")
    wall.check(line == [False, True], "a card without a clip keeps its reply and has no button", line)
    page.close()


def bulk_end_waits_on_ready(wall):
    """A session that goes back to work inside End all ready's undo window is not ended; the rest are."""
    page = open_app(wall)
    snap = with_wrapup(calm(page.snapshot), all_ready())
    feed(page, snap)
    page.click("#end-ready")
    page.wait_for_selector(".end-confirm:not([aria-disabled='true'])")
    page.get_by_role("button", name="End 12 sessions").click()
    page.wait_for_timeout(1000)
    again = json.loads(json.dumps(snap))
    for row in again["sessions"]:
        if row["session_id"] == "demo-5-bf_isabella":
            row["status"] = "working"
            row["status_at"] = row["wrapup"]["at"] + 5
            row["prompt"] = {"text": "one more thing", "at": row["wrapup"]["at"] + 5}
    feed(page, again)
    card = '.card[data-key="demo-5-bf_isabella"]'
    name = page.evaluate(f"document.querySelector('{card} .name').textContent")
    state = page.evaluate(f"[document.querySelector('{card} .ending').hidden, document.querySelector('{card} .note').textContent]")
    wall.check(state == [True, f"{name} is no longer ready; not ended"], "its undo window closes at once, and its card says why", state)
    page.wait_for_timeout(4600)
    sent = sorted(a["id"] for _, a in page.evaluate(ENDS))
    wall.check(sent == [k for k in ENDABLE if k != "demo-5-bf_isabella"], "the others still end; the one working again never gets end_session", sent)
    page.close()


def one_click_or_key_never_ends_all(wall):
    """The hard rule on the bulk path: no click or key short of the armed confirm sends end_session."""
    page = open_app(wall)
    feed(page, with_wrapup(calm(page.snapshot), all_ready()))
    log = []
    dialog_open = "document.getElementById('end-dialog').open"
    page.click("#end-ready")
    page.wait_for_function(dialog_open)
    log.append(("click End all ready…", page.evaluate("document.activeElement.className")))
    page.keyboard.press("Escape")
    page.wait_for_function("!" + dialog_open)
    page.locator('.card[data-key="demo-5-bf_isabella"]').evaluate("c => c.focus()")
    page.keyboard.press("Enter")
    page.keyboard.press("Space")
    log.append(("Enter and Space on a card", page.evaluate(dialog_open)))
    for key_ in ("Enter", "Space"):
        page.locator("#end-ready").focus()
        page.keyboard.press(key_)
        page.wait_for_function(dialog_open)
        page.keyboard.press(key_)  # right after it opens: Cancel
        page.wait_for_function("!" + dialog_open)
        log.append((f"{key_} twice on End all ready…", page.evaluate("document.activeElement.id")))
    page.click("#end-ready")
    page.wait_for_timeout(200)
    page.locator(".end-confirm").click(force=True)
    log.append(("a click on its button inside ARM_MS", page.evaluate(dialog_open)))
    page.keyboard.press("Escape")
    page.wait_for_function("!" + dialog_open)
    page.click("#end-ready")
    page.wait_for_selector(".end-confirm:not([aria-disabled='true'])")  # past a double-click's reach
    page.mouse.click(5, 5)
    page.wait_for_function("!" + dialog_open)
    log.append(("backdrop click", False))
    page.locator("#end-ready").dblclick()
    page.wait_for_timeout(200)
    log.append(("double-click on End all ready…", page.evaluate(dialog_open)))
    page.keyboard.press("Escape")
    page.wait_for_timeout(6500)
    ended = page.evaluate(ENDS)
    showing = page.evaluate("[...document.querySelectorAll('.ending')].some((e) => !e.hidden)")
    focus_ok = log[0][1] == "end-cancel" and log[2][1] == "end-ready" and log[3][1] == "end-ready" and log[4][1] is True
    wall.check(not ended and not showing and focus_ok, "no single click or key on the bulk path sends end_session or starts an undo window", [ended, showing, log])
    page.close()


def open_portrait(page):
    page.locator(OPENER).first.click()
    page.wait_for_function("document.getElementById('portrait').open")


LEDGER_STATE = """() => {
  const d = document.getElementById('ledger');
  const r = d.getBoundingClientRect();
  const box = (el) => {
    if (!el || !el.checkVisibility()) return null;
    const b = el.getBoundingClientRect();
    return [Math.round(b.left), Math.round(b.top), Math.round(b.right), Math.round(b.bottom)];
  };
  const lt = document.getElementById('ledger-tab');
  const cards = [...document.querySelectorAll('#wall .card')].map((c) => c.getBoundingClientRect());
  const covers = (t) => !!t && cards.some((c) => c.left < t[2] && c.right > t[0] && c.top < t[3] && c.bottom > t[1]);
  const hit = (el, t) => {
    if (!t) return false;
    const h = document.elementFromPoint((t[0] + t[2]) / 2, (t[1] + t[3]) / 2);
    return !!h && el.contains(h);
  };
  const tab = box(lt);
  return {
    open: d.open,
    modal: d.matches(':modal'),
    mode: d.dataset.mode ?? null,
    width: Math.round(r.width),
    left: Math.round(r.left),
    view: localStorage.getItem('klepsydra.ledger.view'),
    stored: localStorage.getItem('klepsydra.side.width'),
    text: localStorage.getItem('klepsydra.side.text'),
    zoom: d.querySelector('.side-content').style.zoom,
    says: d.querySelector('.side-live').textContent,
    tab,
    tabName: lt.getAttribute('aria-label'),
    tabHit: hit(lt, tab),
    tabCovers: covers(tab),
    cardsRight: Math.round(Math.max(...cards.map((c) => c.right))),
    wallRight: Math.round(document.getElementById('wall').getBoundingClientRect().right),
    edge: document.documentElement.clientWidth,
    mid: innerHeight / 2,
    expanded: document.getElementById('ledger-open').getAttribute('aria-expanded'),
    active: document.activeElement.id || document.activeElement.className,
    hscroll: document.documentElement.scrollWidth > innerWidth,
    docked: document.body.classList.contains('side-docked'),
    full: d.querySelector('.side-expand').getAttribute('aria-pressed'),
    now: Number(d.querySelector('[role=separator]').getAttribute('aria-valuenow')),
    scope: d.querySelector('.scope')?.textContent ?? null,
  };
}"""
LEDGER_SHUT = "!document.getElementById('ledger').open && document.getElementById('ledger-open').getAttribute('aria-expanded') === 'false'"
LEDGER_READ = "#ledger[open] .ledger-content table"


def press_ledger(page):
    """Press the Ledger's button, in the bar or, where the bar has no room for it, under More; the id of the one in the bar, which has the focus again when the Ledger shuts."""
    if page.locator("#ledger-open").is_visible():
        page.click("#ledger-open")
        return "ledger-open"
    page.click("#more-open")
    page.click("#more-menu [data-for=ledger-open]")
    return "more-open"


def ledger_grip(page):
    return browser_suite.grip(page, "ledger", 300)


def tabs_stacked(st):
    """The Ledger's shut tab on the right edge, clear of the cards and clickable."""
    t = st["tab"]
    return (
        t is not None
        and t[2] == st["edge"]
        and min(t[2] - t[0], t[3] - t[1]) >= 24
        and st["tabName"] == "Open Ledger"
        and st["tabHit"]
        and not st["tabCovers"]
        and st["cardsRight"] <= t[0]
        and not st["hscroll"]
    )


def drag(page, grip, to_x, steps=15):
    x, y = grip
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(to_x, y, steps=steps)
    page.wait_for_timeout(100)


def ledger_docks_wide_and_is_a_dialog_narrow(wall):
    """At 1920 the Ledger button docks the Ledger beside the wall, which gives
    up its room; at 945 it is a 600 px modal dialog. Either way it opens with
    focus on its title and Esc shuts it with focus back on the button."""
    for width, modal in ((1920, False), (945, True)):
        page = wall.open(width, 1000, 16 if width == 1920 else 8)
        page.focus("#ledger-open")
        page.keyboard.press("Enter")
        page.wait_for_selector(LEDGER_READ)
        page.wait_for_timeout(SETTLE_MS)
        st = page.evaluate(LEDGER_STATE)
        ok = (
            st["open"] and st["modal"] is modal and st["mode"] == ("modal" if modal else "docked")
            and st["expanded"] == "true" and st["active"] == "ledger-title" and not st["hscroll"]
            and st["width"] == (600 if modal else 480)
            and (modal or (st["docked"] and st["wallRight"] <= st["left"]))
            and page.get_by_role("dialog", name="Ledger").count() == 1
        )
        wall.check(ok, f"at {width} px the Ledger opens {'as a modal dialog' if modal else 'docked beside the wall'}", st)
        page.keyboard.press("Escape")
        page.wait_for_function(LEDGER_SHUT)
        shut = page.evaluate(LEDGER_STATE)
        wall.check(
            shut["active"] == "ledger-open" and not shut["docked"] and shut["view"] == "shut",
            f"at {width} px Esc shuts the Ledger, the wall gets its room back and focus returns to the button",
            shut,
        )
        page.close()


def ledger_gives_auto_its_room(wall):
    """Docked, the Ledger narrows the wall and Auto measures the narrower wall:
    twelve comfortable cards fit 1920 but not 1440, so it turns compact and
    never scrolls. A drag of its separator measures once, on release."""
    page = wall.open(1920, 1000, 12)
    before = page.evaluate(STATE)
    press_ledger(page)
    page.wait_for_selector(LEDGER_READ)
    page.wait_for_timeout(SETTLE_MS)
    page.wait_for_function("document.getElementById('wall').dataset.density === 'compact'")  # Auto looks once the Ledger has slid in
    docked = page.evaluate(STATE)
    wall.check(
        before["density"] == "comfortable" and docked["density"] == "compact" and not docked["scrolls"],
        "with the Ledger docked Auto measures the narrower wall: compact, no scroll",
        [before, docked],
    )
    page.route("**/fleet-demo.json", lambda _: None)  # no new snapshot from here: only the drag may ask for a measure
    page.wait_for_timeout(SETTLE_MS)
    at_rest(page)
    page.evaluate("""() => {
      window.__measures = 0;
      // Each look at the smaller cards is taken on one unseen copy of the wall, put on the page once.
      const add = document.body.append;
      document.body.append = function (...nodes) { window.__measures += nodes.filter((n) => n.querySelector?.('.wall')).length; return add.apply(this, nodes); };
    }""")
    # To a wall where the orchestrator's card keeps its shape: where it takes its row, Auto looks once more.
    drag(page, ledger_grip(page), 1920 - 560, steps=20)
    page.wait_for_timeout(SETTLE_MS)
    during = page.evaluate("({ measures: window.__measures, stored: localStorage.getItem('klepsydra.side.width') })")
    page.mouse.up()
    page.wait_for_timeout(SETTLE_MS)
    after = page.evaluate("({ measures: window.__measures, stored: localStorage.getItem('klepsydra.side.width') })")
    wall.check(
        during["measures"] == 0 and during["stored"] is None and abs(int(after["stored"] or 0) - 560) <= 2 and after["measures"] == 1,
        "a drag of the Ledger's separator stores its width and measures Auto once, on release",
        [during, after],
    )
    # Narrower still the orchestrator's card takes its row, the wall's height changes, and Auto looks
    # once more, then rests.
    page.evaluate("window.__measures = 0")
    drag(page, ledger_grip(page), 1920 - 680, steps=5)
    page.mouse.up()
    page.wait_for_timeout(SETTLE_MS * 3)
    into = page.evaluate(STATE) | {"measures": page.evaluate("window.__measures")}
    wall.check(not into["scrolls"] and 1 <= into["measures"] <= 2, "a drag into the split view's width settles in two measures", into)
    page.close()


def a_drag_outlasts_the_updates(wall):
    """Between the last move of a drag and its release the wall hears new sessions, What's new and the counts, and a
    session starts to need you, for which Needs you opens by itself: the drag still lands, and a message says who instead.
    A drawer asked for by key while the edge is held takes over, and the release of that edge brings nothing back."""
    said = "() => [...document.querySelectorAll('.side-panel[open]')].map((d) => [d.id, d.dataset.mode])"
    for to, want, kept in ((10, "full", 0), (1300, "docked", 620), (1915, "shut", 0)):
        page = open_app(wall)
        calm = json.loads(json.dumps(page.snapshot))
        for s in calm["sessions"]:
            s["status"] = "working" if s["status"] == "needs_you" else s["status"]
        page.evaluate("(s) => window.__channel.onmessage(s)", calm)
        page.click("#ledger-tab")
        page.wait_for_selector("#ledger[open]")
        x, y = ledger_grip(page)
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(900, y, steps=5)
        page.mouse.move(to, y, steps=3)
        page.evaluate("([s, ci]) => { window.__channel.onmessage(s); window.__ci.onmessage(ci); window.__whatsnew.onmessage({ day: '2026-12-24', new: 0, changes: [] }); }", [page.snapshot, OPEN_WORK])
        laid(page)
        toast = page.evaluate("[...document.querySelectorAll('.rt-item')].map((t) => t.textContent).join()")
        page.mouse.up()
        page.wait_for_timeout(SETTLE_MS)
        got = [page.evaluate(said), page.evaluate("localStorage.getItem('klepsydra.side.width')"), "needs you" in toast]
        wall.check(got[0] == ([] if want == "shut" else [["ledger", want]]) and abs(int(got[1] or 0) - kept) <= 2 and got[2], f"a drag released at {to} px as a session starts to need you lands {want}, and a message says who", [got, toast])
        page.close()
    page = open_app(wall)
    page.click("#ledger-tab")
    page.wait_for_selector("#ledger[open]")
    drag(page, ledger_grip(page), 1300)
    page.keyboard.press("n")
    laid(page)
    page.mouse.move(1200, 300, steps=3)
    page.mouse.up()
    page.wait_for_timeout(SETTLE_MS)
    got = [page.evaluate(said), page.evaluate("localStorage.getItem('klepsydra.side.width')")]
    wall.check(got == [[["needs", "docked"]], None], "N with the Ledger's edge in hand opens Needs you, which stays when the edge is let go", got)
    page.close()


def ledger_snaps_by_drag(wall):
    """Dragged past half its minimum the Ledger snaps shut to its tab, focus on
    the tab and its width untouched; dragged near the left edge it fills the
    window as a modal; a drag back out of full docks it where it drops."""
    page = wall.open(1920, 1000, 16)
    page.click("#ledger-tab")
    page.wait_for_selector(LEDGER_READ)
    opened = page.evaluate(LEDGER_STATE)
    wall.check(
        opened["open"] and opened["mode"] == "docked" and opened["width"] == 480 and opened["tab"] is None
        and opened["active"] == "ledger-title" and opened["view"] == "docked",
        "a click on the Ledger's tab docks it and focuses its title; its tab goes while it holds the edge",
        opened,
    )
    drag(page, ledger_grip(page), 1920 - 170)
    least = page.evaluate(LEDGER_STATE)
    page.mouse.move(1920 - 150, 300, steps=4)
    page.wait_for_timeout(100)
    over = page.evaluate(LEDGER_STATE)
    page.mouse.move(1919, 300, steps=10)
    page.mouse.up()
    page.wait_for_timeout(SETTLE_MS)
    shut = page.evaluate(LEDGER_STATE)
    wall.check(
        least["width"] == 320 and over["width"] <= 1 and over["open"]
        and not shut["open"] and tabs_stacked(shut) and shut["view"] == "shut" and shut["stored"] is None
        and not shut["docked"] and shut["expanded"] == "false" and shut["active"] == "ledger-tab",
        "a drag stops at 320, previews shut past 160, and on release snaps shut, the width untouched and the focus on its tab",
        [least["width"], over["width"], shut],
    )
    page.click("#ledger-tab")
    page.wait_for_selector(LEDGER_READ)
    drag(page, ledger_grip(page), 340, steps=20)
    held = page.evaluate(LEDGER_STATE)
    over = page.evaluate("[...document.querySelectorAll('#ledger :is(.side-title, .side-close)')].map((e) => { const r = e.getBoundingClientRect(); return document.elementFromPoint(r.x + 8, r.y + 8)?.closest('#ledger') !== null; })")
    wall.check(over == [True, True], "previewed full, its title and its × lie over the bar", over)
    page.mouse.move(10, 300, steps=5)
    page.mouse.up()
    page.wait_for_timeout(SETTLE_MS)
    full = page.evaluate(LEDGER_STATE)
    wall.check(
        held["width"] == 1920 and full["open"] and full["modal"] and full["mode"] == "full" and full["width"] == 1920
        and full["left"] == 0 and full["full"] == "true" and full["view"] == "full"
        and full["stored"] is None and not full["hscroll"],
        "a drag past 350 px from the left previews full, and on release fills the window as a modal",
        [held["width"], full],
    )
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    esc = page.evaluate(LEDGER_STATE)
    browser_suite.expand(page, "ledger")
    page.wait_for_timeout(SETTLE_MS)
    drag(page, ledger_grip(page), 1100, steps=20)
    page.mouse.up()
    page.wait_for_timeout(SETTLE_MS)
    dropped = page.evaluate(LEDGER_STATE)
    wall.check(
        esc["mode"] == "docked" and not esc["modal"] and esc["width"] == 480 and esc["active"] == "ledger-title"
        and dropped["mode"] == "docked" and dropped["width"] == 820 and dropped["stored"] == "820"
        and dropped["active"] == "grip side-grip",
        "Esc in full docks it; a drag right out of full docks it where it drops, focus kept on its separator",
        [esc, dropped],
    )
    page.close()


def ledger_separator_snaps_by_keyboard(wall):
    """The Ledger's separator is the APG window splitter: Enter shuts it to its
    tab and Enter there restores it; Home at the narrowest shuts it, End at
    the widest fills the window, and Enter in full docks it."""
    page = wall.open(1920, 1000, 8)
    press_ledger(page)
    page.wait_for_selector(LEDGER_READ)
    sep = page.locator("#ledger [role=separator]")
    sep.focus()
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    wider = page.evaluate(LEDGER_STATE)
    page.keyboard.press("Enter")
    page.wait_for_timeout(SETTLE_MS)
    entered = page.evaluate(LEDGER_STATE)
    page.keyboard.press("Enter")
    page.wait_for_selector(LEDGER_READ)
    restored = page.evaluate(LEDGER_STATE)
    wall.check(
        wider["width"] == 512 and wider["stored"] == "512"
        and not entered["open"] and entered["active"] == "ledger-tab" and tabs_stacked(entered)
        and restored["open"] and restored["width"] == 512 and restored["active"] == "ledger-title",
        "arrows step its width; Enter on its separator shuts it to its tab, Enter on the tab restores it",
        [wider, entered, restored],
    )
    sep.focus()
    page.keyboard.press("Home")
    home = page.evaluate(LEDGER_STATE)
    page.keyboard.press("Home")
    page.wait_for_timeout(SETTLE_MS)
    home2 = page.evaluate(LEDGER_STATE)
    page.keyboard.press(" ")
    page.wait_for_selector(LEDGER_READ)
    spaced = page.evaluate(LEDGER_STATE)
    wall.check(
        home["now"] == 320 and home["open"] and not home2["open"] and home2["active"] == "ledger-tab"
        and home2["stored"] == "320" and spaced["open"] and spaced["width"] == 320,
        "Home reaches 320, a second Home shuts it, and Space on its tab reopens it at 320",
        [home, home2, spaced],
    )
    sep.focus()
    page.keyboard.press("End")
    end = page.evaluate(LEDGER_STATE)
    page.keyboard.press("End")
    page.wait_for_timeout(SETTLE_MS)
    end2 = page.evaluate(LEDGER_STATE)
    page.keyboard.press("Enter")
    page.wait_for_timeout(SETTLE_MS)
    out = page.evaluate(LEDGER_STATE)
    wall.check(
        end["now"] == 900 and not end["modal"]
        and end2["mode"] == "full" and end2["modal"] and end2["width"] == 1920 and end2["active"] == "grip side-grip"
        and out["mode"] == "docked" and out["width"] == 900 and out["active"] == "grip side-grip",
        "End reaches 900, a second End fills the window with focus kept on the separator, and Enter docks it again",
        [end, end2, out],
    )
    page.close()


def drawer_text_size(wall):
    """One text size for every drawer, 75% to 200%: Ctrl+= / Ctrl+- / Ctrl+0 step it while one is open, Ctrl+wheel over it
    too, Settings holds the same number, and the cards never change."""
    page = wall.open(1920, 1000, 8)
    page.keyboard.press("Control+Equal")
    closed = page.evaluate(LEDGER_STATE)
    wall.check(closed["zoom"] == "1" and closed["text"] is None, "with every drawer shut Ctrl+= changes nothing", closed)
    press_ledger(page)
    page.wait_for_selector(LEDGER_READ)
    page.wait_for_timeout(SETTLE_MS)
    def name():
        return page.evaluate("Math.round(document.querySelector('#wall .card .name').getBoundingClientRect().height * 10)")

    card_name = name()
    page.keyboard.press("Control+Equal")
    page.keyboard.press("Control+Equal")
    page.wait_for_function("document.querySelector('#ledger .side-live').textContent !== ''")
    up = page.evaluate(LEDGER_STATE)
    page.keyboard.press("Control+Minus")
    down = page.evaluate(LEDGER_STATE)["zoom"]
    page.keyboard.press("Control+0")
    reset = page.evaluate(LEDGER_STATE)
    wall.check(
        up["zoom"] == "1.25" and "125%" in up["says"] and up["text"] == "1.25"
        and name() == card_name and down == "1.1" and reset["zoom"] == "1" and reset["text"] == "1",
        "Ctrl+= steps the drawer's text to 110% then 125%, and says so, Ctrl+- back, Ctrl+0 resets; the cards keep their size",
        [up, down, reset],
    )
    for _ in range(7):
        page.keyboard.press("Control+Equal")
    most = page.evaluate(LEDGER_STATE)
    page.keyboard.press("Control+0")
    for _ in range(5):
        page.keyboard.press("Control+Minus")
    least = page.evaluate(LEDGER_STATE)
    wall.check(most["zoom"] == "2" and not most["hscroll"] and least["zoom"] == "0.75", "it stops at 200% and at 75%; nothing scrolls sideways", [most, least])
    page.keyboard.press("Control+0")
    box = page.locator("#ledger .side-content").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 40)
    page.keyboard.down("Control")
    page.mouse.wheel(0, -100)
    page.wait_for_timeout(150)
    page.mouse.wheel(0, -100)
    page.keyboard.up("Control")
    page.wait_for_timeout(100)
    wheeled = page.evaluate(LEDGER_STATE)["zoom"]
    wall.check(wheeled == "1.25", "Ctrl+wheel over the drawer steps a notch at a time", wheeled)
    sizes = "['needs', 'ledger', 'work'].map((id) => document.querySelector(`#${id} .side-content`).style.zoom)"
    every = page.evaluate(sizes)
    page.keyboard.press("Control+,")
    page.wait_for_selector("#row-drawer_text select")
    shown = page.evaluate("document.querySelector('#row-drawer_text select').selectedOptions[0].textContent")
    page.select_option("#row-drawer_text select", "1.5")
    page.click("#settings-back")
    page.wait_for_selector(LEDGER_READ)
    picked = [page.evaluate(sizes), page.evaluate(LEDGER_STATE)["text"]]
    wall.check(every == ["1.25"] * 3 and shown == "125%" and picked == [["1.5"] * 3, "1.5"], "every drawer has the one size, Settings shows it, and one picked there is every drawer's", [every, shown, picked])
    page.close()
    page = wall.open(945, 1000, 8)
    press_ledger(page)
    page.wait_for_selector(LEDGER_READ)
    page.keyboard.press("Control+Equal")
    modal = page.evaluate(LEDGER_STATE)
    wall.check(modal["zoom"] == "1.1" and modal["modal"], "as a dialog at 945 px the keys work", modal)
    page.close()


def ledger_chip_opens_on_a_session(wall):
    """A card's chip opens the docked Ledger on that session; another chip
    while it is open turns it to that one; Close returns focus to the chip;
    the Ledger button shuts the open Ledger; a snapshot reads it again."""
    page = comfortable(wall, 1920, 16)  # the smallest cards have no chip
    kallos = page.locator(".card[data-key='demo-2-af_bella'] .chip")
    kallos.click()
    page.wait_for_selector("#ledger .scope")
    st = page.evaluate(LEDGER_STATE)
    wall.check(
        st["open"] and st["mode"] == "docked" and "Showing Kallos only" in (st["scope"] or "") and st["active"] == "ledger-title",
        "a chip opens the docked Ledger on its session, focus on the title",
        st,
    )
    other = page.locator(".card:not([data-key='demo-2-af_bella']) .chip:not([hidden])").first
    who = other.evaluate("(c) => c.closest('.card').querySelector('.name').textContent")
    other.click()
    page.wait_for_function("(who) => document.querySelector('#ledger .scope')?.textContent.includes(`Showing ${who} only`)", arg=who)
    turned = page.evaluate(LEDGER_STATE)
    # Full and back keep the session and the opener: docked to full is no shut.
    browser_suite.expand(page, "ledger")
    page.wait_for_timeout(SETTLE_MS)
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    turned["scope"] = page.evaluate("document.querySelector('#ledger .scope')?.textContent ?? null")
    page.click("#ledger .side-close")
    page.wait_for_function(LEDGER_SHUT)
    back = page.evaluate(ACTIVE)
    wall.check(
        turned["open"] and turned["active"] == "ledger-title" and f"Showing {who} only" in (turned["scope"] or "")
        and back["card"] == who and "chip" in back["cls"],
        "another chip turns the open Ledger to its session, which full and back keep; Close returns focus to that chip",
        [turned["scope"], back],
    )
    press_ledger(page)
    page.wait_for_selector(LEDGER_READ)
    unfiltered = page.evaluate(LEDGER_STATE)["scope"]
    seen = wall.ledger_requests
    waited = 0
    while wall.ledger_requests <= seen and waited < 20000:
        page.wait_for_timeout(250)
        waited += 250
    read_again = wall.ledger_requests > seen
    press_ledger(page)
    page.wait_for_function(LEDGER_SHUT)
    toggled = page.evaluate(LEDGER_STATE)
    wall.check(
        unfiltered is None and read_again and not toggled["open"] and toggled["active"] == "ledger-open",
        "the Ledger button opens it on every session (a closed filter is forgotten), a snapshot reads it again, and the button shuts it",
        [unfiltered, read_again, toggled],
    )
    page.close()


def ledger_old_and_narrow_state(wall):
    """Below the dock breakpoint a stored Ledger view starts shut, unforgotten,
    with no tab; docked is the 600 px dialog, full the whole window, and Esc
    steps back through them. A corrupt stored view or width is shut and 480."""
    def at(width, values):
        page = wall.browser.new_page(viewport={"width": width, "height": 1000})
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8")
        page.evaluate("(v) => { localStorage.clear(); for (const [k, x] of Object.entries(v)) localStorage.setItem(k, x); }", values)
        page.reload()
        page.wait_for_function("document.querySelectorAll('#wall > .card').length === 8")
        page.wait_for_timeout(SETTLE_MS)
        return page

    page = at(1920, {"klepsydra.ledger.view": "banana", "klepsydra.side.width": "abc", "klepsydra.side.text": "x"})
    bad = page.evaluate(LEDGER_STATE)
    page.click("#ledger-tab")
    page.wait_for_selector(LEDGER_READ)
    bad_open = page.evaluate(LEDGER_STATE)
    wall.check(not bad["open"] and tabs_stacked(bad) and bad_open["width"] == 480 and bad_open["zoom"] == "1", "a corrupt Ledger view is shut with its tab; a corrupt width opens at 480, a corrupt size at 100%", [bad, bad_open])
    page.close()
    page = at(1920, {"klepsydra.ledger.view": "docked", "klepsydra.side.width": "5000"})
    big = page.evaluate(LEDGER_STATE)
    wall.check(big["open"] and big["mode"] == "docked" and big["width"] == 900 and not big["hscroll"], "a stored docked Ledger reopens at load; a width past the maximum is held to 900", big)
    page.close()

    # What each drawer kept of its own before they shared one (#1072): the roomiest of each, until one is saved.
    page = at(1920, {"klepsydra.ledger.view": "docked", "klepsydra.needs.width": "400", "klepsydra.ledger.width": "620", "klepsydra.work.width": "560", "klepsydra.ledger.text": "1.1", "klepsydra.needs.text": "1.25"})
    page.wait_for_selector(LEDGER_READ)
    kept = page.evaluate(LEDGER_STATE)
    page.locator("#ledger [role=separator]").focus()
    page.keyboard.press("ArrowRight")
    page.keyboard.press("Control+Minus")
    page.reload()
    page.wait_for_selector(LEDGER_READ)
    after = page.evaluate(LEDGER_STATE)
    wall.check([kept["width"], kept["zoom"]] == [620, "1.25"] and [after["width"], after["zoom"], after["stored"], after["text"]] == [604, "1.1", "604", "1.1"],
               "the widest width and the largest text the drawers had of their own carry over, and the shared ones win once saved", [kept, after])
    page.close()

    page = at(945, {"klepsydra.ledger.view": "full", "klepsydra.side.width": "700"})
    start = page.evaluate(LEDGER_STATE)
    wall.check(not start["open"] and start["tab"] is None and start["view"] == "full", "at 945 a stored full Ledger starts shut, with no tab, and is not forgotten", start)
    pressed = press_ledger(page)
    page.wait_for_selector(LEDGER_READ)
    dialog = page.evaluate(LEDGER_STATE)
    browser_suite.expand(page, "ledger")
    page.wait_for_timeout(SETTLE_MS)
    full = page.evaluate(LEDGER_STATE)
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    esc = page.evaluate(LEDGER_STATE)
    page.keyboard.press("Escape")
    page.wait_for_function(LEDGER_SHUT)
    shut = page.evaluate(LEDGER_STATE)
    wall.check(
        dialog["modal"] and dialog["mode"] == "modal" and dialog["width"] == 600
        and full["modal"] and full["mode"] == "full" and full["width"] == 945 and not full["hscroll"]
        and esc["modal"] and esc["width"] == 600
        and not shut["open"] and shut["tab"] is None and shut["active"] == pressed and shut["stored"] == "700",
        "at 945 the Ledger is the 600 px dialog, Full screen the whole window, Esc steps back to the dialog then shut, its width kept",
        [dialog, full, esc, shut],
    )
    press_ledger(page)
    page.wait_for_selector(LEDGER_READ)
    page.mouse.click(10, 500)  # the backdrop
    page.wait_for_function(LEDGER_SHUT)
    backdrop = page.evaluate(LEDGER_STATE)
    wide = wall.resize(page, 1920, 1000) and page.evaluate(LEDGER_STATE)
    wall.check(backdrop["active"] == pressed and tabs_stacked(wide), "the backdrop shuts the dialog, focus on the button; widened, its tab shows", [backdrop, wide])
    page.close()


def panels_reduced_motion(wall):
    """Under prefers-reduced-motion no panel or tab animates: not opening, not
    in a held drag's preview, not snapping; a transition either panel gains is
    zeroed by the page's reduced-motion rule."""
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000}, reduced_motion="reduce")
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8")
    page.wait_for_function("document.querySelectorAll('#wall > .card').length === 8")
    # Any transition a panel or tab might gain later; the reduced-motion rule must still win.
    page.add_style_tag(content=".side-panel, .side-tab, .side-body { transition: width 400ms, left 400ms, opacity 400ms, translate 400ms; }")
    moving = """() => {
      const parts = ['#ledger', '#ledger-tab'].map((s) => document.querySelector(s));
      const ours = document.getAnimations().filter((a) => parts.some((p) => p.contains(a.effect?.target)));
      return {
        running: ours.length,
        durations: parts.map((p) => getComputedStyle(p).transitionDuration),
      };
    }"""
    page.click("#ledger-tab")
    page.wait_for_selector(LEDGER_READ)
    opened = page.evaluate(moving)
    drag(page, ledger_grip(page), 1920 - 150)
    held = page.evaluate(moving)
    page.mouse.move(1919, 300, steps=5)
    page.mouse.up()
    snapped = page.evaluate(moving)
    still = all(m["running"] == 0 and all(d == "0s" for d in m["durations"]) for m in (opened, held, snapped))
    wall.check(still, "under reduced motion the panel and its tab neither animate nor transition, opening, dragging or snapping", [opened, held, snapped])
    page.close()


def ledger_button_keeps_focus(wall):
    """The Ledger button toggles: shutting a Ledger a chip opened keeps focus
    on the button; Close and Esc give it back to the chip, docked or as the
    narrow dialog."""
    page = comfortable(wall, 1920, 16)  # the smallest cards have no chip
    chip = page.locator(".card[data-key='demo-2-af_bella'] .chip")
    chip.click()
    page.wait_for_selector("#ledger .scope")
    press_ledger(page)
    page.wait_for_function(LEDGER_SHUT)
    toggled = page.evaluate(ACTIVE)
    chip.click()
    page.wait_for_selector("#ledger .scope")
    page.keyboard.press("Escape")
    page.wait_for_function(LEDGER_SHUT)
    escaped = page.evaluate(ACTIVE)
    wall.check(
        toggled["id"] == "ledger-open" and escaped["card"] == "Kallos" and "chip" in escaped["cls"],
        "the Ledger button shuts a chip-opened Ledger with focus on the button; Esc returns it to the chip",
        [toggled, escaped],
    )
    page.close()
    page = comfortable(wall, 945, 8)
    chip = page.locator(".card[data-key='demo-2-af_bella'] .chip")
    chip.click()
    page.wait_for_selector("#ledger .scope")
    modal = page.evaluate("document.getElementById('ledger').matches(':modal')")
    page.keyboard.press("Escape")
    page.wait_for_function(LEDGER_SHUT)
    escaped = page.evaluate(ACTIVE)
    chip.click()
    page.wait_for_selector("#ledger .scope")
    page.click("#ledger .side-close")
    page.wait_for_function(LEDGER_SHUT)
    closed = page.evaluate(ACTIVE)
    wall.check(
        modal and escaped["card"] == "Kallos" and "chip" in escaped["cls"] and closed["card"] == "Kallos",
        "as the 945 px dialog, Esc and Close return focus to the chip that opened it",
        [modal, escaped, closed],
    )
    page.close()


REFLOW = """(id) => {
  const panel = document.getElementById(id), body = panel.querySelector('.side-body'), content = panel.querySelector('.side-content');
  const edge = body.getBoundingClientRect().right;
  const over = [...content.querySelectorAll('*')]
    .filter((el) => el.getClientRects().length && el.getBoundingClientRect().right > edge + 0.5)
    .map((el) => el.tagName + '.' + el.className + ':' + Math.round(el.getBoundingClientRect().right - edge));
  const name = [...content.querySelectorAll('tbody th')].find((th) => th.textContent === 'klepsydra');
  const line = name && document.createRange();
  line?.selectNodeContents(name);
  return {
    zoom: content.style.zoom,
    width: Math.round(panel.getBoundingClientRect().width),
    sideways: body.scrollWidth - body.clientWidth,
    over: over.slice(0, 4),
    lines: line ? line.getClientRects().length : 1,
  };
}"""


def side_panel_reflows(wall, panel, opened):
    """No text size from 75% to 200% scrolls side panel PANEL sideways, docked at 320 and 480 px or as the 600 px dialog, or
    breaks a short repo name in two. OPENED gives a page of a width with it open."""
    bad = []
    seen = 0
    for width, at in ((1920, (320, 480)), (945, (600,))):
        page = opened(width)
        for want in at:
            if width == 1920:
                sep = page.locator(f"#{panel} [role=separator]")
                sep.focus()
                now = int(sep.get_attribute("aria-valuenow"))
                for _ in range(abs(want - now) // 16):
                    page.keyboard.press("ArrowRight" if want < now else "ArrowLeft")
            for _ in range(4):
                page.keyboard.press("Control+Minus")
            for step in range(9):
                if step:
                    page.keyboard.press("Control+Equal")
                st = page.evaluate(REFLOW, panel)
                seen += 1
                if st["width"] != want or st["sideways"] > 0 or st["over"] or st["lines"] != 1:
                    bad.append(st)
        page.close()
    wall.check(seen == 27 and not bad, f"no text size from 75% to 200% scrolls #{panel} sideways or breaks a short name at 320, 480 or 600 px", bad[:4] or seen)


def ledger_reflows_at_every_size(wall):
    """The Ledger's figures and tables reflow at every text size."""

    def opened(width):
        page = wall.open(width, 1000, 8)
        press_ledger(page)
        page.wait_for_selector(LEDGER_READ)
        return page

    side_panel_reflows(wall, "ledger", opened)


def needs_reflows_at_every_size(wall):
    """So does Needs you, whose rows hold buttons that do not break (#1072)."""

    def opened(width):
        page = open_app(wall, width, 1000, motion="reduce", init="window.__layout = 'E';")
        page.evaluate("(text) => window.__needs.onmessage({ path: 'C:/demo/needs-you.md', text, problem: null })", (ROOT / "scripts/fixtures/needs-demo.md").read_text())
        page.click("#needs-pill")
        page.wait_for_selector("#needs[open] .ny-blocked .ny-acts")
        laid(page)
        return page

    side_panel_reflows(wall, "needs", opened)


def work_reflows_at_every_size(wall):
    """So does the Open work table, a change standing over its number where a line is too short for both (#777)."""

    def opened(width):
        page = open_app(wall, width, 1000, motion="reduce")
        page.evaluate("(v) => window.__ci.onmessage(v)", OPEN_WORK)
        page.click("#work-open")
        laid(page)
        return page

    side_panel_reflows(wall, "work", opened)


def github_links_open_through_the_app(wall):
    """On the desktop a card's GitHub mark and branch chip ask the app to open
    the page it has on record (the webview opens no new window); no popup."""
    page = open_app(wall)
    popups = []
    page.on("popup", lambda p: popups.append(p.url))
    card = page.locator(".card:has(.gh[href]):has(.branch[href])").first
    key = card.get_attribute("data-key")
    card.locator(".gh").click()
    card.locator(".branch").click()
    page.wait_for_timeout(300)
    calls = page.evaluate("window.__calls.filter(([c]) => c === 'open_github')")
    wall.check(
        calls == [["open_github", {"id": key, "branch": False}], ["open_github", {"id": key, "branch": True}]] and popups == [],
        "on the desktop the GitHub mark and the branch chip open through the app, with no new window",
        {"calls": calls, "popups": popups},
    )
    page.close()


def ledger_reads_bounded(wall):
    """An open Ledger reads the ledger at most once every 5 s however fast
    snapshots come, and catches up once after a burst."""
    page = open_app(wall, 1920, 1000)
    page.evaluate("""() => {
      const inv = window.__TAURI__.core.invoke;
      window.__reads = 0;
      window.__TAURI__.core.invoke = (cmd, args) => {
        if (cmd !== 'ledger_today') return inv(cmd, args);
        window.__reads++;
        return fetch('/scripts/fixtures/ledger-demo.json').then((r) => r.json()).then(({ at, ...v }) => v);
      };
    }""")
    press_ledger(page)
    page.wait_for_selector(LEDGER_READ)
    opened = page.evaluate("window.__reads")
    for _ in range(20):
        page.evaluate("(s) => window.__channel.onmessage(s)", page.snapshot)
        page.wait_for_timeout(100)
    burst = page.evaluate("window.__reads") - opened
    page.wait_for_timeout(4000)
    caught = page.evaluate("window.__reads") - opened
    press_ledger(page)
    page.wait_for_function(LEDGER_SHUT)
    shut = page.evaluate("window.__reads")
    for _ in range(5):
        page.evaluate("(s) => window.__channel.onmessage(s)", page.snapshot)
    page.wait_for_timeout(5500)
    after = page.evaluate("window.__reads") - shut
    wall.check(
        opened == 1 and burst == 0 and caught == 1 and after == 0,
        "20 snapshots in 2 s read the open Ledger once, 5 s after it opened; a shut one reads nothing",
        {"opened": opened, "during the burst": burst, "after 6 s": caught, "after shutting": after},
    )
    page.close()


def ledger_rolls_over_at_midnight(wall):
    """An open Ledger reads again just past local midnight with no snapshot
    to prompt it, even within 5 s of a snapshot's read, and again the next
    night. After a sleep across midnight (the date moves, no timer fires) the
    wall's next tick reads it once, and the timer armed before the sleep
    never reads again; a page coming back into view after another sleep reads
    at once. A shut Ledger does not read.

    The page loads at 23:59:22 and the clock is paused at 23:59:30, so real
    time spent loading (under 8 s, or pause_at raises) cannot move it. The
    wall's 15 s ticks then fall that load time after :37, :52, :07 and :22,
    never at 00:00:00 to 00:00:02, so only the midnight timer can read there. After a
    fast_forward the ticks restart from where it lands."""
    import datetime
    import time

    fixture = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    at = fixture.pop("at")
    snapshot = shifted(fixture, int(time.time()) - at)
    utc = datetime.UTC
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000}, timezone_id="UTC")
    page.clock.install(time=datetime.datetime(2026, 10, 27, 23, 59, 22, tzinfo=utc))
    page.add_init_script(TAURI_STUB % json.dumps(snapshot))
    page.add_init_script("""(() => {
      const inv = window.__TAURI__.core.invoke;
      window.__reads = 0;
      window.__TAURI__.core.invoke = (cmd, args) => {
        if (cmd !== 'ledger_today') return inv(cmd, args);
        window.__reads++;
        return fetch('/scripts/fixtures/ledger-demo.json').then((r) => r.json()).then(({ at, ...v }) => v);
      };
    })()""")
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
    page.wait_for_function("document.querySelectorAll('#wall > .card').length > 0")
    press_ledger(page)
    page.wait_for_selector(LEDGER_READ)
    page.clock.pause_at(datetime.datetime(2026, 10, 27, 23, 59, 30, tzinfo=utc))

    def reads():
        return page.evaluate("window.__reads")

    opened = reads()
    page.clock.run_for(28000)  # 23:59:58, no snapshot: no read
    quiet = reads()
    page.evaluate("(s) => window.__channel.onmessage(s)", snapshot)  # its read is due at once
    page.wait_for_timeout(100)
    snapped = reads()
    page.clock.run_for(4000)  # 00:00:02, 3 s after that read: only the midnight timer reads
    page.wait_for_timeout(100)
    rolled = reads()
    page.clock.fast_forward("23:59:56")  # 23:59:58 the next night
    page.wait_for_timeout(100)
    eve = reads()
    page.clock.run_for(4000)  # 00:00:02
    page.wait_for_timeout(100)
    second = reads()
    page.clock.set_system_time(datetime.datetime(2026, 10, 30, 9, 0, 0, tzinfo=utc))  # slept past a midnight
    page.clock.run_for(16000)  # one tick
    page.wait_for_timeout(100)
    woke = reads()
    page.clock.fast_forward("14:59:40")  # 23:59:56 that night
    page.clock.run_for(10000)  # past 00:00:01
    page.wait_for_timeout(100)
    third = reads()
    page.clock.fast_forward("10:00:00")  # when the timer armed before the sleep was due
    page.wait_for_timeout(100)
    no_stray = reads()
    page.clock.set_system_time(datetime.datetime(2026, 11, 1, 8, 0, 0, tzinfo=utc))  # slept again, the page hidden
    page.evaluate("""() => {
      Object.defineProperty(document, 'hidden', { value: false, configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    page.wait_for_timeout(100)
    shown = reads()
    press_ledger(page)
    page.wait_for_function(LEDGER_SHUT)
    page.clock.fast_forward("24:00:00")
    page.wait_for_timeout(100)
    shut = reads()
    got = [opened, quiet, snapped, rolled, eve, second, woke, third, no_stray, shown, shut]
    wall.check(
        got == [1, 1, 2, 3, 3, 4, 5, 6, 6, 7, 7],
        "an open Ledger reads again just past each midnight, not held back by the 5 s bound, once after a sleep across one and when shown again; a shut one does not",
        dict(zip(["opened", "23:59:58", "snapshot", "00:00:02", "next 23:59:58", "next 00:00:02", "woke 09:00",
                  "that midnight", "no stray read", "shown after a sleep", "a day shut"], got, strict=True)),
    )
    page.close()


def split_toggle(wall):
    """Split with terminal: hidden in a browser; in the app a labelled toggle,
    off until the saved choice loads, that calls set_split_mode; and the wall
    at half a screen still fits seven compact cards with it in the bar."""
    width, height, cards, columns = FIT[1]
    page = wall.open(width, height, cards)
    hidden = page.evaluate("document.getElementById('split').hidden")
    wall.check(hidden, "a browser shows no split toggle", hidden)
    page.evaluate(
        "document.getElementById('split').hidden = false;"
        " dispatchEvent(new Event('resize'))"
    )
    page.wait_for_timeout(SETTLE_MS)
    got = page.evaluate(STATE)
    want = {"cards": cards, "density": "compact", "columns": columns, "scrolls": False}
    ok = {k: got.get(k) for k in want} == want and got["bottom"] <= height
    wall.check(ok, f"fit {width}x{height} with the split toggle", got)
    # Split sits in the bar's right group, beside New session.
    grouped = page.evaluate("!!document.querySelector('.bar-right #split')")
    wall.check(grouped, "the split toggle sits in the bar's right group", grouped)
    page.close()

    page = open_app(wall, width, height)
    state = """() => { const b = document.getElementById('split'); const r = b.getBoundingClientRect();
      const x = r.left + r.width / 2, at = (y) => b.contains(document.elementFromPoint(x, y));
      return [b.hidden, b.getAttribute('aria-pressed'), b.getAttribute('aria-label'),
              at(r.top + 1) && at(r.bottom - 1) && r.height >= 24 && r.width >= 24,
              document.querySelector('#room-toast .rt-text')?.textContent ?? '']; }"""
    before = page.evaluate(state)
    wall.check(before[:4] == [False, "false", "Split with terminal", True], "the app shows the toggle, off, named, with a 24 px target", before)
    page.click("#split")
    page.wait_for_timeout(100)
    after = page.evaluate(state)
    calls = page.evaluate("window.__calls.filter(([c]) => c.endsWith('split_mode'))")
    ok = calls == [["get_split_mode", None], ["set_split_mode", {"on": True}]] and after[1] == "true" and after[4] == ""
    wall.check(ok, "a click calls set_split_mode and the toggle turns on once it answers, with no message", [calls, after])
    # Shots of the bar: KLEPSYDRA_SPLIT_SHOT=<dir>/<prefix>, -on.png and -off.png added.
    shot = os.environ.get("KLEPSYDRA_SPLIT_SHOT")
    # The toolbar row, from the left edge to past the toggle's note.
    bar = """() => { const r = (id) => document.getElementById(id).getBoundingClientRect();
      const b = r('split'), top = b.top - 12;
      return { x: 0, y: Math.max(0, top), width: innerWidth, height: b.bottom - top + 24 }; }"""
    if shot:
        page.screenshot(path=f"{shot}-on.png", clip=page.evaluate(bar))
    page.evaluate("window.__split.onmessage({ on: false })")
    page.wait_for_timeout(100)
    left = page.evaluate(state)
    calls = page.evaluate("window.__calls.filter(([c]) => c.endsWith('split_mode'))")
    ok = left[1] == "false" and left[4] == "" and len(calls) == 2
    wall.check(ok, "a window leaving the split turns the toggle off for a screen reader too, with no message and nothing put back", [left, calls])
    if shot:
        page.screenshot(path=f"{shot}-off.png", clip=page.evaluate(bar))
    page.click("#split")
    page.wait_for_timeout(100)
    again = page.evaluate(state)
    calls = page.evaluate("window.__calls.filter(([c]) => c.endsWith('split_mode'))")
    wall.check(again[1] == "true" and again[4] == "" and calls[-1] == ["set_split_mode", {"on": True}], "one click snaps it back", [again, calls])
    # A split that cannot be made says why, once however often it is tried (#1177).
    page.click("#split")
    page.wait_for_timeout(100)
    page.evaluate("window.__fails = { set_split_mode: 'The fleet terminal is not open, so nothing moved.' }")
    for _ in range(3):
        page.click("#split")
        page.wait_for_timeout(100)
    failed = [page.evaluate(state)[1], page.locator("#room-toast .rt-text").all_inner_texts()]
    wall.check(failed == ["false", ["The fleet terminal is not open, so nothing moved."]], "three splits that fail leave one message, with the reason", failed)
    page.evaluate("window.__fails = {}")
    page.click("#split")
    page.wait_for_timeout(100)
    worked = [page.evaluate(state)[1], page.locator("#room-toast .rt-text").all_inner_texts()]
    wall.check(worked == ["true", []], "one that works takes the message away", worked)
    page.close()


def one_toast_no_header_shift(wall):
    """A Split that fails overlays one toast without moving any header element,
    the live region exists before the first message, hover pauses the timer,
    close and Escape dismiss, and a newer one takes its place (#690, #1177)."""
    for scheme in ("dark", "light"):
        for width, height in ((1920, 1000), (390, 844)):
            page = open_app(wall, width, height)
            wear_scheme(page, scheme)
            pre = page.evaluate("""() => {
              const t = document.getElementById('room-toast');
              return Boolean(t && !t.hidden && t.getAttribute('role') === 'status' && t.getAttribute('aria-live') === 'polite');
            }""")
            wall.check(pre, f"live region exists before the first message ({scheme} {width})", pre)
            page.evaluate("""() => {
              window.__shifts = [];
              new PerformanceObserver((list) => {
                for (const e of list.getEntries()) {
                  if (!e.hadRecentInput) window.__shifts.push(e.value);
                }
              }).observe({ type: 'layout-shift', buffered: false });
              const inv = window.__TAURI__.core.invoke;
              window.__TAURI__.core.invoke = (c, a) => {
                if (c === 'set_split_mode') return Promise.reject('The fleet terminal is not open.');
                return inv(c, a);
              };
            }""")
            before_rects = page.evaluate("[...document.querySelectorAll('.bar *')].map((el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })")
            if width < 640:  # Split is under More there
                page.click("#more-open")
                page.click("#more-menu [data-for='split']")
            else:
                page.click("#split")
            page.wait_for_selector("#room-toast .rt-item")
            after_rects = page.evaluate("[...document.querySelectorAll('.bar *')].map((el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })")
            shifts = page.evaluate("window.__shifts")
            toast_text = page.locator("#room-toast .rt-text").first.inner_text()
            wall.check(
                before_rects == after_rects and sum(shifts) == 0 and toast_text == "The fleet terminal is not open.",
                f"a message moves no header element and causes zero layout shift ({scheme} {width})",
                {"shifts": shifts, "toast": toast_text},
            )
            page.close()

    # Hover pauses the timer; close button and Escape dismiss; a newer one takes its place; errors use role=alert.
    page = open_app(wall, 1920, 1000)
    page.clock.install()
    page.evaluate("""() => {
      let n = 0;
      const inv = window.__TAURI__.core.invoke;
      window.__TAURI__.core.invoke = (c, a) => {
        if (c === 'set_split_mode') {
          n += 1;
          if (n === 99) return Promise.reject('The fleet terminal is not open.');
          return Promise.resolve(`Split ${n}`);
        }
        return inv(c, a);
      };
    }""")
    page.click("#split")
    page.wait_for_selector("#room-toast .rt-item")
    page.locator("#room-toast .rt-item").hover()
    page.clock.run_for(10_000)
    still_there = page.locator("#room-toast .rt-item").count()
    page.mouse.move(10, 10)
    page.clock.run_for(10_000)
    gone = page.locator("#room-toast .rt-item:not(.is-leaving)").count()
    wall.check(still_there == 1 and gone == 0, "hover pauses the toast timer and leaving lets it expire", [still_there, gone])

    # Close button dismisses.
    page.click("#split")
    page.wait_for_selector("#room-toast .rt-item:not(.is-leaving)")
    page.locator("#room-toast .rt-close").first.click()
    page.clock.run_for(300)
    after_close = page.locator("#room-toast .rt-item").count()
    wall.check(after_close == 0, "close button dismisses the toast", after_close)

    # Escape dismisses.
    page.click("#split")
    page.wait_for_selector("#room-toast .rt-item:not(.is-leaving)")
    page.keyboard.press("Escape")
    page.clock.run_for(300)
    after_esc = page.locator("#room-toast .rt-item").count()
    wall.check(after_esc == 0, "Escape dismisses the toast", after_esc)

    # A newer message of one button takes the older one's place (#1177).
    for _ in range(4):
        page.click("#split")
        page.wait_for_timeout(30)
    texts = page.evaluate("[...document.querySelectorAll('#room-toast .rt-item .rt-text')].map((e) => e.textContent)")
    wall.check(texts == ["Split 7"], "one button shows one message, its newest", texts)

    # Errors use role=alert.
    page.evaluate("""() => {
      const inv = window.__TAURI__.core.invoke;
      window.__TAURI__.core.invoke = (c, a) => c === 'set_split_mode' ? Promise.reject('No terminal') : inv(c, a);
    }""")
    page.click("#split")
    page.wait_for_selector("#room-toast .rt-item[role='alert']")
    alert_text = page.locator("#room-toast .rt-item[role='alert'] .rt-text").first.inner_text()
    wall.check(alert_text == "No terminal", "error toast uses role=alert", alert_text)
    page.close()


CI_RED = {
    "observed_at": 1800000000, "stale": False, "repos": 14, "dependabot": 2, "unread": 0,
    "red": [
        {"repo": "pharos", "workflow": "CI", "branch": "main", "pr": None, "conclusion": "failure",
         "at": "2026-10-29T03:00:00Z", "url": "https://github.com/ajbarea/pharos/actions/runs/5",
         "failing": {"job": "lint-and-test (3.12)", "step": "pytest"},
         "triage": {"state": "done", "cause": "test_the_validator_resolves_the_distribution fails: the distribution URL 404s",
                    "location": "tests/test_croissant_validation.py:41"}},
        {"repo": "klepsydra", "workflow": "CI Pipeline", "branch": "fix/split", "pr": 160, "conclusion": "failure",
         "at": "2026-10-29T03:05:00Z", "url": "https://github.com/ajbarea/klepsydra/actions/runs/7",
         "failing": {"job": "Rust (windows-latest)", "step": "cargo test"},
         "triage": {"state": "pending", "cause": None, "location": None}},
    ],
}


def ci_watch(wall):
    """The bar's CI button: hidden with no CI watch, green when all is, red with
    a popover naming each red run's repo, step and cause, and a link to the run."""
    page = open_app(wall, 1920, 1000)
    state = """() => { const b = document.getElementById('ci-open'), p = document.getElementById('ci');
      return { hidden: b.hidden, label: b.textContent, tone: b.dataset.tone ?? null, open: p.matches(':popover-open'),
               rows: [...p.querySelectorAll('.ci-runs li')].map((li) => li.innerText.replace(/\\s+/g, ' ').trim()),
               links: [...p.querySelectorAll('.ci-runs a')].map((a) => [a.href, a.rel]),
               note: p.querySelector('.ci-note').textContent }; }"""
    got = page.evaluate(state)
    wall.check(got["hidden"], "no CI watch, no button", got)
    page.evaluate("(v) => window.__ci.onmessage(v)", {**CI_RED, "red": []})
    got = page.evaluate(state)
    wall.check([got["hidden"], got["label"], got["tone"]] == [False, "CI ok", "ok"], "all green reads CI ok", got)
    page.evaluate("(v) => window.__ci.onmessage(v)", CI_RED)
    page.click("#ci-open")
    page.wait_for_timeout(150)
    got = page.evaluate(state)
    ok = got["label"] == "CI 2 red" and got["tone"] == "red" and got["open"] and len(got["rows"]) == 2
    wall.check(ok, "red runs turn the button red and it opens their list", got)
    wall.check(
        "tests/test_croissant_validation.py:41" in got["rows"][0] and "pytest" in got["rows"][0]
        and "PR #160" in got["rows"][1] and "pending" in got["rows"][1],
        "each row names repo, branch or PR, failing step and the triaged cause",
        got["rows"],
    )
    tips = page.evaluate("[...document.querySelectorAll('#ci .ci-head')].map((h) => h.dataset.tip)")
    shown = browser_suite.tip(page, "#ci .ci-head")
    page.mouse.move(5, 900)  # a tip that shows would take the Escape below
    page.wait_for_function("document.querySelector('[data-tip-on]') === null")
    wall.check(
        got["links"] == [] and tips == ["https://github.com/ajbarea/pharos/actions/runs/5", "https://github.com/ajbarea/klepsydra/actions/runs/7"] and shown["says"] == tips[0] and shown["whole"],
        "on the desktop, which cannot open a link yet, each run's address is its tooltip",
        [got["links"], tips, shown],
    )
    shot = os.environ.get("KLEPSYDRA_CI_SHOT")
    if shot:
        page.screenshot(path=f"{shot}-red.png", clip={"x": 0, "y": 0, "width": 1920, "height": 420})
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    wall.check(not page.evaluate(state)["open"], "Escape closes it", None)
    page.evaluate("(v) => window.__ci.onmessage(v)", {**CI_RED, "stale": True})
    got = page.evaluate(state)
    wall.check([got["label"], got["tone"]] == ["CI ?", "stale"], "a watch that stopped reporting says so", got)
    page.evaluate("(v) => window.__ci.onmessage(v)", CI_RED)
    page.click("#ci-open")
    page.evaluate("(v) => window.__ci.onmessage(v)", {**CI_RED, "red": [], "dependabot": 0})
    got = page.evaluate(state)
    wall.check(got["hidden"] and not got["open"], "all green while the list is open hides the button and closes the list with it", got)
    page.evaluate("() => window.__ci.onmessage(null)")
    wall.check(page.evaluate(state)["hidden"], "the file gone hides the button again", None)
    calls = page.evaluate("window.__calls.filter(([c]) => c === 'ci_subscribe')")
    wall.check(calls == [], "subscribing is a read, not an action", calls)
    page.close()


def day_flow(opened, closed, merged, new, dropped=0):
    return {"issues_opened": opened, "issues_closed": closed, "prs_opened": new, "prs_merged": merged, "prs_closed": dropped}


# Twenty repos, more than the fleet has: the biggest backlog first is not their order here.
OPEN_WORK = {
    "observed_at": 0, "age_minutes": 1, "stale": False, "repos": 20, "red": [], "dependabot": 0, "unread": 0,
    "backlog": {
        "issues": 631, "prs": 13, "queue": 70, "yours": 10, "unread": 0, "unread_repos": [], "complete": True,
        "changes": {"issues": 42, "prs": -4, "queue": 0, "yours": 3, "window_s": 89000}, "flow_24h": day_flow(56, 14, 29, 25, 3),
        "repos": [{"repo": f"quiet-{n:02}", "full_name": f"ajbarea/quiet-{n:02}", "issues": 0, "prs": 0, "flow_24h": day_flow(0, 0, 0, 0), "behind_minutes": None, "flow_behind_minutes": None, "late": False} for n in range(1, 15)] + [
            {"repo": "no-owner", "full_name": None, "issues": 8, "prs": 0, "flow_24h": day_flow(0, 0, 0, 0), "behind_minutes": None, "late": False},
            {"repo": "keryx", "full_name": "ajbarea/keryx", "issues": 9, "prs": 1, "flow_24h": day_flow(0, 0, 0, 0, 1), "behind_minutes": None, "late": False},
            {"repo": "klepsydra", "full_name": "ajbarea/klepsydra", "issues": 361, "prs": 7, "flow_24h": day_flow(38, 9, 21, 18, 2), "behind_minutes": None, "late": False},
            {"repo": "ldqis", "full_name": "ldqis/ldqis", "issues": 23, "prs": 0, "flow_24h": day_flow(0, 1, 0, 0), "behind_minutes": None, "late": False},
            {"repo": "talks", "full_name": "ajbarea/talks", "issues": 19, "prs": 0, "flow_24h": day_flow(0, 0, 0, 0), "behind_minutes": None, "late": False},
            {"repo": "techne", "full_name": "ajbarea/techne", "issues": 211, "prs": 5, "flow_24h": day_flow(18, 4, 8, 7), "behind_minutes": None, "late": False},
        ],
    },
}
WORK = """() => { const d = document.getElementById('work'), b = document.getElementById('work-open'), body = d.querySelector('.side-body'), m = b.querySelector('.bi-mark'), says = (e) => e.innerText.replace(/\\s+/g, ' ').trim();
  const spoken = [...d.querySelectorAll('.work-table td .visually-hidden')], aloud = spoken.map((e) => e.textContent), dumb = [...d.querySelectorAll('.work-table td .by')].every((e) => e.ariaHidden === 'true');
  for (const e of spoken) e.style.display = 'none'; // the table as it is seen
  const rows = [...d.querySelectorAll('tbody tr')], seen = (e) => { const r = e.getBoundingClientRect(); return r.height > 0 && r.top >= 0 && r.bottom <= innerHeight && r.right <= innerWidth; };
  const got = { open: d.open, mode: d.dataset.mode ?? null, aloud: aloud.slice(0, 2), dumb, icon: seen(b) && !!b.querySelector('svg path'), name: b.getAttribute('aria-label'), pressed: b.getAttribute('aria-expanded'), words: b.innerText.trim(), mark: m.checkVisibility() ? m.dataset.tone : null,
    sum: says(d.querySelector('.side-line')), rows: rows.map(says), total: says(d.querySelector('tfoot')), notes: [...d.querySelectorAll('.work-notes p')].map(says), failed: says(d.querySelector('.work-failed')),
    links: [...d.querySelectorAll('td a')].map((a) => a.getAttribute('href')), small: [...d.querySelectorAll('td a')].filter((a) => { const r = a.getBoundingClientRect(); return r.width < 24 || r.height < 24; }).length,
    all: rows.length > 0 && [...rows, d.querySelector('tfoot tr')].every(seen) && body.scrollHeight <= body.clientHeight, sideways: document.documentElement.scrollWidth > innerWidth,
    head: [...d.querySelectorAll('thead th')].map(says), tip: b.dataset.tip,
    focus: document.activeElement.dataset?.at ?? document.activeElement.id, needs: document.getElementById('needs').open, ledger: document.getElementById('ledger').open };
  for (const e of spoken) e.style.display = '';
  return got; }"""
WORK_KEY = "Small figures, the last 24 h: issues opened (+) and closed (\u2212), PRs merged and opened (new)."


def open_work(wall):
    """#777: the bar's GitHub mark opens every repo's open issues and PRs, on Agents and on Streams, in the drawer the Ledger
    and Needs you use: all of it in sight, each number the way to its list. A repo that was not read, a watch that stopped
    and no reading at all each show on the mark by its sign and in words, and never take the table away."""
    for width, mode in ((1920, "docked"), (960, "modal")):
        page = open_app(wall, width, 1032, motion="reduce")
        got = page.evaluate(WORK)
        wall.check(got["icon"] and got["mark"] == "none" and got["name"] == "Open work: no reading yet" and not got["open"], f"at {width}: the icon is there before any reading, and says there is none", got)
        page.evaluate("(v) => window.__ci.onmessage(v)", OPEN_WORK)
        for view in ("agents", "day"):
            page.click(f"#{view}-pill")
            laid(page)
            shut = page.evaluate(WORK)
            page.click("#work-open")
            laid(page)
            got = page.evaluate(WORK)
            wall.check(shut["icon"] and shut["mark"] is None and shut["words"] == "" and shut["name"] == "Open work: 631 issues and 13 pull requests open. In 24 h: 56 issues opened and 14 closed, 29 pull requests merged and 25 opened",
                       f"{view} at {width}: the bar has the icon, no number or word, and its name has the totals", shut)
            wall.check(got["open"] and got["mode"] == mode and got["pressed"] == "true" and got["focus"] == "work-title" and not got["sideways"], f"{view} at {width}: one click opens the drawer, {mode}, at its title", got)
            wall.check(got["all"] and len(got["rows"]) == 20 and got["small"] == 0, f"{view} at {width}: twenty repos and the total are in sight with nothing to scroll, each link 24 px or more", [got["all"], len(got["rows"]), got["small"]])
            wall.check(got["rows"][:7] == ["klepsydra +38 / \u22129 361 21 merged / 18 new 7", "techne +18 / \u22124 211 8 merged / 7 new 5", "ldqis +0 / \u22121 23 0", "talks 19 0", "keryx 9 1 closed 1", "no-owner 8 0", "quiet-01 0 0"]
                       and got["total"] == "Total +56 / \u221214 631 29 merged / 25 new 13" and got["sum"] == "631 issues and 13 PRs open" and got["head"] == ["Repository", "24 h Issues", "24 h PRs"],
                       f"{view} at {width}: the biggest backlog first, then by name, the empty ones too, and the total", [got["rows"][:7], got["total"], got["sum"], got["head"]])
            wall.check(got["notes"] == [f"{WORK_KEY} 3 PRs were closed without merging: klepsydra 2, keryx 1."] and got["aloud"] == ["Last 24 h: 38 opened, 9 closed. ", "Last 24 h: 21 merged, 18 opened, 2 closed without merging. "] and got["dumb"],
                       f"{view} at {width}: one line says what the small figures are and which PRs closed without merging, and a screen reader hears each in words", [got["notes"], got["aloud"], got["dumb"]])
            page.keyboard.press("Escape")
            laid(page)
            got = page.evaluate(WORK)
            wall.check(not got["open"] and got["focus"] == "work-open", f"{view} at {width}: Escape shuts it and the icon has the focus", got)
        page.close()

    page = open_app(wall, 1920, 1032, motion="reduce")
    page.evaluate("(v) => window.__ci.onmessage(v)", OPEN_WORK)
    page.click("#work-open")
    got = page.evaluate(WORK)
    wall.check(got["links"][:6] == [f"https://github.com/{r}/{w}" for r in ("ajbarea/klepsydra", "ajbarea/techne", "ldqis/ldqis") for w in ("issues", "pulls")] and not any("no-owner" in a for a in got["links"]) and len(got["links"]) == 38,
               "a number links to its repo's list under the owner GitHub gave, and to nothing where that is not known", got["links"][:6])
    page.evaluate("window.__calls.length = 0")
    page.click("[data-at='ldqis issues']")
    page.focus("[data-at='klepsydra pulls']")
    page.keyboard.press("Enter")
    laid(page)
    calls = page.evaluate("window.__calls.filter(([c]) => c === 'open_work_list').map(([, a]) => a)")
    wall.check(calls == [{"repo": "ldqis", "list": "issues"}, {"repo": "klepsydra", "list": "pulls"}] and len(page.context.pages) == 1, "the app opens it, by the repo's name and never an address", calls)
    page.evaluate("window.__fails = { open_work_list: 'Windows could not open the link: no browser' }")
    page.keyboard.press("Enter")
    laid(page)
    wall.check(page.evaluate(WORK)["failed"] == "Not opened: Windows could not open the link: no browser", "a list that did not open says so", page.evaluate(WORK)["failed"])
    moved = json.loads(json.dumps(OPEN_WORK))
    moved["backlog"]["repos"][16]["prs"] = 8
    page.evaluate("(v) => window.__ci.onmessage(v)", moved)
    got = page.evaluate(WORK)
    wall.check(got["focus"] == "klepsydra pulls" and got["rows"][0].endswith("8"), "a new reading under the reader leaves the focus on the same link", [got["focus"], got["rows"][0]])

    seen = []
    for press in ("#ledger-open", "#work-open", "#needs-pill", "#work-open", "#work-open"):
        page.click(press)
        laid(page)
        got = page.evaluate(WORK)
        seen.append([got["ledger"], got["open"], got["needs"]])
    wall.check(seen == [[True, False, False], [False, True, False], [False, False, True], [False, True, False], [False, False, False]], "it takes turns with the Ledger and Needs you on the one edge, and its icon shuts it", seen)
    page.click("#work-open")

    older = json.loads(json.dumps(OPEN_WORK))
    older["backlog"]["repos"][19].update(behind_minutes=5)
    page.evaluate("(v) => window.__ci.onmessage(v)", older)
    got = page.evaluate(WORK)
    wall.check(got["rows"][1] == "techne read 5m ago +18 / \u22124 211 8 merged / 7 new 5" and got["total"] == "Total with 1 older count +56 / \u221214 631 29 merged / 25 new 13" and got["mark"] is None and got["all"],
               "a repo missed for a pass keeps its counts, with their age, the total stands and says so, and the icon has no mark", [got["rows"][1], got["total"], got["mark"]])
    older["backlog"]["repos"][19].update(behind_minutes=12, late=True)
    page.evaluate("(v) => window.__ci.onmessage(v)", older)
    got = page.evaluate(WORK)
    wall.check(got["mark"] == "stale" and got["notes"][0] == "Not read for several passes: techne." and "with 1 older count. Not read for several passes: techne." in got["name"] and got["tip"].endswith("\nNot read for several passes: techne"), "missed for several passes: a clock on the icon, and the repo's name in words", [got["mark"], got["notes"], got["name"]])

    missed = json.loads(json.dumps(OPEN_WORK))
    missed["unread"] = 1
    missed["backlog"].update(issues=None, prs=None, flow_24h=None, unread=1, unread_repos=["keryx"], complete=False, changes=dict.fromkeys(("issues", "prs", "queue", "yours", "window_s")))
    missed["backlog"]["repos"] = [r for r in OPEN_WORK["backlog"]["repos"] if r["repo"] != "keryx"]
    page.evaluate("(v) => window.__ci.onmessage(v)", missed)
    got = page.evaluate(WORK)
    wall.check(len(got["rows"]) == 20 and got["rows"][-1] == "keryx ? ?" and got["total"] == "Total, at least ? 622 ? 12" and got["notes"][0] == "Not read yet: keryx." and got["all"],
               "one repo never read: the table stands, the repo keeps a row, the total is a floor, and one line below names it", [got["rows"][-1], got["total"], got["notes"]])
    wall.check(got["mark"] == "partial" and "1 repository not read" in got["name"] and got["words"] == "?", "and the icon has its small mark, and the words in its name", [got["mark"], got["name"]])
    page.evaluate("(v) => window.__ci.onmessage(v)", {**OPEN_WORK, "stale": True, "age_minutes": 42})
    got = page.evaluate(WORK)
    wall.check(got["mark"] == "stale" and got["sum"] == "631 issues and 13 PRs open, last read 42m ago" and "out of date" in got["notes"][0] and got["rows"][0] == "klepsydra 361 7" and got["head"] == ["Repository", "Issues", "PRs"] and got["words"] == "",
               "a watch that stopped: a clock on the icon, the age in words, and no change claimed", [got["mark"], got["sum"], got["notes"]])
    page.evaluate("(v) => window.__ci.onmessage(v)", older)
    wide = []
    for keys in (["Home"], ["ArrowLeft"] * 4, ["ArrowLeft"] * 4):  # 320, 384 and 448 px
        page.focus("#work .side-grip")
        for key in keys:
            page.keyboard.press(key)
        for size in ("100%", "200%"):
            page.keyboard.press("Control+0")
            while size == "200%" and page.evaluate("document.querySelector('#work .side-content').style.zoom") != "2":
                page.keyboard.press("Control+=")
            laid(page)
            wide.append(page.evaluate("""() => { const c = document.querySelector('.work-content'), t = c.querySelector('table'); return [document.getElementById('work').offsetWidth, `${100 * document.querySelector('#work .side-content').style.zoom}%`, Math.max(0, t.scrollWidth - c.clientWidth), [...t.querySelectorAll('.by, .age')].filter((e) => e.scrollWidth > e.parentElement.clientWidth + 1).length]; }"""))
    wall.check([w[0] for w in wide[::2]] == [320, 384, 448] and all(w[2] == 0 and not w[3] for w in wide), "the day's figures and an older count's age fit a narrow panel, at 100% and at 200% text", wide)
    page.keyboard.press("Control+0")
    page.keyboard.press("Escape")
    page.mouse.move(5, 900)
    for width in (1920, 960, 480, 420, 340):
        page.set_viewport_size({"width": width, "height": 1000})
        laid(page)
        tip = browser_suite.tip(page, "#work-open")
        wall.check(tip["says"] == "Open work: 631 issues, 13 PRs, with 1 older count\n24 h: issues +56 / \u221214, PRs 29 merged / 25 new\nNot read for several passes: techne" and tip["whole"], f"at {width}: the icon's name shows the day's work and the late repo, whole, inside the window", tip)
        page.mouse.move(5, 900)
    # An outage names three repos and counts the rest; long names, and one no line has room for, wrap inside the tip.
    outages = {"ten late repos": [f"quiet-{n:02}" for n in range(1, 11)], "three long names": [f"{n}-federated-learning-execution-framework" for n in ("first", "second", "third")],
               "five very long names": [f"{n}-{'a-name-as-long-as-github-lets-it-be-' * 2}" for n in "abcde"], "a name with no place to break": ["x" * 90]}
    for what, names in outages.items():
        out = json.loads(json.dumps(OPEN_WORK))
        for row, name in zip(out["backlog"]["repos"], names):
            row.update(repo=name, behind_minutes=70, late=True)
        page.evaluate("(v) => window.__ci.onmessage(v)", out)
        bad = []
        for view in ("agents", "day"):
            page.set_viewport_size({"width": 1920, "height": 1000})
            page.click(f"#{view}-pill")
            for width in (1920, 960, 700, 450):
                page.set_viewport_size({"width": width, "height": 1000})
                laid(page)
                shut = page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                browser_suite.tip(page, "#work-open")
                tip = page.evaluate("""() => { const t = document.querySelector('.tip-box'), r = t.getBoundingClientRect(), all = document.createRange(); all.selectNodeContents(t); const w = all.getBoundingClientRect();
                  return [r.left >= 0 && r.right <= document.documentElement.clientWidth, w.left >= r.left && w.right <= r.right && w.bottom <= r.bottom, document.documentElement.scrollWidth <= innerWidth, Math.round(r.left), Math.round(r.right)]; }""")
                if not (shut and all(tip[:3])):
                    bad.append([view, width, shut, *tip])
                page.mouse.move(5, 900)
        wall.check(not bad, f"{what}: the icon's tip is whole, inside the window, and never widens the page", bad)
    gone = json.loads(json.dumps(OPEN_WORK))
    gone["backlog"]["flow_24h"] = None
    for row in gone["backlog"]["repos"]:
        row.update(flow_24h=None, behind_minutes=70, late=True)
    page.evaluate("(v) => window.__ci.onmessage(v)", gone)
    page.set_viewport_size({"width": 1920, "height": 1032})
    laid(page)
    page.click("#work-open")
    laid(page)
    got = page.evaluate(WORK)
    wall.check(got["notes"][-1] == "What was opened, closed and merged in 24 h is not known." and len(got["notes"]) == 2 and got["head"] == ["Repository", "Issues", "PRs"], "an outage of over an hour: the day's figures are gone, and the panel says they are not known", [got["notes"], got["head"]])
    page.evaluate("() => window.__ci.onmessage(null)")
    got = page.evaluate(WORK)
    wall.check(got["open"] and got["mark"] == "none" and got["sum"] == "No reading yet" and got["rows"] == [], "the reading gone: it says so, and shows no old number", got)
    page.close()


def work_icon_costs_no_row(wall):
    """#777: the bar is no taller for Open work's icon, on either view, with CI red and Fleet failing or with neither, under
    Windows' own buttons and without them. Each height is what the bar had before the icon, at the widths where it had the
    least room to spare; and nothing lies over anything."""
    red = {"repo": "pharos", "workflow": "CI", "branch": "main", "conclusion": "failure", "at": None, "pr": None, "url": None, "failing": None, "triage": None}
    plain = wall.browser.new_page
    try:
        for state, ci, was, own in (
            ("quiet", OPEN_WORK, {"day": {1240: 42, 480: 72, 460: 72}, "agents": {750: 101}}, True),
            ("CI red and Fleet failing", {**OPEN_WORK, "red": [red] * 3}, {"day": {1360: 42, 460: 106, 420: 146}, "agents": {1360: 66}}, True),
            ("no reading", None, {"agents": {1310: 45, 540: 79}}, True),
            ("quiet", OPEN_WORK, {"agents": {1160: 84, 760: 119}}, False),
            ("CI red and Fleet failing", {**OPEN_WORK, "red": [red] * 3}, {"day": {1320: 48}, "agents": {760: 143}}, False),
        ):
            wall.browser.new_page = (lambda *a, **k: plain(*a, **{"user_agent": ON_WINDOWS, **k})) if own else plain
            page = open_app(wall, 1920, 1000, motion="reduce")
            page.evaluate("(v) => window.__ci.onmessage(v)", ci)
            if "Fleet" in state:
                page.evaluate("(v) => window.__health.onmessage(v)", HEALTH)
            bad = []
            for view, widths in was.items():
                page.set_viewport_size({"width": 1920, "height": 1000})
                page.click(f"#{view}-pill")
                for width, tall in widths.items():
                    page.set_viewport_size({"width": width, "height": 1000})
                    laid(page)
                    laid(page)
                    got = page.evaluate("""() => { const at = [...document.querySelectorAll('.bar button')].filter((b) => b.checkVisibility()).map((b) => b.getBoundingClientRect());
                      return [document.querySelector('.bar').offsetHeight, at.some((a, i) => at.slice(i + 1).some((b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1))]; }""")
                    if got[0] > tall + 1 or got[1]:
                        bad.append([view, width, tall, got])
            wall.check(not bad, f"{state}, {'under' if own else 'without'} Windows' buttons: the bar is no taller than it was, and none of its buttons lie over another", bad)
            page.close()
    finally:
        wall.browser.new_page = plain


HEALTH = {
    "observed_at": 0, "stale": False, "failed": 1, "warned": 1,
    "checks": [
        {"status": "FAIL", "check": "pane watcher", "detail": "none running: the orchestrator is not woken when an agent finishes"},
        {"status": "warn", "check": "briefs", "detail": "stale: task-demo.src (fleet brief --check)"},
        {"status": "ok", "check": "resume service", "detail": "active"},
        {"status": "ok", "check": "remote control %0 (orchestrator)", "detail": "(link)"},
        {"status": "ok", "check": "phone wall", "detail": "fleet.json observed 4 s ago"},
    ],
}


AGY = [
    {"id": "gemini-3.8-flash-high", "label": "Gemini 3.8 Flash (High)", "group": "gemini"},
    {"id": "gemini-3.8-flash-medium", "label": "Gemini 3.8 Flash (Medium)", "group": "gemini"},
    {"id": "gemini-3.8-flash-low", "label": "Gemini 3.8 Flash (Low)", "group": "gemini"},
    {"id": "claude-sonnet-4-6", "label": "Claude Sonnet 4.6 (Thinking)", "group": "3p"},
    {"id": "claude-opus-4-6-thinking", "label": "Claude Opus 4.6 (Thinking)", "group": "3p"},
    {"id": "gpt-oss-120b-medium", "label": "GPT-OSS 120B (Medium)", "group": "3p"},
]
PERSONAL = "6f5fe38b-9f23-4588-b57a-6efd1225cadd"
RIT = "96130a18-106b-49a2-9b8e-a0b4d52aa214"


def readings(claude_gpt=0):
    """read_usage's answer as on AJ's PC (11-19): a file per session, the
    account's uuid and organisation label, agy under agy-primary; times from now."""
    now = int(time.time())

    def r(account, label, session, ago, windows, **extra):
        return {"account": account, "label": label, "session": session, "written_at": now - ago,
                "observed_at": now - ago, "api_ms": 1000, "windows": windows, **extra}

    return [
        r(PERSONAL, "Personal", "537f9cf4", 15, {"five_hour": {"used_percentage": 3, "resets_at": now + 15400},
                                                 "seven_day": {"used_percentage": 57, "resets_at": now + 380200}}),
        r(PERSONAL, "Personal", "1111aaaa", 900, {"five_hour": {"used_percentage": 1, "resets_at": now + 15400},
                                                  "seven_day": {"used_percentage": 55, "resets_at": now + 380200}}),
        r(RIT, "RIT-CS-DQL", "14887126", 13, {"five_hour": {"used_percentage": 7, "resets_at": now + 4600},
                                              "seven_day": {"used_percentage": 28, "resets_at": now + 553000}}),
        r("agy-primary", "Google AI Pro", "0e9aa7fa", 95,
          {"five_hour": {"used_percentage": 25.95, "resets_at": now + 10316},
           "seven_day": {"used_percentage": 31.81, "resets_at": now + 543116},
           "claude_gpt": {"used_percentage": claude_gpt, "resets_at": now + 17905}}, harness="agy"),
    ]


ENGINES = {"claude": [PERSONAL, RIT], "agy": True, "copilot": True}


def ns_open(wall, width=1920, height=1000, agy=AGY, engines=ENGINES, prefs=None, usage=None, scheme="dark"):
    init = (
        f"window.__agy = {json.dumps(agy)}; window.__engines = {json.dumps(engines)};"
        f"window.__usage = {json.dumps(usage if usage is not None else readings())};"
        f"window.__nsprefs = {json.dumps(prefs or {'default': None, 'last': None})};"
    )
    page = open_app(wall, width=width, height=height, init=init)
    wear_scheme(page, scheme)
    page.wait_for_timeout(300)
    return page


MENU_ROWS = "[...document.querySelectorAll('#new-menu .eng')].map((e) => e.querySelector('.eng-name').textContent)"
FOCUS_KEY = "document.activeElement === document.body ? 'body' : (document.activeElement.dataset.fk || document.activeElement.id)"


def new_session_menu(wall):
    """+ New session (#440, Variant A) on the desktop snapshot, which carries no
    readings: room comes from read_usage, accounts from the launcher's engine
    list, the default and last used from prefs.json. The main button names the
    default engine; the caret lists the others, Recommended first; focus stays
    on what the keyboard pressed through every redraw, and Escape returns it to
    the caret. Set $KLEPSYDRA_NS_SHOTS=1 for shots under shots/<date>/."""
    # The desktop snapshot has no usage; the menu's room is read_usage's.
    page = ns_open(wall, prefs={"default": None, "last": f"claude:{RIT}"})
    wall.check("usage" not in page.snapshot, "the desktop snapshot carries no readings", list(page.snapshot))
    btn = page.locator("#new-session")
    wall.check(btn.inner_text().split() == ["New", "Claude", "session", "RIT"] and btn.get_attribute("data-tip") == "Claude on RIT: 72% of the week left",
               "the button names the engine last started and its account, its room in the tooltip (the week binds)", [btn.inner_text(), btn.get_attribute("data-tip")])
    btn.click()
    page.wait_for_timeout(200)
    icons = page.evaluate("[...document.querySelectorAll('#new-session .ico svg, #new-menu .ico svg')].map((s) => s.namespaceURI === 'http://www.w3.org/2000/svg' && s.getBoundingClientRect().width > 0)")
    wall.check(len(icons) >= 1 and all(icons), "the engine's logo draws on the button", icons)
    wall.check(calls(page, "launch_session") == [["launch_session", {"engine": "claude", "account": RIT}]],
               "the main button launches the default engine on its account", calls(page, "launch_session"))

    # Keyboard: Enter on the caret opens the menu with focus on its first row.
    page.focus("#new-kind")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    rows = page.evaluate(MENU_ROWS)
    wall.check(rows == ["Antigravity", "Claude on Personal", "Copilot"],
               "the menu lists the other engines, the free-first Recommended one first, never the default", rows)
    wall.check(page.evaluate(FOCUS_KEY) == "h:agy", "opening puts focus on the first row", page.evaluate(FOCUS_KEY))
    personal = page.locator("#new-menu .eng", has_text="Claude on Personal")
    wall.check(personal.locator(".room b").inner_text() == "43%" and personal.locator(".room-detail").inner_text().startswith("week · resets "),
               "an account's room is the reconciled reading's binding window, one row however many sessions", personal.locator(".room").inner_text())
    page.focus(f"#new-menu [data-fk='h:claude:{PERSONAL}']")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    wall.check(page.evaluate(FOCUS_KEY) == f"h:claude:{PERSONAL}" and personal.locator(".eng-h").get_attribute("aria-expanded") == "true",
               "Enter on a row opens it and focus stays on it through the redraw", page.evaluate(FOCUS_KEY))
    send(page, page.snapshot)
    wall.check(page.evaluate(FOCUS_KEY) == f"h:claude:{PERSONAL}", "a snapshot arriving while the menu is open keeps focus", page.evaluate(FOCUS_KEY))
    models = page.evaluate("[...document.querySelectorAll('#new-menu .eng.open .model-name')].map((e) => e.textContent)")
    wall.check(models == ["Opus", "Sonnet", "Fable"], "Claude's row offers its models", models)
    page.focus(f"#new-menu [data-fk='m:claude:{PERSONAL}:sonnet']")
    page.keyboard.press("Space")
    page.wait_for_timeout(150)
    wall.check(page.evaluate(FOCUS_KEY) == f"m:claude:{PERSONAL}:sonnet", "picking a model keeps focus on it", page.evaluate(FOCUS_KEY))
    page.keyboard.press("Escape")
    page.wait_for_timeout(150)
    wall.check(page.locator("#new-menu").is_hidden() and page.evaluate(FOCUS_KEY) == "new-kind", "Escape closes the menu and returns focus to the caret",
               page.evaluate(FOCUS_KEY))
    page.close()

    # agy: models in their quota groups; a spent group's models are off; Start sends the model.
    page = ns_open(wall, usage=readings(claude_gpt=100))
    page.click("#new-kind")
    page.wait_for_timeout(250)
    groups = page.evaluate("[...document.querySelectorAll('#new-menu .eng.open .mgrp')].map((e) => e.textContent)")
    wall.check(len(groups) == 2 and groups[0] == "Gemini · 74% of the session, 68% of the week" and groups[1].startswith("Claude & GPT · spent, back "),
               "agy's models sit under their quota groups, each with its room", groups)
    off = page.evaluate("[...document.querySelectorAll('#new-menu .eng.open .model input')].map((i) => i.disabled)")
    wall.check(off == [False, False, False, True, True, True], "only the spent group's models are off", off)
    wall.check("leaving agy" not in page.locator("#new-menu").inner_text(), "no stale 'leaving agy today' note", None)
    page.click("#new-menu .model:has(input[value='gemini-3.8-flash-low'])")
    page.click("#new-menu .eng.open .eng-start")
    page.wait_for_timeout(200)
    wall.check(calls(page, "launch_session") == [["launch_session", {"engine": "agy", "model": "gemini-3.8-flash-low"}]] and page.locator("#new-menu").is_hidden(),
               "Start sends one launch of agy on the model picked and closes the menu", calls(page, "launch_session"))
    # The default is a setting: the menu names it and leads to its row, which changes the button.
    page.click("#new-kind")
    page.wait_for_timeout(250)
    wall.check(page.inner_text("#new-menu .mfoot-why").startswith("Default: "), "the menu says what the button starts, and why", page.inner_text("#new-menu .mfoot-why"))
    page.click("#new-menu .eng-settings")
    page.wait_for_timeout(200)
    got = page.evaluate("[!document.getElementById('settings').hidden, document.activeElement.closest('.settings-row')?.dataset.rowId, document.querySelector('#new-menu:popover-open') === null]")
    wall.check(got == [True, "new_session_default", True], "Change the default opens Settings on its row, the menu shut", got)
    got = page.evaluate("[...document.querySelectorAll('.settings-nav [aria-current]')].map((a) => a.dataset.section)")
    wall.check(got == ["sessions"], "the tab marked is that row's section", got)
    page.select_option("#row-new_session_default select", "copilot")
    page.wait_for_timeout(200)
    page.click("#settings-back")
    wall.check(calls(page, "set_new_session_default") == [["set_new_session_default", {"id": "copilot"}]] and "New Copilot session" in page.inner_text("#new-session"),
               "a default chosen there is saved in the app's prefs and the button names it", [calls(page, "set_new_session_default"), page.inner_text("#new-session")])
    page.close()

    # The saved default is judged before the button acts: a click while the engine list is
    # still on its way starts nothing, then the button names the saved engine.
    page = open_app(wall, init=(f"window.__agy = {json.dumps(AGY)}; window.__engines = {json.dumps(ENGINES)};"
                                f"window.__usage = {json.dumps(readings())}; window.__enginesHold = new Promise((r) => (window.__enginesCome = r));"
                                "window.__nsprefs = { default: 'copilot', last: null };"))
    page.wait_for_timeout(200)
    early = page.get_attribute("#new-session", "aria-disabled")
    page.click("#new-session", force=True)  # Playwright waits on an aria-disabled button
    page.wait_for_timeout(150)
    page.evaluate("window.__enginesCome()")
    page.wait_for_timeout(300)
    wall.check(early == "true" and calls(page, "launch_session") == [] and "New Copilot session" in page.inner_text("#new-session")
               and page.get_attribute("#new-session", "aria-disabled") is None,
               "until the saved default can be judged the button is off and a click starts nothing; then it names it",
               [early, calls(page, "launch_session"), page.inner_text("#new-session")])
    # One launch at a time, through any repaint: a launch still running keeps the button off.
    page.evaluate("() => { window.__launchHold = new Promise(() => {}); }")  # returning the promise would wait on it
    page.click("#new-session")
    page.wait_for_timeout(150)
    page.click("#new-kind", force=True)  # off while the launch runs; the menu still opens, and repaints the button
    page.wait_for_timeout(250)
    page.keyboard.press("Escape")
    page.click("#new-session", force=True)
    page.wait_for_timeout(150)
    wall.check(len(calls(page, "launch_session")) == 1 and page.get_attribute("#new-session", "aria-disabled") == "true",
               "a repaint while a launch runs never turns the button back on", calls(page, "launch_session"))
    page.close()

    # Missing engines stay listed, off, with the step that fixes them; agy failing is an error, not a sign-in.
    page = ns_open(wall, agy=None, engines={"claude": [RIT], "agy": False, "copilot": False})
    page.click("#new-kind")
    page.wait_for_timeout(250)
    copilot = page.locator("#new-menu .eng", has_text="Copilot")
    wall.check(copilot.locator(".eng-acct").inner_text() == "Not installed on this PC" and copilot.locator(".eng-start:visible").count() == 0,
               "no agy or Copilot: each is listed off, nothing to start", copilot.inner_text())
    copilot.locator(".eng-fix").click()
    page.wait_for_timeout(150)
    wall.check(copilot.locator(".eng-step code").inner_text() == "npm install -g @github/copilot" and copilot.locator(".eng-fix").get_attribute("aria-expanded") == "true",
               "How to install shows the one command", copilot.locator(".eng-step").inner_text())
    personal = page.locator("#new-menu .eng", has_text="Claude on Personal")
    wall.check(personal.locator(".eng-acct").inner_text() == "Installed, not signed in" and personal.locator(".eng-fix").inner_text() == "Sign in",
               "an account with readings but no login here offers Sign in", personal.inner_text())
    page.close()
    page = open_app(wall, init=(f"window.__engines = {json.dumps(ENGINES)}; window.__usage = {json.dumps(readings())};"
                                "window.__agyError = 'agy models did not answer.';"))
    page.wait_for_timeout(300)
    page.click("#new-kind")
    page.wait_for_timeout(250)
    agy = page.locator("#new-menu .eng", has_text="Antigravity")
    wall.check(agy.locator(".eng-acct").inner_text() == "agy models did not answer." and agy.locator(".eng-fix").inner_text() == "Try again"
               and agy.locator(".rec").is_hidden(),
               "agy installed but failing says why and offers a retry, never 'not signed in', and is not Recommended", agy.inner_text())
    page.close()

    # Narrow: the button stays one line and clear of the gear, the bar inside the window. The
    # app's window is 420 at its narrowest (fleet.rs); 390 is the mockup's phone width.
    for width, height in ((1920, 1000), (420, 844), (390, 844)):
        for scheme in ("dark", "light"):
            page = ns_open(wall, width=width, height=height, prefs={"default": None, "last": f"claude:{RIT}"}, scheme=scheme)
            box = page.evaluate("""() => {
              const r = (s) => document.querySelector(s).getBoundingClientRect();
              const b = r('#new-session'), k = r('#new-kind'), g = r('.gear');
              const hit = (a, c) => a.left < c.right && c.left < a.right && a.top < c.bottom && c.top < a.bottom;
              const out = [...document.querySelectorAll('.bar *')].some((e) => e.checkVisibility() && e.getBoundingClientRect().right > innerWidth + 0.5);
              return { h: Math.round(b.height), gearHitsCaret: hit(k, g), wide: out };
            }""")
            wall.check(box["h"] <= 40 and not box["gearHitsCaret"] and not box["wide"],
                       f"{width} {scheme}: the split button is one line, the gear clear of the caret, the bar inside the window", box)
            if os.environ.get("KLEPSYDRA_NS_SHOTS"):
                out = ROOT / "shots" / time.strftime("%Y-%m-%d")
                out.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(out / f"new-session-{width}-{scheme}-closed.png"))
            page.click("#new-kind")
            page.wait_for_timeout(250)
            menu = page.evaluate("""() => { const m = document.getElementById('new-menu').getBoundingClientRect();
              const k = document.getElementById('new-kind').getBoundingClientRect();
              return { top: Math.round(m.top - k.bottom), left: Math.round(m.left), right: Math.round(innerWidth - m.right) }; }""")
            wall.check(0 <= menu["top"] <= 12 and menu["left"] >= 0 and menu["right"] >= 0,
                       f"{width} {scheme}: the menu opens just under the caret, on screen", menu)
            if os.environ.get("KLEPSYDRA_NS_SHOTS"):
                page.screenshot(path=str(out / f"new-session-{width}-{scheme}-open.png"))
            page.close()


def one_line_toolbar(wall):
    """Beside the terminal (Split: 954 to 960 px of a 1920 screen) Split, Ledger, + New session with an
    account's badge and the gear stand on one line, none of them under More."""
    for width in (945, 954, 960):
        page = wall.open(width, 1000, 8)
        page.evaluate("document.getElementById('split').hidden = false")
        laid(page)
        laid(page)
        got = page.evaluate("""() => {
          const line = (sel) => {
            const els = [...document.querySelectorAll(sel)].filter((e) => e.checkVisibility());
            const mid = els.map((e) => { const b = e.getBoundingClientRect(); return (b.top + b.bottom) / 2; });
            return { ids: els.map((e) => e.id), spread: Math.round(Math.max(...mid) - Math.min(...mid)) };
          };
          return { tools: line('.tools button'), all: line('.tools button, #new-session, #new-kind, .gear'), wide: document.documentElement.scrollWidth > innerWidth };
        }""")
        wall.check(got["tools"] == {"ids": ["split", "ledger-open"], "spread": 0} and got["all"]["spread"] <= 2 and not got["wide"],
                   f"{width} px: Split, Ledger, + New session and the gear on one line", got)
        page.close()


def fleet_health(wall):
    """The bar's Fleet button: hidden with no doctor reading and while every
    check is ok (#248: healthy is quiet), red with a popover listing each check, failing first, and
    "Fleet ?" once the reading is stale. Set $KLEPSYDRA_HEALTH_SHOT to a path
    stem for a screenshot of the open list."""
    page = open_app(wall, 1920, 1000)
    state = """() => { const b = document.getElementById('health-open'), p = document.getElementById('health');
      return { hidden: b.hidden, label: b.textContent, tone: b.dataset.tone ?? null, open: p.matches(':popover-open'),
               rows: [...p.querySelectorAll('.health-checks li')].map((li) => li.innerText.replace(/\\s+/g, ' ').trim()) }; }"""
    wall.check(page.evaluate(state)["hidden"], "no reading, no button", None)
    ok = {**HEALTH, "failed": 0, "warned": 0, "checks": [c for c in HEALTH["checks"] if c["status"] == "ok"]}
    page.evaluate("(v) => window.__health.onmessage(v)", ok)
    got = page.evaluate(state)
    # Healthy is quiet, so the bar hides the button while every check is ok.
    wall.check(got["hidden"], "all ok hides the button (healthy is quiet)", got)
    page.evaluate("(v) => window.__health.onmessage(v)", HEALTH)
    page.click("#health-open")
    page.wait_for_timeout(150)
    got = page.evaluate(state)
    wall.check(
        got["label"] == "Fleet 1 failing" and got["tone"] == "red" and got["open"] and len(got["rows"]) == 5,
        "a failing check turns it red and it opens the list",
        got,
    )
    wall.check(got["rows"][0].startswith("Failing pane watcher"), "failing checks first", got["rows"])
    shot = os.environ.get("KLEPSYDRA_HEALTH_SHOT")
    if shot:
        page.screenshot(path=f"{shot}.png", clip={"x": 1920 - 600, "y": 0, "width": 600, "height": 420})
    page.keyboard.press("Escape")
    page.evaluate("(v) => window.__health.onmessage(v)", {**HEALTH, "stale": True})
    got = page.evaluate(state)
    wall.check([got["label"], got["tone"]] == ["Fleet ?", "stale"], "a doctor that stopped running says so", got)
    page.evaluate("(v) => window.__health.onmessage(v)", HEALTH)
    page.click("#health-open")
    page.evaluate("(v) => window.__health.onmessage(v)", ok)
    got = page.evaluate(state)
    wall.check(got["hidden"] and not got["open"], "all ok while the list is open hides the button and closes the list with it", got)
    calls = page.evaluate("window.__calls.filter(([c]) => c === 'health_subscribe')")
    wall.check(calls == [], "subscribing is a read, not an action", calls)
    page.close()


THEMES = {t: json.loads((ROOT / f"src/fleet/themes/{t}.json").read_text()) for t in ("kourai", "professions", "dicebear")}
# Each card's key, name, face, epithet and accent; the picker; the keeper.
LOOKS = """() => ({
  cards: [...document.querySelectorAll('#wall .card')].map((c) => ({
    key: c.dataset.key,
    name: c.querySelector('.name').textContent,
    face: c.querySelector('.face').getAttribute('src'),
    epithet: c.querySelector('.epithet').hidden ? null : c.querySelector('.epithet').textContent,
    accent: c.style.getPropertyValue('--accent'),
    figure: c.classList.contains('has-figure'),
  })),
  picker: document.querySelector('#row-character_theme [aria-checked=true]')?.dataset.value,
  options: [...document.querySelectorAll('#row-character_theme [role=radio]')].map((o) => [o.dataset.value, o.textContent]),
  keeper: document.querySelector('.keeper').getAttribute('src'),
  focus: document.activeElement.className,
  theme: document.documentElement.dataset.theme,
})"""
SAVE_MS = int(re.search(r"THEME_SAVE_MS = (\d+)", (ROOT / "src/fleet/theme.js").read_text()).group(1))


def worn(wall, page, theme, got, what):
    """Each cast card wears `theme`'s name, face and epithet; the picker and keeper agree."""
    cast = THEMES[theme]["characters"]
    worn = {s["session_id"]: s.get("face") for s in page.snapshot_all}
    cards = [c for c in got["cards"] if worn.get(c["key"]) in cast]
    def ok(c):
        ch = cast[worn[c["key"]]]
        return (
            c["name"] == ch["name"]
            and c["face"] == f"fleet/faces/{theme}/{ch['face']}-192.webp"
            and c["epithet"] == ch.get("epithet")
            and c["figure"] == ("head" in ch)
            and c["accent"] == ch["accent"]
        )
    wrong = [c for c in cards if not ok(c)]
    keeper = f"fleet/faces/{theme}/{cast[THEMES[theme]['keeper']]['face']}-full.webp"
    wall.check(cards and not wrong and got["picker"] in (None, theme) and got["keeper"] == keeper, f"{what}: every cast card wears {theme}", [wrong[:2], got["picker"], got["keeper"]])


def gauge_opacity_slider(wall):
    """The meter's Background (#438): Settings' slider shows the saved opacity; arrow
    steps show at once and are saved once, where the slider rests; with no push
    back from the app (Tauri does not order one before the reply) the thumb
    stays where it was asked. Reset goes back to the app's default at once."""
    page = open_settings(wall, init="window.__savedOpacity = 35;")
    slider = "#row-gauge_opacity input"
    read = f"(() => {{ const i = document.querySelector('{slider}'); return [i.value, document.querySelector('#row-gauge_opacity .range-value').textContent, i.getAttribute('aria-valuetext')]; }})()"
    got = page.evaluate(read)
    wall.check(got == ["35", "35%", "35%"], "the slider shows the saved opacity, in words too", got)
    box = page.locator(slider).bounding_box()
    wall.check(box is not None and box["height"] >= 24, "the slider is a real target", box)
    before = len(page.evaluate("window.__calls"))
    page.focus(slider)
    for _ in range(3):
        page.keyboard.press("ArrowRight")
    early = page.evaluate("window.__calls")[before:]
    shown = page.evaluate(read)
    page.wait_for_timeout(600)
    calls = page.evaluate("window.__calls")[before:]
    value = page.evaluate(read)
    wall.check(early == [] and shown[1] == "50%" and calls == [["set_gauge_opacity", {"opacity": 50}]] and value[0] == "50",
               "arrow steps show at once and save once, where the slider rests; the thumb stays", [early, shown, calls, value])
    before = len(page.evaluate("window.__calls"))
    page.click("#row-gauge_opacity .row-reset")
    page.wait_for_timeout(600)
    got = [page.evaluate(read)[0], page.evaluate("window.__calls")[before:], page.evaluate("[document.querySelector('#row-gauge_opacity .row-reset').hidden, document.activeElement.type]")]
    wall.check(got == ["85", [["set_gauge_opacity", {"opacity": 85}]], [True, "range"]], "Reset saves the default once, hides itself and leaves the focus on the slider", got)
    page.close()


def themes_switch_live(wall):
    """Characters (#135): the saved theme arrives over theme_subscribe and the
    wall wears it; a switch from the tray (a new message) or the picker
    repaints every card's name, face and epithet at once and never its accent,
    order or focus; the picker asks the app to save it; an unknown theme is
    Kourai."""
    page = open_app(wall, 1920, 1000, theme="professions")
    page.click("#settings-open")  # the page, its picker with it, is built on first open
    page.click("#settings-back")
    page.wait_for_timeout(SETTLE_MS)
    got = page.evaluate(LOOKS)
    worn(wall, page, "professions", got, "the saved theme on load")
    wall.check(got["options"] == [["kourai", "Kourai"], ["professions", "Professions"], ["dicebear", "DiceBear"]],
               "the picker offers the three themes, Kourai first", got["options"])
    base = got
    page.locator(".card .jump:not([aria-disabled='true'])").first.focus()
    for theme in ("dicebear", "kourai", "professions"):
        page.evaluate("(t) => window.__theme.onmessage(t)", theme)
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(LOOKS)
        worn(wall, page, theme, got, "a tray switch, live")
        keys = [c["key"] for c in got["cards"]]
        wall.check(keys == [c["key"] for c in base["cards"]] and got["focus"] == "jump" and got["theme"] == theme,
                   f"{theme}: the same cards in the same order, focus kept, html[data-theme] set", [keys, got["focus"], got["theme"]])
    before = len(page.evaluate("window.__calls"))
    wear(page, "dicebear")
    page.wait_for_timeout(SETTLE_MS)
    worn(wall, page, "dicebear", page.evaluate(LOOKS), "the picker, at once")
    page.wait_for_timeout(SAVE_MS)
    calls = page.evaluate("window.__calls")[before:]
    wall.check(calls == [["set_theme", {"theme": "dicebear"}]], "the picker asks the app to save the theme, once", calls)
    # An arrow key over the row wears each step at once and saves once, where it rests.
    page.click("#settings-open")
    before = len(page.evaluate("window.__calls"))
    page.focus("#row-character_theme [aria-checked='true']")
    seen = []
    for _ in range(2):
        page.keyboard.press("ArrowUp")
        page.wait_for_timeout(120)
        seen.append(page.evaluate("[document.documentElement.dataset.theme, document.querySelector('#wall .card .name').textContent]"))
    early = page.evaluate("window.__calls")[before:]
    page.wait_for_timeout(SAVE_MS + 200)
    calls = page.evaluate("window.__calls")[before:]
    wall.check([t for t, _ in seen] == ["professions", "kourai"] and early == [] and calls == [["set_theme", {"theme": "kourai"}]],
               "arrow keys wear each theme at once and save once, where the row rests", [seen, early, calls])
    page.click("#settings-back")
    page.evaluate("window.__theme.onmessage('dicebear')")
    page.wait_for_timeout(SETTLE_MS)
    page.evaluate("window.__theme.onmessage('dicebear')")
    page.wait_for_timeout(SETTLE_MS)
    wall.check(page.evaluate("window.__calls").count(["set_theme", {"theme": "dicebear"}]) == 1, "the app's echo saves nothing again", page.evaluate("window.__calls")[before:])
    for bad in ("Professions", "", "__proto__", None, 3):
        page.evaluate("(t) => window.__theme.onmessage(t)", bad)
        page.wait_for_timeout(100)
        got = page.evaluate(LOOKS)
        worn(wall, page, "kourai", got, f"an unknown theme {bad!r} is Kourai")
    pick(page, "compact")
    page.wait_for_timeout(SETTLE_MS)
    page.evaluate("window.__theme.onmessage('professions')")
    page.wait_for_timeout(SETTLE_MS)
    worn(wall, page, "professions", page.evaluate(LOOKS), "a switch on the compact wall")
    page.close()


def themes_keeper_and_portrait(wall):
    """In each theme the empty wall's keeper is the theme's own and loads, and
    every cast card's portrait button opens its full picture, loaded (Kourai's
    portrait; the others' face drawn large), comfortable and compact."""
    for theme in THEMES:
        page = open_app(wall, 1920, 1000, keep=lambda s: False, theme=theme)
        page.wait_for_function("document.querySelector('.keeper').complete")
        got = page.evaluate("(() => { const k = document.querySelector('.keeper'); return [k.getAttribute('src'), k.naturalWidth, document.getElementById('empty').checkVisibility()]; })()")
        cast = THEMES[theme]["characters"]
        wall.check(got[0] == f"fleet/faces/{theme}/{cast['af_nicole']['face']}-full.webp" and got[1] >= 512 and got[2],
                   f"{theme}: the empty wall's keeper is the theme's and loads", got)
        page.close()
        page = open_app(wall, 1920, 1000, theme=theme)
        worn = {s["session_id"]: s.get("face") for s in page.snapshot_all}
        for density in ("comfortable", "compact"):
            pick(page, density)
            page.wait_for_timeout(SETTLE_MS)
            bad = []
            keys = [k for k in page.evaluate("[...document.querySelectorAll('#wall .card')].map((c) => c.dataset.key)") if worn.get(k) in cast]
            for key in keys:
                page.locator(f'.card[data-key="{key}"] .look:visible').click()
                page.wait_for_function("document.getElementById('portrait').open && (document.querySelector('#portrait img.full').hidden ? document.querySelector('#portrait video.full-loop').readyState >= 1 : document.querySelector('#portrait img.full').complete)")
                got = page.evaluate(PORTRAIT_SHOWN)
                ch = cast[worn[key]]
                if got != [portrait_file(theme, ch), got[1], ch["name"]] or got[1] < 512:
                    bad.append(got)
                page.keyboard.press("Escape")
                page.wait_for_function("!document.getElementById('portrait').open")
            wall.check(keys and not bad, f"{theme}, {density}: each cast card opens its full picture", bad[:3])
        page.close()


def themes_fit(wall):
    """Each theme's comfortable wall still fits: three cards at 945x1000 and
    eight at 1920x1000, unscrolled, with the picker in the bar."""
    for theme in THEMES:
        for width, height, cards, grids in COMFORTABLE_FIT:
            page = wall.open(width, height, cards, query=f"&theme={theme}")
            pick(page, "comfortable")
            page.wait_for_timeout(SETTLE_MS)
            got = page.evaluate(STATE)
            faces = page.evaluate("[...document.querySelectorAll('#wall .face')].map((f) => f.getAttribute('src'))")
            ok = got["density"] == "comfortable" and not got["scrolls"] and got["bottom"] <= height and min(c for c, _ in grids) - 1 <= got["columns"] <= max(c for c, _ in grids)  # fewer and larger where they fit
            wall.check(ok and any(f.startswith(f"fleet/faces/{theme}/") for f in faces), f"{theme}: {cards} comfortable cards fit {width}x{height}", got)
            page.close()


EVERYWHERE = """(worn) => {
  const text = (sel) => document.querySelector(sel)?.textContent ?? '';
  const portrait = document.getElementById('portrait');
  return {
    theme: document.documentElement.dataset.theme,
    density: document.getElementById('wall').dataset.density,
    cards: [...document.querySelectorAll('#wall .card')].map((c) => ({
      key: c.dataset.key, name: c.querySelector('.name').textContent,
      face: c.querySelector('.face').getAttribute('src'), accent: c.style.getPropertyValue('--accent'),
      epithet: c.querySelector('.epithet').hidden ? null : c.querySelector('.epithet').textContent,
    })),
    portrait: portrait.open ? [text('#portrait-name'), (() => { const v = portrait.querySelector('video.full-loop'); return v && !v.hidden ? v.getAttribute('poster') : portrait.querySelector('img.full').getAttribute('src'); })(), text('#portrait .epithet')] : null,
    ledger: document.getElementById('ledger').open ? text('#ledger section[aria-labelledby=ledger-characters]') : null,
    docked: document.getElementById('ledger').dataset.mode,
    keeper: document.querySelector('.keeper').getAttribute('src'),
  };
}"""


def theme_everywhere(wall):
    """One switch, every surface: with the Ledger docked, and a portrait
    opened after each switch, each theme in turn shows only its own names, faces, epithets and accents
    on the cards (Comfortable and Compact), in the portrait, in the Ledger's
    Tokens by character and in the empty wall's keeper."""
    page = wall.open(1920, 1000, 16)
    pick(page, "comfortable")
    press_ledger(page)
    page.wait_for_selector("#ledger section[aria-labelledby=ledger-characters]")
    page.wait_for_timeout(SETTLE_MS)
    worn = {s["session_id"]: s.get("face") for s in json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())["sessions"]}
    ledger_faces = set(json.loads((ROOT / "scripts/fixtures/ledger-demo.json").read_text())["day"]["faces"].values())
    michael = next(k for k, v in worn.items() if v == "am_michael")
    for density in ("comfortable", "compact"):
        if density == "compact":
            page.keyboard.press("Escape")
            page.wait_for_function("!document.getElementById('portrait').open")
            pick(page, "compact")
            page.wait_for_timeout(SETTLE_MS)
        for theme in ("professions", "dicebear", "kourai"):
            wear(page, theme)  # the settings page shuts a portrait left open
            page.wait_for_timeout(SETTLE_MS)
            if density == "comfortable":
                page.locator(f'.card[data-key="{michael}"] .look:visible').click()
                page.wait_for_function("document.getElementById('portrait').open")
                page.wait_for_timeout(SETTLE_MS)
            got = page.evaluate(EVERYWHERE)
            cast = THEMES[theme]["characters"]
            others = {c["name"] for t, th in THEMES.items() if t != theme for v, c in th["characters"].items() if c["name"] != cast[v]["name"]}
            bad = []
            for c in got["cards"]:
                ch = cast.get(worn.get(c["key"]))
                if ch and [c["name"], c["face"], c["accent"], c["epithet"]] != [ch["name"], f"fleet/faces/{theme}/{ch['face']}-192.webp", ch["accent"], ch.get("epithet")]:
                    bad.append(c)
            ledger_names = [cast[v]["name"] for v in ledger_faces if v in cast]
            stale = [n for n in others if n in (got["ledger"] or "")]
            portrait_ok = got["portrait"] is None if density == "compact" else got["portrait"] == [cast["am_michael"]["name"], portrait_file(theme, cast["am_michael"]), cast["am_michael"].get("epithet", "")]
            ok = (got["theme"] == theme and got["density"] == density and not bad and portrait_ok
                  and got["ledger"] and all(n in got["ledger"] for n in ledger_names) and not stale and got["docked"] == "docked"
                  and got["keeper"] == f"fleet/faces/{theme}/{cast['af_nicole']['face']}-full.webp")
            wall.check(ok, f"{density}, {theme}: cards, portrait, docked Ledger and keeper show only {theme}", {"bad": bad[:2], "portrait": got["portrait"], "stale": stale, "ledger": (got["ledger"] or "")[:160], "theme": got["theme"]})
    page.close()


def ledger_back_from_settings(wall):
    """A docked Ledger is there again the moment Settings closes, in the theme
    chosen there, with no read for the theme; it reads once, 5 s after its last
    read, for what it missed, and never goes blank meanwhile. The demo's snapshots
    never stop, so an open Ledger rightly reads every 5 s: the reads are timed by the
    page's own clock, and one that comes sooner than that after another is one too many."""
    soon = 4500  # under drawer.js's REFRESH_MS by more than a slow page's delay
    page = wall.open(1920, 1000, 16)
    page.evaluate("""() => {
      window.__reads = [];
      const real = window.fetch;
      window.fetch = (url, ...rest) => { if (String(url).includes('ledger-demo.json')) window.__reads.push(performance.now()); return real(url, ...rest); };
    }""")
    press_ledger(page)
    page.wait_for_selector("#ledger section[aria-labelledby=ledger-characters]")
    page.evaluate("""() => {
      window.__blank = 0;
      new MutationObserver(() => { if (!document.querySelector('#ledger section[aria-labelledby=ledger-characters]')) window.__blank++; })
        .observe(document.getElementById('ledger'), { childList: true, subtree: true });
    }""")
    page.click("#settings-open")
    missed = page.evaluate("window.__reads.length")  # shut under Settings, it reads nothing
    page.click("#row-character_theme [data-value=professions]")
    page.wait_for_function("document.documentElement.dataset.theme === 'professions'")
    page.click("#settings-back")
    text = page.evaluate("document.querySelector('#ledger section[aria-labelledby=ledger-characters]')?.textContent ?? ''")
    names = [any(c["name"] in text for c in THEMES[t]["characters"].values()) for t in ("professions", "kourai")]
    too_soon = f"window.__reads.filter((at, i, all) => i && at - all[i - 1] < {soon}).length"
    early = page.evaluate(too_soon)
    wall.check(names == [True, False] and early == 0, "back from Settings the Ledger shows at once in the new theme, with no read", [names, early, text[:120]])
    # From its first read after Settings until just before the next snapshot's is due.
    page.wait_for_function("([i, ms]) => performance.now() > window.__reads[i] + ms", arg=[missed, soon])
    got = [page.evaluate("([i, ms]) => window.__reads.slice(i).filter((at) => at < window.__reads[i] + ms).length", [missed, soon]), page.evaluate(too_soon), page.evaluate("window.__blank")]
    wall.check(got == [1, 0, 0], "it reads once for what it missed and is never blank", got)
    page.close()


def refused_saves_say_so(wall):
    """A density prefs.json refused says so on its row, as a refused theme
    does, and the next save that takes clears it (#484: a corrupt prefs.json
    reads as the defaults, so silence looked saved)."""
    density = "prefs.json could not be saved, so the density is not kept."
    page = open_settings(wall)
    page.evaluate("(m) => { window.__fails = { set_wall_density: m }; }", density)
    note = "[document.getElementById('note-card_density').textContent, document.querySelector('#row-card_density [aria-checked=true]').dataset.value]"
    page.click("#row-card_density [data-value=compact]")
    page.wait_for_timeout(SETTLE_MS)
    got = page.evaluate(note)
    wall.check(got == [f"Not saved: {density}", "compact"], "a refused density save says why on its row, which shows what the wall wears", got)
    page.evaluate("dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(SETTLE_MS)
    got = page.evaluate(note)
    wall.check(got[0] == f"Not saved: {density}", "back at the window it still says so: nothing newer was saved", got)
    page.evaluate("window.__fails = null")
    page.click("#row-card_density [data-value=comfortable]")
    page.wait_for_timeout(SETTLE_MS)
    got = page.evaluate(note)
    wall.check(got == ["", "comfortable"], "the next density save that takes clears the note", got)
    page.close()


def theme_save_flushes_and_says_when_refused(wall):
    """A choice still waiting to be saved is saved at once when the picker
    loses focus (a click on the tray's Quit takes it away), and only once; a
    save prefs.json refuses says so beside the picker, and the theme the app
    sends back is worn again."""
    page = open_app(wall, 1920, 1000)
    page.click("#settings-open")
    before = len(page.evaluate("window.__calls"))
    page.click("#row-character_theme [data-value=professions]")
    page.focus("#row-ping .tog")
    page.wait_for_timeout(100)
    early = page.evaluate("window.__calls")[before:]
    page.wait_for_timeout(SAVE_MS + 200)
    late = page.evaluate("window.__calls")[before:]
    wall.check(early == [["set_theme", {"theme": "professions"}]] and late == early, "a blur saves the waiting choice at once, and once", [early, late])
    page.click("#settings-back")
    page.evaluate("window.__setThemeFails = 'prefs.json could not be written: the theme is still kourai, not dicebear.'")
    wear(page, "dicebear")
    page.wait_for_timeout(SAVE_MS + 200)
    page.evaluate("window.__theme.onmessage('kourai')")
    page.wait_for_timeout(SETTLE_MS)
    got = page.evaluate("[document.getElementById('theme-note').textContent, document.getElementById('theme-note').checkVisibility(), document.documentElement.dataset.theme, document.querySelector('#row-character_theme [aria-checked=true]').dataset.value]")
    wall.check(got == ["Not saved: prefs.json could not be written: the theme is still kourai, not dicebear.", True, "kourai", "kourai"],
               "a refused save says why, and the wall wears the theme the app kept", got)
    logs = page.evaluate("window.__logs ?? []")
    want = {
        "level": 5,
        "message": "set_theme refused theme dicebear: prefs.json could not be written: the theme is still kourai, not dicebear.",
        "location": "fleet/wall.js",
    }
    wall.check([{k: entry.get(k) for k in want} for entry in logs] == [want],
               "the refusal reaches the app's log once, at error, naming the theme and why", logs)
    page.evaluate("window.__setThemeFails = null")
    wear(page, "professions")
    page.wait_for_timeout(SAVE_MS + 200)
    note = page.evaluate("document.getElementById('theme-note').textContent")
    wall.check(note == "", "the next save clears the note", note)
    page.close()


# Keeps the first card the wall ever paints: its name and face as first drawn.
FIRST_CARD = """
new MutationObserver((_, obs) => {
  const card = document.querySelector('#wall .card');
  if (!card || window.__first) return;
  window.__first = { key: card.dataset.key, name: card.querySelector('.name').textContent, face: card.querySelector('.face').getAttribute('src'), theme: document.documentElement.dataset.theme };
  obs.disconnect();
}).observe(document, { childList: true, subtree: true });
"""


def hold_theme_until_fleet(page, theme):
    """Hold theme `theme`'s file (Kourai's comes with the page) and note when the demo fleet has arrived."""
    held = {"routes": [], "fleet": False}
    page.on("requestfinished", lambda r: r.url.endswith("fleet-demo.json") and held.__setitem__("fleet", True))
    if theme != "kourai":
        page.route(f"**/fleet/themes/{theme}.json", lambda r: held["routes"].append(r))
    return held


def release_after_fleet(page, held):
    """Let the held theme file go once the fleet is in and a page that did not
    wait would have painted; a page that waits fetches no fleet before its
    theme, so anyway a second before THEME_WAIT_MS, past the wall's 1.5 s
    wait for the app's word, so a fallback that cut the load short shows."""
    deadline = time.monotonic() + THEME_WAIT_MS / 1000 - 1
    while not held["fleet"] and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    page.wait_for_timeout(400)
    for r in held["routes"]:
        r.continue_()


STRIP_FIRST = """
new MutationObserver((_, obs) => {
  const img = document.querySelector('#strip .face img');
  if (!img || !img.getAttribute('src') || window.__first) return;
  window.__first = { id: img.parentElement.dataset.id, face: img.getAttribute('src'), label: img.parentElement.getAttribute('aria-label') };
  obs.disconnect();
}).observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ['src'] });
"""


def strip_first_paint(wall):
    """The gauge's strip first draws in the theme worn: with ?theme= and the
    theme's file arriving after the fleet, its first portrait already wears it."""
    worn = {s["session_id"]: s.get("face") for s in json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())["sessions"]}
    for theme in ("professions", "dicebear"):
        page = wall.browser.new_page(viewport={"width": 1200, "height": 400})
        page.add_init_script(STRIP_FIRST)
        held = hold_theme_until_fleet(page, theme)
        page.goto(f"http://127.0.0.1:{wall.port}/src/index.html?demo&theme={theme}")
        release_after_fleet(page, held)
        painted(page, "!!window.__first")
        first = page.evaluate("window.__first")
        ch = THEMES[theme]["characters"].get(worn.get(first["id"]))
        ok = ch and first["face"].startswith(f"fleet/faces/{theme}/") and first["label"].startswith(f"{ch['name']},")
        wall.check(ok, f"{theme}: the strip's first portrait already wears it", first)
        page.close()


def theme_first_paint(wall):
    """With a saved theme, the first card the wall paints already wears it:
    no frame of another theme first, from the app's saved choice or a
    browser page's ?theme=."""
    worn = {s["session_id"]: s.get("face") for s in json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())["sessions"]}
    for theme in THEMES:
        for how in ("app", "page"):
            if how == "app":
                page = open_app(wall, 1920, 1000, theme=theme, init=FIRST_CARD)
            else:
                # The theme's file arrives only after the fleet has: a wall that painted
                # before its theme would show its first card in Kourai.
                page = wall.browser.new_page(viewport={"width": 1920, "height": 1000})
                page.add_init_script(FIRST_CARD)
                held = hold_theme_until_fleet(page, theme)
                page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8&theme={theme}")
                release_after_fleet(page, held)
                painted(page, "document.querySelectorAll('#wall > .card').length === 8")
            first = page.evaluate("window.__first")
            ch = THEMES[theme]["characters"].get(worn.get(first["key"])) if first else None
            ok = first and ch and first["name"] == ch["name"] and first["face"].startswith(f"fleet/faces/{theme}/") and first["theme"] == theme
            wall.check(ok, f"{theme} ({how}): the first card painted already wears it", first)
            page.close()


def theme_stale_load_leaves_the_choice(wall):
    """A load the picker has moved past changes nothing when it lands: with
    Professions and then DiceBear asked for and both files held, a page
    hidden meanwhile saves DiceBear the moment it is worn (not 600 ms
    later), and an older word from the app during DiceBear's load does not
    replace it."""
    for older in (False, True):
        page = open_app(wall, 1920, 1000)
        held = {}
        def keep(theme):
            return lambda route: held.__setitem__(theme, route)
        for theme in ("professions", "dicebear"):
            page.route(f"**/fleet/themes/{theme}.json", keep(theme))
        before = len(page.evaluate("window.__calls"))
        wear(page, "professions")
        wear(page, "dicebear")
        page.wait_for_timeout(200)
        if older:
            page.evaluate("window.__theme.onmessage('kourai')")
        else:
            page.evaluate("dispatchEvent(new Event('pagehide'))")
        held["professions"].continue_()
        page.wait_for_timeout(200)
        held["dicebear"].continue_()
        page.wait_for_timeout(300)
        early = page.evaluate("window.__calls")[before:]
        page.wait_for_timeout(SAVE_MS + 200)
        late = page.evaluate("window.__calls")[before:]
        theme = page.evaluate("document.documentElement.dataset.theme")
        if older:
            wall.check(theme == "dicebear" and late == [["set_theme", {"theme": "dicebear"}]],
                       "an older word from the app during DiceBear's load leaves DiceBear, saved", [theme, late])
        else:
            wall.check(theme == "dicebear" and early == [["set_theme", {"theme": "dicebear"}]] and late == early,
                       "a page hidden while DiceBear loads saves it the moment it is worn, once", [theme, early, late])
        page.close()


THEME_WAIT_MS = int(re.search(r"THEME_WAIT_MS = (\d+)", (ROOT / "src/fleet/theme.js").read_text()).group(1))


def theme_file_that_never_answers(wall):
    """A theme file that never answers holds no surface blank: the wall
    paints within THEME_WAIT_MS (and a little) in Kourai, the note says the
    theme is still loading, and the theme takes over when its file comes,
    from the app's saved choice and from ?theme=; the gauge strip draws in
    Kourai and turns too. A theme picked before the app names one, which
    then fails, still lets the wall paint."""
    slack = 2.5
    for how in ("app", "page"):
        held = []
        t0 = time.monotonic()
        if how == "app":
            page = open_app(wall, 1920, 1000, theme="professions", before=lambda p: p.route("**/fleet/themes/professions.json", lambda r: held.append(r)))
        else:
            page = wall.browser.new_page(viewport={"width": 1920, "height": 1000})
            watch(page)
            page.route("**/fleet/themes/professions.json", lambda r: held.append(r))
            page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8&theme=professions")
            painted(page, "document.querySelectorAll('#wall > .card').length === 8")
        took = time.monotonic() - t0
        got = page.evaluate("[document.documentElement.dataset.theme, document.querySelector('#wall .card .face').getAttribute('src'), document.getElementById('theme-note').textContent]")
        wall.check(held and took < THEME_WAIT_MS / 1000 + slack and got[0] == "kourai" and got[1].startswith("fleet/faces/kourai/") and got[2] == "Loading the Professions theme…",
                   f"{how}: a theme file that never answers: the wall paints in {took:.1f} s, in Kourai, and says it is loading", [took, got])
        for r in held:
            r.continue_()
        page.wait_for_timeout(600)
        got = page.evaluate("[document.documentElement.dataset.theme, document.querySelector('#wall .card .face').getAttribute('src'), document.getElementById('theme-note').textContent]")
        wall.check(got[0] == "professions" and got[1].startswith("fleet/faces/professions/") and got[2] == "",
                   f"{how}: when the file comes, the theme takes over and the note goes", got)
        page.close()
    # Picked before the app's word, then failed after it: the wall still paints.
    held = []
    t0 = time.monotonic()
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000})
    fixture = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    at = fixture.pop("at")
    page.add_init_script(TAURI_STUB % json.dumps(shifted(fixture, int(time.time()) - at)))
    page.add_init_script("window.__themeDelay = 500;")
    watch(page)
    page.route("**/fleet/themes/dicebear.json", lambda r: held.append(r))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
    page.wait_for_function("window.__theme !== undefined")  # the wall's script has run
    wear(page, "dicebear")
    page.wait_for_timeout(900)
    for r in held:
        r.abort()
    try:
        page.wait_for_function("document.querySelectorAll('#wall > .card').length > 0", timeout=int((THEME_WAIT_MS / 1000 + slack) * 1000))
        cards = page.evaluate("document.querySelectorAll('#wall > .card').length")
    except Exception:
        cards = 0
    note = page.evaluate("document.getElementById('theme-note').textContent")
    wall.check(cards > 0 and note == "Not switched: the DiceBear theme could not be loaded.", "a theme picked before the app's word that fails after it: the wall still paints, and says why", [cards, note, round(time.monotonic() - t0, 1)])
    page.close()
    # Picked before the app's word, its file never answering: the wall paints within THEME_WAIT_MS.
    held = []
    t0 = time.monotonic()
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000})
    page.add_init_script(TAURI_STUB % json.dumps(shifted(fixture, int(time.time()) - at)))
    page.add_init_script("window.__themeDelay = 500;")
    watch(page)
    page.route("**/fleet/themes/dicebear.json", lambda r: held.append(r))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html")
    page.wait_for_function("window.__theme !== undefined")  # the wall's script has run
    wear(page, "dicebear")
    try:
        page.wait_for_function("document.querySelectorAll('#wall > .card').length > 0", timeout=int((THEME_WAIT_MS / 1000 + slack) * 1000))
        cards = page.evaluate("document.querySelectorAll('#wall > .card').length")
    except Exception:
        cards = 0
    took = time.monotonic() - t0
    note = page.evaluate("document.getElementById('theme-note').textContent")
    wall.check(held and cards > 0 and took < THEME_WAIT_MS / 1000 + slack and note == "Loading the DiceBear theme…",
               f"a theme picked before the app's word whose file never answers: the wall paints in {took:.1f} s and says it is loading", [cards, note])
    for r in held:
        r.continue_()
    page.wait_for_timeout(600)
    got = page.evaluate("[document.documentElement.dataset.theme, document.getElementById('theme-note').textContent]")
    wall.check(got == ["dicebear", ""], "and wears it when the file comes", got)
    page.close()
    # The gauge strip.
    held = []
    t0 = time.monotonic()
    page = wall.browser.new_page(viewport={"width": 1200, "height": 400})
    page.route("**/fleet/themes/professions.json", lambda r: held.append(r))
    page.goto(f"http://127.0.0.1:{wall.port}/src/index.html?demo&theme=professions")
    try:
        page.wait_for_function("!!document.querySelector('#strip .face img[src]')", timeout=int((THEME_WAIT_MS / 1000 + slack) * 1000))
        first = page.evaluate("document.querySelector('#strip .face img').getAttribute('src')")
    except Exception:
        first = None
    took = time.monotonic() - t0
    wall.check(held and first and first.startswith("fleet/faces/kourai/"), f"the strip draws in {took:.1f} s, in Kourai, while its theme's file never answers", first)
    for r in held:
        r.continue_()
    page.wait_for_timeout(600)
    now = page.evaluate("document.querySelector('#strip .face img')?.getAttribute('src')")
    wall.check(bool(now) and now.startswith("fleet/faces/professions/"), "and turns when the file comes", now)
    page.close()


STRIP_KEEPER = """
async () => {
  const { mountStrip } = await import('/src/fleet/strip.js');
  const { loadTheme } = await import('/src/fleet/theme.js');
  const old = document.getElementById('strip');
  const el = old.cloneNode(false);
  el.hidden = true;
  old.replaceWith(el);
  let cast = await loadTheme('professions');
  const render = mountStrip(el, { open() {}, cast: () => cast });
  window.__strip = { el, render, set: (c) => { cast = c; render([], Date.now()); }, bare: { ...cast, keeper: null } };
  render([], Date.now());
}
"""
STRIP_BOX = """() => {
  const b = document.querySelector('#strip .face.rest'), i = b.querySelector('img'), g = b.querySelector('.glyph');
  const box = (e) => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return { w: r.width, h: r.height, display: c.display, cx: r.left + r.width / 2, cy: r.top + r.height / 2 }; };
  return { button: box(b), img: box(i), src: i.getAttribute('src'), glyph: g && box(g) };
}"""


def strip_keeper_states(wall):
    """With no sessions the gauge strip is one button: the keeper's face, and for
    a theme with no keeper a plain wall mark that sits centred with no image
    sliver (badge.css's `.face img { display: block }` once beat [hidden]), also
    after a switch from a keeper, whose face must be gone."""
    page = wall.browser.new_page(viewport={"width": 1200, "height": 400})
    page.goto(f"http://127.0.0.1:{wall.port}/src/index.html?still=1&zoom=3&theme=professions")
    page.wait_for_selector("#strip", state="attached")
    page.evaluate(STRIP_KEEPER)
    page.wait_for_selector("#strip .face.rest img[src]")
    got = page.evaluate(STRIP_BOX)
    wall.check(got["img"]["display"] == "block" and got["img"]["w"] > 20 and not got["glyph"], "the keeper's face fills its button", got)
    shot = pathlib.Path(os.environ["STRIP_SHOTS"]) if os.environ.get("STRIP_SHOTS") else None
    if shot:
        page.locator("#strip").screenshot(path=str(shot / "keeper-strip-browser-keeper.png"))
    page.evaluate("window.__strip.set(window.__strip.bare)")
    got = page.evaluate(STRIP_BOX)
    centred = abs(got["glyph"]["cx"] - got["button"]["cx"]) < 1 and abs(got["glyph"]["cy"] - got["button"]["cy"]) < 1 if got["glyph"] else False
    ok = got["img"]["display"] == "none" and got["src"] is None and got["glyph"] and abs(got["glyph"]["w"] - got["glyph"]["h"]) < 1 and centred
    wall.check(ok, "switching to a theme with no keeper leaves a centred wall mark, no face and no image", got)
    if shot:
        page.locator("#strip").screenshot(path=str(shot / "keeper-strip-browser-switched-plain.png"))
    page.evaluate("window.__strip.el.replaceChildren(); window.__strip.render([], Date.now())")
    got = page.evaluate(STRIP_BOX)
    centred = abs(got["glyph"]["cx"] - got["button"]["cx"]) < 1 and abs(got["glyph"]["cy"] - got["button"]["cy"]) < 1 if got["glyph"] else False
    wall.check(got["img"]["display"] == "none" and got["glyph"] and centred, "a fresh plain button draws the same", got)
    if shot:
        page.locator("#strip").screenshot(path=str(shot / "keeper-strip-browser-fresh-plain.png"))
    page.close()


def theme_switch_commits_only_what_it_wore(wall):
    """A theme whose file fails to load is never worn, saved or sent: the
    wall keeps its theme, the picker goes back and the note says why. The
    last switch asked for wins over a slower load: Kourai to Professions
    (held) to DiceBear ends on DiceBear, and Kourai to Professions (held) and
    back ends on Kourai, each saving only the theme it ended on."""
    page = open_app(wall, 1920, 1000)
    page.route("**/fleet/themes/dicebear.json", lambda r: r.abort())
    before = len(page.evaluate("window.__calls"))
    wear(page, "dicebear")
    page.wait_for_timeout(SAVE_MS + 300)
    got = page.evaluate("[document.documentElement.dataset.theme, document.querySelector('#row-character_theme [aria-checked=true]').dataset.value, document.getElementById('theme-note').textContent, document.querySelector('#wall .card .face').getAttribute('src')]")
    calls = page.evaluate("window.__calls")[before:]
    wall.check(got[:3] == ["kourai", "kourai", "Not switched: the DiceBear theme could not be loaded."] and got[3].startswith("fleet/faces/kourai/") and calls == [],
               "a theme that fails to load is not worn, saved or sent, and says why", [got, calls])
    page.close()
    for path, want in ((["professions", "dicebear"], "dicebear"), (["professions", "kourai"], "kourai")):
        page = open_app(wall, 1920, 1000)
        held = []
        page.route("**/fleet/themes/professions.json", lambda r: held.append(r))
        before = len(page.evaluate("window.__calls"))
        for theme in path:
            wear(page, theme)
            page.wait_for_timeout(150)
        page.wait_for_function("document.documentElement.dataset.theme === '%s'" % want)
        for r in held:
            r.continue_()
        page.wait_for_timeout(SAVE_MS + 400)
        got = page.evaluate("[document.documentElement.dataset.theme, document.querySelector('#row-character_theme [aria-checked=true]').dataset.value, document.querySelector('#wall .card .face').getAttribute('src')]")
        calls = page.evaluate("window.__calls")[before:]
        wall.check(held and got[:2] == [want, want] and got[2].startswith(f"fleet/faces/{want}/") and calls == [["set_theme", {"theme": want}]],
                   f"kourai to {' to '.join(path)}, Professions held: ends on {want} and saves only it", [len(held), got, calls])
        page.close()


def theme_retry_waits_before_loading(wall):
    """Picked again after its file failed, a theme says "Loading…" only once
    that new pick has waited THEME_WAIT_MS: neither at once (a retry past the
    first pick's deadline) nor when the first pick's own wait ends (a retry
    soon after a quick failure). The failure ends the first pick's wait."""
    # Retried 1.5 s after a quick failure, the first pick's wait ends 1.5 s
    # into the retry's, inside the span sampled below.
    for gap, how in ((THEME_WAIT_MS + 300, "past the first pick's deadline"), (THEME_WAIT_MS // 2, "soon after a quick failure")):
        page = open_app(wall, 1920, 1000)
        tries = []

        def fail_first(tries):
            def route(r):  # one parameter: Playwright passes the request too to a handler that takes two
                tries.append(r)
                if len(tries) == 1:
                    r.abort()
            return route

        page.route("**/fleet/themes/dicebear.json*", fail_first(tries))  # a retry asks with ?retry=N
        wear(page, "dicebear")
        page.wait_for_function("document.getElementById('theme-note').textContent.startsWith('Not switched')")
        page.wait_for_timeout(gap)
        t0 = time.monotonic()
        wear(page, "dicebear")
        early = []
        while time.monotonic() - t0 < THEME_WAIT_MS / 1000 - 0.5:  # the note, sampled until just before the retry's own wait ends
            early.append(page.evaluate("document.getElementById('theme-note').textContent"))
            page.wait_for_timeout(100)
        page.wait_for_timeout(1000)
        late = page.evaluate("document.getElementById('theme-note').textContent")
        for r in tries[1:]:
            r.continue_()
        page.wait_for_function("document.documentElement.dataset.theme === 'dicebear'")
        after = page.evaluate("document.getElementById('theme-note').textContent")
        loading = [n for n in early if n.startswith("Loading")]
        wall.check(len(tries) == 2 and early and not loading and late == "Loading the DiceBear theme…" and after == "",
                   f"a theme picked again {how} says Loading… only after its own wait", [len(tries), len(early), loading[:1], late, after])
        page.close()


def water_clock_orchestrator(wall):
    """The orchestrator's row (#740): one row pinned under the lock for the
    whole day, each holder's stretch named, a handover mark where Athena gave
    the pane to Hephaestus, the current holder's face framed in the label;
    neither face has a worker river of its own; a river minutes old draws as
    a clean short river."""
    page = wall.open(1920, 1080, 16, query="&perf")
    page.keyboard.press("t")
    painted(page, "document.querySelectorAll('#water-clock .src').length > 3")
    # The first draw comes from the cards alone; the day log's holders follow.
    painted(page, "(window.__clockOrch?.holders?.length ?? 0) >= 2")
    day_drawn(page)
    o = page.evaluate("""() => { const s = document.querySelector('#water-clock .src[data-key="r:orchestrator"]');
      const i = s?.querySelector('img.face');
      return { label: s?.querySelector('.nm')?.textContent, sub: s?.querySelector('.sub')?.textContent ?? '', framed: s?.classList.contains('is-orch'),
        pinned: s?.parentElement?.id === 'wc-stage', face: i ? i.complete && i.naturalWidth > 0 && i.src.split('/').pop() : null,
        order: [...document.querySelectorAll('#wc-stage > .src')].map((e) => e.dataset.key ?? e.className),
        workers: [...document.querySelectorAll('#water-clock .src[data-key^="r:Hephaestus"], #water-clock .src[data-key^="r:Athena"]')].length,
        orch: window.__clockOrch }; }""")
    wall.check(o["label"] == "Hephaestus" and o["framed"] and o["pinned"] and o["sub"].startswith("orchestrator") and o["face"] and "hephaestus" in o["face"],
               "one orchestrator row, pinned, named for its holder with the role beside it, the holder's face framed", o)
    wall.check(o["order"][:2] == ["src is-gate", "r:orchestrator"], "it sits under the heavy lock, above every worker", o["order"][:3])
    wall.check(o["workers"] == 0, "neither orchestrator face has a worker river too", o["workers"])
    names = [h[0] for h in o["orch"]["holders"]]
    wall.check(names == ["Athena", "Hephaestus"] and [h[:2] for h in o["orch"]["handovers"]] == [["Athena", "Hephaestus"]],
               "the day's holders in order, and one handover between them", o["orch"])
    # The tooltip over each stretch names who held it.
    box = page.locator("#wc-plot").bounding_box()
    row = page.evaluate("(() => { const L = window.__clockLayout; const r = L.rows.find((x) => x.kind === 'river'); return [r.y, r.h]; })()")
    t_athena = (o["orch"]["holders"][0][1] + o["orch"]["holders"][0][2]) / 2
    x = page.evaluate(f"(() => {{ const v = window.__clockView; return ({t_athena} - v.t0) / (v.t1 - v.t0) * window.__clockLayout.plotW; }})()")
    page.mouse.move(box["x"] + x, box["y"] + row[0] + row[1] / 2)
    page.wait_for_timeout(SETTLE_MS)
    tip = page.locator("#wc-tip").inner_text()
    wall.check("The orchestrator" in tip and "Held by Athena" in tip, "hovering Athena's stretch says she held it", tip)
    page.close()

    # A river minutes old: one even width, not a wedge from its source to now.
    day = json.loads((ROOT / "scripts/fixtures/day-demo.json").read_text())
    end = day["end"]
    day["sessions"]["demo-3-af_sarah"] = {"states": [[end - 840, "working"]], "tools": [], "ships": []}
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(day)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16&perf")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    day_drawn(page)
    hw = page.evaluate("""() => { const key = [...document.querySelectorAll('#water-clock .src')].find((e) => e.dataset.key?.startsWith('r:') && e.querySelector('.nm')?.textContent === 'Metis')?.dataset.key;
      const w = window.__clockHW(key); return w ? w.filter((v) => v > 0.12) : null; }""")
    wall.check(hw and len(hw) >= 3 and max(hw) - min(hw) < 1e-6, "a river 14 minutes old draws one even width", hw)
    page.close()


def water_clock_orchestrator_handovers(wall):
    """The Orchestrator row's one rule (#740): at each moment the role is the
    live session's that most recently started or resumed. An ask by the newer
    holder inside a handover overlap shows on the row; a resumed pane holds
    again and the label says it holds it; an older session that never logged
    an end takes the role back once the newer one ends."""
    fleet = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    fleet["sessions"] = [x for x in fleet["sessions"] if x["session_id"] != "demo-1-am_michael"]
    base = json.loads((ROOT / "scripts/fixtures/day-demo.json").read_text())
    end = base["end"]
    base["sessions"] = {k: v for k, v in base["sessions"].items() if k not in ("demo-1-am_michael", "0a7e1a00-6b2d-4c3e-9f10-1d2e3f4a5b6c")}
    heph = {"face": "am_michael", "name": "Heph shift", "pane": True, "orch": True}
    athena = {"face": "bf_emma", "name": "Athena shift", "pane": True, "orch": True}
    H, A = "0d000000-0000-4000-8000-00000000000a", "0d000000-0000-4000-8000-00000000000b"
    cases = {
        # Heph works on past Athena's start; she asks at once.
        "overlap": {H: [[end - 9000, "working"], [end - 3000, "ended"]], A: [[end - 4800, "needs_you"], [end - 4080, "working"]]},
        # Heph's pane resumed (same id) after Athena's stretch.
        "resumed": {H: [[end - 9000, "working"], [end - 7000, "ended"], [end - 3000, "working"]], A: [[end - 6400, "working"], [end - 3600, "ended"]]},
        # An older Heph never logged an end; Athena came and went.
        "unended": {H: [[end - 9000, "working"]], A: [[end - 6000, "working"], [end - 4000, "ended"]]},
    }
    # Every restore on a 2D canvas must pop a save of its own: one too many
    # leaves a clip that freezes the overlay.
    balance = """(() => { const depth = new WeakMap(); window.__badRestores = 0; const P = CanvasRenderingContext2D.prototype;
      const save = P.save, restore = P.restore;
      P.save = function () { depth.set(this, (depth.get(this) ?? 0) + 1); this.__depth = depth.get(this); return save.call(this); };
      P.restore = function () { const d = depth.get(this) ?? 0; if (d <= 0) window.__badRestores += 1; else depth.set(this, d - 1); this.__depth = depth.get(this) ?? 0; return restore.call(this); }; })();"""
    got = {}
    bad = {}
    still = {}
    for name, states in cases.items():
        day = json.loads(json.dumps(base))
        day["sessions"][H] = {"states": states[H], "tools": [], "ships": [], "who": heph}
        day["sessions"][A] = {"states": states[A], "tools": [], "ships": [], "who": athena}
        page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
        watch(page)
        page.add_init_script(balance)
        page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fleet)))
        page.route("**/day-demo.json", (lambda body: lambda r: r.fulfill(status=200, content_type="application/json", body=body))(json.dumps(day)))
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=15&perf")
        painted(page, "document.querySelectorAll('#wall > .card').length === 15")
        page.keyboard.press("t")
        painted(page, "(window.__clockOrch?.holders?.length ?? 0) >= 2")
        got[name] = page.evaluate("window.__clockOrch")
        # Faces load, the overlay redraws with them, and a zoom redraws it again.
        page.wait_for_timeout(600)
        page.click('.ranges button[data-range="recent"]')
        page.wait_for_timeout(SETTLE_MS)
        # A save never restored would clip every later frame as surely: the overlay ends each draw at depth 0.
        bad[name] = page.evaluate("[window.__badRestores, document.getElementById('wc-ov').getContext('2d').__depth ?? 0]")
        page.click('.ranges button[data-range="day"]')
        page.wait_for_timeout(SETTLE_MS)
        still[name] = page.evaluate("document.getElementById('wc-still').hidden ? '' : document.getElementById('wc-still').textContent")
        page.close()
    wall.check(all(v == [0, 0] for v in bad.values()), "every canvas save and restore pair up, with two handovers drawn and a zoom", bad)
    # Gone still asks after the session the row stands for now: the holder, not the newest session.
    wall.check(all("Orchestrator" not in still[k] for k in ("resumed", "unended")),
               "a working holder that started earlier is never listed as gone still", still)
    o = got["overlap"]
    asks = [x for x in o["segs"] if x[2] == "waiting_you"]
    # The demo day moves up to page load, so times compare to the first holder's start.
    t0 = o["holders"][0][1]
    wall.check([h[0] for h in o["holders"]] == ["Hephaestus", "Athena"] and asks and asks[0][0] - t0 == 9000 - 4800 and o["holders"][1][1] == asks[0][0],
               "an ask by the newer holder inside a handover overlap shows on the row", o)
    r = got["resumed"]
    wall.check([h[0] for h in r["holders"]] == ["Hephaestus", "Athena", "Hephaestus"] and r["holders"][-1][1] - r["holders"][0][1] == 9000 - 3000 and r["title"] == "Hephaestus holds it",
               "a resumed pane holds again, and the label says it holds it", r)
    u = got["unended"]
    wall.check([h[0] for h in u["holders"]] == ["Hephaestus", "Athena", "Hephaestus"] and u["title"] == "Hephaestus holds it" and u["holders"][-1][2] == u["segs"][-1][1],
               "an older session with no end takes the role back once the newer one ends", u)


# What the headless row says: its name for a reader who cannot see it, and its tag's word and detail.
HEADLESS_SAID = """() => { const row = document.querySelector('#water-clock .src[data-key="h"]'), top = row.getBoundingClientRect().top;
  const tag = row.querySelector('.says') ?? [...document.querySelectorAll('#wc-band .edge')].find((e) => Math.abs(e.getBoundingClientRect().top - top) < 8);
  return [row.getAttribute('aria-label'), tag ? [tag.querySelector('.w').textContent, tag.querySelector('.d').textContent] : null]; }"""


def delegated_runs_named(wall):
    """#1185: a job of `fleet delegate` has a name, so its run on the Timeline does too: pointing at the folded row lists
    what ran then, each by name and engine; unfolded, pointing at a run says its name, its engine and how it ended. A name
    is text, whatever it holds."""
    day = json.loads((ROOT / "scripts/fixtures/day-demo.json").read_text())
    end = day["end"]
    name = "Papers <b>on</b> agent safety"
    for i, (title, engine, states) in enumerate([
        (name, "agy", [[end - 9000, "working"], [end - 5000, "done"], [end - 4900, "ended"]]),
        ("First look at #1190", "copilot", [[end - 8000, "working"], [end - 5500, "error"], [end - 5400, "ended"]]),
        ("Just over", "agy", [[end - 600, "new"], [end - 599, "working"], [end - 20, "done"]]),
        ("Just begun", "agy", [[end - 1, "new"]]),
        ("Out of time", "agy", [[end - 7500, "working"], [end - 3900, "ended"]]),
        ("Never worked", "copilot", [[end - 20000, "new"], [end - 19800, "ended"]]),
        ("Left open", "agy", [[end - 90000, "working"], [end - 89000, "done"]]),
        ("Left then gone", "agy", [[end - 90000, "working"], [end - 89000, "done"], [end - 3000, "ended"]]),
    ]):
        day["sessions"][f"0d000000-0000-4000-8000-00000000000{i}"] = {
            "states": states, "tools": [], "ships": [],
            "who": {"name": title, "engine": engine, "repo": "klepsydra", "branch": "main", "face": "af_bella", "pane": False, "orch": False}}
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(day)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16&perf")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    day_drawn(page)
    painted(page, "window.__clockRunLabels().length >= 8")
    labels = page.evaluate("window.__clockRunLabels()")
    wall.check("Just over \u00b7 done" in labels and "Just begun \u00b7 running" in labels and "ajsoftworks \u00b7 running" in labels, "a job whose turn is over is done before its process is marked gone", labels)
    wall.check("Out of time \u00b7 ended" in labels, "a job whose process went while it worked has ended, not more", labels)
    wall.check("Never worked \u00b7 ended" in labels, "nor is one done that never worked", labels)
    wall.check("Left open \u00b7 done" in labels and "Left then gone \u00b7 done" in labels, "a job done since before the window is done, its process alive or not", labels)
    rivers = page.evaluate("[...document.querySelectorAll('#water-clock .src .nm')].map((e) => e.textContent)")
    wall.check(rivers.count("Headless runs") == 1 and name not in rivers and "First look at #1190" not in rivers,
               "a named job adds no river of its own", rivers)

    def said(kind, ago, want):
        """What the card says on the row of `kind` that has `want` there, `ago` seconds back."""
        stage, plot = page.locator("#wc-stage").bounding_box(), page.locator("#wc-plot").bounding_box()
        x = plot["x"] + page.evaluate("window.__clockLayout.plotW") * (1 - ago / 86400)
        got = None
        for y in page.evaluate("(k) => window.__clockLayout.rows.filter((r) => r.kind === k).map((r) => r.y + r.h / 2)", kind):
            page.evaluate("(y) => { const s = document.getElementById('wc-scroll'); s.scrollTop = y - s.clientHeight / 2; }", y)
            laid(page)
            page.mouse.move(x, stage["y"] + y - page.evaluate("document.getElementById('wc-scroll').scrollTop"))
            laid(page)
            got = page.evaluate("(() => { const t = document.getElementById('wc-tip'); return t.hidden ? null : [t.innerText, t.querySelectorAll('b').length]; })()")
            if got and want in got[0]:
                break
        return got

    both = said("headless", 7000, "First look")
    wall.check(both and f"{name}, Antigravity: working" in both[0] and "First look at #1190, Copilot: working" in both[0] and both[1] == 0,
               "the folded row names each run at the pointer, with its engine", both)
    page.locator("#water-clock .src[data-key=h]").dispatch_event("click")
    page.wait_for_timeout(SETTLE_MS)
    listed = page.evaluate("[...document.querySelectorAll('#wc-detail .runs li')].map((e) => e.textContent)")
    wall.check(f"{name}, Antigravity: done" in listed and "First look at #1190, Copilot: error" in listed, "opened, the row lists the runs with how each ended", listed)
    wall.check(page.evaluate("document.scrollingElement.scrollHeight <= innerHeight"), "and the page still fits", None)
    page.keyboard.press("Escape")
    page.click("#wc-legend-toggle")
    page.locator("#water-clock button.more").click()
    page.wait_for_timeout(SETTLE_MS)
    first, second = said("lane", 7000, name), said("lane", 7000, "First look")
    wall.check(first and first[0].startswith(name) and "Antigravity, klepsydra; ran " in first[0] and "Result: done" in first[0] and first[1] == 0,
               "unfolded, a run says its name, its engine, its repo and its result", first)
    wall.check(second and "Copilot, klepsydra; ran " in second[0] and "Result: error" in second[0], "and one that failed says so", second)
    page.close()


def water_clock_fits(wall):
    """Today fits one screen (#699, #1016): at 1920x1080 the page never scrolls
    and the rows share the height left; a first visit gets one line that says
    where the shapes are explained, and Details (the totals, Gone still and the
    legend) is shut until asked for, then remembered; on a short window only
    the river band scrolls, under a pinned axis and lock row; the hatch before
    the record stays left of its edge."""
    page = wall.open(1920, 1080, 16, query="&perf")
    page.evaluate("localStorage.removeItem('klepsydra.clockLegend')")
    page.keyboard.press("t")
    day_drawn(page)
    geo = """() => { const L = window.__clockLayout, sc = document.getElementById('wc-scroll'), seen = (id) => document.getElementById(id).checkVisibility();
      return { page: document.scrollingElement.scrollHeight - innerHeight,
        legend: seen('wc-legend'), totals: seen('wc-totals'), line: seen('wc-newcomer'), toggle: document.getElementById('wc-legend-toggle').getAttribute('aria-expanded'),
        band: sc.scrollHeight - sc.clientHeight, VH: L.VH, H: L.H, pinH: L.pinH,
        minRiver: Math.min(...L.rows.filter((r) => r.kind === 'river').map((r) => r.h)),
        stageBottom: document.getElementById('wc-stage').getBoundingClientRect().bottom, inner: innerHeight }; }"""
    g = page.evaluate(geo)
    wall.check(g["page"] <= 0 and g["band"] <= 0 and g["minRiver"] >= 24, "1920x1080: no page scroll, and every river shows with no scroll of the band", g)
    wall.check(g["line"] and not g["legend"] and not g["totals"] and g["toggle"] == "false", "a first visit: one line about the shapes, Details shut", g)
    page.click("#wc-newcomer [data-show=details]")
    page.wait_for_timeout(SETTLE_MS)
    wide = page.evaluate(geo)
    held = page.evaluate("document.activeElement.id")
    wall.check(wide["legend"] and wide["totals"] and not wide["line"] and wide["toggle"] == "true" and wide["page"] <= 0 and wide["stageBottom"] < g["stageBottom"] and held == "wc-legend-toggle",
               "What the shapes mean opens Details for good, the focus on its button, and the page still fits", [wide, held])
    page.reload()
    page.keyboard.press("t")
    day_drawn(page)
    wall.check(page.evaluate(geo)["legend"], "Details stays open after a reload", None)
    # Its figures never clip: at any width they fit or wrap whole.
    for w in (700, 958, 1500, 1920):
        page.set_viewport_size({"width": w, "height": 1080})
        page.wait_for_timeout(SETTLE_MS)
        fit = page.evaluate("""() => [...['wc-losses', 'wc-shipped'].map((id) => { const e = document.getElementById(id), r = e.getBoundingClientRect();
            return e.scrollWidth <= e.clientWidth + 1 && r.right <= innerWidth && r.height > 0; }), document.scrollingElement.scrollHeight <= innerHeight, document.scrollingElement.scrollWidth <= innerWidth]""")
        wall.check(all(fit), f"{w} wide: every figure in Details shows, none clipped, no page scroll", fit)
    page.click("#wc-legend-toggle")
    page.reload()
    page.keyboard.press("t")
    day_drawn(page)
    shut = page.evaluate(geo)
    wall.check(not shut["legend"] and not shut["totals"] and not shut["line"] and shut["band"] <= 0, "and shut after a reload once it is folded, the first visit's line gone", shut)
    # Pinning a river opens its detail under the rows: the rows give it room.
    page.locator("#water-clock .src[data-key^='r:']").first.dispatch_event("click")  # not where but what: the rows are redrawn every few seconds
    page.wait_for_timeout(SETTLE_MS)
    pinned = page.evaluate(geo)
    wall.check(pinned["page"] <= 0, "a pinned river's detail still fits: no page scroll", pinned)
    page.keyboard.press("Escape")
    page.close()

    # Each headless run says how it ended: a turn reported done, an API error, or still running.
    day = json.loads((ROOT / "scripts/fixtures/day-demo.json").read_text())
    end = day["end"]
    runs = {
        "0c000000-0000-4000-8000-000000000001": [[end - 9000, "working"], [end - 8000, "done"], [end - 7900, "ended"]],
        "0c000000-0000-4000-8000-000000000002": [[end - 9000, "working"], [end - 8500, "error"], [end - 8400, "ended"]],
        "0c000000-0000-4000-8000-000000000003": [[end - 3000, "working"]],
    }
    for sid, states in runs.items():
        day["sessions"][sid] = {"states": states, "tools": [], "ships": []}
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(day)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16&perf")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    day_drawn(page)
    # The first draw comes from the cards alone; wait for the day log's runs.
    painted(page, "window.__clockRunLabels().length >= 4")
    labels = page.evaluate("window.__clockRunLabels()")
    wall.check(any(lb.endswith("\u00b7 done") for lb in labels) and any(lb.endswith("\u00b7 error") for lb in labels) and any(lb.endswith("\u00b7 running") for lb in labels),
               "a run's lane label says done, error or running", labels)
    # Headless API jobs (#784): each by name, how it ended and its spend; the right edge names the running spend.
    want = ["deslop-612 \u00b7 done \u00b7 $2.87", "review-640 \u00b7 done \u00b7 $4.12", "finish-640 \u00b7 running \u00b7 $1.23 so far"]
    wall.check(all(w in labels for w in want), "an API job's lane says its name, its end and its spend", labels)
    pick_density(page, "comfortable")
    mouths = page.evaluate("[...document.querySelectorAll('#water-clock .edge')].map((m) => m.innerText.replace(/\\s+/g, ' '))")
    wall.check(any(m.startswith("Running") and "$1.23 so far" in m for m in mouths), "the headless row's right edge says it runs, with the spend so far", mouths)
    said = page.evaluate(HEADLESS_SAID)
    wall.check("7 today" in said[0] and "$1.23 so far" in said[0] and "not read" not in said[0], "the headless row's name counts the day's runs, every Claude run with no pane, and what runs", said)
    page.close()
    # A day that cannot say which API jobs ran (an older app): unknown, never none.
    old = {k: v for k, v in day.items() if k != "headless"}
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(old)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16&perf")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    painted(page, "window.__clockRunLabels().length >= 4")
    pick_density(page, "compact")
    said = page.evaluate(HEADLESS_SAID)
    wall.check("API jobs not read" in said[0] and said[1] == ["API jobs", "not read"], "an unread job list says so in the row's name and on the row, compact too", said)
    page.close()

    # A short window: past the minimum only the band scrolls; axis and lock stay put.
    page = wall.open(1920, 720, 16, query="&perf")
    page.keyboard.press("t")
    painted(page, "document.querySelectorAll('#water-clock .src').length > 3")
    painted(page, "document.querySelector('#water-clock .src.is-gate').getBoundingClientRect().height > 24")  # the day has come, and its queue
    day_drawn(page)
    g = page.evaluate(geo)
    wall.check(g["page"] <= 0 and g["band"] > 0 and g["stageBottom"] <= g["inner"], "1920x720: the river band scrolls inside the window, the page does not", g)
    pins = """() => ({ gate: document.querySelector('#water-clock .src.is-gate').getBoundingClientRect().top,
      orch: document.querySelector('#water-clock .src[data-key="r:orchestrator"]').getBoundingClientRect().top,
      first: document.querySelector('#wc-band .src[data-key^="r:"]').getBoundingClientRect().top,
      scroll: document.getElementById('wc-scroll').scrollTop })"""
    a = page.evaluate(pins)
    box = page.locator("#wc-plot").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] - 40)
    page.mouse.wheel(0, 200)
    page.wait_for_function("document.getElementById('wc-scroll').scrollTop > 0", timeout=3000)
    page.wait_for_timeout(SETTLE_MS)
    b = page.evaluate(pins)
    wall.check(abs(b["gate"] - a["gate"]) < 1 and abs(b["orch"] - a["orch"]) < 1 and b["first"] < a["first"] and b["scroll"] > 0,
               "a wheel over the rows scrolls the band; the lock and the orchestrator stay pinned", [a, b])
    # Hit testing follows the band: hovering beside a scrolled label names its river.
    target = page.evaluate("""() => { const pin = document.getElementById('wc-scroll').getBoundingClientRect().top;
      const s = [...document.querySelectorAll('#water-clock .src[data-key^="r:"]')].find((e) => e.getBoundingClientRect().top >= pin + 4);
      const r = s.getBoundingClientRect(); return { y: r.top + r.height / 2, name: s.querySelector('.nm').textContent }; }""")
    page.mouse.move(box["x"] + box["width"] / 2, target["y"])
    page.wait_for_timeout(SETTLE_MS)
    tip = page.evaluate("document.querySelector('#wc-tip h4')?.textContent ?? null")
    wall.check(tip == target["name"], "after the band scrolls, the tooltip names the river under the cursor", [target, tip])
    page.close()

    # The hatch before the record: none of its lines cross right of the record's start.
    page = wall.open(1920, 1080, 16, query="&perf")
    page.keyboard.press("t")
    day_drawn(page)
    box = page.locator("#wc-plot").bounding_box()
    page.mouse.move(box["x"] + 40, box["y"] + 200)
    page.keyboard.down("Shift")
    for _ in range(6):
        page.mouse.wheel(0, -300)
    page.keyboard.up("Shift")
    page.wait_for_timeout(600)
    # Read in a frame of the page, after its own drawing: a new layout (the page's minute, new data) wipes the
    # canvas and draws it again in the next frame, and between the two it is blank (#659).
    leak = page.evaluate("""() => new Promise((done) => requestAnimationFrame(() => done((() => { const L = window.__clockLayout, xs = L.xs(), c = document.getElementById('wc-ov');
      const dpr = c.width / L.plotW, gap = L.rows.find((r, i) => r.kind === 'gap' && i > 1);
      if (!(xs > 40 && xs < L.plotW - 200)) return { xs, skipped: true };
      const ctx = c.getContext('2d'), y = Math.round((gap.y + 2) * dpr), h = Math.max(1, Math.round((gap.h - 4) * dpr));
      const x0 = Math.round((xs + 3) * dpr), w = Math.round(180 * dpr), d = ctx.getImageData(x0, y, w, h).data;
      let lit = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) lit++;
      const before = ctx.getImageData(Math.max(0, Math.round((xs - 120) * dpr)), y, Math.round(100 * dpr), h).data;
      let hatch = 0; for (let i = 3; i < before.length; i += 4) if (before[i] > 0) hatch++;
      return { xs, lit, hatch, w, h }; })())))""")
    # A wedge lights hundreds of pixels here (446 measured without the clip); the
    # tick lines and the Orchestrator row's marks above the gap light a few dozen.
    wall.check(not leak.get("skipped") and leak["hatch"] > 0 and leak["lit"] < leak["h"] * 12,
               "the hatch before the record ends at its edge (#699's wedge)", leak)
    page.close()


def rows_rest(page):
    """Wait until Today's rows have glided to their places: every one in the same place for three frames in a row.
    The glide takes 420 ms, but a wide window drawn without a GPU takes most of a second a frame (#659)."""
    rest = page.evaluate("""async () => {
      const at = () => JSON.stringify([...document.querySelectorAll('#water-clock .src')].map((e) => { const r = e.getBoundingClientRect(); return [e.dataset.key, r.top, r.height]; }));
      const until = performance.now() + 20000;
      for (let last = at(), same = 0; performance.now() < until;) {
        await new Promise((r) => requestAnimationFrame(r));
        const now = at();
        same = now === last ? same + 1 : 0;
        last = now;
        if (same === 3) return true;
      }
      return false;
    }""")
    assert rest, "Today's rows never came to rest"


def day_drawn(page):
    """Wait until Today shows the day: its first draw comes from the cards alone, then the day's file moves the rows."""
    painted(page, """document.querySelectorAll('#water-clock .src').length > 3 && performance.getEntriesByType('resource')
      .some((e) => /\\/day(-demo)?\\.json/.test(e.name) && e.responseEnd > 0)""")
    page.wait_for_timeout(SETTLE_MS)
    rows_rest(page)


def replay_time():
    """HH:MM three hours ago, for ?at=. A fixed hour fails for 27 minutes a day: it names the last time the clock said it,
    and at nearly 24 hours back no demo session has started, so Streams has no row (#1096)."""
    return time.strftime("%H:%M", time.localtime(time.time() - 3 * 3600))


def open_today(wall, width, height, day=None, scheme="dark"):
    """Today at `width`, on `day` (else the demo day), once the day log has drawn. A light scheme wears Paper."""
    page = wall.browser.new_page(viewport={"width": width, "height": height})
    watch(page)
    if day:
        page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(day)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16&perf")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    if scheme == "light":
        wear_scheme(page, scheme)
    page.keyboard.press("t")
    # The first draw comes from the cards alone; the day log's holders follow.
    painted(page, "(window.__clockOrch?.holders?.length ?? 0) >= 2")
    day_drawn(page)
    return page


def pick_density(page, value):
    """Choose a density in the bar, as a person would, and let the rows glide there."""
    page.click(f"#size-switch [data-value={value}]")
    page.wait_for_timeout(700)
    rows_rest(page)


def water_clock_line_under_mouse(wall):
    """#973: the time line stands under the mouse, and names its hour, wherever the names column ends."""
    for width, height in ((1920, 1080), (1280, 900), (954, 1000), (390, 844)):
        page = open_today(wall, width, height)
        page.locator("#wc-plot").scroll_into_view_if_needed()
        box = page.locator("#wc-plot").bounding_box()
        got = []
        for share in (0.02, 0.3, 0.6, 0.97):
            x = round(box["x"] + box["width"] * share)
            page.mouse.move(x, box["y"] + 60)
            line = page.evaluate("""(x) => { const c = document.getElementById('wc-cross'), r = c.getBoundingClientRect();
              const v = window.__clockView, L = window.__clockLayout, p = document.getElementById('wc-plot').getBoundingClientRect();
              const t = v.t0 + (x - p.left) / L.plotW * (v.t1 - v.t0);
              return { shown: c.checkVisibility(), off: r.left - x, says: c.textContent, t }; }""", x)
            got.append(line)
        ok = all(g["shown"] and abs(g["off"]) <= 1 for g in got)
        wall.check(ok, f"at {width} the time line is under the mouse", [[g["off"], g["says"]] for g in got])
        # The hours it names are as far apart as the mouse moved.
        mins = [int(g["says"][:2]) * 60 + int(g["says"][3:]) for g in got]
        far = [((b - a) % 1440) - (h["t"] - g["t"]) / 60 for a, b, g, h in zip(mins, mins[1:], got, got[1:])]
        wall.check(all(abs(f) <= 1 for f in far), f"at {width} the line's hours follow the mouse", far)
        page.close()


def water_clock_labels(wall):
    """#974: the lock counts the slots in use in its words, and at the edge says only that it cannot know; an ask's label is its whole wait."""
    lock = """() => { const m = document.querySelector('#water-clock .src.is-gate .says') ?? [...document.querySelectorAll('#wc-stage > .edge')].find((e) => e.offsetTop < window.__clockLayout.rows[2].y);
      return m ? [m.querySelector('.w').textContent.trim(), m.querySelector('.d').textContent] : null; }"""
    fixtures = ROOT / "src-tauri/fleet/tests/fixtures/history"
    base = json.loads((ROOT / "scripts/fixtures/day-demo.json").read_text())
    # The lock at 12:34 on 12-22 and the ask of 12-21, as recorded, moved to the demo day's end.
    views = json.loads((fixtures / "lock-1234.view.json").read_text())
    log = [json.loads(line) for line in (fixtures / "ask-2026-12-21.jsonl").read_text().splitlines()]
    by, asker = base["end"] - 1_797_960_840, "demo-13-af_nicole"
    states = [[r["t"] + by, r["s"]] for r in log if r["k"] == "state"]
    asks = [[asker, r["wait"] + by, r["hold"] + by, r["t"] + by, [r["slot"]]] for r in log if r.get("e") == "ran"]
    for name, want in (("took", None), ("ends_only", ["Unknown", "2 queued or running"])):
        v = views[name]
        day = {**base, "lock": {
            "runs": [[s, w + by, h + by, t + by, k] for s, w, h, t, k in v["runs"]] + asks,
            "queued": [[s, t + by] for s, t in v["queued"]],
            "held": [[s, w + by, h + by, k] for s, w, h, k in v["held"]], "size": v["size"], "live": v["live"]}}
        day["sessions"] = {**base["sessions"], asker: {"states": states, "tools": [], "ships": []}}
        page = open_today(wall, 1920, 1080, day)
        got = page.evaluate(lock)
        said = page.evaluate("document.querySelector('#water-clock .src.is-gate').getAttribute('aria-label')")
        full = {"took": "Heavy test lock: 2 of 2 in use, 1 queued", "ends_only": "Heavy test lock: Unknown, 2 queued or running"}[name]
        wall.check(got == want and said == full, f"the lock at 12:34 on 12-22, {name}: only a gap in the record speaks at the edge, and its name says what the log knows", [got, said])
        if name == "took":
            # Compact has no room for the label on the row: the stream's card has it.
            pick_density(page, "compact")
            on_face(page, "#water-clock .src[data-key='r:Hesychia']", 20, 10)
            page.wait_for_timeout(150)
            card = page.locator("#wc-tip").inner_text()
            wall.check(re.search(r"Asked you\s+(\d\d:\d\d, .*\s+)*\d\d:\d\d, 2 h 9 m", card), "in Compact the 12-21 ask's whole wait is in its stream's card", card)
            pick_density(page, "comfortable")
            # Its row is under the fold there, and only rows in view are drawn: scroll to it, then read its labels once a frame has drawn them.
            rows_rest(page)
            page.evaluate("(() => { const s = document.getElementById('wc-scroll'); s.scrollTop = s.scrollHeight; })()")
            tags = painted(page, "(() => { const t = window.__clockAskTags.get('r:Hesychia'); return t?.length ? t : null; })()").json_value()
            wall.check("asked you, 2 h 9 m" in tags and "asked you, 9 m" not in tags, "the 12-21 ask's label is its whole wait", tags)
            box = page.locator("#wc-plot").bounding_box()
            now = page.evaluate("(() => { const v = window.__clockView; return (%d - v.t0) / (v.t1 - v.t0) * window.__clockLayout.plotW; })()" % page.evaluate("Math.floor(window.__clockView.t1 - 1)"))
            page.mouse.move(box["x"] + min(now, box["width"] - 2), box["y"] + 60)
            tip = page.locator("#wc-tip").inner_text()
            wall.check("Free" not in tip, "the lock's tooltip never calls it free", tip)
        page.close()


def calm_day(live, ended, **now):
    """The demo fleet and day with `live` sessions working for hours and `ended` ones finished; `now` puts a live
    session (by its place) in another state: {2: ("needs_you", 540)}."""
    fleet = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    day = json.loads((ROOT / "scripts/fixtures/day-demo.json").read_text())
    end, at = day["end"], fleet["at"]
    # The orchestrator first, as on a real day.
    all_ = sorted(fleet["sessions"], key=lambda x: x["session_id"] != "demo-1-am_michael")[: live + ended]
    runs = {k: v for k, v in day["sessions"].items() if not re.match(r"demo-\d", k)}
    for n, x in enumerate(all_):
        gone = n >= live
        state, ago = now.get(f"s{n}", ("working", 720))
        states = [[end - 8 * 3600, "working"], [end - 5 * 3600, "ended"]] if gone else [[end - 9 * 3600, "working"], [end - ago, state]]
        x["name"] = x["name"] or "Unnamed work"
        x["tmux"] = x["tmux"] or {"socket": "/tmp/tmux-1001/klepsydra", "pane": f"%{90 + n}"}  # in a pane, so a stream of its own
        x.update(status="ended" if gone else state, status_at=at - (5 * 3600 if gone else ago), reason=None, error=None, quiet_since=None)
        runs[x["session_id"]] = {"states": states, "tools": [], "ships": []}
    fleet["sessions"] = all_
    day["sessions"] = runs
    day["lock"].update(runs=[], held=[], queued=[[all_[int(k[1:])]["session_id"], end - v[1]] for k, v in now.items() if v[0] == "lock_wait"])
    return fleet, day


def open_calm(wall, width, height, data, query="", motion="no-preference", init=None, seen=True):
    """Today in the app's bar, on `data`; `seen`, its first visit is past."""
    fleet, day = data
    page = wall.browser.new_page(viewport={"width": width, "height": height}, reduced_motion=motion)
    watch(page)
    if init:
        page.add_init_script(init)
    if seen:
        page.add_init_script("if (localStorage.getItem('klepsydra.clockLegend') === null) localStorage.setItem('klepsydra.clockLegend', 'shut')")
    page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fleet)))
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(day)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo&perf{query}")
    painted(page, f"document.querySelectorAll('#wall > .card').length === {len(fleet['sessions'])}")
    page.evaluate("""() => { for (const id of ['new-session', 'new-kind', 'split']) document.getElementById(id).hidden = false;
      Object.assign(document.querySelector('#new-session .mono'), { hidden: false, textContent: 'RIT' }); }""")
    page.keyboard.press("t")
    painted(page, f"document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]').length === {len(fleet['sessions'])}")
    day_drawn(page)
    return page


CALM = """() => {
  const L = window.__clockLayout, plot = document.getElementById('wc-plot').getBoundingClientRect(), sc = document.getElementById('wc-scroll');
  const axis = L.rows.find((r) => r.kind === 'axis').h, stage = document.getElementById('wc-stage').getBoundingClientRect().top;
  const labels = [...document.querySelectorAll('#water-clock .src:not(.is-lane)')].map((e) => {
    const r = L.rows.find((x) => x.key === (e.dataset.key ?? 'g')), box = e.getBoundingClientRect(), nm = e.querySelector('.nm'), t = e.querySelector('.txt').getBoundingClientRect();
    return { name: nm.textContent, whole: nm.scrollWidth <= nm.clientWidth + 1, task: e.querySelector('.sub:not([hidden])')?.textContent ?? '',
      dry: L.labelW > 56 ? t.right <= plot.left + 1 : t.bottom <= box.top + r.strip + 1 && t.top >= box.top, face: e.querySelector('.face, .glyph').getBoundingClientRect().toJSON(), h: r.h, kind: r.kind };
  });
  labels.sort((a, b) => a.face.top - b.face.top);
  return { share: +(plot.width * (Math.min(plot.bottom, innerHeight) - plot.top - axis) / innerWidth / innerHeight * 100).toFixed(1),
    density: L.density, page: document.scrollingElement.scrollHeight - innerHeight, side: document.scrollingElement.scrollWidth - innerWidth, band: sc.scrollHeight - sc.clientHeight,
    bar: Math.round(document.querySelector('.bar').getBoundingClientRect().height), left: L.labelW,
    wet: labels.filter((l) => !l.dry).map((l) => l.name), cut: labels.filter((l) => !l.whole).map((l) => l.name),
    touching: labels.slice(1).filter((l, i) => l.face.top < labels[i].face.bottom).map((l) => l.name),
    tasks: labels.filter((l) => l.kind === 'river' && l.task).length,
    says: [...document.querySelectorAll('#water-clock .says')].filter((e) => e.checkVisibility()).map((e) => e.innerText.replace(/\\s+/g, ' ').trim()),
    edges: [...document.querySelectorAll('#water-clock .edge')].map((e) => e.innerText.replace(/\\s+/g, ' ').trim()) }; }"""

# Compact's rows (#1187): each one's height and middle, its name, the words on its line and where they stand, in the plot's px.
LINES = """() => {
  const L = window.__clockLayout, v = window.__clockView, r = (e) => e.getBoundingClientRect(), plot = r(document.getElementById('wc-plot')), stage = r(document.getElementById('wc-stage'));
  const seen = (e) => e?.checkVisibility() ? e : null, words = (e) => seen(e)?.innerText.replace(/\\s+/g, ' ').trim() ?? '';
  const rows = [...document.querySelectorAll('#water-clock .src:not(.is-lane)')].map((s) => {
    const row = L.rows.find((x) => x.key === (s.dataset.key ?? 'g')), box = r(s), nm = r(s.querySelector('.nm')), line = seen(s.querySelector('.line')), at = line && r(line);
    return { key: row.key, name: s.querySelector('.nm').textContent, h: Math.round(box.height), strip: row.strip, off: (nm.top + nm.bottom - box.top - box.bottom) / 2, left: Math.round(nm.left),
      task: words(line?.querySelector('.sub')), says: words(line?.querySelector('.says')), x: at && [at.left - plot.left, at.right - plot.left], inside: !at || (at.top >= box.top - .5 && at.bottom <= box.bottom + .5 && at.right <= plot.right),
      label: s.getAttribute('aria-label') };
  });
  const streams = rows.filter((x) => x.key.startsWith('r:'));
  return { density: L.density, rows, streams, sum: streams.reduce((a, x) => a + x.h, 0), end: L.VH, foot: Math.round(stage.bottom), inner: innerHeight,
    page: document.scrollingElement.scrollHeight - innerHeight, side: document.scrollingElement.scrollWidth - innerWidth, band: document.getElementById('wc-scroll').scrollHeight - document.getElementById('wc-scroll').clientHeight,
    hour: 3600 / (v.t1 - v.t0) * L.plotW, now: L.xs() + 86400 / (v.t1 - v.t0) * L.plotW }; }"""


# How much of the middle line of a row is drawn on, of the share under its words and of as much right after them, for each
# [key, from, to] in the plot's px. Read from the canvases alone, right after they are drawn.
STRUCK = """(rows) => { const L = window.__clockLayout, dpr = document.getElementById('wc-gl').width / L.plotW, share = (d) => { let n = 0; for (let i = 3; i < d.length; i += 4) n += d[i] > 24; return n / (d.length / 4); };
  return new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => {
    const c = document.createElement('canvas'); c.width = L.plotW; c.height = L.VH;
    const x = c.getContext('2d', { willReadFrequently: true });
    document.querySelector('#size-switch').getBoundingClientRect();
    dispatchEvent(new Event('resize'));  // drawn anew in the next frame's own callback, before ours
    requestAnimationFrame(() => {
      for (const id of ['wc-gl', 'wc-ov']) x.drawImage(document.getElementById(id), 0, 0, c.width, c.height);
      done(rows.map(([key, a, b]) => { const r = L.rows.find((q) => q.key === key), y = Math.round(r.y + r.h / 2) - 1;
        const at = (from, w) => share(x.getImageData(Math.round(from), y, Math.round(w), 1).data) || share(x.getImageData(Math.round(from), y + 1, Math.round(w), 1).data);
        return [at(a, b - a), at(b + 12, 60)].map((v) => +v.toFixed(2)); }));
    });
  }))); }"""


def on_face(page, face, x, y):
    """The pointer put on a stream's face at once. page.hover waits for the face to hold still over some frames, and new data
    puts another in its place every few seconds: where a frame takes a third of one, that can go on past its limit."""
    r = page.evaluate("(q) => { const r = document.querySelector(q).getBoundingClientRect(); return [r.left, r.top]; }", face)
    page.mouse.move(r[0] + x, r[1] + y, steps=2)


# The date stands still, so no label gains a minute in the middle of a case, however slow the machine. Timers, frames
# and the page's own clock (performance.now) go on.
STILL = """(() => { const Real = Date, at = 1798474630000;
  globalThis.Date = class extends Real { constructor(...a) { if (a.length) super(...a); else super(at); } static now() { return at; } }; })()"""


def line_day():
    """Eight streams: the orchestrator, one live for the whole day, two for nine hours, and four finished ones, each
    ended its own way. The second one asked twice and made two long tool calls."""
    fleet, day = calm_day(4, 4)
    end, ids = day["end"], [x["session_id"] for x in fleet["sessions"]]
    runs = day["sessions"]
    runs[ids[1]]["states"] = [[end - 90000, "working"]]
    runs[ids[2]].update(states=[[end - 9 * 3600, "working"], [end - 6 * 3600, "needs_you"], [end - 6 * 3600 + 480, "working"], [end - 3 * 3600, "needs_you"], [end - 3 * 3600 + 660, "working"], [end - 720, "working"]],
                        tools=[[end - 5 * 3600, end - 5 * 3600 + 1500, "Bash"], [end - 3600, end - 2700, "make"]])
    runs[ids[5]]["states"][-1:] = [[end - 5 * 3600 - 60, "error"], [end - 5 * 3600, "ended"]]
    runs[ids[6]]["states"][-1:] = [[end - 5 * 3600 - 60, "done"], [end - 5 * 3600, "ended"]]
    day["branch_ships"] = []
    for n, kinds in ((4, ((5.5, "pr_open"), (5.1, "pr_merge"))), (7, ((5.5, "pr_open"), (5.2, "ci_red")))):
        x = fleet["sessions"][n]
        x["where"] = {**(x["where"] or fleet["sessions"][0]["where"]), "branch": f"feat/line-{n}"}
        day["branch_ships"] += [[int(end - h * 3600), kind, x["where"]["repo"], x["where"]["branch"], 600 + n] for h, kind in kinds]
    day["branch_ships"].sort()
    return fleet, day


def compact_lines(wall):
    """#1187: Compact is one line a stream, never stretched: the same eight streams take less than half of
    Comfortable's height, the free room stays at the foot, and a row's name, task and how it ended stand on one line,
    clear of its water; over it only where the row has no room for them."""
    data = line_day()
    for width, height in ((1920, 1080), (958, 1015)):
        page = open_calm(wall, width, height, data, init=STILL)
        pick_density(page, "comfortable")
        wide = page.evaluate(LINES)
        pick_density(page, "compact")
        g = page.evaluate(LINES)
        at = f"{width}x{height}"
        wall.check(len(g["streams"]) == 8 and g["sum"] < wide["sum"] / 2, f"{at}: the same eight streams take less than half of Comfortable's height", [g["sum"], wide["sum"]])
        wall.check([x["h"] for x in g["streams"]] == [56, 40, 40, 40, 24, 24, 24, 24], f"{at}: 56 px for the orchestrator, 40 for a live stream, 24 for a finished one", [x["h"] for x in g["streams"]])
        wall.check(g["page"] <= 0 and g["side"] <= 0 and g["band"] <= 0 and wide["foot"] <= g["foot"] <= g["inner"] and g["end"] < wide["end"] / 2,
                   f"{at}: the free room stays at the foot of the same ground, and nothing scrolls", {k: [g[k], wide[k]] for k in ("page", "band", "end", "foot")})
        wall.check(all(abs(x["off"]) <= 1 for x in g["rows"]) and len({x["left"] for x in g["rows"]}) == 1, f"{at}: every name stands on its row's middle, in one column", [[x["name"], x["off"], x["left"]] for x in g["rows"]])
        merged, done = g["streams"][4], g["streams"][6]  # the live ones first, the latest to change on top
        wall.check(all(x["inside"] and x["task"] and x["says"] for x in g["streams"]), f"{at}: each says its task and how it is or ended, inside its own row", [[x["name"], x["task"], x["says"], x["inside"]] for x in g["streams"]])
        says = [re.sub(r" \d.*", "", x["says"]) for x in g["streams"]]
        wall.check(says[1:] == ["Working"] * 3 + ["PR merged", "API error", "Done", "CI red"], f"{at}: a live stream says its state, a finished one how it ended", [x["says"] for x in g["streams"]])
        wall.check(merged["says"] == "PR merged 5 h 6 m ago" and done["says"] == "Done 5 h ago", f"{at}: and when: the pull request's own time, else its end", [merged["says"], done["says"]])
        wall.check([x["strip"] for x in g["streams"]] == [16, 0, 0, 16, 0, 0, 0, 0], f"{at}: only a row with no empty part has its words over its water", [x["strip"] for x in g["streams"]])
        wet = [x["name"] for x, (a, b) in zip([*g["streams"][1:3], *g["streams"][4:]], [(9, 0)] * 2 + [(8, 5)] * 4) if x["x"][1] > g["now"] - a * g["hour"] - 6 and x["x"][0] < g["now"] - b * g["hour"] + 6]
        wall.check(not wet, f"{at}: no word stands on its stream's water", [wet, [x["x"] for x in g["streams"]]])
        unsaid = [x["name"] for x in g["streams"] if not all(w.lower() in x["label"].lower() for w in (x["name"], x["task"], x["says"]))]
        wall.check(not unsaid, f"{at}: the name a screen reader hears holds every word the row shows (WCAG 2.5.3)", [x["label"] for x in g["streams"]])
        if width > 1000:
            page.evaluate("""() => { window.__wrote = []; const p = CanvasRenderingContext2D.prototype, f = p.fillText; p.fillText = function (t, ...a) { window.__wrote.push(t); return f.call(this, t, ...a); }; }""")
            # Two hours: every live stream fills the view, so its words go over its water; Day brings them back.
            page.click("#day-ctl [data-range=recent]")
            page.wait_for_timeout(SETTLE_MS)
            near = page.evaluate(LINES)
            wall.check([x["strip"] for x in near["streams"]] == [16] * 4 + [0] * 4 and [x["h"] for x in near["streams"]] == [x["h"] for x in g["streams"]] and all(x["task"] and x["says"] and x["inside"] for x in near["streams"]),
                       "the last two hours: the words of a stream that fills them stand over its water, no row changes height", [[x["name"], x["strip"], x["says"]] for x in near["streams"]])
            struck = page.evaluate(STRUCK, [[x["key"], *x["x"]] for x in near["streams"][4:]])
            wall.check(all(under < .1 < beside for under, beside in struck), "and no line runs through the words of a finished one, though its dry bed goes on beside them", struck)
            page.click("#day-ctl [data-range=day]")
            page.wait_for_timeout(SETTLE_MS)
            again = page.evaluate(LINES)
            wall.check([[x["strip"], x["x"]] for x in again["streams"]] == [[x["strip"], x["x"]] for x in g["streams"]], "and Day has them where they were", [x["x"] for x in again["streams"]])
            struck = page.evaluate(STRUCK, [[x["key"], *x["x"]] for x in again["streams"][4:]])
            wall.check(all(under < .1 < beside for under, beside in struck), "nor the dots of the hours before it began", struck)
            wrote = page.evaluate("[...new Set(window.__wrote)]")
            pick_density(page, "comfortable")
            page.click("#day-ctl [data-range=recent]")
            page.wait_for_timeout(SETTLE_MS)
            page.click("#day-ctl [data-range=day]")
            page.wait_for_timeout(SETTLE_MS)
            wide = page.evaluate("[...new Set(window.__wrote)]")
            on_water = lambda ws: sorted(w for w in ws if w == "make" or w.startswith("asked you"))  # noqa: E731
            wall.check(on_water(wrote) == [] and on_water(wide) == ["asked you, 11 m", "asked you, 8 m", "make"], "a row with no strip writes no ask and no tool's name on its water; Comfortable does", [on_water(wrote), on_water(wide)])
        page.close()


def compact_card(wall):
    """#1187: what Compact no longer writes on a row is in its card, on the keyboard as under the pointer: each ask, a long
    tool call, a handover, how it ended; and the card stands whole, in the free room under the last row too."""
    card = "(() => { const t = document.getElementById('wc-tip'), r = t.getBoundingClientRect(), s = document.getElementById('wc-stage').getBoundingClientRect(); return t.hidden ? null : { text: t.innerText.replace(/\\s+/g, ' '), whole: r.top >= s.top - 1 && r.bottom <= s.bottom + 1, under: r.top >= (document.activeElement.closest('#wc-band .src, #water-clock .src')?.getBoundingClientRect().bottom ?? 0) - 1 }; })()"
    page = open_calm(wall, 1280, 900, line_day(), init=STILL)
    pick_density(page, "compact")
    keys = page.evaluate("[...document.querySelectorAll('#water-clock .src[data-key]')].map((e) => e.dataset.focus)")
    page.focus("#settings-open")
    seen = {}
    for _ in range(40):
        page.keyboard.press("Tab")
        at = page.evaluate("document.activeElement.dataset.focus ?? ''")
        if at.startswith("src:"):
            seen[at] = page.evaluate(card)
        elif seen:
            break
    asked, merged, error = (seen.get(keys[n]) for n in (1, 4, 5))
    wall.check(asked and re.search(r"Asked you \d\d:\d\d, 11 m \d\d:\d\d, 8 m Long tool calls \d\d:\d\d, make, 15 m \d\d:\d\d, Bash, 25 m", asked["text"]), "on the keyboard a stream's card lists each ask and long tool call, the latest first", asked)
    wall.check(merged and "PR merged 5 h 6 m ago" in merged["text"] and "Ended 5 h ago" in merged["text"] and error and "API error 5 h ago" in error["text"], "and how a finished one ended, and when", [merged, error])
    wall.check(len(seen) == 10 and all(c and c["whole"] for c in seen.values()), "every row's card opens there, whole, over the free room if need be", {k: c and c["whole"] for k, c in seen.items()})
    wall.check(all(c and c["under"] for c in seen.values()), "and each under its own row, the last one's too, in the free room", {k: c and c["under"] for k, c in seen.items()})
    page.evaluate("document.activeElement.blur()")
    on_face(page, f"#water-clock .src[data-focus='{keys[1]}']", 20, 20)
    page.wait_for_timeout(150)
    under = page.evaluate(card)
    wall.check(under and under["text"] == asked["text"], "the pointer on its face opens the same card", under)
    page.close()

    page = open_today(wall, 1920, 1080)
    pick_density(page, "compact")
    on_face(page, "#water-clock .src[data-key='r:orchestrator']", 20, 20)
    page.wait_for_timeout(150)
    got = page.evaluate(card)
    wall.check(got and re.search(r"Handed over \d\d:\d\d, Athena to Hephaestus", got["text"]), "the orchestrator's card says who handed over, and when", got)
    page.close()


def compact_ends(wall):
    """#1187: a row says no more than the day log does, and never less for want of room: how the session it names ended,
    not one before it; Done only for one that worked; and with no empty part, its words over its water, as "API jobs
    not read" on a busy day. A pinned stream's panel says what its shut card would."""
    fleet, day = line_day()
    end, ids = day["end"], [x["session_id"] for x in fleet["sessions"]]
    who = {"engine": "claude", "repo": "klepsydra", "branch": "feat/before", "pane": True, "orch": False}
    # The character of the third finished stream merged a pull request in a session before this one; the last one never got a prompt; the
    # second worked all day and ended on an error.
    day["sessions"]["before"] = {"states": [[end - 20 * 3600, "working"], [end - 14 * 3600, "done"], [end - 14 * 3600 + 60, "ended"]], "tools": [], "ships": [], "who": {**who, "name": "Old work", "face": fleet["sessions"][6]["face"]}}
    day["branch_ships"] = sorted([*day["branch_ships"], [end - 15 * 3600, "pr_merge", "klepsydra", "feat/before", 901]])
    day["branch_ships"] = [x for x in day["branch_ships"] if x[3] != "feat/line-7"]
    # And that second one merged under its row's words: its mark has the 8 px of water they leave.
    fleet["sessions"][5]["where"] = {**fleet["sessions"][0]["where"], "branch": "feat/line-5"}
    day["branch_ships"] = sorted([*day["branch_ships"], [end - 23 * 3600, "pr_merge", fleet["sessions"][0]["where"]["repo"], "feat/line-5", 905]])
    day["sessions"][ids[7]].update(states=[[end - 6 * 3600, "new"], [end - 5 * 3600, "ended"]], tools=[], ships=[])
    day["sessions"][ids[5]].update(states=[[end - 90000, "working"], [end - 700, "error"], [end - 600, "ended"]], tools=[], ships=[])
    # Headless runs all day long, and no word of the API jobs.
    day.pop("headless")
    for n in range(12):
        at = end - (23 - 2 * n) * 3600
        day["sessions"][f"run-{n}"] = {"states": [[at, "working"], [at + 4000, "done"], [at + 4060, "ended"]], "tools": [], "ships": [], "who": {**who, "engine": "agy", "branch": "main", "pane": False}}
    names = [x["name"] for x in fleet["sessions"]]
    for width in (1920, 958):
        page = open_calm(wall, width, 1015, (fleet, day), init=STILL)
        pick_density(page, "compact")
        g = page.evaluate(LINES)
        by = {x["task"]: x for x in g["rows"]}
        said = [by.get(names[n], {}).get("says") for n in (5, 6, 7)]
        wall.check(said == ["API error 10 m ago", "Done 5 h ago", "Ended 5 h ago"],
                   f"{width}: an error at the end of a full day, an earlier session's pull request left to it, and no Done for one that never worked", [said, [[x["name"], x["task"], x["says"]] for x in g["rows"]]])
        wall.check([x["h"] for x in g["streams"]] == [56] + [40] * 3 + [24] * 4 and all(x["inside"] for x in g["rows"]), f"{width}: and no row is any higher for it", [x["h"] for x in g["streams"]])
        wall.check(g["rows"][-1]["says"] == "API jobs not read" and "API jobs not read" in g["rows"][-1]["label"], f"{width}: a day full of runs still says that the API jobs were not read", g["rows"][-1])
        mark = page.evaluate("""(key) => { const L = window.__clockLayout, r = L.rows.find((x) => x.key === key), o = document.getElementById('wc-ov'), k = o.width / L.plotW, x = L.xs() + (L.plotW - L.xs()) / 24;
          const c = document.createElement('canvas'); c.width = o.width; c.height = o.height; const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(o, 0, 0);
          const gold = (y, h) => { const d = g.getImageData(Math.round((x - 7) * k), Math.round(y * k), Math.round(14 * k), Math.round(h * k)).data; let n = 0; for (let i = 0; i < d.length; i += 4) n += d[i + 3] > 120 && d[i] - d[i + 2] > 60; return n; };
          return { strip: r.strip, own: gold(r.y, r.h), next: gold(r.y + r.h, 8) }; }""", by[names[5]]["key"])
        wall.check(mark["strip"] == 16 and mark["own"] > 8 and mark["next"] == 0, f"{width}: the mark of its merged pull request stays in its own row", mark)
        page.close()

    page = open_calm(wall, 1280, 900, line_day(), init=STILL)
    pick_density(page, "compact")
    page.focus("#settings-open")
    key = page.evaluate("document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]')[1].dataset.focus")
    for _ in range(40):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement.dataset.focus ?? ''") == key:
            break
    page.keyboard.press("Enter")
    page.wait_for_timeout(SETTLE_MS)
    detail = page.evaluate("document.getElementById('wc-detail').innerText.replace(/\\s+/g, ' ')")
    wall.check(page.evaluate("document.getElementById('wc-tip').hidden") and re.search(r"Asked you \d\d:\d\d, 11 m \d\d:\d\d, 8 m Long tool calls \d\d:\d\d, make", detail), "pinned from the keyboard, its card shuts and the panel says each ask and tool call", detail)
    page.close()

    # The size switched with a stream pinned: its panel goes with it, at once.
    page = open_calm(wall, 1280, 900, line_day(), init=STILL)
    pick_density(page, "comfortable")
    spaced = page.evaluate("[...new Set([...document.querySelectorAll('#water-clock .edge')].map((e) => getComputedStyle(e).fontVariantNumeric))]")
    wall.check(spaced == ["normal"], "Comfortable's state and time keep the digits they had", spaced)
    page.click(f"#water-clock .src[data-focus='{key}']")
    page.wait_for_timeout(SETTLE_MS)
    said = page.evaluate("""() => ['', 'compact', 'comfortable'].map((d) => { if (d) document.querySelector(`#size-switch [data-value=${d}]`).click(); return [d, /Asked you/.test(document.getElementById('wc-detail').innerText), document.getElementById('water-clock').dataset.density]; })""")
    wall.check(said == [["", False, "comfortable"], ["compact", True, "compact"], ["comfortable", False, "comfortable"]], "a pinned stream's panel lists the asks from the very switch to Compact, and no longer after it", said)
    page.close()

    # One that has asked you for 45 minutes, live all day: said once, on its line; an earlier ask keeps its tag in the strip.
    fleet, day = calm_day(4, 4, s1=("needs_you", 2700))
    ask = day["end"]
    day["sessions"][fleet["sessions"][1]["session_id"]].update(states=[[ask - 90000, "working"], [ask - 8 * 3600, "needs_you"], [ask - 8 * 3600 + 1200, "working"], [ask - 2700, "needs_you"]], tools=[])
    page = open_calm(wall, 1920, 900, (fleet, day), init=STILL)
    page.evaluate("""() => { window.__wrote = []; const p = CanvasRenderingContext2D.prototype, f = p.fillText; p.fillText = function (t, ...a) { window.__wrote.push(t); return f.call(this, t, ...a); }; }""")
    pick_density(page, "compact")
    page.evaluate("window.__wrote.length = 0")
    page.click("#day-ctl [data-range=recent]")
    page.wait_for_timeout(SETTLE_MS)
    page.click("#day-ctl [data-range=day]")
    page.wait_for_timeout(SETTLE_MS)
    asks = page.evaluate("[...new Set(window.__wrote)].filter((t) => /^asked you/.test(t))")
    says = [x["says"] for x in page.evaluate(LINES)["streams"]]
    wall.check(asks == ["asked you, 20 m"] and "Asking you 45 m" in says, "an ask still open is said once, on the row's line; one before it has its tag", [asks, says])
    page.close()

    # A task cut on its row is whole in the card: no tooltip over it.
    fleet, day = line_day()
    fleet["sessions"][1]["name"] = "A task with a name so long that no row of this window can hold it on one line, whatever the hour and whatever the state of the stream it stands on"
    page = open_calm(wall, 700, 900, (fleet, day), init=STILL)
    pick_density(page, "compact")
    page.focus("#settings-open")
    both, cut = [], 0
    for _ in range(40):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement.classList.contains('src')"):
            page.wait_for_timeout(120)
            cut += page.evaluate("(() => { const e = document.activeElement.querySelector('.line .sub'); return Number(!!e?.checkVisibility() && e.scrollWidth > e.clientWidth); })()")
            both += page.evaluate("[...document.querySelectorAll('.tip-box')].filter((e) => e.checkVisibility()).map((e) => e.textContent)")
    wall.check(cut and not both, "a task cut on its row has the stream's card alone on the keyboard, no tooltip over it", [cut, both])
    page.close()


def compact_glide(wall):
    """#1187: the names' column opens as the rows glide: the plot is drawn wider from now's end and comes to its own width,
    on the compositor alone; under reduced motion it is there at once. In a narrow window the words give way, never the name."""
    # The last but one is where the now line ends: the lowest pixel drawn in the plot's last column.
    look = "() => { const foot = () => { const o = document.getElementById('wc-ov'), d = o.getContext('2d').getImageData(o.width - 1, 0, 1, o.height).data; let y = o.height; while (y && d[y * 4 - 1] < 128) y--; return y; }, c = document.getElementById('wc-gl'), r = c.getBoundingClientRect(), low = (q) => Math.max(...[...document.querySelectorAll(q)].map((e) => e.getBoundingClientRect().bottom)); return [Math.round(r.left), Math.round(r.right), c.style.scale, c.width, Math.round(low('#wc-band .src') - Math.min(r.bottom, low('#wc-scroll'))), Math.round(r.height) - window.__clockLayout.VH, foot(), Math.round(r.height)]; }"
    for motion in ("no-preference", "reduce"):
        page = open_calm(wall, 958, 1015, line_day(), motion=motion, init=STILL)
        pick_density(page, "comfortable")
        was = page.evaluate(look)
        if motion == "reduce":
            page.evaluate("document.querySelector('#size-switch [data-value=compact]').click()")
            steps = [page.evaluate(look)]
        else:
            page.evaluate(PLAYED)
            steps = page.evaluate("(() => { document.querySelector('#size-switch [data-value=compact]').click(); return [(%s)(), ...window.__second(60, %s)]; })()" % (look, look))
        lefts = [x[0] for x in steps]
        wall.check(steps[-1][0] == was[0] + 96 and steps[-1][2] == "" and all(x[1] == was[1] for x in steps) and lefts == sorted(lefts), f"{motion}: the plot ends beside the names' column, its now line still all the way", [was, steps[0], steps[-1]])
        if motion != "reduce":
            # Back to Comfortable while the rows are still on their way: the plot goes on from where it is drawn.
            page.evaluate("document.querySelector('#size-switch [data-value=comfortable]').click()")
            page.evaluate("window.__second(60)")
            turned = page.evaluate("""(look) => { const at = [], see = eval(look); document.querySelector('#size-switch [data-value=compact]').click();
              window.__second(60, () => { at.push(see()[0]); if (at.length === 5) { document.querySelector('#size-switch [data-value=comfortable]').click(); at.push(see()[0]); } }); return at; }""", look)
            wall.check(abs(turned[5] - turned[4]) <= 1 and turned[-1] == was[0] and max(turned[5:]) <= turned[4] + 1, "a switch back halfway goes on from where the plot is drawn", turned[:12])
        wall.check(len({x[3] for x in steps}) == 1 and (abs(lefts[0] - was[0]) <= 1 and len(set(lefts)) > 5 if motion != "reduce" else lefts[0] == was[0] + 96), f"{motion}: {'at once' if motion == 'reduce' else 'from where it stood, drawn at one size'}", lefts[:12])
        wall.check(max(x[4] for x in steps) <= 1 and steps[-1][5] == 0, f"{motion}: no row is cut off at the foot on its way, and at rest the plot is as tall as its rows", [[x[4] for x in steps], steps[-1]])
        if motion != "reduce":
            feet = [x[6] for x in steps[1:]]
            wall.check(feet == sorted(feet, reverse=True) and len(set(feet)) > 5 and abs(feet[-1] - steps[-1][7]) <= 1, "the hours' and the now line come up with the rows, step by step", feet[:30])
        page.close()
    page = open_calm(wall, 420, 700, line_day(), init=STILL)
    pick_density(page, "compact") if page.locator("#size-switch").is_visible() else page.evaluate("document.querySelector('#size-switch [data-value=compact]').click()")
    page.wait_for_timeout(SETTLE_MS)
    rows_rest(page)
    g = page.evaluate(LINES)
    cut = page.evaluate("[...document.querySelectorAll('#water-clock .src .nm')].filter((e) => e.scrollWidth > e.clientWidth + 1).map((e) => e.textContent)")
    wall.check(g["density"] == "compact" and g["side"] <= 0 and not cut and all(x["inside"] for x in g["rows"]) and all(x["task"] and x["says"] for x in g["streams"]), "420 px, the app's narrowest: every name whole, and each row still says its task and how it is or ended", [cut, [[x["name"], x["task"], x["says"]] for x in g["rows"]]])
    # The pointer goes down the faces: the card open for one lies on none below it.
    page.mouse.move(24, 2)
    faces = page.evaluate("[...document.querySelectorAll('#water-clock .src:not(.is-lane)')].map((e) => { const r = e.getBoundingClientRect(); return [e.dataset.focus, r.top + r.height / 2]; }).sort((a, b) => a[1] - b[1])")
    met = []
    for _, y in faces:
        page.mouse.move(24, y, steps=3)
        page.wait_for_timeout(80)
        met.append(page.evaluate("(y) => [document.elementFromPoint(24, y)?.closest('.src')?.dataset.focus ?? null, !document.getElementById('wc-tip').hidden]", y))
    wall.check(met == [[key, True] for key, _ in faces], "there a card opens for each face the pointer comes to, and hides none of the others", [faces, met])
    # New data lays the rows out again under a still pointer: the open card stays as it is.
    page.mouse.move(24, faces[2][1], steps=3)
    page.wait_for_timeout(80)
    held = page.evaluate("""async () => { const box = () => { const r = document.getElementById('wc-tip').getBoundingClientRect(); return [r.left, r.width, r.height].map(Math.round); }, all = [box()];
      for (let i = 0; i < 6; i++) { dispatchEvent(new Event('resize')); await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))); all.push(box()); } return all; }""")
    wall.check(held[0][1] > 0 and len({tuple(x) for x in held}) == 1, "and one that is open keeps its place and its width as the rows are laid out again", held)
    page.close()


def calm_streams(wall):
    """#1016: Today is the streams. At every size Comfortable takes at least 80% of
    the window, and Compact, never stretched, less of it (#1187); in both each name
    is whole and clear of the water, no face touches the next, and a live stream
    says its task and its state: at the now edge, or in Compact on its line."""
    day = calm_day(3, 8)
    for width, height, least in ((700, 1000, 80), (958, 1015, 84), (1280, 900, 80), (1920, 1000, 84), (2560, 1300, 80)):
        page = open_calm(wall, width, height, day)
        for density in ("compact", "comfortable"):
            pick_density(page, density)
            g = page.evaluate(CALM)
            lines = density == "compact"
            ok = (lines or g["share"] >= least) and g["density"] == density and g["page"] <= 0 and g["side"] <= 0 and g["band"] <= 0
            wall.check(ok, f"{width}x{height} {density}: {'nothing scrolls' if lines else f'the streams take at least {least}% of the window, nothing scrolls'}", {k: g[k] for k in ("share", "density", "page", "side", "band", "bar")})
            wall.check(not g["wet"] and not g["cut"] and not g["touching"] and g["left"] == (152 if lines else 56), f"{width}x{height} {density}: whole names off the water, faces apart, {'a column for the names' if lines else 'a 56 px strip'}", {k: g[k] for k in ("wet", "cut", "touching", "left")})
            quiet = [e for e in g["says"] if not e.startswith("Running ")]
            wall.check(sum(e.startswith("Working") for e in quiet) == 3 and len(quiet) == (11 if lines else 3) and bool(g["edges"]) != lines, f"{width}x{height} {density}: each live stream says its state{', each finished one how it ended, none at the now edge' if lines else ', at the now edge, and a finished one nothing'}", g["says"])
            wall.check(g["tasks"] == (11 if lines else 3), f"{width}x{height} {density}: {'every task' if lines else 'each live task'} is said", g["tasks"])
        page.close()

    page = open_calm(wall, 958, 1015, calm_day(13, 3))
    g = page.evaluate(CALM)
    wall.check(g["density"] == "compact" and g["band"] <= 0 and not g["wet"] and not g["touching"], "13 live streams at 958: Auto turns compact and every one is in the window", g)
    page.close()
    page = open_calm(wall, 958, 560, calm_day(13, 3))
    g = page.evaluate(CALM)
    wall.check(g["page"] <= 0 and g["band"] > 0 and not g["touching"], "in a short window only the streams scroll", g)
    page.close()

    loud = {"s1": ("error", 240), "s2": ("needs_you", 540), "s3": ("lock_wait", 2700), "s4": ("lock_wait", 300)}
    page = open_calm(wall, 958, 1015, calm_day(6, 3, **loud))
    pick_density(page, "compact")
    g = page.evaluate(CALM)
    said = page.evaluate("[...document.querySelectorAll('#water-clock .says:not(.is-quiet, .is-done)')].map((e) => [e.classList[1], e.innerText.replace(/\\s+/g, ' ').trim()]).sort()")
    wall.check(said == [["is-error", "API error 4 m"], ["is-needs", "Asking you 9 m"], ["is-queued", "Queued 45 m"]] and "Queued 5 m" in g["says"], "compact: an error, an ask and a queue over 30 minutes speak up; one of 5 minutes is quiet", [said, g["says"]])
    pool = page.evaluate("[document.getElementById('wc-needs').checkVisibility(), document.getElementById('wc-needs').innerText]")
    wall.check(pool[0] and "waited 9 m" in pool[1] and g["page"] <= 0 and not g["wet"], "the amber pool stands over the streams while someone asks", pool)
    page.close()
    page = open_calm(wall, 958, 1015, calm_day(3, 1))
    wall.check(not page.evaluate("document.getElementById('wc-needs').checkVisibility() || document.querySelector('#water-clock .top').checkVisibility()"), "and with nobody asking there is no strip over them", None)
    page.close()

    fleet, long_day = calm_day(3, 8)
    for x in fleet["sessions"]:
        x["name"] = "A very long piece of work that says a great deal about itself, on and on, " * 3
    page = open_calm(wall, 958, 1015, (fleet, long_day))
    pick_density(page, "comfortable")
    g = page.evaluate(CALM)
    clear = page.evaluate("""() => [...document.querySelectorAll('#water-clock .edge')].every((e) => { const b = e.getBoundingClientRect();
      return [...document.querySelectorAll('#water-clock .src .txt')].every((t) => { const r = t.getBoundingClientRect(); return r.right < b.left || r.bottom < b.top || r.top > b.bottom; }); })""")
    wall.check(g["side"] <= 0 and not g["wet"] and not g["cut"] and clear, "a very long task is cut on one line, its name whole, clear of the edge's words", [g, clear])
    page.close()

    fleet, none = calm_day(0, 0)
    fleet["sessions"], none["sessions"] = [], {}
    page = wall.browser.new_page(viewport={"width": 958, "height": 1015})
    watch(page)
    page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fleet)))
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(none)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo&perf")
    painted(page, "!document.getElementById('empty').hidden")
    page.keyboard.press("t")
    painted(page, "document.querySelectorAll('#water-clock .src').length > 0")
    got = page.evaluate("[document.getElementById('wc-no-rivers').checkVisibility(), document.scrollingElement.scrollHeight - innerHeight]")
    wall.check(got[0] and got[1] <= 0 and not [x for x in page.seen["said"] if x.startswith("pageerror")], "a day with no session says so", [got, page.seen["said"][:3]])
    gap, cards = {}, {}
    for density in ("comfortable", "compact"):
        pick_density(page, density)
        for key in ("g", "h"):
            on_face(page, f"#water-clock .src[data-focus='src:{key}']", 20, 10)
            page.wait_for_timeout(150)
            cards[density, key] = page.evaluate("""() => { const t = document.getElementById('wc-tip'), r = t.getBoundingClientRect(), s = document.getElementById('wc-stage').getBoundingClientRect();
              return { shown: !t.hidden, cut: Math.max(0, s.top - r.top, r.bottom - s.bottom), top: t.contains(document.elementFromPoint(r.left + 80, r.top + 40)) }; }""")
        page.mouse.move(2, 2)
        gap[density] = page.evaluate("document.getElementById('wc-no-rivers').getBoundingClientRect().top - Math.max(...[...document.querySelectorAll('#water-clock .src')].map((e) => e.getBoundingClientRect().bottom))")
    wall.check(0 <= gap["compact"] <= 80 and gap["comfortable"] <= 80, "and says it right under the rows, in Compact too", gap)
    wall.check(all(c["shown"] and c["cut"] <= 1 and c["top"] for c in cards.values()), "and the lock's and the headless runs' cards stand whole there, over those words", {" ".join(k): c for k, c in cards.items()})
    # A short window: the words' height comes out of the rows' room, not on top of it.
    page.click("#wc-newcomer [data-show='']")
    pick_density(page, "comfortable")
    over = {}
    for details, heights in ((False, (272, 250, 236)), (True, (496, 475, 458))):
        if details:
            page.set_viewport_size({"width": 958, "height": 900})
            page.click("#wc-legend-toggle")
        for height in heights:
            page.set_viewport_size({"width": 958, "height": height})
            # Laid out in the resize's own frame, however late a busy PC draws it.
            over[f"{height}, Details {'open' if details else 'shut'}"] = page.evaluate("""(h) => new Promise((done) => { const by = performance.now() + 5000;
              const look = () => { const n = document.scrollingElement.scrollHeight - innerHeight; if ((innerHeight === h && n <= 0) || performance.now() > by) done(n); else requestAnimationFrame(look); }; look(); })""", height)
    wall.check(max(over.values()) <= 0, "and a short window does not scroll for them", over)
    page.click("#wc-legend-toggle") if page.locator("#wc-legend-toggle").is_visible() else None
    page.set_viewport_size({"width": 958, "height": 1015})
    page.wait_for_timeout(SETTLE_MS)
    page.evaluate(PLAYED)
    under = page.evaluate("""() => { const look = () => Math.round(document.getElementById('wc-no-rivers').getBoundingClientRect().top - Math.max(...[...document.querySelectorAll('#water-clock .src')].map((e) => e.getBoundingClientRect().bottom)));
      const all = {}; for (const d of ['compact', 'comfortable']) { document.querySelector(`#size-switch [data-value=${d}]`).click(); all[d] = [look(), ...window.__second(60, look)]; } return all; }""")
    wall.check(all(min(x) >= -1 for x in under.values()) and page.evaluate("getComputedStyle(document.getElementById('wc-no-rivers')).userSelect") == "text", "the words go with the rows when the size changes, never under one, and can be selected", {k: x[:12] for k, x in under.items()})
    page.close()


def calm_empty_phone(wall):
    """#1187: on a phone a day with no stream keeps the first visit's line right under its words, with no blank ground between."""
    fleet, none = calm_day(0, 0)
    fleet["sessions"], none["sessions"] = [], {}
    page = wall.browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    watch(page)
    as_served(page)
    page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fleet)))
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(none)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo&perf")
    painted(page, "!document.getElementById('empty').hidden")
    page.locator('#phone-tabs [data-view="day"]').tap()
    painted(page, "document.querySelectorAll('#water-clock .src').length > 0")
    got = {}
    for density in ("comfortable", "compact"):
        page.evaluate("(d) => document.querySelector(`#size-switch [data-value=${d}]`).click()", density)
        page.wait_for_timeout(SETTLE_MS)
        got[density] = page.evaluate("""() => { const r = (id) => document.getElementById(id).getBoundingClientRect(), w = r('wc-no-rivers'), n = r('wc-newcomer');
          return { shown: document.getElementById('water-clock').dataset.density, whole: w.bottom <= r('wc-stage').bottom + 1, gap: Math.round(n.top - w.bottom), seen: n.height > 0 && n.bottom < innerHeight }; }""")
    wall.check(all(g["shown"] == d and g["whole"] and g["seen"] and -1 <= g["gap"] <= 40 for d, g in got.items()), "a phone's empty day has its words and the first visit's line in view, one under the other", got)
    page.close()


# The screen played by hand: frames come only from `__second(hz, look)`, one second of a screen at `hz`, on a clock
# of its own, so a loaded machine's speed says nothing. It returns how many frames were drawn, or what `look` saw at each.
PLAYED = """() => { let due = new Map(), id = 1e9, ts = performance.now();
  const ask = window.requestAnimationFrame.bind(window), drop = window.cancelAnimationFrame.bind(window), real = performance.now.bind(performance);
  performance.now = () => ts;
  window.requestAnimationFrame = (f) => (due.set(++id, f), id);
  window.cancelAnimationFrame = (i) => { drop(i); due.delete(i); };
  window.__second = (hz, look) => { const had = window.__frames.length, looks = [];
    for (let i = 0; i < hz; i++) { ts += 1000 / hz; const now = [...due.values()]; due = new Map(); for (const f of now) f(ts); if (look) looks.push(look()); }
    // Every page draws through one process. A pixel read back waits until it has drawn these frames; left queued,
    // a slow machine draws them for half a minute more, and the next page gets no frame until then (#659).
    const gl = document.getElementById('wc-gl').getContext('webgl2');
    gl?.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
    return look ? looks : window.__frames.length - had; };
  // The frames already asked of the real screen come first, and the played clock starts after them.
  return new Promise((done) => ask(() => { ts = real(); done(); }));
}"""


def calm_card(wall):
    """A stream's card (#1016) keeps to WCAG 2.2 SC 1.4.13: it opens on hover and
    on keyboard focus with the task, the state and its age; Escape shuts it
    with the pointer and the focus where they are; the pointer can move onto it."""
    page = open_calm(wall, 958, 1015, calm_day(3, 8))
    card = "(() => { const t = document.getElementById('wc-tip'); return t.hidden ? null : t.innerText; })()"
    key = "document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]')[1].dataset.key"
    row = page.evaluate(f"(() => {{ const k = {key}, r = window.__clockLayout.rows.find((x) => x.key === k), p = document.getElementById('wc-plot').getBoundingClientRect(); return {{ x: p.left + 300, y: p.top + r.y + r.h / 2, foot: p.top + r.y + r.h }}; }})()")
    page.mouse.move(row["x"], row["y"])
    page.wait_for_timeout(150)
    open_ = page.evaluate(card)
    wall.check(open_ and "Working for 9 h" in open_ and "SCADS" in open_, "hovering a stream opens its card: the state and how long", open_)
    tip = page.locator("#wc-tip").bounding_box()
    page.mouse.move(tip["x"] + 20, tip["y"] + 10, steps=8)
    page.wait_for_timeout(150)
    wall.check(page.evaluate(card) is not None, "the pointer can move onto the card and it stays", page.evaluate(card))
    page.keyboard.press("Escape")
    shut = [page.evaluate(card), page.evaluate("document.body.dataset.view")]
    page.mouse.move(row["x"] + 3, row["y"])
    page.wait_for_timeout(150)
    shut.append(page.evaluate(card))
    wall.check(shut == [None, "day", None], "Escape shuts it where the pointer is, and Today stays", shut)
    page.mouse.move(400, 20)
    page.mouse.move(row["x"], row["y"])
    page.wait_for_timeout(150)
    wall.check(page.evaluate(card) is not None, "back on the stream it opens again", None)
    page.mouse.move(400, 20)
    page.wait_for_timeout(150)
    wall.check(page.evaluate(card) is None, "and leaving shuts it", page.evaluate(card))

    page.focus("#more-open")
    seen = []
    for _ in range(30):
        page.keyboard.press("Tab")
        got = page.evaluate(f"[document.activeElement.dataset.focus ?? '', {card}, document.activeElement.getAttribute('aria-label')]")
        if got[0].startswith("src:"):
            seen.append(got)
        elif seen:
            break
    names = [s[0] for s in seen]
    wall.check(names[:2] == ["src:g", "src:r:orchestrator"] and names[12] == "src:h", "the keyboard goes down the rows as they stand", names[:13])
    wall.check(len(set(names)) == 13 and all(s[1] and s[2] for s in seen), "Tab reaches the lock, every stream and the headless runs, each with its card and its words", [len(set(names)), [s[0] for s in seen if not s[1]]])
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Shift+Tab")
    held = page.evaluate("document.activeElement.dataset.focus")
    wall.check(held in names and page.evaluate(card), "and Shift+Tab goes back up them, the card with it", held)
    page.keyboard.press("Escape")
    got = [page.evaluate(card), page.evaluate("document.activeElement.dataset.focus") == held, page.evaluate("document.body.dataset.view")]
    wall.check(got == [None, True, "day"], "Escape shuts a focused stream's card and leaves the focus on it", got)
    page.keyboard.press("Enter")
    page.wait_for_timeout(SETTLE_MS)
    pinned = page.evaluate("document.querySelector('#water-clock .src[aria-pressed=true]')?.dataset.focus")
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    after = page.evaluate("[document.querySelector('#water-clock .src[aria-pressed=true]')?.dataset.focus ?? null, document.body.dataset.view]")
    wall.check(pinned == held and after == [None, "day"], "Enter pins it; Escape unpins before it leaves Today", [pinned, after])
    page.close()


def calm_moves(wall):
    """The open card and the row it speaks for stay together (#1016, WCAG 1.4.13)
    while the rows glide, scroll and change layout; a stray pointer leaves the
    focused stream's card open; Fold runs stands at its own row; a tag and a
    long task never share their place; two streams of one name tell apart."""
    where = """() => { const t = document.getElementById('wc-tip'), a = document.activeElement.closest('.src')?.getBoundingClientRect(), r = t.getBoundingClientRect();
      return { open: !t.hidden, who: t.querySelector('h4')?.textContent ?? null, gap: a && !t.hidden ? Math.round(Math.min(Math.abs(r.top - a.bottom), Math.abs(a.top - r.bottom))) : null }; }"""

    def tab_to(page, key):
        page.focus("#more-open")
        for _ in range(30):
            page.keyboard.press("Tab")
            if page.evaluate("document.activeElement.dataset.focus ?? ''") == key:
                return
        raise AssertionError(f"Tab never reached {key}")

    page = open_calm(wall, 958, 1015, calm_day(3, 8))
    key = page.evaluate("document.querySelectorAll('#wc-band .src')[1].dataset.focus")
    tab_to(page, key)
    page.evaluate(PLAYED)
    page.wait_for_timeout(SETTLE_MS)
    was = page.evaluate(where)
    # Each row, where it stands and where the layout puts it: the pinned ones on the stage, the rest in the band.
    places = """() => { const L = window.__clockLayout; return L.rows.filter((r) => r.key).map((r) => { const e = document.querySelector(`#wc-stage .src[data-focus="src:${r.key}"]`);
      return [r.key, parseFloat(e.style.top), e.closest('#wc-band') ? r.y - L.pinH : r.y]; }); }"""
    start = page.evaluate(f"(() => {{ document.getElementById('wc-legend-toggle').click(); return ({places})(); }})()")
    # Read with the last frame: data that comes after it starts another glide, on a clock that stands still.
    gaps, rest = page.evaluate(f"(() => {{ const gaps = window.__second(60, {where}); return [gaps, ({places})()]; }})()")
    end = page.evaluate(where)
    off = [f"{key} stands at {at:g}, the layout puts it at {to:g}" for key, at, to in rest if abs(at - to) >= .1]
    glides = max(abs(at - to) for _, at, to in start)
    wall.check(glides > 20 and not off, "a glide ends with every row where the layout puts it", off or f"{len(rest)} rows, the longest glide {glides:g} px")
    wall.check(was["open"] and was["gap"] == 0 and end["who"] == was["who"] and all(g["open"] and g["gap"] <= 1 for g in gaps), "the focused stream's card goes with its row as the rows glide", [was, end, max(g["gap"] or 0 for g in gaps)])
    page.mouse.move(500, 62)
    page.mouse.move(520, 64)
    stray = page.evaluate(where)
    page.keyboard.press("Escape")
    page.mouse.move(500, 62)
    page.mouse.move(520, 64)
    wall.check(stray == end and not page.evaluate(where)["open"], "a pointer over the hours leaves the focused stream's card; once Escape shut it, it stays shut", [stray, page.evaluate(where)])
    page.close()

    # A pointer at rest on one stream, the keyboard on others: each focused stream keeps its own card as the band scrolls to it.
    page = open_calm(wall, 958, 560, calm_day(13, 3), motion="reduce")
    page.mouse.move(500, 400)
    page.focus("#settings-open")
    wrong, band = [], 0
    for _ in range(31):
        page.keyboard.press("Tab")
        laid(page)
        at = page.evaluate("(() => { const s = document.activeElement.closest('#wc-band .src'), t = document.getElementById('wc-tip'); return s && [s.querySelector('.nm').textContent, t.hidden ? null : t.querySelector('h4').textContent]; })()")
        if at:
            band += 1
            if at[0] != at[1] and at != ["Headless runs", "1 headless run"]:
                wrong.append(at)
    wall.check(band == 16 and not wrong, "a resting pointer never takes a focused stream's card, scrolled or not", [band, wrong])
    page.mouse.move(500, 401)
    laid(page)
    open_ = page.evaluate(where)["open"]
    page.click("#agents-pill")
    page.click("#day-pill")
    laid(page)
    wall.check(open_ and not page.evaluate(where)["open"], "back from Agents, no old card is open", [open_, page.evaluate(where)])
    page.close()

    page = open_calm(wall, 958, 560, calm_day(13, 3), motion="reduce")
    tab_to(page, page.evaluate("document.querySelectorAll('#wc-band .src')[2].dataset.focus"))
    page.wait_for_timeout(SETTLE_MS)
    was = page.evaluate(where)
    page.evaluate("document.getElementById('wc-scroll').scrollTop += 60")
    laid(page)
    moved = page.evaluate(where)
    page.evaluate("document.getElementById('wc-scroll').scrollTop = 9999")
    laid(page)
    gone = page.evaluate(where)
    page.evaluate("document.getElementById('wc-scroll').scrollTop = 0")
    laid(page)
    wall.check(was["gap"] == moved["gap"] == 0 and not gone["open"] and page.evaluate(where) == was, "it scrolls with its row, out of sight and back", [was, moved, gone])
    page.close()

    page = open_calm(wall, 958, 1015, calm_day(3, 8), motion="reduce")
    page.click("#wc-legend-toggle")
    page.click("button.more")
    page.click("#wc-legend-toggle")
    page.wait_for_timeout(SETTLE_MS)
    fold = "(() => { const r = (s) => Math.round(document.querySelector('#water-clock ' + s).getBoundingClientRect().top); return [r('button.more'), r('.src[data-key=\"h\"]')]; })()"
    at = page.evaluate(fold)
    page.set_viewport_size({"width": 958, "height": 960})
    page.wait_for_function(f"{fold}[1] !== {at[1]}")
    again = page.evaluate(fold)
    under = page.evaluate("""() => { const m = document.querySelector('#water-clock button.more').getBoundingClientRect();
      return [...document.querySelectorAll('#wc-band .edge')].filter((e) => { const r = e.getBoundingClientRect(); return Math.abs(r.top - m.top) < 20; }).map((e) => e.textContent); }""")
    wall.check(under == [], "unfolded, the runs' own words say what runs: no tag beside Fold runs", under)
    wall.check(all(0 <= a - b <= 4 for a, b in (at, again)), "Fold runs stands at the headless row, motion reduced or the window resized", [at, again])
    page.close()

    fleet, day = calm_day(6, 3, s1=("error", 240), s2=("needs_you", 540))
    for x in fleet["sessions"]:
        x["name"] = "A very long piece of work that says a great deal about itself, on and on, " * 3
    page = open_calm(wall, 1280, 900, (fleet, day))
    pick_density(page, "comfortable")
    page.click("#ledger-tab")
    page.wait_for_function("window.__clockLayout.plotW < 800")
    page.wait_for_timeout(SETTLE_MS)
    near = """() => { const at = Object.fromEntries([...document.querySelectorAll('#water-clock .edge')].map((e) => [Math.round(e.getBoundingClientRect().top), e.getBoundingClientRect().left]));
      return [...document.querySelectorAll('#water-clock .src .txt')].map((e) => { const r = e.getBoundingClientRect(), k = Object.keys(at).find((y) => Math.abs(y - r.top) < 8); return k ? Math.round(at[k] - r.right) : null; }).filter((v) => v !== null); }"""
    room = page.evaluate(near)
    wall.check(len(room) >= 5 and min(room) >= 4, "with the Ledger docked a long task still ends before the tag", room)
    page.close()

    fleet, day = calm_day(3, 3)
    fleet["sessions"][2]["face"] = fleet["sessions"][1]["face"]
    page = open_calm(wall, 958, 1015, (fleet, day))
    pick_density(page, "compact")
    subs = page.evaluate("[...document.querySelectorAll('#wc-band .src[data-key^=\"r:\"]')].map((e) => [e.querySelector('.nm').textContent, e.querySelector('.sub:not([hidden])')?.textContent ?? ''])")
    names = [n for n, _ in subs]
    twins = [s for s in subs if names.count(s[0]) > 1]
    wall.check(len(twins) == 2 and twins[0][1] != twins[1][1] and all(t[1] for t in subs), "compact: two streams of one name show their work, as every stream does", subs)
    page.close()


SIZES = """() => ({ here: document.activeElement.dataset.value ?? document.activeElement.id, on: document.querySelector('#size-switch [aria-checked=true]').dataset.value,
  stops: document.querySelectorAll('#size-switch [tabindex="0"]').length, wall: document.getElementById('wall').dataset.density,
  auto: document.querySelector('#size-switch [data-value=auto]').getAttribute('aria-label'), tip: document.querySelector('#size-switch [data-value=auto]').dataset.tip,
  shows: [...document.querySelectorAll('.bar [data-tip-on]')].map((e) => e.dataset.value ?? e.id) })"""


def size_switch(wall):
    """The size switch beside Agents / Streams (#1090): a radio group of three icons, each named and with
    a tip, on Agents and on Streams; the choice of the view on screen, which Settings shows too; Auto says what it picked
    and changes once as the window crosses its boundary; the streams glide to a new size, and jump there
    under reduced motion."""
    page = open_app(wall, 1920, 1000, motion="reduce")
    page.evaluate("window.__calls.length = 0")
    page.focus("#day-pill")
    page.keyboard.press("Tab")
    first = page.evaluate(SIZES)
    wall.check([first["here"], first["on"], first["stops"], first["shows"]] == ["auto", "auto", 1, ["auto"]] and first["auto"] == first["tip"] == f"Auto (now {first['wall'].capitalize()})",
               "Tab from the views lands on the size worn, one stop for the three, and its tip says what Auto picked", first)
    seen = []
    for key in ("ArrowRight", "ArrowRight", "ArrowRight", "ArrowLeft", "Home", "End"):
        page.keyboard.press(key)
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(SIZES)
        seen.append([got["here"], got["on"], got["stops"]])
    wall.check(seen == [[v, v, 1] for v in ("comfortable", "compact", "auto", "compact", "auto", "compact")], "the arrows, Home and End move and choose, round the ends", seen)
    saved = page.evaluate("window.__calls.filter(([c]) => c === 'set_wall_density').map(([, a]) => a.density)")
    got = page.evaluate(SIZES)
    wall.check(saved == [s[0] for s in seen] and got["wall"] == "compact" and got["auto"] == "Auto", "each is worn and saved once, as the cards' choice", [saved, got])
    page.keyboard.press("Control+,")
    row = "document.querySelector('#row-card_density [aria-checked=true]').dataset.value"
    there = page.evaluate(row)
    page.click("#row-card_density [data-value=comfortable]")
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    back = page.evaluate(SIZES)
    wall.check(there == "compact" and back["on"] == back["wall"] == "comfortable", "Settings shows the bar's choice, and the bar the one made there", [there, back])
    page.evaluate("window.__fails = { set_wall_density: 'disk full' }")
    page.click("#size-switch [data-value=auto]")
    page.wait_for_timeout(200)
    said = page.evaluate("document.querySelector('#room-toast .rt-text')?.textContent")
    wall.check(said == "The density was not saved: disk full", "one that is not saved says so", said)
    page.close()

    page = open_calm(wall, 958, 1015, calm_day(3, 8))
    heights = "window.__clockLayout && [...document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]')].slice(0, 3).map((e) => Math.round(e.getBoundingClientRect().height))"
    before = page.evaluate(heights)
    page.set_viewport_size({"width": 958, "height": 1240})
    page.wait_for_timeout(SETTLE_MS)
    page.evaluate(PLAYED)
    page.wait_for_timeout(SETTLE_MS)
    top = "() => Math.round(document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]')[1].getBoundingClientRect().top)"
    cards = page.evaluate("document.getElementById('wall').dataset.density")
    steps = page.evaluate(f"window.__second(10, {top})")
    page.click("#size-switch [data-value=compact]")
    steps += page.evaluate(f"window.__second(60, {top})")
    ends = {steps[0], steps[-1]}
    wall.check(page.evaluate("window.__clockLayout.density") == "compact" and len(ends) == 2 and any(min(ends) < s < max(ends) for s in steps), "Compact: the same stream glides to its new place", [before, steps[0], steps[-1], len(set(steps))])
    kept = page.evaluate("[document.getElementById('wall').dataset.density, document.activeElement.dataset.value]")
    page.keyboard.press("Escape")
    page.keyboard.press("Control+,")
    row = page.evaluate("['card_density', 'streams_density'].map((id) => document.querySelector(`#row-${id} [aria-checked=true]`).dataset.value)")
    auto = "document.querySelector('#row-card_density [data-value=auto]').textContent"
    page.click("#row-card_density [data-value=compact]")
    plain = page.evaluate(auto)
    page.click("#row-card_density [data-value=auto]")
    says = []
    for height in (420, 2400):  # the cards are measured on their own wall, so Settings says what Auto last picked there
        page.keyboard.press("Escape")
        page.click("#agents-pill")
        page.set_viewport_size({"width": 958, "height": height})
        page.wait_for_timeout(SETTLE_MS)
        page.keyboard.press("Control+,")
        says.append([page.evaluate(auto), page.evaluate("document.getElementById('wall').dataset.density")])
    wall.check(plain == "Auto" and says == [["Auto (Compact)", "compact"], ["Auto (Comfortable)", "comfortable"]], "Auto says in Settings what it picked", [plain, says])
    wall.check(kept == [cards, "compact"] and row == ["auto", "compact"], "the cards keep their own size, and Settings shows each view's", [cards, kept, row])
    page.close()

    page = open_calm(wall, 958, 1015, calm_day(3, 8), motion="reduce")
    page.set_viewport_size({"width": 958, "height": 1240})
    page.wait_for_timeout(SETTLE_MS)
    jump = page.evaluate("""() => { const top = () => Math.round(document.querySelectorAll('#water-clock .src[data-key^="r:"]')[1].getBoundingClientRect().top);
      const a = top(); document.querySelector('#size-switch [data-value=compact]').click(); return [a, top()]; }""")
    page.wait_for_timeout(700)
    end = page.evaluate("Math.round(document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]')[1].getBoundingClientRect().top)")
    wall.check(jump[0] != jump[1] == end, "reduced motion: the streams are in place at once", [jump, end])
    page.close()

    page = open_calm(wall, 958, 1000, calm_day(6, 5))
    seen, flips, says = [], [], []
    for h in [*range(1000, 640, -8), *range(640, 1000, 8)]:
        page.set_viewport_size({"width": 958, "height": h})
        laid(page)
        now = page.evaluate("[window.__clockLayout.density, document.getElementById('wc-scroll').scrollHeight - document.getElementById('wc-scroll').clientHeight]")
        if seen and seen[-1][0] != now[0]:
            flips.append([h, now[0]])
        seen.append(now)
        says.append([page.evaluate(SIZES)["auto"], f"Auto (now {now[0].capitalize()})"])
    wall.check(all(a == b for a, b in says), "Today: Auto's name says the streams' size at each of them, with nothing pointed at", [s for s in says if s[0] != s[1]][:3])
    wall.check([f[1] for f in flips] == ["compact", "comfortable"] and flips[1][0] > flips[0][0] and all(s[1] <= 1 for s in seen if s[0] == "comfortable"),
               "Auto: down and up through its boundary the density changes once each way, and comfortable never scrolls", flips)
    page.close()

    # The window still, sessions come: the streams shrink, and Auto's name follows.
    page = open_app(wall, 958, 640, keep=lambda s: s["session_id"].split("-")[1] in ("1", "2", "3", "4", "9"), motion="reduce")
    page.keyboard.press("t")
    painted(page, "document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]').length === 5")
    says = []
    for sessions in (page.snapshot["sessions"], page.snapshot_all):
        full = {**page.snapshot, "sessions": [{**x, "status": "working", "reason": None} for x in sessions]}
        page.evaluate("(s) => window.__channel.onmessage(s)", full)
        page.wait_for_timeout(5200)  # past the streams' redraw limit: the next word redraws them, and no card comes or goes with it
        page.evaluate("(s) => window.__channel.onmessage(s)", full)
        page.wait_for_timeout(400)
        says.append([page.evaluate("document.getElementById('water-clock').dataset.density"), page.evaluate(SIZES)["auto"]])
    wall.check(says == [["comfortable", "Auto (now Comfortable)"], ["compact", "Auto (now Compact)"]], "Today in a still window: sessions come, the streams shrink and Auto's name says so", says)
    page.close()


def size_per_view(wall):
    """Each view keeps a size of its own (#1122): the bar's switch sets the view on screen and shows its size as
    soon as the view changes, each is saved under its own name, and both come back at the next start."""
    now = """() => [document.querySelector('#size-switch [aria-checked=true]').dataset.value, document.getElementById('wall').dataset.density, document.getElementById('water-clock').dataset.density]"""
    turn = f"(id) => {{ document.getElementById(id).click(); return ({now})(); }}"
    sizes = "window.__calls.filter(([c]) => c.endsWith('_density') && c.startsWith('set_')).map(([c, a]) => [c, a.density])"
    rows = "['card_density', 'streams_density'].map((id) => document.querySelector(`#row-${id} [aria-checked=true]`).dataset.value)"
    for cards, streams in (("comfortable", "compact"), ("compact", "comfortable")):
        page = open_app(wall, 1920, 1000, motion="reduce")
        page.evaluate("window.__calls.length = 0")
        page.click(f"#size-switch [data-value={cards}]")
        first = page.evaluate(turn, "day-pill")
        page.click(f"#size-switch [data-value={streams}]")
        page.wait_for_timeout(SETTLE_MS)
        there, back, again = page.evaluate(now), page.evaluate(turn, "agents-pill"), page.evaluate(turn, "day-pill")
        wall.check(first[0] == "auto" and there == again == [streams, cards, streams] and back[:2] == [cards, cards], f"cards {cards}, streams {streams}: each view keeps its own, and the switch says it at once", [first, there, back, again])
        saved = page.evaluate(sizes)
        wall.check(saved == [["set_wall_density", cards], ["set_streams_density", streams]], "each is saved once, under its own name", saved)
        page.keyboard.press("Control+,")
        wall.check(page.evaluate(rows) == [cards, streams], "Settings has a row for each", page.evaluate(rows))
        page.click(f"#row-streams_density [data-value={cards}]")
        page.wait_for_timeout(SETTLE_MS)
        wall.check(page.evaluate(rows) == [cards, cards] and page.evaluate(sizes)[2:] == [["set_streams_density", cards]], "its row sets the streams alone", [page.evaluate(rows), page.evaluate(sizes)])
        page.close()

        page = open_app(wall, 1920, 1000, motion="reduce", init=f"window.__answers = {{ ...window.__answers, get_wall_density: '{cards}', get_streams_density: '{streams}' }};")
        start, day = page.evaluate(now), page.evaluate(turn, "day-pill")
        wall.check(start[:2] == [cards, cards] and day == [streams, cards, streams], "a new start wears both", [start, day])
        page.close()

    # Auto in one view and a fixed size in the other: the switch and Settings name what Auto picked, for its own view.
    autos = "['card_density', 'streams_density'].map((id) => document.querySelector(`#row-${id} [data-value=auto]`).textContent)"
    for cards, streams in (("auto", "comfortable"), ("compact", "auto")):
        page = open_app(wall, 958, 640, motion="reduce", init=f"window.__answers = {{ ...window.__answers, get_wall_density: '{cards}', get_streams_density: '{streams}' }}; window.__layout = 'B';")
        picked, said = {}, {}
        for view, el in (("agents", "wall"), ("day", "water-clock")):
            page.evaluate(turn, f"{view}-pill")
            page.wait_for_timeout(SETTLE_MS)
            picked[view] = page.evaluate("(id) => document.getElementById(id).dataset.density", el)
            said[view] = page.evaluate(SIZES)
        words = {v: f"Auto (now {picked[v].capitalize()})" if c == "auto" else "Auto" for v, c in (("agents", cards), ("day", streams))}
        wall.check([[said[v]["on"], said[v]["auto"]] for v in ("agents", "day")] == [[cards, words["agents"]], [streams, words["day"]]], f"cards {cards}, streams {streams}: the switch is each view's own, and Auto says what it picked there", [words, said])
        page.keyboard.press("n")  # Two rooms: Needs you stands in the streams' place
        page.wait_for_timeout(SETTLE_MS)
        over = [page.evaluate("document.body.dataset.view"), page.evaluate(SIZES)]
        wall.check(over[0] == "needs" and [over[1]["on"], over[1]["auto"]] == [streams, words["day"]], "Needs you over the streams leaves the switch theirs", over)
        page.keyboard.press("Escape")
        page.keyboard.press("Control+,")
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(autos)
        wall.check(got == [words[v].replace("now ", "") for v in ("agents", "day")], "Settings names each view's, with the streams away", [got, words])
        page.set_viewport_size({"width": 958, "height": 700})
        page.wait_for_timeout(SETTLE_MS + 300)
        wall.check(page.evaluate(autos)[1] == "Auto", "in another window it no longer says what the streams wore in the last", page.evaluate(autos))
        page.close()

    # Narrow, in the app's own title bar, the switch is in More: the same choice, of the view on screen.
    plain = wall.browser.new_page
    wall.browser.new_page = lambda *a, **k: plain(*a, **{"user_agent": ON_WINDOWS, **k})
    try:
        page = open_app(wall, 460, 1000, motion="reduce", init="window.__answers = { ...window.__answers, get_wall_density: 'comfortable', get_streams_density: 'auto' };")
    finally:
        wall.browser.new_page = plain
    worn = "[document.querySelector('.bar').dataset.tuck, document.querySelector('#more-menu [data-density][aria-checked=true]').dataset.density]"
    seen = []
    for view in ("agents-pill", "day-pill"):
        page.evaluate(turn, view)  # the views' own buttons are not in so narrow a bar
        laid(page)
        laid(page)
        page.click("#more-open")
        seen.append(page.evaluate(worn))
        page.keyboard.press("Escape")
    wall.check([d for _, d in seen] == ["comfortable", "auto"] and all(t in ("all", "news") for t, _ in seen), "More checks the size of the view on screen", seen)
    page.close()


# Every card's labels on the one line a tight card keeps (tight.js).
ONE_LINE = "#wall#wall > .card .where { max-height: 24px !important; }"


def labels_never_a_sliver(wall):
    """On two accounts each card says its repo, branch and account: whole, or (the last of them, where two lines are
    full) not at all. A half-width window showed one letter of the account and "klep..." of the repo."""
    page = open_app(wall, 974, 1040, motion="reduce")
    sessions = [{**x, "account": {"id": "ab"[i % 2], "label": ("Personal", "RIT")[i % 2]}} for i, x in enumerate(page.snapshot_all)]
    page.evaluate("(s) => window.__channel.onmessage(s)", {**page.snapshot, "sessions": sessions[:6]})
    read = """() => { const out = { whole: 0, left: 0, cut: [] };
      for (const where of document.querySelectorAll('#wall > .card .where')) { if (!where.checkVisibility()) continue; const box = where.getBoundingClientRect();
        for (const chip of where.querySelectorAll('.repo, .branch, .acct, .browser-chip')) { if (!chip.checkVisibility() || !chip.textContent.trim()) continue;
          const words = chip.matches('.repo') ? chip : chip.querySelector('span:last-child'), r = chip.getBoundingClientRect();
          if (r.top >= box.bottom) { out.left++; if (!chip.matches('.acct, .browser-chip')) out.cut.push([where.closest('.card').dataset.key, chip.className, 'left out']); }
          else if (words.scrollWidth > words.clientWidth + 1 || r.right > box.right + 1 || r.bottom > box.bottom + 0.1) out.cut.push([where.closest('.card').dataset.key, chip.className, words.clientWidth, words.scrollWidth]);
          else out.whole++; } }
      return out; }"""
    for look in ("comfortable", "compact"):
        page.click(f"#size-switch [data-value={look}]")
        for width in (974, 1300, 1920):
            resized(page, width, 1040)
            got = page.evaluate(read)
            wall.check(not got["cut"] and got["whole"] >= 14 and got["left"] <= 2, f"{look} at {width}: every repo, branch and account reads whole, or an account is left out whole", got)
    # No place, a long account and the shared browser: no edge of a third line shows.
    page.click("#size-switch [data-value=comfortable]")
    page.evaluate("(s) => window.__channel.onmessage(s)", {**page.snapshot, "sessions": [{**x, "account": {"id": "ab"[i % 2], "label": "A long account label here"}, "browser": True, **({"where": None, "launch_dir": None} if i else {})} for i, x in enumerate(sessions[:4])]})
    page.wait_for_timeout(SETTLE_MS)
    for width in (560, 974, 1920):
        resized(page, width, 1040)
        got = page.evaluate(read)
        wall.check(not got["cut"], f"at {width}: with no place and a long account, still no sliver", got)
    # A crowded wall made lower goes to smaller cards, and what a line has no room for is left out whole.
    page.click("#size-switch [data-value=auto]")
    page.evaluate("(s) => window.__channel.onmessage(s)", {**page.snapshot, "sessions": sessions[:12]})
    seen = []
    for height in range(1600, 760, -40):
        resized(page, 1920, height)
        got = page.evaluate(read)
        now = page.evaluate("[document.getElementById('wall').dataset.density, document.documentElement.scrollHeight - innerHeight]")
        seen.append([height, *now, [c for c in got["cut"] if c[2] != "left out"]])
    wall.check(seen[0][1] == "comfortable" and seen[-1][1] == "compact" and all(s[2] <= 0 and not s[3] for s in seen), "a wall made lower, from full cards to smaller ones: never a sliver, never a scroll", seen)
    # One line, as on a tight card: a branch left out can be tabbed to, shows while it has the focus, and leaves the repo in view after.
    resized(page, 1920, 1600)
    page.add_style_tag(content=ONE_LINE)
    rows = page.evaluate("""() => [...document.querySelectorAll('#wall > .card .where a.branch[href]')].filter((a) => a.checkVisibility()).map((a) => { const row = a.closest('.where');
      a.focus(); const r = a.getBoundingClientRect(), box = row.getBoundingClientRect(); a.dispatchEvent(new FocusEvent('focusout', { bubbles: true })); // the window loses the focus, and the link keeps it
      const on = [row.scrollTop, a.getBoundingClientRect().top === r.top && r.top >= box.top - 1 && r.bottom <= box.bottom + 1]; a.blur(); return [...on, row.scrollTop]; })""")
    wall.check(any(r[0] > 0 for r in rows) and all(r[1] and r[2] == 0 for r in rows), "a branch left out shows while it has the focus, and the repo is back after", rows)
    page.close()


ACCOUNTS_NOW = """() => [...document.querySelectorAll('#wall > .card:not(.slim)')].filter((c) => c.querySelector('.where').checkVisibility()).map((c) => {
  const row = c.querySelector('.where'), a = row.querySelector('.acct'), repo = row.querySelector('.repo'), box = row.getBoundingClientRect(), r = a.getBoundingClientRect(), words = a.lastElementChild;
  const seen = a.checkVisibility() && r.width > 0 && r.bottom <= box.bottom + 1 && r.right <= box.right + 1 && r.top >= box.top - 1;
  return { form: a.dataset.form + (a.hasAttribute('data-up') ? ' up' : ''), seen, said: words.checkVisibility() ? words.textContent : '', name: a.getAttribute('aria-label'), title: a.dataset.tip,
           cut: words.scrollWidth > words.clientWidth + 1 || repo.scrollWidth > repo.clientWidth + 1 || row.querySelector('.branch').getBoundingClientRect().bottom > box.bottom + 1, height: c.offsetHeight }; })"""


def account_in_sight(wall):
    """On two accounts every full card says which it runs on, whole, short or as its icon (#1107): the split view left it out."""
    page = open_app(wall, 974, 1040, motion="reduce")
    page.click("#size-switch [data-value=comfortable]")
    names = ("Personal", "Team-CS-LAB")

    def show(n, branch, worktree="fleet", browser=False, page_of=None):
        page.evaluate("(s) => window.__channel.onmessage(s)", {**page.snapshot, "sessions": [
            {**x, "account": {"id": "ab"[i % 2], "label": names[i % 2]}, "browser": browser, "where": {**(x.get("where") or {}), "repo": "klepsydra", "worktree": worktree, "branch": branch, **({"github": page_of} if page_of else {})}}
            for i, x in enumerate(page.snapshot_all[:n])]})
        page.wait_for_timeout(SETTLE_MS)

    forms = set()
    for branch in ("fix/short", "feat/two-line-labels", "feat/a-branch-name-as-long-as-they-come"):
        show(3, branch)
        for width in (700, 960, 974, 1280, 1920):
            resized(page, width, 1040)
            got = page.evaluate(ACCOUNTS_NOW)
            forms |= {g["form"] for g in got}
            wall.check(len(got) == 3 and all(g["seen"] and not g["cut"] for g in got), f"{branch} at {width}: every card shows its account, and nothing is cut", got)
            wall.check(all(g["title"].removeprefix("Account: ") in names and (g["form"].startswith("full") or g["name"] == g["title"]) for g in got),
                       f"{branch} at {width}: the full name on hover, and to a screen reader", got)
            tall = page.evaluate("""() => { const cards = [...document.querySelectorAll('#wall > .card')], now = cards.map((c) => c.offsetHeight), was = [];
              for (const a of document.querySelectorAll('#wall .acct')) { const words = a.lastElementChild; was.push([a, a.dataset.form, a.hasAttribute('data-up'), words.textContent]); a.dataset.form = 'full'; a.removeAttribute('data-up'); words.textContent = a.dataset.full; }
              const plain = cards.map((c) => c.offsetHeight); for (const [a, form, up, text] of was) { a.dataset.form = form; a.toggleAttribute('data-up', up); a.lastElementChild.textContent = text; } return [now, plain]; }""")
            wall.check(all(0 <= was - now <= 3 for now, was in zip(*tall)), f"{branch} at {width}: no card is taller than with the whole name in its old place", tall)
    wall.check({"full", "full up", "short up", "icon up"} <= forms, "each form is met", sorted(forms))
    # A change of words on a card, with no card come or gone, fits its account again.
    resized(page, 974, 1040)
    show(3, "fix/short")
    before = [g["form"] for g in page.evaluate(ACCOUNTS_NOW)]
    show(3, "feat/a-branch-name-as-long-as-they-come")
    after = page.evaluate(ACCOUNTS_NOW)
    wall.check(before != [g["form"] for g in after] and all(g["seen"] and not g["cut"] for g in after), "a longer branch, and the account gives way in the same paint", [before, after])
    # The same words again: nothing is tried, so nothing is written.
    quiet = page.evaluate("""async (s) => { let n = 0; const seen = new MutationObserver((m) => (n += m.filter((x) => (x.target.closest?.('.acct') ?? x.target.parentElement?.closest('.acct')) && !['data-full', 'data-short', 'data-tip'].includes(x.attributeName)).length));
      seen.observe(document.getElementById('wall'), { subtree: true, childList: true, attributes: true, characterData: true }); window.__channel.onmessage(s); await new Promise((r) => setTimeout(r, 400)); seen.disconnect(); return n; }""",
      {**page.snapshot, "sessions": [{**x, "account": {"id": "ab"[i % 2], "label": names[i % 2]}, "browser": False, "where": {**(x.get("where") or {}), "repo": "klepsydra", "worktree": "fleet", "branch": "feat/a-branch-name-as-long-as-they-come"}} for i, x in enumerate(page.snapshot_all[:3])]})
    wall.check(quiet == 0, "the same words again write nothing on an account", quiet)
    # A repo too long for its line, beside every mark it can have; and the shared browser's chip.
    show(3, "feat/a-branch-name-as-long-as-they-come", worktree="a-worktree-with-a-name-longer-than-any-line-of-a-card-has-room-for-at-all", page_of="https://github.com/octo-org/klepsydra")
    got = page.evaluate(ACCOUNTS_NOW)
    wall.check(all(g["seen"] for g in got), "beside a repo too long for its line, the account is still in sight", got)
    show(3, "fix/x", browser=True)
    chips = page.evaluate("""() => [...document.querySelectorAll('#wall > .card .where')].filter((r) => r.checkVisibility()).map((r) => r.querySelector('.browser-chip').getBoundingClientRect().bottom <= r.getBoundingClientRect().bottom + 1)""")
    got = page.evaluate(ACCOUNTS_NOW)
    wall.check(len(chips) == 3 and all(chips) and all(g["seen"] and not g["cut"] for g in got), "the account leaves the shared browser's chip its room", [chips, got])
    # Another font, with wider letters, and no paint after it.
    show(3, "fix/short")
    page.add_style_tag(content="#wall .where span { letter-spacing: 0.2em; }")
    page.evaluate("document.fonts.dispatchEvent(new Event('loadingdone'))")
    got = page.evaluate(ACCOUNTS_NOW)
    wall.check(all(g["seen"] and not g["cut"] for g in got), "fonts that load late, and each account is fitted again", got)
    page.close()

    # One line of labels: a left-out branch that holds the focus scrolls its row, and a paint meanwhile judges the account from the top.
    page = open_app(wall, 1600, 1120, motion="reduce")
    page.click("#size-switch [data-value=auto]")
    page.add_style_tag(content=ONE_LINE)
    show(8, "feat/a-branch-name-as-long-as-they-come")
    focused = page.evaluate("""() => { const a = [...document.querySelectorAll('#wall > .card .where a.branch[href]')].find((x) => x.checkVisibility() && x.getBoundingClientRect().top >= x.closest('.where').getBoundingClientRect().bottom - 1); a?.focus(); return a?.closest('.where').scrollTop ?? 0; }""")
    show(8, "feat/another-branch-name-as-long-as-they-come")
    kept = page.evaluate("""() => { const a = document.activeElement, row = a.closest('.where')?.getBoundingClientRect(), r = a.getBoundingClientRect(); return Boolean(row) && a.matches('.branch') && r.top >= row.top - 1 && r.bottom <= row.bottom + 1; }""")
    wall.check(kept, "a paint leaves the focused branch in view", focused)
    page.evaluate("document.activeElement.blur()")
    got = page.evaluate(ACCOUNTS_NOW)
    wall.check(focused > 0 and all(g["seen"] for g in got), "a focused branch leaves, and no account goes with it", [focused, got])
    # A crowded wall made a pixel lower and back: what a short form hides from the measured copy never makes the wall scroll.
    # Only a branch short enough for one line beside a short form can tell.
    show(8, "fix/x")
    seen = []
    for height in (1400, 1120, 1100, 1080):
        for h in (height, height - 1):
            resized(page, 1600, h)
            seen.append([h, *page.evaluate("[document.getElementById('wall').dataset.density, document.documentElement.scrollHeight - innerHeight]")])
    wall.check(all(s[2] <= 0 for s in seen), "refitted from its short forms, the wall still fits", seen)

    # Three across, a card is thirds of a pixel wide: a step of a pixel or two can take a label's room and leave the row's whole width as it was.
    page.close()
    page = open_app(wall, 1600, 1040, motion="reduce")
    page.click("#size-switch [data-value=comfortable]")
    trees = (None, "fleet", "fleet-launch")

    def many(sessions, branches):
        page.evaluate("(s) => window.__channel.onmessage(s)", {**page.snapshot, "sessions": [
            {**x, "account": {"id": "ab"[i % 2], "label": names[i % 2]}, "where": {**(x.get("where") or {}), "repo": "klepsydra", "worktree": trees[i % 3], "branch": branches[i % len(branches)]}}
            for i, x in enumerate(sessions)]})
        page.wait_for_timeout(SETTLE_MS)

    many(page.snapshot_all[:12], ("main", "fix/x", "fix/short", "feat/two-line-labels", "feat/size-switch", "docs/scads-2026", "fix/account-1107", "feat/fleet-launch", "feat/wall", "fix/one-more-thing", "chore/deps", "feat/loops-1061"))
    lost = []
    for wide, narrow in ((1405, 1404), (1375, 1374), (1477, 1476)):
        resized(page, wide, 1040)
        resized(page, narrow, 1040)
        lost += [[narrow, i, g] for i, g in enumerate(page.evaluate(ACCOUNTS_NOW)) if not g["seen"]]
    wall.check(not lost, "a window a pixel narrower, and no account slips out of its row", lost)
    # A card that gives up its second line of labels (tight.js) is fitted again in the same paint.
    page.add_style_tag(content=".wall > .card:not(.orchestrator) { --stand-w: 144px !important; }")
    lost, tight = [], 0
    for width in (974, 1920):
        resized(page, width, 1040)
        for branch in ("main", "fix/x", "feat/two-line-labels"):
            many(json.loads(busy(8))["sessions"], ("feat/a-branch-name-as-long-as-they-come",))
            many(page.snapshot_all[:8], (branch,))
            tight += page.evaluate("document.querySelectorAll('#wall > .card[data-tight~=\"2\"]').length")
            lost += [[width, branch, i, g] for i, g in enumerate(page.evaluate(ACCOUNTS_NOW)) if not g["seen"]]
    wall.check(tight > 0 and not lost, "a card made tight, and its account is fitted to the one line left", [tight, lost])
    # The account's form and the card's steps never undo each other: painted again and again, a card settles, and no account is ever out of its row.
    short = ("main", "fix/x", "fix/short", "feat/two-line-labels", "docs/scads-2026")
    resized(page, 974, 1040)
    page.evaluate("() => { const e = document.createElement('style'); e.id = 'stand'; document.body.append(e); }")
    jumps, lost = [], []
    # With a branch, and without one beside a repo whose name is whole only while the icon is not there.
    long_tree = "a-worktree-with-a-name-longer-than-any-line-of-a-card"
    demo, asking = page.snapshot_all[:8], json.loads(busy(8))["sessions"]
    for sessions, bare in ((demo, False), (asking, False), (demo, True), (asking, True)):
        for stand in range(138, 150):
            page.evaluate("(n) => { document.getElementById('stand').textContent = `#wall.wall > .card:not(.orchestrator) { --stand-w: ${n}px !important; }`; }", stand)
            by = stand % 5 + stand // 3
            seen = page.evaluate("""async (s) => { const out = []; for (let k = 0; k < 6; k++) { window.__channel.onmessage(s); await new Promise((r) => requestAnimationFrame(r));
              out.push([...document.querySelectorAll('#wall > .card:not(.slim)')].map((c) => { const a = c.querySelector('.acct'), w = c.querySelector('.where'); return [c.dataset.tight ?? '', a.dataset.form, a.hasAttribute('data-up'), c.offsetHeight, !w.offsetHeight || a.getBoundingClientRect().bottom <= w.getBoundingClientRect().bottom + 1]; })); } return out; }""",
              {**page.snapshot, "sessions": [{**x, "account": {"id": "ab"[(i + by) % 2], "label": names[(i + by) % 2]}, "where": {**(x.get("where") or {}), "repo": "klepsydra", 
                                                                "worktree": long_tree[:8 + (i * 3 + by * 5 + stand) % 24] if bare else trees[(i + by) % 3], "branch": None if bare else short[(i + by) % 5]}}
                                                                for i, x in enumerate(sessions)]})
            for i, paints in enumerate(zip(*seen)):
                if any(x != paints[-1] for x in paints[2:]):
                    jumps.append([bare, stand, i, paints])
                if not all(x[4] for x in paints):
                    lost.append([bare, stand, i, paints])
    wall.check(not jumps, "the same words again and again, and no card changes its height, its rows or its account's form", jumps[:3])
    wall.check(not lost, "and no account is out of its row in any of those paints", lost[:3])
    page.close()


BAR_NOW = """() => { const seen = (s) => document.querySelector(s).checkVisibility(); const b = document.querySelector('.bar').dataset;
  return { rows: b.rows, tuck: b.tuck, more: seen('#more-open'), work: seen('#work-open'), news: seen('#whatsnew-open'), split: seen('#split'), ledger: seen('#ledger-open'), size: seen('#size-switch'), focus: document.activeElement.id }; }"""
IN_MORE = "[...document.querySelectorAll('#more-menu [role^=menuitem]')].filter((i) => i.checkVisibility()).map((i) => i.textContent.trim())"


# Each full card's account at every branch length: `cut` when the repo's name shows less than its line has room for beside the marks, `room` when the engine mark's place
# was not needed, since the repo's line or the branch's had the 24 px (`narrow`, a card with one line of labels, has only the first, and a short branch may share it).
ACCOUNT_SWEEP = """async ([base, rows]) => { const out = [], n = base.sessions.length;
  for (let at = 0; at < rows.length; at += n) {
    const some = rows.slice(at, at + n);
    window.__channel.onmessage({ ...base, sessions: some.map(([account, worktree, github, branch, engine], i) => ({ ...base.sessions[i], session_id: `sweep-${i}`, orchestrator: false, browser: false, ...(engine ? { engine, model: engine, statusline: null } : {}),
      account: { id: account, label: account }, where: { ...base.sessions[i].where, repo: 'klepsydra', worktree, github, branch } })) });
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    for (const card of document.querySelectorAll('#wall > .card')) {
      const row = card.querySelector('.where'), a = row.querySelector('.acct'), repo = row.querySelector('.repo'), branch = row.querySelector('.branch'), engine = row.querySelector('.engine-badge'), at = engine.getBoundingClientRect(), box = row.getBoundingClientRect(), r = a.getBoundingClientRect();
      const marks = [...row.querySelectorAll('.engine-badge, .gh')].filter((m) => !m.hidden).length, text = document.createRange(); text.selectNodeContents(repo);
      const line = branch.getBoundingClientRect(), inside = (b) => b.width > 0 && b.top >= box.top - 1 && b.bottom <= box.bottom + 1 && b.right <= box.right + 1;
      out.push({ says: [a.dataset.full, repo.textContent, marks, branch.textContent], form: a.dataset.form + (a.hasAttribute('data-swap') ? ' swap' : a.hasAttribute('data-up') ? ' up' : ''), seen: a.checkVisibility() && inside(r), given: !row.offsetHeight && (card.dataset.tight ?? '').includes('3'), branch: inside(line), narrow: box.height < 40,
        mark: !engine.hidden, hint: engine.hidden || row.dataset.tip.includes(engine.dataset.tip), over: a.hasAttribute('data-swap') && engine.contains(document.elementFromPoint(at.left + 7, at.top + 7)),
        cut: repo.getBoundingClientRect().width < Math.min(text.getBoundingClientRect().width, box.width - marks * 24) - 1, room: (box.height >= 40 && inside(line) && box.right - line.right >= 25) || text.getBoundingClientRect().width + (marks + 1) * 24 + (box.height < 40 && inside(line) ? line.width + 10 : 0) <= box.width - 1 });
    }
  } return out; }"""


def account_at_every_branch(wall):
    """Both accounts, one with a short word and one without, at every length of branch (#1107): a card seen live had neither, its repo's name
    a pixel too long to stand beside the icon. With and without a GitHub mark, on two lines of labels and on one."""
    names = ("Personal", "Team-CS-LAB")
    dense = [(tree, n) for tree in ("shots-968", "fleet-tidy") for n in range(3, 45)]
    rows = [[name, tree, github, ("docs/" + "a-branch-name" * 4)[:n]]
            for tree, n in dense + [(tree, n) for tree in (None, "fleet", "account-1107", "a-much-longer-worktree") for n in (4, 14, 20, 25, 32, 44)]
            for github in ("https://github.com/octo-org/klepsydra", None) for name in names]
    rows += [[name, tree, "https://github.com/octo-org/klepsydra", "docs/a-branch-name", "aider"] for tree in ("fleet", "shots-968", "account-in-sight") for name in names] * 2  # an engine with no mark
    kinds = set()
    for size, width, height, cards in (("comfortable", 700, 3000, 12), ("comfortable", 960, 3000, 12), ("comfortable", 974, 3000, 12), ("comfortable", 1920, 3000, 12), ("auto", 1600, 1000, 6)):
        page = open_app(wall, width, height, motion="reduce")
        if size == "auto":
            page.add_style_tag(content=ONE_LINE)
        page.click(f"#size-switch [data-value={size}]")
        got = page.evaluate(ACCOUNT_SWEEP, [{**page.snapshot, "sessions": page.snapshot_all[:cards]}, rows])
        density = page.evaluate("document.getElementById('wall').dataset.density")
        page.close()
        kinds |= {(g["narrow"], g["form"]) for g in got}
        where = f"{size} at {width}, {len(rows)} cards"
        given = [g for g in got if g["given"]]  # a card with too much to say gave up its whole row (tight.js)
        gone = [g for g in got if not g["seen"] and not g["given"] and (g["mark"] or g["form"] != "none")]
        wall.check(density == "comfortable" and len(got) == len(rows) and len(given) <= len(got) / 10 and not gone, f"{where}: every account is in sight, but for a card with no engine mark to give up", [density, len(got), len(gone), gone[:3]])
        cost = [g for g in got if g["cut"] or (g["form"] == "icon swap" and g["room"])]
        wall.check(not cost, f"{where}: no repo's name is cut for it, and the engine's mark goes only where neither line has room", [len(cost), cost[:3]])
        lost = [g for g in got if g["over"] or not g["hint"]]
        wall.check(not lost and any(not g["mark"] for g in got), f"{where}: an engine's mark that gave its place is not drawn, and the row's hover text says the engine", [len(lost), lost[:3]])
        out = [g for g in got if not g["narrow"] and not g["branch"]]
        wall.check(not out, f"{where}: with two lines, no branch goes out of its row for an account", [len(out), out[:3]])
    wall.check({(False, "icon"), (False, "icon up"), (False, "icon swap"), (False, "short"), (True, "icon swap")} <= kinds, "the icon beside the marks, beside the branch and in the engine's place, the first word, and one line of labels are all met", sorted(kinds))
    # The second account goes: an engine's mark that had given its place is drawn again, and gives it once more as the account is back.
    page = open_app(wall, 974, 1040, motion="reduce")
    page.click("#size-switch [data-value=comfortable]")
    steps = page.evaluate("""async (base) => { const out = [], long = 'docs/a-branch-name-as-long-as-this';
      for (const names of [['Personal', 'Personal'], ['Personal', 'Team-CS-LAB'], ['Personal', 'Personal'], ['Personal', 'Team-CS-LAB']]) {
        window.__channel.onmessage({ ...base, sessions: base.sessions.map((s, i) => ({ ...s, orchestrator: false, browser: false, account: { id: names[i % 2], label: names[i % 2] },
          where: { ...s.where, repo: 'klepsydra', worktree: 'account-1107', github: 'https://github.com/octo-org/klepsydra', branch: long } })) });
        await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
        out.push([...document.querySelectorAll('#wall > .card .where')].map((row) => [row.querySelector('.acct').checkVisibility(), getComputedStyle(row.querySelector('.engine-badge')).position !== 'absolute', row.querySelector('.repo').getBoundingClientRect().width, row.closest('.card').offsetHeight])); }
      return out; }""", {**page.snapshot, "sessions": page.snapshot_all[:4]})
    wall.check([c[:2] for c in steps[1]] == [[True, False]] * 4 and steps[3] == steps[1] and steps[2] == steps[0] and [c[:2] for c in steps[0]] == [[False, True]] * 4,
               "the second account goes, and each card is as it was before there was one; it returns, and each engine's mark gives its place again", steps)
    # A line a fraction of a pixel too short for the icon beside the marks: the name would lose two letters for it.
    short = page.evaluate("""async () => { const out = [], wait = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))), rows = [...document.querySelectorAll('#wall > .card .where')];
      const words = (row) => { const t = document.createRange(); t.selectNodeContents(row.querySelector('.repo')); return t.getBoundingClientRect().width; };
      for (const by of [-0.5, 0.1, 0.3, 0.45]) { for (const row of rows) row.style.width = `${words(row) + 3 * 24 - by}px`;
        window.dispatchEvent(new Event('resize')); await wait(); await new Promise((r) => setTimeout(r, 200)); await wait();
        for (const row of rows) { const a = row.querySelector('.acct'); out.push([by, a.dataset.form, a.hasAttribute('data-up') && !a.hasAttribute('data-swap'), row.querySelector('.repo').getBoundingClientRect().width > words(row) - 0.05]); } }
      return out; }""")
    wall.check(len(short) == 16 and all(s[1] == "icon" and s[2] == (s[0] < 0) and s[3] for s in short), "a line a tenth of a pixel short for the icon: it goes elsewhere, and the name stays whole", short)
    page.close()


def bar_keeps_menu_and_focus(wall):
    """#968: a look at the wall tries the bar at another size. A session that finishes or arrives on a wall of small cards
    leaves an open More menu open and the focus where it was."""
    lost = []
    for width in (700, 740, 760, 780, 800, 1120, 1160):
        page = app_wall(wall, width, 900, crowd(14), "B")
        page.evaluate("() => { for (const id of ['new-session', 'new-kind']) document.getElementById(id).hidden = false; dispatchEvent(new Event('resize')); }")
        page.wait_for_timeout(300)
        n = 14
        for name in page.evaluate("[...document.querySelectorAll('.bar button')].filter((e) => e.id && e.checkVisibility()).map((e) => e.id)"):
            page.evaluate("(i) => document.getElementById(i).focus()", name)
            was, n = page.evaluate("document.activeElement.id"), 29 - n
            refill(page, crowd(n))
            if (now := page.evaluate("document.activeElement.id")) != was:
                lost.append((width, was, now))
        if page.locator("#more-open").is_visible():
            page.click("#more-open")
            refill(page, with_done(29 - n))
            if not page.locator("#more-menu").is_visible():
                lost.append((width, "More shut"))
        page.close()
    wall.check(not lost, "a session that comes or is done shuts no menu of the bar and moves no focus", lost[:6])


def bar_overflow(wall):
    """#1090: nothing of the bar is behind a menu while the window has room for it. A narrow one shows More,
    holding only what does not fit: Split and Ledger first, then the sizes, and What's new last. On Agents and on Streams."""
    plain = wall.browser.new_page
    wall.browser.new_page = lambda *a, **k: plain(*a, **{"user_agent": ON_WINDOWS, **k})
    try:
        page = open_app(wall, 1920, 1000, motion="reduce")
        for view in ("agents", "day"):
            page.click(f"#{view}-pill")
            whole, held = [], []
            for width in (1920, 1440, *range(1360, 420, -60), *range(460, 1361, 180), 1920):
                page.set_viewport_size({"width": width, "height": 1000})
                laid(page)
                laid(page)
                got = page.evaluate(BAR_NOW)
                whole.append([width, got["tuck"], got["rows"]])
                want = {"none": (False, True, True, True), "tools": (True, False, False, True), "all": (True, False, False, False), "news": (True, False, False, False)}[got["tuck"]]
                if (got["more"], got["split"], got["ledger"], got["size"]) != want or not got["work"] or got["news"] != (got["tuck"] != "news"):
                    held.append([width, got])
            wall.check(not held, f"{view}: More shows exactly when it holds something, what it holds is out of the bar, and Open work never is", held[:3])
            wide = [w for w in whole if w[0] >= 960 and w[1] != "none" and w[1:] != ["tools", "1"]]
            wall.check(not wide and whole[-1] == [1920, "none", "1"], f"{view}: from 960 px everything is in the bar, but for Split and Ledger where that keeps it in one row", wide[:4])
            tight = [w for w in whole if w[1] != "none"]
            at = {w: t for w, t, _ in whole}
            wall.check(all(at[w] == t for w, t, _ in whole), f"{view}: a width gives one bar, narrowing or widening", len(whole))
            wall.check(tight, f"{view}: a narrow window has a More", tight[:3])
            narrow = max(w for w, _, _ in tight)
            page.set_viewport_size({"width": 1920, "height": 1000})
            laid(page)
            page.focus("#ledger-open")
            page.set_viewport_size({"width": narrow, "height": 1000})
            laid(page)
            laid(page)
            moved = page.evaluate(BAR_NOW)["focus"]
            page.keyboard.press("ArrowDown")
            words = page.evaluate(IN_MORE)
            held = {"tools": 2, "all": 5, "news": 6}[page.evaluate("document.querySelector('.bar').dataset.tuck")]
            wall.check(moved == "more-open" and words[:2] == ["Split with terminal", "Ledger"] and len(words) == held and "Wrap up\u2026" not in words,
                       f"{view} at {narrow}: the focus goes to More, which holds only what left the bar", [moved, words])
            walked = []
            for key in ("End", "ArrowDown", "ArrowUp", "Home", "ArrowDown"):
                page.keyboard.press(key)
                walked.append(page.evaluate("document.activeElement.textContent.trim()"))
            wall.check(walked == [words[-1], words[0], words[-1], words[0], words[1]], f"{view} at {narrow}: End, Home and the arrows walk what is in it, round the ends", walked)
            page.keyboard.press("Escape")
            page.keyboard.press("ArrowUp")
            last = page.evaluate("document.activeElement.textContent.trim()")
            page.keyboard.press("Escape")
            shut = page.evaluate("[document.getElementById('more-menu').hidden, document.activeElement.id]")
            wall.check(last == words[-1] and shut == [True, "more-open"], f"{view} at {narrow}: Up opens it on its last, and Escape shuts it", [last, shut])
            page.keyboard.press("ArrowDown")
            page.keyboard.press("ArrowDown")
            page.keyboard.press("Enter")
            page.wait_for_timeout(200)
            opened = page.evaluate("document.getElementById('ledger').open")
            page.keyboard.press("Escape")
            page.wait_for_timeout(200)
            wall.check(opened and page.evaluate(BAR_NOW)["focus"] == "more-open", f"{view} at {narrow}: Ledger opens from it, and shut it gives the focus back", [opened, page.evaluate(BAR_NOW)["focus"]])
            page.set_viewport_size({"width": 440, "height": 1000})
            laid(page)
            laid(page)
            if page.evaluate(BAR_NOW)["tuck"] in ("all", "news"):
                page.click("#more-open")
                page.click("#more-menu [data-density=compact]")
                page.set_viewport_size({"width": 1920, "height": 1000})
                laid(page)
                laid(page)
                now = page.evaluate(SIZES)
                wall.check(now["on"] == "compact", f"{view}: a size picked in More is the bar's too", now)
                page.click("#size-switch [data-value=auto]")
        page.close()
        # The window keeps its width and chips come and go: the bar takes the rows it needs, and the cards the room it leaves.
        now = """() => { const b = document.querySelector('.bar'), w = document.getElementById('wall').dataset;
          return [b.dataset.rows, b.dataset.tuck, Math.round(b.offsetHeight), Math.max(0, document.documentElement.scrollHeight - innerHeight), [w.density, w.fit, w.fold, w.labels].join(' ')]; }"""
        chips = "(on) => { for (const [id, words] of [['ci-open', 'CI failing'], ['health-open', 'Fleet failing']]) { const b = document.getElementById(id); b.hidden = !on; b.dataset.tone = 'error'; b.textContent = words; } }"
        page = open_app(wall, 1340, 800, motion="reduce")
        for height, count in ((800, None), (640, 9), (660, 9), (840, 12), (860, 12)):
            page.set_viewport_size({"width": 1340, "height": height})
            page.evaluate("(s) => window.__channel.onmessage(s)", {**page.snapshot, "sessions": page.snapshot["sessions"] if count is None else page.snapshot_all[:count]})
            resized(page, 1340, height)
            steps = []
            for on in (False, True, False):
                page.evaluate(chips, on)
                laid(page)
                laid(page)
                steps.append(page.evaluate(now))
            if count == 12:  # among them a session newly blocked: Needs you opens beside the cards, and the bar keeps its width and its row
                wall.check(page.evaluate("document.body.classList.contains('side-docked')"), f"12 cards at {height}: Needs you has opened", None)
            wall.check([s[0] for s in steps] == ["1", "2", "1"] and steps[0] == steps[2] != steps[1] and steps[1][2] >= steps[0][2] and all(s[3] == 0 for s in steps),
                       f"chips that come and go in a still window, {count or 'all'} cards at {height}: the bar makes room and takes it back, the cards never scroll, and are as large again after", steps)
        page.close()
    finally:
        wall.browser.new_page = plain


def more_presses_what_it_holds(wall):
    """#1072: under More, the Ledger and Split with terminal work by mouse, by Enter and by Space, each from the button on."""
    plain = wall.browser.new_page
    wall.browser.new_page = lambda *a, **k: plain(*a, **{"user_agent": ON_WINDOWS, **k})
    chips = "() => { for (const [id, words] of [['ci-open', 'CI failing'], ['health-open', 'Fleet failing']]) { const b = document.getElementById(id); b.hidden = false; b.textContent = words; } }"
    now = "[document.getElementById('more-menu').hidden, document.getElementById('ledger').open, document.getElementById('split').getAttribute('aria-pressed'), document.activeElement.id]"
    try:
        for width in (960, 450):
            page = open_app(wall, 1500, 1000, motion="reduce")
            page.click("#day-pill")
            page.evaluate(chips)
            page.set_viewport_size({"width": width, "height": 1000})
            laid(page)
            laid(page)
            for item, words, want in (("ledger-open", "Ledger", [True, True, "false", "ledger-title"]), ("split", "Split with terminal", [True, False, "true", "more-open"])):
                for how in ("mouse", "Enter", "Space"):
                    if how == "mouse":
                        page.click("#more-open")
                        page.click(f"#more-menu [data-for={item}]")
                    else:
                        page.focus("#more-open")
                        page.keyboard.press(how)
                        page.keyboard.press("Home" if item == "split" else "ArrowDown")
                        page.keyboard.press(how)
                    page.wait_for_timeout(200)
                    got = page.evaluate(now)
                    wall.check(got == want, f"at {width}, More then {words} by {how}", got)
                    if item == "split":  # and off again
                        page.evaluate("document.getElementById('split').click()")
                    else:
                        page.keyboard.press("Escape")
                    page.wait_for_timeout(200)
            page.close()
    finally:
        wall.browser.new_page = plain


def calm_ask(wall):
    """#1016, live in the app: an ask brings the amber pool over the streams with
    Answer, which opens that session's terminal; the same streams glide down
    and none is lost; answered, the pool goes and they come back; the density
    Auto chose stays."""
    page = open_app(wall, 958, 1015, keep=lambda s: s["session_id"].split("-")[1] in ("1", "2", "3", "4", "9"), scheme="dark")
    calm = json.loads(json.dumps(page.snapshot))
    for x in calm["sessions"]:
        x.update(status="working", reason=None)
    send(page, calm)
    page.keyboard.press("t")
    painted(page, "document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]').length === 5")
    look = """() => ({ pool: document.getElementById('wc-needs').checkVisibility(), keys: [...document.querySelectorAll('#water-clock .src[data-key]')].map((e) => e.dataset.key).sort(),
      tops: Object.fromEntries([...document.querySelectorAll('#water-clock .src[data-key]')].map((e) => [e.dataset.key, Math.round(e.getBoundingClientRect().top)])),
      day: document.body.dataset.view, density: document.getElementById('water-clock').dataset.density, page: document.scrollingElement.scrollHeight - innerHeight, bar: document.querySelector('.tally').innerText.replace(/\\s+/g, ' ') })"""
    page.wait_for_timeout(SETTLE_MS)
    was = page.evaluate(look)
    page.evaluate("() => { window.__slides = 0; document.startViewTransition = (f) => { window.__slides += 1; f(); return { updateCallbackDone: Promise.resolve(), finished: Promise.resolve() }; }; }")
    page.evaluate("(s) => window.__channel.onmessage(s)", calm)  # just drawn: the next one is inside the redraw limit
    ask = json.loads(json.dumps(calm))
    who = ask["sessions"].pop(3)
    who.update(status="needs_you", reason="approve the merge", status_at=int(time.time()) - 2)
    ask["sessions"].insert(0, who)  # the app sorts an ask first, which slides the cards in Agents
    page.evaluate("(s) => window.__channel.onmessage(s)", ask)
    page.wait_for_timeout(1500)
    now = page.evaluate(look)
    wall.check(now["day"] == "day" and not was["pool"] and now["pool"] and now["keys"] == was["keys"] and now["density"] == was["density"] and now["page"] <= 0,
               "an ask: the pool appears by itself over Today, every stream still there, nothing scrolls", [was["density"], now])
    rows = page.evaluate("[...document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]')].map((e) => e.getAttribute('aria-label')).filter((s) => /asking you/i.test(s))")
    wall.check(len(rows) == 1, "and its stream says so too, before the day log is read again", rows)
    page.click("#wc-needs button.answer")
    page.wait_for_timeout(SETTLE_MS)
    jumped = page.evaluate("window.__calls.filter(([c]) => c === 'jump_to_terminal').map(([, a]) => a.id)")
    wall.check(jumped == [who["session_id"]], "Answer opens the asking session's terminal", jumped)
    wall.check(page.evaluate("window.__slides") == 0, "the cards behind Today do not slide the page", page.evaluate("window.__slides"))
    page.evaluate("(s) => window.__channel.onmessage(s)", calm)
    page.wait_for_timeout(1500)
    then = page.evaluate(look)
    wall.check(not then["pool"] and then["tops"] == was["tops"], "answered, the pool goes and every stream is back where it was", [was["tops"], then["tops"]])
    page.close()


def calm_bar(wall):
    """Today's one quiet bar (#1016): a count of none and a healthy chip step
    aside there and only there; the range and Details sit in it at every width, and
    over the streams on the phone wall; the docked Ledger's tab stays off the now line; the first visit's line answers."""
    page = open_calm(wall, 1920, 1000, calm_day(3, 2))
    page.evaluate("""() => { for (const [id, tone] of [['ci-open', 'ok'], ['health-open', 'ok']]) { const b = document.getElementById(id); b.hidden = false; b.dataset.tone = tone; } }""")
    chips = "['ci-open', 'health-open', 'work-open', 'ledger-open', 'more-open'].map((id) => document.getElementById(id).checkVisibility())"
    tally = "[...document.querySelectorAll('.tally > span')].filter((e) => e.checkVisibility()).map((e) => e.textContent.trim())"
    calm = [page.evaluate(chips), page.evaluate(tally)]
    page.evaluate("document.getElementById('ci-open').dataset.tone = 'error'")
    red = page.evaluate(chips)
    page.keyboard.press("t")
    page.wait_for_timeout(SETTLE_MS)
    agents = [page.evaluate(chips), len(page.evaluate(tally))]
    wall.check(calm == [[False, False, True, True, False], ["3 working"]] and red[0], "Today's bar: only what has something to say, and a red CI comes back", [calm, red])
    wall.check(agents == [[True, True, True, True, False], 4], "Agents keeps its counts, chips and tools", agents)
    page.keyboard.press("t")
    page.wait_for_timeout(SETTLE_MS)
    tab = page.evaluate("""() => { const t = document.getElementById('ledger-tab').getBoundingClientRect(), p = document.getElementById('wc-plot').getBoundingClientRect();
      return [t.width > 0, Math.round(p.right), Math.round(t.left)]; }""")
    wall.check(tab[0] and tab[1] <= tab[2] - 4, "the streams and their now line end before the Ledger's tab", tab)
    page.close()

    seat = "[document.querySelector('.bar').contains(document.getElementById('day-ctl')), !!document.querySelector('#day-ctl .ranges'), !!document.querySelector('#wc-totals .mid'), document.body.classList.contains('streams-calm'), window.__clockLayout.labelW]"
    page = open_calm(wall, 1280, 900, calm_day(3, 2))
    got = [page.evaluate(seat)]
    for width in (690, 390):
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_timeout(SETTLE_MS)
        got.append(page.evaluate(seat))
    wall.check(got == [[True, True, True, True, 56]] * 3, "one layout at every width of the app's window", got)
    page.close()

    page = wall.browser.new_page(viewport={"width": 1280, "height": 900})
    watch(page)
    as_served(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16&perf")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.click("#day-pill")
    day_drawn(page)
    served = page.evaluate("[!!document.querySelector('#water-clock > #day-ctl .ranges'), document.body.classList.contains('streams-calm'), window.__clockLayout.density, window.__clockLayout.labelW, document.getElementById('wc-scroll').classList.contains('is-scrolling')]")
    wall.check(served == [True, False, "compact", 152, False], "the phone wall has the same streams, under a pointer with Compact's column of names too, the range over them, its bar as it was, one page scroll", served)
    page.close()


def calm_ink(wall):
    """#1016: every word on the calm streams is 4.5:1 or better on the wall's
    colour (which its halo carries over any line behind it), in dark and light."""
    for worn in ("gray", "paper", "ocean", "ocean:light"):
        page = open_calm(wall, 958, 1015, calm_day(6, 3, s1=("error", 240), s2=("needs_you", 540), s3=("lock_wait", 2700)), query=f"&palette={worn}", motion="reduce")
        ink = """() => {
          const c = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
          const lum = (v, on) => { c.clearRect(0, 0, 1, 1); if (on) { c.fillStyle = on; c.fillRect(0, 0, 1, 1); } c.fillStyle = v; c.fillRect(0, 0, 1, 1); const [r, g, b] = [...c.getImageData(0, 0, 1, 1).data].map((x) => (x /= 255) <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
          const bg = getComputedStyle(document.documentElement).getPropertyValue('--wall-bg').trim(), out = {};
          for (const e of document.querySelectorAll('#water-clock .src .nm, #water-clock .src .sub:not([hidden]), #water-clock .says .w, #water-clock .says .d, .day-ctl button, #more-open')) {
            const pill = e.closest('.says.is-needs'), on = pill ? getComputedStyle(pill).backgroundColor : bg;
            const [a, b] = [lum(getComputedStyle(e).color, on), lum(on, bg)].sort((x, y) => y - x);
            const k = e.className || e.id || 'range', v = +((a + 0.05) / (b + 0.05)).toFixed(2);
            out[k] = Math.min(out[k] ?? 99, v);
          }
          return out; }"""
        for density in ("comfortable", "compact"):
            pick_density(page, density)
            got = page.evaluate(ink)
            wall.check(len(got) >= 5 and min(got.values()) >= 4.5, f"{worn}, {density}: every word 4.5:1 or better", got)
        page.close()


def calm_flow(wall):
    """#700, #1016: the calm water flows at up to 30 frames a second, whatever the
    screen's rate, and still draws every frame of a move. Judged
    on a played screen (PLAYED)."""
    page = open_calm(wall, 700, 420, calm_day(2, 1))  # small: the rate is the point, and each frame is shaded in software
    page.evaluate(PLAYED)
    for view in ("agents", "day"):  # opened again, every frame is a played one, the probe's too
        page.keyboard.press("t")
        painted(page, f"document.body.dataset.view === '{view}'")
    for _ in range(22):  # past the probe's 600 frames
        page.evaluate("window.__second(60)")
    got = page.evaluate("JSON.parse(document.getElementById('water-clock').dataset.frames)")
    wall.check(got["over"] == 0 and not any("over budget" in x for x in page.seen["said"]), "its own pace is no alarm", got)
    flow = {hz: page.evaluate("(hz) => window.__second(hz)", hz) for hz in (60, 120, 144, 24)}
    wall.check(all(28 <= flow[hz] <= 36 for hz in (60, 120, 144)) and flow[24] == 24, "the water flows at about 30 frames a second on a faster screen, at a slower one's own rate", flow)
    page.evaluate("document.getElementById('wc-plot').focus()")
    page.keyboard.down("d")
    move = page.evaluate("window.__second(60)")
    page.keyboard.up("d")
    wall.check(move == 60, "a pan draws every frame", move)
    page.close()


def water_clock_wheel(wall):
    """Today's wheel (#699): a plain wheel over the clock scrolls the page and
    leaves the zoom alone, and the first one shows "Ctrl + scroll to zoom" once
    a session; Ctrl+wheel zooms the clock and not the page; Shift+wheel and a
    sideways wheel pan it and leave the page where it is."""
    page = wall.open(1920, 800, 16, query="&perf")
    page.keyboard.press("t")
    day_drawn(page)
    # Fitted, the page never scrolls; past the rows' minimum the river band does.
    state = """() => ({ y: scrollY + document.getElementById('wc-scroll').scrollTop, page: scrollY, day: document.querySelector('.ranges button[data-range="day"]').getAttribute('aria-pressed'),
      hint: !document.getElementById('wc-zoomhint').hidden, w: innerWidth, dpr: devicePixelRatio,
      scroll: document.scrollingElement.scrollHeight - innerHeight })"""
    box = page.locator("#wc-plot").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, 300)
    before = page.evaluate(state)
    page.mouse.wheel(0, 300)
    # Headless Chromium scrolls on its compositor, a beat after the event.
    try:
        page.wait_for_function("scrollY + document.getElementById('wc-scroll').scrollTop > 0", timeout=3000)
    except PlaywrightTimeout:
        pass
    plain = page.evaluate(state)
    wall.check(plain["y"] > before["y"] and plain["page"] == 0, "a plain wheel over the clock scrolls the river band, and the page stays put", [before, plain])
    wall.check(plain["day"] == "true", "a plain wheel leaves the zoom at the whole day", plain)
    wall.check(plain["hint"] and "Ctrl" in page.locator("#wc-zoomhint").inner_text(), "the first plain wheel shows Ctrl + scroll to zoom", plain)
    # It goes after about 2.5 s; a loaded machine runs timers late, so wait on the state.
    try:
        page.wait_for_function("document.getElementById('wc-zoomhint').hidden", timeout=6000)
    except PlaywrightTimeout:
        pass
    wall.check(not page.evaluate(state)["hint"], "the hint goes by itself", None)
    page.mouse.wheel(0, -300)
    page.wait_for_function("scrollY + document.getElementById('wc-scroll').scrollTop === 0", timeout=3000)
    page.wait_for_timeout(SETTLE_MS)
    wall.check(not page.evaluate(state)["hint"], "and does not come back that session", None)
    box = page.locator("#wc-plot").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 200)
    y0 = page.evaluate("scrollY + document.getElementById('wc-scroll').scrollTop")
    # What the page itself sees of a Ctrl+wheel: the clock took it (Chromium
    # zooms the page on an unprevented one; headless only skips the zoom).
    page.evaluate("window.__ctrlWheels = []; addEventListener('wheel', (e) => e.ctrlKey && __ctrlWheels.push(e.defaultPrevented))")
    page.keyboard.down("Control")
    page.mouse.wheel(0, -300)
    page.keyboard.up("Control")
    page.wait_for_timeout(1000)  # long enough for a scroll the clock failed to stop
    ctrl = page.evaluate(state)
    wall.check(ctrl["day"] == "false" and ctrl["y"] == y0, "Ctrl+wheel zooms the clock and the page stays put", [y0, ctrl])
    taken = page.evaluate("__ctrlWheels")
    wall.check(taken and all(taken) and ctrl["w"] == before["w"] and ctrl["dpr"] == before["dpr"], "Ctrl+wheel over the clock is the clock's: the page never gets it to zoom", [taken, ctrl])
    view = "[window.__clockView.t0, window.__clockView.t1, scrollY]"
    for how, dx, dy, shift in (("Shift+wheel", 0, 200, True), ("a sideways wheel", 200, 0, False)):
        a = page.evaluate(view)
        if shift:
            page.keyboard.down("Shift")
        page.mouse.wheel(dx, dy)
        if shift:
            page.keyboard.up("Shift")
        page.wait_for_timeout(1000)
        b = page.evaluate(view)
        span_a, span_b = a[1] - a[0], b[1] - b[0]
        wall.check(b[0] > a[0] and abs(span_b - span_a) < 1e-6 * span_a and b[2] == a[2],
                   f"{how} over the clock pans it later, keeps its span and leaves the page put", [a, b])
    page.reload()
    page.keyboard.press("t")
    day_drawn(page)
    box = page.locator("#wc-plot").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 200)
    page.mouse.wheel(0, 300)
    page.wait_for_timeout(SETTLE_MS)
    wall.check(not page.evaluate(state)["hint"], "once a session: a reload in the same tab shows no hint", None)
    page.close()


def water_clock(wall):
    """Today (#656): T opens the water clock and Esc leaves it; the canvas, the
    sources and the pool paint from the demo day; the pool is amber with the
    longest waiter's face; the page never scrolls sideways at 1920 or 390; the
    phone's three tabs share one row; reduced motion runs no frame loop; ?at=
    replays a moment until Return to now."""
    # Only the clock's own frames (its loop's callback is named frame): the
    # wall's other animations run rAF too.
    count_frames = (
        "window.__raf = 0; const raf = window.requestAnimationFrame.bind(window);"
        " window.requestAnimationFrame = (f) => { if (f.name === 'frame') window.__raf += 1; return raf(f); };"
    )
    page = wall.open(1920, 1080, 16, query="&perf")
    page.add_init_script(count_frames)
    page.reload()
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    day_drawn(page)
    s = page.evaluate(
        """() => ({
          shown: !document.getElementById('water-clock').hidden,
          wallGone: getComputedStyle(document.getElementById('wall')).display === 'none',
          pill: document.getElementById('day-pill').getAttribute('aria-pressed'),
          canvas: document.getElementById('wc-gl').width,
          asking: document.getElementById('wc-needs').classList.contains('is-asking'),
          face: (() => { const i = document.querySelector('#wc-needs .face'); return i ? i.complete && i.naturalWidth > 0 : false; })(),
          tallies: document.querySelectorAll('#wc-shipped b').length,
          sideways: document.documentElement.scrollWidth - innerWidth,
        })"""
    )
    wall.check(s["shown"] and s["wallGone"] and s["pill"] == "true", "T opens Today in place of the cards", s)
    wall.check(s["canvas"] > 0 and s["tallies"] == 4, "the rivers' canvas and the four shipped tallies paint", s)
    wall.check(s["asking"] and s["face"], "the pool is amber with the waiting agent's face", s)
    wall.check(s["sideways"] <= 0, "no sideways scroll at 1920", s["sideways"])
    # A session only the day log names keeps the face it wore, through the worn theme:
    # the demo's overnight Athena, an orchestrator, holds her stretch of the Orchestrator row.
    painted(page, "(window.__clockOrch?.holders ?? []).some((h) => h[0] === 'Athena')")
    gone = page.evaluate("window.__clockOrch.holders.find((h) => h[0] === 'Athena')")
    wall.check(gone[3] and "athena" in gone[3], "a session gone from the wall keeps its character and portrait from the day log", gone)
    base = page.evaluate(
        """() => ({ rivers: document.querySelectorAll('#water-clock .src[data-key^="r:"]').length,
          more: document.querySelector('#wc-needs .more-ask')?.textContent ?? '' })"""
    )
    # Headless Chromium rasterizes the canvas in software (SwiftShader), a few
    # frames a second whatever the page does, so this checks that the loop
    # keeps going and its own work per frame (?perf) stays under 8 ms; the
    # 60 fps budget is measured in the app's WebView2 on a GPU.
    # Steady state only: the first frames after opening build the textures.
    # The median, not a high percentile: a few software-GL frames are too few
    # for one, and a rebuild under load is one frame.
    a = page.evaluate("[window.__raf, window.__frames.length]")
    page.wait_for_timeout(3000)
    flow = page.evaluate(
        """([a, n0]) => { const js = window.__frames.slice(n0).map((f) => f[0]).sort((x, y) => x - y);
          return { frames: window.__raf - a, n: js.length, js50: js[Math.floor(js.length * 0.5)] ?? null }; }""",
        a,
    )
    wall.check(flow["frames"] >= 3 and flow["js50"] is not None and flow["js50"] < 8, "the water flows: the clock's loop keeps going, under 8 ms of work a frame (median)", flow)
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    back = page.evaluate("[document.getElementById('water-clock').hidden, document.body.dataset.view, window.__raf]")
    page.wait_for_timeout(800)
    wall.check(back[0] and back[1] == "agents" and page.evaluate("window.__raf") - back[2] < 5, "Esc goes back to the cards and the loop stops", back)
    page.close()

    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080}, reduced_motion="reduce")
    watch(page)
    page.add_init_script(count_frames)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    day_drawn(page)
    a = page.evaluate("window.__raf")
    page.wait_for_timeout(1000)
    wall.check(page.evaluate("window.__raf") - a < 3, "reduced motion: a still frame, no loop", page.evaluate("window.__raf") - a)
    page.close()

    # A held key moves the view every frame: still one loop, and none once
    # Today closes (a second loop per frame once doubled each frame).
    ticker = count_frames + " window.__ticks = 0; (function tick() { window.__ticks += 1; raf(tick); })();"
    page = wall.open(1920, 1080, 16)
    page.add_init_script(ticker)
    page.reload()
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    day_drawn(page)
    page.focus("#wc-plot")
    a = page.evaluate("[window.__raf, window.__ticks]")
    page.keyboard.down("d")
    page.wait_for_timeout(1500)
    page.keyboard.up("d")
    b = page.evaluate("[window.__raf, window.__ticks]")
    per = (b[0] - a[0]) / max(1, b[1] - a[1])
    wall.check(per <= 1.3, "holding D keeps one clock frame per animation frame", {"clock": b[0] - a[0], "frames": b[1] - a[1]})
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    c = page.evaluate("window.__raf")
    page.wait_for_timeout(800)
    wall.check(page.evaluate("window.__raf") - c < 3, "and after a held key, Esc still stops the loop", page.evaluate("window.__raf") - c)
    page.close()

    # Layout E: the Amber Door tab opens Needs you beside Today (#1067): one loop runs on, and
    # stops once Today is left, the drawer still open.
    page = wall.open(1920, 1000, 8, query="&layout=E")
    page.add_init_script(count_frames)
    page.reload()
    painted(page, "document.querySelectorAll('#wall > .card').length === 8")
    page.keyboard.press("t")
    day_drawn(page)
    page.click("#needs-tab")
    page.wait_for_timeout(SETTLE_MS)
    stands = "[document.getElementById('water-clock').hidden, document.body.dataset.view, document.getElementById('needs').open]"
    c = page.evaluate("window.__raf")
    page.wait_for_timeout(2500)
    tab = [*page.evaluate(stands), page.evaluate("window.__raf") - c >= 3]
    page.click("#agents-pill")
    page.wait_for_timeout(SETTLE_MS)
    c = page.evaluate("window.__raf")
    page.wait_for_timeout(800)
    left = [*page.evaluate(stands), page.evaluate("window.__raf") - c < 3]
    wall.check(tab == [False, "day", True, True] and left == [True, "agents", True, True], "layout E: the door's tab opens beside Today, whose loop runs on until Today is left", {"tab": tab, "left": left})
    page.close()

    # An ended session in a pane with no live span in the day: a dry bed, never
    # a crash (every frame after threw once).
    day = json.loads((ROOT / "scripts/fixtures/day-demo.json").read_text())
    day["sessions"]["demo-10-bm_george"] = {"states": [[day["end"] - 7200, "ended"]], "tools": [], "ships": []}
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(day)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    painted(page, "document.querySelectorAll('#water-clock .src').length > 3")
    page.wait_for_timeout(1000)
    errors = [x for x in page.seen["said"] if x.startswith("pageerror")]
    dry = page.evaluate(
        """() => ({ rivers: document.querySelectorAll('#water-clock .src[data-key^="r:"]').length,
          ended: [...document.querySelectorAll('#water-clock .src[data-key^="r:"]')].some((m) => /, ended .* ago$/.test(m.getAttribute('aria-label'))) })"""
    )
    wall.check(not errors and dry["rivers"] == base["rivers"] and dry["ended"], "an ended session with no live span draws a dry bed, no error", {"errors": errors[:3], **dry, "base": base["rivers"]})
    page.close()

    # Two live sessions on one face (the hook gives one twice once all are taken):
    # a river each, so the asking one still counts in the pool.
    fleet = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    for x in fleet["sessions"]:
        if x["session_id"] == "demo-2-af_bella":
            x["face"] = "af_sarah"  # demo-3's: two workers on one face (the orchestrator has its own row, #740)
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fleet)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    day_drawn(page)
    shared = page.evaluate(
        """() => ({ heph: document.querySelectorAll('#water-clock .src[data-key^="r:Metis"]').length,
          more: document.querySelector('#wc-needs .more-ask')?.textContent ?? '' })"""
    )
    wall.check(shared["heph"] == 2 and shared["more"] == base["more"], "two sessions on one face: a river each, and the pool counts every ask", {"shared": shared, "base": base["more"]})
    page.close()

    # A session with no tmux pane (a terminal tab opened by hand, or a run):
    # its ask still reaches the pool.
    fleet = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    for x in fleet["sessions"]:
        if x["session_id"] == "demo-11-am_fenrir":
            x["tmux"] = None
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fleet)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    day_drawn(page)
    paneless = page.evaluate("document.querySelector('#wc-needs .more-ask')?.textContent ?? ''")
    wall.check(paneless == base["more"], "a session with no pane: its ask still reaches the pool", {"paneless": paneless, "base": base["more"]})
    page.close()

    # A run (no name, no pane) asking longest of all: the pool counts it and
    # its Show pins the headless river, where it runs.
    fleet = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    day = json.loads((ROOT / "scripts/fixtures/day-demo.json").read_text())
    for x in fleet["sessions"]:
        if x["session_id"] == "demo-11-am_fenrir":
            x.update(tmux=None, name=None, status="needs_you", status_at=day["end"] - 20000)
    day["sessions"]["demo-11-am_fenrir"] = {"states": [[day["end"] - 30000, "working"], [day["end"] - 20000, "needs_you"]], "tools": [], "ships": []}
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fleet)))
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(day)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    day_drawn(page)
    run_more = page.evaluate("document.querySelector('#wc-needs .more-ask')?.textContent ?? ''")
    page.click("#wc-needs button.answer")
    page.wait_for_timeout(SETTLE_MS)
    pinned = page.evaluate("document.querySelector('#water-clock .src[aria-pressed=true]')?.dataset.key ?? null")
    wall.check(run_more == base["more"] and pinned == "h", "a run's ask counts in the pool, and Show pins the headless river", {"more": run_more, "pinned": pinned})
    page.close()

    # A session asking from this very second, with nothing logged yet: no span
    # to draw, still in the pool, and nothing breaks.
    fleet = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    day = json.loads((ROOT / "scripts/fixtures/day-demo.json").read_text())
    for x in fleet["sessions"]:
        if x["session_id"] == "demo-5-bf_isabella":
            x.update(status="needs_you", status_at=fleet["at"])
    day["sessions"].pop("demo-5-bf_isabella", None)
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fleet)))
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(day)))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    day_drawn(page)
    errors = [x for x in page.seen["said"] if x.startswith("pageerror")]
    first = page.evaluate("document.querySelector('#wc-needs .more-ask')?.textContent ?? ''")
    wall.check(not errors and first == "and 3 more asking", "an ask from its first second: in the pool, no error", {"more": first, "errors": errors[:2]})
    page.close()

    # A redraw (the 60 s tick) keeps the keyboard on each control it rebuilds.
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    # The page's timers are the fake clock's from the start (so the 60 s redraw
    # is one fast_forward can fire), flowing as real time until it jumps.
    page.clock.install()
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16&at={replay_time()}")
    page.clock.resume()
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    painted(page, "!document.getElementById('wc-replay').hidden")
    # Clicked in the page: Playwright's actionability waits on frames the fake clock paces.
    page.evaluate("""document.querySelector('#water-clock .src[data-key^="r:"]').click()""")
    page.wait_for_timeout(SETTLE_MS)
    kept = {}
    river = page.evaluate("""document.querySelector('#water-clock .src[data-key^="r:"]').dataset.focus""")
    sweep = (("replay", "#wc-replay button"), ("unpin", "#wc-detail button.x"), ("river", '#water-clock .src[data-key^="r:"]'),
             ("now", None), ("pool", "#wc-needs button.answer"))
    for name, sel in sweep:
        if sel is None:  # back to now, where the demo has asks and the pool a button
            page.evaluate("document.querySelector('#wc-replay button').click()")
            page.clock.fast_forward(6_000)
            continue
        # Focused in the page: Playwright's own focus waits on frames the fake clock holds.
        page.evaluate("(s) => document.querySelector(s)?.focus()", sel)
        page.clock.fast_forward(61_000)
        page.wait_for_timeout(100)
        kept[name] = page.evaluate("document.activeElement?.dataset?.focus ?? document.activeElement?.tagName")
    wall.check(kept["replay"] == "replay" and kept["pool"] == "pool" and kept["unpin"] == "unpin" and kept["river"] == river,
               "a redraw keeps focus on Return to now, the pool's button, Unpin and a river", {**kept, "focused river": river})
    # A control that removes itself hands the keyboard on: Unpin to its river,
    # Return to now to the timeline. The second river, so focus sent to the
    # first one instead fails; back at now the rivers may sort another way,
    # and a click on a river already pinned would unpin it.
    page.evaluate("""(() => {
      const r = document.querySelectorAll('#water-clock .src[data-key^="r:"]')[1];
      if (r.getAttribute('aria-pressed') !== 'true') r.click();
    })()""")
    page.clock.fast_forward(100)
    pinned = page.evaluate("document.querySelector('#water-clock .src[aria-pressed=true]')?.dataset.focus")
    page.evaluate("document.querySelector('#wc-detail button.x').focus(); document.querySelector('#wc-detail button.x').click()")
    page.clock.fast_forward(100)
    after_unpin = page.evaluate("document.activeElement?.dataset?.focus ?? document.activeElement?.tagName")
    wall.check(after_unpin == pinned, "Unpin hands focus to the river it pinned", {"after": after_unpin, "pinned": pinned})
    page.close()

    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16&at={replay_time()}")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    painted(page, "!document.getElementById('wc-replay').hidden")
    label = page.inner_text("#wc-span-label")
    page.focus("#wc-replay button")
    page.keyboard.press("Enter")
    page.wait_for_timeout(SETTLE_MS)
    after_now = page.evaluate("document.activeElement?.dataset?.focus ?? document.activeElement?.tagName")
    wall.check(after_now == "plot", "Return to now hands focus to the timeline", after_now)
    times = re.findall(r"\d\d:\d\d", label)
    days = re.findall(r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b", label)
    wall.check(len(times) == 2 and (len(days) == 2 or times[0] <= times[1]), "a replay's label reads forward", label)
    page.close()

    page = wall.browser.new_page(viewport={"width": 1920, "height": 1080})
    watch(page)
    at = replay_time()
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16&at={at}")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.keyboard.press("t")
    painted(page, "!document.getElementById('wc-replay').hidden")
    said = page.inner_text("#wc-replay")
    wall.check("Replaying" in said and at in said, "?at= replays that moment", said)
    page.click("#wc-replay button")
    page.wait_for_timeout(SETTLE_MS)
    wall.check(page.evaluate("document.getElementById('wc-replay').hidden"), "Return to now ends the replay", "")
    page.close()

    page = wall.browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True)
    watch(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.click('#phone-tabs [data-view="day"]')
    day_drawn(page)
    p = page.evaluate(
        """() => ({
          sideways: document.documentElement.scrollWidth - innerWidth,
          tabs: [...document.querySelectorAll('#phone-tabs button')].filter((b) => b.offsetWidth).map((b) => Math.round(b.getBoundingClientRect().top)),
          pool: document.getElementById('wc-needs').getBoundingClientRect().width,
        })"""
    )
    wall.check(p["sideways"] <= 0 and len(set(p["tabs"])) == 1 and p["pool"] > 300, "phone: no sideways scroll, three tabs in one row, the pool full width", p)
    page.close()

    # The phone wall (html.served) hides every button not marked data-phone:
    # Today's view-only controls and its tab are marked, Needs you's is not
    # (the phone server serves no Needs you file).
    shown = """(sel) => [...document.querySelectorAll(sel)].filter((b) => getComputedStyle(b).display !== 'none').length"""
    for width, height in ((1920, 1080), (390, 844)):
        page = wall.browser.new_page(viewport={"width": width, "height": height}, has_touch=width < 600)
        watch(page)
        as_served(page)
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
        painted(page, "document.querySelectorAll('#wall > .card').length === 16")
        if width < 600:
            tabs = {v: page.evaluate(shown, f'#phone-tabs [data-view="{v}"]') for v in ("needs", "agents", "day")}
            page.click('#phone-tabs [data-view="day"]')
        else:
            tabs = {v: page.evaluate(shown, f"#{v}-pill") for v in ("needs", "agents", "day")}
            page.click("#day-pill")
        day_drawn(page)
        got = {
            "tabs": tabs,
            # Both counts in one read: the day log can add a river between two.
            **page.evaluate("""() => { const all = [...document.querySelectorAll('#water-clock .src[data-key^="r:"]')];
              return { rivers: all.filter((b) => getComputedStyle(b).display !== 'none').length, 'all rivers': all.length }; }"""),
            "ranges": page.evaluate(shown, "#water-clock .ranges button:not([hidden])"),
        }
        # Wide, the header's view switch, both segments: Needs you stays off the phone.
        want = {"needs": 0, "agents": 1, "day": 1}
        wall.check(tabs == want and got["rivers"] == got["all rivers"] > 3 and got["ranges"] >= 2,
                   f"served at {width}: Today's tab, river labels and ranges show; Needs you stays off the phone", got)
        page.close()

    # Touch screens: every visible control on Today is 44 px both ways (the
    # phone suite's own rule), in each state Today can be in, and Fold runs
    # stays inside its row.
    small = """() => [...document.querySelectorAll('button')]
      .filter((b) => b.offsetParent && getComputedStyle(b).display !== 'none' && getComputedStyle(b).visibility !== 'hidden')
      .map((b) => [b.dataset.focus || b.className || b.id || b.textContent.trim().slice(0, 12), Math.round(b.getBoundingClientRect().width), Math.round(b.getBoundingClientRect().height)])
      .filter(([, w, h]) => w < 44 || h < 44)"""
    # Fold runs inside the headless row and past its name: the px to spare, negative when not.
    inside = """() => { const m = document.querySelector('#wc-band .more'), row = document.querySelector('#water-clock .src[data-key="h"]');
      if (!m || !row) return null;
      const r = row.getBoundingClientRect(), b = m.getBoundingClientRect();
      return Math.round(Math.min(r.bottom - b.bottom, b.top - r.top, b.left - row.querySelector('.nm').getBoundingClientRect().right)); }"""
    # At 390 with a mouse too: the phone width alone takes the 44 px.
    for width, height, touch in ((390, 844, True), (820, 1180, True), (390, 844, False)):
        seen = {}
        for state in ("today", "pinned", "runs", "replay"):
            page = wall.browser.new_page(viewport={"width": width, "height": height}, has_touch=touch, is_mobile=touch and width < 600)
            watch(page)
            as_served(page)
            page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16" + (f"&at={replay_time()}" if state == "replay" else ""))
            painted(page, "document.querySelectorAll('#wall > .card').length === 16")
            page.evaluate("(document.querySelector('#phone-tabs [data-view=day]').offsetParent ? document.querySelector('#phone-tabs [data-view=day]') : document.getElementById('day-pill')).click()")
            day_drawn(page)
            if state == "pinned":
                page.evaluate("""document.querySelector('#water-clock .src[data-key^="r:"]').click()""")
            if state == "runs":
                page.evaluate("for (const s of ['#wc-legend-toggle', '#water-clock .more', '#wc-legend-toggle']) document.querySelector(s).click()")
            page.wait_for_timeout(SETTLE_MS)
            seen[state] = {"small": page.evaluate(small), "more room": page.evaluate(inside)}
            page.close()
        wall.check(all(not v["small"] for v in seen.values()) and seen["runs"]["more room"] is not None and seen["runs"]["more room"] >= 0,
                   f"served {'on touch' if touch else 'with a mouse'} at {width}: every Today control 44 px both ways, Fold runs inside its row", seen)

    # Finger-tall rows are the served page's alone: the app's wall, on a touch screen, keeps a mouse's.
    def headless_row(width, height, touch, served):
        page = wall.browser.new_page(viewport={"width": width, "height": height}, has_touch=touch, is_mobile=touch and width < 600)
        watch(page)
        if served:
            as_served(page)
        page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16")
        painted(page, "document.querySelectorAll('#wall > .card').length === 16")
        page.evaluate("(document.querySelector('#phone-tabs [data-view=day]').offsetParent ? document.querySelector('#phone-tabs [data-view=day]') : document.getElementById('day-pill')).click()")
        day_drawn(page)
        got = page.evaluate("Math.round(document.querySelector('#water-clock .src[data-key=\"h\"]').getBoundingClientRect().height)")
        page.close()
        return got
    rows = {
        "app 820 touch": headless_row(820, 700, True, False),
        "app 820": headless_row(820, 700, False, False),
        "served 390 touch": headless_row(390, 844, True, True),
    }
    wall.check(rows["app 820 touch"] == rows["app 820"] < 44 <= rows["served 390 touch"], "only the served page's rows are 44 px at the least", rows)


def living_backdrop_and_arrival_motifs(wall):
    """#385: living backdrop reflects the theme worn (motif and ambient glow);
    arriving cards carry their character signature arrival motif."""
    page = open_app(wall, 1920, 1000, keep=lambda s: s["face"] in ("af_heart", "am_michael", "bf_alice"))
    pick(page, "comfortable")
    bd = page.evaluate("""() => {
        const el = document.getElementById('wall-backdrop');
        return {
            exists: Boolean(el),
            motif: el.dataset.motif,
            glow: el.style.getPropertyValue('--bg-glow'),
            secondary: el.style.getPropertyValue('--bg-secondary')
        };
    }""")
    wall.check(bd["exists"] and bd["motif"] == "forge" and bd["glow"] == "#DA8C20" and bd["secondary"] == "#7A8B3C",
               "Kourai wears the forge living backdrop with forge amber glow", bd)

    wear(page, "professions")
    page.wait_for_function("document.documentElement.dataset.theme === 'professions'")
    bd_prof = page.evaluate("""() => {
        const el = document.getElementById('wall-backdrop');
        return {
            motif: el.dataset.motif,
            glow: el.style.getPropertyValue('--bg-glow'),
            secondary: el.style.getPropertyValue('--bg-secondary')
        };
    }""")
    wall.check(bd_prof["motif"] == "studio" and bd_prof["glow"] == "#FF8D70" and bd_prof["secondary"] == "#00A3DC",
               "switching to Professions swaps backdrop to studio motif with coral glow", bd_prof)

    wear(page, "dicebear")
    page.wait_for_function("document.documentElement.dataset.theme === 'dicebear'")
    bd_dice = page.evaluate("""() => {
        const el = document.getElementById('wall-backdrop');
        return {
            motif: el.dataset.motif,
            glow: el.style.getPropertyValue('--bg-glow'),
            secondary: el.style.getPropertyValue('--bg-secondary')
        };
    }""")
    wall.check(bd_dice["motif"] == "geometric" and bd_dice["glow"] == "#00D7CE" and bd_dice["secondary"] == "#B073DA",
               "switching to DiceBear swaps backdrop to geometric motif with cyan/violet glow", bd_dice)

    puck = dict(next(s for s in page.snapshot_all if s["face"] == "am_puck"), status="working")
    hermes = dict(next(s for s in page.snapshot_all if s["face"] == "bm_fable"), status="working")
    send(page, {"sessions": [puck, hermes] + page.snapshot["sessions"], "speaking": None})
    page.wait_for_timeout(350)
    motifs = page.evaluate("""([puckId, hermesId]) => {
        const pCard = document.querySelector(`.card[data-key="${puckId}"]`);
        const hCard = document.querySelector(`.card[data-key="${hermesId}"]`);
        const pBurst = pCard ? pCard.querySelector('.burst') : null;
        const hBurst = hCard ? hCard.querySelector('.burst') : null;
        return {
            puckMotif: pCard ? pCard.dataset.motif : null,
            puckBurst: pBurst ? getComputedStyle(pBurst).display : null,
            hermesMotif: hCard ? hCard.dataset.motif : null,
            hermesBurst: hBurst ? getComputedStyle(hBurst).display : null,
        };
    }""", [puck["session_id"], hermes["session_id"]])
    wall.check(motifs["puckMotif"] == "sparks" and motifs["puckBurst"] == "block" and
               motifs["hermesMotif"] == "sand" and motifs["hermesBurst"] == "block",
               "arriving cards carry signature motifs (Puck: sparks, Hermes: sand)", motifs)
    page.close()


GEAR = """() => {
  const bar = document.querySelector('.bar');
  const gear = document.querySelector('.gear');
  const height = () => Math.round(bar.getBoundingClientRect().height * 100) / 100;
  const was = height();
  // As tall as nothing, as wide as ever: at some width any one control more takes the bar to two rows (barfit.js).
  gear.style.cssText = 'height: 0; margin-block: 0';
  const without = height();
  gear.style.cssText = '';
  const b = gear.getBoundingClientRect();
  return { with: was, without, target: Math.min(b.width, b.height), inside: b.left >= 0 && b.right <= innerWidth };
}"""


def gear_costs_no_height(wall):
    """The gear opens Settings (#384): at each width, with the app's buttons
    shown or not, it makes the bar no taller, stays on screen and meets the
    24 px target (WCAG 2.2, 2.5.8)."""
    for width in (420, 945, 958, 1100, 1279, 1280, 1366, 1500, 1920):
        for app in (True, False):
            page = wall.open(width, 1000, 8, query="&theme=professions")
            if not app:
                page.evaluate("document.getElementById('new-session').hidden = true; document.getElementById('new-kind').hidden = true; dispatchEvent(new Event('resize'))")
                page.wait_for_timeout(SETTLE_MS)
            got = page.evaluate(GEAR)
            wall.check(got["with"] == got["without"] and got["inside"] and got["target"] >= 24, f"{width} px{' with the app buttons' if app else ''}: the gear costs the bar no height", got)
            page.close()


LIST_COLOURS = """() => {
  const rgb = (c) => c.match(/[\\d.]+/g).slice(0, 3).map(Number);
  const lum = (c) => { const [r, g, b] = rgb(c).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  const opts = [...document.querySelectorAll('#settings select option')];
  return {
    options: opts.map((o) => { const s = getComputedStyle(o); return { list: o.closest('select').getAttribute('aria-labelledby') ?? o.closest('select').id, chosen: o.selected, bg: s.backgroundColor, fg: s.color, ratio: Math.round(ratio(s.color, s.backgroundColor) * 10) / 10, light: lum(s.backgroundColor) > 0.2 }; }),
  };
}"""


def theme_list_is_dark(wall):
    """The settings page's native lists, New session's engines and the side panels' text size, open in the
    page's scheme (#151, #247). Windows draws it from the options' own
    colours, so each wears the card's, its text at 4.5:1 or more: a dark list
    in the dark scheme, a light one in the light."""
    page = open_settings(wall)
    for scheme in ("dark", "light"):
        wear_scheme(page, scheme)
        page.wait_for_timeout(100)
        got = page.evaluate(LIST_COLOURS)
        tokens = page.evaluate("""() => {
          const probe = document.createElement('div');
          document.body.append(probe);
          const of = (v) => { probe.style.background = `var(${v})`; return getComputedStyle(probe).backgroundColor; };
          const out = { card: of('--card-bg') };
          probe.remove();
          return out;
        }""")
        fits = all(
            o["bg"] == tokens["card"] and o["light"] == (scheme == "light") and o["ratio"] >= 4.5
            for o in got["options"]
        )
        lists = {}
        for o in got["options"]:
            lists.setdefault(o["list"], []).append(o["chosen"])
        wall.check(len(lists) == 2 and all(len(chosen) >= 2 and sum(chosen) == 1 for chosen in lists.values()) and fits,
                   f"{scheme}: every line of each native list wears the card's colour, its text at 4.5:1 or more",
                   [lists, got["options"], tokens])
    page.close()


# ---- The queue file, folded under the Agents wall -------------------
QF = "#queue-file"
OPEN_ALL = "document.querySelector('#queue-file .qf-fold').open = true; for (const d of document.querySelectorAll('#queue-file .queue-content details')) d.open = true"


def queue_file_renders_as_text_and_copies(wall):
    """The sample file renders with no link, image or script element; the HTML
    block and the javascript: link show as text; only Running now opens
    unasked; Copy puts a code block's text and a link's address on the clipboard."""
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000}, permissions=["clipboard-read", "clipboard-write"])
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=8")
    page.wait_for_selector(f"{QF} .queue-content details", state="attached")
    got = page.evaluate("""() => {
      const c = document.querySelector('#queue-file .queue-content');
      return {
        folded: !document.querySelector('#queue-file .qf-fold').open,
        unsafe: c.querySelectorAll(':is(a, img, script, iframe, [href], [src], [onclick], [onerror])').length + c.querySelectorAll('[style]').length,
        html: [...c.querySelectorAll('.q-html')].map((e) => e.textContent),
        open: [...c.querySelectorAll('details')].map((d) => [d.querySelector('summary').textContent.trim().slice(0, 12), d.open]),
      };
    }""")
    page.evaluate(OPEN_ALL)
    laid(page)
    section_gaps = page.evaluate("""() => {
      const ds = [...document.querySelectorAll('#queue-file .queue-content > details')];
      return ds.slice(1).map((d, i) => Math.round(d.getBoundingClientRect().top - ds[i].getBoundingClientRect().bottom));
    }""")
    code_copy_pos = page.evaluate("""() => {
      const box = document.querySelector('#queue-file .q-code');
      const [first, second] = box ? [...box.children] : [];
      const r0 = first?.getBoundingClientRect();
      const r1 = second?.getBoundingClientRect();
      return box ? [first?.className, second?.tagName, r0 && r1 ? Math.round(r1.top - r0.bottom) : null] : null;
    }""")
    bad = page.inner_text(f"{QF} .queue-content details:has(> summary:has-text('Queued')) li:nth-child(2)")
    page.click(f"{QF} .q-code .q-copy >> nth=0")
    page.wait_for_function("[...document.querySelectorAll('#queue-file .q-copy')].some((b) => b.textContent === 'Copied')")
    code = page.evaluate("navigator.clipboard.readText()")
    page.click(f"{QF} .q-link[aria-label='Copy link: the tracker']")
    page.wait_for_function("navigator.clipboard.readText().then((t) => t.startsWith('https://'))")
    link = page.evaluate("navigator.clipboard.readText()")
    said = page.inner_text(f"{QF} .queue-live")
    toast_said = page.inner_text("#room-toast .rt-text")
    opened = [o for _, o in got["open"]]
    ok = (
        got["folded"]
        and got["unsafe"] == 0
        and got["html"] == ['<script>alert("an HTML block shows as text")</script>']
        and opened == [t.lower().startswith("running now") for t, _ in got["open"]]
        and "[bad link](javascript:alert(1))" in bad
        and code.startswith("cp ~/.claude/settings.json")
        and link == "https://tracker.example.com/items/42"
        and said == "Copied"
        and toast_said == "Copied."
    )
    wall.check(ok, "the queue file is folded, renders as text only, opens Running now, and Copy copies code and links", [got, bad, code[:30], link, said])
    wall.check(len(section_gaps) >= 3 and all(g == 12 for g in section_gaps), "queue file sections have 12 px between them", section_gaps)
    wall.check(code_copy_pos == ["q-copy", "PRE", 4], "queue file code Copy sits 4 px above pre in reading and Tab order", code_copy_pos)
    page.close()

    # At 350 px, a five-column table in the Queue panel keeps whole words, scrolls in its box, shows edge shadows only on overflowing sides, and drops scroll attributes when widened
    wide_q = (
        "# Queue\n\n## Running now [run](https://example.org/r)\n\n"
        "| Pane | Work | PR | State | Next step for whoever picks this up |\n"
        "|---|---|---|:-:|--:|\n"
        "| %12 | feat/chat-tables | [#1229](https://example.org/1229) | review | read src/fleet/markdown.js and scripts/test_wall_browser.py |\n"
    )
    page = wall.browser.new_page(viewport={"width": 350, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
    page.route("**/queue-demo.md", lambda r: r.fulfill(status=200, content_type="text/markdown", body=wide_q))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=4")
    page.wait_for_selector(f"{QF} .queue-content table", state="attached")
    page.evaluate(OPEN_ALL)
    laid(page)
    narrow_q = page.evaluate("""() => {
      const w = document.querySelector('#queue-file .q-table');
      const td = w.querySelector('td');
      const cs = getComputedStyle(w);
      return {
        scrolls: w.scrollWidth > w.clientWidth + 1,
        attr: w.dataset.scrolls,
        tab: w.getAttribute('tabindex'),
        role: w.getAttribute('role'),
        wrap: getComputedStyle(td).overflowWrap,
        valign: getComputedStyle(td).verticalAlign,
        bgAttach: cs.backgroundAttachment,
        bgImg: cs.backgroundImage,
        wallBg: getComputedStyle(document.body).backgroundColor,
      };
    }""")
    # Check rendered pixel edge shadow: at scrollLeft=0 right edge is darker than left edge; scrolled to end left edge is darker than right edge
    def edge_luma(img_bytes):
        width, _, rows = png_rgb(img_bytes)
        row = rows[2]  # inside th top padding, clear of text glyphs
        def luma(c):
            return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
        return round(sum(luma(row[x]) for x in range(1, 5)) / 4, 1), round(sum(luma(row[width - 1 - x]) for x in range(1, 5)) / 4, 1)
    at_left = edge_luma(page.locator(f"{QF} .q-table").screenshot())
    page.evaluate("() => { const w = document.querySelector('#queue-file .q-table'); w.scrollLeft = w.scrollWidth; }")
    laid(page)
    at_right = edge_luma(page.locator(f"{QF} .q-table").screenshot())
    page.set_viewport_size({"width": 1200, "height": 900})
    page.wait_for_function("!document.querySelector('#queue-file .q-table').hasAttribute('tabindex')")
    wide_attrs = page.evaluate("""() => {
      const w = document.querySelector('#queue-file .q-table');
      return [w.dataset.scrolls ?? null, w.getAttribute('tabindex'), w.getAttribute('role')];
    }""")
    wall.check(
        narrow_q["scrolls"] and narrow_q["attr"] == "true" and narrow_q["tab"] == "0" and narrow_q["role"] == "region"
        and narrow_q["wrap"] == "break-word" and narrow_q["valign"] == "top"
        and "local" in narrow_q["bgAttach"] and "linear-gradient" in narrow_q["bgImg"]
        and narrow_q["wallBg"] in narrow_q["bgImg"]
        and abs(at_left[1] - at_left[0]) > 10 and abs(at_right[0] - at_right[1]) > 10
        and wide_attrs == [None, None, None],
        "queue file: wide table keeps whole words, watches resize, and shows edge shadow only on overflowing sides",
        [narrow_q, at_left, at_right, wide_attrs],
    )
    heading_link = page.locator(f"{QF} .queue-content summary .q-link")
    page.evaluate("() => navigator.clipboard.writeText('')")
    heading_link.click()
    page.wait_for_timeout(150)
    after_click = [page.evaluate("document.querySelector('#queue-file .queue-content details').open"), page.evaluate("navigator.clipboard.readText()")]
    page.evaluate("() => navigator.clipboard.writeText('')")
    heading_link.focus()
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    after_enter = [page.evaluate("document.querySelector('#queue-file .queue-content details').open"), page.evaluate("navigator.clipboard.readText()")]
    page.evaluate("() => navigator.clipboard.writeText('')")
    heading_link.focus()
    page.keyboard.press("Space")
    page.wait_for_timeout(150)
    after_space = [page.evaluate("document.querySelector('#queue-file .queue-content details').open"), page.evaluate("navigator.clipboard.readText()")]
    wall.check(
        after_click == [True, "https://example.org/r"]
        and after_enter == [True, "https://example.org/r"]
        and after_space == [True, "https://example.org/r"],
        "queue file: a link in a section heading copies without folding the section on click, Enter, or Space",
        [after_click, after_enter, after_space],
    )
    page.close()


def queue_file_copy_labels_and_failures(wall):
    """Two Copy clicks within the label's 2 s leave it reading Copy again; a
    link whose copy fails selects nothing and names the address instead; a
    code block whose copy fails is selected for Ctrl+C."""
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000}, permissions=["clipboard-read", "clipboard-write"])
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=4")
    page.wait_for_selector(f"{QF} .queue-content details", state="attached")
    page.evaluate(OPEN_ALL)
    code = page.locator(f"{QF} .q-code > .q-copy").first
    code.click()
    page.wait_for_timeout(300)
    code.click()
    page.wait_for_timeout(1900)  # past the first click's 2 s, inside the second's
    mid = code.text_content()
    page.wait_for_timeout(700)
    twice = code.text_content()
    page.close()

    both = "## Queued\n\n1. Read [the tracker](https://tracker.example.com/items/42), then run:\n   ```bash\n   cp ~/.claude/settings.json /tmp/x\n   ```\n"
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000})
    page.add_init_script("navigator.clipboard.writeText = () => Promise.reject(new DOMException('denied', 'NotAllowedError'));")
    page.route("**/queue-demo.md", lambda r: r.fulfill(status=200, content_type="text/markdown", body=both))
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=4")
    page.wait_for_selector(f"{QF} .queue-content details", state="attached")
    page.evaluate(OPEN_ALL)
    link = page.locator(f"{QF} .q-link[aria-label='Copy link: the tracker']")
    link.click()
    page.wait_for_function("document.querySelector('#queue-file .queue-live').textContent !== ''")
    failed = page.evaluate("() => ({ selected: getSelection().toString(), said: document.querySelector('#queue-file .queue-live').textContent, toast: document.querySelector('#room-toast .rt-text')?.textContent })")
    label = link.text_content()
    page.locator(f"{QF} .q-code > .q-copy").first.click()
    page.wait_for_function("getSelection().toString() !== ''")
    selected = page.evaluate("getSelection().toString()")
    ok = (
        mid == "Copied"
        and twice == "Copy"
        and failed == {"selected": "", "said": "Could not copy. The link is https://tracker.example.com/items/42", "toast": "Could not copy. The link is https://tracker.example.com/items/42"}
        and label == "the tracker"
        and selected.startswith("cp ~/.claude/settings.json")
    )
    wall.check(ok, "queue file: Copy twice keeps its label; a failed link copy selects nothing, a failed code copy selects the code", [mid, twice, failed, label, selected[:30]])
    page.close()


def queue_file_says_when_it_cannot_follow(wall):
    """A queue_subscribe the app refuses is the queue file's problem line, not a blank section."""
    fail = "(() => { const invoke = window.__TAURI__.core.invoke; window.__TAURI__.core.invoke = (cmd, args) => cmd === 'queue_subscribe' ? Promise.reject('no such command') : invoke(cmd, args); })();"
    page = open_app(wall, init=fail)
    # Folded, as it starts: a fault is one line a viewer sees without opening it.
    shown = page.evaluate("!document.querySelector('#queue-file .qf-fold').open && document.querySelector('#queue-file .list-problem').checkVisibility()")
    said = page.inner_text(f"{QF} .list-problem") if shown else None
    wall.check(said == "The queue file could not be followed: no such command", "a failed queue_subscribe shows on the queue file's problem line", said)
    page.close()


def queue_file_follows_the_app(wall):
    """In the app the queue file follows queue_subscribe: an edit repaints it
    while the sections the viewer opened stay open, a fault is one line, and
    no file yet is the empty state with its keeper named."""
    text = (ROOT / "scripts/fixtures/queue-demo.md").read_text()
    first = {"path": "C:\\Users\\you\\Desktop\\claude-queue.md", "text": text, "problem": None}
    page = open_app(wall)
    page.wait_for_function("window.__queue !== undefined")
    page.evaluate("(v) => window.__queue.onmessage(v)", first)
    page.wait_for_selector(f"{QF} .queue-content details", state="attached")
    page.evaluate("document.querySelector('#queue-file .qf-fold').open = true")
    page.click(f"{QF} summary:has-text('Queued')")
    edited = text.replace("## Queued", "## Queued\n\n1. **A new item.**\n", 1)
    page.evaluate("(v) => window.__queue.onmessage(v)", {**first, "text": edited})
    page.wait_for_function("document.querySelector('#queue-file .queue-content').textContent.includes('A new item.')")
    after = page.evaluate("""() => ({
      open: [...document.querySelectorAll('#queue-file .queue-content details')].map((d) => [d.querySelector('summary').textContent.trim().slice(0, 7), d.open]),
      path: document.querySelector('#queue-file .list-path').textContent,
    })""")
    page.evaluate("(v) => window.__queue.onmessage(v)", {"path": first["path"], "text": None, "problem": "No queue file at this path."})
    page.wait_for_function("!document.querySelector('#queue-file .list-problem').hidden")
    gone = page.evaluate("""() => ({
      problem: document.querySelector('#queue-file .list-problem').textContent,
      blocks: document.querySelector('#queue-file .queue-content').children.length,
      kept: document.querySelector('#queue-file .list-kept').hidden,
    })""")
    page.evaluate(
        "(v) => window.__queue.onmessage(v)",
        {"path": first["path"], "text": None, "problem": "No queue file at this path.", "missing": True, "kept_by": "Hermes"},
    )
    page.wait_for_function("document.querySelector('#queue-file .list-kept').textContent !== ''")
    empty = page.evaluate("""() => ({
      kept: document.querySelector('#queue-file .list-kept').textContent,
      problem: document.querySelector('#queue-file .list-problem').textContent,
      empty: document.querySelector('#queue-file .list-problem').classList.contains('empty'),
    })""")
    opened = dict(after["open"])
    ok = (
        opened.get("Queued") is True
        and opened.get("Running") is True
        and after["path"].endswith("claude-queue.md")
        and gone == {"problem": "No queue file at this path.", "blocks": 0, "kept": True}
        and empty == {"kept": "Kept by Hermes", "problem": "No queue yet. It shows here once this file is written.", "empty": True}
    )
    wall.check(ok, "queue file: an edit repaints it and keeps open sections; a fault is one line; no file yet is the empty state, with its keeper named", [after, gone, empty])
    page.close()


def theme_renames_the_queue_file_keeper(wall):
    """A keeper the hook named (its voice recorded) is named as the theme worn
    names that character; one typed with --by stays as typed. The orchestrator, by voice or by a
    typed "(orchestrator)", is whoever holds the role now (#951; the demo's Hephaestus)."""
    page = open_app(wall, 1920, 1000)
    page.wait_for_function("window.__queue !== undefined")
    for kept, voice, theme, want in (
        ("Hephaestus", "am_michael", "professions", "Kept by Foreman (orchestrator)"),
        ("Hephaestus", "am_michael", "dicebear", f"Kept by {THEMES['dicebear']['characters']['am_michael']['name']} (orchestrator)"),
        ("Athena", "bf_emma", "kourai", "Kept by Hephaestus (orchestrator)"),
        ("Heph (orchestrator)", None, "professions", "Kept by Foreman (orchestrator)"),
        ("Kallos", "af_bella", "professions", f"Kept by {THEMES['professions']['characters']['af_bella']['name']}"),
        ("Editor", None, "kourai", "Kept by Editor"),
    ):
        page.evaluate("([k, v]) => window.__queue.onmessage({path: 'C:/q.md', text: '# Q', problem: null, kept_by: k, kept_voice: v})", [kept, voice])
        page.evaluate("(t) => window.__theme.onmessage(t)", theme)
        page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate("document.querySelector('#queue-file .list-kept').textContent")
        wall.check(got == want, f"queue file keeper in {theme}: {want}", got)
    page.close()


# A drawer of the right edge: its button in the bar, its title, and its tab at the edge where it has one.
DRAWERS = (("needs", "needs-pill", "Needs you", "needs-tab"), ("ledger", "ledger-open", "Ledger", "ledger-tab"), ("work", "work-open", "Open work", None), ("whatsnew", "whatsnew-open", "What's new", None))
DRAWER_NOW = """(name) => { const d = document.getElementById(name), $ = (s) => d.querySelector(s), box = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom].map(Math.round); };
  const title = $('.side-title'), x = $('.side-close'), css = getComputedStyle(title), line = $('.side-line'), tabs = [...document.querySelectorAll('.side-tab')].filter((t) => t.checkVisibility()).map((t) => t.id);
  const bar = [...document.querySelectorAll('.bar button')].filter((b) => b.checkVisibility()).map((b) => `${b.id || b.dataset.value || b.className} ${Math.round(b.getBoundingClientRect().left)}`).join(', ');
  return { open: [...document.querySelectorAll('dialog[open]')].map((o) => o.id), mode: d.dataset.mode ?? null, modal: d.matches(':modal'), box: d.open ? box(d) : null, page: box(document.getElementById('wall')), docked: document.body.classList.contains('side-docked'),
    dim: d.matches(':modal') ? getComputedStyle(d, '::backdrop').backgroundColor : null, art: !!$('.side-art'), bar, tabs, view: document.body.dataset.view, sideways: document.documentElement.scrollWidth > innerWidth,
    head: d.open ? { title: title.textContent, look: [css.fontSize, css.fontWeight, css.fontFamily, css.color].join(' '), titles: d.querySelectorAll('.side-head h2, .side-head h1').length, line: line.textContent.trim(), under: line.getBoundingClientRect().top >= title.getBoundingClientRect().bottom - 1,
      way: x.getAttribute('aria-label'), x: [innerWidth - box(x)[2], box(x)[1] - box(d)[1], box(x)[2] - box(x)[0]].join(' '), closes: d.querySelectorAll('.side-close').length } : null,
    zoom: d.open ? Number($('.side-content').style.zoom || 1) : null, focus: document.activeElement.id }; }"""


# What stands at the right edge from top to bottom and is no drawer, shown or not, whoever put it there.
EDGE_NOW = """() => [...document.querySelectorAll('body *')].filter((e) => {
  const s = getComputedStyle(e), px = (v) => parseFloat(v);
  if (s.position !== 'fixed' || s.pointerEvents === 'none' || ['ledger', 'needs', 'whatsnew', 'work'].includes(e.id)) return false;
  if (e.checkVisibility()) { const r = e.getBoundingClientRect(); return r.right >= innerWidth - 1 && r.height >= innerHeight * 0.7 && r.left > 1; }
  const tall = (s.top !== 'auto' && s.bottom !== 'auto') || px(s.height) >= 100 && /%|vh/.test(s.height);
  return tall && s.right !== 'auto' && (s.left === 'auto' || s.marginLeft === 'auto' || (px(s.left) !== 0 && s.left !== s.right));
}).map((e) => e.id || e.className || e.tagName)"""
# How the shell itself looks in a drawer, and what stands in it: the same in all four, whatever stylesheet or script reaches it.
SHELL_NOW = """(name) => { const d = document.getElementById(name), of = (e) => [...e.children].map((c) => c.className.split(' ')[0] || c.id || c.tagName);
  const css = (sel, props) => { const s = getComputedStyle(d.querySelector(sel)); return props.map((p) => s[p]).join(' | '); }, box = ['display', 'paddingTop', 'paddingRight', 'paddingLeft', 'marginTop', 'marginRight', 'marginLeft', 'backgroundColor', 'color'], type = ['fontSize', 'fontWeight', 'fontFamily', 'lineHeight', 'letterSpacing', 'textTransform'];
  const says = (b) => (b.getAttribute('aria-label') || b.textContent || b.dataset.tip || '').trim();
  return { look: Object.fromEntries(['.side-head', '.side-words', '.side-title', '.side-line', '.side-close', '.side-body', '.side-room'].map((p) => [p, css(p, [...box, 'paddingBottom', ...(p === '.side-title' || p === '.side-line' ? type : [])])])),
    parts: [of(d).filter((c) => c.startsWith('side-')), of(d.querySelector('.side-body')), of(d.querySelector('.side-head')).filter((c) => c !== 'side-art'), of(d.querySelector('.side-words')), of(d.querySelector('.side-room'))],
    ways: [...d.querySelectorAll('button, [role=button]')].filter((b) => b.checkVisibility() && (!says(b) || /^(close|hide|dismiss|shut|×|✕)( (the |this )?(panel|drawer|list|ledger|needs you|open work|what's new))?$/i.test(says(b)) || /^(close|hide|dismiss)( panel| drawer)?$/i.test(b.dataset.tip ?? ''))).map((b) => b.className || says(b)) }; }"""


# The edge: its size (WCAG 2.2, 2.5.8 asks for 24 px both ways), how far its middle is from the drawer's side, what a press
# on it would take from the page or the drawer under it, and what it says its width is.
EDGE_AT = """(name) => { const d = document.getElementById(name), g = d.querySelector('.side-grip'), r = g.getBoundingClientRect(), b = d.querySelector('.side-expand').getBoundingClientRect(), under = new Set();
  for (let y = r.top + 2; y < Math.min(r.bottom, innerHeight); y += 6) for (let x = r.left + 1; x < r.right; x += 3)
    for (const e of document.elementsFromPoint(x, y)) { const c = e.closest('button, a[href], input, select, summary, .card, #wc-plot, [role=button], [role=menuitem]'); if (c && !c.closest('.side-edge')) under.add(c.id || c.className); }
  return { least: Math.round(Math.min(r.width, r.height, b.width, b.height)), off: Math.abs(r.left + r.width / 2 - d.getBoundingClientRect().left) <= 1, under: [...under], says: Number(g.getAttribute('aria-valuenow')), wide: Math.round(d.getBoundingClientRect().width) }; }"""


def every_drawer(wall):
    """#1072: one drawer. Every rule of the issue's table, on all four, at 1920, 1280, 960 and 450 wide: the page narrows beside
    it or is dimmed under it, one width, one text size, one header, the same ways out, one open at a time, a tab for two."""
    news = json.loads((ROOT / "scripts/fixtures/whatsnew-demo.json").read_text())
    for width in (1920, 1280, 960, 450):
        page = open_app(wall, width, 900, motion="reduce", scheme="dark")
        fed = "([v, ci]) => { window.__whatsnew.onmessage(v); window.__ci.onmessage(ci); }"
        page.evaluate(fed, [news, OPEN_WORK])
        laid(page)
        wide, covers_all = width >= 1200, width <= 600
        shown = [d for d in DRAWERS if width > 640 or d[0] != "needs"]  # Needs you is a page of the phone's there
        now = lambda name: page.evaluate(DRAWER_NOW, name)  # noqa: E731
        gone = lambda name: page.wait_for_function("(n) => !document.getElementById(n).open", arg=name)  # noqa: E731

        def ask(name, button):
            """Its button, or its line under More where the bar has no room for it."""
            if page.locator(f"#{button}").is_visible():
                page.click(f"#{button}")
            else:
                page.click("#more-open")
                page.click(f"#more-menu [data-for={button}]")
            page.wait_for_function("(n) => document.getElementById(n).open", arg=name)
            laid(page)

        looks, shells, bare = {}, {}, now("ledger")
        want_tabs = ["ledger-tab", "needs-tab"] if wide else []
        wall.check(not bare["open"] and sorted(bare["tabs"]) == want_tabs, f"at {width}: shut, {'Needs you and the Ledger leave' if wide else 'no drawer leaves'} a tab on the edge", bare["tabs"])
        for name, button, title, _ in shown:
            ask(name, button)
            st = now(name)
            head = st["head"]
            shell = page.evaluate(SHELL_NOW, name)
            shells[name] = [shell["look"], shell["parts"]]
            wall.check(shell["ways"] == ["side-close"], f"{title} at {width}: no other button says it closes it, and each says something", shell["ways"])
            looks[name] = [head["look"], head["x"], st["box"][0], st["box"][2] - st["box"][0], st["dim"]]
            wall.check(st["open"] == [name] and st["view"] == bare["view"] and not st["sideways"], f"{title} at {width}: it opens, and the view behind it stays", st)
            wall.check(head["title"] == title and head["titles"] == 1 and head["closes"] == 1 and head["way"] == "Close" and head["line"] and head["under"] and st["art"] == (name == "whatsnew"),
                       f"{title} at {width}: one title, one plain line under it, one ×, and a character in What's new alone", st)
            if wide:
                wall.check(st["mode"] == "docked" and not st["modal"] and st["docked"] and st["tabs"] == [] and st["page"][2] <= st["box"][0] and st["box"][2] == width and st["bar"] == bare["bar"],
                           f"{title} at {width}: the page narrows beside it, no tab shows, and nothing in the bar moves", [st, bare["bar"]])
            else:
                wall.check(st["mode"] == "modal" and st["modal"] and not st["docked"] and st["page"] == bare["page"] and st["dim"] == "rgba(0, 0, 0, 0.6)" and st["box"][2] - st["box"][0] == min(600, width),
                           f"{title} at {width}: it covers the page, which is dimmed and keeps its place", [st, bare["page"]])
            if wide:
                edge = [page.evaluate(EDGE_AT, name)]
                page.focus(f"#{name} .side-grip")
                page.keyboard.press("ArrowLeft")
                edge.append(page.evaluate(EDGE_AT, name))
                page.keyboard.press("ArrowRight")
                edge.append(page.evaluate(EDGE_AT, name))
                wall.check(all(e["least"] >= 24 and e["off"] and e["under"] == [] and e["says"] == e["wide"] for e in edge) and [e["wide"] - edge[0]["wide"] for e in edge] == [0, 16, 0],
                           f"{title} at {width}: the edge is 24 px wide over nothing to press, its arrow keys move it, and it says the width it has", edge)
                # With the focus in the page Escape is the page's: a drawer beside it stays, but Needs you, which is one of the page's views too.
                page.focus("#new-session")
                page.keyboard.press("Escape")
                laid(page)
                left = now(name)["open"]
                wall.check(left == ([] if name == "needs" else [name]), f"{title} at {width}: Escape in the page {'leaves the view' if name == 'needs' else 'leaves the drawer open'}", left)
                if not left:
                    ask(name, button)
                page.focus(f"#{name} .side-title")
            if width == 1280:
                # The window narrows and widens with it open: over the page and beside it again, the focus where it was, or on the title where the page can no longer hold it.
                forms = []
                for at in ("#new-session", f"#{name} .side-close"):
                    page.focus(at)
                    for to in (960, 1280):
                        page.set_viewport_size({"width": to, "height": 900})
                        page.wait_for_function("([n, m]) => document.getElementById(n).dataset.mode === m", arg=[name, "modal" if to == 960 else "docked"])
                        laid(page)
                        forms.append([now(name)["open"], page.evaluate("document.activeElement.id || document.activeElement.className")])
                wall.check(forms == [[[name], f"{name}-title"]] * 2 + [[[name], "side-close"]] * 2, f"{title}: a window that narrows and widens keeps it open and the focus with it", forms)
            if width == 450:
                page.set_viewport_size({"width": 320, "height": 700})
                laid(page)
                over = page.evaluate("(n) => { const b = document.querySelector(`#${n} .side-body`); return [document.documentElement.scrollWidth - innerWidth, b.scrollWidth - b.clientWidth, Math.round(b.getBoundingClientRect().width)]; }", name)
                wall.check(over[:2] == [0, 0] and over[2] == 320, f"{title} at 320: nothing scrolls sideways", over)
                page.set_viewport_size({"width": 450, "height": 900})
                laid(page)
            back = {button, "more-open"}
            page.keyboard.press("Escape")
            gone(name)
            by_key = now(name)["focus"]
            ask(name, button)
            page.click(f"#{name} .side-close")
            gone(name)
            by_x = now(name)["focus"]
            wall.check(by_key in back and by_x in back, f"{title} at {width}: Escape and × shut it, and the focus goes back to its button", [by_key, by_x])
            if not covers_all:
                ask(name, button)
                box = page.locator(f"#{button}").bounding_box()
                if box["x"] + box["width"] < st["box"][0] or wide:  # a drawer over the page may lie over its own button
                    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                    gone(name)
                    ask(name, button)
                # Settings gives it back as it was, scrolled to its foot too.
                foot = """(n) => { const b = document.querySelector(`#${n} .side-body`); b.scrollTop = 99999; return [b.scrollTop, Boolean(document.getElementById(n).open)]; }"""
                page.add_style_tag(content=".side-room { min-height: 1600px; }")
                was = page.evaluate(foot, name)
                page.evaluate("location.hash = 'settings'")
                page.wait_for_function("(n) => !document.getElementById('settings').hidden && !document.getElementById(n).open", arg=name)
                page.keyboard.press("Escape")
                page.wait_for_function("(n) => document.getElementById(n).open", arg=name)
                laid(page)
                kept = page.evaluate("(n) => [document.querySelector(`#${n} .side-body`).scrollTop, document.getElementById(n).open]", name)
                wall.check(was[0] > 500 and kept == was, f"{title} at {width}: Settings gives it back, scrolled as it was", [was, kept])
                page.mouse.click(st["box"][0] - (10 if wide else 4), 60)  # the end of the bar's lower edge, clear of its buttons and the cards; where it lies over the page, right beside it
                laid(page)
                still = now(name)["open"]
                wall.check(still == ([name] if wide else []), f"{title} at {width}: its button shuts it, and a click outside {'leaves it' if wide else 'does too'}", still)
                if wide:
                    page.click(f"#{name} .side-close")
                    gone(name)
        wall.check(len({json.dumps(v) for v in looks.values()}) == 1, f"at {width}: every drawer has the same title, ×, place and width", looks)
        differ = {part: {n: s[0][part] for n, s in shells.items()} for part in shells["ledger"][0] if len({s[0][part] for s in shells.values()}) > 1}
        parts = {json.dumps(s[1]) for s in shells.values()}
        wall.check(not differ and parts == {json.dumps([["side-edge", "side-body", "side-live"], ["side-head", "side-room"], ["side-words", "side-close"], ["side-title", "side-line"], ["side-content"]])},
                   f"at {width}: the header and the frame hold the same parts in every drawer, and look the same", [differ, sorted(parts)])
        beside = page.evaluate(EDGE_NOW)
        wall.check(beside == [], f"at {width}: nothing but the drawers stands at the right edge from top to bottom", beside)

        # One text size, whichever drawer it is set in.
        name, button, *_ = shown[0]
        ask(name, button)
        page.keyboard.press("Control+=")
        sizes = {name: now(name)["zoom"]}
        page.click(f"#{name} .side-close")
        for name, button, *_ in shown[1:]:
            ask(name, button)
            sizes[name] = now(name)["zoom"]
            page.click(f"#{name} .side-close")
        if wide:
            # Today's streams end where the edge begins, and a press on the edge that goes nowhere moves nothing.
            ask("ledger", "ledger-open")
            page.click("#day-pill")
            page.wait_for_function("document.getElementById('wc-plot').checkVisibility() && document.getElementById('wc-plot').getBoundingClientRect().width > 0")
            laid(page)
            today = page.evaluate(EDGE_AT, "ledger")
            box = now("ledger")["box"]
            for beside in (-9, 9):
                page.mouse.click(box[0] + beside, 450)
                laid(page)
            wall.check(today["under"] == [] and today["least"] >= 24 and now("ledger")["box"] == box, f"at {width}: beside Today's streams the edge is over nothing to press, and a click on it changes no width", [today, box, now("ledger")["box"]])
            page.click("#agents-pill")
            page.click("#ledger .side-close")
        wall.check(set(sizes.values()) == {1.1}, f"at {width}: Ctrl + in one drawer is every drawer's text", sizes)

        if wide:
            # One takes the other's place; the edge dragged on one is every one's width; full by drag and by button; its tab.
            held, widths = [], {}
            for name, button, *_ in shown:
                ask(name, button)
                held.append(now(name)["open"])
            wall.check(held == [[d[0]] for d in shown], f"at {width}: opening one replaces the other", held)
            for at, (name, button, title, tab) in enumerate(shown):
                if not page.evaluate("(n) => document.getElementById(n).open", name):
                    ask(name, button)
                before = now(name)["box"]
                to = width - 360 - 40 * at
                drag(page, (before[0], 450), to)
                page.mouse.up()
                laid(page)
                other = shown[(at + 1) % len(shown)]
                ask(other[0], other[1])
                widths[name] = [now(other[0])["box"][0], to]
                ask(name, button)
                drag(page, (now(name)["box"][0], 450), 60)
                page.mouse.up()
                laid(page)
                full = [now(name)["mode"], *now(name)["box"][::2]]
                page.keyboard.press("Escape")
                laid(page)
                # The expand button: out of sight until the pointer or the keyboard is at the edge.
                sight = "(n) => getComputedStyle(document.querySelector(`#${n} .side-expand`)).opacity"
                page.mouse.move(200, 880)
                page.focus(f"#{name} .side-close")
                seen = [page.evaluate(sight, name)]
                page.focus(f"#{name} .side-grip")
                seen.append(page.evaluate(sight, name))
                page.keyboard.press("Tab")
                seen += [page.evaluate(sight, name), page.evaluate("document.activeElement.className")]
                page.focus(f"#{name} .side-close")
                page.mouse.move(now(name)["box"][0] + 2, 300)
                seen.append(page.evaluate(sight, name))
                wall.check(seen == ["0", "1", "1", "side-expand", "1"], f"{title} at {width}: the edge shows its expand button to the pointer and to the keyboard, and only then", seen)
                page.click(f"#{name} .side-expand")
                laid(page)
                full += [now(name)["mode"], *now(name)["box"][::2]]
                page.click(f"#{name} .side-expand")
                laid(page)
                wall.check(full == ["full", 0, width, "full", 0, width] and now(name)["mode"] == "docked", f"{title} at {width}: a drag to the far left fills the window, and so does the button at its edge", full)
            wall.check(all(abs(got - to) <= 2 for got, to in widths.values()), f"at {width}: the edge dragged on one drawer is the next one's width", widths)
            for name, _, title, tab in shown:
                if tab:
                    page.keyboard.press("Escape")
                    for d in now(name)["open"]:
                        page.click(f"#{d} .side-close")
                    page.click(f"#{tab}")
                    laid(page)
                    wall.check(now(name)["open"] == [name], f"{title} at {width}: its tab opens it", now(name)["open"])
        # A restart: as it was left where it docks; over the page it would hide the wall, so it waits.
        if width in (1280, 960):
            for name, button, title, _ in shown:
                for left in ("open", "shut"):
                    if (name in now(name)["open"]) != (left == "open"):
                        if left == "shut":
                            page.click(f"#{name} .side-close")
                        else:
                            ask(name, button)
                    page.reload()
                    painted(page, "document.querySelectorAll('#wall > .card').length > 0")
                    page.evaluate(fed, [news, OPEN_WORK])
                    laid(page)
                    got = now(name)["open"]
                    if wide:
                        wall.check(got == ([name] if left == "open" else []), f"{title} at {width}: left {left}, it is {left} after a restart", got)
                    elif left == "open":
                        wall.check(got == [], f"{title} at {width}: over the page it does not open by itself after a restart", got)
        page.close()
    # The phone wall in a window wide enough to dock What's new, a tablet's: its streams leave the edge its gap too.
    page = wall.browser.new_page(viewport={"width": 1366, "height": 1024}, reduced_motion="reduce")
    watch(page)
    as_served(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=16&perf")
    painted(page, "document.querySelectorAll('#wall > .card').length === 16")
    page.click("#day-pill")
    day_drawn(page)
    page.evaluate("document.getElementById('whatsnew-past').click()")  # its mark there waits for something new
    page.wait_for_function("document.getElementById('whatsnew').dataset.mode === 'docked'")
    laid(page)
    edge = page.evaluate(EDGE_AT, "whatsnew")
    wall.check(edge["off"] and edge["under"] == [], "on the phone wall at 1366 the edge is over nothing of Today's streams", edge)
    page.close()


def amber_door_sidepanel(wall):
    """Amber Door (#600) shares sidepanel.js with the Ledger: docked push at
    1920, Auto density re-measures, double-click resets width, a dialog over the page at 945."""
    page = wall.open(1920, 1000, 12, query="&layout=E")
    before = page.evaluate(STATE)
    page.click("#needs-tab")
    page.wait_for_function("document.getElementById('wall').dataset.density === 'compact'")  # Auto looks once the drawer has slid in
    page.wait_for_timeout(SETTLE_MS)
    docked = page.evaluate(STATE)
    wall.check(
        before["density"] == "comfortable"
        and docked["density"] == "compact"
        and not docked["scrolls"]
        and page.evaluate("document.body.classList.contains('side-docked')"),
        "Amber Door docked narrows the wall so Auto re-measures to compact without scrolling",
        [before, docked],
    )
    drag(page, browser_suite.grip(page, "needs"), 1920 - 660, steps=15)
    page.mouse.up()
    page.wait_for_timeout(SETTLE_MS)
    widened = page.evaluate("localStorage.getItem('klepsydra.side.width')")
    page.mouse.dblclick(*browser_suite.grip(page, "needs"))
    page.wait_for_timeout(SETTLE_MS)
    reset = page.evaluate("localStorage.getItem('klepsydra.side.width')")
    wall.check(abs(int(widened or 0) - 660) <= 2 and reset == "480", "Amber Door drag resizes and double-click resets width", [widened, reset])
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    esc = page.evaluate("({ view: document.body.dataset.view, active: document.activeElement?.id })")
    wall.check(esc["view"] == "agents" and esc["active"] == "needs-pill", "Amber Door Escape shuts and returns focus to the pill", esc)
    page.close()

    narrow = wall.open(945, 1000, 8, query="&layout=E")
    narrow.click("#needs-pill")
    narrow.wait_for_timeout(SETTLE_MS)
    ov = narrow.evaluate("({ mode: document.getElementById('needs').dataset.mode, docked: document.body.classList.contains('side-docked'), grip: document.querySelector('#needs .side-grip').checkVisibility() })")
    wall.check(ov["mode"] == "modal" and not ov["docked"] and not ov["grip"], "Amber Door at 945 lies over the page without pushing it, with nothing to drag", ov)
    narrow.close()


# The settings page's commands, each answering what the app would; set_ping
# and set_phone_wall cannot start (its port is taken: on, with the reason), set_autostart comes
# back held, so a row that shows its ask instead of the answer fails.
SETTINGS_ANSWERS = """
window.__answers = {
  get_layout: false, set_layout_mode: (a) => a.compact,
  get_ping: false, set_ping: () => false,
  get_phone_wall: () => window.__phone ?? { on: false, running: false, why: null },
  set_phone_wall: ({ on }) => (window.__phone = { on, running: false, why: on ? 'Not running: busy.' : null }),
  get_autostart: { on: false, held: false, label: 'Start with Windows' },
  set_autostart: () => ({ on: false, held: true, label: 'Start with Windows' }),
  get_voices_mode: { tick: null, says: 'keryx now: on for 1 other session only; saved: Orchestrator only' },
  set_voices_mode: (a) => ({ tick: a.mode, says: '' }),
  get_fleet_files: { queue: '/fleet/queue.md', needs: '/fleet/needs-you.md' },
  choose_queue_file: () => ({ queue: '/picked/queue.md', needs: '/picked/needs-you.md' }),
  choose_needs_file: () => Promise.reject('needs-you.md was not saved: denied'),
  get_launch_folder: '~/projects',
  set_launch_folder: (a) => (a.folder.startsWith('nope') ? Promise.reject('no folder nope') : a.folder.replace(/\\/+$/, '')),
  set_meter_shown: (a) => a.on,
  get_character_motion: true, set_character_motion: null,
};
"""

SETTINGS_STATE = """() => {
  const s = document.getElementById('settings');
  const box = (el) => el.getBoundingClientRect();
  const tog = (id) => s.querySelector(`#row-${id} .tog`);
  const knob = (id) => getComputedStyle(tog(id).querySelector('i')).backgroundColor;
  return {
    open: !s.hidden && document.getElementById('main').hidden && document.querySelector('.bar').hidden,
    rows: [...s.querySelectorAll('.settings-row')].filter((r) => !r.hidden).map((r) => r.dataset.rowId),
    nav: [...s.querySelectorAll('.nav-item')].filter((a) => !a.hidden).length,
    bg: getComputedStyle(document.body).backgroundColor,
    text: getComputedStyle(s.querySelector('h1')).color,
    knobOff: knob('ping'),
    fillOff: getComputedStyle(tog('ping')).backgroundColor,
    wide: document.documentElement.scrollWidth > innerWidth,
    tabs: ['ledger-tab', 'needs-tab', 'needs', 'needs-room'].filter((id) => document.getElementById(id).checkVisibility()),
    voices: s.querySelector('#row-voices_mode [aria-checked="true"]')?.dataset.value ?? null,
    voicesNote: s.querySelector('#note-voices_mode').textContent,
    autostart: s.querySelector('#label-autostart').textContent,
    queue: s.querySelector('#row-queue_file .path-val').textContent,
    focused: document.activeElement?.id,
  };
}"""

TRANSPARENT = "rgba(0, 0, 0, 0)"


def open_settings(wall, width=1920, height=1000, scheme="light", init="", path="src/wall.html", **kw):
    """The wall with the settings commands answering, on its settings page."""
    page = open_app(wall, width, height, scheme=scheme, init=SETTINGS_ANSWERS + init, path=path, **kw)
    if not path.endswith("#settings"):
        page.click("#settings-open")
    page.wait_for_selector("#settings:not([hidden]) #row-ping:not([hidden])")
    page.wait_for_timeout(SETTLE_MS)
    return page


SETTINGS_ROWS = 21  # on Windows; Ping has no row elsewhere


def settings_view(wall):
    """The settings page (#384) at 1920 and 390 in each colour
    scheme, emulated for real: it stands in the wall's place with every row
    and section, the toggles' knob and fill drawn from defined tokens (none
    transparent), the Ledger and Needs you tabs behind it, no sideways scroll.
    Search filters by label and description; '/' focuses it, Escape clears
    it, then goes back. $KLEPSYDRA_SETTINGS_SHOTS names a folder for a
    screenshot of each."""
    seen = {}
    for width, height in ((1920, 1000), (390, 844)):
        for scheme in ("dark", "light"):
            page = open_settings(wall, width, height, scheme=scheme)
            st = page.evaluate(SETTINGS_STATE)
            tag = f"{width} {scheme}"
            seen[(width, scheme)] = st
            wall.check(st["open"] and len(st["rows"]) == SETTINGS_ROWS and st["nav"] == 7, f"{tag}: the page stands in the wall's place with {SETTINGS_ROWS} rows in 7 sections", st)
            wall.check(TRANSPARENT not in (st["knobOff"], st["fillOff"]), f"{tag}: an off toggle's knob and track are drawn", [st["knobOff"], st["fillOff"]])
            # Measured with the pointer still over it: wall.css's button:hover must not hide the new state.
            page.click("#row-compact .tog")
            # Its transitions finish first: a loaded machine runs them slower than the clock.
            page.wait_for_function("document.querySelector('#row-compact .tog').getAttribute('aria-checked') === 'true'")
            page.evaluate("() => { getComputedStyle(document.querySelector('#row-compact .tog i')).transform; return Promise.all(document.getAnimations().map((a) => a.finished.catch(() => {}))); }")
            on = page.evaluate("""() => { const t = document.querySelector('#row-compact .tog');
              return { checked: t.getAttribute('aria-checked'), knob: getComputedStyle(t.querySelector('i')).backgroundColor, fill: getComputedStyle(t).backgroundColor }; }""")
            wall.check(
                on["checked"] == "true" and TRANSPARENT not in (on["knob"], on["fill"]) and on["fill"] == st["text"],
                f"{tag}: an on toggle reads as on under the pointer (track in the text colour, knob drawn)",
                on,
            )
            wall.check(not st["wide"] and st["tabs"] == [], f"{tag}: no sideways scroll; the Ledger and Needs you tabs wait behind the page", [st["wide"], st["tabs"]])
            shots = os.environ.get("KLEPSYDRA_SETTINGS_SHOTS")
            if shots:
                page.evaluate("scrollTo(0, 0)")
                page.screenshot(path=str(pathlib.Path(shots) / f"klepsydra-384-settings-{width}-{scheme}.png"))
            if width == 1920 and scheme == "dark":
                page.fill("#settings-search-input", "PING")
                page.wait_for_timeout(50)
                found = page.evaluate(SETTINGS_STATE)["rows"]
                wall.check(found == ["ping"], "search finds Ping by its label, ignoring case", found)
                page.fill("#settings-search-input", "tailscale")
                page.wait_for_timeout(50)
                found = page.evaluate(SETTINGS_STATE)["rows"]
                wall.check(found == ["phone_wall"], "and the Phone wall by its description", found)
                page.keyboard.press("Escape")
                page.wait_for_timeout(50)
                after = page.evaluate(SETTINGS_STATE)
                wall.check(len(after["rows"]) == SETTINGS_ROWS and after["open"], "Escape in the search clears it and stays on the page", [len(after["rows"]), after["open"]])
                page.focus("#row-new_session_default select")
                page.keyboard.press("Escape")
                page.wait_for_timeout(50)
                wall.check(page.evaluate(SETTINGS_STATE)["open"], "Escape on a select stays on the page", True)
                page.focus("#settings-back")
                page.keyboard.press("/")
                wall.check(page.evaluate("document.activeElement.id") == "settings-search-input", "'/' focuses the search", page.evaluate("document.activeElement.id"))
                page.focus("#settings-back")
                page.keyboard.press("Escape")
                page.wait_for_timeout(50)
                back = page.evaluate("() => ({ settings: !document.getElementById('settings').hidden, main: !document.getElementById('main').hidden, hash: location.hash })")
                wall.check(back == {"settings": False, "main": True, "hash": ""}, "Escape elsewhere goes back to the wall and clears #settings", back)
            page.close()
    for width in (1920, 390):
        dark, light = seen[(width, "dark")], seen[(width, "light")]
        wall.check(dark["bg"] != light["bg"] and dark["text"] != light["text"], f"{width}: the dark and light schemes really differ", [dark["bg"], light["bg"]])


def settings_rows_show_answers(wall):
    """Each row the app answers sends its command once and shows the answer:
    a refused Ping stays off, a busy-port Phone wall is on with why, autostart
    comes back held and greys out, Voices shows keryx's live state (no mode
    when none matches) with its line, the queue file shows the path the
    picker returned at once, and a refusal leaves the path and says why.
    Off Windows the app refuses Ping, and its row goes."""
    page = open_settings(wall)
    st = page.evaluate(SETTINGS_STATE)
    wall.check(
        st["voices"] is None and st["voicesNote"].startswith("keryx now: on for 1 other session") and st["autostart"] == "Start with Windows" and st["queue"] == "/fleet/queue.md",
        "the rows read the app's answers: keryx's live state, the system's name for autostart, the queue path",
        st,
    )
    reads = page.evaluate("window.__calls.filter(([c]) => c === 'get_fleet_files').length")
    wall.check(reads == 1, "the two file rows share one read", reads)

    def click(selector):
        page.evaluate("window.__calls = []")
        # Forced: a held switch is aria-disabled on purpose, and must send nothing when clicked.
        page.click(selector, force=True)
        page.wait_for_timeout(100)
        return page.evaluate("window.__calls.filter(([c]) => !['plugin:log|log'].includes(c))")

    for row, cmd, args, shown, note in (
        ("compact", "set_layout_mode", {"compact": True}, "true", ""),
        ("ping", "set_ping", {"on": True}, "false", "Not changed: the app kept it off."),
        ("phone_wall", "set_phone_wall", {"on": True}, "true", "Not running: busy."),
        ("autostart", "set_autostart", {"enabled": True}, "false", "Held as it is: KLEPSYDRA_NO_AUTOSTART is set."),
    ):
        sent = click(f"#row-{row} .tog")
        got = page.evaluate(f"() => [document.querySelector('#row-{row} .tog').getAttribute('aria-checked'), document.getElementById('note-{row}').textContent]")
        wall.check(sent == [[cmd, args]] and got == [shown, note], f"{row}: sends {cmd} once and shows its answer", [sent, got])
    held = page.evaluate("document.querySelector('#row-autostart .tog').getAttribute('aria-disabled')")
    sent = click("#row-autostart .tog")
    wall.check(held == "true" and sent == [], "a held autostart greys out and sends nothing", [held, sent])

    sent = click("#row-voices_mode [data-value='everyone']")
    got = page.evaluate("() => [document.querySelector('#row-voices_mode [aria-checked=\"true\"]')?.dataset.value, document.getElementById('note-voices_mode').textContent]")
    wall.check(sent == [["set_voices_mode", {"mode": "everyone"}]] and got == ["everyone", ""], "Voices sends the mode and shows the one saved", [sent, got])
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(100)
    got = page.evaluate("() => [document.activeElement.dataset.value, document.activeElement.getAttribute('aria-checked'), [...document.querySelectorAll('#row-voices_mode [role=radio]')].map((b) => b.tabIndex)]")
    wall.check(got == ["off", "true", [-1, -1, 0]], "arrow keys move and choose within the group, one tab stop", got)

    sent = click("#row-queue_file .btn-action")
    got = page.evaluate("() => [...document.querySelectorAll('#settings .path-val')].map((p) => p.textContent)")
    wall.check(
        sent == [["choose_queue_file", None]] and got == ["/picked/queue.md", "/picked/needs-you.md"],
        "the file rows show both paths the picker's answer holds, at once (Needs you moves beside a new queue file)",
        [sent, got],
    )
    sent = click("#row-needs_file .btn-action")
    got = page.evaluate("() => [document.querySelector('#row-needs_file .path-val').textContent, document.getElementById('note-needs_file').textContent]")
    wall.check(got == ["/picked/needs-you.md", "Not changed: needs-you.md was not saved: denied"], "a refused pick keeps the path and says why", got)

    # A slow app: arrow keys held over Voices send the first mode and the last, not one a step.
    page.evaluate("""() => { window.__answers.set_voices_mode = (a) => new Promise((r) => setTimeout(() => r({ tick: a.mode, says: '' }), 300)); window.__calls = []; }""")
    page.focus("#row-voices_mode [aria-checked='true']")
    for key in ("ArrowLeft", "ArrowLeft", "ArrowRight", "ArrowLeft", "End"):
        page.keyboard.press(key)
    page.wait_for_timeout(900)
    sent = page.evaluate("window.__calls.filter(([c]) => c === 'set_voices_mode').map(([, a]) => a.mode)")
    got = page.evaluate("document.querySelector('#row-voices_mode [aria-checked=\"true\"]').dataset.value")
    wall.check(len(sent) == 2 and sent[-1] == "off" and got == "off", "a held key over Voices runs fleet voices twice at most, ending on the last mode", [sent, got])
    page.close()

    page = open_app(
        wall,
        init=SETTINGS_ANSWERS
        + """window.__answers.get_ping = () => Promise.reject('Ping plays on Windows only.');
        window.__answers.get_autostart = { on: true, held: false, label: 'Start at login' };""",
        path="src/wall.html#settings",
    )
    page.wait_for_selector("#settings:not([hidden]) #row-phone_wall:not([hidden])")
    page.wait_for_timeout(SETTLE_MS)
    st = page.evaluate(SETTINGS_STATE)
    wall.check(
        "ping" not in st["rows"] and len(st["rows"]) == SETTINGS_ROWS - 1 and st["autostart"] == "Start at login",
        "off Windows: no Ping row, and autostart is 'Start at login'",
        st["rows"],
    )
    page.close()


def settings_bound_controls(wall):
    """A row for a control the wall already has runs that control's own
    function: the density, the layout and the meter follow a change made
    elsewhere; Characters goes through its guards (worn before saved, saved once after a held arrow key,
    never a theme that failed to load); New session lists the engines the
    button does, by their real ids, and a choice moves the button."""
    init = "window.__engines = { claude: ['personal', 'rit'], agy: false, copilot: true }; window.__nsprefs = { default: 'claude:rit', last: null };"
    page = open_settings(wall, init=init)

    def calls(c):
        return page.evaluate(f"window.__calls.filter(([x]) => x === '{c}')")

    page.click("#row-card_density [data-value='compact']")
    page.wait_for_timeout(100)
    got = page.evaluate("() => [document.querySelector('#row-card_density [aria-checked=true]').dataset.value, document.querySelector('.set-stage').dataset.density]")
    wall.check(calls("set_wall_density")[-1:] == [["set_wall_density", {"density": "compact"}]] and got == ["compact", "compact"], "the density from the page is saved, checked and shown in the preview", got)

    page.evaluate("window.__calls = []")
    page.click("#row-character_theme [data-value=professions]")
    page.wait_for_timeout(1000)
    got = page.evaluate("() => [document.documentElement.dataset.theme, document.querySelector('#row-character_theme [aria-checked=true]').dataset.value]")
    wall.check(calls("set_theme") == [["set_theme", {"theme": "professions"}]] and got == ["professions", "professions"], "a theme from the page is worn, checked on its row, then saved once", got)
    page.evaluate("window.__calls = []")
    page.focus("#row-character_theme [aria-checked='true']")
    for key in ("ArrowUp", "ArrowDown", "ArrowUp", "ArrowDown", "ArrowDown"):
        page.keyboard.press(key)
    page.wait_for_timeout(1200)
    saved = calls("set_theme")
    wall.check(len(saved) == 1 and saved[0][1]["theme"] == page.evaluate("document.documentElement.dataset.theme"), "a held arrow key saves once, where the row rests", saved)
    # A theme whose file will not load (a fresh page, so no step above loaded it).
    failing = open_settings(wall, init=init, before=lambda p: p.route("**/fleet/themes/dicebear.json*", lambda r: r.abort()))
    worn = failing.evaluate("document.documentElement.dataset.theme")
    failing.evaluate("window.__calls = []")
    failing.click("#row-character_theme [data-value=dicebear]")
    failing.wait_for_timeout(1200)
    got = failing.evaluate("() => [document.querySelector('#row-character_theme [aria-checked=true]').dataset.value, document.getElementById('note-character_theme').textContent, window.__calls.filter(([c]) => c === 'set_theme')]")
    wall.check(got[2] == [] and got[0] == worn and got[1].startswith("Not switched"), "a theme that failed to load is never saved; the row goes back and says why", got)
    failing.close()

    opts = page.evaluate("[...document.querySelectorAll('#row-new_session_default option')].map((o) => o.value)")
    shown = page.evaluate("document.querySelector('#row-new_session_default select').value")
    wall.check(opts == ["", "claude:personal", "claude:rit", "copilot"] and shown == "claude:rit", "New session lists + New session's engines by real id, the saved one shown", [opts, shown])
    page.select_option("#row-new_session_default select", "copilot")
    page.wait_for_timeout(150)
    got = page.evaluate("document.querySelector('#new-session .new-label').textContent")
    wall.check(calls("set_new_session_default")[-1:] == [["set_new_session_default", {"id": "copilot"}]] and got.startswith("New Copilot"), "a choice saves the real id and moves the + New session button", got)
    page.select_option("#row-new_session_default select", "")
    page.wait_for_timeout(150)
    wall.check(calls("set_new_session_default")[-1:] == [["set_new_session_default", {"id": None}]], "Last used saves no default", calls("set_new_session_default")[-1:])

    page.click("#settings-back")
    page.wait_for_timeout(100)
    page.evaluate("location.hash = '#settings'")
    page.wait_for_timeout(SETTLE_MS)
    # The tray hides the meter while the page is open: the row and the preview follow.
    page.evaluate("window.__meter.onmessage(false)")
    page.wait_for_timeout(50)
    got = page.evaluate("[document.querySelector('#row-meter_shown .tog').getAttribute('aria-checked'), document.querySelector('.set-stage').dataset.meter]")
    page.click("#row-meter_shown .tog")
    page.wait_for_timeout(100)
    back = page.evaluate("[document.querySelector('#row-meter_shown .tog').getAttribute('aria-checked'), document.querySelector('.set-stage').dataset.meter]")
    wall.check(got == ["false", "off"] and back == ["true", "on"] and calls("set_meter_shown") == [["set_meter_shown", {"on": True}]], "the meter hidden from the tray shows as hidden, and the switch brings it back", [got, back])
    page.click("#row-needs_layout [data-value=D]")
    page.wait_for_timeout(100)
    got = page.evaluate("[document.querySelector('#row-needs_layout [aria-checked=true]').dataset.value, document.querySelector('.set-stage').dataset.layout]")
    wall.check(calls("set_needs_layout") == [["set_needs_layout", {"layout": "D"}]] and got == ["D", "D"], "a layout from the page is saved once, checked and shown in the preview", [calls("set_needs_layout"), got])
    page.close()

    # A saved default that cannot start now (agy not installed) stays listed, with what starts instead.
    page = open_settings(wall, init="window.__engines = { claude: ['personal'], agy: false, copilot: false }; window.__nsprefs = { default: 'agy', last: null };")
    got = page.evaluate("""() => [[...document.querySelectorAll('#row-new_session_default option')].map((o) => o.value),
      document.querySelector('#row-new_session_default select').value, document.getElementById('note-new_session_default').textContent]""")
    wall.check(
        got[0] == ["", "claude:personal", "agy"] and got[1] == "agy" and got[2] == "Antigravity cannot start now, so + New session starts Claude.",
        "only engines that can start are offered; a saved one that cannot is shown with what starts instead",
        got,
    )
    page.close()


def settings_preview_after_click(wall):
    """The preview plays the row under the pointer again right after a click
    (#997): the click leaves the focus on the option, and that focus must not
    hold the effect once the pointer goes. The focus of a keyboard still
    lights its row, with no pointer on any."""
    page = open_settings(wall)
    state = """() => ({ door: document.querySelector('.set-stage .st-needs').classList.contains('lit'),
      row: getComputedStyle(document.querySelector('#row-needs_layout')).backgroundColor,
      held: document.querySelector('#row-needs_layout').contains(document.activeElement) })"""

    def seen(lit):
        """The state once door and fill (which fades) both read `lit`, or as it is after 3 s."""
        try:
            page.wait_for_function(f"(lit) => {{ const s = ({state})(); return s.door === lit && (s.row !== '{TRANSPARENT}') === lit && !document.querySelector('#row-needs_layout').getAnimations().length; }}", arg=lit, timeout=3000)
        except PlaywrightTimeout:
            pass
        return page.evaluate(state)

    def away():
        page.hover("#sec-characters h2, #sec-characters .settings-head")

    page.locator("#row-needs_layout").scroll_into_view_if_needed()
    away()
    before = seen(False)
    page.click("#row-needs_layout [data-value=E]")
    clicked = seen(True)
    away()
    left = seen(False)
    wall.check(not before["door"] and clicked["door"] and clicked["held"], "a click on Amber Door opens it in the preview and keeps the focus", [before, clicked])
    wall.check(left["held"] and not left["door"] and left["row"] == before["row"], "the pointer leaves after the click: the door shuts and the row's fill goes, the focus still there", [before, left])
    page.hover("#row-needs_layout [data-value=B]")
    again = seen(True)
    away()
    gone = seen(False)
    wall.check(again["door"] and not gone["door"] and again["row"] != before["row"] and gone["row"] == before["row"], "the next hover opens it again with no click elsewhere", [again, gone])
    page.keyboard.press("ArrowLeft")
    keys = seen(True)
    wall.check(keys["held"] and keys["door"] and keys["row"] != before["row"], "an arrow key lights the row the focus is in, with the pointer elsewhere", keys)

    # A control that keeps the focus on itself when a key is pressed, and the two
    # a browser gives `:focus-visible` to after a mouse click.
    def lit(row, part, want):
        """Whether `part` and the fill of `row` read `want`, waited for up to 3 s; then what they read."""
        read = f"""() => {{ const r = document.querySelector('#row-{row}');
          return [document.querySelector('.set-stage [data-part~={part}]').classList.contains('lit'), getComputedStyle(r).backgroundColor !== '{TRANSPARENT}', r.contains(document.activeElement)]; }}"""
        try:
            page.wait_for_function(f"(want) => {{ const s = ({read})(); return s[0] === want && s[1] === want; }}", arg=want, timeout=3000)
        except PlaywrightTimeout:
            pass
        return page.evaluate(read)

    for row, control, part, key in (
        ("gauge_opacity", "input", "meter", "ArrowRight"),
        ("compact", "[role=switch]", "meter", "Space"),
        ("new_session_default", "select", "new", "ArrowDown"),
        ("launch_folder", "input", "new", "a"),
    ):
        page.click(f"#row-{row} {control}")
        on = lit(row, part, True)
        if control == "select":
            page.keyboard.press("Escape")  # shuts its list, which would hold the pointer
            page.mouse.down()  # the last thing used is the mouse again
            page.mouse.up()
        away()
        off = lit(row, part, False)
        page.keyboard.press(key)
        back = lit(row, part, True)
        wall.check([on, off, back] == [[True, True, True], [False, False, True], [True, True, True]], f"{row}: lit under the pointer, dark once it leaves after a click, lit by the next key", [on, off, back])
    page.click("#row-needs_layout [data-value=E]")
    away()
    seen(False)
    page.keyboard.press("Shift")
    page.wait_for_timeout(300)
    shift = page.evaluate(state)
    wall.check(shift["held"] and not shift["door"] and shift["row"] == before["row"], "Shift pressed alone lights nothing", shift)
    page.keyboard.press("ArrowRight")
    on = lit("needs_layout", "needs", True)
    # As a press on the window's scrollbar arrives: on <html>, the focus left where it was.
    page.evaluate("() => document.documentElement.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))")
    off = lit("needs_layout", "needs", False)
    wall.check([on, off] == [[True, True, True], [False, False, True]], "a press outside the page's container puts out what a key lit", [on, off])
    page.close()

    # The page is built on its first opening, after the click or key that opened it.
    for how in ("click", "Enter"):
        page = open_app(wall, 1920, 1000, scheme="light", init=SETTINGS_ANSWERS)
        for visit in ("first", "second"):
            page.click("#new-kind")
            page.wait_for_selector("#new-menu:popover-open")
            page.wait_for_function("() => document.activeElement.closest('#new-menu')")  # it takes the focus just after it opens
            if how == "click":
                page.click("#new-menu .eng-settings")
            else:
                page.focus("#new-menu .eng-settings")
                page.keyboard.press("Enter")
            page.wait_for_selector("#settings:not([hidden]) #row-new_session_default")
            page.mouse.move(5, 5)
            want = how == "Enter"
            got = lit("new_session_default", "new", want)
            wall.check(got == [want, want, True], f"Settings opened on a row by {how}, {visit} time: the row is {'lit' if want else 'dark'}", got)
            page.click("#settings-back")
            page.wait_for_selector("#settings", state="hidden")
        page.close()


def settings_by_hash(wall):
    """The tray's Settings... opens the page on a wall made then (it loads
    wall.html#settings) and on one already open (the app sets the hash);
    Back clears the hash, so the next Settings... opens it again."""
    page = open_app(wall, init=SETTINGS_ANSWERS, path="src/wall.html#settings")
    page.wait_for_timeout(SETTLE_MS)
    first = page.evaluate("() => [!document.getElementById('settings').hidden, document.activeElement.id]")
    wall.check(first == [True, "settings-search-input"], "a wall opened on #settings shows the page, the search focused", first)
    page.click("#settings-back")
    page.wait_for_timeout(100)
    back = page.evaluate("() => [document.getElementById('settings').hidden, location.hash, document.activeElement.closest('.gear') !== null]")
    wall.check(back == [True, "", True], "Back shows the wall, clears the hash and gives focus to the gear", back)
    page.evaluate("location.hash = '#settings'")
    page.wait_for_timeout(100)
    again = page.evaluate("!document.getElementById('settings').hidden")
    wall.check(again, "the hash set on a wall already open shows the page again", again)
    page.evaluate("location.hash = ''")
    page.wait_for_timeout(100)
    wall.check(page.evaluate("document.getElementById('settings').hidden"), "Open wall (the app clears the hash) shows the cards", True)
    page.close()

    # The tray's Settings... sends an empty focus with the hash (show_wall), in either order:
    # the page stays. A card asked for from the gauge leaves the page and takes the focus,
    # whether the app's hash clear runs before the focus or the focus comes alone.
    page = open_app(wall, init=SETTINGS_ANSWERS, path="src/wall.html#settings")
    page.wait_for_timeout(SETTLE_MS)
    send(page, {"focus": ""})
    after_new = page.evaluate("!document.getElementById('settings').hidden")
    page.click("#settings-back")
    page.wait_for_timeout(100)
    page.evaluate("() => { location.hash = '#settings'; window.__channel.onmessage({ focus: '' }); }")
    page.wait_for_timeout(SETTLE_MS)
    after_open = page.evaluate("!document.getElementById('settings').hidden")
    wall.check([after_new, after_open] == [True, True], "the empty focus sent with Settings... keeps the page, on a new wall and an open one", [after_new, after_open])
    card = "demo-2-af_bella"
    shown = "() => [document.getElementById('settings').hidden, location.hash, document.activeElement?.dataset?.key ?? null]"
    page.evaluate("(k) => { location.hash = ''; window.__channel.onmessage({ focus: k }); }", card)
    page.wait_for_timeout(SETTLE_MS)
    hash_first = page.evaluate(shown)
    page.evaluate("location.hash = '#settings'")
    page.wait_for_timeout(SETTLE_MS)
    send(page, {"focus": card})
    focus_alone = page.evaluate(shown)
    wall.check(
        hash_first == [True, "", card] and focus_alone == [True, "", card],
        "a card asked for from the gauge leaves the page with the focus on the card, the hash cleared first or not",
        [hash_first, focus_alone],
    )
    page.close()

    # The tray's Settings... over an open portrait, End confirmation, session menu or engine
    # menu dismisses each (never confirms), so none is left over the page.
    page = open_app(wall, init=SETTINGS_ANSWERS)
    card = page.locator(".card[data-key='demo-2-af_bella']")
    left = {}
    for what in ("portrait", "end", "menu", "engines"):
        if what == "portrait":
            card.locator(".look").click()
            page.wait_for_selector("#portrait[open]")
        elif what == "end":
            open_menu(page, card)
            page.get_by_role("menuitem", name="End session…").click()
            page.wait_for_selector("#end-dialog[open]")
        elif what == "menu":
            open_menu(page, card)
        else:
            page.evaluate("document.getElementById('new-menu').showPopover()")
        page.evaluate("window.__calls = []; location.hash = '#settings'")
        page.wait_for_selector("#settings:not([hidden]) #row-ping:not([hidden])")
        page.wait_for_timeout(SETTLE_MS)
        left[what] = page.evaluate(
            """() => [[...document.querySelectorAll('dialog[open], :popover-open, #session-menu:not([hidden])')].map((e) => e.id),
              window.__calls.filter(([c]) => c === 'end_session').length, document.activeElement.id]"""
        )
        page.click("#settings-back")
        page.wait_for_timeout(SETTLE_MS)
    wall.check(
        all(v == [[], 0, "settings-search-input"] for v in left.values()),
        "Settings... over a portrait, End confirmation, session menu or engine menu dismisses it, ends nothing, and focuses the search",
        left,
    )
    page.close()

    # A Ledger open on one session comes back on that session after the page.
    page = open_app(wall, init=SETTINGS_ANSWERS)
    page.evaluate("window.__answers.ledger_today = () => fetch('/scripts/fixtures/ledger-demo.json').then((r) => r.json()).then(({ at, ...v }) => v)")
    page.locator(".card[data-key='demo-2-af_bella'] .chip").click()
    page.wait_for_selector("#ledger .scope")
    page.evaluate("location.hash = '#settings'")
    page.wait_for_selector("#settings:not([hidden]) #row-ping:not([hidden])")
    page.click("#settings-back")
    page.wait_for_selector("#ledger[open] .ledger-content table")
    scope = page.evaluate("() => [document.querySelector('#ledger .scope')?.textContent ?? '', document.activeElement.closest('.gear') !== null]")
    wall.check("Showing Kallos only" in scope[0] and scope[1], "Back reopens the Ledger on the same session and leaves focus on the gear", scope)
    page.close()

    # Under 1200 px a panel is a modal dialog: the page shuts it (no hidden modal holds the
    # focus), keeps Ctrl+Alt+L from opening one, and reopens it on Back.
    page = open_app(wall, 945, 1000, init=SETTINGS_ANSWERS)
    press_ledger(page)
    page.wait_for_timeout(SETTLE_MS)
    modal = page.evaluate("document.querySelector('dialog:modal')?.id ?? null")
    page.evaluate("location.hash = '#settings'")
    page.wait_for_selector("#settings:not([hidden]) #row-ping:not([hidden])")
    page.wait_for_timeout(SETTLE_MS)
    page.keyboard.press("Control+Alt+l")
    page.wait_for_timeout(100)
    page.evaluate("window.__calls = []")
    page.click("#row-ping .tog")
    page.wait_for_timeout(100)
    got = page.evaluate("() => [document.querySelector('dialog[open]')?.id ?? null, window.__calls.filter(([c]) => c === 'set_ping').length]")
    wall.check(modal == "ledger" and got == [None, 1], "a modal Ledger shuts under the page, Ctrl+Alt+L opens none, and the page takes clicks", [modal, got])
    page.click("#settings-back")
    page.wait_for_timeout(SETTLE_MS)
    back = page.evaluate("document.getElementById('ledger').open")
    wall.check(back, "Back reopens the Ledger that was open", back)
    page.close()


def settings_late_read(wall):
    """A read still on its way when a choice is made never undoes it: keryx
    can take over a second to answer (#493 round 3)."""
    page = open_app(wall, init=SETTINGS_ANSWERS + "window.__answers.get_voices_mode = () => new Promise((r) => setTimeout(() => r({ tick: 'heph', says: 'old' }), 1200));", path="src/wall.html#settings")
    page.click("#row-voices_mode [data-value=everyone]")
    page.wait_for_timeout(1500)
    got = page.evaluate("[document.querySelector('#row-voices_mode [aria-checked=true]')?.dataset.value, document.getElementById('note-voices_mode').textContent, [...document.querySelectorAll('.set-stage .speaks')].length]")
    wall.check(got == ["everyone", "", 5], "a slow read that began before the click changes nothing, on the row or the preview", got)
    page.close()


def settings_voices_settle(wall):
    """A mode just saved is not yet what keryx does: the row says so, then shows
    what keryx did, with no click or focus (#1176 review). Of two choices only
    the newer one's end counts."""
    page = open_app(wall, init=SETTINGS_ANSWERS + """
      window.__ends = [];
      window.__answers.set_voices_mode = (a) => ({ tick: a.mode, says: 'Saved; keryx is being set.', setting: true });
      window.__answers.voices_settled = () => new Promise((r) => window.__ends.push(r));
    """, path="src/wall.html#settings")
    row = "() => [document.querySelector('#row-voices_mode [aria-checked=true]')?.dataset.value ?? null, document.getElementById('note-voices_mode').textContent]"
    page.wait_for_function("document.getElementById('note-voices_mode').textContent.startsWith('keryx now')")
    page.click("#row-voices_mode [data-value=everyone]")
    page.wait_for_function("window.__ends.length === 1")
    got = page.evaluate(row)
    wall.check(got == ["everyone", "Saved; keryx is being set."], "a mode just saved says keryx is being set", got)
    page.click("#row-voices_mode [data-value=heph]")
    page.wait_for_function("window.__ends.length === 2")
    page.evaluate("() => { window.__answers.get_voices_mode = { tick: 'off', says: 'keryx now: Off; saved: Orchestrator only' }; window.__ends[0](); }")
    page.wait_for_timeout(150)
    got = page.evaluate(row)
    wall.check(got == ["heph", "Saved; keryx is being set."], "the end of an older choice's run changes nothing", got)
    page.evaluate("window.__ends[1]()")
    page.wait_for_timeout(150)
    got = page.evaluate(row)
    wall.check(got == ["off", "keryx now: Off; saved: Orchestrator only"], "once the run has ended the row shows what keryx does", got)
    page.click("#row-voices_mode [data-value=everyone]")
    page.wait_for_function("window.__ends.length === 3")
    page.evaluate("() => { window.__answers.get_voices_mode = () => Promise.reject('no answer'); window.__ends[2](); }")
    page.wait_for_timeout(150)
    got = page.evaluate(row)
    wall.check(got == [None, "Not read: no answer"], "what keryx does could not be read: no mode is shown as set", got)
    page.close()


def settings_slow_theme(wall):
    """A character set whose file never answers holds no other pick back: it
    says it is loading, and a later pick is worn and saved at once."""
    held = []
    # Held before the page opens: its picker's faces ask for every set at once.
    page = open_app(wall, init=SETTINGS_ANSWERS, before=lambda p: p.route("**/fleet/themes/dicebear.json*", lambda r: held.append(r)), path="src/wall.html#settings")
    page.wait_for_selector("#row-character_theme [data-value=dicebear]")
    now = "[document.documentElement.dataset.theme, document.querySelector('#row-character_theme [aria-checked=true]')?.dataset.value, document.getElementById('note-character_theme').textContent, document.querySelector('#row-character_theme [role=radiogroup]').hasAttribute('aria-busy')]"
    page.click("#row-character_theme [data-value=dicebear]")
    page.wait_for_timeout(THEME_WAIT_MS + 300)
    got = page.evaluate(now)
    wall.check(got == ["kourai", "dicebear", "Loading the DiceBear theme…", True], "a file that never answers: the row says the theme is loading", [got, len(held)])
    page.click("#row-character_theme [data-value=professions]")
    page.wait_for_timeout(SAVE_MS + 300)
    got = page.evaluate(now)
    saved = page.evaluate("window.__calls.filter(([c]) => c === 'set_theme').map(([, a]) => a.theme)")
    wall.check(got == ["professions", "professions", "", False] and saved == ["professions"], "a later pick is worn and saved at once, the first never", [got, saved])
    page.close()


def settings_preview_motion(wall):
    """Under reduced motion the preview's figures stand still and fetch no
    video; allowed again, they load and play."""
    page = open_settings(wall, motion="reduce")
    vids = "[...document.querySelectorAll('.set-stage video.loop')].map((v) => [Boolean(v.poster), Boolean(v.querySelector('source')), v.paused])"

    def asked():
        return [u for u in page.seen["asked"] if u.endswith(".webm")]

    page.wait_for_timeout(1000)
    got = page.evaluate(vids)
    wall.check(got == [[True, False, True]] * 2 and asked() == [], "reduced motion: the preview shows two posters and fetches no video", [got, asked()])
    page.emulate_media(reduced_motion="no-preference")
    page.wait_for_timeout(1500)
    got = page.evaluate(vids)
    wall.check(got == [[True, True, False]] * 2, "motion allowed again: both figures move", got)
    page.close()


MOTION_STATE = """() => { const v = (el) => el && [Boolean(el.poster), Boolean(el.querySelector('source')), !el.paused];
  return { card: v(document.querySelector('.card.has-loop video.loop')), stage: [...document.querySelectorAll('.set-stage video.loop')].map(v), full: v(document.querySelector('#portrait video.full-loop')) }; }"""


def character_motion(wall):
    """#824: Settings' Animated characters stands every character still, on
    the cards, in the preview and in the large portrait, at once and without
    a restart; on again, they move. Saved off, the wall never fetches a loop.
    The system's reduced motion wins, and the row says so."""
    still, moving = [True, False, False], [True, True, True]
    tog = "#row-character_motion .tog"
    moves = "document.querySelector('{}')?.currentTime > 0.2"
    # Full cards: compact ones, which Auto picks here, show a round face and draw no loop.
    full = "window.__answers.get_wall_density = 'comfortable';"
    page = open_app(wall, 1920, 1000, scheme="dark", init=SETTINGS_ANSWERS + full)
    page.wait_for_function(moves.format(".card.has-loop video.loop"))
    page.click("#settings-open")
    page.wait_for_function("[...document.querySelectorAll('.set-stage video.loop')].filter((v) => v.currentTime > 0.2).length === 2")
    page.evaluate("window.__calls = []")
    page.click(tog)
    page.wait_for_timeout(SETTLE_MS)
    s = page.evaluate(MOTION_STATE)
    sent = [c for c in page.evaluate("window.__calls") if "character_motion" in json.dumps(c)]
    wall.check(s["stage"] == [still] * 2 and s["card"] == still, "switched off: the preview and the card behind it stand still at once", s)
    wall.check(len(sent) == 1 and '"on": false' in json.dumps(sent), "and the choice is saved, once", sent)
    shots = os.environ.get("KLEPSYDRA_SETTINGS_SHOTS")
    page.click("#settings-back")
    page.wait_for_timeout(SETTLE_MS)
    page.click(".card.has-loop .look")
    page.wait_for_timeout(SETTLE_MS)
    s = page.evaluate(MOTION_STATE)
    wall.check(s["card"] == still and s["full"] == still, "off: the card and the large portrait show the still", s)
    if shots:
        page.screenshot(path=str(pathlib.Path(shots) / "motion-off-portrait.png"))
    page.keyboard.press("Escape")
    page.click("#settings-open")
    page.click(tog)
    page.click("#settings-back")
    page.wait_for_function(moves.format(".card.has-loop video.loop"))
    page.click(".card.has-loop .look")
    page.wait_for_function(moves.format("#portrait video.full-loop"))
    s = page.evaluate(MOTION_STATE)
    wall.check(s["card"] == moving and s["full"] == moving, "on again: both move, with no restart", s)
    page.close()

    page = open_settings(wall, scheme="dark", init=full + "window.__answers.get_character_motion = false;")
    page.wait_for_timeout(1000)
    asked = [u for u in page.seen["asked"] if u.endswith((".webm", ".mp4"))]
    s = page.evaluate(MOTION_STATE)
    on = page.get_attribute(tog, "aria-checked")
    wall.check(s["stage"] == [still] * 2 and s["card"] == still and asked == [] and on == "false", "saved off: still from the first paint, and no video is fetched", [s, asked, on])
    page.close()

    page = open_settings(wall, scheme="dark", motion="reduce")
    s, note = page.evaluate(MOTION_STATE), page.inner_text("#note-character_motion")
    wall.check(s["stage"] == [still] * 2 and "reduced motion" in note, "the system's reduced motion wins over the switch, and the row says so", [s, note])
    page.emulate_media(reduced_motion="no-preference")
    page.wait_for_timeout(1500)
    s, note = page.evaluate(MOTION_STATE), page.inner_text("#note-character_motion")
    wall.check(s["stage"] == [moving] * 2 and note == "", "lifted, they move and the note goes", [s, note])
    page.close()


def settings_bulk_reset(wall):
    """#969: a changed switch has its own Reset; a section's button resets its
    rows and offers Undo; Reset all asks first, naming each change; a no
    changes nothing; a refused save shows on its row and holds up no other;
    a search hides them; the keyboard does all of it, and the focus stays."""
    shots = os.environ.get("KLEPSYDRA_SETTINGS_SHOTS")
    shown = """() => [...document.querySelectorAll('.bulk-reset')].filter((b) => b.checkVisibility()).map((b) => b.textContent)"""
    focused = "document.activeElement.textContent"
    says = "(id) => document.querySelector(`#sec-${id} .bulk-says`).innerText"
    page = open_settings(wall, scheme="dark", init="window.__answers.get_wall_density = 'compact'; window.__answers.get_launch_folder = '~'; window.__answers.get_voices_mode = { tick: 'heph', says: '' }; window.__answers.get_autostart = { on: true, held: false, label: 'Start with Windows' }; window.__answers.set_autostart = (a) => ({ on: a.enabled, held: false }); window.__answers.set_ping = (a) => a.on; window.__savedOpacity = 85;")
    first = page.evaluate(shown)
    wall.check(first[0] == "Reset Appearance" and "Reset Meter" not in first and "Reset Voices" not in first and "Reset Files" not in first and first[-1] == "Reset all settings…", "only a section with a change has a reset; Files has no defaults", first)
    page.click("#row-ping .tog")
    page.click("#row-compact .tog")
    page.wait_for_selector("#row-ping .row-reset:not([hidden])")
    page.click("#row-ping .row-reset")
    page.wait_for_selector("#row-ping .row-reset", state="hidden")
    wall.check(page.get_attribute("#row-ping .tog", "aria-checked") == "false", "a switch has a Reset of its own", page.evaluate(shown))
    page.click("#row-ping .tog")
    page.click("#row-voices_mode [data-value=everyone]")
    page.wait_for_timeout(200)
    page.focus("#sec-voices .bulk-reset")
    page.keyboard.press("Enter")
    page.wait_for_selector("#sec-voices .bulk-undo:not([hidden])")
    got = page.evaluate("[document.querySelector('#row-voices_mode [aria-checked=true]').dataset.value, document.querySelector('#row-ping .tog').getAttribute('aria-checked'), document.querySelector('#row-compact .tog').getAttribute('aria-checked')]")
    wall.check(got == ["heph", "false", "true"], "a section's reset puts back its own rows and no others", got)
    wall.check(page.evaluate(focused) == "Undo" and page.evaluate(says, "voices").endswith("Back to the defaults."), "the focus moves to Undo, and it is said", [page.evaluate(focused), page.evaluate(says, "voices")])
    if shots:
        page.screenshot(path=str(pathlib.Path(shots) / "reset-section-undo.png"))
    page.keyboard.press("Enter")
    page.wait_for_selector("#sec-voices .bulk-undo", state="hidden")
    got = page.evaluate("[document.querySelector('#row-voices_mode [aria-checked=true]').dataset.value, document.querySelector('#row-ping .tog').getAttribute('aria-checked')]")
    wall.check(got == ["everyone", "true"] and page.evaluate(focused) == "Reset Voices", "Undo brings both back, and the focus returns", [got, page.evaluate(focused)])

    page.fill("#settings-search-input", "ping")
    page.wait_for_timeout(50)
    wall.check(page.evaluate(shown) == [], "a search shows no reset that would reach past it", page.evaluate(shown))
    page.fill("#settings-search-input", "")
    page.click("#row-autostart .tog")
    page.wait_for_timeout(200)
    before = page.evaluate("window.__calls.length")
    page.click(".settings-foot .bulk-reset")
    asked = page.evaluate("""() => { const d = document.querySelector('.reset-dialog'); const items = (u) => [...u.children].map((li) => li.textContent);
      return { open: d.open, looks: items(d.querySelectorAll('ul')[0]), works: items(d.querySelectorAll('ul')[1]), yes: d.querySelector('.end-confirm').textContent, focus: document.activeElement.textContent }; }""")
    wall.check(asked["open"] and asked["focus"] == "Cancel" and any(x.startswith("Agents density Compact") and x.endswith("Auto") for x in asked["looks"])
               and [x.split(" off")[0] for x in asked["works"]] == ["Start with Windows"] and asked["yes"] == f"Reset {len(asked['looks']) + 1} settings",
               "Reset all asks first: each change from what to what, the system's apart, Cancel focused", asked)
    if shots:
        page.screenshot(path=str(pathlib.Path(shots) / "reset-all-asks.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    got = page.evaluate("(before) => [document.querySelector('.reset-dialog').open, document.getElementById('settings').hidden, window.__calls.slice(before).map(([cmd]) => cmd).filter((cmd) => !cmd.startsWith('get_')), document.activeElement.textContent]", before)
    wall.check(got == [False, False, [], "Reset all settings…"], "Escape is a no: nothing sent but reads, still on the page, the focus back", got)
    # Closed and asked again in one go: the first question's close event comes after the second is open.
    got = page.evaluate("""async () => { const d = document.querySelector('.reset-dialog'), b = document.querySelector('.settings-foot .bulk-reset'), t = () => new Promise((r) => setTimeout(r, 20));
      b.click(); await t(); d.close(); b.click(); await t(); await t(); const open = d.open, sent = window.__calls.length; d.querySelector('.end-confirm').click(); await t(); return [open, window.__calls.length > sent]; }""")
    wall.check(got == [True, True], "asked again right after an Escape, its yes is heard", got)
    page.wait_for_selector(".settings-foot .bulk-undo:not([hidden])")
    page.click(".settings-foot .bulk-undo")
    page.wait_for_selector(".settings-foot .bulk-undo", state="hidden")
    page.focus(".settings-foot .bulk-reset")
    page.evaluate("() => { window.__answers.set_voices_mode = () => Promise.reject('keryx is not running'); }")
    page.keyboard.press("Enter")
    page.click(".reset-dialog .end-confirm")
    page.wait_for_selector(".settings-foot .bulk-undo:not([hidden])")
    got = page.evaluate("""() => [[...document.querySelectorAll('.row-reset:not(.bulk-reset, .bulk-undo)')].filter((b) => !b.hidden).map((b) => b.closest('.settings-row').dataset.rowId),
      document.getElementById('note-voices_mode').textContent, document.querySelector('.settings-foot .bulk-says').innerText]""")
    wall.check(got[0] == ["voices_mode"] and "keryx is not running" in got[1] and "1 setting was not reset" in got[2], "one refused save says so on its row; every other setting went back", got)
    page.click(".settings-foot .bulk-undo")
    page.wait_for_timeout(700)
    got = page.evaluate("[document.querySelector('#row-card_density [aria-checked=true]').dataset.value, document.querySelector('#row-autostart .tog').getAttribute('aria-checked'), document.querySelector('#row-compact .tog').getAttribute('aria-checked')]")
    wall.check(got == ["compact", "false", "true"], "Undo brings everything back", got)
    page.close()
    page = open_settings(wall, width=390, height=844, scheme="dark")
    page.click("#row-ping .tog")
    page.click("#row-compact .tog")
    page.wait_for_timeout(200)
    page.evaluate("document.getElementById('sec-meter').scrollIntoView()")
    if shots:
        page.screenshot(path=str(pathlib.Path(shots) / "reset-390.png"))
    page.click(".settings-foot .bulk-reset")
    got = page.evaluate("() => { const r = document.querySelector('.reset-dialog').getBoundingClientRect(); return [document.documentElement.scrollWidth > innerWidth, r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight]; }")
    wall.check(got == [False, True], "390 px: no sideways scroll, and the question fits", got)
    if shots:
        page.screenshot(path=str(pathlib.Path(shots) / "reset-all-390.png"))
    page.close()


def three_frames(page):
    """Past the frame a scroll or a search marks its tab on, however slowly this browser draws."""
    laid(page)


def settings_reset_refused(wall):
    """#969: a choice the page wears before it is saved (the characters'
    switch, the palette, the theme, the slider) counts as not reset when its
    save is refused, however late; a refused Undo can be asked again; two
    resets run in turn; the question names a palette as its card does; a
    late read of the switch loses to a click; a row this system lacks is not
    asked about. #971: a tab is marked when the page is opened again."""
    page = open_settings(wall, scheme="dark", init="window.__answers.get_wall_density = 'auto'; window.__answers.get_launch_folder = '~'; window.__answers.get_voices_mode = { tick: 'heph', says: '' }; window.__answers.get_autostart = { on: false, held: false, label: 'Start with Windows' }; window.__savedOpacity = 85; window.__answers.get_character_motion = () => new Promise((r) => { window.__late = r; });")
    checked = "document.querySelector('#row-character_motion .tog').getAttribute('aria-checked')"
    first = page.evaluate(checked)
    page.click("#row-character_motion .tog")
    page.wait_for_timeout(100)
    mine = page.evaluate(checked)
    page.evaluate(f"() => window.__late({'true' if mine == 'false' else 'false'})")
    page.wait_for_timeout(100)
    wall.check(page.evaluate(checked) == mine, "a saved choice read late does not undo a click", [first, mine, page.evaluate(checked)])
    if mine == "true":
        page.click("#row-character_motion .tog")
    page.click("#row-palette [data-value=ocean]")
    page.wait_for_timeout(700)
    page.click(".settings-foot .bulk-reset")
    asked = page.evaluate("[...document.querySelectorAll('.reset-dialog li')].map((li) => li.textContent)")
    wall.check(any(x.startswith("Palette Ocean ") for x in asked), "the question names the palette as its card does", asked)
    refuse = "(on) => { for (const c of ['set_character_motion', 'set_palette', 'set_theme', 'set_gauge_opacity', 'set_voices_mode']) { window.__held ??= {}; if (on) { window.__held[c] = window.__answers[c]; window.__answers[c] = () => new Promise((_, no) => setTimeout(() => no('disk full'), 60)); } else window.__answers[c] = window.__held[c]; } }"
    says = "(q) => document.querySelector(`${q} .bulk-says`).innerText"
    page.click(".reset-dialog .reset-cancel")
    page.click("#row-character_theme [data-value=dicebear]")
    page.focus("#row-gauge_opacity input")
    page.keyboard.press("ArrowLeft")
    page.wait_for_timeout(900)
    page.evaluate(refuse, True)
    page.click(".settings-foot .bulk-reset")
    page.click(".reset-dialog .end-confirm")
    page.wait_for_function("document.querySelector('.settings-foot .bulk-says').innerText.trim() !== ''")
    rows = ["character_motion", "palette", "character_theme", "gauge_opacity"]
    got = page.evaluate("(ids) => ids.map((r) => document.getElementById(`note-${r}`).textContent)", rows)
    wall.check(all("disk full" in g for g in got) and "4 settings were not reset" in page.evaluate(says, ".settings-foot"), "late refusals of choices already worn are counted, never called done", [got, page.evaluate(says, ".settings-foot")])

    page.evaluate(refuse, False)
    page.click("#row-voices_mode [data-value=everyone]")
    page.wait_for_timeout(200)
    page.click("#sec-voices .bulk-reset")
    page.wait_for_selector("#sec-voices .bulk-undo:not([hidden])")
    page.evaluate(refuse, True)
    page.focus("#sec-voices .bulk-undo")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelector('#sec-voices .bulk-says').innerText.includes('not brought back')")
    got = page.evaluate("[document.activeElement.textContent, document.querySelector('#row-voices_mode [aria-checked=true]').dataset.value]")
    wall.check(got == ["Undo", "heph"], "a refused Undo says so, stays to be asked again, and keeps the focus", [got, page.evaluate(says, "#sec-voices")])
    page.evaluate(refuse, False)
    page.evaluate("dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(200)
    wall.check(page.is_visible("#sec-voices .bulk-undo") and page.evaluate(says, "#sec-voices").endswith("1 setting was not brought back."), "a window left and come back to reads the rows afresh, and the Undo is still there", page.evaluate(says, "#sec-voices"))
    page.focus("#sec-voices .bulk-undo")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelector('#row-voices_mode [aria-checked=true]').dataset.value === 'everyone'")

    page.evaluate("() => { window.__answers.set_voices_mode = (a) => new Promise((ok) => setTimeout(() => ok({ tick: a.mode, says: '' }), 300)); }")
    page.click("#row-ping .tog")
    page.click("#row-compact .tog")
    page.wait_for_timeout(100)
    page.click("#sec-voices .bulk-reset")
    page.click("#sec-meter .bulk-reset")
    page.wait_for_selector("#sec-meter .bulk-undo:not([hidden])")
    page.wait_for_timeout(500)  # past the slower save, which would offer its own Undo if the two ran side by side
    undos = page.evaluate("[...document.querySelectorAll('.bulk-undo')].filter((b) => b.checkVisibility()).map((b) => b.closest('section')?.id ?? 'foot')")
    wall.check(undos == ["sec-meter"], "two resets at once run in turn, and only the last offers Undo", undos)

    # A save on its way holds Reset all's question back; the page left meanwhile, it never opens.
    page.evaluate("() => { window.__answers.set_voices_mode = (a) => new Promise((ok) => setTimeout(() => ok({ tick: a.mode, says: '' }), 600)); }")
    page.click("#row-voices_mode [data-value=everyone]")
    # One script, so a slow machine's clicks cannot fall behind the save.
    busy = page.evaluate("() => { document.querySelector('.settings-foot .bulk-reset').click(); const b = document.querySelector('.settings-foot').getAttribute('aria-busy'); document.getElementById('settings-back').click(); return b; }")
    page.wait_for_timeout(900)
    wall.check(busy == "true" and not page.evaluate("document.querySelector('.reset-dialog').open"), "the question waits for a save, and never opens on a page that was left", busy)
    page.close()

    page = open_settings(wall, scheme="dark", init="window.__answers.get_voices_mode = { tick: null, says: 'on for 2 other sessions only' }; window.__answers.set_ping = (a) => a.on;")
    page.click("#row-ping .tog")
    page.click("#sec-voices .bulk-reset")
    page.wait_for_selector("#sec-voices .bulk-undo:not([hidden])")
    wall.check(page.evaluate(says, "#sec-voices").endswith("Back to the defaults, except Who speaks: its row says why."), "speakers set in keryx itself are left alone, and that is said", page.evaluate(says, "#sec-voices"))
    page.close()

    page = open_settings(wall, scheme="dark", init="window.__answers.get_launch_folder = '~';")
    marked = "[...document.querySelectorAll('.nav-item[aria-current]')].map((a) => a.dataset.section)"
    page.click(".nav-item[data-section=voices]")
    page.wait_for_timeout(200)
    page.click("#settings-back")
    page.wait_for_selector("#settings", state="hidden")
    page.set_viewport_size({"width": 1900, "height": 980})
    page.click("#settings-open")
    page.wait_for_selector("#settings:not([hidden])")
    page.wait_for_timeout(200)
    wall.check(page.evaluate(marked) == ["appearance"], "opened again, one tab is marked: the first section's", page.evaluate(marked))
    page.focus("#settings-search-input")
    page.keyboard.type("audio")
    three_frames(page)
    order = page.evaluate("""() => { const seen = (q) => [...document.querySelectorAll(q)].filter((e) => e.checkVisibility()); return [seen('.nav-item').map((a) => a.dataset.section), seen('.settings-section').map((s) => s.id.slice(4)), seen('.nav-item[aria-current]').map((a) => a.dataset.section)]; }""")
    wall.check(order[0] == order[1] and len(order[2]) == 1, "a search puts the tabs in the page's order, one of those shown marked", order)
    page.click(".nav-item[data-section=voices]")
    page.click("#settings-search-clear")
    three_frames(page)
    wall.check(page.evaluate(marked) == ["appearance"], "the search cleared, the tab clicked in it no longer stands for the page", page.evaluate(marked))
    page.close()


def settings_headings_and_search(wall):
    """#971: a section's name wears the title font in the palette's heading
    colour, at 4.5:1 or more on the page, in no setting's font or size; the
    tabs keep marking the section in view. #970: an everyday word finds its
    section, the best match first; nothing found offers every section."""
    read = """() => { const h = document.querySelector('#sec-voices h2'), l = document.querySelector('.settings-row-label'), s = (e) => getComputedStyle(e);
      return { color: s(h).color, ground: s(document.body).backgroundColor, font: s(h).fontFamily.split(',')[0], size: parseFloat(s(h).fontSize), label: [s(l).fontFamily.split(',')[0], parseFloat(s(l).fontSize)], wide: document.documentElement.scrollWidth > innerWidth }; }"""

    def ratio(a, b):
        def lum(c):
            v = [int(x) / 255 for x in re.findall(r"\d+", c)[:3]]
            v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
            return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]

        hi, lo = sorted((lum(a), lum(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    shots = os.environ.get("KLEPSYDRA_SETTINGS_SHOTS")
    for width in (1920, 780, 390):
        colours = {}
        for palette in ("gray", "ocean", "paper"):
            page = open_settings(wall, width=width, scheme="dark", init=f"window.__savedPalette = '{palette}';")
            s = page.evaluate(read)
            colours[palette] = s["color"]
            wall.check(s["font"].strip('"') == "Cinzel" and s["size"] == 27 and s["label"][0] != s["font"] and s["label"][1] < 20 and not s["wide"] and ratio(s["color"], s["ground"]) >= 4.5,
                       f"{width} {palette}: the headings stand apart, readable", [s, round(ratio(s["color"], s["ground"]), 1)])
            if shots:
                page.screenshot(path=str(pathlib.Path(shots) / f"headings-{width}-{palette}.png"))
            page.close()
        wall.check(len(set(colours.values())) == 3, f"{width}: their colour follows the palette", colours)
    page = open_settings(wall, scheme="dark")
    order = "[...document.querySelectorAll('.settings-section')].filter((s) => !s.hidden).map((s) => s.id.slice(4))"
    for width, height in ((2560, 1400), (1920, 1000), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        marked = {}
        for sec in ("meter", "sessions", "files", "system", "appearance"):
            page.click(f".nav-item[data-section={sec}]")
            marked[sec] = page.evaluate("[...document.querySelectorAll('.nav-item[aria-current]')].map((a) => a.dataset.section)")
        wall.check(all(got == [sec] for sec, got in marked.items()), f"{width}: a tab's click marks that tab, short sections too", marked)
    page.set_viewport_size({"width": 2560, "height": 1400})
    ends = []
    for y in ("0", "document.documentElement.scrollHeight"):
        page.evaluate(f"scrollTo(0, {y})")
        three_frames(page)
        ends.append(page.evaluate("[...document.querySelectorAll('.nav-item[aria-current]')].map((a) => a.dataset.section)"))
    wall.check(ends == [["appearance"], ["system"]], "one tab is marked at the very top and the very end too", ends)
    seen = {}
    for q in ("audio", "voice", ""):
        page.fill("#settings-search-input", q)
        page.wait_for_timeout(50)
        seen[q] = page.evaluate(order)
    wall.check(seen["audio"] == ["voices"] and seen["voice"] == ["voices", "characters"] and seen[""] == ["appearance", "characters", "meter", "voices", "sessions", "files", "system"], "audio finds Voices; the best match comes first; cleared, the page's own order", seen)
    page.fill("#settings-search-input", "zzz")
    page.wait_for_timeout(50)
    offered = page.evaluate("[...document.querySelectorAll('.settings-browse button')].filter((b) => b.checkVisibility()).map((b) => b.textContent)")
    page.click(".settings-browse [data-section=voices]")
    page.wait_for_timeout(300)
    got = page.evaluate("[document.getElementById('settings-search-input').value, document.activeElement.closest('.settings-row')?.dataset.rowId, document.querySelector('.settings-browse').hidden]")
    wall.check(len(offered) == 7 and got == ["", "voices_mode", True], "nothing found: every section is offered, and one click goes there", [offered, got])
    page.close()


def settings_phone_wall_busy(wall):
    """A phone wall saved on whose port was taken at the start shows On with
    the reason, lights no phone in the preview, and can be switched off."""
    page = open_app(wall, init=SETTINGS_ANSWERS + "window.__phone = { on: true, running: false, why: 'Not running: busy.' };", path="src/wall.html#settings")
    page.wait_for_timeout(SETTLE_MS)
    now = "[document.querySelector('#row-phone_wall .tog').getAttribute('aria-checked'), document.getElementById('note-phone_wall').textContent, document.querySelector('.set-stage').dataset.phone]"
    got = page.evaluate(now)
    wall.check(got == ["true", "Not running: busy.", "off"], "saved on with its port taken: On, with the reason, and no phone lit", got)
    page.evaluate("window.__calls = []")
    page.click("#row-phone_wall .tog")
    page.wait_for_timeout(100)
    got = [page.evaluate(now), page.evaluate("window.__calls.filter(([c]) => c === 'set_phone_wall')")]
    wall.check(got == [["false", "", "off"], [["set_phone_wall", {"on": False}]]], "one click switches it off and the reason goes", got)
    page.close()


def settings_unread_row(wall):
    """A setting the app cannot read keeps its row and says so until a read
    succeeds; one this system lacks has no row."""
    page = open_app(wall, init=SETTINGS_ANSWERS + "window.__answers.get_launch_folder = () => window.__fixed ? '~/projects' : Promise.reject('prefs.json could not be read.'); window.__answers.get_ping = () => Promise.reject('Ping plays on Windows only.');", path="src/wall.html#settings")
    page.wait_for_timeout(SETTLE_MS)
    now = "[document.getElementById('row-launch_folder').checkVisibility(), document.getElementById('note-launch_folder').textContent, document.querySelector('#row-launch_folder input').value, document.getElementById('row-ping').checkVisibility()]"
    got = page.evaluate(now)
    wall.check(got[:2] == [True, "Not read: prefs.json could not be read."] and not got[3], "an unread setting says why; Ping, which this system lacks, has no row", got)
    page.evaluate("window.__fixed = true; dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(200)
    got = page.evaluate(now)
    wall.check(got == [True, "", "~/projects", False], "read again, it shows its value and the note goes", got)
    page.close()


def settings_keeps_needs_you(wall):
    """Needs you open in the Amber Door is there again after Settings, in the
    layout chosen there."""
    for layout, how in ((None, "in the same layout"), ("B", "as the page of Two rooms")):
        page = open_app(wall, init=SETTINGS_ANSWERS + "window.__layout = 'E';")
        page.keyboard.press("n")
        page.wait_for_timeout(SETTLE_MS)
        shown = "document.getElementById('needs-room').checkVisibility()"
        before = page.evaluate(shown)
        page.keyboard.press("Control+,")
        page.wait_for_selector("#settings:not([hidden])")
        if layout:
            page.click(f"#row-needs_layout [data-value={layout}]")
        page.click("#settings-back")
        page.wait_for_timeout(SETTLE_MS)
        got = [before, page.evaluate(shown), page.evaluate("document.getElementById('needs-pill').getAttribute('aria-pressed')")]
        wall.check(got[:2] == [True, True], f"Needs you is open again after Settings, {how}", got)
        page.close()


def settings_over_today(wall):
    """Today rests under the settings page, where it has no size, and is laid
    out for the window it comes back to."""
    size = "(() => { const L = window.__clockLayout; return [L.VH, L.H, ...L.rows.map((r) => Math.round(r.h)), Math.round(document.getElementById('wc-stage').getBoundingClientRect().bottom)]; })()"
    drawn = "!document.getElementById('water-clock').hidden"

    def today(width, height):
        page = wall.open(width, height, 16, query="&perf")
        page.keyboard.press("t")
        day_drawn(page)
        return page

    page = today(1600, 900)
    page.keyboard.press("Control+,")
    page.wait_for_selector("#settings:not([hidden])")
    at_rest = page.evaluate(drawn)
    page.set_viewport_size({"width": 1200, "height": 700})
    page.wait_for_timeout(SETTLE_MS)
    page.click("#settings-back")
    page.wait_for_timeout(SETTLE_MS)
    day_drawn(page)
    back = [page.evaluate(drawn), page.evaluate(size)]
    page.close()
    page = today(1200, 700)
    fresh = page.evaluate(size)
    page.close()
    wall.check(not at_rest and back == [True, fresh], "Today rests under Settings, and comes back laid out for the window as it is now", [at_rest, back, fresh])


def gauge_tray_after_hiding(wall):
    """Hiding the meter puts the plain icon in the tray, so showing it again
    sends the level even when the reading has not moved."""
    page = wall.browser.new_page(viewport={"width": 700, "height": 400})
    page.add_init_script(f"const usage = {json.dumps(readings())};" + """
      window.__levels = 0;
      window.__TAURI__ = { core: {
        Channel: class { },
        invoke: (cmd, args) => {
          if (cmd === 'meter_subscribe') { window.__meter = args.onMessage; setTimeout(() => args.onMessage.onmessage(true), 0); }
          if (cmd === 'set_tray_level') window.__levels += 1;
          return Promise.resolve(cmd === 'read_usage' ? usage : null);
        } } };
    """)
    watch(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/index.html")
    page.wait_for_timeout(1500)
    first = page.evaluate("window.__levels")
    page.evaluate("window.__meter.onmessage(false)")
    page.wait_for_timeout(200)
    page.evaluate("window.__meter.onmessage(true)")
    page.wait_for_timeout(1500)
    again = page.evaluate("window.__levels")
    wall.check(first == 1 and again == 2, "the tray's level is drawn once, and again after the meter was hidden", [first, again])
    page.close()


def gauge_palette(wall):
    """The gauge wears the palette the app names (#616): its panel, tracks and
    words; Paper is its one light scheme, which holds dark ink longer than a
    dark panel holds light; the tray's level is drawn again in Paper's own
    ramp; none chosen goes back to the default."""
    page = wall.browser.new_page(viewport={"width": 700, "height": 400})
    page.add_init_script(f"const usage = {json.dumps(readings())};" + """
      window.__levels = [];
      window.__TAURI__ = { core: {
        Channel: class { },
        invoke: (cmd, args) => {
          if (cmd === 'opacity_subscribe') { window.__opacity = args.onMessage; setTimeout(() => args.onMessage.onmessage(55), 0); }
          if (cmd === 'palette_subscribe') { window.__palette = args.onMessage; setTimeout(() => args.onMessage.onmessage(null), 0); }
          if (cmd === 'set_tray_level') window.__levels.push([args.r, args.g, args.b].join());
          return Promise.resolve(cmd === 'read_usage' ? usage : null);
        } } };
    """)
    watch(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/index.html")
    page.wait_for_function("window.__levels.length > 0")
    look = """() => { const r = document.documentElement, v = (n) => getComputedStyle(r).getPropertyValue(n).trim();
      return { panel: v('--panel-bg'), track: v('--track'), text: v('--text-dim'), scheme: r.dataset.scheme ?? 'dark', ink: r.dataset.ink ?? null, tray: window.__levels.at(-1) }; }"""
    got = {}
    for name in ("gray", "ocean", "paper", "none"):
        if name != "gray":
            page.evaluate("(id) => window.__palette.onmessage(id)", None if name == "none" else name)
            page.wait_for_timeout(300)
        got[name] = page.evaluate(look)
    gray, sea, paper = got["gray"], got["ocean"], got["paper"]
    wall.check(all(sea[k] != gray[k] for k in ("panel", "track", "text")) and sea["tray"] == gray["tray"], "the gauge's panel, tracks and words wear Ocean; the tray's level keeps the ramp", [gray, sea])
    wall.check([sea["scheme"], sea["ink"], paper["scheme"], paper["ink"]] == ["dark", "halo", "light", "full"], "at 55% Paper holds its dark ink where a dark panel takes the halo", [sea, paper])
    wall.check(paper["tray"] != sea["tray"], "the tray's level is drawn again in Paper's ramp", [sea["tray"], paper["tray"]])
    wall.check(got["none"] == gray, "none chosen goes back to the default", [gray, got["none"]])
    # At 90% both schemes keep their own ink, so nothing but the palette asks for a new drawing.
    now = page.evaluate("""() => { window.__opacity.onmessage(90); const was = window.__levels.at(-1); window.__palette.onmessage('paper');
      return [was, window.__levels.at(-1), document.documentElement.dataset.ink ?? null]; }""")
    wall.check(now == [gray["tray"], paper["tray"], None], "a palette is drawn at once, not at the next tick", now)
    page.close()


def settings_text_and_reset(wall):
    """The folder new sessions start in saves on Enter or on leaving the
    field, never on Escape; a refusal keeps what was typed and says why; the
    row shows the folder as the app saved it. A changed row is marked and its
    Reset sends the default."""
    page = open_settings(wall)
    sel = "#row-launch_folder input"

    def state():
        return page.evaluate("[document.querySelector('#row-launch_folder input').value, document.getElementById('note-launch_folder').textContent, !document.querySelector('#row-launch_folder .row-reset').hidden, !document.getElementById('settings').hidden]")

    def sent():
        got = page.evaluate("window.__calls.filter(([c]) => c === 'set_launch_folder').map(([, a]) => a.folder)")
        page.evaluate("window.__calls = []")
        return got

    wall.check(state() == ["~/projects", "", True, True], "the saved folder shows, marked as changed", state())
    page.fill(sel, "~/elsewhere")
    page.keyboard.press("Escape")
    page.wait_for_timeout(50)
    wall.check(state() == ["~/projects", "", True, True] and sent() == [], "Escape puts the saved folder back, sends nothing and stays on the page", state())
    page.fill(sel, "~/work///")
    page.keyboard.press("Enter")
    page.wait_for_timeout(100)
    page.focus("#row-ping .tog")
    page.wait_for_timeout(100)
    got = sent()
    wall.check(got == ["~/work///"] and state()[0] == "~/work", "Enter saves once and shows the folder the app kept", [got, state()])
    page.fill(sel, "nope")
    page.focus("#row-ping .tog")
    page.wait_for_timeout(100)
    got = sent()
    wall.check(got == ["nope"] and state()[:2] == ["nope", "Not changed: no folder nope"], "leaving the field saves; a refusal keeps what was typed and says why", [got, state()])
    page.fill(sel, "~/work")
    page.focus("#row-ping .tog")
    page.wait_for_timeout(100)
    back = [state()[:2], page.get_attribute(sel, "aria-invalid"), sent()]
    wall.check(back == [["~/work", ""], None, []], "the saved folder typed back sends nothing and ends the refusal", back)
    page.fill(sel, "nope")
    page.keyboard.press("Enter")
    page.wait_for_timeout(100)
    refused = [state()[:2], page.get_attribute(sel, "aria-invalid")]
    page.fill(sel, "~/work/")
    page.keyboard.press("Enter")
    page.wait_for_timeout(100)
    fixed = [state()[:2], page.get_attribute(sel, "aria-invalid"), sent()]
    wall.check(refused == [["nope", "Not changed: no folder nope"], "true"] and fixed == [["~/work", ""], None, ["nope", "~/work/"]],
               "a folder put right with Enter ends the refusal, the focus still in the field", [refused, fixed])
    page.fill(sel, "nope")
    page.focus("#row-ping .tog")
    page.wait_for_timeout(100)
    page.evaluate("window.__answers.get_launch_folder = '~/work'; dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(100)
    sent()
    bad = page.get_attribute(sel, "aria-invalid")
    wall.check(state()[:2] == ["~/work", ""] and bad is None, "back at the window, the saved folder shows and the old refusal is gone", [state(), bad])
    page.evaluate("() => { const set = window.__answers.set_launch_folder; window.__set = set; window.__answers.set_launch_folder = (a) => new Promise((ok) => setTimeout(() => ok(set(a)), 300)); }")
    page.fill(sel, "~/slow/")
    page.keyboard.press("Enter")
    page.fill(sel, "~/slower")
    page.wait_for_timeout(500)
    wall.check(state()[0] == "~/slower", "words typed while a save runs stay in the field", state())
    page.keyboard.press("Escape")
    wall.check(state()[0] == "~/slow", "Escape then shows what that save kept", state())
    page.evaluate("() => { window.__answers.set_launch_folder = window.__set; }")
    sent()
    page.click("#row-launch_folder .row-reset")
    page.wait_for_timeout(100)
    got = sent()
    wall.check(got == ["~"] and state()[:3] == ["~", "", False], "Reset sends the default and the mark goes", [got, state()])
    page.close()


PALETTE_NOW = """() => {
  const css = (el, p) => getComputedStyle(el)[p];
  const v = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  return {
    worn: document.documentElement.dataset.palette, scheme: css(document.documentElement, 'colorScheme'),
    page: css(document.body, 'backgroundColor'), wall: v('--wall-bg'), gold: v('--band-gold'),
    glow: getComputedStyle(document.getElementById('wall-backdrop')).getPropertyValue('--bg-glow').trim(), lit: v('--bg-glow'),
    status: ['--badge-needs', '--badge-error', '--badge-done'].map(v),
    now: css(document.querySelector('.st-now'), 'stroke'),
    checked: document.querySelector('#row-palette .choice-cards [aria-checked=true]')?.dataset.value ?? null,
    dial: document.querySelector('#row-palette .hue-dial').value,
    says: document.querySelector('#row-palette .hue-says').textContent,
    note: document.getElementById('note-palette').textContent,
    reset: !document.querySelector('#row-palette .row-reset').hidden,
    sent: window.__calls.filter(([c]) => c === 'set_palette').map(([, a]) => a.palette),
  };
}"""


RIVERS_RUN = "document.querySelector('.set-stage').getAnimations({ subtree: true }).some((a) => a.animationName === 'st-flow' && a.playState === 'running')"


def palette_studio(wall):
    """A palette (#616) recolours the page and the preview's Streams at once
    and saves once; the dial turns by keyboard, saves where it rests and says
    when a hue is too near the amber; the status colours never move; the app's
    word is worn; a refused save says why; Reset goes back to the default."""
    page = open_settings(wall, scheme="dark", init="window.__answers.set_palette = () => window.__refuse ? Promise.reject(window.__refuse) : null;")

    def saved(times):
        """What shows once `times` saves were sent, and long enough after for one too many."""
        with contextlib.suppress(PlaywrightTimeout):
            page.wait_for_function("(n) => window.__calls.filter(([c]) => c === 'set_palette').length >= n", arg=times, timeout=10_000)
        page.wait_for_timeout(700)  # past wall.js PALETTE_SAVE_MS
        return page.evaluate(PALETTE_NOW)

    first = page.evaluate(PALETTE_NOW)
    wall.check([first["worn"], first["checked"], first["reset"], first["sent"]] == ["gray", "gray", False, []], "the default palette shows as chosen, unmarked", first)
    page.click("#row-palette [data-value=ocean]")
    sea = saved(1)
    wall.check([sea["worn"], sea["checked"], sea["reset"], sea["sent"]] == ["ocean", "ocean", True, ["ocean"]], "Ocean is worn, checked, marked and saved once", sea)
    wall.check(sea["wall"] != first["wall"] and sea["page"] != first["page"] and sea["now"] != first["now"], "the page and the preview's Streams change colour", [first["now"], sea["now"]])
    wall.check(sea["status"] == first["status"], "the colours that call you do not", sea["status"])
    wall.check(sea["glow"] == sea["lit"] != first["glow"], "the backdrop's light follows the seed", [first["glow"], sea["glow"], sea["lit"]])
    page.wait_for_function(f"!{RIVERS_RUN}")
    page.focus("#row-palette .hue-dial")
    start = int(sea["dial"])
    page.keyboard.press("ArrowRight")
    turned = saved(2)
    want = f"hue:{start + 1}"
    wall.check([turned["worn"], turned["sent"], turned["checked"]] == [want, ["ocean", want], None], "an arrow key turns the dial one degree, no named palette checked", turned)
    # A drag from inside the page: each step puts the save off again before its time can come.
    drag = page.evaluate("""async ([from, rivers]) => {
      const dial = document.querySelector('#row-palette .hue-dial'), steps = [];
      for (let hue = from; hue < from + 10; hue += 1) {
        dial.value = String(hue);
        dial.dispatchEvent(new Event('input', { bubbles: true }));
        await new Promise((next) => setTimeout(next)); // picks are taken one a turn
        steps.push([document.documentElement.dataset.palette === `hue:${hue}`, eval(rivers), window.__calls.filter(([c]) => c === 'set_palette').length]);
      }
      return steps;
    }""", [start + 2, RIVERS_RUN])
    wall.check(all(s == [True, False, 2] for s in drag), "a drag recolours the page at each step, saves none of them and keeps the preview's rivers in sight", drag)
    rested = saved(3)
    wall.check(rested["sent"][2:] == [f"hue:{start + 11}"], "and is saved once, where it rests", rested["sent"])
    page.fill("#row-palette .hue-dial", "77")
    near = saved(4)
    wall.check("accents stay gold" in near["says"] and near["gold"] == first["gold"], "a hue by the amber keeps the gold accents and says so", near)
    page.evaluate("window.__refuse = 'prefs.json is read-only'")
    page.click("#row-palette [data-value=rose]")
    no = saved(5)
    wall.check(no["note"] == "Not saved: prefs.json is read-only", "a refused save says why", no["note"])
    page.fill("#row-palette .hue-dial", "200")
    saved(6)
    page.focus("#row-palette .hue-dial")
    page.evaluate("window.__palette.onmessage('rose')")
    page.wait_for_timeout(100)
    kept = page.evaluate(PALETTE_NOW)
    wall.check([kept["worn"], kept["dial"]] == ["rose", "8"], "and the dial goes back to the hue the app kept, focused or not", kept)
    page.evaluate("window.__refuse = null")
    page.click("#row-palette .row-reset")
    back = saved(7)
    wall.check([back["worn"], back["checked"], back["reset"], back["note"], back["sent"][-1]] == ["gray", "gray", False, "", None] and back["wall"] == first["wall"], "Reset saves none chosen and wears the default", back)
    page.evaluate("window.__palette.onmessage('plum')")
    page.wait_for_timeout(100)
    told = page.evaluate(PALETTE_NOW)
    wall.check([told["worn"], told["checked"], len(told["sent"])] == ["plum", "plum", len(back["sent"])], "the app's word is worn and shown, not saved again", told)
    # In one task, so the pick is still unsaved when each comes; with no fade, which would put the pick off a frame.
    page.emulate_media(reduced_motion="reduce")
    page.evaluate("""() => {
      document.querySelector('#row-palette [data-value=forest]').click();
      window.__palette.onmessage('plum');
      window.__early = window.__calls.filter(([c]) => c === 'set_palette').length;
      window.dispatchEvent(new Event('blur'));
      window.__late = window.__calls.filter(([c]) => c === 'set_palette').length;
    }""")
    page.wait_for_timeout(700)
    last = page.evaluate(PALETTE_NOW)
    counts = page.evaluate("[window.__early, window.__late]")
    n = len(told["sent"])
    wall.check(last["worn"] == "forest" and last["sent"][-1] == "forest", "an older word from the app does not undo a pick not saved yet", last)
    wall.check([*counts, len(last["sent"])] == [n, n + 1, n + 1], "and leaving the window saves that pick at once, once", [counts, last["sent"]])
    page.close()


INK = """(hex) => {
  const c = document.getElementById('wc-ov'), px = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  let n = 0;
  for (let i = 0; i < px.length; i += 4) if (px[i + 3] === 255 && px[i] === r && px[i + 1] === g && px[i + 2] === b) n += 1;
  return n;
}"""


def palette_streams(wall):
    """Streams itself wears the palette (#616): its now line and label take
    the accent, its words and rules the tinted neutrals, while it shows, under
    reduced motion too, and when picked before it opens; Paper has a gold
    of its own, deep enough to read."""
    gold = "getComputedStyle(document.getElementById('water-clock')).getPropertyValue('--band-gold').trim()"
    # Once a frame in that ink is drawn, however busy the PC: how much of it there is, and of each other ink, in one read.
    drawn = lambda *inks: painted(page, f"((n) => n[0] > 500 && n)({json.dumps(inks)}.map((hex) => ({INK})(hex)))").json_value()  # noqa: E731
    for motion in ("no-preference", "reduce"):
        page = open_app(wall, 1920, 1000, scheme="dark", motion=motion)
        page.keyboard.press("t")
        painted(page, "document.querySelectorAll('#water-clock .src').length > 3")
        house = page.evaluate(gold)
        was = drawn(house)[0]
        page.evaluate("window.__palette.onmessage('ocean')")
        sea = page.evaluate(gold)
        now = drawn(sea, house)[::-1]
        wall.check(sea != house and was > 500 and now[0] == 0 and now[1] > 500, f"{motion}: the now line and its label turn with the accent", [house, was, sea, now])
        page.keyboard.press("t")
        page.wait_for_timeout(SETTLE_MS)
        page.evaluate("window.__palette.onmessage('paper')")
        page.keyboard.press("t")
        ink = page.evaluate(gold)
        back = [ink, *drawn(ink, house)[::-1]]
        wall.check(ink != house and back[1] == 0 and back[2] > 500, f"{motion}: picked while it was closed, it opens in it; Paper's gold is its own", back)
        page.close()


# A screenshot's rivers against the page beside them: for each row, the strongest contrast down each of
# 60 columns, the median of those; and the page's own colour.
RIVER_EDGES = """async (shot) => {
  const img = await createImageBitmap(await (await fetch(`data:image/png;base64,${shot}`)).blob());
  const c = Object.assign(document.createElement('canvas'), { width: img.width, height: img.height }).getContext('2d', { willReadFrequently: true });
  c.drawImage(img, 0, 0);
  const lin = (v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  const over = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  const plot = document.getElementById('wc-plot').getBoundingClientRect(), band = document.getElementById('wc-scroll').getBoundingClientRect();
  const page = lum(c.getImageData(Math.min(plot.right + 10, img.width - 1), band.top + 2, 1, 1).data);
  const rows = {};
  for (const src of document.querySelectorAll('#wc-band .src')) {
    const r = src.getBoundingClientRect();
    if (r.bottom > band.bottom || r.height < 8) continue;
    const best = [];
    for (let i = 1; i <= 60; i++) {
      const px = c.getImageData(Math.round(plot.left + plot.width * i / 62), Math.round(r.top), 1, Math.round(r.height)).data;
      let m = 0;
      for (let y = 0; y < px.length; y += 4) m = Math.max(m, over(lum(px.slice(y, y + 3)), page));
      best.push(m);
    }
    rows[src.querySelector('.nm')?.textContent ?? src.className] = +best.sort((a, b) => a - b)[30].toFixed(2);
  }
  const bg = (sel) => getComputedStyle(document.querySelector(sel)).backgroundColor;
  return { page: +page.toFixed(3), rows, same: bg('#water-clock') === getComputedStyle(document.documentElement).getPropertyValue('--wall-bg').replace(/#(..)(..)(..)/, (_, ...h) => `rgb(${h.slice(0, 3).map((x) => parseInt(x, 16)).join(', ')})`) };
}"""


WATER_IS_DARK = 9  # a river's median contrast with a light page: 3 to 5 in light water, about 13 in dark


def palette_light(wall):
    """Every palette's light twin (#975): Streams is light on it, on the wall's
    own ground, each river's edge 3:1 against it in the pixels drawn; the large
    portrait's words read; a switch while it shows repaints the water; and the
    picker's Dark and Light switch keeps the hue, by mouse and by keyboard."""
    import base64

    streams = "document.querySelectorAll('#water-clock .src').length > 3"

    def edges(page):
        page.wait_for_timeout(SETTLE_MS)
        return page.evaluate(RIVER_EDGES, base64.b64encode(page.screenshot()).decode())

    for worn in ("paper", "brown:light", "rose:light", "plum:light", "iris:light", "ocean:light", "forest:light", "hue:100:light"):
        page = wall.open(1920, 1000, 16, query=f"&palette={worn}")  # the demo's full day: a river nearly everywhere
        page.emulate_media(reduced_motion="reduce")
        page.keyboard.press("t")
        painted(page, streams)
        got = edges(page)
        off = {k: v for k, v in got["rows"].items() if not 3 <= v < WATER_IS_DARK}
        wall.check(got["page"] > 0.7 and got["same"] and len(got["rows"]) > 8 and not off, f"{worn}: Streams is light on the wall's own ground, its water too, every river's edge at 3:1", off or got)
        page.close()

    for worn in ("rose:light", "gray"):
        page = wall.open(1920, 1000, 6, query=f"&palette={worn}")
        page.locator(OPENER).first.click()
        page.wait_for_selector("#portrait[open]")
        got = page.evaluate("""() => {
          const c = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
          const lum = (v) => { c.fillStyle = v; c.fillRect(0, 0, 1, 1); const [r, g, b] = [...c.getImageData(0, 0, 1, 1).data].map((x) => (x /= 255) <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
          const over = (el, on) => { const [a, b] = [lum(getComputedStyle(el).color), lum(getComputedStyle(on).backgroundColor)].sort((x, y) => y - x); return +((a + 0.05) / (b + 0.05)).toFixed(2); };
          const dialog = document.getElementById('portrait'), out = {};
          for (const el of dialog.querySelectorAll('h2, .epithet, .voice')) out[el.className || el.tagName] = over(el, dialog);
          return out;
        }""")
        wall.check(len(got) == 3 and min(got.values()) >= 4.5, f"{worn}: the large portrait's name, epithet and voice read", got)
        page.close()

    page = wall.open(1920, 1000, 16)
    page.emulate_media(reduced_motion="reduce")
    page.keyboard.press("t")
    painted(page, streams)
    page.wait_for_timeout(SETTLE_MS)
    for scheme in ("light", "dark"):
        page.keyboard.press("Control+,")
        page.click(f".palette-schemes [data-value={scheme}]")
        page.keyboard.press("Escape")
        got = edges(page)
        rows = sorted(got["rows"].values())
        right = got["page"] > 0.7 and 3 <= rows[0] and rows[-1] < WATER_IS_DARK if scheme == "light" else got["page"] < 0.02
        wall.check(right and got["same"] and len(rows) > 8, f"picked with Streams open, {scheme} repaints page and water", got)
    page.close()

    page = open_settings(wall, scheme="dark", motion="reduce")
    look = """() => [document.documentElement.dataset.palette, document.documentElement.dataset.scheme ?? 'dark',
      ...document.querySelectorAll('#row-palette [role=radio][aria-checked=true] .choice-name, .palette-schemes [aria-checked=true]')].map((x) => x.textContent ?? x)"""
    page.click("#row-palette [data-value=ocean]")
    page.click(".palette-schemes [data-value=light]")
    page.wait_for_timeout(SETTLE_MS)
    got = page.evaluate(look)
    wall.check(got == ["ocean:light", "light", "Light", "Ocean"], "Light keeps the hue: ocean's own twin", got)
    page.focus(".palette-schemes [data-value=light]")
    page.keyboard.press("ArrowLeft")
    page.wait_for_timeout(SETTLE_MS)
    got = [page.evaluate(look), page.evaluate("document.activeElement.dataset.value")]
    wall.check(got == [["ocean", "dark", "Dark", "Ocean"], "dark"], "and Dark brings it back, by keyboard, the focus kept", got)
    page.focus(".palette-schemes [data-value=dark]")
    page.emulate_media(reduced_motion="no-preference")  # with the fade, whose wait once lost the second press
    page.evaluate("""() => { for (let i = 0; i < 2; i++) document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true })); }""")
    drawn(page)
    page.wait_for_timeout(SETTLE_MS)
    got = [page.evaluate(look), page.evaluate("[document.activeElement.dataset.value, document.activeElement.getAttribute('aria-checked')]")]
    wall.check(got == [["ocean", "dark", "Dark", "Ocean"], ["dark", "true"]], "two quick presses end where they started", got)
    page.evaluate("() => { document.querySelector('.palette-schemes [data-value=light]').click(); document.querySelector('#row-palette [data-value=rose]').click(); }")
    drawn(page)
    page.wait_for_timeout(700)  # past wall.js PALETTE_SAVE_MS: until the save the app's word is dropped
    got = page.evaluate(look)
    wall.check(got == ["rose:light", "light", "Light", "Rose"], "a card picked right after Light keeps Light", got)
    page.evaluate("window.__palette.onmessage('ocean')")
    page.wait_for_timeout(1200)
    page.emulate_media(reduced_motion="reduce")
    page.focus("#row-palette [data-value=ocean]")
    page.evaluate("window.__palette.onmessage('forest:light')")
    page.wait_for_timeout(SETTLE_MS)
    got = page.evaluate("[document.activeElement.dataset.value, document.activeElement.getAttribute('aria-checked'), document.activeElement.tabIndex]")
    wall.check(got == ["forest:light", "true", 0], "a palette from the app moves a held focus to the card now checked", got)
    page.click(".palette-schemes [data-value=dark]")
    page.fill("#row-palette .hue-dial", "300")
    page.click(".palette-schemes [data-value=light]")
    page.fill("#row-palette .hue-dial", "120")
    page.wait_for_timeout(700)
    got = [page.evaluate(look)[:3], calls(page, "set_palette")[-1]]
    wall.check(got == [["hue:120:light", "light", "Light"], ["set_palette", {"palette": "hue:120:light"}]], "the dial turns in the scheme shown, and that is what is saved", got)
    page.close()


def palette_everywhere(wall):
    """A saved palette dresses the wall from its first paint, light or dark
    whatever the system asks; the picker fits every width;
    under reduced motion a pick changes at once, with no fade."""
    for saved, scheme in (("forest", "dark"), ("paper", "light"), ("forest:light", "light")):
        page = open_app(wall, 1920, 1000, scheme="dark", init=f"window.__savedPalette = '{saved}';")
        got = page.evaluate("[document.documentElement.dataset.palette, getComputedStyle(document.documentElement).colorScheme]")
        wall.check(got == [saved, scheme], f"a saved {saved} dresses the wall, in a {scheme} scheme", got)
        page.close()
    for width in (1920, 954, 390):
        page = open_settings(wall, width=width, scheme="dark")
        got = page.evaluate("""() => {
          const row = document.getElementById('row-palette').getBoundingClientRect();
          const cards = [...document.querySelectorAll('#row-palette .choice-cards [role=radio]')].map((b) => b.getBoundingClientRect());
          const dial = document.querySelector('#row-palette .hue-dial').getBoundingClientRect();
          return { sideways: document.documentElement.scrollWidth > innerWidth, inside: [...cards, dial].every((r) => r.left >= row.left - 1 && r.right <= row.right + 1), cards: cards.length, under: dial.top >= Math.max(...cards.map((r) => r.bottom)) };
        }""")
        wall.check(got == {"sideways": False, "inside": True, "cards": 7, "under": True}, f"{width} px: a scheme's seven palettes fit with the dial under them", got)
        page.close()
    for motion, fades in (("no-preference", 1), ("reduce", 0)):
        page = open_settings(wall, scheme="dark", motion=motion)
        page.evaluate("() => { window.__fades = 0; const real = document.startViewTransition.bind(document); document.startViewTransition = (f) => { window.__fades += 1; return real(f); }; }")
        page.click("#row-palette [data-value=iris]")
        drawn(page)
        got = page.evaluate("[window.__fades, document.documentElement.dataset.palette]")
        wall.check(got == [fades, "iris"], f"{motion}: a pick {'fades' if fades else 'changes at once'}", got)
        page.close()


def settings_keys_and_place(wall):
    """Ctrl+, opens the page and Back returns to the same place on the wall;
    M hides the meter and brings it back, from the wall alone; no key of the
    wall's acts behind the page."""
    page = open_app(wall, 1000, 700, init=SETTINGS_ANSWERS + "window.__layout = 'B';")
    pick(page, "comfortable")  # chosen, so the wall may scroll: Auto's never does
    page.wait_for_timeout(SETTLE_MS)
    page.evaluate("scrollTo(0, 400)")
    was = page.evaluate("scrollY")
    said = "[[...document.querySelectorAll('#room-toast .rt-text')].map((e) => e.textContent), document.getElementById('live').textContent]"
    page.keyboard.press("m")
    page.wait_for_timeout(100)
    hid = page.evaluate(said)
    page.keyboard.press("m")
    page.wait_for_timeout(100)
    back = page.evaluate(said)
    wall.check(hid[0] == ["The meter is hidden. Press M to bring it back."] and back == [[], "The meter is back"],
               "hidden, it says how to bring it back; back, only a screen reader is told (#1177)", [hid, back])
    page.keyboard.press("m")
    page.wait_for_timeout(100)
    page.locator("#room-toast .rt-close").focus()
    page.keyboard.press("m")
    page.wait_for_timeout(100)
    kept = page.evaluate("[document.activeElement.id || document.activeElement.tagName, document.querySelectorAll('#room-toast .rt-item').length]")
    wall.check(kept == ["wall", 0], "M pressed in the meter's own message: the message goes and the focus stays on the wall", {"got": kept, "expected": ["wall", 0]})
    sent = "window.__calls.filter(([c]) => c === 'set_meter_shown').map(([, a]) => a.on)"
    wall.check(page.evaluate(sent) == [False, True, False, True], "M hides the meter, then brings it back", page.evaluate(sent))
    page.keyboard.press("Control+,")
    page.wait_for_selector("#settings:not([hidden]) #row-ping:not([hidden])")
    page.focus("#row-ping .tog")
    view = "[document.body.dataset.view ?? null, document.querySelector('#needs-room')?.checkVisibility() ?? null, document.querySelector('dialog[open]')?.id ?? null]"
    before = page.evaluate(view)
    for key in ("m", "n", "a", "t", "Control+Alt+l"):
        page.keyboard.press(key)
    page.wait_for_timeout(100)
    got = [page.evaluate(sent), page.evaluate(view) == before, page.evaluate("!document.getElementById('settings').hidden")]
    wall.check(got == [[False, True, False, True], True, True], "with the page open, M, N, A, T and Ctrl+Alt+L do nothing", got)
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    now = page.evaluate("scrollY")
    wall.check(was > 0 and now == was, "Escape returns to the wall where it was scrolled to", [was, now])
    page.close()


READS = """() => {
  const c = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const rgba = (v) => { c.clearRect(0, 0, 1, 1); c.fillStyle = v; c.fillRect(0, 0, 1, 1); return [...c.getImageData(0, 0, 1, 1).data]; };
  const over = (a, b) => a.slice(0, 3).map((v, i) => v * a[3] / 255 + b[i] * (1 - a[3] / 255));
  const ground = (el) => { const up = []; for (let e = el; e; e = e.parentElement) up.unshift(rgba(getComputedStyle(e).backgroundColor)); return up.reduce((b, a) => over(a, b), [255, 255, 255]); };
  const lum = (v) => { const [r, g, b] = v.map((x) => { x /= 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  const bad = [];
  for (const el of document.querySelectorAll('#settings *')) {
    if (el.closest('.set-stage, svg, option, .visually-hidden') || !el.checkVisibility()) continue;
    const text = [...el.childNodes].some((n) => n.nodeType === 3 && n.data.trim()) || el.matches('input:not([type=range]), select');
    if (!text) continue;
    const g = ground(el);
    const got = ratio(over(rgba(getComputedStyle(el).color), g), g);
    if (got < 4.5) bad.push([el.className || el.tagName, Math.round(got * 100) / 100]);
  }
  for (const el of document.querySelectorAll('#settings :is(.tog, .seg, .sel-control, .text-control, .search-input)')) {
    const got = ratio(rgba(getComputedStyle(el).borderTopColor).slice(0, 3), ground(el.parentElement));
    if (got < 3) bad.push([`edge of ${el.className}`, Math.round(got * 100) / 100]);
  }
  return bad;
}"""


def settings_accessible(wall):
    """Every word on the page reads at 4.5:1 and every control's edge at 3:1
    in both schemes (WCAG 1.4.3, 1.4.11); at 420 px each control is 24 px or
    more (2.5.8); under reduced motion nothing on the page moves, and the
    preview's characters stand still."""
    for scheme in ("dark", "light"):
        page = open_settings(wall, scheme=scheme, motion="reduce")
        bad = page.evaluate(READS)
        wall.check(bad == [], f"{scheme}: the page's words read at 4.5:1, its controls' edges at 3:1", bad)
        page.click("#row-voices_mode [data-value=everyone]")
        page.wait_for_timeout(150)
        moving = page.evaluate("""[document.getElementById('settings').getAnimations({ subtree: true }).length,
          [...document.querySelectorAll('.set-stage video')].filter((v) => !v.paused).length, document.querySelectorAll('.set-stage video').length]""")
        wall.check(moving == [0, 0, 2], f"{scheme}: under reduced motion nothing moves, the two orchestrators stand still", moving)
        page.close()
    page = open_settings(wall)
    page.click("#row-voices_mode [data-value=everyone]")
    page.wait_for_function("[...document.querySelectorAll('.set-stage video')].every((v) => !v.paused)")
    rings = page.evaluate("document.querySelector('.set-stage').getAnimations({ subtree: true }).filter((a) => a.animationName === 'st-wave').map((a) => a.effect.getComputedTiming().endTime)")
    wall.check(len(rings) == 15 and max(rings) <= 5000, "with motion the orchestrators' loops play, and the speaking rings stop within 5 s (WCAG 2.2.2)", rings[:3])
    page.close()
    page = open_settings(wall, 420, 900)
    small = page.evaluate("[...document.querySelectorAll('#settings :is(button, input, select, a)')].filter((e) => e.checkVisibility()).map((e) => [e.className, e.getBoundingClientRect()]).filter(([, b]) => Math.min(b.width, b.height) < 24).map(([c, b]) => [c, b.width, b.height])")
    wall.check(small == [], "at 420 px every control is 24 px or more", small)
    page.close()


TIP_STATES = {  # what opens each place that has buttons, from the wall
    "the wall": [],
    "a card's menu": ["#wall > .card .menu:not([hidden])"],
    "Streams, one pinned": ["#day-pill", "#water-clock .src[data-key^='r:']"],
    "Needs you": ["#needs-pill"],
    "Needs you in two rooms": ["#needs-pill"],
    "Needs you side by side": [],
    "the Ledger": ["#ledger-open"],
    "Open work": ["#work-open"],
    "What's new": ["#whatsnew-open"],
    "Settings": ["#settings-open"],
    "a session's view": ["#wall > .card .look:not([hidden])"],
}
TIP_LAYOUTS = {"Needs you in two rooms": "B", "Needs you side by side": "D"}  # the rest in E, the default
# What can be pressed and is in view: the ones that still have the browser's tooltip, or stand in something that has it; the ones
# with no words to see and no tooltip; and, of each kind of element that has a tooltip, a point on the ones nearest the window's four edges.
TIPPED = """() => { const seen = (e) => { const r = e.getBoundingClientRect(); return e.checkVisibility({ visibilityProperty: true }) && r.width > 0 && r.left < innerWidth && r.right > 0 && r.top < innerHeight && r.bottom > 0; };
  const words = (e) => { const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); while (w.nextNode()) { const at = w.currentNode.parentElement; if (w.currentNode.data.trim() && at.checkVisibility() && !at.closest('.visually-hidden, kbd, svg')) return true; } return false; };
  const press = [...document.querySelectorAll('button, a[href], [role=button], input[type=button], summary')], name = (e) => e.id || [e.className?.baseVal ?? e.className, e.getAttribute('aria-label')].join(': ');
  const kinds = Object.groupBy([...document.querySelectorAll('[data-tip]')].filter(seen), (e) => (e.closest('.card') || !e.id ? e.classList[0] ?? e.dataset.value ?? e.tagName : e.id)), box = (e) => e.getBoundingClientRect(), edges = [(r) => r.left, (r) => -r.right, (r) => r.top, (r) => -r.bottom];
  const outer = Object.values(kinds).flatMap((all) => [...new Set(edges.map((far) => all.reduce((a, b) => (far(box(b)) < far(box(a)) ? b : a))))]);
  let n = 0;
  return { browser: [...document.querySelectorAll('[data-tip], button, a[href], [role=button]')].filter((e) => e.closest('[title]')).map(name),
    mute: press.filter((e) => seen(e) && !words(e) && !e.dataset.tip && !e.closest('.wc-plot, #clock')).map(name),
    at: outer.flatMap((e) => { const r = e.getBoundingClientRect();
      for (const [x, y] of [[0.5, 0.5], [0.1, 0.5], [0.9, 0.5], [0.5, 0.1], [0.5, 0.9]].map(([a, b]) => [r.left + r.width * a, r.top + r.height * b]))
        if (document.elementFromPoint(x, y)?.closest('[data-tip]') === e) { e.dataset.probe = ++n; return [[n, name(e), x, y]]; }
      return []; }) }; }"""


# Every text in reach that an ellipsis or a clamp cuts now, its whole words, and a point on it; one in something with words of its own aside.
CUT = """() => { let n = 0; return [...document.querySelectorAll('body *')].flatMap((e) => {
  if (e.closest('svg, .visually-hidden, .tip-box, [data-tip]') || e.clientWidth <= 1 || !e.checkVisibility({ visibilityProperty: true })) return [];
  const s = getComputedStyle(e), lines = s.webkitLineClamp !== 'none';
  if (s.overflowX === 'visible' || !(lines ? e.scrollHeight > e.clientHeight + 6 : s.textOverflow !== 'clip' && e.scrollWidth > e.clientWidth)) return [];
  const r = e.getBoundingClientRect(), x = r.left + Math.min(r.width / 2, 60), y = r.top + Math.min(r.height / 2, 9);
  if (!e.contains(document.elementFromPoint(x, y))) return [];
  e.dataset.cut = ++n; return [[n, e.className, (e.closest('[data-tip-whole]') ?? e).textContent.trim(), x, y]]; }); }"""


def cut_texts(page):
    """Rest the pointer on each text that is cut now: how many there are, and those not said whole, in a box inside the window."""
    found, bad = page.evaluate(CUT), []
    for n, name, words, x, y in found:
        page.mouse.move(1, 1)
        page.wait_for_timeout(160)
        page.mouse.move(x, y)
        with contextlib.suppress(PlaywrightTimeout):
            page.wait_for_function("(n) => document.querySelector(`[data-cut='${n}']`).closest('[data-tip-on]') !== null", arg=str(n), timeout=1500)
        tip = page.evaluate(browser_suite.TIP)
        if not tip or not tip["whole"] or " ".join(tip["says"].split()) != " ".join(words.split()):
            bad.append([name, words, tip])
    return [name for _, name, *_ in found], bad


def tooltips_at(wall, width):
    """#1127: every button with no words to read says what it is in the app's tooltip, on every view and in every drawer; none keeps
    the browser's own; text that is cut off is said whole; and each tooltip is whole inside the window."""
    for state, steps in TIP_STATES.items():
        page = open_app(wall, width, 1000, motion="reduce", init=f"window.__layout = '{TIP_LAYOUTS.get(state, 'E')}';")
        page.evaluate("(text) => window.__needs.onmessage({ path: 'C:/demo/needs-you.md', text, problem: null })", (ROOT / "scripts/fixtures/needs-demo.md").read_text())
        for step in steps:
            page.evaluate("(s) => document.querySelector(s).click()", step)
            page.wait_for_timeout(SETTLE_MS)
        got = page.evaluate(TIPPED)
        wall.check(got["browser"] == [], f"{state} at {width}: nothing to press has the browser's own tooltip", got["browser"])
        wall.check(got["mute"] == [], f"{state} at {width}: a button without words has a tooltip", got["mute"])
        bad = []
        for n, name, x, y in got["at"]:
            on = "(n) => document.querySelector(`[data-probe='${n}']`)?.matches('[data-tip-on]') ?? false"
            page.mouse.move(x, y)
            page.wait_for_timeout(160)
            if not page.evaluate(on, str(n)):  # the first of all, or one that lay under the last one's tooltip
                page.mouse.move(1, 1)
                page.wait_for_timeout(160)
                page.mouse.move(x, y)
                with contextlib.suppress(PlaywrightTimeout):
                    page.wait_for_function(on, arg=str(n), timeout=1500)
            tip = page.evaluate(browser_suite.TIP) if page.evaluate(on, str(n)) else None
            if not tip or not tip["whole"]:
                bad.append([name, x, y, tip])
        some = len(got["at"]) > 0 or state == "a session's view"  # whose buttons all have words
        wall.check(some and not bad, f"{state} at {width}: each of {len(got['at'])} tooltips shows, whole, inside the window", bad)
        cut, bad = cut_texts(page)
        wall.check(not bad and (state != "the wall" or len(cut) > 1), f"{state} at {width}: each of {len(cut)} texts that are cut is said whole", bad or cut)
        page.close()


def tooltips_wide(wall):
    tooltips_at(wall, 1920)


def tooltips_narrow(wall):
    tooltips_at(wall, 945)


def tooltip_cut(wall):
    """#1127: text that is cut, where the demo's own is short: every density, a long answer on a card, a long path in Settings; text that
    fits says nothing; and the keyboard reads a card's whole reply in its session view."""
    long = "Error: no tmux window named Hephaestus in the fleet session, so nothing was selected; " * 4
    for density in ("comfortable", "compact"):
        page = open_app(wall, 945, 1000, motion="reduce")
        pick(page, density)
        page.wait_for_timeout(SETTLE_MS)
        page.evaluate("(s) => window.__channel.onmessage(s)", {**page.snapshot, "sessions": [{**s, "reply": {**s["reply"], "text": long[:300]}} if s.get("reply") else s for s in page.snapshot["sessions"]]})
        page.evaluate("(t) => { for (const n of document.querySelectorAll('#wall > .card .note')) n.textContent = t; }", long)  # an action's answer
        page.wait_for_timeout(SETTLE_MS)
        cut, bad = cut_texts(page)
        wall.check(not bad and {"reply"} | ({"note"} if density == "compact" else set()) <= set(cut), f"{density}: each of {len(cut)} texts that are cut is said whole, a long one too", [cut, bad])
        fits = page.evaluate("""() => { const e = [...document.querySelectorAll('#wall > .card :is(.name, .task)')].find((e) => e.textContent && e.checkVisibility() && e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight + 6 && e.contains(document.elementFromPoint(e.getBoundingClientRect().x + 5, e.getBoundingClientRect().y + 9)));
          const r = e.getBoundingClientRect(); return [r.x + 5, r.y + 9]; }""")
        page.mouse.move(1, 1)
        page.wait_for_timeout(200)
        page.mouse.move(*fits)
        page.wait_for_timeout(700)
        wall.check(page.evaluate(browser_suite.TIP) is None, f"{density}: text that can all be read says nothing more", page.evaluate(browser_suite.TIP))
        page.close()
    # A tool's long name on a full card, whose line beside the figure is in parts with no box around them.
    page = open_app(wall, 945, 1000, motion="reduce")
    pick(page, "comfortable")
    asks = crowd(8)
    for s in asks["sessions"]:
        if s["status"] == "needs_you":
            s["reason"] = "approve mcp__claude_ai_Google_Drive__download_file_content"
    page.evaluate("(s) => window.__channel.onmessage(s)", asks)
    page.wait_for_timeout(SETTLE_MS)
    page.evaluate("document.querySelectorAll('dialog[open]').forEach((d) => d.close())")
    page.wait_for_timeout(SETTLE_MS)
    cut, bad = cut_texts(page)
    boxless = page.evaluate("[...document.querySelectorAll('#wall > .card .ask .text')].some((e) => getComputedStyle(e).display === 'contents' && e.querySelector('[data-cut]'))")
    wall.check(boxless and not bad, "a permission that is cut on a full card is said whole", [boxless, cut, bad])
    page.close()
    # The ring around a portrait is a drawing: its arc has a tip too, and Escape is the page's again once the pointer has left.
    page = open_app(wall, 1920, 1000, motion="reduce", theme="dicebear")
    page.evaluate("(s) => window.__channel.onmessage(s)", {**page.snapshot, "sessions": [{**s, "background": {"agents": 2, "shells": 1}} for s in page.snapshot["sessions"]]})
    page.wait_for_timeout(SETTLE_MS)
    arc = page.evaluate("""() => { for (const e of document.querySelectorAll('#wall > .card .ring')) { const r = e.getBoundingClientRect(); for (let x = r.left + 1; x < r.right; x += 2) for (let y = r.top + 1; y < r.bottom; y += 2)
      if (document.elementFromPoint(x, y)?.closest('[data-tip]') === e) return [x, y]; } return null; }""")
    wall.check(arc is not None, "the pointer can reach an arc of the ring", arc)
    page.mouse.move(*arc)
    page.wait_for_timeout(900)
    tip = page.evaluate(browser_suite.TIP)
    near = tip and page.evaluate("([x, y]) => { const b = document.querySelector('.tip-box').getBoundingClientRect(); return Math.hypot(Math.max(b.left - x, 0, x - b.right), Math.max(b.top - y, 0, y - b.bottom)); }", arc)
    wall.check(bool(tip) and tip["says"].startswith("Background work") and tip["whole"] and near < 120, "an arc of the ring says what it is, beside the ring", [tip, near])
    page.close()
    # A row that J leaves is a row again, with its title cut, under a pointer that never left it.
    page = open_app(wall, 945, 1000, motion="reduce", init="window.__layout = 'D';")
    todo = "# Needs you\n\n## Now\n\n" + "\n".join(f"- **Item {i}: a title long enough to run past the end of its row in the inbox, by quite a lot of words, so that it is cut {i}.** Some detail." for i in range(4))
    page.evaluate("(text) => window.__needs.onmessage({ path: 'C:/demo/needs-you.md', text, problem: null })", todo)
    page.evaluate("document.querySelector('#needs-pill').click()")
    page.wait_for_timeout(SETTLE_MS)
    for _ in range(12):  # past the sessions that wait, which stand first
        if page.evaluate("document.querySelector('.ny-item.is-focused') !== null"):
            break
        page.keyboard.press("j")
        page.wait_for_timeout(100)
    page.wait_for_timeout(300)
    title = "() => { const q = [...document.querySelectorAll('.ny-item')].find((e) => e.checkVisibility() && (!window.__row || e === window.__row) && (window.__row || e.classList.contains('is-focused'))); window.__row = q; const t = q.querySelector('.ny-title'), r = t.getBoundingClientRect(); return [r.x + 30, r.y + 8, t.scrollWidth > t.clientWidth]; }"
    x, y, was = page.evaluate(title)
    page.mouse.move(x, y)
    page.wait_for_timeout(700)
    page.keyboard.press("j")
    page.wait_for_timeout(300)
    for i in range(3):
        page.mouse.move(x + 2 * i, y)
    page.wait_for_timeout(700)
    got = [was, page.evaluate(title), page.evaluate(browser_suite.TIP)]
    wall.check(not was and got[1][2] and bool(got[2]) and got[2]["says"].startswith("Item ") and got[2]["box"][2] - got[2]["box"][0] > 330, "a title that a key leaves cut says itself, in a box wider than a button's, to a pointer that stayed on it", got)
    page.close()
    page = open_settings(wall, 945, 1000)
    path = "C:/Users/demo/Documents/" + "a-long-folder-name/" * 5 + "needs-you.md"
    page.evaluate("(t) => { for (const e of document.querySelectorAll('#settings .path-val')) e.textContent = t; }", path)
    page.evaluate("document.querySelector('#settings .path-box').scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(200)
    cut, bad = cut_texts(page)
    wall.check("path-box" in cut and not bad, "a long path in Settings is said whole", [cut, bad])
    page.close()
    page = open_app(wall, 945, 1000, motion="reduce")
    whole = page.evaluate("() => { const c = [...document.querySelectorAll('#wall > .card')].find((c) => { const r = c.querySelector('.reply'); return r.scrollHeight > r.clientHeight + 6; }); c.querySelector('.look').focus(); return c.querySelector('.reply').textContent; }")
    page.keyboard.press("Enter")
    page.wait_for_timeout(SETTLE_MS)
    said = page.evaluate("() => { const m = document.querySelector('#portrait[open] .view-message')?.cloneNode(true); if (!m) return ''; m.querySelectorAll('.q-copy').forEach((b) => b.remove()); return [...m.querySelectorAll('p:not(li p), li')].map((e) => e.textContent).join(' ') || m.textContent; }")
    plain = lambda t: re.sub(r"[\s\u2022]+", " ", t)  # noqa: E731  the view sets a list as one
    wall.check(len(whole) > 40 and plain(whole) == plain(said), "Enter on a card's figure shows its whole reply to the keyboard", [whole, said])
    page.close()


def tooltip_rules(wall):
    """#1127, WCAG 1.4.13: over a redraw, in a dialog over the page and under one that opens, by keyboard and by pointer."""
    now = lambda: page.evaluate(browser_suite.TIP)  # noqa: E731
    page = open_app(wall, 945, 1000, motion="reduce")
    # A redraw: the same button drawn anew under the pointer keeps its tip; new words are said in place; a button that goes takes its tip along.
    browser_suite.tip(page, "#ledger-open")
    seen = page.evaluate("""async () => { const old = document.getElementById('ledger-open'), box = document.querySelector('.tip-box'), shut = []; box.addEventListener('toggle', (e) => shut.push(e.newState));
      const frame = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); const got = [], look = () => got.push([box.matches(':popover-open'), box.querySelector('span').textContent]);
      const fresh = old.cloneNode(true); fresh.removeAttribute('data-tip-on'); old.replaceWith(fresh); await frame(); look(); got.at(-1).push(fresh.matches('[data-tip-on]'));
      fresh.dataset.tip = 'Ledger: 3 new'; await frame(); look();
      let n = 0; const all = new MutationObserver((m) => (n += m.length)); all.observe(document.documentElement, { subtree: true, childList: true, attributes: true }); window.__channel.onmessage({}); await frame(); all.disconnect(); got.push(n < 500);
      fresh.hidden = true; await frame(); got.push([...document.querySelectorAll('.tip-box span')].some((e) => e.textContent === 'Ledger: 3 new')); return got; }""")
    wall.check(seen == [[True, "Ledger", True], [True, "Ledger: 3 new"], True, False], "a redraw under the pointer keeps the tip, new words show in it, and a button that goes takes it along", seen)
    page.close()
    page = open_app(wall, 945, 1000, motion="reduce")
    page.set_default_timeout(5000)
    # A key works while a tip shows, and a dialog that it opens over the page takes the tip away: the next Escape is the dialog's.
    tip = browser_suite.tip(page, "#split")
    page.mouse.move((tip["box"][0] + tip["box"][2]) / 2, (tip["box"][1] + tip["box"][3]) / 2, steps=8)  # on the tip, which holds it
    page.wait_for_timeout(300)
    wall.check(now() == tip, "the pointer rests on the tip", now())
    page.keyboard.press("n")
    page.wait_for_timeout(SETTLE_MS)
    modal = "document.getElementById('needs').matches(':modal')"
    got = [page.evaluate(modal), now()]
    page.mouse.move(5, 600)
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    wall.check(got == [True, None] and not page.evaluate("document.getElementById('needs').open"), "N over a tip opens Needs you and the tip goes; Escape then shuts Needs you", got)
    # In a dialog over the page the pointer can rest on the tip, and Escape hides the tip and leaves the dialog.
    page.evaluate("document.getElementById('ledger-open').click()")
    page.wait_for_timeout(SETTLE_MS)
    page.focus("#ledger .side-close")
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    by_key = now()
    page.keyboard.press("Escape")
    after = [page.evaluate("document.getElementById('ledger').open"), now()]
    wall.check(by_key is not None and by_key["whole"], "Tab in the Ledger names a button at once", by_key)
    wall.check(after == ([False, None] if by_key and by_key["key"] == "Esc" else [True, None]), "Escape there does what the tip says, or only hides it", [by_key, after])
    page.wait_for_timeout(SETTLE_MS)
    page.evaluate("document.getElementById('ledger').open || document.getElementById('ledger-open').click()")
    page.wait_for_timeout(SETTLE_MS)
    browser_suite.slid_in(page, "ledger")
    page.hover("#ledger .side-edge", position={"x": 9, "y": 200})
    tip = browser_suite.tip(page, "#ledger .side-expand")
    x, y = (tip["box"][0] + tip["box"][2]) / 2, (tip["box"][1] + tip["box"][3]) / 2
    page.mouse.move(x, y, steps=8)
    page.wait_for_timeout(400)
    rests = now()
    page.keyboard.press("Escape")
    kept = [page.evaluate("document.getElementById('ledger').open"), now()]
    wall.check(rests == tip and kept == [True, None], "over the Ledger the pointer rests on a tip, and Escape hides that alone", [tip, rests, kept])
    page.close()
    # A panel that its button opens lies over the tip that the keyboard brought: the tip goes, and one Escape shuts the panel.
    page = open_app(wall, 945, 1000, motion="reduce")
    page.evaluate("(v) => window.__ci.onmessage(v)", CI_RED)
    page.wait_for_selector("#ci-open:not([hidden])")
    page.focus("#ci-open")
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    by_key = now()
    panel = "document.getElementById('ci').matches(':popover-open')"
    page.keyboard.press("Enter")
    page.wait_for_timeout(SETTLE_MS)
    opened = [page.evaluate(panel), now()]
    page.keyboard.press("Escape")
    got = [by_key and by_key["of"], opened, page.evaluate(panel)]
    wall.check(got == ["ci-open", [True, None], False], "Enter on CI opens its panel and hides the tip; one Escape then shuts the panel", got)
    page.close()
    # A tip takes no press: one on it, over another button, presses that button and takes the tip away.
    page = open_app(wall, 1920, 1000, motion="reduce")
    page.set_default_timeout(5000)
    page.evaluate("() => { window.__pressed = []; addEventListener('click', (e) => window.__pressed.push(e.target.closest('button')?.className ?? e.target.className), true); }")
    aims = page.evaluate("""() => [...document.querySelectorAll('#wall > .card')].map((c) => [c.querySelector('.where[data-tip]'), c.querySelector('button.play')]).filter(([w, p]) => w?.checkVisibility() && p?.checkVisibility())
      .map(([w, p]) => { const a = w.getBoundingClientRect(), b = p.getBoundingClientRect(); return [a.left + 12, a.top + a.height / 2, b.left + b.width / 2, b.top + b.height / 2]; })""")
    for x, y, px, py in aims:  # the first card whose tip lies over its Play
        page.mouse.move(2, 2)
        page.wait_for_timeout(300)
        page.mouse.move(x, y)
        page.wait_for_function("document.querySelector('.where[data-tip-on]') !== null")
        left, top, right, bottom = now()["box"]
        if left < px < right and top < py < bottom:
            break
    page.mouse.move(px, py, steps=10)
    page.wait_for_timeout(500)
    over = now()
    page.mouse.down()
    page.mouse.up()
    got = [over and over["of"], page.evaluate("window.__pressed"), now()]
    wall.check(got[0] == "where" and len(got[1]) == 1 and "play" in got[1][0].split() and got[2] is None, "a press on a tip goes to the button under it, and hides the tip", got)
    page.close()
    # With motion on, the cards that change places leave a tip in the bar where it is: the browser finds the whole page under the pointer then.
    page = open_app(wall, 1920, 1000, init="window.__slides = 0; { const start = Document.prototype.startViewTransition; Document.prototype.startViewTransition = function (f) { window.__slides++; return start.call(this, f); }; }")
    page.evaluate("(s) => window.__channel.onmessage(s)", crowd(5))
    page.wait_for_timeout(1500)
    page.evaluate("window.__slides = 0")
    browser_suite.tip(page, "#settings-open")  # at the end of the bar, where new counts move nothing
    page.evaluate("() => { window.__lost = 0; const t = document.getElementById('settings-open'); new MutationObserver(() => (window.__lost += !t.matches('[data-tip-on]'))).observe(t, { attributeFilter: ['data-tip-on'] }); }")
    page.evaluate("(s) => window.__channel.onmessage(s)", crowd(6))
    page.wait_for_function("window.__slides > 0")
    page.wait_for_timeout(1500)
    got = [now(), page.evaluate("window.__lost")]
    wall.check(got[0] is not None and got[0]["of"] == "settings-open" and got[1] == 0, "a tip stays while the cards slide to new places", got)
    page.close()
    # A menu that a key opens while the pointer rests on its button: the tip goes, and one Escape shuts the menu.
    page = open_app(wall, 1920, 1000, motion="reduce")
    button = "#wall > .card .menu:not([hidden])"
    page.evaluate("(q) => document.querySelector(q).focus()", button)
    tip = browser_suite.tip(page, button)
    menu = "document.querySelector('#session-menu').checkVisibility()"
    page.keyboard.press("Enter")
    page.wait_for_timeout(SETTLE_MS)
    opened = [page.evaluate(menu), now()]
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    got = [tip["of"], opened, page.evaluate(menu)]
    wall.check(got == ["menu", [True, None], False], "a key that opens a menu under a resting pointer hides the tip; one Escape then shuts the menu", got)
    page.close()
    # A drawer that opens by itself beside the page takes nothing from the pointer: a session starts to need you.
    page = open_app(wall, 1920, 1000, motion="reduce")
    page.evaluate("(s) => window.__channel.onmessage(s)", crowd(3))
    page.wait_for_timeout(SETTLE_MS)
    tip = browser_suite.tip(page, "#settings-open")
    before = page.evaluate("document.getElementById('needs').open")
    page.evaluate("(s) => window.__channel.onmessage(s)", crowd(4))
    page.wait_for_timeout(SETTLE_MS)
    got = [before, page.evaluate("[document.getElementById('needs').open, document.getElementById('needs').matches(':modal')]"), now()]
    wall.check(got[:2] == [False, [True, False]] and got[2] is not None and got[2]["of"] == tip["of"], "a drawer that opens by itself beside the page leaves the tip where it is", got)
    page.close()
    # A tip scrolled out of sight with its button has no claim on Escape.
    page = open_app(wall, 1920, 420, motion="reduce")
    page.evaluate("(text) => window.__needs.onmessage({ path: 'C:/demo/needs-you.md', text, problem: null })", NEEDS_MANY)
    page.evaluate("document.getElementById('needs-pill').click()")
    page.wait_for_timeout(SETTLE_MS)
    browser_suite.slid_in(page, "needs")
    page.evaluate("[...document.querySelectorAll('#needs .ny-done')].find((b) => b.checkVisibility()).focus({ focusVisible: true })")
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    by_key = now()
    page.evaluate("""() => { let e = document.activeElement; while (e && !(e.scrollHeight > e.clientHeight + 40 && /auto|scroll/.test(getComputedStyle(e).overflowY))) e = e.parentElement; e.scrollTop = e.scrollHeight; }""")
    with contextlib.suppress(PlaywrightTimeout):  # the browser says so when it has the time
        page.wait_for_function("document.querySelector('[data-tip-on]') === null", timeout=10_000)
    gone = [page.evaluate("document.querySelector('[data-tip-on]') === null"), page.evaluate("document.activeElement.getBoundingClientRect().bottom < 0")]
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    wall.check(by_key is not None and gone == [True, True] and not page.evaluate("document.getElementById('needs').open"), "a tip scrolled away with its button is gone, and Escape shuts the drawer", [by_key, gone])
    page.close()


def main() -> int:
    handler = functools.partial(Quiet, directory=str(ROOT))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)  # a free port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.environ.get("KLEPSYDRA_CHROME") or None
        )
        # These cases measure the wall itself, so every page wears Amber Door,
        # the layout without status lanes; scripts/test_rooms_browser.py
        # checks the lanes of the other two.
        plain_page = browser.new_page

        def new_page(*args, **kwargs):
            page = plain_page(*args, **kwargs)
            page.add_init_script("window.__layout ??= 'E'; try { localStorage.getItem('klepsydra.needs.layout') ?? localStorage.setItem('klepsydra.needs.layout', 'E'); } catch {}")
            return page

        browser.new_page = new_page
        wall = Wall(browser, server.server_address[1])
        cases = (
            fit,
            one_bar,
            queue_file_renders_as_text_and_copies,
            queue_file_copy_labels_and_failures,
            queue_file_says_when_it_cannot_follow,
            queue_file_follows_the_app,
            theme_renames_the_queue_file_keeper,
            grows,
            never_scrolls_comfortable,
            groups_pack_before_cards_shrink,
            cards_read_comfortable,
            cards_read_compact,
            cards_read_brief,
            picks_alike_1280,
            picks_alike_1920,
            fold_spares_the_busy,
            fold_opens_and_shuts,
            fit_keeps_focus_and_stop,
            fit_with_scrollbars,
            arrival_shows_no_scrollbar,
            auto_names_what_it_measured,
            wall_never_scrolls_700,
            wall_never_scrolls_960,
            wall_never_scrolls_1280,
            wall_never_scrolls_1920,
            wall_never_scrolls_2560,
            wall_fits_while_dragged,
            cards_take_the_table,
            cards_fill_with_nobody_leading,
            cards_beside_a_drawer,
            cards_hold_still,
            cards_fill_odd_windows,
            one_card_shrinks_no_wall,
            frame_passes_behind_him,
            bar_clears_the_ring,
            served_lead_card_spans,
            bar_of_comfortable,
            note_clear_of_exchange,
            ledger_line_clear_of_text,
            receipt_text,
            partial_mark,
            chip_name,
            browser_chip,
            drawer_opens_and_returns_focus,
            drawer_tables,
            drawer_states,
            faces_in_the_ledger,
            drawer_follows_snapshots,
            portrait_dialog,
            session_view,
            chat_in_the_view,
            chat_keeps_its_place,
            chat_markdown_350,
            chat_markdown_1920,
            session_split,
            session_split_ends,
            idle_loop,
            idle_loop_beside,
            orchestrator_pinned,
            orchestrator_handover,
            hero_leaves_no_hole,
            waves_move_again_once_shown,
            portrait_moves,
            hero_comes_back_from_compact,
            hero_loop_by_size,
            second_hero_wakes,
            hero_survives_rooms,
            resized_away,
            density_picked_in_room,
            hero_arrives_scaled,
            portrait_outlives_card,
            hero_takes_the_room,
            workers_at_one_scale,
            tight_cards_give_and_take,
            figure_stands_on_its_card,
            orchestrator_as_large_as_they,
            his_card_keeps_its_parts,
            glow_behind_the_figure,
            few_words_show_the_figure,
            chip_costs_no_row,
            row_gap_by_its_figures,
            rows_follow_a_change_of_kind,
            band_clear,
            his_ring_is_seen,
            comfortable_fits,
            arrival_once,
            slim_portrait_fits,
            dialog_backdrop_only,
            compact_look_on_face,
            ask_keeps_the_tool_name,
            long_tool_stays_in_card,
            dialog_caption_fits,
            menu_shown_only_where_it_acts,
            one_click_or_key_never_ends,
            deliberate_end_sends_once,
            double_click_never_confirms,
            end_sits_away,
            menu_keeps_its_focus,
            menu_keeps_its_items,
            menu_off_until_the_call_answers,
            undo_sends_nothing,
            stray_enter_on_undo_undoes,
            interrupt_sends_once,
            end_cancelled_when_the_session_ends,
            wrapup_cards_and_bar,
            wrapup_demo_in_browser,
            end_all_ready,
            wrapup_after_every_end,
            reply_buttons,
            bulk_end_waits_on_ready,
            wrapup_dialogs_close_on_change,
            native_flag_reaches_the_cards,
            one_click_or_key_never_ends_all,
            empty_state,
            fleet_health,
            one_line_toolbar,
            new_session_menu,
            ended_only,
            narrow_window_keeps_cards_inside,
            long_folder_fits,
            reveal_density,
            separate_notes,
            launch_note_outlives_empty_state,
            one_launch_at_a_time,
            cleared_link_waits,
            stale_focus_never_reveals,
            reveal_race,
            views_stay_on_top,
            arrival_is_an_event,
            reveal_does_not_arrive,
            bar_follows_empty_state,
            launch_dir_follows_prefs,
            browser_hides_app_actions,
            landmarks,
            ledger_docks_wide_and_is_a_dialog_narrow,
            ledger_gives_auto_its_room,
            ledger_snaps_by_drag,
            a_drag_outlasts_the_updates,
            ledger_separator_snaps_by_keyboard,
            drawer_text_size,
            ledger_chip_opens_on_a_session,
            ledger_old_and_narrow_state,
            panels_reduced_motion,
            ledger_button_keeps_focus,
            ledger_reflows_at_every_size,
            github_links_open_through_the_app,
            ledger_reads_bounded,
            ledger_rolls_over_at_midnight,
            split_toggle,
            one_toast_no_header_shift,
            ci_watch,
            open_work,
            work_reflows_at_every_size,
            needs_reflows_at_every_size,
            work_icon_costs_no_row,
            themes_switch_live,
            gauge_opacity_slider,
            themes_keeper_and_portrait,
            themes_fit,
            gear_costs_no_height,
            theme_list_is_dark,
            theme_everywhere,
            ledger_back_from_settings,
            theme_save_flushes_and_says_when_refused,
            refused_saves_say_so,
            theme_first_paint,
            strip_first_paint,
            strip_keeper_states,
            theme_switch_commits_only_what_it_wore,
            theme_stale_load_leaves_the_choice,
            theme_file_that_never_answers,
            theme_retry_waits_before_loading,
            living_backdrop_and_arrival_motifs,
            amber_door_sidepanel,
            every_drawer,
            water_clock,
            water_clock_wheel,
            water_clock_line_under_mouse,
            water_clock_labels,
            calm_streams,
            compact_lines,
            compact_card,
            compact_ends,
            calm_empty_phone,
            compact_glide,
            calm_card,
            calm_moves,
            size_switch,
            size_per_view,
            labels_never_a_sliver,
            account_in_sight,
            account_at_every_branch,
            bar_keeps_menu_and_focus,
            bar_overflow,
            more_presses_what_it_holds,
            calm_ask,
            calm_bar,
            calm_ink,
            calm_flow,
            delegated_runs_named,
            water_clock_fits,
            water_clock_orchestrator,
            water_clock_orchestrator_handovers,
            settings_view,
            settings_rows_show_answers,
            settings_bound_controls,
            settings_preview_after_click,
            settings_by_hash,
            settings_late_read,
            settings_voices_settle,
            settings_text_and_reset,
            settings_keys_and_place,
            settings_accessible,
            settings_slow_theme,
            settings_over_today,
            settings_phone_wall_busy,
            settings_unread_row,
            settings_preview_motion,
            character_motion,
            settings_bulk_reset,
            settings_reset_refused,
            settings_headings_and_search,
            settings_keeps_needs_you,
            gauge_tray_after_hiding,
            palette_studio,
            palette_everywhere,
            palette_streams,
            palette_light,
            gauge_palette,
            tooltips_wide,
            tooltips_narrow,
            tooltip_rules,
            tooltip_cut,
        )
        only = browser_suite.chosen([case.__name__ for case in cases], sys.argv[1:])
        for case in cases:
            if case.__name__ in only:
                checked, began = wall.passed + wall.failed, time.monotonic()
                try:
                    case(wall)
                    if wall.passed + wall.failed == checked:
                        wall.check(False, f"{case.__name__} checks something", "no check ran")
                except Exception as exc:
                    traceback.print_exc(file=sys.stderr)
                    wall.check(False, f"{case.__name__} raised {type(exc).__name__}", str(exc))
                finally:
                    print(f"case {case.__name__} took {time.monotonic() - began:.1f} s", flush=True)
                    for ctx in list(browser.contexts):
                        for pg in list(ctx.pages):
                            if not pg.is_closed():
                                pg.close()
        browser.close()
    server.shutdown()
    return browser_suite.verdict(wall.passed, wall.failed)


if __name__ == "__main__":
    sys.exit(main())
