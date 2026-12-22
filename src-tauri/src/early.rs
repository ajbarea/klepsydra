//! What a start does before any window exists: finish a reset asked for in the
//! last run, and turn GPU rendering off when it was. Both wait for a restart:
//! WebView2 reads its arguments as it starts, and a running app would save its
//! window places again on the way out, over a reset.

use std::path::{Path, PathBuf};

use serde_json::{Map, Value};
use tauri::plugin::{Builder, TauriPlugin};
use tauri::{AppHandle, Manager, Wry};

/// prefs.json's key: false turns GPU rendering off.
const GPU_KEY: &str = "gpu_rendering";
/// Read by WebView2, which adds it to the arguments the app gives it.
const ARGS_ENV: &str = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS";
const NO_GPU: &str = "--disable-gpu";
/// Set beside [`ARGS_ENV`] when the flag there is the app's, so a restart,
/// which inherits both, takes out its own flag and never one of the user's.
const OURS_ENV: &str = "KLEPSYDRA_GPU_OFF";

/// Present in the data folder from the reset's confirmation to the next start.
const RESET_MARK: &str = "reset-app-settings";
/// Present from a finished reset to the wall's next window, whose page then
/// drops what it keeps in the browser: panel widths, text sizes, folds.
const PAGES_MARK: &str = "reset-pages";
/// prefs.json as it was before a reset; the next free name when there is one.
const BACKUP: &str = "prefs.json.before-reset";
/// Runs in the wall's page before its own scripts: once a window, so a later
/// reload keeps what was chosen since. The debug switch is set by hand.
pub const RESET_PAGES: &str = r#"(() => {
  if (sessionStorage.getItem("klepsydra.reset")) return;
  sessionStorage.setItem("klepsydra.reset", "1");
  for (const key of Object.keys(localStorage)) {
    if (key.startsWith("klepsydra.") && key !== "klepsydra.debug") localStorage.removeItem(key);
  }
})()"#;
/// The process id of the browser a restarting app leaves behind, for the start after it.
const BROWSER_ENV: &str = "KLEPSYDRA_OLD_BROWSER";
/// How long a restart waits for that browser to end.
#[cfg(windows)]
const BROWSER_WAIT_MS: u32 = 10_000;
/// Present once the app has turned start at login on by itself (main.rs).
pub const AUTOSTART_MARK: &str = "autostart-initialised";

/// Every key the app writes to prefs.json (settings.test.js holds it to the
/// code): what a reset clears. Any other key, such as the distro set by hand,
/// stays.
const APP_KEYS: [&str; 20] = [
    crate::meter::KEY,
    crate::fleet::DENSITY_KEY,
    crate::fleet::LAYOUT_KEY,
    crate::split::SPLIT_KEY,
    crate::launch::LAST_ENGINE,
    crate::launch::DEFAULT_ENGINE,
    crate::phone::PREF,
    klepsydra_fleet::opacity::KEY,
    klepsydra_fleet::theme::KEY,
    klepsydra_fleet::voices::KEY,
    GPU_KEY,
    "launch_dir",
    "zoom",
    "zoom_compact",
    "layout",
    "ping",
    "home",
    "last",
    "ledger_width",
    "needs_width",
];

fn gpu_of(prefs: Option<&Map<String, Value>>) -> bool {
    prefs
        .and_then(|p| p.get(GPU_KEY)?.as_bool())
        .unwrap_or(true)
}

/// Whether GPU rendering is on; `None` where the app cannot switch it.
pub fn gpu(app: &AppHandle) -> Option<bool> {
    cfg!(windows).then(|| gpu_of(crate::read_prefs(app).as_ref()))
}

/// Turn GPU rendering on or off, and restart.
pub fn set_gpu(app: &AppHandle, on: bool) {
    if crate::write_pref(app, GPU_KEY, Value::Bool(on)) {
        log::info!(gpu = on; "GPU rendering switched; restarting");
        restart(app);
    }
}

/// Ask for a reset at the next start, and restart.
pub fn reset_and_restart(app: &AppHandle) {
    let Some(dir) = crate::klepsydra_dir(app) else {
        return;
    };
    match std::fs::write(dir.join(RESET_MARK), "") {
        Ok(()) => {
            log::info!("app settings: reset asked for; restarting");
            restart(app);
        }
        Err(e) => log::error!("app settings: not reset, the data folder took no mark: {e}"),
    }
}

