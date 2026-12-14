import { describe, expect, it } from 'vitest';
import { en, es } from '@/i18n/resources';
import { TERMS, VERBS, term } from '@/i18n/glossary';

describe('UI glossary', () => {
  it('has an en and an es word for every term, each used by one concept', () => {
    const ids = new Set<string>();
    for (const t of TERMS) {
      expect(t.en.length, t.id).toBeGreaterThan(1);
      expect(t.es.length, t.id).toBeGreaterThan(1);
      expect(ids.has(t.id), `duplicate ${t.id}`).toBe(false);
      ids.add(t.id);
    }
    const english = TERMS.map((t) => t.en.toLowerCase());
    expect(new Set(english).size).toBe(english.length);
    expect(Object.keys(VERBS)).toContain('stop');
  });

  it('the sidebar uses the canonical words', () => {
    const sections = { en: en.nav.sections, es: (es as unknown as typeof en).nav.sections } as Record<'en' | 'es', Record<string, string>>;
    for (const lang of ['en', 'es'] as const) {
      expect(sections[lang].pipelines).toBe(`${term('recipe', lang)}s`);
      expect(sections[lang].deployments).toBe(`${term('endpoint', lang)}s`);
      expect(sections[lang].analyses).toBe(term('statisticalTests', lang));
      expect(sections[lang].workflows).toBe(`${term('workflow', lang)}s`);
      expect(sections[lang].models).toBe(`${term('model', lang)}s`);
    }
  });

  it('page titles renamed in the UI review use the canonical words', () => {
    const titles: Array<[string, string, string]> = [
      ['deployments page', en.deploy.deployments.title, term('endpoint', 'en') + 's'],
      ['deployments page (es)', (es as unknown as typeof en).deploy.deployments.title, term('endpoint', 'es') + 's'],
    ];
    for (const [name, got, want] of titles) expect(got, name).toBe(want);
  });
});
