#!/bin/bash
# test_all.sh: the fleet guard's whole suite, as `make test-guard` runs it in a
# slot of the heavy pool: the case table, five differential seeds against bash,
# the path differential (where each write lands, against bash), the sed
# differential (sed's reading against the sed installed), the poll differential
# (which loops read one PR again, against bash), every mutant and
# the superset sweep (about half an hour, four checks at once).
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
python3 -I "$here/test_guard.py"
for seed in 709 2 3 4242 90517; do python3 -I "$here/test_differential.py" 1500 "$seed"; done
python3 -I "$here/test_paths.py"
for seed in 808 1 2; do python3 -I "$here/test_sed.py" 2500 "$seed"; done
for seed in 919 1 2; do python3 -I "$here/test_polls.py" 600 "$seed"; done
python3 -I "$here/test_guard.py" --mutate
python3 -I "$here/test_guard.py" --superset
