/**
 * View state in the URL (sort, page, filters, picks), so a page can be left,
 * reloaded or shared and opens the same. Replaces the history entry: changing
 * a filter is not a page to go Back to. Empty values keep the URL clean.
 */
import { useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';

export type UrlPatch = Record<string, string | number | null | undefined>;

export interface UrlState {
  params: URLSearchParams;
  /** Sets several params at once (one call per event: calls do not stack). */
  patch: (values: UrlPatch) => void;
  /** Zero-based page from `?page=` (1-based in the URL). */
  page: number;
  setPage: (page: number) => void;
}

/** `?page=` value of a zero-based page (none for the first). */
export function pageParam(page: number): number | null {
  return page > 0 ? page + 1 : null;
}

export function useUrlState(): UrlState {
  const [params, setParams] = useSearchParams();
  const patch = useCallback(
    (values: UrlPatch) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, v] of Object.entries(values)) {
            if (v === null || v === undefined || v === '') next.delete(k);
            else next.set(k, String(v));
          }
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );
  const raw = Number.parseInt(params.get('page') ?? '1', 10);
  const page = Number.isFinite(raw) && raw > 1 ? raw - 1 : 0;
  const setPage = useCallback((p: number) => patch({ page: pageParam(p) }), [patch]);
  return { params, patch, page, setPage };
}
