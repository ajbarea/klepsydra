//! The wall's two lists, each a markdown file read for its panel: the queue
//! file, the agents' to-do list, and the Needs you file, AJ's. The queue
//! file's path is `queue.json`'s in the data folder (set from Settings or by a
//! session, which may name who keeps the file), else the `queue_path` pref,
//! else `claude-queue.md` on the Desktop. The Needs you file's is
//! `needs.json`'s, else `needs-you.md` beside the queue file. The app only
//! reads them.

use std::path::{Path, PathBuf};
use std::sync::mpsc::{channel, Receiver, Sender};
use std::time::{Duration, Instant, SystemTime};

use notify::{EventKind, RecommendedWatcher, RecursiveMode, Watcher};
use serde::Serialize;
use serde_json::Value;

use crate::bounded::{read_text, read_text_stamped, Follow, Refused};
use crate::memo::Memo;
use crate::watch::incarnation;

/// The default file's name, in the Desktop folder.
pub const FILE_NAME: &str = "claude-queue.md";
/// The prefs.json key that overrides the default path.
pub const PREF: &str = "queue_path";
/// The data folder's file naming the queue file and who keeps it.
pub const KEEPER: &str = "queue.json";
/// The Needs you file's default name, beside the queue file.
pub const NEEDS_FILE_NAME: &str = "needs-you.md";

/// Which of the wall's two lists a file is.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum List {
    #[default]
    Queue,
    Needs,
}

impl List {
    /// The data folder's file naming this list's file and who keeps it.
    pub const fn keeper(self) -> &'static str {
        match self {
            List::Queue => KEEPER,
            List::Needs => "needs.json",
        }
    }

    /// The list's file as its panel's lines name it.
    const fn noun(self) -> &'static str {
        match self {
            List::Queue => "queue file",
            List::Needs => "Needs you file",
        }
    }

    /// The list's path as its panel's lines name it.
    const fn path_noun(self) -> &'static str {
        match self {
            List::Queue => "queue path",
            List::Needs => "Needs you path",
        }
    }
}
/// A path and a name; more than this is not that file.
const KEEPER_MAX_BYTES: u64 = 4 * 1024;
/// The longest keeper's name shown; a longer one is dropped, not cut.
pub const BY_MAX_CHARS: usize = 80;
/// The app writes a few keys to prefs.json; more than this is not its file.
const PREFS_MAX_BYTES: u64 = 64 * 1024;
/// More than this is not a to-do list. At the cap, the slowest of 20
/// worst-case files (262,144 `[`) took the panel a median 471 ms to parse,
/// walk and count (node 24, 5 runs); a runaway file past it is refused rather
/// than parsed on every save.
pub const MAX_BYTES: u64 = 256 * 1024;
/// A burst of writes (an editor's save, an agent's rewrite) is one re-read
/// once the folder has been quiet this long...
const QUIET: Duration = Duration::from_millis(250);
/// ...or this long after the first event, should the writes never pause.
const SETTLE_CAP: Duration = Duration::from_secs(1);

/// What the panel shows: the file's text, or one line saying why there is none.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct QueueView {
    /// The path read, when there is one to name.
    pub path: Option<String>,
    pub text: Option<String>,
    pub problem: Option<String>,
    /// No file at the path yet: the panel's empty state, not a fault.
    pub missing: bool,
    /// Who keeps the file, as `queue.json` names them.
    pub kept_by: Option<String>,
    /// The keryx voice of the session that set the file, as the fleet hook
    /// recorded it: the panel names that character in the theme worn.
    pub kept_voice: Option<String>,
}

/// The queue file's path: the `queue_path` pref when set, else
/// `claude-queue.md` in `desktop`, the Desktop known folder the app resolves.
pub fn resolve(pref: Option<&Value>, desktop: Option<PathBuf>) -> Result<PathBuf, String> {
    match pref {
        None | Some(Value::Null) => desktop
            .filter(|d| d.is_absolute())
            .map(|d| d.join(FILE_NAME))
            .ok_or_else(|| format!("No Desktop folder was found; set {PREF} in prefs.json.")),
        Some(v) => absolute(v, &format!("{PREF} in prefs.json")),
    }
}

/// `v` as an absolute path, or why not, naming `source`.
fn absolute(v: &Value, source: &str) -> Result<PathBuf, String> {
    match v {
        Value::String(s) if Path::new(s).is_absolute() => Ok(PathBuf::from(s)),
        Value::String(s) => Err(format!("{source} is not an absolute path: {s:?}.")),
        _ => Err(format!("{source} is not a path.")),
    }
}

/// The queue file `queue.json` names, and who keeps it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Kept {
    pub path: Result<PathBuf, String>,
    pub by: Option<String>,
    pub voice: Option<String>,
}

/// Whether `v` is a keryx voice id as the hook records one ("am_michael"):
/// lower-case letters and digits around one `_`, at most 40 characters.
fn is_voice(v: &str) -> bool {
    v.len() <= 40
        && v.split_once('_').is_some_and(|(a, b)| {
            !a.is_empty()
                && !b.is_empty()
                && (a.bytes().chain(b.bytes()))
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit())
        })
}

/// The small files that name the two lists' paths, each read again only when
/// it changed: a follower keeps one for as long as it runs, a click makes its own.
#[derive(Debug, Default)]
pub struct Sources {
    queue: Memo<Kept>,
    needs: Memo<Kept>,
    pref: Memo<Result<Option<Value>, String>>,
}

