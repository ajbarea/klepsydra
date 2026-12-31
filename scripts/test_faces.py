"""The face rules (docs/faces.md) held against the real hook through random days.

Drives hooks/klepsydra-fleet.sh through starts, ends, /clear, crashes, resumes,
handovers, promotions, helpers, late events, theme switches and gaps longer
than a day, and checks every record after every event with a model of its own.

Run:    python3 -I scripts/test_faces.py
Longer: FACES_SEEDS=40 FACES_STEPS=400 python3 -I scripts/test_faces.py
Replay: FACES_SEED=7 python3 -I scripts/test_faces.py
Mutants: python3 -I scripts/test_faces.py --mutate
"""

import concurrent.futures
import json
import os
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "klepsydra-fleet.sh"
KOURAI = json.loads((ROOT / "src" / "fleet" / "themes" / "kourai.json").read_text())
HEPH, ATHENA = "am_michael", "bf_emma"
RESERVED = {HEPH, ATHENA}
DAY = 86400
BOOT = "0b6e1c5a-1111-4222-8333-444455556666"
SEEDS = int(os.environ.get("FACES_SEEDS", "3"))
STEPS = int(os.environ.get("FACES_STEPS", "90"))
JOBS = min(4, os.cpu_count() or 1)


def theme(count, keeper=None):
    """A theme's file with `count` worker faces beside the two reserved ones, and a keeper's when it has one."""
    keys = [k for k in KOURAI["characters"] if k not in RESERVED and k != keeper]
    keys = (keys + [f"x_{i:02}" for i in range(40)])[:count]
    faces = [HEPH, ATHENA, *keys, *([keeper] if keeper else [])]
    return {"characters": {k: {"name": k, "accent": "#808080"} for k in faces}, **({"keeper": keeper} if keeper else {})}


# "few" has a keeper of its own, whom Kourai gives to workers; "many" has none.
THEMES = {"few": theme(4, "af_heart"), "kourai": KOURAI, "many": theme(22), "none": None}


class Broken(Exception):
    """A face rule did not hold."""


