// Unit tests of the calendar of a department (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { taskState, needsAttention, byMonth, dueParts, isUrgent, upcoming, addExtra, removeExtra, mergeSuggestions, hourLabel, agentChoices } from "./cyclesLogic.ts";

const task = (active) => ({ text: "x", agent_role: "accounting", audience: "all", hour: 9, offset_bdays: -3, date: "2026-12-14", ...(active ? { active } : {}) });
const act = (over = {}) => ({ trigger_id: "t", enabled: true, agent_id: "a", agent_state: "ok", hour: 9, offset_bdays: -3, instruction: "x", ...over });
const item = (id, date, over = {}) => ({ event_id: id, title: id, date, weekday: 1, days_until: 3, cadence: "monthly", legal: false, ...over });

test("a task goes from off to on, paused, broken or with an agent that left", () => {
  assert.equal(taskState(undefined), "none");
  assert.equal(taskState(task()), "off");
  assert.equal(taskState(task(act())), "on");
  assert.equal(taskState(task(act({ enabled: false }))), "paused");
  assert.equal(taskState(task(act({ broken: true }))), "broken");
  assert.equal(taskState(task(act({ agent_state: "left" }))), "agent_left");
  assert.equal(taskState(task(act({ agent_state: "assistant" }))), "on");
  // a broken schedule wins over everything else
  assert.equal(taskState(task(act({ broken: true, enabled: false, agent_state: "left" }))), "broken");
});

test("attention: broken, agent left, or paused by the system, never a pause by a person", () => {
  assert.equal(needsAttention("broken"), true);
  assert.equal(needsAttention("agent_left"), true);
  assert.equal(needsAttention("paused", task(act({ enabled: false }))), false);
  assert.equal(needsAttention("paused", task(act({ enabled: false, paused_reason: "loop_suspected" }))), true);
  assert.equal(needsAttention("on"), false);
});

test("dates group by month in order, also across the year end", () => {
  const g = byMonth([item("a", "2026-12-14"), item("b", "2026-12-17"), item("c", "2027-01-05")]);
  assert.deepEqual(g.map((x) => [x.month, x.items.length]), [["2026-12", 2], ["2027-01", 1]]);
  assert.deepEqual(byMonth([]), []);
});

test("how far a date is", () => {
  assert.deepEqual(dueParts(0), { key: "cyc.due.today", n: 0 });
  assert.deepEqual(dueParts(1), { key: "cyc.due.tomorrow", n: 1 });
  assert.deepEqual(dueParts(9), { key: "cyc.due.days", n: 9 });
  assert.deepEqual(dueParts(-2), { key: "cyc.due.past", n: 2 });
});

test("urgent: a legal date within a week or a task that needs care", () => {
  assert.equal(isUrgent(item("a", "2026-12-17", { legal: true, days_until: 4 })), true);
  assert.equal(isUrgent(item("a", "2026-12-17", { legal: true, days_until: 20 })), false);
  assert.equal(isUrgent(item("a", "2026-12-17", { task: task(act({ broken: true })) })), true);
  assert.equal(isUrgent(item("a", "2026-12-17")), false);
});

test("the summary shows the next dates, daily checks left out, legal first on a tie", () => {
  const l = upcoming([item("d", "2026-12-14", { cadence: "daily" }), item("b", "2026-12-17"), item("a", "2026-12-17", { legal: true }), item("c", "2026-12-20")], 2);
  assert.deepEqual(l.map((i) => i.event_id), ["a", "b"]);
});

test("own days: bad dates, impossible dates, repeats and empty names are refused", () => {
  assert.equal(addExtra([], "24/12/2026", "x").error, "cyc.extra.badDate");
  assert.equal(addExtra([], "2026-02-30", "x").error, "cyc.extra.badDate");
  assert.equal(addExtra([], "2026-13-01", "x").error, "cyc.extra.badDate");
  assert.equal(addExtra([], "2027-02-29", "x").error, "cyc.extra.badDate"); // 2027 is not a leap year
  assert.equal(addExtra([], "2028-02-29", "x").error, undefined); // 2028 is
  assert.equal(addExtra([], "2026-12-24", "  ").error, "cyc.extra.noName");
  const one = addExtra([], "2026-12-24", " Cierre ");
  assert.deepEqual(one.list, [{ date: "2026-12-24", name: "Cierre" }]);
  assert.equal(addExtra(one.list, "2026-12-24", "otra").error, "cyc.extra.dup");
  const two = addExtra(one.list, "2026-05-02", "Puente");
  assert.deepEqual(two.list.map((e) => e.date), ["2026-05-02", "2026-12-24"]);
  assert.deepEqual(removeExtra(two.list, "2026-05-02").map((e) => e.date), ["2026-12-24"]);
});

test("chat suggestions: the moment of the cycle first, then the usual ones, no repeats, at most four", () => {
  const cyc = [{ text: "Concilia bancos de noviembre", when: "today" }, { text: "concilia bancos de noviembre", when: "soon" }, { text: "Prepara el precálculo", when: "soon" }];
  const out = mergeSuggestions(cyc, ["Revisa gastos", "Prepara el precálculo", "Otra", "Y otra"]);
  assert.deepEqual(out.map((s) => s.text), ["Concilia bancos de noviembre", "Prepara el precálculo", "Revisa gastos", "Otra"]);
  assert.deepEqual(out.map((s) => s.cycle), [true, true, false, false]);
  // nothing from the server: the usual ones stay (the fallback)
  assert.deepEqual(mergeSuggestions([], ["a", "b", "c", "d", "e"]).map((s) => s.text), ["a", "b", "c", "d"]);
  assert.deepEqual(mergeSuggestions([], []), []);
  assert.equal(mergeSuggestions(cyc.concat(cyc, cyc, [{ text: "1" }, { text: "2" }, { text: "3" }]), [], 2).length, 2);
});

test("hours and agent order", () => {
  assert.equal(hourLabel(9), "09:00");
  assert.equal(hourLabel(17), "17:00");
  assert.deepEqual(agentChoices([{ id: "a", role: "hr" }, { id: "b", role: "accounting" }], "accounting").map((a) => a.id), ["b", "a"]);
});
