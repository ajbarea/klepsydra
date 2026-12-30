//! Split mode: the wall on the left half of its monitor's work area, the
//! `fleet` Windows Terminal window on the right. Off by default; prefs.json
//! remembers the user's choice as `wall_split`, and only an act of theirs
//! writes it: the toggle, both windows snapped into those halves by hand
//! (nothing moves then), or a window moved out of them (both stay where they
//! are). A split that cannot be made, or that a closing window or a changed
//! screen took apart, stays chosen and is tried again: when, is
//! `klepsydra_fleet::splitkeep`'s. Turning it off puts both windows back where
//! they were. The arithmetic is `geometry`'s; the win32 calls here stay thin.

use crate::geometry::Rect;
use klepsydra_fleet::splitkeep::Mode;
#[cfg(windows)]
use klepsydra_fleet::splitkeep::{Act, Host, Keeper, Look, Pair, Turn};
use serde_json::{Map, Value};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::ipc::Channel;

pub const SPLIT_KEY: &str = "wall_split";

/// The wall's note when no Windows Terminal tab is titled `FLEET_TAB`.
#[cfg_attr(not(windows), allow(dead_code))]
pub const NOT_OPEN: &str =
    "The fleet terminal is not open, so nothing moved. Open it with + (New session): Split tries again for a minute.";

/// The note when a Windows Terminal window hides its tabs, so the fleet tab
/// may be among them.
#[cfg_attr(not(windows), allow(dead_code))]
const HIDDEN: &str = "Windows Terminal is hiding its tabs (full screen or focus mode), so the fleet terminal could not be found and nothing moved. Show the tabs: Split tries again for a minute.";

#[cfg(not(windows))]
const WINDOWS_ONLY: &str = "Split mode works on Windows only.";

/// The note for a failed lookup of the fleet terminal.
#[cfg_attr(not(windows), allow(dead_code))]
fn lookup_error(e: crate::jump::JumpError) -> String {
    use klepsydra_fleet::tabs::TabError;
    match e {
        crate::jump::JumpError::Tab(TabError::NoMatch(_)) => NOT_OPEN.to_string(),
        crate::jump::JumpError::Tab(TabError::Hidden) => HIDDEN.to_string(),
        e => e.to_string(),
    }
}

/// The saved choice: on only for a stored `true`; anything else, a missing
/// key or an unreadable prefs.json reads as off.
#[cfg_attr(not(windows), allow(dead_code))]
fn split_of(prefs: Option<&Map<String, Value>>) -> bool {
    prefs
        .and_then(|p| p.get(SPLIT_KEY)?.as_bool())
        .unwrap_or(false)
}

/// When split last went on, None while it is off.
static ON_SINCE: Mutex<Option<Instant>> = Mutex::new(None);

/// Split is now `on`: whether that is a change, and when it goes off, how long
/// it was on.
fn changed(since: &mut Option<Instant>, on: bool, now: Instant) -> Option<Option<Duration>> {
    if since.is_some() == on {
        return None;
    }
    let began = std::mem::replace(since, on.then_some(now));
    Some(began.map(|at| now.saturating_duration_since(at)))
}

/// Which window left the split, how, and how long (ms) after the user's last
/// input: a window that moved long after it was not moved by them.
type Gone<'a> = (&'a str, &'a str, Option<u32>);

/// Log that split went on or off, once a change. `by` says what did it.
#[cfg_attr(not(windows), allow(dead_code))]
fn went(on: bool, by: &str, left: Option<Gone>) {
    use klepsydra_fleet::logfmt::{event, ms, Kv};
    let mut since = ON_SINCE.lock().unwrap_or_else(|e| e.into_inner());
    let Some(was_on) = changed(&mut since, on, Instant::now()) else {
        return;
    };
    drop(since);
    let mut kv: Vec<(&str, Kv)> = vec![("on", on.into()), ("by", by.into())];
    if let Some((window, how, idle)) = left {
        kv.extend([("window", window.into()), ("how", how.into())]);
        kv.extend(idle.map(|ms| ("input_ago_ms", ms.into())));
    }
    kv.extend(was_on.map(|d| ("duration_ms", ms(d).into())));
    let said = format_args!("split: {}, by {by}", if on { "on" } else { "off" });
    let name = "klepsydra.split.changed";
    event(log::Level::Info, module_path!(), name, &kv, said);
}

/// The wall loaded: a saved split is made, or an error off Windows, where the
/// wall hides the toggle. Off the main thread, which placing the wall waits for.
#[tauri::command]
pub async fn get_split_mode(app: tauri::AppHandle) -> Result<(), String> {
    #[cfg(windows)]
    {
        tauri::async_runtime::spawn_blocking(move || {
            // None: prefs.json is there and does not read. A moment later it may.
            let prefs = (0..10).find_map(|n| {
                std::thread::sleep(Duration::from_millis(if n == 0 { 0 } else { 300 }));
                crate::read_prefs(&app)
            });
            let saved = split_of(prefs.as_ref());
            keep_trying(keeper(&app).loaded(saved));
        })
        .await
        .map_err(|e| e.to_string())
    }
    #[cfg(not(windows))]
    {
        let _ = app;
        Err(WINDOWS_ONLY.into())
    }
}

#[cfg(windows)]
static KEEPER: std::sync::OnceLock<Keeper<Desktop>> = std::sync::OnceLock::new();

/// The app's one keeper; made with what the watchers tell it.
#[cfg(windows)]
fn keeper(app: &tauri::AppHandle) -> &'static Keeper<Desktop> {
    KEEPER.get_or_init(|| {
        let to = app.clone();
        win::when_seen(move |seen| match seen {
            win::Event::Left { by_user } => keep_trying(keeper(&to).left(by_user)),
            win::Event::Snapped(pair) => keeper(&to).snapped(pair),
            win::Event::Back => keep_trying(keeper(&to).back()),
        });
        Keeper::new(Desktop(app.clone()))
    })
}

/// Run a turn of trying, if there is one, on a thread of its own.
#[cfg(windows)]
fn keep_trying(turn: Option<Turn>) {
    let (Some(turn), Some(keeper)) = (turn, KEEPER.get()) else {
        return;
    };
    let spawned = std::thread::Builder::new()
        .name("split-try".into())
        .spawn(move || {
            win::physical_pixels();
            keeper.run(turn);
        });
    if let Err(e) = spawned {
        log::warn!(event = "klepsydra.split.not_tried"; "split: not tried again by itself: {e}");
    }
}

/// The two windows, prefs.json and the wall's page, for the keeper.
#[cfg(windows)]
struct Desktop(tauri::AppHandle);

#[cfg(windows)]
impl Desktop {
    fn wall(&self) -> Result<isize, String> {
        use tauri::Manager;
        let wall = self.0.get_webview_window(crate::fleet::WALL);
        let hwnd = wall.ok_or("The wall is not open.")?.hwnd();
        Ok(hwnd.map_err(|e| e.to_string())?.0 as isize)
    }
}

#[cfg(windows)]
impl Host for Desktop {
    fn look(&self) -> Look {
        self.wall().map_or_else(Look::Not, win::look)
    }
    fn place(&self, windows: Option<Pair>) -> Result<(), String> {
        match windows {
            Some((wall, terminal)) => win::split_these(wall, terminal),
            None => win::split(self.wall()?),
        }
    }
    fn hold(&self, (wall, terminal): Pair) {
        win::watch_split(wall, terminal);
    }
    fn put_back(&self) {
        if let Ok(wall) = self.wall() {
            win::unsplit(wall);
        }
    }
    fn watch(&self, chosen: bool) {
        if let Ok(wall) = self.wall() {
            win::watch_for_snap(wall, chosen);
        }
    }
    /// The one place that writes the saved choice: it takes an act of the user.
    fn save(&self, act: Act) -> bool {
        let Desktop(app) = self;
        crate::write_pref(app, SPLIT_KEY, Value::Bool(act.on()))
    }
    fn tell(&self, mode: Mode, by: &str) {
        use tauri::Manager;
        match mode {
            Mode::On | Mode::Off => went(mode == Mode::On, by, None),
            Mode::Trying | Mode::Waiting => {
                let word = mode.word();
                log::info!(event = "klepsydra.split.chosen", mode = word, by = by; "split: chosen, not made yet: {word}, by {by}");
            }
        }
        self.0.state::<Follow>().tell(mode);
    }
    fn failed(&self, why: &str) {
        log::warn!(event = "klepsydra.split.failed"; "split: not made: {why}");
    }
    fn now(&self) -> Instant {
        Instant::now()
    }
    fn pause(&self, how_long: Duration) {
        std::thread::sleep(how_long);
    }
}

