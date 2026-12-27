//! A session's conversation for its view (#1172): what the person typed and
//! what the agent answered, read from the engine's own transcript in pieces,
//! newest first. A transcript can be hundreds of MB and sits across a slow file
//! share on Windows, so one call reads a bounded part of it. Nothing is kept or
//! written, and the phone server has no way in.

use std::path::Path;

use serde::Serialize;
use serde_json::Value;

use crate::bounded::{hold, Held, Refused};

/// How much is read at a time.
const WINDOW: u64 = 256 * 1024;
/// A line longer than this is stepped over: a tool's output or a picture. The
/// longest seen in 40 transcripts was 4.7 MB.
const LINE_MAX: u64 = 8 * 1024 * 1024;
/// About as much as one call reads: most lines are the engine's own records.
const BUDGET: u64 = 16 * 1024 * 1024;
/// Messages after which a call stops reading.
const ENOUGH: usize = 30;

/// One entry of the conversation.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(tag = "kind", rename_all = "lowercase")]
pub enum Said {
    /// What the person typed.
    You { text: String, at: Option<String> },
    /// What the agent answered.
    Agent { text: String, at: Option<String> },
    /// Tools the agent ran between two messages.
    Tools { count: usize },
}

/// A part of the conversation, oldest first.
#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize)]
pub struct Page {
    pub said: Vec<Said>,
    /// Where to read on for older ones; None at the start of the file.
    pub older: Option<u64>,
    /// Where to read on for newer ones.
    pub newer: u64,
    /// There is more after `newer` already.
    pub more: bool,
}

/// Whose transcript it is: each engine writes a shape of its own.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Shape {
    Claude,
    Agy,
}

impl Shape {
    /// The shape `engine` writes (none is Claude Code, from an older hook), or
    /// None for an engine whose file is not read.
    pub fn of(engine: Option<&str>) -> Option<Self> {
        match engine {
            None | Some("claude") => Some(Shape::Claude),
            Some("agy") => Some(Shape::Agy),
            _ => None,
        }
    }

    fn read(self, line: &[u8]) -> Vec<Said> {
        // Most lines are neither side's words: they are not worth parsing.
        let marks: &[&str] = match self {
            Shape::Claude => &["\"user\"", "\"assistant\"", "\"queued_command\""],
            Shape::Agy => &["USER_INPUT", "PLANNER_RESPONSE"],
        };
        let Ok(text) = std::str::from_utf8(line) else {
            return Vec::new();
        };
        if !marks.iter().any(|m| text.contains(m)) {
            return Vec::new();
        }
        match serde_json::from_str(text) {
            Ok(v) if self == Shape::Claude => claude(&v),
            Ok(v) => agy(&v),
            Err(_) => Vec::new(),
        }
    }
}

fn str_of(v: &Value, key: &str) -> Option<String> {
    v.get(key)?.as_str().map(String::from)
}

/// The words of a message's content: a text, or the text blocks of a list.
fn words(content: Option<&Value>) -> String {
    match content {
        Some(Value::String(s)) => s.trim().to_owned(),
        Some(Value::Array(blocks)) => blocks
            .iter()
            .filter(|b| b.get("type").and_then(Value::as_str) == Some("text"))
            .filter_map(|b| b.get("text")?.as_str())
            .map(str::trim)
            .filter(|t| !t.is_empty())
            .collect::<Vec<_>>()
            .join("\n\n"),
        _ => String::new(),
    }
}

/// Only a line Claude Code marks as a human's is the person's: a task's notice,
/// another session's message and a summary are `user` lines too.
fn by_a_human(v: &Value) -> bool {
    v.pointer("/origin/kind").and_then(Value::as_str) == Some("human")
}

