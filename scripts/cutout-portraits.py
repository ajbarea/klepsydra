"""Cut a portrait's figure out of its painted backdrop, for the wall's header band.

The ten kourai portraits ship with transparent cut-outs; the newer ones are
painted on a dark backdrop. This runs rembg's `isnet-anime` model (IS-Net
trained on illustrated characters, SkyTNT/anime-segmentation, Apache-2.0)
once on kourai-khryseai's original (assets/avatars/originals/<name>.jpg or
.png, square, 2048 px) scaled to 1024 px, and
writes assets/portraits/<name>-cutout.webp, which is committed, so scripts/cut-portraits.py needs no model. About 3 s and 1.2 GB a
portrait on CPU; BiRefNet cut as cleanly but needed over 3.5 GB.

A portrait painted on one flat grey (--flat, Athena's v2) needs no model: its idle loop's key
(scripts/idle/key.py still), with the grey, pocket height and smoke of its scripts/idle/<name>/
character.toml, cuts it by its loop's rules, at the portrait's 1024 px.

Usage (rembg 2.0.85 needs pillow below 13): uv run --no-project --with "rembg[cpu]==2.0.85" --with pillow==12.3.0 python -I scripts/cutout-portraits.py <kourai-khryseai> <name>...
Flat: uv run --no-project --python '>=3.12' --with numpy==2.5.5 --with pillow==13.0.0 --with scipy==1.18.1 python -I scripts/cutout-portraits.py --flat <kourai-khryseai> <name>...
"""

import argparse
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PORTRAITS = ROOT / "assets" / "portraits"


def main(kourai: Path, names: list[str], flat: bool = False) -> None:
    if not flat:
        from rembg import new_session, remove

        session = new_session("isnet-anime")
    else:
        sys.path.insert(0, str(ROOT / "scripts" / "idle"))
        import character
        import key

        looks = {name: character.load(name) for name in names}  # refuses a name with no config

    for name in names:
        originals = kourai / "assets" / "avatars" / "originals"
        path = next((p for p in (originals / f"{name}.jpg", originals / f"{name}.png") if p.exists()), None)
        if path is None:
            raise SystemExit(f"{name}: no {name}.jpg or {name}.png in {originals}")
        original = Image.open(path).convert("RGB")
        if original.width != original.height or original.width < 1024:
            raise SystemExit(f"{name}: expected a square of at least 1024 px, got {original.size}")
        portrait = original.resize((1024, 1024), Image.Resampling.LANCZOS)
        if flat:
            ch = looks[name]
            cutout = key.still(portrait, ch.grey, ch.pockets_above, ch.smoke)
        else:
            cutout = remove(portrait, session=session)
        cutout.save(PORTRAITS / f"{name}-cutout.webp", "WEBP", quality=90, method=6)
        print(f"cut out {name}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--flat", action="store_true", help="key each portrait's flat grey by its idle loop's config, no model")
    ap.add_argument("kourai", type=Path, help="the kourai-khryseai clone")
    ap.add_argument("names", nargs="+")
    a = ap.parse_args()
    main(a.kourai, a.names, a.flat)
