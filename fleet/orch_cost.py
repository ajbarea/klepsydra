#!/usr/bin/env python3
"""What the orchestrator's context costs, from its real transcripts (#444).

    orch_cost.py [--heph] [--json] [--window N] [SESSION_ID_OR_PATH ...]

Reads each session's JSONL (Claude Code transcript) and, from every assistant
message's usage (input, cache writes, cache reads, output), prints:
  - cost per step (one API call) and per turn (one prompt to its stop), by context size;
  - the one-off cost of a rotation: the old orchestrator writing its handover (from the
    turn that writes START HERE or his successor's orch-*.src brief to the end of the
    session) and the new one's bootstrap (its first call to the one that says
    "ORCHESTRATOR READY", or "HEPH READY" and "ATHENA READY" before #451);
  - the break-even context: a step costs a + b*C at context C, which grows g a
    step from C0 (where a new one settles). The bootstrap costs R_in, and the
    handover n_out steps at the context it runs at. Rotating every T steps costs
    (R_in + n_out*(a + b*(C0 + g*T)))/T + a + b*C0 + b*g*T/2 a step, least at
    T* = sqrt(2R/(b*g)) with R = R_in + n_out*(a + b*C0), so rotate at
    C* = C0 + g*T*. The same for a rotation that costs half or a quarter as much
    (what automating its mechanical steps buys) is printed beside it.

--heph adds every orchestrator session its state file and archive/ name ("orchestrator
1a2b3c4d", and "Heph ..." or "Athena ..." before #451). Cost is in input-token equivalents (ITE): each token type weighted
by its price relative to base input (FLEET_COST_WEIGHTS="in,w5m,w1h,read,out",
default 1,1.25,2,0.05,5: Opus 5.5's $4 input, $5 and $8 cache writes, $0.20 cache
read and $20 output a million tokens). The window (default 1,000,000) only turns tokens into ctx %.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # -I leaves it out
from orch_file import state_files  # noqa: E402

HOME = Path.home()
STATE = Path(os.environ.get("FLEET_STATE") or HOME / ".local/state/fleet-orchestrator")
CLAUDE_DIRS = [
    Path(p)
    for p in (
        os.environ.get("FLEET_CLAUDE_DIRS") or f"{HOME}/.claude:{HOME}/.claude-rit"
    ).split(":")
    if p
]
# What a new orchestrator writes, and the two names it went by before #451, which old transcripts keep.
FACE_ID = re.compile(r"\b(?:[Oo]rchestrator|Heph|Athena) ([0-9a-f]{8})\b")
BRIEF = re.compile(r"orch-(?:orchestrator|athena|heph)-[0-9][0-9a-z]*\.src")
READY = re.compile(r"\b(?:ORCHESTRATOR|ATHENA|HEPH) READY\b")
BUCKET = 0.10  # ctx-% bucket width


def weights() -> dict[str, float]:
    # research(2026-12): https://platform.claude.com/docs/en/about-claude/pricing (Opus 5.5 row)
    raw = os.environ.get("FLEET_COST_WEIGHTS", "1,1.25,2,0.05,5").split(",")
    keys = ("input", "w5m", "w1h", "read", "output")
    if len(raw) != len(keys):
        sys.exit("FLEET_COST_WEIGHTS takes 5 numbers: in,w5m,w1h,read,out")
    return dict(zip(keys, map(float, raw), strict=True))


def find(sid: str) -> Path | None:
    p = Path(sid)
    if p.suffix == ".jsonl" and p.is_file():
        return p
    for d in CLAUDE_DIRS:
        hits = sorted((d / "projects").glob(f"*/{sid}*.jsonl"))
        if hits:
            return hits[0]
    return None


def heph_ids() -> list[str]:
    files = [*state_files(STATE), *sorted((STATE / "archive").glob("*"))]
    seen: dict[str, None] = {}
    for f in files:
        try:
            for m in FACE_ID.finditer(f.read_text(errors="replace")):
                seen.setdefault(m.group(1))
        except OSError:
            continue
    return list(seen)


def tool_inputs(msg: dict) -> str:
    return " ".join(
        json.dumps(c.get("input", {}))
        for c in msg.get("content", [])
        if isinstance(c, dict) and c.get("type") == "tool_use"
    )


def tool_kind(c: dict) -> str:
    """A tool call's kind for the bootstrap breakdown: the tool, or for Bash the fleet step it runs."""
    name = c.get("name", "?")
    if name != "Bash":
        return name.split("__")[-1] if name.startswith("mcp__") else name
    cmd = str((c.get("input") or {}).get("command", ""))
    for key, kind in (
        ("watch-panes", "Bash:watcher"),
        ("orchestrator.", "Bash:records"),
        ("send-keys", "Bash:tmux"),
        ("fleet send", "Bash:send"),
        ("capture-pane", "Bash:tmux"),
        ("ORCHESTRATOR.md", "Bash:read-state"),
        ("HEPH.md", "Bash:read-state"),
        ("queue.md", "Bash:read-state"),
        ("needs-you", "Bash:read-state"),
    ):
        if key in cmd:
            return kind
    return "Bash:other"


