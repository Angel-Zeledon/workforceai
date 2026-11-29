import { tr, getLocale, type Locale } from "./i18n-core";
import { classifyError, errorFacts, reasonParts, type ErrContext, type ReasonIn } from "./errorsCore";
import { useToasts } from "./toast";

export type { ErrContext } from "./errorsCore";

/** What a screen shows when something failed: a sentence about what is happening, what to do, and (only when nothing
 * more specific is known) a reference to share. Never a code, a status line or the text of an exception. */
export interface DescribedError {
  title: string;
  detail?: string;
  action?: string;
  /** Trying again can help (network, timeout, 5xx, a conflict): the screen may offer "Reintentar". */
  retry: boolean;
  ref?: string;
}

const localRefs = new WeakMap<object, string>();
const makeRef = (): string => Math.random().toString(16).slice(2, 10).padEnd(8, "0");

/** The reference of an error nobody knows: the backend's, or one made here and logged with the raw error. */
function refFor(err: unknown, given?: string): string {
  if (given) return given;
  const key = err !== null && typeof err === "object" ? (err as object) : null;
  const known = key ? localRefs.get(key) : undefined;
  if (known) return known;
  const ref = makeRef();
  if (key) localRefs.set(key, ref);
  // the raw detail stays in the console, under the same reference the person can quote
  if (typeof console !== "undefined") console.error(`[error ${ref}]`, err);
  return ref;
}

/** Translates anything caught into a message in the active language (see errorsCore.ts for the rules). */
export function describeError(err: unknown, context: ErrContext = {}, locale: Locale = getLocale()): DescribedError {
  const p = classifyError(err, context);
  const ref = p.needsRef ? refFor(err, p.ref) : p.ref;
  const t = (key: string) => tr(key, p.vars, locale);
  const out: DescribedError = { title: t(p.titleKey), retry: p.retry };
  if (p.detailKey) out.detail = t(p.detailKey);
  if (p.actionKey) out.action = t(p.actionKey);
  // a server-side failure with the backend's reference: still offer it, it is how support finds the log line
  if (ref) out.ref = ref;
  return out;
}

/** The message as one string (toasts, inline lines): title, what to do, and the reference when there is one. */
export function errorText(err: unknown, context: ErrContext = {}, locale: Locale = getLocale()): string {
  const d = describeError(err, context, locale);
  const parts = [d.title, d.detail, d.action].filter(Boolean) as string[];
  if (d.ref) parts.push(tr("err.ref", { ref: d.ref }, locale));
  return parts.join(" ");
}

/** The refusal is a 401: the session is gone, so the screen should send the person to sign in. */
export const isSessionError = (err: unknown): boolean => errorFacts(err).status === 401;

/** Shows a failed call as a toast with a plain sentence (replaces `toast(e.message, "err")`). */
export function toastError(err: unknown, context: ErrContext = {}): void {
  useToasts.getState().push(errorText(err, context), "err", 7000);
}

/** An agent's "what it is doing" line: when it reports a failure ("Error: ..."), the reason goes through reasonText. */
export function activityText(s: string | null | undefined, locale: Locale = getLocale()): string {
  const v = s ?? "";
  return /^\s*error\b/i.test(v) ? reasonText(v, locale) : v;
}

/** The reason stored in a data field (an event's message, a task's last_error, an away item's detail) as one sentence in the
 * active language: the catalog phrase of its code, the text itself when it reads like prose, or the generic phrase plus the
 * reference when it looks like an exception. Never a code, a status line or a service address. */
export function reasonText(r: ReasonIn | string | null | undefined, locale: Locale = getLocale()): string {
  const input: ReasonIn = typeof r === "string" ? { text: r } : r ?? {};
  const p = reasonParts(input);
  if (p.kind === "text") return p.text;
  const base = tr(p.key, {}, locale);
  return p.ref ? tr("err.reason.withRef", { reason: base, ref: p.ref }, locale) : base;
}
