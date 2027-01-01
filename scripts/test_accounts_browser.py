"""Which accounts the meter shows (#555) in a real browser: the floating
window's page and the wall's settings page against the wall suite's stubbed
runtime, and the phone wall's usage block against the real server.

One hidden, several, or all: the parts left close up with no gap, the window is
asked for the shorter width, a hidden account's portraits leave with it, and
all hidden leaves one word that opens Settings. A right-click on a part asks
the app for its menu. In Settings each account is a row with one switch, and
Reset, Undo and search treat it as any other row.

    uv run -q --no-project --with playwright python -I scripts/test_accounts_browser.py [CASE...]

Set $KLEPSYDRA_ACCOUNTS_SHOT to a folder for a screenshot of each surface.
Needs what test_wall_browser.py needs, and cargo for the phone.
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
from test_wall_browser import calls, open_settings, watch  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHOT = os.environ.get("KLEPSYDRA_ACCOUNTS_SHOT")
AGY, COPILOT = "agy-primary", "copilot-primary"
HOME = "00000000-0000-4000-8000-0000000000b2"
TEAM = "00000000-0000-4000-8000-0000000000a1"
ORDER = [AGY, COPILOT, HOME, TEAM]  # the route's order, which the meter draws


def usage():
    """Four made-up accounts, one of each kind and a second Claude one."""
    now = int(time.time())

    def r(account, label, windows, **extra):
        return {"account": account, "label": label, "session": f"s-{account}", "written_at": now - 20, "observed_at": now - 20, "api_ms": 1000,
                "windows": {k: {"used_percentage": pct, "resets_at": now + left} for k, (pct, left) in windows.items()}, **extra}  # fmt: skip

    return [
        r(HOME, "Personal", {"five_hour": (18, 9_000), "seven_day": (12, 380_000)}),
        r(TEAM, "Team", {"five_hour": (38, 5_000), "seven_day": (22, 500_000)}),
        r(AGY, "Google AI Pro", {"five_hour": (56, 7_000), "seven_day": (31, 540_000)}, harness="agy"),
        r(COPILOT, "GitHub Copilot", {"ai_credits": (44, 700_000)}, harness="copilot"),
    ]


GAUGE_STUB = """
window.__calls = [];
window.__TAURI__ = { core: {
  Channel: class { },
  invoke: (cmd, args) => {
    const later = (ch, v) => { setTimeout(() => ch.onmessage(v), 0); return Promise.resolve(); };
    if (cmd === 'hidden_accounts_subscribe') { window.__hidden = args.onMessage; return later(args.onMessage, HIDDEN); }
    if (cmd === 'layout_subscribe') return later(args.onMessage, LAYOUT);
    if (cmd === 'opacity_subscribe') return later(args.onMessage, 90);
    if (cmd === 'palette_subscribe') return later(args.onMessage, PALETTE);
    if (cmd === 'fleet_subscribe') { window.__fleet = args.onMessage; return later(args.onMessage, FLEET); }
    if (cmd.endsWith('_subscribe')) return Promise.resolve();
    if (cmd === 'get_zoom') return Promise.resolve(0);
    if (cmd === 'read_usage') return Promise.resolve(USAGE);
    window.__calls.push([cmd, args]);
    return Promise.resolve(null);
  },
} };
"""

METER = """() => {
  const seen = (e) => e.checkVisibility();
  const box = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom].map((v) => Math.round(v * 10) / 10); };
  const chips = [...document.querySelectorAll('#chips > .chip')].filter(seen);
  const style = (e) => { const s = getComputedStyle(e); return [s.borderLeftWidth, s.borderTopWidth]; };
  const stub = document.getElementById('stub');
  return {
    ids: chips.map((c) => c.dataset.key), who: chips.map((c) => c.querySelector('.who')?.textContent ?? null),
    boxes: chips.map(box), rules: chips.map(style), frame: box(document.getElementById('panel')),
    faces: [...document.querySelectorAll('.face')].filter(seen).map((f) => f.dataset.id),
    stub: seen(stub) ? stub.textContent : null, title: document.title, wide: document.documentElement.scrollWidth > innerWidth,
    size: window.__calls.filter(([c]) => c === 'set_size').at(-1)?.[1] ?? null,
    small: Math.min(...[...document.querySelectorAll('.who, #stub')].filter(seen).map((e) => parseFloat(getComputedStyle(e).fontSize)), 99),
  };
}"""


def fleet():
    """The demo sessions, one on each account and one with none."""
    snapshot = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
    at = snapshot.pop("at")
    snapshot = wall_suite.shifted(snapshot, int(time.time()) - at)
    snapshot["speaking"] = None
    snapshot["sessions"] = snapshot["sessions"][:5]
    for s, account in zip(snapshot["sessions"], [HOME, HOME, TEAM, AGY, None]):
        s["account"] = {"id": account, "label": "x"} if account else None
        s["engine"] = "agy" if account == AGY else "claude"
    return snapshot


def gauge(wall, layout="compact", hidden=(), palette=None, sessions=None, scale=1):
    page = wall.browser.new_page(viewport={"width": 1100, "height": 420}, device_scale_factor=scale)
    stub = GAUGE_STUB
    for name, value in {"HIDDEN": list(hidden), "LAYOUT": layout, "PALETTE": palette, "FLEET": fleet() if sessions is None else sessions, "USAGE": usage()}.items():
        stub = stub.replace(name, json.dumps(value))
    page.add_init_script(stub)
    watch(page)
    page.goto(f"http://127.0.0.1:{wall.port}/src/index.html")
    page.wait_for_function("document.querySelector('.face') || document.getElementById('stub')?.hidden === false")
    page.wait_for_timeout(wall_suite.SETTLE_MS)
    return page


def hide(page, ids):
    page.evaluate("(ids) => window.__hidden.onmessage(ids)", list(ids))
    page.wait_for_timeout(80)
    return page.evaluate(METER)


def gaps(m, layout):
    """The space between each part and the next: across in Compact, down in Full."""
    lo, hi = (0, 1) if layout == "compact" else (2, 3)
    return [round(b[lo] - a[hi], 1) for a, b in zip(m["boxes"], m["boxes"][1:])]


def shot(page, name, clip=None):
    if SHOT:
        page.screenshot(path=str(pathlib.Path(SHOT) / f"{name}.png"), **({"clip": clip} if clip else {}))


def every_choice_closes_up(wall):
    """Every set of hidden accounts, in both layouts: the rest keep their order
    and spacing, the first part starts where it did with no divider before
    it, and the window is asked for exactly the room the meter takes."""
    for layout in ("compact", "full"):
        page = gauge(wall, layout)
        full = hide(page, [])
        wall.check(full["ids"] == ORDER, f"{layout}: every account shows at first", full["ids"])
        bad = []
        for mask in range(1, 2 ** len(ORDER) - 1):
            off = [a for i, a in enumerate(ORDER) if mask & (1 << i)]
            m = hide(page, off)
            left = [a for a in ORDER if a not in off]
            along = 0 if layout == "compact" else 2
            width = m["size"]["width"] if m["size"] else None
            if not (
                m["ids"] == left
                and set(gaps(m, layout)) <= set(gaps(full, layout))
                and m["boxes"][0][along] == full["boxes"][0][along]
                and m["rules"][0] == full["rules"][0]
                and m["stub"] is None
                and (along == 2 or width < full["size"]["width"])
                and m["size"]["height"] <= full["size"]["height"]
            ):
                bad.append([off, m["ids"], gaps(m, layout), m["boxes"], m["rules"], m["size"]])
        wall.check(not bad, f"{layout}: each of the 14 ways to hide some closes up, in order, in a window no larger", bad[:3])
        back = hide(page, [])
        wall.check(back == full, f"{layout}: shown again, the meter is as it was", [back, full])
        page.close()


def portraits_leave_with_their_account(wall):
    page = gauge(wall)
    full = hide(page, [])
    sessions = page.evaluate("window.__fleetIds ??= [...document.querySelectorAll('.face')].map((f) => f.dataset.id)")
    by = {s["session_id"]: (s["account"] or {}).get("id") for s in fleet()["sessions"]}
    wall.check(len(sessions) == 5, "a portrait for each session", sessions)
    m = hide(page, [HOME])
    want = sorted(i for i in full["faces"] if by[i] != HOME)
    wall.check(sorted(m["faces"]) == want and len(want) == 3, "a hidden account's portraits leave with its part; the others, one with no account too, stay", [m["faces"], want])
    page.close()


def two_claude_accounts_are_named(wall):
    for layout in ("compact", "full"):
        page = gauge(wall, layout)
        names = [w for w in hide(page, [])["who"] if w]
        one = hide(page, [TEAM])
        if layout == "compact":
            wall.check(names == ["Personal", "Team"], "compact: both Claude parts are named", names)
            wall.check(one["who"] == [None, None, None], "one alone needs no name", one["who"])
            wall.check(hide(page, [])["small"] >= 12, "the names are at least 12px", None)
        else:
            text = page.evaluate("document.getElementById('chips').innerText")
            hide(page, [])
            both = page.evaluate("document.getElementById('chips').innerText")
            wall.check("Personal" in both and "Team" in both and "Team" not in text, "full: each Claude part is named, and a hidden one's name is gone", [both, text])
        page.close()


def all_hidden_leaves_one_word(wall):
    for layout in ("compact", "full"):
        page = gauge(wall, layout)
        full = hide(page, [])
        m = hide(page, ORDER)
        wall.check(m["ids"] == [] and m["stub"] == "Accounts" and m["faces"] == [], f"{layout}: all hidden leaves the word Accounts alone", m)
        wall.check(0 < m["size"]["width"] <= 120 < full["size"]["width"] and m["small"] >= 12, f"{layout}: in a small window, in words you can read", [m["size"], m["small"]])
        r = page.locator("#stub").bounding_box()
        s = page.evaluate("window.__calls.filter(([c]) => c === 'set_size' || c === 'set_grip').at(-1)[1].strip")
        wall.check(bool(s) and s[0] <= r["x"] and s[0] + s[2] >= r["x"] + r["width"], f"{layout}: the window takes the mouse over it", [s, r])
        page.click("#stub")
        wall.check(len(calls(page, "choose_accounts")) == 1, f"{layout}: a click on it opens Settings' accounts", None)
        wall.check(m["title"] == "klepsydra", "the title names no hidden account's number", m["title"])
        page.close()
    page = gauge(wall, hidden=ORDER, sessions={"sessions": [], "speaking": None})
    m = page.evaluate(METER)
    wall.check(m["stub"] == "Accounts" and m["faces"] == [], "hidden from the start, with no session: still the one word", m)
    page.close()


def right_click_offers_to_hide(wall):
    page = gauge(wall)
    page.click(f'#chips > .chip[data-key="{AGY}"]', button="right")
    page.click(f'#chips > .chip[data-key="{TEAM}"] .val', button="right")
    asked = [a for _, a in calls(page, "account_menu")]
    wall.check(
        asked == [{"account": AGY, "name": "Google AI Pro"}, {"account": TEAM, "name": "Claude · Team"}],
        "a right-click on a part asks for its menu, by its id and name",
        asked,
    )
    hide(page, ORDER)
    page.click("#stub", button="right")
    wall.check(len(calls(page, "account_menu")) == 2, "the word alone has none", None)
    page.close()


ROWS = """() => ({
  rows: [...document.querySelectorAll('[data-section="accounts"].settings-rows > .settings-row')].filter((r) => !r.hidden).map((r) => ({
    id: r.dataset.rowId, label: r.querySelector('.settings-row-label').textContent, on: r.querySelector('.tog').getAttribute('aria-checked'),
    changed: !r.querySelector('.row-changed').hidden, says: r.querySelector('.tog-says').textContent, mark: Boolean(r.querySelector('.mark')) })),
  nav: [...document.querySelectorAll('.nav-item')].filter((n) => !n.hidden).map((n) => n.textContent.trim()),
  stage: [...document.querySelectorAll('.st-meter [data-account]')].filter((c) => !c.classList.contains('off')).map((c) => c.dataset.account.replace('account-', '')),
  stub: Boolean(document.querySelector('.st-stub:not(.off)')),
  clear: document.querySelector('.st-meter').getBoundingClientRect().top >= document.querySelector('.st-desk').getBoundingClientRect().top,
  wide: document.documentElement.scrollWidth > innerWidth,
  hash: location.hash,
})"""


def settings_init(fails=False):
    """The app's part: it keeps the hidden list and tells its followers."""
    return (
        f"window.__usage = {json.dumps(usage())}; window.__off = [];"
        "Object.assign(window.__answers, {"
        " hidden_accounts_subscribe: ({ onMessage }) => { window.__hidden = onMessage; onMessage.onmessage([...window.__off]); },"
        " set_account_shown: ({ account, on }) => {"
        + (
            " return Promise.reject('prefs.json could not be saved, so the meter shows the accounts it did.');"
            if fails
            else " window.__off = window.__off.filter((a) => a !== account).concat(on ? [] : [account]); window.__hidden.onmessage([...window.__off]);"
        )
        + " } });"
    )


