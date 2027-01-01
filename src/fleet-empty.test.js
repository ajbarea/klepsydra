import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { IGNITE, clearAll, clearLabel, endedIds, igniteNote, wallState } from "./fleet/empty.js";

const read = (f) => readFileSync(new URL(f, import.meta.url), "utf8");
const s = (id, status) => ({ session_id: id, status });

test("fixed app text never names a theme character", () => {
  const themeDir = fileURLToPath(new URL("./fleet/themes/", import.meta.url));
  const names = new Set(["Heph"]);
  for (const file of readdirSync(themeDir).filter((name) => name.endsWith(".json"))) {
    const theme = JSON.parse(readFileSync(join(themeDir, file), "utf8"));
    for (const character of Object.values(theme.characters ?? {})) {
      if (character.name) names.add(character.name);
    }
  }

  // Whole-word exceptions are fixed UI terms, not character references.
  const exceptions = new Map([
    ["Max", new Map([
      ["fleet/newsession.js", "Claude Code effort tiers use Max"],
      ["fleet/signin.js", "Claude account plan names use Max"],
    ])],
  ]);
  const srcDir = fileURLToPath(new URL(".", import.meta.url));
  const hits = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name);
      if (entry.isDirectory()) {
        if (entry.name !== "vendor" && entry.name !== "themes") walk(path);
      } else if (/\.(?:js|html)$/.test(entry.name) && !entry.name.endsWith(".test.js")) {
        let text = readFileSync(path, "utf8")
          .replace(/\/\*[\s\S]*?\*\//g, " ")
          .replace(/<!--[\s\S]*?-->/g, " ")
          .replace(/(^|\n)\s*\/\/.*$/gm, "$1 ");
        for (const name of names) {
          const relative = path.slice(srcDir.length).replace(/^[/\\]/, "");
          const allowed = exceptions.get(name);
          if (allowed?.has(relative)) continue;
          if (new RegExp(`(?<![A-Za-z0-9])${name}(?![A-Za-z0-9])`, "u").test(text)) {
            hits.push(`${path.slice(srcDir.length + 1)}: ${name}`);
          }
        }
      }
    }
  };
  walk(srcDir);
  assert.deepEqual(hits, [], `fixed text names theme characters or Heph:\n${hits.join("\n")}\nExceptions: ${[...exceptions].map(([name, allowed]) => `${name} (${[...allowed.values()].join("; ")})`).join("; ")}`);
});

test("clearAll tells its caller each id that cleared, and only those", async () => {
  const done = [];
  await clearAll(["a", "b", "c"], async (_cmd, { id }) => { if (id === "b") throw "gone"; }, (id) => done.push(id));
  assert.deepEqual(done.sort(), ["a", "c"]);
});

test("the wall's state: empty with no sessions, ended when every one has ended, else cards", () => {
  assert.equal(wallState([]), "empty");
  assert.equal(wallState([s("a", "ended")]), "ended");
  assert.equal(wallState([s("a", "ended"), s("b", "ended")]), "ended");
  for (const other of ["working", "needs_you", "done", "error", "new", "silent", "unknown"]) {
    assert.equal(wallState([s("a", "ended"), s("b", other)]), "cards", `ended beside ${other}`);
    assert.equal(wallState([s("b", other)]), "cards", `${other} alone`);
  }
});

test("only ended sessions are offered for clearing, in the reader's order", () => {
  assert.deepEqual(endedIds([s("a", "ended"), s("b", "silent"), s("c", "ended"), s("d", "working")]), ["a", "c"]);
  assert.deepEqual(endedIds([]), []);
});

