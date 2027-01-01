#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod accounts;
mod caption;
mod early;
mod fleet;
mod folder;
mod games;
mod geometry;
mod helper;
mod jump;
mod launch;
mod logging;
mod meter;
mod occlusion;
mod opacity;
mod palette;
mod phone;
#[cfg(windows)]
mod ping;
mod said;
mod signin;
mod split;
mod spot;
mod theme;
mod tray;
mod voices;
mod whatsnew;

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use geometry::{Display, Home, Rect, Stand};
use klepsydra_fleet::prefs::{
    read_at as read_prefs_at, save_at as save_prefs_at, FILE as PREFS_FILE,
};
use klepsydra_fleet::start;
use tauri::{ipc::Channel, Manager, PhysicalPosition};
use tauri_plugin_autostart::ManagerExt;
use tauri_plugin_window_state::AppHandleExt;

/// The grab handle, in CSS pixels relative to the window's top-left. The
/// frontend owns the layout and reports it, so restyling cannot desync this.
#[derive(Default)]
struct Grip(Mutex<Option<[f64; 4]>>);

/// Set when the window moves or resizes other than by dragging, so the grip
/// watcher re-reads its cached placement at once rather than up to half a
/// second later, when a wheel notch could already have missed the grip.
#[derive(Default)]
struct Moved(AtomicBool);

/// Whether the window has been sized since launch. The first sizing restores
/// the last placement by the edges it sat on; later ones grow away from them.
#[derive(Default)]
struct Sized(AtomicBool);

/// The placement last requested, and when. X11 applies moves and resizes
/// asynchronously, so for a moment the window still reports its old rect;
/// sizing and the grip watcher use this one until it has had time to land.
#[derive(Default)]
struct Requested(Mutex<Option<(Rect, Instant)>>);

const SETTLE: Duration = Duration::from_millis(500);

/// Where the window stood before its last resizes, and what the last one made of
/// it (`geometry::resize_base`), so sizing up and back down ends where it began.
#[derive(Default)]
struct Resized(Mutex<Option<(Stand, Rect)>>);

/// Where the gauge was last put, by the app or by a drag (none while one moves
/// it), and on which screen, with all the monitors there were. Kept when the
/// system scales the gauge, or when the monitors change: the gauge may then lie
/// past an edge, and that is not a place anyone gave it.
#[derive(Default)]
struct Stood(Mutex<Option<(Stand, Vec<Display>)>>);

/// Where the statusLine hook publishes: Tauri's app-local-data dir, not the
/// install dir, which a per-machine install puts under Program Files where the
/// hook cannot write.
fn klepsydra_dir(app: &tauri::AppHandle) -> Option<PathBuf> {
    // An override that is empty or relative would put `accounts` under whatever
    // the working directory happens to be -- for a Run-key launch, the install
    // directory again.
    own_dir().or_else(|| app.path().app_local_data_dir().ok())
}

/// The data folder `KLEPSYDRA_DIR` names, when it names a usable one.
fn own_dir() -> Option<PathBuf> {
    let explicit = PathBuf::from(std::env::var_os("KLEPSYDRA_DIR")?);
    explicit.is_absolute().then_some(explicit)
}

/// Where readings and the autostart marker lived before they moved out of the
/// install directory. Read, never written. Only Windows builds ever wrote there.
///
/// Resolved through the same call as the new location rather than through
/// `%LOCALAPPDATA%`: Windows answers the known-folder query and the environment
/// variable separately, and under folder redirection they disagree -- which
/// here would read as a fresh install.
fn legacy_dir(app: &tauri::AppHandle) -> Option<PathBuf> {
    if !cfg!(windows) {
        return None;
    }
    let root = app.path().local_data_dir().ok()?;
    root.is_absolute().then(|| root.join("klepsydra"))
}

/// Where the statusLine hook has published: the data folder, and the old
/// location too, since the hook is a copy in the user's ~/.claude and an
/// upgraded overlay meets a hook still publishing where it always did.
fn usage_dirs(app: &tauri::AppHandle) -> Vec<PathBuf> {
    [klepsydra_dir(app), legacy_dir(app)]
        .into_iter()
        .flatten()
        .collect()
}

/// Every published reading, one file per Claude Code session, so no two
/// terminals contend for a file. Reconciling sessions of one account that
/// disagree, or appear in both folders, is the frontend's job.
#[tauri::command]
fn read_usage(app: tauri::AppHandle) -> serde_json::Value {
    serde_json::Value::Array(readings(&app))
}

/// The one usage reader the gauge, the wall, the launcher and the phone
/// server share, so each tick opens only the readings written since the last.
#[derive(Clone, Default)]
pub struct UsageReader(std::sync::Arc<std::sync::Mutex<klepsydra_fleet::usage::Reader>>);

impl UsageReader {
    /// Every reading under `dirs`. A panic mid-read leaves the memo holding
    /// only values read whole (at worst it forgets some), so a poisoned lock
    /// is taken as is.
    pub fn read<P: AsRef<std::path::Path>>(
        &self,
        dirs: impl IntoIterator<Item = P>,
    ) -> Vec<serde_json::Value> {
        self.0
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .read(dirs)
    }
}

/// Every published reading, through the shared reader.
fn readings(app: &tauri::AppHandle) -> Vec<serde_json::Value> {
    app.state::<UsageReader>().read(usage_dirs(app))
}

/// Small settings the gauge keeps for itself: the zoom level, the saved home,
/// where the window last sat, the wall's card density, split mode, the
/// character theme and the Voices mode.
fn prefs_path(app: &tauri::AppHandle) -> Option<PathBuf> {
    klepsydra_dir(app).map(|d| d.join(PREFS_FILE))
}

/// The prefs, empty when there is no file yet. `None` when one exists but
/// cannot be read or parsed, so a write never replaces it with less.
fn read_prefs(app: &tauri::AppHandle) -> Option<serde_json::Map<String, serde_json::Value>> {
    read_prefs_at(&prefs_path(app)?)
}

fn write_pref(app: &tauri::AppHandle, key: &str, value: serde_json::Value) -> bool {
    if let Some(path) = prefs_path(app) {
        write_pref_at(&path, key, value)
    } else {
        false
    }
}

/// One prefs.json write at a time in this process: each is a read, a change
/// and a rename, so two at once would lose one key or share the tmp file.
static PREFS_WRITE: Mutex<()> = Mutex::new(());

fn write_pref_at(path: &std::path::Path, key: &str, value: serde_json::Value) -> bool {
    change_pref_at(path, key, |_| value)
}

