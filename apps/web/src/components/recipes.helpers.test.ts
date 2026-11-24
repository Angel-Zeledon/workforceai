import { describe, expect, it } from 'vitest';
import type { ModelSelection, PipelineSpecStep } from '@/api/types';
import {
  addVariant,
  autoKind,
  baseAlreadyScales,
  deleteVariant,
  entryKey,
  freeRecipes,
  newVariantId,
  recipeFromValue,
  recipeKey,
  recipesAvailable,
  renameVariant,
  runIsLeakFree,
  runUsesRecipes,
  setVariantSteps,
  trialRecipeKey,
  variantUses,
  variantsOf,
  withVariants,
} from './recipes.helpers';

const step = (id: string): PipelineSpecStep => ({
  id,
  type: 'standard_scaler',
  columns: ['a'],
  params: {},
  enabled: true,
});

describe('recipes.helpers', () => {
  it('identifies an entry by algorithm and recipe', () => {
    expect(entryKey({ id: 'lr' })).toBe('lr|base');
    expect(entryKey({ id: 'lr', recipe: { mode: 'auto' } })).toBe('lr|auto');
    expect(entryKey({ id: 'lr', recipe: { mode: 'custom', variant_id: 'v1' } })).toBe('lr|custom:v1');
    expect(recipeFromValue('custom:v1')).toEqual({ mode: 'custom', variant_id: 'v1' });
    expect(recipeKey(recipeFromValue('auto'))).toBe('auto');
  });

  it('hides recipes for time series only', () => {
    expect(recipesAvailable('time_series')).toBe(false);
    expect(recipesAvailable('classification')).toBe(true);
  });

  it('makes ids that are free and valid', () => {
    const v = [{ id: 'robust', name: 'Robust', steps: [] }];
    expect(newVariantId('Robust', v)).toBe('robust-2');
    expect(newVariantId('Escalado ñandú!', [])).toBe('escalado-nandu');
    expect(newVariantId('???', [])).toBe('variant');
    expect(newVariantId('x'.repeat(80), [])).toHaveLength(30);
  });

  it('a new variant copies the base and leaves it alone', () => {
    const base = [step('s1')];
    const { selection, id } = addVariant({ mode: 'single' }, '  Mine ', base);
    expect(id).toBe('mine');
    expect(variantsOf(selection)[0]).toMatchObject({ name: 'Mine', steps: base });
    expect(variantsOf(selection)[0]!.steps).not.toBe(base);
    expect(variantsOf(selection)[0]!.steps[0]).not.toBe(base[0]);
  });

  it('renames, edits and removes variants; the key goes away when empty', () => {
    let sel: ModelSelection = addVariant({ mode: 'single' }, 'A', [step('s1')]).selection;
    sel = renameVariant(sel, 'a', 'B');
    expect(variantsOf(sel)[0]!.name).toBe('B');
    sel = setVariantSteps(sel, 'a', []);
    expect(variantsOf(sel)[0]!.steps).toEqual([]);
    expect(setVariantSteps(sel, 'a', [])).toBe(sel);
    expect('recipe_variants' in deleteVariant(sel, 'a')).toBe(false);
    expect('recipe_variants' in withVariants(sel, [])).toBe(false);
  });

  it('deleting a variant sends its models back to the base', () => {
    const sel: ModelSelection = {
      mode: 'compare',
      models: [
        { id: 'lr', mode: 'auto', params: {}, recipe: { mode: 'custom', variant_id: 'a' } },
        { id: 'knn', mode: 'auto', params: {}, recipe: { mode: 'auto' } },
      ],
      recipe_variants: [{ id: 'a', name: 'A', steps: [] }],
    };
    expect(variantUses(sel, 'a')).toBe(1);
    const next = deleteVariant(sel, 'a');
    expect(next.models![0]).toEqual({ id: 'lr', mode: 'auto', params: {} });
    expect(next.models![1]!.recipe).toEqual({ mode: 'auto' });
  });

  it('offers the recipes an algorithm does not use yet', () => {
    const entries = [{ id: 'lr', mode: 'auto' as const, params: {}, recipe: { mode: 'auto' as const } }];
    const variants = [{ id: 'a', name: 'A', steps: [] }];
    expect(freeRecipes(entries, 'lr', variants).map(recipeKey)).toEqual(['base', 'custom:a']);
    expect(freeRecipes(entries, 'knn', variants)).toHaveLength(3);
  });

  it('reads Automatic from the traits', () => {
    const t = (over: object) => ({
      scale_sensitive: false,
      tree_based: false,
      needs_non_negative: false,
      handles_categorical_natively: false,
      handles_missing_natively: false,
      reason: 'not_assessed',
      ...over,
    });
    expect(autoKind(t({ scale_sensitive: true }))).toBe('scale');
    expect(autoKind(t({ tree_based: true }))).toBe('noScale');
    expect(autoKind(t({ needs_non_negative: true, scale_sensitive: true }))).toBe('nonNegative');
    expect(autoKind(t({}))).toBe('same');
    expect(autoKind(undefined)).toBe('same');
  });

  it('reads recipes off a run', () => {
    const base = { recipe: { mode: 'base' as const } };
    const auto = { recipe: { mode: 'auto' as const, applied: [{ kind: 'auto_scale' }] } };
    expect(runUsesRecipes([base, {}])).toBe(false);
    expect(runUsesRecipes([base, auto])).toBe(true);
    expect(runIsLeakFree([base])).toBe(false);
    expect(runIsLeakFree([base, auto])).toBe(true);
    expect(trialRecipeKey({})).toBe('base');
    expect(trialRecipeKey({ recipe: { mode: 'custom', variant_id: 'a' } })).toBe('custom:a');
  });
});

