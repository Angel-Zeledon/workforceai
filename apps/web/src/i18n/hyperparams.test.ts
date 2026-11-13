import { describe, expect, it } from 'vitest';
import enHyperparams from '@/i18n/locales/en/hyperparams.json';
import esHyperparams from '@/i18n/locales/es/hyperparams.json';
import { localizeParam, modelParamKey, stepParamKey } from '@/i18n/hyperparams';
import type { ModelParameterCard } from '@/api/types';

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

const en = flatten(enHyperparams as Tree);
const es = flatten(esHyperparams as Tree);

describe('hyperparams catalogue', () => {
  // en/hyperparams.json is generated from the engine catalogue; a parameter
  // (or sentence) added to the engine shows up here until it is translated in
  // apps/web/scripts/hyperparams.es-memory.json and the generator is re-run.
  it('has a Spanish entry for every engine hyperparameter text', () => {
    const missing = Object.keys(en).filter((k) => !es[k]?.trim());
    expect(missing, 'untranslated keys: run apps/web/scripts/gen_hyperparams_i18n.py').toEqual([]);
  });

  it('has no Spanish entry the engine no longer has', () => {
    expect(Object.keys(es).filter((k) => !(k in en))).toEqual([]);
  });

  it('covers model and step parameters', () => {
    expect(Object.keys(en).length).toBeGreaterThan(1000);
    expect(en[`${modelParamKey('classification', 'rf', 'n_estimators')}.what`]).toBeTruthy();
    expect(en[`${stepParamKey('imputation', 'strategy')}.description`]).toBeTruthy();
  });
});

function card(over: Partial<ModelParameterCard> = {}): ModelParameterCard {
  return {
    name: 'criterion',
    kind: 'enum',
    default: 'gini',
    description: 'Short.',
    choices: ['gini', 'entropy'],
    minimum: null,
    maximum: null,
    required: false,
    group: 'Search space',
    long_description: 'Long English.',
    valid_range: 'one of: gini, entropy',
    effect: {
      kind: 'choice',
      options: { gini: 'English gini.', entropy: 'English entropy.' },
      condition: 'English condition',
    },
    ...over,
  };
}

describe('localizeParam', () => {
  it('replaces each field the catalogue has and keeps the server text for the rest', () => {
    const out = localizeParam(card(), {
      what: 'Largo.',
      effect: { options: { gini: 'Gini en español.' }, condition: 'condición' },
    });
    expect(out.long_description).toBe('Largo.');
    expect(out.description).toBe('Short.');
    expect(out.valid_range).toBe('one of: gini, entropy');
    expect(out.effect).toEqual({
      kind: 'choice',
      options: { gini: 'Gini en español.', entropy: 'English entropy.' },
      condition: 'condición',
    });
  });

  it('puts `what` on description when the server sent no long description', () => {
    const out = localizeParam(card({ long_description: '' }), { what: 'Corto.' });
    expect(out.description).toBe('Corto.');
    expect(out.long_description).toBe('');
  });

  it('never adds a field the server did not send', () => {
    const out = localizeParam(card({ valid_range: null, effect: null }), {
      validRange: 'uno de: gini',
      effect: { text: 'nota' },
    });
    expect(out.valid_range).toBeNull();
    expect(out.effect).toBeNull();
  });

  it('returns the card unchanged without an entry', () => {
    const c = card();
    expect(localizeParam(c, undefined)).toBe(c);
  });
});
