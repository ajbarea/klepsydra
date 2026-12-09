//! The fleet's day, as the wall's water clock reads it: the day logs in the
//! data folder's `history/` (one JSON object per line), cut to the last 24
//! hours. The fleet hook writes `hook-<UTC date>.jsonl`: each session's state
//! changes, long tool calls, commits and pushes (the resume service adds agy's
//! state changes there, under the same fleet lock). `fleet/heavy.sh` (#423)
//! writes `<UTC date>.jsonl`: each heavy-lock run, a queued line when it had to
//! wait, and a left line when a queued run gave up. `fleet/ci_watch.py`
//! writes `ci-<UTC date>.jsonl`: each red run it routes and each PR opened or
//! merged, by repo and branch (from GitHub's own record). Files are read from
//! where the last step stopped, so a step reads only the lines written since;
//! a file that shrank is read again from its start.

use crate::bounded;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::Path;

/// The folder in the data dir.
pub const DIR: &str = "history";
/// How far back the view reaches.
pub const WINDOW_S: i64 = 24 * 3600;
/// The most of one file ever held: the hook stops appending past 16 MiB.
const MAX_FILE_BYTES: u64 = 24 << 20;
/// Writers' file name prefixes: the hook's, heavy.sh's (none), the CI watch's
/// and the app's own (who each session is, crate::who).
const PREFIXES: [&str; 4] = ["hook-", "", "ci-", crate::who::PREFIX];
/// A queued run with no end this old has stopped without a word.
const QUEUED_MAX_S: i64 = 2 * 3600;
/// Unchanged files still rebuild the view this often, so old lines fall off.
const REBUILD_S: i64 = 600;
/// Caps on what one view carries.
const MAX_SESSIONS: usize = 400;
const MAX_PER_SESSION: usize = 4000;
const MAX_RUNS: usize = 4000;

const STATES: [&str; 6] = ["new", "working", "needs_you", "done", "error", "ended"];
/// A session's own ships, read from git's reflog by the hook.
const SHIPS: [&str; 2] = ["commit", "push"];
/// Ships by repo and branch, from GitHub through the CI watch.
const BRANCH_SHIPS: [&str; 3] = ["ci_red", "pr_open", "pr_merge"];

/// One line of a day log that the view uses.
#[derive(Clone, Debug, PartialEq)]
enum Rec {
    State {
        t: i64,
        sid: String,
        s: &'static str,
    },
    Tool {
        t: i64,
        from: i64,
        sid: String,
        note: String,
    },
    Ship {
        t: i64,
        sid: String,
        e: &'static str,
        sha: Option<String>,
        repo: Option<String>,
    },
    Queued {
        t: i64,
        id: String,
        sid: String,
    },
    Ran {
        t: i64,
        id: String,
        sid: String,
        wait: i64,
        hold: i64,
        slot: u64,
    },
    /// A queued run that left the line without running (heavy.sh's "left").
    Left {
        t: i64,
        id: String,
    },
    /// Who a session is (crate::who): the latest line for it wins.
    Who {
        t: i64,
        sid: String,
        who: Map<String, Value>,
    },
    BranchShip {
        t: i64,
        e: &'static str,
        repo: String,
        branch: String,
        pr: Option<u64>,
    },
}

impl Rec {
    fn t(&self) -> i64 {
        match self {
            Rec::State { t, .. }
            | Rec::Tool { t, .. }
            | Rec::Ship { t, .. }
            | Rec::Queued { t, .. }
            | Rec::Ran { t, .. }
            | Rec::Left { t, .. }
            | Rec::Who { t, .. }
            | Rec::BranchShip { t, .. } => *t,
        }
    }
}

fn uuid(s: &str) -> bool {
    s.len() == 36
        && s.bytes().enumerate().all(|(i, b)| match i {
            8 | 13 | 18 | 23 => b == b'-',
            _ => b.is_ascii_hexdigit(),
        })
}

fn word(s: &str, max: usize, extra: &str) -> bool {
    !s.is_empty()
        && s.len() <= max
        && s.chars()
            .all(|c| c.is_ascii_alphanumeric() || extra.contains(c))
}

