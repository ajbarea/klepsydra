//! How a log record reads: one JSON object per line for the log file, a plain
//! line for a terminal, and the level `KLEPSYDRA_LOG` asks for. The crate
//! logs through the `log` facade; the app (or an example) decides where the
//! records go.
//!
//! A line follows techne's shared log schema (tests/fixtures/log/
//! log_schema.json), which every repo's writers follow: when, level, module,
//! event, message, program, version and run first, then the event's own fields
//! with their real types. An event's name is its `event` key-value; a page
//! sends its fields, which the log plugin would turn into text, as one JSON
//! object in the key-value `fields`.

use std::borrow::Cow;
use std::fmt::{Arguments, Write as _};
use std::hash::{BuildHasher as _, Hasher as _};
use std::io::Write as _;
use std::sync::OnceLock;

pub use log::kv::Value as Kv;
use log::kv::{Key, VisitSource, VisitValue};
use log::{Level, LevelFilter, Log, Metadata, Record};
use serde::de::{Deserialize, Deserializer, MapAccess, SeqAccess, Visitor};
use serde_json::Number;

use crate::mask::{self, secret_name, Secret, MASK};

/// The environment variable that sets the level.
pub const LEVEL_ENV: &str = "KLEPSYDRA_LOG";
/// The level when `LEVEL_ENV` is unset or empty.
pub const DEFAULT_LEVEL: LevelFilter = LevelFilter::Info;
const LEVELS: [LevelFilter; 5] = [
    LevelFilter::Error,
    LevelFilter::Warn,
    LevelFilter::Info,
    LevelFilter::Debug,
    LevelFilter::Trace,
];

/// `service` on every line: the program.
pub const SERVICE: &str = "klepsydra";
/// The names of the first and the last line of a run, as every program of the
/// shared logger writes them.
pub const START: &str = "process.start";
pub const STOP: &str = "process.stop";

// The schema's `x-limits`.
/// Characters in one text.
const MAX_TEXT: usize = 4096;
/// Characters in a stack trace, whose end is kept.
const MAX_STACK: usize = 16384;
/// Entries in one list or object.
const MAX_ITEMS: usize = 100;
/// Objects inside objects.
const MAX_DEPTH: usize = 6;
/// Bytes in one line.
const MAX_LINE: usize = 131_072;
/// Characters in one text of a line that is too long without its own fields.
const SHORT_TEXT: usize = 1000;

/// The line's first keys. A field of the same name is written as `field.<name>`.
const CORE: [&str; 10] = [
    "ts", "level", "target", "event", "message", "service", "version", "run_id", "trace_id",
    "span_id",
];
const STACK: &str = "exception.stacktrace";

/// The level `value`, `LEVEL_ENV`'s value, names: the default when unset or
/// empty, else one of error, warn, info, debug or trace in any case. Anything
/// else is an error naming the value and the choices.
pub fn level(value: Option<&str>) -> Result<LevelFilter, String> {
    let Some(v) = value.map(str::trim).filter(|v| !v.is_empty()) else {
        return Ok(DEFAULT_LEVEL);
    };
    LEVELS
        .into_iter()
        .find(|l| l.as_str().eq_ignore_ascii_case(v))
        .ok_or_else(|| {
            format!(
                "{LEVEL_ENV}={v:?} is not a level; expected one of error, warn, info, debug, \
                 trace, so the level is {}",
                DEFAULT_LEVEL.as_str().to_lowercase()
            )
        })
}

/// A duration as `duration_ms` holds it: milliseconds, to the microsecond.
pub fn ms(took: std::time::Duration) -> f64 {
    took.as_micros() as f64 / 1000.0
}

// --- the program -----------------------------------------------------------

/// What every line says about the program that wrote it, each as JSON.
pub struct Program {
    service: String,
    version: String,
    run_id: String,
    /// The trace and span `TRACEPARENT` names.
    trace: Option<(String, String)>,
}

/// Twelve hex digits, the first a letter, so no reader takes it for a number.
/// The standard library seeds each `RandomState` from the system.
fn new_run_id() -> String {
    let bits = std::collections::hash_map::RandomState::new()
        .build_hasher()
        .finish();
    let first = char::from(b'a' + (bits >> 60) as u8 % 6);
    format!("{first}{:011x}", bits & 0xFFF_FFFF_FFFF)
}

/// Whether `s` is `len` lower-case hex digits, not all zero: a trace's or a
/// span's id.
fn hex_id(s: &str, len: usize) -> bool {
    s.len() == len
        && s.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
        && s.bytes().any(|b| b != b'0')
}

/// The trace and span ids of a W3C traceparent.
fn traced(parent: &str) -> Option<(&str, &str)> {
    let (trace, rest) = parent.strip_prefix("00-")?.split_once('-')?;
    let (span, flags) = rest.split_once('-')?;
    let flagged = flags.len() == 2
        && flags
            .bytes()
            .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'));
    (hex_id(trace, 32) && hex_id(span, 16) && flagged).then_some((trace, span))
}

impl Program {
    fn new(service: &str, version: &str, run_id: String, traceparent: Option<&str>) -> Self {
        let json = |s: &str| {
            let mut out = String::new();
            text(&mut out, s, MAX_TEXT);
            out
        };
        Self {
            service: json(service),
            version: json(version),
            run_id: json(&run_id),
            trace: traceparent
                .and_then(traced)
                .map(|(trace, span)| (json(trace), json(span))),
        }
    }
}

static PROGRAM: OnceLock<Program> = OnceLock::new();

/// Name the program's version, first thing in `main`; the first call holds. A
/// program that never calls it carries this crate's version.
pub fn begin(version: &str) -> &'static Program {
    PROGRAM.get_or_init(|| {
        let parent = std::env::var("TRACEPARENT").ok();
        Program::new(SERVICE, version, new_run_id(), parent.as_deref())
    })
}

/// This start of this program.
pub fn program() -> &'static Program {
    begin(env!("CARGO_PKG_VERSION"))
}

// --- values ----------------------------------------------------------------

