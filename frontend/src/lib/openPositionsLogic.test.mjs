// Run: node --test src/lib/openPositionsLogic.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { deleteNeedsDestination, destinationChosen, freePlaces, hasFreePlace, losesSomething, mayHireHere, moveChoices, openPositions, suggestedSpecialty } from "./openPositionsLogic.ts";

test("without a capacity a position is unlimited and always has room", () => {
  assert.equal(freePlaces({ occupants: ["a", "b"] }), null);
  assert.equal(freePlaces({ occupants: [], capacity: 0 }), null);
  assert.equal(hasFreePlace({ occupants: ["a", "b", "c"] }), true);
});

test("with a capacity the free places are counted and never negative", () => {
  assert.equal(freePlaces({ occupants: ["a"], capacity: 3 }), 2);
  assert.equal(freePlaces({ occupants: ["a", "b"], capacity: 1 }), 0);
  assert.equal(hasFreePlace({ occupants: ["a"], capacity: 1 }), false);
  const ps = [{ id: "1", name: "x", occupants: ["a"], capacity: 1 }, { id: "2", name: "y", occupants: [], capacity: 2 }, { id: "3", name: "z", occupants: [] }];
  assert.deepEqual(openPositions(ps).map((p) => p.id), ["2", "3"]);
});

test("the suggested specialty is read from either field and is empty when missing", () => {
  assert.equal(suggestedSpecialty({}), "");
  assert.equal(suggestedSpecialty(undefined), "");
  assert.equal(suggestedSpecialty({ suggested_template: "accountant" }), "accountant");
  assert.equal(suggestedSpecialty({ suggested_specialty: " lawyer " }), "lawyer");
});

test("a leader hires only where the direction delegated it; the direction always", () => {
  const dept = { can_enter: true, can_manage: true, general: false };
  assert.equal(mayHireHere(dept, true, false), true);
  assert.equal(mayHireHere(dept, false, false), false);
  assert.equal(mayHireHere(dept, false, true), true);
  assert.equal(mayHireHere({ ...dept, general: true }, false, true), false);
  assert.equal(mayHireHere({ ...dept, can_manage: false }, false, true), false);
  assert.equal(mayHireHere({ ...dept, can_enter: false }, true, true), false);
});

test("deleting asks for a destination only when someone holds the position", () => {
  assert.equal(deleteNeedsDestination({ occupants: [] }), false);
  assert.equal(deleteNeedsDestination({ occupants: ["a"] }), true);
  assert.deepEqual(moveChoices([{ id: "1" }, { id: "2" }], "1"), [{ id: "2" }]);
  assert.equal(destinationChosen(""), false);
  assert.equal(destinationChosen("none"), true);
  assert.equal(losesSomething({ skills_removed: [], folders: [] }), false);
  assert.equal(losesSomething({ skills_removed: ["x"], folders: [] }), true);
});
