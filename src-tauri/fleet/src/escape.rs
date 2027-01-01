//! Escape, the second game of the hidden box (#1000): its boards and what has
//! to go first.
//!
//! A board is full of bent streams. A tapped one runs out straight ahead of
//! its head, its body following, and leaves if no other stream lies between
//! its head and the edge. One stream is marked: free it, or empty the board.
//!
//! What must go before a stream is what lies in its way, what lies in the way
//! of those, and so on. Nothing else helps, so that set is the only shortest
//! answer and no search is needed. A board can be emptied when no stream is
//! in that set of its own, which is checked as each stream is laid. Leaving
//! only takes streams out of the others' sets, so no tap that works is ever a
//! mistake.

use serde::Serialize;

use crate::dice::Dice;

/// Streams, one bit each.
type Set = u128;
/// The most streams a board may have.
const MOST: usize = Set::BITS as usize;

fn each(mut set: Set) -> impl Iterator<Item = usize> {
    std::iter::from_fn(move || {
        (set != 0).then(|| {
            let i = set.trailing_zeros() as usize;
            set &= set - 1;
            i
        })
    })
}

/// How large a board is. The player picks it; nothing gets harder unasked.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Size {
    Small,
    Middle,
    Large,
}

impl Size {
    pub const ALL: [Size; 3] = [Size::Small, Size::Middle, Size::Large];

    /// Squares along each side.
    pub fn side(self) -> usize {
        match self {
            Size::Small => 7,
            Size::Middle => 10,
            Size::Large => 13,
        }
    }
}

/// A board as the page draws it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Board {
    /// Squares along each side.
    pub side: usize,
    /// Each stream's squares, its head first, counted along the rows from the
    /// top left.
    pub streams: Vec<Vec<usize>>,
    /// The stream to free.
    pub marked: usize,
    #[serde(flatten)]
    pub hard: Hard,
}

/// How hard the marked stream is to free, two ways; the players' order says which one tells.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize)]
pub struct Hard {
    /// The longest chain of streams that each wait for the next.
    pub chain: usize,
    /// Streams that have to go first.
    pub first: usize,
}

/// A board while it is made.
struct Bed {
    side: usize,
    /// The stream on each square.
    on: Vec<Option<u8>>,
    /// The streams whose way out crosses each square.
    past: Vec<Set>,
    streams: Vec<Vec<usize>>,
    /// The streams in each one's way.
    before: Vec<Set>,
}

/// The square one step from `at` in direction `way` (up, right, down, left); none over the edge.
fn step(side: usize, at: usize, way: usize) -> Option<usize> {
    let (x, y) = (at % side, at / side);
    match way {
        0 => (y > 0).then(|| at - side),
        1 => (x + 1 < side).then(|| at + 1),
        2 => (y + 1 < side).then(|| at + side),
        _ => (x > 0).then(|| at - 1),
    }
}

/// The squares between a stream's head and the edge.
fn way_out(side: usize, stream: &[usize]) -> Vec<usize> {
    let (head, neck) = (stream[0], stream[1]);
    let Some(way) = (0..4).find(|&w| step(side, neck, w) == Some(head)) else {
        return Vec::new();
    };
    std::iter::successors(step(side, head, way), |&at| step(side, at, way)).collect()
}

impl Bed {
    fn new(side: usize) -> Self {
        Bed {
            side,
            on: vec![None; side * side],
            past: vec![0; side * side],
            streams: Vec::new(),
            before: Vec::new(),
        }
    }

    /// Every stream that has to go before those in `set`, and those themselves.
    fn all_before(&self, set: Set) -> Set {
        let (mut all, mut new) = (set, set);
        while new != 0 {
            let next = each(new).fold(0, |s, i| s | self.before[i]);
            new = next & !all;
            all |= next;
        }
        all
    }

