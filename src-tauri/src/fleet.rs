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

/// The board's view (jobs.rs) and who follows it, managed as app state. It
/// holds the queue file's text, so it is the app's own windows' alone: no phone
/// route reads it.
#[derive(Default)]
pub struct JobsFeed {
    hub: Hub<Webview>,
    board: std::sync::Mutex<klepsydra_fleet::jobs::Board>,
}

impl JobsFeed {
    /// Change the board and send its view when that is a new one. The lock is
    /// held while sending, so two threads' views go out in order.
    fn change(&self, f: impl FnOnce(&mut klepsydra_fleet::jobs::Board) -> Option<Value>) {
        let Ok(mut board) = self.board.lock() else {
            return;
        };
        if let Some(view) = f(&mut board) {
            self.hub.publish(view);
        }
    }
}

/// A window follows the queue file's jobs from now on, starting with the latest.
#[tauri::command]
pub fn jobs_subscribe(
    window: tauri::WebviewWindow,
    feed: tauri::State<'_, JobsFeed>,
    on_message: Channel<Value>,
) {
    feed.hub.subscribe(window.label(), Webview(on_message));
}

/// Keep the board's record in the data folder `dir`, and give it each change of
/// what the CI watch reads. The queue file comes from [`start_queue`].
pub fn start_jobs(app: &AppHandle, dir: Option<PathBuf>) {
    use klepsydra_fleet::{ci, jobs};
    app.state::<JobsFeed>().change(|board| {
        *board = jobs::Board::new(dir.clone());
        None
    });
    let follower = ci::Follower::of(ci::FILE, jobs::github);
    follow_report(app, dir, follower, |app, reading| {
        app.state::<JobsFeed>().change(|b| b.github(reading));
    });
}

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

