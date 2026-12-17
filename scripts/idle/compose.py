"""A character's whole figure for its card (klepsydra#388, #831), from key.py's KEYED frames.

The square take frames the character whole; the card's crop (character.toml `crop`) is the
figure's own width, and the card shows all of it: the figure stands over the card's top and left
edges, never cut by them (.claude/skill-context.md, ## design). Heph's crop is AJ's (12-04, "full
width: arm on the oar"). The loop's first frame moves to `start`, an eyes-open frame. A character
with [embers] gets embers rising from its anvil and one spark burst off its hammer, all periodic
in the loop's frames so the loop stays seamless. The frame's cut edges fade out (`fade`), so no
straight cut shows wherever the card's foot falls; the nameplate stands past the frame. build.sh
runs it, with its pinned numpy and Pillow, and encodes the copies: compose.py NAME KEYED/ OUT/

The 1x copy is for a display at 1x, up to 125% of its size (idle.js): Chromium decodes VP9's
alpha in software, so a quarter of the pixels is a quarter of that work.
"""

import functools
import math
import pathlib
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # python -I adds no script dir
import character  # noqa: E402

# check_backdrop.py keeps its region clear of this filter's reach
RESIZE = Image.LANCZOS


class Field:
    """A character's embers and sparks, in its crop's pixels. Their sizes and speeds are in the
    tall take's pixels (#730's framing), which sits at embers.origin in the square at
    1 / embers.scale; they are drawn in the same order and from the same seed as #730's, so
    Heph's keep their rhythm."""

    def __init__(self, ch):
        e = ch.embers
        x0, y0, x1, y1 = ch.crop
        self.n, self.w, self.h, self.burst = ch.frames, x1 - x0, y1 - y0, e.burst
        self.ox, self.oy, self.tall = e.origin[0] - x0, e.origin[1] - y0, e.scale
        k = self.k = 2.4 / e.scale  # the constants' own size unit, in square-take pixels
        rng = np.random.default_rng(e.seed)
        ax0, ax1, ay0, ay1 = e.anvil
        self.embers = []
        for _ in range(20):
            born, life = int(rng.integers(0, ch.frames)), int(rng.integers(34, 56))
            x, y = self.at(float(rng.uniform(ax0, ax1)), float(rng.uniform(ay0, ay1)))
            self.embers.append(
                dict(
                    born=born,
                    life=life,
                    x=x,
                    y0=y,
                    v=float(rng.uniform(3.4, 5.4)) * k,
                    drift=float(rng.uniform(-0.6, 0.3)) * k,
                    sway=float(rng.uniform(4, 12)) * k,
                    ph=float(rng.uniform(0, 6.28)),
                    r=float(rng.uniform(2.4, 4.0)) * k,
                    a=float(rng.uniform(0.75, 1.0)),
                    hot=float(rng.uniform(0.2, 1.0)),
                )
            )
        hx0, hx1, hy = e.hammer
        self.by = self.at(0, hy)[1]  # the hammer's head
        self.sparks = []
        for _ in range(22):
            ang = math.radians(rng.uniform(-135, -45))
            sp = rng.uniform(11, 21) * k
            self.sparks.append(
                dict(
                    x0=self.at(float(rng.uniform(hx0, hx1)), 0)[0],
                    y0=float(rng.uniform(-14, 14)) / self.tall,
                    vx=float(sp * math.cos(ang)),
                    vy=float(sp * math.sin(ang)),
                    life=int(rng.integers(12, 20)),
                    r=float(rng.uniform(2.2, 3.4)) * k,
                )
            )
        if any(self.burst + s["life"] >= self.n for s in self.sparks):
            raise SystemExit(
                f"{ch.name}: a spark from frame {self.burst} outlives the loop's {self.n} frames"
            )

    def at(self, x, y):
        """A tall-take point in crop coordinates."""
        return self.ox + x / self.tall, self.oy + y / self.tall

    def layer(self, f):
        """RGBA layer in crop coordinates (w x h)."""
        n, k = self.n, self.k
        pts = []
        for e in self.embers:
            age = (f - e["born"]) % n
            if age >= e["life"]:
                continue
            t = age / e["life"]
            y = e["y0"] - e["v"] * age
            x = e["x"] + e["drift"] * age + e["sway"] * math.sin(2 * math.pi * t + e["ph"])
            a = e["a"] * min(1.0, 4 * t) * (1 - t) ** 1.2
            pts.append((x, y, e["r"], a, e["hot"], None))
        for s in self.sparks:
            age = (f - self.burst) % n
            if age >= s["life"]:
                continue
            t = age / s["life"]
            x = s["x0"] + s["vx"] * age
            y = self.by + s["y0"] + s["vy"] * age + 0.5 * 0.8 * k * age * age
            back = max(age - 1.6, 0)
            tail = (
                s["x0"] + s["vx"] * back,
                self.by + s["y0"] + s["vy"] * back + 0.4 * k * back**2,
            )
            pts.append((x, y, s["r"], (1 - t) ** 1.5, 1.0, tail))
        w, h = self.w, self.h
        img = Image.new("RGBA", (w, h))
        glow = Image.new("RGBA", (w, h))
        dc, dg = ImageDraw.Draw(img), ImageDraw.Draw(glow)
        for x, y, r, a, hot, tail in pts:
            if y < -10 or y > h + 10:
                continue
            col = (255, int(150 + 90 * hot), int(40 + 120 * hot**2))
            if tail:
                dc.line([tail, (x, y)], fill=col + (int(255 * a),), width=max(1, round(r)))
            dc.ellipse([x - r, y - r, x + r, y + r], fill=col + (int(255 * a),))
            g = r * 4
            dg.ellipse([x - g, y - g, x + g, y + g], fill=(255, 130, 30, int(170 * a)))
        glow = glow.filter(ImageFilter.GaussianBlur(6 * k))
        return Image.alpha_composite(glow, img)


