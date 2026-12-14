/**
 * Thin axios-based API client for pycaret-server.
 *
 * Why not Orval/OpenAPI codegen on day one: we want a tight hand-written
 * client for the 4 screens session 12 ships, with room to swap in a
 * generated client (`npm run gen:api`) as the surface grows.
 *
 * The `request` function is the seam everything else goes through. It:
 *  - attaches the bearer token from the auth store
 *  - sends the UI language as `Accept-Language` (LLM replies and any
 *    server-generated text follow it)
 *  - auto-refreshes once on 401 (single-flight, no thundering-herd); a
 *    rejected refresh clears the session (the route gate then redirects to
 *    /login), a network/5xx refresh failure keeps it
 *  - parses JSON and returns typed data
 */

import axios from 'axios';
import type { AxiosError, AxiosInstance, InternalAxiosRequestConfig } from 'axios';
import { useAuthStore } from '@/state/auth';
import { currentLanguage } from '@/i18n';
import { noteMfaRequired } from '@/state/mfaNotice';

const baseURL = '/api/v1';

/**
 * Endpoints whose 401 means "bad credentials / bad token", never "access
 * token expired": refreshing there would be wrong (a failed sign-in must not
 * resurrect an old session from storage) or recursive (/auth/refresh).
 */
const NO_REFRESH_PATHS = [
  '/auth/refresh',
  '/auth/login',
  '/auth/signup',
  '/auth/demo',
  '/auth/logout',
  '/auth/passkey',
  '/auth/forgot-password',
  '/auth/reset-password',
  '/setup/bootstrap',
];

function skipsRefresh(url: string | undefined): boolean {
  const path = (url ?? '').replace(/^\/api\/v1/, '').split('?')[0];
  return NO_REFRESH_PATHS.some((p) => path === p || path.startsWith(`${p}/`));
}

function createClient(): AxiosInstance {
  const c = axios.create({ baseURL, timeout: 30_000 });

  // Attach bearer token on every request.
  c.interceptors.request.use((config: InternalAxiosRequestConfig) => {
    config.headers.set('Accept-Language', currentLanguage());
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
      // 403 "two-step verification required": one banner in the shell (state/mfaNotice).
      noteMfaRequired(error);
      if (!original || original._retried) throw error;
      if (error.response?.status !== 401) throw error;

      // Credential endpoints (and /auth/refresh itself) never trigger a refresh.
      if (skipsRefresh(original.url)) throw error;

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

export { errorMessage } from '@/api/errors';
