//! The Voices setting: who speaks through keryx. prefs.json keeps
//! it under `voices`, where `fleet voices` (fleet/voices.sh) reads it and sets
//! keryx to match, for running sessions too: "heph" (the default) lets only the
//! orchestrator's session speak, "everyone" every session, "off" none.
//!
//! Settings shows what keryx does, not what was saved: each time the
//! page opens it reads keryx's own config (found through [`PATHS_FILE`], which
//! `fleet voices` keeps in the data folder) and selects the mode that config
//! matches, or none, naming what keryx does instead. Nothing is cached, so a
//! `keryx off` or a `fleet voices heph` done elsewhere shows on the next open.

use std::collections::HashMap;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::sync::{mpsc, Arc, Condvar, Mutex, PoisonError};
use std::time::Duration;

use serde_json::{value::RawValue, Map, Value};

use crate::bounded::{self, Refused};

/// The prefs.json key.
pub const KEY: &str = "voices";
/// Each mode's id and its label in Settings; the first is the default.
pub const VOICES: [(&str, &str); 3] = [
    ("heph", "Orchestrator only"),
    ("everyone", "Everyone"),
    ("off", "Off"),
];

/// The saved mode, or the default for a missing or unknown one.
pub fn of(prefs: Option<&Map<String, Value>>) -> &'static str {
    crate::choice::of(&VOICES, KEY, prefs)
}

/// The value to save for mode `id`, or an error naming the modes.
pub fn value(id: &str) -> Result<Value, String> {
    crate::choice::value(&VOICES, "voices mode", id)
}

/// The file in the data folder where `fleet voices` names keryx's config (as
/// a path this side can open: a UNC path into the Linux distro on Windows)
/// and the orchestrator's session file, the one entry `speak_only` holds for
/// "heph".
pub const PATHS_FILE: &str = "keryx-paths.json";
/// Largest keryx config or paths file read; both are a few hundred bytes.
const MAX: u64 = 64 * 1024;
/// How long Settings waits for keryx's config, which may sit across the
/// distro's file share, before it shows "unknown". A distro that is not
/// running can take longer to start on the share's first read; until that
/// read ends the next waits its turn, up to `WAIT` more, then shows "unknown".
pub const WAIT: Duration = Duration::from_secs(2);

/// What keryx's config.json says it does, read by the rules of keryx 0.14.0
/// (`Config.load`). Settings reads the file, since asking `keryx status` would
/// start processes on each open; `tests/voices_rules.rs` holds the copied rules
/// to keryx's own code.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Keryx {
    Off,
    /// Off, since keryx cannot read its config, and why. (Before 0.14.0 it ran
    /// on its defaults, so an older one may still speak.)
    Broken(String),
    Everyone,
    /// On, speaking only for sessions these entries name.
    Only(Vec<String>),
    /// No config file: keryx runs on its defaults, every session speaking.
    NoConfig,
    /// This side cannot tell: a read that failed, or a file only keryx reads.
    Unreadable,
}

/// What a setting's value must be, in keryx's words.
#[derive(Clone, Copy)]
pub enum Kind {
    Flag,
    Whole,
    Number,
    Text,
    /// Seconds as a number are as good as text (`keep_alive`).
    TextOrNumber,
    Texts,
    /// One text is as good as a list of it (`speak_only`).
    TextsOrText,
}

/// Every setting keryx has. One of the wrong kind turns speech off.
pub const SETTINGS: [(&str, Kind); 19] = [
    ("enabled", Kind::Flag),
    ("voice", Kind::Text),
    ("distinct_voices", Kind::Flag),
    ("reserved_voices", Kind::Texts),
    ("speak_only", Kind::TextsOrText),
    ("speed", Kind::Number),
    ("loudness", Kind::Number),
    ("volume", Kind::Number), // whole, but keryx rounds any number
    ("model", Kind::Text),
    ("ollama_host", Kind::Text),
    ("keep_alive", Kind::TextOrNumber),
    ("min_free_ram_mb", Kind::Whole),
    ("min_free_vram_mb", Kind::Whole),
    ("duck_apps", Kind::Texts),
    ("duck_ratio", Kind::Number),
    ("speaking_signal", Kind::Flag),
    ("reply_clips", Kind::Flag),
    ("reply_history_mb", Kind::Whole),
    ("audio_dir", Kind::Text),
];

