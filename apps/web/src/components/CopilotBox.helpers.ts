/** Pure helpers of the copilot box (kept apart so the component file only exports a component). */
import type { CopilotResponse } from '@/api/copilot';
import { newStepId } from '@/components/PipelineStudio.helpers';
import type { ModelSelection, PipelineSpecStep, TaskType } from '@/api/types';

export const GOAL_MAX = 600;

/** What the dialog keeps from an applied proposal. */
export interface AppliedProposal {
  consultationId: string | null;
  name: string;
  task: TaskType;
  target: string;
  steps: PipelineSpecStep[];
  modelSelection: ModelSelection;
}

/** The step list to create: one drop step for the kept-out columns, then the proposed steps. */
export function buildSteps(
  proposal: CopilotResponse['proposal'],
  dropped: string[],
): PipelineSpecStep[] {
  const gone = new Set(dropped);
  const rest = proposal.steps
    .map((s) => ({ ...s, columns: s.columns.filter((c) => !gone.has(c)) }))
    .filter((s) => s.columns.length > 0);
  const drop = dropped.length
    ? [{ id: newStepId(), type: 'drop_columns', columns: dropped, params: {}, enabled: true }]
    : [];
  return [...drop, ...rest] as unknown as PipelineSpecStep[];
}
