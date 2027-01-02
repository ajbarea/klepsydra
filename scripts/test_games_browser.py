"""The hidden box and its games, Pour and Escape, in a real browser (#1000), played by real clicks and keys on the real phone wall server, whose
engine deals the boards and gives Pour's hints.

    uv run -q --no-project --with playwright python -I scripts/test_games_browser.py [CASE... | --part K/N]

Needs what test_phone_browser.py and test_wall_browser.py need. The engine's own answer to a board is played through the page: that the page's
rules (games/rules.js) and the engine's (pour.rs) agree is seen, not said.
"""

import contextlib
import functools
import http.server
import itertools
import json
import os
import pathlib
import signal
import sys
import tempfile
import threading
from calendar import monthrange

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import browser_suite  # noqa: E402
import test_phone_browser as phone  # noqa: E402
import test_wall_browser as wall_suite  # noqa: E402
from test_phone_browser import wait_until  # noqa: E402

LARGE = {"lessons": 3, "tab": "large", "boards": {"large": {"number": 300}}}
SHOT = os.environ.get("KLEPSYDRA_GAMES_SHOT")  # a path stem: the box in the app, in both schemes
POOL = ".still-pool:visible"  # the one in sight: each view and each size of the page has one
SMALL = {"lessons": 3, "tab": "small", "boards": {"small": {"number": 12}}}
# Counts the frames the page asks for, and after how many of them a press has changed the picture: a count is the same on a slow machine.
FRAMES = """(() => {
  const ask = requestAnimationFrame;
  window.__frames = 0; window.__waits = [];
  window.requestAnimationFrame = (f) => ask((t) => { window.__frames += 1; f(t); });
  // The picture is read small, from the canvas itself.
  const eye = Object.assign(document.createElement('canvas'), { width: 160, height: 90 }).getContext('2d', { willReadFrequently: true });
  const see = () => { const c = document.querySelector('.box-play > canvas'); eye.clearRect(0, 0, 160, 90); if (c?.width) eye.drawImage(c, 0, 0, 160, 90); return eye.getImageData(0, 0, 160, 90).data.join(); };
  addEventListener('pointerdown', () => {
    if (!document.getElementById('box').open) return; // the pool's own press: there is no picture yet
    const was = see();
    const look = (n) => ask(() => (see() !== was || n > 12 ? window.__waits.push(n) : look(n + 1)));
    look(1);
  }, true);
})()"""
PERFECT = "Olympian! Perfect. Nobody can do it in fewer."  # what a board says that was solved in the fewest moves
NUMBERS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", *map(str, range(11, 99))]
ESCAPE = {"game": "escape", "escape": {"lessons": 3, "tab": "small", "boards": {"small": {"number": 12}}}}
STATE = """() => {
  const box = document.getElementById('box'), foot = box.querySelector('.box-foot');
  const shown = (e) => e.checkVisibility();
  return {
    open: box.open, tab: box.querySelector('.box-tab[aria-checked="true"]')?.textContent ?? null,
    jars: [...box.querySelectorAll('.box-jar')].map((b) => b.getAttribute('aria-label')),
    picked: [...box.querySelectorAll('.box-jar')].findIndex((b) => b.getAttribute('aria-pressed') === 'true'),
    foot: foot.innerText.replace(/\\s+/g, ' ').trim(), said: box.querySelector('[aria-live]').textContent,
    served: box.querySelectorAll('.box-guest.is-served').length, pause: shown(box.querySelector('.box-pause')) ? box.querySelector('.box-pause').innerText : null,
    focus: document.activeElement.getAttribute('aria-label') ?? document.activeElement.textContent, asked: shown(box.querySelector('.box-asked')) ? box.querySelector('.box-asked').textContent : null,
    kept: JSON.parse(localStorage.getItem('klepsydra.box') ?? 'null'),
  };
}"""


class Table(phone.Run):
    """The server with its fleet, and the pages opened on it."""

    def __init__(self, browser, folder):
        super().__init__()
        self.browser = browser
        self.snapshot = folder / "fleet.json"
        self.fleet()
        phone.write_day(folder / "klepsydra")
        self.server, self.addr = phone.start_server(self.snapshot)

    def fleet(self, asking=0):
        """The demo fleet with its first `asking` sessions waiting on the person, and no other."""

        def change(fleet):
            for i, s in enumerate(fleet["sessions"]):
                if i < asking:
                    s.update(status="needs_you", reason="Which of the two?")
                elif s["status"] == "needs_you":
                    s.update(status="working", reason=None)

        return phone.snapshot_file(self.snapshot, change)

    def calm(self):
        """No session waits on the person, whatever the case before left: in a part of the suite (--part) another one comes next."""
        if not phone.served_fleet(self.addr, self.fleet()):
            raise RuntimeError("the server does not serve the calm fleet")

    def page(self, width=1280, height=800, box=None, **context):
        ctx = self.browser.new_context(viewport={"width": width, "height": height}, **context)
        ctx.add_init_script(FRAMES)
        if box:
            ctx.add_init_script(f"localStorage['klepsydra.box'] ??= {json.dumps(json.dumps(box))}")
        page = ctx.new_page()
        page.wrong, page.asked_for = [], []
        page.on("pageerror", lambda e: page.wrong.append(str(e)))
        page.on("console", lambda m: page.wrong.append(m.text) if m.type == "error" else None)
        page.on("request", lambda r: page.asked_for.append(r.url))
        phone.opened(page, f"http://{self.addr}/")
        if not wait_until(page, "document.querySelectorAll('.card').length > 0", 15) and any("ERR_NETWORK_CHANGED" in m for m in page.wrong):
            print("  the network changed under an open, loaded again", file=sys.stderr)  # the PC's, not the page: Chromium drops what it was loading (#1233)
            page.wrong.clear()
            page.reload()
            wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
        wait_until(page, "document.querySelector('[data-view=\"day\"]')?.checkVisibility()", 5)
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        wait_until(page, "[...document.querySelectorAll('.still-pool')].find((p) => p.checkVisibility())?.checkVisibility()", 5)
        return page

    def play(self, *size, **more):
        """A page with the box open and a board on it."""
        page = self.page(*size, **more)
        page.locator(POOL).click()
        if not wait_until(page, "document.querySelectorAll('.box-jar, .box-head-of').length > 0", 30):  # a Large board takes its time on a busy machine
            raise RuntimeError(f"no board came in 30 s: {state(page)}")
        return page

    def done(self, page, what):
        self.check(not page.wrong, f"{what}: the page said no error", page.wrong)
        page.context.close()


def state(page):
    return page.evaluate(STATE)


def at_rest(page):
    """The frames the page asked for in each second, until one with hardly any: what still moves takes longer on a slow machine. At most 20."""
    asked = []
    while len(asked) < 20 and (not asked or asked[-1] > 2):
        before = page.evaluate("window.__frames")
        page.wait_for_timeout(1000)
        asked.append(page.evaluate("window.__frames") - before)
    return asked


def told(page, words):
    """Whether a screen reader hears `words`: the live region of the box holds them."""
    return wait_until(page, f"[...document.querySelectorAll('#box [aria-live], #box [role=status]')].some((e) => e.textContent.includes({json.dumps(words)}))", 5)


# The calendar as a person has it: its month, the day picked and what is said of it, and each day's own words.
DAYS = """() => {
  const box = document.getElementById('box'), q = (s) => box.querySelector(s), text = (s) => q(s).innerText.replace(/\\s+/g, ' ').trim();
  if (!q('.box-days')?.checkVisibility()) return null;
  return {
    month: q('.box-tablet .box-month').textContent, count: q('.box-count').textContent, picked: q('.box-date strong').textContent, says: q('.box-date span').textContent,
    row: [...box.querySelectorAll('.box-pick button')].filter((b) => b.checkVisibility()).map((b) => b.textContent), year: q('.box-shelf').checkVisibility() ? q('.box-shelf h3').textContent : null,
    days: Object.fromEntries([...box.querySelectorAll('.box-date-of')].map((b) => [b.dataset.day, b.getAttribute('aria-label')])), said: q(':scope > [aria-live]').textContent,
    focus: document.activeElement.getAttribute('aria-label') ?? document.activeElement.textContent, tab: q('.box-tab:last-child').textContent,
  };
}"""
TODAY = "(() => { const d = new Date(); return d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate(); })()"


def days(page):
    return page.evaluate(DAYS)


def calendar(page):
    """Open the calendar by its tab, and wait until it is there."""
    page.locator(".box-tab").last.click()
    wait_until(page, "document.querySelector('.box-days').checkVisibility()", 5)


def choose(page, day):
    """Pick `day` of the month on screen; a press on the one that is picked would open it."""
    cell = page.locator(f"[data-day='{day}']")
    if cell.get_attribute("tabindex") != "0":
        cell.click()


def play_day(page):
    """Play the day the calendar has picked: its board, and the number the engine was asked for."""
    asked = len([u for u in page.asked_for if "/pour/middle/" in u])
    page.locator(".box-pick .box-go").click()
    wait_until(page, "document.querySelector('.box-stage')?.checkVisibility() && document.querySelectorAll('.box-jar').length === 8", 15)
    page.wait_for_timeout(100)
    return int([u for u in page.asked_for if "/pour/middle/" in u][asked:][-1].split("/")[-1])


def tap(page, i):
    """A real press in the middle of jar `i`'s place, whatever is drawn over it."""
    r = page.locator(".box-jar").nth(i).bounding_box()
    page.mouse.click(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)


def way(page, size=None, number=None, jars=None):
    """The engine's shortest way for a board, or for `jars`."""
    return page.evaluate(
        """async ([size, number, jars]) => {
          jars ??= (await (await fetch(`/pour/${size}/${number}`)).json()).jars;
          return (await fetch('/pour/answer/' + jars.map((j) => j.join('')).join('-'))).json();
        }""",
        [size, number, jars],
    )


def solve(page, pours):
    for a, b in pours:
        tap(page, a)
        tap(page, b)


def first_time(t):
    """Nothing of it is loaded before; three small boards teach without a word, then the first Small one comes."""
    page = t.page()
    t.check(not [u for u in page.asked_for if "/games/" in u], "the wall asked for nothing of the box")
    page.locator(POOL).click()
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
    sizes = []
    for n in range(3):
        s = state(page)
        sizes.append(len(s["jars"]))
        t.check(s["foot"] == f"Board {n + 1} of 3" and s["tab"] is None, f"board {n + 1} explains itself: the words say only which it is", s)
        solve(page, way(page, "lesson", n))
        t.check(wait_until(page, "document.querySelector('.box-word')", 12), f"board {n + 1} is solved")
        s = state(page)
        t.check(s["foot"] == "Solved! Next board" and s["said"] == "Solved!", "the word stands alone: a board that teaches has no medal", [s["foot"], s["said"]])
        page.get_by_text("Next board").click()
        wait_until(page, "!document.querySelector('.box-word')", 5)
    page.wait_for_timeout(300)
    s = state(page)
    t.check(sizes == sorted(sizes) and s["tab"] == "Small" and s["kept"]["lessons"] == 3, "then the first small board", [sizes, s["tab"], s["kept"]["lessons"]])
    t.done(page, "first time")


LOCKS = """() => [...document.querySelectorAll('.box-tab')].map((b) => [b.textContent, b.getAttribute('aria-disabled') === 'true', (b.ariaDescription ?? '').includes('first three boards'), getComputedStyle(b, '::before').content !== 'none'])"""
# How far Close stands from the nearest other button of the box, in px.
ALONE = """() => {
  const r = (e) => e.getBoundingClientRect(), b = r(document.querySelector('.box-shut'));
  const far = (a) => Math.hypot(Math.max(0, a.left - b.right, b.left - a.right), Math.max(0, a.top - b.bottom, b.top - a.bottom));
  return Math.min(...[...document.querySelectorAll('#box button')].filter((e) => e.checkVisibility() && !e.matches('.box-shut, .box-jar, .box-head-of')).map((e) => far(r(e))));
}"""
REFUSED = "The other boards open once the first three are solved."


def first_three(t):
    """A game's other boards open once its first three are solved, and not before, whatever is tapped, pressed or kept (#1331)."""
    board = "document.querySelectorAll('.box-jar, .box-head-of').length"

    def press(page, name):
        r = page.get_by_role("radio", name=name).bounding_box()
        page.mouse.click(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)

    def again(page):
        page.reload()
        wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        page.locator(POOL).click()
        wait_until(page, f"{board} > 0", 10)

    def end(page, game, n):
        """Solve first board `n`, which is on screen."""
        if game == "pour":
            solve(page, way(page, "lesson", n))
        else:
            b, go = order(page, "lesson", n)
            for i in go:
                page.mouse.click(*spot(page, b, i, 0))
        t.check(wait_until(page, "document.querySelector('.box-word')", 12), f"{game}: board {n + 1} is solved", state(page)["foot"])

    for game, other in (("pour", "escape"), ("escape", "pour")):
        # Someone who played the other sizes before there was a lock: all of it is kept, and waits.
        mine = {"tab": "large", "boards": {"large": {"number": 300 if game == "pour" else 7}, "small": {"number": 12}}, "left": {"small": {"number": 5}}, "tally": {"large": {"solved": 4, "fewest": 2}}}
        for name, kept in (("a first visit", {"lessons": 0}), ("old boards kept", {**mine, "lessons": 0})):
            page = t.play(box={"game": game, **(kept if game == "pour" else {"escape": kept})})
            own = lambda: state(page)["kept"] if game == "pour" else state(page)["kept"]["escape"]  # noqa: E731
            asked = lambda: [u for u in page.asked_for if f"/{game}/" in u and "/lesson/" not in u and "/answer/" not in u]  # noqa: E731
            tag = f"{game}, {name}"
            for n in range(3):
                t.check(page.evaluate(LOCKS) == [[w, True, True, True] for w in ("Small", "Middle", "Large", "Today")], f"{tag}, board {n + 1}: each size is in sight, off, with its reason and a lock", page.evaluate(LOCKS))
                t.check(state(page)["foot"] == f"Board {n + 1} of 3" and state(page)["tab"] is None, f"{tag}: it says which board this is", state(page)["foot"])
                before = page.evaluate(f"{board}")
                for tab in ("Small", "Middle", "Large", "Today"):
                    press(page, tab)
                    t.check(state(page)["foot"] == f"{REFUSED} This is board {n + 1} of 3." and told(page, REFUSED), f"{tag}, board {n + 1}: a tap on {tab} says what opens it", state(page)["foot"])
                page.get_by_role("radio", name="Small").focus()
                for key in ("Enter", " ", "ArrowRight", "End"):
                    page.keyboard.press(key)
                t.check(state(page)["focus"] == "Today" and state(page)["tab"] is None, f"{tag}: the keys come to each and open none", [state(page)["focus"], state(page)["tab"]])
                page.get_by_role("button", name="Menu").click()
                new = page.get_by_role("menuitem", name="New board")
                t.check(new.get_attribute("aria-disabled") == "true" and "first three boards" in (new.get_attribute("aria-description") or ""), f"{tag}: nor is there a new board in the Menu, and it says why")
                new.click(force=True)
                page.keyboard.press("Escape")
                page.evaluate("document.querySelector('[data-first], .box-jar').focus()")
                page.keyboard.press("n")
                page.wait_for_timeout(150)
                t.check(not asked() and page.evaluate(f"{board}") == before, f"{tag}, board {n + 1}: no other board was even asked for", asked())
                if n == 1:  # shut and opened, then loaded again: the same board, not the size that was tapped
                    page.keyboard.press("Escape")
                    page.locator(POOL).click()
                    page.wait_for_timeout(200)
                    t.check(state(page)["foot"] == "Board 2 of 3", f"{tag}: shut and opened it is there again", state(page)["foot"])
                again(page)
                t.check(state(page)["foot"] == f"Board {n + 1} of 3" and page.evaluate(f"{board}") == before, f"{tag}: and so it is on a page loaded again", state(page)["foot"])
                end(page, game, n)
                if n == 2:
                    break
                at, kept_words = page.evaluate(PLACES), state(page)["foot"]
                press(page, "Large")
                s = state(page)
                t.check(s["foot"] == f"{kept_words} {REFUSED} This is board {n + 1} of 3." and page.evaluate(PLACES) == at and told(page, REFUSED), f"{tag}: after a solved one the words unfold under the row, and no button moves", s["foot"])
                if name == "a first visit":
                    page.get_by_role("button", name="Next board").click()
                else:  # shut and opened on a solved one, it goes on by itself
                    page.keyboard.press("Escape")
                    page.locator(POOL).click()
                wait_until(page, f"document.querySelector('.box-foot').innerText.trim() === 'Board {n + 2} of 3'", 5)
            t.check([row[1:] for row in page.evaluate(LOCKS)] == [[False, False, False]] * 4, f"{tag}: the third solved opens them at once", page.evaluate(LOCKS))
            if kept.get("tally"):
                got = {k: own()[k] for k in ("tab", "left", "tally")}
                t.check(got == {k: mine[k] for k in got} and own()["boards"]["large"]["number"] == mine["boards"]["large"]["number"] and own()["boards"]["small"] == mine["boards"]["small"], f"{tag}: nothing that was kept is lost", own())
                again(page)
                t.check(state(page)["tab"] == "Large" and own()["boards"]["large"]["number"] == mine["boards"]["large"]["number"], f"{tag}: and the size played before is there again", state(page)["tab"])
            else:
                page.get_by_role("button", name="Next board").click()
                t.check(wait_until(page, "document.querySelector('.box-tab[aria-checked=\"true\"]')?.textContent === 'Small'", 5), f"{tag}: the next board is a small one", state(page)["tab"])
                press(page, "Today")
                there = "document.querySelector('.box-days').checkVisibility()" if game == "pour" else "!document.querySelector('.box-word')"
                t.check(wait_until(page, f"document.querySelector('.box-tab[aria-checked=\"true\"]')?.textContent === 'Today' && {there}", 5), f"{tag}: and the day's board opens, or Pour's calendar", state(page)["tab"])
            page.get_by_role("button", name="Menu").click()
            page.get_by_role("menuitem", name="Play the first three boards").click()
            wait_until(page, "document.querySelector('.box-foot').innerText.trim() === 'Board 1 of 3'", 5)
            t.check(not any(row[1] for row in page.evaluate(LOCKS)) and own()["lessons"] == 3, f"{tag}: played again, they lock nothing", page.evaluate(LOCKS))
            page.locator(".box-which").click()
            page.get_by_role("menuitemradio", name=other.capitalize()).click()
            wait_until(page, f"{board} > 0", 5)
            t.check(all(row[1] for row in page.evaluate(LOCKS)) and state(page)["foot"] == "Board 1 of 3", f"{tag}: the other game's are its own, and still locked", page.evaluate(LOCKS))
            t.done(page, tag)
        late = {"lessons": 1, "tab": "large", "boards": {"large": mine["boards"]["large"], "lesson": {"number": 0}}}
        page = t.play(box={"game": game, **(late if game == "pour" else {"escape": late})})
        t.check(state(page)["foot"] == "Board 2 of 3", f"{game}: left at a size by a tap, it comes back to the first of the three that is not solved", state(page)["foot"])
        t.done(page, f"{game}, left by a tap")
        page = t.page(box={"game": game})
        page.route(f"**/{game}/*/*", lambda r: r.abort())
        page.locator(POOL).click()
        wait_until(page, "document.querySelector('.box-foot')?.innerText.startsWith('No board came')", 5)
        press(page, "Large")
        t.check(state(page)["foot"] == f"{REFUSED} Try again", f"{game}: a first board that did not come can still be asked for", state(page)["foot"])
        page.unroute(f"**/{game}/*/*")
        page.get_by_role("button", name="Try again").click()
        t.check(wait_until(page, f"{board} > 0", 5) and state(page)["foot"] == "Board 1 of 3", f"{game}: and comes", state(page)["foot"])
        page.wrong = [w for w in page.wrong if "ERR_FAILED" not in w]  # the request this test stopped
        t.done(page, f"{game}, no first board")


def close_alone(t):
    """On a phone Close stands by itself, so a tap that misses another button does not shut the box (#1331)."""
    for w, h in ((320, 568), (360, 640), (390, 844), (568, 320), (844, 390)):
        for game in ("pour", "escape"):
            for kept in ({"game": game}, {**LARGE, **ESCAPE, "game": game}):
                page = t.play(w, h, box=kept, has_touch=True, is_mobile=True)
                t.check(page.evaluate(ALONE) >= 12, f"{game} at {w}x{h}: Close stands 12 px or more from any other button", page.evaluate(ALONE))
                cut = page.evaluate("[...document.querySelectorAll('.box-head button')].filter((e) => e.checkVisibility() && (e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > innerWidth)).map((e) => e.textContent)")
                rows = page.evaluate("[...document.querySelectorAll('.box-head button')].filter((e) => e.checkVisibility()).map((e) => { const r = e.getBoundingClientRect(); return (r.top + r.bottom) / 2; }).sort((a, b) => a - b).filter((y, i, all) => !i || y - all[i - 1] > 12).length")
                t.check(not cut and rows <= (1 if h < 480 else 3 if w < 360 else 2), f"{game} at {w}x{h}: the bar takes no more rows than it did, and cuts no word", [cut, rows])
                t.done(page, f"{game} at {w}x{h}")
    for w, h in ((844, 390), (568, 320), (360, 640)):
        for game in ("pour", "escape"):
            page = t.play(w, h, box={"game": game}, has_touch=True, is_mobile=True)
            if game == "pour":
                solve(page, way(page, "lesson", 0))
            else:
                b, go = order(page, "lesson", 0)
                for i in go:
                    page.touchscreen.tap(*spot(page, b, i, 0))
            wait_until(page, "document.querySelector('.box-word')", 12)
            at = page.evaluate(PLACES)
            r = page.get_by_role("radio", name="Large").bounding_box()
            page.touchscreen.tap(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
            fits = page.evaluate("""() => {
              const r = (e) => e.getBoundingClientRect(), p = r(document.getElementById('box-line')), f = r(document.querySelector('.box-foot'));
              const clear = [...document.querySelectorAll('.box-foot button')].filter((b) => b.checkVisibility({ visibilityProperty: true })).every((b) => r(b).right <= p.left + 1 || r(b).left >= p.right - 1 || r(b).bottom <= p.top + 1 || r(b).top >= p.bottom - 1);
              return clear && p.top >= document.querySelector('.box-head').getBoundingClientRect().bottom && p.bottom <= f.bottom + 1 && p.left >= 0 && p.right <= innerWidth;
            }""")
            t.check(REFUSED in state(page)["foot"] and page.evaluate(PLACES) == at and fits, f"{game} at {w}x{h}: what opens the sizes has its room at the end of a board, and moves nothing", [state(page)["foot"], fits])
            t.done(page, f"{game} at {w}x{h}, a refusal at the end")
    for game in ("pour", "escape"):
        day = {"lessons": 3, "tab": "day"}
        kept = {"game": game, **(day if game == "pour" else {"escape": day})}
        if game == "pour":  # its day ends in the calendar
            page = t.page(360, 640, box=kept, has_touch=True, is_mobile=True)
            page.locator(POOL).click()
            wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10)
            t.check(page.evaluate(ALONE) >= 12, "pour: in the calendar Close stands 12 px or more from any other button", page.evaluate(ALONE))
            play_day(page)
        else:
            page = t.play(360, 640, box=kept, has_touch=True, is_mobile=True)
        end_day(page, game)
        s = state(page)
        if game == "pour":
            t.check(s["foot"].endswith("Calendar Show me") and s["focus"] == "Calendar" and page.evaluate(ALONE) >= 12, "pour: and at the end of the day's board, where the calendar is the way on", [s["foot"], s["focus"]])
            t.done(page, "pour, the end of the day")
            continue
        t.check("Another board" in s["foot"] and "Close" not in s["foot"] and page.evaluate("document.activeElement.matches('.box-shut')") and page.evaluate(ALONE) >= 12, f"{game}: and at the end of the day's board it is the only one, with the focus", [s["foot"], page.evaluate(ALONE)])
        t.done(page, f"{game}, the end of the day")


def end_day(page, game):
    """Solve the day's board, which is on screen."""
    number = int([u for u in page.asked_for if f"/{game}/" in u][-1].split("/")[-1])
    if game == "pour":
        solve(page, way(page, "middle", number))
    else:
        b, go = order(page, "middle", number)
        for i in go:
            page.touchscreen.tap(*spot(page, b, i, 0))
    wait_until(page, "document.querySelector('.box-word')", 12)


def fast_hands(t):
    """A whole large board tapped as fast as it goes: no tap is lost, though pours are still under way over the jars."""
    page = t.play(1920, 1080, box={**LARGE, "sound": True})
    pours = way(page, "large", 300)
    solve(page, pours[:5])
    t.check(state(page)["kept"]["boards"]["large"]["pours"] == 5, "ten taps at once make five pours", state(page)["kept"]["boards"]["large"]["pours"])
    solve(page, pours[5:])
    s = state(page)
    t.check(s["kept"]["boards"]["large"]["pours"] == len(pours) and s["kept"]["tally"] == {"large": {"solved": 1, "fewest": 1}}, "the engine's way solves it by the page's rules", s["kept"]["tally"])
    t.check(wait_until(page, "document.querySelector('.box-word')", 30), "the picture catches up")
    t.check(wait_until(page, "document.querySelectorAll('.box-guest.is-served').length === 8", 2), "every guest has their drink", state(page)["served"])
    waits = page.evaluate("window.__waits")
    t.check(waits and max(waits) <= 4, "something moves within four frames of a tap, 67 ms at 60 a second", waits)
    t.check(state(page)["foot"] == f"{PERFECT} Next board Show me", "the medal, how far from perfect, and the way on", state(page)["foot"])
    asked = at_rest(page)
    t.check(asked[-1] <= 2, "a still board asks for no frame, nor does the wall behind it", asked)
    t.done(page, "fast hands")


ROWS = """() => {
  const box = document.getElementById('box'), r = (e) => e.getBoundingClientRect(), jars = [...box.querySelectorAll('.box-jar')].map(r), guests = [...box.querySelectorAll('.box-guest')];
  const tops = [...new Set(jars.map((j) => Math.round(j.top)))], [left, right] = [Math.min(...jars.map((j) => j.left)), Math.max(...jars.map((j) => j.right))];
  const wide = (e) => { const range = document.createRange(); range.selectNodeContents(e); return e.childElementCount ? [r(e)] : [r(e), r(range)]; };
  const all = guests.map((g) => [g, ...g.querySelectorAll('*')].filter((e) => e.checkVisibility() && !e.closest('.visually-hidden')).flatMap(wide).filter((b) => b.width)).map((b) => ({ left: Math.min(...b.map((x) => x.left)), right: Math.max(...b.map((x) => x.right)), top: Math.min(...b.map((x) => x.top)), bottom: Math.max(...b.map((x) => x.bottom)) }));
  return {
    rows: tops.map((y) => jars.filter((j) => Math.round(j.top) === y).length), high: Math.round(jars[0].height), off: Math.round((left + right) / 2 - innerWidth / 2), wide: Math.round(right - left),
    beside: all.filter((g) => g.right < left || g.left > right).length, sides: [all.filter((g) => g.right < left).length, all.filter((g) => g.left > right).length],
    above: all.filter((g) => g.bottom <= Math.min(...jars.map((j) => j.top)) + 1).length, out: all.filter((g) => g.left < 0 || g.right > innerWidth || g.top < r(box.querySelector('.box-head')).bottom - 1 || g.bottom > innerHeight).length,
    meet: all.filter((a, i) => all.some((b, k) => k > i && a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom)).length,
    wants: guests.map((g) => g.getAttribute('aria-label') ?? g.textContent).filter(Boolean).length, names: [...box.querySelectorAll('.box-name')].filter((e) => e.checkVisibility()).length, guests: guests.length,
  };
}"""


def two_rows(t):
    """Never more than five jars in a row: on a wide screen the guests stand beside them, and a pour to the lower row loses no tap (#1315)."""
    boards = {"small": (12, [3, 3], 4), "middle": (5, [4, 4], 6), "large": (300, [5, 5], 8)}
    for size, (number, rows, guests) in boards.items():
        box = {"lessons": 3, "tab": size, "boards": {size: {"number": number}}}
        for w, h in ((1910, 873), (1280, 720), (960, 1030), (390, 844)):
            page = t.play(w, h, box=box, has_touch=w < 900)
            got = page.evaluate(ROWS)
            wide, name = w > 1000, f"{size} at {w}x{h}"
            t.check(got["rows"] == rows or (w < 900 and len(got["rows"]) > 1), f"{name}: rows of {rows[0]}", got["rows"])
            t.check(abs(got["off"]) <= 1, f"{name}: in the middle", got["off"])
            t.check(got["guests"] == guests and not got["out"] and not got["meet"] and got["wants"] == guests, f"{name}: every guest is there, and says what for", got)
            t.check(got["sides"] == [guests // 2] * 2 and got["names"] == guests if wide else got["above"] == guests, f"{name}: the guests are {'beside' if wide else 'above'} the jars", got)
            t.done(page, name)
    for w, h in ((1910, 873), (1020, 660)):
        for n in range(3):  # few jars: the shelves are as wide as they get
            page = t.play(w, h, box={"lessons": n})
            got = page.evaluate(ROWS)
            t.check(got["guests"] and not got["out"] and not got["meet"], f"board {n + 1} at {w}x{h}: its guests are on the screen, signs and all", got)
            t.done(page, f"board {n + 1} at {w}x{h}")
    page = t.play(1910, 873, box=LARGE)
    pours = way(page, "large", 300)
    low = [b for _, b in pours if b > 4]
    solve(page, pours)
    t.check(low and state(page)["kept"]["boards"]["large"]["pours"] == len(pours), f"{len(pours) * 2} taps at once, {len(low)} pours into the lower row: none is lost", state(page)["kept"]["boards"]["large"]["pours"])
    t.check(wait_until(page, "document.querySelector('.box-word')", 40), "and the picture catches up")
    t.done(page, "taps into the lower row")


# Each unit whose very middle is not its liquid's color, in a picture drawn with no symbols.
LIQUID_COLORS = """async () => {
  const [{ createScene }, { LIQUIDS }, { standing }] = await Promise.all(['scene', 'liquids', 'amphora'].map((m) => import(`/fleet/games/${m}.js`)));
  const jars = LIQUIDS.map((_, c) => [0, 3, 1, 6].map((d) => (c + d) % LIQUIDS.length));
  const out = [];
  for (const [w, h, dpr] of [[1500, 800, 1], [342, 520, 2]]) {
    const canvas = Object.assign(document.createElement('canvas'), { width: w * dpr, height: h * dpr });
    const scene = createScene(canvas, { still: () => false, marks: () => false, light: () => false, beat() {} });
    const boxes = scene.place(jars.length, { x: 0, y: 0, w, h }, dpr);
    scene.show({ jars, picked: -1, solved: false });
    for (let t = 1; scene.frame(t); t += 1 / 60) if (t > 9) throw new Error('it never rests');
    const g = canvas.getContext('2d', { willReadFrequently: true });
    jars.forEach((jar, i) => jar.forEach((c, u) => {
      const b = boxes[i], high = b.h / 1.08;
      const [x, y] = [(b.x + b.w / 2) * dpr, (b.y + high * (1.04 - (standing(u) + standing(u + 1)) / 2)) * dpr];
      const got = [...g.getImageData(x, y, 1, 1).data].slice(0, 3).map((v) => v.toString(16).padStart(2, '0')).join('');
      if (`#${got}` !== LIQUIDS[c].color) out.push(`${w}x${h}, ${LIQUIDS[c].name} as unit ${u + 1}: #${got}`);
    }));
  }
  return out;
}"""


def true_liquids(t):
    """Light and shadow leave the middle of every unit in its liquid's own color, whatever lies above and under it (#1369)."""
    page = t.play(box=LARGE)
    wrong = page.evaluate(LIQUID_COLORS)
    t.check(wrong == [], "the middle of each unit has its liquid's exact color, on a wide board and on a phone's", wrong)
    t.done(page, "the liquids' colors")
    # What the picture keeps between two frames is let go as the box is shut, and made again when it is opened.
    made = "() => { const all = window.__canvases = [], was = document.createElement; document.createElement = function (...a) { const e = was.apply(this, a); if (a[0] === 'canvas' && new Error().stack.includes('/games/scene.js')) all.push(e); return e; }; }"
    kept = "window.__canvases.filter((c) => !c.isConnected).reduce((n, c) => n + c.width * c.height * 4, 0) / 1e6"
    look = "document.querySelector('.box-play > canvas').toDataURL()"
    page = t.page(1920, 1080, box=LARGE)
    page.evaluate(made)
    page.locator(POOL).click()
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 30)
    page.wait_for_timeout(300)
    page.keyboard.press("1")
    page.wait_for_timeout(50)
    had, left = page.evaluate(f"async () => {{ const had = {kept}; document.getElementById('box').close(); await new Promise((ok) => setTimeout(ok, 300)); return [had, {kept}]; }}")
    t.check(had > 10 and left < had / 10, "shut while a jar is still on its way up, too", [round(had, 1), round(left, 1)])
    t.done(page, "shut in a move")
    page = t.page(1920, 1080, box=LARGE, reduced_motion="reduce")
    page.evaluate(made)
    page.locator(POOL).click()
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 30)
    page.wait_for_timeout(300)
    page.keyboard.press("1")
    page.wait_for_timeout(300)
    page.keyboard.press("1")
    page.wait_for_timeout(300)
    had, was = page.evaluate(kept), page.evaluate(look)
    page.evaluate("document.getElementById('box').close()")
    page.wait_for_timeout(300)
    left = page.evaluate(kept)
    t.check(had > 10 and left < had / 10, "shut, the box lets go of the pictures Pour keeps", [round(had, 1), round(left, 1)])
    page.locator(POOL).click()
    wait_until(page, "document.querySelector('.box-play > canvas').checkVisibility()", 10)
    page.wait_for_timeout(600)
    t.check(page.evaluate(look) == was, "and opened again the board looks as it did")
    t.fleet(1)
    wait_until(page, "document.querySelector('.box-pause').checkVisibility()", 10)
    page.get_by_text("Keep playing").click()
    page.keyboard.press("1")
    page.wait_for_timeout(300)
    page.keyboard.press("1")
    page.wait_for_timeout(300)
    t.check(page.evaluate(look) == was, "as it does after the card of an agent that waits, which lets go of them too")
    t.fleet(0)
    page.evaluate("document.getElementById('box').close()")
    page.wait_for_timeout(300)
    here = page.evaluate("document.documentElement.dataset.scheme ?? 'dark'")
    other = "dark" if here == "light" else "light"
    left = page.evaluate(kept)  # with what an earlier opening dropped, which this list alone still holds
    page.evaluate("(to) => void (document.documentElement.dataset.scheme = to)", other)
    page.wait_for_timeout(300)
    t.check(page.evaluate(kept) == left, "a new scheme brings none of them back while the box is shut", [round(left, 1), round(page.evaluate(kept), 1)])
    page.evaluate("(to) => void (document.documentElement.dataset.scheme = to)", here)
    page.locator(POOL).click()
    wait_until(page, "document.querySelector('.box-play > canvas').checkVisibility()", 10)
    page.wait_for_timeout(600)
    t.check(page.evaluate(look) == was, "back in its own scheme, the board looks as it did")
    page.evaluate("(to) => void (document.documentElement.dataset.scheme = to)", other)
    page.wait_for_timeout(600)
    new = page.evaluate(look)
    page.evaluate("(to) => void (document.documentElement.dataset.scheme = to)", here)
    page.wait_for_timeout(300)
    t.fleet(1)
    wait_until(page, "document.querySelector('.box-pause').checkVisibility()", 10)
    page.evaluate("(to) => void (document.documentElement.dataset.scheme = to)", other)
    page.wait_for_timeout(300)
    page.get_by_text("Keep playing").click()
    page.keyboard.press("1")
    page.wait_for_timeout(300)
    page.keyboard.press("1")
    page.wait_for_timeout(300)
    t.check(new != was and page.evaluate(look) == new, "and one that comes under the card is there after it, whole", [new != was, page.evaluate(look) == was])
    t.fleet(0)  # last: with each new picture of the fleet the wall sets its own scheme again
    t.done(page, "the kept pictures")


