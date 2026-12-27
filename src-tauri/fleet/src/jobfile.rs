//! The queue file's lines as jobs, for the board (#1174). docs/fleet.md, "The
//! queue file", says how a line is written, and `tests/fixtures/queue.jsonl` has a
//! case a line of what is read from it.
//!
//! Every line of the file comes out: one that is no job as plain text. A field
//! that cannot be read is left out and said in `notes`, never guessed at.

use serde::Serialize;
use std::collections::{HashMap, HashSet};

/// The marks a line may start with.
pub const MARKS: [&str; 6] = ["🔄", "📋", "⏳", "⏸", "✅", "🔴"];
const FIELDS: [&str; 6] = ["agent", "craft", "project", "until", "for", "after"];
/// The crafts a job may name: the board draws a word and a face for each.
const CRAFTS: [&str; 5] = ["plan", "build", "review", "design", "write"];
/// The most characters of a line's bold part: past it the bold was never closed.
const MAX_BOLD: usize = 200;
/// The most characters of a mistake that a note quotes.
const QUOTE: usize = 40;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    Job,
    /// A line that is no job, as it is written.
    Text,
    Comment,
    /// The file's title, or a heading that is no section and no group.
    Heading,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Group {
    pub line: usize,
    pub title: String,
}

/// A `##` heading, its `###` groups, and what it says before its first line.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Section {
    pub line: usize,
    pub title: String,
    pub lane: &'static str,
    pub note: Option<String>,
    pub groups: Vec<Group>,
}

/// A job named after `after:`: its line and title when the file has it once.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct After {
    pub name: String,
    pub line: Option<usize>,
    pub title: Option<String>,
}

/// An issue or a pull request a line names.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Ref {
    pub owner: Option<String>,
    pub repo: String,
    pub number: u64,
    /// "issue" or "pull" as its address says it; None for a bare `repo#7`.
    pub kind: Option<&'static str>,
    /// It stands right after the name, so it is the job's own.
    pub own: bool,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Line {
    pub line: usize,
    pub kind: Kind,
    /// As written, bullet and all; a line that runs on keeps its line breaks.
    pub text: String,
    pub section: Option<String>,
    /// Where the job stands: its section's lane, or its mark's where the two
    /// disagree, which `notes` says. None in no section.
    pub lane: Option<&'static str>,
    pub group: Option<String>,
    pub mark: Option<&'static str>,
    pub name: Option<String>,
    pub title: Option<String>,
    /// What follows the name, its fields and its own links.
    pub detail: Option<String>,
    /// As `project:` says, else the repository of the job's own first link.
    pub project: Option<String>,
    /// None when the line does not say; empty when it says nobody.
    pub agents: Option<Vec<String>>,
    /// One of [`CRAFTS`]; "none" for a word that is no craft, which `notes` says;
    /// None when the line does not say. Both show no word and no face.
    pub craft: Option<&'static str>,
    pub until: Option<String>,
    #[serde(rename = "for")]
    pub waits_for: Option<String>,
    pub after: Vec<After>,
    pub refs: Vec<Ref>,
    pub notes: Vec<String>,
}

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize)]
pub struct Parsed {
    pub sections: Vec<Section>,
    pub lines: Vec<Line>,
}

fn is_ws(c: char) -> bool {
    matches!(c, ' ' | '\t' | '\r' | '\n')
}

fn strip(s: &str) -> &str {
    s.trim_matches(is_ws)
}

fn lead(s: &str) -> &str {
    s.trim_start_matches(is_ws)
}

fn quoted(s: &str) -> String {
    match s.char_indices().nth(QUOTE) {
        Some((i, _)) => format!("{}…", &s[..i]),
        None => s.to_owned(),
    }
}

/// The length of a list item's bullet and the spaces after it, at the margin.
fn bullet(line: &str) -> Option<usize> {
    let digits = line.bytes().take_while(u8::is_ascii_digit).count();
    let sign = if digits == 0 {
        line.starts_with(['-', '*', '+']).then_some(1)?
    } else {
        (digits <= 9 && line[digits..].starts_with(['.', ')'])).then_some(digits + 1)?
    };
    let spaces = line[sign..].bytes().take_while(|b| *b == b' ').count();
    (spaces > 0).then_some(sign + spaces)
}

/// A heading's level and its words.
fn heading(line: &str) -> Option<(usize, &str)> {
    let level = line.bytes().take_while(|b| *b == b'#').count();
    let rest = &line[level..];
    ((1..=6).contains(&level) && (rest.is_empty() || rest.starts_with([' ', '\t'])))
        .then(|| (level, strip(rest)))
}

/// The mark `s` starts with, and what follows it.
fn mark(s: &str) -> Option<(&'static str, &str)> {
    let m = MARKS.into_iter().find(|m| s.starts_with(m))?;
    let rest = &s[m.len()..];
    Some((m, rest.strip_prefix('\u{fe0f}').unwrap_or(rest)))
}

