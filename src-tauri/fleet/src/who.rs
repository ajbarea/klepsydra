//! Who each session was, kept in the day log (#678): its name, the face it
//! wore, engine, repo and branch, whether it ran in a pane, and whether it was
//! the orchestrator. The wall's snapshot drops a session ten minutes after it
//! ends and the session file may go later still, so the water clock reads
//! these lines to keep every session's river, character and portrait for the
//! whole 24 hours. The app writes them to `history/wall-<UTC date>.jsonl`,
//! one line when a session first shows or its identity changes, and again on
//! a new UTC day, so the newest day's file always names a live session.

use crate::history::{utc_day, DIR};
use crate::picks::{face_chosen, CAST, ORCHESTRATORS};
use crate::view::{shown_name, Entry, Status, View};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::io::Write;
use std::path::Path;

/// The day log's file name prefix for these lines.
pub const PREFIX: &str = "wall-";
/// The most characters of a name kept.
pub const NAME_CHARS: usize = 120;
/// Past this size a day's file takes no more lines (the hook's own cap is 16 MiB).
const MAX_FILE_BYTES: u64 = 4 << 20;

/// A cast voice key as written, or None.
fn cast(voice: Option<&str>) -> Option<&'static str> {
    let v = voice?;
    CAST.into_iter().find(|k| *k == v)
}

fn name(n: Option<&str>) -> Option<String> {
    let n = n?.trim();
    (!n.is_empty()).then(|| n.chars().take(NAME_CHARS).collect())
}

fn fields(
    name_: Option<String>,
    face: Option<&str>,
    engine: Option<&str>,
    repo: Option<&str>,
    branch: Option<&str>,
    pane: bool,
    orch: bool,
) -> Map<String, Value> {
    let mut m = Map::new();
    if let Some(n) = name_ {
        m.insert("name".into(), n.into());
    }
    if let Some(f) = face {
        m.insert("face".into(), f.into());
    }
    for (k, v) in [("engine", engine), ("repo", repo), ("branch", branch)] {
        if let Some(v) = v.filter(|v| !v.is_empty()) {
            m.insert(k.into(), v.into());
        }
    }
    m.insert("pane".into(), pane.into());
    m.insert("orch".into(), orch.into());
    m
}

/// A live card's identity: the face the wall draws for it (its own cast
/// voice, else its pick, as `identity()` in model.js reads them). `orch` is
/// its file's flag: it ran in the orchestrator's pane.
pub fn of_view(v: &View, orch: bool) -> Map<String, Value> {
    let face = cast(v.voice.as_deref()).or_else(|| cast(v.pick.as_deref()));
    fields(
        name(v.name.as_deref()),
        face,
        v.engine.as_deref(),
        v.place.as_ref().map(|p| p.repo.as_str()),
        v.place.as_ref().and_then(|p| p.branch.as_deref()),
        v.tmux.is_some(),
        orch,
    )
}

/// The identity a session's file and heartbeat alone give, for one the wall no longer shows:
/// an orchestrator wears the face it chose; a worker its own cast voice unless
/// that is an orchestrator's face (which it gave up), else none known.
pub fn of_entry(e: &Entry) -> Map<String, Value> {
    let f = &e.file;
    let face = if f.orchestrator {
        Some(face_chosen(f.orchestrator_face.as_deref()))
    } else {
        cast(f.voice.as_deref()).filter(|v| !ORCHESTRATORS.contains(v))
    };
    fields(
        name(shown_name(e).as_deref()),
        face,
        f.engine.as_deref(),
        f.place.as_ref().map(|p| p.repo.as_str()),
        f.place.as_ref().and_then(|p| p.branch.as_deref()),
        f.tmux.is_some(),
        f.orchestrator,
    )
}

/// What has been written this run: each session's identity and the day it went to.
#[derive(Default)]
pub struct Who {
    written: HashMap<String, (Map<String, Value>, String)>,
}

impl Who {
    /// Write a line for each shown session whose identity is new, changed or
    /// not yet in today's file, and one for each session file the wall no
    /// longer shows that this run has not named yet. Returns the lines
    /// written; a folder or file that is a link, or a full file, takes none.
    pub fn note(&mut self, data_dir: &Path, shown: &[View], entries: &[Entry], now: i64) -> usize {
        let Some(day) = utc_day(now) else { return 0 };
        let mut lines = String::new();
        let mut add = |sid: &str, m: Map<String, Value>, written: &mut HashMap<_, _>| {
            let mut line = json!({ "v": 1, "t": now, "sid": sid, "k": "who" });
            line.as_object_mut().unwrap().extend(m.clone());
            lines.push_str(&line.to_string());
            lines.push('\n');
            written.insert(sid.to_string(), (m, day.clone()));
        };
        let files: HashMap<&str, &Entry> = entries
            .iter()
            .map(|e| (e.file.session_id.as_str(), e))
            .collect();
        for v in shown {
            let file = files.get(v.session_id.as_str()).copied();
            // Once it ends the wall may give its face away (an orchestrator's
            // goes back to the pool): it keeps the identity it had while live.
            if v.status == Status::Ended {
                if !self.written.contains_key(&v.session_id) {
                    add(
                        &v.session_id,
                        file.map_or_else(|| of_view(v, false), of_entry),
                        &mut self.written,
                    );
                }
                continue;
            }
            let m = of_view(v, file.is_some_and(|e| e.file.orchestrator));
            match self.written.get(&v.session_id) {
                Some((was, d)) if *was == m && *d == day => {}
                _ => add(&v.session_id, m, &mut self.written),
            }
        }
        for e in entries {
            let sid = &e.file.session_id;
            if !self.written.contains_key(sid) {
                add(sid, of_entry(e), &mut self.written);
            }
        }
        if lines.is_empty() || !append(data_dir, &day, &lines) {
            return 0;
        }
        lines.lines().count()
    }
}

