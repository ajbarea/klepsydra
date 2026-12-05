"""Cut a Kourai idle loop's character out of its flat grey (55) backdrop, frame by frame.

kourai-khryseai's stage.py key (assets/avatars/anime/idle/hephaestus/tools), plus the backdrop's
enclosed pockets in the upper body: its grey-likeness g is 1 - alpha, and the colour is un-mixed
from the grey, so hair and smoke keep no grey fringe.

Given the lit take too (the same frames after stage.py lit them: a slate backdrop and a cool rim
along the silhouette), the colour inside the figure comes from it, so the rim light stays; the
alpha, and the colour of the anti-aliased edge, still come from the flat grey take.

    ffmpeg -i heph-idle-take1-square.mp4 RAW/%03d.png
    ffmpeg -i heph-idle-take1-lit-square.mp4 LIT/%03d.png
    uv run --no-project --with numpy --with pillow --with scipy python -I key.py RAW/ KEYED/ [LIT/]
"""

import sys
import pathlib
import numpy as np
from PIL import Image
from scipy import ndimage

BG = 55.0


def key(im):
    h, w, _ = im.shape
    diff = np.abs(im - BG).max(-1)
    sat = im.max(-1) - im.min(-1)
    near = diff <= 10
    lab, n = ndimage.label(near)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    bgreg = np.isin(lab, border[border > 0])
    # enclosed pockets of the flat backdrop in the upper body (between arm, smoke and torso)
    sizes = ndimage.sum(near, lab, range(1, n + 1))
    cy = ndimage.center_of_mass(near, lab, range(1, n + 1))
    flat = ndimage.mean(sat, lab, range(1, n + 1))
    for i, (sz, (y, _x), s) in enumerate(zip(sizes, cy, flat), start=1):
        if sz >= 120 and y < 0.55 * h and s < 8:
            bgreg |= lab == i
    band = ndimage.binary_dilation(bgreg, iterations=3)
    g = np.clip((40 - diff) / 36, 0, 1) * band
    g[bgreg] = 1.0
    R, G, B = im[..., 0], im[..., 1], im[..., 2]
    purple = ((R + B) / 2 - G > 25) & (B > G + 15)
    zone = ndimage.binary_dilation(purple, iterations=10)
    gz = np.clip((40 - diff) / 36, 0, 1) * np.clip((30 - sat) / 20, 0, 1)
    mix = np.clip(1 - (sat / 90), 0, 1) * np.clip((70 - diff) / 60, 0, 1)
    g = np.where(zone, np.maximum(g, np.maximum(gz, mix * purple)), g)
    a = np.clip(1 - g, 0, 1)
    fg = np.where(
        a[..., None] > 0.02,
        (im - (1 - a[..., None]) * BG) / np.maximum(a[..., None], 0.02),
        0,
    )
    return np.dstack([np.clip(fg, 0, 255), a * 255]).round().astype(np.uint8)


def relight(keyed, lit):
    """The lit frame's colour where the figure is opaque, the keyed colour along its edge."""
    out = keyed.astype(np.float32)
    w = np.clip((out[..., 3:] / 255 - 0.9) / 0.08, 0, 1)
    out[..., :3] = w * lit + (1 - w) * out[..., :3]
    return out.round().astype(np.uint8)


src, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
lit = pathlib.Path(sys.argv[3]) if len(sys.argv) > 3 else None
for f in sorted(src.glob("*.png")):
    out = key(np.asarray(Image.open(f).convert("RGB")).astype(np.float32))
    if lit:
        out = relight(
            out, np.asarray(Image.open(lit / f.name).convert("RGB")).astype(np.float32)
        )
    Image.fromarray(out, "RGBA").save(dst / f.name)
print("ok")
