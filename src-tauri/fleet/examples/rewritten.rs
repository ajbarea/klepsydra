//! What the app's readers see of files another system rewrites: for each line
//! on stdin, one look at the data folder through readers held from the start,
//! as the app holds them, and one line out. For
//! `docs/perf/2026-11-19-readers/wslrewrite.sh`, which writes from WSL while
//! this runs natively on Windows.
//! `cargo run --release --example rewritten -- <data folder>`

#![expect(
    clippy::print_stdout,
    reason = "a measurement tool: its report is its output"
)]

use std::io::{BufRead, Write};
use std::path::PathBuf;

use klepsydra_fleet::{bounded, scan, usage};

fn main() {
    let dir = PathBuf::from(std::env::args().nth(1).expect("data folder"));
    let mut fleet = scan::Scanner::default();
    let mut readings = usage::Reader::default();
    let mut list = bounded::Follow::default();
    let mut text = String::new();
    for line in std::io::stdin().lock().lines() {
        if line.is_err() {
            break;
        }
        let prompt = fleet
            .scan(&dir.join("fleet"))
            .entries
            .first()
            .and_then(|e| e.file.prompt.as_ref().map(|p| p.text.clone()));
        let gauge = readings
            .read([&dir])
            .first()
            .map(|r| r["windows"]["five_hour"]["used_percentage"].to_string());
        let handed = list.look(&dir.join("list.md"), 1024);
        let opened = handed.is_some();
        if let Some(Ok(t)) = handed {
            text = t.trim().to_owned();
        }
        println!(
            "session={} gauge={} list={text} opened={},{},{}",
            prompt.unwrap_or_default(),
            gauge.unwrap_or_default(),
            fleet.reads(),
            readings.reads(),
            u8::from(opened)
        );
        std::io::stdout().flush().expect("stdout");
    }
}
