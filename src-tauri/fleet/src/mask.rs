//! Which values a log line hides: those under a name that looks secret, and
//! those after such a name inside a text that holds JSON, and tokens of a
//! published form in any text. The rules and word
//! lists are techne's shared log schema (`x-masked` in tests/fixtures/log/
//! log_schema.json), which every writer follows in its own language; the
//! tests hold the lists here to that file. Where a text is not certain, more
//! is hidden, never less.

use std::borrow::Cow;

/// What stands in a hidden value's place.
pub const MASK: &str = "[masked]";

/// How many bytes `t` starts with that `is` holds for.
fn run(t: &[u8], is: impl Fn(u8) -> bool) -> usize {
    t.iter().take_while(|&&b| is(b)).count()
}

fn in_token(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'%' | b'-')
}

/// The length of a published token's prefix at the start of `t`: Anthropic's,
/// GitHub's, Slack's, or that of an AWS access key id.
fn token_start(t: &[u8]) -> Option<usize> {
    match t {
        [b's', b'k', b'-', b'a', b'n', b't', b'-', ..] => Some(7),
        [b'g', b'h', b'p' | b'o' | b'u' | b's' | b'r', b'_', ..] => Some(4),
        [b'x', b'o', b'x', b'a'..=b'z', b'.' | b'-', ..]
        | [b'x', b'a', b'p', b'p', b'.' | b'-', ..]
        | [b'x', b'w', b'f', b'p', b'.' | b'-', ..] => Some(5),
        [b'A', b'K' | b'S', b'I', b'A', ..] => Some(4),
        _ => t.starts_with(b"github_pat_").then_some(11),
    }
}

/// The length of the token at the start of `t`, by the shared schema's
/// `x-tokens`. GitHub's have 16 letters and
/// digits in a row, or an app's id and a JWT, so `highs_and_lows` is none.
fn token(t: &[u8]) -> Option<usize> {
    let start = token_start(t)?;
    let rest = &t[start..];
    let len = match t[0] {
        b's' => run(rest, |b| in_token(b) && !matches!(b, b'.' | b'%')),
        b'A' => {
            // No more than it takes: a long run of capitals would be read again from each key in it.
            let key = &rest[..rest.len().min(16)];
            return (run(key, |b| b.is_ascii_digit() || b.is_ascii_uppercase()) == 16)
                .then_some(20);
        }
        b'x' => run(rest, in_token),
        _ => {
            let word = run(rest, |b| b.is_ascii_alphanumeric());
            if word < 16 && (word == 0 || !rest[word..].starts_with(b"_eyJ")) {
                return None;
            }
            return Some(start + run(rest, |b| in_token(b) && b != b'%'));
        }
    };
    (len >= 16).then_some(start + len)
}

/// `t` with each token of a published form masked.
pub fn tokens(t: &str) -> Cow<'_, str> {
    let bytes = t.as_bytes();
    let (mut out, mut done, mut at) = (String::new(), 0, 0);
    while at < bytes.len() {
        // A token is ASCII, so both of its ends stand between characters.
        if let Some(len) = token(&bytes[at..]) {
            out.push_str(&t[done..at]);
            out.push_str(MASK);
            at += len;
            done = at;
        } else {
            at += 1;
        }
    }
    if done == 0 {
        return Cow::Borrowed(t);
    }
    out.push_str(&t[done..]);
    Cow::Owned(out)
}

/// `head`, the start of a text that was cut there, less a token that the cut
/// goes through: what is left of one can be too short to be told by its form.
pub fn cut_token(head: &str) -> Cow<'_, str> {
    let bytes = head.as_bytes();
    let last = bytes.iter().rev().take_while(|&&b| in_token(b)).count();
    (bytes.len() - last..bytes.len())
        .find(|&at| token_start(&bytes[at..]).is_some())
        .map_or(Cow::Borrowed(head), |at| {
            Cow::Owned(format!("{}{MASK}", &head[..at]))
        })
}

