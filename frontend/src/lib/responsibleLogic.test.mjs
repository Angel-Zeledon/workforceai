// Run: node --test src/lib/responsibleLogic.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { NO_RESPONSIBLE, assignable, filterByResponsible, isUnowned, responsibleChoices, responsibleErrorKey } from "./responsibleLogic.ts";

const list = [
  { id: "a", responsible_id: "u1", responsible_name: "Zoe" },
  { id: "b", responsible_id: "u2", responsible_name: "Ana" },
  { id: "c", responsible_id: "", responsible_missing: true },
  { id: "d" },
];

test("the filter keeps everything, the unowned or one person", () => {
  assert.equal(filterByResponsible(list, "").length, 4);
  assert.deepEqual(filterByResponsible(list, NO_RESPONSIBLE).map((e) => e.id), ["c"]);
  assert.deepEqual(filterByResponsible(list, "u1").map((e) => e.id), ["a"]);
  assert.equal(isUnowned(list[3]), false);
});

test("choices are people by name, never the missing ones", () => {
  assert.deepEqual(responsibleChoices(list), [{ id: "u2", name: "Ana" }, { id: "u1", name: "Zoe" }]);
});

test("assignable lists leaders, members and direction once", () => {
  const p = (id, name) => ({ user_id: id, name });
  const got = assignable({ leads: [p("u1", "Zoe")], members: [p("u1", "Zoe"), p("u2", "Ana")] }, [p("u3", "Mia"), p("u2", "Ana")]);
  assert.deepEqual(got.map((x) => x.user_id), ["u2", "u3", "u1"]);
  assert.deepEqual(assignable(undefined), []);
});

test("errors never show technical text", () => {
  assert.equal(responsibleErrorKey(new Error("PUT /agents/x/responsible -> 403")), "resp.err.forbidden");
  assert.equal(responsibleErrorKey(new Error("-> 400")), "resp.err.invalid");
  assert.equal(responsibleErrorKey(new Error("boom")), "resp.err.generic");
});
