//! Split's saved choice, and what keeps it (#1249). Only an act of the user
//! ([`Act`]) writes it. A split that cannot be made, or that Windows or a
//! closed window took apart, stays chosen: it is tried again for [`TRY_FOR`],
//! then waits for the next start, a click, or its window to come back. The
//! windows themselves are the [`Host`]'s.

use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

/// How long a split that cannot be made is tried again by itself.
pub const TRY_FOR: Duration = Duration::from_secs(60);
/// How long until the next try, after one that failed.
pub const AGAIN: Duration = Duration::from_secs(3);
/// How long until the next look, while the user is busy in one of the windows.
pub const BUSY: Duration = Duration::from_secs(1);
/// A split taken apart this soon after it landed goes on with the same
/// [`TRY_FOR`], so a program that keeps moving a window back is not fought
/// for longer than that.
const LASTED: Duration = Duration::from_secs(10);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    Off,
    On,
    /// Chosen, not made yet: tried again by itself.
    Trying,
    /// Chosen, and not made for [`TRY_FOR`]: nothing moves by itself.
    Waiting,
}

impl Mode {
    /// Its word for the page and the log.
    pub fn word(self) -> &'static str {
        match self {
            Mode::Off => "off",
            Mode::On => "on",
            Mode::Trying => "trying",
            Mode::Waiting => "waiting",
        }
    }
}

/// What the user can do to Split, and nothing else: each saves the choice.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Act {
    Toggled(bool),
    /// Both windows brought into the split by hand: snapped, or the one taken
    /// out of it restored.
    Snapped,
    /// A window dragged, resized, maximized or minimized out of it.
    MovedOut,
}

impl Act {
    pub fn on(self) -> bool {
        match self {
            Act::Toggled(on) => on,
            Act::Snapped => true,
            Act::MovedOut => false,
        }
    }
}

/// The wall and the fleet terminal, by handle.
pub type Pair = (isize, isize);

/// What a look at the two windows finds. It moves nothing.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Look {
    /// They stand in the split already.
    InPlace(Pair),
    /// These can be placed now.
    Free(Pair),
    /// The user is moving or typing in one of them, or the screens are changing.
    Busy,
    /// Not now, and why.
    Not(String),
}

/// The windows, prefs.json and the page.
pub trait Host {
    fn look(&self) -> Look;
    /// Place both windows, the two a look found or else the ones there are, and
    /// watch them there; on an error neither moved.
    fn place(&self, windows: Option<Pair>) -> Result<(), String>;
    /// Watch two windows that stand in the split already.
    fn hold(&self, windows: Pair);
    /// Put both windows back where they were before the split.
    fn put_back(&self);
    /// Watch while there is no split: for the user making it by hand and, while
    /// it is `chosen`, for one leaving it and for a window coming back.
    fn watch(&self, chosen: bool);
    /// Save the choice `act` makes; false when prefs.json did not take it.
    fn save(&self, act: Act) -> bool;
    /// Split is `mode` now; `by` says what did it.
    fn tell(&self, mode: Mode, by: &str);
    /// A try failed: said once for each reason in a row.
    fn failed(&self, why: &str);
    fn now(&self) -> Instant;
    fn pause(&self, how_long: Duration);
}

/// One stretch of trying. A later act of the user, a landing or a quit ends it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[must_use = "hand it to Keeper::run"]
pub struct Turn(u64);

struct State {
    mode: Mode,
    turn: u64,
    /// When trying ends.
    until: Instant,
    landed: Option<Instant>,
    /// The saved choice was read: only the first page load restores it.
    restored: bool,
    /// klepsydra is exiting.
    over: bool,
}

pub struct Keeper<H: Host> {
    host: H,
    /// Held around everything that moves or watches the windows, taken before
    /// `state`. Never taken on the thread that owns the wall: placing it waits
    /// for that thread.
    windows: Mutex<()>,
    state: Mutex<State>,
}

fn locked<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

impl<H: Host> Keeper<H> {
    pub fn new(host: H) -> Self {
        let state = State {
            mode: Mode::Off,
            turn: 0,
            until: host.now(),
            landed: None,
            restored: false,
            over: false,
        };
        Keeper {
            host,
            windows: Mutex::new(()),
            state: Mutex::new(state),
        }
    }