/// `s` inside a JSON string. A character some reader takes for a line's end is
/// escaped too, so a line is one line to every reader.
fn escape(out: &mut String, s: &str) {
    let bytes = s.as_bytes();
    let mut done = 0;
    for (i, &b) in bytes.iter().enumerate() {
        let (code, len) = match b {
            b'"' | b'\\' | 0..0x20 => (u32::from(b), 1),
            0xC2 if bytes[i + 1] == 0x85 => (0x85, 2),
            0xE2 if bytes[i + 1] == 0x80 && matches!(bytes[i + 2], 0xA8 | 0xA9) => {
                (0x2000 + u32::from(bytes[i + 2] - 0x80), 3)
            }
            _ => continue,
        };
        out.push_str(&s[done..i]);
        done = i + len;
        match code {
            0x22 => out.push_str("\\\""),
            0x5C => out.push_str("\\\\"),
            0x0A => out.push_str("\\n"),
            0x0D => out.push_str("\\r"),
            0x09 => out.push_str("\\t"),
            _ => {
                let _ = write!(out, "\\u{code:04x}");
            }
        }
    }
    out.push_str(&s[done..]);
}

/// The first `limit` characters of `s` and how many it has, or None when it
/// has no more than those. A token the cut goes through is masked.
fn cut(s: &str, limit: usize) -> Option<(Cow<'_, str>, usize)> {
    if s.len() <= limit {
        return None; // no fewer bytes than characters
    }
    let (at, _) = s.char_indices().nth(limit)?;
    Some((mask::cut_token(&s[..at]), s.chars().count()))
}

/// `s` as a JSON string of at most `limit` characters.
fn text(out: &mut String, s: &str, limit: usize) {
    out.push('"');
    match cut(s, limit) {
        None => escape(out, s),
        Some((head, of)) => {
            escape(out, &head);
            let _ = write!(out, "[cut, {limit} of {of} characters]");
        }
    }
    out.push('"');
}

/// A stack trace as a JSON string: its last `limit` characters.
fn stack(out: &mut String, s: &str, limit: usize) {
    // First: the end of a token has no prefix to know it by.
    let s = mask::tokens(s);
    let of = s.chars().count();
    out.push('"');
    if of > limit {
        let _ = write!(out, "[cut, last {limit} of {of} characters]");
        let at = s.char_indices().nth(of - limit).map_or(0, |(at, _)| at);
        escape(out, &s[at..]);
    } else {
        escape(out, &s);
    }
    out.push('"');
}

/// `s` as a JSON string, cut, then with the values under secret-looking names
/// in it masked.
fn searched(out: &mut String, s: &str, body: bool) {
    let whole = cut(s, MAX_TEXT);
    let clean = mask::scrubbed(whole.as_ref().map_or(s, |(head, _)| head), body);
    text(out, &clean, 2 * MAX_TEXT);
    if let Some((_, of)) = whole {
        out.pop(); // the closing quote
        let _ = write!(out, "[cut, {MAX_TEXT} of {of} characters]\"");
    }
}

/// A text field: searched for secrets when it starts as JSON does.
fn string(out: &mut String, s: &str) {
    if mask::json_like(s) {
        searched(out, s, true);
    } else {
        text(out, s, MAX_TEXT);
    }
}

fn float(out: &mut String, n: f64) {
    if n.is_finite() {
        let _ = write!(out, "{}", Number::from_f64(n).unwrap_or(0.into()));
    } else {
        let _ = write!(out, "\"{n}\""); // JSON has none
    }
}

/// A page's value. serde_json's own type sorts an object's names, unless some
/// crate of the build asks it not to; a line keeps them as given.
enum Json {
    Null,
    Bool(bool),
    Number(Number),
    Text(String),
    List(Vec<Json>),
    Object(Vec<(String, Json)>),
}

impl<'de> Deserialize<'de> for Json {
    fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
        struct Any;
        impl<'de> Visitor<'de> for Any {
            type Value = Json;

            fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
                f.write_str("a JSON value")
            }
            fn visit_unit<E>(self) -> Result<Json, E> {
                Ok(Json::Null)
            }
            fn visit_bool<E>(self, v: bool) -> Result<Json, E> {
                Ok(Json::Bool(v))
            }
            fn visit_i64<E>(self, v: i64) -> Result<Json, E> {
                Ok(Json::Number(v.into()))
            }
            fn visit_u64<E>(self, v: u64) -> Result<Json, E> {
                Ok(Json::Number(v.into()))
            }
            fn visit_f64<E>(self, v: f64) -> Result<Json, E> {
                Ok(Number::from_f64(v).map_or(Json::Null, Json::Number))
            }
            fn visit_str<E>(self, v: &str) -> Result<Json, E> {
                Ok(Json::Text(v.to_owned()))
            }
            fn visit_seq<A: SeqAccess<'de>>(self, mut from: A) -> Result<Json, A::Error> {
                let mut items = Vec::new();
                while let Some(v) = from.next_element()? {
                    items.push(v);
                }
                Ok(Json::List(items))
            }
            fn visit_map<A: MapAccess<'de>>(self, mut from: A) -> Result<Json, A::Error> {
                let mut entries: Vec<(String, Json)> = Vec::new();
                while let Some((name, v)) = from.next_entry::<String, Json>()? {
                    // The last of a repeated name holds; none past `MAX_ITEMS` is written.
                    let mut written = entries.iter_mut().take(MAX_ITEMS);
                    match written.find(|(n, _)| *n == name) {
                        Some(earlier) => earlier.1 = v,
                        None => entries.push((name, v)),
                    }
                }
                Ok(Json::Object(entries))
            }
        }
        from.deserialize_any(Any)
    }
}

/// A JSON value under a name that holds `secret`, `depth` levels down.
fn json(out: &mut String, v: &Json, secret: Secret, depth: usize) {
    match (secret, v) {
        (_, Json::Null) => out.push_str("null"),
        (_, Json::Bool(b)) => out.push_str(if *b { "true" } else { "false" }),
        (_, Json::Text(s)) if s.is_empty() => out.push_str("\"\""),
        (Secret::Many | Secret::No, Json::Number(n)) => {
            let _ = write!(out, "{n}");
        }
        (Secret::No, Json::Text(s)) => string(out, s),
        (Secret::Many | Secret::No, Json::Object(_)) | (Secret::No, Json::List(_))
            if depth >= MAX_DEPTH =>
        {
            out.push_str("\"[too deep]\"");
        }
        (Secret::Many | Secret::No, Json::Object(m)) => {
            out.push('{');
            for (i, (name, v)) in m.iter().take(MAX_ITEMS).enumerate() {
                if i > 0 {
                    out.push(',');
                }
                text(out, name, MAX_TEXT);
                out.push(':');
                let kind = match (secret, secret_name(name)) {
                    // Under a plural, text is hidden whatever its name.
                    (Secret::Many, Secret::No) => Secret::Many,
                    (_, kind) => kind,
                };
                json(out, v, kind, depth + 1);
            }
            if m.len() > MAX_ITEMS {
                let _ = write!(out, ",\"[cut]\":\"{MAX_ITEMS} of {} items\"", m.len());
            }
            out.push('}');
        }
        (Secret::No, Json::List(items)) => {
            out.push('[');
            for (i, v) in items.iter().take(MAX_ITEMS).enumerate() {
                if i > 0 {
                    out.push(',');
                }
                item(out, v, depth + 1);
            }
            if items.len() > MAX_ITEMS {
                let _ = write!(out, ",\"[cut, {MAX_ITEMS} of {} items]\"", items.len());
            }
            out.push(']');
        }
        _ => {
            let _ = write!(out, "\"{MASK}\"");
        }
    }
}

