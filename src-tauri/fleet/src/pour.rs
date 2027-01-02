//! Pour, the first game of the hidden box (#1000): its boards and its solver.
//!
//! A board is some full jars of mixed liquids and two empty ones. A pour moves
//! the whole top run of one liquid, as much as fits, onto the same liquid or
//! into an empty jar. It is solved when every jar is empty or full of one
//! liquid.
//!
//! A board is dealt at random and then solved, and one with no answer is
//! thrown away. It is never made by pouring backwards from the answer: many
//! pours cannot be taken back, so every step would need its own check.
//! Whether a board can be solved is NP-complete in general (Ito et al., arXiv
//! 2202.09495); these are small enough to search to the end.

use std::collections::HashSet;

use serde::Serialize;

use crate::dice::Dice;

/// Units in a full jar.
pub const CAP: usize = 4;
/// Empty jars on a dealt board.
const SPARE: usize = 2;
/// The most jars a board may have: the largest size and its spares.
const MOST: usize = 10;

/// One jar: four bits a unit, the bottom one lowest, 0 for no liquid.
type Jar = u16;
type Jars = [Jar; MOST];

fn units(jar: Jar) -> usize {
    CAP - jar.leading_zeros() as usize / 4
}

/// The liquid on top; 0 for an empty jar.
fn top(jar: Jar) -> Jar {
    match units(jar) {
        0 => 0,
        n => jar >> (4 * (n - 1)) & 0xF,
    }
}

/// How many units of the top liquid stand together.
fn run(jar: Jar) -> usize {
    let (n, liquid) = (units(jar), top(jar));
    (0..n)
        .rev()
        .take_while(|&i| jar >> (4 * i) & 0xF == liquid)
        .count()
}

/// Whether the jar is full of one liquid, and so out of play.
fn done(jar: Jar) -> bool {
    run(jar) == CAP
}

/// How many units a pour from `a` to `b` moves; 0 when it is no pour.
fn fits(a: Jar, b: Jar) -> usize {
    if a == 0 || done(a) || (b != 0 && top(a) != top(b)) {
        return 0;
    }
    run(a).min(CAP - units(b))
}

fn poured(mut jars: Jars, from: usize, to: usize) -> Jars {
    let (a, b) = (jars[from], jars[to]);
    let (n, liquid) = (fits(a, b), top(a));
    for _ in 0..n {
        jars[from] &= !(0xF << (4 * (units(jars[from]) - 1)));
        jars[to] |= liquid << (4 * units(jars[to]));
    }
    jars
}

fn solved(jars: &Jars) -> bool {
    jars.iter().all(|&j| j == 0 || done(j))
}

/// Runs of one liquid, all jars together.
fn runs(jars: &Jars) -> usize {
    let in_jar = |j: Jar| {
        (0..units(j))
            .filter(|&i| i == 0 || j >> (4 * i) & 0xF != j >> (4 * (i - 1)) & 0xF)
            .count()
    };
    jars.iter().map(|&j| in_jar(j)).sum()
}

/// The pours worth a look from `jars`, as (from, to). Left out, since they lead
/// nowhere new: any empty jar but the first, and moving all of a jar's one
/// liquid into an empty jar.
fn pours(jars: &Jars, n: usize) -> impl Iterator<Item = (usize, usize)> + '_ {
    let spare = jars[..n].iter().position(|&j| j == 0);
    (0..n)
        .flat_map(move |a| (0..n).map(move |b| (a, b)))
        .filter(move |&(a, b)| {
            a != b
                && fits(jars[a], jars[b]) > 0
                && (jars[b] != 0 || (Some(b) == spare && run(jars[a]) < units(jars[a])))
        })
}

/// What a search came to.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Answer {
    /// A shortest way to solve it, each pour as (from, to).
    Way(Vec<(usize, usize)>),
    /// Every board that can be reached was looked at: there is no way.
    None,
    /// The search gave up at its limit; nothing is known.
    Unknown,
}

struct Node {
    jars: Jars,
    before: u32,
    pour: (u8, u8),
}

