import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { deploymentsApi } from '@/api/endpoints';
import type { Run } from '@/api/types';

/** Live deployments of models trained by this pipeline, newest first. */
export function usePipelineDeployments(wsId: string, runs: readonly Run[]) {
  const query = useQuery({
    queryKey: ['deployments', 'by-workspace', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId && runs.length > 0,
    staleTime: 30_000,
  });
  const items = useMemo(() => {
    const ids = new Set(runs.map((r) => r.id));
    return (query.data ?? [])
      .filter((d) => d.run_id !== null && ids.has(d.run_id) && d.status !== 'archived')
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
  }, [query.data, runs]);
  return { items, isLoading: query.isLoading, error: query.error };
}
