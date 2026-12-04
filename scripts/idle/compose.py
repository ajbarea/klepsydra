"""Heph standing in the card's band (klepsydra#388), from the keyed tall loop (key.py).

The tall take (kourai-khryseai heph-idle-take1-tall.mp4, 640x1066) frames him head to hips at
twice the square take's detail. Its start moves to an eyes-open frame; the crop runs from his
hair to his hand on the hammer, the band's foot, where the card's body covers him. Embers rise
from the anvil and one spark burst leaps off the hammer, all periodic in the loop's 62 frames so
the loop stays seamless. The nameplate stands beside him; the embers, bright points that would
break up its letters, fade out before it. Then encode:

    uv run --no-project --with numpy --with pillow python -I compose.py KEYED/ OUT/
    ffmpeg -framerate 24 -i OUT/%03d.png -c:v libvpx-vp9 -pix_fmt yuva420p -b:v 0 -crf 30 \
      -auto-alt-ref 0 -g 62 -row-mt 1 -an hephaestus-idle.webm
    ffmpeg -framerate 24 -i OUT/%03d.png -vf scale=216:304:flags=lanczos -c:v libvpx-vp9 \
      -pix_fmt yuva420p -b:v 0 -crf 30 -auto-alt-ref 0 -g 62 -row-mt 1 -an hephaestus-idle-1x.webm
    python -I -c "from PIL import Image; Image.open('OUT/000.png').save('hephaestus-idle.webp', quality=90, alpha_quality=100, method=6)"

The 1x copy is for a display at 1x: Chromium decodes VP9's alpha in software, so a quarter of
the pixels is a quarter of that work.
"""

import math
import pathlib
import sys
import numpy as np
from PIL import Image, ImageFilter

SRC, DST = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
N, START = 62, 32  # loop length; eyes-open first frame
X0, Y0, EDGE = 0, 0, 900  # crop left and top; the band's foot (his hand on the hammer)
W = 640 - X0
# 2x the tall hero (216 x 304 css px: wall.css's hero --fig and --fig-w), at the crop's aspect; the
# short and Split heroes show the same frames smaller.
OUT_W, OUT_H = 432, 608
# Crop coordinates past which the embers fade out: the frame's last 18 px on the right (the
# nameplate starts past the video) and below the name's top in the tall band (166 of 252 px);
# the fraction holds as the hero scales.
TEXT_X, TEXT_Y = 622, 645
# The tall take's pixels per square-take pixel: ember sizes and speeds follow it.
K = 2.4
rng = np.random.default_rng(388)


def ember_layer(f):
    """RGBA float layer in source coordinates (640 x EDGE-Y0)."""
    h = EDGE - Y0
    pts = []
    for e in EMBERS:
        age = (f - e["born"]) % N
        if age >= e["life"]:
            continue
        t = age / e["life"]
        y = e["y0"] - e["v"] * age
        x = (
            e["x"]
            + e["drift"] * age
            + e["sway"] * math.sin(2 * math.pi * (age / e["life"]) + e["ph"])
        )
        a = e["a"] * min(1.0, 4 * t) * (1 - t) ** 1.2
        pts.append((x, y, e["r"], a, e["hot"], None))
    for s in SPARKS:
        age = (f - BURST) % N
        if age >= s["life"]:
            continue
        t = age / s["life"]
        x = s["x0"] + s["vx"] * age
        y = BY + s["y0"] + s["vy"] * age + 0.5 * 0.8 * K * age * age
        px, py = (
            s["x0"] + s["vx"] * max(age - 1.6, 0),
            BY + s["y0"] + s["vy"] * max(age - 1.6, 0) + 0.4 * K * max(age - 1.6, 0) ** 2,
        )
        pts.append((x, y, s["r"], (1 - t) ** 1.5, 1.0, (px, py)))
    img = Image.new("RGBA", (W, h))
    glow = Image.new("RGBA", (W, h))
    from PIL import ImageDraw

    dc, dg = ImageDraw.Draw(img), ImageDraw.Draw(glow)
    for x, y, r, a, hot, tail in pts:
        if y < -10 or y > h + 10:
            continue
        col = (255, int(150 + 90 * hot), int(40 + 120 * hot**2))
        if tail:
            dc.line([tail, (x, y)], fill=col + (int(255 * a),), width=max(1, int(r)))
        dc.ellipse([x - r, y - r, x + r, y + r], fill=col + (int(255 * a),))
        g = r * 4
        dg.ellipse([x - g, y - g, x + g, y + g], fill=(255, 130, 30, int(170 * a)))
    glow = glow.filter(ImageFilter.GaussianBlur(6 * K))
    out = Image.alpha_composite(glow, img)
    return out


