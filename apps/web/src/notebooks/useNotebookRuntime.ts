import { useQuery } from '@tanstack/react-query';
import { authApi } from '@/api/endpoints';

/**
 * Which notebook runtime this install uses (public `/auth/config`, same cache
 * key as the sign-in page). `lite` means notebooks run in the user's browser
 * on a separate origin; anything else keeps the server-session behaviour.
 */
export function useNotebookRuntime() {
  const cfg = useQuery({
    queryKey: ['auth', 'config'],
    queryFn: authApi.config,
    retry: false,
    staleTime: 5 * 60_000,
  });
  const origin = cfg.data?.notebook_origin ?? null;
  return {
    loading: cfg.isLoading,
    collab: cfg.data?.collab_enabled === true,
    lite: cfg.data?.notebook_backend === 'lite' && !!origin,
    origin,
    maxNotebookBytes: cfg.data?.notebook_max_bytes || 7 * 1024 * 1024,
    sampleMaxBytes: cfg.data?.notebook_sample_max_bytes || 20 * 1024 * 1024,
  };
}

/** The browser can run Pyodide in a worker and keep files in IndexedDB. */
export function browserCanRunNotebooks(): boolean {
  return (
    typeof WebAssembly !== 'undefined' &&
    typeof Worker !== 'undefined' &&
    typeof indexedDB !== 'undefined'
  );
}