/// Save what `to` makes of `key`'s value as it is saved now. Read and written
/// under one lock, so two changes to a list at once both stand.
fn change_pref(
    app: &tauri::AppHandle,
    key: &str,
    to: impl FnOnce(Option<&serde_json::Value>) -> serde_json::Value,
) -> bool {
    prefs_path(app).is_some_and(|path| change_pref_at(&path, key, to))
}

fn change_pref_at(
    path: &std::path::Path,
    key: &str,
    to: impl FnOnce(Option<&serde_json::Value>) -> serde_json::Value,
) -> bool {
    let _one = PREFS_WRITE.lock().unwrap_or_else(|e| e.into_inner());
    let Some(mut prefs) = read_prefs_at(path) else {
        log::error!(
            event = "klepsydra.prefs.not_saved", key = key;
            "{key} not saved: {PREFS_FILE} is not a readable JSON object, and is left as it is"
        );
        return false;
    };
    let value = to(prefs.get(key));
    prefs.insert(key.into(), value);
    if let Err(e) = save_prefs_at(path, prefs) {
        log::error!(event = "klepsydra.prefs.not_saved", key = key; "{key} not saved to {PREFS_FILE}: {e}");
        return false;
    }
    true
}

/// Each layout keeps its own zoom: compact is sized to the taskbar, the full
/// layout to the desk.
fn zoom_key(layout: Option<&str>) -> &'static str {
    if layout == Some("compact") {
        "zoom_compact"
    } else {
        "zoom"
    }
}

#[tauri::command]
fn get_zoom(app: tauri::AppHandle, layout: Option<String>) -> i64 {
    read_prefs(&app)
        .and_then(|p| p.get(zoom_key(layout.as_deref()))?.as_i64())
        .unwrap_or(0)
}

fn rect_json(r: Rect) -> serde_json::Value {
    serde_json::json!({ "x": r.x, "y": r.y, "w": r.w, "h": r.h })
}

fn json_rect(v: &serde_json::Value) -> Option<Rect> {
    let int = |k: &str| -> Option<i32> { Some(v.get(k)?.as_i64()? as i32) };
    Some(Rect::new(int("x")?, int("y")?, int("w")?, int("h")?))
}

#[tauri::command]
fn set_zoom(app: tauri::AppHandle, level: i64, layout: Option<String>) {
    write_pref(&app, zoom_key(layout.as_deref()), serde_json::json!(level));
}

/// The gauge's layout: "compact" (a ring per window in one row, low enough to
/// sit inside the taskbar) or "full" (a bar per window).
fn layout_of(app: &tauri::AppHandle) -> &'static str {
    match read_prefs(app).and_then(|p| p.get("layout")?.as_str().map(str::to_owned)) {
        Some(l) if l == "compact" => "compact",
        _ => "full",
    }
}

/// Who follows the layout: the gauge, sent the saved layout when it subscribes
/// and again after each change from Settings. A type of its own, not an alias:
/// the fleet's hub is managed state of the same shape.
#[derive(Default)]
struct Layouts(klepsydra_fleet::hub::Hub<fleet::Webview>);

#[tauri::command]
fn layout_subscribe(
    window: tauri::WebviewWindow,
    layouts: tauri::State<'_, Layouts>,
    on_message: Channel<serde_json::Value>,
) {
    layouts
        .0
        .subscribe(window.label(), fleet::Webview(on_message));
}

/// Save a layout chosen in settings and send the gauge the layout now saved,
/// so the gauge, the page and the next start agree even if the save failed.
/// True when that layout is compact.
fn set_layout(app: &tauri::AppHandle, compact: bool) -> bool {
    let want = if compact { "compact" } else { "full" };
    write_pref(app, "layout", serde_json::json!(want));
    let saved = layout_of(app);
    app.state::<Layouts>().0.publish(serde_json::json!(saved));
    saved == "compact"
}

/// Whether the gauge is compact now, for the settings page.
#[tauri::command]
fn get_layout(app: tauri::AppHandle) -> bool {
    layout_of(&app) == "compact"
}

/// Settings' "Compact layout": what [`set_layout`] saved and sent the gauge.
#[tauri::command]
fn set_layout_mode(app: tauri::AppHandle, compact: bool) -> bool {
    set_layout(&app, compact)
}

/// Start at login as the system has it, whether `KLEPSYDRA_NO_AUTOSTART`
/// holds it as it is, and the row's name on this system.
#[derive(serde::Serialize)]
struct Autostart {
    on: bool,
    held: bool,
    label: &'static str,
}

fn autostart_now(app: &tauri::AppHandle) -> Autostart {
    Autostart {
        on: app.autolaunch().is_enabled().unwrap_or(false),
        held: autostart_held(),
        label: if cfg!(windows) {
            "Start with Windows"
        } else {
            "Start at login"
        },
    }
}

#[tauri::command]
fn get_autostart(app: tauri::AppHandle) -> Autostart {
    autostart_now(&app)
}

/// Settings' "Start with Windows": set the login entry unless held, then
/// return what the system has, which is what the row shows.
#[tauri::command]
fn set_autostart(app: tauri::AppHandle, enabled: bool) -> Autostart {
    if !autostart_held() {
        let mgr = app.autolaunch();
        let done = if enabled { mgr.enable() } else { mgr.disable() };
        if let Err(e) = done {
            log::error!(event = "klepsydra.autostart.failed", enabled = enabled; "autostart: the login entry did not change: {e}");
        }
    }
    autostart_now(&app)
}

/// Ping's saved state. Ping plays only on Windows; elsewhere the settings
/// page hides the row, as the tray had no Ping item there.
#[tauri::command]
fn get_ping(app: tauri::AppHandle) -> Result<bool, String> {
    if !cfg!(windows) {
        return Err("Ping plays on Windows only.".into());
    }
    Ok(ping_saved(&app))
}

fn ping_saved(app: &tauri::AppHandle) -> bool {
    read_prefs(app)
        .and_then(|p| p.get("ping")?.as_bool())
        .unwrap_or(false)
}

/// Settings' "Ping": save it, play the chime it turns on, and return the
/// state prefs.json kept.
#[tauri::command]
fn set_ping(app: tauri::AppHandle, on: bool) -> Result<bool, String> {
    if !cfg!(windows) {
        return Err("Ping plays on Windows only.".into());
    }
    write_pref(&app, "ping", serde_json::json!(on));
    let saved = ping_saved(&app);
    #[cfg(windows)]
    {
        ping::set(saved);
        if saved && on {
            ping::preview(klepsydra_fleet::cue::Cue::NeedsYou);
        }
    }
    Ok(saved)
}

/// Settings' "Phone wall" as it is now, with why when it could not start.
#[tauri::command]
fn get_phone_wall(app: tauri::AppHandle) -> phone::Status {
    phone::status(&app)
}

