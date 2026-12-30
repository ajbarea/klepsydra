"""Signing in from Settings' Accounts rows (#972) in a real browser, against the
wall suite's stubbed runtime: no tool runs and nobody is signed in or out.

Each state as the app sends it (signin.rs `view`): what the row says, the
buttons it offers and what each asks the app for. "Could not check" is never
said as signed out, an expired login never as a limit, a name is shown only while
its button is held, nothing of it reaches the console, and the phone wall has none of it.

    uv run -q --no-project --with playwright python -I scripts/test_signin_browser.py [CASE...]

Set $KLEPSYDRA_SIGNIN_SHOT to a folder for a screenshot of each surface.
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
import test_accounts_browser as accounts_suite  # noqa: E402
import test_phone_browser as phone_suite  # noqa: E402
import test_wall_browser as wall_suite  # noqa: E402
from test_accounts_browser import AGY, COPILOT, HOME, TEAM  # noqa: E402
from test_wall_browser import calls, open_app, open_settings  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHOT = os.environ.get("KLEPSYDRA_SIGNIN_SHOT")
DAY = 86_400
K_HOME, K_TEAM = "claude-aaaaaaaaaaaa", "claude-bbbbbbbbbbbb"
GITHUB = "signin-gh"
MAIL, LOGIN = "ada@quarry.example", "ada-quarry"
AUTH = "https://claude.com/cai/oauth/authorize?code=true&state=NEVERSHOWN"
DEVICE = "https://github.com/login/device"


def rows(**states):
    """The four tools' rows, all signed in, with what `states` changes by key."""
    now = int(time.time())
    base = {
        "home": {"key": K_HOME, "tool": "claude", "state": "in", "folder": "~/.claude", "account": HOME, "plan": "max", "ends": now + 30 * DAY},
        "team": {"key": K_TEAM, "tool": "claude", "state": "in", "folder": "~/.claude-team", "account": TEAM, "plan": "team", "ends": now + 60 * DAY},
        "agy": {"key": "agy", "tool": "agy", "state": "in"},
        "gh": {"key": "gh", "tool": "gh", "state": "in"},
        "copilot": {"key": "copilot", "tool": "copilot", "state": "in"},
    }
    return [{**row, **states.get(name, {})} for name, row in base.items()]


def book(listed=None, **more):
    return {"rows": rows() if listed is None else listed, "at": int(time.time()), "checking": False, "failed": None, "going": {}, "ended": {}, **more}


def init(state):
    return accounts_suite.settings_init() + (
        f"window.__book = {json.dumps(state)};"
        "Object.assign(window.__answers, {"
        " signins_subscribe: ({ onMessage }) => { window.__signins = onMessage; onMessage.onmessage(window.__book); },"
        " signins_check: null, signin_start: null, signin_cancel: null, signin_open: null, signin_keep: null,"
        " signin_terminal: 'Finish signing in in the terminal tab.',"
        f" signin_name: () => {json.dumps(MAIL)}, sign_out: () => '' }});"
        "Object.defineProperty(navigator, 'clipboard', { value: { writeText: (t) => { window.__copied = t; return Promise.resolve(); } } });"
    )


def opened(wall, state=None, width=1920, height=1000, **kw):
    page = open_settings(wall, width, height, init=init(state or book()), **kw)
    page.wait_for_selector(f"#row-account-{AGY} .signin")
    page.wait_for_timeout(wall_suite.SETTLE_MS)
    return page


def tell(page, state):
    page.evaluate("(b) => window.__signins.onmessage(b)", state)


ROW = """(id) => {
  const row = document.getElementById(`row-account-${id}`), si = row?.querySelector('.signin');
  if (!si) return null;
  const seen = (e) => Boolean(e?.checkVisibility());
  return {
    shown: seen(row), tone: si.dataset.tone, icon: seen(si.querySelector('.si-icon svg')), state: si.querySelector('.si-state').textContent,
    more: si.querySelector('.si-more').textContent, code: seen(si.querySelector('.si-code')) ? si.querySelector('.si-digits').textContent : null,
    who: seen(si.querySelector('.si-who')) ? si.querySelector('.si-who').textContent : null, note: si.querySelector('.si-note').textContent,
    under: si.getBoundingClientRect().top >= row.querySelector('.settings-row-info').getBoundingClientRect().bottom - 1 && si.offsetWidth > row.clientWidth * 0.8,
    acts: [...si.querySelectorAll('.si-acts button')].map((b) => b.textContent), toggle: Boolean(row.querySelector('.tog')),
    small: Math.min(...[...si.querySelectorAll('*')].filter((e) => seen(e) && [...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim())).map((e) => parseFloat(getComputedStyle(e).fontSize))),
    inside: [...si.querySelectorAll('button, p, output')].filter(seen).every((e) => { const r = e.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; }),
  };
}"""


def row(page, account):
    return page.evaluate(ROW, account)


def press(page, account, words):
    page.locator(f"#row-account-{account} .si-act", has_text=words).first.click()


