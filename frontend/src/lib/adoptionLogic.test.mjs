// Unit tests of the adoption tab logic (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { activePct, barPct, weekLabel, decisionTimeParts, csvCell, weeksCsv, notStartedCsv } from "./adoptionLogic.ts";

const week = (o) => ({ start: "2030-02-18", active_people: 2, conversations: 5, requests_done: 1, approvals_decided: 0, avg_decision_hours: null, ...o });
const dept = (o) => ({ id: "legal", name: "Legal", general: false, visibility: "open", counts_only: false, people: 4, active_people_range: 2, not_started_count: 1,
  not_started: [{ user_id: "u1", name: "Ana" }], certified: 1, weeks: [week({})], totals: { conversations: 5, requests_done: 1, approvals_decided: 0, avg_decision_hours: null },
  top_agents: [], agents_used: 0, ...o });

test("the share of active people is whole, capped and safe without people", () => {
  assert.equal(activePct(1, 3), 33);
  assert.equal(activePct(5, 4), 100);
  assert.equal(activePct(0, 0), 0);
});

test("a bar is proportional and a small value is still seen", () => {
  assert.equal(barPct(5, 10), 50);
  assert.equal(barPct(1, 1000), 2);
  assert.equal(barPct(0, 10), 0);
  assert.equal(barPct(3, 0), 0);
});

test("the week label is cut in UTC", () => {
  assert.match(weekLabel("2030-02-18", "en"), /Feb/);
  assert.match(weekLabel("2030-02-18", "en"), /18/);
  assert.equal(weekLabel("nonsense", "en"), "nonsense");
});

test("decision time is said in minutes below an hour", () => {
  assert.deepEqual(decisionTimeParts(null), { unit: "none", n: 0 });
  assert.deepEqual(decisionTimeParts(0.5), { unit: "min", n: 30 });
  assert.deepEqual(decisionTimeParts(3.04), { unit: "hours", n: 3 });
});

test("csv cells are quoted and cannot run as a formula", () => {
  assert.equal(csvCell("a,b"), '"a,b"');
  assert.equal(csvCell('say "hi"'), '"say ""hi"""');
  assert.equal(csvCell("=HYPERLINK(1)"), "'=HYPERLINK(1)");
  assert.equal(csvCell(-3), "-3");
  assert.equal(csvCell(null), "");
});

const L = { department: "Department", week: "Week", people: "People", active: "Active", conversations: "Conversations", done: "Done", decided: "Decided", hours: "Hours", general: "General" };

test("the weekly csv has a row per department and week and names General in the viewer language", () => {
  const csv = weeksCsv([dept({ general: true, name: "General" }), dept({ weeks: [week({}), week({ start: "2030-02-25", avg_decision_hours: 2.5 })] })], L);
  const lines = csv.trim().split("\r\n");
  assert.equal(lines.length, 4);
  assert.equal(lines[0], "Department,Week,People,Active,Conversations,Done,Decided,Hours");
  assert.equal(lines[1], "General,2030-02-18,4,2,5,1,0,");
  assert.equal(lines[3], "Legal,2030-02-25,4,2,5,1,0,2.5");
});

test("the csv of people who have not started lists names only where there are some", () => {
  const csv = notStartedCsv([dept({}), dept({ id: "p", name: "Privada", counts_only: true, not_started: [] })], { department: "Department", person: "Person", general: "General" });
  assert.equal(csv, "Department,Person\r\nLegal,Ana\r\n");
});