/// Settings' "Phone wall": save the choice, start or stop the wall, and
/// return the row as it is then.
#[tauri::command]
fn set_phone_wall(app: tauri::AppHandle, on: bool) -> phone::Status {
    write_pref(&app, phone::PREF, serde_json::json!(on)); // not taken, the answer says so
    phone::set(&app, on)
}

/// Where the window is: the rect last requested while it may still be landing,
/// else what the window reports.
fn current(window: &tauri::WebviewWindow) -> Option<Rect> {
    let requested = window.state::<Requested>().0.lock().ok().and_then(|r| *r);
    requested
        .filter(|(_, at)| at.elapsed() < SETTLE)
        .map(|(r, _)| r)
        .or_else(|| placement(window))
}

fn placement(window: &tauri::WebviewWindow) -> Option<Rect> {
    let pos = window.outer_position().ok()?;
    let size = window.outer_size().ok()?;
    Some(Rect::new(
        pos.x,
        pos.y,
        size.width as i32,
        size.height as i32,
    ))
}

fn monitor_rect(m: &tauri::Monitor) -> Rect {
    Rect::new(
        m.position().x,
        m.position().y,
        m.size().width as i32,
        m.size().height as i32,
    )
}

fn display_of(m: &tauri::Monitor) -> Display {
    Display {
        name: m.name().cloned(),
        bounds: monitor_rect(m),
        scale: m.scale_factor(),
    }
}

/// Put the gauge at `to`, and keep where that is ([`Stood`]). Its screen is
/// worked out from the rect: X11 moves the window only later.
fn place(window: &tauri::WebviewWindow, from: Rect, to: Rect) -> Result<(), String> {
    let at = if to == from { to } else { shift(window, to)? };
    let all = displays(window);
    let put = Stand::sent(at, &all).map(|s| (s, all));
    if let Ok(mut stood) = window.state::<Stood>().0.lock() {
        *stood = put;
    }
    Ok(())
}

/// The bounds of the monitor most of the gauge lies on now.
fn monitor_under(window: &tauri::WebviewWindow) -> Option<Rect> {
    let on = window.current_monitor().ok().flatten();
    on.map(|m| monitor_rect(&m))
}

/// The gauge at `at`, where it is now, with where it was put ([`Stood`]).
fn stand(window: &tauri::WebviewWindow, at: Rect) -> Option<Stand> {
    let known = window
        .state::<Stood>()
        .0
        .lock()
        .ok()
        .and_then(|s| s.clone());
    let all = displays(window);
    known
        .map(|(s, then)| s.now_at(at, &then, &all))
        .or_else(|| Stand::sent(at, &all))
}

/// Move and resize to `to`, and tell the grip watcher, which also saves the
/// spot once the moves settle. A window that lands on a monitor of another scale
/// is resized for it before this returns, so its rect is read back. Returns
/// where the gauge is then, or will be once the move has landed.
fn shift(window: &tauri::WebviewWindow, to: Rect) -> Result<Rect, String> {
    let request = |at: Rect| {
        if let Ok(mut r) = window.state::<Requested>().0.lock() {
            *r = Some((at, Instant::now()));
        }
    };
    let scale = window.scale_factor().ok();
    let mut at = to;
    request(at);
    move_resize(window, at)?;
    if window.scale_factor().ok() != scale {
        if let Some(landed) = placement(window) {
            at = landed;
            request(at);
        }
    }
    window.state::<Moved>().0.store(true, Ordering::Relaxed);
    Ok(at)
}

/// Bring the gauge onto the monitor `to` lies on, when it is not on it yet
/// (`geometry::way_in`), and return where it is then: Windows has sized it for
/// that monitor, so `to` can be any place on it, past an edge too.
fn enter(window: &tauri::WebviewWindow, from: Rect, to: Rect) -> Result<Rect, String> {
    let all = displays(window);
    let Some(there) = geometry::nearest(&to, &all) else {
        return Ok(from);
    };
    if monitor_under(window) == Some(there.bounds) {
        return Ok(from);
    }
    place(window, from, geometry::way_in(from, to, there.bounds))?;
    current(window).ok_or_else(|| "window placement unavailable".into())
}

/// Move the gauge to `to`, worked out at the size it has on the monitor there.
fn send(window: &tauri::WebviewWindow, from: Rect, to: Rect) -> Result<(), String> {
    let from = enter(window, from, to)?;
    place(
        window,
        from,
        Rect {
            x: to.x,
            y: to.y,
            ..from
        },
    )
}

/// One SetWindowPos, so no frame shows the new size at the old spot, which
/// could cross onto another monitor and set off a DPI change mid-move.
#[cfg(windows)]
fn move_resize(window: &tauri::WebviewWindow, r: Rect) -> Result<(), String> {
    const SWP_NOZORDER: u32 = 0x0004;
    const SWP_NOACTIVATE: u32 = 0x0010;
    let hwnd = window.hwnd().map_err(|e| e.to_string())?;
    let flags = SWP_NOZORDER | SWP_NOACTIVATE;
    match unsafe { win32::SetWindowPos(hwnd.0 as isize, 0, r.x, r.y, r.w, r.h, flags) } {
        0 => Err("SetWindowPos failed".into()),
        _ => Ok(()),
    }
}

#[cfg(not(windows))]
fn move_resize(window: &tauri::WebviewWindow, r: Rect) -> Result<(), String> {
    window
        .set_position(PhysicalPosition::new(r.x, r.y))
        .map_err(|e| e.to_string())?;
    window
        .set_size(tauri::PhysicalSize::new(r.w as u32, r.h as u32))
        .map_err(|e| e.to_string())
}

