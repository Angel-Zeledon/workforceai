/**
 * Pure rules behind the step wizard. They mirror what the server rejects
 * (`simulate_schema`, `split_time_series_steps`, the date-column check) so
 * the wizard can rule a choice out *before* the user makes it, with a
 * reason, instead of after a failed Validate / Execute.
 */

import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, StepCard, StepParameterCard } from '@/api/types';
import { seedParamsFromCatalog } from './PipelineStudio.helpers';

/** Why a dataset column cannot be picked for the step being edited. */
export type ColumnBlock =
  | { reason: 'target' }
  | { reason: 'dateIndex' }
  | { reason: 'consumed'; byStepId: string; byStepType: string };

export interface WizardColumn {
  name: string;
  /** Profile kind, or null for a column an earlier step created. */
  kind: DatasetColumn['kind'] | null;
  missingPct: number | null;
  unique: number | null;
  sample: Array<string | number | boolean | null>;
  block: ColumnBlock | null;
  /** True when the column is the forecast target (time series only). */
  isTarget: boolean;
}

export interface WizardContext {
  isForecast: boolean;
  target: string | null;
  /** Time series: the column that becomes the series' index. */
  dateColumn: string | null;
}

/**
 * Columns offered to the step at `index` (`steps.length` for a new step),
 * after the earlier enabled steps have run: dropped and consumed columns are
 * kept in the list but blocked with the step responsible, renamed ones carry
 * their new name. The target (tabular) and the date index (time series) are
 * blocked too, exactly as the server would refuse them.
 */
export function columnsForStep(
  profileColumns: DatasetColumn[],
  steps: PipelineSpecStep[],
  index: number,
  catalogById: Map<string, StepCard>,
  ctx: WizardContext,
): WizardColumn[] {
  const cols: WizardColumn[] = profileColumns.map((c) => ({
    name: c.name,
    kind: c.kind,
    missingPct: c.missing_pct,
    unique: c.unique,
    sample: c.sample_values ?? [],
    block:
      !ctx.isForecast && ctx.target !== null && c.name === ctx.target
        ? { reason: 'target' }
        : ctx.isForecast && ctx.dateColumn !== null && c.name === ctx.dateColumn
          ? { reason: 'dateIndex' }
          : null,
    isTarget: ctx.isForecast && c.name === ctx.target,
  }));
  for (const step of steps.slice(0, Math.max(0, index))) {
    if (!step.enabled) continue;
    const card = catalogById.get(step.type);
    if (!card?.changes_columns) continue;
    if (step.type === 'rename_columns') {
      const mapping = (step.params.mapping ?? {}) as Record<string, unknown>;
      for (const col of cols) {
        const to = mapping[col.name];
        if (!col.block && step.columns.includes(col.name) && typeof to === 'string' && to) {
          col.name = to;
        }
      }
      continue;
    }
    // drop_columns and every opaque step consume their input columns.
    for (const col of cols) {
      if (!col.block && step.columns.includes(col.name)) {
        col.block = { reason: 'consumed', byStepId: step.id, byStepType: step.type };
      }
    }
  }
  return cols;
}

/** Kinds of the selected columns (unknown kinds are skipped, as the server does). */
export function selectedKinds(columns: WizardColumn[], selected: string[]): Set<string> {
  const kinds = new Set<string>();
  for (const c of columns) {
    if (selected.includes(c.name) && c.kind) kinds.add(c.kind);
  }
  return kinds;
}

export type ColumnSelectionIssue = 'none' | 'targetMixed' | null;

/** Problem with the column selection itself, or null when it can go on. */
export function columnSelectionIssue(
  columns: WizardColumn[],
  selected: string[],
): ColumnSelectionIssue {
  if (selected.length === 0) return 'none';
  const hasTarget = columns.some((c) => c.isTarget && selected.includes(c.name));
  if (hasTarget && selected.length > 1) return 'targetMixed';
  return null;
}

export type StepBlock =
  | { reason: 'unavailable' }
  | { reason: 'dtype'; allowed: string[]; offending: string[] }
  | { reason: 'notForTimeSeries' }
  | { reason: 'notForTarget' };

/** Why `card` cannot run on the selection, or null when it can. */
export function stepBlockFor(
  card: StepCard,
  kinds: Set<string>,
  ctx: WizardContext,
  onTarget: boolean,
): StepBlock | null {
  if (card.available === false) return { reason: 'unavailable' };
  if (ctx.isForecast) {
    const scopes = card.time_series_scopes ?? [];
    if (onTarget && !scopes.includes('target')) return { reason: 'notForTarget' };
    if (!onTarget && !scopes.includes('exogenous')) return { reason: 'notForTimeSeries' };
  }
  const allowed = card.applicable_dtypes ?? ['any'];
  if (allowed.length === 0 || allowed.includes('any')) return null;
  const offending = [...kinds].filter((k) => !allowed.includes(k as never));
  return offending.length > 0 ? { reason: 'dtype', allowed: [...allowed], offending } : null;
}

export interface ParamError {
  key: 'required' | 'notNumber' | 'notInteger' | 'min' | 'max' | 'choice';
  values?: Record<string, string | number>;
}

function isEmpty(v: unknown): boolean {
  return v === null || v === undefined || v === '' || (Array.isArray(v) && v.length === 0);
}

/** Client-side checks the param schema states outright (required, range, choices). */
export function paramErrors(
  card: StepCard | undefined,
  params: Record<string, unknown>,
): Record<string, ParamError> {
  const errors: Record<string, ParamError> = {};
  for (const p of card?.param_schema ?? []) {
    // A cleared field stays cleared: it does not fall back to the default.
    const v = p.name in params ? params[p.name] : p.default;
    if (isEmpty(v)) {
      if (p.required) errors[p.name] = { key: 'required' };
      continue;
    }
    if (p.kind === 'int' || p.kind === 'float') {
      const n = typeof v === 'number' ? v : Number(v);
      if (!Number.isFinite(n)) {
        errors[p.name] = { key: 'notNumber' };
        continue;
      }
      if (p.kind === 'int' && !Number.isInteger(n)) {
        errors[p.name] = { key: 'notInteger' };
        continue;
      }
      if (p.minimum !== null && n < p.minimum) {
        errors[p.name] = { key: 'min', values: { min: p.minimum } };
        continue;
      }
      if (p.maximum !== null && n > p.maximum) {
        errors[p.name] = { key: 'max', values: { max: p.maximum } };
        continue;
      }
    }
    if (p.kind === 'enum' && p.choices && !p.choices.includes(String(v))) {
      errors[p.name] = { key: 'choice' };
    }
  }
  return errors;
}

/** Seed params from the card's defaults. */
export const defaultParams = seedParamsFromCatalog;

/** Human-readable default of a param, or null when it has none. */
export function formatDefault(p: StepParameterCard): string | null {
  if (p.default === null || p.default === undefined || p.default === '') return null;
  if (typeof p.default === 'object') return JSON.stringify(p.default);
  return String(p.default);
}

/** The step list the server should see: `draft` added at the end or in place of `editingId`. */
export function stepsWithDraft(
  steps: PipelineSpecStep[],
  draft: PipelineSpecStep,
  editingId: string | null,
): PipelineSpecStep[] {
  if (editingId && steps.some((s) => s.id === editingId)) {
    return steps.map((s) => (s.id === editingId ? draft : s));
  }
  return [...steps, draft];
}