def both_pools(t):
    """One box behind a pool in each view: the board goes on, and the focus returns to the pool that was pressed (#1318)."""
    shown = "[...document.querySelectorAll('.still-pool')].filter((p) => p.checkVisibility()).map((p) => p.dataset.in)"
    view = lambda page, v: page.evaluate(f"document.querySelector('[data-view=\"{v}\"]').click()")  # noqa: E731
    focused = "document.activeElement.dataset.in"

    def through(page, tag, its="agents"):
        t.check(page.evaluate(shown) == ["day"], f"{tag}: the Timeline has its own pool alone", page.evaluate(shown))
        view(page, "agents")
        wait_until(page, "document.querySelector('.still-pool[data-in="+its+"]').checkVisibility()", 5)
        t.check(page.evaluate(shown) == [its], f"{tag}: Agents has one too, and one alone", page.evaluate(shown))
        pool = page.locator(f".still-pool[data-in={its}]")
        pool.scroll_into_view_if_needed()
        over = page.evaluate("(() => { const p = document.querySelector('.still-pool[data-in="+its+"]'), b = p.getBoundingClientRect(); return [b.width, b.height, document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2) === p]; })()")
        pool.click()
        wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
        tap(page, 0)
        jars = state(page)["jars"]
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        t.check(not state(page)["open"] and page.evaluate(focused) == its, f"{tag}: the focus returns to the pool in Agents", page.evaluate(focused))
        view(page, "day")
        wait_until(page, "document.querySelector('.still-pool[data-in=day]').checkVisibility()", 5)
        page.locator(".still-pool[data-in=day]").click()
        page.wait_for_timeout(300)
        t.check(state(page)["open"] and len(state(page)["jars"]) == len(jars), f"{tag}: the same board is behind the other", state(page)["jars"])
        page.keyboard.press("Escape")
        t.check(page.evaluate(focused) == "day", f"{tag}: and the focus returns to that one", page.evaluate(focused))
        return over

    # A phone has one for both pages, in the same place: beside the gear in the tabs' row, and first in the header on its side.
    where = """() => { const r = (e) => e.getBoundingClientRect(), p = [...document.querySelectorAll('.still-pool')].filter((e) => e.checkVisibility());
      const b = r(p[0]), row = [...p[0].parentElement.children].filter((e) => e.checkVisibility()), i = row.indexOf(p[0]), gear = document.querySelector('.phone-tabs .look-open'), css = (e, k) => getComputedStyle(e)[k];
      return { n: p.length, in: p[0].dataset.in, box: [b.x, b.y, b.width, b.height].map(Math.round), on: document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2) === p[0], before: row[i - 1]?.dataset.view ?? null, after: row[i + 1]?.className,
        edge: ['borderTopWidth', 'borderTopColor', 'backgroundColor'].every((k) => css(p[0], k) === css(gear, k)), cut: [...document.querySelectorAll('.phone-tabs button')].filter((e) => e.scrollWidth > e.clientWidth || (e.checkVisibility() && r(e).height !== 44)).map((e) => e.textContent), wide: document.documentElement.scrollWidth - innerWidth, high: Math.round(r(document.querySelector('.bar')).height) }; }"""
    for w, h in ((320, 568), (390, 844), (640, 900), (641, 900), (667, 375), (844, 390), (1024, 768)):
        page, tabs = t.page(w, h, box=SMALL, has_touch=True, is_mobile=True), w <= 640
        page.wait_for_timeout(300)
        day = page.evaluate(where)
        t.check(day["n"] == 1 and day["in"] == ("tabs" if tabs else "bar") and min(day["box"][2:]) >= 44 and day["on"], f"{w}x{h}: one pool, a target for a finger, under nothing", day)
        t.check((day["before"], day["after"]) == ("day", "look-open") and day["edge"] if tabs else day["before"] is None and day["high"] <= 62, f"{w}x{h}: between Timeline and the gear with their edge, or first in a header no taller", day)
        t.check(not day["cut"] and day["wide"] <= 0, f"{w}x{h}: no word of the tabs is cut", [day["cut"], day["wide"]])
        view(page, "agents")
        page.wait_for_timeout(300)
        agents = page.evaluate(where)
        t.check(agents["n"] == 1 and agents["box"] == day["box"], f"{w}x{h}: in the same place on both pages", [day["box"], agents["box"]])
        if w == 390:
            page.locator(POOL).tap()
            wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
            page.keyboard.press("Escape")
            t.check(not state(page)["open"] and page.evaluate(focused) == "tabs", "phone: it opens the box, and the focus returns to it", page.evaluate(focused))
        t.done(page, f"the pool at {w}x{h}")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(wall_suite.Quiet, directory=str(phone.ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    answers = f"window.__answers = {{ pour_board: () => ({json.dumps({'jars': [[0, 0, 1, 1], [1, 1, 0, 0], []], 'length': 3})}) }};"
    for w, h, its in ((1920, 1000, "agents"), (700, 600, "foot")):
        page = wall_suite.open_app(wall_suite.Wall(t.browser, server.server_address[1]), w, h, init=answers)
        at = "(() => { const b = document.querySelector('.still-pool[data-in=agents]').getBoundingClientRect(); return [b.x, b.y, b.width, b.height].map(Math.round); })()"
        was = page.evaluate(at)
        page.evaluate("document.querySelector('.tally').append(' and a good many more words than before')")
        page.wait_for_timeout(200)
        t.check(its == "foot" or (page.evaluate(at)[0] == was[0] and was[0] < 24 and was[1] < 60), f"app, {w} wide: near the top left, and no count moves it", [was, page.evaluate(at)])
        page.evaluate("document.querySelector('.tally').lastChild.remove()")
        view(page, "day")
        wait_until(page, "document.querySelector('.still-pool[data-in=day]')?.checkVisibility()", 5)
        pw, ph, free = through(page, f"app, {w} wide", its)
        t.check(pw >= 24 and ph >= 24 and free, f"app, {w} wide: 24 px or more, under nothing", [pw, ph, free])
        page.close()
    # Opened from the one at the foot and shut in a wide window, where that one has gone: the focus is on the other.
    page = wall_suite.open_app(wall_suite.Wall(t.browser, server.server_address[1]), 1024, 1000, motion="reduce", init=answers)
    page.locator(".still-pool[data-in=foot]").click()
    wait_until(page, "document.querySelector('.box-jar')?.checkVisibility()", 20)
    page.set_viewport_size({"width": 1910, "height": 1000})
    wall_suite.laid(page)
    page.keyboard.press("Escape")
    wait_until(page, f"!document.getElementById('box').open && {focused} === 'agents'", 5)  # the dialog says that it shut a moment after it has
    t.check(page.evaluate(focused) == "agents", "shut in another window than it was opened in, the focus is on the pool in sight", page.evaluate(focused))
    page.close()
    # Put out by a passing line, it stays out in that window; once the window has been another width it is measured again.
    page = wall_suite.open_app(wall_suite.Wall(t.browser, server.server_address[1]), 1440, 1000, motion="reduce", init=answers)
    spots = []
    for act in ("0", "document.querySelector('.tally').append(Object.assign(document.createElement('i'), { id: 'passing', textContent: ' and a good many more words'.repeat(4) }))", "document.getElementById('passing').remove()", 800, 1440):
        if isinstance(act, int):
            page.set_viewport_size({"width": act, "height": 1000})
        else:
            page.evaluate(act)
        page.wait_for_timeout(400)
        wall_suite.laid(page)
        spots.append(page.evaluate(shown))
    t.check([spots[0], spots[1], spots[2], spots[4]] == [["agents"], ["foot"], ["foot"], ["agents"]], "a passing line puts it out for that window, and not for good", spots)
    page.close()
    # At the foot the cards leave it its room: a wall that fits its window still does. With nobody there the bar has room for it.
    for w, h, keep in ((700, 900, None), (1024, 800, None), (1024, 1100, None), (700, 900, lambda s: False)):
        page = wall_suite.open_app(wall_suite.Wall(t.browser, server.server_address[1]), w, h, motion="reduce", keep=keep)
        wall_suite.laid(page)
        over = page.evaluate("[document.scrollingElement.scrollHeight - innerHeight, [...document.querySelectorAll('.still-pool')].filter((p) => p.checkVisibility()).map((p) => p.dataset.in)]")
        t.check(over == [0, ["agents" if keep else "foot"]], f"app, {w}x{h}{', nobody there' if keep else ''}: one pool, and the page does not scroll", over)
        page.close()
    # The bar is as it would be without a pool, at every width, with Windows' own buttons in it and without.
    bar = "(() => { const b = document.querySelector('.bar'); return [b.offsetHeight, b.dataset.rows, b.dataset.tuck]; })()"
    # With the scrollbars Windows shows: one that comes with the pool at the foot narrows the bar.
    seen = wall_suite.with_scrollbars(t)
    plain, costs, stands, restless = seen.new_page, [], set(), 0
    try:
        for own in (True, False):
            seen.new_page = (lambda *a, **k: plain(*a, **{"user_agent": wall_suite.ON_WINDOWS, **k})) if own else plain
            with_it, without = (wall_suite.open_app(wall_suite.Wall(seen, server.server_address[1]), 1920, 1000, motion="reduce") for _ in range(2))
            without.evaluate("document.querySelectorAll('.still-pool').forEach((p) => p.remove())")
            for w in (1910, 1500, 1362, 1300, 1240, 1200, 1100, 1056, 1027, 1024, 1020, 955, 800, 700, 640, 560, 480, 420):
                for page in (with_it, without):
                    page.set_viewport_size({"width": w, "height": 1000})
                for page in (with_it, without):
                    wall_suite.laid(page)
                    wall_suite.laid(page)
                for _ in range(20):  # a bar between two looks is no finding
                    if with_it.evaluate(bar) == without.evaluate(bar):
                        break
                    with_it.wait_for_timeout(50)
                if with_it.evaluate(bar) != without.evaluate(bar) or len(with_it.evaluate(shown)) != 1:
                    costs.append([own, w, with_it.evaluate(bar), without.evaluate(bar), with_it.evaluate(shown)])
                stands.add((w, *with_it.evaluate(shown)))
                if not own and w in (1027, 1024, 1020):  # where the bar's own rows and the cards' scrollbar hang together
                    with_it.wait_for_timeout(600)
                    still = with_it.evaluate(
                        "() => new Promise((ok) => { let n = 0; const o = new MutationObserver(() => { n += 1; }); o.observe(document.querySelector('.bar'), { attributes: true }); setTimeout(() => ok(n), 800); })"
                    )
                    restless += still
            with_it.close()
            without.close()
    finally:
        seen.close()
    t.check(not costs, "the pool costs the bar no line and no button at any width, and there is always one", costs)
    t.check(restless == 0, "in a still window the bar is laid out once, and no more", restless)
    t.check({(1910, "agents"), (955, "agents")} <= stands and any(at == "foot" for _, at in stands), "in the bar at full screen and at half of it, and at the page's foot where it has no room", sorted(stands))
    server.shutdown()


MENU = """([button, menu]) => {
  const [b, m] = [button, menu].map((s) => document.querySelector(s).getBoundingClientRect());
  return { wide: Math.round(m.width), under: Math.round(m.top - b.bottom), left: Math.round(m.left - b.left), right: Math.round(m.right - b.right), inside: m.left >= 0 && m.top >= 0 && m.right <= innerWidth && m.bottom <= innerHeight };
}"""


def menus(t):
    """Both lists of the bar are as wide as their words and stand right under their buttons, in both games, also under the app's own title bar."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(wall_suite.Quiet, directory=str(phone.ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    bed = {"side": 5, "streams": [[12, 17, 16], [8, 7, 6, 5], [20, 21, 22]], "marked": 0, "chain": 1, "first": 1}
    answers = f"window.__answers = {{ pour_board: () => ({json.dumps({'jars': [[0, 0, 1, 1], [1, 1, 0, 0], []], 'length': 3})}), escape_board: () => ({json.dumps(bed)}) }};"
    for w, h in ((1920, 1000), (955, 1000), (390, 844)):
        if w > 600:
            page = wall_suite.open_app(wall_suite.Wall(t.browser, server.server_address[1]), w, h, init=answers)
            page.add_style_tag(content="#box { --cap-top: 32px; }")  # the app's title bar
            page.evaluate("document.querySelector('.still-pool[data-in=agents]').click()")
            wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
            page.set_viewport_size({"width": 2875 - w, "height": h})  # opened in the window's other size first: it once kept that place, and was stretched from there
            for opens in (".box-more", ".box-which"):
                page.locator(opens).click()
                page.keyboard.press("Escape")
            page.set_viewport_size({"width": w, "height": h})
        else:
            page = t.play(w, h, box=SMALL, has_touch=True)
        for game in ("Pour", "Escape"):
            name = f"{game} at {w}x{h}"
            page.locator(".box-more").click()
            got = page.evaluate(MENU, [".box-more", "#box-menu"])
            t.check(200 <= got["wide"] <= 270 and 0 <= got["under"] <= 8 and got["inside"], f"{name}: the menu is as wide as its words, right under its button", got)
            t.check(got["right"] == 0 or w < 600, f"{name}: its right edge in line with the button's", got)
            page.keyboard.press("Escape")
            page.locator(".box-which").click()
            got = page.evaluate(MENU, [".box-which", "#box-games"])
            t.check(0 <= got["under"] <= 8 and got["left"] in range(9) and got["inside"], f"{name}: and the list of games is under the title", got)
            page.get_by_role("menuitemradio", name="Escape").click()
            wait_until(page, "document.querySelector('.box-head-of')", 5)
        page.close()
    server.shutdown()


def keys_only(t):
    """The whole game with no pointer; Escape puts the jar down before it shuts the box, and the board is kept."""
    page = t.page(box=SMALL)
    page.locator(POOL).focus()
    page.keyboard.press("Enter")
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
    page.wait_for_timeout(200)
    t.check(state(page)["focus"].startswith("Jar 1:"), "the first jar has the focus", state(page)["focus"])
    pours = way(page, "small", 12)
    (a, b), start = pours[0], state(page)["jars"]
    page.keyboard.press(str(a + 1))
    page.keyboard.press(str(b + 1))
    after = state(page)["jars"]
    t.check(after != start and "into jar" in state(page)["said"], "a jar's number picks it and pours", state(page)["said"])
    page.keyboard.press("r")
    t.check(state(page)["jars"] == start, "R starts again on the same board")
    page.keyboard.press("u")
    t.check(state(page)["jars"] == after, "U takes the restart back")
    page.keyboard.press("Control+z")
    t.check(state(page)["jars"] == start, "so does Ctrl+Z a pour")
    page.keyboard.press("h")
    wait_until(page, "document.querySelector('.box-foot').innerText", 5)
    s = state(page)
    t.check(s["picked"] == a and f"from jar {a + 1} into jar {b + 1}" in s["said"] and s["foot"].endswith("where the arrow points.") and s["jars"] == start, "H shows a pour and does not make it", s["foot"])
    page.keyboard.press("Escape")
    s = state(page)
    t.check(s["open"] and s["picked"] == -1, "Escape puts the jar down first", s)
    page.locator(".box-jar").nth(0).focus()
    page.keyboard.press("ArrowRight")
    t.check(state(page)["focus"].startswith("Jar 2:"), "an arrow goes to the next jar", state(page)["focus"])
    page.keyboard.press(str(a + 1))
    page.keyboard.press(str(b + 1))
    page.keyboard.press("Escape")
    t.check(not state(page)["open"], "then it shuts the box")
    t.check(state(page)["focus"] == "A still pool", "the pool has the focus back", state(page)["focus"])
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    t.check(state(page)["jars"] == after, "the board is as it was left")
    page.reload()
    wait_until(page, "[...document.querySelectorAll('.still-pool')].find((p) => p.checkVisibility())", 10)
    page.evaluate("[...document.querySelectorAll('.still-pool')].find((p) => p.checkVisibility()).click()")
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
    t.check(state(page)["jars"] == after, "after a restart of the page too")
    for a, b in pours[1:]:
        page.keyboard.press(str(a + 1))
        page.keyboard.press(str(b + 1))
    wait_until(page, "document.querySelector('.box-word')", 20)
    s = state(page)
    t.check(s["focus"] == "Next board" and s["said"] == "Gold! One pour from perfect, counting the hint.", "solved by keys, the next board is one press away", [s["focus"], s["said"]])
    page.keyboard.press("Enter")
    page.wait_for_timeout(500)
    t.check(state(page)["foot"] == "" and state(page)["focus"].startswith("Jar 1:"), "and the keys go on there", state(page)["focus"])
    t.done(page, "keys only")


def lost_board(t):
    """A board that can no longer be solved: the hint says so and leads back, and undo takes that back."""

    def careless(page):
        """Pour the last pour that fits."""
        jars = state(page)["kept"]["boards"]["large"]["jars"]
        fits = [(a, b) for a, f in enumerate(jars) for b, g in enumerate(jars)
                if a != b and f and len(g) < 4 and (not g or g[-1] == f[-1]) and not (len(set(f)) == 1 and not g)]  # fmt: skip
        solve(page, [fits[-1]])

    page = t.play(box={**LARGE, "boards": {"large": {"number": 32}}})
    careless(page)
    careless(page)
    page.wait_for_timeout(200)
    t.check(state(page)["foot"] == "", "one lost with much left to pour says nothing by itself", state(page)["foot"])
    page.get_by_role("button", name="Hint").click()
    wait_until(page, "document.querySelector('.box-foot').innerText.includes('no longer be solved')", 5)
    page.keyboard.press("Escape")
    page.locator(POOL).click()
    page.wait_for_timeout(300)
    t.check(state(page)["foot"] == "From here it can no longer be solved. Back to a good spot Restart", "and it still says so when the box opens again", state(page)["foot"])
    words = "From here it can no longer be solved."
    careless(page)
    page.get_by_role("button", name="Hint").click()
    wait_until(page, f"document.querySelector('.box-foot').innerText.startsWith('{words}')", 5)
    page.get_by_role("button", name="Undo").first.click()
    t.check(state(page)["foot"].startswith(words), "undone to a board a hint gave up on before, it says so again", state(page)["foot"])
    careless(page)
    careless(page)
    page.get_by_role("button", name="Hint").click()
    wait_until(page, f"document.querySelector('.box-foot').innerText.startsWith('{words}')", 5)
    page.get_by_role("button", name="Back to a good spot").click()
    page.wait_for_timeout(600)
    for _ in range(2):  # the way back, then the last pour
        page.get_by_role("button", name="Undo").first.click()
    t.check(state(page)["foot"].startswith(words), "nor is one the way back passed over forgotten", state(page)["foot"])
    t.done(page, "lost with much left to pour")

    page = t.play(box=LARGE)
    lost = None
    for _ in range(200):  # until no way is left
        jars = state(page)["kept"]["boards"]["large"]["jars"]
        if way(page, jars=jars) is None:
            lost = jars
            break
        careless(page)
    t.check(lost is not None, "a careless hand loses the board")
    lasts = "/(no longer be solved|Nothing is left to pour here)\\.\\s+Back to a good spot\\s+Restart$/.test(document.querySelector('.box-foot').innerText.trim())"  # with no pour left at all it says that
    page.get_by_role("button", name="Hint").click()
    t.check(wait_until(page, lasts, 5), "the hint says it, and offers the way back and Restart alone", state(page)["foot"])
    page.get_by_role("button", name="Back to a good spot").click()
    page.wait_for_timeout(600)
    back = state(page)["kept"]["boards"]["large"]["jars"]
    t.check(back != lost and way(page, jars=back) is not None, "and leads back to a board that can be")
    page.get_by_role("button", name="Undo").click()
    t.check(state(page)["kept"]["boards"]["large"]["jars"] == lost, "undo takes the way back")
    page.get_by_role("button", name="Hint").click()
    wait_until(page, lasts, 5)
    page.route("**/pour/answer/*", lambda r: r.abort())
    page.get_by_role("button", name="Back to a good spot").click()
    t.check(wait_until(page, "document.querySelector('.box-foot').innerText.includes('did not come')", 5), "a way back that does not come says so", state(page)["foot"])
    t.check(state(page)["foot"].endswith("Try again Restart"), "and offers what is left: again, or from the start", state(page)["foot"])
    page.unroute("**/pour/answer/*")
    page.get_by_text("Try again").click()
    page.wait_for_timeout(600)
    t.check(state(page)["kept"]["boards"]["large"]["jars"] == back, "and can be asked again", state(page)["foot"])
    page.wrong = [w for w in page.wrong if "ERR_FAILED" not in w]  # the request this test stopped
    t.done(page, "lost board")


def someone_asks(t):
    """An agent that starts to wait pauses the game and keeps the board; one that waited before does not."""
    t.fleet(1)
    phone.served_when(t.addr, "/fleet.json", lambda f: f["sessions"][0]["status"] == "needs_you")
    page = t.play(box=SMALL)
    s = state(page)
    t.check(s["pause"] is None and s["asked"] == "1 needs you", "one who waited before is only counted", [s["pause"], s["asked"]])
    tap(page, 0)
    t.fleet(2)
    t.check(wait_until(page, "document.querySelector('.box-pause').checkVisibility()", 10), "a new one pauses the game")
    s = state(page)
    t.check("needs you" in s["pause"] and "Which of the two?" in s["pause"] and "Your board is kept." in s["pause"], "and says who, and what", s["pause"])
    page.keyboard.press("2")
    for _ in range(4):  # round the card's buttons, and to nothing of the bar under it
        page.keyboard.press("Tab")
        t.check(page.evaluate("!document.activeElement.closest('.box-head, .box-play')"), "Tab stays with the card", state(page)["focus"])
    t.check(state(page)["jars"] == s["jars"], "no key reaches the board under it")
    page.get_by_text("Keep playing").click()
    s = state(page)
    t.check(s["pause"] is None and s["asked"] == "2 need you" and s["picked"] == 0, "the game goes on as it was", s["asked"])
    page.wait_for_timeout(1500)
    t.check(state(page)["pause"] is None, "the same ask does not stop it twice")
    page.get_by_role("button", name="Menu").click()
    t.fleet(3)
    wait_until(page, "document.querySelector('.box-pause').checkVisibility()", 10)
    t.check(not page.locator("#box-menu").is_visible(), "an open menu goes away under the card")
    t.fleet(2)
    t.check(wait_until(page, "!document.querySelector('.box-pause').checkVisibility()", 10), "answered elsewhere, it goes on by itself, though others still wait")
    t.fleet(3)
    wait_until(page, "document.querySelector('.box-pause').checkVisibility()", 10)
    page.locator(".box-pause .box-go").click()
    page.wait_for_timeout(500)
    t.check(not state(page)["open"] and "card" in page.evaluate("document.activeElement.closest('.card')?.className ?? ''"), "Go to shows that agent's card", page.evaluate("document.activeElement.className"))
    page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    page.locator(POOL).click()
    page.wait_for_timeout(400)
    s = state(page)
    t.check(s["pause"] is None and s["asked"] == "3 need you" and page.evaluate("!document.querySelector('.box-head').inert"), "opened again, one who still waits is only counted", [s["pause"], s["asked"]])
    page.keyboard.press("Escape")  # the picked jar goes down
    page.keyboard.press("Escape")
    t.fleet(0)
    phone.served_when(t.addr, "/fleet.json", lambda f: not [s for s in f["sessions"] if s["status"] == "needs_you"])
    page.wait_for_timeout(500)
    page.locator(POOL).click()
    page.wait_for_timeout(400)
    s = state(page)
    t.check(s["pause"] is None and page.evaluate("!document.querySelector('.box-head').inert"), "and one answered while it was shut leaves no card", s["pause"])
    t.done(page, "someone asks")
    # The smallest phone on its side has the longest bar with the button for who waits: all of it in sight, each word in its button.
    t.fleet(3)
    phone.served_when(t.addr, "/fleet.json", lambda f: f["sessions"][2]["status"] == "needs_you")
    for width, box, name in ((568, LARGE, "Pour"), (568, ESCAPE, "Escape"), (601, LARGE, "Pour"), (640, ESCAPE, "Escape"), (661, ESCAPE, "Escape")):
        page = t.play(width, 320, box=box, has_touch=True, is_mobile=True)
        past = page.evaluate(
            "[...document.querySelectorAll('.box-head button')].filter((e) => e.checkVisibility() && (e.getBoundingClientRect().right > innerWidth || e.scrollWidth > e.clientWidth + 1)).map((e) => e.textContent)"
        )
        thin = page.evaluate("[...document.querySelectorAll('.box-head button')].filter((e) => e.checkVisibility()).map((e) => [e.textContent, e.getBoundingClientRect()]).filter(([, r]) => r.width < 43.9 || r.height < 43.9).map(([w, r]) => [w, r.width, r.height])")
        t.check(thin == [], f"{name} at {width}x320: each a target for a finger", thin)
        t.check(past == [] and state(page)["asked"] == "3 need you", f"{name} at {width}x320: the whole bar is in sight, its words in their buttons", past)
        page.context.close()
    for w, h in ((320, 568), (360, 640), (390, 844), (568, 320), (667, 375), (781, 400), (800, 360), (831, 400), (844, 390)):
        for box in (LARGE, {**LARGE, **ESCAPE}):
            page = t.play(w, h, box=box, has_touch=True, is_mobile=True)
            corner = page.evaluate("(() => { const r = (e) => e.getBoundingClientRect(), b = r(document.querySelector('.box-shut')); return Math.max(...[...document.querySelectorAll('.box-head .box-acts button, .box-asked')].filter((e) => r(e).top < b.bottom).map((e) => r(e).right)) === b.right && b.right <= innerWidth && innerWidth - b.right < 16; })()")
            t.check(page.evaluate(ALONE) >= 12 and corner, f"{w}x{h}: with someone waiting Close stands alone too, in its corner", [page.evaluate(ALONE), corner])
            page.context.close()
    # The card for who waits has two buttons of its own, which the row at the end of a board has no say in.
    for w, h in ((320, 568), (360, 640), (390, 844), (568, 320), (800, 900)):
        for box in (LARGE, {**LARGE, **ESCAPE}):
            t.fleet(2)
            phone.served_when(t.addr, "/fleet.json", lambda f: f["sessions"][2]["status"] != "needs_you")
            page = t.play(w, h, box=box, has_touch=True, is_mobile=True)
            t.fleet(3)
            t.check(wait_until(page, "document.querySelector('.box-pause').checkVisibility()", 10), f"{w}x{h}: the card comes")
            page.evaluate("document.querySelector('.box-card .box-go').textContent = 'Go to klepsydra-game-sounds'")  # as long as a folder's name
            past = page.evaluate("(() => { const r = (e) => e.getBoundingClientRect(), c = r(document.querySelector('.box-card')); return [...document.querySelectorAll('.box-card > *, .box-card button')].filter((e) => r(e).left < c.left - 1 || r(e).right > c.right + 1).map((e) => [e.textContent, r(e).right - c.right]); })()")
            t.check(past == [], f"{w}x{h}: all of the card is inside it", past)
            page.context.close()


FIT = """() => {
  const box = document.getElementById('box'), r = (e) => e.getBoundingClientRect(), all = [...box.querySelectorAll('button')].filter((b) => b.checkVisibility());
  const jars = [...box.querySelectorAll('.box-jar')], foot = r(box.querySelector('.box-foot'));
  const meet = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
  return {
    out: all.filter((b) => r(b).left < 0 || r(b).right > innerWidth + 1 || r(b).top < 0 || r(b).bottom > innerHeight + 1).map((b) => b.textContent || b.getAttribute('aria-label')),
    least: Math.min(...all.flatMap((b) => [r(b).width, r(b).height])), high: Math.round(r(jars[0]).height),
    meet: all.flatMap((a, i) => all.slice(i + 1).filter((b) => meet(r(a), r(b))).map((b) => [a.textContent || a.ariaLabel, b.textContent || b.ariaLabel])),
    covered: jars.filter((j) => meet(r(j), foot)).length, scroll: box.scrollHeight - box.clientHeight + document.documentElement.scrollWidth - innerWidth,
  };
}"""


def every_size(t):
    """Nothing scrolls, leaves the screen, meets another target or covers a jar, from a small phone to a wide screen."""
    t.fleet(2)
    for w, h in ((1920, 1080), (1280, 720), (960, 600), (390, 844), (360, 640), (844, 390), (640, 360)):
        touch = w < 900 or h < 480
        page = t.play(w, h, box=LARGE, has_touch=touch)
        page.get_by_role("button", name="Hint").click()
        wait_until(page, "document.querySelector('.box-foot').innerText", 5)
        got = page.evaluate(FIT)
        t.check(not got["out"] and not got["meet"] and not got["covered"] and got["scroll"] <= 0, f"{w}x{h}: all in its place", got)
        t.check(got["least"] >= (43.5 if touch else 24), f"{w}x{h}: every target is large enough", got["least"])
        t.done(page, f"{w}x{h}")
    t.fleet(0)


def no_motion(t):
    """With less motion wished for, or Motion off, a pour is there at once and nothing travels."""
    for name, box, context in (("reduced motion", SMALL, {"reduced_motion": "reduce"}), ("Motion off", {**SMALL, "motion": False}, {})):
        page = t.play(box=box, **context)
        solve(page, way(page, "small", 12))
        t.check(wait_until(page, "document.querySelector('.box-word')", 3), f"{name}: solved at once")
        t.check(state(page)["served"] == 4, f"{name}: all four have theirs")
        going = page.evaluate("document.getElementById('box').getAnimations({ subtree: true }).filter((a) => a instanceof CSSAnimation && a.effect.getComputedTiming().duration > 50).map((a) => a.animationName)")
        t.check(going == [], f"{name}: no guest hops and no word rises", going)
        fades = page.evaluate("getComputedStyle(document.querySelector('.box-guest img')).transitionDuration")
        t.check(fades == "0s", f"{name}: no guest fades", fades)
        page.wait_for_timeout(100)
        before = page.evaluate("window.__frames")
        page.wait_for_timeout(500)
        t.check(page.evaluate("window.__frames") - before <= 2, f"{name}: no frame after it", page.evaluate("window.__frames") - before)
        t.done(page, name)


def day_board(t):
    """Escape's board of the day has no calendar yet: the same for the whole day, it ends without a push to the next. And the switches are kept."""
    page = t.play(box={"game": "escape", "escape": {"lessons": 3, "tab": "small", "boards": {"small": {"number": 12}}}})
    page.get_by_role("radio", name="Today").click()
    wait_until(page, "JSON.parse(localStorage['klepsydra.box']).escape.boards.day", 10)
    number = state(page)["kept"]["escape"]["boards"]["day"]["number"]
    t.check(number == page.evaluate(TODAY), "its number is the date", number)
    b, go = order(page, "middle", number)
    for i in go:
        page.mouse.click(*spot(page, b, i, 0))
    wait_until(page, "document.querySelector('.box-word')", 20)
    t.check(state(page)["foot"].startswith("Olympian!") and "Another board Show me" in state(page)["foot"] and state(page)["foot"].endswith("Close") and state(page)["focus"] == "Close", "it ends there: Close has the focus, and not the place of Next board", state(page)["foot"])
    page.keyboard.press("s")
    wait_until(page, "document.activeElement.textContent === 'Stop'", 5)
    page.keyboard.press("Enter")
    t.check(state(page)["focus"] == "Close", "and has it again after Show me", state(page)["focus"])
    page.get_by_role("radio", name="Small").click()
    page.wait_for_timeout(400)
    page.get_by_role("radio", name="Today").click()
    page.wait_for_timeout(400)
    t.check(state(page)["foot"].startswith("Olympian!"), "solved it stays", state(page)["foot"])
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("menuitemcheckbox", name="Symbols").click()
    t.check(state(page)["kept"]["symbols"] is False, "a switch is kept")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Another board").click()
    page.wait_for_timeout(400)
    t.check(state(page)["tab"] == "Small" and "Olympian" not in state(page)["foot"], "and Another board is a small one", [state(page)["tab"], state(page)["foot"]])
    t.done(page, "day board")


def quick_changes(t):
    """What a breaker found: the last of two quick size taps wins, a hint can be followed by its words, and what a board has to say stays said."""
    page = t.play(box={**SMALL, "boards": {"small": {"number": 12}, "middle": {"number": 5}}})
    tabs = {n: page.get_by_role("radio", name=n).bounding_box() for n in ("Small", "Middle", "Today")}

    def hit(name):
        page.mouse.click(tabs[name]["x"] + 20, tabs[name]["y"] + 12)

    start = state(page)["jars"]
    hit("Middle")
    hit("Small")
    page.wait_for_timeout(800)
    s = state(page)
    on = page.evaluate("[...document.querySelectorAll('.box-tab[aria-checked=\"true\"]')].map((b) => b.textContent)")
    t.check(s["jars"] == start and on == ["Small"] and s["kept"]["tab"] == "small", "there and back is where it was", [on, len(s["jars"])])
    jar = page.locator(".box-jar").first.bounding_box()
    hit("Middle")
    page.mouse.click(jar["x"] + jar["width"] / 2, jar["y"] + jar["height"] / 2)
    page.wait_for_timeout(800)
    t.check(state(page)["kept"]["boards"]["small"]["pours"] == 0 and len(state(page)["jars"]) == 8, "a tap while a board is on its way changes no other")
    hit("Small")
    page.wait_for_timeout(500)
    a, b = way(page, "small", 12)[0]
    page.get_by_role("button", name="Hint").click()
    wait_until(page, "document.querySelector('.box-foot').innerText", 5)
    page.get_by_role("button", name="Hint").click()
    page.wait_for_timeout(300)
    t.check(state(page)["kept"]["boards"]["small"]["hints"] == 1, "the same hint asked twice is one hint")
    tap(page, a)
    t.check("Pour the" in state(page)["foot"], "its words stay while it is followed", state(page)["foot"])
    tap(page, b)
    t.check(state(page)["kept"]["boards"]["small"]["pours"] == 1 and state(page)["foot"] == "", "tapped as it says, it is made")
    played = state(page)["jars"]
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("menuitemcheckbox", name="Motion").click()
    t.check(page.locator("#box-menu").is_visible(), "a switch leaves the menu open")
    page.locator(".box-title").click()
    t.check(not page.locator("#box-menu").is_visible(), "a press outside shuts it")
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("menuitem", name="New board").click()
    wait_until(page, "document.querySelector('.box-foot').innerText", 5)
    t.check(state(page)["jars"] != played and state(page)["foot"] == "A new board. Back to the one before", "a new board can be taken back", state(page)["foot"])
    page.get_by_role("button", name="Back to the one before").click()
    page.wait_for_timeout(600)
    t.check(state(page)["jars"] == played, "with its pours")
    t.done(page, "quick changes")
    # No top meets its like where there is room: the three full jars end in one liquid, the others each in another.
    dead = {"number": 12, "jars": [[0, 1, 2, 3], [0, 1, 2, 3], [0, 1, 2, 3], [3, 0], [1], [2]], "pours": 3, "hints": 0, "past": []}
    page = t.play(box={**SMALL, "boards": {"small": dead}})
    t.check(state(page)["foot"] == "Nothing is left to pour here. Back to a good spot Restart", "a dead board says so when it is opened again", state(page)["foot"])
    tap(page, 0)
    s = state(page)
    t.check(s["picked"] == 0 and s["foot"].startswith("Nothing is left to pour here."), "and goes on saying it", s["foot"])
    page.locator(".box-foot").get_by_text("Restart").click()
    s = state(page)
    t.check(s["foot"] == "" and s["kept"]["boards"]["small"]["pours"] == 0, "until it is started again", s["foot"])
    t.done(page, "dead board")
    # A pour is left (the honey of jar 3 onto jar 2) and leads nowhere: a player was told that nothing was left to pour.
    lost = {"number": 2, "jars": [[2, 0, 0, 0], [1, 2, 2], [1, 1, 0, 2], [1]], "pours": 1, "hints": 0, "past": []}
    page = t.play(box={"lessons": 2, "tab": "lesson", "boards": {"lesson": lost}})
    t.check(state(page)["foot"].startswith("From here it can no longer be solved."), "a lost board with a pour left says what is true", state(page)["foot"])
    t.done(page, "lost with a pour left")


def nearly(page, size, number):
    """What is kept of a board that one pour solves: the last unit of the last liquid stands in a jar of its own."""
    jars = page.evaluate("([z, n]) => fetch(`/pour/${z}/${n}`).then((r) => r.json()).then((b) => b.jars)", [size, number])
    kinds = sorted({u for j in jars for u in j})
    done = [[k] * 4 for k in kinds[:-1]] + [[kinds[-1]] * 3, [kinds[-1]]]
    return {"number": number, "jars": done + [[]] * (len(jars) - len(done)), "pours": 20, "hints": 0, "past": []}, len(kinds) - 1


def nothing_lost(t):
    """What a reviewer broke: a board half played is never lost unasked, a solved one says so when the box opens again, and two thumbs both count."""
    page = t.play(box=SMALL)
    today = page.evaluate(TODAY)
    kept, last = nearly(page, "middle", today)
    a, b = way(page, "small", 12)[0]
    solve(page, [(a, b)])
    mine = state(page)["jars"]
    page.evaluate("(day) => { const k = JSON.parse(localStorage['klepsydra.box']); k.boards.day = day; k.tab = 'day'; sessionStorage.next = JSON.stringify(k); }", kept)
    page.context.add_init_script("if (sessionStorage.next) { localStorage['klepsydra.box'] = sessionStorage.next; sessionStorage.removeItem('next'); }")
    page.reload()
    wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
    page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    page.locator(POOL).click()
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
    solve(page, [(last + 1, last)])
    page.wait_for_timeout(150)
    page.keyboard.press("Escape")
    page.locator(POOL).click()
    page.wait_for_timeout(300)
    d = days(page)
    t.check(d and "solved" in d["days"][str(today)] and d["count"].startswith("1 of "), "solved and shut at once, the day is in the calendar when it opens again", d)
    page.get_by_role("radio", name="Small").click()
    page.wait_for_timeout(600)
    s = state(page)
    t.check(s["tab"] == "Small" and s["jars"] == mine, "and the small board is the one half played", s["foot"])
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("menuitem", name="Play the first three boards").click()
    page.wait_for_timeout(400)
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("menuitem", name="New board").click()
    page.wait_for_timeout(600)
    t.check(state(page)["foot"] == "A new board. Back to the one before", "a new one from the lessons can be taken back too", state(page)["foot"])
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("menuitem", name="New board").click()
    page.wait_for_timeout(600)
    for name in ("Middle", "Small"):
        page.get_by_role("radio", name=name).click()
        page.wait_for_timeout(600)
    t.check(state(page)["foot"] == "A new board. Back to the one before", "nor do a second new one and a look at another size lose it", state(page)["foot"])
    offer = "A new board. Back to the one before"
    t.check(told(page, "The way back to the one before is under it."), "a screen reader hears of it")
    page.get_by_role("button", name="Hint").click()
    wait_until(page, "document.querySelector('.box-foot').innerText.includes('arrow')", 5)
    page.get_by_role("button", name="Undo").click()
    t.check(state(page)["foot"] == offer, "a hint taken back leaves it there", state(page)["foot"])
    solve(page, way(page, jars=state(page)["kept"]["boards"]["small"]["jars"])[:1])
    t.check(state(page)["foot"] == "", "a pour puts it away", state(page)["foot"])
    page.get_by_role("button", name="Undo").click()
    t.check(state(page)["foot"] == offer and told(page, "Undone."), "and undo brings it back, said aloud", state(page)["foot"])
    page.route("**/pour/large/*", lambda r: r.abort())
    page.get_by_role("radio", name="Large").click()
    wait_until(page, "document.querySelector('.box-foot').innerText.startsWith('No board came')", 5)
    page.get_by_text("Keep this one").click()
    t.check(state(page)["foot"] == offer, "and so does a board that did not come", state(page)["foot"])
    page.wrong = [w for w in page.wrong if "ERR_FAILED" not in w]  # the request this test stopped
    page.get_by_role("button", name="Back to the one before").click()
    page.wait_for_timeout(600)
    s = state(page)
    t.check(s["jars"] == mine and s["foot"] == "", "it comes back to the pour, and the way back goes", s["foot"])
    page.get_by_role("button", name="Restart").click()
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("menuitem", name="New board").click()
    page.wait_for_timeout(600)
    page.get_by_role("button", name="Back to the one before").click()
    page.wait_for_timeout(600)
    page.get_by_role("button", name="Undo").click()
    t.check(state(page)["jars"] == mine, "one restarted can be had back too, and its pours by undo", state(page)["foot"])
    t.done(page, "nothing lost")

    page = t.play(box={**SMALL, "left": {"small": {"number": 5}}})
    for n in range(4):  # Chromium lets a page refuse only two `cancel`s in a row
        tap(page, a)
        page.keyboard.press("Escape")
        s = state(page)
        t.check(s["open"] and s["picked"] == -1, f"Escape puts the jar down, time {n + 1}", [s["open"], s["picked"]])
    r = page.locator(".box-jar").nth(a).bounding_box()
    page.mouse.move(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
    for held in (0, 90):  # the second press is still down when the first one's click is long over
        page.mouse.down()
        page.wait_for_timeout(held)
        page.mouse.up()
    page.wait_for_timeout(150)
    t.check(state(page)["picked"] == -1, "a double click picks a jar up and puts it down", state(page)["picked"])
    tap(page, a)
    for _ in range(3):  # held down: a press and its repeats
        page.keyboard.down("Escape")
    page.keyboard.up("Escape")
    t.check(state(page)["open"] and state(page)["picked"] == -1, "Escape held down is one press", state(page)["picked"])
    solve(page, way(page, "small", 12))
    wait_until(page, "document.querySelector('.box-word')", 20)
    t.check(state(page)["kept"]["left"] == {}, "a solved board keeps none behind it", state(page)["kept"]["left"])
    page.keyboard.press("Escape")
    t.check(not state(page)["open"], "Escape shuts the box")
    t.done(page, "one mouse")

    page = t.play(390, 844, box=SMALL, has_touch=True, is_mobile=True)
    at = [page.locator(".box-jar").nth(i).bounding_box() for i in (a, b)]
    spots = [{"x": r["x"] + r["width"] / 2, "y": r["y"] + r["height"] / 2, "id": i} for i, r in enumerate(at)]
    touch = page.context.new_cdp_session(page)
    for kind, points in (("touchStart", spots[:1]), ("touchStart", spots), ("touchEnd", spots[1:]), ("touchEnd", [])):
        touch.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})
        page.wait_for_timeout(40)
    page.wait_for_timeout(300)
    s = state(page)
    t.check(s["kept"]["boards"]["small"]["pours"] == 1 and s["picked"] == -1, "the second thumb down before the first is up pours", [s["kept"]["boards"]["small"]["pours"], s["picked"]])
    t.done(page, "two thumbs")


def late_boards(t):
    """A board on screen gives way only once the new one is there, so one that is late or never comes loses nothing."""
    page = t.play(box=SMALL)
    pour = way(page, "small", 12)[0]
    foot = "document.querySelector('.box-foot').innerText"
    kept = lambda: state(page)["kept"]["boards"]["small"]  # noqa: E731

    def new():
        page.get_by_role("button", name="Menu").click()
        page.get_by_role("menuitem", name="New board").click()

    def button(name):
        page.locator(".box-foot").get_by_role("button", name=name).click()

    def undo():
        page.get_by_role("button", name="Undo").click()

    solve(page, [pour])
    first = kept()["jars"]
    page.route("**/pour/small/*", lambda r: r.abort())
    new()
    wait_until(page, f"{foot}.startsWith('No board came')", 5)
    button("Keep this one")
    undo()
    t.check(state(page)["foot"] == "", "a new board that never came leaves no way back to the one on screen", state(page)["foot"])
    solve(page, [pour])
    page.unroute("**/pour/small/*")
    held = []
    page.route("**/pour/small/*", lambda r: r.continue_() if r.request.url.endswith("/12") else held.append(r))
    new()
    for name in ("Middle", "Small"):
        page.get_by_role("radio", name=name).click()
        page.wait_for_timeout(500)
    s = state(page)
    t.check(kept()["jars"] == first and s["kept"]["left"] == {}, "nor does one that another tab overtook", [s["foot"], s["kept"]["left"]])
    page.unroute("**/pour/small/*")
    new()
    page.wait_for_timeout(500)
    solve(page, way(page, jars=kept()["jars"])[:1])
    page.route("**/pour/small/*", lambda r: r.continue_() if r.request.url.endswith("/12") else r.abort())
    new()
    wait_until(page, f"{foot}.startsWith('No board came')", 5)
    button("Keep this one")
    undo()
    button("Back to the one before")
    page.wait_for_timeout(500)
    t.check(kept()["jars"] == first, "the one half played before it is still the one to go back to", state(page)["foot"])

    late = []
    page.route("**/pour/middle/*", late.append)
    solve(page, way(page, jars=first))
    page.get_by_role("radio", name="Middle").click()
    page.wait_for_timeout(5000)  # past the end's own moment
    t.check(state(page)["foot"] == "The board is on its way.", "the old board's end is not said over a new one's name", state(page)["foot"])
    late.pop().abort()
    wait_until(page, f"{foot}.startsWith('No board came')", 5)
    button("Try again")
    button("Keep this one")
    page.wait_for_timeout(200)
    late.pop().continue_()
    page.wait_for_timeout(500)
    s = state(page)
    t.check(s["tab"] == "Small" and len(s["jars"]) == 6 and s["foot"].startswith(f"{PERFECT} Next board"), "one kept stays, though the other comes after all", [s["tab"], s["foot"]])
    for _ in range(2):
        page.keyboard.press("Escape")
        page.locator(POOL).click()
        page.wait_for_timeout(200)
        t.check(state(page)["focus"] == "Next board", "a solved board opened again has the focus on what comes next", state(page)["focus"])
    kept_tab = state(page)["kept"]["tab"]  # read once the box has been shut, which saves
    t.check(kept_tab == "small", "and the one kept is the one to open next time", kept_tab)
    page.wrong = [w for w in page.wrong if "ERR_FAILED" not in w]  # the requests this test stopped
    t.done(page, "late boards")

    page = t.play(box=LARGE)
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("menuitem", name="Play the first three boards").click()
    wait_until(page, "document.querySelectorAll('.box-jar').length === 2", 5)
    page.route("**/pour/middle/*", lambda r: r.abort())
    page.get_by_role("radio", name="Middle").click()
    wait_until(page, f"{foot}.startsWith('No board came')", 5)
    button("Keep this one")
    page.keyboard.press("Escape")  # shut, which saves
    t.check(not state(page)["open"] and state(page)["kept"]["tab"] == "large", "one of the first three kept leaves the size played before as the one to open", state(page)["kept"]["tab"])
    page.wrong = [w for w in page.wrong if "ERR_FAILED" not in w]  # the request this test stopped
    t.done(page, "a first board kept")

    page = t.page(box={**LARGE, "boards": {"large": {"number": 300}, "middle": {"number": 5}}})
    page.route("**/pour/*/*", lambda r: r.abort())
    page.locator(POOL).click()
    wait_until(page, "document.querySelector('.box-foot')?.innerText.startsWith('No board came')", 5)
    page.get_by_role("radio", name="Middle").click()
    wait_until(page, f"{foot}.startsWith('No board came')", 5)
    page.keyboard.press("Escape")
    page.unroute("**/pour/*/*")
    page.locator(POOL).click()
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
    s = state(page)
    t.check(s["tab"] == "Middle", "a size chosen before any board came is the one that opens next", s["tab"])
    page.wrong = [w for w in page.wrong if "ERR_FAILED" not in w]  # the requests this test stopped
    t.done(page, "none came at first")

    page = t.play(box=SMALL)
    page.route("**/pour/middle/*", lambda r: r.abort())
    page.get_by_role("radio", name="Middle").click()
    wait_until(page, f"{foot}.startsWith('No board came')", 5)
    solve(page, [pour])  # the strip is left as it is
    page.reload()
    wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
    page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    page.locator(POOL).click()
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
    s = state(page)
    t.check(s["tab"] == "Small" and kept()["jars"] == first, "after a board that failed, a reload opens the one played on", s["tab"])
    page.get_by_role("radio", name="Middle").click()
    wait_until(page, f"{foot}.startsWith('No board came')", 5)
    page.route("**/pour/large/*", late.append)
    page.get_by_role("radio", name="Large").click()
    button("Keep this one")  # of the strip of the one that failed, while another is on its way
    page.keyboard.press("Escape")  # shut, which saves
    t.check(not state(page)["open"] and state(page)["kept"]["tab"] == "small", "one kept over a board still on its way is the one to open next", state(page)["kept"]["tab"])
    late.pop().abort()
    page.locator(POOL).click()
    page.get_by_role("radio", name="Middle").click()
    wait_until(page, f"{foot}.startsWith('No board came')", 5)
    page.unroute("**/pour/middle/*")
    button("Try again")
    wait_until(page, "document.querySelectorAll('.box-jar').length === 8", 5)
    t.check(state(page)["kept"]["tab"] == "middle", "and one that came at the second asking is the one kept", state(page)["kept"]["tab"])
    page.wrong = [w for w in page.wrong if "ERR_FAILED" not in w]  # the requests this test stopped
    t.done(page, "a tab that failed")


def bad_days(t):
    """Storage that is denied or old, and a PC that is slow or silent, stop no game."""
    page = t.play(box={"lessons": 3, "tab": "small", "boards": {"small": {"number": -4}}})
    t.check(len(state(page)["jars"]) == 6, "a number no board has opens a new one", state(page)["foot"])
    t.done(page, "old numbers")
    page = t.play(box={"lessons": -1})
    t.check(len(state(page)["jars"]) == 2, "nor does a count of lessons there cannot be", state(page)["foot"])
    t.done(page, "old lessons")
    ctx = t.browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.add_init_script("Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('denied', 'SecurityError'); } })")
    page = ctx.new_page()
    page.goto(f"http://{t.addr}/")
    wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
    page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    page.locator(POOL).click()
    t.check(wait_until(page, "document.querySelectorAll('.box-jar').length === 2", 10), "with storage denied the box opens at its first board")
    ctx.close()
    page = t.play(box=SMALL)
    page.route("**/pour/large/*", lambda r: (page.wait_for_timeout(1500), r.continue_()))
    page.get_by_role("radio", name="Large").click()
    t.check(wait_until(page, "document.querySelector('.box-foot').innerText === 'The board is on its way.'", 5), "a slow board is said to be on its way", state(page)["foot"])
    t.check(told(page, "The board is on its way."), "to a screen reader too")
    t.check(wait_until(page, "document.querySelectorAll('.box-jar').length === 10", 10) and state(page)["foot"] == "", "and then it is there", state(page)["foot"])
    page.unroute("**/pour/large/*")
    page.route("**/pour/middle/*", lambda r: r.abort())
    page.get_by_role("radio", name="Middle").click()
    page.wait_for_timeout(500)
    s = state(page)
    t.check(s["foot"].startswith("No board came") and s["foot"].endswith("Try again Keep this one") and s["tab"] == "Large" and len(s["jars"]) == 10, "one that does not come leaves the last one there", [s["foot"], s["tab"]])
    t.check(told(page, "No board came"), "and a screen reader hears it")
    page.unroute("**/pour/middle/*")
    page.get_by_text("Try again").click()
    page.wait_for_timeout(600)
    t.check(len(state(page)["jars"]) == 8 and state(page)["foot"] == "", "and can be asked again", state(page)["foot"])
    page.evaluate("(() => { const of = AbortSignal.timeout; AbortSignal.timeout = (ms) => of.call(AbortSignal, ms / 20); })()")  # half a second for ten
    held = []
    page.route("**/pour/small/*", held.append)
    page.get_by_role("radio", name="Small").click()
    t.check(wait_until(page, "document.querySelector('.box-foot').innerText.startsWith('No board came')", 5), "a PC that never answers is given up on", state(page)["foot"])
    for r in held:
        r.abort()
    page.wrong = [w for w in page.wrong if "ERR_FAILED" not in w]  # the request this test stopped
    t.done(page, "bad days")


# The records of the calendar as the database has them.
KEPT = """() => new Promise((ok, no) => {
  const ask = indexedDB.open('klepsydra.box');
  ask.onerror = () => no(ask.error);
  ask.onsuccess = () => {
    const got = ask.result.transaction('days').objectStore('days').getAll();
    got.onsuccess = () => { ask.result.close(); ok(Object.fromEntries(got.result.map((r) => [`${r.game} ${r.day}`, r]))); };
  };
})"""
# Puts records there, as an older page left them.
PUT = """(rows) => new Promise((ok, no) => {
  const ask = indexedDB.open('klepsydra.box');
  ask.onupgradeneeded = () => { for (const name of ['days', 'half']) ask.result.createObjectStore(name, { keyPath: ['game', 'day'] }); };
  ask.onerror = () => no(ask.error);
  ask.onsuccess = () => {
    const work = ask.result.transaction('days', 'readwrite');
    for (const r of rows) work.objectStore('days').put({ game: 'pour', ...r });
    work.oncomplete = () => { ask.result.close(); ok(); };
  };
})"""
# The stores of the browser that take nothing: the database ("base"; "late", when it takes its time to say so), the page's own ("page"), or both.
REFUSE = """(what) => {
  const no = () => { throw new DOMException('full', 'QuotaExceededError'); };
  window.__put ??= [IDBObjectStore.prototype.put, Storage.prototype.setItem, IDBDatabase.prototype.transaction];
  IDBObjectStore.prototype.put = what.includes('base') ? function () { this.transaction.abort(); } : window.__put[0];
  Storage.prototype.setItem = what.includes('page') ? no : window.__put[1];
  IDBDatabase.prototype.transaction = !what.includes('late') ? window.__put[2] : function (name, mode, more) {
    if (mode !== 'readwrite') return window.__put[2].call(this, name, mode, more);
    const work = { error: new DOMException('full', 'QuotaExceededError'), objectStore: () => ({ get: () => ({}), put() {}, delete() {} }) };
    setTimeout(() => work.onabort(), 600);
    return work;
  };
}"""
# Keeps each picture of the month's vessel that is seen from here on. A page with a clock of its own (Playwright's) has its own frames too, which FRAMES cannot count.
POTS = """() => { window.__pots = new Set(); const look = () => { const c = document.querySelector('.box-pot canvas'); if (c?.checkVisibility() && c.width) window.__pots.add(c.toDataURL()); setTimeout(look, 40); }; look(); }"""
DAILY = {"lessons": 3, "tab": "day"}


def at_calendar(t, *size, rows=(), box=DAILY, at=None, **more):
    """A page on which the box opens at the calendar, with `rows` solved before. `at`: the time it is there."""
    page = t.page(*size, box=box, **more)
    if at:
        page.clock.install(time=at)
    if rows:
        page.evaluate(PUT, list(rows))
    page.locator(POOL).click()
    wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10)
    page.wait_for_timeout(200)
    return page


