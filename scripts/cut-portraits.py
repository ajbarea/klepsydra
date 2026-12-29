"""Cut the orchestrators' portraits to the fleet's faces, as 96 px and 192 px
WebP, with a LICENSES.json entry for each file. The workers' come from
scripts/cut_workers.py; a name taken out of its marks.json
(assets/portraits/workers/) is cut here again. Ten come from the head of the
kourai-khryseai 640 px neutral portraits; six (chronos, argos, hermes, elpis, hesychia,
athena) come from this repo's assets/portraits/<name>.jpg.

Each character also gets a half-figure cut-out for the card's header band
(<name>-figure.webp, 384 px with alpha: kourai's transparent portraits, or
assets/portraits/<name>-cutout.webp from scripts/cutout-portraits.py) and its
whole portrait for the portrait dialog (<name>-full.webp, at its own size up
to 768 px, never upscaled), and its whole figure for a full Comfortable card
(<name>-stand.webp at STAND_PX wide and <name>-stand-1x.webp at half that: the
cut-out cropped to its own figure, every cut edge faded; klepsydra#388). It
prints each figure's kourai.json "stand": its aspect and where its head sits.
A character with an idle loop stands as its loop's first frame instead
(scripts/idle/compose.py), so it gets no stand files.

Usage: uv run --no-project --with pillow==13.0.0 --with numpy python -I scripts/cut-portraits.py <kourai-khryseai> <faces dir>
"""

import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
KOURAI = ("aidos", "aletheia", "cupid", "dokimasia", "hephaestus", "kallos", "metis", "mneme", "puck", "techne")
NEW = ("argos", "athena", "chronos", "elpis", "hermes", "hesychia")
ON_CANVAS = json.loads((ROOT / "assets" / "portraits" / "workers" / "marks.json").read_text())
NAMES = tuple(sorted({*KOURAI, *NEW} - {*ON_CANVAS}))
# (left, top, right, bottom) of the head in the source portrait. Hephaestus
# stands right of centre at his anvil. The NEW boxes are in the 1024 px
# JPEGs, framed like Hephaestus: head and beard in the upper middle, one
# shoulder entering the circle. Athena's v2 (2026-12-10) stands at her table, knees up: her box is
# her head and shoulders. Hermes's hat wings clip; his face and brim stay.
HEAD = (
    {name: (180, 20, 460, 300) for name in KOURAI}
    | {"hephaestus": (250, 20, 530, 300)}
    | {"chronos": (242, 20, 842, 620), "argos": (268, 20, 768, 520), "hermes": (266, 30, 786, 550), "elpis": (270, 20, 750, 500), "hesychia": (212, 20, 772, 580), "athena": (375, 84, 655, 364)}
)
SIZES = (96, 192)
# (left, top, right, bottom) of the square half-figure: the head in the upper
# middle, cut at the waist. Five newer portraits are already half-figures; Athena's is cut to
# her head and waist, the owl at her shoulder.
# Cupid's wings reach her portrait's edges, so she is cut whole: the figure breaks the card's frame (#247).
FIGURE = {
    "aidos": (110, 13, 558, 461), "aletheia": (90, 17, 538, 465), "cupid": (0, 0, 640, 640),
    "dokimasia": (103, 14, 551, 462), "hephaestus": (102, 15, 550, 463), "kallos": (109, 10, 557, 458),
    "metis": (189, 0, 637, 448), "mneme": (101, 14, 549, 462), "puck": (105, 31, 553, 479),
    "techne": (110, 0, 558, 448),
} | {name: (0, 0, 1024, 1024) for name in NEW} | {"athena": (235, 85, 795, 645)}
FIGURE_PX = 384
# The stand's width at 2x the card's 220 px column (wall.css --stand-w); the 1x copy is half.
STAND_PX = 440
# A character with an idle loop (its theme entry's "idle") stands as the loop's first frame.
LOOPS = tuple(
    c["face"] for c in json.loads((ROOT / "src" / "fleet" / "themes" / "kourai.json").read_text())["characters"].values() if "idle" in c
)
FULL_MAX = 768
SOURCE = (
    "kourai-khryseai assets/avatars/vn/{name}_neutral.png "
    "(https://github.com/ajbarea/kourai-khryseai), head cropped and scaled to {size} px"
)
LICENSE = "MIT (kourai-khryseai LICENSE, Copyright (c) 2026 AJ Barea)"
NEW_SOURCE = (
    "AJ Barea, generated from the prompts in kourai-khryseai assets/avatars/originals/portrait-prompts.md "
    "(assets/portraits/{name}.jpg), head cropped and scaled to {size} px"
)
NEW_LICENSE = "MIT (Copyright (c) 2026 AJ Barea)"
FIGURE_SOURCE = (
    "kourai-khryseai assets/avatars/vn/{name}_transparent.png (https://github.com/ajbarea/kourai-khryseai), "
    "half-figure cropped and scaled to {size} px"
)
NEW_FIGURE_SOURCE = (
    "AJ Barea, generated from the prompts in kourai-khryseai assets/avatars/originals/portrait-prompts.md; cut out of its backdrop "
    "by scripts/cutout-portraits.py (rembg isnet-anime, Apache-2.0) as assets/portraits/{name}-cutout.webp, "
    "scaled to {size} px"
)
STAND_SOURCE = (
    "kourai-khryseai assets/avatars/vn/{name}_transparent.png (https://github.com/ajbarea/kourai-khryseai), "
    "the whole figure cropped to itself, its cut edges faded, scaled to {size} px wide"
)
NEW_STAND_SOURCE = (
    "AJ Barea, generated from the prompts in kourai-khryseai assets/avatars/originals/portrait-prompts.md; cut out of its backdrop "
    "by scripts/cutout-portraits.py (rembg isnet-anime, Apache-2.0) as assets/portraits/{name}-cutout.webp, "
    "the whole figure cropped to itself, its cut edges faded, scaled to {size} px wide"
)
# Painted on one flat grey: cut out by its idle loop's key, not the model (cutout-portraits.py --flat).
FLAT = ("athena",)
FLAT_FIGURE_SOURCE = (
    "AJ Barea, generated from the prompts in kourai-khryseai assets/avatars/originals/portrait-prompts.md; cut out of its flat grey "
    "backdrop by scripts/cutout-portraits.py --flat (scripts/idle/key.py) as assets/portraits/{name}-cutout.webp, "
    "head to waist, scaled to {size} px"
)
FULL_SOURCE = "kourai-khryseai assets/avatars/vn/{name}_neutral.png (https://github.com/ajbarea/kourai-khryseai), whole, {size} px"
NEW_FULL_SOURCE = "AJ Barea, generated from the prompts in kourai-khryseai assets/avatars/originals/portrait-prompts.md (assets/portraits/{name}.jpg), whole, {size} px"


