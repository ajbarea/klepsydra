//! The fleet window's own title bar (#1051): the page draws Minimize, Maximize
//! and Close at the top right of its one bar, and a window of ours with
//! nothing painted on it lies over them and answers for them, as the system's
//! own would. WebView2's window takes every hit test over the page, so without
//! it Windows 11 offers no snap layouts over Maximize
//! (https://learn.microsoft.com/windows/apps/desktop/modernize/apply-snap-layout-menu).
//! It needs nothing from the page: with the page still loading, stuck or under
//! a dialog the window still minimizes, maximizes and closes. Until the page
//! has said its scale the strip is the whole top of the window and moves it
//! too, so a page that never loads leaves a window that can be put away.
//!
//! tao keeps the rest of the frame of a window without decorations: its
//! shadow, round corners, resize edges and animations. The bar itself is
//! `app-region: drag`, which gives it the title bar's drag, double-click and
//! system menu.

use klepsydra_fleet::hub::Hub;
use serde_json::{json, Value};
use tauri::ipc::Channel;

/// A caption button's size in CSS pixels, as Windows 11 draws its own
/// (caption.css draws them to it).
const WIDTH: f64 = 46.0;
/// The height until the page says its own: its bar's, when that is one row.
const HEIGHT: f64 = 32.0;
/// The top edge that still resizes the window over the buttons, in CSS pixels.
#[cfg_attr(not(windows), allow(dead_code))]
const EDGE: f64 = 4.0;

/// The buttons, from the left.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Button {
    Minimize,
    Maximize,
    Close,
}

impl Button {
    const ALL: [Button; 3] = [Button::Minimize, Button::Maximize, Button::Close];

    pub fn name(self) -> &'static str {
        match self {
            Button::Minimize => "minimize",
            Button::Maximize => "maximize",
            Button::Close => "close",
        }
    }

    fn named(name: &str) -> Option<Button> {
        Self::ALL.into_iter().find(|b| b.name() == name)
    }

    /// The button at `x` of a strip `width` pixels wide that holds all three.
    #[cfg_attr(not(windows), allow(dead_code))]
    fn at(x: i32, width: i32) -> Option<Button> {
        if width <= 0 || x < 0 || x >= width {
            return None;
        }
        Self::ALL.get((x * 3 / width) as usize).copied()
    }
}

/// Where the page draws its buttons.
#[cfg_attr(not(windows), allow(dead_code))]
#[derive(Clone, Copy, Debug, PartialEq)]
struct Drawn {
    /// Pixels to a CSS pixel; the others are CSS pixels.
    scale: f64,
    /// The buttons' height.
    tall: f64,
    /// What the page's scrollbar takes between them and the window's edge.
    right: f64,
}

/// The strip that holds the buttons, `(x, width, height)`, at the right end of
/// a client area `client` pixels wide.
#[cfg_attr(not(windows), allow(dead_code))]
fn strip(client: i32, drawn: Drawn) -> (i32, i32, i32) {
    let Drawn { scale, tall, right } = drawn;
    let end = (client - (right * scale).round() as i32).max(0);
    let width = ((3.0 * WIDTH * scale).round() as i32).min(end);
    (end - width, width, (tall * scale).round() as i32)
}

/// The buttons before a page has answered, at the monitor's own scale.
#[cfg_attr(not(windows), allow(dead_code))]
fn undrawn(scale: f64) -> Drawn {
    Drawn {
        scale,
        tall: HEIGHT,
        right: 0.0,
    }
}

/// What a place on the strip is: a button, or the bar the window moves by.
#[cfg_attr(not(windows), allow(dead_code))]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Spot {
    Button(Button),
    Bar,
}

/// What lies at `x` of a strip `width` wide. `alone`: no page has answered yet,
/// so the strip is as wide as the window, at this scale, and all of it counts.
#[cfg_attr(not(windows), allow(dead_code))]
fn spot(x: i32, width: i32, alone: Option<f64>) -> Option<Spot> {
    let (from, buttons) = match alone {
        Some(scale) => {
            let (from, buttons, _) = strip(width, undrawn(scale));
            (from, buttons)
        }
        None => (0, width),
    };
    match Button::at(x - from, buttons) {
        Some(b) => Some(Spot::Button(b)),
        None if (0..from).contains(&x) => Some(Spot::Bar),
        None => None,
    }
}

