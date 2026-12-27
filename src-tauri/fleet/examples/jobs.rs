//! Read a queue file as the board does. `jobs FILE` prints counts alone, as a
//! queue file is private; `jobs -` reads a JSON list of texts and prints what
//! each parses to, to compare with fleet/queuefile.py.

use klepsydra_fleet::jobfile::{parse, Kind};
use std::io::{Read, Write};

fn main() -> std::io::Result<()> {
    let arg = std::env::args().nth(1).unwrap_or_default();
    let mut out = std::io::stdout().lock();
    if arg == "-" {
        let mut raw = String::new();
        std::io::stdin().read_to_string(&mut raw)?;
        let texts: Vec<String> = serde_json::from_str(&raw)?;
        let all: Vec<_> = texts.iter().map(|t| parse(t)).collect();
        return writeln!(out, "{}", serde_json::to_string(&all)?);
    }
    let text = std::fs::read_to_string(&arg)?;
    let p = parse(&text);
    let count = |f: &dyn Fn(&klepsydra_fleet::jobfile::Line) -> bool| {
        p.lines.iter().filter(|l| f(l)).count()
    };
    writeln!(
        out,
        "{} lines, {} sections, {} jobs, {} with a title, {} with a link of their own, {} with an agent, \
         {} plain text, {} with a note",
        text.lines().count(),
        p.sections.len(),
        count(&|l| l.kind == Kind::Job),
        count(&|l| l.title.is_some()),
        count(&|l| l.refs.iter().any(|r| r.own)),
        count(&|l| l.agents.is_some()),
        count(&|l| l.kind == Kind::Text),
        count(&|l| !l.notes.is_empty()),
    )
}
