/**
 * Data of the project flow bar: one request per fact, all fired in parallel
 * (no waterfall), sharing query keys with the pages that already load them,
 * so the bar usually renders from cache. No polling: the project-runs key is
 * a child of `['project-runs', projectId]`, which training invalidates.
 *
 * Each step leads back to what the person was last on (`nav/flowMemory.ts`),
 * checked against these lists; a remembered run outside the newest ones is
 * asked for by id, so old, failed and other pipelines' runs are found too.
 */
import { useMemo } from 'react';
import { useQueries, useQuery } from '@tanstack/react-query';
import { dataSourcesApi, deploymentsApi, pipelineSpecsApi, runsApi } from '@/api/endpoints';
import { deriveFlow, type FlowStepInfo, type FlowStepKey } from '@/components/flowSteps';
import { resolveFlowHrefs, useFlowMemory, type FlowHere } from '@/nav/flowMemory';
import { useAuthStore } from '@/state/auth';

/** Newest runs are enough for "latest" and for matching deployments. */
const RUN_WINDOW = 50;
const STALE = 30_000;

export interface FlowBarModel {
  steps: FlowStepInfo[];
  hrefs: Record<FlowStepKey, string>;
}

/** The API said the thing is not there (or not for this person). */
export function isMissing(error: unknown): boolean {
  const status = (error as { response?: { status?: number } } | null)?.response?.status;
  return status === 404 || status === 403 || status === 410;
}

export function useFlowBar(
  wsId: string,
  projectId: string,
  /** Pipeline on screen (URL or the shown run); wins over "newest". */
  activePipelineId?: string | null,
  /** What is on screen: the step, and the run when it is a run's page. */
  here: FlowHere = { step: null },
): FlowBarModel {
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const memory = useFlowMemory(userId, projectId);
  const specs = useQuery({
    queryKey: ['pipeline-specs', projectId],
    queryFn: () => pipelineSpecsApi.listForProject(projectId),
    enabled: !!projectId,
    staleTime: STALE,
  });
  const dataSources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
    staleTime: STALE,
  });
  const deployments = useQuery({
    queryKey: ['deployments', 'by-workspace', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId,
    staleTime: STALE,
  });
  const runs = useQuery({
    queryKey: ['project-runs', projectId, 'flow-bar'],
    queryFn: () => runsApi.listForProject(projectId, { limit: RUN_WINDOW }),
    enabled: !!projectId,
    staleTime: STALE,
  });

  // Remembered runs the newest ones do not include: do they still open?
  const asked = [...new Set([memory.run?.id, memory.resultsRun?.id])].filter(
    (id): id is string =>
      !!id && id !== here.runId && !!runs.data && !runs.data.items.some((r) => r.id === id),
  );
  const checks = useQueries({
    queries: asked.map((id) => ({
      queryKey: ['runs', id],
      queryFn: () => runsApi.get(id),
      staleTime: STALE,
      retry: (n: number, e: unknown) => !isMissing(e) && n < 2,
    })),
  });
  const gone = asked.filter((_, i) => isMissing(checks[i]?.error)).join(' ');

  const { step, runId, runExperimentId, runSpecId } = here;
  return useMemo(() => {
    const items = [...(runs.data?.items ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at));
    const succeeded = items.filter((r) => r.status === 'succeeded');
    const compared = succeeded.filter((r) => r.best_model_id);
    const missing = new Set(gone.split(' '));
    const runIds = new Set(items.map((r) => r.id));
    const live = (deployments.data ?? []).filter(
      (d) => d.run_id !== null && runIds.has(d.run_id) && d.status !== 'archived',
    );
    const newestSpec = [...(specs.data ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
    const flow = deriveFlow({
      datasets: dataSources.data?.length ?? 0,
      pipelines: specs.data?.length ?? 0,
      runs: runs.data?.total ?? 0,
      comparedRuns: compared.length,
      deployments: live.length,
      servingDeployments: live.filter((d) => d.inference_count > 0).length,
    });
    return {
      steps: flow.steps,
      hrefs: resolveFlowHrefs(
        memory,
        {
          wsId,
          projectId,
          pipelineId: activePipelineId ?? newestSpec?.id,
          inFlightRunId: items.find((r) => r.status === 'running' || r.status === 'queued')?.id,
          resultRunId: (compared[0] ?? succeeded[0])?.id,
          newestRunId: items[0]?.id,
          deploymentId: [...live].sort((a, b) => b.created_at.localeCompare(a.created_at))[0]?.id,
        },
        {
          families: specs.data && new Set(specs.data.map((s) => s.family_id)),
          datasets: dataSources.data && new Set(dataSources.data.map((d) => d.id)),
          deployments: deployments.data && new Set(deployments.data.map((d) => d.id)),
          runExists: (id) => !missing.has(id),
        },
        { step, runId, runExperimentId, runSpecId },
      ),
    };
  }, [
    runs.data,
    deployments.data,
    specs.data,
    dataSources.data,
    wsId,
    projectId,
    activePipelineId,
    memory,
    gone,
    step,
    runId,
    runExperimentId,
    runSpecId,
  ]);
}
