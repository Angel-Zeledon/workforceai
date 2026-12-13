// Unit tests of the department tree: the tree of direction and the move preview (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { buildTree, visibleNodes, branchIds, hasTree, nodeTotals } from "./directionLogic.ts";
import { archiveLines, daysLeft, recoveryLine, ceilingChoices, loweredLine, sharesToSend, sharesTotal, splitProblem, shareAmount, unassignedUsd, previewLines, canConfirmMove, destinations, branchErrorKey, isTreeChanged, previewFromError, blockerLine, BRANCH_CODES } from "./branchLogic.ts";

const row = (id, name, parent_id = "", o = {}) => ({ id, name, general: false, visibility: "open", leads: [], people: 1, agents: 1, work_in_progress: 0,
  pending_approvals: 0, oldest_pending_at: null, spent_month_usd: 0, certified: null, folder_path: "", needs_attention: false, parent_id, ...o });
const rows = [
  row("g", "General", "", { general: true }),
  row("fin", "Finanzas"), row("cxp", "Cuentas por pagar", "fin"), row("prov", "Proveedores", "cxp"), row("tes", "Tesorería", "fin"), row("ven", "Ventas"),
];

test("the rows become a tree under General, siblings by name", () => {
  const t = buildTree(rows);
  assert.equal(t.length, 1);
  assert.equal(t[0].row.id, "g");
  assert.deepEqual(t[0].children.map((n) => n.row.id), ["fin", "ven"]);
  assert.deepEqual(t[0].children[0].children.map((n) => n.row.id), ["cxp", "tes"]);
  assert.equal(t[0].children[0].children[0].children[0].level, 3);
});

test("a collapsed branch hides what is under it", () => {
  const t = buildTree(rows);
  assert.deepEqual(visibleNodes(t, new Set()).map((n) => n.row.id), ["g", "fin", "cxp", "prov", "tes", "ven"]);
  assert.deepEqual(visibleNodes(t, new Set(["fin"])).map((n) => n.row.id), ["g", "fin", "ven"]);
});

test("an unknown parent hangs from General and a loop in the data is cut, never followed", () => {
  const odd = [row("g", "General", "", { general: true }), row("a", "A", "ghost"), row("x", "X", "y"), row("y", "Y", "x"), row("self", "Self", "self")];
  const ids = visibleNodes(buildTree(odd), new Set()).map((n) => n.row.id);
  assert.deepEqual([...ids].sort(), ["a", "g", "self", "x", "y"]);
  assert.equal(new Set(ids).size, ids.length);
});

test("a 50-level chain is drawn without running away", () => {
  const chain = [row("g", "General", "", { general: true })];
  for (let i = 0; i < 50; i++) chain.push(row(`d${i}`, `D${i}`, i === 0 ? "" : `d${i - 1}`));
  const nodes = visibleNodes(buildTree(chain), new Set());
  assert.equal(nodes.length, 51);
});

test("the branch of a department is itself and what hangs from it; the places exclude it", () => {
  const t = buildTree(rows);
  const b = branchIds(t, "fin");
  assert.deepEqual([...b].sort(), ["cxp", "fin", "prov", "tes"]);
  const places = destinations(rows, b, "g").map((r) => r.id);
  assert.deepEqual(places.sort(), ["ven"]);
  assert.deepEqual(destinations(rows, branchIds(t, "prov"), "cxp").map((r) => r.id).sort(), ["fin", "g", "tes", "ven"]);
});

test("the tree is only offered when the server sends it, and the totals fall back to the row", () => {
  assert.equal(hasTree([row("a", "A"), row("b", "B")]), false);
  assert.equal(hasTree(rows), true);
  assert.equal(nodeTotals(row("a", "A", "", { people: 4, agents: 2, spent_month_usd: 3 })).people, 4);
  assert.equal(nodeTotals(row("a", "A", "", { branch: { departments: 3, people: 9, agents: 5, work_in_progress: 0, pending_approvals: 1, spent_month_usd: 7 } })).departments, 3);
});

const preview = (o = {}) => ({ token: "t1", office: { id: "cxp", name: "Cuentas" }, from_parent: { id: "fin", name: "Finanzas" }, to_parent: { id: "ven", name: "Ventas" },
  from_path: "Finanzas › Cuentas", to_path: "Ventas › Cuentas", depth: { before: 2, after: 2, max: 6 }, departments: 2, people: 3, agents: 4, pending_approvals: 0,
  leaders: { lose: [], gain: [] }, rules: [], visibility: { before: "open", after: "open" },
  budget: { direction: "same", above_before_usd: 0, above_after_usd: 0, allocated_usd: 0, split_share_lost: false },
  autonomy: { before: "", after: "", direction: "same", lowered_total: 0, lowered: [] }, blockers: [], ...o });

test("the preview says only what changes", () => {
  assert.deepEqual(previewLines(preview()).map((l) => l.key), ["branch.pv.where", "branch.pv.size"]);
  const keys = previewLines(preview({
    pending_approvals: 2, leaders: { lose: [{ id: "u1", name: "Ana" }], gain: [{ id: "u2", name: "Beto" }] },
    rules: [{ office: { id: "ven", name: "Ventas" }, change: "added" }], visibility: { before: "open", after: "private" },
    budget: { direction: "stricter", above_before_usd: 0, above_after_usd: 500, allocated_usd: 0, split_share_lost: true },
    autonomy: { before: "", after: "suggest", direction: "stricter", lowered_total: 3, lowered: [] },
  })).map((l) => l.key);
  assert.deepEqual(keys, ["branch.pv.where", "branch.pv.size", "branch.pv.pending.other", "branch.pv.leaderLose", "branch.pv.leaderGain", "branch.pv.ruleAdded",
    "branch.pv.becomesPrivate", "branch.pv.budgetStricter", "branch.pv.shareLost", "branch.pv.autonomyStricter"]);
});

