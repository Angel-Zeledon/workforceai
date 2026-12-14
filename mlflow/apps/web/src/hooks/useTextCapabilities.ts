import { useQuery } from '@tanstack/react-query';
import { textAvailable, textFeaturesApi } from '@/api/textEndpoints';

/** What text classification offers on this server; a failed request counts as "not available". */
export function useTextCapabilities(workspaceId: string | undefined) {
  const q = useQuery({
    queryKey: ['text-features', workspaceId, 'capabilities'],
    queryFn: () => textFeaturesApi.capabilities(workspaceId as string),
    enabled: !!workspaceId,
    staleTime: 5 * 60 * 1000,
    retry: false,
  });
  return { caps: q.data, available: textAvailable(q.data), isLoading: q.isLoading };
}
