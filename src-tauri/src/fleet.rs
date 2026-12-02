//! The fleet strip's Tauri side: runs the reader on its own thread, hands each
//! new snapshot to every webview that subscribed, and opens the card wall.

use std::path::{Path, PathBuf};
use std::time::Duration;
#[cfg(windows)]
use std::time::Instant;

#[cfg(windows)]
use klepsydra_fleet::cue::Cues;
use klepsydra_fleet::hub::{Hub, Sink};
use klepsydra_fleet::ledger::{Ledger, Receiver, Shared, TodayView};
use klepsydra_fleet::needs;
use klepsydra_fleet::queue;
use klepsydra_fleet::receiver;
use klepsydra_fleet::scan::Problem;
use klepsydra_fleet::watch::{unix_now, Reader, POLL};
use serde_json::Value;
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindowBuilder};

/// The card wall's window label.
// The window guard reads the builder's label as a literal, so it repeats this.
pub const WALL: &str = "wall";

/// A webview's end of the fleet.
pub struct Webview(pub Channel<Value>);

impl Sink for Webview {
    fn send(&self, message: Value) -> bool {
        self.0.send(message).is_ok()
    }
}

/// The fleet strip's rectangle in CSS pixels from the gauge window's top-left,
/// as the grip's is; None while it is hidden. The pointer watcher makes the
/// window interactive over it too.
#[derive(Default)]
pub struct Strip(pub std::sync::Mutex<Option<[f64; 4]>>);

/// Who follows the fleet, managed as app state.
pub type Fleet = Hub<Webview>;

/// Who follows the queue file, managed as app state: a type of its own, since
/// Tauri keys state by type.
#[derive(Default)]
pub struct QueueFeed(pub Hub<Webview>);

/// Who follows the Needs you file, managed as app state.
#[derive(Default)]
pub struct NeedsFeed(pub Hub<Webview>);

/// Who follows the CI watch's view (`ci.json`), managed as app state.
#[derive(Default)]
pub struct CiFeed(pub Hub<Webview>);

/// A window follows the CI watch from now on, starting with its latest view.
#[tauri::command]
pub fn ci_subscribe(
    window: tauri::WebviewWindow,
    feed: tauri::State<'_, CiFeed>,
    on_message: Channel<Value>,
) {
    feed.0.subscribe(window.label(), Webview(on_message));
}

/// Follow a report file in the data folder for as long as the app runs,
/// handing each change of its view to `send`.
fn follow_report(
    app: &AppHandle,
    dir: Option<PathBuf>,
    mut follower: klepsydra_fleet::ci::Follower,
    send: fn(&AppHandle, &Value),
) {
    let Some(dir) = dir else {
        return;
    };
    let app = app.clone();
    std::thread::spawn(move || loop {
        if let Some(view) = follower.step(&dir, unix_now()) {
            send(&app, &view);
        }
        std::thread::sleep(REPORT_POLL);
    });
}

/// How often a report file is looked at: the CI watch writes `ci.json` every
/// 2 minutes, the doctor timer `fleet-health.json` every 5.
const REPORT_POLL: Duration = Duration::from_secs(5);

/// Follow the CI watch's `ci.json`, sending each change to the wall and the phone.
pub fn start_ci(app: &AppHandle, dir: Option<PathBuf>) {
    let follower = klepsydra_fleet::ci::Follower::default();
    follow_report(app, dir, follower, |app, view| {
        // The hub first: a phone server starting now begins from its latest.
        app.state::<CiFeed>().0.publish(view.clone());
        crate::phone::set_ci(app, view);
    });
}

/// Who follows the fleet's health (`fleet-health.json`), managed as app state.
#[derive(Default)]
pub struct HealthFeed(pub Hub<Webview>);

/// A window follows the fleet's health from now on, starting with its latest view.
#[tauri::command]
pub fn health_subscribe(
    window: tauri::WebviewWindow,
    feed: tauri::State<'_, HealthFeed>,
    on_message: Channel<Value>,
) {
    feed.0.subscribe(window.label(), Webview(on_message));
}

/// Follow the doctor timer's `fleet-health.json`, sending each change to the wall and the phone.
pub fn start_health(app: &AppHandle, dir: Option<PathBuf>) {
    use klepsydra_fleet::health;
    let follower = klepsydra_fleet::ci::Follower::of(health::FILE, health::view);
    follow_report(app, dir, follower, |app, view| {
        app.state::<HealthFeed>().0.publish(view.clone());
        crate::phone::set_health(app, view);
    });
}

/// Who follows the fleet's day (the `history/` day logs), managed as app state.
#[derive(Default)]
pub struct DayFeed(pub Hub<Webview>);