class Sim:
    def __init__(self, seed, hook=HOOK):
        self.rng = random.Random(seed)
        self.hook = hook
        self.tmp = tempfile.TemporaryDirectory(prefix="faces-")
        self.work = pathlib.Path(self.tmp.name)
        self.dir = self.work / "dev.ajsoftworks.klepsydra"
        self.fleet = self.dir / "fleet"
        self.fleet.mkdir(parents=True)
        self.state = self.work / "fleet-state"
        self.state.mkdir()
        (self.work / "state").mkdir(mode=0o700)
        (self.work / "boot").write_text(BOOT + "\n")
        self.now = 1_800_000_000
        self.pid = 1000
        self.proc(1, 0, "systemd")
        self.sessions = {}  # sid -> what the model knows of it
        self.helpers = set()  # pids started from an agent's shell
        self.log = []
        self.repeats = self.allocations = 0
        self.wear("kourai")

    def close(self):
        self.tmp.cleanup()

    # --- the world the hook sees ---

    def proc(self, pid, parent, comm, *args):
        d = self.work / "proc" / str(pid)
        d.mkdir(parents=True, exist_ok=True)
        (d / "stat").write_text(
            f"{pid} ({comm}) S {parent} 1 1 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 {pid * 10} 1000 100\n"
        )
        (d / "comm").write_text(comm + "\n")
        (d / "cmdline").write_bytes("".join(f"{a}\0" for a in (comm, *args)).encode())

    def launch(self, sid, name):
        """What launch.sh does: the session's id in its environment and on its command line."""
        s = self.sessions[sid]
        s["env"] = {"KLEPSYDRA_AGENT": name, "KLEPSYDRA_SESSION": sid}
        s["pid"] = self.spawn()
        self.proc(s["pid"], 1, "claude", "--session-id", sid, "--remote-control", name)

    def spawn(self, parent=1, *args):
        """A Claude Code process and the shell its hooks run in; returns its pid."""
        self.pid += 2
        self.proc(self.pid, parent, "claude", *args)
        self.proc(self.pid + 1, self.pid, "bash")
        return self.pid

    def kill(self, pid):
        for p in (pid, pid + 1):
            shutil.rmtree(self.work / "proc" / str(p), ignore_errors=True)

    def wear(self, name):
        self.theme = name
        cast = self.work / "cast.json"
        cast.unlink(missing_ok=True)
        if THEMES[name] is not None:
            cast.write_text(json.dumps(THEMES[name]))

    def env(self, extra):
        return {
            "PATH": os.environ["PATH"],
            "HOME": str(self.work),
            "KLEPSYDRA_DIR": str(self.dir),
            "KLEPSYDRA_STATE": str(self.work / "state"),
            "KLEPSYDRA_NOW": str(self.now),
            "KLEPSYDRA_PROC": str(self.work / "proc"),
            "KLEPSYDRA_CAST": str(self.work / "cast.json"),
            "KLEPSYDRA_BOOT_ID": str(self.work / "boot"),
            "KLEPSYDRA_ASK_WATCH": "0",
            "FLEET_STATE": str(self.state),
            **extra,
        }

    def records(self):
        out = {}
        for f in self.fleet.glob("*.json"):
            out[f.stem] = json.loads(f.read_text())
        return out

    # --- the rules ---

    @staticmethod
    def last(rec):
        times = [rec.get("started_at"), rec.get("state_at"), rec.get("written_at")]
        times += [(rec.get(k) or {}).get("at") for k in ("where", "prompt", "reply", "ended")]
        return max((t for t in times if isinstance(t, (int, float))), default=0)

    def running(self, sid):
        s = self.sessions[sid]
        return s["pid"] is not None and not s["ended"]

    def allowed(self, sid, before, orch, cleared, succeeds):
        """Every face the rules let `sid` be given now; empty for none yet."""
        others = {i: r for i, r in before.items() if i != sid and self.sessions[i]["face"]}
        face = {i: self.sessions[i]["face"] for i in others}
        worn = {face[i] for i in others if self.running(i)}
        if orch:
            if cleared and self.sessions[cleared]["face"] in RESERVED:
                return {self.sessions[cleared]["face"]}
            if worn >= RESERVED and succeeds in face and self.running(succeeds) and face[succeeds] in RESERVED:
                return {face[succeeds]}
            pool = (RESERVED - worn) or RESERVED
            seen = {c: max((self.last(others[i]) for i in others if face[i] == c), default=-1) for c in pool}
            return {c for c in pool if seen[c] == min(seen.values())}
        if THEMES[self.theme] is None:
            return set()
        pool = set(THEMES[self.theme]["characters"]) - RESERVED - {THEMES[self.theme].get("keeper")}
        counted = [i for i in others if self.running(i) or self.now - self.last(others[i]) <= DAY]
        shown = {c: sum(face[i] == c for i in counted) for c in pool}
        least = {c for c in pool if shown[c] == min(shown.values())}
        self.repeats += min(shown.values()) > 0
        return (least - worn) or least

    def fire(self, sid, event, source=None, extra=None, succeeds=None, cleared=None):
        s = self.sessions[sid]
        before = self.records()
        payload = {
            "session_id": sid,
            "cwd": str(self.work),
            "hook_event_name": event,
            "transcript_path": "",
            **({"source": source} if source else {}),
            **({"reason": "clear" if cleared else "other"} if event == "SessionEnd" else {}),
            **({"prompt": "go"} if event == "UserPromptSubmit" else {}),
            **({"tool_name": "Read", "tool_input": {}, "tool_response": {}} if event == "PostToolUse" else {}),
            **(extra or {}),
        }
        env = dict(s["env"])
        if succeeds:
            env["KLEPSYDRA_SUCCEEDS"] = succeeds
        env["KLEPSYDRA_PID"] = str(s["pid"] + 1)
        self.log.append(f"t={self.now} {event} {source or ''} {sid[:8]} pid={s['pid']} {s['env']}")
        # The orchestrator when it starts: launched as him, or on record as him.
        record = (self.state / "orchestrator.session").read_text().strip() if s["on_record"] else ""
        orch = s["heph"] or record == sid
        settles = s["face"] is None and event != "SessionEnd" and (event == "SessionStart" or sid in before)
        allowed = self.allowed(sid, before, orch, cleared, succeeds) if settles else None
        subprocess.run(
            ["bash", str(self.hook)], input=json.dumps(payload), text=True, env=self.env(env), check=True, timeout=60
        )
        self.check(sid, before, settles, allowed, orch)

    def check(self, sid, before, settles, allowed, orch):
        after = self.records()
        if sid not in after:
            raise Broken(f"no record for {sid[:8]}")
        # Started by hand the role also goes by his tmux pane, which this world has none of.
        launched = "KLEPSYDRA_AGENT" in self.sessions[sid]["env"]
        if launched and not after[sid].get("ended") and (after[sid].get("orchestrator") is True) != orch:
            raise Broken(f"{sid[:8]} is recorded as orchestrator: {after[sid].get('orchestrator')}, not {orch}")
        for i in before.keys() - after.keys():
            if self.running(i) or self.now - self.last(before[i]) <= DAY:
                raise Broken(f"the record of {i[:8]} went while it counts")
        for i, rec in after.items():
            known, face = self.sessions[i]["face"], rec.get("face")
            for gone in ("voice", "voice_from", "voice_repo", "orchestrator_face"):
                if gone in rec:
                    raise Broken(f"{i[:8]} still records {gone}")
            if i == sid and settles:
                if (face or None) is None and allowed:
                    raise Broken(f"{i[:8]} was given no face; allowed {sorted(allowed)}")
                if face and face not in allowed:
                    raise Broken(f"{i[:8]} (orchestrator: {orch}) was given {face}; allowed {sorted(allowed)}")
                if face:
                    self.sessions[i]["face"] = face
                    self.allocations += 1
            elif face != known:
                raise Broken(f"{i[:8]} changed face from {known} to {face}")
        # A session whose record was pruned is new here if it comes back.
        for i in self.sessions.keys() - after.keys():
            self.sessions[i]["face"] = None

    # --- what happens in a day ---

    def new(self, pid, env=None, heph=False, on_record=False):
        sid = str(uuid.UUID(int=self.rng.getrandbits(128), version=4))
        self.sessions[sid] = {
            "pid": pid, "env": env or {}, "face": None, "ended": False, "heph": heph, "on_record": on_record,
        }  # fmt: skip
        return sid

    def pick(self, test):
        found = [i for i in self.sessions if test(self.sessions[i])]
        return self.rng.choice(found) if found else None

    def live(self, heph=None):
        return self.pick(lambda s: s["pid"] and not s["ended"] and (heph is None or s["heph"] == heph))

    def begin(self, sid, **kw):
        # Hooks run async: now and then a tool's lands before the start's.
        if self.rng.random() < 0.15:
            self.fire(sid, "PostToolUse", **{k: v for k, v in kw.items() if k == "succeeds"})
        self.fire(sid, "SessionStart", **{"source": "startup", **kw})

    def do_start(self):
        sid = self.new(None)
        self.launch(sid, f"w{self.rng.randrange(9)}")
        self.begin(sid)

    def do_plain(self):
        self.begin(self.new(self.spawn()))

    def do_event(self):
        if sid := self.live():
            self.fire(sid, self.rng.choice(["UserPromptSubmit", "PostToolUse", "Stop"]))

    def do_end(self):
        if sid := self.live():
            self.end(sid)

    def end(self, sid):
        self.fire(sid, "SessionEnd")
        s = self.sessions[sid]
        self.kill(s["pid"])
        s["pid"], s["ended"] = None, True

    def do_crash(self):
        if sid := self.live():
            self.kill(self.sessions[sid]["pid"])
            self.sessions[sid]["pid"] = None

    def do_clear(self):
        if sid := self.live(self.rng.choice([True, False])):
            old = self.sessions[sid]
            self.fire(sid, "SessionEnd", cleared=sid)
            old["ended"] = True
            new = self.new(old["pid"], old["env"], self.follows(sid))
            old["pid"] = None
            # The new session's prompt and tool hooks can land before its start.
            for event in ["UserPromptSubmit", "PostToolUse"][: self.rng.choice([0, 0, 1, 2])]:
                self.fire(new, event, cleared=sid)
            self.fire(new, "SessionStart", source="clear", cleared=sid)
            # The fleet's registry follows him to the new session.
            if self.on_record() == sid:
                (self.state / "orchestrator.session").write_text(new + "\n")

    def on_record(self):
        f = self.state / "orchestrator.session"
        return f.read_text().strip() if f.exists() else ""

    def follows(self, sid):
        """Whether what follows `sid` in its process is the orchestrator: started by hand, only on record."""
        s = self.sessions[sid]
        return s["heph"] and ("KLEPSYDRA_AGENT" in s["env"] or self.on_record() == sid)

    def do_switch(self):
        """/resume or /branch inside a running session: another conversation in its process."""
        sid = self.live(self.rng.choice([True, False]))
        if sid:
            old = self.sessions[sid]
            self.fire(sid, "SessionEnd", cleared=sid)
            old["ended"] = True
            # Any old conversation but the one his terminal was launched with, which is his.
            first = old["env"].get("KLEPSYDRA_SESSION")
            to = self.pick(lambda s: not s["pid"] and s is not self.sessions.get(first)) if self.rng.random() < 0.5 else None
            to = to or self.new(None)
            self.sessions[to].update(pid=old["pid"], env=old["env"], heph=self.follows(sid), ended=False)
            old["pid"] = None
            self.fire(to, "SessionStart", source=self.rng.choice(["resume", "fork"]), cleared=sid)

    def do_resume(self):
        sid = self.pick(lambda s: not s["pid"])
        if sid:
            s = self.sessions[sid]
            s["ended"] = False
            name = s["env"].get("KLEPSYDRA_AGENT")
            if s["heph"] or name not in (None, "heph"):
                # A launch asks for the face anew; an old one is never passed on.
                self.launch(sid, "heph" if s["heph"] else name)
            else:
                s["pid"] = self.spawn()
            self.fire(sid, "SessionStart", source="resume")

    def do_handover(self):
        """A move: the new orchestrator starts beside the old one, which then ends."""
        old = self.live(True)
        sid = self.new(None, heph=True)
        self.launch(sid, "heph")
        env = self.sessions[sid]["env"]
        if self.rng.random() < 0.7:
            told = subprocess.run(
                ["bash", str(self.hook), "face", sid, old or ""],
                text=True, env=self.env({}), check=True, timeout=60, capture_output=True,
            ).stdout  # fmt: skip
            env["KERYX_VOICE"] = told
        self.begin(sid, succeeds=old)
        if env.get("KERYX_VOICE", self.sessions[sid]["face"]) != self.sessions[sid]["face"]:
            raise Broken(f"told {env['KERYX_VOICE']} and given {self.sessions[sid]['face']}")
        (self.state / "orchestrator.session").write_text(sid + "\n")
        if old and self.rng.random() < 0.8:
            self.end(old)

    def do_promote(self):
        """A worker put on record as the orchestrator keeps its face."""
        sid = self.pick(lambda s: s["pid"] and s["pid"] not in self.helpers and not s["ended"] and s["env"].get("KLEPSYDRA_AGENT") != "heph")
        if sid:
            for s in self.sessions.values():
                s["on_record"] = False
            self.sessions[sid]["on_record"] = True
            (self.state / "orchestrator.session").write_text(sid + "\n")
            self.fire(sid, "UserPromptSubmit")
            # Started by hand he keeps the role, through a /clear too; a worker's launch name ends it.
            self.sessions[sid]["heph"] = "KLEPSYDRA_AGENT" not in self.sessions[sid]["env"]

    def do_helper(self):
        """A run started from an agent's shell, the agent's names in its environment."""
        if boss := self.live(self.rng.choice([True, None])):
            s = self.sessions[boss]
            detached = self.rng.random() < 0.5
            env = {"KERYX_VOICE": s["face"] or HEPH, **s["env"]}
            # Its command line may name the agent's first session, but not as its own.
            first = s["env"].get("KLEPSYDRA_SESSION", boss)
            argv = self.rng.choice([(), ("-p", "check", first), ("--resume", first, "--fork-session"), (f"--resume={first}",)])
            pid = self.spawn(1 if detached else s["pid"], *argv)
            self.helpers.add(pid)
            self.begin(self.new(pid, env))

    def do_theme(self):
        self.wear(self.rng.choice(list(THEMES)))

    def do_hours(self):
        self.now += self.rng.randrange(3600, 9 * 3600)

    def do_days(self):
        self.now += self.rng.randrange(DAY, 3 * DAY)

    WEIGHTS = {
        "start": 30, "plain": 4, "event": 14, "end": 14, "crash": 4, "clear": 10, "switch": 4, "resume": 5, "handover": 10,
        "promote": 2, "helper": 6, "theme": 3, "hours": 8, "days": 2,
    }  # fmt: skip

    def run(self, steps):
        for _ in range(steps):
            self.now += self.rng.randrange(1, 900)
            what = self.rng.choices(list(self.WEIGHTS), list(self.WEIGHTS.values()))[0]
            self.log.append(f"-- {what}")
            getattr(self, f"do_{what}")()