/// One entry of a list. A pair with a secret's name first, as raw headers are
/// kept, is masked like a field.
fn item(out: &mut String, v: &Json, depth: usize) {
    let pair = match v {
        Json::List(items) => Some(items.as_slice()),
        _ => None,
    };
    if let Some([Json::Text(name), value]) = pair {
        let kind = secret_name(name);
        if kind != Secret::No {
            out.push('[');
            text(out, name, MAX_TEXT);
            out.push(',');
            json(out, value, kind, depth);
            out.push(']');
            return;
        }
    }
    json(out, v, Secret::No, depth);
}

/// Writes one key-value of a record as JSON, with its real type.
struct Put<'a> {
    out: &'a mut String,
    secret: Secret,
}

impl Put<'_> {
    /// A text: hidden under a secret's name unless it is empty.
    fn masked(&mut self, s: &str) -> bool {
        let hide = self.secret != Secret::No && !s.is_empty();
        if hide {
            let _ = write!(self.out, "\"{MASK}\"");
        }
        hide
    }

    fn number(&mut self, n: std::fmt::Arguments) {
        if self.secret == Secret::One {
            let _ = write!(self.out, "\"{MASK}\"");
        } else {
            let _ = self.out.write_fmt(n);
        }
    }
}

type Done = Result<(), log::kv::Error>;

impl<'v> VisitValue<'v> for Put<'_> {
    /// An object's own text (`key:? = value`): any name in it counts.
    fn visit_any(&mut self, value: Kv) -> Done {
        let s = value.to_string();
        if !self.masked(&s) {
            searched(self.out, &s, false);
        }
        Ok(())
    }

    fn visit_null(&mut self) -> Done {
        self.out.push_str("null");
        Ok(())
    }

    fn visit_bool(&mut self, value: bool) -> Done {
        self.out.push_str(if value { "true" } else { "false" });
        Ok(())
    }

    fn visit_u64(&mut self, value: u64) -> Done {
        self.number(format_args!("{value}"));
        Ok(())
    }

    fn visit_i64(&mut self, value: i64) -> Done {
        self.number(format_args!("{value}"));
        Ok(())
    }

    fn visit_u128(&mut self, value: u128) -> Done {
        match u64::try_from(value) {
            Ok(v) => self.visit_u64(v),
            Err(_) => {
                self.number(format_args!("\"{value}\"")); // past what JSON readers hold
                Ok(())
            }
        }
    }

    fn visit_i128(&mut self, value: i128) -> Done {
        match (i64::try_from(value), u128::try_from(value)) {
            (Ok(v), _) => self.visit_i64(v),
            (_, Ok(v)) => self.visit_u128(v),
            _ => {
                self.number(format_args!("\"{value}\""));
                Ok(())
            }
        }
    }

    fn visit_f64(&mut self, value: f64) -> Done {
        if self.secret == Secret::One {
            let _ = write!(self.out, "\"{MASK}\"");
        } else {
            float(self.out, value);
        }
        Ok(())
    }

    fn visit_str(&mut self, value: &str) -> Done {
        if !self.masked(value) {
            string(self.out, value);
        }
        Ok(())
    }
}

// --- one line --------------------------------------------------------------

enum Field<'a> {
    Kv(Kv<'a>),
    Json(Json),
}

/// A record's own fields in the order given, the first of each name only.
struct Fields<'a>(Vec<(Cow<'a, str>, Field<'a>)>);

impl<'kvs> VisitSource<'kvs> for Fields<'kvs> {
    fn visit_pair(&mut self, key: Key<'kvs>, value: Kv<'kvs>) -> Done {
        let name = match key.to_borrowed_str() {
            Some(s) => Cow::Borrowed(s),
            None => Cow::Owned(key.as_str().to_owned()),
        };
        if name == "fields" {
            let page = value.to_borrowed_str().map(serde_json::from_str);
            if let Some(Ok(Json::Object(m))) = page {
                for (k, v) in m {
                    self.add(Cow::Owned(k), Field::Json(v));
                }
                return Ok(());
            }
        }
        self.add(name, Field::Kv(value));
        Ok(())
    }
}

impl<'a> Fields<'a> {
    fn of(record: &'a Record) -> Self {
        let mut fields = Self(Vec::with_capacity(record.key_values().count()));
        let _ = record.key_values().visit(&mut fields);
        fields
    }

    fn add(&mut self, name: Cow<'a, str>, value: Field<'a>) {
        if !self.0.iter().any(|(k, _)| *k == name) {
            self.0.push((name, value));
        }
    }

    /// Take the field called `name` out when, written as JSON, it is `fit`.
    fn take(&mut self, name: &str, fit: impl Fn(&str) -> bool) -> Option<String> {
        let at = self.0.iter().position(|(k, _)| k == name)?;
        let mut v = String::new();
        self.0[at].1.put(&mut v, name, None);
        fit(&v).then(|| {
            self.0.remove(at);
            v
        })
    }
}

