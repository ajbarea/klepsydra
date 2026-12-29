//! What the board (#1174) asks for, in one view: the queue file's jobs
//! (jobfile.rs) with when the app first saw each, and from the CI watch's
//! `ci.json` the state of their pull requests and the jobs done lately.
//!
//! It holds the queue file's private text, so it goes to the app's own windows
//! alone: the phone wall has no route to it.

use crate::jobfile::{self, Kind, Parsed};
use crate::queue::QueueView;
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::path::{Path, PathBuf};

/// The data folder's file of when each line was first seen.
pub const SEEN: &str = "queue-seen.json";
/// A line gone this long is forgotten; one that comes back sooner (cut and
/// pasted, or read while the file was half written) keeps its age.
const FORGET_S: i64 = 7 * 86_400;
/// The lanes [`jobfile`] sorts sections into.
const LANES: [&str; 6] = ["running", "next", "waiting", "later", "done", "other"];
const SEEN_MAX_BYTES: u64 = 4 << 20;
/// The most finished jobs shown.
const MAX_DONE: usize = 300;
/// The most characters of a finished job's title or result.
const MAX_CHARS: usize = 200;

/// FNV-1a: the same key for the same words in every release, as the standard
/// library's hasher does not promise. No word of the file is kept.
fn hash(s: &str) -> String {
    let h = s.bytes().fold(0xcbf2_9ce4_8422_2325_u64, |h, b| {
        (h ^ u64::from(b)).wrapping_mul(0x0100_0000_01b3)
    });
    format!("{h:016x}")
}

/// What each line is known by from one read to the next: a job by its name, as
/// its words and place change; one whose name another has too, and a line with
/// none, by its words, and the same words again by their count.
fn keys(p: &Parsed) -> Vec<(String, &'static str)> {
    let lower = |l: &jobfile::Line| l.name.as_ref().map(|n| n.to_lowercase());
    let mut named: HashMap<String, usize> = HashMap::new();
    for n in p.lines.iter().filter_map(lower) {
        *named.entry(n).or_default() += 1;
    }
    let mut same: HashMap<String, usize> = HashMap::new();
    p.lines
        .iter()
        .map(|l| {
            let lane = l.lane.unwrap_or("other");
            if let Some(n) = lower(l).filter(|n| named[n] == 1) {
                return (hash(&format!("job {n}")), lane);
            }
            let nth = same.entry(l.text.clone()).or_default();
            *nth += 1;
            (hash(&format!("text {nth} {}", l.text)), lane)
        })
        .collect()
}

/// When the app saw a line, in epoch seconds.
#[derive(Clone, Copy)]
struct Sight {
    /// None for a line that was there before the app kept a record.
    first: Option<i64>,
    /// When a read first found it gone; None while it is in the file.
    gone: Option<i64>,
    /// When it came to the lane it is in now, None as above, and that lane.
    moved: Option<i64>,
    lane: &'static str,
}

/// When the app saw each line of one queue file. Kept as the file's `path`,
/// hashed, and `lines`: each one's `[first, gone, moved, lane]` by its key.
#[derive(Default)]
struct Seen {
    path: String,
    lines: HashMap<String, Sight>,
}

impl Seen {
    /// The record at `path`; none, or one that does not read, starts anew.
    fn load(path: &Path) -> Self {
        let text = match crate::bounded::read_text(path, SEEN_MAX_BYTES) {
            Ok(t) => t,
            Err(crate::bounded::Refused::Missing) => return Self::default(),
            Err(e) => {
                log::warn!(event = "klepsydra.queue_seen.not_read"; "when the queue file's lines were first seen could not be read, so the ages of those there now are not known: {e:?}");
                return Self::default();
            }
        };
        let time = |v: &Value| match v {
            Value::Null => Some(None),
            v => v.as_i64().map(Some),
        };
        let sight = |v: &Value| {
            Some(Sight {
                first: time(v.get(0)?)?,
                gone: time(v.get(1)?)?,
                moved: time(v.get(2)?)?,
                lane: LANES.into_iter().find(|l| v[3] == *l)?,
            })
        };
        // One damaged row is a lost record: whose it was cannot be told.
        let record = serde_json::from_str::<Value>(&text).ok().and_then(|v| {
            let lines = v["lines"].as_object()?.iter();
            Some(Self {
                path: v["path"].as_str()?.to_owned(),
                lines: lines
                    .map(|(k, v)| Some((k.clone(), sight(v)?)))
                    .collect::<Option<_>>()?,
            })
        });
        record.unwrap_or_else(|| {
            log::warn!(event = "klepsydra.queue_seen.not_read"; "when the queue file's lines were first seen could not be parsed, so the ages of those there now are not known");
            Self::default()
        })
    }