EMBERS = [
    dict(
        born=int(rng.integers(0, N)),
        life=int(rng.integers(34, 56)),
        x=float(rng.uniform(380, 600)),
        y0=float(rng.uniform(800, 890)),
        v=float(rng.uniform(3.4, 5.4)) * K,
        drift=float(rng.uniform(-0.6, 0.3)) * K,
        sway=float(rng.uniform(4, 12)) * K,
        ph=float(rng.uniform(0, 6.28)),
        r=float(rng.uniform(2.4, 4.0)) * K,
        a=float(rng.uniform(0.75, 1.0)),
        hot=float(rng.uniform(0.2, 1.0)),
    )
    for _ in range(20)
]
BURST, BY = 18, 690  # the hammer's head
SPARKS = []
for _ in range(22):
    ang = math.radians(rng.uniform(-135, -45))
    sp = rng.uniform(11, 21) * K
    SPARKS.append(
        dict(
            x0=float(rng.uniform(566, 596)),
            y0=float(rng.uniform(-14, 14)),
            vx=float(sp * math.cos(ang)),
            vy=float(sp * math.sin(ang)),
            life=int(rng.integers(12, 20)),
            r=float(rng.uniform(2.2, 3.4)) * K,
        )
    )
assert all(BURST + s["life"] < N for s in SPARKS)

h = EDGE - Y0
yy = np.arange(h, dtype=np.float32)[:, None]
xx = np.arange(W, dtype=np.float32)[None, :]
# The card's body shades him where he passes behind it.
shade = 1 - 0.42 * np.clip((yy - (h - 30)) / 30, 0, 1) ** 1.5
# No ember over the nameplate: a guard for a framing whose nameplate overlaps the frame. Here the
# nameplate stands past the video, so it only trims the last 18 px, already fading.
off_text = 1 - np.clip((xx - TEXT_X) / 12, 0, 1) * np.clip((yy - TEXT_Y) / 20, 0, 1)
# Every edge but the foot (where the card's body covers him) fades to nothing, so no straight
# cut ever shows: his arm past the card's left border, the smoke at the right, his hair at the top.
EDGE_FADE = {"top": 10, "left": 48, "right": 24}
clear = np.clip(yy / EDGE_FADE["top"], 0, 1) * np.ones_like(xx)
clear *= np.clip(xx / EDGE_FADE["left"], 0, 1) ** 1.3
clear *= np.clip((W - 1 - xx) / EDGE_FADE["right"], 0, 1)
DST.mkdir(exist_ok=True)
for i in range(N):
    src = np.asarray(Image.open(SRC / f"{(START + i) % N + 1:03d}.png")).astype(
        np.float32
    )[Y0:EDGE, X0:]
    src[..., :3] *= shade[..., None]
    fig = Image.fromarray(src.round().clip(0, 255).astype(np.uint8), "RGBA")
    embers = np.asarray(ember_layer(i)).astype(np.float32)
    embers[..., 3] *= off_text
    embers = Image.fromarray(embers.round().astype(np.uint8), "RGBA")
    frame = np.asarray(Image.alpha_composite(fig, embers)).astype(np.float32)
    frame[..., 3] *= clear
    frame = Image.fromarray(frame.round().astype(np.uint8), "RGBA")
    frame.resize((OUT_W, OUT_H), Image.LANCZOS).save(DST / f"{i:03d}.png")
print("ok", N, "frames", OUT_W, "x", OUT_H)
