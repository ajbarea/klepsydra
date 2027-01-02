// docs/games/vessels.md tells the story of the year's vessels: its table says what the calendar says, month by month.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { LIQUIDS } from "./fleet/games/liquids.js";
import { VESSELS } from "./fleet/games/vessels.js";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

test("the page on the vessels has each month's vessel, its use and its liquid as the calendar has them", () => {
  const page = readFileSync(new URL("../docs/games/vessels.md", import.meta.url), "utf8");
  const rows = page.split(/\r?\n/).filter((line) => line.startsWith("|")); // the page's one table, its head too: an extra row fails
  assert.deepEqual(rows, [
    "| Month | Vessel | What it was for | Filled with |",
    "|---|---|---|---|",
    ...VESSELS.map((v, i) => `| ${MONTHS[i]} | ${v.name} | ${v.use} | ${LIQUIDS[v.liquid].name} |`),
  ]);
});