/// The frontend reports the size its panel needs (CSS pixels): a row per
/// account window, times the zoom, and the fleet strip beside it, with the
/// grip's and the strip's new rectangles. `pin` marks a zoom: the content
/// under the pointer, read now rather than when the wheel event fired, stays
/// under it, so the grip does too. Otherwise the window grows away from the
/// screen edges it sits nearest. Either way it is kept on its monitor, and past
/// an edge only where it hung past that edge before.
/// `level` and `layout` are the zoom it wears, for the settings page's sliders.
#[tauri::command]
#[allow(clippy::too_many_arguments)]
fn set_size(
    window: tauri::WebviewWindow,
    width: f64,
    height: f64,
    pin: bool,
    grip: Option<[f64; 4]>,
    strip: Option<[f64; 4]>,
    level: Option<i64>,
    layout: Option<String>,
) -> Result<(), String> {
    if let (Some(level), Some(layout)) = (level, layout) {
        window.state::<spot::Spots>().wear(level, layout);
    }
    if let (Some(g), Ok(mut slot)) = (grip, window.state::<Grip>().0.lock()) {
        *slot = Some(g);
    }
    if let Ok(mut slot) = window.state::<fleet::Strip>().0.lock() {
        *slot = strip;
    }
    let mut from = current(&window).ok_or("window placement unavailable")?;
    let first = !window.state::<Sized>().0.swap(true, Ordering::Relaxed);
    // The window-state plugin restores only the top-left corner. If the window
    // last sat there, restore that rect by its edges instead, so a gauge docked
    // on the taskbar stays docked whatever its rows are now, and one past an
    // edge stays past it.
    let last = if first {
        read_prefs(window.app_handle())
            .and_then(|p| {
                let last = p.get("last")?;
                Some((json_rect(last)?, last.get("on").and_then(json_rect)))
            })
            .filter(|(r, _)| geometry::reopens_at(*r, from, &displays(&window)))
    } else {
        None
    };
    let monitor = if let Some((last, _)) = last {
        // At the size it opened with it may lie mostly on another monitor.
        from = enter(&window, from, last)?;
        geometry::nearest(&last, &displays(&window)).map(|d| d.bounds)
    } else {
        monitor_under(&window)
    };
    let scale = window.scale_factor().map_err(|e| e.to_string())?;
    let w = (width.max(1.0) * scale).round() as i32;
    let h = (height.max(1.0) * scale).round() as i32;

    let cursor = if pin && !first {
        pointer(window.app_handle())
    } else {
        None
    };
    let stand = |on: Rect| stand(&window, from).unwrap_or(Stand::new(from, on));
    let mut base = None; // what an unpinned resize grew from
    let to = match (first, last, cursor, monitor) {
        (true, Some((rect, on)), _, Some(m)) => {
            let last = on.map_or_else(|| Stand::guess(rect, m), |on| Stand::new(rect, on));
            let (grown, to) = geometry::regrow(last, None, w, h, m);
            base = Some(grown);
            to
        }
        (true, _, _, Some(m)) => geometry::clamp_into(Rect { w, h, ..from }, m),
        (true, ..) => Rect { w, h, ..from },
        (false, _, Some(p), _) => {
            // Everything scales with the width, so its ratio is the zoom's.
            let ratio = w as f64 / from.w.max(1) as f64;
            let (px, py) = (p.x.round() as i32, p.y.round() as i32);
            let zoomed = geometry::grow_from_point(from, w, h, px, py, ratio);
            monitor.map_or(zoomed, |m| geometry::keep_docked(stand(m), zoomed, m))
        }
        (false, _, None, Some(m)) => {
            let last = window.state::<Resized>().0.lock().ok().and_then(|r| *r);
            let (grown, to) = geometry::regrow(stand(m), last, w, h, m);
            base = Some(grown);
            to
        }
        (false, _, None, None) => Rect { w, h, ..from },
    };
    place(&window, from, to)?;
    if let Ok(mut r) = window.state::<Resized>().0.lock() {
        *r = base.map(|b| (b, to));
    }
    spot::tell(window.app_handle());
    Ok(())
}

#[tauri::command]
fn set_grip(
    grip: tauri::State<'_, Grip>,
    strip_state: tauri::State<'_, fleet::Strip>,
    x: f64,
    y: f64,
    w: f64,
    h: f64,
    strip: Option<[f64; 4]>,
) {
    if let Ok(mut g) = grip.0.lock() {
        *g = Some([x, y, w, h]);
    }
    if let Ok(mut s) = strip_state.0.lock() {
        *s = strip;
    }
}

/// Re-assert topmost above every other topmost window, the taskbar included.
///
/// Clicking the (also topmost) taskbar buries the gauge. Tauri's
/// `set_always_on_top` is a no-op when the flag is already set, so this calls
/// SetWindowPos directly.
#[cfg(windows)]
fn raise_above_taskbar(window: &tauri::WebviewWindow) {
    const HWND_TOPMOST: isize = -1;
    const SWP_NOSIZE: u32 = 0x0001;
    const SWP_NOMOVE: u32 = 0x0002;
    const SWP_NOACTIVATE: u32 = 0x0010;

    if let Ok(hwnd) = window.hwnd() {
        unsafe {
            win32::SetWindowPos(
                hwnd.0 as isize,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            );
        }
    }
}

#[cfg(not(windows))]
fn raise_above_taskbar(_window: &tauri::WebviewWindow) {}

#[cfg(windows)]
mod win32 {
    #[link(name = "user32")]
    unsafe extern "system" {
        pub fn SetWindowPos(
            hwnd: isize,
            insert_after: isize,
            x: i32,
            y: i32,
            cx: i32,
            cy: i32,
            flags: u32,
        ) -> i32;
    }
}

fn displays(window: &tauri::WebviewWindow) -> Vec<Display> {
    window
        .available_monitors()
        .unwrap_or_default()
        .iter()
        .map(display_of)
        .collect()
}

/// Remember where the gauge sits now, at its size, and on which monitor; wholly
/// on it if only a changed screen or scale left it past an edge.
fn set_home(window: &tauri::WebviewWindow) {
    let all = displays(window);
    let Some(stand) = current(window).and_then(|at| stand(window, at)) else {
        return;
    };
    let Some(d) = geometry::nearest(&stand.rect, &all) else {
        return;
    };
    let at = stand.settled(d.bounds);
    let home = serde_json::json!({
        "rect": rect_json(at),
        "monitor": { "name": d.name, "bounds": rect_json(d.bounds), "scale": d.scale },
    });
    write_pref(window.app_handle(), "home", home);
    window.state::<spot::Spots>().home_moved();
    spot::tell(window.app_handle());
}

fn saved_home(app: &tauri::AppHandle) -> Option<Home> {
    let prefs = read_prefs(app)?;
    let home = prefs.get("home")?;
    let m = home.get("monitor")?;
    Some(Home {
        rect: json_rect(home.get("rect")?)?,
        display: Display {
            name: m.get("name").and_then(|n| n.as_str()).map(String::from),
            bounds: json_rect(m.get("bounds")?)?,
            scale: m.get("scale").and_then(|s| s.as_f64()).unwrap_or(1.0),
        },
    })
}

/// Save where the window is, for the next launch: the plugin keeps its
/// corner, and the full rect lets the first sizing keep the edge it sat on. It
/// is the rect the gauge was put at, with its screen's bounds, since the scale
/// and the screen may be others by then.
fn remember(app: &tauri::AppHandle, window: &tauri::WebviewWindow) {
    let _ = app.save_window_state(tauri_plugin_window_state::StateFlags::POSITION);
    let Some(stand) = current(window).and_then(|at| stand(window, at)) else {
        return;
    };
    let all = displays(window);
    if let Ok(mut stood) = window.state::<Stood>().0.lock() {
        stood.get_or_insert_with(|| (stand, all));
    }
    let mut last = rect_json(stand.put);
    last["on"] = rect_json(stand.on);
    write_pref(app, "last", last);
}

