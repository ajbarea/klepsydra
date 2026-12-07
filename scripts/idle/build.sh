#!/usr/bin/env bash
# Rebuild every copy of Heph's idle loop from the unlit square take (klepsydra#783):
#   key.py      keys the backdrop once for the loop: LIT (opaque), KEYED (RGBA), the still mask
#               and how many frames each pixel is keyed whole; it fails on a hard per-frame step
#   compose.py  crops KEYED to his card figure, adds the embers, writes the 2x and 1x frames
# then encodes the portrait (LIT, 640 square) and the card copies with their posters, and runs
# check_backdrop.py on them. Nothing reaches the repo until every step passed.
#
# A rebuild must reproduce the last one (ratchet.py): the decoded take, the still mask and how
# many frames each pixel is keyed, exactly. IDLE_RATCHET=take accepts a newly decoded take and
# still checks the maps; IDLE_RATCHET=reset accepts all, reviewed in the pull request's diff.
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

# one decode, its colour conversion pinned so another host's ffmpeg gives the same pixels
ffmpeg -v error -i "$src" -sws_flags +accurate_rnd+bitexact+full_chroma_int "$work/raw/%03d.png"
"${py[@]}" "$here/key.py" "$work/raw" "$work/lit" "$work/keyed" "$work/still.png" "$work/count.png"
# compose first: it refuses a take that is not the loop's length before the ratchet reads it
"${py[@]}" "$here/compose.py" "$work/keyed" "$work/card"
"${py[@]}" "$here/ratchet.py" "$work/raw" "$work/still.png" "$work/count.png" "$here" \
  "$work/take.sha256" "${IDLE_RATCHET:-}"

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
cp "$work/take.sha256" "$here/backdrop-take.sha256"
echo "built: $(cd "$faces" && echo hephaestus-idle*)"