def shot(page, name, account=None):
    if SHOT:
        if account:
            page.locator(f"#row-account-{account}").scroll_into_view_if_needed()
        page.screenshot(path=str(pathlib.Path(SHOT) / f"{name}.png"))


def every_state(wall):
    """Each state in words, an icon and the buttons it has, at 1920 and 390, dark and light."""
    now = int(time.time())
    listed = rows(home={"state": "in", "ends": now + 3 * DAY + 60}, team={"state": "expired"}, agy={"state": "out"}, gh={"state": "unknown"}, copilot={"state": "missing"})
    want = {
        HOME: ("soon", "Signed in · Max", ["Sign in again", "Show email", "Sign out"]),
        TEAM: ("bad", "Login expired", ["Sign in again"]),
        AGY: ("none", "Not signed in", ["Sign in to Antigravity"]),
        GITHUB: ("ask", "Could not check", ["Check again"]),
        COPILOT: ("none", "Not installed", []),
    }
    for width, height in ((1920, 1000), (390, 844)):
        for scheme in ("dark", "light"):
            page = opened(wall, book(listed), width, height, scheme=scheme)
            tag = f"{width} {scheme}"
            got = {a: row(page, a) for a in want}
            wall.check({a: (m["tone"], m["state"], m["acts"]) for a, m in got.items()} == want, f"{tag}: every state has its words and its buttons", got)
            wall.check(all(m["shown"] and m["icon"] and m["inside"] and m["small"] >= 12 for m in got.values()), f"{tag}: each is drawn whole, with an icon, in text of 12px or more", got)
            wall.check("in 3 days" in got[HOME]["more"] and "not a usage limit" in got[TEAM]["more"], f"{tag}: a login's end is named, and an expired one is no limit", [got[HOME]["more"], got[TEAM]["more"]])
            wall.check(not any(w in (got[GITHUB]["state"] + got[GITHUB]["more"]).lower() for w in ("signed out", "not signed in")), f"{tag}: could not check is not signed out", got[GITHUB])
            wall.check(all(m["under"] for m in got.values()), f"{tag}: each has a line of its own under its account", {a: m["under"] for a, m in got.items()})
            wall.check([got[a]["toggle"] for a in (HOME, GITHUB)] == [True, False], f"{tag}: GitHub is not on the meter, so it has no switch for it", None)
            wide = page.evaluate("document.documentElement.scrollWidth > innerWidth")
            wall.check(not wide and not page.seen["said"], f"{tag}: nothing scrolls sideways or complains", [wide, page.seen["said"]])
            shot(page, f"states-{width}-{scheme}", AGY)
            page.close()


def a_github_sign_in(wall):
    """Pressed, waiting, the code large with Copy, Cancel, and signed in by itself; the focus stays in the row."""
    page = opened(wall, book(rows(gh={"state": "out"})))
    press(page, GITHUB, "Sign in to GitHub")
    page.wait_for_function("window.__calls.some(([c]) => c === 'signin_start')")
    wall.check(calls(page, "signin_start") == [["signin_start", {"key": "gh"}]], "the button starts GitHub's own login", calls(page, "signin_start"))
    out = rows(gh={"state": "out"})
    tell(page, book(out, going={"gh": {"url": None, "opened": False, "code": None, "cancelled": False}}))
    m = row(page, GITHUB)
    here = page.evaluate("document.activeElement.closest('.settings-row')?.id")
    wall.check(m["state"] == "Waiting for your browser" and m["acts"] == ["Use a terminal instead", "Cancel"] and here == f"row-account-{GITHUB}", "it waits, and the focus stays in the row", [m, here])
    tell(page, book(out, going={"gh": {"url": DEVICE, "opened": True, "code": "AB12-CD34", "cancelled": False}}))
    m = row(page, GITHUB)
    size = page.evaluate("parseFloat(getComputedStyle(document.querySelector('.si-digits:not(:empty)')).fontSize)")
    wall.check(m["code"] == "AB12-CD34" and size >= 24, "the one-time code is shown large", [m, size])
    shot(page, "github-code", GITHUB)
    page.locator(f"#row-account-{GITHUB} .si-code .si-act").click()
    page.wait_for_function("window.__copied === 'AB12-CD34'")
    press(page, GITHUB, "Copy link")
    page.wait_for_function(f"window.__copied === {json.dumps(DEVICE)}")
    press(page, GITHUB, "Open the page")
    press(page, GITHUB, "Cancel")
    page.wait_for_function("window.__calls.some(([c]) => c === 'signin_cancel')")
    wall.check(calls(page, "signin_open") == [["signin_open", {"key": "gh"}]] and calls(page, "signin_cancel") == [["signin_cancel", {"key": "gh"}]], "its page opens again and Cancel cancels", None)
    press(page, GITHUB, "Copy link")
    page.wait_for_function(f"document.querySelector('#row-account-{GITHUB} .si-note').textContent === 'Link copied.'")
    # As the app sends it: the tool is over first, on the row's old state, and the check after it brings the new one.
    tell(page, book(out, going={"gh": {"url": DEVICE, "opened": True, "code": "AB12-CD34", "cancelled": False, "finished": True}}))
    m = row(page, GITHUB)
    wall.check((m["state"], m["acts"], m["code"]) == ("Checking the sign-in", [], None), "between the two it says it is checking, never that nobody is signed in", m)
    tell(page, book(rows(), ended={"gh": "in"}))
    m = row(page, GITHUB)
    wall.check((m["tone"], m["state"], m["code"], m["note"]) == ("ok", "Signed in", None, ""), "it turns to signed in by itself, and the code and what was copied are gone", m)
    page.close()


