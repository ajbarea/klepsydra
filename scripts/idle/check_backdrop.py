# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""Every character's idle loops hold their backdrop still (klepsydra#783, #831).

Where the backdrop shows bare in every frame of the source take (<name>/backdrop-still.png,
written by key.py), each shipped copy must hold one colour for the whole loop: the slate glow in the opaque
portrait, nothing (alpha 0) in the card's cut-out copies, judged over every background wall.css
gives a card, dark and light. Per frame, each pixel's distance from its own median over the loop
(the largest over its channels) is averaged over a 5 px square, so a patch that flashes the
wrong colour in even one frame stands out while encoder noise, scattered pixel by pixel,
averages away. The card's embers and sparks rise across the backdrop on purpose: a pixel is left
out of a frame's measure only where compose.py drew one in that frame. Each copy must also
measure at least its floor of pixels, overall and inside the character's watch patch (Heph's
hammer forearm), so it cannot pass by measuring nothing.

    uv run scripts/idle/check_backdrop.py [--character NAME]   (CI: pipx run uv run ...)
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
import character  # noqa: E402
import compose  # noqa: E402
import hevc  # noqa: E402
from key import backdrop  # noqa: E402

FACES = HERE.parents[1] / "src/fleet/faces/kourai"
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
LANCZOS_A = 3  # compose's RESIZE reaches this many output pixels each side
# Each character's floors (character.toml [check]: fewest backdrop px measured, overall and in
# its watch patch) are 95% of what its build measured; a key or crop that measures less must
# lower them there, in the diff, rather than pass on a smaller region.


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
    """All frames as RGBA bytes (N, H, W, 4); VP9's alpha needs the libvpx decoder, and HEVC's
    (hevc.py) each layer read on its own, once the file is held to Apple's profile."""
    if path.name.endswith("-idle.mp4"):
        if bad := hevc.faults(path.read_bytes()):
            raise SystemExit(f"{path.name}: not to Apple's profile: {', '.join(bad)}")
        return hevc.decode(path)
    probe = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height", "-of", "csv=p=0", str(path)]  # fmt: skip
    w, h = (int(v) for v in ffmpeg(probe, text=True).strip().split(","))
    dec = ["-c:v", "libvpx-vp9"] if path.suffix == ".webm" else []
    raw = ffmpeg(["ffmpeg", "-v", "error", *dec, "-i", str(path), *SWS, "-f", "rawvideo",
                  "-pix_fmt", "rgba", "-"])  # fmt: skip
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 4)


def to_card(mask, size):
    """A crop-sized mask in a card copy's pixels, by area."""
    m = Image.fromarray(mask.astype(np.float32), "F").resize(size, Image.BOX)
    return np.asarray(m)


def region(ch, still, size):
    """The still backdrop in a copy's pixels. A card pixel counts only when every source pixel
    its resize reads is still: the mask is first eroded by the filter's reach (a square, the
    larger of the two axes' reach), then shrunk with a box and kept where the box is wholly
    still."""
    if not size:
        return still
    x0, y0, x1, y1 = ch.crop
    crop = still[y0:y1, x0:x1]
    h, w = crop.shape
    reach = math.ceil(LANCZOS_A * max(w / size[0], h / size[1]))
    crop = ndimage.binary_erosion(
        crop, np.ones((3, 3)), iterations=reach, border_value=1
    )
    return to_card(crop, size) >= 1 - 1e-6


@functools.lru_cache(maxsize=4)
def ember_masks(ch, size):
    """Per card frame: where compose.py drew an ember, spark or their glow, widened by the
    encoder's bleed; None for a character with no embers."""
    fx = compose.field(ch)
    if fx is None:
        return None
    grow = np.ones((1, 3, 3), bool)
    drawn = np.stack(
        [
            to_card(np.asarray(fx.layer(i).getchannel("A")) > 0, size) > 0
            for i in range(ch.frames)
        ]
    )
    return ndimage.binary_dilation(drawn, grow, iterations=EMBER_BLEED)


def watch(ch, size):
    """The character's watch patch in a copy's pixels: (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = ch.watch
    if not size:
        return ch.watch
    cx0, cy0, cx1, cy1 = ch.crop
    sx, sy = size[0] / (cx1 - cx0), size[1] / (cy1 - cy0)
    return (round((x0 - cx0) * sx), round((y0 - cy0) * sy),
            round((x1 - cx0) * sx), round((y1 - cy0) * sy))  # fmt: skip


def floors(ch, name, reg, size, least, least_watch):
    """The failures when a copy's region is smaller than its floors."""
    x0, y0, x1, y1 = watch(ch, size)
    total, by_patch = int(reg.sum()), int(reg[y0:y1, x0:x1].sum())
    errs = []
    if total < least:
        errs.append(f"{name}: measures {total} backdrop px, want {least}")
    if by_patch < least_watch:
        errs.append(
            f"{name}: measures {by_patch} px by the {ch.watch_name}, want {least_watch}"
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


def poster(name, img, reg, embers=None, card=False):
    """The failures for a poster (H, W, 4): the portrait's backdrop on the slate glow, the
    card's clear outside compose's first-frame embers (embers: where it drew them, or None)."""
    if img.shape[:2] != reg.shape:
        h, w = reg.shape
        return [f"{name}: {img.shape[1]}x{img.shape[0]}, want {w}x{h}"]
    if card:
        alpha = img[..., 3] if embers is None else np.where(embers, 0, img[..., 3])
        off, what, lim = alpha, "not clear (alpha", ALPHA_MAX
    else:
        off = np.abs(img[..., :3] - backdrop(*reg.shape)).max(-1)
        what, lim = "off the slate (by", PLATE_OFF
    off = np.where(reg, off, 0)
    bad = int((off > lim).sum())
    print(f"{'FAIL' if bad else 'ok  '} {name}: offset max {off.max():.1f}")
    return [f"{name}: {bad} backdrop px {what} up to {off.max():.0f})"] if bad else []


def check(ch, faces, still, backs):
    """The failures for one character's loops and posters in faces, over its still mask."""
    errs = []
    regions = {size: region(ch, still, size) for size in (None, *ch.sizes.values())}
    for name, (size, least, least_watch) in ch.loops.items():
        reg = regions[size]
        errs += floors(ch, name, reg, size, least, least_watch)
        frames = decode(faces / name)
        embers = ember_masks(ch, size) if size else None
        errs += measure(name, frames, reg, backs if size else None, embers, ch.frames)
    for name, size in ch.posters.items():
        img = np.asarray(Image.open(faces / name).convert("RGBA")).astype(np.float32)
        masks = ember_masks(ch, size) if size else None
        embers = None if masks is None else masks[0]
        errs += poster(name, img, regions[size], embers, card=bool(size))
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--faces", type=pathlib.Path, default=FACES, help="the loops' folder"
    )
    ap.add_argument("--character", help="one character (default: every one)")
    ap.add_argument("--still", type=pathlib.Path, help="its still mask (default: its own)")
    args = ap.parse_args(argv)
    if args.still and not args.character:
        ap.error("--still is one character's: name it with --character")
    backs = card_backgrounds()
    errs = []
    for name in [args.character] if args.character else character.names():
        ch = character.load(name)
        path = args.still or ch.dir / "backdrop-still.png"
        still = np.asarray(Image.open(path).convert("L")) == 255
        errs += check(ch, args.faces, still, backs)
    for e in errs:
        print("  ", e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
