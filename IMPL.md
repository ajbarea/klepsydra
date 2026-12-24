# IMPL: klepsydra main

## Branch feat/log-token-formats-654 (techne#654): the Rust and shell log writers mask published tokens
- **Done**: `mask.rs` (`tokens`, `cut_token`), `logfmt.rs` and `flog.jq` mask Anthropic, GitHub, AWS and Slack tokens in any text of a line, on the
  finished line and on stderr. A token that a cut goes through is masked before it, and a stack trace before it is measured and cut.
- The rules are the shared schema's `x-tokens`; tests in both languages hold their patterns to it, and build each kind at its real length from pieces
  (a scanner refuses a commit that holds one). `fleet/applog.py`, the schema and the samples are techne's files (`sync_logger.py --check`).
- A text over 30,000 characters reaches `jq` in a file (Linux takes no longer argument), so its line is no longer lost or shown raw on stderr.
- **Reviewed** (PR #1044): r1 1 Blocking, 3 Should-fix; all fixed but `ci_gate.py`'s own unmasked lines, which are techne#654's next step.
- **Next**: gate, the second fresh reader, CI, merge.
- **Open in the logs**: page lines have no event yet but the clock's; lines of other crates have `event: null`; no run id reaches the launcher's scripts;
  most `flog` calls give no `event=`; `ci_gate.py` and the guard keep their own lines.
- **Verify**: `cargo test --lib -- mask:: logfmt::` in `src-tauri/fleet` (heavy pool), `python3 -I fleet/test_flog.py`, `bash fleet/test_forks_flog.sh`.

## Branch feat/phone-927 (#927): the phone wall's one-row header
- **Slice**: `src/fleet/phonebar.js` (pure: counts, the status button's words, the account in use, Open work's rows, a card's task), `phonetop.js` and `phonetop.css`
  (the button and two bottom sheets, made only on the served page; the app's CI, Fleet and Open popovers move into the first), the phone part of `wall.css`.
  `ci_watch.py` samples each repo's counts for its own change; the hook keeps `task`, the heading of the last brief, for a card's title.
- **Measured** (demo data, 390x844 with a notch): header 18 to 33% of the screen, now 12% in every state (7% without the notch); first card from 40 to 56% down, now 20%.
  On its side (844x390): 33% now 16%, first card from 71% down to 33%.
- **Desktop unchanged**: every box in the bar, main and cards is the same as origin/main's at 420, 480, 640, 700, 954, 1200, 1280 and 1920 px.
- **Done already by #1016**: Today's cut "Headless runs", keyboard help, ended agents twice, long legend.
- **Verify**: `node --test src/*.test.js`; `python3 -m unittest fleet.test_ci_watch`; `bash hooks/test_fleet.sh`; `cargo test -p klepsydra-fleet`;
  `fleet heavy uv run -q --no-project --with playwright python -I scripts/test_phone_browser.py`.
- **Reviewed**: r1 (fresh Opus, on 2d5f5dee): 1 Blocking (CI not read showed as well), 5 Should-fix, 7 nits, all fixed. r2 (on d3de73ff): 1 Blocking (crashed sessions read as still water), 2 Should-fix, 5 nits, fixed.
  r3 (on 60d50161): 2 Blocking (the sheet's heading said well under a `?` button; a path with many dots held the hook), 2 Should-fix, 4 nits, fixed.
  r4 (on 1bb0e59b): 1 Blocking (any word of 1 MB for a path held the lock), fixed by a cap; 2 nits, one fixed (left: a first line with 1,000 blanks before its title gives no name).
  Found on the way: the server gives the phone an ordinal for an account, so `phone.rs` `name_accounts` names a session's account the same.
  r5 (on b7926a4a, the hook): clean, one optional nit, taken.
- **Checked** on the final page: page tests 882, phone suite 295 on the real server, 41 of 41 broken copies caught (12 of them on the final page), rooms 458. WebKit not run here: the sheet's pull and focus want a real iPhone.
- **Next**: PR #1043 is open. Athena watches CI, merges and installs (app, hook and ci_watch together); then check the live phone wall with Athena and `fleet done`.
