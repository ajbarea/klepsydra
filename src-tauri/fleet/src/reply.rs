//! keryx's reply clips: each session's latest spoken reply as one WAV at
//! `<klepsydra dir>/replies/<session id>.wav`, and beside it, from a keryx that
//! writes one, a `.json` with the mark of the reply it holds (keryx
//! `docs/reply-clips.md`). keryx writes them; klepsydra only reads.
//!
//! A card plays only the reply it shows (#1283): `Clip::fits` holds the mark
//! against the reply in the session's own record.
//!
//! keryx also keeps every spoken reply as `replies/<session id>/<mark>.opus`,
//! listed in that folder's `index.json`; the conversation plays those (#1284).

use std::collections::HashMap;
use std::fs::File;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

use sha2::{Digest, Sha256};

use crate::memo::{self, Kind, Memo, Stamp};
use crate::session::{is_session_id, Said};

pub const FOLDER: &str = "replies";
/// A clip larger than this is not read: about 175 s of keryx's 24 kHz 16-bit
/// mono, past any spoken summary. It bounds what one phone request holds
/// and how long the phone server's one thread spends reading.
pub const MAX_BYTES: u64 = 8 * 1024 * 1024;
/// A RIFF/WAVE header alone, with no sound after it.
const HEADER_BYTES: u64 = 44;
/// A mark file is about 100 bytes.
const MAX_MARK_BYTES: u64 = 4096;
/// The only version of it, and of the kept replies' index, this reader understands.
const MARK_VERSION: u64 = 1;
/// The index of a session's kept replies takes about 130 bytes a reply.
const MAX_INDEX_BYTES: u64 = 8 * 1024 * 1024;
/// How long a clip that keryx says it is making is waited for.
const MAKING_FOR: i64 = 60;
/// And one it has made, whose mark file comes an instant before it.
const LANDING_FOR: i64 = 5;
/// A mark file dated further ahead of the clock than this is not a new one.
const MAKING_AHEAD: i64 = 5;
/// The mark covers this many of a reply's characters, white space aside.
const MARK_CHARS: usize = 4000;
/// Where the fleet hook cuts a reply's `text` and its `whole` (its
/// `PROMPT_CHARS` and `MESSAGE_CHARS`): one this long may have lost its end.
const TEXT_CHARS: usize = 601;
const WHOLE_CHARS: usize = 8000;

/// The clips' folder; None for a symlinked one, which is not keryx's (it makes
/// `replies/` itself).
fn folder(dir: &Path) -> Option<PathBuf> {
    let folder = dir.join(FOLDER);
    std::fs::symlink_metadata(&folder)
        .is_ok_and(|m| m.is_dir())
        .then_some(folder)
}

/// The clip's path for `session`, or None for an id that is not a session's.
fn path(dir: &Path, session: &str) -> Option<PathBuf> {
    is_session_id(session).then_some(folder(dir)?.join(format!("{session}.wav")))
}

/// The mark of the reply in a session's `record`, as keryx makes it from the
/// reply's own text; None when the record holds too little of it to tell.
pub fn mark_in(record: &serde_json::Value) -> Option<String> {
    let reply = record.get("reply")?;
    let of = |key: &str| reply.get(key)?.as_str().filter(|t| !t.is_empty());
    let (text, cut) = match of("whole") {
        Some(whole) => (whole, WHOLE_CHARS),
        None => (of("text")?, TEXT_CHARS),
    };
    let marked = marked(text);
    if marked.chars().count() < MARK_CHARS && text.chars().count() >= cut {
        return None;
    }
    Some(digest(&marked))
}

/// The mark of a reply whose whole text is `text`.
pub fn mark_of(text: &str) -> String {
    digest(&marked(text))
}

/// The part of `text` that its mark covers.
fn marked(text: &str) -> String {
    text.chars()
        .filter(|c| !matches!(c, ' ' | '\t' | '\n' | '\r' | '\x0b' | '\x0c'))
        .take(MARK_CHARS)
        .collect()
}

