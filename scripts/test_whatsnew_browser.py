"""What's new in a real browser (#950): the bar's icon and the side drawer it
opens (#1072), in the app (against the wall suite's stubbed runtime) and on the
phone (against the real phone wall server).

The icon is always in the bar; its dot shows only for what came in since the
last look, moves nothing, and opens nothing by itself. The drawer names what came in, keeps it
marked while it is read, says when it was looked at, opens a pull request
through the app, and gives the focus back. Off in Settings, the dot goes and
the list stays reachable. The phone reads the same list and writes nothing back.

    uv run -q --no-project --with playwright python -I scripts/test_whatsnew_browser.py [CASE...]

Set $KLEPSYDRA_WHATSNEW_SHOT to a path stem for a screenshot of each surface
in both schemes. Needs what test_wall_browser.py needs, and cargo for the phone.
"""

import functools
import http.server
import json
import os
import pathlib
import sys
import tempfile
import threading
import time

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import browser_suite  # noqa: E402
import test_phone_browser as phone_suite  # noqa: E402
import test_wall_browser as wall_suite  # noqa: E402
from test_wall_browser import open_app  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
VIEW = json.loads((ROOT / "scripts/fixtures/whatsnew-demo.json").read_text())
FRESH = [c for c in VIEW["changes"] if c["new"]]
SEEN = {**VIEW, "new": 0, "changes": [{**c, "new": False} for c in VIEW["changes"]]}
OLDER = {**VIEW, "held": {"app": 1, "fleet": 1}, "new": 14, "changes": VIEW["changes"][3:]}
NEWER = {**VIEW, "new": 3, "changes": [{**c, "new": i < 3} for i, c in enumerate(VIEW["changes"])]}
SHOT = os.environ.get("KLEPSYDRA_WHATSNEW_SHOT")
BACKLOG = {"observed_at": 1, "age_minutes": 0, "stale": False, "repos": 14, "red": [], "dependabot": 0, "unread": 0,
           "backlog": {"issues": 112, "prs": 14, "queue": 33, "yours": 11, "unread": 0, "complete": True,
                       "changes": {"issues": -1, "prs": 2, "queue": 0, "yours": -3, "window_s": 86460}, "repos": []}}  # fmt: skip

STATE = """() => {
  const served = document.documentElement.classList.contains('served');
  const b = document.getElementById(served ? 'whatsnew-mark' : 'whatsnew-open'), s = document.getElementById('whatsnew');
  const lines = (sel) => [...s.querySelectorAll(sel)].map((e) => e.textContent.replace(/\\s+/g, ' ').trim());
  return {
    mark: served ? !b.hidden && b.checkVisibility() : b.querySelector('.bi-dot').checkVisibility(), icon: b.checkVisibility(), name: b.getAttribute('aria-label'),
    open: s.open, mode: s.dataset.mode ?? null, sum: s.querySelector('.side-line').textContent,
    fresh: lines('.wn-run .wn-line'), past: s.querySelectorAll('.wn-bed .wn-row').length, days: lines('summary'),
    openDays: s.querySelectorAll('details[open]').length, left: lines('.wn-left'), note: s.querySelector('.wn-note').textContent,
    focus: document.activeElement.id || document.activeElement.className || document.activeElement.tagName,
    bar: document.querySelector('.bar').getBoundingClientRect().height,
    wide: Math.max(document.documentElement.scrollWidth - innerWidth, s.querySelector('.side-body').scrollWidth - s.querySelector('.side-body').clientWidth),
  };
}"""

# The least contrast of any words in the sheet and the mark against what they stand on.
CONTRAST = """() => {
  const c = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const rgb = (css, on = [0, 0, 0]) => {
    c.fillStyle = `rgb(${on})`; c.fillRect(0, 0, 1, 1); c.fillStyle = css; c.fillRect(0, 0, 1, 1);
    return [...c.getImageData(0, 0, 1, 1).data].slice(0, 3);
  };
  const light = (p) => p.map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((a, v, i) => a + v * [0.2126, 0.7152, 0.0722][i], 0);
  const ground = (el) => {
    const up = [];
    for (let e = el; e; e = e.parentElement) up.unshift(getComputedStyle(e).backgroundColor);
    return up.reduce((on, css) => rgb(css, on), [0, 0, 0]);
  };
  const ratios = [];
  for (const el of document.querySelectorAll('#whatsnew *, #whatsnew-mark *')) {
    if (![...el.childNodes].some((n) => n.nodeType === 3 && n.data.trim()) || !el.checkVisibility()) continue;
    const on = ground(el), ink = rgb(getComputedStyle(el).color, on);
    const [a, b] = [light(on), light(ink)].sort((x, y) => y - x);
    ratios.push([Math.round(((a + 0.05) / (b + 0.05)) * 100) / 100, el.className || el.tagName]);
  }
  return ratios.sort((x, y) => x[0] - y[0])[0];
}"""

CALLS = "(name) => window.__calls.filter(([c]) => c === name).map(([, a]) => a)"


