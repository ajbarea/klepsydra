"""Settings' sliders for the meter's size and place (#1030) in a real browser:
the wall's settings page against a made-up app that holds a meter window, and
the floating window's page against the wall suite's kind of stub.

A drag asks for the move as it goes, one call at a time and the newest last;
the slider held is never moved by the app's own word; a key moves one pixel or
one size, through the screen's edges too, where a drag rests and past which a
quarter of the meter may go; a hidden meter turns the sliders off and says why; Reset sends the
meter home at 100% and Undo brings it back.

    uv run -q --no-project --with playwright python -I scripts/test_meter_sliders_browser.py [CASE...]

Set $KLEPSYDRA_SLIDERS_SHOT to a folder for a screenshot of each surface.
Needs what test_wall_browser.py needs.
"""

import functools
import http.server
import json
import os
import pathlib
import sys
import threading

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import browser_suite  # noqa: E402
import test_accounts_browser as accounts_suite  # noqa: E402
import test_wall_browser as wall_suite  # noqa: E402
from test_wall_browser import calls, open_settings, watch  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHOT = os.environ.get("KLEPSYDRA_SLIDERS_SHOT")
SIZE, X, Y = "#row-meter_size input", ".spot-x", ".spot-y"

# The app's part: one meter window on a 2560 by 1440 screen, a size of its own in each layout.
APP = """
window.__m = { levels: { full: 0, compact: 2 }, layout: 'full', at: [300, 1000], screen: [2560, 1440], home: [1900, 1380], shown: true, n: 0, slow: 0, going: 0, most: 0, times: [] };
{
  const m = window.__m;
  const size = () => { const [w, h] = m.layout === 'full' ? [420, 180] : [640, 44]; const z = 1.1 ** m.levels[m.layout]; return [Math.round(w * z), Math.round(h * z)]; };
  const room = (i) => Math.max(0, m.screen[i] - size()[i]);
  const quarter = (i) => (room(i) > 0 ? Math.floor(size()[i] / 4) : 0);
  const keep = () => { m.at = m.at.map((v, i) => Math.min(Math.max(v, -quarter(i)), room(i) + quarter(i))); };
  /** The place along `i` as a share, a quarter of the meter past an edge at -0.1 and 1.1; none without room. */
  const share = (v, i) => (room(i) <= 0 ? null : v < 0 ? (0.1 * v) / quarter(i) : v > room(i) ? 1 + (0.1 * (v - room(i))) / quarter(i) : v / room(i));
  const start = (v, i) => (v < 0 ? Math.max(v / 0.1, -1) * quarter(i) : v > 1 ? room(i) + Math.min((v - 1) / 0.1, 1) * quarter(i) : v * room(i));
  const home = () => m.past ?? m.home.map((v, i) => Math.min(v, room(i))); // `past`: a home saved past an edge
  const spot = () => {
    const s = size();
    const [x, y] = m.at.map(share);
    return { n: ++m.n, level: m.levels[m.layout], layout: m.layout, size: s, screen: m.screen, on: [0, 0], x, y, home: m.at.every((v, i) => Math.abs(v - home()[i]) <= 1) };
  };
  window.__tell = () => { keep(); m.channel?.onmessage(spot()); };
  const later = (ms) => new Promise((r) => setTimeout(r, ms));
  /** A call that takes the window a while; how many ran at once is counted. */
  const busy = async (work) => {
    m.times.push(performance.now());
    m.most = Math.max(m.most, ++m.going);
    await later(m.slow);
    m.going--;
    if (!m.shown) throw 'the meter is hidden.';
    return work();
  };
  Object.assign(window.__answers, {
    meter_spot_subscribe: ({ onMessage }) => { m.channel = onMessage; if (!m.late) window.__tell(); },
    meter_spot: () => { keep(); return m.late ? null : spot(); },
    move_meter: ({ x, y }) => busy(() => {
      m.at = [x, y].map((v, i) => (v === null ? m.at[i] : Math.round(start(v, i))));
      const told = spot();
      m.channel.onmessage(told);
      return told;
    }),
    reset_meter_spot: () => busy(() => { m.at = home(); return spot(); }),
    set_meter_level: ({ level, layout }) => busy(() => { if (layout === m.layout) setTimeout(() => { const was = m.at.map(share); m.levels[layout] = level; m.at = m.at.map((v, i) => (was[i] < 0 || was[i] > 1 ? Math.round(start(was[i], i)) : Math.min(v, room(i)))); window.__tell(); }, 5); }),
    get_zoom: ({ layout }) => m.levels[layout],
    get_layout: () => (m.saved ?? m.layout) === 'compact', // saved before the meter wears it
    set_layout_mode: ({ compact }) => { m.saved = compact ? 'compact' : 'full'; setTimeout(() => { m.layout = m.saved; window.__tell(); }, 40); return compact; },
    set_meter_shown: ({ on }) => { m.shown = on; return on; },
  });
}
"""

