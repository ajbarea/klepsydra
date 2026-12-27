//! Settings' Voices row: who speaks through keryx.
//! A choice saves the mode to prefs.json and runs `fleet voices` at once, so
//! keryx follows it for running sessions too (the resume service applies a
//! change it missed); the row says so until that run ends, then the page reads
//! it again. Each time the page reads the row, it shows what keryx does now, read from keryx's own config, so a `keryx off` or a
//! `fleet voices heph` done elsewhere shows; a state no mode matches selects
//! nothing, and the row's note names it.

use klepsydra_fleet::voices::{self, Reader, Shown, VOICES};
use tauri::{AppHandle, Manager};

/// The one bounded reader of keryx's config: a read stuck on the file share
/// holds at most one thread, however often the page opens.
#[derive(Default)]
pub struct VoicesReader(Reader);

/// What the Voices row shows: the mode keryx's state matches (none when no
/// mode does) and a line naming what keryx does.
#[derive(serde::Serialize)]
pub struct VoicesShown {
    tick: Option<&'static str>,
    says: String,
    /// keryx is being set: this is what was saved, and [`voices_settled`]
    /// answers once what keryx then does can be read.
    setting: bool,
}

impl From<Shown> for VoicesShown {
    fn from(s: Shown) -> Self {
        Self {
            tick: s.tick,
            says: s.says,
            setting: false,
        }
    }
}

/// The saved mode, or the default.
pub fn saved(app: &AppHandle) -> &'static str {
    voices::of(crate::read_prefs(app).as_ref())
}

/// keryx's state now, read live, within [`voices::WAIT`] of its turn.
#[tauri::command]
pub async fn get_voices_mode(app: AppHandle) -> VoicesShown {
    live(&app).await.into()
}

async fn live(app: &AppHandle) -> Shown {
    let saved = saved(app);
    let Some(dir) = crate::klepsydra_dir(app) else {
        return voices::unknown("no data folder");
    };
    let reader = app.clone();
    let shown = tauri::async_runtime::spawn_blocking(move || {
        reader
            .state::<VoicesReader>()
            .0
            .read(&dir, saved, voices::WAIT)
    })
    .await
    .unwrap_or_else(|_| voices::unknown("the read of keryx's config failed"));
    log::debug!(event = "klepsydra.voices.read", tick = shown.tick.unwrap_or("none"); "voices: {}", shown.says);
    shown
}

/// Save mode `mode` and have keryx follow it now (`fleet voices`). Shows the
/// mode saved; when prefs.json refused it, what keryx does, with a note saying
/// which mode is still saved.
#[tauri::command]
pub async fn set_voices_mode(app: AppHandle, mode: String) -> VoicesShown {
    let written = match voices::value(&mode) {
        Ok(v) => crate::write_pref(&app, voices::KEY, v),
        Err(e) => {
            log::warn!(event = "klepsydra.voices.refused", voices = mode.as_str(); "voices: {e}");
            false
        }
    };
    // write_pref logs its own failure; this says which mode holds now.
    let now = saved(&app);
    if written {
        log::info!(event = "klepsydra.voices.saved", voices = now; "voices: saved; keryx follows it now (fleet voices)");
        crate::launch::apply_voices();
        return VoicesShown {
            tick: Some(now),
            says: "Saved; keryx is being set.".into(),
            setting: true,
        };
    }
    log::warn!(event = "klepsydra.voices.not_saved", voices = mode.as_str(), saved = now; "voices: not saved; the mode is still the saved one");
    let label = VOICES
        .iter()
        .find(|(id, _)| *id == now)
        .map_or(now, |(_, l)| l);
    let mut shown = live(&app).await;
    shown.says = format!("Not saved: the mode is still {label}. {}", shown.says);
    shown.into()
}

/// Answers once keryx has been set to the mode last saved, or that failed.
#[tauri::command]
pub async fn voices_settled() {
    let _ = tauri::async_runtime::spawn_blocking(crate::launch::voices_settled).await;
}
