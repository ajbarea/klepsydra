//! The kept-alive launcher helper (#717): one process per distro running
//! `klepsydra-launch.sh serve`, started while WSL answers, that a Jump talks
//! to over its stdin and stdout instead of starting wsl.exe per click. A new
//! WSL session can hang for 15 s or more while sessions already open keep
//! working (microsoft/WSL#40795, #42006). The pipes are this process's own:
//! no port and no token, so nothing else on the machine can reach the helper.
//! A native Linux build runs the launcher directly and starts no helper.
#![cfg_attr(not(windows), allow(dead_code))]

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

/// The helper's first line; the launcher's `SERVE_PROTOCOL` is the same text,
/// which a guard test asserts.
pub const PROTOCOL: &str = "klepsydra-serve 1";
/// Longest wait for a started helper's first line: a cold WSL start alone can
/// take 20 s.
const START_WAIT: Duration = Duration::from_secs(30);
/// How soon a helper that could not start is tried again.
const RETRY: Duration = Duration::from_secs(30);
/// Calls in a row that get no answer before the helper is taken for stuck,
/// ended and started again.
const STUCK_AFTER: u32 = 3;
/// Longest line read from the helper; the launcher caps its own at 200 characters.
const MAX_LINE: u64 = 4096;

/// What the helper said about one call: the launcher's exit code and its last line.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Reply {
    pub code: i32,
    pub line: String,
}

/// How a call through the helper went.
#[derive(Debug, PartialEq, Eq)]
pub enum Outcome {
    /// The helper ran the call and said how it went.
    Answered(Reply),
    /// The call was not sent, or the helper ended before answering: the
    /// caller goes the old way. The text says why, for the log.
    Unavailable(&'static str),
    /// Sent, but no answer in time.
    NoAnswer,
}

type Waiters = Mutex<HashMap<u64, mpsc::Sender<Reply>>>;

/// One running helper.
struct Conn {
    stdin: Mutex<ChildStdin>,
    child: Mutex<Child>,
    waiters: Waiters,
    dead: AtomicBool,
    unanswered: AtomicU32,
}

impl Conn {
    /// End the helper and release every call waiting on it.
    fn end(&self) {
        self.dead.store(true, Ordering::SeqCst);
        self.waiters
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .clear();
        let mut child = self.child.lock().unwrap_or_else(|e| e.into_inner());
        let _ = child.kill();
    }

    fn alive(&self) -> bool {
        !self.dead.load(Ordering::SeqCst)
    }
}

enum Slot {
    Starting,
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

/// An answer line, `ID TAB CODE TAB LINE`.
fn parse(line: &str) -> Option<(u64, Reply)> {
    let mut f = line.splitn(3, '\t');
    let id = f.next()?.parse().ok()?;
    let code = f.next()?.parse().ok()?;
    let line = f.next().unwrap_or("").trim().to_string();
    Some((id, Reply { code, line }))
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

/// The card's words for the helper's answer: the launcher's line, or `said`
/// when the helper's own time limit ended the call (timeout's 124, or 137
/// once it had to kill).
fn answer(r: Reply, said: fn() -> String) -> Result<String, String> {
    match r.code {
        0 => Ok(r.line),
        124 | 137 => Err(said()),
        code if r.line.is_empty() => Err(format!("The launcher exited with code {code}.")),
        _ => Err(r.line),
    }
}

/// Start `cmd` as a helper: Ok once its first line is `PROTOCOL`, within `wait`.
fn spawn(mut cmd: Command, wait: Duration) -> Result<Arc<Conn>, String> {
    let mut child = cmd
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("could not start: {e}"))?;
    let (Some(stdin), Some(stdout)) = (child.stdin.take(), child.stdout.take()) else {
        let _ = child.kill();
        return Err("gave no pipes".into());
    };
    let conn = Arc::new(Conn {
        stdin: Mutex::new(stdin),
        child: Mutex::new(child),
        waiters: Mutex::default(),
        dead: AtomicBool::new(false),
        unanswered: AtomicU32::new(0),
    });
    let (hello_tx, hello) = mpsc::channel();
    let reader = Arc::clone(&conn);
    std::thread::spawn(move || {
        let mut out = BufReader::new(stdout);
        let _ = hello_tx.send(read_line(&mut out));
        while let Some(line) = read_line(&mut out) {
            if let Some((id, reply)) = parse(&line) {
                let to = reader
                    .waiters
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .remove(&id);
                if let Some(to) = to {
                    let _ = to.send(reply);
                }
            }
        }
        reader.end();
        let _ = reader
            .child
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .wait();
    });
    match hello.recv_timeout(wait) {
        Ok(Some(l)) if l == PROTOCOL => Ok(conn),
        Ok(Some(l)) => {
            conn.end();
            Err(format!(
                "said {:?}, not {PROTOCOL:?}",
                l.chars().take(80).collect::<String>()
            ))
        }
        Ok(None) | Err(mpsc::RecvTimeoutError::Disconnected) => {
            conn.end();
            Err("ended before it was ready".into())
        }
        Err(mpsc::RecvTimeoutError::Timeout) => {
            conn.end();
            Err(format!("was not ready in {:.1} s", wait.as_secs_f64()))
        }
    }
}

impl Helpers {
    /// Start `key`'s helper with `cmd` on a thread of its own unless one runs,
    /// is starting, or failed to start less than `RETRY` ago.
    pub fn ensure(&self, key: &str, cmd: impl FnOnce() -> Command) {
        self.ready_or_start(key, cmd, START_WAIT);
    }

