//! Settings' Phone wall: the fleet crate's read-only wall server, on while
//! the row is on and remembered in prefs.json. It serves the bundled
//! frontend through Tauri's asset resolver, the fleet's latest snapshot and
//! the usage readings the gauge reads.

use std::sync::{Arc, Mutex};

use klepsydra_fleet::phone::{exact_assets, Assets, Clips, Messages, Server, Usage, ADDR};
use tauri::{AppHandle, Manager};

/// prefs.json's key for the box.
pub const PREF: &str = "phone_wall";

/// The running server, while the row is on, and why the last start failed.
#[derive(Default)]
pub struct Phone(Mutex<Option<Server>>, Mutex<Option<String>>);

/// The row in Settings: on while the wall serves or could not start, so a
/// wall that failed can always be switched off, with the reason beside it.
#[derive(serde::Serialize, Clone, Debug, Default, PartialEq)]
pub struct Status {
    on: bool,
    running: bool,
    why: Option<String>,
}

impl Status {
    fn of(serving: bool, failed: Option<String>) -> Self {
        Self {
            on: serving || failed.is_some(),
            running: serving,
            why: if serving { None } else { failed },
        }
    }

    /// The same, with a word when prefs.json did not take the choice: `saved`
    /// is what it reads now, and so what the next start does.
    fn beside(mut self, saved: bool) -> Self {
        if saved != self.on {
            let next = if saved { "on" } else { "off" };
            let note = format!("Not saved: it is {next} again after a restart.");
            self.why = Some(match self.why {
                Some(why) => format!("{why} {note}"),
                None => note,
            });
        }
        self
    }
}

/// What the row shows now.
pub fn status(app: &AppHandle) -> Status {
    let failed = app
        .state::<Phone>()
        .1
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .clone();
    Status::of(serving(app), failed).beside(saved(app))
}

/// Whether prefs.json has the row on; off when missing or unreadable.
pub fn saved(app: &AppHandle) -> bool {
    crate::read_prefs(app)
        .and_then(|p| p.get(PREF)?.as_bool())
        .unwrap_or(false)
}

/// Whether the server is running now.
fn serving(app: &AppHandle) -> bool {
    app.state::<Phone>()
        .0
        .lock()
        .is_ok_and(|slot| slot.is_some())
}

/// Turn the server on or off and return what the row shows then. A start
/// that failed is kept for the row, in words, and logged. Off closes the port
/// and every phone's stream before it returns.
pub fn set(app: &AppHandle, on: bool) -> Status {
    let failed = start_or_stop(app, on).err();
    *app.state::<Phone>()
        .1
        .lock()
        .unwrap_or_else(|e| e.into_inner()) = failed;
    status(app)
}

