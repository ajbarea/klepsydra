"""Cut a character's loop from its Vids take (klepsydra#831): the square in the take, scaled to the
640 px square, the window's frames, and its last `xfade` frames blended toward the frames before
its first, so the loop's last frame flows into its first (the way Heph's loop was cut,
kourai-khryseai assets/avatars/anime/idle/hephaestus/tools/loopcut.py).

Exits 1 on a seam the eye catches: the step from the loop's last frame to its first more than
SEAM times its mean step between frames. A character with no [cut] (Heph: his take is already
the loop) gets the take's frames as they are, so build.sh never reads the config itself.

It first refuses a take that is not the config's own (take_sha256): a first build, which the
ratchet cannot check, must still read the right footage. Given only NAME TAKE, it checks that
and stops, so build.sh refuses the wrong file before decoding it.

    build.sh runs it: cut.py NAME TAKE [RAW/ LOOP/]
"""

import hashlib
import pathlib
import shutil
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # python -I adds no script dir
import character  # noqa: E402

SEAM = 1.6
RESIZE = Image.LANCZOS


def square(path, crop):
    """One take frame as the 640 px square, float RGB."""
    im = Image.open(path).convert("RGB")
    x0, y0, x1, y1 = crop
    if x1 > im.width or y1 > im.height:
        raise SystemExit(f"{path.name}: {im.width}x{im.height}, the cut wants {list(crop)}")
    side = character.SQUARE
    return np.asarray(im.crop(crop).resize((side, side), RESIZE)).astype(np.float32)


def blend(seg, before):
    """The loop (N, H, W, 3) with its last len(before) frames blended toward `before`, the
    frames before its first: weights 1/(k+1) .. k/(k+1), so its last frame is nearly the one
    just before its first."""
    k = len(before)
    if not k:
        return seg
    a = (np.arange(1, k + 1) / (k + 1)).astype(np.float32)[:, None, None, None]
    out = seg.copy()
    out[-k:] = seg[-k:] * (1 - a) + before * a
    return out


def mad(a, b):
    return float(np.abs(a.astype(np.float32) - b).mean())


def seam(frames):
    """(the wrap's step, the mean step between frames) over the loop's frames in order, read
    once: mean absolute differences, 0-255."""
    first = prev = None
    steps = []
    for f in frames:
        if prev is None:
            first = f
        else:
            steps.append(mad(f, prev))
        prev = f
    return mad(first, prev), float(np.mean(steps))


def u8(x):
    return np.clip(x.round(), 0, 255).astype(np.uint8)


def cut_frames(files, c):
    """The loop's frames as 8-bit squares, one at a time: only the crossfade's frames and the
    ones they blend toward are held together."""
    s, e = c.window
    k = c.xfade
    for f in files[s : e - k]:
        yield u8(square(f, c.crop))
    if k:
        tail = np.stack([square(f, c.crop) for f in files[e - k : e]])
        before = np.stack([square(f, c.crop) for f in files[s - k : s]])
        yield from u8(blend(tail, before))


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main(name, take, raw=None, dst=None):
    ch = character.load(name)
    if (got := sha256(take)) != ch.take_sha256:
        raise SystemExit(f"{take}: sha256 {got[:12]}, {name}'s take is {ch.take_sha256[:12]} (character.toml)")
    if raw is None:
        print(f"ok {name}'s take")
        return 0
    files = character.frames(raw)
    dst = pathlib.Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    if ch.cut is None:
        for f in files:
            shutil.copyfile(f, dst / f.name)
        print(f"ok {len(files)} frames; no cut, the take is the loop")
        return 0
    s, e = ch.cut.window
    if len(files) < e:
        raise SystemExit(f"{raw}: {len(files)} frames, the window ends at {e}")

    def written():
        for i, f in enumerate(cut_frames(files, ch.cut)):
            Image.fromarray(f, "RGB").save(dst / f"{i + 1:03d}.png")
            yield f

    wrap, step = seam(written())
    bad = wrap > SEAM * step  # a still take (step 0) passes only a wrap of 0
    ratio = f"{wrap / step:.2f}x" if step else "still"
    print(f"{'FAIL' if bad else 'ok'} {e - s} frames; seam {wrap:.2f}, mean step {step:.2f}"
          f" ({ratio}, at most {SEAM}x)")  # fmt: skip
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) not in (3, 5):
        raise SystemExit("usage: cut.py NAME TAKE [RAW/ LOOP/]")
    sys.exit(main(*sys.argv[1:]))
