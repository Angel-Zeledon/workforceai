/**
 * Pure rules behind the step wizard. They mirror what the server rejects
 * (`simulate_schema`, `split_time_series_steps`, the date-column check) so
 * the wizard can rule a choice out *before* the user makes it, with a
 * reason, instead of after a failed Validate / Execute.
 */

import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, StepCard, StepParameterCard } from '@/api/types';
import { seedParamsFromCatalog } from './PipelineStudio.helpers';
import {
  acceptedKinds,
  acceptedKindsAnyParams,
  incompatibleSelection,
  isKindCompatible,
} from './stepCompatibility';

/** Why a dataset column cannot be picked for the step being edited. */
export type ColumnBlock =
  | { reason: 'target' }
  | { reason: 'dateIndex' }
  | { reason: 'consumed'; byStepId: string; byStepType: string }
  /** The chosen transformation cannot run on this column's kind. */
  | { reason: 'dtype'; stepType: string; kind: string; allowed: string[] };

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

/**
 * Blocks the columns the chosen transformation (with its current settings)
 * cannot run on. Same rule as `stepBlockFor`, seen from the column side.
 */
export function withDtypeBlocks(
  columns: WizardColumn[],
  card: StepCard | undefined,
  params: Record<string, unknown>,
): WizardColumn[] {
  if (!card) return columns;
  const accepted = acceptedKinds(card, params);
  if (accepted === null) return columns;
  return columns.map((c) =>
    c.block || !c.kind || isKindCompatible(card, c.kind, params)
      ? c
      : { ...c, block: { reason: 'dtype', stepType: card.id, kind: c.kind, allowed: [...accepted] } },
  );
}

/** `selected` without the columns `card` cannot run on under `params`. */
export function pruneIncompatible(
  card: StepCard | undefined,
  selected: string[],
  columns: WizardColumn[],
  params: Record<string, unknown>,
): string[] {
  if (!card) return selected;
  const known = columns.flatMap((c) => (c.kind ? [{ name: c.name, kind: c.kind }] : []));
  const drop = new Set(incompatibleSelection(card, selected, known, params));
  return drop.size === 0 ? selected : selected.filter((n) => !drop.has(n));
}

/**
 * Params for a freshly chosen transformation: its defaults, except that an
 * imputation whose default strategy cannot take the selected kinds starts on
 * the strategy that can (instead of blocking or dropping the selection).
 */
export function fitParamsToKinds(
  card: StepCard,
  params: Record<string, unknown>,
  kinds: Set<string>,
): Record<string, unknown> {
  if (card.id !== 'imputation') return params;
  const fits = [...kinds].every((k) => isKindCompatible(card, k, params));
  if (fits) return params;
  const wide = { ...params, strategy: 'most_frequent' };
  return [...kinds].every((k) => isKindCompatible(card, k, wide)) ? wide : params;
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
  /** The step's chosen settings; omit when not chosen yet (any setting counts). */
  params?: Record<string, unknown>,
): StepBlock | null {
  if (card.available === false) return { reason: 'unavailable' };
  if (ctx.isForecast) {
    const scopes = card.time_series_scopes ?? [];
    if (onTarget && !scopes.includes('target')) return { reason: 'notForTarget' };
    if (!onTarget && !scopes.includes('exogenous')) return { reason: 'notForTimeSeries' };
  }
  // One rule for both directions: the shared helper the column picker uses.
  const accepted = params ? acceptedKinds(card, params) : acceptedKindsAnyParams(card);
  if (accepted === null) return null;
  const offending = [...kinds].filter((k) => !accepted.has(k as never));
  return offending.length > 0 ? { reason: 'dtype', allowed: [...accepted], offending } : null;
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

/**
 * Params as they are stored: a fill value typed for number columns is a
 * number, and an emptied "new name" means the column keeps its name.
 */
export function normalizeParams(
  card: Pick<StepCard, 'id'> | undefined,
  params: Record<string, unknown>,
  kinds: readonly string[],
): Record<string, unknown> {
  if (card?.id === 'imputation') {
    const v = params.fill_value;
    const numeric = kinds.length > 0 && kinds.every((k) => k === 'numeric');
    if (numeric && typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))) {
      return { ...params, fill_value: Number(v) };
    }
    return params;
  }
  if (card?.id === 'rename_columns') {
    const mapping = (params.mapping ?? {}) as Record<string, unknown>;
    return {
      ...params,
      mapping: Object.fromEntries(
        Object.entries(mapping).map(([from, to]) => [
          from,
          typeof to === 'string' && to.trim() ? to.trim() : from,
        ]),
      ),
    };
  }
  return params;
}
