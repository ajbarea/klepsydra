//! What a board of Escape costs to make, and what the boards are like:
//! `cargo run --release -p klepsydra-fleet --example escapecost [boards]`.

#![expect(
    clippy::print_stdout,
    reason = "a measurement tool: its report is its output"
)]

use klepsydra_fleet::escape::{board, Size};
use std::time::Instant;

fn main() {
    let many: u32 = std::env::args()
        .nth(1)
        .and_then(|n| n.parse().ok())
        .unwrap_or(1000);
    println!(
        "{:8}{:>12}{:>12}{:>10}{:>10}{:>10}{:>8}",
        "size", "ms median", "ms most", "streams", "go first", "chain", "full"
    );
    for size in Size::ALL {
        let mut rows: Vec<(f64, usize, usize, usize, usize)> = (0..many)
            .map(|n| {
                let from = Instant::now();
                let b = board(size, n);
                let took = from.elapsed().as_secs_f64() * 1e3;
                let full = b.streams.iter().map(Vec::len).sum::<usize>() * 100 / (b.side * b.side);
                (took, b.streams.len(), b.hard.first, b.hard.chain, full)
            })
            .collect();
        let mut mid = |key: fn(&(f64, usize, usize, usize, usize)) -> f64| {
            rows.sort_by(|a, b| key(a).total_cmp(&key(b)));
            (key(&rows[rows.len() / 2]), key(&rows[rows.len() - 1]))
        };
        let (ms, most) = mid(|r| r.0);
        let (streams, first, chain, full) = (
            mid(|r| r.1 as f64).0,
            mid(|r| r.2 as f64).0,
            mid(|r| r.3 as f64).0,
            mid(|r| r.4 as f64).0,
        );
        println!(
            "{:8}{ms:>12.2}{most:>12.2}{streams:>10}{first:>10}{chain:>10}{full:>7}%",
            format!("{size:?}")
        );
    }
}