def one(seed, steps=STEPS, hook=HOOK):
    """Run one seed: (what broke or None, the last steps, faces given, repeats)."""
    sim = Sim(seed, hook)
    try:
        sim.run(steps)
        return None, [], sim.allocations, sim.repeats
    except Broken as e:
        return str(e), sim.log[-12:], sim.allocations, sim.repeats
    finally:
        sim.close()


def together():
    """Sessions starting at one moment never share a face: the lock orders them."""
    sim = Sim(1)
    try:
        sids = [sim.new(sim.spawn(), {"KLEPSYDRA_AGENT": f"w{i}"}) for i in range(8)]
        runs = []
        for sid in sids:
            payload = {"session_id": sid, "cwd": str(sim.work), "hook_event_name": "SessionStart", "source": "startup"}
            env = {**sim.sessions[sid]["env"], "KLEPSYDRA_PID": str(sim.sessions[sid]["pid"] + 1)}
            p = subprocess.Popen(["bash", str(HOOK)], stdin=subprocess.PIPE, text=True, env=sim.env(env))
            p.stdin.write(json.dumps(payload))
            p.stdin.close()
            runs.append(p)
        for p in runs:
            p.wait(timeout=60)
        faces = [sim.records()[sid].get("face") for sid in sids]
        return None if len(set(faces)) == 8 and None not in faces else f"eight at once were given {faces}"
    finally:
        sim.close()


