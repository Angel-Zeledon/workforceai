import { describe, expect, it } from 'vitest';
import { en, es } from '@/i18n/resources';

/** Keys the Explore UI builds from server lists must exist in both languages. */
const SERVER = {
  units: ['day', 'week', 'month', 'quarter', 'year', 'weekday', 'hour'],
  fn: ['sum', 'mean', 'median', 'min', 'max', 'count', 'nunique'],
  ops: ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'in', 'not_in', 'between', 'is_null', 'not_null', 'contains', 'starts_with'],
  kinds: ['pivot', 'segment_compare', 'cohort', 'funnel'],
  missing: ['dataset', 'entity', 'date', 'stepFilter', 'measure', 'row', 'segmentName', 'field'],
};

const keys = (o: unknown, p = ''): string[] =>
  o && typeof o === 'object'
    ? Object.entries(o).flatMap(([k, v]) => keys(v, p ? `${p}.${k}` : k))
    : [p];

describe('explore catalogue', () => {
  it('has the same keys in English and Spanish, no _many', () => {
    expect(keys(es.explore).sort()).toEqual(keys(en.explore).sort());
    expect(keys(es.explore).filter((k) => k.endsWith('_many'))).toEqual([]);
  });

  it('covers every server-built key in both languages', () => {
    for (const [group, list] of Object.entries(SERVER)) {
      for (const lang of [en, es]) {
        const g = (lang.explore as unknown as Record<string, Record<string, string>>)[group]!;
        for (const k of list) expect(g[k], `${group}.${k}`).toBeTruthy();
      }
    }
  });

  it('has every explore help entry, en+es, within 320 characters', () => {
    for (const lang of [en, es]) {
      const help = (lang as unknown as { help: Record<string, Record<string, { title: string; body: string }>> }).help.data!;
      const ids = Object.keys(help).filter((k) => k.startsWith('explore'));
      expect(ids.length).toBeGreaterThanOrEqual(19);
      for (const id of ids) {
        expect(help[id]!.title).toBeTruthy();
        expect(help[id]!.body.length).toBeLessThanOrEqual(320);
      }
    }
    const k = (l: typeof en) => Object.keys(l.help.data).filter((x) => x.startsWith('explore')).sort();
    expect(k(es as unknown as typeof en)).toEqual(k(en));
  });
});
