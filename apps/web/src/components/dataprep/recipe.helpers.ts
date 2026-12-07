/** Pure helpers of the "Prepare data" recipe editor (no React). */
import type { PrepOp, PrepStep, Recipe } from '@/api/dataprep';

export const OPS: readonly PrepOp[] = [
  'join',
  'union',
  'filter',
  'select',
  'rename',
  'group_by',
  'pivot',
  'unpivot',
  'compute',
  'sort',
  'dedupe',
  'sample',
];

export const MAX_INPUTS = 6;
export const MAX_STEPS = 30;

export function emptyRecipe(): Recipe {
  return { version: 1, target: null, inputs: [], steps: [] };
}

/** `Orders 2024.csv` -> `Orders_2024`: a name a recipe can use, unique among `taken`. */
export function aliasFor(name: string, taken: readonly string[]): string {
  let base = name
    .replace(/\.[A-Za-z0-9]{1,5}$/, '')
    .replace(/[^A-Za-z0-9_]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 28);
  if (!/^[A-Za-z]/.test(base)) base = `t_${base}`.replace(/_+$/, '') || 'table';
  if (!taken.includes(base)) return base;
  for (let n = 2; n < 100; n++) {
    const cand = `${base}_${n}`;
    if (!taken.includes(cand)) return cand;
  }
  return `${base}_x`;
}

export function nextStepId(recipe: Recipe): string {
  const used = new Set([...recipe.steps.map((s) => s.id), ...recipe.inputs.map((i) => i.alias)]);
  for (let n = recipe.steps.length + 1; n < 1000; n++) {
    if (!used.has(`s${n}`)) return `s${n}`;
  }
  return `s${Date.now()}`;
}

/** The table a new step reads by default: the last step, else the first input. */
export function defaultSource(recipe: Recipe): string {
  return recipe.steps.at(-1)?.id ?? recipe.inputs[0]?.alias ?? '';
}

export function newStep(op: PrepOp, recipe: Recipe): PrepStep {
  const base = { id: nextStepId(recipe), op, source: defaultSource(recipe) };
  switch (op) {
    case 'join':
      return { ...base, with: recipe.inputs.find((i) => i.alias !== base.source)?.alias ?? '', how: 'left', keys: [{ left: '', right: '' }], coerce_keys: false, as_of: null };
    case 'union':
      return { ...base, with: recipe.inputs.find((i) => i.alias !== base.source)?.alias ?? '', origin_column: null };
    case 'filter':
      return { ...base, mode: 'all', conditions: [{ column: '', operator: 'eq', value: '' }] };
    case 'select':
      return { ...base, mode: 'keep', columns: [] };
    case 'rename':
      return { ...base, renames: [{ from: '', to: '' }] };
    case 'group_by':
      return { ...base, keys: [], aggregations: [{ fn: 'count', column: '*', as: null }] };
    case 'pivot':
      return { ...base, index: [], columns: '', values: '', agg: 'sum' };
    case 'unpivot':
      return { ...base, id_columns: [], value_columns: [], name_column: 'variable', value_column: 'value' };
    case 'compute':
      return { ...base, name: '', expression: '', overwrite: false };
    case 'sort':
      return { ...base, by: [{ column: '', ascending: true }] };
    case 'dedupe':
      return { ...base, columns: [], keep: 'first' };
    case 'sample':
      return { ...base, n: 1000, fraction: null, seed: 0 };
  }
}

/** Removes a step; whatever read it now reads what it read. */
export function removeStep(recipe: Recipe, id: string): Recipe {
  const gone = recipe.steps.find((s) => s.id === id);
  if (!gone) return recipe;
  const first = recipe.inputs[0]?.alias ?? '';
  const steps = recipe.steps
    .filter((s) => s.id !== id)
    .map((s) => ({
      ...s,
      source: s.source === id ? gone.source : s.source,
      with: s.with === id ? first : s.with,
    }));
  return { ...recipe, steps };
}

