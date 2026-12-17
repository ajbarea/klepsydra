//! What the strip and the wall show for each session: its status with that
//! status's time, in the order AJ reads them.

use std::collections::HashMap;

use serde::{Deserialize, Serialize};

use crate::ledger::{Receiver, Totals};
use crate::session::{Claude, Kind, Place, Said, SessionFile, State, Tmux, Touched};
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
    pub launch_dir: Option<String>,
    pub voice: Option<String>,
    pub status: Status,
    pub reason: Option<String>,
    pub status_at: i64,
    /// When the file last changed: the last hook activity, which moves while
    /// the state stays working.
    pub active_at: i64,
    #[serde(rename = "where")]
    pub place: Option<Place>,
    pub touched: Vec<Touched>,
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
    /// order never moves); the wall casts a character for a session with none
    /// of its own oldest first, so a card keeps its face. None from a hook
    /// that never stamped it.
    pub started_at: Option<i64>,
    /// Last request context tokens from its transcript.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub call_tokens: Option<u64>,
    /// The voice this card gave up to another card that keeps it
    /// (keep_faces_distinct), live or ended; the wall counts it in this card's
    /// place so no other card's face moves (castPicks). Left out when none.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ceded: Option<String>,
    /// The character the wall gives a session with no cast voice of its own
    /// (crate::picks), kept while it stays on the wall. Left out when none.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pick: Option<String>,
    /// The account it runs on; left out of the JSON when the hook never said.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub account: Option<crate::session::Account>,
    /// The fleet agent it was started as: its pick follows the agent across
    /// a relaunch (crate::picks). Left out when none.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub fleet_name: Option<String>,
    /// The engine running this session (e.g. "agy", "copilot", "claude").
    #[serde(skip_serializing_if = "Option::is_none")]
    pub engine: Option<String>,
    /// The model running this session if recorded.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub model: Option<serde_json::Value>,
    /// Heph, the orchestrator: the only session wearing Heph's face. Left
    /// out when false.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub orchestrator: bool,
    /// An ended orchestrator session (`f.orchestrator` and `status == Ended`):
    /// keeps its orchestrator face unless a live session wears it, and never
    /// counts as the live orchestrator or receives a worker pick. Left out when
    /// false.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub ended_orchestrator: bool,
    /// The orchestrator's chosen face (crate::picks::orchestrator_face); the
    /// wall reads the result as `pick`, so it stays out of the JSON.
    #[serde(skip)]
    pub orchestrator_face: Option<String>,
    /// When keryx last kept this session's spoken reply (`reply::written_at`),
    /// so the card can play it; left out of the JSON without one.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reply_at: Option<i64>,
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
            text: s.text.clone(),
            at: at(s.at),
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
        launch_dir: f.launch_dir.clone(),
        voice: f.voice.clone(),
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
        ceded: None,
        pick: None,
        account: f.account.clone(),
        fleet_name: f.fleet_name.clone(),
        engine: f.engine.clone(),
        model: f.model.clone(),
        orchestrator: f.orchestrator,
        ended_orchestrator: false,
        orchestrator_face: f.orchestrator_face.clone(),
        reply_at: None,
        browser: f.browser && f.ended.is_none(),
        marks: Marks {
            state_at: f.state_at,
            turns: f.counted_turns(),
        },
    })
}

/// The orchestrator's faces are its alone: a worker holding
/// Hephaestus's or Athena's voice gives it up, and an orchestrator (live or
/// ended) gives up any voice but its own face's, so it wears that face by its
/// pick (crate::picks) whatever voice keryx gave it. Runs before
/// keep_faces_distinct, so a worker's claim on those voices never costs it, and
/// a live orchestrator takes precedence over an ended one sharing its face.
fn reserve_heph(shown: &mut [(&SessionFile, View)]) {
    // Each face's orchestrator is the newest live session flagged so that wears
    // it, so an active one and its warm backup show side by side; an
    // ended old one keeps its own face without counting as the live orchestrator.
    let mut newest: HashMap<&'static str, (i64, String)> = HashMap::new();
    for (f, v) in shown.iter() {
        if v.orchestrator && v.status != Status::Ended {
            let key = (f.started_at.unwrap_or(0), v.session_id.clone());
            let best = newest
                .entry(crate::picks::orchestrator_face(v))
                .or_insert_with(|| key.clone());
            if key > *best {
                *best = key;
            }
        }
    }
    for (_, v) in shown.iter_mut() {
        let flagged = v.orchestrator;
        v.orchestrator = flagged
            && v.status != Status::Ended
            && newest
                .get(crate::picks::orchestrator_face(v))
                .is_some_and(|(_, id)| *id == v.session_id);
        v.ended_orchestrator = flagged && v.status == Status::Ended;
    }
    for (_, v) in shown.iter_mut() {
        let keep = match v.voice.as_deref() {
            None => true,
            Some(voice) if v.orchestrator || v.ended_orchestrator => {
                voice == crate::picks::orchestrator_face(v)
            }
            Some(voice) => !crate::picks::ORCHESTRATORS.contains(&voice),
        };
        if !keep {
            v.ceded = v.voice.take();
        }
    }
}

