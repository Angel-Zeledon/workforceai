"use client";
// The hook that makes a form controllable by the interface assistant. A form declares itself once:
//
//   useAssistForm("invite-person", {
//     values: { email, role },                       // what it holds now, by semantic name
//     set: { email: setEmail, role: setRole },        // how to change each field (the planner can only touch these)
//     actions: { send: invite },                      // what its buttons do: run only after the person confirmed
//     options: { role: [{ value: "member", label: "Miembro" }] },   // optional: choices known only at run time
//     locked: ["role"],                               // optional: fields disabled right now
//   });
//
// The schema (labels, types, which actions exist and how risky they are) is declared in registry.ts: a form can never offer
// an action the registry does not list, and a field that is not in `set` can never be filled.
import { useEffect, useRef } from "react";
import { registerForm } from "./liveForms";
import { useAssist } from "./assistant";
import { FORMS } from "./registry";
import type { OptionDecl } from "./types";

export interface AssistFormSpec {
  values: Record<string, string | number | boolean | undefined>;
  set: Record<string, (v: string) => void>;
  actions?: Record<string, () => void | Promise<void>>;
  options?: Record<string, OptionDecl[]>;
  locked?: string[];
  /** for a form whose fields come from data (guided request): the live fields. Names must be semantic and stable. */
  fields?: { name: string; label: string; type: "text" | "textarea" | "number" | "email" | "date" | "select" | "bool" | "url" | "phone"; options?: OptionDecl[]; sensitive?: boolean }[];
  /** off = not registered (a card that is not the active one) */
  enabled?: boolean;
}

const str = (v: unknown): string => (v === undefined || v === null ? "" : typeof v === "boolean" ? String(v) : String(v));

/** Returns hi(name): the class that highlights a field the assistant just filled (a preview until «Dejar así» or «Deshacer»). */
export function useAssistForm(id: string, spec: AssistFormSpec): (name: string) => string {
  const marked = useAssist((s) => s.preview[id]);
  const ref = useRef(spec);
  ref.current = spec; // the handle always reads the latest values and setters
  const enabled = spec.enabled !== false;
  useEffect(() => {
    if (!enabled) return;
    const entry = FORMS.find((f) => f.id === id);
    if (!entry) return; // not in the registry: it is not offered (the registry test keeps this list honest)
    const allowed = new Set(entry.dynamic ? (ref.current.fields ?? []).map((f) => f.name) : entry.fields.map((f) => f.name));
    const actions = new Set(entry.actions.filter((a) => !a.bulk).map((a) => a.id));
    return registerForm(id, {
      values: () => Object.fromEntries(Object.entries(ref.current.values).map(([k, v]) => [k, str(v)])),
      set: (name, value) => {
        const fn = ref.current.set[name];
        if (!fn || !allowed.has(name) && !entry.dynamic) return false;
        if (ref.current.locked?.includes(name)) return false;
        fn(value);
        return true;
      },
      run: async (action) => {
        const fn = ref.current.actions?.[action];
        if (!fn || !actions.has(action)) return; // an action the registry does not list, or a bulk one, never runs
        await fn();
      },
      locked: () => ref.current.locked ?? [],
      fields: () => (ref.current.fields ?? []).map((f) => ({ name: f.name, label: f.label, type: f.type, ...(f.options ? { options: f.options } : {}), ...(f.sensitive ? { sensitive: true } : {}) })),
      options: () => ref.current.options ?? Object.fromEntries((ref.current.fields ?? []).filter((f) => f.options).map((f) => [f.name, f.options!])),
    });
  }, [id, enabled]);
  return (name: string) => (marked?.includes(name) ? "wf-assist-hi" : "");
}