const WORDS: [&str; 21] = [
    "accesskey",
    "apikey",
    "authorization",
    "bearer",
    "cookie",
    "cred",
    "credential",
    "credentials",
    "creds",
    "dsn",
    "jwt",
    "otp",
    "passcode",
    "passphrase",
    "passwd",
    "password",
    "privatekey",
    "pwd",
    "secret",
    "secretkey",
    "token",
];
const PLURALS: [&str; 6] = [
    "apikeys",
    "cookies",
    "passphrases",
    "passwords",
    "secrets",
    "tokens",
];
const ENDINGS: [&str; 6] = [
    "apikey",
    "passphrase",
    "passwd",
    "password",
    "secret",
    "token",
];
const PAIRS: [(&str, &str); 24] = [
    ("access", "key"),
    ("account", "key"),
    ("admin", "pass"),
    ("api", "key"),
    ("auth", "header"),
    ("auth", "key"),
    ("connection", "string"),
    ("database", "url"),
    ("db", "pass"),
    ("encryption", "key"),
    ("ftp", "pass"),
    ("login", "pass"),
    ("mail", "pass"),
    ("master", "key"),
    ("private", "key"),
    ("proxy", "pass"),
    ("root", "pass"),
    ("secret", "key"),
    ("session", "key"),
    ("shared", "key"),
    ("signing", "key"),
    ("smtp", "pass"),
    ("ssh", "key"),
    ("user", "pass"),
];
/// After the secret's word, one of these describes the secret instead of
/// holding it: `token_count`.
const DESCRIBING: [&str; 51] = [
    "accuracy", "age", "budget", "char", "chars", "cost", "count", "counts", "dir", "env",
    "exists", "expires", "expiry", "field", "file", "files", "hint", "id", "ids", "index", "kind",
    "label", "len", "length", "limit", "loss", "missing", "name", "names", "offset", "ok", "path",
    "paths", "per", "position", "prefix", "present", "rate", "scope", "scopes", "set", "size",
    "source", "status", "total", "ttl", "type", "types", "usage", "valid", "var",
];

/// What a field of some name would hold.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Secret {
    /// Nothing to hide.
    No,
    /// A secret.
    One,
    /// Secrets, or a count of them (`tokens: 512`).
    Many,
}

/// The next word of `name` at or after byte `i`: ASCII letters split where the
/// case changes (`XMLToken` is `XML`, `Token`), or a run of digits.
fn word_at(name: &[u8], mut i: usize) -> Option<(usize, usize)> {
    let run =
        |from: usize, is: fn(&u8) -> bool| from + name[from..].iter().take_while(|b| is(b)).count();
    while !name.get(i)?.is_ascii_alphanumeric() {
        i += 1;
    }
    if name[i].is_ascii_digit() {
        return Some((i, run(i, u8::is_ascii_digit)));
    }
    let upper = run(i, u8::is_ascii_uppercase);
    if !name.get(upper).is_some_and(u8::is_ascii_lowercase) {
        return Some((i, upper));
    }
    if upper - i > 1 {
        return Some((i, upper - 1));
    }
    Some((i, run(upper, u8::is_ascii_lowercase)))
}

fn among(list: &[&str], word: &str) -> bool {
    list.iter().any(|w| w.eq_ignore_ascii_case(word))
}

fn ends_secret(word: &str) -> bool {
    ENDINGS.iter().any(|e| {
        word.len()
            .checked_sub(e.len())
            .is_some_and(|at| word[at..].eq_ignore_ascii_case(e))
    })
}

fn paired(before: &str, word: &str) -> bool {
    PAIRS
        .iter()
        .any(|(a, b)| b.eq_ignore_ascii_case(word) && a.eq_ignore_ascii_case(before))
}

/// Whether a field called `name` would hold a secret.
pub fn secret_name(name: &str) -> Secret {
    let bytes = name.as_bytes();
    let (mut one, mut many, mut described) = (false, false, false);
    let (mut before, mut i) = ("", 0);
    while let Some((from, to)) = word_at(bytes, i) {
        let word = &name[from..to];
        let single = word.strip_suffix(['s', 'S']);
        if among(&WORDS, word) || ends_secret(word) || paired(before, word) {
            (one, described) = (true, false);
        } else if single
            .is_some_and(|w| among(&PLURALS, word) || ends_secret(w) || paired(before, w))
        {
            (many, described) = (true, false);
        } else if (one || many) && among(&DESCRIBING, word) {
            described = true;
        }
        (before, i) = (word, to);
    }
    match (one, many) {
        _ if described => Secret::No,
        (true, _) => Secret::One,
        (_, true) => Secret::Many,
        _ => Secret::No,
    }
}

