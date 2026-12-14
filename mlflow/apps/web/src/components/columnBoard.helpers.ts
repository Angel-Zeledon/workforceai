/**
 * Pure rules behind the column board: the pipeline (an ordered list of steps)
 * seen as "what happens to each column". Nothing here talks to React or the
 * API, and the stored shape (`PipelineSpecStep[]`) is unchanged.
 *
 * Validity (what may run on a column, when a step uses a column up) is shared
 * with `stepWizard.helpers` / `stepCompatibility`, which mirror the server.
 */

import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, StepCard, StepRecommendation } from '@/api/types';
import { moveStep, seedParamsFromCatalog } from './PipelineStudio.helpers';
import { isKindCompatible } from './stepCompatibility';
import { paramErrors, stepBlockFor, type WizardContext } from './stepWizard.helpers';

type Params = Record<string, unknown>;
type Catalog = Map<string, StepCard>;
type NewId = () => string;

/** An operation the user can pick for a column. */
export interface Operation {
  type: string;
  params: Params;
}

/** One step, seen from a column: `name` is what the column is called there. */
export interface ColumnOp {
  step: PipelineSpecStep;
  index: number;
  name: string;
}

export interface ColumnTrace {
  /** Name before step `i`, for every `i` up to and including the end. */
  names: string[];
  ops: ColumnOp[];
  /** First enabled step that replaces the column with others (or drops it). */
  consumedBy: ColumnOp | null;
}

export interface BoardRow extends ColumnTrace {
  /** Name in the dataset. */
  name: string;
  /** Name after the last step. */
  current: string;
  column: DatasetColumn;
  /** Why no operation may touch it. */
  block: 'target' | 'dateIndex' | null;
  /** Time series: this is the series being forecast. */
  isTargetSeries: boolean;
}

// ─── Plain-language groups ───────────────────────────────────────────

export const OP_GROUPS = [
  'fill',
  'encode',
  'scale',
  'distribution',
  'outliers',
  'dates',
  'text',
  'structure',
  'other',
  'remove',
] as const;
export type OpGroup = (typeof OP_GROUPS)[number];

/** Steps whose engine category is wider than the question the user is asking. */
const GROUP_BY_TYPE: Record<string, OpGroup> = {
  quantile_transformer: 'distribution',
  power_transformer: 'distribution',
  log_transform: 'distribution',
  drop_columns: 'remove',
};
const GROUP_BY_CATEGORY: Record<string, OpGroup> = {
  imputation: 'fill',
  scaling: 'scale',
  encoding: 'encode',
  outliers: 'outliers',
  datetime: 'dates',
  text: 'text',
  structural: 'structure',
};
/** A column needs at most one of these: picking another one swaps it. */
const EXCLUSIVE: ReadonlySet<OpGroup> = new Set(['fill', 'scale', 'encode', 'remove']);

export function opGroup(card: Pick<StepCard, 'id' | 'category'>): OpGroup {
  return GROUP_BY_TYPE[card.id] ?? GROUP_BY_CATEGORY[card.category] ?? 'other';
}

/** Operations that only make sense on several columns together. */
export function isAcrossColumns(card: Pick<StepCard, 'id' | 'category'>): boolean {
  return (
    card.category === 'dimensionality' ||
    card.category === 'feature_selection' ||
    card.category === 'feature_interaction' ||
    card.id === 'normalizer'
  );
}

/** Stable key of an operation; imputation counts once per strategy. */
export function opKey(op: { type: string; params: Params }): string {
  return op.type === 'imputation' ? `imputation:${String(op.params.strategy ?? 'mean')}` : op.type;
}

export function sameParams(a: Params, b: Params): boolean {
  const norm = (p: Params) =>
    JSON.stringify(
      Object.keys(p)
        .filter((k) => p[k] !== null && p[k] !== undefined)
        .sort()
        .map((k) => [k, p[k]]),
    );
  return norm(a) === norm(b);
}

