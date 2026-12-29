//! What one tick of the app's file readers costs, as Windows counts it for
//! this process: read operations, other operations (opens, closes, queries,
//! directory listings) and bytes, per call, after one warm-up call.
//! `cargo run --release --example readcost -- <data folder> [calls]`
//! The data folder must be a copy: the fleet reader writes in it, and the last
//! measure puts a wrap-up there and takes it away again.

#![expect(
    clippy::print_stdout,
    reason = "a measurement tool: its report is its output"
)]

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use klepsydra_fleet::watch::unix_now;
use klepsydra_fleet::{ci, health, jobs, queue, scan, watch, whatsnew, wrapup};

#[cfg(windows)]
fn io() -> (u64, u64, u64) {
    use windows_sys::Win32::System::Threading::{
        GetCurrentProcess, GetProcessIoCounters, IO_COUNTERS,
    };
    let mut c: IO_COUNTERS = unsafe { std::mem::zeroed() };
    unsafe { GetProcessIoCounters(GetCurrentProcess(), &mut c) };
    (
        c.ReadOperationCount,
        c.OtherOperationCount,
        c.ReadTransferCount,
    )
}
#[cfg(not(windows))]
fn io() -> (u64, u64, u64) {
    (0, 0, 0)
}

fn measure(name: &str, calls: usize, mut f: impl FnMut()) {
    f();
    let mut us = Vec::with_capacity(calls);
    let a = io();
    for _ in 0..calls {
        let t = Instant::now();
        f();
        us.push(t.elapsed().as_micros());
    }
    let b = io();
    us.sort_unstable();
    let n = calls as u64;
    println!(
        "{name}: reads/call={} other/call={} bytes/call={} median_us={} min_us={} max_us={}",
        (b.0 - a.0) / n,
        (b.1 - a.1) / n,
        (b.2 - a.2) / n,
        us[us.len() / 2],
        us[0],
        us[us.len() - 1]
    );
}

fn main() {
    let mut args = std::env::args().skip(1);
    let dir = PathBuf::from(args.next().expect("data folder"));
    let calls: usize = args.next().map_or(50, |s| s.parse().expect("calls"));
    let fleet = dir.join("fleet");
    let mut fleet_scan = scanner();
    measure("scan", calls, || fleet_scan(&fleet));
    let mut readings = usage();
    measure("usage", calls, || readings(&dir));
    let mut paths = list_paths();
    measure("list paths", calls, || paths(&dir));
    let mut reports = [
        ci::Follower::default(),
        ci::Follower::of(ci::FILE, jobs::github),
        ci::Follower::of(health::FILE, health::view),
    ];
    let mut news = whatsnew::Follower::new(None, whatsnew::Parts::default(), true);
    measure("reports", calls, || {
        for f in &mut reports {
            std::hint::black_box(f.step(&dir, unix_now()));
        }
        std::hint::black_box(news.step(&dir));
    });
    let mut reader = watch::Reader::new(&dir);
    measure("reader step", calls, || {
        std::hint::black_box(reader.step(Duration::ZERO, unix_now));
    });
    // A wrap-up every session has answered.
    let ids: Vec<String> = scan::scan(&fleet)
        .entries
        .iter()
        .map(|e| e.file.session_id.clone())
        .collect();
    let now = unix_now();
    let asked = wrapup::start(&dir, now * 1000, &ids).expect("a wrap-up");
    let folder = dir.join(wrapup::DIR);
    for id in &ids {
        let answer = format!(r#"{{"request":"{}","state":"ready","at":{now}}}"#, asked.id);
        std::fs::write(folder.join(format!("{id}.json")), answer).expect("an answer");
    }
    // Files written within the last 2 s are read at every look.
    std::thread::sleep(Duration::from_secs(3));
    let mut reader = watch::Reader::new(&dir);
    measure("reader step in a wrap-up", calls, || {
        std::hint::black_box(reader.step(Duration::ZERO, unix_now));
    });
    for id in &ids {
        std::fs::remove_file(folder.join(format!("{id}.json"))).expect("the answer goes");
    }
    std::fs::remove_file(folder.join(wrapup::REQUEST)).expect("the request goes");
}

// The three below differ on the build before, where nothing is kept between
// calls (`before.patch`).

fn scanner() -> impl FnMut(&Path) {
    let mut s = scan::Scanner::default();
    move |fleet| {
        std::hint::black_box(s.scan(fleet));
    }
}

fn usage() -> impl FnMut(&Path) {
    let mut r = klepsydra_fleet::usage::Reader::default();
    move |dir| {
        std::hint::black_box(r.read([dir]));
    }
}

/// What the two list threads read to know their files' paths.
fn list_paths() -> impl FnMut(&Path) {
    let mut threads = [queue::Sources::default(), queue::Sources::default()];
    move |dir| {
        let [queue, needs] = &mut threads;
        std::hint::black_box(queue.kept(Some(dir), queue::List::Queue));
        std::hint::black_box(needs.kept(Some(dir), queue::List::Queue));
        std::hint::black_box(needs.kept(Some(dir), queue::List::Needs));
    }
}
