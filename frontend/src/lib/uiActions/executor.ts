// Runs a validated plan on the screen. Everything it touches comes in through `deps`, so the logic is the same in the browser
// and in the tests (a fake router, fake forms).
//
// The rules of the screen (the server validated the plan; these are the second lock):
//   - fills are PREVIEWS: the previous value of every field is kept in a journal, the fields are highlighted, and «Deshacer»
//     puts every one back; nothing is saved by filling;
//   - an askConfirm never runs an action by itself: it asks the person (deps.confirm) and runs the action only on a yes; a
//     bulk action, or an action that is not on the form, is never run;
//   - navigation goes in one go: all navigate/openTab steps are done in sequence without waiting for any intermediate render
//     beyond the one the next step needs (the form of a later fill).
import type { FormHandle, Journal, Plan, Step } from "./types";

export interface Deps {
  /** go to a URL of the app (router.push) */
  go: (path: string) => void;
  /** the URL that opens a tab of a route (ROUTES + TABS of the registry); "" when it does not know the tab */
  tabPath: (routeId: string, tab: string) => string;
  /** the route id the app is on now */
  currentRoute: () => string;
  /** the form handle, once mounted (null if it never appears) */
  form: (id: string) => Promise<FormHandle | null>;
  /** shows the question and resolves with the answer of the person */
  confirm: (step: Step, label: string) => Promise<boolean>;
  /** says something (answer text), shown and optionally spoken */
  say: (text: string) => void;
  /** «Haciendo: A › B › C» */
  trail: (labels: string[]) => void;
  /** reports what happened, for the audit (ids only) */
  event?: (kind: "ran" | "confirmed" | "declined", detail: { form?: string; action?: string; steps?: string[] }) => void;
  /** highlight the fields that were just filled (preview) */
  highlight?: (form: string, fields: string[]) => void;
}

export interface RunResult {
  ok: boolean;
  /** the fills that were applied, in order, to undo them */
  journal: Journal[];
  /** the form and the action of an askConfirm that the person accepted and that was run */
  ran?: { form: string; action: string };
  declined?: boolean;
  /** a plain key for what went wrong (the screen translates it) */
  problem?: "noForm" | "noField" | "noTab";
}

/** Runs the steps in order. Returns when everything is done (or the person declined / the form never appeared). */
export async function runPlan(plan: Plan, d: Deps): Promise<RunResult> {
  const journal: Journal[] = [];
  const res: RunResult = { ok: true, journal };
  const labels: string[] = [];
  const filledBy = new Map<string, string[]>();
  let routeNow = d.currentRoute();
  for (let i = 0; i < plan.steps.length; i++) {
    const s = plan.steps[i];
    const next = plan.steps[i + 1];
    switch (s.kind) {
      case "navigate": {
        if (!s.path) { res.ok = false; return res; }
        // «Mi departamento, Presupuesto»: the tab URL already includes the screen, so only the last hop is pushed (one render)
        if (!(next?.kind === "openTab")) d.go(s.path);
        routeNow = s.target ?? routeNow;
        if (s.label) { labels.push(s.label); d.trail(labels); }
        break;
      }
      case "openTab": {
        const path = d.tabPath(routeNow, s.tab ?? "");
        if (!path) { res.ok = false; res.problem = "noTab"; return res; }
        if (next?.kind !== "openTab") d.go(path);
        if (s.label) { labels.push(s.label); d.trail(labels); }
        break;
      }
      case "select":
      case "fill": {
        const h = await d.form(s.form ?? "");
        if (!h) { res.ok = false; res.problem = "noForm"; return res; }
        const before = h.values()[s.field ?? ""] ?? "";
        if (!h.set(s.field ?? "", s.value ?? "")) { res.ok = false; res.problem = "noField"; return res; }
        journal.push({ form: s.form ?? "", field: s.field ?? "", before, after: s.value ?? "" });
        filledBy.set(s.form ?? "", [...(filledBy.get(s.form ?? "") ?? []), s.field ?? ""]);
        break;
      }
      case "answer":
        if (s.text) d.say(s.text);
        break;
      case "askConfirm": {
        const h = await d.form(s.form ?? "");
        if (!h) { res.ok = false; res.problem = "noForm"; return res; }
        for (const [f, names] of filledBy) d.highlight?.(f, names);
        const yes = await d.confirm(s, s.label ?? "");
        if (!yes) { res.declined = true; d.event?.("declined", { form: s.form, action: s.action }); return res; }
        await h.run(s.action ?? "");
        res.ran = { form: s.form ?? "", action: s.action ?? "" };
        d.event?.("confirmed", { form: s.form, action: s.action });
        break;
      }
      case "act": {
        // only actions that read (the server refuses any other); the screen refuses a write here too
        if (s.risk !== "read") { res.ok = false; return res; }
        const h = await d.form(s.form ?? "");
        if (!h) { res.ok = false; res.problem = "noForm"; return res; }
        await h.run(s.action ?? "");
        break;
      }
      default:
        res.ok = false;
        return res;
    }
  }
  for (const [f, names] of filledBy) d.highlight?.(f, names);
  d.event?.("ran", { steps: plan.steps.map((x) => x.kind) });
  return res;
}

/** Puts every filled field back to what it held before the plan (newest first, so a field filled twice returns to its start). */
export function undoJournal(journal: Journal[], form: (id: string) => FormHandle | undefined): number {
  let n = 0;
  for (const j of [...journal].reverse()) {
    const h = form(j.form);
    if (h && h.set(j.field, j.before)) n++;
  }
  return n;
}

/** The sentence under the orb while a plan runs: «Mi departamento › Presupuesto › Límites». */
export const trailText = (labels: string[]): string => labels.filter(Boolean).join(" › ");
