//! How the app's last run ended, read from its own log before this run writes
//! to it: a run that closed left its stop line, one that crashed, was killed
//! or went down with the PC did not.

use std::fs::{File, OpenOptions};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

use serde_json::Value;

use crate::logfmt::{SERVICE, START, STOP};

/// How much of the log's end is read: the longest line twice over. The stop
/// line is a run's last but for a few from threads still ending.
const TAIL: u64 = 256 * 1024;
/// How a version from before run ids said it closed and that it started.
const OLD_STOP: &str = "klepsydra quitting";
const OLD_START: &str = " logging at ";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Ended {
    Closed,
    NotClosed,
}

/// The last run that left a line.
#[derive(Debug, PartialEq)]
pub struct LastRun {
    pub ended: Ended,
    /// Its last line's time, and that line's event when it has one.
    pub at: String,
    pub event: Option<String>,
    /// None when a version from before them wrote it.
    pub run_id: Option<String>,
    pub version: Option<String>,
}

/// The last run in `<dir>/<name>.log`, or in the newest file rotated from it
/// when that holds no line; None when no log does. A last line cut short is
/// closed off, so the next one starts on a line of its own.
pub fn read(dir: &Path, name: &str) -> std::io::Result<Option<LastRun>> {
    let mut found = match tail(&dir.join(format!("{name}.log"))) {
        Ok(text) => last(&text),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
        Err(e) => return Err(e),
    };
    if found.is_none() {
        if let Some(path) = newest_rotated(dir, name)? {
            found = last(&tail(&path)?);
        }
    }
    Ok(found)
}

/// The last `TAIL` bytes of `path`. The line they start in is cut, so it reads
/// as no JSON and is passed over.
fn tail(path: &Path) -> std::io::Result<String> {
    let mut f = File::open(path)?;
    let from = f.metadata()?.len().saturating_sub(TAIL);
    f.seek(SeekFrom::Start(from))?;
    let mut bytes = Vec::new();
    f.read_to_end(&mut bytes)?;
    if !matches!(bytes.last(), None | Some(b'\n')) {
        OpenOptions::new()
            .append(true)
            .open(path)?
            .write_all(b"\n")?;
    }
    Ok(String::from_utf8_lossy(&bytes).into_owned())
}

/// The log plugin names a rotated file by its date, so the last by name is the
/// newest.
fn newest_rotated(dir: &Path, name: &str) -> std::io::Result<Option<PathBuf>> {
    let ours = |p: &PathBuf| {
        p.file_name().and_then(|n| n.to_str()).is_some_and(|n| {
            n.strip_prefix(name).is_some_and(|n| n.starts_with('_')) && n.ends_with(".log")
        })
    };
    match std::fs::read_dir(dir) {
        Ok(entries) => Ok(entries
            .filter_map(|e| Some(e.ok()?.path()))
            .filter(ours)
            .max()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e),
    }
}