def a_claude_sign_in(wall):
    """Another account back, one that failed, and going on in a terminal."""
    page = opened(wall, book(rows(home={"state": "expired"})))
    press(page, HOME, "Sign in again")
    page.wait_for_function("window.__calls.some(([c]) => c === 'signin_start')")
    wall.check(calls(page, "signin_start") == [["signin_start", {"key": K_HOME}]], "the account's own folder is signed in", calls(page, "signin_start"))
    going = {K_HOME: {"url": AUTH, "opened": True, "code": None, "cancelled": False}}
    tell(page, book(rows(home={"state": "expired"}), going=going))
    m = row(page, HOME)
    text = page.locator("#settings").inner_text()
    wall.check("Claude's page" in m["more"] and "NEVERSHOWN" not in text, "it says where to finish, and shows no address", m)
    shot(page, "claude-waiting", HOME)
    press(page, HOME, "Use a terminal instead")
    page.wait_for_function("window.__calls.some(([c]) => c === 'signin_terminal')")
    order = [c for c in page.evaluate("window.__calls.map(([c]) => c)") if c in ("signin_cancel", "signin_terminal")]
    wall.check(order == ["signin_cancel", "signin_terminal"], "a terminal takes over: the first is cancelled before", order)
    page.evaluate("window.__calls = []; window.dispatchEvent(new Event('focus'))")
    page.wait_for_function("window.__calls.some(([c]) => c === 'signins_check')")
    wall.check(True, "back from the terminal, the rows are asked again", None)
    tell(page, book(ended={K_HOME: "other"}))
    m = row(page, HOME)
    wall.check(m["acts"] == ["Keep it", "Sign in again", "Show email"] and "different account" in m["more"], "another account back is said, and the choice is the user's", m)
    shot(page, "claude-other-account", HOME)
    press(page, HOME, "Keep it")
    page.wait_for_function("window.__calls.some(([c]) => c === 'signin_keep')")
    tell(page, book(rows(home={"state": "out"}), ended={K_HOME: "failed"}))
    m = row(page, HOME)
    wall.check(m["state"] == "Not signed in" and "did not finish" in m["more"], "one that failed says so", m)
    page.close()


def held(page, account, words, wait=True):
    """Press `words` on `account`'s row and keep the mouse down, until the name is there (`wait`)."""
    button = page.locator(f"#row-account-{account} .si-act", has_text=words).first
    button.scroll_into_view_if_needed()
    button.hover()
    page.mouse.down()
    if wait:
        named(page, account)


def named(page, account):
    page.wait_for_function(f"!['', 'Asking\u2026'].includes(document.querySelector('#row-account-{account} .si-who').textContent)")


def a_finger_that_lifts_hides_the_name(wall):
    """Also where the row was redrawn or moved under it, and where it drifted."""
    now = int(time.time())
    for what in ("still", "drifts", "its login ends", "its row moves"):
        page = opened(wall, width=960, touch=True)
        button = page.locator(f"#row-account-{HOME} .si-act", has_text="Show email").first
        button.scroll_into_view_if_needed()
        at = button.bounding_box()
        x, y = at["x"] + at["width"] / 2, at["y"] + at["height"] / 2
        cdp = page.context.new_cdp_session(page)
        touch = lambda kind, *points: cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": px, "y": py} for px, py in points]})  # noqa: B023, E731
        touch("touchStart", (x, y))
        named(page, HOME)
        if what == "drifts":
            for step in (15, 30, 45):
                touch("touchMove", (x, y - step))
            wall.check(row(page, HOME)["who"] == MAIL, "a finger that drifts keeps the name", row(page, HOME))
        elif what == "its login ends":
            tell(page, book(rows(home={"ends": now - 5})))
        elif what == "its row moves":
            page.evaluate(f"() => {{ const r = document.getElementById('row-account-{HOME}'); r.parentElement.append(r); }}")
        touch("touchEnd")
        page.wait_for_timeout(100)
        wall.check(MAIL not in page.evaluate("document.documentElement.outerHTML"), f"touch, {what}: lifted, the name is gone", None)
        if what == "still":
            menu = button.evaluate("(b) => b.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))")
            wall.check(menu is False, "and the menu Windows opens after a long touch stays shut", menu)
        page.close()


