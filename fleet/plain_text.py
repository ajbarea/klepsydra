"""plain_text.py: a message as text and nothing else, for lib.sh's plain_text.

Reads any bytes on stdin. Prints how many characters it changed, a line break, then the text and
one "x", which keeps the text's own last line breaks through a shell's $(...).

A pane reads what a terminal sends: a control character in a pasted message is a key or the start
of a command there, not text. tmux writes a buffer to the pane as it is up to 3.6; from 3.7 it
escapes most control characters itself, unless asked not to, and still passes backspace, bell and
carriage return (CHANGES, "FROM 3.6b TO 3.7"). So it is done here, for every version.
# research(2026-12): github.com/tmux/tmux/blob/master/CHANGES, cmd-paste-buffer.c, tmux(1)

A tab and a line break stay. A carriage return is a line break: tmux sends every line break of a
paste as one, so the pane sees no difference, and no word is lost. Any other control character,
and any byte that is not UTF-8, is written out (\\x1b), one by one: a sequence is never parsed, so
none can be read another way, and whoever reads the message sees what was in it.

What Unicode says to draw as nothing (Default_Ignorable_Code_Point, and the annotation marks) is
written out too (\\u202e), since it can reorder or hide words, except where writing needs it: a
variation selector or a joiner right after the character it belongs to (emoji, Persian, Hindi,
Thai; after ASCII only the two that make a keycap, 1\ufe0f), a direction mark in right-to-left
text, and the tags of a flag that has a region's shape. A soft hyphen and the byte order
mark a file starts with are dropped: they are for layout, and no words.
# research(2026-12): unicode.org/Public/UCD/latest/ucd/DerivedCoreProperties.txt, UTS #51, UTR #36
"""

from __future__ import annotations

import re
import sys
import unicodedata

UNSEEN = re.compile(
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164"
    "\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufffb\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)
SELECTORS = {chr(c) for c in (*range(0xFE00, 0xFE10), *range(0x180B, 0x180E), 0x180F, *range(0xE0100, 0xE01F0))}
JOINERS = set("\u034f\u180e\u200b\u200c\u200d")
MARKS = set("\u061c\u200e\u200f")
# A region's flag (gbsct, Scotland): two letters for the country, one to three letters or digits for
# the region (ISO 3166-2). research(2026-12): UTS #51, ED-14a; UTS #35, unicode_subdivision_id
FLAG = re.compile("\U0001f3f4[\U000e0061-\U000e007a]{2}[\U000e0030-\U000e0039\U000e0061-\U000e007a]{1,3}\U000e007f")
KEYCAPS = "0123456789#*"  # all of ASCII that has variation sequences (emoji-variation-sequences.txt)


def invisible(ch: str) -> bool:
    return UNSEEN.match(ch) is not None


def written(ch: str) -> str:
    code = ord(ch)
    if 0xDC80 <= code <= 0xDCFF:  # a byte that is not UTF-8, as surrogateescape holds it
        code -= 0xDC00
    return f"\\x{code:02x}" if code < 0x100 else f"\\u{code:04x}" if code < 0x10000 else f"\\U{code:08x}"


def belongs(ch: str, before: str, rtl: bool, first: bool) -> bool:
    """Whether writing needs the invisible CH after BEFORE, what was kept up to it, or as the FIRST."""
    last = before[-1:]
    seen = last != "" and not invisible(last)
    if ch in SELECTORS:
        if last <= "\x7f":
            return last != "" and last in KEYCAPS and ch in "\ufe0e\ufe0f"
        return seen and not last.isspace()
    if ch in JOINERS:
        base = before[-2:-1] if last in SELECTORS else last if seen else ""
        return base > "\x7f"
    if ch in MARKS:
        return rtl and (seen or first)
    return False


def clean(data: bytes) -> tuple[str, int]:
    """DATA as plain text, and how many of its characters were written out or dropped."""
    text = data.decode("utf-8", "surrogateescape").replace("\r\n", "\n").replace("\r", "\n")
    rtl = any(unicodedata.bidirectional(c) in ("R", "AL") for c in text if c not in MARKS)
    out: list[str] = []
    kept = ""  # the last two characters, "" where one was written out
    changed = i = 0
    while i < len(text):
        ch = text[i]
        if flag := FLAG.match(text, i):
            out.append(flag[0])
            kept = flag[0][-2:]
            i = flag.end()
            continue
        cat = unicodedata.category(ch)
        if ch == "\u00ad" or (ch == "\ufeff" and i == 0):
            changed += 1
        elif ch not in "\t\n" and (cat == "Cc" or cat == "Cs" or (invisible(ch) and not belongs(ch, kept, rtl, not out))):
            out.append(written(ch))
            kept = ""
            changed += 1
        else:
            out.append(ch)
            kept = kept[-1:] + ch
        i += 1
    return "".join(out), changed


if __name__ == "__main__":
    TEXT, COUNT = clean(sys.stdin.buffer.read())
    sys.stdout.buffer.write(f"{COUNT}\n{TEXT}x".encode())