    pub fn host(&self) -> &H {
        &self.host
    }

    pub fn mode(&self) -> Mode {
        locked(&self.state).mode
    }

    fn is(&self, turn: u64) -> bool {
        let s = locked(&self.state);
        s.turn == turn && !s.over
    }

    /// Split is `mode` now, a turn of its own. Told under the lock, so the page
    /// hears two changes in their order.
    fn turn_to(&self, s: &mut State, mode: Mode, by: &str) -> u64 {
        s.turn += 1;
        s.mode = mode;
        if mode == Mode::On {
            s.landed = Some(self.host.now());
        }
        self.host.tell(mode, by);
        s.turn
    }

    /// The wall's page loaded, with `saved` in prefs.json. The first load
    /// restores a saved split; a reload changes nothing.
    pub fn loaded(&self, saved: bool) -> Option<Turn> {
        let _windows = locked(&self.windows);
        let turn = {
            let mut s = locked(&self.state);
            if std::mem::replace(&mut s.restored, true) || s.over {
                return None;
            }
            saved.then(|| {
                s.until = self.host.now() + TRY_FOR;
                self.turn_to(&mut s, Mode::Trying, "saved choice")
            })
        };
        self.host.watch(saved);
        turn.map(Turn)
    }

    /// Say what a click made of Split, unless a later change has said more.
    fn say(&self, turn: u64, mode: Mode) {
        let s = locked(&self.state);
        if s.turn == turn && !s.over {
            self.host.tell(mode, "toggle");
        }
    }

    /// The user's click: whether prefs.json took the choice, and when the
    /// split could not be made now, why, with the turn that tries it again.
    pub fn toggled(&self, on: bool) -> (bool, Option<(String, Turn)>) {
        // Before the windows' lock: a try under way sees at its end that it is
        // void, and what it placed goes back below.
        let (turn, kept) = {
            let mut s = locked(&self.state);
            s.turn += 1;
            s.restored = true;
            s.mode = if on { Mode::Trying } else { Mode::Off };
            s.until = self.host.now() + TRY_FOR;
            (s.turn, self.host.save(Act::Toggled(on)))
        };
        let _windows = locked(&self.windows);
        if !self.is(turn) {
            return (kept, None);
        }
        if !on {
            self.host.put_back();
            self.say(turn, Mode::Off);
            self.host.watch(false);
            return (kept, None);
        }
        let Err(why) = self.host.place(None) else {
            self.land(turn, "toggle");
            return (kept, None);
        };
        self.host.failed(&why);
        self.host.watch(true);
        self.say(turn, Mode::Trying);
        (kept, Some((why, Turn(turn))))
    }

    fn land(&self, turn: u64, by: &str) {
        let mut s = locked(&self.state);
        if s.turn == turn && !s.over {
            self.turn_to(&mut s, Mode::On, by);
        }
    }

    /// Try until the split is made, its turn is over or [`TRY_FOR`] has passed.
    /// Blocks: on a thread of its own.
    pub fn run(&self, turn: Turn) {
        let Turn(turn) = turn;
        let mut last = None;
        loop {
            let wait = {
                let _windows = locked(&self.windows);
                {
                    let mut s = locked(&self.state);
                    if s.turn != turn || s.over {
                        return;
                    }
                    if self.host.now() >= s.until {
                        self.turn_to(&mut s, Mode::Waiting, "not made in time");
                        return;
                    }
                }
                let found = self.host.look();
                if !self.is(turn) {
                    return; // turned off, snapped or quitting meanwhile
                }
                let tried = match found {
                    Look::InPlace(pair) => {
                        self.host.hold(pair);
                        Ok(())
                    }
                    Look::Free(pair) => {
                        let placed = self.host.place(Some(pair));
                        placed.inspect_err(|_| self.host.watch(true))
                    }
                    Look::Busy => Err(String::new()),
                    Look::Not(why) => Err(why),
                };
                match tried {
                    Ok(()) => {
                        self.land(turn, "trying again");
                        return;
                    }
                    Err(why) if why.is_empty() => BUSY,
                    Err(why) => {
                        if last.as_ref() != Some(&why) {
                            self.host.failed(&why);
                            last = Some(why);
                        }
                        AGAIN
                    }
                }
            };
            self.host.pause(wait);
        }
    }

