"""Pictures of the prototype of Compact in Streams (#1187): the real page on the repo's demo fleet and day.

    fleet heavy uv run -q --no-project --with playwright --with pillow python -I docs/mockups/2026-12-28-streams-compact/shots.py OUT

Writes comfortable-and-compact-1920.png, compact-phone.png and compact-busy-day.png to OUT, more views to OUT/check
with --check, and prints what it measured.
"""

import argparse
import copy
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import browser_suite  # noqa: E402, F401  (before Playwright starts: it sets its environment)
import functools  # noqa: E402
import http.server  # noqa: E402
import threading  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

FLEET = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
DAY = json.loads((ROOT / "scripts/fixtures/day-demo.json").read_text())
END = DAY["end"]
ORCH = "demo-1-am_michael"

# (demo session, began and ended hours ago, state now or at the end, what its branch did as [hours ago, kind]); an end
# of None is a live stream. Names are the demo fleet's own.
EIGHT = [
    (ORCH, 22, None, "working", []),
    ("demo-9-bm_fable", 2.6, None, "working", [[1.1, "pr_open"]]),
    ("demo-3-af_sarah", 9.2, None, "working", [[4.0, "pr_open"], [1.6, "ci_red"]]),
    ("demo-4-bf_alice", 23.9, None, "working", [[15, "pr_open"], [13.2, "pr_merge"], [5, "pr_open"]]),
    ("demo-5-bf_isabella", 7.6, 2.7, "done", [[4.4, "pr_open"], [2.8, "pr_merge"]]),
    ("demo-15-af_heart", 12.4, 6.1, "done", [[8.0, "pr_open"], [7.2, "ci_red"], [6.2, "pr_merge"]]),
    ("demo-6-af_nova", 17.5, 10.3, "error", [[13, "pr_open"]]),
    ("demo-11-am_fenrir", 23.8, 20.9, "done", []),
]
MORE = [
    ("demo-13-af_nicole", 5.1, None, "needs_you", [[2, "pr_open"]]),
    ("demo-10-bm_george", 6.4, None, "working", []),
    ("demo-12-af_alloy", 6.0, 0.9, "done", [[2, "pr_open"], [1.0, "pr_merge"]]),
    ("demo-16-af_kore", 10.8, 4.6, "done", []),
    ("demo-14-medallion", 14.2, 8.8, "done", [[9.9, "pr_open"]]),
    ("demo-2-af_bella", 13.0, 9.4, "done", [[10.4, "pr_open"], [9.6, "pr_merge"]]),
    ("demo-8-am_puck", 16.1, 12.0, "done", [[12.3, "pr_open"], [12.1, "ci_red"]]),
    ("demo-7-af_aoede", 19.9, 14.1, "done", [[15.1, "pr_open"], [14.3, "pr_merge"]]),
]
# Every face is taken by now, so the next sessions get one again: two streams of a name.
AGAIN = [
    ("demo-5-bf_isabella", "Docs link check", 9.6, 5.2, "done", [[5.4, "pr_merge"]]),
    ("demo-6-af_nova", "Ledger totals by week", 20.4, 15.0, "done", [[15.2, "pr_merge"]]),
    ("demo-11-am_fenrir", "Retry the flaky browser case", 22.0, 18.3, "done", []),
    ("demo-10-bm_george", "Nightly dependency bumps, one repository at a time, with the notes of each release read first", 7.9, 3.2, "done", [[3.4, "pr_merge"]]),
]


