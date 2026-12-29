//! The one place klepsydra starts a process: wsl.exe, from a click, running
//! ~/.claude/klepsydra-launch.sh to start a session, bring a session's tmux
//! window forward, or end or interrupt it. Each call is logged. A Jump goes
//! through the distro's launcher helper (`crate::helper`), one long-lived
//! wsl.exe running the launcher's `serve`: a new wsl.exe session can hang for
//! 15 s or more under load while one already open keeps answering
//! (microsoft/WSL#40795, #42006).

use std::collections::HashSet;
use std::sync::Mutex;
use std::time::Duration;
use std::time::Instant;

use serde_json::Value;
use tauri::Manager;

use crate::said::Failure;

/// The only program klepsydra starts on Windows.
#[cfg_attr(not(windows), allow(dead_code))]
pub const WSL_EXE: &str = r"C:\Windows\System32\wsl.exe";
/// Before each warning it prints on its own, whatever comes of the call.
pub const HOST_WARNING: &str = "wsl: ";
/// What the code of each failure of its own starts with.
pub const HOST_CODE: &str = "Wsl/";
/// The shell used on Linux to run scripts.
#[cfg_attr(windows, allow(dead_code))]
pub const LINUX_EXE: &str = "/bin/bash";
/// The launcher, relative to the WSL home (`--cd ~`).
const SCRIPT: &str = ".claude/klepsydra-launch.sh";
/// Longest wait for wsl.exe to finish: a cold WSL start alone can take 20 s.
const TIMEOUT: Duration = Duration::from_secs(45);
/// Longest wait for `fleet voices`, whose keryx calls take 240 s together at
/// most. A run past it goes on; the next resume pass applies what it misses.
const VOICES_TIMEOUT: Duration = Duration::from_secs(300);
/// Longest wait for a Jump, whose session already runs in a started WSL: long
/// enough for a refused interop connection to report its own error.
const JUMP_TIMEOUT: Duration = Duration::from_secs(15);
/// Longest wait for the launcher helper to take a Jump (it says so at once)
/// before the Jump starts a wsl.exe of its own. A Jump it took is waited for
/// until `JUMP_TIMEOUT`.
#[cfg_attr(not(windows), allow(dead_code))]
const HELPER_TAKE_WAIT: Duration = Duration::from_secs(2);
/// How long the output is still read once wsl.exe exits; a process it left
/// behind holding the pipe open cannot keep the call running past this.
const DRAIN_GRACE: Duration = Duration::from_secs(2);

/// Set while a New session runs; another meanwhile is refused.
#[derive(Default)]
pub struct InFlight(pub Mutex<bool>);

/// Sessions with a call of one kind running.
#[derive(Default)]
struct Keyed(Mutex<HashSet<String>>);

/// The sessions whose pane has an End or Interrupt running. Those two verbs
/// are per-session: another session, Jump and New session run independently.
#[derive(Default)]
pub struct PaneFlight(Keyed);

/// The sessions with a Jump running. A second Jump of that card is refused;
/// another card, New session, End and Interrupt run independently.
#[derive(Default)]
pub struct JumpFlight(Keyed);

/// The title of the Windows Terminal tab the launcher opens; the script's
/// `TAB_TITLE` is the same text, which a guard test asserts.
pub const FLEET_TAB: &str = "klepsydra sessions";

/// The launcher's tmux socket name; the script's default is the same text,
/// which a guard test asserts.
pub const FLEET_SOCKET: &str = "klepsydra";

/// A session's tmux pane, the Claude process that must still be in it, and the
/// distro they run in (none on native Linux). `start` is `/proc/<pid>/stat` field 22.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Target {
    pub socket: String,
    pub pane: String,
    pub distro: Option<String>,
    pub pid: u32,
    pub start: u64,
}

fn distro_ok(d: &str) -> bool {
    (1..=64).contains(&d.len())
        && d.chars()
            .all(|c| c.is_ascii_alphanumeric() || "._-".contains(c))
}

/// The Linux file `path` of `distro` as this build opens it: on Windows through
/// the distro's file share (learn.microsoft.com/windows/wsl/filesystems), with
/// no process started. None for a distro that cannot be named there.
pub fn opened_at(path: &str, distro: Option<&str>) -> Option<std::path::PathBuf> {
    on_side(path, distro, NATIVE)
}

fn on_side(path: &str, distro: Option<&str>, native: bool) -> Option<std::path::PathBuf> {
    if native {
        return Some(path.into());
    }
    // A name of dots would be a step up in the share's path.
    let distro = distro.filter(|d| distro_ok(d) && !d.starts_with('.'))?;
    let inside = path.replace('/', r"\");
    Some(format!(r"\\wsl.localhost\{distro}{inside}").into())
}

/// Whether this build runs the launcher itself rather than through wsl.exe.
/// The wall gets it with each snapshot (fleet.rs `for_wall`).
pub const NATIVE: bool = cfg!(not(windows));

/// Session `s`'s distro: the inner None on native Linux, which has no
/// WSL_DISTRO_NAME; the outer None through wsl.exe, where a record without one
/// names no session klepsydra can reach. Mirrors the wall's `paneKnown` (end.js).
pub fn session_distro(s: &Value, native: bool) -> Option<Option<String>> {
    let distro = s.get("distro").and_then(Value::as_str).map(String::from);
    (distro.is_some() || native).then_some(distro)
}

/// wsl.exe's `-d DISTRO` for a session's `distro`, the one check every call
/// on a session's behalf makes. Through wsl.exe a plain name is required; on
/// native Linux a record has none, and the words are dropped. None when the
/// distro cannot be used.
fn distro_words(distro: Option<&str>, native: bool) -> Option<Vec<String>> {
    match distro {
        Some(d) if distro_ok(d) => Some(vec!["-d".into(), d.into()]),
        None if native => Some(Vec::new()),
        _ => None,
    }
}

/// The Claude models a new session can start on, as `claude --model` takes them.
const CLAUDE_MODELS: [&str; 3] = ["opus", "sonnet", "fable"];
/// Its effort levels, as `claude --effort` takes them. Settings and
/// the launcher hold the same two lists, which a guard test asserts.
const EFFORTS: [&str; 5] = ["low", "medium", "high", "xhigh", "max"];
/// The launcher's word for no model picked, sent only to hold its place
/// before an effort.
const NO_MODEL: &str = "default";

/// `v` when it is one of `list`, whose own text is what goes on.
fn one_of(list: &[&'static str], v: &str) -> Option<&'static str> {
    list.iter().copied().find(|x| *x == v)
}

/// An agy model id as `agy models` names them: the launcher checks it again
/// before it reaches a shell.
fn model_ok(m: &str) -> bool {
    (1..=64).contains(&m.len())
        && m.starts_with(|c: char| c.is_ascii_lowercase() || c.is_ascii_digit())
        && m.chars()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || ".-".contains(c))
}

fn voice_ok(v: &str) -> bool {
    (1..=128).contains(&v.len())
        && v.chars()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || "+()._".contains(c))
        && v.split('+').all(|part| {
            let name = part.split('(').next().unwrap_or("");
            !name.is_empty()
                && name
                    .chars()
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_')
        })
}

fn dir_ok(d: &str) -> bool {
    (d == "~" || d.starts_with("~/") || d.starts_with('/'))
        && d.len() <= 1024
        && !d.chars().any(char::is_control)
}

fn socket_ok(s: &str) -> bool {
    s.starts_with('/')
        && s.len() <= 256
        && s.chars()
            .all(|c| c.is_ascii_alphanumeric() || "._/-".contains(c))
}

fn pane_ok(p: &str) -> bool {
    (2..=10).contains(&p.len()) && p.starts_with('%') && p[1..].chars().all(|c| c.is_ascii_digit())
}

/// wsl.exe's arguments to start a session in `dir`.
pub fn new_args(dir: &str, distro: Option<&str>) -> Result<Vec<String>, String> {
    if !dir_ok(dir) {
        return Err(format!("launch_dir must start with ~ or /: {dir}"));
    }
    let mut a: Vec<String> = Vec::new();
    if let Some(d) = distro {
        if !distro_ok(d) {
            return Err(format!("launch_distro is not a distro name: {d}"));
        }
        a.extend(["-d".into(), d.into()]);
    }
    a.extend(["--cd", "~", "-e", "bash", "-l", SCRIPT, "new", dir].map(String::from));
    Ok(a)
}

/// wsl.exe's arguments to make keryx follow the Voices mode just saved: the
/// launcher runs the installed `fleet voices`, which reads prefs.json.
pub fn voices_args() -> Vec<String> {
    ["--cd", "~", "-e", "bash", "-l", SCRIPT, "voices"]
        .map(String::from)
        .to_vec()
}

/// One `fleet voices` at a time: it reads the mode saved when it runs, so
/// changes made while one runs (a held arrow key on Settings' Voices row)
/// fold into one more run.
static VOICES_RUN: klepsydra_fleet::coalesce::Coalesce = klepsydra_fleet::coalesce::Coalesce::new();

/// Make keryx follow the saved Voices mode now, off the caller's thread, logged
/// like every call. The resume service applies a changed mode as well.
pub fn apply_voices() {
    if !VOICES_RUN.ask() {
        return;
    }
    let args = voices_args();
    tauri::async_runtime::spawn_blocking(move || {
        VOICES_RUN.serve("voices", || {
            let _ = logged(
                Call::new("klepsydra.voices_apply.finished", "voices"),
                || run(&args, VOICES_TIMEOUT, timed_out),
            );
        });
    });
}

/// Wait until keryx has been set to each mode saved so far, or that failed
/// (blocking; each run ends within [`VOICES_TIMEOUT`]).
pub fn voices_settled() {
    while !VOICES_RUN.settled() {
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// How long Ignite the forge waits for `fleet recover`'s plan: a cold WSL
/// start, then a dry run that reads every session file.
const RECOVER_TIMEOUT: Duration = Duration::from_secs(120);

fn recover_timed_out() -> String {
    format!(
        "{WHO} did not answer within {} seconds, so fleet recover did not start. Run it in a terminal to see why.",
        RECOVER_TIMEOUT.as_secs()
    )
}

/// Ignite the forge: the launcher answers with `fleet recover`'s plan and
/// starts it in the launch's distro, gated with + New session.
#[tauri::command]
pub async fn recover_fleet(app: tauri::AppHandle) -> Result<String, String> {
    let args = list_args(crate::read_prefs(&app).as_ref(), "recover");
    tauri::async_runtime::spawn_blocking(move || {
        gated(&app.state::<InFlight>(), || {
            logged(Call::new("klepsydra.recover.finished", "recover"), || {
                run(&args, RECOVER_TIMEOUT, recover_timed_out)
            })
        })
    })
    .await
    .map_err(|e| format!("Could not run fleet recover: {e}"))?
}

/// What the launcher does to a session's tmux pane.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PaneVerb {
    Jump,
    End,
    Interrupt,
    Wrapup,
}

impl PaneVerb {
    fn word(self) -> &'static str {
        match self {
            PaneVerb::Jump => "jump",
            PaneVerb::End => "end",
            PaneVerb::Interrupt => "interrupt",
            PaneVerb::Wrapup => "wrapup",
        }
    }

    fn call(self) -> Call<'static> {
        let event = match self {
            PaneVerb::Jump => "klepsydra.jump.finished",
            PaneVerb::End => "klepsydra.end.finished",
            PaneVerb::Interrupt => "klepsydra.interrupt.finished",
            PaneVerb::Wrapup => "klepsydra.wrapup.finished",
        };
        Call::new(event, self.word())
    }
}

/// wsl.exe's arguments to do `verb` to `t`'s tmux pane. Only Jump reaches a
/// tmux started by hand; klepsydra types into its own server's panes alone.
pub fn pane_args(t: &Target, verb: PaneVerb) -> Result<Vec<String>, String> {
    if !(socket_ok(&t.socket) && pane_ok(&t.pane) && t.pid != 0) {
        return Err("This session's tmux pane cannot be named safely.".into());
    }
    let (pid, start) = (t.pid.to_string(), t.start.to_string());
    let words = [verb.word(), &t.socket, &t.pane, &pid, &start];
    let Some(args) = launcher_call(t.distro.as_deref(), &words) else {
        return Err("This session's tmux pane cannot be named safely.".into());
    };
    if verb != PaneVerb::Jump && !is_fleet(t) {
        return Err(NOT_FLEET.into());
    }
    Ok(args)
}

/// wsl.exe's arguments to run the launcher with `words` in `distro`, from
/// the home folder: a pane verb's call, or the Jump helper's `serve`.
fn launcher_call(distro: Option<&str>, words: &[&str]) -> Option<Vec<String>> {
    let mut args = distro_words(distro, NATIVE)?;
    args.extend(["--cd", "~", "-e", "bash", SCRIPT].map(String::from));
    args.extend(words.iter().map(|w| w.to_string()));
    Some(args)
}

/// Why End and Interrupt refuse a session outside the launcher's tmux; the
/// launcher says the same.
const NOT_FLEET: &str =
    "That session is not in klepsydra's tmux, so klepsydra will not type into it.";

/// Whether `t` runs on the launcher's own tmux server, the only one whose tab
/// carries `FLEET_TAB`.
pub fn is_fleet(t: &Target) -> bool {
    t.socket.rsplit('/').next() == Some(FLEET_SOCKET)
}

/// Session `id`'s tmux pane, Claude process and distro from a published snapshot.
pub fn target(snapshot: &Value, id: &str) -> Option<Target> {
    target_on(snapshot, id, NATIVE)
}

/// `target` for this build; through wsl.exe a session without its distro is
/// found by its tab instead.
fn target_on(snapshot: &Value, id: &str, native: bool) -> Option<Target> {
    let s = klepsydra_fleet::lookup::session(snapshot, id)?;
    let tmux = s.get("tmux")?;
    let claude = s.get("claude")?;
    let distro = session_distro(s, native)?;
    Some(Target {
        socket: tmux.get("socket")?.as_str()?.into(),
        pane: tmux.get("pane")?.as_str()?.into(),
        distro,
        pid: u32::try_from(claude.get("pid")?.as_u64()?).ok()?,
        start: claude.get("start")?.as_u64()?,
    })
}

/// Reopens the gate when dropped, even while unwinding.
struct Reopen<'a>(&'a InFlight);

impl Drop for Reopen<'_> {
    fn drop(&mut self) {
        let mut busy = self.0 .0.lock().unwrap_or_else(|e| e.into_inner());
        *busy = false;
    }
}

/// Run `f` unless another call is running.
pub fn gated<T>(flight: &InFlight, f: impl FnOnce() -> Result<T, String>) -> Result<T, String> {
    {
        let mut busy = flight.0.lock().unwrap_or_else(|e| e.into_inner());
        if *busy {
            return Err("A launch is already running.".into());
        }
        *busy = true;
    }
    let _reopen = Reopen(flight);
    f()
}

/// Frees session `id` in a `Keyed` when dropped, even while unwinding.
struct Release<'a>(&'a Keyed, String);

impl Drop for Release<'_> {
    fn drop(&mut self) {
        let mut busy = self.0 .0.lock().unwrap_or_else(|e| e.into_inner());
        busy.remove(&self.1);
    }
}

