//! The kept-alive launcher helper: one per distro, running the
//! launcher's `serve`, that a Jump talks to over its input and output instead
//! of starting a session of its own per click, which can hang (launch.rs says
//! why). This file speaks the protocol only; launch.rs, the one place that
//! starts a process, starts the helper and hands over its pipes. The pipes are
//! the app's own, with no port and no token, so nothing else can reach it.
//!
//! Requests, one a line: `ID TAB jump SOCKET PANE PID START`. The helper says
//! `ID TAB ack` once it has the request, then `ID TAB CODE TAB OUT TAB ERR`,
//! the launcher's exit code and the last line of its stdout and of its stderr.
#![cfg_attr(not(windows), allow(dead_code))]

use std::collections::{BTreeSet, HashMap};
use std::io::{BufRead, BufReader, Read, Write};
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use crate::said::Failure;

/// The helper's first line; the launcher's `SERVE_PROTOCOL` is the same text,
/// which a guard test asserts.
pub const PROTOCOL: &str = "klepsydra-serve 1";
/// Longest wait for a started helper's first line: a cold start of the Linux
/// side alone can take 20 s.
const START_WAIT: Duration = Duration::from_secs(30);
/// How soon a helper that could not start is tried again.
const RETRY: Duration = Duration::from_secs(30);
/// Calls in a row the helper does not take before it is ended as stuck.
const STUCK_AFTER: u32 = 3;
/// Lines a starting helper may print before `PROTOCOL` (a host's start-up
/// warnings); one more and it is refused.
const HELLO_LINES: usize = 5;
/// Longest line read from the helper; the launcher sends at most about 4000 bytes.
const MAX_LINE: u64 = 4096;

/// A started helper, handed over by its starter: where requests go, where
/// answers come from, and how to stop it.
pub struct Started {
    pub input: Box<dyn Write + Send>,
    pub output: Box<dyn Read + Send>,
    pub stop: Box<dyn FnMut() + Send>,
}

/// What the helper said about one call: the launcher's exit code and the last
/// line of its stdout and of its stderr.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Reply {
    pub code: i32,
    pub out: String,
    pub err: String,
}

/// One line from the helper about a call.
#[derive(Debug, PartialEq, Eq)]
enum Msg {
    Ack,
    Done(Reply),
}

/// How a call through the helper went.
#[derive(Debug, PartialEq, Eq)]
pub enum Outcome {
    /// The helper ran the call and said how it went.
    Answered(Reply),
    /// The helper took the call but did not finish it in time; it is still
    /// running there, so it is not tried again.
    Late,
    /// The call was not sent, or the helper ended: the caller goes the old
    /// way. The text says why, for the log.
    Unavailable(&'static str),
    /// Sent, but the helper did not take it in time.
    NotTaken,
}

/// One running helper.
struct Conn {
    input: Mutex<Box<dyn Write + Send>>,
    stop: Mutex<Box<dyn FnMut() + Send>>,
    waiters: Mutex<HashMap<u64, mpsc::Sender<Msg>>>,
    dead: AtomicBool,
    untaken: AtomicU32,
}

impl Conn {
    /// End the helper and release every call waiting on it.
    /// The first call does it; later ones return at once. `stop` must not
    /// block: it runs on a Jump's thread or the snapshot's.
    fn end(&self) {
        if self.dead.swap(true, Ordering::SeqCst) {
            return;
        }
        self.waiters
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .clear();
        (self.stop.lock().unwrap_or_else(|e| e.into_inner()))();
    }