/// Restart, telling the next start which browser process this one leaves. A
/// window made while that one still holds the data folder fails when its
/// arguments differ, and trying again does not help (Microsoft's WebView2
/// reference, ERROR_INVALID_STATE).
fn restart(app: &AppHandle) {
    #[cfg(windows)]
    if let Some(window) = app.get_webview_window("main") {
        // Runs before the restart asked for below: both go through the main thread, in order.
        let told = window.with_webview(|view| {
            let mut pid = 0;
            // SAFETY: the controller is alive for this call, and `pid` outlives it.
            let read = unsafe {
                view.controller()
                    .CoreWebView2()
                    .and_then(|core| core.BrowserProcessId(&mut pid))
            };
            match read {
                Ok(()) => std::env::set_var(BROWSER_ENV, pid.to_string()),
                Err(e) => log::warn!("restart: the browser process has no id: {e}"),
            }
        });
        if let Err(e) = told {
            log::warn!("restart: the browser process was not asked for: {e}");
        }
    }
    app.request_restart();
}

/// Whether the browser of the app this one replaces has ended, waiting for it a
/// while; true for a start that replaces none.
fn old_browser_ended() -> bool {
    let pid = std::env::var(BROWSER_ENV).ok().and_then(|p| p.parse().ok());
    std::env::remove_var(BROWSER_ENV);
    pid.is_none_or(ended)
}

#[cfg(windows)]
fn ended(pid: u32) -> bool {
    use windows::Win32::Foundation::{CloseHandle, WAIT_OBJECT_0};
    use windows::Win32::System::Threading::{
        OpenProcess, WaitForSingleObject, PROCESS_SYNCHRONIZE,
    };
    // SAFETY: the handle is this call's own, and closed once.
    unsafe {
        let Ok(process) = OpenProcess(PROCESS_SYNCHRONIZE, false, pid) else {
            return true; // no such process any more
        };
        let ended = WaitForSingleObject(process, BROWSER_WAIT_MS) == WAIT_OBJECT_0;
        let _ = CloseHandle(process);
        ended
    }
}

#[cfg(not(windows))]
fn ended(_: u32) -> bool {
    true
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

/// The first of `file`, `file-2`, `file-3`... in `dir` that is free: a second
/// reset never replaces the first one's backup.
fn free(dir: &Path, file: &str) -> PathBuf {
    std::iter::once(dir.join(file))
        .chain((2..).map(|n| dir.join(format!("{file}-{n}"))))
        .find(|p| std::fs::symlink_metadata(p).is_err())
        .expect("the names do not run out")
}

/// Whether the wall's page has still to drop what it keeps, asked once.
pub fn pages_to_reset(app: &AppHandle) -> bool {
    crate::klepsydra_dir(app).is_some_and(|d| std::fs::remove_file(d.join(PAGES_MARK)).is_ok())
}

/// Finish a reset asked for in `dir`: the app's keys leave prefs.json, which
/// is kept beside it first, and start at login is decided afresh, as on a
/// first run. `places` is the file of window places, `old` the older folder
/// that may hold the start at login mark, `pages` whether the pages' browser
/// storage is this app's to reset too. Nothing else in the folder is touched.
/// False when none was asked for.
fn reset(
    dir: &Path,
    places: Option<&Path>,
    old: Option<&Path>,
    pages: bool,
) -> Result<bool, String> {
    let mark = dir.join(RESET_MARK);
    if !mark.exists() {
        return Ok(false);
    }
    let say = |what: &str, e: std::io::Error| format!("{what}: {e}");
    // First, so a reset that fails is not tried again at every start.
    std::fs::remove_file(&mark).map_err(|e| say(RESET_MARK, e))?;
    let prefs = dir.join(crate::PREFS_FILE);
    if prefs.exists() {
        std::fs::copy(&prefs, free(dir, BACKUP)).map_err(|e| say(BACKUP, e))?;
        // A file that does not read has nothing to keep: the backup holds it.
        let mut kept = crate::read_prefs_at(&prefs).unwrap_or_default();
        kept.retain(|k, _| !APP_KEYS.contains(&k.as_str()));
        crate::save_prefs_at(&prefs, kept).map_err(|e| say(crate::PREFS_FILE, e))?;
    }
    for file in [
        Some(dir.join(AUTOSTART_MARK)),
        old.map(|d| d.join(AUTOSTART_MARK)),
        places.map(Path::to_path_buf),
    ]
    .into_iter()
    .flatten()
    {
        match std::fs::remove_file(&file) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => {
                return Err(say(&file.display().to_string(), e))
            }
            _ => {}
        }
    }
    if pages {
        std::fs::write(dir.join(PAGES_MARK), "").map_err(|e| say(PAGES_MARK, e))?;
    }
    Ok(true)
}

/// What the start did, for the log, which starts after it: the reset, and
/// whether the browser before it ended in time.
pub struct Done(Result<bool, String>, bool);

