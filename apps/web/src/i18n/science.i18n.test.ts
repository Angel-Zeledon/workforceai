import { describe, expect, it } from 'vitest';
import { en, es } from '@/i18n/resources';

const keys = (o: unknown, p = ''): string[] =>
  o && typeof o === 'object' ? Object.entries(o).flatMap(([k, v]) => keys(v, p ? `${p}.${k}` : k)) : [p];
const norm = (k: string) => k.replace(/_(one|other)$/, '');

const SERVER = {
  'sweeps.modes': ['values', 'linear', 'log'],
  'sweeps.methods': ['grid', 'lhs', 'sobol', 'random'],
  'sweeps.status': ['queued', 'running', 'succeeded', 'failed', 'cancelled'],
  'sweeps.pointStates': ['queued', 'running', 'succeeded', 'failed'],
  'sweeps.backends': ['local', 'agents'],
  'reports.formats': ['md', 'tex', 'html'],
  'reports.blockTypes': ['heading', 'text', 'equation', 'run'],
  'form.errors': ['required', 'notNumber', 'notInteger', 'tooSmall', 'tooBig', 'badJson', 'noTable', 'tooLarge'],
};
const CODES = [
  'science_bad_input', 'science_expression_invalid', 'science_numeric_failure', 'science_unsupported', 'science_missing_dependency',
  'science_too_large', 'science_timeout', 'science_memory', 'science_busy', 'science_tool_not_found', 'science_tool_failed',
  'science_not_found', 'science_not_yours', 'science_cap_reached', 'science_sweep_invalid', 'science_dataset_unavailable', 'science_export_format',
];
const get = (o: unknown, path: string): unknown => path.split('.').reduce((a, k) => (a as Record<string, unknown> | undefined)?.[k], o);

describe('science catalogue', () => {
  it('has the same keys in English and Spanish', () => {
    expect(keys(es.science).map(norm).sort()).toEqual(keys(en.science).map(norm).sort());
  });
  it('covers every server-built key in both languages', () => {
    for (const lang of [en, es]) for (const [group, list] of Object.entries(SERVER)) for (const k of list) expect(get(lang.science, `${group}.${k}`), `${group}.${k}`).toBeTruthy();
  });
  it('has no empty string', () => {
    for (const lang of [en, es]) for (const k of keys(lang.science)) expect(get(lang.science, k), k).toBeTruthy();
  });
  it('has every science error code in English and Spanish', () => {
    for (const lang of [en, es]) {
      const codes = (lang.errors as unknown as { codes: Record<string, string> }).codes;
      for (const c of CODES) expect(codes[c], c).toBeTruthy();
    }
    const passthrough = (l: typeof en, t: string) => ['science_bad_input', 'science_tool_failed', 'science_timeout'].every((c) => (l.errors as unknown as { codes: Record<string, string> }).codes[c] === t);
    expect(passthrough(en, '{{detail}}')).toBe(true);
    expect(passthrough(es as unknown as typeof en, '{{detail_es}}')).toBe(true);
  });
  it('has science help entries, en+es, within 320 characters', () => {
    const a = en.help.science as Record<string, { title: string; body: string }>;
    const b = (es.help as unknown as Record<string, Record<string, { title: string; body: string }>>).science!;
    expect(Object.keys(b).sort()).toEqual(Object.keys(a).sort());
    for (const id of ['what', 'tabs', 'history', 'sweeps', 'reports', 'saveTracking', 'caps', 'formula', 'tableInput', 'sweepMethod', 'sweepBackend', 'reportBlocks']) {
      expect(a[id]?.body.length, id).toBeLessThanOrEqual(320);
      expect(b[id]?.body.length, id).toBeLessThanOrEqual(320);
    }
  });
  it('never uses upsell wording', () => {
    const all = JSON.stringify([en.science, es.science]).toLowerCase();
    for (const w of ['upgrade', 'contact sales', 'plan']) expect(all).not.toContain(w === 'plan' ? ' plan ' : w);
  });
});
