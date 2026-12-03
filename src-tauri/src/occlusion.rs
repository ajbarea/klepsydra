//! Whether other windows cover the wall completely (#388). WebView2 never
//! learns this on its own: a wall buried under other windows kept decoding
//! its idle loop and drawing its clock. The page is told (fleet.rs
//! CoveredFeed) and rests those, but keeps painting: hiding it, as a close or
//! minimize does (fleet.rs page_shown), would leave a blank window wherever
//! Windows still draws a covered one (taskbar thumbnails, Alt+Tab, Task View,
//! a translucent window over it) and on every wrong guess. This
//! follows Chromium's own Windows occlusion tracker: a window covers what lies
//! under its rectangle when it is visible, not minimized, not cloaked, not
//! click-through, not a tool window (the taskbar aside), not a popup (the
//! taskbar, Chromium's windows, a popup with a title bar, and a full-screen
//! popup with the keyboard that composition does not draw, a game or video,
//! aside), and fully opaque; the wall is covered when those windows, front
//! to back down to the wall, leave none of its page on any monitor.
//!
//! A move or resize in progress and a call that fails count as seen. A window
//! drawn by composition that is translucent (an acrylic terminal) counts as a
//! cover, as in Chromium: that costs a paused loop the reader can see through
//! it, never a blank window. A cover the tracker misses only leaves the loop
//! playing, as before.

// The arithmetic is tested on every platform; only Windows watches windows.
#![cfg_attr(not(windows), allow(dead_code))]

use crate::geometry::Rect;

/// What decides whether a window can hide what lies under it, as Chromium's
/// IsWindowVisibleAndFullyOpaque reads it.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Facts {
    pub visible: bool,
    pub minimized: bool,
    /// WS_EX_TRANSPARENT: clicks fall through it.
    pub click_through: bool,
    /// WS_EX_TOOLWINDOW: floating, off the taskbar and Alt+Tab.
    pub tool: bool,
    /// WS_POPUP: menus, tooltips, toasts.
    pub popup: bool,
    /// The taskbar, which covers its strip although it is a tool popup.
    pub taskbar: bool,
    /// A Chromium window (class Chrome_WidgetWin_*: Chrome, Edge, VS Code,
    /// Electron apps), whose main windows are popups.
    pub chromium: bool,
    /// WS_CAPTION: a popup with a title bar is a framed main window (a Store
    /// app's ApplicationFrameWindow); menus and tooltips have none.
    pub framed: bool,
    /// WS_EX_NOREDIRECTIONBITMAP: drawn by composition, maybe translucent
    /// (Windows' own overlays: Alt+Tab, the emoji and clipboard panels).
    pub composed: bool,
    /// The window fills its whole monitor.
    pub fullscreen: bool,
    /// The window has the keyboard: a full-screen game or video does, an overlay need not.
    pub foreground: bool,
    /// WS_EX_LAYERED, with what GetLayeredWindowAttributes gave: `None` when
    /// it failed (a window drawn by UpdateLayeredWindow, translucent per pixel).
    pub layered: Option<Option<Layered>>,
    /// A window region that is not a rectangle.
    pub shaped: bool,
    /// Cloaked by DWM: on another virtual desktop, or a suspended app.
    pub cloaked: bool,
    /// One of this app's own windows: the gauge is transparent around its
    /// strip, so the wall shows through it.
    pub own: bool,
}

/// A layered window's attributes.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Layered {
    /// LWA_ALPHA is set, with `alpha`.
    pub uses_alpha: bool,
    pub alpha: u8,
    /// LWA_COLORKEY is set: one colour shows through.
    pub color_key: bool,
}

/// Whether a window with `f` hides what lies under its rectangle.
pub fn hides(f: &Facts) -> bool {
    if !f.visible || f.minimized || f.own || f.click_through || f.shaped || f.cloaked {
        return false;
    }
    if f.tool && !f.taskbar {
        return false;
    }
    let game = f.fullscreen && f.foreground && !f.composed;
    if f.popup && !(f.taskbar || f.chromium || f.framed || game) {
        return false;
    }
    match f.layered {
        None => true,
        Some(None) => false,
        Some(Some(l)) => !(l.uses_alpha && l.alpha < 255) && !l.color_key,
    }
}

/// The facts a window's styles (GWL_STYLE, GWL_EXSTYLE) and class name give.
pub fn styled(style: u32, ex: u32, class: &str) -> Facts {
    const WS_POPUP: u32 = 0x8000_0000;
    const WS_CAPTION: u32 = 0x00C0_0000;
    const WS_EX_TRANSPARENT: u32 = 0x20;
    const WS_EX_TOOLWINDOW: u32 = 0x80;
    const WS_EX_NOREDIRECTIONBITMAP: u32 = 0x0020_0000;
    Facts {
        visible: true,
        click_through: ex & WS_EX_TRANSPARENT != 0,
        tool: ex & WS_EX_TOOLWINDOW != 0,
        popup: style & WS_POPUP != 0,
        // The primary monitor's taskbar, and each other monitor's.
        taskbar: class == "Shell_TrayWnd" || class == "Shell_SecondaryTrayWnd",
        chromium: class.starts_with("Chrome_WidgetWin_"),
        framed: style & WS_CAPTION == WS_CAPTION,
        composed: ex & WS_EX_NOREDIRECTIONBITMAP != 0,
        ..Facts::default()
    }
}

