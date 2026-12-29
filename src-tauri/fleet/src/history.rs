//! The fleet's day, as the wall's water clock reads it: the day logs in the
//! data folder's `history/` (one JSON object per line), cut to the last 24
//! hours. The fleet hook writes `hook-<UTC date>.jsonl`: each session's state
//! changes, long tool calls, commits and pushes (the resume service adds agy's
//! state changes there, under the same fleet lock). `fleet/heavy.sh`
//! writes `<UTC date>.jsonl`: each heavy-lock run once it ends, a queued line
//! when it had to wait, a took line when it has its slot, and a left line when
//! a queued run gave up. `fleet/ci_watch.py`
//! writes `ci-<UTC date>.jsonl`: each red run it routes and each PR opened or
//! merged, by repo and branch (from GitHub's own record). `fleet/headless.sh`
//! writes there too: each headless job's start, its known spend between runs
//! and its end (the API config folders run no hooks, so no state lines). Files are read from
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
/// The most slots one took line may name (heavy.sh sizes the pool at 4 by default).
const MAX_SLOTS: usize = 64;
/// Unchanged files still rebuild the view this often, so old lines fall off.
const REBUILD_S: i64 = 600;
/// Caps on what one view carries.
const MAX_SESSIONS: usize = 400;
const MAX_PER_SESSION: usize = 4000;
const MAX_RUNS: usize = 4000;
/// A headless job's wall-clock limit when its start line names none (headless.sh's default).
const JOB_LIMIT_S: i64 = 6 * 3600;
/// Past its limit by this much with no end line, a job died without its record.
const JOB_GRACE_S: i64 = 600;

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
        /// Its writer adds a took line when the run has its slot; an older one does not.
        tells: bool,
    },
    Ran {
        t: i64,
        id: String,
        sid: String,
        wait: i64,
        hold: i64,
        /// Every slot it kept.
        slots: Vec<u64>,
        /// Written by a heavy.sh that writes took lines too.
        tells: bool,
    },
    /// A run that has its slots and has not ended yet (heavy.sh's "took").
    Took {
        t: i64,
        id: String,
        sid: String,
        wait: i64,
        slots: Vec<u64>,
        /// The pool's size, as the run saw it.
        of: u64,
        /// When its time limit ends it: past this, it died without a word.
        until: Option<i64>,
    },
    /// A queued run that left the line without running (heavy.sh's "left").
    Left { t: i64, id: String },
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
    /// A headless job's line (headless.sh), keyed by its name, used once.
    Job {
        t: i64,
        name: String,
        sid: String,
        ev: JobEv,
    },
}

/// What a headless job's line says.
#[derive(Clone, Debug, PartialEq)]
enum JobEv {
    Start {
        repo: Option<String>,
        branch: Option<String>,
        model: Option<String>,
        limit: i64,
    },
    /// The session's whole spend so far, in micro-dollars.
    Spend(u64),
    End {
        start: i64,
        result: String,
        micros: Option<u64>,
        /// The cost is a floor: a resume ended with no result (headless.sh's cost_partial).
        partial: bool,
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
            | Rec::Took { t, .. }
            | Rec::Left { t, .. }
            | Rec::Who { t, .. }
            | Rec::BranchShip { t, .. }
            | Rec::Job { t, .. } => *t,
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

fn slot_no(v: &Value) -> Option<u64> {
    v.as_u64().filter(|k| (1..=MAX_SLOTS as u64).contains(k))
}

/// The slots a line names, in order; None unless it names some, each a slot.
fn slot_list(v: &Value) -> Option<Vec<u64>> {
    let a = v
        .as_array()
        .filter(|a| (1..=MAX_SLOTS).contains(&a.len()))?;
    let mut slots: Vec<u64> = a.iter().map(slot_no).collect::<Option<_>>()?;
    slots.sort_unstable();
    Some(slots)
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
                    tells: v["next"] == "took",
                }),
                "ran" => {
                    let wait = v["wait"].as_i64().filter(|w| *w > 0 && *w <= t)?;
                    let hold = v["hold"].as_i64().filter(|h| *h >= wait && *h <= t)?;
                    let slots = slot_list(&v["slots"]);
                    Some(Rec::Ran {
                        t,
                        id: id.into(),
                        sid: sid.into(),
                        wait,
                        hold,
                        tells: slots.is_some(),
                        slots: slots.unwrap_or_else(|| vec![slot_no(&v["slot"]).unwrap_or(1)]),
                    })
                }
                "took" => Some(Rec::Took {
                    t,
                    id: id.into(),
                    sid: sid.into(),
                    wait: v["wait"].as_i64().filter(|w| *w > 0 && *w <= t)?,
                    slots: slot_list(&v["slots"])?,
                    of: slot_no(&v["of"])?,
                    until: v["until"].as_i64(),
                }),
                _ => None,
            }
        }
        "headless" => {
            let name = v["name"].as_str().filter(|n| word(n, 64, "._-"))?;
            let opt = |k: &str, max: usize, extra: &str| {
                v[k].as_str()
                    .filter(|x| word(x, max, extra))
                    .map(String::from)
            };
            let ev = match v["e"].as_str()? {
                "start" => JobEv::Start {
                    repo: opt("repo", 100, "._-"),
                    branch: opt("branch", 200, "._-/+"),
                    model: opt("model", 64, "._-"),
                    limit: v["limit"]
                        .as_i64()
                        .filter(|l| *l > 0 && *l < 10_000_000)
                        .unwrap_or(JOB_LIMIT_S),
                },
                "spend" => JobEv::Spend(micros(&v["usd"])?),
                "end" => JobEv::End {
                    start: v["start"].as_i64().filter(|s| *s > 0 && *s <= t)?,
                    result: v["result"]
                        .as_str()
                        .filter(|r| word(r, 40, "-_ "))
                        .unwrap_or("unknown")
                        .into(),
                    micros: micros(&v["usd"]),
                    partial: v["partial"].as_bool().unwrap_or(false),
                },
                _ => return None,
            };
            Some(Rec::Job {
                t,
                name: name.into(),
                sid: if sid_ok { sid.into() } else { String::new() },
                ev,
            })
        }
        _ => None,
    }
}

