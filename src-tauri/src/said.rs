//! The card's line for a finished launcher call, the same whichever way the
//! call went: a process of its own or the launcher helper (#717).

/// The last non-blank line of `text`.
pub fn last_line(text: &str) -> String {
    text.lines()
        .map(str::trim)
        .rfind(|l| !l.is_empty())
        .unwrap_or("")
        .to_string()
}

/// The last non-blank line, capped at 200 characters for error messages.
pub fn error_line(text: &str) -> String {
    last_line(text).chars().take(200).collect()
}

/// A call that ended `ok`, with `stdout` and `stderr`, in the card's words:
/// on success the last stdout line; on failure the last stderr line, else the
/// last stdout line, else `exited`.
pub fn card_line(
    ok: bool,
    stdout: &str,
    stderr: &str,
    exited: impl FnOnce() -> String,
) -> Result<String, String> {
    if ok {
        return Ok(last_line(stdout));
    }
    let err = error_line(stderr);
    if !err.is_empty() {
        return Err(err);
    }
    let err = error_line(stdout);
    Err(if err.is_empty() { exited() } else { err })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn card_line_prefers_stdout_on_success_and_stderr_on_failure() {
        let exited = || "exited".to_string();
        assert_eq!(
            card_line(true, "a\nok\n", "warn\n", exited),
            Ok("ok".into())
        );
        assert_eq!(
            card_line(false, "a\n", "\nbad\n\n", exited),
            Err("bad".into())
        );
        assert_eq!(
            card_line(false, "said\n", " \n", exited),
            Err("said".into())
        );
        assert_eq!(card_line(false, "", "", exited), Err("exited".into()));
        assert_eq!(
            card_line(false, "", &"x".repeat(300), exited).map_err(|e| e.len()),
            Err(200)
        );
    }
}