# Each row breaks one rule's code; the run must notice.
MUTANTS = [
    ("a worker may take a reserved face", [('    reserved_face "$c" && continue\n', "")]),
    ("a worker may take the keeper's face", [(" and . != $keeper)", ")")]),
    ("the keeper is Kourai's in every theme", [(".keeper as $keeper |", '"af_nicole" as $keeper |')]),
    (
        "a face is given again on every event",
        [("if [[ $old != *'\"face\":\"'* && $event", "if [[ $event"), ("((.face | text) //", "(($face | text) // (.face | text) //")],
    ),
    ("shown faces are not counted", [("&& shows[$face]=$(( ${shows[$face]:-0} + 1 ))", "&& shows[$face]=0")]),
    ("a face counts for an hour, not a day", [("$3 - last <= PRUNE_AFTER", "$3 - last <= 3600")]),
    ("a running session idle for a day stops counting", [("(( runs || $3 - last", "(( $3 - last")]),
    ("a repeat ignores who runs", [("* 2 + ${worn[$c]:-0} ))", "* 2 ))")]),
    ("a repeat takes any face", [("if [[ -z $least ]] || (( key < least ))", "if [[ -z $least ]] || (( 1 ))")]),
    ("a nested helper is the agent it came from", [('nested_claude "$found_pid"; then helper=1', 'nested_claude "$found_pid"; then :')]),
    ("a detached helper is the agent it came from", [('started_with "$found_pid" "$launched_as" || helper=1', 'started_with "$found_pid" "$launched_as" || :')]),
    ("his id anywhere on the command line is his launch", [('argv_session --session-id\n  [[ -n $ARGV_SESSION && $ARGV_SESSION == "$2" ]]', '[[ " ${claude_argv[*]} " == *" $2 "* ]]')]),
    ("a --resume of his id is his launch", [("argv_session --session-id\n", "argv_session --session-id --resume\n")]),
    ("only his first session is his", [('started_with "$found_pid" "$launched_as" || helper=1', "helper=1")]),
    ("an event before the start does not follow him", [("$event != SessionEnd && $source != startup &&", "$event == SessionStart && $source != startup &&")]),
    ("a /resume in his terminal does not follow him", [("$event != SessionEnd && $source != startup &&", "$event != SessionEnd && $event != SessionStart &&")]),
    ("one started by hand loses the role at a /clear", [("$helper == 0 && $cleared_orch == true", "$helper == 0 && $cleared_orch == never")]),
    ("an early event settles the face", [("&& ( $event == SessionStart || -n $old ) && ( $cast", "&& ( $cast")]),
    ("the orchestrator takes a face that is worn", [("elif (( ${worn[$other]:-0} < ${worn[$hint]:-0} )); then c=$other", "elif false; then :")]),
    ("the orchestrator takes the face seen last", [("&& ${seen_at[$other]:--1} < ${seen_at[$hint]:--1}", "&& ${seen_at[$other]:--1} > ${seen_at[$hint]:--1}")]),
    ("a /clear loses the orchestrator's face", [('if [[ $4 == true ]] && reserved_face "${6:-}"; then', "if false; then")]),
    ("a move forgets whom it replaces", [('&& reserved_face "$replaced"; then c=$replaced', "&& false; then :")]),
    ("the prune takes a record that counts", [("(( now - last > PRUNE_AFTER )) || continue", "(( now - last > 7200 )) || continue")]),
]  # fmt: skip


