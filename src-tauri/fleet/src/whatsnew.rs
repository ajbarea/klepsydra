//! What changed since AJ last looked (#950): `whatsnew.json`, the pull requests
//! merged to main in the last 30 days, held against what is really in place.
//!
//! The app and the fleet scripts are installed apart, so each says for itself
//! which commit of main it holds: the fleet in `installed.json`, the app from
//! the stamp compiled into it. A pull request is in once every part it touches
//! is at its commit or past it; until then it only counts as waiting. A part
//! that cannot say what it holds is named in `unknown`, and nothing is claimed
//! for it. `fleet/whatsnew.py` writes both files.

use serde_json::{json, Value};
use std::collections::HashSet;
use std::path::Path;

use crate::bounded::Follow;

/// The list's name in the data folder.
pub const FILE: &str = "whatsnew.json";
/// The fleet's own record of what it holds.
pub const INSTALLED: &str = "installed.json";
/// The most of either file read.
const MAX_BYTES: u64 = 1 << 20;
/// A time past this (the year 2100) is no commit's.
const MAX_TIME: i64 = 4_102_444_800;
/// The most pull requests shown.
const MAX_CHANGES: usize = 400;
/// The most characters of a line.
const MAX_CHARS: usize = 200;

/// The time of the commit of main each part holds, or that AJ has seen of it.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Parts {
    pub app: Option<i64>,
    pub fleet: Option<i64>,
}

impl Parts {
    fn newest(self) -> Option<i64> {
        self.app.max(self.fleet)
    }

    /// The later of the two for each part: a look at an older build takes nothing back.
    #[must_use]
    pub fn or_later(self, other: Parts) -> Parts {
        Parts {
            app: self.app.max(other.app),
            fleet: self.fleet.max(other.fleet),
        }
    }

    pub fn of(v: &Value) -> Parts {
        Parts {
            app: v["app"].as_i64(),
            fleet: v["fleet"].as_i64(),
        }
    }

    pub fn json(self) -> Value {
        json!({ "app": self.app, "fleet": self.fleet })
    }
}

/// The commit and its time in the stamp a build script compiles in, `COMMIT TIME`.
fn stamped(stamp: Option<&str>) -> Option<(&str, i64)> {
    let (commit, at) = stamp?.trim().split_once(' ')?;
    let sha = commit.len() == 40 && commit.bytes().all(|b| b.is_ascii_hexdigit());
    let at = at.parse().ok().filter(|t| sha && *t > 0)?;
    Some((commit, at))
}

/// The commit time in that stamp.
pub fn built(stamp: Option<&str>) -> Option<i64> {
    stamped(stamp).map(|(_, at)| at)
}

/// `version` with the commit of that stamp as its build part, as Semantic
/// Versioning writes one: `0.1.0+0123456789ab`.
pub fn version(version: &str, stamp: Option<&str>) -> String {
    match stamped(stamp) {
        Some((commit, _)) => format!("{version}+{}", &commit[..12]),
        None => version.to_owned(),
    }
}

/// `owner/name` when it can only be a repository on github.com.
pub(crate) fn repo(v: &Value) -> Option<&str> {
    let s = v.as_str()?;
    let (owner, name) = s.split_once('/')?;
    let clean = |p: &str| {
        !p.is_empty()
            && !p.starts_with('.')
            && p.bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
    };
    (clean(owner) && clean(name)).then_some(s)
}

/// The page of pull request `pr` when `view` lists it.
pub fn link(view: &Value, pr: u64) -> Option<String> {
    let repo = repo(&view["repo"])?;
    let listed = view["changes"]
        .as_array()?
        .iter()
        .any(|c| c["pr"].as_u64() == Some(pr));
    listed.then(|| format!("https://github.com/{repo}/pull/{pr}"))
}