    fn alive(&self) -> bool {
        !self.dead.load(Ordering::SeqCst)
    }
}

enum Slot {
    /// A start under way, by its generation: only that start may fill the slot.
    Starting(u64),
    Ready(Arc<Conn>),
    Down(Instant),
}

/// The helpers by distro, managed by the app.
#[derive(Default)]
pub struct Helpers {
    slots: Arc<Mutex<HashMap<String, Slot>>>,
    next: AtomicU64,
}

/// Whether `w` can travel as one field of a request line.
fn word_ok(w: &str) -> bool {
    !w.is_empty() && !w.contains(['\t', '\n', '\r'])
}

/// A line from the helper: `ID TAB ack`, or `ID TAB CODE TAB OUT TAB ERR`.
fn parse(line: &str) -> Option<(u64, Msg)> {
    let mut f = line.split('\t');
    let id = f.next()?.parse().ok()?;
    let second = f.next()?;
    if second == "ack" {
        return f.next().is_none().then_some((id, Msg::Ack));
    }
    let code = second.parse().ok()?;
    let out = f.next().unwrap_or("").to_string();
    let err = f.next().unwrap_or("").to_string();
    f.next()
        .is_none()
        .then_some((id, Msg::Done(Reply { code, out, err })))
}

/// One line from `r` without its newline, at most `MAX_LINE` bytes of it
/// (the rest of a longer line is skipped); None at the end of the stream.
fn read_line(r: &mut impl BufRead) -> Option<String> {
    let mut buf = Vec::new();
    let n = r.by_ref().take(MAX_LINE).read_until(b'\n', &mut buf).ok()?;
    if n == 0 {
        return None;
    }
    if buf.last() == Some(&b'\n') {
        buf.pop();
    } else if n as u64 == MAX_LINE {
        let mut rest = Vec::new();
        r.read_until(b'\n', &mut rest).ok()?;
    }
    if buf.last() == Some(&b'\r') {
        buf.pop();
    }
    Some(String::from_utf8_lossy(&buf).into_owned())
}

/// The card's words for the helper's answer, as a call of its own would give
/// them, or `said` when the helper's own time limit ended the call
/// (timeout's 124, or 137 once it had to kill).
fn answer(r: Reply, said: fn() -> String) -> Result<String, Failure> {
    match r.code {
        124 | 137 => Err(Failure::late(said())),
        code => crate::said::card_line(Some(code), &r.out, &r.err, || {
            format!("The launcher exited with code {code}.")
        }),
    }
}

/// Take over a started helper: Ok once its first line is `PROTOCOL`, within `wait`.
fn connect(started: Started, wait: Duration) -> Result<Arc<Conn>, String> {
    let Started {
        input,
        output,
        stop,
    } = started;
    let conn = Arc::new(Conn {
        input: Mutex::new(input),
        stop: Mutex::new(stop),
        waiters: Mutex::default(),
        dead: AtomicBool::new(false),
        untaken: AtomicU32::new(0),
    });
    let (hello_tx, hello) = mpsc::channel();
    let reader = Arc::clone(&conn);
    std::thread::spawn(move || {
        let mut out = BufReader::new(output);
        let mut before = Vec::new();
        let hello = loop {
            match read_line(&mut out) {
                Some(l) if l == PROTOCOL => break Ok(before),
                Some(l) if before.len() < HELLO_LINES => before.push(l),
                Some(l) => {
                    before.push(l);
                    break Err(before);
                }
                None => break Err(before),
            }
        };
        let ready = hello.is_ok();
        let _ = hello_tx.send(hello);
        if !ready {
            return reader.end();
        }
        while let Some(line) = read_line(&mut out) {
            let Some((id, msg)) = parse(&line) else {
                continue;
            };
            let mut waiters = reader.waiters.lock().unwrap_or_else(|e| e.into_inner());
            let to = match msg {
                Msg::Ack => waiters.get(&id).cloned(),
                Msg::Done(_) => waiters.remove(&id),
            };
            drop(waiters);
            if let Some(to) = to {
                let _ = to.send(msg);
            }
        }
        reader.end();
    });
    let refused = match hello.recv_timeout(wait) {
        Ok(Ok(before)) => {
            if let Some(l) = before.first() {
                log::info!(event = "klepsydra.helper.noise"; "launcher helper said {:?} before it was ready", cut(l));
            }
            return Ok(conn);
        }
        Ok(Err(before)) => match before.first() {
            Some(l) => format!("said {:?}, not {PROTOCOL:?}", cut(l)),
            None => "ended before it was ready".into(),
        },
        Err(mpsc::RecvTimeoutError::Disconnected) => "ended before it was ready".into(),
        Err(mpsc::RecvTimeoutError::Timeout) => {
            format!("was not ready in {:.1} s", wait.as_secs_f64())
        }
    };
    conn.end();
    Err(refused)
}

/// At most 80 characters of `l`, for the log.
fn cut(l: &str) -> String {
    l.chars().take(80).collect()
}

/// Send `words` to `conn` and wait for the helper to take them within
/// `take_wait`, then for its answer until `deadline`.
fn send(conn: &Conn, id: u64, words: &[String], take_wait: Duration, deadline: Instant) -> Outcome {
    let (tx, rx) = mpsc::channel();
    {
        // Checked under the waiters' lock, which `end` takes after marking the
        // helper dead: a call either sees it dead here or is released by `end`.
        let mut waiters = conn.waiters.lock().unwrap_or_else(|e| e.into_inner());
        if !conn.alive() {
            return Outcome::Unavailable("ended");
        }
        waiters.insert(id, tx);
    }
    let forget = || {
        conn.waiters
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .remove(&id);
    };
    let line = format!("{id}\t{}\n", words.join("\t"));
    let sent = {
        let mut input = conn.input.lock().unwrap_or_else(|e| e.into_inner());
        input
            .write_all(line.as_bytes())
            .and_then(|()| input.flush())
    };
    if sent.is_err() {
        conn.end();
        return Outcome::Unavailable("could not be written to");
    }
    match rx.recv_timeout(take_wait) {
        Ok(Msg::Done(r)) => {
            conn.untaken.store(0, Ordering::SeqCst);
            return Outcome::Answered(r);
        }
        Ok(Msg::Ack) => conn.untaken.store(0, Ordering::SeqCst),
        Err(mpsc::RecvTimeoutError::Disconnected) => return Outcome::Unavailable("ended"),
        Err(mpsc::RecvTimeoutError::Timeout) => {
            forget();
            if conn.untaken.fetch_add(1, Ordering::SeqCst) + 1 >= STUCK_AFTER {
                conn.end();
            }
            return Outcome::NotTaken;
        }
    }
    // Taken: the call runs in the helper now, so it is waited for, not sent
    // again; only a helper that ends first sends the caller the old way.
    loop {
        match rx.recv_timeout(deadline.saturating_duration_since(Instant::now())) {
            Ok(Msg::Done(r)) => return Outcome::Answered(r),
            Ok(Msg::Ack) => {}
            Err(mpsc::RecvTimeoutError::Disconnected) => return Outcome::Unavailable("ended"),
            Err(mpsc::RecvTimeoutError::Timeout) => {
                forget();
                return Outcome::Late;
            }
        }
    }
}

impl Helpers {
    /// `key`'s running helper, or None after starting one with `start` on a
    /// thread of its own, unless one is starting or failed less than `RETRY` ago.
    fn ready_or_start(
        &self,
        key: &str,
        start: impl FnOnce() -> Result<Started, String> + Send + 'static,
        wait: Duration,
    ) -> Option<Arc<Conn>> {
        let mut slots = self.slots.lock().unwrap_or_else(|e| e.into_inner());
        match slots.get(key) {
            Some(Slot::Ready(c)) if c.alive() => return Some(Arc::clone(c)),
            Some(Slot::Starting(_)) => return None,
            Some(Slot::Down(at)) if at.elapsed() < RETRY => return None,
            _ => {}
        }
        let generation = self.next.fetch_add(1, Ordering::Relaxed);
        slots.insert(key.to_owned(), Slot::Starting(generation));
        drop(slots);
        let (slots, key) = (Arc::clone(&self.slots), key.to_owned());
        std::thread::spawn(move || {
            let slot = match start().and_then(|s| connect(s, wait)) {
                Ok(c) => {
                    log::info!(event = "klepsydra.helper.ready", distro = key.as_str(); "launcher helper: ready");
                    Slot::Ready(c)
                }
                Err(e) => {
                    log::warn!(event = "klepsydra.helper.failed", distro = key.as_str(); "launcher helper: {e}");
                    Slot::Down(Instant::now())
                }
            };
            let mut slots = slots.lock().unwrap_or_else(|e| e.into_inner());
            // `retain` dropped this start, and maybe a later Jump began
            // another: only the start the slot still names fills it.
            if matches!(slots.get(&key), Some(Slot::Starting(g)) if *g == generation) {
                slots.insert(key, slot);
            } else if let Slot::Ready(c) = slot {
                drop(slots);
                c.end();
            }
        });
        None
    }

