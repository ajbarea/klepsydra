//! Run the phone wall server alone, without the overlay, for a live check
//! or the browser suite: `cargo run -p klepsydra-fleet --example phone --
//! <frontend-dir> <snapshot.json> [port]`. Serves the frontend from disk, as
//! the app serves its bundle, and the snapshot with its times moved up to now
//! (by its `at`, as the wall's ?demo does), again each time the file changes.
//! Port 0, the default, picks a free one. Prints the bound address, and logs
//! to stderr at `KLEPSYDRA_LOG`'s level (info by default). With
//! `KLEPSYDRA_DIR` set, reply clips come from its `replies/`, the usage
//! gauges from its `accounts/`, the character theme, palette and density from its `prefs.json`,
//! the CI watch from its `ci.json`, fleet health from its `fleet-health.json`, what's new from its `whatsnew.json` and
//! `installed.json` (as an app that holds main as of `KLEPSYDRA_BUILT_AT`) and the Timeline from its `day.json` (the app's
//! day view, served as is), read again each time they change, as the app
//! reads them.

use std::net::{Ipv4Addr, SocketAddrV4};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, SystemTime};

use klepsydra_fleet::phone::{asset_type, Assets, Clips, Messages, Server, Usage};
use klepsydra_fleet::watch::unix_now;
use klepsydra_fleet::{palette, theme};
use serde_json::Value;

/// The snapshot's times, as the wall's ?demo shifts them (feed.js TIMES).
const TIMES: [&str; 11] = [
    "status_at",
    "active_at",
    "updated_at",
    "quiet_since",
    "at",
    "started_at",
    "ends_at",
    "until",
    "settled_at",
    "turn_at",
    "reply_at",
];

fn shifted(v: &mut Value, by: i64) {
    match v {
        Value::Object(m) => {
            for (k, x) in m.iter_mut() {
                match x.as_i64() {
                    Some(t) if TIMES.contains(&k.as_str()) => *x = Value::from(t + by),
                    _ => shifted(x, by),
                }
            }
        }
        Value::Array(a) => a.iter_mut().for_each(|x| shifted(x, by)),
        _ => {}
    }
}

fn load(path: &PathBuf) -> Option<Value> {
    let mut v: Value = serde_json::from_str(&std::fs::read_to_string(path).ok()?).ok()?;
    if let Some(at) = v.get("at").and_then(Value::as_i64) {
        if let Some(m) = v.as_object_mut() {
            m.remove("at");
        }
        shifted(&mut v, unix_now() - at);
    }
    Some(v)
}

#[expect(
    clippy::print_stdout,
    clippy::print_stderr,
    reason = "a command's usage text and the bound address the browser suite reads"
)]
fn main() {
    klepsydra_fleet::logfmt::to_stderr();
    let mut args = std::env::args().skip(1);
    let (Some(root), Some(snapshot)) = (args.next(), args.next()) else {
        eprintln!("usage: phone <frontend-dir> <snapshot.json> [port]");
        return;
    };
    let port: u16 = args.next().and_then(|p| p.parse().ok()).unwrap_or(0);
    let root = PathBuf::from(root);
    let assets: Assets = Arc::new(move |path: &str| {
        asset_type(path)?;
        std::fs::read(root.join(path)).ok()
    });
    let dir = std::env::var_os("KLEPSYDRA_DIR").map(PathBuf::from);
    let clips: Clips = match dir.clone() {
        Some(dir) => Arc::new(move |id: &str, at| klepsydra_fleet::reply::read(&dir, id, at)),
        None => Arc::new(|_, _| None),
    };
    let messages: Messages = match dir.clone() {
        Some(dir) => Arc::new(move |id: &str| klepsydra_fleet::reply::message(&dir, id)),
        None => Arc::new(|_| None),
    };
    let prefs = dir.as_ref().map(|d| d.join("prefs.json"));
    let day = dir.as_ref().map(|d| d.join("day.json"));
    let ci_dir = dir.clone();
    let mut ci = klepsydra_fleet::ci::Follower::default();
    let mut health = klepsydra_fleet::ci::Follower::of(
        klepsydra_fleet::health::FILE,
        klepsydra_fleet::health::view,
    );
    let mut whatsnew = {
        use klepsydra_fleet::whatsnew::{Follower, Parts};
        let saved: Value = prefs
            .as_ref()
            .and_then(|p| std::fs::read_to_string(p).ok())
            .and_then(|t| serde_json::from_str(&t).ok())
            .unwrap_or_default();
        let built = std::env::var("KLEPSYDRA_BUILT_AT").ok();
        Follower::new(
            built.and_then(|t| t.parse().ok()),
            Parts::of(&saved["whatsnew_seen"]),
            saved["whatsnew_mark"] != false,
        )
    };
    let usage: Option<Usage> = dir.map(|dir| {
        let reader = std::sync::Mutex::new(klepsydra_fleet::usage::Reader::default());
        let read: Usage = Arc::new(move || {
            let mut r = reader
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            let mut readings = r.read([&dir]);
            drop(r);
            let saved = klepsydra_fleet::prefs::read_at(&dir.join("prefs.json"));
            klepsydra_fleet::hidden::mark(
                &mut readings,
                &klepsydra_fleet::hidden::of(saved.as_ref()),
            );
            readings
        });
        read
    });
    let addr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, port);
    let server = match Server::spawn(addr, assets, clips, messages, usage) {
        Ok(s) => s,
        Err(e) => {
            log::error!(event = "klepsydra.phone.not_started"; "no phone wall on {addr}: {e}");
            return;
        }
    };
    println!("listening on {}", server.addr());
    let snapshot = PathBuf::from(snapshot);
    let mut seen: Option<SystemTime> = None;
    let mut theme_seen: Option<SystemTime> = None;
    let mut day_seen: Option<SystemTime> = None;
    loop {
        if let Some(prefs) = &prefs {
            let changed = std::fs::metadata(prefs).and_then(|m| m.modified()).ok();
            if changed != theme_seen {
                theme_seen = changed;
                let saved = std::fs::read_to_string(prefs)
                    .ok()
                    .and_then(|t| serde_json::from_str::<Value>(&t).ok());
                let saved = saved.as_ref().and_then(Value::as_object);
                server.set_theme(theme::of(saved));
                server.set_palette(Value::from(palette::of(saved)));
                let density = saved.and_then(|p| p.get("wall_density")?.as_str());
                server.set_density(density.unwrap_or("auto"));
                let motion = saved.and_then(|p| p.get("character_motion")?.as_bool());
                server.set_motion(motion.unwrap_or(true));
            }
        }
        if let Some(day) = &day {
            let changed = std::fs::metadata(day).and_then(|m| m.modified()).ok();
            if changed != day_seen {
                day_seen = changed;
                let view = std::fs::read_to_string(day)
                    .ok()
                    .and_then(|t| serde_json::from_str::<Value>(&t).ok());
                if let Some(view) = view {
                    server.set_day(&view);
                }
            }
        }
        if let Some(view) = ci_dir.as_ref().and_then(|d| ci.step(d, unix_now())) {
            server.set_ci(&view);
        }
        if let Some(view) = ci_dir.as_ref().and_then(|d| health.step(d, unix_now())) {
            server.set_health(&view);
        }
        if let Some(view) = ci_dir.as_ref().and_then(|d| whatsnew.step(d)) {
            server.set_whatsnew(&view);
        }
        let changed = std::fs::metadata(&snapshot).and_then(|m| m.modified()).ok();
        if changed != seen {
            seen = changed;
            if let Some(v) = load(&snapshot) {
                server.publish(&v);
            }
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}