impl Field<'_> {
    /// The field `name` as JSON, a text of it cut to `short` characters when
    /// that is given.
    fn put(&self, out: &mut String, name: &str, short: Option<usize>) {
        let plain = match self {
            Field::Kv(v) => v.to_borrowed_str(),
            Field::Json(Json::Text(s)) => Some(s.as_str()),
            Field::Json(_) => None,
        };
        match (plain, short) {
            (Some(s), _) if name == STACK && !mask::json_like(s) => {
                return stack(out, s, short.unwrap_or(MAX_STACK));
            }
            (_, Some(limit)) => {
                // Cut only once masked: what is cut can no longer be told for a secret.
                let mut whole = String::new();
                self.put(&mut whole, name, None);
                return match serde_json::from_str::<String>(&whole) {
                    Ok(s) => text(out, &s, limit),
                    Err(_) => out.push_str(&whole),
                };
            }
            _ => {}
        }
        let secret = secret_name(name);
        match self {
            Field::Json(v) => json(out, v, secret, 0),
            Field::Kv(v) => {
                let from = out.len();
                if v.visit(Put { out, secret }).is_err() || out.len() == from {
                    out.truncate(from);
                    out.push_str("null");
                }
            }
        }
    }
}

/// Whether `v`, a field's value as JSON, keeps the schema's type for `name`;
/// None when the schema names no such field.
fn typed(name: &str, v: &str) -> Option<bool> {
    let is_text = v.starts_with('"');
    Some(match name {
        "outcome" => ["\"success\"", "\"failure\"", "\"cancelled\""].contains(&v),
        "duration_ms" => v.starts_with(|c: char| c.is_ascii_digit()),
        "exception.type" => is_text && v != "\"\"",
        "exception.message" | STACK => is_text,
        _ => return None,
    })
}

/// How much of a line that is too long is kept.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Fit {
    Whole,
    /// Only the schema's keys, of a line that was this many bytes.
    Kept(usize),
    /// Those, each text cut to `SHORT_TEXT`.
    Short(usize),
}

/// The ids a line carries, its own in place of the program's.
struct Ids<'a> {
    event: Option<String>,
    run: Cow<'a, str>,
    trace: Option<Cow<'a, str>>,
    span: Option<Cow<'a, str>>,
}

impl<'a> Ids<'a> {
    fn of(program: &'a Program, fields: &mut Fields) -> Self {
        let hex = |v: &str, len| {
            v.strip_prefix('"')
                .and_then(|v| v.strip_suffix('"'))
                .is_some_and(|v| hex_id(v, len))
        };
        let event = fields.take(EVENT, |_| true).map(|v| match &*v {
            "\"\"" => "null".to_owned(),
            _ if v.starts_with('"') || v == "null" => v,
            _ => {
                let mut name = String::new();
                text(&mut name, &v, MAX_TEXT);
                name
            }
        });
        let integer = |v: &str| {
            let digits = v.strip_prefix('-').unwrap_or(v);
            !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit())
        };
        let run = fields
            .take("run_id", |v| {
                integer(v) || (v.starts_with('"') && v != "\"\"")
            })
            .map(|v| {
                if v.starts_with('"') {
                    v
                } else {
                    format!("\"{v}\"")
                }
            });
        let own = program.trace.as_ref();
        let named = fields.take("trace_id", |v| hex(v, 32));
        // The program's span is no span of another trace.
        let own_span = own
            .filter(|_| named.is_none())
            .map(|(_, s)| Cow::Borrowed(s.as_str()));
        let trace = named
            .map(Cow::Owned)
            .or_else(|| own.map(|(t, _)| Cow::Borrowed(t.as_str())));
        let span = trace
            .as_ref()
            .and_then(|_| fields.take("span_id", |v| hex(v, 16)))
            .map(Cow::Owned)
            .or(own_span);
        Self {
            event,
            run: run.map_or(Cow::Borrowed(program.run_id.as_str()), Cow::Owned),
            trace,
            span,
        }
    }
}

/// One line for the log file: the schema's keys in its order, then the
/// record's own fields.
fn line(ts: jiff::Timestamp, by: &Program, message: &str, record: &Record, fit: Fit) -> String {
    let mut fields = Fields::of(record);
    let ids = Ids::of(by, &mut fields);
    let short = match fit {
        Fit::Short(_) => Some(SHORT_TEXT),
        _ => None,
    };
    let limit = short.unwrap_or(MAX_TEXT);
    let mut out = String::with_capacity(512);
    let _ = write!(out, "{{\"ts\":\"{ts:.3}\",\"level\":\"{}\"", record.level());
    out.push_str(",\"target\":");
    let target = record.target();
    text(
        &mut out,
        if target.is_empty() { SERVICE } else { target },
        limit,
    );
    let _ = write!(out, ",\"event\":{}", ids.event.as_deref().unwrap_or("null"));
    out.push_str(",\"message\":");
    text(&mut out, message, limit);
    let _ = write!(
        out,
        ",\"service\":{},\"version\":{},\"run_id\":{}",
        by.service, by.version, ids.run
    );
    for (name, id) in [("trace_id", &ids.trace), ("span_id", &ids.span)] {
        if let Some(id) = id {
            let _ = write!(out, ",\"{name}\":{id}");
        }
    }
    let mut written: Vec<Cow<str>> = Vec::with_capacity(fields.0.len());
    let mut value = String::new();
    for (key, field) in fields.0 {
        value.clear();
        field.put(&mut value, &key, short);
        let fits = typed(&key, &value);
        if fit != Fit::Whole && fits != Some(true) {
            continue;
        }
        let mut name = match cut(&key, MAX_TEXT) {
            None => key,
            Some((head, of)) => Cow::Owned(format!("{head}[cut, {MAX_TEXT} of {of} characters]")),
        };
        // Here, so that two such names do not become one.
        if let Cow::Owned(clean) = mask::tokens(&name) {
            name = Cow::Owned(clean);
        }
        if fits == Some(false) {
            name = Cow::Owned(format!("field.{name}"));
        }
        while CORE.contains(&&*name) || written.contains(&name) {
            name = Cow::Owned(format!("field.{name}"));
        }
        out.push_str(",\"");
        escape(&mut out, &name);
        out.push_str("\":");
        out.push_str(&value);
        written.push(name);
    }
    if let Fit::Kept(bytes) | Fit::Short(bytes) = fit {
        let _ = write!(
            out,
            ",\"log_error\":\"the line was {bytes} bytes, over {MAX_LINE}; its own fields were left out{}\"",
            if short.is_some() {
                format!(", and its texts cut to {SHORT_TEXT} characters")
            } else {
                String::new()
            }
        );
    }
    out.push('}');
    masked(out)
}

/// `line`, finished, with each published token in it masked: here no text,
/// name or message is missed.
fn masked(line: String) -> String {
    match mask::tokens(&line) {
        Cow::Borrowed(_) => line,
        Cow::Owned(clean) => clean,
    }
}

