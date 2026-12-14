import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { entitiesApi } from '@/api/entities';

export const MIN_SEARCH_LENGTH = 2;

/** `value`, but only after it stopped changing for `ms` (keeps a keystroke from being a request). */
export function useDebounced<T>(value: T, ms = 200): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return debounced;
}

/** Global search of one workspace: debounced, authorization-filtered by the server. */
export function useEntitySearch(
  wsId: string | undefined,
  query: string,
  opts?: { enabled?: boolean; kinds?: string[]; limit?: number; perKind?: number },
) {
  const debounced = useDebounced(query.trim(), 200);
  const active = (opts?.enabled ?? true) && !!wsId && debounced.length >= MIN_SEARCH_LENGTH;
  const kinds = opts?.kinds?.join(',') ?? '';
  const q = useQuery({
    queryKey: ['entity-search', wsId, debounced, kinds, opts?.limit, opts?.perKind],
    queryFn: ({ signal }) =>
      entitiesApi.search(wsId!, debounced, { kinds: opts?.kinds, limit: opts?.limit, perKind: opts?.perKind, signal }),
    enabled: active,
    staleTime: 15_000,
    retry: false,
    placeholderData: keepPreviousData,
  });
  return {
    hits: active ? (q.data?.results ?? []) : [],
    truncated: active && !!q.data?.truncated,
    loading: active && q.isFetching,
    error: active ? q.error : null,
    /** The typed text is long enough to search (the debounced copy has caught up). */
    searching: active,
  };
}
