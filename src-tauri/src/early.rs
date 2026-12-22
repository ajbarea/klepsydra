//! What a start does before any window exists: finish a reset asked for in the
//! last run, and turn GPU rendering off when it was. Both wait for a restart:
//! WebView2 reads its arguments as it starts, and a running app would save its
//! window places again on the way out, over a reset.

use std::path::Path;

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
/// prefs.json as it was before the last reset.
const BACKUP: &str = "prefs.json.before-reset";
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
        app.request_restart();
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
            app.request_restart();
        }
        Err(e) => log::error!("app settings: not reset, the data folder took no mark: {e}"),
    }
}

/// WebView2's arguments for GPU rendering `on`, from those in the environment
/// now; `ours`: the flag among them is the app's own. `None` leaves none.
fn browser_args(now: Option<&str>, ours: bool, on: bool) -> Option<String> {
    let mut args: Vec<&str> = now
        .unwrap_or_default()
        .split_whitespace()
        .filter(|a| !(ours && *a == NO_GPU))
        .collect();
    if !on && !args.contains(&NO_GPU) {
        args.push(NO_GPU);
    }
    (!args.is_empty()).then(|| args.join(" "))
}

/// Finish a reset asked for in `dir`: the app's keys leave prefs.json, which
/// is kept beside it first, and start at login is decided afresh, as on a
/// first run. `places` is the file of window places, when it is this copy's
/// own. Nothing else in the folder is touched. False when none was asked for.
fn reset(dir: &Path, places: Option<&Path>) -> Result<bool, String> {
    let mark = dir.join(RESET_MARK);
    if !mark.exists() {
        return Ok(false);
    }
    let say = |what: &str, e: std::io::Error| format!("{what}: {e}");
    // First, so a reset that fails is not tried again at every start.
    std::fs::remove_file(&mark).map_err(|e| say(RESET_MARK, e))?;
    let prefs = dir.join(crate::PREFS_FILE);
    if prefs.exists() {
        std::fs::copy(&prefs, dir.join(BACKUP)).map_err(|e| say(BACKUP, e))?;
        // A file that does not read has nothing to keep: the backup holds it.
        let mut kept = crate::read_prefs_at(&prefs).unwrap_or_default();
        kept.retain(|k, _| !APP_KEYS.contains(&k.as_str()));
        crate::save_prefs_at(&prefs, kept).map_err(|e| say(crate::PREFS_FILE, e))?;
    }
    for file in [
        Some(dir.join(AUTOSTART_MARK)),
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
    Ok(true)
}

/// What the start did, for the log, which starts after it.
pub struct Done(Result<bool, String>);

/// Say in the log what the start did.
pub fn report(app: &AppHandle) {
    match app.try_state::<Done>().as_deref() {
        Some(Done(Ok(true))) => {
            log::info!("app settings: reset to their defaults; the old ones are in {BACKUP}");
            // keryx follows a mode only when told: it still has the old one.
            crate::launch::apply_voices();
        }
        Some(Done(Err(e))) => log::error!("app settings: the reset did not finish: {e}"),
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
            // Before the switch is read, so a reset turns GPU rendering on again.
            if let Some(dir) = crate::klepsydra_dir(app) {
                // A copy with a data folder of its own shares the installed app's
                // window places, so it leaves them.
                let own = std::env::var_os("KLEPSYDRA_DIR").is_none();
                let places = own
                    .then(|| app.path().app_config_dir().ok())
                    .flatten()
                    .map(|d| d.join(tauri_plugin_window_state::DEFAULT_FILENAME));
                app.manage(Done(reset(&dir, places.as_deref())));
            }
            if let Some(on) = gpu(app) {
                let ours = std::env::var_os(OURS_ENV).is_some();
                match browser_args(std::env::var(ARGS_ENV).ok().as_deref(), ours, on) {
                    Some(args) => std::env::set_var(ARGS_ENV, args),
                    None => std::env::remove_var(ARGS_ENV),
                }
                if on {
                    std::env::remove_var(OURS_ENV);
                } else {
                    std::env::set_var(OURS_ENV, "1");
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
        for (now, ours, on, want) in [
            (None, false, true, None),
            (None, false, false, Some("--disable-gpu")),
            (Some("--disable-gpu"), true, false, Some("--disable-gpu")),
            (Some("--disable-gpu"), true, true, None),
            (Some("--a --disable-gpu"), true, true, Some("--a")),
            (Some("--a"), false, false, Some("--a --disable-gpu")),
            (user, false, true, user),
            (
                Some("--disable-gpu-vsync"),
                true,
                true,
                Some("--disable-gpu-vsync"),
            ),
        ] {
            assert_eq!(
                browser_args(now, ours, on).as_deref(),
                want,
                "{now:?} ours {ours} on {on}"
            );
        }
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
        assert_eq!(reset(&d.0, Some(&places)), Ok(false));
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
        assert_eq!(reset(&d.0, Some(&places)), Ok(true));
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
            reset(&d.0, Some(&places)),
            Ok(false),
            "once, not at every start"
        );
    }

    #[test]
    fn a_reset_copes_with_no_prefs_and_with_prefs_that_do_not_read() {
        let d = Dir::new("odd");
        d.put(RESET_MARK, "");
        assert_eq!(reset(&d.0, None), Ok(true));
        assert_eq!(d.text("prefs.json"), None);
        d.put("prefs.json", r#"{"theme":"#);
        d.put(RESET_MARK, "");
        assert_eq!(reset(&d.0, None), Ok(true));
        assert_eq!(d.text("prefs.json").as_deref(), Some("{}"));
        assert_eq!(d.text(BACKUP).as_deref(), Some(r#"{"theme":"#));
    }
}