// --- inside a text ---------------------------------------------------------
//
// A text is searched as the shared Python writer's patterns search it
// (applog.py, `_NAME_IN_TEXT` and those after it). Positions are byte offsets
// that always stand on a character's first byte.

fn space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// A character of a name standing in a text without quotes.
fn name_char(c: char) -> bool {
    c.is_alphanumeric() || matches!(c, '_' | '.' | '-')
}

fn quote(b: Option<u8>) -> bool {
    matches!(b, Some(b'"' | b'\''))
}

fn byte(t: &str, i: usize) -> Option<u8> {
    t.as_bytes().get(i).copied()
}

/// Where the run of characters that are `is` ends, from `i`.
fn past(t: &str, i: usize, is: impl Fn(char) -> bool) -> usize {
    t[i..]
        .char_indices()
        .find(|(_, c)| !is(*c))
        .map_or(t.len(), |(n, _)| i + n)
}

fn backslashes(t: &str, i: usize) -> usize {
    past(t, i, |c| c == '\\') - i
}

/// Past the spaces and line ends from `i`, the latter also as a backslash and a
/// letter, as a string inside a string holds them.
fn gap(t: &str, i: usize) -> usize {
    let mut i = past(t, i, space);
    for _ in 0..8 {
        let n = backslashes(t, i);
        if n == 0 || !matches!(byte(t, i + n), Some(b'n' | b'r' | b't')) {
            break;
        }
        i = past(t, i + n + 1, space);
    }
    i
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Mark {
    Equals,
    Colon,
    Comma,
}

/// A name in a text and what stands between it and its value.
struct Found<'a> {
    start: usize,
    /// Past the `=`, `:` or `,`.
    after: usize,
    /// Where the value starts, past the gap that follows.
    end: usize,
    name: &'a str,
    /// Without quotes: `password=x`.
    bare: bool,
    mark: Mark,
}

fn mark_at(t: &str, i: usize) -> Option<Mark> {
    match byte(t, i) {
        Some(b'=') => Some(Mark::Equals),
        Some(b':') => Some(Mark::Colon),
        _ => None,
    }
}

/// The first name at or after `from`: `name=`, `"name":`, or the first of a
/// list, `["name",`. `from` stands past a separator or where a value ended, so
/// a name may start right there; `scrubbed` steps over an escaped line end's letter.
fn next_name(t: &str, from: usize) -> Option<Found<'_>> {
    let mut i = from;
    while let Some(c) = t[i..].chars().next() {
        let next = i + c.len_utf8();
        if name_char(c) {
            let to = past(t, i, name_char);
            if i == from || !t[..i].chars().next_back().is_some_and(name_char) {
                let n = backslashes(t, to);
                let quoted = quote(byte(t, to + n));
                let at = gap(t, if quoted { to + n + 1 } else { to });
                if let Some(mark) = mark_at(t, at) {
                    return Some(Found {
                        start: i,
                        after: at + 1,
                        end: gap(t, at + 1),
                        name: &t[i..to],
                        bare: !quoted,
                        mark,
                    });
                }
            }
            i = to;
            continue;
        }
        let in_quotes = |from: usize| past(t, from, |c| name_char(c) || c == ' ');
        if c == '"' || c == '\'' {
            let to = in_quotes(next);
            let close = to + backslashes(t, to);
            if to > next && byte(t, close) == Some(c as u8) {
                let at = gap(t, close + 1);
                if let Some(mark) = mark_at(t, at) {
                    return Some(Found {
                        start: i,
                        after: at + 1,
                        end: gap(t, at + 1),
                        name: &t[next..to],
                        bare: false,
                        mark,
                    });
                }
            }
        } else if c == '[' || c == '(' {
            let mut open = gap(t, next);
            if matches!(byte(t, open), Some(b'b' | b'B' | b'u' | b'U')) {
                open += 1;
            }
            let from = open + backslashes(t, open) + 1;
            if quote(byte(t, from - 1)) {
                let to = in_quotes(from);
                let closing = &t[open..from];
                if to > from && t[to..].starts_with(closing) {
                    let at = gap(t, to + closing.len());
                    if byte(t, at) == Some(b',') {
                        return Some(Found {
                            start: i,
                            after: at + 1,
                            end: gap(t, at + 1),
                            name: &t[from..to],
                            bare: false,
                            mark: Mark::Comma,
                        });
                    }
                }
            }
        }
        i = next;
    }
    None
}

