"""The hidden box and Pour in a real browser (#1000), played by real clicks and keys on the real phone wall server, whose
engine deals the boards and gives the hints.

    uv run -q --no-project --with playwright python -I scripts/test_games_browser.py [CASE...]

Needs what test_phone_browser.py and test_wall_browser.py need. The engine's own answer to a board is played through the page: that the page's
rules (games/rules.js) and the engine's (pour.rs) agree is seen, not said.
"""

import functools
import http.server
import json
import os
import pathlib
import sys
import tempfile
import threading

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import browser_suite  # noqa: E402
import test_phone_browser as phone  # noqa: E402
import test_wall_browser as wall_suite  # noqa: E402
from test_phone_browser import wait_until  # noqa: E402

LARGE = {"lessons": 3, "tab": "large", "boards": {"large": {"number": 300}}}
SHOT = os.environ.get("KLEPSYDRA_GAMES_SHOT")  # a path stem: the box in the app, in both schemes
SMALL = {"lessons": 3, "tab": "small", "boards": {"small": {"number": 12}}}
# Counts the frames the page asks for, and notes how soon after a press the next one is drawn.
FRAMES = """(() => {
  const ask = requestAnimationFrame;
  window.__frames = 0; window.__waits = [];
  window.requestAnimationFrame = (f) => ask((t) => { window.__frames += 1; f(t); });
  addEventListener('pointerdown', () => { const at = performance.now(); ask(() => window.__waits.push(performance.now() - at)); }, true);
})()"""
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
        page.goto(f"http://{self.addr}/")
        wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
        wait_until(page, "document.querySelector('[data-view=\"day\"]')?.checkVisibility()", 5)
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        wait_until(page, "document.querySelector('.still-pool').checkVisibility()", 5)
        return page

    def play(self, *size, **more):
        """A page with the box open and a board on it."""
        page = self.page(*size, **more)
        page.locator(".still-pool").click()
        wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
        return page

    def done(self, page, what):
        self.check(not page.wrong, f"{what}: the page said no error", page.wrong)
        page.context.close()


def state(page):
    return page.evaluate(STATE)


def told(page, words):
    """Whether a screen reader hears `words`: the live region of the box holds them."""
    return wait_until(page, f"[...document.querySelectorAll('#box [aria-live], #box [role=status]')].some((e) => e.textContent.includes({json.dumps(words)}))", 5)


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
    page.locator(".still-pool").click()
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
    sizes = []
    for n in range(3):
        s = state(page)
        sizes.append(len(s["jars"]))
        t.check(s["foot"] == "" and s["tab"] is None, f"board {n + 1} explains itself with no words", s)
        solve(page, way(page, "lesson", n))
        t.check(wait_until(page, "document.querySelector('.box-word')", 12), f"board {n + 1} is solved")
        s = state(page)
        t.check(s["foot"] == "Solved Next board Score", "Solved stands alone, the score one tap away", s["foot"])
        page.get_by_text("Next board").click()
        wait_until(page, "!document.querySelector('.box-word')", 5)
    page.wait_for_timeout(300)
    s = state(page)
    t.check(sizes == sorted(sizes) and s["tab"] == "Small" and s["kept"]["lessons"] == 3, "then the first small board", [sizes, s["tab"], s["kept"]["lessons"]])
    t.done(page, "first time")