    /// The user snapped both windows into the split: on, and nothing moves.
    pub fn snapped(&self, pair: Pair) {
        let turn = {
            let mut s = locked(&self.state);
            if s.over {
                return;
            }
            self.host.save(Act::Snapped);
            s.until = self.host.now() + TRY_FOR;
            self.turn_to(&mut s, Mode::On, "snapping both windows")
        };
        let _windows = locked(&self.windows);
        if self.is(turn) {
            self.host.hold(pair);
        }
    }

    /// A window left the split. By the user, it is off; else (it closed, or
    /// Windows moved it as a screen came or went) it stays chosen.
    pub fn left(&self, by_user: bool) -> Option<Turn> {
        let turn = {
            let mut s = locked(&self.state);
            // Turned off meanwhile: a window that left then left nothing.
            if s.over || s.mode == Mode::Off {
                return None;
            }
            if by_user {
                self.host.save(Act::MovedOut);
                self.turn_to(&mut s, Mode::Off, "a window leaving it")
            } else {
                let now = self.host.now();
                let lasted = s.landed.is_none_or(|at| now >= at + LASTED);
                if lasted {
                    s.until = now + TRY_FOR;
                }
                self.turn_to(&mut s, Mode::Trying, "a window closing or a changed screen")
            }
        };
        let _windows = locked(&self.windows);
        if !self.is(turn) {
            return None;
        }
        self.host.watch(!by_user);
        (!by_user).then_some(Turn(turn))
    }

    /// A window the split waits for came back: another [`TRY_FOR`]. None when
    /// it is being tried already, now for longer.
    pub fn back(&self) -> Option<Turn> {
        let mut s = locked(&self.state);
        if s.over || !matches!(s.mode, Mode::Trying | Mode::Waiting) {
            return None;
        }
        s.until = self.host.now() + TRY_FOR;
        (s.mode == Mode::Waiting)
            .then(|| Turn(self.turn_to(&mut s, Mode::Trying, "a window coming back")))
    }