    /// `key`'s running helper, or None after starting one where `ensure` would.
    fn ready_or_start(
        &self,
        key: &str,
        cmd: impl FnOnce() -> Command,
        wait: Duration,
    ) -> Option<Arc<Conn>> {
        let mut slots = self.slots.lock().unwrap_or_else(|e| e.into_inner());
        match slots.get(key) {
            Some(Slot::Ready(c)) if c.alive() => return Some(Arc::clone(c)),
            Some(Slot::Starting) => return None,
            Some(Slot::Down(at)) if at.elapsed() < RETRY => return None,
            _ => {}
        }
        slots.insert(key.to_owned(), Slot::Starting);
        drop(slots);
        let (slots, key, cmd) = (Arc::clone(&self.slots), key.to_owned(), cmd());
        std::thread::spawn(move || {
            let slot = match spawn(cmd, wait) {
                Ok(c) => {
                    log::info!(distro = key.as_str(); "launcher helper: ready");
                    Slot::Ready(c)
                }
                Err(e) => {
                    log::warn!(distro = key.as_str(); "launcher helper: {e}");
                    Slot::Down(Instant::now())
                }
            };
            slots
                .lock()
                .unwrap_or_else(|e| e.into_inner())
                .insert(key, slot);
        });
        None
    }

    /// Run launcher call `words` (`jump SOCKET PANE PID START`) through
    /// `key`'s helper, waiting at most `wait` for its answer. With no helper
    /// running, one is started with `cmd` for the next call and this one is
    /// Unavailable at once.
    pub fn call(
        &self,
        key: &str,
        cmd: impl FnOnce() -> Command,
        words: &[String],
        wait: Duration,
    ) -> Outcome {
        self.call_with(key, cmd, words, wait, START_WAIT)
    }

    /// A Jump, launcher call `words`, through `key`'s helper, waiting for it
    /// at most `helper_wait`; when the helper is not running or does not
    /// answer, through `fallback` (a new wsl.exe), given what is left of `wait`.
    /// `said` is the card's line when the call ran out of time.
    pub fn jump_or(
        &self,
        key: &str,
        cmd: impl FnOnce() -> Command,
        words: &[String],
        (wait, helper_wait): (Duration, Duration),
        said: fn() -> String,
        fallback: impl FnOnce(Duration) -> Result<String, String>,
    ) -> Result<String, String> {
        let started = Instant::now();
        let why = match self.call(key, cmd, words, helper_wait.min(wait)) {
            Outcome::Answered(r) => return answer(r, said),
            Outcome::Unavailable(why) => why,
            Outcome::NoAnswer => "gave no answer",
        };
        log::info!("launcher helper {why}; the jump goes through a new wsl.exe");
        fallback(wait.saturating_sub(started.elapsed()))
    }