/// `a` and `b`'s common part, if they overlap.
fn meet(a: Rect, b: Rect) -> Option<Rect> {
    let (l, t) = (a.x.max(b.x), a.y.max(b.y));
    let (r, btm) = (a.right().min(b.right()), a.bottom().min(b.bottom()));
    (l < r && t < btm).then(|| Rect::from_edges(l, t, r, btm))
}

/// What a window with a rectangular window region paints: its frame within
/// the region's box, which is relative to the window's top-left `origin`.
pub fn in_region(frame: Rect, origin: (i32, i32), region: Rect) -> Option<Rect> {
    meet(
        frame,
        Rect::new(origin.0 + region.x, origin.1 + region.y, region.w, region.h),
    )
}

/// What of `parts` (rectangles that do not overlap) `cover` leaves: each part
/// it touches splits into at most four, above, below, left and right of it.
pub fn subtract(parts: Vec<Rect>, cover: Rect) -> Vec<Rect> {
    let mut left = Vec::with_capacity(parts.len());
    for p in parts {
        let Some(c) = meet(p, cover) else {
            left.push(p);
            continue;
        };
        let pieces = [
            Rect::from_edges(p.x, p.y, p.right(), c.y),
            Rect::from_edges(p.x, c.bottom(), p.right(), p.bottom()),
            Rect::from_edges(p.x, c.y, c.x, c.bottom()),
            Rect::from_edges(c.right(), c.y, p.right(), c.bottom()),
        ];
        left.extend(pieces.into_iter().filter(|r| r.w > 0 && r.h > 0));
    }
    left
}

/// Whether `covers`, front to back, leave nothing of `page` on `monitors`.
/// A page on no monitor at all is covered: nobody can see it. With no
/// monitors reported, it counts as seen.
pub fn covered(page: Rect, monitors: &[Rect], covers: impl IntoIterator<Item = Rect>) -> bool {
    if monitors.is_empty() {
        return false;
    }
    // Monitors never overlap, so neither do their parts of the page.
    let mut left: Vec<Rect> = monitors.iter().filter_map(|&m| meet(page, m)).collect();
    for c in covers {
        if left.is_empty() {
            break;
        }
        left = subtract(left, c);
    }
    left.is_empty()
}

/// The wall was just brought to the front (open_wall). The tracker thread,
/// told by a message, says at once that it shows, hooks the window events
/// again, and counts it as seen for `win::RAISING_MS` while Windows raises it;
/// the foreground change that follows, or the next second's look, looks again.
pub fn assume_seen() {
    #[cfg(windows)]
    win::assume_seen();
}

/// Watch window `wall` (its HWND) and call `changed` with whether it is
/// covered each time that changes, always from the one tracker thread, so the
/// calls arrive in order. Once per process; a later call does nothing.
pub fn watch(wall: isize, changed: impl Fn(bool) + Send + 'static) {
    #[cfg(windows)]
    win::watch(wall, Box::new(changed));
    #[cfg(not(windows))]
    let _ = (wall, changed);
}

#[cfg(windows)]
mod win {
    use super::{covered, hides, in_region, styled, Facts, Layered};
    use crate::geometry::Rect;
    use std::cell::{Cell, RefCell};
    use std::collections::HashMap;
    use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
    use std::sync::OnceLock;
    use std::time::{Duration, Instant};
    use windows::core::{BOOL, PWSTR};
    use windows::Win32::Foundation::{HWND, LPARAM, POINT, RECT, WPARAM};
    use windows::Win32::Graphics::Dwm::{
        DwmGetWindowAttribute, DWMWA_CLOAKED, DWMWA_EXTENDED_FRAME_BOUNDS,
    };
    use windows::Win32::Graphics::Gdi::{
        ClientToScreen, EnumDisplayMonitors, GetMonitorInfoW, GetWindowRgnBox, MonitorFromWindow,
        COMPLEXREGION, HDC, HMONITOR, MONITORINFO, MONITOR_DEFAULTTONEAREST, NULLREGION,
        SIMPLEREGION,
    };
    use windows::Win32::System::RemoteDesktop::{
        WTSFreeMemory, WTSQuerySessionInformationW, WTSSessionInfoEx, WTSINFOEXW,
        WTS_CURRENT_SERVER_HANDLE, WTS_CURRENT_SESSION, WTS_SESSIONSTATE_LOCK,
    };
    use windows::Win32::System::Threading::{GetCurrentProcessId, GetCurrentThreadId};
    use windows::Win32::UI::Accessibility::{SetWinEventHook, UnhookWinEvent, HWINEVENTHOOK};
    use windows::Win32::UI::WindowsAndMessaging::{
        DispatchMessageW, EnumWindows, GetAncestor, GetClassNameW, GetClientRect,
        GetForegroundWindow, GetLayeredWindowAttributes, GetMessageW, GetWindowLongW,
        GetWindowRect, GetWindowThreadProcessId, IsIconic, IsWindowVisible, KillTimer,
        PeekMessageW, PostThreadMessageW, SetTimer, TranslateMessage, CHILDID_SELF,
        EVENT_OBJECT_CLOAKED, EVENT_OBJECT_DESTROY, EVENT_OBJECT_HIDE, EVENT_OBJECT_LOCATIONCHANGE,
        EVENT_OBJECT_STATECHANGE, EVENT_OBJECT_UNCLOAKED, EVENT_SYSTEM_DESKTOPSWITCH,
        EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_MINIMIZEEND, EVENT_SYSTEM_MINIMIZESTART,
        EVENT_SYSTEM_MOVESIZEEND, EVENT_SYSTEM_MOVESIZESTART, GA_ROOT, GWL_EXSTYLE, GWL_STYLE,
        LAYERED_WINDOW_ATTRIBUTES_FLAGS, LWA_ALPHA, LWA_COLORKEY, MSG, OBJID_WINDOW, PM_NOREMOVE,
        USER_TIMER_MINIMUM, WINEVENT_OUTOFCONTEXT, WINEVENT_SKIPOWNTHREAD, WM_APP, WM_TIMER,
        WS_EX_LAYERED,
    };

