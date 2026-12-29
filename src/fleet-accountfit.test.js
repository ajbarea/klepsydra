import assert from "node:assert/strict";
import { test } from "node:test";
import { shortLabels } from "./fleet/accountfit.js";

const of = (...labels) => Object.fromEntries(shortLabels(labels));

test("#1107: an account's short form is its first word, when no other account starts with it", () => {
  assert.deepEqual(of("Personal", "Team-CS-LAB"), { Personal: null, "Team-CS-LAB": "Team" }, "one word has none shorter");
  assert.deepEqual(of("Team A", "Team B"), { "Team A": null, "Team B": null }, "two would read the same");
  assert.deepEqual(of("Team", "team-two", "Other one"), { Team: null, "team-two": null, "Other one": "Other" }, "whatever their case, and a whole label counts too");
  assert.deepEqual(of("Team A", "Team A"), { "Team A": "Team" }, "two cards of one account are one account");
  assert.deepEqual(of("--", "- x"), { "--": null, "- x": "x" }, "a label of marks alone");
  assert.deepEqual(of(), {});
});