/// Whether a line that is no list item reads as a job written wrong.
fn meant_as_job(line: &str) -> bool {
    let s = lead(line);
    let dashed = s.starts_with(['-', '+']);
    let rest = lead(s.strip_prefix(['-', '+', '*']).unwrap_or(s));
    mark(rest).is_some() || (dashed && rest.starts_with("**"))
}

/// A section's lane by its title, less a count or a remark in brackets after it.
fn lane(title: &str) -> &'static str {
    let bare = title.strip_suffix(')').and_then(|t| t.rsplit_once('('));
    let words = strip(bare.map_or(title, |(t, _)| t));
    match words.to_lowercase().as_str() {
        "running now" | "now" => "running",
        "next" => "next",
        "waiting" => "waiting",
        "later" => "later",
        _ => "other",
    }
}

/// The character and the length of a code fence, and what follows it.
fn fence(row: &str) -> Option<(u8, usize, &str)> {
    let s = row.trim_start_matches(' ');
    let c = *s.as_bytes().first().filter(|c| b"`~".contains(c))?;
    let n = s.bytes().take_while(|b| *b == c).count();
    let rest = &s[n..];
    (row.len() - s.len() <= 3 && n >= 3 && (c == b'~' || !rest.contains('`')))
        .then_some((c, n, rest))
}

/// How many of `rows` the code block that starts at the first one takes; None
/// when nothing closes it.
fn code(rows: &[&str]) -> Option<usize> {
    let (c, n, _) = fence(rows[0])?;
    let shuts =
        |r: &&str| fence(r).is_some_and(|(d, m, rest)| d == c && m >= n && strip(rest).is_empty());
    rows[1..].iter().position(shuts).map(|i| i + 2)
}

/// How many of `rows` the comment that starts at the first one takes; None when
/// nothing closes it before another one starts, so it hides no job between.
fn comment_rows(rows: &[&str]) -> Option<usize> {
    let ends = |(i, r): (usize, &&str)| {
        let r = if i == 0 { &r[2..] } else { *r };
        match (r.find("-->"), r.find("<!--")) {
            (None, None) => None,
            (Some(end), start) if start.is_none_or(|s| end < s) => Some(Some(i + 1)),
            _ => Some(None),
        }
    };
    rows.iter().enumerate().find_map(ends).flatten()
}

/// Whether `row` starts at the left edge, or one space from it.
fn at_edge(row: &str) -> bool {
    row.len() - lead(row).len() < 2 && !row.starts_with('\t')
}

fn blank(line: usize, kind: Kind, text: &str) -> Line {
    Line {
        line,
        kind,
        text: text.to_owned(),
        section: None,
        lane: None,
        group: None,
        mark: None,
        name: None,
        title: None,
        detail: None,
        project: None,
        agents: None,
        craft: None,
        until: None,
        waits_for: None,
        after: Vec::new(),
        refs: Vec::new(),
        notes: Vec::new(),
    }
}

/// What the line before was, for a line that may belong to it.
#[derive(Clone, Copy, PartialEq)]
enum Before {
    Nothing,
    /// A list item: an indented line is its own even after an empty one.
    Item {
        near: bool,
    },
    /// Plain text: the line right below it runs on.
    Text,
    /// The words a section starts with.
    Intro,
}