/// Whether a value surely ends at `i`: a separator, a line's or the text's end,
/// or the next `name=value`.
fn ends(t: &str, i: usize) -> bool {
    let at = past(t, i, |c| c == ' ' || c == '\t');
    let Some(c) = byte(t, at) else {
        return true;
    };
    if matches!(c, b',' | b')' | b']' | b'}' | b'>' | b'\r' | b'\n') {
        return true;
    }
    if c == b'\\' {
        let n = backslashes(t, at);
        return matches!(byte(t, at + n), Some(b'n' | b'r'));
    }
    let to = past(t, at, name_char);
    at > i
        && to > at
        && byte(t, to) == Some(b'=')
        && t[to + 1..]
            .chars()
            .next()
            .is_some_and(|c| !space(c) && !matches!(c, '=' | ',' | ')' | ']' | '}' | '>'))
}

/// Whether the value at `i` hides nothing: an unset one, and under a plural a
/// count.
fn shown(t: &str, i: usize, kind: Secret) -> bool {
    let rest = &t[i..];
    for word in ["None", "null", "True", "true", "False", "false"] {
        if rest.starts_with(word) {
            return ends(t, i + word.len());
        }
    }
    let n = backslashes(t, i);
    if quote(byte(t, i + n)) {
        let q = &t[i..=i + n];
        return t[i + q.len()..].starts_with(q) && ends(t, i + 2 * q.len());
    }
    if kind != Secret::Many {
        return false;
    }
    let digits = |from: usize| past(t, from, |c| c.is_ascii_digit());
    let from = i + usize::from(rest.starts_with('-'));
    let mut to = digits(from);
    if to == from {
        return false;
    }
    if byte(t, to) == Some(b'.') && digits(to + 1) > to + 1 {
        to = digits(to + 1);
    }
    ends(t, to)
}

/// Where the quoted value at `i` ends, None when there is none. It counts as
/// ended only when a separator follows; otherwise the quote may belong to the
/// secret, and all that follows is taken.
fn quoted_end(t: &str, i: usize) -> Option<usize> {
    let mut at = i;
    while at < i + 2 && matches!(byte(t, at), Some(b'b' | b'B' | b'u' | b'U' | b'r' | b'R')) {
        at += 1;
    }
    let n = backslashes(t, at);
    let open = byte(t, at + n);
    if !quote(open) {
        return None;
    }
    if n > 0 {
        return Some(t.len());
    }
    at += 1;
    loop {
        at = past(t, at, |c| {
            c != '\\' && Some(c as u32) != open.map(u32::from)
        });
        if byte(t, at) != Some(b'\\') {
            // The closing quote, or the text's end.
            let closed = at < t.len() && ends(t, at + 1);
            return Some(if closed { at + 1 } else { t.len() });
        }
        let n = backslashes(t, at);
        match t[at + n..].chars().next() {
            Some(c) if n == 1 => at += 1 + c.len_utf8(),
            Some('"' | '\'') | None => return Some(t.len()),
            Some(_) => at += n,
        }
    }
}

