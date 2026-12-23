//! What's new on the wall (#950): follows `whatsnew.json` and `installed.json`
//! (klepsydra_fleet::whatsnew), and keeps what AJ has seen in prefs.json.

use std::path::PathBuf;
use std::sync::{Mutex, MutexGuard};
use std::time::Duration;

use klepsydra_fleet::hub::Hub;
use klepsydra_fleet::whatsnew::{self, Follower, Parts};
use serde_json::Value;
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager};

use crate::fleet::Webview;

/// prefs.json's key for whether the wall's header shows the mark; missing: it does.
pub const MARK_KEY: &str = "whatsnew_mark";
/// prefs.json's key for the commit times AJ has seen, one a part.
pub const SEEN_KEY: &str = "whatsnew_seen";

/// How often the two files are looked at. Only an install or a build writes them.
const POLL: Duration = Duration::from_secs(5);

/// The commit of main this app was built from, and its time, as the build
/// scripts stamp it (scripts/build-windows.sh, scripts/build-linux.sh).
pub const BUILT: Option<&str> = option_env!("KLEPSYDRA_BUILT");

/// Who follows what's new, and what it is worked out from, managed as app state.
#[derive(Default)]
pub struct WhatsNew {
    pub hub: Hub<Webview>,
    follower: Mutex<Option<Follower>>,
}

impl WhatsNew {
    fn lock(&self) -> MutexGuard<'_, Option<Follower>> {
        self.follower.lock().unwrap_or_else(|e| e.into_inner())
    }
}

fn mark_of(prefs: Option<&serde_json::Map<String, Value>>) -> bool {
    prefs
        .and_then(|p| p.get(MARK_KEY)?.as_bool())
        .unwrap_or(true)
}

/// Change the follower, and send the view that comes of it, if any. The lock is
/// held over the send, so an older view never lands after a newer one.
fn change(app: &AppHandle, by: impl FnOnce(&mut Follower) -> Option<Value>) {
    let state = app.state::<WhatsNew>();
    let mut follower = state.lock();
    if let Some(view) = follower.as_mut().and_then(by) {
        state.hub.publish(view.clone());
        crate::phone::set_whatsnew(app, &view);
    }
}

/// Follow the two files for as long as the app runs.
pub fn start(app: &AppHandle, dir: Option<PathBuf>) {
    let Some(dir) = dir else {
        return;
    };
    let built = whatsnew::built(BUILT);
    log::info!(event = "klepsydra.whatsnew.started", built = BUILT.unwrap_or("unstamped"); "what's new: this app's commit of main");
    let prefs = crate::read_prefs(app);
    let seen = prefs
        .as_ref()
        .and_then(|p| p.get(SEEN_KEY))
        .map_or_else(Parts::default, Parts::of);
    *app.state::<WhatsNew>().lock() = Some(Follower::new(built, seen, mark_of(prefs.as_ref())));
    let app = app.clone();
    std::thread::spawn(move || loop {
        change(&app, |f| f.step(&dir));
        std::thread::sleep(POLL);
    });
}

/// A window follows what's new from now on, starting with its latest view.
#[tauri::command]
pub fn whatsnew_subscribe(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, WhatsNew>,
    on_message: Channel<Value>,
) {
    state.hub.subscribe(window.label(), Webview(on_message));
}

/// AJ opened the panel on a view that held these commit times.
#[tauri::command]
pub fn whatsnew_seen(app: AppHandle, held: Value) -> Result<(), String> {
    let mut seen = None;
    change(&app, |f| {
        let view = f.look(Parts::of(&held));
        seen = Some(f.seen());
        view
    });
    let seen = seen.ok_or("klepsydra has no data folder.")?;
    if !crate::write_pref(&app, SEEN_KEY, seen.json()) {
        return Err(
            "prefs.json could not be saved, so these show as new again after a restart."
                .to_string(),
        );
    }
    Ok(())
}

/// Open pull request `pr`'s page, one the list shows, in the default browser.
#[tauri::command]
pub async fn whatsnew_open(app: AppHandle, pr: u64) -> Result<(), String> {
    let url = app
        .state::<WhatsNew>()
        .hub
        .with_latest(|v| whatsnew::link(v, pr))
        .flatten()
        .ok_or("That pull request is not in the list.")?;
    tauri::async_runtime::spawn_blocking(move || crate::launch::open_link(&url))
        .await
        .map_err(|e| format!("Could not open the link: {e}"))?
}

/// Whether the wall's header shows the mark, as saved.
#[tauri::command]
pub fn get_whatsnew_mark(app: AppHandle) -> bool {
    mark_of(crate::read_prefs(&app).as_ref())
}

/// Save whether the wall's header shows the mark, and tell the wall.
#[tauri::command]
pub fn set_whatsnew_mark(app: AppHandle, on: bool) -> Result<(), String> {
    if !crate::write_pref(&app, MARK_KEY, Value::from(on)) {
        return Err("prefs.json could not be saved, so the choice is not kept.".to_string());
    }
    change(&app, |f| f.set_mark(on));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_mark_shows_unless_it_was_turned_off() {
        assert!(mark_of(None));
        for (saved, on) in [
            (Value::Null, true),
            (Value::from("no"), true),
            (Value::from(true), true),
            (Value::from(false), false),
        ] {
            let p = serde_json::json!({ "whatsnew_mark": saved });
            assert_eq!(mark_of(p.as_object()), on, "{p}");
        }
    }
}