/// Where the gauge at `from` goes home to: where the tray's "Set the meter's
/// home here" saved it, adjusted to the monitors attached now. With no home, the
/// default spot: over the primary monitor's taskbar, 220px in from the right,
/// wholly on screen. Either way at the size the gauge will have at the
/// destination monitor's scale.
fn home_for(window: &tauri::WebviewWindow, from: Rect) -> Result<Rect, String> {
    let scale = window.scale_factor().map_err(|e| e.to_string())?;
    let (w, h) = (from.w as f64 / scale, from.h as f64 / scale);
    let home = window
        .state::<spot::Spots>()
        .home(|| saved_home(window.app_handle()))
        .and_then(|home| geometry::home_rect(&home, w, h, &displays(window)));
    if let Some(to) = home {
        return Ok(to);
    }
    let primary = window
        .primary_monitor()
        .map_err(|e| e.to_string())?
        .ok_or("no primary monitor")?;
    Ok(geometry::default_rect(&display_of(&primary), w, h))
}

/// Put the gauge back home. The move keeps the current size: Windows rescales
/// the window as it lands on a monitor with a different scale, and sizing it
/// ahead of that would scale it twice (`enter`).
fn reset_position(window: tauri::WebviewWindow) -> Result<(), String> {
    let from = current(&window).ok_or("window placement unavailable")?;
    send(&window, from, home_for(&window, from)?)
}

/// Draw the tray icon as a miniature of the bar, filled to `pct` in the colour
/// the frontend resolved. 32px so Windows downscales to whatever tray size is in use.
fn gauge_icon(pct: f64, rgb: (u8, u8, u8)) -> tauri::image::Image<'static> {
    const N: usize = 32;
    const H: usize = 14; // bar height
    const M: usize = 3; // side margin

    let mut buf = vec![0u8; N * N * 4];
    let y0 = (N - H) / 2;
    let w = N - 2 * M;
    let r = (H / 2) as i32;
    let pct = pct.clamp(0.0, 100.0);
    let fill_w = ((w as f64) * pct / 100.0).round() as usize;
    // A nonzero reading keeps at least a round dot, matching the overlay.
    let fill_w = if pct > 0.0 { fill_w.max(H) } else { 0 };

    for y in y0..y0 + H {
        for x in M..M + w {
            // Capsule: circular at the two ends, square through the middle.
            let cx = if x < M + H / 2 {
                (M + H / 2) as i32
            } else if x >= M + w - H / 2 {
                (M + w - H / 2) as i32
            } else {
                x as i32
            };
            let (dx, dy) = (x as i32 - cx, y as i32 - (y0 + H / 2) as i32);
            if dx * dx + dy * dy > r * r {
                continue;
            }
            let (cr, cg, cb) = if x < M + fill_w { rgb } else { (70, 70, 70) };
            let i = (y * N + x) * 4;
            buf[i] = cr;
            buf[i + 1] = cg;
            buf[i + 2] = cb;
            buf[i + 3] = 255;
        }
    }
    tauri::image::Image::new_owned(buf, N as u32, N as u32)
}

/// Mirror the primary reading onto the tray icon, so the level stays readable
/// when the overlay is covered or a fullscreen app is in front.
#[tauri::command]
fn set_tray_level(app: tauri::AppHandle, pct: f64, r: u8, g: u8, b: u8) {
    // Hidden, the gauge reads nothing: a reading still on its way is not kept on the icon.
    if !meter::shown() {
        return;
    }
    if let Some(tray) = app.tray_by_id("main") {
        let _ = tray.set_icon(Some(gauge_icon(pct, (r, g, b))));
    }
}

/// The pointer in physical desktop pixels, and whether the left button is down.
///
/// Read from the OS rather than the webview: `data-tauri-drag-region` needs a
/// focused window, and this one is deliberately unfocused and click-through,
/// so webview drag never fires. Polling the button here sidesteps that.
struct Pointer {
    x: f64,
    y: f64,
    pressed: bool,
}

/// Windows: straight from user32 on this thread. `AppHandle::cursor_position`
/// answers the same GetCursorPos from the event loop, so off the main thread
/// each call is a round trip that wakes it, 60 times a second at idle. The
/// process is per-monitor DPI aware, so these are physical desktop pixels.
#[cfg(windows)]
fn pointer(_app: &tauri::AppHandle) -> Option<Pointer> {
    #[repr(C)]
    struct Point {
        x: i32,
        y: i32,
    }
    #[link(name = "user32")]
    unsafe extern "system" {
        fn GetAsyncKeyState(key: i32) -> i16;
        fn GetCursorPos(point: *mut Point) -> i32;
    }
    const VK_LBUTTON: i32 = 0x01;
    let mut cursor = Point { x: 0, y: 0 };
    if unsafe { GetCursorPos(&mut cursor) } == 0 {
        return None;
    }
    let pressed = unsafe { (GetAsyncKeyState(VK_LBUTTON) as u16 & 0x8000) != 0 };
    Some(Pointer {
        x: f64::from(cursor.x),
        y: f64::from(cursor.y),
        pressed,
    })
}

/// X11: one XQueryPointer on the root window answers both, over the watcher
/// thread's own connection, so polling queues nothing on the GTK main loop. A
/// failed or dropped connection is retried, so an X server that was not ready
/// at login costs dragging only until the next attempt.
///
/// Off X11 it answers nothing. A Wayland compositor shows clients no global
/// pointer, and XWayland sees only presses over X11 windows, so the handle
/// stays inert rather than reacting to another window's clicks.
#[cfg(target_os = "linux")]
fn pointer(_app: &tauri::AppHandle) -> Option<Pointer> {
    use std::cell::RefCell;
    use std::sync::OnceLock;
    use x11rb::connection::Connection;
    use x11rb::protocol::xproto::{ConnectionExt, KeyButMask, Window};
    use x11rb::rust_connection::RustConnection;

    const RETRY: Duration = Duration::from_secs(2);
    type Link = Option<(RustConnection, Window)>;
    thread_local! {
        static X: RefCell<(Link, Option<Instant>)> = const { RefCell::new((None, None)) };
    }
    // GDK's choice: Wayland whenever a compositor is reachable, unless forced.
    static ON_X11: OnceLock<bool> = OnceLock::new();
    let on_x11 = *ON_X11.get_or_init(|| match std::env::var("GDK_BACKEND") {
        Ok(backend) if backend.starts_with("x11") => true,
        _ => std::env::var_os("WAYLAND_DISPLAY").is_none(),
    });
    if !on_x11 {
        return None;
    }

    X.with_borrow_mut(|(link, last_try)| {
        if link.is_none() {
            if last_try.is_some_and(|t| t.elapsed() < RETRY) {
                return None;
            }
            *last_try = Some(Instant::now());
            *link = x11rb::connect(None).ok().map(|(conn, screen)| {
                let root = conn.setup().roots[screen].root;
                (conn, root)
            });
        }
        let (conn, root) = link.as_ref()?;
        let reply = conn
            .query_pointer(*root)
            .ok()
            .and_then(|cookie| cookie.reply().ok());
        if reply.is_none() {
            *link = None;
        }
        reply.map(|r| Pointer {
            x: r.root_x as f64,
            y: r.root_y as f64,
            pressed: r.mask.contains(KeyButMask::BUTTON1),
        })
    })
}

