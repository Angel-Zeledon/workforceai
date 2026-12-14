/** Non-component helpers of the Agents page (kept out of the .tsx files for fast refresh). */
import { useTranslation } from 'react-i18next';
import { localizeCode, parseApiError } from '@/api/errors';
import type { AgentRunStatus, AgentStep, ToolRisk } from '@/api/agentrt';

export type TT = (key: string, options?: Record<string, unknown>) => string;

/** `t` scoped to `genai:agentsShip.*` (keys are checked by the catalogue parity test, not the compiler). */
export function useShipT(): TT {
  const { t } = useTranslation('genai');
  const tt = t as unknown as TT;
  return (key, options) => tt(`agentsShip.${key}`, options);
}

export const inputCls =
  'w-full rounded-md border border-ink-300 bg-white px-2.5 py-1.5 text-[13px] text-ink-900 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 disabled:opacity-50 dark:border-ink-600 dark:bg-ink-900 dark:text-ink-50';
export const monoCls = `${inputCls} font-mono text-[12px]`;
export const tableCls = 'w-full text-[12.5px] text-ink-800 dark:text-ink-100';
export const theadCls = 'border-b border-ink-200 text-ink-500 dark:border-ink-700 dark:text-ink-400';
export const rowCls = 'border-b border-ink-100 last:border-0 dark:border-ink-800';

/** The API code of a failed request (`agent_gate_failed`), if any. */
export function errorCode(error: unknown): string | undefined {
  return parseApiError(error).code;
}

export function errorParams(error: unknown): Record<string, unknown> {
  return parseApiError(error).params;
}

/** A stored error code (run, step) as a sentence in the interface language. */
export function codeText(code: string | null | undefined, params?: Record<string, unknown> | null): string | null {
  return code ? (localizeCode(code, params ?? null, code) ?? code) : null;
}

export const RISK_PILL: Record<ToolRisk, string> = {
  read: 'pill-neutral',
  write: 'pill-accent',
  destructive: 'pill-danger',
};

export const STATUS_TONE: Record<string, string> = {
  succeeded: 'pill-success',
  passed: 'pill-success',
  ok: 'pill-success',
  approved: 'pill-success',
  active: 'pill-success',
  started: 'pill-success',
  failed: 'pill-danger',
  error: 'pill-danger',
  denied: 'pill-danger',
  rejected: 'pill-danger',
  waiting_approval: 'pill-warn',
  awaiting_approval: 'pill-warn',
  debounced: 'pill-warn',
  limited: 'pill-warn',
};

/** A step's shown status: an evaluation's recorded-but-not-executed call reads "simulated". */
export function stepStatus(step: Pick<AgentStep, 'status' | 'error_code'>): string {
  return step.error_code === 'agent_eval_simulated' ? 'simulated' : step.status;
}

/** Run states that may still change (poll them). */
export const LIVE_RUN: readonly AgentRunStatus[] = ['queued', 'running', 'waiting_approval'];

export function prettyJson(value: unknown): string {
  if (value === undefined) return '';
  try {
    return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

/** USD with enough digits for sub-cent model costs. */
export function usd(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const digits = value !== 0 && Math.abs(value) < 0.01 ? 4 : 2;
  return `US$ ${new Intl.NumberFormat(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value)}`;
}

/** Parse JSON typed by a person; `undefined` when blank, `Error` when invalid. */
export function parseJsonInput(text: string): unknown {
  if (!text.trim()) return undefined;
  try {
    return JSON.parse(text) as unknown;
  } catch (e) {
    return e instanceof Error ? e : new Error(String(e));
  }
}

// ------------------------------------------------------------------ run polling

const SETTLED = new Set(['ok', 'error', 'denied', 'rejected']);
export const POLL_MS = 1000;

/** Merge freshly fetched steps (by seq) into the ones already shown. */
export function mergeSteps(current: readonly AgentStep[], fresh: readonly AgentStep[]): AgentStep[] {
  const bySeq = new Map(current.map((s) => [s.seq, s]));
  for (const s of fresh) bySeq.set(s.seq, s);
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

/** `after_seq` for the next poll: just before the first step that can still change, else the last seen. */
export function nextCursor(steps: readonly AgentStep[]): number {
  const open = steps.find((s) => !SETTLED.has(s.status));
  if (open) return open.seq - 1;
  return steps.length ? steps[steps.length - 1]!.seq : 0;
}

// ------------------------------------------------------------------ snippets

/** The curl line that calls a webhook trigger (the secret travels in a header, never in the URL). */
export function curlExample(origin: string, hookPath: string, secret: string): string {
  return [
    `curl -X POST "${origin}${hookPath}" \\`,
    `  -H "X-Agent-Token: ${secret}" \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -d '{"order_id": 42}'`,
  ].join('\n');
}

/** Python example with the official openai client pointed at a published agent. */
export function pythonSnippet(baseUrl: string, alias: string, wsId: string): string {
  return [
    'from openai import OpenAI',
    '',
    'client = OpenAI(',
    `    base_url="${baseUrl}",`,
    '    api_key="YOUR_API_KEY",',
    `    default_headers={"X-Workspace-Id": "${wsId}"},`,
    ')',
    'reply = client.chat.completions.create(',
    `    model="agent:${alias}",`,
    '    messages=[{"role": "user", "content": "Hello"}],',
    '    user="customer-42",',
    ')',
    'print(reply.choices[0].message.content)',
  ].join('\n');
}

export function iframeSnippet(pageUrl: string, alias: string): string {
  return `<iframe src="${pageUrl}" title="${alias}" width="400" height="600" style="border:0"></iframe>`;
}

// ------------------------------------------------------------------ hosted chat session

function randomId(): string {
  const c = globalThis.crypto as Crypto | undefined;
  if (c && typeof c.randomUUID === 'function') return c.randomUUID().replace(/-/g, '');
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
}

/** The session id for a chat link, created once per browser and kept in localStorage. */
export function sessionFor(token: string): string {
  const key = `agent-chat-session:${token.slice(0, 48)}`;
  try {
    const existing = window.localStorage.getItem(key);
    if (existing && /^[A-Za-z0-9_-]{8,64}$/.test(existing)) return existing;
    const id = randomId().slice(0, 40);
    window.localStorage.setItem(key, id);
    return id;
  } catch {
    return randomId().slice(0, 40);
  }
}
