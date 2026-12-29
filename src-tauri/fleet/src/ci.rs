//! The CI watch's file, `ci.json` in the data folder, as the wall and the phone
//! show it: red runs, Dependabot, and bounded counts for open backlog. The file
//! is written by `fleet/ci_watch.py`; it is read capped, its text capped per
//! field, and links are kept only when they are GitHub Actions runs.

use serde_json::{json, Map, Value};
use std::path::Path;

use crate::bounded::Follow;

/// The file's name in the data folder.
pub const FILE: &str = "ci.json";
/// The most of it read.
const MAX_BYTES: u64 = 1 << 20;
/// The most red runs shown.
const MAX_RED: usize = 20;
/// The most characters kept of any text field.
const MAX_CHARS: usize = 300;
/// The most repository rows the backlog view keeps.
const MAX_BACKLOG_REPOS: usize = 100;
/// A reading older than this says the watch has stopped.
pub const STALE_S: i64 = 15 * 60;

fn text(v: &Value) -> Value {
    match v.as_str() {
        Some(s) => Value::from(clip(s, MAX_CHARS)),
        None => Value::Null,
    }
}

/// `s` in at most `cap` characters: whole when it fits, else cut at the last
/// space before the cap with "…" after it, so a cut never reads as a shorter
/// word or number ("2 of 14" never shows as "2 of 1"). One word longer than
/// the cap is cut inside it, still marked.
pub(crate) fn clip(s: &str, cap: usize) -> String {
    if s.chars().nth(cap).is_none() {
        return s.to_string();
    }
    let keep: String = s.chars().take(cap.saturating_sub(1)).collect();
    // A space right after the kept part means it already ends on a whole word.
    let whole = s
        .chars()
        .nth(keep.chars().count())
        .is_some_and(char::is_whitespace);
    let cut = if whole {
        keep.as_str()
    } else {
        keep.rfind(char::is_whitespace)
            .map_or(keep.as_str(), |i| &keep[..i])
    };
    let cut = cut.trim_end();
    let cut = if cut.is_empty() { keep.as_str() } else { cut };
    format!("{cut}\u{2026}")
}

/// Whether `url` is a run page on github.com.
fn run_link(url: &str) -> bool {
    let rest = url.strip_prefix("https://github.com/");
    rest.is_some_and(|r| {
        let parts: Vec<&str> = r.split('/').collect();
        parts.len() == 5
            && parts[2] == "actions"
            && parts[3] == "runs"
            && parts[4].chars().all(|c| c.is_ascii_digit())
            && !parts[4].is_empty()
            && parts[..2].iter().all(|p| {
                !p.is_empty()
                    && p.chars()
                        .all(|c| c.is_ascii_alphanumeric() || "-_.".contains(c))
            })
    })
}

fn red_run(r: &Value) -> Value {
    let mut out = Map::new();
    for k in ["repo", "workflow", "branch", "conclusion", "at"] {
        out.insert(k.into(), text(&r[k]));
    }
    out.insert(
        "pr".into(),
        r["pr"].as_u64().map_or(Value::Null, Value::from),
    );
    let url = r["url"].as_str().filter(|u| run_link(u));
    out.insert("url".into(), url.map_or(Value::Null, Value::from));
    out.insert(
        "failing".into(),
        json!({ "job": text(&r["failing"]["job"]), "step": text(&r["failing"]["step"]) }),
    );
    let t = &r["triage"];
    out.insert(
        "triage".into(),
        json!({
            "state": text(&t["state"]),
            "cause": text(&t["cause"]),
            "location": text(&t["location"]),
        }),
    );
    Value::Object(out)
}

fn count(v: &Value) -> Value {
    v.as_u64().map_or(Value::Null, Value::from)
}

fn change(v: &Value) -> Value {
    v.as_i64().map_or(Value::Null, Value::from)
}

/// What was opened, closed and merged in 24 hours: whole, or null when any figure is missing.
fn flow(v: &Value) -> Value {
    let mut out = Map::new();
    for k in [
        "issues_opened",
        "issues_closed",
        "prs_opened",
        "prs_merged",
        "prs_closed",
    ] {
        let Some(n) = v[k].as_u64() else {
            return Value::Null;
        };
        out.insert(k.into(), n.into());
    }
    Value::Object(out)
}