/// A window follows the fleet's day from now on, starting with its latest view.
#[tauri::command]
pub fn day_subscribe(
    window: tauri::WebviewWindow,
    feed: tauri::State<'_, DayFeed>,
    on_message: Channel<Value>,
) {
    feed.0.subscribe(window.label(), Webview(on_message));
}

/// Follow the day logs for as long as the app runs, sending each change of the
/// day to the wall and the phone. A step reads only the lines added since.
pub fn start_day(app: &AppHandle, dir: Option<PathBuf>) {
    let Some(dir) = dir else {
        return;
    };
    let app = app.clone();
    std::thread::spawn(move || {
        let mut follower = klepsydra_fleet::history::Follower::default();
        loop {
            if let Some(view) = follower.step(&dir, unix_now()) {
                app.state::<DayFeed>().0.publish(view.clone());
                crate::phone::set_day(&app, &view);
            }
            std::thread::sleep(REPORT_POLL);
        }
    });
}

/// A webview asks for snapshots: the latest at once, then each new one.
#[tauri::command]
pub fn fleet_subscribe(
    window: tauri::WebviewWindow,
    fleet: tauri::State<'_, Fleet>,
    on_message: Channel<Value>,
) {
    fleet.subscribe(window.label(), Webview(on_message));
}

/// A webview asks for the queue file: the latest read at once, then each change.
#[tauri::command]
pub fn queue_subscribe(
    window: tauri::WebviewWindow,
    feed: tauri::State<'_, QueueFeed>,
    on_message: Channel<Value>,
) {
    feed.0.subscribe(window.label(), Webview(on_message));
}

/// A webview asks for the Needs you file: the latest read at once, then each change.
#[tauri::command]
pub fn needs_subscribe(
    window: tauri::WebviewWindow,
    feed: tauri::State<'_, NeedsFeed>,
    on_message: Channel<Value>,
) {
    feed.0.subscribe(window.label(), Webview(on_message));
}

/// The queue file's path: the `queue_path` pref, else the Desktop known
/// folder's `claude-queue.md`; a prefs.json that will not read is an error,
/// not the default. Read again on every step, so an edited pref takes effect
/// within a poll.
fn queue_path(app: &AppHandle) -> Result<PathBuf, String> {
    let pref = queue::pref(crate::prefs_path(app).as_deref())?;
    queue::resolve(pref.as_ref(), app.path().desktop_dir().ok())
}

/// The queue file, who keeps it and their voice: `queue.json`'s in the data
/// folder, else the pref's or the Desktop's, kept by no one.
fn queue_source(app: &AppHandle) -> (Result<PathBuf, String>, Option<String>, Option<String>) {
    match queue::kept(crate::klepsydra_dir(app).as_deref()) {
        Some(kept) => (kept.path, kept.by, kept.voice),
        None => (queue_path(app), None, None),
    }
}

/// The Needs you file, who keeps it and their voice: `needs.json`'s in the
/// data folder, else `needs-you.md` beside the queue file, kept by no one;
/// never the queue file itself.
fn needs_source(app: &AppHandle) -> (Result<PathBuf, String>, Option<String>, Option<String>) {
    let queue = queue_source(app).0;
    let (path, by, voice) =
        match queue::kept_in(crate::klepsydra_dir(app).as_deref(), queue::List::Needs) {
            Some(kept) => (kept.path, kept.by, kept.voice),
            None => (queue::needs_beside(&queue), None, None),
        };
    (queue::not_the_queue(path, &queue), by, voice)
}

/// The tray's "Choose queue file...": the file picked goes to `queue.json`,
/// kept by no session, starting in the current file's folder.
pub fn choose_queue(app: &AppHandle) {
    choose_list(app, queue::List::Queue);
}

/// The tray's "Choose Needs you file...": the same, to `needs.json`.
pub fn choose_needs(app: &AppHandle) {
    choose_list(app, queue::List::Needs);
}

fn choose_list(app: &AppHandle, list: queue::List) {
    use tauri_plugin_dialog::DialogExt;
    let Some(dir) = crate::klepsydra_dir(app) else {
        return;
    };
    let mut pick = app
        .dialog()
        .file()
        .set_title(match list {
            queue::List::Queue => "Choose the queue file",
            queue::List::Needs => "Choose the Needs you file",
        })
        .add_filter("Markdown", &["md", "markdown"]);
    let source = match list {
        queue::List::Queue => queue_source(app),
        queue::List::Needs => needs_source(app),
    };
    if let Some(folder) = source.0.ok().and_then(|p| Some(p.parent()?.to_path_buf())) {
        pick = pick.set_directory(folder);
    }
    pick.pick_file(move |file| {
        if let Some(path) = file.and_then(|f| f.into_path().ok()) {
            if let Err(e) = queue::keep_in(&dir, &path, None, list) {
                // The user's own file, by name only: it may sit under their home.
                let name = path
                    .file_name()
                    .map_or_else(Default::default, |n| n.to_string_lossy());
                log::error!(
                    "the list file choice {name} was not saved to {}: {e}",
                    list.keeper()
                );
            }
        }
    });
}

