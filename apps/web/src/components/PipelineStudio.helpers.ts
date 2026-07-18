/**
 * Pure helpers over `PipelineSpecStep[]` — kept dependency-free (no React,
 * no API calls) so `PipelineStudioCanvas` stays a thin presentational
 * layer and these operations are trivial to unit test in isolation.
 */

import type { PipelineSpecStep, StepCard } from '@/api/types';

/** `dataTransfer` MIME key used to drag a catalog step card onto the
 *  canvas. Shared between `StepCatalogPanel` (drag source) and
 *  `PipelineStudioCanvas` (drop target) so they don't need to import
 *  each other. */
export const STEP_DND_MIME = 'application/x-pipeline-step';

/** Client-generated id for a new step instance. Distinct from `type`
 *  (the catalog step id this instance is of) — a pipeline may contain
 *  the same step type more than once. */
function newStepId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return crypto.randomUUID();
  }
  // Fallback for test environments without `crypto.randomUUID`.
  return `step-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

/** Seed a new step's `params` from its catalog card's defaults, so the
 *  config form opens pre-filled instead of blank. */
export function seedParamsFromCatalog(card: StepCard): Record<string, unknown> {
  const params: Record<string, unknown> = {};
  for (const p of card.param_schema) {
    if (p.default !== null && p.default !== undefined) {
      params[p.name] = p.default;
    }
  }
  return params;
}

/** Append a new step instance of `card`'s type to the end of `steps`
 *  (or at `atIndex` when given — used when dropping onto a specific
 *  position in the canvas). Returns the new array *and* the new step's
 *  id so the caller can select it immediately. */
export function addStep(
  steps: PipelineSpecStep[],
  card: StepCard,
  atIndex?: number,
): { steps: PipelineSpecStep[]; newStepId: string } {
  const id = newStepId();
  const step: PipelineSpecStep = {
    id,
    type: card.id,
    columns: [],
    params: seedParamsFromCatalog(card),
    enabled: true,
  };
  const next = [...steps];
  const insertAt = atIndex == null ? next.length : Math.max(0, Math.min(atIndex, next.length));
  next.splice(insertAt, 0, step);
  return { steps: next, newStepId: id };
}

export function removeStep(steps: PipelineSpecStep[], stepId: string): PipelineSpecStep[] {
  return steps.filter((s) => s.id !== stepId);
}

/** Clone a step (new id, same type/columns/params/enabled) and insert it
 *  directly after the original. */
export function duplicateStep(
  steps: PipelineSpecStep[],
  stepId: string,
): { steps: PipelineSpecStep[]; newStepId: string | null } {
  const idx = steps.findIndex((s) => s.id === stepId);
  if (idx === -1) return { steps, newStepId: null };
  const original = steps[idx];
  const id = newStepId();
  const clone: PipelineSpecStep = {
    ...original,
    id,
    columns: [...original.columns],
    params: { ...original.params },
  };
  const next = [...steps];
  next.splice(idx + 1, 0, clone);
  return { steps: next, newStepId: id };
}

export function toggleEnabled(steps: PipelineSpecStep[], stepId: string): PipelineSpecStep[] {
  return steps.map((s) => (s.id === stepId ? { ...s, enabled: !s.enabled } : s));
}

/** Move the step at `fromIndex` to `toIndex` (both against the *current*
 *  array order). No-op if either index is out of range or they're equal. */
export function moveStep(
  steps: PipelineSpecStep[],
  fromIndex: number,
  toIndex: number,
): PipelineSpecStep[] {
  if (
    fromIndex === toIndex ||
    fromIndex < 0 ||
    toIndex < 0 ||
    fromIndex >= steps.length ||
    toIndex >= steps.length
  ) {
    return steps;
  }
  const next = [...steps];
  const [moved] = next.splice(fromIndex, 1);
  next.splice(toIndex, 0, moved);
  return next;
}

export function updateStepParams(
  steps: PipelineSpecStep[],
  stepId: string,
  params: Record<string, unknown>,
): PipelineSpecStep[] {
  return steps.map((s) => (s.id === stepId ? { ...s, params } : s));
}

export function updateStepColumns(
  steps: PipelineSpecStep[],
  stepId: string,
  columns: string[],
): PipelineSpecStep[] {
  return steps.map((s) => (s.id === stepId ? { ...s, columns } : s));
}