fn claude(v: &Value) -> Vec<Said> {
    let set = |k: &str| v.get(k).and_then(Value::as_bool) == Some(true);
    if [
        "isSidechain",
        "isMeta",
        "isCompactSummary",
        "isApiErrorMessage",
    ]
    .iter()
    .any(|k| set(k))
    {
        return Vec::new();
    }
    let at = str_of(v, "timestamp");
    let you = |text: String| match text.is_empty() {
        true => Vec::new(),
        false => vec![Said::You {
            text,
            at: at.clone(),
        }],
    };
    match v.get("type").and_then(Value::as_str) {
        Some("user") if by_a_human(v) => you(words(v.pointer("/message/content"))),
        // Typed while a turn ran.
        Some("attachment") => match v.get("attachment") {
            Some(a)
                if a.get("type").and_then(Value::as_str) == Some("queued_command")
                    && by_a_human(a) =>
            {
                you(words(a.get("prompt")))
            }
            _ => Vec::new(),
        },
        Some("assistant") => {
            let content = v.pointer("/message/content");
            let text = words(content);
            let runs = content.and_then(Value::as_array).map_or(0, |blocks| {
                blocks
                    .iter()
                    .filter(|b| b.get("type").and_then(Value::as_str) == Some("tool_use"))
                    .count()
            });
            answered(text, at, runs)
        }
        _ => Vec::new(),
    }
}

fn agy(v: &Value) -> Vec<Said> {
    let at = str_of(v, "created_at");
    let is = |k: &str, want: &str| v.get(k).and_then(Value::as_str) == Some(want);
    let text = words(v.get("content"));
    if is("type", "USER_INPUT") && is("source", "USER_EXPLICIT") && !text.is_empty() {
        return vec![Said::You { text, at }];
    }
    if is("type", "PLANNER_RESPONSE") {
        let runs = v.get("tool_calls").and_then(Value::as_array);
        return answered(text, at, runs.map_or(0, Vec::len));
    }
    Vec::new()
}

/// An answer, then the tools it ran.
fn answered(text: String, at: Option<String>, runs: usize) -> Vec<Said> {
    let mut said = Vec::new();
    if !text.is_empty() {
        said.push(Said::Agent { text, at });
    }
    if runs > 0 {
        said.push(Said::Tools { count: runs });
    }
    said
}

/// `said` with neighbouring tool runs as one.
fn joined(said: impl IntoIterator<Item = Said>) -> Vec<Said> {
    let mut out: Vec<Said> = Vec::new();
    for s in said {
        match (out.last_mut(), s) {
            (Some(Said::Tools { count }), Said::Tools { count: more }) => *count += more,
            (_, s) => out.push(s),
        }
    }
    out
}

fn messages(said: &[Said]) -> usize {
    said.iter()
        .filter(|s| !matches!(s, Said::Tools { .. }))
        .count()
}

/// The part of the conversation in `path` that ends at offset `before`, or at
/// the file's end.
pub fn older(path: &Path, shape: Shape, before: Option<u64>) -> Result<Page, Refused> {
    let mut held = hold(path)?;
    let mut end = before.map_or(held.len, |b| b.min(held.len));
    let (mut window, mut spent) = (WINDOW, 0);
    let mut back: Vec<Said> = Vec::new(); // newest first
    let mut newer = None;
    while end > 0 && messages(&back) < ENOUGH && spent < BUDGET {
        let start = end.saturating_sub(window);
        let bytes = held.between(start, end)?;
        spent += end - start;
        // What follows the last line's end is a line still being written, or
        // the head of one stepped over.
        let last = bytes.iter().rposition(|b| *b == b'\n').map(|i| i + 1);
        if let Some(last) = last {
            newer.get_or_insert(start + last as u64);
        }
        // The window begins inside a line, unless at the file's start.
        let first = match start {
            0 => Some(0),
            _ => bytes.iter().position(|b| *b == b'\n').map(|i| i + 1),
        };
        match (first, last) {
            (Some(first), Some(last)) if first < last => {
                for line in bytes[first..last].rsplit(|b| *b == b'\n') {
                    back.extend(shape.read(line).into_iter().rev());
                }
                end = start + first as u64;
                window = WINDOW;
            }
            // Only the end of a line: go on from there.
            (_, Some(last)) if start + (last as u64) < end => end = start + last as u64,
            _ if start == 0 => end = 0,
            _ if window < LINE_MAX => window *= 2,
            _ => (end, window) = (start, WINDOW),
        }
    }
    Ok(Page {
        said: joined(back.into_iter().rev()),
        older: (end > 0).then_some(end),
        newer: newer.unwrap_or(0),
        more: false,
    })
}