/// Run `f` unless `flight` already has a call of session `id` running.
fn keyed<T>(
    flight: &Keyed,
    id: &str,
    busy_said: &str,
    f: impl FnOnce() -> Result<T, String>,
) -> Result<T, String> {
    {
        let mut busy = flight.0.lock().unwrap_or_else(|e| e.into_inner());
        if !busy.insert(id.to_owned()) {
            return Err(busy_said.into());
        }
    }
    let _release = Release(flight, id.to_owned());
    f()
}

/// Run `f` unless an End or Interrupt of session `id` is already running.
pub fn pane_gated<T>(
    flight: &PaneFlight,
    id: &str,
    f: impl FnOnce() -> Result<T, String>,
) -> Result<T, String> {
    keyed(&flight.0, id, PANE_BUSY, f)
}

/// Run `f` unless a Jump of session `id` is already running.
pub fn jump_gated<T>(
    flight: &JumpFlight,
    id: &str,
    f: impl FnOnce() -> Result<T, String>,
) -> Result<T, String> {
    keyed(&flight.0, id, JUMP_BUSY, f)
}

const PANE_BUSY: &str = "That session is already being ended or interrupted.";
pub const JUMP_BUSY: &str = "That session is already being brought forward.";

/// wsl.exe writes its own messages as UTF-16LE and the Linux side's as UTF-8.
fn decode(b: &[u8]) -> String {
    let utf16 =
        b.len() >= 2 && b.len().is_multiple_of(2) && b.iter().skip(1).step_by(2).all(|&x| x == 0);
    if utf16 {
        let units: Vec<u16> = b
            .as_chunks::<2>()
            .0
            .iter()
            .map(|&c| u16::from_le_bytes(c))
            .collect();
        String::from_utf16_lossy(&units)
    } else {
        String::from_utf8_lossy(b).into_owned()
    }
}

const KEEP: usize = 64 * 1024;

/// A stream being read on its own thread.
struct Drain {
    kept: std::sync::Arc<Mutex<Vec<u8>>>,
    done: std::sync::mpsc::Receiver<()>,
}

impl Drain {
    /// What was read, once the stream ends or at `deadline`, whichever is
    /// first; a stream still open then is left to its thread.
    fn wait(self, deadline: Instant) -> Vec<u8> {
        let _ = self
            .done
            .recv_timeout(deadline.saturating_duration_since(Instant::now()));
        let kept = self.kept.lock().unwrap_or_else(|e| e.into_inner());
        kept.clone()
    }
}

/// Read `r` to its end on a thread, keeping the last `KEEP` bytes, so a full
/// pipe never stalls the child.
fn drain<R: std::io::Read + Send + 'static>(mut r: R) -> Drain {
    let kept = std::sync::Arc::new(Mutex::new(Vec::new()));
    let (tx, done) = std::sync::mpsc::channel();
    let shared = std::sync::Arc::clone(&kept);
    std::thread::spawn(move || {
        let mut chunk = [0u8; 4096];
        while let Ok(n) = r.read(&mut chunk) {
            if n == 0 {
                break;
            }
            let mut kept = shared.lock().unwrap_or_else(|e| e.into_inner());
            kept.extend_from_slice(&chunk[..n]);
            if kept.len() > KEEP {
                let extra = kept.len() - KEEP;
                kept.drain(..extra);
            }
        }
        let _ = tx.send(());
    });
    Drain { kept, done }
}

fn timed_out() -> String {
    format!(
        "{WHO} did not answer within {} seconds. The session may still be starting; check the terminal before clicking again.",
        TIMEOUT.as_secs()
    )
}

fn jump_timed_out() -> String {
    format!(
        "{WHO} did not answer within {} seconds. The window may still come forward; if it does not, try again.",
        JUMP_TIMEOUT.as_secs()
    )
}

fn pane_timed_out() -> String {
    format!(
        "{WHO} did not answer within {} seconds; the session may not have ended. Check its terminal.",
        TIMEOUT.as_secs()
    )
}

fn wrapup_timed_out() -> String {
    format!(
        "{WHO} did not answer within {} seconds; the session may not have been asked. Check its terminal.",
        TIMEOUT.as_secs()
    )
}

fn signin_timed_out() -> String {
    format!(
        "{WHO} did not answer within {} seconds. Try again.",
        TIMEOUT.as_secs()
    )
}

/// What a call goes through, as its lines name it: on native Linux there is no
/// WSL between the app and the launcher.
const WHO: &str = if NATIVE { "The launcher" } else { "WSL" };
const WHO_SHORT: &str = if NATIVE { "launcher" } else { "wsl" };

/// The log's line for one call: its verb, how long it took and its outcome.
fn call_line(verb: &str, took: Duration, failed: Option<&Failure>) -> String {
    let secs = took.as_secs_f64();
    match failed {
        None => format!("{WHO_SHORT} {verb}: ok in {secs:.2} s"),
        Some(f) => format!("{WHO_SHORT} {verb}: failed in {secs:.2} s: {}", f.card),
    }
}

/// One call as the log names it.
#[derive(Clone, Copy)]
struct Call<'a> {
    /// The event of its one line, written when it ends.
    event: &'static str,
    /// The words of its message.
    verb: &'a str,
    /// The session it is for, and the tool a sign-in is of.
    session: Option<&'a str>,
    tool: Option<&'a str>,
}

impl<'a> Call<'a> {
    fn new(event: &'static str, verb: &'a str) -> Self {
        Self {
            event,
            verb,
            session: None,
            tool: None,
        }
    }

    fn of(self, session: &'a str) -> Self {
        Self {
            session: Some(session),
            ..self
        }
    }

    /// Log how it went. Info when it worked; warn when nothing answered in
    /// time, since the call may still land; error when it failed.
    fn log(&self, took: Duration, failed: Option<&Failure>) {
        use klepsydra_fleet::logfmt::{event, ms, Kv};
        let level = match failed {
            None => log::Level::Info,
            Some(f) if f.late => log::Level::Warn,
            Some(_) => log::Level::Error,
        };
        let outcome = if failed.is_none() {
            "success"
        } else {
            "failure"
        };
        let mut kv: Vec<(&str, Kv)> = vec![
            ("outcome", outcome.into()),
            ("duration_ms", ms(took).into()),
        ];
        kv.extend(self.session.map(|id| ("session_id", id.into())));
        kv.extend(self.tool.map(|t| ("tool", t.into())));
        if let Some(f) = failed {
            kv.extend(f.exit_code.map(|c| ("exit_code", c.into())));
            kv.extend(f.error_code.as_deref().map(|c| ("error_code", c.into())));
            kv.push(("reason", if f.late { "timeout" } else { "error" }.into()));
            kv.push(("error", f.card.as_str().into()));
        }
        event(
            level,
            module_path!(),
            self.event,
            &kv,
            format_args!("{}", call_line(self.verb, took, failed)),
        );
    }
}

/// Run `f`, the call `call`, and log it. The card's line is what its caller gets.
fn logged<T>(call: Call, f: impl FnOnce() -> Result<T, Failure>) -> Result<T, String> {
    let started = Instant::now();
    let r = f();
    call.log(started.elapsed(), r.as_ref().err());
    r.map_err(|f| f.card)
}

/// wsl.exe with `args`, without a window: every call klepsydra makes.
#[cfg(windows)]
fn wsl_command(args: &[String]) -> std::process::Command {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let mut c = std::process::Command::new(WSL_EXE);
    c.args(args)
        .env("WSL_UTF8", "1")
        .creation_flags(CREATE_NO_WINDOW);
    c
}

#[cfg(windows)]
fn run(args: &[String], wait: Duration, timed_out: fn() -> String) -> Result<String, Failure> {
    use std::process::Stdio;
    let child = wsl_command(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Could not start {WSL_EXE}: {e}"))?;
    wait_child(child, "wsl.exe", wait, timed_out)
}

/// Wait for `child`, started with piped output, at most `wait`; its last
/// stdout line, or why it failed (`said::card_line`).
fn wait_child(
    mut child: std::process::Child,
    name: &str,
    wait: Duration,
    timed_out: fn() -> String,
) -> Result<String, Failure> {
    let out = drain(
        child
            .stdout
            .take()
            .ok_or_else(|| format!("{name} gave no stdout."))?,
    );
    let err = drain(
        child
            .stderr
            .take()
            .ok_or_else(|| format!("{name} gave no stderr."))?,
    );
    let deadline = Instant::now() + wait;
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status,
            Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(50)),
            Ok(None) => {
                let _ = child.kill();
                return Err(Failure::late(timed_out()));
            }
            Err(e) => return Err(e.to_string().into()),
        }
    };
    let until = Instant::now() + DRAIN_GRACE;
    let (stdout_raw, stderr_raw) = (decode(&out.wait(until)), decode(&err.wait(until)));
    crate::said::card_line(status.code(), &stdout_raw, &stderr_raw, || {
        format!("{name} exited with {status}.")
    })
}

/// The launcher's path on Linux: `$HOME/.claude/klepsydra-launch.sh`. An unset,
/// empty or relative HOME is refused, so the script is never looked up from
/// the working directory.
#[cfg(any(not(windows), test))]
fn linux_script(home: Option<&str>) -> Result<String, String> {
    match home {
        Some(h) if h.starts_with('/') => Ok(format!("{}/{SCRIPT}", h.trim_end_matches('/'))),
        _ => Err("HOME is not set to a folder, so the launcher cannot be found.".into()),
    }
}

/// bash's arguments on Linux for a launcher call given as wsl.exe's: the
/// words after the script are the launcher's own (`new DIR`, `jump ...`), and
/// `-l` stays where wsl.exe's `bash -l` had it.
#[cfg(any(not(windows), test))]
fn linux_argv(home: Option<&str>, args: &[String]) -> Result<Vec<String>, String> {
    let script = linux_script(home)?;
    let at = script_at(args)?;
    let mut argv: Vec<String> = Vec::new();
    if at > 0 && args[at - 1] == "-l" {
        argv.push("-l".into());
    }
    argv.push(script);
    argv.extend(args[at + 1..].iter().cloned());
    Ok(argv)
}

/// Where the launcher's path stands in a launcher call given as wsl.exe's
/// arguments; the words after it are the launcher's own.
fn script_at(args: &[String]) -> Result<usize, String> {
    args.iter()
        .position(|a| a == SCRIPT)
        .ok_or_else(|| "That is not a launcher call.".into())
}

/// bash's arguments on Linux to hand `target` (a folder or a GitHub URL) to
/// the desktop through the launcher's `folder` or `github` verb.
#[cfg(any(not(windows), test))]
fn linux_open_argv(home: Option<&str>, verb: &str, target: &str) -> Result<Vec<String>, String> {
    Ok(vec![linux_script(home)?, verb.into(), target.into()])
}

/// bash with `argv`: every call on native Linux.
#[cfg(not(windows))]
fn linux_command(argv: &[String]) -> std::process::Command {
    let mut c = std::process::Command::new(LINUX_EXE);
    c.args(argv);
    c
}

#[cfg(not(windows))]
fn run_linux(
    argv: &[String],
    wait: Duration,
    timed_out: fn() -> String,
) -> Result<String, Failure> {
    use std::process::Stdio;
    let child = linux_command(argv)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Could not start {LINUX_EXE}: {e}"))?;
    wait_child(child, "The launcher", wait, timed_out)
}

#[cfg(not(windows))]
fn run(args: &[String], wait: Duration, timed_out: fn() -> String) -> Result<String, Failure> {
    let argv = linux_argv(std::env::var("HOME").ok().as_deref(), args)?;
    run_linux(&argv, wait, timed_out)
}

/// Show `target` on the desktop: a folder (`verb` "folder") or a GitHub page
/// ("github"). `wsl` is the same call as wsl.exe's arguments, which end in
/// explorer.exe; that exits 1 even when it opened the target.
fn run_open(
    verb: &str,
    target: &str,
    wsl: &[String],
    wait: Duration,
    timed_out: fn() -> String,
) -> Result<String, Failure> {
    #[cfg(windows)]
    {
        let _ = (verb, target);
        explorer_opened(run(wsl, wait, timed_out))
    }
    #[cfg(not(windows))]
    {
        let _ = wsl;
        let argv = linux_open_argv(std::env::var("HOME").ok().as_deref(), verb, target)?;
        run_linux(&argv, wait, timed_out)
    }
}

/// Bring session `id`'s tmux window, `t`, to the front of its tmux session.
pub fn tmux_jump(app: &tauri::AppHandle, id: &str, t: &Target) -> Result<String, String> {
    let args = pane_args(t, PaneVerb::Jump)?;
    jump_with(&app.state::<JumpFlight>(), id, |wait, said| {
        logged(PaneVerb::Jump.call().of(id), || {
            jump_through_helper(app, t, &args, wait, said)
        })
    })
}

/// A Jump through `t`'s distro's launcher helper, or a wsl.exe of its
/// own when the helper is not running or does not take it.
#[cfg(windows)]
fn jump_through_helper(
    app: &tauri::AppHandle,
    t: &Target,
    args: &[String],
    wait: Duration,
    said: fn() -> String,
) -> Result<String, Failure> {
    let Some(distro) = t.distro.clone().filter(|d| distro_ok(d)) else {
        return run(args, wait, said);
    };
    let words = &args[script_at(args)? + 1..];
    let helpers = app.state::<crate::helper::Helpers>();
    let start = {
        let distro = distro.clone();
        move || {
            let args = launcher_call(Some(&distro), &["serve"])
                .ok_or("its distro cannot be named safely")?;
            started(wsl_command(&args), true)
        }
    };
    helpers.jump_or(
        &distro,
        start,
        words,
        (wait, HELPER_TAKE_WAIT),
        said,
        |left| run(args, left, said),
    )
}

/// On native Linux the launcher runs directly, which starts no WSL session.
#[cfg(not(windows))]
fn jump_through_helper(
    _app: &tauri::AppHandle,
    _t: &Target,
    args: &[String],
    wait: Duration,
    said: fn() -> String,
) -> Result<String, Failure> {
    run(args, wait, said)
}

/// The log's line for what a launcher that goes on answering said on stderr.
fn stderr_note(line: &str, quote: bool) -> String {
    if quote {
        format!("the launcher said: {}", crate::said::error_line(line))
    } else {
        "the launcher said something on stderr, kept out of this log".into()
    }
}

/// `cmd` started as a launcher that goes on answering (the Jump helper, a
/// sign-in), its pipes handed over. `quote` puts what it says on stderr in the
/// log; without it the log has only that it said something.
fn started(mut cmd: std::process::Command, quote: bool) -> Result<crate::helper::Started, String> {
    use std::io::BufRead;
    use std::process::Stdio;
    let mut child = cmd
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("could not start: {e}"))?;
    let (Some(input), Some(output), Some(err)) =
        (child.stdin.take(), child.stdout.take(), child.stderr.take())
    else {
        let _ = child.kill();
        std::thread::spawn(move || child.wait());
        return Err("gave no pipes".into());
    };
    // What the helper says on stderr (a launcher too old to serve, a WSL
    // error) goes to the log, a few lines of it.
    std::thread::spawn(move || {
        let mut err = std::io::BufReader::new(err);
        let most = if quote { 20 } else { 1 };
        for line in (&mut err).lines().map_while(Result::ok).take(most) {
            log::warn!(event = "klepsydra.launcher.stderr"; "{}", stderr_note(&line, quote));
        }
        // The rest is read and dropped: a closed pipe would end the helper.
        let _ = std::io::copy(&mut err, &mut std::io::sink());
    });
    let mut child = Some(child);
    Ok(crate::helper::Started {
        input: Box::new(input),
        output: Box::new(output),
        // Killed at once and reaped on a thread of its own, so a wsl.exe slow
        // to exit holds up no Jump and no snapshot.
        stop: Box::new(move || {
            if let Some(mut c) = child.take() {
                let _ = c.kill();
                std::thread::spawn(move || c.wait());
            }
        }),
    })
}

