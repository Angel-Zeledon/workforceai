/**
 * Names for the ids a schedule points at, so the table shows "churn-v3" or
 * "Churn / baseline" instead of a UUID prefix. Each list loads only when a
 * schedule of that kind exists (or the form needs it).
 */

import { useQuery } from '@tanstack/react-query';
import {
  dataSourcesApi,
  deploymentsApi,
  experimentsApi,
  featureStoreApi,
  projectsApi,
  type ScheduleKind,
} from '@/api/endpoints';

export interface ExperimentOption {
  id: string;
  name: string;
  project_name: string;
  data_source_id: string | null;
}

export function useExperimentOptions(workspaceId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['workspaces', workspaceId, 'experiments-flat'],
    queryFn: async (): Promise<ExperimentOption[]> => {
      const ps = await projectsApi.list(workspaceId);
      const result: ExperimentOption[] = [];
      for (const p of ps) {
        const exps = await experimentsApi.list(p.id);
        for (const e of exps) {
          result.push({
            id: e.id,
            name: e.name,
            project_name: p.name,
            data_source_id: e.data_source_id,
          });
        }
      }
      return result;
    },
    enabled: !!workspaceId && enabled,
  });
}

export function useDeploymentOptions(workspaceId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['workspaces', workspaceId, 'deployments'],
    queryFn: () => deploymentsApi.list(workspaceId),
    enabled: !!workspaceId && enabled,
  });
}

export function useDataSourceOptions(workspaceId: string, enabled: boolean) {
  return useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
    enabled: !!workspaceId && enabled,
  });
}

const DEPLOYMENT_KINDS: ScheduleKind[] = ['drift_monitor', 'batch_predict', 'deployment_retrain', 'fairness_check'];

/** Resolves `(kind, target_id)` to a display name; `undefined` while loading, `null` when gone. */
export function useTargetNames(workspaceId: string, kinds: Set<ScheduleKind>) {
  const deployments = useDeploymentOptions(workspaceId, DEPLOYMENT_KINDS.some((k) => kinds.has(k)));
  const experiments = useExperimentOptions(workspaceId, kinds.has('retrain'));
  const sources = useDataSourceOptions(workspaceId, kinds.has('dataset_refresh'));
  const featureViews = useQuery({
    queryKey: ['feature-views', workspaceId, 'schedule-targets'],
    queryFn: () => featureStoreApi.list(workspaceId, { include_archived: true }),
    enabled: !!workspaceId && kinds.has('feature_materialize'),
  });

  return (kind: ScheduleKind, id: string | null): string | null | undefined => {
    if (!id) return null;
    if (kind === 'drift_check') return null;
    if (DEPLOYMENT_KINDS.includes(kind)) {
      if (!deployments.data) return deployments.isError ? null : undefined;
      return deployments.data.find((d) => d.id === id)?.endpoint_slug ?? null;
    }
    if (kind === 'feature_materialize') {
      if (!featureViews.data) return featureViews.isError ? null : undefined;
      const v = featureViews.data.find((x) => x.id === id);
      return v ? `${v.name} v${v.version}` : null;
    }
    if (kind === 'retrain') {
      if (!experiments.data) return experiments.isError ? null : undefined;
      const e = experiments.data.find((x) => x.id === id);
      return e ? `${e.project_name} / ${e.name}` : null;
    }
    if (!sources.data) return sources.isError ? null : undefined;
    return sources.data.find((d) => d.id === id)?.name ?? null;
  };
}
