# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""Heph's idle loops hold their backdrop still (klepsydra#783).

Where the backdrop shows bare in every frame of the source take (backdrop-still.png, written by
key.py), each shipped copy must hold one colour for the whole loop: the slate glow in the opaque
portrait, nothing (alpha 0) in the card's cut-out copies, judged over every background wall.css
gives a card, dark and light. Per frame, each pixel's distance from its own median over the loop
is averaged over a 5 px square, so a patch that flashes the wrong colour in even one frame
stands out while encoder noise, scattered pixel by pixel, averages away. The card's embers and
sparks are warm (red to yellow, blue the least) and rise across the backdrop on purpose, so a
visible warm pixel is left out of that frame's measure; the grey and the slate never are. Each
copy must also measure at least its floor of pixels, overall and by the hammer forearm, so it
cannot pass by measuring nothing.

    uv run scripts/idle/check_backdrop.py          (CI: pipx run uv run ...)
"""

import argparse
import math
import pathlib
import re
import subprocess
import sys
import warnings

import numpy as np
from PIL import Image
from scipy import ndimage

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compose  # noqa: E402
from key import backdrop  # noqa: E402

FACES = HERE.parents[1] / "src/fleet/faces/kourai"
STILL = HERE / "backdrop-still.png"
WALL_CSS = HERE.parents[1] / "src/fleet/wall.css"
# Levels of 255. Encoding noise and the take's own grain (within key.NEAR) move a backdrop
# pixel's 5 px average by up to about 12 and offset its median from the glow by up to about 13;
# a dropped key shows the grey, 45 to 60 off the glow.
FLASH = 20.0  # the most a backdrop patch may stray from its own median in any frame
PATCH = 5  # px: the square that averages encoder noise away
PLATE_OFF = 18.0  # the portrait's backdrop stays this close to the slate glow
ALPHA_MAX = 12.0  # the card's backdrop stays this close to clear
# An ember or a spark runs red to yellow: blue the least, red at least YELLOW of green (VP9's
# chroma lifts a spark's green a little over its red), and red past blue by WARM, or by half
# its own value where the encoder crushes a faint halo to deep red.
WARM = 12.0
YELLOW = 0.85
SHOWS = 4.0  # alpha: fainter shows nothing, whatever colour the encoder left under it
# x0, y0, x1, y1 in the square take: the patch #783 names
FOREARM = (340, 220, 640, 480)
LANCZOS_A = 3  # compose's RESIZE reaches this many output pixels each side
# name: (card size or None, fewest backdrop px measured, fewest inside the forearm patch).
# The floors are 95% of what the 12-07 build measures; a key or crop that measures less must
# lower them here, in the diff, rather than pass on a smaller region.
LOOPS = {
    "hephaestus-idle-full.webm": (None, 127000, 5600),
    "hephaestus-idle-full.mp4": (None, 127000, 5600),
    "hephaestus-idle.webm": (compose.SIZES["2x"], 86000, 2900),
    "hephaestus-idle-1x.webm": (compose.SIZES["1x"], 19400, 500),
}


def card_backgrounds(css=WALL_CSS):
    """Every colour a card's figure can stand over (card, quiet card, wall; dark and light)."""
    found = re.findall(
        r"--(?:card-bg|card-quiet|wall-bg):\s*#([0-9a-fA-F]{6})", css.read_text()
    )
    if len(found) < 2:
        raise SystemExit(
            f"{css}: found {len(found)} card backgrounds, want both themes"
        )
    return np.array(
        [[int(h[i : i + 2], 16) for i in (0, 2, 4)] for h in found], np.float32
    )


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


