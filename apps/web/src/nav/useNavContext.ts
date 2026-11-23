/**
 * `useNavContext()`: where the user is, derived from the URL and the route
 * registry. Loads the entities a page's trail needs (workspace, project and
 * the run / trial / deployment / model / pipeline / dataset / experiment in
 * the URL) with the same query keys the pages use, so nothing is fetched
 * twice.
 */
import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useLocation } from 'react-router-dom';
import {
  dataSourcesApi,
  deploymentsApi,
  experimentsApi,
  pipelineSpecsApi,
  projectsApi,
  registryApi,
  runsApi,
  trialsApi,
  workspacesApi,
} from '@/api/endpoints';
import type { NavEntities } from '@/nav/routes';
import { matchRoute, resolveNav, type ResolvedNav } from '@/nav/resolve';

export interface NavContextValue extends ResolvedNav {
  entities: NavEntities;
  /** True while an entity the trail needs is still loading. */
  isLoading: boolean;
  /** The thing in the URL is not there (or not visible to this person). */
  missing: boolean;
}

export function useNavContext(): NavContextValue {
  const { pathname, search } = useLocation();
  const match = useMemo(() => matchRoute(pathname), [pathname]);
  const p = match?.params ?? {};

  const trial = useQuery({
    queryKey: ['trials', p.trialId],
    queryFn: () => trialsApi.get(p.trialId!),
    enabled: !!p.trialId,
  });
  const deployment = useQuery({
    queryKey: ['deployments', p.deploymentId],
    queryFn: () => deploymentsApi.get(p.deploymentId!),
    enabled: !!p.deploymentId,
  });
  const runId = p.runId ?? trial.data?.run_id ?? deployment.data?.run_id ?? undefined;
  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId!),
    enabled: !!runId,
  });
  // A deployment without a run still knows its project through its model.
  const modelId = p.modelId ?? (deployment.data && !deployment.data.run_id ? deployment.data.registered_model_id : null);
  const model = useQuery({
    queryKey: ['registered-models', 'detail', modelId],
    queryFn: () => registryApi.get(modelId!),
    enabled: !!modelId,
  });
  const pipeline = useQuery({
    queryKey: ['pipeline-specs', p.specId],
    queryFn: () => pipelineSpecsApi.get(p.specId!),
    enabled: !!p.specId,
  });
  const dataset = useQuery({
    queryKey: ['data-source', p.dataSourceId],
    queryFn: () => dataSourcesApi.get(p.dataSourceId!),
    enabled: !!p.dataSourceId,
  });

  const partial: NavEntities = {
    trial: trial.data,
    deployment: deployment.data,
    run: run.data,
    model: model.data,
    pipeline: pipeline.data,
    dataset: dataset.data,
  };
  const nav = resolveNav(match, search, partial);

  const workspace = useQuery({
    queryKey: ['workspaces', nav.wsId],
    queryFn: () => workspacesApi.get(nav.wsId!),
    enabled: !!nav.wsId,
  });
  const project = useQuery({
    queryKey: ['projects', nav.wsId, nav.projectId],
    queryFn: () => projectsApi.get(nav.wsId!, nav.projectId!),
    enabled: !!nav.wsId && !!nav.projectId,
  });
  const experiment = useQuery({
    queryKey: ['experiments', nav.projectId, p.experimentId],
    queryFn: () => experimentsApi.get(nav.projectId!, p.experimentId!),
    enabled: !!nav.projectId && !!p.experimentId && p.experimentId !== 'new',
  });

  // The thing the URL names (not what it was made from).
  const named = p.trialId ? trial : p.runId ? run : p.deploymentId ? deployment : p.specId ? pipeline : dataset;
  const status = (named.error as { response?: { status?: number } } | null)?.response?.status;
  const missing = (status === 404 || status === 403) && !named.data;

  const all = [trial, deployment, run, model, pipeline, dataset, workspace, project, experiment];
  return {
    ...nav,
    entities: { ...partial, workspace: workspace.data, project: project.data, experiment: experiment.data },
    isLoading: all.some((q) => q.isLoading),
    missing,
  };
}