test("starting the orchestrator says what fleet recover's plan brings back or starts (#625)", () => {
  assert.equal(IGNITE, "Start the orchestrator");
  const plan = (...l) => l.join("\n");
  assert.equal(igniteNote(plan("nothing to recover", "would start: orchestrator (a new session)")), "The orchestrator starts fresh.");
  assert.equal(igniteNote(plan("would recover: alpha (session a)", "would recover: beta (session b)", "would recover: orchestrator (session h, 2 messages since HEPH.md)")), "Recovering 2 agents and the orchestrator.");
  assert.equal(igniteNote(plan("would recover: alpha (session a)", "would start: orchestrator (a new session)")), "Recovering 1 agent; the orchestrator starts fresh.");
  assert.equal(igniteNote(plan("would recover: orchestrator (session h, 0 messages since HEPH.md)")), "Recovering the orchestrator.");
  assert.equal(igniteNote(plan("would recover: alpha (session a)", "running: orchestrator (%1)")), "Recovering 1 agent; the orchestrator is already running.");
  assert.equal(igniteNote(plan("running: alpha (%2)", "running: orchestrator (%1)", "nothing to recover")), "The orchestrator is already running.");
  const unsure = "not recovered: orchestrator (2 live sessions in the fleet belong to no agent and none is on record as Heph; write Heph's pane to orchestrator.pane)";
  assert.equal(igniteNote(plan("would recover: alpha (session a)", unsure)), unsure, "a refusal is said as it is");
  assert.equal(igniteNote("would recover: alpha (session a)\twould start: orchestrator (a new session)"), "Recovering 1 agent; the orchestrator starts fresh.", "the launcher joins the plan with tabs");
  assert.equal(igniteNote(""), "fleet recover started; the cards show what it brings back.");
  assert.equal(igniteNote(plan("would recover: orchestrator-x (session a)", "running: orchestrator (%1)")), "Recovering 1 agent; the orchestrator is already running.", "an agent named like Heph is an agent");
});

test("the clear link counts the ended sessions", () => {
  assert.equal(clearLabel(1), "Clear 1 ended session");
  assert.equal(clearLabel(2), "Clear 2 ended sessions");
  assert.equal(clearLabel(16), "Clear 16 ended sessions");
});

test("clearing sends clear_session once per id and says nothing when all are cleared", async () => {
  const sent = [];
  const note = await clearAll(["a", "b", "c"], async (cmd, args) => { sent.push([cmd, args]); });
  assert.deepEqual(sent, [["clear_session", { id: "a" }], ["clear_session", { id: "b" }], ["clear_session", { id: "c" }]]);
  assert.equal(note, "");
});

test("a clear that fails says how many were left and why", async () => {
  const note = await clearAll(["a", "b", "c"], async (_cmd, { id }) => {
    if (id !== "a") throw `${id} is running again`;
  });
  assert.equal(note, "2 of 3 not cleared: b is running again");
});

test("clearing nothing sends nothing", async () => {
  let calls = 0;
  assert.equal(await clearAll([], async () => calls++), "");
  assert.equal(calls, 0);
});

