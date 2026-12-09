//! Who each session was, kept in the day log (#678): its name, the face it
//! wore, engine, repo and branch, whether it ran in a pane, and whether it was
//! the orchestrator. The wall's snapshot drops a session ten minutes after it
//! ends and the session file may go later still, so the water clock reads
//! these lines to keep every session's river, character and portrait for the
//! whole 24 hours. The app writes them to `history/wall-<UTC date>.jsonl`:
//! a line for every session with a card or a file whenever today's file does
//! not name it yet or its identity changed, so both days the view reads name
//! every such session.

use crate::history::{utc_day, who_field_ok, DIR};
use crate::picks::{cast, face_chosen, ORCHESTRATORS};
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

/// A name as plain text: control characters become spaces, then trimmed and cut.
fn name(n: Option<&str>) -> Option<String> {
    let plain: String = n?
        .chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect();
    let n = plain.trim();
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
    // The reader's own check (history::who_field_ok): a field it would refuse is left out.
    m.retain(|k, v| who_field_ok(k, v));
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

/// What the day log holds: each session's last identity and the day it went to.
#[derive(Default)]
pub struct Who {
    written: HashMap<String, (Map<String, Value>, String)>,
    /// Read from yesterday's and today's files once, so a restart never
    /// writes over the identity a session had while live.
    seeded: bool,
}

impl Who {
    /// Write a line for each session with a card or a file (`identity`) whose
    /// identity is new or changed, or that today's file does not name yet.
    /// Nothing is written until the log on disk has been read. Returns the lines
    /// written; a folder or file that is a link, or a full file, takes none,
    /// and what it would have said is tried again on the next step.
    pub fn note(&mut self, data_dir: &Path, shown: &[View], entries: &[Entry], now: i64) -> usize {
        let Some(day) = utc_day(now) else { return 0 };
        if !self.seeded {
            // A log that is there but cannot be read is never written over:
            // nothing is written until a step reads it.
            if !self.seed(data_dir, now) {
                return 0;
            }
            self.seeded = true;
        }
        let files: HashMap<&str, &Entry> = entries
            .iter()
            .map(|e| (e.file.session_id.as_str(), e))
            .collect();
        let cards: HashMap<&str, &View> =
            shown.iter().map(|v| (v.session_id.as_str(), v)).collect();
        // Every session with a card or a file, each once.
        let mut sids: Vec<&str> = shown.iter().map(|v| v.session_id.as_str()).collect();
        sids.extend(
            entries
                .iter()
                .map(|e| e.file.session_id.as_str())
                .filter(|s| !cards.contains_key(s)),
        );
        let mut fresh: Vec<(String, Map<String, Value>)> = Vec::new();
        for sid in sids {
            let m = self.identity(cards.get(sid).copied(), files.get(sid).copied());
            match self.written.get(sid) {
                Some((was, d)) if *was == m && *d == day => {}
                _ => fresh.push((sid.to_string(), m)),
            }
        }
        if fresh.is_empty() {
            return 0;
        }
        let mut lines = String::new();
        for (sid, m) in &fresh {
            let mut line = json!({ "v": 1, "t": now, "sid": sid, "k": "who" });
            line.as_object_mut().unwrap().extend(m.clone());
            lines.push_str(&line.to_string());
            lines.push('\n');
        }
        if !append(data_dir, &day, &lines) {
            return 0;
        }
        let n = fresh.len();
        for (sid, m) in fresh {
            self.written.insert(sid, (m, day.clone()));
        }
        // Only the two days the view reads are worth remembering.
        let yesterday = utc_day(now - 86_400).unwrap_or_default();
        self.written
            .retain(|_, (_, d)| *d == day || *d == yesterday);
        n
    }

    /// One rule for every session with a card or a file: live, its card's
    /// identity now; ended (on the wall or off it), the identity it last had
    /// in the log, unchanged, since the wall may have handed its face away;
    /// never logged, the best its card or file says. The caller writes it to
    /// today's file whenever today's file lacks it, so the log names every
    /// such session for both days the view reads.
    fn identity(&self, card: Option<&View>, entry: Option<&Entry>) -> Map<String, Value> {
        let sid = card
            .map(|v| v.session_id.as_str())
            .or(entry.map(|e| e.file.session_id.as_str()))
            .unwrap_or("");
        let live = card.is_some_and(|v| v.status != Status::Ended);
        if !live {
            if let Some((m, _)) = self.written.get(sid) {
                return m.clone();
            }
        }
        let orch = entry.is_some_and(|e| e.file.orchestrator);
        let mut m = match card {
            Some(v) => of_view(v, orch),
            None => entry.map(of_entry).unwrap_or_default(),
        };
        // A session in the orchestrator's pane wears its chosen face, even
        // while a newer one on the same face holds the role (the wall then
        // shows the older one as a worker for the overlap) or after it ends.
        if let Some(e) = entry.filter(|e| e.file.orchestrator) {
            m.insert(
                "face".into(),
                face_chosen(e.file.orchestrator_face.as_deref()).into(),
            );
        }
        m
    }

    /// What yesterday's and today's files already say, oldest first, so the newest line per session wins.
    /// False when a file is there but cannot be read.
    fn seed(&mut self, data_dir: &Path, now: i64) -> bool {
        for day in [utc_day(now - 86_400), utc_day(now)].into_iter().flatten() {
            let path = data_dir.join(DIR).join(format!("{PREFIX}{day}.jsonl"));
            let text = match crate::bounded::read_from(&path, 0, MAX_FILE_BYTES + (1 << 20)) {
                Ok((b, _, _)) => b,
                // Missing, or a link or folder that append refuses anyway: nothing to keep.
                Err(crate::bounded::Refused::Missing | crate::bounded::Refused::NotFile) => {
                    continue
                }
                Err(_) => return false,
            };
            for line in text.split(|b| *b == b'\n') {
                let Ok(v) = serde_json::from_slice::<Value>(line) else {
                    continue;
                };
                let (Some(sid), Some("who"), Some(m)) =
                    (v["sid"].as_str(), v["k"].as_str(), crate::history::who(&v))
                else {
                    continue;
                };
                self.written.insert(sid.to_string(), (m, day.clone()));
            }
        }
        true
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
    // A write cut short left a part line: start on a fresh one, so the next line reads whole.
    let torn = (|| -> std::io::Result<bool> {
        use std::io::{Read, Seek, SeekFrom};
        let mut f = std::fs::File::open(&path)?;
        if f.metadata()?.len() == 0 {
            return Ok(false);
        }
        f.seek(SeekFrom::End(-1))?;
        let mut last = [0u8];
        f.read_exact(&mut last)?;
        Ok(last[0] != b'\n')
    })()
    .unwrap_or(false);
    let text = if torn {
        format!("\n{text}")
    } else {
        text.to_string()
    };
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
        fn lines_lossy(&self, day: &str) -> Vec<Value> {
            std::fs::read_to_string(self.0.join(DIR).join(format!("{PREFIX}{day}.jsonl")))
                .unwrap_or_default()
                .lines()
                .filter_map(|l| serde_json::from_str(l).ok())
                .collect()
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
        // Seen first already ended, with nothing logged yet (a new data
        // folder), it is named from its file.
        let blank = Dir::new("ended-blank");
        let mut fresh = Who::default();
        assert_eq!(fresh.note(&blank.0, &shown, &ended, NOW + 60), 1);
        let last = blank.lines(&utc_day(NOW).unwrap()).pop().unwrap();
        assert_eq!(
            (last["face"].clone(), last["orch"].clone()),
            (json!("bf_emma"), json!(true))
        );
        // Long ended, off the wall but still on disk: named once from its file.
        let cold_dir = Dir::new("ended-cold");
        let mut cold = Who::default();
        assert_eq!(cold.note(&cold_dir.0, &[], &ended, NOW + 7200), 1);
        assert_eq!(cold.note(&cold_dir.0, &[], &ended, NOW + 7300), 0);
        // A restart reads what the log already says: nothing written again.
        assert_eq!(Who::default().note(&d.0, &shown, &ended, NOW + 90), 0);
    }

    fn heph(sid: &str, started: i64, at: i64, state: &str) -> Entry {
        let mut e = entry(
            sid,
            json!({ "state": state, "voice": "am_michael", "orchestrator": true, "orchestrator_face": "am_michael",
                    "tmux": { "socket": "/tmp/tmux-1001/klepsydra", "pane": "%9" } }),
            at,
        );
        e.file.started_at = Some(started);
        e
    }

    #[test]
    fn an_orchestrator_handing_over_to_its_own_face_keeps_that_face() {
        // Two Hephaestus sessions overlap at a handover: the wall shows the
        // older one as a worker for the overlap; the log keeps his face.
        let d = Dir::new("same-face");
        let old = "22222222-3333-4444-8555-666666666666";
        let new = "33333333-4444-4555-8666-777777777777";
        let mut who = Who::default();
        let both = vec![
            heph(old, NOW - 7200, NOW, "working"),
            heph(new, NOW - 60, NOW, "working"),
        ];
        let mut shown = snapshot(&both, NOW).sessions;
        let demoted = shown.iter_mut().find(|v| v.session_id == old).unwrap();
        assert!(!demoted.orchestrator, "the wall demotes the older one");
        demoted.pick = Some("af_heart".into());
        who.note(&d.0, &shown, &both, NOW);
        let ended = vec![
            heph(old, NOW - 7200, NOW + 60, "ended"),
            heph(new, NOW - 60, NOW + 60, "working"),
        ];
        who.note(&d.0, &snapshot(&ended, NOW + 60).sessions, &ended, NOW + 60);
        let last = d
            .lines(&utc_day(NOW).unwrap())
            .into_iter()
            .rev()
            .find(|l| l["sid"] == old)
            .unwrap();
        assert_eq!(
            (last["face"].clone(), last["orch"].clone()),
            (json!("am_michael"), json!(true))
        );
    }

    #[test]
    fn a_restart_reads_the_log_and_writes_nothing_over_it() {
        let d = Dir::new("restart");
        let entries = vec![entry(
            W,
            json!({ "voice": "af_sarah", "name": "worker" }),
            NOW,
        )];
        let mut shown = snapshot(&entries, NOW).sessions;
        // Its own voice went to another card; it wore a pick while live.
        shown[0].voice = None;
        shown[0].pick = Some("af_bella".into());
        assert_eq!(Who::default().note(&d.0, &shown, &entries, NOW), 1);
        // The app restarts with the session gone from the wall but on disk.
        let mut again = Who::default();
        assert_eq!(again.note(&d.0, &[], &entries, NOW + 600), 0);
        let last = d.lines(&utc_day(NOW).unwrap()).pop().unwrap();
        assert_eq!(last["face"], "af_bella");
    }

    #[test]
    fn a_refused_write_is_tried_again_and_every_field_written_reads_back() {
        let d = Dir::new("retry");
        let entries = vec![entry(
            W,
            json!({ "voice": "af_heart", "name": "a\u{7}bell", "where": { "repo": "klepsydra", "branch": "feat/@weird", "at": NOW } }),
            NOW,
        )];
        let shown = snapshot(&entries, NOW).sessions;
        let mut who = Who::default();
        #[cfg(unix)]
        {
            let elsewhere = Dir::new("retry-elsewhere");
            std::os::unix::fs::symlink(&elsewhere.0, d.0.join(DIR)).unwrap();
            assert_eq!(who.note(&d.0, &shown, &entries, NOW), 0);
            std::fs::remove_file(d.0.join(DIR)).unwrap();
        }
        assert_eq!(
            who.note(&d.0, &shown, &entries, NOW + 5),
            1,
            "said on the next step"
        );
        let line = d.lines(&utc_day(NOW).unwrap()).pop().unwrap();
        assert_eq!(
            line["name"], "a bell",
            "a control character reads as a space"
        );
        assert!(
            line.get("branch").is_none(),
            "a branch the reader would refuse is left out"
        );
        assert_eq!(line["repo"], "klepsydra");
        assert!(
            crate::history::who(&line).is_some(),
            "the reader takes the line whole"
        );
    }

    #[test]
    fn every_session_with_a_card_or_a_file_is_named_in_todays_file_whatever_its_path() {
        // Path (live / ended on the wall / off the wall) x what the log held
        // (nothing / yesterday / today) x a restart in between: today's file
        // ends up naming the session, with its live identity when live, the
        // logged one unchanged when not, and a derived one only when nothing
        // was logged.
        let logged =
            json!({ "face": "bf_isabella", "name": "as logged", "pane": true, "orch": false });
        for path in ["live", "ended", "gone"] {
            for held in ["none", "yesterday", "today"] {
                for restart in [false, true] {
                    let d = Dir::new(&format!("matrix-{path}-{held}-{restart}"));
                    let today = NOW + 86_400;
                    let mut who = Who::default();
                    let at = match held {
                        "yesterday" => Some(NOW),
                        "today" => Some(today - 60),
                        _ => None,
                    };
                    if let Some(t) = at {
                        let line = json!({ "v": 1, "t": t, "sid": W, "k": "who", "face": "bf_isabella", "name": "as logged", "pane": true, "orch": false });
                        append(&d.0, &utc_day(t).unwrap(), &format!("{line}\n"));
                        if !restart {
                            who.seed(&d.0, today);
                            who.seeded = true;
                        }
                    }
                    let state = if path == "live" { "working" } else { "ended" };
                    let e = entry(
                        W,
                        json!({ "state": state, "voice": "af_heart", "name": "on file" }),
                        today - 30,
                    );
                    let entries = vec![e];
                    let shown = match path {
                        "gone" => vec![],
                        _ => snapshot(&entries, today).sessions,
                    };
                    let mut w = if restart { Who::default() } else { who };
                    w.note(&d.0, &shown, &entries, today);
                    let lines = d.lines(&utc_day(today).unwrap());
                    let last = lines.iter().rev().find(|l| l["sid"] == W);
                    let case = format!("{path} / {held} / restart {restart}");
                    let last = last.unwrap_or_else(|| panic!("{case}: today's file names it"));
                    let want_logged = path != "live" && held != "none";
                    if want_logged {
                        assert_eq!(
                            last["face"], logged["face"],
                            "{case}: the logged face, unchanged"
                        );
                        assert_eq!(last["name"], logged["name"], "{case}");
                    } else {
                        assert_eq!(last["face"], "af_heart", "{case}: its own identity");
                    }
                    // A second step the same day writes nothing more.
                    assert_eq!(
                        w.note(&d.0, &shown, &entries, today + 5),
                        0,
                        "{case}: once a day"
                    );
                }
            }
        }
    }

    #[test]
    fn an_unreadable_log_is_never_written_over_and_a_torn_line_stays_apart() {
        let d = Dir::new("unreadable");
        let entries = vec![entry(W, json!({ "voice": "af_heart" }), NOW)];
        let shown = snapshot(&entries, NOW).sessions;
        // Today's file is there but cannot be read (write-only): nothing is
        // written over the identities it holds.
        let path =
            d.0.join(DIR)
                .join(format!("{PREFIX}{}.jsonl", utc_day(NOW).unwrap()));
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        let mut who = Who::default();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::write(&path, "").unwrap();
            std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o200)).unwrap();
            assert_eq!(who.note(&d.0, &shown, &entries, NOW), 0);
            assert_eq!(
                std::fs::metadata(&path).unwrap().len(),
                0,
                "nothing appended"
            );
            std::fs::remove_file(&path).unwrap();
        }
        // A write cut short earlier left half a line: the next line starts fresh.
        std::fs::write(&path, r#"{"v":1,"t":1,"sid":"x","k":"wh"#).unwrap();
        assert_eq!(who.note(&d.0, &shown, &entries, NOW + 5), 1);
        assert_eq!(
            d.lines_lossy(&utc_day(NOW).unwrap()).last().unwrap()["face"],
            "af_heart"
        );
    }

    #[cfg(unix)]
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