def solved_days(*numbers, moves=14, fewest=13):
    return [{"day": n, "moves": moves, "fewest": fewest, "hints": 0, "way": "01" * moves, "on": n} for n in numbers]


def calendar_days(t):
    """A day is picked, played, solved and seen again; the month counts it and the year has it; all of it by keys, and said aloud (#1313)."""
    page = at_calendar(t, box={**DAILY, "sound": False})
    today = page.evaluate(TODAY)
    d = days(page)
    t.check(d["picked"] and str(today) in d["days"] and ", today" in d["days"][str(today)] and d["says"] == "Today" and d["row"] == ["The year", "Play"] and d["focus"] == "Play", "it opens at the present day, with Play under the keys", d)
    t.check(d["count"].startswith("0 of ") and d["picked"] in d["said"], "a screen reader hears the month and the day", d["said"])
    page.keyboard.press("PageUp")
    was = days(page)
    t.check(was["month"] != d["month"] and was["focus"].startswith(was["picked"]), "Page Up turns to the month before, and the keys are on its day", [was["month"], was["focus"]])
    for key, by in (("ArrowLeft", -1), ("ArrowUp", -7), ("ArrowRight", 1), ("ArrowDown", 7)):
        before = page.evaluate("document.activeElement.dataset.day")
        page.keyboard.press(key)
        moved = page.evaluate("(b) => { const t = (n) => Date.UTC(n.slice(0, 4), n.slice(4, 6) - 1, n.slice(6)); return (t(document.activeElement.dataset.day) - t(b)) / 864e5; }", before)
        t.check(moved == by, f"{key} goes {by} days on", moved)
    other = page.evaluate("[...document.querySelectorAll('.box-date-of')].find((b) => b.tabIndex < 0).dataset.day")
    at = page.locator(f"[data-day='{other}']").bounding_box()
    page.mouse.move(at["x"] + at["width"] / 2, at["y"] + at["height"] / 2)
    page.mouse.down()
    page.evaluate("window.dispatchEvent(new Event('focus'))")  # the press that brings the window back has the calendar look again
    page.wait_for_timeout(300)
    page.mouse.up()
    t.check(page.evaluate("document.querySelector('.box-date-of[tabindex=\"0\"]').dataset.day") == other, "a press that brings the window back picks its day")
    page.keyboard.press("Home")
    t.check(page.evaluate("document.activeElement.closest('td').cellIndex") == 0, "Home goes to the week's first day")
    page.keyboard.press("End")
    t.check(page.evaluate("document.activeElement.closest('td').cellIndex") == 6, "End to its last")
    t.check(page.evaluate("document.querySelectorAll('.box-grid [tabindex=\"0\"]').length === 1 && document.querySelectorAll('.box-grid [aria-selected=\"true\"]').length === 1"), "one day of the month is a stop of the Tab key, and one is picked")
    day = int(page.evaluate("document.activeElement.dataset.day"))
    page.keyboard.press("Enter")  # on the day picked: it opens
    wait_until(page, "document.querySelectorAll('.box-jar').length === 8 && document.querySelector('.box-stage').checkVisibility()", 10)
    t.check(page.evaluate("document.querySelector('.box-tab:last-child').textContent") == page.evaluate("(n) => new Date(Math.floor(n / 1e4), Math.floor(n / 100) % 100 - 1, n % 100).toLocaleString('en-US', { month: 'short', day: 'numeric' })", day), "the tab says which day is on screen")
    go = way(page, "middle", day)
    solve(page, go[:3])
    page.keyboard.press("c")
    d = days(page)
    t.check(d and "half played" in d["days"][str(day)] and d["row"][-1] == "Go on" and d["count"].startswith("0 of "), "C comes back to the calendar: the day is half played", d)
    page.keyboard.press("Enter")
    wait_until(page, "document.querySelector('.box-stage').checkVisibility()", 10)
    page.wait_for_timeout(200)
    t.check(state(page)["kept"]["boards"]["day"]["pours"] == 3, "and goes on where it was")
    solve(page, go[3:])
    wait_until(page, "document.querySelector('.box-word')", 20)
    page.evaluate(POTS)
    t.check(state(page)["foot"] == f"{PERFECT} Calendar Show me" and state(page)["focus"] == "Calendar", "solved, the calendar is the way on", state(page)["foot"])
    page.keyboard.press("Enter")
    page.wait_for_timeout(100)
    d = days(page)
    t.check(page.locator(f".is-new[data-day='{day}']").count() == 1 and wait_until(page, "window.__pots.size > 5", 5), "its drop falls into the vessel", page.evaluate("window.__pots.size"))
    t.check(d["count"].startswith("1 of ") and ", solved, Olympian" in d["days"][str(day)] and page.locator(f"[data-day='{day}'] .box-medal[data-medal='olympian']").count() == 1, "the month counts it, and the day has its medal", d["days"][str(day)])
    t.check(at_rest(page)[-1] <= 2, "and then nothing moves")
    got = page.evaluate(KEPT)[f"pour {day}"]
    t.check(got == {"game": "pour", "day": day, "moves": len(go), "fewest": len(go), "hints": 0, "way": "".join(f"{a}{b}" for a, b in go), "on": today}, "its pours are kept, the count, the hints and the day it was solved", got)
    choose(page, day)
    d = days(page)
    t.check(d["row"] == ["The year", "Play anew", "See it again"] and d["says"].startswith(f"Olympian: {len(go)} pours."), "a solved day can be seen or played anew", [d["row"], d["says"]])
    page.reload()
    wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
    page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    page.locator(POOL).click()
    wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10)
    page.wait_for_timeout(300)
    while days(page) and str(day) not in days(page)["days"]:
        page.get_by_role("button", name="Month before").click()
    choose(page, day)
    page.get_by_role("button", name="See it again").click()
    wait_until(page, "document.querySelector('.box-word')", 10)
    t.check(state(page)["foot"] == f"{PERFECT} Calendar My pours Show me" and all(j.endswith(": empty") or j.endswith(", full") for j in state(page)["jars"]), "on a page loaded again it is there as it was solved", state(page)["foot"])
    page.get_by_role("button", name="My pours").click()
    t.check(told(page, f"Pour 1 of {len(go)}: ") and "Stop" in state(page)["foot"], "its own pours are played again", state(page)["said"])
    page.get_by_role("button", name="Stop").click()
    page.keyboard.press("n")
    t.check(days(page) is not None, "N goes on to the calendar, too")
    page.get_by_role("button", name="Play anew").click()
    wait_until(page, "document.querySelector('.box-stage').checkVisibility()", 10)
    page.wait_for_timeout(200)
    t.check(state(page)["kept"]["boards"]["day"]["pours"] == 0 and state(page)["foot"] == "", "played anew it begins at its start", state(page)["foot"])
    a, b = next((a, b) for a in range(8) for b in range(8) if [a, b] not in go and page.evaluate("([a, b]) => { const n = (i) => document.querySelectorAll('.box-jar')[i].getAttribute('aria-label'); return !n(a).endsWith('empty') && n(b).endsWith('empty'); }", [a, b]))
    solve(page, [(a, b)])
    calendar(page)
    d = days(page)
    t.check(", solved, Olympian" in d["days"][str(day)], "half played anew, it is still solved", d["days"][str(day)])
    page.get_by_role("button", name="The year").click()
    d = days(page)
    month = day // 100
    t.check(d["year"] == str(day // 10000) and page.locator(f"[data-month='{month}']").get_attribute("aria-label").endswith(f"1 of {page.evaluate('(m) => new Date(Math.floor(m / 100), m % 100, 0).getDate()', month)}") and page.locator(".box-vessel").count() == 12, "the year's twelve vessels stand one press away", page.locator(f"[data-month='{month}']").get_attribute("aria-label"))
    t.check(page.evaluate("document.activeElement.dataset.month") == str(month), "the keys are on the month they came from")
    page.keyboard.press("Escape")
    t.check(state(page)["open"] and days(page)["year"] is None, "Escape goes back to the month")
    page.keyboard.press("Escape")
    t.check(not state(page)["open"], "and then shuts the box")
    t.done(page, "the calendar's days")

    # What is solved is there from the first word on, and a press that brings the window back counts.
    page = at_calendar(t, rows=solved_days(20261230, 20261231, 20270101), at="2027-01-01T12:00:00")
    d = days(page)
    t.check("January 2027, 1 of 31. January 1." in d["said"] and d["picked"] == "January 1" and d["says"].startswith("Gold"), "a solved today is there at the first opening, and a screen reader hears it", [d["said"], d["says"]])
    t.check(d["says"].endswith("Earlier months are open, too."), "with nothing left in the month, it says that there is more", d["says"])
    press_back = """(sel) => { window.__clicked = 0; document.querySelector(sel).addEventListener('click', () => (window.__clicked += 1)); }"""
    page.get_by_role("button", name="The year").click()
    page.get_by_role("button", name="Year before").click()
    for sel in (".box-vessel[data-month='202603']", "[data-day='20260312']"):
        page.evaluate(press_back, sel)
        at = page.locator(sel).bounding_box()
        page.mouse.move(at["x"] + at["width"] / 2, at["y"] + at["height"] / 2)
        page.mouse.down()
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        page.wait_for_timeout(300)
        page.mouse.up()
        t.check(page.evaluate("window.__clicked") == 1, f"a press that brings the window back reaches {sel}")
    t.check(days(page)["picked"] == "March 12" and days(page)["year"] is None, "and does what it says", days(page)["picked"])
    page.evaluate("""() => { const real = window.setTimeout; window.__long = 0; window.setTimeout = (f, ms, ...a) => { if (ms > 60000) window.__long += 1; return real(f, ms, ...a); }; window.dispatchEvent(new Event('focus')); document.getElementById('box').close(); }""")
    page.wait_for_timeout(400)
    t.check(page.evaluate("window.__long") == 0, "shut while it looks, it waits for no midnight", page.evaluate("window.__long"))
    t.done(page, "the calendar at its first opening")

    # A player who fills a year: the arrow stays under the pointer, the place is kept, and the next gap comes next.
    page = at_calendar(t, rows=solved_days(20260601, 20270101), at="2027-01-01T12:00:00", reduced_motion="reduce")
    at = page.get_by_role("button", name="Month before").bounding_box()
    page.mouse.move(at["x"] + at["width"] / 2, at["y"] + at["height"] / 2)
    for _ in range(11):  # back to February 2026, which has four weeks; there are months of five and of six on the way
        page.mouse.down()
        page.mouse.up()
    t.check(days(page)["month"] == "February 2026", "eleven presses in one place turn eleven months back", days(page)["month"])
    t.check(days(page)["picked"] == "February 28", "to the newest day to play", days(page)["picked"])
    use = page.locator(".box-use").inner_text()
    page.keyboard.press("PageDown")
    page.keyboard.press("PageDown")
    page.keyboard.press("PageDown")
    page.keyboard.press("PageDown")
    t.check(use == "Each day you solve fills it a little." and days(page)["month"] == "June 2026" and page.locator(".box-use").inner_text() != use, "an empty vessel says how it fills, and one with a day in it what it was for", [use, page.locator(".box-use").inner_text()])
    for _ in range(4):
        page.keyboard.press("PageUp")
    for _ in range(3):
        page.get_by_role("button", name="Month after").click()
    choose(page, 20260504)
    play_day(page)
    page.keyboard.press("c")
    t.check(days(page) and days(page)["picked"] == "May 4", "a board looked at and not begun leads back to its month", days(page) and days(page)["picked"])
    play_day(page)
    page.get_by_role("radio", name="Small").click()
    wait_until(page, "!document.querySelector('.box-days').checkVisibility() && document.querySelector('.box-stage').checkVisibility()", 10)
    page.wait_for_timeout(300)
    calendar(page)
    t.check(days(page)["month"] == "May 2026", "and so does one of another size", days(page)["month"])
    choose(page, 20260502)
    solve_day(page, play_day(page))
    calendar(page)
    t.check(days(page)["picked"] == "May 3", "after a solve the next gap is picked, not the month's last", days(page)["picked"])
    choose(page, 20260531)
    solve_day(page, play_day(page))
    calendar(page)
    t.check(days(page)["picked"] == "May 30", "and with none after it, the nearest before", days(page)["picked"])
    page.get_by_role("button", name="The year").click()
    page.locator(".box-tab").last.click()
    t.check(days(page)["year"] is None and days(page)["month"] == "January 2027", "Today leads back to this month, from the year and from any other", [days(page)["year"], days(page)["month"]])
    choose(page, 20270101)
    solve(page, way(page, "middle", play_day(page))[:2])
    calendar(page)
    t.check(days(page)["says"].endswith("Half played anew.") and "half played anew" in days(page)["days"]["20270101"], "a solved day that is half played again says so", days(page)["says"])
    page.evaluate("document.getElementById('box').close()")
    page.reload()
    wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
    page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    page.locator(POOL).click()
    t.check(wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10), "shut over the calendar with a board half played under it, it opens there, on a page loaded again too", state(page)["foot"])
    choose(page, 20270102)
    color = "getComputedStyle(document.querySelector('.box-pick .box-go')).backgroundColor"
    was = page.evaluate(color)
    page.locator(".box-pick .box-go").hover(force=True)
    page.wait_for_timeout(300)
    t.check(page.evaluate(color) == was, "a Play that is not open yet does not light up", [was, page.evaluate(color)])
    t.done(page, "filling a year")

    # A board that does not come, and one that takes its time: the keys stay, and the calendar is one press away.
    page = at_calendar(t, service_workers="block")
    page.route("**/pour/middle/*", lambda r: r.abort())
    page.keyboard.press("Enter")
    wait_until(page, "document.querySelector('.box-foot').checkVisibility() && document.querySelector('.box-foot').innerText.includes('No board came')", 5)
    t.check(state(page)["foot"].endswith("Try again Calendar") and state(page)["focus"] == "Try again", "no board came: the keys are on Try again, and Calendar is beside it", [state(page)["foot"], state(page)["focus"]])
    for how, act in (("its button", lambda: page.locator(".box-foot").get_by_role("button", name="Calendar").click()), ("C", lambda: page.keyboard.press("c")), ("the tab", lambda: page.locator(".box-tab").last.click())):
        act()
        t.check(wait_until(page, "document.querySelector('.box-days').checkVisibility()", 3), f"{how} leads back to it")
        page.locator(".box-pick .box-go").click()
        wait_until(page, "document.querySelector('.box-foot').checkVisibility() && document.querySelector('.box-foot').innerText.includes('No board came')", 5)
    page.unroute("**/pour/middle/*")
    calendar(page)
    held = []
    page.route("**/pour/middle/*", held.append)
    page.locator(".box-pick .box-go").focus()
    page.keyboard.press("Enter")
    wait_until(page, "document.querySelector('.box-foot').innerText.includes('on its way')", 5)
    t.check(page.evaluate("document.getElementById('box').contains(document.activeElement)"), "while a board is on its way the box keeps the keys")
    held[0].continue_()
    wait_until(page, "document.querySelectorAll('.box-jar').length === 8", 10)
    page.wait_for_timeout(200)
    t.check(page.evaluate("document.activeElement.matches('.box-jar')"), "and then the board has them", state(page)["focus"])
    page.wrong = [w for w in page.wrong if "ERR_FAILED" not in w and "Failed to fetch" not in w]
    t.done(page, "a board that does not come")

    # Only what is there can be turned to, and no day opens before it is there.
    page = at_calendar(t, at="2027-02-10T12:00:00")
    d = days(page)
    t.check(d["month"] == "February 2027" and d["picked"] == "February 10" and len(d["days"]) == 28, "a month has its own days", [d["month"], len(d["days"])])
    t.check(page.get_by_role("button", name="Month after").get_attribute("aria-disabled") == "true", "there is no month after the present one")
    page.keyboard.press("PageDown")
    choose(page, 20270211)
    asked = len(page.asked_for)
    page.locator("[data-day='20270211']").click()
    page.keyboard.press("Enter")
    d = days(page)
    t.check(d and d["says"] == "Opens on its day." and not [u for u in page.asked_for[asked:] if "/pour/" in u] and "not open yet" in d["days"]["20270211"], "a later day stays shut, and says so", d and d["says"])
    for _ in range(2):
        page.keyboard.press("Shift+PageUp")
    d = days(page)
    t.check(d["month"] == "January 2026" and page.get_by_role("button", name="Month before").get_attribute("aria-disabled") == "true", "and the first month is January 2026", d["month"])
    t.done(page, "the calendar's ends")

    # One lock for all of them (#1331).
    page = t.play(box={"lessons": 1})
    page.keyboard.press("c")
    t.check(days(page) is None and REFUSED in state(page)["foot"], "the calendar opens once the first three are solved, and says so", state(page)["foot"])
    t.done(page, "the calendar locked")


def solve_day(page, day):
    """Play the picked day to its end."""
    solve(page, way(page, "middle", day))
    wait_until(page, "document.querySelector('.box-word')", 20)


def calendar_kept(t):
    """No solve is ever lost: an app that is killed, two windows, a store that is full or refuses, and what is broken or from before (#1313)."""
    # Killed the moment a day is solved.
    with tempfile.TemporaryDirectory() as home:
        kind = t.browser.browser_type
        day = 0
        for run in range(2):
            ctx = kind.launch_persistent_context(home, executable_path=os.environ.get("KLEPSYDRA_CHROME") or None, viewport={"width": 1280, "height": 800}, args=["--remote-debugging-port=0"])
            page = ctx.new_page()
            if not run:
                page.add_init_script(f"localStorage['klepsydra.box'] ??= {json.dumps(json.dumps(DAILY))}")
            page.goto(f"http://{t.addr}/")
            page.asked_for = []
            page.on("request", lambda r, to=page.asked_for: to.append(r.url))
            wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
            page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
            if run:
                kept = page.evaluate(KEPT)
                t.check(f"pour {day}" in kept and kept[f"pour {day}"]["way"], "killed the moment it was solved, the day is there again, with its pours", kept)
                ctx.close()
                break
            page.wait_for_timeout(6000)  # the store of the page itself has been written once, and waits longer for its next time
            page.locator(POOL).click()
            wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10)
            day = play_day(page)
            solve(page, way(page, "middle", day))
            wait_until(page, "JSON.parse(localStorage['klepsydra.box']).boards.day?.mine", 5)
            page.wait_for_timeout(100)
            pid = next(int(p.name) for p in pathlib.Path("/proc").iterdir() if p.name.isdigit() and home in read(p / "cmdline") and "--type=" not in read(p / "cmdline"))
            os.kill(pid, signal.SIGKILL)
            with contextlib.suppress(Exception):
                ctx.close()

    # Two windows, each with a day of its own, and then both with one.
    one = at_calendar(t, at="2027-02-10T12:00:00")
    two = one.context.new_page()
    two.asked_for = []
    two.on("request", lambda r: two.asked_for.append(r.url))
    two.clock.install(time="2027-02-10T12:00:00")
    two.goto(f"http://{t.addr}/")
    wait_until(two, "document.querySelectorAll('.card').length > 0", 15)
    two.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    two.locator(POOL).click()
    wait_until(two, "document.querySelector('.box-days')?.checkVisibility()", 10)
    choose(two, 20270203)
    for page, n in ((one, 20270210), (two, 20270203)):
        t.check(play_day(page) == n, f"{n} is opened in a window of its own")
    solve_day(one, 20270210)
    solve_day(two, 20270203)
    t.check(set(one.evaluate(KEPT)) == {"pour 20270210", "pour 20270203"}, "two windows, a day each: both are kept", list(one.evaluate(KEPT)))
    calendar(one)
    t.check(wait_until(one, "document.querySelector('.box-count').textContent === '2 of 28'", 5), "and the one has the other's", days(one)["count"])
    for page in (one, two):  # both open the 1st; the one that is done last took more pours
        if page is two:
            calendar(page)
        choose(page, 20270201)
        play_day(page)
    go = way(one, "middle", 20270201)
    solve(one, go)
    wait_until(one, "document.querySelector('.box-word')", 20)
    solve(two, go[:1])
    two.get_by_role("button", name="Hint").click()
    wait_until(two, "document.querySelector('.box-foot').innerText.includes('arrow')", 5)
    solve(two, [(a, b) for a, b in way(two, jars=two.evaluate("JSON.parse(localStorage['klepsydra.box']).boards.day.jars"))])
    two.wait_for_timeout(1500)
    got = one.evaluate(KEPT)["pour 20270201"]
    t.check(got["moves"] == len(go) and got["hints"] == 0, "both with one day: the better solve stays, whichever comes last", got)
    calendar(one)
    choose(one, 20270204)
    play_day(one)
    go = way(one, "middle", 20270204)
    solve(one, go[:-1])
    better = {"game": "pour", "day": 20270204, "moves": len(go) - 1, "fewest": len(go) - 1, "hints": 0, "way": None, "on": 20270204}
    one.evaluate(PUT, [better])  # by another window, and this one has not heard of it
    solve(one, go[-1:])
    one.wait_for_timeout(1500)
    got = one.evaluate(KEPT)["pour 20270204"]
    t.check(got["moves"] == len(go) - 1, "a better solve that this window has not heard of is not written over", got)
    t.done(one, "two windows")
    one = t.play(box={"lessons": 2})  # a window where the third is not solved yet, and another where it is
    two = one.context.new_page()
    two.goto(f"http://{t.addr}/")
    two.evaluate("localStorage['klepsydra.box'] = JSON.stringify({ ...JSON.parse(localStorage['klepsydra.box']), lessons: 3 })")
    one.wait_for_timeout(200)
    solve(one, way(one, "lesson", 2)[:1])
    t.check(one.evaluate("JSON.parse(localStorage['klepsydra.box']).lessons") == 3, "and a window with an older count locks nothing again")
    t.done(one, "the lock in two windows")

    # Both stores refuse.
    page = at_calendar(t, at="2027-02-10T12:00:00")
    page.evaluate(REFUSE, ["base"])
    day = play_day(page)
    solve_day(page, day)
    page.wait_for_timeout(300)
    t.check("not saved" not in state(page)["foot"] and page.evaluate("(d) => localStorage[`klepsydra.day.pour.${d}`]", day), "the database refuses: the day has an entry beside it, and nobody is troubled", state(page)["foot"])
    page.evaluate(REFUSE, ["base", "page"])
    calendar(page)
    for n in (2, 3):
        nth = play_day(page)
        solve_day(page, nth)
        page.wait_for_timeout(400)
        said = "not saved" in state(page)["foot"] and page.locator("#box-line").evaluate("(e) => e.classList.contains('is-on')")
        t.check(said == (n == 2), "both refuse: the player is told" if n == 2 else "and is told once", state(page)["foot"])
        calendar(page)
        t.check(days(page)["count"] == f"{n} of 28", "and the day counts while the page is there", days(page)["count"])
    page.evaluate(REFUSE, [])
    page.get_by_role("radio", name="Small").click()
    wait_until(page, "document.querySelectorAll('.box-jar').length === 6", 10)
    calendar(page)
    t.check(wait_until(page, "!Object.keys(localStorage).some((k) => k.startsWith('klepsydra.day.'))", 5) and len(page.evaluate(KEPT)) == 3, "once there is room again, all of them are saved", list(page.evaluate(KEPT)))
    t.done(page, "refused")



