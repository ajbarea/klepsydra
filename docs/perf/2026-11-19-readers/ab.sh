#!/usr/bin/env bash
# The readcost example on both builds, natively on Windows, three alternating
# runs on one copy of the data folder. The before checkout is origin/main with
# before.patch applied. Builds first, so no run shares the PC with a compiler.
# usage: ab.sh <before-checkout> <after-checkout> <data-folder-name> [calls] >ab.txt
#   data-folder-name: a folder in C:\Users\<user>\klepsydra-perf
set -euo pipefail
before=$1 after=$2 data=$3 calls=${4:-100}
[[ $data =~ ^[A-Za-z0-9._-]+$ && $calls =~ ^[0-9]+$ ]] || { echo "bad data folder or calls" >&2; exit 2; }
# shellcheck disable=SC2016  # PowerShell source: $env: must reach pwsh unexpanded.
tools='$env:Path = "$env:USERPROFILE\.cargo\bin;" + $env:Path'
build() { # CHECKOUT STAGE
  local stage=/mnt/c/Users/$USER/$2
  [[ -f $stage/src-tauri/Cargo.toml ]] || { echo "$stage is no stage: run scripts/build-windows.sh there first" >&2; exit 2; }
  rsync -a --delete --exclude 'src-tauri/target/' --exclude 'node_modules/' --exclude '.git' --exclude '.claude/' \
    --exclude '.klepsydra-stage' "$1"/ "${stage:?}"/
  powershell.exe -NoProfile -Command "$tools; cd 'C:\Users\\$USER\\$2\src-tauri'; cargo build -q --release -p klepsydra-fleet --example readcost; exit \$LASTEXITCODE" >&2 </dev/null
}
run() { # STAGE
  "/mnt/c/Users/$USER/$1/src-tauri/target/release/examples/readcost.exe" "C:\\Users\\$USER\\klepsydra-perf\\$data" "$calls" </dev/null | tr -d '\r'
}
build "$before" klepsydra-build-readers_main
build "$after" klepsydra-build-readers
for i in 1 2 3; do
  echo "== before run $i"; run klepsydra-build-readers_main
  echo "== after run $i"; run klepsydra-build-readers
done
