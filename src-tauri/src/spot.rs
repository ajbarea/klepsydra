//! Where the gauge sits and how large it is, for the settings page's sliders:
//! the page asks for a place or a size here, and is told of each change,
//! whoever made it. The gauge's own page sizes the window (`set_size`), so a
//! size asked for on the sliders goes to it, never to the window.
//!
//! Everything here runs on the main thread, where Tauri runs a command that is
//! not async, so what is told is always in order.

use std::sync::{Mutex, MutexGuard};

use klepsydra_fleet::hub::Hub;
use serde::Serialize;
use serde_json::{json, Value};
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager};

use crate::geometry::{self, Home, Rect};

/// What the sliders show.
#[derive(Clone, Debug, PartialEq, Serialize)]
struct Spot {
    /// The zoom level worn (src/zoom.js), and the layout it is worn in.
    level: i64,
    layout: String,
    /// The gauge's size and its monitor's, in physical pixels.
    size: [i32; 2],
    screen: [i32; 2],
    /// Where that monitor starts on the desktop, which tells one from another.
    on: [i32; 2],
    /// Its place across and down, as shares of its free travel; none without any.
    x: Option<f64>,
    y: Option<f64>,
    /// Whether it sits where a reset would put it.
    home: bool,
}

#[derive(Default)]
pub struct Spots {
    pages: Hub<crate::fleet::Webview>,
    /// The gauge's own page. Not a hub: a page that loads again must not be
    /// sent the last size asked for, which a scroll may have changed since.
    gauge: Mutex<Option<Channel<Value>>>,
    worn: Mutex<Option<(i64, String)>>,
    /// The last spot told, and its number: of a reply and a message, which
    /// Tauri does not order, the page keeps the later.
    last: Mutex<(u64, Option<Spot>)>,
    /// The saved home once read, so a drag reads no file.
    home: Mutex<Option<Option<Home>>>,
}

fn lock<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

impl Spots {
    /// The gauge wears `level` in `layout` now.
    pub fn wear(&self, level: i64, layout: String) {
        *lock(&self.worn) = Some((level, layout));
    }

    /// The saved home, from `read` the first time.
    pub fn home(&self, read: impl FnOnce() -> Option<Home>) -> Option<Home> {
        lock(&self.home).get_or_insert_with(read).clone()
    }

    /// The tray saved a home: read it again.
    pub fn home_moved(&self) {
        *lock(&self.home) = None;
    }

    /// `spot` with its number, and whether it is news.
    fn number(&self, spot: Spot) -> (Value, bool) {
        let mut last = lock(&self.last);
        let news = last.1.as_ref() != Some(&spot);
        if news {
            last.0 += 1;
        }
        let mut told = json!(spot);
        told["n"] = json!(last.0);
        last.1 = Some(spot);
        (told, news)
    }
}

fn now(app: &AppHandle) -> Option<Spot> {
    let window = app.get_webview_window("main")?;
    let (level, layout) = lock(&app.state::<Spots>().worn).clone()?;
    let at = crate::current(&window)?;
    let monitor = crate::monitor_rect(&window.current_monitor().ok()??);
    let (x, y) = geometry::shares(at, monitor);
    Some(Spot {
        level,
        layout,
        size: [at.w, at.h],
        screen: [monitor.w, monitor.h],
        on: [monitor.x, monitor.y],
        x,
        y,
        home: crate::home_for(&window, at).is_ok_and(|home| geometry::same_spot(home, at)),
    })
}

/// Tell the settings page where the gauge is now, if that changed, and return
/// it; nothing before the gauge's first sizing.
pub fn tell(app: &AppHandle) -> Option<Value> {
    let spots = app.state::<Spots>();
    let (told, news) = spots.number(now(app)?);
    if news {
        spots.pages.publish(told.clone());
    }
    Some(told)
}

/// [`tell`] from another thread, after what it has already asked of the window.
pub fn tell_soon(app: &AppHandle) {
    let on = app.clone();
    if let Err(e) = app.run_on_main_thread(move || {
        tell(&on);
    }) {
        log::debug!(event = "klepsydra.meter.spot_not_told"; "the meter's place was not told: {e}");
    }
}

/// The settings page follows the gauge's place and size, starting with now.
#[tauri::command]
pub fn meter_spot_subscribe(
    app: AppHandle,
    window: tauri::WebviewWindow,
    on_message: Channel<Value>,
) {
    tell(&app);
    app.state::<Spots>()
        .pages
        .subscribe(window.label(), crate::fleet::Webview(on_message));
}