def accounts_open(wall, width=1920, height=1000, **kw):
    fails = kw.pop("fails", False)
    page = open_settings(wall, width, height, init=settings_init(fails), **kw)
    page.wait_for_selector(f"#row-account-{AGY}")
    page.wait_for_timeout(wall_suite.SETTLE_MS)
    return page


def tog(account):
    return f"#row-account-{account} .tog"


def settings_lists_each_account(wall):
    """One row per account with its switch, at 1920 and 390, dark and light."""
    for width, height in ((1920, 1000), (390, 844)):
        for scheme in ("dark", "light"):
            page = accounts_open(wall, width, height, scheme=scheme)
            m = page.evaluate(ROWS)
            tag = f"{width} {scheme}"
            wall.check([r["id"] for r in m["rows"]] == [f"account-{a}" for a in ORDER], f"{tag}: a row per account, in the meter's order", m)
            wall.check(all(r["on"] == "true" and r["says"] == "Show on the meter" and r["mark"] for r in m["rows"]) and not m["wide"], f"{tag}: each on, marked, and says what its switch does", m)
            name = page.evaluate("(s) => { const t = document.querySelector(s); return t.getAttribute('aria-labelledby').split(' ').map((i) => document.getElementById(i).textContent).join(' '); }", tog(AGY))
            wall.check(m["clear"], f"{tag}: the preview's meter of four stays clear of the rivers above it", m["clear"])
            wall.check(m["nav"][2:5] == ["Meter", "Accounts", "Voices"], f"{tag}: Accounts sits after Meter", m["nav"])
            wall.check(name.startswith("Show on the meter") and "Google AI Pro" in name, f"{tag}: the switch is named with its account", name)
            page.click(tog(TEAM))
            page.wait_for_function("window.__off.length === 1")
            page.wait_for_timeout(450)
            m = page.evaluate(ROWS)
            wall.check([r["on"] for r in m["rows"]] == ["true", "true", "true", "false"] and TEAM not in m["stage"] and len(m["stage"]) == 3, f"{tag}: one switched off leaves the preview's meter", m)
            page.evaluate("document.querySelector('.settings-rows[data-section=\"accounts\"]').parentElement.scrollIntoView({ block: 'center' })")
            page.wait_for_timeout(500)
            shot(page, f"settings-{width}-{scheme}")
            page.close()