/// Where a value without quotes ends. One that opens a bracket takes the rest of the text,
/// since where it closes is not certain; after `=` or a comma, so does one that meets an
/// escaped line end.
fn bare_end(t: &str, i: usize, mark: Mark) -> usize {
    let stops = |at: usize, c: char| match (c, mark) {
        ('(' | '[' | '{' | '\n', _) => true,
        (')' | ']' | '}', Mark::Equals | Mark::Comma) => true,
        ('\\', Mark::Equals | Mark::Comma) => matches!(byte(t, at + 1), Some(b'n' | b'r')),
        (',', Mark::Comma) => true,
        (',', Mark::Equals) => {
            let from = past(t, at + 1, space);
            let to = past(t, from, name_char);
            to > from && byte(t, past(t, to, space)) == Some(b'=')
        }
        _ => false,
    };
    let at = t[i..]
        .char_indices()
        .find(|(n, c)| stops(i + n, *c))
        .map_or(t.len(), |(n, _)| i + n);
    match byte(t, at) {
        Some(b'(' | b'[' | b'{' | b'\\') => t.len(),
        _ => at,
    }
}

/// Where the JSON string that `i` stands in ends.
fn string_end(t: &str, mut i: usize) -> usize {
    loop {
        i = past(t, i, |c| c != '"' && c != '\\');
        if byte(t, i) != Some(b'\\') {
            return i;
        }
        match t[i + 1..].chars().next() {
            Some(c) => i += 1 + c.len_utf8(),
            None => return i,
        }
    }
}

/// Whether `t` is JSON; None when only some parsers take it: with `NaN`, half a
/// surrogate pair or nested past what serde_json follows.
fn is_json(t: &str) -> Option<bool> {
    if serde_json::from_str::<serde::de::IgnoredAny>(t).is_ok() {
        return Some(true);
    }
    let deep = t.bytes().filter(|b| matches!(b, b'[' | b'{')).count() > 100;
    let odd = ["NaN", "Infinity", "\\ud", "\\uD"];
    (!deep && !odd.iter().any(|o| t.contains(o))).then_some(false)
}

/// Whether a name after `before` is the first of a string, a line or an object.
fn starts(before: &str) -> bool {
    let before = before.trim_end_matches([' ', '\t']);
    before.ends_with(['"', '\'', '{', '\r', '\n', '\\'])
        || ["\\n", "\\r", "\\t"].iter().any(|e| before.ends_with(e))
}

/// `t` with what follows a secret-looking name masked. In a JSON `body` a name
/// without quotes is part of a string: before a colon it may be prose, and its
/// value ends with that string.
pub fn scrubbed(t: &str, body: bool) -> String {
    let mut out = String::with_capacity(t.len());
    let (mut done, mut at, mut whole) = (0, 0, None);
    while let Some(found) = next_name(t, at) {
        // After a plain name go on from its separator: the gap may hold the line end that the
        // next name is read by, or its first letter (`login:\\token=`).
        at = found.after;
        let start = found.end;
        let mut kind = secret_name(found.name);
        if kind == Secret::No
            && t[found.start..].starts_with(['n', 'r', 't'])
            && t[..found.start].ends_with('\\')
        {
            kind = secret_name(&found.name[1..]); // its first letter ends an escaped line end
        }
        if kind == Secret::No || shown(t, start, kind) {
            continue;
        }
        let mut json = || *whole.get_or_insert_with(|| is_json(t));
        let inside = body && found.bare;
        if inside && found.mark == Mark::Colon && !starts(&t[..found.start]) {
            continue;
        }
        let end = match if inside { json() } else { Some(false) } {
            Some(true) => {
                let string = string_end(t, start);
                if shown(&t[..string], start, kind) {
                    continue;
                }
                string
            }
            None => t.len(),
            Some(false) => quoted_end(t, start).unwrap_or_else(|| {
                let to = bare_end(t, start, found.mark);
                let closes = matches!(byte(t, to), Some(b')' | b']' | b'}'));
                // Cut short: the bracket may be the secret's own.
                if body && found.mark == Mark::Equals && closes && json() != Some(true) {
                    t.len()
                } else {
                    to
                }
            }),
        };
        if t[start..end].chars().all(space) {
            continue;
        }
        out.push_str(&t[done..start]);
        out.push_str(MASK);
        (done, at) = (end, end);
    }
    out.push_str(&t[done..]);
    out
}

