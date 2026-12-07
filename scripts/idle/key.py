"""Stage and cut Heph's idle loop from its flat grey (55) take, keyed once for the whole loop.

The backdrop is static, so which pixels belong to it is decided once, from every frame
(klepsydra#783): a pixel is backdrop when it is near the grey in most frames and joins the
border, or fills an enclosed pocket of the upper body (between arm, smoke and torso). Inside that
one region, and in a thin band around it, each frame's alpha is a continuous difference matte
against the known grey, so a pixel changes only as much as its own colour does; the smoke's
purple unmixes the grey it lets through. Two outputs per frame:

- LIT: the opaque portrait, the grey replaced by the slate glow plus a faint cool rim along the
  silhouette (the lighting of kourai-khryseai's stage.py, the backdrop it keyed per frame).
- KEYED: the figure cut out (RGBA), its colour from LIT where opaque and un-mixed from the grey
  along the edge, so hair and smoke keep no grey fringe; compose.py builds the card from it.

STILL (written once): white where the backdrop shows bare in every frame, eroded off the
figure; check_backdrop.py measures the shipped loops there.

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


def regions(frames):
    """The loop's static regions from all its frames (N, H, W, 3 float):
    (backdrop, band, smoke zone, still)."""
    _, h, w, _ = frames.shape
    diff = np.abs(frames - BG).max(-1)
    sat = frames.max(-1) - frames.min(-1)
    near = (diff <= NEAR).mean(0) >= MOST
    lab, n = ndimage.label(near)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    back = np.isin(lab, border[border > 0])
    idx = range(1, n + 1)
    # how flat each piece is; the median skips the frames the smoke crosses
    flat = ndimage.mean(np.median(sat, 0), lab, idx)
    for i, sz, (y, _x), s in zip(
        idx, ndimage.sum(near, lab, idx), ndimage.center_of_mass(near, lab, idx), flat
    ):
        if sz >= 120 and y < 0.55 * h and s < 8:
            back |= lab == i
    band = ndimage.binary_dilation(back, iterations=3)
    zone = ndimage.binary_dilation((purpleness(frames) > 0.5).any(0), iterations=10)
    bare = (diff <= NEAR).all(0) & back
    still = ndimage.binary_erosion(bare, iterations=STILL_ERODE, border_value=1)
    return back, band, zone, still


def greyness(im, band, zone):
    """Per frame: how much of each pixel is the backdrop's grey, 0..1."""
    diff = np.abs(im - BG).max(-1)
    sat = im.max(-1) - im.min(-1)
    near = ramp(40 - diff, 0, 40 - NEAR)  # 1 within NEAR of the grey, 0 past 40
    g = near * band
    gz = near * ramp(30 - sat, 0, 20)  # grey holes the smoke encloses
    # the grey seen through the translucent smoke
    mix = ramp(90 - sat, 0, 90) * ramp(70 - diff, 0, 60) * purpleness(im)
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
    frames = np.stack([np.asarray(Image.open(f).convert("RGB")) for f in files]).astype(
        np.float32
    )
    back, band, zone, still = regions(frames)
    _, h, w, _ = frames.shape
    plate, rimw = backdrop(h, w), rim(back)
    lit_dir.mkdir(parents=True, exist_ok=True)
    keyed_dir.mkdir(parents=True, exist_ok=True)
    for f, im in zip(files, frames):
        g = greyness(im, band, zone)
        lit = light(im, g, plate, rimw)
        Image.fromarray(u8(lit), "RGB").save(lit_dir / f.name)
        Image.fromarray(u8(cut(im, g, np.clip(lit, 0, 255))), "RGBA").save(
            keyed_dir / f.name
        )
    Image.fromarray((still * 255).astype(np.uint8), "L").save(still_png, optimize=True)
    print(
        f"ok {len(files)} frames; backdrop {back.mean():.1%}, still {still.mean():.1%}"
    )


if __name__ == "__main__":
    main(*(pathlib.Path(a) for a in sys.argv[1:5]))