/// Follow the queue file and the Needs you file for as long as the app runs,
/// one thread and one watcher each, sending each change.
pub fn start_queue(app: &AppHandle) {
    follow_list(app, queue::List::Queue);
    follow_list(app, queue::List::Needs);
}

fn follow_list(app: &AppHandle, list: queue::List) {
    let app = app.clone();
    std::thread::spawn(move || {
        let mut follower = queue::Follower::new(list);
        let mut wait = Duration::ZERO;
        loop {
            let (path, by, voice) = match list {
                queue::List::Queue => queue_source(&app),
                queue::List::Needs => needs_source(&app),
            };
            follower.keep(by, voice);
            if let Some(view) = follower.step(&path, wait) {
                if let Ok(v) = serde_json::to_value(view) {
                    match list {
                        queue::List::Queue => app.state::<QueueFeed>().0.publish(v),
                        queue::List::Needs => app.state::<NeedsFeed>().0.publish(v),
                    }
                }
            }
            wait = POLL;
        }
    });
}

/// Remove an ended or silent session's card. A session still running brings
/// its file back at its next hook event.
#[tauri::command]
pub fn clear_session(app: AppHandle, id: String) -> Result<(), String> {
    use klepsydra_fleet::clear::{check_clearable, remove_session};
    app.state::<Fleet>()
        .with_latest(|v| check_clearable(Some(v), &id))
        .unwrap_or_else(|| check_clearable(None, &id))?;
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    remove_session(&dir.join("fleet"), &id)
}

/// keryx's latest spoken reply for session `id`, as WAV bytes for the card
/// to play. Off the main thread: the read can take a moment on a slow disk.
#[tauri::command]
pub async fn reply_clip(app: AppHandle, id: String) -> Result<tauri::ipc::Response, String> {
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    klepsydra_fleet::reply::read(&dir, &id)
        .map(tauri::ipc::Response::new)
        .ok_or_else(|| "No reply to play.".into())
}

/// The ledger the receiver writes, managed as app state once it is open.
pub struct LedgerState(Shared);

/// Today's ledger for the wall's drawer; given a `session`, its guardrail
/// log is that session's alone.
/// Off the main thread: the receiver holds the lock while it saves.
#[tauri::command]
pub async fn ledger_today(app: AppHandle, session: Option<String>) -> Result<TodayView, String> {
    let shared = app
        .try_state::<LedgerState>()
        .ok_or("klepsydra has no ledger: it has no data folder.")?
        .0
        .clone();
    tauri::async_runtime::spawn_blocking(move || {
        klepsydra_fleet::ledger::lock(&shared).today_view(unix_now(), session.as_deref())
    })
    .await
    .map_err(|e| format!("Could not read the ledger: {e}"))
}

/// A skipped session file, under the data folder the startup line names,
/// with its session id when its name holds one.
fn log_problem(p: &Problem) {
    // "fleet" names the directory itself, not a file inside it.
    let at = if p.file == "fleet" {
        "fleet".to_string()
    } else {
        format!("fleet/{}", p.file)
    };
    match session_of(&p.file) {
        Some(id) => log::warn!(session_id = id; "skipped {at}: {}", p.what),
        None => log::warn!("skipped {at}: {}", p.what),
    }
}

/// The session id a session file's name `<id>.json` holds.
fn session_of(file: &str) -> Option<&str> {
    file.strip_suffix(".json")
        .filter(|id| klepsydra_fleet::session::is_session_id(id))
}

/// How often a receiver that could not bind its port tries again: the port
/// may be held by a program that exits, or by the last run's connections.
const RETRY: Duration = Duration::from_secs(30);

