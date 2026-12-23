//! How a finished launcher call went: the card's line and what the log keeps,
//! the same whichever way the call went, a process of its own or the launcher
//! helper.

use crate::launch::{HOST_CODE, HOST_WARNING};

/// Why a call failed.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Failure {
    /// The card's line.
    pub card: String,
    /// The process's exit code, when it ended with one.
    pub exit_code: Option<i32>,
    /// The code the failure was named with, when it was.
    pub error_code: Option<String>,
    /// Nothing answered in time, so the call may still land.
    pub late: bool,
}

impl Failure {
    /// No answer in time; `card` says so.
    pub fn late(card: String) -> Self {
        Self {
            card,
            late: true,
            ..Self::default()
        }
    }
}

impl From<String> for Failure {
    fn from(card: String) -> Self {
        Self {
            card,
            ..Self::default()
        }
    }
}

/// The last non-blank line of `text`.
pub fn last_line(text: &str) -> String {
    text.lines()
        .map(str::trim)
        .rfind(|l| !l.is_empty())
        .unwrap_or("")
        .to_string()
}

fn short(line: &str) -> String {
    line.chars().take(200).collect()
}

/// The last non-blank line, capped at 200 characters for error messages.
pub fn error_line(text: &str) -> String {
    short(&last_line(text))
}

/// In the advice that ends a failure on the way into Linux, which says nothing of it.
const SEARCH_ISSUES: &str = "consider searching for existing issues";

/// The line of `text` that says what failed, and the code for it: the last
/// line, or, when the call never got into Linux, the first that is no warning.
/// There the code follows it, and the advice in newer versions.
fn reason(text: &str) -> (String, Option<String>) {
    let coded = |l: &str| {
        let (_, code) = l.rsplit_once(": ")?;
        code.starts_with(HOST_CODE).then(|| short(code))
    };
    let lines = || text.lines().map(str::trim).filter(|l| !l.is_empty());
    let last = last_line(text);
    let code = lines().find_map(coded);
    if code.is_none() && !last.contains(SEARCH_ISSUES) {
        return (short(&last), None);
    }
    let first = lines().find(|l| !l.starts_with(HOST_WARNING) && coded(l).is_none());
    (short(first.unwrap_or(&last)), code)
}

/// A call that ended with exit code `code` (None: by a signal), `stdout` and
/// `stderr`: on success its last stdout line; on failure what stderr gives as
/// the reason, else what stdout does, else `exited`.
pub fn card_line(
    code: Option<i32>,
    stdout: &str,
    stderr: &str,
    exited: impl FnOnce() -> String,
) -> Result<String, Failure> {
    if code == Some(0) {
        return Ok(last_line(stdout));
    }
    let (card, error_code) = [stderr, stdout]
        .map(reason)
        .into_iter()
        .find(|(line, _)| !line.is_empty())
        .unwrap_or_else(|| (exited(), None));
    Err(Failure {
        card,
        exit_code: code,
        error_code,
        late: false,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn failed(code: i32, stdout: &str, stderr: &str) -> Failure {
        card_line(Some(code), stdout, stderr, || "exited".into()).unwrap_err()
    }

    #[test]
    fn card_line_prefers_stdout_on_success_and_stderr_on_failure() {
        let ok = card_line(Some(0), "a\nok\n", "warn\n", || unreachable!());
        assert_eq!(ok, Ok("ok".into()));
        assert_eq!(
            failed(3, "a\n", "\nbad\n\n"),
            Failure {
                exit_code: Some(3),
                ..Failure::from("bad".to_owned())
            }
        );
        assert_eq!(failed(1, "said\n", " \n").card, "said");
        assert_eq!(failed(1, "", "").card, "exited");
        assert_eq!(failed(1, "", &"x".repeat(300)).card.len(), 200);
        let killed = card_line(None, "", "", || "by a signal".into()).unwrap_err();
        assert_eq!(
            (killed.card.as_str(), killed.exit_code),
            ("by a signal", None)
        );
    }
}
