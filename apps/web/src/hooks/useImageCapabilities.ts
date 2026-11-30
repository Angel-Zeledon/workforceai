import { useQuery } from '@tanstack/react-query';
import { imageSourcesApi, imagesAvailable } from '@/api/imageEndpoints';

/**
 * What image classification offers on this server. A failed request counts as
 * "not available": entry points stay hidden instead of leading to errors.
 */
export function useImageCapabilities(workspaceId: string | undefined) {
  const q = useQuery({
    queryKey: ['image-sources', workspaceId, 'capabilities'],
    queryFn: () => imageSourcesApi.capabilities(workspaceId as string),
    enabled: !!workspaceId,
    staleTime: 5 * 60 * 1000,
    retry: false,
  });
  return {
    caps: q.data,
    available: imagesAvailable(q.data),
    isLoading: q.isLoading,
    isError: q.isError,
  };
}
