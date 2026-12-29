"""duet_credit.py FILE NOW OLD_S: each Duet promo credit row as "NAME<TAB>TEXT<TAB>ROOM".

ROOM is 1 with money left this week and today, else empty. A row read over OLD_S
seconds ago, or one that cannot be read, is unknown. A credit that has ended prints nothing.
"""

import csv
import sys
from datetime import datetime


def epoch(text):
    return datetime.fromisoformat(text).timestamp()


def ago(seconds):
    if seconds < 3600:
        return f"read {max(0, int(seconds // 60))} min ago"
    return f"read {int(seconds // 3600)} h ago" if seconds < 86400 else f"read {int(seconds // 86400)} d ago"


def left(used, cap, resets, now):
    """What is left of CAP: all of it once the window has reset since the reading."""
    return cap if epoch(resets) <= now else cap - used


def main():
    path, now, old = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            name = {"personal": "Personal", "rit": "RIT"}.get(row["account"], row["account"])
            try:
                if epoch(row["ends"]) <= now:
                    continue
                age = now - epoch(row["read_at"])
                cap = float(row["weekly_usd"])
                week = left(float(row["used_usd"]), cap, row["resets"], now)
                day = None
                if row["day_cap_usd"]:
                    day = left(float(row["day_used_usd"] or 0), float(row["day_cap_usd"]), row["day_resets"], now)
            except (TypeError, ValueError):
                print(f"{name}\tunknown (its row cannot be read)\t")
                continue
            if age > old:
                print(f"{name}\tunknown ({ago(age)})\t")
                continue
            today = "" if day is None else f", ${max(0, int(day))} today"
            room = "1" if week >= 1 and (day is None or day >= 1) else ""
            print(f"{name}\t${max(0, int(week))} of ${int(cap)}{today} ({ago(age)})\t{room}")


main()
