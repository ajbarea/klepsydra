# Faces: one allocator, one field

A session's portrait is how you recognise an agent at a glance, so a session gets one face when it starts and keeps it. One place decides the face, one field stores it, and everything else reads that field.

| Question | Answer |
|---|---|
| Who decides | `allocate_face` in `hooks/klepsydra-fleet.sh`, when a session starts, under the fleet lock |
| Where it is stored | `face` in the session's record, `<data dir>/fleet/<session id>.json`: a cast key such as `bm_george` (Chronos in the kourai theme), which is also a keryx voice id |
| Who reads it | the crate (`View.face`), which feeds the wall, strip, phone, the Timeline's log and the Ledger; the tmux window colour and the Queue's keeper name in the hook; `fleet doctor`, `handoff`, `rotate`; keryx |
| What else decides | nothing: the records are the allocator's only memory, and the copies in the day log, the Ledger and `queue.json` are never read back to choose |

## Rules

1. **Reserved.** Hephaestus (`am_michael`) and Athena (`bf_emma`) go only to a session that is the orchestrator when it starts. The theme's keeper (its `keeper` field, `af_nicole` in each theme today: Hesychia, the Librarian, Luna) stands on the empty wall and means that all is quiet, so no session is given that face. Every other session takes one of the theme's other faces, 13 in each theme today.
2. **For life.** Once written, `face` never changes: not on done, ended, resume, another session's `/clear`, a theme switch or an app restart. A session promoted to orchestrator keeps the face it has, and one that wears a keeper's face keeps it.
3. **No repeat in a day while a face is unused.** A worker takes a face that no counted record shows. A record counts while its session was heard from in the last 24 hours, the span the Timeline shows, or its process still runs. When every face is shown the worker takes the least shown, among those one that no running session wears, and then a place in the list from its session id. Helpers (headless runs, a `claude -p`) are sessions and take faces too.
4. **Voice follows face.** No voice ever sets a face.

The orchestrator has two faces and hands over several times a day, so rule 3 is about workers. It takes the reserved face that no running session wears, then the one seen longest ago, then the one `orchestrator.face` names. These settle it first: a `/clear` keeps the cleared session's face, or when that session is not found the face of its pane's newest orchestrator record; a launch that has already told him his face (`klepsydra-fleet.sh face`, this same function) is held to it; a move while both faces run takes the face of the session it replaces.

## What keeps the rules true

- **A face waits for the start.** Hooks run async and can land out of order. An event that creates a record but is not `SessionStart` leaves `face` empty, and the next event fills it, so a `/clear` is known before a face is chosen.
- **A helper is told apart by its process.** `launch.sh` puts the session id it chose in the environment and on Claude's command line, as `--session-id <id>`. A run started from a launched agent's shell, detached or not, inherits the first and never the second (a `--resume <id>` or a prompt naming it does not count), so it is a worker and not in that agent's pane, whatever name and voice it carries. A detached run from the shell of one started by hand is still recorded in that pane, as before. (On 12-21 a detached agy worker wore Athena.) What follows an agent in its own process (`/clear`, `/resume`, `/branch`) is still that agent, whichever event lands first and whatever became of the last record. An orchestrator started by hand has no such id: the role passes on in his process while his session is on record.
- **Clear hides a card and keeps its record.** The wall's Clear writes `<session id>.cleared` beside the record; the crate skips the record until its next event, as before. Deleting it would free a face the Timeline still shows.
- **A record that cannot be opened is left alone.** The event is dropped rather than starting the record, and its face, over. A damaged one is started over with the face its text still names, if any.
- Only the hook's prune deletes a record, once it no longer counts. A session resumed after that is new here and gets a new face. The prune is hourly, so one resumed in the hour before it can keep a face that has just been given to another.

## keryx

At each prompt and reply keryx reads `face` from the session's record. When it names a voice keryx has, the terminal holds that voice, so a `/clear` moves the voice with the face. A voice you pick by hand with `keryx voice` outranks it in that terminal. With no record or no face, keryx chooses as it does without klepsydra. Two running sessions share a voice only when they share a face.

## A record without a face

