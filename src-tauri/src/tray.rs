//! The tray menu: show or hide the wall and the meter, open Settings, repair
//! the meter, quit. It holds no setting: each lives on the settings page.
//! The first two items name what a click does now, so the menu is built
//! again whenever either window shows or hides.

use std::sync::Mutex;

use tauri::menu::{IsMenuItem, Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Manager, Runtime};

/// Which of the app's two windows show now.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Showing {
    pub wall: bool,
    pub meter: bool,
}

fn showing() -> Showing {
    Showing {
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
        Sub(
            "Troubleshooting",
            vec![
                // Both act on the meter where it stands, so it must be there to see.
                Item("reset", "Reset the meter's position", now.meter),
                Item("home", "Set the meter's home here", now.meter),
                Line,
                Item("logs", "Open logs folder", true),
            ],
        ),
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
    let now = showing();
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
        let now = showing();
        let Ok(mut made) = MENU_FOR.lock() else {
            return;
        };
        if *made == Some(now) {
            return;
        }
        match menu(&handle, now).and_then(|m| tray.set_menu(Some(m))) {
            Ok(()) => *made = Some(now),
            Err(e) => log::error!("tray: the menu could not be built again: {e}"),
        }
    });
}

fn on_menu(app: &AppHandle, id: &str) {
    match id {
        "show_wall" => open(app, false),
        "hide_wall" => crate::fleet::hide_wall(app),
        "show_meter" => drop(crate::meter::set(app, true)),
        "hide_meter" => drop(crate::meter::set(app, false)),
        "settings" => open(app, true),
        "reset" => {
            if let Some(w) = app.get_webview_window("main") {
                if let Err(e) = crate::reset_position(w.clone()) {
                    log::error!("tray: the meter was not moved: {e}");
                }
                crate::raise_above_taskbar(&w);
            }
        }
        "home" => {
            if let Some(w) = app.get_webview_window("main") {
                crate::set_home(&w);
            }
        }
        // Off the main thread: the system's opener is waited for, on Linux for up to 15 s.
        "logs" => {
            let app = app.clone();
            drop(tauri::async_runtime::spawn_blocking(move || {
                if let Err(e) = crate::logging::open_folder(&app) {
                    log::error!("tray: the logs folder did not open: {e}");
                }
            }));
        }
        "quit" => app.exit(0),
        _ => {}
    }
}

/// Open the wall on its cards, or on its settings page. From an async task:
/// a window made on the main thread's event deadlocks on Windows.
pub fn open(app: &AppHandle, settings: bool) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let opened = if settings {
            crate::fleet::open_settings(app).await
        } else {
            crate::fleet::open_wall(app, String::new()).await
        };
        if let Err(e) = opened {
            log::error!(settings = settings; "tray: the wall did not open: {e}");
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

    #[test]
    fn the_first_items_name_what_a_click_does_now() {
        let rest = ["Settings...", "Troubleshooting", "Quit"];
        for (wall, meter, first) in [
            (true, true, ["Hide the wall", "Hide the meter"]),
            (true, false, ["Hide the wall", "Show the meter"]),
            (false, true, ["Show the wall", "Hide the meter"]),
            (false, false, ["Show the wall", "Show the meter"]),
        ] {
            let got = labels(Showing { wall, meter });
            assert_eq!(got[..2], first);
            assert_eq!(got[2..], rest);
        }
    }

    #[test]
    fn a_hidden_meter_is_neither_moved_nor_given_a_home() {
        for meter in [true, false] {
            let all = entries(Showing { wall: true, meter });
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
}
