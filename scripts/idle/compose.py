"""Heph's whole figure for his card (klepsydra#388), from the keyed lit square loop (key.py).

The square take (kourai-khryseai heph-idle-take1-square.mp4, keyed, coloured from
heph-idle-take1-lit-square.mp4) frames him whole: the arm he leans on the oar with, the hammer
on the anvil, down to his knees. AJ picked this framing (12-04, "full width: arm on the oar"),
cropped only to the figure's own width, and the card shows all of it: he stands over the card's
top and left edges, never cut by them (.claude/skill-context.md, ## design). Its start moves to
an eyes-open frame. Embers rise from the anvil and one spark burst leaps off the hammer, all
periodic in the loop's 62 frames so the loop stays seamless. The frame's right edge (the anvil)
and its foot (his knees and the forge) fade out, so no straight cut shows wherever the card's
foot falls; the nameplate stands past the frame. Then encode both copies and the poster:

    uv run --no-project --with numpy --with pillow python -I compose.py KEYED/ OUT/
    ffmpeg -framerate 24 -i OUT/2x/%03d.png -c:v libvpx-vp9 -pix_fmt yuva420p -b:v 0 -crf 30 \
      -auto-alt-ref 0 -g 62 -row-mt 1 -an hephaestus-idle.webm
    ffmpeg -framerate 24 -i OUT/1x/%03d.png -c:v libvpx-vp9 -pix_fmt yuva420p -b:v 0 -crf 30 \
      -auto-alt-ref 0 -g 62 -row-mt 1 -an hephaestus-idle-1x.webm
    python -I -c "from PIL import Image; Image.open('OUT/2x/000.png').save('hephaestus-idle.webp', quality=90, alpha_quality=100, method=6)"

The 1x copy is for a display at 1x, up to 125% of its size (idle.js): Chromium decodes VP9's
alpha in software, so a quarter of the pixels is a quarter of that work.
"""

import math
import pathlib
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SRC, DST = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
N, START = 62, 32  # loop length; eyes-open first frame
# The crop in the square take: the arm on the oar at the left to the anvil's edge at the right,
# the top of the frame to its foot. Its aspect is every copy's (and kourai.json's "stand").
X0, X1, Y0, Y1 = 20, 638, 0, 640
W, H = X1 - X0, Y1 - Y0
SIZES = {"2x": (564, 584), "1x": (282, 292)}
# The ember and spark constants below are in the tall take's pixels (#730's framing); the square
# take holds it at (236, 1) and 1 / 1.67 the scale (matched by template, score 0.97).
OX, OY, TALL = 236 - X0, 1 - Y0, 1.67
K = 2.4 / TALL  # the constants' own size unit, in square-take pixels
rng = np.random.default_rng(388)


def at(x, y):
    """A tall-take point in crop coordinates."""
    return OX + x / TALL, OY + y / TALL


def ember_layer(f):
    """RGBA layer in crop coordinates (W x H)."""
    pts = []
    for e in EMBERS:
        age = (f - e["born"]) % N
        if age >= e["life"]:
            continue
        t = age / e["life"]
        y = e["y0"] - e["v"] * age
        x = e["x"] + e["drift"] * age + e["sway"] * math.sin(2 * math.pi * t + e["ph"])
        a = e["a"] * min(1.0, 4 * t) * (1 - t) ** 1.2
        pts.append((x, y, e["r"], a, e["hot"], None))
    for s in SPARKS:
        age = (f - BURST) % N
        if age >= s["life"]:
            continue
        t = age / s["life"]
        x = s["x0"] + s["vx"] * age
        y = BY + s["y0"] + s["vy"] * age + 0.5 * 0.8 * K * age * age
        back = max(age - 1.6, 0)
        tail = (
            s["x0"] + s["vx"] * back,
            BY + s["y0"] + s["vy"] * back + 0.4 * K * back**2,
        )
        pts.append((x, y, s["r"], (1 - t) ** 1.5, 1.0, tail))
    img = Image.new("RGBA", (W, H))
    glow = Image.new("RGBA", (W, H))
    dc, dg = ImageDraw.Draw(img), ImageDraw.Draw(glow)
    for x, y, r, a, hot, tail in pts:
        if y < -10 or y > H + 10:
            continue
        col = (255, int(150 + 90 * hot), int(40 + 120 * hot**2))
        if tail:
            dc.line([tail, (x, y)], fill=col + (int(255 * a),), width=max(1, round(r)))
        dc.ellipse([x - r, y - r, x + r, y + r], fill=col + (int(255 * a),))
        g = r * 4
        dg.ellipse([x - g, y - g, x + g, y + g], fill=(255, 130, 30, int(170 * a)))
    glow = glow.filter(ImageFilter.GaussianBlur(6 * K))
    return Image.alpha_composite(glow, img)


# Drawn in the same order and from the same seed as #730's, so the embers keep their rhythm.
EMBERS = []
for _ in range(20):
    born, life = int(rng.integers(0, N)), int(rng.integers(34, 56))
    x, y0 = at(float(rng.uniform(380, 600)), float(rng.uniform(800, 890)))
    EMBERS.append(
        dict(
            born=born,
            life=life,
            x=x,
            y0=y0,
            v=float(rng.uniform(3.4, 5.4)) * K,
            drift=float(rng.uniform(-0.6, 0.3)) * K,
            sway=float(rng.uniform(4, 12)) * K,
            ph=float(rng.uniform(0, 6.28)),
            r=float(rng.uniform(2.4, 4.0)) * K,
            a=float(rng.uniform(0.75, 1.0)),
            hot=float(rng.uniform(0.2, 1.0)),
        )
    )
BURST = 18
BY = at(0, 690)[1]  # the hammer's head
SPARKS = []
for _ in range(22):
    ang = math.radians(rng.uniform(-135, -45))
    sp = rng.uniform(11, 21) * K
    SPARKS.append(
        dict(
            x0=at(float(rng.uniform(566, 596)), 0)[0],
            y0=float(rng.uniform(-14, 14)) / TALL,
            vx=float(sp * math.cos(ang)),
            vy=float(sp * math.sin(ang)),
            life=int(rng.integers(12, 20)),
            r=float(rng.uniform(2.2, 3.4)) * K,
        )
    )
assert all(BURST + s["life"] < N for s in SPARKS)

yy = np.arange(H, dtype=np.float32)[:, None]
xx = np.arange(W, dtype=np.float32)[None, :]
# The frame's cut edges fade to nothing: the anvil at the right, his knees and the forge at the
# foot (the card's foot may fall below it), and a sliver at the left. The top is open backdrop.
EDGE_FADE = {"left": 8, "right": 28, "foot": 72}
clear = np.clip(xx / EDGE_FADE["left"], 0, 1) * np.clip(
    (W - 1 - xx) / EDGE_FADE["right"], 0, 1
)
clear = clear * np.clip((H - 1 - yy) / EDGE_FADE["foot"], 0, 1) ** 1.4
for name in SIZES:
    (DST / name).mkdir(parents=True, exist_ok=True)
for i in range(N):
    src = (
        Image.open(SRC / f"{(START + i) % N + 1:03d}.png")
        .convert("RGBA")
        .crop((X0, Y0, X1, Y1))
    )
    frame = np.asarray(Image.alpha_composite(src, ember_layer(i))).astype(np.float32)
    frame[..., 3] *= clear
    frame = Image.fromarray(frame.round().astype(np.uint8), "RGBA")
    for name, size in SIZES.items():
        frame.resize(size, Image.LANCZOS).save(DST / name / f"{i:03d}.png")
print("ok", N, "frames", SIZES)
