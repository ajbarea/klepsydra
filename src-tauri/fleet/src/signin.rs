//! Signing in from Settings' Accounts rows (#972): what the launcher's sign-in
//! verbs (hooks/klepsydra-signin.sh) say, cut to the fields the page shows, and
//! the state the rows are drawn from. The tools sign in by themselves, between
//! the browser and their own process; klepsydra holds no password, token or
//! credentials file. A page's address and a one-time code pass through here
//! while a sign-in waits, in memory only: never a log, a file or the phone wall.

use std::collections::BTreeMap;

use serde_json::{json, Map, Value};

use crate::usage::account_name;

/// The tools a row may be for, as the launcher names them.
const TOOLS: [&str; 4] = ["claude", "agy", "gh", "copilot"];
/// The year 5138: a time past it is no login's end, and a page cannot draw one far past it.
const MAX_AT: i64 = 100_000_000_000;
/// How a row may stand. "unknown" is "could not be checked", never "out".
const STATES: [&str; 6] = ["missing", "out", "in", "expired", "other", "unknown"];
/// How a sign-in may end.
const ENDS: [&str; 8] = [
    "in",
    "other",
    "twin",
    "unchecked",
    "failed",
    "cancelled",
    "timeout",
    "missing",
];
/// Where GitHub takes a one-time code (docs.github.com, "Authorizing OAuth apps").
const DEVICE_PAGE: &str = "https://github.com/login/device";

/// The tool of row `key`: `agy`, `gh`, `copilot`, or `claude-` and 12 hex
/// digits naming a config folder. None for anything else, so nothing but a
/// known key reaches the launcher.
pub fn tool_of(key: &str) -> Option<&'static str> {
    if let Some(folder) = key.strip_prefix("claude-") {
        let hex = |b: u8| b.is_ascii_digit() || (b'a'..=b'f').contains(&b);
        return (folder.len() == 12 && folder.bytes().all(hex)).then_some("claude");
    }
    TOOLS.into_iter().find(|t| *t == key && *t != "claude")
}

/// Whether `who` may name the account to sign out of `tool`'s row, as the page
/// asked about it: a Claude account's id, a GitHub login, or "-" for none known.
pub fn who_ok(tool: &str, who: &str) -> bool {
    match tool {
        "gh" => {
            who.len() <= 64
                && who.starts_with(|c: char| c.is_ascii_alphanumeric())
                && who
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
        }
        "claude" => who == "-" || account_name(who),
        _ => who == "-",
    }
}

/// Whether `line` is the tool asking for a page that is not its vendor's: it does not open, and the log says that much.
pub fn refused(tool: &str, line: &str) -> bool {
    line.strip_prefix("open\t")
        .is_some_and(|url| !page_ok(tool, url.trim_end_matches(['\r', '\n'])))
}

fn word(v: Option<&Value>, max: usize) -> Option<&str> {
    v.and_then(Value::as_str)
        .filter(|s| !s.is_empty() && s.chars().count() <= max && !s.chars().any(char::is_control))
}

/// One row cut to what the page shows; none for one that is no row.
fn row(v: &Value) -> Option<Value> {
    let key = v.get("key")?.as_str()?;
    let tool = tool_of(key).filter(|t| v.get("tool").and_then(Value::as_str) == Some(t))?;
    let state = v.get("state")?.as_str().filter(|s| STATES.contains(s))?;
    let mut out = Map::new();
    out.insert("key".into(), key.into());
    out.insert("tool".into(), tool.into());
    out.insert("state".into(), state.into());
    if let Some(f) = word(v.get("folder"), 200) {
        out.insert("folder".into(), f.into());
    }
    if let Some(a) = word(v.get("account"), 64).filter(|a| account_name(a)) {
        out.insert("account".into(), a.into());
    }
    let plan = |p: &&str| p.bytes().all(|b| b.is_ascii_lowercase() || b == b'_');
    if let Some(p) = word(v.get("plan"), 24).filter(plan) {
        out.insert("plan".into(), p.into());
    }
    if let Some(e) = v
        .get("ends")
        .and_then(Value::as_i64)
        .filter(|e| (1..MAX_AT).contains(e))
    {
        out.insert("ends".into(), e.into());
    }
    if v.get("via").and_then(Value::as_str) == Some("gh") {
        out.insert("via".into(), "gh".into());
    }
    if v.get("old") == Some(&Value::Bool(true)) {
        out.insert("old".into(), true.into());
    }
    Some(Value::Object(out))
}

/// The rows in `answer`, the launcher's to `signins`. One from before this app knows no such verb.
pub fn answered(answer: Result<String, String>) -> Result<Vec<Value>, String> {
    match answer {
        Ok(line) => rows(&line),
        Err(why) if why.starts_with("usage: klepsydra-launch.sh") => {
            Err("The launcher is older than this app. Run: fleet install".into())
        }
        Err(why) => Err(why),
    }
}

/// The rows in the launcher's answer to `signins`. The error quotes none of it.
pub fn rows(line: &str) -> Result<Vec<Value>, String> {
    serde_json::from_str::<Value>(line)
        .ok()
        .filter(|v| v.get("v").and_then(Value::as_i64) == Some(1))
        .and_then(|v| v.get("rows")?.as_array().cloned())
        .map(|all| all.iter().filter_map(row).collect())
        .ok_or_else(|| {
            "The launcher's sign-in list could not be read. Run fleet install to update it.".into()
        })
}

