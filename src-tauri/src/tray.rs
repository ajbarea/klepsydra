//! The tray menu: show or hide the wall and the meter, open Settings, repair
//! the app, quit. It holds no setting: each lives on the settings page.
//! The first two items name what a click does now, so the menu is built
//! again whenever either window shows or hides. GPU rendering is the one
//! switch here: it repairs a black or garbled window, where a page may not show.

use std::sync::Mutex;

use tauri::menu::{IsMenuItem, Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Manager, Runtime};

use crate::fleet::Page;

/// What the menu's labels depend on: which of the app's two windows show now,
/// and whether GPU rendering is on (`None` where the app cannot switch it).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Showing {
    pub wall: bool,
    pub meter: bool,
    pub gpu: Option<bool>,
}

fn showing(app: &AppHandle) -> Showing {
    Showing {
        gpu: crate::early::gpu(app),
        wall: crate::fleet::wall_shown(),
        meter: crate::meter::shown(),
    }
}

/// One line of the menu.
#[derive(Debug, PartialEq, Eq)]
enum Entry {
    /// An item's id, its label, and whether it can be clicked.
    Item(&'static str, &'static str, bool),
    Line,
    Sub(&'static str, Vec<Entry>),
}

/// The menu for `now`. Each item's id names what it does, never "toggle", so
/// a click on a menu left open does what its label says.
fn entries(now: Showing) -> Vec<Entry> {
    use Entry::{Item, Line, Sub};
    let mut repairs = vec![
        // Both act on the meter where it stands, so it must be there to see.
        Item("reset", "Reset the meter's position", now.meter),
        Item("home", "Set the meter's home here", now.meter),
        Line,
        Item("reload", "Reload", true),
    ];
    if let Some(on) = now.gpu {
        // The label names the state now: "off" is offered only while it is on.
        repairs.push(if on {
            Item("gpu_off", "Turn GPU rendering off and restart", true)
        } else {
            Item("gpu_on", "Turn GPU rendering on and restart", true)
        });
    }
    repairs.extend([
        Item("logs", "Open logs folder", true),
        Line,
        Item("reset_app", "Reset app settings and restart...", true),
    ]);
    vec![
        if now.wall {
            Item("hide_wall", "Hide the wall", true)
        } else {
            Item("show_wall", "Show the wall", true)
        },
        if now.meter {
            Item("hide_meter", "Hide the meter", true)
        } else {
            Item("show_meter", "Show the meter", true)
        },
        Item("settings", "Settings...", true),
        Sub("Troubleshooting", repairs),
        Line,
        Item("quit", "Quit", true),
    ]
}

fn built<R: Runtime, M: Manager<R>>(
    app: &M,
    entries: &[Entry],
) -> tauri::Result<Vec<Box<dyn IsMenuItem<R>>>> {
    entries
        .iter()
        .map(|e| {
            Ok(match e {
                Entry::Item(id, label, on) => {
                    Box::new(MenuItem::with_id(app, *id, *label, *on, None::<&str>)?)
                        as Box<dyn IsMenuItem<R>>
                }
                Entry::Line => Box::new(PredefinedMenuItem::separator(app)?),
                Entry::Sub(label, inside) => {
                    let items = built(app, inside)?;
                    Box::new(Submenu::with_items(app, *label, true, &refs(&items))?)
                }
            })
        })
        .collect()
}

fn refs<R: Runtime>(items: &[Box<dyn IsMenuItem<R>>]) -> Vec<&dyn IsMenuItem<R>> {
    items.iter().map(AsRef::as_ref).collect()
}

fn menu<R: Runtime, M: Manager<R>>(app: &M, now: Showing) -> tauri::Result<Menu<R>> {
    Menu::with_items(app, &refs(&built(app, &entries(now))?))
}

/// What the menu now on the icon was built for.
static MENU_FOR: Mutex<Option<Showing>> = Mutex::new(None);

/// Put the icon in the tray.
pub fn build(app: &AppHandle) -> tauri::Result<()> {
    let now = showing(app);
    TrayIconBuilder::with_id("main")
        .icon(app.default_window_icon().expect("bundled icon").clone())
        .tooltip("klepsydra")
        .menu(&menu(app, now)?)
        .show_menu_on_left_click(true)
        .on_menu_event(|app, event| on_menu(app, event.id.as_ref()))
        .build(app)?;
    if let Ok(mut made) = MENU_FOR.lock() {
        *made = Some(now);
    }
    Ok(())
}

/// Build the menu again if a window showed or hid since. Always on the main
/// thread, one after another, so the last one sees the last change.
pub fn refresh(app: &AppHandle) {
    let handle = app.clone();
    let _ = app.run_on_main_thread(move || {
        let Some(tray) = handle.tray_by_id("main") else {
            return; // the setup builds it with the state it finds
        };
        let now = showing(&handle);
        let Ok(mut made) = MENU_FOR.lock() else {
            return;
        };
        if *made == Some(now) {
            return;
        }
        match menu(&handle, now).and_then(|m| tray.set_menu(Some(m))) {
            Ok(()) => *made = Some(now),
            Err(e) => log::error!(event = "klepsydra.tray.menu_failed"; "tray: the menu could not be built again: {e}"),
        }
    });
}

/// What a click does. `Ask` only opens the question; the reset is its answer.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Action {
    Wall(bool),
    Meter(bool),
    Settings,
    ResetPosition,
    SetHome,
    Reload,
    Gpu(bool),
    Logs,
    AskReset,
    ResetApp,
    Quit,
}