def a_held_button_stays_put(wall):
    """Showing a name moves nothing under the pointer, in a wide window and the narrowest."""
    where = "([id, words]) => { const r = [...document.querySelectorAll(`#row-account-${id} .si-act`)].find((b) => b.textContent === words).getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }"
    for width in (1920, 960, 420):
        page = opened(wall, width=width)
        for account, words in ((HOME, "Show email"), (GITHUB, "Show account name"), (COPILOT, "Show account name")):
            page.locator(f"#row-account-{account} .si-act", has_text=words).first.scroll_into_view_if_needed()
            before = page.evaluate(where, [account, words])
            held(page, account, words)
            now = page.evaluate(where, [account, words])
            wall.check(now == before, f"{account} at {width}: the held button stays put", [before, now])
            wall.check(row(page, account)["who"] == MAIL, f"{account} at {width}: and the name shows", row(page, account))
            if width == 420 and account == HOME:
                shot(page, "name-held-420", HOME)
            page.mouse.up()
        page.close()


def the_list_leads_to_a_sign_in(wall):
    """The +'s list says a login is over, a click on that line leads to its account's sign-in button, and once
    signed in the line starts again (#1075): the engines are asked for then, never by opening the list."""
    line = "(id) => { const l = document.querySelector(`#new-menu [data-key='${id}']`); return [l.dataset.state, l.querySelector('.new-on').textContent, l.querySelector('.new-room').textContent.trim()]; }"
    here = here_all = f"window.__engines = {{ claude: {json.dumps([HOME])}, agy: true, copilot: true }}; window.__agy = {json.dumps(wall_suite.AGY)};"
    page = wall_suite.open_app(wall, init=wall_suite.SETTINGS_ANSWERS + init(book(rows(home={"state": "expired"}, agy={"state": "out"}))) + here)
    page.wait_for_function("!document.getElementById('new-session').hasAttribute('aria-disabled')")
    page.click("#new-session")
    got = [page.evaluate(line, f"claude:{HOME}"), page.evaluate(line, "agy")]
    wall.check(got == [["signin", "Login expired", "Sign in"], ["signin", "Not signed in", "Sign in"]], "each line says what is wrong with its login, and what a click does", got)
    page.click(f"#new-menu [data-key='claude:{HOME}']")
    page.wait_for_selector("#settings:not([hidden])")
    here = page.evaluate("[document.activeElement.closest('.settings-row')?.id, document.activeElement.textContent]")
    wall.check(here == [f"row-account-{HOME}", "Sign in again"], "the click leads to that account's own button", here)
    page.click("#settings-back")
    page.click("#new-session")
    page.evaluate("window.__calls.length = 0")
    tell(page, book(rows(home={"state": "in"}, agy={"state": "out"})))
    page.wait_for_function(f"document.querySelector(`#new-menu [data-key='claude:{HOME}']`).dataset.state === 'go'")
    page.wait_for_function("window.__calls.some(([c]) => c === 'engines_status')")
    n = len(calls(page, "engines_status"))
    tell(page, book(rows(home={"state": "in"}, agy={"state": "out"})))
    page.wait_for_timeout(200)
    wall.check([n, len(calls(page, "engines_status"))] == [1, 1], "signed in, the line starts again; a check that found nothing new asks for nothing", calls(page, "engines_status"))
    page.close()

    # At a start the app sends an empty check first, then the answers, while agy is still listing its models: nothing is asked twice.
    slow = f"window.__answers.agy_models = () => new Promise((r) => setTimeout(() => r({json.dumps(wall_suite.AGY)}), 500));"
    page = wall_suite.open_app(wall, init=wall_suite.SETTINGS_ANSWERS + init(book([], checking=True)) + f"window.__engines = {{ claude: {json.dumps([HOME])}, agy: true, copilot: true }};" + slow)
    tell(page, book())
    page.wait_for_timeout(900)
    got = [len(calls(page, "engines_status")), len(calls(page, "agy_models"))]
    wall.check(got == [1, 1], "the first check of a start is no change: the engines and agy's models are asked for once", got)
    page.close()
    # A sign-in that lands while agy is asked waits for that answer, and asks again only if it was no list.
    page = wall_suite.open_app(wall, init=wall_suite.SETTINGS_ANSWERS + init(book(rows(agy={"state": "out"}))) + f"window.__engines = {{ claude: {json.dumps([HOME])}, agy: true, copilot: true }}; window.__answers.agy_models = () => new Promise((r) => (window.__agyCome = () => r({json.dumps(wall_suite.AGY)})));")
    tell(page, book())
    page.wait_for_function("window.__calls.filter(([c]) => c === 'engines_status').length > 1")
    page.evaluate("window.__agyCome()")
    page.wait_for_timeout(200)
    got = [len(calls(page, "engines_status")), len(calls(page, "agy_models"))]
    wall.check(got == [2, 1], "signed in while agy lists its models: that one ask is enough, so a second that fails cannot take them away", got)
    page.close()

    # Asked again after a sign-in, the open list says so, never the last failure with its Try again.
    page = wall_suite.open_app(wall, init=wall_suite.SETTINGS_ANSWERS + init(book(rows(agy={"state": "out"}))) + f"window.__engines = {{ claude: {json.dumps([HOME])}, agy: true, copilot: true }}; window.__agyError = 'agy models did not answer.';")
    page.wait_for_function("!document.getElementById('new-session').hasAttribute('aria-disabled')")
    page.wait_for_timeout(200)
    page.click("#new-session")
    page.evaluate("() => { window.__answers.agy_models = () => new Promise(() => {}); }")
    tell(page, book())
    page.wait_for_timeout(200)
    got = page.evaluate(line, "agy")
    wall.check(got == ["wait", "Asking Antigravity for its models…", ""], "asked again after a sign-in, the line says it is being asked", got)
    page.close()

    # The engines could not be asked at the start: the first check asks again, and the lines say so.
    page = wall_suite.open_app(wall, init=wall_suite.SETTINGS_ANSWERS + init(book([], checking=True)) + "window.__answers.engines_status = () => Promise.reject('WSL did not answer.');")
    page.wait_for_timeout(300)
    page.click("#new-session")
    early = page.evaluate(line, "copilot")
    page.evaluate("() => { window.__answers.engines_status = () => new Promise(() => {}); }")
    tell(page, book(rows(agy={"state": "out"})))  # so the engines alone are asked
    page.wait_for_timeout(200)
    got = [early, page.evaluate(line, "copilot"), len(calls(page, "engines_status"))]
    wall.check(got == [["retry", "klepsydra could not ask which engines are here: WSL did not answer.", "Try again"], ["wait", "Checking whether Copilot is installed…", ""], 2], "the engines asked again: the old failure is not shown meanwhile", got)
    page.close()

    # An account with no reading yet has its sign-in button in a row of another id.
    unread = [r for r in accounts_suite.usage() if r["account"] != HOME]
    page = wall_suite.open_app(wall, init=wall_suite.SETTINGS_ANSWERS + init(book(rows(home={"state": "expired"}))) + here_all + f"window.__usage = {json.dumps(unread)};")
    page.wait_for_function("!document.getElementById('new-session').hasAttribute('aria-disabled')")
    page.click("#new-session")
    page.click(f"#new-menu [data-key='claude:{HOME}']")
    page.wait_for_selector("#settings:not([hidden])")
    got = page.evaluate("[document.activeElement.closest('.settings-row')?.id, document.activeElement.textContent]")
    wall.check(got == [f"row-account-signin-{K_HOME}", "Sign in again"], "an account with no reading leads to its own button too", got)
    page.close()