/** Defaults for a freshly picked operation on `name`. */
export function operationParams(card: StepCard, preset: Params, name: string): Params {
  const params = { ...seedParamsFromCatalog(card), ...preset };
  if (card.id === 'rename_columns') params.mapping = { [name]: name };
  return params;
}

// ─── Reading the pipeline by column ──────────────────────────────────

function outputName(step: Pick<PipelineSpecStep, 'type' | 'params' | 'enabled'>, name: string): string {
  if (step.type !== 'rename_columns' || !step.enabled) return name;
  const to = ((step.params.mapping ?? {}) as Params)[name];
  return typeof to === 'string' && to ? to : name;
}

function consumes(type: string, catalogById: Catalog): boolean {
  return type !== 'rename_columns' && catalogById.get(type)?.changes_columns === true;
}

export function traceColumn(
  name: string,
  steps: PipelineSpecStep[],
  catalogById: Catalog,
): ColumnTrace {
  const names = [name];
  const ops: ColumnOp[] = [];
  let consumedBy: ColumnOp | null = null;
  let current = name;
  steps.forEach((step, index) => {
    if (step.columns.includes(current)) {
      const op = { step, index, name: current };
      ops.push(op);
      if (step.enabled && !consumedBy && consumes(step.type, catalogById)) consumedBy = op;
      current = outputName(step, current);
    }
    names.push(current);
  });
  return { names, ops, consumedBy };
}

export function boardRows(
  profileColumns: DatasetColumn[],
  steps: PipelineSpecStep[],
  catalogById: Catalog,
  ctx: WizardContext,
): BoardRow[] {
  return profileColumns.map((column) => {
    const trace = traceColumn(column.name, steps, catalogById);
    return {
      ...trace,
      name: column.name,
      current: trace.names[trace.names.length - 1]!,
      column,
      block: columnBlock(column.name, ctx),
      isTargetSeries: ctx.isForecast && column.name === ctx.target,
    };
  });
}

function columnBlock(name: string, ctx: WizardContext): BoardRow['block'] {
  if (!ctx.isForecast && ctx.target !== null && name === ctx.target) return 'target';
  if (ctx.isForecast && ctx.dateColumn !== null && name === ctx.dateColumn) return 'dateIndex';
  return null;
}

// ─── Changing the pipeline by column ─────────────────────────────────

/** Steps after `index` that used the column as `from` now use it as `to`. */
function renameLater(
  steps: PipelineSpecStep[],
  index: number,
  from: string,
  to: string,
): PipelineSpecStep[] {
  if (from === to) return steps;
  let done = false;
  return steps.map((s, i) => {
    if (done || i <= index || !s.columns.includes(from)) return s;
    const next = { ...s, columns: [...new Set(s.columns.map((c) => (c === from ? to : c)))] };
    if (s.type === 'rename_columns') {
      const { [from]: target, ...rest } = (s.params.mapping ?? {}) as Params;
      next.params = { ...s.params, mapping: { ...rest, [to]: target } };
      if (s.enabled) done = true;
    }
    return next;
  });
}

/**
 * A column a step has just replaced (one-hot, drop...) no longer exists for
 * the steps after it: take it out of them.
 */
function dropLaterUses(
  steps: PipelineSpecStep[],
  after: number,
  names: string[],
): PipelineSpecStep[] {
  let next = steps;
  for (const name of names) {
    const ids = next.filter((s, i) => i > after && s.columns.includes(name)).map((s) => s.id);
    for (const id of ids) next = removeColumnFromStep(next, id, name);
  }
  return next;
}

/**
 * Give some columns of a step another operation (or other settings). When
 * the step has other columns too, they keep theirs and the changed ones get
 * a step of their own right after it.
 */
