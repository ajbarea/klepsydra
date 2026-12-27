import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { followJobs, whoIsOn } from "./fleet/jobs.js";

const cast = JSON.parse(readFileSync(new URL("./fleet/themes/kourai.json", import.meta.url), "utf8"));
const face = (name) => Object.keys(cast.characters).find((v) => cast.characters[v].name === name);
const session = (id, more) => ({ session_id: id, name: null, face: null, status: "working", launch_dir: `/w/${id}`, ...more });
const orchestrator = (id, name, at) => session(id, { face: face(name), orchestrator: true, started_at: at });
const on = (agents, sessions) => whoIsOn({ agents }, sessions, cast);

test("the example in the docs is the one the reader is tested with", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8").replaceAll("\r\n", "\n");
  const [, shown] = read("../docs/fleet.md").split(/<!-- queue-example:(?:start|end) -->/);
  const cases = read("../src-tauri/fleet/tests/fixtures/queue.jsonl").trim().split("\n").map((c) => JSON.parse(c));
  const { text } = cases.find((c) => c.why === "the example in docs/fleet.md");
  assert.equal(shown.trim(), `\`\`\`markdown\n${text}\`\`\``);
});

test("a job that names no agent is unknown, and one that says nobody is nobody's", () => {
  const live = [orchestrator("h", "Hephaestus", 1)];
  assert.deepEqual(on(null, live), { state: "unknown", agents: [] });
  assert.deepEqual(on([], live), { state: "nobody", agents: [] });
  for (const job of [null, undefined, {}, { agents: "Techne" }]) assert.equal(whoIsOn(job, live, cast).state, "unknown");
  assert.equal(whoIsOn({ agents: ["Techne"] }, null, null).state, "unknown");
});

test("an agent is the live session with its name or its character, in any case", () => {
  const live = [session("a", { name: "lane-7" }), session("b", { face: face("Hermes") })];
  assert.deepEqual(on(["Lane-7"], live), { state: "on", agents: [{ name: "Lane-7", id: "a" }] });
  assert.deepEqual(on(["hermes", "Argos"], live), {
    state: "on",
    agents: [{ name: "hermes", id: "b" }, { name: "Argos", id: null }],
  });
  assert.deepEqual(on(["Argos"], live), { state: "unknown", agents: [{ name: "Argos", id: null }] });
  assert.equal(on(["lane"], live).state, "unknown", "half a name is no name");
});

test("a session that ended is on nothing, and two with one name are not guessed between", () => {
  const ended = session("a", { name: "lane-7", status: "ended" });
  assert.equal(on(["lane-7"], [ended]).state, "unknown");
  assert.equal(on(["lane-7"], [ended, session("b", { name: "lane-7" })]).agents[0].id, "b");
  assert.equal(on(["lane-7"], [session("b", { name: "lane-7" }), session("c", { name: "lane-7" })]).state, "unknown");
});

test("the orchestrator holds many jobs, and the role's holder stands in for its other face", () => {
  const heph = orchestrator("h", "Hephaestus", 1);
  const athena = orchestrator("a", "Athena", 2);
  for (const name of ["Hephaestus", "Athena", "Orchestrator"]) assert.equal(on([name], [heph]).agents[0].id, "h", name);
  assert.equal(on(["Hephaestus"], [heph, athena]).agents[0].id, "h", "the one named, while both run");
  assert.equal(on(["orchestrator"], [heph, athena]).agents[0].id, "a", "the newest holds the role");
  assert.equal(on(["orchestrator"], [session("x")]).state, "unknown", "no one holds it");
});

test("the board follows its own channel", async () => {
  const calls = [];
  class Channel {}
  globalThis.window = { __TAURI__: { core: { Channel, invoke: async (...a) => void calls.push(a) } } };
  const heard = [];
  await followJobs((v) => heard.push(v));
  delete globalThis.window;
  const [[command, { onMessage }]] = calls;
  assert.equal(command, "jobs_subscribe");
  onMessage.onmessage({ lines: [] });
  assert.deepEqual(heard, [{ lines: [] }]);
});
