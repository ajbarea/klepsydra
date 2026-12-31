"""Browser checks for Needs you and Agents (#386), in each layout at 1920 and 390.

The wall runs as the app would feed it: a stand-in for the Tauri runtime hands
it the demo fleet, a Needs you file and the queue file, records every command,
and answers needs_done / needs_undo by editing its copy of the file the way the
app's needs.rs does, then sends the new text back as the file watcher would.

    uv run -q --no-project --with playwright python -I scripts/test_rooms_browser.py
    ... --shots DIR    save one screenshot per layout and width (needs view) to DIR
    ... --needs FILE   show FILE's shape, its words swapped for placeholders (dates kept)
    ... --issue-shots DIR  save collapsed and expanded Amber Door screenshots for #586
    ... --streams-shots DIR  save Today's streams with Amber Door's drawer shut and open for #1067
    ... --only streams     the drawer beside Streams alone

Needs Playwright's Chromium (`uvx playwright install chromium`).
"""

import argparse
import datetime
import functools
import http.server
import json
import pathlib
import socket
import sys
import threading
import time
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import browser_suite  # noqa: E402  (before Playwright starts: it sets its environment)
from needs_scrub import scrub  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
TIMES = {"status_at", "active_at", "updated_at", "quiet_since", "at", "started_at", "ends_at", "until", "settled_at", "turn_at", "reply_at"}
WIDTHS = [(1920, 1080), (390, 844)]
LAYOUTS = ["B", "D", "E"]

# Lines an agent could write that must stay text: markup, a script link, an image.
HOSTILE = (
    '- 📋 **Hostile <img src=x onerror="window.__pwned=1">:** see [x](javascript:window.__pwned=2) '
    "and <script>window.__pwned=3</script> [ok](https://example.com/safe)\n"
)

STUB = """
window.__calls = [];
window.__drawerWidth = %(drawer_width)s;
window.__needsText = %(needs)s;
window.__layout = %(layout)s;
const send = (ch, v) => setTimeout(() => ch && ch.onmessage(v), 0);
const lines = (t) => t.split('\\n');
// As queue.rs's Follower: a view only when the text changed, after 250 ms of quiet.
window.__sent = null;
window.__republish = () => { window.__sent = window.__needsText; send(window.__needs, { path: 'C:/demo/needs-you.md', text: window.__needsText, problem: null }); };
let settle = 0;
const follow = () => { if (window.__noFollow) return; clearTimeout(settle); settle = setTimeout(() => { if (window.__needsText !== window.__sent) window.__republish(); }, 250); };
window.__TAURI__ = { core: {
  Channel: class { },
  invoke: (cmd, args) => {
    if (cmd === 'fleet_subscribe') { window.__channel = args.onMessage; send(args.onMessage, %(snapshot)s); return Promise.resolve(); }
    if (cmd === 'needs_subscribe') { window.__needs = args.onMessage; window.__republish(); return Promise.resolve(); }
    if (cmd === 'queue_subscribe') { send(args.onMessage, { path: 'C:/demo/queue.md', text: %(queue)s, problem: null }); return Promise.resolve(); }
    if (cmd === 'day_subscribe') { window.__day = args.onMessage; if (window.__dayView) send(window.__day, window.__dayView); return Promise.resolve(); }
    if (cmd === 'palette_subscribe') { send(args.onMessage, window.__savedPalette ?? null); return Promise.resolve(); }
    if (cmd.endsWith('_subscribe')) return Promise.resolve();
    if (cmd === 'plugin:log|log') return Promise.resolve();
    if (cmd === 'get_wall_density' || cmd === 'get_streams_density') return Promise.resolve('auto');
    if (cmd === 'set_meter_shown') return Promise.resolve(false); // M always hides it, and says how to bring it back
    if (cmd === 'get_needs_layout') return Promise.resolve(window.__layout);
    if (cmd === 'get_drawer_width') return Promise.resolve(window.__drawerWidth);
    if (cmd === 'read_usage') return Promise.resolve([]);
    if (cmd === 'ledger_today') return fetch('/scripts/fixtures/ledger-demo.json').then((r) => r.json()).then(({ at, ...v }) => v);
    if (cmd === 'engines_status') return Promise.resolve({ claude: [], agy: false, copilot: false });
    if (cmd === 'new_session_prefs') return Promise.resolve({ default: null, last: null });
    window.__calls.push([cmd, JSON.parse(JSON.stringify(args ?? null))]);
    if (cmd === 'set_drawer_width') { window.__drawerWidth = args.width; return Promise.resolve(); }
    if (cmd === 'needs_done') {
      // needs.rs remove: only while the file is the text the wall rendered, exactly the lines at `line`.
      if (args.seen !== window.__needsText) return Promise.reject('The Needs you file changed since the wall showed it.');
      const have = lines(window.__needsText), want = lines(args.block);
      if (!want.every((w, j) => have[args.line + j] === w) || !/^\\s*([-*+]|\\d+[.)])(\\s|$)/.test(want[0])) return Promise.reject('That item is not in the Needs you file where the wall showed it.');
      const at = args.line;
      have.splice(at, want.length);
      window.__needsText = have.join('\\n');
      follow();
      return Promise.resolve({ undo: { block: args.block, after: at > 0 ? have[at - 1] : null, at }, text: window.__needsText });
    }
    if (cmd === 'needs_undo') {
      const have = lines(window.__needsText);
      have.splice(args.undo.at, 0, ...lines(args.undo.block));
      window.__needsText = have.join('\\n');
      follow();
      return Promise.resolve(window.__needsText);
    }
    if (cmd === 'jump_to_terminal') return Promise.resolve('');
    return Promise.resolve('ok');
  },
} };
"""


def shifted(value, by):
    if isinstance(value, list):
        return [shifted(v, by) for v in value]
    if not isinstance(value, dict):
        return value
    return {k: v + by if k in TIMES and isinstance(v, (int, float)) else shifted(v, by) for k, v in value.items()}


class Run:
    def __init__(self):
        self.failed = 0
        self.passed = 0
        self.browser = None

    def check(self, ok, what, got=None):
        if ok:
            self.passed += 1
            print(f"ok    {what}")
        else:
            self.failed += 1
            print(f"FAIL  {what}: {got!r}")
            browser_suite.failed(self.browser, what, got)


def serve():
    handler = functools.partial(type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(ROOT))
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, port


STATE = """() => {
  const vis = (sel) => { const e = document.querySelector(sel); return Boolean(e && e.checkVisibility()); };
  const room = document.getElementById('needs-room');
  const rows = [...room.querySelectorAll('.ny-row')].filter((r) => r.checkVisibility());
  return {
    layout: document.body.dataset.layout, view: document.body.dataset.view,
    open: document.body.dataset.view === 'needs' || document.getElementById('needs').open,
    pill: document.querySelector('#needs-pill .rp-count').textContent,
    tab: document.querySelector('#phone-tabs [data-view=needs] .pt-count').textContent,
    rows: rows.length, items: rows.filter((r) => r.classList.contains('ny-item')).length,
    blocked: rows.filter((r) => r.classList.contains('ny-blocked')).length,
    sub: room.querySelector('.ny-sub').textContent,
    wall: vis('#wall'), room: vis('#needs-room'), queue: vis('#queue-file'),
    lanes: [...document.querySelectorAll('#wall > .lane-head')].map((h) => h.dataset.lane),
    hscroll: document.documentElement.scrollWidth > innerWidth,
    active: document.activeElement?.dataset?.key ?? document.activeElement?.id ?? null,
    toast: document.getElementById('room-toast').hidden ? null : document.getElementById('room-toast').textContent,
    unsafe: room.querySelectorAll('a, script, iframe, [href], [onerror], [onclick], img:not(.ny-face)').length,
    pwned: window.__pwned ?? null,
    calls: window.__calls.filter(([c]) => !['read_usage'].includes(c)),
  };
}"""