    /// Lay `stream`, head first, unless it would cross its own way out or make
    /// streams that wait for each other.
    fn lay(&mut self, stream: Vec<usize>) -> bool {
        let out = way_out(self.side, &stream);
        if self.streams.len() == MOST || out.iter().any(|at| stream.contains(at)) {
            return false;
        }
        let ahead = out
            .iter()
            .filter_map(|&at| self.on[at])
            .fold(0, |s, i| s | 1 << i);
        let behind = stream.iter().fold(0, |s, &at| s | self.past[at]);
        if self.all_before(ahead) & behind != 0 {
            return false;
        }
        let me = self.streams.len();
        for &at in &stream {
            self.on[at] = Some(me as u8);
        }
        for at in out {
            self.past[at] |= 1 << me;
        }
        for i in each(behind) {
            self.before[i] |= 1 << me;
        }
        self.before.push(ahead);
        self.streams.push(stream);
        true
    }

    /// A walk over free squares from `at`, up to `most` long, that likes to go straight.
    fn walk(&self, at: usize, most: usize, dice: &mut Dice) -> Vec<usize> {
        let mut path = vec![at];
        let mut way = dice.under(4);
        while path.len() < most {
            let end = path[path.len() - 1];
            let mut ways = [way, (way + 1) % 4, (way + 3) % 4, (way + 2) % 4];
            if dice.under(3) == 0 {
                ways.swap(0, 1);
            }
            if dice.under(2) == 0 {
                ways.swap(1, 2);
            }
            let free = |&w: &usize| {
                step(self.side, end, w)
                    .filter(|&to| self.on[to].is_none() && !path.contains(&to))
                    .map(|to| (w, to))
            };
            let Some((w, to)) = ways.iter().find_map(free) else {
                break;
            };
            way = w;
            path.push(to);
        }
        path
    }

    /// Fill the board: long streams first, then what fits between them.
    fn fill(&mut self, dice: &mut Dice) {
        let mut squares: Vec<usize> = (0..self.side * self.side).collect();
        for (least, most) in [(self.side / 2 + 1, self.side + 3), (4, 7), (3, 4), (2, 3)] {
            dice.shuffle(&mut squares);
            for &at in &squares {
                if self.on[at].is_some() {
                    continue;
                }
                let mut path = self.walk(at, most, dice);
                if path.len() < least {
                    continue;
                }
                // The head goes where more is in its way; either end, if the first cannot be.
                let waits = |p: &[usize]| {
                    let out = way_out(self.side, p);
                    out.iter().filter(|&&at| self.on[at].is_some()).count()
                };
                let mut back = path.clone();
                back.reverse();
                if waits(&back) > waits(&path) {
                    std::mem::swap(&mut path, &mut back);
                }
                if !self.lay(path) {
                    self.lay(back);
                }
            }
        }
    }

    /// How hard each stream is to free.
    fn hard(&self) -> Vec<Hard> {
        fn chain(before: &[Set], i: usize, known: &mut [Option<usize>]) -> usize {
            if let Some(n) = known[i] {
                return n;
            }
            let n = each(before[i])
                .map(|j| chain(before, j, known) + 1)
                .max()
                .unwrap_or(0);
            known[i] = Some(n);
            n
        }
        let mut known = vec![None; self.streams.len()];
        (0..self.streams.len())
            .map(|i| Hard {
                chain: chain(&self.before, i, &mut known),
                first: self.all_before(1 << i).count_ones() as usize - 1,
            })
            .collect()
    }

    /// The board with the stream marked that waits for the longest chain, of
    /// those that leave a third of the others alone: which have to go is what
    /// there is to find out, and when nearly all do there is nothing to find.
    fn done(self) -> Board {
        let hard = self.hard();
        let marked = (0..hard.len())
            .rev()
            .max_by_key(|&i| (hard[i].first * 3 <= hard.len() * 2, hard[i]))
            .expect("a board has streams");
        Board {
            side: self.side,
            streams: self.streams,
            marked,
            hard: hard[marked],
        }
    }
}

