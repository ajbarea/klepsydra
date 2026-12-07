# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy"]
# ///
"""Heph's idle loops hold their backdrop still (klepsydra#783).

Where the backdrop shows bare in every frame of the source take (backdrop-still.png, written by
key.py), each shipped copy must hold one colour for the whole loop: the slate glow in the opaque
portrait, nothing (alpha 0) in the card's cut-out copies. A pixel's spread over time is its
interquartile range / 1.349, a standard deviation that a pixel's few noisy frames do not move.
The card's embers are warm and rise across the backdrop on purpose, so a warm pixel is left out
of that frame's measure; every other change fails, the grey the issue saw first among them.
Also fails when the region misses the patch by the hammer forearm, so it cannot pass by
measuring nothing.

    uv run scripts/idle/check_backdrop.py          (CI: pipx run scripts/idle/check_backdrop.py)
"""

import pathlib
import subprocess
import sys
import warnings

import numpy as np
from PIL import Image

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from key import CENTER, backdrop  # noqa: E402

FACES = HERE.parents[1] / "src/fleet/faces/kourai"
STILL = HERE / "backdrop-still.png"
# Levels of 255. Encoding noise moves a backdrop pixel by up to about 6 and offsets it from the
# glow by up to about 12 (the take's own grain within key.NEAR rides along); a dropped key moves
# it by 30 to 45 and leaves the grey (55) about 60 off the glow.
SPREAD = 10.0  # the most a backdrop pixel may wander over the loop
PLATE_OFF = 18.0  # the portrait's backdrop stays this close to the slate glow
ALPHA_MAX = 8.0  # the card's backdrop stays this close to clear
# x0, y0, x1, y1 in the square take: the patch #783 names
FOREARM = (340, 220, 640, 480)
FOREARM_MIN = 2000  # backdrop pixels the region must hold there
CROP = (20, 0, 638, 640)  # compose.py's crop of the square take for the card copies
LOOPS = {
    "hephaestus-idle-full.webm": None,
    "hephaestus-idle-full.mp4": None,
    "hephaestus-idle.webm": (564, 584),
    "hephaestus-idle-1x.webm": (282, 292),
}


def decode(path):
    """All frames as float RGBA (N, H, W, 4); VP9's alpha needs the libvpx decoder."""
    probe = (
        subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=p=0",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        .stdout.strip()
        .split(",")
    )
    w, h = int(probe[0]), int(probe[1])
    dec = ["-c:v", "libvpx-vp9"] if path.suffix == ".webm" else []
    raw = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            *dec,
            "-i",
            str(path),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 4).astype(np.float32)


def region(size):
    """The still backdrop in a copy's pixels: only where every source pixel under it is still."""
    m = Image.open(STILL).convert("L")
    if size:
        m = m.crop(CROP).resize(size, Image.BOX)
    return np.asarray(m) == 255


def check(name, size):
    """The failures for one shipped loop, after printing its measure."""
    return measure(name, decode(FACES / name), region(size), card=bool(size))


def measure(name, frames, reg, card):
    """The failures for frames (N, H, W, 4) over the backdrop region reg (H, W)."""
    if frames.shape[1:3] != reg.shape:
        return [
            f"{name}: {frames.shape[2]}x{frames.shape[1]}, want {reg.shape[1]}x{reg.shape[0]}"
        ]
    px = frames[:, reg]  # (N, P, 4)
    a = px[..., 3:] / 255
    shown = a * px[..., :3] + (1 - a) * CENTER  # the cut-out copies over the slate
    if card:
        # an ember's orange at any brightness: blue under half the red (the grey and slate never)
        ember = (px[..., 3] > ALPHA_MAX) & (px[..., 2] < px[..., 0] / 2)
        shown = np.where(ember[..., None], np.nan, shown)
        alpha = np.where(ember, np.nan, px[..., 3])
    # a pixel under an ember in every frame has no measure: all-NaN, read as still
    warnings.filterwarnings("ignore", "All-NaN slice", RuntimeWarning)
    q1, q3 = np.nanpercentile(shown, [25, 75], axis=0)
    spread = np.nan_to_num((q3 - q1) / 1.349).max(-1)
    over = int((spread > SPREAD).sum())
    errs = (
        [
            f"{name}: {over} backdrop px wander past {SPREAD:g} (up to {spread.max():.1f})"
        ]
        if over
        else []
    )
    if card:
        off = np.nan_to_num(np.nanmedian(alpha, axis=0))
        what, lim = "not clear (alpha", ALPHA_MAX
    else:
        off = np.abs(np.median(shown, axis=0) - backdrop(*reg.shape)[reg]).max(-1)
        what, lim = "off the slate (by", PLATE_OFF
    if (off > lim).any():
        errs.append(
            f"{name}: {(off > lim).sum()} backdrop px {what} up to {off.max():.0f})"
        )
    print(
        f"{'FAIL' if errs else 'ok  '} {name}: {len(frames)} frames, {reg.sum()} backdrop px,"
        f" spread max {spread.max():.1f}, offset max {off.max():.1f}"
    )
    return errs


def main():
    still = region(None)
    x0, y0, x1, y1 = FOREARM
    held = int(still[y0:y1, x0:x1].sum())
    errs = (
        []
        if held >= FOREARM_MIN
        else [f"{STILL.name} holds {held} px by the forearm, want {FOREARM_MIN}"]
    )
    for name, size in LOOPS.items():
        errs += check(name, size)
    for e in errs:
        print("  ", e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