STATE = """() => {
  const $ = (s) => document.querySelector(s);
  const box = (e) => { const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; };
  const size = $('#row-meter_size input'), x = $('.spot-x'), y = $('.spot-y');
  const row = (id) => ({ on: !$(`#row-${id}`).hidden, changed: !$(`#row-${id} .row-changed`).hidden, note: $(`#note-${id}`).textContent });
  return {
    size: [Number(size.value), $('#row-meter_size .range-value').textContent, size.getAttribute('aria-valuetext'), size.disabled],
    x: [Number(x.value), x.getAttribute('aria-valuetext'), x.disabled], y: [Number(y.value), y.getAttribute('aria-valuetext'), y.disabled],
    says: [...document.querySelectorAll('.spot-says span')].map((s) => s.textContent), rows: { size: row('meter_size'), spot: row('meter_spot') },
    screen: box($('.spot-screen')), meter: box($('.spot-meter')), xBox: box(x), yBox: box(y), sizeBox: box(size),
    small: Math.min(...[...document.querySelectorAll('.spot-says, #row-meter_size .range-value, #desc-meter_spot, #note-meter_spot')].map((e) => parseFloat(getComputedStyle(e).fontSize))),
    wide: document.documentElement.scrollWidth > innerWidth, focused: document.activeElement?.className,
  };
}"""


def sliders_open(wall, width=1920, height=1000, app="", **kw):
    page = open_settings(wall, width, height, init=APP + app, **kw)
    page.locator("#row-meter_spot").scroll_into_view_if_needed()
    page.wait_for_timeout(wall_suite.SETTLE_MS)
    return page


def meter(page):
    return page.evaluate("window.__m")


def asks(page, cmd):
    return [a for _, a in calls(page, cmd)]


def rest(page, ms=250):
    page.wait_for_timeout(ms)
    return page.evaluate(STATE)


def middle(b):
    return b["x"] + b["w"] / 2, b["y"] + b["h"] / 2


def a_drag_moves_the_meter_as_it_goes(wall):
    page = sliders_open(wall)
    st = page.evaluate(STATE)
    wall.check([st["x"][2], st["y"][2], st["size"][:2]] == [False, False, [0, "100%"]] and abs(st["x"][0] - 300 / 21.4) < 0.1, "the sliders open where the meter is", [st["x"], st["y"], st["size"]])
    for axis, slider, other in (("x", "xBox", "y"), ("y", "yBox", "x")):
        i = 0 if axis == "x" else 1
        before = len(asks(page, "move_meter"))
        st = page.evaluate(STATE)
        cx, cy = middle(st["meter"])
        track = st[slider]
        start = (cx, track["y"] + track["h"] / 2) if axis == "x" else (track["x"] + track["w"] / 2, cy)
        page.mouse.move(*start)
        page.mouse.down()
        places = []
        for step in range(1, 7):
            page.mouse.move(start[0] + (step * 18 if axis == "x" else 0), start[1] - (step * 9 if axis == "y" else 0))
            page.wait_for_timeout(60)
            places.append(meter(page)["at"][i])
        held = page.evaluate(STATE)
        moving = asks(page, "move_meter")[before:]
        way = sorted(places) if axis == "x" else sorted(places, reverse=True)
        wall.check(len(set(places)) == 6 and places == way, f"{axis}: the meter follows the pointer, before it is let go", places)
        wall.check(moving and all(a[other] is None and isinstance(a[axis], float) for a in moving), f"{axis}: only that way is asked for", moving[:3])
        along, size = ("x", "w") if axis == "x" else ("y", "h")
        inside = held["screen"][along] <= held["meter"][along] and held["meter"][along] + held["meter"][size] <= held["screen"][along] + held["screen"][size]
        reach = held["meter"][along] + held["meter"][size] / 2 - (start[0] + 108 if axis == "x" else start[1] - 54)
        wall.check(inside and abs(reach) < 6, f"{axis}: the drawing's meter stays beside the pointer", [inside, reach])
        # Far past the end: a quarter of it off the screen, and no more.
        page.mouse.move(start[0] + (3000 if axis == "x" else 0), start[1] - (3000 if axis == "y" else 0))
        page.wait_for_timeout(80)
        page.mouse.up()
        st = rest(page)
        want = [2560 - 420 + 105, -45][i]
        wall.check(meter(page)["at"][i] == want and st[axis][:2] == ([110, "105 pixels past the right edge"] if axis == "x" else [-10, "45 pixels past the top edge"]), f"{axis}: at the slider's end a quarter of the meter is off the screen", [meter(page)["at"], st[axis]])
    page.close()