/// The file's text as its sections and lines.
pub fn parse(text: &str) -> Parsed {
    let mut out = Parsed::default();
    let mut before = Before::Nothing;
    let mut in_section = false;
    let mut group: Option<String> = None;
    let rows: Vec<&str> = text
        .split('\n')
        .map(|r| r.strip_suffix('\r').unwrap_or(r))
        .collect();
    // The shortest fence of each character that nothing below closes.
    let mut open: HashMap<u8, usize> = HashMap::new();
    let mut i = 0;
    while i < rows.len() {
        let (number, row) = (i + 1, rows[i]);
        i += 1;
        if strip(row).is_empty() {
            before = match before {
                Before::Item { .. } => Before::Item { near: false },
                _ => Before::Nothing,
            };
            continue;
        }
        let comment = row.starts_with("<!--");
        let head = heading(row);
        let item = bullet(row).is_some();
        let fenced = fence(row);
        let runs_on = match before {
            Before::Item { near } => {
                !item
                    && !(at_edge(row) && meant_as_job(row))
                    && (row.starts_with([' ', '\t'])
                        || (near && head.is_none() && !comment && fenced.is_none()))
            }
            Before::Text => {
                !item && head.is_none() && !comment && fenced.is_none() && !meant_as_job(row)
            }
            _ => false,
        };
        if runs_on {
            if let Some(last) = out.lines.last_mut() {
                last.text.push('\n');
                last.text.push_str(row);
            }
            continue;
        }
        let section = if in_section {
            out.sections.last_mut()
        } else {
            None
        };
        let mut line = if item {
            before = Before::Item { near: true };
            blank(number, Kind::Job, row)
        } else if let Some((c, n, _)) = fenced {
            let known = open.get(&c).is_some_and(|least| n >= *least);
            let took = if known { None } else { code(&rows[i - 1..]) };
            if let Some(took) = took {
                before = Before::Nothing;
                let from = i - 1;
                i = from + took;
                blank(number, Kind::Text, &rows[from..i].join("\n"))
            } else {
                open.insert(c, n.min(open.get(&c).copied().unwrap_or(n)));
                before = Before::Text;
                let mut l = blank(number, Kind::Text, row);
                l.notes
                    .push("starts a block of code that nothing closes: end it with a line of the same signs".into());
                l
            }
        } else if comment {
            if let Some(took) = comment_rows(&rows[i - 1..]) {
                before = Before::Nothing;
                let from = i - 1;
                i = from + took;
                let whole = rows[from..i].join("\n");
                let kind = if strip(&whole).ends_with("-->") {
                    Kind::Comment
                } else {
                    Kind::Text
                };
                blank(number, kind, &whole)
            } else {
                before = Before::Text;
                let mut l = blank(number, Kind::Text, row);
                l.notes
                    .push("starts a comment that nothing closes: end it with -->".into());
                l
            }
        } else if let Some((level, title)) = head {
            before = Before::Nothing;
            match (level, section) {
                (2, _) => {
                    in_section = true;
                    group = None;
                    out.sections.push(Section {
                        line: number,
                        title: title.to_owned(),
                        lane: lane(title),
                        note: None,
                        groups: Vec::new(),
                    });
                    continue;
                }
                (3, Some(s)) => {
                    group = Some(title.to_owned());
                    s.groups.push(Group {
                        line: number,
                        title: title.to_owned(),
                    });
                    continue;
                }
                (1, _) => {
                    in_section = false;
                    group = None;
                }
                _ => {}
            }
            blank(number, Kind::Heading, row)
        } else {
            let meant = meant_as_job(row);
            let first = section.as_ref().is_some_and(|s| {
                s.groups.is_empty() && out.lines.last().is_none_or(|l| l.line < s.line)
            });
            if let (true, false, Some(s)) = (first, meant, section) {
                before = Before::Intro;
                match &mut s.note {
                    Some(note) => {
                        note.push('\n');
                        note.push_str(row);
                    }
                    none => *none = Some(row.to_owned()),
                }
                continue;
            }
            before = Before::Text;
            let mut l = blank(number, Kind::Text, row);
            if meant {
                l.notes.push(
                    "is not a list line: start it with a dash and a space, at the left edge".into(),
                );
            }
            l
        };
        if let Some(s) = out.sections.last().filter(|_| in_section) {
            line.section = Some(s.title.clone());
            line.lane = Some(s.lane);
            line.group = group.clone();
        }
        out.lines.push(line);
    }
    for line in &mut out.lines {
        if line.kind == Kind::Job {
            read_job(line);
            by_mark(line);
        }
    }
    relate(&mut out.lines);
    out
}

/// Fill in what the list item `line` says of its job; one with no name is text.
fn read_job(line: &mut Line) {
    let text = std::mem::take(&mut line.text);
    let mut rest = lead(&text[bullet(&text).unwrap_or(0)..]);
    if let Some((m, after)) = mark(rest) {
        line.mark = Some(m);
        rest = lead(after);
    }
    let bold = rest.strip_prefix("**").and_then(|r| r.split_once("**"));
    let named = bold.filter(|(b, _)| {
        !strip(b).trim_end_matches(':').is_empty() && b.chars().count() <= MAX_BOLD
    });
    let Some((bold, after)) = named else {
        line.kind = Kind::Text;
        line.notes.push(
            "has no short name in bold: write it as `- 📋 **short-name: Plain title** ...`".into(),
        );
        line.text = text;
        return;
    };
    let bold = strip(strip(bold).trim_end_matches(':'));
    let (name, title) = match bold.split_once(": ") {
        // A note in brackets may hold a colon of its own; a name holds no bracket.
        Some((n, t)) if !strip(n).is_empty() && !n.contains('(') => (strip(n), strip(t)),
        _ => (bold, ""),
    };
    line.name = Some(name.to_owned());
    line.title = (!title.is_empty()).then(|| title.to_owned());
    let mut rest = lead(after);
    rest = lead(rest.strip_prefix(':').unwrap_or(rest));
    let open = rest.strip_prefix('{');
    let unread = match open.map(|o| o.split_once('}')) {
        Some(Some((inside, after))) => {
            read_fields(line, inside);
            rest = after;
            rest
        }
        Some(None) => {
            line.notes.push(
                "opens its fields with { and never closes them: add } after the last one".into(),
            );
            open.unwrap_or_default()
        }
        None => rest,
    };
    if misplaced(unread) {
        line.notes
            .push("has fields that are not read: put the {...} right after the bold name".into());
    }
    let (own, at) = own_refs(rest);
    line.detail = {
        let d = rest[at..].trim_start_matches(|c| is_ws(c) || c == ':');
        (!strip(d).is_empty()).then(|| strip(d).to_owned())
    };
    line.refs = all_refs(&text, own);
    if line.project.is_none() {
        line.project = line.refs.iter().find(|r| r.own).map(|r| r.repo.clone());
    }
    line.text = text;
}