fn digest(marked: &str) -> String {
    let digest = Sha256::digest(marked.as_bytes());
    digest[..16].iter().map(|b| format!("{b:02x}")).collect()
}

/// The folder of `session`'s kept replies; None for a link, or an id that is not a session's.
fn kept_folder(dir: &Path, session: &str) -> Option<PathBuf> {
    let folder = is_session_id(session).then_some(folder(dir)?.join(session))?;
    std::fs::symlink_metadata(&folder)
        .is_ok_and(|m| m.is_dir())
        .then_some(folder)
}

fn is_mark(mark: &str) -> bool {
    mark.len() == 32 && mark.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

/// The marks of the replies keryx kept of `session`, as its index lists them;
/// none for an older keryx, or an index that cannot be read.
pub fn kept(dir: &Path, session: &str) -> Vec<String> {
    let read = || {
        let index = kept_folder(dir, session)?.join("index.json");
        let text = crate::bounded::read_text(&index, MAX_INDEX_BYTES).ok()?;
        let file: serde_json::Value = serde_json::from_str(&text).ok()?;
        (file.get("v")?.as_u64() == Some(MARK_VERSION)).then_some(())?;
        let marks = file.get("replies")?.as_array()?.iter();
        let marks = marks.filter_map(|r| r.get("mark")?.as_str().filter(|m| is_mark(m)));
        Some(marks.map(String::from).collect())
    };
    read().unwrap_or_default()
}

/// The reply of `session` whose mark is `mark`, as Ogg Opus; None once keryx
/// has deleted it.
pub fn read_kept(dir: &Path, session: &str, mark: &str) -> Option<Vec<u8>> {
    let path = is_mark(mark).then_some(kept_folder(dir, session)?.join(format!("{mark}.opus")))?;
    if !std::fs::symlink_metadata(&path).is_ok_and(|m| m.is_file()) {
        return None;
    }
    let mut bytes = Vec::new();
    let file = File::open(&path).ok()?;
    file.take(MAX_BYTES + 1).read_to_end(&mut bytes).ok()?;
    (bytes.len() as u64 <= MAX_BYTES && bytes.starts_with(b"OggS")).then_some(bytes)
}

/// What a session's mark file says.
#[derive(Clone, Debug, PartialEq, Eq)]
struct Mark {
    mark: String,
    /// The size of the clip that holds the reply; 0 when it has nothing to
    /// hear, None while its clip is being made.
    bytes: Option<u64>,
    /// When the file was written, by this machine's clock.
    at: i64,
}

/// What `replies/` holds for one session.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Clip {
    /// The WAV's time, in epoch seconds, and its size.
    wav: Option<(i64, u64)>,
    mark: Option<Mark>,
}

/// Whether a card can play the reply it shows.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Fit {
    /// No clip of it, and none known to be coming.
    #[default]
    None,
    /// keryx is making it.
    Coming,
    /// The clip holds it; the clip's time, in epoch seconds.
    Plays(i64),
}

impl Clip {
    /// Whether this holds `reply`, whose mark is `mark`, at `now`. A mark file
    /// says so for the clip of the size it names. With none, or one for a clip
    /// that is not there (an older keryx wrote the clip), the times decide: a
    /// clip from before the reply cannot hold it.
    pub fn fits(&self, reply: &Said, mark: Option<&str>, now: i64) -> Fit {
        let by_time = || match self.wav {
            Some((at, _)) if at >= reply.at => Fit::Plays(at),
            _ => Fit::None,
        };
        let (Some(told), Some(mark)) = (&self.mark, mark) else {
            return by_time();
        };
        let holds = self.wav.filter(|(_, len)| Some(*len) == told.bytes);
        match (told.mark == mark, holds) {
            (true, Some((at, _))) => Fit::Plays(at),
            (true, None) => {
                let wait = match told.bytes {
                    None => MAKING_FOR,
                    Some(len) if playable(len) => LANDING_FOR,
                    Some(_) => return Fit::None, // nothing to hear, or too long to play
                };
                match (-MAKING_AHEAD..=wait).contains(&(now - told.at)) {
                    true => Fit::Coming,
                    false => Fit::None,
                }
            }
            (false, Some(_)) => Fit::None,
            // An older keryx's clip. Or, for the moment until the card has the
            // reply the mark names, one that no longer tells whose it is.
            (false, None) => by_time(),
        }
    }
}