fn fitted(ts: jiff::Timestamp, by: &Program, message: &Arguments, record: &Record) -> String {
    let message = match message.as_str() {
        Some(s) => Cow::Borrowed(s),
        None => Cow::Owned(message.to_string()),
    };
    let whole = line(ts, by, &message, record, Fit::Whole);
    // The newline counts too.
    let bytes = whole.len() + 1;
    if bytes <= MAX_LINE {
        return whole;
    }
    let kept = line(ts, by, &message, record, Fit::Kept(bytes));
    if kept.len() < MAX_LINE {
        return kept;
    }
    line(ts, by, &message, record, Fit::Short(bytes))
}

/// The record as one line of the log file, now.
pub fn json_line(message: &Arguments, record: &Record) -> String {
    fitted(jiff::Timestamp::now(), program(), message, record)
}

/// The key-value that names a record's event.
const EVENT: &str = "event";

/// Whether `record` is a run's first or last line, which reach the file at any
/// level: without them a run that closed reads as one that was killed.
pub fn of_the_run(record: &Record) -> bool {
    record
        .key_values()
        .get(Key::from(EVENT))
        .is_some_and(|v| matches!(v.to_borrowed_str(), Some(START | STOP)))
}

/// Log event `name` with `fields`, for a line whose fields are known only as it
/// is written; the `log` macros take every other.
pub fn event(level: Level, target: &str, name: &str, fields: &[(&str, Kv)], said: Arguments) {
    let mut kv = Vec::with_capacity(fields.len() + 1);
    kv.push((EVENT, Kv::from(name)));
    kv.extend_from_slice(fields);
    let kv = kv.as_slice();
    let record = Record::builder()
        .level(level)
        .target(target)
        .key_values(&kv)
        .args(said)
        .build();
    if level <= log::max_level() || of_the_run(&record) {
        log::logger().log(&record);
    }
}

/// `s` with its control characters escaped, so no logged text starts a line of
/// its own or drives the terminal.
fn shown(out: &mut String, s: &str) {
    for c in s.chars() {
        if c.is_control() || matches!(c, '\u{2028}' | '\u{2029}') {
            let _ = write!(out, "{}", c.escape_default());
        } else {
            out.push(c);
        }
    }
}

/// The same event for a terminal: `LEVEL target: message key=value ...`, its
/// values masked as in the file.
pub fn plain_line(message: &Arguments, record: &Record) -> String {
    let mut line = format!("{:<5} {}: ", record.level(), record.target());
    shown(&mut line, &message.to_string());
    let mut value = String::new();
    for (key, field) in Fields::of(record).0 {
        value.clear();
        field.put(&mut value, &key, None);
        line.push(' ');
        shown(&mut line, &key);
        line.push('=');
        let word = value
            .strip_prefix('"')
            .and_then(|v| v.strip_suffix('"'))
            .filter(|v| !v.is_empty() && !v.contains(['\\', '=', ' ']));
        shown(&mut line, word.unwrap_or(&value));
    }
    masked(line)
}

/// Plain lines on stderr: the logger of the crate's examples.
pub struct Stderr(pub LevelFilter);

impl Log for Stderr {
    fn enabled(&self, metadata: &Metadata) -> bool {
        metadata.level() <= self.0
    }

    fn log(&self, record: &Record) {
        if self.enabled(record.metadata()) {
            let line = plain_line(record.args(), record);
            let _ = writeln!(std::io::stderr().lock(), "{line}");
        }
    }

    fn flush(&self) {}
}

/// Send this process's records to stderr at `LEVEL_ENV`'s level; a bad
/// value is logged and the default used.
pub fn to_stderr() {
    let (level, bad) = match level(std::env::var(LEVEL_ENV).ok().as_deref()) {
        Ok(l) => (l, None),
        Err(e) => (DEFAULT_LEVEL, Some(e)),
    };
    if log::set_boxed_logger(Box::new(Stderr(level))).is_ok() {
        log::set_max_level(level);
    }
    if let Some(e) = bad {
        log::warn!(event = "klepsydra.log.bad_level"; "{e}");
    }
}

/// Records kept in memory for the crate's tests, from every test thread.
#[cfg(test)]
pub(crate) mod captured {
    use std::sync::{Mutex, Once};

    static LINES: Mutex<Vec<(log::Level, String, String)>> = Mutex::new(Vec::new());

    struct Keep;
    impl log::Log for Keep {
        fn enabled(&self, _: &log::Metadata) -> bool {
            true
        }
        fn log(&self, r: &log::Record) {
            let line = (r.level(), r.target().to_owned(), r.args().to_string());
            LINES.lock().unwrap_or_else(|e| e.into_inner()).push(line);
        }
        fn flush(&self) {}
    }

    /// Start keeping records; once per process, whichever test asks first.
    pub fn start() {
        static ONCE: Once = Once::new();
        ONCE.call_once(|| {
            log::set_logger(&Keep).expect("no other logger in the tests");
            log::set_max_level(log::LevelFilter::Trace);
        });
    }

