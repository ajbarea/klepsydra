//! The app's log: plain lines on stderr and JSON lines in `<data dir>/logs/
//! klepsydra.log`, which rotates. One file holds both sides: the Rust code
//! and the fleet crate log through the `log` crate, the webviews through
//! tauri-plugin-log's `log` command (src/log.js).

use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::time::Instant;

use klepsydra_fleet::last_run::{self, Ended, LastRun};
use klepsydra_fleet::logfmt::{self, Kv, Stderr, DEFAULT_LEVEL, LEVEL_ENV};
use klepsydra_fleet::whatsnew;
use log::{Level, LevelFilter, Log, Metadata, Record};
use tauri::Manager;
use tauri_plugin_log::{Builder, RotationStrategy, Target, TargetKind};

/// Largest a log file grows before it rotates: about 5,000 lines.
pub const MAX_FILE_BYTES: u128 = 1024 * 1024;
/// Rotated files kept beside the active one, so the logs stay under 5 MiB.
pub const KEEP_ROTATED: usize = 4;
/// The log file's name, without `.log`.
const FILE_NAME: &str = "klepsydra";

/// Where the log file goes: `logs` in the data dir, which by default is the
/// same folder as Tauri's LogDir on Windows and Linux, and follows
/// `KLEPSYDRA_DIR`, so a test copy never writes into the installed app's log.
fn folder(app: &tauri::AppHandle) -> Option<PathBuf> {
    crate::klepsydra_dir(app)
        .map(|d| d.join("logs"))
        .or_else(|| app.path().app_log_dir().ok())
}

/// The tray's "Open logs folder". Nothing is logged yet on a first run, so
/// the folder is made first.
pub fn open_folder(app: &tauri::AppHandle) -> Result<(), String> {
    let dir = folder(app).ok_or("klepsydra has no data folder")?;
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    crate::launch::open_dir(&dir)
}

/// The plugin's rotating file alone. Its format is the dispatch's own, the
/// first formatter a record meets: fern rebuilds the record for the next
/// one without its key-values, which would drop `session_id`. The UTC
/// timezone, the default, names rotated files; setting it would replace
/// this format. `Tee` holds the level.
fn file_builder(path: PathBuf) -> Builder {
    Builder::new()
        .clear_targets()
        .level(LevelFilter::Trace)
        .max_file_size(MAX_FILE_BYTES)
        .rotation_strategy(RotationStrategy::KeepSome(KEEP_ROTATED))
        .format(|out, message, record| {
            out.finish(format_args!("{}", logfmt::json_line(message, record)))
        })
        .target(Target::new(TargetKind::Folder {
            path,
            file_name: Some(FILE_NAME.into()),
        }))
}

/// Every record to the log file and, as a plain line, to stderr.
struct Tee {
    file: Box<dyn Log>,
    /// The least level the file takes; a run's first and last line always go in.
    level: LevelFilter,
    stderr: Stderr,
}

impl Log for Tee {
    fn enabled(&self, metadata: &Metadata) -> bool {
        metadata.level() <= self.level
    }

    fn log(&self, record: &Record) {
        if record.level() <= self.level || logfmt::of_the_run(record) {
            self.file.log(record);
        }
        self.stderr.log(record);
    }

    fn flush(&self) {
        self.file.flush();
    }
}