def a_size_drag_is_live_too(wall):
    page = sliders_open(wall)
    b = page.evaluate(STATE)["sizeBox"]
    page.mouse.move(b["x"] + b["w"] * 0.25, b["y"] + b["h"] / 2)
    page.mouse.down()
    seen = []
    for f in (0.4, 0.55, 0.7, 0.85, 1.2):
        page.mouse.move(b["x"] + b["w"] * f, b["y"] + b["h"] / 2, steps=3)
        page.wait_for_timeout(90)
        seen.append(meter(page)["levels"]["full"])
    page.mouse.up()
    st = rest(page)
    wall.check(seen == sorted(seen) and len(set(seen)) >= 4 and seen[-1] == 9 and st["size"][:3] == [9, "236%", "236%"], "the meter grows while the slider is held, up to the wheel's largest", [seen, st["size"]])
    wall.check(all(a["layout"] == "full" for a in asks(page, "set_meter_level")), "each size is for the layout worn", None)
    m = meter(page)
    wall.check(abs(st["x"][0] / 100 - m["at"][0] / (2560 - round(420 * 1.1**9))) < 1e-6, "and the place sliders follow to where that left it", [st["x"], m["at"]])
    page.close()


def a_flood_is_one_call_at_a_time(wall):
    """A window slow to move: 300 changes are a few calls, never two at once, and the last is the newest."""
    page = sliders_open(wall, app="window.__m.slow = 40;")
    page.evaluate("""async () => { const x = document.querySelector('.spot-x');
      for (let i = 0; i < 300; i++) { x.value = String(i / 4); x.dispatchEvent(new Event('input')); if (i % 30 === 29) await new Promise(requestAnimationFrame); } }""")
    page.wait_for_timeout(400)
    m, sent = meter(page), asks(page, "move_meter")
    wall.check(len(sent) <= 12 and m["most"] == 1 and abs(sent[-1]["x"] - 299 / 400) < 1e-9, "300 changes: a few calls, one at a time, the newest last", [len(sent), m["most"], sent[-1]])
    # An app that answers at once is asked once a frame at most, or once in 100 ms where a busy PC draws no frame.
    page.evaluate("""async () => { window.__m.slow = 0; window.__m.times = []; window.__frames = 0; const began = performance.now(); const x = document.querySelector('.spot-x'); let on = true;
      const count = () => { window.__frames++; if (on) requestAnimationFrame(count); }; requestAnimationFrame(count);
      for (let i = 0; i < 200; i++) { x.value = String(i / 4); x.dispatchEvent(new Event('input')); await new Promise((r) => setTimeout(r, 1)); } on = false; window.__took = performance.now() - began; }""")
    page.wait_for_timeout(200)
    frames, n, took = page.evaluate("[window.__frames, window.__m.times.length, window.__took]")
    wall.check(1 < n <= frames + took / 100 + 2 and n < 200, "at most one a frame", [n, frames, round(took)])
    page.close()