    /// End the helpers whose key is not in `keep`, on a thread of their own:
    /// a helper runs only while a session it can reach does.
    pub fn retain(&self, keep: &BTreeSet<String>) {
        let mut ended = Vec::new();
        self.slots
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .retain(|key, slot| {
                let kept = keep.contains(key);
                if let (false, Slot::Ready(c)) = (kept, &slot) {
                    ended.push(Arc::clone(c));
                }
                kept
            });
        if !ended.is_empty() {
            std::thread::spawn(move || ended.iter().for_each(|c| c.end()));
        }
    }

    /// Run launcher call `words` (`jump SOCKET PANE PID START`) through `key`'s
    /// helper: taken within `take_wait`, answered within `wait`. With no helper
    /// running, one is started with `start` for the next call and this one is
    /// Unavailable at once.
    pub fn call(
        &self,
        key: &str,
        start: impl FnOnce() -> Result<Started, String> + Send + 'static,
        words: &[String],
        (wait, take_wait): (Duration, Duration),
    ) -> Outcome {
        let deadline = Instant::now() + wait;
        if !words.iter().all(|w| word_ok(w)) {
            return Outcome::Unavailable("a word cannot be sent");
        }
        let Some(conn) = self.ready_or_start(key, start, START_WAIT) else {
            return Outcome::Unavailable("not ready");
        };
        let id = self.next.fetch_add(1, Ordering::Relaxed);
        send(&conn, id, words, take_wait.min(wait), deadline)
    }