/// One repo's counts, with its own 24-hour changes only while the TRENDS as a whole can be trusted.
/// `behind_minutes` is the age of counts kept from an earlier pass, null for counts of this one;
/// `flow_behind_minutes` is the same for its 24-hour figures.
fn backlog_repo(r: &Value, trends: bool) -> Option<Value> {
    let repo = r["repo"].as_str().filter(|s| !s.is_empty())?;
    let issues = r["issues"].as_u64()?;
    let prs = r["prs"].as_u64()?;
    let by = |k: &str| if trends { change(&r[k]) } else { Value::Null };
    let age = |k: &str| r[k].as_u64().filter(|s| *s > 0).map(|s| (s / 60).max(1));
    Some(json!({
        "repo": text(&Value::from(repo)), "full_name": crate::whatsnew::repo(&r["full_name"]),
        "issues": issues, "prs": prs,
        "issues_change": by("issues_change"), "prs_change": by("prs_change"),
        "flow_24h": flow(&r["flow_24h"]),
        "behind_minutes": age("behind_s"), "flow_behind_minutes": age("flow_behind_s"),
        "late": r["late"] == true,
    }))
}

/// The backlog of `ci.json`; of the repos `errors` says the pass could not read, those with no
/// earlier count to show are `unread_repos`.
fn backlog(v: &Value, errors: &Value) -> Option<Value> {
    v.as_object()?;
    let has_row = |name: &Value| {
        let rows = v["repos"].as_array();
        rows.is_some_and(|all| all.iter().any(|r| text(&r["repo"]) == *name))
    };
    let unread_repos: Vec<Value> = errors
        .as_array()
        .map(|all| {
            all.iter()
                .map(|e| text(&e["repo"]))
                .filter(|name| name.as_str().is_some_and(|s| !s.is_empty()) && !has_row(name))
                .take(MAX_BACKLOG_REPOS)
                .collect()
        })
        .unwrap_or_default();
    let changes = &v["changes"];
    let unread = count(&v["unread"]);
    let repo_incomplete = unread.as_u64().unwrap_or(0) > 0;
    let totals_known = ["issues", "prs", "queue", "yours"]
        .iter()
        .all(|k| v[*k].as_u64().is_some());
    let complete = v["complete"]
        .as_bool()
        .unwrap_or(!repo_incomplete && totals_known)
        && !repo_incomplete
        && totals_known;
    let incomplete = !complete;
    let repos: Vec<Value> = v["repos"]
        .as_array()
        .map(|rows| {
            rows.iter()
                .filter_map(|r| backlog_repo(r, complete))
                .take(MAX_BACKLOG_REPOS)
                .collect()
        })
        .unwrap_or_default();
    let changes = if incomplete {
        json!({"issues": null, "prs": null, "queue": null, "yours": null, "window_s": null})
    } else {
        json!({
            "issues": change(&changes["issues"]),
            "prs": change(&changes["prs"]),
            "queue": change(&changes["queue"]),
            "yours": change(&changes["yours"]),
            "window_s": count(&changes["window_s"]),
        })
    };
    Some(json!({
        "issues": if repo_incomplete { Value::Null } else { count(&v["issues"]) },
        "prs": if repo_incomplete { Value::Null } else { count(&v["prs"]) },
        "queue": count(&v["queue"]),
        "yours": count(&v["yours"]),
        "unread": unread,
        "unread_repos": unread_repos,
        "complete": complete,
        "changes": changes,
        "flow_24h": if repo_incomplete { Value::Null } else { flow(&v["flow_24h"]) },
        "repos": repos,
    }))
}

/// The view of a `ci.json` text at time `now`: the red runs, the Dependabot
/// count, how many repos could not be read, and whether the reading is stale.
pub fn view(raw: &str, now: i64) -> Option<Value> {
    let v: Value = serde_json::from_str(raw).ok()?;
    let observed = v["observed_at"].as_i64()?;
    let age_s = now.saturating_sub(observed).max(0);
    let red: Vec<Value> = v["red"]
        .as_array()
        .map(|a| a.iter().take(MAX_RED).map(red_run).collect())
        .unwrap_or_default();
    Some(json!({
        "observed_at": observed,
        "age_minutes": age_s / 60,
        "stale": age_s > STALE_S,
        "repos": v["repos"].as_u64().unwrap_or(0),
        "red": red,
        "dependabot": v["dependabot"].as_array().map_or(0, Vec::len),
        "unread": v["errors"].as_array().map_or(0, Vec::len),
        "backlog": v.get("backlog").and_then(|b| backlog(b, &v["errors"])),
    }))
}

