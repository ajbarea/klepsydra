//! The hidden box's boards and hints, for the wall's page (`src/fleet/games/`).
//! The engines are the fleet crate's (`pour.rs`, `escape.rs`); all answer in
//! milliseconds, off the window's thread.

use klepsydra_fleet::{escape, pour};

/// Board `number` of `size`; none past the last lesson.
#[tauri::command(async)]
pub fn pour_board(size: String, number: u32) -> Option<pour::Board> {
    pour::asked(&size, number)
}

/// A shortest way to solve `jars`, as (from, to) pours; none when there is no way.
#[tauri::command(async)]
pub fn pour_answer(jars: String) -> Result<Option<Vec<(usize, usize)>>, String> {
    pour::hint(&jars)
}

/// Board `number` of `size` of Escape; none past the last lesson. Its hints need
/// no search, so the page finds them.
#[tauri::command(async)]
pub fn escape_board(size: String, number: u32) -> Option<escape::Board> {
    escape::asked(&size, number)
}
