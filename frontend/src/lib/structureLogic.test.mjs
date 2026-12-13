import test from "node:test";
import assert from "node:assert/strict";
import {
  accessBadge, addDays, affiliationProblem, askableServices, draftOf, emptyAffiliation, emptyProfileDraft, emptyTeam, extendProblem, isLastLead,
  isTeamLead, lendableAgents, markableOffices, myStatusWith, needAttention, needsSponsor, nameOf, profileBody, profileProblem, requesterTotals,
  secondaryChoices, showKind, sortSponsored, sortTeams, suggestedExtension, teamDaysLeft, teamExtendProblem, teamProblem,
} from "./structureLogic.ts";

const today = "2026-12-09";

test("a non-employee needs a sponsor and an end date; an employee needs neither", () => {
  assert.equal(needsSponsor("employee"), false);
  for (const k of ["contractor", "external", "auditor"]) assert.equal(needsSponsor(k), true);
  assert.equal(profileProblem(emptyProfileDraft(), "u1", today), "");
  const d = { kind: "contractor", sponsor_id: "", company: "", ends_at: "" };
  assert.equal(profileProblem(d, "u1", today), "struct.err.sponsor");
  assert.equal(profileProblem({ ...d, sponsor_id: "u1" }, "u1", today), "struct.err.sponsorSelf");
  assert.equal(profileProblem({ ...d, sponsor_id: "u2" }, "u1", today), "struct.err.endRequired");
  assert.equal(profileProblem({ ...d, sponsor_id: "u2", ends_at: "2026-12-09" }, "u1", today), "struct.err.endPast");
  assert.equal(profileProblem({ ...d, sponsor_id: "u2", ends_at: "2028-01-01" }, "u1", today), "struct.err.endFar");
  assert.equal(profileProblem({ ...d, sponsor_id: "u2", ends_at: "2027-03-31" }, "u1", today), "");
  assert.equal(profileProblem({ ...d, kind: "vip" }, "u1", today), "struct.err.kind");
});

test("the body sent drops the sponsor for an employee and trims the company", () => {
  assert.deepEqual(profileBody(emptyProfileDraft()), { kind: "employee" });
  assert.deepEqual(profileBody({ kind: "external", sponsor_id: "u2", company: "  Acme ", ends_at: "2027-01-31" }), { kind: "external", sponsor_id: "u2", company: "Acme", ends_at: "2027-01-31" });
  assert.deepEqual(profileBody({ kind: "auditor", sponsor_id: "u2", company: " ", ends_at: "2027-01-31" }), { kind: "auditor", sponsor_id: "u2", ends_at: "2027-01-31" });
  assert.deepEqual(draftOf({ kind: "contractor", sponsor_id: "u2", company: "X", ends_at: "2027-01-31T00:00:00Z" }), { kind: "contractor", sponsor_id: "u2", company: "X", ends_at: "2027-01-31" });
  assert.deepEqual(draftOf(null), emptyProfileDraft());
});

test("the «acceso hasta» badge warns in the last week and says when it ended", () => {
  assert.equal(accessBadge(null), null);
  assert.equal(accessBadge({ kind: "employee", ends_at: undefined, days_left: -1, ended: false }), null);
  assert.deepEqual(accessBadge({ kind: "contractor", ends_at: "2027-03-31T00:00:00Z", days_left: 100, ended: false }), { key: "struct.badge.until", vars: { date: "2027-03-31" }, tone: "mute" });
  const soon = accessBadge({ kind: "contractor", ends_at: "2026-12-13T00:00:00Z", days_left: 3, ended: false });
  assert.equal(soon.key, "struct.badge.soon"); assert.equal(soon.tone, "warn"); assert.equal(soon.vars.n, 3);
  assert.equal(accessBadge({ kind: "contractor", ends_at: "2026-12-09T20:00:00Z", days_left: 0, ended: false }).key, "struct.badge.today");
  assert.equal(accessBadge({ kind: "contractor", ends_at: "2026-12-01T00:00:00Z", days_left: -8, ended: true }).tone, "err");
  assert.equal(accessBadge({ kind: "contractor", ends_at: "2026-12-16T00:00:00Z", days_left: 7, ended: false }).key, "struct.badge.until");
});

test("only who is not a plain employee shows the kind", () => {
  assert.equal(showKind(null), false);
  assert.equal(showKind({ kind: "employee" }), false);
  assert.equal(showKind({ kind: "auditor" }), true);
});

test("people in my care: the ended first, then the soonest to end; and how many need a decision", () => {
  const list = [{ id: "a", ended: false, days_left: 20, ends_at: "x" }, { id: "b", ended: false, days_left: 2, ends_at: "x" }, { id: "c", ended: true, days_left: -3, ends_at: "x" }];
  assert.deepEqual(sortSponsored(list).map((p) => p.id), ["c", "b", "a"]);
  assert.equal(needAttention(list), 2);
  assert.equal(list[0].id, "a", "the original is not changed");
});

test("extending: later than today, within a year, and a suggestion that starts from the later date", () => {
  assert.equal(extendProblem("2026-12-20", "", today), "struct.err.endRequired");
  assert.equal(extendProblem("2026-12-20", "2026-12-09", today), "struct.err.endPast");
  assert.equal(extendProblem("2026-12-20", "2026-12-15", today), "struct.err.extendShorter");
  assert.equal(extendProblem("2026-12-20", "2028-06-01", today), "struct.err.endFar");
  assert.equal(extendProblem("2026-12-20", "2027-02-01", today), "");
  assert.equal(extendProblem("2026-12-01", "2026-12-15", today), "", "an ended access can come back with any future date");
  assert.equal(suggestedExtension("2026-12-20", today), "2027-01-19");
  assert.equal(suggestedExtension("2026-12-01", today), "2027-01-08");
  assert.equal(addDays("2026-12-31", 1), "2027-01-01");
});