/// The view as the phone gets it: its Open work table links nowhere, names no unread
/// repo and has no 24-hour figures, so none of those leaves the PC.
pub fn for_phone(view: &Value) -> Value {
    let mut view = view.clone();
    if let Some(backlog) = view.get_mut("backlog").and_then(Value::as_object_mut) {
        backlog.remove("unread_repos");
        backlog.remove("flow_24h");
        let rows = backlog.get_mut("repos").and_then(Value::as_array_mut);
        for row in rows.into_iter().flatten().filter_map(Value::as_object_mut) {
            row.remove("full_name");
            row.remove("flow_24h");
            row.remove("flow_behind_minutes");
        }
    }
    view
}

/// The page on GitHub that lists `repo`'s open `list` ("issues" or "pulls"), when
/// `view` counts that repo and says which one it is.
pub fn open_list(view: &Value, repo: &str, list: &str) -> Option<String> {
    let list = ["issues", "pulls"].into_iter().find(|l| *l == list)?;
    let row = view["backlog"]["repos"]
        .as_array()?
        .iter()
        .find(|r| r["repo"].as_str() == Some(repo))?;
    let name = crate::whatsnew::repo(&row["full_name"])?;
    Some(format!("https://github.com/{name}/{list}"))
}

/// Follows a report file in the data folder that carries an `observed_at`
/// (`ci.json` by default, `fleet-health.json` for the fleet's health),
/// reading it again only when it changed (`bounded::Follow`); in between, only
/// its staleness is worked out again.
pub struct Follower {
    file: &'static str,
    make: fn(&str, i64) -> Option<Value>,
    follow: Follow,
    view: Option<Value>,
}

impl Default for Follower {
    fn default() -> Self {
        Self::of(FILE, view)
    }
}

impl Follower {
    /// A follower of `file`, whose text `make` turns into the view at a time.
    pub fn of(file: &'static str, make: fn(&str, i64) -> Option<Value>) -> Self {
        Follower {
            file,
            make,
            follow: Follow::default(),
            view: None,
        }
    }