def keys_move_it_in_steps(wall):
    page = sliders_open(wall)

    def press(*keys):
        for k in keys:
            page.keyboard.press(k)
        st = rest(page)
        return meter(page)["at"], st

    page.focus(X)
    at, st = press("ArrowRight", "ArrowRight", "ArrowRight")
    wall.check(at == [303, 1000] and st["x"][1] == "14% from the left, 303 pixels", "an arrow moves one pixel, said in words", [at, st["x"]])
    far, end, (home, st) = press("PageUp")[0][0], press("End")[0][0], press("Home")
    wall.check([far, end, home[0], st["x"][1]] == [517, 2245, -105, "105 pixels past the left edge"], "Page Up a tenth of the way, End and Home a quarter past the edges", [far, end, home, st["x"]])
    page.focus(Y)
    down, up = press("ArrowDown")[0][1], press("ArrowUp", "ArrowUp")[0][1]
    page_down, (_, st) = press("PageDown")[0][1], press("End")
    wall.check([down, up, page_down, st["y"][1]] == [1001, 999, 1125, "45 pixels past the bottom edge"], "up and down keys go the way they point", [down, up, page_down, st["y"]])
    page.focus(SIZE)
    (_, high), (_, low) = press("ArrowRight", "PageUp"), press("ArrowDown", "Home")
    wall.check([high["size"][:3], low["size"][:3]] == [[4, "146%", "146%"], [-3, "75%", "75%"]], "on the size, one level, three, and the smallest", [high["size"], low["size"]])
    named = page.evaluate("""() => [...document.querySelectorAll('.spot input')].map((i) => [i.getAttribute('aria-label'), i.getAttribute('aria-orientation'), i.closest('[role=group]').getAttribute('aria-labelledby')])""")
    wall.check(named == [["Left and right", None, "label-meter_spot"], ["Up and down", "vertical", "label-meter_spot"]], "each slider has its name and its way", named)
    page.close()


def past_an_edge_and_back(wall):
    """Keys go through an edge a pixel at a time, a drag rests on it, and what hangs off is said and drawn, cut at the screen's edge."""
    page = sliders_open(wall, app="window.__m.at = [1, 1259];")

    def press(slider, *keys):
        page.focus(slider)
        for k in keys:
            page.keyboard.press(k)
            page.wait_for_timeout(120)
        return meter(page)["at"], rest(page)

    tall = "document.querySelector('#row-meter_spot').getBoundingClientRect().height"
    before = page.evaluate(tall)
    seen = [press(X, "ArrowLeft")[0][0] for _ in range(3)]
    at, st = press(Y, "ArrowDown", "ArrowDown")
    wall.check(seen == [0, -1, -2] and at == [-2, 1261], "an arrow goes through an edge one pixel at a time", [seen, at])
    wall.check([st["x"][1], st["y"][1], *st["says"]] == ["2 pixels past the left edge", "1 pixel past the bottom edge", "-1% across, 2 px off the left", "101% down, 1 px off the bottom"], "and says how far past it is", [st["x"], st["y"], st["says"]])
    wall.check(page.evaluate(tall) == before, "in a row as tall as before, so nothing below it jumps", [before, page.evaluate(tall)])
    back = [press(X, key)[0][0] for key in ("PageUp", "PageUp", "PageDown", "PageDown")]
    wall.check(back == [0, 214, 0, -105], "a Page key stops at the edge on its way", back)
    _, st = press(Y, "End")
    scr, m = st["screen"], st["meter"]
    off = [scr["x"] - m["x"], m["y"] + m["h"] - scr["y"] - scr["h"]]
    small = scr["w"] / 2560
    cut = page.evaluate("getComputedStyle(document.querySelector('.spot-screen')).overflow")
    wall.check(abs(off[0] - 105 * small) < 0.6 and abs(off[1] - 45 * small) < 0.6 and cut == "hidden", "the drawing hangs as much of it off, cut at the edge", [off, small, cut])
    # Slowly out over the left edge: it rests there for a while, then goes on.
    page.evaluate("window.__m.at = [300, 600]; window.__tell()")
    st = rest(page)
    cx, _ = middle(st["meter"])
    y = st["xBox"]["y"] + st["xBox"]["h"] / 2
    page.mouse.move(cx, y)
    page.mouse.down()
    places = []
    for step in range(1, 60):
        page.mouse.move(cx - step, y)
        page.wait_for_timeout(35)
        places.append(meter(page)["at"][0])
    page.mouse.up()
    wall.check(places == sorted(places, reverse=True) and places.count(0) >= 5 and places[-1] == -105 and len({p for p in places if p < 0}) > 5, "a drag rests on the edge, then goes past it", places)
    page.close()