/// A shortest answer to the first `n` of `jars`. It gives up at the `limit`-th
/// board that is not solved, even if that is the last there is.
///
/// This is A* where the least a board still needs is its runs beyond one a
/// liquid, since a pour ends one run at the most. A pour that ends one keeps
/// the estimate of the whole way as it was, any other adds one to it, so two
/// stacks do for a queue: boards on the present estimate and on the next.
fn search(jars: Jars, n: usize, limit: usize) -> (Answer, usize) {
    let mut nodes = vec![Node {
        jars,
        before: u32::MAX,
        pour: (0, 0),
    }];
    let (mut now, mut next) = (vec![0u32], Vec::new());
    let mut seen = HashSet::new();
    loop {
        let Some(at) = now.pop() else {
            if next.is_empty() {
                return (Answer::None, seen.len());
            }
            std::mem::swap(&mut now, &mut next);
            continue;
        };
        let here = nodes[at as usize].jars;
        // Which jar stands where changes nothing.
        let mut key = here;
        key.sort_unstable();
        if !seen.insert(key) {
            continue;
        }
        if solved(&here) {
            return (Answer::Way(way(&nodes, at)), seen.len());
        }
        if seen.len() >= limit {
            return (Answer::Unknown, seen.len());
        }
        let was = runs(&here);
        for (a, b) in pours(&here, n) {
            let jars = poured(here, a, b);
            let to = if runs(&jars) < was {
                &mut now
            } else {
                &mut next
            };
            to.push(nodes.len() as u32);
            nodes.push(Node {
                jars,
                before: at,
                pour: (a as u8, b as u8),
            });
        }
    }
}

fn way(nodes: &[Node], mut at: u32) -> Vec<(usize, usize)> {
    let mut out = Vec::new();
    while nodes[at as usize].before != u32::MAX {
        let node = &nodes[at as usize];
        out.push((node.pour.0 as usize, node.pour.1 as usize));
        at = node.before;
    }
    out.reverse();
    out
}

/// How many liquids a board mixes. The player picks it; nothing gets harder unasked.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Size {
    Small,
    Middle,
    Large,
}

impl Size {
    pub const ALL: [Size; 3] = [Size::Small, Size::Middle, Size::Large];

    pub fn liquids(self) -> usize {
        match self {
            Size::Small => 4,
            Size::Middle => 6,
            Size::Large => 8,
        }
    }
}

/// A board that has been solved.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Board {
    /// Each jar's liquids, 0 up, bottom first.
    pub jars: Vec<Vec<u8>>,
    /// Pours in a shortest answer. It is how hard the board is: of the three
    /// measures tried, it alone put the boards in the order the people who
    /// played them did (#1000).
    pub length: usize,
}

fn deal(size: Size, dice: &mut Dice) -> Jars {
    let full = size.liquids();
    let mut all: Vec<Jar> = (0..full * CAP).map(|i| (i / CAP + 1) as Jar).collect();
    dice.shuffle(&mut all);
    let mut jars = [0; MOST];
    for (jar, mix) in jars.iter_mut().zip(all.chunks(CAP)) {
        *jar = mix.iter().rev().fold(0, |j, &liquid| j << 4 | liquid);
    }
    jars
}

/// Boards looked at before a deal is given up for another. It bounds the time
/// a board takes: of the first 5,000 large numbers two pass over a deal
/// because of it, and 77 keep one that took more than half of it. So it is
/// part of what a number means, and any other limit, higher or lower, would
/// open other boards at some numbers.
const LIMIT: usize = 20_000;

/// Whether a fresh deal is worth solving: no jar is full of one liquid yet,
/// and two have the same one on top, so there is a first step to find.
fn fair(jars: &Jars) -> bool {
    let mut tops = 0u16;
    let twice = jars.iter().filter(|&&j| j != 0).any(|&j| {
        let bit = 1 << top(j);
        let known = tops & bit != 0;
        tops |= bit;
        known
    });
    twice && !jars.iter().any(|&j| done(j))
}

