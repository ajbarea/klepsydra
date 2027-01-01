//! What the strip and the wall show for each session: its status with that
//! status's time, in the order AJ reads them.

use std::collections::HashMap;

use serde::{Deserialize, Serialize};

use crate::ledger::{Receiver, Totals};
use crate::session::{Claude, HelperPlace, Kind, Place, Said, SessionFile, State, Tmux, Touched};
use crate::speaking::Speaking;

/// No heartbeat and no event for this long, and a session is silent: three
/// missed 30 s statusline refreshes.
pub const SILENT_AFTER: i64 = 90;
/// How long an ended session stays on the strip and the wall.
pub const ENDED_FOR: i64 = 600;
/// A working turn with no hook event for this long is quiet: a user interrupt
/// leaves one behind, because Stop does not run on an interrupt.
pub const QUIET_AFTER: i64 = 600;
/// A session waiting on AJ shows no heartbeat while its prompt is open, so it
/// is not silent; with no word of any kind for this long it is in doubt.
pub const WAITING_DOUBT_AFTER: i64 = 1800;
/// A background entry the hook has not heard of for this long no longer
/// counts. A subagent's every tool call refreshes its entry, but a shell's
/// never does, so this bounds how long a forgotten shell (a dev server) keeps
/// a finished session working: twice the 30-minute deadline of the longest
/// bounded waits Claude runs in the background, so such a wait is still shown
/// when it ends.
pub const BACKGROUND_STALE_AFTER: i64 = 3600;
/// An entry stamped this far ahead of the reader's clock still counts: the
/// hook stamps a moment before the file lands.
const BACKGROUND_AHEAD: i64 = 60;

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    NeedsYou,
    Error,
    Working,
    Done,
    New,
    Silent,
    Ended,
}

impl Status {
    fn rank(self) -> u8 {
        self as u8
    }
}

/// One session file as found on disk.
#[derive(Clone, Debug, PartialEq)]
pub struct Entry {
    pub file: SessionFile,
    /// When the file last changed, by this machine's clock.
    pub modified: i64,
    /// The heartbeat: when it last changed, and the name it carries.
    pub beat: Option<(i64, Option<String>)>,
}

/// A session as the webview receives it. Every time is by this machine's
/// clock, in epoch seconds.
#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
pub struct View {
    pub session_id: String,
    pub name: Option<String>,
    /// What it was last given to do; `name` is what it was first given.
    pub task: Option<String>,
    pub launch_dir: Option<String>,
    /// The face its record names (docs/faces.md); none draws a medallion.
    pub face: Option<String>,
    pub status: Status,
    pub reason: Option<String>,
    pub status_at: i64,
    /// When the file last changed: the last hook activity, which moves while
    /// the state stays working.
    pub active_at: i64,
    #[serde(rename = "where")]
    pub place: Option<Place>,
    pub touched: Vec<Touched>,
    /// Where its subagents worked, by repo and branch.
    pub helper_places: Vec<HelperPlace>,
    pub prompt: Option<Said>,
    pub said: Option<Said>,
    pub reply: Option<Said>,
    pub error: Option<String>,
    pub updated_at: i64,
    /// Last hook activity, when the session is working and has had none for
    /// `QUIET_AFTER`; the last word of any kind, when it needs AJ and has had
    /// none for `WAITING_DOUBT_AFTER`.
    pub quiet_since: Option<i64>,
    pub tmux: Option<Tmux>,
    pub distro: Option<String>,
    pub claude: Option<Claude>,
    /// The background work still counted: none once the session stopped
    /// working, and none for entries stale past `BACKGROUND_STALE_AFTER`.
    pub background: Crew,
    /// What the session's telemetry adds up to, when the receiver has heard
    /// from it; left out of the JSON otherwise.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ledger: Option<Totals>,
    /// The session was alive while the receiver was not listening, so its
    /// telemetry may be missing some exports; left out of the JSON when not.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub ledger_partial: bool,
    /// Its answer to the wall's wrap-up, while one is shown; left out of the
    /// JSON otherwise.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub wrapup: Option<crate::wrapup::Answer>,
    /// When its latest turn began, prompts and background notifications alike.
    pub turn_at: Option<i64>,
    /// It waits on AJ for something asked after its turn had ended, so no
    /// Stop follows his answer; left out of the JSON when not.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub asked_after_turn: bool,
    /// The Remote Control link that opens the session on claude.ai or in
    /// the Claude app; none while Remote Control is off or the session ended.
    pub remote_url: Option<String>,
    /// When it started, as the hook stamped it (not skew-corrected, so the
    /// order never moves). None from a hook that never stamped it.
    pub started_at: Option<i64>,
    /// Last request context tokens from its transcript.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub call_tokens: Option<u64>,
    /// The account it runs on; left out of the JSON when the hook never said.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub account: Option<crate::session::Account>,
    /// The engine running this session (e.g. "agy", "copilot", "claude").
    #[serde(skip_serializing_if = "Option::is_none")]
    pub engine: Option<String>,
    /// The model running this session if recorded.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub model: Option<serde_json::Value>,
    /// The orchestrator: of the live ones wearing one face, the newest
    /// (`one_orchestrator_a_face`). Left out when false.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub orchestrator: bool,
    /// When keryx kept the clip of `reply` (`reply::Fit`), so the card can play
    /// it; left out of the JSON without one, a clip of another reply included.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reply_at: Option<i64>,
    /// keryx is making that clip; left out of the JSON when it is not.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub reply_coming: bool,
    /// keryx's mark of `reply`, to tell its clip by.
    #[serde(skip)]
    pub reply_mark: Option<String>,
    /// It holds the shared Playwright MCP browser open; left out of
    /// the JSON when it does not.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub browser: bool,
    #[serde(skip)]
    pub marks: Marks,
}

/// How many subagents, background shells and other background tasks a
/// session has out.
#[derive(Clone, Copy, Debug, Default, Serialize, PartialEq, Eq)]
pub struct Crew {
    pub agents: u32,
    pub shells: u32,
    pub tasks: u32,
}

/// The file's `state_at` as written, without the skew correction, which can
/// move between writes with no new event, and its count of ended turns. For
/// telling one hook event from the next, never for display.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Marks {
    pub state_at: i64,
    pub turns: Option<u64>,
}

#[derive(Clone, Debug, Default, Serialize, PartialEq)]
pub struct Snapshot {
    pub sessions: Vec<View>,
    /// The line keryx is playing and whose card it belongs to; none while
    /// nothing is.
    pub speaking: Option<Speaking>,
    /// Whether the OTLP receiver is listening, once it has tried; left out
    /// of the JSON before then.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub receiver: Option<Receiver>,
    /// The wall's wrap-up request, while it is shown; left out of the JSON
    /// otherwise.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub wrapup: Option<crate::wrapup::Request>,
}