def a_home_past_an_edge(wall):
    """Home saved past two edges: the meter there is at home, Reset goes back to that very place, and Undo away from it."""
    page = sliders_open(wall, app="window.__m.past = [-42, 1290]; window.__m.at = [-42, 1290];")
    st = page.evaluate(STATE)
    wall.check(not st["rows"]["spot"]["changed"] and st["says"] == ["-4% across, 42 px off the left", "107% down, 30 px off the bottom"], "there it is at home, and no reset is offered", [st["rows"], st["says"]])
    page.evaluate("window.__m.at = [-105, 700]; window.__tell()")
    st = rest(page)
    wall.check(st["rows"]["spot"]["changed"], "elsewhere past the edge it is not", st["rows"])
    page.evaluate("window.__m.at = [-3, 700]; window.__tell()")
    st = rest(page)
    page.click(".settings-foot .bulk-reset")
    page.wait_for_selector(".reset-dialog[open]")
    asked = [a for a in page.evaluate("[...document.querySelectorAll('.reset-dialog li')].map((li) => li.textContent)") if a.startswith("Position")]
    slid = [st["x"][1], st["y"][1]]
    wall.check(slid[0] == "3 pixels past the left edge" and asked == [f"Position {'; '.join(slid)} \u2192  to its home"], "the question before a reset says its place in the sliders' own words", [asked, slid])
    page.keyboard.press("Escape")
    page.wait_for_selector(".reset-dialog", state="hidden")
    page.click("#row-meter_spot .row-reset")
    st = rest(page)
    wall.check(meter(page)["at"] == [-42, 1290] and not st["rows"]["spot"]["changed"], "Reset goes back to it, past the edge", meter(page)["at"])
    page.evaluate("window.__m.at = [2200, -20]; window.__tell()")
    rest(page)
    page.click("#sec-meter .bulk-reset")
    rest(page, 500)
    went = meter(page)["at"]
    page.click("#sec-meter .bulk-undo")
    rest(page, 500)
    wall.check([went, meter(page)["at"]] == [[-42, 1290], [2200, -20]], "and the section's reset too, whose Undo returns to the place past the other edges", [went, meter(page)["at"]])
    page.close()


def the_hand_wins_while_it_holds(wall):
    page = sliders_open(wall)
    st = page.evaluate(STATE)
    cx, _ = middle(st["meter"])
    y = st["xBox"]["y"] + st["xBox"]["h"] / 2
    page.mouse.move(cx, y)
    page.mouse.down()
    page.mouse.move(cx + 60, y, steps=4)
    page.wait_for_timeout(100)
    mine = page.evaluate(STATE)["x"][0]
    sent = len(asks(page, "move_meter"))
    page.evaluate("window.__m.at = [5, 40]; window.__tell()")
    page.wait_for_timeout(100)
    st = page.evaluate(STATE)
    wall.check(st["x"][0] == mine and abs(st["y"][0] - 40 / 12.6) < 0.1, "the app's word moves the other slider, not the one held", [mine, st["x"], st["y"]])
    wall.check(len(asks(page, "move_meter")) == sent, "and asks for no move of its own", None)
    page.mouse.up()
    st = rest(page, 80)
    wall.check(abs(st["x"][0] - 5 / 21.4) < 0.1, "let go, it shows where the meter is", st["x"])
    page.evaluate("window.__m.at = [1000, 700]; window.__m.levels.full = 3; window.__tell()")
    st = rest(page, 80)
    m = meter(page)
    wall.check(st["size"][1] == "133%" and "px" in st["says"][0] and str(m["at"][0]) in st["says"][0], "a drag or a scroll on the meter itself moves all three", [st["size"], st["says"], m["at"]])
    wall.check(len(asks(page, "move_meter")) == sent and asks(page, "set_meter_level") == [], "with nothing sent back", None)
    page.close()


