#!/usr/bin/env bash
# Prints the commit of main that REPO holds and its time, "COMMIT TIME", for an app
# build to carry (KLEPSYDRA_BUILT, #950), and brings the list of changes up to date.
# Prints nothing when it cannot tell: the app then says it does not know.
# Run: scripts/built-stamp.sh REPO
set -uo pipefail

stamp=$(python3 -I "$1/fleet/whatsnew.py" stamp) || stamp=""
if [[ ! $stamp =~ ^[0-9a-f]{40}\ [0-9]+$ ]]; then
  echo "built-stamp: this build cannot say which commit it holds; its What's new will say so" >&2
  exit 0
fi
printf '%s\n' "$stamp"