/// The name a session shows: its heartbeat's, else its file's.
pub fn shown_name(entry: &Entry) -> Option<String> {
    entry
        .beat
        .as_ref()
        .and_then(|b| b.1.clone())
        .or_else(|| entry.file.name.clone())
}

/// What to show for one session at `now`, or None once it has ended long enough ago.
pub fn view(entry: &Entry, now: i64) -> Option<View> {
    let f = &entry.file;
    let shift = f.skew(entry.modified);
    let at = |t: i64| t.saturating_add(shift);
    let state_at = at(f.state_at);
    // An ended session's time is when it ended, for its status and its expiry.
    let ended_at = f.ended.as_ref().map_or(state_at, |e| at(e.at));
    if f.state == State::Ended && now.saturating_sub(ended_at) > ENDED_FOR {
        return None;
    }
    // The last word of any kind: a heartbeat, or a change to the file.
    let last_word = entry
        .beat
        .as_ref()
        .map_or(entry.modified, |b| b.0.max(entry.modified));
    // agy lists no background work; its live child shells are its crew.
    let agy = f.engine.as_deref() == Some("agy");
    let live = f.shells_live.unwrap_or(0);
    let mut crew = Crew::default();
    if matches!(f.state, State::Working | State::NeedsYou) {
        for b in &f.background {
            if (-BACKGROUND_AHEAD..=BACKGROUND_STALE_AFTER).contains(&now.saturating_sub(at(b.at)))
            {
                match b.kind {
                    Kind::Agent => crew.agents += 1,
                    Kind::Shell => crew.shells += 1,
                    Kind::Task => crew.tasks += 1,
                }
            }
        }
        // A finished background run stays in the set until Stop; fewer shells
        // running than it names means some have ended.
        if agy {
            crew.shells = crew.shells.max(live);
            if f.shells_live == Some(0) {
                crew.tasks = 0; // a task agy listed has no process left
            }
        } else if let Some(live) = f.shells_live {
            crew.shells = crew.shells.min(live);
        }
    }
    // A turn that ended with work out: once all of it is stale, it is done.
    let after_turn = f.state == State::Working && f.reason.as_deref() == Some("background");
    let crew_out = crew.agents + crew.shells + crew.tasks > 0;
    // A prompt hides the status line, so a waiting session sends no beats.
    // agy beats only when its screen changes (the resume service), so an idle
    // agy, or one waiting on a live child, is quiet by design, not silent.
    let silent = !matches!(f.state, State::Ended | State::NeedsYou)
        && !(agy && (f.state == State::Done || live > 0 || (after_turn && !crew_out)))
        && now.saturating_sub(last_word) > SILENT_AFTER;
    let (status, reason, status_at) = if silent {
        (Status::Silent, None, last_word)
    } else {
        let status = match f.state {
            State::New => Status::New,
            State::Working if after_turn && !crew_out => Status::Done,
            State::Working => Status::Working,
            State::NeedsYou => Status::NeedsYou,
            State::Done if agy && live > 0 => Status::Working,
            State::Done => Status::Done,
            State::Error => Status::Error,
            State::Ended => Status::Ended,
        };
        let status_at = if status == Status::Ended {
            ended_at
        } else {
            state_at
        };
        let reason = if status == Status::Done {
            None
        } else if agy && f.state == State::Done && live > 0 {
            Some("background".into())
        } else {
            f.reason.clone()
        };
        (status, reason, status_at)
    };
    let shift_said = |s: &Option<Said>| {
        s.as_ref().map(|s| Said {
            at: at(s.at),
            ..s.clone()
        })
    };
    let place = f.place.as_ref().map(|p| Place {
        at: at(p.at),
        github: p.github.clone().filter(|g| crate::session::is_github(g)),
        ..p.clone()
    });
    let prompt = shift_said(&f.prompt);
    let said = shift_said(&f.said);
    let reply = shift_said(&f.reply);
    let updated_at = [
        Some(state_at),
        place.as_ref().map(|p| p.at),
        prompt.as_ref().map(|s| s.at),
        said.as_ref().map(|s| s.at),
        reply.as_ref().map(|s| s.at),
        f.ended.as_ref().map(|e| at(e.at)),
    ]
    .into_iter()
    .flatten()
    .max()
    .unwrap_or(state_at);
    // The file's own time: its skew-corrected written_at equals it within 2 s.
    let active_at = entry.modified;
    let quiet_since = match status {
        // A shell sends no events while it runs, so a turn that ended with
        // work out is never quiet; its staleness is the entries' own.
        Status::Working if after_turn => None,
        Status::Working => Some(active_at).filter(|m| now.saturating_sub(*m) > QUIET_AFTER),
        Status::NeedsYou => {
            Some(last_word).filter(|w| now.saturating_sub(*w) > WAITING_DOUBT_AFTER)
        }
        _ => None,
    };
    let beat_name = shown_name(entry);
    Some(View {
        session_id: f.session_id.clone(),
        name: beat_name,
        task: f.task.clone(),
        launch_dir: f.launch_dir.clone(),
        face: f.face.clone(),
        status,
        reason,
        status_at,
        active_at,
        place,
        touched: f
            .touched
            .iter()
            .map(|t| Touched {
                repo: t.repo.clone(),
                at: at(t.at),
            })
            .collect(),
        helper_places: f
            .helper_places
            .iter()
            .map(|p| HelperPlace {
                at: at(p.at),
                ..p.clone()
            })
            .collect(),
        prompt,
        said,
        reply,
        error: f.error.clone(),
        updated_at,
        quiet_since,
        tmux: f.tmux.clone(),
        distro: f.host.as_ref().and_then(|h| h.distro.clone()),
        claude: f.claude.clone(),
        background: if matches!(status, Status::Working | Status::NeedsYou) {
            crew
        } else {
            Crew::default()
        },
        ledger: None,
        ledger_partial: false,
        wrapup: None,
        turn_at: f.turn_at.map(at),
        asked_after_turn: status == Status::NeedsYou
            && f.needs.as_ref().and_then(|n| n.turn_over) == Some(true),
        remote_url: if status == Status::Ended {
            None
        } else {
            f.remote_url.clone()
        },
        started_at: f.started_at,
        call_tokens: f.call_tokens,
        account: f.account.clone(),
        engine: f.engine.clone(),
        model: f.model.clone(),
        orchestrator: f.orchestrator,
        reply_at: None,
        reply_coming: false,
        reply_mark: f.reply_mark.clone(),
        browser: f.browser && f.ended.is_none(),
        marks: Marks {
            state_at: f.state_at,
            turns: f.counted_turns(),
        },
    })
}