def a_hidden_meter_turns_them_off(wall):
    page = sliders_open(wall)
    page.click("#row-meter_shown .tog")
    st = rest(page)
    off = [st["size"][3], st["x"][2], st["y"][2]]
    notes = [st["rows"]["size"]["note"], st["rows"]["spot"]["note"]]
    wall.check(off == [True] * 3 and all("hidden" in n and "Show the meter" in n for n in notes), "hidden, all three are off and say why", [off, notes])
    if SHOT:
        page.screenshot(path=str(pathlib.Path(SHOT) / "sliders-hidden.png"))
    page.click("#row-meter_shown .tog")
    st = rest(page)
    wall.check([st["size"][3], st["x"][2], st["y"][2], st["rows"]["spot"]["note"]] == [False, False, False, ""], "shown again, they work", st["rows"])
    page.close()
    page = sliders_open(wall, app="window.__m.late = true;")
    st = page.evaluate(STATE)
    wall.check(st["x"][2] and st["size"][3] and "starting" in st["rows"]["size"]["note"], "before the meter's first word they wait", st["rows"])
    page.evaluate("window.__m.late = false; window.__tell()")
    st = rest(page)
    wall.check(not st["x"][2] and not st["size"][3] and st["rows"]["size"]["note"] == "", "and work once it has come", st["rows"])
    page.evaluate("window.__m.screen = [420, 900]; window.__tell()")
    st = rest(page)
    wall.check(st["x"][2] and not st["y"][2] and "only up and down" in st["rows"]["spot"]["note"], "as wide as its screen, it moves only up and down, and says so", [st["x"], st["rows"]["spot"]])
    page.close()


def reset_and_undo(wall):
    page = sliders_open(wall, app="window.__m.levels.full = 4;")
    st = page.evaluate(STATE)
    wall.check(st["rows"]["size"]["changed"] and st["rows"]["spot"]["changed"], "both rows are marked as changed", st["rows"])
    page.click("#row-meter_size .row-reset")
    st = rest(page)
    wall.check(st["size"][:2] == [0, "100%"] and not st["rows"]["size"]["changed"] and st["focused"] == "range-control", "Reset puts the size back to 100%", [st["size"], st["focused"]])
    page.click("#row-meter_spot .row-reset")
    st = rest(page)
    wall.check(meter(page)["at"] == [1900, 1260] and not st["rows"]["spot"]["changed"] and "spot-x" in st["focused"], "and the place back home", [meter(page)["at"], st["focused"]])
    page.close()

    # The section's reset: Compact first, whose own size is 121%, then the size of the layout left, then the place.
    page = sliders_open(wall, app="window.__m.layout = 'compact'; window.__m.levels = { full: 3, compact: 2 };")
    page.click("#sec-meter .bulk-reset")
    page.wait_for_function("window.__m.layout === 'full' && window.__m.levels.full === 0")
    rest(page, 500)
    m = meter(page)
    order = [c for c, _ in page.evaluate("window.__calls") if c in ("set_layout_mode", "set_meter_level", "reset_meter_spot")]
    wall.check(m["levels"] == {"full": 0, "compact": 2} and m["at"] == [1900, 1260] and order == ["set_layout_mode", "set_meter_level", "reset_meter_spot"], "a section reset goes layout, size, place; Compact keeps its own size", [m["levels"], m["at"], order])
    page.click("#sec-meter .bulk-undo")
    page.wait_for_function("window.__m.layout === 'compact'")
    rest(page, 500)
    m = meter(page)
    wall.check(m["levels"] == {"full": 3, "compact": 2} and m["layout"] == "compact", "Undo brings the sizes and the layout back", m["levels"])
    wall.check(page.locator("#sec-meter .settings-head").inner_text().count("not") == 0, "and says nothing went wrong", None)
    page.close()