def picture(rows):
    """The demo fleet and day with these streams alone."""
    fleet, day = copy.deepcopy(FLEET), copy.deepcopy(DAY)
    cards = {x["session_id"]: x for x in fleet["sessions"]}
    keep = {k: v for k, v in day["sessions"].items() if "who" in v}
    fleet["sessions"], day["sessions"], day["branch_ships"], spans = [], keep, [], {}
    for n, (sid, name, a, b, state, ships) in enumerate(rows):
        x, was = copy.deepcopy(cards[sid]), DAY["sessions"][sid]
        if name:
            x["session_id"], x["name"] = f"{sid}-again", name
        elif sid == ORCH:
            x["name"] = "Reviews and merges"
        lo, hi = END - a * 3600, END - (b or 0) * 3600
        # The session's own recorded rhythm, moved to end when this one does.
        first, last = was["states"][0][0], END
        by = (hi - lo) / (last - first)
        at = lambda t: int(lo + (t - first) * by)  # noqa: E731, B023
        states = [[at(t), s if s != "ended" else "done"] for t, s in was["states"] if at(t) < hi - 1500]
        states = [[t, "working" if s in ("needs_you", "error") and i % 3 else s] for i, (t, s) in enumerate(states)]
        ago = {"needs_you": 540, "error": 700}.get(state, 780 + 1200 * (n % 3))
        states.append([int(hi - ago), state])
        if b is not None:
            states.append([int(hi), "ended"])
        day["sessions"][x["session_id"]] = {
            "states": states,
            "tools": [[at(p), at(q), w] for p, q, w in was["tools"] if at(q) < hi],
            "ships": [[at(s[0]), *s[1:]] for s in was["ships"] if at(s[0]) < hi],
        }
        spans[x["session_id"]] = (lo, hi)
        x["where"] = {**(x["where"] or cards[ORCH]["where"]), "branch": f"feat/demo-{n}"}
        x["tmux"] = {"socket": "/tmp/tmux-1001/klepsydra", "pane": f"%{40 + n}"}
        x.update(status="ended" if b is not None else state, status_at=int(FLEET["at"] - (b * 3600 if b is not None else ago)), reason=None, error=None, quiet_since=None)
        day["branch_ships"] += [[int(END - h * 3600), kind, x["where"]["repo"], x["where"]["branch"], 600 + n] for h, kind in ships]
        fleet["sessions"].append(x)
    day["branch_ships"].sort()
    lock = day["lock"]
    lock["runs"] = [r for r in lock["runs"] if r[0] in spans and spans[r[0]][0] <= r[1] and r[3] <= spans[r[0]][1]]
    lock["held"] = [r for r in lock["held"] if r[0] in spans]
    lock["queued"] = []
    fleet["speaking"] = None
    return fleet, day


SERVED = """new MutationObserver(() => { const c = document.documentElement?.classList; if (c && !c.contains('served')) c.add('served'); })
  .observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ['class'] })"""
MEASURE = """() => { const L = window.__clockLayout, plot = document.getElementById('wc-plot').getBoundingClientRect();
  const name = (k) => document.querySelector(`#water-clock .src[data-key="${CSS.escape(k ?? '')}"] .nm`)?.textContent ?? k;
  const rows = L.rows.filter((r) => r.kind === 'river').map((r) => [name(r.key), r.h]);
  const said = [...document.querySelectorAll('#water-clock .src')].map((s) => ({ name: s.querySelector('.nm').textContent, box: s.getBoundingClientRect().toJSON(),
    say: (s.querySelector('.say:not([hidden])') ?? s.querySelector('.txt')).innerText.replace(/\\s+/g, ' '),
    cut: [...s.querySelectorAll('.nm, .sub')].filter((e) => e.checkVisibility() && e.scrollWidth > e.clientWidth + 1).map((e) => e.className) }));
  return { density: L.density, rows, streams: rows.reduce((a, r) => a + r[1], 0), stage: L.H, other: L.rows.filter((r) => r.kind !== 'river').map((r) => [r.kind, r.h]),
    scroll: [document.scrollingElement.scrollHeight - innerHeight, document.scrollingElement.scrollWidth - innerWidth], said }; }"""


