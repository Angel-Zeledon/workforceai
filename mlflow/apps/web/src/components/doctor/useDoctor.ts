import { useQuery } from '@tanstack/react-query';
import { doctorApi, doctorKey } from '@/api/doctor';

/** The check of a dataset; shared by every place that shows it (one request, one cache entry). */
export function useDoctor(dataSourceId: string | null | undefined, target: string | null, task?: string | null) {
  return useQuery({
    queryKey: doctorKey(dataSourceId, target, task),
    queryFn: () => doctorApi.check(dataSourceId as string, target, task),
    enabled: !!dataSourceId,
    staleTime: 60_000,
    retry: false,
  });
}
