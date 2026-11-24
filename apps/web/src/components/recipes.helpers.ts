/**
 * Recipes: which transformations each model trains with. The base is the
 * pipeline's own list of steps; a variant is a named copy of it; Automatic
 * adapts the base to the algorithm (the engine decides, see `traits`).
 * Variants live in `model_selection.recipe_variants`, so drafts, undo and
 * saving carry them with the models.
 */
import type { DatasetColumn } from '@/api/endpoints';
import type {
  ModelSelection,
  ModelSelectionEntry,
  ModelTraits,
  PipelineSpecStep,
  RecipeChoice,
  RecipeVariant,
  TaskType,
  Trial,
} from '@/api/types';

/** The API accepts at most this many variants. */
export const MAX_VARIANTS = 12;

const BASE: RecipeChoice = { mode: 'base' };

/** Recipes do not apply to forecasting: every model trains on the base. */
export const recipesAvailable = (task: TaskType | undefined): boolean => task !== 'time_series';

export const entryRecipe = (e: Pick<ModelSelectionEntry, 'recipe'>): RecipeChoice => e.recipe ?? BASE;

/** `base`, `auto` or `custom:<variant id>`. */
export function recipeKey(r: RecipeChoice | undefined): string {
  if (!r || r.mode === 'base') return 'base';
  return r.mode === 'custom' ? `custom:${r.variant_id ?? ''}` : r.mode;
}

/** An algorithm may be listed once per recipe. */
export const entryKey = (e: Pick<ModelSelectionEntry, 'id' | 'recipe'>): string =>
  `${e.id}|${recipeKey(e.recipe)}`;

export const variantsOf = (sel: ModelSelection): RecipeVariant[] => sel.recipe_variants ?? [];

/** The selection with these variants (the key is left out when there are none). */
export function withVariants(sel: ModelSelection, variants: RecipeVariant[]): ModelSelection {
  // Assigning an existing key keeps its place, so comparing with the saved copy stays exact.
  const next: ModelSelection = { ...sel };
  if (variants.length > 0) next.recipe_variants = variants;
  else delete next.recipe_variants;
  return next;
}

/** A free id (`[A-Za-z0-9_-]`, up to 40 characters) made from the name. */
export function newVariantId(name: string, variants: RecipeVariant[]): string {
  const slug =
    name
      .normalize('NFD')
      .replace(/[̀-ͯ]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 30) || 'variant';
  const taken = new Set(variants.map((v) => v.id));
  if (!taken.has(slug)) return slug;
  for (let i = 2; ; i++) {
    const id = `${slug}-${i}`;
    if (!taken.has(id)) return id;
  }
}

/** A new variant that starts as a copy of the base steps. */
export function addVariant(
  sel: ModelSelection,
  name: string,
  baseSteps: PipelineSpecStep[],
): { selection: ModelSelection; id: string } {
  const variants = variantsOf(sel);
  const id = newVariantId(name, variants);
  const copy = baseSteps.map((s) => ({ ...s, columns: [...s.columns], params: { ...s.params } }));
  return { selection: withVariants(sel, [...variants, { id, name: name.trim(), steps: copy }]), id };
}

export function renameVariant(sel: ModelSelection, id: string, name: string): ModelSelection {
  return withVariants(
    sel,
    variantsOf(sel).map((v) => (v.id === id ? { ...v, name: name.trim() } : v)),
  );
}

export function setVariantSteps(
  sel: ModelSelection,
  id: string,
  steps: PipelineSpecStep[],
): ModelSelection {
  if (JSON.stringify(variantsOf(sel).find((v) => v.id === id)?.steps) === JSON.stringify(steps)) return sel;
  return withVariants(
    sel,
    variantsOf(sel).map((v) => (v.id === id ? { ...v, steps } : v)),
  );
}

/** Models that used the deleted variant go back to the base steps. */
export function deleteVariant(sel: ModelSelection, id: string): ModelSelection {
  const models = sel.models?.map((m) => {
    if (m.recipe?.mode !== 'custom' || m.recipe.variant_id !== id) return m;
    const back = { ...m };
    delete back.recipe;
    return back;
  });
  return withVariants(
    { ...sel, ...(models ? { models } : {}) },
    variantsOf(sel).filter((v) => v.id !== id),
  );
}

/** How many models train with a variant. */
export function variantUses(sel: ModelSelection, id: string): number {
  return (sel.models ?? []).filter((m) => m.recipe?.mode === 'custom' && m.recipe.variant_id === id)
    .length;
}

/** Recipes the person may still give another copy of this algorithm. */
export function freeRecipes(
  entries: ModelSelectionEntry[],
  modelId: string,
  variants: RecipeVariant[],
): RecipeChoice[] {
  const used = new Set(entries.filter((e) => e.id === modelId).map((e) => recipeKey(e.recipe)));
  const all: RecipeChoice[] = [
    { mode: 'auto' },
    { mode: 'base' },
    ...variants.map((v) => ({ mode: 'custom' as const, variant_id: v.id })),
  ];
  return all.filter((r) => !used.has(recipeKey(r)));
}