/// The list `raw` as the wall shows it: what is in place, newest first, each
/// marked new when it came in since `seen`; and how many wait for a part.
/// With nothing seen yet nothing is new: `first` says so.
pub fn view(raw: &str, installed: Option<&str>, app: Option<i64>, seen: Parts) -> Option<Value> {
    let v: Value = serde_json::from_str(raw).ok()?;
    let list = v["changes"].as_array()?;
    let record: Value = installed
        .and_then(|t| serde_json::from_str(t).ok())
        .unwrap_or_default();
    let fleet = &record["fleet"];
    let held = Parts {
        app,
        fleet: fleet["committed_at"].as_i64(),
    };
    let first = seen == Parts::default();
    // A part first recorded after the last look: what the look covered is the other's.
    let seen = Parts {
        app: seen.app.or(seen.fleet),
        fleet: seen.fleet.or(seen.app),
    };
    let (mut new, mut wait_app, mut wait_fleet) = (0, 0, 0);
    let mut listed = HashSet::new();
    let mut changes = Vec::new();
    for c in list.iter().take(MAX_CHANGES) {
        let (Some(pr), Some(at), Some(line)) =
            (c["pr"].as_u64(), c["at"].as_i64(), c["line"].as_str())
        else {
            continue;
        };
        if !(0..MAX_TIME).contains(&at) || !listed.insert(pr) {
            continue;
        }
        let touches = |part: &str| {
            c["parts"]
                .as_array()
                .is_some_and(|p| p.iter().any(|x| x == part))
        };
        let (in_app, in_fleet) = (touches("app"), touches("fleet"));
        let has = |part: Option<i64>| part.is_some_and(|t| t >= at);
        let is_new = if in_app || in_fleet {
            // The app last: it is the later to arrive where both are missing.
            if in_app && !has(held.app) {
                wait_app += usize::from(held.app.is_some());
                continue;
            }
            if in_fleet && !has(held.fleet) {
                wait_fleet += usize::from(held.fleet.is_some());
                continue;
            }
            (in_app && !has(seen.app)) || (in_fleet && !has(seen.fleet))
        } else {
            // Docs, tests and CI belong to neither part: in with either.
            if !has(held.newest()) {
                continue;
            }
            !has(seen.newest())
        } && !first;
        new += usize::from(is_new);
        changes.push(json!({
            "pr": pr,
            "at": at,
            "line": crate::ci::clip(line, MAX_CHARS),
            "face": crate::faces::cast(c["face"].as_str()),
            "deps": c["deps"] == true,
            "new": is_new,
        }));
    }
    changes.sort_by_key(|c| std::cmp::Reverse(c["at"].as_i64()));
    let unknown: Vec<&str> = [("app", held.app), ("fleet", held.fleet)]
        .into_iter()
        .filter_map(|(name, at)| at.is_none().then_some(name))
        .collect();
    Some(json!({
        "repo": repo(&v["repo"]),
        "held": held.json(),
        "first": first,
        "new": new,
        "waiting": { "app": wait_app, "fleet": wait_fleet },
        "unknown": unknown,
        "changes": changes,
    }))
}

/// What rides on every phone snapshot: enough for the mark. The list itself is
/// at `/whatsnew.json`.
pub fn phone_part(view: &Value) -> Value {
    if view.is_null() {
        return Value::Null;
    }
    json!({
        "new": view["new"],
        "first": view["first"],
        "mark": view["mark"],
        "held": view["held"],
    })
}

/// Follows the two files, reading each again only when it changed
/// (`bounded::Follow`), and what AJ has seen.
pub struct Follower {
    app: Option<i64>,
    seen: Parts,
    mark: bool,
    files: [Follow; 2],
    texts: [Option<String>; 2],
    view: Option<Value>,
}

impl Follower {
    /// For an app that holds main as of `app`, with `seen` seen, and the
    /// header's mark on or off.
    pub fn new(app: Option<i64>, seen: Parts, mark: bool) -> Self {
        Follower {
            app,
            seen,
            mark,
            files: Default::default(),
            texts: [None, None],
            view: None,
        }
    }

    pub fn seen(&self) -> Parts {
        self.seen
    }