@functools.lru_cache(maxsize=4)
def field(ch):
    """The character's embers, or None without [embers]."""
    return Field(ch) if ch.embers else None


def clear(ch):
    """The crop's alpha weight: its cut edges fade to nothing (left, right, foot); the top is
    open backdrop."""
    x0, y0, x1, y1 = ch.crop
    w, h = x1 - x0, y1 - y0
    left, right, foot = ch.fade
    yy = np.arange(h, dtype=np.float32)[:, None]
    xx = np.arange(w, dtype=np.float32)[None, :]
    c = np.clip(xx / left, 0, 1) * np.clip((w - 1 - xx) / right, 0, 1)
    return c * np.clip((h - 1 - yy) / foot, 0, 1) ** 1.4


def main(ch, src_dir, dst):
    if (n := len(list(src_dir.glob("*.png")))) != ch.frames:
        raise SystemExit(f"{src_dir}: {n} frames, the loop is {ch.frames}")
    sizes, fx, keep = ch.sizes, field(ch), clear(ch)
    for name in sizes:
        (dst / name).mkdir(parents=True, exist_ok=True)
    for i in range(ch.frames):
        src = (
            Image.open(src_dir / f"{(ch.start + i) % ch.frames + 1:03d}.png")
            .convert("RGBA")
            .crop(ch.crop)
        )
        if fx:
            src = Image.alpha_composite(src, fx.layer(i))
        frame = np.asarray(src).astype(np.float32)
        frame[..., 3] *= keep
        frame = Image.fromarray(frame.round().astype(np.uint8), "RGBA")
        for name, size in sizes.items():
            frame.resize(size, RESIZE).save(dst / name / f"{i:03d}.png")
    print("ok", ch.frames, "frames", sizes)


if __name__ == "__main__":
    main(character.load(sys.argv[1]), pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3]))
