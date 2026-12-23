//! Settings' sign-in buttons (#972): each starts the tool's own login through
//! the launcher (`launch::signin_started`) and opens the company's own page in
//! the PC's browser. The rules are klepsydra_fleet::signin's; this file only
//! runs them. A log line here names the tool, how it ended and how long it
//! took: never an address, a code, an account or a person.

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use klepsydra_fleet::hub::Hub;
use klepsydra_fleet::signin::{self, Book};
use serde_json::Value;
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager};

use crate::launch;

/// How long a cancelled sign-in may take to end by itself (its launcher ends
/// the tool within about 3 seconds) before its process is.
const CANCEL_WAIT: Duration = Duration::from_secs(10);
/// How long after a sign-out that did not answer its row is asked about again.
const LATE: Duration = Duration::from_secs(60);

/// The launcher of one sign-in on its way.
struct Run {
    /// Its open input: closing it is how a sign-in is cancelled.
    input: Option<Box<dyn Write + Send>>,
    stop: Box<dyn FnMut() + Send>,
}

/// The rows' state, who follows it (the wall alone), and the sign-ins on their way.
#[derive(Default)]
pub struct Signins {
    hub: Hub<crate::fleet::Webview>,
    book: Mutex<Book>,
    /// By run and not by row: a row's next sign-in may start before its last one's launcher has ended.
    runs: Mutex<HashMap<u64, Run>>,
}

fn held<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(PoisonError::into_inner)
}

/// Change the state and tell the wall, in that order for every change.
fn change<T>(app: &AppHandle, f: impl FnOnce(&mut Book) -> T) -> T {
    let s = app.state::<Signins>();
    let mut book = held(&s.book);
    let out = f(&mut book);
    s.hub.publish(book.view());
    out
}

fn now() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs() as i64)
}

fn known(key: &str) -> Result<&'static str, String> {
    signin::tool_of(key).ok_or_else(|| "That is not an account klepsydra can sign in.".into())
}

#[tauri::command]
pub fn signins_subscribe(
    window: tauri::WebviewWindow,
    signins: tauri::State<'_, Signins>,
    on_message: Channel<Value>,
) {
    signins
        .hub
        .subscribe(window.label(), crate::fleet::Webview(on_message));
}

/// Ask every tool again whether it is signed in; the answer goes to the wall.
#[tauri::command]
pub async fn signins_check(app: AppHandle) {
    change(&app, Book::over);
    let of = app.clone();
    let asked = tauri::async_runtime::spawn_blocking(move || check(&of));
    if asked.await.is_err() {
        // The check panicked: the rows must not say "Checking" for good.
        change(&app, |b| {
            while b.checked(Err("The check stopped.".into()), now()) {}
        });
    }
}

fn check(app: &AppHandle) {
    let mut ask = change(app, Book::check);
    while ask {
        let answer = signin::answered(launch::signin_call(app, "signins", &[]));
        ask = change(app, |b| b.checked(answer, now()));
    }
}

/// Start row `key`'s own login. Returns once it runs; the wall hears the rest.
#[tauri::command]
pub async fn signin_start(app: AppHandle, key: String) -> Result<(), String> {
    let tool = known(&key)?;
    let run = change(&app, |b| b.begin(&key))?;
    let of = app.clone();
    let id = key.clone();
    let went = tauri::async_runtime::spawn_blocking(move || {
        let started = launch::signin_started(&of, &id)?;
        let going = Run {
            input: Some(started.input),
            stop: started.stop,
        };
        held(&of.state::<Signins>().runs).insert(run, going);
        // A cancel that came while it started found nothing to close.
        if held(&of.state::<Signins>().book).cancelled(run) {
            close(&of, run);
        }
        std::thread::spawn(move || follow(&of, tool, &id, run, started.output));
        Ok(())
    })
    .await
    .unwrap_or_else(|e| Err(format!("The sign-in did not start: {e}")));
    if went.is_err() {
        log::error!(event = "klepsydra.signin.start_failed", tool = tool; "signin {tool}: did not start");
        change(&app, |b| b.not_started(&key, run));
    }
    went
}

