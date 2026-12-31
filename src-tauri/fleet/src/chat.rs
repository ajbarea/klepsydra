//! A session's conversation for its view (#1172): what the person typed and
//! what the agent answered, read from the engine's own transcript in pieces,
//! newest first. A transcript can be hundreds of MB and sits across a slow file
//! share on Windows, so one call reads a bounded part of it. Nothing is kept or
//! written, and the phone server has no way in.

use std::path::{Path, PathBuf};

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
    /// What the agent answered. `mark` names its sound, where keryx spoke it (`reply::kept`).
    Agent {
        text: String,
        at: Option<String>,
        mark: String,
    },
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
    /// Another file has taken the last one's place: what was shown is gone.
    pub anew: bool,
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

/// What the person typed or pasted: Claude Code puts a paste between two lines of its own.
fn typed(content: Option<&Value>) -> String {
    let mark = |l: &str| {
        let l = l.strip_prefix("</").or_else(|| l.strip_prefix('<'));
        l.and_then(|l| l.strip_prefix("pasted_content")?.strip_suffix('>'))
            .is_some_and(|id| id.is_empty() || (id.starts_with(" id=\"") && id.ends_with('"')))
    };
    let text = words(content);
    let kept: Vec<&str> = text.lines().filter(|l| !mark(l)).collect();
    kept.join("\n").trim().to_owned()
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
    match v.get("type").and_then(Value::as_str) {
        Some("user") if by_a_human(v) => asked(typed(v.pointer("/message/content")), at),
        // Typed while a turn ran.
        Some("attachment") => match v.get("attachment") {
            Some(a)
                if a.get("type").and_then(Value::as_str) == Some("queued_command")
                    && by_a_human(a) =>
            {
                asked(typed(a.get("prompt")), at)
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

/// The notes Antigravity writes after what the person typed: the time, what a
/// mention or a command stands for, an upload, a changed setting. Its docs name
/// neither these tags nor the one round the words; every message of 491
/// sessions had them.
const AGY_NOTES: [&str; 2] = ["ADDITIONAL_METADATA", "USER_SETTINGS_CHANGE"];

/// What the person typed, out of the tags Antigravity puts round it and without
/// its notes, as Claude Code's are left out. The words may hold such tags too,
/// so they end at the last closing one. Notes of another kind stay, and so does
/// a text that is not in this shape.
fn typed_agy(text: String) -> String {
    let inside = text.strip_prefix("<USER_REQUEST>");
    let Some((typed, mut notes)) = inside
        .and_then(|rest| rest.rsplit_once("\n</USER_REQUEST>"))
        .filter(|(_, notes)| notes.is_empty() || notes.starts_with('\n'))
    else {
        return text;
    };
    let mut unknown = Vec::new();
    while !notes.is_empty() {
        if let Some(after) = AGY_NOTES.iter().find_map(|tag| past(notes, tag)) {
            notes = after;
            continue;
        }
        let (line, after) = notes.split_once('\n').unwrap_or((notes, ""));
        unknown.push(line);
        notes = after;
    }
    let said = [typed.trim(), unknown.join("\n").trim()].join("\n\n");
    said.trim().to_owned()
}

/// What follows the block `tag` that `text` starts with.
fn past<'a>(text: &'a str, tag: &str) -> Option<&'a str> {
    let inside = text.strip_prefix(&format!("<{tag}>"))?;
    let close = format!("\n</{tag}>");
    inside.match_indices(&close).find_map(|(at, _)| {
        let after = &inside[at + close.len()..];
        if after.is_empty() {
            return Some(after);
        }
        after.strip_prefix('\n')
    })
}

fn agy(v: &Value) -> Vec<Said> {
    let at = str_of(v, "created_at");
    let is = |k: &str, want: &str| v.get(k).and_then(Value::as_str) == Some(want);
    let text = words(v.get("content"));
    if is("type", "USER_INPUT") && is("source", "USER_EXPLICIT") {
        let mut text = typed_agy(text);
        let media = v.get("media").and_then(Value::as_array);
        if text.is_empty() && media.is_some_and(|m| !m.is_empty()) {
            text = "(attached media)".into(); // Antigravity's own words for it (its 1.6.1 release notes)
        }
        return asked(text, at);
    }
    if is("type", "PLANNER_RESPONSE") {
        let runs = v.get("tool_calls").and_then(Value::as_array);
        return answered(text, at, runs.map_or(0, Vec::len));
    }
    Vec::new()
}

/// What the person said, unless nothing is left of it.
fn asked(text: String, at: Option<String>) -> Vec<Said> {
    match text.is_empty() {
        true => Vec::new(),
        false => vec![Said::You { text, at }],
    }
}

/// An answer, then the tools it ran.
fn answered(text: String, at: Option<String>, runs: usize) -> Vec<Said> {
    let mut said = Vec::new();
    if !text.is_empty() {
        let mark = crate::reply::mark_of(&text);
        said.push(Said::Agent { text, at, mark });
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
        newer: newer.unwrap_or(end), // no line's end in all that was read: go on from there, inside that line
        more: false,
        anew: false,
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
        anew: false,
    }))
}