fn action(id: &str) -> Option<Action> {
    Some(match id {
        "show_wall" => Action::Wall(true),
        "hide_wall" => Action::Wall(false),
        "show_meter" => Action::Meter(true),
        "hide_meter" => Action::Meter(false),
        "settings" => Action::Settings,
        "reset" => Action::ResetPosition,
        "home" => Action::SetHome,
        "reload" => Action::Reload,
        "gpu_on" => Action::Gpu(true),
        "gpu_off" => Action::Gpu(false),
        "logs" => Action::Logs,
        "reset_app" => Action::AskReset,
        "quit" => Action::Quit,
        _ => return None,
    })
}

/// What the question's answer does.
fn answered(yes: bool) -> Option<Action> {
    yes.then_some(Action::ResetApp)
}

fn on_menu(app: &AppHandle, id: &str) {
    if let Some(what) = action(id) {
        act(app, what);
    }
    crate::accounts::on_menu(app, id);
}

fn act(app: &AppHandle, what: Action) {
    match what {
        Action::Wall(true) => open(app, Page::Cards),
        Action::Wall(false) => crate::fleet::hide_wall(app),
        Action::Meter(on) => drop(crate::meter::set(app, on)),
        Action::Settings => open(app, Page::Settings),
        Action::ResetPosition => {
            if let Some(w) = app.get_webview_window("main") {
                if let Err(e) = crate::reset_position(w.clone()) {
                    log::error!(event = "klepsydra.tray.meter_move_failed"; "tray: the meter was not moved: {e}");
                }
                crate::raise_above_taskbar(&w);
            }
        }
        Action::SetHome => {
            if let Some(w) = app.get_webview_window("main") {
                crate::set_home(&w);
            }
        }
        // Off the main thread: the system's opener is waited for, on Linux for up to 15 s.
        Action::Logs => {
            let app = app.clone();
            drop(tauri::async_runtime::spawn_blocking(move || {
                if let Err(e) = crate::logging::open_folder(&app) {
                    log::error!(event = "klepsydra.tray.logs_open_failed"; "tray: the logs folder did not open: {e}");
                }
            }));
        }
        Action::Reload => reload(app),
        Action::Gpu(on) => crate::early::set_gpu(app, on),
        Action::AskReset => ask_reset(app),
        Action::ResetApp => crate::early::reset_and_restart(app),
        Action::Quit => app.exit(0),
    }
}

/// Open the wall on `page`. From an async task: a window made on the main
/// thread's event deadlocks on Windows.
pub fn open(app: &AppHandle, page: Page) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        if let Err(e) = crate::fleet::open_page(app, page).await {
            log::error!(event = "klepsydra.tray.wall_open_failed", page:? = page; "tray: the wall did not open: {e}");
        }
    });
}

/// Load both windows' pages again. Settings stay: the pages ask for them anew.
fn reload(app: &AppHandle) {
    for (label, window) in app.webview_windows() {
        match window.reload() {
            Ok(()) => {
                log::info!(event = "klepsydra.tray.reloaded", window = label.as_str(); "tray: reloaded")
            }
            Err(e) => {
                log::error!(event = "klepsydra.tray.reload_failed", window = label.as_str(); "tray: not reloaded: {e}")
            }
        }
    }
}

const RESET_TITLE: &str = "Reset app settings?";
const RESET_SAYS: &str = "This puts every choice on the Settings page, the meter's home and the places of the windows back to their defaults, then restarts. The two files you chose stay.\n\nYour sessions, records and queue are not touched.";