/// The orchestrator's role goes to the newest live session of each face that
/// has it, so the active one and its warm backup (the other face) both show it,
/// while one it replaced, or one that ended, shows as a worker. Faces stay as
/// their records name them. A record with no face yet (one written before
/// faces) is a face of its own.
fn one_orchestrator_a_face(shown: &mut [View]) {
    let group = |v: &View| {
        v.face
            .clone()
            .unwrap_or_else(|| format!("session {}", v.session_id))
    };
    let mut newest: HashMap<String, (i64, String)> = HashMap::new();
    for v in shown.iter_mut() {
        v.orchestrator = v.orchestrator && v.status != Status::Ended;
        if v.orchestrator {
            let key = (v.started_at.unwrap_or(0), v.session_id.clone());
            let best = newest.entry(group(v)).or_insert_with(|| key.clone());
            if key > *best {
                *best = key;
            }
        }
    }
    for v in shown.iter_mut().filter(|v| v.orchestrator) {
        v.orchestrator = newest[&group(v)].1 == v.session_id;
    }
}

/// Every session to show, needing AJ first, the longest wait leading; then
/// errors, work in progress, finished work newest first, not started,
/// silent and ended.
pub fn snapshot(entries: &[Entry], now: i64) -> Snapshot {
    let mut sessions: Vec<View> = entries.iter().filter_map(|e| view(e, now)).collect();
    one_orchestrator_a_face(&mut sessions);
    sessions.sort_by(|a, b| {
        a.status
            .rank()
            .cmp(&b.status.rank())
            .then_with(|| match a.status {
                Status::NeedsYou => a.status_at.cmp(&b.status_at),
                _ => b.status_at.cmp(&a.status_at),
            })
            .then_with(|| a.session_id.cmp(&b.session_id))
    });
    Snapshot {
        sessions,
        speaking: None,
        receiver: None,
        wrapup: None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::session::{Background, Ended, Host, Needs};

    const NOW: i64 = 1_792_353_000;

    fn file(id: &str, state: State, state_at: i64) -> SessionFile {
        SessionFile {
            session_id: id.into(),
            name: None,
            task: None,
            launch_dir: Some("/home/aj/ajsoftworks".into()),
            started_at: Some(state_at),
            face: Some("am_fenrir".into()),
            state,
            reason: None,
            state_at,
            place: None,
            touched: vec![],
            helper_places: vec![],
            prompt: None,
            said: None,
            reply: None,
            reply_mark: None,
            error: None,
            ended: None,
            written_at: Some(state_at),
            tmux: None,
            host: None,
            claude: None,
            background: vec![],
            shells_live: None,
            turns: None,
            call_tokens: None,
            turns_at: None,
            turn_at: None,
            needs: None,
            remote_url: None,
            account: None,
            orchestrator: false,
            engine: None,
            model: None,
            browser: false,
        }
    }

    /// A session whose file last changed at `state_at` and which beat at `beat`.
    fn entry(id: &str, state: State, state_at: i64, beat: i64) -> Entry {
        Entry {
            file: file(id, state, state_at),
            modified: state_at,
            beat: Some((beat, Some(format!("tab {id}")))),
        }
    }

    fn ids(s: &Snapshot) -> Vec<&str> {
        s.sessions.iter().map(|v| v.session_id.as_str()).collect()
    }

    #[test]
    fn a_view_carries_its_engine_and_model() {
        let mut e = entry("a", State::Working, NOW - 5, NOW - 5);
        e.file.engine = Some("agy".into());
        e.file.model = Some(serde_json::json!({
            "id": "gemini-3.8-pro",
            "display_name": "Gemini 3.8 Pro"
        }));
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.engine.as_deref(), Some("agy"));
        assert_eq!(v.model.as_ref().unwrap()["id"], "gemini-3.8-pro");
        let json = serde_json::to_value(&v).unwrap();
        assert_eq!(json["engine"], "agy");
        assert_eq!(json["model"]["display_name"], "Gemini 3.8 Pro");
    }

    #[test]
    fn call_tokens_comes_through_from_session_file() {
        let mut e = entry("a", State::Working, NOW - 5, NOW - 5);
        assert_eq!(view(&e, NOW).unwrap().call_tokens, None);
        e.file.call_tokens = Some(245_000);
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.call_tokens, Some(245_000));
        let json = serde_json::to_value(&v).unwrap();
        assert_eq!(json["call_tokens"], 245_000);
    }

    #[test]
    fn a_turn_start_is_on_the_readers_clock_and_old_files_have_none() {
        let mut e = entry("a", State::Working, NOW - 5, NOW - 5);
        assert_eq!(
            view(&e, NOW).unwrap().turn_at,
            None,
            "a file from before the field"
        );
        // Writer clock 600 s ahead; the file landed at NOW - 5 by this clock.
        e.file.written_at = Some(NOW - 5 + 600);
        e.file.turn_at = Some(NOW - 20 + 600);
        assert_eq!(view(&e, NOW).unwrap().turn_at, Some(NOW - 20));
    }

    #[test]
    fn a_question_asked_after_the_turn_ended_is_marked_so() {
        let mut e = entry("a", State::NeedsYou, NOW - 5, NOW - 5);
        assert!(!view(&e, NOW).unwrap().asked_after_turn);
        e.file.needs = Some(Needs {
            turn_over: Some(true),
        });
        assert!(view(&e, NOW).unwrap().asked_after_turn);
        let json = serde_json::to_value(view(&e, NOW).unwrap()).unwrap();
        assert_eq!(json["asked_after_turn"], true);
        e.file.state = State::Done;
        assert!(
            !view(&e, NOW).unwrap().asked_after_turn,
            "only while it waits on AJ"
        );
    }

    #[test]
    fn a_view_carries_its_tmux_pane_and_distro() {
        let mut e = entry("a", State::Working, NOW - 5, NOW - 5);
        e.file.tmux = Some(Tmux {
            socket: "/tmp/tmux-1001/klepsydra".into(),
            pane: "%3".into(),
        });
        e.file.host = Some(Host {
            boot: "b".into(),
            distro: Some("Ubuntu".into()),
        });
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.tmux.as_ref().map(|t| t.pane.as_str()), Some("%3"));
        assert_eq!(v.distro.as_deref(), Some("Ubuntu"));
        assert_eq!(v.claude, None);
        e.file.claude = Some(Claude {
            pid: 2231,
            start: 8_717_628,
        });
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.claude.map(|c| (c.pid, c.start)), Some((2231, 8_717_628)));
    }

    fn crew_entry(id: &str, kind: Kind, at: i64) -> Background {
        Background {
            id: id.into(),
            kind,
            at,
        }
    }

    /// A session whose turn ended at `NOW - 30` with two agents and a shell out.
    fn after_turn(at: i64) -> Entry {
        let mut e = entry("a", State::Working, NOW - 30, NOW - 5);
        e.file.reason = Some("background".into());
        e.file.background = vec![
            crew_entry("a1", Kind::Agent, at),
            crew_entry("a2", Kind::Agent, at),
            crew_entry("s1", Kind::Shell, at),
        ];
        e
    }

    #[test]
    fn a_turn_that_ended_with_work_out_stays_working_with_its_crew() {
        let v = view(&after_turn(NOW - 60), NOW).unwrap();
        assert_eq!(
            (v.status, v.reason.as_deref()),
            (Status::Working, Some("background"))
        );
        assert_eq!(
            v.background,
            Crew {
                agents: 2,
                shells: 1,
                tasks: 0
            }
        );
    }

    #[test]
    fn work_out_is_never_quiet_however_long_a_shell_runs() {
        let mut e = after_turn(NOW - 3000);
        e.modified = NOW - 3000;
        e.file.state_at = NOW - 3000;
        e.file.written_at = Some(NOW - 3000);
        let v = view(&e, NOW).unwrap();
        assert_eq!((v.status, v.quiet_since), (Status::Working, None));
    }

    #[test]
    fn stale_work_falls_back_to_done() {
        let v = view(&after_turn(NOW - BACKGROUND_STALE_AFTER), NOW).unwrap();
        assert_eq!(
            v.background.agents + v.background.shells,
            3,
            "exactly the bound still counts"
        );
        let v = view(&after_turn(NOW - BACKGROUND_STALE_AFTER - 1), NOW).unwrap();
        assert_eq!(
            (v.status, v.reason, v.background),
            (Status::Done, None, Crew::default())
        );
        assert_eq!(v.status_at, NOW - 30, "done since the turn ended");
    }

    #[test]
    fn a_task_alone_keeps_the_turn_working() {
        let mut e = after_turn(NOW - 60);
        e.file.background = vec![crew_entry("m1", Kind::Task, NOW - 60)];
        let v = view(&e, NOW).unwrap();
        assert_eq!(
            (v.status, v.background),
            (
                Status::Working,
                Crew {
                    agents: 0,
                    shells: 0,
                    tasks: 1
                }
            )
        );
    }

    #[test]
    fn only_the_stale_entries_drop() {
        let mut e = after_turn(NOW - 60);
        e.file.background[2].at = NOW - BACKGROUND_STALE_AFTER - 1;
        assert_eq!(
            view(&e, NOW).unwrap().background,
            Crew {
                agents: 2,
                shells: 0,
                tasks: 0
            }
        );
    }

    #[test]
    fn an_entry_from_the_future_does_not_count() {
        let mut e = after_turn(NOW - 60);
        e.file.background[0].at = NOW + BACKGROUND_AHEAD;
        e.file.background[1].at = NOW + BACKGROUND_AHEAD + 1;
        assert_eq!(
            view(&e, NOW).unwrap().background,
            Crew {
                agents: 1,
                shells: 1,
                tasks: 0
            }
        );
    }

    #[test]
    fn entry_times_follow_the_writer_clock_correction() {
        // The hook's clock runs 600 s ahead: its fresh entries read 600 s late.
        let mut e = after_turn(NOW - 60 + 600);
        e.file.written_at = Some(NOW - 5 + 600);
        e.modified = NOW - 5;
        assert_eq!(
            view(&e, NOW).unwrap().background,
            Crew {
                agents: 2,
                shells: 1,
                tasks: 0
            }
        );
    }

    #[test]
    fn a_working_turn_counts_its_crew_and_still_goes_quiet() {
        let mut e = after_turn(NOW - 60);
        e.file.reason = None;
        let v = view(&e, NOW).unwrap();
        assert_eq!(
            (v.status, v.background),
            (
                Status::Working,
                Crew {
                    agents: 2,
                    shells: 1,
                    tasks: 0
                }
            )
        );
        e.modified = NOW - QUIET_AFTER - 1;
        assert_eq!(
            view(&e, NOW).unwrap().quiet_since,
            Some(NOW - QUIET_AFTER - 1)
        );
        // With all of it stale, a turn still in progress stays working.
        let mut e = after_turn(NOW - BACKGROUND_STALE_AFTER - 1);
        e.file.reason = None;
        let v = view(&e, NOW).unwrap();
        assert_eq!((v.status, v.background), (Status::Working, Crew::default()));
    }

    #[test]
    fn needs_you_keeps_its_crew_and_outranks_it() {
        let mut e = after_turn(NOW - 60);
        e.file.state = State::NeedsYou;
        e.file.reason = Some("approve Bash".into());
        let v = view(&e, NOW).unwrap();
        assert_eq!(
            (v.status, v.background),
            (
                Status::NeedsYou,
                Crew {
                    agents: 2,
                    shells: 1,
                    tasks: 0
                }
            )
        );
    }

    #[test]
    fn a_finished_or_silent_session_shows_no_crew() {
        let mut e = after_turn(NOW - 60);
        e.file.state = State::Done;
        e.file.reason = None;
        assert_eq!(view(&e, NOW).unwrap().background, Crew::default());
        let mut e = after_turn(NOW - 60);
        e.beat = Some((NOW - SILENT_AFTER - 1, None));
        e.modified = NOW - SILENT_AFTER - 1;
        let v = view(&e, NOW).unwrap();
        assert_eq!((v.status, v.background), (Status::Silent, Crew::default()));
    }

    fn agy(mut e: Entry) -> Entry {
        e.file.engine = Some("agy".into());
        e
    }

    #[test]
    fn the_exact_file_the_resume_service_writes_for_a_running_agy_task_reads_working() {
        // What resume-at-reset.sh writes while an agy child shell runs:
        // no background entries, the live count only.
        let text = format!(
            r#"{{"v":1,"session_id":"cb9fa591-1514-44d1-a31c-eba4a7cb41ed","engine":"agy","state":"working","reason":"background","state_at":{},"written_at":{},"shells_live":1}}"#,
            NOW - 300,
            NOW - 300
        );
        let file = crate::session::parse(&text, "cb9fa591-1514-44d1-a31c-eba4a7cb41ed", NOW - 300)
            .unwrap();
        let e = Entry {
            file,
            modified: NOW - 300,
            beat: None,
        };
        let v = view(&e, NOW).unwrap();
        assert_eq!(
            v.status,
            Status::Working,
            "a live child is agy's crew, and no beat makes it silent"
        );
        assert_eq!(v.background.shells, 1);
        let mut gone = e.clone();
        gone.file.shells_live = Some(0);
        assert_eq!(
            view(&gone, NOW).unwrap().status,
            Status::Done,
            "the child ended: the turn is done"
        );
    }

    #[test]
    fn a_claude_file_with_live_shells_but_no_entries_keeps_main_s_reading() {
        // A fresh beat, so the crew decides and not the silence rule.
        let mut e = entry("a", State::Working, NOW - 300, NOW - 5);
        e.file.reason = Some("background".into());
        e.file.shells_live = Some(1);
        assert_eq!(
            view(&e, NOW).unwrap().status,
            Status::Done,
            "Claude names its shells; a count alone is no crew"
        );
        let mut d = entry("a", State::Done, NOW - 300, NOW - 5);
        d.file.shells_live = Some(1);
        assert_eq!(view(&d, NOW).unwrap().status, Status::Done);
    }

    #[test]
    fn an_idle_agy_with_an_old_beat_is_done_not_silent_and_claude_still_goes_silent() {
        let mut e = entry("a", State::Done, NOW - 300, NOW - 300);
        e.beat = Some((NOW - SILENT_AFTER - 10, None));
        e.modified = NOW - SILENT_AFTER - 10;
        assert_eq!(view(&agy(e.clone()), NOW).unwrap().status, Status::Done);
        assert_eq!(
            view(&e, NOW).unwrap().status,
            Status::Silent,
            "a crashed Claude session reads silent, as on main"
        );

        let mut w = agy(entry("a", State::Working, NOW - 300, NOW - 300));
        w.beat = Some((NOW - SILENT_AFTER - 10, None));
        w.modified = NOW - SILENT_AFTER - 10;
        assert_eq!(
            view(&w, NOW).unwrap().status,
            Status::Silent,
            "a mid-turn agy whose screen froze goes silent"
        );
    }

    #[test]
    fn an_agy_done_file_with_a_live_child_reads_working_a_claude_one_does_not() {
        let mut e = entry("a", State::Done, NOW - 300, NOW - 300);
        e.file.shells_live = Some(1);
        let v = view(&agy(e.clone()), NOW).unwrap();
        assert_eq!(
            (v.status, v.reason.as_deref()),
            (Status::Working, Some("background"))
        );
        e.beat = Some((NOW - 5, None)); // a live Claude: its status line beats
        assert_eq!(view(&e, NOW).unwrap().status, Status::Done);
    }

    #[test]
    fn an_agy_task_with_no_process_left_is_done_a_claude_workflow_task_still_runs() {
        let mut e = entry("a", State::Working, NOW - 300, NOW - 300);
        e.file.reason = Some("background".into());
        e.file.background = vec![crew_entry("t1", Kind::Task, NOW - 60)];
        e.file.shells_live = Some(0);
        let v = view(&agy(e.clone()), NOW).unwrap();
        assert_eq!((v.status, v.background), (Status::Done, Crew::default()));
        e.beat = Some((NOW - 5, None)); // a live Claude: its status line beats
        let c = view(&e, NOW).unwrap();
        assert_eq!(
            (c.status, c.background.tasks),
            (Status::Working, 1),
            "Claude's task list is its own word"
        );
    }

    #[test]
    fn an_old_file_reads_as_before_and_the_crew_is_always_sent() {
        let text = format!(
            r#"{{"v":1,"session_id":"cb9fa591-1514-44d1-a31c-eba4a7cb41ed","state":"working","state_at":{},"written_at":{}}}"#,
            NOW - 10,
            NOW - 10
        );
        let file =
            crate::session::parse(&text, "cb9fa591-1514-44d1-a31c-eba4a7cb41ed", NOW - 10).unwrap();
        let v = view(
            &Entry {
                file,
                modified: NOW - 10,
                beat: None,
            },
            NOW,
        )
        .unwrap();
        assert_eq!((v.status, v.background), (Status::Working, Crew::default()));
        let json = serde_json::to_value(&v).unwrap();
        assert_eq!(
            json["background"],
            serde_json::json!({"agents": 0, "shells": 0, "tasks": 0})
        );
    }

    #[test]
    fn a_remote_control_link_rides_on_a_live_session_only() {
        const URL: &str = "https://claude.ai/code/session_01AbC";
        let with = |state, status_at| {
            let mut e = entry("a", state, status_at, NOW - 5);
            e.file.remote_url = Some(URL.into());
            e
        };
        let live = view(&with(State::NeedsYou, NOW - 5), NOW).unwrap();
        assert_eq!(live.remote_url.as_deref(), Some(URL));
        assert_eq!(serde_json::to_value(&live).unwrap()["remote_url"], URL);
        let ended = view(&with(State::Ended, NOW - 5), NOW).unwrap();
        assert_eq!((ended.status, ended.remote_url), (Status::Ended, None));
        let none = view(&entry("b", State::Working, NOW - 5, NOW - 5), NOW).unwrap();
        assert_eq!(
            serde_json::to_value(&none).unwrap()["remote_url"],
            serde_json::Value::Null
        );
    }

    #[test]
    fn a_view_without_tmux_has_none() {
        let v = view(&entry("a", State::Working, NOW - 5, NOW - 5), NOW).unwrap();
        assert_eq!((v.tmux, v.distro), (None, None));
    }

    #[test]
    fn a_session_whose_heartbeat_stopped_is_silent_never_working() {
        let e = entry("a", State::Working, NOW - 600, NOW - 91);
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.status, Status::Silent);
        assert_eq!(v.status_at, NOW - 91, "silent since the last word");
        assert_eq!(v.reason, None);
    }

    #[test]
    fn a_live_heartbeat_keeps_the_state() {
        let e = entry("a", State::Working, NOW - 600, NOW - 30);
        let v = view(&e, NOW).unwrap();
        assert_eq!((v.status, v.status_at), (Status::Working, NOW - 600));
    }

    #[test]
    fn a_recent_event_keeps_a_session_from_silence_even_without_a_beat() {
        let mut e = entry("a", State::NeedsYou, NOW - 20, 0);
        e.beat = None;
        assert_eq!(view(&e, NOW).unwrap().status, Status::NeedsYou);
        let mut e = entry("a", State::Done, NOW - 20, 0);
        e.beat = None;
        assert_eq!(view(&e, NOW).unwrap().status, Status::Done);
        e.file.state_at = NOW - 200;
        e.modified = NOW - 200;
        assert_eq!(view(&e, NOW).unwrap().status, Status::Silent);
    }

    #[test]
    fn a_session_waiting_on_a_prompt_stays_needs_you_while_its_status_line_is_hidden() {
        // The prompt hides the status line, so no beat comes while it waits.
        let mut e = entry("a", State::NeedsYou, NOW - 91, NOW - 91);
        e.file.reason = Some("approve Bash".into());
        let v = view(&e, NOW).unwrap();
        assert_eq!(
            (v.status, v.status_at, v.quiet_since),
            (Status::NeedsYou, NOW - 91, None)
        );
        assert_eq!(v.reason.as_deref(), Some("approve Bash"));
        let v = view(&entry("a", State::NeedsYou, NOW - 1800, NOW - 1800), NOW).unwrap();
        assert_eq!(v.quiet_since, None, "30 minutes exactly is not yet quiet");
        let v = view(
            &entry("a", State::NeedsYou, NOW - 31 * 60, NOW - 31 * 60),
            NOW,
        )
        .unwrap();
        assert_eq!((v.status, v.status_at), (Status::NeedsYou, NOW - 31 * 60));
        assert_eq!(v.quiet_since, Some(NOW - 31 * 60));
    }

    #[test]
    fn needs_you_order_is_unchanged_by_silence() {
        let entries = vec![
            entry("done", State::Done, NOW - 10, NOW - 5),
            entry("needs-new", State::NeedsYou, NOW - 100, NOW - 100),
            entry("needs-old", State::NeedsYou, NOW - 31 * 60, NOW - 31 * 60),
        ];
        assert_eq!(
            ids(&snapshot(&entries, NOW)),
            vec!["needs-old", "needs-new", "done"]
        );
    }

    #[test]
    fn an_event_after_the_last_beat_still_falls_silent() {
        let e = entry("a", State::Working, NOW - 95, NOW - 120);
        assert_eq!(view(&e, NOW).unwrap().status, Status::Silent);
    }

    #[test]
    fn an_ended_session_stays_ten_minutes_and_is_never_silent() {
        let mut e = entry("a", State::Ended, NOW - 300, NOW - 300);
        assert_eq!(view(&e, NOW).unwrap().status, Status::Ended);
        e.file.state_at = NOW - 601;
        e.modified = NOW - 601;
        assert_eq!(view(&e, NOW), None);
    }

    #[test]
    fn not_started_is_its_own_status() {
        let e = entry("a", State::New, NOW - 10, NOW - 5);
        assert_eq!(view(&e, NOW).unwrap().status, Status::New);
    }

    #[test]
    fn the_beat_names_the_session_over_the_file() {
        let mut e = entry("a", State::Done, NOW - 10, NOW - 5);
        e.file.name = Some("custom".into());
        assert_eq!(view(&e, NOW).unwrap().name.as_deref(), Some("tab a"));
        e.beat = Some((NOW - 5, None));
        assert_eq!(view(&e, NOW).unwrap().name.as_deref(), Some("custom"));
    }

    #[test]
    fn a_writer_clock_ten_minutes_ahead_is_put_back() {
        // The hook's clock ahead of this one: every stored time reads 600 s late.
        let mut e = entry("a", State::NeedsYou, NOW - 120 + 600, NOW - 10);
        e.modified = NOW - 120;
        e.file.prompt = Some(Said {
            text: "go".into(),
            at: NOW - 130 + 600,
            cut: false,
        });
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.status_at, NOW - 120);
        assert_eq!(v.prompt.unwrap().at, NOW - 130);
    }

    #[test]
    fn a_writer_clock_behind_is_put_forward_and_cannot_hide_silence() {
        let mut e = entry("a", State::Working, NOW - 900 - 3600, NOW - 900);
        e.modified = NOW - 900;
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.status, Status::Silent);
        assert_eq!(v.status_at, NOW - 900);
    }

    #[test]
    fn a_two_second_disagreement_is_not_skew() {
        let mut e = entry("a", State::Done, NOW - 100, NOW - 5);
        e.modified = NOW - 98;
        assert_eq!(view(&e, NOW).unwrap().status_at, NOW - 100);
    }

    #[test]
    fn updated_is_the_newest_field() {
        let mut e = entry("a", State::Working, NOW - 400, NOW - 5);
        e.file.reply = Some(Said {
            text: "r".into(),
            at: NOW - 350,
            cut: false,
        });
        e.file.prompt = Some(Said {
            text: "p".into(),
            at: NOW - 300,
            cut: false,
        });
        assert_eq!(view(&e, NOW).unwrap().updated_at, NOW - 300);
    }

    #[test]
    fn order_needs_you_longest_wait_first_then_by_status() {
        let entries = vec![
            entry("ended", State::Ended, NOW - 60, NOW - 60),
            entry("done-old", State::Done, NOW - 500, NOW - 5),
            entry("needs-new", State::NeedsYou, NOW - 10, NOW - 5),
            entry("silent", State::Working, NOW - 300, NOW - 200),
            entry("new", State::New, NOW - 20, NOW - 5),
            entry("working", State::Working, NOW - 40, NOW - 5),
            entry("done-new", State::Done, NOW - 50, NOW - 5),
            entry("error", State::Error, NOW - 70, NOW - 5),
            entry("needs-old", State::NeedsYou, NOW - 80, NOW - 5),
        ];
        assert_eq!(
            ids(&snapshot(&entries, NOW)),
            vec![
                "needs-old",
                "needs-new",
                "error",
                "working",
                "done-new",
                "done-old",
                "new",
                "silent",
                "ended"
            ]
        );
    }

    #[test]
    fn a_session_that_starts_needing_aj_moves_to_the_front() {
        let mut entries = vec![
            entry("a", State::Working, NOW - 40, NOW - 5),
            entry("b", State::Done, NOW - 50, NOW - 5),
        ];
        assert_eq!(ids(&snapshot(&entries, NOW)), vec!["a", "b"]);
        entries[1] = entry("b", State::NeedsYou, NOW - 1, NOW - 1);
        assert_eq!(ids(&snapshot(&entries, NOW)), vec!["b", "a"]);
    }

    #[test]
    fn the_snapshot_serialises_as_the_webview_reads_it() {
        let mut e = entry("a", State::NeedsYou, NOW - 120, NOW - 5);
        e.file.reason = Some("approve Bash".into());
        let json = serde_json::to_value(snapshot(&[e], NOW)).unwrap();
        let s = &json["sessions"][0];
        assert_eq!(s["status"], "needs_you");
        assert_eq!(s["reason"], "approve Bash");
        assert_eq!(s["status_at"], NOW - 120);
        assert_eq!(s["where"], serde_json::Value::Null);
        assert_eq!(s["name"], "tab a");
        for hidden in ["marks", "turns", "state_at"] {
            assert!(s.get(hidden).is_none(), "{hidden} reached the webview");
        }
    }

    #[test]
    fn a_change_only_in_the_marks_is_a_change() {
        // The reader passes on only a snapshot that differs from the last.
        let e = entry("a", State::Done, NOW - 10, NOW - 5);
        let mut counted = e.clone();
        counted.file.turns = Some(1);
        counted.file.turns_at = counted.file.written_at;
        assert_ne!(snapshot(&[e], NOW), snapshot(&[counted], NOW));
    }

    /// `quiet_since` of a session whose file last changed at `modified`, the
    /// writer's clock agreeing with ours.
    fn quiet_for(state: State, modified: i64) -> Option<i64> {
        let mut e = entry("a", state, NOW - 5, NOW - 5);
        e.file.written_at = Some(modified);
        e.modified = modified;
        view(&e, NOW).unwrap().quiet_since
    }

    #[test]
    fn active_at_is_the_files_own_time_and_is_sent() {
        // Writer clock an hour ahead and the state unchanged for 20 minutes:
        // the last activity is the file's own time, by this machine's clock.
        let mut e = entry("a", State::Working, NOW + 3600 - 1200, NOW - 5);
        e.file.written_at = Some(NOW + 3600 - 30);
        e.modified = NOW - 30;
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.active_at, NOW - 30);
        assert_eq!(
            v.status_at,
            NOW - 1200,
            "status_at stays when the state began"
        );
        let json = serde_json::to_value(snapshot(&[e], NOW)).unwrap();
        assert_eq!(json["sessions"][0]["active_at"], NOW - 30);
    }

    #[test]
    fn a_working_turn_with_no_event_for_ten_minutes_is_quiet() {
        let mut e = entry("a", State::Working, NOW - 601, NOW - 5);
        e.modified = NOW - 601;
        assert_eq!(view(&e, NOW).unwrap().quiet_since, Some(NOW - 601));
        assert_eq!(quiet_for(State::Working, NOW - 599), None);
    }

    #[test]
    fn only_a_working_or_waiting_session_is_ever_quiet() {
        for state in [State::Done, State::New, State::Error] {
            assert_eq!(quiet_for(state, NOW - 700), None, "{state:?}");
        }
        let silent = entry("a", State::Working, NOW - 700, NOW - 700);
        let v = view(&silent, NOW).unwrap();
        assert_eq!((v.status, v.quiet_since), (Status::Silent, None));
    }

    #[test]
    fn quiet_is_judged_after_the_skew_is_corrected() {
        // Writer clock 3600 s ahead: written_at reads fresh, the file is 700 s old.
        let mut e = entry("a", State::Working, NOW + 3000, NOW - 5);
        e.modified = NOW - 700;
        e.file.written_at = Some(NOW + 2900);
        e.beat = Some((NOW - 5, None));
        assert_eq!(view(&e, NOW).unwrap().quiet_since, Some(NOW - 700));
    }

    #[test]
    fn quiet_is_judged_by_the_file_time_when_there_is_no_written_at() {
        let mut e = entry("a", State::Working, NOW - 650, NOW - 5);
        e.file.written_at = None;
        e.modified = NOW - 650;
        assert_eq!(view(&e, NOW).unwrap().quiet_since, Some(NOW - 650));
    }

    #[test]
    fn exact_boundaries_are_pinned() {
        // Silent: more than 90 s since the last word.
        let e = entry("a", State::Working, NOW - 90, NOW - 90);
        assert_eq!(view(&e, NOW).unwrap().status, Status::Working);
        let e = entry("a", State::Working, NOW - 91, NOW - 91);
        assert_eq!(view(&e, NOW).unwrap().status, Status::Silent);
        // Ended: shown through 600 s after ended.at, gone after.
        let ended = |age: i64| {
            let mut e = entry("a", State::Ended, NOW - 5, NOW - 5);
            e.file.ended = Some(Ended { at: NOW - age });
            view(&e, NOW)
        };
        assert!(ended(600).is_some());
        assert_eq!(ended(601), None);
        // Quiet: more than 600 s since the file changed.
        assert_eq!(quiet_for(State::Working, NOW - 600), None);
        assert_eq!(quiet_for(State::Working, NOW - 601), Some(NOW - 601));
    }

    #[test]
    fn an_ended_session_shows_and_expires_by_ended_at() {
        let mut e = entry("a", State::Ended, NOW - 900, NOW - 5);
        e.modified = NOW - 5;
        e.file.written_at = Some(NOW - 5);
        e.file.ended = Some(Ended { at: NOW - 100 });
        let v = view(&e, NOW).unwrap();
        assert_eq!((v.status, v.status_at), (Status::Ended, NOW - 100));
        assert_eq!(v.updated_at, NOW - 100);
    }

    #[test]
    fn every_shifted_field_is_put_back_and_counts_toward_updated() {
        // Writer clock 600 s ahead.
        let mut e = entry("a", State::Done, NOW - 400 + 600, NOW - 5);
        e.modified = NOW - 5;
        e.file.written_at = Some(NOW - 5 + 600);
        e.file.place = Some(Place {
            repo: "r".into(),
            worktree: None,
            branch: None,
            at: NOW - 300 + 600,
            dir: None,
            github: None,
        });
        e.file.touched = vec![Touched {
            repo: "t".into(),
            at: NOW - 350 + 600,
        }];
        e.file.helper_places = vec![HelperPlace {
            repo: "h".into(),
            branch: Some("feat/h".into()),
            at: NOW - 355 + 600,
        }];
        e.file.reply = Some(Said {
            text: "r".into(),
            at: NOW - 360 + 600,
            cut: false,
        });
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.status_at, NOW - 400);
        assert_eq!(v.place.as_ref().unwrap().at, NOW - 300);
        assert_eq!(v.touched[0].at, NOW - 350);
        assert_eq!(
            v.helper_places,
            vec![HelperPlace {
                repo: "h".into(),
                branch: Some("feat/h".into()),
                at: NOW - 355
            }]
        );
        assert_eq!(v.reply.as_ref().unwrap().at, NOW - 360);
        assert_eq!(v.updated_at, NOW - 300, "place is the newest");
        e.file.state = State::Ended;
        e.file.ended = Some(Ended {
            at: NOW - 200 + 600,
        });
        let v = view(&e, NOW).unwrap();
        assert_eq!((v.status_at, v.updated_at), (NOW - 200, NOW - 200));
    }

    #[test]
    fn only_a_plain_github_repo_page_reaches_the_walls() {
        for (github, shown) in [
            ("https://github.com/ajbarea/klepsydra", true),
            ("https://github.com/a/b/c", false),
            ("https://github.com/../etc", false),
            ("https://example.com/a/b", false),
        ] {
            let mut e = entry("a", State::Done, NOW - 10, NOW - 5);
            e.file.place = Some(Place {
                repo: "r".into(),
                worktree: None,
                branch: None,
                at: NOW - 10,
                dir: None,
                github: Some(github.into()),
            });
            let v = view(&e, NOW).unwrap();
            assert_eq!(v.place.unwrap().github.is_some(), shown, "{github}");
        }
    }

    #[test]
    fn extreme_times_never_panic() {
        for t in [i64::MIN, i64::MAX, 0] {
            for state in [State::Working, State::Ended, State::Done] {
                let mut e = entry("a", state, t, t);
                e.modified = t;
                e.file.written_at = Some(t);
                e.file.ended = Some(Ended { at: t });
                e.file.place = Some(Place {
                    repo: "r".into(),
                    worktree: None,
                    branch: None,
                    at: t,
                    dir: None,
                    github: None,
                });
                e.beat = Some((t, None));
                let _ = view(&e, NOW);
                let _ = view(&e, i64::MIN);
                let _ = view(&e, i64::MAX);
                e.modified = NOW;
                let _ = view(&e, NOW);
                e.modified = t;
                e.file.written_at = Some(NOW);
                let _ = view(&e, NOW);
            }
        }
    }

    #[test]
    fn fewer_shells_running_than_the_set_names_caps_the_count() {
        let mut e = entry("s", State::Working, NOW - 10, NOW - 5);
        e.file.background = (1..=3)
            .map(|i| Background {
                id: format!("s{i}"),
                kind: Kind::Shell,
                at: NOW - 20,
            })
            .collect();
        e.file.shells_live = Some(1);
        assert_eq!(view(&e, NOW).unwrap().background.shells, 1);
        e.file.shells_live = None;
        assert_eq!(
            view(&e, NOW).unwrap().background.shells,
            3,
            "unknown: the set stands"
        );
        e.file.shells_live = Some(5);
        assert_eq!(
            view(&e, NOW).unwrap().background.shells,
            3,
            "more running than named (foreground calls) adds none"
        );
        e.file.background.clear();
        e.file.shells_live = Some(2);
        assert_eq!(view(&e, NOW).unwrap().background.shells, 0);
    }

    /// A live orchestrator's session, started at `started`, wearing `face`.
    fn orchestrator(id: &str, started: i64, face: &str) -> Entry {
        let mut e = entry(id, State::Working, NOW - 10, NOW - 5);
        e.file.started_at = Some(started);
        e.file.face = Some(face.into());
        e.file.orchestrator = true;
        e
    }

    fn card<'a>(s: &'a Snapshot, id: &str) -> &'a View {
        s.sessions.iter().find(|v| v.session_id == id).unwrap()
    }

    #[test]
    fn a_card_wears_the_face_its_record_names_whatever_the_others_wear() {
        // Alone, beside a live twin, beside an ended one, silent or ended: the
        // record's face, always (#884, #882, #877).
        let twin = |id: &str, at: i64| {
            let mut e = entry(id, State::Working, at, at);
            e.file.face = Some("bm_george".into());
            e
        };
        let mut ended = twin("c", NOW - 60);
        ended.file.state = State::Ended;
        ended.file.ended = Some(crate::session::Ended { at: NOW - 60 });
        let mut none = twin("n", NOW - 5);
        none.file.face = None;
        let s = snapshot(
            &[twin("a", NOW - 900), twin("b", NOW - 5), ended, none],
            NOW,
        );
        for id in ["a", "b", "c"] {
            assert_eq!(card(&s, id).face.as_deref(), Some("bm_george"), "{id}");
        }
        assert_eq!(card(&s, "a").status, Status::Silent);
        assert_eq!(card(&s, "c").status, Status::Ended);
        assert_eq!(card(&s, "n").face, None, "no face is no guess");
        let json = serde_json::to_value(card(&s, "a")).unwrap();
        for gone in ["voice", "ceded", "pick", "orchestrator_face"] {
            assert!(json.get(gone).is_none(), "{gone}");
        }
    }

    #[test]
    fn the_newest_live_orchestrator_of_a_face_has_the_role_and_every_face_stays() {
        use crate::faces::{ATHENA, HEPH};
        let mut late_end = orchestrator("late", NOW - 10, HEPH);
        late_end.file.state = State::Ended;
        late_end.file.ended = Some(crate::session::Ended { at: NOW - 5 });
        let s = snapshot(
            &[
                late_end,
                orchestrator("old", NOW - 600, HEPH),
                orchestrator("new", NOW - 60, HEPH),
                orchestrator("backup", NOW - 900, ATHENA),
                orchestrator("promoted", NOW - 300, "bm_george"),
            ],
            NOW,
        );
        let mut role: Vec<&str> = s
            .sessions
            .iter()
            .filter(|v| v.orchestrator)
            .map(|v| v.session_id.as_str())
            .collect();
        role.sort_unstable();
        assert_eq!(role, ["backup", "new", "promoted"]);
        assert_eq!(
            card(&s, "old").face.as_deref(),
            Some(HEPH),
            "a worker's card now, his face still"
        );
        assert_eq!(card(&s, "late").face.as_deref(), Some(HEPH));
        assert_eq!(card(&s, "promoted").face.as_deref(), Some("bm_george"));
    }

    #[test]
    fn orchestrators_with_no_face_yet_each_keep_the_role() {
        let mut heph = orchestrator("heph", NOW - 100, "x");
        let mut athena = orchestrator("athena", NOW - 900, "x");
        heph.file.face = None;
        athena.file.face = None;
        let s = snapshot(&[heph, athena], NOW);
        assert!(card(&s, "heph").orchestrator && card(&s, "athena").orchestrator);
    }

    #[test]
    fn a_tie_on_start_goes_to_one_orchestrator() {
        let two = [
            orchestrator("a", NOW - 100, "bf_emma"),
            orchestrator("b", NOW - 100, "bf_emma"),
        ];
        let s = snapshot(&two, NOW);
        assert_eq!(s.sessions.iter().filter(|v| v.orchestrator).count(), 1);
        assert!(card(&s, "b").orchestrator);
    }

    #[test]
    fn view_carries_said() {
        let mut e = entry("a", State::Working, NOW - 400, NOW - 5);
        e.file.said = Some(Said {
            text: "narrating".into(),
            at: NOW - 350,
            cut: true,
        });
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.said.as_ref().unwrap().text, "narrating");
        assert_eq!(v.said.as_ref().unwrap().at, NOW - 350);
        let json = serde_json::to_value(v).unwrap();
        assert_eq!(json["said"]["cut"], true, "the wall is told of a cut");
    }

    #[test]
    fn view_carries_the_browser_mark_only_when_open() {
        let mut e = entry("a", State::Working, NOW - 400, NOW - 5);
        let json = |e: &Entry| serde_json::to_value(view(e, NOW).unwrap()).unwrap();
        assert!(json(&e).get("browser").is_none());
        e.file.browser = true;
        assert_eq!(json(&e)["browser"], serde_json::Value::Bool(true));
        e.file.ended = Some(crate::session::Ended { at: NOW - 10 });
        assert!(
            json(&e).get("browser").is_none(),
            "an ended card never shows the chip"
        );
    }
}