    /// What the app hears each time the wall's covered state changes.
    type Changed = Box<dyn Fn(bool) + Send>;

    static OCCLUDED: AtomicBool = AtomicBool::new(false);
    static STARTED: OnceLock<()> = OnceLock::new();
    /// When assume_seen last ran, in ms from START (0: never).
    static SEEN_AT: AtomicU64 = AtomicU64::new(0);
    static START: OnceLock<Instant> = OnceLock::new();

    /// The look after a window event, while the wall shows, waits this long,
    /// so a burst of events (a window shown, focused and moved at once) costs
    /// one look. While it is covered it waits only Windows' shortest timer:
    /// what uncovers it must draw without delay.
    const SETTLE_MS: u32 = 16;
    /// And it looks every second whatever happens: a missed event costs at
    /// most that second.
    const EVERY_MS: u32 = 1000;
    /// How long a wall open_wall raised counts as seen.
    pub const RAISING_MS: u64 = 400;
    /// A move or resize by hand that has not ended after this long (its end
    /// event lost) no longer counts: occlusion would stay off for good.
    const MOVE_LIMIT: Duration = Duration::from_secs(30);
    /// The lock is read again after this long even with no desktop switch heard.
    const LOCK_TTL: Duration = Duration::from_secs(10);

    thread_local! {
        static WALL: Cell<isize> = const { Cell::new(0) };
        static SETTLE: Cell<usize> = const { Cell::new(0) };
        /// A window is being moved or resized by hand, since then: what it uncovers must draw.
        static MOVING: Cell<Option<Instant>> = const { Cell::new(None) };
        static CHANGED: RefCell<Option<Changed>> = const { RefCell::new(None) };
        /// Location hooks on the processes whose windows cover the wall now: their
        /// windows restored, snapped or moved by a program raise no other event.
        static WATCHED: RefCell<HashMap<u32, HWINEVENTHOOK>> = RefCell::new(HashMap::new());
        /// The window events this thread hears while the wall shows (`arm`).
        static GLOBAL: RefCell<Vec<HWINEVENTHOOK>> = const { RefCell::new(Vec::new()) };
        /// The session's lock, as last read and when: read again on a desktop switch or after LOCK_TTL.
        static LOCKED: Cell<Option<(bool, Instant)>> = const { Cell::new(None) };
        /// The windows covering the wall now: a destroyed one has no ancestor left to check.
        static COVERS: RefCell<Vec<isize>> = const { RefCell::new(Vec::new()) };
    }

    fn now_ms() -> u64 {
        START.get_or_init(Instant::now).elapsed().as_millis() as u64 + 1
    }

    /// The tracker thread, which alone stores and tells the covered state.
    static THREAD: AtomicU32 = AtomicU32::new(0);
    /// open_wall raised the wall (`assume_seen`), told to the tracker thread.
    const RAISED: u32 = WM_APP + 388;

    /// Whether open_wall raised the wall less than RAISING_MS ago.
    fn raising() -> bool {
        let at = SEEN_AT.load(Ordering::Relaxed);
        at != 0 && now_ms().saturating_sub(at) < RAISING_MS
    }

    pub fn assume_seen() {
        let thread = THREAD.load(Ordering::Relaxed);
        if thread != 0 {
            let _ = unsafe { PostThreadMessageW(thread, RAISED, WPARAM(0), LPARAM(0)) };
        }
    }

    /// The wall was raised: seen for RAISING_MS, and said so at once.
    fn raised() {
        SEEN_AT.store(now_ms(), Ordering::Relaxed);
        tell(false);
        look(); // the window events again at once (a closed or minimized wall heard none)
    }

    /// Store `now` and tell the app when it differs from before.
    fn tell(now: bool) {
        if OCCLUDED.swap(now, Ordering::Relaxed) != now {
            log::debug!(covered = now; "the wall's page {}", if now { "is covered" } else { "shows" });
            CHANGED.with(|c| {
                if let Some(changed) = c.borrow().as_ref() {
                    changed(now);
                }
            });
        }
    }

    pub fn watch(wall: isize, changed: Changed) {
        if STARTED.set(()).is_err() {
            return;
        }
        let spawned = std::thread::Builder::new()
            .name("wall-occlusion".into())
            .spawn(move || run(wall, changed));
        if let Err(e) = spawned {
            log::warn!("the wall's occlusion watch did not start: {e}");
        }
    }

    fn hook(min: u32, max: u32, process: u32) -> HWINEVENTHOOK {
        // Out of context, the hooks call back on this thread, inside GetMessageW.
        unsafe {
            SetWinEventHook(
                min,
                max,
                None,
                Some(event),
                process,
                0,
                WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNTHREAD,
            )
        }
    }