/// The screen place a mouse message carries: two signed halves, negative on a
/// monitor left of or above the main one.
#[cfg_attr(not(windows), allow(dead_code))]
fn place_in(l: isize) -> (i32, i32) {
    (
        i32::from((l & 0xffff) as i16),
        i32::from(((l >> 16) & 0xffff) as i16),
    )
}

/// What a point of the strip answers for, none where the window under it
/// answers. `page`: where a page draws the buttons, none while there is none;
/// `own`: the monitor's scale.
#[cfg_attr(not(windows), allow(dead_code))]
fn hit(at: (i32, i32), width: i32, zoomed: bool, page: Option<Drawn>, own: f64) -> Option<Spot> {
    let edge = (EDGE * page.map_or(own, |drawn| drawn.scale)).round() as i32;
    // The window's top edge resizes it here too, but not a maximized one, whose very corner closes it.
    if !zoomed && at.1 < edge {
        return None;
    }
    spot(at.0, width, page.is_none().then_some(own))
}

/// What the page draws of its buttons: the one under the pointer, whether it
/// is held down, and whether the window is maximized (Maximize then restores).
#[cfg_attr(not(windows), allow(dead_code))]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
struct Look {
    over: Option<Button>,
    down: bool,
    maximized: bool,
}

#[cfg_attr(not(windows), allow(dead_code))]
impl Look {
    fn json(self) -> Value {
        json!({ "over": self.over.map(Button::name), "down": self.down, "maximized": self.maximized })
    }
}

/// Who draws the caption buttons, managed as app state.
#[derive(Default)]
pub struct CaptionFeed(pub Hub<crate::fleet::Webview>);

/// The page draws the buttons from now on, starting with how they look now.
#[tauri::command]
pub fn caption_subscribe(
    window: tauri::WebviewWindow,
    feed: tauri::State<'_, CaptionFeed>,
    on_message: Channel<Value>,
) {
    feed.0
        .subscribe(window.label(), crate::fleet::Webview(on_message));
}

/// The page is drawn at `scale` pixels to its CSS pixel (Windows' text size is
/// in it beside the monitor's own scale) and its buttons are `height` CSS
/// pixels high and `right` from the window's edge: the strip lies over them.
#[tauri::command]
pub fn caption_place(
    window: tauri::WebviewWindow,
    scale: f64,
    height: f64,
    right: f64,
) -> Result<(), String> {
    if window.label() != crate::fleet::WALL {
        return Err("this window has no buttons of its own".into());
    }
    let drawn = drawn(scale, height, right)?;
    #[cfg(windows)]
    win32::drawn_at(&window, drawn);
    #[cfg(not(windows))]
    let _ = (window, drawn);
    Ok(())
}

/// The place the page names, or why it can be none: a strip laid by it would cover the page, or nothing.
fn drawn(scale: f64, tall: f64, right: f64) -> Result<Drawn, String> {
    let fits = (0.25..=16.0).contains(&scale)
        && (16.0..=96.0).contains(&tall)
        && (0.0..=64.0).contains(&right);
    fits.then_some(Drawn { scale, tall, right }).ok_or_else(|| {
        format!("no place for the buttons: scale {scale}, height {tall}, {right} from the edge")
    })
}

/// A caption button pressed by keyboard or a screen reader, on the page's own button.
#[tauri::command]
pub fn caption_press(window: tauri::WebviewWindow, button: String) -> Result<(), String> {
    if window.label() != crate::fleet::WALL {
        return Err("this window has no buttons of its own".into());
    }
    let button = Button::named(&button).ok_or("no such button")?;
    #[cfg(windows)]
    return win32::press(&window, button);
    #[cfg(not(windows))]
    {
        let _ = (window, button);
        Err("The window has its own title bar here.".into())
    }
}

#[cfg(windows)]
pub use win32::{attach, page_starts, resized};

