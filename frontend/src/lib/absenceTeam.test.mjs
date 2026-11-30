// Unit tests of the admin "Ausencias del equipo" rules (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { absenceDays, absenceStatus, openAbsences, upsertAbsence } from "./absenceLogic.ts";

const row = (user_id, from, until, substitute_id = "sub") => ({ user_id, substitute_id, from, until, active: false });
const day = (y, m, d) => new Date(y, m - 1, d, 0, 0, 0, 0).toISOString();

test("the team list hides delegations that already ended and sorts the rest by start", () => {
  const now = new Date(2026, 11, 10, 12, 0, 0);
  const all = [
    row("late", day(2026, 12, 20), day(2026, 12, 25)),
    row("ended", day(2026, 12, 1), day(2026, 12, 10)), // ended before noon of the 10th
    row("running", day(2026, 12, 8), day(2026, 12, 12)),
    row("early", day(2026, 12, 9), day(2026, 12, 11)),
  ];
  assert.deepEqual(openAbsences(all, now).map((a) => a.user_id), ["running", "early", "late"]);
});

test("a window that has started is active; one that starts later is upcoming", () => {
  const now = new Date(2026, 11, 10, 12, 0, 0);
  assert.equal(absenceStatus(row("a", day(2026, 12, 10), day(2026, 12, 12)), now), "active");
  assert.equal(absenceStatus(row("b", day(2026, 12, 11), day(2026, 12, 12)), now), "upcoming");
});

test("the stored end (next midnight) is shown as the last day included", () => {
  const a = row("a", day(2026, 12, 1), day(2026, 12, 4));
  assert.deepEqual(absenceDays(a), { from: "2026-12-01", until: "2026-12-03" });
});

test("one day away: from and until are the same day", () => {
  const a = row("a", day(2026, 12, 5), day(2026, 12, 6));
  assert.deepEqual(absenceDays(a), { from: "2026-12-05", until: "2026-12-05" });
});

test("saving someone's delegation replaces theirs and puts it first, leaving the others", () => {
  const all = [row("ana", day(2026, 12, 1), day(2026, 12, 2), "x"), row("luis", day(2026, 12, 3), day(2026, 12, 4), "y")];
  const next = row("ana", day(2026, 12, 7), day(2026, 12, 9), "z");
  const out = upsertAbsence(all, next);
  assert.deepEqual(out.map((a) => a.user_id), ["ana", "luis"]);
  assert.equal(out[0].substitute_id, "z");
});
