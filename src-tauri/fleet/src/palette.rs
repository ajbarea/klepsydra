//! The app's palettes: which colours every surface wears, kept in prefs.json
//! under `palette`. The pages hold the colours (`src/fleet/palette.js`, whose
//! ids a test keeps the same as these); this says which ids may be saved.

use serde_json::{Map, Value};

/// prefs.json's key. Missing: the character theme's own palette, else the default.
pub const KEY: &str = "palette";

/// The named palettes, the default first.
pub const NAMED: [&str; 8] = [
    "gray", "brown", "rose", "plum", "iris", "ocean", "forest", "paper",
];

/// Whether `id` names a palette: one of [`NAMED`], or one of your own as
/// `hue:0` to `hue:359`, written the one way the pages write it. Each tinted
/// one has a light twin, `ocean:light`; gray's is `paper`.
fn known(id: &str) -> bool {
    let (base, light) = match id.strip_suffix(":light") {
        Some(base) => (base, true),
        None => (id, false),
    };
    (NAMED.contains(&base) && !(light && matches!(base, "gray" | "paper")))
        || base.strip_prefix("hue:").is_some_and(|h| {
            h.parse::<u16>()
                .is_ok_and(|n| n < 360 && n.to_string() == h)
        })
}

/// The saved palette; `None` when none was chosen or the saved one is unknown.
pub fn of(prefs: Option<&Map<String, Value>>) -> Option<&str> {
    prefs?.get(KEY)?.as_str().filter(|id| known(id))
}

/// The value to save for `id`, null for none of your own choosing; an error
/// naming the choices for an unknown one.
pub fn value(id: Option<&str>) -> Result<Value, String> {
    match id {
        None => Ok(Value::Null),
        Some(id) if known(id) => Ok(Value::from(id)),
        Some(id) => Err(format!(
            "unknown palette {id:?}; one of {}, or hue:0 to hue:359, a tinted one with :light for its light twin",
            NAMED.join(", ")
        )),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn a_saved_palette_reads_back_and_an_odd_one_reads_as_none() {
        assert_eq!(of(None), None, "prefs.json unreadable");
        for id in NAMED.into_iter().chain([
            "hue:0",
            "hue:210",
            "hue:359",
            "ocean:light",
            "hue:210:light",
        ]) {
            let p = json!({ "palette": value(Some(id)).unwrap() });
            assert_eq!(of(p.as_object()), Some(id));
        }
        let none = json!({ "palette": value(None).unwrap() });
        assert_eq!(of(none.as_object()), None);
        for odd in [
            json!("Gray"),
            json!("hue:360"),
            json!("hue:-1"),
            json!("hue:"),
            json!("hue:07"),
            json!("hue:+7"),
            json!("hue:1.5"),
            json!("gray:light"),
            json!("paper:light"),
            json!("ocean:light:light"),
            json!("hue:360:light"),
            json!(":light"),
            json!(210),
            json!({}),
            json!(""),
        ] {
            let p = json!({ "palette": odd });
            assert_eq!(of(p.as_object()), None, "{odd}");
            if let Some(id) = odd.as_str() {
                assert!(value(Some(id)).unwrap_err().contains("gray, brown"), "{id}");
            }
        }
    }
}
