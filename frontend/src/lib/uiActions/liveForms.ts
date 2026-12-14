// The forms that are on screen right now: each one registers a live handle (useAssistForm) and unregisters when it goes away.
// The executor reads and writes fields only through these handles, so «fill this» can never reach a field a form did not offer.
import type { FormHandle } from "./types";

const forms = new Map<string, FormHandle>();
const waiters = new Map<string, Set<() => void>>();
const listeners = new Set<() => void>();
let lastRegistered = "";

export function registerForm(id: string, h: FormHandle): () => void {
  forms.set(id, h);
  lastRegistered = id;
  waiters.get(id)?.forEach((fn) => fn());
  listeners.forEach((fn) => fn());
  return () => {
    if (forms.get(id) === h) forms.delete(id);
    if (lastRegistered === id) lastRegistered = [...forms.keys()].pop() ?? "";
    listeners.forEach((fn) => fn());
  };
}

export const getForm = (id: string): FormHandle | undefined => forms.get(id);
export const liveFormIds = (): string[] => [...forms.keys()];
/** The form to treat as «the one in front of the person»: the last one that mounted and is still there. */
export const visibleFormId = (): string => (forms.has(lastRegistered) ? lastRegistered : [...forms.keys()].pop() ?? "");
export function onFormsChange(fn: () => void): () => void { listeners.add(fn); return () => { listeners.delete(fn); }; }

/** Resolves true as soon as the form is on screen, false after `ms` (the screen is not there, or it does not offer that form). */
export function waitForForm(id: string, ms = 3000): Promise<boolean> {
  if (forms.has(id)) return Promise.resolve(true);
  return new Promise((resolve) => {
    const set = waiters.get(id) ?? new Set<() => void>();
    waiters.set(id, set);
    const done = (ok: boolean) => { clearTimeout(timer); set.delete(fn); resolve(ok); };
    const fn = () => done(true);
    const timer = setTimeout(() => done(false), ms);
    set.add(fn);
  });
}

/** For tests. */
export function resetForms() { forms.clear(); waiters.clear(); listeners.clear(); lastRegistered = ""; }
