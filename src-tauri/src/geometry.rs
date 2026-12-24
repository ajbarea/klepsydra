//! Window placement arithmetic, kept free of Tauri so it can be unit tested.
//! Everything is in physical desktop pixels.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Rect {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

impl Rect {
    pub fn new(x: i32, y: i32, w: i32, h: i32) -> Self {
        Rect { x, y, w, h }
    }

    /// From a Win32 RECT's edges; the right and bottom edges are exclusive.
    #[cfg_attr(not(windows), allow(dead_code))]
    pub fn from_edges(left: i32, top: i32, right: i32, bottom: i32) -> Self {
        Rect::new(left, top, right - left, bottom - top)
    }

    #[cfg_attr(not(windows), allow(dead_code))]
    pub fn right(&self) -> i32 {
        self.x + self.w
    }

    #[cfg_attr(not(windows), allow(dead_code))]
    pub fn bottom(&self) -> i32 {
        self.y + self.h
    }

    fn overlap(&self, o: &Rect) -> i64 {
        let w = (self.x + self.w).min(o.x + o.w) - self.x.max(o.x);
        let h = (self.y + self.h).min(o.y + o.h) - self.y.max(o.y);
        if w > 0 && h > 0 {
            w as i64 * h as i64
        } else {
            0
        }
    }

    /// Squared distance between centres, doubled to stay in integers.
    fn centre_distance(&self, o: &Rect) -> i64 {
        let dx = (2 * self.x + self.w) as i64 - (2 * o.x + o.w) as i64;
        let dy = (2 * self.y + self.h) as i64 - (2 * o.y + o.h) as i64;
        dx * dx + dy * dy
    }
}

/// A monitor as it was seen, enough to recognise it again, with its display
/// scale so a window's physical size there can be known before it moves.
#[derive(Clone, Debug, PartialEq)]
pub struct Display {
    pub name: Option<String>,
    pub bounds: Rect,
    pub scale: f64,
}

impl Display {
    /// A window of `w` x `h` CSS pixels, in this monitor's physical pixels.
    fn physical(&self, w: f64, h: f64) -> (i32, i32) {
        (
            (w * self.scale).round() as i32,
            (h * self.scale).round() as i32,
        )
    }
}

/// The window "Set home here" saved, with the monitor it was on.
#[derive(Clone, Debug, PartialEq)]
pub struct Home {
    pub rect: Rect,
    pub display: Display,
}

/// Shift `r` until it lies inside `bounds`. One larger than `bounds` keeps
/// its top-left corner on the bounds' own.
pub fn clamp_into(r: Rect, bounds: Rect) -> Rect {
    let x = r.x.min(bounds.x + bounds.w - r.w).max(bounds.x);
    let y = r.y.min(bounds.y + bounds.h - r.h).max(bounds.y);
    Rect { x, y, ..r }
}

/// Resize keeping fixed the edges nearest the monitor's: a gauge parked in the
/// lower half grows upward, one in the right half grows leftward.
pub fn grow_from_edges(old: Rect, w: i32, h: i32, monitor: Rect) -> Rect {
    let right_half = 2 * old.x + old.w > 2 * monitor.x + monitor.w;
    let lower_half = 2 * old.y + old.h > 2 * monitor.y + monitor.h;
    let x = if right_half { old.x + old.w - w } else { old.x };
    let y = if lower_half { old.y + old.h - h } else { old.y };
    Rect { x, y, w, h }
}

/// Where a window stands (`rect`), where it was put (`put`), and the bounds of
/// the screen it was put on. The two rects differ once the system has scaled
/// the window, and that screen may have changed or gone, with the window left
/// behind.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Stand {
    pub rect: Rect,
    pub put: Rect,
    pub on: Rect,
}

impl Stand {
    /// A window put at `rect` on a screen at `on`.
    pub fn new(rect: Rect, on: Rect) -> Stand {
        let put = rect;
        Stand { rect, put, on }
    }

    /// A window asked to go to `rect`: its screen is the one most of `rect` is
    /// on, whether or not it has arrived. `None` with no monitors.
    pub fn sent(rect: Rect, displays: &[Display]) -> Option<Stand> {
        nearest(&rect, displays).map(|d| Stand::new(rect, d.bounds))
    }

    /// The same window, now at `rect`, with the monitors as they were when it
    /// was put (`then`) and as they are `now`. Moved at its size among the same
    /// monitors, it was put where it is. At another size the system has scaled
    /// it, and once the monitors changed the system may have moved it: where it
    /// was put still says what it hangs past.
    pub fn now_at(self, rect: Rect, then: &[Display], now: &[Display]) -> Stand {
        let by_hand = (rect.w, rect.h) == (self.put.w, self.put.h) && then == now;
        Stand::sent(rect, now)
            .filter(|_| by_hand)
            .unwrap_or(Stand { rect, ..self })
    }

    /// Where it belongs on `monitor`: as it stands, but past an edge only as
    /// [`Stand::past`] says. What "Set home here" saves.
    pub fn settled(self, monitor: Rect) -> Rect {
        keep_past(self.rect, monitor, self.past(monitor))
    }

    /// How far past an edge it hangs, across and down ([`share`]). Only past an
    /// edge it was put past on its own screen, and is past on `monitor` now: a
    /// larger scale, or a screen that shrank or went away, pushes nothing past
    /// an edge. Where it was put, on that screen, it hangs as it was put: a
    /// smaller scale only draws its far side back in.
    fn past(self, monitor: Rect) -> (Option<f64>, Option<f64>) {
        let (then, now) = (shares(self.put, self.on), shares(self.rect, monitor));
        let stayed = monitor == self.on && (self.rect.x, self.rect.y) == (self.put.x, self.put.y);
        let both = |then: Option<f64>, now: Option<f64>| {
            past(then).filter(|t| stayed || past(now).is_some_and(|n| (n < 0.0) == (*t < 0.0)))
        };
        (both(then.0, now.0), both(then.1, now.1))
    }

    /// `rect` as an older version saved it, without its screen: on `monitor`,
    /// where it lies now. More than a quarter past an edge, it was wholly on a
    /// larger screen that way.
    pub fn guess(rect: Rect, monitor: Rect) -> Stand {
        let span = |at: i32, len: i32, start: i32, screen: i32| {
            let over = (start - at).max(at + len - start - screen);
            if over > most_off(len, screen) {
                (at, len)
            } else {
                (start, screen)
            }
        };
        let (x, w) = span(rect.x, rect.w, monitor.x, monitor.w);
        let (y, h) = span(rect.y, rect.h, monitor.y, monitor.h);
        Stand::new(rect, Rect::new(x, y, w, h))
    }
}

/// Where a resize grows from: where the window stood before its last resizes,
/// while nothing else has moved it since. `last` is that and what the last
/// resize made of it. Growing step by step instead would let a window near the
/// middle change halves on the way up and come back down somewhere else.
pub fn resize_base(from: Stand, last: Option<(Stand, Rect)>) -> Stand {
    match last {
        Some((base, made)) if made == from.rect => base,
        _ => from,
    }
}

/// How far below 0 and above 1 a place's share runs while the window hangs past
/// that edge. There it counts the window's own size: at the end of it, all that
/// [`most_off`] allows is off the screen.
const PAST: f64 = 0.1;

/// The most of a window `len` long that may hang past either edge of a screen
/// `screen` long: a quarter, or nothing of one that has no free travel.
fn most_off(len: i32, screen: i32) -> i32 {
    if screen > len {
        len / 4
    } else {
        0
    }
}

/// How far along its free travel (screen less window) a window starting at
/// `at` is: 0 to 1, and up to [`PAST`] beyond while it hangs past that edge.
/// `None` when it has no free travel.
fn share(at: i32, len: i32, start: i32, screen: i32) -> Option<f64> {
    let (at, free) = (at - start, screen - len);
    let past = |by: i32| match most_off(len, screen) {
        0 => 0.0,
        off => PAST * (f64::from(by) / f64::from(off)).min(1.0),
    };
    (free > 0).then(|| {
        if at < 0 {
            -past(-at)
        } else if at > free {
            1.0 + past(at - free)
        } else {
            f64::from(at) / f64::from(free)
        }
    })
}

/// Where a window `len` long starts at this [`share`] of its free travel. The
/// settings page's drawing and words use the same sum (`pixels` in
/// src/fleet/meterhand.js); meter_shares.txt holds both to one answer.
fn at_share(share: f64, len: i32, start: i32, screen: i32) -> i32 {
    let free = (screen - len).max(0);
    let past = |by: f64| ((by / PAST).min(1.0) * f64::from(most_off(len, screen))).round() as i32;
    start
        + if share < 0.0 {
            -past(-share)
        } else if share > 1.0 {
            free + past(share - 1.0)
        } else {
            (share * f64::from(free)).round() as i32
        }
}

