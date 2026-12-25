#!/usr/bin/env bash
# Rebuild every copy of a character's idle loop from its unlit take (klepsydra#783, #831), by its
# config NAME/character.toml (character.py):
#   cut.py      a Vids take ([cut]): the square, the loop's frames and its crossfade; it fails on a
#               seam the eye catches. A take that is already the loop goes on as it is.
#   key.py      keys the backdrop once for the loop: LIT (opaque), KEYED (RGBA), the still mask
#               and how many frames each pixel is keyed whole; it fails on a hard per-frame step
#   compose.py  crops KEYED to the card's figure, adds any embers, writes the 2x and 1x frames
# then encodes the portrait (LIT, 640 square) and the card copies with their posters (hevc.py makes
# Safari's, and may need another ffmpeg: IDLE_HEVC_FFMPEG), and runs check_backdrop.py on them. Nothing reaches the repo until every step passed.
#
# A rebuild must reproduce the last one (ratchet.py, the baselines in NAME/): the frames key.py
# reads, the still mask and how many frames each pixel is keyed, exactly. IDLE_RATCHET=take
# accepts a newly decoded take and still checks the maps; IDLE_RATCHET=reset accepts all (a new
# character's first build), reviewed in the pull request's diff.
#
#   scripts/idle/build.sh hephaestus heph-idle-take1-square.mp4
#   scripts/idle/build.sh athena vids-take2.mp4
#
# Each config's `take` names the file (in kourai-khryseai), and cut.py refuses any other by its
# take_sha256.
set -euo pipefail

name=${1:?usage: build.sh NAME TAKE}
src=${2:?usage: build.sh NAME TAKE}
here=$(cd "$(dirname "$0")" && pwd)
faces=$here/../../src/fleet/faces/kourai
# a name, not a path: the copies are written under it into the faces folder and scripts/idle
[[ $name =~ ^[a-z][a-z0-9-]*$ ]] || { echo "build.sh: $name is not a character's name" >&2; exit 2; }
[[ -f $here/$name/character.toml ]] || { echo "build.sh: no $name/character.toml in $here" >&2; exit 2; }
work=$(mktemp -d)
trap 'rm -rf -- "${work:?}"' EXIT
# the same pins as check_backdrop.py's script block
py=(uv run -q --no-project --python '>=3.12' --with numpy==2.5.5 --with pillow==13.0.0 --with scipy==1.18.1 python -I)
out=$work/out
mkdir -p "$work/raw" "$out"

"${py[@]}" "$here/cut.py" "$name" "$src"  # the config's own take, before anything is decoded
# one decode, its colour conversion pinned so another host's ffmpeg gives the same pixels
ffmpeg -v error -i "$src" -sws_flags +accurate_rnd+bitexact+full_chroma_int "$work/raw/%03d.png"
loop=$work/loop
"${py[@]}" "$here/cut.py" "$name" "$src" "$work/raw" "$loop"
"${py[@]}" "$here/key.py" "$name" "$loop" "$work/lit" "$work/keyed" "$work/still.png" "$work/count.png"
# compose first: it refuses a take that is not the loop's length before the ratchet reads it
"${py[@]}" "$here/compose.py" "$name" "$work/keyed" "$work/card"
"${py[@]}" "$here/ratchet.py" "$loop" "$work/still.png" "$work/count.png" "$here/$name" \
  "$work/take.sha256" "${IDLE_RATCHET:-}"

frames=$(find "$loop" -name '*.png' | wc -l)
vp9=(-c:v libvpx-vp9 -b:v 0 -row-mt 1 -an)
ffmpeg -v error -y -framerate 24 -i "$work/lit/%03d.png" "${vp9[@]}" -crf 30 -pix_fmt yuv420p \
  "$out/$name-idle-full.webm"
ffmpeg -v error -y -framerate 24 -i "$work/lit/%03d.png" -c:v libx264 -preset slow -crf 24 \
  -pix_fmt yuv420p -movflags +faststart -an "$out/$name-idle-full.mp4"
for size in 2x 1x; do
  file=$name-idle$([[ $size == 1x ]] && echo -1x || true).webm
  ffmpeg -v error -y -framerate 24 -i "$work/card/$size/%03d.png" "${vp9[@]}" -crf 30 \
    -pix_fmt yuva420p -auto-alt-ref 0 -g "$frames" "$out/$file"
done
"${py[@]}" "$here/hevc.py" "$work/card/2x" "$out/$name-idle.mp4"  # Safari's, which draws no VP9 alpha
"${py[@]}" -c "
import sys
from PIL import Image
lit, card, out, name = sys.argv[1:5]
Image.open(lit).save(f'{out}/{name}-idle-full.webp', quality=90, method=6)
Image.open(card).save(f'{out}/{name}-idle.webp', quality=90, alpha_quality=100, method=6)
" "$work/lit/001.png" "$work/card/2x/000.png" "$out" "$name"
uv run -q "$here/check_backdrop.py" --faces "$out" --character "$name" --still "$work/still.png"

cp "$out/$name"-idle* "$faces/"
cp "$work/still.png" "$here/$name/backdrop-still.png"
cp "$work/count.png" "$here/$name/backdrop-keyed.png"
cp "$work/take.sha256" "$here/$name/backdrop-take.sha256"
echo "built: $(cd "$faces" && echo "$name"-idle*)"
