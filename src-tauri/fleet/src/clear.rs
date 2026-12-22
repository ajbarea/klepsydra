//! Clear: take an ended or silent session's card off the wall. Its record stays,
//! since the fleet hook gives faces by it (docs/faces.md).

use std::io::ErrorKind;
use std::path::Path;

use serde_json::Value;

use crate::lookup;
use crate::session::is_session_id;

/// Whether session `id` in `snapshot` may be cleared: only an ended or silent
/// one, and only while it is still on the wall.
pub fn check_clearable(snapshot: Option<&Value>, id: &str) -> Result<(), String> {
    let status = snapshot
        .and_then(|v| lookup::session(v, id))
        .ok_or("That session is no longer on the wall.")?
        .get("status")
        .and_then(Value::as_str);
    match status {
        Some("ended" | "silent") => Ok(()),
        _ => Err("Only an ended or silent card can be cleared.".into()),
    }
}

/// The mark that keeps a cleared card off the wall, `<id>.cleared` beside its
/// record: `scan` passes the session over until the hook takes the mark away,
/// at the session's next event or with its record.
pub const MARK: &str = "cleared";

/// Leave the mark for session `id` in `fleet`. Only beside a record that is a
/// regular file, and never through a link.
pub fn hide_session(fleet: &Path, id: &str) -> Result<(), String> {
    if !is_session_id(id) {
        return Err("Not a session id.".into());
    }
    match std::fs::symlink_metadata(fleet) {
        Ok(m) if m.is_dir() => {}
        _ => return Err("The fleet folder is missing or not a plain folder.".into()),
    }
    match std::fs::symlink_metadata(fleet.join(format!("{id}.json"))) {
        Ok(m) if m.is_file() => {}
        Ok(_) => {
            return Err(format!(
                "{id}.json is not a plain file, so nothing was cleared."
            ))
        }
        // Gone already: nothing is left to hide.
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(()),
        Err(e) => return Err(e.to_string()),
    }
    let mark = fleet.join(format!("{id}.{MARK}"));
    // create_new follows no link and writes over nothing.
    match std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&mark)
    {
        Ok(_) => Ok(()),
        Err(_) if std::fs::symlink_metadata(&mark).is_ok_and(|m| m.is_file()) => Ok(()),
        Err(e) => Err(format!("Could not clear {id}: {e}")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scan::tests::Scratch;
    use serde_json::json;

    const ID: &str = "11111111-2222-4333-8444-555555555555";

    fn snap(status: &str) -> Value {
        json!({"sessions": [{"session_id": ID, "status": status}]})
    }

    #[test]
    fn no_snapshot_or_missing_id_is_off_the_wall() {
        let gone = "That session is no longer on the wall.";
        assert_eq!(check_clearable(None, ID), Err(gone.into()));
        let other = snap("ended");
        assert_eq!(
            check_clearable(Some(&other), "99999999-2222-4333-8444-555555555555"),
            Err(gone.into())
        );
    }

    #[test]
    fn only_ended_and_silent_are_clearable() {
        for s in ["ended", "silent"] {
            assert_eq!(check_clearable(Some(&snap(s)), ID), Ok(()), "{s}");
        }
        for s in ["working", "done", "needs_you"] {
            assert_eq!(
                check_clearable(Some(&snap(s)), ID),
                Err("Only an ended or silent card can be cleared.".into()),
                "{s}"
            );
        }
    }

    #[test]
    fn a_cleared_card_leaves_the_wall_and_its_record_stays() {
        let d = Scratch::new("clear-hide");
        let text = crate::scan::tests::session(ID, "ended");
        d.write(&format!("{ID}.json"), &text);
        d.write(&format!("{ID}.beat"), "x");
        assert_eq!(crate::scan::scan(&d.0).entries.len(), 1);
        for _ in 0..2 {
            hide_session(&d.0, ID).unwrap(); // twice changes nothing
        }
        let listing = crate::scan::scan(&d.0);
        assert!(listing.entries.is_empty() && listing.problems.is_empty());
        assert_eq!(
            std::fs::read_to_string(d.0.join(format!("{ID}.json"))).unwrap(),
            text
        );
        // The hook takes the mark away at the session's next event.
        std::fs::remove_file(d.0.join(format!("{ID}.{MARK}"))).unwrap();
        assert_eq!(crate::scan::scan(&d.0).entries.len(), 1);
    }

    #[test]
    fn a_card_whose_record_is_gone_leaves_no_mark() {
        let d = Scratch::new("clear-gone");
        hide_session(&d.0, ID).unwrap();
        assert_eq!(std::fs::read_dir(&d.0).unwrap().count(), 0);
    }

    #[test]
    fn refuses_a_bad_id_and_a_path() {
        let d = Scratch::new("clear-badid");
        assert!(hide_session(&d.0, "../x").is_err());
        assert!(hide_session(&d.0, &format!("{ID}/..")).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn a_symlink_is_never_followed() {
        let d = Scratch::new("clear-link");
        let outside = Scratch::new("clear-outside");
        outside.write("keep", "x");
        let target = outside.0.join("keep");
        d.write(&format!("{ID}.json"), "x");
        std::os::unix::fs::symlink(&target, d.0.join(format!("{ID}.{MARK}"))).unwrap();
        assert!(hide_session(&d.0, ID).is_err());
        assert_eq!(std::fs::read_to_string(&target).unwrap(), "x");
        let d = Scratch::new("clear-link-record");
        std::os::unix::fs::symlink(&target, d.0.join(format!("{ID}.json"))).unwrap();
        assert!(hide_session(&d.0, ID).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn a_symlinked_fleet_folder_is_refused() {
        let real = Scratch::new("clear-real");
        let d = Scratch::new("clear-linkdir");
        let link = d.0.join("fleet");
        std::os::unix::fs::symlink(&real.0, &link).unwrap();
        real.write(&format!("{ID}.json"), "x");
        assert!(hide_session(&link, ID).is_err());
        assert!(!real.0.join(format!("{ID}.{MARK}")).exists());
    }
}