/// What came into `path` after offset `after`, a line's end `older` or `newer`
/// gave; None when the file is now shorter, so another one took its place.
pub fn newer(path: &Path, shape: Shape, after: u64) -> Result<Option<Page>, Refused> {
    let mut held: Held = hold(path)?;
    if held.len < after {
        return Ok(None);
    }
    let (mut at, mut window, mut spent) = (after, WINDOW, 0);
    let mut said = Vec::new();
    while at < held.len && messages(&said) < ENOUGH && spent < BUDGET {
        let end = held.len.min(at + window);
        let bytes = held.between(at, end)?;
        spent += end - at;
        match bytes.iter().rposition(|b| *b == b'\n') {
            Some(last) => {
                for line in bytes[..last].split(|b| *b == b'\n') {
                    said.extend(shape.read(line));
                }
                at += last as u64 + 1;
                window = WINDOW;
            }
            None if end == held.len => break, // still being written
            None if window < LINE_MAX => window *= 2,
            None => (at, window) = (end, WINDOW), // the rest of it reads as no message
        }
    }
    let more = at < held.len && (messages(&said) >= ENOUGH || spent >= BUDGET);
    Ok(Some(Page {
        said: joined(said),
        older: None,
        newer: at,
        more,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::scan::tests::Scratch;
    use std::path::PathBuf;

    fn human(text: &str) -> String {
        serde_json::json!({"type":"user","origin":{"kind":"human"},"timestamp":"T","message":{"role":"user","content":text}}).to_string()
    }
    fn agent(text: &str) -> String {
        serde_json::json!({"type":"assistant","timestamp":"T","message":{"content":[{"type":"text","text":text}]}}).to_string()
    }
    fn tool() -> String {
        r#"{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{}}]}}"#.into()
    }
    fn you(text: &str) -> Said {
        Said::You {
            text: text.into(),
            at: Some("T".into()),
        }
    }
    fn it(text: &str) -> Said {
        Said::Agent {
            text: text.into(),
            at: Some("T".into()),
        }
    }
    fn file(dir: &Scratch, lines: &[String]) -> PathBuf {
        let path = dir.0.join("t.jsonl");
        std::fs::write(
            &path,
            lines.iter().map(|l| format!("{l}\n")).collect::<String>(),
        )
        .unwrap();
        path
    }
    /// Every message of `path`, page by page from its end.
    fn all(path: &Path) -> Vec<Said> {
        let (mut said, mut before, mut calls) = (Vec::new(), None, 0);
        loop {
            let page = older(path, Shape::Claude, before).unwrap();
            said.splice(0..0, page.said);
            calls += 1;
            assert!(calls < 1000, "it never reaches the start");
            match page.older {
                Some(at) => {
                    assert!(
                        before.is_none_or(|b| at < b),
                        "it goes back: {at}, {before:?}"
                    );
                    before = Some(at);
                }
                None => return joined(said),
            }
        }
    }

    #[test]
    fn only_the_persons_words_and_the_answers_are_read() {
        let dir = Scratch::new("chat-words");
        let lines = [
            human("Hello"),
            tool(),
            r#"{"type":"user","message":{"content":[{"type":"tool_result","content":"out"}]}}"#.into(),
            tool(),
            agent("Done"),
            r#"{"type":"user","origin":{"kind":"task-notification"},"message":{"content":"<task-notification>"}}"#.into(),
            r#"{"type":"user","origin":{"kind":"peer"},"message":{"content":"from a peer"}}"#.into(),
            r#"{"type":"user","message":{"content":"no origin"}}"#.into(),
            r#"{"type":"user","isMeta":true,"origin":{"kind":"human"},"message":{"content":"meta"}}"#.into(),
            r#"{"type":"user","isCompactSummary":true,"origin":{"kind":"human"},"message":{"content":"summary"}}"#.into(),
            r#"{"type":"assistant","isSidechain":true,"message":{"content":[{"type":"text","text":"a helper"}]}}"#.into(),
            r#"{"type":"assistant","message":{"content":[{"type":"thinking","thinking":"hm"}]}}"#.into(),
            r#"{"type":"attachment","timestamp":"T","attachment":{"type":"queued_command","prompt":"And this","origin":{"kind":"human"}}}"#.into(),
            r#"{"type":"attachment","attachment":{"type":"queued_command","prompt":"a notice","origin":{"kind":"task-notification"}}}"#.into(),
            "{broken \"user\"".into(),
        ];
        let page = older(&file(&dir, &lines), Shape::Claude, None).unwrap();
        let want = [
            you("Hello"),
            Said::Tools { count: 2 },
            it("Done"),
            you("And this"),
        ];
        assert_eq!(page.said, want);
        assert_eq!(page.older, None);
    }

    #[test]
    fn antigravitys_file_reads_too_and_an_unknown_engine_does_not() {
        let dir = Scratch::new("chat-agy");
        let lines = [
            r#"{"type":"USER_INPUT","source":"USER_EXPLICIT","created_at":"T","content":"Look"}"#.into(),
            r#"{"type":"PLANNER_RESPONSE","source":"MODEL","created_at":"T","tool_calls":[{"name":"a"},{"name":"b"}]}"#.into(),
            r#"{"type":"GENERIC","source":"MODEL","content":"PLANNER_RESPONSE in a tool's output"}"#.into(),
            r#"{"type":"PLANNER_RESPONSE","source":"MODEL","created_at":"T","content":"Seen"}"#.into(),
        ];
        let page = older(&file(&dir, &lines), Shape::Agy, None).unwrap();
        assert_eq!(
            page.said,
            [you("Look"), Said::Tools { count: 2 }, it("Seen")]
        );
        assert_eq!(Shape::of(None), Some(Shape::Claude));
        assert_eq!(Shape::of(Some("copilot")), None);
    }

    #[test]
    fn a_long_conversation_comes_in_pieces_with_none_lost_or_twice() {
        let dir = Scratch::new("chat-pieces");
        // Lines of many lengths, so that windows begin at every place in one.
        let texts: Vec<String> = (0..900)
            .map(|i| format!("{i} {}", "é".repeat(i * 37 % 4001)))
            .collect();
        let lines: Vec<String> = texts.iter().map(|t| agent(t)).collect();
        let path = file(&dir, &lines);
        assert!(std::fs::metadata(&path).unwrap().len() > 8 * WINDOW);
        let first = older(&path, Shape::Claude, None).unwrap();
        assert!(messages(&first.said) < 900, "one piece, not the whole file");
        assert_eq!(first.said.last(), Some(&it(texts[899].trim())));
        let want: Vec<Said> = texts.iter().map(|t| it(t.trim())).collect();
        assert_eq!(all(&path), want);
    }

    #[test]
    fn a_line_longer_than_a_window_is_read_and_one_past_the_limit_is_stepped_over() {
        let dir = Scratch::new("chat-long");
        let long = "x".repeat(3 * WINDOW as usize);
        let huge = "y".repeat(2 * LINE_MAX as usize + 5);
        let path = file(
            &dir,
            &[
                human("a"),
                agent(&long),
                human("b"),
                agent(&huge),
                human("c"),
            ],
        );
        assert_eq!(all(&path), [you("a"), it(&long), you("b"), you("c")]);
        let mut at = 0;
        let mut said = Vec::new();
        loop {
            let page = newer(&path, Shape::Claude, at).unwrap().unwrap();
            said.extend(page.said);
            at = page.newer;
            if !page.more {
                break;
            }
        }
        assert_eq!(said, [you("a"), it(&long), you("b"), you("c")]);
    }

    #[test]
    fn newer_messages_follow_from_where_the_first_piece_ended() {
        use std::io::Write;
        let dir = Scratch::new("chat-newer");
        let path = file(&dir, &[human("a")]);
        let mut to = std::fs::OpenOptions::new()
            .append(true)
            .open(&path)
            .unwrap();
        let next = agent("b");
        let (head, tail) = next.split_at(20);
        write!(to, "{head}").unwrap(); // a line being written
        let page = older(&path, Shape::Claude, None).unwrap();
        assert_eq!(page.said, [you("a")]);
        let after = |at| newer(&path, Shape::Claude, at).unwrap().unwrap();
        let none = after(page.newer);
        assert_eq!(
            (none.said.len(), none.newer, none.more),
            (0, page.newer, false)
        );
        writeln!(to, "{tail}").unwrap();
        let got = after(none.newer);
        assert_eq!(got.said, [it("b")]);
        assert_eq!(got.newer, std::fs::metadata(&path).unwrap().len());
        std::fs::write(&path, "").unwrap();
        assert_eq!(newer(&path, Shape::Claude, got.newer).unwrap(), None);
    }

    #[test]
    fn an_empty_or_missing_file_has_no_conversation() {
        let dir = Scratch::new("chat-none");
        let page = older(&file(&dir, &[]), Shape::Claude, None).unwrap();
        assert_eq!(page, Page::default());
        assert!(matches!(
            older(&dir.0.join("no.jsonl"), Shape::Claude, None),
            Err(Refused::Missing)
        ));
    }
}