def names_only_while_held(wall):
    """An address shows while its button is held, and is gone from the page the moment it is let go."""
    page = opened(wall)
    page_text = "document.documentElement.outerHTML"
    gone = lambda: MAIL not in page.evaluate(page_text)  # noqa: E731
    wall.check(gone() and not calls(page, "signin_name"), "nobody is named, and no tool was asked", None)
    held(page, HOME, "Show email")
    m = row(page, HOME)
    wall.check(m["who"] == MAIL and "Show email" in m["acts"] and calls(page, "signin_name") == [["signin_name", {"key": K_HOME}]], "holding names the one account, and the button keeps its word", m)
    shot(page, "name-held", HOME)
    page.mouse.move(5, 5)
    wall.check(row(page, HOME)["who"] == MAIL, "a pointer that slides off while held keeps it", None)
    page.mouse.up()
    wall.check(gone(), "let go, even off the button, it is not in the page", None)
    page.wait_for_timeout(100)
    wall.check(gone() and len(calls(page, "signin_name")) == 1, "and the click that follows asks for nothing", calls(page, "signin_name"))
    button = page.locator(f"#row-account-{HOME} .si-act", has_text="Show email").first
    for key in ("Space", "Enter"):
        button.focus()
        page.keyboard.down(key)
        named(page, HOME)
        page.keyboard.down(key)  # it repeats while held
        wall.check(row(page, HOME)["who"] == MAIL, f"{key} held shows it", None)
        page.keyboard.up(key)
        page.wait_for_timeout(50)
        wall.check(gone(), f"{key} let go hides it", None)
    wall.check(len(calls(page, "signin_name")) == 3, "a key that repeats asks once", calls(page, "signin_name"))
    page.keyboard.down("Space")
    named(page, HOME)
    page.keyboard.press("Tab")
    wall.check(gone(), "leaving the button with Tab hides it", None)
    page.keyboard.up("Space")
    for what, event in (("another window in front", "window.dispatchEvent(new Event('blur'))"), ("a hidden window", "document.dispatchEvent(new Event('visibilitychange'))")):
        held(page, HOME, "Show email")
        page.evaluate(event)
        wall.check(gone(), f"{what} hides it", None)
        page.mouse.up()
    held(page, HOME, "Show email")
    page.mouse.down(button="right")
    page.mouse.up()
    wall.check(gone(), "let go with the other mouse button still down, it is hidden", None)
    page.mouse.up(button="right")
    page.keyboard.press("Escape")
    if not page.locator("#settings").is_visible():
        page.click("#settings-open")
    button.click(button="right")
    page.keyboard.press("Escape")
    if not page.locator("#settings").is_visible():
        page.click("#settings-open")
    wall.check(gone(), "a right click shows nothing", None)
    # A screen reader's click has no hold: the name stays a few seconds.
    page.clock.install()
    button.evaluate("(b) => b.click()")
    named(page, HOME)
    page.clock.run_for(4000)
    wall.check(row(page, HOME)["who"] == MAIL, "a click with no hold shows it a while", None)
    page.clock.run_for(1500)
    wall.check(gone(), "and then hides it", None)
    page.close()

    page = opened(wall)
    held(page, HOME, "Show email")
    tell(page, book(rows(home={"account": "another-account"})))
    wall.check(gone(), "another account in that folder never wears the first one's address", None)
    page.mouse.up()
    tell(page, book())
    held(page, HOME, "Show email")
    page.keyboard.press("Escape")
    page.wait_for_selector("#settings", state="hidden")
    wall.check(gone(), "leaving Settings puts it away", None)
    page.mouse.up()
    # A slow answer for a row that changed meanwhile shows nothing.
    page.click("#settings-open")
    page.evaluate(f"() => {{ window.__answers.signin_name = () => new Promise((r) => {{ window.__late = () => r({json.dumps(MAIL)}); }}); }}")
    held(page, HOME, "Show email", wait=False)
    page.wait_for_function("Boolean(window.__late)")
    wall.check(row(page, HOME)["who"] == "Asking\u2026", "while the tool is asked, the row says so", row(page, HOME))
    page.mouse.up()
    wall.check(row(page, HOME)["who"] is None and "Keep holding" in row(page, HOME)["note"], "let go too soon, it says how to see it", row(page, HOME))
    asked = len(calls(page, "signin_name"))
    for _ in range(3):
        held(page, HOME, "Show email", wait=False)
        page.mouse.up()
    wall.check(len(calls(page, "signin_name")) == asked, "pressed again while the tool is still asked, it is not asked twice", calls(page, "signin_name"))
    page.evaluate("window.__late()")
    page.wait_for_timeout(100)
    wall.check(gone(), "and the late answer is thrown away", None)
    page.evaluate("() => { window.__late = null; }")
    held(page, HOME, "Show email", wait=False)
    page.wait_for_function("Boolean(window.__late)")
    tell(page, book(rows(home={"account": "another-account"})))
    page.evaluate("window.__late()")
    page.wait_for_timeout(100)
    wall.check(MAIL not in page.evaluate(page_text), "nor does an answer that came too late", None)
    page.mouse.up()
    tell(page, book())
    page.evaluate("() => { window.__late = null; }")
    held(page, HOME, "Show email", wait=False)
    page.wait_for_function("Boolean(window.__late)")
    page.keyboard.press("Escape")
    page.wait_for_selector("#settings", state="hidden")
    page.evaluate("window.__late()")
    page.wait_for_timeout(100)
    wall.check(MAIL not in page.evaluate(page_text), "nor one that came after Settings was left", None)
    wall.check(not any(MAIL in s or "NEVERSHOWN" in s for s in page.seen["said"]), "and the console has none of it", page.seen["said"])
    page.close()