/// A [`share`] past an edge, below 0 or above 1; none of any other.
fn past(share: Option<f64>) -> Option<f64> {
    share.filter(|s| !(0.0..=1.0).contains(s))
}

/// Where `r` sits on `monitor`, across and down, each as a share of its free
/// travel: 0 is flush with the left or top edge, 1 with the right or bottom,
/// at any size, and below 0 or above 1 it hangs past that edge ([`PAST`]).
/// `None` on an axis the window fills.
pub fn shares(r: Rect, monitor: Rect) -> (Option<f64>, Option<f64>) {
    (
        share(r.x, r.w, monitor.x, monitor.w),
        share(r.y, r.h, monitor.y, monitor.h),
    )
}

/// `r` moved to these shares of its free travel on `monitor`. An axis not
/// given, or not a number, keeps its place.
pub fn at_shares(r: Rect, monitor: Rect, x: Option<f64>, y: Option<f64>) -> Rect {
    let to = |at: i32, len: i32, start: i32, screen: i32, share: Option<f64>| match share {
        Some(s) if s.is_finite() => at_share(s, len, start, screen),
        _ => at,
    };
    let x = to(r.x, r.w, monitor.x, monitor.w, x);
    let y = to(r.y, r.h, monitor.y, monitor.h, y);
    Rect { x, y, ..r }
}

/// `to` wholly on `monitor`, or past an edge by a share across or down that
/// is given: the same share of its size, whatever that is now.
fn keep_past(to: Rect, monitor: Rect, (x, y): (Option<f64>, Option<f64>)) -> Rect {
    at_shares(clamp_into(to, monitor), monitor, x, y)
}

/// `from` on `here` as it is once it stands at these shares of its free travel
/// on `there` ([`at_shares`]): at the size a monitor of that scale gives it. An
/// axis not given stays, past an edge only where it hung past it ([`Stand`]).
pub fn landed(
    from: Stand,
    here: &Display,
    there: &Display,
    x: Option<f64>,
    y: Option<f64>,
) -> Rect {
    let sized = |v: i32| (f64::from(v) * there.scale / here.scale).round() as i32;
    let (w, h) = (sized(from.rect.w), sized(from.rect.h));
    let past = from.past(there.bounds);
    let to = Rect { w, h, ..from.rect };
    keep_past(to, there.bounds, (x.or(past.0), y.or(past.1)))
}

/// The monitor most of `r` lies on, or the nearest when it lies on none.
pub fn nearest<'a>(r: &Rect, displays: &'a [Display]) -> Option<&'a Display> {
    displays
        .iter()
        .max_by_key(|d| (d.bounds.overlap(r), -d.bounds.centre_distance(r)))
}

/// Where a window at `from` first stands on its way to `to` on another
/// `monitor`: beside there, and wholly on `monitor` at either size. At its old
/// size a window hanging past an edge could lie mostly on the next monitor,
/// and take that one's scale instead.
pub fn way_in(from: Rect, to: Rect, monitor: Rect) -> Rect {
    let (w, h) = (from.w.max(to.w), from.h.max(to.h));
    let r = clamp_into(Rect { w, h, ..to }, monitor);
    Rect {
        x: r.x,
        y: r.y,
        ..from
    }
}

/// Whether a window that opened at `at` belongs at `last`, where it was saved.
/// The window-state plugin has put its corner there, or could not: it asks for
/// a corner on some monitor, and one past the left or top edge is on none.
pub fn reopens_at(last: Rect, at: Rect, displays: &[Display]) -> bool {
    let corner = Rect::new(last.x, last.y, 1, 1);
    (last.x, last.y) == (at.x, at.y)
        || (displays.iter().any(|d| d.bounds.overlap(&last) > 0)
            && displays.iter().all(|d| d.bounds.overlap(&corner) == 0))
}

/// Resize to `w` by `h` away from the edges it sits nearest, from where it stood
/// before its last resizes ([`resize_base`]), and as far past an edge as it hung
/// there ([`Stand`]). Returns that and the new rect.
pub fn regrow(
    from: Stand,
    last: Option<(Stand, Rect)>,
    w: i32,
    h: i32,
    monitor: Rect,
) -> (Stand, Rect) {
    let base = resize_base(from, last);
    let grown = grow_from_edges(base.rect, w, h, monitor);
    (base, keep_past(grown, monitor, base.past(monitor)))
}

/// Whether the gauge has the mouse now: while the pointer is `inside` its hit
/// areas, but not when it came there with a button `pressed` elsewhere.
/// Settings' sliders may bring the gauge under the pointer that moves them.
pub fn has_mouse(had: bool, inside: bool, pressed: bool) -> bool {
    inside && (had || !pressed)
}

/// Whether `a` and `b` start at the same spot, give or take a rounded pixel.
pub fn same_spot(a: Rect, b: Rect) -> bool {
    (a.x - b.x).abs() <= 1 && (a.y - b.y).abs() <= 1
}

/// Resize around a point: the content under (`px`, `py`) stays under it when
/// everything grows by `ratio`, as a map zooms around the pointer.
pub fn grow_from_point(old: Rect, w: i32, h: i32, px: i32, py: i32, ratio: f64) -> Rect {
    let x = px - ((px - old.x) as f64 * ratio).round() as i32;
    let y = py - ((py - old.y) as f64 * ratio).round() as i32;
    Rect { x, y, w, h }
}

/// The monitor home was saved on, as attached now: the one at the same bounds
/// (names like `\\.\DISPLAY1` are reassigned on re-plugging), else the one
/// with the same name, else the one nearest where home was.
fn find_display<'a>(home: &Home, displays: &'a [Display]) -> Option<&'a Display> {
    let saved = &home.display;
    displays
        .iter()
        .find(|d| d.bounds == saved.bounds)
        .or_else(|| {
            let name = saved.name.as_ref()?;
            displays.iter().find(|d| d.name.as_ref() == Some(name))
        })
        .or_else(|| nearest(&home.rect, displays))
}

/// Keep an edge that sat flush with the monitor's flush after a resize, so a
/// gauge docked on the screen edge over the taskbar stays docked through a
/// zoom around the pointer; one that hung past it still does ([`Stand`]).
pub fn keep_docked(stand: Stand, to: Rect, monitor: Rect) -> Rect {
    let from = stand.rect;
    let flush = |a: i32, b: i32| (a - b).abs() <= 1;
    let mut r = to;
    if flush(from.x + from.w, monitor.x + monitor.w) {
        r.x = monitor.x + monitor.w - r.w;
    } else if flush(from.x, monitor.x) {
        r.x = monitor.x;
    }
    if flush(from.y + from.h, monitor.y + monitor.h) {
        r.y = monitor.y + monitor.h - r.h;
    } else if flush(from.y, monitor.y) {
        r.y = monitor.y;
    }
    keep_past(r, monitor, stand.past(monitor))
}

/// Where home is now, for a window of `w` x `h` CSS pixels. Home keeps its
/// corner nearest the screen edges, as `grow_from_edges` does, so one parked
/// on the taskbar stays on it whatever the gauge's size; that corner's offset
/// is rescaled if the monitor's resolution changed, and the window is sized
/// at the monitor's own scale. One saved past an edge is as far past it
/// ([`keep_past`]), any other wholly on the monitor. `None` with no monitors.
pub fn home_rect(home: &Home, w: f64, h: f64, displays: &[Display]) -> Option<Rect> {
    let target = find_display(home, displays)?;
    let (saved, now) = (home.display.bounds, target.bounds);
    let was = home.rect;
    let right = 2 * was.x + was.w > 2 * saved.x + saved.w;
    let lower = 2 * was.y + was.h > 2 * saved.y + saved.h;
    let scaled = |offset: i32, to: i32, from: i32| {
        if from > 0 {
            (offset as f64 * to as f64 / from as f64).round() as i32
        } else {
            offset
        }
    };
    let ax = if right { was.x + was.w } else { was.x };
    let ay = if lower { was.y + was.h } else { was.y };
    let ax = now.x + scaled(ax - saved.x, now.w, saved.w);
    let ay = now.y + scaled(ay - saved.y, now.h, saved.h);
    let (w, h) = target.physical(w, h);
    let x = if right { ax - w } else { ax };
    let y = if lower { ay - h } else { ay };
    let (off_x, off_y) = shares(was, saved);
    let hung = (past(off_x), past(off_y));
    Some(keep_past(Rect::new(x, y, w, h), now, hung))
}

/// The spot with no home saved: over the taskbar of `primary`, 220 CSS pixels
/// in from its right edge, sized at its scale.
pub fn default_rect(primary: &Display, w: f64, h: f64) -> Rect {
    let m = primary.bounds;
    let (w, h) = primary.physical(w, h);
    let inset = (220.0 * primary.scale).round() as i32;
    clamp_into(Rect::new(m.x + m.w - w - inset, m.y + m.h - h, w, h), m)
}