/// The distros the sessions in `snapshot` with a tmux pane run in: a helper
/// runs only for these.
#[cfg_attr(not(windows), allow(dead_code))]
fn helper_distros(snapshot: &Value) -> std::collections::BTreeSet<String> {
    snapshot
        .get("sessions")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter(|s| s.get("tmux").is_some_and(|t| !t.is_null()))
        .filter_map(|s| s.get("distro").and_then(Value::as_str))
        .filter(|d| distro_ok(d))
        .map(String::from)
        .collect()
}

/// End the launcher helper of every distro no session with a tmux pane in
/// `snapshot` runs in: a helper keeps its distro running, so it lives
/// only while the fleet there does. A Jump starts one; a snapshot never does.
#[cfg(windows)]
pub fn keep_helpers(app: &tauri::AppHandle, snapshot: &Value) {
    app.state::<crate::helper::Helpers>()
        .retain(&helper_distros(snapshot));
}

/// A Jump of session `id`: `call` runs under that card's gate alone, given
/// the Jump's wait and its timeout line.
fn jump_with<T>(
    jumps: &JumpFlight,
    id: &str,
    call: impl FnOnce(Duration, fn() -> String) -> Result<T, String>,
) -> Result<T, String> {
    jump_gated(jumps, id, || call(JUMP_TIMEOUT, jump_timed_out))
}

/// Do `verb` to session `id`'s pane, as the latest snapshot names it.
async fn to_pane(app: tauri::AppHandle, id: String, verb: PaneVerb) -> Result<String, String> {
    let target = app
        .state::<crate::fleet::Fleet>()
        .with_latest(|v| target(v, &id))
        .flatten()
        .ok_or("This session has no tmux pane klepsydra knows, so it can only be stopped from its own terminal.")?;
    let args = pane_args(&target, verb)?;
    tauri::async_runtime::spawn_blocking(move || {
        pane_gated(&app.state::<PaneFlight>(), &id, || {
            logged(verb.call().of(&id), || run(&args, TIMEOUT, pane_timed_out))
        })
    })
    .await
    .map_err(|e| format!("Could not reach the session: {e}"))?
}

/// wsl.exe's arguments to show folder `dir` of `distro` in the file manager:
/// Explorer, started from WSL there (interop) through env, which finds it on
/// the login PATH (wsl.exe -e looks only on its relay's, without /mnt/c) and
/// fails (125) on a folder that is gone, where --cd would fall back to /.
/// Only the folder, one argument, comes from the session's record.
pub fn folder_args(dir: &str, distro: Option<&str>) -> Result<Vec<String>, String> {
    let Some(mut args) = distro_words(distro, NATIVE).filter(|_| crate::folder::plain_dir(dir))
    else {
        return Err("This session's folder cannot be named safely.".into());
    };
    args.extend(["--cd", "/", "-e", "env", "-C", dir, "explorer.exe", "."].map(String::from));
    Ok(args)
}

/// explorer.exe exits 1 even when it opened the folder: that status, with
/// nothing on stderr, is its success.
#[cfg_attr(not(windows), allow(dead_code))]
fn explorer_opened(said: Result<String, Failure>) -> Result<String, Failure> {
    match said {
        Err(f) if f.card == "wsl.exe exited with exit code: 1." => Ok(String::new()),
        other => other,
    }
}

const FOLDER_OPENED: &str = "klepsydra.open_folder.finished";
const NO_FOLDER: &str = "klepsydra does not know this session's folder.";
const NO_PAGE: &str = "klepsydra does not know this session's GitHub page.";

/// Session `id`'s folder in `snapshot` and the arguments that open it, as
/// this build reaches it.
fn folder_request(snapshot: &Value, id: &str) -> Result<(String, Vec<String>), String> {
    let (dir, distro) = crate::folder::folder_of(snapshot, id, NATIVE).ok_or(NO_FOLDER)?;
    let args = folder_args(&dir, distro.as_deref())?;
    Ok((dir, args))
}

/// Session `id`'s GitHub page in `snapshot`, or with `branch` its branch's,
/// and the arguments that open it, as this build reaches it.
fn github_request(
    snapshot: &Value,
    id: &str,
    branch: bool,
) -> Result<(String, Vec<String>), String> {
    let (url, distro) = crate::folder::github_of(snapshot, id, branch, NATIVE).ok_or(NO_PAGE)?;
    let args = github_args(&url, distro.as_deref())?;
    Ok((url, args))
}

/// Show session `id`'s work folder in the file manager.
#[tauri::command]
pub async fn open_folder(app: tauri::AppHandle, id: String) -> Result<(), String> {
    let (dir, args) = app
        .state::<crate::fleet::Fleet>()
        .with_latest(|v| folder_request(v, &id))
        .unwrap_or_else(|| Err(NO_FOLDER.into()))?;
    tauri::async_runtime::spawn_blocking(move || {
        logged(Call::new(FOLDER_OPENED, "open folder").of(&id), || {
            run_open("folder", &dir, &args, JUMP_TIMEOUT, jump_timed_out)
        })
    })
    .await
    .map_err(|e| format!("Could not open the folder: {e}"))?
    .map(drop)
}

/// wsl.exe's arguments that hand GitHub page `url` to Windows, whose
/// explorer.exe opens a URL in the default browser. Only an https
/// github.com address of plain and percent-encoded characters is passed.
pub fn github_args(url: &str, distro: Option<&str>) -> Result<Vec<String>, String> {
    let plain = url.len() <= 600
        && url.strip_prefix("https://github.com/").is_some_and(|rest| {
            !rest.is_empty()
                && rest
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"-._~%/!*'()".contains(&b))
        });
    let Some(mut args) = distro_words(distro, NATIVE).filter(|_| plain) else {
        return Err("This session's GitHub page cannot be named safely.".into());
    };
    args.extend(["--cd", "/", "-e", "env", "explorer.exe", url].map(String::from));
    Ok(args)
}

/// Open session `id`'s GitHub page, or with `branch` its branch's page, in
/// the default browser: the wall's webview opens no new window.
#[tauri::command]
pub async fn open_github(app: tauri::AppHandle, id: String, branch: bool) -> Result<(), String> {
    let (url, args) = app
        .state::<crate::fleet::Fleet>()
        .with_latest(|v| github_request(v, &id, branch))
        .unwrap_or_else(|| Err(NO_PAGE.into()))?;
    tauri::async_runtime::spawn_blocking(move || {
        logged(
            Call::new("klepsydra.open_github.finished", "open github").of(&id),
            || run_open("github", &url, &args, JUMP_TIMEOUT, jump_timed_out),
        )
    })
    .await
    .map_err(|e| format!("Could not open GitHub: {e}"))?
    .map(drop)
}