/// Start logging, first thing in setup. A log file that cannot be opened
/// leaves stderr alone and says why, rather than stopping the app.
pub fn start(app: &tauri::AppHandle) {
    let (level, bad_level) = match logfmt::level(std::env::var(LEVEL_ENV).ok().as_deref()) {
        Ok(l) => (l, None),
        Err(e) => (DEFAULT_LEVEL, Some(e)),
    };
    let version = app.package_info().version.to_string();
    logfmt::begin(&whatsnew::version(&version, crate::whatsnew::BUILT));
    BEGAN.get_or_init(Instant::now);
    let dir = folder(app);
    // Before the plugin opens the file, which this run's lines then follow.
    let last = dir.as_deref().map(|d| last_run::read(d, FILE_NAME));
    let split = dir
        .clone()
        .ok_or_else(|| "klepsydra has no data folder".to_owned())
        .and_then(|d| file_builder(d).split(app).map_err(|e| e.to_string()));
    let (plugin, logger, file_error): (_, Box<dyn Log>, _) = match split {
        Ok((plugin, _, file)) => (
            plugin,
            Box::new(Tee {
                file,
                level,
                stderr: Stderr(level),
            }),
            None,
        ),
        // The plugin still serves the webviews' `log` command, into stderr.
        Err(e) => (
            Builder::new().skip_logger().build(),
            Box::new(Stderr(level)),
            Some(e),
        ),
    };
    if log::set_boxed_logger(logger).is_ok() {
        log::set_max_level(level);
    }
    let path = dir.map(|d| d.join(format!("{FILE_NAME}.log")));
    let written = path.as_deref().filter(|_| file_error.is_none());
    say_started(
        &version,
        level,
        written,
        crate::klepsydra_dir(app).as_deref(),
        last,
    );
    if let Err(e) = app.plugin(plugin) {
        log::error!(
            event = "klepsydra.log.no_page_command";
            "the webviews' log command is not registered, so their lines reach only their console: {e}"
        );
    }
    if let Some(e) = file_error {
        let path = path.unwrap_or_default();
        log::warn!(event = "klepsydra.log.no_file"; "no log file at {}, so lines go to stderr only: {e}", path.display());
    }
    if let Some(e) = bad_level {
        log::warn!(event = "klepsydra.log.bad_level"; "{e}");
    }
    log_panics();
}

/// When this run began, for its last line.
static BEGAN: OnceLock<Instant> = OnceLock::new();

/// This run's first line: what runs, where its files are, and how the last run
/// ended.
fn say_started(
    version: &str,
    level: LevelFilter,
    file: Option<&Path>,
    data: Option<&Path>,
    last: Option<std::io::Result<Option<LastRun>>>,
) {
    let shown = |p: Option<&Path>| p.map_or("none".into(), |p| p.display().to_string());
    let (file, data) = (shown(file), shown(data));
    let unread;
    let mut kv: Vec<(&str, Kv)> = vec![
        ("platform", std::env::consts::OS.into()),
        ("log_level", level.as_str().into()),
        ("log_file", file.as_str().into()),
        ("data_dir", data.as_str().into()),
    ];
    let (state, words) = match &last {
        None | Some(Ok(None)) => ("none", "no earlier run is on record"),
        Some(Ok(Some(run))) => {
            kv.push(("last_line_at", run.at.as_str().into()));
            for (name, value) in [
                ("last_event", &run.event),
                ("last_run_id", &run.run_id),
                ("last_version", &run.version),
            ] {
                kv.extend(value.as_deref().map(|v| (name, v.into())));
            }
            match run.ended {
                Ended::Closed => ("closed", "the last run closed normally"),
                Ended::NotClosed => (
                    "not_closed",
                    "the last run did not close: it crashed, was killed, went down with the PC or is still running",
                ),
            }
        }
        Some(Err(e)) => {
            unread = e.to_string();
            kv.push(("last_run_error", unread.as_str().into()));
            ("unreadable", "how the last run ended could not be read")
        }
    };
    kv.push(("last_run", state.into()));
    let level = match state {
        "closed" | "none" => Level::Info,
        _ => Level::Warn,
    };
    logfmt::event(
        level,
        module_path!(),
        logfmt::START,
        &kv,
        format_args!("klepsydra {version} started; {words}"),
    );
}

/// This run's last line, as the app quits. The doctor reads its target and its
/// first words, and takes a wall that no longer answers for one that was quit
/// (fleet/doctor.sh, `app_quit_at`).
pub fn stop() {
    let ran = BEGAN.get().map_or_else(Default::default, Instant::elapsed);
    logfmt::event(
        Level::Info,
        logfmt::SERVICE,
        logfmt::STOP,
        &[("duration_ms", logfmt::ms(ran).into())],
        format_args!("{QUIT}"),
    );
    log::logger().flush();
}

const QUIT: &str = "klepsydra quitting: the phone wall and the gauge stop with it";

/// A panic's own words. A payload that is neither text type (`panic_any`) says
/// so rather than going unnamed.
fn panic_said(payload: &(dyn std::any::Any + Send)) -> &str {
    payload
        .downcast_ref::<&str>()
        .copied()
        .or_else(|| payload.downcast_ref::<String>().map(String::as_str))
        .unwrap_or("a payload that is not text")
}