def settings_reset_undo_and_live(wall):
    page = accounts_open(wall)
    for account in ORDER:
        page.click(tog(account))
    page.wait_for_function("window.__off.length === 4")
    page.wait_for_timeout(450)
    m = page.evaluate(ROWS)
    wall.check(m["stub"] and m["stage"] == [], "all off: the preview's meter shows the one word", m)
    wall.check(all(r["changed"] for r in m["rows"]), "and each row is marked as changed", m["rows"])
    page.click("#sec-accounts .bulk-reset")
    page.wait_for_function("window.__off.length === 0")
    page.wait_for_timeout(450)
    m = page.evaluate(ROWS)
    wall.check(all(r["on"] == "true" for r in m["rows"]) and m["stage"] == ORDER, "Reset for the section shows them all", m)
    page.click("#sec-accounts .bulk-undo")
    page.wait_for_function("window.__off.length === 4")
    page.wait_for_timeout(300)
    wall.check(all(r["on"] == "false" for r in page.evaluate(ROWS)["rows"]), "and its Undo hides them again", None)
    # A right-click on the meter hides one while the page is open.
    page.evaluate("(a) => { window.__off = [a]; window.__hidden.onmessage([a]); }", AGY)
    page.wait_for_timeout(450)
    m = page.evaluate(ROWS)
    wall.check([r["on"] for r in m["rows"]] == ["false", "true", "true", "true"], "one hidden on the meter turns its switch here", m)
    page.focus(tog(HOME))
    page.evaluate("window.__usage = window.__usage.slice(0, 3)")
    page.evaluate("window.__hidden.onmessage([])")
    page.wait_for_timeout(200)
    wall.check(page.evaluate("document.activeElement.closest('.settings-row')?.dataset.rowId") == f"account-{HOME}", "a change elsewhere takes no focus", None)
    page.close()

    page = accounts_open(wall, fails=True)
    page.click(tog(AGY))
    page.wait_for_timeout(300)
    note = page.locator(f"#note-account-{AGY}").text_content()
    on = page.evaluate(ROWS)["rows"][0]["on"]
    wall.check(on == "true" and "could not be saved" in note, "a refused change keeps the switch and says why", [on, note])
    page.close()