/// A job stands where its mark says, as that tells what it is doing now: note
/// one whose section says another thing. A section that is none of the four, and
/// the marks for broken and for none, say nothing of that.
fn by_mark(line: &mut Line) {
    let (Some(m), Some(at), Some(section)) = (line.mark, line.lane, &line.section) else {
        return;
    };
    let (lanes, says): (&[&'static str], _) = match m {
        "🔄" => (&["running"], "running"),
        "📋" => (&["next", "later"], "to do"),
        "⏳" | "⏸" => (&["waiting"], "waiting"),
        "✅" => (&["done"], "done"),
        _ => return,
    };
    if at == "other" || lanes.contains(&at) {
        return;
    }
    line.notes.push(format!(
        "is under `{}` but its mark {m} says {says}, and the mark counts: move the line or change the mark",
        quoted(section)
    ));
    line.lane = Some(lanes[0]);
}

/// Read `agent: A, B; until: 2027-01-31`: a part is up to a `;` or a `,`, and
/// one with no field name goes on with the field before it.
fn read_fields(line: &mut Line, inside: &str) {
    let mut found: Vec<(&'static str, Vec<&str>)> = Vec::new();
    let mut twice: Vec<&str> = Vec::new();
    let mut going = false; // a field is being read; false after one that is not known
    let mut any = false;
    for part in inside.split([';', ',']).map(strip) {
        if part.is_empty() {
            continue;
        }
        let word = part.bytes().take_while(u8::is_ascii_alphabetic).count();
        let value = lead(&part[word..]).strip_prefix(':');
        match value.filter(|_| word > 0) {
            Some(value) => {
                any = true;
                let key = part[..word].to_ascii_lowercase();
                let Some(key) = FIELDS.into_iter().find(|f| *f == key) else {
                    going = false;
                    line.notes.push(format!(
                        "has `{}:`, which is not a field: use agent, craft, project, until, for or after",
                        quoted(&part[..word])
                    ));
                    continue;
                };
                going = true;
                if found.iter().any(|(k, _)| *k == key) {
                    twice.push(key);
                }
                let value = strip(value);
                found.push((
                    key,
                    if value.is_empty() {
                        vec![]
                    } else {
                        vec![value]
                    },
                ));
            }
            None if going => {
                if let Some((_, values)) = found.last_mut() {
                    values.push(part);
                }
            }
            None if !any => {
                any = true;
                line.notes.push(format!(
                    "has `{}` with no field name: write `agent:`, `craft:`, `project:`, `until:`, `for:` or `after:` before it",
                    quoted(part)
                ));
            }
            None => {}
        }
    }
    for key in FIELDS {
        if twice.contains(&key) {
            line.notes.push(format!("has `{key}:` twice: keep one"));
            continue;
        }
        let Some((_, values)) = found.iter().find(|(k, _)| *k == key) else {
            continue;
        };
        if values.is_empty() {
            line.notes.push(format!(
                "has `{key}:` with nothing after it: say it or take it out"
            ));
            continue;
        }
        let whole = values.join(", ");
        match key {
            "agent" => {
                let nobody = |v: &&str| ["nobody", "none"].contains(&v.to_lowercase().as_str());
                if !values.iter().any(nobody) {
                    line.agents = Some(values.iter().map(|v| (*v).to_owned()).collect());
                } else if values.len() == 1 {
                    line.agents = Some(Vec::new());
                } else {
                    line.notes.push(format!(
                        "has `agent: {}`, nobody and somebody: keep one",
                        quoted(&whole)
                    ));
                }
            }
            "craft" => {
                let word = whole.to_lowercase();
                line.craft = CRAFTS.into_iter().find(|c| *c == word);
                if line.craft.is_none() {
                    line.craft = Some("none");
                    line.notes.push(format!(
                        "has `craft: {}`: use one of plan, build, review, design or write",
                        quoted(&whole)
                    ));
                }
            }
            "project" => {
                if repo_name(&whole) {
                    line.project = Some(whole);
                } else {
                    line.notes.push(format!(
                        "has `project: {}`: write the repository's name alone, as in `project: birdsong`",
                        quoted(&whole)
                    ));
                }
            }
            "until" => {
                if is_day(&whole) {
                    line.until = Some(whole);
                } else {
                    line.notes.push(format!(
                        "has `until: {}`, which is no date: write it as 2027-01-31",
                        quoted(&whole)
                    ));
                }
            }
            "for" => line.waits_for = Some(whole),
            _ => {
                line.after = values
                    .iter()
                    .map(|v| After {
                        name: (*v).to_owned(),
                        line: None,
                        title: None,
                    })
                    .collect();
            }
        }
    }
}

/// Whether `s` is a day of the calendar written 2027-01-31.
fn is_day(s: &str) -> bool {
    let b = s.as_bytes();
    let shape = b.len() == 10
        && b.iter().enumerate().all(|(i, c)| {
            if i == 4 || i == 7 {
                *c == b'-'
            } else {
                c.is_ascii_digit()
            }
        });
    let n = |r: std::ops::Range<usize>| s[r].parse::<i16>().unwrap_or(0);
    shape
        && n(0..4) >= 2000
        && jiff::civil::Date::new(n(0..4), n(5..7) as i8, n(8..10) as i8).is_ok()
}

/// Whether `rest` holds a `{agent: ...}` that is not where fields are read; one
/// written as code is an example.
fn misplaced(rest: &str) -> bool {
    rest.match_indices('{').any(|(at, _)| {
        let inside = lead(&rest[at + 1..]);
        let word = inside.bytes().take_while(u8::is_ascii_alphabetic).count();
        FIELDS.contains(&inside[..word].to_ascii_lowercase().as_str())
            && inside[word..].starts_with(':')
            && !rest[..at].ends_with('`')
    })
}

fn repo_char(c: char) -> bool {
    c.is_ascii_alphanumeric() || "._-".contains(c)
}

/// Whether `s` can be an owner's or a repository's name; `.` and `..` cannot.
fn repo_name(s: &str) -> bool {
    s.len() <= 100 && s.chars().all(repo_char) && s.contains(|c| c != '.')
}

/// The number `s` starts with, when it has at most nine digits and ends there.
fn number(s: &str) -> Option<(u64, usize)> {
    let n = s.bytes().take_while(u8::is_ascii_digit).count();
    let ends = !s[n..].starts_with(|c: char| c.is_alphanumeric() || c == '_');
    ((1..=9).contains(&n) && ends).then(|| (s[..n].parse().unwrap_or(0), n))
}

/// Words before a `#7` that are no repository's name.
const NO_REPO: [&str; 5] = ["pr", "prs", "issue", "issues", "pull"];

/// `birdsong` or `mara/birdsong` as an owner and a repository.
fn slug(s: &str) -> Option<(Option<&str>, &str)> {
    let (owner, repo) = match s.split_once('/') {
        Some((o, r)) => (Some(o), r),
        None => (None, s),
    };
    let whole = |p: &str| repo_name(p) && p.contains(|c: char| c.is_ascii_alphabetic());
    (whole(repo) && owner.is_none_or(whole) && !NO_REPO.contains(&repo.to_lowercase().as_str()))
        .then_some((owner, repo))
}

/// The issue or pull request the GitHub address `url` is of, and its length.
fn github(url: &str) -> Option<(Ref, usize)> {
    let cut = |s: &str, p: &str| {
        let head = s.get(..p.len())?;
        head.eq_ignore_ascii_case(p).then_some(p.len())
    };
    let mut at = cut(url, "https://").or_else(|| cut(url, "http://"))?;
    at += cut(&url[at..], "www.").unwrap_or(0);
    at += cut(&url[at..], "github.com/")?;
    let mut parts = url[at..].splitn(4, '/');
    let (owner, repo, list, rest) = (parts.next()?, parts.next()?, parts.next()?, parts.next()?);
    let kind = match list {
        "issues" => "issue",
        "pull" => "pull",
        _ => return None,
    };
    let (n, digits) = number(rest)?;
    (repo_name(owner) && repo_name(repo)).then(|| {
        let end = at + owner.len() + repo.len() + list.len() + 3 + digits;
        let r = Ref {
            owner: Some(owner.to_owned()),
            repo: repo.to_owned(),
            number: n,
            kind: Some(kind),
            own: false,
        };
        (r, end)
    })
}

/// The refs that stand right after the name, and where what follows them
/// starts: links and `repo#7`, with commas, "and", marks and notes in round
/// brackets between them.
fn own_refs(rest: &str) -> (Vec<Place>, usize) {
    let mut own = Vec::new();
    let (mut at, mut end) = (0, 0);
    loop {
        let s = &rest[at..];
        let Some(c) = s.chars().next() else { break };
        if is_ws(c) || ",+&;".contains(c) {
            at += c.len_utf8();
        } else if let Some((_, after)) = mark(s) {
            at = rest.len() - after.len();
        } else if let Some(word) = ["and ", "then "].into_iter().find(|w| s.starts_with(w)) {
            at += word.len();
        } else if c == '(' {
            let mut deep = 0;
            let close = s.char_indices().find(|(_, c)| {
                deep += match c {
                    '(' => 1,
                    ')' => -1,
                    _ => 0,
                };
                deep == 0
            });
            let Some((close, _)) = close else { break };
            at += close + 1;
        } else if c == '[' {
            let Some(open) = s.find("](") else { break };
            let Some((r, len)) = github(&s[open + 2..]) else {
                break;
            };
            let Some(close) = s[open + 2 + len..].find(')') else {
                break;
            };
            own.push(place(r.owner.as_deref(), &r.repo, r.number));
            at += open + 2 + len + close + 1;
            end = at;
        } else {
            let word: usize = s
                .bytes()
                .take_while(|b| repo_char(*b as char) || *b == b'/')
                .count();
            let hit = s[word..].strip_prefix('#').and_then(number);
            let (Some((n, digits)), Some((owner, repo))) = (hit, slug(&s[..word])) else {
                break;
            };
            own.push(place(owner, repo, n));
            at += word + 1 + digits;
            end = at;
        }
    }
    (own, end)
}

/// An owner, a repository and a number, in lower case.
type Place = (Option<String>, String, u64);

fn place(owner: Option<&str>, repo: &str, number: u64) -> Place {
    (owner.map(str::to_lowercase), repo.to_lowercase(), number)
}

/// Every issue and pull request `text` names, once each, in order; those of
/// `own` are the job's own. A bare `x#7` is the `mara/x#7` of the same line,
/// when it names one owner's alone.
fn all_refs(text: &str, own: Vec<Place>) -> Vec<Ref> {
    let mut found: Vec<(usize, Ref)> = Vec::new();
    for (at, _) in text.match_indices("http") {
        if let Some((r, _)) = github(&text[at..]) {
            found.push((at, r));
        }
    }
    for (at, _) in text.match_indices('#') {
        let Some((n, _)) = number(&text[at + 1..]) else {
            continue;
        };
        let head = &text[..at];
        let from = head
            .bytes()
            .rposition(|b| !(repo_char(b as char) || b == b'/'))
            .map_or(0, |i| i + 1);
        if let Some((owner, repo)) = slug(&head[from..]) {
            let r = Ref {
                owner: owner.map(str::to_owned),
                repo: repo.to_owned(),
                number: n,
                kind: None,
                own: false,
            };
            found.push((from, r));
        }
    }
    found.sort_by_key(|(at, _)| *at);
    // Who has each repository and number; None for two owners.
    let mut owners: HashMap<(String, u64), Option<String>> = HashMap::new();
    for (_, r) in &found {
        if let Some(o) = &r.owner {
            let one = owners
                .entry((r.repo.to_lowercase(), r.number))
                .or_insert_with(|| Some(o.clone()));
            if one.as_ref().is_some_and(|had| !had.eq_ignore_ascii_case(o)) {
                *one = None;
            }
        }
    }
    let owner = |repo: &str, n: u64| owners.get(&(repo.to_lowercase(), n)).cloned().flatten();
    let own: HashSet<Place> = own
        .into_iter()
        .map(|(o, repo, n)| place(o.or_else(|| owner(&repo, n)).as_deref(), &repo, n))
        .collect();
    let mut out: Vec<Ref> = Vec::new();
    let mut known: HashMap<Place, usize> = HashMap::new();
    for (_, mut r) in found {
        r.owner = r.owner.or_else(|| owner(&r.repo, r.number));
        let at = place(r.owner.as_deref(), &r.repo, r.number);
        r.own = own.contains(&at);
        match known.entry(at) {
            std::collections::hash_map::Entry::Occupied(e) => {
                let had = &mut out[*e.get()];
                had.kind = had.kind.or(r.kind);
            }
            std::collections::hash_map::Entry::Vacant(e) => {
                e.insert(out.len());
                out.push(r);
            }
        }
    }
    out
}

/// Join each `after:` to the job it names, and note a name two jobs share.
fn relate(lines: &mut [Line]) {
    let mut named: HashMap<String, Vec<usize>> = HashMap::new();
    for (i, l) in lines.iter().enumerate() {
        if let Some(n) = &l.name {
            named.entry(n.to_lowercase()).or_default().push(i);
        }
    }
    for i in 0..lines.len() {
        let Some(name) = &lines[i].name else { continue };
        let first = named[&name.to_lowercase()][0];
        let mut notes = Vec::new();
        if first != i {
            notes.push(format!(
                "has the name of line {}: give each job its own",
                lines[first].line
            ));
        }
        let after: Vec<After> = lines[i]
            .after
            .iter()
            .map(|a| {
                let said = quoted(&a.name);
                let mut a = a.clone();
                match named.get(&a.name.to_lowercase()).map(Vec::as_slice) {
                    Some([one]) if *one == i => {
                        notes.push(format!("has `after: {said}`, which is this job: take it out"));
                    }
                    Some([one]) => {
                        a.line = Some(lines[*one].line);
                        a.title = lines[*one].title.clone();
                    }
                    Some(_) => notes.push(format!(
                        "has `after: {said}`, a name that more than one job has: give each its own"
                    )),
                    None => notes.push(format!(
                        "has `after: {said}`, which no job is called: take it out if that job is done, or correct the name"
                    )),
                }
                a
            })
            .collect();
        lines[i].after = after;
        lines[i].notes.extend(notes);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    /// A case a line. A line of the file that a case names has what the case says
    /// of it, and nothing in the [`OPTIONAL`] fields it leaves out.
    const CASES: &str = include_str!("../tests/fixtures/queue.jsonl");
    const OPTIONAL: [&str; 7] = ["title", "agents", "craft", "until", "for", "after", "notes"];

    fn cases() -> impl Iterator<Item = Value> {
        CASES.lines().map(|c| serde_json::from_str(c).unwrap())
    }

    #[test]
    fn every_case_of_the_table_reads_as_it_says() {
        let mut wrong = Vec::new();
        for case in cases() {
            let why = &case["why"];
            let mut text = case["text"].as_str().unwrap().to_owned();
            if let Some(more) = case["repeat"].as_array() {
                text += &more[0]
                    .as_str()
                    .unwrap()
                    .repeat(more[1].as_u64().unwrap() as usize);
            }
            let got = serde_json::to_value(parse(&text)).unwrap();
            if let Some(sections) = case.get("sections") {
                assert_eq!(&got["sections"], sections, "{why}: sections");
            }
            let (lines, want) = (
                got["lines"].as_array().unwrap(),
                case["lines"].as_array().unwrap(),
            );
            assert_eq!(lines.len(), want.len(), "{why}: {lines:?}");
            for (line, want) in lines.iter().zip(want) {
                let mut line = line.clone();
                for a in line["after"].as_array_mut().unwrap() {
                    *a = a["name"].take();
                }
                let mut says = |key: &str, ok: bool| {
                    if !ok {
                        wrong.push(format!(
                            "{why}, line {}: {key} is {}",
                            line["line"], line[key]
                        ));
                    }
                };
                for (key, v) in want.as_object().unwrap() {
                    says(key, line[key] == *v);
                }
                for key in OPTIONAL.into_iter().filter(|k| want.get(k).is_none()) {
                    // No agents is another thing than none said.
                    let none = key != "agents" && line[key] == serde_json::json!([]);
                    says(key, line[key].is_null() || none);
                }
            }
        }
        assert!(wrong.is_empty(), "{}", wrong.join("\n"));
    }

    /// Every word of the file is in what comes out, once: nothing is dropped.
    #[test]
    fn nothing_of_the_file_is_lost() {
        for case in cases() {
            let text = case["text"].as_str().unwrap();
            let p = parse(text);
            let mut out: Vec<(usize, String)> = Vec::new();
            for s in &p.sections {
                out.push((s.line, s.title.clone()));
                out.extend(s.groups.iter().map(|g| (g.line, g.title.clone())));
                out.extend(s.note.iter().map(|n| (s.line, n.clone())));
            }
            out.extend(p.lines.iter().map(|l| (l.line, l.text.clone())));
            out.sort_by_key(|(line, _)| *line);
            let words = |s: &str| -> Vec<String> {
                s.split([' ', '\t', '\r', '\n'])
                    .filter(|w| !matches!(*w, "" | "##" | "###"))
                    .map(str::to_owned)
                    .collect()
            };
            let all: Vec<String> = out.iter().flat_map(|(_, t)| words(t)).collect();
            assert_eq!(all, words(text), "{}", case["why"]);
        }
    }

    fn job(text: &str) -> Line {
        let mut p = parse(text);
        assert_eq!((p.lines.len(), p.lines[0].kind), (1, Kind::Job), "{text}");
        p.lines.remove(0)
    }

    fn refs(l: &Line) -> Vec<String> {
        let of = |r: &Ref| {
            format!(
                "{}{}#{} {}{}",
                r.owner.as_ref().map_or(String::new(), |o| format!("{o}/")),
                r.repo,
                r.number,
                r.kind.unwrap_or("?"),
                if r.own { " own" } else { "" },
            )
        };
        l.refs.iter().map(of).collect()
    }

    #[test]
    fn the_links_right_after_the_name_are_the_jobs_own() {
        for (text, want, project, detail) in [
            (
                "- 📋 **a** [x#1](https://github.com/o/x/issues/1): see [PR](https://github.com/o/y/pull/2)",
                &["o/x#1 issue own", "o/y#2 pull"][..],
                Some("x"),
                Some("see [PR](https://github.com/o/y/pull/2)"),
            ),
            (
                "- 🔄 **a** (a helper (2)) [x#1](https://github.com/o/x/issues/1), [#3](http://www.GitHub.com/o/x/pull/3) + y#4 and [z](https://github.com/o/z/pull/5) go",
                &["o/x#1 issue own", "o/x#3 pull own", "y#4 ? own", "o/z#5 pull own"],
                Some("x"),
                Some("go"),
            ),
            (
                "- 🔄 **a** ✅ [x#1](https://github.com/o/x/pull/1) merged; 📋 left: x#1, x#2",
                &["o/x#1 pull own", "x#2 ?"],
                Some("x"),
                Some("merged; 📋 left: x#1, x#2"),
            ),
            ("- 📋 **a** ✅ o/x#1 done", &["o/x#1 ? own"], Some("x"), Some("done")),
            ("- 📋 **a** x#1: not y#1", &["x#1 ? own", "y#1 ?"], Some("x"), Some("not y#1")),
            (
                "- 📋 **a** me/x#7: port of lab/x#7, not x#7",
                &["me/x#7 ? own", "lab/x#7 ?", "x#7 ?"],
                Some("x"),
                Some("port of lab/x#7, not x#7"),
            ),
            (
                "- 📋 **a** x#7: see https://github.com/Me/x/issues/7",
                &["Me/x#7 issue own"],
                Some("x"),
                Some("see https://github.com/Me/x/issues/7"),
            ),
            (
                "- 📋 **a** x#7 [it](https://github.com/Me/x/issues/7) me/X#7",
                &["Me/x#7 issue own"],
                Some("x"),
                None,
            ),
            ("- 📋 **a**: one x#1", &["x#1 ?"], None, Some("one x#1")),
            ("- 📋 **a** {project: birdsong} x#1", &["x#1 ? own"], Some("birdsong"), None),
            // No refs: not GitHub's, no number, too long, half a word, no repository's name.
            (
                "- 📋 **a** [x](https://example.com/o/x/issues/1) https://github.com/o/x/issues/x PR#5 issue#6 #7 x#1234567890 x#1a https://github.com/o/x/issues/1a a/b/c#1 https://github.com.evil.net/o/x/pull/9 1.2#3 https://github.com/../x/issues/1 https://github.com/o/./issues/1",
                &[],
                None,
                Some("[x](https://example.com/o/x/issues/1) https://github.com/o/x/issues/x PR#5 issue#6 #7 x#1234567890 x#1a https://github.com/o/x/issues/1a a/b/c#1 https://github.com.evil.net/o/x/pull/9 1.2#3 https://github.com/../x/issues/1 https://github.com/o/./issues/1"),
            ),
            ("- 📋 **a** (never closed x#1", &["x#1 ?"], None, Some("(never closed x#1")),
            (
                "- 📋 **a** [x](https://github.com/o/x/pull/1#discussion_r2) t",
                &["o/x#1 pull own"],
                Some("x"),
                Some("t"),
            ),
        ] {
            let l = job(text);
            assert_eq!(refs(&l), want, "{text}");
            assert_eq!(l.project.as_deref(), project, "{text}");
            assert_eq!(l.detail.as_deref(), detail, "{text}");
        }
    }

    #[test]
    fn after_names_the_line_and_title_of_the_job_it_waits_on() {
        let p = parse("- 📋 **a: One** {after: B}\n- 📋 **b: Two**\n");
        let want = After {
            name: "B".into(),
            line: Some(2),
            title: Some("Two".into()),
        };
        assert_eq!(p.lines[0].after, [want]);
    }

    /// The largest file the reader takes, in the shapes that could cost the
    /// most, is read in time that grows with its size.
    #[test]
    fn a_file_at_the_cap_is_read_without_delay() {
        let cap = crate::queue::MAX_BYTES as usize;
        for shape in [
            "<!--\n",
            "- 📋 **a\n",
            "- 📋 **a** {",
            "[",
            "(",
            "#1",
            "a#1 ",
            "http",
            "- 📋 **a** (\n",
            "https://github.com/o/x/pull/1",
            "- 📋 **a** {after: a}\n",
            "{agent:",
            "✅",
            "```a\n",
            "~~~\n```a\n",
            "\n",
            "a/",
            "-",
        ] {
            for head in ["", "- 📋 **x** "] {
                let text = format!("{head}{}", shape.repeat((cap - head.len()) / shape.len()));
                let started = std::time::Instant::now();
                parse(&text);
                let took = started.elapsed();
                assert!(
                    took < std::time::Duration::from_secs(4),
                    "{shape:?}: {took:?}"
                );
            }
        }
    }
}
