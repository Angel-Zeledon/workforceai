/**
 * Turn an API failure into a sentence in the interface language.
 *
 * The server sends `{detail, code, params}` (see
 * `services/api/pycaret_server/errors.py`). `code` is a stable identifier;
 * `errors:codes.<code>` holds its text in each language and `params`
 * interpolates into it. Anything without a known code (framework errors,
 * validation lists, an API newer than this build) falls back to a generic
 * sentence for the HTTP status, with the server's own text kept as
 * `details` so nothing is lost.
 */

import axios from 'axios';
import { i18n } from '@/i18n';
import { validationMessage } from '@/api/validationErrors';

export interface ParsedApiError {
  /** HTTP status; undefined for network failures and non-HTTP errors. */
  status?: number;
  /** Machine code from the server (`run_not_found`), when it sent one. */
  code?: string;
  params: Record<string, unknown>;
  /** The server's English text, flattened to a string. */
  serverMessage?: string;
  /** True when the request never got an HTTP answer. */
  network: boolean;
  /** The raw `detail` (a 422 carries Pydantic's issue list here). */
  detail?: unknown;
}

export interface LocalizedError {
  /** The sentence to show. */
  message: string;
  /** The server's own text when the sentence is a generic fallback. */
  details?: string;
  /** Whether `message` came from a code-specific string. */
  known: boolean;
  code?: string;
  status?: number;
}

/** Flatten a FastAPI/Pydantic `detail` (string, array or object) to text. */
export function detailToString(detail: unknown): string | null {
  if (typeof detail === 'string') return detail || null;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        if (item && typeof item === 'object') {
          const { msg, loc } = item as { msg?: unknown; loc?: unknown };
          if (typeof msg === 'string') {
            const field = Array.isArray(loc) ? loc[loc.length - 1] : undefined;
            return typeof field === 'string' ? `${field}: ${msg}` : msg;
          }
        }
        return null;
      })
      .filter((p): p is string => !!p);
    return parts.length ? parts.join('; ') : null;
  }
  if (detail && typeof detail === 'object') {
    const o = detail as { message?: unknown; detail?: unknown; msg?: unknown };
    return detailToString(o.message) ?? detailToString(o.msg) ?? detailToString(o.detail);
  }
  return null;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === 'object' && !Array.isArray(v);
}

/** Read `{status, code, params, serverMessage}` off an axios error (or a lookalike). */
export function parseApiError(err: unknown): ParsedApiError {
  const resp = (err as { response?: { status?: number; data?: unknown } } | null)?.response;
  if (!resp) return { params: {}, network: axios.isAxiosError(err) };
  const data = isRecord(resp.data) ? resp.data : {};
  const detail = data.detail;
  let code = typeof data.code === 'string' ? data.code : undefined;
  let params: Record<string, unknown> = isRecord(data.params) ? data.params : {};
  if (!code && isRecord(detail) && typeof detail.code === 'string') {
    // Older structured details: `{code, message, ...extra}`.
    code = detail.code;
    const extra: Record<string, unknown> = { ...detail };
    delete extra.code;
    delete extra.message;
    params = extra;
  }
  return {
    status: resp.status,
    code,
    params,
    serverMessage: detailToString(detail) ?? undefined,
    network: false,
    detail,
  };
}

const TASKS = ['classification', 'regression', 'clustering', 'anomaly', 'time_series'];

/** A task id ("time_series") as a lower-case phrase in the interface language, else as given. */
export function taskPhrase(task: unknown): unknown {
  if (typeof task !== 'string' || !TASKS.includes(task)) return task;
  const key = `errors:preflight.tasks.${task}`;
  return i18n.exists(key)
    ? i18n.t(key as 'errors:status.default').toLocaleLowerCase(i18n.language)
    : task;
}

/** i18next renders arrays as "a,b" and objects as "[object Object]"; make both readable. */
function interpolable(params: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(params)) {
    if (k === 'task') out[k] = taskPhrase(v);
    else if (Array.isArray(v)) out[k] = v.map((x) => (isRecord(x) ? JSON.stringify(x) : String(x))).join(', ');
    else if (isRecord(v)) out[k] = JSON.stringify(v);
    else out[k] = v;
  }
  return out;
}

/** Generic sentence for an HTTP status (or the catch-all). */
function statusMessage(status: number | undefined): string {
  const key = status !== undefined && i18n.exists(`errors:status.${status}`) ? String(status) : 'default';
  return i18n.t(`errors:status.${key}` as 'errors:status.default');
}

/** Catch-all server codes whose sentence says nothing about the cause. */
const GENERIC_CODES = new Set(['bad_request', 'invalid_request', 'internal_error']);

/**
 * Why a data refresh failed, in the interface language: a connection failure code
 * (`auth_failed`, `ssl_failed`, ...), a refresh reason (`data:refresh.reasons.*`) or any
 * API error code. `null` when this build has no sentence for it.
 */