/// Append `text` to the day's file, unless the folder or file is a link or
/// the file is past its cap. The folder is made when it is missing.
fn append(data_dir: &Path, day: &str, text: &str) -> bool {
    let dir = data_dir.join(DIR);
    let link = |p: &Path| std::fs::symlink_metadata(p).is_ok_and(|m| m.file_type().is_symlink());
    if link(&dir) {
        return false;
    }
    if !dir.is_dir() && std::fs::create_dir_all(&dir).is_err() {
        return false;
    }
    let path = dir.join(format!("{PREFIX}{day}.jsonl"));
    match std::fs::symlink_metadata(&path) {
        Ok(m) if m.file_type().is_symlink() || m.len() > MAX_FILE_BYTES => return false,
        _ => {}
    }
    std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)
        .and_then(|mut f| f.write_all(text.as_bytes()))
        .is_ok()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::session::parse;
    use crate::view::snapshot;

    const NOW: i64 = 1_796_385_400; // 2026-12-04 11:56 UTC
    const SID: &str = "8b2694c3-e12f-4a10-9cc9-5a1f539e353c";
    const W: &str = "11111111-2222-4333-8444-555555555555";

    fn entry(sid: &str, extra: Value, at: i64) -> Entry {
        let mut v = json!({ "v": 1, "session_id": sid, "state": "working", "state_at": at, "started_at": at - 3600 });
        v.as_object_mut()
            .unwrap()
            .extend(extra.as_object().unwrap().clone());
        Entry {
            file: parse(&v.to_string(), sid, at).unwrap(),
            modified: at,
            beat: None,
        }
    }

    fn athena(at: i64, state: &str) -> Entry {
        entry(
            SID,
            json!({ "state": state, "name": "Athena orchestrator handoff from Heph", "voice": "bf_emma",
                    "orchestrator": true, "orchestrator_face": "bf_emma", "engine": "claude",
                    "tmux": { "socket": "/tmp/tmux-1001/klepsydra", "pane": "%5" },
                    "where": { "repo": "fleet-briefing", "branch": "main", "at": at } }),
            at,
        )
    }

    struct Dir(std::path::PathBuf);
    impl Dir {
        fn new(tag: &str) -> Self {
            use std::sync::atomic::{AtomicU32, Ordering};
            static N: AtomicU32 = AtomicU32::new(0);
            let nanos = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map_or(0, |d| d.as_nanos());
            let n = N.fetch_add(1, Ordering::Relaxed);
            let p = std::env::temp_dir().join(format!("klepsydra-who-{tag}-{nanos}-{n}"));
            let _ = std::fs::remove_dir_all(&p);
            std::fs::create_dir_all(&p).unwrap();
            Dir(p)
        }
        fn lines(&self, day: &str) -> Vec<Value> {
            std::fs::read_to_string(self.0.join(DIR).join(format!("{PREFIX}{day}.jsonl")))
                .unwrap_or_default()
                .lines()
                .map(|l| serde_json::from_str(l).unwrap())
                .collect()
        }
    }
    impl Drop for Dir {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn a_file_alone_gives_the_face_its_session_wore() {
        let f = |extra: Value| of_entry(&entry(W, extra, NOW));
        assert_eq!(
            f(json!({ "orchestrator": true, "orchestrator_face": "bf_emma" }))["face"],
            "bf_emma"
        );
        assert_eq!(
            f(json!({ "orchestrator": true, "orchestrator_face": "bf_alice" }))["face"],
            "bf_emma",
            "Athena's old key"
        );
        assert_eq!(
            f(json!({ "orchestrator": true }))["face"],
            "am_michael",
            "Hephaestus by default"
        );
        // A worker keryx gave an orchestrator's voice wore a pick, unknown here.
        assert!(f(json!({ "voice": "bf_emma" })).get("face").is_none());
        assert_eq!(f(json!({ "voice": "af_heart" }))["face"], "af_heart");
        assert!(f(json!({ "voice": "not_a_voice" })).get("face").is_none());
        let m = f(
            json!({ "name": format!("  {}  ", "n".repeat(300)), "tmux": { "socket": "s", "pane": "%1" } }),
        );
        assert_eq!(m["name"].as_str().unwrap().chars().count(), NAME_CHARS);
        assert_eq!(
            (m["pane"].clone(), m["orch"].clone()),
            (json!(true), json!(false))
        );
        assert!(f(json!({ "name": "   " })).get("name").is_none());
        // The heartbeat's name wins, as on the wall's card.
        let mut beat = entry(W, json!({ "name": "file name" }), NOW);
        beat.beat = Some((NOW, Some("Athena orchestrator handoff from Heph".into())));
        assert_eq!(
            of_entry(&beat)["name"],
            "Athena orchestrator handoff from Heph"
        );
    }

    #[test]
    fn a_line_per_new_or_changed_identity_and_again_each_utc_day() {
        let d = Dir::new("note");
        let day = utc_day(NOW).unwrap();
        let mut who = Who::default();
        let entries = vec![
            athena(NOW, "working"),
            entry(W, json!({ "voice": "af_heart" }), NOW),
        ];
        let snap = snapshot(&entries, NOW);
        assert_eq!(who.note(&d.0, &snap.sessions, &entries, NOW), 2);
        let lines = d.lines(&day);
        let a = lines.iter().find(|l| l["sid"] == SID).unwrap();
        assert_eq!(a["k"], "who");
        assert_eq!(
            (a["face"].clone(), a["orch"].clone(), a["pane"].clone()),
            (json!("bf_emma"), json!(true), json!(true))
        );
        assert_eq!(
            (a["repo"].clone(), a["branch"].clone(), a["engine"].clone()),
            (json!("fleet-briefing"), json!("main"), json!("claude"))
        );
        // Nothing changed: nothing written.
        assert_eq!(who.note(&d.0, &snap.sessions, &entries, NOW + 5), 0);
        // A rename is a new line.
        let renamed = vec![
            entry(
                W,
                json!({ "voice": "af_heart", "name": "now named" }),
                NOW + 10,
            ),
            athena(NOW, "working"),
        ];
        assert_eq!(
            who.note(
                &d.0,
                &snapshot(&renamed, NOW + 10).sessions,
                &renamed,
                NOW + 10
            ),
            1
        );
        // A new UTC day names every shown session again, in its own file.
        let later = NOW + 86_400;
        let next = vec![athena(later, "working")];
        assert_eq!(
            who.note(&d.0, &snapshot(&next, later).sessions, &next, later),
            1
        );
        assert_eq!(d.lines(&utc_day(later).unwrap()).len(), 1);
    }

    #[test]
    fn an_ended_session_keeps_the_identity_it_had_while_live() {
        let d = Dir::new("ended");
        let mut who = Who::default();
        let live = vec![athena(NOW, "working")];
        who.note(&d.0, &snapshot(&live, NOW).sessions, &live, NOW);
        // Ended, the wall gives her face back to the pool: the log keeps Athena.
        let ended = vec![athena(NOW + 60, "ended")];
        let shown = snapshot(&ended, NOW + 60).sessions;
        assert_eq!(shown.len(), 1);
        assert_eq!(who.note(&d.0, &shown, &ended, NOW + 60), 0);
        // Seen first already ended (a restart), it is named from its file.
        let mut fresh = Who::default();
        assert_eq!(fresh.note(&d.0, &shown, &ended, NOW + 60), 1);
        let last = d.lines(&utc_day(NOW).unwrap()).pop().unwrap();
        assert_eq!(
            (last["face"].clone(), last["orch"].clone()),
            (json!("bf_emma"), json!(true))
        );
        // Long ended, off the wall but still on disk: named once from its file.
        let mut cold = Who::default();
        assert_eq!(cold.note(&d.0, &[], &ended, NOW + 7200), 1);
        assert_eq!(cold.note(&d.0, &[], &ended, NOW + 7300), 0);
    }

    #[test]
    fn a_linked_history_folder_or_file_takes_nothing() {
        let d = Dir::new("link");
        let elsewhere = Dir::new("elsewhere");
        let entries = vec![athena(NOW, "working")];
        let snap = snapshot(&entries, NOW);
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(&elsewhere.0, d.0.join(DIR)).unwrap();
            assert_eq!(Who::default().note(&d.0, &snap.sessions, &entries, NOW), 0);
            assert!(std::fs::read_dir(&elsewhere.0).unwrap().next().is_none());
            std::fs::remove_file(d.0.join(DIR)).unwrap();
            std::fs::create_dir(d.0.join(DIR)).unwrap();
            let target = elsewhere.0.join("t.jsonl");
            std::fs::write(&target, "").unwrap();
            std::os::unix::fs::symlink(
                &target,
                d.0.join(DIR)
                    .join(format!("{PREFIX}{}.jsonl", utc_day(NOW).unwrap())),
            )
            .unwrap();
            assert_eq!(Who::default().note(&d.0, &snap.sessions, &entries, NOW), 0);
            assert_eq!(std::fs::read_to_string(&target).unwrap(), "");
        }
    }
}