/// The line for a panic: what it said, in which thread, and where.
fn say_panicked(
    payload: &(dyn std::any::Any + Send),
    at: Option<&std::panic::Location>,
    stack: &std::backtrace::Backtrace,
) {
    let what = panic_said(payload);
    let thread = std::thread::current();
    let stack =
        (stack.status() == std::backtrace::BacktraceStatus::Captured).then(|| stack.to_string());
    let mut kv: Vec<(&str, Kv)> = vec![
        ("exception.type", "panic".into()),
        ("exception.message", what.into()),
        ("thread", thread.name().unwrap_or("unnamed").into()),
    ];
    if let Some(l) = at {
        kv.push(("code.file.path", l.file().into()));
        kv.push(("code.line.number", l.line().into()));
    }
    kv.extend(stack.as_deref().map(|s| ("exception.stacktrace", s.into())));
    let place = at.map_or(String::new(), |l| format!(" at {}:{}", l.file(), l.line()));
    logfmt::event(
        Level::Error,
        "klepsydra::panic",
        "exception",
        &kv,
        format_args!("panic{place}: {what}"),
    );
}

/// A panic reaches the log file before the app goes down, so an exit the log
/// never explained is a kill, not a crash. The default hook still runs.
fn log_panics() {
    let earlier = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        // Empty unless RUST_BACKTRACE asks for one: a release build has no names for its frames.
        let stack = std::backtrace::Backtrace::capture();
        say_panicked(info.payload(), info.location(), &stack);
        log::logger().flush();
        earlier(info);
    }));
}

/// The log lines of this process's tests, in place of a file.
#[cfg(test)]
pub(crate) mod captured {
    use std::sync::{Mutex, Once};

    use klepsydra_fleet::logfmt;
    use serde_json::Value;

    static LINES: Mutex<Vec<Value>> = Mutex::new(Vec::new());

    struct Keep;
    impl log::Log for Keep {
        fn enabled(&self, _: &log::Metadata) -> bool {
            true
        }
        fn log(&self, r: &log::Record) {
            if let Ok(v) = serde_json::from_str(&logfmt::json_line(r.args(), r)) {
                LINES.lock().unwrap_or_else(|e| e.into_inner()).push(v);
            }
        }
        fn flush(&self) {}
    }

    /// Start keeping lines; once per process, whichever test asks first.
    pub fn start() {
        static ONCE: Once = Once::new();
        ONCE.call_once(|| {
            log::set_logger(&Keep).expect("no other logger in the tests");
            log::set_max_level(log::LevelFilter::Trace);
        });
    }