export type AutoKind = 'scale' | 'scaleCovered' | 'noScale' | 'nonNegative' | 'same';

/** What Automatic does for an algorithm, from its traits (the engine has the last word). */
export function autoKind(traits: ModelTraits | undefined, baseScales = false): AutoKind {
  if (!traits) return 'same';
  if (traits.needs_non_negative) return 'nonNegative';
  if (traits.scale_sensitive) return baseScales ? 'scaleCovered' : 'scale';
  if (traits.tree_based) return 'noScale';
  return 'same';
}

/** The select value of a recipe. */
export const recipeValue = (r: RecipeChoice | undefined): string => recipeKey(r);

export function recipeFromValue(value: string): RecipeChoice {
  if (value === 'auto') return { mode: 'auto' };
  if (value.startsWith('custom:')) return { mode: 'custom', variant_id: value.slice(7) };
  return { mode: 'base' };
}

/** Trials of a run that were trained with a recipe other than the base. */
export const runUsesRecipes = (trials: Pick<Trial, 'recipe'>[]): boolean =>
  trials.some((t) => !!t.recipe && t.recipe.mode !== 'base');

/** The run was trained with the whole recipe fitted inside every fold. */
export const runIsLeakFree = (trials: Pick<Trial, 'recipe'>[]): boolean =>
  trials.some((t) => !!t.recipe?.applied && t.recipe.applied.length > 0);

/** Recipe keys of a run's trials, for the filter (`base`, `auto`, `custom:<id>`). */
export function trialRecipeKey(t: Pick<Trial, 'recipe'>): string {
  const r = t.recipe;
  if (!r || r.mode === 'base') return 'base';
  if (r.mode === 'custom') return `custom:${r.variant_id ?? ''}`;
  return r.mode;
}

const SCALERS = new Set([
  'standard_scaler',
  'minmax_scaler',
  'robust_scaler',
  'maxabs_scaler',
  'power_transformer',
  'quantile_transformer',
]);
/** Steps that cannot create a numeric column the automatic scaling would still have to scale. */
const KEEPS_COLUMNS = new Set([
  'imputation_mean',
  'imputation_median',
  'imputation_most_frequent',
  'imputation_constant',
  'drop_columns',
  'rename_columns',
  'one_hot_encoding',
  ...SCALERS,
]);

/**
 * True only when the base steps already scale every numeric column, so
 * Automatic would add nothing. Decided from what the screen knows (column
 * kinds and the steps); any doubt (a date, text or category column that is
 * not one-hot encoded, a step that makes new numbers, a two-valued number)
 * answers false: the engine has the last word and the results page says what
 * it really did.
 */
export function baseAlreadyScales(
  columns: Pick<DatasetColumn, 'name' | 'kind' | 'unique'>[] | undefined,
  target: string | null,
  steps: PipelineSpecStep[] | undefined,
): boolean {
  if (!columns || columns.length === 0 || !steps) return false;
  const active = steps.filter((s) => s.enabled !== false);
  if (active.some((s) => !KEEPS_COLUMNS.has(s.type))) return false;
  const todo = new Set<string>();
  const scaled = new Set<string>();
  for (const c of columns) {
    if (c.name === target) continue;
    if (c.kind === 'numeric') {
      if (c.unique <= 2) return false; // may or may not count as binary
      todo.add(c.name);
    } else if (c.kind !== 'boolean') {
      todo.add(`#${c.name}`); // needs a one-hot step to be certain
    }
  }
  const names = new Set(columns.map((c) => c.name));
  for (const s of active) {
    const cols = s.columns.filter((c) => names.has(c) || scaled.has(c) || todo.has(c));
    if (SCALERS.has(s.type)) for (const c of s.columns) scaled.add(c);
    else if (s.type === 'drop_columns') {
      for (const c of s.columns) {
        todo.delete(c);
        todo.delete(`#${c}`);
        scaled.delete(c);
      }
    } else if (s.type === 'one_hot_encoding') for (const c of cols) todo.delete(`#${c}`);
    else if (s.type === 'rename_columns') {
      const mapping = (s.params.mapping ?? {}) as Record<string, string>;
      for (const c of s.columns) {
        const to = mapping[c];
        if (!to || to === c) continue;
        if (todo.delete(c)) todo.add(to);
        if (todo.delete(`#${c}`)) todo.add(`#${to}`);
        if (scaled.delete(c)) scaled.add(to);
      }
    }
  }
  for (const c of todo) if (c.startsWith('#') || !scaled.has(c)) return false;
  return true;
}