def an_account_leaves_while_in_use(wall):
    """Its reading goes while its switch is saving, or between a Reset and its
    Undo: nothing breaks, the save lands, and it is as it was left once it is back."""
    page = accounts_open(wall, before=lambda p: p.clock.install())
    page.evaluate("""() => { const save = window.__answers.set_account_shown;
      window.__answers.set_account_shown = (a) => new Promise((r) => setTimeout(() => r(save(a)), 400)); }""")
    gone = "(a) => { window.__all ??= window.__usage; window.__usage = window.__all.filter((r) => r.account !== a); }"
    reread = lambda: page.clock.fast_forward(60_000)  # noqa: E731  the wall reads the usage again each minute
    page.click(tog(TEAM))
    page.evaluate(gone, TEAM)
    reread()
    page.wait_for_function("window.__off.length === 1")
    page.wait_for_timeout(300)
    m = page.evaluate(ROWS)
    wall.check([r["id"] for r in m["rows"]] == [f"account-{a}" for a in ORDER[:3]] and m["stage"] == ORDER[:3], "an account gone while it saves leaves the page and the preview", m)
    page.evaluate("window.__usage = window.__all")
    reread()
    page.wait_for_selector(f"#row-account-{TEAM}:not([hidden])")
    page.wait_for_timeout(300)
    m = page.evaluate(ROWS)
    wall.check([r["on"] for r in m["rows"]] == ["true", "true", "true", "false"] and m["stage"] == ORDER[:3], "back again, it is hidden as it was saved", m)
    page.click(tog(AGY))
    page.wait_for_function("window.__off.length === 2")
    page.wait_for_timeout(300)
    page.click("#sec-accounts .bulk-reset")
    page.wait_for_function("window.__off.length === 0")
    page.wait_for_timeout(500)
    page.evaluate(gone, AGY)
    reread()
    page.wait_for_timeout(300)
    page.click("#sec-accounts .bulk-undo")
    page.wait_for_function("window.__off.length === 2", timeout=5000)
    page.wait_for_timeout(500)
    said = page.locator("#sec-accounts .settings-head").inner_text()
    wall.check(sorted(page.evaluate("window.__off")) == sorted([AGY, TEAM]) and "not brought back" not in said, "Undo hides again an account whose row has gone, and says no more", said)
    page.evaluate("window.__usage = window.__all")
    reread()
    page.wait_for_selector(f"#row-account-{AGY}:not([hidden])")
    page.click(".settings-foot .bulk-reset")
    page.wait_for_selector(".reset-dialog[open]")
    asked = page.locator(".reset-dialog .reset-list li b").all_inner_texts()
    wall.check(sum("show on the meter:" in a for a in asked) == 2, "the page's reset names each hidden account and what comes back", asked)
    page.click(".reset-dialog .end-confirm")
    page.wait_for_function("window.__off.length === 0")
    page.wait_for_timeout(500)
    m = page.evaluate(ROWS)
    wall.check(m["stage"] == ORDER, "an account that came back stands in the preview where the meter has it", m["stage"])
    page.close()