/// keryx follows a mode only when told, so after a reset it still has the old
/// one. It serves the whole machine: a copy with a data folder of its own
/// leaves it alone.
fn follow_voices() {
    if crate::own_dir().is_none() {
        crate::launch::apply_voices();
    }
}

/// Say in the log what the start did.
pub fn report(app: &AppHandle) {
    let done = app.try_state::<Done>();
    if let Some(Done(_, false)) = done.as_deref() {
        log::warn!("restart: the old browser process was still there, so this start keeps its GPU rendering; the choice applies at the next one");
    }
    match done.as_deref() {
        Some(Done(Ok(true), _)) => {
            log::info!("app settings: reset to their defaults; the old ones are in {BACKUP}");
            follow_voices();
        }
        Some(Done(Err(e), _)) => {
            log::error!("app settings: the reset did not finish: {e}");
            follow_voices(); // it may have got as far as the saved mode
        }
        _ => {}
    }
    if gpu(app) == Some(false) {
        log::info!("GPU rendering is off");
    }
}

/// Registered before every other plugin: Tauri sets plugins up in order, and
/// makes the windows after them.
pub fn plugin() -> TauriPlugin<Wry> {
    Builder::new("early")
        .setup(|app, _| {
            let ended = old_browser_ended();
            // Before the switch is read, so a reset turns GPU rendering on again.
            if let Some(dir) = crate::klepsydra_dir(app) {
                let own = crate::own_dir().is_none();
                let config = app.path().app_config_dir().ok();
                let places = config.map(|d| d.join(crate::places_file()));
                let old = own.then(|| crate::legacy_dir(app)).flatten();
                // A copy with a data folder of its own may still share the
                // installed app's browser storage, and then leaves it.
                let pages = own || std::env::var_os("WEBVIEW2_USER_DATA_FOLDER").is_some();
                app.manage(Done(
                    reset(&dir, places.as_deref(), old.as_deref(), pages),
                    ended,
                ));
            }
            // The old browser still there: the arguments it was started with, which
            // a restart inherits, are the only ones a window opens with.
            if let Some(on) = gpu(app).filter(|_| ended) {
                let ours = std::env::var_os(OURS_ENV).is_some();
                let (args, ours) = browser_args(std::env::var(ARGS_ENV).ok().as_deref(), ours, on);
                match args {
                    Some(args) => std::env::set_var(ARGS_ENV, args),
                    None => std::env::remove_var(ARGS_ENV),
                }
                if ours {
                    std::env::set_var(OURS_ENV, "1");
                } else {
                    std::env::remove_var(OURS_ENV);
                }
            }
            Ok(())
        })
        .build()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    /// A data folder of its own, gone when the test ends.
    struct Dir(PathBuf);

    impl Dir {
        fn new(name: &str) -> Self {
            let nanos = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos();
            let d = std::env::temp_dir().join(format!("klepsydra-early-{name}-{nanos}"));
            let _ = std::fs::remove_dir_all(&d);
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
    }

    impl Drop for Dir {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn the_gpu_flag_is_added_once_and_only_the_apps_own_is_taken_out() {
        let user = Some("--remote-debugging-port=9333 --disable-gpu");
        let vsync = Some("--disable-gpu-vsync");
        let flag = Some("--disable-gpu");
        for (now, ours, on, want, own) in [
            (None, false, true, None, false),
            (None, false, false, flag, true),
            (flag, true, false, flag, true),
            (flag, true, true, None, false),
            (Some("--a --disable-gpu"), true, true, Some("--a"), false),
            (Some("--a"), false, false, Some("--a --disable-gpu"), true),
            (user, false, true, user, false),
            // Off with the user's own flag there: one flag, still theirs, so on leaves it.
            (user, false, false, user, false),
            (vsync, true, true, vsync, false),
        ] {
            let got = browser_args(now, ours, on);
            assert_eq!(
                (got.0.as_deref(), got.1),
                (want, own),
                "{now:?} ours {ours} on {on}"
            );
        }
    }

    #[test]
    fn a_start_that_replaces_no_app_waits_for_none() {
        assert!(old_browser_ended());
    }

    #[test]
    fn gpu_rendering_is_on_until_saved_off() {
        let of = |v: Value| gpu_of(v.as_object());
        assert!(gpu_of(None));
        assert!(of(serde_json::json!({})));
        assert!(of(serde_json::json!({"gpu_rendering": "no"})));
        assert!(!of(serde_json::json!({"gpu_rendering": false})));
    }

    #[test]
    fn nothing_is_reset_unless_asked_for() {
        let d = Dir::new("unasked");
        d.put("prefs.json", r#"{"theme":"plain"}"#);
        d.put(AUTOSTART_MARK, "");
        let places = d.put("places.json", "{}");
        assert_eq!(reset(&d.0, Some(&places), None, false), Ok(false));
        assert_eq!(
            d.text("prefs.json").as_deref(),
            Some(r#"{"theme":"plain"}"#)
        );
        assert!(d.0.join(AUTOSTART_MARK).exists() && places.exists());
    }

    #[test]
    fn a_reset_clears_the_apps_choices_and_leaves_the_fleet_alone() {
        let d = Dir::new("asked");
        let mut prefs: Map<String, Value> =
            APP_KEYS.iter().map(|k| ((*k).into(), 1.into())).collect();
        prefs.insert("distro".into(), "Ubuntu".into());
        let before = Value::Object(prefs).to_string();
        d.put("prefs.json", &before);
        d.put(AUTOSTART_MARK, "");
        let places = d.put("places.json", "{}");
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
        ];
        for f in fleet {
            d.put(f, f);
        }
        d.put(RESET_MARK, "");
        assert_eq!(reset(&d.0, Some(&places), None, false), Ok(true));
        assert_eq!(
            d.text("prefs.json").as_deref(),
            Some(r#"{"distro":"Ubuntu"}"#)
        );
        assert_eq!(d.text(BACKUP), Some(before), "the old choices are kept");
        assert!(!places.exists() && !d.0.join(AUTOSTART_MARK).exists());
        for f in fleet {
            assert_eq!(
                d.text(f).as_deref(),
                Some(f),
                "{f} is not the app's to reset"
            );
        }
        assert_eq!(
            reset(&d.0, Some(&places), None, false),
            Ok(false),
            "once, not at every start"
        );
    }

    #[test]
    fn a_reset_copes_with_no_prefs_and_with_prefs_that_do_not_read() {
        let d = Dir::new("odd");
        d.put(RESET_MARK, "");
        assert_eq!(reset(&d.0, None, None, false), Ok(true));
        assert_eq!(d.text("prefs.json"), None);
        d.put("prefs.json", r#"{"theme":"#);
        d.put(RESET_MARK, "");
        assert_eq!(reset(&d.0, None, None, false), Ok(true));
        assert_eq!(d.text("prefs.json").as_deref(), Some("{}"));
        assert_eq!(d.text(BACKUP).as_deref(), Some(r#"{"theme":"#));
    }

    #[test]
    fn a_second_reset_keeps_the_first_ones_backup() {
        let d = Dir::new("twice");
        for text in ["first, unreadable", r#"{"theme":"plain"}"#] {
            d.put("prefs.json", text);
            d.put(RESET_MARK, "");
            assert_eq!(reset(&d.0, None, None, false), Ok(true));
        }
        assert_eq!(d.text(BACKUP).as_deref(), Some("first, unreadable"));
        assert_eq!(
            d.text(&format!("{BACKUP}-2")).as_deref(),
            Some(r#"{"theme":"plain"}"#)
        );
    }

    #[test]
    fn a_reset_that_fails_is_not_tried_again_and_loses_nothing() {
        let d = Dir::new("fails");
        d.put("prefs.json/held", "a folder stands in the file's place");
        d.put(RESET_MARK, "");
        assert!(reset(&d.0, None, None, false).is_err());
        assert!(d.text("prefs.json/held").is_some());
        assert_eq!(reset(&d.0, None, None, false), Ok(false));
    }

    #[test]
    fn a_byte_order_mark_costs_no_hand_set_key() {
        let d = Dir::new("bom");
        d.put(
            "prefs.json",
            "\u{feff}{\"distro\":\"Ubuntu\",\"ping\":true}",
        );
        d.put(RESET_MARK, "");
        assert_eq!(reset(&d.0, None, None, false), Ok(true));
        assert_eq!(
            d.text("prefs.json").as_deref(),
            Some(r#"{"distro":"Ubuntu"}"#)
        );
    }

    #[test]
    fn the_pages_and_the_older_login_mark_are_reset_only_when_the_apps_own() {
        let (d, old) = (Dir::new("pages"), Dir::new("older"));
        old.put(AUTOSTART_MARK, "");
        let places = d.put("places.json", "{}");
        d.put(RESET_MARK, "");
        assert_eq!(reset(&d.0, None, None, false), Ok(true));
        assert!(!d.0.join(PAGES_MARK).exists() && old.0.join(AUTOSTART_MARK).exists());
        d.put(RESET_MARK, "");
        assert_eq!(reset(&d.0, Some(&places), Some(&old.0), true), Ok(true));
        assert!(d.0.join(PAGES_MARK).exists() && !old.0.join(AUTOSTART_MARK).exists());
    }
}
