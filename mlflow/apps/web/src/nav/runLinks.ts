/**
 * Where links to a run, one of its models or a new deployment lead. On the
 * history pages they are those things' own pages; inside a pipeline they stay
 * in the pipeline (its Train, Results and Deploy steps). Components that show
 * runs use this instead of writing the URL.
 */
import { createContext, useContext } from 'react';

export interface RunLinks {
  /** True inside a pipeline: nothing leads away from it. */
  embedded: boolean;
  results: (runId: string) => string;
  training: (runId: string) => string;
  compare: (runId: string, a: string, b: string) => string;
  model: (runId: string, trialId: string) => string;
  /** Where a deployment just made is shown. */
  deployment: (deploymentId: string) => string;
  /** The dataset, inside a pipeline; `null`: its own page. */
  dataset: string | null;
}

export const PAGE_RUN_LINKS: RunLinks = {
  embedded: false,
  results: (runId) => `/runs/${runId}?tab=leaderboard`,
  training: (runId) => `/runs/${runId}?tab=log`,
  compare: (runId, a, b) => `/runs/${runId}?tab=compare&a=${a}&b=${b}`,
  model: (runId, trialId) => `/runs/${runId}/trials/${trialId}`,
  deployment: (id) => `/deployments/${id}`,
  dataset: null,
};

export const RunLinksContext = createContext<RunLinks>(PAGE_RUN_LINKS);

export function useRunLinks(): RunLinks {
  return useContext(RunLinksContext);
}

/** Params that describe one run's results; another run starts clean. */
const RUN_VIEW = ['model', 'mtab', 'tab', 'sort', 'pick', 'page', 'a', 'b', 'view', 'kind'] as const;

/** Links that stay in the pipeline whose page has these params. */
export function pipelineRunLinks(params: URLSearchParams): RunLinks {
  const to = (runId: string, set: Record<string, string>): string => {
    const next = new URLSearchParams(params);
    next.delete('op');
    next.delete('stage');
    const shown = next.get('run');
    if (shown && shown !== runId) for (const p of RUN_VIEW) next.delete(p);
    next.delete('model');
    next.delete('mtab');
    next.set('run', runId);
    for (const [k, v] of Object.entries(set)) next.set(k, v);
    return `?${next.toString()}`;
  };
  const dataParams = new URLSearchParams(params);
  dataParams.set('step', 'data');
  return {
    embedded: true,
    dataset: `?${dataParams.toString()}`,
    results: (runId) => to(runId, { step: 'results', tab: 'leaderboard' }),
    training: (runId) => to(runId, { step: 'train' }),
    compare: (runId, a, b) => to(runId, { step: 'results', tab: 'compare', a, b }),
    model: (runId, trialId) => to(runId, { step: 'results', model: trialId }),
    deployment: (id) => {
      const next = new URLSearchParams(params);
      next.set('step', 'deploy');
      next.set('deployment', id);
      return `?${next.toString()}`;
    },
  };
}

/** A run inside its pipeline, from a history page; `null` when it has no pipeline. */
export function openInPipelineHref(
  run: {
    id?: string;
    workspace_id?: string | null;
    project_id?: string | null;
    pipeline_spec_id?: string | null;
  },
  step: 'results' | 'train' | 'deploy' = 'results',
): string | null {
  if (!run.workspace_id || !run.project_id || !run.pipeline_spec_id) return null;
  const query = `?step=${step}${run.id ? `&run=${run.id}` : ''}`;
  return `/workspaces/${run.workspace_id}/projects/${run.project_id}/pipeline-studio/${run.pipeline_spec_id}${query}`;
}
