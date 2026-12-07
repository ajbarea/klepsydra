#!/usr/bin/env bash
# Rebuild every copy of Heph's idle loop from the unlit square take (klepsydra#783):
#   key.py      keys the backdrop once for the loop: LIT (opaque), KEYED (RGBA), the still mask
#               and how many frames each pixel is keyed whole; it fails on a hard per-frame step
#   compose.py  crops KEYED to his card figure, adds the embers, writes the 2x and 1x frames
# then encodes the portrait (LIT, 640 square) and the card copies with their posters, and runs
# check_backdrop.py on them. Nothing reaches the repo until every step passed.
#
# The still mask and the keyed counts may only grow from one build to the next: a key that
# keys a pixel in fewer frames, or drops one the check measured, is refused. For a new take,
# or a change that means to key less, run it with IDLE_RATCHET=reset and review the two PNGs'
# diff in the pull request.
#
#   scripts/idle/build.sh heph-idle-take1-square.mp4
#
# The take is kourai-khryseai's 62-frame loop cut from Vids take 1 (fleet-briefing
# review/heph-idle-vids/loops/), 24 fps, its backdrop the flat grey 55.
set -euo pipefail

src=${1:?usage: build.sh heph-idle-take1-square.mp4}
here=$(cd "$(dirname "$0")" && pwd)
faces=$here/../../src/fleet/faces/kourai
work=$(mktemp -d)
trap 'rm -rf -- "${work:?}"' EXIT
# the same pins as check_backdrop.py's script block
py=(uv run -q --no-project --with numpy==2.5.5 --with pillow==13.0.0 --with scipy==1.18.1 python -I)
out=$work/out
mkdir -p "$work/raw" "$out"

ffmpeg -v error -i "$src" "$work/raw/%03d.png"
"${py[@]}" "$here/key.py" "$work/raw" "$work/lit" "$work/keyed" "$work/still.png" "$work/count.png"
if [[ ${IDLE_RATCHET:-} != reset ]]; then
  "${py[@]}" -c "
import pathlib, sys
import numpy as np
from PIL import Image
lost = []
for old, new in zip(sys.argv[1::2], sys.argv[2::2]):
    if pathlib.Path(old).exists():
        o, n = (np.asarray(Image.open(p).convert('L')).astype(int) for p in (old, new))
        if (n < o).any():
            lost.append(f'{pathlib.Path(old).name}: {int((n < o).sum())} px fell')
sys.exit('; '.join(lost) + ' (IDLE_RATCHET=reset to accept)' if lost else 0)
" "$here/backdrop-still.png" "$work/still.png" "$here/backdrop-keyed.png" "$work/count.png"
fi
"${py[@]}" "$here/compose.py" "$work/keyed" "$work/card"

vp9=(-c:v libvpx-vp9 -b:v 0 -row-mt 1 -an)
ffmpeg -v error -y -framerate 24 -i "$work/lit/%03d.png" "${vp9[@]}" -crf 30 -pix_fmt yuv420p \
  "$out/hephaestus-idle-full.webm"
ffmpeg -v error -y -framerate 24 -i "$work/lit/%03d.png" -c:v libx264 -preset slow -crf 24 \
  -pix_fmt yuv420p -movflags +faststart -an "$out/hephaestus-idle-full.mp4"
for size in 2x 1x; do
  name=hephaestus-idle$([[ $size == 1x ]] && echo -1x || true).webm
  ffmpeg -v error -y -framerate 24 -i "$work/card/$size/%03d.png" "${vp9[@]}" -crf 30 \
    -pix_fmt yuva420p -auto-alt-ref 0 -g 62 "$out/$name"
done
"${py[@]}" -c "
import sys
from PIL import Image
lit, card, out = sys.argv[1:4]
Image.open(lit).save(out + '/hephaestus-idle-full.webp', quality=90, method=6)
Image.open(card).save(out + '/hephaestus-idle.webp', quality=90, alpha_quality=100, method=6)
" "$work/lit/001.png" "$work/card/2x/000.png" "$out"
uv run -q "$here/check_backdrop.py" --faces "$out" --still "$work/still.png"

cp "$out"/hephaestus-idle* "$faces/"
cp "$work/still.png" "$here/backdrop-still.png"
cp "$work/count.png" "$here/backdrop-keyed.png"
echo "built: $(cd "$faces" && echo hephaestus-idle*)"
