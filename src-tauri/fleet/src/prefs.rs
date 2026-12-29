//! prefs.json as a whole: one JSON object, read and written in one piece.

use std::path::Path;

use serde_json::{Map, Value};

use crate::bounded::without_bom;

pub const FILE: &str = "prefs.json";

/// The prefs at `path`, empty when there is no file yet. `None` when one exists
/// but cannot be read or parsed, so a write never replaces it with less.
pub fn read_at(path: &Path) -> Option<Map<String, Value>> {
    match std::fs::read_to_string(path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Some(Map::new()),
        Err(_) => None,
        Ok(text) => serde_json::from_str::<Value>(without_bom(&text))
            .ok()?
            .as_object()
            .cloned(),
    }
}

/// Write the whole file, tmp then rename, so a crash mid-write leaves the old
/// one whole.
pub fn save_at(path: &Path, prefs: Map<String, Value>) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let tmp = path.with_extension("json.tmp");
    std::fs::write(&tmp, Value::Object(prefs).to_string())?;
    std::fs::rename(&tmp, path)
}
