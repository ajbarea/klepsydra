//! How a finished launcher call went: the card's line and what the log keeps,
//! the same whichever way the call went, a process of its own or the launcher
//! helper.

/// Why a call failed.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Failure {
    /// The card's line.
    pub card: String,
    /// The process's exit code, when it ended with one.
    pub exit_code: Option<i32>,
    /// The code WSL names its own failure with (`Wsl/Service/0x8007274c`).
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

/// The line wsl.exe ends a failure of its own with, which says nothing of it.
const SEARCH_ISSUES: &str = "consider searching for existing issues";
/// Before the code wsl.exe names its failure with.
const ERROR_CODE: &str = "Error code:";

/// The line of `text` that says what failed, and WSL's code for it: the last
/// line, or the first when that last is only WSL's advice.
fn reason(text: &str) -> (String, Option<String>) {
    let last = last_line(text);
    if !last.contains(SEARCH_ISSUES) {
        return (short(&last), None);
    }
    let lines = || {
        text.lines()
            .map(str::trim)
            .filter(|l| !l.is_empty() && !l.contains(SEARCH_ISSUES))
    };
    let first = lines().next().unwrap_or(&last);
    let code = lines().find_map(|l| l.strip_prefix(ERROR_CODE));
    (short(first), code.map(|c| short(c.trim())))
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

    #[test]
    fn a_wsl_failure_is_told_by_its_first_line_and_not_by_its_advice() {
        let advice = "If this error was unexpected, please consider searching for existing issues at https://github.com/microsoft/WSL/issues";
        let wsl = format!(
            "\r\nThe operation timed out because a response was not received from the virtual machine or container.\r\nError code: Wsl/Service/CreateInstance/HCS_E_CONNECTION_TIMEOUT\r\n{advice}\r\n"
        );
        for (out, err) in [("", wsl.as_str()), (&wsl, "")] {
            assert_eq!(
                failed(-1, out, err),
                Failure {
                    card: "The operation timed out because a response was not received from the virtual machine or container.".into(),
                    exit_code: Some(-1),
                    error_code: Some("Wsl/Service/CreateInstance/HCS_E_CONNECTION_TIMEOUT".into()),
                    late: false,
                }
            );
        }
        // Advice with nothing before it is still all there is.
        assert_eq!(failed(1, "", advice).card, advice);
    }
}