impl Sources {
    /// `list`'s keeper file (`queue.json`, `needs.json`) in the data folder
    /// `dir`, or None when there is none. One that will not read or parse names
    /// no file, so the panel says so rather than quietly following another.
    pub fn kept(&mut self, dir: Option<&Path>, list: List) -> Option<Kept> {
        let file = dir?.join(list.keeper());
        let memo = match list {
            List::Queue => &mut self.queue,
            List::Needs => &mut self.needs,
        };
        let kept = memo.one(&file, || {
            read_text_stamped(&file, KEEPER_MAX_BYTES).map(|(t, s)| (kept_of(&t, list), s))
        });
        match kept {
            Ok(kept) => Some(kept),
            Err(Refused::Missing) => None,
            Err(_) => Some(broken(list, "could not be read")),
        }
    }

    /// The `queue_path` pref from the prefs.json at `prefs`, or None when there
    /// is no such file or key. A prefs.json that will not read or parse is an
    /// error: the panel says so rather than quietly reading the Desktop file.
    pub fn pref(&mut self, prefs: Option<&Path>) -> Result<Option<Value>, String> {
        let Some(prefs) = prefs else {
            return Ok(None);
        };
        let read = self.pref.one(prefs, || {
            read_text_stamped(prefs, PREFS_MAX_BYTES).map(|(t, s)| (pref_of(&t), s))
        });
        match read {
            Ok(pref) => pref,
            Err(Refused::Missing) => Ok(None),
            Err(why) => {
                let reason = match why {
                    Refused::Unreadable(e) => e.to_string(),
                    Refused::TooLarge => format!("over {} KB", PREFS_MAX_BYTES / 1024),
                    Refused::NotUtf8 => "not UTF-8 text".into(),
                    Refused::Missing | Refused::NotFile => "not a regular file".into(),
                };
                Err(format!(
                    "prefs.json could not be read ({reason}), so the queue path is unknown."
                ))
            }
        }
    }
}

/// A keeper file of `list` that names no path, and `why`.
fn broken(list: List, why: &str) -> Kept {
    Kept {
        path: Err(format!(
            "{} {why}, so the {} is unknown.",
            list.keeper(),
            list.path_noun()
        )),
        by: None,
        voice: None,
    }
}

/// What the keeper file's `text` says. A `by` that is not a short plain name
/// is dropped.
fn kept_of(text: &str, list: List) -> Kept {
    let keeper = list.keeper();
    let Ok(Value::Object(map)) = serde_json::from_str::<Value>(text) else {
        return broken(list, "could not be parsed");
    };
    let by = map
        .get("by")
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|b| !b.is_empty() && b.chars().count() <= BY_MAX_CHARS)
        .filter(|b| !b.chars().any(char::is_control))
        .map(str::to_owned);
    let voice = map
        .get("voice")
        .and_then(Value::as_str)
        .filter(|v| is_voice(v))
        .map(str::to_owned);
    let path = match map.get("path") {
        Some(v) => absolute(v, &format!("path in {keeper}")),
        None => Err(format!("{keeper} names no path.")),
    };
    Kept { path, by, voice }
}

/// Write `queue.json` in `dir` naming `path`, kept by `by`: a new file renamed
/// over the old, so a reader never sees half of one.
pub fn keep(dir: &Path, path: &Path, by: Option<&str>) -> std::io::Result<()> {
    keep_in(dir, path, by, List::Queue)
}

/// Write `list`'s keeper file in `dir` naming `path`, kept by `by`.
pub fn keep_in(dir: &Path, path: &Path, by: Option<&str>, list: List) -> std::io::Result<()> {
    let keeper = list.keeper();
    let body = serde_json::json!({ "path": path, "by": by });
    std::fs::create_dir_all(dir)?;
    let tmp = dir.join(format!("{keeper}.tmp"));
    std::fs::write(&tmp, format!("{body}\n"))?;
    std::fs::rename(&tmp, dir.join(keeper))
}

/// The `queue_path` key in prefs.json's `text`.
fn pref_of(text: &str) -> Result<Option<Value>, String> {
    match serde_json::from_str::<Value>(crate::bounded::without_bom(text)) {
        Ok(Value::Object(map)) => Ok(map.get(PREF).cloned()),
        _ => Err("prefs.json could not be parsed, so the queue path is unknown.".into()),
    }
}

/// The Needs you file's default: `needs-you.md` beside the queue file, so a
/// folder of lists needs one choice. A queue path that is unknown leaves it
/// unknown too.
pub fn needs_beside(queue: &Result<PathBuf, String>) -> Result<PathBuf, String> {
    match queue {
        Ok(q) => q
            .parent()
            .map(|d| d.join(NEEDS_FILE_NAME))
            .ok_or_else(|| "The queue file has no folder to find needs-you.md in.".into()),
        Err(why) => Err(format!("{why} The Needs you file sits beside it.")),
    }
}

/// `needs` unless it names the queue file itself (as a `queue.json` that
/// pointed at needs-you.md before the two lists would): then one list would
/// show twice and the queue not at all, so the Needs you list says why
/// instead. Paths match without case, as NTFS names do.
pub fn not_the_queue(
    needs: Result<PathBuf, String>,
    queue: &Result<PathBuf, String>,
) -> Result<PathBuf, String> {
    let same = |a: &Path, b: &Path| {
        a.to_string_lossy().to_lowercase() == b.to_string_lossy().to_lowercase()
    };
    match (needs, queue) {
        (Ok(n), Ok(q)) if same(&n, q) => Err(format!(
            "The Needs you file is the queue file itself ({}): point the queue at the agents' list \
             (queue set) or name another Needs you file (needs set).",
            n.display()
        )),
        (needs, _) => needs,
    }
}

