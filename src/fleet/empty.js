// The wall with nothing running: Hesychia's empty state, Ignite the forge and,
// while only ended cards remain, a link that clears them.

export const IGNITE = "Ignite the forge";

/** "empty" with no sessions, "ended" when every one has ended, else "cards". */
export function wallState(sessions) {
  if (sessions.length === 0) return "empty";
  return sessions.every((s) => s.status === "ended") ? "ended" : "cards";
}

/** The ended sessions' ids, in the reader's order. */
export const endedIds = (sessions) => sessions.filter((s) => s.status === "ended").map((s) => s.session_id);

/**
 * What Ignite the forge says, from `fleet recover`'s plan (#625), its lines
 * joined by tabs: who it brings back or starts, that Heph already runs, or why
 * it starts no Heph.
 */
export function igniteNote(plan) {
  const lines = String(plan ?? "").split(/[\n\t]/).map((l) => l.trim()).filter(Boolean);
  if (!lines.length) return "fleet recover started; the cards show what it brings back.";
  const isHeph = (l, verbs) => new RegExp(`^(${verbs}): orchestrator( |$)`).test(l);
  const unsure = lines.find((l) => isHeph(l, "not recovered"));
  if (unsure) return unsure;
  const agents = lines.filter((l) => l.startsWith("would recover: ") && !isHeph(l, "would recover")).length;
  const heph = lines.some((l) => isHeph(l, "would recover|would start"));
  const fresh = lines.some((l) => isHeph(l, "would start"));
  const them = agents ? `${agents} agent${agents === 1 ? "" : "s"}` : "";
  if (heph && fresh) return them ? `Recovering ${them}; Heph starts fresh.` : "The forge is lit: Heph starts fresh.";
  if (heph) return them ? `Recovering ${them} and Heph.` : "Recovering Heph.";
  if (them) return `Recovering ${them}; Heph is already running.`;
  return "The forge is already lit: Heph is running.";
}

export const clearLabel = (n) => `Clear ${n} ended session${n === 1 ? "" : "s"}`;

/**
 * Clear each id with clear_session, telling `done` each one that cleared.
 * Resolves to the note to show: empty when every one cleared (the next
 * snapshot takes the cards away), else how many were left and the first reason.
 */
export async function clearAll(ids, invoke, done = () => {}) {
  const results = await Promise.allSettled(ids.map((id) => invoke("clear_session", { id }).then(() => done(id))));
  const failed = results.filter((r) => r.status === "rejected");
  return failed.length ? `${failed.length} of ${ids.length} not cleared: ${failed[0].reason}` : "";
}