test("secondary departments: not General, not the primary one, not the ones already there", () => {
  const offices = [{ id: "general", general: true }, { id: "ventas" }, { id: "legal" }, { id: "rrhh" }];
  assert.deepEqual(secondaryChoices(offices, "ventas", [{ user_id: "u", office_id: "legal", role: "member" }]).map((o) => o.id), ["rrhh"]);
  const d = { ...emptyAffiliation(), office_id: "legal" };
  assert.equal(affiliationProblem(emptyAffiliation(), today, false), "struct.err.office");
  assert.equal(affiliationProblem({ ...d, role: "lead" }, today, true), "struct.err.guestLead");
  assert.equal(affiliationProblem({ ...d, role: "lead" }, today, false), "");
  assert.equal(affiliationProblem({ ...d, ends_at: "2026-12-01" }, today, false), "struct.err.endPast");
});

test("shared services: one asks a service of another department and sees the state of its own requests", () => {
  const services = [{ office_id: "legal", office_name: "Legal" }, { office_id: "ventas", office_name: "Ventas" }];
  assert.deepEqual(askableServices(services, "ventas").map((s) => s.office_id), ["legal"]);
  const items = [
    { to_office: "legal", status: "sent", as_requester: true }, { to_office: "legal", status: "running", as_requester: true },
    { to_office: "legal", status: "delivered", as_requester: true }, { to_office: "legal", status: "rejected", as_requester: true },
    { to_office: "legal", status: "sent", as_requester: false }, { to_office: "rrhh", status: "sent", as_requester: true },
  ];
  assert.deepEqual(myStatusWith(items, "legal"), { open: 2, delivered: 1, rejected: 1, total: 4 });
  assert.deepEqual(myStatusWith([], "legal"), { open: 0, delivered: 0, rejected: 0, total: 0 });
  assert.deepEqual(requesterTotals([{ total: 5, open: 2, delivered: 3 }, { total: 1, open: 1, delivered: 0 }]), { total: 6, open: 3, delivered: 3 });
  const offs = [{ id: "general", general: true, can_manage: true }, { id: "legal", can_manage: true }, { id: "ventas", can_manage: true }, { id: "rrhh", can_manage: false }];
  assert.deepEqual(markableOffices(offs, [{ office_id: "legal", office_name: "Legal" }]).map((o) => o.id), ["ventas"]);
});

test("project teams: name, a future end date and at most two years", () => {
  const d = { ...emptyTeam(), name: "Lanzamiento", ends_at: "2027-03-31" };
  assert.equal(teamProblem(emptyTeam(), today), "struct.err.teamName");
  assert.equal(teamProblem({ ...d, ends_at: "" }, today), "struct.err.teamEnd");
  assert.equal(teamProblem({ ...d, ends_at: "2026-12-09" }, today), "struct.err.teamEndPast");
  assert.equal(teamProblem({ ...d, ends_at: "2029-01-01" }, today), "struct.err.teamEndFar");
  assert.equal(teamProblem(d, today), "");
});

test("teams: the alive ones first by their end, the ended after; leader rules; days left", () => {
  const t = (id, active, ends_at) => ({ id, name: id, owner_id: "u", starts_at: "2026-01-01T00:00:00Z", ends_at, active, members: [], agents: [] });
  const sorted = sortTeams([t("old", false, "2026-06-01T00:00:00Z"), t("late", true, "2027-06-01T00:00:00Z"), t("soon", true, "2027-01-01T00:00:00Z"), t("older", false, "2026-02-01T00:00:00Z")]);
  assert.deepEqual(sorted.map((x) => x.id), ["soon", "late", "old", "older"]);
  assert.equal(isTeamLead({ mine: "lead" }), true);
  assert.equal(isTeamLead({ mine: "member" }), false);
  assert.equal(teamDaysLeft({ ends_at: "2026-12-19T00:00:00Z" }, today), 10);
  const team = { members: [{ team_id: "t", user_id: "a", role: "lead" }, { team_id: "t", user_id: "b", role: "member" }] };
  assert.equal(isLastLead(team, "a"), true);
  assert.equal(isLastLead(team, "b"), false);
  assert.equal(isLastLead({ members: [...team.members, { team_id: "t", user_id: "c", role: "lead" }] }, "a"), false);
});

test("lendable agents are the ones of the offices the person manages; names never fall back to an id", () => {
  const offices = [{ can_manage: true, agents: ["a1", "a2"] }, { can_manage: false, agents: ["a3"] }];
  const agents = [{ id: "a1", name: "Contratos" }, { id: "a3", name: "Otro" }, { id: "a2", name: "Cobros" }];
  assert.deepEqual(lendableAgents(offices, agents).map((a) => a.id), ["a1", "a2"]);
  assert.equal(nameOf([{ id: "u1", name: "Ana" }], "u1"), "Ana");
  assert.equal(nameOf([{ id: "u1", name: "Ana" }], "zz"), "—");
});

test("extending a team: a later date, up to two years", () => {
  assert.equal(teamExtendProblem("2026-12-20", "", today), "struct.err.teamEnd");
  assert.equal(teamExtendProblem("2026-12-20", "2026-12-09", today), "struct.err.teamEndPast");
  assert.equal(teamExtendProblem("2026-12-20", "2026-12-15", today), "struct.err.extendShorter");
  assert.equal(teamExtendProblem("2026-12-20", "2028-10-01", today), "");
  assert.equal(teamExtendProblem("2026-12-20", "2029-01-01", today), "struct.err.teamEndFar");
});
