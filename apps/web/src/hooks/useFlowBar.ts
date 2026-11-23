/**
 * Data of the project flow bar: one request per fact, all fired in parallel
 * (no waterfall), sharing query keys with the pages that already load them,
 * so the bar usually renders from cache. No polling: the project-runs key is
 * a child of `['project-runs', projectId]`, which training invalidates.
 */
import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { dataSourcesApi, deploymentsApi, pipelineSpecsApi, runsApi } from '@/api/endpoints';
import { deriveFlow, flowHrefs, type FlowStepInfo, type FlowStepKey } from '@/components/flowSteps';

/** Newest runs are enough for "latest" and for matching deployments. */
const RUN_WINDOW = 50;
const STALE = 30_000;

export interface FlowBarModel {
  steps: FlowStepInfo[];
  hrefs: Record<FlowStepKey, string>;
}

export function useFlowBar(
  wsId: string,
  projectId: string,
  /** Pipeline on screen (URL or the shown run); wins over "newest". */
  activePipelineId?: string | null,
): FlowBarModel {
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

  return useMemo(() => {
    const items = [...(runs.data?.items ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at));
    const compared = items.filter((r) => r.status === 'succeeded' && r.best_model_id);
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
      hrefs: flowHrefs({
        wsId,
        projectId,
        pipelineId: activePipelineId ?? newestSpec?.id,
        inFlightRunId: items.find((r) => r.status === 'running' || r.status === 'queued')?.id,
        resultRunId: compared[0]?.id,
        deploymentId: [...live].sort((a, b) => b.created_at.localeCompare(a.created_at))[0]?.id,
      }),
    };
  }, [runs.data, deployments.data, specs.data, dataSources.data, wsId, projectId, activePipelineId]);
}