def open_streams(browser, port, data, width, height, density, served=False, scheme=None):
    fleet, day = data
    page = browser.new_page(viewport={"width": width, "height": height}, reduced_motion="reduce", device_scale_factor=2 if served else 1, has_touch=served, is_mobile=served)
    page.add_init_script("window.__layout ??= 'E'; localStorage.setItem('klepsydra.needs.layout', 'E'); localStorage.setItem('klepsydra.clockLegend', 'shut')")
    seen = []
    page.on("pageerror", lambda e: seen.append(str(e)))
    if served:
        page.add_init_script(SERVED)
    page.route("**/fleet-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fleet)))
    page.route("**/day-demo.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(day)))
    page.goto(f"http://127.0.0.1:{port}/src/wall.html?demo&perf")
    page.wait_for_function(f"document.querySelectorAll('#wall > .card').length === {len(fleet['sessions'])}")
    if served:
        page.locator("#phone-tabs [data-view=\"day\"]" if width < 600 else "#day-pill").tap()
    else:
        page.evaluate("""() => { for (const id of ['new-session', 'new-kind', 'split']) document.getElementById(id).hidden = false; }""")
        page.keyboard.press("t")
    page.wait_for_function(f"document.querySelectorAll('#water-clock .src[data-key^=\"r:\"]').length >= {len(fleet['sessions'])}")
    page.wait_for_timeout(700)
    if served:  # this page only looks served (its class): the size a phone keeps is set through the PC's switch
        page.evaluate(f"document.querySelector('#size-switch [data-value={density}]').click()")
    else:
        page.click(f"#size-switch [data-value={density}]")
        page.mouse.move(980, 20)
    page.wait_for_timeout(900)
    page.evaluate("document.activeElement?.blur()")
    page.wait_for_timeout(300)
    if seen:
        print("page errors", seen)
    return page


def font(size, bold=True):
    for f in ("/mnt/c/Windows/Fonts/segoeuib.ttf" if bold else "/mnt/c/Windows/Fonts/segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if pathlib.Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default(size)


def labelled(shots, out):
    """The shots one above the other at their true size, each under its own words."""
    images = [(Image.open(p), title, words) for p, title, words in shots]
    head = 76
    sheet = Image.new("RGB", (max(i.width for i, *_ in images), sum(i.height + head for i, *_ in images)), "#f4efe4")
    pen, y = ImageDraw.Draw(sheet), 0
    for image, title, words in images:
        pen.text((24, y + 10), title, fill="#1c1a17", font=font(26))
        pen.text((24, y + 44), words, fill="#4a453c", font=font(18, False))
        sheet.paste(image, (0, y + head))
        y += head + image.height
    sheet.save(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=pathlib.Path)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    raw = a.out / "check"
    raw.mkdir(exist_ok=True)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    eight = picture([(s, None, *r) for s, *r in EIGHT])
    busy = picture([(s, None, *r) for s, *r in EIGHT + MORE] + AGAIN)
    got = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()

        def shot(name, *args, act=None, **kw):
            page = open_streams(browser, port, *args, **kw)
            if act:
                act(page)
                page.wait_for_timeout(500)
            page.screenshot(path=str(raw / f"{name}.png"))
            got[name] = page.evaluate(MEASURE)
            page.close()

        shot("comfortable", eight, 1920, 1080, "comfortable")
        shot("compact", eight, 1920, 1080, "compact")
        shot("phone", eight, 390, 844, "compact", served=True)
        shot("busy", busy, 1920, 1080, "compact")
        if a.check:
            shot("hover-name", eight, 1920, 1080, "compact", act=lambda g: g.hover("#water-clock .src[data-key='r:Mneme']"))
            shot("hover-water", eight, 1920, 1080, "compact", act=lambda g: g.mouse.move(1500, 330))
            shot("two-hours", eight, 1920, 1080, "compact", act=lambda g: g.click("#day-ctl [data-range=recent]"))
            shot("half", eight, 958, 1015, "compact")
            shot("low", busy, 958, 560, "compact")
            shot("light", eight, 1920, 1080, "compact", act=lambda g: g.evaluate("document.documentElement.dataset.scheme = 'light'"))
            shot("phone-comfortable", eight, 390, 844, "comfortable", served=True)
        browser.close()
    c, k = got["comfortable"], got["compact"]
    labelled([
        (raw / "comfortable.png", "Comfortable, as it is today", f"Eight streams fill the window: {c['streams']} px tall together."),
        (raw / "compact.png", "Compact, the new one", f"The same eight streams: {k['streams']} px tall together. One line each, never stretched. The free room stays at the foot."),
    ], a.out / "comfortable-and-compact-1920.png")
    (raw / "phone.png").replace(a.out / "compact-phone.png")
    (raw / "busy.png").replace(a.out / "compact-busy-day.png")
    for name, g in got.items():
        print(f"\n{name}: {g['density']}, streams {g['streams']} px, stage {g['stage']}, scroll {g['scroll']}, others {g['other']}")
        for (who, h), s in zip(g["rows"], [s for s in g["said"] if s["name"] not in ("Heavy test lock", "Headless runs")]):
            print(f"  {h:4} {who:12} | {s['name']}: {s['say']} {s['cut'] or ''}")


if __name__ == "__main__":
    main()
