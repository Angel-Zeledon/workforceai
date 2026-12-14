import test from "node:test";
import assert from "node:assert/strict";
import { normalizeStatus, unreachable, worst, openIncidents, pastIncidents, COMPONENT_IDS } from "./publicStatusLogic.ts";

test("a healthy answer lists the four components in order", () => {
  const s = normalizeStatus({
    updated_at: "2026-12-13T10:00:00Z", overall: "operational",
    components: [{ id: "database", name: "DB", state: "operational" }, { id: "app", name: "A", state: "operational" }, { id: "api", name: "P", state: "operational" }, { id: "runtime", name: "R", state: "operational" }],
    incidents: [],
  });
  assert.deepEqual(s.components.map((c) => c.id), [...COMPONENT_IDS]);
  assert.equal(s.overall, "operational");
});

test("garbage never throws and never claims everything is fine", () => {
  for (const raw of [null, undefined, 42, "x", [], { components: "no" }, { components: [null, 3, { id: 5 }] }]) {
    const s = normalizeStatus(raw);
    assert.equal(s.components.length, 4);
    assert.notEqual(s.overall, "operational");
  }
});

test("a state the server invents is unknown, not operational", () => {
  const s = normalizeStatus({ components: [{ id: "api", state: "on fire" }] });
  assert.equal(s.components.find((c) => c.id === "api").state, "unknown");
});

test("worst picks down over degraded over unknown", () => {
  const c = (state) => ({ id: "x", name: "", state });
  assert.equal(worst([c("operational"), c("degraded")]), "degraded");
  assert.equal(worst([c("operational"), c("down"), c("degraded")]), "down");
  assert.equal(worst([c("unknown"), c("unknown")]), "unknown");
  assert.equal(worst([c("operational"), c("unknown")]), "degraded");
});

test("when the status request fails the API shows as down and nothing is invented", () => {
  const s = unreachable();
  assert.equal(s.components.find((c) => c.id === "api").state, "down");
  assert.equal(s.components.find((c) => c.id === "database").state, "unknown");
  assert.equal(s.overall, "down");
});

test("incidents: malformed ones are dropped, open and past are split", () => {
  const s = normalizeStatus({
    overall: "degraded",
    incidents: [
      { id: "1", title: "Lentitud", state: "investigating", impact: "major", components: ["api", 3] },
      { id: "2", title: "Antes", state: "resolved", resolved_at: "2026-12-01T00:00:00Z" },
      { id: "", title: "sin id" }, { id: "3" },
    ],
  });
  assert.equal(s.incidents.length, 2);
  assert.equal(openIncidents(s).length, 1);
  assert.deepEqual(openIncidents(s)[0].components, ["api"]);
  assert.equal(pastIncidents(s).length, 1);
});