export function replaceOperation(
  steps: PipelineSpecStep[],
  stepId: string,
  names: string[],
  op: Operation,
  newId: NewId,
  catalogById?: Catalog,
): { steps: PipelineSpecStep[]; stepId: string } {
  const index = steps.findIndex((s) => s.id === stepId);
  const step = steps[index];
  if (!step) return { steps, stepId };
  if (step.type === op.type && sameParams(step.params, op.params)) return { steps, stepId };
  const moved = step.columns.filter((c) => names.includes(c));
  const rest = step.columns.filter((c) => !names.includes(c));
  if (moved.length === 0) return { steps, stepId };

  let next: PipelineSpecStep[];
  let at = index;
  let id = stepId;
  let replacement: PipelineSpecStep;
  if (rest.length === 0) {
    replacement = { ...step, type: op.type, params: { ...op.params } };
    next = steps.map((s, i) => (i === index ? replacement : s));
  } else {
    id = newId();
    replacement = { id, type: op.type, columns: moved, params: { ...op.params }, enabled: step.enabled };
    next = [...steps];
    next.splice(index, 1, { ...step, columns: rest }, replacement);
    at = index + 1;
  }
  for (const c of moved) {
    next = renameLater(next, at, outputName(step, c), outputName(replacement, c));
  }
  // Becoming a step that replaces the column: later steps cannot use it.
  if (catalogById && replacement.enabled && consumes(op.type, catalogById)) {
    next = dropLaterUses(next, next.findIndex((s) => s.id === id), moved.map((c) => outputName(replacement, c)));
  }
  return { steps: next, stepId: id };
}

/**
 * Put an edited whole step back in its place; a column it names differently
 * from before keeps its later steps.
 */
export function replaceStep(
  steps: PipelineSpecStep[],
  next: PipelineSpecStep,
  catalogById?: Catalog,
): PipelineSpecStep[] {
  const index = steps.findIndex((s) => s.id === next.id);
  const before = steps[index];
  if (!before) return steps;
  let out = steps.map((s, i) => (i === index ? next : s));
  for (const c of new Set([...before.columns, ...next.columns])) {
    const was = before.columns.includes(c) ? outputName(before, c) : c;
    const is = next.columns.includes(c) ? outputName(next, c) : c;
    out = renameLater(out, index, was, is);
  }
  if (catalogById && next.enabled && consumes(next.type, catalogById) && !consumes(before.type, catalogById)) {
    out = dropLaterUses(out, index, next.columns);
  }
  return out;
}

/** Change the settings of one column of a step (splitting it off if shared). */
export function editColumnStep(
  steps: PipelineSpecStep[],
  stepId: string,
  name: string,
  params: Params,
  newId: NewId,
): { steps: PipelineSpecStep[]; stepId: string } {
  const step = steps.find((s) => s.id === stepId);
  if (!step) return { steps, stepId };
  return replaceOperation(steps, stepId, [name], { type: step.type, params }, newId);
}

/** Take one column out of a step; a step with no columns left goes away. */
export function removeColumnFromStep(
  steps: PipelineSpecStep[],
  stepId: string,
  name: string,
): PipelineSpecStep[] {
  const index = steps.findIndex((s) => s.id === stepId);
  const step = steps[index];
  if (!step || !step.columns.includes(name)) return steps;
  const restored = renameLater(steps, index, outputName(step, name), name);
  const rest = step.columns.filter((c) => c !== name);
  if (rest.length === 0) return restored.filter((s) => s.id !== stepId);
  return restored.map((s) => (s.id === stepId ? { ...s, columns: rest } : s));
}

/** Remove every operation of these dataset columns. */
export function clearColumns(
  steps: PipelineSpecStep[],
  columns: string[],
  catalogById: Catalog,
): PipelineSpecStep[] {
  let next = steps;
  for (const column of columns) {
    // Last first, so undoing a rename does not change the names still to visit.
    for (const op of traceColumn(column, next, catalogById).ops.reverse()) {
      next = removeColumnFromStep(next, op.step.id, op.name);
    }
  }
  return next;
}

export interface ApplyContext {
  catalogById: Catalog;
  ctx: WizardContext;
  newId: NewId;
  /** Id for the step, if one has to be created (a recommendation's own id). */
  preferredId?: string;
}