/// A session file larger than this is not read for its transcript's place.
const MAX_SESSION_BYTES: u64 = 1024 * 1024;

/// Where `session` keeps its transcript, as its own file in the data folder
/// `dir` says, and the shape it is in. None for a session that names none, or
/// whose engine's file is not read. `opens` says how this side opens a plain
/// Linux path of a distro (the app's launcher module, which alone knows).
fn place(
    dir: &Path,
    session: &str,
    opens: impl Fn(&str, Option<&str>) -> Option<PathBuf>,
) -> Option<(PathBuf, Shape)> {
    if !crate::session::is_session_id(session) {
        return None;
    }
    let file = dir.join("fleet").join(format!("{session}.json"));
    let text = crate::bounded::read_text(&file, MAX_SESSION_BYTES).ok()?;
    let file: Value = serde_json::from_str(&text).ok()?;
    let shape = Shape::of(file.get("engine").and_then(Value::as_str))?;
    let path = file.get("transcript_path")?.as_str()?;
    let distro = file.pointer("/host/distro").and_then(Value::as_str);
    Some((opens(path, distro).filter(|_| plain(path))?, shape))
}

/// Whether `path` is a transcript's: absolute, no step up, a `.jsonl` file.
fn plain(path: &str) -> bool {
    path.starts_with('/')
        && path.ends_with(".jsonl")
        && !path.contains(['\\', '\0'])
        && path.split('/').all(|part| part != ".." && part != ".")
}

