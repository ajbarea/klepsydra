//! The log lines of the records on stdin, for a check against the shared
//! writer: each line in is a JSON object with a `message` and, as one JSON
//! text, its `fields`, as a page sends them; each line out what the log file
//! would hold. `bench N` instead times one line.
//!
//! cargo run -p klepsydra-fleet --example logline < records.jsonl
use std::io::{BufRead, Write};
use std::time::Instant;

use klepsydra_fleet::logfmt::json_line;
use log::kv::Value as Kv;
use log::{Level, Record};

fn main() -> std::io::Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut out = std::io::stdout().lock();
    if let [word, n] = &args[..] {
        assert_eq!(word, "bench");
        return bench(n.parse().expect("a number of lines"), &mut out);
    }
    for given in std::io::stdin().lock().lines() {
        let given: serde_json::Value = serde_json::from_str(&given?).expect("a JSON object");
        let word = |k: &str| given[k].as_str().unwrap_or_default();
        let kv: &[(&str, &str)] = &[("fields", word("fields"))];
        let record = Record::builder().target("t").key_values(&kv).build();
        let message = word("message");
        writeln!(out, "{}", json_line(&format_args!("{message}"), &record))?;
    }
    Ok(())
}

/// Seven rounds of `n` lines of each kind; nanoseconds a line, the median and
/// the range.
fn bench(n: u32, out: &mut impl Write) -> std::io::Result<()> {
    let id = "0b1e5b4e-6f0e-4bbd-9d3c-2a7a1c0f9e11";
    let one: &[(&str, Kv)] = &[("session_id", id.into())];
    let jump: &[(&str, Kv)] = &[
        ("event", "klepsydra.jump.finished".into()),
        ("outcome", "success".into()),
        ("duration_ms", 420.123.into()),
        ("session_id", id.into()),
    ];
    let kinds: [(&str, &[(&str, Kv)]); 3] =
        [("no field", &[]), ("one field", one), ("a jump", jump)];
    for (name, kv) in kinds {
        let record = Record::builder()
            .level(Level::Info)
            .target("klepsydra::launch")
            .key_values(&kv)
            .build();
        let mut ns: Vec<f64> = (0..7)
            .map(|_| {
                let began = Instant::now();
                for i in 0..n {
                    let line = json_line(&format_args!("wsl jump: ok in {i} s"), &record);
                    std::hint::black_box(line);
                }
                began.elapsed().as_nanos() as f64 / f64::from(n)
            })
            .collect();
        ns.sort_by(f64::total_cmp);
        writeln!(
            out,
            "{name}: {:.0} ns ({:.0} to {:.0})",
            ns[3], ns[0], ns[6]
        )?;
    }
    Ok(())
}
