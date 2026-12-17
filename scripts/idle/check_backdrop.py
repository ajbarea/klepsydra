# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""Heph's idle loops hold their backdrop still (klepsydra#783).

Where the backdrop shows bare in every frame of the source take (backdrop-still.png, written by
key.py), each shipped copy must hold one colour for the whole loop: the slate glow in the opaque
portrait, nothing (alpha 0) in the card's cut-out copies, judged over every background wall.css
gives a card, dark and light. Per frame, each pixel's distance from its own median over the loop
(the largest over its channels) is averaged over a 5 px square, so a patch that flashes the
wrong colour in even one frame stands out while encoder noise, scattered pixel by pixel,
averages away. The card's embers and sparks rise across the backdrop on purpose: a pixel is left
out of a frame's measure only where compose.py drew one in that frame. Each copy must also
measure at least its floor of pixels, overall and by the hammer forearm, so it cannot pass by
measuring nothing.

    uv run scripts/idle/check_backdrop.py          (CI: pipx run uv run ...)
"""

import argparse
import functools
import math
import pathlib
import re
import subprocess
import sys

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
# Levels of 255. Encoding noise moves a backdrop pixel's 5 px average by up to about 10; its
# median keeps the take's own grain (up to key.NEAR, 10) plus encoding noise, up to about 16
# off the glow. A dropped key shows the grey, 45 to 60 off it.
FLASH = 20.0  # the most a backdrop patch may stray from its own median in any frame
PATCH = 5  # px: the square that averages encoder noise away
PLATE_OFF = 22.0  # the portrait's backdrop stays this close to the slate glow
ALPHA_MAX = 12.0  # the card's backdrop stays this close to clear
SHOWS = 4.0  # alpha: fainter shows nothing, whatever colour the encoder left under it
EMBER_BLEED = 2  # px: how far VP9's chroma smears an ember past where compose drew it
# x0, y0, x1, y1 in the square take: the forearm patch
FOREARM = (340, 220, 640, 480)
LANCZOS_A = 3  # compose's RESIZE reaches this many output pixels each side
# name: (card size or None, fewest backdrop px measured, fewest inside the forearm patch).
# The floors are 95% of what the committed build measures; a key or crop that measures less must
# lower them here, in the diff, rather than pass on a smaller region.
LOOPS = {
    "hephaestus-idle-full.webm": (None, 129400, 6005),
    "hephaestus-idle-full.mp4": (None, 129400, 6005),
    "hephaestus-idle.webm": (compose.SIZES["2x"], 84000, 2510),
    "hephaestus-idle-1x.webm": (compose.SIZES["1x"], 18600, 375),
}


# each loop's first frame, shown before it plays and instead of it (WebKit, slim cards)
POSTERS = {
    "hephaestus-idle-full.webp": None,
    "hephaestus-idle.webp": compose.SIZES["2x"],
}


def card_backgrounds(css=WALL_CSS):
    """Every colour a card's figure can stand over (card, quiet card, wall; dark and light)."""
    found = re.findall(
        r"--(?:card-bg|card-quiet|wall-bg):\s*#([0-9a-fA-F]{6})", css.read_text()
    )
    rgb = np.array(
        [[int(h[i : i + 2], 16) for i in (0, 2, 4)] for h in found], np.float32
    )
    dark = found and (rgb.max(-1) < 64).any()
    light = found and (rgb.min(-1) > 192).any()
    if not (dark and light):
        raise SystemExit(
            f"{css}: want a dark and a light card background, found {found}"
        )
    return rgb


def ffmpeg(cmd, **kw):
    """Run ffprobe or ffmpeg; on failure, stop with its own message."""
    try:
        return subprocess.run(cmd, capture_output=True, check=True, **kw).stdout
    except subprocess.CalledProcessError as e:
        err = e.stderr.decode() if isinstance(e.stderr, bytes) else e.stderr
        raise SystemExit(f"{cmd[0]} failed: {err.strip()}") from None


# the colour conversion build.sh decodes the take with, so another host's ffmpeg agrees
SWS = ["-sws_flags", "+accurate_rnd+bitexact+full_chroma_int"]


def decode(path):
    """All frames as RGBA bytes (N, H, W, 4); VP9's alpha needs the libvpx decoder."""
    probe = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height", "-of", "csv=p=0", str(path)]  # fmt: skip
    w, h = (int(v) for v in ffmpeg(probe, text=True).strip().split(","))
    dec = ["-c:v", "libvpx-vp9"] if path.suffix == ".webm" else []
    raw = ffmpeg(["ffmpeg", "-v", "error", *dec, "-i", str(path), *SWS, "-f", "rawvideo",
                  "-pix_fmt", "rgba", "-"])  # fmt: skip
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 4)