    /// The records kept so far whose message contains `needle`.
    pub fn with(needle: &str) -> Vec<(log::Level, String, String)> {
        LINES
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .iter()
            .filter(|(_, _, m)| m.contains(needle))
            .cloned()
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    const SAMPLES: &str = include_str!("../tests/fixtures/log/log_samples.jsonl");
    const SCHEMA: &str = include_str!("../tests/fixtures/log/log_schema.json");

    fn at(ms: i64) -> jiff::Timestamp {
        jiff::Timestamp::from_millisecond(ms).unwrap()
    }

    fn demo() -> Program {
        Program::new("demo", "1.4.0", "a1b2c3d4e5f6".into(), None)
    }

    /// The line of one record with `kv`, parsed.
    fn parsed(kv: &[(&str, Kv)], message: &str) -> Value {
        let line = raw(kv, message);
        serde_json::from_str(&line).unwrap_or_else(|e| panic!("{e}: {line}"))
    }

    fn raw(kv: &[(&str, Kv)], message: &str) -> String {
        let record = Record::builder()
            .level(Level::Error)
            .target("t")
            .key_values(&kv)
            .build();
        fitted(at(0), &demo(), &format_args!("{message}"), &record)
    }

    /// Every sample of the shared schema, through a record as a page's fields
    /// arrive (one JSON text) and, when no field is a list or an object, as the
    /// app's own typed key-values too.
    #[test]
    fn a_line_is_what_the_shared_samples_say() {
        let mut typed_too = 0;
        for text in SAMPLES.lines() {
            let sample: Value = serde_json::from_str(text).unwrap();
            let (case, given) = (&sample["case"], &sample["given"]);
            let word = |k: &str| given[k].as_str().unwrap().to_owned();
            let program = Program::new(
                &word("service"),
                &word("version"),
                word("run_id"),
                given["traceparent"].as_str(),
            );
            // As given, names in order, which `Value` would sort.
            let ordered: Json = serde_json::from_str(text).unwrap();
            let mut own = entries(member(ordered, "given"), "fields");
            if !given["event"].is_null() {
                own.push((
                    "event".into(),
                    serde_json::from_value(given["event"].clone()).unwrap(),
                ));
            }
            for part in ["type", "message", "stacktrace"] {
                if let Some(v) = given["exception"][part].as_str() {
                    own.push((format!("exception.{part}"), Json::Text(v.into())));
                }
            }
            let scalars: Option<Vec<(&str, Kv)>> = own
                .iter()
                .map(|(k, v)| Some((k.as_str(), kv(v)?)))
                .collect();
            let as_json = plain(&own);
            let mut ways = vec![vec![("fields", Kv::from(as_json.as_str()))]];
            if let Some(typed) = scalars {
                typed_too += 1;
                ways.push(typed);
            }
            for way in ways {
                let kvs = way.as_slice();
                let record = Record::builder()
                    .level(word("level").parse().unwrap())
                    .target(given["target"].as_str().unwrap())
                    .key_values(&kvs)
                    .build();
                let message = word("message");
                let when = at(given["time_ms"].as_i64().unwrap());
                let line = fitted(when, &program, &format_args!("{message}"), &record);
                let v: Value = serde_json::from_str(&line).unwrap();
                assert_eq!(v, sample["line"], "{case}");
                let names = |own: Vec<(String, Json)>| -> Vec<String> {
                    own.into_iter().map(|(name, _)| name).collect()
                };
                let Json::Object(written) = serde_json::from_str(&line).unwrap() else {
                    panic!("{line}");
                };
                let wanted = entries(serde_json::from_str(text).unwrap(), "line");
                assert_eq!(names(written), names(wanted), "{case}: the order");
                one_line_in_order(&line);
            }
        }
        assert!(
            typed_too > 20,
            "{typed_too} samples went in as typed key-values"
        );
    }

    /// A scalar as the app gives it.
    fn kv(v: &Json) -> Option<Kv<'_>> {
        Some(match v {
            Json::Null => Kv::null(),
            Json::Bool(b) => Kv::from(*b),
            Json::Number(n) if n.is_f64() => Kv::from(n.as_f64()?),
            Json::Number(n) => Kv::from(n.as_i64()?),
            Json::Text(s) => Kv::from(s.as_str()),
            _ => return None,
        })
    }

    fn entries(v: Json, name: &str) -> Vec<(String, Json)> {
        match member(v, name) {
            Json::Object(entries) => entries,
            _ => panic!("{name} is an object"),
        }
    }

    fn member(v: Json, name: &str) -> Json {
        let Json::Object(entries) = v else {
            panic!("{name} is in an object");
        };
        entries.into_iter().find(|(n, _)| n == name).unwrap().1
    }

    /// `own` as a page sends it: nothing cut and nothing masked.
    fn plain(own: &[(String, Json)]) -> String {
        fn put(v: &Json) -> String {
            match v {
                Json::Null => "null".into(),
                Json::Bool(b) => b.to_string(),
                Json::Number(n) => n.to_string(),
                Json::Text(s) => Value::from(s.as_str()).to_string(),
                Json::List(items) => {
                    let items: Vec<String> = items.iter().map(put).collect();
                    format!("[{}]", items.join(","))
                }
                Json::Object(own) => plain(own),
            }
        }
        let entry = |(k, v): &(String, Json)| format!("{}:{}", Value::from(k.as_str()), put(v));
        let entries: Vec<String> = own.iter().map(entry).collect();
        format!("{{{}}}", entries.join(","))
    }

    /// One line to any reader, whose first keys are the schema's required ones
    /// in its order.
    fn one_line_in_order(line: &str) {
        let ends = |c: char| c.is_control() || matches!(c, '\u{2028}' | '\u{2029}');
        assert!(!line.contains(ends), "{line}");
        let schema: Value = serde_json::from_str(SCHEMA).unwrap();
        let mut from = 0;
        for key in schema["required"].as_array().unwrap() {
            let key = format!("{}{key}:", if from == 0 { '{' } else { ',' });
            let found = line[from..]
                .find(&key)
                .unwrap_or_else(|| panic!("{key} in {line}"));
            assert!(from > 0 || found == 0, "{line}");
            from += found + 1;
        }
    }

    #[test]
    fn the_limits_are_the_shared_schemas() {
        let schema: Value = serde_json::from_str(SCHEMA).unwrap();
        let limit = |k: &str| schema["x-limits"][k].as_u64().unwrap() as usize;
        assert_eq!(
            [MAX_TEXT, MAX_STACK, MAX_ITEMS, MAX_DEPTH, MAX_LINE],
            ["text", "stacktrace", "items", "depth", "line"].map(limit)
        );
        let known = schema["properties"].as_object().unwrap();
        for name in CORE {
            assert!(known.contains_key(name), "{name}");
        }
        for name in known.keys().filter(|k| !CORE.contains(&k.as_str())) {
            assert!(typed(name, "{}").is_some(), "{name} has a type to keep");
        }
    }

