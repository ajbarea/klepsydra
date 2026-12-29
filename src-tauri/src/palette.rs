//! The palette: chosen on the settings page (wall.js `choosePalette`), kept
//! in prefs.json, and sent to both windows and the phone wall, so a switch
//! applies everywhere without a restart.

use klepsydra_fleet::hub::Hub;
use klepsydra_fleet::palette;
use serde_json::Value;
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager};

/// Who follows the palette: the gauge and the wall, each sent the saved one
/// (null: none chosen) when it subscribes and again after each change.
#[derive(Default)]
pub struct Palettes(Hub<crate::fleet::Webview>);

/// The saved palette as the pages read it: its id, or null.
pub fn saved(app: &AppHandle) -> Value {
    Value::from(palette::of(crate::read_prefs(app).as_ref()))
}

/// A window follows the palette from now on, starting with the saved one.
#[tauri::command]
pub fn palette_subscribe(
    window: tauri::WebviewWindow,
    palettes: tauri::State<'_, Palettes>,
    on_message: Channel<Value>,
) {
    palettes
        .0
        .subscribe(window.label(), crate::fleet::Webview(on_message));
}

/// Save palette `palette` (none: back to the character theme's own) and apply
/// what prefs.json then holds everywhere; an error when it did not take it.
#[tauri::command]
pub fn set_palette(app: AppHandle, palette: Option<String>) -> Result<(), String> {
    let value = palette::value(palette.as_deref())?;
    let kept = crate::write_pref(&app, palette::KEY, value);
    publish(&app);
    if kept {
        Ok(())
    } else {
        Err("prefs.json could not be saved, so the palette is not kept.".into())
    }
}

/// Send the palette now saved to every window (and to each that subscribes
/// later) and the phone wall. Run at start and after each save.
pub fn publish(app: &AppHandle) {
    let now = saved(app);
    app.state::<Palettes>().0.publish(now.clone());
    crate::phone::set_palette(app, now);
}
