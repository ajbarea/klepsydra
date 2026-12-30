"""engine_guards.py for a suite that runs fleet doctor: every engine asked for is guarded."""

import sys

for engine in sys.argv[9:]:  # after --home DIR --managed DIR --keep FILE --root-update TEXT
    print(f"{engine}\tok\t-\tguarded, says the test\t")
