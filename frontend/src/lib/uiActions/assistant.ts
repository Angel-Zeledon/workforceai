"use client";
// The interface assistant, end to end: utterance -> POST /assist/plan -> executor on this screen. One store holds what the
// screen shows about it (the trail «Haciendo: A › B », the question waiting for a yes, the preview of fills with «Deshacer»).
import { create } from "zustand";
import { go } from "../navBridge";
import { tr } from "../i18n-core";
import { assistApi } from "./api";
import { getForm, onFormsChange, visibleFormId, waitForForm } from "./liveForms";
import { buildRequest, routeOfPath, tabPath } from "./registry";
import { runPlan, trailText, undoJournal, type Deps } from "./executor";
import type { Journal, Plan, Step } from "./types";

export interface Pending { text: string; label: string; resolve: (yes: boolean) => void }
interface AssistState {
  trail: string;
  pending: Pending | null;
  /** the fills of the last plan, until the person keeps or undoes them */
  journal: Journal[];
  /** fields highlighted as a preview, by form */
  preview: Record<string, string[]>;
  set: (p: Partial<AssistState>) => void;
}
export const useAssist = create<AssistState>((set) => ({ trail: "", pending: null, journal: [], preview: {}, set: (p) => set(p) }));

export type Outcome =
  | { kind: "ask" }
  | { kind: "done"; said: string[]; ran: boolean; declined: boolean; problem?: "noForm" | "noField" | "noTab" | "refused"; filled: number };

const nowWhere = () => (typeof window === "undefined" ? { pathname: "/" } : { pathname: window.location.pathname, search: window.location.search });
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** «Dejar así»: the fills stay, the highlight goes away. */
export function keepFills() { useAssist.getState().set({ journal: [], preview: {} }); }

/** «Deshacer»: every filled field goes back to what it held. Returns how many fields were restored. */
export function undoFills(): number {
  const { journal } = useAssist.getState();
  const n = undoJournal(journal, getForm);
  useAssist.getState().set({ journal: [], preview: {} });
  if (n > 0) void assistApi.event({ kind: "undone", via: "text" });
  return n;
}

export function answerPending(yes: boolean) {
  const p = useAssist.getState().pending;
  if (!p) return;
  useAssist.getState().set({ pending: null });
  p.resolve(yes);
}

// the highlight follows the forms: a form that goes away takes its highlight with it
onFormsChange(() => {
  const { preview } = useAssist.getState();
  const live = Object.keys(preview).filter((f) => !!getForm(f));
  if (live.length !== Object.keys(preview).length) useAssist.getState().set({ preview: Object.fromEntries(live.map((f) => [f, preview[f]])) });
});

export function executeDeps(via: "voice" | "text", said: string[]): Deps {
  return {
    go,
    tabPath,
    currentRoute: () => routeOfPath(nowWhere().pathname),
    form: async (id) => {
      if (getForm(id)) return getForm(id) ?? null;
      return (await waitForForm(id, 3500)) ? getForm(id) ?? null : null;
    },
    confirm: (s: Step, label: string) => new Promise<boolean>((resolve) => {
      useAssist.getState().set({ pending: { text: s.text ?? "", label: label || tr("vm.confirmQ"), resolve } });
    }),
    say: (x) => { said.push(x); },
    trail: (labels) => useAssist.getState().set({ trail: trailText(labels) }),
    event: (kind, detail) => { void assistApi.event({ kind, via, ...detail }); },
    highlight: (form, fields) => {
      const cur = useAssist.getState().preview;
      useAssist.getState().set({ preview: { ...cur, [form]: [...new Set([...(cur[form] ?? []), ...fields])] } });
    },
  };
}

/** Understands what the person said and does it on the screen. `ask` = it was an information question: the chat answers it. */
export async function handleUtterance(utterance: string, via: "voice" | "text", ctx: { locale: string; office?: string; selection?: string }): Promise<Outcome> {
  const t = (k: string, v?: Record<string, string | number>) => tr(k, v);
  const req = buildRequest(utterance, via, t, ctx.locale, nowWhere(), { get: getForm, visible: visibleFormId }, { selection: ctx.selection, office: ctx.office });
  let plan: Plan;
  try { plan = await assistApi.plan(req); } catch { return { kind: "ask" }; }
  if (plan.intent === "ask" || !plan.steps?.length) {
    if (plan.intent === "ask") return { kind: "ask" };
    return { kind: "done", said: [], ran: false, declined: false, filled: 0 };
  }
  const said: string[] = [];
  useAssist.getState().set({ trail: "" });
  const before = useAssist.getState().journal;
  const res = await runPlan(plan, executeDeps(via, said));
  const journal = [...before, ...res.journal];
  useAssist.getState().set({ journal });
  await wait(res.ran ? 900 : 1600); // the trail stays readable for a moment
  useAssist.getState().set({ trail: "" });
  return { kind: "done", said, ran: !!res.ran, declined: !!res.declined, problem: res.problem, filled: res.journal.length };
}

export const problemKey = (p?: string): string => (p === "noForm" ? "vm.noForm" : p === "noField" ? "vm.noField" : p === "noTab" ? "vm.noTab" : "vm.err");