/// Whether a clip of `len` bytes holds sound and is not too long to play.
fn playable(len: u64) -> bool {
    len > HEADER_BYTES && len <= MAX_BYTES
}

/// A file's time in epoch seconds.
fn secs(stamp: &Stamp) -> Option<i64> {
    let at = stamp.modified.duration_since(UNIX_EPOCH).ok()?;
    i64::try_from(at.as_secs()).ok()
}

/// Reads the clips' folder pass after pass, opening only the mark files
/// written since the last one, and never a clip.
#[derive(Debug, Default)]
pub struct Clips {
    marks: Memo<Option<Mark>>,
}

impl Clips {
    /// What the folder holds, by session id, from one listing of it. Passed
    /// over: a symlink, an empty clip or one over `MAX_BYTES`, and a mark file
    /// that cannot be read. keryx writes each file whole and renames it, so an
    /// entry shows its length and time at once.
    pub fn look(&mut self, dir: &Path) -> HashMap<String, Clip> {
        let mut out: HashMap<String, Clip> = HashMap::new();
        let Some(folder) = folder(dir) else {
            self.marks.forget();
            return out;
        };
        let now = memo::now();
        let mut marks = self.marks.pass();
        for e in memo::list(&folder).unwrap_or_default() {
            let Some((session, ext)) = e.name.to_str().and_then(|n| n.rsplit_once('.')) else {
                continue;
            };
            if !is_session_id(session) || !matches!(ext, "wav" | "json") || e.kind != Kind::File {
                continue;
            }
            // A file system whose listing gives no stamp is asked per file.
            let path = folder.join(&e.name);
            let Some(stamp) = e.stamp.or_else(|| Stamp::at(&path)) else {
                continue;
            };
            if ext == "wav" {
                if playable(stamp.len) {
                    let wav = secs(&stamp).map(|at| (at, stamp.len));
                    out.entry(session.to_owned()).or_default().wav = wav;
                }
            } else {
                let read = || {
                    crate::bounded::read_text_stamped(&path, MAX_MARK_BYTES)
                        .map(|(text, held)| (held.and_then(|h| mark(&text, &h)), held))
                };
                if let Ok(Some(mark)) = marks.get(&path, Some(stamp), now, read) {
                    out.entry(session.to_owned()).or_default().mark = Some(mark);
                }
            }
        }
        out
    }
}

/// The mark file `text`, whose stamp is `held`; None for anything else.
fn mark(text: &str, held: &Stamp) -> Option<Mark> {
    let file: serde_json::Value = serde_json::from_str(text).ok()?;
    if file.get("v")?.as_u64() != Some(MARK_VERSION) {
        return None;
    }
    let bytes = match file.get("bytes") {
        Some(n) => Some(n.as_u64()?),
        None => None,
    };
    Some(Mark {
        mark: file.get("mark")?.as_str()?.to_owned(),
        bytes,
        at: secs(held)?,
    })
}

/// `session`'s clip of time `at` (`Fit::Plays`), read through one handle and
/// held to `MAX_BYTES`; None once another has taken its place, so a press never
/// plays a reply its card did not show.
pub fn read(dir: &Path, session: &str, at: i64) -> Option<Vec<u8>> {
    let path = path(dir, session)?;
    if !std::fs::symlink_metadata(&path).is_ok_and(|m| m.is_file()) {
        return None;
    }
    let file = File::open(&path).ok()?;
    if secs(&Stamp::of_file(&file)?) != Some(at) {
        return None;
    }
    let mut bytes = Vec::new();
    file.take(MAX_BYTES + 1).read_to_end(&mut bytes).ok()?;
    (playable(bytes.len() as u64) && bytes.starts_with(b"RIFF") && bytes[8..12] == *b"WAVE")
        .then_some(bytes)
}