test("the empty state: the theme keeper's portrait as decoration, the title, what will appear, one start button and a clear link", () => {
  const html = read("wall.html");
  const block = html.slice(html.indexOf('<section id="empty"'), html.indexOf("</section>", html.indexOf('<section id="empty"')));
  assert.match(block, /^<section id="empty" class="empty" aria-labelledby="empty-title" hidden>/);
  assert.match(block, /<img class="keeper" alt="" \/>/, "decorative: screen readers skip it; wall.js sets the theme keeper's portrait");
  assert.match(block, /<h2 id="empty-title" tabindex="-1">All quiet\.<\/h2>/);
  assert.match(block, /<p class="empty-body">Each Claude Code session you start appears here as a card, with its character, its repo and what it's doing\.<\/p>/);
  assert.match(block, /<button type="button" id="start-session" class="primary" data-tip="(fleet recover: brings back what a restart stopped, or starts a fresh orchestrator)" aria-description="\1" hidden>Start the orchestrator<\/button>/);
  assert.match(block, /<button type="button" id="clear-ended" class="link" hidden><\/button>/);
  assert.doesNotMatch(block, /start-note/, "Start answers in the bar's note, which outlives the empty state");
  assert.match(block, /<span id="clear-note" role="status"><\/span>/, "the clear link has a note of its own");
  assert.ok(!/—/.test(block), "no em-dash in the copy");
  // One main landmark holds a level-one heading, the wall and the empty state (axe landmark-one-main, page-has-heading-one).
  // The settings page is a main of its own, hidden while the wall shows and the other way round.
  assert.deepEqual([...html.matchAll(/<main\b([^>]*)>/g)].map((m) => [m[1].match(/id="(\w+)"/)[1], /\bhidden\b/.test(m[1])]), [["main", false], ["settings", true]]);
  const main = html.slice(html.indexOf("<main"), html.indexOf("</main>"));
  assert.match(main, /<h1 id="wall-title" class="visually-hidden">Claude Code sessions<\/h1>\s*<section id="wall" class="wall" aria-labelledby="wall-title" tabindex="-1"><\/section>/, "the heading sits right before the wall it names");
  assert.ok(main.indexOf('<section id="wall"') < main.indexOf('<section id="empty"'), "the empty state stands where the wall stands");
  assert.equal((html.match(/<h1\b/g) ?? []).length, 1, "one h1");
});

test("starting the orchestrator runs fleet recover, in the app only (#625)", () => {
  const src = read("fleet/wall.js");
  assert.equal((src.match(/invoke\("launch_session"/g) ?? []).length, 1, "one launch call, + New session's");
  assert.match(src, /if \(line\.state === "go"\) startSession\(line\.args\);/, "from a line of its list alone");
  assert.equal((src.match(/startSession\(/g) ?? []).length, 2, "its definition and that one call: the + itself starts nothing");
  assert.match(src, /startButton\.addEventListener\("click", ignite\)/);
  assert.match(src, /async function ignite\(\) \{[\s\S]*?press\(startButton, newNote, \(\) => window\.__TAURI__\.core\.invoke\("recover_fleet"\)\.then\(igniteNote\), "Starting…"\)/, "its answer shows in the bar, where it outlives the empty state");
  assert.match(src, /startButton\.hidden = !inTauri/);
  assert.ok(!/get_launch_dir/.test(src), "the button names no folder now");
  assert.match(src, /const toClear = \(\) => endedIds\(sessions\)\.filter[\s\S]*press\(clearEnded, clearNote, \(\) => clearAll\(ids, tauri, \(id\) => cleared\.add\(id\)\)/, "the link clears through clear_session, ended sessions only, into its own note");
  assert.match(src, /clearEnded\.hidden = n === 0 \|\| !inTauri/, "the clear link, like Ignite, only in the app");
});

test("the empty state fades in, and not under reduced motion", () => {
  const css = read("fleet/wall.css");
  const motion = css.slice(css.indexOf("@media (prefers-reduced-motion: no-preference)"));
  assert.match(motion, /\.empty:not\(\[hidden\]\) \{ animation: empty-fade/);
  assert.ok(!/empty-fade/.test(css.slice(0, css.indexOf("@media (prefers-reduced-motion: no-preference)"))), "the fade sits only under no-preference");
  const fade = css.match(/@keyframes empty-fade \{([^}]*\{[^}]*\})*[^}]*\}/)?.[0] ?? "";
  assert.match(fade, /opacity/);
  assert.ok(!/translate|scale|rotate|transform/.test(fade), "a fade only");
});

test("the app registers the orchestrator start command", () => {
  const main = read("../src-tauri/src/main.rs");
  const handler = main.match(/generate_handler!\[([\s\S]*?)\]/)?.[1] ?? "";
  for (const cmd of ["launch::launch_session", "launch::recover_fleet", "launch::agy_models"]) {
    assert.match(handler, new RegExp(`(^|[\\s,])${cmd}\\s*(,|$)`), cmd);
  }
  const launch = read("../src-tauri/src/launch.rs");
  assert.match(launch, /pub async fn recover_fleet\(app: tauri::AppHandle\) -> Result<String, String>/);
});

test("the demo shows the empty wall with ?demo&empty and the ended-only wall with ?demo&ended", async () => {
  globalThis.window ??= {};
  const { demoSessions } = await import("./fleet/feed.js");
  const all = [s("a", "working"), s("b", "ended"), s("c", "done"), s("d", "ended")];
  assert.deepEqual(demoSessions(all, "?demo&empty"), []);
  assert.deepEqual(demoSessions(all, "?demo&ended").map((x) => x.session_id), ["b", "d"]);
  assert.deepEqual(demoSessions(all, "?demo=2").map((x) => x.session_id), ["a", "b"]);
  assert.deepEqual(demoSessions(all, "?demo"), all);
});

test("a dev snapshot without `at` is still filtered by ?empty and ?ended", async () => {
  globalThis.window ??= {};
  const { demoSnapshot } = await import("./fleet/feed.js");
  const snap = { sessions: [s("a", "working"), s("b", "ended")], speaking: null };
  assert.deepEqual(demoSnapshot(snap, "?empty", 0).sessions, []);
  assert.deepEqual(demoSnapshot(snap, "?ended", 0).sessions.map((x) => x.session_id), ["b"]);
  assert.deepEqual(demoSnapshot(snap, "", 0), snap);
  const timed = demoSnapshot({ at: 100, sessions: [{ ...s("a", "done"), status_at: 90 }] }, "?demo", 160);
  assert.deepEqual(timed, { sessions: [{ ...s("a", "done"), status_at: 150 }] }, "times moved up to now, `at` dropped");
  assert.match(read("fleet/feed.js"), /const current = withWrapup\(demoSnapshot\(fleet, location\.search, now\), wrap && moved\(wrap\)\)/);
});