#[cfg(windows)]
mod win32 {
    use super::{hit, place_in, strip, undrawn, Button, CaptionFeed, Drawn, Look, Spot};
    use std::cell::{Cell, RefCell};
    use tauri::{AppHandle, Manager};
    use webview2_com::Microsoft::Web::WebView2::Win32::{
        COREWEBVIEW2_PROCESS_FAILED_KIND, COREWEBVIEW2_PROCESS_FAILED_KIND_BROWSER_PROCESS_EXITED,
        COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED,
    };
    use webview2_com::ProcessFailedEventHandler;
    use windows::core::w;
    use windows::Win32::Foundation::{HWND, LPARAM, LRESULT, RECT, WPARAM};
    use windows::Win32::Graphics::Gdi::{ScreenToClient, HBRUSH};
    use windows::Win32::UI::HiDpi::GetDpiForWindow;
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        ReleaseCapture, TrackMouseEvent, TME_LEAVE, TME_NONCLIENT, TRACKMOUSEEVENT,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        CreateWindowExW, DefWindowProcW, GetClientRect, GetParent, IsZoomed, PostMessageW,
        RegisterClassW, SetWindowPos, HTCAPTION, HTCLOSE, HTMAXBUTTON, HTMINBUTTON, HTTRANSPARENT,
        HWND_TOP, SC_CLOSE, SC_MAXIMIZE, SC_MINIMIZE, SC_RESTORE, SWP_NOACTIVATE, WINDOW_EX_STYLE,
        WM_NCHITTEST, WM_NCLBUTTONDBLCLK, WM_NCLBUTTONDOWN, WM_NCLBUTTONUP, WM_NCMOUSELEAVE,
        WM_NCMOUSEMOVE, WM_NCRBUTTONDOWN, WM_NCRBUTTONUP, WM_SYSCOMMAND, WNDCLASSW, WS_CHILD,
        WS_CLIPSIBLINGS, WS_VISIBLE,
    };

    struct Strip {
        app: AppHandle,
        child: isize,
        look: Look,
    }

    thread_local! {
        /// The fleet window's strip, on the thread that owns both windows.
        static STRIP: RefCell<Option<Strip>> = const { RefCell::new(None) };
        /// Where the page draws the buttons, once it said so. Not the strip's own: a page may say it first.
        static PAGE: Cell<Option<Drawn>> = const { Cell::new(None) };
    }

    fn hwnd(h: isize) -> HWND {
        HWND(h as *mut _)
    }

    /// Lay the strip over the buttons of `wall`, whose window is `parent`.
    pub fn attach(wall: &tauri::WebviewWindow) {
        let Ok(parent) = wall.hwnd() else { return };
        let parent = parent.0 as isize;
        let app = wall.app_handle().clone();
        let _ = wall.run_on_main_thread(move || {
            let class = WNDCLASSW {
                lpfnWndProc: Some(proc_),
                lpszClassName: w!("KlepsydraCaption"),
                hbrBackground: HBRUSH::default(), // never painted: the page's buttons show through
                ..Default::default()
            };
            // A second fleet window finds the class registered, which is as good.
            unsafe { RegisterClassW(&class) };
            let made = unsafe {
                CreateWindowExW(
                    WINDOW_EX_STYLE(0),
                    w!("KlepsydraCaption"),
                    w!("Window buttons"),
                    WS_CHILD | WS_VISIBLE | WS_CLIPSIBLINGS,
                    0,
                    0,
                    0,
                    0,
                    Some(hwnd(parent)),
                    None,
                    None,
                    None,
                )
            };
            match made {
                Ok(child) => {
                    STRIP.with_borrow_mut(|s| {
                        *s = Some(Strip {
                            app,
                            child: child.0 as isize,
                            look: Look::default(),
                        });
                    });
                    place();
                }
                // The page's own buttons still work.
                Err(e) => log::warn!(
                    event = "klepsydra.caption.failed";
                    "the fleet window's buttons have no window of their own, so they work by the page alone: {e}"
                ),
            }
        });
        watch(wall);
    }

    /// WebView2 says when a process of the wall's has ended. Without its page
    /// nothing draws the buttons or moves the window, and once the browser's own
    /// process is gone no other page ever loads to say so. A page that only
    /// hangs keeps its strip: it may answer again, and would not say its place twice.
    fn watch(wall: &tauri::WebviewWindow) {
        let told = wall.with_webview(|view| {
            let handler = ProcessFailedEventHandler::create(Box::new(|_, failed| {
                let mut kind = COREWEBVIEW2_PROCESS_FAILED_KIND::default();
                if let Some(failed) = failed {
                    // SAFETY: the event's arguments live through this call, and `kind` outlives it.
                    unsafe { failed.ProcessFailedKind(&mut kind) }?;
                    if kind == COREWEBVIEW2_PROCESS_FAILED_KIND_BROWSER_PROCESS_EXITED
                        || kind == COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED
                    {
                        log::warn!(event = "klepsydra.caption.page_gone"; "the fleet window's page ended (kind {}): its top strip moves the window", kind.0);
                        PAGE.set(None); // this is the windows' own thread
                        place();
                    }
                }
                Ok(())
            }));
            let mut token = 0;
            // SAFETY: the controller is alive for this call; the webview keeps the handler.
            let heard = unsafe {
                view.controller()
                    .CoreWebView2()
                    .and_then(|core| core.add_ProcessFailed(&handler, &mut token))
            };
            if let Err(e) = heard {
                log::warn!(event = "klepsydra.caption.unwatched"; "the fleet window will not hear its page end: {e}");
            }
        });
        if let Err(e) = told {
            log::warn!(event = "klepsydra.caption.unwatched"; "the fleet window will not hear its page end: {e}");
        }
    }

    /// The window changed its size, its scale or whether it is maximized. On its own thread.
    pub fn resized() {
        place();
    }

    pub fn drawn_at(wall: &tauri::WebviewWindow, drawn: Drawn) {
        page_is(wall, Some(drawn));
    }

    /// Another page starts to load: a reload, or WebView2's own error page where
    /// the wall's process ended. The strip is the whole top again until a page
    /// says where its buttons are, so one that never does can still be moved.
    pub fn page_starts(wall: &tauri::WebviewWindow) {
        page_is(wall, None);
    }

    fn page_is(wall: &tauri::WebviewWindow, page: Option<Drawn>) {
        let _ = wall.run_on_main_thread(move || {
            PAGE.set(page);
            place();
        });
    }

    /// The scale of the monitor a window is on.
    fn own_scale(h: HWND) -> f64 {
        f64::from(unsafe { GetDpiForWindow(h) }) / 96.0
    }

    /// Put the strip at the top right, over every sibling, and say whether the window is maximized.
    fn place() {
        let Some(child) = STRIP.with_borrow(|s| s.as_ref().map(|s| hwnd(s.child))) else {
            return;
        };
        let Ok(parent) = (unsafe { GetParent(child) }) else {
            return;
        };
        let mut client = RECT::default();
        if unsafe { GetClientRect(parent, &mut client) }.is_err() || client.right == 0 {
            return; // minimized
        }
        let (x, width, height) = match PAGE.get() {
            Some(drawn) => strip(client.right, drawn),
            None => (
                0,
                client.right,
                strip(client.right, undrawn(own_scale(parent))).2,
            ),
        };
        let _ = unsafe { SetWindowPos(child, Some(HWND_TOP), x, 0, width, height, SWP_NOACTIVATE) };
        let maximized = unsafe { IsZoomed(parent) }.as_bool();
        show(|look| look.maximized = maximized);
    }

    /// Change what the buttons look like; the page hears only a change.
    fn show(change: impl FnOnce(&mut Look)) {
        let told = STRIP.with_borrow_mut(|s| {
            let s = s.as_mut()?;
            let was = s.look;
            change(&mut s.look);
            (s.look != was).then(|| (s.app.clone(), s.look))
        });
        if let Some((app, look)) = told {
            app.state::<CaptionFeed>().0.publish(look.json());
        }
    }

    /// The system's own command for `button`: Close then asks as the title bar's did (the wall hides).
    fn command(parent: HWND, button: Button) -> windows::core::Result<()> {
        let sc = match button {
            Button::Minimize => SC_MINIMIZE,
            Button::Maximize if unsafe { IsZoomed(parent) }.as_bool() => SC_RESTORE,
            Button::Maximize => SC_MAXIMIZE,
            Button::Close => SC_CLOSE,
        };
        unsafe { PostMessageW(Some(parent), WM_SYSCOMMAND, WPARAM(sc as usize), LPARAM(0)) }
    }

    pub fn press(wall: &tauri::WebviewWindow, button: Button) -> Result<(), String> {
        let h = wall.hwnd().map_err(|e| e.to_string())?;
        command(hwnd(h.0 as isize), button).map_err(|e| e.to_string())
    }

    fn button_of(hit: usize) -> Option<Button> {
        match hit as u32 {
            HTMINBUTTON => Some(Button::Minimize),
            HTMAXBUTTON => Some(Button::Maximize),
            HTCLOSE => Some(Button::Close),
            _ => None,
        }
    }

    unsafe extern "system" fn proc_(h: HWND, msg: u32, w: WPARAM, l: LPARAM) -> LRESULT {
        match msg {
            WM_NCHITTEST => {
                let (x, y) = place_in(l.0);
                let mut at = windows::Win32::Foundation::POINT { x, y };
                let mut own = RECT::default();
                let known = unsafe { ScreenToClient(h, &mut at) }.as_bool()
                    && unsafe { GetClientRect(h, &mut own) }.is_ok();
                let zoomed =
                    unsafe { GetParent(h) }.is_ok_and(|p| unsafe { IsZoomed(p) }.as_bool());
                let on = known
                    .then(|| hit((at.x, at.y), own.right, zoomed, PAGE.get(), own_scale(h)))
                    .flatten();
                let code = match on {
                    None => HTTRANSPARENT, // on to the window under this one
                    Some(Spot::Bar) => HTCAPTION as i32,
                    Some(Spot::Button(Button::Minimize)) => HTMINBUTTON as i32,
                    Some(Spot::Button(Button::Maximize)) => HTMAXBUTTON as i32,
                    Some(Spot::Button(Button::Close)) => HTCLOSE as i32,
                };
                return LRESULT(code as isize);
            }
            WM_NCMOUSEMOVE => {
                let mut leave = TRACKMOUSEEVENT {
                    cbSize: size_of::<TRACKMOUSEEVENT>() as u32,
                    dwFlags: TME_LEAVE | TME_NONCLIENT,
                    hwndTrack: h,
                    dwHoverTime: 0,
                };
                let _ = unsafe { TrackMouseEvent(&mut leave) };
                let over = button_of(w.0);
                show(|look| {
                    look.down &= look.over == over;
                    look.over = over;
                });
            }
            WM_NCMOUSELEAVE => show(|look| {
                look.over = None;
                look.down = false;
            }),
            // Handled here: DefWindowProc would draw its own old buttons and wait for the release.
            WM_NCLBUTTONDOWN | WM_NCLBUTTONDBLCLK if button_of(w.0).is_some() => {
                show(|look| {
                    look.over = button_of(w.0);
                    look.down = true;
                });
                return LRESULT(0);
            }
            // The bar is the window's: a child would move itself, and has no system menu.
            WM_NCLBUTTONDOWN | WM_NCLBUTTONDBLCLK | WM_NCRBUTTONDOWN | WM_NCRBUTTONUP
                if w.0 as u32 == HTCAPTION =>
            {
                if let Ok(parent) = unsafe { GetParent(h) } {
                    let _ = unsafe { ReleaseCapture() };
                    let _ = unsafe { PostMessageW(Some(parent), msg, w, l) };
                }
                return LRESULT(0);
            }
            WM_NCLBUTTONUP if button_of(w.0).is_some() => {
                let pressed = STRIP.with_borrow(|s| {
                    s.as_ref()
                        .is_some_and(|s| s.look.down && s.look.over == button_of(w.0))
                });
                // Unlit too: Close and Minimize take the window from under the pointer, which then leaves nothing.
                // Where it stays, the next move lights the button again.
                show(|look| {
                    look.down = false;
                    look.over = if pressed { None } else { look.over };
                });
                if let (true, Some(button), Ok(parent)) =
                    (pressed, button_of(w.0), unsafe { GetParent(h) })
                {
                    let _ = command(parent, button);
                }
                return LRESULT(0);
            }
            _ => {}
        }
        unsafe { DefWindowProcW(h, msg, w, l) }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_place_no_page_could_mean_is_refused() {
        assert!(drawn(1.0, 32.0, 0.0).is_ok() && drawn(2.25, 46.0, 17.0).is_ok());
        for (scale, tall, right) in [
            (0.0, 32.0, 0.0),
            (f64::NAN, 32.0, 0.0),
            (17.0, 32.0, 0.0),
            (1.0, 0.0, 0.0),
            (1.0, 1000.0, 0.0),
            (1.0, 32.0, -1.0),
            (1.0, 32.0, 900.0),
        ] {
            assert!(drawn(scale, tall, right).is_err(), "{scale} {tall} {right}");
        }
    }

    #[test]
    fn the_strip_lies_over_the_drawn_buttons_at_every_scale() {
        let at = |client, scale, tall, right| strip(client, Drawn { scale, tall, right });
        assert_eq!(at(1920, 1.0, 32.0, 0.0), (1782, 138, 32));
        assert_eq!(at(1920, 1.5, 32.0, 0.0), (1713, 207, 48));
        assert_eq!(at(1920, 1.25, 46.0, 0.0), (1747, 173, 58));
        // A scrollbar is no part of Close: its arrow must not put the window away.
        assert_eq!(at(1266, 1.0, 32.0, 15.0), (1113, 138, 32));
        assert_eq!(at(1920, 1.5, 32.0, 10.0), (1698, 207, 48));
        assert_eq!(
            at(100, 1.0, 32.0, 0.0),
            (0, 100, 32),
            "never wider than the window"
        );
        assert_eq!(at(10, 1.0, 32.0, 15.0), (0, 0, 32));
        assert_eq!(at(0, 1.0, 32.0, 0.0), (0, 0, 32));
    }

    #[test]
    fn each_third_of_the_strip_is_its_button() {
        let at = |x| Button::at(x, 138);
        assert_eq!([at(0), at(45)], [Some(Button::Minimize); 2]);
        assert_eq!([at(46), at(91)], [Some(Button::Maximize); 2]);
        assert_eq!([at(92), at(137)], [Some(Button::Close); 2]);
        assert_eq!([at(-1), at(138), Button::at(0, 0)], [None; 3]);
        assert_eq!(
            Button::at(172, 173),
            Some(Button::Close),
            "a width that is no multiple of three"
        );
    }

    #[test]
    fn until_a_page_answers_the_rest_of_the_strip_moves_the_window() {
        let alone = |x| spot(x, 1920, Some(1.5));
        assert_eq!([alone(0), alone(1712)], [Some(Spot::Bar); 2]);
        assert_eq!(alone(1713), Some(Spot::Button(Button::Minimize)));
        assert_eq!(alone(1919), Some(Spot::Button(Button::Close)));
        assert_eq!([alone(-1), alone(1920)], [None; 2]);
        // With a page the strip is the buttons alone, to its first pixel.
        assert_eq!(
            spot(0, 152, None),
            Some(Spot::Button(Button::Minimize)),
            "no pixel of the bar"
        );
    }

    #[test]
    fn a_place_left_of_the_main_monitor_is_negative() {
        let l = |x: i16, y: i16| ((y as u16 as isize) << 16) | x as u16 as isize;
        assert_eq!(place_in(l(1919, 12)), (1919, 12));
        assert_eq!(place_in(l(-138, 0)), (-138, 0));
        assert_eq!(place_in(l(-1920, -1080)), (-1920, -1080));
    }

    #[test]
    fn the_top_edge_resizes_the_window_unless_it_is_maximized() {
        let page = |scale| {
            Some(Drawn {
                scale,
                tall: 46.0,
                right: 0.0,
            })
        };
        let close = Some(Spot::Button(Button::Close));
        assert_eq!(hit((137, 3), 138, false, page(1.0), 1.0), None);
        assert_eq!(hit((137, 4), 138, false, page(1.0), 1.0), close);
        assert_eq!(
            hit((137, 0), 138, true, page(1.0), 1.0),
            close,
            "the very corner closes a maximized window"
        );
        // The page's scale counts, which Windows' text size is in, and the monitor's while there is none.
        assert_eq!(hit((206, 5), 207, false, page(1.5), 1.0), None);
        assert_eq!(hit((206, 6), 207, false, page(1.5), 1.0), close);
        assert_eq!(hit((1919, 7), 1920, false, None, 2.0), None);
        assert_eq!(hit((1919, 8), 1920, false, None, 2.0), close);
        assert_eq!(hit((9, 8), 1920, false, None, 2.0), Some(Spot::Bar));
        assert_eq!(hit((138, 9), 138, false, page(1.0), 1.0), None);
    }

    #[test]
    fn the_page_hears_names_it_can_send_back() {
        for b in Button::ALL {
            assert_eq!(Button::named(b.name()), Some(b));
        }
        assert_eq!(Button::named("shade"), None);
        let look = Look {
            over: Some(Button::Close),
            down: true,
            maximized: false,
        };
        assert_eq!(
            look.json(),
            json!({ "over": "close", "down": true, "maximized": false })
        );
        assert_eq!(Look::default().json()["over"], Value::Null);
    }
}