    /// The lines with `keys`, each in its lane, are in the file at `path` at
    /// `now`: when each was seen. With no record of that file yet, how long they
    /// were there is not known.
    fn note(&mut self, path: &str, keys: &[(String, &'static str)], now: i64) -> Vec<Sight> {
        let path = hash(path);
        if self.path != path {
            *self = Self {
                path,
                lines: HashMap::new(),
            };
        }
        let since = (!self.lines.is_empty()).then_some(now);
        // By when a read missed it, not by its last one: the app may have been off.
        self.lines
            .retain(|_, at| at.gone.is_none_or(|t| now - t <= FORGET_S));
        for at in self.lines.values_mut() {
            at.gone = Some(at.gone.map_or(now, |t| t.min(now)));
        }
        let sights = keys
            .iter()
            .map(|(k, lane)| {
                let new = Sight {
                    first: since,
                    gone: None,
                    moved: since,
                    lane,
                };
                let at = self.lines.entry(k.clone()).or_insert(new);
                let moved = if at.lane == *lane {
                    at.moved
                } else {
                    Some(now)
                };
                // A clock that ran ahead once leaves no line first seen tomorrow.
                *at = Sight {
                    first: at.first.map(|t| t.min(now)),
                    moved: moved.map(|t| t.min(now)),
                    ..new
                };
                *at
            })
            .collect();
        sights
    }

    /// Write the record: a new file renamed over the old.
    fn save(&self, path: &Path) -> std::io::Result<()> {
        let map: Map<String, Value> = self
            .lines
            .iter()
            .map(|(k, s)| (k.clone(), json!([s.first, s.gone, s.moved, s.lane])))
            .collect();
        let tmp = path.with_extension("json.tmp");
        let record = json!({ "path": self.path, "lines": map });
        std::fs::write(&tmp, record.to_string())?;
        std::fs::rename(&tmp, path)
    }
}

/// A row's repository, as its whole name, and its pull request.
fn place(r: &Value) -> Option<(&str, u64)> {
    Some((crate::whatsnew::repo(&r["full_name"])?, r["pr"].as_u64()?))
}

/// What the board takes from a `ci.json` text at `now`: each open pull
/// request's CI, the pull requests merged lately, and each repository's owner.
/// `observed_at` and `stale` are what `ci::Follower` keeps time by.
pub fn github(raw: &str, now: i64) -> Option<Value> {
    let v: Value = serde_json::from_str(raw).ok()?;
    let observed = v["observed_at"].as_i64()?;
    let rows = |k: &str| v[k].as_array().into_iter().flatten();
    let pulls: Vec<Value> = rows("pulls")
        .filter_map(|r| {
            let (full, pr) = place(r)?;
            let ci = ["passed", "failed", "running", "none"]
                .into_iter()
                .find(|s| r["ci"] == *s)?;
            Some(json!({ "full_name": full, "pr": pr, "ci": ci }))
        })
        .collect();
    let text = |v: &Value| {
        let s = v.as_str()?.trim();
        (!s.is_empty()).then(|| crate::ci::clip(s, MAX_CHARS))
    };
    let mut done: Vec<Value> = rows("merged")
        .filter_map(|r| {
            let (full, pr) = place(r)?;
            let repo = full.rsplit('/').next()?;
            Some(json!({
                "project": repo, "full_name": full, "pr": pr,
                "url": format!("https://github.com/{full}/pull/{pr}"),
                "title": text(&r["title"])?, "result": text(&r["result"]),
                "merged_at": r["merged_at"].as_i64()?, "bot": r["bot"] == true,
            }))
        })
        .collect();
    done.sort_by_key(|d| std::cmp::Reverse(d["merged_at"].as_i64()));
    done.truncate(MAX_DONE);
    let repos: Vec<Value> = v["backlog"]["repos"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|r| crate::whatsnew::repo(&r["full_name"]).map(Value::from))
        .collect();
    let age_s = now.saturating_sub(observed).max(0);
    Some(json!({
        "observed_at": observed, "stale": age_s > crate::ci::STALE_S,
        "pulls": pulls, "done": done, "repos": repos,
    }))
}

/// The queue file as last read.
struct File {
    view: QueueView,
    parsed: Parsed,
    keys: Vec<(String, &'static str)>,
    seen: Vec<Sight>,
}

/// The board's view, put together anew when one of its parts changes.
#[derive(Default)]
pub struct Board {
    /// The data folder, for the record of first sights; none keeps none.
    dir: Option<PathBuf>,
    seen: Option<Seen>,
    file: Option<File>,
    written_at: Option<i64>,
    github: Value,
    last: Option<Value>,
    #[cfg(test)]
    built: usize,
}

impl Board {
    pub fn new(dir: Option<PathBuf>) -> Self {
        Board {
            dir,
            ..Board::default()
        }
    }

    /// The queue file was read as `view` at `now`; it was last written at
    /// `written_at`. The board's view, when that changes it.
    pub fn queue(&mut self, view: QueueView, written_at: Option<i64>, now: i64) -> Option<Value> {
        self.written_at = written_at;
        let parsed = jobfile::parse(view.text.as_deref().unwrap_or_default());
        let keys = keys(&parsed);
        // A file that is gone or did not read says nothing of its lines.
        let seen = if view.text.is_some() {
            self.note(view.path.as_deref().unwrap_or_default(), &keys, now)
        } else {
            Vec::new()
        };
        self.file = Some(File {
            view,
            parsed,
            keys,
            seen,
        });
        self.changed()
    }

    /// The queue file was written again at `written_at` with the same words.
    pub fn written(&mut self, written_at: Option<i64>) -> Option<Value> {
        if self.written_at == written_at {
            return None;
        }
        self.written_at = written_at;
        self.changed()
    }

    /// The CI watch's reading, as [`github`] cuts it; null when it has none.
    pub fn github(&mut self, reading: &Value) -> Option<Value> {
        self.github = reading.clone();
        self.changed()
    }

    fn note(&mut self, file: &str, keys: &[(String, &'static str)], now: i64) -> Vec<Sight> {
        let path = self.dir.as_ref().map(|d| d.join(SEEN));
        let seen = self
            .seen
            .get_or_insert_with(|| path.as_deref().map(Seen::load).unwrap_or_default());
        let sights = seen.note(file, keys, now);
        if let Some(Err(e)) = path.map(|p| seen.save(&p)) {
            log::warn!(event = "klepsydra.queue_seen.not_saved"; "when the queue file's lines were first seen was not saved to {SEEN}, so a restart forgets the new ones: {e}");
        }
        sights
    }

    fn changed(&mut self) -> Option<Value> {
        let file = self.file.as_ref()?;
        #[cfg(test)]
        {
            self.built += 1;
        }
        let next = view(file, self.written_at, &self.github);
        if self.last.as_ref() == Some(&next) {
            return None;
        }
        self.last = Some(next.clone());
        Some(next)
    }
}

/// What the CI watch's reading knows, by a repository's whole name in lower
/// case and a number.
struct Known {
    state: HashMap<(String, u64), String>,
    /// Whole names by the short one; one that two owners have is left out.
    repos: HashMap<String, Option<String>>,
}

impl Known {
    fn of(github: &Value) -> Self {
        let rows = |k: &str| github[k].as_array().into_iter().flatten();
        let mut state = HashMap::new();
        let place = |r: &Value| Some((r["full_name"].as_str()?.to_lowercase(), r["pr"].as_u64()?));
        // CI moves on, so an old reading of it says nothing; a merge stays one.
        if github["stale"] == false {
            for r in rows("pulls") {
                if let (Some(at), Some(ci)) = (place(r), r["ci"].as_str()) {
                    state.insert(at, ci.to_owned());
                }
            }
        }
        for r in rows("done") {
            if let Some(at) = place(r) {
                state.insert(at, "merged".to_owned());
            }
        }
        let mut repos: HashMap<String, Option<String>> = HashMap::new();
        for full in rows("repos").filter_map(Value::as_str) {
            let short = full.rsplit('/').next().unwrap_or(full).to_lowercase();
            repos
                .entry(short)
                .and_modify(|f| {
                    if f.as_deref() != Some(full) {
                        *f = None;
                    }
                })
                .or_insert_with(|| Some(full.to_owned()));
        }
        Known { state, repos }
    }

    /// A ref for the page: with its address when its owner is known, and what
    /// GitHub says of a pull request ("passed", "failed", "running", "none" for
    /// one with no runs, "merged"), null where that is not known.
    fn say(&self, r: &jobfile::Ref) -> Value {
        let full = match &r.owner {
            Some(o) => Some(format!("{o}/{}", r.repo)),
            None => self.repos.get(&r.repo.to_lowercase()).cloned().flatten(),
        };
        let state = full
            .as_ref()
            .and_then(|f| self.state.get(&(f.to_lowercase(), r.number)));
        // Only a pull request has a state, so a bare number that has one is one.
        let kind = r.kind.or(state.map(|_| "pull"));
        // GitHub sends /issues/7 on to the pull request, when 7 is one.
        let list = if kind == Some("pull") {
            "pull"
        } else {
            "issues"
        };
        json!({
            "repo": r.repo, "number": r.number, "kind": kind,
            "url": full.map(|f| format!("https://github.com/{f}/{list}/{}", r.number)),
            "own": r.own, "state": state,
        })
    }
}

fn view(file: &File, written_at: Option<i64>, github: &Value) -> Value {
    let known = Known::of(github);
    let lines: Vec<Value> = file
        .parsed
        .lines
        .iter()
        .enumerate()
        .map(|(i, l)| {
            let mut v = serde_json::to_value(l).unwrap_or_default();
            v["key"] = file.keys[i].0.clone().into();
            // When the line was first seen, and when it came to its lane; null when
            // it was there before the record.
            v["seen_at"] = file.seen.get(i).and_then(|s| s.first).into();
            v["moved_at"] = file.seen.get(i).and_then(|s| s.moved).into();
            v["refs"] = l.refs.iter().map(|r| known.say(r)).collect();
            v
        })
        .collect();
    let jobs = file.parsed.lines.iter().filter(|l| l.kind == Kind::Job);
    json!({
        "path": file.view.path, "problem": file.view.problem, "missing": file.view.missing,
        "written_at": written_at.filter(|_| file.view.text.is_some()),
        "sections": file.parsed.sections, "lines": lines, "jobs": jobs.count(),
        "done": github["done"].as_array().cloned().unwrap_or_default(),
        // Whether CI's states are known: false without a CI watch, or with one that stopped.
        "ci": github["stale"] == false,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scan::tests::Scratch;

    const NOW: i64 = 1_800_000_000;

    fn read(text: &str) -> QueueView {
        QueueView {
            path: Some("/q/queue.md".into()),
            text: Some(text.into()),
            problem: None,
            missing: false,
            kept_by: None,
            kept_voice: None,
        }
    }

    /// How long ago each line was first seen; None where that is not known.
    fn ages(v: &Value) -> Vec<Option<i64>> {
        let lines = v["lines"].as_array().unwrap();
        let age = |l: &Value| l["seen_at"].as_i64().map(|t| NOW - t);
        lines.iter().map(age).collect()
    }

    /// A board whose record began before the lines of these tests.
    fn begun(dir: Option<PathBuf>) -> Board {
        let mut b = Board::new(dir);
        b.queue(read("- the first line\n"), None, NOW - 30 * 86_400);
        b
    }

    #[test]
    fn what_was_there_before_the_record_has_no_known_age() {
        let dir = Scratch::new("jobs-first");
        let mut b = Board::new(Some(dir.0.clone()));
        let at = |v: &Value| -> Vec<(Option<i64>, Option<i64>)> {
            let lines = v["lines"].as_array().unwrap();
            let of = |l: &Value| (l["seen_at"].as_i64(), l["moved_at"].as_i64());
            lines.iter().map(of).collect()
        };
        // A first read that finds an empty file begins no record.
        b.queue(read(""), None, NOW - 950);
        let v = b
            .queue(read("## Next\n- 📋 **a**\n"), None, NOW - 900)
            .unwrap();
        assert_eq!(at(&v), [(None, None)]);
        assert_eq!(v["lines"][0]["seen_at"], Value::Null);
        let text = "## Next\n- 📋 **a**\n- 📋 **b**\n";
        let new = (Some(NOW - 600), Some(NOW - 600));
        assert_eq!(
            at(&b.queue(read(text), None, NOW - 600).unwrap()),
            [(None, None), new]
        );
        let mut again = Board::new(Some(dir.0.clone()));
        let v = again.queue(read(text), None, NOW - 300).unwrap();
        assert_eq!(at(&v), [(None, None), new], "after a restart");
        let text = "## Running now\n- 🔄 **a**\n## Next\n- 📋 **b**\n";
        let v = again.queue(read(text), None, NOW).unwrap();
        assert_eq!(at(&v), [(None, Some(NOW)), new], "its move is known");
        std::fs::remove_file(dir.0.join(SEEN)).unwrap();
        let v = Board::new(Some(dir.0.clone()))
            .queue(read(text), None, NOW)
            .unwrap();
        assert_eq!(at(&v), [(None, None); 2], "a lost record");
    }

    #[test]
    fn a_line_keeps_its_age_when_it_moves_or_its_words_change_and_over_a_restart() {
        let dir = Scratch::new("jobs-seen");
        let mut b = begun(Some(dir.0.clone()));
        let v = b.queue(read("## Next\n- 📋 **a** one\n- plain\n"), None, NOW - 900);
        assert_eq!(ages(&v.unwrap()), [Some(900); 2]);
        // Moved, renamed in case, other words; plain text is known by its words alone.
        let text =
            "## Next\n- 📋 **b** new\n## Running now\n- 🔄 **A: One** two\n- plain, changed\n";
        let v = b.queue(read(text), None, NOW - 300).unwrap();
        let want = [300, 900, 300].map(Some);
        assert_eq!(ages(&v), want);
        let mut again = Board::new(Some(dir.0.clone()));
        let v = again.queue(read(text), None, NOW).unwrap();
        assert_eq!(ages(&v), want, "after a restart");
        let kept = std::fs::read_to_string(dir.0.join(SEEN)).unwrap();
        for word in ["plain", "changed", "**"] {
            assert!(!kept.contains(word), "no word of the file is kept: {kept}");
        }
    }

    #[test]
    fn another_queue_file_begins_a_record_of_its_own() {
        let dir = Scratch::new("jobs-other");
        let at = |path: &str, text: &str| QueueView {
            path: Some(path.into()),
            ..read(text)
        };
        let mut b = begun(Some(dir.0.clone()));
        let old = "- 📋 **old**\n";
        let v = b.queue(at("/q/other.md", old), None, NOW - 60).unwrap();
        assert_eq!(ages(&v), [None], "how long it was there is not known");
        let more = "- 📋 **old**\n- 📋 **new**\n";
        let mut b = Board::new(Some(dir.0.clone()));
        let v = b.queue(at("/q/other.md", more), None, NOW).unwrap();
        assert_eq!(ages(&v), [None, Some(0)], "after a restart");
        let mut b = Board::new(Some(dir.0.clone()));
        let v = b.queue(read(old), None, NOW).unwrap();
        assert_eq!(ages(&v), [None], "nor after a restart with another file");
    }

    #[test]
    fn a_job_says_since_when_it_is_in_its_lane() {
        let dir = Scratch::new("jobs-moved");
        let mut b = begun(Some(dir.0.clone()));
        let moved = |v: Option<Value>| {
            let v = v.unwrap();
            let line = &v["lines"][0];
            (
                NOW - line["seen_at"].as_i64().unwrap(),
                NOW - line["moved_at"].as_i64().unwrap(),
            )
        };
        let next = "## Next\n- 📋 **a**\n";
        assert_eq!(moved(b.queue(read(next), None, NOW - 900)), (900, 900));
        let edited = "## Next\n- 📋 **a** more\n";
        assert_eq!(moved(b.queue(read(edited), None, NOW - 800)), (900, 900));
        let running = "## Running now\n- 🔄 **a** {agent: Techne}\n";
        assert_eq!(moved(b.queue(read(running), None, NOW - 300)), (900, 300));
        let mut again = Board::new(Some(dir.0.clone()));
        assert_eq!(
            moved(again.queue(read(running), None, NOW)),
            (900, 300),
            "after a restart"
        );
        assert_eq!(
            moved(again.queue(read(next), None, NOW)),
            (900, 0),
            "and back"
        );
    }

    #[test]
    fn a_file_read_while_it_is_written_or_gone_for_a_while_loses_no_age() {
        let dir = Scratch::new("jobs-torn");
        let mut b = begun(Some(dir.0.clone()));
        let text = "- 📋 **a**\n- 📋 **b**\n";
        b.queue(read(text), None, NOW - 6 * 86_400);
        b.queue(read("- 📋 **a**\n- 📋"), None, NOW - 5 * 86_400);
        b.queue(read(""), None, NOW - 4 * 86_400);
        let gone = QueueView {
            text: None,
            missing: true,
            problem: Some("No queue file at this path.".into()),
            ..read("")
        };
        let v = b.queue(gone, Some(NOW), NOW - 3 * 86_400).unwrap();
        assert_eq!(
            (v["lines"].as_array().unwrap().len(), &v["missing"]),
            (0, &json!(true))
        );
        assert_eq!(v["problem"], "No queue file at this path.");
        assert_eq!(
            v["written_at"],
            Value::Null,
            "no file, no time it was written"
        );
        let v = b.queue(read(text), None, NOW).unwrap();
        assert_eq!(ages(&v), [Some(6 * 86_400); 2]);
        // No file for longer than a week says nothing of its lines either.
        let mut c = Board::new(Some(dir.0.clone()));
        let gone = QueueView {
            text: None,
            ..read("")
        };
        c.queue(gone, None, NOW + 2 * FORGET_S);
        let v = c.queue(read(text), None, NOW + 2 * FORGET_S).unwrap();
        assert_eq!(ages(&v), [Some(6 * 86_400); 2]);
        let mut b = begun(None);
        b.queue(read(text), None, NOW - 6 * 86_400);
        // The app was off for longer than a week, and its first read finds the file half written.
        let torn = "- 📋 **a**\n- 📋";
        b.queue(read(torn), None, NOW + 2 * FORGET_S);
        let v = b.queue(read(text), None, NOW + 2 * FORGET_S + 1).unwrap();
        assert_eq!(ages(&v), [Some(6 * 86_400); 2]);
        // Gone for longer than a week: a new line when it comes back.
        let back = |after: i64| {
            let mut b = begun(None);
            b.queue(read(text), None, NOW - 60);
            // Missed first by a clock a day ahead, then by two reads more.
            for at in [NOW + 86_400, NOW, NOW + 60] {
                b.queue(read("- 📋 **a**\n"), None, at);
            }
            ages(&b.queue(read(text), None, NOW + after).unwrap())
        };
        assert_eq!(back(FORGET_S), [Some(60); 2]);
        assert_eq!(back(FORGET_S + 1), [60, -FORGET_S - 1].map(Some));
    }

    #[test]
    fn two_jobs_with_one_name_never_share_an_age() {
        let mut b = begun(None);
        b.queue(read("- 📋 **a** old\n"), None, NOW - 900);
        let v = b.queue(
            read("- 📋 **a** old\n- 📋 **a** new\n- same\n- same\n"),
            None,
            NOW,
        );
        let v = v.unwrap();
        assert_eq!(
            ages(&v),
            [Some(0); 4],
            "whose the older age is cannot be told"
        );
        let lines = v["lines"].as_array().unwrap();
        let keys: std::collections::HashSet<_> = lines.iter().map(|l| l["key"].as_str()).collect();
        assert_eq!(keys.len(), 4, "each line has a key of its own");
    }

    #[test]
    fn a_damaged_record_starts_anew_and_a_clock_set_back_leaves_no_line_from_tomorrow() {
        for bad in [
            "",
            "[]",
            "{",
            r#"{"path": "P", "lines": 3}"#,
            r#"{"lines": {"x": [1, null, 3, "next"]}}"#,
            r#"{"path": "P", "lines": {"x": [1, null, 3, "next"], "y": ["a", null, 3, "next"]}}"#,
            r#"{"path": "P", "lines": {"x": [1, null, 3, "next"], "y": [1, null]}}"#,
            r#"{"path": "P", "lines": {"x": [1, null, 3, "next"], "y": [1, null, 3, "attic"]}}"#,
        ] {
            let dir = Scratch::new("jobs-damaged");
            dir.write(SEEN, &bad.replace('P', &hash("/q/queue.md")));
            let mut b = Board::new(Some(dir.0.clone()));
            let v = b.queue(read("- 📋 **a**\n"), None, NOW).unwrap();
            assert_eq!(ages(&v), [None], "{bad}");
            b.queue(read("- 📋 **a**\n- 📋 **b**\n"), None, NOW);
            let v = b.queue(read("- 📋 **b** x\n"), None, NOW - 60).unwrap();
            assert_eq!(ages(&v), [Some(60)], "{bad}");
            let moved = v["lines"][0]["moved_at"].as_i64();
            assert_eq!(moved, Some(NOW - 60), "nor one that moved tomorrow");
        }
        // A folder that takes no file: the ages are right until a restart.
        let mut b = begun(Some("/nowhere/at/all".into()));
        b.queue(read("- 📋 **a**\n"), None, NOW - 60);
        let v = b.queue(read("- 📋 **a** x\n"), None, NOW).unwrap();
        assert_eq!(ages(&v), [Some(60)]);
    }

    fn ci(observed: i64) -> Value {
        json!({
            "observed_at": observed,
            "pulls": [
                {"repo": "x", "full_name": "Mara/x", "pr": 7, "ci": "failed", "secret": "s"},
                {"repo": "x", "full_name": "Mara/x", "pr": 8, "ci": "invented"},
                {"repo": "x", "full_name": "../x", "pr": 9, "ci": "passed"},
            ],
            "merged": [
                {"full_name": "Mara/x", "pr": 5, "title": "Old", "result": null, "merged_at": NOW - 90},
                {"full_name": "Mara/x", "pr": 6, "title": "New ".repeat(99), "result": " 24 MB ", "merged_at": NOW - 9, "bot": true},
                {"full_name": "Mara/x", "pr": 4, "title": "", "merged_at": NOW - 9},
                {"full_name": "Mara/x", "pr": 3, "title": "No time"},
            ],
            "backlog": {"repos": [{"full_name": "Mara/x"}, {"full_name": "Mara/two"}, {"full_name": "Lab/two"}, {"full_name": null}]},
        })
    }

    #[test]
    fn a_pull_request_has_the_state_the_ci_watch_read_while_that_is_fresh() {
        let mut b = Board::new(None);
        let text = "- 🔄 **a** [p](https://github.com/mara/X/pull/7) x#6 x#1 two#7 y#7 x#8\n";
        let states = |v: &Value| -> Vec<Value> {
            let refs = v["lines"][0]["refs"].as_array().unwrap();
            let of = |r: &Value| json!([r["kind"], r["url"], r["state"]]);
            refs.iter().map(of).collect()
        };
        let v = b.queue(read(text), Some(5), NOW).unwrap();
        assert_eq!((&v["ci"], &v["written_at"]), (&json!(false), &json!(5)));
        assert_eq!(
            states(&v)[0],
            json!(["pull", "https://github.com/mara/X/pull/7", null])
        );
        assert_eq!(
            states(&v)[1],
            json!([null, null, null]),
            "whose x is not known"
        );

        let fresh = github(&ci(NOW).to_string(), NOW).unwrap();
        let v = b.github(&fresh).unwrap();
        assert_eq!(v["ci"], true);
        assert_eq!(
            states(&v),
            [
                json!(["pull", "https://github.com/mara/X/pull/7", "failed"]),
                json!(["pull", "https://github.com/Mara/x/pull/6", "merged"]),
                json!([null, "https://github.com/Mara/x/issues/1", null]),
                json!([null, null, null]),
                json!([null, null, null]),
                json!([null, "https://github.com/Mara/x/issues/8", null]),
            ]
        );
        assert_eq!(b.github(&fresh), None, "nothing new is not sent again");
        let later = github(&ci(NOW + 120).to_string(), NOW + 120).unwrap();
        assert_eq!(
            b.github(&later),
            None,
            "a new reading that says the same neither"
        );

        let old = github(&ci(NOW).to_string(), NOW + crate::ci::STALE_S + 1).unwrap();
        let v = b.github(&old).unwrap();
        assert_eq!((&v["ci"], &states(&v)[0][2]), (&json!(false), &Value::Null));
        assert_eq!(states(&v)[1][2], "merged", "a merge stays one");
        let v = b.github(&Value::Null).unwrap();
        assert_eq!((&v["ci"], &v["done"]), (&json!(false), &json!([])));
    }

    #[test]
    fn done_is_the_pull_requests_merged_lately_newest_first() {
        let v = github(&ci(NOW).to_string(), NOW).unwrap();
        assert_eq!(
            v["pulls"],
            json!([{"full_name": "Mara/x", "pr": 7, "ci": "failed"}])
        );
        let done = v["done"].as_array().unwrap();
        assert_eq!(
            done.iter().map(|d| d["pr"].as_u64()).collect::<Vec<_>>(),
            [Some(6), Some(5)]
        );
        assert_eq!(
            (&done[0]["result"], &done[1]["result"]),
            (&json!("24 MB"), &Value::Null)
        );
        assert_eq!(done[0]["url"], "https://github.com/Mara/x/pull/6");
        assert_eq!(
            (&done[0]["bot"], &done[1]["bot"]),
            (&json!(true), &json!(false))
        );
        assert!(done[0]["title"].as_str().unwrap().chars().count() <= MAX_CHARS);
        let row =
            |pr: usize| json!({"full_name": "Mara/x", "pr": pr, "title": "t", "merged_at": pr});
        let many: Vec<Value> = (1..=MAX_DONE + 1).map(row).collect();
        let v = github(&json!({"observed_at": 1, "merged": many}).to_string(), 1).unwrap();
        let done = v["done"].as_array().unwrap();
        assert_eq!(
            (done.len(), &done[0]["pr"]),
            (MAX_DONE, &json!(MAX_DONE + 1))
        );
        for bad in ["", "{", "{}", "[]", "{\"observed_at\": \"x\"}"] {
            assert_eq!(github(bad, NOW), None, "{bad}");
        }
        // An older watch, and one with rows of another shape.
        let old = github("{\"observed_at\": 1, \"pulls\": 3, \"merged\": [1, {}]}", 1).unwrap();
        assert_eq!((&old["pulls"], &old["done"]), (&json!([]), &json!([])));
    }

    #[test]
    fn the_file_written_again_with_the_same_words_says_its_new_time_alone() {
        let mut b = Board::new(None);
        assert_eq!(b.written(Some(1)), None, "nothing before the file is read");
        let first = b.queue(read("- 📋 **a**\n"), Some(1), NOW).unwrap();
        let built = b.built;
        assert_eq!(b.written(Some(1)), None);
        assert_eq!(b.built, built, "the same time puts no view together");
        let mut v = b.written(Some(2)).unwrap();
        assert_eq!(v["written_at"], 2);
        v["written_at"] = json!(1);
        assert_eq!(v, first);
        assert_eq!(v["jobs"], 1);
    }
}
