import test from "node:test";
import assert from "node:assert/strict";
import { claimError, cleanSettings, waitingPeople, sortQueue, mappableOffices, canMap, mappingBody, directoryErrorKey, IGNORE } from "./directoryLogic.ts";

test("claim names follow the server's rule", () => {
  assert.equal(claimError(""), false);
  assert.equal(claimError("  "), false);
  assert.equal(claimError("department"), false);
  assert.equal(claimError("urn:ietf:params:department"), false);
  assert.equal(claimError("https://x.com/claims/dept"), false);
  assert.equal(claimError("not valid!"), true);
  assert.equal(claimError("a".repeat(81)), true);
});

test("settings are sent trimmed", () => {
  assert.deepEqual(cleanSettings({ department_claim: " department ", manager_claim: " " }), { department_claim: "department", manager_claim: "" });
});

test("the queue counts each waiting person once and puts the biggest first", () => {
  const q = [{ key: "a", label: "Alfa", people: ["u1"] }, { key: "b", label: "Beta", people: ["u1", "u2"] }, { key: "c", label: "Cero", people: ["u3", "u4"] }];
  assert.equal(waitingPeople(q), 4);
  assert.deepEqual(sortQueue(q).map((x) => x.key), ["b", "c", "a"]);
  assert.equal(waitingPeople([]), 0);
});

test("the General office can never receive a mapped department", () => {
  const o = [{ id: "general", general: true }, { id: "legal" }, { id: "ventas" }];
  assert.deepEqual(mappableOffices(o).map((x) => x.id), ["legal", "ventas"]);
});

test("the mapping body: an office, or ignore", () => {
  assert.equal(canMap(""), false);
  assert.equal(canMap("legal"), true);
  assert.deepEqual(mappingBody(" Legal ", "legal"), { label: "Legal", office_id: "legal", ignored: false });
  assert.deepEqual(mappingBody("Becarios", IGNORE), { label: "Becarios", office_id: "", ignored: true });
});

test("only the known code has its own sentence", () => {
  assert.equal(directoryErrorKey("invalid"), "dirmap.err.invalid");
  assert.equal(directoryErrorKey("boom"), undefined);
  assert.equal(directoryErrorKey(undefined), undefined);
});