/** Removes an input and the steps that cannot work without it. */
export function removeInput(recipe: Recipe, alias: string): Recipe {
  let out: Recipe = { ...recipe, inputs: recipe.inputs.filter((i) => i.alias !== alias) };
  for (const s of recipe.steps) {
    if (s.source === alias || s.with === alias) out = removeStep(out, s.id);
  }
  return out;
}

/** Names a step can read from: inputs, then the steps before it. */
export function sourcesFor(recipe: Recipe, stepId: string): string[] {
  const out = recipe.inputs.map((i) => i.alias);
  for (const s of recipe.steps) {
    if (s.id === stepId) break;
    out.push(s.id);
  }
  return out;
}

const filled = (v: unknown): boolean => typeof v === 'string' && v.trim() !== '';
const nonEmpty = (v: unknown): boolean => Array.isArray(v) && v.length > 0;

/** Has the step every field the server needs? (The server still validates.) */
export function stepComplete(s: PrepStep): boolean {
  switch (s.op) {
    case 'join': {
      if (!filled(s.with)) return false;
      const keys = (s.keys ?? []) as Array<{ left: string; right: string }>;
      const okKeys = keys.every((k) => filled(k.left) && filled(k.right));
      if (s.as_of) return filled(s.as_of.left) && filled(s.as_of.right) && okKeys;
      return keys.length > 0 && okKeys;
    }
    case 'union':
      return filled(s.with);
    case 'filter':
      return (
        nonEmpty(s.conditions) &&
        (s.conditions ?? []).every(
          (c) =>
            filled(c.column) &&
            (c.operator === 'is_null' ||
              c.operator === 'not_null' ||
              (Array.isArray(c.value) ? c.value.length > 0 : c.value !== '' && c.value != null)),
        )
      );
    case 'select':
      return nonEmpty(s.columns);
    case 'rename':
      return nonEmpty(s.renames) && (s.renames ?? []).every((r) => filled(r.from) && filled(r.to));
    case 'group_by':
      return (
        nonEmpty(s.aggregations) &&
        (s.aggregations ?? []).every((a) => filled(a.column) && (a.fn === 'count' || a.column !== '*'))
      );
    case 'pivot':
      return nonEmpty(s.index) && filled(s.columns) && filled(s.values);
    case 'unpivot':
      return nonEmpty(s.value_columns) && filled(s.name_column) && filled(s.value_column);
    case 'compute':
      return filled(s.name) && filled(s.expression);
    case 'sort':
      return nonEmpty(s.by) && (s.by ?? []).every((b) => filled(b.column));
    case 'dedupe':
      return true;
    case 'sample':
      return (s.n != null && s.n >= 1) || (s.fraction != null && s.fraction > 0 && s.fraction <= 1);
  }
}

export function recipeComplete(r: Recipe): boolean {
  return r.inputs.length > 0 && r.steps.length > 0 && r.steps.every(stepComplete);
}

/** The recipe as sent to the server: values typed as the API wants them. */
export function toPayload(r: Recipe): Recipe {
  return {
    ...r,
    target: r.target?.trim() ? r.target.trim() : null,
    steps: r.steps.map((s) => {
      if (s.op === 'group_by') {
        return {
          ...s,
          aggregations: (s.aggregations ?? []).map((a) => ({ ...a, as: a.as?.trim() ? a.as.trim() : null })),
        };
      }
      if (s.op === 'dedupe') return { ...s, columns: (s.columns as string[]) ?? [] };
      if (s.op === 'join' && !s.as_of) return { ...s, as_of: null };
      return s;
    }),
  };
}

/** Text of a condition value box -> what the API takes (a list for "in"). */
export function parseValue(text: string, list: boolean): string | string[] {
  if (!list) return text;
  return text
    .split(',')
    .map((x) => x.trim())
    .filter((x) => x !== '');
}

export function valueText(v: unknown): string {
  if (Array.isArray(v)) return v.join(', ');
  return v == null ? '' : String(v);
}