/// Open the ledger in `<dir>/ledger` and start the OTLP receiver. While the
/// port is taken the overlay runs on without telemetry, says so on the
/// snapshot and in the log, and tries again every `RETRY`.
fn start_ledger(dir: &Path) -> Shared {
    let (ledger, problems) = Ledger::open_local(dir.join("ledger"), unix_now());
    for p in &problems {
        log::error!("ledger: {p}");
    }
    let ledger: Shared = std::sync::Arc::new(std::sync::Mutex::new(ledger));
    let shared = ledger.clone();
    std::thread::spawn(move || {
        let mut logged = false;
        loop {
            let (listening, error) = match receiver::spawn(receiver::ADDR, shared.clone()) {
                Ok(_) => (true, None),
                Err(e) => (false, Some(e.to_string())),
            };
            if let Some(e) = &error {
                if !logged {
                    log::warn!(
                        "otel: no receiver on {}, so no token counts until it binds; retrying every {} s: {e}",
                        receiver::ADDR,
                        RETRY.as_secs()
                    );
                    logged = true;
                }
            } else {
                log::info!("otel: receiver listening on {}", receiver::ADDR);
            }
            let mut l = klepsydra_fleet::ledger::lock(&shared);
            l.set_receiver(Receiver {
                addr: receiver::ADDR.to_string(),
                listening,
                error,
            });
            if listening {
                // Whatever the receiver missed while it was down is a gap.
                if let Err(e) = l.note_listening(unix_now()) {
                    log::error!(
                        "ledger: the gap while the receiver was down was not saved in ledger/: {e}"
                    );
                }
                return;
            }
            drop(l);
            std::thread::sleep(RETRY);
        }
    });
    ledger
}

/// Follow `<dir>/fleet` for as long as the app runs. Each skipped file is
/// logged once, and the rest of the fleet still renders.
pub fn start(app: &AppHandle, dir: Option<PathBuf>) {
    let Some(dir) = dir else {
        return;
    };
    let app = app.clone();
    let ledger = start_ledger(&dir);
    app.manage(LedgerState(ledger.clone()));
    let stamp = ledger.clone();
    std::thread::spawn(move || {
        let mut reader = Reader::new(&dir).with_ledger(ledger);
        #[cfg(windows)]
        let mut cues = Cues::new(unix_now());
        let mut wait = Duration::ZERO;
        loop {
            let (snapshot, problems) = reader.step(wait, unix_now);
            for p in &problems {
                log_problem(p);
            }
            if let Some(snapshot) = snapshot {
                // Every snapshot moves the baseline, so turning Ping on never
                // replays what changed while it was off.
                #[cfg(windows)]
                if let Some(c) = cues.next(&snapshot, Instant::now(), unix_now()) {
                    crate::ping::cue(c);
                }
                if let Ok(v) = serde_json::to_value(snapshot) {
                    hand_out(app.state::<Fleet>().inner(), v, |v| {
                        crate::phone::publish(&app, v)
                    });
                }
            }
            wait = POLL;
            // The stamp the next start reads its gap from.
            klepsydra_fleet::ledger::lock(&stamp).stamp_alive(unix_now());
        }
    });
}

/// Hand snapshot `v` to the phone as read, then to the app's windows with
/// `native` (`for_wall`).
fn hand_out<S: Sink>(hub: &Hub<S>, v: Value, phone: impl FnOnce(&Value)) {
    phone(&v);
    hub.publish(for_wall(v));
}

/// Snapshot `v` as the wall reads it: with `native`, so its cards offer a
/// pane action only where launch::target() finds the pane.
fn for_wall(mut v: Value) -> Value {
    if let Some(o) = v.as_object_mut() {
        o.insert("native".into(), Value::Bool(crate::launch::NATIVE));
    }
    v
}

/// Show the card wall with session `focus`'s card in view. The wall is made
/// on the first call, from an async command since a window made in a sync one
/// deadlocks on Windows, and after that only hidden and shown, never closed.
#[tauri::command]
pub async fn open_wall(app: AppHandle, focus: String) -> Result<(), String> {
    app.state::<Fleet>().focus(WALL, &focus);
    if let Some(wall) = app.get_webview_window(WALL) {
        wall.show().map_err(|e| e.to_string())?;
        let _ = wall.unminimize();
        let _ = wall.set_focus();
        return Ok(());
    }
    let wall = WebviewWindowBuilder::new(&app, "wall", WebviewUrl::App("wall.html".into()))
        .title("klepsydra fleet")
        .inner_size(1280.0, 800.0)
        .min_inner_size(420.0, 320.0)
        .build()
        .map_err(|e| e.to_string())?;
    let handle = wall.clone();
    wall.on_window_event(move |event| {
        if let tauri::WindowEvent::CloseRequested { api, .. } = event {
            api.prevent_close();
            let _ = handle.hide();
        }
    });
    Ok(())
}

/// The wall's card density choices, as prefs.json keeps them under
/// `wall_density`; the first is the default (wall `density.js` DENSITIES).
const DENSITIES: [&str; 3] = ["auto", "comfortable", "compact"];
const DENSITY_KEY: &str = "wall_density";
/// The Needs you layouts (wall `rooms.js` LAYOUTS) under `needs_layout`:
/// two rooms, inbox and floor, amber door; the first is the default.
const LAYOUTS: [&str; 3] = ["B", "D", "E"];
const LAYOUT_KEY: &str = "needs_layout";