def view(page, v):
    page.evaluate("(v) => window.__whatsnew.onmessage(v)", v)
    page.wait_for_timeout(60)


def opened(page):
    """Click the icon and wait out the drawer's slide."""
    page.click("#whatsnew-open")
    page.wait_for_function("document.querySelector('#whatsnew .wn-body').childElementCount > 0")
    page.wait_for_timeout(320)
    return page.evaluate(STATE)


def mark_shows_only_what_is_new(wall):
    page = open_app(wall, 1920, 1000)
    got = page.evaluate(STATE)
    wall.check(got["icon"] and not got["mark"] and got["name"] == "What's new", "no list: the icon, and no dot", got)
    for v, shows, what in (
        (SEEN, False, "nothing new: no dot"),
        (VIEW, True, "something new: the dot"),
        ({**VIEW, "mark": False}, False, "off in Settings: no dot"),
        ({**SEEN, "first": True}, True, "before a first look: the dot"),
        (None, False, "the list gone: no dot"),
        (VIEW, True, "and back"),
    ):
        view(page, v)
        got = page.evaluate(STATE)
        wall.check(got["icon"] and got["mark"] == shows and (got["name"] != "What's new") == shows and not got["open"], f"{what}, said in its name too, and nothing opens by itself", got)
    said = "What's new: 17 changes since you last looked, made by "
    wall.check(got["name"].startswith(said) and page.get_attribute("#whatsnew-open", "data-tip") == got["name"], "its name and its tip say how many, and who made them", got["name"])
    was = got["name"]
    page.evaluate("window.__theme.onmessage('professions')")
    page.wait_for_function("document.documentElement.dataset.theme === 'professions'")
    got = page.evaluate(STATE)["name"]
    wall.check(got.startswith(said) and got != was, "the names follow the character set", got)
    page.close()


def the_dot_moves_nothing(wall):
    """The icon is there at every width, news or none, and its dot takes no room (what the icon costs: the wall suite's work_icon_costs_no_row)."""
    at = "[...document.querySelectorAll('.bar button')].filter((b) => b.checkVisibility()).map((b) => { const r = b.getBoundingClientRect(); return [b.id, r.x, r.y, r.width]; })"
    for width in (1920, 1300, 1100, 945, 420):
        page = open_app(wall, width, 1000)
        page.evaluate("(v) => window.__ci.onmessage(v)", BACKLOG)
        page.wait_for_timeout(100)
        icon, before = page.evaluate(STATE)["icon"], page.evaluate(at)
        view(page, VIEW)
        got = page.evaluate(STATE)
        wall.check(icon and got["mark"] and page.evaluate(at) == before and got["wide"] <= 0, f"at {width} px the icon stands in the bar and its dot moves nothing", [icon, got["mark"], got["wide"]])
        page.close()


def drawer_opens_reads_and_closes(wall):
    page = open_app(wall, 1920, 1000)
    view(page, VIEW)
    got = opened(page)
    wall.check(got["mode"] == "docked" and got["focus"] == "whatsnew-title", "the click opens the drawer beside the wall, the focus on its title", got["focus"])
    wall.check(got["sum"].startswith("17 changes came in since you last looked, made by "), "one line first", got["sum"])
    wall.check(got["fresh"] == [c["line"] for c in FRESH], "a line a pull request, newest first", got["fresh"][:3])
    wall.check(got["openDays"] == 0 and len(got["days"]) > 1, "past days stay folded under it", got["days"])
    looks = page.evaluate(CALLS, "whatsnew_seen")
    wall.check(looks == [{"held": VIEW["held"]}], "opening it is the look, of what it held", looks)
    river = page.evaluate("[...document.querySelectorAll('.wn-river path.bed')].length")
    wall.check(river == len(FRESH) + 1, "the river runs through every face", river)
    # The app's answer to the look: what is on show stays marked while it is read.
    view(page, SEEN)
    got = page.evaluate(STATE)
    wall.check(len(got["fresh"]) == 17 and not got["mark"], "read, the dot goes and the drawer keeps what was new", [len(got["fresh"]), got["mark"]])
    page.keyboard.press("Escape")
    page.wait_for_timeout(350)
    got = page.evaluate(STATE)
    wall.check(not got["open"] and got["focus"] == "whatsnew-open", "Escape closes it, and its icon has the focus", got["focus"])
    # Opened again from the keyboard with something newer, over the page of a narrow window, then shut by a click beside it.
    page.set_viewport_size({"width": 945, "height": 1000})
    view(page, VIEW)
    page.focus("#whatsnew-open")
    page.keyboard.press("Enter")
    page.wait_for_timeout(350)
    wall.check(page.evaluate(STATE)["mode"] == "modal", "Enter opens it too, over the page where that is narrow", None)
    page.mouse.click(150, 500)
    page.wait_for_timeout(350)
    wall.check(not page.evaluate(STATE)["open"], "a click beside it closes it", None)
    page.close()