    /// The view now, when it changed since it was last given; null once the
    /// list is gone or unreadable after a view was given.
    pub fn step(&mut self, dir: &Path) -> Option<Value> {
        let mut changed = false;
        for (i, name) in [FILE, INSTALLED].into_iter().enumerate() {
            let Some(read) = self.files[i].look(&dir.join(name), MAX_BYTES) else {
                continue;
            };
            let text = read.ok();
            changed |= text != self.texts[i];
            self.texts[i] = text;
        }
        if !changed {
            return None;
        }
        self.again()
    }

    /// AJ looked at `at`, or at more: the view, when that changed it.
    pub fn look(&mut self, at: Parts) -> Option<Value> {
        self.seen = self.seen.or_later(at);
        self.again()
    }

    /// The header's mark goes on or off.
    pub fn set_mark(&mut self, on: bool) -> Option<Value> {
        self.mark = on;
        self.again()
    }

    fn again(&mut self) -> Option<Value> {
        let [list, installed] = &self.texts;
        let view = list
            .as_deref()
            .and_then(|raw| view(raw, installed.as_deref(), self.app, self.seen))
            .map(|mut v| {
                v["mark"] = Value::Bool(self.mark);
                v
            });
        if view == self.view {
            return None;
        }
        self.view = view;
        Some(self.view.clone().unwrap_or(Value::Null))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::SystemTime;

    fn list() -> String {
        json!({
            "v": 1, "repo": "o/r", "written_at": 1,
            "changes": [
                {"pr": 6, "at": 60, "line": "Both", "parts": ["app", "fleet"], "deps": false, "face": "af_bella"},
                {"pr": 5, "at": 50, "line": "App", "parts": ["app"], "deps": false, "face": "nobody"},
                {"pr": 4, "at": 40, "line": "Fleet", "parts": ["fleet"], "deps": false, "face": null},
                {"pr": 3, "at": 30, "line": "Docs", "parts": [], "deps": false, "face": null},
                {"pr": 2, "at": 20, "line": "Deps", "parts": ["app"], "deps": true, "face": null},
            ],
        })
        .to_string()
    }

    fn installed(at: i64) -> String {
        json!({"v": 1, "fleet": {"commit": "x", "committed_at": at, "installed_at": 99}})
            .to_string()
    }

    fn at(app: impl Into<Option<i64>>, fleet: impl Into<Option<i64>>) -> Parts {
        Parts {
            app: app.into(),
            fleet: fleet.into(),
        }
    }

    /// The pull requests listed, the new ones among them, and the two waiting counts.
    fn seen_as(
        app: Option<i64>,
        fleet: Option<i64>,
        seen: Parts,
    ) -> (Vec<u64>, Vec<u64>, [u64; 2]) {
        let v = view(&list(), fleet.map(installed).as_deref(), app, seen).unwrap();
        let prs = |new: bool| {
            v["changes"]
                .as_array()
                .unwrap()
                .iter()
                .filter(|c| !new || c["new"] == true)
                .map(|c| c["pr"].as_u64().unwrap())
                .collect::<Vec<_>>()
        };
        assert_eq!(v["new"], prs(true).len());
        let w = &v["waiting"];
        (
            prs(false),
            prs(true),
            [w["app"].as_u64().unwrap(), w["fleet"].as_u64().unwrap()],
        )
    }

    #[test]
    fn a_change_is_in_only_once_every_part_it_touches_is_there() {
        // Each part ahead of the other in turn, then both, neither and none known.
        for (app, fleet, listed, waiting) in [
            (Some(60), Some(60), vec![6, 5, 4, 3, 2], [0, 0]),
            (Some(60), Some(40), vec![5, 4, 3, 2], [0, 1]),
            (Some(20), Some(60), vec![4, 3, 2], [2, 0]),
            (Some(10), Some(10), vec![], [3, 1]),
            (None, Some(60), vec![4, 3], [0, 0]),
            (Some(60), None, vec![5, 3, 2], [0, 0]),
            (None, None, vec![], [0, 0]),
        ] {
            let got = seen_as(app, fleet, Parts::default());
            assert_eq!(
                (got.0, got.2),
                (listed, waiting),
                "app {app:?} fleet {fleet:?}"
            );
            assert!(
                got.1.is_empty(),
                "nothing is called new before a first look"
            );
        }
    }

    #[test]
    fn new_is_what_came_in_since_the_last_look_part_by_part() {
        for (seen, new) in [
            (at(60, 60), vec![]),
            (at(20, 60), vec![6, 5]),
            (at(60, 30), vec![6, 4]),
            (at(20, 20), vec![6, 5, 4, 3]),
            // The app could not say what it held at that look.
            (at(None, 40), vec![6, 5]),
        ] {
            assert_eq!(seen_as(Some(60), Some(60), seen).1, new, "{seen:?}");
        }
    }

    #[test]
    fn a_part_that_cannot_say_what_it_holds_is_named() {
        let unknown = |app, fleet: Option<&str>| {
            view(&list(), fleet, app, Parts::default()).unwrap()["unknown"].clone()
        };
        assert_eq!(unknown(None, Some(&installed(60))), json!(["app"]));
        for bad in [None, Some(""), Some("[]"), Some("{\"fleet\": 3}")] {
            assert_eq!(unknown(Some(60), bad), json!(["fleet"]), "{bad:?}");
        }
        assert_eq!(unknown(Some(60), Some(&installed(60))), json!([]));
    }

    #[test]
    fn only_what_the_wall_shows_comes_through() {
        let v = view(&list(), Some(&installed(60)), Some(60), at(1, 1)).unwrap();
        assert_eq!(
            v["changes"][0],
            json!({"pr": 6, "at": 60, "line": "Both", "face": "af_bella", "deps": false, "new": true})
        );
        assert!(v["changes"][1]["face"].is_null(), "no face the cast lacks");
        assert!(v.get("installed_at").is_none(), "nothing shows it");
        assert!(view("{", None, None, Parts::default()).is_none());
        assert!(view("{\"changes\": 3}", None, None, Parts::default()).is_none());
        // A row missing its number, time or line, and a number listed twice.
        let odd = json!({"repo": "o/r/../x", "changes": [
            {"at": 1, "line": "a"}, {"pr": 1, "line": "a"}, {"pr": 1, "at": 1},
            {"pr": 1, "at": 1, "line": "x".repeat(900)}, {"pr": 1, "at": 1, "line": "again"},
        ]});
        let v = view(&odd.to_string(), None, Some(5), Parts::default()).unwrap();
        assert!(v["repo"].is_null());
        assert_eq!(v["changes"].as_array().unwrap().len(), 1);
        let line = v["changes"][0]["line"].as_str().unwrap();
        assert_eq!(line.chars().count(), MAX_CHARS);
    }

    #[test]
    fn a_link_is_only_a_listed_pull_request_of_a_plain_repository() {
        let v = view(&list(), Some(&installed(60)), Some(60), Parts::default()).unwrap();
        assert_eq!(
            link(&v, 6).as_deref(),
            Some("https://github.com/o/r/pull/6")
        );
        assert_eq!(link(&v, 7), None);
        assert_eq!(link(&Value::Null, 6), None);
        for bad in ["o", "o/", "/r", "o/r/x", "o/r?x", "../r", "o/..", "o/r#"] {
            let mut v = v.clone();
            v["repo"] = Value::from(bad);
            assert_eq!(link(&v, 6), None, "{bad}");
        }
    }

    #[test]
    fn a_stamp_is_a_whole_commit_id_and_its_time() {
        let sha = "d415ccbfb2274d73d3f74f83810bd1271aa4bc5b";
        assert_eq!(
            built(Some(&format!("{sha} 1797997398\n"))),
            Some(1797997398)
        );
        for bad in [
            "",
            sha,
            "abc 5",
            &format!("{sha} x"),
            &format!("{sha} 0"),
            &format!("{sha} -4"),
        ] {
            assert_eq!(built(Some(bad)), None, "{bad}");
        }
        assert_eq!(built(None), None);
        let stamp = format!("{sha} 1797997398");
        assert_eq!(version("0.1.0", Some(&stamp)), "0.1.0+d415ccbfb227");
        assert_eq!(version("0.1.0", Some("main 1")), "0.1.0");
        assert_eq!(version("0.1.0", None), "0.1.0");
    }

    #[cfg(unix)]
    #[test]
    fn a_list_that_could_not_be_read_once_is_read_again() {
        use std::os::unix::fs::PermissionsExt;
        let nanos = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("klepsydra-whatsnew-once-{nanos}"));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join(FILE);
        std::fs::write(&path, list()).unwrap();
        let mode = |m| std::fs::set_permissions(&path, std::fs::Permissions::from_mode(m)).unwrap();
        let mut f = Follower::new(Some(300), Parts::default(), true);
        mode(0);
        let unread = std::fs::read(&path).is_err(); // root reads it all the same
        assert_eq!(f.step(&dir).is_none(), unread);
        mode(0o600); // the file's own time stays as it was
        assert_eq!(f.step(&dir).is_some(), unread);
        assert!(f.step(&dir).is_none());
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn the_follower_speaks_only_when_something_changed() {
        let nanos = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("klepsydra-whatsnew-{nanos}"));
        std::fs::create_dir_all(&dir).unwrap();
        let write = |name: &str, text: &str, t: u64| {
            let p = dir.join(name);
            std::fs::write(&p, text).unwrap();
            let f = std::fs::File::options().write(true).open(&p).unwrap();
            f.set_modified(SystemTime::UNIX_EPOCH + std::time::Duration::from_secs(t))
                .unwrap();
        };
        let mut f = Follower::new(Some(60), at(20, 20), true);
        assert_eq!(f.step(&dir), None, "no list, nothing to say");
        write(FILE, &list(), 1);
        let v = f.step(&dir).unwrap();
        assert_eq!((&v["new"], &v["mark"]), (&json!(2), &json!(true)));
        assert_eq!(f.step(&dir), None);
        // The fleet's install alone changes what is in place.
        write(INSTALLED, &installed(60), 1);
        assert_eq!(f.step(&dir).unwrap()["new"], 4);
        // A look at what an older view held leaves the rest new, and takes nothing back.
        assert_eq!(f.look(at(20, 60)).unwrap()["new"], 2);
        assert_eq!(f.look(at(60, 20)).unwrap()["new"], 0);
        assert_eq!(f.look(at(1, None)), None);
        assert_eq!(f.seen(), at(60, 60));
        assert_eq!(f.set_mark(false).unwrap()["mark"], false);
        std::fs::remove_file(dir.join(FILE)).unwrap();
        assert_eq!(f.step(&dir), Some(Value::Null));
        assert_eq!(f.step(&dir), None);
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn the_phones_snapshot_carries_the_mark_and_never_the_list() {
        let v = view(&list(), Some(&installed(60)), Some(60), at(20, 60)).unwrap();
        let part = phone_part(&v);
        assert_eq!(part["new"], 2);
        assert_eq!(part["held"], json!({"app": 60, "fleet": 60}));
        assert!(part.get("changes").is_none());
        assert!(phone_part(&Value::Null).is_null());
    }

    #[test]
    fn unchanged_lists_are_not_opened_again() {
        let dir = crate::scan::tests::Scratch::new("whatsnew-reads");
        dir.write(FILE, &list());
        dir.write(INSTALLED, &installed(20));
        let mut f = Follower::new(Some(60), at(20, 20), true);
        let reads = |f: &Follower| [f.files[0].reads(), f.files[1].reads()];
        assert!(f.step(&dir.0).is_some());
        assert_eq!((f.step(&dir.0), reads(&f)), (None, [1, 1]));
        std::thread::sleep(std::time::Duration::from_millis(30));
        dir.write(INSTALLED, &installed(60));
        assert!(f.step(&dir.0).is_some());
        assert_eq!(reads(&f), [1, 2], "the one that changed, alone");
    }
}