def text_of(msg: dict) -> str:
    c = msg.get("content")
    if isinstance(c, str):
        return c
    return " ".join(
        x.get("text", "")
        for x in c or []
        if isinstance(x, dict) and x.get("type") == "text"
    )


def is_prompt(entry: dict) -> bool:
    """A user entry that starts a turn: text from AJ, a cron, a fleet send; not a tool result."""
    if (
        entry.get("type") != "user"
        or entry.get("isMeta")
        or entry.get("isCompactSummary")
    ):
        return False
    c = entry.get("message", {}).get("content")
    if isinstance(c, str):
        return bool(c.strip())
    return any(isinstance(x, dict) and x.get("type") == "text" for x in c or [])


def load(path: Path, w: dict[str, float]) -> dict:
    """The session's steps in order: one per API call (message id), with its turn and usage."""
    steps: dict[str, dict] = {}
    turn = 0
    compactions = 0
    with path.open(errors="replace") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("type") == "system" and e.get("subtype") == "compact_boundary":
                compactions += 1
                continue
            if is_prompt(e):
                turn += 1
                continue
            if e.get("type") != "assistant":
                continue
            m = e.get("message") or {}
            u = m.get("usage")
            mid = m.get("id")
            if not u or not mid or m.get("model") == "<synthetic>":
                continue
            s = steps.get(mid)
            if s is None:
                cc = u.get("cache_creation") or {}
                w1h = cc.get("ephemeral_1h_input_tokens")
                w5m = cc.get("ephemeral_5m_input_tokens")
                write = u.get("cache_creation_input_tokens") or 0
                if (
                    w1h is None and w5m is None
                ):  # older transcripts: no split, take 5 min
                    w1h, w5m = 0, write
                s = steps[mid] = {
                    "ts": e.get("timestamp", ""),
                    "turn": turn,
                    "epoch": compactions,
                    "input": u.get("input_tokens") or 0,
                    "w1h": w1h or 0,
                    "w5m": w5m or 0,
                    "read": u.get("cache_read_input_tokens") or 0,
                    "output": 0,
                    "tools": "",
                    "names": [],
                    "text": "",
                }
            # A message streams as several entries; output grows, the rest repeats.
            s["output"] = max(s["output"], u.get("output_tokens") or 0)
            s["tools"] += tool_inputs(m)
            s["names"] += [
                tool_kind(c)
                for c in m.get("content", [])
                if isinstance(c, dict) and c.get("type") == "tool_use"
            ]
            s["text"] += text_of(m)
    out = list(steps.values())
    for s in out:
        s["ctx"] = s["input"] + s["w1h"] + s["w5m"] + s["read"]
        s["tokens"] = s["ctx"] + s["output"]
        s["ite"] = (
            w["input"] * s["input"]
            + w["w1h"] * s["w1h"]
            + w["w5m"] * s["w5m"]
            + w["read"] * s["read"]
            + w["output"] * s["output"]
        )
    return {
        "path": str(path),
        "sid": path.stem,
        "steps": out,
        "compactions": compactions,
    }