/// Open `repo`'s open `list` ("issues" or "pulls") on GitHub, one the Open work
/// drawer shows, in the default browser.
#[tauri::command]
pub async fn open_work_list(app: AppHandle, repo: String, list: String) -> Result<(), String> {
    let url = app
        .state::<CiFeed>()
        .0
        .with_latest(|v| klepsydra_fleet::ci::open_list(v, &repo, &list))
        .flatten()
        .ok_or("That repository's list is not in Open work.")?;
    tauri::async_runtime::spawn_blocking(move || crate::launch::open_link(&url))
        .await
        .map_err(|e| format!("Could not open the link: {e}"))?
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

/// Who follows whether other windows cover the wall (occlusion.rs), managed
/// as app state.
#[derive(Default)]
pub struct CoveredFeed(pub Hub<Webview>);

/// The wall follows whether it is covered from now on, starting with the latest.
#[tauri::command]
pub fn covered_subscribe(
    window: tauri::WebviewWindow,
    feed: tauri::State<'_, CoveredFeed>,
    on_message: Channel<Value>,
) {
    feed.0.subscribe(window.label(), Webview(on_message));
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
        use klepsydra_fleet::history;
        let mut follower = history::Follower::default();
        let mut base: Option<Value> = None;
        // The running headless jobs' spend as the telemetry ledger last read it.
        let mut seen: Vec<(String, Option<u64>)> = Vec::new();
        loop {
            let mut dirty = false;
            if let Some(view) = follower.step(&dir, unix_now()) {
                base = Some(view);
                dirty = true;
            }
            if let Some(b) = &base {
                // A job's live spend (#784): its session's cost in the ledger,
                // which its telemetry export reaches every minute, while it runs
                // and after an end that left its cost unknown or a floor.
                let spend = match app.try_state::<LedgerState>() {
                    Some(l) if !history::spend_sessions(b).is_empty() => {
                        let led = klepsydra_fleet::ledger::lock(&l.0);
                        history::ledger_spend(
                            b,
                            &seen,
                            |at| led.covers(at),
                            |s| {
                                led.day()
                                    .sessions
                                    .get(s)
                                    .map(|t| t.cost_usd_estimate_micros)
                            },
                        )
                    }
                    _ => Vec::new(),
                };
                if spend != seen {
                    seen = spend;
                    dirty = true;
                }
                if dirty {
                    let view = history::with_live_spend(b.clone(), |sid| {
                        seen.iter().find(|(s, _)| s == sid).and_then(|(_, m)| *m)
                    });
                    app.state::<DayFeed>().0.publish(view.clone());
                    crate::phone::set_day(&app, &view);
                }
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
/// not the default. Looked at on every step, so an edited pref takes effect
/// within a poll.
fn queue_path(app: &AppHandle, files: &mut queue::Sources) -> Result<PathBuf, String> {
    let pref = files.pref(crate::prefs_path(app).as_deref())?;
    queue::resolve(pref.as_ref(), app.path().desktop_dir().ok())
}

/// A list's file, who keeps it and their voice.
type Source = (Result<PathBuf, String>, Option<String>, Option<String>);

/// The queue file, who keeps it and their voice: `queue.json`'s in the data
/// folder, else the pref's or the Desktop's, kept by no one.
fn queue_source(app: &AppHandle, files: &mut queue::Sources) -> Source {
    match files.kept(crate::klepsydra_dir(app).as_deref(), queue::List::Queue) {
        Some(kept) => (kept.path, kept.by, kept.voice),
        None => (queue_path(app, files), None, None),
    }
}

/// The Needs you file, who keeps it and their voice: `needs.json`'s in the
/// data folder, else `needs-you.md` beside the queue file, kept by no one;
/// never the queue file itself.
fn needs_source(app: &AppHandle, files: &mut queue::Sources) -> Source {
    let queue = queue_source(app, files).0;
    needs_beside(app, files, queue)
}

/// [`needs_source`] for the queue file `queue` already read.
fn needs_beside(
    app: &AppHandle,
    files: &mut queue::Sources,
    queue: Result<PathBuf, String>,
) -> Source {
    let (path, by, voice) =
        match files.kept(crate::klepsydra_dir(app).as_deref(), queue::List::Needs) {
            Some(kept) => (kept.path, kept.by, kept.voice),
            None => (queue::needs_beside(&queue), None, None),
        };
    (queue::not_the_queue(path, &queue), by, voice)
}

/// The queue file and the Needs you file the wall follows now, as the
/// settings page shows them: an empty path where one cannot be told, and why.
#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct FleetFiles {
    queue: String,
    needs: String,
    queue_error: Option<String>,
    needs_error: Option<String>,
}

fn fleet_files(app: &AppHandle) -> FleetFiles {
    let path = |p: &Result<PathBuf, String>| {
        p.as_ref()
            .map(|p| p.to_string_lossy().into_owned())
            .unwrap_or_default()
    };
    let mut files = queue::Sources::default();
    let queue = queue_source(app, &mut files).0;
    let needs = needs_beside(app, &mut files, queue.clone()).0;
    FleetFiles {
        queue: path(&queue),
        needs: path(&needs),
        queue_error: queue.as_ref().err().cloned(),
        needs_error: needs.as_ref().err().cloned(),
    }
}

/// Both list files, read once for the settings page.
#[tauri::command]
pub fn get_fleet_files(app: AppHandle) -> FleetFiles {
    fleet_files(&app)
}

/// Settings' "Queue file": the file picked goes to `queue.json`, kept by no
/// session, starting in the current file's folder. Returns both files as
/// they stand once the picker closes (unchanged when it was cancelled).
#[tauri::command]
pub async fn choose_queue_file(app: AppHandle) -> Result<FleetFiles, String> {
    choose_list(app, queue::List::Queue).await
}

/// Settings' "Needs you file": the same, to `needs.json`.
#[tauri::command]
pub async fn choose_needs_file(app: AppHandle) -> Result<FleetFiles, String> {
    choose_list(app, queue::List::Needs).await
}

async fn choose_list(app: AppHandle, list: queue::List) -> Result<FleetFiles, String> {
    use tauri_plugin_dialog::DialogExt;
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    let mut pick = app
        .dialog()
        .file()
        .set_title(match list {
            queue::List::Queue => "Choose the queue file",
            queue::List::Needs => "Choose the Needs you file",
        })
        .add_filter("Markdown", &["md", "markdown"]);
    let mut files = queue::Sources::default();
    let source = match list {
        queue::List::Queue => queue_source(&app, &mut files),
        queue::List::Needs => needs_source(&app, &mut files),
    };
    if let Some(folder) = source.0.ok().and_then(|p| Some(p.parent()?.to_path_buf())) {
        pick = pick.set_directory(folder);
    }
    // Modal to the wall: no second picker while this one is open.
    if let Some(wall) = app.get_webview_window(WALL) {
        pick = pick.set_parent(&wall);
    }
    // The dialog waits on the user: off the async runtime's workers.
    let file = tauri::async_runtime::spawn_blocking(move || pick.blocking_pick_file())
        .await
        .map_err(|e| e.to_string())?;
    if let Some(path) = file.and_then(|f| f.into_path().ok()) {
        if let Err(e) = queue::keep_in(&dir, &path, None, list) {
            // The user's own file, by name only: it may sit under their home.
            let name = path
                .file_name()
                .map_or_else(Default::default, |n| n.to_string_lossy());
            log::error!(
                event = "klepsydra.list_file.not_saved";
                "the list file choice {name} was not saved to {}: {e}",
                list.keeper()
            );
            return Err(format!("{name} was not saved: {e}"));
        }
    }
    Ok(fleet_files(&app))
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
        let mut files = queue::Sources::default();
        let mut wait = Duration::ZERO;
        loop {
            let (path, by, voice) = match list {
                queue::List::Queue => queue_source(&app, &mut files),
                queue::List::Needs => needs_source(&app, &mut files),
            };
            follower.keep(by, voice);
            let view = follower.step(&path, wait);
            if list == queue::List::Queue {
                let (view, at) = (view.clone(), follower.written_at());
                app.state::<JobsFeed>().change(|b| match view {
                    Some(view) => b.queue(view, at, unix_now()),
                    None => b.written(at),
                });
            }
            if let Some(view) = view {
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

/// Take an ended or silent session's card off the wall. Its session
/// brings it back at its next hook event, or at a resume once it has ended.
#[tauri::command]
pub fn clear_session(app: AppHandle, id: String) -> Result<(), String> {
    use klepsydra_fleet::clear::{check_clearable, hide_session};
    app.state::<Fleet>()
        .with_latest(|v| check_clearable(Some(v), &id))
        .unwrap_or_else(|| check_clearable(None, &id))?;
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    hide_session(&dir.join("fleet"), &id)
}

/// keryx's clip of the reply session `id`'s card shows, as WAV bytes for the
/// card to play; `at` is its `reply_at`. Off the main thread: the read can take a moment on a slow disk.
#[tauri::command]
pub async fn reply_clip(
    app: AppHandle,
    id: String,
    at: i64,
) -> Result<tauri::ipc::Response, String> {
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    klepsydra_fleet::reply::read(&dir, &id, at)
        .map(tauri::ipc::Response::new)
        .ok_or_else(|| "No reply to play.".into())
}

/// The marks of session `id`'s spoken replies that keryx kept, for the play
/// buttons in its conversation (#1284). Off the main thread, as `reply_clip` is.
#[tauri::command]
pub async fn kept_replies(app: AppHandle, id: String) -> Result<Vec<String>, String> {
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    Ok(klepsydra_fleet::reply::kept(&dir, &id))
}

/// The kept reply `mark` of session `id`, as Ogg Opus bytes.
#[tauri::command]
pub async fn kept_reply(
    app: AppHandle,
    id: String,
    mark: String,
) -> Result<tauri::ipc::Response, String> {
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    klepsydra_fleet::reply::read_kept(&dir, &id, &mark)
        .map(tauri::ipc::Response::new)
        .ok_or_else(|| "it is no longer kept.".into())
}

/// The whole of session `id`'s latest message, for its view; None when its
/// card already shows all of it. Off the main thread, as `reply_clip` is.
#[tauri::command]
pub async fn session_message(app: AppHandle, id: String) -> Result<Option<String>, String> {
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    Ok(klepsydra_fleet::reply::message(&dir, &id))
}

/// A piece of session `id`'s conversation for its view (#1172): what is new
/// since offset `after`, else what came before `before`, else the newest; None
/// for a session with no file to read. The PC's own window only: the phone
/// server has no such route. The file may sit across the distro's share, so
/// the read has a thread of its own.
#[tauri::command]
pub async fn session_chat(
    app: AppHandle,
    id: String,
    before: Option<u64>,
    after: Option<u64>,
) -> Result<Option<klepsydra_fleet::chat::Page>, String> {
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    let read = move || {
        klepsydra_fleet::chat::piece(&dir, &id, crate::launch::opened_at, before, after).transpose()
    };
    tauri::async_runtime::spawn_blocking(read)
        .await
        .map_err(|e| format!("The conversation was not read: {e}"))?
        .map_err(|e| format!("The conversation was not read: {e:?}"))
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
        Some(id) => {
            log::warn!(event = "klepsydra.session_file.skipped", session_id = id; "skipped {at}: {}", p.what)
        }
        None => log::warn!(event = "klepsydra.session_file.skipped"; "skipped {at}: {}", p.what),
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
        log::error!(event = "klepsydra.ledger.problem"; "ledger: {p}");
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
                        event = "klepsydra.otel.receiver_failed";
                        "otel: no receiver on {}, so no token counts until it binds; retrying every {} s: {e}",
                        receiver::ADDR,
                        RETRY.as_secs()
                    );
                    logged = true;
                }
            } else {
                log::info!(event = "klepsydra.otel.receiver_listening"; "otel: receiver listening on {}", receiver::ADDR);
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
                        event = "klepsydra.ledger.gap_not_saved";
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
                    #[cfg(windows)]
                    crate::launch::keep_helpers(&app, &v);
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
    show_wall(&app, &focus, Some(Page::Cards))
}

/// Bring the wall to the front on the page it is on: the app was started again.
pub async fn come_forward(app: AppHandle) -> Result<(), String> {
    show_wall(&app, "", None)
}

/// A page of the wall to open it on.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Page {
    Cards,
    /// The settings page (the tray's "Settings...").
    Settings,
    /// The settings page, at its Accounts section.
    Accounts,
}

impl Page {
    /// The file a wall made now loads; wall.js reads its hash as it starts.
    fn file(self) -> &'static str {
        match self {
            Page::Cards => "wall.html",
            Page::Settings => "wall.html#settings",
            Page::Accounts => "wall.html#settings/accounts",
        }
    }

    /// What a wall already loaded runs: the hash is its one switch between its
    /// settings and the cards, which its hashchange handler follows. A card
    /// asked for leaves the page too (wall.js), whatever runs first.
    fn hash(self) -> &'static str {
        match self {
            Page::Cards => "if (location.hash.startsWith('#settings')) location.hash = ''",
            Page::Settings => "location.hash = '#settings'",
            Page::Accounts => "location.hash = '#settings/accounts'",
        }
    }
}

/// Show the wall on `page`, by its hash: an event would be lost on a wall
/// whose script is not listening yet.
pub async fn open_page(app: AppHandle, page: Page) -> Result<(), String> {
    show_wall(&app, "", Some(page))
}

/// `page`: the one to turn to, none for the page it is on.
///
/// One at a time: Tauri knows a window by its label only once it is made, so
/// two calls together would make two walls. Never called on the main thread,
/// which makes the window while this waits.
fn show_wall(app: &AppHandle, focus: &str, page: Option<Page>) -> Result<(), String> {
    static ONE: std::sync::Mutex<()> = std::sync::Mutex::new(());
    let _one = ONE.lock().unwrap_or_else(|e| e.into_inner());
    let open = app.get_webview_window(WALL);
    if let (Some(wall), Some(page)) = (&open, page) {
        wall.eval(page.hash()).map_err(|e| e.to_string())?;
    }
    app.state::<Fleet>().focus(WALL, focus);
    if let Some(wall) = open {
        page_shown(&wall, true, false); // before the window: it never shows a blank page
        wall.show().map_err(|e| e.to_string())?;
        let _ = wall.unminimize();
        let _ = wall.set_focus();
        // Shown and in front: the watch says so at once, hooks its events again and looks.
        crate::occlusion::assume_seen();
        return Ok(());
    }
    let page = page.unwrap_or(Page::Cards).file();
    let made = WebviewWindowBuilder::new(app, "wall", WebviewUrl::App(page.into()))
        .title("klepsydra fleet")
        .inner_size(1280.0, 800.0)
        .min_inner_size(420.0, 320.0);
    // The page's one bar is the title bar (caption.rs). The name stays on the taskbar and in Alt+Tab.
    #[cfg(windows)]
    let made = made.decorations(false).on_page_load(|wall, load| {
        if load.event() == tauri::webview::PageLoadEvent::Started {
            crate::caption::page_starts(&wall);
        }
    });
    let dir = crate::klepsydra_dir(app);
    let wall = klepsydra_fleet::start::make_wall(dir.as_deref(), |script| match script {
        Some(s) => made.initialization_script(s).build(),
        None => made.build(),
    })
    .map_err(|e| e.to_string())?;
    page_shown(&wall, true, true); // it opens in view: the tray offers to hide it
    let handle = wall.clone();
    wall.on_window_event(move |event| match event {
        tauri::WindowEvent::CloseRequested { api, .. } => {
            api.prevent_close();
            hide(&handle);
        }
        // Minimized and restored, by hand, by the taskbar or by Split.
        tauri::WindowEvent::Resized(size) => {
            #[cfg(windows)]
            crate::caption::resized();
            refresh(&handle, (size.width, size.height));
        }
        #[cfg(windows)]
        tauri::WindowEvent::ScaleFactorChanged { .. } => crate::caption::resized(),
        _ => {}
    });
    #[cfg(windows)]
    crate::caption::attach(&wall);
    // Buried under other windows, it rests its loops (the page keeps painting).
    #[cfg(windows)]
    if let Ok(hwnd) = wall.hwnd() {
        let app = app.clone();
        crate::occlusion::watch(hwnd.0 as isize, move |covered| {
            app.state::<CoveredFeed>()
                .0
                .publish(serde_json::json!({ "covered": covered }));
        });
    }
    Ok(())
}

/// Hide the wall, as its close button does; its page rests until it shows again.
pub fn hide_wall(app: &AppHandle) {
    if let Some(wall) = app.get_webview_window(WALL) {
        hide(&wall);
    }
}

fn hide(wall: &tauri::WebviewWindow) {
    let _ = wall.hide();
    page_shown(wall, false, false);
}

/// Whether the wall shows on some screen: open, and neither closed nor minimized.
pub fn wall_shown() -> bool {
    PAGE_SHOWN.load(std::sync::atomic::Ordering::Relaxed) == 1
}

/// Tell the wall's page whether it can be seen now, after a resize to `size`.
fn refresh(wall: &tauri::WebviewWindow, size: (u32, u32)) {
    let seen = page_seen(
        size.0,
        size.1,
        wall.is_visible().unwrap_or(true),
        wall.is_minimized().unwrap_or(false),
    );
    page_shown(wall, seen, true);
}

/// Whether the wall's page can be seen after a resize to `width` x `height`:
/// its window visible and not minimized. Windows reports a minimize as a
/// resize to 0 x 0, read first, since is_minimized can still say false while
/// the event is handled.
fn page_seen(width: u32, height: u32, visible: bool, minimized: bool) -> bool {
    width > 0 && height > 0 && visible && !minimized
}

/// What the wall's page was last told (0 not yet, 1 shown, 2 hidden): a drag
/// resizes the window many times a second, and a resize sends only a change.
/// A close or an open always sends, so the page never stays wrong after a
/// call that failed or raced another.
static PAGE_SHOWN: std::sync::atomic::AtomicU8 = std::sync::atomic::AtomicU8::new(0);

/// Tells the wall's page whether it can be seen: WebView2 does not learn it
/// when its window hides or minimizes (wry sets the controller's IsVisible
/// only at creation), so without this `document.hidden` stays false and the
/// page keeps drawing. WebKitGTK follows its window itself.
fn page_shown(wall: &tauri::WebviewWindow, shown: bool, only_a_change: bool) {
    let now = if shown { 1 } else { 2 };
    if PAGE_SHOWN.swap(now, std::sync::atomic::Ordering::Relaxed) == now && only_a_change {
        return;
    }
    show_page(wall, shown);
    crate::tray::refresh(wall.app_handle());
}

/// Show or rest `window`'s page itself, whatever its window does ([`page_shown`]).
pub fn show_page(window: &tauri::WebviewWindow, shown: bool) {
    #[cfg(windows)]
    {
        let page: &tauri::Webview = window.as_ref();
        let done = if shown { page.show() } else { page.hide() };
        if let Err(e) = done {
            log::warn!(
                event = "klepsydra.page.show_failed", window = window.label(), shown = shown;
                "the {}'s page could not be {}: {e}",
                window.label(),
                if shown { "shown" } else { "hidden" }
            );
        }
    }
    #[cfg(not(windows))]
    let _ = (window, shown);
}

/// The density choices, as prefs.json keeps them under `wall_density` for the
/// cards and `streams_density` for the streams; the first is the default (wall
/// `density.js` DENSITIES).
const DENSITIES: [&str; 3] = ["auto", "comfortable", "compact"];
pub const DENSITY_KEY: &str = "wall_density";
pub const STREAMS_KEY: &str = "streams_density";
/// The Needs you layouts (wall `rooms.js` LAYOUTS) under `needs_layout`:
/// two rooms, inbox and floor, amber door; the first is the default.
const LAYOUTS: [&str; 3] = ["B", "D", "E"];
pub const LAYOUT_KEY: &str = "needs_layout";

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

/// The streams' saved density. None saved yet: the cards', which both views
/// shared before each had its own (#1122).
fn streams_of(prefs: Option<&serde_json::Map<String, Value>>) -> &'static str {
    if prefs.is_some_and(|p| p.contains_key(STREAMS_KEY)) {
        choice_of(prefs, STREAMS_KEY, &DENSITIES)
    } else {
        density_of(prefs)
    }
}

