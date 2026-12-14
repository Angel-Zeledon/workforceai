import { describe, expect, it } from 'vitest';
import { en, es } from '@/i18n/resources';

const flat = (o: unknown, prefix = ''): string[] =>
  o && typeof o === 'object'
    ? Object.entries(o).flatMap(([k, v]) => flat(v, prefix ? `${prefix}.${k}` : k))
    : [prefix];

describe('transforms catalogues', () => {
  it('Spanish has exactly the keys of English (no _many plural)', () => {
    const a = flat(en.transforms).sort();
    const b = flat(es.transforms).sort();
    expect(b).toEqual(a);
    expect(a.some((k) => k.endsWith('_many'))).toBe(false);
  });

  it('help entries exist in both languages and fit 320 characters', () => {
    const a = flat(en.help.transforms).sort();
    expect(flat(es.help.transforms).sort()).toEqual(a);
    for (const lang of [en, es] as const) {
      for (const [k, e] of Object.entries(lang.help.transforms as Record<string, { title: string; body: string }>)) {
        expect(e.body.length, k).toBeLessThanOrEqual(320);
        expect(e.title.length, k).toBeGreaterThan(0);
      }
    }
  });

  it('every dynamic key family used by the components exists', () => {
    const t = en.transforms as unknown as Record<string, Record<string, unknown>>;
    expect(Object.keys(t.mat!)).toEqual(['view', 'table', 'incremental']);
    for (const s of ['pending', 'running', 'succeeded', 'unchanged', 'failed', 'skipped', 'cancelled']) expect(t.modelStatus![s], s).toBeTruthy();
    for (const s of ['queued', 'running', 'succeeded', 'failed', 'partial', 'cancelled']) expect(t.runStatus![s], s).toBeTruthy();
    for (const s of ['fresh', 'stale', 'never', 'n/a', 'unknown', 'no_sla']) expect(t.freshness![s], s).toBeTruthy();
  });
});
