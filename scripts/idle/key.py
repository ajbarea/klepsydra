"""Stage and cut Heph's idle loop from its flat grey (55) take, keyed once for the whole loop.

The backdrop is static, so which pixels belong to it is decided once, from every frame
(klepsydra#783): a pixel is backdrop when it is near the grey in most frames and joins the
border, or fills an enclosed flat pocket above the anvil (between arm, smoke and torso). Inside that
one region, and in a thin band around it, each frame's alpha is a continuous difference matte
against the known grey, so a pixel changes only as much as its own colour does; the smoke's
purple unmixes the grey it lets through. Two outputs per frame:

- LIT: the opaque portrait, the grey replaced by the slate glow plus a faint cool rim along the
  silhouette (the lighting of kourai-khryseai's stage.py, the backdrop it keyed per frame).
- KEYED: the figure cut out (RGBA), its colour from LIT where opaque and un-mixed from the grey
  along the edge, so hair and smoke keep no grey fringe; compose.py builds the card from it.

Written once: STILL, white where the backdrop shows bare in every frame, eroded off the figure
(check_backdrop.py measures the shipped loops there), and COUNT, how many frames each pixel is
keyed whole. build.sh refuses a rebuild whose STILL or COUNT differs at all from the last one
(ratchet.py).

Exits 1 on #783's flicker, a hard per-frame decision: a step between frames that moves a
pixel's key far more than it moves the take.

    build.sh runs it: key.py RAW/ LIT/ KEYED/ STILL.png COUNT.png
"""

import pathlib
import sys

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

BG = 55.0
CENTER = np.array([78, 106, 127], np.float32)  # the glow behind the head
EDGE = np.array([47, 62, 83], np.float32)  # the lower edges
RIM = np.array([150, 185, 225], np.float32)
RIM_AMT = 0.22
NEAR = 10  # a pixel this close to the grey (max over channels) reads as bare backdrop
MOST = 0.5  # the share of frames it must read so to join the backdrop
STILL_ERODE = 3  # the check's region keeps this far off the figure and the smoke
ROW = 0.7  # enclosed pockets lie above this share of the height; below, the anvil's flat greys
KEYED = 0.9  # a pixel keyed at least this much is keyed whole
# a step may move a pixel's key by at most STEP per level the take moves, plus SLACK; the
# matte moves at most about 0.13 per level (0 left over on the take), a hard decision by 1
STEP, SLACK = 0.15, 0.1


def ramp(x, lo, hi):
    """0 at or below lo, 1 at or above hi, linear between."""
    return np.clip((x - lo) / (hi - lo), 0, 1)


def purpleness(im):
    """How purple a pixel is, 0..1, continuous in its colour so a fringe never flips."""
    R, G, B = im[..., 0], im[..., 1], im[..., 2]
    return ramp((R + B) / 2 - G, 20, 30) * ramp(B - G, 10, 20)


def stats(im):
    """Per frame (H, W, 3, uint8 or float): distance from the grey, saturation, purpleness."""
    im = im.astype(np.float32)
    return np.abs(im - BG).max(-1), im.max(-1) - im.min(-1), purpleness(im)


def regions(frames):
    """The loop's static regions from all its frames (N, H, W, 3 uint8):
    (backdrop, band, smoke zone, still)."""
    n_frames, h, w, _ = frames.shape
    near_n = np.zeros((h, w), np.int32)  # frames within NEAR of the grey
    bare = np.ones((h, w), bool)  # within NEAR in every frame
    purple = np.zeros((h, w), bool)  # clearly purple in some frame
    sats = np.empty((n_frames, h, w), np.uint8)
    for t, im in enumerate(frames):
        diff, sat, purp = stats(im)
        near_n += diff <= NEAR
        bare &= diff <= NEAR
        purple |= purp > 0.5
        sats[t] = sat.astype(np.uint8)
    near = near_n >= MOST * n_frames
    lab, n = ndimage.label(near)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    back = np.isin(lab, border[border > 0])
    idx = range(1, n + 1)
    # an enclosed piece is backdrop when it is flat (the median skips the frames the smoke
    # crosses) and not a speck
    flat = ndimage.mean(np.median(sats, 0), lab, idx)
    sizes, centres = ndimage.sum(near, lab, idx), ndimage.center_of_mass(near, lab, idx)
    for i, sz, (y, _x), s in zip(idx, sizes, centres, flat):
        if sz >= 120 and y < ROW * h and s < 8:
            back |= lab == i
    band = ndimage.binary_dilation(back, iterations=3)
    zone = ndimage.binary_dilation(purple, iterations=10)
    still = ndimage.binary_erosion(bare & back, iterations=STILL_ERODE, border_value=1)
    return back, band, zone, still