/// The value to save for `density`, or an error naming the choices.
fn density_value(density: &str) -> Result<Value, String> {
    choice_value("density", density, &DENSITIES)
}

/// The wall's saved density, read like the other prefs.
pub fn saved_density(app: &AppHandle) -> &'static str {
    density_of(crate::read_prefs(app).as_ref())
}

/// The wall's saved density, for the page.
#[tauri::command]
pub fn get_wall_density(app: AppHandle) -> String {
    saved_density(&app).to_owned()
}

const DENSITY_NOT_KEPT: &str = "prefs.json could not be saved, so the density is not kept.";

/// Save the cards' `density` in the prefs at `path`. The streams keep theirs:
/// one they still read from the cards' is saved as their own first, and the
/// cards' only once that is kept.
fn save_cards_density(path: &std::path::Path, density: Value) -> bool {
    let streams = streams_of(crate::read_prefs_at(path).as_ref());
    crate::change_pref_at(path, STREAMS_KEY, |own| {
        own.cloned().unwrap_or_else(|| Value::from(streams))
    }) && crate::write_pref_at(path, DENSITY_KEY, density)
}

/// Save the density chosen for the cards, and have the phones wear it.
#[tauri::command]
pub fn set_wall_density(app: AppHandle, density: String) -> Result<(), String> {
    let density = density_value(&density)?;
    if !crate::prefs_path(&app).is_some_and(|path| save_cards_density(&path, density)) {
        return Err(DENSITY_NOT_KEPT.to_string());
    }
    crate::phone::set_density(&app, saved_density(&app));
    Ok(())
}

