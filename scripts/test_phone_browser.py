"""The phone wall in a real browser, served by the real server.

Builds and runs the fleet crate's `phone` example (src-tauri/fleet/src/phone.rs
serving src/ from disk, as the app serves its bundle) on a free loopback port,
with the sixteen-session demo fleet, and opens it as an iPhone would (390x844,
touch, 3x). Checks: Comfortable with the full figures and the phone's own Settings sheet
(check_look), the orchestrator the largest of them and on his bar with every word readable over him
(check_lead); then, in Compact: one column of cards, needs-you cards first, the
one-row header sticky at the top, no horizontal scroll, every visible control at least
44 px, no desktop action anywhere, a card's Remote Control link (and a tap on
the card) opening claude.ai, a second snapshot arriving over /events, the
service worker and manifest installing, fleet.json cut to the wall's fields, a
write refused, a wrap-up request and the empty state shown with none of their
buttons, /wall.html sent to the root, and a stream refused at the cap opened
again. The header in every state (all well, warnings, a blocked agent beside a
red run), upright and on its side, in dark and in light: one row and its share
of the screen, no label cut, its one status button naming what needs a look,
and the sheet that opens: closed by its button, a tap outside and Escape, its
page out of reach, a fade while more is below. The character theme saved in the server's prefs.json, and a switch
followed live. The usage-limit gauges, from readings in the server's accounts folder:
the account in use on the page and, in the sheet it opens, one per account and window
in the gauge's order and words, old ones faded; scrolling away under a sticky bar that six leave no taller than three, a
new reading over /events, a stale one saying its age, none at all reading as
waiting, and AA contrast with the system in light and in dark. A card's
Full text: shown on each card that cuts text short and no other, unfolding
every cut line in place, opening nothing and asking the server nothing,
open across a new snapshot; at 700x1000 with touch, full cards with it at
44 px, the wall staying comfortable once it is open. Today, from a sample
day in the server's day.json: its tab opens it, its rivers read by name,
its ranges and a pinned river's Unpin show at 44 px, and no Answer.
Saves a screenshot in each scheme, one of Today, and one at 700 px with
Full text open.

    uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py [shot.png]

Needs cargo, and Playwright's Chromium (`uvx playwright install chromium`) or a
Chrome at $KLEPSYDRA_CHROME.
"""

import json
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import browser_suite  # noqa: E402  (before Playwright starts: it sets its environment)
from browser_suite import luminance, png_rgb  # noqa: E402

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
TAURI = ROOT / "src-tauri"
DEMO = ROOT / "scripts/fixtures/fleet-demo.json"
WRAPUP = ROOT / "scripts/fixtures/wrapup-demo.json"
DAY = ROOT / "scripts/fixtures/day-demo.json"
REMOTE = "https://claude.ai/code/session_01PLACEHOLDERphone"
# The one card keryx kept a clip for that the server can serve: a real session id.
CLIP_ID = "3f1c0a52-7b1e-4c0e-9a55-2f6f0d1d7a10"
DESKTOP = ", ".join([
    ".jump", ".clear", ".menu", "#new-session", "#ledger-open", ".chip", ".undo", ".end-confirm", "[data-act]",
    "#size-switch", "#more-open", "#wrapup-stop", "#end-ready", "#start-session", "#clear-ended", "#settings-open", "#settings",
])
THEMES = {t: json.loads((ROOT / f"src/fleet/themes/{t}.json").read_text()) for t in ("kourai", "professions", "dicebear")}
# Each card's key, name, face and accent, and the empty wall's keeper.
LOOKS = """() => ({
  cards: [...document.querySelectorAll('#wall .card')].map((c) => ({
    key: c.dataset.key,
    name: c.querySelector('.name').textContent,
    face: c.querySelector('.face').getAttribute('src'),
    accent: c.style.getPropertyValue('--accent'),
  })),
  keeper: document.querySelector('.keeper').getAttribute('src'),
})"""


class Run:
    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.browser = None

    def check(self, ok, what, got=None):
        if ok:
            self.passed += 1
            print(f"  ok   {what}")
        else:
            self.failed += 1
            print(f"  FAIL {what}: {got!r}")
            browser_suite.failed(self.browser, what, got)


def snapshot_file(path, change=None):
    """The demo fleet with a Remote Control link on its second session (a
    working one) and a foreign link on its third, which must not become one."""
    fleet = json.loads(DEMO.read_text())
    fleet["sessions"][1]["remote_url"] = REMOTE
    fleet["sessions"][2]["remote_url"] = "https://evil.example/code/session_01x"
    [*_, last] = [s for s in fleet["sessions"] if "reply_at" in s]
    last["session_id"] = CLIP_ID
    if change:
        change(fleet)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(fleet))
    tmp.replace(path)
    return fleet


def wear(ctx, **look):
    """Open `ctx`'s pages with this phone's own look already chosen (phonelook.js LOOK_KEY)."""
    ctx.add_init_script(f"localStorage.setItem('klepsydra.phone.look', {json.dumps(json.dumps(look))})")


def with_wrapup(fleet):
    """The demo wrap-up request and answers on the fleet, as the app's
    snapshot carries them (feed.js withWrapup); both share one `at`."""
    sample = json.loads(WRAPUP.read_text())
    assert sample["at"] == fleet["at"]
    fleet["wrapup"] = sample["request"]
    for s in fleet["sessions"]:
        if s["session_id"] in sample["answers"]:
            s["wrapup"] = sample["answers"][s["session_id"]]


LONG = "Re-running the sweep over five seeds, then redrawing the bars with the median and range before the deck refresh picks them up. " * 2
OTHER_REPOS = ["kourai-khryseai", "papers", "ajsoftworks", "talks", "techne", "claude-prefs", "keryx"]
MCP_TOOL = "mcp__plugin_playwright_playwright__browser_run_code_unsafe"


def busy(fleet):
    """Two demo cards as full as a live card gets: one asking for a long MCP
    tool, one in a long API error, each with a long name, worktree and branch,
    six other repos, and a long prompt and reply."""
    at = fleet["at"]
    states = [
        {"status": "needs_you", "reason": f"approve {MCP_TOOL}", "error": None},
        {"status": "error", "reason": "overloaded", "error": "API Error: 529 overloaded_error, the request was retried three times and failed. " * 3},
    ]
    fleet["sessions"] = [{
        **s, **state,
        "quiet_since": None, "remote_url": REMOTE if state["status"] == "needs_you" else None,
        "name": "A session name long enough to run past the nameplate",
        "status_at": at - 600, "updated_at": at - 600,
        "where": {**s["where"], "worktree": "comfortable-density-four-and-eight", "branch": "feat/comfortable-density-four-and-eight"},
        "touched": [{"repo": r, "at": at - 900} for r in OTHER_REPOS if r != s["where"]["repo"]][:6],
        "prompt": {"text": LONG, "at": at - 660},
        "reply": {"text": LONG, "at": at - 600},
    } for s, state in zip(fleet["sessions"], states)]
    fleet.pop("wrapup", None)


# Each card's Full text: whether it shows, and what the card cuts short.
FULL_TEXT = """() => [...document.querySelectorAll('#wall > .card')].map((c) => {
  const shown = (el) => el.checkVisibility();
  const cut = [...c.querySelectorAll('.task, .repo, .branch span, .ask .ask-lead, .ask .ask-keep, .said p, .wrapup')]
    .filter((el) => shown(el) && (el.scrollWidth > el.clientWidth || el.scrollHeight > el.clientHeight))
    .map((el) => el.className || el.parentElement.className);
  const chips = [...c.querySelectorAll('.also-more, .also-rest')].filter(shown).map((el) => el.textContent);
  const b = c.querySelector('.unfold');
  return {
    key: c.dataset.key,
    unfold: shown(b),
    expanded: b.getAttribute('aria-expanded'),
    name: b.getAttribute('aria-label'),
    height: Math.round(b.getBoundingClientRect().height),
    open: c.classList.contains('open-text'),
    cut, chips,
    repos: [...c.querySelectorAll('.also li')].filter(shown).map((li) => li.textContent),
    ask: c.querySelector('.ask').checkVisibility() ? c.querySelector('.ask .text').innerText : null,
  };
})"""


# Demo accounts named as the gauge's own examples are; placeholder ids.
PERSONAL = "00000000-0000-4000-8000-0000000000b2"
TEAM = "00000000-0000-4000-8000-0000000000a1"
LAB = "00000000-0000-4000-8000-0000000000c3"


def write_reading(klepsydra, account, label, windows, ago=0, session="00000000-0000-4000-8000-000000000001"):
    """A reading as the statusLine hook publishes it, observed `ago` seconds
    ago; each window is (percent, seconds to its reset, negative once past)."""
    now = int(time.time())
    folder = klepsydra / "accounts" / account
    folder.mkdir(parents=True, exist_ok=True)
    reading = {
        "account": account, "label": label, "session": session, "api_ms": 1234,
        "written_at": now - ago, "observed_at": now - ago,
        "windows": {k: {"used_percentage": pct, "resets_at": now + reset} for k, (pct, reset) in windows.items()},
    }
    tmp = folder / f"{session}.json.1.tmp"
    tmp.write_text(json.dumps(reading))
    tmp.replace(folder / f"{session}.json")


def demo_usage(klepsydra):
    """The strip's examples: two windows on the account in use, a reset
    window on the one signed out of an hour ago."""
    write_reading(klepsydra, PERSONAL, "Personal", {"five_hour": (57, 8 * 60 + 50), "seven_day": (27, (6 * 24 + 6) * 3600 + 1800)})
    write_reading(klepsydra, TEAM, "Team", {"five_hour": (64, -7 * 3600 - 600)}, ago=3600, session="00000000-0000-4000-8000-000000000002")