def left_open_it_keeps_up_and_waits(wall):
    """A drawer beside the wall may stand there all day: what comes in joins the list, Settings leaves it as it was, and one that opens with the page is no look."""
    page = open_app(wall, 1920, 1000)
    view(page, OLDER)
    opened(page)
    page.evaluate("document.querySelector('#whatsnew .side-body').scrollTop = 200")
    at = """() => { const head = document.querySelector('#whatsnew .side-head').getBoundingClientRect().bottom, row = [...document.querySelectorAll('#whatsnew .wn-row')].find((r) => r.getBoundingClientRect().top >= head);
      return [row.dataset.key, Math.round(row.getBoundingClientRect().top)]; }"""
    was = page.evaluate(at)
    view(page, NEWER)
    got = page.evaluate(STATE)
    now = page.evaluate(at)
    wall.check(got["fresh"] == [c["line"] for c in FRESH] and got["mark"], "what comes in while it is open joins the list, which loses nothing", [len(got["fresh"]), got["mark"]])
    wall.check(now[0] == was[0] and abs(now[1] - was[1]) <= 1, "and the row being read stays where it was", [was, now])
    view(page, SEEN)
    page.click("#settings-open")
    page.wait_for_timeout(100)
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    got = page.evaluate(STATE)
    wall.check(got["open"] and len(got["fresh"]) == 17, "back from Settings it is as it was", [got["open"], len(got["fresh"])])
    looks = page.evaluate(CALLS, "whatsnew_seen")
    page.click("#whatsnew .side-close")
    page.wait_for_timeout(100)
    now = page.evaluate(CALLS, "whatsnew_seen")
    wall.check(looks == [{"held": OLDER["held"]}] and now == [*looks, {"held": VIEW["held"]}], "closing it is the look of what came in meanwhile", [looks, now])
    page.close()
    page = open_app(wall, 1920, 1000, init="localStorage.setItem('klepsydra.whatsnew.view', 'docked');")
    was = page.evaluate(STATE)
    view(page, VIEW)
    got = page.evaluate(STATE)
    looks = page.evaluate(CALLS, "whatsnew_seen")
    wall.check(was["open"] and len(got["fresh"]) == 17 and got["mark"] and looks == [], "left open, it opens with the page, fills as the list comes, and that is no look", [was["open"], len(got["fresh"]), looks])
    page.close()


def it_arrives_once(wall):
    """The river plays in as the drawer opens, and nothing after that empties a list being read: full screen, back, a narrower window, Settings."""
    page = open_app(wall, 1500, 1000)
    view(page, VIEW)
    page.click("#whatsnew-open")
    arrives = page.evaluate("document.querySelector('.wn-body').classList.contains('wn-arrive')")
    page.wait_for_timeout(2600)
    flows = page.evaluate("document.querySelector('.wn-body').getAnimations({ subtree: true }).length")
    wall.check(arrives and flows > 0, "it plays in as it opens, and the river flows on for a while", [arrives, flows])
    once = page.evaluate("""() => { const b = document.querySelector('.wn-body'), was = b.classList.contains('wn-arrive'); document.querySelector('#whatsnew .side-expand').click(); return [was, b.classList.contains('wn-arrive')]; }""")
    page.keyboard.press("Escape")
    wall.check(once == [True, False], "another mode ends it there and then", once)
    # The least any row shows in the half second after each step.
    least = """() => new Promise((done) => { let least = 1; const until = performance.now() + 500;
      const look = () => { const rows = [...document.querySelectorAll('.wn-run .wn-row')]; if (rows.length) least = Math.min(least, ...rows.map((r) => Number(getComputedStyle(r).opacity)));
        performance.now() < until ? requestAnimationFrame(look) : done(least); }; look(); })"""

    def back_from_settings():
        page.click("#settings-open")
        page.wait_for_timeout(150)
        page.keyboard.press("Escape")

    for what, step in (
        ("full screen", lambda: browser_suite.expand(page, "whatsnew")),
        ("Escape from it", lambda: page.keyboard.press("Escape")),
        ("a narrower window", lambda: page.set_viewport_size({"width": 1000, "height": 1000})),
        ("and a wide one", lambda: page.set_viewport_size({"width": 1500, "height": 1000})),
        ("Settings and back", back_from_settings),
    ):
        step()
        shown = page.evaluate(least)
        got = page.evaluate(STATE)
        wall.check(got["open"] and len(got["fresh"]) == 17 and shown == 1, f"{what}: every row stays in sight", [got["open"], got["mode"], shown])
    # Settings gives the drawer back where it was scrolled to; opened anew it starts at the top.
    scrolled = "document.querySelector('#whatsnew .side-body').scrollTop"
    page.evaluate(f"{scrolled} = 300")
    back_from_settings()
    page.wait_for_timeout(200)
    kept = page.evaluate(scrolled)
    for _ in range(2):
        page.click("#whatsnew-open")
        page.wait_for_timeout(200)
    wall.check([kept, page.evaluate(scrolled)] == [300, 0], "back from Settings it is scrolled as it was, and opened anew it starts at the top", [kept, page.evaluate(scrolled)])
    page.close()