def fast_hands(t):
    """A whole large board tapped as fast as it goes: no tap is lost, though pours are still under way over the jars."""
    page = t.play(1920, 1080, box=LARGE)
    pours = way(page, "large", 300)
    solve(page, pours[:5])
    t.check(state(page)["kept"]["boards"]["large"]["pours"] == 5, "ten taps at once make five pours", state(page)["kept"]["boards"]["large"]["pours"])
    solve(page, pours[5:])
    s = state(page)
    t.check(s["kept"]["boards"]["large"]["pours"] == len(pours) and s["kept"]["tally"] == {"large": {"solved": 1, "fewest": 1}}, "the engine's way solves it by the page's rules", s["kept"]["tally"])
    t.check(wait_until(page, "document.querySelector('.box-word')", 30), "the picture catches up")
    t.check(state(page)["served"] == 8, "every guest has their drink", state(page)["served"])
    waits = page.evaluate("window.__waits")
    t.check(sorted(waits)[len(waits) * 9 // 10] < 100, "something moves within 100 ms of a tap", [round(max(waits)), len(waits)])
    at = page.get_by_text("Next board").bounding_box()
    page.get_by_text("Score", exact=True).click()
    t.check(f"{len(pours)} pours, the fewest there can be, so the wreaths are gold." in state(page)["foot"], "the score", state(page)["foot"])
    t.check(page.get_by_text("Next board").bounding_box() == at, "nothing moves for it")
    page.wait_for_timeout(5000)
    before = page.evaluate("window.__frames")
    page.wait_for_timeout(1000)
    t.check(page.evaluate("window.__frames") - before <= 2, "a still board asks for no frame, nor does the wall behind it", page.evaluate("window.__frames") - before)
    t.done(page, "fast hands")


def keys_only(t):
    """The whole game with no pointer; Escape puts the jar down before it shuts the box, and the board is kept."""
    page = t.page(box=SMALL)
    page.locator(".still-pool").focus()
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
    wait_until(page, "document.querySelector('.still-pool')", 10)
    page.evaluate("document.querySelector('.still-pool').click()")
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
    t.check(state(page)["jars"] == after, "after a restart of the page too")
    for a, b in pours[1:]:
        page.keyboard.press(str(a + 1))
        page.keyboard.press(str(b + 1))
    wait_until(page, "document.querySelector('.box-word')", 20)
    s = state(page)
    t.check(s["focus"] == "Next board" and s["said"] == "Solved", "solved by keys, the next board is one press away", [s["focus"], s["said"]])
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
    wait_until(page, "document.querySelector('.box-foot').innerText.includes('cannot be solved')", 5)
    page.keyboard.press("Escape")
    page.locator(".still-pool").click()
    page.wait_for_timeout(300)
    t.check(state(page)["foot"].startswith("From here it cannot be solved. Back to where it can"), "and it still says so when the box opens again", state(page)["foot"])
    words = "From here it cannot be solved."
    careless(page)
    page.get_by_role("button", name="Hint").click()
    wait_until(page, f"document.querySelector('.box-foot').innerText.startsWith('{words}')", 5)
    page.get_by_role("button", name="Undo").first.click()
    t.check(state(page)["foot"].startswith(words), "undone to a board a hint gave up on before, it says so again", state(page)["foot"])
    careless(page)
    careless(page)
    page.get_by_role("button", name="Hint").click()
    wait_until(page, f"document.querySelector('.box-foot').innerText.startsWith('{words}')", 5)
    page.get_by_text("Back to where it can").click()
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
    page.get_by_role("button", name="Hint").click()
    t.check(wait_until(page, "document.querySelector('.box-foot').innerText.includes('cannot be solved')", 5), "the hint says it", state(page)["foot"])
    page.get_by_text("Back to where it can").click()
    page.wait_for_timeout(600)
    back = state(page)["kept"]["boards"]["large"]["jars"]
    t.check(back != lost and way(page, jars=back) is not None, "and leads back to a board that can be")
    page.get_by_role("button", name="Undo").click()
    t.check(state(page)["kept"]["boards"]["large"]["jars"] == lost, "undo takes the way back")
    page.get_by_role("button", name="Hint").click()
    wait_until(page, "document.querySelector('.box-foot').innerText.includes('cannot be solved')", 5)
    page.route("**/pour/answer/*", lambda r: r.abort())
    page.get_by_text("Back to where it can").click()
    t.check(wait_until(page, "document.querySelector('.box-foot').innerText.includes('did not come')", 5), "a way back that does not come says so", state(page)["foot"])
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
    page.locator(".still-pool").click()
    page.wait_for_timeout(400)
    s = state(page)
    t.check(s["pause"] is None and s["asked"] == "3 need you" and page.evaluate("!document.querySelector('.box-head').inert"), "opened again, one who still waits is only counted", [s["pause"], s["asked"]])
    page.keyboard.press("Escape")  # the picked jar goes down
    page.keyboard.press("Escape")
    t.fleet(0)
    phone.served_when(t.addr, "/fleet.json", lambda f: not [s for s in f["sessions"] if s["status"] == "needs_you"])
    page.wait_for_timeout(500)
    page.locator(".still-pool").click()
    page.wait_for_timeout(400)
    s = state(page)
    t.check(s["pause"] is None and page.evaluate("!document.querySelector('.box-head').inert"), "and one answered while it was shut leaves no card", s["pause"])
    t.done(page, "someone asks")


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
    for w, h in ((1920, 1080), (1280, 720), (960, 600), (390, 844), (360, 640), (844, 390)):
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
    """Today's board is the same for the whole day, ends without a push to the next, and the switches are kept."""
    page = t.play(box=SMALL)
    page.get_by_role("radio", name="Today").click()
    page.wait_for_timeout(500)
    number = state(page)["kept"]["boards"]["day"]["number"]
    first = state(page)["jars"]
    t.check(number == page.evaluate("(() => { const d = new Date(); return d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate(); })()"), "its number is the date", number)
    solve(page, way(page, "middle", number))
    wait_until(page, "document.querySelector('.box-word')", 20)
    t.check(state(page)["foot"] == "Solved Close Another board Score", "it ends there", state(page)["foot"])
    page.get_by_role("radio", name="Small").click()
    page.wait_for_timeout(400)
    page.get_by_role("radio", name="Today").click()
    page.wait_for_timeout(400)
    t.check(state(page)["foot"].startswith("Solved") and state(page)["jars"] != first, "solved it stays")
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("menuitemcheckbox", name="Symbols").click()
    t.check(state(page)["kept"]["symbols"] is False, "a switch is kept")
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
    t.check(state(page)["foot"].startswith("Nothing is left to pour here."), "a dead board says so when it is opened again", state(page)["foot"])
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
    half = {"lessons": 3, "tab": "day", "boards": {"small": {"number": 12}}}
    page = t.play(box=half)
    today = state(page)["kept"]["boards"]["day"]["number"]
    kept, last = nearly(page, "middle", today)
    a, b = way(page, "small", 12)[0]
    page.get_by_role("radio", name="Small").click()
    page.wait_for_timeout(400)
    solve(page, [(a, b)])
    mine = state(page)["jars"]
    page.evaluate("(day) => { const k = JSON.parse(localStorage['klepsydra.box']); k.boards.day = day; k.tab = 'day'; sessionStorage.next = JSON.stringify(k); }", kept)
    page.context.add_init_script("if (sessionStorage.next) { localStorage['klepsydra.box'] = sessionStorage.next; sessionStorage.removeItem('next'); }")
    page.reload()
    wait_until(page, "document.querySelectorAll('.card').length > 0", 15)
    page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
    page.locator(".still-pool").click()
    wait_until(page, "document.querySelectorAll('.box-jar').length > 0", 10)
    solve(page, [(last + 1, last)])
    page.wait_for_timeout(150)
    page.keyboard.press("Escape")
    page.locator(".still-pool").click()
    page.wait_for_timeout(300)
    t.check(state(page)["foot"].startswith("Solved Close Another board Score"), "solved and shut at once, it says so when it opens again", state(page)["foot"])
    page.get_by_text("Another board").click()
    page.wait_for_timeout(600)
    s = state(page)
    t.check(s["tab"] == "Small" and s["jars"] == mine, "another board is the one half played", s["foot"])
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
    for _ in range(4):
        page.get_by_text("Score", exact=True).click()
        page.keyboard.press("Escape")
        s = state(page)
        t.check(s["open"] and "pours" not in s["foot"], "Escape folds the score first", s["foot"])
    t.check(state(page)["kept"]["left"] == {}, "a solved board keeps none behind it", state(page)["kept"]["left"])
    page.keyboard.press("Escape")
    t.check(not state(page)["open"], "then it shuts the box")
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
    t.check(s["tab"] == "Small" and len(s["jars"]) == 6 and s["foot"].startswith("Solved Next board"), "one kept stays, though the other comes after all", [s["tab"], s["foot"]])
    for _ in range(2):
        page.keyboard.press("Escape")
        page.locator(".still-pool").click()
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
    page.locator(".still-pool").click()
    wait_until(page, "document.querySelector('.box-foot')?.innerText.startsWith('No board came')", 5)
    page.get_by_role("radio", name="Middle").click()
    wait_until(page, f"{foot}.startsWith('No board came')", 5)
    page.keyboard.press("Escape")
    page.unroute("**/pour/*/*")
    page.locator(".still-pool").click()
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
    page.locator(".still-pool").click()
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
    page.locator(".still-pool").click()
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
    page = t.play(box={"lessons": -1, "tab": "small", "boards": {"small": {"number": -4}}})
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
    page.locator(".still-pool").click()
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


# The words on screen under 4.5:1, by WCAG 2's formula; colors through a canvas, which reads every notation.
FAINT = """() => {
  const g = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
  const over = (colors) => { g.clearRect(0, 0, 1, 1); for (const c of colors) { g.fillStyle = c; g.fillRect(0, 0, 1, 1); } return [...g.getImageData(0, 0, 1, 1).data].slice(0, 3); };
  const light = (rgb) => rgb.map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
  const box = document.getElementById('box'), faint = [];
  for (const e of box.querySelectorAll('.box-title, .box-tab, .box-act, .box-go, .box-name, .box-say, .box-acts button')) {
    if (!e.checkVisibility() || !e.textContent || e.getAttribute('aria-disabled') === 'true') continue;
    const grounds = [];
    for (let up = e; up && up !== box.parentElement; up = up.parentElement) grounds.unshift(getComputedStyle(up).backgroundColor);
    const [a, b] = [light(over([...grounds, getComputedStyle(e).color])), light(over(grounds))];
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < 4.5) faint.push([e.textContent, ratio.toFixed(2)]);
  }
  return faint;
}"""


def in_the_app(t):
    """In the app the boards come by command, "?" lists the keys of Pour alone, and a wall's key does nothing behind it."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(wall_suite.Quiet, directory=str(phone.ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    lesson = {"jars": [[0, 0, 1, 1], [1, 1, 0, 0], []], "length": 3}
    answers = f"window.__answers = {{ pour_board: () => ({json.dumps(lesson)}), pour_answer: () => [[0, 2], [1, 0], [2, 1]] }};"
    for scheme in ("dark", "light"):
        page = wall_suite.open_app(wall_suite.Wall(t.browser, server.server_address[1]), 1920, 1080, scheme=scheme, init=answers)
        page.evaluate("document.querySelector('[data-view=\"day\"]').click()")
        wait_until(page, "document.querySelector('.still-pool').checkVisibility()", 5)
        page.locator(".still-pool").click()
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
        t.check(state(page)["open"] and page.evaluate("document.querySelector('.still-pool').checkVisibility()"), "the wall's own keys do nothing behind it")
        page.keyboard.press("h")
        wait_until(page, "document.querySelector('.box-foot').innerText", 5)
        t.check(page.evaluate("window.__calls.find(([c]) => c === 'pour_answer')")[1] == {"jars": "0011-1100-"}, "a hint asks with the jars as they stand")
        faint = page.evaluate(FAINT)
        t.check(faint == [], f"{scheme}: every word of the box is 4.5:1 or more on its ground", faint)
        solve(page, [[0, 2], [1, 0], [2, 1]])
        wait_until(page, "document.querySelector('.box-go')", 8)
        page.locator(".box-go").hover()
        faint = page.evaluate(FAINT)
        t.check(faint == [], f"{scheme}: and so is the way on under a pointer", faint)
        if SHOT:
            page.screenshot(path=f"{SHOT}-{scheme}.png")
        page.close()
    server.shutdown()


CASES = [first_time, fast_hands, keys_only, lost_board, someone_asks, every_size, no_motion, day_board, quick_changes, nothing_lost, late_boards, bad_days, in_the_app]


def main() -> int:
    only = sys.argv[1:]
    unknown = set(only) - {c.__name__ for c in CASES}
    if unknown:
        raise SystemExit(f"no such case: {', '.join(sorted(unknown))}")
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("KLEPSYDRA_CHROME") or None)
        run = Table(browser, pathlib.Path(tmp))
        try:
            for case in CASES:
                if not only or case.__name__ in only:
                    print(case.__name__)
                    case(run)
        finally:
            run.server.kill()
        browser.close()
    return browser_suite.verdict(run.passed, run.failed)


if __name__ == "__main__":
    browser_suite.boxed()
    sys.exit(main())