/// Read the queue file at `path`, or say why there is nothing to show.
pub fn view(path: &Result<PathBuf, String>) -> QueueView {
    view_of(path, List::Queue)
}

/// Read `list`'s file at `path`, or say why there is nothing to show.
pub fn view_of(path: &Result<PathBuf, String>, list: List) -> QueueView {
    match path {
        Ok(p) => shown(p, read_text(p, MAX_BYTES), list),
        Err(why) => QueueView {
            path: None,
            text: None,
            problem: Some(why.clone()),
            missing: false,
            kept_by: None,
            kept_voice: None,
        },
    }
}

/// `list`'s file at `path`, as `read` came back.
fn shown(path: &Path, read: Result<String, Refused>, list: List) -> QueueView {
    let mut missing = false;
    let (text, problem) = match read {
        Ok(t) => (Some(crate::bounded::without_bom(&t).to_owned()), None),
        Err(why) => {
            missing = matches!(why, Refused::Missing);
            (None, Some(say(&why, list)))
        }
    };
    QueueView {
        path: Some(path.display().to_string()),
        text,
        problem,
        missing,
        kept_by: None,
        kept_voice: None,
    }
}

fn say(why: &Refused, list: List) -> String {
    let (file, path) = (list.noun(), list.path_noun());
    match why {
        Refused::Missing => format!("No {file} at this path."),
        Refused::NotFile => {
            format!("The {path} is not a regular file (a folder, link or pipe), so it is not read.")
        }
        Refused::TooLarge => format!(
            "The {file} is over {} KB, so it is not read.",
            MAX_BYTES / 1024
        ),
        Refused::Unreadable(e) => format!("The {file} could not be read: {e}."),
        Refused::NotUtf8 => format!("The {file} is not UTF-8 text, so it is not read."),
    }
}

/// Whether `event` may have changed the file named `name` in the watched
/// folder. Opens and closes are reads, the reader's own among them.
fn touches(name: &str, res: &notify::Result<notify::Event>) -> bool {
    let Ok(event) = res else {
        return true;
    };
    if matches!(event.kind, EventKind::Access(_)) {
        return false;
    }
    // A write lands as a rename over the name, or straight into it; NTFS
    // matches names without case.
    event.paths.iter().any(|p| {
        p.file_name()
            .and_then(|n| n.to_str())
            .is_some_and(|n| n.eq_ignore_ascii_case(name))
    })
}

/// Follows one list's file: a watch on its folder for prompt updates, and a
/// look at its stamp every time `step` times out, for a folder the watcher
/// cannot see. The file is read only when one of them says it changed.
pub struct Follower {
    list: List,
    tx: Sender<()>,
    rx: Receiver<()>,
    watcher: Option<RecommendedWatcher>,
    /// The file the watch is for, and its folder's incarnation.
    watched: Option<(PathBuf, Option<u64>)>,
    /// The path the last step read, so a changed one is read at once.
    followed: Option<Result<PathBuf, String>>,
    /// Who keeps the file, and their voice, for the views `step` returns.
    kept_by: Option<String>,
    kept_voice: Option<String>,
    last: Option<QueueView>,
    follow: Follow,
}

impl Default for Follower {
    fn default() -> Self {
        let (tx, rx) = channel();
        Follower {
            list: List::Queue,
            tx,
            rx,
            watcher: None,
            watched: None,
            followed: None,
            kept_by: None,
            kept_voice: None,
            last: None,
            follow: Follow::default(),
        }
    }
}

impl Follower {
    /// A follower of `list`'s file, whose lines name that file.
    pub fn new(list: List) -> Self {
        Follower {
            list,
            ..Follower::default()
        }
    }

    /// Name who keeps the file, and their voice, in the views from the next
    /// `step` on.
    pub fn keep(&mut self, by: Option<String>, voice: Option<String>) {
        self.kept_by = by;
        self.kept_voice = voice;
    }

    /// Watch `path`'s folder, once it exists and anew when the path or the
    /// folder changes. A watcher that cannot start leaves the re-read.
    fn attach(&mut self, path: Option<&Path>) {
        let target = path.and_then(|p| Some((p, p.parent()?, p.file_name()?.to_str()?)));
        let Some((file, dir, name)) = target.filter(|(_, d, _)| d.is_dir()) else {
            self.watcher = None;
            self.watched = None;
            return;
        };
        let now = (file.to_path_buf(), incarnation(dir));
        if self.watcher.is_some() && self.watched.as_ref() == Some(&now) {
            return;
        }
        let tx = self.tx.clone();
        let name = name.to_owned();
        self.watcher = notify::recommended_watcher(move |res| {
            if touches(&name, &res) {
                let _ = tx.send(());
            }
        })
        .and_then(|mut w| {
            w.watch(dir, RecursiveMode::NonRecursive)?;
            Ok(w)
        })
        .ok();
        self.watched = Some(now);
    }

    /// Wait up to `timeout` for a change to `path`, let a burst of writes
    /// settle, then read it if it changed; a path other than the last step's is
    /// read at once. Returns the view when it differs from the last one returned.
    pub fn step(&mut self, path: &Result<PathBuf, String>, timeout: Duration) -> Option<QueueView> {
        self.attach(path.as_deref().ok());
        let moved = self.followed.as_ref() != Some(path);
        self.followed = Some(path.clone());
        let woken = !moved && self.rx.recv_timeout(timeout).is_ok();
        if woken {
            let cap = Instant::now() + SETTLE_CAP;
            while let Some(left) = cap.checked_duration_since(Instant::now()) {
                if self.rx.recv_timeout(left.min(QUIET)).is_err() {
                    break;
                }
            }
        }
        if moved || woken {
            // The watch's word, or another path: read whatever the stamp says.
            self.follow.forget();
        }
        let view = match path {
            Ok(p) => match (self.follow.look(p, MAX_BYTES), &self.last) {
                (None, Some(last)) => last.clone(),
                (read, _) => shown(p, read.unwrap_or(Err(Refused::Missing)), self.list),
            },
            Err(_) => {
                self.follow = Follow::default();
                view_of(path, self.list)
            }
        };
        let next = QueueView {
            kept_by: self.kept_by.clone(),
            kept_voice: self.kept_voice.clone(),
            ..view
        };
        if self.last.as_ref() == Some(&next) {
            return None;
        }
        self.last = Some(next.clone());
        Some(next)
    }