def its_place_is_its_own(wall):
    """Each day may fold its own dependency updates into one row: the reader's is the one that stays. What still waits is said as it changes. Full screen on both sides of 1200 px plays nothing again."""
    page = open_app(wall, 1500, 600)
    view(page, {**SEEN, "changes": [{**c, "deps": True} for c in SEEN["changes"]]})
    opened(page)
    page.evaluate("for (const d of document.querySelectorAll('.wn-day')) d.open = true")
    top = """(i) => { const b = document.querySelector('#whatsnew .side-body'), rows = [...document.querySelectorAll('.wn-row')];
      if (i !== null) b.scrollTop += rows[i].getBoundingClientRect().top - b.querySelector('.side-head').getBoundingClientRect().bottom - 2;
      return [rows.length, rows.filter((r) => r.dataset.key === 'deps').length, Math.round(b.scrollTop)]; }"""
    was = page.evaluate(top, 2)
    page.click("#settings-open")
    page.wait_for_timeout(100)
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    now = page.evaluate(top, None)
    wall.check(was[1] > 3 and was[2] > 50 and now == was, "among days of dependency updates the one being read stays", [was, now])
    view(page, {**SEEN, "waiting": {"app": 3, "fleet": 0}})
    left = page.evaluate(STATE)["left"]
    wall.check(left == ["3 more changes arrive with the next app build."], "what waits for the next build is said once it does", left)
    page.close()
    page = open_app(wall, 1500, 1000, init="localStorage.setItem('klepsydra.whatsnew.view', 'full');")
    view(page, VIEW)
    # Read as the drawer is shown again, once all that ran with it is done.
    before = page.evaluate("""() => { const d = document.getElementById('whatsnew'), plays = () => [d.dataset.mode, document.querySelector('.wn-body').classList.contains('wn-arrive')], show = d.showModal;
      d.showModal = function () { show.call(d); queueMicrotask(() => (window.__shown = plays())); }; return plays(); }""")
    page.set_viewport_size({"width": 1000, "height": 1000})
    page.wait_for_function("window.__shown")
    got = [before, page.evaluate("window.__shown")]
    wall.check(got == [["full", True], ["full", False]], "full on both sides of 1200 px it arrives once", got)
    page.close()


def an_open_drawer_follows(wall):
    """What an open drawer shows follows the character set, the date and what lands meanwhile, and the reader keeps the days they unfolded and the focus."""
    faces = "[...document.querySelectorAll('#whatsnew .wn-row img')].map((i) => i.getAttribute('src'))"
    page = open_app(wall, 1500, 1000, theme="kourai")
    view(page, OLDER)
    opened(page)
    page.click(".wn-day >> nth=1 >> summary")
    page.click(".wn-day >> nth=2 >> summary")
    page.focus(".wn-day >> nth=2 >> summary")
    focused = "() => { const a = document.activeElement; return [a.tagName, a.closest('.wn-day')?.dataset.key ?? null, a.getAttribute('href')]; }"
    unfolded = "[...document.querySelectorAll('.wn-day[open]')].map((d) => d.dataset.key)"
    days, had = page.evaluate(unfolded), page.evaluate(focused)
    view(page, NEWER)
    now = [page.evaluate(unfolded), page.evaluate(focused)]
    wall.check(len(days) == 2 and had[0] == "SUMMARY" and now == [days, had] and len(page.evaluate(STATE)["fresh"]) == 17, "a list that lands leaves the days unfolded and the focus on its day", [days, had, now])
    page.focus(".wn-day[open] >> nth=1 >> a >> nth=0")
    had = page.evaluate(focused)
    was = [page.evaluate(STATE)["sum"], page.evaluate(faces)]
    page.evaluate("window.__theme.onmessage('professions')")
    page.wait_for_function("document.documentElement.dataset.theme === 'professions'")
    page.wait_for_timeout(100)
    now = [page.evaluate(STATE)["sum"], page.evaluate(faces)]
    names = [[n.strip(",") for n in s.split("made by ")[1].split()[:2]] for s in (was[0], now[0])]
    wall.check(not set(names[0]) & set(names[1]) and len(now[1]) == len(was[1]) and not set(now[1]) & set(was[1]), "another character set: its names and faces in the open drawer too", [was[0], now[0], len(set(now[1]) & set(was[1]))])
    wall.check([page.evaluate(unfolded), page.evaluate(focused)] == [days, had] and had[0] == "A", "and the days and the link that has the focus stay", [had, page.evaluate(focused)])
    page.close()

    # What lands while Settings stands in the wall's place is there on the way back.
    page = open_app(wall, 1500, 1000)
    page.click("#whatsnew-open")
    page.wait_for_timeout(100)
    empty = page.evaluate(STATE)["sum"]
    for v, fresh in ((OLDER, 14), (NEWER, 17)):
        page.click("#settings-open")
        page.wait_for_timeout(100)
        view(page, v)
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        got = page.evaluate(STATE)
        wall.check(empty.startswith("No list yet") and got["open"] and len(got["fresh"]) == fresh, f"a list that landed under Settings is there on the way back, {fresh} new", [empty, got["open"], len(got["fresh"])])
    page.close()

    # Started on Settings with the drawer left open: it opens by itself, list and all, and that is no look.
    page = open_app(wall, 1500, 1000, init="localStorage.setItem('klepsydra.whatsnew.view', 'docked');", path="src/wall.html#settings")
    view(page, VIEW)
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    got = page.evaluate(STATE)
    looks = page.evaluate(CALLS, "whatsnew_seen")
    wall.check(got["open"] and len(got["fresh"]) == 17 and got["mark"] and looks == [], "after a start on Settings it opens by itself, which is no look", [got["open"], len(got["fresh"]), got["mark"], looks])
    page.close()

    # A look the app could not keep is told again.
    page = open_app(wall, 1500, 1000)
    view(page, VIEW)
    page.evaluate("window.__fails = { whatsnew_seen: 'prefs.json is locked' }")
    opened(page)
    page.evaluate("window.__fails = null")
    for _ in range(2):
        page.click("#whatsnew-open")
        page.wait_for_timeout(200)
    looks = page.evaluate(CALLS, "whatsnew_seen")
    wall.check(looks == [{"held": VIEW["held"]}] * 2, "a look the app did not keep is told once more, and then no more", looks)
    page.close()