def bootstrap(steps: list[dict]) -> tuple[int, int] | None:
    """[0, i]: the first call to the one that prints the READY line; None when never said."""
    for i, s in enumerate(steps):
        if READY.search(s["text"]):
            return (0, i)
    return None


def handover_out(steps: list[dict]) -> tuple[int, int] | None:
    """The tail the old orchestrator spent handing over: from the turn of its first START HERE
    or brief write among its last 60 calls before the last orch brief, to the end."""
    last = max(
        (i for i, s in enumerate(steps) if BRIEF.search(s["tools"])), default=None
    )
    if (
        last is None or last < len(steps) - 80
    ):  # a brief named early is not this session's handover
        return None
    lo = max(0, last - 60)
    first = min(
        (
            i
            for i in range(lo, last + 1)
            if "START HERE" in steps[i]["tools"] or BRIEF.search(steps[i]["tools"])
        ),
        default=last,
    )
    t = steps[first]["turn"]
    while first > 0 and steps[first - 1]["turn"] == t:
        first -= 1
    return (first, len(steps) - 1)


def span_sum(steps: list[dict], span: tuple[int, int] | None) -> dict | None:
    if span is None:
        return None
    seg = steps[span[0] : span[1] + 1]
    kinds: dict[str, int] = {}
    for s in seg:
        for n in s["names"]:
            kinds[n] = kinds.get(n, 0) + 1
    return {
        "tools": dict(sorted(kinds.items(), key=lambda kv: -kv[1])),
        "calls": len(seg),
        "turns": len({s["turn"] for s in seg}),
        "tokens": sum(s["tokens"] for s in seg),
        "ite": round(sum(s["ite"] for s in seg)),
        "ctx_end": seg[-1]["ctx"],
    }