def reset_all_reaches_what_the_others_move(wall):
    """Reset all settings, from Compact over a large Full, and with the meter hidden: the question names size and place, both go back, and Undo returns all of it.
    Compact's own size stays, so the question says nothing of it."""
    starts = {
        "Compact on": "window.__m.layout = 'compact'; window.__m.levels = { full: 4, compact: 0 };",
        "Large Compact": "window.__m.layout = 'compact'; window.__m.levels = { full: 0, compact: 2 };",
        "hidden": "window.__m.shown = window.__meterShown = false; window.__m.levels = { full: 4, compact: 0 };",
    }
    for tag, app in starts.items():
        page = sliders_open(wall, app=app)
        was = meter(page)
        page.click(".settings-foot .bulk-reset")
        page.wait_for_selector(".reset-dialog[open]")
        asked = page.evaluate("[...document.querySelectorAll('.reset-dialog li')].map((li) => li.textContent)")
        named = [a for a in asked if a.startswith(("Size", "Position"))]
        size = [] if was["levels"]["full"] == 0 else ["Size  \u2192  to 100%"]
        wall.check(named == [*size, "Position  \u2192  to its home"] and page.inner_text(".reset-dialog .end-confirm") == f"Reset {len(asked)} settings", f"{tag}: the question names what will change of the meter's size and place", asked)
        if SHOT:
            page.screenshot(path=str(pathlib.Path(SHOT) / f"sliders-reset-all-{tag.split()[0].lower()}.png"))
        page.click(".reset-dialog .end-confirm")
        page.wait_for_selector(".settings-foot .bulk-undo:not([hidden])")
        st, m = rest(page), meter(page)
        wall.check([m["shown"], m["layout"], m["levels"], m["at"]] == [True, "full", {**was["levels"], "full": 0}, [1900, 1260]] and not st["rows"]["size"]["changed"] and not st["rows"]["spot"]["changed"],
                   f"{tag}: the meter is shown, in Full, at 100% and at home", [m["shown"], m["layout"], m["levels"], m["at"], st["rows"]])
        page.click(".settings-foot .bulk-undo")
        page.wait_for_selector(".settings-foot .bulk-undo", state="hidden")
        rest(page)
        m = meter(page)
        wall.check([m[k] for k in ("shown", "layout", "levels", "at")] == [was[k] for k in ("shown", "layout", "levels", "at")], f"{tag}: Undo brings back each of them", [m["shown"], m["layout"], m["levels"], m["at"]])
        page.close()


def a_refusal_puts_the_slider_back(wall):
    page = sliders_open(wall, app="window.__answers.move_meter = () => Promise.reject('its place could not be read.');")
    was = page.evaluate(STATE)["x"][0]
    page.focus(X)
    page.keyboard.press("End")
    st = rest(page)
    wall.check(st["x"][0] == was and "could not be read" in st["rows"]["spot"]["note"], "a move refused puts the slider back and says why", [st["x"], st["rows"]["spot"]])
    page.close()


def looks_right(wall):
    """Both widths in both schemes: nothing runs off, targets are large enough, the thumbs line up with the drawing."""
    for width, height in ((1920, 1000), (390, 844)):
        for scheme in ("dark", "light"):
            page = sliders_open(wall, width, height, scheme=scheme, app="window.__m.at = [1500, 900]; window.__m.levels.full = 2;")
            st = page.evaluate(STATE)
            tag = f"{width} {scheme}"
            scr = st["screen"]
            wall.check(not st["wide"] and scr["x"] >= 0 and st["yBox"]["x"] + st["yBox"]["w"] <= width, f"{tag}: nothing runs off the side", [scr, st["yBox"]])
            wall.check(st["xBox"]["h"] >= 24 and st["yBox"]["w"] >= 24 and st["sizeBox"]["h"] >= 24 and st["small"] >= 12, f"{tag}: real targets, readable text", [st["xBox"], st["yBox"], st["small"]])
            thumbs = page.evaluate("['--thumb-x', '--thumb-y'].map((v) => parseFloat(document.querySelector('.spot').style.getPropertyValue(v)))")
            past = [(scr["w"] - thumbs[0]) / 10, (scr["h"] - thumbs[1]) / 10]
            xb, yb = st["xBox"], st["yBox"]
            wall.check(all(abs(v) < 1 for v in (scr["x"] - xb["x"] - past[0], xb["w"] - scr["w"] - 2 * past[0], scr["y"] - yb["y"] - past[1], yb["h"] - scr["h"] - 2 * past[1])) and abs(scr["w"] / scr["h"] - 2560 / 1440) < 0.02, f"{tag}: each slider runs along its edge of the screen, as far past both ends as it goes", [xb, yb, scr, past])
            apart = xb["x"] + xb["w"] <= yb["x"] or yb["y"] + yb["h"] <= xb["y"]
            row = page.evaluate("(() => { const r = document.querySelector('#row-meter_spot').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })()")
            wall.check(apart and row[0] <= xb["x"] and yb["x"] + yb["w"] <= row[2] and row[1] <= yb["y"], f"{tag}: the sliders keep clear of each other and inside their row", [xb, yb, row])
            if SHOT:
                page.locator("#sec-meter").scroll_into_view_if_needed()
                page.evaluate("document.querySelector('#sec-meter').scrollIntoView({ block: 'start' })")
                page.wait_for_timeout(300)
                page.screenshot(path=str(pathlib.Path(SHOT) / f"sliders-{width}-{scheme}.png"))
            page.close()