/// A rectangle the frontend reported, in CSS pixels from the window's
/// top-left, as physical desktop edges (left, top, right, bottom) for a window
/// at `origin` of `size` and display `scale`: grown by `margin` each way, then,
/// when `band` is given, kept that far inside the window's own edges.
pub fn hit_area(
    css: [f64; 4],
    origin: (f64, f64),
    size: (f64, f64),
    scale: f64,
    margin: f64,
    band: Option<f64>,
) -> (f64, f64, f64, f64) {
    let left = origin.0 + css[0] * scale - margin;
    let top = origin.1 + css[1] * scale - margin;
    let right = left + css[2] * scale + margin * 2.0;
    let bottom = top + css[3] * scale + margin * 2.0;
    match band {
        None => (left, top, right, bottom),
        Some(b) => (
            left.max(origin.0 + b),
            top.max(origin.1 + b),
            right.min(origin.0 + size.0 - b),
            bottom.min(origin.1 + size.1 - b),
        ),
    }
}

/// Whether (`x`, `y`) lies within edges from `hit_area`, edges included.
pub fn contains((left, top, right, bottom): (f64, f64, f64, f64), x: f64, y: f64) -> bool {
    x >= left && x <= right && y >= top && y <= bottom
}

/// How far inside the window's edges tao's Linux resize band reaches, in
/// physical pixels at display `scale`.
pub fn resize_inset(scale: f64) -> f64 {
    const TAO_RESIZE_BORDER: f64 = 5.0; // tao's linux/event_loop.rs
    (TAO_RESIZE_BORDER + 1.0) * scale
}

/// How far a window's rect reaches past its visible frame on each side: the
/// invisible resize borders `GetWindowRect` counts and the DWM extended frame
/// bounds leave out.
#[cfg_attr(not(windows), allow(dead_code))]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Insets {
    pub left: i32,
    pub top: i32,
    pub right: i32,
    pub bottom: i32,
}

/// The left and right halves of a work area. The left takes the floor of half
/// the width and the right the rest, so they meet with no gap or overlap and
/// fill it exactly, whatever the width's parity or the origin's sign.
#[cfg_attr(not(windows), allow(dead_code))]
pub fn halves(work: Rect) -> (Rect, Rect) {
    let left = work.w.div_euclid(2);
    (
        Rect::new(work.x, work.y, left, work.h),
        Rect::new(work.x + left, work.y, work.w - left, work.h),
    )
}

/// The insets of a window whose rect is `window` and whose visible frame is
/// `frame`, both in the same (physical) pixels. A side where the frame reaches
/// past the rect, which a real frame never does, counts as none.
#[cfg_attr(not(windows), allow(dead_code))]
pub fn frame_insets(window: Rect, frame: Rect) -> Insets {
    Insets {
        left: (frame.x - window.x).max(0),
        top: (frame.y - window.y).max(0),
        right: (window.right() - frame.right()).max(0),
        bottom: (window.bottom() - frame.bottom()).max(0),
    }
}

