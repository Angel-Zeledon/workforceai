// Unit tests of the temporary helpers and catalog copy phrasing (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { EXTEND_CHOICES, copiedLine, copyNotice, inHand, leftNote, longDate, stayLine, tenureErrKey, untilValid } from "./tenureLogic.ts";

test("the end date is written as a long date in the reader's language", () => {
  assert.equal(longDate("2026-12-31", "es-MX"), "31 de diciembre");
  assert.equal(longDate("2026-12-31", "en-US"), "December 31");
  assert.equal(longDate("2027-01-01", "es-MX"), "1 de enero"); // no time zone shifts the day
  assert.equal(longDate("nonsense", "es-MX"), "nonsense");
});

test("the card line says it ends, and in the past tense once it ended", () => {
  assert.deepEqual(stayLine({ status: "active", ends_on: "2026-12-31" }, "es-MX"), { key: "helper2.ends", vars: { date: "31 de diciembre" } });
  assert.equal(stayLine({ status: "ending", ends_on: "2026-12-31" }).key, "helper2.ends");
  assert.equal(stayLine({ status: "ended", ends_on: "2026-12-31" }).key, "helper2.ended");
});

test("the reminder appears only while it is about to end", () => {
  assert.equal(leftNote({ status: "active", days_left: 10 }), null);
  assert.equal(leftNote({ status: "ended", days_left: -1 }), null);
  assert.equal(leftNote({ status: "ending", days_left: 0 }).key, "helper2.left.today");
  assert.equal(leftNote({ status: "ending", days_left: 1 }).key, "helper2.left.tomorrow");
  assert.deepEqual(leftNote({ status: "ending", days_left: 3 }), { key: "helper2.left.days", vars: { n: 3 } });
});

test("an ended helper says which work it finishes: named for managers, counted for the rest, never for a working one", () => {
  assert.equal(inHand({ status: "active", in_progress_count: 2 }), null);
  assert.equal(inHand({ status: "ended", in_progress_count: 0 }).key, "helper2.inHand.none");
  const named = inHand({ status: "ended", in_progress_count: 2, in_progress: [{ id: "1", title: "Conciliar bancos" }, { id: "2", title: "Cierre" }] });
  assert.equal(named.key, "helper2.inHand.named");
  assert.equal(named.vars.titles, "Conciliar bancos, Cierre");
  assert.equal(inHand({ status: "ended", in_progress_count: 2 }).key, "helper2.inHand.count");
});

test("a copy says where it came from and the notice names the department it is created in", () => {
  assert.deepEqual(copiedLine({ name: "Valeria", office_name: "Legal" }), { key: "helper2.copied", vars: { name: "Valeria", office: "Legal" } });
  assert.deepEqual(copyNotice("Ventas"), { key: "helper2.copy.notice", vars: { office: "Ventas" } });
});

test("a date for 'hasta' must be complete, not past and within the longest stay", () => {
  assert.equal(untilValid("2026-12-07", "2026-12-07", 180), true);
  assert.equal(untilValid("2026-12-06", "2026-12-07", 180), false);
  assert.equal(untilValid("2026-12-0", "2026-12-07", 180), false);
  assert.equal(untilValid("", "2026-12-07", 180), false);
  assert.equal(untilValid("2027-06-04", "2026-12-07", 180), true); // day 180
  assert.equal(untilValid("2027-06-05", "2026-12-07", 180), false);
  assert.deepEqual([...EXTEND_CHOICES], [3, 7, 14, 30]);
});

test("errors are phrased by the backend's code, then by the status, never by their text", () => {
  assert.equal(tenureErrKey({ status: 400, code: "too_long", message: "PUT /x -> 400" }), "helper2.err.too_long");
  assert.equal(tenureErrKey({ status: 400, code: "past_date" }), "helper2.err.past_date");
  assert.equal(tenureErrKey({ status: 403 }), "helper2.err.forbidden");
  assert.equal(tenureErrKey({ status: 404 }), "helper2.err.notfound");
  assert.equal(tenureErrKey({ status: 500, code: "internal" }), "helper2.err.generic");
  assert.equal(tenureErrKey(new Error("boom")), "helper2.err.generic");
});