/// The wall's end of the split: told what Split is as it changes, and once as
/// it subscribes. One window, the wall, so the newest subscription replaces
/// the last.
#[derive(Default)]
pub struct Follow(Mutex<(Option<Channel<Value>>, Option<&'static str>)>);

impl Follow {
    #[cfg_attr(not(windows), allow(dead_code))]
    fn tell(&self, mode: Mode) {
        let mut to = self.0.lock().unwrap_or_else(|e| e.into_inner());
        to.1 = Some(mode.word());
        let sent = to.0.as_ref().map(|c| c.send(said(mode.word())));
        if let Some(Err(e)) = sent {
            log::warn!(event = "klepsydra.split.not_told"; "split: the wall did not hear that it is {}: {e}", mode.word());
        }
    }
}

fn said(word: &str) -> Value {
    serde_json::json!({ "split": word })
}

#[tauri::command]
pub fn split_subscribe(follow: tauri::State<'_, Follow>, on_message: Channel<Value>) {
    let mut to = follow.0.lock().unwrap_or_else(|e| e.into_inner());
    let now = to.1.unwrap_or(Mode::Off.word());
    let _ = on_message.send(said(now)); // a page that has gone hears the next one
    to.0 = Some(on_message);
}

/// Stop trying and watching before klepsydra exits: Tauri hides every window
/// on its way out, which would read as the wall closed.
pub fn quitting() {
    #[cfg(windows)]
    {
        if let Some(keeper) = KEEPER.get() {
            keeper.stop();
        }
        win::stop_watching();
    }
    went(false, "quitting", None);
}

/// Split (`on`) or put both windows back. The windows and the toggle show it,
/// so words come back only when the choice was not saved, or why no split could
/// be made: it stays chosen then, and is tried again. Off the main thread, as
/// Jump is: UI Automation lists every top-level window, the wall's own among
/// them.
#[tauri::command]
pub async fn set_split_mode(app: tauri::AppHandle, on: bool) -> Result<String, String> {
    #[cfg(windows)]
    {
        tauri::async_runtime::spawn_blocking(move || {
            let (kept, again) = keeper(&app).toggled(on);
            let note = save_note(kept);
            let Some((why, turn)) = again else {
                return Ok(note);
            };
            keep_trying(Some(turn));
            Err(format!("{why} {note}").trim_end().to_string())
        })
        .await
        .map_err(|e| format!("Could not split: {e}"))?
    }
    #[cfg(not(windows))]
    {
        let _ = (app, on);
        Err(WINDOWS_ONLY.into())
    }
}

/// What the wall says after a split or its undoing that worked: nothing, or
/// that prefs.json did not take the choice (`kept` false).
#[cfg_attr(not(windows), allow(dead_code))]
fn save_note(kept: bool) -> String {
    if kept {
        String::new()
    } else {
        "prefs.json could not be saved, so a restart brings Split back as it was before.".into()
    }
}

/// The split's moves in order, as (window, visible frame, stacked under):
/// the wall onto the left half keeping its place in the z-order, then the
/// terminal onto the right half stacked right under the wall, so a window
/// over the terminal cannot cover the right half.
#[cfg_attr(not(windows), allow(dead_code))]
fn moves(
    wall: isize,
    terminal: isize,
    work: crate::geometry::Rect,
) -> [(isize, crate::geometry::Rect, Option<isize>); 2] {
    let (left, right) = crate::geometry::halves(work);
    [(wall, left, None), (terminal, right, Some(wall))]
}

/// A saved placement's show command, without activating: putting a window
/// back must not take the focus from the wall. Maximized has no quiet form.
#[cfg_attr(not(windows), allow(dead_code))]
fn quiet_show(cmd: u32) -> u32 {
    const SHOWNORMAL: u32 = 1;
    const SHOWMINIMIZED: u32 = 2;
    const SHOWNOACTIVATE: u32 = 4;
    const SHOWMINNOACTIVE: u32 = 7;
    match cmd {
        SHOWNORMAL => SHOWNOACTIVATE,
        SHOWMINIMIZED => SHOWMINNOACTIVE,
        other => other,
    }
}

// SetWindowPos flags (winuser.h).
#[cfg_attr(not(windows), allow(dead_code))]
const SWP_NOZORDER: u32 = 0x0004;
#[cfg_attr(not(windows), allow(dead_code))]
const SWP_NOACTIVATE: u32 = 0x0010;
#[cfg_attr(not(windows), allow(dead_code))]
const SWP_NOOWNERZORDER: u32 = 0x0200;

/// The wall moves keeping its place in the z-order, without activating.
#[cfg_attr(not(windows), allow(dead_code))]
fn wall_pos_flags() -> u32 {
    SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER
}

/// The terminal's last move: stacked right under the wall (the wall's handle
/// is hWndInsertAfter), so a window over the terminal cannot cover the right
/// half, still without activating.
#[cfg_attr(not(windows), allow(dead_code))]
fn terminal_pos_flags() -> u32 {
    SWP_NOACTIVATE | SWP_NOOWNERZORDER
}

/// Whether giving back a saved placement shown as `cmd` takes the
/// foreground: only maximized, which has no quiet form.
#[cfg_attr(not(windows), allow(dead_code))]
fn put_back_activates(cmd: u32) -> bool {
    const SHOWMAXIMIZED: u32 = 3;
    quiet_show(cmd) == SHOWMAXIMIZED
}

/// The show command and flags that take a maximized or minimized window to
/// its normal size without activating it, from its current `flags`. A window
/// maximized and then minimized is restored to normal, not maximized.
#[cfg_attr(not(windows), allow(dead_code))]
fn restore_placement(flags: u32) -> (u32, u32) {
    const SW_SHOWNOACTIVATE: u32 = 4;
    const WPF_RESTORETOMAXIMIZED: u32 = 2;
    (SW_SHOWNOACTIVATE, flags & !WPF_RESTORETOMAXIMIZED)
}

/// How far (physical px) an edge may drift from where the split left it and
/// still count as in place: a DPI change rounds an edge by a pixel or two.
#[cfg_attr(not(windows), allow(dead_code))]
const DRIFT_PX: i32 = 4;

/// How far (physical px) a window snapped by hand may sit from its half and
/// still count as in the split: Windows 11 snaps the visible frames edge to
/// edge, but rounds them by a few pixels at some scales.
#[cfg_attr(not(windows), allow(dead_code))]
const SNAP_PX: i32 = 8;

/// Whether visible frame `f` sits on `half`, each edge within `SNAP_PX`.
#[cfg_attr(not(windows), allow(dead_code))]
fn on_half(f: Rect, half: Rect) -> bool {
    [
        (f.x, half.x),
        (f.y, half.y),
        (f.right(), half.right()),
        (f.bottom(), half.bottom()),
    ]
    .iter()
    .all(|(a, b)| (a - b).abs() <= SNAP_PX)
}

/// Whether visible frames `wall` and `terminal` sit as Split places them in
/// `work`: the wall on the left half, the terminal on the right. A reversed or
/// uneven snap is not the split.
#[cfg_attr(not(windows), allow(dead_code))]
fn in_split(work: Rect, wall: Rect, terminal: Rect) -> bool {
    let (left, right) = crate::geometry::halves(work);
    on_half(wall, left) && on_half(terminal, right)
}

/// Whether a settled look at the windows turns split on: the terminal in the
/// split with the wall `now` was not at the last look (`was`), so a layout
/// already there when watching began (or put back by turning split off) never
/// counts. Nor does one that came back with the wall `reopened`, or that
/// Windows made as the screens changed: the user did not snap those. A window
/// the user minimized or maximized out of the split and now restores does.
#[cfg_attr(not(windows), allow(dead_code))]
fn snapped(was: Option<isize>, now: Option<isize>, reopened: bool, same_screens: bool) -> bool {
    now.is_some() && now != was && !reopened && same_screens
}

/// How long after a change of the screens Windows may still move, minimize or
/// maximize windows for it. The tests have their own screens, and wait less.
#[cfg_attr(not(windows), allow(dead_code))]
const STEADY_AFTER: Duration = Duration::from_millis(if cfg!(test) { 2000 } else { 8000 });

/// The screens as last read, and when they last changed. One that went and came
/// back changed too: Windows moves windows both times.
#[cfg_attr(not(windows), allow(dead_code))]
struct Steady<T> {
    seen: T,
    changed: Option<Instant>,
    /// That change has not been seen to settle yet.
    due: bool,
}

#[cfg_attr(not(windows), allow(dead_code))]
impl<T: PartialEq> Steady<T> {
    /// The screens are `seen` at `at`; `announced` when Windows said they
    /// changed. Whether they did.
    fn note(&mut self, seen: T, announced: bool, at: Instant) -> bool {
        let news = announced || seen != self.seen;
        if news {
            self.seen = seen;
            self.changed = Some(at);
            self.due = true;
        }
        news
    }

    /// Whether the last change is [`STEADY_AFTER`] ago.
    fn settled(&self, at: Instant) -> bool {
        self.changed
            .is_none_or(|t| at.saturating_duration_since(t) >= STEADY_AFTER)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[cfg_attr(not(windows), allow(dead_code))]
enum Left {
    Closed,
    Hidden,
    Minimized,
    Maximized,
    Moved,
}

#[derive(Clone, Copy, Debug)]
#[cfg_attr(not(windows), allow(dead_code))]
struct Seen {
    exists: bool,
    visible: bool,
    iconic: bool,
    zoomed: bool,
    /// The visible frame; None when DWM gives none, which says nothing.
    frame: Option<Rect>,
}

/// Whether a window held at `held` has left it, and how. A minimized
/// window's frame sits far off-screen, so the show state is read first.
#[cfg_attr(not(windows), allow(dead_code))]
fn left(held: Rect, seen: Seen) -> Option<Left> {
    let drifted = |f: Rect| {
        [
            (f.x, held.x),
            (f.y, held.y),
            (f.right(), held.right()),
            (f.bottom(), held.bottom()),
        ]
        .iter()
        .any(|(a, b)| (a - b).abs() > DRIFT_PX)
    };
    if !seen.exists {
        Some(Left::Closed)
    } else if seen.iconic {
        Some(Left::Minimized)
    } else if !seen.visible {
        Some(Left::Hidden)
    } else if seen.zoomed {
        Some(Left::Maximized)
    } else if seen.frame.is_some_and(drifted) {
        Some(Left::Moved)
    } else {
        None
    }
}

/// Whether the user took a window out of the split, given how it left. One that
/// closed or was hidden may come back, and as a screen comes, goes or changes
/// size, Windows moves, maximizes and minimizes windows itself: not while one
/// is `dragged`, though.
#[cfg_attr(not(windows), allow(dead_code))]
fn by_user(how: Left, same_screens: bool, dragged: bool) -> bool {
    match how {
        Left::Closed | Left::Hidden => false,
        Left::Minimized | Left::Maximized | Left::Moved => dragged || same_screens,
    }
}

/// How long (ms) after the last key or mouse input a window the user has in
/// front counts as in use.
#[cfg_attr(not(windows), allow(dead_code))]
const IN_USE_MS: u32 = 2000;

/// Whether the user is moving one of `windows` (`dragged`, 0 for none), or has
/// one in `front` and typed or used the mouse just now (`idle`, ms ago).
#[cfg_attr(not(windows), allow(dead_code))]
fn in_use(windows: [isize; 2], dragged: isize, front: isize, idle: Option<u32>) -> bool {
    windows.contains(&dragged)
        || (windows.contains(&front) && idle.is_some_and(|ms| ms < IN_USE_MS))
}

/// How long (ms) ago the tick `last` was at the tick `now`. Ticks wrap after 49
/// days, and an input's may lie a little ahead (GetLastInputInfo).
#[cfg_attr(not(windows), allow(dead_code))]
fn ticks_since(now: u32, last: u32) -> u32 {
    let d = now.wrapping_sub(last);
    if d > u32::MAX / 2 {
        0
    } else {
        d
    }
}

impl Left {
    /// Its word in the log.
    #[cfg_attr(not(windows), allow(dead_code))]
    fn word(self) -> &'static str {
        match self {
            Left::Closed => "closed",
            Left::Hidden => "hidden",
            Left::Minimized => "minimized",
            Left::Maximized => "maximized",
            Left::Moved => "moved",
        }
    }
}

/// Whether to hand the foreground back after showing `moved`: Windows
/// activates a window restored from minimized even with SW_SHOWNOACTIVATE
/// (measured), and one put back maximized takes it too.
#[cfg_attr(not(windows), allow(dead_code))]
fn give_focus_back(before: isize, after: isize, moved: isize) -> bool {
    before != 0 && after == moved && before != moved
}

#[cfg(windows)]
mod win {
    use super::{
        by_user, give_focus_back, in_split, in_use, left, lookup_error, moves, on_half,
        put_back_activates, quiet_show, restore_placement, snapped, terminal_pos_flags,
        ticks_since, wall_pos_flags, Left, Look, Pair, Seen, Steady,
    };
    use crate::geometry::{frame_insets, halves, widen, Insets, Rect};
    use std::sync::Mutex;
    use windows::core::{w, BOOL};
    use windows::Win32::Foundation::{HWND, LPARAM, LRESULT, RECT, WPARAM};
    use windows::Win32::Graphics::Dwm::{DwmGetWindowAttribute, DWMWA_EXTENDED_FRAME_BOUNDS};
    use windows::Win32::Graphics::Gdi::{
        EnumDisplayMonitors, GetMonitorInfoW, MonitorFromWindow, HDC, HMONITOR, MONITORINFO,
        MONITOR_DEFAULTTONEAREST,
    };
    use windows::Win32::System::SystemInformation::GetTickCount;
    use windows::Win32::UI::HiDpi::{
        GetAwarenessFromDpiAwarenessContext, GetThreadDpiAwarenessContext,
        SetThreadDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
        DPI_AWARENESS_PER_MONITOR_AWARE,
    };
    use windows::Win32::UI::Input::KeyboardAndMouse::{GetLastInputInfo, LASTINPUTINFO};
    use windows::Win32::UI::WindowsAndMessaging::{
        CreateWindowExW, DefWindowProcW, DispatchMessageW, GetClassNameW, GetForegroundWindow,
        GetGUIThreadInfo, GetMessageW, GetWindowPlacement, GetWindowRect, IsIconic, IsWindow,
        IsZoomed, KillTimer, RegisterClassW, SendMessageTimeoutW, SetForegroundWindow, SetTimer,
        SetWindowPlacement, SetWindowPos, GUITHREADINFO, GUI_INMOVESIZE, MSG, SET_WINDOW_POS_FLAGS,
        SMTO_ABORTIFHUNG, WINDOWPLACEMENT, WINDOWPLACEMENT_FLAGS, WM_DISPLAYCHANGE, WM_NULL,
        WM_SETTINGCHANGE, WM_TIMER, WNDCLASSW, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_POPUP,
    };

    const HUNG: &str = "The fleet terminal is not responding, so nothing moved.";
    const CLOSED: &str = "The wall is closed.";
    const AWAY: &str = "You minimized or maximized a window, so it was left so.";
    const STILL: &str = "A window stayed maximized or minimized, so both went back.";
    const NOT_AWARE: &str =
        "klepsydra is not per-monitor DPI aware here, so a split would misplace the windows.";
    /// How long (ms) a window has to answer before it counts as hung.
    const ANSWER_MS: u32 = 500;
    /// How long (ms) to wait for the foreground to settle, and how often to look.
    const SETTLE_MS: u64 = 250;
    const SETTLE_STEP_MS: u64 = 5;

    /// Each window's placement from before the split, keyed by handle as an
    /// integer (so this is Send); in memory only. Taken on the way in (kept if
    /// the same window is split again, so a re-split never saves the half it
    /// sits in) and given back on the way out. The lock is held only to
    /// read or change this, never across a call to a window.
    #[derive(Clone, Copy)]
    struct Saved {
        wall: Option<(isize, WINDOWPLACEMENT)>,
        terminal: Option<(isize, WINDOWPLACEMENT)>,
    }

    static SAVED: Mutex<Saved> = Mutex::new(Saved {
        wall: None,
        terminal: None,
    });

    fn saved() -> std::sync::MutexGuard<'static, Saved> {
        SAVED.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn hwnd(raw: isize) -> HWND {
        HWND(raw as *mut core::ffi::c_void)
    }

    fn rect(r: RECT) -> Rect {
        Rect::from_edges(r.left, r.top, r.right, r.bottom)
    }

    /// GetWindowRect and the DWM frame bounds agree only in physical pixels,
    /// which a per-monitor aware thread sees.
    fn per_monitor_aware() -> Result<(), String> {
        let awareness =
            unsafe { GetAwarenessFromDpiAwarenessContext(GetThreadDpiAwarenessContext()) };
        if awareness == DPI_AWARENESS_PER_MONITOR_AWARE {
            Ok(())
        } else {
            Err(NOT_AWARE.into())
        }
    }

    /// Whether `h` answers a no-op message within `ANSWER_MS`: a call that
    /// waits on another process's window would otherwise hang on a hung one.
    fn responds(h: HWND) -> bool {
        let answered = unsafe {
            SendMessageTimeoutW(
                h,
                WM_NULL,
                WPARAM(0),
                LPARAM(0),
                SMTO_ABORTIFHUNG,
                ANSWER_MS,
                None,
            )
        };
        answered.0 != 0
    }

    fn answering(h: HWND) -> Result<(), String> {
        if responds(h) {
            Ok(())
        } else {
            Err(HUNG.into())
        }
    }

    /// A monitor's bounds and its work area (less the taskbar).
    fn monitor(m: HMONITOR) -> Option<(Rect, Rect)> {
        let mut info = MONITORINFO {
            cbSize: std::mem::size_of::<MONITORINFO>() as u32,
            ..Default::default()
        };
        unsafe { GetMonitorInfoW(m, &mut info) }
            .as_bool()
            .then(|| (rect(info.rcMonitor), rect(info.rcWork)))
    }

    /// The work area of the monitor `h` is on.
    fn work_area(h: HWND) -> Result<Rect, String> {
        monitor(unsafe { MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST) })
            .map(|(_, work)| work)
            .ok_or_else(|| "Could not read the wall's monitor.".into())
    }

    /// Every monitor's bounds and work area now.
    type Screens = Vec<(Rect, Rect)>;

    /// What a test takes the screens to be.
    #[cfg(test)]
    static PRETEND: Mutex<Option<Screens>> = Mutex::new(None);

    fn screens() -> Screens {
        #[cfg(test)]
        if let Some(all) = PRETEND.lock().unwrap().clone() {
            return all;
        }
        unsafe extern "system" fn each(m: HMONITOR, _: HDC, _: *mut RECT, to: LPARAM) -> BOOL {
            let all = unsafe { &mut *(to.0 as *mut Screens) };
            all.extend(monitor(m));
            BOOL(1)
        }
        let mut all = Screens::new();
        let to = LPARAM(&mut all as *mut Screens as isize);
        let _ = unsafe { EnumDisplayMonitors(None, None, Some(each), to) };
        all
    }

    /// One for all threads: the watcher that sees the first window Windows moves
    /// ends there, and the next must know the second for Windows' too.
    static SCREENS: Mutex<Option<Steady<Screens>>> = Mutex::new(None);

    /// Read the screens; whether their last change has settled. The first to
    /// find it so looks at the [`KNOWN`] windows: one put away by now that the
    /// user had not put away before the change was put away by Windows, and is
    /// known no more. `KNOWN` is taken inside `SCREENS`, never around it.
    fn read_screens(announced: bool) -> bool {
        let was =
            unsafe { SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) };
        let seen = screens();
        unsafe { SetThreadDpiAwarenessContext(was) };
        let at = std::time::Instant::now();
        let mut last = SCREENS.lock().unwrap_or_else(|e| e.into_inner());
        let last = last.get_or_insert_with(|| Steady {
            seen: seen.clone(),
            changed: None,
            due: false,
        });
        last.note(seen, announced, at);
        let settled = last.settled(at);
        if settled && std::mem::take(&mut last.due) {
            known().retain(|k| k.1 || !sized(hwnd(k.0)));
        }
        settled
    }

    /// The screens have been the same for a while. From the first call on,
    /// Windows' word of a change is heard too, so one that comes and goes
    /// between two calls counts.
    fn same_screens() -> bool {
        static HEARD: std::sync::Once = std::sync::Once::new();
        HEARD.call_once(|| {
            let spawned = std::thread::Builder::new()
                .name("split-screens".into())
                .spawn(hear_screens);
            if let Err(e) = spawned {
                log::warn!(event = "klepsydra.split.screens_unheard"; "split: changes of the screens are not heard: {e}");
            }
        });
        read_screens(false)
    }

    /// The window that hears of the screens, 0 before it is there.
    static EAR: std::sync::atomic::AtomicIsize = std::sync::atomic::AtomicIsize::new(0);

    /// Hold a window that is never shown, for as long as klepsydra runs:
    /// Windows tells top-level windows of a change of the screens
    /// (WM_DISPLAYCHANGE) or of a work area (WM_SETTINGCHANGE), and
    /// message-only ones not.
    fn hear_screens() {
        const SETTLED: usize = 1;
        unsafe extern "system" fn heard(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
            if m == WM_DISPLAYCHANGE || m == WM_SETTINGCHANGE {
                read_screens(m == WM_DISPLAYCHANGE);
                // And once it has settled, before the user does anything more.
                let after = super::STEADY_AFTER.as_millis() as u32 + 50;
                unsafe { SetTimer(Some(h), SETTLED, after, None) };
            } else if m == WM_TIMER {
                let _ = unsafe { KillTimer(Some(h), SETTLED) };
                read_screens(false);
            }
            unsafe { DefWindowProcW(h, m, w, l) }
        }
        let name = w!("klepsydra_split_screens");
        let class = WNDCLASSW {
            lpfnWndProc: Some(heard),
            lpszClassName: name,
            ..Default::default()
        };
        unsafe { RegisterClassW(&class) };
        let (ex, style) = (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, WS_POPUP);
        let made =
            unsafe { CreateWindowExW(ex, name, name, style, 0, 0, 0, 0, None, None, None, None) };
        match made {
            Ok(h) => EAR.store(h.0 as isize, std::sync::atomic::Ordering::SeqCst),
            Err(e) => {
                log::warn!(event = "klepsydra.split.screens_unheard"; "split: changes of the screens are not heard: {e}");
                return;
            }
        }
        let mut msg = MSG::default();
        while unsafe { GetMessageW(&mut msg, None, 0, 0) }.0 > 0 {
            unsafe { DispatchMessageW(&msg) };
        }
    }

    /// The window being dragged or resized on `thread` (0: the foreground's).
    fn dragged(thread: u32) -> isize {
        let mut info = GUITHREADINFO {
            cbSize: std::mem::size_of::<GUITHREADINFO>() as u32,
            ..Default::default()
        };
        let read = unsafe { GetGUIThreadInfo(thread, &mut info) }.is_ok();
        if read && info.flags.contains(GUI_INMOVESIZE) {
            info.hwndMoveSize.0 as isize
        } else {
            0
        }
    }

    /// How long ago (ms) the user last pressed a key or used the mouse.
    pub fn idle_ms() -> Option<u32> {
        let mut last = LASTINPUTINFO {
            cbSize: std::mem::size_of::<LASTINPUTINFO>() as u32,
            ..Default::default()
        };
        unsafe { GetLastInputInfo(&mut last) }
            .as_bool()
            .then(|| ticks_since(unsafe { GetTickCount() }, last.dwTime))
    }

    /// This thread sees every window in physical pixels, whatever the process's
    /// awareness: the frames and work areas compared agree only in those.
    pub fn physical_pixels() {
        unsafe { SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) };
    }

    /// The windows seen at their normal size since the split was last chosen or
    /// taken apart, each with whether the user has minimized or maximized it
    /// since. A try leaves such a one so; one that was so all along is placed.
    static KNOWN: Mutex<Vec<(isize, bool)>> = Mutex::new(Vec::new());

    fn known() -> std::sync::MutexGuard<'static, Vec<(isize, bool)>> {
        KNOWN.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn normal(s: &Seen) -> bool {
        s.exists && s.visible && !s.iconic && !s.zoomed
    }

    /// Whether the user minimized or maximized `h` since then. For a window put
    /// away, asked only once the screens have settled: else Windows may have
    /// done it.
    fn put_away(h: isize) -> bool {
        let is_normal = normal(&seen(hwnd(h)));
        let is_sized = sized(hwnd(h));
        let mut known = known();
        match known.iter_mut().find(|k| k.0 == h) {
            Some(k) => {
                k.1 = is_sized;
                is_sized
            }
            None => {
                if is_normal {
                    known.push((h, false));
                }
                false
            }
        }
    }

    /// Split was chosen or taken apart: from now on, see [`KNOWN`].
    fn chosen_anew(wall: isize) {
        known().retain(|k| normal(&seen(hwnd(k.0))));
        put_away(wall);
        same_screens(); // listening from the first choice on
    }

    /// What a try finds. It leaves a closed wall closed, and see [`KNOWN`].
    pub fn look(wall: isize) -> Look {
        if let Err(e) = per_monitor_aware() {
            return Look::Not(e);
        }
        let w = seen(hwnd(wall));
        if !w.exists || !w.visible {
            return Look::Not(CLOSED.into());
        }
        if !same_screens() {
            return Look::Busy;
        }
        put_away(wall); // known, also while no terminal is open
        match crate::jump::fleet_window_quiet() {
            Ok(terminal) => look_at(wall, terminal),
            Err(e) => Look::Not(lookup_error(e)),
        }
    }

    fn look_at(wall: isize, terminal: isize) -> Look {
        if !same_screens() {
            return Look::Busy; // Windows is moving them, or may be
        }
        let away = [wall, terminal].map(put_away).contains(&true);
        if in_split_now(wall, terminal) {
            Look::InPlace((wall, terminal))
        } else if away {
            Look::Not(AWAY.into())
        } else if !responds(hwnd(terminal)) {
            Look::Not(HUNG.into())
        } else if in_use([wall, terminal], dragged(0), foreground(), idle_ms()) {
            Look::Busy
        } else {
            Look::Free((wall, terminal))
        }
    }

    fn placement(h: HWND) -> Result<WINDOWPLACEMENT, String> {
        answering(h)?;
        let mut wp = WINDOWPLACEMENT {
            length: std::mem::size_of::<WINDOWPLACEMENT>() as u32,
            ..Default::default()
        };
        unsafe { GetWindowPlacement(h, &mut wp) }
            .map_err(|e| format!("Could not read a window's placement: {e}"))?;
        Ok(wp)
    }

    /// The visible frame of `h`: the DWM extended frame bounds.
    fn frame(h: HWND) -> Option<Rect> {
        let mut r = RECT::default();
        unsafe {
            DwmGetWindowAttribute(
                h,
                DWMWA_EXTENDED_FRAME_BOUNDS,
                &mut r as *mut RECT as *mut core::ffi::c_void,
                std::mem::size_of::<RECT>() as u32,
            )
        }
        .ok()?;
        Some(rect(r))
    }

    /// The invisible borders of `h`, as placed now; none when DWM gives no
    /// frame bounds, so the window is placed by its rect alone.
    fn insets(h: HWND) -> Insets {
        let mut window = RECT::default();
        match (unsafe { GetWindowRect(h, &mut window) }.is_ok(), frame(h)) {
            (true, Some(f)) => frame_insets(rect(window), f),
            _ => Insets::default(),
        }
    }

    fn set_rect(h: HWND, r: Rect, after: Option<HWND>, flags: u32) -> Result<(), String> {
        answering(h)?;
        unsafe { SetWindowPos(h, after, r.x, r.y, r.w, r.h, SET_WINDOW_POS_FLAGS(flags)) }
            .map_err(|e| format!("Could not move a window: {e}"))
    }

    fn sized(h: HWND) -> bool {
        unsafe { IsIconic(h).as_bool() || IsZoomed(h).as_bool() }
    }

    /// Put `h`'s visible frame on `visible`. A maximized or minimized window
    /// is first shown normal through its own placement, without activating
    /// it; one that stays so is an error. It moves there once so its borders
    /// are measured at that monitor's DPI, then again widened by them, last
    /// stacked under `under` when given.
    fn place(h: HWND, visible: Rect, under: Option<HWND>) -> Result<(), String> {
        if sized(h) {
            // Restored from minimized, Windows activates it anyway (measured).
            let minimized = unsafe { IsIconic(h) }.as_bool();
            let mut wp = placement(h)?;
            let (show, flags) = restore_placement(wp.flags.0);
            wp.showCmd = show;
            wp.flags = WINDOWPLACEMENT_FLAGS(flags);
            let before = settled_foreground();
            answering(h)?;
            unsafe { SetWindowPlacement(h, &wp) }
                .map_err(|e| format!("Could not restore a window: {e}"))?;
            hand_back(before, h, minimized);
            if sized(h) {
                return Err(STILL.into());
            }
        }
        set_rect(h, visible, None, wall_pos_flags())?;
        let last = widen(visible, insets(h));
        match under {
            Some(wall) => set_rect(h, last, Some(wall), terminal_pos_flags()),
            None => set_rect(h, last, None, wall_pos_flags()),
        }
    }

    fn foreground() -> isize {
        unsafe { GetForegroundWindow() }.0 as isize
    }

    /// The foreground window once it has one: it reads none while activation
    /// passes between windows (a window just minimized hands it on), and a
    /// window restored then takes it with no one to give it back to. None
    /// after `SETTLE_MS` means no window has it.
    fn settled_foreground() -> isize {
        let start = std::time::Instant::now();
        loop {
            let fg = foreground();
            if fg != 0 || start.elapsed() >= std::time::Duration::from_millis(SETTLE_MS) {
                return fg;
            }
            std::thread::sleep(std::time::Duration::from_millis(SETTLE_STEP_MS));
        }
    }

    /// The foreground once `moved` has it, or after `SETTLE_MS`: another
    /// process's window takes it when its own thread gets to it.
    fn taken_by(moved: isize) -> isize {
        let start = std::time::Instant::now();
        loop {
            let fg = foreground();
            if fg == moved || start.elapsed() >= std::time::Duration::from_millis(SETTLE_MS) {
                return fg;
            }
            std::thread::sleep(std::time::Duration::from_millis(SETTLE_STEP_MS));
        }
    }

    /// Give the foreground back to `before` if showing `moved` took it;
    /// `expected` when the show is one that takes it, so it is waited for.
    fn hand_back(before: isize, moved: HWND, expected: bool) {
        let raw = moved.0 as isize;
        let after = if expected {
            taken_by(raw)
        } else {
            foreground()
        };
        if give_focus_back(before, after, raw) && exists(before) {
            let _ = unsafe { SetForegroundWindow(hwnd(before)) };
        }
    }

    /// A placement saved before the split, given back: rcNormalPosition is in
    /// workspace coordinates, so it goes straight to SetWindowPlacement.
    fn put_back(h: HWND, mut wp: WINDOWPLACEMENT) {
        wp.showCmd = quiet_show(wp.showCmd);
        if responds(h) {
            let _ = unsafe { SetWindowPlacement(h, &wp) };
        }
    }

    fn is_terminal(h: HWND) -> bool {
        let mut class = [0u16; 64];
        let n = unsafe { GetClassNameW(h, &mut class) } as usize;
        String::from_utf16_lossy(&class[..n.min(class.len())]) == crate::jump::TERMINAL_CLASS
    }

    fn exists(raw: isize) -> bool {
        unsafe { IsWindow(Some(hwnd(raw))).as_bool() }
    }

    /// Give back what was saved, skipping a window that closed meanwhile (or
    /// a handle now another program's). The foreground goes back to whoever
    /// had it if the terminal took it.
    fn restore(was: Saved, wall: isize) {
        let before = settled_foreground();
        if let Some((raw, wp)) = was.wall {
            if raw == wall && exists(raw) {
                put_back(hwnd(raw), wp);
            }
        }
        if let Some((raw, wp)) = was.terminal {
            if exists(raw) && is_terminal(hwnd(raw)) {
                put_back(hwnd(raw), wp);
                hand_back(before, hwnd(raw), put_back_activates(wp.showCmd));
            }
        }
    }

    fn take() -> Saved {
        let mut s = saved();
        let was = *s;
        *s = Saved {
            wall: None,
            terminal: None,
        };
        was
    }

    pub fn split(wall: isize) -> Result<(), String> {
        // The split's own moves never count as leaving it.
        let generation = watch::disarm();
        per_monitor_aware()?;
        let terminal = crate::jump::fleet_window().map_err(lookup_error)?;
        place_both(generation, wall, terminal)
    }

    /// Split the two windows a look found, leaving the terminal's tab as it is.
    pub fn split_these(wall: isize, terminal: isize) -> Result<(), String> {
        let generation = watch::disarm();
        per_monitor_aware()?;
        place_both(generation, wall, terminal)
    }

    fn place_both(generation: u64, wall: isize, terminal: isize) -> Result<(), String> {
        let (w, t) = (hwnd(wall), hwnd(terminal));
        let work = work_area(w)?;
        // Both read before either is kept, so a failed read keeps nothing.
        let (before_w, before_t) = (placement(w)?, placement(t)?);
        let was = *saved();
        {
            let mut s = saved();
            if s.wall.map(|(h, _)| h) != Some(wall) {
                s.wall = Some((wall, before_w));
            }
            if s.terminal.map(|(h, _)| h) != Some(terminal) {
                s.terminal = Some((terminal, before_t));
            }
        }
        let placed = moves(wall, terminal, work)
            .into_iter()
            .try_for_each(|(h, r, under)| place(hwnd(h), r, under.map(hwnd)));
        if let Err(e) = placed {
            // Half a split is no split: both go back to where they were a moment
            // ago, which after an earlier split is not where they were before it.
            let now = Saved {
                wall: Some((wall, before_w)),
                terminal: Some((terminal, before_t)),
            };
            restore(now, wall);
            *saved() = was;
            return Err(e);
        }
        watch::arm(generation, wall, terminal);
        Ok(())
    }

    pub fn unsplit(wall: isize) {
        watch::disarm();
        restore(take(), wall);
    }

    pub use watch::{when_seen, Event};

    pub fn stop_watching() {
        watch::quit();
    }

    /// While there is no split: watch for the user making it by hand and, while
    /// it is `chosen`, for what [`watch::Chosen`] says.
    pub fn watch_for_snap(wall: isize, chosen: bool) {
        chosen_anew(wall);
        let generation = watch::disarm();
        watch::arm_snap(
            generation,
            wall,
            chosen,
            Box::new(|| crate::jump::fleet_window_quiet().ok()),
        );
    }

    /// Watch windows that stand in the split already, as ones klepsydra placed.
    pub fn watch_split(wall: isize, terminal: isize) {
        let generation = watch::disarm();
        watch::arm(generation, wall, terminal);
    }

    /// Whether `wall` and `terminal` are both shown normal on one monitor, in
    /// the split's halves of its work area.
    fn in_split_now(wall: isize, terminal: isize) -> bool {
        let (w, t) = (seen(hwnd(wall)), seen(hwnd(terminal)));
        if !(normal(&w) && normal(&t)) {
            return false;
        }
        let (Some(fw), Some(ft)) = (w.frame, t.frame) else {
            return false;
        };
        let monitor = |h: isize| unsafe { MonitorFromWindow(hwnd(h), MONITOR_DEFAULTTONEAREST) };
        if monitor(wall) != monitor(terminal) {
            return false;
        }
        work_area(hwnd(wall)).is_ok_and(|work| in_split(work, fw, ft))
    }

    fn seen(h: HWND) -> Seen {
        use windows::Win32::UI::WindowsAndMessaging::IsWindowVisible;
        let exists = exists(h.0 as isize);
        Seen {
            exists,
            visible: exists && unsafe { IsWindowVisible(h) }.as_bool(),
            iconic: exists && unsafe { IsIconic(h) }.as_bool(),
            zoomed: exists && unsafe { IsZoomed(h) }.as_bool(),
            frame: if exists { frame(h) } else { None },
        }
    }

    /// The watcher: while split is on, a thread of its own hooks the two
    /// windows' location, show-state and destroy events (SetWinEventHook, out
    /// of context, so the UI thread never wakes for them) and tells the moment
    /// either leaves its half, and whether the user did it. Each split or
    /// unsplit starts a new generation, which ends the last watcher, so the
    /// app's own moves are never seen as the user's.
    mod watch {
        use super::{
            by_user, dragged, exists, halves, hwnd, idle_ms, in_split_now, is_terminal, left,
            normal, on_half, per_monitor_aware, physical_pixels, put_away, same_screens, saved,
            seen, snapped, work_area, Left, Pair, Rect,
        };
        use std::cell::{Cell, RefCell};
        use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
        use std::sync::{Mutex, OnceLock};
        use windows::core::BOOL;
        use windows::Win32::Foundation::{HWND, LPARAM, WPARAM};
        use windows::Win32::System::Threading::GetCurrentThreadId;
        use windows::Win32::UI::Accessibility::{SetWinEventHook, UnhookWinEvent, HWINEVENTHOOK};
        use windows::Win32::UI::WindowsAndMessaging::{
            EnumWindows, GetMessageW, GetWindowThreadProcessId, KillTimer, PeekMessageW,
            PostQuitMessage, PostThreadMessageW, SetTimer, MSG, PM_NOREMOVE, WM_QUIT, WM_TIMER,
        };

        // WinEvents (winuser.h).
        const EVENT_SYSTEM_MOVESIZEEND: u32 = 0x000B;
        const EVENT_SYSTEM_MINIMIZESTART: u32 = 0x0016;
        const EVENT_OBJECT_DESTROY: u32 = 0x8001;
        const EVENT_OBJECT_SHOW: u32 = 0x8002;
        const EVENT_OBJECT_HIDE: u32 = 0x8003;
        const EVENT_OBJECT_LOCATIONCHANGE: u32 = 0x800B;
        const WINEVENT_OUTOFCONTEXT: u32 = 0;
        const OBJID_WINDOW: i32 = 0;
        const CHILDID_SELF: i32 = 0;
        /// How long (ms) after the split's last move before watching starts:
        /// a window crossing to another DPI resizes itself once more.
        const ARM_AFTER_MS: u64 = 500;

        /// Bumped by every split, unsplit and leave; a watcher whose
        /// generation is not current has nothing to watch.
        static GENERATION: AtomicU64 = AtomicU64::new(0);
        static WATCHER: Mutex<Option<u32>> = Mutex::new(None);
        /// klepsydra is exiting: no watcher starts again (Tauri hides every
        /// window on its way out, which a split watcher would read as closed).
        static QUITTING: AtomicBool = AtomicBool::new(false);

        pub fn quit() {
            QUITTING.store(true, Ordering::SeqCst);
            disarm();
        }

        /// What a watcher sees.
        #[derive(Clone, Copy, Debug, PartialEq, Eq)]
        pub enum Event {
            /// A window left the split, or, with no split made yet, its half.
            Left { by_user: bool },
            /// The user snapped both windows into the split.
            Snapped(Pair),
            /// The wall or a terminal the split waits for shows again.
            Back,
        }

        type OnSeen = Box<dyn Fn(Event) + Send + Sync>;
        static ON_SEEN: OnceLock<OnSeen> = OnceLock::new();

        /// Set once what to do with an [`Event`].
        pub fn when_seen(f: impl Fn(Event) + Send + Sync + 'static) {
            let _ = ON_SEEN.set(Box::new(f));
        }

        fn tell(event: Event) {
            if let Some(f) = ON_SEEN.get() {
                f(event);
            }
        }

        /// How long (ms) both windows must sit still after a move before the
        /// layout is read: a snap animates, and Snap Assist places the second
        /// window a moment after the first.
        const SNAP_SETTLE_MS: u32 = 1000;

        type Find = Box<dyn Fn() -> Option<isize> + Send>;

        /// The windows that stand in their halves: who, the handle, the frame.
        type Stood = Vec<(&'static str, isize, Rect)>;

        /// While the split is chosen but not made: what the user could still take
        /// out of it, and what could come back to it.
        struct Chosen {
            stood: Stood,
            /// The wall or the terminal was closed, minimized or maximized at the
            /// last look.
            missing: bool,
            /// A terminal window showed since then. Its fleet tab may get its
            /// title only later, so it is not asked for one.
            shown: bool,
        }

        impl Chosen {
            fn new(wall: isize, terminal: Option<isize>) -> Self {
                Chosen {
                    stood: stood(wall, terminal),
                    missing: missing(wall, terminal),
                    shown: false,
                }
            }

            /// The windows have sat still: a window the user took out of its
            /// half, or one that came back. Not on the `same_screens`, Windows
            /// may have moved them.
            fn settled(
                &mut self,
                wall: isize,
                terminal: Option<isize>,
                same_screens: bool,
            ) -> Option<Found> {
                let missing = missing(wall, terminal);
                let shown = std::mem::take(&mut self.shown);
                let back = shown || (std::mem::replace(&mut self.missing, missing) && !missing);
                if !same_screens {
                    self.stood = stood(wall, terminal);
                } else if let Some((who, how)) = self.stood.iter().find_map(|(who, h, at)| {
                    let how = left(*at, seen(hwnd(*h)))?;
                    by_user(how, true, false).then_some((*who, how))
                }) {
                    return Some(Found::TakenOut(who, how));
                }
                back.then_some(Found::Back)
            }
        }

        fn missing(wall: isize, terminal: Option<isize>) -> bool {
            let shows = |h| normal(&seen(hwnd(h)));
            !(shows(wall) && terminal.is_some_and(shows))
        }

        fn stood(wall: isize, terminal: Option<isize>) -> Stood {
            let on = |who, h: isize, right: bool| {
                let s = seen(hwnd(h));
                let at = s.frame.filter(|_| s.visible && !s.iconic && !s.zoomed)?;
                let (l, r) = halves(work_area(hwnd(h)).ok()?);
                on_half(at, if right { r } else { l }).then_some((who, h, at))
            };
            let terminal = terminal.and_then(|t| on(TERMINAL, t, true));
            on(WALL, wall, false).into_iter().chain(terminal).collect()
        }

        /// What a settled look finds.
        enum Found {
            Snapped(Pair),
            TakenOut(&'static str, Left),
            Back,
        }

        const WALL: &str = "the wall";
        const TERMINAL: &str = "the fleet terminal";

        struct Snap {
            generation: u64,
            wall: isize,
            /// The fleet terminal, looked up again at a settle when unknown or gone.
            terminal: Option<isize>,
            /// The threads whose windows' events are hooked.
            hooked: Vec<u32>,
            hooks: Vec<HWINEVENTHOOK>,
            /// While the terminal is unknown: a window shown on any thread. A
            /// Windows Terminal window shown, or moved on a thread hooked for
            /// one, starts a settle (a terminal opened and snapped beside a
            /// wall already in place moves no wall). Moves are hooked per
            /// thread only: on every thread they fire for each cursor move.
            any: Vec<HWINEVENTHOOK>,
            /// The terminal in the split with the wall when both were last seen
            /// at their normal size since the watch began: one minimized or closed
            /// after the split was turned off, and shown again, was not snapped.
            was: Option<isize>,
            /// The wall showed at the last look.
            open: bool,
            /// None while split is off.
            chosen: Option<Chosen>,
        }

        thread_local! {
            static SNAP: RefCell<Option<Snap>> = const { RefCell::new(None) };
            static TIMER: Cell<usize> = const { Cell::new(0) };
        }

        /// Hook the move and resize events of the windows on `h`'s thread.
        fn hook_snap(snap: &mut Snap, h: isize) {
            let thread = unsafe { GetWindowThreadProcessId(hwnd(h), None) };
            if thread == 0 || snap.hooked.contains(&thread) {
                return;
            }
            snap.hooked.push(thread);
            // A close (destroy, hide) starts a settle too, which finds the
            // terminal gone and watches every thread for the next one.
            for (min, max) in [
                (EVENT_SYSTEM_MOVESIZEEND, EVENT_SYSTEM_MOVESIZEEND),
                (EVENT_OBJECT_DESTROY, EVENT_OBJECT_HIDE),
                (EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_LOCATIONCHANGE),
            ] {
                let hook = unsafe {
                    SetWinEventHook(
                        min,
                        max,
                        None,
                        Some(on_snap_event),
                        0,
                        thread,
                        WINEVENT_OUTOFCONTEXT,
                    )
                };
                if hook.is_invalid() {
                    log::warn!(
                        event = "klepsydra.split.snap_unwatched";
                        "split: could not hook a window's moves, so a hand-made split is not seen"
                    );
                } else {
                    snap.hooks.push(hook);
                }
            }
        }

        /// Hook, or unhook, windows being shown on every thread, as the
        /// terminal is unknown or known; the Windows Terminal windows open
        /// now have their threads' moves hooked.
        fn watch_any_terminal(snap: &mut Snap) {
            if snap.terminal.is_some() {
                for hook in snap.any.drain(..) {
                    let _ = unsafe { UnhookWinEvent(hook) };
                }
                return;
            }
            if !snap.any.is_empty() {
                return;
            }
            let hook = unsafe {
                SetWinEventHook(
                    EVENT_OBJECT_SHOW,
                    EVENT_OBJECT_SHOW,
                    None,
                    Some(on_any_terminal),
                    0,
                    0,
                    WINEVENT_OUTOFCONTEXT,
                )
            };
            if !hook.is_invalid() {
                snap.any.push(hook);
            }
            for t in open_terminals() {
                hook_snap(snap, t);
            }
        }

        /// The top-level Windows Terminal windows open now.
        fn open_terminals() -> Vec<isize> {
            unsafe extern "system" fn each(h: HWND, found: LPARAM) -> BOOL {
                if is_terminal(h) {
                    let found = unsafe { &mut *(found.0 as *mut Vec<isize>) };
                    found.push(h.0 as isize);
                }
                BOOL(1)
            }
            let mut found: Vec<isize> = Vec::new();
            let _ =
                unsafe { EnumWindows(Some(each), LPARAM(&mut found as *mut Vec<isize> as isize)) };
            found
        }

        /// Start the settle again: each move replaces the same timer.
        fn restart_settle() {
            let id = TIMER.with(|t| t.get());
            let id = unsafe { SetTimer(None, id, SNAP_SETTLE_MS, None) };
            TIMER.with(|t| t.set(id));
        }

        unsafe extern "system" fn on_any_terminal(
            _hook: HWINEVENTHOOK,
            _event: u32,
            h: HWND,
            object: i32,
            child: i32,
            _thread: u32,
            _ms: u32,
        ) {
            if object == OBJID_WINDOW && child == CHILDID_SELF && is_terminal(h) {
                SNAP.with(|s| {
                    if let Ok(mut s) = s.try_borrow_mut() {
                        if let Some(snap) = s.as_mut() {
                            hook_snap(snap, h.0 as isize);
                            if let Some(c) = snap.chosen.as_mut() {
                                c.shown = true;
                            }
                        }
                    }
                });
                restart_settle();
            }
        }

        /// While there is no split, watch the wall and the terminal `find` names.
        /// Once both have sat still for `SNAP_SETTLE_MS` in the split's halves
        /// where they were not at the last look, split is on. While it is
        /// `chosen`, see [`Chosen`]. Ended, like the split watcher, by the next
        /// generation.
        pub fn arm_snap(generation: u64, wall: isize, chosen: bool, find: Find) {
            if QUITTING.load(Ordering::SeqCst) {
                return;
            }
            let spawned = std::thread::Builder::new()
                .name("split-snap".into())
                .spawn(move || run_snap(generation, wall, chosen, find));
            if let Err(e) = spawned {
                log::warn!(event = "klepsydra.split.snap_unwatched"; "split: not watching for a hand-made split: {e}");
            }
        }

        fn run_snap(generation: u64, wall: isize, chosen: bool, find: Find) {
            std::thread::sleep(std::time::Duration::from_millis(ARM_AFTER_MS));
            physical_pixels();
            if let Err(e) = per_monitor_aware() {
                log::warn!(event = "klepsydra.split.snap_unwatched"; "split: not watching for a hand-made split: {e}");
                return;
            }
            let terminal = find();
            let mut snap = Snap {
                generation,
                wall,
                terminal,
                hooked: Vec::new(),
                hooks: Vec::new(),
                any: Vec::new(),
                was: terminal.filter(|t| in_split_now(wall, *t)),
                open: seen(hwnd(wall)).visible,
                chosen: chosen.then(|| Chosen::new(wall, terminal)),
            };
            let mut msg = MSG::default();
            let _ = unsafe { PeekMessageW(&mut msg, None, 0, 0, PM_NOREMOVE) };
            hook_snap(&mut snap, wall);
            if let Some(t) = terminal {
                hook_snap(&mut snap, t);
            }
            watch_any_terminal(&mut snap);
            SNAP.with(|s| *s.borrow_mut() = Some(snap));
            let named = {
                let mut w = watcher();
                let current = GENERATION.load(Ordering::SeqCst) == generation;
                if current {
                    *w = Some(unsafe { GetCurrentThreadId() });
                }
                current
            };
            if named {
                log::debug!(event = "klepsydra.split.watching_snap"; "split: watching for a hand-made split");
                while unsafe { GetMessageW(&mut msg, None, 0, 0) }.0 > 0 {
                    if msg.message == WM_TIMER && msg.hwnd.is_invalid() {
                        settled(&find);
                    }
                }
            }
            let left = SNAP.with(|s| s.borrow_mut().take());
            for hook in left.map(|s| [s.hooks, s.any].concat()).unwrap_or_default() {
                let _ = unsafe { UnhookWinEvent(hook) };
            }
            let timer = TIMER.with(|t| t.replace(0));
            if timer != 0 {
                let _ = unsafe { KillTimer(None, timer) };
            }
            forget_me();
        }

        unsafe extern "system" fn on_snap_event(
            _hook: HWINEVENTHOOK,
            _event: u32,
            h: HWND,
            object: i32,
            child: i32,
            _thread: u32,
            _ms: u32,
        ) {
            if object != OBJID_WINDOW || child != CHILDID_SELF {
                return;
            }
            let raw = h.0 as isize;
            let ours = SNAP.with(|s| {
                s.try_borrow()
                    .ok()
                    .and_then(|s| {
                        s.as_ref().map(|s| {
                            raw == s.wall
                                || s.terminal == Some(raw)
                                || (s.terminal.is_none() && is_terminal(h))
                        })
                    })
                    .unwrap_or(false)
            });
            // A move that comes while `settled` holds the state (if UI Automation
            // pumps sent messages during its lookup) is dropped: the layout is
            // read after the lookup anyway.
            if ours {
                restart_settle();
            }
        }

        /// The windows have sat still: read the layout, and tell when they have
        /// just come into the split, or what [`Chosen`] finds.
        fn settled(find: &Find) {
            let id = TIMER.with(|t| t.replace(0));
            if id != 0 {
                let _ = unsafe { KillTimer(None, id) };
            }
            let fire = SNAP.with(|s| {
                let mut s = s.try_borrow_mut().ok()?;
                let snap = s.as_mut()?;
                if !snap
                    .terminal
                    .is_some_and(|t| exists(t) && is_terminal(hwnd(t)))
                {
                    snap.terminal = find();
                    if let Some(t) = snap.terminal {
                        hook_snap(snap, t);
                    }
                    watch_any_terminal(snap);
                }
                let now = snap.terminal.filter(|t| in_split_now(snap.wall, *t));
                let wall = seen(hwnd(snap.wall));
                let same = same_screens();
                let reopened = wall.visible && !std::mem::replace(&mut snap.open, wall.visible);
                let was = snap.was;
                if normal(&wall) && snap.terminal.is_some_and(|t| normal(&seen(hwnd(t)))) {
                    snap.was = now;
                }
                let chosen = snap.chosen.as_mut();
                if chosen.is_some() && same {
                    // Before the screens change again, and Windows does too.
                    put_away(snap.wall);
                    if let Some(t) = snap.terminal {
                        put_away(t);
                    }
                }
                let found = match now {
                    Some(t) if snapped(was, now, reopened, same) => {
                        Some(Found::Snapped((snap.wall, t)))
                    }
                    // Windows put them back, or the wall opened there.
                    Some(_) if now != was && chosen.is_some() => chosen.map(|c| {
                        (c.missing, c.shown) = (false, false);
                        c.stood = stood(snap.wall, snap.terminal);
                        Found::Back
                    }),
                    _ => chosen.and_then(|c| c.settled(snap.wall, snap.terminal, same)),
                };
                found.map(|f| (snap.generation, f))
            });
            let Some((generation, found)) = fire else {
                return;
            };
            if matches!(found, Found::Back) {
                if GENERATION.load(Ordering::SeqCst) == generation {
                    tell(Event::Back); // and watch on
                }
                return;
            }
            // A split or unsplit that starts now either ends this generation
            // first or comes after it.
            let current = {
                let mut s = saved();
                let current = GENERATION
                    .compare_exchange(
                        generation,
                        generation + 1,
                        Ordering::SeqCst,
                        Ordering::SeqCst,
                    )
                    .is_ok();
                if current {
                    // The user placed them: turning split off puts nothing back.
                    s.wall = None;
                    s.terminal = None;
                }
                current
            };
            unsafe { PostQuitMessage(0) };
            if !current {
                return;
            }
            forget_me();
            match found {
                Found::Snapped(pair) => tell(Event::Snapped(pair)),
                Found::TakenOut(who, how) => {
                    log::info!(
                        event = "klepsydra.split.taken_out", window = who, how = how.word();
                        "split: {who} {} before the split was made, so it is off", how.word()
                    );
                    tell(Event::Left { by_user: true });
                }
                Found::Back => {}
            }
        }

        /// The two windows and where the split left them, on the watcher's
        /// thread, where its hook callback reads them.
        struct Held {
            generation: u64,
            windows: [(&'static str, isize, Rect); 2],
        }

        thread_local! {
            static HELD: RefCell<Option<Held>> = const { RefCell::new(None) };
        }

        fn watcher() -> std::sync::MutexGuard<'static, Option<u32>> {
            WATCHER.lock().unwrap_or_else(|e| e.into_inner())
        }

        /// End any watcher and start a new generation, returned.
        pub fn disarm() -> u64 {
            let generation = GENERATION.fetch_add(1, Ordering::SeqCst) + 1;
            // Posted under the lock: the watcher clears its id under it before
            // exiting, so the id cannot pass to a new thread in between.
            let mut w = watcher();
            if let Some(thread) = w.take() {
                let _ = unsafe { PostThreadMessageW(thread, WM_QUIT, WPARAM(0), LPARAM(0)) };
            }
            drop(w);
            generation
        }

        /// Watch the split `generation` placed, once it has settled.
        pub fn arm(generation: u64, wall: isize, terminal: isize) {
            if QUITTING.load(Ordering::SeqCst) {
                return;
            }
            let spawned = std::thread::Builder::new()
                .name("split-watch".into())
                .spawn(move || run(generation, wall, terminal));
            if let Err(e) = spawned {
                log::warn!(event = "klepsydra.split.unwatched"; "split: not watched, so it will not turn itself off: {e}");
            }
        }

        fn run(generation: u64, wall: isize, terminal: isize) {
            std::thread::sleep(std::time::Duration::from_millis(ARM_AFTER_MS));
            physical_pixels();
            let frame = |h: isize| seen(hwnd(h)).frame;
            let (Some(w), Some(t)) = (frame(wall), frame(terminal)) else {
                if let Some((who, _)) = [(WALL, wall), (TERMINAL, terminal)]
                    .into_iter()
                    .find(|(_, h)| !exists(*h))
                {
                    return leave(generation, who, Left::Closed, false);
                }
                log::warn!(
                    event = "klepsydra.split.unwatched";
                    "split: a window has no frame to watch, so split will not turn itself off"
                );
                return;
            };
            HELD.with(|held| {
                *held.borrow_mut() = Some(Held {
                    generation,
                    windows: [(WALL, wall, w), (TERMINAL, terminal, t)],
                })
            });
            // A queue for WM_QUIT before this thread is named as the watcher.
            let mut msg = MSG::default();
            let _ = unsafe { PeekMessageW(&mut msg, None, 0, 0, PM_NOREMOVE) };
            let mut hooks = Vec::new();
            for h in [wall, terminal] {
                let thread = unsafe { GetWindowThreadProcessId(hwnd(h), None) };
                for (min, max) in [
                    (EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZESTART),
                    (EVENT_OBJECT_DESTROY, EVENT_OBJECT_LOCATIONCHANGE),
                ] {
                    let hook = unsafe {
                        SetWinEventHook(
                            min,
                            max,
                            None,
                            Some(on_event),
                            0,
                            thread,
                            WINEVENT_OUTOFCONTEXT,
                        )
                    };
                    if hook.is_invalid() {
                        log::warn!(event = "klepsydra.split.unwatched"; "split: could not hook a window's events, so split will not turn itself off");
                    } else {
                        hooks.push(hook);
                    }
                }
            }
            let named = {
                let mut w = watcher();
                // A split or unsplit since then leaves this watcher nothing to do.
                let current = GENERATION.load(Ordering::SeqCst) == generation;
                if current {
                    *w = Some(unsafe { GetCurrentThreadId() });
                }
                current
            };
            if named {
                // Moved while settling: it left before the hooks were in.
                check(None);
            }
            if named && hooks.len() == 4 {
                log::debug!(event = "klepsydra.split.watching"; "split: watching both windows");
                while unsafe { GetMessageW(&mut msg, None, 0, 0) }.0 > 0 {}
            }
            for hook in hooks {
                let _ = unsafe { UnhookWinEvent(hook) };
            }
            forget_me();
        }

        /// Clear the watcher's thread id if it is this thread's: a stale id
        /// would have the next disarm post WM_QUIT to whichever thread reuses it.
        fn forget_me() {
            let me = unsafe { GetCurrentThreadId() };
            let mut w = watcher();
            if *w == Some(me) {
                *w = None;
            }
        }

        unsafe extern "system" fn on_event(
            _hook: HWINEVENTHOOK,
            event: u32,
            h: HWND,
            object: i32,
            child: i32,
            _thread: u32,
            _ms: u32,
        ) {
            if object == OBJID_WINDOW && child == CHILDID_SELF {
                check(Some((h.0 as isize, event)));
            }
        }

        /// Whether either window left its half, `event` being the one that
        /// woke the watcher; if so that is told and the watcher ends.
        fn check(event: Option<(isize, u32)>) {
            let gone = HELD.with(|held| {
                // A window call below never pumps messages, but a re-entered
                // callback must not panic across the FFI boundary.
                let held = held.try_borrow().ok()?;
                let held = held.as_ref()?;
                if let Some((h, _)) = event {
                    if !held.windows.iter().any(|(_, w, _)| *w == h) {
                        return None;
                    }
                }
                held.windows.iter().find_map(|(who, w, at)| {
                    let destroyed = event == Some((*w, EVENT_OBJECT_DESTROY));
                    let mut now = seen(hwnd(*w));
                    now.exists &= !destroyed;
                    left(*at, now).map(|how| {
                        let thread = unsafe { GetWindowThreadProcessId(hwnd(*w), None) };
                        let dragged = thread != 0 && dragged(thread) == *w;
                        let user = by_user(how, same_screens(), dragged);
                        (held.generation, *who, how, user)
                    })
                })
            });
            if let Some((generation, who, how, user)) = gone {
                leave(generation, who, how, user);
            }
        }

        /// `who` left the split of `generation`: end this watcher and tell it.
        fn leave(generation: u64, who: &'static str, how: Left, user: bool) {
            // Under the saved placements' lock, so a split that starts now
            // either ends this generation first or saves after the clear.
            let current = {
                let mut s = saved();
                let current = GENERATION
                    .compare_exchange(
                        generation,
                        generation + 1,
                        Ordering::SeqCst,
                        Ordering::SeqCst,
                    )
                    .is_ok();
                if current && user {
                    // Nothing goes back on the next unsplit but what the next
                    // split finds.
                    s.wall = None;
                    s.terminal = None;
                }
                current
            };
            HELD.with(|held| {
                if let Ok(mut held) = held.try_borrow_mut() {
                    *held = None;
                }
            });
            unsafe { PostQuitMessage(0) };
            if !current {
                return;
            }
            forget_me();
            let by = match how {
                _ if user => "a window leaving it",
                Left::Closed | Left::Hidden => "a window closing",
                _ => "a changed screen",
            };
            super::super::went(false, by, Some((who, how.word(), idle_ms())));
            tell(Event::Left { by_user: user });
        }
    }

    #[cfg(test)]
    mod tests {
        use super::*;
        use crate::split::SPLIT_KEY;
        use klepsydra_fleet::splitkeep::{Act, Host, Keeper, Mode};
        use windows::core::w;
        use windows::Win32::UI::WindowsAndMessaging::{
            CreateWindowExW, DestroyWindow, ShowWindow, SW_MINIMIZE, SW_SHOWMAXIMIZED,
            WINDOW_EX_STYLE, WPF_RESTORETOMAXIMIZED, WS_OVERLAPPEDWINDOW,
        };

        /// A top-level window this test made, destroyed when dropped. The
        /// test moves only this window.
        struct Own(HWND);

        impl Drop for Own {
            fn drop(&mut self) {
                let _ = unsafe { DestroyWindow(self.0) };
            }
        }

        /// What the watchers told, in order; tests that arm one take `ONE`
        /// first, since the generation and this are process-wide.
        static TOLD: Mutex<Vec<Event>> = Mutex::new(Vec::new());
        static ONE: Mutex<()> = Mutex::new(());

        /// Alone with the watchers, and with nothing told yet.
        fn alone() -> std::sync::MutexGuard<'static, ()> {
            let one = ONE.lock().unwrap_or_else(|e| e.into_inner());
            physical_pixels();
            watch::when_seen(|e| TOLD.lock().unwrap().push(e));
            TOLD.lock().unwrap().clear();
            one
        }

        const BY_USER: Event = Event::Left { by_user: true };
        const NOT_BY_USER: Event = Event::Left { by_user: false };

        fn throwaway(x: i32) -> Own {
            use windows::Win32::UI::WindowsAndMessaging::SW_SHOWNOACTIVATE;
            let own = Own(unsafe {
                CreateWindowExW(
                    WINDOW_EX_STYLE(0),
                    w!("STATIC"),
                    w!("klepsydra split watch test"),
                    WS_OVERLAPPEDWINDOW,
                    x,
                    120,
                    400,
                    300,
                    None,
                    None,
                    None,
                    None,
                )
            }
            .expect("a throwaway window"));
            unsafe {
                let _ = ShowWindow(own.0, SW_SHOWNOACTIVATE);
            }
            own
        }

        /// What was told within `ms`.
        fn told_within(ms: u64) -> Vec<Event> {
            let start = std::time::Instant::now();
            while start.elapsed() < std::time::Duration::from_millis(ms) {
                if !TOLD.lock().unwrap().is_empty() {
                    // A second time would come right behind the first.
                    std::thread::sleep(std::time::Duration::from_millis(200));
                    break;
                }
                std::thread::sleep(std::time::Duration::from_millis(10));
            }
            std::mem::take(&mut *TOLD.lock().unwrap())
        }

        /// Two windows "split" and watched, then `leave` done to them.
        fn watched(leave: impl FnOnce(HWND, HWND)) -> Vec<Event> {
            let _one = alone();
            let (wall, terminal) = (throwaway(100), throwaway(520));
            let generation = watch::disarm();
            watch::arm(generation, wall.0 .0 as isize, terminal.0 .0 as isize);
            // Past the settle and the hooks going in.
            std::thread::sleep(std::time::Duration::from_millis(1200));
            leave(wall.0, terminal.0);
            let told = told_within(2000);
            watch::disarm();
            told
        }

        fn nudge(h: HWND, dx: i32, dw: i32) {
            let f = frame(h).unwrap();
            let r = widen(Rect::new(f.x + dx, f.y, f.w + dw, f.h), insets(h));
            set_rect(h, r, None, wall_pos_flags()).unwrap();
        }

        #[test]
        fn each_way_of_leaving_is_told_once_with_whose_act_it_was() {
            use windows::Win32::UI::WindowsAndMessaging::SW_HIDE;
            for (case, whose, leave) in [
                (
                    "drag",
                    BY_USER,
                    Box::new(|_, t| nudge(t, 60, 0)) as Box<dyn FnOnce(HWND, HWND)>,
                ),
                ("resize", BY_USER, Box::new(|_, t| nudge(t, 0, -80))),
                (
                    "maximize",
                    BY_USER,
                    Box::new(|_, t| unsafe {
                        let _ = ShowWindow(t, SW_SHOWMAXIMIZED);
                    }),
                ),
                (
                    "minimize",
                    BY_USER,
                    Box::new(|_, t| unsafe {
                        let _ = ShowWindow(t, SW_MINIMIZE);
                    }),
                ),
                (
                    "close",
                    NOT_BY_USER,
                    Box::new(|_, t| unsafe {
                        let _ = DestroyWindow(t);
                    }),
                ),
                ("wall dragged", BY_USER, Box::new(|w, _| nudge(w, -60, 0))),
                (
                    "wall closed (hidden)",
                    NOT_BY_USER,
                    Box::new(|w, _| unsafe {
                        let _ = ShowWindow(w, SW_HIDE);
                    }),
                ),
            ] {
                assert_eq!(watched(leave), [whose], "{case}");
            }
        }

        #[test]
        fn the_split_settling_or_a_moved_back_window_never_turns_it_off() {
            let quiet = [
                (
                    "a no-op move",
                    Box::new(|_, t| nudge(t, 0, 0)) as Box<dyn FnOnce(HWND, HWND)>,
                ),
                ("a DPI rounding", Box::new(|_, t| nudge(t, 2, -1))),
                (
                    "an unsplit before AJ moves",
                    Box::new(|_, t| {
                        watch::disarm();
                        nudge(t, 60, 0);
                    }),
                ),
            ];
            for (case, leave) in quiet {
                assert_eq!(watched(leave), [], "{case}");
            }
            // A window moved by the split itself, before the watch is armed.
            let _one = alone();
            let (wall, terminal) = (throwaway(100), throwaway(520));
            let generation = watch::disarm();
            watch::arm(generation, wall.0 .0 as isize, terminal.0 .0 as isize);
            nudge(terminal.0, 30, 0);
            assert_eq!(told_within(1500), [], "the settle is the split's own");
            watch::disarm();
        }

        /// Two windows, watched for a hand-made split from where `start`
        /// leaves them, then `snap` done to them; what the watcher reported
        /// within 3 s.
        fn snap_watched(
            start: impl FnOnce(HWND, HWND),
            snap: impl FnOnce(HWND, HWND),
        ) -> Vec<Event> {
            let _one = alone();
            snap_seen(start, snap)
        }

        /// `snap_watched` for a test that is `alone` already.
        fn snap_seen(start: impl FnOnce(HWND, HWND), snap: impl FnOnce(HWND, HWND)) -> Vec<Event> {
            let (wall, terminal) = (throwaway(100), throwaway(520));
            start(wall.0, terminal.0);
            let t = terminal.0 .0 as isize;
            let generation = watch::disarm();
            watch::arm_snap(
                generation,
                wall.0 .0 as isize,
                false,
                Box::new(move || Some(t)),
            );
            std::thread::sleep(std::time::Duration::from_millis(1200));
            snap(wall.0, terminal.0);
            let told = told_within(3000);
            watch::disarm();
            told
        }

        fn into_halves(w: HWND, t: HWND) {
            let (l, r) = halves(work_area(w).unwrap());
            place(w, l, None).unwrap();
            place(t, r, None).unwrap();
        }

        #[test]
        fn snapping_both_windows_into_the_split_turns_it_on_once_moving_nothing() {
            let got = snap_watched(|_, _| {}, into_halves);
            assert!(
                matches!(got[..], [Event::Snapped((_, t))] if t != 0),
                "turned on once, with the terminal it found: {got:?}"
            );
        }

        /// A Windows Terminal-class window on a thread of its own, pumping
        /// messages until told to stop: a terminal the watcher's hooks on the
        /// wall's thread cannot see.
        fn terminal_on_its_own_thread() -> (isize, std::thread::JoinHandle<()>, u32) {
            use std::sync::mpsc;
            use windows::core::w;
            use windows::Win32::Foundation::{LPARAM, LRESULT, WPARAM};
            use windows::Win32::UI::WindowsAndMessaging::{
                DefWindowProcW, DispatchMessageW, GetMessageW, RegisterClassW, TranslateMessage,
                MSG, SW_SHOWNOACTIVATE, WNDCLASSW,
            };
            unsafe extern "system" fn proc_(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
                unsafe { DefWindowProcW(h, m, w, l) }
            }
            let (tx, rx) = mpsc::channel();
            let owner = std::thread::spawn(move || {
                let class = WNDCLASSW {
                    lpfnWndProc: Some(proc_),
                    lpszClassName: w!("CASCADIA_HOSTING_WINDOW_CLASS"),
                    ..Default::default()
                };
                unsafe { RegisterClassW(&class) };
                let h = unsafe {
                    CreateWindowExW(
                        WINDOW_EX_STYLE(0),
                        w!("CASCADIA_HOSTING_WINDOW_CLASS"),
                        w!("klepsydra snap test terminal"),
                        WS_OVERLAPPEDWINDOW,
                        900,
                        200,
                        400,
                        300,
                        None,
                        None,
                        None,
                        None,
                    )
                }
                .expect("a terminal-class window");
                unsafe {
                    let _ = ShowWindow(h, SW_SHOWNOACTIVATE);
                }
                let me = unsafe { windows::Win32::System::Threading::GetCurrentThreadId() };
                tx.send((h.0 as isize, me)).unwrap();
                let mut msg = MSG::default();
                while unsafe { GetMessageW(&mut msg, None, 0, 0) }.0 > 0 {
                    unsafe {
                        let _ = TranslateMessage(&msg);
                        DispatchMessageW(&msg);
                    }
                }
                let _ = unsafe { DestroyWindow(h) };
            });
            let (h, thread) = rx.recv().unwrap();
            (h, owner, thread)
        }

        #[test]
        fn a_terminal_found_only_once_it_is_snapped_beside_the_wall_turns_split_on() {
            use std::sync::atomic::{AtomicIsize, Ordering};
            use std::sync::Arc;
            use windows::Win32::Foundation::{LPARAM, WPARAM};
            use windows::Win32::UI::WindowsAndMessaging::{PostThreadMessageW, WM_QUIT};
            let _one = alone();
            let wall = throwaway(100);
            let (l, r) = halves(work_area(wall.0).unwrap());
            place(wall.0, l, None).unwrap();
            let (term, owner, thread) = terminal_on_its_own_thread();
            // The fleet tab is not found until the terminal holds it.
            let found = Arc::new(AtomicIsize::new(0));
            let seen = found.clone();
            let generation = watch::disarm();
            watch::arm_snap(
                generation,
                wall.0 .0 as isize,
                false,
                Box::new(move || Some(seen.load(Ordering::SeqCst)).filter(|h| *h != 0)),
            );
            std::thread::sleep(std::time::Duration::from_millis(1200));
            found.store(term, Ordering::SeqCst);
            place(hwnd(term), r, None).unwrap();
            let got = told_within(4000);
            watch::disarm();
            unsafe {
                let _ = PostThreadMessageW(thread, WM_QUIT, WPARAM(0), LPARAM(0));
            }
            owner.join().unwrap();
            assert_eq!(
                got,
                [Event::Snapped((wall.0 .0 as isize, term))],
                "seen through every thread's hooks"
            );
        }

        #[test]
        fn a_reversed_snap_one_window_alone_or_a_split_already_there_does_not() {
            let none = Vec::<Event>::new();
            assert_eq!(
                snap_watched(|_, _| {}, |w, t| into_halves(t, w)),
                none,
                "reversed"
            );
            assert_eq!(
                snap_watched(
                    |_, _| {},
                    |w, _| {
                        let (l, _) = halves(work_area(w).unwrap());
                        place(w, l, None).unwrap();
                    }
                ),
                none,
                "the wall alone"
            );
            assert_eq!(
                snap_watched(into_halves, |_, t| nudge(t, 3, 0)),
                none,
                "a split already there when watching began (put back by an unsplit)"
            );
        }

        #[test]
        fn windows_that_come_back_into_a_split_turned_off_do_not_turn_it_on() {
            use windows::Win32::UI::WindowsAndMessaging::{SW_HIDE, SW_SHOWNOACTIVATE};
            for (case, away) in [("closed", SW_HIDE), ("minimized", SW_MINIMIZE)] {
                let told = snap_watched(into_halves, |w, _| unsafe {
                    let _ = ShowWindow(w, away);
                    std::thread::sleep(std::time::Duration::from_millis(1500));
                    let _ = ShowWindow(w, SW_SHOWNOACTIVATE);
                });
                assert_eq!(told, [], "the wall {case} and opened again");
            }
            // It was closed as the watch began, and opens in its half.
            let hidden = |w, t| {
                into_halves(w, t);
                let _ = unsafe { ShowWindow(w, SW_HIDE) };
            };
            let told = snap_watched(hidden, |w, _| {
                let _ = unsafe { ShowWindow(w, SW_SHOWNOACTIVATE) };
            });
            assert_eq!(told, [], "the wall opened first");
        }

        #[test]
        fn restoring_the_window_that_was_minimized_out_of_the_split_makes_it_again() {
            use windows::Win32::UI::WindowsAndMessaging::SW_SHOWNOACTIVATE;
            let minimized = |w, t| {
                into_halves(w, t);
                let _ = unsafe { ShowWindow(t, SW_MINIMIZE) };
            };
            let got = snap_watched(minimized, |_, t| {
                let _ = unsafe { ShowWindow(t, SW_SHOWNOACTIVATE) };
            });
            assert!(matches!(got[..], [Event::Snapped(_)]), "{got:?}");
        }

        /// The screens as they are, or with one more.
        struct Pretend;
        impl Pretend {
            fn one_more() -> Self {
                let mut all = screens();
                all.push((Rect::new(9000, 0, 800, 600), Rect::new(9000, 0, 800, 560)));
                *PRETEND.lock().unwrap() = Some(all);
                Self::announce();
                Pretend
            }
            fn ear() -> isize {
                let ear = || EAR.load(std::sync::atomic::Ordering::SeqCst);
                while ear() == 0 {
                    std::thread::sleep(std::time::Duration::from_millis(10));
                }
                ear()
            }
            /// As Windows does, to our own window alone.
            fn announce() {
                use windows::Win32::UI::WindowsAndMessaging::SendMessageW;
                unsafe { SendMessageW(hwnd(Self::ear()), WM_DISPLAYCHANGE, None, None) };
            }
        }
        impl Drop for Pretend {
            fn drop(&mut self) {
                *PRETEND.lock().unwrap() = None;
                // Back to the real ones, and settled, for the next test.
                Self::announce();
                std::thread::sleep(super::super::STEADY_AFTER);
                // The timer, late as a busy machine may be with it.
                let due = || SCREENS.lock().unwrap().as_ref().is_some_and(|s| s.due);
                for _ in 0..300 {
                    if !due() {
                        break;
                    }
                    std::thread::sleep(std::time::Duration::from_millis(10));
                }
            }
        }

        #[test]
        fn a_split_windows_makes_again_while_it_waits_is_told_and_can_be_left() {
            let _one = alone();
            let (wall, terminal) = (throwaway(100), throwaway(520));
            let t = terminal.0 .0 as isize;
            assert!(same_screens());
            let find = Box::new(move || Some(t));
            watch::arm_snap(watch::disarm(), wall.0 .0 as isize, true, find);
            std::thread::sleep(std::time::Duration::from_millis(1200));
            let _more = Pretend::one_more();
            into_halves(wall.0, terminal.0);
            assert_eq!(told_within(1900), [Event::Back], "taken up, nothing saved");
            std::thread::sleep(super::super::STEADY_AFTER);
            nudge(terminal.0, 60, 0);
            assert_eq!(told_within(3000), [BY_USER], "taken out of it");
            watch::disarm();
        }

        #[test]
        fn what_windows_does_to_both_windows_as_the_screens_change_is_not_the_users() {
            let _one = alone();
            let (wall, terminal) = (throwaway(100), throwaway(520));
            let [w, t] = [&wall, &terminal].map(|o| o.0 .0 as isize);
            let ms = std::time::Duration::from_millis;
            assert!(same_screens());
            chosen_anew(w);
            watch::arm(watch::disarm(), w, t);
            std::thread::sleep(ms(1200));
            let more = Pretend::one_more();
            nudge(wall.0, 60, 0);
            assert_eq!(told_within(1000), [NOT_BY_USER], "the first window");
            chosen_anew(w);
            assert_eq!(look_at(w, t), Look::Busy, "no try until that is over");
            // Another watcher, and the second window.
            watch::arm(watch::disarm(), w, t);
            std::thread::sleep(ms(700));
            let _ = unsafe { ShowWindow(terminal.0, SW_MINIMIZE) };
            assert_eq!(told_within(1000), [NOT_BY_USER], "the second window");
            std::thread::sleep(super::super::STEADY_AFTER);
            let after = look_at(w, t);
            assert!(
                !matches!(after, Look::Not(_)),
                "a try may place it: {after:?}"
            );
            // The change is an old one now: the watcher itself saw it settle.
            drop(more);
            place(terminal.0, Rect::new(520, 120, 400, 300), None).unwrap();
            watch::arm(watch::disarm(), w, t);
            std::thread::sleep(ms(1200));
            let _more = Pretend::one_more();
            std::thread::sleep(super::super::STEADY_AFTER + ms(1000));
            assert_eq!(told_within(0), [], "it moved neither");
            let _ = unsafe { ShowWindow(terminal.0, SW_MINIMIZE) };
            assert_eq!(told_within(1000), [BY_USER], "so this is the user's");

            // The screen went and came back before anything read it.
            place(terminal.0, Rect::new(520, 120, 400, 300), None).unwrap();
            watch::arm(watch::disarm(), w, t);
            std::thread::sleep(ms(1200));
            Pretend::announce();
            nudge(wall.0, 60, 0);
            assert_eq!(told_within(1000), [NOT_BY_USER], "a blink");
            watch::disarm();
        }

        #[test]
        fn a_screen_change_forgets_no_window_the_user_put_away_and_blames_them_for_none() {
            let _one = alone();
            let own = [throwaway(100), throwaway(520)];
            let [w, t] = [0, 1].map(|i| own[i].0 .0 as isize);
            let show = |h, how| {
                let _ = unsafe { ShowWindow(hwnd(h), how) };
            };
            let away = || look_at(w, t) == Look::Not(AWAY.into());
            assert!(same_screens());
            chosen_anew(w);
            assert!(!away(), "both known, at their normal size");
            // The user's, seen by the watcher alone, and then a screen change.
            watch::arm_snap(watch::disarm(), w, true, Box::new(move || Some(t)));
            std::thread::sleep(std::time::Duration::from_millis(1200));
            show(w, SW_SHOWMAXIMIZED);
            std::thread::sleep(std::time::Duration::from_millis(1500));
            watch::disarm();
            let more = Pretend::one_more();
            std::thread::sleep(super::super::STEADY_AFTER);
            assert!(away(), "still the user's");
            chosen_anew(w);
            assert!(!away(), "until a click");
            place(own[0].0, Rect::new(100, 120, 400, 300), None).unwrap();
            assert!(!away(), "both known again");
            // Theirs too when no one has looked since the change was over.
            drop(more);
            show(t, SW_MINIMIZE);
            assert!(away(), "long after a change");
            place(own[1].0, Rect::new(520, 120, 400, 300), None).unwrap();
            assert!(!away(), "both known again");
            // Windows', as the screens change.
            let _more = Pretend::one_more();
            show(t, SW_MINIMIZE);
            std::thread::sleep(super::super::STEADY_AFTER);
            assert!(!away(), "not the user's");
        }

        #[test]
        fn the_window_that_hears_of_the_screens_is_one_windows_tells() {
            use windows::Win32::UI::WindowsAndMessaging::{
                GetAncestor, GetDesktopWindow, GA_PARENT,
            };
            let _one = alone();
            same_screens();
            let ear = hwnd(Pretend::ear());
            let parent = unsafe { GetAncestor(ear, GA_PARENT) };
            assert_eq!(
                parent,
                unsafe { GetDesktopWindow() },
                "not a message-only one"
            );
            assert!(!seen(ear).visible);
        }

        #[test]
        fn a_snap_counts_once_a_screen_change_is_over_and_not_as_it_comes() {
            use std::time::Duration;
            let _one = alone();
            let more = std::cell::Cell::new(None);
            for (wait, counts) in [
                (super::super::STEADY_AFTER * 2, true),
                (Duration::ZERO, false),
            ] {
                let got = snap_seen(
                    |_, _| assert!(same_screens()),
                    |w, t| {
                        more.set(Some(Pretend::one_more()));
                        std::thread::sleep(wait);
                        into_halves(w, t);
                    },
                );
                drop(more.take()); // the real screens again, and settled
                assert_eq!(!got.is_empty(), counts, "{wait:?} after: {got:?}");
            }
        }

        #[test]
        fn a_terminal_that_closes_as_the_split_lands_is_told_too() {
            let _one = alone();
            let (wall, terminal) = (throwaway(100), throwaway(520));
            let generation = watch::disarm();
            watch::arm(generation, wall.0 .0 as isize, terminal.0 .0 as isize);
            drop(terminal);
            assert_eq!(told_within(2000), [NOT_BY_USER]);
            watch::disarm();
        }

        #[test]
        fn a_try_leaves_a_window_the_user_minimized_or_maximized_since() {
            let _one = alone();
            for (which, show) in [(0, SW_MINIMIZE), (1, SW_MINIMIZE), (1, SW_SHOWMAXIMIZED)] {
                let own = [throwaway(100), throwaway(520)];
                let [w, t] = [0, 1].map(|i| own[i].0 .0 as isize);
                let left_so = || look_at(w, t) == Look::Not(AWAY.into());
                chosen_anew(w);
                assert!(!left_so(), "both normal");
                let _ = unsafe { ShowWindow(own[which].0, show) };
                assert!(left_so(), "put away since the last look");
                chosen_anew(w);
                assert!(!left_so(), "a click asks for the split as they stand");
            }
        }

        /// A window that answers the first look at it, then hangs for a moment.
        #[test]
        fn a_split_that_fails_halfway_puts_the_wall_back_where_it_just_was() {
            use std::sync::atomic::{AtomicU32, Ordering};
            use windows::Win32::Foundation::{LPARAM, LRESULT, WPARAM};
            use windows::Win32::UI::WindowsAndMessaging::{
                DefWindowProcW, DispatchMessageW, PeekMessageW, RegisterClassW, MSG, PM_REMOVE,
                SW_SHOWNOACTIVATE, WM_NULL, WNDCLASSW,
            };
            static ASKED: AtomicU32 = AtomicU32::new(0);
            unsafe extern "system" fn proc_(h: HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
                if m == WM_NULL && ASKED.fetch_add(1, Ordering::SeqCst) == 1 {
                    std::thread::sleep(std::time::Duration::from_millis(700));
                }
                unsafe { DefWindowProcW(h, m, w, l) }
            }
            let _one = alone();
            let (wall, first) = (throwaway(100), throwaway(520));
            let wall_h = wall.0 .0 as isize;
            take();
            place_both(watch::disarm(), wall_h, first.0 .0 as isize).unwrap();
            watch::disarm();
            let (half, before) = (frame(wall.0), saved().wall.unwrap().1);
            let (tx, rx) = std::sync::mpsc::channel::<isize>();
            let (end, ended) = std::sync::mpsc::channel::<()>();
            let owner = std::thread::spawn(move || {
                let name = w!("klepsydra_split_halfway");
                let class = WNDCLASSW {
                    lpfnWndProc: Some(proc_),
                    lpszClassName: name,
                    ..Default::default()
                };
                unsafe { RegisterClassW(&class) };
                let (ex, style) = (WINDOW_EX_STYLE(0), WS_OVERLAPPEDWINDOW);
                let made = unsafe {
                    CreateWindowExW(
                        ex, name, name, style, 600, 200, 400, 300, None, None, None, None,
                    )
                };
                let own = Own(made.expect("a window"));
                let _ = unsafe { ShowWindow(own.0, SW_SHOWNOACTIVATE) };
                tx.send(own.0 .0 as isize).unwrap();
                while ended.try_recv().is_err() {
                    let mut msg = MSG::default();
                    while unsafe { PeekMessageW(&mut msg, None, 0, 0, PM_REMOVE) }.as_bool() {
                        unsafe { DispatchMessageW(&msg) };
                    }
                    std::thread::sleep(std::time::Duration::from_millis(5));
                }
            });
            let hangs = rx.recv().unwrap();
            let made = place_both(watch::disarm(), wall_h, hangs);
            watch::disarm();
            let (now, kept) = (frame(wall.0), take());
            end.send(()).unwrap();
            owner.join().unwrap();
            assert_eq!(made, Err(HUNG.into()));
            assert_eq!(now, half, "the wall stays in its half");
            let (was, is) = (
                before.rcNormalPosition,
                kept.wall.unwrap().1.rcNormalPosition,
            );
            assert_eq!(
                rect(is),
                rect(was),
                "and Off still puts it back from before the split"
            );
        }

        /// The wall in its half with split chosen and no terminal open, then
        /// `then` done; what was told.
        fn waited(then: impl FnOnce(HWND)) -> Vec<Event> {
            let _one = alone();
            let wall = throwaway(100);
            let (l, _) = halves(work_area(wall.0).unwrap());
            place(wall.0, l, None).unwrap();
            let generation = watch::disarm();
            watch::arm_snap(generation, wall.0 .0 as isize, true, Box::new(|| None));
            std::thread::sleep(std::time::Duration::from_millis(1200));
            then(wall.0);
            let told = told_within(3000);
            watch::disarm();
            told
        }

        #[test]
        fn while_split_waits_the_wall_taken_out_is_the_users_and_a_new_terminal_is_told() {
            use windows::Win32::Foundation::{LPARAM, WPARAM};
            use windows::Win32::UI::WindowsAndMessaging::{
                PostThreadMessageW, SW_HIDE, SW_SHOWNOACTIVATE, WM_QUIT,
            };
            assert_eq!(waited(|w| nudge(w, 60, 0)), [BY_USER], "dragged out");
            assert_eq!(waited(|w| nudge(w, 2, 0)), [], "a rounding");
            let closed = |w| unsafe {
                let _ = ShowWindow(w, SW_HIDE);
            };
            assert_eq!(waited(closed), [], "closed: it may come back");
            let mut opened = None;
            let told = waited(|_| opened = Some(terminal_on_its_own_thread()));
            let (_, owner, thread) = opened.unwrap();
            unsafe {
                let _ = PostThreadMessageW(thread, WM_QUIT, WPARAM(0), LPARAM(0));
            }
            owner.join().unwrap();
            assert_eq!(told, [Event::Back], "a terminal opened");

            // The wall closed beside a terminal that stands elsewhere, and opened.
            let _one = alone();
            let (wall, terminal) = (throwaway(100), throwaway(520));
            closed(wall.0);
            let t = terminal.0 .0 as isize;
            let generation = watch::disarm();
            let find = Box::new(move || Some(t));
            watch::arm_snap(generation, wall.0 .0 as isize, true, find);
            std::thread::sleep(std::time::Duration::from_millis(1200));
            unsafe {
                let _ = ShowWindow(wall.0, SW_SHOWNOACTIVATE);
            }
            assert_eq!(told_within(3000), [Event::Back], "the wall opened");
            watch::disarm();
        }

        /// Two windows of the test's own and a prefs.json of its own.
        struct Bench {
            wall: isize,
            terminal: isize,
            prefs: std::path::PathBuf,
            told: Mutex<Vec<&'static str>>,
        }

        impl Host for Bench {
            fn look(&self) -> Look {
                look_at(self.wall, self.terminal)
            }
            fn place(&self, _: Option<Pair>) -> Result<(), String> {
                split_these(self.wall, self.terminal)
            }
            fn hold(&self, (w, t): Pair) {
                watch_split(w, t);
            }
            fn put_back(&self) {
                unsplit(self.wall);
            }
            fn watch(&self, _: bool) {}
            fn save(&self, act: Act) -> bool {
                let path = &self.prefs;
                crate::write_pref_at(path, SPLIT_KEY, act.on().into())
            }
            fn tell(&self, mode: Mode, _: &str) {
                self.told.lock().unwrap().push(mode.word());
            }
            fn failed(&self, why: &str) {
                assert_eq!(why, HUNG);
            }
            fn now(&self) -> std::time::Instant {
                std::time::Instant::now()
            }
            fn pause(&self, how_long: std::time::Duration) {
                std::thread::sleep(how_long);
            }
        }

        /// #1249: the start of 12-29, with windows of the test's own.
        #[test]
        fn a_terminal_that_hangs_at_the_start_is_split_once_it_answers_and_prefs_keep_it() {
            use std::sync::mpsc;
            use std::time::Duration;
            use windows::Win32::UI::WindowsAndMessaging::{
                DispatchMessageW, PeekMessageW, MSG, PM_REMOVE,
            };
            let _one = alone();
            let nanos = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos();
            let dir = std::env::temp_dir().join(format!("klepsydra-split-{nanos}"));
            std::fs::create_dir_all(&dir).unwrap();
            let prefs = dir.join("prefs.json");
            std::fs::write(&prefs, r#"{"wall_split":true,"zoom":2}"#).unwrap();
            let wall = throwaway(100);
            let (made_tx, made) = mpsc::channel::<isize>();
            let (end, ended) = mpsc::channel::<()>();
            // Its thread answers no message for the first 4 s.
            let owner = std::thread::spawn(move || {
                physical_pixels();
                let own = throwaway(520);
                made_tx.send(own.0 .0 as isize).unwrap();
                std::thread::sleep(Duration::from_secs(4));
                while ended.try_recv().is_err() {
                    let mut msg = MSG::default();
                    while unsafe { PeekMessageW(&mut msg, None, 0, 0, PM_REMOVE) }.as_bool() {
                        unsafe { DispatchMessageW(&msg) };
                    }
                    std::thread::sleep(Duration::from_millis(5));
                }
            });
            let terminal = made.recv().unwrap();
            let wall_h = wall.0 .0 as isize;
            let before = seen(hwnd(wall_h)).frame;
            let keeper = Keeper::new(Bench {
                wall: wall_h,
                terminal,
                prefs: prefs.clone(),
                told: Mutex::default(),
            });
            let saved = || crate::split::split_of(crate::read_prefs_at(&prefs).as_ref());
            assert_eq!(keeper.host().look(), Look::Not(HUNG.into()));
            assert_eq!(seen(hwnd(wall_h)).frame, before, "a look moves nothing");
            let turn = keeper.loaded(saved()).expect("saved on");
            // The test's own thread owns the wall, so it answers for it.
            let done = std::thread::scope(|s| {
                let tries = s.spawn(|| {
                    physical_pixels();
                    keeper.run(turn);
                });
                while !tries.is_finished() {
                    let mut msg = MSG::default();
                    while unsafe { PeekMessageW(&mut msg, None, 0, 0, PM_REMOVE) }.as_bool() {
                        unsafe { DispatchMessageW(&msg) };
                    }
                    std::thread::sleep(Duration::from_millis(5));
                }
                tries.join()
            });
            let made = in_split_now(wall_h, terminal);
            watch::disarm();
            end.send(()).unwrap();
            owner.join().unwrap();
            let kept = saved();
            let _ = std::fs::remove_file(&prefs);
            let _ = std::fs::remove_dir(&dir);
            done.unwrap();
            assert!(kept, "wall_split is still on in prefs.json");
            assert!(made, "both windows stand in their halves");
            assert_eq!(*keeper.host().told.lock().unwrap(), ["trying", "on"]);
        }

        #[test]
        fn a_maximized_then_minimized_window_is_placed_normal_without_the_focus() {
            // The watcher tests' windows come and go; one of them could hold the
            // foreground this test reads.
            let _one = ONE.lock().unwrap_or_else(|e| e.into_inner());
            // As the app's threads are: physical pixels for both rects.
            physical_pixels();
            let own = Own(unsafe {
                CreateWindowExW(
                    WINDOW_EX_STYLE(0),
                    w!("STATIC"),
                    w!("klepsydra split test"),
                    WS_OVERLAPPEDWINDOW,
                    100,
                    100,
                    640,
                    480,
                    None,
                    None,
                    None,
                    None,
                )
            }
            .expect("a throwaway window"));
            let h = own.0;
            unsafe {
                let _ = ShowWindow(h, SW_SHOWMAXIMIZED);
                // Minimize hands the activation to the next window.
                let _ = ShowWindow(h, SW_MINIMIZE);
            }
            let wp = placement(h).unwrap();
            assert!(unsafe { IsIconic(h) }.as_bool(), "minimized");
            assert!(
                wp.flags.contains(WPF_RESTORETOMAXIMIZED),
                "it would restore maximized"
            );
            // Read once activation has passed on: mid-handoff it reads none.
            let before = hwnd(settled_foreground());
            assert!(!before.is_invalid(), "a window has the foreground");
            assert_ne!(before, h);
            let (left, _) = halves(work_area(h).unwrap());
            let target = Rect::new(left.x + 40, left.y + 40, 720, 520);
            place(h, target, None).unwrap();
            assert!(!sized(h), "neither minimized nor maximized");
            assert_eq!(frame(h), Some(target), "the visible frame is on the target");
            let after = unsafe { GetForegroundWindow() };
            assert_ne!(after, h, "placing it never activated it");
            assert_eq!(after, before);
        }

        #[test]
        fn a_window_that_stops_answering_is_refused_within_a_second() {
            use std::sync::mpsc;
            use std::time::{Duration, Instant};
            use windows::Win32::UI::WindowsAndMessaging::{PeekMessageW, MSG, PM_REMOVE};
            let (made_tx, made) = mpsc::channel::<isize>();
            let (go, go_rx) = mpsc::channel::<()>();
            // A window whose thread stops pumping messages until told to go:
            // hung, to every other thread.
            let owner = std::thread::spawn(move || {
                let h = unsafe {
                    CreateWindowExW(
                        WINDOW_EX_STYLE(0),
                        w!("STATIC"),
                        w!("klepsydra hung test"),
                        WS_OVERLAPPEDWINDOW,
                        100,
                        100,
                        320,
                        240,
                        None,
                        None,
                        None,
                        None,
                    )
                }
                .expect("a throwaway window");
                made_tx.send(h.0 as isize).unwrap();
                let _ = go_rx.recv();
                let mut msg = MSG::default();
                while unsafe { PeekMessageW(&mut msg, None, 0, 0, PM_REMOVE) }.as_bool() {}
                let _ = unsafe { DestroyWindow(h) };
            });
            let raw = made.recv().unwrap();
            let (done_tx, done) = mpsc::channel();
            std::thread::spawn(move || {
                let h = hwnd(raw);
                let t = Instant::now();
                let read = placement(h).err();
                let read_in = t.elapsed();
                let t = Instant::now();
                let moved = set_rect(h, Rect::new(0, 0, 200, 200), None, wall_pos_flags()).err();
                let _ = done_tx.send((read, read_in, moved, t.elapsed()));
            });
            let got = done.recv_timeout(Duration::from_secs(5));
            go.send(()).unwrap();
            owner.join().unwrap();
            let (read, read_in, moved, moved_in) =
                got.expect("both calls to a hung window return within 5 s");
            let second = Duration::from_millis(1000);
            assert_eq!(read.as_deref(), Some(HUNG), "reading its placement");
            assert!(read_in < second, "read refused in {read_in:?}");
            assert_eq!(moved.as_deref(), Some(HUNG), "moving it");
            assert!(moved_in < second, "move refused in {moved_in:?}");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_split_that_worked_says_only_that_it_was_not_saved() {
        assert_eq!(save_note(true), "");
        assert!(save_note(false).starts_with("prefs.json could not be saved"));
    }

    #[test]
    fn a_hand_made_split_is_the_wall_left_and_the_terminal_right_within_a_few_pixels() {
        let work = Rect::new(0, 0, 2560, 1392);
        let (l, r) = crate::geometry::halves(work);
        assert!(in_split(work, l, r), "exactly on the halves");
        let off = |f: Rect, dx: i32, dw: i32| Rect::new(f.x + dx, f.y, f.w + dw, f.h);
        assert!(
            in_split(work, off(l, 0, -7), off(r, 7, -7)),
            "a snap's rounding"
        );
        assert!(!in_split(work, r, l), "reversed");
        let sixty = (work.w * 3) / 5;
        assert!(
            !in_split(
                work,
                Rect::new(0, 0, sixty, work.h),
                Rect::new(sixty, 0, work.w - sixty, work.h)
            ),
            "60/40"
        );
        assert!(
            !in_split(work, l, off(r, 40, -40)),
            "the terminal not to the edge"
        );
        assert!(
            !in_split(work, Rect::new(0, 0, l.w, 700), r),
            "the wall half height"
        );
        let second = Rect::new(-1920, 0, 1920, 1040);
        let (sl, sr) = crate::geometry::halves(second);
        assert!(in_split(second, sl, sr), "on a monitor left of the primary");
        assert!(!in_split(work, sl, sr), "halves of another monitor");
    }

    #[test]
    fn only_coming_into_the_split_turns_it_on() {
        let (t, new) = (Some(1), Some(2));
        assert!(snapped(None, t, false, true), "snapped into it");
        assert!(snapped(t, new, false, true), "with another terminal");
        assert!(
            !snapped(t, t, false, true),
            "already there when watching began"
        );
        assert!(!snapped(None, None, false, true));
        assert!(!snapped(t, None, false, true), "left it");
        assert!(!snapped(None, t, true, true), "the wall opened there");
        assert!(!snapped(None, t, false, false), "Windows put them there");
    }

    #[test]
    fn a_change_of_the_screens_is_one_until_it_has_been_there_a_while() {
        let start = Instant::now();
        let at = |n: u32| start + STEADY_AFTER * n / 4;
        let mut s = Steady {
            seen: 1,
            changed: None,
            due: false,
        };
        assert!(!s.note(1, false, at(0)) && s.settled(at(0)));
        assert!(s.note(2, false, at(1)));
        assert!(!s.settled(at(4)), "Windows may still move windows");
        assert!(s.settled(at(5)), "what moves next is the user's");
        assert!(!s.note(2, false, at(5)) && s.settled(at(5)));
        assert!(s.note(1, false, at(6)) && s.note(2, false, at(8)));
        assert!(!s.settled(at(11)), "one that came back changed too");
        assert!(s.settled(at(12)));
        assert!(s.note(2, true, at(13)), "it blinked, unseen but announced");
        assert!(!s.settled(at(16)));
    }

    fn prefs(v: Value) -> Map<String, Value> {
        v.as_object().cloned().unwrap()
    }

    #[test]
    fn split_is_off_unless_saved_on() {
        assert!(!split_of(None), "prefs.json unreadable");
        assert!(!split_of(Some(&prefs(serde_json::json!({})))));
        for bad in [
            serde_json::json!("true"),
            serde_json::json!(1),
            serde_json::json!("on"),
            Value::Null,
            serde_json::json!({ "on": true }),
        ] {
            let p = prefs(serde_json::json!({ "wall_split": bad }));
            assert!(!split_of(Some(&p)), "{bad} reads as off");
        }
    }

    #[test]
    fn a_saved_choice_reads_back() {
        for on in [true, false] {
            // As write_pref stores it, beside the other prefs.
            let mut p = prefs(serde_json::json!({ "zoom": 2, "wall_density": "compact" }));
            p.insert(SPLIT_KEY.into(), Value::Bool(on));
            let text = Value::Object(p).to_string();
            let back: Value = serde_json::from_str(&text).unwrap();
            assert_eq!(split_of(back.as_object()), on);
        }
    }

    #[test]
    fn the_terminal_goes_under_the_wall_and_neither_activates() {
        let t = terminal_pos_flags();
        assert_eq!(t & SWP_NOZORDER, 0, "its z-order is set, after the wall");
        assert_ne!(t & SWP_NOACTIVATE, 0);
        assert_ne!(t & SWP_NOOWNERZORDER, 0);
        let w = wall_pos_flags();
        assert_ne!(w & SWP_NOZORDER, 0, "the wall keeps its place");
        assert_ne!(w & SWP_NOACTIVATE, 0);
    }

    #[test]
    fn restoring_shows_normal_without_activating_or_maximizing() {
        const WPF_SETMINPOSITION: u32 = 1;
        const WPF_RESTORETOMAXIMIZED: u32 = 2;
        const SW_SHOWNOACTIVATE: u32 = 4;
        assert_eq!(restore_placement(0), (SW_SHOWNOACTIVATE, 0), "maximized");
        assert_eq!(
            restore_placement(WPF_RESTORETOMAXIMIZED),
            (SW_SHOWNOACTIVATE, 0),
            "maximized then minimized comes back normal"
        );
        assert_eq!(
            restore_placement(WPF_RESTORETOMAXIMIZED | WPF_SETMINPOSITION),
            (SW_SHOWNOACTIVATE, WPF_SETMINPOSITION),
            "other flags are kept"
        );
    }

    #[test]
    fn only_a_window_put_back_maximized_is_waited_on_for_the_focus() {
        // SW_HIDE, SW_SHOWNORMAL, SW_SHOWMINIMIZED, SW_SHOWMAXIMIZED, SW_SHOWNOACTIVATE.
        for (cmd, takes) in [(0, false), (1, false), (2, false), (3, true), (4, false)] {
            assert_eq!(put_back_activates(cmd), takes, "show command {cmd}");
        }
    }

    #[test]
    fn each_lookup_failure_has_its_own_note() {
        use crate::jump::JumpError;
        use klepsydra_fleet::tabs::TabError;
        assert_eq!(
            lookup_error(JumpError::Tab(TabError::NoMatch("x".into()))),
            NOT_OPEN
        );
        assert_eq!(lookup_error(JumpError::Tab(TabError::Hidden)), HIDDEN);
        assert!(HIDDEN.contains("Split"), "said for split, not for Jump");
        let two = lookup_error(JumpError::Tab(TabError::ManyFixed("t".into(), 2)));
        assert!(two.contains("Close all but one"), "{two}");
        assert_eq!(
            lookup_error(JumpError::Failed("Could not start UI Automation: x".into())),
            "Could not start UI Automation: x"
        );
    }

    #[test]
    fn the_focus_goes_back_only_from_a_window_that_took_it() {
        let (wall, terminal, other) = (1, 2, 3);
        assert!(give_focus_back(wall, terminal, terminal));
        assert!(give_focus_back(other, terminal, terminal));
        assert!(
            !give_focus_back(terminal, terminal, terminal),
            "it had it before"
        );
        assert!(!give_focus_back(wall, wall, terminal));
        assert!(
            !give_focus_back(wall, other, terminal),
            "someone else took it"
        );
        assert!(!give_focus_back(0, terminal, terminal), "no window had it");
    }

    #[test]
    fn the_wall_takes_the_left_and_the_terminal_goes_right_under_it() {
        use crate::geometry::{halves, Rect};
        let work = Rect::new(-1920, 40, 1921, 1000);
        let (left, right) = halves(work);
        let (wall, terminal) = (10, 20);
        assert_eq!(
            moves(wall, terminal, work),
            [(wall, left, None), (terminal, right, Some(wall))],
            "the wall keeps its place in the z-order; the terminal is stacked under it"
        );
    }

    #[test]
    fn split_is_logged_only_when_it_changes_with_how_long_it_was_on() {
        let (mut since, t) = (None, Instant::now());
        let at = |s| t + Duration::from_secs(s);
        assert_eq!(changed(&mut since, false, t), None, "off at the start");
        assert_eq!(changed(&mut since, true, at(1)), Some(None));
        assert_eq!(changed(&mut since, true, at(2)), None, "the wall reloaded");
        let on_for = Some(Some(Duration::from_secs(4)));
        assert_eq!(changed(&mut since, false, at(5)), on_for);
        assert_eq!(changed(&mut since, false, at(6)), None, "off twice");
    }

    fn seen(frame: Rect) -> Seen {
        Seen {
            exists: true,
            visible: true,
            iconic: false,
            zoomed: false,
            frame: Some(frame),
        }
    }

    #[test]
    fn a_window_leaves_by_closing_hiding_sizing_or_moving_past_the_drift() {
        let held = Rect::new(960, 0, 960, 1040);
        assert_eq!(left(held, seen(held)), None);
        for (dx, dy, dw, dh) in [
            (DRIFT_PX, 0, 0, 0),
            (0, -DRIFT_PX, 0, DRIFT_PX),
            (0, 0, -DRIFT_PX, 0),
        ] {
            let r = Rect::new(held.x + dx, held.y + dy, held.w + dw, held.h + dh);
            assert_eq!(left(held, seen(r)), None, "within {DRIFT_PX} px: {r:?}");
        }
        for r in [
            Rect::new(held.x + DRIFT_PX + 1, held.y, held.w, held.h),
            Rect::new(held.x, held.y, held.w - DRIFT_PX - 1, held.h),
            Rect::new(held.x, held.y + 300, held.w, held.h),
            Rect::new(-1920, 0, 960, 1040),
        ] {
            assert_eq!(left(held, seen(r)), Some(Left::Moved), "{r:?}");
        }
        let far = Some(Rect::new(-32000, -32000, 160, 28));
        let s = seen(held);
        assert_eq!(
            left(
                held,
                Seen {
                    exists: false,
                    frame: None,
                    ..s
                }
            ),
            Some(Left::Closed)
        );
        assert_eq!(
            left(
                held,
                Seen {
                    iconic: true,
                    frame: far,
                    ..s
                }
            ),
            Some(Left::Minimized),
            "not Moved: the show state first"
        );
        assert_eq!(
            left(
                held,
                Seen {
                    visible: false,
                    ..s
                }
            ),
            Some(Left::Hidden)
        );
        assert_eq!(
            left(
                held,
                Seen {
                    zoomed: true,
                    frame: Some(Rect::new(-8, -8, 1936, 1056)),
                    ..s
                }
            ),
            Some(Left::Maximized)
        );
        assert_eq!(
            left(held, Seen { frame: None, ..s }),
            None,
            "no frame says nothing"
        );
    }

    #[test]
    fn only_a_window_the_user_took_out_counts_as_their_act() {
        for how in [Left::Moved, Left::Maximized, Left::Minimized] {
            assert!(by_user(how, true, false), "{how:?}");
            assert!(
                !by_user(how, false, false),
                "{how:?} as a screen came or went is Windows' doing"
            );
            assert!(by_user(how, false, true), "{how:?} in a drag");
        }
        for how in [Left::Closed, Left::Hidden] {
            assert!(!by_user(how, true, false), "{how:?}: it may come back");
        }
    }

    #[test]
    fn a_window_is_in_use_while_it_is_dragged_or_in_front_with_input_just_now() {
        let (wall, terminal, other) = (1, 2, 3);
        let both = [wall, terminal];
        assert!(in_use(both, 0, terminal, Some(0)), "typing in the terminal");
        assert!(in_use(both, 0, wall, Some(IN_USE_MS - 1)), "a short pause");
        assert!(!in_use(both, 0, wall, Some(IN_USE_MS)), "paused");
        assert!(!in_use(both, 0, other, Some(0)), "typing elsewhere");
        assert!(!in_use(both, 0, 0, Some(0)), "no window in front");
        assert!(in_use(both, wall, other, None), "held still in a drag");
        assert!(!in_use(both, other, other, Some(0)), "another one dragged");
        assert!(!in_use(both, 0, wall, None), "Windows does not say");
    }

    #[test]
    fn the_time_since_an_input_holds_as_the_ticks_wrap_or_run_ahead() {
        assert_eq!(ticks_since(5_000, 3_000), 2_000);
        assert_eq!(ticks_since(500, u32::MAX - 499), 1_000);
        assert_eq!(ticks_since(3_000, 3_016), 0, "an input a tick ahead");
    }

    #[test]
    fn putting_a_window_back_never_activates_it() {
        assert_eq!(quiet_show(1), 4, "normal shows without activating");
        assert_eq!(quiet_show(2), 7, "minimized stays inactive");
        assert_eq!(quiet_show(3), 3, "maximized has no quiet form");
        assert_eq!(quiet_show(4), 4);
    }
}