/// Whether `url` is a page `tool` signs in on: an https address on one of its
/// company's own hosts, or GitHub's page for one-time codes. A tool that is not
/// what it seems can open nothing else.
pub fn page_ok(tool: &str, url: &str) -> bool {
    if !crate::needs::safe_url(url) {
        return false;
    }
    let hosts: &[&str] = match tool {
        "claude" => &[
            "claude.com",
            "claude.ai",
            "platform.claude.com",
            "console.anthropic.com",
        ],
        "agy" => &["accounts.google.com", "antigravity.google"],
        "gh" | "copilot" => return url == DEVICE_PAGE,
        _ => return false,
    };
    let rest = url.strip_prefix("https://").unwrap_or_default();
    let host = rest.split(['/', '?', '#']).next().unwrap_or_default();
    hosts.contains(&host)
}

/// GitHub's one-time code, `AB12-CD34`.
fn code_ok(code: &str) -> bool {
    code.len() == 9
        && code.bytes().enumerate().all(|(i, b)| match i {
            4 => b == b'-',
            _ => b.is_ascii_uppercase() || b.is_ascii_digit(),
        })
}

/// A sign-in on its way.
#[derive(Default)]
struct Going {
    /// Which start this is: an old one's last words change nothing.
    run: u64,
    url: Option<String>,
    /// Whether the tool itself asked for the browser with `url`: that address
    /// brings the browser back to the tool, where a printed one may end in a code to paste.
    asked: bool,
    opened: bool,
    code: Option<String>,
    cancelled: bool,
    /// The tool is over, and is being asked who came back: nothing is left to cancel.
    finished: bool,
    /// How it ended, held back until a check made since has answered: the row
    /// would still say what it said before.
    how: Option<&'static str>,
}

/// What a row's account is held against after a sign-in.
#[derive(Default)]
struct Tried {
    /// The one it had before the first try.
    first: Option<String>,
    /// The last one it had while another folder did too.
    twin: Option<String>,
}

/// What the rows show: the last check, and each sign-in on its way or just over.
#[derive(Default)]
pub struct Book {
    rows: Vec<Value>,
    at: Option<i64>,
    checking: bool,
    /// A check was asked for while one was on its way, whose answer may be older
    /// than what it was asked about.
    again: bool,
    failed: Option<String>,
    going: BTreeMap<String, Going>,
    ended: BTreeMap<String, &'static str>,
    /// The rows a sign-in was tried on, until its account is the first again or is kept.
    tried: BTreeMap<String, Tried>,
    runs: u64,
}

impl Book {
    /// A check begins; false when one is already on its way, which then asks once more.
    pub fn check(&mut self) -> bool {
        self.again = self.checking;
        !std::mem::replace(&mut self.checking, true)
    }

    /// A check's answer at `now`. One that failed keeps the rows, each as "could
    /// not be checked": what they said before may no longer hold. True when another
    /// check was asked for meanwhile: this answer is dropped, and the tools are to be asked again.
    pub fn checked(&mut self, answer: Result<Vec<Value>, String>, now: i64) -> bool {
        if std::mem::take(&mut self.again) {
            return true;
        }
        self.checking = false;
        let ended = &mut self.ended;
        self.going.retain(|key, g| match g.how {
            Some(how) => {
                ended.insert(key.clone(), how);
                false
            }
            None => true,
        });
        match answer {
            Ok(rows) => {
                self.rows = rows;
                self.at = Some(now);
                self.failed = None;
                self.compare();
            }
            Err(why) => {
                for r in self.rows.iter_mut().filter_map(Value::as_object_mut) {
                    r.insert("state".into(), "unknown".into());
                }
                self.failed = Some(why);
            }
        }
        false
    }

    /// What each row a sign-in was tried on has to say of its account, worked out
    /// anew at each check, however the last try ended.
    fn compare(&mut self) {
        let mut tried = std::mem::take(&mut self.tried);
        tried.retain(|key, t| self.weigh(key, t));
        self.tried = tried;
    }

    /// Say of row `key` that another folder has its account too, or that it is
    /// not the one the row had first. False once there is nothing left to watch.
    fn weigh(&mut self, key: &str, t: &mut Tried) -> bool {
        if self.going.contains_key(key) {
            return true;
        }
        let Some(now) = self.account(key).map(str::to_string) else {
            return true;
        };
        let on = self.state(key) == Some("in");
        let said = self.ended.get(key).copied();
        let moved = t.first.as_ref() != Some(&now);
        if self.elsewhere(key, &now) && (moved || matches!(said, Some("twin" | "other"))) {
            if !moved {
                t.first = None; // moving on from it is what the row asks for
            }
            t.twin = Some(now);
            if on {
                self.ended.insert(key.into(), "twin");
            }
            return true;
        }
        if t.first.is_some() && moved {
            if on {
                self.ended.insert(key.into(), "other");
            }
            return true;
        }
        // The first is back, or it moved on from a twin, as it was asked to.
        if said == Some("twin") || said == Some("other") && (t.twin.is_some() || !moved) {
            self.ended.remove(key);
        }
        t.twin == Some(now)
    }

    /// Whether another folder than row `key`'s holds a login of `account`.
    fn elsewhere(&self, key: &str, account: &str) -> bool {
        self.rows
            .iter()
            .any(|r| r["key"] != key && r["account"] == account && r["state"] != "out")
    }

    fn state(&self, key: &str) -> Option<&str> {
        self.rows.iter().find(|r| r["key"] == key)?["state"].as_str()
    }

