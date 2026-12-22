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
/// WebView2's own setting for the folder it keeps its data in.
const FOLDER_ENV: &str = "WEBVIEW2_USER_DATA_FOLDER";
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

/// Whether this run renders on the GPU; `None` where the app cannot switch it.
/// Not always the saved choice: see [`Start`].
pub fn gpu(app: &AppHandle) -> Option<bool> {
    app.try_state::<Start>().and_then(|s| s.gpu)
}

/// Turn GPU rendering on or off, and restart.
pub fn set_gpu(app: &AppHandle, on: bool) {
    if crate::write_pref(app, GPU_KEY, Value::Bool(on)) {
        log::info!(gpu = on; "GPU rendering switched; restarting");
        restart(app);
    }
}

/// Leave the mark that asks the next start for a reset of `dir`.
fn ask(dir: &Path) -> std::io::Result<()> {
    std::fs::write(dir.join(RESET_MARK), "")
}

/// Ask for a reset at the next start, and restart.
pub fn reset_and_restart(app: &AppHandle) {
    let Some(dir) = crate::klepsydra_dir(app) else {
        return;
    };
    match ask(&dir) {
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

/// Whether the browser of the app this one replaces has ended, by [`BROWSER_ENV`]'s
/// text; `wait` waits for a process id a while. True for a start that replaces none.
fn old_browser_ended(left: Option<&str>, wait: impl Fn(u32) -> bool) -> bool {
    left.and_then(|pid| pid.parse::<u32>().ok())
        .is_none_or(wait)
}

#[cfg(windows)]
fn ended(pid: u32, within_ms: u32) -> bool {
    use windows::Win32::Foundation::{CloseHandle, WAIT_OBJECT_0};
    use windows::Win32::System::Threading::{
        OpenProcess, WaitForSingleObject, PROCESS_SYNCHRONIZE,
    };
    // SAFETY: the handle is this call's own, and closed once.
    unsafe {
        let Ok(process) = OpenProcess(PROCESS_SYNCHRONIZE, false, pid) else {
            return true; // no such process any more
        };
        let ended = WaitForSingleObject(process, within_ms) == WAIT_OBJECT_0;
        let _ = CloseHandle(process);
        ended
    }
}

#[cfg(not(windows))]
fn ended(_: u32, _: u32) -> bool {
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

/// The environment a start opens its windows with, or `None` to leave it as it
/// is; and whether that run renders on the GPU. `ended`: whether the old browser
/// has. Still there, the arguments it was started with, which a restart
/// inherits, are the only ones a window opens with, so the saved choice waits.
fn start_args(
    ended: bool,
    saved: bool,
    now: Option<&str>,
    ours: bool,
) -> (Option<(Option<String>, bool)>, bool) {
    if ended {
        (Some(browser_args(now, ours, saved)), saved)
    } else {
        (None, !ours)
    }
}

/// The file of window places: beside the app's config, or in the data folder
/// `own` of a copy that has one, so that it never moves the installed app's
/// windows. The plugin joins it to the config folder, which a full path replaces.
pub fn places_file(own: Option<&Path>) -> String {
    let name = tauri_plugin_window_state::DEFAULT_FILENAME;
    own.map_or(name.into(), |d| d.join(name).to_string_lossy().into_owned())
}

/// What a reset clears besides prefs.json and the start at login mark beside it.
#[derive(Default)]
struct Also {
    /// The file of window places.
    places: Option<PathBuf>,
    /// The older folder, which may hold the start at login mark.
    old: Option<PathBuf>,
    /// The pages' browser storage.
    pages: bool,
}

/// What is this app's to reset. A `second` copy leaves the installed app's older
/// mark, and the pages' storage too where the two share it (`shared`).
fn also(
    own: Option<&Path>,
    config: Option<&Path>,
    old: Option<PathBuf>,
    second: bool,
    shared: bool,
) -> Also {
    Also {
        places: config.map(|d| d.join(places_file(own))),
        old: old.filter(|_| !second),
        pages: !(second && shared),
    }
}

/// The browser folder for an app whose data folder is its `own`, unless one is
/// `named` already. Two apps on one browser folder must give it the same
/// arguments, or the later one opens no window: GPU rendering would tie them.
fn browser_folder(own: Option<&Path>, named: Option<&str>) -> Option<PathBuf> {
    own.filter(|_| named.unwrap_or_default().is_empty())
        .map(|d| d.join("EBWebView"))
}

/// The first of `file`, `file-2`, `file-3`... in `dir` that is free: a second
/// reset never replaces the first one's backup.
fn free(dir: &Path, file: &str) -> PathBuf {
    std::iter::once(dir.join(file))
        .chain((2..).map(|n| dir.join(format!("{file}-{n}"))))
        .find(|p| std::fs::symlink_metadata(p).is_err())
        .expect("the names do not run out")
}

/// Whether the wall's page has still to drop what it keeps.
pub fn pages_to_reset(app: &AppHandle) -> bool {
    crate::klepsydra_dir(app).is_some_and(|d| d.join(PAGES_MARK).exists())
}

/// The window whose page drops it is made.
pub fn pages_reset(app: &AppHandle) {
    if let Some(Err(e)) =
        crate::klepsydra_dir(app).map(|d| std::fs::remove_file(d.join(PAGES_MARK)))
    {
        log::warn!("app settings: the pages may be reset once more: {PAGES_MARK}: {e}");
    }
}

/// Finish a reset asked for in `dir`: the app's keys leave prefs.json, which
/// is kept beside it first, and start at login is decided afresh, as on a
/// first run, and `also` goes. Nothing else in the folder is touched. A file
/// that will not go does not keep the others. False when none was asked for.
fn reset(dir: &Path, also: &Also) -> Result<bool, String> {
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
    let mut left = Vec::new();
    for file in [
        Some(dir.join(AUTOSTART_MARK)),
        also.old.as_ref().map(|d| d.join(AUTOSTART_MARK)),
        also.places.clone(),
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
    if also.pages {
        if let Err(e) = std::fs::write(dir.join(PAGES_MARK), "") {
            left.push(say(PAGES_MARK, e));
        }
    }
    if left.is_empty() {
        Ok(true)
    } else {
        Err(left.join("; "))
    }
}

/// What this start did, before the log could say so.
pub struct Start {
    reset: Result<bool, String>,
    /// Whether the browser before it ended in time.
    ended: bool,
    /// Whether this run renders on the GPU: the saved choice, unless the old
    /// browser was still there. `None` where the app cannot switch it.
    gpu: Option<bool>,
}

/// keryx follows a mode only when told, so after a reset it still has the old
/// one. It serves the whole machine: a second copy leaves it alone.
fn follow_voices() {
    if !crate::second_copy() {
        crate::launch::apply_voices();
    }
}

/// Say in the log what the start did.
pub fn report(app: &AppHandle) {
    let Some(start) = app.try_state::<Start>() else {
        return;
    };
    match &start.reset {
        Ok(true) => {
            log::info!("app settings: reset to their defaults; the old ones are in {BACKUP}");
            follow_voices();
        }
        Ok(false) => {}
        Err(e) => {
            log::error!("app settings: the reset did not finish: {e}");
            follow_voices(); // it may have got as far as the saved mode
        }
    }
    if let Some(on) = start.gpu {
        if !start.ended {
            log::warn!(gpu = on; "restart: the old browser process was still there, so GPU rendering stays as it was; the saved choice applies at the next start");
        } else if !on {
            log::info!("GPU rendering is off");
        }
    }
}

/// Registered before every other plugin: Tauri sets plugins up in order, and
/// makes the windows after them.
pub fn plugin() -> TauriPlugin<Wry> {
    Builder::new("early")
        .setup(|app, _| {
            let var = |name: &str| std::env::var(name).ok();
            let ended = old_browser_ended(var(BROWSER_ENV).as_deref(), |pid| {
                ended(pid, BROWSER_WAIT_MS)
            });
            std::env::remove_var(BROWSER_ENV);
            if cfg!(windows) {
                let own = crate::own_dir();
                if let Some(d) = browser_folder(own.as_deref(), var(FOLDER_ENV).as_deref()) {
                    std::env::set_var(FOLDER_ENV, d);
                }
            }
            // Before the switch is read, so a reset turns GPU rendering on again.
            let reset = crate::klepsydra_dir(app).map_or(Ok(false), |dir| {
                let also = also(
                    crate::own_dir().as_deref(),
                    app.path().app_config_dir().ok().as_deref(),
                    crate::legacy_dir(app),
                    crate::second_copy(),
                    !cfg!(windows), // there the browser folder is each one's own, as above
                );
                reset(&dir, &also)
            });
            let gpu = cfg!(windows).then(|| {
                let saved = gpu_of(crate::read_prefs(app).as_ref());
                let ours = std::env::var_os(OURS_ENV).is_some();
                let (env, on) = start_args(ended, saved, var(ARGS_ENV).as_deref(), ours);
                if let Some((args, ours)) = env {
                    set_or_remove(ARGS_ENV, args.as_deref());
                    set_or_remove(OURS_ENV, ours.then_some("1"));
                }
                on
            });
            app.manage(Start { reset, ended, gpu });
            Ok(())
        })
        .build()
}

fn set_or_remove(name: &str, value: Option<&str>) {
    match value {
        Some(v) => std::env::set_var(name, v),
        None => std::env::remove_var(name),
    }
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

    fn with(places: &Path) -> Also {
        Also {
            places: Some(places.into()),
            ..Also::default()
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
    fn a_start_waits_for_the_browser_it_replaces_and_for_no_other() {
        let never = |_| -> bool { panic!("nothing to wait for") };
        assert!(old_browser_ended(None, never));
        assert!(old_browser_ended(Some("not an id"), never));
        for answer in [true, false] {
            let waited = |pid| {
                assert_eq!(pid, 4242);
                answer
            };
            assert_eq!(old_browser_ended(Some("4242"), waited), answer);
        }
    }

    #[cfg(windows)]
    #[test]
    fn a_running_process_is_waited_for_and_one_that_is_gone_is_not() {
        let from = std::time::Instant::now();
        // SAFETY: only reads this process's id.
        let this = unsafe { windows::Win32::System::Threading::GetCurrentProcessId() };
        assert!(!ended(this, 60), "this one still runs");
        assert!(from.elapsed().as_millis() >= 50, "it waited");
        assert!(ended(u32::MAX, 10_000), "no process has this id");
    }

    #[test]
    fn a_window_opens_with_the_old_browsers_arguments_while_that_one_is_there() {
        let off = Some("--disable-gpu");
        for saved in [true, false] {
            // The environment stays, and the run says what it runs with, not what is saved.
            assert_eq!(start_args(false, saved, None, false), (None, true));
            assert_eq!(start_args(false, saved, off, true), (None, false));
        }
        let set = |args: Option<&str>, ours| Some((args.map(String::from), ours));
        assert_eq!(
            start_args(true, false, None, false),
            (set(off, true), false)
        );
        assert_eq!(start_args(true, true, off, true), (set(None, false), true));
    }

    #[test]
    fn a_second_copy_resets_nothing_of_the_installed_app() {
        let (config, older) = (Path::new("/config"), Path::new("/older"));
        let own = std::env::temp_dir();
        for (own, second, shared, places, old, pages) in [
            (None, false, true, config, Some(older), true),
            // The installed app may have a data folder of its own too.
            (
                Some(own.as_path()),
                false,
                true,
                own.as_path(),
                Some(older),
                true,
            ),
            (Some(own.as_path()), true, false, own.as_path(), None, true),
            (Some(own.as_path()), true, true, own.as_path(), None, false),
        ] {
            let got = also(own, Some(config), Some(older.into()), second, shared);
            assert_eq!(got.places.unwrap().parent(), Some(places));
            assert_eq!((got.old.as_deref(), got.pages), (old, pages));
        }
    }

    #[test]
    fn an_app_with_its_own_data_folder_has_its_own_browser_folder() {
        let own = Path::new("/own");
        assert_eq!(browser_folder(None, None), None);
        for unnamed in [None, Some("")] {
            assert_eq!(
                browser_folder(Some(own), unnamed),
                Some(own.join("EBWebView"))
            );
        }
        assert_eq!(browser_folder(Some(own), Some("/named")), None);
    }

    #[test]
    fn a_file_that_will_not_go_keeps_nothing_else_from_the_reset() {
        let d = Dir::new("stuck");
        d.put("prefs.json", r#"{"theme":"plain"}"#);
        d.put(
            &format!("{AUTOSTART_MARK}/held"),
            "a folder is not removed as a file",
        );
        let places = d.put("places.json", "{}");
        ask(&d.0).unwrap();
        let all = Also {
            pages: true,
            ..with(&places)
        };
        let err = reset(&d.0, &all).unwrap_err();
        assert!(err.contains(AUTOSTART_MARK), "{err}");
        assert_eq!(d.text("prefs.json").as_deref(), Some("{}"));
        assert!(!places.exists() && d.0.join(PAGES_MARK).exists());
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
        assert_eq!(reset(&d.0, &with(&places)), Ok(false));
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
        ask(&d.0).unwrap();
        assert_eq!(reset(&d.0, &with(&places)), Ok(true));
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
            reset(&d.0, &with(&places)),
            Ok(false),
            "once, not at every start"
        );
    }

    #[test]
    fn a_reset_copes_with_no_prefs_and_with_prefs_that_do_not_read() {
        let d = Dir::new("odd");
        ask(&d.0).unwrap();
        assert_eq!(reset(&d.0, &Also::default()), Ok(true));
        assert_eq!(d.text("prefs.json"), None);
        d.put("prefs.json", r#"{"theme":"#);
        ask(&d.0).unwrap();
        assert_eq!(reset(&d.0, &Also::default()), Ok(true));
        assert_eq!(d.text("prefs.json").as_deref(), Some("{}"));
        assert_eq!(d.text(BACKUP).as_deref(), Some(r#"{"theme":"#));
    }

    #[test]
    fn a_second_reset_keeps_the_first_ones_backup() {
        let d = Dir::new("twice");
        for text in ["first, unreadable", r#"{"theme":"plain"}"#] {
            d.put("prefs.json", text);
            ask(&d.0).unwrap();
            assert_eq!(reset(&d.0, &Also::default()), Ok(true));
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
        ask(&d.0).unwrap();
        assert!(reset(&d.0, &Also::default()).is_err());
        assert!(d.text("prefs.json/held").is_some());
        assert_eq!(reset(&d.0, &Also::default()), Ok(false));
    }

    #[test]
    fn a_byte_order_mark_costs_no_hand_set_key() {
        let d = Dir::new("bom");
        d.put(
            "prefs.json",
            "\u{feff}{\"distro\":\"Ubuntu\",\"ping\":true}",
        );
        ask(&d.0).unwrap();
        assert_eq!(reset(&d.0, &Also::default()), Ok(true));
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
        ask(&d.0).unwrap();
        assert_eq!(reset(&d.0, &Also::default()), Ok(true));
        assert!(!d.0.join(PAGES_MARK).exists() && old.0.join(AUTOSTART_MARK).exists());
        ask(&d.0).unwrap();
        let all = Also {
            old: Some(old.0.clone()),
            pages: true,
            ..with(&places)
        };
        assert_eq!(reset(&d.0, &all), Ok(true));
        assert!(d.0.join(PAGES_MARK).exists() && !old.0.join(AUTOSTART_MARK).exists());
    }
}
