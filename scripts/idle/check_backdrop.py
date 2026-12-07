# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""Heph's idle loops hold their backdrop still (klepsydra#783).

Where the backdrop shows bare in every frame of the source take (backdrop-still.png, written by
key.py), each shipped copy must hold one colour for the whole loop: the slate glow in the opaque
portrait, nothing (alpha 0) in the card's cut-out copies. Per frame, each pixel's distance from
its own median over the loop is averaged over a 5 px square, so a patch that flashes the wrong
colour in even one frame stands out while encoder noise, scattered pixel by pixel, averages
away. The card's embers and sparks are warm (red to yellow, blue the least) and rise across the
backdrop on purpose, so a warm pixel is left out of that frame's measure; the grey and the slate
never are. Also fails when the region misses the patch by the hammer forearm, so it cannot pass
by measuring nothing.

    uv run scripts/idle/check_backdrop.py          (CI: pipx run uv run ...)
"""

import math
import pathlib
import subprocess
import sys
import warnings

import numpy as np
from PIL import Image
from scipy import ndimage

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compose  # noqa: E402
from key import CENTER, backdrop  # noqa: E402

FACES = HERE.parents[1] / "src/fleet/faces/kourai"
STILL = HERE / "backdrop-still.png"
# Levels of 255. Encoding noise and the take's own grain (within key.NEAR) move a backdrop
# pixel's 5 px average by up to about 12 and offset its median from the glow by up to about 13;
# a dropped key shows the grey, 45 to 60 off the glow.
FLASH = 20.0  # the most a backdrop patch may stray from its own median in any frame
PATCH = 5  # px: the square that averages encoder noise away
PLATE_OFF = 18.0  # the portrait's backdrop stays this close to the slate glow
ALPHA_MAX = 12.0  # the card's backdrop stays this close to clear
# An ember or a spark runs red to yellow: blue the least, red past blue by WARM, and red at
# least YELLOW of green (VP9's chroma lifts a spark's green a little over its red).
WARM = 12.0
YELLOW = 0.85
SHOWS = 4.0  # alpha: fainter shows nothing, whatever colour the encoder left under it
# x0, y0, x1, y1 in the square take: the patch #783 names
FOREARM = (340, 220, 640, 480)
FOREARM_MIN = 2000  # backdrop pixels the region must hold there
LANCZOS_A = 3  # compose's RESIZE reaches this many output pixels each side
LOOPS = {
    "hephaestus-idle-full.webm": None,
    "hephaestus-idle-full.mp4": None,
    "hephaestus-idle.webm": compose.SIZES["2x"],
    "hephaestus-idle-1x.webm": compose.SIZES["1x"],
}


def decode(path):
    """All frames as float RGBA (N, H, W, 4); VP9's alpha needs the libvpx decoder."""
    w, h = (
        int(v)
        for v in subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout.strip().split(",")
    )  # fmt: skip
    dec = ["-c:v", "libvpx-vp9"] if path.suffix == ".webm" else []
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", *dec, "-i", str(path), "-f", "rawvideo",
         "-pix_fmt", "rgba", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 4).astype(np.float32)


def region(still, size):
    """The still backdrop in a copy's pixels. A card pixel counts only when every source pixel
    its resize reads is still: the mask is first eroded by the filter's reach, then shrunk with
    a box and kept where the box is wholly still."""
    if not size:
        return still
    crop = still[compose.Y0 : compose.Y1, compose.X0 : compose.X1]
    reach = math.ceil(LANCZOS_A * crop.shape[1] / size[0])
    crop = ndimage.binary_erosion(crop, iterations=reach, border_value=1)
    m = Image.fromarray(crop.astype(np.float32), "F").resize(size, Image.BOX)
    return np.asarray(m) >= 1 - 1e-6


def holds_forearm(still):
    """The failure when the still region misses the forearm patch, else None."""
    x0, y0, x1, y1 = FOREARM
    held = int(still[y0:y1, x0:x1].sum())
    if held < FOREARM_MIN:
        return f"{held} still px by the forearm, want {FOREARM_MIN}"
    return None


def check(name, size, still):
    """The failures for one shipped loop, after printing its measure."""
    return measure(name, decode(FACES / name), region(still, size), card=bool(size))


def measure(name, frames, reg, card):
    """The failures for frames (N, H, W, 4) over the backdrop region reg (H, W)."""
    if frames.shape[1:3] != reg.shape:
        h, w = reg.shape
        return [f"{name}: {frames.shape[2]}x{frames.shape[1]}, want {w}x{h}"]
    a = frames[..., 3:] / 255
    shown = a * frames[..., :3] + (1 - a) * CENTER  # the cut-out copies over the slate
    alpha = frames[..., 3]
    if card:
        r, g, b = frames[..., 0], frames[..., 1], frames[..., 2]
        ember = (alpha >= SHOWS) & (r >= YELLOW * g) & (g >= b) & (r - b > WARM)
        shown = np.where(ember[..., None], np.nan, shown)
        alpha = np.where(ember, np.nan, alpha)
    with warnings.catch_warnings():
        # a pixel under an ember in every frame has no measure: all-NaN, read as still
        warnings.filterwarnings("ignore", "All-NaN slice", RuntimeWarning)
        med = np.nanmedian(shown, axis=0)
        med_alpha = np.nan_to_num(np.nanmedian(alpha, axis=0))
    dev = np.nan_to_num(np.abs(shown - med).max(-1)) * reg
    box = ndimage.uniform_filter(dev, size=(1, PATCH, PATCH), mode="constant")
    share = ndimage.uniform_filter(reg.astype(np.float64), size=PATCH, mode="constant")
    flash = np.where(reg, box / np.maximum(share, 1e-9), 0)
    over = flash > FLASH
    errs = []
    if over.any():
        hit = int(over.any((1, 2)).sum())
        errs.append(
            f"{name}: {int(over.any(0).sum())} backdrop px stray past {FLASH:g}"
            f" (up to {flash.max():.1f}) in {hit} frames"
        )
    if card:
        off, what, lim = med_alpha, "not clear (alpha", ALPHA_MAX
    else:
        off = np.abs(med - backdrop(*reg.shape)).max(-1)
        what, lim = "off the slate (by", PLATE_OFF
    off = np.where(reg, off, 0)
    if (off > lim).any():
        n_off = int((off > lim).sum())
        errs.append(f"{name}: {n_off} backdrop px {what} up to {off.max():.0f})")
    print(
        f"{'FAIL' if errs else 'ok  '} {name}: {len(frames)} frames, {int(reg.sum())}"
        f" backdrop px, flash max {flash.max():.1f}, offset max {off.max():.1f}"
    )
    return errs


def main():
    still = np.asarray(Image.open(STILL).convert("L")) == 255
    errs = [e for e in [holds_forearm(still)] if e]
    for name, size in LOOPS.items():
        errs += check(name, size, still)
    for e in errs:
        print("  ", e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