/// The rect to give a window with insets `by` so its visible frame lands on
/// `visible`.
#[cfg_attr(not(windows), allow(dead_code))]
pub fn widen(visible: Rect, by: Insets) -> Rect {
    Rect::new(
        visible.x - by.left,
        visible.y - by.top,
        visible.w + by.left + by.right,
        visible.h + by.top + by.bottom,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    const SCREEN: Rect = Rect {
        x: 0,
        y: 0,
        w: 1920,
        h: 1080,
    };

    fn display(name: &str, bounds: Rect) -> Display {
        Display {
            name: Some(name.into()),
            bounds,
            scale: 1.0,
        }
    }

    fn home(rect: Rect, display: Display) -> Home {
        Home { rect, display }
    }

    #[test]
    fn clamp_pulls_an_overhang_back_on_screen() {
        assert_eq!(
            clamp_into(Rect::new(1700, 1050, 420, 100), SCREEN),
            Rect::new(1500, 980, 420, 100)
        );
        assert_eq!(
            clamp_into(Rect::new(-50, -20, 420, 100), SCREEN),
            Rect::new(0, 0, 420, 100)
        );
        assert_eq!(
            clamp_into(Rect::new(10, 10, 420, 100), SCREEN),
            Rect::new(10, 10, 420, 100)
        );
    }

    #[test]
    fn clamp_keeps_an_oversized_window_at_the_top_left() {
        assert_eq!(
            clamp_into(Rect::new(300, 300, 4000, 100), SCREEN),
            Rect::new(0, 300, 4000, 100)
        );
    }

    #[test]
    fn a_gauge_parked_low_grows_upward() {
        // Over the taskbar, bottom-right: a new row must not push it off screen.
        let old = Rect::new(1280, 1022, 420, 58);
        assert_eq!(
            grow_from_edges(old, 420, 100, SCREEN),
            Rect::new(1280, 980, 420, 100)
        );
        assert_eq!(
            grow_from_edges(old, 500, 58, SCREEN),
            Rect::new(1200, 1022, 500, 58)
        );
    }

    #[test]
    fn a_gauge_parked_high_and_left_grows_down_and_right() {
        let old = Rect::new(20, 20, 420, 58);
        assert_eq!(
            grow_from_edges(old, 500, 100, SCREEN),
            Rect::new(20, 20, 500, 100)
        );
    }

    #[test]
    fn edges_are_judged_against_the_gauges_own_monitor() {
        // Left half of a second monitor sitting to the right of the first.
        let right = Rect::new(1920, 0, 1920, 1080);
        let old = Rect::new(2000, 20, 420, 58);
        assert_eq!(
            grow_from_edges(old, 500, 100, right),
            Rect::new(2000, 20, 500, 100)
        );
    }

    /// Screens a meter may be on: the first, one right of it, one left of and
    /// above it, a tall one, and one at 1.5 scale (its size in its own pixels).
    const SCREENS: [Rect; 5] = [
        SCREEN,
        Rect {
            x: 1920,
            y: 0,
            w: 2560,
            h: 1440,
        },
        Rect {
            x: -2560,
            y: -360,
            w: 2560,
            h: 1440,
        },
        Rect {
            x: -1080,
            y: 200,
            w: 1080,
            h: 1920,
        },
        Rect {
            x: 1920,
            y: -540,
            w: 2880,
            h: 1620,
        },
    ];

    #[test]
    fn the_ends_of_the_travel_are_flush_with_the_edges_at_any_size() {
        for m in SCREENS {
            for (w, h) in [(420, 58), (315, 44), (991, 137), (m.w - 1, m.h - 1)] {
                let r = Rect::new(m.x + 7, m.y + 9, w, h);
                let low = at_shares(r, m, Some(0.0), Some(0.0));
                assert_eq!(low, Rect::new(m.x, m.y, w, h));
                assert_eq!(shares(low, m), (Some(0.0), Some(0.0)));
                let high = at_shares(r, m, Some(1.0), Some(1.0));
                assert_eq!((high.x + w, high.y + h), (m.x + m.w, m.y + m.h));
                assert_eq!(shares(high, m), (Some(1.0), Some(1.0)));
            }
        }
    }

    #[test]
    fn a_share_leads_back_to_the_pixel_it_was_read_from() {
        for m in SCREENS {
            for step in 0..=(m.w - 420) {
                let r = Rect::new(m.x + step, m.y + step.min(m.h - 58), 420, 58);
                let (x, y) = shares(r, m);
                assert_eq!(at_shares(Rect::new(m.x, m.y, 420, 58), m, x, y), r);
            }
        }
    }

    #[test]
    fn one_slider_moves_one_way_only() {
        let r = Rect::new(-2000, 300, 420, 58);
        let m = SCREENS[2];
        assert_eq!(
            at_shares(r, m, Some(1.0), None),
            Rect::new(-420, 300, 420, 58)
        );
        assert_eq!(
            at_shares(r, m, None, Some(0.0)),
            Rect::new(-2000, -360, 420, 58)
        );
        assert_eq!(at_shares(r, m, None, None), r);
    }

    #[test]
    fn a_window_as_large_as_its_screen_has_no_travel() {
        for (w, h) in [(SCREEN.w, SCREEN.h), (SCREEN.w + 300, SCREEN.h + 40)] {
            let r = Rect::new(0, 0, w, h);
            assert_eq!(shares(r, SCREEN), (None, None));
            assert_eq!(at_shares(r, SCREEN, Some(1.0), Some(0.5)), r);
        }
        // Wide as the screen, it still moves up and down.
        let r = Rect::new(0, 200, SCREEN.w, 100);
        let (x, y) = shares(r, SCREEN);
        assert!(x.is_none() && y.is_some());
        assert_eq!(at_shares(r, SCREEN, Some(0.7), Some(1.0)).y, 980);
    }

    /// Every place past an edge a slider reaches: each edge, a corner, and how far.
    const PLACES: [(Option<f64>, Option<f64>); 8] = [
        (Some(-0.1), Some(0.5)),
        (Some(1.1), Some(0.5)),
        (Some(0.5), Some(-0.1)),
        (Some(0.5), Some(1.1)),
        (Some(-0.06), Some(1.0)),
        (Some(0.0), Some(1.06)),
        (Some(1.1), Some(1.1)),
        (Some(-0.1), Some(-0.1)),
    ];

    /// A window put at `rect` on SCREEN.
    fn stand(rect: Rect) -> Stand {
        Stand::new(rect, SCREEN)
    }

    /// How far `r` hangs past the left, right, top and bottom of `m`.
    fn over(r: Rect, m: Rect) -> [i32; 4] {
        [
            m.x - r.x,
            r.right() - m.right(),
            m.y - r.y,
            r.bottom() - m.bottom(),
        ]
        .map(|v| v.max(0))
    }

    #[test]
    fn a_share_and_its_pixel_agree_with_the_settings_page() {
        let mut cases = 0;
        for line in include_str!("meter_shares.txt").lines() {
            let Ok([len, screen, share, start]) =
                <[f64; 4]>::try_from(line.split(' ').flat_map(str::parse).collect::<Vec<_>>())
            else {
                assert!(line.starts_with('#'), "{line}");
                continue;
            };
            assert_eq!(
                f64::from(at_share(share, len as i32, 0, screen as i32)),
                start,
                "{line}"
            );
            cases += 1;
        }
        assert!(cases > 100);
    }

    #[test]
    fn past_an_edge_the_slider_counts_the_meters_own_size() {
        for m in SCREENS {
            for (w, h) in [(420, 58), (300, 32), (991, 137), (7, 5), (m.w - 1, m.h - 1)] {
                let at = |x, y| at_shares(Rect::new(m.x, m.y, w, h), m, Some(x), Some(y));
                assert_eq!(over(at(-0.1, -0.1), m), [w / 4, 0, h / 4, 0]);
                assert_eq!(over(at(1.1, 1.1), m), [0, w / 4, 0, h / 4]);
                // No further, whatever is asked.
                assert_eq!(at(-9.0, f64::MIN), at(-0.1, -0.1));
                assert_eq!(at(9.0, f64::MAX), at(1.1, 1.1));
                // In between it is linear, and each pixel has a share that leads back to it.
                for step in 0..=w / 4 {
                    for x in [m.x - step, m.right() - w + step] {
                        let r = Rect::new(x, m.y, w, h);
                        let share = shares(r, m).0.unwrap();
                        let past = if x <= m.x { -share } else { share - 1.0 };
                        let want = 0.1 * f64::from(step) / f64::from(w / 4);
                        assert!((past - want).abs() < 1e-9, "{x} of {w}: {share}");
                        assert_eq!(at_shares(at(0.5, 0.0), m, Some(share), None), r);
                    }
                }
            }
        }
    }

    #[test]
    fn a_place_further_out_than_a_quarter_reads_as_the_end_of_the_slider() {
        let r = Rect::new(100, 100, 420, 58);
        assert_eq!(at_shares(r, SCREEN, Some(f64::NAN), Some(f64::INFINITY)), r);
        // Dragged further out by hand: read as at the end of the slider.
        let far = Rect::new(-300, 1070, 420, 58);
        assert_eq!(shares(far, SCREEN), (Some(-0.1), Some(1.1)));
        // Too small to have a quarter: at the edge.
        let speck = Rect::new(-1, 1079, 3, 3);
        assert_eq!(shares(speck, SCREEN), (Some(0.0), Some(1.0)));
        // Moving one way, the other keeps its place, a quarter off at most.
        let own = display("A", SCREEN);
        let slid = |r| landed(stand(r), &own, &own, Some(0.0), None);
        assert_eq!(slid(far), Rect::new(0, 1080 - 58 + 14, 420, 58));
        assert_eq!(slid(Rect::new(500, 1030, 420, 58)).y, 1030);
    }

    #[test]
    fn a_resize_past_an_edge_keeps_the_share_that_is_off() {
        for m in SCREENS {
            for (x, y) in PLACES {
                let from = at_shares(Rect::new(m.x, m.y, 420, 100), m, x, y);
                let (mut at, mut last) = (from, None);
                let on = |rect| Stand::new(rect, m);
                for (w, h) in [(462, 110), (990, 236), (640, 32), (315, 75), (420, 100)] {
                    let grown = regrow(on(at), last, w, h, m);
                    (at, last) = (grown.1, Some(grown));
                    // Off the same edges by the same share, and wholly on at the others.
                    for (side, len) in [(0, w), (1, w), (2, h), (3, h)] {
                        let of = if side < 2 { 105.0 } else { 25.0 };
                        let share = f64::from(over(from, m)[side]) / of;
                        let want = (share * f64::from(len / 4)).round() as i32;
                        assert_eq!(over(at, m)[side], want, "{from:?} at {w} by {h}");
                    }
                }
                assert_eq!(at, from, "and back at its size it is where it was");
            }
        }
        // Grown as wide as its screen it cannot hang; small again, it does.
        let from = Rect::new(-60, 400, 420, 100);
        let full = regrow(stand(from), None, 1920, 110, SCREEN);
        assert_eq!(full.1.x, 0);
        let small = regrow(stand(full.1), Some(full), 420, 100, SCREEN).1;
        assert_eq!(small, from);
        // Dragged out by hand further than a quarter, a resize brings it back to one.
        let far = Rect::new(1800, 1060, 420, 100);
        let (_, to) = regrow(stand(far), None, 440, 104, SCREEN);
        assert_eq!(over(to, SCREEN), [0, 110, 0, 26]);
    }

    #[test]
    fn a_resize_never_pushes_a_meter_past_an_edge() {
        for from in [
            Rect::new(0, 0, 420, 100),      // flush
            Rect::new(1500, 980, 420, 100), // flush
            Rect::new(740, 480, 420, 100),  // it would outgrow the right edge
            Rect::new(1499, 979, 420, 100), // one pixel in
        ] {
            let (_, to) = regrow(stand(from), None, 1300, 700, SCREEN);
            assert_eq!(over(to, SCREEN), [0; 4], "{from:?}");
            let zoomed = grow_from_point(from, 1300, 700, from.x + 9, from.y + 9, 3.1);
            assert_eq!(
                over(keep_docked(stand(from), zoomed, SCREEN), SCREEN),
                [0; 4]
            );
        }
    }

    #[test]
    fn a_zoom_around_the_pointer_keeps_the_share_that_is_off() {
        for (x, y) in PLACES {
            let from = at_shares(Rect::new(0, 0, 420, 100), SCREEN, x, y);
            let (px, py) = (from.x + 200, from.y + 50);
            let zoomed = grow_from_point(from, 840, 200, px, py, 2.0);
            let to = keep_docked(stand(from), zoomed, SCREEN);
            assert_eq!((to.w, to.h), (840, 200));
            assert_eq!(over(to, SCREEN), over(from, SCREEN).map(|v| 2 * v));
        }
    }

    #[test]
    fn past_an_edge_beside_another_monitor_it_is_still_on_its_own() {
        // The same size and at 1.5 scale, on either side and above and below.
        let own = display("A", SCREEN);
        let beside = [
            Rect::new(1920, 0, 2880, 1620),
            Rect::new(-1920, 0, 1920, 1080),
            Rect::new(0, 1080, 1920, 1080),
            Rect::new(0, -1620, 2880, 1620),
        ];
        let all: Vec<_> = beside.into_iter().map(|b| display("B", b)).collect();
        let all = [all, vec![own.clone()]].concat();
        for (x, y) in PLACES {
            let r = at_shares(Rect::new(0, 0, 640, 44), SCREEN, x, y);
            assert_eq!(nearest(&r, &all), Some(&own));
            let mid = Rect::new(r.x + r.w / 2, r.y + r.h / 2, 1, 1);
            assert!(SCREEN.overlap(&mid) > 0);
        }
    }

    #[test]
    fn on_the_way_to_another_monitor_it_stands_wholly_on_it_at_either_size() {
        for (was, scale) in [(1.0, 1.5), (2.0, 1.0), (1.0, 3.0)] {
            let here = Display {
                scale: was,
                ..display("A", Rect::new(-3840, 0, 3840, 2160))
            };
            let there = Display {
                scale,
                ..display("B", SCREEN)
            };
            let from = Rect::new(-2000, 300, 420, 58);
            for (x, y) in PLACES {
                let on = here.bounds;
                let to = landed(Stand::new(from, on), &here, &there, x, y);
                assert_eq!(shares(to, SCREEN).0.map(|s| s < 0.0), x.map(|s| s < 0.0));
                let first = way_in(from, to, SCREEN);
                assert_eq!((first.w, first.h), (from.w, from.h));
                assert_eq!(over(first, SCREEN), [0; 4]);
                let resized = Rect::new(first.x, first.y, to.w, to.h);
                assert_eq!(over(resized, SCREEN), [0; 4]);
            }
        }
        // A place wholly on it is gone to at once.
        let to = Rect::new(500, 200, 630, 87);
        let first = way_in(Rect::new(-900, 0, 420, 58), to, SCREEN);
        assert_eq!(first, Rect::new(500, 200, 420, 58));
    }

    #[test]
    fn a_window_reopens_where_it_was_saved_past_any_edge() {
        let one = [display("A", SCREEN)];
        let opened = Rect::new(1280, 1022, 420, 64);
        // Its corner is on no monitor, so the plugin left it where it opened.
        for last in [
            Rect::new(-105, 400, 420, 100),
            Rect::new(400, -25, 420, 100),
            Rect::new(-105, -25, 420, 100),
        ] {
            assert!(reopens_at(last, opened, &one), "{last:?}");
        }
        // Its corner is on one, so the plugin put it there.
        let right = Rect::new(1605, 1005, 420, 100);
        assert!(reopens_at(right, Rect::new(1605, 1005, 420, 64), &one));
        // Saved somewhere else than the plugin's place, or on a monitor now gone.
        assert!(!reopens_at(Rect::new(500, 500, 420, 100), opened, &one));
        assert!(!reopens_at(Rect::new(2000, 500, 420, 100), opened, &one));
        assert!(!reopens_at(Rect::new(-700, 500, 420, 100), opened, &one));
        assert!(!reopens_at(right, opened, &[]));
    }

    /// Every way the app places a window again on SCREEN, each at its own size:
    /// a resize or a restart, a pinned zoom, and a slider moving the other way.
    fn placed_again(from: Stand) -> [(&'static str, Rect); 4] {
        let (own, r) = (display("A", SCREEN), from.rect);
        let (w, h) = (r.w, r.h);
        [
            ("resized", regrow(from, None, w, h, SCREEN).1),
            ("zoomed", keep_docked(from, r, SCREEN)),
            ("slid down", landed(from, &own, &own, None, Some(0.5))),
            ("slid across", landed(from, &own, &own, Some(0.5), None)),
        ]
    }

    #[test]
    fn a_screen_that_shrank_or_went_away_pushes_nothing_past_an_edge() {
        let large = Rect::new(0, 0, 2560, 1440);
        let left = Rect::new(-1920, 0, 1920, 1080);
        let right = Rect::new(1920, 0, 2560, 1440);
        for (rect, on, back) in [
            // Over the taskbar, in the corner, and in the open.
            (Rect::new(300, 1340, 420, 100), large, (300, 980)),
            (Rect::new(2140, 1340, 420, 100), large, (1500, 980)),
            (Rect::new(1800, 500, 420, 100), large, (1500, 500)),
            // On a screen that is gone, one of them over the edge between the two.
            (Rect::new(-1500, 500, 420, 100), left, (0, 500)),
            (Rect::new(-315, 500, 420, 100), left, (0, 500)),
            (Rect::new(1815, 1200, 420, 100), right, (1500, 980)),
        ] {
            for (how, to) in placed_again(Stand::new(rect, on)) {
                assert_eq!(over(to, SCREEN), [0; 4], "{rect:?} {how}");
                let (x, y) = (how != "slid across", how != "slid down");
                assert!(!x || to.x == back.0, "{rect:?} {how} {to:?}");
                assert!(!y || to.y == back.1, "{rect:?} {how} {to:?}");
            }
            // The next resizes grow from there and end there.
            let first = regrow(Stand::new(rect, on), None, 420, 100, SCREEN);
            let next = regrow(stand(first.1), Some(first), 840, 200, SCREEN);
            assert_eq!(over(next.1, SCREEN), [0; 4]);
            let last = regrow(stand(next.1), Some(next), 420, 100, SCREEN);
            assert_eq!(last.1, Rect::new(back.0, back.1, 420, 100));
        }
    }

    #[test]
    fn past_an_edge_of_a_screen_that_changed_it_is_as_far_past_the_new_one() {
        let large = Rect::new(0, 0, 2560, 1440);
        // 42 of 420 off the right, 10 of 100 off the bottom.
        let from = Stand::new(Rect::new(2182, 1350, 420, 100), large);
        for (how, to) in placed_again(from) {
            let off = [0, 42, 0, 10];
            let want = match how {
                "slid across" => [0, 0, 0, off[3]],
                "slid down" => [0, off[1], 0, 0],
                _ => off,
            };
            assert_eq!(over(to, SCREEN), want, "{how}");
        }
        let (_, twice) = regrow(from, None, 840, 200, SCREEN);
        assert_eq!(over(twice, SCREEN), [0, 84, 0, 20]);
        // The screen grew: nowhere near an edge now, it stays where it is.
        let rect = Rect::new(1605, 1005, 420, 100);
        let own = display("A", large);
        assert_eq!(regrow(stand(rect), None, 420, 100, large).1, rect);
        assert_eq!(keep_docked(stand(rect), rect, large), rect);
        assert_eq!(landed(stand(rect), &own, &own, Some(0.0), None).y, 1005);
    }

    /// `put` as the system leaves it at another scale: its corner kept.
    fn scaled(put: Rect, scale: f64) -> Stand {
        let sized = |v: i32| (f64::from(v) * scale).round() as i32;
        let (w, h) = (sized(put.w), sized(put.h));
        let own = [display("A", SCREEN)];
        stand(put).now_at(Rect { w, h, ..put }, &own, &own)
    }

    #[test]
    fn a_larger_scale_alone_pushes_nothing_past_an_edge() {
        // Over the taskbar, in the corner, and a pixel short of both edges.
        for (x, y) in [(300, 1016), (1500, 1016), (1499, 1015)] {
            for scale in [1.25, 1.5] {
                let from = scaled(Rect::new(x, y, 420, 64), scale);
                assert!(over(from.rect, SCREEN)[3] > 0);
                for (how, to) in placed_again(from) {
                    assert_eq!(over(to, SCREEN), [0; 4], "{x} at {scale}: {how}");
                    assert_eq!((to.w, to.h), (from.rect.w, from.rect.h));
                }
                assert_eq!(over(from.settled(SCREEN), SCREEN), [0; 4]);
            }
        }
        // Put 42 of 420 past the right and 16 of 64 past the bottom, it still is.
        let from = scaled(Rect::new(1542, 1032, 420, 64), 1.5);
        let to = regrow(from, None, 630, 96, SCREEN).1;
        assert_eq!(over(to, SCREEN), [0, 63, 0, 24]);
        assert_eq!(from.settled(SCREEN), to);
    }

    #[test]
    fn among_the_same_monitors_only_another_size_is_the_systems_doing() {
        let from = stand(Rect::new(1500, 980, 420, 100));
        let own = [display("A", SCREEN)];
        // Moved past an edge at its size, by a window manager's own drag: put there.
        let moved = Rect::new(1542, 980, 420, 100);
        assert_eq!(from.now_at(moved, &own, &own), stand(moved));
        // At another size, its place is still the one it was put at.
        for (w, h) in [(420, 125), (525, 100)] {
            let now = from.now_at(Rect::new(1500, 980, w, h), &own, &own);
            assert_eq!((now.put, now.on), (from.put, SCREEN));
        }
        let larger = from.now_at(Rect::new(1500, 980, 525, 125), &own, &own);
        assert_eq!(larger.now_at(from.put, &own, &own), from);
    }

    #[test]
    fn moved_by_the_system_as_the_monitors_changed_it_hangs_as_it_was_put() {
        let left = Rect::new(-1920, 0, 1920, 1080);
        let right = Rect::new(1920, 0, 1920, 1080);
        let two = |a, b| vec![display("A", a), display("B", b)];
        let (a_first, b_first) = (two(SCREEN, right), two(left, SCREEN));
        let b_alone = vec![display("B", SCREEN)];
        for (then, on, put, now, moved, back) in [
            // B, right of A, becomes the primary one, so both move left: the
            // meter hangs 10 px past A's outer edge, then past B's.
            (&a_first, SCREEN, -10, &b_first, -1930, -1930),
            (&a_first, right, 3430, &b_first, 1510, 1510),
            // It was wholly on A, unplugged, and is left past the edge of B,
            // which was beside A or takes its very place.
            (&b_first, left, -420, &b_alone, 1605, 1500),
            (&a_first, SCREEN, 300, &b_alone, 1605, 1500),
        ] {
            let at = |x| Rect::new(x, 500, 420, 64);
            let from = Stand::new(at(put), on).now_at(at(moved), then, now);
            let m = nearest(&from.rect, now).unwrap().bounds;
            assert_eq!(regrow(from, None, 420, 64, m).1, at(back), "put at {put}");
            assert_eq!(from.settled(m), at(back), "home, put at {put}");
        }
    }

    #[test]
    fn moved_to_another_monitor_by_hand_it_was_put_there() {
        let right = Rect::new(1920, 0, 1920, 1080);
        let two = [display("A", SCREEN), display("B", right)];
        // By a window manager's own drag, 10 px past the other one's far edge.
        let moved = Rect::new(3430, 500, 420, 64);
        let from = stand(Rect::new(300, 500, 420, 64)).now_at(moved, &two, &two);
        assert_eq!(from, Stand::new(moved, right));
        assert_eq!(regrow(from, None, 420, 64, right).1, moved);
    }

    #[test]
    fn a_smaller_scale_keeps_the_share_that_is_off() {
        for (x, y) in PLACES {
            let put = at_shares(Rect::new(0, 0, 640, 96), SCREEN, x, y);
            let from = scaled(put, 0.5);
            let to = regrow(from, None, 320, 48, SCREEN).1;
            assert_eq!(
                over(to, SCREEN),
                over(put, SCREEN).map(|v| v / 2),
                "{put:?}"
            );
            assert_eq!(over(from.settled(SCREEN), SCREEN), over(to, SCREEN));
        }
        // Moved away from there at that size, either way, it is not brought back.
        let from = scaled(Rect::new(1440, 1008, 640, 96), 0.5);
        let own = [display("A", SCREEN)];
        for (x, y) in [(800, 500), (800, 1008), (1440, 500)] {
            let rect = Rect::new(x, y, 320, 48);
            let away = from.now_at(rect, &own, &own);
            assert_eq!(regrow(away, None, 320, 48, SCREEN).1, rect);
        }
    }

    #[test]
    fn sent_to_another_screen_it_stands_on_that_one_before_it_arrives() {
        let left = Rect::new(-1920, 0, 1920, 1080);
        let all = [display("A", left), display("B", SCREEN)];
        // Past the right screen's far edge, and past the edge the two share.
        for (x, off) in [(1510, [0, 10, 0, 0]), (-105, [105, 0, 0, 0])] {
            let to = Rect::new(x, 500, 420, 100);
            let there = Stand::sent(to, &all).unwrap();
            assert_eq!(there, stand(to));
            let next = regrow(there, None, 420, 100, SCREEN).1;
            assert_eq!((next, over(next, SCREEN)), (to, off));
        }
        assert_eq!(Stand::sent(SCREEN, &[]), None);
    }

    #[test]
    fn home_set_outside_a_shrunken_screen_is_wholly_on_it() {
        let large = Rect::new(0, 0, 2560, 1440);
        let own = [display("A", SCREEN)];
        let saved = |at: Stand| {
            let h = home(at.settled(SCREEN), own[0].clone());
            home_rect(&h, 420.0, 100.0, &own).unwrap()
        };
        let low = Rect::new(300, 1340, 420, 100);
        assert_eq!(saved(Stand::new(low, large)), Rect::new(300, 980, 420, 100));
        // Anywhere it was put on its own screen, home is that very place.
        for (x, y) in PLACES {
            let at = at_shares(Rect::new(0, 0, 420, 100), SCREEN, x, y);
            assert_eq!(stand(at).settled(SCREEN), at);
            assert_eq!(saved(stand(at)), at);
        }
    }

    #[test]
    fn a_place_an_older_version_saved_hangs_a_quarter_at_most() {
        let again = |rect| {
            let from = Stand::guess(rect, SCREEN);
            regrow(from, None, 420, 100, SCREEN).1
        };
        for (saved, to) in [
            // Up to a quarter off, on either axis: hung there by hand.
            (Rect::new(-105, 400, 420, 100), (-105, 400)),
            (Rect::new(1605, 1005, 420, 100), (1605, 1005)),
            (Rect::new(700, -8, 420, 100), (700, -8)),
            // Further: from a larger screen, wholly on it.
            (Rect::new(1800, 900, 420, 100), (1500, 900)),
            (Rect::new(-106, 400, 420, 100), (0, 400)),
            (Rect::new(300, 1340, 420, 100), (300, 980)),
            // Each way on its own.
            (Rect::new(1800, 1005, 420, 100), (1500, 1005)),
            (Rect::new(500, 500, 420, 100), (500, 500)),
        ] {
            assert_eq!(again(saved), Rect::new(to.0, to.1, 420, 100), "{saved:?}");
        }
    }

    #[test]
    fn sizing_up_and_back_down_ends_where_it_began() {
        // Just left of the middle: larger, it would pass into the right half.
        for from in [
            Rect::new(740, 480, 420, 100),
            Rect::new(1400, 980, 420, 100),
            Rect::new(0, 0, 420, 100),
        ] {
            let (mut at, mut last) = (from, None);
            for zoom in [1.1, 1.5, 2.358, 1.5, 0.751, 1.0] {
                let (w, h) = ((420.0 * zoom) as i32, (100.0 * zoom) as i32);
                let grown = regrow(stand(at), last, w, h, SCREEN);
                (at, last) = (grown.1, Some(grown));
            }
            assert_eq!(at, from);
        }
        // Moved since, it grows from where it is now.
        let moved = stand(Rect::new(5, 5, 420, 100));
        let base = stand(Rect::new(740, 480, 420, 100));
        let last = Some((base, Rect::new(700, 480, 460, 110)));
        assert_eq!(resize_base(moved, last), moved);
        // Never off its screen, however large.
        let from = stand(Rect::new(1700, 900, 220, 100));
        let (base, to) = regrow(from, None, 2000, 300, SCREEN);
        assert_eq!((base.rect.x, to), (1700, Rect::new(0, 700, 2000, 300)));
    }

    #[test]
    fn brought_back_to_a_screen_of_another_scale_it_stands_where_it_stood() {
        let small = display("A", Rect::new(-1920, 0, 1920, 1080));
        let large = Display {
            scale: 1.5,
            ..display("B", Rect::new(0, 0, 2880, 1620))
        };
        let was = Rect::new(-1500, 300, 420, 58);
        let (x, y) = shares(was, small.bounds);
        let on = |rect, d: &Display| Stand::new(rect, d.bounds);
        let there = landed(on(was, &small), &small, &large, Some(1.0), Some(1.0));
        assert_eq!(there, Rect::new(2880 - 630, 1620 - 87, 630, 87));
        assert_eq!(landed(on(there, &large), &large, &small, x, y), was);
        // On its own screen only the place changes.
        let here = landed(on(was, &small), &small, &small, Some(0.0), None);
        assert_eq!(here, Rect::new(-1920, 300, 420, 58));
        // At the size it has there, home reads as home.
        let home = default_rect(&large, 420.0, 58.0);
        let again = default_rect(&large, f64::from(home.w) / 1.5, f64::from(home.h) / 1.5);
        assert!(same_spot(home, again));
    }

    #[test]
    fn a_button_pressed_elsewhere_keeps_the_mouse_from_the_gauge() {
        assert!(!has_mouse(false, true, true), "it came under a held slider");
        assert!(has_mouse(false, true, false));
        assert!(has_mouse(true, true, true), "a press on the gauge itself");
        assert!(!has_mouse(true, false, true) && !has_mouse(true, false, false));
    }

    #[test]
    fn the_same_spot_forgives_one_rounded_pixel() {
        let r = Rect::new(-10, 20, 420, 58);
        assert!(same_spot(r, Rect::new(-11, 21, 300, 40)));
        assert!(!same_spot(r, Rect::new(-12, 20, 420, 58)));
        assert!(!same_spot(r, Rect::new(-10, 22, 420, 58)));
    }

    #[test]
    fn zoom_keeps_the_point_under_the_pointer() {
        // Pointer on the grip, 20px in and 30px down from the window's corner.
        let old = Rect::new(1000, 900, 420, 100);
        let new = grow_from_point(old, 462, 110, 1020, 930, 1.1);
        assert_eq!(new, Rect::new(998, 897, 462, 110));
        // The grip point is 22px in and 33px down at the new size: still under the pointer.
        assert_eq!((1020 - new.x, 930 - new.y), (22, 33));
    }

    #[test]
    fn an_edge_flush_with_the_monitor_stays_flush() {
        // Bottom on the screen edge, over the taskbar; zooming out around the
        // pointer would lift it.
        let from = Rect::new(1280, 980, 420, 100);
        let zoomed = grow_from_point(from, 382, 91, 1290, 1050, 1.0 / 1.1);
        assert_ne!(zoomed.y + zoomed.h, 1080);
        let kept = keep_docked(stand(from), zoomed, SCREEN);
        assert_eq!((kept.x, kept.y + kept.h), (zoomed.x, 1080));
    }

    #[test]
    fn a_right_edge_flush_with_the_monitor_stays_flush() {
        let from = Rect::new(1500, 400, 420, 100);
        let zoomed = grow_from_point(from, 462, 110, 1510, 450, 1.1);
        let kept = keep_docked(stand(from), zoomed, SCREEN);
        assert_eq!(kept.x + kept.w, 1920);
    }

    #[test]
    fn a_floating_gauge_is_left_where_the_zoom_put_it() {
        let from = Rect::new(600, 400, 420, 100);
        let zoomed = grow_from_point(from, 462, 110, 610, 450, 1.1);
        assert_eq!(keep_docked(stand(from), zoomed, SCREEN), zoomed);
    }

    #[test]
    fn zoom_out_then_in_returns_home() {
        let old = Rect::new(1000, 900, 420, 100);
        let out = grow_from_point(old, 382, 91, 1020, 930, 1.0 / 1.1);
        let back = grow_from_point(out, 420, 100, 1020, 930, 1.1);
        assert_eq!(back, old);
    }

    #[test]
    fn home_returns_exactly_where_it_was_saved() {
        let h = home(Rect::new(1280, 1022, 420, 58), display("DP-1", SCREEN));
        let now = [display("DP-1", SCREEN)];
        assert_eq!(
            home_rect(&h, 420.0, 58.0, &now),
            Some(Rect::new(1280, 1022, 420, 58))
        );
    }

    #[test]
    fn home_on_the_taskbar_stays_on_it_at_another_size() {
        // Saved zoomed in with two rows, bottom on the screen edge.
        let h = home(Rect::new(900, 880, 960, 200), display("DP-1", SCREEN));
        let now = [display("DP-1", SCREEN)];
        assert_eq!(
            home_rect(&h, 420.0, 58.0, &now),
            Some(Rect::new(1440, 1022, 420, 58))
        );
    }

    #[test]
    fn home_on_a_second_monitor_follows_it_by_name() {
        let second = Rect::new(1920, 0, 2560, 1440);
        let h = home(Rect::new(2100, 1300, 420, 58), display("DP-2", second));
        // The second monitor now sits to the left of the first.
        let moved = Rect::new(-2560, 0, 2560, 1440);
        let now = [display("DP-1", SCREEN), display("DP-2", moved)];
        assert_eq!(
            home_rect(&h, 420.0, 58.0, &now),
            Some(Rect::new(-2380, 1300, 420, 58))
        );
    }

    #[test]
    fn a_reassigned_name_does_not_beat_matching_bounds() {
        // Saved on the laptop panel as DISPLAY1; after docking, the external
        // monitor took that name and the panel became DISPLAY2.
        let h = home(Rect::new(100, 100, 420, 58), display("DISPLAY1", SCREEN));
        let now = [
            display("DISPLAY1", Rect::new(1920, 0, 2560, 1440)),
            display("DISPLAY2", SCREEN),
        ];
        assert_eq!(
            home_rect(&h, 420.0, 58.0, &now),
            Some(Rect::new(100, 100, 420, 58))
        );
    }

    #[test]
    fn home_on_an_unplugged_monitor_falls_to_the_nearest() {
        let second = Rect::new(1920, 0, 1920, 1080);
        let h = home(Rect::new(3000, 1000, 420, 58), display("DP-2", second));
        let now = [display("DP-1", SCREEN)];
        // Same corner offset on the remaining monitor, which is the same size.
        assert_eq!(
            home_rect(&h, 420.0, 58.0, &now),
            Some(Rect::new(1080, 1000, 420, 58))
        );
    }

    #[test]
    fn home_rescales_when_the_resolution_changes() {
        let h = home(Rect::new(1280, 1022, 420, 58), display("DP-1", SCREEN));
        let now = [display("DP-1", Rect::new(0, 0, 2560, 1440))];
        // The bottom-right corner keeps its relative place: still on the bottom edge.
        assert_eq!(
            home_rect(&h, 420.0, 58.0, &now),
            Some(Rect::new(1847, 1382, 420, 58))
        );
    }

    #[test]
    fn home_is_sized_at_the_target_monitors_scale() {
        let h = home(Rect::new(1280, 1022, 420, 58), display("DP-1", SCREEN));
        let hidpi = Display {
            scale: 1.5,
            ..display("DP-1", SCREEN)
        };
        // 420x58 CSS pixels are 630x87 there, and the bottom stays on the edge.
        assert_eq!(
            home_rect(&h, 420.0, 58.0, &[hidpi]),
            Some(Rect::new(1070, 993, 630, 87))
        );
    }

    #[test]
    fn home_past_an_edge_is_gone_back_to_exactly() {
        for (x, y) in PLACES {
            let at = at_shares(Rect::new(0, 0, 420, 60), SCREEN, x, y);
            let h = home(at, display("DP-1", SCREEN));
            let now = [display("DP-1", SCREEN)];
            assert_eq!(home_rect(&h, 420.0, 60.0, &now), Some(at));
            // Resized there it is still at home, so no reset is offered.
            let (_, larger) = regrow(stand(at), None, 840, 120, SCREEN);
            let there = home_rect(&h, 840.0, 120.0, &now).unwrap();
            assert!(same_spot(larger, there), "{larger:?} {there:?}");
            assert_eq!(over(there, SCREEN), over(at, SCREEN).map(|v| 2 * v));
        }
        // Pulled out by hand further than a quarter, it comes back at one.
        let h = home(Rect::new(1700, 1060, 420, 58), display("DP-1", SCREEN));
        let back = home_rect(&h, 420.0, 58.0, &[display("DP-1", SCREEN)]).unwrap();
        assert_eq!(over(back, SCREEN), [0, 105, 0, 14]);
    }

    #[test]
    fn home_past_an_edge_is_as_far_past_it_on_a_changed_screen() {
        for (x, y) in PLACES {
            let at = at_shares(Rect::new(0, 0, 420, 60), SCREEN, x, y);
            let h = home(at, display("DP-1", SCREEN));
            // At another scale, resolution or place on the desktop, half as large again.
            for (bounds, scale, w) in [
                (SCREEN, 1.5, 420.0),
                (Rect::new(0, 0, 2560, 1440), 1.5, 420.0),
                (Rect::new(-1280, 90, 1280, 720), 1.0, 630.0),
            ] {
                let now = Display {
                    scale,
                    ..display("DP-1", bounds)
                };
                let to = home_rect(&h, w, w / 7.0, &[now]).unwrap();
                assert_eq!((to.w, to.h), (630, 90));
                let want = over(at, SCREEN).map(f64::from);
                for (side, (got, len)) in over(to, bounds)
                    .into_iter()
                    .zip([157, 157, 22, 22])
                    .enumerate()
                {
                    let of = if side < 2 { 105.0 } else { 15.0 };
                    let want = (want[side] / of * f64::from(len)).round() as i32;
                    assert_eq!(got, want, "side {side} of {to:?} on {bounds:?}");
                }
            }
        }
    }

    #[test]
    fn home_wholly_on_its_screen_never_hangs_past_an_edge() {
        // As saved by any version: flush with the edges, or near one it outgrows since.
        for at in [
            Rect::new(0, 0, 420, 58),
            Rect::new(1500, 1022, 420, 58),
            Rect::new(740, 500, 420, 58),
        ] {
            let h = home(at, display("DP-1", SCREEN));
            let now = [display("DP-1", Rect::new(0, 0, 1280, 720))];
            let to = home_rect(&h, 900.0, 500.0, &now).unwrap();
            assert_eq!(over(to, now[0].bounds), [0; 4], "{at:?}");
        }
    }

    #[test]
    fn an_unnamed_monitor_is_matched_by_where_home_was() {
        let unnamed = |bounds| Display {
            name: None,
            bounds,
            scale: 1.0,
        };
        let h = home(Rect::new(100, 100, 420, 58), unnamed(SCREEN));
        let now = [unnamed(Rect::new(1920, 0, 1920, 1080)), unnamed(SCREEN)];
        assert_eq!(
            home_rect(&h, 420.0, 58.0, &now),
            Some(Rect::new(100, 100, 420, 58))
        );
    }

    #[test]
    fn the_default_spot_sits_on_the_primary_taskbar_at_its_scale() {
        assert_eq!(
            default_rect(&display("DP-1", SCREEN), 420.0, 58.0),
            Rect::new(1280, 1022, 420, 58)
        );
        let hidpi = Display {
            scale: 1.5,
            ..display("DP-1", SCREEN)
        };
        assert_eq!(
            default_rect(&hidpi, 420.0, 58.0),
            Rect::new(960, 993, 630, 87)
        );
    }

    #[test]
    fn no_monitors_means_no_home() {
        let h = home(Rect::new(0, 0, 420, 58), display("DP-1", SCREEN));
        assert_eq!(home_rect(&h, 420.0, 58.0, &[]), None);
    }

    #[test]
    fn a_hit_area_is_placed_and_scaled_with_the_window() {
        let a = hit_area(
            [14.0, 10.0, 12.0, 30.0],
            (100.0, 200.0),
            (630.0, 96.0),
            1.5,
            0.0,
            None,
        );
        assert_eq!(a, (121.0, 215.0, 139.0, 260.0));
        assert!(contains(a, 121.0, 260.0));
        assert!(!contains(a, 120.9, 230.0));
    }

    #[test]
    fn a_margin_grows_the_area_each_way() {
        let a = hit_area(
            [14.0, 10.0, 12.0, 30.0],
            (0.0, 0.0),
            (630.0, 64.0),
            1.0,
            8.0,
            None,
        );
        assert_eq!(a, (6.0, 2.0, 34.0, 48.0));
    }

    #[test]
    fn a_band_keeps_the_strip_off_the_window_edges() {
        // The strip runs to the window's right edge; a press in the resize
        // band there must pass through, as for the grip.
        let a = hit_area(
            [430.0, 0.0, 200.0, 64.0],
            (0.0, 0.0),
            (630.0, 64.0),
            1.0,
            0.0,
            Some(6.0),
        );
        assert_eq!(a, (430.0, 6.0, 624.0, 58.0));
        assert!(!contains(a, 627.0, 30.0));
        assert!(contains(a, 624.0, 6.0));
        assert!(contains(a, 430.0, 58.0));
        assert!(!contains(a, 624.1, 30.0));
        assert!(!contains(a, 500.0, 5.9));
    }

    #[test]
    fn a_band_clamps_all_four_edges_off_origin() {
        let (ox, oy) = (-1920.0, 100.0);
        let size = (945.0, 144.0);
        let b = 9.0;
        let a = hit_area([0.0, 0.0, 630.0, 96.0], (ox, oy), size, 1.5, 0.0, Some(b));
        assert_eq!(a, (ox + b, oy + b, ox + size.0 - b, oy + size.1 - b));
    }

    #[test]
    fn the_resize_band_is_tao_border_plus_one_scaled() {
        assert_eq!(resize_inset(1.0), 6.0);
        assert_eq!(resize_inset(1.5), 9.0);
    }

    /// The visible frame of a window placed at `r` with insets `by`.
    fn visible(r: Rect, by: Insets) -> Rect {
        Rect::from_edges(
            r.x + by.left,
            r.y + by.top,
            r.right() - by.right,
            r.bottom() - by.bottom,
        )
    }

    #[test]
    fn a_win32_rect_converts_by_its_edges() {
        let r = Rect::from_edges(-1921, -300, -1, 740);
        assert_eq!(r, Rect::new(-1921, -300, 1920, 1040));
        assert_eq!((r.right(), r.bottom()), (-1, 740));
    }

    #[test]
    fn an_even_work_area_splits_in_equal_halves() {
        let (l, r) = halves(Rect::new(0, 0, 1920, 1032));
        assert_eq!(l, Rect::new(0, 0, 960, 1032));
        assert_eq!(r, Rect::new(960, 0, 960, 1032));
    }

    #[test]
    fn an_odd_width_gives_the_right_half_the_spare_pixel() {
        let (l, r) = halves(Rect::new(0, 0, 1921, 1032));
        assert_eq!(l, Rect::new(0, 0, 960, 1032));
        assert_eq!(r, Rect::new(960, 0, 961, 1032));
    }

    #[test]
    fn a_monitor_left_of_the_primary_splits_at_negative_x() {
        let (l, r) = halves(Rect::new(-2560, 0, 2560, 1400));
        assert_eq!(l, Rect::new(-2560, 0, 1280, 1400));
        assert_eq!(r, Rect::new(-1280, 0, 1280, 1400));
        let (l, r) = halves(Rect::new(-1921, -300, 1921, 1040));
        assert_eq!(l, Rect::new(-1921, -300, 960, 1040));
        assert_eq!(r, Rect::new(-961, -300, 961, 1040));
    }

    #[test]
    fn the_halves_keep_the_work_area_clear_of_the_taskbar() {
        // A 1920x1080 monitor with a 48 px taskbar along its top.
        let (l, r) = halves(Rect::new(0, 48, 1920, 1032));
        assert_eq!((l.y, l.bottom(), r.y, r.bottom()), (48, 1080, 48, 1080));
    }

    #[test]
    fn the_halves_meet_exactly_and_fill_the_work_area() {
        for x in [-3841, -2560, -1921, -1, 0, 1, 1920, 2561] {
            for w in [0, 1, 2, 3, 945, 1919, 1920, 1921, 2560, 3841] {
                let work = Rect::new(x, -7, w, 1040);
                let (l, r) = halves(work);
                assert_eq!(l.x, work.x, "{work:?}");
                assert_eq!(l.right(), r.x, "no gap or overlap: {work:?}");
                assert_eq!(r.right(), work.right(), "{work:?}");
                assert!(l.w >= 0 && (r.w - l.w == 0 || r.w - l.w == 1), "{work:?}");
                assert_eq!((l.y, l.h, r.y, r.h), (work.y, work.h, work.y, work.h));
            }
        }
    }

    #[test]
    fn insets_are_the_invisible_borders_on_each_side() {
        // Windows 11 at 100%: 7 px resize borders left, right and bottom, none on top.
        let frame = Rect::new(100, 100, 800, 600);
        let window = Rect::from_edges(93, 100, 907, 707);
        let by = frame_insets(window, frame);
        assert_eq!(
            by,
            Insets {
                left: 7,
                top: 0,
                right: 7,
                bottom: 7
            }
        );
        // At 150% they are 11 px, at a negative origin too.
        let frame = Rect::new(-1500, 200, 900, 700);
        let window = Rect::from_edges(-1511, 200, -589, 911);
        assert_eq!(
            frame_insets(window, frame),
            Insets {
                left: 11,
                top: 0,
                right: 11,
                bottom: 11
            }
        );
    }

    #[test]
    fn a_frame_reaching_past_the_rect_counts_as_no_inset() {
        let window = Rect::new(100, 100, 800, 600);
        let frame = Rect::new(95, 98, 812, 610);
        assert_eq!(frame_insets(window, frame), Insets::default());
        assert_eq!(frame_insets(window, window), Insets::default());
    }

    #[test]
    fn widening_puts_the_visible_frame_on_the_target() {
        let by = Insets {
            left: 7,
            top: 0,
            right: 7,
            bottom: 7,
        };
        let target = Rect::new(960, 0, 960, 1032);
        let placed = widen(target, by);
        assert_eq!(placed, Rect::new(953, 0, 974, 1039));
        assert_eq!(visible(placed, by), target);
        assert_eq!(
            widen(target, Insets::default()),
            target,
            "no frame bounds, no change"
        );
    }

    #[test]
    fn the_visible_edges_of_both_halves_meet() {
        // The wall and the terminal have different borders; the visible edges
        // still meet on the split line, and each stays inside the work area.
        let wall = Insets {
            left: 8,
            top: 1,
            right: 8,
            bottom: 8,
        };
        let terminal = Insets {
            left: 11,
            top: 0,
            right: 11,
            bottom: 11,
        };
        for work in [
            Rect::new(0, 0, 1920, 1032),
            Rect::new(-2561, 40, 2561, 1400),
            Rect::new(1920, 0, 1281, 984),
        ] {
            let (l, r) = halves(work);
            let (seen_l, seen_r) = (
                visible(widen(l, wall), wall),
                visible(widen(r, terminal), terminal),
            );
            assert_eq!(seen_l.right(), seen_r.x, "{work:?}");
            assert_eq!((seen_l.x, seen_r.right()), (work.x, work.right()));
            assert_eq!((seen_l.y, seen_l.bottom()), (work.y, work.bottom()));
            assert_eq!((seen_r.y, seen_r.bottom()), (work.y, work.bottom()));
        }
    }

    #[test]
    fn a_meter_made_shorter_keeps_the_edge_it_sits_against() {
        let right = Rect {
            x: SCREEN.x + SCREEN.w - 600,
            y: SCREEN.y + SCREEN.h - 48,
            w: 600,
            h: 48,
        };
        let left = Rect {
            x: SCREEN.x,
            ..right
        };
        for w in [430, 260, 80] {
            let r = grow_from_edges(right, w, 48, SCREEN);
            assert_eq!((r.w, r.x + r.w, r.y), (w, right.x + right.w, right.y));
            let l = grow_from_edges(left, w, 48, SCREEN);
            assert_eq!((l.w, l.x, l.y), (w, left.x, left.y));
        }
    }
}