/// The streams' saved density, for the page.
#[tauri::command]
pub fn get_streams_density(app: AppHandle) -> String {
    streams_of(crate::read_prefs(&app).as_ref()).to_owned()
}

/// Save the streams' density. A phone has one size for both views, its own.
#[tauri::command]
pub fn set_streams_density(app: AppHandle, density: String) -> Result<(), String> {
    if crate::write_pref(&app, STREAMS_KEY, density_value(&density)?) {
        Ok(())
    } else {
        Err(DENSITY_NOT_KEPT.to_string())
    }
}

/// prefs.json's key for the characters' idle loops: false stands every one
/// still. Missing or no boolean: they move.
pub const MOTION_KEY: &str = "character_motion";

fn motion_of(prefs: Option<&serde_json::Map<String, Value>>) -> bool {
    prefs
        .and_then(|p| p.get(MOTION_KEY)?.as_bool())
        .unwrap_or(true)
}

/// Whether the wall's characters move, as saved.
pub fn saved_motion(app: &AppHandle) -> bool {
    motion_of(crate::read_prefs(app).as_ref())
}

#[tauri::command]
pub fn get_character_motion(app: AppHandle) -> bool {
    saved_motion(&app)
}

/// Save whether the wall's characters move.
#[tauri::command]
pub fn set_character_motion(app: AppHandle, on: bool) -> Result<(), String> {
    if !crate::write_pref(&app, MOTION_KEY, Value::from(on)) {
        return Err("prefs.json could not be saved, so the choice is not kept.".to_string());
    }
    crate::phone::set_motion(&app, on);
    Ok(())
}