FIRST_SEED = int(os.environ.get("FACES_SEED", "1"))
MUTANT_SEEDS = range(FIRST_SEED, FIRST_SEED + max(SEEDS, 12))


def mutant(name, edits, source, folder):
    """The seed that notices the broken hook, and what it saw; None if none does."""
    text = source
    for old, new in edits:
        if text.count(old) != 1:
            sys.exit(f"mutant {name!r}: its text is in the hook {text.count(old)} times: {old!r}")
        text = text.replace(old, new)
    hook = pathlib.Path(folder) / f"{uuid.uuid4()}.sh"
    hook.write_text(text)
    for seed in MUTANT_SEEDS:
        broke = one(seed, max(STEPS, 150), hook)[0]
        if broke:
            return f"seed {seed}: {broke}"
    return None


def mutate():
    source = HOOK.read_text()
    survived = 0
    with tempfile.TemporaryDirectory(prefix="faces-mutants-") as tmp, concurrent.futures.ThreadPoolExecutor(JOBS) as pool:
        # A seed the real hook fails would kill every mutant.
        for seed, (broke, *_) in zip(MUTANT_SEEDS, pool.map(lambda n: one(n, max(STEPS, 150)), MUTANT_SEEDS), strict=True):
            if broke:
                sys.exit(f"the unbroken hook fails seed {seed}: {broke}")
        runs = [(name, pool.submit(mutant, name, edits, source, tmp)) for name, edits in MUTANTS]
        for name, run in runs:
            killed = run.result()
            survived += killed is None
            print(f"{'killed  ' if killed else 'SURVIVED'} {name}" + (f"  ({killed})" if killed else ""), flush=True)
    print(f"{len(MUTANTS) - survived} of {len(MUTANTS)} killed")
    return survived


def main():
    if "--mutate" in sys.argv:
        return mutate()
    seeds = [int(os.environ["FACES_SEED"])] if "FACES_SEED" in os.environ else range(1, SEEDS + 1)
    failures = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=JOBS) as pool:
        for seed, (broke, log, given, repeats) in zip(seeds, pool.map(one, seeds), strict=True):
            print(f"{'FAIL' if broke else 'ok  '} seed {seed}: {given} faces given, {repeats} of them repeats")
            if broke:
                failures += 1
                print("\n".join(["  " + broke, *("    " + line for line in log)]))
    broke = together()
    print(f"{'FAIL ' + broke if broke else 'ok   eight sessions starting at once wear eight faces'}")
    return failures + bool(broke)


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