def calendar_before(t):
    """What is broken costs its own day's details and no other day; a day from before the calendar is taken over; and half played ones wait (#1313)."""
    first = t.page()
    go = way(first, "middle", 20270102)
    rows = [*solved_days(20270101, 20270103, 20270104), {"day": 20270105, "moves": "x", "way": [1], "on": {}}, {"day": "20270106"}, {"day": 20271350}, {"day": 20270107, "moves": 3, "fewest": 13, "hints": 0, "way": "".join(f"{a}{b}" for a, b in way(first, "middle", 20270107)[:3]), "on": 20270107}]
    first.context.close()
    old = {**DAILY, "boards": {"day": {"number": 20270102, "mine": "solved", "won": len(go) + 2, "jars": [[0], [0]], "pours": 0, "past": []}}}
    page = at_calendar(t, rows=rows, box=old, at="2027-01-20T12:00:00")
    t.check(wait_until(page, "document.querySelector('[data-day=\"20270102\"]').ariaLabel.includes('solved')", 5), "a day solved before there was a calendar is taken over", days(page)["days"]["20270102"])
    d = days(page)
    t.check([n for n in range(20270101, 20270121) if "solved" in d["days"][str(n)]] == [20270101, 20270102, 20270103, 20270104, 20270105, 20270107], "what is broken is solved all the same, and costs no other", d["count"])
    t.check(page.get_by_role("button", name="Month after").get_attribute("aria-disabled") == "true", "nor does a day that there is not add a month")
    t.check(wait_until(page, "document.querySelector('[data-day=\"20270102\"] .box-medal')", 5), "its medal is found out")
    choose(page, 20270105)
    t.check(days(page)["row"] == ["The year", "Play anew"] and days(page)["says"] == "Solved.", "one whose pours are unknown can be played anew", days(page))
    choose(page, 20270107)
    page.get_by_role("button", name="See it again").click()
    wait_until(page, "document.querySelector('.box-stage').checkVisibility()", 10)
    page.wait_for_timeout(200)
    t.check(state(page)["foot"] == "" and state(page)["kept"]["boards"]["day"]["pours"] == 0, "and so can one whose pours do not solve it", state(page)["foot"])
    t.done(page, "broken days")
    jars = {c: [c] * 4 for c in range(8)}
    mine = {"number": 20270108, "mine": "clean", "won": 1, "pours": 1, "hints": 0, "jars": [*[jars[c] for c in range(5)], [5] * 4, [], []], "past": [{"jars": [*[jars[c] for c in range(5)], [5, 5], [5, 5], []], "pours": 0}]}
    page = t.page(box={**DAILY, "boards": {"day": mine}})
    page.evaluate(REFUSE, ["base", "page"])
    page.locator(POOL).click()
    unsaved = "Boolean(document.querySelector('.box-pick')?.innerText.includes('not saved'))"
    t.check(wait_until(page, unsaved, 10), "one that no store takes is told, too")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(300)
    t.check(page.evaluate(unsaved), "and the words stay while the calendar looks again")
    page.keyboard.press("ArrowLeft")
    t.check(not page.evaluate(unsaved), "until another day is picked")
    page.context.close()
    page = at_calendar(t, box={**DAILY, "boards": {"day": mine}}, at="2027-01-20T12:00:00")
    wait_until(page, "document.querySelector('[data-day=\"20270108\"]').ariaLabel.includes('solved')", 5)
    t.check(page.evaluate(KEPT)["pour 20270108"]["way"] == "65", "the pours of the old one are kept with it", page.evaluate(KEPT))
    # A window still open with a klepsydra from before the calendar keeps its solve in the one entry, which this window writes over.
    old = page.context.new_page()
    old.goto(f"http://{t.addr}/")
    old.evaluate("(mine) => { const k = JSON.parse(localStorage['klepsydra.box']); k.boards.day = mine; localStorage['klepsydra.box'] = JSON.stringify(k); }", {**mine, "number": 20270109})
    t.check(wait_until(page, "document.querySelector('[data-day=\"20270109\"]').ariaLabel.includes('solved')", 5), "a day solved in an older window is taken over at once")
    choose(page, 20270111)
    play_day(page)
    solve(page, way(page, "middle", 20270111)[:1])
    page.wait_for_timeout(300)
    t.check("pour 20270109" in page.evaluate(KEPT), "and is there when its entry has gone", list(page.evaluate(KEPT)))
    t.done(page, "a day from before")

    # The database is slow to say no, and the box is shut meanwhile: it is told when somebody is there to read it, and by the day's name.
    page = at_calendar(t, at="2027-01-20T12:00:00", reduced_motion="reduce")
    day = play_day(page)
    page.evaluate(REFUSE, ["late", "page"])
    solve_day(page, day)
    page.evaluate("document.getElementById('box').close()")
    page.wait_for_timeout(1500)
    page.locator(POOL).click()
    page.wait_for_timeout(300)
    t.check("January 20 is solved but not saved" in days(page)["says"], "not saved while the box was shut: it is said when it opens", days(page)["says"])
    page.context.close()

    # A half-played board that the database refuses has an entry beside it, too.
    page = at_calendar(t, at="2027-01-20T12:00:00")
    page.evaluate(REFUSE, ["base"])
    day = play_day(page)
    solve(page, way(page, "middle", day)[:4])
    calendar(page)
    choose(page, 20270119)
    play_day(page)
    page.wait_for_timeout(300)
    t.check(page.evaluate("JSON.parse(localStorage['klepsydra.half.pour.20270120']).pours") == 4, "the database refuses a half-played board: it is beside it")
    page.reload()
    wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
    page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    page.locator(POOL).click()
    wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10)
    choose(page, day)
    t.check(days(page)["row"][-1] == "Go on", "and is there on a page loaded again", days(page)["row"])
    play_day(page)
    t.check(state(page)["kept"]["boards"]["day"]["pours"] == 4, "with its pours")
    page.evaluate(REFUSE, ["base", "page"])
    calendar(page)
    choose(page, 20270118)
    solve_day(page, play_day(page))
    t.check(wait_until(page, "document.querySelector('.box-foot').innerText.includes('January 18 is solved but not saved')", 3), "both refuse: a solve is told first", state(page)["foot"])
    calendar(page)
    t.check(wait_until(page, "document.querySelector('.box-pick').innerText.includes('January 20, half played, is not saved')", 3), "and the half-played board that it came after is told, too", days(page)["says"])
    page.context.close()

    # Seen again and begun anew from there, a solved day is a try of its own, and takes the place of a shorter one.
    first = t.page()
    go = way(first, "middle", 20270110)
    first.context.close()
    page = at_calendar(t, rows=[{"day": 20270110, "moves": len(go), "fewest": len(go), "hints": 0, "way": "".join(f"{a}{b}" for a, b in go), "on": 20270110}], at="2027-01-20T12:00:00")
    choose(page, 20270110)
    page.get_by_role("button", name="Play anew").click()
    wait_until(page, "document.querySelector('.box-stage').checkVisibility()", 10)
    page.wait_for_timeout(200)
    solve(page, go[:3])
    for n in (20270111, 20270110):
        calendar(page)
        choose(page, n)
        if n == 20270111:
            play_day(page)
    page.get_by_role("button", name="See it again").click()
    wait_until(page, "document.querySelector('.box-stage').checkVisibility()", 10)
    page.wait_for_timeout(200)
    page.keyboard.press("r")
    other = {6: 7, 7: 6}  # the two empty jars the other way round: a way of its own
    solve(page, [[other.get(a, a), other.get(b, b)] for a, b in go[:6]])
    calendar(page)
    choose(page, 20270111)
    play_day(page)
    calendar(page)
    choose(page, 20270110)
    page.get_by_role("button", name="Go on").click()
    wait_until(page, "document.querySelector('.box-stage').checkVisibility()", 10)
    page.wait_for_timeout(200)
    t.check(state(page)["kept"]["boards"]["day"]["pours"] == 6, "begun anew from a solved board, a try is kept", state(page)["kept"]["boards"]["day"]["pours"])
    calendar(page)
    choose(page, 20270111)
    play_day(page)
    calendar(page)
    choose(page, 20270110)
    page.get_by_role("button", name="See it again").click()
    wait_until(page, "document.querySelector('.box-stage').checkVisibility()", 10)
    page.wait_for_timeout(200)
    page.keyboard.press("u")
    solve(page, go[-1:])
    page.wait_for_timeout(300)
    calendar(page)
    choose(page, 20270110)
    t.check("Go on" in days(page)["row"], "the last pour of the solve made once more takes no try away", days(page)["row"])
    t.done(page, "a try from a solved board")

    # Two windows: one that is put away untouched, or plays the other game, writes its own state over the board of the first.
    for game in ("Pour", "Escape"):
        page = at_calendar(t, rows=solved_days(20270120, *([20270112] if game == "Escape" else [])), at="2027-01-20T12:00:00")  # the second time the day was solved before
        choose(page, 20270112)
        play_day(page)
        other = page.context.new_page()
        other.asked_for = []
        other.on("request", lambda r: other.asked_for.append(r.url))
        other.goto(f"http://{t.addr}/")
        wait_until(other, "document.querySelectorAll('.card').length > 0", 15)
        other.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        other.locator(POOL).click()
        wait_until(other, "document.querySelector('.box-stage')?.checkVisibility() || document.querySelector('.box-days')?.checkVisibility()", 10)
        calendar(other) if not days(other) else None
        choose(other, 20270112)
        play_day(other)
        if game == "Escape":
            other.locator(".box-which").click()
            other.get_by_role("menuitemradio", name="Escape").click()
            wait_until(other, "document.querySelector('.box-head-of')", 10)
            other.wait_for_timeout(500)
        go = way(page, "middle", 20270112)
        solve(page, go[:5])
        calendar(other) if game == "Pour" else other.evaluate("document.getElementById('box').close()")
        other.wait_for_timeout(300)
        page.reload()
        wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        page.locator(POOL).click()
        if game == "Escape":  # the last game played, in any window, is the one that opens
            wait_until(page, "document.querySelector('.box-head-of')", 10)
            page.locator(".box-which").click()
            page.get_by_role("menuitemradio", name="Pour").click()
            page.wait_for_timeout(500)
            calendar(page) if not days(page) else None
        wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10)
        choose(page, 20270112)
        t.check("Go on" in days(page)["row"], f"a window in {game} takes no pours from another's board when it writes", days(page)["row"])
        page.get_by_role("button", name="Go on").click()
        wait_until(page, "document.querySelector('.box-stage').checkVisibility()", 10)
        page.wait_for_timeout(200)
        t.check(state(page)["kept"]["boards"]["day"]["pours"] == 5, "all of them are there", state(page)["kept"]["boards"]["day"]["pours"])
        page.context.close()

    # A solve that was refused is tried again with nobody doing a thing; the calendar says which it is; and a worse one says that the better one stays.
    page = at_calendar(t, at="2027-01-20T12:00:00", reduced_motion="reduce")
    page.evaluate(REFUSE, ["base", "page"])
    solve_day(page, play_day(page))
    calendar(page)
    choose(page, 20270120)
    t.check(days(page)["says"].endswith("Not saved yet."), "the calendar says which day is not saved yet", days(page)["says"])
    page.evaluate(REFUSE, [])
    page.clock.fast_forward(21000)
    t.check(wait_until(page, "!document.querySelector('.box-date span').textContent.includes('Not saved')", 5) and "pour 20270120" in page.evaluate(KEPT), "what was refused is saved as soon as there is room, and nothing was pressed", days(page)["says"])
    page.get_by_role("button", name="Play anew").click()
    wait_until(page, "document.querySelector('.box-stage').checkVisibility()", 10)
    page.wait_for_timeout(200)
    go = way(page, "middle", 20270120)
    a, b = go[0]  # the first pour, into an empty jar, goes round by the other one
    o = next(j for j in (6, 7) if j != b)
    turned = {b: o, o: b}
    solve(page, [[a, b], [b, o], *[[turned.get(x, x), turned.get(y, y)] for x, y in go[1:]]])
    page.wait_for_timeout(300)
    t.check(f"Your {len(go)} pours are still this day's best." in state(page)["foot"], "a worse one says that the better one stays", state(page)["foot"])
    page.clock.fast_forward(13 * 3600 * 1000)
    page.keyboard.press("r")
    t.check(page.locator(".box-tab").last.inner_text() == "Jan 20", "after midnight the tab says whose board it is", page.locator(".box-tab").last.inner_text())
    t.done(page, "refused, then saved")

    # A board half played that was refused, and is saved before anybody could be told of it: nothing is said.
    page = at_calendar(t, at="2027-01-20T12:00:00", reduced_motion="reduce")
    page.evaluate(REFUSE, ["base", "page"])
    solve(page, way(page, "middle", play_day(page))[:3])
    calendar(page)
    choose(page, 20270119)
    day = play_day(page)
    page.wait_for_timeout(300)
    page.evaluate(REFUSE, [])
    page.clock.fast_forward(21000)
    page.wait_for_timeout(500)
    solve_day(page, day)
    page.wait_for_timeout(300)
    t.check("not saved" not in state(page)["foot"], "what was saved meanwhile is not said to be unsaved", state(page)["foot"])
    page.context.close()

    # Half played, a day waits while others are played.
    page = at_calendar(t, at="2027-01-20T12:00:00")
    left = {}
    for n in (20270120, 20270104, 20270109):
        choose(page, n)
        t.check(play_day(page) == n, f"{n} is opened")
        solve(page, way(page, "middle", n)[:2])
        left[n] = state(page)["jars"]
        calendar(page)
    for n, was in left.items():
        choose(page, n)
        t.check(days(page)["row"][-1] == "Go on", f"{n} is half played", days(page)["row"])
        page.locator(".box-go").locator("visible=true").click()
        wait_until(page, "document.querySelector('.box-stage').checkVisibility()", 10)
        page.wait_for_timeout(200)
        t.check(state(page)["jars"] == was, f"{n} goes on where it was")
        calendar(page)
    t.done(page, "half played")


def read(path):
    try:
        return path.read_text().replace("\0", " ")
    except OSError:
        return ""


def calendar_clock(t):
    """The days are the player's own: midnight, a new year, another time zone and the change of the clock lose nothing and open no later day (#1313)."""
    page = at_calendar(t, at="2026-12-31T23:58:00-05:00", timezone_id="America/New_York")
    t.check(days(page)["picked"] == "December 31", "the last day of a year", days(page)["picked"])
    page.clock.fast_forward("03:00")
    t.check(wait_until(page, "document.querySelector('.box-tablet .box-month').textContent === 'January 2027'", 5) and days(page)["picked"] == "January 1", "midnight passes: the new year is there, and nothing was pressed", days(page)["month"])
    page.keyboard.press("PageUp")
    choose(page, 20261231)
    t.check("solved" not in days(page)["days"]["20261231"] and play_day(page) == 20261231, "the day before can still be played")
    t.done(page, "the new year")

    page = t.page(box=DAILY)
    clock = page.context.new_cdp_session(page)
    clock.send("Emulation.setTimezoneOverride", {"timezoneId": "America/New_York"})
    page.clock.install(time="2027-03-13T23:50:00-05:00")
    page.locator(POOL).click()
    wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10)
    day = play_day(page)
    page.clock.fast_forward("10:00:00")  # past midnight, and past the hour that the clock leaves out
    solve_day(page, day)
    got = page.evaluate(KEPT)
    t.check(day == 20270313 and got[f"pour {day}"]["on"] == 20270314, "a board that is open over midnight is solved as its own day, and keeps when", got)
    page.keyboard.press("Escape")
    page.locator(POOL).click()
    page.wait_for_timeout(200)
    d = days(page)
    t.check(", today" in d["days"]["20270314"] and "solved" in d["days"]["20270313"] and len(d["days"]) == 31, "the day the clock changes is one day, as every other", d["days"]["20270314"])
    for zone, now in (("Pacific/Auckland", 20270315), ("Pacific/Honolulu", 20270314)):
        clock.send("Emulation.setTimezoneOverride", {"timezoneId": zone})
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        t.check(wait_until(page, f"document.querySelector('.box-date-of[aria-current]')?.dataset.day === '{now}'", 5) and "solved" in days(page)["days"]["20270313"], f"in {zone} it is another day, and what is solved stays", days(page)["days"][str(now)])
    t.done(page, "the clock")

    # Solved in Auckland, and then flown to Honolulu: that day is later than the present one.
    page = at_calendar(t, rows=solved_days(20270401), at="2027-03-31T12:00:00Z", timezone_id="Pacific/Honolulu")
    page.get_by_role("button", name="Month after").click()
    d = days(page)
    t.check("solved" in d["days"]["20270401"] and "not open yet" in d["days"]["20270402"], "a solve of a later day is not hidden, and opens no other", [d["days"]["20270401"], d["days"]["20270402"]])
    t.done(page, "flown west")

    # A month is whole with its last day and not before, whatever its length. (That the vessel is then full, and only then, is src/games-calendar.test.js's.)
    ends = {202601: 31, 202602: 28, 202604: 30, 202802: 29}
    for short in (1, 0):
        page = at_calendar(t, rows=solved_days(*(m * 100 + d for m, n in ends.items() for d in range(1, n + 1 - short))), at="2028-03-15T12:00:00")
        for month, n in reversed(ends.items()):
            while page.evaluate("Math.floor(document.querySelector('.box-date-of').dataset.day / 100)") > month:
                page.keyboard.press("PageUp")
            last = f"[data-day='{month * 100 + n}']"
            whole = wait_until(page, f"document.querySelector('.box-count').textContent === '{n - short} of {n}'", 5)
            t.check(whole and ("solved" in page.locator(last).get_attribute("aria-label")) == (not short), f"{month}: {n - short} of {n}", days(page)["count"])
        t.done(page, f"months {'a day short' if short else 'whole'}")

    # A day goes by with the page open: what was only looked at, and another month, are yesterday's business.
    for other in (False, True):
        page = at_calendar(t, at="2026-12-31T12:00:00", reduced_motion="reduce")
        if other:
            page.get_by_role("button", name="Month before").click()
        else:
            play_day(page)
        page.evaluate("document.getElementById('box').close()")
        page.clock.fast_forward(24 * 3600 * 1000)
        page.locator(POOL).click()
        page.wait_for_timeout(500)
        if other:  # shut over the calendar, it is there as it was; opened anew, it begins at the present day
            play_day(page)
            page.get_by_role("radio", name="Small").click()
            wait_until(page, "!document.querySelector('.box-days').checkVisibility()", 10)
            page.wait_for_timeout(300)
            page.clock.fast_forward(24 * 3600 * 1000)
        calendar(page) if not days(page) else None
        want = "January 2" if other else "January 1"
        t.check(days(page)["month"] == "January 2027" and days(page)["picked"] == want, f"the next day it begins at that day, whatever was looked at ({'another month' if other else 'a board'})", [days(page)["month"], days(page)["picked"]])
        page.context.close()

    # Today, pressed while another board is on its way: that one does not come after all.
    page = at_calendar(t, at="2027-01-20T12:00:00", reduced_motion="reduce")
    held = []
    page.route("**/pour/small/*", held.append)
    page.get_by_role("radio", name="Small").click()
    page.wait_for_timeout(100)
    page.locator(".box-tab").last.click()
    held[0].continue_()
    page.wait_for_timeout(800)
    t.check(days(page) and page.locator(".box-tab").last.get_attribute("aria-checked") == "true", "the last of two quick taps counts: Today stays", state(page)["foot"])
    page.evaluate("document.getElementById('box').close()")
    t.check([state(page)["kept"][k] for k in ("tab", "calendar")] == ["day", True], "and is what opens the next time", state(page)["kept"]["tab"])
    page.context.close()