    /// When the file was last written as it was last read, in epoch seconds.
    pub fn written_at(&self) -> Option<i64> {
        let at = self
            .follow
            .written()?
            .duration_since(SystemTime::UNIX_EPOCH)
            .ok()?;
        i64::try_from(at.as_secs()).ok()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::memo;
    use crate::scan::tests::Scratch;
    use serde_json::json;

    const QUEUE: &str = "# Claude queue\n\n## Needs you\n\n1. **One.**\n";

    #[test]
    fn the_default_is_the_desktop_file() {
        let desktop = Scratch::new("queue-desktop");
        assert_eq!(
            resolve(None, Some(desktop.0.clone())),
            Ok(desktop.0.join("claude-queue.md"))
        );
        assert_eq!(
            resolve(Some(&Value::Null), Some(desktop.0.clone())),
            Ok(desktop.0.join("claude-queue.md")),
            "a null pref is no pref"
        );
        let none = resolve(None, None).unwrap_err();
        assert!(none.contains("No Desktop folder"), "{none}");
        assert!(
            resolve(None, Some(PathBuf::from("Desktop"))).is_err(),
            "a relative Desktop would read from the working folder"
        );
    }

    #[test]
    fn the_pref_overrides_the_default() {
        let elsewhere = Scratch::new("queue-pref");
        let file = elsewhere.0.join("todo.md");
        let pref = json!(file.to_str().unwrap());
        assert_eq!(resolve(Some(&pref), Some(PathBuf::from("/desk"))), Ok(file));
        for (bad, says) in [
            (json!("todo.md"), "not an absolute path"),
            (json!(""), "not an absolute path"),
            (json!(7), "not a path"),
            (json!(["/a.md"]), "not a path"),
        ] {
            let err = resolve(Some(&bad), Some(PathBuf::from("/desk"))).unwrap_err();
            assert!(err.contains(says), "{bad}: {err}");
        }
    }

    #[test]
    fn queue_json_carries_the_keepers_voice_when_the_hook_recorded_one() {
        let dir = Scratch::new("queue-voice");
        let path = dir.0.join("q.md");
        let write = |voice: Value| {
            let body = json!({ "path": path, "by": "Heph (orchestrator)", "voice": voice });
            std::fs::write(dir.0.join(KEEPER), body.to_string()).unwrap();
        };
        write(json!("am_michael"));
        let k = kept(Some(&dir.0)).unwrap();
        assert_eq!(
            (k.by.as_deref(), k.voice.as_deref()),
            (Some("Heph (orchestrator)"), Some("am_michael"))
        );
        for bad in [
            json!(null),
            json!(""),
            json!("Hermes"),
            json!("am_michael; x"),
            json!("am-michael"),
            json!(7),
            json!("af_heart(0.5)+af_bella(0.5)"),
            json!(format!("a_{}", "x".repeat(40))),
        ] {
            write(bad.clone());
            assert_eq!(kept(Some(&dir.0)).unwrap().voice, None, "{bad}");
        }
        let mut f = Follower::default();
        f.keep(Some("Heph".into()), Some("am_michael".into()));
        let v = f.step(&Ok(path.clone()), Duration::ZERO).unwrap();
        assert_eq!(
            (v.kept_by.as_deref(), v.kept_voice.as_deref()),
            (Some("Heph"), Some("am_michael"))
        );
        f.keep(Some("Heph".into()), None);
        let v = f
            .step(&Ok(path), Duration::ZERO)
            .expect("a dropped voice is a new view");
        assert_eq!(v.kept_voice, None);
    }

    #[test]
    fn queue_json_names_the_file_and_who_keeps_it() {
        let dir = Scratch::new("queue-kept");
        assert_eq!(kept(None), None, "no data folder");
        assert_eq!(kept(Some(&dir.0)), None, "no queue.json");
        let file = dir.0.join("todo.md");
        keep(&dir.0, &file, Some("Hermes (orchestrator)")).unwrap();
        assert_eq!(
            kept(Some(&dir.0)),
            Some(Kept {
                path: Ok(file.clone()),
                by: Some("Hermes (orchestrator)".into()),
                voice: None,
            })
        );
        assert!(!dir.0.join("queue.json.tmp").exists(), "renamed over");
        keep(&dir.0, &file, None).unwrap();
        assert_eq!(kept(Some(&dir.0)).unwrap().by, None, "chosen in Settings");
        let long = "x".repeat(BY_MAX_CHARS + 1);
        for by in [
            json!(""),
            json!("  "),
            json!(7),
            json!(long),
            json!("a\u{7}b"),
        ] {
            dir.write("queue.json", &json!({"path": file, "by": by}).to_string());
            assert_eq!(kept(Some(&dir.0)).unwrap().by, None, "{by}");
        }
        dir.write(
            "queue.json",
            &json!({"path": file, "by": "x".repeat(BY_MAX_CHARS)}).to_string(),
        );
        assert!(
            kept(Some(&dir.0)).unwrap().by.is_some(),
            "the cap itself shows"
        );
    }

    #[test]
    fn a_broken_queue_json_names_no_file() {
        let dir = Scratch::new("queue-kept-broken");
        for (text, says) in [
            ("{", "could not be parsed"),
            ("[]", "could not be parsed"),
            ("{}", "names no path"),
            (r#"{"path":"todo.md"}"#, "not an absolute path"),
            (r#"{"path":7}"#, "not a path"),
        ] {
            dir.write("queue.json", text);
            let err = kept(Some(&dir.0)).unwrap().path.unwrap_err();
            assert!(err.contains(says), "{text}: {err}");
        }
        dir.write("queue.json", &"x".repeat(KEEPER_MAX_BYTES as usize + 1));
        let err = kept(Some(&dir.0)).unwrap().path.unwrap_err();
        assert!(err.contains("could not be read"), "{err}");
    }

    #[test]
    fn a_missing_file_is_the_empty_state_and_the_keeper_rides_along() {
        let dir = Scratch::new("queue-missing");
        let path = Ok(dir.0.join("none.md"));
        assert!(view(&path).missing);
        dir.write("q.md", QUEUE);
        assert!(!view(&Ok(dir.0.join("q.md"))).missing);
        std::fs::create_dir(dir.0.join("folder.md")).unwrap();
        assert!(
            !view(&Ok(dir.0.join("folder.md"))).missing,
            "a folder is a fault"
        );
        assert!(!view(&Err("x".into())).missing);
        let mut f = Follower::default();
        let first = f.step(&path, Duration::ZERO).unwrap();
        assert_eq!(first.kept_by, None);
        f.keep(Some("Hermes".into()), None);
        let named = f
            .step(&path, Duration::ZERO)
            .expect("a new keeper is a new view");
        assert_eq!(named.kept_by.as_deref(), Some("Hermes"));
        assert_eq!(f.step(&path, Duration::ZERO), None, "unchanged");
    }

    fn problem(path: &Path) -> String {
        let v = view(&Ok(path.to_path_buf()));
        assert_eq!(v.text, None);
        assert_eq!(v.path.as_deref(), path.to_str());
        v.problem.expect("a problem")
    }

    #[test]
    fn the_pref_is_read_from_prefs_json_and_a_broken_one_says_so() {
        let dir = Scratch::new("queue-prefs");
        let prefs = dir.0.join("prefs.json");
        assert_eq!(pref(None), Ok(None), "no data folder");
        assert_eq!(pref(Some(&prefs)), Ok(None), "no prefs.json yet");
        dir.write("prefs.json", "\u{feff}{\"queue_path\":\"/q/marked.md\"}");
        assert_eq!(
            pref(Some(&prefs)),
            Ok(Some(serde_json::json!("/q/marked.md")))
        );
        dir.write("prefs.json", r#"{"zoom":2}"#);
        assert_eq!(pref(Some(&prefs)), Ok(None), "no queue_path");
        dir.write("prefs.json", r#"{"zoom":2,"queue_path":"/q/todo.md"}"#);
        assert_eq!(pref(Some(&prefs)), Ok(Some(json!("/q/todo.md"))));
        for (text, says) in [
            (r#"{"queue_path":"/q/todo.md""#, "could not be parsed"),
            ("[1]", "could not be parsed"),
            ("", "could not be parsed"),
        ] {
            dir.write("prefs.json", text);
            let err = pref(Some(&prefs)).unwrap_err();
            assert!(
                err.contains("prefs.json") && err.contains(says),
                "{text}: {err}"
            );
        }
        std::fs::remove_file(&prefs).unwrap();
        std::fs::create_dir(&prefs).unwrap();
        let err = pref(Some(&prefs)).unwrap_err();
        assert!(err.contains("prefs.json could not be read"), "{err}");
    }

    #[test]
    fn the_file_reads_whole_without_a_bom() {
        let dir = Scratch::new("queue-read");
        dir.write("q.md", &format!("\u{feff}{QUEUE}"));
        let v = view(&Ok(dir.0.join("q.md")));
        assert_eq!(v.text.as_deref(), Some(QUEUE));
        assert_eq!(v.problem, None);
    }

    #[test]
    fn missing_oversized_folder_and_not_utf8_each_say_which() {
        let dir = Scratch::new("queue-problems");
        assert!(problem(&dir.0.join("none.md")).contains("No queue file"));
        dir.write("big.md", &"x".repeat(MAX_BYTES as usize + 1));
        assert!(problem(&dir.0.join("big.md")).contains("over 256 KB"));
        dir.write("edge.md", &"x".repeat(MAX_BYTES as usize));
        assert!(
            view(&Ok(dir.0.join("edge.md"))).text.is_some(),
            "the cap itself reads"
        );
        std::fs::create_dir(dir.0.join("folder.md")).unwrap();
        assert!(problem(&dir.0.join("folder.md")).contains("not a regular file"));
        std::fs::write(dir.0.join("cp1252.md"), b"caf\xe9\n").unwrap();
        assert!(problem(&dir.0.join("cp1252.md")).contains("not UTF-8"));
        let bad = view(&Err("queue_path in prefs.json is not a path.".into()));
        assert_eq!((bad.path, bad.text), (None, None));
        assert!(bad.problem.unwrap().contains("not a path"));
    }

    #[cfg(unix)]
    #[test]
    fn a_symlink_or_fifo_is_not_read() {
        let dir = Scratch::new("queue-special");
        dir.write("real.md", QUEUE);
        std::os::unix::fs::symlink(dir.0.join("real.md"), dir.0.join("link.md")).unwrap();
        assert!(problem(&dir.0.join("link.md")).contains("not a regular file"));
        let fifo = dir.0.join("fifo.md");
        let c = std::ffi::CString::new(fifo.to_str().unwrap()).unwrap();
        // SAFETY: `c` is a valid NUL-terminated string that outlives the call.
        assert_eq!(unsafe { libc::mkfifo(c.as_ptr(), 0o600) }, 0);
        assert!(problem(&fifo).contains("not a regular file"));
    }

    #[test]
    fn an_unchanged_file_is_sent_once() {
        let dir = Scratch::new("queue-once");
        dir.write("q.md", QUEUE);
        let path = Ok(dir.0.join("q.md"));
        let mut f = Follower::default();
        assert!(f.step(&path, Duration::ZERO).is_some(), "the first read");
        assert_eq!(f.step(&path, Duration::from_millis(50)), None);
    }

    fn kept(dir: Option<&Path>) -> Option<Kept> {
        kept_in(dir, List::Queue)
    }

    fn kept_in(dir: Option<&Path>, list: List) -> Option<Kept> {
        Sources::default().kept(dir, list)
    }

    fn pref(prefs: Option<&Path>) -> Result<Option<Value>, String> {
        Sources::default().pref(prefs)
    }

    /// Set `file`'s time to `ago` before now, as a file written then has.
    fn aged(file: &Path, ago: u64) -> SystemTime {
        let at = SystemTime::now() - Duration::from_secs(ago);
        let f = std::fs::File::options().write(true).open(file).unwrap();
        f.set_modified(at).unwrap();
        at
    }

    /// A follower whose watch says nothing, as on a folder it cannot see.
    fn deaf(path: &Result<PathBuf, String>) -> Follower {
        let mut f = Follower::default();
        f.step(path, Duration::ZERO);
        f.watcher = None;
        f.rx = channel().1;
        f
    }

    #[test]
    fn a_file_that_did_not_change_is_not_read_again() {
        let dir = Scratch::new("queue-unread");
        dir.write("q.md", QUEUE);
        let file = dir.0.join("q.md");
        let at = aged(&file, 60);
        let path = Ok(file.clone());
        let mut f = Follower::default();
        f.step(&path, Duration::ZERO);
        let epoch = at.duration_since(SystemTime::UNIX_EPOCH).unwrap().as_secs();
        assert_eq!(f.written_at(), Some(epoch as i64));
        while f.rx.recv_timeout(Duration::from_millis(100)).is_ok() {}
        let reads = f.follow.reads();
        for _ in 0..5 {
            assert_eq!(f.step(&path, Duration::ZERO), None);
        }
        assert_eq!(f.follow.reads(), reads, "five polls, no read");
        f.keep(Some("Mara".into()), None);
        let named = f.step(&path, Duration::ZERO).unwrap();
        assert_eq!(
            (named.text.as_deref(), f.follow.reads()),
            (Some(QUEUE), reads)
        );
    }

    #[test]
    fn a_change_no_watcher_saw_is_read_by_the_files_time_or_length() {
        let dir = Scratch::new("queue-deaf");
        let file = dir.0.join("q.md");
        let path = Ok(file.clone());
        for (change, ago) in [("# Other length\n", 60), ("AAAA\n", 30)] {
            std::fs::write(&file, "aaaa\n").unwrap();
            aged(&file, 60);
            let mut f = deaf(&path);
            std::fs::write(&file, change).unwrap();
            aged(&file, ago);
            f.watched = Some((file.clone(), incarnation(&dir.0)));
            let got = f.step(&path, Duration::ZERO).and_then(|v| v.text);
            assert_eq!(got.as_deref(), Some(change));
        }
        // The same time with another length, then another file with the same of both.
        let at = aged(&file, 60);
        let mut f = deaf(&path);
        std::fs::write(&file, "longer\n").unwrap();
        let same_time = |p: &Path| {
            let f = std::fs::File::options().write(true).open(p).unwrap();
            f.set_modified(at).unwrap();
        };
        same_time(&file);
        let got = f.step(&path, Duration::ZERO).and_then(|v| v.text);
        assert_eq!(got.as_deref(), Some("longer\n"));
        let other = dir.0.join("other.md");
        std::fs::write(&other, "LONGER\n").unwrap();
        same_time(&other);
        let got = f.step(&Ok(other), Duration::ZERO).and_then(|v| v.text);
        assert_eq!(got.as_deref(), Some("LONGER\n"), "another path");
        // Written twice in one tick: same time, same length, other words.
        memo::REAL_CLOCK.with(|c| c.set(true));
        std::fs::write(&file, "aaaa\n").unwrap();
        let at = aged(&file, 0);
        let mut f = deaf(&path);
        std::fs::write(&file, "bbbb\n").unwrap();
        let again = std::fs::File::options().write(true).open(&file).unwrap();
        again.set_modified(at).unwrap();
        let got = f.step(&path, Duration::ZERO).and_then(|v| v.text);
        assert_eq!(got.as_deref(), Some("bbbb\n"), "a young file is read again");
        memo::REAL_CLOCK.with(|c| c.set(false));
        // The same time and length, as a tool that keeps a file's time leaves it: the watch tells.
        let at = aged(&file, 60);
        let mut f = deaf(&path);
        let (tx, rx) = channel();
        f.rx = rx;
        std::fs::write(&file, "cccc\n").unwrap();
        let again = std::fs::File::options().write(true).open(&file).unwrap();
        again.set_modified(at).unwrap();
        tx.send(()).unwrap();
        let got = f.step(&path, Duration::ZERO).and_then(|v| v.text);
        assert_eq!(got.as_deref(), Some("cccc\n"), "the watch said so");
        // Its word alone is enough: a file held open on NTFS can show its old times.
        let reads = f.follow.reads();
        assert_eq!(f.step(&path, Duration::ZERO), None);
        assert_eq!(f.follow.reads(), reads, "still, and no word");
        tx.send(()).unwrap();
        assert_eq!(f.step(&path, Duration::from_secs(5)), None);
        assert_eq!(f.follow.reads(), reads + 1, "read at the watch's word");
    }

    #[cfg(unix)]
    #[test]
    fn a_file_that_could_not_be_read_is_tried_again() {
        use std::os::unix::fs::PermissionsExt;
        let dir = Scratch::new("queue-locked");
        let file = dir.0.join("q.md");
        dir.write("q.md", QUEUE);
        aged(&file, 60);
        let mode = |m| std::fs::set_permissions(&file, PermissionsExt::from_mode(m)).unwrap();
        mode(0o000);
        if std::fs::File::open(&file).is_ok() {
            return; // root reads it all the same
        }
        let path = Ok(file.clone());
        let mut f = deaf(&path);
        assert!(f.last.as_ref().unwrap().text.is_none());
        mode(0o600);
        let got = f.step(&path, Duration::ZERO).and_then(|v| v.text);
        assert_eq!(got.as_deref(), Some(QUEUE));
    }

    #[test]
    fn a_file_that_goes_and_comes_back_is_followed() {
        let dir = Scratch::new("queue-gone");
        let file = dir.0.join("q.md");
        dir.write("q.md", QUEUE);
        aged(&file, 60);
        let path = Ok(file.clone());
        let mut f = deaf(&path);
        std::fs::remove_file(&file).unwrap();
        let gone = f.step(&path, Duration::ZERO).unwrap();
        assert!(gone.missing && f.written_at().is_none());
        assert_eq!(f.step(&path, Duration::ZERO), None);
        dir.write("q.md", QUEUE);
        let back = f.step(&path, Duration::from_secs(5)).unwrap();
        assert_eq!(back.text.as_deref(), Some(QUEUE));
    }

    #[test]
    fn an_edit_arrives_well_before_the_poll() {
        let dir = Scratch::new("queue-edit");
        dir.write("q.md", QUEUE);
        let path = Ok(dir.0.join("q.md"));
        let mut f = Follower::default();
        f.step(&path, Duration::ZERO);
        let writer = dir.0.clone();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(100));
            // Write then rename over the name, as an atomic save does.
            std::fs::write(writer.join("q.md.tmp"), "# Edited\n").unwrap();
            std::fs::rename(writer.join("q.md.tmp"), writer.join("q.md")).unwrap();
        });
        let started = Instant::now();
        let got = f.step(&path, Duration::from_secs(30));
        assert_eq!(got.and_then(|v| v.text).as_deref(), Some("# Edited\n"));
        assert!(
            started.elapsed() < Duration::from_secs(5),
            "{:?}",
            started.elapsed()
        );
    }

    #[test]
    fn other_files_in_the_folder_do_not_wake_it() {
        let dir = Scratch::new("queue-other");
        dir.write("q.md", QUEUE);
        let path = Ok(dir.0.join("q.md"));
        let mut f = Follower::default();
        f.step(&path, Duration::ZERO);
        let writer = dir.0.clone();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(50));
            std::fs::write(writer.join("notes.txt"), "x").unwrap();
        });
        let started = Instant::now();
        assert_eq!(f.step(&path, Duration::from_millis(600)), None);
        assert!(
            started.elapsed() >= Duration::from_millis(550),
            "waited out the timeout"
        );
    }