fn start_or_stop(app: &AppHandle, on: bool) -> Result<(), String> {
    let state = app.state::<Phone>();
    let Ok(mut slot) = state.0.lock() else {
        return Err("Not running: it stopped working. Restart klepsydra.".into());
    };
    if !on {
        if let Some(server) = slot.take() {
            server.stop();
            log::info!(event = "klepsydra.phone.closed"; "phone: wall closed on {ADDR}");
        }
        return Ok(());
    }
    if slot.is_some() {
        return Ok(());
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
    let of_message = dir.clone();
    let clips: Clips =
        Arc::new(move |id: &str, at| klepsydra_fleet::reply::read(dir.as_deref()?, id, at));
    let messages: Messages =
        Arc::new(move |id: &str| klepsydra_fleet::reply::message(of_message.as_deref()?, id));
    let dirs = crate::usage_dirs(app);
    let reader = app.state::<crate::UsageReader>().inner().clone();
    let of = app.clone();
    let usage: Usage = Arc::new(move || {
        let mut readings = reader.read(&dirs);
        klepsydra_fleet::hidden::mark(&mut readings, &crate::accounts::now(&of));
        readings
    });
    match Server::spawn(ADDR, assets, clips, messages, Some(usage)) {
        Ok(server) => {
            server.set_theme(crate::theme::saved(app));
            server.set_palette(crate::palette::saved(app));
            server.set_density(crate::fleet::saved_density(app));
            server.set_motion(crate::fleet::saved_motion(app));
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
            app.state::<crate::whatsnew::WhatsNew>()
                .hub
                .with_latest(|v| server.set_whatsnew(v));
            log::info!(event = "klepsydra.phone.serving"; "phone: wall serving on {ADDR}");
            *slot = Some(server);
            Ok(())
        }
        Err(e) => {
            log::warn!(event = "klepsydra.phone.bind_failed"; "phone: no wall on {ADDR}, so Phone wall is on but not running: {e}");
            Err(refusal(&e))
        }
    }
}

/// Why the server did not start, for the row in Settings.
fn refusal(e: &std::io::Error) -> String {
    if e.kind() == std::io::ErrorKind::AddrInUse {
        format!("Not running: another program had {ADDR} when this started. Turn it off and on to try again.")
    } else {
        format!("Not running: it could not start on {ADDR}: {e}")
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

/// Serve a running server's phones what's new.
pub fn set_whatsnew(app: &AppHandle, view: &serde_json::Value) {
    if let Ok(slot) = app.state::<Phone>().0.lock() {
        if let Some(server) = slot.as_ref() {
            server.set_whatsnew(view);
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

/// Have a running server's phones wear palette `id`, null for none chosen.
pub fn set_palette(app: &AppHandle, id: serde_json::Value) {
    if let Ok(slot) = app.state::<Phone>().0.lock() {
        if let Some(server) = slot.as_ref() {
            server.set_palette(id);
        }
    }
}

/// Tell a running server's phones the wall's density `choice`.
pub fn set_density(app: &AppHandle, choice: &str) {
    if let Ok(slot) = app.state::<Phone>().0.lock() {
        if let Some(server) = slot.as_ref() {
            server.set_density(choice);
        }
    }
}

/// Tell a running server's phones whether the characters move.
pub fn set_motion(app: &AppHandle, on: bool) {
    if let Ok(slot) = app.state::<Phone>().0.lock() {
        if let Some(server) = slot.as_ref() {
            server.set_motion(on);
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
        assert_eq!(busy, "Not running: another program had 127.0.0.1:8318 when this started. Turn it off and on to try again.");
        let other = refusal(&Error::from(ErrorKind::PermissionDenied));
        assert!(
            other.starts_with("Not running: it could not start on 127.0.0.1:8318: "),
            "{other}"
        );
    }

    #[test]
    fn a_wall_that_failed_stays_on_with_its_reason_so_it_can_be_switched_off() {
        let why = Some("Not running: busy.".to_string());
        let failed = Status::of(false, why.clone());
        assert_eq!(
            failed,
            Status {
                on: true,
                running: false,
                why
            }
        );
        assert_eq!(Status::of(false, None), Status::default());
        // Serving again, an old reason is not shown.
        let serving = Status::of(true, Some("old".into()));
        assert_eq!(serving, Status::of(true, None));
        assert!(serving.on && serving.running && serving.why.is_none());
    }

    #[test]
    fn a_choice_that_was_not_saved_says_what_the_next_start_does() {
        let on = Status::of(true, None).beside(false);
        assert_eq!(
            on.why.as_deref(),
            Some("Not saved: it is off again after a restart.")
        );
        assert!(on.running);
        let off = Status::of(false, None).beside(true);
        assert_eq!(
            off.why.as_deref(),
            Some("Not saved: it is on again after a restart.")
        );
        // prefs.json cannot be read, which the next start takes as off: nothing to say.
        assert_eq!(Status::of(false, None).beside(false), Status::default());
        let busy = Status::of(false, Some("Not running: busy.".into())).beside(false);
        assert_eq!(
            busy.why.as_deref(),
            Some("Not running: busy. Not saved: it is off again after a restart.")
        );
    }
}