/// A piece of `session`'s conversation: what is new since `after`, else what
/// came before `before`, else the newest. None when it has no file to read.
pub fn piece(
    dir: &Path,
    session: &str,
    opens: impl Fn(&str, Option<&str>) -> Option<PathBuf>,
    before: Option<u64>,
    after: Option<u64>,
) -> Option<Result<Page, Refused>> {
    let (path, shape) = place(dir, session, opens)?;
    let Some(after) = after else {
        return Some(older(&path, shape, before));
    };
    Some(match newer(&path, shape, after) {
        Ok(Some(page)) => Ok(page),
        Ok(None) => older(&path, shape, None).map(|page| Page { anew: true, ..page }),
        Err(e) => Err(e),
    })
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
    /// A `USER_INPUT` line of Antigravity's.
    fn asked_agy(content: &str) -> String {
        serde_json::json!({"type":"USER_INPUT","source":"USER_EXPLICIT","created_at":"T","content":content}).to_string()
    }
    /// `words` as Antigravity writes them down, with its own `notes` after them.
    fn wrapped(words: &str, notes: &str) -> String {
        format!("<USER_REQUEST>\n{words}\n</USER_REQUEST>\n{notes}")
    }
    const TIME: &str = "<ADDITIONAL_METADATA>\nThe current local time is: 2026-01-02T03:04:05-05:00.\n</ADDITIONAL_METADATA>";
    const MODEL: &str = "<USER_SETTINGS_CHANGE>\nThe user changed setting `Model Selection` from None to A Model.\n</USER_SETTINGS_CHANGE>";
    fn it(text: &str) -> Said {
        Said::Agent {
            text: text.into(),
            at: Some("T".into()),
            mark: crate::reply::mark_of(text),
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
    fn a_paste_is_shown_without_the_lines_put_round_it() {
        let dir = Scratch::new("chat-paste");
        let lines = [
            human("See:\n<pasted_content id=\"0f89\">\n<b>one</b>\ntwo\n</pasted_content id=\"0f89\">\nand say <pasted_content id=\"x\"> inline"),
            human("<pasted_content id=\"0f89\">\n</pasted_content id=\"0f89\">"),
        ];
        let page = older(&file(&dir, &lines), Shape::Claude, None).unwrap();
        let want = "See:\n<b>one</b>\ntwo\nand say <pasted_content id=\"x\"> inline";
        assert_eq!(page.said, [you(want)]);
    }

    #[test]
    fn antigravitys_file_reads_too_and_an_unknown_engine_does_not() {
        let dir = Scratch::new("chat-agy");
        let lines = [
            asked_agy(&wrapped("Look", TIME)),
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

    /// What the view shows of a message Antigravity wrote down as `content`.
    fn view_of(content: &str) -> String {
        match &Shape::Agy.read(asked_agy(content).as_bytes())[..] {
            [Said::You { text, .. }] => text.clone(),
            other => panic!("{content:?} reads as {other:?}"),
        }
    }

    #[test]
    fn antigravitys_tags_and_notes_are_not_the_persons_words() {
        let mentions = "<ADDITIONAL_METADATA>\nThe current local time is: T.\n\n/plan is a [Slash Command]:\n<PLAN>Think first.\n\n<b>Then</b> act.\n</PLAN>\n</ADDITIONAL_METADATA>";
        for notes in [
            TIME.to_owned(),
            format!("{TIME}\n{MODEL}"),
            format!("{MODEL}\n{TIME}"),
            format!("{mentions}\n{MODEL}"),
            format!("<ADDITIONAL_METADATA>\nIt says\n</ADDITIONAL_METADATA> here.\n</ADDITIONAL_METADATA>\n{MODEL}"),
            String::new(),
        ] {
            assert_eq!(view_of(&wrapped("Fix it", &notes)), "Fix it", "{notes}");
        }
        assert_eq!(view_of("<USER_REQUEST>\nFix it\n</USER_REQUEST>"), "Fix it");
    }

    #[test]
    fn words_that_look_like_antigravitys_tags_stay() {
        let notes = format!("{TIME}\n{MODEL}");
        let pasted = wrapped("An older one", &notes);
        for words in [
            "Why does </USER_REQUEST> show?",
            "one\n</USER_REQUEST>\ntwo",
            "one\n</USER_REQUEST>\n<b>two</b>",
            "ends with it\n</USER_REQUEST>",
            "<USER_REQUEST>\nmine\n</USER_REQUEST>",
            "<ADDITIONAL_METADATA>\nmine\n</ADDITIONAL_METADATA>",
            "<config>\n  <a b=\"c\"/>\n\n</config>\nif a < b && c > d {}",
            "<pasted_content>\nmine\n</pasted_content>",
            &pasted,
            &format!("{pasted}\nWhat is this?"),
        ] {
            assert_eq!(view_of(&wrapped(words, &notes)), words);
            // With none of Antigravity's own round it, every message stays whole.
            let bare = format!("See: {words}");
            assert_eq!(view_of(&bare), bare);
        }
        for bare in [
            "<USER_REQUEST> is a tag",
            "<USER_REQUEST>\nnever ends",
            "<USER_REQUEST>\nmine\n</USER_REQUEST> goes on",
            TIME,
        ] {
            assert_eq!(view_of(bare), bare);
        }
    }

    #[test]
    fn what_antigravity_may_add_one_day_is_seen() {
        let new = "<NEW_NOTE>\nA thing nobody knows.\n</NEW_NOTE>";
        let seen = format!("Fix it\n\n{new}");
        for notes in [
            new.to_owned(),
            format!("{TIME}\n{new}"),
            format!("{new}\n{TIME}"),
            format!("{TIME}\n{new}\n{MODEL}"),
        ] {
            assert_eq!(view_of(&wrapped("Fix it", &notes)), seen, "{notes}");
        }
        let cut = "<ADDITIONAL_METADATA>\nno end";
        assert_eq!(view_of(&wrapped("Fix it", cut)), format!("Fix it\n\n{cut}"));
    }

    #[test]
    fn a_message_that_is_only_an_attachment_is_still_a_message() {
        let notes =
            "<ADDITIONAL_METADATA>\nThe user has uploaded 1 image(s):\n</ADDITIONAL_METADATA>";
        let read = |content: &str, media: Value| {
            let line = serde_json::json!({"type":"USER_INPUT","source":"USER_EXPLICIT","created_at":"T","content":content,"media":media});
            Shape::Agy.read(line.to_string().as_bytes())
        };
        let picture = || serde_json::json!([{"mime_type":"image/png","uri":"file:///x.png"}]);
        assert_eq!(
            read(&wrapped("", notes), picture()),
            [you("(attached media)")]
        );
        assert_eq!(
            read(&wrapped("See this", notes), picture()),
            [you("See this")]
        );
        assert!(read(&wrapped("", notes), serde_json::json!([])).is_empty());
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
    fn a_last_line_too_long_to_read_and_with_no_end_yet_says_nothing_twice() {
        use std::io::Write;
        let dir = Scratch::new("chat-unended");
        let path = file(&dir, &[human("a"), agent("b")]);
        let mut open = std::fs::OpenOptions::new()
            .append(true)
            .open(&path)
            .unwrap();
        open.write_all(&vec![b'x'; BUDGET as usize + 7]).unwrap();
        let page = older(&path, Shape::Claude, None).unwrap();
        assert!(page.said.is_empty() && page.older.is_some());
        write!(open, "\n{}\n", human("c")).unwrap();
        let (mut at, mut said) = (page.newer, Vec::new());
        loop {
            let next = newer(&path, Shape::Claude, at).unwrap().unwrap();
            said.extend(next.said);
            at = next.newer;
            if !next.more {
                break;
            }
        }
        assert_eq!(said, [you("c")]);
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
    fn a_sessions_own_file_says_where_its_transcript_is() {
        use crate::scan::tests::A;
        let dir = Scratch::new("chat-place");
        std::fs::create_dir_all(dir.0.join("fleet")).unwrap();
        let path = file(&dir, &[human("a")]);
        // The hook names a path of Linux on every PC; where that opens is the caller's to say.
        let named = "/home/a/.claude/projects/p/t.jsonl";
        let says = |v: Value| {
            let own = dir.0.join("fleet").join(format!("{A}.json"));
            std::fs::write(own, v.to_string()).unwrap();
        };
        let opened = |p: &str, _: Option<&str>| {
            assert_eq!(p, named);
            Some(path.clone())
        };
        let ask = |after| piece(&dir.0, A, opened, None, after);
        assert!(ask(None).is_none(), "no session file");
        says(serde_json::json!({"engine": "claude", "transcript_path": named}));
        assert_eq!(ask(None).unwrap().unwrap().said, [you("a")]);
        let page = ask(Some(9999)).unwrap().unwrap();
        assert!(
            page.anew && page.said == [you("a")],
            "a shorter file begins anew"
        );
        says(serde_json::json!({"engine": "copilot", "transcript_path": named}));
        assert!(ask(None).is_none(), "an engine whose file is not read");
        says(
            serde_json::json!({"engine": "claude", "transcript_path": named, "host": {"distro": "D"}}),
        );
        let refuses = |_: &str, distro: Option<&str>| {
            assert_eq!(distro, Some("D"));
            None
        };
        assert!(
            piece(&dir.0, A, refuses, None, None).is_none(),
            "not to be opened"
        );
        says(serde_json::json!({"engine": "claude"}));
        assert!(ask(None).is_none(), "names none");
        assert!(piece(&dir.0, "../x", opened, None, None).is_none());
    }

    #[test]
    fn only_a_plain_transcript_path_is_read() {
        assert!(plain("/home/a/.claude/projects/x/y.jsonl"));
        for bad in [
            "y.jsonl",
            "/a/../y.jsonl",
            "/a/./y.jsonl",
            "/a/.ssh/key",
            r"/a\..\y.jsonl",
            "",
            "/a\0.jsonl",
        ] {
            assert!(!plain(bad), "{bad:?}");
        }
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
