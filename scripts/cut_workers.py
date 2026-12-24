# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow==13.0.0"]
# ///
"""The workers' portraits (klepsydra#824): one canvas, one scale, painted past the foot of every card.

Each source in assets/portraits/workers/ has a line in marks.json: where its eyes, chin and head
sit, read by eye off the ruled sheet (`--sheet`), and the picture's SHA-256, so a new picture
needs new marks. From those the picture is moved and scaled onto the shared canvas:

- 9:16, the eyes 18.3% down, the eyes-to-chin distance 9.6% of the height, the head near 48% across;
- never pushed past a side or the top, so a wide pose gets a slightly smaller head;
- the body running off the bottom edge: no fade, no gap.

`check` says what puts a picture out of that range. The cut writes every size the wall uses, the
theme's "head" and "stand", and LICENSES.json, or nothing when any picture is out of range. A
character with no line in marks.json keeps the picture scripts/cut-portraits.py cuts: to go back,
take the line and the source out, run that script, and put the theme's old line back by git (the
"stand" it prints is not the one the theme held).

    uv run scripts/cut_workers.py              cut them all
    uv run scripts/cut_workers.py --check      change nothing, exit 1 if one is out of range or stale
    uv run scripts/cut_workers.py --sheet PNG  every fitted picture on the shared lines, to judge by eye
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "assets" / "portraits" / "workers"
FACES = ROOT / "src" / "fleet" / "faces"
THEME = ROOT / "src" / "fleet" / "themes" / "kourai.json"

SIZE = (1080, 1920)  # the sources and the fitted canvas
EYES, FACE, MIDDLE = 0.183, 0.096, 0.48  # the eye line and eyes to chin, of the height; the head, of the width
EDGE = 0.01  # left clear at each side
FACE_RANGE = (0.09, 0.103)  # a wide pose may shrink the head this far, a short one grow it
MIDDLE_RANGE = (0.44, 0.54)
CUT_MOST = 0.08  # of a side's height the art may touch
ALPHA = 40  # painted, not a soft edge

STAND_PX = 440  # twice a worker's column on the wall (wall.css --stand-w); the 1x copy is half
FIGURE_PX = 384  # the small card's half figure: the canvas's top square
FULL_PX = 864  # the whole portrait
HEAD_SIDE = 0.28  # the round face's crop, of the height
HEAD_TOP = 0.05
# The mean difference, of 255, a committed file may have from a fresh cut: the encoder's own is at most 2.6 (4.8 at
# 96 px), and marks read 0.3 points off make 4.5 or more (9.3 at 96 px).
STALE, STALE_SMALLEST = 4.0, 7.0
LICENSE = "MIT (Copyright (c) 2026 AJ Barea)"
SOURCE = "AJ Barea, generated with Nano Banana 3 in the Gemini app (assets/portraits/workers/{name}.webp, its prompt in PROMPTS.md there), {what}"


def painted(alpha: Image.Image) -> Image.Image:
    return alpha.point(lambda v: 255 if v > ALPHA else 0)


def share(line: Image.Image) -> float:
    """How much of a one-pixel strip is painted, 0 to 1."""
    return ImageStat.Stat(painted(line)).mean[0] / 255


def fit(source: Image.Image, mark: dict) -> tuple[Image.Image, dict]:
    """`source` on the shared canvas, and where its face landed ({eyes, face, middle}, fractions)."""
    w, h = SIZE
    if source.size != SIZE:
        raise ValueError(f"expected {w} x {h}, got {source.size[0]} x {source.size[1]}")
    if missing := {"eyes", "chin", "middle"} - mark.keys():
        raise ValueError(f"its line in marks.json has no {', '.join(sorted(missing))}")
    if words := [k for k in ("eyes", "chin", "middle") if isinstance(mark[k], bool) or not isinstance(mark[k], (int, float))]:
        raise ValueError(f"its line in marks.json has no number for {', '.join(words)}")
    eyes, chin, middle = mark["eyes"] / 100, mark["chin"] / 100, mark["middle"] / 100
    if chin <= eyes:
        raise ValueError(f"its chin ({mark['chin']}) is not under its eyes ({mark['eyes']})")
    if not (box := painted(source.getchannel("A")).getbbox()):
        raise ValueError("nothing is painted on it")
    left, top, right, low = box
    if not top < eyes * h < low - 1:
        raise ValueError(f"its eyes ({mark['eyes']}) are not on what is painted")
    want = FACE / (chin - eyes)
    widest = (1 - 2 * EDGE) * w / (right - left)
    roof = (EYES - 0.005) * h / (eyes * h - top)
    floor = (1 - EYES) * h / (low - eyes * h)
    k = max(min(want, widest, roof), floor)
    x = MIDDLE * w - middle * w * k
    if (right - left) * k <= (1 - 2 * EDGE) * w + 1:
        x = min(max(x, EDGE * w - left * k), (1 - EDGE) * w - right * k)
    else:
        x = (w - (left + right) * k) / 2
    canvas = Image.new("RGBA", SIZE)
    canvas.paste(source.resize((round(w * k), round(h * k)), Image.Resampling.LANCZOS), (round(x), round(EYES * h - eyes * h * k)))
    return canvas, {"eyes": EYES, "face": (chin - eyes) * k, "middle": (x + middle * w * k) / w}


def faults(canvas: Image.Image, at: dict) -> list[str]:
    """What is out of the shared range on a fitted picture."""
    w, h = canvas.size
    alpha = canvas.getchannel("A")
    out = []
    if not FACE_RANGE[0] <= at["face"] <= FACE_RANGE[1]:
        out.append(f"the face is {at['face']:.1%} of the height, want {FACE_RANGE[0]:.1%} to {FACE_RANGE[1]:.1%}")
    if not MIDDLE_RANGE[0] <= at["middle"] <= MIDDLE_RANGE[1]:
        out.append(f"the head is {at['middle']:.0%} across, want {MIDDLE_RANGE[0]:.0%} to {MIDDLE_RANGE[1]:.0%}")
    foot = alpha.crop((0, h - 1, w, h))
    if share(foot) < 0.2:
        out.append(f"the art stops short of the bottom edge ({share(foot):.0%} of it painted)")
    band = alpha.crop((0, round(0.97 * h), w, h))
    solid = ImageStat.Stat(band, painted(band)).mean[0] if painted(band).getbbox() else 0
    if solid < 230:
        out.append(f"the art fades at the bottom edge (its foot is {solid / 255:.0%} opaque)")
    if share(alpha.crop((0, 0, w, 1))) > 0:
        out.append("the art is cut at the top")
    for side, x in (("left", 0), ("right", w - 1)):
        if (cut := share(alpha.crop((x, 0, x + 1, h)))) > CUT_MOST:
            out.append(f"the art is cut along {cut:.0%} of the {side} side")
    return out


def accent_disc(px: int, accent: str) -> Image.Image:
    """The ground behind a round face: the character's colour, dark, lighter in the middle."""
    tone = [int(accent[i : i + 2], 16) for i in (1, 3, 5)]

    def mix(part: float) -> Image.Image:
        return Image.new("RGB", (px, px), tuple(round(g + (t - g) * part) for t, g in zip(tone, (24, 21, 18))))

    return Image.composite(mix(0.05), mix(0.34), Image.radial_gradient("L").resize((px, px))).convert("RGBA")