SPILLS = """() => {
  const box = document.getElementById('box'), r = (e) => e.getBoundingClientRect(), all = [...box.querySelectorAll('button, .box-date, .box-date > *, .box-count, .box-month, .box-pot-name, .box-use')].filter((e) => e.checkVisibility());
  const out = all.filter((e) => r(e).right > innerWidth + 0.5 || r(e).bottom > innerHeight + 0.5 || r(e).left < -0.5 || r(e).top < -0.5 || e.scrollWidth > e.clientWidth + 1 && e.clientWidth).map((e) => e.textContent || e.ariaLabel);
  const apart = [...box.querySelectorAll('.box-tablet, .box-date, .box-pick .box-row, .box-pot-name, .box-use, .box-head, .box-pot, .box-shelf .box-page, .box-twelve')].filter((e) => e.checkVisibility());
  const meet = apart.flatMap((a, i) => apart.slice(i + 1).filter((b) => Math.min(r(a).right, r(b).right) - Math.max(r(a).left, r(b).left) > 1 && Math.min(r(a).bottom, r(b).bottom) - Math.max(r(a).top, r(b).top) > 1).map((b) => `${a.className} ${b.className}`));
  const t = box.querySelector('.box-tablet'), page = t.checkVisibility() && r(t.querySelector('.box-month')).right > r(t.querySelector('.box-count')).left - 2;
  const marks = [...box.querySelectorAll('.box-date-of')].filter((b) => b.checkVisibility() && (() => { const [n, m] = [...b.children].map(r), c = r(b); return m.right > c.right + 1 || m.bottom > c.bottom + 1 || n.left < c.left - 1 || Math.min(n.right, m.right) - Math.max(n.left, m.left) > 1 && m.top < n.top + 8; })()).map((b) => b.dataset.day);
  const small = all.filter((e) => e.matches('button') && (r(e).width < 24 || r(e).height < 24)).map((e) => e.textContent);
  return { out, meet, page, marks, small };
}"""


def calendar_sizes(t):
    """The calendar and the year at every size, upright, on its side and in half a window; with no motion, and with words that hold in both schemes (#1313)."""
    clear = {"out": [], "meet": [], "page": False, "marks": [], "small": []}
    rows = [{**r, "moves": 13 + n % 9, "way": "01" * (13 + n % 9), "on": 20270110} for n, r in enumerate(solved_days(*(20261200 + d for d in range(1, 31))))]
    for touch, sizes in ((False, ((1920, 1080), (1440, 900), (1280, 720), (1280, 600), (1021, 700), (1020, 700), (960, 1000), (960, 600), (701, 900), (701, 790), (701, 520), (701, 481))), (True, ((430, 932), (390, 844), (360, 740), (360, 640), (320, 568), (932, 430), (844, 390), (740, 360), (667, 375), (640, 360), (568, 320)))):
        page = at_calendar(t, *sizes[0], rows=rows, at="2027-01-15T12:00:00", has_touch=touch)
        for month, day in (("January 2027", "20270115"), ("December 2026", "20261224"), ("August 2026", "20260830")):  # six weeks, the longest words, six weeks from a Saturday on
            while days(page)["month"] != month:
                page.keyboard.press("PageUp")
            choose(page, day)
            for w, h in sizes:
                page.set_viewport_size({"width": w, "height": h})
                page.wait_for_timeout(60)
                got = page.evaluate(SPILLS)
                t.check(got == clear, f"{month} at {w}x{h}: all of it is in its place", got)
                if month == "December 2026":
                    pot = page.locator(".box-pot").bounding_box()
                    t.check(min(pot["width"], pot["height"]) >= 64, f"at {w}x{h} the vessel can be seen", pot)
        page.get_by_role("button", name="The year").click()
        for w, h in sizes:
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(60)
            got = page.evaluate(SPILLS)
            t.check(got == clear, f"the year at {w}x{h}: all of it is in its place", got)
        t.done(page, f"the calendar's sizes, {'touch' if touch else 'mouse'}")
    words = FAINT.replace(".box-which, ", ".box-month, .box-count, .box-use, .box-pot-name, .box-date strong, .box-date span, .box-date-of, .box-grid th, .box-vessel strong, .box-vessel span, .box-which, ")
    page = at_calendar(t, rows=[r for r in rows if r["day"] != 20261202], at="2027-01-15T12:00:00", reduced_motion="reduce")
    for scheme in ("dark", "light"):
        page.evaluate("(s) => { document.documentElement.dataset.scheme = s; }", scheme)
        faint = page.evaluate(words)
        t.check(faint == [], f"{scheme}: every word of the calendar holds 4.5:1", faint)
        edges = page.evaluate(EDGES)
        t.check(edges == [], f"{scheme}: and every button's edge 3:1", edges)
    page.keyboard.press("PageUp")
    choose(page, 20261231)
    day = play_day(page)
    solve_day(page, day)
    page.evaluate(POTS)
    page.keyboard.press("Enter")
    page.wait_for_timeout(600)
    t.check(days(page)["count"] == "30 of 31" and page.evaluate("window.__pots.size") == 1 and not page.evaluate("document.querySelector('.box-days').getAnimations({ subtree: true }).length"), "no motion: the day is in its month at once", [days(page)["count"], page.evaluate("window.__pots.size")])
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("menuitemcheckbox", name="Medals and count").click()
    page.keyboard.press("Escape")
    choose(page, 20261224)
    t.check(page.locator(".box-date-of .box-medal").count() == 0 and page.locator(".box-date-of .box-hole.is-full").count() == 30 and days(page)["says"].startswith("18 pours. 13 is perfect."), "with the medals off a solved day has a tick", days(page)["says"])
    t.done(page, "the calendar, no motion")

    # A finger turns the page; the tap that ends a swipe picks nothing.
    page = at_calendar(t, 390, 844, at="2027-01-15T12:00:00", has_touch=True, is_mobile=True)
    cdp = page.context.new_cdp_session(page)

    def swipe(x0, x1, y0=600, y1=604):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x0, "y": y0}]})
        for k in range(1, 6):
            cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x0 + (x1 - x0) * k / 5, "y": y0 + (y1 - y0) * k / 5}]})
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        page.wait_for_timeout(120)
        return days(page)["month"]

    t.check(swipe(100, 300) == "December 2026" and days(page)["picked"] == "December 31", "a swipe to the right is the month before, at the newest day to play", days(page))
    t.check(swipe(300, 100) == "January 2027" and days(page)["picked"] == "January 15", "one to the left the month after, and today", days(page)["month"])
    behind = "[scrollY, ...[...document.querySelectorAll('main, body, .wall')].map((e) => e.scrollTop)].join()"
    was = page.evaluate(behind)
    swipe(200, 204, 700, 300)
    page.wait_for_timeout(300)
    t.check(page.evaluate(behind) == was, "a swipe up moves nothing behind the box", [was, page.evaluate(behind)])
    t.check(swipe(300, 100) == "January 2027", "and there is none after the present one", days(page)["month"])
    t.check(swipe(200, 210, 500, 640) == "January 2027", "nor does a finger that goes down turn it")
    t.done(page, "the calendar, by finger")


# What the calendar knows of a finish: a step beside the month's or the year's days, as days.js keeps it. [[span, step]]
STEP = PUT.replace("for (const r of rows) work.objectStore('days').put({ game: 'pour', ...r })", "for (const [day, step] of rows) work.objectStore('days').put({ game: 'pour', day, step })")
# The finish that is on, as a person has it.
FEST = """() => {
  const box = document.getElementById('box'), q = (s) => box.querySelector(s), fest = q('.box-fest');
  const on = Boolean(fest?.checkVisibility()), word = on && Number(getComputedStyle(q('.box-fest-word')).opacity) > 0.5;
  return {
    on, name: on ? q('.box-fest-name').textContent : null, told: fest?.classList.contains('is-told') ?? false, word, button: on ? q('.box-fest button').textContent : null,
    year: q('.box-shelf')?.checkVisibility({ visibilityProperty: true }) ? q('.box-shelf h3').textContent : null, again: [...box.querySelectorAll('.box-again')].map((b) => b.getAttribute('aria-label')),
    prize: q('.box-prize')?.innerText.replace(/\\s+/g, ' ').trim(), said: q(':scope > [aria-live]').textContent, focus: document.activeElement.getAttribute('aria-label') ?? document.activeElement.textContent, open: box.open,
  };
}"""
NOTE = "document.querySelector('.box-scroll')?.textContent.replace('Roll it up', '') ?? ''"
SHOWS = "document.querySelector('.box-fest')?.checkVisibility()"


def month_of(m, *without):
    """Every day of month `m` (202702) solved, `without` some."""
    return solved_days(*(d for d in range(m * 100 + 1, m * 100 + 1 + monthrange(m // 100, m % 100)[1]) if d not in without))


def year_of(y, *without):
    return [row for m in range(1, 13) for row in month_of(y * 100 + m, *without)]


def fest(page):
    return page.evaluate(FEST)


def runs(page, seconds):
    """Let a page with a clock of its own live through `seconds`, frame by frame."""
    for _ in range(round(seconds * 4)):
        page.clock.run_for(250)


def reopen(page):
    page.evaluate("document.getElementById('box').close()")
    page.wait_for_timeout(100)
    page.locator(POOL).click()
    wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10)
    page.wait_for_timeout(300)


def calendar_finish(t):
    """A month that is full brims over once, whichever day came last; it can be skipped, shut in the middle, and seen again from the shelf (#1313)."""
    # The last day solved is one from the middle of the month.
    page = at_calendar(t, rows=month_of(202702, 20270212), at="2027-03-02T12:00:00")
    page.keyboard.press("PageUp")
    t.check(not fest(page)["on"] and days(page)["count"] == "27 of 28", "a month with a day to go has no finish", days(page)["count"])
    page.keyboard.press("PageDown")
    solve_day(page, play_day(page))
    t.check(page.evaluate("document.getElementById('box-line').textContent") == "", "a solve that fills no month says nothing of one")
    page.keyboard.press("Enter")
    wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 5)
    page.keyboard.press("PageUp")
    choose(page, 20270212)
    solve_day(page, play_day(page))
    line = "document.getElementById('box-line').textContent"
    t.check(not fest(page)["on"] and page.evaluate(line) == "February is full. See it brim over in the calendar.", "nor is there one over the board, which says where it is", page.evaluate(line))
    page.keyboard.press("Enter")
    t.check(wait_until(page, SHOWS, 5), "the last day, whichever it was: the month's finish begins with the calendar")
    t.check(page.evaluate("getComputedStyle(document.querySelector('.box-shelf')).visibility") == "hidden", "and the shelf does not show for a moment behind it")
    got = fest(page)
    t.check(got["name"] == "February 2027" and got["button"] == "Skip" and got["said"] == "February 2027 is full, all 28 days. The oinochoe brims over, and goes to its place on the shelf.", "it has the month's name, a way past it, and words for a screen reader", got)
    runs(page, 4)
    t.check(fest(page)["word"], "the month is named as the vessel brims over")
    runs(page, 3.5)
    t.check(fest(page)["word"], "and there is time to read it")
    runs(page, 4)
    got = fest(page)
    t.check(not got["on"] and got["year"] == "2027" and got["focus"].startswith("February") and got["again"] == ["See it brim again: February"], "it ends on the shelf, at the month's own vessel", got)
    t.check(page.evaluate(KEPT)["pour 202702"]["step"] >= 1 and len([k for k in page.evaluate(KEPT) if k.startswith("pour 202702") and k != "pour 202702"]) == 28, "it is written down beside the days, and no day is changed", page.evaluate(KEPT)["pour 202702"])
    reopen(page)
    t.check(not fest(page)["on"], "the next time the calendar opens, it does not play again")
    page.get_by_role("button", name="The year").click()
    page.clock.pause_at("2027-03-02T13:00:00")  # from here on no time passes but what is asked for, however busy the machine
    page.get_by_role("button", name="See it brim again: February").click()
    t.check(wait_until(page, SHOWS, 5), "from the shelf it is seen again")

    # Every way past it. The press that skips does nothing else.
    spot = page.locator("[data-month='202702']").bounding_box()
    page.clock.run_for(100)
    page.mouse.click(640, 500)
    t.check(fest(page)["on"], "a second press of an eager hand is not one to skip it")
    page.locator(".box-fest button").click()
    t.check(fest(page)["on"], "nor is one that lands on Skip")
    page.clock.run_for(600)
    page.mouse.click(spot["x"] + spot["width"] / 2, spot["y"] + spot["height"] / 2)
    got = fest(page)
    t.check(not got["on"] and got["year"] == "2027", "a press skips it, and does not also open what comes up under it", got)
    page.clock.run_for(100)
    for press in ("a", "Escape", "Enter", " "):
        page.get_by_role("button", name="See it brim again: February").click()
        wait_until(page, SHOWS, 5)
        page.clock.run_for(600)
        for other in ("Shift", "Tab"):
            page.keyboard.press(other)
        page.locator(".box-fest button").focus()
        t.check(fest(page)["on"], f"{press!r}: the keys that only go somewhere leave it alone")
        page.keyboard.press(press)
        got = fest(page)
        t.check(not got["on"] and got["open"] and got["year"] == "2027", f"{press!r} skips it, and the box stays at the shelf", got)
    for press in ("Enter", "Space"):
        page.get_by_role("button", name="See it brim again: February").click()
        wait_until(page, SHOWS, 5)
        page.clock.run_for(600)
        for _ in range(4):
            page.keyboard.down(press)
        page.keyboard.up(press)
        got = fest(page)
        t.check(not got["on"] and got["year"] == "2027", f"{press} held down skips it, and opens nothing after it", got)
    page.get_by_role("button", name="See it brim again: February").click()
    wait_until(page, SHOWS, 5)
    page.clock.run_for(600)
    page.get_by_role("button", name="Close").focus()
    page.keyboard.press("PageUp")
    got = fest(page)
    t.check(got["on"] and got["said"].startswith("February 2027 is full"), "a key on the bar turns nothing under it", got)
    t.done(page, "a month's finish")

    # By a finger, whose click comes after the show has gone: it opens nothing that lay under it.
    page = at_calendar(t, 390, 844, rows=month_of(202701), at="2027-02-10T12:00:00", has_touch=True, is_mobile=True)
    page.get_by_role("button", name="The year").click()
    page.clock.pause_at("2027-02-10T13:00:00")
    for under in ("[data-month='202701']", "[data-of='202701']"):
        spot = page.locator(under).bounding_box()
        page.locator("[data-of='202701']").tap()
        wait_until(page, SHOWS, 5)
        page.clock.run_for(600)
        page.touchscreen.tap(spot["x"] + spot["width"] / 2, spot["y"] + spot["height"] / 2)
        page.clock.run_for(100)
        got = fest(page)
        t.check(not got["on"] and got["year"] == "2027", f"a tap skips it, and does not also open {under} under it", got)
    t.done(page, "a month's finish, by touch")


def finish_cut(t):
    """What comes between a player and a month's finish: the box shut, a finish from before, someone who waits, motion switched off (#1313)."""
    # Shut before much of it was seen, it is owed once more, and not a third time. Past its heart it has been seen.
    for late in (False, True):
        page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00")
        solve_day(page, play_day(page))
        page.keyboard.press("Enter")
        wait_until(page, SHOWS, 5)
        runs(page, 4 if late else 1)
        page.get_by_role("button", name="Close").click()
        t.check(not fest(page)["open"], "Close shuts the box over a finish at once")
        page.locator(POOL).click()
        again = wait_until(page, SHOWS, 2)
        t.check(again == (not late), "shut once it was named, it has been seen" if late else "shut before, it begins anew the next time", fest(page))
        if not late:
            runs(page, 1)
            reopen(page)
            page.wait_for_timeout(500)
            t.check(not fest(page)["on"] and days(page)["count"] == "28 of 28", "and not a third time", fest(page))
            page.get_by_role("button", name="The year").click()
            t.check(fest(page)["again"] == ["See it brim again: February"], "it waits on the shelf", fest(page)["again"])
        t.done(page, f"shut {'late' if late else 'early'}")

    # Under a list that lies over the box nothing begins; it does when that is closed.
    page = at_calendar(t, rows=month_of(202702), at="2027-02-28T12:00:00")
    page.evaluate("() => { const d = document.body.appendChild(document.createElement('dialog')); d.id = 'over'; d.showModal(); }")
    page.evaluate(STEP, [[202702, 0]])
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(800)
    t.check(not fest(page)["on"] and page.evaluate(KEPT)["pour 202702"]["step"] == 0, "a finish does not begin under what lies over the box", fest(page))
    page.evaluate("document.getElementById('over').close()")
    t.check(wait_until(page, SHOWS, 3), "and does when that is gone", fest(page))
    t.done(page, "under a list")

    # A swipe as it begins turns no page under it.
    page = at_calendar(t, 390, 844, rows=month_of(202701), at="2027-02-10T12:00:00", has_touch=True)
    page.get_by_role("button", name="The year").click()
    page.evaluate("""() => {
      document.querySelector('.box-again').click();
      const fire = (kind, x) => document.querySelector('.box-fest').dispatchEvent(new PointerEvent(kind, { bubbles: true, isPrimary: true, pointerType: 'touch', pointerId: 7, clientX: x, clientY: 400 }));
      fire('pointerdown', 100);
      fire('pointerup', 300);
    }""")
    page.wait_for_timeout(200)
    t.check(fest(page)["on"] and page.evaluate("document.querySelector('.box-shelf h3').textContent") == "2027" and "January 2027 is full" in fest(page)["said"], "a swipe as a finish begins turns nothing under it", fest(page))
    t.done(page, "a swipe as it begins")

    # Full before there was a finish: nothing is thrown at the player, and the shelf has it.
    page = at_calendar(t, rows=month_of(202701), at="2027-02-10T12:00:00")
    page.wait_for_timeout(300)
    page.keyboard.press("PageUp")
    page.wait_for_timeout(300)
    t.check(not fest(page)["on"] and days(page)["count"] == "31 of 31", "a month that was full already does not play by itself", fest(page))
    page.get_by_role("button", name="The year").click()
    page.get_by_role("button", name="See it brim: January").click()
    t.check(wait_until(page, SHOWS, 5) and fest(page)["name"] == "January 2027", "it is offered on the shelf", fest(page))
    runs(page, 11)
    t.check(fest(page)["again"] == ["See it brim again: January"], "and seen, it says so", fest(page)["again"])
    t.done(page, "full before")

    # Someone waits on the person in the middle of it.
    t.calm()
    page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00")
    solve_day(page, play_day(page))
    page.keyboard.press("Enter")
    wait_until(page, SHOWS, 5)
    page.clock.run_for(500)
    t.fleet(1)
    page.clock.run_for(4000)
    asked = wait_until(page, "document.querySelector('.box-pause').checkVisibility()", 15)
    t.check(asked and not fest(page)["on"], "an agent that asks takes the finish away", fest(page))
    page.get_by_text("Keep playing").click()
    t.check(wait_until(page, SHOWS, 5), "and after it, the finish begins anew")
    t.calm()
    t.done(page, "asked in the middle")

    # Motion is switched off in the middle of it.
    page = at_calendar(t, rows=month_of(202701), at="2027-02-10T12:00:00")
    page.get_by_role("button", name="The year").click()
    page.get_by_role("button", name="See it brim: January").click()
    wait_until(page, SHOWS, 5)
    runs(page, 1)
    page.emulate_media(reduced_motion="reduce")
    runs(page, 1)
    was = page.evaluate("document.querySelector('.box-fest canvas').toDataURL()")
    runs(page, 12)
    got = fest(page)
    t.check(got["on"] and got["word"] and got["button"] == "To the shelf" and page.evaluate("document.querySelector('.box-fest canvas').toDataURL()") == was, "motion switched off in the middle: it stands still, with its name", got)
    page.keyboard.press("Enter")
    t.check(fest(page)["again"] == ["See it brim again: January"], "and is put away like any other", fest(page)["again"])
    t.done(page, "motion off in the middle")

    # No motion: one picture, until it is put away.
    for how, box, more in (("reduced motion", DAILY, {"reduced_motion": "reduce"}), ("Motion off", {**DAILY, "motion": False}, {})):
        page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00", box=box, **more)
        solve_day(page, play_day(page))
        page.keyboard.press("Enter")
        wait_until(page, SHOWS, 5)
        moving = page.evaluate("document.querySelector('.box-fest').getAnimations({ subtree: true }).length")  # asked at once: an animation that has ended is not among them
        look = "document.querySelector('.box-fest canvas').toDataURL()"
        was = page.evaluate(look)
        runs(page, 12)
        got = fest(page)
        t.check(got["on"] and got["word"] and got["button"] == "To the shelf" and page.evaluate(look) == was and len(was) > 20000, f"{how}: one still picture with all of it, for as long as the player looks", [got, len(was)])
        t.check(page.evaluate("[...document.querySelectorAll('.box-fest .box-guest')].every((e) => Number(getComputedStyle(e).opacity) === 1)") and not moving, f"{how}: the guests are there, and do not move", moving)
        page.keyboard.press("Enter")
        t.check(not fest(page)["on"] and fest(page)["year"] == "2027", f"{how}: a key puts it away", fest(page))
        t.done(page, f"the finish, {how}")


def lends(page, span):
    """Another window, which has the finish of `span`."""
    other = page.context.new_page()
    other.goto(page.url)
    other.evaluate("(span) => new Promise((ok) => void navigator.locks.request(`klepsydra.finish.pour.${span}`, () => (ok(), new Promise(() => {}))))", span)
    return other


# Whether there is gold in the amphora on the shelf.
GOLD = "() => { const c = document.querySelector('.box-prize canvas'), [r, g, b] = c.getContext('2d').getImageData(c.width / 2, c.height * 0.85, 1, 1).data; return r + g > 2 * b + 120; }"
# The days' store is another window's, until `__free`.
HOLD = """() => new Promise((ok) => { const ask = indexedDB.open('klepsydra.box'); ask.onsuccess = () => { const db = ask.result, work = db.transaction('days', 'readwrite'), all = work.objectStore('days');
      window.__free = false; work.oncomplete = () => db.close(); const go = () => window.__free || (all.get(['pour', 1]).onsuccess = go); go(); ok(); }; })"""


def finish_lent(t):
    """A month's finish is lent to one window until its name is there: reloaded, left, killed, hidden or held up, it is not lost, and no two windows have it (#1313)."""
    # Reloaded, or hidden and then killed, before its name was there: nobody told the box, and nothing is lost.
    page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00")
    solve_day(page, play_day(page))
    page.keyboard.press("Enter")
    wait_until(page, SHOWS, 5)
    runs(page, 1)
    for again in (True, False):
        page.reload()
        wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        page.locator(POOL).click()
        t.check(wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10) and wait_until(page, SHOWS, 3) == again, "the page reloaded in the middle: it begins anew the next time" if again else "and not a third time", fest(page))
    t.done(page, "reloaded in the middle")
    page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00")
    solve_day(page, play_day(page))
    page.keyboard.press("Enter")
    wait_until(page, SHOWS, 5)
    runs(page, 1)
    hide = "(no) => { Object.defineProperty(document, 'hidden', { value: no, configurable: true }); document.dispatchEvent(new Event('visibilitychange')); }"
    page.evaluate(hide, True)
    page.wait_for_timeout(200)
    t.check(not fest(page)["on"] and page.evaluate(KEPT)["pour 202702"]["step"] == 1, "a window that is left before its name was there gives it back", page.evaluate(KEPT)["pour 202702"])
    page.evaluate(hide, False)
    t.check(wait_until(page, SHOWS, 3), "and has it when the player is back", fest(page))
    t.done(page, "left in the middle")

    # An eager hand: the second press is over before the show is there.
    page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00")
    solve_day(page, play_day(page))
    page.evaluate("() => { document.querySelector('.box-foot .box-go').click(); document.querySelector('.box-pick .box-go').click(); }")
    t.check(wait_until(page, SHOWS, 3), "a second press on the way to the calendar does not go past the finish", fest(page))
    t.done(page, "an eager hand")
    page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00")
    solve_day(page, play_day(page))
    page.evaluate("() => { const b = [...document.querySelectorAll('.box-tab')].at(-1); b.click(); b.click(); }")
    t.check(wait_until(page, SHOWS, 3), "nor does one on the tab that leads there", fest(page))
    page.evaluate("[...document.querySelectorAll('.box-tab')].at(-1).click()")
    t.check(fest(page)["on"], "nor one that comes as the finish begins", fest(page))
    t.done(page, "an eager hand on the tab")

    # A database that another window holds for a while, and a player who goes on meanwhile.
    page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00")
    solve_day(page, play_day(page))
    page.evaluate(HOLD)
    page.keyboard.press("Enter")
    wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 5)
    page.keyboard.press("ArrowLeft")
    page.wait_for_timeout(300)
    was = fest(page)["on"]
    page.evaluate("window.__free = true")
    t.check(not was and wait_until(page, SHOWS, 5), "a finish waits for the database, and begins whatever the player picked meanwhile", was)
    t.done(page, "a slow database")
    page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00")
    solve_day(page, play_day(page))
    page.evaluate(HOLD)
    page.keyboard.press("Enter")
    wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 5)
    page.wait_for_timeout(300)
    page.evaluate(hide, True)
    page.evaluate("window.__free = true")
    page.wait_for_timeout(600)
    kept = page.evaluate(KEPT)["pour 202702"]
    t.check(not fest(page)["on"] and kept["step"] == 0, "left before the finish came to the screen: it is as if it had not begun", kept)
    page.evaluate(hide, False)
    t.check(wait_until(page, SHOWS, 3) and page.evaluate(KEPT)["pour 202702"]["step"] == 1, "and begins as soon as the player is back, for the first time", [page.evaluate(KEPT)["pour 202702"], fest(page)])
    t.done(page, "left on the way")

    # Another window has it on, and ends without a word: closed, reloaded or crashed, its lock goes with it.
    page = at_calendar(t, rows=month_of(202702), at="2027-02-28T12:00:00")
    page.evaluate(STEP, [[202702, 1]])
    other = lends(page, 202702)
    reopen(page)
    page.wait_for_timeout(800)
    t.check(not fest(page)["on"], "a finish that is on in another window is left to it", fest(page))
    other.close()
    t.check(wait_until(page, SHOWS, 3) and page.evaluate(KEPT)["pour 202702"]["step"] == 2, "and when that window is gone it begins by itself, for the last time", [fest(page), page.evaluate(KEPT)["pour 202702"]])
    t.done(page, "gone in the middle")
    page = at_calendar(t, rows=month_of(202702), at="2027-02-28T12:00:00")
    page.evaluate(STEP, [[202702, 1]])
    other = lends(page, 202702)
    reopen(page)
    page.evaluate(hide, True)
    other.close()
    page.wait_for_timeout(800)
    t.check(not fest(page)["on"] and page.evaluate(KEPT)["pour 202702"]["step"] == 1, "a hidden window begins nothing", page.evaluate(KEPT)["pour 202702"])
    page.evaluate(hide, False)
    t.check(wait_until(page, SHOWS, 3), "and what is owed comes when it is looked at", fest(page))
    runs(page, 4)
    page.evaluate(hide, True)
    t.check(fest(page)["on"], "once its name was there, a finish stays for when the player is back", fest(page))
    t.done(page, "hidden")


def beside(page):
    """Another window on the same store, with its calendar open."""
    other = page.context.new_page()
    other.clock.install(time=page.evaluate("Date.now()") / 1000)
    other.goto(page.url)
    wait_until(other, "document.querySelectorAll('.card').length > 0", 15)
    other.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    other.locator(POOL).click()
    wait_until(other, "document.querySelector('.box-days')?.checkVisibility()", 10)
    other.wait_for_timeout(300)
    return other


def finish_two(t):
    """Two windows never play one finish, and none of them misses what comes after it or what it changed; one that never had a picture costs nothing (#1313)."""
    # Two windows: whichever is there first has it.
    page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00")
    solve_day(page, play_day(page))
    other = page.context.new_page()
    other.clock.install(time="2027-02-28T12:00:00")
    other.goto(f"http://{t.addr}/")
    wait_until(other, "document.querySelectorAll('.card').length > 0", 15)
    other.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    page.evaluate("window.__seen = 0; setInterval(() => { window.__seen ||= Number(Boolean(document.querySelector('.box-fest')?.checkVisibility())); }, 20)")
    other.locator(POOL).click()
    t.check(wait_until(other, SHOWS, 10), "two windows: the one that looks first has the finish", fest(other))
    page.keyboard.press("Enter")
    calm = wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10)
    page.wait_for_timeout(1500)
    page.clock.run_for(100)
    t.check(calm and not page.evaluate("window.__seen") and days(page)["count"] == "28 of 28", "and the other, where it was solved, does not play it too", fest(page))
    t.done(page, "two windows, one finish")

    # A month and its year: the window that waited for the month has the year, if the one that showed the month is gone.
    page = at_calendar(t, rows=[*year_of(2026)], at="2027-01-02T12:00:00")
    other = beside(page)
    page.evaluate(STEP, [[202612, 0], [2026, 0]])
    for q in (page, other):
        q.evaluate("window.dispatchEvent(new Event('focus'))")
        wait_until(page, SHOWS, 5)
    other.wait_for_timeout(500)
    t.check(fest(page)["name"] == "December 2026" and not fest(other)["on"], "a month is on in one window, and the other waits", [fest(page), fest(other)])
    runs(page, 4)
    page.keyboard.press("Enter")
    t.check(wait_until(page, SHOWS.replace("?.checkVisibility()", "?.checkVisibility() === false"), 3) and wait_until(page, SHOWS, 3) and fest(page)["name"] == "2026", "who showed the month goes on to its year", fest(page))
    other.wait_for_timeout(1200)
    t.check(not fest(other)["on"], "which the other leaves to it", fest(other))
    page.close()
    t.check(wait_until(other, SHOWS, 5) and fest(other)["name"] == "2026", "and has when that window is gone in the middle", fest(other))
    other.context.close()

    page = at_calendar(t, rows=[*year_of(2026)], at="2027-01-02T12:00:00")
    other = beside(page)
    other.get_by_role("button", name="The year").click()
    other.keyboard.press("PageUp")
    page.evaluate(STEP, [[2026, 0]])
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    wait_until(page, SHOWS, 5)
    other.evaluate("window.dispatchEvent(new Event('focus'))")
    other.wait_for_timeout(500)
    was = [other.evaluate(GOLD), fest(other)["on"]]
    runs(page, 2)
    page.keyboard.press("Enter")
    t.check(was == [False, False] and wait_until(other, f"({GOLD})()", 4) and not fest(other)["on"], "the amphora fills on the shelf of a window that only waited, too", [was, fest(other)])
    t.done(page, "the shelf of who waited")

    # No picture, no chance used: shut before the first one is drawn.
    page = at_calendar(t, rows=month_of(202702, 20270228), at="2027-02-28T12:00:00")
    solve_day(page, play_day(page))
    for first in (True, False):
        page.evaluate("() => { window.__raf ??= window.requestAnimationFrame; window.requestAnimationFrame = () => 0; }")
        page.keyboard.press("Enter") if first else page.locator(POOL).click()
        wait_until(page, SHOWS, 5)
        page.evaluate("() => { document.getElementById('box').close(); window.requestAnimationFrame = window.__raf; }")
        page.wait_for_timeout(200)
        t.check(page.evaluate(KEPT)["pour 202702"]["step"] == 0, "shut before its first picture, a finish has not been shown", page.evaluate(KEPT)["pour 202702"])
    page.locator(POOL).click()
    t.check(wait_until(page, SHOWS, 5), "and begins the next time", fest(page))
    t.done(page, "no picture yet")


