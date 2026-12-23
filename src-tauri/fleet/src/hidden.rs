//! The accounts the meter leaves out (Settings, Accounts, "Show on the
//! meter"), kept in prefs.json as a list of account ids. It is a list of what
//! is hidden, so a new account starts visible. Display only: what decides
//! work (the route, a launch on a spent account) reads every account.

use serde_json::{Map, Value};

use crate::usage::account_name;

/// prefs.json's key.
pub const KEY: &str = "meter_hidden";

/// The hidden accounts' ids, sorted, each once. None for a missing or odd
/// list, and an entry that is no account id is left out.
pub fn of(prefs: Option<&Map<String, Value>>) -> Vec<String> {
    ids(prefs.and_then(|p| p.get(KEY)))
}

/// The ids in `list`, as [`with`] saves it.
pub fn ids(list: Option<&Value>) -> Vec<String> {
    let mut out: Vec<String> = list
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .filter(|id| account_name(id))
        .map(String::from)
        .collect();
    out.sort();
    out.dedup();
    out
}

/// The list to save once `account` is shown (`on`) or hidden, from the list
/// saved now.
pub fn with(saved: Option<&Value>, account: &str, on: bool) -> Value {
    let mut now = ids(saved);
    now.retain(|id| id != account);
    if !on {
        now.push(account.to_string());
        now.sort();
    }
    Value::from(now)
}

/// Mark the readings of `hidden` accounts, for the phone wall: its page leaves
/// them out of its gauges after it has worked out the route, as the meter does.
pub fn mark(readings: &mut [Value], hidden: &[String]) {
    for r in readings.iter_mut().filter_map(Value::as_object_mut) {
        let on = r
            .get("account")
            .and_then(Value::as_str)
            .is_some_and(|a| hidden.iter().any(|h| h == a));
        r.insert("hidden".into(), Value::Bool(on));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn a_new_account_starts_visible_and_an_odd_list_hides_nothing() {
        assert!(of(None).is_empty(), "prefs.json unreadable");
        for odd in [
            json!({}),
            json!({ "meter_hidden": null }),
            json!({ "meter_hidden": "agy-primary" }),
            json!({ "meter_hidden": { "agy-primary": true } }),
            json!({ "meter_hidden": [3, null, "", "-x", "../up", "a b", "a@b.c"] }),
        ] {
            assert!(of(odd.as_object()).is_empty(), "{odd}");
        }
        let some = json!({ "meter_hidden": ["copilot-primary", 3, "agy-primary", "agy-primary"] });
        assert_eq!(of(some.as_object()), ["agy-primary", "copilot-primary"]);
    }

    #[test]
    fn each_switch_changes_its_own_account_and_no_other() {
        let one = with(None, "b", false);
        assert_eq!(one, json!(["b"]));
        let two = with(Some(&one), "a", false);
        assert_eq!(two, json!(["a", "b"]));
        assert_eq!(with(Some(&two), "a", false), two, "hidden twice is once");
        assert_eq!(with(Some(&two), "a", true), json!(["b"]));
        assert_eq!(with(Some(&two), "c", true), two, "shown already");
        assert_eq!(
            with(Some(&json!("odd")), "a", false),
            json!(["a"]),
            "an odd list is replaced"
        );
    }

    #[test]
    fn every_reading_of_a_hidden_account_is_marked_and_no_reading_is_dropped() {
        let mut readings = vec![
            json!({ "account": "a", "session": "1" }),
            json!({ "account": "b", "hidden": true }),
            json!({ "account": "a", "session": "2" }),
            json!({ "session": "no account" }),
            json!("odd"),
        ];
        mark(&mut readings, &["a".into()]);
        let marks: Vec<_> = readings.iter().map(|r| r["hidden"].clone()).collect();
        assert_eq!(
            marks,
            [
                json!(true),
                json!(false),
                json!(true),
                json!(false),
                json!(null)
            ],
            "a file's own word for it counts for nothing"
        );
    }

    #[test]
    fn a_hidden_account_at_its_limit_is_still_known_to_be_spent() {
        let read = |account: &str| {
            json!({"account": account, "written_at": 900, "observed_at": 900,
                   "windows": {"five_hour": {"used_percentage": 100, "resets_at": 2000}}})
        };
        let mut all = vec![read("a"), read("b")];
        mark(&mut all, &["a".to_owned()]);
        for account in ["a", "b"] {
            assert_eq!(
                crate::usage::spent_until(&all, account, 1000),
                Some(2000),
                "{account}: a start on it is still refused"
            );
        }
    }

    /// The limit alerts and the routing are the fleet's own scripts and the
    /// launcher, and none of them reads which accounts the meter hides.
    #[test]
    fn nothing_that_alerts_routes_or_launches_reads_the_hidden_list() {
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        let mut read = 0;
        for dir in ["fleet", "hooks"] {
            for entry in std::fs::read_dir(root.join(dir)).unwrap().flatten() {
                if let Ok(text) = std::fs::read_to_string(entry.path()) {
                    read += 1;
                    assert!(!text.contains(KEY), "{}", entry.path().display());
                }
            }
        }
        assert!(read > 20, "the scripts were found: {read}");
        let launch = std::fs::read_to_string(root.join("src-tauri/src/launch.rs")).unwrap();
        assert!(!launch.contains("hidden::") && !launch.contains(KEY));
    }
}