/// Dollars as whole micro-dollars: a finite amount from 0 up to a million.
fn micros(v: &Value) -> Option<u64> {
    let usd = v
        .as_f64()
        .filter(|u| u.is_finite() && (0.0..1e6).contains(u))?;
    // In range, so the cast neither wraps nor saturates.
    #[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss)]
    Some((usd * 1e6).round() as u64)
}

/// One headless job as the view builds it.
struct Job<'a> {
    sid: &'a str,
    start: i64,
    started: bool,
    end: Option<i64>,
    result: Option<&'a str>,
    micros: Option<u64>,
    repo: Option<&'a str>,
    branch: Option<&'a str>,
    model: Option<&'a str>,
    limit: i64,
    partial: bool,
}

impl Job<'_> {
    /// A job first seen at `t`, with nothing known of it yet.
    fn at(t: i64) -> Self {
        Job {
            sid: "",
            start: t,
            started: false,
            end: None,
            result: None,
            micros: None,
            repo: None,
            branch: None,
            model: None,
            limit: JOB_LIMIT_S,
            partial: false,
        }
    }
}

/// Each headless job the window reaches, oldest start first: `running`, `ended`
/// (with its result), or `unknown` once it is past its limit with no end line
/// (its runner died without its record), shown up to that limit.
fn jobs_view<'a>(
    jobs: impl Iterator<Item = (&'a str, Job<'a>)>,
    start: i64,
    now: i64,
) -> Vec<Value> {
    let mut out: Vec<(i64, Value)> = Vec::new();
    for (name, j) in jobs {
        let lost = j.end.is_none() && now > j.start + j.limit + JOB_GRACE_S;
        // A job with no end yet (running, or lost past its limit) has only a floor.
        let (micros, partial) = match j.end {
            Some(_) => (j.micros, j.partial),
            None => end_cost(j.micros, None, false),
        };
        let (end, state) = match j.end {
            Some(e) => (Some(e), "ended"),
            None if lost => (Some((j.start + j.limit).min(now)), "unknown"),
            None => (None, "running"),
        };
        if end.is_some_and(|e| e < start) || j.start > now {
            continue;
        }
        out.push((
            j.start,
            json!({
                "name": name,
                "sid": j.sid,
                "start": j.start.max(start),
                "end": end,
                "state": state,
                "result": j.result,
                "usd_micros": micros,
                "usd_partial": partial,
                "repo": j.repo,
                "branch": j.branch,
                "model": j.model,
            }),
        ));
    }
    out.sort_by_key(|(s, _)| *s);
    let skip = out.len().saturating_sub(MAX_RUNS);
    out.into_iter().skip(skip).map(|(_, v)| v).collect()
}

/// A job's cost at its end, and whether it is only a floor: exact only when
/// the end line gives a cost, does not call it partial, and it is at least
/// what every spend line before it said (`spent`, their most). Otherwise the
/// most known stands as a floor (`$x+`), which the telemetry ledger may raise.
fn end_cost(spent: Option<u64>, end: Option<u64>, partial: bool) -> (Option<u64>, bool) {
    match (spent, end) {
        (Some(s), Some(e)) => (Some(s.max(e)), partial || s > e),
        (None, Some(e)) => (Some(e), partial),
        (s, None) => (s, true),
    }
}

/// Whether the telemetry ledger may raise a job's spend: whenever it is not
/// exact (unknown, or only a floor: running, lost, or an end that said less),
/// whatever its state, so the figure the wall showed never drops.
fn ledger_may_raise(j: &Value) -> bool {
    j["usd_micros"].is_null() || j["usd_partial"] == true
}

/// The session ids and starts of the view's jobs whose spend the telemetry
/// ledger may raise (`ledger_may_raise`).
pub fn spend_sessions(view: &Value) -> Vec<(String, i64)> {
    view["headless"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|j| ledger_may_raise(j))
        .filter_map(|j| {
            let sid = j["sid"].as_str().filter(|s| !s.is_empty())?;
            Some((sid.to_string(), j["start"].as_i64()?))
        })
        .collect()
}

/// The live spend of each job the ledger may raise (`sids`, from `spend_sessions`): what
/// `read` gives for its session and start, or the most `seen` held for it
/// before, whichever is more, so a reading the ledger can no longer give (a
/// job that crossed midnight) never lowers what the wall showed.
pub fn live_spend(
    sids: Vec<(String, i64)>,
    seen: &[(String, Option<u64>)],
    read: impl Fn(&str, i64) -> Option<u64>,
) -> Vec<(String, Option<u64>)> {
    sids.into_iter()
        .map(|(sid, at)| {
            let before = seen.iter().find(|(s, _)| *s == sid).and_then(|(_, m)| *m);
            let now = read(&sid, at);
            let m = match (now, before) {
                (Some(a), Some(b)) => Some(a.max(b)),
                (a, b) => a.or(b),
            };
            (sid, m)
        })
        .collect()
}

/// The live spend of the view's jobs the ledger may raise (`spend_sessions`),
/// from a ledger whose day `covers` a start and gives a session's `cost`:
/// a job that started on an earlier day has part of its cost in another
/// file, so only the most seen before stands for it (`live_spend`).
pub fn ledger_spend(
    view: &Value,
    seen: &[(String, Option<u64>)],
    covers: impl Fn(i64) -> bool,
    cost: impl Fn(&str) -> Option<u64>,
) -> Vec<(String, Option<u64>)> {
    live_spend(spend_sessions(view), seen, |s, at| {
        covers(at).then(|| cost(s)).flatten()
    })
}

