// The board's data (#1174): the queue file's jobs as the app reads them
// (src-tauri/fleet/src/jobs.rs), and which live session is on each. No page
// shows it yet. The file's words are untrusted: write them with textContent,
// and give a link an address only through queue.js safeHref.

import { follow } from "../ipc.js";
import { ORCHESTRATOR_FACES, castCharacter } from "./cast.js";
import { identity, roleHolder } from "./model.js";

/** The board's view now, and each time it changes. */
export const followJobs = (onMessage) => follow("jobs_subscribe", onMessage);

const lower = (s) => (typeof s === "string" ? s.toLowerCase() : null);

/**
 * The live session the queue file calls `name`: the one with that name or that
 * character, else, for "orchestrator" or an orchestrator's character, whoever
 * holds the role now, as in keeperName (theme.js). Null when none has it, or
 * more than one: the page never guesses between two.
 */
function sessionOf(name, live, cast) {
  const said = lower(name);
  const named = live.filter((s) => lower(s.name) === said || lower(identity(s, cast).name) === said);
  if (named.length) return named.length === 1 ? named[0] : null;
  const role = said === "orchestrator" || ORCHESTRATOR_FACES.some((v) => lower(castCharacter(v, cast)?.name) === said);
  return role ? roleHolder(live) : null;
}

/**
 * Who is on `job` (one of the view's `lines`), of `sessions`, the snapshot's:
 * - "nobody": the file says so;
 * - "on": a live session is one of the agents it names;
 * - "unknown": it names none, or none that runs in a session of its own.
 * `agents` is every name the file gives, with its session's `id` or null. One
 * session may be on many jobs: an orchestrator's helpers have no window.
 */
export function whoIsOn(job, sessions, cast) {
  if (!Array.isArray(job?.agents)) return { state: "unknown", agents: [] };
  if (!job.agents.length) return { state: "nobody", agents: [] };
  const live = (sessions ?? []).filter((s) => s.status !== "ended");
  const agents = job.agents.map((name) => ({ name, id: sessionOf(name, live, cast)?.session_id ?? null }));
  return { state: agents.some((a) => a.id !== null) ? "on" : "unknown", agents };
}