/// Read the launcher's lines about one sign-in to its end.
fn follow(app: &AppHandle, tool: &str, key: &str, run: u64, output: Box<dyn std::io::Read + Send>) {
    let began = Instant::now();
    log::info!(event = "klepsydra.signin.started", tool = tool; "signin {tool}: started");
    for line in BufReader::new(output).lines().map_while(Result::ok) {
        if signin::refused(tool, &line) {
            log::warn!(event = "klepsydra.signin.page_refused", tool = tool; "signin {tool}: it asked for a page klepsydra does not open");
        }
        if let Some(url) = change(app, |b| b.said(key, run, &line)) {
            if launch::open_link(&url).is_err() {
                log::warn!(event = "klepsydra.signin.browser_failed", tool = tool; "signin {tool}: the browser did not open; the row has the link");
            }
        }
    }
    change(app, |b| b.end(key, run, "failed")); // no word of its own came
    let over = held(&app.state::<Signins>().runs).remove(&run);
    if let Some(mut over) = over {
        (over.stop)(); // it has ended: this reaps it
    }
    let how = held(&app.state::<Signins>().book).came_to(key, run);
    log::info!(event = "klepsydra.signin.finished", tool = tool, how = how, duration_ms = klepsydra_fleet::logfmt::ms(began.elapsed()); "signin {tool}: {how} after {} s", began.elapsed().as_secs());
    check(app);
}

/// Close the input of sign-in `run`, so its launcher ends the tool; one still
/// there after `CANCEL_WAIT` is stopped.
fn close(app: &AppHandle, run: u64) {
    match held(&app.state::<Signins>().runs).get_mut(&run) {
        Some(r) => r.input = None,
        None => return,
    }
    let app = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(CANCEL_WAIT);
        if held(&app.state::<Signins>().book).finished(run) {
            return; // its tool ended just before the cancel: who came back is still to be said
        }
        if let Some(r) = held(&app.state::<Signins>().runs).get_mut(&run) {
            log::warn!(event = "klepsydra.signin.cancel_forced"; "signin: a cancelled one did not end by itself and was stopped");
            (r.stop)();
        }
    });
}

/// Cancel `key`'s sign-in.
#[tauri::command]
pub fn signin_cancel(app: AppHandle, key: String) -> Result<(), String> {
    known(&key)?;
    if let Some(run) = change(&app, |b| b.cancel(&key)) {
        close(&app, run);
    }
    Ok(())
}

/// The account that came back for `key` is the one wanted.
#[tauri::command]
pub fn signin_keep(app: AppHandle, key: String) -> Result<(), String> {
    known(&key)?;
    change(&app, |b| b.keep(&key));
    Ok(())
}

/// Open the waiting sign-in's page again.
#[tauri::command]
pub async fn signin_open(app: AppHandle, key: String) -> Result<(), String> {
    let tool = known(&key)?;
    let url = held(&app.state::<Signins>().book)
        .page(&key)
        .filter(|u| signin::page_ok(tool, u))
        .ok_or("That sign-in has no page yet.")?;
    tauri::async_runtime::spawn_blocking(move || launch::open_link(&url))
        .await
        .map_err(|e| format!("The page did not open: {e}"))?
}

async fn call(app: AppHandle, verb: &'static str, on: Vec<String>) -> Result<String, String> {
    known(on.first().map_or("", String::as_str))?;
    tauri::async_runtime::spawn_blocking(move || {
        let on: Vec<&str> = on.iter().map(String::as_str).collect();
        launch::signin_call(&app, verb, &on)
    })
    .await
    .map_err(|e| format!("The launcher did not run: {e}"))?
}

/// The same login in a terminal tab, for a tool that asks for something there.
#[tauri::command]
pub async fn signin_terminal(app: AppHandle, key: String) -> Result<String, String> {
    call(app, "signin-tab", vec![key]).await
}

/// Who row `key` is signed in as, while its button is held: handed to the page and kept nowhere.
#[tauri::command]
pub async fn signin_name(app: AppHandle, key: String) -> Result<String, String> {
    call(app, "signin-name", vec![key]).await
}