def write_clip(klepsydra):
    """A third of a second of silence as keryx writes a reply clip."""
    import wave

    (klepsydra / "replies").mkdir(parents=True, exist_ok=True)
    with wave.open(str(klepsydra / "replies" / f"{CLIP_ID}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * 8000)


def write_day(klepsydra):
    """The sample day in the server's day.json, moved up to now as day.js
    shiftDay moves it for ?demo (the server serves it as is)."""
    day = json.loads(DAY.read_text())
    by = int(time.time()) - day["end"]

    def at(rows, *cols):
        return [[v + by if i in cols and isinstance(v, (int, float)) else v for i, v in enumerate(row)] for row in rows or []]

    day.update(
        start=day["start"] + by,
        end=day["end"] + by,
        sessions={k: {"states": at(v.get("states"), 0), "tools": at(v.get("tools"), 0, 1), "ships": at(v.get("ships"), 0)}
                  for k, v in day.get("sessions", {}).items()},
        lock={"runs": at(day.get("lock", {}).get("runs"), 1, 2, 3), "queued": at(day.get("lock", {}).get("queued"), 1)},
        branch_ships=at(day.get("branch_ships"), 0),
    )
    klepsydra.mkdir(exist_ok=True)
    (klepsydra / "day.json").write_text(json.dumps(day))
    return day["end"]


def served_when(addr, path, ready, timeout_s=10):
    """Wait until what the server gives at `path` is `ready`: it reads its files again on its own loop, a moment after one changes."""
    import urllib.request

    stop = time.time() + timeout_s
    while time.time() < stop:
        try:
            with urllib.request.urlopen(f"http://{addr}{path}", timeout=2) as r:
                if ready(json.loads(r.read())):
                    return True
        except OSError:
            pass
        time.sleep(0.05)
    return False


def served_day(addr, end):
    """Wait until the server serves the day that ends at `end`."""
    return served_when(addr, "/day.json", lambda day: day.get("end") == end)


def served_fleet(addr, fleet):
    """Wait until the server serves `fleet`, as snapshot_file gave it. A page opened sooner starts on the last one and then turns
    to this one before the reader's eyes: cards slide, and those it lacked arrive, drawn from 0.55 to 1.16 of their size (wall.css)."""
    def told(f):
        return bool(f.get("wrapup")), sorted((s["session_id"], s["face"], s["status"], s["name"], (s.get("reply") or {}).get("text") or "") for s in f["sessions"])
    return served_when(addr, "/fleet.json", lambda f: told(f) == told(fleet))


# Today on the phone: its rivers and every visible control in it.
TODAY = """() => {
  const r = (el) => el.getBoundingClientRect();
  const shown = (el) => el.checkVisibility() && r(el).width > 0 && r(el).height > 0;
  const clock = document.getElementById('water-clock');
  const buttons = [...clock.querySelectorAll('button')].filter(shown);
  return {
    open: shown(clock) && !shown(document.getElementById('wall')),
    pressed: document.querySelector('#phone-tabs [data-view="day"]').getAttribute('aria-pressed'),
    rivers: [...clock.querySelectorAll('.src[data-key]')].filter(shown).map((b) => b.innerText.trim().split('\\n')[0]),
    ranges: [...clock.querySelectorAll('.ranges button')].filter(shown).length,
    shipped: document.getElementById('wc-shipped').innerText.replace(/\\s+/g, ' ').trim(),
    answer: [...clock.querySelectorAll('button.answer:not(.is-quiet)')].filter(shown).length,
    unmarked: buttons.filter((b) => !b.hasAttribute('data-phone')).map((b) => b.className || b.textContent),
    small: buttons.filter((b) => r(b).width < 44 || r(b).height < 44).map((b) => `${b.className || b.textContent} ${Math.round(r(b).width)}x${Math.round(r(b).height)}`),
    hscroll: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  };
}"""


# How Today's streams sit on a phone (#1016): what is in view between the header and the tabs, and what crosses what.
STREAMS = """() => {
  const r = (e) => e.getBoundingClientRect(), shown = (e) => e.checkVisibility() && r(e).width > 0;
  const clock = document.getElementById('water-clock'), tabs = document.getElementById('phone-tabs'), bar = document.querySelector('.bar');
  const head = getComputedStyle(bar).position === 'sticky' ? r(bar).height : 0, foot = shown(tabs) ? r(tabs).top : innerHeight;
  const rows = [...clock.querySelectorAll('.src[data-key^="r:"]')].filter(shown), plot = r(document.getElementById('wc-plot'));
  const words = [...clock.querySelectorAll('.src .nm, .src .sub:not([hidden]), .edge')].filter(shown);
  const v = window.__clockView, L = window.__clockLayout, line = plot.left + Math.min(L.plotW, L.xs() + 86400 / (v.t1 - v.t0) * L.plotW);
  return {
    density: clock.dataset.density,
    streams: rows.filter((e) => r(e).top >= head - .5 && r(e).bottom <= foot + .5).length,
    rows: rows.map((e) => Math.round(r(e).height)),
    scrollers: [...clock.querySelectorAll('*'), clock].filter((e) => /auto|scroll/.test(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight + 1).map((e) => e.id || e.className),
    left: Math.round(Math.min(...rows.map((e) => r(e.querySelector('.face')).left))), now: Math.round(plot.right),
    line: Math.round(line), past: words.filter((e) => r(e).left < line - .5 && r(e).right > line + .5).map((e) => e.textContent),
    small: [...clock.querySelectorAll('button')].filter(shown).filter((b) => r(b).width < 44 || r(b).height < 44).map((b) => b.className || b.textContent),
    over: rows.concat(...clock.querySelectorAll('.src.is-gate')).filter((e) => [...clock.querySelectorAll('.edge')].some((t) => Math.abs(r(t).top - r(e.querySelector('.txt')).top) < 8 && r(e.querySelector('.txt')).right > r(t).left && r(e.querySelector('.txt')).left < r(t).right)).map((e) => e.textContent),
    tags: [...clock.querySelectorAll('.edge')].filter(shown).length, short: clock.querySelectorAll('.edge.is-short').length,
    at: (line - plot.left) / plot.width,
    side: document.scrollingElement.scrollWidth - document.documentElement.clientWidth,
  };
}"""


def check_streams(run, browser, addr, folder, snapshot, shot):
    """#1016 on the phone, upright and on its side, clear of a notch: the
    streams come first and one page scroll shows them all; a tap opens a
    stream's sheet over them; the help speaks of touch; an ended agent is
    listed once; the density saved in the app reaches an open page; an ask
    shows at once, with no Answer."""
    prefs = folder / "prefs.json"
    kept = prefs.read_text() if prefs.exists() else None
    (folder / "ci.json").write_text(json.dumps({
        "v": 1, "observed_at": int(time.time()), "repos": 14, "dependabot": [], "errors": [],
        "red": [{"repo": "pharos", "workflow": "CI", "branch": "main", "pr": None, "conclusion": "failure", "url": "https://github.com/ajbarea/pharos/actions/runs/5",
                 "failing": {"job": "test", "step": "pytest"}, "triage": {"state": "done", "cause": "a test fails", "location": "tests/test_a.py:3"}}],
        "backlog": {"issues": 388, "prs": 15, "queue": 65, "yours": 19, "unread": 0, "complete": True, "changes": {"issues": 44, "prs": -4, "queue": 14, "yours": 4, "window_s": 86460}, "repos": []},
    }))

    def calm(f):
        for s in f["sessions"]:
            if s["status"] == "needs_you":
                s.update(status="working", reason=None)
            if s["status"] == "ended":
                s["status_at"] = f["at"] - 4 * 3600  # long enough to be gone still

    for way, (width, height), inset, least in (
        ("upright", (390, 844), {"top": 47, "bottom": 34, "left": 0, "right": 0}, 5),
        ("on its side", (844, 390), {"top": 0, "bottom": 21, "left": 47, "right": 47}, 2),
    ):
        save = lambda choice: prefs.write_text(json.dumps({**json.loads(kept or "{}"), "wall_density": choice}))  # noqa: E731
        save("auto")
        snapshot_file(snapshot, calm)
        ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2, is_mobile=True, has_touch=True, reduced_motion="reduce")
        wear(ctx, card_density="pc")
        page = ctx.new_page()
        ctx.new_cdp_session(page).send("Emulation.setSafeAreaInsetsOverride", {"insets": inset})
        page.goto(f"http://{addr}/?perf")
        wait_until(page, "document.querySelectorAll('#wall > .card').length === 16 && document.getElementById('status-open')?.textContent === 'CI 1 red'", 15)
        page.locator('#phone-tabs [data-view="day"]' if width < 600 else "#day-pill").tap()
        wait_until(page, "/[1-9][0-9]*\\s*commits/.test(document.getElementById('wc-shipped').textContent)", 15)
        page.wait_for_timeout(400)
        s = page.evaluate(STREAMS)
        run.check(s["streams"] >= least, f"{way}: at least {least} whole streams under today's header", s)
        run.check(s["scrollers"] == [] and s["side"] <= 0, f"{way}: one page scroll, none inside it and none sideways", s)
        run.check(s["small"] == [] and min(s["rows"]) >= 44, f"{way}: every control and every stream 44 px at the least", s)
        run.check(s["left"] >= inset["left"] and s["now"] <= width - inset["right"], f"{way}: faces and the now line clear of the notch", s)
        page.screenshot(path=str(shot.with_name(f"{shot.stem}-streams-{width}{shot.suffix}")))

        for choice in ("comfortable", "compact"):
            save(choice)
            got = wait_until(page, f"document.getElementById('water-clock').dataset.density === '{choice}'", 10)
            run.check(got, f"{way}: {choice}, saved in the app, reaches the open page", page.evaluate(STREAMS))
            page.wait_for_timeout(400)
        s = page.evaluate(STREAMS)
        run.check(s["streams"] >= max(least, 3), f"{way}: at least {max(least, 3)} whole streams in Compact", s)
        worn = page.evaluate("document.getElementById('wall').dataset.density")
        run.check(worn == "compact", f"{way}: with Density the same as the PC's, the cards wear its choice too", worn)
        save("auto")
        wait_until(page, "document.getElementById('water-clock').dataset.density === 'comfortable'", 10)  # the streams have room for it, and move to it

        # A tap on the water is that stream at that moment: a sheet over the foot of the page, its row still in sight.
        page.evaluate("window.scrollTo(0, 0)")
        spot = page.evaluate("""() => { const p = document.getElementById('wc-plot').getBoundingClientRect(), w = window.__clockLayout.rows.filter((x) => x.key?.startsWith('r:'))[1];
          return { x: p.left + p.width * .8, y: p.top + w.y + w.h / 2, key: w.key }; }""")
        page.touchscreen.tap(spot["x"], spot["y"])
        page.wait_for_timeout(500)
        sheet = page.evaluate("""(key) => { const r = (e) => e.getBoundingClientRect(), d = document.getElementById('wc-detail'), t = document.getElementById('phone-tabs'), src = document.querySelector(`#water-clock .src[data-key="${key}"]`), b = [...d.querySelectorAll('button')];
          return { shown: d.checkVisibility(), who: d.querySelector('h4')?.textContent, name: src.querySelector('.nm').textContent, text: d.innerText, clear: r(src).bottom <= r(d).top, foot: r(d).bottom <= (t.checkVisibility() ? r(t).top : innerHeight) + .5,
            left: Math.round(Math.min(...b.map((e) => r(e).left))), right: Math.round(Math.max(...b.map((e) => r(e).right))), small: b.filter((e) => r(e).width < 44 || r(e).height < 44).length, tip: document.getElementById('wc-tip').checkVisibility(), said: b.map((e) => e.getAttribute('aria-label') ?? e.textContent) }; }""", spot["key"])
        run.check(sheet["shown"] and sheet["who"] == sheet["name"] and not sheet["tip"] and "At " in sheet["text"], f"{way}: a tap on a stream opens its sheet, and no hover card", sheet)
        run.check(sheet["clear"] and sheet["foot"] and sheet["small"] == 0 and sheet["left"] >= inset["left"] and sheet["right"] <= width - inset["right"], f"{way}: the sheet stands over the tabs, clear of the notch, its stream in sight above it", sheet)
        run.check(any(x.startswith("Replay ") for x in sheet["said"]) and "Close" in sheet["said"], f"{way}: it offers a replay of that moment, and Close", sheet["said"])
        page.locator("#wc-detail button.x").tap()
        page.wait_for_timeout(200)
        run.check(not page.evaluate("document.getElementById('wc-detail').checkVisibility()"), f"{way}: Close puts it away", None)

        # Turned with a sheet open: its row stays in sight and the page keeps room under it.
        page.set_viewport_size({"width": height, "height": width})
        page.wait_for_timeout(500)
        page.locator('#water-clock .src[data-key^="r:"]').nth(5).tap()
        page.wait_for_timeout(500)
        page.set_viewport_size({"width": width, "height": height})
        wait_until(page, "document.getElementById('water-clock').style.paddingBottom === `${document.getElementById('wc-detail').offsetHeight}px`", 15)  # laid out again
        page.wait_for_timeout(300)
        turned = page.evaluate("""() => { const r = (e) => e.getBoundingClientRect(), d = document.getElementById('wc-detail'), src = document.querySelectorAll('#water-clock .src[data-key^="r:"]')[5];
          return { shown: d.checkVisibility(), row: r(src).bottom, sheet: r(d).top, tall: d.offsetHeight, room: document.getElementById('water-clock').style.paddingBottom }; }""")
        run.check(turned["shown"] and turned["row"] <= turned["sheet"] and turned["room"] == f"{turned['tall']}px", f"{way}: turned with a sheet open, its stream is still in sight above it", turned)
        page.locator("#wc-detail button.x").tap()
        page.evaluate("window.scrollTo(0, 0)")

        page.locator("#wc-legend-toggle").tap()
        page.wait_for_timeout(400)
        more = page.evaluate("""() => { const c = document.getElementById('water-clock'), g = document.getElementById('wc-legend');
          return { help: [...g.querySelectorAll('.how')].filter((e) => e.checkVisibility()).map((e) => e.innerText), keys: [...c.querySelectorAll('kbd')].filter((e) => e.checkVisibility()).length, still: document.getElementById('wc-still').checkVisibility(), ended: [...c.querySelectorAll('.src[data-key^="r:"]')].filter((e) => /ended/i.test(e.getAttribute('aria-label'))).length, totals: document.getElementById('wc-losses').checkVisibility() }; }""")
        run.check(len(more["help"]) == 1 and "tap" in more["help"][0] and "pinch" in more["help"][0] and more["keys"] == 0, f"{way}: the help is touch help and names no key", more)
        run.check(not more["still"] and more["ended"] > 0 and more["totals"], f"{way}: Details has the day's totals, and no second list of ended agents", more)
        page.locator("#wc-legend-toggle").tap()

        def ask(f):
            calm(f)
            f["sessions"][1].update(status="needs_you", status_at=f["at"] - 2, reason="approve the merge")  # the server moves them up to now
        snapshot_file(snapshot, ask)
        up = wait_until(page, "document.querySelector('#wc-needs.is-asking')?.checkVisibility() && document.querySelector('#water-clock .edge.is-needs')?.checkVisibility()", 10)
        said = page.evaluate("[...document.querySelectorAll('#wc-needs button')].filter((b) => b.checkVisibility()).map((b) => b.textContent)")
        run.check(up and said == ["Show"], f"{way}: an ask shows by itself in the pool and on its stream, with Show and no Answer", [up, said])
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(300)
        s = page.evaluate(STREAMS)
        run.check(s["streams"] >= least, f"{way}: and still at least {least} whole streams", s)
        # The last two hours, dragged on past now as far as it goes: every word stays on its side of the now line, and
        # a tag too long for the room left keeps its word alone. Comfortable says a state on every live stream.
        for choice in ("comfortable", "compact"):
            save(choice)
            wait_until(page, f"document.getElementById('water-clock').dataset.density === '{choice}'", 10)
            page.locator('#water-clock [data-range="recent"]').tap()
            page.wait_for_timeout(300)
            page.evaluate("""() => { const p = document.getElementById('wc-plot'), r = p.getBoundingClientRect(), at = (x) => ({ pointerId: 1, pointerType: 'touch', isPrimary: true, bubbles: true, button: 0, buttons: 1, clientX: r.left + r.width * x, clientY: r.top + 130 });
              p.dispatchEvent(new PointerEvent('pointerdown', at(.95)));
              for (let x = .9; x > .1; x -= .05) p.dispatchEvent(new PointerEvent('pointermove', at(x)));
              p.dispatchEvent(new PointerEvent('pointerup', { ...at(.1), buttons: 0 })); }""")
            page.evaluate("new Promise((done) => { let n = 6; const next = () => (n-- ? requestAnimationFrame(next) : done()); next(); })")  # drawn, however busy the PC
            s = page.evaluate(STREAMS)
            run.check(s["line"] < s["now"] - 40 and s["tags"] and s["past"] == s["over"] == [] and s["side"] <= 0, f"{way}, {choice}: dragged past now, no word crosses the now line, no tag its row's name", s)
            run.check(s["at"] > .69, f"{way}, {choice}: and the view stops while most of it is still the day", s["at"])
            if width < 600:
                run.check(s["short"] > 0, f"{way}, {choice}: a tag too long for the room left keeps its word", s)
            page.screenshot(path=str(shot.with_name(f"{shot.stem}-past-{width}-{choice}{shot.suffix}")))
        ctx.close()
    if kept is None:
        prefs.unlink()
    else:
        prefs.write_text(kept)
    (folder / "ci.json").unlink()


def check_beside_a_drawer(run, browser, addr, folder, snapshot, shot):
    """#1072: in a window wide enough to dock What's new, a tablet's, what the page had to press stays clear of the
    drawer and of its edge: the usage row, and the × of a stream's sheet, at the default width and the widest."""
    snapshot_file(snapshot)
    for width in (1200, 1366, 1920):
        ctx = browser.new_context(viewport={"width": width, "height": 1024}, is_mobile=True, has_touch=True, reduced_motion="reduce")
        page = ctx.new_page()
        page.goto(f"http://{addr}/")
        wait_until(page, "document.querySelectorAll('#wall > .card').length > 0 && document.getElementById('usage-open')?.checkVisibility()", 15)
        page.evaluate("document.getElementById('whatsnew-past').click()")  # its mark in the status sheet waits for something new
        docked = wait_until(page, "document.getElementById('whatsnew').dataset.mode === 'docked'", 5)
        edge = "document.querySelector('#whatsnew .side-grip').getBoundingClientRect().left"
        row = page.evaluate(f"document.getElementById('usage-open').getBoundingClientRect().right - {edge}")
        page.locator("#day-pill").tap()
        wait_until(page, "document.querySelector('#water-clock .src[data-key]')?.checkVisibility()", 10)
        page.locator("#water-clock .src[data-key]").first.tap()
        wait_until(page, "document.getElementById('wc-detail').checkVisibility()", 5)
        got = []
        for way in ("", "End"):
            if way:
                page.focus("#whatsnew .side-grip")
                page.keyboard.press(way)
                page.wait_for_timeout(300)
            got.append(page.evaluate(f"""(() => {{ const d = document.getElementById('wc-detail'), b = [...d.querySelectorAll('button')].find((x) => /close/i.test(x.getAttribute('aria-label') ?? '')), r = b.getBoundingClientRect();
              return [d.getBoundingClientRect().right <= document.getElementById('whatsnew').getBoundingClientRect().left + 1, r.right <= {edge}, b.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2))]; }})()"""))
        run.check(docked and row <= 1 and got == [[True] * 3] * 2, f"at {width}, beside What's new, the usage row and a stream's sheet with its × are clear of the drawer", [docked, row, got])
        ctx.close()


def check_header(run, browser, addr, folder, snapshot, shot):
    """#927: the header is one row whatever it has to say, in both orientations
    and both schemes, and its button opens the one sheet that says it all."""
    kept = {f: (folder / f).read_text() if (folder / f).exists() else None for f in ("prefs.json", "ci.json")}

    def put(name, value):
        tmp = folder / f"{name}.tmp"
        tmp.write_text(json.dumps(value))
        tmp.replace(folder / name)

    def state(red=0, checks=(), blocked=False, unread=0, now=None):
        now = now or int(time.time())
        put("ci.json", {"v": 1, "observed_at": now, "repos": 14, "dependabot": [], "errors": [{"repo": f"r{i}"} for i in range(unread)], "red": red if isinstance(red, list) else [RED] * red,
                        "backlog": {"issues": 388, "prs": 45, "queue": 16, "yours": 19, "unread": 0, "complete": True,
                                    "changes": {"issues": -2, "prs": 1, "queue": 0, "yours": 0, "window_s": 86460}, "repos": REPOS}})
        put("fleet-health.json", {"v": 1, "observed_at": now, "failed": 0, "checks": [
            *({"status": st, "check": f"check {i}", "detail": "a detail long enough to take a second line on a phone held upright"} for i, st in enumerate(checks)),
            *({"status": "ok", "check": f"well {i}", "detail": "active"} for i in range(9))]})

        def calm(f):
            for x in f["sessions"]:
                if x["status"] in ("needs_you", "error"):
                    x.update(status="working", reason=None, error=None)
            f["sessions"][3]["task"] = "the brief given last"

        snapshot_file(snapshot, None if blocked else calm)

    for way, (width, height), inset, most, start in (
        ("upright", (390, 844), {"top": 47, "bottom": 34, "left": 0, "right": 0}, .08, .22),
        ("on its side", (844, 390), {"top": 0, "bottom": 21, "left": 47, "right": 47}, .17, .36),
    ):
        ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2, is_mobile=True, has_touch=True, reduced_motion="reduce", service_workers="block")
        wear(ctx, card_density="compact")  # the header over the smallest cards; check_look has it over the figures
        page = ctx.new_page()
        ctx.new_cdp_session(page).send("Emulation.setSafeAreaInsetsOverride", {"insets": inset})
        opened = []
        ctx.route("https://github.com/**", lambda route: (opened.append(route.request.url), route.fulfill(status=200, body="run"))[1])
        put("prefs.json", {"theme": "kourai"})
        state()
        page.goto(f"http://{addr}/")
        page.wait_for_selector("#main > .limits .entry")  # the readings come on their own, up to 5 s after the page
        tap = lambda: (page.locator("#status-open").tap(), page.wait_for_timeout(250), page.evaluate(SHEET))[2]  # noqa: E731
        for palette in ("gray", "paper"):
            put("prefs.json", {"theme": "kourai", "palette": palette})
            wait_until(page, f"document.documentElement.dataset.palette === '{palette}'", 10)
            heights = []
            for name, kw, text, counts in (
                ("all well", {}, "", ["12 working"]),
                ("warnings", {"checks": ("warn", "warn")}, "Fleet 2 warnings", ["12 working"]),
                ("blocked", {"checks": ("FAIL", "warn"), "red": 1, "blocked": True}, "CI 1 red +1", ["3 blocked", "1 error", "8 working"]),
            ):
                state(**kw)
                want = json.dumps(text)
                wait_until(page, f"document.querySelectorAll('#wall > .card').length === 16 && document.getElementById('status-open').textContent === {want} && document.querySelector('.tally').textContent.startsWith('{counts[0]}')", 15)
                page.wait_for_timeout(150)
                h = page.evaluate(HEADER)
                at = f"{way}, {palette}, {name}"
                heights.append(h["height"])
                run.check(h["share"] <= most and h["oneRow"] and h["first"] <= start, f"{at}: the header is one row, {h['share']:.0%} of the screen, and the first card starts at {h['first']:.0%}", h)
                run.check(h["clipped"] == [] and h["small"] == [] and h["hscroll"] <= 0, f"{at}: no label cut, every control 44 px", h)
                run.check(all(c["whole"] or c["out"] for c in h["counts"]) and [c["text"] for c in h["counts"] if c["whole"]][:len(counts)] == counts, f"{at}: the counts that show, show whole, the most urgent first", h["counts"])
                run.check(text in h["name"] and (text or "well" in h["name"]), f"{at}: the button names what needs a look", [h["text"], h["name"]])
                ground = h["page"] if "0)" in h["ground"].replace(" ", "") and h["ground"].startswith("rgba") else h["ground"]
                run.check(contrast(h["ink"], ground) >= 4.5, f"{at}: the button reads at AA", [h["ink"], ground])
                run.check(h["left"] >= inset["left"] and h["right"] <= width - inset["right"], f"{at}: clear of the notch", h)
                page.screenshot(path=str(shot.with_name(f"{shot.stem}-header-{name.replace(' ', '-')}-{palette}-{width}{shot.suffix}")))
            run.check(len(set(heights)) == 1, f"{way}, {palette}: the header is as tall whatever it says", heights)
        run.check(h["sticky"] == (width < 600) and h["tabs"] == (width < 600), f"{way}: the header stays only where the screen has the height for it", h)
        run.check(h["columns"] == (1 if width < 600 else 2), f"{way}: the cards fill the screen's width", h["columns"])
        run.check(not h["tabs"] or h["tab"] == str(h["cards"]), f"{way}: the Agents tab counts the cards under it", [h["tab"], h["cards"]])

        # The sheet, with a red run, a failing check and open work.
        sheet = tap()
        run.check(sheet and sheet["modal"] and sheet["reach"] == "sheet" and sheet["below"] and sheet["share"] <= .86 and sheet["focus"] == "Close" and sheet["contain"] == "contain", f"{way}: the button opens a sheet on the screen's foot, the page still in sight above it", sheet)
        run.check(sheet["dim"] == "rgba(0, 0, 0, 0.6)", f"{way}: the page behind it is dimmed", sheet["dim"])
        run.check(len(sheet["runs"]) == 1 and "tests/test_a.py:3" in sheet["runs"][0] and sheet["link"] == RED["url"], f"{way}: it holds the red run, its cause and its link", sheet)
        run.check([c.split()[0] for c in sheet["checks"]] == ["Failing", "Warning"] and sheet["folded"] == ["9 checks OK"], f"{way}: the checks that need a look, the rest folded", sheet)
        run.check(sheet["open"] == ["klepsydra read 5m ago 385 \u22122 44 +1", f"{LONG_REPO} 3 ? 1 ?"] and sheet["sum"].startswith("388 issues (\u22122)"), f"{way}: open work, the most first, each repo's change or a ? with no day of samples yet, none with nothing", [sheet["open"], sheet["sum"]])
        run.check(sheet["small"] == [] and sheet["sideways"] <= 0, f"{way}: the sheet's controls are 44 px and nothing scrolls sideways", sheet)
        page.evaluate("document.querySelector('.sheet[open] .ci-head').focus()")
        page.evaluate("document.querySelector('.sheet[open] .ci-runs li').dataset.mine = '1'")
        state(**kw, now=int(time.time()) - 60)
        snapshot_file(snapshot, lambda f: f["sessions"][0].update(prompt={"text": "a new prompt", "at": f["at"]}))
        page.wait_for_timeout(2500)
        held = page.evaluate("[document.activeElement.className, document.activeElement.closest('li')?.dataset.mine]")
        run.check(held == ["ci-head", "1"], f"{way}: a new snapshot and a later reading of the same leave the focus where it was in the sheet", held)
        # A list that changed: the focus stays on the same run, and goes to Close once that run is gone.
        other = {**RED, "url": RED["url"] + "7", "workflow": "Docs"}
        for reds, want in (([other, RED], RED["url"]), ([other], "Close")):
            state(**{**kw, "red": reds})
            first = json.dumps([r["url"] for r in reds])
            wait_until(page, f"JSON.stringify([...document.querySelectorAll('.sheet[open] .ci-runs a')].map((a) => a.href)) === JSON.stringify({first})", 15)
            held = page.evaluate("document.activeElement.href ?? document.activeElement.ariaLabel")
            run.check(held == want, f"{way}: of {len(reds)} runs now red, the focus is on {'the same one' if len(reds) > 1 else 'Close, its own gone'}", held)
        state(**kw)
        wait_until(page, f"document.querySelector('.sheet[open] .ci-runs a')?.href === {json.dumps(RED['url'])}", 15)
        faded = wait_until(page, "getComputedStyle(document.querySelector('.sheet[open]'), '::after').opacity === '1'", 5)
        run.check(sheet["hidden"] > 4 and sheet["more"] and faded, f"{way}: a fade says there is more below", sheet)
        page.evaluate("document.querySelector('.sheet[open] .sheet-body').scrollTop = 1e6")
        end = wait_until(page, "!document.querySelector('.sheet[open]').hasAttribute('data-more')", 3)
        run.check(end, f"{way}: and goes at the end", page.evaluate(SHEET))
        page.screenshot(path=str(shot.with_name(f"{shot.stem}-status-{width}{shot.suffix}")))
        shut = lambda: (page.wait_for_timeout(200), page.evaluate("[!document.querySelector('.sheet[open]'), document.activeElement.id]"))[1]  # noqa: E731
        for how, close in (
            ("its button", lambda: page.locator(".sheet[open] .sheet-close").tap()),
            ("a tap outside", lambda: page.touchscreen.tap(width / 2, 4)),
            ("Escape", lambda: page.keyboard.press("Escape")),
        ):
            if not page.evaluate(SHEET):
                tap()
            close()
            got = shut()
            run.check(got == [True, "status-open"], f"{way}: {how} closes it, and the button has the focus again", got)

        # A pull on its head: a short one springs back, a long one closes it.
        for far, want in ((40, False), (200, True)):
            if not page.evaluate(SHEET):
                tap()
            page.evaluate("""(far) => { const h = document.querySelector('.sheet[open] .sheet-head'), y = h.getBoundingClientRect().top + 10;
              h.setPointerCapture = () => {};
              for (const [type, dy] of [['pointerdown', 0], ['pointermove', far], ['pointerup', far]]) h.querySelector('h2').dispatchEvent(new PointerEvent(type, { bubbles: true, pointerId: 7, clientX: 100, clientY: y + dy })); }""", far)
            got = shut()[0]
            run.check(got == want, f"{way}: a pull of {far} px {'closes' if want else 'leaves'} the sheet", got)
            page.keyboard.press("Escape")

        # A card's title is the last brief, the orchestrator's the job of the role; the last prompt stays as it was.
        state()
        wait_until(page, "document.querySelector('.tally').textContent.startsWith('12 working')", 10)
        titles = page.evaluate("[...document.querySelectorAll('#wall > .card')].map((c) => [c.classList.contains('orchestrator'), c.querySelector('.task').textContent, c.querySelector('.said .prompt').textContent])")
        run.check([o for o, t, _ in titles if t == "Running the fleet"] == [True] and sum(t == "the brief given last" for _, t, _ in titles) == 1 and not any(said.startswith("Session: ") for *_, said in titles), f"{way}: a card's title is its task now", titles)
        ctx.close()

    # A reading in part, or one the stream can no longer bring up to date, is never "well".
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, service_workers="block")
    wear(ctx, card_density="compact")  # Full text is on the compact cards; a Comfortable one opens its session
    ctx.add_init_script("{ const Real = window.EventSource; window.EventSource = class extends Real { constructor(...a) { super(...a); window.__stream = this; } }; }")
    page = ctx.new_page()
    state()
    page.goto(f"http://{addr}/")
    said = "document.getElementById('status-open').getAttribute('aria-label')"
    run.check(wait_until(page, f"{said}?.includes('are well')", 15), "read whole, the button says CI and the fleet are well", page.evaluate(said))
    # In one step, before a snapshot can say the stream is up again.
    down, head = page.evaluate(f"(window.__stream.onerror?.(new Event('error')) ?? window.__stream.dispatchEvent(new Event('error')), [{said}, document.getElementById('status-sheet-title').textContent])")
    run.check("well" not in down and "out of date" in down and "out of date" in head, "with the stream down it no longer does, nor does its sheet", [down, head])
    state(unread=14)
    ok = wait_until(page, "document.getElementById('status-open').textContent === 'CI 14 not read'", 15)
    heads = "['ci', 'health'].map((k) => document.querySelector(`#status-sheet .${k}-title`).textContent)"
    run.check(ok and page.evaluate(heads)[0] == "CI was not fully read", "CI that could not be read is named, not passed as well, on the button and in its sheet", [page.evaluate(said), page.evaluate(heads)])
    for checks, text, want in ((("odd",), "Fleet ?", "fleet doctor: not every check was read"), (("odd", "warn"), "Fleet 1 warning", "fleet doctor: 1 warning, and not every check was read")):
        state(checks=checks)
        ok = wait_until(page, f"document.getElementById('status-open').textContent === '{text}'", 15)
        run.check(ok and page.evaluate(heads)[1] == want, f"a check this version cannot read is no all-clear: {text}", [page.evaluate(said), page.evaluate(heads)])
    # Two accounts of one label: the page shows the one the orchestrator runs on, not the one read last.
    mine, last = "00000000-0000-4000-8000-0000000000d4", "00000000-0000-4000-8000-0000000000e5"
    write_reading(folder, mine, "Personal", {"five_hour": (83, 9000), "seven_day": (84, 400_000)}, ago=600)
    write_reading(folder, last, "Personal", {"five_hour": (11, 9000), "seven_day": (12, 400_000)})

    def on_mine(f):
        for x in f["sessions"]:
            x["account"] = {"id": mine if x.get("orchestrator") else last, "label": "Personal"}

    snapshot_file(snapshot, on_mine)
    shows = "[...document.querySelectorAll('#main > .limits .pct')].map((e) => e.textContent).join(' ')"
    ok = wait_until(page, f"{shows} === '83% 84%'", 20)
    run.check(ok, "of two accounts with one label, the page shows the orchestrator's", page.evaluate(shows))
    raw = page.evaluate("fetch('/fleet.json').then((r) => r.text())")
    run.check(mine not in raw and last not in raw, "no account id reaches the phone", None)
    for account in (mine, last):
        shutil.rmtree(folder / "accounts" / account)
    state(unread=14)

    # A crashed session is counted as silent, and the fleet is not called calm for it.
    def crash(f):
        for i, x in enumerate(f["sessions"]):
            x.update(status="done" if i else "silent", reason=None, error=None)

    snapshot_file(snapshot, crash)
    ok = wait_until(page, "document.querySelector('.tally').textContent.startsWith('1 silent')", 15)
    run.check(ok and "Still water" not in page.locator(".tally").inner_text(), "a silent session is named, not called still water", page.locator(".tally").inner_text())
    snapshot_file(snapshot, lambda f: [x.update(status="done", reason=None, error=None) for x in f["sessions"]])
    run.check(wait_until(page, "document.querySelector('.tally').textContent.startsWith('Still water')", 15), "with all done it is still water", page.locator(".tally").inner_text())
    state(unread=14)
    wait_until(page, "document.querySelector('.tally').textContent.startsWith('12 working')", 15)

    # A press on the usage row shows, as the browser's own tap mark is off there.
    wait_until(page, "!document.activeViewTransition", 10)  # a press while the cards slide goes nowhere
    box = page.locator("#usage-open").bounding_box()
    look = "getComputedStyle(document.getElementById('usage-open')).backgroundColor"
    rest = page.evaluate(look)
    page.mouse.move(box["x"] + 40, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.wait_for_timeout(300)
    pressed = page.evaluate(look)
    page.mouse.up()
    run.check(pressed != rest, "a press on the usage row shows", [rest, pressed])
    page.wait_for_selector("#usage-sheet[open]")
    page.keyboard.press("Escape")

    # The last brief is the title, the session's name and its last prompt under Full text.
    card = page.locator("#wall > .card", has_text="the brief given last")
    shut = card.evaluate("(c) => c.querySelector('.named').checkVisibility()")
    card.locator(".unfold").tap()
    got = card.evaluate("(c) => [c.querySelector('.named').checkVisibility(), c.querySelector('.named').textContent, c.querySelector('.prompt').textContent]")
    fleet = snapshot_file(snapshot, None)["sessions"][3]
    run.check(not shut and got[:2] == [True, f"Session: {fleet['name']}"] and not got[2].startswith("Session:"), "a card titled by its brief keeps its name and its prompt under Full text", [shut, got])
    ctx.close()

    # Nothing read at all: no button, and nothing claims to be well.
    for f in ("ci.json", "fleet-health.json"):
        (folder / f).unlink()
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.goto(f"http://{addr}/")
    wait_until(page, "document.querySelectorAll('#wall > .card').length === 16", 15)
    gone = wait_until(page, "document.getElementById('status-open').hidden", 15)
    run.check(gone, "with no reading there is no status button", page.evaluate(HEADER))
    for width, height in ((390, 844), (700, 1000), (844, 390), (1280, 900)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(200)
        wide = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        run.check(wide <= 0, f"at {width} px, with no status button, nothing scrolls sideways", wide)
    page.close()
    for f, text in kept.items():
        if text is not None:
            (folder / f).write_text(text)


LOOK = """() => {
  const phone = innerWidth <= 600 || innerHeight <= 500;
  const shown = (e) => Boolean(e?.checkVisibility()), r = (e) => e.getBoundingClientRect();
  const wall = document.getElementById('wall');
  const cards = [...wall.querySelectorAll(':scope > .card')].map((c) => {
    const art = [...c.querySelectorAll('.look .figure, .look video')].find(shown);
    const body = [...c.querySelectorAll('.name, .task, .ask, .reply, .error')].filter((e) => shown(e) && e.textContent.trim());
    const base = c.querySelector('.actions');
    const words = body.map((e) => { const range = document.createRange(); range.selectNodeContents(e); return range.getBoundingClientRect(); });
    return {
      lead: c.classList.contains('orchestrator'), slim: c.classList.contains('slim'), loop: art?.tagName === 'VIDEO',
      figure: art ? [Math.round(r(art).width), Math.round(r(art).height)] : null,
      // The words start past the figure, or under it; it stands on the base or fades above it. On a phone the orchestrator's lie over his art (check_lead); on a tablet it may end a little over the bar.
      clear: !art || (c.matches('.orchestrator') && phone) || body.every((e) => r(e).left >= r(art).right - 14 || r(e).top >= r(art).bottom - 1),
      stands: !art || r(art).bottom >= r(base).top - (c.matches('.orchestrator') && !phone ? 40 : 1) || (c.hasAttribute('data-past') && !(c.matches('.orchestrator') && phone)),
      ask: !shown(c.querySelector('.ask')) || [...c.querySelectorAll('.ask .text, .ask .text > span')].filter(shown).every((e) => e.scrollWidth <= e.clientWidth + 1 || getComputedStyle(e).overflow === 'visible'),
      inside: words.every((w) => w.right <= r(c).right + 1), circle: shown(c.querySelector('.face')),
      gap: words.length ? Math.round(r(base).top - Math.max(...words.map((w) => w.bottom))) : 0,
      short: art ? Math.round(r(c).height) <= Math.round(r(art).height) + 60 : true,
    };
  });
  const small = [...document.querySelectorAll('button, a, input')].filter(shown).filter((b) => r(b).width < 44 || r(b).height < 44)
    .filter((b) => !b.matches('.tog, .gh, .branch')).map((b) => b.className || b.id || b.dataset.view);
  // The edge drawn round a branch (wall.css, a.branch::before) holds every line of its words, and no name is cut.
  const split = [...wall.querySelectorAll('.where a.branch')].filter(shown).filter((a) => { const t = document.createRange(); t.selectNodeContents(a.querySelector('span') ?? a); const w = t.getBoundingClientRect(), b = r(a); return w.top < b.top + 10 || w.bottom > b.bottom - 10; }).map((a) => a.textContent);
  const names = [...wall.querySelectorAll('.card:not(.slim) :is(.name, .epithet span)')].filter(shown).filter((e) => e.scrollWidth > e.clientWidth + 1).map((e) => e.textContent);
  // A character's name is one word, on one line.
  for (const e of wall.querySelectorAll('.card:not(.slim) .name')) { const t = document.createRange(); t.selectNodeContents(e); if (shown(e) && !/\\s/.test(e.textContent.trim()) && new Set([...t.getClientRects()].map((b) => Math.round(b.top))).size > 1) names.push(`${e.textContent}, broken`); }
  const heads = [...wall.querySelectorAll(':scope > .card .look .figure, :scope > .card .look video')].filter(shown).map((e) => r(e).top);
  return { split, names, first: Math.min(...heads) / innerHeight, columns: getComputedStyle(wall).gridTemplateColumns.split(' ').length, density: wall.dataset.density, cards, small, sideways: document.documentElement.scrollWidth - innerWidth, plays: [...wall.querySelectorAll('.card.orchestrator video')].some((v) => shown(v) && !v.paused) };
}"""


def opened(page, url):
    """Go to `url`, once more when Chromium drops it because this PC's network changed, and say so."""
    try:
        page.goto(url)
    except PlaywrightError as err:
        if "ERR_NETWORK_CHANGED" not in str(err):
            raise
        print("  the network changed under an open, loaded again", file=sys.stderr)
        page.goto(url)


def check_look(run, browser, addr, folder, snapshot, shot):
    """#1061: a phone opens in Comfortable, every worker's figure one size and the orchestrator's the
    largest and moving; its Settings sheet changes the cards behind it, follows the PC again row by row,
    keeps the choice in this browser alone and sends the PC nothing."""
    prefs = folder / "prefs.json"
    kept = prefs.read_text() if prefs.exists() else None
    prefs.write_text(json.dumps({"theme": "kourai", "wall_density": "compact"}))
    snapshot_file(snapshot, lambda f: f["sessions"][4]["where"].update(branch="feat/a-longer-branch-name-than-most"))
    for width, height in ((320, 640), (360, 740), (390, 844), (430, 932), (601, 900), (844, 390), (820, 1180)):
        for palette in ("gray", "paper"):
            way = f"{width}x{height} {palette}"
            ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2, is_mobile=True, has_touch=True, service_workers="block")
            if palette == "paper":
                wear(ctx, palette="paper")
            page = ctx.new_page()
            faults = []
            page.on("pageerror", lambda e: faults.append(str(e)))
            opened(page, f"http://{addr}/")
            wait_until(page, "document.querySelectorAll('#wall > .card').length === 16", 15)
            page.wait_for_timeout(600)
            s = page.evaluate(LOOK)
            run.check(s["density"] == "comfortable", f"{way}: Comfortable, whatever the PC wears", s["density"])
            run.check(s["first"] <= (.36 if height < 500 else .24 if height < 700 else .22) and s["columns"] == (2 if height < 500 else 1), f"{way}: the first figure starts as high as a compact card, and the columns fill the width", [s["first"], s["columns"]])
            full = [c for c in s["cards"] if c["figure"] and not c["slim"]]
            lead = [c["figure"][0] for c in full if c["lead"]]
            workers = {tuple(c["figure"]) for c in full if not c["lead"]}
            run.check(len(workers) == 1 and lead and lead[0] > max(w for w, _ in workers), f"{way}: one size for every worker, the orchestrator the largest", [sorted(workers), lead])
            run.check(all(c["clear"] and c["stands"] and c["inside"] and not c["circle"] for c in full), f"{way}: each figure stands on its base in place of the circle, its words beside it", full)
            run.check(all(c["ask"] for c in s["cards"]) and (width > 500 or max(c["gap"] for c in s["cards"] if not c["slim"]) <= 48), f"{way}: what waits for an answer reads whole, and no card has an empty row", [(c["ask"], c["gap"]) for c in s["cards"]])
            run.check(s["small"] == [] and s["sideways"] <= 0, f"{way}: every control 44 px, nothing sideways", [s["small"], s["sideways"]])
            run.check(s["split"] == [] and s["names"] == [], f"{way}: a branch's edge goes round all its lines, and no name is cut", [s["split"], s["names"]])
            run.check(wait_until(page, f"({LOOK})().plays", 5), f"{way}: the orchestrator moves", None)
            run.check(faults == [], f"{way}: no error", faults)
            page.screenshot(path=str(shot.with_name(f"{shot.stem}-look-{width}-{palette}{shot.suffix}")))
            ctx.close()

    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, service_workers="block")
    asked = []
    ctx.on("request", lambda r: asked.append((r.method, r.url.split(addr, 1)[-1])))
    page = ctx.new_page()
    page.goto(f"http://{addr}/")
    wait_until(page, "document.querySelectorAll('#wall > .card').length === 16", 15)
    page.locator(".phone-tabs .look-open").tap()
    page.wait_for_timeout(500)
    sheet = page.evaluate("""() => {
      const d = document.getElementById('look-sheet'), r = d.getBoundingClientRect();
      const small = [...d.querySelectorAll('button, input')].filter((b) => { const x = b.getBoundingClientRect(), t = b.matches('.tog') ? 14 : 0; return x.width < 44 || x.height + t < 44; }).map((b) => b.className || b.textContent);
      return { open: d.open, top: r.top / innerHeight, rows: [...d.querySelectorAll('.look-row')].map((s) => [s.dataset.row, s.querySelector('.look-label').textContent, s.querySelector('.look-same').getAttribute('aria-pressed')]),
        checked: [...d.querySelectorAll('.type-seg [aria-checked="true"]')].map((b) => b.textContent), small, side: d.querySelector('.sheet-body').scrollWidth - d.querySelector('.sheet-body').clientWidth };
    }""")
    run.check(sheet["open"] and sheet["top"] >= 0.4, "the sheet covers the lower part of the screen", sheet)
    run.check(sheet["rows"] == [["palette", "Palette", "true"], ["card_density", "Density", "false"], ["character_theme", "Character set", "true"], ["character_motion", "Animated characters", "true"]],
              "the desktop's four rows, all but Density the same as the PC", sheet["rows"])
    run.check(sheet["checked"] == ["Comfortable"] and sheet["small"] == [] and sheet["side"] <= 0, "Comfortable is on, each control 44 px, nothing sideways", sheet)
    page.screenshot(path=str(shot.with_name(f"{shot.stem}-look-sheet{shot.suffix}")))
    before = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--wall-bg')")
    page.locator("#look-sheet [data-row='palette'] .choice-cards [role='radio'][aria-checked='false']").nth(1).tap()
    page.locator("#look-sheet [data-row='card_density'] [data-value='compact']").tap()
    page.locator("#look-sheet [data-row='character_theme'] [data-value='dicebear']").tap()
    page.locator("#look-sheet [data-row='character_motion'] .tog").tap()
    worn = wait_until(page, "document.documentElement.dataset.theme === 'dicebear' && document.getElementById('wall').dataset.density === 'compact'", 10)
    after = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--wall-bg')")
    run.check(worn and after != before, "each choice shows on the cards at once, under the open sheet", [worn, before, after])
    choices = page.evaluate("JSON.parse(localStorage.getItem('klepsydra.phone.look'))")
    prefs.write_text(json.dumps({"theme": "professions", "wall_density": "comfortable", "palette": "ocean"}))
    snapshot_file(snapshot, lambda f: f["sessions"][3].update(title="a snapshot after the PC changed"))
    wait_until(page, "document.body.textContent.includes('a snapshot after the PC changed')", 10)
    held = page.evaluate("[document.documentElement.dataset.theme, document.getElementById('wall').dataset.density]")
    run.check(held == ["dicebear", "compact"], "a change on the PC leaves this phone's own look", held)
    page.reload()
    again = wait_until(page, "document.documentElement.dataset.theme === 'dicebear' && document.getElementById('wall').dataset.density === 'compact'", 15)
    run.check(again and choices["character_motion"] is False, "the choice is kept when the page opens again", [again, choices])
    page.locator(".phone-tabs .look-open").tap()
    for row in ("palette", "card_density", "character_theme", "character_motion"):
        page.locator(f"#look-sheet [data-row='{row}'] .look-same").tap()
    back = wait_until(page, "document.documentElement.dataset.theme === 'professions' && document.getElementById('wall').dataset.density === 'comfortable'", 10)
    run.check(back, "Same as PC gives each row back", page.evaluate("[document.documentElement.dataset.theme, document.getElementById('wall').dataset.density]"))
    told = [a for a in asked if a[0] != "GET" or "?" in a[1]]
    run.check(told == [], "the page tells the PC nothing", told)
    ctx.close()

    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, service_workers="block", reduced_motion="reduce")
    ctx.add_init_script("Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('blocked', 'SecurityError'); } })")
    page = ctx.new_page()
    faults = []
    page.on("pageerror", lambda e: faults.append(str(e)))
    page.goto(f"http://{addr}/")
    ok = wait_until(page, "document.querySelectorAll('#wall > .card').length === 16", 15)
    page.wait_for_timeout(1500)
    s = page.evaluate(LOOK)
    run.check(ok and faults == [] and s["density"] == "comfortable", "with storage blocked the page opens at the start, with no error", [ok, faults, s["density"]])
    run.check(not s["plays"], "a phone that asks for reduced motion has a still orchestrator", s["plays"])
    ctx.close()
    prefs.write_text(kept) if kept is not None else prefs.unlink()