def the_narrowest_holds_it(wall):
    """At 320 px with the text at 200% nothing scrolls sideways, the days unfolded or not."""
    page = open_app(wall, 320, 900, init="localStorage.setItem('klepsydra.side.text', '2');")
    view(page, VIEW)
    page.evaluate("document.getElementById('whatsnew-open').click()")
    page.wait_for_timeout(400)
    folded = page.evaluate(STATE)
    page.evaluate("for (const d of document.querySelectorAll('.wn-day')) d.open = true")
    wide = page.evaluate(STATE)["wide"]
    size = page.evaluate("document.querySelector('#whatsnew .side-content').style.zoom")
    wall.check(folded["open"] and size == "2" and folded["wide"] <= 0 and wide <= 0, "at 320 px and 200% nothing scrolls sideways", [size, folded["wide"], wide])
    page.close()


def days_turn_over(wall):
    """Left open over midnight, today's changes are yesterday's by the wall's next tick."""
    import datetime

    now = datetime.datetime(2026, 10, 27, 23, 59, 0, tzinfo=datetime.UTC)
    shift = int(now.timestamp()) - 3600 - max(c["at"] for c in SEEN["changes"])
    page = open_app(wall, 1500, 1000, before=lambda p: p.clock.install(time=now))
    zone = page.evaluate("new Date().getTimezoneOffset()") * 60
    page.clock.set_system_time(now + datetime.timedelta(seconds=zone))
    view(page, {**SEEN, "changes": [{**c, "at": c["at"] + shift + zone} for c in SEEN["changes"]]})
    page.click("#whatsnew-open")
    page.wait_for_timeout(200)
    was = page.evaluate(STATE)["days"][0]
    page.clock.set_system_time(now + datetime.timedelta(seconds=zone + 90))
    page.clock.run_for(16000)
    page.wait_for_timeout(100)
    got = page.evaluate(STATE)["days"][0]
    wall.check(was.startswith("Today") and got.startswith("Yesterday"), "past midnight an open drawer calls today's changes yesterday's", [was, got])
    page.close()


def the_dot_in_forced_colours(wall):
    page = open_app(wall, 1500, 1000)
    page.emulate_media(forced_colors="active")
    view(page, VIEW)
    got = page.evaluate("""() => { const d = document.querySelector('#whatsnew-open .bi-dot'); return [getComputedStyle(d).backgroundColor, getComputedStyle(d.parentElement).backgroundColor, getComputedStyle(document.body).backgroundColor]; }""")
    wall.check(got[0] not in got[1:], "in forced colours the dot is seen", got)
    page.close()


def drawer_says_what_it_leaves_out(wall):
    page = open_app(wall, 945, 1000)
    bumps = [{**c, "deps": True} for c in FRESH[:3]]
    for v, want in (
        ({**VIEW, "waiting": {"app": 1, "fleet": 2}}, "1 more change arrives with the next app build. 2 more changes arrive with the next fleet install."),
        ({**VIEW, "unknown": ["app"]}, "This build of the app does not say which version it is, so its own changes are not listed."),
    ):
        view(page, v)
        got = opened(page)
        wall.check(got["left"] == [want], want, got["left"])
        page.keyboard.press("Escape")
        page.wait_for_timeout(320)
    view(page, {**VIEW, "new": 4, "changes": [*bumps, FRESH[3]]})
    got = opened(page)
    links = page.evaluate("[...document.querySelectorAll('.wn-run .wn-row:first-of-type a')].map((a) => a.textContent)")
    wall.check(got["fresh"] == ["3 dependency updates", FRESH[3]["line"]] and links == [f"#{c['pr']}" for c in bumps], "dependency bumps fold into one line that links each", [got["fresh"], links])
    page.keyboard.press("Escape")
    page.wait_for_timeout(320)
    long = {**FRESH[0], "line": "A" * 190, "face": None}
    view(page, {**VIEW, "new": 1, "changes": [long]})
    got = opened(page)
    wall.check(got["wide"] <= 0 and got["sum"] == "1 change came in since you last looked.", "one long word and no maker still fit", [got["wide"], got["sum"]])
    page.close()