def cuts(canvas: Image.Image, at: dict, accent: str) -> dict[str, tuple[Image.Image, str]]:
    """Every file one worker needs: its picture and what it is."""
    w, h = canvas.size

    def tall(px: int) -> Image.Image:
        return canvas.resize((px, round(px * h / w)), Image.Resampling.LANCZOS)

    side, top = round(HEAD_SIDE * h), round(HEAD_TOP * h)
    left = round(at["middle"] * w - side / 2)
    head = canvas.crop((left, top, left + side, top + side))
    out = {
        "stand": (tall(STAND_PX), f"on the shared canvas, {STAND_PX} px wide"),
        "stand-1x": (tall(STAND_PX // 2), f"on the shared canvas, {STAND_PX // 2} px wide"),
        "full": (tall(FULL_PX), f"on the shared canvas, {FULL_PX} px wide"),
        "figure": (canvas.crop((0, 0, w, w)).resize((FIGURE_PX, FIGURE_PX), Image.Resampling.LANCZOS), f"head to waist, {FIGURE_PX} px"),
    }
    for px in (96, 192):
        face = accent_disc(px, accent)
        face.alpha_composite(head.resize((px, px), Image.Resampling.LANCZOS))
        out[str(px)] = (face.convert("RGB"), f"head cropped and scaled to {px} px")
    return out


def frame(at: dict) -> dict[str, list[float]]:
    """The theme's "stand" ([aspect, head x, head y]) and "head" ([x, y, radius] in the half figure)."""
    x = round(at["middle"], 3)
    return {"stand": [SIZE[0] / SIZE[1], x, 0.18], "head": [x, round(0.183 * SIZE[1] / SIZE[0], 3), 0.17]}


def put_frame(text: str, name: str, values: dict[str, list[float]]) -> str:
    """The theme's text with `name`'s line holding `values`; its layout stays one character a line."""
    lines = text.split("\n")
    at = [i for i, line in enumerate(lines) if f'"face": "{name}"' in line]
    if len(at) != 1:
        raise ValueError(f"{name}: {len(at)} lines in {THEME.name}")
    for key, value in values.items():
        lines[at[0]] = re.sub(rf'"{key}": \[[^\]]*\]', f'"{key}": {json.dumps(value)}', lines[at[0]], count=1)
    return "\n".join(lines)


def apart(a: Image.Image, b: Image.Image) -> float:
    """The mean difference of two pictures laid on one grey, 0 to 255: what a viewer could see."""
    if a.size != b.size:
        return 255.0
    ground = Image.new("RGBA", a.size, (90, 85, 80, 255))
    flat = [Image.alpha_composite(ground, p.convert("RGBA")).convert("RGB") for p in (a, b)]
    return sum(ImageStat.Stat(ImageChops.difference(*flat)).mean) / 3


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--check", action="store_true", help="change nothing; exit 1 if a picture is out of range or a file is stale")
    parser.add_argument("--sheet", type=Path, help="write every fitted picture on the shared lines to this PNG")
    args = parser.parse_args(argv)
    marks = json.loads((SOURCES / "marks.json").read_text())
    theme = THEME.read_text()
    accents = {c["face"]: c["accent"] for c in json.loads(theme)["characters"].values()}
    licenses = json.loads((FACES / "LICENSES.json").read_text())
    sheet, bad, cut = [], [], {}
    bad += [f"{p.stem}: its picture has no line in marks.json" for p in sorted(SOURCES.glob("*.webp")) if p.stem not in marks]
    for name, mark in sorted(marks.items()):
        if name not in accents:
            bad.append(f"{name}: no character in {THEME.name} has this face")
            continue
        mark = mark if isinstance(mark, dict) else {}
        path = SOURCES / f"{name}.webp"
        if not path.exists():
            bad.append(f"{name}: marks.json has a line for it, and there is no picture")
            continue
        if hashlib.sha256(path.read_bytes()).hexdigest() != mark.get("sha256"):
            bad.append(f"{name}: the picture is not the one its marks were read from; read them again off --sheet")
            continue
        try:
            canvas, at = fit(Image.open(path).convert("RGBA"), mark)
        except ValueError as fault:
            bad.append(f"{name}: {fault}")
            continue
        bad += [f"{name}: {fault}" for fault in faults(canvas, at)]
        sheet.append((name, canvas))
        files = {f"kourai/{name}-{kind}.webp": made for kind, made in cuts(canvas, at, accents[name]).items()}
        lines = {file: {"source": SOURCE.format(name=name, what=what), "license": LICENSE} for file, (_, what) in files.items()}
        if args.check:
            if put_frame(theme, name, frame(at)) != theme:
                bad.append(f"{name}: {THEME.name} does not hold this picture's head and stand")
            for file, (image, _) in files.items():
                if not (FACES / file).exists() or apart(Image.open(FACES / file), image) > (STALE_SMALLEST if image.width == 96 else STALE):
                    bad.append(f"{file}: not cut from this picture")
                if licenses.get(file) != lines[file]:
                    bad.append(f"{file}: LICENSES.json does not say where it is from")
        elif not args.sheet:
            theme = put_frame(theme, name, frame(at))
            cut |= {file: image for file, (image, _) in files.items()}
            licenses |= lines
            print(f"{name}: face {at['face']:.2%} of the height, head {at['middle']:.1%} across")
    if args.sheet and sheet:
        step = SIZE[0] // 4
        page = Image.new("RGB", (step * len(sheet), SIZE[1] // 4 + 24), (40, 37, 34))
        pen = ImageDraw.Draw(page)
        for i, (name, canvas) in enumerate(sheet):
            small = canvas.resize((step, SIZE[1] // 4), Image.Resampling.LANCZOS)
            page.paste(small, (i * step, 0), small)
            pen.text((i * step + 6, SIZE[1] // 4 + 6), name, fill=(240, 240, 240))
        for y in (EYES, EYES + FACE):
            pen.line((0, y * SIZE[1] / 4, page.width, y * SIZE[1] / 4), fill=(80, 220, 255))
        page.save(args.sheet)
    if bad:
        print("\n".join(bad), file=sys.stderr)
        return 1
    if not args.check and not args.sheet:
        for file, image in cut.items():
            image.save(FACES / file, "WEBP", quality=84 if image.width >= STAND_PX else 93, alpha_quality=92, method=6)  # a small file loses more, and costs little
        THEME.write_text(theme)
        (FACES / "LICENSES.json").write_text(json.dumps(dict(sorted(licenses.items())), indent=2) + "\n")
    print(f"{len(marks)} workers in range" + (", every file cut from its picture" if args.check else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