/// A face follows a voice, so sessions sharing one keep it by claim: a session
/// that has not ended before one that has, then a hold before a repo's home
/// voice, then the earlier start, then the lower session id. The keeper shows
/// the face; the others show a medallion, except a hold that has not
/// ended, since two holds of one voice are keryx's own choice once every voice
/// is in use. Only ending counts, never silence, so a held face changes with
/// its session's status at most once and never flips back; a session on a
/// repo's home voice also changes face when an edit moves it to another
/// repo's home voice.
fn keep_faces_distinct(shown: &mut [(&SessionFile, View)]) {
    let live = |v: &View| v.status != Status::Ended;
    let held = |f: &SessionFile| f.voice_from.as_deref() != Some("home");
    let claim = |f: &SessionFile, v: &View| {
        (
            !live(v),
            !held(f),
            f.started_at.unwrap_or(i64::MAX),
            f.session_id.clone(),
        )
    };
    let mut keeper: HashMap<String, (bool, bool, i64, String)> = HashMap::new();
    for (f, v) in shown.iter() {
        let claimed = if v.orchestrator {
            Some(crate::picks::orchestrator_face(v).to_string())
        } else {
            v.voice.clone()
        };
        if let Some(voice) = claimed {
            let c = claim(f, v);
            keeper
                .entry(voice)
                .and_modify(|k| {
                    if c < *k {
                        *k = c.clone();
                    }
                })
                .or_insert(c);
        }
    }
    for (f, v) in shown.iter_mut() {
        let keeps = match &v.voice {
            Some(voice) => {
                keeper.get(voice).is_some_and(|k| k.3 == f.session_id) || (live(v) && held(f))
            }
            None => true,
        };
        if !keeps {
            v.ceded = v.voice.take();
        }
    }
}