def names_that_match_or_run_long(wall):
    """Two personal accounts are numbered on the meter and in Settings alike; long names keep the window small."""
    twins = [{**r, "label": "Personal"} if r["account"] == TEAM else r for r in usage()]
    page = open_settings(wall, 1920, 1000, init=settings_init() + f"window.__usage = {json.dumps(twins)};", before=lambda p: p.clock.install())
    page.wait_for_selector(f"#row-account-{AGY}")
    labels = [r["label"] for r in page.evaluate(ROWS)["rows"]][2:]
    wall.check(sorted(labels) == ["Claude · Personal 1", "Claude · Personal 2"], "two personal accounts have two names in Settings", labels)
    page.evaluate("window.__usage = window.__usage.map((r) => (r.label === 'Personal' ? { ...r, label: 'Quarry Works ' + r.account.slice(-2) } : r))")
    page.clock.fast_forward(60_000)  # the wall reads the usage again each minute
    page.wait_for_timeout(400)
    marks = page.evaluate("[...document.querySelectorAll('#settings .settings-rows[data-section=accounts] .mono, .st-meter .mono')].map((m) => m.textContent)")
    wall.check(len(marks) == 4, "an account whose organisation is renamed wears its new letters, in its row and the preview", marks)
    page.close()

    page = gauge(wall)
    long = [{**r, "label": f"Acme {'Research Laboratory ' * 6}{r['account'][-2:]}"} if r["account"] in (HOME, TEAM) else r for r in usage()]
    before = hide(page, [])["size"]["width"]
    page.close()
    keep = usage
    globals()["usage"] = lambda: long
    try:
        page = gauge(wall)
    finally:
        globals()["usage"] = keep
    m = hide(page, [])
    names = [w for w in m["who"] if w]
    wall.check(len(set(names)) == 2 and m["size"]["width"] < before + 260, "two long names stay apart in a window little wider", [names, before, m["size"]["width"]])
    page.close()


PREVIEW = """() => {
  const r = (s) => document.querySelector(s).getBoundingClientRect();
  const meter = r('.st-meter'), cast = r('.st-wall'), desk = r('.set-stage');
  const box = (e) => e.getBoundingClientRect();
  const chips = [...document.querySelectorAll('.st-meter [data-account]')].filter((e) => e.checkVisibility());
  const apart = chips.every((c) => { const k = [...c.children].filter((e) => e.checkVisibility()).map(box); return k[0].left >= meter.left && k.at(-1).right <= meter.right && k.every((b, i) => !i || b.left >= k[i - 1].right); });
  const text = [...document.querySelectorAll('.st-meter *, .settings-rows[data-section=accounts] *')].filter((e) => e.checkVisibility() && [...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim()));
  return { drawn: chips.length, apart, clear: meter.left >= cast.right || meter.top >= cast.bottom, inside: meter.left >= desk.left && meter.right <= desk.right && meter.bottom <= desk.bottom,
    small: Math.min(...text.map((e) => parseFloat(getComputedStyle(e).fontSize))), box: [meter.left, meter.right, cast.right, desk.right].map(Math.round) };
}"""


def preview_still(page, drawn):
    """Once `drawn` accounts are switched on in the preview and it has stopped moving, however slowly the PC draws."""
    page.wait_for_function(
        """(n) => { const m = document.querySelector('.st-meter');
          return m.querySelectorAll('[data-account]:not(.off)').length === n && !m.getAnimations({ subtree: true }).length; }""",
        arg=drawn,
    )
    page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")


def preview_painted_over(page):
    """Whether the little wall is painted over the meter: the meter's pixels change once the wall is not drawn.
    Boxes cannot tell: Chromium can go on painting the wall's sliding panel with the clip of a wider wall."""
    meter = page.locator(".st-meter").bounding_box()
    page.evaluate("document.querySelector('.st-wall').style.boxShadow = 'none'")  # it falls under the see-through meter
    with_wall = page.screenshot(clip=meter)
    page.evaluate("document.querySelector('.st-wall').style.visibility = 'hidden'")
    without = page.screenshot(clip=meter)
    page.evaluate("document.querySelector('.st-wall').style.cssText = ''")
    return with_wall != without


def preview_fits(wall):
    """The preview's meter of four accounts beside the cast, in both layouts and four widths, in text of 12px or more."""
    for width, height in ((1920, 1000), (700, 900), (390, 844), (320, 700)):
        for compact in (False, True):
            page = accounts_open(wall, width, height)
            if compact:
                page.click("#row-compact .tog")
                page.wait_for_function("document.querySelector('.set-stage').dataset.compact === 'on'")
            preview_still(page, 4)
            m = page.evaluate(PREVIEW)
            wall.check(m["drawn"] == 4 and m["apart"] and m["clear"] and m["inside"] and m["small"] >= 12, f"{width}{' compact' if compact else ''}: the preview's meter covers nothing and can be read", m)
            page.click(tog(AGY))
            preview_still(page, 3)
            m = page.evaluate(PREVIEW)
            wall.check(m["drawn"] == 3 and m["apart"] and m["clear"], f"{width}{' compact' if compact else ''}: an account switched off is not drawn there", m)
            page.click(tog(AGY))
            preview_still(page, 4)
            wall.check(not preview_painted_over(page), f"{width}{' compact' if compact else ''}: the cast is not painted over the meter", m)
            if width == 390:
                shot(page, f"preview-390{'-compact' if compact else ''}")
            page.close()