LEAD = """() => {
  const r = (e) => e.getBoundingClientRect(), shown = (e) => Boolean(e?.checkVisibility()) && r(e).width > 0;
  const seen = (c) => {
    const art = [...c.querySelectorAll('.look .figure, .look video')].find(shown), a = r(art), foot = Math.min(a.bottom, r(c.querySelector('.actions')).top);
    return { wide: Math.round(a.width), share: Math.round(100 * a.width / r(c).width), tall: Math.round(foot - a.top), short: Math.round(r(c.querySelector('.actions')).top - a.bottom), art };
  };
  const full = [...document.querySelectorAll('#wall > .card.has-stand:not(.slim)')], c = full.find((e) => e.matches('.orchestrator'));
  const { art, ...him } = seen(c), a = r(art), style = getComputedStyle(c), hx = Number(style.getPropertyValue('--stand-hx')), hy = Number(style.getPropertyValue('--stand-hy'));
  // His face: a tenth of the art's height to each side of the head's middle, which the theme gives.
  const x = a.left + hx * a.width, y = a.top + hy * a.height, half = a.height / 10;
  const words = [...c.querySelectorAll('.name, .marks, .epithet span, .task, .repo, a.branch span, .browser-chip span, .ask .text > span, .prompt, .reply, .error, .wrapup')].filter((e) => shown(e) && e.textContent.trim());
  const lines = words.flatMap((e) => { const t = document.createRange(); t.selectNodeContents(e); return [...t.getClientRects()].filter((b) => b.width && b.top < r(e).bottom - 2).map((b) => ({ e, b })); });
  // Each word's place, scrolled to: what a finger there would meet is the word, not the figure or the bar.
  const under = lines.filter(({ e, b }) => { scrollTo(0, b.top - innerHeight / 2); const t = document.createRange(); t.selectNodeContents(e); const now = [...t.getClientRects()].find((n) => n.width === b.width && n.left === b.left) ?? b;
    const top = document.elementsFromPoint(b.left + b.width / 2, now.top + now.height / 2).find((n) => n === c || n.closest('.look, .actions') || e.contains(n)); return !top || !e.contains(top); }).map(({ e }) => e.className || e.parentElement.className);
  scrollTo(0, 0);
  const small = [...c.querySelectorAll('button, a')].filter(shown).filter((b) => r(b).width < 44 || r(b).height < 44).map((b) => b.className);
  return { him, still: art.tagName === 'IMG' || art.paused, workers: full.filter((e) => e !== c).map((e) => { const { art: _, ...w } = seen(e); return w; }),
    said: words.map((e) => e.className || e.parentElement.className), under, small,
    face: lines.filter(({ b }) => b.left < x + half * .7 && b.right > x - half * .7 && b.top < y + half && b.bottom > y - half).map(({ e }) => e.className || e.parentElement.className),
    out: lines.filter(({ b }) => b.right > r(c).right || b.left < r(c).left).map(({ e }) => e.className), over: Math.round(r(c).top - a.top),
    sideways: document.documentElement.scrollWidth - innerWidth };
}"""

