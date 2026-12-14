/**
 * Pure helpers for the LLM pipeline assistant: read the server-validated
 * suggestion out of a consultation and diff it against the editor state.
 *
 * The server already dropped unknown steps / columns / params / algorithms
 * (and flagged each drop), so these helpers only guard the shape.
 */

import type {
  LLMConsultationRead,
  ModelSelection,
  ModelSelectionEntry,
  PipelineSpecStep,
} from '@/api/types';
import { selectionFromEntries } from './AlgorithmsStep.helpers';

export interface PipelineSuggestion {
  steps: PipelineSpecStep[];
  algorithms: ModelSelectionEntry[];
}

export type DiffKind = 'added' | 'removed' | 'kept';

export interface DiffRow<T> {
  kind: DiffKind;
  item: T;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/** The validated `{steps, algorithms}` of a consultation; empty on any shape problem. */
export function readSuggestion(c: LLMConsultationRead | null | undefined): PipelineSuggestion {
  const cfg = c?.response_json?.suggested_config_json;
  if (!isRecord(cfg)) return { steps: [], algorithms: [] };
  const steps: PipelineSpecStep[] = [];
  for (const s of Array.isArray(cfg.steps) ? cfg.steps : []) {
    if (!isRecord(s) || typeof s.type !== 'string' || typeof s.id !== 'string') continue;
    steps.push({
      id: s.id,
      type: s.type,
      columns: Array.isArray(s.columns) ? s.columns.filter((x): x is string => typeof x === 'string') : [],
      params: isRecord(s.params) ? s.params : {},
      enabled: s.enabled !== false,
    });
  }
  const algorithms: ModelSelectionEntry[] = [];
  for (const a of Array.isArray(cfg.algorithms) ? cfg.algorithms : []) {
    if (!isRecord(a) || typeof a.id !== 'string') continue;
    const params = isRecord(a.params) ? a.params : {};
    algorithms.push({
      id: a.id,
      mode: a.mode === 'manual' ? 'manual' : 'auto',
      params,
      ...(isRecord(a.tuning) ? { tuning: a.tuning as unknown as ModelSelectionEntry['tuning'] } : {}),
    });
  }
  return { steps, algorithms };
}

/** Steps are equal when kind, column scope and params match; ids are per-call. */
export function stepKey(s: Pick<PipelineSpecStep, 'type' | 'columns' | 'params'>): string {
  const params = Object.keys(s.params)
    .sort()
    .map((k) => [k, s.params[k]]);
  return JSON.stringify([s.type, [...s.columns].sort(), params]);
}

/** Suggested order first (kept / added), then the current steps it would remove. */
export function diffSteps(
  current: PipelineSpecStep[],
  suggested: PipelineSpecStep[],
): DiffRow<PipelineSpecStep>[] {
  const currentKeys = new Set(current.map(stepKey));
  const suggestedKeys = new Set(suggested.map(stepKey));
  return [
    ...suggested.map((s) => ({
      kind: (currentKeys.has(stepKey(s)) ? 'kept' : 'added') as DiffKind,
      item: s,
    })),
    ...current
      .filter((s) => !suggestedKeys.has(stepKey(s)))
      .map((s) => ({ kind: 'removed' as DiffKind, item: s })),
  ];
}

/** Algorithm ids the current selection would train, in order. */
export function currentAlgorithmIds(sel: ModelSelection): string[] {
  if (sel.models && sel.models.length > 0) return sel.models.map((m) => m.id);
  if (sel.mode === 'compare') return [...(sel.include ?? [])];
  return sel.model_id ? [sel.model_id] : [];
}

export function diffAlgorithms(currentIds: string[], suggested: ModelSelectionEntry[]): DiffRow<string>[] {
  const suggestedIds = suggested.map((a) => a.id);
  return [
    ...suggestedIds.map((id) => ({
      kind: (currentIds.includes(id) ? 'kept' : 'added') as DiffKind,
      item: id,
    })),
    ...currentIds
      .filter((id) => !suggestedIds.includes(id))
      .map((id) => ({ kind: 'removed' as DiffKind, item: id })),
  ];
}

/**
 * The editor state after accepting. Steps are replaced by the suggestion,
 * reusing the id of an identical current step so its block keeps its
 * identity. The model selection is replaced only when the suggestion names
 * at least one algorithm.
 */
export function applySuggestion(
  currentSteps: PipelineSpecStep[],
  currentSelection: ModelSelection,
  suggestion: PipelineSuggestion,
): { steps: PipelineSpecStep[]; modelSelection: ModelSelection } {
  const byKey = new Map(currentSteps.map((s) => [stepKey(s), s]));
  const steps = suggestion.steps.map((s) => {
    const same = byKey.get(stepKey(s));
    if (same) byKey.delete(stepKey(s));
    return same ? { ...s, id: same.id } : s;
  });
  const modelSelection =
    suggestion.algorithms.length > 0
      ? selectionFromEntries(currentSelection, suggestion.algorithms)
      : currentSelection;
  return { steps, modelSelection };
}