/** The operation of this column that picking `op` would take the place of. */
function swapTarget(trace: ColumnTrace, op: Operation, catalogById: Catalog): ColumnOp | null {
  const card = catalogById.get(op.type);
  if (!card) return null;
  const group = opGroup(card);
  if (EXCLUSIVE.has(group)) {
    const same = trace.ops.find((o) => {
      const c = catalogById.get(o.step.type);
      return o.step.enabled && c && !isAcrossColumns(c) && opGroup(c) === group;
    });
    if (same) return same;
  }
  return consumes(op.type, catalogById) ? trace.consumedBy : null;
}

function sameOp(o: ColumnOp, op: Operation): boolean {
  return o.step.enabled && o.step.type === op.type && sameParams(o.step.params, op.params);
}

/**
 * Apply an operation to dataset columns, where it makes sense in the order:
 *
 * - it takes the place of an operation of the same exclusive kind;
 * - otherwise it runs after everything the column already has, but before the
 *   step that replaces the column, if any;
 * - it joins an enabled step with the same type and settings when that keeps
 *   this order, else it becomes a step of its own.
 */
export function applyOperation(
  steps: PipelineSpecStep[],
  columns: string[],
  op: Operation,
  { catalogById, ctx, newId, preferredId }: ApplyContext,
): { steps: PipelineSpecStep[]; stepIdByColumn: Record<string, string> } {
  const card = catalogById.get(op.type);
  const stepIdByColumn: Record<string, string> = {};
  const swaps = new Map<string, string[]>();
  const place: string[] = [];
  for (const column of columns) {
    const trace = traceColumn(column, steps, catalogById);
    const last = trace.ops[trace.ops.length - 1];
    const target = swapTarget(trace, op, catalogById);
    const same = target && sameOp(target, op) ? target : last && sameOp(last, op) ? last : null;
    if (same) stepIdByColumn[column] = same.step.id;
    else if (target) swaps.set(target.step.id, [...(swaps.get(target.step.id) ?? []), column]);
    else place.push(column);
  }

  let next = steps;
  const single = card?.category === 'text';
  for (const [stepId, cols] of swaps) {
    // A text operation takes one column per step: one swap for each.
    for (const group of single ? cols.map((c) => [c]) : [cols]) {
      const names = group.map(
        (c) => traceColumn(c, next, catalogById).ops.find((o) => o.step.id === stepId)?.name ?? c,
      );
      const r = replaceOperation(next, stepId, names, op, newId, catalogById);
      next = r.steps;
      for (const c of group) stepIdByColumn[c] = r.stepId;
    }
  }

  const isolated = (name: string) => ctx.isForecast && name === ctx.target;
  let freshId = preferredId;
  for (const column of place) {
    const trace = traceColumn(column, next, catalogById);
    const limit = trace.consumedBy?.index ?? next.length;
    const name = trace.names[limit]!;
    const lastTouch = Math.max(-1, ...trace.ops.filter((o) => o.index < limit).map((o) => o.index));
    let join = -1;
    if (!single && !isolated(column)) {
      for (let i = limit - 1; i > lastTouch; i -= 1) {
        const s = next[i]!;
        if (
          s.enabled &&
          s.type === op.type &&
          sameParams(s.params, op.params) &&
          !s.columns.some(isolated)
        ) {
          join = i;
          break;
        }
      }
    }
    if (join >= 0) {
      const id = next[join]!.id;
      next = next.map((s, i) => (i === join ? { ...s, columns: [...s.columns, name] } : s));
      stepIdByColumn[column] = id;
      continue;
    }
    const id = freshId && !next.some((s) => s.id === freshId) ? freshId : newId();
    freshId = undefined;
    const created: PipelineSpecStep = {
      id,
      type: op.type,
      columns: [name],
      params: { ...op.params },
      enabled: true,
    };
    next = [...next.slice(0, limit), created, ...next.slice(limit)];
    stepIdByColumn[column] = id;
  }
  return { steps: next, stepIdByColumn };
}

