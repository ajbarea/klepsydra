"""A rebuild of a character's idle loop must reproduce the last one (klepsydra#783).

The baselines in the character's folder (scripts/idle/<name>/): backdrop-take.sha256 (the pixels of the frames
key.py reads: the decoded take, cut by the character's [cut] when it has one), backdrop-still.png
(where the check measures) and backdrop-keyed.png (how many frames each pixel is keyed whole). A
key that keys less or more than before, or frames that differ (another take, decoder or [cut]),
are refused, by name. IDLE_RATCHET=take accepts new frames while the two maps must still match;
IDLE_RATCHET=reset accepts everything, for a new take, cut or key meant to move them, reviewed in
the pull request's diff.

    build.sh runs it: ratchet.py RAW/ STILL.png COUNT.png scripts/idle/NAME/ OUT.sha256 [take|reset]
"""

import hashlib
import pathlib
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # python -I adds no script dir
import character  # noqa: E402

# each baseline, and which of the new maps it must equal
MAPS = (("backdrop-still.png", 0), ("backdrop-keyed.png", 1))
RESET = " (IDLE_RATCHET=reset to accept)"


def take_hash(raw_dir):
    """sha256 over every frame's pixels, in order, with its shape."""
    h = hashlib.sha256()
    for f in character.frames(raw_dir):
        a = np.asarray(Image.open(f).convert("RGB"))
        h.update(repr(a.shape).encode())
        h.update(a.tobytes())
    return h.hexdigest()


def read(path):
    return np.asarray(Image.open(path).convert("L")).astype(int)


def compare(digest, maps, baselines, mode=""):
    """The refusals for a rebuild: digest of the take, maps (still, count) as arrays."""
    if mode == "reset":
        return []
    base = pathlib.Path(baselines)
    errs = []
    old_take = base / "backdrop-take.sha256"
    if mode != "take":
        if not old_take.exists():
            errs.append(f"no {old_take.name} from the last build")
        elif old_take.read_text().split() != [digest]:
            errs.append("the frames key.py reads differ from the last build (another take, decoder"
                        " or [cut]; IDLE_RATCHET=take keeps the maps' check)")  # fmt: skip
    for name, i in MAPS:
        path = base / name
        if not path.exists():
            errs.append(f"no {name} from the last build")
            continue
        old, new = read(path), maps[i]
        if old.shape != new.shape:
            errs.append(f"{name}: {old.shape} last build, {new.shape} now")
        elif (new != old).any():
            errs.append(
                f"{name}: {int((new < old).sum())} px fell, {int((new > old).sum())} rose"
            )
    return [e + RESET for e in errs]


def main(raw, still, count, baselines, out, mode=""):
    digest = take_hash(raw)
    pathlib.Path(out).write_text(digest + "\n")
    errs = compare(digest, (read(still), read(count)), baselines, mode)
    for e in errs:
        print(e, file=sys.stderr)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:7]))