/// The one docked width of the wall's side drawers (`sidepanel.js`) in `prefs.json`,
/// and the keys each kept its own under before they shared it (#1072).
pub const DRAWER_KEY: &str = "drawer_width";
const OLD_DRAWER_KEYS: [&str; 3] = ["ledger_width", "needs_width", "work_width"];
const DRAWER_WIDTH: std::ops::RangeInclusive<u32> = 320..=900;

/// The saved width, else the largest of the old ones (as `sidepanel.js` `carried`), if valid.
fn drawer_width_of(prefs: Option<&serde_json::Map<String, Value>>) -> Option<u32> {
    let prefs = prefs?;
    let width = |key: &str| {
        let w = u32::try_from(prefs.get(key)?.as_u64()?).ok()?;
        DRAWER_WIDTH.contains(&w).then_some(w)
    };
    width(DRAWER_KEY).or_else(|| OLD_DRAWER_KEYS.iter().filter_map(|k| width(k)).max())
}

fn drawer_width_value(width: u32) -> Result<Value, String> {
    if DRAWER_WIDTH.contains(&width) {
        Ok(Value::from(width))
    } else {
        Err(format!(
            "drawer width {width} out of range ({}..={})",
            DRAWER_WIDTH.start(),
            DRAWER_WIDTH.end()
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

/// The saved docked width of the wall's side drawers, if there is one.
#[tauri::command]
pub fn get_drawer_width(app: AppHandle) -> Option<u32> {
    drawer_width_of(crate::read_prefs(&app).as_ref())
}

/// Save the docked width of the wall's side drawers.
#[tauri::command]
pub fn set_drawer_width(app: AppHandle, width: u32) -> Result<(), String> {
    if !crate::write_pref(&app, DRAWER_KEY, drawer_width_value(width)?) {
        return Err("prefs.json could not be saved, so the panel width is not kept.".to_string());
    }
    Ok(())
}

/// The Needs you file's path, as its panel follows it.
fn needs_file(app: &AppHandle) -> Result<PathBuf, String> {
    needs_source(app, &mut queue::Sources::default()).0
}

/// The Needs you item's title alone, never its detail or nested lines: the
/// leading bold span (less any trailing `:` or `.`), else its first line, or
/// `"(untitled item)"` when blank.
fn item_title(block: &str) -> String {
    let first = block.split(['\r', '\n']).next().unwrap_or("").trim_start();
    let after_marker = if let Some(rest) = first
        .strip_prefix(['-', '*', '+'])
        .filter(|r| r.is_empty() || r.starts_with([' ', '\t']))
    {
        rest
    } else {
        let digits = first.bytes().take_while(u8::is_ascii_digit).count();
        if (1..=9).contains(&digits) && first[digits..].starts_with(['.', ')']) {
            let tail = &first[digits + 1..];
            if tail.is_empty() || tail.starts_with([' ', '\t']) {
                tail
            } else {
                first
            }
        } else {
            first
        }
    };
    let rest = after_marker
        .trim_start()
        .strip_prefix('📋')
        .unwrap_or(after_marker)
        .trim_start();
    let title = if let Some((inner, _)) = rest.strip_prefix("**").and_then(|s| s.split_once("**")) {
        inner.trim().trim_end_matches([':', '.']).trim()
    } else if let Some((inner, _)) = rest.strip_prefix("__").and_then(|s| s.split_once("__")) {
        inner.trim().trim_end_matches([':', '.']).trim()
    } else {
        rest.trim()
    };
    if title.is_empty() {
        "(untitled item)".to_string()
    } else {
        title.to_string()
    }
}

fn log_needs(
    verb: &str,
    negated: &str,
    title: &str,
    path: Option<&Path>,
    line: usize,
    err: Option<&str>,
) {
    match (path, err) {
        (Some(p), None) => log::info!(
            event = "klepsydra.needs.changed",
            title = title,
            file = p.display().to_string(),
            line = line;
            "needs: {verb}"
        ),
        (Some(p), Some(why)) => log::warn!(
            event = "klepsydra.needs.refused",
            title = title,
            file = p.display().to_string(),
            line = line;
            "needs: {negated}: {why}"
        ),
        (None, Some(why)) => log::warn!(
            event = "klepsydra.needs.refused",
            title = title,
            line = line;
            "needs: {negated}: {why}"
        ),
        (None, None) => {}
    }
}

fn mark_done_and_log(
    path: &Path,
    seen: &str,
    block: &str,
    line: usize,
) -> Result<needs::Done, String> {
    let title = item_title(block);
    let result = needs::mark_done(path, seen, block, line);
    log_needs(
        "done",
        "not done",
        &title,
        Some(path),
        line,
        result.as_ref().err().map(String::as_str),
    );
    result
}

fn undo_done_and_log(path: &Path, undo: &needs::Undo) -> Result<String, String> {
    let title = item_title(&undo.block);
    let result = needs::undo_done(path, undo);
    log_needs(
        "undone",
        "not undone",
        &title,
        Some(path),
        undo.at,
        result.as_ref().err().map(String::as_str),
    );
    result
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
    let title = item_title(&block);
    let path = match needs_file(&app) {
        Ok(p) => p,
        Err(why) => {
            log_needs("done", "not done", &title, None, line, Some(&why));
            return Err(why);
        }
    };
    tauri::async_runtime::spawn_blocking(move || mark_done_and_log(&path, &seen, &block, line))
        .await
        .map_err(|e| {
            let why = format!("Could not save the Needs you file: {e}");
            log_needs("done", "not done", &title, None, line, Some(&why));
            why
        })?
}

/// Put back an item marked done from the wall; the file as written.
#[tauri::command]
pub async fn needs_undo(app: AppHandle, undo: needs::Undo) -> Result<String, String> {
    let title = item_title(&undo.block);
    let line = undo.at;
    let path = match needs_file(&app) {
        Ok(p) => p,
        Err(why) => {
            log_needs("undone", "not undone", &title, None, line, Some(&why));
            return Err(why);
        }
    };
    tauri::async_runtime::spawn_blocking(move || undo_done_and_log(&path, &undo))
        .await
        .map_err(|e| {
            let why = format!("Could not save the Needs you file: {e}");
            log_needs("undone", "not undone", &title, None, line, Some(&why));
            why
        })?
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

    #[test]
    fn the_walls_page_is_seen_only_in_a_visible_unminimized_window_of_some_size() {
        assert!(page_seen(1920, 1025, true, false));
        assert!(
            !page_seen(0, 0, true, false),
            "a minimize, as Windows reports it"
        );
        assert!(!page_seen(1920, 0, true, false));
        assert!(!page_seen(0, 1025, true, false));
        assert!(!page_seen(1920, 1025, false, false), "hidden");
        assert!(!page_seen(1920, 1025, true, true), "minimized");
        assert!(!page_seen(1920, 1025, false, true));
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
    fn the_streams_wear_the_cards_density_until_they_have_their_own() {
        let of = |v| streams_of(Some(&prefs(v)));
        assert_eq!(streams_of(None), "auto", "prefs.json unreadable");
        assert_eq!(of(serde_json::json!({})), "auto");
        assert_eq!(
            of(serde_json::json!({ "wall_density": "compact" })),
            "compact"
        );
        for own in DENSITIES {
            let p = serde_json::json!({ "wall_density": "compact", "streams_density": own });
            assert_eq!(of(p), own);
        }
        let bad = serde_json::json!({ "wall_density": "compact", "streams_density": "dense" });
        assert_eq!(
            of(bad),
            "auto",
            "an unknown value is Auto, as the cards' is"
        );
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
    fn the_characters_move_unless_the_saved_choice_is_off() {
        assert!(motion_of(None));
        for (saved, moves) in [
            (serde_json::json!(false), false),
            (serde_json::json!(true), true),
            (serde_json::json!("off"), true),
            (serde_json::json!(null), true),
        ] {
            let p = prefs(serde_json::json!({ "zoom": 2, "character_motion": saved }));
            assert_eq!(motion_of(Some(&p)), moves, "{p:?}");
        }
    }

    #[test]
    fn an_unknown_density_is_refused() {
        let err = density_value("Compact").unwrap_err();
        assert!(err.contains("auto, comfortable, compact"), "{err}");
        assert!(density_value("").is_err());
    }

    #[test]
    fn the_drawers_share_one_width_and_carry_over_the_largest_old_one() {
        assert_eq!(drawer_width_of(None), None);
        assert!(drawer_width_value(319).is_err());
        assert!(drawer_width_value(901).is_err());
        let of = |v| drawer_width_of(Some(&prefs(v)));
        assert_eq!(of(serde_json::json!({})), None);
        for key in OLD_DRAWER_KEYS {
            assert_eq!(of(serde_json::json!({ key: 520 })), Some(520), "{key}");
        }
        let old =
            serde_json::json!({ "needs_width": 520, "ledger_width": 640, "work_width": 4000 });
        assert_eq!(of(old), Some(640), "the largest that is a width");
        let own = serde_json::json!({ DRAWER_KEY: drawer_width_value(400).unwrap(), "ledger_width": 640 });
        assert_eq!(of(own), Some(400), "its own once it is saved");
        assert_eq!(of(serde_json::json!({ DRAWER_KEY: "480" })), None);
    }

    struct TempDir(PathBuf);
    impl TempDir {
        fn new(tag: &str) -> Self {
            let nanos = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos();
            let dir = std::env::temp_dir().join(format!("klepsydra-fleet-{tag}-{nanos}"));
            std::fs::create_dir_all(&dir).unwrap();
            Self(dir)
        }
    }
    impl Drop for TempDir {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn a_new_cards_density_leaves_the_streams_theirs() {
        let dir = TempDir::new("density");
        let path = dir.0.join("prefs.json");
        let save = |d: &str| save_cards_density(&path, density_value(d).unwrap());
        let both = || {
            let p = crate::read_prefs_at(&path);
            (density_of(p.as_ref()), streams_of(p.as_ref()))
        };
        // As the app before #1122 left it: one size for both.
        std::fs::write(&path, r#"{ "zoom": 2, "wall_density": "compact" }"#).unwrap();
        assert_eq!(both(), ("compact", "compact"));
        assert!(save("comfortable"));
        assert_eq!(both(), ("comfortable", "compact"));
        assert!(save("auto"));
        assert_eq!(both(), ("auto", "compact"), "their own is not written over");
        assert_eq!(crate::read_prefs_at(&path).unwrap()["zoom"], 2);

        std::fs::remove_file(&path).unwrap();
        assert!(save("compact"), "no file yet");
        assert_eq!(both(), ("compact", "auto"));

        std::fs::write(&path, "{ not json").unwrap();
        assert!(!save("compact"), "one that cannot be read says so");
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "{ not json");
    }

    #[test]
    fn item_title_extracts_title_and_drops_body() {
        assert_eq!(
            item_title("- 📋 **Keeper face:** private detail\n  nested private line"),
            "Keeper face"
        );
        assert_eq!(item_title("* **One.** detail"), "One");
        assert_eq!(item_title("1. **Two**: detail"), "Two");
        assert_eq!(
            item_title("- 📋 Plain first line\n  nested private line"),
            "Plain first line"
        );
        assert_eq!(item_title("- 📋   "), "(untitled item)");
        assert_eq!(item_title(""), "(untitled item)");
    }

    #[test]
    fn needs_done_and_undo_log_success_and_refusal_without_item_body() {
        use crate::logging::captured;
        captured::start();
        let dir = TempDir::new("needs-log");
        let path = dir.0.join("needs-you.md");
        let secret_body = "SECRET-PRIVATE-BODY-NEVER-LOG-THIS";
        let block = format!(
            "- 📋 **Keeper face:** {secret_body}\n  - nested {secret_body}\n  more {secret_body}"
        );
        let seen = format!("# Needs you\n\n## Today\n- 📋 **First:** ok\n{block}\n");
        std::fs::write(&path, &seen).unwrap();

        let done = mark_done_and_log(&path, &seen, &block, 4).unwrap();
        let after = std::fs::read_to_string(&path).unwrap();
        assert!(!after.contains(secret_body));

        let err = mark_done_and_log(&path, &seen, &block, 4).unwrap_err();
        assert_eq!(err, needs::CHANGED);

        let restored = undo_done_and_log(&path, &done.undo).unwrap();
        assert_eq!(restored, seen);

        let bad_undo = needs::Undo {
            block: "not an item".into(),
            after: None,
            at: 0,
            done: String::new(),
        };
        let undo_err = undo_done_and_log(&path, &bad_undo).unwrap_err();

        let entries = captured::with("file", &path.display().to_string());
        assert_eq!(entries.len(), 4, "{entries:?}");

        assert_eq!(entries[0]["level"], "INFO");
        assert_eq!(entries[0]["message"], "needs: done");
        assert_eq!(entries[0]["title"], "Keeper face");
        assert_eq!(entries[0]["line"], 4);

        assert_eq!(entries[1]["level"], "WARN");
        assert_eq!(entries[1]["message"], format!("needs: not done: {err}"));
        assert_eq!(entries[1]["title"], "Keeper face");
        assert_eq!(entries[1]["line"], 4);

        assert_eq!(entries[2]["level"], "INFO");
        assert_eq!(entries[2]["message"], "needs: undone");
        assert_eq!(entries[2]["title"], "Keeper face");
        assert_eq!(entries[2]["line"], 4);

        assert_eq!(entries[3]["level"], "WARN");
        assert_eq!(
            entries[3]["message"],
            format!("needs: not undone: {undo_err}")
        );
        assert_eq!(entries[3]["line"], 0);

        for entry in &entries {
            let serialized = entry.to_string();
            assert!(
                !serialized.contains(secret_body),
                "item body leaked into log: {serialized}"
            );
        }
    }
}