def signing_out_asks_first(wall):
    """The question names the running sessions of that account; Cancel and Escape change nothing."""
    page = opened(wall)
    for way in ("Cancel", "Escape"):
        press(page, AGY, "Sign out")
        page.wait_for_selector(".signout-dialog[open]")
        focus = page.evaluate("document.activeElement.textContent")
        page.click(".signout-dialog .reset-cancel") if way == "Cancel" else page.keyboard.press("Escape")
        page.wait_for_selector(".signout-dialog", state="hidden")
        page.wait_for_timeout(60)
        wall.check(focus == "Cancel" and not calls(page, "sign_out") and page.locator("#settings").is_visible(), f"{way}: nobody is signed out", [focus, calls(page, "sign_out")])
    press(page, HOME, "Sign out")
    page.wait_for_selector(".signout-dialog[open]")
    said = page.locator(".signout-dialog").inner_text()
    listed = page.locator(".signout-list li").all_inner_texts()
    wall.check("Personal" in said and len(listed) > 0 and "stop working" in said, "it names the account and the sessions it would stop", [said, listed])
    shot(page, "sign-out")
    page.click(".signout-dialog .end-confirm")
    page.wait_for_function("window.__calls.some(([c]) => c === 'sign_out')")
    wall.check(calls(page, "sign_out") == [["sign_out", {"key": K_HOME, "who": HOME}]], "a yes signs out that account alone", calls(page, "sign_out"))
    # The folder changes account while the question is open: the yes is still about the first.
    page.evaluate("() => { window.__calls.length = 0; }")
    press(page, TEAM, "Sign out")
    page.wait_for_selector(".signout-dialog[open]")
    tell(page, book(rows(team={"account": "someone-else"})))
    page.click(".signout-dialog .end-confirm")
    page.wait_for_function("window.__calls.some(([c]) => c === 'sign_out')")
    wall.check(calls(page, "sign_out") == [["sign_out", {"key": K_TEAM, "who": TEAM}]], "another account come meanwhile is not the one signed out", calls(page, "sign_out"))
    tell(page, book())
    # GitHub is slow to say who is signed in, and another row is asked about meanwhile: one yes, one sign-out.
    page.evaluate(f"() => {{ window.__calls.length = 0; window.__answers.signin_name = () => new Promise((r) => {{ window.__late = () => r({json.dumps(LOGIN)}); }}); }}")
    press(page, GITHUB, "Sign out")
    page.wait_for_function("Boolean(window.__late)")
    press(page, TEAM, "Sign out")
    page.wait_for_selector(".signout-dialog[open]")
    title = page.locator("#signout-title").inner_text()
    page.evaluate("window.__late()")
    page.wait_for_timeout(120)
    wall.check(page.locator("#signout-title").inner_text() == title and "Team" in title, "a late second question does not replace the one being read", title)
    page.click(".signout-dialog .end-confirm")
    page.wait_for_function("window.__calls.some(([c]) => c === 'sign_out')")
    page.wait_for_timeout(120)
    wall.check(calls(page, "sign_out") == [["sign_out", {"key": K_TEAM, "who": TEAM}]], "and its yes signs out one account", calls(page, "sign_out"))
    wall.check("Try again" in row(page, GITHUB)["note"], "the other row says why it did not ask", row(page, GITHUB))
    page.evaluate(f"() => {{ window.__calls.length = 0; window.__answers.signin_name = () => {json.dumps(LOGIN)}; }}")
    press(page, GITHUB, "Sign out")
    page.wait_for_selector(".signout-dialog[open]")
    wall.check(LOGIN not in page.locator(".signout-dialog").inner_text(), "GitHub's account is known to the question and not shown there", None)
    page.click(".signout-dialog .end-confirm")
    page.wait_for_function("window.__calls.some(([c]) => c === 'sign_out')")
    wall.check(calls(page, "sign_out") == [["sign_out", {"key": "gh", "who": LOGIN}]], "GitHub's is the one signed in when it was asked", calls(page, "sign_out"))
    page.wait_for_function(f"!document.querySelector('#row-account-{GITHUB} .si-who').textContent")
    wall.check(row(page, GITHUB)["who"] is None and "Show account name" in row(page, GITHUB)["acts"], "and its name does not stay for the account that follows", row(page, GITHUB))
    held(page, GITHUB, "Show account name")
    tell(page, {**book(), "at": int(time.time()) + 60})
    wall.check(row(page, GITHUB)["who"] is None, "nor past a new check, which may have found another", row(page, GITHUB))
    page.mouse.up()
    # Asked for while a check is on its way, as when Settings has just opened: the name still comes.
    page.evaluate(f"() => {{ window.__answers.signin_name = () => new Promise((r) => {{ window.__late = () => r({json.dumps(LOGIN)}); }}); window.__late = null; }}")
    held(page, GITHUB, "Show account name", wait=False)
    page.wait_for_function("Boolean(window.__late)")
    tell(page, {**book(), "at": int(time.time()) + 120})
    page.evaluate("window.__late()")
    page.wait_for_timeout(60)
    wall.check(row(page, GITHUB)["who"] == LOGIN, "a name asked for during a check is shown when it comes", row(page, GITHUB))
    page.mouse.up()
    page.evaluate("() => { window.__calls.length = 0; window.__answers.signin_name = () => { throw 'Its tool did not say who is signed in.'; }; }")
    press(page, GITHUB, "Sign out")
    page.wait_for_function(f"document.querySelector('#row-account-{GITHUB} .si-note').textContent.includes('did not say')")
    wall.check(not page.locator(".signout-dialog[open]").count() and not calls(page, "sign_out"), "with nobody named, nothing is asked or signed out", None)
    page.close()


