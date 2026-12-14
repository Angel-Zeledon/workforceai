import { describe, expect, it } from 'vitest';
import { en, es } from '@/i18n/resources';

const flat = (o: unknown, prefix = ''): string[] =>
  o && typeof o === 'object'
    ? Object.entries(o).flatMap(([k, v]) => flat(v, prefix ? `${prefix}.${k}` : k))
    : [prefix];

describe('catalog catalogues', () => {
  it('Spanish has exactly the keys of English (no _many plural)', () => {
    const a = flat(en.catalog).sort();
    const b = flat(es.catalog).sort();
    expect(b).toEqual(a);
    expect(a.some((k) => k.endsWith('_many'))).toBe(false);
  });

  it('help entries exist in both languages and fit 320 characters', () => {
    const help = (lang: unknown) => (lang as { help: Record<string, Record<string, { title: string; body: string; example?: string }>> }).help;
    const a = flat(help(en).catalog).sort();
    expect(flat(help(es).catalog).sort()).toEqual(a);
    for (const lang of [en, es] as const) {
      for (const [k, e] of Object.entries(help(lang).catalog!)) {
        expect(e.body.length, k).toBeLessThanOrEqual(320);
        expect(e.title.length, k).toBeGreaterThan(0);
      }
    }
  });

  it('every dynamic key family used by the components exists', () => {
    const t = en.catalog as unknown as Record<string, Record<string, unknown>>;
    for (const s of ['none', 'certified', 'deprecated']) expect(t.cert![s], s).toBeTruthy();
    for (const s of ['public', 'internal', 'confidential', 'pii', 'phi', 'financial', 'credential', 'none']) expect(t.sens![s], s).toBeTruthy();
    for (const s of ['fresh', 'stale', 'no_sla', 'unknown']) expect(t.fresh![s], s).toBeTruthy();
    for (const s of ['dataset', 'column', 'tag', 'term', 'metric', 'feature_view']) expect(t.matched![s], s).toBeTruthy();
    for (const s of ['freshness', 'contract', 'documentation', 'ownership', 'validation']) expect((t.trust!.part as Record<string, unknown>)[s], s).toBeTruthy();
    const hints = t.trust!.hint as Record<string, unknown>;
    for (const s of ['fresh', 'no_sla', 'stale', 'unknown', 'no_contract', 'ok', 'breached', 'error', 'unchecked', 'columns_documented', 'owner_steward', 'pass', 'warn', 'fail', 'never']) expect(hints[s], s).toBeTruthy();
    const rules = t.suggest!.rule as Record<string, unknown>;
    for (const s of ['password', 'card', 'money', 'health', 'email', 'phone', 'national_id', 'person_name', 'birth', 'address', 'location', 'gender', 'iban']) expect(rules[s], s).toBeTruthy();
    for (const s of ['relevance', 'name', 'quality', 'views', 'updated']) expect(t.sortOptions![s], s).toBeTruthy();
  });

  it('has the sensitivity classes the server knows, and error texts for its codes', () => {
    const codes = (es.errors as unknown as { codes: Record<string, string> }).codes;
    for (const c of [
      'catalog_tags_invalid', 'catalog_person_invalid', 'catalog_text_too_long', 'catalog_sensitivity_invalid', 'catalog_column_not_found',
      'catalog_certify_forbidden', 'catalog_certify_requirements', 'catalog_replacement_invalid', 'catalog_term_limit_reached',
      'catalog_llm_per_day_reached', 'catalog_term_invalid', 'catalog_term_exists', 'catalog_term_not_found', 'catalog_term_link_invalid', 'catalog_term_link_limit',
    ]) {
      expect(codes[c], c).toBeTruthy();
      expect((en.errors as unknown as { codes: Record<string, string> }).codes[c], c).toBeTruthy();
    }
  });
});