    #[test]
    fn an_empty_event_is_none() {
        for kv in [("event", ""), ("fields", r#"{"event":""}"#)] {
            let line = raw(&[(kv.0, Kv::from(kv.1))], "m");
            assert!(line.contains(r#""event":null,"message":"m""#), "{line}");
        }
    }

    #[test]
    fn a_field_cannot_repeat_and_the_first_of_two_holds() {
        let line = raw(&[("n", Kv::from(1)), ("n", Kv::from(2))], "m");
        assert_eq!(line.matches("\"n\":").count(), 1, "{line}");
        assert!(line.ends_with(",\"n\":1}"), "{line}");
    }

    #[test]
    fn a_number_json_cannot_hold_is_text() {
        let v = parsed(
            &[
                ("nan", Kv::from(f64::NAN)),
                ("inf", Kv::from(f64::INFINITY)),
                ("big", Kv::from(u128::MAX)),
                ("small", Kv::from(i128::MIN)),
                ("most", Kv::from(u64::MAX)),
                ("duration_ms", Kv::from(f64::NAN)),
            ],
            "m",
        );
        assert_eq!(v["nan"], "NaN");
        assert_eq!(v["inf"], "inf");
        assert_eq!(v["big"], u128::MAX.to_string());
        assert_eq!(v["small"], i128::MIN.to_string());
        assert_eq!(v["most"], u64::MAX);
        assert_eq!(v["field.duration_ms"], "NaN");
    }

    #[test]
    fn a_secret_is_hidden_whatever_its_type() {
        #[derive(Debug)]
        #[allow(dead_code)]
        struct Login {
            user: &'static str,
            password: &'static str,
        }
        let login = Login {
            user: "ann",
            password: "hunter2",
        };
        let kv: &[(&str, Kv)] = &[
            ("api_key", Kv::from(1234)),
            ("token", Kv::from(1.5)),
            ("secret", Kv::from_debug(&login)),
            ("pwd", Kv::from("hunter2")),
            ("tokens", Kv::from(512)),
            ("login", Kv::from_debug(&login)),
            ("fields", Kv::from("not a page's fields")),
        ];
        let line = raw(kv, "m");
        assert!(
            !line.contains("hunter2") && !line.contains("1234"),
            "{line}"
        );
        let v: Value = serde_json::from_str(&line).unwrap();
        for name in ["api_key", "token", "secret", "pwd"] {
            assert_eq!(v[name], MASK, "{name}");
        }
        assert_eq!(v["tokens"], 512);
        assert_eq!(v["login"], "Login { user: \"ann\", password: [masked] }");
        assert_eq!(v["fields"], "not a page's fields");

        let record = Record::builder().target("t").key_values(&kv).build();
        let plain = plain_line(&format_args!("m"), &record);
        assert!(
            !plain.contains("hunter2") && !plain.contains("1234"),
            "{plain}"
        );
    }

    #[test]
    fn a_line_past_the_limit_keeps_the_schemas_keys_and_says_so() {
        // 40 fields of 4096 characters.
        let names: Vec<String> = (0..40).map(|n| format!("f{n}")).collect();
        let long = "x".repeat(MAX_TEXT);
        let mut kv: Vec<(&str, Kv)> = names
            .iter()
            .map(|n| (n.as_str(), Kv::from(long.as_str())))
            .collect();
        kv.push(("outcome", Kv::from("failure")));
        let line = raw(&kv, "m");
        assert!(line.len() < MAX_LINE, "{}", line.len());
        let v: Value = serde_json::from_str(&line).unwrap();
        assert_eq!((&v["outcome"], &v["f0"]), (&"failure".into(), &Value::Null));
        let said = v["log_error"].as_str().unwrap();
        assert!(
            said.ends_with("over 131072; its own fields were left out"),
            "{said}"
        );

        // A stack trace whose every character takes six bytes, and long texts.
        let (deep, wide) = ("\u{2028}".repeat(20_000) + "end", "\u{2028}".repeat(5000));
        let line = raw(
            &[
                (STACK, Kv::from(deep.as_str())),
                ("exception.message", Kv::from(wide.as_str())),
            ],
            &wide,
        );
        assert!(line.len() < MAX_LINE, "{}", line.len());
        let v: Value = serde_json::from_str(&line).unwrap();
        let stack = v[STACK].as_str().unwrap();
        assert!(
            stack.starts_with("[cut, last 1000 of 20003 characters]") && stack.ends_with("end"),
            "{stack}"
        );
        assert!(v["message"]
            .as_str()
            .unwrap()
            .ends_with("[cut, 1000 of 5000 characters]"));
        assert!(v["log_error"]
            .as_str()
            .unwrap()
            .ends_with("cut to 1000 characters"));
    }

    #[test]
    fn a_line_cut_to_fit_still_hides_its_secrets() {
        let wide = "\u{2028}".repeat(5000);
        let body = format!(r#"{{"password":"hunter2","n":1}}{wide}"#);
        let deep = "\u{2028}".repeat(20_000);
        for name in ["exception.message", "exception.type"] {
            let kv = [
                (name, Kv::from(body.as_str())),
                (STACK, Kv::from(deep.as_str())),
            ];
            let line = raw(&kv, &wide);
            let v: Value = serde_json::from_str(&line).unwrap();
            let said = v["log_error"].as_str().unwrap();
            assert!(said.ends_with("cut to 1000 characters"), "{said}");
            let shown = v[name].as_str().unwrap();
            assert!(shown.contains(r#""password":[masked]"#), "{name}: {shown}");
            assert!(!line.contains("hunter2"), "{name}");
        }
        let line = raw(&[(STACK, Kv::from(body.as_str()))], "m");
        assert!(!line.contains("hunter2"), "a stack that is a JSON body");
    }

    #[test]
    fn each_start_has_a_run_id_of_its_own_that_no_reader_takes_for_a_number() {
        let ids: Vec<String> = (0..50).map(|_| new_run_id()).collect();
        for id in &ids {
            assert_eq!(id.len(), 12, "{id}");
            assert!(id.starts_with(|c: char| ('a'..='f').contains(&c)), "{id}");
            assert!(id.bytes().all(|b| b.is_ascii_hexdigit()), "{id}");
        }
        assert_eq!(
            ids.iter().collect::<std::collections::HashSet<_>>().len(),
            50
        );
    }

    #[test]
    fn only_a_runs_first_and_last_line_pass_the_level() {
        let passes = |event: &str| {
            let kv: &[(&str, &str)] = &[("event", event)];
            of_the_run(&Record::builder().key_values(&kv).build())
        };
        assert!(passes(START) && passes(STOP));
        assert!(!passes("klepsydra.phone.serving"));
        assert!(!of_the_run(&Record::builder().build()));
    }

    #[test]
    fn a_duration_is_milliseconds_to_the_microsecond() {
        assert_eq!(ms(std::time::Duration::from_nanos(1_234_567_890)), 1234.567);
        assert_eq!(ms(std::time::Duration::ZERO), 0.0);
    }

    /// Where the bracket opened before `rest` closes, passing over string literals.
    fn closed(rest: &str) -> usize {
        let (mut depth, mut quoted, mut escaped) = (0, false, false);
        for (at, c) in rest.char_indices() {
            match c {
                _ if escaped => escaped = false,
                '\\' if quoted => escaped = true,
                '"' => quoted = !quoted,
                '(' if !quoted => depth += 1,
                ')' if !quoted && depth == 0 => return at,
                ')' if !quoted => depth -= 1,
                _ => {}
            }
        }
        rest.len()
    }

    /// The arguments of every `log` macro call in `text`, up to its tests. A checkout on
    /// Windows may end its lines in CRLF.
    fn log_calls(text: &str) -> Vec<&str> {
        let tests = ["#[cfg(test)]\nmod tests", "#[cfg(test)]\r\nmod tests"];
        let end = tests.iter().filter_map(|t| text.find(t)).min();
        let code = &text[..end.unwrap_or(text.len())];
        let mut found = Vec::new();
        for (at, _) in code.match_indices("log::") {
            let Some((name, rest)) = code[at + 5..].split_once("!(") else {
                break;
            };
            if ["error", "warn", "info", "debug", "trace", "log"].contains(&name) {
                found.push(&rest[..closed(rest)]);
            }
        }
        found
    }

    #[test]
    fn every_log_call_of_the_app_names_its_event() {
        let here = concat!(env!("CARGO_MANIFEST_DIR"), "/src");
        let app = concat!(env!("CARGO_MANIFEST_DIR"), "/../src");
        let examples = concat!(env!("CARGO_MANIFEST_DIR"), "/examples");
        let part = |p: &str| {
            p.starts_with(|c: char| c.is_ascii_lowercase())
                && p.bytes()
                    .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
        };
        let named = |call: &str| {
            call.split_once("event = ").is_some_and(|(_, event)| {
                // early.rs says what start.rs noted, names and all.
                event.starts_with("*event")
                    || event.strip_prefix("\"klepsydra.").is_some_and(|name| {
                        let name = name.split('"').next().unwrap();
                        name.contains('.') && name.split('.').all(part)
                    })
            })
        };
        let planted = r#"log::info!("a) {}", f(1)); log::warn!(event = "klepsydra.a.b"; "c");
            log::warn!(event = "Bad.Name"; "d");"#;
        let told: Vec<bool> = log_calls(planted).into_iter().map(named).collect();
        assert_eq!(told, [false, true, false]);
        for eol in ["\n", "\r\n"] {
            let file = [
                "log::info!(1);",
                "#[cfg(test)]",
                "mod tests {",
                "log::info!(2);",
            ];
            assert_eq!(
                log_calls(&file.join(eol)),
                ["1"],
                "a file's tests are left out"
            );
        }
        let (mut calls, mut unnamed) = (0, Vec::new());
        for dir in [here, app, examples] {
            for file in std::fs::read_dir(dir).unwrap() {
                let path = file.unwrap().path();
                if path.extension().is_none_or(|e| e != "rs") {
                    continue;
                }
                let text = std::fs::read_to_string(&path).unwrap();
                for call in log_calls(&text) {
                    calls += 1;
                    if !named(call) {
                        unnamed.push(format!("{}: {call}", path.display()));
                    }
                }
            }
        }
        assert!(calls > 70, "the search found only {calls} calls");
        assert!(
            unnamed.is_empty(),
            "no event = \"klepsydra.AREA.WHAT\": {unnamed:#?}"
        );
    }

    #[test]
    fn a_terminal_line_is_plain() {
        let kv: &[(&str, Kv)] = &[
            ("event", Kv::from("klepsydra.phone.serving")),
            ("session_id", Kv::from("abc")),
            ("why", Kv::from("two words")),
            ("n", Kv::from(3)),
        ];
        let msg = format_args!("phone: wall serving on 127.0.0.1:8318\nINFO  forged");
        let record = Record::builder()
            .level(Level::Info)
            .target("klepsydra::phone")
            .key_values(&kv)
            .args(msg)
            .build();
        assert_eq!(
            plain_line(&msg, &record),
            "INFO  klepsydra::phone: phone: wall serving on 127.0.0.1:8318\\nINFO  forged \
             event=klepsydra.phone.serving session_id=abc why=\"two words\" n=3"
        );
    }

    #[test]
    fn a_terminal_line_hides_a_token_in_its_message_and_values() {
        let token = concat!("ghp", "_EXAMPLE1EXAMPLE1EXAMPLE1EXAMPLE1abcd");
        let kv: &[(&str, Kv)] = &[("why", Kv::from(token))];
        let msg = format_args!("refused {token}, stop");
        let record = Record::builder()
            .level(Level::Warn)
            .target("klepsydra::phone")
            .key_values(&kv)
            .args(msg)
            .build();
        let line = plain_line(&msg, &record);
        assert!(line.contains("refused [masked], stop"), "{line}");
        assert!(line.ends_with("why=[masked]"), "{line}");
    }

    #[test]
    fn the_level_is_info_unless_the_variable_names_another() {
        assert_eq!(level(None), Ok(LevelFilter::Info));
        assert_eq!(level(Some("")), Ok(LevelFilter::Info));
        assert_eq!(level(Some("  ")), Ok(LevelFilter::Info));
        for (v, l) in [
            ("debug", LevelFilter::Debug),
            ("DEBUG", LevelFilter::Debug),
            (" warn ", LevelFilter::Warn),
            ("error", LevelFilter::Error),
            ("trace", LevelFilter::Trace),
            ("info", LevelFilter::Info),
        ] {
            assert_eq!(level(Some(v)), Ok(l), "{v}");
        }
    }

    #[test]
    fn an_unknown_level_is_refused_by_name() {
        for bad in ["verbose", "off", "warning", "2"] {
            let e = level(Some(bad)).unwrap_err();
            assert!(e.contains(&format!("{bad:?}")), "{e}");
            assert!(
                e.contains("error, warn, info, debug, trace") && e.ends_with("info"),
                "{e}"
            );
        }
    }

    #[test]
    fn stderr_lets_through_only_its_level_and_above() {
        let s = Stderr(LevelFilter::Warn);
        let m = |l| Metadata::builder().level(l).build();
        assert!(s.enabled(&m(Level::Error)) && s.enabled(&m(Level::Warn)));
        assert!(!s.enabled(&m(Level::Info)) && !s.enabled(&m(Level::Debug)));
    }
}
