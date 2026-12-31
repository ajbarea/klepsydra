#!/usr/bin/env bash
# The shell of a CI step (`shell: bash fleet/tests/box.sh {0}`): the step's script in a box of its
# own, failed when it leaves something (box.py). It is a shell script, and not box.py itself, because
# actionlint has shellcheck read a `run:` block only when the step's shell is named bash or sh.
# ci_step.py, in the box, fails a step in which a check skipped itself, and keeps a failed suite's logs.
here=${BASH_SOURCE[0]%/*}
exec python3 -I "$here/box.py" --alone python3 -I "$here/ci_step.py" bash -e "$1"
