import { describe, expect, it } from 'vitest';
import enAutomation from '@/i18n/locales/en/automation.json';
import esAutomation from '@/i18n/locales/es/automation.json';
import enErrors from '@/i18n/locales/en/errors.json';
import esErrors from '@/i18n/locales/es/errors.json';
import enHelp from '@/i18n/locales/en/help/workspace.json';
import esHelp from '@/i18n/locales/es/help/workspace.json';

function flatten(o: unknown, prefix = ''): string[] {
  if (o && typeof o === 'object') {
    return Object.entries(o as Record<string, unknown>).flatMap(([k, v]) => flatten(v, prefix ? `${prefix}.${k}` : k));
  }
  return [prefix];
}
function leaves(o: unknown, prefix = ''): Record<string, string> {
  const out: Record<string, string> = {};
  if (o && typeof o === 'object') {
    for (const [k, v] of Object.entries(o as Record<string, unknown>)) {
      Object.assign(out, leaves(v, prefix ? `${prefix}.${k}` : k));
    }
  } else out[prefix] = String(o);
  return out;
}
const ph = (s: string) => [...s.matchAll(/{{\s*(\w+)\s*}}/g)].map((m) => m[1]).sort();

const CODES = [
  'pipeline_not_found', 'pipeline_name_taken', 'pipeline_invalid_spec', 'pipeline_cycle', 'pipeline_unknown_step_type',
  'pipeline_unknown_need', 'pipeline_duplicate_step', 'pipeline_bad_expression', 'pipeline_bad_param',
  'pipeline_cache_not_allowed', 'pipeline_run_not_found', 'pipeline_run_not_active', 'pipeline_step_not_found',
  'pipeline_rerun_nothing', 'pipeline_trigger_not_found', 'pipeline_trigger_invalid', 'pipeline_hook_unauthorized',
  'pipeline_limit_reached', 'pipeline_too_many_steps', 'pipeline_runs_per_day_reached', 'pipeline_trigger_limit_reached',
  'pipeline_validation_unavailable', 'pipeline_custom_jobs_unavailable', 'pipeline_approval_required',
  'pipeline_approval_rejected', 'pipeline_gate_failed', 'pipeline_step_timeout', 'pipeline_export_format',
  'pipeline_yaml_invalid', 'pipeline_spec_too_large', 'pipeline_disabled', 'pipeline_param_missing',
  'pipeline_step_failed', 'pipeline_lock_disabled',
];
const ALLOWED = new Set(['step_id', 'name', 'limit', 'used', 'metric', 'value', 'threshold', 'format', 'detail', 'type', 'param']);

describe('pipelines locale parity', () => {
  it('has the same keys in en and es', () => {
    const en = flatten((enAutomation as Record<string, unknown>).pipelines).sort();
    const es = flatten((esAutomation as Record<string, unknown>).pipelines).sort();
    expect(es).toEqual(en);
    expect(en.length).toBeGreaterThan(100);
  });

  it('keeps the same placeholders and no empty strings', () => {
    const en = leaves((enAutomation as Record<string, unknown>).pipelines);
    const es = leaves((esAutomation as Record<string, unknown>).pipelines);
    for (const k of Object.keys(en)) {
      expect(en[k].trim(), k).not.toBe('');
      expect(es[k].trim(), k).not.toBe('');
      expect(ph(es[k]), k).toEqual(ph(en[k]));
    }
  });

  it('has every error code in both catalogues, with allowed placeholders only', () => {
    for (const code of CODES) {
      const e = (enErrors.codes as Record<string, string>)[code];
      const s = (esErrors.codes as Record<string, string>)[code];
      expect(e, code).toBeTruthy();
      expect(s, code).toBeTruthy();
      for (const p of [...ph(e), ...ph(s)]) expect(ALLOWED.has(p), `${code}:${p}`).toBe(true);
      expect(ph(s).sort(), code).toEqual(ph(e).sort());
      expect(code.endsWith('_many')).toBe(false);
    }
  });

  it('keeps the help tip short in both languages', () => {
    for (const h of [enHelp, esHelp] as Array<Record<string, { body: string }>>) {
      expect(h.pipelineDag.body.length).toBeLessThanOrEqual(320);
    }
  });
});