# What lies over his art on his card, each in its own ink, as `ringed` looks for it: the words, and the icons beside them.
LEAD_WORDS = ".name, .epithet span, .task, .repo, a.branch span, .browser-chip span, .ask .text > span, .reply, .error, .wrapup"
LEAD_ICONS = ".meta svg, .ask svg"


def lead_pictures(page):
    """The words and icons on the orchestrator's card and where they are, a picture of it as it is, and one of them alone."""
    card = page.locator(".card.orchestrator").bounding_box()
    top, end = max(card["y"], 0), min(card["y"] + card["height"], page.viewport_size["height"])  # a card held sideways may pass the screen
    clip = {"x": card["x"], "y": top, "width": card["width"], "height": end - top}
    texts = page.evaluate("""([q, left, top]) => { const c = document.querySelector('.card.orchestrator'), g = document.createElement('canvas').getContext('2d');
      const drawn = (e) => { const shape = e.querySelector('.shape'); g.fillStyle = shape ? getComputedStyle(shape).fill : getComputedStyle(e).color; g.fillRect(0, 0, 1, 1); return [...g.getImageData(0, 0, 1, 1).data].slice(0, 3); }; // whatever space the colour is written in
      return [...c.querySelectorAll(q)].filter((e) => e.checkVisibility() && (e.matches('svg') || e.textContent.trim())).map((e) => { const r = e.getBoundingClientRect(); return {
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


def lead_says(**says):
    """The demo fleet with the orchestrator first, five helpers and one more, saying `says`; two workers' cards are long."""
    def change(fleet):
        him, *rest = fleet["sessions"]
        at = fleet["at"]
        him.update(status="working", reason=None, name="Running the fleet", remote_url=REMOTE, browser=True, touched=[], prompt=None, background={"agents": 1, "shells": 5})
        him["face"] = says.get("face", him["face"])
        him["where"].update(worktree=says.get("worktree"), branch=f"feat/{says['worktree']}" if "worktree" in says else "main")
        him.update({k: {"text": v, "at": at - 60} if k == "reply" else v for k, v in says.items() if k not in ("alone", "worktree", "face", "wrapup")})
        rest[0]["name"] = rest[2]["name"] = "A brief long enough to fill the four lines a worker's card gives its title, with some to spare"
        fleet["sessions"] = [him] if says.get("alone") else [him, *rest]
        if says.get("wrapup"):
            with_wrapup(fleet)
        else:
            fleet.pop("wrapup", None)
    return change


LEAD_SAYS = {
    "short news": {"reply": "All green."},
    "long news": {"reply": LONG},
    "a question": {"reply": LONG, "status": "needs_you", "reason": f"approve {MCP_TOOL}", "worktree": "comfortable-density-four-and-eight"},
    "an error": {"reply": LONG, "status": "error", "reason": "overloaded", "error": "API Error: 529 overloaded_error, tried three times. " * 3},
    "no workers": {"reply": LONG, "alone": True},
    "a wrap-up": {"reply": LONG, "wrapup": True},
    "Athena": {"reply": LONG, "face": "bf_emma"},  # the palest art under the same words
}
LEAD_READ = ("long news", "a question", "an error", "a wrap-up", "Athena")  # what is read pixel by pixel, at two sizes


def check_lead(run, browser, addr, folder, snapshot, shot):
    """#1155: on a phone the orchestrator is the largest figure on the page and stands on his card's bar whatever the card holds,
    moving or still, upright and on its side; every word on the card lies over his art and reads, and none lies on his face."""
    prefs = folder / "prefs.json"
    kept = prefs.read_text() if prefs.exists() else None
    prefs.write_text(json.dumps({"theme": "kourai", "wall_density": "comfortable"}))
    for width, height in ((360, 740), (390, 844), (430, 932), (667, 375), (844, 390), (932, 430)):
        for still in (False, True):
            ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2, is_mobile=True, has_touch=True, service_workers="block", bypass_csp=True, reduced_motion="reduce" if still else "no-preference")
            if still:
                wear(ctx, palette="paper")
            page = ctx.new_page()
            for name, says in LEAD_SAYS.items():
                if name in ("a wrap-up", "Athena") and width not in (390, 844):
                    continue
                way = f"{width}x{height}{' still, paper' if still else ''}, {name}"
                served = served_fleet(addr, snapshot_file(snapshot, lead_says(**says)))
                there = f"document.querySelectorAll('#wall > .card').length === {1 if says.get('alone') else 16} && document.querySelector('.card.orchestrator.has-stand:not(.slim) .reply')?.textContent.startsWith({json.dumps(says['reply'][:9])})"
                opened(page, f"http://{addr}/")
                if not served or not wait_until(page, there, 15):
                    opened(page, f"http://{addr}/")
                    if not served or not wait_until(page, there, 15):
                        run.check(False, f"{way}: his card is there", [served] + page.evaluate("[...document.querySelectorAll('#wall > .card')].map((c) => c.className)"))
                        continue
                if not still:  # his loop starts once it is loaded; one that never does fails below
                    wait_until(page, "[...document.querySelectorAll('.card.orchestrator video')].some((v) => v.checkVisibility() && !v.paused)", 10)
                page.wait_for_timeout(400)
                page.add_style_tag(content='.card.orchestrator :is(*, ::before, ::after) { pointer-events: auto !important; }')  # so the figure and the shade count too
                s = page.evaluate(LEAD)
                low = 45 if (width, name) == (360, "a question") else 1  # there his card is all words, and the last of them pass under his feet
                run.check(s["him"]["short"] <= low, f"{way}: he stands on the bar, no empty band under him", s["him"])
                run.check(all(s["him"]["wide"] > w["wide"] and s["him"]["tall"] > w["tall"] for w in s["workers"]) and bool(s["workers"]) != bool(says.get("alone")), f"{way}: he is wider and taller than any worker", [s["him"], s["workers"]])
                him, others = (88, 44) if width <= 430 else (80, 40) if width == 844 else (36, 20)
                run.check(s["him"]["share"] >= him and all(w["share"] >= others for w in s["workers"]), f"{way}: near the PC's shares, he takes {him}% of his card's width or more and a worker {others}%", [s["him"], s["workers"]])
                run.check(s["over"] >= (-33 if name == "a question" else 0) and s["face"] == [], f"{way}: his head is over the card's edge, or near it past a long question, and no word lies on his face", [s["over"], s["face"]])
                run.check(s["under"] == [] and s["out"] == [] and {"name", "marks", "task", "repo", "reply"} <= {k.split()[0] for k in s["said"]}, f"{way}: every word on his card is over the figure and inside the card", s)
                run.check(s["small"] == [] and s["sideways"] <= 0, f"{way}: his controls are 44 px, nothing sideways", [s["small"], s["sideways"]])
                run.check(s["still"] == still, f"{way}: {'a still' if still else 'moving'}", s["still"])
                if width in (390, 844) and name in LEAD_READ:
                    got = ringed(page) if still else None
                    page.emulate_media(reduced_motion="reduce")  # the same picture both times it is read
                    page.wait_for_timeout(200)
                    got = got or ringed(page)
                    page.emulate_media(reduced_motion="reduce" if still else "no-preference")
                    words, icons = ({k: v for k, v in got.items() if k.endswith(" icon") == drawn} for drawn in (False, True))
                    run.check(len(words) >= 7 and all(v and v >= (3 if k == "name" else 4.5) for k, v in words.items()), f"{way}: each word keeps 4.5:1 (the name 3:1) against what touches its letters", words)
                    # The sign beside a question is one orange in every scheme, with an edge of the card's colour: on a light card that is 2.09, art or none, and the words say it.
                    run.check(len(icons) == (5 if name == "a question" else 4) and all(v and v >= (2 if still and k == "mark icon" else 3) for k, v in icons.items()), f"{way}: each icon keeps 3:1 against what touches it", icons)
            page.screenshot(path=str(shot.with_name(f"{shot.stem}-lead-{width}{'-still' if still else ''}{shot.suffix}")))
            ctx.close()

    # Any of the cast may hold the role: each one's name is on one line, 5 px short of the column's end, also in two narrow
    # columns, beside a notch, and where the reader's text is a third larger.
    served = served_fleet(addr, snapshot_file(snapshot, lead_says(**LEAD_SAYS["long news"])))
    ctx = browser.new_context(viewport={"width": 390, "height": 740}, is_mobile=True, has_touch=True, service_workers="block", bypass_csp=True, reduced_motion="reduce")
    page = ctx.new_page()
    opened(page, f"http://{addr}/")
    run.check(served and wait_until(page, "document.querySelector('.card.orchestrator.has-stand')", 15), "his card is there to try the names on")
    inset = ctx.new_cdp_session(page)
    cast = [c["name"] for c in THEMES["kourai"]["characters"].values()]
    for scale in (100, 130):
        page.add_style_tag(content=f"html {{ -webkit-text-size-adjust: {scale}% !important; }}")
        tight = []
        for width, notch in [(w, 0) for w in (300, 320, 360, 390, 430, *range(640, 750, 10), 780, 844)] + [(812, 50), (844, 47), (852, 59)]:
            page.set_viewport_size({"width": width, "height": 740 if width <= 430 else 375})
            inset.send("Emulation.setSafeAreaInsetsOverride", {"insets": {"left": notch, "right": notch}})
            page.wait_for_timeout(150)
            tight += [[width, notch, *t] for t in page.evaluate("""(cast) => { const n = document.querySelector('.card.orchestrator .name'), was = n.textContent, t = document.createRange();
              const left = cast.map((name) => { n.textContent = name; t.selectNodeContents(n); const b = [...t.getClientRects()]; return [name, b.length, Math.round(10 * (n.getBoundingClientRect().right - Math.max(...b.map((r) => r.right)))) / 10]; });
              n.textContent = was; return left.filter(([, lines, spare]) => lines > 1 || spare < 5); }""", cast)]
        run.check(len(cast) == 16 and tight == [], f"every name fits his card's column on one line, with room, at 300 to 852 px and text at {scale}%", tight)
    ctx.close()
    prefs.write_text(kept) if kept is not None else prefs.unlink()
    snapshot_file(snapshot)