def settings_found_and_linked(wall):
    page = accounts_open(wall)
    for word in ("account", "google", "show on"):
        page.fill("#settings-search-input", word)
        page.wait_for_timeout(80)
        found = page.evaluate(ROWS)["rows"]
        wall.check(bool(found), f"search for {word!r} finds accounts", [r["id"] for r in found])
    page.close()

    page = wall_suite.open_app(wall, 1920, 700, init=wall_suite.SETTINGS_ANSWERS + settings_init(), path="src/wall.html#settings/accounts")
    page.wait_for_selector(f"#row-account-{AGY}")
    page.wait_for_timeout(1200)
    seen = page.locator(f"#row-account-{AGY}").bounding_box()
    h = page.evaluate("location.hash")
    wall.check(0 <= seen["y"] < 500 and h == "#settings", "the meter's link opens Settings at Accounts, before its rows have come", [seen, h])
    # A slow read: the rows come well after the page has loaded.
    late = "window.__answers.read_usage = () => new Promise((r) => setTimeout(() => r(window.__usage), 1500));"
    slow = wall_suite.open_app(wall, 1920, 700, init=wall_suite.SETTINGS_ANSWERS + settings_init() + late, path="src/wall.html#settings/accounts")
    none_yet = slow.evaluate(ROWS)["rows"]
    slow.wait_for_selector(f"#row-account-{AGY}")
    slow.wait_for_timeout(400)
    at = slow.locator(f"#row-account-{AGY}").bounding_box()["y"]
    wall.check(none_yet == [] and 0 <= at < 500, "and once they come, when they come late", [none_yet, at])
    slow.close()
    held = "window.__answers.read_usage = () => new Promise((r) => { const t = setInterval(() => window.__go && (clearInterval(t), r(window.__usage)), 20); });"
    moved = wall_suite.open_app(wall, 1920, 700, init=wall_suite.SETTINGS_ANSWERS + settings_init() + held, path="src/wall.html#settings/accounts")
    moved.mouse.move(700, 400)
    moved.mouse.wheel(0, 2600)
    moved.wait_for_function("() => { const was = window.__y; window.__y = scrollY; return scrollY > 500 && was === scrollY; }", polling=300)
    went = moved.evaluate("scrollY")
    none_yet = moved.evaluate(ROWS)["rows"]
    moved.evaluate("window.__go = true")
    moved.wait_for_selector(f"#row-account-{AGY}")
    moved.wait_for_timeout(400)
    y = moved.locator(f"#row-account-{AGY}").bounding_box()["y"]
    wall.check(none_yet == [] and went > 0 and not 0 <= y < 500, "someone who scrolled on is not brought back", [none_yet, went, y])
    moved.close()
    page.evaluate("scrollTo(0, 0)")
    page.wait_for_timeout(200)
    page.evaluate("location.hash = '#settings/accounts'")
    page.wait_for_timeout(1200)
    again = page.locator(f"#row-account-{AGY}").bounding_box()
    wall.check(0 <= again["y"] < 500, "and again on a wall already there", again)
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    wall.check(page.evaluate("document.getElementById('settings').hidden"), "Escape goes back to the cards", None)
    page.close()

    page = open_settings(wall)
    m = page.evaluate(ROWS)
    wall.check(m["nav"] == ["Appearance", "Characters", "Meter", "Voices", "Sessions", "Files", "System"], "the rest of the page as it was", m["nav"])
    wall.check(m["rows"] == [] and "Accounts" not in m["nav"], "with no account read yet, no empty section", m)
    page.close()