def links_open_through_the_app(wall):
    page = open_app(wall, 1920, 1000, init="window.__fails = {};")
    view(page, VIEW)
    opened(page)
    pages = len(page.context.pages)
    first = page.locator(".wn-run a.wn-line").first
    wall.check(first.get_attribute("href") == f"https://github.com/ajbarea/klepsydra/pull/{FRESH[0]['pr']}", "a line links its pull request", first.get_attribute("href"))
    first.click()
    first.click(button="middle")
    page.wait_for_timeout(150)
    asked = page.evaluate(CALLS, "whatsnew_open")
    wall.check(asked == [{"pr": FRESH[0]["pr"]}] * 2 and len(page.context.pages) == pages and "/src/wall.html" in page.url, "the app opens it; the window goes nowhere", [asked, page.url])
    page.evaluate("window.__fails.whatsnew_open = 'Windows could not open the link: no browser'")
    first.click()
    page.wait_for_timeout(150)
    got = page.evaluate(STATE)["note"]
    wall.check(got == "Not opened: Windows could not open the link: no browser", "a refusal is said in the drawer", got)
    for _ in range(3):
        page.keyboard.press("Control+=")
    page.evaluate("document.querySelector('#whatsnew .side-body').scrollTop = 400")
    page.wait_for_timeout(150)
    seen = page.evaluate("""() => { const n = document.querySelector('.wn-note'), r = n.getBoundingClientRect(), head = document.querySelector('#whatsnew .side-head').getBoundingClientRect();
      return [document.elementFromPoint(r.left + 8, r.top + r.height / 2) === n, Math.round(r.top - head.bottom), document.querySelector('#whatsnew .side-content').style.zoom]; }""")
    wall.check(seen[0] and abs(seen[1]) <= 1 and seen[2] == "1.5", "and stays in sight right under the header, in a scrolled list and large text too", seen)
    page.close()


def settings_hold_the_switch_and_past_updates(wall):
    page = open_app(wall, 1920, 1000)
    view(page, {**SEEN, "mark": True})
    page.click("#settings-open")
    row = page.locator("#row-whatsnew_mark")
    tog = row.locator("[role=switch]")
    wall.check(tog.get_attribute("aria-checked") == "true", "on by default", tog.get_attribute("aria-checked"))
    tog.click()
    page.wait_for_timeout(150)
    asked = page.evaluate(CALLS, "set_whatsnew_mark")
    wall.check(asked == [{"on": False}], "the switch asks the app", asked)
    # Before the new list is in, which the app sends after its answer.
    got = [tog.get_attribute("aria-checked"), "Not changed" in row.inner_text()]
    wall.check(got == ["false", False], "saved is saved: it shows off, and says nothing of a refusal", got)
    view(page, {**SEEN, "mark": False})
    wall.check(tog.get_attribute("aria-checked") == "false", "and shows what the app then says", tog.get_attribute("aria-checked"))
    # Reset stands on the switch, not on the button beside it, which would open the list.
    row.locator(".row-reset").click()
    page.wait_for_timeout(150)
    got = page.evaluate("document.activeElement.getAttribute('role')")
    wall.check(got == "switch", "Reset leaves the focus on the switch", got)
    past = row.get_by_role("button", name="Past updates")
    past.click()
    page.wait_for_timeout(350)
    got = page.evaluate(STATE)
    left = page.evaluate("document.getElementById('settings').hidden")
    wall.check(left and got["open"] and got["sum"] == "Nothing new since you last looked." and got["openDays"] == 1 and got["past"] > 20, "Past updates goes back to the wall with the list open, its newest day unfolded", [left, got])
    page.keyboard.press("Escape")
    page.wait_for_timeout(350)
    got = page.evaluate(STATE)
    wall.check(not got["open"] and got["focus"] == "whatsnew-open", "Escape closes the list, its icon in reach", got["focus"])
    page.close()


def switch_works_before_any_list(wall):
    for kept in (True, False):
        page = open_app(wall, 1920, 1000, init=f"window.__answers = {{ get_whatsnew_mark: {json.dumps(kept)} }};")
        page.click("#settings-open")
        row = page.locator("#row-whatsnew_mark")
        tog = row.locator("[role=switch]")
        was = tog.get_attribute("aria-checked")
        tog.click()
        page.wait_for_timeout(150)
        got = [was, tog.get_attribute("aria-checked"), "Not changed" in row.inner_text()]
        wall.check(got == [json.dumps(kept), json.dumps(not kept), False], f"no list yet, kept {'on' if kept else 'off'}: the switch shows it, and changes it", got)
        row.get_by_role("button", name="Past updates").click()
        page.wait_for_timeout(350)
        got = page.evaluate(STATE)
        wall.check(got["open"] and got["sum"].startswith("No list yet:"), "Past updates says there is none", got["sum"])
        page.close()