impl Kind {
    /// Whether `v`, written as `raw`, is of this kind.
    fn fits(self, v: &Value, raw: &str) -> bool {
        let texts = || v.as_array().is_some_and(|a| a.iter().all(Value::is_string));
        match self {
            Kind::Flag => v.is_boolean(),
            // By how it is written: `-0` and one past 64 bits read as fractions here.
            Kind::Whole => v.is_number() && !raw.contains(['.', 'e', 'E']),
            Kind::Number => v.is_number(),
            Kind::Text => v.is_string(),
            Kind::TextOrNumber => v.is_string() || v.is_number(),
            Kind::Texts => texts(),
            Kind::TextsOrText => v.is_string() || texts(),
        }
    }

    fn words(self) -> &'static str {
        match self {
            Kind::Flag => "true or false",
            Kind::Whole => "a whole number",
            Kind::Number => "a number",
            Kind::Text | Kind::TextOrNumber => "text",
            Kind::Texts | Kind::TextsOrText => "a list of texts",
        }
    }
}

/// Whether `text`, refused with `e`, may still be JSON to keryx: Python's
/// parser takes NaN, half a surrogate pair and deeper nesting.
fn python_may_read(text: &str, e: &serde_json::Error) -> bool {
    let e = e.to_string();
    ["NaN", "Infinity", "\\ud", "\\uD"]
        .iter()
        .any(|t| text.contains(t))
        || e.starts_with("recursion limit")
        || e.starts_with("number out of range")
}

/// keryx's state from a read of its config.
pub fn keryx(text: Result<String, Refused>) -> Keryx {
    let broken = |why: &str| Keryx::Broken(why.into());
    let text = match text {
        Ok(t) => t,
        Err(Refused::Missing) => return Keryx::NoConfig,
        Err(Refused::NotFile) => return broken("not a regular file"),
        Err(Refused::NotUtf8) => return broken("not UTF-8 text"),
        Err(Refused::Unreadable(e)) if e.kind() == ErrorKind::PermissionDenied => {
            return broken("no permission to read it")
        }
        Err(Refused::Unreadable(_) | Refused::TooLarge) => return Keryx::Unreadable,
    };
    let cfg = match serde_json::from_str::<Value>(&text) {
        Ok(Value::Object(cfg)) => cfg,
        Ok(_) => return broken("not a JSON object"),
        Err(e) if python_may_read(&text, &e) => return Keryx::Unreadable,
        Err(_) => return broken("not valid JSON"),
    };
    let raw: HashMap<String, &RawValue> = serde_json::from_str(&text).unwrap_or_default();
    let fits = |name: &str, kind: Kind| match (cfg.get(name), raw.get(name)) {
        (Some(v), Some(raw)) => kind.fits(v, raw.get()),
        _ => true, // not in the file
    };
    let wrong: Vec<String> = SETTINGS
        .iter()
        .filter(|(name, kind)| !fits(name, *kind))
        .map(|(name, kind)| format!("\"{name}\" is not {}", kind.words()))
        .collect();
    if !wrong.is_empty() {
        return Keryx::Broken(wrong.join(", "));
    }
    if cfg.get("enabled") == Some(&Value::Bool(false)) {
        return Keryx::Off;
    }
    match cfg.get("speak_only") {
        Some(Value::String(s)) => Keryx::Only(vec![s.clone()]),
        Some(Value::Array(a)) if !a.is_empty() => Keryx::Only(
            a.iter()
                .filter_map(Value::as_str)
                .map(String::from)
                .collect(),
        ),
        _ => Keryx::Everyone,
    }
}

/// keryx's state from its config at `path`.
pub fn state(path: &Path) -> Keryx {
    keryx(read_config(path))
}