/// The saved choice under `key`, or the first of `choices` for a missing or unknown value.
fn choice_of(
    prefs: Option<&serde_json::Map<String, Value>>,
    key: &str,
    choices: &[&'static str],
) -> &'static str {
    let saved = prefs.and_then(|p| p.get(key)?.as_str());
    choices
        .iter()
        .copied()
        .find(|d| Some(*d) == saved)
        .unwrap_or(choices[0])
}

/// The value to save for `choice`, or an error naming the choices.
fn choice_value(what: &str, choice: &str, choices: &[&str]) -> Result<Value, String> {
    if choices.contains(&choice) {
        Ok(Value::from(choice))
    } else {
        Err(format!(
            "unknown {what} {choice:?}; one of {}",
            choices.join(", ")
        ))
    }
}

/// The saved density, or the default for a missing or unknown value.
fn density_of(prefs: Option<&serde_json::Map<String, Value>>) -> &'static str {
    choice_of(prefs, DENSITY_KEY, &DENSITIES)
}

/// The value to save for `density`, or an error naming the choices.
fn density_value(density: &str) -> Result<Value, String> {
    choice_value("density", density, &DENSITIES)
}

/// The wall's saved card density, read like the other prefs.
#[tauri::command]
pub fn get_wall_density(app: AppHandle) -> String {
    density_of(crate::read_prefs(&app).as_ref()).to_owned()
}

/// Save the density chosen on the wall.
#[tauri::command]
pub fn set_wall_density(app: AppHandle, density: String) -> Result<(), String> {
    if !crate::write_pref(&app, DENSITY_KEY, density_value(&density)?) {
        return Err("prefs.json could not be saved, so the density is not kept.".to_string());
    }
    Ok(())
}

/// The side panels (`sidepanel.js`) whose docked width is kept in `prefs.json`.
const PANEL_WIDTH_MIN: u32 = 320;
const PANEL_WIDTH_MAX: u32 = 900;

fn panel_width_key(panel: &str) -> Result<&'static str, String> {
    match panel {
        "ledger" => Ok("ledger_width"),
        "needs" => Ok("needs_width"),
        _ => Err(format!("unknown panel {panel:?}; one of ledger, needs")),
    }
}

fn panel_width_of(prefs: Option<&serde_json::Map<String, Value>>, panel: &str) -> Option<u32> {
    let key = panel_width_key(panel).ok()?;
    let n = prefs?.get(key)?.as_u64()?;
    let w = u32::try_from(n).ok()?;
    (PANEL_WIDTH_MIN..=PANEL_WIDTH_MAX)
        .contains(&w)
        .then_some(w)
}

fn panel_width_value(width: u32) -> Result<Value, String> {
    if (PANEL_WIDTH_MIN..=PANEL_WIDTH_MAX).contains(&width) {
        Ok(Value::from(width))
    } else {
        Err(format!(
            "panel width {width} out of range ({PANEL_WIDTH_MIN}..={PANEL_WIDTH_MAX})"
        ))
    }
}

/// The wall's saved Needs you layout.
#[tauri::command]
pub fn get_needs_layout(app: AppHandle) -> String {
    choice_of(crate::read_prefs(&app).as_ref(), LAYOUT_KEY, &LAYOUTS).to_owned()
}

/// Save the Needs you layout chosen in the wall's settings.
#[tauri::command]
pub fn set_needs_layout(app: AppHandle, layout: String) -> Result<(), String> {
    if !crate::write_pref(&app, LAYOUT_KEY, choice_value("layout", &layout, &LAYOUTS)?) {
        return Err("prefs.json could not be saved, so the layout is not kept.".to_string());
    }
    Ok(())
}

/// The saved docked width of side panel `panel` (`"ledger"` or `"needs"`), if valid.
#[tauri::command]
pub fn get_panel_width(app: AppHandle, panel: String) -> Option<u32> {
    panel_width_of(crate::read_prefs(&app).as_ref(), &panel)
}

/// Save the docked width of side panel `panel` (`"ledger"` or `"needs"`) in `prefs.json`.
#[tauri::command]
pub fn set_panel_width(app: AppHandle, panel: String, width: u32) -> Result<(), String> {
    let key = panel_width_key(&panel)?;
    let val = panel_width_value(width)?;
    if !crate::write_pref(&app, key, val) {
        return Err("prefs.json could not be saved, so the panel width is not kept.".to_string());
    }
    Ok(())
}

/// The Needs you file's path, as its panel follows it.
fn needs_file(app: &AppHandle) -> Result<PathBuf, String> {
    needs_source(app).0
}

