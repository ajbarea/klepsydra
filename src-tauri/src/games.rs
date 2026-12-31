//! The hidden box's boards and hints, for the wall's page (`src/fleet/games/`).
//! The engine is the fleet crate's (`pour.rs`); both answer in milliseconds,
//! off the window's thread.

use klepsydra_fleet::pour::{self, Board};

/// Board `number` of `size`; none past the last lesson.
#[tauri::command(async)]
pub fn pour_board(size: String, number: u32) -> Option<Board> {
    pour::asked(&size, number)
}

/// A shortest way to solve `jars`, as (from, to) pours; none when there is no way.
#[tauri::command(async)]
pub fn pour_answer(jars: String) -> Result<Option<Vec<(usize, usize)>>, String> {
    pour::hint(&jars)
}