/// The boards a new player meets first, tiny and with one new idea each: equal
/// liquids join, an empty jar holds what is in the way, and which goes there
/// first matters.
const LESSONS: [&[&[u8]]; 3] = [
    &[&[0, 0], &[0, 0]],
    &[&[0, 0, 1, 1], &[1, 1, 0, 0], &[]],
    &[&[2, 0, 0, 1], &[1, 2, 2, 0], &[1, 1, 0, 2], &[]],
];

/// Lesson `n`, counted from 0; `None` when there are no more.
pub fn lesson(n: usize) -> Option<Board> {
    let jars: Vec<Vec<u8>> = LESSONS.get(n)?.iter().map(|j| j.to_vec()).collect();
    let packed = pack(&jars).ok()?;
    match search(packed, jars.len(), LIMIT).0 {
        Answer::Way(way) => Some(Board {
            jars,
            length: way.len(),
        }),
        _ => None,
    }
}

/// Board `number` of `size`: the same number gives the same board, always.
pub fn board(size: Size, number: u32) -> Board {
    made(size, number).0
}

/// Board `number` of `size`, a shortest answer to it, and how many boards the solver looked at.
fn made(size: Size, number: u32) -> (Board, Vec<(usize, usize)>, usize) {
    let n = size.liquids() + SPARE;
    let mut dice = Dice(u64::from(number) << 8 | size.liquids() as u64);
    let mut looked = 0;
    loop {
        let jars = deal(size, &mut dice);
        if !fair(&jars) {
            continue;
        }
        let (answer, seen) = search(jars, n, LIMIT);
        looked += seen;
        if let Answer::Way(way) = answer {
            let board = Board {
                jars: jars[..n].iter().map(|&j| liquids(j)).collect(),
                length: way.len(),
            };
            return (board, way, looked);
        }
    }
}

fn liquids(jar: Jar) -> Vec<u8> {
    (0..units(jar))
        .map(|i| (jar >> (4 * i) & 0xF) as u8 - 1)
        .collect()
}

/// Fails on jars no board has: they may come from a page.
fn pack(jars: &[Vec<u8>]) -> Result<Jars, String> {
    if jars.len() > MOST {
        return Err(format!("{} jars, at most {MOST}", jars.len()));
    }
    let mut packed = [0; MOST];
    for (to, jar) in packed.iter_mut().zip(jars) {
        if jar.len() > CAP {
            return Err(format!("{} units in a jar of {CAP}", jar.len()));
        }
        for &liquid in jar.iter().rev() {
            if usize::from(liquid) >= Size::Large.liquids() {
                return Err(format!("no liquid {liquid}"));
            }
            *to = *to << 4 | (Jar::from(liquid) + 1);
        }
    }
    Ok(packed)
}

/// A shortest answer from `jars` as they stand, bottom first, or that there is
/// none; `limit` as in `search`.
pub fn answer(jars: &[Vec<u8>], limit: usize) -> Result<Answer, String> {
    Ok(search(pack(jars)?, jars.len(), limit).0)
}

/// A board as the page asks for it: `size` "small", "middle", "large" or
/// "lesson", which has only its first few numbers. `None` for any other.
pub fn asked(size: &str, number: u32) -> Option<Board> {
    let size = match size {
        "small" => Size::Small,
        "middle" => Size::Middle,
        "large" => Size::Large,
        "lesson" => return lesson(number as usize),
        _ => return None,
    };
    Some(board(size, number))
}

/// Boards a hint may look at: more than any it was seen to need (the longest
/// took 36 ms). It bounds what an address can ask the phone server for, as
/// does the rule that the jars hold a real board's liquids: made-up jars that
/// no board has kept the server busy six times as long.
const HINT_LIMIT: usize = 60_000;