/// Ask, and only then reset.
fn ask_reset(app: &AppHandle) {
    use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
    let handle = app.clone();
    app.dialog()
        .message(RESET_SAYS)
        .title(RESET_TITLE)
        .kind(MessageDialogKind::Warning)
        .buttons(MessageDialogButtons::OkCancelCustom(
            "Reset and restart".into(),
            "Cancel".into(),
        ))
        .show(move |yes| {
            if let Some(what) = answered(yes) {
                act(&handle, what);
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    fn labels(now: Showing) -> Vec<&'static str> {
        entries(now)
            .iter()
            .filter_map(|e| match e {
                Entry::Item(_, label, _) => Some(*label),
                Entry::Sub(label, _) => Some(*label),
                Entry::Line => None,
            })
            .collect()
    }

    /// Every item's id in `entries`, submenus' too.
    fn ids(entries: &[Entry]) -> Vec<&'static str> {
        entries
            .iter()
            .flat_map(|e| match e {
                Entry::Item(id, ..) => vec![*id],
                Entry::Sub(_, inside) => ids(inside),
                Entry::Line => vec![],
            })
            .collect()
    }

    #[test]
    fn each_item_does_what_it_says() {
        let menu = |on| {
            ids(&entries(Showing {
                wall: on,
                meter: on,
                gpu: Some(on),
            }))
        };
        let does = |on| -> Vec<_> { menu(on).into_iter().map(|id| action(id).unwrap()).collect() };
        use Action::*;
        for on in [true, false] {
            let want = [
                Wall(!on),
                Meter(!on),
                Settings,
                ResetPosition,
                SetHome,
                Reload,
                Gpu(!on),
                Logs,
                AskReset,
                Quit,
            ];
            assert_eq!(does(on), want, "shown: {on}");
        }
        assert_eq!(action("nothing"), None);
    }

    #[test]
    fn nothing_is_reset_before_the_question_is_answered_yes() {
        assert_eq!(answered(true), Some(Action::ResetApp));
        assert_eq!(answered(false), None);
        for wall in [true, false] {
            for id in ids(&entries(Showing {
                wall,
                meter: true,
                gpu: None,
            })) {
                assert_ne!(action(id), Some(Action::ResetApp), "{id} asks first");
            }
        }
    }

    #[test]
    fn the_first_items_name_what_a_click_does_now() {
        let rest = ["Settings...", "Troubleshooting", "Quit"];
        for (wall, meter, first) in [
            (true, true, ["Hide the wall", "Hide the meter"]),
            (true, false, ["Hide the wall", "Show the meter"]),
            (false, true, ["Show the wall", "Hide the meter"]),
            (false, false, ["Show the wall", "Show the meter"]),
        ] {
            let got = labels(Showing {
                wall,
                meter,
                gpu: Some(true),
            });
            assert_eq!(got[..2], first);
            assert_eq!(got[2..], rest);
        }
    }

    #[test]
    fn a_hidden_meter_is_neither_moved_nor_given_a_home() {
        for meter in [true, false] {
            let all = entries(Showing {
                wall: true,
                meter,
                gpu: None,
            });
            let Some(Entry::Sub(_, inside)) = all.iter().find(|e| matches!(e, Entry::Sub(..)))
            else {
                panic!("no Troubleshooting menu");
            };
            for id in ["reset", "home"] {
                assert!(
                    inside
                        .iter()
                        .any(|e| matches!(e, Entry::Item(i, _, on) if *i == id && *on == meter)),
                    "{id} with the meter shown: {meter}"
                );
            }
        }
    }

    /// Troubleshooting's ids, for GPU rendering `gpu`.
    fn repairs(gpu: Option<bool>) -> Vec<&'static str> {
        let all = entries(Showing {
            wall: true,
            meter: true,
            gpu,
        });
        let inside = all.into_iter().find_map(|e| match e {
            Entry::Sub(_, inside) => Some(inside),
            _ => None,
        });
        inside
            .expect("a Troubleshooting menu")
            .iter()
            .filter_map(|e| match e {
                Entry::Item(id, ..) => Some(*id),
                _ => None,
            })
            .collect()
    }

    #[test]
    fn troubleshooting_offers_the_gpu_switch_the_app_is_not_on() {
        let with = |gpu: &'static str| vec!["reset", "home", "reload", gpu, "logs", "reset_app"];
        assert_eq!(repairs(Some(true)), with("gpu_off"));
        assert_eq!(repairs(Some(false)), with("gpu_on"));
        assert_eq!(
            repairs(None),
            ["reset", "home", "reload", "logs", "reset_app"]
        );
    }
}
