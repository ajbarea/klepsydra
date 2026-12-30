#!/usr/bin/env bash
# scripts/ci-gate-clippy.sh: make pre-push's clippy (#745). CI's own command when a file under src-tauri changed or one
# that the Rust compiles in is gone, and no cargo at all otherwise. On this system it finds what CI's Linux job finds: a helper only Windows uses is dead code
# here. Measured 12-29: 74 s in a new worktree, 5 s after an edit, under 1 s when no crate has to be checked again.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/ci-gate-changed.sh
# A file outside that the Rust compiles in (include_str!) can fail it only by being gone.
reached=0
while IFS= read -r f || [[ -n $f ]]; do
  [[ $f != src-tauri/* ]] || reached=1
  [[ -z $f || -e $f ]] || ! grep -rqF --exclude-dir=target --include='*.rs' -- "${f##*/}\"" src-tauri || reached=1
done <"$CI_GATE_CHANGED_FILE"
if (( ! reached )); then
  echo "nothing under src-tauri changed; CI runs clippy"
  exit 0
fi
if ! pkg-config --exists webkit2gtk-4.1; then
  echo "ci-gate-clippy: the app crate needs the headers CI installs: sudo apt-get install -y libwebkit2gtk-4.1-dev libxdo-dev libssl-dev libayatana-appindicator3-dev librsvg2-dev" >&2
  exit 1
fi
cd src-tauri && cargo clippy --workspace --all-targets -- -D warnings