/// Whether `t` starts as a JSON body does, and a tag (`[ERROR]`), a template
/// (`{name}`) or a path does not.
pub fn json_like(t: &str) -> bool {
    // The first byte alone settles almost every text.
    if !matches!(
        byte(t, 0),
        Some(b'{' | b'[' | b' ' | b'\t' | b'\r' | b'\n' | 0xEF)
    ) {
        return false;
    }
    let t = t.strip_prefix('\u{feff}').unwrap_or(t);
    let t = t.trim_start_matches([' ', '\t', '\r', '\n']);
    if !t.starts_with(['{', '[']) {
        return false;
    }
    let at = gap(t, 1);
    let prefixed = matches!(byte(t, at), Some(b'b' | b'B' | b'u' | b'U'));
    let from = at + usize::from(prefixed);
    if quote(byte(t, from + backslashes(t, from))) {
        return true;
    }
    let rest = &t[at..];
    let word = |w: &&str| {
        rest.strip_prefix(*w)
            .is_some_and(|after| !after.starts_with(|c: char| c.is_alphanumeric() || c == '_'))
    };
    rest.starts_with(['{', '[', '(', ']', '}'])
        || rest
            .strip_prefix('-')
            .unwrap_or(rest)
            .starts_with(|c: char| c.is_ascii_digit())
        || ["null", "true", "false", "None", "True", "False"]
            .iter()
            .any(word)
}

#[cfg(test)]
mod tests {
    use super::*;

    const SCHEMA: &str = include_str!("../tests/fixtures/log/log_schema.json");

    /// A list of the shared schema's masking rules, sorted.
    fn listed(name: &str) -> Vec<String> {
        let schema: serde_json::Value = serde_json::from_str(SCHEMA).unwrap();
        let mut words: Vec<String> =
            serde_json::from_value(schema["x-masked"][name].clone()).unwrap();
        words.sort();
        words
    }

    /// Every kind at its real length, in two pieces, so that no scanner reads
    /// a token in this file.
    const TOKENS: [(&str, &str); 13] = [
        ("sk-ant-", "api03-EXAMPLE_EXAMPLE_EXAMPLE_EXAMPLE-EXAMPLEAA"),
        ("ghp_", "EXAMPLE1EXAMPLE1EXAMPLE1EXAMPLE1abcd"),
        ("ghr_", "EXAMPLE1EXAMPLE1EXAMPLE1EXAMPLE1abcd"),
        (
            "ghs_",
            concat!(
                "12345_eyJEXAMPLE1",
                ".eyJEXAMPLE2EXAMPLE3.EXAMPLE_4-EXAMPLE5"
            ),
        ),
        (
            "github_pat_",
            "EXAMPLE1EXAMPLE1EXAMPL_EXAMPLE2EXAMPLE2EXAMPLE2EXAMPLE2EXAMPLE2EXAMPLE2EXAMPLE2abc",
        ),
        ("xoxb-", "111-222-EXAMPLE1EXAMPLE1EXAMPLE1"),
        ("xoxp-", "111-222-333-EXAMPLE1EXAMPLE1EXAMPLE1EXAMPLE1"),
        ("xoxe.xoxp-", "1-EXAMPLE1EXAMPLE1EXAMPLE1EXAMPLE1EXAMPLE1"),
        ("xoxd-", "EXAMPLE1%2BEXAMPLE2EXAMPLE2EXAMPLE2%3D"),
        ("xapp-", "1-A111-222-EXAMPLE1EXAMPLE1EXAMPLE1EXAMPLE1"),
        ("xwfp-", "111-222-EXAMPLE1EXAMPLE1EXAMPLE1EXAMPLE1"),
        ("AKIA", "IOSFODNN7EXAMPLE"),
        ("ASIA", "IOSFODNN7EXAMPLE"),
    ];