def needs_you_and_search(wall):
    """An expired login is one more thing that needs you, and its button leads to its row; search finds the section."""
    now = int(time.time())
    page = open_app(wall, 1920, 1000, init=wall_suite.SETTINGS_ANSWERS + init(book(rows(team={"state": "expired"}, home={"ends": now + 2 * DAY}, agy={"state": "unknown"}, gh={"state": "out"}))))
    page.wait_for_selector(".card")
    page.wait_for_function("window.__signins")
    before = int(page.locator("#needs-pill .rp-count").inner_text())
    page.click("#needs-pill")
    page.wait_for_selector(".ny-login")
    titles = page.locator(".ny-login .ny-title").all_inner_texts()
    wall.check(sorted(titles) == ["Claude · Personal", "Claude · Team"], "the expired login and the one about to end need you; one not checked or signed out does not", titles)
    marks = page.evaluate("[...document.querySelectorAll('.ny-login .ny-lead .mark > *')].map((m) => m.getBoundingClientRect().width > 8)")
    wall.check(marks == [True, True], "each wears its account's mark", marks)
    shot(page, "needs-you")
    tell(page, book())
    page.wait_for_selector(".ny-login", state="detached")
    wall.check(int(page.locator("#needs-pill .rp-count").inner_text()) == before - 2, "the header counts them", before)
    tell(page, book(rows(team={"state": "expired"})))
    page.click(".ny-account")
    page.wait_for_selector(f"#row-account-{TEAM}.found")
    wall.check(page.locator("#settings").is_visible(), "its button leads to the account's row", None)
    for word in ("account", "login", "sign in"):
        page.fill("#settings-search-input", word)
        page.wait_for_timeout(80)
        found = page.evaluate("[...document.querySelectorAll('.settings-row')].filter((r) => r.checkVisibility()).map((r) => r.id)")
        wall.check(f"row-account-{GITHUB}" in found and f"row-account-{HOME}" in found, f"search for {word!r} finds the accounts", found)
    page.close()