/// The page's question what to pour, `jars` as "0011-1100-", bottom first: a
/// shortest way, or `None` when there is none.
pub fn hint(jars: &str) -> Result<Option<Vec<(usize, usize)>>, String> {
    let unit = |c: char| {
        c.to_digit(10)
            .map(|d| d as u8)
            .ok_or(format!("no liquid {c}"))
    };
    let jars: Vec<Vec<u8>> = jars
        .split('-')
        .take(MOST + 1)
        .map(|j| j.chars().take(CAP + 1).map(unit).collect())
        .collect::<Result<_, _>>()?;
    let of = |liquid| jars.iter().flatten().filter(|&&u| u == liquid).count();
    if (0..Size::Large.liquids() as u8).any(|liquid| !matches!(of(liquid), 0 | CAP)) {
        return Err("no board has these liquids".into());
    }
    match answer(&jars, HINT_LIMIT)? {
        Answer::Way(way) => Ok(Some(way)),
        Answer::None => Ok(None),
        Answer::Unknown => Err("too many ways to look at".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::VecDeque;

    #[test]
    fn a_page_asks_in_words() {
        assert_eq!(asked("large", 7), Some(board(Size::Large, 7)));
        assert_eq!(asked("lesson", 1), lesson(1));
        assert_eq!(asked("lesson", 3), None);
        assert_eq!(asked("huge", 1), None);
        let json = serde_json::to_value(asked("lesson", 0)).unwrap();
        assert_eq!(
            json,
            serde_json::json!({"jars": [[0, 0], [0, 0]], "length": 1})
        );
        assert_eq!(hint("0011-1100-").map(|w| w.map(|w| w.len())), Ok(Some(3)));
        assert_eq!(hint("0001-1110"), Ok(None));
        for bad in ["8", "a", "00000", "0-0-0-0-0-0-0-0-0-0-0", "0 ", "é"] {
            assert!(hint(bad).is_err(), "{bad}");
        }
    }

    type Plain = Vec<Vec<u8>>;

    /// The rules once more, in the plainest way: what the packed ones are held to.
    fn plain_pour(jars: &Plain, a: usize, b: usize) -> Option<Plain> {
        let whole = |j: &Vec<u8>| j.len() == CAP && j.iter().all(|c| *c == j[0]);
        if a == b || jars[a].is_empty() || whole(&jars[a]) {
            return None;
        }
        let mut out = jars.clone();
        let liquid = *jars[a].last()?;
        while out[a].last() == Some(&liquid)
            && out[b].len() < CAP
            && out[b].last().is_none_or(|c| *c == liquid)
        {
            out[a].pop();
            out[b].push(liquid);
        }
        (out != *jars).then_some(out)
    }

    fn plain_solved(jars: &Plain) -> bool {
        jars.iter()
            .all(|j| j.is_empty() || (j.len() == CAP && j.iter().all(|c| *c == j[0])))
    }

    /// The length of a shortest answer by trying every pour, breadth first.
    fn plain_length(start: &Plain) -> Option<usize> {
        let mut seen = HashSet::from([start.clone()]);
        let mut queue = VecDeque::from([(start.clone(), 0)]);
        while let Some((jars, far)) = queue.pop_front() {
            if plain_solved(&jars) {
                return Some(far);
            }
            for a in 0..jars.len() {
                for b in 0..jars.len() {
                    if let Some(next) = plain_pour(&jars, a, b) {
                        // Every jar in its own place: no shortcut of the real search is in here.
                        if seen.insert(next.clone()) {
                            queue.push_back((next, far + 1));
                        }
                    }
                }
            }
        }
        None
    }

    fn replay(start: &Plain, way: &[(usize, usize)]) -> Plain {
        way.iter().fold(start.clone(), |jars, &(a, b)| {
            plain_pour(&jars, a, b).unwrap_or_else(|| panic!("no pour from {a} to {b} in {jars:?}"))
        })
    }

    #[test]
    fn a_pour_moves_the_whole_top_run_as_much_as_fits() {
        // (from, to, units moved)
        for (a, b, n) in [
            (0x0000, 0x0001, 0), // nothing in it
            (0x0001, 0x0000, 1),
            (0x0211, 0x0002, 1), // the same on top
            (0x0211, 0x0001, 0), // another on top
            (0x2221, 0x0000, 3), // the whole run
            (0x2221, 0x0332, 0),
            (0x2221, 0x0021, 2), // only two fit
            (0x2221, 0x0211, 1),
            (0x0002, 0x2111, 0), // full
            (0x2222, 0x0000, 0), // solved, out of play
            (0x0222, 0x0002, 3),
        ] {
            assert_eq!(fits(a, b), n, "{a:04x} to {b:04x}");
        }
    }

    #[test]
    fn the_packed_rules_and_the_plain_ones_make_the_same_pours() {
        let mut dice = Dice(7);
        for _ in 0..20_000 {
            let jar = |dice: &mut Dice| -> Vec<u8> {
                (0..dice.under(CAP + 1))
                    .map(|_| dice.under(3) as u8)
                    .collect()
            };
            let plain = vec![jar(&mut dice), jar(&mut dice)];
            let packed = pack(&plain).unwrap();
            let after = poured(packed, 0, 1);
            let want = plain_pour(&plain, 0, 1);
            assert_eq!(fits(packed[0], packed[1]) > 0, want.is_some(), "{plain:?}");
            let now: Plain = after[..2].iter().map(|&j| liquids(j)).collect();
            assert_eq!(now, want.unwrap_or(plain));
        }
    }

    /// Boards of three liquids, small enough to try everything: some just
    /// dealt, some in the middle of a game, with one jar to spare or two.
    #[test]
    fn the_search_finds_what_trying_every_pour_finds() {
        let mut dice = Dice(1000);
        let (mut stuck, mut found) = (0, 0);
        for round in 0..400 {
            let mut all: Vec<u8> = (0..3 * CAP).map(|i| (i / CAP) as u8).collect();
            for i in (1..all.len()).rev() {
                all.swap(i, dice.under(i + 1));
            }
            let mut jars: Plain = all.chunks(CAP).map(<[u8]>::to_vec).collect();
            jars.resize(4 + round % 2, Vec::new());
            for _ in 0..dice.under(6) {
                let (a, b) = (dice.under(jars.len()), dice.under(jars.len()));
                jars = plain_pour(&jars, a, b).unwrap_or(jars);
            }
            let real = answer(&jars, usize::MAX).unwrap();
            match (plain_length(&jars), &real) {
                (None, Answer::None) => stuck += 1,
                (Some(n), Answer::Way(way)) => {
                    found += 1;
                    assert_eq!(way.len(), n, "{jars:?}");
                    assert!(plain_solved(&replay(&jars, way)), "{jars:?}");
                }
                (plain, _) => panic!("{jars:?}: {plain:?} by trying, {real:?} by the search"),
            }
        }
        assert!(stuck > 20 && found > 200, "{stuck} stuck, {found} found");
    }

    /// The one that matters: whatever number a board opens from, it can be
    /// solved, by an answer the plain rules agree with.
    fn all_solvable(size: Size, numbers: u32) {
        for number in (0..numbers).chain([u32::MAX]) {
            let (board, way, looked) = made(size, number);
            let kinds = size.liquids();
            assert_eq!(board.jars.len(), kinds + SPARE);
            let mut count = vec![0; kinds];
            for &c in board.jars.iter().flatten() {
                count[usize::from(c)] += 1;
            }
            assert_eq!(count, vec![CAP; kinds], "{size:?} {number}");
            let whole = |j: &&Vec<u8>| j.len() == CAP && j.iter().all(|c| *c == j[0]);
            assert_eq!(board.jars.iter().find(whole), None, "{size:?} {number}");
            let tops: HashSet<u8> = board
                .jars
                .iter()
                .filter_map(|j| j.last().copied())
                .collect();
            assert!(
                tops.len() < kinds,
                "{size:?} {number}: no two tops are equal"
            );
            assert!(
                plain_solved(&replay(&board.jars, &way)),
                "{size:?} {number}"
            );
            assert_eq!(way.len(), board.length);
            // What a board costs to make, counted and not timed: a clock would judge the machine.
            assert!(looked <= LIMIT, "{size:?} {number}: {looked} looked at");
        }
    }

    #[test]
    fn no_small_board_is_unsolvable() {
        all_solvable(Size::Small, 600);
    }

    #[test]
    fn no_middle_board_is_unsolvable() {
        all_solvable(Size::Middle, 150);
    }

    #[test]
    fn no_large_board_is_unsolvable() {
        all_solvable(Size::Large, 30);
    }

    #[test]
    fn the_lessons_can_be_solved_and_grow() {
        let all: Vec<Board> = (0..).map_while(lesson).collect();
        let lengths: Vec<usize> = all.iter().map(|b| b.length).collect();
        assert_eq!(lengths, [1, 3, 7]);
        assert_eq!(all.len(), LESSONS.len());
    }

    #[test]
    fn a_board_that_cannot_be_solved_is_known_as_one() {
        // Every top differs and no jar is free.
        let shut = vec![vec![0, 0, 0, 1], vec![1, 1, 1, 0]];
        assert_eq!(answer(&shut, usize::MAX), Ok(Answer::None));
        let open = [shut, vec![vec![]]].concat();
        assert!(matches!(answer(&open, usize::MAX), Ok(Answer::Way(w)) if w.len() == 3));
        assert_eq!(answer(&open, 1), Ok(Answer::Unknown));
        let over = vec![vec![2, 2, 2, 2], vec![]];
        assert_eq!(answer(&over, usize::MAX), Ok(Answer::Way(vec![])));
        assert_eq!(answer(&[], usize::MAX), Ok(Answer::Way(vec![])));
    }

    #[test]
    fn the_search_gives_up_at_its_limit() {
        let lost = vec![vec![0, 0, 0, 1], vec![1, 1, 1, 0]];
        assert_eq!(
            answer(&lost, 1),
            Ok(Answer::Unknown),
            "the only board there is"
        );
        assert_eq!(answer(&lost, 2), Ok(Answer::None));
    }

    #[test]
    fn jars_no_board_has_are_refused() {
        let most = vec![vec![]; MOST];
        assert!(answer(&most, 10).is_ok());
        assert!(answer(&[most, vec![vec![]]].concat(), 10).is_err());
        assert!(answer(&[vec![0; CAP + 1]], 10).is_err());
        assert!(answer(&[vec![7]], 10).is_ok());
        assert!(answer(&[vec![8]], 10).is_err());
        assert!(answer(&[vec![255]], 10).is_err());
    }

    #[test]
    fn a_number_opens_the_same_board_for_ever() {
        // SplitMix64's published first values for the seed 1234567.
        let mut dice = Dice(1_234_567);
        assert_eq!(
            [dice.roll(), dice.roll(), dice.roll()],
            [
                6_457_827_717_110_365_317,
                3_203_168_211_198_807_973,
                9_817_491_932_198_370_423
            ]
        );
        assert_eq!(
            board(Size::Small, 1).jars,
            [
                vec![3, 0, 1, 0],
                vec![1, 1, 0, 2],
                vec![3, 0, 2, 2],
                vec![1, 3, 3, 2],
                vec![],
                vec![]
            ]
        );
        // The first two pass over a deal that a higher LIMIT would keep; the
        // third keeps one, 18,775 boards deep, that a lower one would give up.
        for (number, want) in [
            (175, "5123-1064-4347-6675-1724-7250-2001-3635--"),
            (3532, "6737-3052-4103-2651-6776-2514-2014-5430--"),
            (2875, "2525-3460-5323-7146-7350-7041-7612-0641--"),
        ] {
            let jars = board(Size::Large, number).jars;
            let words: Vec<String> = jars
                .iter()
                .map(|j| j.iter().map(u8::to_string).collect())
                .collect();
            assert_eq!(words.join("-"), want, "{number}");
        }
        assert_ne!(board(Size::Small, 1).jars, board(Size::Small, 2).jars);
        assert_ne!(
            board(Size::Middle, 1).jars[..4],
            board(Size::Small, 1).jars[..4]
        );
    }
}

#[cfg(test)]
mod daily {
    use super::*;
    use std::collections::HashMap;

    /// The numbers of the boards of year `y`, as the page has them: the date, 20270101.
    fn days(y: u32) -> impl Iterator<Item = u32> {
        let long = move |m: u32| match m {
            2 if y.is_multiple_of(4) => 29,
            2 => 28,
            4 | 6 | 9 | 11 => 30,
            _ => 31,
        };
        (1..=12).flat_map(move |m| (1..=long(m)).map(move |d| y * 10_000 + m * 100 + d))
    }

    /// Hashes a board's jars, which are numbers already: one multiplication.
    #[derive(Default)]
    struct Mix(u64);
    impl std::hash::Hasher for Mix {
        fn finish(&self) -> u64 {
            self.0
        }
        fn write(&mut self, _: &[u8]) {
            unreachable!("only a u128 is hashed");
        }
        fn write_u128(&mut self, v: u128) {
            let x = (v as u64 ^ (v >> 64) as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15);
            self.0 = x ^ (x >> 29);
        }
    }

    /// The fewest pours by trying every one there is, level by level: no
    /// estimate, and none of the pours the real search leaves out.
    fn by_trying(start: Jars, n: usize) -> Option<usize> {
        let key = |mut jars: Jars| {
            jars[..n].sort_unstable();
            jars[..n]
                .iter()
                .fold(0u128, |k, &j| k << 16 | u128::from(j))
        };
        type Seen = HashSet<u128, std::hash::BuildHasherDefault<Mix>>;
        let mut seen = Seen::from_iter([key(start)]);
        let mut level = vec![start];
        for far in 0.. {
            let mut next = Vec::new();
            for jars in level {
                if solved(&jars) {
                    return Some(far);
                }
                for a in 0..n {
                    for b in 0..n {
                        if a != b && fits(jars[a], jars[b]) > 0 {
                            let to = poured(jars, a, b);
                            if seen.insert(key(to)) {
                                next.push(to);
                            }
                        }
                    }
                }
            }
            if next.is_empty() {
                return None;
            }
            level = next;
        }
        unreachable!("the levels end")
    }

    /// The medals go by the fewest pours (#1314): were it wrong by one, a
    /// perfect solve would be called gold, or the best medal could not be had.
    fn year(y: u32) {
        let mut many = 0;
        for day in days(y) {
            let board = board(Size::Middle, day);
            let length = by_trying(pack(&board.jars).unwrap(), board.jars.len());
            assert_eq!(length, Some(board.length), "the board of {day}");
            many += 1;
        }
        assert_eq!(many, if y == 2028 { 366 } else { 365 });
    }

    /// One word for a board wherever its jars stand and whatever its liquids
    /// are called: the least of all its orders, each liquid named as it comes.
    fn plain(jars: &mut [Vec<u8>], at: usize) -> u128 {
        if at == jars.len() {
            let mut names = Vec::new();
            return jars.iter().flatten().fold(0, |word, liquid| {
                let name = names.iter().position(|n| n == liquid).unwrap_or_else(|| {
                    names.push(*liquid);
                    names.len() - 1
                });
                word << 4 | name as u128
            });
        }
        (at..jars.len())
            .map(|i| {
                jars.swap(at, i);
                let least = plain(jars, at + 1);
                jars.swap(at, i);
                least
            })
            .min()
            .unwrap()
    }

    /// The calendar keeps a year of them (#1313), so no day may be another
    /// one's board again.
    #[test]
    fn no_two_days_have_the_same_board() {
        let mut full = vec![vec![2, 3], vec![3, 2], vec![2, 2]];
        let mut same = vec![vec![1, 1], vec![7, 1], vec![1, 7]];
        assert_eq!(plain(&mut full, 0), plain(&mut same, 0));
        same[1][0] = 1;
        assert_ne!(plain(&mut full, 0), plain(&mut same, 0));
        let mut seen = HashMap::new();
        for day in (2026..=2030).flat_map(days) {
            let mut jars = board(Size::Middle, day).jars;
            jars.retain(|jar| !jar.is_empty());
            if let Some(other) = seen.insert(plain(&mut jars, 0), day) {
                panic!("{day} has the board of {other}");
            }
        }
        assert_eq!(seen.len(), 1826);
    }

    #[test]
    fn the_days_of_2026_have_no_shorter_answer() {
        year(2026);
    }

    #[test]
    fn the_days_of_2027_have_no_shorter_answer() {
        year(2027);
    }

    #[test]
    fn the_days_of_2028_have_no_shorter_answer() {
        year(2028);
    }

    #[test]
    fn the_days_of_2029_have_no_shorter_answer() {
        year(2029);
    }

    #[test]
    fn the_days_of_2030_have_no_shorter_answer() {
        year(2030);
    }
}