/// The gauge's place and size, read afresh: its screen may have changed under it.
#[tauri::command]
pub fn meter_spot(app: AppHandle) -> Option<Value> {
    tell(&app)
}

/// The gauge's window, or why nothing can be asked of it.
fn shown(app: &AppHandle) -> Result<tauri::WebviewWindow, String> {
    if !crate::meter::shown() {
        return Err("the meter is hidden.".into());
    }
    app.get_webview_window("main")
        .ok_or_else(|| "the meter has no window.".into())
}

/// Move the gauge to these shares of its free travel; an axis not given stays.
/// It takes no focus. `on` is the monitor's start, when an Undo brings the gauge
/// back to the one it was reset from; without it, or with that one gone, it
/// stays on its own. Returns where it is then.
#[tauri::command]
pub fn move_meter(
    app: AppHandle,
    x: Option<f64>,
    y: Option<f64>,
    on: Option<[i32; 2]>,
) -> Result<Option<Value>, String> {
    let window = shown(&app)?;
    let from = crate::current(&window).ok_or("its place could not be read.")?;
    let monitor = window
        .current_monitor()
        .map_err(|e| e.to_string())?
        .ok_or("it is on no screen.")?;
    let here = crate::display_of(&monitor);
    let there = on
        .and_then(|[x, y]| {
            let mut all = crate::displays(&window).into_iter();
            all.find(|d| (d.bounds.x, d.bounds.y) == (x, y))
        })
        .unwrap_or_else(|| here.clone());
    // Windows sizes it for a monitor of another scale as it lands there, so its
    // place is worked out at that size and it is moved at this one (`reset_position`).
    let sized = |v: i32| (f64::from(v) * there.scale / here.scale).round() as i32;
    let landed = Rect {
        w: sized(from.w),
        h: sized(from.h),
        ..from
    };
    let to = geometry::at_shares(landed, there.bounds, x, y);
    crate::place(
        &window,
        from,
        Rect {
            x: to.x,
            y: to.y,
            ..from
        },
    )?;
    Ok(tell(&app))
}

/// Settings' Reset of the gauge's place: home, as the tray's reset does.
#[tauri::command]
pub fn reset_meter_spot(app: AppHandle) -> Result<Option<Value>, String> {
    crate::reset_position(shown(&app)?)?;
    Ok(tell(&app))
}

/// The gauge's page hears each size asked for on the slider.
#[tauri::command]
pub fn meter_level_subscribe(app: AppHandle, on_message: Channel<Value>) {
    *lock(&app.state::<Spots>().gauge) = Some(on_message);
}

/// Ask the gauge's page to wear `level`, if it is still in `layout`: each
/// layout keeps its own. The page sizes the window, saves the level, and the
/// settings page is told once it has.
#[tauri::command]
pub fn set_meter_level(app: AppHandle, level: i64, layout: String) -> Result<(), String> {
    shown(&app)?;
    let spots = app.state::<Spots>();
    let gauge = lock(&spots.gauge);
    let page = gauge.as_ref().ok_or("the meter is still starting.")?;
    page.send(json!({ "level": level, "layout": layout }))
        .map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn spot(x: f64) -> Spot {
        Spot {
            level: 0,
            layout: "full".into(),
            size: [420, 58],
            screen: [1920, 1080],
            on: [0, 0],
            x: Some(x),
            y: None,
            home: false,
        }
    }

    #[test]
    fn each_change_has_a_later_number_and_the_same_spot_is_no_news() {
        let spots = Spots::default();
        let (first, news) = spots.number(spot(0.5));
        assert!(news);
        assert_eq!(
            first,
            json!({ "n": 1, "level": 0, "layout": "full", "size": [420, 58],
                "screen": [1920, 1080], "on": [0, 0], "x": 0.5, "y": null, "home": false })
        );
        assert_eq!(spots.number(spot(0.5)), (first, false));
        let (next, news) = spots.number(spot(0.6));
        assert!(news && next["n"] == 2);
    }

    #[test]
    fn home_is_read_once_until_it_is_saved_again() {
        let spots = Spots::default();
        let mut reads = 0;
        for _ in 0..3 {
            spots.home(|| {
                reads += 1;
                None
            });
        }
        assert_eq!(reads, 1, "no home saved is an answer too");
        spots.home_moved();
        spots.home(|| {
            reads += 1;
            None
        });
        assert_eq!(reads, 2);
    }
}