/** Move the whole step past the previous (-1) / next (1) step of this column. */
export function moveColumnOp(
  steps: PipelineSpecStep[],
  column: string,
  stepId: string,
  direction: -1 | 1,
  catalogById: Catalog,
): PipelineSpecStep[] {
  const { ops } = traceColumn(column, steps, catalogById);
  const at = ops.findIndex((o) => o.step.id === stepId);
  const from = ops[at];
  const to = ops[at + direction];
  if (!from || !to) return steps;
  return moveStep(steps, from.index, to.index);
}

/** False at the ends, or when the new order would not work. */
export function canMoveColumnOp(
  steps: PipelineSpecStep[],
  column: string,
  stepId: string,
  direction: -1 | 1,
  profileColumns: DatasetColumn[],
  catalogById: Catalog,
  ctx: WizardContext,
): boolean {
  const moved = moveColumnOp(steps, column, stepId, direction, catalogById);
  if (moved === steps) return false;
  const before = stepProblems(steps, profileColumns, catalogById, ctx);
  const after = stepProblems(moved, profileColumns, catalogById, ctx);
  return Object.keys(after).every((id) => id in before);
}

// ─── What can be picked ──────────────────────────────────────────────

export interface OperationOption {
  key: string;
  type: string;
  /** Preset over the defaults (imputation: the strategy). */
  preset: Params;
  group: OpGroup;
  card: StepCard;
  /** Made for this type of column (false: works, but unusual). */
  usual: boolean;
  /** Dataset columns, among the asked ones, it can run on. */
  columns: string[];
  /** Every one of those columns already has it. */
  applied: boolean;
  /** Single column: the operation it would take the place of. */
  replaces: ColumnOp | null;
}

/** The settings variants an operation is offered in. */
export function operationVariants(card: StepCard): Params[] {
  if (card.id !== 'imputation') return [{}];
  const choices = card.param_schema.find((p) => p.name === 'strategy')?.choices ?? [];
  return choices.length > 0 ? choices.map((strategy) => ({ strategy })) : [{}];
}

function fitsRow(
  row: BoardRow,
  card: StepCard,
  preset: Params,
  catalogById: Catalog,
  ctx: WizardContext,
): boolean {
  if (row.block) return false;
  const params = { ...seedParamsFromCatalog(card), ...preset };
  if (stepBlockFor(card, new Set([row.column.kind]), ctx, row.isTargetSeries, params)) return false;
  if (row.consumedBy) {
    if (card.id === 'rename_columns') return false;
    const consumer = catalogById.get(row.consumedBy.step.type);
    if (consumer && isAcrossColumns(consumer) && consumes(card.id, catalogById)) return false;
  }
  return true;
}

function isUsual(card: StepCard, kind: string): boolean {
  const listed = card.applicable_dtypes as string[];
  if (listed.length === 0 || listed.includes('any') || listed.includes(kind)) return true;
  return kind === 'boolean' && listed.includes('categorical');
}

/** Operations valid for these columns, in group order. */
export function operationOptions(
  rows: BoardRow[],
  catalog: StepCard[],
  catalogById: Catalog,
  ctx: WizardContext,
): OperationOption[] {
  const out: OperationOption[] = [];
  for (const card of catalog) {
    if (isAcrossColumns(card)) continue;
    if (card.id === 'rename_columns' && rows.length !== 1) continue;
    for (const preset of operationVariants(card)) {
      const fit = rows.filter((r) => fitsRow(r, card, preset, catalogById, ctx));
      if (fit.length === 0) continue;
      const has = (r: BoardRow) =>
        r.ops.some(
          (o) => o.step.enabled && opKey(o.step) === opKey({ type: card.id, params: preset }),
        );
      const applied = fit.every(has);
      const only = fit.length === 1 && rows.length === 1 ? fit[0]! : null;
      out.push({
        key: opKey({ type: card.id, params: preset }),
        type: card.id,
        preset,
        group: opGroup(card),
        card,
        usual: fit.some((r) => isUsual(card, r.column.kind)),
        columns: fit.map((r) => r.name),
        applied,
        replaces:
          only && !applied
            ? swapTarget(
                only,
                { type: card.id, params: operationParams(card, preset, only.current) },
                catalogById,
              )
            : null,
      });
    }
  }
  return out.sort((a, b) => OP_GROUPS.indexOf(a.group) - OP_GROUPS.indexOf(b.group));
}