/// Read keryx's config at `path`: a regular file, through a link, as keryx
/// does. A link to nothing names settings that are gone, so it is no missing file.
fn read_config(path: &Path) -> Result<String, Refused> {
    if !path.is_symlink() {
        return bounded::read_text(path, MAX);
    }
    match std::fs::canonicalize(path) {
        Ok(file) => bounded::read_text(&file, MAX),
        // Windows may not follow a link inside the distro: that says nothing of it.
        Err(e) if cfg!(unix) && e.kind() == ErrorKind::NotFound => Err(Refused::NotFile),
        Err(e) => Err(Refused::Unreadable(e)),
    }
}

/// What `fleet voices` keeps in the paths file.
#[derive(Debug, PartialEq, Eq)]
pub struct Paths {
    config: PathBuf,
    /// The orchestrator's session file.
    heph: String,
    /// No keryx is installed, whatever a config left behind says.
    missing: bool,
    /// Why a keryx whose config says off may still speak: an Off that failed, or
    /// that has not finished.
    off_failed: Option<String>,
}

/// The paths file in data folder `dir`; `None` until `fleet voices` has run.
pub fn paths(dir: &Path) -> Option<Paths> {
    let text = bounded::read_text(&dir.join(PATHS_FILE), MAX).ok()?;
    let v: Value = serde_json::from_str(&text).ok()?;
    let config = v.get("config")?.as_str().filter(|s| !s.is_empty())?;
    let heph = v.get("heph")?.as_str()?;
    Some(Paths {
        config: PathBuf::from(config),
        heph: heph.into(),
        missing: v.get("missing") == Some(&Value::Bool(true)),
        off_failed: v.get("off_failed").and_then(Value::as_str).map(Into::into),
    })
}

/// What Settings' Voices row shows: the mode keryx's state matches, if any,
/// and the line naming what keryx does.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Shown {
    pub tick: Option<&'static str>,
    pub says: String,
}

fn label(id: &str) -> &'static str {
    VOICES.iter().find(|(i, _)| *i == id).map_or("", |(_, l)| l)
}

/// The tick and status line for keryx state `k`, with `heph` the orchestrator's
/// session file and `saved` the mode in prefs.json. Heph is an exact match on
/// the path `fleet voices` gives keryx (already resolved by `realpath`). The
/// state is the file's: `KERYX_ENABLED=false` or `KERYX_SPEAK_ONLY` in one
/// session's environment changes it there, which no file shows.
pub fn shown(k: &Keryx, heph: &str, saved: &str) -> Shown {
    let tick = match k {
        Keryx::Off | Keryx::Broken(_) => Some("off"),
        Keryx::Everyone | Keryx::NoConfig => Some("everyone"),
        Keryx::Only(e) if e.len() == 1 && !heph.is_empty() && e[0] == heph => Some("heph"),
        _ => None,
    };
    let what = match (k, tick) {
        (Keryx::NoConfig, _) => "Everyone (keryx's defaults: no config file)".into(),
        (Keryx::Broken(why), _) => format!("Off (keryx cannot read its config.json: {why})"),
        (_, Some(id)) => label(id).to_string(),
        (Keryx::Only(e), _) if e.len() == 1 => "on for 1 other session only".into(),
        (Keryx::Only(e), _) => format!("on for {} other sessions only", e.len()),
        _ => "unknown (config unreadable)".into(),
    };
    let says = if tick != Some(saved) {
        format!("keryx now: {what}; saved: {}", label(saved))
    } else {
        format!("keryx now: {what}")
    };
    Shown { tick, says }
}

/// What Settings shows when keryx's state cannot be told: no mode.
pub fn unknown(why: &str) -> Shown {
    Shown {
        tick: None,
        says: format!("keryx now: unknown ({why})"),
    }
}

