/**
 * Project workflow steps and `deriveFlow` (pure): every step's state comes from
 * counts the caller read from the API. The first step that is not done is the
 * "next" step, which the project overview offers.
 */

export type FlowStepKey = 'data' | 'pipeline' | 'train' | 'compare' | 'deploy' | 'monitor';
export type FlowStepState = 'done' | 'next' | 'todo';

export const FLOW_STEPS: readonly FlowStepKey[] = [
  'data',
  'pipeline',
  'train',
  'compare',
  'deploy',
  'monitor',
];

/** Real counts for one project. */
export interface FlowCounts {
  /** Data sources in the workspace (they are workspace-scoped). */
  datasets: number;
  /** Pipeline specs in the project. */
  pipelines: number;
  /** Runs started in the project (any status). */
  runs: number;
  /** Succeeded runs whose leaderboard has at least one model. */
  comparedRuns: number;
  /** Deployments serving a model trained by one of the project's runs. */
  deployments: number;
  /** Of those, deployments that have answered at least one prediction. */
  servingDeployments: number;
}

export interface FlowStepInfo {
  key: FlowStepKey;
  state: FlowStepState;
}

export function deriveFlow(c: FlowCounts): { steps: FlowStepInfo[]; next: FlowStepKey | null } {
  const done: Record<FlowStepKey, boolean> = {
    data: c.datasets > 0,
    pipeline: c.pipelines > 0,
    train: c.runs > 0,
    compare: c.comparedRuns > 0,
    deploy: c.deployments > 0,
    monitor: c.servingDeployments > 0,
  };
  const next = FLOW_STEPS.find((k) => !done[k]) ?? null;
  return {
    next,
    steps: FLOW_STEPS.map((key) => ({
      key,
      state: done[key] ? 'done' : key === next ? 'next' : 'todo',
    })),
  };
}