    #[test]
    fn a_token_is_masked_whole_and_none_of_it_is_left_at_a_cut() {
        for (start, rest) in TOKENS {
            let token = format!("{start}{rest}");
            assert_eq!(tokens(&format!("é {token} é")), "é [masked] é", "{start}");
            assert_eq!(tokens(&format!("\\n{token}\"")), "\\n[masked]\"", "{start}");
            for end in start.len()..=token.len() {
                let head = format!("highs_ é {}", &token[..end]);
                assert_eq!(cut_token(&head), "highs_ é [masked]", "{start} {end}");
            }
        }
    }

    /// Reading a run again from each key in it takes seconds here.
    #[test]
    fn a_long_run_of_keys_takes_no_time() {
        let began = std::time::Instant::now();
        for start in ["AKIA", "sk-ant-", "ghp_", "ghs_eyJ", "xoxb-", "github_pat_"] {
            tokens(&start.repeat((128 << 10) / start.len()));
        }
        assert!(began.elapsed().as_secs() < 2, "{:?}", began.elapsed());
    }

    #[test]
    fn a_name_that_only_starts_like_a_token_stays() {
        for name in [
            "daily_highs_and_lows_by_city",
            "github_pat_rotation_schedule",
            "ghs_12345_eyes_only_for_the_team",
            "ghp_EXAMPLE",
            "xoxo-hugs-to-ann",
            "sk-ant-EXAMPLE-short1",
            "AKIAexample0123456789",
            "sk-ant-",
            "é",
            "",
        ] {
            assert_eq!(tokens(name), name);
            assert!(matches!(tokens(name), Cow::Borrowed(_)));
        }
    }

    /// The forms are written by hand here, so a change to the shared ones must
    /// be seen.
    #[test]
    fn the_token_forms_are_the_shared_schemas() {
        let schema: serde_json::Value = serde_json::from_str(SCHEMA).unwrap();
        assert_eq!(
            schema["x-tokens"]["forms"],
            serde_json::json!([
                r"sk-ant-[A-Za-z0-9_-]{16,}",
                r"(?:gh[pousr]|github_pat)_(?:[A-Za-z0-9]{16,}|[A-Za-z0-9]+_eyJ)[A-Za-z0-9_.-]*",
                r"x(?:ox[a-z]|app|wfp)[.-][A-Za-z0-9_.%-]{16,}",
                r"A[KS]IA[0-9A-Z]{16}",
            ])
        );
        assert_eq!(
            schema["x-tokens"]["start"],
            r"sk-ant-|gh[pousr]_|github_pat_|x(?:ox[a-z]|app|wfp)[.-]|A[KS]IA"
        );
        assert_eq!(schema["x-tokens"]["characters"], "A-Za-z0-9_.%-");
    }

    #[test]
    fn the_word_lists_are_the_shared_schemas() {
        let sorted = |words: &[&str]| {
            let mut w: Vec<String> = words.iter().map(ToString::to_string).collect();
            w.sort();
            w
        };
        assert_eq!(sorted(&WORDS), listed("words"));
        assert_eq!(sorted(&PLURALS), listed("plurals"));
        assert_eq!(sorted(&ENDINGS), listed("endings"));
        let pairs: Vec<String> = PAIRS.iter().map(|(a, b)| format!("{a} {b}")).collect();
        let pairs: Vec<&str> = pairs.iter().map(String::as_str).collect();
        assert_eq!(sorted(&pairs), listed("pairs"));
        assert_eq!(sorted(&DESCRIBING), listed("describing"));
        let schema: serde_json::Value = serde_json::from_str(SCHEMA).unwrap();
        assert_eq!(schema["x-masked"]["text"], MASK);
    }

    #[test]
    fn a_name_is_secret_by_its_words() {
        for name in [
            "password",
            "PGPASSWORD",
            "XMLToken",
            "accessToken",
            "set-cookie",
            "smtp_pass",
            "key_file_password",
            "api_key_2",
            "API_KEY",
        ] {
            assert_eq!(secret_name(name), Secret::One, "{name}");
        }
        for name in ["tokens", "api_keys", "PASSWORDS", "dbpasswords"] {
            assert_eq!(secret_name(name), Secret::Many, "{name}");
        }
        for name in [
            "",
            "_",
            "session_id",
            "duration_ms",
            "token_count",
            "password_file",
            "api_2_key",
            "key",
            "compass",
            "Κλεψύδρα",
        ] {
            assert_eq!(secret_name(name), Secret::No, "{name}");
        }
    }