test("the move is confirmed only for the preview that was read, with nothing blocking", () => {
  assert.equal(canConfirmMove(null, "a", "a"), false);
  assert.equal(canConfirmMove(preview(), "ven", "ven"), true);
  assert.equal(canConfirmMove(preview(), "tes", "ven"), false); // the destination changed after reading
  assert.equal(canConfirmMove(preview({ blockers: [{ code: "legal_hold" }] }), "ven", "ven"), false);
});

test("refusals have a sentence and tree_changed carries the new preview", () => {
  assert.equal(branchErrorKey({ code: "over_100" }), "branch.err.over_100");
  assert.equal(branchErrorKey({ code: "something_new" }), null);
  assert.equal(branchErrorKey(new Error("x")), null);
  const err = { code: "tree_changed", body: { details: preview({ token: "t2" }) } };
  assert.equal(isTreeChanged(err), true);
  assert.equal(previewFromError(err).token, "t2");
  assert.equal(previewFromError({ code: "tree_changed" }), null);
  assert.equal(blockerLine({ code: "legal_hold", department: { id: "x", name: "Legal" } }).key, "branch.block.legal_hold");
  assert.ok(BRANCH_CODES.every((c) => /^[a-z_0-9]+$/.test(c)));
});

const DAY = 86400_000;
const NOW = Date.parse("2026-12-09T12:00:00Z");

test("closing: what it says, and the days left to restore", () => {
  const p = { token: "t", office: { id: "c", name: "Cuentas" }, departments: [{ id: "c", name: "Cuentas" }, { id: "p", name: "Prov" }], members: 3, blockers: [] };
  assert.deepEqual(archiveLines(p).map((l) => l.key), ["branch.ar.what", "branch.ar.kept", "branch.ar.members"]);
  assert.deepEqual(archiveLines({ ...p, members: 0 }).map((l) => l.key), ["branch.ar.what", "branch.ar.kept"]);
  assert.equal(daysLeft(new Date(NOW + 29.2 * DAY).toISOString(), NOW), 30);
  assert.equal(daysLeft(new Date(NOW - DAY).toISOString(), NOW), 0);
  assert.equal(daysLeft("nonsense", NOW), 0);
  assert.equal(recoveryLine({ can_restore: true, recover_until: new Date(NOW + 12 * DAY).toISOString() }, NOW).key, "branch.cl.days");
  assert.equal(recoveryLine({ can_restore: true, recover_until: new Date(NOW + 0.5 * DAY).toISOString() }, NOW).key, "branch.cl.lastDay");
  assert.equal(recoveryLine({ can_restore: false, recover_until: "" }, NOW).key, "branch.cl.over");
});

test("a leader can only lower the ceiling; the direction can raise or remove it; nobody passes what is inherited", () => {
  assert.deepEqual(ceilingChoices({ own: "rules", inherited: "", can_loosen: false }), ["suggest", "approve_each", "rules"]);
  assert.deepEqual(ceilingChoices({ own: "", inherited: "", can_loosen: false }), ["suggest", "approve_each", "rules", "autonomous"]);
  assert.deepEqual(ceilingChoices({ own: "rules", inherited: "", can_loosen: true }), ["", "suggest", "approve_each", "rules", "autonomous"]);
  assert.deepEqual(ceilingChoices({ own: "", inherited: "approve_each", can_loosen: true }), ["", "suggest", "approve_each"]);
  assert.deepEqual(ceilingChoices({ own: "suggest", inherited: "rules", can_loosen: false }), ["suggest"]);
  assert.equal(loweredLine(0).key, "branch.ce.none");
  assert.equal(loweredLine(1).key, "branch.ce.one");
  assert.equal(loweredLine(4).key, "branch.ce.other");
});

test("the budget split: percentages up to 100, what each child gets, what is left", () => {
  const pcts = { a: "60", b: "40,5", c: "", d: "0" };
  assert.deepEqual(sharesToSend(pcts), [{ child_id: "a", pct: 60 }, { child_id: "b", pct: 40.5 }]);
  assert.equal(sharesTotal(sharesToSend(pcts)), 100.5);
  assert.equal(splitProblem(pcts), "branch.err.over_100");
  assert.equal(splitProblem({ a: "60", b: "40" }), null);
  assert.equal(splitProblem({ a: "abc" }), "branch.err.share_invalid");
  assert.equal(splitProblem({ a: "-5" }), "branch.err.share_invalid");
  assert.equal(splitProblem({ a: "101" }), "branch.err.share_invalid");
  assert.equal(splitProblem({}), null);
  assert.equal(shareAmount(1000, 33.33), 333.3);
  assert.equal(shareAmount(100, 33.33), 33.33);
  assert.equal(unassignedUsd(1000, [{ child_id: "a", pct: 60 }]), 400);
  assert.equal(unassignedUsd(1000, [{ child_id: "a", pct: 100 }]), 0);
});
