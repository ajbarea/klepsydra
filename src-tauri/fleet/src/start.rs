//! What a start does before any window exists: finish a reset asked for in the
//! last run, wait for the browser that run left, and settle GPU rendering and the
//! browser folder. All of it is decided here; the app (early.rs) sets the
//! environment it is told to, and says the lines once the log runs.

use std::path::{Path, PathBuf};

use log::Level;
use serde_json::{Map, Value};

use crate::prefs;

/// prefs.json's key: false turns GPU rendering off.
pub const GPU_KEY: &str = "gpu_rendering";
/// Read by WebView2, which adds it to the arguments the app gives it.
const ARGS_ENV: &str = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS";
const NO_GPU: &str = "--disable-gpu";
/// WebView2's own setting for the folder it keeps its data in.
const FOLDER_ENV: &str = "WEBVIEW2_USER_DATA_FOLDER";
/// Set beside [`ARGS_ENV`] when the flag there is the app's, so a restart,
/// which inherits both, takes out its own flag and never one of the user's.
const OURS_ENV: &str = "KLEPSYDRA_GPU_OFF";
/// The process id of the browser a restarting app leaves behind, for the start after it.
pub const BROWSER_ENV: &str = "KLEPSYDRA_OLD_BROWSER";

/// Present in the data folder from the reset's confirmation to the next start.
const RESET_MARK: &str = "reset-app-settings";
/// Present from a finished reset to the wall's next window, whose page then
/// drops what it keeps in the browser: panel widths, text sizes, folds.
const PAGES_MARK: &str = "reset-pages";
/// prefs.json as it was before a reset; the next free name when there is one.
const BACKUP: &str = "prefs.json.before-reset";
/// Present once the app has turned start at login on by itself.
pub const AUTOSTART_MARK: &str = "autostart-initialised";
/// Runs in the wall's page before its own scripts: once a window, so a later
/// reload keeps what was chosen since. The debug switch is set by hand.
const RESET_PAGES: &str = r#"(() => {
  if (sessionStorage.getItem("klepsydra.reset")) return;
  sessionStorage.setItem("klepsydra.reset", "1");
  for (const key of Object.keys(localStorage)) {
    if (key.startsWith("klepsydra.") && key !== "klepsydra.debug") localStorage.removeItem(key);
  }
})()"#;

/// Where this app stands.
pub struct At<'a> {
    /// Its data folder.
    pub dir: Option<PathBuf>,
    /// The data folder `KLEPSYDRA_DIR` names, when it does.
    pub own: Option<PathBuf>,
    /// The app's config folder, where the window places are unless `own` holds them.
    pub config: Option<PathBuf>,
    /// The file of window places, by name.
    pub places: &'a str,
    /// The older data folder, which may hold the start at login mark.
    pub old: Option<PathBuf>,
    /// Whether this is a test copy beside the installed app.
    pub second: bool,
    /// Whether the pages run in WebView2, which has the GPU switch and the folder.
    pub webview2: bool,
    /// Every key the app writes to prefs.json: what a reset clears.
    pub keys: &'a [&'a str],
}

