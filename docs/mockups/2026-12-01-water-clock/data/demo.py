#!/usr/bin/env python3
"""Write fleet-day.demo.json: a made-up fleet day in the fleet-day schema.

Seeded and stdlib only, so the same file comes out every run. Everything in it
is invented: session ids, titles, times and counts. Repos are public ones only.

    python3 -I demo.py --out fleet-day.demo.json
"""

import argparse
import collections
import heapq
import json
import random

END = 1796153100  # 2026-12-01 14:25 America/New_York
START = END - 24 * 3600
BUCKET = 300
PUBLIC_REPOS = ("klepsydra", "techne", "talks")


def hm(h, m=0):
    """Epoch of a clock time in the window (h may run past 24 for the next day)."""
    day0 = START - ((START - 5 * 3600) % 86400)  # local midnight before START (EST, UTC-5)
    t = day0 + h * 3600 + m * 60
    return t if t >= START else t + 86400


class Agent:
    def __init__(self, rng, n, **kw):
        self.d = {
            "id": f"demo-{n:04x}-{rng.getrandbits(32):08x}",
            "character": None, "title": "", "engine": "claude", "account": "API",
            "repo": None, "branch": None, "portrait": None, "accent": None, "role": "worker",
            "segments": [], "events": [], "activity": [],
        }
        self.d.update(kw)
        self.rng = rng
        self.buckets = {}

    @property
    def id(self):
        return self.d["id"]

    def seg(self, a, b, state, note="", source="transcript"):
        a, b = max(a, START), min(b, END)
        if b <= a:
            return
        segs = self.d["segments"]
        if segs and segs[-1]["end"] < a:
            segs.append({"start": segs[-1]["end"], "end": a, "state": "idle", "source": source, "note": ""})
        segs.append({"start": a, "end": b, "state": state, "source": source, "note": note})
        if state == "working" and source == "transcript":
            for t in range(a - a % BUCKET, b, BUCKET):
                calls, toks = self.buckets.get(t, (0, 0))
                self.buckets[t] = (calls + self.rng.randint(1, 9), toks + self.rng.randint(400, 6000))

    def ev(self, t, kind, label=""):
        if START <= t <= END:
            self.d["events"].append({"at": int(t), "kind": kind, "label": label})

    def finish(self, ended_at=None, source="transcript"):
        segs = self.d["segments"]
        last = segs[-1]["end"] if segs else START
        if ended_at is not None and ended_at < END:
            if last < ended_at:
                self.seg(last, ended_at, "idle", source=source)
            segs.append({"start": max(ended_at, START), "end": END, "state": "ended", "source": source, "note": "exited"})
        elif last < END:
            segs.append({"start": last, "end": END, "state": "idle", "source": source, "note": ""})
        self.d["events"].sort(key=lambda e: e["at"])
        self.d["activity"] = [[t, c, k] for t, (c, k) in sorted(self.buckets.items())]
        return self.d


def turn(ag, t, dur, note="prompt", ship=None, ask=False):
    """One turn: prompt, work, reply; optional shipping and a closing question."""
    ag.ev(t, "prompt", note)
    ag.seg(t, t + dur, "working", note)
    for k in ship or ():
        ag.ev(t + dur - 20, k, ag.d["repo"] or "")
    ag.ev(t + dur, "reply", f"turn end ({max(1, dur // 60)} min)")
    return t + dur


def orchestrator(rng):
    ag = Agent(rng, 1, character="Athena", title="Fleet morning rotation", account="Personal",
               repo="klepsydra", branch="main", portrait="assets/portraits/athena.jpg",
               accent="#7A8B3C", role="orchestrator")
    t = START + 40
    asks = {hm(17, 2): 660, hm(5, 33): 3180, hm(9, 41): 540, hm(13, 58): 0}
    nights = (hm(21, 40), hm(3, 20))
    while t < END - 60:
        if nights[0] <= t < nights[1]:
            t = nights[1]
            continue
        ask_at = next((a for a in asks if t <= a < t + 900), None)
        dur = rng.choice((8, 15, 30, 45, 70, 140, 300))
        note = rng.choice(("background result", "background result", "prompt", "scheduled"))
        ship = []
        if rng.random() < 0.18:
            ship = ["commit", "push"]
        if rng.random() < 0.06:
            ship.append("pr_merge")
        if rng.random() < 0.08:
            ag.ev(t + 5, "review", "review agent")
        end = turn(ag, t, dur, note, ship)
        if ask_at is not None and asks[ask_at]:
            wait = asks.pop(ask_at)
            ag.seg(end, end + wait, "waiting_you", "question")
            t = end + wait
        else:
            if ask_at is not None:
                asks.pop(ask_at)
            t = end + rng.choice((20, 45, 90, 200, 420, 900))
    return ag.finish()