    /// The view when the file or its staleness changed since the last step;
    /// null once the file is gone or unreadable after a view was sent.
    pub fn step(&mut self, dir: &Path, now: i64) -> Option<Value> {
        let Some(read) = self.follow.look(&dir.join(self.file), MAX_BYTES) else {
            let view = self.view.as_mut()?;
            let observed = view["observed_at"].as_i64().unwrap_or(now);
            let age_s = now.saturating_sub(observed).max(0);
            let age_minutes = age_s / 60;
            let stale = age_s > STALE_S;
            // Only a view that shows its age (the CI view; not the health view
            // that shares this follower) is sent again as a stale age grows.
            let shows_age = view.get("age_minutes").is_some();
            let age_changed =
                shows_age && stale && view["age_minutes"].as_i64() != Some(age_minutes);
            if view["stale"] == stale && !age_changed {
                return None;
            }
            view["stale"] = Value::Bool(stale);
            if shows_age {
                view["age_minutes"] = Value::from(age_minutes);
            }
            return Some(view.clone());
        };
        let view = read.ok().and_then(|raw| (self.make)(&raw, now));
        // Nothing to say before anything was ever shown.
        if view == self.view {
            return None;
        }
        self.view.clone_from(&view);
        Some(view.unwrap_or(Value::Null))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::SystemTime;

    fn flow_of(n: u64) -> Value {
        json!({"issues_opened": n, "issues_closed": 1, "prs_opened": 2, "prs_merged": 3, "prs_closed": 0})
    }

    fn sample() -> Value {
        json!({
            "v": 1, "observed_at": 1000, "repos": 14,
            "red": [{
                "repo": "pharos", "workflow": "CI", "branch": "main", "pr": null,
                "run_id": 5, "url": "https://github.com/ajbarea/pharos/actions/runs/5",
                "conclusion": "failure", "at": "2026-10-29T03:00:00Z",
                "failing": {"job": "test", "step": "pytest"},
                "triage": {"state": "done", "cause": "a test fails", "location": "a.py:3",
                           "summary": "s", "report": "/home/aj/x/report.md"}
            }],
            "dependabot": [{}, {}], "errors": [],
            "backlog": {
                "issues": 11, "prs": 4, "queue": 3, "yours": 1, "unread": 0,
                "complete": true,
                "changes": {"issues": -1, "prs": 2, "queue": 0, "yours": -3, "window_s": 86460},
                "flow_24h": flow_of(5),
                "repos": [
                    {"repo": "pharos", "full_name": "ajbarea/pharos", "issues": 2, "prs": 1, "issues_change": -1, "prs_change": 1, "flow_24h": flow_of(5), "behind_s": 0, "flow_behind_s": 200, "late": false, "discard": "not forwarded"},
                    {"repo": "keryx", "issues": 9, "prs": 3, "issues_change": "4"},
                ],
                "discard": "not forwarded"
            }
        })
    }

    #[test]
    fn what_the_board_reads_of_the_report_reaches_neither_the_wall_nor_the_phone() {
        let mut raw = sample();
        let before = view(&raw.to_string(), 1100).unwrap();
        raw["pulls"] = json!([{"full_name": "mara/birdsong", "pr": 7, "ci": "passed"}]);
        raw["merged"] = json!([{"full_name": "mara/birdsong", "pr": 6, "title": "A quick list",
            "result": "0.4 s", "merged_at": 900, "bot": false}]);
        let after = view(&raw.to_string(), 1100).unwrap();
        assert_eq!(after, before);
        assert_eq!(for_phone(&after), for_phone(&before));
    }

    #[test]
    fn a_red_run_comes_through_with_only_what_the_wall_shows() {
        let v = view(&sample().to_string(), 1100).unwrap();
        assert_eq!(v["repos"], 14);
        assert_eq!(v["dependabot"], 2);
        assert_eq!(v["unread"], 0);
        assert_eq!(v["stale"], false);
        assert_eq!(v["age_minutes"], 1);
        assert_eq!(
            v["backlog"],
            json!({
                "issues": 11, "prs": 4, "queue": 3, "yours": 1,
                "unread": 0,
                "unread_repos": [],
                "complete": true,
                "changes": {"issues": -1, "prs": 2, "queue": 0, "yours": -3, "window_s": 86460},
                "flow_24h": flow_of(5),
                "repos": [
                    {"repo": "pharos", "full_name": "ajbarea/pharos", "issues": 2, "prs": 1, "issues_change": -1, "prs_change": 1, "flow_24h": flow_of(5), "behind_minutes": null, "flow_behind_minutes": 3, "late": false},
                    {"repo": "keryx", "full_name": null, "issues": 9, "prs": 3, "issues_change": null, "prs_change": null, "flow_24h": null, "behind_minutes": null, "flow_behind_minutes": null, "late": false},
                ]
            })
        );
        let r = &v["red"][0];
        assert_eq!(r["url"], "https://github.com/ajbarea/pharos/actions/runs/5");
        assert_eq!(r["failing"]["step"], "pytest");
        assert_eq!(r["triage"]["location"], "a.py:3");
        assert!(
            r["triage"].get("report").is_none(),
            "a local path never reaches the phone"
        );
    }

    #[test]
    fn a_partial_backlog_hides_fleet_totals_and_all_trends() {
        let mut s = sample();
        s["errors"] = json!([{"repo": "phalanx-fl", "error": "TimeoutError: read timed out"}, {"error": "no name"}]);
        s["backlog"]["unread"] = Value::from(1);

        let backlog = view(&s.to_string(), 1100).unwrap()["backlog"].clone();

        assert_eq!(backlog["unread"], 1);
        assert_eq!(
            backlog["unread_repos"],
            json!(["phalanx-fl"]),
            "its name, never the error"
        );
        assert_eq!(backlog["complete"], false);
        assert!(
            backlog["repos"][0]["issues_change"].is_null(),
            "a repo's own too"
        );
        assert_eq!(backlog["repos"][0]["issues"], 2);
        assert!(backlog["issues"].is_null());
        assert!(backlog["prs"].is_null());
        assert!(backlog["flow_24h"].is_null());
        for key in ["issues", "prs", "queue", "yours", "window_s"] {
            assert!(backlog["changes"][key].is_null(), "{key}");
        }
    }

    #[test]
    fn a_repo_missed_this_pass_keeps_its_row_its_age_and_the_totals() {
        let mut s = sample();
        s["errors"] = json!([{"repo": "pharos", "error": "TimeoutError: read timed out"}]);
        for (behind, minutes) in [(59, 1), (150, 2), (7200, 120)] {
            s["backlog"]["repos"][0]["behind_s"] = Value::from(behind);
            s["backlog"]["repos"][0]["late"] = Value::Bool(behind > 600);
            let backlog = view(&s.to_string(), 1100).unwrap()["backlog"].clone();
            assert_eq!(backlog["repos"][0]["behind_minutes"], minutes);
            assert_eq!(backlog["repos"][0]["late"], behind > 600);
            assert_eq!(backlog["repos"][0]["flow_24h"], flow_of(5));
            assert_eq!(backlog["issues"], 11);
            assert_eq!(backlog["unread_repos"], json!([]), "it has a count");
        }
    }

    #[test]
    fn a_24_hour_figure_that_is_missing_or_no_count_leaves_none_of_them() {
        for bad in [Value::Null, Value::from(-1), Value::from("3")] {
            let mut s = sample();
            s["backlog"]["flow_24h"]["prs_merged"] = bad.clone();
            s["backlog"]["repos"][0]["flow_24h"]["prs_merged"] = bad;
            let backlog = view(&s.to_string(), 1100).unwrap()["backlog"].clone();
            assert!(backlog["flow_24h"].is_null());
            assert!(backlog["repos"][0]["flow_24h"].is_null());
            assert_eq!(backlog["repos"][0]["issues"], 2);
        }
    }

    #[test]
    fn a_repos_open_lists_are_named_only_from_the_view() {
        let v = view(&sample().to_string(), 1100).unwrap();
        assert_eq!(
            open_list(&v, "pharos", "issues").as_deref(),
            Some("https://github.com/ajbarea/pharos/issues")
        );
        assert_eq!(
            open_list(&v, "pharos", "pulls").as_deref(),
            Some("https://github.com/ajbarea/pharos/pulls")
        );
        assert_eq!(
            open_list(&v, "pharos", "settings"),
            None,
            "only the two lists"
        );
        assert_eq!(open_list(&v, "keryx", "issues"), None, "no owner, no guess");
        assert_eq!(
            open_list(&v, "elsewhere", "issues"),
            None,
            "not in the view"
        );
        assert_eq!(open_list(&Value::Null, "pharos", "issues"), None);
    }

    #[test]
    fn a_full_name_that_is_no_github_repo_is_dropped() {
        for bad in ["pharos", "a/b/c", "../x", "a/b?q", "a b/c", "a/"] {
            let mut s = sample();
            s["backlog"]["repos"][0]["full_name"] = Value::from(bad);
            let v = view(&s.to_string(), 1100).unwrap();
            assert!(v["backlog"]["repos"][0]["full_name"].is_null(), "{bad}");
            assert_eq!(open_list(&v, "pharos", "issues"), None, "{bad}");
        }
    }

    #[test]
    fn the_phone_gets_no_owner_and_no_unread_name() {
        let mut s = sample();
        s["errors"] = json!([{"repo": "phalanx-fl"}]);
        s["backlog"]["unread"] = Value::from(1);
        let full = view(&s.to_string(), 1100).unwrap();
        let cut = for_phone(&full);
        assert!(full["backlog"]["repos"][0]["full_name"].is_string());
        for row in cut["backlog"]["repos"].as_array().unwrap() {
            assert!(row.get("full_name").is_none() && row.get("flow_24h").is_none());
            assert!(row.get("flow_behind_minutes").is_none());
        }
        assert!(cut["backlog"].get("unread_repos").is_none());
        assert!(cut["backlog"].get("flow_24h").is_none());
        assert_eq!(cut["backlog"]["unread"], 1);
        assert_eq!(cut["red"], full["red"]);
        assert_eq!(for_phone(&Value::Null), Value::Null);
    }

    #[test]
    fn a_legacy_backlog_without_a_completeness_marker_is_still_supported() {
        let mut s = sample();
        s["backlog"].as_object_mut().unwrap().remove("complete");

        let backlog = view(&s.to_string(), 1100).unwrap()["backlog"].clone();

        assert_eq!(backlog["complete"], true);
        assert_eq!(backlog["changes"]["window_s"], 86460);
    }

    #[test]
    fn a_backlog_without_repo_totals_is_incomplete_even_with_nothing_unread() {
        let mut s = sample();
        s["backlog"]["issues"] = Value::Null;

        let backlog = view(&s.to_string(), 1100).unwrap()["backlog"].clone();

        assert_eq!(backlog["complete"], false);
        assert!(backlog["changes"]["issues"].is_null());
    }

    #[test]
    fn a_legacy_backlog_with_a_missing_briefing_count_is_incomplete() {
        let mut s = sample();
        s["backlog"].as_object_mut().unwrap().remove("complete");
        s["backlog"]["queue"] = Value::Null;

        let backlog = view(&s.to_string(), 1100).unwrap()["backlog"].clone();

        assert_eq!(backlog["complete"], false);
        assert_eq!(backlog["issues"], 11);
        for key in ["issues", "prs", "queue", "yours", "window_s"] {
            assert!(backlog["changes"][key].is_null(), "{key}");
        }
    }

    #[test]
    fn an_unread_briefing_keeps_repo_totals_but_hides_all_trends() {
        let mut s = sample();
        s["backlog"]["complete"] = Value::Bool(false);

        let backlog = view(&s.to_string(), 1100).unwrap()["backlog"].clone();

        assert_eq!(backlog["complete"], false);
        assert_eq!(backlog["issues"], 11);
        assert_eq!(backlog["prs"], 4);
        for key in ["issues", "prs", "queue", "yours", "window_s"] {
            assert!(backlog["changes"][key].is_null(), "{key}");
        }
    }

    #[test]
    fn only_a_github_run_link_is_kept() {
        for (url, kept) in [
            ("https://github.com/o/r/actions/runs/12", true),
            ("http://github.com/o/r/actions/runs/12", false),
            ("https://github.com.evil/o/r/actions/runs/12", false),
            ("https://github.com/o/r/actions/runs/12/x", false),
            ("javascript:alert(1)", false),
            ("https://github.com/o/r/pull/3", false),
        ] {
            assert_eq!(run_link(url), kept, "{url}");
        }
    }

    #[test]
    fn long_text_is_capped_and_a_flood_of_runs_is_cut() {
        let mut s = sample();
        s["red"][0]["triage"]["cause"] = Value::from("x".repeat(5000));
        let one = s["red"][0].clone();
        s["red"] = Value::Array(vec![one; 50]);
        let v = view(&s.to_string(), 1000).unwrap();
        assert_eq!(v["red"].as_array().unwrap().len(), MAX_RED);
        let cause = v["red"][0]["triage"]["cause"].as_str().unwrap();
        assert_eq!(cause.chars().count(), MAX_CHARS);
        assert!(cause.ends_with('\u{2026}'), "a cut is marked");
    }

    #[test]
    fn a_long_cause_is_cut_at_a_word_and_marked() {
        // A real 319-char cause: a cut inside "2 of 14" would read "2 of 1".
        let cause = r#"The hook git-command parser under benchmark (`parse`) splits commands wrongly: on TYPICAL_COMMANDS the 5th group's head is '\x00(' instead of 'uv' (looks like an internal NUL placeholder for a `$(`/subshell token leaking into the output), and on LONG_LINE it returns 799 groups instead of 400. 2 of 14 bench tests fail."#;
        let mut s = sample();
        s["red"][0]["triage"]["cause"] = Value::from(cause);
        let v = view(&s.to_string(), 1000).unwrap();
        let got = v["red"][0]["triage"]["cause"].as_str().unwrap();
        assert!(cause.chars().count() > MAX_CHARS);
        assert!(got.chars().count() <= MAX_CHARS, "{}", got.chars().count());
        assert!(got.ends_with('\u{2026}'));
        let body = got.trim_end_matches('\u{2026}');
        assert!(cause.starts_with(body), "a prefix of the cause");
        let next = cause[body.len()..].chars().next();
        assert!(
            next.is_some_and(char::is_whitespace),
            "cut at a word: {got}"
        );
        assert!(
            !got.contains("2 of 1\u{2026}") && !got.contains("2 of 1 "),
            "{got}"
        );
    }

    #[test]
    fn clip_keeps_short_text_and_cuts_one_long_word_inside_it() {
        assert_eq!(clip("all green", 300), "all green");
        assert_eq!(clip(&"a".repeat(300), 300), "a".repeat(300));
        assert_eq!(clip("", 300), "");
        assert_eq!(
            clip(&"x".repeat(301), 300),
            format!("{}\u{2026}", "x".repeat(299))
        );
        // The last whole word fits exactly before the mark.
        assert_eq!(clip("ab cd ef", 6), "ab cd\u{2026}");
        assert_eq!(clip("ab cdef", 6), "ab\u{2026}");
        // Runs of space before the cut leave none before the mark; a lone
        // leading space never leaves the mark alone.
        assert_eq!(clip("ab \ncdef", 6), "ab\u{2026}");
        assert_eq!(clip(" abcdefgh", 6), " abcd\u{2026}");
        // Multibyte text is counted in characters and never split inside one.
        assert_eq!(
            clip("\u{e9}\u{e9} \u{e9}\u{e9}\u{e9}", 4),
            "\u{e9}\u{e9}\u{2026}"
        );
    }

    #[test]
    fn an_old_reading_is_stale_and_a_bad_file_is_no_view() {
        let stale_reading = view(&sample().to_string(), 1000 + STALE_S + 1).unwrap();
        assert_eq!(stale_reading["stale"], true);
        assert_eq!(stale_reading["age_minutes"], 15);
        assert!(view("{not json", 0).is_none());
        assert!(view("{}", 0).is_none(), "no observed_at");
    }

    #[test]
    fn a_backlog_from_an_older_ci_file_is_absent() {
        let mut s = sample();
        s.as_object_mut().unwrap().remove("backlog");
        assert!(view(&s.to_string(), 1100).unwrap()["backlog"].is_null());
    }

    #[test]
    fn the_follower_sends_only_changes() {
        let nanos = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("klepsydra-ci-{nanos}"));
        std::fs::create_dir_all(&dir).unwrap();
        let mut f = Follower::default();
        assert_eq!(
            f.step(&dir, 1000),
            None,
            "no file and nothing sent before: no change"
        );
        std::fs::write(dir.join(FILE), sample().to_string()).unwrap();
        assert!(f.step(&dir, 1000).is_some());
        assert_eq!(f.step(&dir, 1001), None, "unchanged");
        let stale = f.step(&dir, 1000 + STALE_S + 1).unwrap();
        assert_eq!(stale["stale"], true, "going stale is a change");
        assert_eq!(stale["age_minutes"], 15);
        let older = f.step(&dir, 1000 + STALE_S + 61).unwrap();
        assert_eq!(older["age_minutes"], 16, "stale age advances by minute");
        std::fs::remove_file(dir.join(FILE)).unwrap();
        assert_eq!(
            f.step(&dir, 1000).unwrap(),
            Value::Null,
            "the file gone clears the view"
        );
        let _ = std::fs::remove_dir(&dir);
    }

    #[test]
    fn an_unchanged_report_is_not_opened_again() {
        let dir = crate::scan::tests::Scratch::new("ci-reads");
        dir.write(FILE, &sample().to_string());
        let mut f = Follower::default();
        assert!(f.step(&dir.0, 1000).is_some());
        assert_eq!(f.step(&dir.0, 1000 + STALE_S + 1).unwrap()["stale"], true);
        assert_eq!(f.follow.reads(), 1, "its age is worked out without a read");
        // Rewritten with the same length and write time: its stamp tells.
        let path = dir.0.join(FILE);
        let t = std::fs::metadata(&path).unwrap().modified().unwrap();
        let other = sample().to_string().replace("pharos", "pharoz");
        std::thread::sleep(std::time::Duration::from_millis(30));
        dir.write("ci.tmp", &other);
        let w = std::fs::File::options()
            .write(true)
            .open(dir.0.join("ci.tmp"));
        w.unwrap().set_modified(t).unwrap();
        std::fs::rename(dir.0.join("ci.tmp"), &path).unwrap();
        let v = f.step(&dir.0, 1000).unwrap();
        assert_eq!(
            (&v["red"][0]["repo"], f.follow.reads()),
            (&json!("pharoz"), 2)
        );
    }
}