    /// klepsydra is exiting: nothing more moves, and nothing is saved.
    pub fn stop(&self) {
        let mut s = locked(&self.state);
        s.over = true;
        s.turn += 1;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::{Cell, RefCell};
    use std::rc::Rc;

    const HUNG: &str = "The fleet terminal is not responding, so nothing moved.";
    const PAIR: Pair = (1, 2);

    type Then = Box<dyn Fn(&Keeper<Rc<Desk>>)>;

    /// A desk with a clock of its own: a pause moves it on, and `then` runs
    /// once it has passed a second.
    struct Desk {
        start: Instant,
        passed: Cell<Duration>,
        /// What the windows answer at a second.
        windows: Box<dyn Fn(u64) -> Look>,
        /// prefs.json's `wall_split`.
        saved: Cell<bool>,
        acts: RefCell<Vec<Act>>,
        told: RefCell<Vec<Mode>>,
        /// "place", "put back", "hold", "watch" and "watch chosen", in order.
        did: RefCell<Vec<&'static str>>,
        whys: RefCell<Vec<String>>,
        then: RefCell<Option<(u64, Then)>>,
        keeper: RefCell<std::rc::Weak<Keeper<Rc<Desk>>>>,
    }

    impl Desk {
        fn secs(&self) -> u64 {
            self.passed.get().as_secs()
        }

        fn placed(&self) -> usize {
            self.did.borrow().iter().filter(|d| **d == "place").count()
        }
    }

    impl Host for Rc<Desk> {
        fn look(&self) -> Look {
            (self.windows)(self.secs())
        }
        fn place(&self, _: Option<Pair>) -> Result<(), String> {
            match (self.windows)(self.secs()) {
                Look::Not(why) => Err(why),
                _ => {
                    self.did.borrow_mut().push("place");
                    Ok(())
                }
            }
        }
        fn hold(&self, _: Pair) {
            self.did.borrow_mut().push("hold");
        }
        fn put_back(&self) {
            self.did.borrow_mut().push("put back");
        }
        fn watch(&self, chosen: bool) {
            let what = if chosen { "watch chosen" } else { "watch" };
            self.did.borrow_mut().push(what);
        }
        fn save(&self, act: Act) -> bool {
            self.acts.borrow_mut().push(act);
            self.saved.set(act.on());
            true
        }
        fn tell(&self, mode: Mode, _: &str) {
            self.told.borrow_mut().push(mode);
        }
        fn failed(&self, why: &str) {
            self.whys.borrow_mut().push(why.into());
        }
        fn now(&self) -> Instant {
            self.start + self.passed.get()
        }
        fn pause(&self, how_long: Duration) {
            self.passed.set(self.passed.get() + how_long);
            let due = self
                .then
                .borrow()
                .as_ref()
                .is_some_and(|t| self.secs() >= t.0);
            if due {
                let (_, then) = self.then.borrow_mut().take().unwrap();
                then(&self.keeper.borrow().upgrade().unwrap());
            }
        }
    }

    fn desk(
        saved: bool,
        windows: impl Fn(u64) -> Look + 'static,
    ) -> (Rc<Desk>, Rc<Keeper<Rc<Desk>>>) {
        let desk = Rc::new(Desk {
            start: Instant::now(),
            passed: Cell::default(),
            windows: Box::new(windows),
            saved: Cell::new(saved),
            acts: RefCell::default(),
            told: RefCell::default(),
            did: RefCell::default(),
            whys: RefCell::default(),
            then: RefCell::default(),
            keeper: RefCell::default(),
        });
        let keeper = Rc::new(Keeper::new(desk.clone()));
        *desk.keeper.borrow_mut() = Rc::downgrade(&keeper);
        (desk, keeper)
    }

    fn start(desk: &Desk, keeper: &Keeper<Rc<Desk>>) {
        if let Some(turn) = keeper.loaded(desk.saved.get()) {
            keeper.run(turn);
        }
    }

    fn hung(_: u64) -> Look {
        Look::Not(HUNG.into())
    }

    const FREE: Look = Look::Free(PAIR);

    fn free(_: u64) -> Look {
        FREE
    }

    /// A host for more threads than one: what was done, in order, and what
    /// `place` does first.
    struct Shared(Mutex<Vec<&'static str>>, Box<dyn Fn() + Send + Sync>);

    impl Host for Shared {
        fn look(&self) -> Look {
            FREE
        }
        fn place(&self, _: Option<Pair>) -> Result<(), String> {
            (self.1)();
            locked(&self.0).push("place");
            Ok(())
        }
        fn hold(&self, _: Pair) {
            locked(&self.0).push("hold");
        }
        fn put_back(&self) {
            locked(&self.0).push("put back");
        }
        fn watch(&self, chosen: bool) {
            locked(&self.0).push(if chosen { "watch chosen" } else { "watch" });
        }
        fn save(&self, act: Act) -> bool {
            locked(&self.0).push(if act.on() { "save on" } else { "save off" });
            true
        }
        fn tell(&self, mode: Mode, _: &str) {
            locked(&self.0).push(mode.word());
        }
        fn failed(&self, _: &str) {}
        fn now(&self) -> Instant {
            Instant::now()
        }
        fn pause(&self, how_long: Duration) {
            std::thread::sleep(how_long);
        }
    }

    #[test]
    fn what_the_windows_do_as_the_user_clicks_off_changes_nothing_after_it() {
        type Tell = fn(&Keeper<Shared>);
        let events: [Tell; 2] = [|k| assert_eq!(k.left(false), None), |k| k.snapped(PAIR)];
        for event in events {
            let k = Keeper::new(Shared(Mutex::default(), Box::new(|| ())));
            assert_eq!(k.toggled(true), (true, None));
            let before = locked(&k.state).turn;
            std::thread::scope(|s| {
                // The click has the windows as the event comes.
                let windows = locked(&k.windows);
                s.spawn(|| event(&k));
                while locked(&k.state).turn == before {
                    std::thread::yield_now();
                }
                k.turn_to(&mut locked(&k.state), Mode::Off, "toggle");
                drop(windows);
            });
            assert_eq!(k.mode(), Mode::Off);
            assert_eq!(locked(&k.host().0).last(), Some(&"off"), "nothing after it");
        }
    }

    #[test]
    fn a_split_that_fails_as_it_is_placed_is_watched_for_again() {
        // The look finds the windows free, and then the terminal hangs.
        let asked = Cell::new(0);
        let (d, k) = desk(true, move |_| {
            asked.set(asked.get() + 1);
            if asked.get() == 2 {
                hung(0)
            } else {
                FREE
            }
        });
        start(&d, &k);
        assert_eq!(k.mode(), Mode::On);
        assert_eq!(*d.did.borrow(), ["watch chosen", "watch chosen", "place"]);
    }

    #[test]
    fn a_terminal_slow_at_the_start_gets_its_split_and_the_choice_stays() {
        let (d, k) = desk(true, |s| if s < 13 { hung(s) } else { FREE });
        start(&d, &k);
        assert_eq!(k.mode(), Mode::On);
        assert!(d.saved.get(), "still saved on");
        assert!(d.acts.borrow().is_empty(), "with nothing written");
        assert_eq!(d.placed(), 1);
        assert_eq!(*d.whys.borrow(), [HUNG], "one reason is said once");
        assert_eq!(*d.told.borrow(), [Mode::Trying, Mode::On]);
    }

    #[test]
    fn a_terminal_that_never_answers_leaves_the_choice_on_for_the_next_start() {
        let (d, k) = desk(true, hung);
        start(&d, &k);
        assert_eq!(k.mode(), Mode::Waiting);
        assert!(d.saved.get(), "still saved on");
        assert!(d.acts.borrow().is_empty(), "with nothing written");
        assert_eq!(d.secs(), TRY_FOR.as_secs(), "after about a minute");
        assert_eq!(*d.told.borrow(), [Mode::Trying, Mode::Waiting]);
        let (next, k) = desk(d.saved.get(), free);
        start(&next, &k);
        assert_eq!(k.mode(), Mode::On, "the next start makes it");
    }

    #[test]
    fn the_user_turning_it_off_ends_the_tries_and_is_what_is_saved() {
        let (d, k) = desk(true, |s| if s < 30 { hung(s) } else { FREE });
        *d.then.borrow_mut() = Some((
            9,
            Box::new(|k| {
                assert_eq!(k.mode(), Mode::Trying, "it was still trying");
                assert_eq!(k.toggled(false), (true, None));
            }),
        ));
        start(&d, &k);
        assert_eq!(k.mode(), Mode::Off);
        assert_eq!(*d.acts.borrow(), [Act::Toggled(false)]);
        assert!(!d.saved.get());
        assert_eq!((d.placed(), d.secs()), (0, 9), "no try after that");
        assert_eq!(d.did.borrow().last(), Some(&"watch"));
    }

    #[test]
    fn a_window_the_user_moves_out_turns_it_off_also_while_it_is_tried() {
        let (d, k) = desk(true, free);
        start(&d, &k);
        assert_eq!(k.left(true), None);
        assert_eq!((k.mode(), d.saved.get()), (Mode::Off, false));
        assert_eq!(*d.acts.borrow(), [Act::MovedOut]);

        let (d, k) = desk(true, hung);
        *d.then.borrow_mut() = Some((6, Box::new(|k| assert_eq!(k.left(true), None))));
        start(&d, &k);
        assert_eq!((k.mode(), d.saved.get()), (Mode::Off, false));
        assert_eq!(d.secs(), 6, "and ends the tries");

        // As the minute ends: off is the last word.
        let (d, k) = desk(true, hung);
        *d.then.borrow_mut() = Some((60, Box::new(|k| assert_eq!(k.left(true), None))));
        start(&d, &k);
        assert_eq!((k.mode(), d.saved.get()), (Mode::Off, false));
    }

    #[test]
    fn a_terminal_that_closes_and_comes_back_is_split_again() {
        // It is gone from 100 s to 120 s.
        let (d, k) = desk(true, |s| match s {
            100..120 => Look::Not("not open".into()),
            _ => FREE,
        });
        start(&d, &k);
        d.passed.set(Duration::from_secs(100));
        let turn = k.left(false).expect("tried again");
        assert_eq!(d.did.borrow().last(), Some(&"watch chosen"));
        k.run(turn);
        assert_eq!((k.mode(), d.saved.get()), (Mode::On, true));
        assert!(d.acts.borrow().is_empty(), "the user did nothing");
        assert_eq!(d.placed(), 2);
    }

    #[test]
    fn a_terminal_that_comes_back_after_the_minute_gets_another() {
        let (d, k) = desk(true, |s| {
            if s < 500 {
                Look::Not("not open".into())
            } else {
                FREE
            }
        });
        start(&d, &k);
        assert_eq!(k.mode(), Mode::Waiting);
        d.passed.set(Duration::from_secs(500));
        k.run(k.back().expect("tried again"));
        assert_eq!(k.mode(), Mode::On);
        assert_eq!(k.back(), None, "nothing to do for a split that stands");

        // While it is tried already, the minute only starts again.
        let (d, k) = desk(true, |s| if s < 90 { hung(s) } else { FREE });
        *d.then.borrow_mut() = Some((45, Box::new(|k| assert_eq!(k.back(), None))));
        start(&d, &k);
        assert_eq!((k.mode(), d.secs()), (Mode::On, 90));
    }

    #[test]
    fn nothing_moves_while_the_user_is_busy_in_a_window() {
        let (d, k) = desk(true, |s| if s < 20 { Look::Busy } else { FREE });
        start(&d, &k);
        assert_eq!((k.mode(), d.placed(), d.secs()), (Mode::On, 1, 20));
        assert!(d.whys.borrow().is_empty(), "no failure");
        // Busy the whole minute: it waits.
        let (d, k) = desk(true, |_| Look::Busy);
        start(&d, &k);
        assert_eq!((k.mode(), d.placed()), (Mode::Waiting, 0));
        assert!(d.saved.get());
    }

    #[test]
    fn windows_in_their_places_already_are_taken_up_without_a_move() {
        let (d, k) = desk(true, |_| Look::InPlace(PAIR));
        start(&d, &k);
        assert_eq!(k.mode(), Mode::On);
        assert_eq!(*d.did.borrow(), ["watch chosen", "hold"]);
    }

    #[test]
    fn a_click_that_cannot_split_says_why_at_once_and_keeps_the_choice() {
        let (d, k) = desk(false, |s| if s < 5 { hung(s) } else { FREE });
        start(&d, &k);
        let (kept, again) = k.toggled(true);
        let (why, turn) = again.expect("tried again");
        assert_eq!((kept, why.as_str()), (true, HUNG));
        assert_eq!((k.mode(), d.saved.get()), (Mode::Trying, true));
        assert_eq!(*d.did.borrow(), ["watch", "watch chosen"]);
        k.run(turn);
        assert_eq!((k.mode(), d.saved.get()), (Mode::On, true));
        assert_eq!(*d.acts.borrow(), [Act::Toggled(true)]);
    }

    #[test]
    fn a_click_while_it_waits_tries_at_once() {
        let (d, k) = desk(true, |s| if s < 60 { hung(s) } else { FREE });
        start(&d, &k);
        assert_eq!(k.mode(), Mode::Waiting);
        assert_eq!(k.toggled(true), (true, None));
        assert_eq!((k.mode(), d.placed()), (Mode::On, 1));
    }

    #[test]
    fn snapping_both_windows_by_hand_turns_it_on_and_ends_the_tries() {
        let (d, k) = desk(true, hung);
        *d.then.borrow_mut() = Some((6, Box::new(|k| k.snapped(PAIR))));
        start(&d, &k);
        assert_eq!((k.mode(), d.saved.get(), d.secs()), (Mode::On, true, 6));
        assert_eq!(d.did.borrow().last(), Some(&"hold"));
        let (d, k) = desk(false, free);
        start(&d, &k);
        k.snapped(PAIR);
        assert_eq!((k.mode(), d.saved.get(), d.placed()), (Mode::On, true, 0));
    }

    #[test]
    fn a_screen_that_changes_right_after_a_hand_made_split_gets_its_minute() {
        let (d, k) = desk(false, free);
        start(&d, &k);
        d.passed.set(Duration::from_secs(500));
        k.snapped(PAIR);
        d.passed.set(Duration::from_secs(503));
        k.run(k.left(false).expect("tried again"));
        assert_eq!((k.mode(), d.placed()), (Mode::On, 1));
    }

    #[test]
    fn a_window_that_closes_as_the_user_turns_split_off_brings_nothing_back() {
        let (d, k) = desk(true, free);
        start(&d, &k);
        assert_eq!(k.toggled(false), (true, None));
        assert_eq!((k.left(false), k.left(true)), (None, None));
        assert_eq!((k.mode(), d.saved.get()), (Mode::Off, false));
        assert_eq!(*d.acts.borrow(), [Act::Toggled(false)]);
    }

    #[test]
    fn a_window_taken_out_while_the_windows_are_looked_at_is_not_placed() {
        // The look takes a while: the user's act comes in the middle of it.
        type Weak = std::rc::Weak<Keeper<Rc<Desk>>>;
        let me: Rc<RefCell<Weak>> = Rc::default();
        for quit in [false, true] {
            let to = me.clone();
            let (d, k) = desk(true, move |_| {
                let k = to.borrow().upgrade().unwrap();
                if quit {
                    k.stop();
                } else {
                    // As `left(true)` until it waits for the windows.
                    let mut s = locked(&k.state);
                    k.turn_to(&mut s, Mode::Off, "a window leaving it");
                }
                FREE
            });
            *me.borrow_mut() = Rc::downgrade(&k);
            start(&d, &k);
            assert_eq!(d.placed(), 0);
        }
    }

    #[test]
    fn a_saved_off_moves_nothing_and_a_reload_restores_nothing_twice() {
        let (d, k) = desk(false, free);
        start(&d, &k);
        assert_eq!((k.mode(), d.placed()), (Mode::Off, 0));
        assert_eq!(*d.did.borrow(), ["watch"]);
        let (d, k) = desk(true, free);
        start(&d, &k);
        assert_eq!(k.loaded(true), None, "the page reloaded");
        assert_eq!((k.mode(), d.placed()), (Mode::On, 1));
    }

    #[test]
    fn a_program_that_keeps_moving_a_window_back_is_fought_for_a_minute_at_most() {
        let (d, k) = desk(true, free);
        start(&d, &k);
        for _ in 0..200 {
            d.passed.set(d.passed.get() + Duration::from_secs(1));
            let Some(turn) = k.left(false) else { break };
            k.run(turn);
            if k.mode() == Mode::Waiting {
                break;
            }
        }
        assert_eq!((k.mode(), d.saved.get()), (Mode::Waiting, true));
        assert_eq!(d.secs(), TRY_FOR.as_secs());
    }

    #[test]
    fn quitting_moves_and_saves_nothing_whatever_the_windows_do_then() {
        let (d, k) = desk(true, hung);
        *d.then.borrow_mut() = Some((6, Box::new(|k| k.stop())));
        start(&d, &k);
        assert_eq!(d.secs(), 6, "the tries ended");
        let did = d.did.borrow().len();
        assert_eq!((k.left(true), k.left(false), k.back()), (None, None, None));
        k.snapped(PAIR);
        assert!(d.acts.borrow().is_empty() && d.saved.get());
        assert_eq!(d.did.borrow().len(), did);
    }

    #[test]
    fn an_off_during_a_try_puts_back_what_that_try_placed() {
        // The click lands while the windows are being placed, from another thread.
        let (placing, begun) = std::sync::mpsc::channel();
        let slowly = move || {
            placing.send(()).unwrap();
            std::thread::sleep(Duration::from_millis(150));
        };
        let k = Keeper::new(Shared(Mutex::default(), Box::new(slowly)));
        let turn = k.loaded(true).unwrap();
        std::thread::scope(|s| {
            s.spawn(|| k.run(turn));
            begun.recv().unwrap();
            assert_eq!(k.toggled(false), (true, None));
        });
        assert_eq!(k.mode(), Mode::Off);
        assert_eq!(
            *locked(&k.host().0),
            [
                "trying",
                "watch chosen",
                "save off",
                "place",
                "put back",
                "off",
                "watch"
            ],
            "it never says on"
        );
    }
}