    /// The lines kept so far whose field `key` is `value`.
    pub fn with(key: &str, value: &str) -> Vec<Value> {
        let lines = LINES.lock().unwrap_or_else(|e| e.into_inner());
        lines.iter().filter(|v| v[key] == value).cloned().collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    #[test]
    fn a_panic_line_names_the_message_the_thread_and_the_place() {
        captured::start();
        let at = std::panic::Location::caller();
        let none = std::backtrace::Backtrace::disabled();
        say_panicked(&"index 7 out of range", Some(at), &none);
        let v = &captured::with("exception.message", "index 7 out of range")[0];
        assert_eq!(
            (&v["event"], &v["level"]),
            (&"exception".into(), &"ERROR".into())
        );
        assert_eq!(v["exception.type"], "panic");
        assert_eq!(v["code.file.path"], at.file());
        assert_eq!(v["code.line.number"], at.line());
        assert_eq!(
            v["message"],
            format!("panic at {}:{}: index 7 out of range", at.file(), at.line())
        );
        assert!(v.get("exception.stacktrace").is_none(), "{v}");
        assert_eq!(panic_said(&String::from("owned")), "owned");
        assert_eq!(panic_said(&42_u8), "a payload that is not text");
    }

    #[test]
    fn the_first_line_says_how_the_last_run_ended() {
        captured::start();
        let of = |ended, run: &str| LastRun {
            ended,
            at: "2026-12-23T00:00:00.000Z".into(),
            event: Some("klepsydra.x".into()),
            run_id: Some(run.into()),
            version: None,
        };
        let started = |file: &str, last| {
            say_started(
                "0.1.0",
                LevelFilter::Info,
                Some(Path::new(file)),
                None,
                last,
            );
            captured::with("log_file", file).remove(0)
        };
        let v = started("t1", Some(Ok(Some(of(Ended::Closed, "a1")))));
        assert_eq!(
            (&v["event"], &v["level"]),
            (&"process.start".into(), &"INFO".into())
        );
        assert_eq!(
            (&v["last_run"], &v["last_run_id"]),
            (&"closed".into(), &"a1".into())
        );
        assert!(v.get("last_version").is_none(), "{v}");
        let v = started("t2", Some(Ok(Some(of(Ended::NotClosed, "a2")))));
        assert_eq!(
            (&v["last_run"], &v["level"]),
            (&"not_closed".into(), &"WARN".into())
        );
        assert_eq!(v["last_event"], "klepsydra.x");
        let v = started("t3", Some(Ok(None)));
        assert_eq!(
            (&v["last_run"], &v["level"]),
            (&"none".into(), &"INFO".into())
        );
        let v = started("t4", Some(Err(std::io::Error::other("locked"))));
        assert_eq!(
            (&v["last_run"], &v["last_run_error"]),
            (&"unreadable".into(), &"locked".into())
        );
    }

    /// The doctor tells a wall that was quit from one that is broken by the
    /// log's last line.
    #[test]
    fn the_last_line_is_the_one_the_doctor_looks_for() {
        captured::start();
        stop();
        let lines = captured::with("event", logfmt::STOP);
        let v = lines.last().unwrap();
        assert!(v["duration_ms"].is_number(), "{v}");
        let doctor = include_str!("../../fleet/doctor.sh");
        assert!(doctor.contains(&format!("select(.target == {}", v["target"])));
        let after = doctor.split_once(".message | startswith(\"").unwrap().1;
        let words = after.split_once('"').unwrap().0;
        assert!(v["message"].as_str().unwrap().starts_with(words), "{v}");
    }

    /// The app's own logger on the plugin's own file: JSON lines at the level
    /// asked for, and a run's first and last line at any.
    #[test]
    fn the_log_file_keeps_its_level_and_always_a_runs_first_and_last_line() {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("klepsydra-log-{nanos}"));
        let app = tauri::test::mock_app();
        let (_, _, file) = file_builder(dir.clone()).split(app.handle()).unwrap();
        let tee = Tee {
            file,
            level: LevelFilter::Warn,
            stderr: Stderr(LevelFilter::Off),
        };
        let log = |level, event: &str, said: &str| {
            let kv: &[(&str, &str)] = &[("event", event), ("session_id", "0b1e5b4e")];
            tee.log(
                &Record::builder()
                    .level(level)
                    .target("klepsydra::fleet")
                    .key_values(&kv)
                    .args(format_args!("{said}"))
                    .build(),
            );
        };
        log(Level::Info, logfmt::START, "started");
        log(Level::Info, "klepsydra.x", "below the level");
        log(Level::Warn, "klepsydra.y", "skipped x.json: malformed");
        log(Level::Info, logfmt::STOP, "quitting");
        tee.flush();
        let text = std::fs::read_to_string(dir.join("klepsydra.log")).unwrap();
        let run = last_run::read(&dir, FILE_NAME).unwrap().unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        let lines: Vec<Value> = text
            .lines()
            .map(|l| serde_json::from_str(l).unwrap())
            .collect();
        let events: Vec<&Value> = lines.iter().map(|v| &v["event"]).collect();
        assert_eq!(
            events,
            ["process.start", "klepsydra.y", "process.stop"],
            "{text}"
        );
        assert_eq!(lines[1]["message"], "skipped x.json: malformed", "{text}");
        assert_eq!(lines[1]["level"], "WARN");
        assert_eq!(lines[1]["target"], "klepsydra::fleet");
        assert_eq!(lines[1]["session_id"], "0b1e5b4e", "{text}");
        assert_eq!(run.ended, Ended::Closed);
        assert_eq!(run.run_id.as_deref(), lines[2]["run_id"].as_str());
    }
}
