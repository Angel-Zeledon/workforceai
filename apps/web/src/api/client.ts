/**
 * Thin axios-based API client for pycaret-server.
 *
 * Why not Orval/OpenAPI codegen on day one: we want a tight hand-written
 * client for the 4 screens session 12 ships, with room to swap in a
 * generated client (`npm run gen:api`) as the surface grows.
 *
 * The `request` function is the seam everything else goes through. It:
 *  - attaches the bearer token from the auth store
 *  - auto-refreshes once on 401 (single-flight, no thundering-herd)
 *  - parses JSON and returns typed data
 */

import axios from 'axios';
import type { AxiosError, AxiosInstance, InternalAxiosRequestConfig } from 'axios';
import { useAuthStore } from '@/state/auth';

const baseURL = '/api/v1';

function createClient(): AxiosInstance {
  const c = axios.create({ baseURL, timeout: 30_000 });

  // Attach bearer token on every request.
  c.interceptors.request.use((config: InternalAxiosRequestConfig) => {
    const token = useAuthStore.getState().accessToken;
    if (token) {
      config.headers.set('Authorization', `Bearer ${token}`);
    }
    return config;
  });

  c.interceptors.response.use(
    (r) => r,
    async (error: AxiosError) => {
      const original = error.config as (InternalAxiosRequestConfig & { _retried?: boolean }) | undefined;
      if (!original || original._retried) throw error;
      if (error.response?.status !== 401) throw error;

      // Don't try to refresh the refresh endpoint itself.
      if (original.url?.startsWith('/auth/refresh')) throw error;

      // Another request already refreshed since this one was sent: just retry
      // with the current access token instead of burning a rotation.
      const sentAuth = String(original.headers?.get?.('Authorization') ?? '');
      const current = useAuthStore.getState().accessToken;
      const stale = current !== null && sentAuth !== `Bearer ${current}`;
      if (!stale) {
        // The store's refresh() is itself single-flight.
        const ok = await useAuthStore.getState().refresh();
        if (!ok) throw error;
      }

      original._retried = true;
      const token = useAuthStore.getState().accessToken;
      if (token) original.headers.set('Authorization', `Bearer ${token}`);
      return c.request(original);
    },
  );
  return c;
}

export const api = createClient();

/** Flatten a FastAPI/Pydantic `detail` (string, array or object) to text. */
function detailToString(detail: unknown): string | null {
  if (typeof detail === 'string') return detail || null;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        if (item && typeof item === 'object') {
          const { msg, loc } = item as { msg?: unknown; loc?: unknown };
          if (typeof msg === 'string') {
            const field = Array.isArray(loc) ? loc[loc.length - 1] : undefined;
            return typeof field === 'string' ? `${field}: ${msg}` : msg;
          }
        }
        return null;
      })
      .filter((p): p is string => !!p);
    return parts.length ? parts.join('; ') : null;
  }
  if (detail && typeof detail === 'object') {
    const o = detail as { message?: unknown; detail?: unknown; msg?: unknown };
    return (
      detailToString(o.message) ?? detailToString(o.msg) ?? detailToString(o.detail)
    );
  }
  return null;
}

/** Pretty-print an axios error for toast/form display. Always a string. */
export function errorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const data = err.response?.data as { detail?: unknown } | undefined;
    return detailToString(data?.detail) ?? err.message;
  }
  return err instanceof Error ? err.message : String(err);
}
