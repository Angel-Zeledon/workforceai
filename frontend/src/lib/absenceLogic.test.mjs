// Unit tests of the "Cuando no estoy" form rules (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { absenceProblem, dayInput, substituteChoices, windowOf } from "./absenceLogic.ts";
import { behalfLine } from "./inboxLogic.ts";

test("the window covers whole local days: from 00:00 of the first to the end of the last", () => {
  const w = windowOf("2026-12-01", "2026-12-03");
  assert.ok(w);
  const from = new Date(w.from), until = new Date(w.until);
  assert.equal(dayInput(from), "2026-12-01");
  assert.equal(from.getHours(), 0);
  assert.equal(dayInput(until), "2026-12-04"); // until is exclusive: the 3rd is included
  assert.equal(until.getHours(), 0);
  assert.equal(windowOf("", "2026-12-03"), null);
  assert.equal(windowOf("2026-12-01", "ayer"), null);
});

test("what blocks saving: nobody chosen, dates backwards, a window already over", () => {
  const now = new Date(2026, 10, 30, 9, 0);
  assert.equal(absenceProblem("2026-12-01", "2026-12-03", "", now), "substitute");
  assert.equal(absenceProblem("2026-12-05", "2026-12-03", "u2", now), "dates");
  assert.equal(absenceProblem("", "", "u2", now), "dates");
  assert.equal(absenceProblem("2026-11-01", "2026-11-10", "u2", now), "past");
  assert.equal(absenceProblem("2026-11-30", "2026-11-30", "u2", now), null); // today only
  assert.equal(absenceProblem("2026-12-01", "2026-12-03", "u2", now), null);
});

test("who can be a substitute: another member who can decide, by name", () => {
  const ms = [
    { user_id: "me", name: "Yo", email: "", role: "member" },
    { user_id: "b", name: "Beto", email: "", role: "admin" },
    { user_id: "a", name: "Ana", email: "", role: "member" },
    { user_id: "v", name: "Vera", email: "", role: "viewer" },
  ];
  assert.deepEqual(substituteChoices(ms, "me").map((m) => m.user_id), ["a", "b"]);
});

test("the approval card says on whose behalf the reader decides", () => {
  assert.equal(behalfLine({ on_behalf_of: [{ id: "u1", name: "Ana" }, { id: "u2" }] }), "Ana, u2");
  assert.equal(behalfLine({}), "");
});
