//! Reads a transcript the way the session view does and prints counts and
//! times, never a word of it: `cargo run -p klepsydra-fleet --example chat -- FILE [agy]`.

use klepsydra_fleet::chat::{older, Said, Shape};
use std::time::Instant;

fn main() {
    let mut args = std::env::args().skip(1);
    let path = args.next().expect("a transcript's path");
    let shape = Shape::of(args.next().as_deref()).expect("an engine whose file is read");
    let (mut before, mut calls, mut slowest) = (None, 0, 0);
    let (mut you, mut agent, mut tools) = (0, 0, 0);
    loop {
        let from = Instant::now();
        let page = older(path.as_ref(), shape, before).expect("the file reads");
        let ms = from.elapsed().as_millis();
        slowest = slowest.max(ms);
        calls += 1;
        if calls == 1 {
            println!("first piece: {} entries in {ms} ms", page.said.len());
        }
        for s in &page.said {
            match s {
                Said::You { .. } => you += 1,
                Said::Agent { .. } => agent += 1,
                Said::Tools { count } => tools += count,
            }
        }
        before = page.older;
        if before.is_none() {
            break;
        }
    }
    println!(
        "{calls} pieces, slowest {slowest} ms: {you} typed, {agent} answers, {tools} tool runs"
    );
}
