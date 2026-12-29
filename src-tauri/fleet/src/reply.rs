//! keryx's reply clips: each session's latest spoken reply as one WAV at
//! `<klepsydra dir>/replies/<session id>.wav` (keryx `docs/reply-clips.md`).
//! keryx writes them; klepsydra only reads.

use std::collections::HashMap;
use std::fs::File;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

use crate::memo::{self, Kind, Listed, Stamp};
use crate::session::is_session_id;

pub const FOLDER: &str = "replies";
/// A clip larger than this is not read: about 175 s of keryx's 24 kHz 16-bit
/// mono, past any spoken summary. It bounds what one phone request holds
/// and how long the phone server's one thread spends reading.
pub const MAX_BYTES: u64 = 8 * 1024 * 1024;
/// A RIFF/WAVE header alone, with no sound after it.
const HEADER_BYTES: u64 = 44;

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

/// When each session's clip was last written, in epoch seconds, by session id,
/// from one listing of the clips' folder. Not in it: a symlink, an empty clip
/// or one over `MAX_BYTES`. keryx writes a clip whole and renames it, so its
/// entry shows its length and time at once.
pub fn written(dir: &Path) -> HashMap<String, i64> {
    let Some(folder) = folder(dir) else {
        return HashMap::new();
    };
    let clip = |e: Listed| {
        let session = e.name.to_str()?.strip_suffix(".wav")?;
        if !is_session_id(session) {
            return None;
        }
        // A file system whose listing gives no stamp is asked per clip.
        let stamp = (e.kind == Kind::File)
            .then(|| e.stamp.or_else(|| Stamp::at(&folder.join(&e.name))))??;
        if stamp.len <= HEADER_BYTES || stamp.len > MAX_BYTES {
            return None;
        }
        let at = stamp.modified.duration_since(UNIX_EPOCH).ok()?;
        Some((session.to_owned(), i64::try_from(at.as_secs()).ok()?))
    };
    memo::list(&folder)
        .unwrap_or_default()
        .into_iter()
        .filter_map(clip)
        .collect()
}

/// `session`'s clip, read through one handle and held to `MAX_BYTES`; None
/// where `written` has none.
pub fn read(dir: &Path, session: &str) -> Option<Vec<u8>> {
    let path = path(dir, session)?;
    if !std::fs::symlink_metadata(&path).is_ok_and(|m| m.is_file()) {
        return None;
    }
    let file = File::open(&path).ok()?;
    if !file.metadata().is_ok_and(|m| m.is_file()) {
        return None;
    }
    let mut bytes = Vec::new();
    file.take(MAX_BYTES + 1).read_to_end(&mut bytes).ok()?;
    let len = bytes.len() as u64;
    (len > HEADER_BYTES
        && len <= MAX_BYTES
        && bytes.starts_with(b"RIFF")
        && bytes[8..12] == *b"WAVE")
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
        written(dir).get(session).copied()
    }

    #[test]
    fn a_sessions_clip_is_read_with_its_time() {
        let dir = Scratch::new("reply-read");
        std::fs::create_dir_all(dir.0.join(FOLDER)).unwrap();
        let clip = wav(240);
        std::fs::write(dir.0.join(FOLDER).join(format!("{A}.wav")), &clip).unwrap();
        assert_eq!(read(&dir.0, A), Some(clip));
        assert!(written_at(&dir.0, A).is_some_and(|t| t > 1_700_000_000));
    }

    #[test]
    fn no_clip_a_bad_id_or_a_bad_file_reads_as_none() {
        let dir = Scratch::new("reply-none");
        assert_eq!(read(&dir.0, A), None, "no folder");
        std::fs::create_dir_all(dir.0.join(FOLDER)).unwrap();
        assert_eq!(
            (read(&dir.0, A), written_at(&dir.0, A)),
            (None, None),
            "no clip"
        );
        for id in ["", "../fleet/x", "not-a-session", &format!("{A}/../{A}")] {
            assert_eq!(read(&dir.0, id), None, "{id}");
        }
        let file = dir.0.join(FOLDER).join(format!("{A}.wav"));
        std::fs::write(&file, b"RIFF").unwrap();
        assert_eq!(
            (read(&dir.0, A), written_at(&dir.0, A)),
            (None, None),
            "a header and less"
        );
        let mut not_wave = wav(240);
        not_wave[8..12].copy_from_slice(b"AVI ");
        std::fs::write(&file, not_wave).unwrap();
        assert_eq!(read(&dir.0, A), None, "not a WAVE");
        std::fs::remove_file(&file).unwrap();
        std::fs::create_dir(&file).unwrap();
        assert_eq!(
            (read(&dir.0, A), written_at(&dir.0, A)),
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
            (read(&dir.0, A), written_at(&dir.0, A)),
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
            (read(&dir.0, A), written_at(&dir.0, A)),
            (None, None),
            "clip"
        );
    }
}