/// Every session to show, needing AJ first, the longest wait leading; then
/// errors, work in progress, finished work newest first, not started,
/// silent and ended.
pub fn snapshot(entries: &[Entry], now: i64) -> Snapshot {
    let mut shown: Vec<(&SessionFile, View)> = entries
        .iter()
        .filter_map(|e| view(e, now).map(|v| (&e.file, v)))
        .collect();
    reserve_heph(&mut shown);
    keep_faces_distinct(&mut shown);
    let mut sessions: Vec<View> = shown.into_iter().map(|(_, v)| v).collect();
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
            launch_dir: Some("/home/aj/ajsoftworks".into()),
            started_at: Some(state_at),
            voice: Some("am_fenrir".into()),
            voice_from: None,
            state,
            reason: None,
            state_at,
            place: None,
            touched: vec![],
            prompt: None,
            said: None,
            reply: None,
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
            fleet_name: None,
            orchestrator: false,
            orchestrator_face: None,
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
        });
        e.file.prompt = Some(Said {
            text: "p".into(),
            at: NOW - 300,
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
        e.file.reply = Some(Said {
            text: "r".into(),
            at: NOW - 360 + 600,
        });
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.status_at, NOW - 400);
        assert_eq!(v.place.as_ref().unwrap().at, NOW - 300);
        assert_eq!(v.touched[0].at, NOW - 350);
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
    /// A session started at `started` with `voice`, held or from a home.
    fn voiced(id: &str, started: i64, voice: &str, from: &str) -> Entry {
        let mut e = entry(id, State::Working, NOW - 10, NOW - 5);
        e.file.started_at = Some(started);
        e.file.voice = Some(voice.into());
        e.file.voice_from = Some(from.into());
        e
    }

    fn voice_of<'a>(s: &'a Snapshot, id: &str) -> Option<&'a str> {
        let v = s.sessions.iter().find(|v| v.session_id == id).unwrap();
        v.voice.as_deref()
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

    #[test]
    fn two_homes_of_one_voice_the_first_started_keeps_it() {
        let s = snapshot(
            &[
                voiced("b", NOW - 100, "bf_isabella", "home"),
                voiced("a", NOW - 200, "bf_isabella", "home"),
            ],
            NOW,
        );
        assert_eq!(voice_of(&s, "a"), Some("bf_isabella"));
        assert_eq!(voice_of(&s, "b"), None, "the later one shows a medallion");
    }

    #[test]
    fn hephs_voice_is_the_orchestrators_alone() {
        let mut worker = voiced("w", NOW - 900, crate::picks::HEPH, "hold");
        worker.file.fleet_name = Some("techne-evals".into());
        let mut orch = voiced("h", NOW - 100, "am_puck", "hold");
        orch.file.orchestrator = true;
        let s = snapshot(&[worker, orch], NOW);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert_eq!(
            voice_of(&s, "w"),
            None,
            "a worker gives Heph's voice up, however early"
        );
        assert_eq!(card("w").ceded.as_deref(), Some(crate::picks::HEPH));
        assert_eq!(card("w").fleet_name.as_deref(), Some("techne-evals"));
        assert_eq!(voice_of(&s, "h"), None, "Heph gives up any other voice");
        assert!(card("h").orchestrator);
        let mut orch = voiced("h", NOW - 100, crate::picks::HEPH, "hold");
        orch.file.orchestrator = true;
        let s = snapshot(&[orch], NOW);
        assert_eq!(
            voice_of(&s, "h"),
            Some(crate::picks::HEPH),
            "and keeps his own"
        );
    }

    #[test]
    fn athenas_voice_is_the_orchestrators_alone_and_athena_gives_up_hephs() {
        let worker = voiced("w", NOW - 900, crate::picks::ATHENA, "hold");
        let mut orch = voiced("a", NOW - 100, crate::picks::HEPH, "hold");
        orch.file.orchestrator = true;
        orch.file.orchestrator_face = Some(crate::picks::ATHENA.into());
        let s = snapshot(&[worker, orch], NOW);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert_eq!(voice_of(&s, "w"), None, "a worker gives Athena's voice up");
        assert_eq!(card("w").ceded.as_deref(), Some(crate::picks::ATHENA));
        assert_eq!(voice_of(&s, "a"), None, "Athena gives up Heph's voice");
        let mut orch = voiced("a", NOW - 100, crate::picks::ATHENA, "hold");
        orch.file.orchestrator = true;
        orch.file.orchestrator_face = Some(crate::picks::ATHENA.into());
        let s = snapshot(&[orch], NOW);
        assert_eq!(
            voice_of(&s, "a"),
            Some(crate::picks::ATHENA),
            "and keeps her own"
        );
    }

    #[test]
    fn only_the_newest_live_orchestrator_is_heph() {
        let mut old = gone("old", NOW - 900, crate::picks::HEPH, "hold", true);
        old.file.orchestrator = true;
        let mut new = voiced("new", NOW - 30, "am_puck", "hold");
        new.file.orchestrator = true;
        let s = snapshot(&[old.clone(), new], NOW);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert!(
            card("new").orchestrator && !card("old").orchestrator,
            "an ended Heph is not the live orchestrator"
        );
        assert_eq!(
            voice_of(&s, "old"),
            None,
            "an ended Heph yields to a live Heph on the same face"
        );
        // Alongside a live Athena (another face), the ended Heph still is not the live
        // orchestrator, yet keeps Heph's face.
        let mut athena = voiced("athena", NOW - 30, crate::picks::ATHENA, "hold");
        athena.file.orchestrator = true;
        athena.file.orchestrator_face = Some(crate::picks::ATHENA.into());
        let s = snapshot(&[old, athena], NOW);
        assert!(
            !s.sessions
                .iter()
                .find(|v| v.session_id == "old")
                .unwrap()
                .orchestrator
        );
        assert_eq!(voice_of(&s, "old"), Some(crate::picks::HEPH));
        // An ended one started later than the live one, and two live ones: the newest live.
        let mut late_end = gone("late", NOW - 10, crate::picks::HEPH, "hold", true);
        late_end.file.orchestrator = true;
        let mut live_old = voiced("live1", NOW - 600, "am_puck", "hold");
        live_old.file.orchestrator = true;
        let mut live_new = voiced("live2", NOW - 60, "am_puck", "hold");
        live_new.file.orchestrator = true;
        let s = snapshot(&[late_end, live_old, live_new], NOW);
        let heph: Vec<&str> = s
            .sessions
            .iter()
            .filter(|v| v.orchestrator)
            .map(|v| v.session_id.as_str())
            .collect();
        assert_eq!(heph, ["live2"]);
    }

    fn assign_snapshot(entries: &[Entry]) -> Snapshot {
        let mut s = snapshot(entries, NOW);
        crate::picks::Picks::default().assign(&mut s.sessions);
        s
    }

    fn face_of(v: &View) -> Option<&str> {
        v.voice.as_deref().or(v.pick.as_deref())
    }

    #[test]
    fn ended_athena_and_live_heph_both_show_their_own_faces() {
        let mut athena = gone("a", NOW - 900, crate::picks::ATHENA, "hold", true);
        athena.file.orchestrator = true;
        athena.file.orchestrator_face = Some(crate::picks::ATHENA.into());
        let mut heph = voiced("h", NOW - 30, crate::picks::HEPH, "hold");
        heph.file.orchestrator = true;
        heph.file.orchestrator_face = Some(crate::picks::HEPH.into());
        let s = assign_snapshot(&[athena, heph.clone()]);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert_eq!(card("a").ceded, None);
        assert_eq!(card("a").pick, None);
        assert_eq!(face_of(card("a")), Some(crate::picks::ATHENA));
        assert_eq!(face_of(card("h")), Some(crate::picks::HEPH));
        assert!(!card("a").orchestrator && card("a").ended_orchestrator);
        assert!(card("h").orchestrator);

        // Even when keryx was muted (no voice in file), ended Athena wears Athena via pick.
        let mut muted_athena = gone("am", NOW - 900, crate::picks::ATHENA, "hold", true);
        muted_athena.file.voice = None;
        muted_athena.file.voice_from = None;
        muted_athena.file.orchestrator = true;
        muted_athena.file.orchestrator_face = Some(crate::picks::ATHENA.into());
        let s = assign_snapshot(&[muted_athena, heph]);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert!(!card("am").orchestrator && card("am").ended_orchestrator);
        assert_eq!(face_of(card("am")), Some(crate::picks::ATHENA));
        assert_eq!(face_of(card("h")), Some(crate::picks::HEPH));
    }

    #[test]
    fn ended_athena_with_live_athena_shows_medallion_and_no_worker_wears_athena() {
        let mut ended = gone("old", NOW - 900, crate::picks::ATHENA, "hold", true);
        ended.file.orchestrator = true;
        ended.file.orchestrator_face = Some(crate::picks::ATHENA.into());
        let mut live = voiced("live", NOW - 30, crate::picks::ATHENA, "hold");
        live.file.orchestrator = true;
        live.file.orchestrator_face = Some(crate::picks::ATHENA.into());
        let mut workers: Vec<Entry> = (0..20)
            .map(|i| {
                let mut e = entry(&format!("w{i}"), State::Working, NOW - 10, NOW - 5);
                e.file.voice = None;
                e.file.started_at = Some(NOW - 500 + i);
                e
            })
            .collect();
        workers.push(ended.clone());
        workers.push(live);
        let s = assign_snapshot(&workers);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert!(card("live").orchestrator);
        assert_eq!(face_of(card("live")), Some(crate::picks::ATHENA));
        assert_eq!(card("old").voice, None);
        assert_eq!(card("old").pick, None);
        assert_eq!(face_of(card("old")), None, "ended Athena shows medallion");
        assert!(!card("old").orchestrator && card("old").ended_orchestrator);
        assert!(
            s.sessions
                .iter()
                .filter(|v| v.session_id.starts_with('w'))
                .all(|v| face_of(v) != Some(crate::picks::ATHENA)),
            "no worker pick is Athena"
        );

        // Live Athena with another voice (ceded in reserve_heph -> wears Athena via pick)
        // still takes precedence over ended Athena.
        let mut live_puck = voiced("live_puck", NOW - 30, "am_puck", "hold");
        live_puck.file.orchestrator = true;
        live_puck.file.orchestrator_face = Some(crate::picks::ATHENA.into());
        let s = assign_snapshot(&[ended, live_puck]);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert_eq!(face_of(card("live_puck")), Some(crate::picks::ATHENA));
        assert_eq!(face_of(card("old")), None);
    }

    #[test]
    fn ended_orchestrator_without_face_keeps_heph_unless_live_heph_exists() {
        let mut old = gone("old", NOW - 900, crate::picks::HEPH, "hold", true);
        old.file.orchestrator = true;
        old.file.orchestrator_face = None;
        let s = assign_snapshot(&[old.clone()]);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert_eq!(face_of(card("old")), Some(crate::picks::HEPH));
        assert!(!card("old").orchestrator && card("old").ended_orchestrator);

        let mut muted = gone("old_muted", NOW - 900, crate::picks::HEPH, "hold", true);
        muted.file.voice = None;
        muted.file.voice_from = None;
        muted.file.orchestrator = true;
        muted.file.orchestrator_face = None;
        let s = assign_snapshot(&[muted.clone()]);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert_eq!(face_of(card("old_muted")), Some(crate::picks::HEPH));

        let mut live_heph = voiced("live", NOW - 30, crate::picks::HEPH, "hold");
        live_heph.file.orchestrator = true;
        let s = assign_snapshot(&[old, live_heph.clone()]);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert_eq!(face_of(card("live")), Some(crate::picks::HEPH));
        assert_eq!(
            face_of(card("old")),
            None,
            "medallion when live Heph exists"
        );

        let s = assign_snapshot(&[muted, live_heph]);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert_eq!(face_of(card("live")), Some(crate::picks::HEPH));
        assert_eq!(
            face_of(card("old_muted")),
            None,
            "muted old orchestrator also shows medallion when live Heph exists"
        );
    }

    #[test]
    fn hephaestus_and_athena_each_keep_a_live_orchestrator_card() {
        let mut heph = voiced("h", NOW - 600, crate::picks::HEPH, "hold");
        heph.file.orchestrator = true;
        heph.file.orchestrator_face = Some(crate::picks::HEPH.into());
        let mut athena = voiced("a", NOW - 30, crate::picks::ATHENA, "hold");
        athena.file.orchestrator = true;
        athena.file.orchestrator_face = Some(crate::picks::ATHENA.into());
        let s = snapshot(&[heph, athena], NOW);
        let card = |id: &str| s.sessions.iter().find(|v| v.session_id == id).unwrap();
        assert!(
            card("h").orchestrator && card("a").orchestrator,
            "the active one and its backup are both orchestrators (#244)"
        );
        assert_eq!(voice_of(&s, "h"), Some(crate::picks::HEPH));
        assert_eq!(voice_of(&s, "a"), Some(crate::picks::ATHENA));
    }

    #[test]
    fn a_hold_beats_a_home_however_late_it_started() {
        let s = snapshot(
            &[
                voiced("home", NOW - 900, "bf_isabella", "home"),
                voiced("held", NOW - 100, "bf_isabella", "hold"),
            ],
            NOW,
        );
        assert_eq!(voice_of(&s, "held"), Some("bf_isabella"));
        assert_eq!(voice_of(&s, "home"), None);
    }

    /// `voiced`, ended or gone silent: a file and a beat both long past.
    fn gone(id: &str, started: i64, voice: &str, from: &str, ended: bool) -> Entry {
        let mut e = voiced(id, started, voice, from);
        if ended {
            e.file.state = State::Ended;
            e.file.ended = Some(Ended { at: NOW - 60 });
        } else {
            e.modified = NOW - 3600;
            e.file.state_at = NOW - 3600;
            e.file.written_at = Some(NOW - 3600);
            e.beat = Some((NOW - 3600, None));
        }
        e
    }

    #[test]
    fn after_clear_the_live_session_keeps_the_face_not_the_ended_one() {
        let s = snapshot(
            &[
                gone("old", NOW - 900, "bf_isabella", "home", true),
                voiced("new", NOW - 30, "bf_isabella", "home"),
            ],
            NOW,
        );
        assert_eq!(voice_of(&s, "new"), Some("bf_isabella"));
        assert_eq!(voice_of(&s, "old"), None);
        let ceded = |id: &str| {
            s.sessions
                .iter()
                .find(|v| v.session_id == id)
                .unwrap()
                .ceded
                .clone()
        };
        assert_eq!(
            ceded("old").as_deref(),
            Some("bf_isabella"),
            "the card that gave its voice names it, so the wall counts it in that card's place"
        );
        assert_eq!(ceded("new"), None);
    }

    #[test]
    fn silence_never_moves_a_face() {
        // The first started keeps the face whether it is live or silent, so a
        // session missing beats does not swap faces back and forth.
        for quiet in [false, true] {
            let first = if quiet {
                gone("a", NOW - 900, "bf_isabella", "home", false)
            } else {
                voiced("a", NOW - 900, "bf_isabella", "home")
            };
            let s = snapshot(&[first, voiced("b", NOW - 30, "bf_isabella", "home")], NOW);
            let a = s.sessions.iter().find(|v| v.session_id == "a").unwrap();
            assert_eq!(
                a.status,
                if quiet {
                    Status::Silent
                } else {
                    Status::Working
                }
            );
            assert_eq!(voice_of(&s, "a"), Some("bf_isabella"), "silent: {quiet}");
            assert_eq!(voice_of(&s, "b"), None, "silent: {quiet}");
        }
    }

    #[test]
    fn a_silent_hold_keeps_its_face_beside_a_live_hold() {
        let s = snapshot(
            &[
                gone("quiet", NOW - 900, "am_fenrir", "hold", false),
                voiced("busy", NOW - 30, "am_fenrir", "hold"),
            ],
            NOW,
        );
        assert_eq!(voice_of(&s, "quiet"), Some("am_fenrir"));
        assert_eq!(voice_of(&s, "busy"), Some("am_fenrir"));
    }

    #[test]
    fn an_ended_hold_gives_way_to_the_live_hold_of_its_terminal() {
        let s = snapshot(
            &[
                gone("old", NOW - 900, "am_fenrir", "hold", true),
                voiced("new", NOW - 30, "am_fenrir", "hold"),
            ],
            NOW,
        );
        assert_eq!(voice_of(&s, "new"), Some("am_fenrir"));
        assert_eq!(voice_of(&s, "old"), None);
    }

    #[test]
    fn two_holds_of_one_voice_both_stay() {
        let s = snapshot(
            &[
                voiced("a", NOW - 200, "am_fenrir", "hold"),
                voiced("b", NOW - 100, "am_fenrir", "hold"),
            ],
            NOW,
        );
        assert_eq!(voice_of(&s, "a"), Some("am_fenrir"));
        assert_eq!(
            voice_of(&s, "b"),
            Some("am_fenrir"),
            "keryx repeats a voice once all are in use"
        );
    }

    #[test]
    fn homes_of_different_voices_both_stay() {
        let s = snapshot(
            &[
                voiced("a", NOW - 200, "bf_isabella", "home"),
                voiced("b", NOW - 100, "am_adam", "home"),
            ],
            NOW,
        );
        assert_eq!(voice_of(&s, "a"), Some("bf_isabella"));
        assert_eq!(voice_of(&s, "b"), Some("am_adam"));
    }

    #[test]
    fn a_tie_on_start_goes_to_the_lower_session_id() {
        let s = snapshot(
            &[
                voiced("b", NOW - 100, "bf_isabella", "home"),
                voiced("a", NOW - 100, "bf_isabella", "home"),
            ],
            NOW,
        );
        assert_eq!(voice_of(&s, "a"), Some("bf_isabella"));
        assert_eq!(voice_of(&s, "b"), None);
    }

    #[test]
    fn view_carries_said() {
        let mut e = entry("a", State::Working, NOW - 400, NOW - 5);
        e.file.said = Some(Said {
            text: "narrating".into(),
            at: NOW - 350,
        });
        let v = view(&e, NOW).unwrap();
        assert_eq!(v.said.as_ref().unwrap().text, "narrating");
        assert_eq!(v.said.as_ref().unwrap().at, NOW - 350);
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