def calendar_year(t):
    """A full year: after its last month's finish the twelve pour together into the prize amphora; and what is in that one, for who opens it (#1313)."""
    page = at_calendar(t, rows=[*year_of(2026, 20260712), *month_of(202701)], at="2027-02-02T12:00:00")
    page.evaluate(STEP, [[202601, 2]])
    for _ in range(7):
        page.keyboard.press("PageUp")
    choose(page, 20260712)
    page.get_by_role("button", name="The year").click()
    got = fest(page)
    t.check(got["prize"] == "Prize amphora For all twelve" and page.locator(".box-prize button").count() == 0 and "scroll" not in page.locator(".box-shelf").inner_text().lower(), "before, the prize is an empty vessel, and no button", got["prize"])
    page.locator("[data-month='202607']").click()
    solve_day(page, play_day(page))
    page.keyboard.press("Enter")
    wait_until(page, SHOWS, 5)
    t.check(fest(page)["name"] == "July 2026", "the last day of a year: its month comes first", fest(page)["name"])
    page.clock.pause_at("2027-02-02T13:00:00")
    for _ in range(60):
        if not fest(page)["on"]:
            break
        page.clock.run_for(200)
    t.check(fest(page)["year"] == "2026" and not page.evaluate(GOLD), "on the shelf between the two, nothing is in the amphora yet", fest(page))
    page.clock.run_for(600)
    t.check(wait_until(page, f"{SHOWS} && document.querySelector('.box-fest-name').textContent === '2026'", 5), "and then the year", fest(page))
    got = fest(page)
    t.check(got["said"].startswith("All twelve vessels of 2026 are full."), "which a screen reader is told, too", got["said"])
    runs(page, 11)
    t.check(fest(page)["word"], "the year is named as the gold runs over")
    runs(page, 8)
    got = fest(page)
    t.check(not got["on"] and got["year"] == "2026" and got["focus"] == "Prize amphora of 2026" and "See them pour again: 2026" in got["again"] and "See it brim: March" in got["again"], "it ends on the shelf, at the prize", got)
    t.check(page.evaluate(GOLD), "which is full of gold now")
    t.check(page.evaluate("async () => (await navigator.locks.query()).held.length") == 0, "and no finish is kept from another window any more")
    reopen(page)
    page.wait_for_timeout(300)
    t.check(not fest(page)["on"], "and plays once")
    page.get_by_role("button", name="The year").click()
    page.keyboard.press("PageUp")
    page.get_by_role("button", name="See them pour again: 2026").click()
    t.check(wait_until(page, SHOWS, 5), "from the shelf it is seen again")
    page.clock.run_for(600)
    page.keyboard.press("Escape")

    # What is in the amphora.
    whole = page.evaluate("document.getElementById('box').outerHTML.toLowerCase()")
    t.check(page.evaluate(NOTE) == "" and "agents" not in whole and "scroll" not in whole and page.locator(".box-prize").inner_text().split("\n")[0] == "Prize amphora", "nothing on the page tells that there is something in the amphora")
    for way_in in ("key", "press"):
        prize = page.get_by_role("button", name="Prize amphora of 2026")
        prize.focus()
        page.keyboard.press("Enter") if way_in == "key" else prize.click()
        page.clock.run_for(1600)
        scroll = page.get_by_role("dialog", name="A scroll")
        t.check(scroll.is_visible() and len(page.evaluate(NOTE)) > 200 and fest(page)["focus"] == "Roll it up", f"{way_in}: a scroll comes out, and the keys are with it", fest(page)["focus"])
        read = page.evaluate("document.getElementById(document.querySelector('.box-scroll').getAttribute('aria-describedby')).textContent")
        t.check(len(read) > 200 and page.evaluate("document.querySelector('.box-shelf').inert"), f"{way_in}: a screen reader reads all of it, and nothing of the shelf behind it", len(read))
        page.keyboard.press("PageDown")
        page.keyboard.press("Tab")
        t.check(fest(page)["focus"] == "Roll it up" and fest(page)["year"] == "2026", f"{way_in}: no key goes past it", fest(page))
        page.keyboard.press("Escape") if way_in == "key" else page.mouse.click(8, 500)
        got = fest(page)
        t.check(not scroll.is_visible() and got["open"] and got["year"] == "2026" and got["focus"] == "Prize amphora of 2026" and page.evaluate(NOTE) == "", f"{way_in}: put away, the amphora has the keys again", got)
    t.done(page, "a year's finish")

    # What comes between a month's finish and its year's: a scroll that a second press has opened, and someone who waits on the person.
    t.calm()
    for between in ("scroll", "tab", "ask"):
        page = at_calendar(t, rows=year_of(2026, 20261231), at="2027-02-02T12:00:00")
        for _ in range(2):
            page.keyboard.press("PageUp")
        choose(page, 20261231)
        solve_day(page, play_day(page))
        page.keyboard.press("Enter")
        wait_until(page, SHOWS, 5)
        page.clock.pause_at("2027-02-02T13:00:00")
        page.clock.run_for(600)
        page.keyboard.press("Escape")
        page.get_by_role("button", name="Prize amphora of 2026").click()
        if between == "ask":
            t.fleet(1)
            for _ in range(60):  # the page asks for the fleet now and then, by a clock that stands still
                page.clock.run_for(500)
                if wait_until(page, "document.querySelector('.box-pause').checkVisibility()", 0.2):
                    break
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # the player comes back to the window while the card is there
        runs(page, 2)
        t.check(not fest(page)["on"] and page.evaluate(KEPT)["pour 2026"]["step"] == 0, f"{between}: the year does not begin behind it, and is owed as before", [fest(page), page.evaluate(KEPT)["pour 2026"]])
        if between == "scroll":
            page.keyboard.press("Escape")
        elif between == "tab":
            page.locator(".box-tab").last.click()
        else:
            page.get_by_text("Keep playing").click()
            t.calm()
        t.check(wait_until(page, SHOWS, 5) and fest(page)["name"] == "2026", f"{between}: and begins after it", fest(page))
        t.done(page, f"between a month and its year, {between}")

    # A year that was full before, and what is shut on it.
    page = at_calendar(t, rows=year_of(2026), at="2027-02-02T12:00:00", reduced_motion="reduce")
    page.get_by_role("button", name="The year").click()
    page.keyboard.press("PageUp")
    got = fest(page)
    t.check(not got["on"] and "See them pour: 2026" in got["again"], "a year that was full already is offered on the shelf", got["again"])
    page.get_by_role("button", name="Prize amphora of 2026").click()
    t.check(page.get_by_role("dialog", name="A scroll").is_visible() and not page.evaluate("document.querySelector('.box-scroll').getAnimations({ subtree: true }).length"), "no motion: the scroll is simply there")
    page.evaluate("document.getElementById('box').close()")
    page.locator(POOL).click()
    page.wait_for_timeout(300)
    t.check(days(page) is not None and page.evaluate(NOTE) == "" and not page.evaluate("document.querySelector('.box-shelf').inert"), "the box shut on it opens as ever")
    t.done(page, "a full year")


# In the still picture of month `m`'s finish: the part of the middle that has the color of its pattern over its liquid.
PAINTED = """async (m) => {
  const [{ VESSELS }, { LIQUIDS }] = await Promise.all([import('/fleet/games/vessels.js'), import('/fleet/games/liquids.js')]);
  const c = document.querySelector('.box-fest canvas'), L = LIQUIDS[VESSELS[m].liquid], rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const [ink, wet] = [rgb(L.ink), rgb(L.color)], want = ink.map((v, i) => v * 0.9 + wet[i] * 0.1), w = Math.round(c.width * 0.4), h = Math.round(c.height * 0.5);
  const d = c.getContext('2d').getImageData(Math.round((c.width - w) / 2), Math.round(c.height * 0.3), w, h).data;
  let n = 0;
  for (let i = 0; i < d.length; i += 4) n += Math.hypot(d[i] - want[0], d[i + 1] - want[1], d[i + 2] - want[2]) < 24;
  return n / (w * h);
}"""


def finish_sizes(t):
    """The shelf with its prize, both finishes and the scroll at every size (#1313)."""
    clear = {"out": [], "meet": [], "page": False, "marks": [], "small": []}
    place = """() => { const r = (s) => document.querySelector(s).getBoundingClientRect(), word = r('.box-fest-word'), skip = r('.box-fest button'), q = document.querySelector('.box-fest-name'), all = [...document.querySelectorAll('.box-fest .box-guest')].map((e) => e.getBoundingClientRect()).filter((b, _, [a]) => b.top === a.top);
      const inside = (b) => b.left >= 0 && b.right <= innerWidth + 0.5 && b.top >= 0 && b.bottom <= innerHeight + 0.5;
      return { word: inside(word) && word.top >= r('.box-head').bottom - 1 || [word.top, r('.box-head').bottom], skip: inside(skip) && skip.height >= 24, guests: all.length >= 3 && all.every(inside), room: all[0].top - word.bottom, beside: all[0].left - word.right, tight: q.scrollWidth > q.clientWidth }; }"""
    for touch, sizes in ((False, ((1920, 1080), (1280, 720), (1021, 700), (960, 1000), (960, 600), (701, 900), (701, 481))), (True, ((430, 932), (390, 844), (360, 640), (320, 568), (844, 390), (667, 375), (568, 320)))):
        page = at_calendar(t, *sizes[0], rows=year_of(2026), at="2027-01-15T12:00:00", has_touch=touch, reduced_motion="reduce")
        page.get_by_role("button", name="The year").click()
        for year in (2027, 2026):
            for w, h in sizes:
                page.set_viewport_size({"width": w, "height": h})
                page.wait_for_timeout(60)
                got = page.evaluate(SPILLS)
                t.check(got == clear, f"the shelf of {year} at {w}x{h}: all of it is in its place", got)
                low = page.evaluate("Math.min(...[...document.querySelectorAll('.box-twelve canvas')].map((c) => c.getBoundingClientRect().height))")
                t.check(low >= 30, f"the shelf of {year} at {w}x{h}: every vessel can be seen", low)
            page.keyboard.press("PageUp")
        for name in ("See it brim: September", "See them pour: 2026"):
            page.get_by_role("button", name=name).click()
            for w, h in sizes:
                page.set_viewport_size({"width": w, "height": h})
                page.wait_for_timeout(60)
                got = page.evaluate(place)
                t.check(got["word"] is True and got["skip"] and got["guests"] and not got["tight"] and (got["room"] > h * 0.28 if h > 480 else got["beside"] > w * 0.45), f"{name} at {w}x{h}: the word, the guests and the way on are all there, with room for the picture", got)
            page.keyboard.press("Enter")
        page.get_by_role("button", name="Prize amphora of 2026").click()
        for w, h in sizes:
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(60)
            got = page.evaluate("() => { const s = document.querySelector('.box-sheets'), b = document.querySelector('.box-paper').getBoundingClientRect(), k = document.querySelector('.box-scroll button').getBoundingClientRect(); return [s.scrollHeight - s.clientHeight, b.left >= 0 && b.right <= innerWidth && b.top >= 0, k.bottom <= innerHeight && k.top >= b.bottom]; }")
            t.check(got[0] <= 1 and got[1] and got[2], f"the scroll at {w}x{h}: all of it can be read at once", got)
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": sizes[0][0], "height": sizes[0][1]})
        page.wait_for_timeout(100)
        plain = []
        for m in range(12):  # each month is known by its own vessel, and by what is painted on it
            page.locator(f"[data-of='{202601 + m}']").click()
            page.wait_for_timeout(400)  # the first moments of it take no press
            plain.append(round(page.evaluate(PAINTED, m), 4))
            page.keyboard.press("Enter")
        t.check(min(plain) > 0.007, f"every month's finish shows what is painted on its vessel, over all that runs down it, at {sizes[0]}", plain)
        t.done(page, f"the finishes' sizes, {'touch' if touch else 'mouse'}")


# The picture of a show at 1280 by 800, small: the mean relative luminance of each of 32 by 18 fields of about 40 by 47 px.
LIGHT = """() => {
  const c = document.querySelector('.box-fest canvas'), eye = (window.__eye ??= Object.assign(document.createElement('canvas'), { width: 320, height: 180 }).getContext('2d', { willReadFrequently: true }));
  eye.fillStyle = getComputedStyle(document.getElementById('box')).backgroundColor;
  eye.fillRect(0, 0, 320, 180);
  if (c.width) eye.drawImage(c, 0, 0, 320, 180);
  const d = eye.getImageData(0, 0, 320, 180).data, lin = (window.__lin ??= Array.from({ length: 256 }, (_, v) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)));
  const mean = new Array(576).fill(0);
  for (let i = 0; i < 57600; i += 1) mean[Math.floor(i / 3200) * 32 + Math.floor((i % 320) / 10)] += (0.2126 * lin[d[i * 4]] + 0.7152 * lin[d[i * 4 + 1]] + 0.0722 * lin[d[i * 4 + 2]]) / 100;
  return mean;
}"""


def flashes(seen, per_second=20):
    """The most flashes in any second of each field of `seen` (a row of luminances for each look): pairs of opposing changes of 0.1 or more where the darker is under 0.8 (WCAG 2.3.1)."""
    most = []
    for field in zip(*seen):
        worst = 0
        low = high = field[0]
        way, turns = 0, []
        for n, v in enumerate(field):
            low, high = min(low, v), max(high, v)
            if way <= 0 and v - low >= 0.1 and low < 0.8:
                way, high = 1, v
                turns.append(n)
            elif way >= 0 and high - v >= 0.1 and v < 0.8:
                way, low = -1, v
                turns.append(n)
            if way > 0:
                low = v if v > high else low
            if way < 0:
                high = v if v < low else high
        for i, first in enumerate(turns):
            worst = max(worst, len([x for x in turns[i:] if x - first < per_second]) / 2)
        most.append(worst)
    return most


def flashing(seen):
    """How much of any 341 by 256 px of a show flashes more than three times in a second, of 1: a quarter is what WCAG 2.3.1 lets pass. Whether all of it does so at once is not asked, so the real share is smaller."""
    most = flashes(seen)
    return max(sum(most[(y + j) * 32 + x + i] > 3 for j in range(6) for i in range(9)) / 54 for y in range(13) for x in range(24))