def interactive_worker(rng, n, character, title, repo, branch, start, stop, portrait, accent, ended=True, ask_at_end=0):
    ag = Agent(rng, n, character=character, title=title, account="Personal", repo=repo,
               branch=branch, portrait=portrait, accent=accent)
    t = start
    while t < stop:
        dur = rng.randint(120, 900)
        ship = ["commit", "push"] if rng.random() < 0.45 else []
        end = turn(ag, t, min(dur, stop - t), "prompt" if t > start else "brief", ship)
        if rng.random() < 0.25 and end + 300 < stop:
            ag.seg(end, end + rng.randint(150, 420), "tool_wait", rng.choice(("make", "gh", "uv")))
            end = ag.d["segments"][-1]["end"]
        t = end + rng.randint(30, 240)
    ag.ev(start + (stop - start) // 3, "pr_open", repo)
    if ask_at_end:
        ag.seg(t, END, "waiting_you", "question")
        return ag.finish()
    if ended:
        ag.ev(stop + 30, "done", "reported done")
    return ag.finish(ended_at=stop + 60 if ended else None)


def coarse(rng, n, character, title, repo, engine, account, spans, after, portrait=None, accent=None):
    ag = Agent(rng, n, character=character, title=title, engine=engine, account=account, repo=repo,
               portrait=portrait, accent=accent)
    for a, b, note in spans:
        ag.seg(a, b, "working", note, source="coarse")
        ag.ev(a, "prompt", note)
        ag.ev(b, "reply", note)
    last = ag.d["segments"][-1]["end"]
    if after == "done":
        ag.seg(last, END, "done", "reported done", source="coarse")
        ag.ev(last, "done", "reported done")
        return ag.finish()
    return ag.finish(ended_at=last + 30, source="coarse")


def headless_jobs(rng, first_n):
    """Workers that queue for one heavy lock: a discrete-event run, FIFO, one holder."""
    jobs, n = [], first_n
    kinds = (("review", 0.0), ("fix", 0.6), ("verify", 0.2), ("rebase", 0.4))
    starts = [hm(17, 10) + i * 900 for i in range(5)]  # evening trickle
    starts += [hm(3, 28) + i * 140 for i in range(14)]  # night rush
    starts += [hm(12, 20), hm(13, 5)]
    for i, s in enumerate(starts):
        kind, p_ship = kinds[i % len(kinds)]
        repo = PUBLIC_REPOS[i % 3]
        num = 601 + i
        title = f"{kind}-{repo[0]}{num}"
        ag = Agent(rng, n, title=title, repo=repo, branch=f"headless-{title}")
        n += 1
        steps = [("work", rng.randint(60, 300))]
        for _ in range(rng.randint(1, 3)):
            steps += [("lock", rng.randint(150, 520)), ("work", rng.randint(40, 200))]
        jobs.append({"ag": ag, "t": s, "steps": steps, "i": 0, "p_ship": p_ship, "kind": kind})

    holds, waits = [], []
    lock_free = START
    queue = []  # (request time, job index)
    heap = [(j["t"], k) for k, j in enumerate(jobs)]
    heapq.heapify(heap)
    for j in jobs:
        j["ag"].ev(j["t"], "prompt", "brief")
    while heap or queue:
        if queue and (not heap or max(lock_free, queue[0][0]) <= heap[0][0]):
            req, k = heapq.heappop(queue)
            j, (_, dur) = jobs[k], jobs[k]["steps"][jobs[k]["i"]]
            got = max(req, lock_free)
            if got > req:
                j["ag"].seg(req, got, "lock_wait", "heavy lock")
                j["ag"].ev(req, "lock_wait", "heavy lock")
                waits.append({"start": req, "end": got, "agent_id": j["ag"].id})
            j["ag"].seg(got, got + dur, "tool_wait", "flock")
            holds.append({"start": got, "end": got + dur, "agent_id": j["ag"].id, "target": "flock make"})
            lock_free = got + dur
            j["i"] += 1
            heapq.heappush(heap, (got + dur, k))
            continue
        t, k = heapq.heappop(heap)
        j = jobs[k]
        if j["i"] >= len(j["steps"]):
            ag = j["ag"]
            if rng.random() < j["p_ship"]:
                for kind in ("commit", "push", "pr_open"):
                    ag.ev(t - 10, kind, ag.d["repo"])
            if j["kind"] == "review":
                ag.ev(t - 5, "review", "review agent")
            ag.ev(t, "done", "reported done")
            j["end"] = t
            continue
        step, dur = j["steps"][j["i"]]
        if step == "lock":
            heapq.heappush(queue, (t, k))
            continue
        j["ag"].seg(t, t + dur, "working", "brief" if j["i"] == 0 else "resume")
        j["i"] += 1
        heapq.heappush(heap, (t + dur, k))
    out = []
    for j in jobs:
        ag = j["ag"]
        if j["kind"] == "fix" and j["t"] > hm(3, 0):
            # The retry came before the job reported done: done moves past it.
            mid = ag.d["segments"][-1]["end"]
            ag.d["events"] = [e for e in ag.d["events"] if e["kind"] != "done"]
            ag.ev(mid, "error", "API retry")
            ag.seg(mid, mid + 70, "error", "API retry")
            j["end"] = mid + 70
            ag.ev(j["end"], "done", "reported done")
        out.append(ag.finish(ended_at=j["end"] + 20))
    return out, holds, waits, n


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="fleet-day.demo.json")
    a = ap.parse_args()
    rng = random.Random(656)

    agents = [orchestrator(rng)]
    agents.append(interactive_worker(rng, 2, "Argos", "klepsydra#601 lock log", "klepsydra", "feat/lock-log-601",
                                     hm(12, 8), hm(14, 6), "assets/portraits/argos.jpg", "#CC79A7",
                                     ended=False, ask_at_end=1))
    agents.append(interactive_worker(rng, 3, "Metis", "techne#402 lessons check", "techne", "feat/lessons-402",
                                     hm(10, 30), hm(11, 58), "src/fleet/faces/kourai/metis-full.webp", "#C8B464"))
    agents.append(coarse(rng, 4, "Chronos", "agy-612", "klepsydra", "agy", "Google AI Pro",
                         [(hm(3, 50), hm(5, 42), "turns (coarse)")], "done",
                         "assets/portraits/chronos.jpg", "#F0E442"))
    agents.append(coarse(rng, 5, "Cupid", "agy session", None, "agy", "Google AI Pro",
                         [(hm(4, 30), hm(4, 44), "turns (coarse)")], "ended",
                         "src/fleet/faces/kourai/cupid-full.webp", "#D55E00"))
    cop = coarse(rng, 6, None, "copilot write-lane worker", None, "copilot", "Copilot",
                 [(hm(4, 0), hm(4, 40), "activity in log"), (hm(5, 5), hm(5, 50), "activity in log"),
                  (hm(6, 30), hm(7, 12), "activity in log")], "ended")
    # a long-lived lane: idle, not exited
    cop["segments"][-1]["state"], cop["segments"][-1]["note"] = "idle", ""
    if len(cop["segments"]) > 1 and cop["segments"][-2]["state"] == "idle":
        cop["segments"][-2]["end"] = cop["segments"][-1]["end"]
        cop["segments"].pop()
    agents.append(cop)
    n = 7
    for i, (h, m, repo) in enumerate(((18, 40, "techne"), (4, 12, "klepsydra"), (9, 5, "talks"), (13, 40, "klepsydra"))):
        agents.append(coarse(rng, n, "Aidos", f"agy review ({repo})", repo, "agy", "Google AI Pro",
                             [(hm(h, m), hm(h, m) + 240 + 60 * i, "delegate review")], "ended",
                             "src/fleet/faces/kourai/aidos-full.webp", "#56B4E9"))
        n += 1
    for h, m, repo in ((18, 45, "techne"), (9, 9, "talks")):
        agents.append(coarse(rng, n, None, f"copilot review ({repo})", repo, "copilot", "Copilot",
                             [(hm(h, m), hm(h, m) + 300, "delegate review")], "ended"))
        n += 1
    jobs, holds, waits, n = headless_jobs(rng, n)
    agents += jobs
    # A red CI run routed back to one fix job, and to Argos.
    for ag in agents:
        if ag["title"].startswith("fix-") and ag["segments"][0]["start"] > hm(3, 0):
            ag["events"].append({"at": ag["segments"][0]["start"] + 30, "kind": "ci_red", "label": ag["repo"]})
            ag["events"].sort(key=lambda e: e["at"])
            break
    agents[1]["events"].append({"at": hm(13, 30), "kind": "ci_red", "label": "klepsydra"})
    agents[1]["events"].sort(key=lambda e: e["at"])

    reviews, open_prs = [[START, 41]], 41
    changes = sorted((e["at"], e["kind"]) for ag in agents for e in ag["events"] if e["kind"] in ("pr_open", "pr_merge"))
    for t, kind in changes:
        open_prs += 1 if kind == "pr_open" else -1
        reviews.append([t, open_prs])
    counted = collections.Counter(e["kind"] for ag in agents for e in ag["events"])
    assert open_prs == 41 + counted["pr_open"] - counted["pr_merge"], "the open-PR series follows the PR events"

    holds.sort(key=lambda h: h["start"])
    waits.sort(key=lambda w: w["start"])
    data = {
        "window": {"start": START, "end": END, "tz": "America/New_York", "generated_at": END},
        "agents": agents,
        "lock": {"holds": holds, "waits": waits},
        "reviews": reviews,
        "gaps": [
            "demo data: every session, time and count here is made up",
            "agy and Copilot keep no Claude transcript: their segments are coarse",
            "agy and Copilot use of the heavy lock is not recorded",
        ],
    }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
        f.write("\n")


if __name__ == "__main__":
    main()