    fn run(wall: isize, changed: Changed) {
        WALL.with(|w| w.set(wall));
        // The thread's message queue first, so open_wall's RAISED is never posted to none.
        let mut queue = MSG::default();
        let _ = unsafe { PeekMessageW(&mut queue, None, 0, 0, PM_NOREMOVE) };
        THREAD.store(unsafe { GetCurrentThreadId() }, Ordering::Relaxed);
        CHANGED.with(|c| *c.borrow_mut() = Some(changed));
        let every = unsafe { SetTimer(None, 0, EVERY_MS, None) };
        look();
        let mut msg = MSG::default();
        // GetMessageW is -1 on an error and 0 on WM_QUIT.
        while unsafe { GetMessageW(&mut msg, None, 0, 0) }.0 > 0 {
            if msg.message == RAISED && msg.hwnd.is_invalid() {
                raised();
                continue;
            }
            if msg.message == WM_TIMER && msg.hwnd.is_invalid() {
                let settle = SETTLE.with(Cell::get);
                if msg.wParam.0 == settle {
                    SETTLE.with(|s| s.set(0));
                    let _ = unsafe { KillTimer(None, settle) };
                    look();
                } else if msg.wParam.0 == every {
                    look();
                }
                continue;
            }
            unsafe {
                let _ = TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
    }

    /// Hook the window events while the wall shows (`on`), and none while it
    /// is closed or minimized: no other window's events then wake this thread.
    fn arm(on: bool) {
        GLOBAL.with(|g| {
            let mut g = g.borrow_mut();
            if on == !g.is_empty() {
                return;
            }
            if !on {
                for h in g.drain(..) {
                    let _ = unsafe { UnhookWinEvent(h) };
                }
                return;
            }
            g.extend(
                [
                    (EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND),
                    (EVENT_SYSTEM_MOVESIZESTART, EVENT_SYSTEM_MOVESIZEEND),
                    (EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND),
                    (EVENT_SYSTEM_DESKTOPSWITCH, EVENT_SYSTEM_DESKTOPSWITCH),
                    // Destroy, show and hide are adjacent.
                    (EVENT_OBJECT_DESTROY, EVENT_OBJECT_HIDE),
                    (EVENT_OBJECT_STATECHANGE, EVENT_OBJECT_STATECHANGE),
                    (EVENT_OBJECT_CLOAKED, EVENT_OBJECT_UNCLOAKED),
                ]
                .into_iter()
                .map(|(min, max)| hook(min, max, 0))
                // Moves of this app's own windows (Split moves the wall); every
                // process's would wake this thread for each caret blink.
                .chain([hook(
                    EVENT_OBJECT_LOCATIONCHANGE,
                    EVENT_OBJECT_LOCATIONCHANGE,
                    unsafe { GetCurrentProcessId() },
                )]),
            );
            if g.iter().any(|h| h.is_invalid()) {
                log::warn!("some window events will not reach the wall's occlusion watch; it still looks every second");
            }
        });
    }

    /// Look again soon, once for a burst of events: after `ms`.
    fn settle(ms: u32) {
        let id = SETTLE.with(Cell::get);
        // With no window, SetTimer replaces the timer `id` names, or makes a new one for 0.
        let id = unsafe { SetTimer(None, id, ms, None) };
        SETTLE.with(|s| s.set(id));
    }

    unsafe extern "system" fn event(
        _hook: HWINEVENTHOOK,
        kind: u32,
        hwnd: HWND,
        object: i32,
        child: i32,
        _thread: u32,
        _at: u32,
    ) {
        match kind {
            EVENT_SYSTEM_MOVESIZESTART => MOVING.with(|m| m.set(Some(Instant::now()))),
            EVENT_SYSTEM_MOVESIZEEND => MOVING.with(|m| m.set(None)),
            EVENT_SYSTEM_DESKTOPSWITCH => LOCKED.with(|l| l.set(None)),
            // The rest name a window: only a top-level one itself, not a caret, cursor or control.
            _ => {
                let window = object == OBJID_WINDOW.0 && child == CHILDID_SELF as i32;
                if !window || hwnd.is_invalid() {
                    return;
                }
                let cover_gone = kind == EVENT_OBJECT_DESTROY
                    && COVERS.with(|c| c.borrow().contains(&(hwnd.0 as isize)));
                if !cover_gone && unsafe { GetAncestor(hwnd, GA_ROOT) } != hwnd {
                    return;
                }
            }
        }
        // Covered, what may uncover it is looked at as soon as a burst of events
        // allows (Windows' shortest timer); shown, a little later; a moving window
        // always goes in bursts.
        let soon = OCCLUDED.load(Ordering::Relaxed) && kind != EVENT_OBJECT_LOCATIONCHANGE;
        settle(if soon { USER_TIMER_MINIMUM } else { SETTLE_MS });
    }

    /// Look at the wall now, and tell the app when that differs from before.
    fn look() {
        let wall = HWND(WALL.with(Cell::get) as *mut _);
        // Hooked while it shows, and while open_wall raises it: Windows may not have shown it yet.
        let shows =
            unsafe { IsWindowVisible(wall) }.as_bool() && !unsafe { IsIconic(wall) }.as_bool();
        arm(shows || raising());
        let (mut pids, mut hwnds) = (Vec::new(), Vec::new());
        let now = is_covered(wall, &mut pids, &mut hwnds);
        follow(if now { &pids } else { &[] });
        COVERS.with(|c| *c.borrow_mut() = if now { hwnds } else { Vec::new() });
        tell(now);
    }

    /// Hook the location changes of exactly the processes in `pids`.
    fn follow(pids: &[u32]) {
        WATCHED.with(|w| {
            let mut w = w.borrow_mut();
            // A hook that would not unhook stays listed, to be tried again.
            w.retain(|pid, h| pids.contains(pid) || !unsafe { UnhookWinEvent(*h) }.as_bool());
            for &pid in pids {
                if let std::collections::hash_map::Entry::Vacant(slot) = w.entry(pid) {
                    let h = hook(
                        EVENT_OBJECT_LOCATIONCHANGE,
                        EVENT_OBJECT_LOCATIONCHANGE,
                        pid,
                    );
                    if !h.is_invalid() {
                        slot.insert(h);
                    }
                }
            }
        });
    }

    /// Whether the wall is covered; `pids` and `hwnds` get the processes and the
    /// windows covering it.
    fn is_covered(wall: HWND, pids: &mut Vec<u32>, hwnds: &mut Vec<isize>) -> bool {
        // Closed or minimized is page_seen's to judge; a move in progress may be uncovering it.
        let moving = MOVING.with(|m| match m.get() {
            Some(at) if at.elapsed() > MOVE_LIMIT => {
                log::warn!("a window move never reported its end; the occlusion watch looks again");
                m.set(None);
                false
            }
            at => at.is_some(),
        });
        if moving
            || raising()
            || !unsafe { IsWindowVisible(wall) }.as_bool()
            || unsafe { IsIconic(wall) }.as_bool()
        {
            return false;
        }
        if cloaked(wall) || locked_now() {
            return true;
        }
        let Some(page) = page(wall) else {
            return false;
        };
        let monitors = monitors();
        let mut state = Collect {
            wall,
            own: unsafe { GetCurrentProcessId() },
            above: Vec::new(),
            pids: Vec::new(),
            hwnds: Vec::new(),
            reached: false,
        };
        // Front to back; the callback stops at the wall itself.
        let _ = unsafe { EnumWindows(Some(collect), LPARAM(&mut state as *mut _ as isize)) };
        // Never reaching the wall means the list is not the wall's world: seen.
        let covered = state.reached && covered(page, &monitors, state.above);
        if covered {
            state.pids.sort_unstable();
            state.pids.dedup();
            *pids = state.pids;
            *hwnds = state.hwnds;
        }
        covered
    }

    struct Collect {
        wall: HWND,
        own: u32,
        above: Vec<Rect>,
        pids: Vec<u32>,
        hwnds: Vec<isize>,
        reached: bool,
    }

    unsafe extern "system" fn collect(hwnd: HWND, data: LPARAM) -> BOOL {
        let c = unsafe { &mut *(data.0 as *mut Collect) };
        if hwnd == c.wall {
            c.reached = true;
            return BOOL(0);
        }
        let mut pid = 0u32;
        unsafe { GetWindowThreadProcessId(hwnd, Some(&mut pid)) };
        if hides(&facts(hwnd, pid == c.own)) {
            if let Some(r) = frame(hwnd) {
                c.above.push(r);
                c.pids.push(pid);
                c.hwnds.push(hwnd.0 as isize);
            }
        }
        BOOL(1)
    }

    /// A window's facts, read cheapest first: once one fact rules it out
    /// (`hides` would say no whatever the rest), the rest are left unread.
    /// This runs for every window above the wall on every look.
    fn facts(h: HWND, own: bool) -> Facts {
        let mut f = Facts {
            own,
            visible: !own && unsafe { IsWindowVisible(h) }.as_bool(),
            ..Facts::default()
        };
        f.minimized = f.visible && unsafe { IsIconic(h) }.as_bool();
        if !hides(&f) {
            return f;
        }
        let ex = unsafe { GetWindowLongW(h, GWL_EXSTYLE) } as u32;
        let style = unsafe { GetWindowLongW(h, GWL_STYLE) } as u32;
        // The class only where it decides: a tool or popup window (the taskbar, Chromium's).
        let plain = styled(style, ex, "");
        let class = if plain.tool || plain.popup {
            class(h)
        } else {
            String::new()
        };
        f = Facts {
            visible: f.visible,
            minimized: f.minimized,
            own: f.own,
            ..styled(style, ex, &class)
        };
        // A popup that may be a full-screen game or video.
        if f.popup && !f.tool && !f.taskbar && !f.chromium && !f.framed && !f.composed {
            f.foreground = unsafe { GetForegroundWindow() } == h;
            f.fullscreen = f.foreground && fills_monitor(h);
        }
        if !hides(&f) {
            return f;
        }
        f.layered = (ex & WS_EX_LAYERED.0 != 0).then(|| {
            let (mut alpha, mut flags) = (0u8, LAYERED_WINDOW_ATTRIBUTES_FLAGS(0));
            unsafe { GetLayeredWindowAttributes(h, None, Some(&mut alpha), Some(&mut flags)) }
                .ok()
                .map(|()| Layered {
                    uses_alpha: flags.0 & LWA_ALPHA.0 != 0,
                    alpha,
                    color_key: flags.0 & LWA_COLORKEY.0 != 0,
                })
        });
        if !hides(&f) {
            return f;
        }
        let mut rgn = RECT::default();
        f.shaped = unsafe { GetWindowRgnBox(h, &mut rgn) } == COMPLEXREGION;
        f.cloaked = !f.shaped && cloaked(h);
        f
    }

    /// Whether `h` covers all of the monitor it is on.
    fn fills_monitor(h: HWND) -> bool {
        let mut info = MONITORINFO {
            cbSize: std::mem::size_of::<MONITORINFO>() as u32,
            ..Default::default()
        };
        let monitor = unsafe { MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST) };
        let (Some(at), true) = (
            frame(h),
            unsafe { GetMonitorInfoW(monitor, &mut info) }.as_bool(),
        ) else {
            return false;
        };
        let m = info.rcMonitor;
        at.x <= m.left && at.y <= m.top && at.right() >= m.right && at.bottom() >= m.bottom
    }

    fn class(h: HWND) -> String {
        let mut buf = [0u16; 256];
        let n = unsafe { GetClassNameW(h, &mut buf) }.max(0) as usize;
        String::from_utf16_lossy(&buf[..n.min(buf.len())])
    }

    fn cloaked(h: HWND) -> bool {
        let mut v = 0u32;
        let got = unsafe {
            DwmGetWindowAttribute(
                h,
                DWMWA_CLOAKED,
                &mut v as *mut u32 as *mut _,
                std::mem::size_of::<u32>() as u32,
            )
        };
        got.is_ok() && v != 0
    }

    /// The session's lock, read again only after a desktop switch (a lock or
    /// unlock raises one) or LOCK_TTL: each read is a call to another service.
    fn locked_now() -> bool {
        LOCKED.with(|l| match l.get() {
            // A lock is read again each second (an unlock must not wait), no lock every LOCK_TTL.
            Some((on, at)) if at.elapsed() < if on { Duration::from_secs(1) } else { LOCK_TTL } => {
                on
            }
            _ => {
                let on = locked();
                l.set(Some((on, Instant::now())));
                on
            }
        })
    }

    /// The session is locked: the lock screen hides the whole desktop. Read
    /// from the session's own flags, so only a lock Windows reports counts;
    /// any failure or an unknown state counts as unlocked. (The flags were
    /// reversed only on Windows 7, which Tauri 2 does not run on.)
    fn locked() -> bool {
        let (mut buf, mut len) = (PWSTR::null(), 0u32);
        let asked = unsafe {
            WTSQuerySessionInformationW(
                Some(WTS_CURRENT_SERVER_HANDLE),
                WTS_CURRENT_SESSION,
                WTSSessionInfoEx,
                &mut buf,
                &mut len,
            )
        };
        if asked.is_err() || buf.is_null() {
            return false;
        }
        let flags = (len as usize >= std::mem::size_of::<WTSINFOEXW>())
            .then(|| unsafe { &*(buf.0 as *const WTSINFOEXW) })
            .filter(|info| info.Level == 1)
            .map(|info| unsafe { info.Data.WTSInfoExLevel1.SessionFlags });
        unsafe { WTSFreeMemory(buf.0 as *mut _) };
        flags == Some(WTS_SESSIONSTATE_LOCK as i32)
    }

    /// What a window shows of itself: DWM's frame bounds, without the
    /// invisible resize borders GetWindowRect counts.
    fn frame(h: HWND) -> Option<Rect> {
        let mut r = RECT::default();
        let dwm = unsafe {
            DwmGetWindowAttribute(
                h,
                DWMWA_EXTENDED_FRAME_BOUNDS,
                &mut r as *mut RECT as *mut _,
                std::mem::size_of::<RECT>() as u32,
            )
        };
        // Without DWM's bounds, GetWindowRect would count the invisible borders: a doubt, so no cover.
        dwm.ok()?;
        let rect = Rect::from_edges(r.left, r.top, r.right, r.bottom);
        // A rectangular window region paints only its box, an empty one nothing (a complex
        // one never got here).
        let mut rgn = RECT::default();
        let kind = unsafe { GetWindowRgnBox(h, &mut rgn) };
        if kind == NULLREGION {
            return None;
        }
        let rect = if kind == SIMPLEREGION {
            let mut at = RECT::default();
            unsafe { GetWindowRect(h, &mut at) }.ok()?;
            let region = Rect::from_edges(rgn.left, rgn.top, rgn.right, rgn.bottom);
            in_region(rect, (at.left, at.top), region)?
        } else {
            rect
        };
        (rect.w > 0 && rect.h > 0).then_some(rect)
    }

    /// The wall's page (its client area) on screen.
    fn page(wall: HWND) -> Option<Rect> {
        let mut r = RECT::default();
        unsafe { GetClientRect(wall, &mut r) }.ok()?;
        let mut at = POINT {
            x: r.left,
            y: r.top,
        };
        if !unsafe { ClientToScreen(wall, &mut at) }.as_bool() {
            return None;
        }
        let page = Rect::new(at.x, at.y, r.right - r.left, r.bottom - r.top);
        (page.w > 0 && page.h > 0).then_some(page)
    }

    fn monitors() -> Vec<Rect> {
        unsafe extern "system" fn add(_m: HMONITOR, _dc: HDC, r: *mut RECT, data: LPARAM) -> BOOL {
            let (all, r) = unsafe { (&mut *(data.0 as *mut Vec<Rect>), *r) };
            all.push(Rect::from_edges(r.left, r.top, r.right, r.bottom));
            BOOL(1)
        }
        let mut all = Vec::new();
        let _ = unsafe {
            EnumDisplayMonitors(None, None, Some(add), LPARAM(&mut all as *mut _ as isize))
        };
        all
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn r(x: i32, y: i32, w: i32, h: i32) -> Rect {
        Rect::new(x, y, w, h)
    }

    fn area(parts: &[Rect]) -> i64 {
        parts.iter().map(|p| p.w as i64 * p.h as i64).sum()
    }

    #[test]
    fn a_cover_leaves_the_rest_of_each_part_in_pieces_that_do_not_overlap() {
        let page = r(0, 0, 100, 50);
        // (cover, area left)
        let cases = [
            (r(200, 0, 10, 10), 5000),       // apart
            (r(100, 0, 10, 50), 5000),       // touching the right edge only
            (r(-10, -10, 200, 200), 0),      // over all of it
            (r(0, 0, 100, 50), 0),           // exactly on it
            (r(40, 20, 10, 10), 4900),       // inside
            (r(-5, -5, 20, 20), 5000 - 225), // over a corner
            (r(90, -5, 20, 100), 4500),      // across the right edge
            (r(0, 49, 100, 5), 4900),        // the bottom row
        ];
        for (cover, left) in cases {
            let parts = subtract(vec![page], cover);
            assert_eq!(area(&parts), left, "{cover:?}");
            for (i, a) in parts.iter().enumerate() {
                assert!(meet(*a, cover).is_none(), "{cover:?}: {a:?} still under it");
                assert!(
                    meet(*a, page) == Some(*a),
                    "{cover:?}: {a:?} outside the page"
                );
                for b in &parts[i + 1..] {
                    assert!(meet(*a, *b).is_none(), "{cover:?}: {a:?} overlaps {b:?}");
                }
            }
        }
    }

    /// Windows as Windows 11 makes them: (class, GWL_STYLE, GWL_EXSTYLE, fills
    /// its monitor, has the keyboard, covers). Styles read from a live desktop
    /// (2026-12-03), except the rows marked made up, which pin one rule each.
    #[test]
    fn real_windows_cover_or_not_by_their_styles() {
        let shapes = [
            (
                "Shell_SecondaryTrayWnd",
                0x9600_0000,
                0x0000_0088,
                false,
                false,
                true,
            ),
            (
                "Shell_TrayWnd",
                0x9600_0000,
                0x0000_0088,
                false,
                false,
                true,
            ),
            // Alt+Tab and Task View's host, open over everything with the keyboard.
            (
                "XamlExplorerHostIslandWindow_WASDK",
                0x9400_0000,
                0x0020_0088,
                true,
                true,
                false,
            ),
            ("Progman", 0x9600_0000, 0x0020_0080, true, false, false),
            // The emoji, clipboard and touch-keyboard panel's full-screen host.
            (
                "Windows.UI.Core.CoreWindow",
                0x9400_0000,
                0x0020_0000,
                true,
                true,
                false,
            ),
            // NVIDIA's overlay: a layered tool popup over the whole screen.
            (
                "CEF-OSC-WIDGET",
                0x9400_0000,
                0x0808_0080,
                true,
                false,
                false,
            ),
            (
                "CASCADIA_HOSTING_WINDOW_CLASS",
                0x14CF_0000,
                0x0020_0100,
                false,
                true,
                true,
            ),
            (
                "ApplicationFrameWindow",
                0x94CF_0000,
                0x0020_0100,
                false,
                false,
                true,
            ),
            // Chrome, Edge, VS Code: popups that are main windows, as Chromium counts them.
            (
                "Chrome_WidgetWin_1",
                0x9600_0000,
                0x0000_0100,
                false,
                false,
                true,
            ),
            // A borderless full-screen game, and the same window behind another app.
            ("UnityWndClass", 0x9600_0000, 0x0000_0000, true, true, true),
            (
                "UnityWndClass",
                0x9600_0000,
                0x0000_0000,
                true,
                false,
                false,
            ),
            // A menu or tooltip.
            ("#32768", 0x9480_0000, 0x0000_0181, false, false, false),
            // Made up: a bordered popup with no title bar and no tool style (a splash, a balloon).
            ("SplashWnd", 0x9480_0000, 0x0000_0000, false, false, false),
            // Made up: Chromium numbers its window classes, and any of them is a Chromium window.
            (
                "Chrome_WidgetWin_2",
                0x9600_0000,
                0x0000_0000,
                false,
                false,
                true,
            ),
        ];
        for (class, style, ex, fullscreen, foreground, covers) in shapes {
            let f = Facts {
                fullscreen,
                foreground,
                ..styled(style, ex, class)
            };
            assert_eq!(hides(&f), covers, "{class} {style:#x} {ex:#x} {f:?}");
        }
    }

    #[test]
    fn a_window_region_box_limits_what_the_window_covers() {
        let frame = r(100, 100, 400, 300);
        // A region box 10 px in from the window's top-left, 50 x 40: only that part paints.
        assert_eq!(
            in_region(frame, (100, 100), r(10, 10, 50, 40)),
            Some(r(110, 110, 50, 40))
        );
        // The window's rect starts 8 px outside its DWM frame (the invisible border).
        assert_eq!(in_region(frame, (92, 92), r(0, 0, 416, 316)), Some(frame));
        assert_eq!(
            in_region(frame, (100, 100), r(500, 0, 10, 10)),
            None,
            "a box outside the frame"
        );
    }

    #[test]
    fn covered_needs_every_monitor_part_of_the_page_hidden() {
        let left = r(0, 0, 100, 100);
        let right = r(100, 0, 100, 100);
        let page = r(50, 10, 100, 50); // across both monitors
        assert!(!covered(page, &[left, right], []), "nothing over it");
        assert!(
            !covered(page, &[left, right], [r(0, 0, 100, 100)]),
            "half shows on the right"
        );
        assert!(covered(
            page,
            &[left, right],
            [r(0, 0, 100, 100), r(100, 0, 100, 100)]
        ));
        assert!(
            covered(page, &[left, right], [r(40, 0, 120, 70)]),
            "one window over it all"
        );
        // Off every monitor, nobody sees it; with none reported, it counts as seen.
        assert!(covered(r(500, 500, 10, 10), &[left, right], []));
        assert!(
            covered(page, &[left], [r(50, 10, 50, 50)]),
            "its part off screen does not count"
        );
        assert!(
            !covered(page, &[], [r(0, 0, 1000, 1000)]),
            "no monitors: seen"
        );
        // A one-pixel gap between two windows keeps it seen.
        assert!(!covered(
            page,
            &[left, right],
            [r(0, 0, 99, 100), r(100, 0, 100, 100)]
        ));
    }

    /// Pixel by pixel on a small grid, with random monitors and covers: the
    /// rectangle arithmetic must agree with counting.
    #[test]
    fn covered_agrees_with_counting_pixels() {
        let mut seed = 0x388u64;
        let mut next = |n: i32| {
            seed = seed
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            ((seed >> 33) % n as u64) as i32
        };
        let rect = |next: &mut dyn FnMut(i32) -> i32, max: i32| {
            let (x, y) = (next(max) - 2, next(max) - 2);
            r(x, y, next(10) + 1, next(10) + 1)
        };
        for _ in 0..3000 {
            let page = rect(&mut next, 14);
            let monitors = if next(2) == 0 {
                vec![r(0, 0, 10, 16)]
            } else {
                vec![r(0, 0, 10, 16), r(10, 0, 8, 12)]
            };
            let n = next(6);
            let covers: Vec<Rect> = (0..n).map(|_| rect(&mut next, 16)).collect();
            let inside =
                |q: Rect, x: i32, y: i32| x >= q.x && x < q.right() && y >= q.y && y < q.bottom();
            let mut seen = 0;
            for y in -4..30 {
                for x in -4..30 {
                    if inside(page, x, y)
                        && monitors.iter().any(|&m| inside(m, x, y))
                        && !covers.iter().any(|&c| inside(c, x, y))
                    {
                        seen += 1;
                    }
                }
            }
            assert_eq!(
                covered(page, &monitors, covers.clone()),
                seen == 0,
                "{page:?} {monitors:?} {covers:?}"
            );
        }
    }

    #[test]
    fn only_a_shown_opaque_ordinary_window_hides_what_is_under_it() {
        let plain = Facts {
            visible: true,
            ..Facts::default()
        };
        assert!(hides(&plain));
        // Each fact alone keeps a plain window from hiding anything.
        for f in [
            Facts {
                visible: false,
                ..plain
            },
            Facts {
                minimized: true,
                ..plain
            },
            Facts {
                click_through: true,
                ..plain
            },
            Facts {
                tool: true,
                ..plain
            },
            Facts {
                popup: true,
                ..plain
            },
            Facts {
                shaped: true,
                ..plain
            },
            Facts {
                cloaked: true,
                ..plain
            },
            Facts { own: true, ..plain },
            Facts {
                layered: Some(None),
                ..plain
            },
            Facts {
                layered: Some(Some(Layered {
                    uses_alpha: true,
                    alpha: 254,
                    color_key: false,
                })),
                ..plain
            },
            Facts {
                layered: Some(Some(Layered {
                    uses_alpha: false,
                    alpha: 255,
                    color_key: true,
                })),
                ..plain
            },
        ] {
            assert!(!hides(&f), "{f:?}");
        }
        // A layered window at full alpha hides; so does the taskbar, a tool popup.
        assert!(hides(&Facts {
            layered: Some(Some(Layered {
                uses_alpha: true,
                alpha: 255,
                color_key: false
            })),
            ..plain
        }));
        assert!(
            hides(&Facts {
                layered: Some(Some(Layered::default())),
                ..plain
            }),
            "layered without alpha or key"
        );
        assert!(hides(&Facts {
            tool: true,
            popup: true,
            taskbar: true,
            ..plain
        }));
        assert!(
            !hides(&Facts {
                taskbar: true,
                cloaked: true,
                ..plain
            }),
            "a cloaked taskbar"
        );
        // Each fact a full-screen game needs, taken away alone, makes it a popup like any other.
        let game = Facts {
            popup: true,
            fullscreen: true,
            foreground: true,
            ..plain
        };
        assert!(
            hides(&game),
            "a full-screen game or video with the keyboard"
        );
        for f in [
            Facts {
                fullscreen: false,
                ..game
            },
            Facts {
                foreground: false,
                ..game
            },
            Facts {
                composed: true,
                ..game
            },
            Facts { tool: true, ..game },
        ] {
            assert!(!hides(&f), "{f:?}");
        }
        assert!(
            hides(&Facts {
                popup: true,
                chromium: true,
                ..plain
            }),
            "a Chromium window"
        );
        assert!(
            !hides(&Facts {
                tool: true,
                chromium: true,
                ..plain
            }),
            "a Chromium tool window"
        );
    }
}