def to_card(mask, size):
    """A crop-sized mask (compose.H x compose.W) in a card copy's pixels, by area."""
    m = Image.fromarray(mask.astype(np.float32), "F").resize(size, Image.BOX)
    return np.asarray(m)


def region(still, size):
    """The still backdrop in a copy's pixels. A card pixel counts only when every source pixel
    its resize reads is still: the mask is first eroded by the filter's reach (a square, the
    larger of the two axes' reach), then shrunk with a box and kept where the box is wholly
    still."""
    if not size:
        return still
    crop = still[compose.Y0 : compose.Y1, compose.X0 : compose.X1]
    h, w = crop.shape
    reach = math.ceil(LANCZOS_A * max(w / size[0], h / size[1]))
    crop = ndimage.binary_erosion(
        crop, np.ones((3, 3)), iterations=reach, border_value=1
    )
    return to_card(crop, size) >= 1 - 1e-6


@functools.lru_cache(maxsize=4)
def ember_masks(size, n):
    """Per card frame: where compose.py drew an ember, spark or their glow, widened by the
    encoder's bleed."""
    grow = np.ones((1, 3, 3), bool)
    drawn = np.stack(
        [
            to_card(np.asarray(compose.ember_layer(i).getchannel("A")) > 0, size) > 0
            for i in range(n)
        ]
    )
    return ndimage.binary_dilation(drawn, grow, iterations=EMBER_BLEED)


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


def median0(x):
    """The median over axis 0, NaN left out (np.nanmedian's answer, ten times quicker); NaN
    where every frame is: a pixel under an ember in every frame has no measure."""
    s = np.sort(x, axis=0)  # NaN sorts last
    k = (~np.isnan(x)).sum(0)
    lo = np.take_along_axis(s, np.maximum((k - 1) // 2, 0)[None], 0)[0]
    hi = np.take_along_axis(s, np.maximum(k // 2, 0)[None], 0)[0]
    return np.where(k > 0, (lo + hi) / 2, np.nan)


def measure(name, frames, reg, backs=None, embers=None, n=None):
    """The failures for frames (N, H, W, 4) over the backdrop region reg (H, W). A cut-out copy
    (backs: the colours it may stand over) is judged over each of them, leaving out the visible
    pixels inside embers (N, H, W), where compose drew one in that frame. n: the frames the loop
    must have."""
    if n is not None and len(frames) != n:
        return [f"{name}: {len(frames)} frames, compose.py's loop is {n}"]
    if frames.shape[1:3] != reg.shape:
        h, w = reg.shape
        return [f"{name}: {frames.shape[2]}x{frames.shape[1]}, want {w}x{h}"]
    if not reg.any():
        return [f"{name}: no backdrop px to measure"]
    card = backs is not None
    px = frames[:, reg].astype(np.float32)  # (N, P, 4): the region's pixels only
    a = px[..., 3:] / 255
    alpha = px[..., 3]
    ember = np.zeros(alpha.shape, bool)
    if card and embers is not None:
        ember = embers[:, reg] & (alpha >= SHOWS)
    dev = np.zeros(alpha.shape, np.float32)
    meds = []
    for back in backs if card else [np.zeros(3, np.float32)]:
        shown = np.where(ember[..., None], np.nan, a * px[..., :3] + (1 - a) * back)
        med = median0(shown)
        dev = np.maximum(dev, np.nan_to_num(np.abs(shown - med).max(-1)))
        meds.append(med)
    med_alpha = np.nan_to_num(median0(np.where(ember, np.nan, alpha)))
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


def poster(name, img, reg, embers=None):
    """The failures for a poster (H, W, 4): the portrait's backdrop on the slate glow, the
    card's clear outside compose's first-frame embers."""
    if img.shape[:2] != reg.shape:
        h, w = reg.shape
        return [f"{name}: {img.shape[1]}x{img.shape[0]}, want {w}x{h}"]
    if embers is not None:
        off, what, lim = np.where(embers, 0, img[..., 3]), "not clear (alpha", ALPHA_MAX
    else:
        off = np.abs(img[..., :3] - backdrop(*reg.shape)).max(-1)
        what, lim = "off the slate (by", PLATE_OFF
    off = np.where(reg, off, 0)
    bad = int((off > lim).sum())
    print(f"{'FAIL' if bad else 'ok  '} {name}: offset max {off.max():.1f}")
    return [f"{name}: {bad} backdrop px {what} up to {off.max():.0f})"] if bad else []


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
        frames = decode(args.faces / name)
        embers = ember_masks(size, compose.N) if size else None
        errs += measure(name, frames, reg, backs if size else None, embers, compose.N)
    for name, size in POSTERS.items():
        img = np.asarray(Image.open(args.faces / name).convert("RGBA")).astype(
            np.float32
        )
        embers = ember_masks(size, compose.N)[0] if size else None
        errs += poster(name, img, region(still, size), embers)
    for e in errs:
        print("  ", e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