/// A session file larger than this is not read for its message.
const MAX_SESSION_BYTES: u64 = 1024 * 1024;

/// The whole of the message `session`'s card shows, as the fleet hook kept it
/// beside the cut one in the session's own file; None when the card already
/// holds it whole. A snapshot never carries it: the wall asks when a
/// session's view opens.
pub fn message(dir: &Path, session: &str) -> Option<String> {
    if !is_session_id(session) {
        return None;
    }
    let file = dir.join("fleet").join(format!("{session}.json"));
    let text = crate::bounded::read_text(&file, MAX_SESSION_BYTES).ok()?;
    let file: serde_json::Value = serde_json::from_str(&text).ok()?;
    // The later of the two, as model.js picks the card's own.
    let at = |of: &str| {
        let field = file.get(of)?;
        field.get("text")?.as_str().filter(|t| !t.is_empty())?;
        field.get("at")?.as_i64()
    };
    let shown = if at("said") > at("reply") {
        "said"
    } else {
        "reply"
    };
    let whole = file.get(shown)?.get("whole")?.as_str()?;
    (!whole.is_empty()).then(|| whole.to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scan::tests::{Scratch, A};

    fn wav(samples: usize) -> Vec<u8> {
        let data = (samples * 2) as u32;
        let mut b = Vec::new();
        b.extend_from_slice(b"RIFF");
        b.extend_from_slice(&(36 + data).to_le_bytes());
        b.extend_from_slice(b"WAVEfmt ");
        b.extend_from_slice(&16u32.to_le_bytes());
        b.extend_from_slice(&1u16.to_le_bytes()); // PCM
        b.extend_from_slice(&1u16.to_le_bytes()); // mono
        b.extend_from_slice(&24_000u32.to_le_bytes());
        b.extend_from_slice(&48_000u32.to_le_bytes());
        b.extend_from_slice(&2u16.to_le_bytes());
        b.extend_from_slice(&16u16.to_le_bytes());
        b.extend_from_slice(b"data");
        b.extend_from_slice(&data.to_le_bytes());
        b.resize(b.len() + samples * 2, 0);
        b
    }

    fn written_at(dir: &Path, session: &str) -> Option<i64> {
        Some(Clips::default().look(dir).get(session)?.wav?.0)
    }

    /// The clip there now, whatever its time.
    fn read_now(dir: &Path, session: &str) -> Option<Vec<u8>> {
        let clip = dir.join(FOLDER).join(format!("{session}.wav"));
        let at = Stamp::at(&clip).and_then(|s| secs(&s)).unwrap_or(0);
        read(dir, session, at)
    }

    fn marked(reply: serde_json::Value) -> Option<String> {
        mark_in(&serde_json::json!({ "reply": reply }))
    }

    /// The vectors keryx's `docs/reply-clips.md` lists.
    #[test]
    fn a_reply_is_marked_as_keryx_marks_it() {
        for (text, mark) in [
            ("Done.", "ed251864987c367e9641fbdc89c1d83e"),
            (
                "Tests pass.\n\n- `café` ☕ is\tfixed\n",
                "8680a91da765cb6f51554668b2452e05",
            ),
            (&"ab ".repeat(4000), "01e924b307eb7d8d58ca3576a2709b80"),
        ] {
            let kept: String = text.chars().take(WHOLE_CHARS).collect();
            let cut: String = text.chars().take(TEXT_CHARS).collect();
            let reply = serde_json::json!({"text": cut, "whole": kept, "at": 5});
            assert_eq!(marked(reply).as_deref(), Some(mark), "{cut}");
        }
        assert_eq!(
            marked(serde_json::json!({"text": "Done.", "at": 5})).as_deref(),
            Some("ed251864987c367e9641fbdc89c1d83e"),
            "a short one has no `whole`"
        );
    }

    #[test]
    fn a_text_is_cut_where_the_hook_cuts_it() {
        let hook =
            std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../hooks/klepsydra-fleet.sh");
        let hook = std::fs::read_to_string(hook).unwrap();
        for (name, chars) in [("PROMPT_CHARS", TEXT_CHARS), ("MESSAGE_CHARS", WHOLE_CHARS)] {
            let line = format!("{name}={chars}");
            assert!(hook.lines().any(|l| l == line), "{line}");
        }
    }

    #[test]
    fn a_reply_that_may_have_lost_its_end_has_no_mark() {
        let j = |v| marked(v);
        assert_eq!(j(serde_json::json!({"text": "x".repeat(TEXT_CHARS)})), None);
        assert!(j(serde_json::json!({"text": "x".repeat(TEXT_CHARS - 1)})).is_some());
        let spaced = "x   ".repeat(WHOLE_CHARS / 4); // 2,000 of the 4,000
        assert_eq!(j(serde_json::json!({"text": "x", "whole": spaced})), None);
        assert!(j(serde_json::json!({"text": "x", "whole": "x".repeat(8000)})).is_some());
        for none in [
            serde_json::json!(null),
            serde_json::json!("x"),
            serde_json::json!({"text": ""}),
            serde_json::json!({"text": 5}),
        ] {
            assert_eq!(j(none), None);
        }
    }

    #[test]
    fn a_card_plays_only_the_reply_it_shows() {
        const NOW: i64 = 1_800_000_000;
        let reply = Said {
            text: "Done.".into(),
            at: NOW - 100,
            cut: false,
        };
        let told = |mark: &str, bytes, at| {
            Some(Mark {
                mark: mark.into(),
                bytes,
                at,
            })
        };
        let (old, new) = (Some((NOW - 200, 500)), Some((NOW - 90, 900)));
        let ours = |bytes, at| told("m", bytes, at);
        for (why, wav, mark, fit) in [
            ("nothing kept", None, None, Fit::None),
            // An older keryx, which writes no mark.
            ("no mark, a clip from before", old, None, Fit::None),
            (
                "no mark, a clip from after",
                new,
                None,
                Fit::Plays(NOW - 90),
            ),
            (
                "no mark, the same second",
                Some((NOW - 100, 9)),
                None,
                Fit::Plays(NOW - 100),
            ),
            // The mark is this reply's.
            (
                "ready",
                new,
                ours(Some(900), NOW - 90),
                Fit::Plays(NOW - 90),
            ),
            (
                "ready, though its time is off",
                old,
                ours(Some(500), NOW - 90),
                Fit::Plays(NOW - 200),
            ),
            ("being made", old, ours(None, NOW - 60), Fit::Coming),
            (
                "being made, nothing there yet",
                None,
                ours(None, NOW),
                Fit::Coming,
            ),
            (
                "made for over a minute",
                old,
                ours(None, NOW - 61),
                Fit::None,
            ),
            (
                "dated ahead of the clock",
                old,
                ours(None, NOW + 6),
                Fit::None,
            ),
            (
                "made, the last clip still there",
                old,
                ours(Some(900), NOW),
                Fit::Coming,
            ),
            (
                "made, there any moment",
                old,
                ours(Some(900), NOW - 5),
                Fit::Coming,
            ),
            (
                "made, and still not there",
                old,
                ours(Some(900), NOW - 6),
                Fit::None,
            ),
            (
                "too long to play",
                None,
                ours(Some(MAX_BYTES + 1), NOW),
                Fit::None,
            ),
            ("nothing to hear", None, ours(Some(0), NOW), Fit::None),
            (
                "nothing to hear, the last clip still there",
                old,
                ours(Some(0), NOW),
                Fit::None,
            ),
            // The mark is another reply's.
            (
                "the last reply, landing late",
                new,
                told("x", Some(900), NOW - 90),
                Fit::None,
            ),
            (
                "the last reply, being made",
                old,
                told("x", None, NOW - 90),
                Fit::None,
            ),
            (
                "a mark left by a newer keryx",
                new,
                told("x", Some(500), NOW - 900),
                Fit::Plays(NOW - 90),
            ),
        ] {
            let clip = Clip { wav, mark };
            assert_eq!(clip.fits(&reply, Some("m"), NOW), fit, "{why}");
        }
        let clip = Clip {
            wav: new,
            mark: ours(Some(900), NOW),
        };
        assert_eq!(
            clip.fits(&reply, None, NOW),
            Fit::Plays(NOW - 90),
            "a cut reply goes by time"
        );
    }

    #[test]
    fn a_mark_file_is_read_once_and_a_bad_one_is_none() {
        let dir = Scratch::new("reply-mark");
        std::fs::create_dir_all(dir.0.join(FOLDER)).unwrap();
        let file = format!("{FOLDER}/{A}.json");
        let mut clips = Clips::default();
        let mut look = || clips.look(&dir.0).remove(A).and_then(|c| c.mark);
        dir.write(&file, r#"{"v":1,"mark":"m","at":5.25,"bytes":900}"#);
        let got = look().unwrap();
        assert_eq!((got.mark.as_str(), got.bytes), ("m", Some(900)));
        assert!(got.at > 1_700_000_000, "this machine's clock, not keryx's");
        assert_eq!(look(), Some(got));
        dir.write(&file, r#"{"v":1,"mark":"m","at":5.25}"#);
        assert_eq!(look().unwrap().bytes, None);
        for bad in [
            "",
            "[]",
            r#"{"v":2,"mark":"m","bytes":1}"#,
            r#"{"v":1,"bytes":1}"#,
            r#"{"v":1,"mark":"m","bytes":-1}"#,
            r#"{"v":1,"mark":"m","bytes":null}"#,
            &format!(r#"{{"v":1,"mark":"{}"}}"#, "m".repeat(5000)),
        ] {
            dir.write(&file, bad);
            assert_eq!(look(), None, "{bad}");
        }
        assert_eq!(
            clips.marks.reads(),
            1 + 1 + 7,
            "unchanged, it is not opened again"
        );
    }

    #[test]
    fn a_clip_whose_place_another_took_is_not_read_for_it() {
        let dir = Scratch::new("reply-replaced");
        std::fs::create_dir_all(dir.0.join(FOLDER)).unwrap();
        std::fs::write(dir.0.join(FOLDER).join(format!("{A}.wav")), wav(240)).unwrap();
        let at = written_at(&dir.0, A).unwrap();
        assert!(read(&dir.0, A, at).is_some());
        assert_eq!(
            (read(&dir.0, A, at - 1), read(&dir.0, A, at + 1)),
            (None, None)
        );
    }

    #[test]
    fn a_sessions_clip_is_read_with_its_time() {
        let dir = Scratch::new("reply-read");
        std::fs::create_dir_all(dir.0.join(FOLDER)).unwrap();
        let clip = wav(240);
        std::fs::write(dir.0.join(FOLDER).join(format!("{A}.wav")), &clip).unwrap();
        assert_eq!(read_now(&dir.0, A), Some(clip));
        assert!(written_at(&dir.0, A).is_some_and(|t| t > 1_700_000_000));
    }

    #[test]
    fn no_clip_a_bad_id_or_a_bad_file_reads_as_none() {
        let dir = Scratch::new("reply-none");
        assert_eq!(read_now(&dir.0, A), None, "no folder");
        std::fs::create_dir_all(dir.0.join(FOLDER)).unwrap();
        assert_eq!(
            (read_now(&dir.0, A), written_at(&dir.0, A)),
            (None, None),
            "no clip"
        );
        for id in ["", "../fleet/x", "not-a-session", &format!("{A}/../{A}")] {
            assert_eq!(read_now(&dir.0, id), None, "{id}");
        }
        let file = dir.0.join(FOLDER).join(format!("{A}.wav"));
        std::fs::write(&file, b"RIFF").unwrap();
        assert_eq!(
            (read_now(&dir.0, A), written_at(&dir.0, A)),
            (None, None),
            "a header and less"
        );
        let mut not_wave = wav(240);
        not_wave[8..12].copy_from_slice(b"AVI ");
        std::fs::write(&file, not_wave).unwrap();
        assert_eq!(read_now(&dir.0, A), None, "not a WAVE");
        std::fs::remove_file(&file).unwrap();
        std::fs::create_dir(&file).unwrap();
        assert_eq!(
            (read_now(&dir.0, A), written_at(&dir.0, A)),
            (None, None),
            "a folder"
        );
    }

    #[test]
    fn a_long_message_is_read_from_its_sessions_own_file() {
        let s = Scratch::new("message");
        std::fs::create_dir(s.0.join("fleet")).unwrap();
        s.write(
            &format!("fleet/{A}.json"),
            r#"{"v":1,"reply":{"text":"wh","whole":"whole","at":5}}"#,
        );
        assert_eq!(message(&s.0, A).as_deref(), Some("whole"));
        for (file, shown) in [
            (
                r#"{"reply":{"text":"r","whole":"reply","at":5},"said":{"text":"s","whole":"said","at":6}}"#,
                Some("said"),
            ),
            (
                r#"{"reply":{"text":"r","whole":"reply","at":6},"said":{"text":"s","whole":"said","at":6}}"#,
                Some("reply"),
            ),
            (
                r#"{"reply":{"text":"r","whole":"reply","at":5},"said":{"text":"s","at":6}}"#,
                None,
            ),
            (
                r#"{"reply":{"text":"r","at":6},"said":{"text":"s","whole":"said","at":5}}"#,
                None,
            ),
            (
                r#"{"said":{"text":"s","whole":"said","at":5}}"#,
                Some("said"),
            ),
        ] {
            s.write(&format!("fleet/{A}.json"), file);
            assert_eq!(
                message(&s.0, A).as_deref(),
                shown,
                "the card's own message: {file}"
            );
        }
        for none in [
            r#"{"v":1}"#,
            r#"{"reply":null}"#,
            r#"{"reply":{"text":"r","whole":"","at":5}}"#,
            r#"{"reply":{"text":"r","whole":7,"at":5}}"#,
            "not json",
        ] {
            s.write(&format!("fleet/{A}.json"), none);
            assert_eq!(message(&s.0, A), None, "{none}");
        }
        let long = "x".repeat(MAX_SESSION_BYTES as usize);
        s.write(
            &format!("fleet/{A}.json"),
            &format!(r#"{{"reply":{{"text":"r","whole":"{long}","at":5}}}}"#),
        );
        assert_eq!(message(&s.0, A), None, "a file past the cap");
        s.write(
            "secret.json",
            r#"{"reply":{"text":"n","whole":"no","at":5}}"#,
        );
        for bad in ["../secret", "", "x", "0b6e1c5a-1111-4222-8333-444455556666"] {
            assert_eq!(message(&s.0, bad), None, "{bad}");
        }
    }

    #[cfg(unix)]
    #[test]
    fn a_symlinked_session_file_gives_no_message() {
        let s = Scratch::new("message-link");
        std::fs::create_dir(s.0.join("fleet")).unwrap();
        s.write(
            "secret.json",
            r#"{"reply":{"text":"n","whole":"no","at":5}}"#,
        );
        std::os::unix::fs::symlink(
            s.0.join("secret.json"),
            s.0.join("fleet").join(format!("{A}.json")),
        )
        .unwrap();
        assert_eq!(message(&s.0, A), None);
    }

    #[cfg(unix)]
    #[test]
    fn a_symlinked_clip_or_folder_is_not_read() {
        let dir = Scratch::new("reply-link");
        std::fs::create_dir_all(dir.0.join("elsewhere")).unwrap();
        std::fs::write(dir.0.join("elsewhere").join(format!("{A}.wav")), wav(240)).unwrap();
        std::os::unix::fs::symlink(dir.0.join("elsewhere"), dir.0.join(FOLDER)).unwrap();
        assert_eq!(
            (read_now(&dir.0, A), written_at(&dir.0, A)),
            (None, None),
            "folder"
        );
        std::fs::remove_file(dir.0.join(FOLDER)).unwrap();
        std::fs::create_dir(dir.0.join(FOLDER)).unwrap();
        std::os::unix::fs::symlink(
            dir.0.join("elsewhere").join(format!("{A}.wav")),
            dir.0.join(FOLDER).join(format!("{A}.wav")),
        )
        .unwrap();
        assert_eq!(
            (read_now(&dir.0, A), written_at(&dir.0, A)),
            (None, None),
            "clip"
        );
    }

    /// `replies/<session>/` with `files`, and an index that lists `marks`.
    fn keep(dir: &Path, session: &str, marks: &[&str], files: &[&str]) -> PathBuf {
        let folder = dir.join(FOLDER).join(session);
        std::fs::create_dir_all(&folder).unwrap();
        let replies: Vec<_> = marks
            .iter()
            .map(|m| serde_json::json!({"mark": m, "at": 5.5, "voice": "af_bella", "seconds": 1.2, "bytes": 9}))
            .collect();
        let index = serde_json::json!({"v": 1, "replies": replies}).to_string();
        std::fs::write(folder.join("index.json"), index).unwrap();
        for f in files {
            std::fs::write(folder.join(f), b"OggS\0a reply").unwrap();
        }
        folder
    }

    #[test]
    fn the_replies_kept_of_a_session_are_listed_and_read_by_mark() {
        let s = Scratch::new("replies-kept");
        let (one, two) = (mark_of("Done."), mark_of("Two."));
        assert!(kept(&s.0, A).is_empty(), "an older keryx keeps none");
        assert_eq!(read_kept(&s.0, A, &one), None);
        keep(
            &s.0,
            A,
            &[&one, &two, "../../x", "ABC"],
            &[&format!("{one}.opus")],
        );
        assert_eq!(kept(&s.0, A), [one.clone(), two.clone()], "only marks");
        assert_eq!(read_kept(&s.0, A, &one).unwrap(), b"OggS\0a reply");
        assert_eq!(read_kept(&s.0, A, &two), None, "deleted since");
        assert_eq!(read_kept(&s.0, "../fleet", &one), None);
        assert!(kept(&s.0, "../fleet").is_empty());
    }

    #[test]
    fn what_is_not_a_kept_reply_is_not_read() {
        let s = Scratch::new("replies-kept-odd");
        let mark = mark_of("Done.");
        let file = format!("{mark}.opus");
        let folder = keep(&s.0, A, &[&mark], &[&file, "x.opus"]);
        for bad in ["x", "", "../x", &mark.to_uppercase(), &format!("{mark}0")] {
            assert_eq!(read_kept(&s.0, A, bad), None, "{bad}");
        }
        std::fs::write(folder.join(&file), b"RIFF").unwrap();
        assert_eq!(read_kept(&s.0, A, &mark), None, "no Ogg");
        std::fs::write(folder.join(&file), vec![b'O'; MAX_BYTES as usize + 1]).unwrap();
        assert_eq!(read_kept(&s.0, A, &mark), None, "too large");
        for index in [
            "",
            "[]",
            "{\"v\":2,\"replies\":[]}",
            "{\"v\":1,\"replies\":7}",
        ] {
            std::fs::write(folder.join("index.json"), index).unwrap();
            assert!(kept(&s.0, A).is_empty(), "{index}");
        }
    }

    #[cfg(unix)]
    #[test]
    fn a_link_is_no_kept_reply() {
        use std::os::unix::fs::symlink;
        let s = Scratch::new("replies-kept-link");
        let mark = mark_of("Done.");
        let file = format!("{mark}.opus");
        const B: &str = "0b6e1c5a-1111-4222-8333-444455556666";
        let folder = keep(&s.0, A, &[&mark], &[&file]);
        symlink(&folder, s.0.join(FOLDER).join(B)).unwrap();
        assert!(kept(&s.0, B).is_empty() && read_kept(&s.0, B, &mark).is_none());
        std::fs::rename(folder.join(&file), folder.join("real")).unwrap();
        symlink(folder.join("real"), folder.join(&file)).unwrap();
        assert_eq!(read_kept(&s.0, A, &mark), None);
    }
}