export function refreshReasonText(reason: string | null | undefined): string | null {
  if (!reason) return null;
  for (const key of [
    `settings:connections.testError.${reason}`,
    `data:refresh.reasons.${reason}`,
    `errors:codes.${reason}`,
  ]) {
    if (i18n.exists(key)) return i18n.t(key as 'errors:status.default');
  }
  return null;
}

/** Resolve a failure to a sentence in the current language (see the module note). */
export function localizeError(err: unknown): LocalizedError {
  const p = parseApiError(err);
  if (p.code === 'data_refresh_failed') {
    // One code for every cause of a failed refresh; the cause travels as `reason`.
    const text = typeof p.params.reason === 'string' ? refreshReasonText(p.params.reason) : null;
    if (text) return { message: text, known: true, code: p.code, status: p.status };
  }
  if (p.code === 'demo_restricted') {
    // One code for every limit of a demo account; which one travels as `reason`.
    const key = `errors:demo.${String(p.params.reason)}`;
    return {
      message: i18n.t((i18n.exists(key) ? key : 'errors:demo.default') as 'errors:status.default', interpolable(p.params)),
      known: true,
      code: p.code,
      status: p.status,
    };
  }
  if (p.code && GENERIC_CODES.has(p.code) && p.serverMessage) {
    // The code names no cause ("The request is not valid."): keep the server's reason.
    return {
      message: i18n.t(`errors:codes.${p.code}` as 'errors:status.default'),
      details: p.serverMessage,
      known: false,
      code: p.code,
      status: p.status,
    };
  }
  if (p.code && i18n.exists(`errors:codes.${p.code}`)) {
    return {
      message: i18n.t(`errors:codes.${p.code}` as 'errors:status.default', interpolable(p.params)),
      known: true,
      code: p.code,
      status: p.status,
    };
  }
  if (p.network) {
    return { message: i18n.t('errors:network'), known: false, details: undefined };
  }
  if (p.status === 422) {
    const fieldMessage = validationMessage(p.detail);
    if (fieldMessage) return { message: fieldMessage, known: true, status: 422 };
  }
  const raw = p.serverMessage ?? (err instanceof Error ? err.message : typeof err === 'string' ? err : undefined);
  if (p.status === undefined && raw) {
    // Not an HTTP error at all (a thrown Error or string): show it as it is.
    return { message: raw, known: false };
  }
  return {
    message: statusMessage(p.status),
    details: raw,
    known: false,
    code: p.code,
    status: p.status,
  };
}

/**
 * The sentence for a stored machine error (`code` + `params`, e.g. a failed
 * trial's `error_code`) in the interface language; `fallback` (the server's
 * English text) when the code is absent or this build has no string for it.
 */
export function localizeCode(
  code: string | null | undefined,
  params: Record<string, unknown> | null | undefined,
  fallback: string | null | undefined,
): string | null {
  if (code && i18n.exists(`errors:codes.${code}`)) {
    return i18n.t(`errors:codes.${code}` as 'errors:status.default', interpolable(params ?? {}));
  }
  return fallback ?? null;
}

/** One-line text for toasts and inline errors (details, if any, in parentheses). */
export function errorMessage(err: unknown): string {
  const l = localizeError(err);
  return l.details && l.details !== l.message ? `${l.message} (${l.details})` : l.message;
}

/** The sentence of a note / preflight warning (`errors:notes.*`), or null when this build has none. */
export function noteText(
  code: string,
  params: Record<string, unknown> | null | undefined,
): string | null {
  if (!i18n.exists(`errors:notes.${code}`)) return null;
  return i18n.t(`errors:notes.${code}` as 'errors:status.default', interpolable(params ?? {}));
}

/** The repairs and caveats the worker recorded for a trial (`params._notes`), each as a sentence. */
export function trialNotes(params: Record<string, unknown> | null | undefined): string[] {
  const raw = params?._notes;
  if (!Array.isArray(raw)) return [];
  const out: string[] = [];
  for (const n of raw) {
    if (!isRecord(n) || typeof n.code !== 'string' || !i18n.exists(`errors:notes.${n.code}`)) continue;
    out.push(
      i18n.t(`errors:notes.${n.code}` as 'errors:status.default', interpolable(isRecord(n.params) ? n.params : {})),
    );
  }
  return out;
}

/** Localized text of one `/validate` error: its coded string when the server sent a code we know, else its English message. */
export function validationErrorText(e: {
  message: string;
  code?: string | null;
  params?: Record<string, unknown> | null;
}): string {
  if (e.code && i18n.exists(`errors:codes.${e.code}`)) {
    return i18n.t(`errors:codes.${e.code}` as 'errors:status.default', interpolable(e.params ?? {}));
  }
  return e.message;
}
