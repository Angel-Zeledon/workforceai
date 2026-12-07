// Run: node --test src/lib/agentBulkLogic.test.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";
import {
  REASONS, changesOf, cloneTargets, emptyForm, fieldKey, formIssue, nothingToDo, parseBudget, pickAgents, previewParts, reasonKey, request,
  toggleId, toggleMany,
} from "./agentBulkLogic.ts";

const es = JSON.parse(fs.readFileSync(new URL("./i18n/es.json", import.meta.url), "utf8"));
const en = JSON.parse(fs.readFileSync(new URL("./i18n/en.json", import.meta.url), "utf8"));
const pt = JSON.parse(fs.readFileSync(new URL("./i18n/pt.json", import.meta.url), "utf8"));

test("only what is ticked is sent", () => {
  const f = emptyForm();
  assert.deepEqual(changesOf(f), {});
  assert.equal(formIssue(f), "none");
  f.tone = { on: true, value: "mx" };
  f.level = { on: false, value: "alone" }; // chosen but not ticked: not sent
  f.budget = { on: true, value: "50" };
  f.skillsAdd = ["s1"];
  f.connRemove = ["c1"];
  assert.deepEqual(changesOf(f), { tone: "mx", monthly_budget_usd: 50, skills_add: ["s1"], connections_remove: ["c1"] });
  assert.equal(formIssue(f), null);
});

test("the cap must be a number; 0 is a real answer (it removes the cap)", () => {
  assert.equal(parseBudget("50"), 50);
  assert.equal(parseBudget(" 12,5 "), 12.5);
  assert.equal(parseBudget("0"), 0);
  for (const bad of ["", "abc", "-3", "1e3", "5.123", "2000000"]) assert.equal(parseBudget(bad), null, bad);
  const f = emptyForm();
  f.budget = { on: true, value: "0" };
  assert.deepEqual(changesOf(f), { monthly_budget_usd: 0 });
  f.budget.value = "mucho";
  assert.equal(formIssue(f), "budget");
  assert.deepEqual(changesOf(f), {});
});

test("adding and removing the same thing is refused before asking the server", () => {
  const f = emptyForm();
  f.skillsAdd = ["a", "b"];
  f.skillsRemove = ["b"];
  assert.equal(formIssue(f), "overlap");
  f.skillsRemove = ["c"];
  assert.equal(formIssue(f), null);
  f.connAdd = ["x"];
  f.connRemove = ["x"];
  assert.equal(formIssue(f), "overlap");
});

test("the request is a preview unless it says otherwise, and never repeats an agent", () => {
  const f = emptyForm();
  f.level = { on: true, value: "suggest" };
  const r = request(["a", "b", "a"], f, true);
  assert.deepEqual(r, { agent_ids: ["a", "b"], changes: { level: "suggest" }, dry_run: true });
  assert.equal(request(["a"], f, false).dry_run, false);
});

test("marking by ticking, by department and by position", () => {
  assert.deepEqual(toggleId(["a"], "b"), ["a", "b"]);
  assert.deepEqual(toggleId(["a", "b"], "a"), ["b"]);
  assert.deepEqual(toggleMany(["a"], ["a", "b", "c"]), ["a", "b", "c"]); // some marked: mark all
  assert.deepEqual(toggleMany(["a", "b", "c", "z"], ["a", "b", "c"]), ["z"]); // all marked: unmark them
  assert.deepEqual(toggleMany([], []), []);
  const entries = [{ id: "a", office_id: "legal" }, { id: "b", office_id: "legal" }, { id: "c", office_id: "finanzas" }, { id: "d" }];
  const pos = { a: "p1", b: "p2" };
  assert.deepEqual(pickAgents(entries, "legal", pos, ""), ["a", "b"]);
  assert.deepEqual(pickAgents(entries, "legal", pos, "p2"), ["b"]);
  assert.deepEqual(pickAgents(entries, "general", {}, ""), ["d"]); // an agent with no office is General's
  assert.deepEqual(pickAgents(entries, "finanzas", pos, "p1"), []);
});

