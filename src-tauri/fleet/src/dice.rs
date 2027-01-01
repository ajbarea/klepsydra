//! The numbers the hidden box's boards are made from (#1000).

/// SplitMix64 (Steele, Lea and Flood, 2014), written out: a board's number has
/// to mean the same board in every version, which no crate's default promises.
pub struct Dice(pub u64);

impl Dice {
    pub fn roll(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let z = (self.0 ^ (self.0 >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        let z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }
    /// A number under `n`. For so small an `n` the lean of the high bits is under one in 2^58.
    pub fn under(&mut self, n: usize) -> usize {
        ((u128::from(self.roll()) * n as u128) >> 64) as usize
    }
    /// `all` in an order of its own.
    pub fn shuffle<T>(&mut self, all: &mut [T]) {
        for i in (1..all.len()).rev() {
            all.swap(i, self.under(i + 1));
        }
    }
}
