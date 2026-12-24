"""Temporary (#659): how often a wall page's first screenshot fails, with Playwright's new surface on and off."""
import collections
import functools
import http.server
import os
import pathlib
import subprocess
import sys
import threading

ROOT = pathlib.Path(__file__).resolve().parent.parent


def probe(tries):
    from playwright.sync_api import sync_playwright

    quiet = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    said = collections.Counter()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for when in ("commit", "load"):
            for _ in range(tries):
                page = browser.new_page(viewport={"width": 1920, "height": 1000})
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/src/wall.html?demo=16", wait_until=when)
                try:
                    page.screenshot(clip={"x": 5, "y": 5, "width": 1, "height": 1})
                    said[when, "ok"] += 1
                except Exception as exc:
                    said[when, str(exc).splitlines()[0]] += 1
                page.close()
        browser.close()
    server.shutdown()
    for k, n in sorted(said.items()):
        print(f"PROBE legacy={os.environ.get('PLAYWRIGHT_LEGACY_SCREENSHOT', 'unset')} {k[0]}: {n} {k[1]}", flush=True)


if len(sys.argv) > 1:
    probe(int(sys.argv[1]))
else:
    for legacy in (None, "1", None, "1"):
        env = {k: v for k, v in os.environ.items() if k != "PLAYWRIGHT_LEGACY_SCREENSHOT"} | ({"PLAYWRIGHT_LEGACY_SCREENSHOT": legacy} if legacy else {})
        subprocess.run([sys.executable, "-I", __file__, "200"], env=env, check=True)