def check_look_edges(run, browser, addr, folder, snapshot, shot):
    """#1061's look where it is easy to miss: before the PC says a word, with a character set that will not
    load, beside a notch, and a choice that is the PC's own today."""
    prefs = folder / "prefs.json"
    kept = prefs.read_text() if prefs.exists() else None
    prefs.write_text(json.dumps({"theme": "kourai", "wall_density": "auto", "palette": "forest"}))
    snapshot_file(snapshot)
    phone = {"device_scale_factor": 2, "is_mobile": True, "has_touch": True, "service_workers": "block", "reduced_motion": "reduce"}
    ready = "document.querySelectorAll('#wall > .card').length === 16"

    ctx = browser.new_context(viewport={"width": 390, "height": 844}, **phone)
    wear(ctx, palette="paper", character_theme="dicebear", card_density="compact")
    ctx.route("**/events", lambda route: route.abort())
    page = ctx.new_page()
    page.goto(f"http://{addr}/")
    own = wait_until(page, "document.documentElement.dataset.palette === 'paper' && document.documentElement.dataset.theme === 'dicebear'", 10)
    run.check(own, "this phone's own palette and characters are worn with no word from the PC", page.evaluate("({ ...document.documentElement.dataset })"))
    ctx.close()

    for theme, width in (("professions", 320), ("professions", 390), ("dicebear", 360)):
        ctx = browser.new_context(viewport={"width": width, "height": 740}, **phone)
        wear(ctx, character_theme=theme)
        page = ctx.new_page()
        page.goto(f"http://{addr}/")
        worn = wait_until(page, f"{ready} && document.documentElement.dataset.theme === '{theme}'", 15)
        page.wait_for_timeout(400)
        s = page.evaluate(LOOK)
        run.check(worn and s["names"] == [] and s["sideways"] <= 0, f"{theme} at {width} px: every name and title whole", [worn, s["names"], s["sideways"]])
        at = page.evaluate("""() => { const c = document.querySelector('#wall > .card:not(.slim)'); return [parseFloat(getComputedStyle(c.querySelector('.herald')).left), parseFloat(getComputedStyle(c.querySelector('header')).paddingLeft)]; }""")
        run.check(at[0] == at[1], f"{theme} at {width} px: an arrival is said where the name comes", at)
        ctx.close()

    ctx = browser.new_context(viewport={"width": 390, "height": 844}, **phone)
    page = ctx.new_page()
    page.goto(f"http://{addr}/")
    wait_until(page, ready, 15)
    page.locator(".phone-tabs .look-open").tap()
    prefs.write_text(json.dumps({"theme": "professions", "wall_density": "auto", "palette": "forest"}))
    wait_until(page, "document.documentElement.dataset.theme === 'professions'", 15)
    page.wait_for_timeout(100)
    on = page.evaluate("document.querySelector(\"#look-sheet [data-row='character_theme'] [aria-checked='true']\")?.dataset.value")
    run.check(on == "professions", "an open sheet follows the PC to another character set", on)
    prefs.write_text(json.dumps({"theme": "kourai", "wall_density": "auto", "palette": "forest"}))
    ctx.close()

    ctx = browser.new_context(viewport={"width": 390, "height": 844}, **phone)
    ctx.route("**/themes/dicebear.json*", lambda route: route.abort())
    page = ctx.new_page()
    page.goto(f"http://{addr}/")
    wait_until(page, ready, 15)
    page.locator(".phone-tabs .look-open").tap()
    page.wait_for_timeout(400)
    seen = page.evaluate("""() => { const on = document.querySelector("#look-sheet .choice-cards [aria-checked='true']"), r = on.getBoundingClientRect(); return [on.dataset.value, r.left >= 0 && r.right <= innerWidth]; }""")
    run.check(seen == ["forest", True], "the palettes open on the one worn", seen)
    row = "#look-sheet [data-row='character_theme']"
    state = f"""() => {{ const row = document.querySelector("{row}"); return [row.querySelector("[aria-checked='true']")?.dataset.value, row.querySelector('.look-note').textContent, row.querySelector('.look-same').getAttribute('aria-pressed'), document.documentElement.dataset.theme]; }}"""
    page.locator(f"{row} [data-value='kourai']").tap()
    run.check(page.evaluate(state) == ["kourai", "", "false", "kourai"], "a tap on the PC's own choice makes it this phone's", page.evaluate(state))
    page.locator(f"{row} [data-value='dicebear']").tap()
    wait_until(page, f"({state})()[1] !== ''", 10)
    got = page.evaluate(state)
    run.check(got[0] == "kourai" and got[1].startswith("Not switched") and got[3] == "kourai", "a character set that does not load says so, and the one worn is checked", got)
    page.locator(f"{row} [data-value='professions']").tap()
    wait_until(page, "document.documentElement.dataset.theme === 'professions'", 10)
    page.wait_for_timeout(200)
    run.check(page.evaluate(state) == ["professions", "", "false", "professions"], "and the next that does takes the words away", page.evaluate(state))
    ctx.close()

    ctx = browser.new_context(viewport={"width": 844, "height": 390}, **phone)
    page = ctx.new_page()
    ctx.new_cdp_session(page).send("Emulation.setSafeAreaInsetsOverride", {"insets": {"top": 0, "bottom": 21, "left": 59, "right": 59}})
    page.goto(f"http://{addr}/")
    wait_until(page, ready, 15)
    page.locator(".look-open:visible").first.tap()
    page.wait_for_timeout(400)
    ends = page.evaluate("[...document.querySelectorAll('#look-sheet :is(.sheet-close, .look-same, .seg)')].map((e) => Math.round(e.getBoundingClientRect().right))")
    run.check(len(ends) >= 6 and max(ends) <= 844 - 59, "on its side the sheet's controls are clear of the notch", ends)
    ctx.close()

    # Safari gets the copy whose alpha it draws. This Chromium cannot play it, so it also shows a browser that fails: the still stays.
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, **{**phone, "reduced_motion": "no-preference"})
    ctx.add_init_script("""for (const [k, v] of Object.entries({ userAgentData: undefined, vendor: "Apple Computer, Inc.", platform: "iPhone" })) Object.defineProperty(Navigator.prototype, k, { get: () => v, configurable: true });""")
    page = ctx.new_page()
    said = []
    page.on("console", lambda m: said.append(m.text) if "idle loop" in m.text else None)
    page.goto(f"http://{addr}/")
    wait_until(page, f"{ready} && document.querySelector('.card.orchestrator video.loop source')", 15)
    page.wait_for_timeout(600)
    got = page.evaluate("""() => { const v = document.querySelector('.card.orchestrator video.loop'), s = [...v.querySelectorAll('source')]; return [s.map((e) => e.src.split('/').pop()), s[0]?.type, v.poster.split('/').pop(), v.paused]; }""")
    run.check(got == [["hephaestus-idle.mp4"], 'video/mp4; codecs="hvc1"', "hephaestus-idle.webp", True], "an iPhone's Safari gets HEVC with alpha, over the still", got)
    run.check(len(said) == 1, "a copy that cannot play is said once", said)
    ctx.close()
    prefs.write_text(kept) if kept is not None else prefs.unlink()


def start_server(snapshot):
    subprocess.run(
        ["cargo", "build", "-q", "-p", "klepsydra-fleet", "--example", "phone"],
        cwd=TAURI,
        check=True,
    )
    exe = TAURI / "target/debug/examples/phone"
    proc = subprocess.Popen(
        [str(exe), str(ROOT / "src"), str(snapshot), "0"],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "KLEPSYDRA_DIR": str(snapshot.parent / "klepsydra")},
    )
    line = proc.stdout.readline().strip()
    if not line.startswith("listening on "):
        proc.kill()
        raise SystemExit(f"the phone example did not start: {line!r}")
    return proc, line.removeprefix("listening on ")


def wait_until(page, expr, timeout_s):
    """Poll `expr` in the page until it is truthy or `timeout_s` passes; its
    last value. (A string predicate in wait_for_function can need eval, which
    the server's CSP refuses.)"""
    end = time.monotonic() + timeout_s
    while True:
        got = page.evaluate(expr)
        if got or time.monotonic() > end:
            return got
        time.sleep(0.1)


def hold_stream(addr):
    """Open /events and keep it, holding one of the server's stream slots."""
    host, port = addr.rsplit(":", 1)
    sock = socket.create_connection((host, int(port)))
    sock.sendall(f"GET /events HTTP/1.1\r\nHost: {addr}\r\nAccept: text/event-stream\r\n\r\n".encode())
    assert sock.recv(64).startswith(b"HTTP/1.1 200"), "a stream slot"
    return sock


LAYOUT = """() => {
  const wall = document.getElementById('wall');
  const cards = [...wall.querySelectorAll(':scope > .card')];
  const r = (el) => el.getBoundingClientRect();
  const shown = (el) => el.checkVisibility() && r(el).width > 0 && r(el).height > 0;
  const controls = [...document.querySelectorAll('a[href], button, input, [role=menuitem]')].filter(shown);
  return {
    served: document.documentElement.classList.contains('served'),
    density: wall.dataset.density,
    cards: cards.length,
    lefts: [...new Set(cards.map((c) => Math.round(r(c).left)))],
    widths: [...new Set(cards.map((c) => Math.round(r(c).width)))],
    tones: cards.map((c) => [...c.classList].find((k) => k.startsWith('tone-'))),
    hscroll: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    small: controls.filter((c) => r(c).width < 44 || r(c).height < 44).map((c) => `${c.className || c.tagName} ${Math.round(r(c).width)}x${Math.round(r(c).height)}`),
    desktop: [...document.querySelectorAll(%s)].filter(shown).map((c) => c.className || c.id),
    remotes: [...document.querySelectorAll('a.remote')].filter(shown).map((a) => a.href),
    needs: document.querySelector('.tally .t-needs b')?.textContent,
  };
}""" % json.dumps(DESKTOP)