def fit(xs: list[float], ys: list[float]) -> tuple[float, float]:
    """Least squares y = a + b x."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    b = (
        sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx
        if sxx
        else 0.0
    )
    return my - b * mx, b


def growth(steps: list[dict]) -> tuple[int, int]:
    """Context added and calls spent, inside each compaction epoch (a drop is a compaction)."""
    added = calls = 0
    for a, b in zip(steps, steps[1:], strict=False):
        if a["epoch"] != b["epoch"] or b["ctx"] < a["ctx"] * 0.5:
            continue
        added += b["ctx"] - a["ctx"]
        calls += 1
    return added, calls


def analyse(sessions: list[dict], window: int, scale: float = 1.0) -> dict:
    buckets: dict[int, dict] = {}
    xs: list[float] = []
    ys: list[float] = []
    turn_rows: dict[int, list[float]] = {}
    added = calls = 0
    rot_in: list[dict] = []
    rot_out: list[dict] = []
    per_session = []
    for ses in sessions:
        st = ses["steps"]
        if not st:
            continue
        boot = bootstrap(st)
        hand = handover_out(st)
        skip = set(range(boot[0], boot[1] + 1)) if boot else set()
        if hand:
            skip |= set(range(hand[0], hand[1] + 1))
        for i, s in enumerate(st):
            if i in skip:
                continue
            k = min(int(s["ctx"] / window / BUCKET), 9)
            b = buckets.setdefault(
                k, {"calls": 0, "tokens": 0, "ite": 0.0, "read": 0, "write": 0}
            )
            b["calls"] += 1
            b["tokens"] += s["tokens"]
            b["ite"] += s["ite"]
            b["read"] += s["read"]
            b["write"] += s["w1h"] + s["w5m"]
            xs.append(s["ctx"])
            ys.append(s["ite"])
        turns: dict[int, list[dict]] = {}
        for i, s in enumerate(st):
            if i not in skip:
                turns.setdefault(s["turn"], []).append(s)
        for seg in turns.values():
            k = min(int(seg[0]["ctx"] / window / BUCKET), 9)
            turn_rows.setdefault(k, []).append(sum(s["ite"] for s in seg))
        a, c = growth([s for i, s in enumerate(st) if i not in skip])
        added += a
        calls += c
        bi, ho = span_sum(st, boot), span_sum(st, hand)
        if bi:
            rot_in.append(bi)
        if ho:
            rot_out.append(ho)
        per_session.append(
            {
                "sid": ses["sid"][:8],
                "start": st[0]["ts"][:16],
                "end": st[-1]["ts"][:16],
                "calls": len(st),
                "turns": len({s["turn"] for s in st}),
                "peak_ctx_pct": round(100 * max(s["ctx"] for s in st) / window, 1),
                "compactions": ses["compactions"],
                "tokens": sum(s["tokens"] for s in st),
                "ite": round(sum(s["ite"] for s in st)),
                "read_share": round(
                    sum(s["read"] for s in st) / max(1, sum(s["tokens"] for s in st)), 3
                ),
                "bootstrap": bi,
                "handover_out": ho,
            }
        )
    a, b = fit(xs, ys) if len(xs) > 2 else (0.0, 0.0)
    g = added / calls if calls else 0.0
    mean = lambda rows, key: sum(r[key] for r in rows) / len(rows) if rows else 0.0  # noqa: E731
    r_in, r_out = mean(rot_in, "ite") * scale, mean(rot_out, "ite") * scale
    n_out = mean(rot_out, "calls") * scale
    c0 = mean(rot_in, "ctx_end")
    rot = r_in + n_out * (a + b * c0)  # the handover's steps, priced at C0

    def star(r: float) -> tuple[float | None, float | None]:
        t = math.sqrt(2 * r / (b * g)) if b > 0 and g > 0 and r > 0 else None
        return t, (c0 + g * t if t else None)

    t_star, c_star = star(rot)
    curve = []
    for pct in (20, 25, 30, 35, 40, 50, 60):
        c = pct / 100 * window
        t = (c - c0) / g if g and c > c0 else None
        per = (
            (r_in + n_out * (a + b * c)) / t + a + b * c0 + b * g * t / 2 if t else None
        )
        curve.append(
            {
                "rotate_at_pct": pct,
                "steps_between": round(t) if t else None,
                "ite_per_step": round(per) if per else None,
            }
        )
    sens = []
    for share in (1.0, 0.5, 0.25):
        t, c = star(rot * share)
        sens.append(
            {
                "rotation_cost": f"{share:g}x",
                "rotation_ite": round(rot * share),
                "break_even_pct": round(100 * c / window, 1) if c else None,
            }
        )
    policy = min((c["ite_per_step"] for c in curve if c["ite_per_step"]), default=None)
    for ps in per_session:
        ps["excess_ite"] = round(ps["ite"] - ps["calls"] * policy) if policy else None
    return {
        "window": window,
        "policy_ite_per_step": policy,
        "weights": weights(),
        "buckets": [
            {
                "ctx_pct": f"{k * 10}-{k * 10 + 10}",
                "calls": v["calls"],
                "tokens_per_step": round(v["tokens"] / v["calls"]),
                "ite_per_step": round(v["ite"] / v["calls"]),
                "read_share": round(v["read"] / max(1, v["tokens"]), 3),
                "ite_per_turn": round(
                    sum(turn_rows.get(k, [0])) / max(1, len(turn_rows.get(k, [])))
                ),
                "turns": len(turn_rows.get(k, [])),
            }
            for k, v in sorted(buckets.items())
        ],
        "fit": {"a_ite": round(a), "b_ite_per_ctx_token": round(b, 4)},
        "growth_per_step": round(g),
        "rotation": {
            "bootstrap_ite": round(r_in),
            "handover_out_ite": round(r_out),
            "handover_out_calls": round(n_out, 1),
            "total_ite_at_c0": round(rot),
            "c0_tokens": round(c0),
            "c0_pct": round(100 * c0 / window, 1),
            "bootstrap_calls": round(mean(rot_in, "calls") * scale, 1),
            "n_bootstrap": len(rot_in),
            "n_handover": len(rot_out),
        },
        "break_even": {
            "steps": round(t_star) if t_star else None,
            "ctx_tokens": round(c_star) if c_star else None,
            "ctx_pct": round(100 * c_star / window, 1) if c_star else None,
        },
        "curve": curve,
        "sensitivity": sens,
        "sessions": per_session,
    }


def table(rows: list[dict], cols: list[str]) -> str:
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        out.append(
            "| "
            + " | ".join(
                ""
                if r.get(c) is None
                else f"{r[c]:,}"
                if isinstance(r.get(c), int)
                else str(r[c])
                for c in cols
            )
            + " |"
        )
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "sessions", nargs="*", help="session ids (or a prefix) or .jsonl paths"
    )
    ap.add_argument(
        "--heph",
        action="store_true",
        help="add every orchestrator session its state file and archive/ name",
    )
    ap.add_argument("--window", type=int, default=1_000_000)
    ap.add_argument(
        "--scale",
        type=float,
        default=1.0,
        help="price the rotation at this share of its measured cost",
    )
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    ids = list(dict.fromkeys([*args.sessions, *(heph_ids() if args.heph else [])]))
    if not ids:
        ap.error("name a session, or --heph")
    w = weights()
    sessions, missing = [], []
    for sid in ids:
        p = find(sid)
        if p is None:
            missing.append(sid)
            continue
        sessions.append(load(p, w))
    res = analyse(sessions, args.window, args.scale)
    res["missing"] = missing
    if args.json:
        json.dump(res, sys.stdout, indent=1)
        print()
        return 0
    print(
        f"{len(sessions)} orchestrator sessions; window {args.window:,}; ITE weights {w}"
    )
    if missing:
        print(f"not found: {' '.join(missing)}")
    print(
        "\nPer step and per turn, by context at the step (bootstrap and handover tails left out):\n"
    )
    print(
        table(
            res["buckets"],
            [
                "ctx_pct",
                "calls",
                "tokens_per_step",
                "ite_per_step",
                "read_share",
                "turns",
                "ite_per_turn",
            ],
        )
    )
    f, r, be = res["fit"], res["rotation"], res["break_even"]
    print(
        f"\nFit: ITE/step = {f['a_ite']:,} + {f['b_ite_per_ctx_token']} x ctx tokens; context grows {res['growth_per_step']:,} tokens/step"
    )
    print(
        f"Rotation: bootstrap {r['bootstrap_ite']:,} ITE over {r['bootstrap_calls']} calls (n={r['n_bootstrap']}), "
        f"handover-out {r['handover_out_ite']:,} ITE over {r['handover_out_calls']} calls (n={r['n_handover']}); "
        f"R priced at C0 {r['total_ite_at_c0']:,}; new face settles at {r['c0_pct']}%"
    )
    if be["ctx_pct"] is not None:
        print(
            f"Break-even: rotate every {be['steps']:,} steps, at {be['ctx_tokens']:,} tokens = {be['ctx_pct']}% context"
        )
    print("\nAverage ITE per step when rotating at each threshold:\n")
    print(table(res["curve"], ["rotate_at_pct", "steps_between", "ite_per_step"]))
    print("\nBreak-even when a rotation costs less (its mechanical steps automated):\n")
    print(
        table(res["sensitivity"], ["rotation_cost", "rotation_ite", "break_even_pct"])
    )
    print("\nWhat each bootstrap spent its tool calls on:\n")
    for ses in res["sessions"]:
        if ses["bootstrap"]:
            print(
                f"- {ses['sid']}: "
                + ", ".join(f"{k} {v}" for k, v in ses["bootstrap"]["tools"].items())
            )
    print("\nSessions:\n")
    rows = [
        {
            **s,
            "bootstrap": "{:,} / {}".format(
                s["bootstrap"]["ite"], s["bootstrap"]["calls"]
            )
            if s["bootstrap"]
            else None,
            "handover_out": "{:,} / {}".format(
                s["handover_out"]["ite"], s["handover_out"]["calls"]
            )
            if s["handover_out"]
            else None,
        }
        for s in res["sessions"]
    ]
    print(
        f"(excess_ite: the session's ITE less its steps at the best threshold's {res['policy_ite_per_step']:,} ITE a step)\n"
    )
    print(
        table(
            rows,
            [
                "sid",
                "start",
                "calls",
                "turns",
                "peak_ctx_pct",
                "compactions",
                "tokens",
                "ite",
                "excess_ite",
                "read_share",
                "bootstrap",
                "handover_out",
            ],
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