    #[test]
    fn a_file_made_later_and_a_new_path_are_followed() {
        let dir = Scratch::new("queue-later");
        let path = Ok(dir.0.join("q.md"));
        let mut f = Follower::default();
        let first = f.step(&path, Duration::ZERO).unwrap();
        assert!(first.problem.unwrap().contains("No queue file"));
        let writer = dir.0.clone();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(100));
            std::fs::write(writer.join("q.md"), QUEUE).unwrap();
        });
        let got = f.step(&path, Duration::from_secs(30)).unwrap();
        assert_eq!(got.text.as_deref(), Some(QUEUE));

        let other = Scratch::new("queue-moved");
        other.write("todo.md", "# Moved\n");
        let moved = Ok(other.0.join("todo.md"));
        let started = Instant::now();
        let got = f.step(&moved, Duration::from_secs(30)).unwrap();
        assert_eq!(
            got.text.as_deref(),
            Some("# Moved\n"),
            "a changed pref reads the new file"
        );
        assert!(
            started.elapsed() < Duration::from_secs(1),
            "a new path is read at once, not after a poll: {:?}",
            started.elapsed()
        );
    }

    #[test]
    fn only_changes_to_the_named_file_count() {
        let event = |kind, p: &str| Ok(notify::Event::new(kind).add_path(PathBuf::from(p)));
        let modify = EventKind::Modify(notify::event::ModifyKind::Any);
        let access = EventKind::Access(notify::event::AccessKind::Any);
        assert!(touches(
            "claude-queue.md",
            &event(modify, "/d/claude-queue.md")
        ));
        assert!(touches(
            "claude-queue.md",
            &event(modify, "/d/Claude-Queue.MD")
        ));
        assert!(!touches("claude-queue.md", &event(modify, "/d/notes.md")));
        assert!(!touches(
            "claude-queue.md",
            &event(access, "/d/claude-queue.md")
        ));
        assert!(touches(
            "claude-queue.md",
            &Err(notify::Error::generic("lost"))
        ));
    }

    #[test]
    fn the_needs_you_file_sits_beside_the_queue_file_unless_needs_json_names_one() {
        let dir = Scratch::new("needs-beside");
        let queue = Ok(dir.0.join("queue.md"));
        assert_eq!(needs_beside(&queue), Ok(dir.0.join("needs-you.md")));
        let unknown = needs_beside(&Err(
            "prefs.json could not be parsed, so the queue path is unknown.".into(),
        ));
        let why = unknown.unwrap_err();
        assert!(
            why.contains("queue path is unknown") && why.contains("beside"),
            "{why}"
        );
        assert!(
            needs_beside(&Ok(PathBuf::from("/"))).is_err(),
            "a root has no folder"
        );

        assert_eq!(kept_in(Some(&dir.0), List::Needs), None, "no needs.json");
        let elsewhere = dir.0.join("asks.md");
        dir.write(
            "needs.json",
            &json!({ "path": elsewhere, "by": "Athena" }).to_string(),
        );
        let k = kept_in(Some(&dir.0), List::Needs).unwrap();
        assert_eq!((k.path, k.by.as_deref()), (Ok(elsewhere), Some("Athena")));
        assert_eq!(
            kept(Some(&dir.0)),
            None,
            "needs.json never names the queue file"
        );
        dir.write("needs.json", "{");
        let err = kept_in(Some(&dir.0), List::Needs)
            .unwrap()
            .path
            .unwrap_err();
        assert_eq!(
            err,
            "needs.json could not be parsed, so the Needs you path is unknown."
        );
    }

    #[test]
    fn the_needs_you_panel_names_its_own_file_in_every_line() {
        let dir = Scratch::new("needs-lines");
        let mut f = Follower::new(List::Needs);
        let none = f
            .step(&Ok(dir.0.join("needs-you.md")), Duration::ZERO)
            .unwrap();
        assert!(none.missing);
        assert_eq!(
            none.problem.as_deref(),
            Some("No Needs you file at this path.")
        );
        std::fs::create_dir(dir.0.join("folder.md")).unwrap();
        let folder = view_of(&Ok(dir.0.join("folder.md")), List::Needs)
            .problem
            .unwrap();
        assert!(
            folder.starts_with("The Needs you path is not a regular file"),
            "{folder}"
        );
        dir.write("big.md", &"x".repeat(MAX_BYTES as usize + 1));
        let big = view_of(&Ok(dir.0.join("big.md")), List::Needs)
            .problem
            .unwrap();
        assert!(big.starts_with("The Needs you file is over"), "{big}");
        std::fs::write(dir.0.join("bad.md"), b"\xff\xfe").unwrap();
        let bad = view_of(&Ok(dir.0.join("bad.md")), List::Needs)
            .problem
            .unwrap();
        assert!(bad.starts_with("The Needs you file is not UTF-8"), "{bad}");
        dir.write("needs-you.md", "## Needs you\n- one\n");
        let got = f
            .step(&Ok(dir.0.join("needs-you.md")), Duration::from_secs(30))
            .unwrap();
        assert_eq!(got.text.as_deref(), Some("## Needs you\n- one\n"));
        assert!(
            view(&Ok(dir.0.join("none.md")))
                .problem
                .unwrap()
                .contains("No queue file"),
            "the queue's lines are unchanged"
        );
    }

    #[test]
    fn the_needs_you_list_never_shows_the_queue_file_twice() {
        let q = PathBuf::from("/briefing/needs-you.md");
        let err =
            not_the_queue(Ok(PathBuf::from("/briefing/Needs-You.MD")), &Ok(q.clone())).unwrap_err();
        assert!(
            err.starts_with("The Needs you file is the queue file itself"),
            "{err}"
        );
        let other = PathBuf::from("/briefing/asks.md");
        assert_eq!(not_the_queue(Ok(other.clone()), &Ok(q.clone())), Ok(other));
        assert_eq!(
            not_the_queue(Ok(q.clone()), &Err("unknown".into())),
            Ok(q.clone()),
            "an unknown queue path is no clash"
        );
        assert_eq!(not_the_queue(Err("x".into()), &Ok(q)), Err("x".into()));
    }

    #[test]
    fn an_unchanged_keeper_or_pref_is_not_opened_again() {
        let dir = Scratch::new("queue-sources");
        let (here, prefs) = (Some(dir.0.as_path()), dir.0.join("prefs.json"));
        let named = |p: &str| serde_json::json!({ "path": dir.0.join(p) }).to_string();
        dir.write(KEEPER, &named("q.md"));
        dir.write("needs.json", &named("n.md"));
        dir.write("prefs.json", &format!(r#"{{"{PREF}":"/a"}}"#));
        let mut s = Sources::default();
        let mut look = |q: &str| {
            let got = s.kept(here, List::Queue).unwrap().path;
            assert_eq!(got, Ok(dir.0.join(q)));
            let got = s.kept(here, List::Needs).unwrap().path;
            assert_eq!(got, Ok(dir.0.join("n.md")));
            assert_eq!(s.pref(Some(&prefs)), Ok(Some("/a".into())));
            [s.queue.reads(), s.needs.reads(), s.pref.reads()]
        };
        assert_eq!(look("q.md"), [1, 1, 1]);
        assert_eq!(look("q.md"), [1, 1, 1]);
        keep(&dir.0, &dir.0.join("z.md"), None).unwrap();
        assert_eq!(look("z.md"), [2, 1, 1], "the one that changed, alone");
    }
}
