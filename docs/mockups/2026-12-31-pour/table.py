"""Tables to play at: browser pages that take only clicks and keys and give back only pictures.

Open tables, all in one browser, each `NAME=URL` or `NAME@390x844=URL`:
    fleet heavy uv run -q --no-project --with playwright python -I table.py open north=file:///...
Then, from any other shell, act and look (each call prints the path of a new picture):
    python3 -I table.py north look
    python3 -I table.py north click 300 420 click 500 420
    python3 -I table.py north key Tab key Enter
    python3 -I table.py north wait 2
    python3 -I table.py north end       (closes it; the page's own log is kept beside the pictures)
Actions in one call follow each other at once, as a quick player's would.
"""

import json
import os
import pathlib
import selectors
import socket
import sys
import time

ROOT = pathlib.Path(os.environ.get("TABLES", "/tmp/claude-tables"))
IDLE_S = 900  # tables nobody plays at close by themselves


class Table:
    def __init__(self, browser, spec):
        name, self.url = spec.split("=", 1)
        self.name, _, size = name.partition("@")
        w, h = (int(v) for v in (size or "1280x800").split("x"))
        self.home = ROOT / self.name
        self.home.mkdir(parents=True, exist_ok=True)
        self.door = self.home / "door"
        self.door.unlink(missing_ok=True)
        self.errors, self.shots, self.began = [], 0, time.monotonic()
        self.page = browser.new_page(viewport={"width": w, "height": h}, has_touch=w < 600)
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.url)
        self.ear = socket.socket(socket.AF_UNIX)
        self.ear.bind(str(self.door))
        self.ear.listen()

    def do(self, acts):
        page = self.page
        while acts:
            act = acts.pop(0)
            if act == "click":
                page.mouse.click(float(acts.pop(0)), float(acts.pop(0)))
            elif act == "key":
                page.keyboard.press(acts.pop(0))
            elif act == "wait":
                page.wait_for_timeout(min(float(acts.pop(0)), 10) * 1000)
            elif act == "end":
                return self.close()
            elif act != "look":
                return f"no such action: {act}"
        page.wait_for_timeout(900)
        self.shots += 1
        shot = self.home / f"{self.shots:03}.png"
        page.screenshot(path=shot)
        return str(shot)

    def close(self):
        log = self.page.evaluate("globalThis.LOG ?? []")
        (self.home / "log.json").write_text(json.dumps({"seconds": round(time.monotonic() - self.began), "errors": self.errors, "log": log}))
        self.page.close()
        self.ear.close()
        self.door.unlink(missing_ok=True)
        self.page = None
        return "closed"


def serve(specs):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p, selectors.DefaultSelector() as doors:
        browser = p.chromium.launch()
        tables = [Table(browser, s) for s in specs]
        for t in tables:
            doors.register(t.ear, selectors.EVENT_READ, t)
        print("open", flush=True)
        while any(t.page for t in tables):
            ready = doors.select(IDLE_S)
            if not ready:
                for t in tables:
                    if t.page:
                        t.close()
            for key, _ in ready:
                t = key.data
                c, _ = t.ear.accept()
                with c:
                    acts = json.loads(c.makefile().readline())
                    if "end" in acts:
                        doors.unregister(t.ear)
                    try:
                        out = t.do(acts)
                    except Exception as e:  # a wrong key or number is the player's to see, and the table stays open
                        out = f"that did not work: {str(e).splitlines()[0]}"
                    c.sendall(f"{out}\n".encode())
        browser.close()


def act(name, acts):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(str(ROOT / name / "door"))
        s.sendall((json.dumps(acts) + "\n").encode())
        print(s.makefile().read(), end="")


if __name__ == "__main__":
    if sys.argv[1] == "open":
        serve(sys.argv[2:])
    else:
        act(sys.argv[1], sys.argv[2:] or ["look"])
