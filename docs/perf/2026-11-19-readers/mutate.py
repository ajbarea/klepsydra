"""Mutations of the readers, each of which must fail the fleet crate's tests.

Every worker mutates a copy of the checkout with a target folder of its own, so
the checkout is never touched: `python3 mutate.py [workers]` (default 3).
"""

import os
import queue
import subprocess
import sys
import tempfile
import threading

REPO = os.path.realpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../..")
)
M = [
    (
        "kept value never served",
        "src/memo.rs",
        "                if stamp == listed {",
        "                if false && stamp == listed {",
    ),
    (
        "stamp not compared",
        "src/memo.rs",
        "                if stamp == listed {",
        "                if true || stamp == listed {",
    ),
    (
        "racy rule off",
        "src/memo.rs",
        ".is_ok_and(|d| d > RACY)",
        ".is_ok_and(|_| true)",
    ),
    (
        "listed vs held not compared",
        "src/memo.rs",
        "            if listed == held && still(&held) {",
        "            if still(&held) {",
    ),
    (
        "pass end keeps nothing",
        "src/memo.rs",
        "        self.memo.kept = std::mem::take(&mut self.memo.seen);",
        "        self.memo.seen.clear();",
    ),
    (
        "pass end forgets nothing",
        "src/memo.rs",
        "        self.memo.kept = std::mem::take(&mut self.memo.seen);",
        "        let s = std::mem::take(&mut self.memo.seen); self.memo.kept.extend(s);",
    ),
    (
        "reader rescans afresh",
        "src/watch.rs",
        "        let listing = self.scanner.scan(&self.fleet);",
        "        let listing = { self.scanner = Scanner::default(); self.scanner.scan(&self.fleet) };",
    ),
    (
        "usage reader made per read",
        "src/usage.rs",
        "        let now = crate::memo::now();\n        let mut pass = self.memo.pass();",
        "        let now = crate::memo::now();\n        self.memo = Memo::default();\n        let mut pass = self.memo.pass();",
    ),
    (
        "change time not stamped",
        "src/memo.rs",
        "            changed,\n            id: meta.ino(),",
        "            changed: SystemTime::UNIX_EPOCH,\n            id: meta.ino(),",
    ),
    # Equivalent where a replace moves the ctime the stamp already holds:
    # measured for rename, recreate and `ln -f` on ext4, tmpfs and drvfs
    # (POSIX leaves rename's ctime unspecified, so the id stays). winmutate.sh's
    # "listing file id dropped" is killed on NTFS.
    (
        "file id not stamped",
        "src/memo.rs",
        "            id: meta.ino(),",
        "            id: 0,",
        "equivalent",
    ),
    (
        "still by the write time alone",
        "src/memo.rs",
        "        self.modified.max(self.changed)",
        "        self.modified",
    ),
    (
        "second ask in a pass reads again",
        "src/memo.rs",
        "            if let Some((stamp, value)) = memo.seen.get(path) {",
        "            if let Some((stamp, value)) = memo.seen.get(path).filter(|_| false) {",
    ),
    (
        "listing stamp follows links (dir type)",
        "src/memo.rs",
        "        if !meta.is_file() {\n            return None;",
        "        if meta.is_symlink() {\n            return None;",
    ),
    (
        "listing gives no stamps",
        "src/memo.rs",
        "            let stamp = (kind == Kind::File)\n                .then(|| meta.as_ref().and_then(Stamp::of))\n                .flatten();",
        "            let stamp: Option<Stamp> = None;\n            let _ = &meta;",
    ),
    (
        "usage: listed stamp dropped (always None)",
        "src/usage.rs",
        "            Some((e.modified?, dir.join(&e.name), e.stamp))",
        "            Some((e.modified?, dir.join(&e.name), None))",
    ),
    (
        "a followed file is read at every look",
        "src/bounded.rs",
        "self.memo.pass().get(path, listed, memo::now(), || {",
        "self.memo.pass().get(path, None, memo::now(), || {",
    ),
    (
        "a forgotten file keeps its value",
        "src/bounded.rs",
        "        self.memo.forget();",
        "",
    ),
    (
        "one file's stamp dropped",
        "src/memo.rs",
        "        let listed = Stamp::at(path);\n        self.pass()",
        "        let listed = None;\n        self.pass()",
    ),
    (
        "one file's stamp follows a link",
        "src/memo.rs",
        "        Stamp::of(&std::fs::symlink_metadata(path).ok()?)",
        "        Stamp::of(&std::fs::metadata(path).ok()?)",
    ),
    (
        "CI and health follower made per step",
        "src/ci.rs",
        "self.follow.look(",
        "Follow::default().look(",
    ),
    (
        "what's new follower made per step",
        "src/whatsnew.rs",
        "self.files[i].look(",
        "Follow::default().look(",
    ),
    (
        "a moved or woken list file goes by its stamp",
        "src/queue.rs",
        "            self.follow.forget();",
        "",
    ),
    (
        "list follower made per step",
        "src/queue.rs",
        "self.follow.look(p, MAX_BYTES)",
        "Follow::default().look(p, MAX_BYTES)",
    ),
    (
        "keeper file read per look",
        "src/queue.rs",
        "        let kept = memo.one(&file, || {",
        "        memo.forget();\n        let kept = memo.one(&file, || {",
    ),
    (
        "prefs read per look",
        "src/queue.rs",
        "        let read = self.pref.one(prefs, || {",
        "        self.pref.forget();\n        let read = self.pref.one(prefs, || {",
    ),
    (
        "wrap-up request read per step",
        "src/wrapup.rs",
        ".get(&path, stamp(REQUEST)?, clock, || {",
        ".get(&path, stamp(REQUEST)?.and(None), clock, || {",
    ),
    (
        "wrap-up answers read per step",
        "src/wrapup.rs",
        'stamp(&format!("{id}.json"))?, clock',
        'stamp(&format!("{id}.json"))?.and(None), clock',
    ),
    (
        "an answer to an older request counts",
        "src/wrapup.rs",
        "    if f.request != request.id {",
        "    if false && f.request != request.id {",
    ),
    (
        "a clip of any length is shown",
        "src/reply.rs",
        "stamp.len <= HEADER_BYTES || ",
        "",
    ),
]


