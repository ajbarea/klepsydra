//! What Pour's boards and hints cost, and how the boards spread over the three
//! measures of difficulty: `cargo run --release --example pourcost -- [boards]`

#![expect(
    clippy::print_stdout,
    reason = "a measurement tool: its report is its output"
)]

use std::time::Instant;

use klepsydra_fleet::pour::{answer, board, Answer, Size, CAP};

fn spread(name: &str, mut all: Vec<f64>) {
    if all.is_empty() {
        return;
    }
    all.sort_by(f64::total_cmp);
    let at = |share: f64| all[((all.len() - 1) as f64 * share) as usize];
    println!(
        "  {name:<22} least {:>7.2}  median {:>7.2}  95% {:>7.2}  99% {:>7.2}  most {:>7.2}",
        at(0.0),
        at(0.5),
        at(0.95),
        at(0.99),
        at(1.0)
    );
}

fn timed<T>(f: impl FnOnce() -> T) -> (T, f64) {
    let from = Instant::now();
    let out = f();
    (out, from.elapsed().as_secs_f64() * 1e3)
}

/// The board after `pours` pours by someone who takes any that can be made.
fn astray(mut jars: Vec<Vec<u8>>, pours: usize, mut dice: u32) -> Vec<Vec<u8>> {
    for _ in 0..pours {
        let whole = |j: &[u8]| j.len() == CAP && j.iter().all(|c| *c == j[0]);
        let mut can = vec![];
        for a in 0..jars.len() {
            for b in 0..jars.len() {
                let onto = jars[b].is_empty() || jars[a].last() == jars[b].last();
                if a != b && !jars[a].is_empty() && !whole(&jars[a]) && onto && jars[b].len() < CAP
                {
                    can.push((a, b));
                }
            }
        }
        if can.is_empty() {
            break;
        }
        dice = dice.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        let (a, b) = can[(dice >> 16) as usize % can.len()];
        let liquid = jars[a].last().copied();
        while jars[b].len() < CAP && jars[a].last().copied() == liquid {
            let unit = jars[a].pop();
            jars[b].extend(unit);
        }
    }
    jars
}

fn main() {
    let boards: u32 = std::env::args()
        .nth(1)
        .and_then(|n| n.parse().ok())
        .unwrap_or(1000);
    for size in Size::ALL {
        println!("{size:?}, {boards} boards");
        let (mut ms, mut length, mut wrong, mut stretch) = (vec![], vec![], vec![], vec![]);
        let (mut hint, mut lost) = (vec![], vec![]);
        for number in 0..boards {
            let (b, took) = timed(|| board(size, number));
            ms.push(took);
            length.push(b.hard.length as f64);
            wrong.push(b.hard.wrong_way as f64);
            stretch.push(b.hard.stretch as f64);
            assert!(
                matches!(answer(&b.jars, usize::MAX), Ok(Answer::Way(_))),
                "{size:?} {number} cannot be solved"
            );
            let jars = astray(b.jars, number as usize % 12, number); // 0 pours: the fresh board
            match timed(|| answer(&jars, usize::MAX)) {
                (Ok(Answer::None), took) => lost.push(took),
                (_, took) => hint.push(took),
            }
        }
        spread("time, ms", ms);
        spread("a hint, ms", hint);
        spread("knowing it is lost, ms", lost);
        spread("pours", length);
        spread("wrong-way pours", wrong);
        spread("pours in a row that finish no jar", stretch);
    }
}
