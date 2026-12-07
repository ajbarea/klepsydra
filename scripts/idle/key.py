"""Stage and cut Heph's idle loop from its flat grey (55) take, keyed once for the whole loop.

The backdrop is static, so which pixels belong to it is decided once, from every frame
(klepsydra#783): a pixel is backdrop when it is near the grey in most frames and joins the
border, or fills an enclosed flat pocket (between arm, smoke and torso). Inside that
one region, and in a thin band around it, each frame's alpha is a continuous difference matte
against the known grey, so a pixel changes only as much as its own colour does; the smoke's
purple unmixes the grey it lets through. Two outputs per frame:

- LIT: the opaque portrait, the grey replaced by the slate glow plus a faint cool rim along the
  silhouette (the lighting of kourai-khryseai's stage.py, the backdrop it keyed per frame).
- KEYED: the figure cut out (RGBA), its colour from LIT where opaque and un-mixed from the grey
  along the edge, so hair and smoke keep no grey fringe; compose.py builds the card from it.

STILL (written once): white where the backdrop shows bare in every frame, eroded off the
figure; check_backdrop.py measures the shipped loops there. Exits 1 when a pixel bare in two
frames is keyed whole in one and left mostly grey in the other: #783's flicker.

    ffmpeg -i heph-idle-take1-square.mp4 RAW/%03d.png
    uv run --no-project --with numpy --with pillow --with scipy python -I key.py RAW/ LIT/ KEYED/ STILL.png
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
    for i, sz, s in zip(idx, ndimage.sum(near, lab, idx), flat):
        if sz >= 120 and s < 8:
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
    return np.where(zone, np.maximum(g, np.maximum(gz, mix)), g), diff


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
    out = im + g[..., None] * (plate - BG)
    return out + rimw[..., None] * (RIM - out) * 0.6


def cut(im, g, lit):
    """RGBA: the grey un-mixed from the edge, LIT's colour where the figure is opaque."""
    a = np.clip(1 - g, 0, 1)[..., None]
    fg = np.where(a > 0.02, (im - (1 - a) * BG) / np.maximum(a, 0.02), 0)
    w = np.clip((a - 0.9) / 0.08, 0, 1)
    fg = w * lit + (1 - w) * np.clip(fg, 0, 255)
    return np.dstack([fg, a * 255])


def u8(x):
    return np.clip(x, 0, 255).round().astype(np.uint8)


def main(src, lit_dir, keyed_dir, still_png):
    files = sorted(src.glob("*.png"))
    frames = np.stack([np.asarray(Image.open(f).convert("RGB")) for f in files])
    back, band, zone, still = regions(frames)
    _, h, w, _ = frames.shape
    plate, rimw = backdrop(h, w), rim(back)
    lit_dir.mkdir(parents=True, exist_ok=True)
    keyed_dir.mkdir(parents=True, exist_ok=True)
    slate = np.zeros((h, w), bool)  # bare in some frame and keyed whole there
    grey = np.zeros((h, w), bool)  # bare in some frame and left mostly grey there
    for f, im8 in zip(files, frames):
        im = im8.astype(np.float32)
        g, diff = greyness(im, band, zone)
        bare = diff <= NEAR
        slate |= bare & (g >= 0.9)
        grey |= bare & (g < 0.5)
        lit = light(im, g, plate, rimw)
        Image.fromarray(u8(lit), "RGB").save(lit_dir / f.name)
        Image.fromarray(u8(cut(im, g, np.clip(lit, 0, 255))), "RGBA").save(
            keyed_dir / f.name
        )
    Image.fromarray((still * 255).astype(np.uint8), "L").save(still_png, optimize=True)
    flips = int((slate & grey).sum())
    print(
        f"ok {len(files)} frames; backdrop {back.mean():.1%}, still {still.mean():.1%},"
        f" {flips} px slate in some bare frames and grey in others"
    )
    return flips


if __name__ == "__main__":
    # a pixel the key shows slate in one bare frame and grey in another is #783's flicker
    sys.exit(1 if main(*(pathlib.Path(a) for a in sys.argv[1:5])) else 0)
