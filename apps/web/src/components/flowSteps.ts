/**
 * Project workflow steps and `deriveFlow` (pure): every step's state comes from
 * counts the caller read from the API. The first step that is not done is the
 * "next" step. Rendered by `FlowStepper.tsx`.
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

// ---------------------------------------------------------------------------
// Project flow bar: which step a route belongs to, and where each step leads.
// ---------------------------------------------------------------------------

/** What `currentFlowStep` needs to know about the page. */
export interface FlowRouteInfo {
  /** Registry route id (`project.run`, `workspace.deployments`, ...). */
  routeId: string;
  /** Current `?tab=` value, if any. */
  tab?: string | null;
  /** Status of the run the page shows, once loaded. */
  runStatus?: string | null;
}

/**
 * The step a route belongs to ("you are here"), or `null` for pages that are
 * part of the project but not of the flow (overview, notebooks, analyses).
 * The `compare` step is shown as "Results".
 */
export function currentFlowStep(info: FlowRouteInfo): FlowStepKey | null {
  switch (info.routeId) {
    case 'workspace.data':
    case 'workspace.dataset':
    case 'workspace.datasetProfile':
      return 'data';
    case 'project.pipelines':
    case 'project.pipeline':
      return 'pipeline';
    case 'project.quickTrain':
    case 'project.runs':
    case 'project.experiment':
      return 'train';
    case 'project.run': {
      const tab = info.tab ?? null;
      if (tab === 'log') return 'train';
      if (tab === 'leaderboard' || tab === 'compare' || tab === 'forecast') return 'compare';
      const s = info.runStatus;
      if (!s) return null;
      return s === 'succeeded' ? 'compare' : 'train';
    }
    case 'project.runModelCard':
    case 'project.trial':
    case 'workspace.models':
    case 'workspace.model':
      return 'compare';
    case 'workspace.deployments':
      return info.tab === 'health' ? 'monitor' : 'deploy';
    case 'workspace.deployment':
      return 'monitor';
    default:
      return null;
  }
}

/** Project facts the hrefs are built from (all optional: missing means "none yet"). */
export interface FlowTargets {
  wsId: string;
  projectId: string;
  /** Pipeline being worked on: the one in the URL / of the run on screen, else the newest. */
  pipelineId?: string | null;
  /** Run to follow while training (queued or running). */
  inFlightRunId?: string | null;
  /** Newest succeeded run (one with a best model first). */
  resultRunId?: string | null;
  /** Newest run, whatever its status: its pages explain a failure or a run in progress. */
  newestRunId?: string | null;
  /** Newest live deployment of the project. */
  deploymentId?: string | null;
}

/**
 * Every step leads somewhere real: the newest thing there is. With nothing
 * there yet it leads to the list screen, whose empty state says what to do.
 * What the person was last on wins over this (`nav/flowMemory.ts`).
 */
export function flowHrefs(t: FlowTargets): Record<FlowStepKey, string> {
  const base = `/workspaces/${t.wsId}/projects/${t.projectId}`;
  const q = `?project=${encodeURIComponent(t.projectId)}`;
  const trainRun = t.inFlightRunId ?? t.newestRunId;
  const resultRun = t.resultRunId ?? t.newestRunId;
  return {
    data: `/workspaces/${t.wsId}/datasets${q}`,
    pipeline: t.pipelineId ? `${base}/pipeline-studio/${t.pipelineId}` : `${base}/pipeline-studio`,
    train: trainRun ? `/runs/${trainRun}?tab=log` : `${base}/runs`,
    compare: resultRun ? `/runs/${resultRun}?tab=leaderboard` : `${base}/runs`,
    deploy: `/workspaces/${t.wsId}/deployments${q}`,
    monitor: t.deploymentId
      ? `/deployments/${t.deploymentId}`
      : `/workspaces/${t.wsId}/deployments${q}&tab=health`,
  };
}