/// Read keryx's state afresh through data folder `dir` (blocking: the config
/// may sit across the distro's file share).
pub fn now(dir: &Path, saved: &str) -> Shown {
    let Some(p) = paths(dir) else {
        return unknown("fleet voices has not run yet");
    };
    let no_mode = |what: &str, next: &str| Shown {
        tick: None,
        says: format!("keryx now: {what}; saved: {}. {next}", label(saved)),
    };
    if p.missing {
        return no_mode(
            "not found, so nobody speaks",
            "Install the keryx plugin, then choose again.",
        );
    }
    match (state(&p.config), p.off_failed) {
        (Keryx::Off | Keryx::Broken(_), Some(why)) => no_mode(
            &format!("may still speak ({why})"),
            "Choose Off or another mode to try again.",
        ),
        (k, _) => shown(&k, &p.heph, saved),
    }
}

/// Reads keryx's state for the settings page, on a thread the page waits on
/// for at most a bound, so a slow file share never holds it: a read that
/// outlasts the bound shows "unknown", and the next open reads afresh. Reads
/// take turns: one asked for while another is out waits for it, at most the
/// bound, so a stuck read holds one reading thread, not one per open.
#[derive(Default)]
pub struct Reader {
    busy: Arc<(Mutex<bool>, Condvar)>,
}

/// Marks the reader free when dropped, and wakes who waits for a turn.
struct Free(Arc<(Mutex<bool>, Condvar)>);

impl Drop for Free {
    fn drop(&mut self) {
        *self.0 .0.lock().unwrap_or_else(PoisonError::into_inner) = false;
        self.0 .1.notify_all();
    }
}

impl Reader {
    /// keryx's state through data folder `dir`: see [`Reader::read_with`].
    pub fn read(&self, dir: &Path, saved: &'static str, wait: Duration) -> Shown {
        let dir = dir.to_path_buf();
        self.read_with(move || now(&dir, saved), wait)
    }

