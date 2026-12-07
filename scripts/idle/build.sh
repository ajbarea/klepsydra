#!/usr/bin/env bash
# Rebuild every copy of Heph's idle loop from the unlit square take (klepsydra#783):
#   key.py      keys the backdrop once for the loop: LIT (opaque), KEYED (RGBA), the still mask;
#               it fails when a pixel bare in two frames is slate in one and grey in the other
#   compose.py  crops KEYED to his card figure, adds the embers, writes the 2x and 1x frames
# then encodes the portrait (LIT, 640 square) and the card copies, with their posters, and runs
# check_backdrop.py on what it wrote. The still mask may grow, never shrink: a key that drops a
# pixel the check used to measure would otherwise hide from it.
#
#   scripts/idle/build.sh heph-idle-take1-square.mp4
#
# The take is kourai-khryseai's 62-frame loop cut from Vids take 1 (fleet-briefing
# review/heph-idle-vids/loops/), 24 fps, its backdrop the flat grey 55.
set -euo pipefail

src=${1:?usage: build.sh heph-idle-take1-square.mp4}
here=$(cd "$(dirname "$0")" && pwd)
out=$here/../../src/fleet/faces/kourai
work=$(mktemp -d)
trap 'rm -rf -- "${work:?}"' EXIT
# the same pins as check_backdrop.py's script block
py=(uv run -q --no-project --with numpy==2.5.5 --with pillow==13.0.0 --with scipy==1.18.1 python -I)

mkdir -p "$work/raw"
ffmpeg -v error -i "$src" "$work/raw/%03d.png"
"${py[@]}" "$here/key.py" "$work/raw" "$work/lit" "$work/keyed" "$work/still.png"
"${py[@]}" -c "
import sys
import numpy as np
from PIL import Image
old, new = (np.asarray(Image.open(p).convert('L')) == 255 for p in sys.argv[1:3])
lost = int((old & ~new).sum())
sys.exit(f'the still mask lost {lost} px the check measured' if lost else 0)
" "$here/backdrop-still.png" "$work/still.png"
cp "$work/still.png" "$here/backdrop-still.png"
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
uv run -q "$here/check_backdrop.py"