fn needs_log_file_name(path: &Path) -> String {
    path.file_name()
        .map(|name| name.to_string_lossy().into_owned())
        .unwrap_or_else(|| "unknown".to_string())
}

const NEEDS_LOG_TITLE_CHARS: usize = 120;

#[derive(Debug, PartialEq, Eq)]
struct NeedsLogEvent {
    level: log::Level,
    action: &'static str,
    title: String,
    file: String,
    line: usize,
    reason: Option<String>,
}

fn needs_item_title(block: &str) -> String {
    let first = block.lines().next().unwrap_or_default().trim_start();
    let first = if let Some(rest) = first.strip_prefix(['-', '*', '+']) {
        if rest.starts_with([' ', '\t']) {
            rest.trim_start()
        } else {
            first
        }
    } else {
        let digits = first.bytes().take_while(u8::is_ascii_digit).count();
        if (1..=9).contains(&digits)
            && first
                .as_bytes()
                .get(digits)
                .is_some_and(|mark| matches!(mark, b'.' | b')'))
            && first
                .as_bytes()
                .get(digits + 1)
                .is_some_and(|space| matches!(space, b' ' | b'\t'))
        {
            first[digits + 2..].trim_start()
        } else {
            first
        }
    };
    let first = first.strip_prefix("📋").unwrap_or(first).trim_start();
    let title = first
        .strip_prefix("**")
        .and_then(|rest| rest.split_once("**").map(|(title, _)| title))
        .map(|title| {
            let title = title.trim();
            title
                .strip_suffix(':')
                .or_else(|| title.strip_suffix('.'))
                .unwrap_or(title)
                .trim()
        })
        .unwrap_or_else(|| first.trim());
    let normalized = title.split_whitespace().collect::<Vec<_>>().join(" ");
    let mut chars = normalized.chars();
    let mut short: String = chars.by_ref().take(NEEDS_LOG_TITLE_CHARS).collect();
    if chars.next().is_some() {
        short.pop();
        short.push('…');
    }
    if short.is_empty() {
        "(untitled item)".to_string()
    } else {
        short
    }
}

fn report_needs_outcome<T>(
    action: &'static str,
    title: String,
    file: String,
    line: usize,
    outcome: Result<T, String>,
    emit: impl FnOnce(NeedsLogEvent),
) -> Result<T, String> {
    let event = match &outcome {
        Ok(_) => NeedsLogEvent {
            level: log::Level::Info,
            action,
            title,
            file,
            line: line.saturating_add(1),
            reason: None,
        },
        Err(reason) => NeedsLogEvent {
            level: log::Level::Warn,
            action,
            title,
            file,
            line: line.saturating_add(1),
            reason: Some(reason.clone()),
        },
    };
    emit(event);
    outcome
}

fn write_needs_log(event: NeedsLogEvent) {
    let NeedsLogEvent {
        level,
        action,
        title,
        file,
        line,
        reason,
    } = event;
    match level {
        log::Level::Info => log::info!(
            target: "klepsydra::fleet",
            action = action,
            title = title.as_str(),
            file = file.as_str(),
            line;
            "Needs you item marked {action}"
        ),
        log::Level::Warn => {
            let reason = reason.expect("refused outcomes include their reason");
            log::warn!(
                target: "klepsydra::fleet",
                action = action,
                title = title.as_str(),
                file = file.as_str(),
                line,
                reason = reason.as_str();
                "Needs you item {action} refused: {reason}"
            );
        }
        _ => unreachable!("Needs you outcomes use only INFO and WARN"),
    }
}

/// Mark a Needs you item done from the wall: `block` is the item's lines,
/// starting at `line` of `seen`, the file as the wall rendered it; they leave
/// the file only while it is still `seen`. Returns what Undo needs and the
/// file as written.
#[tauri::command]
pub async fn needs_done(
    app: AppHandle,
    seen: String,
    block: String,
    line: usize,
) -> Result<needs::Done, String> {
    let title = needs_item_title(&block);
    let path = match needs_file(&app) {
        Ok(path) => path,
        Err(reason) => {
            return report_needs_outcome(
                "Done",
                title,
                "unknown".to_string(),
                line,
                Err(reason),
                write_needs_log,
            );
        }
    };
    let file = needs_log_file_name(&path);
    let outcome = match tauri::async_runtime::spawn_blocking(move || {
        needs::mark_done(&path, &seen, &block, line)
    })
    .await
    {
        Ok(outcome) => outcome,
        Err(error) => Err(format!("Could not save the Needs you file: {error}")),
    };
    report_needs_outcome("Done", title, file, line, outcome, write_needs_log)
}

