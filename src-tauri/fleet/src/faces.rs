//! The faces. The fleet hook gives each session one when it starts and writes it
//! in the session's record (`face`, docs/faces.md); everything here only reads it.

/// The face keys every theme casts (src/fleet/themes/*.json; a test holds them
/// equal). Each is a keryx voice id too.
pub const CAST: [&str; 16] = [
    "af_alloy",
    "af_aoede",
    "af_bella",
    "af_heart",
    "af_kore",
    "af_nicole",
    "af_nova",
    "af_sarah",
    "am_fenrir",
    "am_michael",
    "am_puck",
    "bf_alice",
    "bf_emma",
    "bf_isabella",
    "bm_fable",
    "bm_george",
];

/// Hephaestus's and Athena's (the kourai theme's names): the hook gives them only
/// to a session that starts as the orchestrator.
pub const HEPH: &str = "am_michael";
pub const ATHENA: &str = "bf_emma";

/// `face` when it is a key every theme casts, as the static key.
pub fn cast(face: Option<&str>) -> Option<&'static str> {
    let f = face?;
    CAST.into_iter().find(|k| *k == f)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_theme_casts_the_same_faces() {
        for theme in [
            include_str!("../../../src/fleet/themes/kourai.json"),
            include_str!("../../../src/fleet/themes/dicebear.json"),
            include_str!("../../../src/fleet/themes/professions.json"),
        ] {
            let t: serde_json::Value = serde_json::from_str(theme).unwrap();
            let mut keys: Vec<&str> = t["characters"]
                .as_object()
                .unwrap()
                .keys()
                .map(String::as_str)
                .collect();
            keys.sort();
            assert_eq!(keys, CAST.to_vec());
        }
    }
}