#[cfg(not(any(windows, target_os = "linux")))]
fn pointer(app: &tauri::AppHandle) -> Option<Pointer> {
    let cursor = app.cursor_position().ok()?;
    Some(Pointer {
        x: cursor.x,
        y: cursor.y,
        pressed: false,
    })
}

/// The window's placement in physical desktop pixels, with its display scale,
/// as the pointer watcher caches it.
#[derive(Clone, Copy)]
struct Placed {
    x: f64,
    y: f64,
    w: f64,
    h: f64,
    scale: f64,
}

fn placed(window: &tauri::WebviewWindow) -> Option<Placed> {
    let r = current(window)?;
    Some(Placed {
        x: r.x as f64,
        y: r.y as f64,
        w: r.w as f64,
        h: r.h as f64,
        scale: window.scale_factor().ok()?,
    })
}

/// An undecorated resizable window gets tao's edge-resize band on Linux: a press
/// within it starts a window-manager resize. Hit areas stop short of the band,
/// so a press there passes through instead. Windows is not resizable, so it
/// has no band.
fn resize_band(g: Placed) -> Option<f64> {
    cfg!(target_os = "linux").then(|| geometry::resize_inset(g.scale))
}

/// Neither Windows nor Tauri's X11 backend offers per-region hit testing for a
/// click-through window, so this watches the pointer and makes the whole window
/// interactive only while it is over the grab handle or the fleet strip. The
/// same loop owns dragging, for the reason described on `Pointer`.
fn watch_grip(app: tauri::AppHandle) {
    std::thread::spawn(move || {
        let mut interactive = false;
        let mut ticks: u32 = 0;
        let mut was_pressed = false;
        // Cursor offset from the window origin, set when a drag begins.
        let mut drag_offset: Option<(f64, f64)> = None;
        // Every window getter is a round trip to the main thread, so the
        // placement is cached and refreshed twice a second. Only this loop's
        // drag moves the window quickly, and it updates the cache itself.
        let mut geo: Option<Placed> = None;
        // When to save the position after a resize or reset moved the window:
        // once the moves settle, not on every wheel notch.
        let mut save_at: Option<Instant> = None;
        // The rect the settings page was last told of; none while a drag runs.
        let mut told: Option<(f64, f64, f64, f64)> = None;
        loop {
            std::thread::sleep(Duration::from_millis(16));
            ticks = ticks.wrapping_add(1);
            let Some(window) = app.get_webview_window("main") else {
                continue;
            };
            // A hidden gauge takes no mouse and holds no place above the taskbar.
            if !meter::shown() {
                // It comes back click-through, as this loop will believe it is.
                if interactive {
                    let _ = window.set_ignore_cursor_events(true);
                }
                (interactive, was_pressed, drag_offset, geo) = (false, false, None, None);
                std::thread::sleep(Duration::from_millis(250));
                continue;
            }
            let Some(rect) = app.state::<Grip>().0.lock().ok().and_then(|g| *g) else {
                continue;
            };
            let moved = app.state::<Moved>().0.swap(false, Ordering::Relaxed);
            if moved {
                save_at = Some(Instant::now() + Duration::from_millis(600));
            }
            if geo.is_none() || moved || (drag_offset.is_none() && ticks.is_multiple_of(30)) {
                geo = placed(&window);
                let at = geo.map(|g| (g.x, g.y, g.w, g.h));
                if drag_offset.is_none() && at.is_some() && at != told {
                    told = at;
                    spot::tell_soon(&app);
                }
            }
            if drag_offset.is_none() && save_at.is_some_and(|t| Instant::now() >= t) {
                save_at = None;
                remember(&app, &window);
            }
            let (Some(g), Some(cursor)) = (geo.as_mut(), pointer(&app)) else {
                continue;
            };

            // Hit areas in physical desktop coordinates. While already
            // interactive they are grown slightly, so a drag that outruns the
            // window by a pixel does not drop the mouse mid-move.
            let margin = if interactive { 8.0 } else { 0.0 };
            let band = resize_band(*g);
            let strip = app.state::<fleet::Strip>().0.lock().ok().and_then(|s| *s);
            let area = |css: [f64; 4]| {
                geometry::hit_area(css, (g.x, g.y), (g.w, g.h), g.scale, margin, band)
            };
            let on_grip = geometry::contains(area(rect), cursor.x, cursor.y);
            let on_strip = strip.is_some_and(|s| geometry::contains(area(s), cursor.x, cursor.y));
            let inside = on_grip || on_strip;

            // Only a press that *starts* on the handle begins a drag, so
            // dragging something else across the gauge cannot grab it.
            if cursor.pressed && !was_pressed && on_grip {
                drag_offset = Some((cursor.x - g.x, cursor.y - g.y));
                // The drag owns placement now; a pending request is stale.
                if let Ok(mut r) = app.state::<Requested>().0.lock() {
                    *r = None;
                }
            } else if !cursor.pressed && drag_offset.is_some() {
                drag_offset = None;
                remember(&app, &window);
            }
            was_pressed = cursor.pressed;

            if let Some((ox, oy)) = drag_offset {
                let was = (g.x, g.y);
                (g.x, g.y) = ((cursor.x - ox).round(), (cursor.y - oy).round());
                let _ = window.set_position(PhysicalPosition::new(g.x as i32, g.y as i32));
                if was != (g.x, g.y) {
                    if let Ok(mut stood) = app.state::<Stood>().0.lock() {
                        *stood = None;
                    }
                    told = None; // told again once it rests, should this one come before the move
                    spot::tell_soon(&app);
                }
                continue; // hold interactivity and skip the re-assert mid-drag
            }

            let has = geometry::has_mouse(interactive, inside, cursor.pressed);
            if has != interactive {
                interactive = has;
                let _ = window.set_ignore_cursor_events(!has);
            }

            // Twice a second. Measured: after the taskbar takes foreground the
            // gauge is buried until the next re-assert, so this interval is the
            // worst case it stays hidden.
            if ticks.is_multiple_of(30) && !accounts::menu_open() {
                raise_above_taskbar(&window);
            }
        }
    });
}