const answer = (agents) => {
  const sum = { total: agents.length, change: 0, same: 0, refused: 0, partial: 0 };
  for (const a of agents) sum[a.status]++;
  return { dry_run: true, agents, summary: sum };
};
const ag = (id, status, changes) => ({ id, name: id, office_id: "legal", office_name: "Legal", status, changes });

test("the preview says how many change and why the others do not, once per reason", () => {
  const a = answer([
    ag("a", "change", [{ field: "level", status: "change" }]),
    ag("b", "change", [{ field: "level", status: "change" }]),
    ag("c", "refused", [{ field: "level", status: "refused", reason: "ceiling" }]),
    ag("d", "refused", [{ field: "level", status: "refused", reason: "ceiling" }]),
    ag("e", "partial", [{ field: "tone", status: "change" }, { field: "level", status: "refused", reason: "lead_raise" }]),
    ag("f", "same", [{ field: "level", status: "same" }]),
  ]);
  const p = previewParts(a);
  assert.equal(p.change, 3); // a, b and the partial one
  assert.equal(p.same, 1);
  assert.deepEqual(p.refusals.map((r) => [r.key, r.count]), [["agbulk.reason.ceiling", 2], ["agbulk.reason.lead_raise_level", 1]]);
  assert.equal(nothingToDo(a), false);
  assert.equal(nothingToDo(answer([ag("c", "refused", [{ field: "all", status: "refused", reason: "no_rights" }])])), true);
});

test("a responsible's refusal names what is being raised; an agent that is not theirs says so", () => {
  assert.equal(reasonKey("level", "lead_raise"), "agbulk.reason.lead_raise_level");
  assert.equal(reasonKey("budget", "lead_raise"), "agbulk.reason.lead_raise_budget");
  assert.equal(reasonKey("all", "no_rights"), "agbulk.reason.no_rights_agent");
  assert.equal(reasonKey("tone", "no_rights"), "agbulk.reason.no_rights");
  assert.equal(reasonKey("level", "something_new"), "agbulk.reason.failed"); // never a raw code
  assert.equal(reasonKey("level", undefined), "agbulk.reason.failed");
});

test("every reason, field and text the screen uses exists in the three languages", () => {
  const keys = new Set();
  for (const r of REASONS) for (const f of ["level", "budget", "all", "tone"]) keys.add(reasonKey(f, r));
  for (const f of ["tone", "level", "budget", "skill_add", "skill_remove", "connection_add", "connection_remove", "all"]) keys.add(fieldKey(f));
  for (const k of ["agbulk.issue.none", "agbulk.issue.budget", "agbulk.issue.overlap", "agbulk.state.change", "agbulk.state.done", "agbulk.state.same"]) keys.add(k);
  for (const k of keys) for (const [name, cat] of [["es", es], ["en", en], ["pt", pt]]) assert.ok(cat[k], `${name}: ${k}`);
  // the plural pairs the screen asks for with {count}
  for (const base of ["agbulk.marked", "agbulk.panel.title", "agbulk.apply", "agbulk.done", "agbulk.sum.change", "agbulk.sum.changed", "agbulk.sum.same", "agbulk.sum.refused", "agbulk.clone.skipped"])
    for (const cat of [es, en, pt]) assert.ok(cat[`${base}_one`] && cat[`${base}_other`], base);
});

test("the three catalogs carry the same agbulk keys and placeholders", () => {
  const own = (c) => Object.keys(c).filter((k) => k.startsWith("agbulk.")).sort();
  assert.deepEqual(own(en), own(es));
  assert.deepEqual(own(pt), own(es));
  const ph = (v) => (v.match(/\{\w+\}/g) || []).sort().join(",");
  for (const k of own(es)) { assert.equal(ph(en[k]), ph(es[k]), k); assert.equal(ph(pt[k]), ph(es[k]), k); }
});

test("clone goes to the departments the person manages; the direction may choose any", () => {
  const offs = [{ id: "general", can_manage: true, general: true }, { id: "legal", can_manage: true, general: false }, { id: "fin", can_manage: false, general: false }];
  assert.deepEqual(cloneTargets(offs, true).map((o) => o.id), ["general", "legal", "fin"]);
  assert.deepEqual(cloneTargets(offs, false).map((o) => o.id), ["legal"]);
});