def the_meter_wears_what_the_slider_asks(wall):
    """The floating window's own page: a size from Settings, for its layout only, sized without the pointer and saved once."""
    page = wall.browser.new_page(viewport={"width": 1100, "height": 600})
    stub = accounts_suite.GAUGE_STUB
    for name, value in {"HIDDEN": [], "LAYOUT": "full", "PALETTE": None, "FLEET": accounts_suite.fleet(), "USAGE": accounts_suite.usage()}.items():
        stub = stub.replace(name, json.dumps(value))
    stub = stub.replace("if (cmd.endsWith('_subscribe'))", "if (cmd === 'meter_level_subscribe') { window.__level = args.onMessage; return Promise.resolve(); }\n    if (cmd.endsWith('_subscribe'))")
    page.add_init_script(stub)
    watch(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/index.html")
    page.wait_for_function("window.__calls.some(([c]) => c === 'set_size')")
    page.wait_for_timeout(wall_suite.SETTLE_MS)
    first = asks(page, "set_size")[-1]
    wall.check([first["level"], first["layout"]] == [0, "full"], "its sizing says the size and layout worn", [first["level"], first["layout"]])
    before = len(asks(page, "set_size"))
    page.evaluate("for (const level of [1, 2, 3]) window.__level.onmessage({ level, layout: 'full' })")
    page.wait_for_timeout(100)
    sized = asks(page, "set_size")[before:]
    saved_early = asks(page, "set_zoom")
    wall.check([s["level"] for s in sized][-1:] == [3] and all(s["pin"] is False for s in sized) and sized[-1]["width"] > first["width"] * 1.2, "it wears each at once and grows from its edges", [[s["level"], s["width"], s["pin"]] for s in sized])
    page.wait_for_timeout(700)
    wall.check(saved_early == [] and asks(page, "set_zoom") == [{"level": 3, "layout": "full"}], "and saves the last one, once", asks(page, "set_zoom"))
    before = len(asks(page, "set_size"))
    page.evaluate("window.__level.onmessage({ level: -2, layout: 'compact' }); window.__level.onmessage({ level: 3, layout: 'full' });")
    page.wait_for_timeout(100)
    wall.check(len(asks(page, "set_size")) == before, "one for the other layout, or the size already worn, changes nothing", None)
    page.close()


def not_in_a_browser(wall):
    """The demo in a plain browser has no meter: no row, no error."""
    page = wall.browser.new_page(viewport={"width": 1920, "height": 1000})
    watch(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/wall.html?demo=4")
    page.wait_for_selector("#wall > .card")
    page.evaluate("location.hash = '#settings'")
    page.wait_for_selector("#settings:not([hidden])")
    page.wait_for_timeout(wall_suite.SETTLE_MS)
    hidden = page.evaluate("['meter_size', 'meter_spot'].map((id) => document.getElementById(`row-${id}`).hidden)")
    failed = [s for s in page.seen["said"] if s.startswith(("pageerror", "error"))]  # not a portrait's film left half loaded
    wall.check(hidden == [True, True] and failed == [], "with no app the rows are not shown, and nothing fails", [hidden, failed])
    page.close()


CASES = [
    a_drag_moves_the_meter_as_it_goes,
    a_size_drag_is_live_too,
    a_flood_is_one_call_at_a_time,
    keys_move_it_in_steps,
    past_an_edge_and_back,
    a_home_past_an_edge,
    the_hand_wins_while_it_holds,
    a_hidden_meter_turns_them_off,
    reset_and_undo,
    reset_all_reaches_what_the_others_move,
    a_refusal_puts_the_slider_back,
    looks_right,
    the_meter_wears_what_the_slider_asks,
    not_in_a_browser,
]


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
