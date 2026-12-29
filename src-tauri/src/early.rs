//! The app's side of a start before any window exists ([`start`] decides it), and
//! the two tray items that ask for one: the GPU rendering switch and the reset of
//! the app's settings. Both wait for a restart: WebView2 reads its arguments as
//! it starts, and a running app would save its window places again on the way
//! out, over a reset.

use klepsydra_fleet::start::{self, Start};
use serde_json::Value;
use tauri::plugin::{Builder, TauriPlugin};
use tauri::{AppHandle, Manager, Wry};

/// How long a restart waits for the old browser to end.
const BROWSER_WAIT_MS: u32 = 10_000;

/// Every key the app writes to prefs.json (settings.test.js holds it to the
/// code): what a reset clears. Any other key, such as the distro set by hand,
/// stays.
const APP_KEYS: [&str; 29] = [
    crate::meter::KEY,
    crate::fleet::DENSITY_KEY,
    crate::fleet::STREAMS_KEY,
    crate::fleet::LAYOUT_KEY,
    crate::fleet::MOTION_KEY,
    crate::fleet::DRAWER_KEY,
    crate::split::SPLIT_KEY,
    crate::launch::LAST_ENGINE,
    crate::launch::CHOICES,
    crate::launch::DEFAULT_ENGINE,
    crate::phone::PREF,
    crate::whatsnew::MARK_KEY,
    crate::whatsnew::SEEN_KEY,
    klepsydra_fleet::hidden::KEY,
    klepsydra_fleet::opacity::KEY,
    klepsydra_fleet::palette::KEY,
    klepsydra_fleet::theme::KEY,
    klepsydra_fleet::voices::KEY,
    start::GPU_KEY,
    "launch_dir",
    "zoom",
    "zoom_compact",
    "layout",
    "ping",
    "home",
    "last",
    "ledger_width",
    "needs_width",
    "work_width",
];

/// Whether this run renders on the GPU; `None` where the app cannot switch it.
/// Not always the saved choice: see [`Start`].
pub fn gpu(app: &AppHandle) -> Option<bool> {
    app.try_state::<Start>().and_then(|s| s.gpu)
}

/// Turn GPU rendering on or off, and restart.
pub fn set_gpu(app: &AppHandle, on: bool) {
    if crate::write_pref(app, start::GPU_KEY, Value::Bool(on)) {
        log::info!(event = "klepsydra.gpu.switched", gpu = on; "GPU rendering switched; restarting");
        restart(app);
    }
}

/// Ask for a reset at the next start, and restart.
pub fn reset_and_restart(app: &AppHandle) {
    let Some(dir) = crate::klepsydra_dir(app) else {
        return;
    };
    match start::ask_reset(&dir) {
        Ok(()) => {
            log::info!(event = "klepsydra.app_settings.reset_asked"; "app settings: reset asked for; restarting");
            restart(app);
        }
        Err(e) => {
            log::error!(event = "klepsydra.app_settings.reset_failed"; "app settings: not reset, the data folder took no mark: {e}")
        }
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
                Ok(()) => std::env::set_var(start::BROWSER_ENV, pid.to_string()),
                Err(e) => log::warn!(event = "klepsydra.restart.browser_unknown"; "restart: the browser process has no id: {e}"),
            }
        });
        if let Err(e) = told {
            log::warn!(event = "klepsydra.restart.browser_unknown"; "restart: the browser process was not asked for: {e}");
        }
    }
    app.request_restart();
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

/// Registered before every other plugin but the one that keeps one copy running
/// (main.rs `one_copy`): Tauri sets plugins up in order, and makes the windows
/// after them.
pub fn plugin() -> TauriPlugin<Wry> {
    Builder::new("early")
        .setup(|app, _| {
            let at = start::At {
                dir: crate::klepsydra_dir(app),
                own: crate::own_dir(),
                config: app.path().app_config_dir().ok(),
                places: tauri_plugin_window_state::DEFAULT_FILENAME,
                old: crate::legacy_dir(app),
                second: crate::second_copy(),
                webview2: cfg!(windows),
                keys: &APP_KEYS,
            };
            let var = |name: &str| std::env::var_os(name).map(|v| v.to_string_lossy().into_owned());
            let start = start::begin(&at, var, |pid| ended(pid, BROWSER_WAIT_MS));
            for (name, value) in &start.env {
                set_or_remove(name, value.as_deref());
            }
            app.manage(start);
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

/// Say in the log what the start did, once the log runs.
pub fn report(app: &AppHandle) {
    let Some(start) = app.try_state::<Start>() else {
        return;
    };
    for (level, event, text) in &start.says {
        log::log!(*level, event = *event; "{text}");
    }
    if start.tell_voices {
        crate::launch::apply_voices();
    }
}

#[cfg(all(test, windows))]
mod tests {
    use super::*;

    #[test]
    fn a_running_process_is_waited_for_and_one_that_is_gone_is_not() {
        let from = std::time::Instant::now();
        // SAFETY: only reads this process's id.
        let this = unsafe { windows::Win32::System::Threading::GetCurrentProcessId() };
        assert!(!ended(this, 60), "this one still runs");
        assert!(from.elapsed().as_millis() >= 50, "it waited");
        assert!(ended(u32::MAX, 10_000), "no process has this id");
    }
}