    #[test]
    fn a_text_that_ends_early_or_holds_only_names_never_panics() {
        for t in [
            "",
            "{",
            "[\"",
            "{\"password\"",
            "{\"password\":",
            "{\"password\": \"",
            "{\"password\": \"\\",
            "{\"password\": \\\\\"é",
            "[(\\\\\\",
            "{\"é\": \"token=é",
            "['token', é",
        ] {
            let _ = (scrubbed(t, true), scrubbed(t, false), json_like(t));
        }
        assert_eq!(
            scrubbed("{\"password\": \"é", true),
            "{\"password\": [masked]"
        );
    }

    #[test]
    fn a_secret_on_the_line_after_a_name_with_no_value_is_hidden() {
        for (given, want) in [
            (
                r#"{"out": "login:\ntoken=x"}"#,
                r#"{"out": "login:\ntoken=[masked]"}"#,
            ),
            (
                r#"{"out": "login:\ntoken: x"}"#,
                r#"{"out": "login:\ntoken: [masked]"}"#,
            ),
            (
                r#"{"out": "a=\r\ntoken=x"}"#,
                r#"{"out": "a=\r\ntoken=[masked]"}"#,
            ),
        ] {
            assert_eq!(scrubbed(given, true), want);
        }
    }

    #[test]
    fn a_body_only_some_parsers_take_is_hidden_to_its_end() {
        let end = r#"token=x) z", "n": NaN}"#;
        assert_eq!(
            scrubbed(&format!("{{\"a\": \"{end}"), true),
            "{\"a\": \"token=[masked]"
        );
        // One that is no JSON to any keeps what follows the value.
        let cut = r#"{"a": "token=x, b=y) z", "n": 1"#;
        assert_eq!(
            scrubbed(cut, true),
            r#"{"a": "token=[masked], b=y) z", "n": 1"#
        );
        // In one that is, the value is the rest of its string.
        let body = r#"{"a": "token=x) z", "n": 1}"#;
        assert_eq!(scrubbed(body, true), r#"{"a": "token=[masked]", "n": 1}"#);
    }

    /// Each `want` is what the shared Python writer makes of `given`.
    #[test]
    fn a_value_ends_only_where_it_surely_does() {
        for (given, want) in [
            (r##"["b\ncookie: x"]"##, r##"["b\ncookie: [masked]"]"##),
            (
                r##"{"a": "{\"token\": \"x y\", \"n\": 1}"}"##,
                r##"{"a": "{\"token\": [masked]"##,
            ),
            (r##"{"token": [1, 2], "n": 1}"##, r##"{"token": [masked]"##),
            (r##"{"token": "a"b, "n": 1}"##, r##"{"token": [masked]"##),
            (
                r##"{"token": "a", "n": 1}"##,
                r##"{"token": [masked], "n": 1}"##,
            ),
            (
                r##"{"tokens": 12, "token": null}"##,
                r##"{"tokens": 12, "token": null}"##,
            ),
            (
                r##"{'token': b'x', 'n': 1}"##,
                r##"{'token': [masked], 'n': 1}"##,
            ),
            (
                r##"[["Set-Cookie", "x"], 1]"##,
                r##"[["Set-Cookie", [masked]], 1]"##,
            ),
            (
                r##"{"n": "token = a, b=1"}"##,
                r##"{"n": "token = [masked]"}"##,
            ),
            (
                r##"{x: 1, token=a, b=1}"##,
                r##"{x: 1, token=[masked], b=1}"##,
            ),
            (
                r##"{"token" :  "a\"b", "n": 1}"##,
                r##"{"token" :  [masked], "n": 1}"##,
            ),
            (
                r##"{"a": "x\ncookie\": y"}"##,
                r##"{"a": "x\ncookie\": [masked]"##,
            ),
            (r##"{"token": \", x}"##, r##"{"token": [masked]"##),
        ] {
            assert_eq!(scrubbed(given, true), want);
        }
    }
}
