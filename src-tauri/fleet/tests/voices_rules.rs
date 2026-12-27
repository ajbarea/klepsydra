//! `voices::state` against keryx's own `Config.load`, on the same files. keryx's
//! source is at `$KERYX_SRC` (CI checks out its main), else at
//! `~/ajsoftworks/keryx/src`; with none there, the test says so and compares nothing.
#![cfg(unix)]

use std::ffi::{CString, OsStr};
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::{Path, PathBuf};
use std::process::Command;

use klepsydra_fleet::voices::{state, Keryx, SETTINGS};
use serde_json::{json, Value};

/// Prints keryx's settings by name, then a [`Said`] for the config in each folder.
const ASK: &str = r#"
import dataclasses, json, logging, os, sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
from keryx.config import Config
logging.disable()
said = []
for home in sys.argv[2:]:
    os.environ["XDG_CONFIG_HOME"] = home
    c = Config.load(env=False)
    said.append([c.enabled, c.speak_only, c.problem])
print(json.dumps([[f.name for f in dataclasses.fields(Config)], said]))
"#;

/// keryx's word on one config: whether it is on, who speaks, what is wrong.
type Said = (bool, Vec<String>, String);

/// Configs that are text or bytes: keryx's own list of broken ones, sound ones,
/// and those only Python's parser takes.
const TEXTS: [&[u8]; 20] = [
    b"[1, 2]",
    b"\"text\"",
    b"null",
    b"42",
    b"{broken",
    b"",
    b" ",
    b"\xff\xfe\x00",
    b"\xef\xbb\xbf{}",
    b"{}{}",
    b"{} ",
    br#"{"x": 1, "enabled": false}"#,
    br#"{"enabled": false, "enabled": true}"#,
    br#"{"speak_only": ["/a", "b"], "enabled": true}"#,
    br#"{"enabled": false, "speed": "fast"}"#,
    br#"{"x": NaN}"#,
    br#"{"speed": NaN}"#,
    br#"{"volume": Infinity}"#,
    br#"{"voice": "\ud800"}"#,
    br#"{"speed": 1e400}"#,
];
/// Values each setting is given in turn.
const VALUES: [&str; 17] = [
    "null",
    "true",
    "0",
    "7",
    "-1",
    "-0",
    "-0.0",
    "99999999999999999999",
    "1.5",
    "50.0",
    "1e3",
    r#""""#,
    r#""a""#,
    "[]",
    r#"["a"]"#,
    r#"["a", 1]"#,
    "{}",
];

/// A folder of its own, gone at the end.
struct Scratch(PathBuf);

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[test]
fn the_voices_row_reads_keryx_config_as_keryx_does() {
    let named = std::env::var_os("KERYX_SRC").map(PathBuf::from);
    let home = PathBuf::from(std::env::var_os("HOME").unwrap_or_default());
    let src = named.clone().unwrap_or(home.join("ajsoftworks/keryx/src"));
    if !src.join("keryx/config.py").is_file() {
        assert!(named.is_none(), "no keryx source at {}", src.display());
        eprintln!("skipped: no keryx source at {}", src.display());
        return;
    }

    let dir = std::env::temp_dir().join(format!("klepsydra-voices-rules-{}", std::process::id()));
    let dir = Scratch(dir);
    let mut cases: Vec<(String, PathBuf)> = Vec::new();
    let mut add = |what: &str, put: &dyn Fn(&Path)| {
        let home = dir.0.join(cases.len().to_string());
        std::fs::create_dir_all(home.join("keryx")).unwrap();
        put(&home.join("keryx/config.json"));
        cases.push((what.into(), home));
    };
    for t in TEXTS {
        add(&String::from_utf8_lossy(t), &|f| {
            std::fs::write(f, t).unwrap()
        });
    }
    for (name, _) in SETTINGS {
        for v in VALUES {
            let t = format!("{{\"{name}\": {v}}}");
            add(&t, &|f| std::fs::write(f, &t).unwrap());
        }
    }
    let nested = |n| format!("{{\"x\": {}{}}}", "[".repeat(n), "]".repeat(n));
    add("nested 200 deep", &|f| {
        std::fs::write(f, nested(200)).unwrap()
    });
    add("100,000 brackets", &|f| {
        std::fs::write(f, "[".repeat(100_000)).unwrap()
    });
    add("no file", &|_| ());
    add("a folder", &|f| std::fs::create_dir(f).unwrap());
    add("a link to nothing", &|f| symlink("gone.json", f).unwrap());
    add("a link to a file", &|f| {
        std::fs::write(f.with_file_name("real.json"), r#"{"speak_only": "a"}"#).unwrap();
        symlink("real.json", f).unwrap();
    });
    add("a pipe", &|f| {
        let c = CString::new(f.to_str().unwrap()).unwrap();
        // SAFETY: `c` is a valid NUL-terminated string that outlives the call.
        assert_eq!(unsafe { libc::mkfifo(c.as_ptr(), 0o600) }, 0);
    });
    add("not permitted", &|f| {
        std::fs::write(f, "{}").unwrap();
        std::fs::set_permissions(f, std::fs::Permissions::from_mode(0o000)).unwrap();
    });

    let out = Command::new("python3")
        .args(["-I", "-c", ASK].map(OsStr::new))
        .arg(&src)
        .args(cases.iter().map(|(_, home)| home))
        .output()
        .unwrap();
    let err = String::from_utf8_lossy(&out.stderr);
    assert!(out.status.success(), "{err}");
    let (names, said): (Vec<String>, Vec<Said>) = serde_json::from_slice(&out.stdout).unwrap();
    let sorted = |mut v: Vec<String>| {
        v.sort_unstable();
        v
    };
    let ours = SETTINGS.iter().map(|(name, _)| name.to_string()).collect();
    assert_eq!(sorted(ours), sorted(names), "keryx's settings");
    assert_eq!(said.len(), cases.len());

    let mut unknown = Vec::new();
    for ((what, home), (on, only, problem)) in cases.iter().zip(said) {
        // Who speaks counts only while it is on.
        let want: Value = json!([on, if on { only } else { vec![] }, !problem.is_empty()]);
        let got = match state(&home.join("keryx/config.json")) {
            Keryx::Off => json!([false, [], false]),
            Keryx::Broken(_) => json!([false, [], true]),
            Keryx::Everyone | Keryx::NoConfig => json!([true, [], false]),
            Keryx::Only(e) => json!([true, e, false]),
            Keryx::Unreadable => {
                unknown.push(what.as_str());
                continue;
            }
        };
        assert_eq!(
            got, want,
            "{what}: [on, who speaks, broken] here, then in keryx"
        );
    }
    // What Python alone may parse, and a file over the size read here: no guess.
    let odd = [
        r#"{"x": NaN}"#,
        r#"{"speed": NaN}"#,
        r#"{"volume": Infinity}"#,
        r#"{"voice": "\ud800"}"#,
        r#"{"speed": 1e400}"#,
        "nested 200 deep",
        "100,000 brackets",
    ];
    assert_eq!(unknown, odd, "what the row calls unknown");
}