def a_late_answer_changes_no_choice(wall):
    page = open_app(wall, 1920, 1000, init="window.__answers = { get_whatsnew_mark: () => new Promise((ok) => { window.__late = ok; }) };")
    page.click("#settings-open")
    tog = page.locator("#row-whatsnew_mark [role=switch]")
    tog.click()
    page.wait_for_timeout(100)
    page.evaluate("window.__late(true)")
    page.wait_for_timeout(100)
    wall.check(tog.get_attribute("aria-checked") == "false", "the kept choice, told late, takes no newer one back", tog.get_attribute("aria-checked"))
    page.close()


def motion_is_the_readers_choice(wall):
    moving = "document.getAnimations().filter((a) => a.effect.target.closest('#whatsnew') && a.playState === 'running').length"
    page = open_app(wall, 1920, 1000, motion="reduce")
    view(page, VIEW)
    opened(page)
    got = page.evaluate(moving)
    wall.check(got == 0, "reduced motion: nothing in the sheet moves", got)
    page.close()
    page = open_app(wall, 1920, 1000, init="window.__answers = { get_character_motion: false };")
    view(page, VIEW)
    opened(page)
    got = page.evaluate("[...document.querySelectorAll('#whatsnew .wn-host video')].filter((v) => !v.paused || v.childElementCount).length")
    wall.check(got == 0, "characters set still: the orchestrator stands too", got)
    page.close()
    page = open_app(wall, 1920, 1000, init="window.__answers = { get_character_motion: true };")
    view(page, VIEW)
    opened(page)
    got = page.evaluate(moving)
    page.wait_for_function("(() => { const v = document.querySelector('#whatsnew .wn-host video.loop'); return v && !v.paused; })()")
    wall.check(got > 0, "else the river runs, and the orchestrator on duty moves", got)
    page.wait_for_timeout(9200)
    got = page.evaluate(moving)
    wall.check(got == 0, "and the water comes to rest", got)
    page.keyboard.press("Escape")
    page.wait_for_timeout(350)
    got = page.evaluate("document.querySelectorAll('#whatsnew video').length")
    wall.check(got == 0, "closed, it keeps no video", got)
    page.close()


def words_stand_out(wall):
    for scheme in ("dark", "light"):
        for width, height in ((1920, 1000), (945, 1000)):
            page = open_app(wall, width, height, scheme=scheme)
            view(page, {**VIEW, "waiting": {"app": 2, "fleet": 0}})
            shot(page, f"mark-{width}-{scheme}", clip={"x": 0, "y": 0, "width": width, "height": 240})
            opened(page)
            page.evaluate("document.querySelector('#whatsnew details').open = true")
            least = page.evaluate(CONTRAST)
            wall.check(least[0] >= 4.5, f"every word keeps 4.5:1, {scheme} at {width}", least)
            page.wait_for_timeout(1300)
            page.evaluate("document.querySelector('#whatsnew details').open = false")
            shot(page, f"sheet-{width}-{scheme}")
            page.close()


def shot(page, name, **kwargs):
    if SHOT:
        page.screenshot(path=f"{SHOT}-{name}.png", **kwargs)