/// Sign `who` out of row `key` with its tool's own command: the account the page
/// asked about, and no other. It is kept nowhere.
#[tauri::command]
pub async fn sign_out(app: AppHandle, key: String, who: String) -> Result<String, String> {
    if !signin::who_ok(known(&key)?, &who) {
        return Err("That is not an account klepsydra can sign out.".into());
    }
    let said = call(app.clone(), "signout", vec![key.clone(), who]).await;
    change(&app, |b| b.left(&key));
    if said.is_err() {
        // A slow tool may still sign out: its launcher was stopped, not the tool.
        let app = app.clone();
        std::thread::spawn(move || {
            std::thread::sleep(LATE);
            check(&app);
        });
    }
    let _ = tauri::async_runtime::spawn_blocking(move || check(&app)).await;
    said
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::io::Read;
    use std::os::unix::fs::PermissionsExt;
    use std::path::{Path, PathBuf};

    /// A `gh` that asks for a one-time code, says who it is on stderr, then does WAIT.
    const GH: &str = r#"#!/bin/bash
case "$1 $2" in
  "auth login")
    echo $$ >"$HOME/pid"
    echo "First copy your one-time code: AB12-CD34" >&2
    echo "Open this URL to continue in your web browser: https://github.com/login/device" >&2
    echo "Logged in as ada-quarry with NEVERSHOWN" >&2
    WAIT ;;
  "auth status") echo '{"hosts":{"github.com":[{"state":"success","active":true,"tokenSource":"keyring"}]}}' ;;
esac
"#;

    fn home(name: &str, wait: &str) -> PathBuf {
        let at = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let name = format!("klepsydra-signin-{name}-{at}");
        let dir = std::env::temp_dir().join(name);
        std::fs::create_dir_all(dir.join(".claude")).unwrap();
        let gh = dir.join("gh");
        std::fs::write(&gh, GH.replace("WAIT", wait)).unwrap();
        std::fs::set_permissions(&gh, std::fs::Permissions::from_mode(0o755)).unwrap();
        dir
    }

    #[test]
    fn a_sign_in_runs_from_the_button_to_signed_in() {
        let dir = home("in", "sleep 1");
        let mut run = launch::signin_of(&dir);
        let mut book = Book::default();
        let id = book.begin("gh").unwrap();
        let (mut opened, mut shown) = (Vec::new(), String::new());
        for line in BufReader::new(run.output).lines().map_while(Result::ok) {
            opened.extend(book.said("gh", id, &line));
            shown += &format!("{line}\n{}\n", book.view());
        }
        (run.stop)();
        std::fs::remove_dir_all(&dir).unwrap();
        assert_eq!(opened, ["https://github.com/login/device"], "opened once");
        assert!(shown.contains("AB12-CD34"), "{shown}");
        assert!(
            !shown.contains("ada") && !shown.contains("NEVERSHOWN"),
            "{shown}"
        );
        assert_eq!(book.came_to("gh", id), "in");
        book.check();
        book.checked(Ok(vec![]), 1);
        let view = book.view();
        assert_eq!(view["ended"]["gh"], "in");
        assert!(view["going"].get("gh").is_none(), "the code goes with it");
    }

    #[test]
    fn closing_its_input_cancels_a_sign_in_and_leaves_no_tool_running() {
        let dir = home("cancel", "sleep 60");
        let mut run = launch::signin_of(&dir);
        let mut book = Book::default();
        let id = book.begin("gh").unwrap();
        let mut out = BufReader::new(run.output);
        let mut line = String::new();
        while book.page("gh").is_none() {
            line.clear();
            assert!(
                out.read_line(&mut line).unwrap() > 0,
                "it ended before its page"
            );
            book.said("gh", id, &line);
        }
        let pid = std::fs::read_to_string(dir.join("pid")).unwrap();
        book.cancel("gh");
        drop(run.input);
        let mut rest = String::new();
        out.read_to_string(&mut rest).unwrap();
        for line in rest.lines() {
            book.said("gh", id, line);
        }
        (run.stop)();
        std::fs::remove_dir_all(&dir).unwrap();
        book.check();
        book.checked(Ok(vec![]), 1);
        assert_eq!(book.view()["ended"]["gh"], "cancelled");
        assert!(
            !Path::new("/proc").join(pid.trim()).exists(),
            "gh is still running"
        );
    }
}
