import { describe, expect, it } from 'vitest';
import { en, es } from '@/i18n/resources';

type Tree = { [k: string]: string | Tree };

function flatten(tree: Tree, prefix = ''): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(tree)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (typeof v === 'string') out[key] = v;
    else Object.assign(out, flatten(v, key));
  }
  return out;
}

const MINE = ['modelmonitor', 'rai'] as const;

describe.each(MINE)('%s catalogue', (ns) => {
  it('has the same keys in English and Spanish, with no _many form in Spanish', () => {
    const e = Object.keys(flatten(en[ns] as Tree)).sort();
    const s = Object.keys(flatten(es[ns] as Tree)).sort();
    expect(s).toEqual(e);
    expect(s.filter((k) => k.endsWith('_many'))).toEqual([]);
  });

  it('never talks about plans, upgrades, SDKs or the engine behind the product', () => {
    for (const lang of [en, es]) {
      for (const [k, v] of Object.entries(flatten(lang[ns] as Tree))) {
        expect(v, `${ns}.${k}`).not.toMatch(/\b(plan|plans|upgrade|sdk)\b|pycaret/i);
      }
    }
  });
});

describe('explanation error codes', () => {
  it('has a sentence in both languages for every code the predict call can return', () => {
    const codes = [
      'explain_not_for_public',
      'explain_not_for_challenger',
      'explain_rows_unusable',
      'explain_failed',
      'explain_daily_limit',
      'explain_not_available_for_task',
      'explain_too_costly',
      'explain_timeout',
    ];
    for (const lang of [en, es]) {
      const flat = flatten(lang.rai as Tree);
      for (const c of codes) expect(flat[`explainError.${c}`], c).toBeTruthy();
    }
  });
});