/** A new across-columns step, on every column it can use that is still there. */
export function newAcrossStep(
  card: StepCard,
  steps: PipelineSpecStep[],
  profileColumns: DatasetColumn[],
  catalogById: Catalog,
  ctx: WizardContext,
  id: string,
): PipelineSpecStep {
  const params = seedParamsFromCatalog(card);
  const columns = boardRows(profileColumns, steps, catalogById, ctx)
    .filter(
      (r) =>
        !r.isTargetSeries &&
        !r.consumedBy &&
        isUsual(card, r.column.kind) &&
        fitsRow(r, card, params, catalogById, ctx),
    )
    .map((r) => r.current);
  return { id, type: card.id, ...pickInteractionColumns(card, columns, profileColumns, params) };
}

/**
 * Steps that add a column per pair or per category must start small: two
 * number columns for a combination, a category and two numbers for group
 * statistics. The user widens them in the editor.
 */
function pickInteractionColumns(
  card: StepCard,
  columns: string[],
  profileColumns: DatasetColumn[],
  params: Params,
): { columns: string[]; params: Params; enabled: true } {
  const kindOf = (name: string) => profileColumns.find((c) => c.name === name)?.kind;
  if (card.id === 'numeric_combination') {
    return { columns: columns.filter((c) => kindOf(c) === 'numeric').slice(0, 2), params, enabled: true };
  }
  if (card.id === 'group_statistics') {
    const by = columns.find((c) => kindOf(c) === 'categorical');
    const values = columns.filter((c) => kindOf(c) === 'numeric').slice(0, 2);
    return by
      ? { columns: [by, ...values], params: { ...params, by }, enabled: true }
      : { columns: [], params, enabled: true };
  }
  return { columns, params, enabled: true };
}

// ─── What is wrong ───────────────────────────────────────────────────

export interface StepProblem {
  kind:
    | 'empty'
    | 'missing'
    | 'consumed'
    | 'target'
    | 'dateIndex'
    | 'dtype'
    | 'single'
    | 'rename'
    | 'components'
    | 'params';
  columns: string[];
  /** `consumed`: position of the step that used the column up. */
  byIndex?: number;
}

/** Problems the server would raise, by step id, so they show before saving. */
export function stepProblems(
  steps: PipelineSpecStep[],
  profileColumns: DatasetColumn[],
  catalogById: Catalog,
  ctx: WizardContext,
): Record<string, StepProblem> {
  const out: Record<string, StepProblem> = {};
  const alive = new Map<string, DatasetColumn>(profileColumns.map((c) => [c.name, c]));
  const usedUp = new Map<string, number>();
  steps.forEach((step, index) => {
    if (!step.enabled) return;
    const card = catalogById.get(step.type);
    const set = (kind: StepProblem['kind'], columns: string[], byIndex?: number) => {
      out[step.id] ??= { kind, columns, ...(byIndex === undefined ? {} : { byIndex }) };
    };
    if (step.columns.length === 0) set('empty', []);
    for (const block of ['target', 'dateIndex'] as const) {
      const hit = step.columns.filter((c) => columnBlock(c, ctx) === block);
      if (hit.length > 0) set(block, hit);
    }
    const gone = step.columns.filter((c) => usedUp.has(c) && !alive.has(c));
    if (gone.length > 0) set('consumed', gone, usedUp.get(gone[0]!));
    // With no profile yet there is nothing to compare names against.
    const missing = profileColumns.length
      ? step.columns.filter((c) => !alive.has(c) && !usedUp.has(c))
      : [];
    if (missing.length > 0) set('missing', missing);
    if (card) {
      if (card.category === 'text' && step.columns.length > 1) set('single', step.columns);
      const wrong = step.columns.filter((c) => {
        const kind = alive.get(c)?.kind;
        return kind !== undefined && !isKindCompatible(card, kind, step.params);
      });
      if (wrong.length > 0) set('dtype', wrong);
      if (ctx.isForecast && ctx.target !== null && step.columns.length > 1 && step.columns.includes(ctx.target)) {
        set('single', [ctx.target]);
      }
      if (Object.keys(paramErrors(card, step.params)).length > 0) set('params', []);
      const keep = step.params.n_components;
      if (
        step.type === 'pca' &&
        typeof keep === 'number' &&
        Number.isInteger(keep) &&
        keep > step.columns.length
      ) {
        set('components', step.columns);
      }
    }
    if (step.type === 'rename_columns') {
      // All at once, as the server does: swapping two names is fine, leaving
      // two columns with one name is not.
      const renamed = [...alive].map(
        ([name, column]) =>
          [step.columns.includes(name) ? outputName(step, name) : name, column] as const,
      );
      const clash = renamed.map(([n]) => n).filter((n, i, all) => all.indexOf(n) !== i);
      if (clash.length > 0) {
        set('rename', [...new Set(clash)]);
        return;
      }
      alive.clear();
      for (const [name, column] of renamed) {
        alive.set(name, column);
        usedUp.delete(name);
      }
    } else if (consumes(step.type, catalogById)) {
      for (const c of step.columns) {
        if (!alive.delete(c)) continue;
        usedUp.set(c, index);
      }
    }
  });
  return out;
}