def phone_leaves_them_out(wall):
    """The phone wall's usage block, from the real server's reading of prefs.json."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        data = tmp / "klepsydra"
        data.mkdir()
        (tmp / "fleet.json").write_text((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
        for account, label, pct in ((phone_suite.PERSONAL, "Personal", 18), (phone_suite.TEAM, "Team", 38)):
            phone_suite.write_reading(data, account, label, {"five_hour": (pct, 5000), "seven_day": (pct, 400_000)})
        prefs = data / "prefs.json"
        prefs.write_text(json.dumps({"meter_hidden": [phone_suite.TEAM]}))
        proc, addr = phone_suite.start_server(tmp / "fleet.json")
        try:
            for scheme in ("dark", "light"):
                page = wall.browser.new_page(viewport={"width": 390, "height": 844}, color_scheme=scheme)
                page.goto(f"http://{addr}/")
                page.wait_for_selector(".limit-rows > *")
                text = page.evaluate("[...document.querySelectorAll('.limits')].map((l) => l.textContent).join()")  # the page's and its Usage sheet's
                wall.check("Personal" in text and "Team" not in text, f"phone {scheme}: a hidden account is left out", text)
                shot(page, f"phone-{scheme}")
                if scheme == "light":
                    prefs.write_text(json.dumps({"meter_hidden": [phone_suite.TEAM, phone_suite.PERSONAL]}))
                    page.wait_for_selector("#main > .limits", state="hidden", timeout=20_000)  # the page's own rules refuse wait_for_function
                    wall.check(True, "phone: with all hidden the block goes", None)
                page.close()
        finally:
            proc.kill()


REST = """() => {
  const box = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom].map((v) => Math.round(v * 10) / 10); };
  const ids = (s) => [...document.querySelectorAll(s)].map((c) => c.dataset.key);
  const group = document.querySelector('#chips > .resting');
  const panel = getComputedStyle(document.getElementById('panel')).backgroundColor;
  const faces = {}; for (const f of document.querySelectorAll('.face')) faces[f.dataset.id] = f.closest('.chip')?.dataset.key ?? null;
  return { open: ids('#chips > .chip'), rest: ids('#chips > .resting > .chip'), last: !group || group === document.getElementById('chips').lastElementChild,
    name: group && [group.getAttribute('role'), group.getAttribute('aria-label')], text: group?.innerText.replace(/\\s+/g, ' ') ?? '', box: group && box(group), frame: box(document.getElementById('panel')), faces, panel,
    inks: group ? [...group.querySelectorAll('.when, .who, .mono, .mark svg')].map((e) => getComputedStyle(e).color) : [],
    titles: group ? [...group.querySelectorAll('.chip')].map((c) => c.title) : [], sliding: document.getAnimations().filter((a) => a.id === 'glide').map((a) => a.effect.target.dataset.key),
    size: window.__calls.filter(([c]) => c === 'set_size').at(-1)?.[1] ?? null };
}"""


def reads(page, spent):
    """The meter's next reading, with each account of `spent` out for that many seconds more."""
    page.evaluate("""(spent) => { const now = Date.now() / 1000;
      window.__all ??= window.__usage; window.__usage = window.__all.map((r) => r.account in spent
        ? { ...r, written_at: now, observed_at: now, windows: Object.fromEntries(Object.entries(r.windows).map(([k, w], i) => [k, i ? w : { used_percentage: 100, resets_at: Math.round(now + spent[r.account]) }])) } : r);
      window.__klepsydra.set(window.__usage); }""", spent)


def resting(wall, layout="compact", **kw):
    """The meter with a reading this case can change, and a clock it can move."""
    global GAUGE_STUB
    keep = GAUGE_STUB
    GAUGE_STUB = keep.replace("Promise.resolve(USAGE)", "Promise.resolve(window.__usage ??= USAGE)")
    try:
        return gauge(wall, layout, **kw)
    finally:
        GAUGE_STUB = keep


def out_rests_at_the_end(wall):
    """#1274: accounts that are out stand in a group at the end, soonest back first, their portraits with them, in both layouts."""
    for layout in ("compact", "full"):
        page = resting(wall, layout)
        full = page.evaluate(REST)
        wall.check(full["open"] == ORDER and full["name"] is None, f"{layout}: with none out there is no group", full)
        reads(page, {COPILOT: 90_000, HOME: 9_000})
        page.wait_for_timeout(400)
        m = page.evaluate(REST)
        wall.check(m["open"] == [AGY, TEAM] and m["rest"] == [HOME, COPILOT] and m["last"], f"{layout}: two out rest at the end, the first back first", m)
        wall.check(m["name"] == ["group", "Out until reset"] and "%" not in m["text"], f"{layout}: the group has a name, and no number", [m["name"], m["text"]])
        wall.check(m["faces"] == full["faces"], f"{layout}: every portrait is still with its account", [full["faces"], m["faces"]])
        wall.check(all("100%" in t and "out until" in t for t in m["titles"]), f"{layout}: each hover has the spent window", m["titles"])
        wall.check(m["size"]["width"] < full["size"]["width"] and m["box"][1] <= m["frame"][1], f"{layout}: in a narrower window, with the group inside it", [m["size"], full["size"], m["box"]])
        reads(page, {a: 9_000 + 60 * i for i, a in enumerate(reversed(ORDER))})
        page.wait_for_timeout(400)
        m = page.evaluate(REST)
        alone = page.evaluate("getComputedStyle(document.querySelector('#chips > .resting'), '::before').content + getComputedStyle(document.querySelector('#chips > .resting')).borderTopWidth")
        wall.check(m["open"] == [] and m["rest"] == ORDER[::-1] and alone == "none0px", f"{layout}: all out: the group stands alone, with no divider", [m, alone])
        drawn = page.evaluate("[...document.querySelectorAll('.resting .when')].map((w) => [getComputedStyle(w).color === getComputedStyle(document.getElementById('panel')).color, Number(getComputedStyle(w).fontWeight) >= 700])")
        wall.check(drawn == [[True, True]] + [[False, False]] * 3, f"{layout}: and the first back reads at full strength, in the panel's own ink", drawn)
        page.close()