def calmed(v):
    """The snapshot with no session blocked: needs_you and error read as working."""
    if isinstance(v, dict):
        return {k: ("working" if k == "status" and x in ("needs_you", "error") else calmed(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [calmed(x) for x in v]
    return v


def open_wall(browser, port, layout, width, height, needs, scheme="dark", drawer_width=None, calm=False, motion="reduce", query="", init=None, zone=None):
    fixture = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    at = fixture.pop("at")
    snapshot = shifted(fixture, int(time.time()) - at)
    if calm:
        snapshot = calmed(snapshot)
    page = browser.new_page(viewport={"width": width, "height": height}, color_scheme=scheme, reduced_motion=motion, timezone_id=zone)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    if scheme == "light":
        page.add_init_script("window.__savedPalette = 'paper';")
    page.add_init_script(
        STUB
        % {
            "drawer_width": json.dumps(drawer_width),
            "needs": json.dumps(needs),
            "layout": json.dumps(layout),
            "snapshot": json.dumps(snapshot),
            "queue": json.dumps((ROOT / "scripts/fixtures/queue-demo.md").read_text()),
        }
    )
    if init:
        page.add_init_script(init)
    page.goto(f"http://127.0.0.1:{port}/src/wall.html{query}")
    page.wait_for_function("document.querySelectorAll('#wall > .card').length > 0")
    if not calm:
        page.wait_for_function("document.querySelector('#needs-pill .rp-count').textContent !== '0'")
    page.wait_for_timeout(300)
    page.snapshot = snapshot
    page.errors = errors
    return page


def state(page):
    return page.evaluate(STATE)


def checks(run, browser, port, needs, shots):
    blocks = None
    for layout in LAYOUTS:
        for width, height in WIDTHS:
            tag = f"{layout} at {width}"
            page = open_wall(browser, port, layout, width, height, needs)
            s = state(page)
            run.check(s["layout"] == layout and s["view"] == "agents", f"{tag}: the saved layout applies at load, before any key", s["layout"])
            if layout in ("B", "D") and width > 640:
                want = ["blocked", "working", "finished", "idle"] if layout == "B" else ["working", "blocked", "finished", "idle"]
                run.check([x for x in s["lanes"] if x in want] == want, f"{tag}: the wall's status lanes, in the layout's order", s["lanes"])
            if layout == "E":
                run.check(s["lanes"] == [], f"{tag}: Amber Door keeps the wall without lanes", s["lanes"])
            fit = page.evaluate("[document.getElementById('wall').dataset.density, document.documentElement.scrollHeight > innerHeight]")
            run.check(not (fit[0] == "comfortable" and fit[1]), f"{tag}: Auto never leaves comfortable cards scrolling, lanes and queue file counted", fit)
            # Open Needs you: N on a desktop, the tab on a phone.
            if width > 640:
                page.keyboard.press("n")
            else:
                page.click("#phone-tabs [data-view=needs]")
            page.wait_for_timeout(150)
            s = state(page)
            n = int(s["pill"])
            run.check(s["open"] and s["room"] and s["view"] == ("agents" if layout == "E" and width > 640 else "needs"), f"{tag}: Needs you opens, beside the agents in Amber Door and in their place elsewhere", [s["open"], s["view"]])
            if layout != "E" or width <= 640:
                run.check(not page.locator("#needs .side-expand").is_visible(), f"{tag}: the side-panel Fill control is hidden outside Amber Door desktop", None)
            run.check(n == s["rows"] == int(s["tab"]) and s["sub"].startswith(f"{n} open"), f"{tag}: pill, tab, list and subtitle show one number", [s["pill"], s["tab"], s["rows"], s["sub"]])
            want_blocked = sum(x["status"] == "needs_you" for x in page.snapshot["sessions"])
            lead = page.evaluate("[...document.querySelectorAll('#needs-room .ny-row')].slice(0, %d).every((r) => r.classList.contains('ny-blocked'))" % want_blocked)
            run.check(s["blocked"] == want_blocked and lead, f"{tag}: the blocked sessions lead the list", [s["blocked"], want_blocked])
            if layout == "E" and width > 640:
                run.check(s["wall"], f"{tag}: the wall stays in view beside the panel", s["wall"])
            else:
                run.check(not s["wall"] and not s["queue"], f"{tag}: the wall and the queue give way to Needs you", [s["wall"], s["queue"]])
            run.check(s["unsafe"] == 0 and s["pwned"] is None, f"{tag}: the file's text is text: no link, image or script runs", [s["unsafe"], s["pwned"]])
            run.check(not s["hscroll"], f"{tag}: no sideways scroll", s["hscroll"])
            # At every width, and in E's side panel too: nothing in the bar covers the room's title.
            head = page.evaluate("document.querySelector('#needs[open] #needs-title, body:not(:has(#needs[open])) #needs-page-title').getBoundingClientRect().top >= document.querySelector('.bar').getBoundingClientRect().bottom - 1")
            run.check(head, f"{tag}: the room's title sits below the header", head)
            if width <= 640:
                cols = page.evaluate("[...document.querySelectorAll('#needs-room .ny-row')].map((r) => getComputedStyle(r).gridTemplateColumns.split(' ').length)")
                run.check(cols and set(cols) == {1}, f"{tag}: every row is one column on a phone", sorted(set(cols)))
            if shots:
                page.screenshot(path=str(shots / f"klepsydra-386-{layout}-{width}.png"))
            if layout == "B" and width > 640:
                blocks = flow_b(run, page, needs)
            if layout == "E" and width > 640:
                flow_e(run, browser, port, needs)
                flow_e_expansion(run, browser, port, needs)
            if layout == "E" and width <= 640:
                flow_e_expansion_phone(run, browser, port, needs, width, height)
            if layout == "E":
                flow_e_wrap(run, browser, port, needs, width, height)
            run.check(page.errors == [], f"{tag}: no page error", page.errors)
            page.close()
    return blocks


# The suite's parts, which share nothing: `--only PART` runs one, so they can run side by side.
PARTS = {
    "layouts": lambda run, browser, port, needs, shots: checks(run, browser, port, needs, shots),
    "switch": lambda run, browser, port, needs, _: (flow_dates(run, browser, port), view_switch(run, browser, port, needs)),
    "cards-1": lambda run, browser, port, needs, _: show_card(run, browser, port, needs, 0, 2),
    "cards-2": lambda run, browser, port, needs, _: show_card(run, browser, port, needs, 1, 2),
    "sight": lambda run, browser, port, needs, _: (out_of_sight(run, browser, port, needs), finish_told(run, browser, port, needs)),
    "streams": lambda run, browser, port, needs, _: beside_streams(run, browser, port, needs),
    "sheet": lambda run, browser, port, needs, _: key_sheet(run, browser, port, needs),
    "keys-b": lambda run, browser, port, needs, _: keys_do_what_they_say(run, browser, port, needs, "B"),
    "keys-e": lambda run, browser, port, needs, _: keys_do_what_they_say(run, browser, port, needs, "E", lambda state: state.startswith("Streams")),
    "keys-e2": lambda run, browser, port, needs, _: keys_do_what_they_say(run, browser, port, needs, "E", lambda state: not state.startswith(("Streams", "Settings"))),
    "keys-e3": lambda run, browser, port, needs, _: keys_do_what_they_say(run, browser, port, needs, "E", lambda state: state.startswith("Settings")),
    "words": lambda run, browser, port, needs, _: (streams_words(run, browser, port, needs), drawer_head(run, browser, port, needs)),
}


SWITCH = """() => {
  const seg = (id) => document.getElementById(id);
  const tip = (id) => (seg(id).matches('[data-tip-on]') && document.querySelector('.tip-box:popover-open') ? 'visible' : 'hidden');
  return {
    view: document.body.dataset.view,
    agents: seg('agents-pill').getAttribute('aria-pressed'), day: seg('day-pill').getAttribute('aria-pressed'),
    needsPressed: seg('needs-pill').getAttribute('aria-pressed'), needsExpanded: seg('needs-pill').getAttribute('aria-expanded'),
    agentsTip: tip('agents-pill'), dayTip: tip('day-pill'),
    agentsBg: getComputedStyle(seg('agents-pill')).backgroundColor, dayBg: getComputedStyle(seg('day-pill')).backgroundColor,
    active: document.activeElement?.id ?? null,
  };
}"""


def view_switch(run, browser, port, needs):
    """#879: Agents and Today are one icon view switch; Needs you is its own toggle, at AJ's split width."""
    for layout in ("E", "B"):
        tag = f"view switch {layout} at 960"
        page = open_wall(browser, port, layout, 960, 1080, needs)
        group = page.get_by_role("group", name="View", exact=True)
        names = group.get_by_role("button").evaluate_all("(bs) => bs.map((b) => b.id)")
        run.check(names == ["agents-pill", "day-pill"], f"{tag}: one group named View holds the two segments, Needs you outside it", names)
        named = [group.get_by_role("button", name=n, exact=True, pressed=p).count() for n, p in (("Agents", True), ("Timeline", False))]
        run.check(named == [1, 1], f"{tag}: a screen reader hears Agents (pressed) and Timeline (not pressed)", named)
        text = page.evaluate("[document.getElementById('agents-pill').textContent, document.querySelectorAll('#agents-pill .rp-count').length]")
        run.check(not any(ch.isdigit() for ch in text[0]) and text[1] == 0, f"{tag}: Agents carries no working count (the tally says it)", text)
        seg = page.evaluate("[...document.querySelectorAll('.vs-seg')].map((b) => { const r = b.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.height), b.querySelector('svg') ? 1 : 0]; })")
        run.check(len(seg) == 2 and seg[0] == seg[1] and seg[0][2] == 1 and seg[0][1] >= 24, f"{tag}: two icon segments side by side on one track, each a 24 px target or more", seg)
        page.click("#day-pill")
        page.mouse.move(900, 1000)
        s = page.evaluate(SWITCH)
        run.check(s["view"] == "day" and s["day"] == "true" and s["agents"] == "false", f"{tag}: a click on Today shows Today", s)
        run.check(s["dayBg"] != s["agentsBg"], f"{tag}: the shown view's segment is filled", [s["dayBg"], s["agentsBg"]])
        page.click("#day-pill")
        page.mouse.move(900, 1000)
        s = page.evaluate(SWITCH)
        run.check(s["view"] == "day" and s["day"] == "true", f"{tag}: a click on the shown segment keeps it", s["view"])
        filled = s["dayBg"]
        page.hover("#day-pill")
        page.wait_for_timeout(50)
        s = page.evaluate(SWITCH)
        run.check(s["dayBg"] == filled, f"{tag}: the shown segment stays filled under the pointer", [s["dayBg"], filled])
        page.click("#agents-pill")
        s = page.evaluate(SWITCH)
        run.check(s["view"] == "agents" and s["agents"] == "true" and s["day"] == "false", f"{tag}: a click on Agents shows the agents", s)
        page.mouse.move(900, 1000)
        page.keyboard.press("t")
        s = page.evaluate(SWITCH)
        run.check(s["view"] == "day" and s["day"] == "true", f"{tag}: T shows Today", s["view"])
        page.keyboard.press("t")
        s = page.evaluate(SWITCH)
        run.check(s["view"] == "agents" and s["agents"] == "true", f"{tag}: T again goes back to the agents (A pans Today's clock)", s["view"])
        page.keyboard.press("n")
        page.keyboard.press("a")
        page.wait_for_timeout(150)
        s = page.evaluate(SWITCH)
        run.check(s["view"] == "agents" and s["agents"] == "true", f"{tag}: A from Needs you shows the agents", s["view"])
        if layout == "E":
            run.check(s["needsExpanded"] == "true", f"{tag}: and leaves the drawer open", s["needsExpanded"])
            page.keyboard.press("Escape")
        # Needs you: a drawer over the agents in Amber Door, a room of its own in Two rooms; a toggle in both.
        page.click("#needs-pill")
        page.wait_for_timeout(150)
        s = page.evaluate(SWITCH)
        if layout == "E":
            run.check(s["view"] == "agents" and s["needsExpanded"] == "true" and s["needsPressed"] is None, f"{tag}: Needs you opens its drawer, announced expanded and never pressed too", s)
            run.check(s["agents"] == "true" and s["day"] == "false", f"{tag}: the agents stay the shown view under the drawer", s)
        else:
            run.check(s["view"] == "needs" and s["needsPressed"] == "true" and s["needsExpanded"] is None, f"{tag}: Needs you opens its room, announced pressed", s)
            run.check(s["agents"] == "false" and s["day"] == "false", f"{tag}: neither view is shown while the room covers the wall", s)
        if page.evaluate("document.getElementById('needs').matches(':modal')"):
            page.mouse.click(20, 500)  # over the page, dimmed: a click on the button is one outside it
        else:
            page.click("#needs-pill")
        page.wait_for_timeout(150)
        s = page.evaluate(SWITCH)
        shut = s["needsExpanded"] == "false" if layout == "E" else s["needsPressed"] == "false"
        run.check(s["view"] == "agents" and shut and s["agents"] == "true", f"{tag}: a second click on Needs you shuts it", s)
        # The tooltip names the segment on hover and on keyboard focus; Escape hides it (WCAG 1.4.13).
        away = lambda: page.mouse.move(2, 2)  # noqa: E731, off the pills and off Today's streams, whose card takes the first Escape
        page.hover("#day-pill")
        page.wait_for_timeout(100)
        early = page.evaluate(SWITCH)["dayTip"]
        run.check(early == "hidden", f"{tag}: a pointer passing over names nothing yet", early)
        away()
        page.wait_for_timeout(600)
        late = page.evaluate(SWITCH)["dayTip"]
        run.check(late == "hidden", f"{tag}: a pointer that passed over names nothing later", late)
        page.hover("#day-pill")
        page.wait_for_timeout(700)
        # The pointer can move onto the tip and it stays (WCAG 1.4.13, hoverable); leaving hides it.
        tip = page.evaluate("(() => { const r = document.querySelector('.tip-box').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
        page.mouse.move(tip[0], tip[1], steps=12)
        on_tip = page.evaluate(SWITCH)["dayTip"]
        away()
        page.wait_for_timeout(200)
        gone = page.evaluate(SWITCH)["dayTip"]
        run.check(on_tip == "visible" and gone == "hidden", f"{tag}: the pointer rests on the tip, and leaving hides it", [on_tip, gone])
        page.hover("#day-pill")
        page.wait_for_timeout(700)
        shown = page.evaluate(SWITCH)["dayTip"]
        page.keyboard.press("Escape")
        s = page.evaluate(SWITCH)
        run.check(shown == "visible" and s["dayTip"] == "hidden" and s["view"] == "agents", f"{tag}: hover names Today, Escape hides it", [shown, s["dayTip"], s["view"]])
        # Escape spent on a showing tip is not also the back key: Today stays.
        away()
        page.click("#day-pill")
        away()
        page.hover("#work-open")
        page.wait_for_timeout(700)
        tip = "document.querySelector('#work-open').matches('[data-tip-on]') ? 'visible' : 'hidden'"
        shown = page.evaluate(tip)
        page.keyboard.press("Escape")
        s = page.evaluate(SWITCH)
        run.check([shown, page.evaluate(tip), s["view"]] == ["visible", "hidden", "day"], f"{tag}: Escape over a shown tip hides it and stays on Today", [shown, page.evaluate(tip), s["view"]])
        # The one tip that names Esc keeps its word: it goes, and so does Today (#1129).
        away()
        page.hover("#agents-pill")
        page.wait_for_timeout(700)
        shown = [page.evaluate(SWITCH)["agentsTip"], page.evaluate("document.querySelector('.tip-box kbd').textContent")]
        page.keyboard.press("Escape")
        s = page.evaluate(SWITCH)
        run.check(shown == ["visible", "Esc"] and s["agentsTip"] == "hidden" and s["view"] == "agents", f"{tag}: over Agents' tip, which says Esc, Escape goes back to the agents", [shown, s["agentsTip"], s["view"]])
        # A click on the tip itself picks nothing.
        away()
        page.click("#day-pill")
        away()
        page.hover("#agents-pill")
        page.wait_for_timeout(700)
        box = page.evaluate("(() => { const r = document.querySelector('.tip-box').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2, r.width]; })()")
        page.mouse.move(box[0], box[1])
        page.mouse.down()
        page.mouse.up()
        s = page.evaluate(SWITCH)
        run.check(box[2] > 0 and s["view"] == "day", f"{tag}: a click on a tip picks nothing", [box, s["view"]])
        # A click inside the wait names nothing afterwards.
        away()
        page.hover("#day-pill")
        page.mouse.down()
        page.mouse.up()
        page.wait_for_timeout(700)
        s = page.evaluate(SWITCH)
        run.check(s["view"] == "day" and s["dayTip"] == "hidden", f"{tag}: a click before the wait ends names nothing", [s["view"], s["dayTip"]])
        # A press on a named segment hides its name: the click picks.
        away()
        page.hover("#agents-pill")
        page.wait_for_timeout(700)
        shown = page.evaluate(SWITCH)["agentsTip"]
        page.mouse.down()
        s = page.evaluate(SWITCH)
        page.mouse.up()
        run.check(shown == "visible" and s["agentsTip"] == "hidden", f"{tag}: a press hides the name", [shown, s["agentsTip"]])
        # After a click, focus stays on the segment: the wall's Escape or any key neither pins a tip nor turns hover tips off.
        away()
        page.click("#agents-pill")
        away()
        page.click("#day-pill")
        away()
        page.keyboard.press("Escape")
        page.wait_for_timeout(700)
        s = page.evaluate(SWITCH)
        run.check(s["view"] == "agents" and s["active"] == "day-pill" and s["dayTip"] == "hidden" and s["agentsTip"] == "hidden", f"{tag}: Escape after a click goes back and pins no tip", s)
        page.hover("#day-pill")
        page.wait_for_timeout(700)
        s = page.evaluate(SWITCH)
        run.check(s["dayTip"] == "visible", f"{tag}: after a click and Escape, hover still names Today", s["dayTip"])
        away()
        page.click("#day-pill")
        away()
        page.keyboard.press("t")
        page.wait_for_timeout(700)
        s = page.evaluate(SWITCH)
        run.check(s["view"] == "agents" and s["dayTip"] == "hidden" and s["agentsTip"] == "hidden", f"{tag}: a key after a click pins no tip", s)
        # The window losing focus and getting it back, after a click and a key, pins nothing (review r3).
        cdp = page.context.new_cdp_session(page)
        cdp.send("Emulation.setFocusEmulationEnabled", {"enabled": False})
        win = cdp.send("Browser.getWindowForTarget")["windowId"]
        away()
        page.click("#day-pill")
        away()
        page.keyboard.press("Escape")
        cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": {"windowState": "minimized"}})
        page.wait_for_timeout(150)
        cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": {"windowState": "normal"}})
        page.wait_for_timeout(700)
        s = page.evaluate(SWITCH)
        cdp.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        cdp.detach()
        run.check(s["active"] == "day-pill" and s["dayTip"] == "hidden" and s["agentsTip"] == "hidden", f"{tag}: a click, Escape and the window coming back pin no tip", s)
        # An Escape pressed away from the switch (the wall's back key) leaves its tooltips alone.
        page.focus("#needs-pill")
        page.keyboard.press("t")
        page.keyboard.press("Escape")
        page.hover("#day-pill")
        page.wait_for_timeout(700)
        s = page.evaluate(SWITCH)
        run.check(s["view"] == "agents" and s["dayTip"] == "visible", f"{tag}: after Escape elsewhere, hover still names Today", [s["view"], s["dayTip"]])
        # The keyboard: Tab names a segment at once, Escape hides it and keeps focus and view, the next Tab names the next.
        away()
        page.focus("#needs-pill")
        page.keyboard.press("Tab")
        s = page.evaluate(SWITCH)
        run.check(s["active"] == "agents-pill" and s["agentsTip"] == "visible", f"{tag}: Tab reaches Agents from Needs you and its name shows", [s["active"], s["agentsTip"]])
        page.keyboard.press("Escape")
        s = page.evaluate(SWITCH)
        run.check(s["active"] == "agents-pill" and s["agentsTip"] == "hidden" and s["view"] == "agents", f"{tag}: Escape hides a focused segment's name and keeps focus and view", [s["active"], s["agentsTip"], s["view"]])
        page.keyboard.press("Tab")
        s = page.evaluate(SWITCH)
        run.check(s["active"] == "day-pill" and s["dayTip"] == "visible" and s["agentsTip"] == "hidden", f"{tag}: the next Tab names Today", [s["active"], s["dayTip"], s["agentsTip"]])
        page.keyboard.press("Shift+Tab")
        page.keyboard.press("Enter")
        page.keyboard.press("Tab")
        page.keyboard.press("Space")
        s = page.evaluate(SWITCH)
        run.check(s["active"] == "day-pill" and s["view"] == "day", f"{tag}: Tab and Space pick Today from the keyboard", [s["active"], s["view"]])
        page.keyboard.press("Tab")
        s = page.evaluate(SWITCH)
        run.check(s["active"] not in ("agents-pill", "day-pill") and s["dayTip"] == s["agentsTip"] == "hidden", f"{tag}: Tab past the switch leaves no name behind", [s["active"], s["dayTip"], s["agentsTip"]])
        if layout == "E":
            # Compact cards change nothing in the header: the switch keeps its geometry and still swaps views.
            page.evaluate("document.getElementById('settings-open').click(); document.querySelector('#row-card_density [data-value=compact]').click(); document.getElementById('settings-back').click()")
            page.click("#agents-pill")
            page.wait_for_timeout(150)
            compact = page.evaluate("[document.getElementById('wall').dataset.density, [...document.querySelectorAll('.vs-seg')].map((b) => { const r = b.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.height), b.querySelector('svg') ? 1 : 0]; })]")
            page.click("#day-pill")
            v = page.evaluate(SWITCH)["view"]
            run.check(compact[0] == "compact" and compact[1] == seg and v == "day", f"{tag}: compact density keeps the switch as it was and working", [compact, seg, v])
        run.check(page.errors == [], f"{tag}: no page error", page.errors)
        page.close()
    # A key that shuts Needs you from one of its rows puts focus on a control, never the page:
    # A on the Agents segment, N and T on Needs you. Amber Door's drawer: beside_streams.
    for layout in ("B", "D"):
        page = open_wall(browser, port, layout, 960, 1080, needs)
        for key, view, lands in (("n", "agents", "needs-pill"), ("t", "day", "needs-pill"), ("a", "agents", "agents-pill")):
            page.focus("#needs-pill")
            page.keyboard.press("n")
            page.wait_for_timeout(150)
            opened = page.evaluate("[document.body.dataset.view, document.querySelector('#needs-room').contains(document.activeElement)]")
            page.keyboard.press(key)
            page.wait_for_timeout(150)
            s = page.evaluate(SWITCH)
            run.check(opened == ["needs", True] and s["view"] == view and s["active"] == lands, f"view switch {layout} at 960: N, then {key.upper()} from a row, and focus lands on {lands}", [opened, s["view"], s["active"]])
        page.close()
    # A touch screen (the served wall on a tablet): a tap picks the view and leaves no tooltip or key chip.
    ctx = browser.new_context(viewport={"width": 1024, "height": 768}, is_mobile=True, has_touch=True, color_scheme="dark", reduced_motion="reduce")
    page = ctx.new_page()
    page.goto(f"http://127.0.0.1:{port}/src/wall.html?demo=8")
    page.wait_for_function("document.querySelectorAll('#wall > .card').length > 0")
    page.evaluate("document.documentElement.classList.add('served')")
    media = page.evaluate("[matchMedia('(hover: none)').matches, matchMedia('(pointer: coarse)').matches]")
    page.tap("#day-pill")
    page.wait_for_timeout(700)
    s = page.evaluate(SWITCH)
    page.keyboard.press("Shift+Tab")  # a keyboard on the tablet: the tooltip shows, with no key
    kbd = page.evaluate("[...document.querySelectorAll('.tip-box:popover-open kbd')].map((k) => getComputedStyle(k).display)")
    size = page.evaluate("[...document.querySelectorAll('.vs-seg')].map((b) => { const r = b.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; })")
    run.check(media == [True, True], "view switch on touch: the context is a touch screen", media)
    run.check(s["view"] == "day" and s["dayTip"] == "hidden", "view switch on touch: a tap shows Today and leaves no tooltip", [s["view"], s["dayTip"]])
    run.check(kbd and all(d == "none" for d in kbd), "view switch on touch: no key chip where there is no keyboard", kbd)
    run.check(all(w >= 44 and h >= 44 for w, h in size), "view switch on touch: each segment is 44 px both ways", size)
    ctx.close()


def flow_b(run, page, needs):
    """Answer, Done, Undo and the keys, on Two rooms at 1920."""
    tag = "B keys"
    # Answer on the first blocked row reaches the wall's jump with the card's id and session name.
    page.click(".ny-blocked >> nth=0 >> .ny-answer")
    page.wait_for_timeout(100)
    jumps = [a for c, a in state(page)["calls"] if c == "jump_to_terminal"]
    first = next(x for x in page.snapshot["sessions"] if x["status"] == "needs_you")
    run.check(jumps == [{"id": first["session_id"], "name": first["name"]}], f"{tag}: Answer jumps to the session's terminal", jumps)
    # Move to the first ask with j, past the two blocked rows.
    page.click("#needs-page-title")
    for _ in range(3):
        page.keyboard.press("j")
    s = state(page)
    first_item = page.evaluate("document.querySelector('.ny-item.is-focused')?.dataset.key")
    run.check(first_item is not None and first_item.startswith("- 📋"), f"{tag}: j walks down to the first ask", first_item)
    before = int(s["pill"])
    page.keyboard.press("e")
    page.wait_for_timeout(400)
    s = state(page)
    done = [a for c, a in s["calls"] if c == "needs_done"]
    at = needs.split("\n").index(first_item.split("\n")[0])
    run.check(done == [{"seen": needs, "block": first_item, "line": at}], f"{tag}: E sends the item's exact lines, where they start and the file it read", done)
    run.check(int(s["pill"]) == before - 1 and s["rows"] == before - 1, f"{tag}: the count ticks down and the row leaves", [s["pill"], s["rows"]])
    text = page.evaluate("window.__needsText")
    run.check(first_item not in text, f"{tag}: the file no longer holds the item", None)
    run.check(s["toast"] and s["toast"].startswith("Done:") and "Undo" in s["toast"], f"{tag}: a toast offers Undo", s["toast"])
    # Enter after E opens the focused item; it never undoes.
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    s = state(page)
    run.check(not [c for c, _ in s["calls"] if c == "needs_undo"], f"{tag}: Enter after E is not Undo", [c for c, _ in s["calls"]])
    # Ctrl+C belongs to the selection.
    page.keyboard.press("Control+c")
    page.wait_for_timeout(100)
    run.check("Copied" not in (state(page)["toast"] or ""), f"{tag}: Ctrl+C is not the room's C", state(page)["toast"])
    page.keyboard.press("u")
    page.wait_for_timeout(400)
    s = state(page)
    undo = [a for c, a in s["calls"] if c == "needs_undo"]
    run.check(len(undo) == 1 and undo[0]["undo"]["block"] == first_item, f"{tag}: U puts back that block alone", undo)
    run.check(page.evaluate("window.__needsText") == needs and int(s["pill"]) == before, f"{tag}: the file and the count are as before", s["pill"])
    run.check(s["active"] == first_item and "Put back" not in (s["toast"] or ""), f"{tag}: the row it put back has the focus, and no message says so (#1177)", [s["active"], s["toast"]])
    # Holding E removes one row, not several.
    calls = len([c for c, _ in state(page)["calls"] if c == "needs_done"])
    page.keyboard.down("e")
    page.evaluate("for (let i = 0; i < 4; i++) (document.activeElement ?? document.body).dispatchEvent(new KeyboardEvent('keydown', { key: 'e', repeat: true, bubbles: true }))")
    page.keyboard.up("e")
    page.wait_for_timeout(400)
    held = len([c for c, _ in state(page)["calls"] if c == "needs_done"]) - calls
    run.check(held == 1, f"{tag}: holding E marks one item done", held)
    page.keyboard.press("u")
    page.wait_for_timeout(300)
    # E then U at once, inside the file watcher's quiet time: the file never looks changed to it.
    page.keyboard.press("e")
    page.wait_for_timeout(30)
    page.keyboard.press("u")
    page.wait_for_timeout(700)
    s = state(page)
    run.check(page.evaluate("window.__needsText") == needs and int(s["pill"]) == before and s["rows"] == before, f"{tag}: E then U at once shows the item again", [s["pill"], s["rows"]])
    # Two Dones in a row: the writer keeps only the newer Done's Undo, so one Undo toast shows,
    # and it is the newer one's.
    page.locator(".ny-item .ny-done").nth(0).click()
    page.wait_for_timeout(300)
    page.locator(".ny-item .ny-done").nth(0).click()
    page.wait_for_timeout(300)
    second = [a for c, a in state(page)["calls"] if c == "needs_done"][-1]["block"]
    offers = page.evaluate("[...document.querySelectorAll('#room-toast .rt-item')].filter((t) => t.querySelector('.rt-action')).map((t) => t.querySelector('.rt-text').textContent)")
    title = second.split("**")[1].rstrip(":") if "**" in second else second
    run.check(len(offers) == 1 and title in offers[0], f"{tag}: two Dones in a row leave one Undo toast, the newer one's", offers)
    page.locator("#room-toast .rt-action").first.click()
    page.wait_for_timeout(300)
    undo = [a for c, a in state(page)["calls"] if c == "needs_undo"]
    run.check(undo and undo[-1]["undo"]["block"] == second, f"{tag}: its Undo puts back the newer Done", undo[-1:] and undo[-1]["undo"]["block"])
    page.evaluate("(t) => { window.__needsText = t; window.__republish(); }", needs)
    page.wait_for_timeout(200)
    # Twins: Done on the second removes the second, and the first stays in view.
    twin = "- 📋 **Twin:** same words"
    page.evaluate("(t) => { window.__needsText = t; window.__republish(); }", needs.replace("## When convenient\n", f"## When convenient\n\n{twin}\n", 1).replace("## Coming up\n", f"## Coming up\n\n{twin}\n", 1))
    page.wait_for_timeout(200)
    lines_before = page.evaluate("window.__needsText").split("\n")
    page.locator(".ny-item", has_text="same words").nth(1).locator(".ny-done").click()
    page.wait_for_timeout(500)
    after = page.evaluate("window.__needsText").split("\n")
    gone = [i for i, ln in enumerate(lines_before) if ln == twin]
    run.check(after.count(twin) == 1 and after.index(twin) == gone[0], f"{tag}: Done on the second twin removes the second", gone)
    run.check(page.locator(".ny-item", has_text="same words").count() == 1, f"{tag}: the twin left stays in view", page.locator(".ny-item", has_text="same words").count())
    page.evaluate("(t) => { window.__needsText = t; window.__republish(); }", needs)
    page.wait_for_timeout(200)
    # An agent's edit the wall has not shown yet: Done writes nothing and says why.
    edited = "- 📋 **Agent:** added a moment ago\n" + needs
    page.evaluate("(t) => { window.__needsText = t; }", edited)
    page.locator(".ny-item .ny-done").first.click()
    page.wait_for_timeout(300)
    s = state(page)
    run.check(page.evaluate("window.__needsText") == edited and s["toast"] and "changed since" in s["toast"], f"{tag}: Done on a file changed since it was shown writes nothing and says so", s["toast"])
    page.evaluate("(t) => { window.__needsText = t; window.__republish(); }", needs)
    page.wait_for_timeout(200)
    # A problem from the last read clears as soon as Done writes a file the room reads, not at the next read.
    page.evaluate("window.__noFollow = true; window.__needs.onmessage({ path: 'C:/demo/needs-you.md', text: window.__needsText, problem: 'The Needs you file could not be read: test' })")
    shown = page.evaluate("!document.querySelector('#needs-room .ny-problem').hidden")
    page.locator(".ny-item .ny-done").first.click()
    page.wait_for_timeout(150)
    gone = page.evaluate("document.querySelector('#needs-room .ny-problem').hidden")
    run.check(shown and gone, f"{tag}: Done's written file clears the last read's problem line", [shown, gone])
    page.evaluate("(t) => { window.__noFollow = false; window.__needsText = t; window.__republish(); }", needs)
    page.wait_for_timeout(200)
    # N, A and Esc do nothing behind a dialog.
    page.evaluate("document.getElementById('portrait').showModal()")
    page.keyboard.press("a")
    run.check(state(page)["view"] == "needs", f"{tag}: A does nothing behind a dialog", state(page)["view"])
    page.evaluate("document.getElementById('portrait').close()")
    # A session that blocks while Needs you is open: a toast names it; Enter shows its card.
    snap = json.loads(json.dumps(page.snapshot))
    victim = next(x for x in snap["sessions"] if x["status"] == "working")
    victim["status"] = "needs_you"
    victim["reason"] = "approve Bash"
    victim["status_at"] = int(time.time())
    page.click("#needs-page-title")
    page.evaluate("(s) => window.__channel.onmessage(s)", snap)
    page.wait_for_timeout(300)
    s = state(page)
    run.check(s["toast"] and "needs you" in s["toast"], f"{tag}: a new block shows a toast naming the session", s["toast"])
    run.check(s["view"] == "needs", f"{tag}: the view never switches itself", s["view"])
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    s = state(page)
    run.check(s["view"] == "agents" and s["active"] == victim["session_id"], f"{tag}: Enter on the toast focuses that session's card", [s["view"], s["active"]])
    run.check((s["toast"] or "").startswith("Done: "), f"{tag}: and the Undo from before waits on", s["toast"])
    page.keyboard.press("n")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)  # it leaves in 200 ms at most
    s = state(page)
    run.check(s["view"] == "needs" and not s["toast"], f"{tag}: Esc closes the message first", [s["view"], s["toast"]])
    page.keyboard.press("Escape")
    run.check(state(page)["view"] == "agents", f"{tag}: Esc returns to Agents", state(page)["view"])


SHOWN = """(id) => {
  const card = document.querySelector(`#wall > .card[data-key="${id}"]`);
  const r = card.getBoundingClientRect();
  // Each corner and the middle: a panel over one side of the card covers it too.
  const spots = [[0.5, 0.5], [0.05, 0.1], [0.95, 0.1], [0.05, 0.9], [0.95, 0.9]];
  const at = spots.map(([x, y]) => document.elementFromPoint(r.x + r.width * x, r.y + r.height * y)).find((e) => !card.contains(e));
  return {
    view: document.body.dataset.view, panel: document.querySelector('#needs-room').checkVisibility(),
    focused: document.activeElement === card, inView: r.top >= 0 && r.bottom <= innerHeight + 1,
    seen: at === undefined, over: at?.id || at?.className || null,
  };
}"""


OPENS = {"day": "t", "settings": "Control+,", "needs": "n"}


def ask_end(page):
    """Open a card's End question."""
    page.locator("#wall > .card .menu:not([hidden])").first.click()
    page.click("#session-menu [data-act=end]")


def out_of_sight(run, browser, port, needs):
    """What the page cannot show is said (#1177): a card finishing while it is scrolled away, an item put back with the room closed."""
    page = open_wall(browser, port, "E", 900, 600, needs)
    page.evaluate("document.getElementById('settings-open').click(); document.querySelector('#row-card_density [data-value=comfortable]').click(); document.getElementById('settings-back').click()")
    page.wait_for_timeout(300)
    snap = json.loads(json.dumps(page.snapshot))
    far = page.evaluate("""() => {
      const cards = [...document.querySelectorAll('#wall > .card')].map((c) => [c.dataset.key, c.getBoundingClientRect().top]);
      return cards.filter(([, top]) => top > innerHeight).map(([key]) => key);
    }""")
    done = next((x for x in snap["sessions"] if x["status"] == "working" and x["session_id"] in far), None)
    run.check(done is not None, "out of sight: a working card is below the fold", len(far))
    if done:
        done["status"], done["status_at"] = "done", int(time.time())
        page.evaluate("(s) => window.__channel.onmessage(s)", snap)
        page.wait_for_timeout(300)
        gone = not page.evaluate(SHOWN, done["session_id"])["inView"]
        run.check(gone and " finished." in (state(page)["toast"] or ""), "out of sight: a card that finished below the fold is told of", [gone, state(page)["toast"]])
    page.keyboard.press("n")
    page.wait_for_timeout(200)
    for _ in range(9):  # past the blocked rows, to the first ask
        if page.evaluate("Boolean(document.querySelector('.ny-item.is-focused'))"):
            break
        page.keyboard.press("j")
    page.keyboard.press("e")
    page.wait_for_timeout(300)
    page.keyboard.press("n")
    page.wait_for_timeout(300)
    closed = not state(page)["room"]
    page.locator("#room-toast .rt-action", has_text="Undo").click(timeout=3000)
    page.wait_for_timeout(400)
    said = page.locator("#live").text_content()
    run.check(closed and said.endswith(" is back") and "Put back" not in (state(page)["toast"] or ""), "out of sight: with the room closed, only a screen reader hears that an item is back", [closed, said, state(page)["toast"]])
    run.check(page.errors == [], "out of sight: no page error", page.errors)
    page.close()


# The cards wholly on the screen, by id: what a reader can see without a message.
WHOLE = """() => [...document.querySelectorAll('#wall > .card')].filter((c) => {
  const box = c.getBoundingClientRect();
  return c.checkVisibility() && box.top >= document.querySelector('.bar').getBoundingClientRect().bottom - 1 && box.bottom <= innerHeight + 1;
}).map((c) => c.dataset.key)"""


def finish_told(run, browser, port, needs):
    """A finish is told unless its card can be seen once the wall is drawn again (#1177): one that folds away as it
    finishes, the second of two, one in a window that is not shown."""
    texts = "[...document.querySelectorAll('#room-toast .rt-text')].map((t) => t.textContent)"
    shut = "document.querySelectorAll('#room-toast .rt-close').forEach((b) => b.click())"

    def many(page, n):
        """`n` sessions, copies of the demo's working ones after its first."""
        first, *rest = json.loads(json.dumps(page.snapshot))["sessions"]
        busy = [s for s in rest if s["status"] == "working"]
        sessions = [first, *({**busy[i % len(busy)], "session_id": f"many-{i}", "orchestrator": False} for i in range(n - 1))]
        return {**page.snapshot, "sessions": sessions, "speaking": None}

    def tell(page, snap):
        page.evaluate("(s) => window.__channel.onmessage(s)", snap)
        page.wait_for_timeout(500)

    def end(snap, *ids):
        for s in snap["sessions"]:
            if s["session_id"] in ids:
                s["status"], s["status_at"] = "done", int(time.time())

    for motion, width, height, n in (("reduce", 1280, 720, 24), ("no-preference", 1280, 720, 24), ("reduce", 958, 700, 20)):
        tag = f"finish told, {n} cards at {width}x{height}, {motion}"
        page = open_wall(browser, port, "E", width, height, needs, motion=motion)
        snap = many(page, n)
        tell(page, snap)
        folded, wrong = 0, []
        for key in [k for k in page.evaluate(WHOLE) if k.startswith("many-")][:12]:
            seen = key in page.evaluate(WHOLE)
            end(snap, key)
            tell(page, snap)
            after = key in page.evaluate(WHOLE)
            folded += seen and not after
            said = page.evaluate(texts)
            if len(said) != int(not after):
                wrong.append({"card": key, "in sight before": seen, "after": after, "said": said})
            page.evaluate(shut)
            page.wait_for_timeout(250)
        run.check(folded > 0, f"{tag}: some cards fold away as they finish", folded)
        run.check(not wrong, f"{tag}: a message for each card out of sight, none for one in sight", wrong)
        run.check(page.errors == [], f"{tag}: no page error", page.errors)
        page.close()

    page = open_wall(browser, port, "E", 1280, 1000, needs)
    page.evaluate("document.getElementById('settings-open').click(); document.querySelector('#row-card_density [data-value=comfortable]').click(); document.getElementById('settings-back').click()")
    snap = many(page, 16)
    tell(page, snap)
    ids = [s["session_id"] for s in snap["sessions"] if s["session_id"].startswith("many-")]
    whole = page.evaluate(WHOLE)
    near, far = next(k for k in ids if k in whole), ids[-1]
    end(snap, near, far)
    tell(page, snap)
    whole, said = page.evaluate(WHOLE), page.evaluate(texts)
    run.check(near in whole and far not in whole and len(said) == 1, "two finish at once, the first in sight: the second is told", {"in sight": whole, "said": said})
    page.evaluate(shut)
    page.wait_for_timeout(250)
    end(snap, *ids[-4:-1])
    tell(page, snap)
    three = page.evaluate(texts)
    page.click("#room-toast .rt-action", timeout=15000)
    page.wait_for_timeout(300)
    run.check(len(three) == 3 and page.evaluate(texts) == three[1:], "three finish at once out of sight: three told, and Show card takes only its own away", {"said": three, "after": page.evaluate(texts)})
    page.evaluate(shut)
    page.wait_for_timeout(250)
    whole = page.evaluate(WHOLE)
    page.evaluate("Object.defineProperty(document, 'hidden', { value: true, configurable: true })")
    near = next(s["session_id"] for s in snap["sessions"] if s["session_id"] in whole and s["status"] == "working" and s["session_id"].startswith("many-"))
    end(snap, near)
    tell(page, snap)
    run.check(len(page.evaluate(texts)) == 1, "a card that finishes while the window is not shown is told", page.evaluate(texts))
    run.check(page.errors == [], "finish told: no page error", page.errors)
    page.close()

    # Undo outlasts what others say, and a failure is not taken away by a hint.
    page = open_wall(browser, port, "B", 1920, 1000, needs)
    snap = many(page, 8)
    tell(page, snap)
    page.keyboard.press("n")
    page.wait_for_timeout(200)
    page.click("#needs-page-title")
    for _ in range(9):
        if page.evaluate("Boolean(document.querySelector('.ny-item.is-focused'))"):
            break
        page.keyboard.press("j")
    page.keyboard.press("e")
    page.wait_for_timeout(300)
    for i in range(4):
        end(snap, f"many-{i}")
        tell(page, snap)
    said = page.evaluate(texts)
    page.keyboard.press("u")
    page.wait_for_timeout(300)
    undone = len([c for c, _ in state(page)["calls"] if c == "needs_undo"])
    run.check(len(said) == 3 and any(t.startswith("Done: ") for t in said) and undone == 1, "four sessions finish and the Undo is still there, and works", {"said": said, "undone": undone})
    page.evaluate(shut)
    page.evaluate("window.__needsText += '\\n'")  # the file is not the one the room shows: Done is refused
    page.evaluate("document.querySelector('.ny-item.is-focused')?.focus()")
    page.keyboard.press("e")
    page.wait_for_timeout(300)
    failed = page.evaluate(texts)
    page.evaluate("window.__needs.onmessage({ text: '# Needs you\\n\\n- 📋 **Pick a day:** any day works.\\n' })")
    page.wait_for_timeout(100)
    page.keyboard.press("j")
    page.keyboard.press("c")
    page.wait_for_timeout(200)
    said = page.evaluate(texts)
    run.check(len(failed) == 1 and failed[0].startswith("Not done: ") and said == ["This item has no link to copy.", *failed], "a hint leaves a failure on the screen", {"failed": failed, "said": said})
    page.evaluate("window.__republish()")  # the room shows the file again, so Done works
    page.wait_for_timeout(100)
    page.keyboard.press("j")
    page.keyboard.press("e")
    page.wait_for_timeout(300)
    said = page.evaluate(texts)
    run.check(any(t.startswith("Done: ") for t in said) and not any(t.startswith("Not done") for t in said), "a Done that works takes the failure away", said)
    run.check(page.errors == [], "undo kept: no page error", page.errors)
    page.close()


def show_card(run, browser, port, needs, part=0, parts=1):
    """A card asked for ends in view, on top and focused, whatever stood over the wall (#977): by a message's
    Show card, clicked or with Enter, and by a click on the gauge, whose request the app sends as `focus`.
    A session that finished with its card in sight has no message: the card says so (#1177).
    `part` of `parts` runs every so many of the cells, to share them between processes; what is no cell runs in part 0."""
    cell = 0
    over = ("agents", "day", "settings", "day settings", "needs", "needs settings", "ledger settings")
    for layout, width, height, starts in (
        ("E", 1920, 1000, (*over, "needs full", "needs full settings", "ledger full", "ledger full settings", "portrait", "question")),
        ("E", 900, 600, (*over, "ledger")),
        ("B", 1920, 1000, ("needs", "needs settings")),
        ("D", 1920, 1000, ("needs", "needs settings")),
    ):
        for start in starts:
            for way in ("click", "Enter", "gauge"):
                # A dialog holds the pointer and the keys: only the gauge asks then. A Ledger over the page holds the keys, and has the messages in it to click.
                if (start in ("portrait", "question") and way != "gauge") or (start in ("ledger", "ledger full") and way == "Enter"):
                    continue
                cell += 1
                if cell % parts != part:
                    continue
                tag = f"{layout} at {width}, {start}, by {way}"
                page = open_wall(browser, port, layout, width, height, needs)
                snap = json.loads(json.dumps(page.snapshot))
                # The card furthest right on the screen: the one an overlay panel lies on.
                right = page.evaluate("[...document.querySelectorAll('#wall > .card')].map((c) => c.dataset.key).reverse()")
                done = min((x for x in snap["sessions"] if x["status"] == "working"), key=lambda x: right.index(x["session_id"]))
                done["status"], done["status_at"] = "done", int(time.time())
                # A dialog about sessions closes itself when one changes, so there the change comes first.
                dialog = start in ("portrait", "question")
                if dialog:
                    page.evaluate("(s) => window.__channel.onmessage(s)", snap)
                    page.wait_for_timeout(300)
                for step in start.split():
                    if step in OPENS:
                        page.keyboard.press(OPENS[step])
                    elif step == "ledger":
                        page.click("#ledger-open")
                    elif step == "portrait":
                        page.click("#wall > .card .look")
                    elif step == "question":
                        ask_end(page)
                    elif step == "full":
                        browser_suite.expand(page, "ledger" if start.startswith("ledger") else "needs")
                        if start == "needs full":  # off its button, whose Enter is its own
                            page.focus("#needs-room .ny-row")
                    page.wait_for_timeout(200)
                last = start.split()[-1]
                opened = {"agents": "true", "day": "document.body.dataset.view === 'day'", "needs": "document.querySelector('#needs-room').checkVisibility()",
                          "settings": "document.documentElement.classList.contains('settings-open')", "ledger": "document.querySelector('#ledger').open",
                          "full": "Boolean(document.querySelector('#ledger[data-mode=full], #needs[data-mode=full]'))",
                          "portrait": "document.querySelector('#portrait').open", "question": "document.querySelector('#end-dialog').open"}
                run.check(page.evaluate(opened[last]), f"{tag}: the start is as said")
                if not dialog:
                    page.evaluate("(s) => window.__channel.onmessage(s)", snap)
                    page.wait_for_timeout(300)
                offer = page.locator("#room-toast .rt-action", has_text="Show card")
                if start == "agents" or ((layout, width) == ("E", 1920) and start == "needs"):  # nothing is over the cards
                    whole = done["session_id"] in page.evaluate(WHOLE)
                    run.check(offer.count() == int(not whole), f"{tag}: a message only for a card out of sight", [whole, state(page)["toast"]])
                    if whole:
                        way = "gauge"
                if way == "gauge":
                    page.evaluate("(focus) => window.__channel.onmessage({ focus })", done["session_id"])
                elif not offer.count():
                    run.check(False, f"{tag}: the message offers Show card", state(page)["toast"])
                elif way == "click":
                    offer.click(timeout=15000)  # on a busy PC the page takes over 3 s to answer it
                else:
                    # Over Settings the page's own keys are off, so there Enter is the button's.
                    if start.endswith("settings"):
                        offer.focus()
                    page.keyboard.press("Enter")
                page.wait_for_timeout(300)
                got = page.evaluate(SHOWN, done["session_id"])
                run.check(got["focused"] and got["inView"] and got["seen"], f"{tag}: ends on the card", got)
                if (layout, width) == ("E", 1920) and start in ("needs", "needs settings"):
                    run.check(got["panel"], f"{tag}: the panel beside the wall stays", got)
                run.check(page.errors == [], f"{tag}: no page error", page.errors)
                page.close()
    if part:
        return
    # Asked for before it is drawn, it comes with the next snapshot, blocked: Needs you opens by itself, over a narrow
    # wall. With motion the new card is drawn a moment later, inside its slide; asked for with its snapshot, it is no later.
    for motion in ("reduce", "no-preference"):
        for how in ("before its snapshot", "with it"):
            page = open_wall(browser, port, "E", 900, 600, needs, motion=motion)
            late = json.loads(json.dumps(page.snapshot))
            late["sessions"].append({**late["sessions"][-1], "session_id": "late-one", "status": "needs_you", "status_at": int(time.time())})
            if how == "with it":
                page.evaluate("(s) => window.__channel.onmessage({ ...s, focus: 'late-one' })", late)
            else:
                page.evaluate("(focus) => window.__channel.onmessage({ focus })", "late-one")
                page.evaluate("(s) => window.__channel.onmessage(s)", late)
            page.wait_for_function("!document.activeViewTransition")  # past the slide
            page.wait_for_timeout(300)
            got = page.evaluate(SHOWN, "late-one")
            run.check(got["focused"] and got["inView"] and got["seen"], f"E at 900, motion {motion}: a card asked for {how} ends in view", got)
            page.close()
    # One that never comes closes nothing, on the next snapshot or after.
    page = open_wall(browser, port, "E", 1920, 1000, needs)
    page.evaluate("window.__channel.onmessage({ focus: 'gone' })")
    ask_end(page)
    for _ in range(3):
        page.evaluate("(s) => window.__channel.onmessage(s)", page.snapshot)
        page.wait_for_timeout(100)
    run.check(page.evaluate("document.querySelector('#end-dialog').open"), "a card that never comes leaves an open question open")
    page.close()
    # Asked for from a question, before it is drawn: the question goes, and the card still comes.
    page = open_wall(browser, port, "E", 1920, 1000, needs)
    ask_end(page)
    page.evaluate("window.__channel.onmessage({ focus: 'late-one' })")
    page.wait_for_timeout(100)
    page.evaluate("(s) => window.__channel.onmessage(s)", late)
    page.wait_for_timeout(300)
    got = page.evaluate(SHOWN, "late-one")
    run.check(got["focused"] and got["seen"], "asked for over an open question, a card not drawn yet still comes", got)
    page.close()


# #1067, Needs you beside Streams. What the page showed after each paint, and Streams as it stands.
BESIDE_INIT = """
localStorage.setItem('klepsydra.clockLegend', 'shut');
window.__paints = [];
// What a frame is about to paint: a new observer's first call comes after the page's own observers and before the
// paint. A task after the paint would also see the day's next update, which empties the canvas until the next frame.
window.__painted = () => new Promise((done) => requestAnimationFrame(() => {
  const o = new ResizeObserver(() => { o.disconnect(); done(window.__seen()); }); o.observe(document.body); }));
window.__watch = async (n) => { window.__paints = []; while (n--) window.__paints.push(await window.__painted()); };
window.__seen = () => {
  const root = document.getElementById('water-clock'), cs = getComputedStyle(root), ov = document.getElementById('wc-ov'), room = document.getElementById('needs');
  if (root.hidden) return null;
  const px = ov.getContext('2d').getImageData(0, 0, ov.width, Math.min(ov.height, 60)).data;
  let drawn = false; for (let i = 3; i < px.length && !drawn; i += 4) drawn = px[i] > 0;
  return { room: root.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight), streams: ov.offsetLeft + ov.offsetWidth, drawn,
    gap: room.dataset.mode === 'docked' ? Math.round(room.getBoundingClientRect().top - document.querySelector('.bar').getBoundingClientRect().bottom) : 0 };
};
"""
DIM = "rgba(0, 0, 0, 0.6)"  # what stands behind a drawer over the page (sidepanel.css)
BESIDE = """async () => {
  const seen = await window.__painted();
  const seg = (id) => document.getElementById(id).getAttribute('aria-pressed'), needs = document.getElementById('needs'), room = needs.open ? needs : document.getElementById('needs-room'), root = document.getElementById('water-clock');
  const box = (e) => { const r = e.getBoundingClientRect(); return { left: Math.round(r.left), right: Math.round(r.right), width: Math.round(r.width) }; };
  return {
    view: document.body.dataset.view, drawer: needs.open, panel: room.checkVisibility(), mode: needs.dataset.mode ?? null, dim: needs.matches(':modal') ? getComputedStyle(needs, '::backdrop').backgroundColor : null,
    streams: root.checkVisibility(), wall: document.getElementById('wall').checkVisibility(),
    agents: seg('agents-pill'), day: seg('day-pill'), expanded: document.getElementById('needs-pill').getAttribute('aria-expanded'), pressed: document.getElementById('needs-pill').getAttribute('aria-pressed'),
    pinned: document.querySelector('#water-clock .src[aria-pressed=true]')?.dataset.key ?? null,
    t0: window.__clockView?.t0, t1: window.__clockView?.t1, plot: window.__clockLayout?.plotW, seen,
    stage: box(document.getElementById('wc-stage')), room: box(room), frames: window.__frames.length, now: Date.now(),
    active: document.activeElement?.dataset?.key ?? document.activeElement?.id ?? null, inside: room.contains(document.activeElement),
    hscroll: document.documentElement.scrollWidth > innerWidth,
  };
}"""


def in_frame(page, read):
    """What READ, a function in the page, finds of the streams' canvases in a frame about to be painted. Read after a fixed wait, they can be
    empty: not drawn yet on a slow machine, or emptied by a new layout until the next frame (#1096)."""
    return page.evaluate("async () => { await window.__painted(); return (" + read + ")(); }")


def open_streams(browser, port, layout, width, height, needs, motion="reduce", scheme="dark", zoom=True, zone=None):
    """Today's streams in the app on the sample day; `zoom`: a stream pinned and the view on an hour or two of it."""
    page = open_wall(browser, port, layout, width, height, needs, scheme=scheme, motion=motion, query="?perf", init=BESIDE_INIT, zone=zone)
    page.evaluate("""async () => { const { shiftDay } = await import('/src/fleet/day.js');
      const day = await (await fetch('/scripts/fixtures/day-demo.json')).json();
      window.__dayView = shiftDay(day, Math.floor(Date.now() / 1000) - day.end); }""")
    press_day(page, width)
    page.wait_for_function("document.querySelectorAll('#water-clock .src').length > 3 && window.__clockView && window.__clockLayout")
    page.wait_for_timeout(400)
    if zoom:
        page.evaluate("document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]')[1].click()")
        plot = page.locator("#wc-plot").bounding_box()
        page.mouse.move(plot["x"] + plot["width"] * 0.5, plot["y"] + 90)
        page.keyboard.down("Control")
        for _ in range(4):
            page.mouse.wheel(0, -300)
            page.wait_for_timeout(50)
        page.keyboard.up("Control")
        page.mouse.move(3, 3)
        page.evaluate("document.activeElement.blur()")
        page.wait_for_timeout(600)
    return page


def press_day(page, width):
    page.click("#day-pill" if width > 640 else "#phone-tabs [data-view=day]")


def beside_streams(run, browser, port, needs):
    """#1067: Amber Door's drawer is a state of its own, beside Agents or Streams. Streams keep their hours, zoom,
    pin and motion as it opens, resizes and shuts; elsewhere Needs you takes the wall's place and gives it back."""

    def kept(a, b):
        return a["pinned"] == b["pinned"] is not None and abs(a["t0"] - b["t0"]) < 1 and abs(a["t1"] - b["t1"]) < 1

    def fits(p):
        return p is not None and abs(p["room"] - p["streams"]) <= 1 and p["drawn"] and p["gap"] == 0

    for width, height, motion in ((1920, 1000, "reduce"), (1280, 800, "no-preference"), (945, 1000, "reduce")):
        docks = width >= 1200
        tag = f"E at {width}, Streams"
        page = open_streams(browser, port, "E", width, height, needs, motion=motion)
        was = page.evaluate(BESIDE)
        run.check(was["view"] == "day" and was["pinned"] and was["t1"] - was["t0"] < 80000, f"{tag}: the start is Streams, zoomed, a stream pinned", was)
        ways = [("the button", "document.getElementById('needs-pill').click()"), ("N", "document.dispatchEvent(new KeyboardEvent('keydown', { key: 'n', bubbles: true }))")]
        if docks:
            ways.append(("the edge tab", "document.getElementById('needs-tab').click()"))
        for way, act in ways:
            page.evaluate(f"() => {{ window.__watch(6); {act}; }}")
            page.wait_for_function("window.__paints.length === 6")
            on, paints = page.evaluate(BESIDE), page.evaluate("window.__paints")
            run.check(on["panel"] and on["drawer"] and on["view"] == "day" and on["streams"] and not on["wall"], f"{tag}: {way} opens the drawer with Streams still there", on)
            run.check(on["day"] == "true" and on["agents"] == "false" and on["expanded"] == "true" and on["pressed"] is None, f"{tag}: {way}: the switch still says Today, the button expanded", on)
            run.check(kept(was, on), f"{tag}: {way}: the same hours and the same pin", [was, on])
            run.check(on["inside"], f"{tag}: {way}: the keyboard is in the drawer", on["active"])
            if docks:
                run.check(on["mode"] == "docked" and on["stage"]["right"] <= on["room"]["left"] and on["plot"] < was["plot"] - 300 and not on["hscroll"],
                          f"{tag}: {way}: the streams narrow to end at the drawer", on)
            else:
                run.check(on["mode"] == "modal" and on["plot"] == was["plot"] and on["dim"] == DIM, f"{tag}: {way}: the drawer covers part of the dimmed streams", on)
            run.check(all(fits(p) for p in paints), f"{tag}: {way}: every frame painted is drawn, at the width it has, a docked drawer under the bar", paints)
            page.evaluate("() => { window.__watch(6); document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })); }")
            page.wait_for_function("window.__paints.length === 6")
            off, paints = page.evaluate(BESIDE), page.evaluate("window.__paints")
            run.check(not off["panel"] and not off["drawer"] and off["view"] == "day" and kept(was, off) and off["plot"] == was["plot"], f"{tag}: {way}, then Escape: back as it was, the pin too", off)
            run.check(off["active"] == "needs-pill", f"{tag}: {way}, then Escape: the focus is on the button", off["active"])
            run.check(all(fits(p) for p in paints), f"{tag}: {way}, then Escape: every frame painted is drawn, at the width it has", paints)
        if motion == "no-preference":
            page.keyboard.press("n")
            page.wait_for_timeout(200)
            a = page.evaluate("window.__frames.length")
            page.wait_for_timeout(2500)
            run.check(page.evaluate("window.__frames.length") - a >= 3, f"{tag}: the water flows on beside the drawer", page.evaluate("window.__frames.length") - a)
            page.keyboard.press("n")
        else:
            a = page.evaluate("window.__frames.length")
            page.wait_for_timeout(800)
            run.check(page.evaluate("window.__frames.length") - a < 3, f"{tag}: reduced motion: no loop starts", page.evaluate("window.__frames.length") - a)
        # Escape from the streams' side: the drawer first, then the pin, then Agents.
        page.keyboard.press("n")
        page.evaluate("document.activeElement.blur()")
        steps = []
        for _ in range(3):
            page.keyboard.press("Escape")
            page.wait_for_timeout(100)
            s = page.evaluate(BESIDE)
            steps.append([s["drawer"], s["pinned"] is not None, s["view"]])
        run.check(steps == [[False, True, "day"], [False, False, "day"], [False, False, "agents"]], f"{tag}: Escape shuts the drawer, then unpins, then goes to Agents", steps)
        # Switching views leaves the drawer open, by the pills and by the keys.
        page.click("#needs-pill")
        views = []
        # Over the page, dimmed, only the keys reach the switch: a click there is one outside the drawer.
        t = lambda: page.keyboard.press("t")  # noqa: E731
        for do in ((lambda: page.click("#day-pill"), lambda: page.click("#agents-pill"), t, t) if docks else (t, t, t, t)):
            do()
            page.wait_for_timeout(150)
            s = page.evaluate(BESIDE)
            views.append([s["view"], s["drawer"] and s["panel"], s["day"], s["agents"]])
        run.check(views == [["day", True, "true", "false"], ["agents", True, "false", "true"]] * 2, f"{tag}: the switch and T change the view under an open drawer", views)
        # Show card: the card is on Agents. The drawer stays where it docks, and gives way where it covers.
        page.keyboard.press("t")
        page.click("#needs-room .ny-blocked .ny-card >> nth=0")
        page.wait_for_timeout(300)
        s = page.evaluate(BESIDE)
        run.check(s["view"] == "agents" and s["wall"] and s["drawer"] == docks and not s["inside"], f"{tag}: Show card goes to the card on Agents", s)
        # The button from Agents, as before.
        if s["drawer"]:
            page.click("#needs-pill")
        page.click("#needs-pill")
        if docks:
            page.click("#needs-pill")
        else:
            page.mouse.click(20, 500)
        s = page.evaluate(BESIDE)
        run.check(s["view"] == "agents" and not s["drawer"] and s["active"] == "needs-pill", f"{tag}: from Agents it opens and shuts there", s)
        run.check(page.errors == [], f"{tag}: no page error", page.errors)
        page.close()

    # The drawer's own keys are its own: Home on its separator, A on a row; and a drag of it.
    page = open_streams(browser, port, "E", 1920, 1000, needs)
    was = page.evaluate(BESIDE)
    page.click("#needs-pill")
    page.focus("#needs .side-grip")
    page.keyboard.press("Home")
    s = page.evaluate(BESIDE)
    run.check(s["room"]["width"] == 320 and kept(was, s) and s["seen"]["room"] == s["seen"]["streams"], "E, Streams: Home on the separator narrows the drawer and leaves the hours be", s)
    x, y = browser_suite.grip(page, "needs")
    page.evaluate("void window.__watch(40)")
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(1920 - 700, y, steps=14)
    page.mouse.up()
    page.wait_for_function("window.__paints.length === 40")
    s, paints = page.evaluate(BESIDE), page.evaluate("window.__paints")
    run.check(abs(s["room"]["width"] - 700) <= 6 and s["stage"]["right"] <= s["room"]["left"] and kept(was, s), "E, Streams: a drag of the separator moves both, the hours stay", s)
    run.check(len({p["room"] for p in paints}) > 2 and all(fits(p) for p in paints), "E, Streams: the streams keep to the separator in every frame of the drag", [p for p in paints if not fits(p)][:3])
    browser_suite.expand(page, "needs")
    page.keyboard.press("Escape")
    s = page.evaluate(BESIDE)
    run.check(s["mode"] == "docked" and s["view"] == "day" and kept(was, s), "E, Streams: filled and back, the same hours", s)
    # The Ledger takes the edge: one panel at a time, and Streams stay.
    page.click("#ledger-open")
    page.wait_for_timeout(300)
    s = page.evaluate(BESIDE)
    led = page.evaluate("[document.getElementById('ledger').open, document.getElementById('ledger').dataset.mode, Math.round(document.getElementById('ledger').getBoundingClientRect().left)]")
    run.check(led[:2] == [True, "docked"] and not s["drawer"] and s["expanded"] == "false" and s["view"] == "day" and kept(was, s) and s["stage"]["right"] <= led[2], "E, Streams: the Ledger takes the drawer's place beside them", [led, s])
    page.click("#needs-pill")
    page.wait_for_timeout(200)
    s = page.evaluate(BESIDE)
    run.check(s["drawer"] and s["panel"] and not page.evaluate("document.getElementById('ledger').open") and s["view"] == "day" and kept(was, s), "E, Streams: and the drawer takes it back", s)
    # Settings over it, and another layout picked there: the same state, shown that layout's way, and back.
    def pick(value):
        page.keyboard.press("Control+,")
        page.wait_for_selector("#row-needs_layout [data-value]")
        page.click(f"#row-needs_layout [data-value={value}]")
        page.wait_for_timeout(100)
        hidden = page.evaluate("document.getElementById('water-clock').hidden")
        page.click("#settings-back")
        page.wait_for_timeout(300)
        return page.evaluate(BESIDE), hidden
    s, _ = pick("E")
    run.check(s["drawer"] and s["mode"] == "docked" and s["view"] == "day" and s["streams"] and kept(was, s), "E, Streams: Settings and back leaves both", s)
    s, _ = pick("B")
    run.check(s["view"] == "needs" and s["panel"] and not s["drawer"] and not s["streams"] and s["pressed"] == "true" and s["expanded"] is None, "to Two rooms with the drawer open: Needs you in the wall's place", s)
    s, hidden = pick("E")
    run.check(hidden and s["view"] == "day" and s["drawer"] and s["mode"] == "docked" and s["streams"] and kept(was, s), "and back to Amber Door: the drawer beside the same streams, which rested under Settings", [hidden, s])
    run.check(page.errors == [], "E, Streams: no page error through keys, drags, the Ledger and Settings", page.errors)
    page.close()

    # A block: Streams' own pool says it; in a replay, which has no pool for it, the drawer opens beside them.
    page = open_streams(browser, port, "E", 1920, 1000, needs, zoom=False)
    snap = json.loads(json.dumps(page.snapshot))
    working = [x for x in snap["sessions"] if x["status"] == "working"]
    working[0].update(status="needs_you", status_at=int(time.time()))
    page.evaluate("(s) => window.__channel.onmessage(s)", snap)
    page.wait_for_timeout(300)
    s = page.evaluate(BESIDE)
    run.check(s["view"] == "day" and not s["drawer"] and page.locator("#wc-needs").is_visible(), "E, Streams: a new block raises the pool and opens no drawer", s)
    plot = page.locator("#wc-plot").bounding_box()
    page.mouse.click(plot["x"] + plot["width"] * 0.6, plot["y"] + 6)
    page.wait_for_function("!document.getElementById('wc-replay').hidden")
    working[1].update(status="needs_you", status_at=int(time.time()))
    page.evaluate("(s) => window.__channel.onmessage(s)", snap)
    page.wait_for_timeout(300)
    s = page.evaluate(BESIDE)
    run.check(s["view"] == "day" and s["drawer"] and s["mode"] == "docked" and s["active"] == f"s:{working[1]['session_id']}" and page.locator("#wc-replay").is_visible(), "E, Streams in a replay: a new block opens the drawer on its row, the replay still there", s)
    page.close()

    # Where the drawer lies over the streams, filling the window or dimming them, it answers a new block itself: on its row.
    who = working[2]["session_id"]
    for name, width, fill in (("full screen", 1920, True), ("overlay", 945, False)):
        page = open_streams(browser, port, "E", width, 700, needs, zoom=False)
        snap = json.loads(json.dumps(page.snapshot))
        page.click("#needs-pill")
        if fill:
            browser_suite.expand(page, "needs")
        page.evaluate("document.querySelector('#needs .side-body').scrollTop = 9999")
        far = page.evaluate("document.querySelector('#needs .side-body').scrollTop")
        next(x for x in snap["sessions"] if x["session_id"] == who).update(status="needs_you", status_at=int(time.time()))
        page.evaluate("(s) => window.__channel.onmessage(s)", snap)
        page.wait_for_timeout(300)
        s = page.evaluate(BESIDE)
        seen = page.evaluate("(key) => { const e = document.querySelector(`#needs-room .ny-row[data-key=\"${key}\"]`)?.getBoundingClientRect(); const b = document.querySelector('#needs .side-body').getBoundingClientRect(); return e ? [e.top - b.top, b.bottom - e.bottom] : null; }", f"s:{who}")
        run.check(far > 100 and s["active"] == f"s:{who}" and seen and min(seen) >= 0 and s["drawer"] and s["view"] == "day" and s["mode"] == ("full" if fill else "modal"),
                  f"E, {name} over Streams, scrolled down: a new block takes the focus to its row, in sight", [far, seen, s])
        page.close()

    # Full screen hides the views: picking one docks the drawer beside it, by a key inside or outside it, or the switch.
    page = open_streams(browser, port, "E", 1920, 1000, needs, motion="no-preference")
    was = page.evaluate(BESIDE)
    page.click("#needs-pill")
    for way, act, view in (("A in the drawer", lambda: page.keyboard.press("a"), "agents"), ("T in the drawer", lambda: page.keyboard.press("t"), "day"),
                           ("A with the focus on the page", lambda: page.evaluate("document.activeElement.blur()") or page.keyboard.press("a"), "agents"),
                           ("the view switch", lambda: page.evaluate("document.getElementById('day-pill').click()"), "day")):
        browser_suite.expand(page, "needs")
        full = page.evaluate(BESIDE)
        act()
        page.wait_for_timeout(250)
        s = page.evaluate(BESIDE)
        run.check(full["mode"] == "full" and s["mode"] == "docked" and s["drawer"] and s["view"] == view and (s["streams"] if view == "day" else s["wall"]), f"E, full screen: {way} docks the drawer beside {view}", [full["mode"], s])
        run.check(s["inside"] == ("in the drawer" in way or way == "the view switch"), f"E, full screen: {way}: the focus stays where it was", s["active"])
        if view == "day":
            run.check(kept(was, s) and fits(s["seen"]), f"E, full screen: {way}: the same streams, at the width they have", [was, s])
    # Nobody sees the streams behind it: their loop rests, and goes on once they show.
    count = "window.__frames.length"
    browser_suite.expand(page, "needs")
    page.wait_for_timeout(300)
    a = page.evaluate(count)
    page.wait_for_timeout(1500)
    b = page.evaluate(count)
    page.keyboard.press("w")
    page.keyboard.press("Escape")
    s = page.evaluate(BESIDE)
    page.wait_for_function(f"{count} >= {b + 3}")
    c = page.evaluate(count)
    run.check(b == a and s["mode"] == "docked" and kept(was, s) and fits(s["seen"]), "E, full screen: the streams rest behind the drawer, and Escape docks it beside a fresh frame", [a, b, c, s])
    # Show card goes to the card itself, with nothing over it.
    browser_suite.expand(page, "needs")
    page.click("#needs-room .ny-blocked .ny-card >> nth=0")
    page.wait_for_timeout(300)
    s = page.evaluate(BESIDE)
    run.check(s["view"] == "agents" and s["wall"] and not s["drawer"] and not s["inside"], "E, full screen: Show card shuts the drawer and goes to the card", s)
    run.check(page.errors == [], "E, full screen: no page error", page.errors)
    page.close()

    # Narrow: a click on the dimmed streams shuts the drawer, pins nothing and moves nothing.
    page = open_streams(browser, port, "E", 945, 1000, needs, zoom=False)
    page.click("#needs-pill")
    page.wait_for_timeout(200)
    row = page.evaluate("(() => { const r = window.__clockLayout.rows.filter((x) => x.kind === 'river')[2], p = document.getElementById('wc-plot').getBoundingClientRect(); return [p.left + 120, p.top + r.y + r.h / 2]; })()")
    before = page.evaluate(BESIDE)
    page.mouse.move(*row)
    page.mouse.down()
    page.mouse.up()
    page.wait_for_timeout(150)
    s = page.evaluate(BESIDE)
    run.check(before["drawer"] and not s["drawer"] and s["pinned"] is None and s["view"] == "day" and before["dim"] == DIM, "E at 945: a click on the dimmed streams shuts the drawer and pins no stream", [before["drawer"], s])
    page.close()

    # Phone width: a page of its own, as on Agents, and the streams at rest under it; as the window narrows, too.
    page = open_streams(browser, port, "E", 450, 900, needs)
    was = page.evaluate(BESIDE)
    page.click("#phone-tabs [data-view=needs]")
    page.wait_for_timeout(200)
    s = page.evaluate(BESIDE)
    run.check(s["view"] == "needs" and s["panel"] and not s["streams"] and not s["wall"] and s["room"]["width"] <= 450 and not s["hscroll"], "E at 450: Needs you is the page", s)
    page.click("#phone-tabs [data-view=day]")
    page.wait_for_timeout(200)
    s = page.evaluate(BESIDE)
    run.check(s["view"] == "day" and not s["panel"] and s["streams"] and kept(was, s), "E at 450: and Today is where it was", s)
    page.set_viewport_size({"width": 1280, "height": 800})
    page.wait_for_timeout(200)
    page.click("#needs-pill")
    page.wait_for_timeout(200)
    seen = []
    for w in (1280, 450, 1000, 1280):
        page.set_viewport_size({"width": w, "height": 800})
        page.wait_for_timeout(250)
        s = page.evaluate(BESIDE)
        seen.append([s["view"], s["streams"], s["panel"], s["mode"], kept(was, s) and (s["seen"] is None or fits(s["seen"]))])
    run.check(seen == [["day", True, True, "docked", True], ["needs", False, True, None, True], ["day", True, True, "modal", True], ["day", True, True, "docked", True]],
              "E: the window narrows to a phone's width and back with the drawer open", seen)
    run.check(page.errors == [], "E at 450 and back: no page error", page.errors)
    page.close()

    # Two rooms, Inbox and Floor: in the wall's place, and closing it goes back to the streams.
    for layout in ("B", "D"):
        page = open_streams(browser, port, layout, 1920, 1000, needs)
        was = page.evaluate(BESIDE)
        for way, shut in (("N", lambda: page.keyboard.press("n")), ("Escape", lambda: page.keyboard.press("Escape")), ("the button", lambda: page.click("#needs-pill"))):
            page.click("#needs-pill")
            page.wait_for_timeout(200)
            on = page.evaluate(BESIDE)
            shut()
            page.wait_for_timeout(200)
            off = page.evaluate(BESIDE)
            run.check(on["view"] == "needs" and on["panel"] and not on["streams"] and not on["drawer"] and on["day"] == on["agents"] == "false" and on["pressed"] == "true", f"{layout}: over Streams, Needs you takes their place", on)
            run.check(off["view"] == "day" and off["streams"] and not off["panel"] and off["day"] == "true" and kept(was, off) and off["active"] == "needs-pill", f"{layout}: {way} goes back to the same streams, the focus on the button", off)
        run.check(page.errors == [], f"{layout}, Streams: no page error", page.errors)
        page.close()


AXIS = """() => {
  const { labels, now } = window.__clockAxis, ov = document.getElementById('wc-ov'), ctx = ov.getContext('2d'), dpr = ov.width / ov.offsetWidth;
  const root = getComputedStyle(document.getElementById('water-clock'));
  ctx.save(); ctx.font = `500 12px ${root.getPropertyValue('--font')}`;
  const boxes = labels.map((l) => { const w = ctx.measureText(l.text).width; return { ...l, left: l.x - w / 2, right: l.x + w / 2 }; });
  ctx.restore();
  // The fullest pixel's ink between two edges and two lines of the plot.
  const ink = (x0, x1, y0, y1) => { const d = ctx.getImageData(x0 * dpr, y0 * dpr, Math.max(1, (x1 - x0) * dpr), (y1 - y0) * dpr).data; let best = 0, at = 0;
    for (let i = 3; i < d.length; i += 4) if (d[i] > best) { best = d[i]; at = i - 3; } return [d[at], d[at + 1], d[at + 2], best]; };
  const night = boxes.find((l) => l.midnight) ?? null, hour = boxes.find((l) => !l.midnight);
  const rgb = (name) => { const h = root.getPropertyValue(name).trim(); return [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)); };
  return { boxes, now, plot: ov.offsetWidth, night, text: rgb('--text'), gold: rgb('--band-gold'),
    word: night && ink(night.left, night.right, 10, 22), line: night && ink(Math.floor(night.x), Math.ceil(night.x), 25, 29), hourLine: hour && ink(Math.floor(hour.x), Math.ceil(hour.x), 25, 29) };
}"""


HEAD = """() => {
  const box = (s) => { const r = document.querySelector('#needs ' + s).getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, size: [Math.round(r.width), Math.round(r.height)] }; };
  const h = document.getElementById('needs-title'), text = document.createRange(), body = document.querySelector('#needs .side-body'), panel = document.getElementById('needs').getBoundingClientRect();
  text.selectNodeContents(h);
  return { title: { ...box('.side-title'), lines: Math.round(h.getBoundingClientRect().height / parseFloat(getComputedStyle(h).lineHeight)), ink: text.getBoundingClientRect().right },
    line: box('.side-line'), close: box('.side-close'), edge: panel.right, sideways: body.scrollWidth - body.clientWidth };
}"""


# Where the wall stands, for a key and a click to be compared by.
STANDS = """() => ({
  view: document.body.dataset.view,
  open: [...document.querySelectorAll('dialog[open], .session-menu:not([hidden])')].map((d) => d.id),
  full: document.querySelector('dialog[open] .side-expand')?.getAttribute('aria-pressed') === 'true',
  settings: !document.getElementById('settings').hidden,
  searching: document.activeElement?.id === 'settings-search-input', search: document.getElementById('settings-search-input')?.value ?? '',
  pinned: Boolean(document.querySelector('#water-clock .src[aria-pressed="true"]')),
  rows: document.querySelectorAll('.ny-row').length, asked: window.__calls.filter(([c]) => c !== 'needs_done').map(([c]) => c).slice(window.__from ?? 0),
})"""
# Every key a control names, wherever it does: its key cap, its tooltip, aria-keyshortcuts; with a selector for the control.
# One that a panel lies over, or a dialog shuts out, names nothing: nobody can point at it.
NAMES = """() => [...document.querySelectorAll('button, input')].filter((b) => {
  const r = b.getBoundingClientRect();
  return b.checkVisibility() && b.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.closest('button, input') ?? null);
}).flatMap((b) => {
  const cap = [...b.querySelectorAll('kbd')].filter((k) => getComputedStyle(k).display !== 'none').map((k) => k.textContent);
  const aria = (b.getAttribute('aria-keyshortcuts') ?? '').split(' ').filter(Boolean);
  const says = [...new Set([...cap, ...(b.dataset.tip && b.dataset.tipKey ? [b.dataset.tipKey] : []), ...aria].map((k) => ({ Esc: 'Escape', 'Ctrl+,': 'Control+,', Plus: '+' })[k] ?? k))];
  const row = b.closest('.ny-row') ? '.ny-row[aria-current="true"] ' : b.closest('dialog') ? `#${b.closest('dialog').id} ` : '';
  return says.length ? [[b.id ? `#${b.id}` : `${row}.${b.classList[0]}`, says]] : [];
})"""


def keys_do_what_they_say(run, browser, port, needs, layout, ours=lambda state: True):
    """#1129: each key a button names does what a click on that button does, in every state of each view."""
    click = lambda s: f"document.querySelector({s!r}).click()"  # noqa: E731
    press = lambda k: f"document.dispatchEvent(new KeyboardEvent('keydown', {{ key: {k!r}, bubbles: true }}))"  # noqa: E731

    def fresh(page, width=1920):
        if page.viewport_size["width"] != width:
            page.set_viewport_size({"width": width, "height": 1000})
        page.evaluate("""(text) => {
          const back = document.getElementById('settings-back');
          if (back?.checkVisibility()) { document.getElementById('settings-search-clear').click(); back.click(); }
          document.querySelector('.bar [aria-haspopup=menu][aria-expanded=true]')?.click();
          for (const d of document.querySelectorAll('dialog[open]')) {
            if (d.querySelector('.side-expand')?.getAttribute('aria-pressed') === 'true') d.querySelector('.side-expand').click();
            d.querySelector('.side-close')?.click();
          }
          for (const x of document.querySelectorAll('.rt-close')) x.click();
          document.querySelector('#water-clock .src[aria-pressed="true"]')?.click();
          document.querySelector('.ny-title-toggle[aria-expanded="true"]')?.click();
          document.getElementById('agents-pill').click();
          document.activeElement.blur();
          if (window.__needsText !== text) { window.__needsText = text; window.__republish(); }
          window.__from = window.__calls.filter(([c]) => c !== 'needs_done').length;
        }""", needs)
        page.mouse.move(3, 990)
        page.wait_for_timeout(60)

    # Each state: the presses that lead to it from the agents, and what the Agents button must name there.
    day, ledger, asks = click("#day-pill"), click("#ledger-open"), click("#needs-pill")
    pinned = click("#water-clock .src[data-key^='r:']")
    settings = click("#settings-open")
    blur = "document.activeElement.blur()"
    type_ = "(() => { const s = document.getElementById('settings-search-input'); s.focus(); s.value = 'text'; s.dispatchEvent(new Event('input', { bubbles: true })); })()"
    states = {
        "Agents": ([], ["A"]),
        "Streams": ([day], ["Escape", "T"]),
        "Streams, a stream pinned": ([day, pinned], ["T"]),
        "Streams, a stream's card open": ([day, "document.querySelector(\"#water-clock .src[data-key^='r:']\").focus()"], ["T"]),
        "Streams, Tab on Today": (["document.getElementById('agents-pill').focus()", day, "document.getElementById('agents-pill').focus()", "TAB"], ["T"]),
        "Streams, a message up": ([day, press("m")], ["T"]),
        "Streams, the Ledger open": ([day, ledger], ["T"]),
        "Streams, a stream pinned, the Ledger open": ([day, pinned, ledger], ["T"]),
        "Streams, the Ledger open and the focus outside": ([day, ledger, blur], ["Escape", "T"]),
        "Streams, the Ledger in full": ([day, ledger, click("#ledger .side-expand")], None),
        "Needs you": ([asks], ["A"]),
        "Needs you over Streams": ([day, asks], {"B": ["A"], "D": ["A"], "E": ["T"]}),
        "Needs you, no focus in it": ([asks, blur], ["A"]),
        "a narrow window, the Ledger over the page": ([ledger], None),
        "Streams, a stream pinned, left and shown again": ([day, pinned, press("t"), press("t")], ["T"]),
        "Needs you, no focus in it, Tab on Today": ([asks, "document.getElementById('agents-pill').focus()", "TAB"], ["A"]),
        "Needs you, no focus in it, a message up": ([asks, blur, press("m")], ["A"]),
        "a narrow window, Needs you over the page, a row open": ([asks, "document.querySelector('.ny-row.ny-item').focus()", click(".ny-row.ny-item .ny-title-toggle")], None),
        "Settings, on a list": ([settings, "document.querySelector('#settings select').focus()", "document.getElementById('settings-back').scrollIntoView()"], None),
        "Settings, on a slider": ([settings, "document.querySelector('#settings input[type=range]').focus()", "document.getElementById('settings-back').scrollIntoView()"], None),
        "Settings, as it opens": ([settings], None),
        "Settings": ([settings, blur], None),
        "Settings, a search typed": ([settings, type_], None),
        "Settings, a search typed and left": ([settings, type_, blur], None),
        "Needs you, a row open": ([asks, "document.querySelector('.ny-row.ny-item').focus()", click(".ny-row.ny-item .ny-title-toggle"), "document.querySelector('.ny-row.ny-item').focus()"], ["A"]),
    }
    page = open_streams(browser, port, layout, 1920, 1000, needs, zoom=False)
    for state, (steps, agents) in states.items():
        if not ours(state) or layout == "B" and any(w in state for w in ("Ledger", "Settings", "row open")):
            continue  # the same in every layout, and an open row is Amber Door's
        width = 1000 if "narrow" in state else 1920

        def reach():
            fresh(page, width)
            for step in steps:
                page.keyboard.press("Tab") if step == "TAB" else page.evaluate(step)
                page.wait_for_timeout(60)

        reach()
        named = dict(page.evaluate(NAMES))
        if "a message up" in state:  # Escape dismisses it first, so no button may promise Escape
            up = page.locator("#room-toast .rt-text").all_inner_texts()
            run.check(len(up) == 1, f"{layout}, {state}: a message is up", up)
        if agents is not None:
            want = agents[layout] if isinstance(agents, dict) else agents
            run.check(named.get("#agents-pill") == want, f"{layout}, {state}: Agents names {' and '.join(want)}", named)
        # On a list the letters pick in it and Escape shuts it: no key is the page's.
        run.check(bool(named) != (state == "Settings, on a list"), f"{layout}, {state}: {'no' if 'on a list' in state else 'some'} button names a key", named)
        for button, says in named.items():
            reach()
            page.evaluate("(s) => document.querySelector(s).click()", button)
            if button == "#settings-search-input":
                page.focus(button)
            page.wait_for_timeout(80)
            clicked = page.evaluate(STANDS)
            for key in says:
                reach()
                page.hover(button)
                # A tip that shows is one more thing Escape could be spent on.
                page.wait_for_timeout(500 if key == "Escape" and page.locator(f"{button}[data-tip]").count() else 60)
                page.keyboard.press(key, delay=30)
                page.wait_for_timeout(80)
                pressed = page.evaluate(STANDS)
                run.check(pressed == clicked, f"{layout}, {state}: {key} does what a click on {button} does", {"click": clicked, "key": pressed})
    if ours("Streams"):
        fresh(page)
        page.evaluate(day)
        page.wait_for_timeout(100)
        src = page.locator("#water-clock .src[data-key^='r:']").first.bounding_box()
        for where, x, want in (("a pointer opens a stream's card", src["x"] + src["width"] / 2, ["T"]), ("the pointer leaves it", 900, ["Escape", "T"])):
            page.mouse.move(x, src["y"] + src["height"] / 2 if want == ["T"] else 990)
            page.wait_for_timeout(700)
            named = dict(page.evaluate(NAMES)).get("#agents-pill")
            run.check(named == want, f"{layout}, Streams, {where}: Agents names {' and '.join(want)}", named)
    run.check(page.errors == [], f"{layout}: no page error", page.errors)
    page.close()


SHEET = """() => {
  const d = document.getElementById('keys-sheet');
  return { open: d.open, first: d.querySelector('.ks-group h3')?.firstChild.data ?? null,
    keys: [...d.querySelectorAll('.is-here .ks-key')].map((k) => k.textContent), groups: d.querySelectorAll('.ks-group').length,
    focus: document.activeElement?.id || document.activeElement?.className || document.activeElement?.tagName };
}"""


def key_sheet(run, browser, port, needs):
    """#1129: "?" lists every shortcut, this view's first, and gives the focus back; never while a person types."""
    page = open_streams(browser, port, "E", 1920, 1000, needs, zoom=False)
    at = lambda: page.evaluate(SHEET)  # noqa: E731

    def press(key):
        page.keyboard.press(key)
        page.wait_for_timeout(150)
        return at()

    page.focus("#day-pill")
    got = press("?")
    run.check(got["open"] and got["first"] == "The Timeline" and {"W", "A", "S", "D", "Esc", "?"} <= set(got["keys"]), "the sheet: ? opens it over Streams, its keys first", got)
    run.check(got["groups"] == 5 and got["focus"] == "ks-close", "the sheet: the other views follow, and its Close has the focus", got)
    got = press("t")
    run.check(got["open"] and page.evaluate("document.body.dataset.view") == "day", "the sheet: the keys behind it rest", got)
    got = press("Escape")
    run.check(not got["open"] and got["focus"] == "day-pill" and page.evaluate("document.body.dataset.view") == "day", "the sheet: Esc shuts it alone and gives the focus back", got)
    press("?")
    got = press("?")
    run.check(not got["open"] and got["focus"] == "day-pill", "the sheet: ? again shuts it", got)
    press("?")
    page.click("#keys-sheet .ks-close")
    run.check(not at()["open"], "the sheet: so does its Close", at())
    press("?")
    page.mouse.click(5, 500)
    page.wait_for_timeout(100)
    run.check(not at()["open"], "the sheet: so does a press outside it", at())
    page.click("#agents-pill")
    got = press("?")
    run.check(got["first"] == "The agents" and "W" not in got["keys"], "the sheet: on the agents, theirs come first", got)
    press("Escape")
    page.click("#needs-pill")
    got = press("?")
    run.check(got["first"] == "Needs you" and {"J", "K", "E"} <= set(got["keys"]), "the sheet: beside Needs you, its keys come first", got)
    run.check("A" in got["keys"], "the sheet: with the focus in Needs you, A is the wall's", got)
    press("Escape")
    page.click("#day-pill")
    page.evaluate("document.getElementById('needs-title').focus()")
    got = press("?")
    run.check(got["first"] == "Needs you" and "A" in got["keys"], "the sheet: so it is beside Streams", got)
    press("Escape")
    page.evaluate("document.activeElement.blur()")
    got = press("?")
    run.check(got["first"] == "Needs you" and "A" not in got["keys"], "the sheet: with the focus outside, A is the streams'", got)
    press("Escape")
    page.evaluate("document.querySelector('#needs .side-expand').click()")
    mode = "document.getElementById('needs').dataset.mode"
    got = {**press("?"), "mode": page.evaluate(mode)}
    run.check(got["open"] and got["mode"] == "full", "the sheet: opens over Needs you in full, whose foot names ?", got)
    press("Escape")
    page.evaluate("document.querySelector('#needs .side-expand').click()")
    page.set_viewport_size({"width": 1000, "height": 1000})
    page.wait_for_timeout(200)
    got = {**press("?"), "modal": page.evaluate("document.getElementById('needs').matches(':modal')")}
    run.check(got["open"] and got["modal"], "the sheet: and over Needs you in a narrow window", got)
    got = press("Escape")
    run.check(not got["open"] and page.evaluate("document.getElementById('needs').open"), "the sheet: Esc there leaves Needs you open", got)
    page.set_viewport_size({"width": 1920, "height": 1000})
    page.wait_for_timeout(200)
    page.click("#needs-pill")
    page.click("#settings-open")
    page.wait_for_selector("#settings-search-input")
    page.focus("#settings-back")
    got = press("?")
    run.check(got["open"] and got["first"] == "Settings", "the sheet: ? opens it over Settings too", got)
    got = press("Escape")
    run.check(not got["open"] and page.is_visible("#settings"), "the sheet: Esc there shuts the sheet and not Settings", got)
    page.focus("#settings-search-input")
    got = press("?")
    run.check(not got["open"] and page.input_value("#settings-search-input") == "?", "the sheet: ? in a field types", got)
    press("/")
    run.check(page.input_value("#settings-search-input") == "?/", "Settings: so does /", page.input_value("#settings-search-input"))
    page.fill("#settings-search-input", "")
    page.focus("#settings-back")
    for width, height in ((1280, 720), (945, 600), (660, 700)):
        page.set_viewport_size({"width": width, "height": height})
        press("?")
        fits = page.evaluate("""() => {
          const body = document.querySelector('#keys-sheet .ks-body'), box = body.getBoundingClientRect();
          const inside = [...body.querySelectorAll('.ks-row')].filter((r) => { const at = r.getBoundingClientRect(); return at.left >= box.left && at.right <= box.right; }).length;
          return { sideways: body.scrollWidth - body.clientWidth, inside, rows: body.querySelectorAll('.ks-row').length, window: box.top >= 0 && box.bottom <= innerHeight }; }""")
        run.check(fits["sideways"] <= 0 and fits["inside"] == fits["rows"] and fits["window"], f"the sheet at {width}x{height}: every key is in it, and it scrolls down only", fits)
        press("Escape")
    run.check(page.errors == [], "the sheet: no page error", page.errors)
    page.close()


def drawer_head(run, browser, port, needs):
    """The drawer's title and its × share a row at every width, the count on its line under the title."""
    sizes = {}
    for name, width, panel in (("320", 1920, 320), ("360", 1920, 360), ("480", 1920, 480), ("560", 1920, 560), ("700", 1920, 700), ("over the page", 945, None)):
        page = open_wall(browser, port, "E", width, 1000, needs, drawer_width=panel)
        page.click("#needs-pill")
        page.wait_for_timeout(200)
        for words in (None, "28 open, 12 blocked"):
            if words:
                page.evaluate("(t) => { document.querySelector('#needs .side-line').textContent = t; }", words)
            h = page.evaluate(HEAD)
            t, line, close = h["title"], h["line"], h["close"]
            tag = f"E, the drawer's head at {name}{', a long count' if words else ''}"
            run.check(t["lines"] == 1 and close["top"] < t["bottom"] and t["top"] < close["bottom"], f"{tag}: the title and the × share a row", h)
            run.check(t["ink"] <= close["left"] and close["right"] <= h["edge"] and h["sideways"] <= 0, f"{tag}: neither lies over the other or runs out of the drawer", h)
            run.check(line["top"] >= t["bottom"] and abs(line["left"] - t["left"]) <= 1, f"{tag}: the count stands under the title", h)
            sizes[tag] = close["size"]
        page.close()
    run.check({str(s) for s in sizes.values()} == {"[36, 36]"}, "E, the drawer's head: the × keeps its size at every width", sizes)


def midday():
    """A time zone in which it is between 12:00 and 13:00 now, so that the last midnight stands far from now and from both ends of the last 24 hours."""
    east = 12 - time.gmtime().tm_hour
    return f"Etc/GMT{-east:+d}" if east else "Etc/GMT"  # in these names a minus is east


def streams_words(run, browser, port, needs):
    """#1067: along the hours the accent is now's alone, midnight says its time and date in the plain ink, clear of
    its neighbours; and the lock's card says what its gold bands are."""
    near = lambda a, b: all(abs(x - y) <= 12 for x, y in zip(a, b))  # noqa: E731
    for scheme in ("dark", "light"):
        for width in (1920, 1280, 960):
            tag = f"the hours at {width}, {scheme}"
            page = open_streams(browser, port, "E", width, 1000, needs, scheme=scheme, zoom=False, zone=midday())
            for drawer in (False, True):
                if drawer:
                    page.click("#needs-pill")
                    page.wait_for_timeout(150)
                a = in_frame(page, AXIS)
                edges = sorted([[b["left"], b["right"]] for b in a["boxes"]] + ([a["now"]] if a["now"] else []))
                run.check(all(x[1] <= y[0] for x, y in zip(edges, edges[1:])) and edges[0][0] >= 0 and edges[-1][1] <= a["plot"], f"{tag}, drawer {drawer}: no word overlaps another or the ends", edges)
                night = a["night"]
                # Near now or an end it says its date alone, or gives way (fleet-calm.test.js): never at midday.
                run.check(night is not None and night["text"].startswith("00:00 "), f"{tag}, drawer {drawer}: midnight says 00:00 and its date", a["boxes"])
                if night:
                    run.check(near(a["word"], a["text"]) and not near(a["word"], a["gold"]), f"{tag}, drawer {drawer}: in the plain ink, not now's", [a["word"], a["text"], a["gold"]])
                    run.check(a["hourLine"][3] < a["line"][3] < 90 and not near(a["line"], a["gold"]), f"{tag}, drawer {drawer}: its line neutral, a little stronger than an hour's", [a["line"], a["hourLine"]])
            page.close()
    page = open_streams(browser, port, "E", 1280, 800, needs, zoom=False)
    page.hover("#water-clock .src.is-gate")
    page.wait_for_timeout(200)
    said = page.inner_text("#wc-tip")
    bands = in_frame(page, "() => { const c = document.getElementById('wc-un'), d = c.getContext('2d').getImageData(0, c.height / 2, c.width, 1).data; let n = 0; for (let i = 3; i < d.length; i += 4) n += d[i] > 0; return n; }")
    run.check("gold bands down the page" in said and bands > 0, "the lock's card says what its gold bands are, and they are there", [said, bands])
    page.close()


def capture_streams_shots(browser, port, needs, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    for width, height in [(1920, 1000), (1280, 800), (945, 1000), (450, 900)]:
        for theme in ("dark", "light"):
            page = open_streams(browser, port, "E", width, height, needs, scheme=theme, zoom=False)
            page.mouse.move(3, 3)
            page.screenshot(path=str(out_dir / f"klepsydra-1067-{width}-{theme}-shut.png"))
            if width > 640:
                page.hover("#water-clock .src.is-gate")
                page.wait_for_timeout(300)
                page.screenshot(path=str(out_dir / f"klepsydra-1067-{width}-{theme}-lock.png"))
            page.click("#needs-pill" if width > 640 else "#phone-tabs [data-view=needs]")
            page.mouse.move(3, 3)
            page.wait_for_timeout(300)
            page.screenshot(path=str(out_dir / f"klepsydra-1067-{width}-{theme}-open.png"))
            if width == 1920:
                page.focus("#needs .side-grip")
                page.keyboard.press("Home")
                page.wait_for_timeout(300)
                page.screenshot(path=str(out_dir / f"klepsydra-1067-{width}-{theme}-least.png"))
            page.close()


def flow_e(run, browser, port, needs):
    page = open_wall(browser, port, "E", 1920, 1080, needs)
    # 1. Right-edge tabs stacked when shut, clear of cards.
    shut_e = page.evaluate("""() => {
      const nt = document.getElementById('needs-tab').getBoundingClientRect();
      const lt = document.getElementById('ledger-tab').getBoundingClientRect();
      const cards = [...document.querySelectorAll('#wall .card')].map((c) => c.getBoundingClientRect());
      return {
        nt: [Math.round(nt.left), Math.round(nt.top), Math.round(nt.right), Math.round(nt.bottom)],
        lt: [Math.round(lt.left), Math.round(lt.top), Math.round(lt.right), Math.round(lt.bottom)],
        tabbed: document.body.classList.contains('side-tabbed'),
        cardsRight: Math.round(Math.max(...cards.map((c) => c.right))),
        wallWidthBefore: Math.round(document.getElementById('wall').getBoundingClientRect().width),
      };
    }""")
    run.check(
        shut_e["tabbed"]
        and shut_e["nt"][2] == 1920
        and shut_e["nt"][2] - shut_e["nt"][0] >= 24
        and shut_e["lt"][3] < shut_e["nt"][1]
        and shut_e["cardsRight"] <= shut_e["nt"][0],
        "E: shut edge tabs stack cleanly clear of the cards",
        shut_e,
    )
    # 2. Clicking the edge tab opens docked (push), a dialog by name, no dimming, wall reflows.
    page.click("#needs-tab")
    page.wait_for_timeout(150)
    docked_e = page.evaluate("""() => {
      const r = document.getElementById('needs');
      const rb = r.getBoundingClientRect();
      const wb = document.getElementById('wall').getBoundingClientRect();
      const grip = r.querySelector('.side-grip').getBoundingClientRect();
      return {
        mode: r.dataset.mode,
        docked: document.body.classList.contains('side-docked'),
        width: Math.round(rb.width),
        wallWidth: Math.round(wb.width),
        wallRight: Math.round(wb.right),
        panelLeft: Math.round(rb.left),
        modal: r.matches(':modal'),
        gripWidth: Math.round(grip.width),
        gripVis: r.querySelector('.side-grip').checkVisibility(),
        ledgerTabVis: document.getElementById('ledger-tab').checkVisibility(),
        hscroll: document.documentElement.scrollWidth > innerWidth,
      };
    }""")
    run.check(
        docked_e["mode"] == "docked"
        and page.get_by_role("dialog", name="Needs you").count() == 1
        and docked_e["docked"]
        and docked_e["width"] == 480
        and docked_e["wallWidth"] < shut_e["wallWidthBefore"]
        and docked_e["wallRight"] <= docked_e["panelLeft"]
        and not docked_e["modal"]
        and docked_e["gripWidth"] >= 10
        and docked_e["gripVis"]
        and not docked_e["ledgerTabVis"]
        and not docked_e["hscroll"],
        "E: docked panel pushes and reflows wall without dimming, wide grab zone, a dialog named Needs you",
        docked_e,
    )
    # 3. Drag resize + limits + double-click reset + prefs persistence.
    gx, gy = browser_suite.grip(page, "needs")
    page.mouse.move(gx, gy)
    page.mouse.down()
    page.mouse.move(1920 - 650, gy, steps=12)
    page.mouse.up()
    page.wait_for_timeout(150)
    dragged = page.evaluate("""() => ({
      width: Math.round(document.getElementById('needs').getBoundingClientRect().width),
      saved: window.__drawerWidth,
      wallRight: Math.round(document.getElementById('wall').getBoundingClientRect().right),
      panelLeft: Math.round(document.getElementById('needs').getBoundingClientRect().left),
    })""")
    run.check(
        abs(dragged["width"] - 650) <= 2 and abs(dragged["saved"] - 650) <= 2 and dragged["wallRight"] <= dragged["panelLeft"],
        "E: drag resize updates width, pushes wall, and persists via set_drawer_width",
        dragged,
    )
    # Double-click resets width to 480.
    page.mouse.dblclick(*browser_suite.grip(page, "needs"))
    page.wait_for_timeout(150)
    dbl = page.evaluate("({ w: Math.round(document.getElementById('needs').getBoundingClientRect().width), saved: window.__drawerWidth })")
    run.check(dbl["w"] == 480 and dbl["saved"] == 480, "E: double-click on handle resets width to 480", dbl)
    # Keyboard resize on focused handle (ArrowLeft, Home to min, End to max).
    page.locator("#needs .side-grip").focus()
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    kbd_up = page.evaluate("Math.round(document.getElementById('needs').getBoundingClientRect().width)")
    page.keyboard.press("Home")
    kbd_min = page.evaluate("({ w: Math.round(document.getElementById('needs').getBoundingClientRect().width), sw: document.querySelector('#needs .side-body').scrollWidth - document.querySelector('#needs .side-body').clientWidth })")
    page.keyboard.press("End")
    kbd_max = page.evaluate("({ w: Math.round(document.getElementById('needs').getBoundingClientRect().width), mode: document.getElementById('needs').dataset.mode })")
    run.check(
        kbd_up == 512 and kbd_min["w"] == 320 and kbd_min["sw"] <= 0 and kbd_max["w"] == 900 and kbd_max["mode"] == "docked",
        "E: keyboard resize steps, hits min (320, no overflow) and max (900, stays docked)",
        [kbd_up, kbd_min, kbd_max],
    )
    page.keyboard.press("End")
    kbd_full = page.evaluate("""() => {
      const r = document.getElementById('needs');
      const grip = r.querySelector('.side-grip');
      return {
        mode: r.dataset.mode, width: Math.round(r.getBoundingClientRect().width),
        left: Math.round(r.getBoundingClientRect().left), docked: document.body.classList.contains('side-docked'),
        paddingRight: getComputedStyle(document.body).paddingRight,
        fullPressed: r.querySelector('.side-expand').getAttribute('aria-pressed'),
        valueText: grip.getAttribute('aria-valuetext'),
        hscroll: document.documentElement.scrollWidth > innerWidth,
      };
    }""")
    run.check(
        kbd_full["mode"] == "full" and kbd_full["width"] == 1920 and kbd_full["left"] == 0
        and not kbd_full["docked"] and kbd_full["paddingRight"] == "0px"
        and kbd_full["fullPressed"] == "true" and kbd_full["valueText"] == "Full screen" and not kbd_full["hscroll"],
        "E: a second End fills the window, releases the wall, and exposes the Full screen value",
        kbd_full,
    )
    if kbd_full["mode"] == "full":
        page.keyboard.press("Escape")
    kbd_back = page.evaluate("""() => ({
      mode: document.getElementById('needs').dataset.mode,
      width: Math.round(document.getElementById('needs').getBoundingClientRect().width),
      docked: document.body.classList.contains('side-docked'),
      valueText: document.querySelector('#needs .side-grip').getAttribute('aria-valuetext'),
    })""")
    run.check(
        kbd_back["mode"] == "docked" and kbd_back["width"] == 900 and kbd_back["docked"] and kbd_back["valueText"] is None,
        "E: Escape from full returns to the 900 px docked panel",
        kbd_back,
    )

    page.emulate_media(reduced_motion="reduce")
    browser_suite.expand(page, "needs")
    fill_full = page.evaluate("""() => {
      const r = document.getElementById('needs');
      return {
        mode: r.dataset.mode, width: Math.round(r.getBoundingClientRect().width),
        pressed: r.querySelector('.side-expand').getAttribute('aria-pressed'),
        transition: getComputedStyle(r).transitionDuration,
      };
    }""")
    run.check(
        fill_full["mode"] == "full" and fill_full["width"] == 1920 and fill_full["pressed"] == "true"
        and fill_full["transition"] == "0s",
        "E: the expand button opens full screen and reduced motion disables width transitions",
        fill_full,
    )
    browser_suite.expand(page, "needs")
    fill_back = page.evaluate("""() => ({
      mode: document.getElementById('needs').dataset.mode,
      pressed: document.querySelector('#needs .side-expand').getAttribute('aria-pressed'),
    })""")
    run.check(fill_back["mode"] == "docked" and fill_back["pressed"] == "false", "E: pressed again it steps back to docked", fill_back)

    gx, gy = browser_suite.grip(page, "needs")
    page.mouse.move(gx, gy)
    page.mouse.down()
    page.mouse.move(10, gy, steps=12)
    page.mouse.up()
    page.wait_for_timeout(150)
    drag_full = page.evaluate("""() => {
      const r = document.getElementById('needs');
      return {
        mode: r.dataset.mode, width: Math.round(r.getBoundingClientRect().width),
        left: Math.round(r.getBoundingClientRect().left),
        pressed: r.querySelector('.side-expand').getAttribute('aria-pressed'),
      };
    }""")
    run.check(
        drag_full["mode"] == "full" and drag_full["width"] == 1920 and drag_full["left"] == 0 and drag_full["pressed"] == "true",
        "E: dragging the separator to the left edge fills the window",
        drag_full,
    )
    if drag_full["mode"] == "full":
        page.keyboard.press("Escape")
    drag_back = page.evaluate("document.getElementById('needs').dataset.mode")
    run.check(drag_back == "docked", "E: Escape from a drag-filled panel returns to docked", drag_back)

    # 4. Escape closes and returns focus to #needs-pill; pill toggles open/shut.
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    esc = page.evaluate("({ view: document.body.dataset.view, active: document.activeElement?.id, docked: document.body.classList.contains('side-docked') })")
    run.check(esc["view"] == "agents" and esc["active"] == "needs-pill" and not esc["docked"], "E: Escape closes panel and returns focus to toggle", esc)
    page.click("#needs-pill")
    page.wait_for_timeout(100)
    toggled_on = state(page)["open"]
    page.click("#needs-pill")
    page.wait_for_timeout(100)
    toggled_off = page.evaluate("({ view: document.body.dataset.view, active: document.activeElement?.id })")
    run.check(toggled_on and toggled_off["view"] == "agents" and toggled_off["active"] == "needs-pill", "E: header pill toggles panel open and shut", [toggled_on, toggled_off])
    # 5. Edge exclusivity with Ledger.
    page.click("#needs-pill")
    page.wait_for_timeout(100)
    page.click("#ledger-open")
    page.wait_for_timeout(150)
    ledger_took = page.evaluate("({ ledgerOpen: document.getElementById('ledger').open, view: document.body.dataset.view, needsTab: document.getElementById('needs-tab').checkVisibility() })")
    run.check(ledger_took["ledgerOpen"] and ledger_took["view"] == "agents" and not ledger_took["needsTab"], "E: opening Ledger shuts Needs you and hides its tab", ledger_took)
    ledger_grip = page.locator("#ledger .side-grip")
    ledger_grip.focus()
    page.keyboard.press("ArrowRight")  # one width for all: Needs you left it at the widest
    page.keyboard.press("End")
    ledger_max = page.evaluate("({ mode: document.getElementById('ledger').dataset.mode, width: Math.round(document.getElementById('ledger').getBoundingClientRect().width) })")
    page.keyboard.press("End")
    page.wait_for_timeout(150)
    ledger_full = page.evaluate("({ mode: document.getElementById('ledger').dataset.mode, width: Math.round(document.getElementById('ledger').getBoundingClientRect().width), pressed: document.querySelector('#ledger .side-expand').getAttribute('aria-pressed') })")
    page.keyboard.press("Enter")
    page.wait_for_timeout(150)
    ledger_back = page.evaluate("({ mode: document.getElementById('ledger').dataset.mode, width: Math.round(document.getElementById('ledger').getBoundingClientRect().width) })")
    run.check(
        ledger_max["mode"] == "docked" and ledger_max["width"] == 900
        and ledger_full["mode"] == "full" and ledger_full["width"] == 1920 and ledger_full["pressed"] == "true"
        and ledger_back["mode"] == "docked" and ledger_back["width"] == 900,
        "E: the Ledger takes the width Needs you had, and the same two End to full and Enter to docked",
        [ledger_max, ledger_full, ledger_back],
    )
    page.click("#ledger-open")
    page.wait_for_timeout(100)
    # 6. Auto-open on newly blocked session, and never while typing.
    snap = json.loads(json.dumps(page.snapshot))
    victim = next(x for x in snap["sessions"] if x["status"] == "working")
    victim["status"] = "needs_you"
    victim["status_at"] = int(time.time())
    page.evaluate("(s) => window.__channel.onmessage(s)", snap)
    page.wait_for_timeout(300)
    s = state(page)
    run.check(s["open"] and s["view"] == "agents" and s["active"] == f"s:{victim['session_id']}", "E: a block opens the panel on that session's row", [s["open"], s["active"]])
    # Never while typing.
    page.keyboard.press("Escape")
    page.evaluate("document.body.append(Object.assign(document.createElement('input'), {id: 'typing'}))")
    page.focus("#typing")
    snap2 = json.loads(json.dumps(snap))
    other = next(x for x in snap2["sessions"] if x["status"] == "working")
    other["status"] = "needs_you"
    other["status_at"] = int(time.time())
    page.evaluate("(s) => window.__channel.onmessage(s)", snap2)
    page.wait_for_timeout(300)
    s = state(page)
    run.check(not s["open"] and s["active"] == "typing", "E: never while typing (a toast says it instead)", [s["view"], s["active"], s["toast"]])
    page.close()

    # 7. Saved width from prefs.json loads on startup + 1280 push limit (580 max leaving 700 for wall).
    page1280 = open_wall(browser, port, "E", 1280, 800, needs, drawer_width=540)
    page1280.click("#needs-pill")
    page1280.wait_for_timeout(150)
    at1280 = page1280.evaluate("({ w: Math.round(document.getElementById('needs').getBoundingClientRect().width), mode: document.getElementById('needs').dataset.mode, wallRight: Math.round(document.getElementById('wall').getBoundingClientRect().right), panelLeft: Math.round(document.getElementById('needs').getBoundingClientRect().left), hscroll: document.documentElement.scrollWidth > innerWidth })")
    page1280.locator("#needs .side-grip").focus()
    page1280.keyboard.press("End")
    max1280 = page1280.evaluate("Math.round(document.getElementById('needs').getBoundingClientRect().width)")
    run.check(at1280["w"] == 540 and at1280["mode"] == "docked" and at1280["wallRight"] <= at1280["panelLeft"] and not at1280["hscroll"] and max1280 == 580, "E at 1280: loads saved width from prefs, pushes wall, max leaves 700 px for cards", [at1280, max1280])
    page1280.close()

    # 8. Narrow desktop (< 1200, > 640): over the page, dimmed, nothing to drag, Escape returns focus.
    page945 = open_wall(browser, port, "E", 945, 1000, needs)
    page945.click("#needs-pill")
    page945.wait_for_timeout(200)
    ov = page945.evaluate("""() => {
      const r = document.getElementById('needs');
      const rb = r.getBoundingClientRect();
      const wb = document.getElementById('wall').getBoundingClientRect();
      return {
        mode: r.dataset.mode,
        docked: document.body.classList.contains('side-docked'),
        gripVis: r.querySelector('.side-grip').checkVisibility(),
        wallWidth: Math.round(wb.width),
        wallRight: Math.round(wb.right),
        panelLeft: Math.round(rb.left),
        dim: r.matches(':modal') ? getComputedStyle(r, '::backdrop').backgroundColor : null,
      };
    }""")
    # A click on a dimmed card's control shuts the drawer and does nothing else.
    # Auto's small cards keep Open terminal, not the repo's link; the overlay covers those on its side.
    boxes = [b.bounding_box() for b in page945.locator("#wall > .card :is(.gh, .jump):visible").all()]
    box = next((b for b in boxes if b["x"] + b["width"] <= ov["panelLeft"]), None)
    if box:
        before = page945.evaluate("window.__calls.length")
        page945.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page945.wait_for_timeout(150)
        hit = page945.evaluate(f"({{ open: document.getElementById('needs').open, calls: window.__calls.slice({before}).map(([c]) => c).filter((c) => c !== 'read_usage') }})")
        run.check(not hit["open"] and not any(c.startswith(("open_", "jump_")) for c in hit["calls"]),
                  "E at 945: a click on a dimmed card's control shuts Needs you and opens nothing", hit)
        page945.click("#needs-pill")
        page945.wait_for_timeout(200)
        # A right-click is no backdrop click: the overlay stays, and arms nothing.
        page945.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, button="right")
        page945.wait_for_timeout(100)
        run.check(state(page945)["open"], "E at 945: a right-click on the dimmed wall leaves Needs you open", state(page945)["open"])
    else:
        run.check(False, "E at 945: the demo wall has a card control to click", box)
    page945.keyboard.press("Escape")
    page945.wait_for_timeout(100)
    ov_esc = page945.evaluate("({ view: document.body.dataset.view, active: document.activeElement?.id, dimmed: document.querySelector('dialog:modal') !== null })")
    run.check(
        ov["mode"] == "modal" and not ov["docked"] and not ov["gripVis"] and ov["wallRight"] > ov["panelLeft"] and ov["dim"] == DIM and ov_esc["view"] == "agents" and ov_esc["active"] == "needs-pill" and not ov_esc["dimmed"],
        "E at 945: lies over the dimmed wall without pushing it, nothing to drag, Escape returns focus",
        [ov, ov_esc],
    )
    page945.close()

    # 9. Phone width (<= 640, not the phone app): Needs you is the page, fits it, and a tap on it never shuts it.
    page450 = open_wall(browser, port, "E", 450, 900, needs)
    page450.click('#phone-tabs [data-view="needs"]')
    page450.wait_for_timeout(200)
    # A tap on the page outside the room's own box (the body), as on blank space below a short list.
    page450.evaluate("document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))")
    page450.wait_for_timeout(100)
    ph = page450.evaluate("""() => {
      const r = document.getElementById('needs-room');
      return { view: document.body.dataset.view, w: Math.round(r.getBoundingClientRect().width),
        shadow: getComputedStyle(r).boxShadow, hscroll: document.documentElement.scrollWidth > innerWidth };
    }""")
    run.check(ph["view"] == "needs" and ph["w"] <= 450 and ph["shadow"] == "none" and not ph["hscroll"],
              "E at 450: Needs you fits the page, no overlay shadow, a tap below it keeps it open", ph)
    page450.close()

    # The focus stays on its row as the window crosses a phone's width, either way (#1072).
    pw = open_wall(browser, port, "E", 700, 900, needs)
    pw.click("#needs-pill")
    pw.wait_for_timeout(150)
    pw.keyboard.press("j")
    at = pw.evaluate("document.activeElement.dataset.key")
    seen = []
    for w in (600, 700, 600, 1300):
        pw.set_viewport_size({"width": w, "height": 900})
        pw.wait_for_timeout(200)
        seen.append(pw.evaluate("document.activeElement.dataset?.key ?? document.activeElement.tagName"))
    run.check(at is not None and seen == [at] * 4, "E: the focus stays on its row from 700 to 600, back, and to 1300", [at, seen])
    # From the drawer's own parts, which the page does not have, it goes to the page, never to nowhere: on a page that
    # was no narrower before, in one step, as Windows snaps a window to half the screen.
    for part, start, to in ((".side-title", 900, 620), (".side-close", 900, 620), (".side-expand", 900, 600), (".side-grip", 1280, 640), (".side-grip", 1300, 600), (".side-expand", 1300, 600)):
        ps = open_wall(browser, port, "E", start, 900, needs)
        ps.click("#needs-pill")
        ps.wait_for_timeout(200)
        ps.focus(f"#needs {part}")
        ps.set_viewport_size({"width": to, "height": 900})
        ps.wait_for_timeout(200)
        got = ps.evaluate("document.activeElement.id")
        run.check(got == "needs-room", f"E: the focus goes from the drawer's {part} to the page as the window narrows from {start} to {to}", got)
        ps.close()
    # Full screen it is full screen again.
    pw.set_viewport_size({"width": 900, "height": 900})
    pw.wait_for_timeout(200)
    browser_suite.expand(pw, "needs")
    for w in (600, 900):
        pw.set_viewport_size({"width": w, "height": 900})
        pw.wait_for_timeout(200)
    got = pw.evaluate("[document.getElementById('needs').dataset.mode, localStorage.getItem('klepsydra.needs.view')]")
    run.check(got == ["full", "full"], "E: a full screen drawer is one again after a stay at a phone's width", got)
    pw.keyboard.press("Escape")
    # Closed as the phone's page, it is shut in a wide window after a restart; left open, it is open again.
    for shut in (True, False):
        pw.set_viewport_size({"width": 600, "height": 900})
        pw.wait_for_timeout(150)
        pw.click(f"#phone-tabs [data-view={'agents' if shut else 'needs'}]")
        pw.set_viewport_size({"width": 1300, "height": 900})
        pw.wait_for_timeout(200)
        pw.reload()
        pw.wait_for_function("document.querySelectorAll('#wall > .card').length > 0")
        pw.wait_for_timeout(300)
        got = pw.evaluate("document.getElementById('needs').open")
        run.check(got is not shut, f"E: Needs you {'closed' if shut else 'left open'} at a phone's width is {'shut' if shut else 'open'} after a restart in a wide window", got)
    pw.close()

    # Shut with its list scrolled, it opens on its first row again, whole, under the header.
    for width in (1500, 1000):
        pw = open_wall(browser, port, "E", width, 420, needs)
        for turn in (1, 2):
            pw.click("#needs-pill")
            pw.wait_for_timeout(250)
            under = pw.evaluate("""() => { const a = document.activeElement, head = document.querySelector('#needs .side-head').getBoundingClientRect(), r = a.getBoundingClientRect();
              return [a.classList.contains('ny-row'), Math.round(r.top - head.bottom), document.querySelector('#needs .side-body').scrollTop]; }""")
            run.check(under[0] and under[1] >= 0, f"E at {width}, opened {turn}: the row that has the focus stands clear of the header", under)
            pw.evaluate("document.querySelector('#needs .side-body').scrollTop = 9999")
            pw.click("#needs .side-close")
            pw.wait_for_timeout(200)
        pw.close()

    # The drawer opened last stays as the window widens past the phone's page under it.
    pw = open_wall(browser, port, "E", 620, 900, needs)
    pw.click("#phone-tabs [data-view=needs]")
    pw.evaluate("document.getElementById('ledger-open').click()")
    pw.wait_for_timeout(200)
    pw.set_viewport_size({"width": 1300, "height": 900})
    pw.wait_for_timeout(250)
    got = pw.evaluate("[[...document.querySelectorAll('dialog[open]')].map((d) => d.id), localStorage.getItem('klepsydra.ledger.view'), localStorage.getItem('klepsydra.needs.view'), document.getElementById('needs-pill').getAttribute('aria-expanded')]")
    run.check(got == [["ledger"], "docked", "shut", "false"], "E: a Ledger opened over the Needs you page is still the open drawer in a wide window", got)
    pw.close()

    # The pointer that came over the edge still reaches the words: a click and the wheel where they begin.
    pw = open_wall(browser, port, "E", 1500, 420, needs)
    pw.click("#needs-pill")
    pw.wait_for_timeout(250)
    left = pw.locator("#needs").bounding_box()["x"]
    room = pw.evaluate("Math.ceil(document.querySelector('#needs .side-content').getBoundingClientRect().left)")
    for x in range(int(left) - 12, room + 3):
        pw.mouse.move(x, 330)
    got = pw.evaluate("([x, y]) => document.elementFromPoint(x, y).closest('.side-edge, .side-content')?.className", [room + 2, 330])
    run.check(got == "side-content", "E: past the edge, the words are under the pointer where they begin", [got, left, room])
    pw.close()

    # In full screen the edge is caught beside the header too.
    pw = open_wall(browser, port, "E", 1500, 900, needs)
    pw.click("#needs-pill")
    pw.wait_for_timeout(200)
    browser_suite.expand(pw, "needs")
    pw.wait_for_timeout(200)
    pw.mouse.move(2, 30)
    pw.mouse.down()
    pw.mouse.move(1000, 30, steps=8)
    pw.mouse.up()
    pw.wait_for_timeout(200)
    got = pw.evaluate("[document.getElementById('needs').dataset.mode, document.getElementById('needs').offsetWidth]")
    run.check(got == ["docked", 500], "E: a drag from the top of a full screen's edge docks it where it is let go", got)
    pw.close()

    # The wall starts on Settings, as the tray's Settings opens it: the drawer left open waits behind it.
    pw = open_wall(browser, port, "E", 1400, 900, needs)
    pw.click("#needs-pill")
    pw.wait_for_timeout(200)
    pw.evaluate("location.hash = '#settings'")
    pw.reload()
    pw.wait_for_function("!document.getElementById('settings').hidden")
    pw.wait_for_timeout(400)
    under = pw.evaluate("document.getElementById('needs').open")
    pw.click("#settings-back")
    pw.wait_for_timeout(300)
    got = [under, pw.evaluate("document.getElementById('needs').dataset.mode")]
    run.check(got == [False, "docked"], "E: Needs you left open is back after a start on Settings", got)
    pw.close()

    # Whatever scrolls, on the header, the × or the edge, moves the drawer's list or nothing, never the page.
    # Read once nothing has moved for 200 ms: a scroll by key is animated, and slow on a busy machine. Where something must
    # move (`must`), not before it has begun, within the 3 s.
    moved = """async (must) => {
      const now = () => [scrollY, Math.round(document.querySelector('dialog[open] .side-body').scrollTop)];
      let last = now();
      for (let still = 0, turn = 0; turn < 60 && (turn < 6 || still < 4 || (must && String(last) === '0,0')); turn++) {
        await new Promise((next) => setTimeout(next, 50));
        const at = now();
        still = String(at) === String(last) ? still + 1 : 0;
        last = at;
      }
      return last;
    }"""
    for width in (1300, 900):
        ph = open_wall(browser, port, "E", width, 420, needs)
        for name, button in (("needs", "#needs-pill"), ("ledger", "#ledger-open")):
            ph.click(button)
            ph.wait_for_timeout(300)
            ph.add_style_tag(content=f"#{name} .side-room {{ min-height: 1500px; }}")
            room = ph.evaluate("document.documentElement.scrollHeight - innerHeight")
            got = {}
            # The header stays, and what the focus brings into view stops under it.
            stays = ph.evaluate("""(n) => { const d = document.getElementById(n), body = d.querySelector('.side-body'), head = d.querySelector('.side-head'), was = head.getBoundingClientRect().top;
              const row = document.createElement('button'); row.textContent = 'a row'; row.style.cssText = 'display: block; margin-top: 700px'; d.querySelector('.side-room').prepend(row);
              body.scrollTop = 9999; const far = body.scrollTop > 700; row.focus();
              const out = [far, head.getBoundingClientRect().top === was, row.getBoundingClientRect().top >= head.getBoundingClientRect().bottom, row.getBoundingClientRect().bottom <= innerHeight]; row.remove(); body.scrollTop = 0; return out; }""", name)
            run.check(stays == [True] * 4, f"E at {width}: {name}'s header stays as it scrolls, and a row that takes the focus stops under it", stays)
            ph.evaluate("(n) => (document.querySelector(`#${n} .side-body`).scrollTop = 200)", name)
            ph.focus(f"#{name} .side-expand")
            ph.keyboard.press("Tab")
            tabbed = [*ph.evaluate(moved), ph.evaluate("document.activeElement.className")]
            run.check(tabbed == [0, 200, "side-close"], f"E at {width}: Tab to {name}'s × scrolls nothing", tabbed)
            ph.evaluate("(n) => (document.querySelector(`#${n} .side-body`).scrollTop = 0)", name)
            at = ph.locator(f"#{name} .side-title").bounding_box()
            ph.mouse.move(at["x"] + 20, at["y"] + 10)
            ph.mouse.wheel(0, 200)
            got["wheel"] = ph.evaluate(moved, True)
            for part in (".side-title", ".side-close"):
                for key in ("PageDown", "End") + (("ArrowDown",) if name == "ledger" else ()) + ((" ",) if part == ".side-title" else ()):  # Needs you's arrows walk its items
                    ph.evaluate("(n) => (document.querySelector(`#${n} .side-body`).scrollTop = 0)", name)
                    ph.focus(f"#{name} {part}")
                    ph.keyboard.press(key)
                    got[f"{part} {key}"] = ph.evaluate(moved, True)
            run.check(room > 100 and all(y == 0 and top > 20 for y, top in got.values()), f"E at {width}: the wheel and the keys on {name}'s header scroll the drawer and not the page", [room, got])
            ph.add_style_tag(content=f"#{name} .side-room {{ min-height: 0; height: 40px; overflow: hidden; }}")
            still = {}
            for what, part in (("header", ".side-title"), ("list", ".side-body"), ("edge", ".side-edge")):
                at = ph.locator(f"#{name} {part}").bounding_box()
                ph.evaluate("scrollTo(0, 0)")
                ph.mouse.move(at["x"] + (3 if part == ".side-edge" else 60), at["y"] + at["height"] - 4)
                ph.mouse.wheel(0, 200)
                still[what] = ph.evaluate(moved)
            for part in (".side-title", ".side-expand"):
                ph.evaluate("scrollTo(0, 0)")
                ph.focus(f"#{name} {part}")
                ph.keyboard.press("PageDown")
                still[f"{part} PageDown"] = ph.evaluate(moved)
            run.check(all(v == [0, 0] for v in still.values()), f"E at {width}: where all of {name} fits, they move nothing, the page neither", still)
            ph.click(f"#{name} .side-close")
        ph.close()

    # With nothing to point with, the full screen button always shows.
    ctx = browser.new_context(viewport={"width": 1024, "height": 768}, is_mobile=True, has_touch=True, color_scheme="dark", reduced_motion="reduce")
    pt = ctx.new_page()
    pt.goto(f"http://127.0.0.1:{port}/src/wall.html?demo=8")
    pt.wait_for_function("document.querySelectorAll('#wall > .card').length > 0")
    pt.tap("#ledger-open")
    pt.wait_for_timeout(200)
    got = pt.evaluate("(() => { const b = document.querySelector('#ledger .side-expand'), c = getComputedStyle(b); return [matchMedia('(hover: none)').matches, c.opacity, c.pointerEvents, b.getBoundingClientRect().right < document.querySelector('#ledger .side-title').getBoundingClientRect().left]; })()")
    pt.tap("#ledger .side-expand")
    run.check(got == [True, "1", "auto", True] and pt.evaluate("document.getElementById('ledger').dataset.mode") == "full", "on a touch screen the full screen button shows, beside the words and not over them, and works", got)
    ctx.close()

    # Nothing waiting (no ask, no blocked session): opening the panel focuses its title.
    pe = open_wall(browser, port, "E", 1920, 1080, "# Needs you\n", calm=True)
    pe.click("#needs-pill")
    pe.wait_for_timeout(150)
    got = pe.evaluate("[document.querySelector('#needs-pill .rp-count').textContent, document.activeElement?.id]")
    run.check(got == ["0", "needs-title"], "E with nothing waiting: focus goes to the title", got)
    pe.close()


def flow_e_expansion(run, browser, port, needs):
    page = open_wall(browser, port, "E", 1920, 1080, needs)
    page.click("#needs-pill")
    item = page.locator("#needs-room .ny-item").filter(has_text="lab meeting").first
    title = item.locator(".ny-title-toggle")
    detail = item.locator(".ny-detail")
    more = item.locator(".ny-more")
    links = item.locator(".ny-links")
    copy = item.locator(".ny-copy")
    key = item.get_attribute("data-key")
    top = item.evaluate("(row) => row.getBoundingClientRect().top")
    run.check(title.count() == 1 and not detail.is_visible(), "E: item titles are disclosure buttons and details start collapsed", [title.count(), detail.is_visible()])
    closed_copy = page.evaluate("[...document.querySelectorAll('#needs-room .ny-item .ny-copy')].filter((c) => c.checkVisibility()).length")
    run.check(closed_copy == 0, "E: no closed row shows Copy link", closed_copy)

    title.click()
    opened = page.evaluate(
        """(key) => {
          const row = [...document.querySelectorAll('#needs-room .ny-item')].find((r) => r.dataset.key === key);
          return {
            expanded: row.querySelector('.ny-title-toggle').getAttribute('aria-expanded'),
            active: document.activeElement?.dataset?.key ?? null,
            live: document.querySelector('#needs-room .needs-live')?.textContent,
            focusCards: document.querySelectorAll('#needs-room .ny-focus-card').length,
            top: row.getBoundingClientRect().top,
            transition: getComputedStyle(row).transitionDuration,
            animation: getComputedStyle(row).animationDuration,
            reduced: matchMedia('(prefers-reduced-motion: reduce)').matches,
            textShare: row.querySelector('.ny-detail').getBoundingClientRect().width / row.getBoundingClientRect().width,
          };
        }""",
        key,
    )
    run.check(
        detail.is_visible() and more.is_visible() and links.is_visible() and copy.is_visible()
        and "Bring the two open questions" in more.inner_text()
        and opened["expanded"] == "true" and opened["active"] == key
        and "expanded" in opened["live"] and opened["focusCards"] == 0
        and abs(opened["top"] - top) < 1 and opened["reduced"]
        and opened["transition"] == "0s" and opened["animation"] == "0s"
        and opened["textShare"] > 0.8,
        "E: title expands detail, nested lines, links and Copy in place, across the row's width, with polite announcement and no motion or jump above",
        opened,
    )

    chips = item.evaluate(
        """(row) => {
          const kids = [...row.querySelectorAll('.ny-links > *')];
          return {
            copyInLinks: Boolean(row.querySelector('.ny-links > .ny-copy')) && !row.querySelector('.ny-acts .ny-copy'),
            gaps: kids.slice(1).map((k, i) => k.getBoundingClientRect().left - kids[i].getBoundingClientRect().right),
          };
        }"""
    )
    run.check(
        chips["copyInLinks"] and chips["gaps"] and min(chips["gaps"]) >= 1,
        "E: an open row's Copy link sits with its links, a gap between each",
        chips,
    )
    title.click()
    run.check(not detail.is_visible() and title.get_attribute("aria-expanded") == "false", "E: clicking the open title collapses its details", [detail.is_visible(), title.get_attribute("aria-expanded")])
    page.keyboard.press("Enter")
    run.check(detail.is_visible() and title.get_attribute("aria-expanded") == "true", "E: Enter on the focused row expands details", [detail.is_visible(), title.get_attribute("aria-expanded")])
    page.keyboard.press("Escape")
    run.check(not detail.is_visible() and title.get_attribute("aria-expanded") == "false" and state(page)["open"], "E: Escape collapses details without closing the panel", [detail.is_visible(), title.get_attribute("aria-expanded"), state(page)["open"]])
    page.keyboard.press("Space")
    run.check(detail.is_visible() and title.get_attribute("aria-expanded") == "true", "E: Space on the focused row expands details", [detail.is_visible(), title.get_attribute("aria-expanded")])

    other = page.locator("#needs-room .ny-item").filter(has_text="budget trial").first
    other.locator(".ny-title-toggle").click()
    run.check(
        other.locator(".ny-detail").is_visible()
        and not detail.is_visible()
        and other.locator(".ny-title-toggle").get_attribute("aria-expanded") == "true"
        and title.get_attribute("aria-expanded") == "false",
        "E: expanding another row closes the first, so only one row is open",
        [detail.is_visible(), other.locator(".ny-detail").is_visible()],
    )
    budget_key = other.get_attribute("data-key")
    page.keyboard.press("j")
    lab_key = item.get_attribute("data-key")
    run.check(state(page)["active"] == lab_key and item.locator(".ny-detail").is_visible(), "E: J moves to and opens the next row", state(page)["active"])
    page.keyboard.press("k")
    run.check(state(page)["active"] == budget_key and other.locator(".ny-detail").is_visible(), "E: K moves back and opens that row", state(page)["active"])
    page.keyboard.press("j")
    page.keyboard.press("o")
    opened_calls = [args for command, args in state(page)["calls"] if command == "needs_open"]
    expected_url = item.locator(".ny-link").first.get_attribute("data-url")
    run.check(opened_calls and opened_calls[-1]["url"] == expected_url, "E: O opens the focused item's first link", opened_calls)
    page.keyboard.press("k")
    page.keyboard.press("e")
    page.wait_for_timeout(150)
    done_calls = [args for command, args in state(page)["calls"] if command == "needs_done"]
    run.check(done_calls and done_calls[-1]["block"] == budget_key, "E: E marks the focused item done", done_calls)
    page.keyboard.press("u")
    page.wait_for_timeout(150)
    run.check(page.evaluate("window.__needsText") == needs, "E: U restores the item after keyboard Done", None)
    page.close()

    d_page = open_wall(browser, port, "D", 1920, 1080, needs)
    d_page.keyboard.press("n")
    d_item = d_page.locator("#needs-room .ny-item").filter(has_text="lab meeting").first
    d_title = d_item.locator(".ny-title")
    d_title.click()
    run.check(
        d_item.locator(".ny-title-toggle").count() == 0
        and d_item.locator(".ny-detail").is_visible()
        and d_item.evaluate("(row) => row.classList.contains('is-focused')"),
        "D: the existing focused-row disclosure remains unchanged",
        [d_item.locator(".ny-title-toggle").count(), d_item.locator(".ny-detail").is_visible()],
    )
    d_page.close()


def flow_e_expansion_phone(run, browser, port, needs, width, height):
    page = open_wall(browser, port, "E", width, height, needs)
    page.click("#phone-tabs [data-view=needs]")
    item = page.locator("#needs-room .ny-item").filter(has_text="lab meeting").first
    item.locator(".ny-title-toggle").click()
    got = item.evaluate(
        """(row) => {
          const done = row.querySelector('.ny-done').getBoundingClientRect();
          const others = [...document.querySelectorAll('#needs-room .ny-item:not(.is-focused) .ny-title')];
          return {
            wraps: getComputedStyle(row.querySelector('.ny-title')).whiteSpace !== 'nowrap',
            othersWrap: others.length > 0 && others.every((t) => getComputedStyle(t).whiteSpace !== 'nowrap'),
            doneIn: done.width > 0 && done.left >= 0 && done.right <= innerWidth,
            scroll: document.documentElement.scrollWidth - innerWidth,
          };
        }"""
    )
    run.check(
        item.locator(".ny-detail").is_visible() and got["wraps"] and got["othersWrap"]
        and got["doneIn"] and got["scroll"] <= 0,
        f"E {width}: every title wraps, open or not, and Done stays on screen, with no sideways scroll",
        got,
    )
    page.close()


# Long titles as the real file writes them: a dated one, and an undated one with an unbroken token and a link.
LONG = (
    "- 📋 **Tue 12-15 1:30 PM: CISC-820 Project 4 -- Out-of-Class Presentation: rehearse the whole talk twice and send the slides on.**\n"
    "- 📋 **CI techne: bench failed on fix/phylax-fork-guard: make bench-compare against "
    "bench/klepsydra-fleet-drawer-row-wrap-regression-0123456789abcdef0123456789abcdef** [run](https://example.com/run/1)\n"
)

ROW_GEOMETRY = """(key) => {
  const rows = [...document.querySelectorAll('#needs-room .ny-item')].filter((r) => r.checkVisibility());
  const box = (e) => { if (!e || !e.checkVisibility()) return null; const r = e.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, left: r.left, right: r.right, mid: (r.top + r.bottom) / 2 }; };
  // Places inside the row, so a scroll of the panel does not read as a move.
  const within = (e, row) => { const b = box(e); if (!b) return null; const r = row.getBoundingClientRect(); return { top: b.top - r.top, left: b.left - r.left }; };
  return rows.map((row) => {
    const t = row.querySelector('.ny-title');
    const cs = getComputedStyle(t);
    const line = parseFloat(cs.lineHeight);
    const r = row.getBoundingClientRect();
    const spill = [...row.querySelectorAll('*')].filter((e) => e.checkVisibility())
      .map((e) => [e, e.getBoundingClientRect()]).filter(([, b]) => b.width > 0 && (b.right > r.right + 0.5 || b.left < r.left - 0.5)).map(([e]) => e.className);
    return {
      key: row.dataset.key, open: row.classList.contains('is-focused'),
      nowrap: cs.whiteSpace === 'nowrap' || cs.textOverflow === 'ellipsis',
      clipped: t.scrollWidth > t.clientWidth + 1,
      lines: Math.round(t.getBoundingClientRect().height / line),
      firstLine: { top: t.getBoundingClientRect().top, mid: t.getBoundingClientRect().top + line / 2 },
      title: box(t), chip: box(row.querySelector('.ny-due')), done: box(row.querySelector('.ny-done')),
      at: { title: within(t, row), chip: within(row.querySelector('.ny-due'), row), done: within(row.querySelector('.ny-done'), row) },
      spill,
    };
  });
}"""


def flow_e_wrap(run, browser, port, needs, width, height):
    """#809: Amber Door's titles wrap in full, long tokens break, and the chip and Done hold the first line."""
    long_needs = needs.replace("## Coming up\n\n", "## Coming up\n\n" + LONG, 1)
    # The overlay is Amber Door between the phone and the docking width (sidepanel.js DOCK_MIN_PX).
    cases = [("docked", width, None), ("narrow", width, 320), ("overlay", 1024, None)] if width > 640 else [("phone", width, None)]
    for name, width, drawer_width in cases:
        tag = f"E {width} {name}"
        page = open_wall(browser, port, "E", width, height, long_needs, drawer_width=drawer_width)
        if width > 640:
            page.click("#needs-pill")
        else:
            page.click("#phone-tabs [data-view=needs]")
        page.wait_for_timeout(200)
        rows = page.evaluate(ROW_GEOMETRY)
        run.check(rows and not any(r["nowrap"] or r["clipped"] for r in rows), f"{tag}: no title is clipped or cut to one line", [r["key"][:40] for r in rows if r["nowrap"] or r["clipped"]])
        run.check(not any(r["spill"] for r in rows), f"{tag}: nothing in a row runs past its edge, the unbroken token included", [r["spill"] for r in rows if r["spill"]])
        long_rows = [r for r in rows if "Out-of-Class" in r["key"] or "bench-compare" in r["key"]]
        run.check(len(long_rows) == 2 and all(r["lines"] >= 2 for r in long_rows), f"{tag}: the long titles run to more lines", [r["lines"] for r in long_rows])
        if name in ("docked", "overlay"):
            # Done and the chip sit on the title's first line, however many lines follow.
            off = [r["key"][:30] for r in rows if abs(r["done"]["mid"] - r["firstLine"]["mid"]) > 5 or (r["chip"] and abs(r["chip"]["mid"] - r["firstLine"]["mid"]) > 5)]
            run.check(not off, f"{tag}: the chip and Done sit on the first line of every title", off)
            # With no chip, the title starts where the chips start.
            chip_left = {round(r["chip"]["left"]) for r in rows if r["chip"]}
            bare_left = [r["title"]["left"] for r in rows if not r["chip"]]
            run.check(
                len(chip_left) == 1 and bare_left and all(abs(x - next(iter(chip_left))) <= 1 for x in bare_left),
                f"{tag}: an undated title lines up with the chips",
                [sorted(chip_left), bare_left],
            )
        if name == "narrow":
            dated = [r for r in rows if r["chip"]]
            off = [r["key"][:30] for r in dated if not (abs(r["chip"]["mid"] - r["done"]["mid"]) < 5 and r["title"]["top"] >= r["done"]["bottom"] - 1)]
            run.check(dated and not off, f"{tag}: a dated row puts its chip and Done on one top line, the title under them", off)
            bare = [r for r in rows if not r["chip"]]
            off = [r["key"][:30] for r in bare if abs(r["done"]["mid"] - r["firstLine"]["mid"]) > 5]
            run.check(bare and not off, f"{tag}: an undated row keeps Done on its title's first line", off)
        if width > 640:
            # Opening a row leaves its chip and Done where they were; the detail takes the row's width.
            for words in ("bench-compare", "Out-of-Class"):
                item = page.locator("#needs-room .ny-item").filter(has_text=words).first
                key = item.get_attribute("data-key")
                before = next(r for r in page.evaluate(ROW_GEOMETRY) if r["key"] == key)
                item.locator(".ny-title-toggle").click()
                page.wait_for_timeout(100)
                after = next(r for r in page.evaluate(ROW_GEOMETRY) if r["key"] == key)
                moved = [k for k in ("done", "chip", "title") if before["at"][k] and (abs(before["at"][k]["top"] - after["at"][k]["top"]) > 0.5 or abs(before["at"][k]["left"] - after["at"][k]["left"]) > 0.5)]
                run.check(after["open"] and not moved and not after["spill"], f"{tag}: opening the {words} row keeps its chip, title and Done in place", [moved, after["spill"]])
        run.check(not state(page)["hscroll"] and page.errors == [], f"{tag}: no sideways scroll and no page error", page.errors)
        page.close()


def flow_dates(run, browser, port):
    """#1111: a date's label never covers its title, and every title starts at one line, with a day passed, tomorrow, today and one to come."""
    def dated():
        today = datetime.date.today()
        return [f"- \U0001f4cb **{day:%a %m-%d}: an item dated {day:%m-%d}, with a title to read from its first letter**\n" for day in (today + datetime.timedelta(d) for d in (-10, 1, 0, 5))]

    for layout in ("B", "D"):
        for width in (700, 960, 1280, 1920):
            needs = "# Needs you\n\n## Coming up\n\n" + "".join(dated()) + "\n## When convenient\n\n- \U0001f4cb **An item with no date.**\n"
            page = open_wall(browser, port, layout, width, 1000, needs)
            page.keyboard.press("n")
            page.wait_for_timeout(150)
            # Wed is the widest day: the longest label there is, on whichever day this runs.
            page.evaluate("[...document.querySelectorAll('#needs-room .ny-due')].forEach((c) => { c.textContent = c.textContent.replace(/(Mon|Tue|Thu|Fri|Sat|Sun) /, 'Wed '); })")
            rows = page.evaluate(ROW_GEOMETRY)
            labels = page.evaluate("[...document.querySelectorAll('#needs-room .ny-due')].map((c) => c.textContent)")
            near = [r["key"][:40] for r in rows if r["chip"] and r["chip"]["right"] + 8 > r["title"]["left"]]
            starts = {round(r["title"]["left"], 1) for r in rows}
            run.check(any("passed" in x for x in labels) and any("Tomorrow" in x for x in labels) and len(labels) == 4 and not near, f"{layout} at {width}: no date's label touches its title", [labels, near])
            run.check(len(rows) >= 5 and len(starts) == 1, f"{layout} at {width}: every title starts at one line, dated or not", sorted(starts))
            # What Answer says when Windows keeps the focus (jump_to_terminal's longest), on every blocked row.
            said = page.evaluate("""() => [...document.querySelectorAll('#needs-room .ny-blocked')].map((row) => { const t = row.querySelector('.ny-main'), s = row.querySelector('.ny-said'), was = t.offsetWidth;
              s.textContent = "Windows kept the focus, so the terminal's taskbar button is flashing."; const r = s.getBoundingClientRect(), b = row.getBoundingClientRect();
              return [was, t.offsetWidth, s.checkVisibility() && s.scrollWidth <= s.clientWidth + 1 && r.bottom <= b.bottom && r.right <= b.right]; })""")
            run.check(said and all(a == b and ok for a, b, ok in said), f"{layout} at {width}: a long word after Answer takes no room from the title, and shows whole", said)
            page.close()


def capture_amber_shots(browser, port, needs, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    for width, height in [(1920, 1080), (1280, 800), (450, 900)]:
        for theme in ("dark", "light"):
            page = open_wall(browser, port, "E", width, height, needs, scheme=theme)
            if width > 640:
                page.click("#needs-pill")
            else:
                page.click("#phone-tabs [data-view=needs]")
            page.wait_for_timeout(250)
            page.screenshot(path=str(out_dir / f"klepsydra-600-amber-door-{width}-{theme}.png"))
            page.close()


def capture_issue_shots(browser, port, needs, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    for width, height in [(1920, 1080), (390, 844)]:
        for theme in ("dark", "light"):
            page = open_wall(browser, port, "E", width, height, needs, scheme=theme)
            if width > 640:
                page.click("#needs-pill")
            else:
                page.click('#phone-tabs [data-view="needs"]')
            item = page.locator("#needs-room .ny-item").filter(has_text="lab meeting").first
            page.screenshot(path=str(out_dir / f"klepsydra-586-amber-row-before-{width}-{theme}.png"))
            item.locator(".ny-title-toggle").click()
            page.screenshot(path=str(out_dir / f"klepsydra-586-amber-row-expanded-{width}-{theme}.png"))
            page.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", type=pathlib.Path)
    ap.add_argument("--amber-shots", type=pathlib.Path)
    ap.add_argument("--issue-shots", type=pathlib.Path)
    ap.add_argument("--streams-shots", type=pathlib.Path)
    which = ap.add_mutually_exclusive_group()
    which.add_argument("--only", choices=list(PARTS), help="run one part of the suite")
    which.add_argument("--part", help="K/N: the parts CI's job K of N runs, cut by scripts/rooms-case-seconds.json")
    ap.add_argument("--needs", type=pathlib.Path)
    args = ap.parse_args()
    base = scrub(args.needs.read_text()) if args.needs else (ROOT / "scripts/fixtures/needs-demo.md").read_text()
    needs = base.replace("## When convenient\n", "## When convenient\n\n" + HOSTILE, 1) if not (args.shots or args.amber_shots or args.issue_shots or args.streams_shots) else base
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    run = Run()
    httpd, port = serve()
    try:
        with sync_playwright() as p:
            browser = run.browser = p.chromium.launch()
            if args.issue_shots:
                capture_issue_shots(browser, port, needs, args.issue_shots)
            elif args.amber_shots:
                capture_amber_shots(browser, port, needs, args.amber_shots)
            elif args.streams_shots:
                capture_streams_shots(browser, port, needs, args.streams_shots)
            else:
                asked = [args.only] if args.only else ["--part", args.part] if args.part else []
                for part in browser_suite.chosen(list(PARTS), asked, browser_suite.times("rooms")):
                    checked, begun = run.passed + run.failed, time.monotonic()
                    try:
                        PARTS[part](run, browser, port, needs, args.shots)
                        if run.passed + run.failed == checked:
                            run.check(False, f"{part} checks something", "no check ran")
                    except Exception as exc:  # the parts after it still run
                        traceback.print_exc(file=sys.stderr)
                        run.check(False, f"{part} raised {type(exc).__name__}", str(exc))
                    finally:
                        print(f"case {part} took {time.monotonic() - begun:.1f} s", flush=True)
                        for page in [p for ctx in browser.contexts for p in ctx.pages if not p.is_closed()]:
                            page.close()
            browser.close()
    finally:
        httpd.shutdown()
    if args.issue_shots or args.amber_shots:
        return 0  # pictures only, no checks
    return browser_suite.verdict(run.passed, run.failed)


if __name__ == "__main__":
    browser_suite.boxed()
    sys.exit(main())
