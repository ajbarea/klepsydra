# /// script
# dependencies = ["playwright", "pillow"]
# ///
"""shots.py: the growing wall with 1 to 6 and 9 demo sessions, at 1920x1000 and 945x1000, and one sheet per width (about a minute).

    uv run shots.py KLEPSYDRA_CHECKOUT PICTURES_FOLDER
"""
import functools, http.server, io, json, pathlib, sys, threading
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright
ROOT = pathlib.Path(sys.argv[1]).resolve()  # a klepsydra checkout
SRC = pathlib.Path(__file__).resolve().parent
HERE = pathlib.Path(sys.argv[2]).resolve()  # where the pictures go
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
fix = json.loads((ROOT / "scripts/fixtures/fleet-demo.json").read_text())
S = fix["sessions"]; first = (0, 1, 3, 4, 6, 2, 9, 5, 10)
S = [json.loads(json.dumps(S[i])) for i in first] + [s for i, s in enumerate(S) if i not in first]
SAY = {0: "Filed as techne #182. The terminal colours are live: your fleet windows show the character's colour in the title bar. Next I hand the audit to Argos and wait for your word on the Bash rule.",
       1: "Seeds 1 to 3 of 5 are done on all four corpora. The median moved from 0.71 to 0.74 and the range narrowed, so figure 3 keeps its order. Seeds 4 and 5 are running; the bars are redrawn when they land.",
       2: "Moved the ten kourai voices to the front of the pool in src/keryx/voices.py. The pool test now checks the order and that no voice is listed twice. Next: the README table, then the gate.",
       3: "Two agents are drawing the laurel ring and the initial; the contrast sweep runs in a shell. I'll pick it up when they report."}
for i, t in SAY.items(): S[i]["said"] = None; S[i]["reply"] = {**(S[i].get("reply") or {"at": fix["at"] - 60}), "text": t}
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
css, js = (SRC / "grow.css").read_text(), (SRC / "grow.js").read_text().strip()
got = {}
def feed(n):
    f = json.loads(json.dumps({**fix, "sessions": S}))
    if n % 2 == 0: f["sessions"][0].update(status="working", reason=None)  # he asks on the odd walls and works on the even
    return f
with sync_playwright() as p:
    b = p.chromium.launch()
    for W, n, scheme, want in [(1920, 1, "dark", ""), (1920, 2, "dark", ""), (1920, 3, "dark", "left"), (1920, 3, "dark", "top"), (1920, 5, "dark", "left"), (1920, 5, "dark", "top"), (1920, 4, "dark", ""), (1920, 6, "dark", ""), (1920, 9, "dark", "")] + [(945, n, "dark", "") for n in (1, 2, 3, 4, 5, 6, 9)] + [(1920, 4, "light", "")]:
        g = b.new_page(viewport={"width": W, "height": 1000}, reduced_motion="reduce", color_scheme=scheme)
        g.set_default_timeout(90000)
        g.on("pageerror", lambda e: print("ERR", str(e)[:200]))
        sent = feed(n)
        g.route("**/fleet-demo.json", functools.partial(lambda body, r: r.fulfill(json=body), sent))
        g.goto(f"http://127.0.0.1:{srv.server_address[1]}/src/wall.html?demo={n}")
        g.wait_for_function(f"document.querySelectorAll('#wall > .card').length >= {n}")
        g.wait_for_timeout(900)
        g.add_style_tag(content=css)
        g.evaluate("document.fonts.ready.then(() => 1)")
        print(W, n, scheme, want, json.dumps(g.evaluate(js, [n, want])), flush=True)
        g.evaluate("Promise.all([...document.images].map((i) => i.decode().catch(() => {}))).then(() => 1)")
        g.wait_for_timeout(200)
        raw = g.screenshot(path=str(HERE / f"grow-{W}-{n}{want and chr(45) + want}-{scheme}.png"))
        got[W, n, scheme, want] = Image.open(io.BytesIO(raw)).convert("RGB")
        g.close()
    b.close()
got[1920, 6, "dark", ""].convert("L").save(HERE / "grow-1920-6-grey.png")  # his marks without colour
F = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 28)
for W, across, w in ((1920, 2, 1280), (945, 4, 640)):
    keys = [k for k in got if k[0] == W and k[2] == "dark"]; h = round(w * 1000 / W); rows = -(-len(keys) // across)
    s = Image.new("RGB", (across * (w + 24) + 24, rows * (h + 68) + 24), "#3a3a40"); d = ImageDraw.Draw(s)
    for i, k in enumerate(keys):
        x, y = 24 + (i % across) * (w + 24), 60 + (i // across) * (h + 68)
        d.text((x, y - 44), f"{k[1]} session{'s' if k[1] > 1 else ''}" + {"": "", "left": ": orchestrator down the left", "top": ": orchestrator across the top"}[k[3]], font=F, fill="#fff"); s.paste(got[k].resize((w, h), Image.LANCZOS), (x, y))
    s.save(HERE / f"sheet-{W}.png", optimize=True); print("sheet", W, s.size)

# Rule 2's own check: every wall as a small thumbnail, in colour and in grey.
keys = [k for k in got if k[2] == "dark"]; tile = [(k, got[k].resize((240 if k[0] == 1920 else 118, 125), Image.LANCZOS)) for k in keys]
s = Image.new("RGB", (16 + sum(max(118, t.width) + 16 for k, t in tile if k[0] == 1920), 16 + 4 * 157), "#3a3a40"); d = ImageDraw.Draw(s); f = F.font_variant(size=13)
for r, (W, grey) in enumerate(((1920, 0), (1920, 1), (945, 0), (945, 1))):
    x, y = 16, 24 + r * 157
    for k, t in tile:
        if k[0] == W:
            d.text((x, y - 17), f"{k[1]} {k[3]}", font=f, fill="#fff"); s.paste(t.convert("L").convert("RGB") if grey else t, (x, y)); x += t.width + 16
s.save(HERE / "sheet-thumbs.png"); print("thumbs", s.size)