def finish_light(t):
    """No finish flashes more than three times in any second, in either scheme, and each asks for the sounds of its show, which are heard no longer than it is seen (#1313)."""
    blink = [[(n // 2) % 2 * 0.5] for n in range(40)]
    t.check(flashes(blink)[0] >= 4.5 and flashes([[0.1 + 0.004 * n] for n in range(40)])[0] <= 0.5 and flashes([[(n // 10) % 2 * 0.5] for n in range(40)])[0] <= 1.5 and flashing([row * 576 for row in blink]) == 1, "the count itself: five flashes a second are found, and a slow rise is none", flashes(blink))
    for scheme in ("dark", "light"):
        page = t.page(1280, 800, box=DAILY, service_workers="block")
        page.route("**/fleet/games/sound.js", lambda r: r.fulfill(body=DEAF, content_type="text/javascript"))
        page.reload()
        wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        page.clock.install(time="2027-01-15T12:00:00")
        page.evaluate(PUT, year_of(2026))
        page.evaluate("(s) => { document.documentElement.dataset.scheme = s; }", scheme)
        page.locator(POOL).click()
        wait_until(page, "document.querySelector('.box-days')?.checkVisibility()", 10)
        page.get_by_role("button", name="The year").click()
        page.keyboard.press("PageUp")
        for name, secs, song, beats in (("See it brim: December", 10, "line", ["krotala", "drum", "line", "drum", "drum", "drum", "organ"]), ("See them pour: 2026", 17.8, "song", ["song", *["drum"] * 4, "krotala", *["drum"] * 4])):
            page.evaluate("window.__heard.length = 0")
            page.clock.pause_at(f"2027-01-15T{'13' if song == 'line' else '14'}:00:00")  # a busy machine would else see it faster than it is
            page.get_by_role("button", name=name).click()
            seen = []
            for _ in range(round(secs * 20) - 1):
                page.clock.run_for(50)
                seen.append(page.evaluate(LIGHT))
            share, change = flashing(seen), max(max(f) - min(f) for f in zip(*seen))
            t.check(share < 0.1 and change > 0.1, f"{scheme}, {name}: nothing large flashes more than three times in a second", [share, max(flashes(seen)), round(change, 2)])
            runs(page, 1)
            heard = page.evaluate("window.__heard")
            t.check([h[1] for h in heard if h[0] == "beat"] == beats and [h for h in heard if h[0] == "ready"] == [["ready", song]], f"{name}: its song, made ready before, and its beats", heard)
            t.check(not any(h[0] == "hush" for h in heard) and not fest(page)["on"], f"{name}: seen to its end, the song is not cut", heard[-2:])
            page.get_by_role("button", name=name.replace(":", " again:")).click()
            page.clock.run_for(3000)
            page.keyboard.press("Escape")
            t.check(page.evaluate("window.__heard.at(-1)") == ["hush"], f"{name}: skipped, its song goes with it", page.evaluate("window.__heard.slice(-3)"))
        t.done(page, f"the light of the finishes, {scheme}")


# Escape as a person has it: each stream by its place in the page, what is said of it, and where its squares are.
STREAMS = """() => {
  const box = document.getElementById('box'), heads = [...box.querySelectorAll('.box-head-of')], c = heads[0]?.offsetWidth;
  return {
    heads: heads.map((b) => { const r = b.getBoundingClientRect(); return { name: b.getAttribute('aria-label'), gone: b.hidden, x: r.x + r.width / 2, y: r.y + r.height / 2 }; }),
    free: heads.findIndex((b) => !b.hidden && b.getAttribute('aria-label').endsWith('Nothing in its way')),
    marked: heads.findIndex((b) => b.getAttribute('aria-label').startsWith('Arethusa')),
    left: heads.filter((b) => !b.hidden).length, side: c,
    kept: JSON.parse(localStorage.getItem('klepsydra.box') ?? 'null')?.escape,
  };
}"""


# Where the buttons under the board are: a finger on its way to one finds it.
PLACES = """() => [...document.querySelectorAll('.box-foot button')].map((b) => { const r = b.getBoundingClientRect(); return [b.textContent, Math.round(r.x), Math.round(r.y)]; })"""


# How far the middle of the row at the end of a board is from the middle of the board, in px: each line of it, where it takes two.
CENTERED = """() => {
  const r = (e) => e.getBoundingClientRect(), mid = (...all) => (Math.min(...all.map((x) => x.left)) + Math.max(...all.map((x) => x.right))) / 2;
  const board = document.querySelector('.box-bed') ? r(document.querySelector('.box-bed')) : r(document.querySelector('.box-stage'));
  const lead = [r(document.querySelector('.box-lead'))]; // not the medal's own box: that one may still be on its way down
  const row = [...document.querySelectorAll('.box-foot button')].filter((b) => b.checkVisibility()).map(r), lines = Math.max(...lead.map((x) => x.bottom)) <= Math.min(...row.map((x) => x.top)) + 1 ? [lead, row] : [[...lead, ...row]];
  return Math.max(...lines.map((l) => Math.abs(mid(...l) - mid(board))));
}"""


def streams(page):
    return page.evaluate(STREAMS)


def order(page, size, number):
    """The streams that have to go before the marked one, and that one, in an order that works: from the board alone, by plain walking."""
    b = page.evaluate("([z, n]) => fetch(`/escape/${z}/${n}`).then((r) => r.json())", [size, number])
    side, all_ = b["side"], b["streams"]

    def blocks(i):
        (hx, hy), (nx, ny) = ((at % side, at // side) for at in all_[i][:2])
        x, y, found = hx, hy, []
        while True:
            x, y = x + hx - nx, y + hy - ny
            if not (0 <= x < side and 0 <= y < side):
                return found
            found += [j for j, s in enumerate(all_) if y * side + x in s and j not in found]

    done = []

    def go(i):
        for j in blocks(i):
            if j not in done:
                go(j)
        if i not in done:
            done.append(i)

    go(b["marked"])
    return b, done


def spot(page, b, i, k):
    """Where square `k` of stream `i` of board `b` is on the screen: a stream is one target from end to end."""
    s = streams(page)
    heads = sorted(range(len(b["streams"])), key=lambda j: b["streams"][j][0])
    at, c = s["heads"][heads.index(i)], s["side"]
    head, sq, side = b["streams"][i][0], b["streams"][i][k], b["side"]
    return at["x"] + (sq % side - head % side) * c, at["y"] + (sq // side - head // side) * c


def escape_board(t):
    """Escape by the pointer: any part of a stream sends it, a blocked one stays, the fewest are gold, and all that are left go at one press."""
    page = t.play(1920, 1080, box={"game": "escape", "escape": {"lessons": 3, "tab": "large", "boards": {"large": {"number": 7}}}})
    b, way = order(page, "large", 7)
    t.check(len(way) == b["first"] + 1, "the engine's count of what must go first is that of a plain walk", [len(way), b["first"]])
    # The buttons lie over the picture but take no pointer: with the marked one gone nowhere, a tap on its tail only bumps.
    before = streams(page)
    page.mouse.click(*spot(page, b, b["marked"], len(b["streams"][b["marked"]]) - 1))
    s = streams(page)
    t.check(s["left"] == before["left"] and told(page, "is in its way."), "a blocked one stays, and says what is in its way", state(page)["said"])
    page.wait_for_timeout(500)
    page.evaluate("window.__waits.length = 0")
    for i in way[:-1]:
        page.mouse.click(*spot(page, b, i, len(b["streams"][i]) - 1))  # by its tail
    s = streams(page)
    t.check(len(s["kept"]["boards"]["large"]["gone"]) == len(way) - 1, "as fast as it goes no tap is lost", [len(s["kept"]["boards"]["large"]["gone"]), len(way) - 1])
    page.mouse.click(*spot(page, b, way[-1], 0))
    wait_until(page, f"window.__waits.length >= {len(way)}", 3)
    waits = page.evaluate("window.__waits")
    t.check(len(waits) == len(way) and max(waits) <= 4, "something moves within four frames of a tap, 67 ms at 60 a second", waits)
    t.check(streams(page)["kept"]["tally"] == {"large": {"solved": 1, "fewest": 1}}, "the marked one is free, after the fewest", streams(page)["kept"]["tally"])
    t.check(wait_until(page, "document.querySelector('.box-word')", 8), "the picture catches up")
    t.check(state(page)["foot"] == f"{PERFECT} Next board Show me Story Clear the board", "the medal, and the way on", state(page)["foot"])
    t.check(wait_until(page, "document.querySelectorAll('.box-guest.is-served').length === 1", 5), "who waits meets her, in the middle of the show")
    page.wait_for_timeout(600)  # the word has risen
    at = page.evaluate(PLACES)
    page.get_by_role("button", name="Story").click()
    t.check("Sicily" in state(page)["foot"] and page.evaluate(PLACES) == at, "her story folds open and nothing moves for it", state(page)["foot"])
    for _ in range(4):  # a browser lets a page refuse only so many `cancel`s in a row
        page.keyboard.press("Escape")
        t.check(state(page)["open"] and "Sicily" not in state(page)["foot"], "Escape folds it first", state(page)["foot"])
        page.get_by_role("button", name="Story").click()
    page.keyboard.press("Escape")
    left = streams(page)["left"]
    page.keyboard.press("h")
    t.check(streams(page)["kept"]["boards"]["large"]["hints"] == 0 and state(page)["foot"].startswith(PERFECT), "there is no hint to ask for once she is free", state(page)["foot"])
    page.keyboard.press("ArrowDown")
    t.check("row" in state(page)["focus"], "an arrow goes back to the streams that are left", state(page)["focus"])
    page.get_by_role("button", name="Clear the board").click()
    t.check(left > 0 and streams(page)["left"] == 0, "the others go at one press", [left, streams(page)["left"]])
    t.check(told(page, "All are free."), "and it is said")
    all_off = "getComputedStyle([...document.querySelectorAll('.box-foot button')].at(-1)).visibility === 'hidden'"
    t.check(page.evaluate(all_off) and state(page)["focus"] == "Next board", "its button goes at once, and hands the focus on", [page.evaluate(all_off), state(page)["focus"]])
    page.wait_for_timeout(3000)
    t.check(page.evaluate(all_off) and page.evaluate(PLACES) == at and "Clear" not in state(page)["foot"], "and it stays away, with every other button where it was", [at, page.evaluate(PLACES)])
    page.get_by_role("button", name="Undo").click()
    t.check(streams(page)["left"] == left and state(page)["foot"].startswith(f"{PERFECT} Next") and not page.evaluate(all_off), "as one step, which undo takes back", [streams(page)["left"], state(page)["foot"]])
    asked = at_rest(page)
    t.check(asked[-1] <= 2, "a still board asks for no frame", asked)
    t.done(page, "Escape by the pointer")

    page = t.play(box={"game": "escape", "escape": {"lessons": 3, "tab": "small", "boards": {"small": {"number": 3}}}})
    b, way = order(page, "small", 3)
    for i in [i for i in range(len(b["streams"])) if i not in way]:  # those that need not go, if they can
        page.mouse.click(*spot(page, b, i, 0))
    extra = len(streams(page)["kept"]["boards"]["small"]["gone"])
    for i in way:
        page.mouse.click(*spot(page, b, i, 0))
    wait_until(page, "document.querySelector('.box-word')", 8)
    foot = state(page)["foot"]
    t.check(extra > 0 and "Olympian" not in foot and f"{NUMBERS[extra]} stream{'s' if extra > 1 else ''} from perfect." in foot and "Try again" in foot, "one that need not have gone is told apart from the fewest", [extra, foot])
    t.done(page, "Escape, not the fewest")


# The squares of Escape's board that have changed since `window.__was` was taken, as [column, row]; "own" for a change on the squares of `own` or up to a twelfth beside them. `head` is the square the `nth` button stands on.
CHANGED = """([side, head, nth, own]) => {
  const c = document.querySelector('.box-play > canvas'), now = c.getContext('2d').getImageData(0, 0, c.width, c.height), was = window.__was;
  const b = document.querySelectorAll('.box-head-of')[nth], all = c.getBoundingClientRect(), dpr = c.width / all.width, r = b.getBoundingClientRect(), w = r.width * dpr;
  const [x0, y0] = [(r.x - all.x) * dpr - (head % side) * w, (r.y - all.y) * dpr - Math.floor(head / side) * w], seen = new Map();
  const mine = own.map((sq) => [sq % side, Math.floor(sq / side)]);
  for (let i = 0; i < now.data.length; i += 4) {
    if (Math.abs(now.data[i] - was.data[i]) + Math.abs(now.data[i + 1] - was.data[i + 1]) + Math.abs(now.data[i + 2] - was.data[i + 2]) < 12) continue;
    const u = ((i / 4) % c.width + 0.5 - x0) / w, v = (Math.floor(i / 4 / c.width) + 0.5 - y0) / w;
    const on = mine.some(([p, q]) => u > p - 0.083 && u < p + 1.083 && v > q - 0.083 && v < q + 1.083);
    const k = on ? 'own' : `${Math.floor(u)},${Math.floor(v)}`;
    seen.set(k, (seen.get(k) ?? 0) + 1);
  }
  return Object.fromEntries(seen);
}"""


def escape_no_peek(t):
    """Only a small board shows where a stream would go before it is sent; on the others the stream lights up and nothing else, and a bounce looks the same on all (#1325)."""
    keep = "(() => { const c = document.querySelector('.box-play > canvas'); window.__was = c.getContext('2d').getImageData(0, 0, c.width, c.height); })()"
    for tab, number in (("small", 12), ("middle", 5), ("large", 7), ("day", None)):
        page = t.page(1280, 800, box={"game": "escape", "escape": {"lessons": 3, "tab": tab, "boards": {tab: {"number": number}} if number else {}}}, has_touch=True)
        page.locator(POOL).focus()
        page.keyboard.press("Enter")
        wait_until(page, "document.querySelector('.box-head-of')", 30)
        size, number = [u for u in page.asked_for if "/escape/" in u][-1].split("/")[-2:]
        b, _ = order(page, size, int(number))
        at, side, taken = b["marked"], b["side"], {sq for s in b["streams"] for sq in s}  # the marked one is blocked

        def ahead(s):
            """The squares from the head of stream `s` to the edge."""
            (hx, hy), (nx, ny) = ((sq % side, sq // side) for sq in s[:2])
            way, x, y = [], 2 * hx - nx, 2 * hy - ny
            while 0 <= x < side and 0 <= y < side:
                way.append(y * side + x)
                x, y = x + hx - nx, y + hy - ny
            return way

        free = next((i for i, s in enumerate(b["streams"]) if i != at and ahead(s) and not taken & set(ahead(s))), None)  # with a way long enough to be seen: few boards have one at the start
        t.check(free is not None or tab != "middle", f"{tab}: the board has a free stream with a way to show")
        x, y = spot(page, b, at, 1)
        cdp = page.context.new_cdp_session(page)

        def changed(one=at):
            page.wait_for_timeout(150)
            head = b["streams"][at][0]
            got = page.evaluate(CHANGED, [b["side"], head, sorted(s[0] for s in b["streams"]).index(head), b["streams"][one]])
            return got.pop("own", 0), got

        def finger(kind, *points):
            cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": u, "y": v} for u, v in points]})

        def pen(kind, u, v):
            cdp.send("Input.dispatchMouseEvent", {"type": kind, "x": u, "y": v, "pointerType": "pen", "button": "left" if kind != "mouseMoved" else "none", "clickCount": 1})

        page.evaluate("document.activeElement.blur()")
        page.mouse.move(5, 790)
        page.wait_for_timeout(300)
        page.evaluate(keep)
        for how, begin, end in (
            ("a mouse over it", lambda: page.mouse.move(x, y), lambda: page.mouse.move(5, 790)),
            ("a mouse pressed on it", lambda: (page.mouse.move(x, y), page.mouse.down()), lambda: (page.mouse.move(5, 790), page.mouse.up())),
            ("a pen over it", lambda: pen("mouseMoved", x, y), lambda: pen("mouseMoved", 5, 790)),
            ("a finger held on it", lambda: (finger("touchStart", (x, y)), page.wait_for_timeout(650)), lambda: finger("touchEnd")),
            ("the keys on it", lambda: page.keyboard.press("ArrowDown"), lambda: page.evaluate("document.activeElement.blur()")),
        ):
            begin()
            own, others = changed()
            t.check(own > 50, f"{tab}: {how} lights the stream up", own)
            t.check(bool(others) == (tab == "small"), f"{tab}: {how} shows {'its way out' if tab == 'small' else 'nothing else'}", others)
            end()
            t.check(changed() == (0, {}), f"{tab}: and it goes", changed())
        if free is not None:
            page.mouse.move(*spot(page, b, free, 1))
            own, others = changed(free)
            t.check(own > 50 and bool(others) == (tab == "small"), f"{tab}: one that is free looks no other than one that is not", others)
        page.mouse.click(x, y)
        page.wait_for_timeout(900)
        own, others = changed()
        stop = next(sq for sq in ahead(b["streams"][at]) if sq in taken)
        t.check(own > 50 and others.get(f"{stop % side},{stop // side}", 0) > 20, f"{tab}: one sent off while it is blocked marks what stopped it", [stop, others])
        page.mouse.move(5, 790)
        gone = changed()
        t.check(gone[1] == others, f"{tab}: and it stays marked when the pointer leaves", [stop, gone])
        if tab != "small" and free is not None:
            page.mouse.move(*spot(page, b, free, 1))
            page.wait_for_timeout(150)
            t.check(changed(free)[1].get(f"{stop % side},{stop // side}", 0) > 20, f"{tab}: and while another one is looked at", stop)
            page.mouse.move(5, 790)
        page.set_viewport_size({"width": 1270, "height": 800})
        page.wait_for_timeout(300)
        page.set_viewport_size({"width": 1280, "height": 800})
        page.wait_for_timeout(300)
        t.check(changed()[1].get(f"{stop % side},{stop // side}", 0) > 20, f"{tab}: and in a window of another size", stop)
        t.check(told(page, "is in its way.") and "In its way: Stream " in streams(page)["heads"][streams(page)["marked"]]["name"], f"{tab}: a screen reader hears what is in the way")
        heads = streams(page)
        page.mouse.click(heads["heads"][heads["free"]]["x"], heads["heads"][heads["free"]]["y"])
        page.mouse.move(5, 790)
        page.wait_for_timeout(3000)  # it runs on to the edge of the window
        page.evaluate(keep)
        page.mouse.move(x, y)
        own, others = changed()
        t.check(bool(others) == (tab == "small") and own > 50, f"{tab}: and after the next move it is as it was", others)
        page.mouse.move(5, 790)
        for _ in range(60):  # by hints, to the end
            if streams(page)["kept"]["boards"][tab].get("freed"):
                break
            page.keyboard.press("h")
            name = state(page)["said"].split(". ")[1].split(",")[0]
            page.evaluate("(n) => [...document.querySelectorAll('.box-head-of')].find((b) => b.ariaLabel.startsWith(n + ':') || b.ariaLabel.startsWith(n + ',')).focus()", name)
            page.keyboard.press("Enter")
        wait_until(page, "document.querySelector('.box-word')", 8)
        t.check(streams(page)["left"] > 0 and state(page)["foot"].endswith("Clear the board Close" if tab == "day" else "Clear the board"), f"{tab}: what is left can be sent off together", state(page)["foot"])
        where = page.evaluate(PLACES)
        page.get_by_role("button", name="Clear the board").focus()
        page.keyboard.press("Enter")
        t.check(streams(page)["left"] == 0 and "Clear" not in state(page)["foot"] and page.evaluate(PLACES) == where and state(page)["focus"] == ("Close" if tab == "day" else "Next board"), f"{tab}: then that button goes, and no other moves", [state(page)["foot"], state(page)["focus"]])
        t.done(page, f"no peek, {tab}")
    page = t.play(box=SMALL)
    look = "(w) => { const s = getComputedStyle([...document.querySelectorAll('.box-tab')].find((b) => b.textContent === w)); return [s.backgroundColor, s.boxShadow]; }"
    page.get_by_role("radio", name="Middle").hover()
    page.wait_for_timeout(300)
    over, chosen = page.evaluate(look, "Middle"), page.evaluate(look, "Small")
    t.check(over == page.evaluate(look, "Large") and over[0] != chosen[0] and over[1] != chosen[1], "a size under the pointer does not look like the chosen one", [over, chosen])
    t.done(page, "the chosen size")


def escape_mouse(t):
    """Who plays with the mouse has no keys on the board: undo, Restart and Goals by key light no stream (#1314)."""
    page = t.play(box=graded("escape"))
    board, go = order(page, "middle", 5)
    for keys, what in ((("u",), "U"), (("r",), "R"), (("h", "g", "g"), "Goals over a hint")):
        page.mouse.click(*spot(page, board, go[0], 0))
        page.wait_for_timeout(300)
        for k in keys:
            page.keyboard.press(k)
            page.wait_for_timeout(100)
        t.check(not page.evaluate("document.activeElement.matches('.box-head-of')"), f"{what}: no stream has the keys", state(page)["focus"])
        page.keyboard.press("r")
        page.wait_for_timeout(200)
    t.done(page, "played with the mouse")
    seen = []
    for stopped in (False, True):  # the mark on what stopped one is not left on the stream a hint rings
        page = t.play(box=graded("escape"))
        if stopped:
            page.mouse.click(*spot(page, board, go[-1], 0))
            page.wait_for_timeout(600)
        page.keyboard.press("h")
        page.mouse.move(5, 700)
        page.wait_for_timeout(600)
        seen.append(page.locator(".box-play > canvas").screenshot())
        t.done(page, "a hint" + " after one was stopped" * stopped)
    t.check(seen[0] == seen[1], "a hint shows the same, whatever was stopped before it")


def escape_keys(t):
    """Escape with no pointer: arrows to the stream beside, Tab to every one, Enter sends, and what is said is true."""
    for game in ("pour", "escape"):
        page = t.play(box={**SMALL, **ESCAPE, "game": game})
        page.get_by_role("button", name="Menu").click()
        page.wait_for_timeout(300)
        seen = []
        for _ in range(3):
            seen.append(page.evaluate("document.querySelector('.box-play > canvas').toDataURL()"))
            page.get_by_role("menuitemcheckbox", name="Symbols").click()
            page.wait_for_timeout(300)
        t.check(seen[0] != seen[1] and seen[0] == seen[2], f"{game}: the symbols go and come at the switch", [hash(x) for x in seen])
        t.done(page, f"{game}: symbols")
    page = t.play(box=ESCAPE)
    b, way = order(page, "small", 12)
    s = streams(page)
    t.check(state(page)["focus"].startswith("Arethusa, the marked stream: row "), "the marked one has the focus", state(page)["focus"])
    t.check(b["chain"] > 0 and "In its way: Stream " in state(page)["focus"], "it says what is in its way", state(page)["focus"])
    at = streams(page)["heads"][s["marked"]]
    page.keyboard.press("ArrowRight")
    t.check(state(page)["focus"] != at["name"], "an arrow goes to another", state(page)["focus"])
    page.wait_for_timeout(300)
    was = page.locator(".box-play > canvas").screenshot()
    for width in (1000, 1280):
        page.set_viewport_size({"width": width, "height": 800})
        page.wait_for_timeout(300)
    t.check(page.locator(".box-play > canvas").screenshot() == was, "a window that changes its size leaves the way out of the one the keys are on")
    now = state(page)["focus"]
    page.mouse.move(*spot(page, b, next(i for i in way if s["heads"][sorted(range(len(b["streams"])), key=lambda j: b["streams"][j][0]).index(i)]["name"] != now), 1))
    page.wait_for_timeout(200)
    over = page.locator(".box-play > canvas").screenshot()
    page.mouse.move(5, 700)
    page.wait_for_timeout(200)
    t.check(over != was and page.locator(".box-play > canvas").screenshot() == was, "a mouse that passes over another leaves it too")
    page.evaluate("document.activeElement.blur()")
    page.wait_for_timeout(200)
    clear = page.locator(".box-play > canvas").screenshot()
    page.evaluate("document.querySelector('[data-first]').focus()")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowUp")
    page.evaluate("document.querySelector('[data-first]').focus()")
    page.mouse.move(*spot(page, b, way[0], 1))
    page.keyboard.press("Enter")
    page.wait_for_timeout(900)
    page.evaluate("document.activeElement.blur()")  # the mouse rests on another all the while
    page.wait_for_timeout(200)
    marked = page.locator(".box-play > canvas").screenshot()
    page.mouse.move(5, 700)
    page.wait_for_timeout(200)
    t.check(marked != clear and page.locator(".box-play > canvas").screenshot() == marked, "what stopped one that a key sent stays marked, and the light on it goes with the focus")
    # Each arrow from each head: to a stream that lies straight that way from some square of this one, the least way off.
    order_, wrong, far = sorted(range(len(b["streams"])), key=lambda i: b["streams"][i][0]), [], 0
    on = {sq: i for i, all_ in enumerate(b["streams"]) for sq in all_}
    for n, i in enumerate(order_):
        for key, dx, dy in (("ArrowRight", 1, 0), ("ArrowLeft", -1, 0), ("ArrowDown", 0, 1), ("ArrowUp", 0, -1)):
            met = {}
            for sq in b["streams"][i]:
                x, y, d = sq % b["side"] + dx, sq // b["side"] + dy, 1
                while 0 <= x < b["side"] and 0 <= y < b["side"]:
                    if on.get(y * b["side"] + x, i) != i:
                        met.setdefault(d, set()).add(on[y * b["side"] + x])
                        break
                    x, y, d = x + dx, y + dy, d + 1
            page.evaluate("(n) => document.querySelectorAll('.box-head-of')[n].focus()", n)
            page.keyboard.press(key)
            got = order_[next(k for k, h in enumerate(s["heads"]) if h["name"] == state(page)["focus"])]
            if met:
                far += 1
                if got not in met[min(met)]:
                    wrong.append([i, key, got, sorted(met[min(met)])])
    t.check(far > 10 and not wrong, "an arrow goes to the stream that lies beside this one", wrong[:4])
    page.evaluate("document.querySelector('.box-head-of').focus()")
    seen = set()
    for _ in s["heads"]:
        seen.add(state(page)["focus"])
        page.keyboard.press("Tab")
    t.check(seen == {h["name"] for h in s["heads"]}, "and Tab comes to every one", len(seen))
    page.evaluate("document.querySelector('.box-head-of').focus()")
    handed = []
    for n in range(len(way)):
        page.keyboard.press("h")
        held = streams(page)
        ringed = state(page)["said"]
        name = ringed.split(". ")[1].split(",")[0]
        page.evaluate("(n) => [...document.querySelectorAll('.box-head-of')].find((b) => b.ariaLabel.startsWith(n + ':') || b.ariaLabel.startsWith(n + ',')).focus()", name)
        page.keyboard.press("Enter")
        freed = [h["name"].split(":")[0] for h in held["heads"] if not h["gone"] and h["name"].endswith(f"In its way: {name}")]
        if freed and n < len(way) - 1:
            handed.append(state(page)["focus"].split(":")[0] in freed)
    t.check(len(handed) > 1 and all(handed), "one that ran off hands the focus to one that it alone held back", handed)
    t.check(streams(page)["kept"]["boards"]["small"]["freed"] is True, "each hint named one that could go, and the last was the marked one")
    wait_until(page, "document.querySelector('.box-word')", 8)
    t.check(state(page)["focus"] == "Next board" and state(page)["said"].endswith(f"from perfect, counting {len(way)} hints."), "free by keys, the next board is one press away", [state(page)["focus"], state(page)["said"]])
    page.keyboard.press("u")
    t.check(state(page)["foot"] == "" and streams(page)["left"] == len(s["heads"]) - len(way) + 1, "U takes the last one back", state(page)["foot"])
    page.evaluate("[...document.querySelectorAll('.box-head-of')].find((b) => !b.hidden && b.ariaLabel.endsWith('Nothing in its way')).focus()")
    sent = state(page)["focus"].split(":")[0]
    page.keyboard.press("Enter")
    page.keyboard.press("u")
    t.check(state(page)["focus"].split(":")[0] == sent, "undo puts the focus on the one it brings back", [sent, state(page)["focus"]])
    page.keyboard.press("r")
    page.keyboard.press("Control+z")
    t.check(streams(page)["left"] == len(s["heads"]) - len(way) + 1, "and a restart")
    page.keyboard.press("Escape")
    t.check(not state(page)["open"], "Escape shuts the box")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    t.check(streams(page)["left"] == len(s["heads"]) - len(way) + 1, "the board is as it was left")
    t.done(page, "Escape by keys")
    page = t.play(box={"game": "escape", "escape": {"lessons": 0}})
    for n in (1, 2):  # the marked one is the last there: no stream is left for the focus
        for _ in range(n):
            page.keyboard.press("h")
            name = state(page)["said"].split(". ")[1].split(",")[0]
            page.evaluate("(n) => [...document.querySelectorAll('.box-head-of')].find((b) => b.ariaLabel.startsWith(n + ':') || b.ariaLabel.startsWith(n + ',')).focus()", name)
            page.keyboard.press("Enter")
        wait_until(page, "document.querySelector('.box-word')", 8)
        t.check(streams(page)["left"] == 0 and state(page)["focus"] == "Next board", f"first board {n}: with no stream left the next board has the focus", state(page)["focus"])
        page.keyboard.press("Enter")
        wait_until(page, "!document.querySelector('.box-word')", 5)
    t.done(page, "the first boards by keys")


def escape_touch(t):
    """A finger that rests on a stream only looks where it would run; one that slides off it lets it be."""
    page = t.page(1280, 800, box=ESCAPE, has_touch=True)
    page.locator(POOL).focus()
    page.keyboard.press("Enter")
    wait_until(page, "document.querySelector('.box-head-of')", 10)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.evaluate("document.querySelector('[data-first]').focus()")
    b, _ = order(page, "small", 12)
    marks = []
    for _ in range(2):
        page.touchscreen.tap(*spot(page, b, b["marked"], 0))
        page.wait_for_timeout(900)
        marks.append(page.locator(".box-play > canvas").screenshot())
    t.check(marks[0] == marks[1], "a finger's first tap on the one the keys are on leaves its mark too")
    t.done(page, "keys, then a finger")
    page = t.play(390, 844, box=ESCAPE, has_touch=True, is_mobile=True)
    b, way = order(page, "small", 12)
    x, y = spot(page, b, way[0], 1)
    touch = page.context.new_cdp_session(page)

    def finger(kind, *at):
        touch.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": u, "y": v} for u, v in at]})

    def shot():
        return page.locator(".box-play > canvas").screenshot()

    marked = spot(page, b, b["marked"], 0)
    clear, shots = shot(), []
    for _ in range(2):  # the first tap takes the focus from the head it was on: what it shows has to stay all the same
        page.touchscreen.tap(*marked)
        page.wait_for_timeout(900)
        shots.append(shot())
    t.check(shots[0] == shots[1], "the first tap on a blocked one marks what is in its way, as the second does")
    page.touchscreen.tap(*page.evaluate("(() => { const r = document.querySelector('.box-bed').getBoundingClientRect(); return [r.x + r.width / 2, r.y + 3]; })()"))
    page.wait_for_timeout(300)
    beside = shot()
    page.touchscreen.tap(x, y)
    page.wait_for_timeout(300)
    page.get_by_role("button", name="Undo").tap()
    page.wait_for_timeout(600)
    t.check(shots[0] != clear and beside != clear and shot() == clear, "and it is a mark, which a tap beside leaves and the next move takes away, all of it", [shots[0] != clear, beside != clear])
    rest, all_ = shot(), streams(page)["left"]
    finger("touchStart", (x, y))
    page.wait_for_timeout(200)
    t.check(shot() != rest, "a press shows its way out at once")
    page.wait_for_timeout(500)
    finger("touchEnd")
    page.wait_for_timeout(200)
    t.check(streams(page)["left"] == all_ and shot() == rest, "a long press only looks", streams(page)["left"])
    edge = page.evaluate("(() => { const r = document.querySelector('.box-bed').getBoundingClientRect(); return [r.x + r.width / 2, r.y + 3]; })()")
    page.evaluate("window.__ends = 0; for (const k of ['pointerup', 'pointercancel']) addEventListener(k, () => { window.__ends += 1; }, true)")
    finger("touchStart", edge)
    for k in range(1, 6):
        finger("touchMove", (edge[0] + (x - edge[0]) * k / 5, edge[1] + (y - edge[1]) * k / 5))
    finger("touchEnd")
    page.wait_for_timeout(300)
    t.check(page.evaluate("window.__ends") == 1 and shot() == rest, "a finger that came down beside the streams leaves nothing shown", page.evaluate("window.__ends"))
    page.mouse.move(*edge)
    page.mouse.down()
    page.mouse.move(edge[0], 5)
    page.mouse.up()
    page.mouse.move(x, y)
    page.wait_for_timeout(200)
    t.check(shot() != rest, "a mouse that was pressed beside the streams still shows a way out under it")
    page.mouse.down()
    page.keyboard.press("Escape")
    page.mouse.up()
    t.check(not state(page)["open"] and not state(page)["kept"]["escape"]["boards"]["small"].get("gone"), "a press held as the box is shut sends nothing", state(page)["kept"]["escape"]["boards"]["small"])
    t.fleet(1)
    for way_out in ("Close", "1 needs you"):
        page.evaluate("[...document.querySelectorAll('.still-pool')].find((p) => p.checkVisibility()).click()")
        t.check(wait_until(page, "document.getElementById('box').open && !document.querySelector('.box-asked').hidden", 10), f"{way_out}: open again")
        page.wait_for_timeout(300)
        page.mouse.move(x, y)
        page.mouse.down()
        page.evaluate("(w) => [...document.querySelectorAll('.box-head button')].find((b) => b.textContent === w).focus()", way_out)
        page.keyboard.press("Enter")
        page.mouse.up()
        t.check(not state(page)["open"] and not state(page)["kept"]["escape"]["boards"]["small"].get("gone"), f"nor does one held as {way_out} shuts it", state(page)["kept"]["escape"]["boards"]["small"])
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    t.fleet(0)
    page.evaluate("[...document.querySelectorAll('.still-pool')].find((p) => p.checkVisibility()).focus()")
    page.keyboard.press("Enter")
    wait_until(page, "document.getElementById('box').open", 5)
    page.wait_for_timeout(300)
    page.mouse.move(x, y)
    page.mouse.down()
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    page.mouse.up()
    t.check(state(page)["open"] and streams(page)["left"] == all_, "nor does one held until the box is open again", streams(page)["left"])
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, 5, steps=4)
    page.mouse.move(x, y, steps=4)
    page.mouse.up()
    t.check(streams(page)["left"] == all_, "a press that slid off sends nothing, though it comes back", streams(page)["left"])
    page.mouse.move(x, y)
    page.mouse.down()
    t.fleet(1)
    t.check(wait_until(page, "!document.querySelector('.box-pause').hidden", 10), "someone asks while it is held")
    page.mouse.up()
    t.check(streams(page)["left"] == all_, "a press held as the card comes sends nothing behind it", streams(page)["left"])
    t.fleet(0)
    t.check(wait_until(page, "document.querySelector('.box-pause').hidden", 10), "the card goes once it is answered")
    two = [i for i in way[1:] if i != b["marked"]]
    finger("touchStart", (x, y))
    finger("touchEnd")
    page.wait_for_timeout(50)
    t.check(streams(page)["left"] == all_ - 1, "a tap sends it", [streams(page)["left"], len(two)])
    t.done(page, "Escape by touch")


def escape_first(t):
    """Three small boards teach it without a word; the way from one game to the other keeps each one's board."""
    page = t.play(box=SMALL)
    solve(page, way(page, "small", 12)[:1])
    poured = state(page)["jars"]
    page.locator(".box-which").click()
    items = page.evaluate("[...document.querySelectorAll('#box-games [role=menuitemradio]')].map((b) => [b.innerText.replace(/\\s+/g, ' '), b.getAttribute('aria-checked')])")
    t.check(items == [["Pour Sort the liquids", "true"], ["Escape Free the marked stream", "false"]], "the name of the game opens the list of games", items)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    wait_until(page, "document.querySelector('.box-head-of')", 5)
    count = []
    for n in range(3):
        s = state(page)
        count.append(streams(page)["left"])
        t.check(s["foot"] == f"Board {n + 1} of 3" and s["tab"] is None, f"board {n + 1} explains itself: the words say only which it is", s["foot"])
        b, go = order(page, "lesson", n)
        for i in go:
            page.mouse.click(*spot(page, b, i, 0))
        t.check(wait_until(page, "document.querySelector('.box-word')", 8), f"board {n + 1} is solved")
        page.get_by_text("Next board").click()
        page.wait_for_timeout(400)
    s = state(page)
    t.check(count == [1, 2, 5] and s["tab"] == "Small" and s["kept"]["escape"]["lessons"] == 3 and s["kept"]["game"] == "escape", "then the first small board", [count, s["tab"]])
    left = streams(page)
    page.mouse.click(left["heads"][left["free"]]["x"], left["heads"][left["free"]]["y"])
    left = [h["name"] for h in streams(page)["heads"] if not h["gone"]]
    page.reload()
    wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
    page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    page.locator(POOL).click()
    wait_until(page, "document.querySelector('.box-head-of')", 10)
    t.check([h["name"] for h in streams(page)["heads"] if not h["gone"]] == left, "a reload opens the game played last, as it was left")
    page.locator(".box-which").click()
    page.get_by_role("menuitemradio", name="Pour").click()
    wait_until(page, "document.querySelector('.box-jar')", 5)
    s = state(page)
    t.check(s["jars"] == poured and s["tab"] == "Small" and s["focus"].startswith("Jar 1"), "and Pour has its board still, and the focus", [s["tab"], s["focus"]])
    held = []
    page.route("**/escape/*/*", held.append)
    page.locator(".box-which").click()
    page.get_by_role("menuitemradio", name="Escape").click()
    page.wait_for_timeout(300)
    for key in ("h", "u", "1"):
        page.keyboard.press(key)
    page.locator(".box-which").click()
    page.get_by_role("menuitemradio", name="Pour").click()
    wait_until(page, "document.querySelector('.box-jar')", 5)
    for route in held:
        route.continue_()
    page.wait_for_timeout(500)
    t.check(state(page)["jars"] == poured and page.locator(".box-head-of").count() == 0, "a board that comes after its game was left changes nothing", state(page)["foot"])
    t.done(page, "two games")
    page = t.play(box={"game": "chess", "escape": {"lessons": "x", "tab": "huge", "boards": []}})
    t.check(len(state(page)["jars"]) == 2, "a game there is not opens the first one's first board", state(page)["foot"])
    t.done(page, "what is kept of another version")


def escape_sizes(t):
    """Escape too fits every screen, with less motion nothing travels, and both schemes can be read."""
    for game, what in (("escape", ".box-head-of"), ("pour", ".box-jar")):
        page = t.page(390, 844, box={**SMALL, **ESCAPE, "game": game})
        page.evaluate(
            """(what) => {
              const read = () => [...document.querySelectorAll(what)].map((b) => { const r = b.getBoundingClientRect(); return [r.x, r.y, r.width].map(Math.round); });
              const eye = new MutationObserver(() => { const at = read(); if (at.length) { eye.disconnect(); window.__first = at; window.__again = read; } });
              eye.observe(document.getElementById('box'), { subtree: true, childList: true });
            }""",
            what,
        )
        page.locator(POOL).click()
        t.check(wait_until(page, "window.__first", 10), f"{game}: a board comes")
        page.wait_for_timeout(400)
        t.check(page.evaluate("JSON.stringify(window.__first) === JSON.stringify(window.__again())"), f"{game}: a board is laid out in its place at once", page.evaluate("[window.__first[0], window.__again()[0]]"))
        t.done(page, f"{game} laid out")
    t.fleet(2)
    large = {"lessons": 3, "tab": "large", "boards": {"large": {"number": 7}}}
    for w, h, tab in ((1920, 1080, "large"), (960, 600, "large"), (800, 900, "large"), (701, 900, "large"), (701, 900, "day"), (940, 700, "day"), (390, 844, "large"), (360, 640, "large"), (844, 390, "large"), (703, 412, "large"), (640, 360, "large"), (640, 360, "day"), (390, 844, "day"), (360, 640, "day"), (320, 568, "day"), (1280, 800, "day")):
        touch, name = w <= 700 or h <= 480, f"{w}x{h} {tab}"
        page = t.play(w, h, box={"game": "escape", "escape": {**large, "tab": tab}}, has_touch=touch)
        size, number = [u for u in page.asked_for if "/escape/" in u][-1].split("/")[-2:]
        b, go = order(page, size, int(number))
        for step in ("on the board", "at the end"):
            got = page.evaluate(FIT.replace("filter((b) => b.checkVisibility())", "filter((b) => b.checkVisibility() && !b.matches('.box-head-of'))").replace("'.box-jar'", "'.box-bed'"))
            t.check(not got["out"] and not got["meet"] and not got["covered"] and got["scroll"] <= 0, f"{name} {step}: all in its place", got)
            t.check(got["least"] >= (43.5 if touch else 24), f"{name} {step}: every button is large enough", got["least"])
            if step == "on the board":
                t.check(streams(page)["side"] >= (12 if w < 360 else 24 if w < h else 17), f"{name}: a stream's square", streams(page)["side"])
                for i in go:
                    page.mouse.click(*spot(page, b, i, 0))
                t.check(wait_until(page, "document.querySelector('.box-word')", 8), f"{name}: every tap counts", [streams(page)["left"], len(b["streams"]) - len(go), state(page)["foot"]])
                page.wait_for_timeout(600)
                at = page.evaluate(PLACES)
                t.check(page.evaluate(CENTERED) <= 1, f"{name}: the row stands in the middle under the board", page.evaluate(CENTERED))
                page.get_by_role("button", name="Story").click()
                t.check(page.evaluate(PLACES) == at, f"{name}: the story moves no button", [at, page.evaluate(PLACES)])
        low = page.evaluate("(() => { const r = document.getElementById('box-line').getBoundingClientRect(); return innerHeight - r.bottom; })()")
        t.check(low >= 0, f"{name}: the whole story is on the screen", low)
        if SHOT:
            page.screenshot(path=f"{SHOT}-escape-{w}-{tab}.png")
        t.done(page, f"Escape {name}")
    t.fleet(0)
    page = t.play(box=ESCAPE, reduced_motion="reduce")
    b, go = order(page, "small", 12)
    for i in go:
        page.mouse.click(*spot(page, b, i, 0))
    t.check(wait_until(page, "document.querySelector('.box-word')", 1) and state(page)["served"] == 1, "reduced motion: free at once")
    page.wait_for_timeout(100)
    before = page.evaluate("window.__frames")
    page.wait_for_timeout(500)
    t.check(page.evaluate("window.__frames") - before <= 2, "reduced motion: no frame after it", page.evaluate("window.__frames") - before)
    t.done(page, "Escape, reduced motion")


# Stands in for the box's sounds: writes down what the games ask of them.
DEAF = """window.__heard = [];
const ask = (name) => (...args) => void window.__heard.push([name, ...args]);
export const createSound = () => ({ on: false, lack: null, wake() {}, rest() {}, ...Object.fromEntries(["clay", "water", "full", "solved", "beat", "ready", "hush"].map((n) => [n, ask(n)])) });"""

# The app's own sounds, with every note that is started written down: its pitch, and when.
NOTES = """() => {
window.__notes = [];
window.AudioContext = class extends AudioContext {
  get state() { return 'running'; }
  createOscillator() {
    const osc = super.createOscillator(), [pitch, start] = [osc.frequency.setValueAtTime.bind(osc.frequency), osc.start.bind(osc)];
    let hz = 0;
    osc.frequency.setValueAtTime = (f, at) => (hz = f, pitch(f, at));
    osc.start = (at) => (window.__notes.push([at, hz]), start(at));
    return osc;
  }
};
}"""


def asked_sounds(t):
    """What the games ask of their sounds: how full the jar is that a pour runs into, which step of the climb a full one is, and when a stopped stream meets what stops it (#1316)."""

    def play(**kw):
        page = t.page(service_workers="block", **kw)
        page.route("**/fleet/games/sound.js", lambda r: r.fulfill(body=DEAF, content_type="text/javascript"))
        page.reload()
        wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        page.locator(POOL).click()
        wait_until(page, "document.querySelectorAll('.box-jar, .box-head-of').length > 0", 30)
        page.evaluate("window.__heard.length = 0")
        return page

    page = play(box=LARGE)
    jars = page.evaluate("fetch('/pour/large/300').then((r) => r.json()).then((b) => b.jars)")
    kinds, want, pours = len({u for j in jars for u in j}), [], way(page, "large", 300)
    for a, b in pours:
        run = next((i for i, u in enumerate(reversed(jars[a])) if u != jars[a][-1]), len(jars[a]))
        n = min(run, 4 - len(jars[b]))
        want += [["clay", "lift"], ["water", n, len(jars[b])]]
        jars[a], jars[b] = jars[a][:-n], jars[b] + jars[a][-n:]
        if len(jars[b]) == 4 and len(set(jars[b])) == 1:
            want.append(["full", sum(len(j) == 4 and len(set(j)) == 1 for j in jars), kinds])
    solve(page, pours)
    wait_until(page, "document.querySelector('.box-word')", 12)
    got = [h for h in page.evaluate("window.__heard") if h[0] != "beat"]
    beats = [b for name, b, *_ in page.evaluate("window.__heard.filter((h) => h[0] === 'beat')")] if wait_until(page, "window.__heard.some((h) => h[1] === 'organ')", 5) else None
    t.check(beats == ["krotala", "drum", "organ"], "a perfect board: the krotala, the drum and the water organ, each once", beats)
    t.check(kinds == 8 and got == [*want, ["solved", kinds]], "a large board: every pour, every full jar and the finish", [next(((i, a, b) for i, (a, b) in enumerate(zip(got, want)) if a != b), None), len(got), len(want)])
    t.done(page, "Pour's sounds")
    page = t.page(box={"sound": True})
    page.evaluate(NOTES)
    page.locator(POOL).click()
    chord = [293.66, 369.99, 440, 587.33]
    for n in range(3):  # the first boards have few jars to fill: one note for each, and the whole chord at the end all the same
        wait_until(page, "document.querySelectorAll('.box-jar').length > 0 && !document.querySelector('.box-word')", 10)
        fill = len({u for j in page.evaluate("(n) => fetch(`/pour/lesson/${n}`).then((r) => r.json()).then((b) => b.jars)", n) for u in j})
        page.evaluate("window.__notes.length = 0")
        solve(page, way(page, "lesson", n))
        wait_until(page, "document.querySelector('.box-word')", 12)
        got = page.evaluate("window.__notes")
        t.check([f for _, f in got[-4:]] == chord and [f for _, f in got[:-4]] == chord[-fill:], f"first board {n + 1}, {fill} to fill: a note for each, and a finish of four", got)
        page.get_by_text("Next board").click()
    t.done(page, "the first boards' finish")
    for motion, meets in (("no-preference", 0.126), ("reduce", 0)):
        page = play(box={"game": "escape", "escape": {"lessons": 3, "tab": "middle", "boards": {"middle": {"number": 5}}}}, reduced_motion=motion)
        b, go = order(page, "middle", 5)
        page.mouse.click(*spot(page, b, b["marked"], 1))
        got = page.evaluate("window.__heard")
        t.check(len(got) == 1 and got[0][:2] == ["clay", "bump"] and abs(got[0][2] - meets) < 0.002, f"{motion}: a stream that is stopped knocks once, when it gets there", got)
        for i in go:
            page.mouse.click(*spot(page, b, i, 0))
        got = [h for h in page.evaluate("window.__heard")[1:] if h[0] != "beat"]
        t.check(got == [*(["water", min(4, len(b["streams"][i]) / 2)] for i in go), ["solved", 4]], f"{motion}: and one that leaves runs, as long as it is", got)
        t.done(page, f"Escape's sounds, {motion}")


# The app's own sounds, `rows` of [second, name, ...what it is given], played into `secs` seconds of silence: the highest point, the largest step from one
# sample to the next (a click is a large one), and the loudness of the loudest tenth of a second, in LUFS.
HEAR = """async ([rows, secs]) => {
  const { createSound } = await import('/fleet/games/sound.js');
  const rate = 48000, ctx = new OfflineAudioContext(1, secs * rate, rate), real = window.AudioContext;
  Object.defineProperty(ctx, 'state', { get: () => 'running' });
  ctx.close = async () => {};
  window.AudioContext = function () { return ctx; };
  const sound = createSound();
  sound.wake();
  sound.on = true;
  let [made, due] = [0, 0]; // samples played, and asked for: one that is not ready yet is made after a frame
  const source = ctx.createBufferSource.bind(ctx);
  ctx.createBufferSource = () => (made += 1, source());
  const there = async () => { for (let i = 0; i < 250 && made < due; i += 1) await new Promise((ok) => setTimeout(ok, 20)); };
  const at = Map.groupBy(rows, ([s]) => Math.floor((s * rate) / 128) * 128 / rate);
  for (const [s, all] of at) ctx.suspend(s).then(async () => {
    due += all.filter(([, name]) => ["clay", "water", "beat"].includes(name)).length;
    for (const [, name, ...args] of all) sound[name](...args);
    await there();
    ctx.resume();
  });
  const out = (await ctx.startRendering()).getChannelData(0);
  sound.on = false;
  window.AudioContext = real;
  // Loudness as ITU-R BS.1770 weighs it, in windows of 100 ms.
  const biquad = (x, [b0, b1, b2, a1, a2]) => { const y = new Float64Array(x.length); let [p, q, u, v] = [0, 0, 0, 0]; for (let i = 0; i < x.length; i += 1) { const n = b0 * x[i] + b1 * p + b2 * q - a1 * u - a2 * v; q = p; p = x[i]; v = u; u = n; y[i] = n; } return y; };
  const k = biquad(biquad(out, [1.53512485958697, -2.69169618940638, 1.19839281085285, -1.69065929318241, 0.73248077421585]), [1, -2, 1, -1.99004745483398, 0.99007225036621]);
  const loud = [];
  for (let i = 0; i + 4800 <= k.length; i += 480) { let sum = 0; for (let j = i; j < i + 4800; j += 1) sum += k[j] ** 2; loud.push(-0.691 + 10 * Math.log10(sum / 4800 + 1e-12)); }
  let [peak, leap] = [0, 0];
  for (let i = 0; i < out.length; i += 1) { peak = Math.max(peak, Math.abs(out[i])); if (i) leap = Math.max(leap, Math.abs(out[i] - out[i - 1])); }
  return { peak, leap, loud: Math.max(...loud), lost: due - made };
}"""


def loudness(t):
    """A pour and a tap sit under every chime, and the busiest moment of a large board neither clips nor clicks (#1316). Whether it sounds good is for a person to say."""
    page = t.page()
    hear = lambda secs, *rows: page.evaluate(HEAR, [rows, secs])  # noqa: E731
    chimes = [hear(1.5, [0, "full", n, 8])["loud"] for n in range(1, 9)]
    t.check(max(chimes) - min(chimes) < 1, "every chime of the climb is as loud as the others", chimes)
    under = {f"{name} {args}": max(hear(1.5, [0, name, *args])["loud"] for _ in range(4)) for name, *args in (("water", 1, 0), ("water", 1, 3), ("water", 2, 1), ("water", 4, 0), ("clay", "lift"), ("clay", "down"), ("clay", "bump"))}
    t.check(all(-45 < loud < min(chimes) - 3 for loud in under.values()), "every pour and tap is 3 LU or more under it, and none is lost", [under, min(chimes)])
    fast = [row for i, n in enumerate((4, 1, 3, 2, 4)) for row in ([i * 0.1, "clay", "lift"], [i * 0.1 + 0.05, "water", n, 0])]
    last = [[0.45, "full", 7, 8], [0.47, "full", 8, 8], [0.47, "solved", 8]]
    alone = hear(4, [0, "solved", 8])
    for _ in range(3):
        got = hear(4, *fast, *last)
        t.check(got["peak"] < 0.6 and got["leap"] < 0.06 and got["lost"] == 0 and got["loud"] < alone["loud"] + 1, "ten fast taps, five pours and the finish together: no clipping, no click, and no louder than the finish", [got, alone])
    beats = {name: hear(3.5, [0, "beat", name]) for name in ("krotala", "drum", "organ")}
    t.check(all(-45 < b["loud"] < min(chimes) - 1 and b["leap"] < 0.06 for b in beats.values()), "each beat of the show is under every chime, is heard, and does not click", [beats, min(chimes)])
    show = hear(5, [0, "solved", 8], [0.24, "beat", "krotala"], [0.3, "beat", "drum"], [0.9, "beat", "organ"])
    t.check(show["peak"] < 0.6 and show["leap"] < 0.06 and show["lost"] == 0 and show["loud"] < alone["loud"] + 2, "an Olympian's whole show: no clipping, no click, and the chimes still have the tune", [show, alone])
    # The finish of a month and of a year: the song has the tune, the drum goes under it, and the whole of it is no louder than a board's (#1313).
    eighth = page.evaluate("import('/fleet/games/samples.js').then((m) => m.EIGHTH)")
    for name, secs, rows in (("line", 6, [[1, "beat", "drum"], [1, "beat", "line"], [1 + 9 * eighth, "beat", "organ"]]), ("song", 15, [[1, "beat", "song"], *([1 + 6 * i * eighth, "beat", "drum"] for i in range(8))])):
        alone_, whole = hear(secs, [1, "beat", name]), hear(secs, *rows)
        t.check(-45 < alone_["loud"] < alone["loud"] and alone_["leap"] < 0.06, f"the {name} is heard, does not click, and is under the finish of a board", [alone_, alone])
        t.check(whole["peak"] < 0.6 and whole["leap"] < 0.06 and whole["lost"] == 0 and whole["loud"] < alone["loud"] + 2, f"the {name} with its beats: no clipping and no click", [whole, alone])
    t.done(page, "loudness")


# What the bar and Goals say: the medal and the count, each medal with its price, the one the player is on, and those that are lost.
GOALS = """() => {
  const b = document.querySelector('.box-goal'), g = document.querySelector('.box-goals'), r = (e) => e.getBoundingClientRect(), stage = r(document.querySelector('.box-stage'));
  const text = (e) => e.innerText.replace(/\\s+/g, ' ').trim(), all = [...g.querySelectorAll('li')];
  return {
    bar: b.checkVisibility() ? b.textContent : null, name: b.ariaLabel, open: g.checkVisibility(), says: b.getAttribute('aria-expanded') === 'true',
    marks: all.map((li) => [li.querySelector('strong').textContent, li.querySelector('.box-mark > span').textContent]), on: all.findIndex((li) => li.getAttribute('aria-current') === 'true'),
    lost: all.filter((li) => li.classList.contains('is-gone') && li.textContent.includes('out of reach')).length, line: g.querySelector('.box-say')?.textContent ?? null,
    covers: g.checkVisibility() && r(g).top < stage.bottom - 1 && r(g).left < stage.right && r(g).right > stage.left, cut: g.checkVisibility() && [...g.querySelectorAll('li, .box-say')].some((e) => r(e).bottom > innerHeight + 1 || r(e).right > innerWidth + 1 || r(e).left < 0),
  };
}"""


def graded(game, size="middle", number=5, **kept):
    """What is kept of `game`, with board `number` of `size` to open and what is known of it."""
    own = {"lessons": 3, "tab": size, "boards": {size: {"number": number, **kept}}}
    return {"game": game, **(own if game == "pour" else {"escape": own})}


def begun(page, game, size="middle", number=5, hints=0):
    """Open a board on which `hints` hints were taken already. Returns the fewest moves there can be, and `move(i)`, which makes the i-th of a shortest way."""
    if game == "pour":
        go = way(page, size, number)
        return len(go), lambda i: solve(page, [go[i]])
    b, go = order(page, size, number)
    return len(go), lambda i: page.mouse.click(*spot(page, b, go[i], 0))


def with_hints(t, game, hints, *size, **more):
    """A page with board 5 of Middle as it starts, `hints` hints taken."""
    page = t.page(*size, **more)
    if game == "pour":
        kept = graded(game, jars=page.evaluate("fetch('/pour/middle/5').then((r) => r.json()).then((b) => b.jars)"), pours=0, hints=hints, past=[])
    else:
        kept = graded(game, gone=[], hints=hints, past=[])
    page.evaluate("(k) => { localStorage['klepsydra.box'] = JSON.stringify(k); }", kept)
    page.locator(POOL).click()
    wait_until(page, "document.querySelectorAll('.box-jar, .box-head-of').length > 0", 15)
    return page


def medals(t):
    """Each medal has a clear price, the bar counts the moves, and both go by the marks of the end (#1314)."""
    for game, one in (("pour", "pour"), ("escape", "stream")):
        page = t.play(1920, 1080, box=graded(game))
        best, move = begun(page, game)
        begun_jars = page.evaluate("fetch('/pour/middle/5').then((r) => r.json()).then((b) => b.jars)")
        way_out = order(page, "middle", 5)[1] if game == "escape" else []
        gold, silver = best + max(1, int(best / 10 + 0.5)), best + max(2, int(best / 4 + 0.5))
        price = lambda n, low: str(n) if n == low + 1 else f"up to {n}"  # noqa: E731
        want = [["Olympian", str(best)], ["Gold", price(gold, best)], ["Silver", price(silver, gold)], ["Bronze", "any solve"]]
        g = page.evaluate(GOALS)
        t.check(g["open"] and g["says"] and g["marks"] == want and g["on"] == 0 and not g["covers"], f"{game}: the first board with medals has Goals open, with the price of each, and not over the board", g)
        t.check(g["bar"] == f"0 {one}s" and g["line"] == f"{best} {one}s left for Olympian. A hint counts as one.", f"{game}: the count, and how many are left", [g["bar"], g["line"]])
        move(0)
        g = page.evaluate(GOALS)
        t.check(g["bar"] == f"1 {one}" and g["name"] == f"1 {one}, Olympian. Goals" and g["line"].startswith(f"{best - 1} {one}s left"), f"{game}: a move counts", g)
        page.keyboard.press("u")
        t.check(page.evaluate(GOALS)["bar"] == f"0 {one}s", f"{game}: undo takes it back", page.evaluate(GOALS)["bar"])
        page.keyboard.press("h")
        t.check(page.evaluate("document.querySelector('.box-goal').textContent") == f"1 {one}" or wait_until(page, f"document.querySelector('.box-goal').textContent === '1 {one}'", 5), f"{game}: a hint counts as one", page.evaluate(GOALS)["bar"])
        hinted = state(page)["foot"]
        t.check(told(page, "Now Gold."), f"{game}: what a hint costs is said behind its words", state(page)["said"])
        page.keyboard.press("g")
        g = page.evaluate(GOALS)
        t.check(g["open"] and told(page, "Silver: "), f"{game}: G opens Goals over a hint's words, and says them", g)
        t.check(g["on"] == 1 and g["line"].startswith(f"{gold - 1} {one}s left for Gold."), f"{game}: with a hint the best there is is Gold", g)
        page.keyboard.press("g")
        t.check(state(page)["foot"] == hinted and not page.evaluate(GOALS)["open"], f"{game}: G again, and the hint's words are back", state(page)["foot"])
        page.keyboard.press("Escape") if game == "pour" else None  # the jar is put down
        page.keyboard.press("h")
        page.wait_for_timeout(300)
        t.check(page.evaluate(GOALS)["bar"] == f"1 {one}", f"{game}: the same hint asked for again counts once", page.evaluate(GOALS)["bar"])
        page.keyboard.press("r")
        page.wait_for_timeout(100)
        g = page.evaluate(GOALS)
        t.check(g["bar"] == f"0 {one}s" and g["name"].startswith(f"0 {one}s, Olympian"), f"{game}: Restart clears a hint, though no move was made", g)
        page.keyboard.press("g")
        page.locator(".box-goal").click()
        g = page.evaluate(GOALS)
        t.check(not g["open"] and not g["says"], f"{game}: a press shuts it", g)
        held = []
        page.route(f"**/{game}/*/*", held.append)
        page.reload()
        wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        page.locator(POOL).click()
        # At the first frame of the open box: once a slow board is said to be on its way, the button is gone anyway.
        seen = page.evaluate("""() => new Promise((done) => {
          const look = () => { const g = document.querySelector('.box-goal'); g?.closest('dialog')?.open ? done(g.checkVisibility()) : requestAnimationFrame(look); };
          look();
        })""")
        t.check(seen is False and wait_until(page, "document.querySelector('.box-foot').innerText === 'The board is on its way.'", 5), f"{game}: no count to press before the board is there (#1346)", seen)
        for route in held:
            route.continue_()
        page.unroute(f"**/{game}/*/*")
        wait_until(page, "document.querySelector('.box-goal')?.checkVisibility()", 10)
        t.check(not page.evaluate(GOALS)["open"], f"{game}: and shut it stays")
        page.locator(".box-goal").focus()
        page.keyboard.press("Enter")
        t.check(page.evaluate(GOALS)["open"], f"{game}: Enter on it opens it")
        page.get_by_role("button", name="Menu").click()
        page.get_by_role("menuitemcheckbox", name="Medals and count").click()
        g = page.evaluate(GOALS)
        t.check(g["bar"] is None and not g["open"], f"{game}: the menu hides it all", g)
        t.done(page, f"{game}, Goals")
        for w, h in ((960, 600), (390, 844), (320, 568), (844, 390), (640, 360)):
            page = t.play(w, h, box=graded(game, "large", 7), has_touch=w < 900)
            g = page.evaluate(GOALS)
            t.check(g["open"] and not g["covers"] and not g["cut"], f"{game} at {w}x{h}: Goals is all in sight, and covers nothing of the board", g)
            page.locator(".box-goal").click()
            t.check(not page.evaluate(GOALS)["open"], f"{game} at {w}x{h}: and a tap shuts it")
            t.done(page, f"{game}, Goals at {w}x{h}")
        page = t.play(box={"game": game})
        g = page.evaluate(GOALS)
        t.check(g["bar"] is None and not g["open"], f"{game}: the boards that teach have no medals", g)
        t.done(page, f"{game}, no medals yet")
        if game == "pour":
            kept = {"jars": begun_jars, "pours": best - 1, "hints": 0, "past": []}
        else:
            kept = {"gone": way_out[:-1], "hints": 0, "past": []}
        page = t.play(1280, 800, box=graded(game, **kept))
        before = page.evaluate(GOALS)
        if game == "pour":
            begun(page, game)[1](0)
        else:  # one that is not in her way
            page.evaluate("[...document.querySelectorAll('.box-head-of')].find((b) => !b.hidden && b.ariaLabel.endsWith('Nothing in its way') && !b.ariaLabel.includes('the marked')).click()")
        after = page.evaluate(GOALS)
        t.check(before["on"] == 0 and after["on"] == 1 and after["lost"] == 1 and after["line"].startswith(f"{gold - best} {one}"), f"{game}: the move after which a medal is out of reach dims it", [before, after])
        t.check(told(page, "Now Gold."), f"{game}: and a screen reader hears it", state(page)["said"])
        for scheme, palette in (("dark", "gray"), ("light", "paper")):  # one medal dimmed, one marked, two plain
            page.evaluate("(id) => import('/fleet/palette.js').then((m) => void m.wear(document.documentElement, id))", palette)
            page.wait_for_timeout(300)
            t.check(page.evaluate(FAINT) == [] and page.evaluate(EDGES) == [], f"{game}, {scheme}: every word of Goals is 4.5:1 or more, and the count shows that it can be pressed", [page.evaluate(FAINT), page.evaluate(EDGES)])
        page.keyboard.press("u")
        t.check(page.evaluate(GOALS)["on"] == 0 and told(page, "Olympian is within reach again."), f"{game}: undo brings it back, aloud too", state(page)["said"])
        t.done(page, f"{game}, a medal lost")


def finishes(t):
    """The end says the medal and how far from perfect; Next board, Try again and Show me work from its first moment, and a tap skips it (#1314)."""
    for game, one in (("pour", "pour"), ("escape", "stream")):
        page = t.page()
        best = begun(page, game)[0]
        page.context.close()
        steps = [max(1, int(best / 10 + 0.5)), max(2, int(best / 4 + 0.5))]
        kept = "JSON.stringify((({ tally, boards }) => [tally, boards.middle])(JSON.parse(localStorage['klepsydra.box'])%s))" % ("" if game == "pour" else ".escape")
        ends = [(1, "Gold"), (steps[1], "Silver"), (steps[1] + 1, "Bronze")]
        for over, medal in ends:
            page = with_hints(t, game, over)
            page.evaluate("() => { window.__buzz = []; navigator.vibrate = (n) => window.__buzz.push(n); }")
            move = begun(page, game)[1]
            for i in range(best):
                move(i)
            if medal == "Silver":  # S a moment too soon: her own end is not taken from under the player
                page.keyboard.press("s")
            wait_until(page, "document.querySelector('.box-word')", 12)
            hinted = "the hint" if over == 1 else f"{over} hints"
            words = f"{medal}! {NUMBERS[over]} {one}{'s' if over > 1 else ''} from perfect, counting {hinted}."
            s, g = state(page), page.evaluate(GOALS)
            t.check(s["foot"].startswith(f"{words} Next board Try again Show me") and s["said"] == words, f"{game}, {over} over: {words}", [s["foot"], s["said"]])
            t.check(g["bar"] == f"{best + over} {one}s" and medal in g["name"] and page.evaluate("document.querySelector('.box-goal').dataset.medal") == medal.lower(), f"{game}, {over} over: and the bar says the same", g)
            t.check(page.evaluate(CENTERED) <= 1.5, f"{game}, {over} over: in the middle under the board", page.evaluate(CENTERED))
            won = page.evaluate(kept)
            if game == "escape" and medal == "Silver":  # the story unfolds under the row, and the row stays
                at = page.evaluate(PLACES)
                page.get_by_role("button", name="Story").click()
                page.wait_for_timeout(300)
                t.check(page.evaluate(PLACES) == at and page.evaluate("document.querySelector('#box-line').classList.contains('is-on')"), f"{game}, {over} over: the story unfolds, and no button moves", [at, page.evaluate(PLACES)])
            if game == "escape" and medal == "Silver":  # the others sent off by keys, one by one
                page.keyboard.press("ArrowUp")
                streams = "document.querySelectorAll('.box-head-of:not([hidden])').length"
                while left := page.evaluate(streams):
                    page.evaluate("[...document.querySelectorAll('.box-head-of')].find((b) => !b.hidden && b.ariaLabel.endsWith('Nothing in its way')).focus()")
                    page.keyboard.press("Enter")
                    if not wait_until(page, f"{streams} < {left}", 3):
                        break
                t.check(state(page)["focus"] == "Next board", "escape: the last stream gone, the keys are on Next board", state(page)["focus"])
                page.keyboard.press("u")
                wait_until(page, f"{streams} === 1", 3)
                page.get_by_role("button", name="Clear the board").focus()
                page.keyboard.press("g")
                t.check("Goals" in state(page)["focus"], "escape: while Goals has the strip, the count that shuts it has the keys", state(page)["focus"])
                page.evaluate("[...document.querySelectorAll('.box-head-of')].find((b) => !b.hidden).focus()")
                page.keyboard.press("Enter")
                wait_until(page, f"{streams} === 0", 3)
                page.keyboard.press("g")
                t.check(state(page)["focus"] == "Next board" and state(page)["foot"].startswith(words), "escape: and so they are if the button that had them is spent by then", state(page)["focus"])
                won = page.evaluate(kept)
            if medal == "Gold":  # Try again at the first moment of the show, then ten taps as fast as they go
                page.get_by_role("button", name="Try again").click()
                t.check(page.evaluate("!document.querySelector('.box-word')") and page.evaluate(GOALS)["bar"] == f"0 {one}s", f"{game}: Try again opens the same board from its start", page.evaluate(GOALS)["bar"])
                n = 5 if game == "pour" else min(10, best - 1)
                for i in range(n):
                    move(i)
                g = page.evaluate(GOALS)
                t.check(g["bar"] == f"{n} {one}s", f"{game}: right after it no tap is lost", g["bar"])
                tally = page.evaluate(f"JSON.parse({kept})[0]")
                t.check(tally == json.loads(won)[0] and page.evaluate(f"JSON.parse({kept})[1].won") == best + over, f"{game}: and the solve that was won is kept", tally)
            elif medal == "Silver":  # Show me: a shortest way, and then the player's own end again
                page.get_by_role("button", name="Show me").click()
                t.check(wait_until(page, f"document.querySelector('.box-foot').innerText.includes('1 of {best}')", 5), f"{game}: Show me plays a shortest way", state(page)["foot"])
                page.get_by_role("button", name="Stop").click()
                t.check(state(page)["foot"].startswith(words) and page.evaluate(kept) == won, f"{game}: Stop ends it, and the solve is as it was", state(page)["foot"])
                t.check(wait_until(page, "!document.querySelector('.box-guest:not(.is-served)')", 2), f"{game}: and the picture is the solved board again, where everyone has their drink", state(page)["served"])
                page.keyboard.press("s")
                wait_until(page, f"document.querySelector('.box-foot').innerText.includes('2 of {best}')", 8)
                page.set_viewport_size({"width": 844, "height": 390})  # a phone turned goes on with it
                t.check(wait_until(page, f"document.querySelector('.box-foot').innerText.includes('3 of {best}')", 8), f"{game}: another size does not end it", state(page)["foot"])
                t.check(state(page)["served"] == 0, f"{game}: and the picture is the shown board's still, where nobody has their drink yet", state(page)["served"])
                page.set_viewport_size({"width": 1280, "height": 800})
                page.keyboard.press("Escape")
                t.check(state(page)["open"] and state(page)["foot"].startswith(words), f"{game}: S plays it too, and Escape ends it", state(page)["foot"])
                page.keyboard.press("s")
                wait_until(page, f"document.querySelector('.box-foot').innerText.includes('1 of {best}')", 8)
                page.keyboard.press("u")
                t.check(state(page)["foot"].startswith(words) and page.evaluate(kept) == won, f"{game}: undo ends it, and takes back none of the player's own moves", state(page)["foot"])
                page.get_by_role("button", name="Show me").click()
                wait_until(page, f"document.querySelector('.box-foot').innerText.includes('1 of {best}')", 5)
                t.check(wait_until(page, "document.querySelector('.box-word')", 40) and page.evaluate(kept) == won, f"{game}: to its end, and the solve is there again", state(page)["foot"])
                t.check(told(page, f"That was a shortest way: {best} {one}s."), f"{game}: and it is said", state(page)["said"])
                page.keyboard.press("g")
                page.keyboard.press("g")
                t.check(state(page)["focus"] == "Next board" and state(page)["foot"].startswith(words), f"{game}: Goals opened and shut gives Next board its keys back", state(page)["focus"])
                page.get_by_role("button", name="Try again").focus()
                page.keyboard.press("g")
                page.keyboard.press("g")
                t.check(state(page)["focus"] == "Try again", f"{game}: and Try again too, if that had them", state(page)["focus"])
            else:  # a tap skips it
                page.wait_for_timeout(450)  # so soon after the last move a tap is still that move's
                wait_until(page, "window.__buzz.length", 5)  # at the medal's landing, by the picture's clock
                t.check(page.evaluate("window.__buzz") == [35], f"{game}: the drum is felt once, where a device can", page.evaluate("window.__buzz"))
                page.mouse.click(5, 790)
                going = page.evaluate("document.getElementById('box').getAnimations({ subtree: true }).filter((a) => a.playState === 'running' && a.effect.getComputedTiming().duration > 300).length")
                page.wait_for_timeout(100)
                before = page.evaluate("window.__frames")
                page.wait_for_timeout(400)
                t.check(going == 0 and page.evaluate("window.__frames") - before <= 2, f"{game}: a tap brings the last picture at once", [going, page.evaluate("window.__frames") - before])
                t.check(state(page)["foot"].startswith(words), f"{game}: and the words stay", state(page)["foot"])
                if game == "escape":  # a board with no stream left has nothing for the keys to go to
                    page.get_by_role("button", name="Clear the board").click()
                    wait_until(page, "!document.querySelector('.box-head-of:not([hidden])')", 5)
                    page.keyboard.press("g")
                    page.keyboard.press("g")
                    s = state(page)
                    t.check(s["focus"] == "Next board" and s["foot"].startswith(words), "escape: on a cleared board Goals gives the end back, and Next board its keys", s)
                    page.keyboard.press("Escape")
                    page.locator(POOL).click()
                    t.check(wait_until(page, "document.getElementById('box').open", 5) and state(page)["focus"] == "Next board", "escape: and so does the box, shut and opened again", state(page)["focus"])
                    page.keyboard.press("g")
                    page.keyboard.press("r")
                    t.check("the marked stream" in state(page)["focus"], "escape: Restart under Goals gives the keys to the marked stream", state(page)["focus"])
                    page.keyboard.press("u")
                    wait_until(page, "document.querySelector('.box-word')", 5)
                    page.keyboard.press("g")
                    page.keyboard.press("g")
                    page.locator(".box-goal").focus()
                    page.keyboard.press("Enter")
                    page.keyboard.press("Enter")
                    t.check("Goals" in state(page)["focus"] and state(page)["foot"].startswith(words), "escape: who goes to the count keeps the keys there when Goals is shut", state(page)["focus"])
            if medal == "Bronze" and game == "pour":  # held, the Enter that opens the next board does nothing on it
                page.get_by_role("button", name="Next board").focus()
                page.keyboard.down("Enter")
                wait_until(page, "!document.querySelector('.box-word') && document.activeElement.matches('.box-jar')", 5)
                for _ in range(3):  # an odd number: each would pick the jar or put it down
                    page.keyboard.down("Enter")
                page.wait_for_timeout(400)
                t.check(page.locator(".box-jar[aria-pressed='true']").count() == 0, "pour: an Enter still held picks no jar of the next board")
                page.keyboard.up("Enter")
                page.keyboard.press("Enter")
                t.check(page.locator(".box-jar[aria-pressed='true']").count() == 1, "pour: and let go and pressed again it picks one")
                page.keyboard.up("Enter")
            elif medal != "Gold":
                page.get_by_role("button", name="Next board").click()
            t.check(medal == "Gold" or wait_until(page, "!document.querySelector('.box-word')", 5), f"{game}, {medal}: and the next board comes")
            t.done(page, f"{game}, {medal}")
        for name, context, motion in (("reduced motion", {"reduced_motion": "reduce"}, True), ("Motion off", {}, False)):
            page = t.play(box={**graded(game), "motion": motion}, **context)
            page.evaluate("() => { window.__buzz = []; navigator.vibrate = (n) => window.__buzz.push(n); }")
            best, move = begun(page, game)
            for i in range(best):
                move(i)
            t.check(wait_until(page, "document.querySelector('.box-word')", 3) and state(page)["foot"].startswith(PERFECT) and "Try again" not in state(page)["foot"], f"{game}, {name}: the medal at once, and nothing to try again", state(page)["foot"])
            page.wait_for_timeout(100)
            one_, two = "document.querySelector('.box-play > canvas').toDataURL()", "document.getElementById('box').getAnimations({ subtree: true }).filter((a) => a.playState === 'running' && a.effect.getComputedTiming().duration > 50).length"
            first = page.evaluate(one_)
            page.wait_for_timeout(700)
            t.check(page.evaluate(one_) == first and page.evaluate(two) == 0 and page.evaluate("window.__buzz") == [], f"{game}, {name}: it is the last picture, and nothing moves or buzzes", [page.evaluate(two), page.evaluate("window.__buzz")])
            t.done(page, f"{game}, {name}")


def tight_ends(t):
    """An end with every button there is, the words at their longest and someone waiting: all of it on the smallest screens, and Goals before it (#1314)."""
    t.fleet(2)
    cut = "[...document.querySelectorAll('#box button')].filter((e) => e.checkVisibility() && !e.matches('.box-jar, .box-head-of') && (e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > innerWidth + 1)).map((e) => e.textContent)"
    first = t.page()
    _, go = order(first, "large", 7)
    jars = first.evaluate("fetch('/pour/large/7').then((r) => r.json()).then((b) => b.jars)")
    fewest = len(way(first, "large", 7))
    first.context.close()
    full = [[c] * 4 for c in sorted({c for j in jars for c in j})]
    ends = {"pour": {"jars": full + [[]] * (len(jars) - len(full)), "pours": fewest, "hints": 7, "past": []}, "escape": {"gone": go, "hints": 7, "past": []}}  # "Seven" is the widest word
    fit = FIT.replace("filter((b) => b.checkVisibility())", "filter((b) => b.checkVisibility() && !b.matches('.box-head-of'))")
    t.fleet(0)
    for game, kept in ends.items():  # a count of two digits moves nothing
        high = []
        for own in ({}, {**kept, "hints": 17, **({"jars": jars, "pours": 9} if game == "pour" else {"gone": []})}):
            page = t.play(320, 568, box=graded(game, "large", 7, **own), has_touch=True)
            high.append(page.evaluate("document.querySelector('.box-stage').getBoundingClientRect().height"))
            t.done(page, f"{game} at 320x568")
        t.check(high[0] == high[1], f"{game} at 320x568: a longer count takes no row of its own", high)
    t.fleet(2)
    for game, kept in ends.items():
        phones = ((320, 568), (360, 640), (568, 320), (640, 360), (667, 375), (740, 360), (844, 390), (932, 430))
        for (step, own), (sizes, touch) in itertools.product((("Goals", {}), ("the end", kept)), ((phones, True), (((701, 900), (960, 600)), False))):
            page = t.play(*sizes[0], box=graded(game, "large", 7, **own), has_touch=touch)
            if step == "the end":
                page.evaluate("document.querySelector('.box-counting').textContent = ', counting the hint'")  # wider than "7 hints"
            for w, h in sizes:
                page.set_viewport_size({"width": w, "height": h})
                page.wait_for_timeout(200)
                got = page.evaluate(fit if game == "pour" else fit.replace("'.box-jar'", "'.box-bed'"))
                g, words = page.evaluate(GOALS), page.evaluate(cut)
                t.check(not got["out"] and not got["meet"] and not got["covered"] and got["scroll"] <= 0 and not words, f"{game} at {w}x{h}, {step}: all in its place, and no word cut", [got, words])
                t.check(g["open"] and not g["cut"] and not g["covers"] if step == "Goals" else page.evaluate(CENTERED) <= 1, f"{game} at {w}x{h}, {step}: {'whole, and clear of the board' if step == 'Goals' else 'in the middle under the board'}", g if step == "Goals" else page.evaluate(CENTERED))
            t.done(page, f"{game}, {step}")


# The words on screen under 4.5:1, by WCAG 2's formula; colors through a canvas, which reads every notation.
FAINT = """() => {
  const g = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
  const over = (colors) => { g.clearRect(0, 0, 1, 1); for (const c of colors) { g.fillStyle = c; g.fillRect(0, 0, 1, 1); } return [...g.getImageData(0, 0, 1, 1).data].slice(0, 3); };
  const light = (rgb) => rgb.map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
  const box = document.getElementById('box'), faint = [];
  for (const e of box.querySelectorAll('.box-which, .box-goal, .box-games span, .box-games strong, .box-word, .box-far, .box-mark strong, .box-mark span, .box-tab, .box-act, .box-go, .box-name, .box-say, .box-acts button')) {
    if (!e.checkVisibility() || !e.textContent || e.getAttribute('aria-disabled') === 'true') continue;
    const grounds = [];
    for (let up = e; up && up !== box.parentElement; up = up.parentElement) grounds.unshift(getComputedStyle(up).backgroundColor);
    const [a, b] = [light(over([...grounds, getComputedStyle(e).color])), light(over(grounds))];
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < 4.5) faint.push([e.textContent, ratio.toFixed(2)]);
  }
  return faint;
}"""


# Buttons of the box whose shape shows at less than 3:1 on what is round them: by their edge, or by their ground (WCAG 1.4.11).
EDGES = FAINT.split("  const box =")[0] + """  const box = document.getElementById('box'), faint = [];
  const ratio = (a, b) => { const [x, y] = [light(a), light(b)]; return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  for (const e of box.querySelectorAll('.box-act, .box-go, .box-asked, .box-goal')) {
    if (!e.checkVisibility() || e.getAttribute('aria-disabled') === 'true') continue;
    const round = [];
    for (let up = e.parentElement; up && up !== box.parentElement; up = up.parentElement) round.unshift(getComputedStyle(up).backgroundColor);
    const s = getComputedStyle(e), ground = over(round), best = Math.max(parseFloat(s.borderTopWidth) >= 1 ? ratio(over([...round, s.borderTopColor]), ground) : 0, ratio(over([...round, s.backgroundColor]), ground));
    if (best < 3) faint.push([e.textContent, best.toFixed(2)]);
  }
  return faint;
}"""


def in_the_app(t):
    """In the app the boards come by command, "?" lists the keys of the game on screen alone, and a wall's key does nothing behind it."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(wall_suite.Quiet, directory=str(phone.ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    lesson = {"jars": [[0, 0, 1, 1], [1, 1, 0, 0], []], "length": 3}
    bed = {"side": 5, "streams": [[12, 17, 16], [8, 7, 6, 5], [20, 21, 22]], "marked": 0, "chain": 1, "first": 1}
    answers = f"window.__answers = {{ pour_board: () => ({json.dumps(lesson)}), pour_answer: () => [[0, 2], [1, 0], [2, 1]], escape_board: () => ({json.dumps(bed)}) }};"
    for scheme in ("dark", "light"):
        page = wall_suite.open_app(wall_suite.Wall(t.browser, server.server_address[1]), 1920, 1080, scheme=scheme, init=answers)
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        wait_until(page, "[...document.querySelectorAll('.still-pool')].find((p) => p.checkVisibility())?.checkVisibility()", 5)
        page.locator(POOL).click()
        wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
        t.check(page.evaluate("window.__calls.find(([c]) => c === 'pour_board')")[1] == {"size": "lesson", "number": 0}, "the app is asked for the first lesson")
        page.keyboard.press("?")
        page.wait_for_timeout(200)
        sheet = page.evaluate("[document.getElementById('keys-sheet').open, ...[...document.querySelectorAll('#keys-sheet h3')].map((h) => h.textContent)]")
        t.check(sheet == [True, "Pour on screen now"], "the list of keys is Pour's alone", sheet)
        page.keyboard.press("?")
        page.wait_for_timeout(100)
        t.check(state(page)["open"] and not page.evaluate("document.getElementById('keys-sheet').open"), "it closes, and the box stays")
        page.keyboard.press("a")
        page.keyboard.press("t")
        t.check(state(page)["open"] and page.evaluate("[...document.querySelectorAll('.still-pool')].find((p) => p.checkVisibility())?.checkVisibility()"), "the wall's own keys do nothing behind it")
        page.keyboard.press("h")
        wait_until(page, "document.querySelector('.box-foot').innerText", 5)
        t.check(page.evaluate("window.__calls.find(([c]) => c === 'pour_answer')")[1] == {"jars": "0011-1100-"}, "a hint asks with the jars as they stand")
        faint = page.evaluate(FAINT)
        t.check(faint == [], f"{scheme}: every word of the box is 4.5:1 or more on its ground", faint)
        edges = page.evaluate(EDGES)
        t.check(edges == [], f"{scheme}: every button of the box shows that it is one, at 3:1 or more", edges)
        solve(page, [[0, 2], [1, 0], [2, 1]])
        wait_until(page, "document.querySelector('.box-foot .box-go')", 8)
        page.locator(".box-foot .box-go").hover()
        faint = page.evaluate(FAINT)
        t.check(faint == [], f"{scheme}: and so is the way on under a pointer", faint)
        if SHOT:
            page.screenshot(path=f"{SHOT}-{scheme}.png")
        page.locator(".box-which").click()
        faint = page.evaluate(FAINT)
        t.check(faint == [], f"{scheme}: and the list of games", faint)
        page.get_by_role("menuitemradio", name="Escape").click()
        wait_until(page, "document.querySelector('.box-head-of')", 5)
        t.check(page.evaluate("window.__calls.find(([c]) => c === 'escape_board')")[1] == {"size": "lesson", "number": 0}, "the app is asked for Escape's first lesson too")
        page.keyboard.press("?")
        page.wait_for_timeout(200)
        sheet = page.evaluate("[...document.querySelectorAll('#keys-sheet :is(h3, dd, li, .keys-row)')].map((h) => h.textContent).join(' ')")
        t.check(sheet.startswith("Escape on screen now") and "the stream beside" in sheet and "jar" not in sheet, "the list of keys is Escape's alone", sheet[:200])
        page.keyboard.press("?")
        free = page.evaluate("(() => { const r = [...document.querySelectorAll('.box-head-of')].find((b) => b.ariaLabel.endsWith('Nothing in its way')).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        picture = "document.querySelector('.box-play > canvas').toDataURL()"
        page.evaluate("document.activeElement.blur()")
        page.wait_for_timeout(300)
        clear = page.evaluate(picture)
        page.mouse.move(*free)
        page.mouse.down()
        page.wait_for_timeout(200)
        held = page.evaluate(picture)
        page.keyboard.press("?")
        page.mouse.up()
        page.wait_for_timeout(200)
        t.check(held != clear and page.evaluate(picture) == clear, "its way out goes as the list comes")
        t.check(page.evaluate("document.getElementById('keys-sheet').open") and streams(page)["left"] == 3, "a press held as the list comes sends nothing behind it", streams(page)["left"])
        page.keyboard.press("?")
        page.evaluate("document.querySelector('[data-first]').focus()")
        page.keyboard.press("Enter")  # the marked one: something is in its way
        page.keyboard.press("h")
        for _ in range(2):
            page.evaluate("[...document.querySelectorAll('.box-head-of')].find((b) => !b.hidden && b.ariaLabel.endsWith('Nothing in its way') && !b.ariaLabel.includes('row 5')).click()")
        wait_until(page, "document.querySelector('.box-foot .box-go')", 8)
        for fold in ("medal", "story"):
            if fold == "story":
                page.get_by_role("button", name="Story").click()
            page.locator(".box-foot .box-go").hover()
            page.wait_for_timeout(600)
            faint = page.evaluate(FAINT)
            t.check(faint == [], f"{scheme}: every word of Escape too, with the {fold}", faint)
            edges = page.evaluate(EDGES)
            t.check(edges == [], f"{scheme}: and every button of it", edges)
        if SHOT:
            page.screenshot(path=f"{SHOT}-escape-{scheme}.png")
        page.close()
    server.shutdown()


CASES = [first_time, first_three, close_alone, fast_hands, two_rows, true_liquids, both_pools, menus, keys_only, lost_board, someone_asks, every_size, no_motion, day_board, quick_changes, nothing_lost, late_boards, bad_days, in_the_app, escape_board, escape_no_peek, escape_mouse, escape_keys, escape_touch, escape_first, escape_sizes, asked_sounds, loudness, medals, finishes, tight_ends, calendar_days, calendar_kept, calendar_before, calendar_clock, calendar_sizes, calendar_finish, finish_cut, finish_lent, finish_two, calendar_year, finish_sizes, finish_light]


def main() -> int:
    only = browser_suite.chosen([case.__name__ for case in CASES], sys.argv[1:], browser_suite.times("games"))
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("KLEPSYDRA_CHROME") or None)
        run = Table(browser, pathlib.Path(tmp))
        try:
            browser_suite.run_cases(run, {case.__name__: functools.partial(case, run) for case in CASES if case.__name__ in only}, before=run.calm)
        finally:
            run.server.kill()
        browser.close()
    return browser_suite.verdict(run.passed, run.failed)


if __name__ == "__main__":
    browser_suite.boxed()
    sys.exit(main())