def out_comes_back_at_its_reset(wall):
    """The reset passes with the page open, and while the PC slept: no new reading comes, and the account is back in its place."""
    for how in ("open", "asleep"):
        page = wall.browser.new_page(viewport={"width": 1100, "height": 420})
        page.clock.install()
        spent = [{**r, "windows": {**r["windows"], next(iter(r["windows"])): {"used_percentage": 100, "resets_at": int(time.time()) + left}}} if (left := {HOME: 600, TEAM: 600, COPILOT: 90_000}.get(r["account"])) else r for r in usage()]
        stub = GAUGE_STUB
        for name, value in {"HIDDEN": [], "LAYOUT": "compact", "PALETTE": None, "FLEET": fleet(), "USAGE": spent}.items():
            stub = stub.replace(name, json.dumps(value))
        page.add_init_script(stub)
        page.goto(f"http://127.0.0.1:{wall.port}/src/index.html")
        page.wait_for_selector(".face")
        m = page.evaluate(REST)
        wall.check(m["open"] == [AGY] and m["rest"] == [HOME, TEAM, COPILOT], f"{how}: three out", m)
        if how == "open":
            page.clock.run_for(580_000)
            wall.check(page.evaluate(REST)["rest"] == [HOME, TEAM, COPILOT], "a moment before the reset they still rest", None)
            page.clock.run_for(40_000)
        else:
            page.clock.fast_forward(8 * 3_600_000)  # each timer that came due rings once, as after a sleep
        m = page.evaluate(REST)
        wall.check(m["open"] == [AGY, HOME, TEAM] and m["rest"] == [COPILOT], f"{how}: two back at once, each in its place", m)
        page.close()


def out_glides(wall):
    """It glides to its place, or jumps with reduced motion; an ordinary reading moves nothing."""
    page = resting(wall)
    page.emulate_media(reduced_motion="no-preference")
    for spent, want, what in (({HOME: 9_000}, True, "running out"), ({HOME: 9_001}, False, "an ordinary reading"), ({}, True, "coming back")):
        reads(page, spent)
        m = page.evaluate(REST)
        wall.check(bool(m["sliding"]) == want, f"{what}: {'glides' if want else 'moves nothing'}", m["sliding"])
        page.wait_for_timeout(450)
        wall.check(":resting" not in m["sliding"], f"{what}: a group that has just come has no earlier place, so its line does not sweep in", m["sliding"])
        wall.check(page.evaluate(REST)["sliding"] == [], f"{what}: and is at rest after it", None)
    for held, before, after, what in (
        (HOME, {}, {HOME: 9_000}, "on a portrait that moves"),
        (TEAM, {}, {HOME: 9_000}, "on one after it in the row"),
        (HOME, {HOME: 9_000}, {HOME: 9_000, AGY: 7_000}, "on one in the group, when another comes in before it"),
        (TEAM, {HOME: 9_000}, {}, "on one in the row, when an account comes back before it"),
    ):
        reads(page, before)
        page.focus(f'.chip[data-key="{held}"] .face')
        was = page.evaluate("document.activeElement.dataset.id")
        reads(page, after)
        wall.check(was and page.evaluate("document.activeElement.dataset.id ?? null") == was, f"the focus stays {what}", was)
    page.wait_for_timeout(450)
    page.emulate_media(reduced_motion="reduce")
    reads(page, {HOME: 9_000})
    m = page.evaluate(REST)
    wall.check(m["sliding"] == [] and m["rest"] == [HOME], "reduced motion: it jumps", m)
    page.close()


def no_account_portrait_stays(wall):
    """An agent that names no account stands with the first of its engine's accounts in the route's order, whichever of them is out."""
    global usage
    keep = usage
    second = "agy-second"
    usage = lambda: [*keep(), {**next(r for r in keep() if r["account"] == AGY), "account": second, "label": "Second", "session": "s-2"}]  # noqa: E731
    snapshot = fleet()
    next(s for s in snapshot["sessions"] if s["engine"] == "agy")["account"] = None
    try:
        page = resting(wall, sessions=snapshot)
        was = page.evaluate(REST)
        reads(page, {AGY: 9_000})
        page.wait_for_timeout(400)
        now = page.evaluate(REST)
        wall.check(now["rest"] == [AGY] and second in now["open"] and now["faces"] == was["faces"] and AGY in was["faces"].values(), "a portrait with no account of its own stays with its chip", [was["faces"], now["faces"]])
        page.close()
    finally:
        usage = keep


def out_reads_in_every_palette(wall):
    """The dimmed words at 4.5:1 and marks at 3:1, as drawn, on the meter's own ground."""
    page = resting(wall)
    reads(page, {COPILOT: 90_000, TEAM: 9_000})
    page.wait_for_timeout(400)
    page.evaluate("document.documentElement.style.setProperty('--panel-alpha', '1')")
    low, seen = [], 0
    for pal in page.evaluate("import('/src/fleet/palette.js').then((m) => [...m.PALETTES, ...m.LIGHTS].map((p) => p.id))"):
        page.evaluate("(id) => import('/src/fleet/palette.js').then((m) => m.wear(document.documentElement, id))", pal)
        m = page.evaluate(REST)
        for ink in m["inks"]:
            seen += 1
            if (c := phone_suite.contrast(ink, m["panel"])) < 4.5:
                low.append([pal, ink, m["panel"], round(c, 2)])
    wall.check(seen > 40 and not low, "every palette: the resting accounts read at AA", [seen, low[:5]])
    page.close()


CASES = (
    every_choice_closes_up,
    out_rests_at_the_end,
    out_comes_back_at_its_reset,
    out_glides,
    no_account_portrait_stays,
    out_reads_in_every_palette,
    portraits_leave_with_their_account,
    two_claude_accounts_are_named,
    all_hidden_leaves_one_word,
    right_click_offers_to_hide,
    settings_lists_each_account,
    settings_reset_undo_and_live,
    an_account_leaves_while_in_use,
    names_that_match_or_run_long,
    preview_fits,
    settings_found_and_linked,
    phone_leaves_them_out,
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