/// Open `target`, an address or a folder the app itself names, through
/// Windows' shell, as a double click would.
#[cfg(windows)]
fn shell_open(target: &str) -> Result<(), String> {
    use windows::core::{w, HSTRING};
    use windows::Win32::System::Com::{COINIT_APARTMENTTHREADED, COINIT_DISABLE_OLE1DDE};
    use windows::Win32::UI::Shell::{
        ShellExecuteExW, SEE_MASK_FLAG_NO_UI, SEE_MASK_NOASYNC, SHELLEXECUTEINFOW,
    };
    use windows::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;
    // ShellExecuteEx's remarks: some shell extensions need a single-threaded apartment.
    let _com = crate::jump::Com::enter(COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
    let file = HSTRING::from(target);
    // NOASYNC: COM is left as soon as this returns, so the launch finishes first.
    let mut info = SHELLEXECUTEINFOW {
        cbSize: std::mem::size_of::<SHELLEXECUTEINFOW>() as u32,
        fMask: SEE_MASK_NOASYNC | SEE_MASK_FLAG_NO_UI,
        lpVerb: w!("open"),
        lpFile: windows::core::PCWSTR(file.as_ptr()),
        nShow: SW_SHOWNORMAL.0,
        ..Default::default()
    };
    // SAFETY: `info` and the strings it points at outlive the call.
    unsafe { ShellExecuteExW(&mut info) }.map_err(|e| e.message())
}

/// Open the app's own folder `dir` in the system's file manager.
pub fn open_dir(dir: &std::path::Path) -> Result<(), String> {
    let dir = dir.to_str().ok_or("its path is not plain text")?;
    #[cfg(windows)]
    {
        shell_open(dir)
    }
    #[cfg(not(windows))]
    {
        logged(Call::new(FOLDER_OPENED, "open folder"), || {
            run_open("folder", dir, &[], JUMP_TIMEOUT, jump_timed_out)
        })
        .map(drop)
    }
}

/// Open `url`, an https link already checked by `needs::link_in`, in the
/// default browser: on Windows through the shell's URL association (an
/// in-process call, as the jump's UI Automation is); on Linux through the
/// launcher's `link`.
pub fn open_link(url: &str) -> Result<(), String> {
    if !klepsydra_fleet::needs::safe_url(url) {
        return Err("Only an https link is opened.".into());
    }
    #[cfg(windows)]
    {
        shell_open(url).map_err(|e| format!("Windows could not open the link: {e}"))
    }
    #[cfg(not(windows))]
    {
        logged(
            Call::new("klepsydra.open_link.finished", "open link"),
            || run_open("link", url, &[], JUMP_TIMEOUT, jump_timed_out),
        )
        .map(drop)
    }
}

/// End session `id` as if /exit were typed in its terminal. The wall asks
/// first and waits out its undo window before calling this; the card then
/// reads ended.
#[tauri::command]
pub async fn end_session(app: tauri::AppHandle, id: String) -> Result<(), String> {
    to_pane(app, id, PaneVerb::End).await.map(drop)
}

/// The card's line when Wrap up finds an End or Interrupt of that session running.
const WRAPUP_BUSY: &str =
    "klepsydra is already sending that session something; ask it by hand: type /klepsydra-wrapup in its terminal.";

/// Start a wrap-up of the sessions `ids` the wall's confirm listed: each is
/// asked to checkpoint and report, idle ones in klepsydra's tmux at once (all
/// marked asked first, then typed into together), the rest by the Stop hook.
/// A session not listed is never asked.
#[tauri::command]
pub async fn start_wrapup(
    app: tauri::AppHandle,
    ids: Vec<String>,
) -> Result<Vec<klepsydra_fleet::wrapup::Asked>, String> {
    use klepsydra_fleet::wrapup::{self, Failed};
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    let snapshot = app
        .state::<crate::fleet::Fleet>()
        .with_latest(Value::clone)
        .ok_or("The fleet has not been read yet.")?;
    let now_ms = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_millis();
    let sessions = snapshot["sessions"].as_array().cloned().unwrap_or_default();
    let on_wall = |id: &String| {
        sessions
            .iter()
            .any(|s| s["session_id"].as_str() == Some(id))
    };
    let listed: Vec<String> = ids.into_iter().filter(on_wall).collect();
    if listed.is_empty() {
        return Err("None of those sessions is on the wall any more.".into());
    }
    let r = wrapup::start(&dir, i64::try_from(now_ms).unwrap_or(i64::MAX), &listed)
        .map_err(|e| format!("Could not start the wrap-up: {e}"))?;
    // As the wall judges it: a fleet pane with a known Claude process.
    let targets: std::collections::HashMap<String, Target> = r
        .ids
        .iter()
        .filter_map(|id| Some((id.clone(), target(&snapshot, id)?)))
        .filter(|(_, t)| is_fleet(t) && t.pid > 0)
        .collect();
    // Routed from the session files as they read now; each is read again just before typing.
    let plan = wrapup::plan(&dir, &r.ids, |id| targets.contains_key(id), r.at);
    tauri::async_runtime::spawn_blocking(move || {
        wrapup::ask(&dir, &r, &plan, r.at, |id| {
            let failed = |error: String| Failed {
                // A timeout may have typed it: keep the mark, so the Stop hook does not ask twice.
                maybe_typed: error == wrapup_timed_out(),
                error,
            };
            let args = targets
                .get(id)
                .ok_or_else(|| "This session has no tmux pane klepsydra knows.".to_owned())
                .and_then(|t| pane_args(t, PaneVerb::Wrapup))
                .map_err(failed)?;
            pane_gated(&app.state::<PaneFlight>(), id, || {
                logged(PaneVerb::Wrapup.call().of(id), || {
                    run(&args, TIMEOUT, wrapup_timed_out)
                })
            })
            .map(|_| ())
            .map_err(|e| {
                failed(if e == PANE_BUSY {
                    WRAPUP_BUSY.into()
                } else {
                    e
                })
            })
        })
    })
    .await
    .map_err(|e| format!("Could not ask the sessions: {e}"))
}

/// Stop asking sessions to wrap up; answers so far stay on the wall.
#[tauri::command]
pub fn cancel_wrapup(app: tauri::AppHandle) -> Result<(), String> {
    let dir = crate::klepsydra_dir(&app).ok_or("klepsydra has no data folder.")?;
    klepsydra_fleet::wrapup::cancel(&dir, klepsydra_fleet::watch::unix_now())
        .map_err(|e| format!("Could not stop the wrap-up: {e}"))
}

/// Interrupt session `id`'s turn, as if Esc were pressed in its terminal.
#[tauri::command]
pub async fn interrupt_session(app: tauri::AppHandle, id: String) -> Result<String, String> {
    to_pane(app, id, PaneVerb::Interrupt).await
}

type Prefs = serde_json::Map<String, Value>;

/// The `launch_dir` pref, `~` when unset.
fn launch_dir(prefs: &Prefs) -> &str {
    prefs
        .get("launch_dir")
        .and_then(Value::as_str)
        .unwrap_or("~")
}

/// The folder a launch starts in and wsl.exe's arguments for it: one check
/// for the empty state's label and the launch.
fn launch_plan(prefs: &Prefs) -> Result<(&str, Vec<String>), String> {
    let dir = launch_dir(prefs);
    let distro = prefs.get("launch_distro").and_then(Value::as_str);
    Ok((dir, new_args(dir, distro)?))
}

/// The folder a launch would start in, when prefs.json can be read and the
/// launch would run.
#[cfg(test)]
fn launch_dir_of(prefs: Option<&Prefs>) -> Option<String> {
    launch_plan(prefs?).ok().map(|(dir, _)| dir.to_owned())
}

/// What + New session starts: Claude on an account (on a model and an effort,
/// or its own defaults), agy on a model, whose id names its effort, or Copilot
/// (on a model, or auto).
#[derive(Clone, Debug, PartialEq)]
pub enum Engine {
    Claude {
        account: String,
        model: Option<&'static str>,
        effort: Option<&'static str>,
    },
    Agy(String),
    Copilot(Option<String>),
}

/// A Claude account id as the statusLine hook files it, or an engine's pref id
/// part: letters, digits and dashes, a letter or digit first.
fn account_ok(a: &str) -> bool {
    (1..=64).contains(&a.len())
        && a.starts_with(|c: char| c.is_ascii_alphanumeric())
        && a.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
}

impl Engine {
    /// The wall's id for it, as prefs.json keeps the default and the last used:
    /// `claude:ACCOUNT`, `agy` or `copilot`.
    pub fn pref_id(&self) -> String {
        match self {
            Engine::Claude { account, .. } => format!("claude:{account}"),
            Engine::Agy(_) => "agy".into(),
            Engine::Copilot(_) => "copilot".into(),
        }
    }

    /// The launcher's arguments after `new DIR`.
    fn args(&self) -> Vec<String> {
        match self {
            Engine::Claude {
                account,
                model,
                effort,
            } => {
                let mut a = vec!["claude".to_owned(), account.clone()];
                a.extend(model.or(effort.map(|_| NO_MODEL)).map(String::from));
                a.extend(effort.map(String::from));
                a
            }
            Engine::Agy(m) => vec!["agy".into(), m.clone()],
            Engine::Copilot(m) => {
                let mut a = vec!["copilot".to_owned()];
                a.extend(m.clone());
                a
            }
        }
    }

    /// The model and effort it starts on, as prefs.json keeps them.
    fn choice(&self) -> Option<Value> {
        match self {
            Engine::Claude { model, effort, .. } => choice(*model, *effort),
            Engine::Agy(m) => choice(Some(m), None),
            Engine::Copilot(m) => choice(m.as_deref(), None),
        }
    }
}

/// A model and effort as prefs.json keeps them; None for an engine's own defaults.
fn choice(model: Option<&str>, effort: Option<&str>) -> Option<Value> {
    let kept: Prefs = [("model", model), ("effort", effort)]
        .into_iter()
        .filter_map(|(k, v)| Some((k.to_owned(), Value::from(v?))))
        .collect();
    (!kept.is_empty()).then_some(Value::Object(kept))
}

/// What prefs.json keeps under `CHOICES` once the engine `id` has `choice`,
/// none for its own defaults: the other engines' stay as they were.
fn with_choice(saved: Option<&Value>, id: &str, choice: Option<Value>) -> Value {
    let mut all = saved
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();
    match choice {
        Some(choice) => all.insert(id.to_owned(), choice),
        None => all.remove(id),
    };
    Value::Object(all)
}

/// The choice Settings asks to keep for the engine `id`, checked as a launch
/// checks it; None with neither a model nor an effort.
fn choice_asked(
    id: &str,
    model: Option<&str>,
    effort: Option<&str>,
) -> Result<Option<Value>, String> {
    if !pref_id_ok(id) {
        return Err(format!("That is not an engine: {id}"));
    }
    if model.is_none() && effort.is_none() {
        return Ok(None);
    }
    let (engine, account) = match id.split_once(':') {
        Some((engine, account)) => (engine, Some(account)),
        None => (id, None),
    };
    Ok(engine_of(Some(engine), None, account, model, effort)?.and_then(|e| e.choice()))
}

/// The saved choices the wall may start on: by engine id, each word one a
/// launch would take. Anything else in the file is passed over.
fn choices_of(saved: Option<&Value>) -> Value {
    let kept = saved
        .and_then(Value::as_object)
        .into_iter()
        .flatten()
        .filter(|(id, _)| pref_id_ok(id))
        .filter_map(|(id, c)| {
            let word = |k: &str| c.get(k).and_then(Value::as_str);
            let claude = id.starts_with("claude:");
            let model = word("model").filter(|m| match claude {
                true => one_of(&CLAUDE_MODELS, m).is_some(),
                false => model_ok(m),
            });
            let effort = word("effort").filter(|e| claude && one_of(&EFFORTS, e).is_some());
            Some((id.clone(), choice(model, effort)?))
        });
    Value::Object(kept.collect())
}

/// Whether `id` names an engine as the wall saves it.
pub fn pref_id_ok(id: &str) -> bool {
    matches!(id, "agy" | "copilot") || id.strip_prefix("claude:").is_some_and(account_ok)
}

/// The engine a launch names, checked: `engine` with its `account`, `model` and
/// `effort` (Claude's alone: agy's model id names its level, and Copilot's Auto
/// ignores one), or the older call's `agy_model` alone; `None` is plain `claude` on the
/// server's account.
fn engine_of(
    engine: Option<&str>,
    agy_model: Option<&str>,
    account: Option<&str>,
    model: Option<&str>,
    effort: Option<&str>,
) -> Result<Option<Engine>, String> {
    let checked = |m: &str, what: &str| {
        if model_ok(m) {
            Ok(m.to_owned())
        } else {
            Err(format!("That is not {what}: {m}"))
        }
    };
    let Some(name) = engine.or(agy_model.map(|_| "agy")) else {
        return Ok(None);
    };
    if agy_model.is_some() && name != "agy" {
        return Err(format!("An agy model does not start {name}."));
    }
    if effort.is_some() && name != "claude" {
        return Err(format!("klepsydra sends no effort to {name}."));
    }
    match name {
        "agy" => {
            let m = agy_model.or(model).ok_or("Antigravity needs a model.")?;
            Ok(Some(Engine::Agy(checked(m, "an agy model id")?)))
        }
        "claude" => {
            let a = account.ok_or("Claude needs an account.")?;
            if !account_ok(a) {
                return Err(format!("That is not a Claude account id: {a}"));
            }
            Ok(Some(Engine::Claude {
                account: a.to_owned(),
                model: model
                    .map(|m| {
                        one_of(&CLAUDE_MODELS, m)
                            .ok_or_else(|| format!("That is not a Claude model: {m}"))
                    })
                    .transpose()?,
                effort: effort
                    .map(|e| {
                        one_of(&EFFORTS, e)
                            .ok_or_else(|| format!("That is not an effort level: {e}"))
                    })
                    .transpose()?,
            }))
        }
        "copilot" => Ok(Some(Engine::Copilot(
            model
                .map(|m| checked(m, "a Copilot model id"))
                .transpose()?,
        ))),
        e => Err(format!("klepsydra does not start {e}.")),
    }
}

/// wsl.exe's arguments for a launch: `claude`, or `engine`, with
/// `keryx_voice` session-named voice.
fn session_args(
    prefs: &Prefs,
    engine: Option<&Engine>,
    keryx_voice: Option<&str>,
) -> Result<Vec<String>, String> {
    let (_, mut args) = launch_plan(prefs)?;
    if let Some(v) = keryx_voice {
        if !voice_ok(v) {
            return Err(format!("That is not a keryx voice id: {v}"));
        }
        if let Some(pos) = args.iter().position(|x| x == "-e") {
            args.splice(pos + 1..pos + 1, ["env".into(), format!("KERYX_VOICE={v}")]);
        }
    }
    if let Some(e) = engine {
        args.extend(e.args());
    }
    Ok(args)
}

/// "in 2 h 14 min" / "in 9 min" until `at`, from `now` (unix seconds).
fn wait_words(at: i64, now: i64) -> String {
    let mins = (at - now + 59) / 60;
    if mins >= 60 {
        format!("in {} h {} min", mins / 60, mins % 60)
    } else {
        format!("in {} min", mins.max(1))
    }
}

/// The refusal for a Claude account whose newest reading is spent, so a list
/// drawn before it ran out starts nothing.
fn refuse_spent(readings: &[Value], engine: Option<&Engine>, now: i64) -> Result<(), String> {
    if let Some(Engine::Claude { account, .. }) = engine {
        if let Some(at) = klepsydra_fleet::usage::spent_until(readings, account, now) {
            return Err(format!(
                "Not started: that Claude account is out of its limit; it comes back {}.",
                wait_words(at, now)
            ));
        }
    }
    Ok(())
}

/// The refusal for an agy model that agy, asked in this run, did not list:
/// its CLI would start another model in its place.
fn refuse_unlisted(listed: Option<&[AgyModel]>, engine: Option<&Engine>) -> Result<(), String> {
    match (listed, engine) {
        (Some(all), Some(Engine::Agy(m))) if !all.iter().any(|x| x.id == *m) => Err(format!(
            "Not started: Antigravity does not list the model {m}."
        )),
        _ => Ok(()),
    }
}

/// The launch's error for the wall: a launcher from before Effort answers a
/// launch that names one with its usage.
fn launch_failed(mut f: Failure) -> Failure {
    if f.card.starts_with("usage: klepsydra-launch.sh") {
        f.card = "Not started: the launcher is older than this app. Run: fleet install".into();
    }
    f
}

/// prefs.json's key for the model and effort each engine starts on, as Settings set them.
pub const CHOICES: &str = "new_session_choices";
/// prefs.json's key for the engine + New session last started.
pub const LAST_ENGINE: &str = "new_session_last";
/// prefs.json's key for the engine the user set to come first in New session's list.
pub const DEFAULT_ENGINE: &str = "new_session_default";

/// Start `claude`, or `engine` (Claude on `account`, `model` and `effort`, agy
/// on `model` or the older `agy_model`, Copilot on `model`), in the
/// `launch_dir` pref as a window of the fleet session. A launch the wall names
/// its engine for is remembered as the last used.
#[tauri::command]
pub async fn launch_session(
    app: tauri::AppHandle,
    agy_model: Option<String>,
    keryx_voice: Option<String>,
    engine: Option<String>,
    account: Option<String>,
    model: Option<String>,
    effort: Option<String>,
) -> Result<String, String> {
    let prefs = crate::read_prefs(&app)
        .ok_or("prefs.json could not be read, so the launch folder is unknown.")?;
    let engine = engine_of(
        engine.as_deref(),
        agy_model.as_deref(),
        account.as_deref(),
        model.as_deref(),
        effort.as_deref(),
    )?;
    refuse_unlisted(kept_models(&app).as_deref(), engine.as_ref())?;
    let args = session_args(&prefs, engine.as_ref(), keryx_voice.as_deref())?;
    if matches!(engine, Some(Engine::Claude { .. })) {
        let readings = klepsydra_fleet::usage::read(crate::usage_dirs(&app));
        refuse_spent(
            &readings,
            engine.as_ref(),
            klepsydra_fleet::watch::unix_now(),
        )?;
    }
    let started = tauri::async_runtime::spawn_blocking({
        let app = app.clone();
        move || {
            gated(&app.state::<InFlight>(), || {
                logged(Call::new("klepsydra.launch.finished", "launch"), || {
                    run(&args, TIMEOUT, timed_out).map_err(launch_failed)
                })
            })
        }
    })
    .await
    .map_err(|e| format!("Could not run the launch: {e}"))??;
    if let Some(e) = &engine {
        crate::write_pref(&app, LAST_ENGINE, Value::String(e.pref_id()));
    }
    Ok(started)
}

/// + New session's saved choices: the user's default and the engine last
/// started from the wall, each an engine id or null, and the model and effort
/// Settings keeps for each engine.
#[tauri::command]
pub fn new_session_prefs(app: tauri::AppHandle) -> Value {
    let prefs = crate::read_prefs(&app).unwrap_or_default();
    let id = |k: &str| {
        prefs
            .get(k)
            .and_then(Value::as_str)
            .filter(|id| pref_id_ok(id))
            .map(|id| Value::String(id.to_owned()))
            .unwrap_or(Value::Null)
    };
    serde_json::json!({
        "default": id(DEFAULT_ENGINE),
        "last": id(LAST_ENGINE),
        "choices": choices_of(prefs.get(CHOICES)),
    })
}

/// Ok when prefs.json took the write, else the words the wall shows.
fn saved_or_say(saved: bool) -> Result<(), String> {
    if saved {
        Ok(())
    } else {
        Err("prefs.json could not be saved, so the choice is not kept.".to_string())
    }
}

/// Save the `model` and `effort` that sessions of the engine `id` start on,
/// for its row in Settings; with neither, it starts on its own defaults.
#[tauri::command]
pub fn set_new_session_choice(
    app: tauri::AppHandle,
    id: String,
    model: Option<String>,
    effort: Option<String>,
) -> Result<(), String> {
    let choice = choice_asked(&id, model.as_deref(), effort.as_deref())?;
    saved_or_say(crate::change_pref(&app, CHOICES, |now| {
        with_choice(now, &id, choice)
    }))
}

/// Save `id` as + New session's default, or with none go back to the last used.
#[tauri::command]
pub fn set_new_session_default(app: tauri::AppHandle, id: Option<String>) -> Result<(), String> {
    match id {
        Some(id) if !pref_id_ok(&id) => Err(format!("That is not an engine: {id}")),
        Some(id) => saved_or_say(crate::write_pref(&app, DEFAULT_ENGINE, Value::String(id))),
        None => saved_or_say(crate::write_pref(&app, DEFAULT_ENGINE, Value::Null)),
    }
}

/// The folder new sessions start in, as prefs.json has it.
#[tauri::command]
pub fn get_launch_folder(app: tauri::AppHandle) -> Result<String, String> {
    let prefs = crate::read_prefs(&app).ok_or("prefs.json could not be read.")?;
    Ok(launch_dir(&prefs).to_owned())
}

/// Settings' "New sessions start in": save `folder` when a launch would take
/// it, and return the folder now saved. Nothing typed is the home folder.
#[tauri::command]
pub fn set_launch_folder(app: tauri::AppHandle, folder: String) -> Result<String, String> {
    let dir = launch_folder(&folder)?;
    if !crate::write_pref(&app, "launch_dir", Value::from(dir)) {
        return Err("prefs.json could not be saved.".to_string());
    }
    Ok(dir.to_owned())
}

/// `typed` as a launch folder, by the check the launch itself makes.
fn launch_folder(typed: &str) -> Result<&str, String> {
    match typed.trim() {
        "" => Ok("~"),
        dir if dir_ok(dir) => Ok(dir),
        dir => Err(format!("A folder starts with ~ or /, not {dir:?}.")),
    }
}

/// Which engines can start here: the Claude accounts with a login in a
/// config folder, and whether agy and Copilot are on PATH.
#[derive(Clone, serde::Serialize, serde::Deserialize, PartialEq, Debug, Default)]
pub struct Engines {
    pub claude: Vec<String>,
    pub agy: bool,
    pub copilot: bool,
}

fn parse_engines(line: &str) -> Result<Engines, String> {
    let mut e: Engines = serde_json::from_str(line)
        .map_err(|e| format!("The launcher's engine list could not be read: {e}"))?;
    e.claude.retain(|a| account_ok(a));
    Ok(e)
}

/// wsl.exe's arguments for one of the launcher's own lists, in the launch's distro.
fn list_args(prefs: Option<&Prefs>, what: &str) -> Vec<String> {
    let mut a: Vec<String> = Vec::new();
    if let Some(d) = prefs
        .and_then(|p| p.get("launch_distro"))
        .and_then(Value::as_str)
        .filter(|d| distro_ok(d))
    {
        a.extend(["-d".into(), d.into()]);
    }
    a.extend(["--cd", "~", "-e", "bash", "-l", SCRIPT, what].map(String::from));
    a
}

/// wsl.exe's arguments for the launcher's sign-in verb `verb`: `on` is the row's
/// key, and the account to sign out.
fn signin_args(prefs: Option<&Prefs>, verb: &str, on: &[&str]) -> Vec<String> {
    let mut args = list_args(prefs, verb);
    args.extend(on.iter().map(|s| s.to_string()));
    args
}

/// The log's word for a sign-in verb's answer: how it went, never what was
/// said, as a tool's own words may name a person.
fn signin_word(r: &Result<String, Failure>) -> Result<(), Failure> {
    match r {
        Ok(_) => Ok(()),
        Err(f) if f.late => Err(f.clone()),
        Err(f) => Err(Failure {
            card: "the page has the reason".into(),
            exit_code: f.exit_code,
            ..Failure::default()
        }),
    }
}

/// One sign-in verb run to its end: its last line. The log names the verb and
/// the tool; what was said, and the account in `on`, go only to the caller.
pub fn signin_call(app: &tauri::AppHandle, verb: &str, on: &[&str]) -> Result<String, String> {
    let args = signin_args(crate::read_prefs(app).as_ref(), verb, on);
    let tool = on.first().and_then(|k| klepsydra_fleet::signin::tool_of(k));
    let name = [Some(verb), tool]
        .into_iter()
        .flatten()
        .collect::<Vec<_>>()
        .join(" ");
    let mut said = Err(Failure::default());
    let call = Call {
        tool,
        ..Call::new("klepsydra.signin_call.finished", &name)
    };
    let _ = logged(call, || {
        said = run(&args, TIMEOUT, signin_timed_out);
        signin_word(&said)
    });
    said.map_err(|f| f.card)
}

/// Row `key`'s login, started: it says a line at a time, and ends when its input closes.
pub fn signin_started(app: &tauri::AppHandle, key: &str) -> Result<crate::helper::Started, String> {
    let args = signin_args(crate::read_prefs(app).as_ref(), "signin", &[key]);
    #[cfg(windows)]
    let cmd = wsl_command(&args);
    #[cfg(not(windows))]
    let cmd = linux_command(&linux_argv(std::env::var("HOME").ok().as_deref(), &args)?);
    signin_process(cmd)
}

/// A sign-in's launcher, started: what it says on stderr may name a person, so the log quotes none of it.
fn signin_process(cmd: std::process::Command) -> Result<crate::helper::Started, String> {
    started(cmd, false)
}

/// The launcher in this checkout signing GitHub in with the `gh` in `home`, started as the app does.
#[cfg(all(test, unix))]
pub fn signin_of(home: &std::path::Path) -> crate::helper::Started {
    let launcher = concat!(env!("CARGO_MANIFEST_DIR"), "/../hooks/klepsydra-launch.sh");
    let mut cmd = linux_command(&[launcher, "signin", "gh"].map(String::from));
    cmd.env("HOME", home).env("KLEPSYDRA_GH", home.join("gh"));
    signin_process(cmd).unwrap()
}

/// Which engines can start here, asked each time (an engine installed or
/// signed in since shows at once); the wall asks on load and when a sign-in changes.
#[tauri::command]
pub async fn engines_status(app: tauri::AppHandle) -> Result<Engines, String> {
    let args = list_args(crate::read_prefs(&app).as_ref(), "engines");
    tauri::async_runtime::spawn_blocking(move || {
        logged(Call::new("klepsydra.engines.finished", "engines"), || {
            run(&args, TIMEOUT, timed_out).and_then(|l| Ok(parse_engines(&l)?))
        })
    })
    .await
    .map_err(|e| format!("Could not ask which engines are here: {e}"))?
}

/// agy's models, asked of the launcher once and kept for the app's run: the
/// Settings offers them for a new session.
#[derive(Default)]
pub struct AgyModels(Mutex<Option<Vec<AgyModel>>>);

#[derive(Clone, serde::Serialize, serde::Deserialize, PartialEq, Debug)]
pub struct AgyModel {
    pub id: String,
    pub label: String,
    /// Its quota group as agy's /quota names it (`gemini`, `3p`), which says
    /// which usage windows bind it; none when agy did not say.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub group: Option<String>,
}

/// The models in the launcher's one line of JSON, the ones that are ids.
fn parse_models(line: &str) -> Result<Vec<AgyModel>, String> {
    let all: Vec<AgyModel> =
        serde_json::from_str(line).map_err(|e| format!("agy's models could not be read: {e}"))?;
    let ok: Vec<AgyModel> = all.into_iter().filter(|m| model_ok(&m.id)).collect();
    if ok.is_empty() {
        return Err("agy listed no models.".into());
    }
    Ok(ok)
}

/// wsl.exe's arguments to list agy's models, in the launch's distro.
fn models_args(prefs: Option<&Prefs>) -> Vec<String> {
    list_args(prefs, "models")
}

/// agy's models as it listed them in this run, when it has.
fn kept_models(app: &tauri::AppHandle) -> Option<Vec<AgyModel>> {
    app.state::<AgyModels>().0.lock().ok()?.clone()
}

/// agy's models (a failure is not kept, so the next ask tries again).
#[tauri::command]
pub async fn agy_models(app: tauri::AppHandle) -> Result<Vec<AgyModel>, String> {
    if let Some(kept) = kept_models(&app) {
        return Ok(kept);
    }
    let args = models_args(crate::read_prefs(&app).as_ref());
    let got = tauri::async_runtime::spawn_blocking(move || {
        logged(
            Call::new("klepsydra.agy_models.finished", "agy models"),
            || run(&args, TIMEOUT, timed_out).and_then(|l| Ok(parse_models(&l)?)),
        )
    })
    .await
    .map_err(|e| format!("Could not ask agy for its models: {e}"))??;
    if let Ok(mut k) = app.state::<AgyModels>().0.lock() {
        *k = Some(got.clone());
    }
    Ok(got)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::said::{card_line, error_line, last_line};

    #[test]
    fn a_linux_file_is_opened_through_its_distros_share_from_windows() {
        let p = "/home/a/.claude/projects/x/y.jsonl";
        let from = |d, native| on_side(p, d, native).map(|p| p.to_string_lossy().into_owned());
        assert_eq!(from(None, true).as_deref(), Some(p));
        assert_eq!(
            from(Some("Ubuntu-24.04"), false).as_deref(),
            Some(r"\\wsl.localhost\Ubuntu-24.04\home\a\.claude\projects\x\y.jsonl")
        );
        for distro in [None, Some(""), Some(".."), Some(r"a\b"), Some("a/b")] {
            assert_eq!(from(distro, false), None, "{distro:?}");
        }
    }

    #[test]
    fn a_default_prefs_json_refused_is_an_error_the_wall_shows() {
        assert_eq!(saved_or_say(true), Ok(()));
        let err = saved_or_say(false).unwrap_err();
        assert!(err.contains("could not be saved"), "{err}");
    }
    use serde_json::json;
    use std::time::Instant;

    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    #[test]
    fn linux_runs_the_launcher_by_the_home_path_with_its_own_words() {
        let home = Some("/home/aj");
        let new = new_args("~/my repos;x", Some("Ubuntu")).unwrap();
        assert_eq!(
            linux_argv(home, &new).unwrap(),
            s(&[
                "-l",
                "/home/aj/.claude/klepsydra-launch.sh",
                "new",
                "~/my repos;x"
            ])
        );
        assert_eq!(
            linux_argv(home, &voices_args()).unwrap(),
            s(&["-l", "/home/aj/.claude/klepsydra-launch.sh", "voices"])
        );
        let ok = Target {
            distro: Some("Ubuntu".into()),
            socket: "/tmp/tmux-1001/klepsydra".into(),
            pane: "%3".into(),
            pid: 42,
            start: 7,
        };
        assert_eq!(
            linux_argv(home, &pane_args(&ok, PaneVerb::Jump).unwrap()).unwrap(),
            s(&[
                "/home/aj/.claude/klepsydra-launch.sh",
                "jump",
                "/tmp/tmux-1001/klepsydra",
                "%3",
                "42",
                "7"
            ])
        );
        assert_eq!(
            linux_argv(Some("/home/aj/"), &models_args(None)).unwrap(),
            s(&["-l", "/home/aj/.claude/klepsydra-launch.sh", "models"])
        );
    }

    #[test]
    fn linux_refuses_a_home_it_cannot_trust_and_a_call_that_is_not_the_launcher() {
        let args = voices_args();
        for home in [None, Some(""), Some("."), Some("home/aj")] {
            assert!(linux_argv(home, &args).is_err(), "{home:?}");
            assert!(linux_open_argv(home, "folder", "/x").is_err(), "{home:?}");
        }
        assert!(linux_argv(Some("/home/aj"), &s(&["-e", "explorer.exe", "."])).is_err());
    }

    #[test]
    fn linux_hands_a_folder_or_a_page_to_the_launcher_as_one_argument() {
        assert_eq!(
            linux_open_argv(Some("/home/aj"), "folder", "/home/aj/my repos").unwrap(),
            s(&[
                "/home/aj/.claude/klepsydra-launch.sh",
                "folder",
                "/home/aj/my repos"
            ])
        );
        assert_eq!(
            linux_open_argv(Some("/home/aj"), "github", "https://github.com/a/b").unwrap(),
            s(&[
                "/home/aj/.claude/klepsydra-launch.sh",
                "github",
                "https://github.com/a/b"
            ])
        );
    }

    /// The Linux spawn itself (wait_child under /bin/bash): its last stdout
    /// line on success, its stderr on failure, the timeout line past `wait`.
    #[cfg(unix)]
    #[test]
    fn linux_run_reports_the_launchers_line_its_failure_and_a_timeout() {
        let dir = std::env::temp_dir().join(format!("klepsydra-run-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let script = dir.join("l.sh");
        let body = "case $1 in ok) echo noise; echo fine;; bad) echo why >&2; exit 1;; slow) sleep 5;; esac\n";
        std::fs::write(&script, body).unwrap();
        let go = |word: &str, wait: u64| {
            let argv = [script.display().to_string(), word.to_string()];
            run_linux(&argv, Duration::from_secs(wait), timed_out)
                .map_err(|f| (f.card, f.exit_code, f.late))
        };
        assert_eq!(go("ok", 5), Ok("fine".to_string()));
        assert_eq!(go("bad", 5), Err(("why".to_string(), Some(1), false)));
        assert_eq!(go("slow", 1), Err((timed_out(), None, true)));
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn new_args_pass_the_folder_as_one_argument() {
        let a = new_args("~/my repos;x", None).unwrap();
        assert_eq!(
            a,
            [
                "--cd",
                "~",
                "-e",
                "bash",
                "-l",
                SCRIPT,
                "new",
                "~/my repos;x"
            ]
        );
        let a = new_args("/home/aj", Some("Ubuntu")).unwrap();
        assert_eq!(&a[..2], ["-d", "Ubuntu"]);
    }

    #[test]
    fn a_folder_typed_in_settings_is_one_a_launch_takes() {
        assert_eq!(launch_folder(" ~/my repos ").as_deref(), Ok("~/my repos"));
        assert_eq!(launch_folder("/home/aj").as_deref(), Ok("/home/aj"));
        assert_eq!(launch_folder("  ").as_deref(), Ok("~"));
        for bad in ["repos", "C:\\repos", "~/a\nb", "-e"] {
            assert!(launch_folder(bad).is_err(), "{bad:?}");
            assert!(new_args(bad, None).is_err(), "the launch agrees on {bad:?}");
        }
    }

    #[test]
    fn a_launch_starts_in_the_folder_prefs_name() {
        let prefs = |v: Value| v.as_object().cloned().unwrap();
        assert_eq!(launch_dir_of(None), None, "prefs.json unreadable");
        assert_eq!(launch_dir_of(Some(&prefs(json!({})))).as_deref(), Some("~"));
        let set = prefs(json!({"launch_dir": "/home/aj/ajsoftworks"}));
        assert_eq!(
            launch_dir_of(Some(&set)).as_deref(),
            Some("/home/aj/ajsoftworks")
        );
        assert_eq!(
            launch_dir(&set),
            "/home/aj/ajsoftworks",
            "the launch reads the same key"
        );
        for bad in [json!("relative/dir"), json!("")] {
            assert_eq!(
                launch_dir_of(Some(&prefs(json!({"launch_dir": bad})))),
                None
            );
        }
        // Not a string: the launch falls back to ~.
        assert_eq!(
            launch_dir_of(Some(&prefs(json!({"launch_dir": 3})))).as_deref(),
            Some("~")
        );
    }

    #[test]
    fn a_launch_folder_counts_only_when_the_launch_would_run() {
        let prefs = |v: Value| v.as_object().cloned().unwrap();
        let bad = prefs(json!({"launch_dir": "/home/aj", "launch_distro": "Ubuntu 24.04"}));
        assert_eq!(
            launch_dir_of(Some(&bad)),
            None,
            "a distro wsl.exe would refuse"
        );
        let good = prefs(json!({"launch_dir": "/home/aj", "launch_distro": "Ubuntu-24.04"}));
        assert_eq!(launch_dir_of(Some(&good)).as_deref(), Some("/home/aj"));
    }

    #[test]
    fn an_agy_launch_names_its_model_and_refuses_one_that_is_no_id() {
        let prefs = json!({"launch_dir": "/home/aj"})
            .as_object()
            .cloned()
            .unwrap();
        let agy = engine_of(None, Some("gemini-3.8-flash-high"), None, None, None).unwrap();
        let a = session_args(&prefs, agy.as_ref(), None).unwrap();
        assert_eq!(
            &a[a.len() - 4..],
            ["new", "/home/aj", "agy", "gemini-3.8-flash-high"]
        );
        assert_eq!(
            session_args(&prefs, None, None)
                .unwrap()
                .last()
                .map(String::as_str),
            Some("/home/aj")
        );
        for bad in ["", "Gemini", "x;rm", "-x", "a b", &"a".repeat(65)] {
            assert!(
                engine_of(None, Some(bad), None, None, None).is_err(),
                "{bad:?}"
            );
        }
    }

    #[test]
    fn a_launch_with_a_voice_sets_keryx_voice_and_refuses_a_bad_voice_id() {
        let prefs = json!({"launch_dir": "/home/aj"})
            .as_object()
            .cloned()
            .unwrap();
        let a = session_args(&prefs, None, Some("am_michael")).unwrap();
        let pos = a.iter().position(|x| x == "-e").unwrap();
        assert_eq!(
            &a[pos..pos + 5],
            ["-e", "env", "KERYX_VOICE=am_michael", "bash", "-l"]
        );
        let blend = session_args(&prefs, None, Some("af_bella(0.7)+af_heart(0.3)")).unwrap();
        let bpos = blend.iter().position(|x| x == "-e").unwrap();
        assert_eq!(
            &blend[bpos..bpos + 3],
            ["-e", "env", "KERYX_VOICE=af_bella(0.7)+af_heart(0.3)"]
        );
        for bad in ["", "Michael", "am_michael;rm", "x\n", &"a".repeat(129)] {
            assert!(session_args(&prefs, None, Some(bad)).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn agys_models_keep_only_ids_and_an_empty_list_is_an_error() {
        let got = parse_models(r#"[{"id":"gemini-3.8-flash-high","label":"Gemini 3.8 Flash (High)"},{"id":"bad;id","label":"x"}]"#).unwrap();
        assert_eq!(
            got,
            [AgyModel {
                id: "gemini-3.8-flash-high".into(),
                label: "Gemini 3.8 Flash (High)".into(),
                group: None,
            }]
        );
        assert!(parse_models("[]").is_err());
        assert!(parse_models("not json").is_err());
        assert_eq!(models_args(None).last().map(String::as_str), Some("models"));
    }

    #[test]
    fn agy_models_parses_real_fleet_models_longer_than_200_chars() {
        let json = r#"[{"id":"gemini-3.8-flash-high","label":"Gemini 3.8 Flash (High)"},{"id":"gemini-3.8-flash-medium","label":"Gemini 3.8 Flash (Medium)"},{"id":"gemini-3.8-flash-low","label":"Gemini 3.8 Flash (Low)"},{"id":"claude-sonnet-4-6","label":"Claude Sonnet 4.6 (Thinking)"},{"id":"claude-opus-4-6-thinking","label":"Claude Opus 4.6 (Thinking)"},{"id":"gpt-oss-120b-medium","label":"GPT-OSS 120B (Medium)"}]"#;
        assert!(json.len() > 200);
        let got = parse_models(&last_line(json)).unwrap();
        assert_eq!(got.len(), 6);
        assert_eq!(got[0].id, "gemini-3.8-flash-high");
        assert_eq!(got[5].id, "gpt-oss-120b-medium");
    }

    #[test]
    fn agys_models_keep_their_quota_group() {
        let got = parse_models(r#"[{"id":"claude-sonnet-4-6","label":"Claude Sonnet 4.6 (Thinking)","group":"3p","spent":"2026-11-19T13:24:14Z"}]"#).unwrap();
        assert_eq!(got[0].group.as_deref(), Some("3p"));
        let back = serde_json::to_value(&got).unwrap();
        assert_eq!(
            back[0].get("spent"),
            None,
            "a spent time is not kept: the readings say it"
        );
    }

    #[test]
    fn each_engine_reaches_the_launcher_as_its_own_arguments() {
        let prefs = json!({"launch_dir": "/home/aj"})
            .as_object()
            .cloned()
            .unwrap();
        let tail = |e: Option<Engine>| {
            let a = session_args(&prefs, e.as_ref(), None).unwrap();
            let at = a.iter().position(|x| x == "new").unwrap();
            a[at + 2..].to_vec()
        };
        let acct = "96130a18-106b-49a2-9b8e-a0b4d52aa214";
        assert_eq!(
            tail(engine_of(Some("claude"), None, Some(acct), Some("opus"), None).unwrap()),
            ["claude", acct, "opus"]
        );
        assert_eq!(
            tail(engine_of(Some("claude"), None, Some(acct), None, None).unwrap()),
            ["claude", acct]
        );
        assert_eq!(
            tail(engine_of(Some("copilot"), None, None, None, None).unwrap()),
            ["copilot"]
        );
        assert_eq!(
            tail(engine_of(Some("copilot"), None, None, Some("gpt-5.6-sol"), None).unwrap()),
            ["copilot", "gpt-5.6-sol"]
        );
        assert_eq!(
            tail(engine_of(Some("agy"), None, None, Some("gemini-3.8-flash-low"), None).unwrap()),
            ["agy", "gemini-3.8-flash-low"]
        );
        assert!(
            tail(engine_of(None, None, None, None, None).unwrap()).is_empty(),
            "plain claude, as before"
        );
        for (engine, agy, account, model) in [
            (Some("claude"), None, None, None),
            (Some("claude"), None, Some("../x"), None),
            (Some("claude"), None, Some("-a"), None),
            (Some("claude"), None, Some(acct), Some("opus;id")),
            (Some("copilot"), None, None, Some("A B")),
            (Some("agy"), None, None, None),
            (Some("codex"), None, None, None),
            (
                Some("claude"),
                Some("gemini-3.8-flash-low"),
                Some(acct),
                None,
            ),
        ] {
            assert!(
                engine_of(engine, agy, account, model, None).is_err(),
                "{engine:?} {agy:?} {account:?} {model:?}"
            );
        }
    }

    const ACCT: &str = "96130a18-106b-49a2-9b8e-a0b4d52aa214";
    fn claude(model: Option<&str>, effort: Option<&str>) -> Result<Option<Engine>, String> {
        engine_of(Some("claude"), None, Some(ACCT), model, effort)
    }

    #[test]
    fn claudes_model_and_effort_reach_the_launcher_from_their_fixed_lists() {
        let args = |m, e| claude(m, e).unwrap().unwrap().args();
        assert_eq!(
            args(Some("opus"), Some("xhigh")),
            ["claude", ACCT, "opus", "xhigh"]
        );
        assert_eq!(
            args(None, Some("max")),
            ["claude", ACCT, "default", "max"],
            "an effort without a model"
        );
        assert_eq!(args(Some("fable"), None), ["claude", ACCT, "fable"]);
        assert_eq!(
            args(None, None),
            ["claude", ACCT],
            "nothing picked: as before"
        );
        for e in EFFORTS {
            assert_eq!(args(None, Some(e)).last().map(String::as_str), Some(e));
        }
        for bad in [
            "",
            "High",
            "ultracode",
            "none",
            "auto",
            "-high",
            "--effort",
            "high;id",
            "$(id)",
            "high low",
            "high\n",
            "\u{ff48}igh",
        ] {
            assert!(claude(None, Some(bad)).is_err(), "effort {bad:?}");
            assert!(claude(Some(bad), None).is_err(), "model {bad:?}");
        }
        assert!(
            claude(Some("default"), None).is_err(),
            "the page leaves it out"
        );
    }

    #[test]
    fn only_claude_takes_an_effort() {
        for (engine, model) in [("agy", Some("gemini-3.8-flash-low")), ("copilot", None)] {
            assert!(engine_of(Some(engine), None, None, model, None).is_ok());
            let e = engine_of(Some(engine), None, None, model, Some("high"));
            assert_eq!(e, Err(format!("klepsydra sends no effort to {engine}.")));
        }
        assert!(
            engine_of(None, Some("gemini-3.8-flash-low"), None, None, Some("high")).is_err(),
            "nor the older call"
        );
        assert_eq!(engine_of(None, None, None, None, None), Ok(None));
    }

    #[test]
    fn an_agy_model_that_agy_did_not_list_is_refused_once_it_has_listed_any() {
        let agy = |m| engine_of(Some("agy"), None, None, Some(m), None).unwrap();
        let listed = [AgyModel {
            id: "gemini-helium-high".into(),
            label: "Gemini Helium (High)".into(),
            group: None,
        }];
        assert_eq!(
            refuse_unlisted(Some(&listed), agy("gemini-helium-high").as_ref()),
            Ok(())
        );
        assert_eq!(
            refuse_unlisted(Some(&listed), agy("gemini-gone-high").as_ref()),
            Err("Not started: Antigravity does not list the model gemini-gone-high.".into())
        );
        assert_eq!(
            refuse_unlisted(None, agy("gemini-gone-high").as_ref()),
            Ok(()),
            "not asked yet: the launcher asks"
        );
        let opus = claude(Some("opus"), None).unwrap();
        assert_eq!(refuse_unlisted(Some(&listed), opus.as_ref()), Ok(()));
    }

    #[test]
    fn settings_saves_one_engines_model_and_effort_and_leaves_the_others() {
        let id = format!("claude:{ACCT}");
        let save = |now: Option<&Value>, id: &str, m, e| {
            with_choice(now, id, choice_asked(id, m, e).unwrap())
        };
        let one = save(None, &id, Some("opus"), Some("max"));
        assert_eq!(one, json!({ &id: {"model": "opus", "effort": "max"} }));
        let two = save(Some(&one), "agy", Some("gemini-helium-low"), None);
        assert_eq!(two["agy"], json!({"model": "gemini-helium-low"}));
        assert_eq!(two[&id], one[&id]);
        assert_eq!(choices_of(Some(&two)), two, "what is saved is read back");
        let back = save(Some(&two), &id, None, None);
        assert_eq!(
            back,
            json!({"agy": {"model": "gemini-helium-low"}}),
            "back on Default"
        );
        assert_eq!(
            save(Some(&json!("junk")), &id, None, Some("low")),
            json!({ &id: {"effort": "low"} })
        );
    }

    #[test]
    fn settings_saves_only_what_a_launch_would_take() {
        let id = format!("claude:{ACCT}");
        for (id, model, effort) in [
            ("codex", Some("opus"), None),
            ("claude", Some("opus"), None),
            ("claude:../x", None, None),
            (id.as_str(), Some("opus;id"), None),
            (id.as_str(), Some("default"), None),
            (id.as_str(), None, Some("ultracode")),
            ("agy", Some("-x"), None),
            ("agy", Some("gemini-helium-low"), Some("low")),
            ("agy", None, Some("low")),
            ("copilot", None, Some("high")),
        ] {
            assert!(
                choice_asked(id, model, effort).is_err(),
                "{id} {model:?} {effort:?}"
            );
        }
        assert_eq!(choice_asked("agy", None, None), Ok(None));
    }

    #[test]
    fn saved_choices_give_the_wall_only_words_a_launch_takes() {
        assert_eq!(choices_of(None), json!({}), "a file from before choices");
        for junk in [json!(null), json!("agy"), json!([1]), json!(3)] {
            assert_eq!(choices_of(Some(&junk)), json!({}), "{junk}");
        }
        let saved = json!({
            "agy": {"model": "gemini-helium-xhigh", "effort": "high"},
            "copilot": {"model": "-x"},
            "claude:abc": {"model": "opus;id", "effort": "low"},
            "claude:abd": {"model": "sonnet", "effort": "ultracode"},
            "claude:abe": {"model": 3, "effort": ["max"]},
            "claude:abf": "opus",
            "codex": {"model": "opus"},
            "claude:../x": {"model": "opus"},
        });
        assert_eq!(
            choices_of(Some(&saved)),
            json!({
                "agy": {"model": "gemini-helium-xhigh"},
                "claude:abc": {"effort": "low"},
                "claude:abd": {"model": "sonnet"},
            })
        );
    }

    #[test]
    fn a_launcher_from_before_effort_is_named_with_its_fix() {
        let say = |card: &str| {
            let f = Failure {
                card: card.into(),
                exit_code: Some(1),
                ..Failure::default()
            };
            launch_failed(f)
        };
        let old = say("usage: klepsydra-launch.sh new DIR [agy MODEL | claude ACCOUNT [MODEL]]");
        assert!(old.card.ends_with("Run: fleet install"), "{}", old.card);
        assert_eq!(old.exit_code, Some(1));
        assert_eq!(
            say("The folder x does not exist.").card,
            "The folder x does not exist."
        );
    }

    #[test]
    fn the_wall_saves_only_an_engine_id() {
        let e = engine_of(Some("claude"), None, Some("6f5fe38b-9f23"), None, None)
            .unwrap()
            .unwrap();
        assert_eq!(e.pref_id(), "claude:6f5fe38b-9f23");
        assert!(pref_id_ok(&e.pref_id()));
        for ok in ["agy", "copilot", "claude:abc-1"] {
            assert!(pref_id_ok(ok), "{ok}");
        }
        for bad in [
            "",
            "claude",
            "claude:",
            "claude:../x",
            "codex",
            "agy ",
            "claude:a;b",
        ] {
            assert!(!pref_id_ok(bad), "{bad:?}");
        }
    }

    #[test]
    fn the_engine_list_keeps_only_account_ids() {
        let e = parse_engines(r#"{"claude":["6f5fe38b-9f23-4588-b57a-6efd1225cadd","bad;id"],"agy":true,"copilot":false}"#).unwrap();
        assert_eq!(e.claude, ["6f5fe38b-9f23-4588-b57a-6efd1225cadd"]);
        assert!(e.agy && !e.copilot);
        assert!(parse_engines("not json").is_err());
        assert_eq!(
            list_args(None, "engines").last().map(String::as_str),
            Some("engines")
        );
    }

    #[test]
    fn a_spent_claude_account_is_refused_with_when_it_comes_back() {
        let acct = "96130a18";
        let readings = [json!({"account": acct, "observed_at": 100, "windows": {
            "five_hour": {"used_percentage": 100, "resets_at": 1_000 + 2 * 3600 + 14 * 60}}})];
        let claude = engine_of(Some("claude"), None, Some(acct), None, None).unwrap();
        assert_eq!(
            refuse_spent(&readings, claude.as_ref(), 1_000),
            Err("Not started: that Claude account is out of its limit; it comes back in 2 h 14 min.".into())
        );
        assert_eq!(
            refuse_spent(&readings, claude.as_ref(), 1_000 + 3 * 3600),
            Ok(()),
            "reset since"
        );
        let other = engine_of(Some("claude"), None, Some("6f5fe38b"), None, None).unwrap();
        assert_eq!(refuse_spent(&readings, other.as_ref(), 1_000), Ok(()));
        let agy = engine_of(Some("agy"), None, None, Some("gemini-3.8-flash-low"), None).unwrap();
        assert_eq!(
            refuse_spent(&readings, agy.as_ref(), 1_000),
            Ok(()),
            "agy's own launcher check"
        );
        assert_eq!(wait_words(1_030, 1_000), "in 1 min");
    }

    #[test]
    fn new_args_refuse_a_relative_folder_or_a_bad_distro() {
        assert!(new_args("repos", None).is_err());
        assert!(new_args("~/a\nb", None).is_err());
        assert!(new_args("~", Some("Ub untu")).is_err());
        assert!(new_args("~", Some("")).is_err());
    }

    #[test]
    fn pane_args_refuse_anything_but_a_plain_pane_and_socket() {
        let ok = Target {
            socket: "/tmp/tmux-1001/klepsydra".into(),
            pane: "%3".into(),
            distro: Some("Ubuntu".into()),
            pid: 2231,
            start: 8_717_628,
        };
        assert_eq!(
            pane_args(&ok, PaneVerb::Jump).unwrap()[6..],
            [
                SCRIPT,
                "jump",
                "/tmp/tmux-1001/klepsydra",
                "%3",
                "2231",
                "8717628"
            ]
        );
        for bad in [
            Target {
                pane: "%3;x".into(),
                ..ok.clone()
            },
            Target {
                pane: "3".into(),
                ..ok.clone()
            },
            Target {
                socket: "rel".into(),
                ..ok.clone()
            },
            Target {
                socket: "/tmp/a b".into(),
                ..ok.clone()
            },
            Target {
                distro: Some("a;b".into()),
                ..ok.clone()
            },
            Target {
                distro: Some("".into()),
                ..ok.clone()
            },
            Target {
                pid: 0,
                ..ok.clone()
            },
        ] {
            for verb in [PaneVerb::Jump, PaneVerb::End, PaneVerb::Interrupt] {
                assert!(pane_args(&bad, verb).is_err(), "{verb:?} {bad:?}");
            }
        }
    }

    #[test]
    fn end_and_interrupt_name_their_verb_and_only_reach_the_fleet() {
        let fleet = Target {
            socket: "/tmp/tmux-1001/klepsydra".into(),
            pane: "%3".into(),
            distro: Some("Ubuntu".into()),
            pid: 2231,
            start: 8_717_628,
        };
        assert_eq!(pane_args(&fleet, PaneVerb::End).unwrap()[7], "end");
        assert_eq!(
            pane_args(&fleet, PaneVerb::Interrupt).unwrap()[7],
            "interrupt"
        );
        assert_eq!(pane_args(&fleet, PaneVerb::Wrapup).unwrap()[7], "wrapup");
        let hand = Target {
            socket: "/tmp/tmux-1001/default".into(),
            ..fleet
        };
        assert!(pane_args(&hand, PaneVerb::Jump).is_ok());
        for verb in [PaneVerb::End, PaneVerb::Interrupt, PaneVerb::Wrapup] {
            assert_eq!(pane_args(&hand, verb), Err(NOT_FLEET.to_string()));
        }
    }

    #[test]
    fn the_launcher_refuses_a_hand_started_tmux_in_the_same_words() {
        let script = include_str!("../../hooks/klepsydra-launch.sh");
        assert!(script.contains(&format!("fail \"{NOT_FLEET}\"")));
    }

    #[test]
    fn only_the_launchers_socket_is_the_fleet() {
        let t = |socket: &str| Target {
            socket: socket.into(),
            pane: "%1".into(),
            distro: Some("Ubuntu".into()),
            pid: 1,
            start: 1,
        };
        assert!(is_fleet(&t("/tmp/tmux-1001/klepsydra")));
        assert!(!is_fleet(&t("/tmp/tmux-1001/default")));
        assert!(!is_fleet(&t("/tmp/klepsydra/default")));
        assert!(!is_fleet(&t("/tmp/tmux-1001/klepsydra2")));
    }

    #[test]
    fn a_folder_opens_through_wsl_with_only_its_path_from_the_record() {
        assert_eq!(
            folder_args("/home/aj/ajsoftworks/cv", Some("Ubuntu")).unwrap(),
            [
                "-d",
                "Ubuntu",
                "--cd",
                "/",
                "-e",
                "env",
                "-C",
                "/home/aj/ajsoftworks/cv",
                "explorer.exe",
                "."
            ]
        );
        assert!(
            explorer_opened(failed(
                "env: cannot change directory to '/gone': No such file or directory"
            ))
            .is_err(),
            "a folder that is gone is said, not opened"
        );
        assert_eq!(
            explorer_opened(failed("wsl.exe exited with exit code: 1.")),
            Ok(String::new())
        );
        assert!(explorer_opened(failed("wsl.exe exited with exit code: 2.")).is_err());
        assert!(explorer_opened(failed("Could not start wsl.exe")).is_err());
        assert!(folder_args("/home/aj/../x", Some("Ubuntu")).is_err());
        assert!(folder_args("/home/aj", Some("Ubuntu;rm")).is_err());
        assert!(folder_args("/home/aj/../x", None).is_err());
    }

    #[test]
    fn recover_runs_the_launcher_in_the_launch_distro() {
        assert_eq!(
            list_args(None, "recover"),
            ["--cd", "~", "-e", "bash", "-l", SCRIPT, "recover"]
        );
        let p = json!({"launch_distro": "Ubuntu-24.04"});
        assert_eq!(
            list_args(p.as_object(), "recover")[..2],
            ["-d", "Ubuntu-24.04"]
        );
        assert_eq!(
            linux_argv(Some("/home/aj"), &list_args(None, "recover")).unwrap(),
            ["-l", "/home/aj/.claude/klepsydra-launch.sh", "recover"]
        );
    }

    #[test]
    fn voices_runs_the_launcher_with_no_mode() {
        assert_eq!(
            voices_args(),
            ["--cd", "~", "-e", "bash", "-l", SCRIPT, "voices"]
        );
    }

    #[test]
    fn a_github_page_opens_through_wsl_and_only_a_plain_github_address() {
        let page = "https://github.com/ajbarea/klepsydra/tree/feat/a%20b%231";
        assert_eq!(
            github_args(page, Some("Ubuntu")).unwrap(),
            [
                "-d",
                "Ubuntu",
                "--cd",
                "/",
                "-e",
                "env",
                "explorer.exe",
                page
            ]
        );
        for bad in [
            "https://github.com/",
            "http://github.com/a/b",
            "https://github.com.evil.example/a/b",
            "https://github.com/a/b?x=1",
            "https://github.com/a/b c",
            "https://github.com/a/b\"&calc",
            "file:///C:/Windows",
        ] {
            assert!(github_args(bad, Some("Ubuntu")).is_err(), "{bad}");
            assert!(github_args(bad, None).is_err(), "{bad}");
        }
        assert!(github_args("https://github.com/a/b", Some("Ubuntu;rm")).is_err());
    }

    #[test]
    fn target_needs_tmux_and_claude_and_keeps_the_distro_on_record() {
        let c = json!({"pid": 7, "start": 99});
        let s = json!({"sessions": [
            {"session_id": "a", "tmux": {"socket": "/s", "pane": "%1"}, "distro": "Ubuntu", "claude": c},
            {"session_id": "b", "tmux": {"socket": "/s", "pane": "%1"}, "distro": null, "claude": c},
            {"session_id": "c", "tmux": null, "distro": "Ubuntu", "claude": c},
            {"session_id": "d", "tmux": {"socket": "/s", "pane": "%1"}, "distro": "Ubuntu", "claude": null},
            {"session_id": "e", "tmux": {"socket": "/s", "pane": "%1"}, "distro": "Ubuntu"}]});
        let t = target(&s, "a").unwrap();
        assert_eq!((t.pane.as_str(), t.pid, t.start), ("%1", 7, 99));
        assert_eq!(t.distro.as_deref(), Some("Ubuntu"));
        assert_eq!(
            target_on(&s, "b", true).unwrap().distro,
            None,
            "native Linux records none"
        );
        assert_eq!(
            target_on(&s, "b", false),
            None,
            "through wsl.exe it is found by its tab instead"
        );
        for id in ["c", "d", "e"] {
            assert!(target(&s, id).is_none(), "{id}");
        }
    }

    #[test]
    fn the_distro_is_required_through_wsl_and_dropped_on_native_linux() {
        for native in [false, true] {
            assert_eq!(
                distro_words(Some("Ubuntu"), native),
                Some(vec!["-d".to_string(), "Ubuntu".to_string()])
            );
            for bad in ["", "a;b", "Ubuntu 24.04", "a/b"] {
                assert_eq!(distro_words(Some(bad), native), None, "{bad:?} {native}");
            }
        }
        assert_eq!(distro_words(None, false), None, "wsl.exe needs a distro");
        assert_eq!(distro_words(None, true), Some(Vec::new()));
    }

    /// A session on native Linux as its hook writes it, with no
    /// distro: every card action reaches the launcher there, and each is
    /// refused through wsl.exe, which needs one.
    #[test]
    fn a_native_linux_session_reaches_every_card_action() {
        let snap = json!({"sessions": [{
            "session_id": "n",
            "distro": null,
            "tmux": {"socket": "/tmp/tmux-1001/klepsydra", "pane": "%1"},
            "claude": {"pid": 68991, "start": 127674},
            "where": {"repo": "klepsydra", "dir": "/home/aj/ajsoftworks/klepsydra",
                      "github": "https://github.com/ajbarea/klepsydra", "branch": "main"}}]});
        let t = target_on(&snap, "n", true).expect("a native session has a tmux target");
        for verb in [PaneVerb::Jump, PaneVerb::End, PaneVerb::Interrupt] {
            let args = pane_args(&t, verb);
            assert_eq!(args.is_ok(), NATIVE, "{verb:?}");
            if let Ok(args) = args {
                assert_eq!(
                    linux_argv(Some("/home/aj"), &args).unwrap(),
                    [
                        "/home/aj/.claude/klepsydra-launch.sh",
                        verb.word(),
                        "/tmp/tmux-1001/klepsydra",
                        "%1",
                        "68991",
                        "127674"
                    ]
                );
            }
        }
        let (dir, distro) = crate::folder::folder_of(&snap, "n", true).expect("its folder");
        assert_eq!(folder_args(&dir, distro.as_deref()).is_ok(), NATIVE);
        for branch in [false, true] {
            let (url, distro) =
                crate::folder::github_of(&snap, "n", branch, true).expect("its page");
            assert_eq!(
                github_args(&url, distro.as_deref()).is_ok(),
                NATIVE,
                "{branch}"
            );
        }
    }

    /// What Folder and GitHub answer for a session with no distro, as this
    /// build reads the snapshot: opened on native Linux, not known through
    /// wsl.exe.
    #[test]
    fn folder_and_github_read_the_snapshot_as_this_build_reaches_it() {
        let snap = json!({"sessions": [{
            "session_id": "n",
            "distro": null,
            "where": {"repo": "klepsydra", "dir": "/home/aj/ajsoftworks/klepsydra",
                      "github": "https://github.com/ajbarea/klepsydra", "branch": "main"}}]});
        let folder = folder_request(&snap, "n").map(|(dir, _)| dir);
        let page = github_request(&snap, "n", false).map(|(url, _)| url);
        let branch = github_request(&snap, "n", true).map(|(url, _)| url);
        if NATIVE {
            assert_eq!(folder, Ok("/home/aj/ajsoftworks/klepsydra".into()));
            assert_eq!(page, Ok("https://github.com/ajbarea/klepsydra".into()));
            assert_eq!(
                branch,
                Ok("https://github.com/ajbarea/klepsydra/tree/main".into())
            );
        } else {
            assert_eq!(folder, Err(NO_FOLDER.into()));
            assert_eq!(page, Err(NO_PAGE.into()));
            assert_eq!(branch, Err(NO_PAGE.into()));
        }
        assert_eq!(folder_request(&snap, "gone"), Err(NO_FOLDER.into()));
        assert_eq!(github_request(&snap, "gone", false), Err(NO_PAGE.into()));
    }

    #[test]
    fn a_call_while_one_runs_is_refused_and_the_gate_reopens() {
        let flight = InFlight::default();
        let inner = gated(&flight, || Ok(gated(&flight, || Ok(()))));
        assert_eq!(inner.unwrap(), Err("A launch is already running.".into()));
        assert!(gated(&flight, || Ok(())).is_ok());
        let _ = gated::<()>(&flight, || Err("x".into()));
        assert!(
            gated(&flight, || Ok(())).is_ok(),
            "an error reopens the gate"
        );
    }

    #[test]
    fn a_second_end_of_the_same_session_is_refused_and_the_guard_reopens() {
        let flight = PaneFlight::default();
        let inner = pane_gated(&flight, "a", || {
            Ok((
                pane_gated(&flight, "a", || Ok(())),
                pane_gated(&flight, "b", || Ok(())),
            ))
        })
        .unwrap();
        assert_eq!(inner.0, Err(PANE_BUSY.into()));
        assert!(inner.1.is_ok(), "another session runs independently");
        assert!(pane_gated(&flight, "a", || Ok(())).is_ok());
        let _ = pane_gated::<()>(&flight, "a", || Err("x".into()));
        assert!(
            pane_gated(&flight, "a", || Ok(())).is_ok(),
            "an error reopens the guard"
        );
    }

    #[test]
    fn a_pane_verb_does_not_hold_the_launch_gate_nor_wait_for_it() {
        let (launch, panes) = (InFlight::default(), PaneFlight::default());
        let r = gated(&launch, || pane_gated(&panes, "a", || Ok(())));
        assert!(r.is_ok(), "End runs while a Jump holds the gate");
        let r = pane_gated(&panes, "a", || gated(&launch, || Ok(())));
        assert!(r.is_ok(), "Jump and New run while an End does");
    }

    #[test]
    fn a_hung_jump_blocks_neither_another_card_nor_a_launch() {
        let (jumps, launch) = (
            std::sync::Arc::new(JumpFlight::default()),
            InFlight::default(),
        );
        let (held_tx, held) = std::sync::mpsc::channel();
        let (free, free_rx) = std::sync::mpsc::channel::<()>();
        let hung = {
            let jumps = std::sync::Arc::clone(&jumps);
            std::thread::spawn(move || {
                jump_gated(&jumps, "a", || {
                    held_tx.send(()).unwrap();
                    free_rx.recv().unwrap();
                    Ok(())
                })
            })
        };
        held.recv().unwrap();
        assert!(
            jump_gated(&jumps, "b", || Ok(())).is_ok(),
            "another card jumps"
        );
        assert!(gated(&launch, || Ok(())).is_ok(), "New session runs");
        let again = jump_gated(&jumps, "a", || Ok(()));
        assert_eq!(again, Err(JUMP_BUSY.into()));
        assert!(!JUMP_BUSY.contains("launch"), "{JUMP_BUSY}");
        free.send(()).unwrap();
        assert!(hung.join().unwrap().is_ok());
        assert!(
            jump_gated(&jumps, "a", || Ok(())).is_ok(),
            "the card reopens"
        );
    }

    #[test]
    fn a_jump_runs_under_its_card_alone_with_the_jump_wait() {
        let (jumps, launch) = (JumpFlight::default(), InFlight::default());
        let r = gated(&launch, || {
            jump_with(&jumps, "a", |wait, said| Ok((wait, said())))
        });
        assert_eq!(r, Ok((JUMP_TIMEOUT, jump_timed_out())));
        let again = jump_with(&jumps, "a", |_, _| jump_with(&jumps, "a", |_, _| Ok(())));
        assert_eq!(again, Err(JUMP_BUSY.into()));
    }

    #[test]
    fn a_jump_neither_holds_nor_waits_for_an_end_of_its_session() {
        let (jumps, panes) = (JumpFlight::default(), PaneFlight::default());
        assert!(jump_gated(&jumps, "a", || pane_gated(&panes, "a", || Ok(()))).is_ok());
        assert!(pane_gated(&panes, "a", || jump_gated(&jumps, "a", || Ok(()))).is_ok());
    }

    #[test]
    fn a_jump_gives_up_past_a_failed_interop_call_and_well_before_a_launch() {
        // A refused WSL interop connection takes about 10 s to fail.
        assert!(JUMP_TIMEOUT > Duration::from_secs(10), "{JUMP_TIMEOUT:?}");
        assert!(JUMP_TIMEOUT * 2 < TIMEOUT, "{JUMP_TIMEOUT:?}");
        assert_eq!(
            jump_timed_out(),
            format!("{WHO} did not answer within 15 seconds. The window may still come forward; if it does not, try again.")
        );
    }

    fn failed(card: &str) -> Result<String, Failure> {
        Err(card.to_owned().into())
    }

    #[test]
    fn a_calls_message_names_what_it_went_through_its_time_and_its_outcome() {
        let ms = Duration::from_millis;
        let who = if cfg!(windows) { "wsl" } else { "launcher" };
        assert_eq!(
            call_line("jump", ms(420), None),
            format!("{who} jump: ok in 0.42 s")
        );
        let late = Failure::late("No answer.".into());
        assert_eq!(
            call_line("launch", ms(15_003), Some(&late)),
            format!("{who} launch: failed in 15.00 s: No answer.")
        );
        for said in [timed_out(), jump_timed_out(), recover_timed_out()] {
            assert_eq!(said.contains("WSL"), cfg!(windows), "{said}");
        }
    }

    /// The log line of a call for a session that ends as `r`, parsed.
    fn line_of(call: Call, r: Result<(), Failure>) -> Value {
        use crate::logging::captured;
        captured::start();
        // A session id of its own finds the line among other tests'.
        static NEXT: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let id = NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let id = format!("a call's test {id}");
        let _ = logged(call.of(&id), || r);
        let mut lines = captured::with("session_id", &id);
        assert_eq!(lines.len(), 1, "one line a call: {lines:?}");
        lines.remove(0)
    }

    #[test]
    fn a_call_logs_one_event_with_how_it_went() {
        let jump = || PaneVerb::Jump.call();
        let v = line_of(jump(), Ok(()));
        assert_eq!(v["event"], "klepsydra.jump.finished");
        assert_eq!(
            (&v["level"], &v["outcome"]),
            (&"INFO".into(), &"success".into())
        );
        assert!(v["duration_ms"].is_f64(), "{v}");
        assert!(
            v.get("error").is_none() && v.get("exit_code").is_none(),
            "{v}"
        );
        assert_eq!(v["target"], "klepsydra::launch");
    }

    /// The texts are WSL's own: `MessageErrorCode` and `MessageNoDefaultDistro` in
    /// microsoft/WSL's strings. Older versions gave no advice, it translates them,
    /// and its warnings go to stderr, its errors to stdout.
    #[test]
    fn a_wsl_failure_is_told_by_what_it_says_first_and_by_its_code() {
        let advice = "If this error was unexpected, please consider searching for existing issues or filing a new issue at https://github.com/microsoft/WSL/issues";
        let said = "There is no distribution with the supplied name.";
        let code = "Wsl/Service/WSL_E_DISTRO_NOT_FOUND";
        let proxy = "wsl: A localhost proxy configuration was detected but not mirrored into WSL.";
        let told = |exit: i32, out: &str, err: &str| {
            let f = card_line(Some(exit), out, err, || "exited".into()).unwrap_err();
            assert_eq!((f.exit_code, f.late), (Some(exit), false));
            (f.card, f.error_code)
        };
        for text in [
            format!("{said}\r\nError code: {code}\r\n{advice}\r\n"),
            format!("\r\n{said}\r\nError code: {code}\r\n"),
            format!("{said}\r\nFehlercode: {code}\r\n"),
            format!("{proxy}\r\n{said}\r\nError code: {code}\r\n{advice}"),
        ] {
            for (exit, out, err) in [
                (-1, text.as_str(), ""),
                (-1, "", text.as_str()),
                (-1, &text, proxy),
                (1, &text, "a program's own warning"),
            ] {
                assert_eq!(
                    told(exit, out, err),
                    (said.into(), Some(code.into())),
                    "{text}"
                );
            }
        }
        // No code, but no program in Linux ends below 0.
        let none = "Windows Subsystem for Linux has no installed distributions.";
        let how = "You can resolve this by installing a distribution with the instructions below:\r\n\r\nUse 'wsl.exe --list --online' to list available distributions\r\nand";
        let text = format!("{none}\r\n{how} 'wsl.exe --install <Distro>' to install.");
        assert_eq!(told(-1, &text, proxy), (none.into(), None));
        assert_eq!(told(-1, "", proxy), ("exited".into(), None));
        // Once inside Linux the last line has the reason.
        let inside = format!("{proxy}\nstarting\nno such pane: %7\n");
        assert_eq!(told(1, "", &inside), ("no such pane: %7".into(), None));
        assert_eq!(told(1, "refused", proxy), ("refused".into(), None));
        // A warning of several lines, WSL's own when its network fails, is no reason.
        let network = format!("wsl: The specified service does not exist.\nError code: CreateInstance/CreateVm/ConfigureNetworking/HNS/0x80070424\n{advice}\nwsl: Failed to configure network (networkingMode Nat), falling back to networkingMode None.\n");
        assert_eq!(told(1, "", &network), ("exited".into(), None));
        assert_eq!(told(1, "refused", &network), ("refused".into(), None));
        assert_eq!(
            told(1, "", &format!("{network}no such pane")),
            ("no such pane".into(), None)
        );
    }

    #[test]
    fn a_failed_call_logs_its_exit_code_its_error_and_wsls_code() {
        let v = line_of(
            PaneVerb::Jump.call(),
            Err(Failure {
                exit_code: Some(-1),
                error_code: Some("Wsl/Service/0x8007274c".into()),
                ..Failure::from("The connection timed out.".to_owned())
            }),
        );
        assert_eq!(
            (&v["level"], &v["outcome"]),
            (&"ERROR".into(), &"failure".into())
        );
        assert_eq!(
            (&v["exit_code"], &v["reason"]),
            (&(-1).into(), &"error".into())
        );
        assert_eq!(v["error"], "The connection timed out.");
        assert_eq!(v["error_code"], "Wsl/Service/0x8007274c");
    }

    #[test]
    fn a_call_nothing_answered_in_time_is_a_warning_since_it_may_still_land() {
        let v = line_of(PaneVerb::End.call(), Err(Failure::late(pane_timed_out())));
        assert_eq!(
            (&v["level"], &v["reason"]),
            (&"WARN".into(), &"timeout".into())
        );
        assert_eq!(v["event"], "klepsydra.end.finished");
    }

    #[test]
    fn a_panic_in_a_pane_verb_reopens_its_session() {
        let flight = PaneFlight::default();
        let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _ = pane_gated::<()>(&flight, "a", || panic!("boom"));
        }));
        assert!(r.is_err());
        assert!(pane_gated(&flight, "a", || Ok(())).is_ok());
    }

    #[test]
    fn a_pane_verb_timeout_says_the_session_may_not_have_ended() {
        assert_eq!(
            pane_timed_out(),
            format!("{WHO} did not answer within 45 seconds; the session may not have ended. Check its terminal.")
        );
    }

    #[test]
    fn decode_reads_both_encodings_and_last_line_trims() {
        assert_eq!(decode(b"ok\n"), "ok\n");
        let utf16: Vec<u8> = "Error: no distro\r\n"
            .encode_utf16()
            .flat_map(u16::to_le_bytes)
            .collect();
        assert_eq!(last_line(&decode(&utf16)), "Error: no distro");
        assert_eq!(last_line("a\n\n  b  \n\n"), "b");
        assert_eq!(last_line(&"x".repeat(300)).len(), 300);
        assert_eq!(error_line(&"x".repeat(300)).len(), 200);
    }

    #[test]
    fn a_panic_in_the_call_leaves_the_gate_open() {
        let flight = InFlight::default();
        let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _ = gated::<()>(&flight, || panic!("boom"));
        }));
        assert!(r.is_err());
        assert!(gated(&flight, || Ok(())).is_ok());
    }

    #[test]
    fn drain_keeps_the_tail_of_a_long_stream() {
        let mut data = vec![b'a'; KEEP * 2];
        data.extend_from_slice(b"\nlast\n");
        let kept = drain(std::io::Cursor::new(data)).wait(Instant::now() + Duration::from_secs(5));
        assert_eq!(kept.len(), KEEP);
        assert_eq!(last_line(&decode(&kept)), "last");
    }

    /// A pipe a grandchild still holds open: some output, then no EOF.
    struct Held(Option<&'static [u8]>);

    impl std::io::Read for Held {
        fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
            match self.0.take() {
                Some(b) => {
                    buf[..b.len()].copy_from_slice(b);
                    Ok(b.len())
                }
                None => loop {
                    std::thread::park();
                },
            }
        }
    }

    #[test]
    fn a_stream_without_eof_is_given_up_on_at_the_deadline() {
        let started = Instant::now();
        let kept = drain(Held(Some(b"Started a session in /x.\n")))
            .wait(Instant::now() + Duration::from_millis(300));
        let waited = started.elapsed();
        assert!(waited >= Duration::from_millis(250), "{waited:?}");
        assert!(waited < Duration::from_secs(2), "{waited:?}");
        assert_eq!(last_line(&decode(&kept)), "Started a session in /x.");
    }

    #[test]
    fn a_timeout_waits_45_seconds_and_says_the_session_may_be_starting() {
        assert_eq!(TIMEOUT, Duration::from_secs(45));
        assert_eq!(
            timed_out(),
            format!("{WHO} did not answer within 45 seconds. The session may still be starting; check the terminal before clicking again.")
        );
    }

    #[test]
    fn helper_distros_are_those_of_sessions_with_a_pane() {
        let snapshot = serde_json::json!({"sessions": [
            {"session_id": "a", "tmux": {"socket": "/tmp/s", "pane": "%1"}, "distro": "Ubuntu"},
            {"session_id": "b", "tmux": {"socket": "/tmp/s", "pane": "%2"}, "distro": "Ubuntu"},
            {"session_id": "c", "tmux": null, "distro": "Debian"},
            {"session_id": "d", "tmux": {"socket": "/tmp/s", "pane": "%3"}, "distro": null},
            {"session_id": "e", "tmux": {"socket": "/tmp/s", "pane": "%4"}, "distro": "bad name"},
            {"session_id": "f", "tmux": {"socket": "/tmp/s", "pane": "%5"}, "distro": "Arch"}
        ]});
        let got: Vec<String> = helper_distros(&snapshot).into_iter().collect();
        assert_eq!(got, ["Arch", "Ubuntu"]);
        assert!(helper_distros(&serde_json::json!({})).is_empty());
    }

    #[test]
    fn a_sign_in_verbs_log_line_never_has_what_was_said() {
        let who = "ada@quarry.example is not allowed: sk-ant-oat01-x";
        let told = Failure {
            exit_code: Some(4),
            error_code: Some(who.into()),
            ..Failure::from(who.to_owned())
        };
        for said in [Ok(who.to_string()), Err(told)] {
            let r = signin_word(&said);
            assert_eq!(r.is_ok(), said.is_ok());
            let v = line_of(
                Call::new("klepsydra.signin_call.finished", "signin-name gh"),
                r,
            );
            let line = v.to_string();
            // "ada@", not "ada": the line's random run id is hex and can spell that by chance.
            for secret in ["ada@", "sk-ant"] {
                assert!(!line.contains(secret), "{secret} is in {line}");
            }
            assert_eq!(v.get("exit_code").is_some(), said.is_err(), "{line}");
        }
        assert!(!stderr_note(who, false).contains("ada"));
        assert!(
            stderr_note(who, true).contains("ada"),
            "the Jump helper's is quoted"
        );
        // No answer in time stays a warning, in its own words.
        let late = Failure::late(signin_timed_out());
        assert_eq!(signin_word(&Err(late.clone())), Err(late));
    }

    /// The launcher in this checkout running `serve`, as a helper.
    #[cfg(unix)]
    fn launcher_helper(script: &str) -> impl FnOnce() -> Result<crate::helper::Started, String> {
        let argv = vec![script.to_string(), "serve".to_string()];
        move || started(linux_command(&argv), true)
    }

    #[cfg(unix)]
    const LAUNCHER: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../hooks/klepsydra-launch.sh");

    #[cfg(unix)]
    fn words(v: &[&str]) -> Vec<String> {
        v.iter().map(|w| w.to_string()).collect()
    }

    /// `h` once `start`'s helper runs, after the call that starts it.
    #[cfg(unix)]
    fn helper_running(
        start: impl FnOnce() -> Result<crate::helper::Started, String> + Send + 'static,
    ) -> crate::helper::Helpers {
        use crate::helper::Outcome;
        let h = crate::helper::Helpers::default();
        let probe = words(&["jump", "rel/sock", "%1", "1", "2"]);
        let one = Duration::from_secs(10);
        assert_eq!(
            h.call("d", start, &probe, (one, one)),
            Outcome::Unavailable("not ready")
        );
        let until = Instant::now() + Duration::from_secs(10);
        while matches!(
            h.call("d", || unreachable!(), &probe, (one, one)),
            Outcome::Unavailable("not ready")
        ) {
            assert!(
                Instant::now() < until,
                "the launcher's helper never became ready"
            );
            std::thread::sleep(Duration::from_millis(20));
        }
        h
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn the_launchers_helper_takes_a_jump_and_answers_in_its_words() {
        use crate::helper::{Outcome, Reply};
        let h = helper_running(launcher_helper(LAUNCHER));
        let ten = Duration::from_secs(10);
        assert_eq!(
            h.call(
                "d",
                || unreachable!(),
                &words(&["jump", "rel/sock", "%1", "1", "2"]),
                (ten, ten)
            ),
            Outcome::Answered(Reply {
                code: 1,
                out: String::new(),
                err: "Not a tmux socket path: rel/sock".into()
            })
        );
        for w in [
            words(&["end", "/s", "%1", "1", "2"]),
            words(&["new", "/tmp"]),
            words(&["jump", "/s", "%1", "1"]),
            words(&["jump", "/s", "%1", "1", "2", "3"]),
        ] {
            assert_eq!(
                h.call("d", || unreachable!(), &w, (ten, ten)),
                Outcome::Answered(Reply {
                    code: 2,
                    out: String::new(),
                    err: "The helper runs only jump SOCKET PANE PID START.".into()
                }),
                "{w:?}"
            );
        }
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn the_launchers_helper_skips_a_request_without_a_numeric_id() {
        use std::io::{Read, Write};
        let mut helper = launcher_helper(LAUNCHER)().unwrap();
        helper
            .input
            .write_all(b"x\tjump\trel/sock\t%1\t1\t2\n5\tjump\trel/sock\t%1\t1\t2\n7\tend\n")
            .unwrap();
        drop(helper.input);
        let mut out = String::new();
        helper.output.read_to_string(&mut out).unwrap();
        (helper.stop)();
        let lines: Vec<&str> = out.lines().collect();
        assert_eq!(lines.first(), Some(&"klepsydra-serve 1"), "{out}");
        // A jump is taken before it runs; the rest may answer in any order.
        let at = |l: &str| lines.iter().position(|x| *x == l);
        let (ack, done) = (at("5\tack"), at("5\t1\t\tNot a tmux socket path: rel/sock"));
        assert!(ack.is_some() && ack < done, "{out}");
        let mut rest = lines[1..].to_vec();
        rest.sort_unstable();
        assert_eq!(
            rest,
            [
                "5\t1\t\tNot a tmux socket path: rel/sock",
                "5\tack",
                "7\t2\t\tThe helper runs only jump SOCKET PANE PID START."
            ],
            "{out}"
        );
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn a_child_a_jump_leaves_running_does_not_hold_the_helpers_answers_open() {
        use std::io::{Read, Write};
        let dir = std::env::temp_dir().join(format!("klepsydra-linger-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let copy = dir.join("klepsydra-launch.sh");
        let text = std::fs::read_to_string(LAUNCHER).unwrap();
        let (shebang, rest) = text.split_once('\n').unwrap();
        // A jump that leaves a child running, as one that opens a wt.exe tab does.
        let linger =
            "if [[ ${1:-} == jump ]]; then sleep 20 >/dev/null 2>&1 & echo Selected; exit 0; fi";
        std::fs::write(&copy, format!("{shebang}\n{linger}\n{rest}")).unwrap();
        let mut helper = launcher_helper(copy.to_str().unwrap())().unwrap();
        helper.input.write_all(b"3\tjump\t/s\t%1\t1\t2\n").unwrap();
        drop(helper.input);
        let at = Instant::now();
        let mut out = String::new();
        helper.output.read_to_string(&mut out).unwrap();
        (helper.stop)();
        std::fs::remove_dir_all(&dir).unwrap();
        assert!(out.contains("3\t0\tSelected\t"), "{out}");
        assert!(
            at.elapsed() < Duration::from_secs(5),
            "answers held open {:?}",
            at.elapsed()
        );
    }

    // Spawns bash, which on Windows could be WSL's System32 launcher.
    #[cfg(unix)]
    #[test]
    fn the_launchers_helper_ends_once_the_launcher_is_installed_again() {
        use crate::helper::Outcome;
        let dir = std::env::temp_dir().join(format!("klepsydra-serve-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let copy = dir.join("klepsydra-launch.sh");
        std::fs::copy(LAUNCHER, &copy).unwrap();
        let h = helper_running(launcher_helper(copy.to_str().unwrap()));
        let mut text = std::fs::read_to_string(&copy).unwrap();
        text.push_str("# installed again\n");
        std::fs::write(&copy, text).unwrap();
        let ten = Duration::from_secs(10);
        assert_eq!(
            h.call(
                "d",
                || unreachable!(),
                &words(&["jump", "/s", "%1", "1", "2"]),
                (ten, ten)
            ),
            Outcome::Unavailable("ended")
        );
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