describe('baseAlreadyScales', () => {
  const num = (name: string, unique = 50) => ({ name, kind: 'numeric' as const, unique });
  const step = (type: string, columns: string[], params: Record<string, unknown> = {}) => ({
    id: type + columns.join(''),
    type,
    columns,
    params,
    enabled: true,
  });

  it('is true only when every numeric column is scaled and nothing can add new numbers', () => {
    const cols = [num('a'), num('b'), { name: 'y', kind: 'categorical' as const, unique: 2 }];
    expect(baseAlreadyScales(cols, 'y', [step('standard_scaler', ['a', 'b'])])).toBe(true);
    expect(baseAlreadyScales(cols, 'y', [step('standard_scaler', ['a'])])).toBe(false);
    expect(baseAlreadyScales(cols, 'y', [])).toBe(false);
    // A dropped column no longer needs scaling; a renamed one keeps its scaling.
    expect(baseAlreadyScales(cols, 'y', [step('standard_scaler', ['a']), step('drop_columns', ['b'])])).toBe(true);
    expect(
      baseAlreadyScales(cols, 'y', [
        step('standard_scaler', ['a', 'b']),
        step('rename_columns', ['a'], { mapping: { a: 'z' } }),
      ]),
    ).toBe(true);
  });

  it('does not guess when something is unclear', () => {
    const scaledAll = step('standard_scaler', ['a']);
    // Unknown step, an un-encoded category or date, a two-valued number, no column info.
    expect(baseAlreadyScales([num('a')], null, [scaledAll, step('date_extraction', ['d'])])).toBe(false);
    expect(baseAlreadyScales([num('a'), { name: 'c', kind: 'categorical', unique: 4 }], null, [scaledAll])).toBe(false);
    expect(
      baseAlreadyScales([num('a'), { name: 'c', kind: 'categorical', unique: 4 }], null, [scaledAll, step('one_hot_encoding', ['c'])]),
    ).toBe(true);
    expect(baseAlreadyScales([num('a'), num('f', 2)], null, [scaledAll])).toBe(false);
    expect(baseAlreadyScales(undefined, null, [scaledAll])).toBe(false);
  });

  it('autoKind names the covered case', () => {
    expect(autoKind({ scale_sensitive: true } as never, true)).toBe('scaleCovered');
    expect(autoKind({ scale_sensitive: true } as never, false)).toBe('scale');
  });
});
