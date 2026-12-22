//! Settings' Phone wall: the fleet crate's read-only wall server, on while
//! the row is on and remembered in prefs.json. It serves the bundled
//! frontend through Tauri's asset resolver, the fleet's latest snapshot and
//! the usage readings the gauge reads.

use std::sync::{Arc, Mutex};

use klepsydra_fleet::phone::{exact_assets, Assets, Clips, Server, Usage, ADDR};
use tauri::{AppHandle, Manager};

/// prefs.json's key for the box.
pub const PREF: &str = "phone_wall";

/// The running server, while the box is ticked.
#[derive(Default)]
pub struct Phone(Mutex<Option<Server>>);

/// Whether prefs.json has the box ticked; off when missing or unreadable.
pub fn saved(app: &AppHandle) -> bool {
    crate::read_prefs(app)
        .and_then(|p| p.get(PREF)?.as_bool())
        .unwrap_or(false)
}

/// Whether the server is running now.
pub fn serving(app: &AppHandle) -> bool {
    app.state::<Phone>()
        .0
        .lock()
        .is_ok_and(|slot| slot.is_some())
}

/// Turn the server on or off and return whether it is on now. A server that
/// could not start is an error, in words for Settings, and in the log. Off
/// closes the port and every phone's stream before it returns.
pub fn set(app: &AppHandle, on: bool) -> Result<bool, String> {
    let state = app.state::<Phone>();
    let Ok(mut slot) = state.0.lock() else {
        return Err("the phone wall stopped working; restart klepsydra.".into());
    };
    if !on {
        if let Some(server) = slot.take() {
            server.stop();
            log::info!("phone: wall closed on {ADDR}");
        }
        return Ok(false);
    }
    if slot.is_some() {
        return Ok(true);
    }
    // Tauri's resolver answers a missing file with index.html; held to the
    // bundle's own paths, a missing file is a 404.
    let known: Vec<String> = app
        .asset_resolver()
        .iter()
        .map(|(key, _)| key.into_owned())
        .collect();
    let resolver = app.clone();
    let assets: Assets = exact_assets(known, move |path: &str| {
        resolver
            .asset_resolver()
            .get(path.to_string())
            .map(|a| a.bytes)
    });
    let dir = crate::klepsydra_dir(app);
    let clips: Clips = Arc::new(move |id: &str| klepsydra_fleet::reply::read(dir.as_deref()?, id));
    let dirs = crate::usage_dirs(app);
    let usage: Usage = Arc::new(move || klepsydra_fleet::usage::read(&dirs));
    match Server::spawn(ADDR, assets, clips, Some(usage)) {
        Ok(server) => {
            server.set_theme(crate::theme::saved(app));
            app.state::<crate::fleet::Fleet>()
                .with_latest(|v| server.publish(v));
            app.state::<crate::fleet::CiFeed>()
                .0
                .with_latest(|v| server.set_ci(v));
            app.state::<crate::fleet::HealthFeed>()
                .0
                .with_latest(|v| server.set_health(v));
            app.state::<crate::fleet::DayFeed>()
                .0
                .with_latest(|v| server.set_day(v));
            log::info!("phone: wall serving on {ADDR}");
            *slot = Some(server);
            Ok(true)
        }
        Err(e) => {
            log::warn!("phone: no wall on {ADDR}, so Phone wall stays off: {e}");
            Err(refusal(&e))
        }
    }
}

/// Why the server did not start, for the row in Settings.
fn refusal(e: &std::io::Error) -> String {
    if e.kind() == std::io::ErrorKind::AddrInUse {
        format!("another program is using {ADDR}.")
    } else {
        format!("the phone wall could not start on {ADDR}: {e}")
    }
}

/// Hand a running server the fleet's new snapshot.
pub fn publish(app: &AppHandle, snapshot: &serde_json::Value) {
    if let Ok(slot) = app.state::<Phone>().0.lock() {
        if let Some(server) = slot.as_ref() {
            server.publish(snapshot);
        }
    }
}

/// Show a running server's phones the CI watch's view.
pub fn set_ci(app: &AppHandle, view: &serde_json::Value) {
    if let Ok(slot) = app.state::<Phone>().0.lock() {
        if let Some(server) = slot.as_ref() {
            server.set_ci(view);
        }
    }
}

/// Serve a running server's phones the fleet's day.
pub fn set_day(app: &AppHandle, view: &serde_json::Value) {
    if let Ok(slot) = app.state::<Phone>().0.lock() {
        if let Some(server) = slot.as_ref() {
            server.set_day(view);
        }
    }
}

/// Show a running server's phones the fleet's health.
pub fn set_health(app: &AppHandle, view: &serde_json::Value) {
    if let Ok(slot) = app.state::<Phone>().0.lock() {
        if let Some(server) = slot.as_ref() {
            server.set_health(view);
        }
    }
}

/// Have a running server's phones wear theme `id`.
pub fn set_theme(app: &AppHandle, id: &str) {
    if let Ok(slot) = app.state::<Phone>().0.lock() {
        if let Some(server) = slot.as_ref() {
            server.set_theme(id);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Error, ErrorKind};

    #[test]
    fn a_wall_that_cannot_start_says_why() {
        let busy = refusal(&Error::from(ErrorKind::AddrInUse));
        assert_eq!(busy, "another program is using 127.0.0.1:8318.");
        let other = refusal(&Error::from(ErrorKind::PermissionDenied));
        assert!(
            other.starts_with("the phone wall could not start on 127.0.0.1:8318: "),
            "{other}"
        );
    }
}