RED = {"repo": "pharos", "workflow": "CI", "branch": "main", "pr": None, "conclusion": "failure",
       "url": "https://github.com/ajbarea/pharos/actions/runs/5", "failing": {"job": "test", "step": "pytest"},
       "triage": {"state": "done", "cause": "a test fails", "location": "tests/test_a.py:3"}}
LONG_REPO = "a-repository-name-long-enough-to-need-breaking-somewhere"
# Most first; one with nothing open is no row; a change only where one is known.
REPOS = [{"repo": "quiet", "issues": 0, "prs": 0, "issues_change": 0, "prs_change": 0},
         {"repo": LONG_REPO, "issues": 3, "prs": 1},
         {"repo": "klepsydra", "issues": 385, "prs": 44, "issues_change": -2, "prs_change": 1, "behind_s": 300}]

# The one-row header: what shows whole, what wrapped out of it, and where the page starts under it.
HEADER = """() => {
  const r = (e) => e.getBoundingClientRect(), css = (e, p) => getComputedStyle(e)[p];
  const bar = document.querySelector('.bar'), tally = document.querySelector('.tally'), open = document.getElementById('status-open');
  const inset = parseFloat(css(bar, 'paddingTop')) - parseFloat(css(bar, 'paddingBottom'));
  const row = r(tally), counts = [...tally.children].map((e) => ({ text: e.textContent, whole: r(e).top >= row.top - .5 && r(e).bottom <= row.bottom + .5 && r(e).right <= row.right + .5, out: r(e).top >= row.bottom - .5 }));
  const controls = [...bar.querySelectorAll('button')].filter((b) => b.checkVisibility());
  return {
    text: open.textContent, name: open.getAttribute('aria-label'), tone: open.dataset.tone, news: open.hasAttribute('data-news'),
    height: Math.round(r(bar).height - inset), share: (r(bar).height - inset) / innerHeight, sticky: css(bar, 'position') === 'sticky',
    counts, clipped: controls.filter((b) => !b.matches('.vs-seg')).filter((b) => b.scrollWidth > b.clientWidth || b.scrollHeight > b.clientHeight).map((b) => b.id),
    small: controls.concat(document.getElementById('usage-open')).filter((b) => r(b).width < 44 || r(b).height < 44).map((b) => b.id),
    oneRow: controls.every((b) => r(b).top < row.bottom && r(b).bottom > row.top),
    first: r(document.querySelector('#wall > .card')).top / innerHeight,
    left: Math.min(r(tally).left, r(document.querySelector('.limits .entry')).left, r(document.querySelector('#wall > .card')).left),
    right: Math.max(...controls.map((b) => r(b).right), ...[...document.querySelectorAll('#wall > .card')].map((c) => r(c).right)),
    ink: css(open, 'color'), ground: css(open, 'backgroundColor'), page: css(document.body, 'backgroundColor'),
    hscroll: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    columns: css(document.getElementById('wall'), 'gridTemplateColumns').split(' ').length,
    tab: document.querySelector('#phone-tabs [data-view="agents"] .pt-count').textContent,
    cards: document.querySelectorAll('#wall > .card').length,
    tabs: document.getElementById('phone-tabs').checkVisibility(),
  };
}"""
SHEET = """() => {
  const r = (e) => e.getBoundingClientRect(), d = document.querySelector('.sheet[open]');
  if (!d) return null;
  const body = d.querySelector('.sheet-body'), shown = (e) => e.checkVisibility(), text = (q) => [...d.querySelectorAll(q)].filter(shown).map((e) => e.innerText.replace(/\\s+/g, ' ').trim());
  const x = innerWidth / 2;
  return {
    modal: d.matches(':modal'), dim: getComputedStyle(d, '::backdrop').backgroundColor, focus: document.activeElement.getAttribute('aria-label'),
    below: r(d).bottom === innerHeight, share: r(d).height / innerHeight, title: d.querySelector('h2').textContent,
    more: d.hasAttribute('data-more'), hidden: Math.round(body.scrollHeight - body.clientHeight - body.scrollTop), fade: getComputedStyle(d, '::after').opacity,
    contain: getComputedStyle(body).overscrollBehaviorY, sideways: body.scrollWidth - body.clientWidth,
    reach: document.elementFromPoint(x, 4)?.closest('.sheet') ? 'sheet' : 'page',
    small: [...d.querySelectorAll('button, a, summary')].filter(shown).filter((b) => r(b).width < 44 || r(b).height < 44).map((b) => b.className || b.tagName),
    runs: text('.ci-runs li'), link: d.querySelector('.ci-head')?.getAttribute('href'),
    checks: text('.sheet-body #health > .health-checks li'), folded: text('summary'), open: text('.backlog-table tbody tr'), sum: text('.open-sum')[0],
  };
}"""

# What the gauges show: each row's words, its ring, and the colours to judge.
GAUGES = """() => {
  const limits = document.querySelector('#main > .limits');
  const sheet = document.getElementById('usage-sheet');
  const css = (el, p) => el && getComputedStyle(el)[p];
  const rows = [...sheet.querySelectorAll('.limit-rows > li')].map((li) => {
    const fill = li.querySelector('.ring-fill');
    const r = li.getBoundingClientRect();
    return {
      text: ['pct', 'sub', 'label'].map((k) => li.querySelector('.' + k).firstChild.textContent).join(' '), // less the Route badge
      said: li.querySelector('.spoken').textContent,
      hidden: li.querySelector('.row').getAttribute('aria-hidden'),
      ring: fill.style.visibility !== 'hidden' && li.querySelector('.ring').checkVisibility(),
      dash: fill.style.strokeDasharray,
      stroke: css(fill, 'stroke'),
      track: css(li.querySelector('.ring-track'), 'stroke'),
      pct: css(li.querySelector('.pct'), 'color'),
      sub: css(li.querySelector('.sub'), 'color'),
      label: css(li.querySelector('.label'), 'color'),
      box: [r.left, r.right, r.top, r.bottom].map(Math.round),
      old: li.hasAttribute('data-old'),
    };
  });
  const bar = document.querySelector('.bar');
  return {
    shown: limits.checkVisibility(),
    inBar: bar.contains(limits),
    region: [limits.tagName, limits.getAttribute('aria-label')],
    wait: limits.querySelector('.limit-wait').checkVisibility() ? limits.querySelector('.limit-wait').textContent : null,
    rows,
    page: [...limits.querySelectorAll('.limit-rows > li')].map((li) => li.querySelector('.label').textContent),
    ground: css(sheet, 'backgroundColor'),
    barHeight: Math.round(bar.getBoundingClientRect().height),
    scheme: css(document.documentElement, 'colorScheme'),
    width: innerWidth,
  };
}"""


def gauges(page):
    """GAUGES, read with the Usage sheet open: every account's rows are there. With none to open, as the page is."""
    opened = page.locator("#usage-open").is_visible()
    if opened:
        page.locator("#usage-open").tap()
        page.wait_for_timeout(300)
    g = page.evaluate(GAUGES)
    if opened:
        page.keyboard.press("Escape")
    return g


def rgb(c):
    return [int(x) for x in c[c.index("(") + 1:c.index(")")].split(",")[:3]]