fn known(set: &[&'static str], v: &Value) -> Option<&'static str> {
    let s = v.as_str()?;
    set.iter().copied().find(|k| *k == s)
}

/// A line as a record, or None for anything this reader does not take: a
/// malformed line, an unknown kind or version, a session id that is not a
/// UUID (heavy.sh writes "" for agy and Copilot runs, kept as "").
fn parse(line: &[u8]) -> Option<Rec> {
    let v: Value = serde_json::from_slice(line).ok()?;
    if v["v"] != 1 {
        return None;
    }
    let t = v["t"].as_i64().filter(|t| *t > 0)?;
    let sid = v["sid"].as_str().unwrap_or("");
    let sid_ok = uuid(sid);
    match v["k"].as_str()? {
        "state" if sid_ok => Some(Rec::State {
            t,
            sid: sid.into(),
            s: known(&STATES, &v["s"])?,
        }),
        "tool" if sid_ok => {
            let from = v["from"].as_i64().filter(|f| *f > 0 && *f <= t)?;
            let note = v["note"].as_str().filter(|n| word(n, 24, ". _-"))?;
            Some(Rec::Tool {
                t,
                from,
                sid: sid.into(),
                note: note.into(),
            })
        }
        "ship" if v.get("sid").is_none() => Some(Rec::BranchShip {
            t,
            e: known(&BRANCH_SHIPS, &v["e"])?,
            repo: v["repo"].as_str().filter(|r| word(r, 100, "._-"))?.into(),
            branch: v["branch"]
                .as_str()
                .filter(|b| word(b, 200, "._-/+"))?
                .into(),
            pr: v["pr"].as_u64().filter(|p| *p > 0 && *p < 1_000_000_000),
        }),
        "ship" if sid_ok => Some(Rec::Ship {
            t,
            sid: sid.into(),
            e: known(&SHIPS, &v["e"])?,
            sha: v["sha"]
                .as_str()
                .filter(|h| (7..=64).contains(&h.len()) && h.bytes().all(|b| b.is_ascii_hexdigit()))
                .map(String::from),
            repo: v["repo"]
                .as_str()
                .filter(|r| word(r, 100, "._-"))
                .map(String::from),
        }),
        "who" if sid_ok => Some(Rec::Who {
            t,
            sid: sid.into(),
            who: who(&v)?,
        }),
        "lock" => {
            let id = v["id"].as_str().filter(|i| word(i, 40, "."))?;
            let sid = if sid_ok { sid } else { "" };
            match v["e"].as_str()? {
                "left" => Some(Rec::Left { t, id: id.into() }),
                "queued" => Some(Rec::Queued {
                    t,
                    id: id.into(),
                    sid: sid.into(),
                }),
                "ran" => {
                    let wait = v["wait"].as_i64().filter(|w| *w > 0 && *w <= t)?;
                    let hold = v["hold"].as_i64().filter(|h| *h >= wait && *h <= t)?;
                    Some(Rec::Ran {
                        t,
                        id: id.into(),
                        sid: sid.into(),
                        wait,
                        hold,
                        slot: v["slot"].as_u64().unwrap_or(1),
                    })
                }
                _ => None,
            }
        }
        _ => None,
    }
}

/// Whether one optional field of a who line reads as its kind: a name of
/// plain text, a face from the cast, an engine, repo and branch as words. The
/// app's writer (crate::who) keeps only fields that pass, so no line it writes
/// is dropped here.
pub fn who_field_ok(k: &str, v: &Value) -> bool {
    match k {
        "name" => v.as_str().is_some_and(|n| {
            !n.is_empty()
                && n.chars().count() <= crate::who::NAME_CHARS
                && !n.chars().any(char::is_control)
        }),
        "face" => known(&crate::picks::CAST, v).is_some(),
        "engine" => v.as_str().is_some_and(|x| word(x, 20, "._-")),
        "repo" => v.as_str().is_some_and(|x| word(x, 100, "._-")),
        "branch" => v.as_str().is_some_and(|x| word(x, 200, "._-/+")),
        _ => false,
    }
}

/// The optional fields a who line may carry.
pub const WHO_FIELDS: [&str; 5] = ["name", "face", "engine", "repo", "branch"];

/// A who line's fields: each optional one present must pass `who_field_ok`,
/// and both flags must be there. None for anything else.
pub fn who(v: &Value) -> Option<Map<String, Value>> {
    let mut m = Map::new();
    for k in WHO_FIELDS {
        if let Some(x) = v.get(k) {
            if !who_field_ok(k, x) {
                return None;
            }
            m.insert(k.into(), x.clone());
        }
    }
    for k in ["pane", "orch"] {
        m.insert(k.into(), v[k].as_bool()?.into());
    }
    Some(m)
}

/// One session's day: its states, long tool calls and changes shipped.
type Lanes = (Vec<Value>, Vec<Value>, Vec<Value>);

/// What has been read of one file.
#[derive(Default)]
struct Read {
    /// Where the next read starts: just past the last whole line.
    pos: u64,
    recs: Vec<Rec>,
}

/// The UTC date of `t`, as the writers name their files (`date -u +%F`):
/// days since the epoch to a civil date, by Howard Hinnant's algorithm.
pub fn utc_day(t: i64) -> Option<String> {
    if t < 0 {
        return None;
    }
    let z = t.div_euclid(86_400) + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    Some(format!("{year:04}-{month:02}-{day:02}"))
}

/// Follows the day logs, step by step.
#[derive(Default)]
pub struct Follower {
    files: HashMap<String, Read>,
    view: Option<Value>,
    built_at: i64,
}

impl Follower {
    /// The view when it changed since the last step, else None.
    pub fn step(&mut self, dir: &Path, now: i64) -> Option<Value> {
        let folder = dir.join(DIR);
        let usable = std::fs::symlink_metadata(&folder).is_ok_and(|m| m.is_dir());
        let mut names = Vec::new();
        if usable {
            for day in [utc_day(now - WINDOW_S), utc_day(now)]
                .into_iter()
                .flatten()
            {
                for p in PREFIXES {
                    names.push(format!("{p}{day}.jsonl"));
                }
            }
        }
        let before = self.files.len();
        self.files.retain(|name, _| names.contains(name));
        let mut dirty = self.files.len() != before;
        for name in &names {
            dirty |= self.read(&folder.join(name), name);
        }
        if !dirty && self.view.is_some() && now - self.built_at < REBUILD_S {
            return None;
        }
        self.built_at = now;
        let view = self.build(now);
        if self.view.as_ref() == Some(&view) {
            return None;
        }
        self.view = Some(view.clone());
        Some(view)
    }

    /// Read what `path` gained since the last step; true when the records changed.
    fn read(&mut self, path: &Path, name: &str) -> bool {
        let pos = self.files.get(name).map_or(0, |r| r.pos);
        let Ok((bytes, start, len)) = bounded::read_from(path, pos, MAX_FILE_BYTES) else {
            return self.files.remove(name).is_some_and(|r| !r.recs.is_empty());
        };
        let entry = self.files.entry(name.to_string()).or_default();
        let mut changed = false;
        // Shorter than what was read: truncated or replaced, so read anew.
        let asked = if len < pos {
            changed = !entry.recs.is_empty();
            entry.recs.clear();
            entry.pos = 0;
            0
        } else {
            pos
        };
        let Some(last) = bytes.iter().rposition(|b| *b == b'\n') else {
            if entry.pos < start {
                entry.pos = start;
            }
            return changed;
        };
        let mut lines = bytes[..last].split(|b| *b == b'\n');
        // A read that skipped part of the file starts mid-line.
        if start > asked {
            lines.next();
        }
        for line in lines {
            if let Some(rec) = parse(line) {
                entry.recs.push(rec);
                changed = true;
            }
        }
        entry.pos = start + last as u64 + 1;
        changed
    }

    fn build(&self, now: i64) -> Value {
        let start = now - WINDOW_S;
        let mut all: Vec<&Rec> = self.files.values().flat_map(|r| r.recs.iter()).collect();
        all.sort_by_key(|r| r.t());

        let mut sessions: BTreeMap<&str, Lanes> = BTreeMap::new();
        let mut last_seen: HashMap<&str, i64> = HashMap::new();
        let mut runs = Vec::new();
        let mut ran: HashSet<&str> = HashSet::new();
        let mut queued = Vec::new();
        let mut branch_ships = Vec::new();
        // The hook may log one commit or push again on a later git call in
        // the same reflog window: each (session, kind, commit) counts once.
        let mut shipped: HashSet<(&str, &str, &str)> = HashSet::new();
        // A PR opens and merges once; a red run may recur on one PR.
        let mut moved: HashSet<(&str, &str, u64)> = HashSet::new();
        let mut whos: HashMap<&str, &Map<String, Value>> = HashMap::new();
        for r in &all {
            match r {
                Rec::State { t, sid, s } => {
                    let e = sessions.entry(sid).or_default();
                    if *t < start {
                        // Only the latest state before the window opens it.
                        e.0.clear();
                    }
                    e.0.push(json!([(*t).max(start), s]));
                    last_seen.insert(sid, *t);
                }
                Rec::Tool { t, from, sid, note } if *t >= start => {
                    sessions
                        .entry(sid)
                        .or_default()
                        .1
                        .push(json!([(*from).max(start), t, note]));
                    last_seen.insert(sid, *t);
                }
                Rec::Ship {
                    t,
                    sid,
                    e,
                    sha,
                    repo,
                } if *t >= start => {
                    if let Some(h) = sha {
                        if !shipped.insert((sid, e, h)) {
                            continue;
                        }
                    }
                    sessions
                        .entry(sid)
                        .or_default()
                        .2
                        .push(json!([t, e, sha, repo]));
                    last_seen.insert(sid, *t);
                }
                // Sorted by time, so the newest line names it.
                Rec::Who { sid, who, .. } => {
                    whos.insert(sid, who);
                }
                // A run that left the line is no longer queued.
                Rec::Left { id, .. } => {
                    ran.insert(id);
                }
                Rec::BranchShip {
                    t,
                    e,
                    repo,
                    branch,
                    pr,
                } if *t >= start => {
                    if let (true, Some(n)) = (*e != "ci_red", pr) {
                        if !moved.insert((e, repo, *n)) {
                            continue;
                        }
                    }
                    branch_ships.push(json!([t, e, repo, branch, pr]));
                }
                Rec::Ran {
                    t,
                    id,
                    sid,
                    wait,
                    hold,
                    slot,
                } => {
                    ran.insert(id);
                    if *t >= start {
                        runs.push(json!([
                            sid,
                            (*wait).max(start),
                            (*hold).max(start),
                            t,
                            slot
                        ]));
                    }
                }
                _ => {}
            }
        }
        for r in &all {
            if let Rec::Queued { t, id, sid } = r {
                if !ran.contains(id.as_str()) && *t >= now - QUEUED_MAX_S && *t <= now {
                    queued.push(json!([sid, t]));
                }
            }
        }
        // Sessions seen only before the window, and nothing since, are not in it.
        sessions.retain(|sid, (states, tools, ships)| {
            !tools.is_empty()
                || !ships.is_empty()
                || last_seen.get(sid).is_some_and(|t| *t >= start)
                || {
                    // Still in a live state when the window opened: shown from its start.
                    states.last().is_some_and(|s| s[1] != "ended")
                }
        });
        let mut out = Map::new();
        let mut kept: Vec<(&str, i64)> = sessions
            .keys()
            .map(|s| (*s, last_seen.get(s).copied().unwrap_or(0)))
            .collect();
        kept.sort_by_key(|(_, t)| std::cmp::Reverse(*t));
        kept.truncate(MAX_SESSIONS);
        for (sid, _) in kept {
            let (mut states, mut tools, mut ships) = sessions.remove(sid).unwrap_or_default();
            for v in [&mut states, &mut tools, &mut ships] {
                if v.len() > MAX_PER_SESSION {
                    v.drain(..v.len() - MAX_PER_SESSION);
                }
            }
            let mut lane = json!({ "states": states, "tools": tools, "ships": ships });
            if let Some(w) = whos.get(sid) {
                lane["who"] = Value::Object((*w).clone());
            }
            out.insert(sid.into(), lane);
        }
        for v in [&mut runs, &mut branch_ships] {
            if v.len() > MAX_RUNS {
                v.drain(..v.len() - MAX_RUNS);
            }
        }
        json!({
            "v": 1,
            "start": start,
            "end": now,
            "sessions": out,
            "lock": { "runs": runs, "queued": queued },
            "branch_ships": branch_ships,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::io::Write;

    const A: &str = "11111111-2222-4333-8444-555555555555";
    const B: &str = "22222222-3333-4444-8555-666666666666";
    // 2026-12-01 14:25 America/New_York, 19:25 UTC.
    const NOW: i64 = 1_796_153_100;

    fn folder() -> (tempdir::Dir, std::path::PathBuf) {
        let d = tempdir::Dir::new();
        let h = d.path().join(DIR);
        fs::create_dir_all(&h).unwrap();
        (d, h)
    }

    mod tempdir {
        pub struct Dir(std::path::PathBuf);
        impl Dir {
            pub fn new() -> Self {
                use std::sync::atomic::{AtomicU32, Ordering};
                static N: AtomicU32 = AtomicU32::new(0);
                let nanos = std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map_or(0, |d| d.as_nanos());
                let p = std::env::temp_dir().join(format!(
                    "klepsydra-history-{nanos}-{}",
                    N.fetch_add(1, Ordering::Relaxed)
                ));
                let _ = std::fs::remove_dir_all(&p);
                std::fs::create_dir_all(&p).unwrap();
                Dir(p)
            }
            pub fn path(&self) -> &std::path::Path {
                &self.0
            }
        }
        impl Drop for Dir {
            fn drop(&mut self) {
                let _ = std::fs::remove_dir_all(&self.0);
            }
        }
    }

    fn append(path: &Path, text: &str) {
        let mut f = fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(path)
            .unwrap();
        f.write_all(text.as_bytes()).unwrap();
    }

    fn state(t: i64, sid: &str, s: &str) -> String {
        format!("{{\"v\":1,\"t\":{t},\"sid\":\"{sid}\",\"k\":\"state\",\"s\":\"{s}\"}}\n")
    }

    #[test]
    fn the_apps_who_lines_name_each_session_and_the_newest_wins() {
        let (d, h) = folder();
        let hook = h.join("hook-2026-12-01.jsonl");
        append(&hook, &state(NOW - 7200, A, "working"));
        append(&hook, &state(NOW - 3600, A, "ended"));
        append(&hook, &state(NOW - 600, B, "working"));
        let wall = h.join("wall-2026-12-01.jsonl");
        let who = |t: i64, sid: &str, rest: &str| {
            format!("{{\"v\":1,\"t\":{t},\"sid\":\"{sid}\",\"k\":\"who\",{rest}}}\n")
        };
        append(
            &wall,
            &who(
                NOW - 7200,
                A,
                r#""name":"old","face":"af_heart","pane":true,"orch":false"#,
            ),
        );
        append(
            &wall,
            &who(
                NOW - 7100,
                A,
                r#""name":"Athena shift","face":"bf_emma","engine":"claude","repo":"fleet-briefing","branch":"main","pane":true,"orch":true"#,
            ),
        );
        // Malformed lines are dropped whole: a face outside the cast, a control
        // character in a name, a missing flag, a repo that is not a word.
        append(
            &wall,
            &who(
                NOW - 7000,
                A,
                r#""face":"zz_nobody","pane":true,"orch":true"#,
            ),
        );
        append(
            &wall,
            &who(
                NOW - 7000,
                A,
                r#""name":"a\u0007b","pane":true,"orch":true"#,
            ),
        );
        append(&wall, &who(NOW - 7000, A, r#""name":"no flags""#));
        append(
            &wall,
            &who(NOW - 7000, A, r#""repo":"../etc","pane":true,"orch":true"#),
        );
        // A who line alone opens no river.
        let c = "33333333-4444-4555-8666-777777777777";
        append(
            &wall,
            &who(
                NOW - 500,
                c,
                r#""name":"never ran","pane":true,"orch":false"#,
            ),
        );
        let mut f = Follower::default();
        let v = f.step(d.path(), NOW).unwrap();
        assert_eq!(
            v["sessions"][A]["who"],
            json!({ "name": "Athena shift", "face": "bf_emma", "engine": "claude", "repo": "fleet-briefing", "branch": "main", "pane": true, "orch": true })
        );
        assert!(
            v["sessions"][B].get("who").is_none(),
            "no line, no identity"
        );
        assert!(v["sessions"].get(c).is_none());
        // A newer line, read on the next step, wins.
        append(
            &wall,
            &who(
                NOW - 300,
                A,
                r#""name":"renamed","face":"bf_emma","pane":true,"orch":true"#,
            ),
        );
        let v = f.step(d.path(), NOW + 1).unwrap();
        assert_eq!(v["sessions"][A]["who"]["name"], "renamed");
    }

    #[test]
    fn writers_name_files_by_the_utc_date() {
        // Against GNU date -u +%F at the edges of days, months, leap years and eras.
        for (t, want) in [
            (0, "1970-01-01"),
            (951_782_400, "2000-02-29"),
            (4_107_542_399, "2100-02-28"),
            (1_798_761_599, "2026-12-31"),
            (1_798_761_600, "2027-01-01"),
        ] {
            assert_eq!(utc_day(t).unwrap(), want, "{t}");
        }
        assert_eq!(utc_day(NOW).unwrap(), "2026-12-01");
        // 23:30 in New York on Dec 1 is already Dec 2 in UTC.
        assert_eq!(utc_day(1_796_185_800).unwrap(), "2026-12-02");
    }

    #[test]
    fn a_day_reads_states_tools_ships_and_lock_runs_from_both_writers() {
        let (d, h) = folder();
        let hook = h.join("hook-2026-12-01.jsonl");
        append(&hook, &state(NOW - 600, A, "working"));
        append(&hook, &format!("{{\"v\":1,\"t\":{},\"sid\":\"{A}\",\"k\":\"tool\",\"from\":{},\"note\":\"make\"}}\n", NOW - 300, NOW - 500));
        let commit = |t: i64, e: &str| {
            format!("{{\"v\":1,\"t\":{t},\"sid\":\"{A}\",\"k\":\"ship\",\"e\":\"{e}\",\"sha\":\"0123456789ab\",\"repo\":\"klepsydra\"}}\n")
        };
        append(&hook, &commit(NOW - 200, "commit"));
        // A later git call in the same reflog window finds the commit again.
        append(&hook, &commit(NOW - 200, "commit"));
        append(&hook, &commit(NOW - 190, "push"));
        append(&hook, &state(NOW - 100, A, "needs_you"));
        let lock = h.join("2026-12-01.jsonl");
        append(&lock, &format!("{{\"v\":1,\"t\":{},\"k\":\"lock\",\"e\":\"queued\",\"id\":\"9.{}\",\"sid\":\"{A}\"}}\n", NOW - 590, NOW - 590));
        append(&lock, &format!("{{\"v\":1,\"t\":{},\"k\":\"lock\",\"e\":\"ran\",\"id\":\"9.{}\",\"sid\":\"{A}\",\"wait\":{},\"hold\":{},\"slot\":2,\"peak_mib\":900,\"rc\":0,\"waited_for\":\"slots\",\"target\":\"secret-repo: make\"}}\n", NOW - 300, NOW - 590, NOW - 590, NOW - 500));
        append(&lock, &format!("{{\"v\":1,\"t\":{},\"k\":\"lock\",\"e\":\"queued\",\"id\":\"7.{}\",\"sid\":\"\"}}\n", NOW - 60, NOW - 60));
        let ci = h.join("ci-2026-12-01.jsonl");
        let moved = |t: i64, e: &str| {
            format!("{{\"v\":1,\"t\":{t},\"k\":\"ship\",\"e\":\"{e}\",\"repo\":\"klepsydra\",\"branch\":\"feat/x-1\",\"pr\":9}}\n")
        };
        append(&ci, &moved(NOW - 180, "pr_open"));
        // A pass that failed part way may log a PR's opening twice.
        append(&ci, &moved(NOW - 170, "pr_open"));
        append(&ci, &moved(NOW - 160, "ci_red"));
        append(&ci, &moved(NOW - 150, "ci_red"));
        // Unknown kinds and session-less commits are not branch ships.
        append(&ci, &format!("{{\"v\":1,\"t\":{},\"k\":\"ship\",\"e\":\"commit\",\"repo\":\"klepsydra\",\"branch\":\"feat/x-1\"}}\n", NOW - 140));
        let v = Follower::default().step(d.path(), NOW).unwrap();
        assert_eq!(v["start"], NOW - WINDOW_S);
        assert_eq!(
            v["branch_ships"],
            json!([
                [NOW - 180, "pr_open", "klepsydra", "feat/x-1", 9],
                [NOW - 160, "ci_red", "klepsydra", "feat/x-1", 9],
                [NOW - 150, "ci_red", "klepsydra", "feat/x-1", 9]
            ])
        );
        let a = &v["sessions"][A];
        assert_eq!(
            a["states"],
            json!([[NOW - 600, "working"], [NOW - 100, "needs_you"]])
        );
        assert_eq!(a["tools"], json!([[NOW - 500, NOW - 300, "make"]]));
        assert_eq!(
            a["ships"],
            json!([
                [NOW - 200, "commit", "0123456789ab", "klepsydra"],
                [NOW - 190, "push", "0123456789ab", "klepsydra"]
            ])
        );
        assert_eq!(
            v["lock"]["runs"],
            json!([[A, NOW - 590, NOW - 500, NOW - 300, 2]])
        );
        assert_eq!(v["lock"]["queued"], json!([["", NOW - 60]]));
        // A queued run that leaves without running is not queued any more.
        append(&lock, &format!("{{\"v\":1,\"t\":{},\"k\":\"lock\",\"e\":\"left\",\"id\":\"7.{}\",\"sid\":\"\",\"wait\":{},\"rc\":75,\"waited_for\":\"slots\"}}\n", NOW - 10, NOW - 60, NOW - 60));
        let v = Follower::default().step(d.path(), NOW).unwrap();
        assert_eq!(v["lock"]["queued"], json!([]));
        // A run's target (it may name a private repo) never reaches the view.
        assert!(!v.to_string().contains("secret-repo"));
    }

    #[test]
    fn only_the_lines_written_since_are_read_and_a_quiet_step_says_nothing() {
        let (d, h) = folder();
        let hook = h.join("hook-2026-12-01.jsonl");
        append(&hook, &state(NOW - 600, A, "working"));
        let mut f = Follower::default();
        assert!(f.step(d.path(), NOW).is_some());
        assert_eq!(f.step(d.path(), NOW + 5), None, "nothing new, nothing sent");
        // Half a line: held until its newline arrives.
        let line = state(NOW - 10, A, "done");
        append(&hook, &line[..20]);
        assert_eq!(f.step(d.path(), NOW + 6), None);
        append(&hook, &line[20..]);
        let v = f.step(d.path(), NOW + 7).unwrap();
        assert_eq!(
            v["sessions"][A]["states"],
            json!([[NOW - 600, "working"], [NOW - 10, "done"]])
        );
        assert_eq!(
            f.files["hook-2026-12-01.jsonl"].pos,
            fs::metadata(&hook).unwrap().len()
        );
    }

    #[test]
    fn a_file_that_shrank_is_read_again_from_its_start() {
        let (d, h) = folder();
        let hook = h.join("hook-2026-12-01.jsonl");
        append(&hook, &state(NOW - 600, A, "working"));
        append(&hook, &state(NOW - 500, A, "done"));
        let mut f = Follower::default();
        f.step(d.path(), NOW).unwrap();
        fs::write(&hook, state(NOW - 50, B, "working")).unwrap();
        let v = f.step(d.path(), NOW + 1).unwrap();
        let keys: Vec<&String> = v["sessions"].as_object().unwrap().keys().collect();
        assert_eq!(keys, vec![&B.to_string()]);
    }

    #[test]
    fn the_window_opens_with_the_state_held_at_its_start() {
        let (d, h) = folder();
        let y = h.join("hook-2026-11-30.jsonl");
        append(&y, &state(NOW - WINDOW_S - 900, A, "working"));
        append(&y, &state(NOW - WINDOW_S - 300, A, "done"));
        append(&y, &state(NOW - WINDOW_S - 800, B, "ended"));
        let v = Follower::default().step(d.path(), NOW).unwrap();
        assert_eq!(
            v["sessions"][A]["states"],
            json!([[NOW - WINDOW_S, "done"]])
        );
        assert!(
            v["sessions"].get(B).is_none(),
            "ended before the window: not in it"
        );
    }

    #[test]
    fn bad_lines_are_skipped_and_good_ones_kept() {
        let (d, h) = folder();
        let hook = h.join("hook-2026-12-01.jsonl");
        let lines = [
            "not json".to_string(),
            format!("{{\"v\":2,\"t\":{NOW},\"sid\":\"{A}\",\"k\":\"state\",\"s\":\"working\"}}"),
            format!("{{\"v\":1,\"t\":{NOW},\"sid\":\"../x\",\"k\":\"state\",\"s\":\"working\"}}"),
            format!("{{\"v\":1,\"t\":{NOW},\"sid\":\"{A}\",\"k\":\"state\",\"s\":\"<script>\"}}"),
            format!("{{\"v\":1,\"t\":{NOW},\"sid\":\"{A}\",\"k\":\"tool\",\"from\":{},\"note\":\"rm -rf /home/aj/secret\"}}", NOW - 200),
            format!("{{\"v\":1,\"t\":{NOW},\"sid\":\"{A}\",\"k\":\"ship\",\"e\":\"deploy\"}}"),
            format!("{{\"v\":1,\"t\":{},\"sid\":\"{A}\",\"k\":\"state\",\"s\":\"working\"}}", NOW - 5),
        ];
        append(&hook, &(lines.join("\n") + "\n"));
        let v = Follower::default().step(d.path(), NOW).unwrap();
        assert_eq!(
            v["sessions"][A],
            json!({"states": [[NOW - 5, "working"]], "tools": [], "ships": []})
        );
    }

    #[test]
    fn a_linked_history_folder_or_file_is_not_followed() {
        #[cfg(unix)]
        {
            let d = tempdir::Dir::new();
            let elsewhere = tempdir::Dir::new();
            append(
                &elsewhere.path().join("hook-2026-12-01.jsonl"),
                &state(NOW - 5, A, "working"),
            );
            std::os::unix::fs::symlink(elsewhere.path(), d.path().join(DIR)).unwrap();
            let v = Follower::default().step(d.path(), NOW).unwrap();
            assert_eq!(v["sessions"], json!({}));
            let (d2, h2) = folder();
            std::os::unix::fs::symlink(
                elsewhere.path().join("hook-2026-12-01.jsonl"),
                h2.join("hook-2026-12-01.jsonl"),
            )
            .unwrap();
            let v = Follower::default().step(d2.path(), NOW).unwrap();
            assert_eq!(v["sessions"], json!({}));
        }
    }

    #[test]
    fn a_huge_file_is_read_from_its_tail_on_a_whole_line() {
        let (d, h) = folder();
        let hook = h.join("hook-2026-12-01.jsonl");
        let filler = state(NOW - 3000, B, "working");
        let mut text = String::new();
        while (text.len() as u64) < MAX_FILE_BYTES + 4096 {
            text.push_str(&filler);
        }
        text.push_str(&state(NOW - 5, A, "working"));
        fs::write(&hook, text).unwrap();
        let v = Follower::default().step(d.path(), NOW).unwrap();
        assert_eq!(v["sessions"][A]["states"], json!([[NOW - 5, "working"]]));
    }
}