/// What a start settled.
#[derive(Debug, Default, PartialEq)]
pub struct Start {
    /// Whether this run renders on the GPU: the saved choice, unless the old
    /// browser was still there. `None` where the app cannot switch it.
    pub gpu: Option<bool>,
    /// The environment to set, or to remove, before a window is made.
    pub env: Vec<(&'static str, Option<String>)>,
    /// What to say once the log runs, each with its event's name.
    pub says: Vec<(Level, &'static str, String)>,
    /// Whether keryx must be told the saved voices mode: it follows one only when
    /// told, so after a reset it still has the old. It serves the whole machine,
    /// so a second copy leaves it alone.
    pub tell_voices: bool,
}

/// Settle this start. `env` reads the environment; `ended` waits a while for a
/// process id and says whether that process is gone.
pub fn begin(at: &At, env: impl Fn(&str) -> Option<String>, ended: impl Fn(u32) -> bool) -> Start {
    let mut start = Start::default();
    let left = env(BROWSER_ENV).and_then(|pid| pid.parse::<u32>().ok());
    let ended = left.is_none_or(ended);
    start.env.push((BROWSER_ENV, None));
    // Before the switch is read, so a reset turns GPU rendering on again.
    let reset = at.dir.as_deref().map_or(Ok(None), |dir| reset(dir, at));
    // After a failure too: it may have got as far as the saved mode.
    start.tell_voices = reset != Ok(None) && !at.second;
    match reset {
        Ok(None) => {}
        Ok(Some(kept)) => start.says.push((
            Level::Info,
            "klepsydra.app_settings.reset",
            format!("app settings: reset to their defaults; {kept}"),
        )),
        Err(e) => start.says.push((
            Level::Error,
            "klepsydra.app_settings.reset_failed",
            format!("app settings: the reset did not finish: {e}"),
        )),
    }
    if !at.webview2 {
        return start;
    }
    // Two apps on one browser folder must give it the same arguments, or the
    // later one opens no window: GPU rendering would tie them.
    if env(FOLDER_ENV).unwrap_or_default().is_empty() {
        if let Some(own) = &at.own {
            let folder = own.join("EBWebView").to_string_lossy().into_owned();
            start.env.push((FOLDER_ENV, Some(folder)));
        }
    }
    let ours = env(OURS_ENV).is_some();
    if !ended {
        // The arguments the old browser was started with, which a restart
        // inherits, are the only ones a window opens with: the choice waits.
        start.gpu = Some(!ours);
        start.says.push((
            Level::Warn,
            "klepsydra.restart.browser_still_there",
            "restart: the old browser process was still there, so GPU rendering stays as it was; the saved choice applies at the next start".into(),
        ));
        return start;
    }
    let saved = at
        .dir
        .as_deref()
        .and_then(|d| prefs::read_at(&d.join(prefs::FILE)));
    let on = gpu_of(saved.as_ref());
    let (args, ours) = browser_args(env(ARGS_ENV).as_deref(), ours, on);
    start.env.push((ARGS_ENV, args));
    start.env.push((OURS_ENV, ours.then(|| "1".into())));
    start.gpu = Some(on);
    if !on {
        start.says.push((
            Level::Info,
            "klepsydra.gpu.off",
            "GPU rendering is off".into(),
        ));
    }
    start
}

fn gpu_of(prefs: Option<&Map<String, Value>>) -> bool {
    prefs
        .and_then(|p| p.get(GPU_KEY)?.as_bool())
        .unwrap_or(true)
}

/// WebView2's arguments for GPU rendering `on`, from those in the environment
/// now, and whether the flag among them is the app's own. `ours`: whether it
/// was in `now`. No arguments is `None`.
fn browser_args(now: Option<&str>, ours: bool, on: bool) -> (Option<String>, bool) {
    let mut args: Vec<&str> = now
        .unwrap_or_default()
        .split_whitespace()
        .filter(|a| !(ours && *a == NO_GPU))
        .collect();
    let add = !on && !args.contains(&NO_GPU);
    if add {
        args.push(NO_GPU);
    }
    ((!args.is_empty()).then(|| args.join(" ")), add)
}

/// The file of window places, `name`: beside the app's config, or in the data
/// folder `own` of an app that has one, so that a test copy never moves the
/// installed app's windows. Joined to the config folder, which a full path replaces.
pub fn places_file(own: Option<&Path>, name: &str) -> String {
    own.map_or(name.into(), |d| d.join(name).to_string_lossy().into_owned())
}

/// The first of `file`, `file-2`, `file-3`... in `dir` that is free: a second
/// reset never replaces the first one's backup.
fn free(dir: &Path, file: &str) -> PathBuf {
    std::iter::once(dir.join(file))
        .chain((2..).map(|n| dir.join(format!("{file}-{n}"))))
        .find(|p| std::fs::symlink_metadata(p).is_err())
        .expect("the names do not run out")
}

/// Leave the mark that asks the next start for a reset of `dir`.
pub fn ask_reset(dir: &Path) -> std::io::Result<()> {
    std::fs::write(dir.join(RESET_MARK), "")
}

/// Finish a reset asked for in `dir`: the app's keys leave prefs.json, which is
/// kept beside it first; start at login is decided afresh, as on a first run; the
/// window places go, and the pages' own storage with the wall's next window.
/// Nothing else is touched. Where the mark that asked will not go, or there is
/// no backup, or prefs.json is not saved, the reset ends there; a later file
/// that will not go does not keep the others. A second copy leaves the
/// installed app's older mark, and the storage too where the two share it.
/// `None` when no reset was asked for, else where the old settings are.
fn reset(dir: &Path, at: &At) -> Result<Option<String>, String> {
    let mark = dir.join(RESET_MARK);
    if !mark.exists() {
        return Ok(None);
    }
    let say = |what: &str, e: std::io::Error| format!("{what}: {e}");
    // First, so a reset that fails is not tried again at every start.
    std::fs::remove_file(&mark).map_err(|e| say(RESET_MARK, e))?;
    let file = dir.join(prefs::FILE);
    let mut kept = "there were none to keep".to_string();
    if file.exists() {
        let backup = free(dir, BACKUP);
        std::fs::copy(&file, &backup).map_err(|e| say(BACKUP, e))?;
        // A file that does not read has nothing to keep: the backup holds it.
        let mut others = prefs::read_at(&file).unwrap_or_default();
        others.retain(|k, _| !at.keys.contains(&k.as_str()));
        prefs::save_at(&file, others).map_err(|e| say(prefs::FILE, e))?;
        kept = format!("the old ones are in {}", backup.display());
    }
    let old = at.old.as_ref().filter(|_| !at.second);
    let places = at
        .config
        .as_ref()
        .map(|d| d.join(places_file(at.own.as_deref(), at.places)));
    let mut left = Vec::new();
    for file in [
        Some(dir.join(AUTOSTART_MARK)),
        old.map(|d| d.join(AUTOSTART_MARK)),
        places,
    ]
    .into_iter()
    .flatten()
    {
        match std::fs::remove_file(&file) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => {
                left.push(say(&file.display().to_string(), e));
            }
            _ => {}
        }
    }
    // WebView2's folder is each one's own, by `begin`; elsewhere the two share one.
    if at.webview2 || !at.second {
        if let Err(e) = std::fs::write(dir.join(PAGES_MARK), "") {
            left.push(say(PAGES_MARK, e));
        }
    }
    if left.is_empty() {
        Ok(Some(kept))
    } else {
        Err(left.join("; "))
    }
}

/// Make the wall's window with `make`, handing it the script its page runs first
/// when a reset left one to run. The mark goes once the window is there, so a
/// window that could not be made leaves it for the next.
pub fn make_wall<T, E>(
    dir: Option<&Path>,
    make: impl FnOnce(Option<&'static str>) -> Result<T, E>,
) -> Result<T, E> {
    let mark = dir.map(|d| d.join(PAGES_MARK)).filter(|m| m.exists());
    let made = make(mark.as_ref().map(|_| RESET_PAGES))?;
    if let Some(Err(e)) = mark.map(std::fs::remove_file) {
        log::warn!(event = "klepsydra.app_settings.mark_kept"; "app settings: the pages may be reset once more: {PAGES_MARK}: {e}");
    }
    Ok(made)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::collections::HashMap;

    const PLACES: &str = "places.json";
    const KEYS: [&str; 2] = ["theme", GPU_KEY];

    /// A folder of its own, gone when the test ends.
    struct Dir(PathBuf);

    impl Dir {
        fn new(name: &str) -> Self {
            let nanos = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos();
            let d = std::env::temp_dir().join(format!("klepsydra-start-{name}-{nanos}"));
            std::fs::create_dir_all(&d).unwrap();
            Self(d)
        }
        fn put(&self, file: &str, text: &str) -> PathBuf {
            let p = self.0.join(file);
            std::fs::create_dir_all(p.parent().unwrap()).unwrap();
            std::fs::write(&p, text).unwrap();
            p
        }
        fn text(&self, file: &str) -> Option<String> {
            std::fs::read_to_string(self.0.join(file)).ok()
        }
        fn has(&self, file: &str) -> bool {
            self.0.join(file).exists()
        }
        /// The installed app on this folder, in WebView2.
        fn app(&self) -> At<'static> {
            At {
                dir: Some(self.0.clone()),
                own: None,
                config: Some(self.0.join("config")),
                places: PLACES,
                old: Some(self.0.join("older")),
                second: false,
                webview2: true,
                keys: &KEYS,
            }
        }
    }

    impl Drop for Dir {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    type Env = HashMap<String, String>;

    /// One start: what it settled, with its environment set as the app sets it,
    /// which the next start inherits.
    fn start(at: &At, env: &mut Env, ended: impl Fn(u32) -> bool) -> Start {
        let got = begin(at, |n| env.get(n).cloned(), ended);
        for (name, value) in &got.env {
            match value {
                Some(v) => env.insert((*name).into(), v.clone()),
                None => env.remove(*name),
            };
        }
        got
    }

    fn no_wait(pid: u32) -> bool {
        panic!("waited for {pid}")
    }

    fn args(env: &Env) -> Option<&str> {
        env.get(ARGS_ENV).map(String::as_str)
    }

    fn said(start: &Start) -> String {
        start
            .says
            .iter()
            .map(|(l, _, t)| format!("{l} {t}\n"))
            .collect()
    }

    #[test]
    fn the_switch_goes_off_and_on_across_restarts_and_waits_for_each_old_browser() {
        let d = Dir::new("switch");
        let mut env = Env::from([(ARGS_ENV.into(), "--port=1".into())]);
        let first = start(&d.app(), &mut env, no_wait);
        assert_eq!((first.gpu, args(&env)), (Some(true), Some("--port=1")));
        assert_eq!(said(&first), "");
        for (on, want) in [
            (false, "--port=1 --disable-gpu"),
            (true, "--port=1"),
            (false, "--port=1 --disable-gpu"),
        ] {
            d.put(prefs::FILE, &format!("{{\"{GPU_KEY}\":{on}}}"));
            env.insert(BROWSER_ENV.into(), "42".into());
            let waited = RefCell::new(vec![]);
            let got = start(&d.app(), &mut env, |pid| {
                waited.borrow_mut().push(pid);
                true
            });
            assert_eq!(waited.into_inner(), [42]);
            assert_eq!((got.gpu, args(&env)), (Some(on), Some(want)));
            assert_eq!(
                env.contains_key(OURS_ENV),
                !on,
                "the flag is known as the app's own"
            );
            assert_eq!(said(&got).contains("GPU rendering is off"), !on);
            assert!(!env.contains_key(BROWSER_ENV), "only the next start waits");
        }
        // Started again by hand: still off, and the flag is there once.
        let again = start(&d.app(), &mut env, no_wait);
        assert_eq!(
            (again.gpu, args(&env)),
            (Some(false), Some("--port=1 --disable-gpu"))
        );
    }

    #[test]
    fn with_the_old_browser_still_there_the_arguments_stay_and_the_choice_waits() {
        let d = Dir::new("held");
        for on in [true, false] {
            let mut env = Env::new();
            d.put(prefs::FILE, &format!("{{\"{GPU_KEY}\":{on}}}"));
            start(&d.app(), &mut env, no_wait);
            let was = env.clone();
            d.put(prefs::FILE, &format!("{{\"{GPU_KEY}\":{}}}", !on));
            env.insert(BROWSER_ENV.into(), "42".into());
            let got = start(&d.app(), &mut env, |_| false);
            assert_eq!(env, was);
            assert_eq!(got.gpu, Some(on), "what it runs with, not what is saved");
            assert!(said(&got).starts_with("WARN restart: the old browser"));
            assert_eq!(start(&d.app(), &mut env, no_wait).gpu, Some(!on));
        }
    }

    #[test]
    fn the_users_own_flag_and_an_odd_process_id_are_left_alone() {
        let d = Dir::new("user");
        let mut env = Env::from([
            (ARGS_ENV.into(), "--disable-gpu --disable-gpu-vsync".into()),
            (BROWSER_ENV.into(), "not an id".into()),
        ]);
        let was = args(&env).map(String::from);
        for on in ["true", "false", "true", "\"no\""] {
            d.put(prefs::FILE, &format!("{{\"{GPU_KEY}\":{on}}}"));
            start(&d.app(), &mut env, no_wait);
            assert_eq!(args(&env), was.as_deref(), "saved {on}");
        }
    }

    #[test]
    fn nothing_is_reset_unless_asked_for() {
        let d = Dir::new("unasked");
        d.put(prefs::FILE, r#"{"theme":"plain"}"#);
        d.put(AUTOSTART_MARK, "");
        d.put("config/places.json", "{}");
        let got = start(&d.app(), &mut Env::new(), no_wait);
        assert_eq!((got.says.len(), got.tell_voices), (0, false));
        assert_eq!(d.text(prefs::FILE).as_deref(), Some(r#"{"theme":"plain"}"#));
        assert!(d.has(AUTOSTART_MARK) && d.has("config/places.json") && !d.has(PAGES_MARK));
    }

    #[test]
    fn a_reset_clears_the_apps_choices_once_and_leaves_the_fleet_alone() {
        let d = Dir::new("asked");
        let before = r#"{"distro":"Ubuntu","gpu_rendering":false,"theme":"plain"}"#;
        d.put(prefs::FILE, before);
        let mut env = Env::new();
        assert_eq!(start(&d.app(), &mut env, no_wait).gpu, Some(false));
        for mark in [AUTOSTART_MARK, "older/autostart-initialised"] {
            d.put(mark, "");
        }
        d.put("config/places.json", "{}");
        let fleet = [
            "fleet/s1.json",
            "fleet/s1.cleared",
            "queue.json",
            "needs.json",
            "ledger/2026-12.jsonl",
            "usage-1.json",
            "health.json",
            "keryx-paths.json",
            "logs/klepsydra.log",
            "older/usage-1.json",
        ];
        for f in fleet {
            d.put(f, f);
        }
        ask_reset(&d.0).unwrap();
        let got = start(&d.app(), &mut env, no_wait);
        assert_eq!(
            (got.gpu, args(&env)),
            (Some(true), None),
            "GPU rendering is on again"
        );
        assert_eq!(
            d.text(prefs::FILE).as_deref(),
            Some(r#"{"distro":"Ubuntu"}"#)
        );
        assert_eq!(
            d.text(BACKUP).as_deref(),
            Some(before),
            "the old choices are kept"
        );
        assert!(said(&got).starts_with("INFO app settings: reset to their defaults"));
        assert!(said(&got).contains(BACKUP) && got.tell_voices);
        for gone in [
            AUTOSTART_MARK,
            "older/autostart-initialised",
            "config/places.json",
        ] {
            assert!(!d.has(gone), "{gone}");
        }
        assert!(d.has(PAGES_MARK));
        for f in fleet {
            assert_eq!(
                d.text(f).as_deref(),
                Some(f),
                "{f} is not the app's to reset"
            );
        }
        let next = start(&d.app(), &mut env, no_wait);
        assert_eq!(
            (next.says.len(), next.tell_voices),
            (0, false),
            "once, not at every start"
        );
    }

    #[test]
    fn each_reset_keeps_its_own_backup_and_names_it() {
        let d = Dir::new("twice");
        ask_reset(&d.0).unwrap();
        let none = start(&d.app(), &mut Env::new(), no_wait);
        assert!(said(&none).contains("there were none to keep") && !d.has(prefs::FILE));
        for (text, kept, left) in [
            ("first, unreadable", BACKUP.to_string(), "{}"),
            (
                "\u{feff}{\"distro\":\"Ubuntu\",\"theme\":1}",
                format!("{BACKUP}-2"),
                r#"{"distro":"Ubuntu"}"#,
            ),
        ] {
            d.put(prefs::FILE, text);
            ask_reset(&d.0).unwrap();
            let got = start(&d.app(), &mut Env::new(), no_wait);
            assert!(said(&got).trim_end().ends_with(&kept), "{}", said(&got));
            assert_eq!(d.text(&kept).as_deref(), Some(text));
            assert_eq!(d.text(prefs::FILE).as_deref(), Some(left));
        }
        assert_eq!(d.text(BACKUP).as_deref(), Some("first, unreadable"));
    }

    /// A reset on `d` where one step cannot be done: it is an error that names
    /// `step`, and is not tried again.
    fn fails_at(d: &Dir, step: &str) {
        ask_reset(&d.0).unwrap();
        let got = start(&d.app(), &mut Env::new(), no_wait);
        let says = said(&got);
        assert!(
            says.starts_with("ERROR app settings: the reset did not finish"),
            "{step}: {says}"
        );
        assert!(says.contains(step), "{step}: {says}");
        assert!(got.tell_voices, "{step}");
        let copy = At {
            second: true,
            ..d.app()
        };
        ask_reset(&d.0).unwrap();
        assert!(
            !start(&copy, &mut Env::new(), no_wait).tell_voices,
            "{step}, in a copy"
        );
        let next = start(&d.app(), &mut Env::new(), no_wait);
        assert!(!said(&next).contains("reset"), "{step}: tried again");
    }

    const CHOSEN: &str = r#"{"theme":"plain"}"#;

    /// Else every start after would reset again.
    #[test]
    fn a_request_that_cannot_be_taken_away_is_not_acted_on() {
        let d = Dir::new("stuck-request");
        d.put(prefs::FILE, CHOSEN);
        d.put("config/places.json", "{}");
        d.put(
            "reset-app-settings/held",
            "a folder is not removed as a file",
        );
        for _ in 0..2 {
            let says = said(&start(&d.app(), &mut Env::new(), no_wait));
            assert!(
                says.starts_with(
                    "ERROR app settings: the reset did not finish: reset-app-settings"
                ),
                "{says}"
            );
            assert_eq!(d.text(prefs::FILE).as_deref(), Some(CHOSEN));
            assert!(d.has("config/places.json") && !d.has(BACKUP) && !d.has(PAGES_MARK));
        }
    }

    #[cfg(unix)]
    #[test]
    fn with_no_backup_nothing_is_reset() {
        use std::os::unix::fs::PermissionsExt;
        let d = Dir::new("no-backup");
        let prefs = d.put(prefs::FILE, CHOSEN);
        d.put("config/places.json", "{}");
        let mode =
            |m| std::fs::set_permissions(&prefs, std::fs::Permissions::from_mode(m)).unwrap();
        mode(0o000); // it cannot be read, so not copied, but could still be replaced
        fails_at(&d, BACKUP);
        mode(0o600);
        assert_eq!(d.text(prefs::FILE).as_deref(), Some(CHOSEN));
        assert!(d.has("config/places.json") && !d.has(PAGES_MARK));
    }

    #[test]
    fn a_prefs_file_that_is_not_saved_is_no_reset() {
        let d = Dir::new("no-save");
        d.put(prefs::FILE, CHOSEN);
        d.put("config/places.json", "{}");
        d.put(
            "prefs.json.tmp/held",
            "a folder stands where the new file is written",
        );
        fails_at(&d, prefs::FILE);
        assert_eq!(d.text(prefs::FILE).as_deref(), Some(CHOSEN));
        assert_eq!(d.text(BACKUP).as_deref(), Some(CHOSEN));
        assert!(d.has("config/places.json") && !d.has(PAGES_MARK));
    }

    #[test]
    fn a_later_file_that_will_not_go_keeps_nothing_else_from_the_reset() {
        for (held, step) in [
            ("autostart-initialised/held", AUTOSTART_MARK),
            ("reset-pages/held", PAGES_MARK),
        ] {
            let d = Dir::new("stuck");
            d.put(prefs::FILE, CHOSEN);
            d.put(held, "a folder is neither removed nor written as a file");
            d.put("config/places.json", "{}");
            fails_at(&d, step);
            assert_eq!(d.text(prefs::FILE).as_deref(), Some("{}"));
            assert!(!d.has("config/places.json") && d.has(PAGES_MARK));
        }
    }

    #[test]
    fn an_app_with_its_own_data_folder_keeps_its_places_and_browser_folder_there() {
        let d = Dir::new("own");
        let own = d.0.join("own");
        for second in [true, false] {
            for webview2 in [true, false] {
                std::fs::create_dir_all(&own).unwrap();
                for f in [
                    "own/places.json",
                    "config/places.json",
                    "older/autostart-initialised",
                ] {
                    d.put(f, "");
                }
                ask_reset(&own).unwrap();
                let at = At {
                    dir: Some(own.clone()),
                    own: Some(own.clone()),
                    second,
                    webview2,
                    ..d.app()
                };
                let mut env = Env::new();
                let got = start(&at, &mut env, no_wait);
                let folder = own.join("EBWebView").to_string_lossy().into_owned();
                assert_eq!(env.get(FOLDER_ENV), webview2.then_some(&folder));
                assert_eq!(got.gpu, webview2.then_some(true));
                assert!(!d.has("own/places.json") && d.has("config/places.json"));
                // A second copy leaves the installed app's mark, voices and shared storage.
                assert_eq!(d.has("older/autostart-initialised"), second);
                assert_eq!(got.tell_voices, !second);
                assert_eq!(d.has("own/reset-pages"), webview2 || !second);
                std::fs::remove_dir_all(&own).unwrap();
            }
        }
        let at = At {
            own: Some(own),
            ..d.app()
        };
        for (named, want) in [
            ("/named", "/named"),
            (
                "",
                at.own.as_ref().unwrap().join("EBWebView").to_str().unwrap(),
            ),
        ] {
            let mut env = Env::from([(FOLDER_ENV.into(), named.into())]);
            start(&at, &mut env, no_wait);
            assert_eq!(env[FOLDER_ENV], want);
        }
        let mut env = Env::new();
        start(&d.app(), &mut env, no_wait);
        assert!(
            !env.contains_key(FOLDER_ENV),
            "the installed app keeps the folder it has"
        );
    }

    #[test]
    fn the_wall_page_is_reset_with_the_first_window_that_is_made() {
        let d = Dir::new("wall");
        let dir = Some(d.0.as_path());
        assert_eq!(make_wall(dir, Ok::<_, ()>), Ok(None));
        d.put(PAGES_MARK, "");
        let failed = make_wall(dir, |script| {
            assert_eq!(script, Some(RESET_PAGES));
            Err::<(), _>("no window")
        });
        assert_eq!(failed, Err("no window"));
        let made = make_wall(dir, |script| {
            assert!(d.has(PAGES_MARK), "not before the window is there");
            Ok::<_, ()>(script)
        });
        assert_eq!(made, Ok(Some(RESET_PAGES)));
        assert!(!d.has(PAGES_MARK));
        assert_eq!(make_wall(dir, Ok::<_, ()>), Ok(None));
        assert_eq!(make_wall(None, Ok::<_, ()>), Ok(None));
    }
}