    /// What `read` returns within `wait` of its turn; "unknown" past it, and
    /// when an earlier read is still out after `wait`.
    pub fn read_with(
        &self,
        read: impl FnOnce() -> Shown + Send + 'static,
        wait: Duration,
    ) -> Shown {
        const LATE: &str = "keryx's config did not answer in time";
        {
            let (lock, freed) = &*self.busy;
            let (mut busy, _) = freed
                .wait_timeout_while(
                    lock.lock().unwrap_or_else(PoisonError::into_inner),
                    wait,
                    |busy| *busy,
                )
                .unwrap_or_else(PoisonError::into_inner);
            if *busy {
                return unknown(LATE);
            }
            *busy = true;
        }
        let (tx, rx) = mpsc::channel();
        // Frees the reader however the read ends: a panic, or a thread that never started.
        let free = Free(Arc::clone(&self.busy));
        let spawned = std::thread::Builder::new()
            .name("voices-read".into())
            .spawn(move || {
                let shown = read();
                // Free before answering, so an open right after never finds it busy.
                drop(free);
                // A page that stopped waiting has dropped the receiver.
                let _ = tx.send(shown);
            });
        if spawned.is_err() {
            return unknown("could not start a read");
        }
        rx.recv_timeout(wait).unwrap_or_else(|_| unknown(LATE))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scan::tests::Scratch;
    use serde_json::json;

    #[test]
    fn heph_only_is_the_default_and_an_odd_value_reads_as_it() {
        assert_eq!(of(None), "heph");
        for bad in [json!({}), json!({"voices": "loud"}), json!({"voices": 3})] {
            assert_eq!(of(bad.as_object()), "heph", "{bad}");
        }
        assert_eq!(of(json!({"voices": "off"}).as_object()), "off");
    }

    #[test]
    fn only_a_known_mode_is_saved() {
        assert_eq!(value("everyone"), Ok(json!("everyone")));
        assert!(value("loud").unwrap_err().contains("heph, everyone, off"));
    }

    #[test]
    fn the_modes_are_the_ones_fleet_voices_reads() {
        let script = include_str!("../../../fleet/voices.sh");
        let mut read = format!("case $(prefs_get {KEY}) in");
        for (id, _) in &VOICES[1..] {
            read.push_str(&format!(" '\"{id}\"') echo {id} ;;"));
        }
        read.push_str(&format!(" *) echo {} ;; esac", VOICES[0].0));
        assert!(script.contains(&read), "voices.sh reads: {read}");
    }

    const ORCH: &str = "/home/aj/.local/state/fleet-orchestrator/orchestrator.session";
    /// Tests wait far longer than a menu open would: the bound is an upper
    /// limit, and a loaded CI runner must not read as a logic bug.
    const TEST_WAIT: Duration = Duration::from_secs(10);

    fn k(text: &str) -> Keryx {
        keryx(Ok(text.into()))
    }

    /// What keryx is said to do, without the saved mode.
    fn doing(s: &Shown) -> &str {
        s.says.split("; saved: ").next().unwrap()
    }

    #[test]
    fn keryx_state_is_read_by_keryx_rules() {
        assert_eq!(k(r#"{"enabled": false, "speak_only": ["x"]}"#), Keryx::Off);
        assert_eq!(k("{}"), Keryx::Everyone);
        assert_eq!(k(r#"{"speak_only": []}"#), Keryx::Everyone);
        assert_eq!(k(r#"{"speak_only": "a"}"#), Keryx::Only(vec!["a".into()]));
        assert_eq!(keryx(Err(Refused::Missing)), Keryx::NoConfig);
        assert_eq!(keryx(Err(Refused::TooLarge)), Keryx::Unreadable);
        let gone = std::io::Error::other("the share went away");
        assert_eq!(keryx(Err(Refused::Unreadable(gone))), Keryx::Unreadable);
    }

    /// A folder whose `config.json` is `put` there; the row's state and line.
    fn told(name: &str, put: impl FnOnce(&Path)) -> (Option<&'static str>, String) {
        let d = setup(name);
        put(&d.0.join("config.json"));
        let s = open(&Reader::default(), &d, "off");
        (s.tick, s.says)
    }

    #[test]
    fn a_config_keryx_cannot_read_is_off_and_says_why() {
        for (text, why) in [
            (&b"not json"[..], "not valid JSON"),
            (b"", "not valid JSON"),
            (b"[1]", "not a JSON object"),
            (b"\xff\xfe\x00", "not UTF-8 text"),
            (br#"{"enabled": "no"}"#, "\"enabled\" is not true or false"),
            (
                br#"{"speak_only": ["a", 3]}"#,
                "\"speak_only\" is not a list of texts",
            ),
            (
                br#"{"enabled": false, "speed": "fast"}"#,
                "\"speed\" is not a number",
            ),
        ] {
            let got = told("broken", |f| std::fs::write(f, text).unwrap());
            let says = format!("keryx now: Off (keryx cannot read its config.json: {why})");
            assert_eq!(got, (Some("off"), says));
        }
        // JSON to Python's parser alone: no guess either way.
        let odd = told("nan", |f| std::fs::write(f, r#"{"x": NaN}"#).unwrap());
        assert_eq!(odd.0, None, "{odd:?}");
    }

    #[cfg(unix)]
    #[test]
    fn a_link_is_followed_and_a_link_to_nothing_is_off() {
        use std::os::unix::fs::symlink;
        let on = told("link", |f| {
            let real = f.with_file_name("real.json");
            std::fs::write(&real, "{}").unwrap();
            symlink(real, f).unwrap();
        });
        assert_eq!(on.0, Some("everyone"), "{on:?}");
        let off = told("dead-link", |f| symlink("gone.json", f).unwrap());
        assert_eq!(off.0, Some("off"), "{off:?}");
    }

    #[test]
    fn each_mode_is_ticked_only_when_keryx_holds_it() {
        let only = |e: &[&str]| Keryx::Only(e.iter().map(|s| s.to_string()).collect());
        let tick = |k: &Keryx| shown(k, ORCH, "heph").tick;
        assert_eq!(tick(&Keryx::Off), Some("off"));
        assert_eq!(tick(&Keryx::Broken("x".into())), Some("off"));
        assert_eq!(tick(&Keryx::Everyone), Some("everyone"));
        // No config: keryx's defaults, every session (fleet voices agrees).
        assert_eq!(tick(&Keryx::NoConfig), Some("everyone"));
        assert_eq!(tick(&only(&[ORCH])), Some("heph"));
        for odd in [
            only(&["/elsewhere"]),
            only(&[ORCH, "/elsewhere"]),
            Keryx::Unreadable,
        ] {
            let s = shown(&odd, ORCH, "heph");
            assert_eq!(s.tick, None, "{odd:?}");
            assert!(!doing(&s).contains("Orchestrator only"), "{s:?}");
            assert!(s.says.ends_with("; saved: Orchestrator only"), "{s:?}");
        }
        // No orchestrator file named: an empty entry is not Heph.
        assert_eq!(shown(&only(&[""]), "", "heph").tick, None);
    }

    #[test]
    fn the_status_line_names_what_keryx_does_and_a_differing_saved_mode() {
        let say = |k: &Keryx, saved| shown(k, ORCH, saved).says;
        assert_eq!(
            say(&Keryx::Off, "heph"),
            "keryx now: Off; saved: Orchestrator only"
        );
        assert_eq!(say(&Keryx::Off, "off"), "keryx now: Off");
        let two = Keryx::Only(vec!["/a".into(), "/b".into()]);
        assert_eq!(
            say(&two, "everyone"),
            "keryx now: on for 2 other sessions only; saved: Everyone"
        );
        let one = Keryx::Only(vec!["/a".into()]);
        assert_eq!(
            say(&one, "heph"),
            "keryx now: on for 1 other session only; saved: Orchestrator only"
        );
        assert_eq!(
            say(&Keryx::NoConfig, "everyone"),
            "keryx now: Everyone (keryx's defaults: no config file)"
        );
    }

    /// The data folder with the paths file pointing at its own config.json.
    fn setup(name: &str) -> Scratch {
        let d = Scratch::new(name);
        let config = d.0.join("config.json");
        d.write(
            PATHS_FILE,
            &json!({"config": config.to_str().unwrap(), "heph": ORCH}).to_string(),
        );
        d
    }

    /// One menu open's read, which must answer in time.
    fn open(r: &Reader, d: &Scratch, saved: &'static str) -> Shown {
        r.read(&d.0, saved, TEST_WAIT)
    }

    #[test]
    fn a_mode_saved_by_the_cli_shows_on_the_next_open() {
        let d = setup("cli-mode");
        let r = Reader::default();
        // Settings saved Everyone; `fleet voices heph` then ran in a terminal.
        d.write("config.json", r#"{"enabled": true, "speak_only": []}"#);
        assert_eq!(open(&r, &d, "everyone").tick, Some("everyone"));
        d.write(
            "config.json",
            &json!({"enabled": true, "speak_only": [ORCH]}).to_string(),
        );
        let s = open(&r, &d, "heph");
        assert_eq!(
            (s.tick, s.says.as_str()),
            (Some("heph"), "keryx now: Orchestrator only")
        );
    }

    #[test]
    fn keryx_off_done_outside_settings_shows_off_and_no_stale_tick_survives() {
        let d = setup("keryx-off");
        let r = Reader::default();
        d.write(
            "config.json",
            &json!({"enabled": true, "speak_only": [ORCH]}).to_string(),
        );
        assert_eq!(open(&r, &d, "heph").tick, Some("heph"));
        // `/keryx off`: keryx writes enabled false and leaves speak_only.
        d.write(
            "config.json",
            &json!({"enabled": false, "speak_only": [ORCH]}).to_string(),
        );
        let s = open(&r, &d, "heph");
        assert_eq!(
            (s.tick, s.says.as_str()),
            (Some("off"), "keryx now: Off; saved: Orchestrator only")
        );
        // A bare `keryx speak-only` for another session: no mode, named.
        d.write("config.json", r#"{"speak_only": ["/x"]}"#);
        assert_eq!(open(&r, &d, "heph").tick, None);
    }

    #[test]
    fn an_off_that_failed_is_not_shown_as_off() {
        let d = setup("off-failed");
        let told = |more: Value| {
            let mut v = json!({"config": d.0.join("config.json"), "heph": ORCH});
            v.as_object_mut()
                .unwrap()
                .extend(more.as_object().unwrap().clone());
            d.write(PATHS_FILE, &v.to_string());
            let s = open(&Reader::default(), &d, "off");
            (s.tick, s.says)
        };
        let failed = json!({"off_failed": "keryx is set to off, but did not stop"});
        let says = "keryx now: may still speak (keryx is set to off, but did not stop); \
            saved: Off. Choose Off or another mode to try again.";
        for off in [r#"{"enabled": false}"#, r#"{"speed": "fast"}"#] {
            d.write("config.json", off);
            assert_eq!(told(failed.clone()), (None, says.into()), "{off}");
            assert_eq!(told(json!({})).0, Some("off"), "{off}");
        }
        // On since: the config says it all.
        d.write("config.json", "{}");
        assert_eq!(told(failed).0, Some("everyone"));
    }

    #[test]
    fn a_config_left_by_a_keryx_that_is_gone_selects_nothing() {
        let d = setup("missing");
        d.write(
            PATHS_FILE,
            &json!({"config": d.0.join("config.json"), "heph": ORCH, "missing": true}).to_string(),
        );
        let s = open(&Reader::default(), &d, "heph");
        let says = "keryx now: not found, so nobody speaks; saved: Orchestrator only. \
            Install the keryx plugin, then choose again.";
        assert_eq!((s.tick, s.says.as_str()), (None, says));
    }

    #[test]
    fn without_the_paths_file_nothing_is_ticked() {
        let d = Scratch::new("no-paths");
        let s = open(&Reader::default(), &d, "heph");
        assert_eq!(s.tick, None);
        assert!(s.says.contains("fleet voices has not run"), "{s:?}");
        for bad in ["{}", r#"{"config": "", "heph": ""}"#, "[]"] {
            d.write(PATHS_FILE, bad);
            assert_eq!(paths(&d.0), None, "{bad}");
        }
    }

    #[test]
    fn a_slow_read_shows_unknown_holds_one_thread_and_frees_the_reader() {
        let r = Reader::default();
        let heph = || shown(&Keryx::Only(vec![ORCH.into()]), ORCH, "heph");
        let slow = move || {
            std::thread::sleep(Duration::from_millis(300));
            heph()
        };
        let s = r.read_with(slow, Duration::from_millis(20));
        assert_eq!(s.tick, None, "{s:?}");
        assert!(s.says.contains("did not answer in time"));
        // A second open that gives up while it is out starts no read.
        let s = r.read_with(|| panic!("a second read"), Duration::from_millis(20));
        assert!(s.says.contains("did not answer in time"), "{s:?}");
        // Once it lands the reader is free, and the next open reads afresh.
        assert_eq!(r.read_with(heph, TEST_WAIT), heph());
    }

    #[test]
    fn two_opens_at_once_both_show_keryx_and_never_read_together() {
        // The tray's Settings... opens the page and focuses it: two reads at once.
        let r = Reader::default();
        let live = Arc::new(Mutex::new((0, 0))); // reads out now, and the most ever
        let read = |live: &Arc<Mutex<(i32, i32)>>| {
            let live = Arc::clone(live);
            move || {
                {
                    let mut n = live.lock().unwrap();
                    n.0 += 1;
                    n.1 = n.1.max(n.0);
                }
                std::thread::sleep(Duration::from_millis(80));
                live.lock().unwrap().0 -= 1;
                shown(&Keryx::Off, ORCH, "off")
            }
        };
        std::thread::scope(|s| {
            let opens = [0; 3].map(|_| s.spawn(|| r.read_with(read(&live), TEST_WAIT)));
            for open in opens {
                assert_eq!(open.join().unwrap().tick, Some("off"));
            }
        });
        assert_eq!(*live.lock().unwrap(), (0, 1));
    }

    #[test]
    fn a_read_that_panics_does_not_leave_the_reader_busy() {
        let r = Reader::default();
        let s = r.read_with(|| panic!("a read fails"), Duration::from_millis(50));
        assert_eq!(s.tick, None);
        let ok = || shown(&Keryx::Off, ORCH, "off");
        assert_eq!(r.read_with(ok, TEST_WAIT), ok());
    }
}