// ─── Recommendations ─────────────────────────────────────────────────

/** Recommendations still worth showing for a column, best first. */
export function columnSuggestions(
  row: BoardRow,
  recommendations: StepRecommendation[],
  catalogById: Catalog,
  ctx: WizardContext,
): StepRecommendation[] {
  if (row.block || row.consumedBy || row.isTargetSeries) return [];
  const out: StepRecommendation[] = [];
  const seen = new Set<string>();
  for (const rec of recommendations) {
    const card = catalogById.get(rec.step.type);
    if (!card || isAcrossColumns(card)) continue;
    if (rec.step.columns.length > 0 && !rec.step.columns.includes(row.name)) continue;
    if (!fitsRow(row, card, rec.step.params, catalogById, ctx)) continue;
    const group = opGroup(card);
    const slot = EXCLUSIVE.has(group) ? group : card.id;
    const handled = row.ops.some((o) => {
      const c = catalogById.get(o.step.type);
      return c && (EXCLUSIVE.has(group) ? opGroup(c) === group : c.id === card.id);
    });
    if (handled || seen.has(slot)) continue;
    if (group === 'remove') return [rec];
    seen.add(slot);
    out.push(rec);
  }
  return out;
}

/** Apply every per-column recommendation; returns the columns that changed. */
export function applyRecommendations(
  steps: PipelineSpecStep[],
  recommendations: StepRecommendation[],
  profileColumns: DatasetColumn[],
  opts: Omit<ApplyContext, 'preferredId'>,
): { steps: PipelineSpecStep[]; columns: string[] } {
  let next = steps;
  const changed: string[] = [];
  for (const rec of recommendations) {
    const columns = boardRows(profileColumns, next, opts.catalogById, opts.ctx)
      .filter((r) => columnSuggestions(r, recommendations, opts.catalogById, opts.ctx).includes(rec))
      .map((r) => r.name);
    if (columns.length === 0) continue;
    next = applyOperation(next, columns, rec.step, { ...opts, preferredId: rec.step.id }).steps;
    for (const c of columns) if (!changed.includes(c)) changed.push(c);
  }
  return { steps: next, columns: changed };
}

// ─── Preview ─────────────────────────────────────────────────────────

/** The steps to send so the preview shows one column of one step. */
export function stepsForColumnPreview(
  steps: PipelineSpecStep[],
  stepId: string,
  name: string,
  params: Params,
): PipelineSpecStep[] {
  return steps.map((s) => (s.id === stepId ? { ...s, columns: [name], params, enabled: true } : s));
}

/** Key of the new columns a step makes of one column. */
export function newColumnsKey(stepId: string, name: string): string {
  return `${stepId}:${name}`;
}
