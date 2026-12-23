//! The floating gauge shown or hidden: Settings' "Show the meter" and the
//! tray's Show or Hide the meter, kept in prefs.json. Hidden, it stops
//! reading usage and its page rests; the tray icon goes back to the plain
//! app icon, since no reading backs its level any more.

use std::sync::atomic::{AtomicBool, Ordering};

use klepsydra_fleet::hub::Hub;
use serde_json::{Map, Value};
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager};

/// prefs.json's key: false once hidden, anything else shows the meter.
pub const KEY: &str = "meter_shown";

/// Whether the meter shows now, for the pointer watcher, which asks 60 times
/// a second, and the tray.
static SHOWN: AtomicBool = AtomicBool::new(true);

/// Who follows it: the gauge, which samples only while shown, and the wall's
/// settings page, each sent the state now and again after each change.
#[derive(Default)]
pub struct Meters(Hub<crate::fleet::Webview>);

/// The saved choice; shown for a missing file, a missing key or no boolean.
fn of(prefs: Option<&Map<String, Value>>) -> bool {
    prefs.and_then(|p| p.get(KEY)?.as_bool()).unwrap_or(true)
}

/// Whether the meter shows now.
pub fn shown() -> bool {
    SHOWN.load(Ordering::Relaxed)
}

/// A window follows the meter from now on, starting with whether it shows.
#[tauri::command]
pub fn meter_subscribe(
    window: tauri::WebviewWindow,
    meters: tauri::State<'_, Meters>,
    on_message: Channel<Value>,
) {
    meters
        .0
        .subscribe(window.label(), crate::fleet::Webview(on_message));
}

/// Settings' "Show the meter": save it and return whether it shows now. The
/// window that asked keeps the focus, which showing the gauge would take.
#[tauri::command]
pub fn set_meter_shown(window: tauri::WebviewWindow, on: bool) -> bool {
    let now = set(window.app_handle(), on);
    if now {
        let _ = window.set_focus();
    }
    now
}

/// Save the choice and apply what prefs.json kept, so the window, the page
/// and the next start agree even if the save failed.
pub fn set(app: &AppHandle, on: bool) -> bool {
    crate::write_pref(app, KEY, Value::Bool(on));
    let now = of(crate::read_prefs(app).as_ref());
    if now != on {
        log::error!(event = "klepsydra.meter.choice_not_saved", asked = on; "meter: prefs.json did not keep the choice, so nothing changed");
    }
    apply(app, now);
    now
}

/// Apply the saved choice at start, before the gauge's page subscribes.
pub fn start(app: &AppHandle) {
    apply(app, of(crate::read_prefs(app).as_ref()));
}

fn apply(app: &AppHandle, on: bool) {
    SHOWN.store(on, Ordering::Relaxed);
    // Before the window: a hidden gauge draws no more, a shown one is not blank.
    app.state::<Meters>().0.publish(Value::Bool(on));
    if let Some(window) = app.get_webview_window("main") {
        crate::fleet::show_page(&window, on);
        let done = if on { window.show() } else { window.hide() };
        if let Err(e) = done {
            log::error!(event = "klepsydra.meter.show_failed", shown = on; "meter: its window did not change: {e}");
        }
        if on {
            crate::raise_above_taskbar(&window);
        }
    }
    if !on {
        if let (Some(tray), Some(icon)) = (app.tray_by_id("main"), app.default_window_icon()) {
            let _ = tray.set_icon(Some(icon.clone()));
        }
    }
    crate::tray::refresh(app);
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn the_meter_shows_unless_it_was_hidden() {
        let at = |v: Value| of(v.as_object());
        assert!(of(None), "prefs.json unreadable");
        assert!(at(json!({})), "never chosen");
        assert!(at(json!({ "meter_shown": true })));
        assert!(!at(json!({ "meter_shown": false })));
        for odd in [json!(null), json!("false"), json!(0)] {
            assert!(at(json!({ "meter_shown": odd })), "{odd}");
        }
    }
}