def cut_stand(cutout: Image.Image, name: str, faces: Path) -> list[float]:
    """Write `name`'s stand at STAND_PX and half; return [aspect, head x, head y] in its frame.

    The crop is the figure's own box (alpha over 8, 2 px spare). Where the box meets the
    source's edge the art was cut there (a portrait's foot, Cupid's wings): that edge fades out
    over FADE of the stand, so the card never shows a straight cut. The
    head is kourai.json's "head" (a point in FIGURE's box), carried into the new frame.
    """
    import numpy as np

    w0, h0 = cutout.size
    x0, y0, x1, y1 = cutout.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    x0, y0, x1, y1 = max(x0 - 2, 0), max(y0 - 2, 0), min(x1 + 2, w0), min(y1 + 2, h0)
    stand = cutout.crop((x0, y0, x1, y1))
    w, h = stand.size
    a = np.asarray(stand).astype(np.float32)
    yy, xx = np.arange(h, dtype=np.float32)[:, None], np.arange(w, dtype=np.float32)[None, :]
    keep = np.ones((h, w), np.float32)
    if y1 == h0:
        keep *= np.clip((h - 1 - yy) / (FADE["foot"] * h), 0, 1) ** 1.4
    if y0 == 0:
        keep *= np.clip(yy / (FADE["side"] * w), 0, 1)
    if x0 == 0:
        keep *= np.clip(xx / (FADE["side"] * w), 0, 1)
    if x1 == w0:
        keep *= np.clip((w - 1 - xx) / (FADE["side"] * w), 0, 1)
    a[..., 3] *= keep
    stand = Image.fromarray(a.round().astype(np.uint8), "RGBA")
    for file, px in ((f"kourai/{name}-stand.webp", STAND_PX), (f"kourai/{name}-stand-1x.webp", STAND_PX // 2)):
        stand.resize((px, round(px * h / w)), Image.Resampling.LANCZOS).save(faces / file, "WEBP", quality=82, alpha_quality=90, method=6)
    theme = json.loads((ROOT / "src" / "fleet" / "themes" / "kourai.json").read_text())
    hx, hy = next(c["head"] for c in theme["characters"].values() if c["face"] == name)[:2]
    fx0, fy0, fx1, fy1 = FIGURE[name]
    sx, sy = fx0 + hx * (fx1 - fx0), fy0 + hy * (fy1 - fy0)
    return [round(w / h, 4), round((sx - x0) / w, 3), round((sy - y0) / h, 3)]


# A stand's fades, as fractions: the foot of its height, any other cut edge of its width.
FADE = {"foot": 0.12, "side": 0.05}


def main(kourai: Path, faces: Path) -> None:
    licenses_path = faces / "LICENSES.json"
    licenses = json.loads(licenses_path.read_text())
    (faces / "kourai").mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        new = name in NEW
        path = ROOT / "assets" / "portraits" / f"{name}.jpg" if new else kourai / "assets" / "avatars" / "vn" / f"{name}_neutral.png"
        portrait = Image.open(path).convert("RGB")
        expected = (1024, 1024) if new else (640, 640)
        if portrait.size != expected:
            raise SystemExit(f"{name}: expected {expected}, got {portrait.size}")
        head = portrait.crop(HEAD[name])
        for size in SIZES:
            file = f"kourai/{name}-{size}.webp"
            head.resize((size, size), Image.Resampling.LANCZOS).save(faces / file, "WEBP", quality=82, method=6)
            licenses[file] = (
                {"source": NEW_SOURCE.format(name=name, size=size), "license": NEW_LICENSE}
                if new
                else {"source": SOURCE.format(name=name, size=size), "license": LICENSE}
            )
        cutout = ROOT / "assets" / "portraits" / f"{name}-cutout.webp" if new else kourai / "assets" / "avatars" / "vn" / f"{name}_transparent.png"
        figure = Image.open(cutout).convert("RGBA")
        if figure.size != expected:  # FIGURE's boxes are in the source's pixels
            raise SystemExit(f"{name}: expected {expected}, got {figure.size} in {cutout.name}")
        figure = figure.crop(FIGURE[name]).resize((FIGURE_PX, FIGURE_PX), Image.Resampling.LANCZOS)
        figure.save(faces / f"kourai/{name}-figure.webp", "WEBP", quality=82, alpha_quality=90, method=6)
        licenses[f"kourai/{name}-figure.webp"] = {
            "source": (FLAT_FIGURE_SOURCE if name in FLAT else NEW_FIGURE_SOURCE if new else FIGURE_SOURCE).format(name=name, size=FIGURE_PX),
            "license": NEW_LICENSE if new else LICENSE,
        }
        if name in LOOPS:  # it stands as its loop's poster: an earlier still stand is dropped
            for file in (f"kourai/{name}-stand.webp", f"kourai/{name}-stand-1x.webp"):
                (faces / file).unlink(missing_ok=True)
                licenses.pop(file, None)
        else:
            print(f'"{name}": "stand": {json.dumps(cut_stand(Image.open(cutout).convert("RGBA"), name, faces))}')
            for file, size in ((f"kourai/{name}-stand.webp", STAND_PX), (f"kourai/{name}-stand-1x.webp", STAND_PX // 2)):
                licenses[file] = {
                    "source": (NEW_STAND_SOURCE if new else STAND_SOURCE).format(name=name, size=size),
                    "license": NEW_LICENSE if new else LICENSE,
                }
        full_px = min(FULL_MAX, portrait.size[0])
        portrait.resize((full_px, full_px), Image.Resampling.LANCZOS).save(faces / f"kourai/{name}-full.webp", "WEBP", quality=80, method=6)
        licenses[f"kourai/{name}-full.webp"] = {
            "source": (NEW_FULL_SOURCE if new else FULL_SOURCE).format(name=name, size=full_px),
            "license": NEW_LICENSE if new else LICENSE,
        }
    licenses_path.write_text(json.dumps(dict(sorted(licenses.items())), indent=2) + "\n")
    print(f"cut {len(NAMES)} portraits at {', '.join(map(str, SIZES))} px")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