    /// A Jump, launcher call `words`, through `key`'s helper; when the helper
    /// is not running, ends, or does not take the call within `take_wait`,
    /// through `fallback` (a call of its own) in what is left of `wait`. A
    /// Jump the helper took goes the old way only if the helper ends first:
    /// it is safe to run twice, since it selects a window and opens a tab only
    /// under the launcher's lock after checking again that none is attached.
    /// `said` is the card's line when the call ran out of time.
    pub fn jump_or(
        &self,
        key: &str,
        start: impl FnOnce() -> Result<Started, String> + Send + 'static,
        words: &[String],
        (wait, take_wait): (Duration, Duration),
        said: fn() -> String,
        fallback: impl FnOnce(Duration) -> Result<String, Failure>,
    ) -> Result<String, Failure> {
        let started = Instant::now();
        let why = match self.call(key, start, words, (wait, take_wait)) {
            Outcome::Answered(r) => return answer(r, said),
            Outcome::Late => return Err(Failure::late(said())),
            Outcome::Unavailable(why) => why,
            Outcome::NotTaken => "did not take the call",
        };
        log::info!(event = "klepsydra.helper.passed_over", distro = key; "launcher helper {why}; the jump starts a call of its own");
        fallback(wait.saturating_sub(started.elapsed()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{PipeReader, PipeWriter};

    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    fn said() -> String {
        "timed out".into()
    }

    fn late() -> Result<String, Failure> {
        Err(Failure::late(said()))
    }

    fn exited(code: i32, card: &str) -> Result<String, Failure> {
        Err(Failure {
            exit_code: Some(code),
            ..Failure::from(card.to_owned())
        })
    }

    const SEC: Duration = Duration::from_secs(1);

    /// The fake helper's side of the answer pipe; stopping it closes the pipe.
    #[derive(Clone)]
    struct Say(Arc<Mutex<Option<PipeWriter>>>);

    impl Say {
        fn line(&self, l: &str) {
            if let Some(w) = self.0.lock().unwrap().as_mut() {
                let _ = writeln!(w, "{l}");
            }
        }
    }

    /// The fields of each request the fake helper reads.
    fn requests(r: PipeReader) -> impl Iterator<Item = Vec<String>> {
        BufReader::new(r)
            .lines()
            .map_while(Result::ok)
            .map(|l| l.split('\t').map(String::from).collect())
    }

    /// A helper played by a thread running `play`, which reads the requests
    /// and answers through `Say`. Stopping it closes its output.
    fn fake(
        play: impl FnOnce(PipeReader, Say) + Send + 'static,
    ) -> impl FnOnce() -> Result<Started, String> + Send + 'static {
        move || {
            let (req_r, req_w) = std::io::pipe().unwrap();
            let (ans_r, ans_w) = std::io::pipe().unwrap();
            let say = Say(Arc::new(Mutex::new(Some(ans_w))));
            let stop = say.clone();
            std::thread::spawn(move || play(req_r, say));
            Ok(Started {
                input: Box::new(req_w),
                output: Box::new(ans_r),
                stop: Box::new(move || drop(stop.0.lock().unwrap().take())),
            })
        }
    }

    /// Says hello, takes each request at once and answers `0`, `did VERB A`.
    fn echo() -> impl FnOnce() -> Result<Started, String> + Send + 'static {
        fake(|r, say| {
            say.line(PROTOCOL);
            for w in requests(r) {
                say.line(&format!("{}\tack", w[0]));
                say.line(&format!("{}\t0\tdid {} {}\t", w[0], w[1], w[2]));
            }
        })
    }

    fn never() -> impl FnOnce() -> Result<Started, String> + Send + 'static {
        || panic!("started a helper")
    }

