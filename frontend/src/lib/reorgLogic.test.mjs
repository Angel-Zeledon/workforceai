// Run: node --test src/lib/reorgLogic.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  EMPTY_MOVE, budgetNote, destinations, freePlaces, hasContent, mergeBody, moveBody, moveReady, needsDestination, renamedPositions,
  reorgErrorKey, toggleLeader, workItems, REORG_CODES,
} from "./reorgLogic.ts";

const plan = { applied: false, agent: { id: "a", name: "A" }, from: { id: "d1", name: "Ventas" }, to: { id: "d2", name: "Marketing" },
  responsible_from: { id: "", name: "" }, responsible_to: { id: "u", name: "U" }, pending_tasks: 0, cancelled: 0 };

test("a move needs a destination and, with pending work, the choice to cancel it", () => {
  assert.equal(moveReady(EMPTY_MOVE, plan), false);
  assert.equal(moveReady({ ...EMPTY_MOVE, to: "d2" }, null), false);
  assert.equal(moveReady({ ...EMPTY_MOVE, to: "d2" }, plan), true);
  const busy = { ...plan, pending_tasks: 3 };
  assert.equal(moveReady({ ...EMPTY_MOVE, to: "d2" }, busy), false);
  assert.equal(moveReady({ ...EMPTY_MOVE, to: "d2", pending: "cancel" }, busy), true);
});

test("the bodies match the server contract", () => {
  assert.deepEqual(moveBody({ to: "d2", positionId: "p", responsibleId: "u", pending: "cancel" }, true),
    { to_office: "d2", position_id: "p", responsible_id: "u", pending: "cancel", dry_run: true });
  assert.deepEqual(mergeBody({ into: "d2", keepLeaders: ["u1"] }, false), { into: "d2", keep_leaders: ["u1"], dry_run: false });
  assert.deepEqual(toggleLeader(["a"], "b"), ["a", "b"]);
  assert.deepEqual(toggleLeader(["a", "b"], "a"), ["b"]);
});

test("free places: unlimited is null, the agent itself does not count", () => {
  assert.equal(freePlaces({ capacity: 0, occupants: ["x"] }, "a"), null);
  assert.equal(freePlaces({ capacity: 2, occupants: ["x"] }, "a"), 1);
  assert.equal(freePlaces({ capacity: 1, occupants: ["x"] }, "a"), 0);
  assert.equal(freePlaces({ capacity: 1, occupants: ["a"] }, "a"), 1);
});

test("destinations leave out the office it is in and the ones the person cannot enter", () => {
  const list = [{ id: "d1", can_enter: true }, { id: "d2", can_enter: true }, { id: "d3", can_enter: false }];
  assert.deepEqual(destinations(list, "d1").map((o) => o.id), ["d2"]);
});

const merge = { applied: false, from: { id: "d1", name: "A" }, into: { id: "d2", name: "B" }, agents: [], positions: [], members: [], leaders: [],
  keep_leaders: [], placements: 0, notes: 0, folder: "De A", folders: 0, files: 0, counts: {}, budget: { from_usd: 0, into_usd: 0 }, house_rules: false };

test("an empty department has no content, anything else has", () => {
  assert.equal(hasContent(merge), false);
  assert.equal(hasContent({ ...merge, agents: [{ id: "a", name: "A" }] }), true);
  assert.equal(hasContent({ ...merge, counts: { skills: 2, history: 3 } }), true);
  assert.equal(workItems({ ...merge, counts: { skills: 2, history: 3 } }), 5);
  assert.equal(hasContent({ ...merge, house_rules: true }), true);
  assert.equal(hasContent({ ...merge, positions: null }), false);
});

test("renamed positions and the budget note", () => {
  assert.deepEqual(renamedPositions({ ...merge, positions: [{ name: "X", new_name: "X (A)", occupants: 1 }, { name: "Y", new_name: "Y", occupants: 0 }] }), [{ from: "X", to: "X (A)" }]);
  assert.equal(budgetNote({ from_usd: 100, into_usd: 100 }), "same");
  assert.equal(budgetNote({ from_usd: 0, into_usd: 0 }), "same");
  assert.equal(budgetNote({ from_usd: 0, into_usd: 50 }), "noneFrom");
  assert.equal(budgetNote({ from_usd: 50, into_usd: 0 }), "noneInto");
  assert.equal(budgetNote({ from_usd: 50, into_usd: 80 }), "differs");
});

test("refusals map to their sentence and nothing technical leaks", () => {
  assert.equal(reorgErrorKey({ code: "position_full" }), "reorg.err.position_full");
  assert.equal(reorgErrorKey({ code: "boom" }), null);
  assert.equal(reorgErrorKey(new Error("x")), null);
  assert.equal(needsDestination({ code: "destination_required" }), true);
  assert.equal(needsDestination({ code: "other" }), false);
  assert.ok(REORG_CODES.length > 5);
});