def phone_reads_and_never_writes(wall):
    """The phone wall server with a list of its own: whatsnew.json and
    installed.json as fleet/whatsnew.py writes them, the app's part as built."""
    now = int(time.time())
    newest = FRESH[0]["at"]
    changes = [{"pr": c["pr"], "at": c["at"] + now - newest - 600, "line": c["line"], "parts": ["app"], "deps": c["deps"], "face": c["face"], "asked": True} for c in VIEW["changes"]]
    since = changes[len(FRESH)]["at"]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        data = tmp / "klepsydra"
        data.mkdir()
        (tmp / "fleet.json").write_text((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
        (data / "whatsnew.json").write_text(json.dumps({"v": 1, "repo": VIEW["repo"], "changes": changes}))
        (data / "installed.json").write_text(json.dumps({"v": 1, "fleet": {"commit": "a" * 40, "committed_at": now, "installed_at": now}}))
        (data / "prefs.json").write_text(json.dumps({"whatsnew_seen": {"app": since, "fleet": since}}))
        held = {p.name: p.read_bytes() for p in data.iterdir()}
        os.environ["KLEPSYDRA_BUILT_AT"] = str(now)
        proc, addr = phone_suite.start_server(tmp / "fleet.json")
        try:
            for scheme in ("dark", "light"):
                context = wall.browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, device_scale_factor=2)
                page = context.new_page()
                said = []
                page.on("pageerror", lambda e: said.append(str(e)))
                page.on("console", lambda m: m.type == "error" and said.append(m.text))
                sent = []
                page.on("request", lambda r: r.method != "GET" and sent.append(r.url))
                page.goto(f"http://{addr}/")
                page.wait_for_selector("#status-open[data-news]")
                wall.check("Something new" in page.get_attribute("#status-open", "aria-label"), "phone: a dot on the status button, said in its name too", page.get_attribute("#status-open", "aria-label"))
                if scheme == "light":
                    page.evaluate("import('/fleet/palette.js').then((m) => void m.wear(document.documentElement, 'paper'))")
                page.wait_for_timeout(300)
                bar = page.evaluate(STATE)["bar"]
                alone = page.evaluate("""() => { const b = document.getElementById('status-open'); b.removeAttribute('data-news');
                  const h = document.querySelector('.bar').getBoundingClientRect().height; b.setAttribute('data-news', ''); return h; }""")
                wall.check(bar <= alone, "phone: the mark costs the one-row bar no height", [bar, alone])
                shot(page, f"mark-390-{scheme}", clip={"x": 0, "y": 0, "width": 390, "height": 240})
                page.tap("#status-open")
                page.tap("#whatsnew-mark")
                page.wait_for_selector(".wn-run")
                page.wait_for_timeout(1600)
                wall.check(page.evaluate("!document.querySelector('.sheet[open]') && document.getElementById('whatsnew').contains(document.activeElement)"), "phone: it opens in the status sheet's place, with the focus", None)
                got = page.evaluate(STATE)
                wall.check(got["fresh"] == [c["line"] for c in FRESH] and "since you last looked on the PC" in got["sum"], "phone: the same list", [len(got["fresh"]), got["sum"]])
                box = page.evaluate("(({ width, height }) => [width, height])(document.getElementById('whatsnew').getBoundingClientRect())")
                wall.check(box == [390, 844] and got["wide"] <= 0, "phone: the whole screen, nothing cut off", [box, got["wide"]])
                small = page.evaluate("""[...document.querySelectorAll('#whatsnew button, #whatsnew summary')].filter((b) => b.checkVisibility()).map((b) => b.getBoundingClientRect())
                  .filter((r) => r.width < 44 || r.height < 44).length""")
                least = page.evaluate(CONTRAST)
                wall.check(small == 0 and least[0] >= 4.5, f"phone: finger-size targets and 4.5:1 words, {scheme}", [small, least])
                link = page.evaluate("(({ href, target, rel }) => [href, target, rel])(document.querySelector('.wn-run a.wn-line'))")
                wall.check(link == [f"https://github.com/ajbarea/klepsydra/pull/{FRESH[0]['pr']}", "_blank", "noopener noreferrer"], "phone: a line links its pull request", link)
                shot(page, f"sheet-390-{scheme}")
                page.tap("#whatsnew .side-close")
                page.wait_for_timeout(350)
                wall.check(not page.evaluate(STATE)["mark"] and not page.locator("#status-open[data-news]").count(), "phone: looked at, its mark goes, and the dot", None)
                page.reload()
                page.wait_for_selector("#whatsnew-past:not([hidden])")
                page.wait_for_timeout(300)
                wall.check(not page.evaluate(STATE)["mark"], "phone: and stays gone after a reload", None)
                page.tap("#whatsnew-past")
                page.wait_for_selector(".wn-run")
                wall.check(page.evaluate(STATE)["open"], "phone: past updates stay a tap away", None)
                wall.check(sent == [] and said == [], "phone: nothing is sent, nothing breaks", [sent, said])
                context.close()
            now_held = {p.name: p.read_bytes() for p in data.iterdir()}
            wall.check(now_held == held, "phone: the PC's own look is as it was", sorted(now_held))
        finally:
            proc.kill()


CASES = (
    mark_shows_only_what_is_new,
    the_dot_moves_nothing,
    drawer_opens_reads_and_closes,
    left_open_it_keeps_up_and_waits,
    it_arrives_once,
    its_place_is_its_own,
    an_open_drawer_follows,
    the_narrowest_holds_it,
    days_turn_over,
    the_dot_in_forced_colours,
    drawer_says_what_it_leaves_out,
    links_open_through_the_app,
    settings_hold_the_switch_and_past_updates,
    switch_works_before_any_list,
    a_late_answer_changes_no_choice,
    motion_is_the_readers_choice,
    words_stand_out,
    phone_reads_and_never_writes,
)


def main() -> int:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(wall_suite.Quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    only = sys.argv[1:]
    unknown = set(only) - {c.__name__ for c in CASES}
    if unknown:
        raise SystemExit(f"no such case: {', '.join(sorted(unknown))}")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("KLEPSYDRA_CHROME") or None)
        wall = wall_suite.Wall(browser, server.server_address[1])
        for case in CASES:
            if not only or case.__name__ in only:
                case(wall)
        browser.close()
    print(f"{wall.passed} passed, {wall.failed} failed")
    return 1 if wall.failed else 0


if __name__ == "__main__":
    browser_suite.boxed()
    sys.exit(main())
