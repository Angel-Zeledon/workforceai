import test from "node:test";
import assert from "node:assert/strict";
import { parseAllow, parsePorts, allowProblem, sortCosts } from "./extNetLogic.ts";

test("the allowlist is cleaned and de-duplicated", () => {
  assert.deepEqual(parseAllow("10.20.0.0/16\n ERP.corp.local ,10.20.0.0/16;\n\n"), ["10.20.0.0/16", "erp.corp.local"]);
  assert.deepEqual(parseAllow("  "), []);
});

test("ports are numbers between 1 and 65535", () => {
  assert.deepEqual(parsePorts("8443, 9000 8443"), { ports: [8443, 9000], bad: false });
  assert.equal(parsePorts("80, abc").bad, true);
  assert.equal(parsePorts("70000").bad, true);
  assert.deepEqual(parsePorts(""), { ports: [], bad: false });
});

test("never-allowed ranges are refused before sending, and an enabled option needs a list", () => {
  assert.equal(allowProblem(["169.254.169.254"], true), "extnet.err.never");
  assert.equal(allowProblem(["127.0.0.1"], true), "extnet.err.never");
  assert.equal(allowProblem(["localhost"], true), "extnet.err.never");
  assert.equal(allowProblem(["0.0.0.0/0"], true), "extnet.err.all");
  assert.equal(allowProblem([], true), "extnet.err.empty");
  assert.equal(allowProblem([], false), "");
  assert.equal(allowProblem(["10.20.0.0/16", "erp.corp.local"], true), "");
});

test("costs are listed biggest first", () => {
  const r = sortCosts([{ office_id: "a", office_name: "A", calls: 1, answered: 1, cost_usd: 1 }, { office_id: "b", office_name: "B", calls: 1, answered: 1, cost_usd: 5 }]);
  assert.equal(r[0].office_id, "b");
});
