"""duet_credit.py FILE NOW OLD_S: each Duet promo credit row as "Duet NAME<TAB>TEXT<TAB>ROOM".

ROOM is 1 with money left this week and today, else empty. A row read over OLD_S
seconds ago, or one that cannot be read, is unknown. A credit that has ended prints nothing;
a file that is missing or holds no row is one unknown "Duet".
"""

import csv
import sys
from datetime import datetime

FUTURE_S = 300  # how far two clocks may differ: a reading later than that is none


def epoch(text):
    return datetime.fromisoformat(text).timestamp()


def ago(seconds):
    if seconds < 3600:
        return f"read {max(0, int(seconds // 60))} min ago"
    return f"read {int(seconds // 3600)} h ago" if seconds < 86400 else f"read {int(seconds // 86400)} d ago"


def left(used, cap, resets, read, now):
    """What is left of CAP in whole dollars: all of it once the window has reset since the reading."""
    if used < 0 or epoch(resets) <= read:
        raise ValueError("a use below nothing, or a reset older than the reading: a row half updated")
    return max(0, int(cap if epoch(resets) <= now else cap - used))  # (nan raises ValueError)


def judge(row, now, old):
    """(text, room) of ROW; None when its credit has ended."""
    if epoch(row["ends"]) <= now:
        return None
    read = epoch(row["read_at"])
    if read > now + FUTURE_S:
        return "unknown (read in the future)", ""
    cap = float(row["weekly_usd"])
    week, day = left(float(row["used_usd"]), cap, row["resets"], read, now), None
    if row["day_cap_usd"]:
        day = left(float(row["day_used_usd"]), float(row["day_cap_usd"]), row["day_resets"], read, now)
    if now - read > old:
        return f"unknown ({ago(now - read)})", ""
    today = "" if day is None else f", ${day} today"
    return f"${week} of ${int(cap)}{today} ({ago(now - read)})", "1" if week >= 1 and (day is None or day >= 1) else ""


def main():
    path, now, old = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f, delimiter="\t"))
    except (OSError, ValueError, csv.Error):
        rows = []
    if not rows:
        print("Duet\tunknown (no reading)\t")
    for row in rows:
        name = {"personal": "Personal", "rit": "RIT"}.get(row.get("account"), row.get("account"))
        try:
            got = judge(row, now, old)
        except (KeyError, TypeError, ValueError, OverflowError):
            got = "unknown (its row cannot be read)", ""
        if got:
            print(f"Duet {name}", *got, sep="\t")


main()
