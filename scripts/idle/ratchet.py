"""A rebuild of Heph's idle loop must reproduce the last one (klepsydra#783).

The baselines beside this file: backdrop-take.sha256 (the decoded take's pixels, the frames
key.py reads), backdrop-still.png (where the check measures) and backdrop-keyed.png (how many
frames each pixel is keyed whole). A key that keys less or more than before, or a take that
decodes differently, is refused, by name. IDLE_RATCHET=take accepts a newly decoded take while
the two maps must still match; IDLE_RATCHET=reset accepts everything, for a new take or a key
change meant to move them, reviewed in the pull request's diff.

    build.sh runs it: ratchet.py RAW/ STILL.png COUNT.png BASELINES/ OUT.sha256 [take|reset]
"""

import hashlib
import pathlib
import sys

import numpy as np
from PIL import Image

# each baseline, and which of the new maps it must equal
MAPS = (("backdrop-still.png", 0), ("backdrop-keyed.png", 1))
RESET = " (IDLE_RATCHET=reset to accept)"


def take_hash(raw_dir):
    """sha256 over every frame's pixels, in order, with its shape."""
    h = hashlib.sha256()
    for f in sorted(pathlib.Path(raw_dir).glob("*.png")):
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
            errs.append("the decoded take differs from the last build (another take or decoder;"
                        " IDLE_RATCHET=take keeps the maps' check)")  # fmt: skip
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
