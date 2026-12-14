/** Pure parts of the actions UI: the wizard draft, what it sends, and small labels. */

import type {
  ActionCondition,
  ActionDelivery,
  ActionDestinationInput,
  ActionKind,
  ActionRule,
  ActionRuleInput,
  ActionTrigger,
} from '@/api/types';
import type { ChipTone } from '@/components/deploy/StatusChip';

export const WIZARD_STEPS = ['trigger', 'condition', 'destination', 'message'] as const;
export type WizardStep = (typeof WIZARD_STEPS)[number];

/** Kinds that receive the signed JSON envelope (and have a recipe). */
export const JSON_KINDS: readonly ActionKind[] = ['webhook', 'zapier', 'make', 'n8n'];
export const RECIPE_KINDS: readonly ActionKind[] = ['zapier', 'make', 'n8n'];
export const OPS_NO_VALUE = ['is_empty', 'not_empty'];
export const TEMPLATE_FIELDS = ['rule', 'deployment', 'count', 'threshold', 'event', 'link', 'summary'];

export interface Draft {
  name: string;
  trigger: ActionTrigger;
  scheduleId: string;
  column: string;
  op: string;
  value: string;
  minRows: string;
  minPsi: string;
  outcomes: string[];
  destinationId: string;
  template: string;
  sampleRows: string;
  cooldown: string;
}

export function emptyDraft(): Draft {
  return {
    name: '',
    trigger: 'prediction.completed',
    scheduleId: '',
    column: '',
    op: '>=',
    value: '',
    minRows: '1',
    minPsi: '',
    outcomes: [],
    destinationId: '',
    template: '',
    sampleRows: '0',
    cooldown: '0',
  };
}

export function draftFromRule(r: ActionRule): Draft {
  const c = r.condition;
  return {
    name: r.name,
    trigger: r.trigger,
    scheduleId: c.schedule_id ?? '',
    column: c.column ?? '',
    op: c.op ?? '>=',
    value: c.value === undefined ? '' : String(c.value),
    minRows: String(c.min_rows ?? 1),
    minPsi: c.min_psi === undefined ? '' : String(c.min_psi),
    outcomes: c.outcomes ?? [],
    destinationId: r.destination?.id ?? '',
    template: r.template ?? '',
    sampleRows: String(r.sample_rows),
    cooldown: String(r.cooldown_minutes),
  };
}

function wholeNumber(v: string): number | null {
  return /^\d{1,7}$/.test(v.trim()) ? Number(v.trim()) : null;
}

export function buildCondition(d: Draft): ActionCondition {
  if (d.trigger === 'prediction.completed') {
    const c: ActionCondition = { min_rows: wholeNumber(d.minRows) ?? 1 };
    if (d.scheduleId) c.schedule_id = d.scheduleId;
    if (d.column.trim()) {
      c.column = d.column.trim();
      c.op = d.op;
      if (!OPS_NO_VALUE.includes(d.op)) {
        const n = Number(d.value);
        c.value = d.value.trim() !== '' && Number.isFinite(n) && ['>', '>=', '<', '<='].includes(d.op) ? n : d.value;
      }
    }
    return c;
  }
  if (d.trigger === 'drift.alert') return d.minPsi.trim() ? { min_psi: Number(d.minPsi) } : {};
  if (d.trigger === 'retrain.finished') return d.outcomes.length ? { outcomes: [...d.outcomes] } : {};
  return {};
}

export function buildInput(d: Draft): ActionRuleInput {
  return {
    name: d.name.trim(),
    trigger: d.trigger,
    condition: buildCondition(d),
    destination_id: d.destinationId,
    template: d.template.trim() || null,
    sample_rows: wholeNumber(d.sampleRows) ?? 0,
    cooldown_minutes: wholeNumber(d.cooldown) ?? 0,
  };
}

/** Translation key (under `actions.issue.`) of what blocks leaving `step`, or null. */
export function stepIssue(step: WizardStep, d: Draft): string | null {
  if (step === 'condition') {
    if (d.trigger === 'prediction.completed') {
      if (wholeNumber(d.minRows) === null || Number(d.minRows) < 1) return 'minRows';
      if (d.column.trim() && !OPS_NO_VALUE.includes(d.op) && d.value.trim() === '') return 'value';
      if (d.column.trim() && ['>', '>=', '<', '<='].includes(d.op) && !Number.isFinite(Number(d.value)))
        return 'number';
    }
    if (d.trigger === 'drift.alert' && d.minPsi.trim() && !(Number(d.minPsi) >= 0)) return 'psi';
  }
  if (step === 'destination' && !d.destinationId) return 'destination';
  if (step === 'message') {
    if (!d.name.trim()) return 'name';
    if (d.template.length > 500) return 'template';
    const bad = [...d.template.matchAll(/\{\{\s*([A-Za-z_]+)\s*\}\}/g)].find(
      (m) => !TEMPLATE_FIELDS.includes(m[1]),
    );
    if (bad) return 'field';
    if (wholeNumber(d.sampleRows) === null || Number(d.sampleRows) > 10) return 'sample';
    if (wholeNumber(d.cooldown) === null || Number(d.cooldown) > 10080) return 'cooldown';
  }
  return null;
}

export function deliveryTone(status: ActionDelivery['status']): ChipTone {
  return status === 'sent' ? 'success' : status === 'failed' ? 'danger' : 'warn';
}

/** Fields the form of a destination kind needs. */
export function kindFields(
  kind: ActionKind,
): Array<'url' | 'secret' | 'bot_token' | 'chat_id' | 'user_ids' | 'routing_key'> {
  if (kind === 'pagerduty') return ['routing_key'];
  if (kind === 'telegram') return ['bot_token', 'chat_id'];
  if (kind === 'email') return ['user_ids'];
  if (kind === 'webhook' || kind === 'n8n') return ['url', 'secret'];
  return ['url'];
}

export function destinationValid(kind: ActionKind, name: string, f: Partial<ActionDestinationInput>): boolean {
  if (!name.trim()) return false;
  if (kind === 'pagerduty') return /^[A-Za-z0-9]{32}$/.test(f.routing_key?.trim() ?? '');
  if (kind === 'telegram') return !!f.bot_token?.trim() && !!f.chat_id?.trim();
  if (kind === 'email') return (f.user_ids?.length ?? 0) > 0;
  return !!f.url?.trim();
}

/** `curl`-free verification snippet shown next to the secret (Node.js). */
export const VERIFY_SNIPPET = `const crypto = require('crypto');
// rawBody: the request body exactly as received (a Buffer or string)
const expected = crypto.createHmac('sha256', SIGNING_SECRET).update(rawBody).digest('hex');
const ok = crypto.timingSafeEqual(
  Buffer.from(expected),
  Buffer.from(req.headers['x-mlflow-signature'] || ''),
);`;

/**
 * Translate a key built at run time (kind, status, trigger names from the
 * server). The typed `t` cannot check a template key, so it is called loosely.
 */
export function dyn(t: unknown, key: string, options?: Record<string, unknown>): string {
  return (t as (k: string, o?: Record<string, unknown>) => string)(key, options);
}

/** The translate function seen without its key typing (see `dyn`). */
export type LooseT = (key: string, options?: Record<string, unknown>) => string;