def greyness(im, band, zone):
    """Per frame: how much of each pixel is the backdrop's grey, 0..1."""
    diff, sat, purp = stats(im)
    near = ramp(40 - diff, 0, 40 - NEAR)  # 1 within NEAR of the grey, 0 past 40
    g = near * band
    gz = near * ramp(30 - sat, 0, 20)  # grey holes the smoke encloses
    mix = ramp(90 - sat, 0, 90) * ramp(70 - diff, 0, 60) * purp  # grey seen through it
    return np.where(zone, np.maximum(g, np.maximum(gz, mix)), g)


def backdrop(h, w):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    m = min(w, h)
    r = np.sqrt(
        ((xx - 0.5 * w) / (0.62 * m)) ** 2 + ((yy - 0.27 * h) / (0.78 * m)) ** 2
    )
    t = np.clip(r, 0, 1)[..., None] ** 1.4
    return CENTER * (1 - t) + EDGE * t


def rim(back):
    """The cool rim's weight: the figure's inside edge, stronger toward the top."""
    h = back.shape[0]
    fig = ~back
    edge = fig & ~ndimage.binary_erosion(fig, iterations=4)
    blur = Image.fromarray((edge * 255).astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(3)
    )
    yy = np.arange(h, dtype=np.float32)[:, None]
    return (
        np.asarray(blur).astype(np.float32)
        / 255
        * fig
        * np.clip(1.2 - yy / h, 0, 1)
        * RIM_AMT
    )


def light(im, g, plate, rimw):
    """The slate glow where the key shows the backdrop, the cool rim only on the figure itself:
    a band pixel bare in a frame takes no rim there."""
    out = im + g[..., None] * (plate - BG)
    return out + (rimw * (1 - g))[..., None] * (RIM - out) * 0.6


def cut(im, g, lit):
    """RGBA: the grey un-mixed from the edge, LIT's colour where the figure is opaque."""
    a = np.clip(1 - g, 0, 1)[..., None]
    fg = np.where(a > 0.02, (im - (1 - a) * BG) / np.maximum(a, 0.02), 0)
    w = np.clip((a - 0.9) / 0.08, 0, 1)
    fg = w * lit + (1 - w) * np.clip(fg, 0, 255)
    return np.dstack([fg, a * 255])


def u8(x):
    return np.clip(x, 0, 255).round().astype(np.uint8)


def amplified(raw0, raw1, g0, g1):
    """Pixels whose key moves between two frames by far more than the take does: a hard
    per-frame decision, in the portrait's colour and the card's alpha alike."""
    d_raw = np.abs(raw1.astype(np.float32) - raw0).max(-1)
    return np.abs(g1 - g0) > STEP * d_raw + SLACK


def main(src, lit_dir, keyed_dir, still_png, count_png):
    files = sorted(src.glob("*.png"))
    if not files:
        raise SystemExit(f"{src}: no frames to key")
    frames = np.stack([np.asarray(Image.open(f).convert("RGB")) for f in files])
    back, band, zone, still = regions(frames)
    _, h, w, _ = frames.shape
    plate, rimw = backdrop(h, w), rim(back)
    lit_dir.mkdir(parents=True, exist_ok=True)
    keyed_dir.mkdir(parents=True, exist_ok=True)
    keyed = np.zeros((h, w), np.uint8)
    jumps = np.zeros((h, w), bool)
    first = prev = None
    for f, im8 in zip(files, frames):
        im = im8.astype(np.float32)
        g = greyness(im, band, zone)
        keyed += g >= KEYED
        lit = u8(light(im, g, plate, rimw))
        if prev is not None:
            jumps |= amplified(prev[0], im8, prev[1], g)
        first = first or (im8, g)
        prev = (im8, g)
        Image.fromarray(lit, "RGB").save(lit_dir / f.name)
        Image.fromarray(u8(cut(im, g, lit.astype(np.float32))), "RGBA").save(
            keyed_dir / f.name
        )
    jumps |= amplified(prev[0], first[0], prev[1], first[1])  # the loop wraps
    Image.fromarray((still * 255).astype(np.uint8), "L").save(still_png, optimize=True)
    Image.fromarray(keyed, "L").save(count_png, optimize=True)
    steps = int(jumps.sum())
    print(
        f"{'FAIL' if steps else 'ok'} {len(files)} frames; backdrop {back.mean():.1%}, still {still.mean():.1%};"
        f" {steps} px whose key jumps past the take"
    )
    return steps


def cli(argv):
    """The exit code: 1 when a pixel's key jumps past the take (#783's flicker), else 0."""
    return 1 if main(*(pathlib.Path(a) for a in argv[:5])) else 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