def run(tree):
    env = {**os.environ, "CARGO_TARGET_DIR": os.path.join(tree, "target")}
    return subprocess.run(
        ["cargo", "test", "-q", "-p", "klepsydra-fleet", "--lib"],
        cwd=os.path.join(tree, "src-tauri"),
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )


def judge(tree, name, f, old, new, expect):
    p = os.path.join(tree, "src-tauri/fleet", f)
    with open(p) as h:
        orig = h.read()
    if orig.count(old) != 1:
        return f"ANCHOR x{orig.count(old)}: {name}"
    try:
        with open(p, "w") as h:
            h.write(orig.replace(old, new))
        r = run(tree)
    finally:
        with open(p, "w") as h:
            h.write(orig)
    out = r.stdout + r.stderr
    if "error: could not compile" in out:
        return f"DOES NOT COMPILE: {name}\n{out[-1500:]}"
    fails = {
        ln.strip()
        for ln in out.splitlines()
        if ln.startswith("    ") and "::" in ln and " " not in ln.strip()
    }
    if expect:
        verdict = (
            "EQUIVALENT, survived as expected"
            if r.returncode == 0
            else "KILLED (expected equivalent)"
        )
    else:
        verdict = "KILLED" if r.returncode else "SURVIVED"
    return f"{verdict}: {name} :: {', '.join(sorted(fails))[:300]}"


def worker(tree, todo, verdicts):
    copy = ["rsync", "-a", "--exclude", "target/", "--exclude", "node_modules/"]
    subprocess.run([*copy, "--exclude", ".git", REPO + "/", tree + "/"], check=True)
    # The unmutated copy must pass first, or every mutant reads as killed.
    base = run(tree)
    if base.returncode:
        verdicts.append("BASELINE FAILS\n" + (base.stdout + base.stderr)[-2000:])
        return
    while True:
        try:
            name, f, old, new, *expect = todo.get_nowait()
        except queue.Empty:
            return
        verdicts.append(judge(tree, name, f, old, new, expect))
        print(verdicts[-1], flush=True)


def main():
    todo = queue.Queue()
    for m in M:
        todo.put(m)
    verdicts = []
    with tempfile.TemporaryDirectory(prefix="readers-mutants-") as top:
        trees = [
            os.path.join(top, str(i)) for i in range(int((sys.argv[1:] or [3])[0]))
        ]
        threads = [
            threading.Thread(target=worker, args=(t, todo, verdicts)) for t in trees
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    good = sum(v.startswith(("KILLED:", "EQUIVALENT")) for v in verdicts)
    print(f"{good} of {len(M)} as expected")
    sys.exit(good != len(M) or len(verdicts) != len(M))


if __name__ == "__main__":
    main()