    fn call_with(
        &self,
        key: &str,
        cmd: impl FnOnce() -> Command,
        words: &[String],
        wait: Duration,
        start_wait: Duration,
    ) -> Outcome {
        if !words.iter().all(|w| word_ok(w)) {
            return Outcome::Unavailable("a word cannot be sent");
        }
        let Some(conn) = self.ready_or_start(key, cmd, start_wait) else {
            return Outcome::Unavailable("not ready");
        };
        let id = self.next.fetch_add(1, Ordering::Relaxed);
        let (tx, rx) = mpsc::channel();
        conn.waiters
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .insert(id, tx);
        let line = format!("{id}\t{}\n", words.join("\t"));
        let sent = {
            let mut stdin = conn.stdin.lock().unwrap_or_else(|e| e.into_inner());
            stdin
                .write_all(line.as_bytes())
                .and_then(|()| stdin.flush())
        };
        if sent.is_err() {
            conn.end();
            return Outcome::Unavailable("could not be written to");
        }
        match rx.recv_timeout(wait) {
            Ok(reply) => {
                conn.unanswered.store(0, Ordering::SeqCst);
                Outcome::Answered(reply)
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => Outcome::Unavailable("ended"),
            Err(mpsc::RecvTimeoutError::Timeout) => {
                conn.waiters
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .remove(&id);
                if conn.unanswered.fetch_add(1, Ordering::SeqCst) + 1 >= STUCK_AFTER {
                    conn.end();
                }
                Outcome::NoAnswer
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(unix)]
    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    #[cfg(unix)]
    /// A helper made of a bash script: `body` reads the requests.
    fn sh(body: &str) -> impl FnOnce() -> Command {
        let body = body.to_owned();
        move || {
            let mut c = Command::new("bash");
            c.args(["-c", &body]);
            c
        }
    }

    #[cfg(unix)]
    /// The launcher's own `serve`.
    fn launcher_serve() -> impl FnOnce() -> Command {
        || {
            let script = concat!(env!("CARGO_MANIFEST_DIR"), "/../hooks/klepsydra-launch.sh");
            let mut c = Command::new("bash");
            c.args([script, "serve"]);
            c
        }
    }

    #[cfg(unix)]
    /// Wait until `key`'s helper is running, or fail after 10 s.
    fn ready(h: &Helpers, key: &str) {
        let until = Instant::now() + Duration::from_secs(10);
        loop {
            let slots = h.slots.lock().unwrap();
            if let Some(Slot::Ready(c)) = slots.get(key) {
                if c.alive() {
                    return;
                }
            }
            drop(slots);
            assert!(Instant::now() < until, "helper never became ready");
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    #[cfg(unix)]
    const ECHO: &str = r#"echo 'klepsydra-serve 1'
while IFS=$'\t' read -r id verb a b c d; do printf '%s\t0\tdid %s %s\n' "$id" "$verb" "$a"; done"#;

    #[test]
    fn parse_reads_id_code_and_line() {
        assert_eq!(
            parse("7\t0\tSelected the session's tmux window."),
            Some((
                7,
                Reply {
                    code: 0,
                    line: "Selected the session's tmux window.".into()
                }
            ))
        );
        assert_eq!(
            parse("8\t1\t"),
            Some((
                8,
                Reply {
                    code: 1,
                    line: String::new()
                }
            ))
        );
        assert_eq!(parse("x\t0\tno"), None);
        assert_eq!(parse("9"), None);
        assert_eq!(parse("9\tno\tline"), None);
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

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn first_call_starts_the_helper_and_falls_through() {
        let h = Helpers::default();
        let words = s(&["jump", "/s", "%1", "1", "2"]);
        assert_eq!(
            h.call("d", sh(ECHO), &words, Duration::from_secs(5)),
            Outcome::Unavailable("not ready")
        );
        ready(&h, "d");
        assert_eq!(
            h.call(
                "d",
                || panic!("started twice"),
                &words,
                Duration::from_secs(5)
            ),
            Outcome::Answered(Reply {
                code: 0,
                line: "did jump /s".into()
            })
        );
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn a_word_with_a_tab_is_never_sent() {
        let h = Helpers::default();
        h.ensure("d", sh(ECHO));
        ready(&h, "d");
        assert_eq!(
            h.call(
                "d",
                || unreachable!(),
                &s(&["jump", "a\tb"]),
                Duration::from_secs(5)
            ),
            Outcome::Unavailable("a word cannot be sent")
        );
        assert_eq!(
            h.call(
                "d",
                || unreachable!(),
                &s(&["jump", "a\nb"]),
                Duration::from_secs(5)
            ),
            Outcome::Unavailable("a word cannot be sent")
        );
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn a_helper_with_another_first_line_is_refused() {
        let h = Helpers::default();
        let words = s(&["jump", "/s"]);
        let _ = h.call(
            "d",
            sh("echo 'klepsydra-serve 0'; cat"),
            &words,
            Duration::from_secs(1),
        );
        let until = Instant::now() + Duration::from_secs(10);
        loop {
            if matches!(h.slots.lock().unwrap().get("d"), Some(Slot::Down(_))) {
                break;
            }
            assert!(Instant::now() < until, "a wrong first line was taken");
            std::thread::sleep(Duration::from_millis(20));
        }
        assert_eq!(
            h.call(
                "d",
                || panic!("retried at once"),
                &words,
                Duration::from_secs(1)
            ),
            Outcome::Unavailable("not ready")
        );
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn a_helper_that_never_says_hello_is_ended() {
        let r = spawn(sh("sleep 30")(), Duration::from_millis(300));
        assert_eq!(r.err().as_deref(), Some("was not ready in 0.3 s"));
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn answers_reach_their_own_callers() {
        // The helper answers the second request first.
        let body = r#"echo 'klepsydra-serve 1'
IFS=$'\t' read -r a _; IFS=$'\t' read -r b _
printf '%s\t0\tsecond\n%s\t0\tfirst\n' "$b" "$a"; cat >/dev/null"#;
        let h = Arc::new(Helpers::default());
        h.ensure("d", sh(body));
        ready(&h, "d");
        let first = {
            let h = Arc::clone(&h);
            std::thread::spawn(move || {
                h.call(
                    "d",
                    || unreachable!(),
                    &s(&["jump", "1"]),
                    Duration::from_secs(5),
                )
            })
        };
        std::thread::sleep(Duration::from_millis(200));
        let second = h.call(
            "d",
            || unreachable!(),
            &s(&["jump", "2"]),
            Duration::from_secs(5),
        );
        let line = |o: Outcome| match o {
            Outcome::Answered(r) => r.line,
            other => panic!("{other:?}"),
        };
        assert_eq!(line(first.join().unwrap()), "first");
        assert_eq!(line(second), "second");
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn a_helper_that_ends_mid_call_is_unavailable_and_restarted() {
        let h = Helpers::default();
        h.ensure("d", sh("echo 'klepsydra-serve 1'; read -r _; exit 0"));
        ready(&h, "d");
        assert_eq!(
            h.call(
                "d",
                || unreachable!(),
                &s(&["jump", "1"]),
                Duration::from_secs(5)
            ),
            Outcome::Unavailable("ended")
        );
        // The next call starts a fresh one rather than writing to the dead pipe.
        let until = Instant::now() + Duration::from_secs(5);
        while matches!(h.slots.lock().unwrap().get("d"), Some(Slot::Ready(c)) if c.alive()) {
            assert!(Instant::now() < until);
            std::thread::sleep(Duration::from_millis(20));
        }
        assert_eq!(
            h.call("d", sh(ECHO), &s(&["jump", "1"]), Duration::from_secs(5)),
            Outcome::Unavailable("not ready")
        );
        ready(&h, "d");
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn a_silent_helper_is_ended_after_stuck_after_misses() {
        let h = Helpers::default();
        h.ensure("d", sh("echo 'klepsydra-serve 1'; cat >/dev/null"));
        ready(&h, "d");
        for _ in 0..STUCK_AFTER {
            assert_eq!(
                h.call(
                    "d",
                    || unreachable!(),
                    &s(&["jump", "1"]),
                    Duration::from_millis(100)
                ),
                Outcome::NoAnswer
            );
        }
        assert!(
            !matches!(h.slots.lock().unwrap().get("d"), Some(Slot::Ready(c)) if c.alive()),
            "a helper that never answers is kept"
        );
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn the_launcher_serves_only_jump() {
        let h = Helpers::default();
        h.ensure("d", launcher_serve());
        ready(&h, "d");
        for words in [
            s(&["end", "/s", "%1", "1", "2"]),
            s(&["new", "/tmp"]),
            s(&["jump", "/s", "%1", "1"]),
            s(&["jump", "/s", "%1", "1", "2", "3"]),
        ] {
            assert_eq!(
                h.call("d", || unreachable!(), &words, Duration::from_secs(10)),
                Outcome::Answered(Reply {
                    code: 2,
                    line: "The helper runs only jump SOCKET PANE PID START.".into()
                }),
                "{words:?}"
            );
        }
        // A jump runs the launcher, which checks its words itself.
        assert_eq!(
            h.call(
                "d",
                || unreachable!(),
                &s(&["jump", "rel/sock", "%1", "1", "2"]),
                Duration::from_secs(10)
            ),
            Outcome::Answered(Reply {
                code: 1,
                line: "Not a tmux socket path: rel/sock".into()
            })
        );
    }

    fn said() -> String {
        "timed out".into()
    }

    #[test]
    fn answer_reads_the_launchers_exit_code() {
        let r = |code: i32, line: &str| Reply {
            code,
            line: line.into(),
        };
        assert_eq!(answer(r(0, "Selected."), said), Ok("Selected.".into()));
        assert_eq!(answer(r(124, "x"), said), Err("timed out".into()));
        assert_eq!(answer(r(137, ""), said), Err("timed out".into()));
        assert_eq!(answer(r(1, "No pane."), said), Err("No pane.".into()));
        assert_eq!(
            answer(r(3, ""), said),
            Err("The launcher exited with code 3.".into())
        );
    }

    #[test]
    fn jump_or_goes_the_old_way_when_no_helper_runs() {
        let h = Helpers::default();
        let wait = Duration::from_secs(15);
        let words = ["jump", "/s", "%1", "1", "2"].map(String::from);
        let mut left = None;
        let r = h.jump_or(
            "d",
            || Command::new("klepsydra-no-such-helper"),
            &words,
            (wait, Duration::from_secs(5)),
            said,
            |l| {
                left = Some(l);
                Ok("by wsl.exe".into())
            },
        );
        assert_eq!(r, Ok("by wsl.exe".into()));
        let left = left.expect("the old way was not taken");
        assert!(left > wait - Duration::from_secs(1), "{left:?}");
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn jump_or_takes_the_helpers_answer() {
        let h = Helpers::default();
        h.ensure("d", sh(ECHO));
        ready(&h, "d");
        let r = h.jump_or(
            "d",
            || unreachable!(),
            &s(&["jump", "/s", "%1", "1", "2"]),
            (Duration::from_secs(15), Duration::from_secs(5)),
            said,
            |_| panic!("went the old way although the helper answered"),
        );
        assert_eq!(r, Ok("did jump /s".into()));
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn jump_or_after_a_silent_helper_has_what_is_left_of_the_wait() {
        let h = Helpers::default();
        h.ensure("d", sh("echo 'klepsydra-serve 1'; cat >/dev/null"));
        ready(&h, "d");
        let words = s(&["jump", "/s", "%1", "1", "2"]);
        let mut left = None;
        let started = Instant::now();
        let r = h.jump_or(
            "d",
            || unreachable!(),
            &words,
            (Duration::from_secs(3), Duration::from_millis(300)),
            said,
            |l| {
                left = Some(l);
                Err("WSL did not answer".into())
            },
        );
        assert_eq!(r, Err("WSL did not answer".into()));
        let left = left.expect("the old way was not taken");
        assert!(left <= Duration::from_millis(2700), "{left:?}");
        assert!(left >= Duration::from_secs(2), "{left:?}");
        // The helper's wait never runs past the Jump's own.
        let mut left = None;
        let _ = h.jump_or(
            "d",
            || unreachable!(),
            &words,
            (Duration::from_millis(200), Duration::from_secs(5)),
            said,
            |l| {
                left = Some(l);
                Ok(String::new())
            },
        );
        assert!(started.elapsed() < Duration::from_secs(2));
        assert_eq!(left, Some(Duration::ZERO));
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn an_answer_between_misses_keeps_the_helper() {
        let body = r#"echo 'klepsydra-serve 1'
while IFS=$'\t' read -r id verb a; do [[ $a == yes ]] && printf '%s\t0\tok\n' "$id"; done"#;
        let h = Helpers::default();
        h.ensure("d", sh(body));
        ready(&h, "d");
        for a in ["no", "no", "yes", "no", "no", "yes"] {
            let o = h.call(
                "d",
                || unreachable!(),
                &s(&["jump", a]),
                Duration::from_millis(300),
            );
            let want = if a == "yes" {
                Outcome::Answered(Reply {
                    code: 0,
                    line: "ok".into(),
                })
            } else {
                Outcome::NoAnswer
            };
            assert_eq!(o, want, "after {a}");
        }
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn the_launcher_skips_a_request_without_a_numeric_id() {
        let mut c = launcher_serve()();
        let mut child = c
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        child
            .stdin
            .take()
            .unwrap()
            .write_all(b"x\tjump\trel/sock\t%1\t1\t2\n7\tend\n")
            .unwrap();
        let mut out = String::new();
        child
            .stdout
            .take()
            .unwrap()
            .read_to_string(&mut out)
            .unwrap();
        assert!(child.wait().unwrap().success());
        assert_eq!(
            out,
            "klepsydra-serve 1\n7\t2\tThe helper runs only jump SOCKET PANE PID START.\n"
        );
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