def forearm(size):
    """The forearm patch in a copy's pixels: (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = FOREARM
    if not size:
        return FOREARM
    sx = size[0] / (compose.X1 - compose.X0)
    sy = size[1] / (compose.Y1 - compose.Y0)
    return (round((x0 - compose.X0) * sx), round((y0 - compose.Y0) * sy),
            round((x1 - compose.X0) * sx), round((y1 - compose.Y0) * sy))  # fmt: skip


def floors(name, reg, size, least, least_forearm):
    """The failures when a copy's region is smaller than its floors."""
    x0, y0, x1, y1 = forearm(size)
    total, by_arm = int(reg.sum()), int(reg[y0:y1, x0:x1].sum())
    errs = []
    if total < least:
        errs.append(f"{name}: measures {total} backdrop px, want {least}")
    if by_arm < least_forearm:
        errs.append(
            f"{name}: measures {by_arm} px by the forearm, want {least_forearm}"
        )
    return errs


def measure(name, frames, reg, backs=None):
    """The failures for frames (N, H, W, 4) over the backdrop region reg (H, W). A cut-out copy
    (backs: the colours it may stand over) is judged over each of them."""
    if frames.shape[1:3] != reg.shape:
        h, w = reg.shape
        return [f"{name}: {frames.shape[2]}x{frames.shape[1]}, want {w}x{h}"]
    card = backs is not None
    px = frames[:, reg]  # (N, P, 4): the region's pixels only
    a = px[..., 3:] / 255
    alpha = px[..., 3]
    ember = np.zeros(alpha.shape, bool)
    if card:
        r, g, b = px[..., 0], px[..., 1], px[..., 2]
        warm = (r - b > WARM) | (r - b > r / 2)
        ember = (alpha >= SHOWS) & (r >= YELLOW * g) & (g >= b) & warm
    dev = np.zeros(alpha.shape, np.float32)
    meds = []
    with warnings.catch_warnings():
        # a pixel under an ember in every frame has no measure: all-NaN, read as still
        warnings.filterwarnings("ignore", "All-NaN slice", RuntimeWarning)
        for back in backs if card else [np.zeros(3, np.float32)]:
            shown = np.where(ember[..., None], np.nan, a * px[..., :3] + (1 - a) * back)
            med = np.nanmedian(shown, axis=0)
            dev = np.maximum(dev, np.nan_to_num(np.abs(shown - med).max(-1)))
            meds.append(med)
        med_alpha = np.nan_to_num(np.nanmedian(np.where(ember, np.nan, alpha), axis=0))
    # each frame's deviation, averaged over the 5 px square among the pixels it measures
    valid = np.zeros(frames.shape[:3], np.float32)
    valid[:, reg] = ~ember
    grid = np.zeros(frames.shape[:3], np.float32)
    grid[:, reg] = dev  # 0 under an ember
    box = ndimage.uniform_filter(grid, size=(1, PATCH, PATCH), mode="constant")
    share = ndimage.uniform_filter(valid, size=(1, PATCH, PATCH), mode="constant")
    flash = np.where(valid > 0, box / np.maximum(share, 1e-9), 0)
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
        off = np.abs(meds[0] - backdrop(*reg.shape)[reg]).max(-1)
        what, lim = "off the slate (by", PLATE_OFF
    if (off > lim).any():
        n_off = int((off > lim).sum())
        errs.append(f"{name}: {n_off} backdrop px {what} up to {off.max():.0f})")
    print(
        f"{'FAIL' if errs else 'ok  '} {name}: {len(frames)} frames, {int(reg.sum())}"
        f" backdrop px, flash max {flash.max():.1f}, offset max {off.max():.1f}"
    )
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--faces", type=pathlib.Path, default=FACES, help="the loops' folder"
    )
    ap.add_argument("--still", type=pathlib.Path, default=STILL, help="the still mask")
    args = ap.parse_args(argv)
    still = np.asarray(Image.open(args.still).convert("L")) == 255
    backs = card_backgrounds()
    errs = []
    for name, (size, least, least_forearm) in LOOPS.items():
        reg = region(still, size)
        errs += floors(name, reg, size, least, least_forearm)
        errs += measure(name, decode(args.faces / name), reg, backs if size else None)
    for e in errs:
        print("  ", e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