A record from before this change has no `face`. Readers do not guess: its card shows the medallion. The session's next event gives it a face as if it had just started, except that an orchestrator's `orchestrator_face` becomes its `face`; the event also drops the old `voice`, `voice_from`, `voice_repo` and `orchestrator_face`. The app and the hook install separately, so an app newer than the hook shows medallions until `make install-hooks`.

## What this deletes

| Deleted | Was |
|---|---|
| `voice`, `voice_from`, `voice_repo`, `orchestrator_face` in the record; `holder_voice`, `home_voices` in the hook | the session's own keryx voice, which decided its face and changed under it; read with one or two `jq` runs on every event |
| `Picks` and `picks.json` | the app's second allocator |
| `reserve_heph`'s voice rule, `keep_faces_distinct`, `ceded`, `pick` | two cards settling who gives up a face |
| `castPicks`, `characterOf` in the pages | the third allocator, and the Ledger's own reading of who a session was |
| `voices`, `home_voices`, `picks`, `labels` in the Ledger's day file | now one `faces` map; sessions that repeat a face share its row |
| the `agent:NAME` lookup in `fleet/launch.sh` | a relaunched worker sharing its old card's face |

A repeat shows the same name twice once all 13 are taken; numbering those ("Chronos II") is #779's open part.

## Why this shape

- DHCP solves the same problem: one server records each client's binding, answers a known client from that record, and reuses an address only when none is unused, for example the least recently assigned ([RFC 2131](https://www.rfc-editor.org/rfc/rfc2131), sections 2.2 and 4.3.1).
- Kubernetes keeps a persistent identifier with each StatefulSet pod across rescheduling ([StatefulSet](https://kubernetes.io/docs/concepts/workloads/controllers/statefulset/)). The face likewise does not depend on the pane, repo, account or voice.
- Yjs publishes each user's name and colour as one field that every editor renders ([Awareness](https://docs.yjs.dev/getting-started/adding-awareness)). Its example colours are random, which allows repeats; that is why the hook allocates under a lock.
- The hook allocates, not the app, because it sees every session start, already holds a lock over the records, and runs when the app does not.

## Designs considered (12-17)

Before this change, identity was chosen in six places by four allocators that did not know about each other (keryx's voice book, the hook, `picks.rs`, `model.js`), about 870 lines, and a face followed whatever voice a terminal held. Eighteen issues had patched it since October. A design page weighed three ways to bind identity once:

| Design | Rule | Outcome |
|---|---|---|
| A. Neutral agents | "Agent 1..N" from a never-reset counter, colour and voice from the number | Out: loses the portraits; 8 colours repeat within a day |
| B. Character registry | A character (name, face, voice) is never edited, binds to one agent for life, and a new agent takes one not seen in the last 24 hours | The direction this page follows |
| C. Hybrid | B plus a never-reused number on every card | Out: two names per agent |

AJ's ruling of 12-17 settled it: no numbered agents (his "Agent 1, 2, 3" was an analogy for an identity that is never reused or duplicated), no numbered-medallion fallback, and the cast must never run out, with new original characters made ahead of need.

The research behind B: distinct names and voices change whether people see separate agents ([Bejarano et al., HRI 2022](https://mirrorlab.mines.edu/publications/bejarano2022hri/bejarano2022hri-3)), so a reused character falsely signals continuity. A hashed pick from 12 characters collides 62% of the time at 5 agents (the birthday bound), which is why allocation is a lookup under a lock and not a hash. Kubernetes keeps a never-reused UID apart from a display name ([names](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/)), and the WMO rotates storm names with a gap before reuse ([WMO](https://wmo.int/media/news/wmo-hurricane-committee-retires-names-of-beryl-helene-milton-and-john)); the 24-hour rule is that gap.

## Checks

`scripts/test_faces.py` drives the real hook through random days (starts, ends, `/clear`, `/resume` in place, crashes, resumes, handovers, promotions, late events, theme switches, gaps longer than a day, themes with few and many faces) and holds rules 1 to 3 against a model of its own after every event. `scripts/test_faces.py --mutate` breaks each rule's code in turn and must see the run fail.