/// The app's managed state. Tauri keys state by type and panics at startup on
/// a type managed twice, so each needs a type of its own; a test builds this.
fn with_state<R: tauri::Runtime>(builder: tauri::Builder<R>) -> tauri::Builder<R> {
    builder
        .manage(Grip::default())
        .manage(fleet::Strip::default())
        .manage(fleet::Fleet::default())
        .manage(fleet::QueueFeed::default())
        .manage(fleet::JobsFeed::default())
        .manage(fleet::NeedsFeed::default())
        .manage(fleet::CiFeed::default())
        .manage(fleet::HealthFeed::default())
        .manage(fleet::CoveredFeed::default())
        .manage(caption::CaptionFeed::default())
        .manage(fleet::DayFeed::default())
        .manage(whatsnew::WhatsNew::default())
        .manage(Moved::default())
        .manage(Sized::default())
        .manage(Requested::default())
        .manage(Resized::default())
        .manage(Stood::default())
        .manage(spot::Spots::default())
        .manage(Layouts::default())
        .manage(accounts::Hidden::default())
        .manage(signin::Signins::default())
        .manage(launch::InFlight::default())
        .manage(launch::AgyModels::default())
        .manage(launch::PaneFlight::default())
        .manage(launch::JumpFlight::default())
        .manage(helper::Helpers::default())
        .manage(phone::Phone::default())
        .manage(UsageReader::default())
        .manage(theme::Themes::default())
        .manage(palette::Palettes::default())
        .manage(voices::VoicesReader::default())
        .manage(opacity::Opacities::default())
        .manage(meter::Meters::default())
        .manage(split::Follow::default())
}

/// `KLEPSYDRA_NO_AUTOSTART` set to anything but empty: this copy leaves the
/// login entry alone. The entry is one per app name, so a test copy started
/// with its own `KLEPSYDRA_DIR` would otherwise point it at itself.
fn autostart_held() -> bool {
    std::env::var_os("KLEPSYDRA_NO_AUTOSTART").is_some_and(|v| !v.is_empty())
}

/// Whether this runs beside the installed app, as a test copy: both of the
/// settings the README gives one. `KLEPSYDRA_DIR` alone may be the installed app's.
fn second_copy() -> bool {
    own_dir().is_some() && autostart_held()
}

/// One copy of the app at a time (#978). The plugin locks on the app
/// identifier, which a test copy shares, so a test copy goes without it.
/// Registered before every other plugin: a second start hands over and exits
/// as its plugins are set up, before anything of it touches the data folder.
fn one_copy(builder: tauri::Builder<tauri::Wry>, test_copy: bool) -> tauri::Builder<tauri::Wry> {
    if test_copy {
        return builder;
    }
    builder.plugin(tauri_plugin_single_instance::init(|app, _, _| {
        log::info!(event = "klepsydra.app.started_again"; "started again while running: this copy's wall comes forward");
        let app = app.clone();
        // Not here: the wall may be made now, which deadlocks on the main thread on Windows.
        tauri::async_runtime::spawn(async move {
            if let Err(e) = fleet::come_forward(app).await {
                log::warn!(event = "klepsydra.wall.focus_failed"; "the wall did not come forward: {e}");
            }
        });
    }))
}