    /// The account of row `key`, at the last check.
    fn account(&self, key: &str) -> Option<&str> {
        self.rows.iter().find(|r| r["key"] == key)?["account"].as_str()
    }

    /// Row `key` starts to sign in: its run's number, or why not.
    pub fn begin(&mut self, key: &str) -> Result<u64, String> {
        tool_of(key).ok_or("That is not an account klepsydra can sign in.")?;
        if self.going.contains_key(key) {
            return Err("That sign-in is already waiting for your browser.".into());
        }
        // Its own account, unless it has one to go back to or shares this one.
        let first = self.account(key).map(str::to_string);
        let own = !first.as_ref().is_some_and(|a| self.elsewhere(key, a));
        let t = self.tried.entry(key.into()).or_insert(Tried {
            first: first.clone(),
            twin: None,
        });
        if t.first.is_none() && own {
            *t = Tried { first, twin: None };
        }
        self.runs += 1;
        self.ended.remove(key);
        self.going.insert(
            key.into(),
            Going {
                run: self.runs,
                ..Going::default()
            },
        );
        Ok(self.runs)
    }

    /// One line from the launcher about `run` of `key`. Resolves with the page
    /// to open now, at most once a run: the one the tool asked for, or GitHub's
    /// once its code is here to type.
    pub fn said(&mut self, key: &str, run: u64, line: &str) -> Option<String> {
        let tool = tool_of(key)?;
        let g = self.going.get_mut(key).filter(|g| g.run == run)?;
        let (what, rest) = line.trim_end_matches(['\r', '\n']).split_once('\t')?;
        match what {
            "open" if page_ok(tool, rest) => {
                g.url = Some(rest.into());
                g.asked = true;
            }
            "url" if page_ok(tool, rest) && !g.asked => g.url = Some(rest.into()),
            "ended" => {
                g.finished = true;
                return None;
            }
            "code" if matches!(tool, "gh" | "copilot") && code_ok(rest) => {
                g.code = Some(rest.into());
            }
            "done" => {
                let how = ENDS.into_iter().find(|e| *e == rest).unwrap_or("failed");
                self.end(key, run, how);
                return None;
            }
            _ => return None,
        }
        if g.opened || g.cancelled || !(g.asked || g.code.is_some()) {
            return None;
        }
        let url = g.url.clone()?;
        g.opened = true;
        Some(url)
    }

    /// `run` of `key` is over; without a word of its own when its launcher just stopped.
    /// The word is said once the check after it has answered: a login may have landed whatever its end.
    pub fn end(&mut self, key: &str, run: u64, how: &'static str) {
        let Some(g) = self.going.get_mut(key) else {
            return;
        };
        if g.run != run || g.how.is_some() {
            return;
        }
        g.finished = true;
        // One that finished before the cancel reached it did sign in.
        g.how = Some(if g.cancelled && how == "failed" {
            "cancelled"
        } else {
            how
        });
        self.again = self.checking; // one on its way may have asked before it
    }

    /// `run` of `key` never started: nothing changed, and no check follows it.
    pub fn not_started(&mut self, key: &str, run: u64) {
        if self.going.get(key).is_some_and(|g| g.run == run) {
            self.going.remove(key);
            self.ended.insert(key.into(), "failed");
        }
    }

    /// Row `key` was signed out, or tried to be: until a check has answered, it does not say it is signed in.
    pub fn left(&mut self, key: &str) {
        self.runs += 1;
        // What the row said of its account stays, for a sign-out that did not happen;
        // how its last sign-in ended is past.
        let said = self.ended.get(key).copied();
        let how = said
            .filter(|how| matches!(*how, "twin" | "other"))
            .unwrap_or("in");
        self.going.entry(key.into()).or_insert(Going {
            run: self.runs,
            finished: true,
            how: Some(how),
            ..Going::default()
        });
        self.again = self.checking;
    }

