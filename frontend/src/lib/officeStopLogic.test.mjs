import test from "node:test";
import assert from "node:assert/strict";
import { readStops, stopFor, chainOf, mayStop } from "./officeStopLogic.ts";

const rows = [
  { id: "general", general: true },
  { id: "fin", parent_id: "general" },
  { id: "ap", parent_id: "fin" },
  { id: "ap-nat", parent_id: "ap" },
  { id: "ventas", parent_id: "general" },
];
const S = (office_id) => ({ office_id, name: office_id, reason: "x", stopped_by: "u", stopped_at: "", can_resume: true });

test("the chain of a department goes up to General", () => {
  assert.deepEqual(chainOf(rows, "ap-nat"), ["ap-nat", "ap", "fin", "general"]);
  assert.deepEqual(chainOf(rows, "general"), ["general"]);
  assert.deepEqual(chainOf(rows, "nope"), ["nope"]);
});

test("a stop above holds for everything under it, and says whether it is the own one", () => {
  const stops = [S("fin")];
  const chain = chainOf(rows, "ap-nat");
  const hit = stopFor(stops, chain);
  assert.equal(hit.stop.office_id, "fin");
  assert.equal(hit.own, false);
  assert.equal(stopFor(stops, chainOf(rows, "ventas")), null);
  assert.equal(stopFor([S("ap-nat")], chain).own, true);
  assert.equal(stopFor([S("general")], chainOf(rows, "ventas")).stop.office_id, "general");
});

test("anything odd from the server is an empty list; only direction or the leader may stop", () => {
  assert.deepEqual(readStops(null), { stops: [], all: false, manageable: [] });
  assert.deepEqual(readStops({ stops: "x", manageable: 3 }), { stops: [], all: false, manageable: [] });
  assert.equal(mayStop({ stops: [], all: true, manageable: [] }, "fin", false), true);
  assert.equal(mayStop({ stops: [], all: false, manageable: ["ap"] }, "ap", false), true);
  assert.equal(mayStop({ stops: [], all: false, manageable: ["ap"] }, "fin", false), false);
  assert.equal(mayStop({ stops: [], all: false, manageable: ["general"] }, "general", true), false);
});
