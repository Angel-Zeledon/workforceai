// Run: node --test src/lib/agentLifecycleLogic.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { EMPTY_FORM, retireBody, retireReady, sortRetired } from "./agentLifecycleLogic.ts";

const cands = [{ id: "a1", name: "Raúl", title: "Analista" }];

test("the default decisions keep everything: archive the memory, cancel the work", () => {
  assert.equal(retireReady(EMPTY_FORM, cands), true);
  assert.deepEqual(retireBody(EMPTY_FORM), { note: "", memory: { choice: "archive" }, tasks: { choice: "cancel" } });
});

test("a hand-over or a reassignment needs somebody of the department who takes it", () => {
  assert.equal(retireReady({ ...EMPTY_FORM, memory: "handover" }, cands), false);
  assert.equal(retireReady({ ...EMPTY_FORM, memory: "handover", memoryTo: "other" }, cands), false);
  assert.equal(retireReady({ ...EMPTY_FORM, memory: "handover", memoryTo: "a1" }, cands), true);
  assert.equal(retireReady({ ...EMPTY_FORM, tasks: "reassign" }, cands), false);
  assert.equal(retireReady({ ...EMPTY_FORM, tasks: "reassign", tasksTo: "a1" }, []), false);
  assert.equal(retireReady({ ...EMPTY_FORM, tasks: "reassign", tasksTo: "a1" }, cands), true);
});

test("the body names who takes it only when something is handed over; the reason is trimmed", () => {
  const b = retireBody({ memory: "handover", memoryTo: "a1", tasks: "reassign", tasksTo: "a1", note: "  ya no hace falta " });
  assert.deepEqual(b, { note: "ya no hace falta", memory: { choice: "handover", to: "a1" }, tasks: { choice: "reassign", to: "a1" } });
  // a leftover choice of a person that was changed back is not sent
  assert.deepEqual(retireBody({ ...EMPTY_FORM, memory: "delete", memoryTo: "a1", tasksTo: "a1" }).memory, { choice: "delete" });
});

test("the list shows the newest retirement first", () => {
  const l = sortRetired([
    { id: "x", name: "B", retired_at: "2026-12-01T10:00:00Z" },
    { id: "y", name: "A", retired_at: "2026-12-05T10:00:00Z" },
    { id: "z", name: "A", retired_at: "2026-12-01T10:00:00Z" },
  ]);
  assert.deepEqual(l.map((x) => x.id), ["y", "z", "x"]);
});