def checks_are_asked_for(wall):
    """The tools are asked on load and by Check again; Settings opened soon after asks no more."""
    page = opened(wall, book(rows(agy={"state": "unknown"})))
    wall.check(len(calls(page, "signins_check")) == 1, "asked once, as the wall loads", calls(page, "signins_check"))
    press(page, AGY, "Check again")
    page.wait_for_function("window.__calls.filter(([c]) => c === 'signins_check').length === 2")
    wall.check(True, "and by its button", None)
    tell(page, {**book(rows()), "at": int(time.time()) - 600})
    page.click("#settings-back")
    page.click("#settings-open")
    page.wait_for_function("window.__calls.filter(([c]) => c === 'signins_check').length === 3")
    wall.check(True, "Settings opened on an old answer asks again", None)
    page.close()

    # A login in a terminal tells the app nothing: coming back asks, until it came through.
    page = opened(wall, book(rows(agy={"state": "out"}, team={"state": "expired"})))
    asked = "window.__calls.filter(([c]) => c === 'signins_check').length"
    press(page, AGY, "Sign in to")
    tell(page, book(rows(agy={"state": "out"}), going={"agy": {"url": None, "opened": False, "code": None, "cancelled": False}}))
    press(page, AGY, "Use a terminal instead")
    page.wait_for_function("window.__calls.some(([c]) => c === 'signin_terminal')")
    page.wait_for_timeout(60)
    before = page.evaluate(asked)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    tell(page, book(rows(agy={"state": "out"})))
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    back = page.evaluate(asked) - before
    tell(page, book())
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    wall.check([back, page.evaluate(asked) - before] == [2, 2], "each return from a terminal asks, until the login came through", [back, page.evaluate(asked) - before])
    page.close()

    why = "The sign-in script is not installed. Run: fleet install"
    page = open_settings(wall, 1920, 1000, init=init(book([], at=None, failed=why)))
    page.wait_for_selector("#row-account-signin-all .signin")
    page.wait_for_timeout(wall_suite.SETTLE_MS)
    m = row(page, "signin-all")
    wall.check((m["state"], m["more"], m["acts"], m["shown"]) == ("Could not check", why, ["Check again"], True), "a first check that failed says why on a row of its own", m)
    left = page.evaluate("""() => ['.settings-row-label', '.settings-row-desc'].map((q) => {
      const text = document.createRange();
      text.selectNodeContents(document.querySelector(`#row-account-signin-all ${q}`));
      return Math.round(text.getBoundingClientRect().left);
    })""")
    wall.check(left[0] == left[1], "with no icon, its name starts where its words do", left)
    shot(page, "check-failed", "signin-all")
    tell(page, book())
    page.wait_for_selector("#row-account-signin-all", state="hidden")
    wall.check(row(page, AGY)["state"] == "Signed in", "which goes with the first answer", None)
    page.close()


def the_phone_has_none_of_it(wall):
    """The phone wall, from its real server: no sign-in, none asked for, and no address."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "klepsydra").mkdir()
        (tmp / "fleet.json").write_text((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
        phone_suite.write_reading(tmp / "klepsydra", phone_suite.PERSONAL, "Personal", {"five_hour": (18, 5000)})
        proc, addr = phone_suite.start_server(tmp / "fleet.json")
        try:
            page = wall.browser.new_page(viewport={"width": 390, "height": 844})
            asked, said = [], []
            page.on("request", lambda r: asked.append(r.url))
            page.on("console", lambda m: said.append(m.text))
            page.goto(f"http://{addr}/")
            page.wait_for_selector(".card")
            page.wait_for_selector(".limit-rows > *")
            wall.check(page.locator(".signin, .ny-login").count() == 0, "the phone draws no sign-in", None)
            wall.check(not any("signin" in u and not u.endswith("/fleet/signin.js") for u in asked), "and asks for none", asked[-5:])
            wall.check(not any("signin" in s for s in said), "nor complains of it", said)
            page.close()
        finally:
            proc.kill()


CASES = (
    every_state,
    a_github_sign_in,
    a_claude_sign_in,
    the_list_leads_to_a_sign_in,
    names_only_while_held,
    a_finger_that_lifts_hides_the_name,
    a_held_button_stays_put,
    signing_out_asks_first,
    needs_you_and_search,
    checks_are_asked_for,
    the_phone_has_none_of_it,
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
