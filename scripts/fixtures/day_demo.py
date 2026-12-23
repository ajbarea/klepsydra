#!/usr/bin/env python3
"""Write day-demo.json: a made-up day for the wall's ?demo sessions, in the
shape the app's day view takes (src-tauri/fleet/src/history.rs build()).

Seeded and stdlib only, so every run writes the same file. Each session's
day ends in the status fleet-demo.json gives it, at its status_at.

    python3 -I scripts/fixtures/day_demo.py
"""

import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEMO = json.loads((HERE / "fleet-demo.json").read_text(encoding="utf-8"))
NOW = DEMO["at"]
START = NOW - 24 * 3600
HOOK = {"needs_you": "needs_you", "working": "working", "done": "done", "error": "error", "ended": "ended", "new": "new"}
NOTES = ("make", "flock", "gh", "uv", "cargo", "playwright")


def session_day(rng, s, i, prs):
    end_state = HOOK.get(s.get("status"), "done")
    last_at = min(s.get("status_at") or NOW, NOW)
    t = START + rng.randint(0, 9 * 3600) if i % 3 else START + rng.randint(600, 3000)
    states, tools, ships = [[t, "working"]], [], []
    night = (START + 7 * 3600, START + 12 * 3600)
    while t < last_at - 900:
        t += rng.choice((90, 240, 600, 1200, 2400))
        if night[0] <= t < night[1] and i % 4:
            t = night[1] + rng.randint(0, 1800)
        if t >= last_at - 600:
            break
        nxt = rng.choices(("done", "working", "needs_you", "working"), weights=(5, 3, 0.35, 2))[0]
        if states[-1][1] != nxt:
            states.append([t, nxt])
        if nxt == "working" and rng.random() < 0.3:
            d = rng.randint(130, 900)
            tools.append([t + 30, min(t + 30 + d, last_at - 60), rng.choice(NOTES)])
        if nxt == "done" and rng.random() < 0.45:
            sha = f"{rng.getrandbits(48):012x}"
            ships.append([t - 20, "commit", sha, s.get("where", {}).get("repo")])
            ships.append([t - 15, "push", sha, s.get("where", {}).get("repo")])
            where = s.get("where", {})
            if rng.random() < 0.25 and where.get("repo") and where.get("branch"):
                prs.append([t - 10, "pr_open", where["repo"], where["branch"], 600 + i])
    if states[-1][1] != end_state:
        states.append([last_at, end_state])
    return {"states": states, "tools": [x for x in tools if x[1] > x[0]], "ships": ships}


def main():
    rng = random.Random(656)
    sessions, prs = {}, []
    for i, s in enumerate(DEMO["sessions"]):
        sessions[s["session_id"]] = session_day(rng, s, i, prs)
    ids = list(sessions)
    # The night's lock rush: one holder at a time, the rest queued.
    runs, free = [], START + 13 * 3600
    for k in range(12):
        sid = ids[k % len(ids)]
        wait = START + 13 * 3600 + k * 120
        hold = max(wait, free)
        end = hold + rng.randint(240, 600)
        runs.append([sid, wait, hold, end, [1]])
        free = end
    # A background run that queued during one ask, as on 2026-12-21 (#974): the ask is still one wait.
    asker = "demo-16-af_kore"
    states = sessions[asker]["states"]
    asked = next(a[0] for a, b in zip(states, states[1:]) if a[1] == "needs_you" and b[0] - a[0] >= 2400)
    runs.append([asker, asked + 540, asked + 630, asked + 800, [1]])
    runs.sort(key=lambda r: r[1])
    # Sessions only the day log names (#678): gone from the snapshot, each keeps
    # who it was. Athena held the orchestrator's pane overnight and handed over
    # to Hephaestus; a headless job (no pane, no name: a run) ran and finished.
    gone = random.Random(678)
    athena_end = NOW - 3 * 3600 - 1200
    states = [[START + 1800, "working"]]
    t = START + 1800
    while t < athena_end - 1800:
        t += gone.choice((600, 1200, 2400))
        states.append([t, gone.choice(("done", "working", "working"))])
    states.append([athena_end, "ended"])
    sessions["0a7e1a00-6b2d-4c3e-9f10-1d2e3f4a5b6c"] = {
        "states": states, "tools": [], "ships": [[athena_end - 3600, "commit", "4f1c2a9d7e01", "fleet-briefing"]],
        "who": {"name": "Orchestrator: overnight queue", "face": "bf_emma", "engine": "claude", "repo": "fleet-briefing",
                "branch": "main", "pane": True, "orch": True},
    }
    # Hephaestus took the pane from her (#740): his day starts at the handover.
    handover = athena_end - 900
    heph = sessions["demo-1-am_michael"]
    heph["states"] = [[handover, "working"]] + [x for x in heph["states"] if x[0] > handover]
    heph["tools"] = [x for x in heph["tools"] if x[0] > handover]
    heph["ships"] = [x for x in heph["ships"] if x[0] > handover]
    job_start, job_end = NOW - 9 * 3600, NOW - 8 * 3600 + 600
    sessions["0b5c3d22-7e8f-4a1b-8c2d-3e4f5a6b7c8d"] = {
        "states": [[job_start, "working"], [job_end - 300, "done"], [job_end, "ended"]], "tools": [], "ships": [],
        "who": {"engine": "claude", "repo": "techne", "pane": False, "orch": False},
    }
    # Headless API jobs (#784), as fleet headless logs them: the one above
    # (its session ran hooks), one that ended, and one still running.
    def job(name, sid, start, end, result, usd, repo):
        return {"name": name, "sid": sid, "start": start, "end": end, "state": "ended" if end else "running",
                "result": result, "usd_micros": usd, "repo": repo, "branch": f"headless-{name}", "model": "claude-opus-5-5"}
    headless = [
        job("deslop-612", "0b5c3d22-7e8f-4a1b-8c2d-3e4f5a6b7c8d", job_start, job_end, "success", 2_874_100, "techne"),
        job("review-640", "0d1e2f30-4a5b-4c6d-8e7f-9a0b1c2d3e4f", NOW - 5 * 3600, NOW - 4 * 3600 + 420, "success", 4_118_900, "klepsydra"),
        job("finish-640", "0e2f3a41-5b6c-4d7e-8f90-a1b2c3d4e5f6", NOW - 1500, None, None, 1_231_400, "klepsydra"),
    ]
    day = {
        "v": 1,
        "start": START,
        "end": NOW,
        "sessions": sessions,
        # Both slots taken, one by a run that waited for it, and two more in line.
        "lock": {"runs": runs, "queued": [[ids[3], NOW - 240], [asker, NOW - 120]],
                 "held": [[ids[1], NOW - 900, NOW - 900, [1]], ["demo-13-af_nicole", NOW - 600, NOW - 420, [2]]],
                 "size": 2, "live": True},
        "branch_ships": sorted(prs + [[NOW - 5400, "ci_red", "klepsydra", "feat/fleet-launch", 1]]),
        "headless": headless,
    }
    (HERE / "day-demo.json").write_text(json.dumps(day, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