fn main() {
    let builder = one_copy(tauri::Builder::default(), second_copy())
        // Then: a reset removes the window places before their plugin reads
        // them, and WebView2 reads its arguments with the first window.
        .plugin(early::plugin())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            None,
        ))
        .plugin(
            tauri_plugin_window_state::Builder::default()
                .with_filename(start::places_file(
                    own_dir().as_deref(),
                    tauri_plugin_window_state::DEFAULT_FILENAME,
                ))
                // Position only: the window sizes itself to its rows and zoom,
                // so a restored size would fight set_size on every launch.
                .with_state_flags(tauri_plugin_window_state::StateFlags::POSITION)
                .build(),
        );
    with_state(builder)
        .invoke_handler(tauri::generate_handler![
            read_usage,
            set_size,
            get_zoom,
            set_zoom,
            layout_subscribe,
            set_grip,
            set_tray_level,
            fleet::fleet_subscribe,
            caption::caption_subscribe,
            caption::caption_place,
            caption::caption_press,
            fleet::jobs_subscribe,
            fleet::queue_subscribe,
            fleet::needs_subscribe,
            fleet::ci_subscribe,
            fleet::health_subscribe,
            fleet::covered_subscribe,
            fleet::day_subscribe,
            games::pour_board,
            games::pour_answer,
            games::escape_board,
            whatsnew::whatsnew_subscribe,
            whatsnew::whatsnew_seen,
            whatsnew::whatsnew_open,
            fleet::open_work_list,
            whatsnew::get_whatsnew_mark,
            whatsnew::set_whatsnew_mark,
            fleet::open_wall,
            launch::open_folder,
            launch::open_github,
            split::get_split_mode,
            split::set_split_mode,
            split::split_subscribe,
            fleet::clear_session,
            fleet::ledger_today,
            fleet::reply_clip,
            fleet::kept_replies,
            fleet::kept_reply,
            fleet::session_message,
            fleet::session_chat,
            launch::end_session,
            launch::interrupt_session,
            launch::start_wrapup,
            launch::cancel_wrapup,
            fleet::get_wall_density,
            fleet::set_wall_density,
            fleet::get_streams_density,
            fleet::set_streams_density,
            fleet::get_character_motion,
            fleet::set_character_motion,
            fleet::get_needs_layout,
            fleet::set_needs_layout,
            fleet::get_drawer_width,
            fleet::set_drawer_width,
            fleet::needs_done,
            fleet::needs_undo,
            fleet::needs_open,
            theme::theme_subscribe,
            theme::set_theme,
            palette::palette_subscribe,
            palette::set_palette,
            voices::get_voices_mode,
            voices::set_voices_mode,
            voices::voices_settled,
            get_autostart,
            set_autostart,
            get_ping,
            set_ping,
            get_phone_wall,
            set_phone_wall,
            get_layout,
            set_layout_mode,
            meter::meter_subscribe,
            meter::set_meter_shown,
            spot::meter_spot_subscribe,
            spot::meter_spot,
            spot::move_meter,
            spot::reset_meter_spot,
            spot::meter_level_subscribe,
            spot::set_meter_level,
            accounts::hidden_accounts_subscribe,
            accounts::set_account_shown,
            accounts::account_menu,
            accounts::choose_accounts,
            signin::signins_subscribe,
            signin::signins_check,
            signin::signin_start,
            signin::signin_cancel,
            signin::signin_keep,
            signin::signin_open,
            signin::signin_terminal,
            signin::signin_name,
            signin::sign_out,
            launch::get_launch_folder,
            launch::set_launch_folder,
            fleet::get_fleet_files,
            fleet::choose_queue_file,
            fleet::choose_needs_file,
            opacity::opacity_subscribe,
            opacity::set_gauge_opacity,
            jump::jump_to_terminal,
            launch::launch_session,
            launch::agy_models,
            launch::engines_status,
            launch::new_session_prefs,
            launch::set_new_session_default,
            launch::set_new_session_choice,
            launch::recover_fleet
        ])
        .setup(|app| {
            logging::start(app.handle());
            early::report(app.handle());
            let window = app.get_webview_window("main").expect("main window");
            window.set_ignore_cursor_events(true)?;
            // GTK never sizes a non-resizable window below its content's
            // natural size, 200px for WebKit, so set_size could not shrink
            // it. Resizable arms tao's edge-resize band; watch_grip keeps the
            // grip out of it.
            #[cfg(target_os = "linux")]
            window.set_resizable(true)?;

            // Enable autostart once, on first run. Re-enabling unconditionally
            // would quietly undo the user turning it off in Settings. When it
            // is already on, re-register anyway so the recorded path follows the
            // executable if it moves.
            let autostart = app.autolaunch();
            let dir = klepsydra_dir(app.handle());
            let marker = dir.as_ref().map(|d| d.join(start::AUTOSTART_MARK));
            let legacy = legacy_dir(app.handle()).map(|d| d.join(start::AUTOSTART_MARK));
            let exists = |m: &Option<PathBuf>| m.as_ref().map(|m| m.exists()).unwrap_or(false);
            let first_run = marker.is_some() && !exists(&marker) && !exists(&legacy);
            if !autostart_held() && (first_run || autostart.is_enabled().unwrap_or(false)) {
                let _ = autostart.enable();
            }
            // Write the marker whenever it is missing, not only on a first run:
            // left unwritten, an upgraded install answers "have we been here
            // before?" out of the old directory forever, and tidying that
            // directory away silently re-enables autostart the user turned off.
            // A held copy decided nothing, so it leaves the first run unspent.
            if let Some(m) = marker.as_ref().filter(|m| !m.exists() && !autostart_held()) {
                if let Some(parent) = m.parent() {
                    let _ = std::fs::create_dir_all(parent);
                }
                let _ = std::fs::write(m, "");
            }
            let layout = layout_of(app.handle());
            app.state::<Layouts>().0.publish(serde_json::json!(layout));
            #[cfg(windows)]
            ping::set(ping_saved(app.handle()));
            // Off unless saved on: the wall on loopback for Tailscale Serve (README).
            phone::set(app.handle(), phone::saved(app.handle()));
            // The saved theme to each window as it subscribes, and to the hook's cast.
            theme::publish(app.handle());
            // Before any window subscribes, so each is sent the saved palette.
            palette::publish(app.handle());
            // Before any window subscribes, so each is sent the saved opacity.
            opacity::publish(app.handle());

            // Before any window subscribes, so no hidden account shows for a moment.
            accounts::publish(app.handle());
            meter::start(app.handle());
            tray::build(app.handle())?;

            raise_above_taskbar(&window);
            watch_grip(app.handle().clone());
            fleet::start(app.handle(), klepsydra_dir(app.handle()));
            fleet::start_jobs(app.handle(), klepsydra_dir(app.handle()));
            fleet::start_queue(app.handle());
            // A Linux desktop may show no tray: with the meter hidden too, only
            // the wall leads back to Settings.
            if cfg!(target_os = "linux") && !meter::shown() {
                tray::open(app.handle(), fleet::Page::Cards);
            }
            fleet::start_ci(app.handle(), klepsydra_dir(app.handle()));
            fleet::start_health(app.handle(), klepsydra_dir(app.handle()));
            fleet::start_day(app.handle(), klepsydra_dir(app.handle()));
            whatsnew::start(app.handle(), klepsydra_dir(app.handle()));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building klepsydra")
        .run(|_, event| {
            // Before Tauri hides every window on its way out.
            if let tauri::RunEvent::Exit = event {
                // Logged, so the doctor's "phone wall: no answer" reads as a quit, not a mystery.
                split::quitting();
                logging::stop();
            }
        });
}

#[cfg(test)]
mod tests {
    #[test]
    fn writers_of_different_keys_at_once_keep_every_key() {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("klepsydra-prefs-{nanos}"));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("prefs.json");
        let _ = std::fs::remove_file(&path);
        let writers: Vec<_> = (0..16)
            .map(|i| {
                let path = path.clone();
                std::thread::spawn(move || {
                    for n in 0..25 {
                        super::write_pref_at(&path, &format!("k{i}"), serde_json::json!(n));
                    }
                })
            })
            .collect();
        for w in writers {
            w.join().unwrap();
        }
        let prefs = super::read_prefs_at(&path).expect("prefs.json whole");
        let _ = std::fs::remove_file(&path);
        let _ = std::fs::remove_dir(&dir);
        for i in 0..16 {
            assert_eq!(
                prefs.get(&format!("k{i}")),
                Some(&serde_json::json!(24)),
                "k{i}"
            );
        }
    }

    #[test]
    fn a_reset_of_every_account_at_once_shows_them_all() {
        use klepsydra_fleet::hidden;
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("klepsydra-prefs-hidden-{nanos}"));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("prefs.json");
        let all = |on: bool| {
            let each: Vec<_> = (0..12)
                .map(|i| {
                    let path = path.clone();
                    std::thread::spawn(move || {
                        super::change_pref_at(&path, hidden::KEY, |now| {
                            hidden::with(now, &format!("account-{i}"), on)
                        })
                    })
                })
                .collect();
            for t in each {
                assert!(t.join().unwrap());
            }
            hidden::of(super::read_prefs_at(&path).as_ref()).len()
        };
        let counts = (all(false), all(true));
        let _ = std::fs::remove_file(&path);
        let _ = std::fs::remove_dir(&dir);
        assert_eq!(counts, (12, 0));
    }

    #[test]
    fn a_corrupt_prefs_file_is_refused_and_left_intact() {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("klepsydra-prefs-corrupt-{nanos}"));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("prefs.json");
        std::fs::write(&path, "{").unwrap();

        assert!(!super::write_pref_at(
            &path,
            "theme",
            serde_json::json!("kourai")
        ));
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "{");

        let _ = std::fs::remove_file(&path);
        let _ = std::fs::remove_dir(&dir);
    }

    #[test]
    fn every_managed_state_has_a_type_of_its_own() {
        // Builder::manage asserts that no type is managed twice.
        let _ = super::with_state(tauri::Builder::<tauri::Wry>::default());
    }
}