/// The run of the last line in `text`, and whether it stopped.
fn last(text: &str) -> Option<LastRun> {
    let mut lines = text
        .lines()
        .rev()
        .filter_map(|l| serde_json::from_str::<Value>(l).ok())
        .filter(|v| v["ts"].is_string());
    let end = lines.next()?;
    let word = |k: &str| end[k].as_str().map(str::to_owned);
    let mut run = LastRun {
        ended: Ended::NotClosed,
        at: word("ts")?,
        event: word("event"),
        run_id: word("run_id"),
        version: word("version"),
    };
    for v in std::iter::once(end.clone()).chain(lines) {
        if v["run_id"] != end["run_id"] {
            break;
        }
        let said = v["message"].as_str().unwrap_or("");
        let old = run.run_id.is_none();
        if v["event"] == STOP || (old && v["target"] == SERVICE && said.starts_with(OLD_STOP)) {
            run.ended = Ended::Closed;
            break;
        }
        if v["event"] == START || (old && said.starts_with(SERVICE) && said.contains(OLD_START)) {
            break;
        }
    }
    Some(run)
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Dir(PathBuf);

    impl Dir {
        fn new(tag: &str) -> Self {
            let name = format!("klepsydra-last-run-{tag}-{}", std::process::id());
            let dir = std::env::temp_dir().join(name);
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(&dir).unwrap();
            Self(dir)
        }

        fn write(&self, name: &str, text: &str) {
            std::fs::write(self.0.join(name), text).unwrap();
        }

        fn read(&self) -> Option<LastRun> {
            read(&self.0, "klepsydra").unwrap()
        }
    }

    impl Drop for Dir {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn line(run: &str, event: &str, at: u32) -> String {
        format!(
            "{{\"ts\":\"2026-12-23T00:00:{at:02}.000Z\",\"target\":\"klepsydra\",\"event\":\"{event}\",\
             \"message\":\"m\",\"version\":\"0.1.0+abc\",\"run_id\":\"{run}\"}}\n"
        )
    }

    fn old(target: &str, message: &str) -> String {
        format!("{{\"ts\":\"2026-12-22T00:00:00.000Z\",\"level\":\"INFO\",\"target\":\"{target}\",\"message\":\"{message}\"}}\n")
    }

    fn ended(d: &Dir) -> Option<Ended> {
        d.read().map(|r| r.ended)
    }

    #[test]
    fn a_run_with_its_stop_line_closed_even_when_a_thread_still_logged_after_it() {
        let d = Dir::new("closed");
        assert_eq!(d.read(), None, "no log yet");
        d.write("klepsydra.log", "");
        assert_eq!(d.read(), None, "an empty log");
        let run = line("a1", START, 1) + &line("a1", "klepsydra.x", 2) + &line("a1", STOP, 3);
        d.write("klepsydra.log", &run);
        assert_eq!(
            d.read(),
            Some(LastRun {
                ended: Ended::Closed,
                at: "2026-12-23T00:00:03.000Z".into(),
                event: Some(STOP.into()),
                run_id: Some("a1".into()),
                version: Some("0.1.0+abc".into()),
            })
        );
        d.write("klepsydra.log", &(run + &line("a1", "klepsydra.x", 4)));
        assert_eq!(ended(&d), Some(Ended::Closed));
    }

    #[test]
    fn a_run_without_a_stop_line_did_not_close_though_the_one_before_it_did() {
        let d = Dir::new("killed");
        let before = line("a1", START, 1) + &line("a1", STOP, 2);
        d.write("klepsydra.log", &(before.clone() + &line("a2", START, 3)));
        assert_eq!(ended(&d), Some(Ended::NotClosed));
        // The run's start line may have gone with a rotated file.
        d.write("klepsydra.log", &(before + &line("a2", "klepsydra.x", 4)));
        let run = d.read().unwrap();
        assert_eq!(
            (run.ended, run.run_id.as_deref()),
            (Ended::NotClosed, Some("a2"))
        );
        assert_eq!(run.event.as_deref(), Some("klepsydra.x"));
    }

    #[test]
    fn a_line_cut_short_by_a_crash_is_closed_off_and_passed_over() {
        let d = Dir::new("cut");
        d.write("klepsydra.log", &(line("a1", START, 1) + "{\"ts\":\"2026"));
        let run = d.read().unwrap();
        assert_eq!(
            (run.ended, run.event.as_deref()),
            (Ended::NotClosed, Some(START))
        );
        let text = std::fs::read_to_string(d.0.join("klepsydra.log")).unwrap();
        assert!(text.ends_with("{\"ts\":\"2026\n"), "{text}");
    }

    #[test]
    fn the_newest_rotated_file_is_read_when_the_log_holds_no_line() {
        let d = Dir::new("rotated");
        d.write("klepsydra_2026-12-21_10-00-00.log", &line("a1", START, 1));
        d.write("klepsydra_2026-12-22_10-00-00.log", &line("a2", STOP, 1));
        d.write("klepsydra-other.log", &line("a3", START, 1));
        assert_eq!(d.read().unwrap().run_id.as_deref(), Some("a2"));
        d.write("klepsydra.log", "");
        assert_eq!(d.read().unwrap().run_id.as_deref(), Some("a2"));
        d.write("klepsydra.log", &line("a4", START, 2));
        assert_eq!(d.read().unwrap().run_id.as_deref(), Some("a4"));
    }

    #[test]
    fn a_log_from_before_run_ids_says_it_closed_by_its_quit_line() {
        let d = Dir::new("old");
        let begun = old(
            "klepsydra::logging",
            "klepsydra 0.1.0 logging at info to /x",
        );
        let quit = old(
            "klepsydra",
            "klepsydra quitting: the phone wall and the gauge stop with it",
        );
        let web = old("webview", "klepsydra quitting, said a page");
        d.write("klepsydra.log", &(begun.clone() + &quit));
        assert_eq!(ended(&d), Some(Ended::Closed));
        d.write("klepsydra.log", &(quit + &begun + &web));
        assert_eq!(ended(&d), Some(Ended::NotClosed));
    }

    #[test]
    fn only_whole_lines_of_a_long_logs_end_are_read() {
        let d = Dir::new("long");
        let mut text = line("a1", STOP, 1);
        while text.len() < 3 * TAIL as usize {
            text += &line("a2", "klepsydra.x", 2);
        }
        d.write("klepsydra.log", &text);
        assert_eq!(ended(&d), Some(Ended::NotClosed));
        assert_eq!(
            std::fs::read_to_string(d.0.join("klepsydra.log")).unwrap(),
            text
        );
        d.write("klepsydra.log", &(text + &line("a2", STOP, 3)));
        assert_eq!(ended(&d), Some(Ended::Closed));
    }
}