def contrast(a, b):
    def lum(c):
        ch = [v / 255 for v in rgb(c)]
        ch = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in ch]
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
    hi, lo = sorted([lum(a), lum(b)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def check_gauges(run, page, scheme, worn="dark"):
    """The demo gauges with the phone set to `scheme`, on a `worn` palette: words at 4.5:1, the ring's fill at 3:1 on the page and its track."""
    page.emulate_media(color_scheme=scheme)
    page.wait_for_timeout(100)
    g = gauges(page)
    run.check(g["scheme"] == worn, f"{scheme}: the wall stays {worn}, and says so to the browser", g["scheme"])
    low = []
    for row in g["rows"]:
        for k in ("pct", "sub", "label"):
            if contrast(row[k], g["ground"]) < 4.5:
                low.append((row["text"], k, round(contrast(row[k], g["ground"]), 2)))
        for k in ("ground", "track"):
            against = g["ground"] if k == "ground" else row["track"]
            if row["ring"] and contrast(row["stroke"], against) < 3:
                low.append((row["text"], f"ring on {k}", round(contrast(row["stroke"], against), 2)))
    run.check(g["rows"] and low == [], f"{scheme}: every gauge reads at AA", low or g)
    return g


def main() -> int:
    shot = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(tempfile.gettempdir()) / "klepsydra-phone-390x844.png"
    run = Run()
    with tempfile.TemporaryDirectory(prefix="klepsydra-phone-") as tmp:
        snapshot = pathlib.Path(tmp) / "fleet.json"
        fleet = snapshot_file(snapshot)
        write_clip(pathlib.Path(tmp) / "klepsydra")
        needs = sum(s["status"] == "needs_you" for s in fleet["sessions"])
        proc, addr = start_server(snapshot)
        # After the build, so the countdowns read as written.
        demo_usage(pathlib.Path(tmp) / "klepsydra")
        try:
            with sync_playwright() as p:
                browser = run.browser = p.chromium.launch(executable_path=os.environ.get("KLEPSYDRA_CHROME") or None)
                ctx = browser.new_context(
                    viewport={"width": 390, "height": 844},
                    device_scale_factor=3,
                    is_mobile=True,
                    has_touch=True,
                )
                wear(ctx, card_density="compact")  # Comfortable, where a phone starts, is check_look's
                opened = []
                ctx.route("https://claude.ai/**", lambda route: (opened.append(route.request.url), route.fulfill(status=200, body="claude"))[1])
                page = ctx.new_page()
                page.goto(f"http://{addr}/")
                shown = wait_until(page, "document.querySelectorAll('#wall > .card').length === 16", 15)
                run.check(shown, "sixteen cards arrive over the stream", shown)
                page.wait_for_timeout(400)
                # The first repaint after a load once asked for every face again (#1096).
                refetched = []
                note_face = lambda r: refetched.append(r.url) if "/faces/" in r.url else None  # noqa: E731
                page.on("request", note_face)
                snapshot_file(snapshot, lambda f: f["sessions"][3].update(name="Repainted"))
                painted = wait_until(page, "[...document.querySelectorAll('.card .task')].some((t) => t.textContent === 'Repainted')", 5)
                snapshot_file(snapshot)
                back = wait_until(page, "![...document.querySelectorAll('.card .task')].some((t) => t.textContent === 'Repainted')", 5)
                page.wait_for_timeout(300)
                page.remove_listener("request", note_face)
                run.check(painted and back and refetched == [], "a repaint asks the server for no face it already shows", [painted, back, refetched])
                s = page.evaluate(LAYOUT)
                run.check(s["served"], "the page knows it is served", s["served"])
                run.check(s["density"] == "compact", "compact cards", s["density"])
                run.check(len(s["lefts"]) == 1 and len(s["widths"]) == 1, "one column", (s["lefts"], s["widths"]))
                run.check(s["widths"][0] >= 340, "a card spans the screen", s["widths"])
                run.check(s["tones"][:needs] == ["tone-needs"] * needs and "tone-needs" not in s["tones"][needs:], "needs-you cards first", s["tones"])
                run.check(s["hscroll"] <= 0, "no horizontal scroll", s["hscroll"])
                run.check(s["small"] == [], "every visible control is at least 44 px", s["small"])
                run.check(s["desktop"] == [], "no desktop action shows", s["desktop"])
                tools = page.evaluate("getComputedStyle(document.querySelector('.tools')).display")
                run.check(tools == "none", "the desktop tool group takes no room on the phone", tools)
                run.check(s["remotes"] == [REMOTE], "only the claude.ai link is a link", s["remotes"])

                # The usage-limit gauges: every account and window, in the gauge's words and order.
                wait_until(page, "document.querySelectorAll('#usage-sheet .limit-rows > li').length === 3", 10)
                g = gauges(page)
                run.check(g["shown"] and not g["inBar"] and g["region"] == ["SECTION", "Usage limits"], "the gauges open the page, a named region outside the sticky bar", g)
                run.check(g["page"] == ["Personal \u00b7 session", "Personal \u00b7 week"], "the page shows the account in use alone", g["page"])
                run.check([r["old"] for r in g["rows"]] == [False, False, True], "a window that ended is marked old", [r["old"] for r in g["rows"]])
                bar_height = g["barHeight"]
                texts = [r["text"] for r in g["rows"]]
                want = [r"57% [78]m Personal \u00b7 session", r"27% 6d 6h Personal \u00b7 week", r"0% reset 7h ago Team \u00b7 session"]
                run.check(len(texts) == 3 and all(re.fullmatch(w, t) for w, t in zip(want, texts)),
                          "one gauge per account and window, as the strip reads them", texts)
                said = [r["said"] for r in g["rows"]]
                run.check(re.fullmatch(r"Personal \u00b7 session: 57% used\. Resets in [78] min", said[0]) and all(r["hidden"] == "true" for r in g["rows"]),
                          "a screen reader hears one sentence per gauge, not its short forms", said)
                run.check([r["ring"] for r in g["rows"]] == [True, True, False], "a ring per window, none drawn on a reset one", [r["ring"] for r in g["rows"]])
                # The drawn arc is the percent: the dash plus its round caps (3 wide on r 9.5).
                cap = 3 / (2 * 3.141592653589793 * 9.5) * 100
                arcs = [round(float(r["dash"].replace(",", " ").split()[0]) + cap) if r["dash"] else None for r in g["rows"][:2]]
                run.check(arcs == [57, 27], "each ring's arc is its percent, on a gauge drawn fresh", [r["dash"] for r in g["rows"]])
                run.check(all(0 <= r["box"][0] and r["box"][1] <= g["width"] for r in g["rows"]), "every gauge inside the screen", [r["box"] for r in g["rows"]])
                run.check(g["rows"][0]["stroke"] == "rgb(217, 198, 165)", "the ramp's low stop under 60%", g["rows"][0]["stroke"])
                for scheme in ("light", "dark"):
                    check_gauges(run, page, scheme)
                    page.screenshot(path=str(shot.with_name(f"{shot.stem}-{scheme}{shot.suffix}")))
                    print(f"  shot {shot.with_name(f'{shot.stem}-{scheme}{shot.suffix}')}")
                page.emulate_media(color_scheme=None)
                page.screenshot(path=str(shot))
                print(f"  shot {shot}")

                # A card's reply button plays keryx's clip from the server, on the phone.
                plays = page.evaluate("[...document.querySelectorAll('.card .play')].filter((b) => b.checkVisibility()).length")
                with_clip = sum("reply_at" in s for s in fleet["sessions"])
                run.check(plays == with_clip, "a play button on each card keryx kept a reply for", [plays, with_clip])
                got = page.evaluate("""async (id) => {
                  const a = await fetch(`/audio/${id}`);
                  const demo = await fetch('/audio/demo-1-am_michael');
                  return [a.status, a.headers.get('content-type'), (await a.arrayBuffer()).byteLength, demo.status];
                }""", CLIP_ID)
                run.check(got[:2] == [200, "audio/wav"] and got[2] > 44 and got[3] == 404, "the server sends that card's clip, and only for a real session", got)
                button = page.locator(f'.card[data-key="{CLIP_ID}"] .play')
                button.click()
                playing = wait_until(page, f"!!document.querySelector('.card[data-key=\"{CLIP_ID}\"] .play.playing')", 3)
                src = page.evaluate("document.getElementById('reply-audio').getAttribute('src')")
                run.check(playing and src.startswith(f"/audio/{CLIP_ID}?at="), "a tap plays it from the server", [playing, src])
                stopped = wait_until(page, f"!document.querySelector('.card[data-key=\"{CLIP_ID}\"] .play.playing')", 15)
                label = button.get_attribute("aria-label")
                run.check(stopped and label.startswith("Play "), "it ends by itself and the button reads Play again", [stopped, label])

                # The tally stays at the top while the wall scrolls under it.
                page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
                page.wait_for_timeout(200)
                bar = page.evaluate("(() => { const b = document.querySelector('.bar').getBoundingClientRect(); return [Math.round(b.top), scrollY > 0]; })()")
                run.check(bar == [0, True], "the tally is sticky", bar)
                gone = page.evaluate("(() => { const l = document.querySelector('.limits').getBoundingClientRect(); return Math.round(l.bottom) <= Math.round(document.querySelector('.bar').getBoundingClientRect().bottom); })()")
                run.check(gone, "the gauges scroll away under the tally", gone)
                page.evaluate("window.scrollTo(0, 0)")

                # A tap on the card, off its controls, opens its session (#968), with its Remote Control link in it.
                card = page.locator(".card.has-remote")
                run.check(card.count() == 1, "one card has a link", card.count())
                clash = card.evaluate("""(c) => {
                  const r = (el) => el.getBoundingClientRect();
                  const link = r(c.querySelector('a.remote'));
                  const hit = (b) => b.width > 0 && b.height > 0 && b.left < link.right && link.left < b.right && b.top < link.bottom && link.top < b.bottom;
                  const texts = [...c.querySelectorAll('.name, .task, .pill, .where, .ledger-line, .prompt, .reply, .ask')].filter((e) => e.checkVisibility());
                  const name = c.querySelector('.name');
                  return {covers: texts.filter((e) => hit(r(e))).map((e) => e.className), nameCut: name.scrollWidth > name.clientWidth};
                }""")
                run.check(clash == {"covers": [], "nameCut": False}, "the link covers no text and leaves the name whole", clash)
                card.locator(".task").tap()
                page.wait_for_selector("#portrait[open]")
                page.wait_for_timeout(400)  # past its growing out of the card
                view = page.evaluate("""() => { const v = document.getElementById('portrait'), r = v.getBoundingClientRect(), a = v.querySelector('.view-remote').getBoundingClientRect();
                  return { inside: r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight, link: Math.round(a.height), jump: v.querySelector('.view-jump').checkVisibility(),
                    side: v.querySelector('.view-text').scrollWidth > v.querySelector('.view-text').clientWidth }; }""")
                run.check(view["inside"] and view["link"] >= 44 and not view["jump"] and not view["side"], "a tap on the card opens its session in the page, no terminal button", view)
                with ctx.expect_page() as popup:
                    page.locator("#portrait .view-remote").tap()
                tab = popup.value
                tab.wait_for_load_state()
                run.check(tab.url == REMOTE, "Open in Claude there opens it on claude.ai", tab.url)
                tab.close()
                page.bring_to_front()
                page.locator("#portrait button.close").tap()
                page.wait_for_selector("#portrait[open]", state="detached")
                plain = page.locator(".card:not(.has-remote)").first
                before = len(ctx.pages)
                plain.locator(".task").tap()
                page.wait_for_timeout(300)
                linked = page.evaluate("[document.getElementById('portrait').open, document.querySelector('#portrait .view-remote').checkVisibility()]")
                run.check(len(ctx.pages) == before and linked == [True, False], "a card without a link opens its session, which offers none", [len(ctx.pages), linked])
                page.keyboard.press("Escape")
                page.wait_for_selector("#portrait[open]", state="detached")

                # Full text: on each card that cuts text short and on no other; a
                # press unfolds it in place, opens nothing and asks the server nothing.
                cards = page.evaluate(FULL_TEXT)
                wrong = [c for c in cards if c["unfold"] != bool(c["cut"] or c["chips"])]
                run.check(any(c["unfold"] for c in cards) and not wrong, "Full text shows on each card that cuts text short, and no other", wrong or cards)
                key = next(c["key"] for c in cards if c["unfold"])
                target = page.locator(f'.card[data-key="{key}"] .unfold')
                asked = []
                page.on("request", lambda r: asked.append(r.url) if "/audio/" not in r.url else None)
                before = len(ctx.pages)
                target.tap()
                page.wait_for_timeout(300)
                card = next(c for c in page.evaluate(FULL_TEXT) if c["key"] == key)
                run.check(card["open"] and card["expanded"] == "true" and card["cut"] == [] and card["chips"] == [],
                          "a tap on Full text shows every cut line whole, and names the repos its chip counted", card)
                run.check(len(ctx.pages) == before and asked == [], "Full text opens nothing and asks the server nothing", [len(ctx.pages), asked])
                run.check(card["name"].startswith("Full text, "), "its name starts with what it says", card["name"])
                s = page.evaluate(LAYOUT)
                run.check(s["hscroll"] <= 0 and s["small"] == [], "an open card scrolls nothing sideways; every control 44 px", [s["hscroll"], s["small"]])
                target.tap()
                page.wait_for_timeout(300)
                card = next(c for c in page.evaluate(FULL_TEXT) if c["key"] == key)
                run.check(not card["open"] and card["expanded"] == "false" and (card["cut"] or card["chips"]) and card["unfold"],
                          "a second tap folds it again", card)
                target.tap()
                page.wait_for_timeout(300)

                # A second snapshot arrives over /events.
                def one_more_needs(f):
                    working = next(s for s in f["sessions"] if s["status"] == "working")
                    working["status"] = "needs_you"
                    working["reason"] = "question"
                snapshot_file(snapshot, one_more_needs)
                # Polled, not on animation frames: the closed tab may leave this one in the background.
                wait_until(page, f"document.querySelector('.tally .t-needs b').textContent === '{needs + 1}'", 5)
                got = page.evaluate(LAYOUT)["needs"]
                run.check(got == str(needs + 1), "a new snapshot arrives over the stream", got)
                card = next(c for c in page.evaluate(FULL_TEXT) if c["key"] == key)
                run.check(card["open"] and card["expanded"] == "true" and card["cut"] == [], "an open card stays open across a new snapshot", card)

                # Characters: the phone wears the theme saved in prefs.json
                # and follows a switch live; names and faces change, accents never.
                klepsydra = pathlib.Path(tmp) / "klepsydra"
                face_of = {s["session_id"]: s.get("face") for s in json.loads(snapshot.read_text())["sessions"]}
                looks = {}
                # An open portrait follows the switch too.
                page.locator('.card[data-key="demo-1-am_michael"] .look').tap()
                wait_until(page, "document.getElementById('portrait').open", 5)
                for theme in ("professions", "dicebear", "nonsense", "kourai"):
                    want = theme if theme in THEMES else "kourai"
                    tmp_prefs = klepsydra / "prefs.json.tmp"
                    tmp_prefs.write_text(json.dumps({"zoom": 1, "theme": theme}))
                    tmp_prefs.replace(klepsydra / "prefs.json")
                    worn = wait_until(page, f"[...document.querySelectorAll('#wall .card .face')].some((f) => (f.getAttribute('src') || '').startsWith('fleet/faces/{want}/'))", 10)
                    got = page.evaluate(LOOKS)
                    cast = THEMES[want]["characters"]
                    cast_cards = [c for c in got["cards"] if face_of.get(c["key"]) in cast]
                    names = all(c["name"] == cast[face_of[c["key"]]]["name"] for c in cast_cards)
                    faces = all(c["face"] == f"fleet/faces/{want}/{cast[face_of[c['key']]]['face']}-192.webp" for c in cast_cards)
                    faces = faces and all(c["accent"] == cast[face_of[c["key"]]]["accent"] for c in cast_cards)
                    run.check(worn and cast_cards and names and faces, f"the phone wears {theme!r} as {want}: each cast card's name, face and accent", got["cards"][:3])
                    run.check(got["keeper"] == f"fleet/faces/{want}/{cast['af_nicole']['face']}-full.webp", f"{want}: the keeper is the theme's", got["keeper"])
                    looks[theme] = got
                    michael = THEMES[want]["characters"]["am_michael"]
                    # A loop character opens moving, its still the poster; others their still portrait.
                    want_full = f"fleet/faces/{want}/{michael['face']}-idle-full.webp" if "idle" in michael else f"fleet/faces/{want}/{michael['face']}-full.webp"
                    shown_file = "(() => { const v = document.querySelector('#portrait video.full-loop'); return v && !v.hidden ? v.getAttribute('poster') : document.querySelector('#portrait img.full').getAttribute('src'); })()"
                    shown = wait_until(page, f"{shown_file} === '{want_full}' && document.getElementById('portrait-name').textContent", 5)
                    run.check(shown == michael["name"] and page.evaluate("document.getElementById('portrait').open"),
                              f"{want}: the open portrait shows the theme's {michael['name']}", shown)
                page.keyboard.press("Escape")
                wait_until(page, "!document.getElementById('portrait').open", 5)
                # A session with no face wears the medallion in every theme.
                plain = {t: [c["face"] for c in v["cards"] if not face_of.get(c["key"])] for t, v in looks.items()}
                run.check(all(plain.values()) and all(f.startswith("data:image/svg+xml") for fs in plain.values() for f in fs),
                          "a card with no face wears the medallion in every theme", plain)
                keys = {t: [c["key"] for c in v["cards"]] for t, v in looks.items()}
                run.check(len({json.dumps(k) for k in keys.values()}) == 1 and len(keys["kourai"]) == 16, "nor which cards show, or their order", keys)
                # A phone opened with a theme saved paints its first card in that theme, no other first.
                (klepsydra / "prefs.json.tmp").write_text(json.dumps({"theme": "dicebear"}))
                (klepsydra / "prefs.json.tmp").replace(klepsydra / "prefs.json")
                wait_until(page, "[...document.querySelectorAll('#wall .card .face')].some((f) => (f.getAttribute('src') || '').startsWith('fleet/faces/dicebear/'))", 10)
                fresh = ctx.new_page()
                fresh.add_init_script("""new MutationObserver((_, obs) => {
                  const card = document.querySelector('#wall .card');
                  if (!card || window.__first) return;
                  window.__first = { key: card.dataset.key, name: card.querySelector('.name').textContent, face: card.querySelector('.face').getAttribute('src') };
                  obs.disconnect();
                }).observe(document, { childList: true, subtree: true });""")
                fresh.goto(f"http://{addr}/")
                wait_until(fresh, "document.querySelectorAll('#wall > .card').length === 16", 15)
                first = fresh.evaluate("window.__first")
                ch = THEMES["dicebear"]["characters"].get(face_of.get(first["key"])) if first else None
                run.check(bool(ch) and first["name"] == ch["name"] and first["face"].startswith("fleet/faces/dicebear/"), "a phone opened in DiceBear paints its first card in DiceBear", first)
                fresh.close()
                # A theme file that never answers: the phone paints within THEME_WAIT_MS in
                # the theme it wears, a later snapshot is not held behind it, and the
                # theme takes over when the file comes.
                wait_ms = int(re.search(r"THEME_WAIT_MS = (\d+)", (ROOT / "src/fleet/theme.js").read_text()).group(1))
                # Its own context with no service worker: a worker would answer the held file.
                stuck_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=3, is_mobile=True, has_touch=True, service_workers="block")
                stuck = stuck_ctx.new_page()
                held = []
                stuck.route("**/fleet/themes/dicebear.json", lambda r: held.append(r))
                t0 = time.monotonic()
                stuck.goto(f"http://{addr}/")
                shown = wait_until(stuck, "document.querySelectorAll('#wall > .card').length === 16", wait_ms / 1000 + 4)
                took = time.monotonic() - t0
                face = stuck.evaluate("document.querySelector('#wall .card .face')?.getAttribute('src') ?? ''")
                run.check(shown and held and took < wait_ms / 1000 + 2.5 and face.startswith("fleet/faces/kourai/"), f"a theme file that never answers: the phone paints in {took:.1f} s, in Kourai", [shown, took, face])
                snapshot_file(snapshot, lambda f: f["sessions"].pop())
                later = wait_until(stuck, "document.querySelectorAll('#wall > .card').length === 15", 2)
                run.check(later, "and a later snapshot is not held behind the theme's file", stuck.evaluate("document.querySelectorAll('#wall > .card').length"))
                for r in held:
                    r.continue_()
                turned = wait_until(stuck, "(document.querySelector('#wall .card .face')?.getAttribute('src') || '').startsWith('fleet/faces/dicebear/')", 5)
                run.check(turned, "and the theme takes over when the file comes", stuck.evaluate("document.querySelector('#wall .card .face')?.getAttribute('src') ?? ''"))
                stuck_ctx.close()
                # A switch to a theme not loaded yet paints the cards once, in the new theme,
                # not the old snapshot first and then the new.
                (klepsydra / "prefs.json.tmp").write_text(json.dumps({"theme": "kourai"}))
                (klepsydra / "prefs.json.tmp").replace(klepsydra / "prefs.json")
                once_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=3, is_mobile=True, has_touch=True, service_workers="block")
                once = once_ctx.new_page()
                once.goto(f"http://{addr}/")
                wait_until(once, "document.querySelectorAll('#wall > .card').length === 16 && (document.querySelector('#wall .card .face')?.getAttribute('src') || '').startsWith('fleet/faces/kourai/')", 10)
                once.evaluate("""() => {
                  window.__paints = 0;
                  const name = document.querySelector('#wall .card .name');
                  new MutationObserver((rs) => { window.__paints += rs.length; }).observe(name, { childList: true, characterData: true, subtree: true });
                }""")
                (klepsydra / "prefs.json.tmp").write_text(json.dumps({"theme": "dicebear"}))
                (klepsydra / "prefs.json.tmp").replace(klepsydra / "prefs.json")
                wait_until(once, "(document.querySelector('#wall .card .face')?.getAttribute('src') || '').startsWith('fleet/faces/dicebear/')", 10)
                once.wait_for_timeout(500)
                paints = once.evaluate("window.__paints")
                run.check(paints == 1, "a switch to a theme not loaded yet paints the cards once", paints)
                once_ctx.close()
                snapshot_file(snapshot, one_more_needs)
                wait_until(page, "document.querySelectorAll('#wall > .card').length === 16", 10)
                page.bring_to_front()
                (klepsydra / "prefs.json.tmp").write_text(json.dumps({"theme": "kourai"}))
                (klepsydra / "prefs.json.tmp").replace(klepsydra / "prefs.json")
                wait_until(page, "[...document.querySelectorAll('#wall .card .face')].some((f) => (f.getAttribute('src') || '').startsWith('fleet/faces/kourai/'))", 10)

                # The phone wears the palette saved in prefs.json, a light one too, and follows a change live.
                for palette, want, scheme in (("ocean", "ocean", "dark"), ("hue:300", "hue:300", "dark"), ("paper", "paper", "light"), ("rose:light", "rose:light", "light"), (None, "gray", "dark")):
                    (klepsydra / "prefs.json.tmp").write_text(json.dumps({"theme": "kourai", **({"palette": palette} if palette else {})}))
                    (klepsydra / "prefs.json.tmp").replace(klepsydra / "prefs.json")
                    wait_until(page, f"document.documentElement.dataset.palette === {json.dumps(want)}", 10)
                    got = page.evaluate("[document.documentElement.dataset.palette, getComputedStyle(document.documentElement).colorScheme]")
                    run.check(got == [want, scheme], f"the phone wears the {palette or 'default'} palette as {want}, {scheme}", got)
                    page.wait_for_timeout(300)
                    check_gauges(run, page, "dark", scheme)
                    page.emulate_media(color_scheme=None)

                # A snapshot the page cannot show is passed over: the next one still paints.
                def malformed(f):
                    f["sessions"] = [{"session_id": 5, "status": "working"}]
                snapshot_file(snapshot, malformed)
                page.wait_for_timeout(600)
                snapshot_file(snapshot, lambda f: (one_more_needs(f), f["sessions"].pop()))
                back = wait_until(page, "document.querySelectorAll('#wall > .card').length === 15", 10)
                run.check(back, "a snapshot that cannot be shown is passed over, and the next paints", page.evaluate("document.querySelectorAll('#wall > .card').length"))
                snapshot_file(snapshot, one_more_needs)
                wait_until(page, "document.querySelectorAll('#wall > .card').length === 16", 10)

                # A new reading arrives over the stream; one three hours old says so.
                write_reading(klepsydra, PERSONAL, "Personal", {"five_hour": (91, 8 * 60 + 50), "seven_day": (27, (6 * 24 + 6) * 3600 + 1800)})
                write_reading(klepsydra, TEAM, "Team", {"five_hour": (12, 2 * 3600 + 600)}, ago=3 * 3600, session="00000000-0000-4000-8000-000000000002")
                write_reading(klepsydra, LAB, "Lab", {"five_hour": (5, 3600), "seven_day": (40, 86400), "spend_limit": (10, 86400)}, ago=4 * 3600, session="00000000-0000-4000-8000-000000000003")
                wait_until(page, "document.querySelector('#usage-sheet .limit-rows > li .pct').textContent === '91%' && document.querySelectorAll('#usage-sheet .limit-rows > li .ring-fill')[2].style.visibility !== 'hidden' && document.querySelectorAll('#usage-sheet .limit-rows > li').length === 6", 15)
                g = gauges(page)
                texts = [r["text"] for r in g["rows"]]
                run.check(re.fullmatch(r"91% [78]m Personal \u00b7 session", texts[0]) and g["rows"][0]["stroke"] == "rgb(239, 68, 68)", "a new reading arrives over the stream, red past 85%", [texts[0], g["rows"][0]["stroke"]])
                run.check(re.fullmatch(r"12% 2h (10|9)m \u00b7 3h old Team \u00b7 session", texts[2]), "a reading hours old says how old", texts[2])
                old = [(r["old"], r["stroke"] == r["sub"], r["pct"] == r["sub"]) for r in g["rows"]]
                run.check(old == [(False, False, False)] * 2 + [(True, True, True)] * 4, "and is faded to the colour of its words, ring and number both", old)
                run.check(g["barHeight"] == bar_height, "six gauges leave the sticky bar as tall as three did", [bar_height, g["barHeight"]])
                s = page.evaluate(LAYOUT)
                run.check(s["hscroll"] <= 0 and s["small"] == [], "no horizontal scroll, every control 44 px, with the gauges", [s["hscroll"], s["small"]])

                # A spent week hides its account's session ring until the week resets.
                write_reading(klepsydra, TEAM, "Team", {"five_hour": (12, 2 * 3600 + 600), "seven_day": (100, 2 * 86400)}, session="00000000-0000-4000-8000-000000000002")
                wait_until(page, "[...document.querySelectorAll('#usage-sheet .limit-rows > li')].some((li) => /Team \u00b7 week/.test(li.textContent))", 15)
                texts = [r["text"] for r in gauges(page)["rows"]]
                team = [t for t in texts if "Team" in t]
                run.check(len(team) == 1 and re.match(r"100% ", team[0]) and "week" in team[0], "a spent week hides its session ring", texts)

                # No reading left: the gauges wait, as the strip does; an open Usage sheet closes, its button gone, and a card has the focus.
                page.evaluate("document.getElementById('usage-sheet').open || document.getElementById('usage-open').click()")
                page.wait_for_selector("#usage-sheet[open]")
                for f in (klepsydra / "accounts").glob("*/*.json"):
                    f.unlink()
                wait_until(page, "document.querySelectorAll('#usage-sheet .limit-rows > li').length === 0", 15)
                g = gauges(page)
                run.check(g["shown"] and g["rows"] == [] and g["wait"] == "waiting for Claude Code", "with no reading the gauges wait", g)
                ok = wait_until(page, "!document.getElementById('usage-sheet').open && document.activeElement.matches('#wall > .card')", 5)
                run.check(ok, "the Usage sheet closes with its button gone, and a card has the focus", page.evaluate("[document.getElementById('usage-sheet').open, document.activeElement.className || document.activeElement.tagName]"))
                demo_usage(klepsydra)
                wait_until(page, "document.querySelectorAll('#usage-sheet .limit-rows > li').length === 3", 15)

                # Install: the service worker controls the page's scope, the manifest loads.
                scope = page.evaluate("navigator.serviceWorker.ready.then((r) => r.scope)")
                run.check(scope == f"http://{addr}/", "the service worker is ready", scope)
                manifest = page.evaluate("fetch('/manifest.webmanifest').then(async (r) => [r.status, r.headers.get('content-type'), (await r.json()).display])")
                run.check(manifest == [200, "application/manifest+json", "standalone"], "the manifest is served", manifest)
                icon = page.evaluate("fetch('/phone/apple-touch-icon.png').then((r) => [r.status, r.headers.get('content-type')])")
                run.check(icon == [200, "image/png"], "the Home Screen icon is served", icon)
                cut = page.evaluate("fetch('/fleet.json').then((r) => r.json()).then((v) => [v.sessions.length, 'tmux' in v.sessions[0], 'receiver' in v])")
                run.check(cut == [16, False, False], "fleet.json carries only the wall's fields", cut)
                post = page.evaluate("fetch('/fleet.json', {method: 'POST', body: '{}'}).then((r) => r.status)")
                run.check(post in (403, 405), "a write from the page is refused", post)

                # A wrap-up request: the readiness count and each card's answer
                # show; Wrap up, Stop and End all ready do not.
                snapshot_file(snapshot, with_wrapup)
                # The bar paints at once; the cards may repaint inside a view transition.
                wait_until(page, "!document.querySelector('.wrapup-bar').hidden && !!document.querySelector('.card .wrapup:not([hidden])')", 5)
                wrap = page.evaluate("""() => {
                  const shown = (el) => el && el.checkVisibility();
                  return {
                    bar: shown(document.querySelector('.wrapup-bar')),
                    count: document.querySelector('.wrapup-count').textContent,
                    lines: [...document.querySelectorAll('.card .wrapup')].filter(shown).map((e) => e.textContent),
                  };
                }""")
                live = sum(s["status"] != "ended" for s in fleet["sessions"])
                run.check(wrap["bar"], "a wrap-up request shows its bar", wrap)
                run.check(wrap["count"].endswith(f" of {live} ready"), "the bar counts the ready sessions", wrap["count"])
                run.check(any(t.startswith("Not ready: a review agent") for t in wrap["lines"]), "a card shows its session's answer", wrap["lines"])
                run.check(any(t == "Ready" for t in wrap["lines"]), "a ready session reads Ready", wrap["lines"])
                s = page.evaluate(LAYOUT)
                run.check(s["desktop"] == [], "no wrap-up action shows", s["desktop"])
                run.check(s["hscroll"] <= 0, "no horizontal scroll with the wrap-up bar", s["hscroll"])

                # The empty state, with ended cards to clear: no Start or Clear.
                for what, keep in (("only ended sessions", lambda x: x["status"] == "ended"), ("no sessions", lambda x: False)):
                    snapshot_file(snapshot, lambda f: f.update(sessions=[x for x in f["sessions"] if keep(x)]) or f.pop("wrapup", None))
                    wait_until(page, "!document.getElementById('empty').hidden", 5)
                    shown = page.evaluate("document.getElementById('empty').checkVisibility()")
                    run.check(shown, f"the empty state shows with {what}", shown)
                    s = page.evaluate(LAYOUT)
                    run.check(s["desktop"] == [], f"no empty-state action shows with {what}", s["desktop"])

                # The page by its file name is sent to the root, where it knows it is served.
                page.goto(f"http://{addr}/wall.html")
                at = [page.url, page.evaluate("document.documentElement.classList.contains('served')")]
                run.check(at == [f"http://{addr}/", True], "/wall.html is the served wall at the root", at)

                # The desktop's way into Settings, an address ending in #settings, leaves a phone on its cards.
                page.goto(f"http://{addr}/#settings")
                wait_until(page, "document.querySelectorAll('#wall > .card').length > 0", 15)
                at = page.evaluate("[document.getElementById('settings').hidden, document.getElementById('main').hidden, document.querySelectorAll('.settings-row').length]")
                run.check(at == [True, False, 0], "#settings on a phone shows the cards, no settings page", at)

                # Today: its tab reaches it on the phone, its rivers read
                # by name, its view controls show at 44 px and Answer, which opens
                # a terminal, does not.
                snapshot_file(snapshot)
                end = write_day(pathlib.Path(tmp) / "klepsydra")
                run.check(served_day(addr, end), "the server serves the new day.json", end)
                page.goto(f"http://{addr}/")
                wait_until(page, "document.querySelectorAll('#wall > .card').length === 16", 15)
                tab = page.locator('#phone-tabs [data-view="day"]')
                run.check(tab.is_visible(), "the Today tab shows on the phone", tab.is_visible())
                tab.tap()
                wait_until(page, "document.querySelectorAll('#water-clock .src[data-key]').length > 3", 15)
                # The rivers come with the snapshot; the day's tallies once /day.json has painted.
                wait_until(page, "/[1-9][0-9]*\\s*commits/.test(document.getElementById('wc-shipped').innerText)", 15)
                page.wait_for_timeout(400)
                t = page.evaluate(TODAY)
                run.check(t["open"] and t["pressed"] == "true", "a tap on Today opens it, its tab pressed", t)
                run.check(len(t["rivers"]) > 3 and all(t["rivers"]), "Today's rivers show their names", t["rivers"])
                run.check(t["ranges"] == 3, "Today's three ranges show", t["ranges"])
                commits = re.search(r"(\d+)\s*commits", t["shipped"])
                run.check(commits and int(commits[1]) > 0, "Today reads the served day.json: its commits counted", t["shipped"])
                run.check(t["answer"] == 0 and t["unmarked"] == [], "no Answer and no unmarked button shows (the CSS rule and onAnswer keep both off)", t)
                run.check(t["small"] == [] and t["hscroll"] <= 0, "Today's controls are at least 44 px, with no sideways scroll", t)
                page.locator('#water-clock .src[data-key^="r:"]').first.tap()
                page.wait_for_timeout(300)
                unpin = page.locator("#wc-detail button.x")
                box = unpin.bounding_box() if unpin.count() else None
                run.check(box is not None and box["width"] >= 44 and box["height"] >= 44, "a tapped river pins, its Unpin at least 44 px", box)
                today_shot = shot.with_name(f"{shot.stem}-today{shot.suffix}")
                page.screenshot(path=str(today_shot))
                print(f"  shot {today_shot}")
                page.locator('#phone-tabs [data-view="agents"]').tap()
                back = wait_until(page, "document.getElementById('wall').checkVisibility()", 5)
                run.check(back, "the Agents tab brings the wall back", back)
                check_streams(run, browser, addr, pathlib.Path(tmp) / "klepsydra", snapshot, shot)
                check_look(run, browser, addr, pathlib.Path(tmp) / "klepsydra", snapshot, shot)
                check_lead(run, browser, addr, pathlib.Path(tmp) / "klepsydra", snapshot, shot)
                check_look_edges(run, browser, addr, pathlib.Path(tmp) / "klepsydra", snapshot, shot)
                check_beside_a_drawer(run, browser, addr, pathlib.Path(tmp) / "klepsydra", snapshot, shot)
                check_header(run, browser, addr, pathlib.Path(tmp) / "klepsydra", snapshot, shot)
                snapshot_file(snapshot)

                # Opened in Chrome on a wide screen, Hephaestus's card plays his idle loop: the
                # server sends the video in the ranges Chromium asks for, past the service worker.
                desk = browser.new_context(viewport={"width": 1920, "height": 2400})
                big = desk.new_page()
                ranges, wrong = [], []
                big.on("pageerror", lambda e: wrong.append(str(e)[:200]))
                big.on("response", lambda r: r.url.endswith(".webm") and ranges.append([r.status, r.headers.get("content-type")]))
                big.goto(f"http://{addr}/")
                playing = wait_until(big, "document.querySelector('.card.has-loop video.loop')?.currentTime > 0.3", 20)
                loop = big.evaluate("""() => { const v = document.querySelector('video.loop');
                  return v && { src: v.currentSrc.split('/').pop(), paused: v.paused, shown: v.checkVisibility(), density: document.getElementById('wall').dataset.density }; }""")
                held = big.evaluate("[...document.querySelectorAll('#wall > .card')].map((c) => c.className).concat(document.getElementById('link')?.textContent ?? '')")
                run.check(playing and loop and loop["shown"] and not loop["paused"] and loop["src"] == "hephaestus-idle-1x.webm"
                          and ranges and all(r == [206, "video/webm"] for r in ranges),
                          "on a wide screen in Chrome his loop plays from the server, sent in ranges as video/webm", [loop, ranges, wrong, held])
                desk.close()
                # On the phone (390 px, one column) his card keeps the still figure.
                still = page.evaluate("(() => { const v = document.querySelector('.card.has-loop video.loop'); return v && [v.checkVisibility(), v.paused]; })()")
                run.check(still == [False, True], "on the phone his card keeps the still figure, the loop at rest", still)

                # A touch screen above 600 px: full cards, each with Full text at 44 px;
                # open, the MCP tool, the error, the prompt and every repo read whole,
                # and the wall stays comfortable.
                snapshot_file(snapshot, busy)
                wide = browser.new_context(viewport={"width": 700, "height": 1000}, device_scale_factor=2, is_mobile=True, has_touch=True)
                tablet = wide.new_page()
                tablet.emulate_media(color_scheme="dark")
                tablet.goto(f"http://{addr}/")
                wait_until(tablet, "document.querySelectorAll('#wall > .card').length === 2", 15)
                tablet.wait_for_timeout(400)
                cards = tablet.evaluate(FULL_TEXT)
                density = tablet.evaluate("document.getElementById('wall').dataset.density")
                run.check(density == "comfortable" and all(c["unfold"] and c["height"] >= 44 for c in cards),
                          "at 700 px the cards are full, each with Full text at 44 px", [density, cards])
                run.check(cards[0]["ask"] and cards[0]["ask"].endswith("browser_run_code_unsafe") and "\u2026" not in cards[0]["ask"],
                          "the ask's text holds the whole tool", cards[0]["ask"])
                before = tablet.evaluate("(() => { const w = document.getElementById('wall'); return [w.dataset.density, w.dataset.hero]; })()")
                for i in range(2):
                    tablet.locator(".card .unfold").nth(i).tap()
                tablet.wait_for_timeout(400)
                run.check(len(wide.pages) == 1, "Full text on a card with a Remote Control link opens nothing", len(wide.pages))
                cards = tablet.evaluate(FULL_TEXT)
                ok = all(c["open"] and c["cut"] == [] and c["chips"] == [] and len(c["repos"]) == 6 for c in cards)
                run.check(ok, "open, every line on both cards reads whole and each names its six other repos", cards)
                s = tablet.evaluate(LAYOUT)
                after = tablet.evaluate("(() => { const w = document.getElementById('wall'); return [w.dataset.density, w.dataset.hero]; })()")
                # Auto judges every card shut (wall.js wallProbe): Full text changes neither density nor hero.
                run.check(after == before and after[0] == "comfortable" and s["hscroll"] <= 0,
                          "opening Full text leaves the wall comfortable, its hero as it was, with no sideways scroll", [before, after, s["hscroll"]])
                wide_shot = shot.with_name(f"{shot.stem}-700-full-text{shot.suffix}")
                # A full-page capture drops the touch emulation (pointer: fine), so grow the viewport instead.
                tablet.set_viewport_size({"width": 700, "height": tablet.evaluate("document.documentElement.scrollHeight")})
                tablet.wait_for_timeout(300)
                tablet.screenshot(path=str(wide_shot))
                print(f"  shot {wide_shot}")
                wide.close()
                browser.close()

            # Every stream slot taken: the page's stream is refused with a 503,
            # which an EventSource never retries; the page opens it again.
            snapshot_file(snapshot)
            held = [hold_stream(addr) for _ in range(8)]
            with sync_playwright() as p:
                browser = run.browser = p.chromium.launch(executable_path=os.environ.get("KLEPSYDRA_CHROME") or None)
                page = browser.new_page(viewport={"width": 390, "height": 844})
                page.goto(f"http://{addr}/")
                wait_until(page, "!document.getElementById('link').hidden", 10)
                refused = page.evaluate("document.querySelectorAll('#wall > .card').length")
                run.check(refused == 0, "a refused stream shows no wall", refused)
                for h in held:
                    h.close()
                wait_until(page, "document.querySelectorAll('#wall > .card').length === 16", 60)
                back = page.evaluate("[document.querySelectorAll('#wall > .card').length, document.getElementById('link').hidden]")
                run.check(back == [16, True], "the stream is opened again once a slot frees", back)
                browser.close()
        finally:
            proc.kill()
            proc.wait()
    return browser_suite.verdict(run.passed, run.failed)


if __name__ == "__main__":
    sys.exit(main())
