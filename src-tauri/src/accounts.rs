//! Which accounts the meter shows: Settings' Accounts switches and the meter's
//! own right-click menu, kept in prefs.json and sent to both windows, so a
//! switch applies at once. Display only (klepsydra_fleet::hidden).

use std::sync::atomic::{AtomicBool, Ordering};

use klepsydra_fleet::hidden;
use klepsydra_fleet::hub::Hub;
use klepsydra_fleet::usage::account_name;
use serde_json::Value;
use tauri::ipc::Channel;
use tauri::menu::{Menu, MenuItem};
use tauri::{AppHandle, Manager};

/// Who follows the hidden accounts: the gauge and the wall, each sent the list
/// when it subscribes and again after each change.
#[derive(Default)]
pub struct Hidden(Hub<crate::fleet::Webview>);

/// The ids prefs.json holds; none when it cannot be read.
fn saved(app: &AppHandle) -> Vec<String> {
    hidden::of(crate::read_prefs(app).as_ref())
}

/// The ids hidden now: the list last sent to the windows, so the phone wall
/// hides what the meter does while prefs.json cannot be read.
pub fn now(app: &AppHandle) -> Vec<String> {
    app.state::<Hidden>()
        .0
        .with_latest(|list| hidden::ids(Some(list)))
        .unwrap_or_else(|| saved(app))
}

/// Send the list now saved to every window. Run at start and after a save that
/// was kept: after one that was not, prefs.json may not be readable at all.
pub fn publish(app: &AppHandle) {
    app.state::<Hidden>().0.publish(Value::from(saved(app)));
}

/// A window follows the hidden accounts from now on, starting with the list.
#[tauri::command]
pub fn hidden_accounts_subscribe(
    window: tauri::WebviewWindow,
    hidden: tauri::State<'_, Hidden>,
    on_message: Channel<Value>,
) {
    hidden
        .0
        .subscribe(window.label(), crate::fleet::Webview(on_message));
}

/// Show `account` on the meter or hide it, and apply that everywhere; an error,
/// with nothing changed, when prefs.json did not take it.
#[tauri::command]
pub fn set_account_shown(app: AppHandle, account: String, on: bool) -> Result<(), String> {
    if !account_name(&account) {
        return Err("that is no account the meter knows.".into());
    }
    if !crate::change_pref(&app, hidden::KEY, |now| hidden::with(now, &account, on)) {
        return Err(
            "prefs.json could not be saved, so the meter shows the accounts it did.".into(),
        );
    }
    publish(&app);
    Ok(())
}

/// The menu's ids. A hidden account's id follows the first.
const HIDE: &str = "hide_account:";
const CHOOSE: &str = "choose_accounts";

/// Whether the right-click menu is open. The gauge puts itself above every
/// other window twice a second, which would cover its own menu.
static OPEN: AtomicBool = AtomicBool::new(false);

pub fn menu_open() -> bool {
    OPEN.load(Ordering::Relaxed)
}

/// "Hide Google AI Pro". A lone & would underline the letter after it.
fn hide_label(name: &str) -> String {
    let name: String = name.chars().filter(|c| !c.is_control()).take(60).collect();
    format!("Hide {}", name.replace('&', "&&"))
}

/// A right-click on `account`'s part of the meter: a menu at the pointer that
/// hides it. Off the main thread, which runs the menu until it closes.
#[tauri::command]
pub async fn account_menu(
    window: tauri::WebviewWindow,
    account: String,
    name: String,
) -> Result<(), String> {
    if !account_name(&account) || OPEN.swap(true, Ordering::Relaxed) {
        return Ok(());
    }
    let done = tauri::async_runtime::spawn_blocking(move || {
        let app = window.app_handle();
        let id = format!("{HIDE}{account}");
        let hide = MenuItem::with_id(app, id, hide_label(&name), true, None::<&str>)?;
        let choose = MenuItem::with_id(app, CHOOSE, "Choose accounts...", true, None::<&str>)?;
        window.popup_menu(&Menu::with_items(app, &[&hide, &choose])?)
    })
    .await;
    OPEN.store(false, Ordering::Relaxed);
    match done {
        Ok(Ok(())) => Ok(()),
        Ok(Err(e)) => Err(format!("the menu did not open: {e}")),
        Err(e) => Err(format!("the menu did not open: {e}")),
    }
}

/// What a click in the menu does.
#[derive(Debug, PartialEq)]
enum Pick<'a> {
    Hide(&'a str),
    Choose,
}

fn pick(id: &str) -> Option<Pick<'_>> {
    match id.strip_prefix(HIDE) {
        Some(account) => Some(Pick::Hide(account)),
        None => (id == CHOOSE).then_some(Pick::Choose),
    }
}

/// A click in any of the app's menus: act on the ones this menu holds. Every
/// menu's clicks arrive at one handler (tray.rs), so the rest are let be.
pub fn on_menu(app: &AppHandle, id: &str) {
    match pick(id) {
        Some(Pick::Hide(account)) => {
            if let Err(e) = set_account_shown(app.clone(), account.into(), false) {
                log::error!(event = "klepsydra.meter.account_hide_failed"; "meter: the account was not hidden: {e}");
            }
        }
        Some(Pick::Choose) => crate::tray::open(app, crate::fleet::Page::Accounts),
        None => {}
    }
}

/// The stub a meter with every account hidden leaves: open Settings where the
/// accounts are chosen.
#[tauri::command]
pub fn choose_accounts(app: AppHandle) {
    crate::tray::open(&app, crate::fleet::Page::Accounts);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_menu_click_hides_the_account_it_names_and_leaves_other_menus_alone() {
        assert_eq!(
            pick("hide_account:agy-primary"),
            Some(Pick::Hide("agy-primary"))
        );
        assert_eq!(pick("choose_accounts"), Some(Pick::Choose));
        for tray in [
            "hide_meter",
            "show_meter",
            "settings",
            "quit",
            "hide_account",
        ] {
            assert_eq!(pick(tray), None, "{tray}");
        }
    }

    #[test]
    fn the_menu_names_the_account_as_the_meter_does() {
        assert_eq!(hide_label("Google AI Pro"), "Hide Google AI Pro");
        assert_eq!(hide_label("Claude · R&D"), "Hide Claude · R&&D");
        assert_eq!(hide_label("a\nb\t"), "Hide ab");
        assert_eq!(hide_label(&"x".repeat(200)).len(), "Hide ".len() + 60);
    }
}