    /// How `run` of `key` ended, for the log.
    pub fn came_to(&self, key: &str, run: u64) -> &'static str {
        match self.going.get(key).filter(|g| g.run == run) {
            Some(g) => g.how.unwrap_or("over"),
            None => self.ended.get(key).copied().unwrap_or("over"),
        }
    }

    /// The user cancels `key`: its run, if there was one to cancel.
    pub fn cancel(&mut self, key: &str) -> Option<u64> {
        let g = self.going.get_mut(key).filter(|g| !g.finished)?;
        g.cancelled = true;
        Some(g.run)
    }

    /// Whether `run`'s tool is over and only its answer is awaited, which its launcher bounds.
    pub fn finished(&self, run: u64) -> bool {
        self.going.values().any(|g| g.run == run && g.finished)
    }

    /// Whether `run` is on its way and was cancelled.
    pub fn cancelled(&self, run: u64) -> bool {
        self.going.values().any(|g| g.run == run && g.cancelled)
    }

    /// The page of the sign-in on its way for `key`, to open again.
    pub fn page(&self, key: &str) -> Option<String> {
        self.going.get(key).and_then(|g| g.url.clone())
    }

    /// How `key`'s last sign-in went is read: the account that came back is kept.
    pub fn keep(&mut self, key: &str) {
        self.tried.remove(key);
        self.ended.remove(key);
    }

    /// Forget the sign-ins that came to nothing. One that brought another
    /// account stays until it is kept or done again.
    pub fn over(&mut self) {
        self.ended.retain(|_, how| matches!(*how, "other" | "twin"));
    }

    /// What the page draws.
    pub fn view(&self) -> Value {
        let going: Map<String, Value> = self
            .going
            .iter()
            .map(|(k, g)| {
                (
                    k.clone(),
                    json!({"url": g.url, "opened": g.opened, "code": g.code, "cancelled": g.cancelled, "finished": g.finished}),
                )
            })
            .collect();
        json!({
            "rows": self.rows, "at": self.at, "checking": self.checking,
            "failed": self.failed, "going": going, "ended": self.ended,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const HOME: &str = "claude-aaaaaaaaaaaa";
    const TEAM: &str = "claude-0123456789ff";
    const AUTH: &str = "https://claude.com/cai/oauth/authorize?code=true&state=abc";

    #[test]
    fn only_a_known_key_reaches_the_launcher() {
        for (key, tool) in [
            (HOME, "claude"),
            ("agy", "agy"),
            ("gh", "gh"),
            ("copilot", "copilot"),
        ] {
            assert_eq!(tool_of(key), Some(tool));
        }
        for bad in [
            "",
            "claude",
            "claude-",
            "claude-0123456789a",
            "claude-aaaaaaaaaaaac",
            "claude-0123456789AB",
            "claude-../../etc/pw",
            "gh ",
            "gh;id",
            "ollama",
        ] {
            assert_eq!(tool_of(bad), None, "{bad:?}");
        }
    }

    #[test]
    fn a_row_keeps_only_what_the_page_shows() {
        let line = r#"{"v":1,"rows":[
            {"key":"claude-aaaaaaaaaaaa","tool":"claude","state":"in","folder":"~/.claude","account":"aaaa-1","plan":"max_5x","ends":1800000000,"email":"ada@quarry.example","token":"sk-ant-x"},
            {"key":"copilot","tool":"copilot","state":"in","via":"gh","login":"ada"},
            {"key":"gh","tool":"copilot","state":"in"},
            {"key":"agy","tool":"agy","state":"signed in"},
            {"key":"agy","tool":"agy","state":"unknown","plan":"<b>","ends":"soon","account":"../x","via":"x","folder":"a\nb"},
            {"key":"gh","tool":"gh","state":"expired","ends":9999999999999,"old":"yes"},
            {"key":"gh","tool":"gh","state":"in","old":true},
            7]}"#
            .replace('\n', " ");
        let got = rows(&line).unwrap();
        assert_eq!(
            Value::from(got),
            json!([
                {"key": HOME, "tool": "claude", "state": "in", "folder": "~/.claude", "account": "aaaa-1", "ends": 1_800_000_000},
                {"key": "copilot", "tool": "copilot", "state": "in", "via": "gh"},
                {"key": "agy", "tool": "agy", "state": "unknown"},
                {"key": "gh", "tool": "gh", "state": "expired"},
                {"key": "gh", "tool": "gh", "state": "in", "old": true},
            ])
        );
    }

    #[test]
    fn a_list_that_cannot_be_read_is_an_error_that_quotes_nothing() {
        for bad in [
            "",
            "null",
            "[]",
            r#"{"v":2,"rows":[]}"#,
            r#"{"v":1}"#,
            "ada@quarry.example",
        ] {
            let e = rows(bad).unwrap_err();
            assert!(e.contains("fleet install") && !e.contains("quarry"), "{e}");
        }
        assert_eq!(rows(r#"{"v":1,"rows":[]}"#), Ok(vec![]));
    }

    #[test]
    fn only_the_companys_own_page_opens() {
        assert!(page_ok("claude", AUTH));
        assert!(page_ok("claude", "https://claude.ai?code=true"));
        assert!(page_ok(
            "agy",
            "https://accounts.google.com/o/oauth2/v2/auth?x=1"
        ));
        assert!(page_ok("gh", DEVICE_PAGE) && page_ok("copilot", DEVICE_PAGE));
        for (tool, bad) in [
            ("claude", "http://claude.com/x"),
            ("claude", "https://claude.com.evil.example/x"),
            ("claude", "https://claude.com@evil.example/x"),
            ("claude", "https://evil.example/claude.com"),
            ("claude", "https://evil.example?claude.com"),
            ("claude", "https://claude.com:8443/x"),
            ("claude", "https://accounts.google.com/x"),
            ("claude", "file:///C:/Windows"),
            ("agy", AUTH),
            ("gh", "https://github.com/login/device/../../evil/repo"),
            ("gh", "https://github.com/evil/repo"),
            ("ollama", AUTH),
            ("claude", ""),
        ] {
            assert!(!page_ok(tool, bad), "{tool} {bad}");
        }
    }

    #[test]
    fn the_page_the_tool_asked_for_opens_once_and_stays_the_link() {
        let mut b = Book::default();
        let run = b.begin(HOME).unwrap();
        // Printed first: a link to copy, not opened, as the tool may be opening its own.
        let printed = "https://claude.com/cai/oauth/authorize?manual=1";
        assert_eq!(b.said(HOME, run, &format!("url\t{printed}\n")), None);
        assert_eq!(b.page(HOME).as_deref(), Some(printed));
        assert_eq!(
            b.said(HOME, run, &format!("open\t{AUTH}\r\n")).as_deref(),
            Some(AUTH)
        );
        assert_eq!(b.said(HOME, run, &format!("open\t{AUTH}")), None);
        assert_eq!(b.said(HOME, run, &format!("url\t{printed}")), None);
        assert_eq!(b.page(HOME).as_deref(), Some(AUTH));
        assert_eq!(b.said(HOME, run, "code\tAB12-CD34"), None);
        assert_eq!(b.view()["going"][HOME]["code"], Value::Null);
    }

    #[test]
    fn githubs_page_opens_once_the_code_is_here_whichever_comes_first() {
        for lines in [
            ["code\tAB12-CD34", "url\thttps://github.com/login/device"],
            ["url\thttps://github.com/login/device", "code\tAB12-CD34"],
        ] {
            let mut b = Book::default();
            let run = b.begin("gh").unwrap();
            assert_eq!(b.said("gh", run, lines[0]), None);
            assert_eq!(b.said("gh", run, lines[1]).as_deref(), Some(DEVICE_PAGE));
            assert_eq!(
                b.view()["going"]["gh"],
                json!({"url": DEVICE_PAGE, "opened": true, "code": "AB12-CD34", "cancelled": false, "finished": false})
            );
        }
        let mut b = Book::default();
        let run = b.begin("gh").unwrap();
        for odd in [
            "code\tab12-cd34",
            "code\tAB12-CD345",
            "code\t<b>12-CD34",
            "open\thttps://evil.example",
            "hello",
            "",
        ] {
            assert_eq!(b.said("gh", run, odd), None, "{odd}");
        }
        assert_eq!(b.view()["going"]["gh"]["code"], Value::Null);
        assert_eq!(b.page("gh"), None);
    }

    #[test]
    fn one_sign_in_a_row_and_each_ends_with_its_own_word() {
        let mut b = Book::default();
        for how in ENDS {
            let run = b.begin("agy").unwrap();
            assert!(b.begin("agy").is_err(), "one at a time");
            assert!(b.begin("gh").is_ok(), "another row is free");
            assert_eq!(b.said("agy", run, &format!("done\t{how}")), None);
            settle(&mut b);
            assert_eq!(b.view()["ended"]["agy"], how);
            assert_eq!(b.view()["going"].get("agy"), None);
            b.going.clear();
        }
        let run = b.begin("agy").unwrap();
        assert_eq!(b.view()["ended"].get("agy"), None, "a new try clears it");
        b.said("agy", run, "done\tada@quarry.example");
        settle(&mut b);
        assert_eq!(b.view()["ended"]["agy"], "failed", "a word not known");
        assert!(b.begin("nothing").is_err());
    }

    #[test]
    fn another_account_stays_said_until_it_is_kept() {
        let mut b = Book::default();
        for (key, how) in [(HOME, "other"), ("agy", "failed"), ("gh", "in")] {
            let run = b.begin(key).unwrap();
            b.said(key, run, &format!("done\t{how}"));
        }
        settle(&mut b);
        b.over();
        assert_eq!(b.view()["ended"], json!({HOME: "other"}));
        b.keep(HOME);
        assert_eq!(b.view()["ended"], json!({}));
    }

    #[test]
    fn an_old_runs_last_words_do_not_end_the_next() {
        let mut b = Book::default();
        let old = b.begin("agy").unwrap();
        b.end("agy", old, "failed");
        settle(&mut b);
        let new = b.begin("agy").unwrap();
        b.said("agy", old, "done\tin");
        b.said("agy", old, "url\thttps://accounts.google.com/old");
        assert_eq!(b.page("agy"), None, "nor is its page the next one's");
        b.end("agy", old, "failed");
        assert!(b.view()["going"].get("agy").is_some());
        b.not_started("agy", old);
        assert!(b.view()["going"].get("agy").is_some());
        b.end("agy", new, "timeout");
        settle(&mut b);
        assert_eq!(b.view()["ended"]["agy"], "timeout");
    }

    #[test]
    fn a_cancel_is_a_cancel_unless_the_login_landed_first() {
        for (said, shown) in [
            ("done\tcancelled", "cancelled"),
            ("done\tfailed", "cancelled"),
            ("done\tin", "in"),
        ] {
            let mut b = Book::default();
            assert_eq!(b.cancel("agy"), None);
            let run = b.begin("agy").unwrap();
            assert!(!b.cancelled(run));
            assert_eq!(b.cancel("agy"), Some(run));
            assert!(b.cancelled(run) && !b.cancelled(run + 1));
            b.said("agy", run, said);
            settle(&mut b);
            assert_eq!(b.view()["ended"]["agy"], shown);
        }
    }

    #[test]
    fn no_page_opens_once_it_is_cancelled() {
        let mut b = Book::default();
        let run = b.begin(HOME).unwrap();
        b.cancel(HOME);
        assert_eq!(b.said(HOME, run, &format!("open\t{AUTH}")), None);
        b.said(HOME, run, "done\tcancelled");
        settle(&mut b);
        assert_eq!(b.view()["ended"][HOME], "cancelled");
    }

    #[test]
    fn a_launcher_from_before_this_app_says_what_to_run() {
        let old = "usage: klepsydra-launch.sh new DIR [agy MODEL] | models";
        let why = answered(Err(old.into())).unwrap_err();
        assert!(
            why.contains("fleet install") && !why.contains("usage"),
            "{why}"
        );
        assert_eq!(answered(Err("No answer".into())), Err("No answer".into()));
        assert_eq!(answered(Ok(r#"{"v":1,"rows":[]}"#.into())), Ok(vec![]));
    }

    /// A check asked for now, answered.
    fn settle(b: &mut Book) {
        b.check();
        while b.checked(Ok(vec![]), 1) {}
    }

    fn agy_is(state: &str) -> Result<Vec<Value>, String> {
        Ok(vec![json!({"key": "agy", "tool": "agy", "state": state})])
    }

    #[test]
    fn a_row_never_goes_back_to_signed_out_after_a_sign_in() {
        for how in ENDS {
            let mut b = Book::default();
            b.check();
            b.checked(agy_is("out"), 1);
            let run = b.begin("agy").unwrap();
            b.check(); // the hour's own, on its way as the sign-in ends
            b.said("agy", run, "ended\t");
            b.said("agy", run, &format!("done\t{how}"));
            b.end("agy", run, "failed"); // its launcher is gone too
            assert_eq!(b.came_to("agy", run), how);
            assert!(b.checked(agy_is("out"), 2), "asked before it ended: {how}");
            assert_eq!(b.view()["going"]["agy"]["finished"], true, "{how}");
            assert_eq!(b.view()["ended"], json!({}), "{how}");
            assert!(!b.checked(agy_is("in"), 3));
            assert_eq!(b.view()["rows"][0]["state"], "in");
            assert_eq!(b.view()["ended"]["agy"], how);
            assert_eq!(b.view()["going"], json!({}));
            assert_eq!(b.came_to("agy", run), how);
        }
        // One that never started is said at once: no check comes after it.
        let mut b = Book::default();
        let run = b.begin("agy").unwrap();
        b.not_started("agy", run);
        assert_eq!(b.view()["ended"]["agy"], "failed");
        assert_eq!(b.view()["going"], json!({}));
    }

    #[test]
    fn a_row_signed_out_does_not_say_signed_in_until_it_is_checked() {
        let mut b = Book::default();
        b.check();
        b.checked(agy_is("in"), 1);
        b.check(); // on its way as the sign-out ends
        b.left("agy");
        assert!(b.checked(agy_is("in"), 2), "asked before it");
        assert_eq!(b.view()["going"]["agy"]["finished"], true);
        assert!(!b.checked(agy_is("out"), 3));
        assert_eq!(b.view()["going"], json!({}));
        assert_eq!(b.view()["rows"][0]["state"], "out");
        // One that did not happen leaves the row's warning.
        b.ended.insert("agy".into(), "other");
        b.left("agy");
        settle(&mut b);
        assert_eq!(b.view()["ended"]["agy"], "other");
        // How the last sign-in ended is no longer said, whatever came of the sign-out.
        for how in ["cancelled", "failed", "timeout", "unchecked"] {
            b.ended.insert("agy".into(), how);
            b.left("agy");
            settle(&mut b);
            assert_eq!(b.view()["ended"]["agy"], "in", "{how}");
        }
        // A sign-in already on its way there goes on.
        let run = b.begin("agy").unwrap();
        b.left("agy");
        assert_eq!(b.cancel("agy"), Some(run));
    }

    #[test]
    fn going_back_to_the_first_account_is_not_another_account() {
        let home = |a: &str| {
            Ok(vec![
                json!({"key": HOME, "tool": "claude", "state": "in", "account": a}),
                json!({"key": TEAM, "tool": "claude", "state": "in", "account": "t2"}),
            ])
        };
        let mut b = Book::default();
        b.check();
        b.checked(home("a1"), 1);
        let comes = |b: &mut Book, said: &str, a: &str| {
            let run = b.begin(HOME).unwrap();
            b.said(HOME, run, said);
            b.check();
            while b.checked(home(a), 2) {}
            b.view()["ended"][HOME].clone()
        };
        assert_eq!(comes(&mut b, "done\tother", "c3"), "other");
        for again in ["in", "failed", "cancelled", "timeout"] {
            let said = format!("done\t{again}");
            assert_eq!(comes(&mut b, &said, "c3"), "other", "{again}: still not a1");
        }
        assert_eq!(comes(&mut b, "done\ttwin", "t2"), "twin");
        assert_eq!(
            comes(&mut b, "done\tcancelled", "t2"),
            "twin",
            "still in both"
        );
        assert_eq!(comes(&mut b, "done\tother", "a1"), Value::Null, "back");
        assert_eq!(comes(&mut b, "done\tcancelled", "a1"), "cancelled");
        assert_eq!(comes(&mut b, "done\tother", "c3"), "other", "anew");
        b.keep(HOME);
        b.check();
        b.checked(home("c3"), 2);
        assert_eq!(b.view()["ended"], json!({}), "kept, and not said again");
        assert_eq!(comes(&mut b, "done\tother", "a1"), "other", "c3 was kept");
        b.keep(HOME);
        // A check while a sign-in waits settles nothing.
        let run = b.begin(HOME).unwrap();
        b.check();
        b.checked(home("a1"), 2);
        b.said(HOME, run, "done\tin");
        b.check();
        while b.checked(home("c3"), 2) {}
        assert_eq!(b.view()["ended"][HOME], "other", "a1 is remembered");
        b.keep(HOME);
        // A row that names no account is not called another one.
        let run = b.begin(HOME).unwrap();
        b.said(HOME, run, "done\tin");
        b.check();
        let unnamed = json!({"key": HOME, "tool": "claude", "state": "in"});
        while b.checked(Ok(vec![unnamed.clone()]), 2) {}
        assert_eq!(b.view()["ended"][HOME], "in");
        // Nor does a row that is not signed in say whose it is.
        let run = b.begin(HOME).unwrap();
        b.said(HOME, run, "done\tunchecked");
        b.check();
        let unknown = json!({"key": HOME, "tool": "claude", "state": "unknown", "account": "a1"});
        while b.checked(Ok(vec![unknown.clone()]), 2) {}
        assert_eq!(b.view()["ended"][HOME], "unchecked");
        // A check that failed has only old rows: they settle nothing.
        let run = b.begin(HOME).unwrap();
        b.said(HOME, run, "done\tother");
        b.check();
        while b.checked(Err("no answer".into()), 3) {}
        assert_eq!(b.view()["ended"][HOME], "other");
    }

    #[test]
    fn an_account_in_two_folders_is_said_until_it_is_kept_or_gone() {
        let row = |key: &str, state: &str, a: Option<&str>| json!({"key": key, "tool": "claude", "state": state, "account": a});
        let tries = |b: &mut Book, said: &str, rows: Vec<Value>| {
            let run = b.begin(HOME).unwrap();
            b.said(HOME, run, said);
            b.check();
            while b.checked(Ok(rows.clone()), 2) {}
            b.view()["ended"][HOME].clone()
        };
        let both = || vec![row(HOME, "in", Some("t2")), row(TEAM, "in", Some("t2"))];
        // A folder with no account first, or with that very one.
        for before in [None, Some("t2")] {
            let mut b = Book::default();
            b.check();
            b.checked(Ok(vec![row(HOME, "out", before)]), 1);
            for how in ["twin", "cancelled", "failed", "timeout"] {
                assert_eq!(tries(&mut b, &format!("done\t{how}"), both()), "twin");
            }
            let moved = vec![row(HOME, "in", Some("n9")), row(TEAM, "in", Some("t2"))];
            assert_eq!(
                tries(&mut b, "done\tother", moved),
                Value::Null,
                "as it was asked to"
            );
            tries(&mut b, "done\ttwin", both());
            b.check();
            b.checked(
                Ok(vec![
                    row(HOME, "in", Some("t2")),
                    row(TEAM, "out", Some("t2")),
                ]),
                3,
            );
            assert_ne!(
                b.view()["ended"][HOME],
                "twin",
                "the other one was signed out"
            );
            b.keep(HOME);
            tries(&mut b, "done\ttwin", both());
            b.keep(HOME);
            b.check();
            b.checked(Ok(both()), 4);
            assert_eq!(b.view()["ended"], json!({}), "kept");
        }
    }

    #[test]
    fn what_a_row_says_of_its_account_follows_every_folder() {
        const THIRD: &str = "claude-999999999999";
        let rows = |home: &str, team: (&str, &str), third: (&str, &str)| {
            [(HOME, ("in", home)), (TEAM, team), (THIRD, third)]
                .map(|(k, (s, a))| json!({"key": k, "tool": "claude", "state": s, "account": a}))
                .to_vec()
        };
        let check = |b: &mut Book, r: Vec<Value>| {
            b.check();
            while b.checked(Ok(r.clone()), 1) {}
            b.view()["ended"][THIRD].clone()
        };
        let tries = |b: &mut Book, said: &str, r: Vec<Value>| {
            let run = b.begin(THIRD).unwrap();
            b.said(THIRD, run, &format!("done\t{said}"));
            check(b, r)
        };
        let (a, t) = (("in", "a1"), ("in", "t2"));
        let mut b = Book::default();
        b.check();
        b.checked(
            Ok(vec![
                json!({"key": THIRD, "tool": "claude", "state": "out"}),
            ]),
            1,
        );
        assert_eq!(tries(&mut b, "twin", rows("a1", t, a)), "twin");
        assert_eq!(
            tries(&mut b, "other", rows("a1", t, t)),
            "twin",
            "the next one's too"
        );
        // A folder that cannot be checked still holds its login.
        assert_eq!(check(&mut b, rows("a1", ("unknown", "t2"), t)), "twin");
        // Said again once the row is signed in, not while it is not.
        b.over();
        b.ended.clear();
        assert_eq!(check(&mut b, rows("a1", t, ("expired", "t2"))), Value::Null);
        assert_eq!(check(&mut b, rows("a1", t, t)), "twin");
        // Team goes to another account and comes back.
        assert_eq!(check(&mut b, rows("a1", ("in", "n9"), t)), Value::Null);
        assert_eq!(check(&mut b, rows("a1", t, t)), "twin");
        // Signed out there while a try waits: how that ended is still said.
        for how in ["cancelled", "failed", "timeout"] {
            assert_eq!(tries(&mut b, how, rows("a1", ("out", "t2"), t)), how);
        }
        // It was the only one with t2 by then, so another is a change.
        let out = ("out", "t2");
        assert_eq!(tries(&mut b, "twin", rows("a1", t, t)), "twin");
        assert_eq!(check(&mut b, rows("a1", out, t)), Value::Null);
        assert_eq!(
            tries(&mut b, "other", rows("a1", out, ("in", "n9"))),
            "other"
        );
        b.keep(THIRD);
        assert_eq!(tries(&mut b, "twin", rows("a1", t, t)), "twin");
        b.keep(THIRD);
        assert_eq!(tries(&mut b, "twin", rows("a1", t, t)), "twin");
        assert_eq!(
            tries(&mut b, "other", rows("a1", t, ("in", "n9"))),
            Value::Null,
            "moved on"
        );
        assert_eq!(
            tries(&mut b, "other", rows("a1", t, ("in", "m8"))),
            "other",
            "from n9"
        );
        // Two folders that shared an account all along: only a sign-in there says so.
        let mut b = Book::default();
        check(&mut b, rows("a1", t, a));
        assert_eq!(tries(&mut b, "cancelled", rows("a1", t, a)), "cancelled");
        assert_eq!(tries(&mut b, "twin", rows("a1", t, a)), "twin");
        b.keep(THIRD);
        assert_eq!(check(&mut b, rows("a1", t, a)), Value::Null, "kept");
        // Another account, and straight back: settled, and watched no more.
        let mut b = Book::default();
        let (n, m) = (("in", "n9"), ("in", "m8"));
        check(&mut b, rows("a1", t, n));
        assert_eq!(tries(&mut b, "other", rows("a1", t, m)), "other");
        assert_eq!(tries(&mut b, "other", rows("a1", t, n)), Value::Null);
        assert_eq!(
            check(&mut b, rows("a1", t, m)),
            Value::Null,
            "changed elsewhere"
        );
        // Back to the first, which another folder took meanwhile.
        for said in ["twin", "other"] {
            let mut b = Book::default();
            check(&mut b, rows("a1", t, n));
            assert_eq!(tries(&mut b, "other", rows("a1", t, m)), "other");
            assert_eq!(check(&mut b, rows("n9", t, m)), "other");
            assert_eq!(tries(&mut b, said, rows("n9", t, n)), "twin", "{said}");
            assert_eq!(tries(&mut b, "other", rows("n9", t, m)), Value::Null);
        }
        // An account that cannot be read for a while is still held against the first.
        let mut b = Book::default();
        check(&mut b, rows("a1", t, n));
        assert_eq!(tries(&mut b, "other", rows("a1", t, m)), "other");
        b.keep(THIRD);
        assert_eq!(tries(&mut b, "cancelled", rows("a1", t, m)), "cancelled");
        assert_eq!(tries(&mut b, "other", rows("a1", t, n)), "other");
        b.ended.clear();
        let mut unnamed = rows("a1", t, n);
        unnamed[2]["account"] = Value::Null;
        assert_eq!(check(&mut b, unnamed), Value::Null);
        assert_eq!(check(&mut b, rows("a1", t, n)), "other");
        // The script knew of an account the last check did not.
        let mut b = Book::default();
        b.check();
        b.checked(Ok(vec![]), 1);
        assert_eq!(tries(&mut b, "other", rows("a1", t, ("in", "n9"))), "other");
    }

    #[test]
    fn a_page_that_is_not_the_vendors_is_told_apart() {
        assert!(refused("claude", "open\thttps://login.example/x"));
        assert!(!refused("claude", &format!("open\t{AUTH}")));
        assert!(!refused("claude", "url\thttps://docs.example/"));
        assert!(!refused("claude", "done\tin"));
    }

    #[test]
    fn a_tool_that_is_over_has_nothing_to_cancel() {
        let mut b = Book::default();
        let run = b.begin(HOME).unwrap();
        assert!(!b.finished(run));
        assert_eq!(b.said(HOME, run, "ended\t"), None);
        assert!(b.finished(run) && !b.finished(run + 1));
        assert_eq!(b.view()["going"][HOME]["finished"], true);
        assert_eq!(b.cancel(HOME), None);
        assert!(!b.cancelled(run));
        b.said(HOME, run, "done\tother");
        settle(&mut b);
        assert_eq!(b.view()["ended"][HOME], "other");
    }

    #[test]
    fn a_check_asked_for_during_another_is_asked_after_it() {
        let state = |s: &str| {
            rows(&format!(
                r#"{{"v":1,"rows":[{{"key":"agy","tool":"agy","state":"{s}"}}]}}"#
            ))
        };
        let mut b = Book::default();
        assert!(b.check());
        assert!(!b.check() && !b.check(), "a sign-out ends, and asks");
        assert!(b.checked(state("in"), 1), "asked before it: old");
        assert_eq!(b.view()["rows"], json!([]), "and not shown");
        assert_eq!(b.view()["checking"], true);
        assert!(!b.checked(state("out"), 2), "once more is enough");
        assert_eq!(b.view()["rows"][0]["state"], "out");
        assert_eq!(b.view()["checking"], false);
        assert!(b.check() && !b.checked(state("in"), 3), "and it is over");
    }

    #[test]
    fn only_an_account_reaches_a_sign_out() {
        for (tool, who) in [
            ("claude", "aaaa1111-0000-0000-0000-000000000001"),
            ("claude", "-"),
            ("gh", "ada-quarry"),
            ("gh", "ada_quarry"),
            ("agy", "-"),
        ] {
            assert!(who_ok(tool, who), "{tool} {who:?}");
        }
        for (tool, who) in [
            ("claude", ""),
            ("claude", "ada@quarry.example"),
            ("claude", "--all"),
            ("gh", ""),
            ("gh", "-"),
            ("gh", "--user"),
            ("gh", "a b"),
            ("gh", "$(id)"),
            ("agy", ""),
            ("agy", "ada"),
        ] {
            assert!(!who_ok(tool, who), "{tool} {who:?}");
        }
        assert!(!who_ok("gh", &"a".repeat(65)));
    }

    #[test]
    fn a_check_that_failed_says_could_not_check_never_signed_out() {
        let mut b = Book::default();
        assert!(b.check());
        b.checked(
            rows(r#"{"v":1,"rows":[{"key":"agy","tool":"agy","state":"in"}]}"#),
            5,
        );
        assert_eq!(b.view()["at"], 5);
        assert!(b.check());
        b.checked(Err("The launcher did not answer".into()), 9);
        let v = b.view();
        assert_eq!(v["rows"][0]["state"], "unknown");
        assert_eq!(
            (&v["failed"], &v["at"], &v["checking"]),
            (
                &json!("The launcher did not answer"),
                &json!(5),
                &json!(false)
            )
        );
    }
}