/// Boards filled for one number, of which the most tangled is kept: streams
/// laid at random alone make dull boards. It is part of what a number means.
const TRIES: usize = 12;

/// The boards a new player meets first, one new idea each: a stream runs the
/// way its head points; one in the way goes first; and so does the one in its
/// way, while two that are in nobody's way can stay.
const LESSONS: [(usize, &[&[usize]]); 3] = [
    (4, &[&[6, 5, 9]]),
    (4, &[&[5, 9, 13], &[2, 1, 0]]),
    (
        5,
        &[
            &[12, 17, 16],
            &[8, 7, 6, 5],
            &[4, 9, 14, 19],
            &[20, 21, 22],
            &[23, 18, 13],
        ],
    ),
];

/// Lesson `n`, counted from 0; `None` when there are no more.
pub fn lesson(n: usize) -> Option<Board> {
    let (side, streams) = LESSONS.get(n)?;
    let mut bed = Bed::new(*side);
    for s in *streams {
        assert!(bed.lay(s.to_vec()), "lesson {n} has no way out");
    }
    Some(bed.done())
}

/// Board `number` of `size`: the same number gives the same board, always.
pub fn board(size: Size, number: u32) -> Board {
    let mut dice = Dice(u64::from(number) << 8 | 0x80 | size.side() as u64);
    let made = |_| {
        let mut bed = Bed::new(size.side());
        bed.fill(&mut dice);
        bed.done()
    };
    let mut boards: Vec<Board> = (0..TRIES).map(made).collect();
    let best = (0..TRIES)
        .rev()
        .max_by_key(|&i| boards[i].hard)
        .unwrap_or(0);
    boards.swap_remove(best)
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

#[cfg(test)]
mod tests {
    use super::*;

    /// The board as its rules say, with no set and no shortcut: which streams
    /// left on it can leave, seen by walking from each head to the edge.
    struct Plain<'a>(&'a Board, Vec<bool>);

    impl Plain<'_> {
        fn new(b: &Board) -> Plain<'_> {
            Plain(b, vec![true; b.streams.len()])
        }
        fn leaves(&self, i: usize) -> bool {
            let (n, s) = (self.0.side as isize, &self.0.streams[i]);
            let xy = |at: usize| (at as isize % n, at as isize / n);
            let ((hx, hy), (kx, ky)) = (xy(s[0]), xy(s[1]));
            let (dx, dy) = (hx - kx, hy - ky);
            assert_eq!(dx.abs() + dy.abs(), 1, "a head has its neck beside it");
            let (mut x, mut y) = (hx + dx, hy + dy);
            while (0..n).contains(&x) && (0..n).contains(&y) {
                let at = (y * n + x) as usize;
                let there = |(j, s): (usize, &Vec<usize>)| self.1[j] && s.contains(&at);
                if self.0.streams.iter().enumerate().any(there) {
                    return false;
                }
                (x, y) = (x + dx, y + dy);
            }
            true
        }
        fn free(&self) -> Vec<usize> {
            (0..self.1.len())
                .filter(|&i| self.1[i] && self.leaves(i))
                .collect()
        }
        /// Fewest taps that free `goal`, by trying every order.
        fn fewest(&self, goal: usize) -> Option<usize> {
            let mut seen = std::collections::HashSet::new();
            let mut line = std::collections::VecDeque::from([(self.1.clone(), 0)]);
            while let Some((left, taps)) = line.pop_front() {
                let at = Plain(self.0, left);
                for i in at.free() {
                    if i == goal {
                        return Some(taps + 1);
                    }
                    let mut next = at.1.clone();
                    next[i] = false;
                    if seen.insert(next.clone()) {
                        line.push_back((next, taps + 1));
                    }
                }
            }
            None
        }
    }

    fn some(per: u32) -> impl Iterator<Item = (Size, u32, Board)> {
        Size::ALL
            .into_iter()
            .flat_map(move |s| (0..per).map(move |n| (s, n, board(s, n))))
    }

    #[test]
    fn streams_are_whole_and_never_share_a_square() {
        for (size, n, b) in some(150) {
            let mut on = vec![false; b.side * b.side];
            for s in &b.streams {
                assert!(s.len() >= 2, "{size:?} {n}");
                for pair in s.windows(2) {
                    let next = (0..4).any(|w| step(b.side, pair[0], w) == Some(pair[1]));
                    assert!(next, "{size:?} {n}: a gap");
                }
                for &at in s {
                    assert!(
                        !std::mem::replace(&mut on[at], true),
                        "{size:?} {n}: shared"
                    );
                }
            }
            let full = on.iter().filter(|&&o| o).count();
            assert!(
                full * 10 >= on.len() * 7,
                "{size:?} {n}: only {full} squares"
            );
        }
    }

    /// Any order at all empties any board, and frees the marked stream after
    /// at least as many as the board says.
    #[test]
    fn no_order_of_taps_gets_stuck() {
        for (size, n, b) in some(100) {
            for seed in 0..3 {
                let (mut dice, mut plain, mut gone) = (Dice(seed), Plain::new(&b), 0);
                while plain.1.contains(&true) {
                    let free = plain.free();
                    assert!(!free.is_empty(), "{size:?} {n}: stuck after {gone}");
                    let i = free[dice.under(free.len())];
                    assert!(i != b.marked || gone >= b.hard.first, "{size:?} {n}");
                    plain.1[i] = false;
                    gone += 1;
                }
            }
        }
    }

    /// The claim the game rests on, by trying every order on small beds: what
    /// must go first is the fewest there is, and a stream that leaves never
    /// makes any other harder to free, nor shuts one in that could leave.
    #[test]
    fn a_stream_that_leaves_never_makes_the_board_worse() {
        let mut taps = 0;
        for seed in 0..80 {
            let mut bed = Bed::new(5);
            bed.fill(&mut Dice(seed));
            let hard = bed.hard();
            let b = bed.done();
            let whole = Plain::new(&b);
            let before: Vec<_> = (0..b.streams.len()).map(|i| whole.fewest(i)).collect();
            for (i, h) in hard.iter().enumerate() {
                assert_eq!(before[i], Some(h.first + 1), "bed {seed}, stream {i}");
            }
            let could = whole.free();
            for &gone in &could {
                let mut left = Plain::new(&b);
                left.1[gone] = false;
                for i in (0..b.streams.len()).filter(|&i| i != gone) {
                    let now = left.fewest(i);
                    assert!(
                        now.is_some() && now <= before[i],
                        "bed {seed}: {gone} then {i}"
                    );
                    assert!(!could.contains(&i) || left.leaves(i));
                }
                taps += 1;
            }
        }
        assert!(taps > 100, "{taps} taps tried");
    }

    #[test]
    fn streams_that_would_wait_for_each_other_are_not_laid() {
        let mut bed = Bed::new(4);
        assert!(bed.lay(vec![1, 0]), "runs right along the top");
        assert!(!bed.lay(vec![2, 3]), "head to head with it");
        assert!(!bed.lay(vec![9, 8, 12, 13, 14, 10]), "across its own way");
        assert!(bed.lay(vec![3, 7]), "in its way, and free itself");
        assert_eq!(bed.before, [0b10, 0]);
    }

    #[test]
    fn a_page_asks_in_words() {
        assert_eq!(asked("small", 7), Some(board(Size::Small, 7)));
        assert_eq!(asked("huge", 7), None);
        let first: Vec<_> = (0..4).map(|n| asked("lesson", n).map(|b| b.hard)).collect();
        let hard = |n| Some(Hard { chain: n, first: n });
        assert_eq!(first, [hard(0), hard(1), hard(2), None]);
        assert_eq!(
            serde_json::to_value(lesson(1)).unwrap(),
            serde_json::json!({"side": 4, "streams": [[5, 9, 13], [2, 1, 0]], "marked": 0, "chain": 1, "first": 1})
        );
    }
}