/// Put back an item marked done from the wall; the file as written.
#[tauri::command]
pub async fn needs_undo(app: AppHandle, undo: needs::Undo) -> Result<String, String> {
    let title = needs_item_title(&undo.block);
    let line = undo.at;
    let path = match needs_file(&app) {
        Ok(path) => path,
        Err(reason) => {
            return report_needs_outcome(
                "Undo",
                title,
                "unknown".to_string(),
                line,
                Err(reason),
                write_needs_log,
            );
        }
    };
    let file = needs_log_file_name(&path);
    let outcome =
        match tauri::async_runtime::spawn_blocking(move || needs::undo_done(&path, &undo)).await {
            Ok(outcome) => outcome,
            Err(error) => Err(format!("Could not save the Needs you file: {error}")),
        };
    report_needs_outcome("Undo", title, file, line, outcome, write_needs_log)
}

/// Open `url`, a link written in the Needs you file, in the default browser:
/// only an https address of plain URL characters that the file holds now.
#[tauri::command]
pub async fn needs_open(app: AppHandle, url: String) -> Result<(), String> {
    let path = needs_file(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        let text = klepsydra_fleet::bounded::read_text(&path, queue::MAX_BYTES).map_err(|_| {
            "The Needs you file could not be read, so no link is opened.".to_string()
        })?;
        needs::link_in(&text, &url)?;
        crate::launch::open_link(&url)
    })
    .await
    .map_err(|e| format!("Could not open the link: {e}"))?
}

#[cfg(test)]
mod tests {
    use super::*;

    fn needs_event(
        action: &'static str,
        block: &str,
        outcome: Result<(), String>,
    ) -> (Result<(), String>, NeedsLogEvent) {
        let mut event = None;
        let result = report_needs_outcome(
            action,
            needs_item_title(block),
            "needs-you.md".to_string(),
            7,
            outcome,
            |written| event = Some(written),
        );
        (result, event.expect("outcome was logged"))
    }

    #[test]
    fn needs_done_logs_info_with_title_file_and_line() {
        let (result, event) = needs_event("Done", "1. 📋 **Keeper face:** private details", Ok(()));
        assert!(result.is_ok());
        assert_eq!(event.level, log::Level::Info);
        assert_eq!(event.action, "Done");
        assert_eq!(event.title, "Keeper face");
        assert_eq!(event.file, "needs-you.md");
        assert_eq!(event.line, 8);
        assert_eq!(event.reason, None);
    }

    #[test]
    fn needs_done_logs_warn_with_the_refusal_reason() {
        let reason = "The Needs you file changed since the wall showed it.";
        let (result, event) = needs_event(
            "Done",
            "- 📋 **Keeper face:** private details",
            Err(reason.into()),
        );
        assert_eq!(result.unwrap_err(), reason);
        assert_eq!(event.level, log::Level::Warn);
        assert_eq!(event.action, "Done");
        assert_eq!(event.title, "Keeper face");
        assert_eq!(event.file, "needs-you.md");
        assert_eq!(event.line, 8);
        assert_eq!(event.reason.as_deref(), Some(reason));
    }

    #[test]
    fn needs_undo_logs_info_with_title_file_and_line() {
        let (result, event) = needs_event("Undo", "- 📋 **Keeper face:** private details", Ok(()));
        assert!(result.is_ok());
        assert_eq!(event.level, log::Level::Info);
        assert_eq!(event.action, "Undo");
        assert_eq!(event.title, "Keeper face");
        assert_eq!(event.file, "needs-you.md");
        assert_eq!(event.line, 8);
        assert_eq!(event.reason, None);
    }

    #[test]
    fn needs_undo_logs_warn_with_the_refusal_reason() {
        let reason = "That item is not in the Needs you file where the wall showed it.";
        let (result, event) = needs_event(
            "Undo",
            "- 📋 **Keeper face:** private details",
            Err(reason.into()),
        );
        assert_eq!(result.unwrap_err(), reason);
        assert_eq!(event.level, log::Level::Warn);
        assert_eq!(event.action, "Undo");
        assert_eq!(event.title, "Keeper face");
        assert_eq!(event.file, "needs-you.md");
        assert_eq!(event.line, 8);
        assert_eq!(event.reason.as_deref(), Some(reason));
    }

    #[test]
    fn needs_logs_include_only_a_truncated_title_not_the_item_body() {
        let body = format!("- 📋 **{}:** sensitive body text", "t".repeat(200));
        let (_, event) = needs_event("Done", &body, Ok(()));
        assert_eq!(event.title.chars().count(), NEEDS_LOG_TITLE_CHARS);
        assert!(event.title.ends_with('…'));
        assert!(!event.title.contains("sensitive body text"));
        assert!(!event.title.contains("**"));
    }

