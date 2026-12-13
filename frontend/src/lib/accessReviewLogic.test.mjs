import test from "node:test";
import assert from "node:assert/strict";
import { detailKey, connectorName, percentDone, isLate, daysLeft, pendingSorted, waitingCount, formError, formBody, toggleKind, arErrorKey, EMPTY_FORM } from "./accessReviewLogic.ts";

const NOW = Date.parse("2026-12-09T12:00:00Z");

test("percent done: an empty campaign is done", () => {
  assert.equal(percentDone({ total: 0, pending: 0 }), 100);
  assert.equal(percentDone({ total: 4, pending: 1 }), 75);
  assert.equal(percentDone({ total: 3, pending: 3 }), 0);
});

test("a line is late only while pending and past due", () => {
  assert.equal(isLate({ status: "pending", due_at: "2026-12-01T00:00:00Z" }, NOW), true);
  assert.equal(isLate({ status: "certified", due_at: "2026-12-01T00:00:00Z" }, NOW), false);
  assert.equal(isLate({ status: "pending", due_at: "2026-12-20T00:00:00Z" }, NOW), false);
});

test("days left counts up and goes negative", () => {
  assert.equal(daysLeft("2026-12-19T12:00:00Z", NOW), 10);
  assert.ok(daysLeft("2026-12-01T12:00:00Z", NOW) < 0);
});

test("pending lines come soonest first and the waiting count adds up the campaigns", () => {
  const items = [
    { id: "a", status: "pending", due_at: "2026-12-20T00:00:00Z" },
    { id: "b", status: "certified", due_at: "2026-12-10T00:00:00Z" },
    { id: "c", status: "pending", due_at: "2026-12-12T00:00:00Z" },
  ];
  assert.deepEqual(pendingSorted(items).map((i) => i.id), ["c", "a"]);
  assert.equal(waitingCount([{ campaign: {}, items }, { campaign: {}, items: [items[0]] }]), 3);
});

test("the form is checked before it is sent", () => {
  const ok = { ...EMPTY_FORM, name: "Revisión Q4", deadline: "2026-12-31" };
  assert.equal(formError(ok, "2026-12-09"), "");
  assert.equal(formError({ ...ok, name: " " }, "2026-12-09"), "name");
  assert.equal(formError({ ...ok, kinds: [] }, "2026-12-09"), "kinds");
  assert.equal(formError({ ...ok, deadline: "2026-12-09" }, "2026-12-09"), "deadline");
  assert.equal(formError({ ...ok, deadline: "" }, "2026-12-09"), "deadline");
  assert.equal(formError({ ...ok, escalation_days: "-1" }, "2026-12-09"), "days");
  assert.equal(formError({ ...ok, repeat_days: "1.5" }, "2026-12-09"), "days");
});

test("the body has numbers, not text", () => {
  const b = formBody({ ...EMPTY_FORM, name: " Q4 ", deadline: "2026-12-31", escalation_days: "5", repeat_days: "90" });
  assert.deepEqual(b, { name: "Q4", scope_office: "", kinds: ["member", "agent", "connector"], deadline: "2026-12-31", on_expire: "escalate", escalation_days: 5, repeat_days: 90 });
});

test("kinds toggle keeping their order", () => {
  assert.deepEqual(toggleKind(["member", "agent", "connector"], "agent"), ["member", "connector"]);
  assert.deepEqual(toggleKind(["connector"], "member"), ["member", "connector"]);
});

test("a line says what it grants in words, never in codes", () => {
  assert.equal(detailKey("member", "lead"), "ar.detail.lead");
  assert.equal(detailKey("member", "member"), "ar.detail.member");
  assert.equal(detailKey("agent", "edit"), "ar.detail.edit");
  assert.equal(detailKey("agent", "chat"), "ar.detail.chat");
  assert.equal(detailKey("connector", "Drive · read, write"), "");
  assert.equal(connectorName("Drive · read, write"), "Drive");
});

test("error codes with their own sentence", () => {
  assert.equal(arErrorKey("already_decided"), "ar.err.decided");
  assert.equal(arErrorKey("invalid"), "ar.err.invalid");
  assert.equal(arErrorKey("x"), undefined);
});
