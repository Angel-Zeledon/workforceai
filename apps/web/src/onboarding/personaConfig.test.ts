import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { en, es } from '@/i18n/resources';
import { PERSONAS } from '@/nav/personas';
import { learnUrl } from '@/onboarding/learn';
import { PERSONA_ONBOARDING } from '@/onboarding/personaConfig';
import { TOURS, TOUR_IDS } from '@/onboarding/tours';

type Json = Record<string, unknown>;
const LEARN = resolve(__dirname, '../../../learn/content/courses');

function course(id: string): { modules: { id: string; steps: string[] }[] } {
  return JSON.parse(readFileSync(resolve(LEARN, id, 'course.json'), 'utf8'));
}
const get = (o: unknown, path: string): unknown => path.split('.').reduce<unknown>((a, k) => (a as Json | undefined)?.[k], o);

describe('persona onboarding config', () => {
  it('has a config for every persona', () => {
    expect(Object.keys(PERSONA_ONBOARDING).sort()).toEqual([...PERSONAS].sort());
  });

  it.each(PERSONAS)('%s: steps are unique and every one is worded in en and es with a (?) tip', (p) => {
    const cfg = PERSONA_ONBOARDING[p];
    const keys = cfg.steps.map((s) => s.key);
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys.length).toBeGreaterThanOrEqual(5);
    for (const lang of [en, es] as const) {
      expect(typeof get(lang.onboarding, `personas.${p}.intro`)).toBe('string');
      expect(typeof get(lang.onboarding, `personas.${p}.pack`)).toBe('string');
      for (const s of cfg.steps) {
        expect(get(lang.onboarding, `personas.${p}.steps.${s.key}.title`), `${p}.${s.key} title`).toEqual(expect.any(String));
        expect(get(lang.onboarding, `personas.${p}.steps.${s.key}.hint`), `${p}.${s.key} hint`).toEqual(expect.any(String));
        const [area, key] = s.help.split('.');
        expect(get(lang.help, `${area}.${key}.body`), s.help).toEqual(expect.any(String));
      }
    }
  });

  it.each(PERSONAS)('%s: every lesson it links to exists on the learning site', (p) => {
    const cfg = PERSONA_ONBOARDING[p];
    for (const link of [cfg.track, ...cfg.steps.map((s) => s.learn)]) {
      const c = course(link.course);
      if (!link.module) continue;
      const m = c.modules.find((x) => x.id === link.module);
      expect(m, `${link.course}/${link.module}`).toBeTruthy();
      if (link.step) expect(m!.steps, `${link.course}/${link.module}/${link.step}`).toContain(link.step);
    }
  });

  it('every lesson it links to exists in Spanish too', () => {
    for (const p of PERSONAS) {
      for (const s of PERSONA_ONBOARDING[p].steps) {
        const { course: c, module, step } = s.learn;
        expect(() => readFileSync(resolve(LEARN, c, 'es', module!, `${step}.mdx`), 'utf8'), `${c}/${module}/${step}`).not.toThrow();
      }
    }
  });

  it('step links stay inside the workspace (or the run page)', () => {
    const refs = { first_project_id: 'p1', first_pipeline_spec_id: 's1', succeeded_run_id: 'r1' };
    for (const p of PERSONAS) {
      for (const s of PERSONA_ONBOARDING[p].steps) {
        expect(s.to({ w: '/workspaces/w1', refs })).toMatch(/^\/(workspaces\/w1|runs\/r1)/);
        expect(s.to({ w: '/workspaces/w1', refs: { ...refs, first_project_id: null, first_pipeline_spec_id: null, succeeded_run_id: null } })).toMatch(
          /^\/workspaces\/w1/,
        );
      }
    }
  });

  it('no wording mentions a plan, an upgrade or a sales contact', () => {
    for (const lang of [en, es as unknown as typeof en]) {
      const text = JSON.stringify(lang.onboarding) + JSON.stringify(Object.fromEntries(Object.entries(lang.help.onboarding)));
      expect(text).not.toMatch(/\b(upgrade|plan de pago|paid plan|contact sales|mejorar tu plan)\b/i);
    }
  });
});

describe('tours', () => {
  it('every page tour has a title and a body in en and es', () => {
    expect(Object.keys(TOURS).sort()).toEqual([...TOUR_IDS].sort());
    for (const id of TOUR_IDS) {
      expect(TOURS[id].steps.length).toBeGreaterThanOrEqual(3);
      for (const lang of [en, es] as const) {
        for (const s of TOURS[id].steps) {
          expect(get(lang.onboarding, `tours.${id}.steps.${s.id}.title`), `${id}.${s.id}`).toEqual(expect.any(String));
          expect(get(lang.onboarding, `tours.${id}.steps.${s.id}.body`), `${id}.${s.id}`).toEqual(expect.any(String));
        }
      }
    }
  });
});

describe('learnUrl', () => {
  it('points at the track, module or lesson in the person\'s language', () => {
    expect(learnUrl({ course: 'dsmle' }, 'en')).toMatch(/\/courses\/dsmle$/);
    expect(learnUrl({ course: 'dsmle', module: 'serving', step: 'rollouts' }, 'es-ES')).toMatch(/\/es\/courses\/dsmle\/serving\/rollouts$/);
  });
});