    #[test]
    fn an_unbolded_item_keeps_its_first_line_as_its_title() {
        assert_eq!(
            needs_item_title("- 📋 Check the folder: include all files"),
            "Check the folder: include all files"
        );
    }

    fn prefs(v: Value) -> serde_json::Map<String, Value> {
        v.as_object().cloned().unwrap()
    }

    #[test]
    fn a_skipped_session_file_names_its_session() {
        let id = "0b1e5b4e-6f0e-4bbd-9d3c-2a7a1c0f9e11";
        assert_eq!(session_of(&format!("{id}.json")), Some(id));
        for other in [
            "fleet",
            "notes.json",
            &format!("{id}.json.tmp"),
            id,
            ".json",
        ] {
            assert_eq!(session_of(other), None, "{other}");
        }
    }

    #[test]
    fn the_walls_snapshot_says_whether_the_app_reaches_tmux_itself() {
        let v = for_wall(serde_json::json!({"sessions": [{"session_id": "a"}]}));
        assert_eq!(v["native"], Value::Bool(cfg!(not(windows))));
        assert_eq!(v["sessions"][0]["session_id"], "a");
    }

    struct Window;
    impl Sink for Window {
        fn send(&self, _: Value) -> bool {
            true
        }
    }

    #[test]
    fn the_windows_get_the_flag_and_the_phone_does_not() {
        let hub: Hub<Window> = Hub::default();
        let mut phone = None;
        hand_out(&hub, serde_json::json!({"sessions": []}), |v| {
            phone = Some(v.clone())
        });
        assert_eq!(
            hub.with_latest(|v| v.get("native").cloned()),
            Some(Some(Value::Bool(crate::launch::NATIVE))),
            "the wall and the launcher's record carry it"
        );
        assert_eq!(phone.expect("the phone got it").get("native"), None);
    }

    #[test]
    fn density_defaults_to_auto() {
        assert_eq!(density_of(None), "auto", "prefs.json unreadable");
        assert_eq!(density_of(Some(&prefs(serde_json::json!({})))), "auto");
        for bad in [
            serde_json::json!("dense"),
            serde_json::json!(1),
            Value::Null,
        ] {
            let p = prefs(serde_json::json!({ "wall_density": bad }));
            assert_eq!(density_of(Some(&p)), "auto");
        }
    }

    #[test]
    fn a_saved_density_reads_back() {
        for d in DENSITIES {
            let saved = density_value(d).unwrap();
            let p = prefs(serde_json::json!({ "zoom": 2, "wall_density": saved }));
            assert_eq!(density_of(Some(&p)), d);
        }
    }

    #[test]
    fn the_needs_layout_defaults_to_b_and_reads_back() {
        assert_eq!(choice_of(None, LAYOUT_KEY, &LAYOUTS), "B");
        for bad in [serde_json::json!("b"), serde_json::json!("A"), Value::Null] {
            let p = prefs(serde_json::json!({ "needs_layout": bad }));
            assert_eq!(choice_of(Some(&p), LAYOUT_KEY, &LAYOUTS), "B");
        }
        for l in LAYOUTS {
            let p = prefs(
                serde_json::json!({ "needs_layout": choice_value("layout", l, &LAYOUTS).unwrap() }),
            );
            assert_eq!(choice_of(Some(&p), LAYOUT_KEY, &LAYOUTS), l);
        }
        assert!(choice_value("layout", "C", &LAYOUTS)
            .unwrap_err()
            .contains("B, D, E"));
    }

    #[test]
    fn an_unknown_density_is_refused() {
        let err = density_value("Compact").unwrap_err();
        assert!(err.contains("auto, comfortable, compact"), "{err}");
        assert!(density_value("").is_err());
    }

    #[test]
    fn panel_widths_validate_panel_and_bounds_and_read_back() {
        assert_eq!(panel_width_of(None, "needs"), None);
        assert_eq!(panel_width_of(None, "unknown"), None);
        assert!(panel_width_key("other").is_err());
        assert!(panel_width_value(319).is_err());
        assert!(panel_width_value(901).is_err());
        for (panel, key, w) in [
            ("ledger", "ledger_width", 480),
            ("needs", "needs_width", 520),
        ] {
            let p = prefs(serde_json::json!({ key: panel_width_value(w).unwrap() }));
            assert_eq!(panel_width_of(Some(&p), panel), Some(w));
        }
        let bad = prefs(serde_json::json!({ "needs_width": 100, "ledger_width": "480" }));
        assert_eq!(panel_width_of(Some(&bad), "needs"), None);
        assert_eq!(panel_width_of(Some(&bad), "ledger"), None);
    }
}