/// `v` with the spend of each job the ledger may raise (`ledger_may_raise`) raised to what `spent` reads
/// for its session (the app's telemetry ledger, which a job's export reaches
/// every minute), when that is more than its last known spend.
pub fn with_live_spend(mut v: Value, spent: impl Fn(&str) -> Option<u64>) -> Value {
    if let Some(jobs) = v.get_mut("headless").and_then(Value::as_array_mut) {
        for j in jobs {
            if !ledger_may_raise(j) {
                continue;
            }
            let Some(live) = j["sid"].as_str().filter(|s| !s.is_empty()).and_then(&spent) else {
                continue;
            };
            if j["usd_micros"].as_u64().is_none_or(|known| live > known) {
                j["usd_micros"] = live.into();
            }
        }
    }
    v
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
        "face" => known(&crate::faces::CAST, v).is_some(),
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
    /// The first time limit of a run ahead of `built_at`.
    held_until: Option<i64>,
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
        let expired = self.held_until.is_some_and(|u| now > u);
        if !dirty && !expired && self.view.is_some() && now - self.built_at < REBUILD_S {
            return None;
        }
        self.built_at = now;
        let view = self.build(now);
        self.held_until = self.next_limit(now);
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

    /// When the first time limit still ahead of `now` passes: a run it ends
    /// without a line of its own leaves the view then.
    fn next_limit(&self, now: i64) -> Option<i64> {
        self.files
            .values()
            .flat_map(|r| r.recs.iter())
            .filter_map(|r| match r {
                Rec::Took { until, .. } => until.filter(|u| *u >= now),
                _ => None,
            })
            .min()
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
        // The runs that hold slots now, and the pool's size as the last run to
        // take one saw it.
        let mut held: Vec<&Rec> = Vec::new();
        let mut size: Option<u64> = None;
        let mut branch_ships = Vec::new();
        // The hook may log one commit or push again on a later git call in
        // the same reflog window: each (session, kind, commit) counts once.
        let mut shipped: HashSet<(&str, &str, &str)> = HashSet::new();
        // A PR opens and merges once; a red run may recur on one PR.
        let mut moved: HashSet<(&str, &str, u64)> = HashSet::new();
        let mut whos: HashMap<&str, &Map<String, Value>> = HashMap::new();
        // Each job in the order its first line came, and the open (not yet
        // ended) job of each name.
        let mut jobs: Vec<(&str, Job)> = Vec::new();
        let mut open: HashMap<&str, usize> = HashMap::new();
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
                Rec::Job { t, name, sid, ev } => {
                    // Every start opens a job of its own; a spend or an end
                    // goes to the name's open job (a name is used again once
                    // its folder is removed, whether its job ended or died),
                    // else opens one whose start line was not read.
                    let open_one =
                        matches!(ev, JobEv::Start { .. }) || !open.contains_key(name.as_str());
                    if open_one {
                        open.insert(name.as_str(), jobs.len());
                        jobs.push((name.as_str(), Job::at(*t)));
                    }
                    let j = &mut jobs[open[name.as_str()]].1;
                    if !sid.is_empty() {
                        j.sid = sid;
                    }
                    match ev {
                        JobEv::Start {
                            repo,
                            branch,
                            model,
                            limit,
                        } => {
                            j.start = *t;
                            j.started = true;
                            j.repo = repo.as_deref();
                            j.branch = branch.as_deref();
                            j.model = model.as_deref();
                            j.limit = *limit;
                        }
                        // The session's spend only grows.
                        JobEv::Spend(m) => j.micros = Some(j.micros.map_or(*m, |k| k.max(*m))),
                        JobEv::End {
                            start: s,
                            result,
                            micros: m,
                            partial,
                        } => {
                            if !j.started {
                                j.start = *s;
                            }
                            j.end = Some(*t);
                            j.result = Some(result);
                            (j.micros, j.partial) = end_cost(j.micros, *m, *partial);
                            open.remove(name.as_str());
                        }
                    }
                }
                Rec::Ran {
                    t,
                    id,
                    sid,
                    wait,
                    hold,
                    slots,
                    ..
                } => {
                    ran.insert(id);
                    // Its own hold is over, and so is one its slot had before it.
                    held.retain(|h| {
                        !matches!(h, Rec::Took { id: i, t: took, slots: s, .. }
                            if i == id || (took < hold && s.iter().any(|k| slots.contains(k))))
                    });
                    if *t >= start {
                        runs.push(json!([
                            sid,
                            (*wait).max(start),
                            (*hold).max(start),
                            t,
                            slots
                        ]));
                    }
                }
                Rec::Took {
                    id,
                    slots,
                    of,
                    until,
                    ..
                } => {
                    // Its end may sort first: both within one second.
                    let running = ran.insert(id);
                    size = Some(*of);
                    // A slot has one holder: whoever had it before is gone.
                    held.retain(
                        |h| !matches!(h, Rec::Took { slots: s, .. } if s.iter().any(|k| slots.contains(k))),
                    );
                    if running && until.is_none_or(|u| u >= now) {
                        held.push(r);
                    }
                }
                _ => {}
            }
        }
        // Two runs may size the pool apart (each by its own memory cap).
        for h in &held {
            if let Rec::Took { of, .. } = h {
                size = size.max(Some(*of));
            }
        }
        let held: Vec<Value> = held
            .iter()
            .filter_map(|h| match h {
                Rec::Took {
                    t,
                    sid,
                    wait,
                    slots,
                    ..
                } => Some(json!([sid, (*wait).max(start), (*t).max(start), slots])),
                _ => None,
            })
            .collect();
        // Whether the log tells of every run in progress. An older heavy.sh, as
        // a worktree not yet rebased still runs, writes of a run only at its
        // end: while the window holds a line of one, silence says nothing.
        let live = !all.iter().any(|r| {
            matches!(r, Rec::Ran { t, tells: false, .. } | Rec::Queued { t, tells: false, .. } if *t >= start)
        });
        for r in &all {
            if let Rec::Queued { t, id, sid, .. } = r {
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
            "lock": { "runs": runs, "queued": queued, "held": held, "size": size, "live": live },
            "branch_ships": branch_ships,
            "headless": jobs_view(jobs.into_iter(), start, now),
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
    const C: &str = "33333333-4444-4555-8666-777777777777";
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
            json!([[A, NOW - 590, NOW - 500, NOW - 300, [2]]])
        );
        assert_eq!(v["lock"]["queued"], json!([["", NOW - 60]]));
        // A queued run that leaves without running is not queued any more.
        append(&lock, &format!("{{\"v\":1,\"t\":{},\"k\":\"lock\",\"e\":\"left\",\"id\":\"7.{}\",\"sid\":\"\",\"wait\":{},\"rc\":75,\"waited_for\":\"slots\"}}\n", NOW - 10, NOW - 60, NOW - 60));
        let v = Follower::default().step(d.path(), NOW).unwrap();
        assert_eq!(v["lock"]["queued"], json!([]));
        // A run's target (it may name a private repo) never reaches the view.
        assert!(!v.to_string().contains("secret-repo"));
    }

    /// The lock's log of 2026-12-22, recorded from a day's work (ids and
    /// sessions renumbered, targets left out), as it stood at `at`; `took` adds
    /// the line heavy.sh now writes as each run takes its slot.
    fn recorded_lock(at: i64, took: bool) -> Value {
        const LOG: &str = include_str!("../tests/fixtures/history/lock-2026-12-22.jsonl");
        let (d, h) = folder();
        let mut lines: Vec<(i64, String)> = Vec::new();
        for l in LOG.lines() {
            let mut v: Value = serde_json::from_str(l).unwrap();
            if took && v["e"] == "queued" {
                v["next"] = json!("took");
            }
            if took && v["e"] == "ran" {
                v["slots"] = json!([v["slot"]]);
            }
            lines.push((v["t"].as_i64().unwrap(), v.to_string()));
            if took && v["e"] == "ran" {
                let hold = v["hold"].as_i64().unwrap();
                lines.push((hold, json!({ "v": 1, "t": hold, "k": "lock", "e": "took", "id": v["id"], "sid": v["sid"],
                    "wait": v["wait"], "slots": [v["slot"]], "of": 2, "until": hold + 3630 }).to_string()));
            }
        }
        lines.sort_by_key(|(t, _)| *t);
        let log = h.join("2026-12-22.jsonl");
        for (_, l) in lines.iter().filter(|(t, _)| *t <= at) {
            append(&log, &format!("{l}\n"));
        }
        Follower::default().step(d.path(), at).unwrap()["lock"].clone()
    }

    // 2026-12-22 12:34 America/New_York, when the wall said "Free, 2 queued now".
    const AT_1234: i64 = 1_797_960_840;

    #[test]
    fn a_run_in_progress_holds_its_slot_in_the_recorded_day() {
        let sid = "00000002-0000-4000-8000-000000000002";
        let lock = recorded_lock(AT_1234, true);
        assert_eq!(
            lock["held"],
            json!([
                [sid, 1_797_960_344, 1_797_960_634, [2]],
                [sid, 1_797_960_776, 1_797_960_777, [1]]
            ])
        );
        assert_eq!(
            lock["queued"],
            json!([[sid, 1_797_960_776]]),
            "a run that took its slot is no longer queued"
        );
        assert_eq!((&lock["size"], &lock["live"]), (&json!(2), &json!(true)));
        // The wall's test reads this same view.
        let golden: Value = serde_json::from_str(include_str!(
            "../tests/fixtures/history/lock-1234.view.json"
        ))
        .unwrap();
        assert_eq!(lock, golden["took"]);
        // At every second of it, exactly the runs the finished log says held a slot then.
        let done = recorded_lock(1_797_960_972, true)["runs"].clone();
        for at in (1_797_959_700..1_797_960_936).step_by(19) {
            let held = recorded_lock(at, true)["held"].as_array().unwrap().len();
            let want = done
                .as_array()
                .unwrap()
                .iter()
                .filter(|r| r[2].as_i64().unwrap() <= at && at < r[3].as_i64().unwrap())
                .count();
            assert_eq!(held, want, "at {at}");
        }
    }

    #[test]
    fn a_log_that_tells_of_a_run_only_at_its_end_says_so() {
        let lock = recorded_lock(AT_1234, false);
        assert_eq!(lock["live"], false);
        assert_eq!(lock["held"], json!([]));
        assert_eq!(lock["size"], Value::Null);
        assert_eq!(lock["queued"].as_array().unwrap().len(), 2);
        let golden: Value = serde_json::from_str(include_str!(
            "../tests/fixtures/history/lock-1234.view.json"
        ))
        .unwrap();
        assert_eq!(lock, golden["ends_only"]);
    }

    /// A worktree not yet rebased still runs an older heavy.sh beside the new one.
    #[test]
    fn one_older_writer_in_the_window_and_the_lock_is_not_known() {
        let line = |t: i64, e: &str, id: &str, rest: &str| {
            format!("{{\"v\":1,\"t\":{t},\"k\":\"lock\",\"e\":\"{e}\",\"id\":\"{id}\",\"sid\":\"\"{rest}}}\n")
        };
        let new = [
            line(NOW - 5000, "queued", "1.1", ",\"next\":\"took\""),
            line(
                NOW - 4990,
                "took",
                "1.1",
                &format!(",\"wait\":{},\"slots\":[2,1],\"of\":2", NOW - 5000),
            ),
            line(
                NOW - 4900,
                "ran",
                "1.1",
                &format!(
                    ",\"wait\":{},\"hold\":{},\"slot\":2,\"slots\":[2,1]",
                    NOW - 5000,
                    NOW - 4990
                ),
            ),
        ]
        .concat();
        let lock = |more: &str| {
            let (d, h) = folder();
            append(&h.join("2026-12-01.jsonl"), &format!("{new}{more}"));
            Follower::default().step(d.path(), NOW).unwrap()["lock"].clone()
        };
        let quiet = lock("");
        assert_eq!((&quiet["live"], &quiet["held"]), (&json!(true), &json!([])));
        assert_eq!(
            quiet["runs"],
            json!([["", NOW - 5000, NOW - 4990, NOW - 4900, [1, 2]]]),
            "every slot it kept"
        );
        let ran = |t: i64| {
            line(
                t,
                "ran",
                "2.1",
                &format!(",\"wait\":{0},\"hold\":{0},\"slot\":1", t - 60),
            )
        };
        assert_eq!(lock(&line(NOW - 700, "queued", "2.1", ""))["live"], false);
        assert_eq!(lock(&ran(NOW - 700))["live"], false);
        assert_eq!(
            lock(&ran(NOW - WINDOW_S - 1))["live"],
            true,
            "an older writer's last line is a day old"
        );
    }

    #[test]
    fn a_run_that_died_without_a_word_gives_its_slot_back() {
        let took = |t: i64, id: &str, slots: &str, until: &str| {
            format!("{{\"v\":1,\"t\":{t},\"k\":\"lock\",\"e\":\"took\",\"id\":\"{id}\",\"sid\":\"\",\"wait\":{t},\"slots\":{slots},\"of\":2{until}}}\n")
        };
        let lock = |lines: &[String]| {
            let (d, h) = folder();
            append(&h.join("2026-12-01.jsonl"), &lines.concat());
            Follower::default().step(d.path(), NOW).unwrap()["lock"].clone()
        };
        let until = |u: i64| format!(",\"until\":{u}");
        let held = |lines: &[String]| lock(lines)["held"].as_array().unwrap().len();
        // Its time limit: in it, it holds; past it, or with none named, as said.
        assert_eq!(held(&[took(NOW - 100, "1.1", "[1]", &until(NOW))]), 1);
        assert_eq!(held(&[took(NOW - 100, "1.1", "[1]", &until(NOW - 1))]), 0);
        assert_eq!(held(&[took(NOW - 100, "1.1", "[1]", "")]), 1);
        // The next run in any of its slots.
        let next = |slots: &str| {
            held(&[
                took(NOW - 100, "1.1", "[1,2]", ""),
                took(NOW - 50, "2.1", slots, ""),
            ])
        };
        assert_eq!((next("[2]"), next("[3]")), (1, 2));
        // Or one too short to say it took the slot, or by an older writer: only
        // its end is logged. A run that had the slot before frees nothing.
        let ended = |hold: i64, slot: u64| {
            held(&[
                took(NOW - 100, "1.1", "[2]", ""),
                format!("{{\"v\":1,\"t\":{},\"k\":\"lock\",\"e\":\"ran\",\"id\":\"2.1\",\"sid\":\"\",\"wait\":{hold},\"hold\":{hold},\"slot\":{slot}}}\n", NOW - 50),
            ])
        };
        assert_eq!(
            (ended(NOW - 60, 2), ended(NOW - 60, 1), ended(NOW - 100, 2)),
            (0, 1, 1)
        );
        // A line that names no slot, or an impossible one, is no run.
        for bad in ["[]", "[0]", "[65]", "\"1\"", "[1,\"x\"]"] {
            assert_eq!(held(&[took(NOW - 100, "1.1", bad, "")]), 0, "{bad}");
        }
        // It leaves when its limit passes, though no line is written then.
        let (d, h) = folder();
        append(
            &h.join("2026-12-01.jsonl"),
            &took(NOW - 100, "1.1", "[2,1]", &until(NOW + 20)),
        );
        let mut f = Follower::default();
        assert_eq!(
            f.step(d.path(), NOW).unwrap()["lock"]["held"],
            json!([["", NOW - 100, NOW - 100, [1, 2]]])
        );
        assert_eq!(f.step(d.path(), NOW + 20), None);
        assert_eq!(
            f.step(d.path(), NOW + 21).unwrap()["lock"]["held"],
            json!([])
        );
        // A quiet log is known to be quiet; the size stays the last run's.
        let (d, h) = folder();
        append(
            &h.join("hook-2026-12-01.jsonl"),
            &state(NOW - 5, A, "working"),
        );
        let quiet = Follower::default().step(d.path(), NOW).unwrap()["lock"].clone();
        assert_eq!(
            (&quiet["live"], &quiet["size"]),
            (&json!(true), &Value::Null)
        );
        assert_eq!(
            lock(&[took(NOW - 100, "1.1", "[1]", &until(NOW - 1))])["size"],
            2
        );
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

    /// headless.sh's lines (#784), for job `name` of session `sid`.
    fn job(t: i64, name: &str, sid: &str, rest: &str) -> String {
        format!("{{\"v\":1,\"t\":{t},\"k\":\"headless\",\"name\":\"{name}\",\"sid\":\"{sid}\",{rest}}}\n")
    }

    // The 12-20 jobs, from the real ledger (headless/ledger.jsonl) and job.json.
    const R895: &str = "c32b0987-9808-4cc2-a46d-7b0e65e0b8ad";
    const F895: &str = "5b94ba81-7740-451b-b580-ffb32c58b4ea";
    const R895_START: i64 = 1_797_768_085; // 2026-12-20T12:01:25Z
    const R895_END: i64 = 1_797_773_342; // 13:29:02Z
    const F895_START: i64 = 1_797_775_357; // 14:02:37Z
    const F895_END: i64 = 1_797_777_880; // 14:44:40Z
    const AT_1028: i64 = 1_797_780_480; // 15:28Z, 10:28 in New York: the issue's screenshot

    fn day_1220() -> (tempdir::Dir, std::path::PathBuf) {
        let (d, h) = folder();
        let f = h.join("2026-12-20.jsonl");
        let start = |t, n, sid| {
            job(t, n, sid, "\"e\":\"start\",\"repo\":\"klepsydra\",\"branch\":\"headless-x\",\"model\":\"claude-opus-5-5\",\"budget\":10,\"limit\":21600")
        };
        append(&f, &start(R895_START, "review-agy-895", R895));
        append(&f, &job(R895_END, "review-agy-895", R895, &format!("\"e\":\"end\",\"start\":{R895_START},\"result\":\"success\",\"exit\":0,\"usd\":6.2884032")));
        append(&f, &start(F895_START, "finish-895", F895));
        append(&f, &job(F895_END, "finish-895", F895, &format!("\"e\":\"end\",\"start\":{F895_START},\"result\":\"success\",\"exit\":0,\"usd\":3.1996984000000013")));
        (d, h)
    }

    #[test]
    fn the_12_20_api_jobs_are_in_the_day_with_their_spend() {
        let (d, _h) = day_1220();
        let v = Follower::default().step(d.path(), AT_1028).unwrap();
        assert_eq!(
            v["headless"],
            json!([
                {"name": "review-agy-895", "sid": R895, "start": R895_START, "end": R895_END, "state": "ended", "result": "success",
                 "usd_micros": 6_288_403, "usd_partial": false, "repo": "klepsydra", "branch": "headless-x", "model": "claude-opus-5-5"},
                {"name": "finish-895", "sid": F895, "start": F895_START, "end": F895_END, "state": "ended", "result": "success",
                 "usd_micros": 3_199_698, "usd_partial": false, "repo": "klepsydra", "branch": "headless-x", "model": "claude-opus-5-5"},
            ])
        );
        // A day of no jobs reads as an empty list, never as a missing one.
        let (d2, _h2) = folder();
        assert_eq!(
            Follower::default().step(d2.path(), NOW).unwrap()["headless"],
            json!([])
        );
    }

    #[test]
    fn a_running_job_has_no_end_and_takes_its_live_spend() {
        let (d, h) = folder();
        let f = h.join("2026-12-01.jsonl");
        append(
            &f,
            &job(NOW - 900, "live-1", A, "\"e\":\"start\",\"limit\":3600"),
        );
        append(
            &f,
            &job(NOW - 300, "live-1", A, "\"e\":\"spend\",\"usd\":0.5"),
        );
        // A spend line never lowers what is known.
        append(
            &f,
            &job(NOW - 200, "live-1", A, "\"e\":\"spend\",\"usd\":0.25"),
        );
        append(&f, &job(NOW - 800, "done-1", B, "\"e\":\"start\""));
        // An end line with no session keeps the one its start named.
        append(
            &f,
            &job(
                NOW - 100,
                "done-1",
                "",
                &format!(
                    "\"e\":\"end\",\"start\":{},\"result\":\"stalled\",\"usd\":2",
                    NOW - 800
                ),
            ),
        );
        let v = Follower::default().step(d.path(), NOW).unwrap();
        let jobs = v["headless"].as_array().unwrap();
        assert_eq!(
            (jobs[0]["name"].as_str(), jobs[0]["state"].as_str()),
            (Some("live-1"), Some("running"))
        );
        assert_eq!(jobs[0]["end"], Value::Null);
        assert_eq!(jobs[0]["usd_micros"], 500_000);
        assert_eq!(
            (
                jobs[1]["state"].as_str(),
                jobs[1]["result"].as_str(),
                jobs[1]["sid"].as_str()
            ),
            (Some("ended"), Some("stalled"), Some(B))
        );
        // The ledger's spend raises a running job's, never an ended one's, and never lowers.
        assert_eq!(spend_sessions(&v), vec![(A.to_string(), NOW - 900)]);
        let live = with_live_spend(v.clone(), |sid| {
            Some(if sid == A { 1_234_567 } else { 9_000_000 })
        });
        assert_eq!(live["headless"][0]["usd_micros"], 1_234_567);
        assert_eq!(live["headless"][1]["usd_micros"], 2_000_000);
        // Read past midnight (the ledger no longer covers the start), the most seen stays.
        let seen = live_spend(spend_sessions(&v), &[], |_, _| Some(4_000_000));
        assert_eq!(seen, vec![(A.to_string(), Some(4_000_000))]);
        assert_eq!(live_spend(spend_sessions(&v), &seen, |_, _| None), seen);
        assert_eq!(
            live_spend(spend_sessions(&v), &seen, |_, _| Some(300_000)),
            seen
        );
        assert_eq!(
            live_spend(spend_sessions(&v), &seen, |_, _| Some(5_000_000)),
            vec![(A.to_string(), Some(5_000_000))]
        );
        // A job no longer running drops out of what is kept.
        assert_eq!(live_spend(Vec::new(), &seen, |_, _| Some(1)), Vec::new());
        let lower = with_live_spend(v.clone(), |_| Some(100));
        assert_eq!(lower["headless"][0]["usd_micros"], 500_000);
        assert_eq!(with_live_spend(v.clone(), |_| None), v);
    }

    #[test]
    fn a_job_past_its_limit_with_no_end_reads_unknown_up_to_its_limit() {
        let (d, h) = folder();
        let f = h.join("2026-12-01.jsonl");
        append(
            &f,
            &job(NOW - 5000, "died-1", A, "\"e\":\"start\",\"limit\":3600"),
        );
        // Within the limit and its grace, it still runs.
        append(
            &f,
            &job(NOW - 4000, "slow-1", B, "\"e\":\"start\",\"limit\":3600"),
        );
        let v = Follower::default().step(d.path(), NOW).unwrap();
        assert_eq!(v["headless"][0]["state"], "unknown");
        assert_eq!(v["headless"][0]["end"], NOW - 5000 + 3600);
        assert_eq!(v["headless"][1]["state"], "running");
    }

    #[test]
    fn an_end_whose_start_line_is_unread_keeps_its_own_start_and_old_jobs_fall_off() {
        let (d, h) = folder();
        let f = h.join("2026-12-01.jsonl");
        // Started in a day file the window no longer reads.
        append(
            &f,
            &job(
                NOW - 60,
                "long-1",
                "",
                &format!(
                    "\"e\":\"end\",\"start\":{},\"result\":\"timeout\",\"usd\":null",
                    NOW - 3000
                ),
            ),
        );
        // Ended before the window opened.
        append(
            &f,
            &job(
                NOW - WINDOW_S - 100,
                "old-1",
                A,
                &format!(
                    "\"e\":\"end\",\"start\":{},\"result\":\"success\",\"usd\":1",
                    NOW - WINDOW_S - 900
                ),
            ),
        );
        // A name ended, then started again: the second start is a new job.
        append(&f, &job(NOW - 2000, "again-1", A, "\"e\":\"start\""));
        append(
            &f,
            &job(
                NOW - 1900,
                "again-1",
                A,
                &format!(
                    "\"e\":\"end\",\"start\":{},\"result\":\"success\",\"usd\":1",
                    NOW - 2000
                ),
            ),
        );
        append(&f, &job(NOW - 1000, "again-1", B, "\"e\":\"start\""));
        // Lines this reader does not take.
        for bad in [
            job(NOW - 50, "bad name", A, "\"e\":\"start\""),
            job(NOW - 50, "neg-1", A, "\"e\":\"spend\",\"usd\":-1"),
            job(NOW - 50, "what-1", A, "\"e\":\"paused\""),
            job(
                NOW - 50,
                "late-1",
                A,
                &format!("\"e\":\"end\",\"start\":{},\"result\":\"success\"", NOW),
            ),
        ] {
            append(&f, &bad);
        }
        let mut v = Follower::default().step(d.path(), NOW).unwrap();
        let jobs = v["headless"].as_array_mut().unwrap();
        // Both jobs of the name: the ended one keeps its place and spend.
        let again: Vec<_> = jobs
            .iter()
            .filter(|j| j["name"] == "again-1")
            .map(|j| {
                (
                    j["sid"].as_str(),
                    j["start"].as_i64(),
                    j["state"].as_str(),
                    j["usd_micros"].as_u64(),
                )
            })
            .collect();
        assert_eq!(
            again,
            vec![
                (Some(A), Some(NOW - 2000), Some("ended"), Some(1_000_000)),
                (Some(B), Some(NOW - 1000), Some("running"), None),
            ]
        );
        jobs.retain(|j| j["name"] != "again-1");
        assert_eq!(
            v["headless"],
            json!([{"name": "long-1", "sid": "", "start": NOW - 3000, "end": NOW - 60, "state": "ended", "result": "timeout",
                    "usd_micros": null, "usd_partial": true, "repo": null, "branch": null, "model": null}])
        );
    }

    #[test]
    fn every_start_is_a_job_of_its_own_whatever_came_before_under_its_name() {
        let (d, h) = folder();
        let f = h.join("2026-12-01.jsonl");
        let end = |t: i64, n: &str, sid: &str, from: i64| {
            job(
                t,
                n,
                sid,
                &format!("\"e\":\"end\",\"start\":{from},\"result\":\"success\",\"usd\":1"),
            )
        };
        // Ended, then its name used again.
        append(
            &f,
            &job(NOW - 9000, "ended-1", A, "\"e\":\"start\",\"limit\":3600"),
        );
        append(&f, &end(NOW - 8000, "ended-1", A, NOW - 9000));
        append(&f, &job(NOW - 500, "ended-1", B, "\"e\":\"start\""));
        // Died with no end line (lost past its limit), then its name used again.
        append(
            &f,
            &job(NOW - 9100, "lost-1", A, "\"e\":\"start\",\"limit\":3600"),
        );
        append(&f, &job(NOW - 400, "lost-1", B, "\"e\":\"start\""));
        // An end whose start line went unread, then the name used again.
        append(&f, &end(NOW - 7000, "endonly-1", A, NOW - 7500));
        append(&f, &job(NOW - 300, "endonly-1", B, "\"e\":\"start\""));
        // After an end, a spend from a run whose start went unread is a job of its own.
        append(&f, &job(NOW - 9500, "closed-1", A, "\"e\":\"start\""));
        append(&f, &end(NOW - 8500, "closed-1", A, NOW - 9500));
        append(
            &f,
            &job(NOW - 250, "closed-1", B, "\"e\":\"spend\",\"usd\":0.25"),
        );
        // A spend and an end go to the name's open job.
        append(
            &f,
            &job(NOW - 200, "lost-1", B, "\"e\":\"spend\",\"usd\":0.5"),
        );
        let v = Follower::default().step(d.path(), NOW).unwrap();
        let got: Vec<_> = v["headless"]
            .as_array()
            .unwrap()
            .iter()
            .map(|j| {
                (
                    j["name"].as_str().unwrap(),
                    j["sid"].as_str().unwrap(),
                    j["start"].as_i64().unwrap(),
                    j["state"].as_str().unwrap(),
                    j["usd_micros"].as_u64(),
                )
            })
            .collect();
        assert_eq!(
            got,
            vec![
                ("closed-1", A, NOW - 9500, "ended", Some(1_000_000)),
                ("lost-1", A, NOW - 9100, "unknown", None),
                ("ended-1", A, NOW - 9000, "ended", Some(1_000_000)),
                ("endonly-1", A, NOW - 7500, "ended", Some(1_000_000)),
                ("ended-1", B, NOW - 500, "running", None),
                ("lost-1", B, NOW - 400, "running", Some(500_000)),
                ("endonly-1", B, NOW - 300, "running", None),
                ("closed-1", B, NOW - 250, "running", Some(250_000)),
            ]
        );
    }

    #[test]
    fn an_end_with_no_cost_or_a_floor_keeps_the_ledgers_figure() {
        let (d, h) = folder();
        let f = h.join("2026-12-01.jsonl");
        append(&f, &job(NOW - 900, "timeout-1", A, "\"e\":\"start\""));
        append(
            &f,
            &job(
                NOW - 100,
                "timeout-1",
                A,
                &format!(
                    "\"e\":\"end\",\"start\":{},\"result\":\"timeout\",\"usd\":null",
                    NOW - 900
                ),
            ),
        );
        append(&f, &job(NOW - 800, "partial-1", B, "\"e\":\"start\""));
        append(&f, &job(NOW - 90, "partial-1", B, &format!("\"e\":\"end\",\"start\":{},\"result\":\"no result\",\"usd\":1,\"partial\":true", NOW - 800)));
        append(&f, &job(NOW - 700, "exact-1", C, "\"e\":\"start\""));
        append(
            &f,
            &job(
                NOW - 80,
                "exact-1",
                C,
                &format!(
                    "\"e\":\"end\",\"start\":{},\"result\":\"success\",\"usd\":2",
                    NOW - 700
                ),
            ),
        );
        let v = Follower::default().step(d.path(), NOW).unwrap();
        // The exact cost of a finished job is the ledger's to leave alone.
        assert_eq!(
            spend_sessions(&v),
            vec![(A.to_string(), NOW - 900), (B.to_string(), NOW - 800)]
        );
        let raised = with_live_spend(v.clone(), |_| Some(3_200_000));
        let usd: Vec<_> = raised["headless"]
            .as_array()
            .unwrap()
            .iter()
            .map(|j| (j["usd_micros"].as_u64(), j["usd_partial"].as_bool()))
            .collect();
        assert_eq!(
            usd,
            vec![
                // No cost on its end: the ledger's reading is a floor too.
                (Some(3_200_000), Some(true)),
                (Some(3_200_000), Some(true)),
                (Some(2_000_000), Some(false))
            ]
        );
    }

    #[test]
    fn a_jobs_cost_is_exact_only_when_its_end_says_so_and_no_spend_said_more() {
        // (spend line before, end usd, end partial) -> (shown micros, a floor, the ledger may raise)
        // (spend line before, end usd, end partial, shown micros, a floor)
        type Cell = (Option<f64>, Option<f64>, bool, Option<u64>, bool);
        let cells: [Cell; 14] = [
            (Some(1.25), None, false, Some(1_250_000), true),
            (Some(1.25), None, true, Some(1_250_000), true),
            (Some(1.25), Some(1.0), false, Some(1_250_000), true),
            (Some(1.25), Some(1.0), true, Some(1_250_000), true),
            (Some(1.25), Some(1.25), false, Some(1_250_000), false),
            (Some(1.25), Some(1.25), true, Some(1_250_000), true),
            (Some(1.25), Some(1.5), false, Some(1_500_000), false),
            (Some(1.25), Some(1.5), true, Some(1_500_000), true),
            (None, None, false, None, true),
            (None, None, true, None, true),
            (None, Some(1.0), false, Some(1_000_000), false),
            (None, Some(1.0), true, Some(1_000_000), true),
            (None, Some(0.0), false, Some(0), false),
            (None, Some(0.0), true, Some(0), true),
        ];
        let (d, h) = folder();
        let f = h.join("2026-12-01.jsonl");
        let sid = |i: usize| format!("{i:08x}-2222-4333-8444-555555555555");
        let num = |u: Option<f64>| u.map_or("null".to_string(), |u| u.to_string());
        for (i, (spend, end, partial, ..)) in cells.iter().enumerate() {
            let (n, t) = (format!("cell-{i}"), NOW - 5000 + 100 * i as i64);
            append(&f, &job(t, &n, &sid(i), "\"e\":\"start\""));
            if let Some(u) = spend {
                append(
                    &f,
                    &job(t + 10, &n, &sid(i), &format!("\"e\":\"spend\",\"usd\":{u}")),
                );
            }
            let e = format!("\"e\":\"end\",\"start\":{t},\"result\":\"stopped\",\"usd\":{},\"partial\":{partial}", num(*end));
            append(&f, &job(t + 20, &n, &sid(i), &e));
        }
        let v = Follower::default().step(d.path(), NOW).unwrap();
        let raise = spend_sessions(&v);
        for (i, (.., micros, floor)) in cells.iter().enumerate() {
            let j = v["headless"]
                .as_array()
                .unwrap()
                .iter()
                .find(|j| j["name"] == format!("cell-{i}"))
                .unwrap();
            let may = raise.iter().any(|(s, _)| *s == sid(i));
            let want_raise = micros.is_none() || *floor;
            assert_eq!(
                (j["usd_micros"].as_u64(), j["usd_partial"].as_bool(), may),
                (*micros, Some(*floor), want_raise),
                "cell {i}: {:?}",
                cells[i]
            );
        }
    }

    #[test]
    fn the_ledger_raises_a_job_only_from_the_day_its_start_is_in() {
        let (d, h) = folder();
        append(
            &h.join("2026-12-01.jsonl"),
            &job(NOW - 900, "run-1", A, "\"e\":\"start\""),
        );
        let v = Follower::default().step(d.path(), NOW).unwrap();
        let cost = |s: &str| (s == A).then_some(2_000_000);
        let read = ledger_spend(&v, &[], |at| at == NOW - 900, cost);
        assert_eq!(read, vec![(A.to_string(), Some(2_000_000))]);
        // Past midnight the ledger's day no longer covers the start: the most seen stands.
        assert_eq!(ledger_spend(&v, &read, |_| false, cost), read);
        assert_eq!(
            ledger_spend(&v, &[], |_| false, cost),
            vec![(A.to_string(), None)]
        );
    }

    #[test]
    fn a_job_with_no_end_is_a_floor_the_ledger_may_raise_whether_running_or_lost() {
        let (d, h) = folder();
        let f = h.join("2026-12-01.jsonl");
        // (name, start, limit, spend line) -> (state, shown micros)
        let cells = [
            (
                "run-spend",
                NOW - 900,
                3600,
                Some(1.25),
                "running",
                Some(1_250_000),
            ),
            ("run-none", NOW - 800, 3600, None, "running", None),
            (
                "lost-spend",
                NOW - 9000,
                3600,
                Some(1.25),
                "unknown",
                Some(1_250_000),
            ),
            ("lost-none", NOW - 8900, 3600, None, "unknown", None),
        ];
        for (i, (n, t, limit, spend, ..)) in cells.iter().enumerate() {
            let sid = format!("{i:08x}-2222-4333-8444-555555555555");
            append(
                &f,
                &job(*t, n, &sid, &format!("\"e\":\"start\",\"limit\":{limit}")),
            );
            if let Some(u) = spend {
                append(
                    &f,
                    &job(t + 10, n, &sid, &format!("\"e\":\"spend\",\"usd\":{u}")),
                );
            }
        }
        let v = Follower::default().step(d.path(), NOW).unwrap();
        let raise = spend_sessions(&v);
        for (i, (n, .., state, micros)) in cells.iter().enumerate() {
            let j = v["headless"]
                .as_array()
                .unwrap()
                .iter()
                .find(|j| j["name"] == *n)
                .unwrap();
            let sid = format!("{i:08x}-2222-4333-8444-555555555555");
            assert_eq!(
                (
                    j["state"].as_str(),
                    j["usd_micros"].as_u64(),
                    j["usd_partial"].as_bool(),
                    raise.iter().any(|(s, _)| *s == sid)
                ),
                (Some(*state), *micros, Some(true), true),
                "{n}"
            );
        }
        // A lost job keeps the most the ledger showed: $4.00 stays, with its +.
        let raised = with_live_spend(v, |_| Some(4_000_000));
        let lost = raised["headless"]
            .as_array()
            .unwrap()
            .iter()
            .find(|j| j["name"] == "lost-spend")
            .unwrap()
            .clone();
        assert_eq!(
            (lost["usd_micros"].as_u64(), lost["usd_partial"].as_bool()),
            (Some(4_000_000), Some(true))
        );
    }
}