    /// Wait until `key`'s helper is running, or fail after 10 s.
    fn ready(h: &Helpers, key: &str) {
        let until = Instant::now() + 10 * SEC;
        loop {
            if matches!(h.slots.lock().unwrap().get(key), Some(Slot::Ready(c)) if c.alive()) {
                return;
            }
            assert!(Instant::now() < until, "helper never became ready");
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    /// `h` with `key`'s helper started by `start` and running.
    fn running(start: impl FnOnce() -> Result<Started, String> + Send + 'static) -> Helpers {
        let h = Helpers::default();
        assert_eq!(
            h.call("d", start, &s(&["jump", "/s"]), (SEC, SEC)),
            Outcome::Unavailable("not ready")
        );
        ready(&h, "d");
        h
    }

    fn alive(h: &Helpers) -> bool {
        matches!(h.slots.lock().unwrap().get("d"), Some(Slot::Ready(c)) if c.alive())
    }

    #[test]
    fn parse_reads_acks_and_answers() {
        assert_eq!(parse("7\tack"), Some((7, Msg::Ack)));
        let done = |code, out: &str, err: &str| {
            Msg::Done(Reply {
                code,
                out: out.into(),
                err: err.into(),
            })
        };
        assert_eq!(
            parse("7\t0\tSelected.\t"),
            Some((7, done(0, "Selected.", "")))
        );
        assert_eq!(
            parse("8\t1\t\tNo pane."),
            Some((8, done(1, "", "No pane.")))
        );
        assert_eq!(parse("8\t1"), Some((8, done(1, "", ""))));
        for bad in [
            "x\t0\tno\t",
            "9",
            "9\tno\tline\t",
            "9\tack\textra",
            "9\t0\ta\tb\tc",
        ] {
            assert_eq!(parse(bad), None, "{bad:?}");
        }
    }

    #[test]
    fn read_line_caps_a_long_line_and_keeps_the_next() {
        let long = "a".repeat(10_000);
        let text = format!("{long}\nnext\r\n");
        let mut r = BufReader::new(text.as_bytes());
        assert_eq!(read_line(&mut r).map(|l| l.len()), Some(MAX_LINE as usize));
        assert_eq!(read_line(&mut r).as_deref(), Some("next"));
        assert_eq!(read_line(&mut r), None);
    }

    #[test]
    fn answer_reads_like_a_call_of_its_own() {
        let r = |code: i32, out: &str, err: &str| Reply {
            code,
            out: out.into(),
            err: err.into(),
        };
        assert_eq!(
            answer(r(0, "Selected.", "a warning"), said),
            Ok("Selected.".into())
        );
        assert_eq!(answer(r(124, "x", "y"), said), late());
        assert_eq!(answer(r(137, "", ""), said), late());
        assert_eq!(answer(r(1, "out", "No pane."), said), exited(1, "No pane."));
        assert_eq!(answer(r(1, "out", ""), said), exited(1, "out"));
        assert_eq!(
            answer(r(3, "", ""), said),
            exited(3, "The launcher exited with code 3.")
        );
    }

    #[test]
    fn the_first_call_starts_the_helper_and_the_next_uses_it() {
        let h = running(echo());
        assert_eq!(
            h.call(
                "d",
                never(),
                &s(&["jump", "/s", "%1", "1", "2"]),
                (5 * SEC, SEC)
            ),
            Outcome::Answered(Reply {
                code: 0,
                out: "did jump /s".into(),
                err: String::new()
            })
        );
    }

    #[test]
    fn a_word_that_cannot_travel_is_never_sent() {
        let h = running(echo());
        for w in ["a\tb", "a\nb", "a\rb", ""] {
            assert_eq!(
                h.call("d", never(), &s(&["jump", w]), (SEC, SEC)),
                Outcome::Unavailable("a word cannot be sent"),
                "{w:?}"
            );
        }
    }

    #[test]
    fn a_helper_with_another_first_line_is_refused_and_not_retried_at_once() {
        let h = Helpers::default();
        let start = fake(|_r, say| {
            say.line("klepsydra-serve 0");
            drop(say.0.lock().unwrap().take());
        });
        let _ = h.call("d", start, &s(&["jump", "/s"]), (SEC, SEC));
        let until = Instant::now() + 10 * SEC;
        while !matches!(h.slots.lock().unwrap().get("d"), Some(Slot::Down(_))) {
            assert!(Instant::now() < until, "a wrong first line was taken");
            std::thread::sleep(Duration::from_millis(10));
        }
        let tried = Arc::new(AtomicBool::new(false));
        let again = {
            let tried = Arc::clone(&tried);
            move || {
                tried.store(true, Ordering::SeqCst);
                Err("tried".to_string())
            }
        };
        assert_eq!(
            h.call("d", again, &s(&["jump", "/s"]), (SEC, SEC)),
            Outcome::Unavailable("not ready")
        );
        std::thread::sleep(Duration::from_millis(200));
        assert!(!tried.load(Ordering::SeqCst), "retried at once");
    }

    #[test]
    fn a_warning_before_the_first_line_is_let_through_but_not_endless_ones() {
        let warned = fake(|r, say| {
            say.line("a start-up warning");
            say.line(PROTOCOL);
            for _ in requests(r) {}
        });
        assert!(connect(warned().unwrap(), 5 * SEC).is_ok());
        let most = fake(|r, say| {
            for _ in 0..HELLO_LINES {
                say.line("a start-up warning");
            }
            say.line(PROTOCOL);
            for _ in requests(r) {}
        });
        assert!(connect(most().unwrap(), 5 * SEC).is_ok());
        let one_more = fake(|_r, say| {
            for _ in 0..=HELLO_LINES {
                say.line("a start-up warning");
            }
            say.line(PROTOCOL);
        });
        assert_eq!(
            connect(one_more().unwrap(), 5 * SEC).err().as_deref(),
            Some("said \"a start-up warning\", not \"klepsydra-serve 1\"")
        );
        let chatty = fake(|_r, say| loop {
            say.line("noise");
            std::thread::sleep(Duration::from_millis(5));
        });
        let at = Instant::now();
        let r = connect(chatty().unwrap(), 5 * SEC);
        assert_eq!(
            r.err().as_deref(),
            Some("said \"noise\", not \"klepsydra-serve 1\"")
        );
        assert!(at.elapsed() < SEC);
    }

    #[test]
    fn a_helper_is_stopped_once_however_often_it_is_ended() {
        let stops = Arc::new(AtomicU32::new(0));
        let mut started = echo()().unwrap();
        let mut stop = started.stop;
        let counted = Arc::clone(&stops);
        started.stop = Box::new(move || {
            counted.fetch_add(1, Ordering::SeqCst);
            stop();
        });
        let conn = connect(started, 5 * SEC).unwrap();
        conn.end();
        conn.end();
        assert_eq!(stops.load(Ordering::SeqCst), 1);
    }

    /// A helper that starts once `go` says so, and records being stopped.
    fn gated(
        go: mpsc::Receiver<()>,
        stopped: Arc<AtomicBool>,
    ) -> impl FnOnce() -> Result<Started, String> + Send + 'static {
        move || {
            go.recv().unwrap();
            let mut st = echo()()?;
            let mut stop = st.stop;
            st.stop = Box::new(move || {
                stopped.store(true, Ordering::SeqCst);
                stop();
            });
            Ok(st)
        }
    }

    #[test]
    fn a_start_dropped_by_retain_never_fills_a_later_starts_slot() {
        let h = Helpers::default();
        let (go1, rx1) = mpsc::channel();
        let (go2, rx2) = mpsc::channel();
        let stopped1 = Arc::new(AtomicBool::new(false));
        let w = s(&["jump", "/s"]);
        let first = gated(rx1, Arc::clone(&stopped1));
        assert_eq!(
            h.call("d", first, &w, (SEC, SEC)),
            Outcome::Unavailable("not ready")
        );
        h.retain(&BTreeSet::new());
        let second = gated(rx2, Arc::new(AtomicBool::new(false)));
        assert_eq!(
            h.call("d", second, &w, (SEC, SEC)),
            Outcome::Unavailable("not ready")
        );
        go1.send(()).unwrap();
        let until = Instant::now() + 10 * SEC;
        while !stopped1.load(Ordering::SeqCst) {
            assert!(Instant::now() < until, "a dropped start was kept running");
            std::thread::sleep(Duration::from_millis(10));
        }
        assert!(matches!(
            h.slots.lock().unwrap().get("d"),
            Some(Slot::Starting(_))
        ));
        go2.send(()).unwrap();
        ready(&h, "d");
    }

    #[test]
    fn a_helper_that_never_says_hello_is_ended() {
        let started = fake(|_r, _say| std::thread::sleep(30 * SEC))().unwrap();
        let r = connect(started, Duration::from_millis(300));
        assert_eq!(r.err().as_deref(), Some("was not ready in 0.3 s"));
    }

    #[test]
    fn answers_reach_their_own_callers() {
        let h = Arc::new(running(fake(|r, say| {
            say.line(PROTOCOL);
            let mut it = requests(r);
            let (a, b) = (it.next().unwrap(), it.next().unwrap());
            for id in [&a[0], &b[0]] {
                say.line(&format!("{id}\tack"));
            }
            say.line(&format!("{}\t0\tsecond\t", b[0]));
            say.line(&format!("{}\t0\tfirst\t", a[0]));
            for _ in it {}
        })));
        let first = {
            let h = Arc::clone(&h);
            std::thread::spawn(move || h.call("d", never(), &s(&["jump", "1"]), (5 * SEC, SEC)))
        };
        std::thread::sleep(Duration::from_millis(200));
        let second = h.call("d", never(), &s(&["jump", "2"]), (5 * SEC, SEC));
        let out = |o: Outcome| match o {
            Outcome::Answered(r) => r.out,
            other => panic!("{other:?}"),
        };
        assert_eq!(out(first.join().unwrap()), "first");
        assert_eq!(out(second), "second");
    }

    #[test]
    fn a_helper_that_ends_mid_call_is_unavailable_and_started_again() {
        let h = running(fake(|r, say| {
            say.line(PROTOCOL);
            let _ = requests(r).next();
            drop(say.0.lock().unwrap().take());
        }));
        assert_eq!(
            h.call("d", never(), &s(&["jump", "1"]), (5 * SEC, SEC)),
            Outcome::Unavailable("ended")
        );
        assert!(!alive(&h));
        assert_eq!(
            h.call("d", echo(), &s(&["jump", "1"]), (5 * SEC, SEC)),
            Outcome::Unavailable("not ready")
        );
        ready(&h, "d");
    }

    #[test]
    fn a_call_on_an_ended_helper_returns_at_once() {
        let started = echo()().unwrap();
        let conn = connect(started, 5 * SEC).unwrap();
        conn.end();
        let at = Instant::now();
        assert_eq!(
            send(&conn, 1, &s(&["jump", "1"]), 5 * SEC, at + 10 * SEC),
            Outcome::Unavailable("ended")
        );
        assert!(at.elapsed() < SEC);
    }

    #[test]
    fn a_helper_that_takes_nothing_is_ended_after_stuck_after_misses() {
        let h = running(fake(|r, say| {
            say.line(PROTOCOL);
            for _ in requests(r) {}
        }));
        let short = Duration::from_millis(100);
        for _ in 0..STUCK_AFTER {
            assert_eq!(
                h.call("d", never(), &s(&["jump", "1"]), (SEC, short)),
                Outcome::NotTaken
            );
        }
        assert!(!alive(&h), "a helper that takes nothing is kept");
    }

    #[test]
    fn a_call_taken_between_misses_keeps_the_helper() {
        let h = running(fake(|r, say| {
            say.line(PROTOCOL);
            for w in requests(r) {
                if w[2] == "yes" {
                    say.line(&format!("{}\tack", w[0]));
                    say.line(&format!("{}\t0\tok\t", w[0]));
                }
            }
        }));
        let short = Duration::from_millis(200);
        for a in ["no", "no", "yes", "no", "no", "yes"] {
            let o = h.call("d", never(), &s(&["jump", a]), (SEC, short));
            assert_eq!(o == Outcome::NotTaken, a == "no", "after {a}: {o:?}");
        }
        assert!(alive(&h));
    }

    #[test]
    fn a_slow_call_once_taken_is_late_not_a_miss() {
        let h = running(fake(|r, say| {
            say.line(PROTOCOL);
            for w in requests(r) {
                say.line(&format!("{}\tack", w[0]));
            }
        }));
        for _ in 0..=STUCK_AFTER {
            assert_eq!(
                h.call(
                    "d",
                    never(),
                    &s(&["jump", "1"]),
                    (Duration::from_millis(300), SEC)
                ),
                Outcome::Late
            );
        }
        assert!(alive(&h), "a helper that takes calls is kept");
    }

    #[test]
    fn retain_ends_the_helpers_not_kept() {
        let h = running(echo());
        h.retain(&BTreeSet::from(["d".to_string()]));
        assert!(alive(&h));
        let conn = match h.slots.lock().unwrap().get("d") {
            Some(Slot::Ready(c)) => Arc::clone(c),
            _ => unreachable!(),
        };
        h.retain(&BTreeSet::new());
        assert!(h.slots.lock().unwrap().is_empty());
        let until = Instant::now() + 10 * SEC;
        while conn.alive() {
            assert!(Instant::now() < until, "a helper not kept was left running");
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    #[test]
    fn a_helper_slow_to_stop_holds_up_no_other_call() {
        let h = running(echo());
        let slow = {
            let start = echo();
            move || {
                let mut st = start()?;
                let mut stop = st.stop;
                st.stop = Box::new(move || {
                    std::thread::sleep(3 * SEC);
                    stop();
                });
                Ok(st)
            }
        };
        let _ = h.call("slow", slow, &s(&["jump", "/s"]), (SEC, SEC));
        ready(&h, "slow");
        let at = Instant::now();
        h.retain(&BTreeSet::from(["d".to_string()]));
        let o = h.call(
            "d",
            never(),
            &s(&["jump", "/s", "%1", "1", "2"]),
            (5 * SEC, SEC),
        );
        assert!(matches!(o, Outcome::Answered(_)), "{o:?}");
        assert!(at.elapsed() < SEC, "{:?}", at.elapsed());
    }

    #[test]
    fn a_taken_jump_goes_the_old_way_only_when_the_helper_ends() {
        let h = running(fake(|r, say| {
            say.line(PROTOCOL);
            let w = requests(r).next().unwrap();
            say.line(&format!("{}\tack", w[0]));
            drop(say.0.lock().unwrap().take());
        }));
        let r = h.jump_or(
            "d",
            never(),
            &s(&["jump", "/s"]),
            (5 * SEC, SEC),
            said,
            |_| Ok("again".into()),
        );
        assert_eq!(r, Ok("again".into()));
    }

    #[test]
    fn jump_or_goes_the_old_way_when_no_helper_runs() {
        let h = Helpers::default();
        let wait = 15 * SEC;
        let mut left = None;
        let r = h.jump_or(
            "d",
            || Err("could not start".into()),
            &s(&["jump", "/s", "%1", "1", "2"]),
            (wait, 2 * SEC),
            said,
            |l| {
                left = Some(l);
                Ok("by a call of its own".into())
            },
        );
        assert_eq!(r, Ok("by a call of its own".into()));
        assert!(left.expect("the old way was not taken") > wait - SEC);
    }

    #[test]
    fn jump_or_takes_the_helpers_answer() {
        let h = running(echo());
        let r = h.jump_or(
            "d",
            never(),
            &s(&["jump", "/s", "%1", "1", "2"]),
            (15 * SEC, 2 * SEC),
            said,
            |_| panic!("went the old way although the helper answered"),
        );
        assert_eq!(r, Ok("did jump /s".into()));
    }

    #[test]
    fn jump_or_after_a_helper_that_does_not_take_it_has_what_is_left() {
        let h = running(fake(|r, say| {
            say.line(PROTOCOL);
            for _ in requests(r) {}
        }));
        let words = s(&["jump", "/s", "%1", "1", "2"]);
        let mut left = None;
        let r = h.jump_or(
            "d",
            never(),
            &words,
            (3 * SEC, Duration::from_millis(300)),
            said,
            |l| {
                left = Some(l);
                Err("no answer".to_owned().into())
            },
        );
        assert_eq!(r, Err("no answer".to_owned().into()));
        let left = left.expect("the old way was not taken");
        assert!(left <= Duration::from_millis(2700), "{left:?}");
        assert!(left >= 2 * SEC, "{left:?}");
        // The wait to be taken never runs past the Jump's own.
        let (mut left, at) = (None, Instant::now());
        let _ = h.jump_or(
            "d",
            never(),
            &words,
            (Duration::from_millis(200), 5 * SEC),
            said,
            |l| {
                left = Some(l);
                Ok(String::new())
            },
        );
        assert!(at.elapsed() < 2 * SEC);
        assert_eq!(left, Some(Duration::ZERO));
    }

    #[test]
    fn jump_or_never_runs_a_taken_jump_again() {
        let h = running(fake(|r, say| {
            say.line(PROTOCOL);
            for w in requests(r) {
                say.line(&format!("{}\tack", w[0]));
                if w[2] == "slow" {
                    say.line(&format!("{}\t124\t\t", w[0]));
                }
            }
        }));
        let again = |_| -> Result<String, Failure> { panic!("ran a taken jump again") };
        let late = h.jump_or(
            "d",
            never(),
            &s(&["jump", "late"]),
            (Duration::from_millis(400), SEC),
            said,
            again,
        );
        assert_eq!(late, self::late());
        let limited = h.jump_or(
            "d",
            never(),
            &s(&["jump", "slow"]),
            (5 * SEC, SEC),
            said,
            again,
        );
        assert_eq!(limited, self::late());
    }

    #[test]
    fn protocol_matches_the_launcher() {
        let script = include_str!("../../hooks/klepsydra-launch.sh");
        assert!(
            script.contains(&format!("SERVE_PROTOCOL=\"{PROTOCOL}\"")),
            "the launcher's SERVE_PROTOCOL differs from helper::PROTOCOL"
        );
    }
}
