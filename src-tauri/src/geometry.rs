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

/// The rect a resize grows from: where the window sat before its last resizes,
/// while nothing else has moved it since. `last` is that rect and what the last
/// resize made of it. Growing step by step instead would let a window near the
/// middle change halves on the way up and come back down somewhere else.
pub fn resize_base(from: Rect, last: Option<(Rect, Rect)>) -> Rect {
    match last {
        Some((base, made)) if made == from => base,
        _ => from,
    }
}

/// How far along its free travel (screen less window) a window starting at
/// `at` is, 0 to 1; `None` when it has none.
fn share(at: i32, len: i32, start: i32, screen: i32) -> Option<f64> {
    let free = screen - len;
    (free > 0).then(|| (f64::from(at - start) / f64::from(free)).clamp(0.0, 1.0))
}

/// Where `r` sits on `monitor`, across and down, each as a share of its free
/// travel: 0 is flush with the left or top edge, 1 with the right or bottom,
/// at any size. `None` on an axis the window fills.
pub fn shares(r: Rect, monitor: Rect) -> (Option<f64>, Option<f64>) {
    (
        share(r.x, r.w, monitor.x, monitor.w),
        share(r.y, r.h, monitor.y, monitor.h),
    )
}

/// `r` moved to these shares of its free travel on `monitor`. An axis not
/// given, or not a number, keeps its place. Wholly on `monitor` either way.
pub fn at_shares(r: Rect, monitor: Rect, x: Option<f64>, y: Option<f64>) -> Rect {
    let to = |at: i32, len: i32, start: i32, screen: i32, share: Option<f64>| match share {
        Some(s) if s.is_finite() => {
            let free = f64::from((screen - len).max(0));
            start + (s.clamp(0.0, 1.0) * free).round() as i32
        }
        _ => at,
    };
    let x = to(r.x, r.w, monitor.x, monitor.w, x);
    let y = to(r.y, r.h, monitor.y, monitor.h, y);
    clamp_into(Rect { x, y, ..r }, monitor)
}

/// `from` on `here` as it is once it stands at these shares of its free travel
/// on `there` ([`at_shares`]): at the size a monitor of that scale gives it.
pub fn landed(from: Rect, here: &Display, there: &Display, x: Option<f64>, y: Option<f64>) -> Rect {
    let sized = |v: i32| (f64::from(v) * there.scale / here.scale).round() as i32;
    let (w, h) = (sized(from.w), sized(from.h));
    at_shares(Rect { w, h, ..from }, there.bounds, x, y)
}

/// Resize to `w` by `h` away from the edges it sits nearest, from where it sat
/// before its last resizes ([`resize_base`]). Returns that rect and the new one.
pub fn regrow(
    from: Rect,
    last: Option<(Rect, Rect)>,
    w: i32,
    h: i32,
    monitor: Rect,
) -> (Rect, Rect) {
    let base = resize_base(from, last);
    let to = clamp_into(grow_from_edges(base, w, h, monitor), monitor);
    (base, to)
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
        .or_else(|| {
            displays.iter().max_by_key(|d| {
                (
                    d.bounds.overlap(&home.rect),
                    -d.bounds.centre_distance(&home.rect),
                )
            })
        })
}

/// Keep an edge that sat flush with the monitor's flush after a resize, so a
/// gauge docked on the screen edge over the taskbar stays docked through a
/// zoom around the pointer.
pub fn keep_docked(from: Rect, to: Rect, monitor: Rect) -> Rect {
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
    r
}

/// Where home is now, for a window of `w` x `h` CSS pixels. Home keeps its
/// corner nearest the screen edges, as `grow_from_edges` does, so one parked
/// on the taskbar stays on it whatever the gauge's size; that corner's offset
/// is rescaled if the monitor's resolution changed, and the window is sized
/// at the monitor's own scale and kept wholly on it. `None` with no monitors.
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
    Some(clamp_into(Rect::new(x, y, w, h), now))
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

    #[test]
    fn a_share_out_of_range_never_leaves_the_screen() {
        let r = Rect::new(100, 100, 420, 58);
        assert_eq!(
            at_shares(r, SCREEN, Some(-3.0), Some(9.0)),
            Rect::new(0, 1022, 420, 58)
        );
        assert_eq!(at_shares(r, SCREEN, Some(f64::NAN), Some(f64::INFINITY)), r);
        let right = SCREENS[1];
        assert_eq!(
            at_shares(r, right, Some(1e18), Some(-1e18)),
            Rect::new(1920 + 2560 - 420, 0, 420, 58)
        );
        // Hanging over the edge, as a drag by hand may leave it: read as at the edge.
        assert_eq!(
            shares(Rect::new(-50, 1060, 420, 58), SCREEN),
            (Some(0.0), Some(1.0))
        );
        // And the axis not asked about comes back on screen too.
        assert_eq!(
            at_shares(Rect::new(500, 1060, 420, 58), SCREEN, Some(0.0), None),
            Rect::new(0, 1022, 420, 58)
        );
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
                let grown = regrow(at, last, w, h, SCREEN);
                (at, last) = (grown.1, Some(grown));
            }
            assert_eq!(at, from);
        }
        // Moved since, it grows from where it is now.
        let moved = Rect::new(5, 5, 420, 100);
        let last = Some((Rect::new(740, 480, 420, 100), Rect::new(700, 480, 460, 110)));
        assert_eq!(resize_base(moved, last), moved);
        // Never off its screen, however large.
        let (base, to) = regrow(Rect::new(1700, 900, 220, 100), None, 2000, 300, SCREEN);
        assert_eq!((base.x, to), (1700, Rect::new(0, 700, 2000, 300)));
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
        let there = landed(was, &small, &large, Some(1.0), Some(1.0));
        assert_eq!(there, Rect::new(2880 - 630, 1620 - 87, 630, 87));
        assert_eq!(landed(there, &large, &small, x, y), was);
        // On its own screen only the place changes.
        let here = landed(was, &small, &small, Some(0.0), None);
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
        let kept = keep_docked(from, zoomed, SCREEN);
        assert_eq!((kept.x, kept.y + kept.h), (zoomed.x, 1080));
    }

    #[test]
    fn a_right_edge_flush_with_the_monitor_stays_flush() {
        let from = Rect::new(1500, 400, 420, 100);
        let zoomed = grow_from_point(from, 462, 110, 1510, 450, 1.1);
        let kept = keep_docked(from, zoomed, SCREEN);
        assert_eq!(kept.x + kept.w, 1920);
    }

    #[test]
    fn a_floating_gauge_is_left_where_the_zoom_put_it() {
        let from = Rect::new(600, 400, 420, 100);
        let zoomed = grow_from_point(from, 462, 110, 610, 450, 1.1);
        assert_eq!(keep_docked(from, zoomed, SCREEN), zoomed);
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
    fn home_is_kept_wholly_on_a_smaller_monitor() {
        let h = home(Rect::new(1700, 1050, 420, 58), display("DP-1", SCREEN));
        let now = [display("DP-1", SCREEN)];
        assert_eq!(
            home_rect(&h, 420.0, 58.0, &now),
            Some(Rect::new(1500, 1022, 420, 58))
        );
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
