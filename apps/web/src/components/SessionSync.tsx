import { useEffect } from 'react';
import { useQueryClient, type QueryKey } from '@tanstack/react-query';
import { installAuthStorageSync, useAuthStore } from '@/state/auth';
import { clearUserStorage } from '@/state/session';
import { SETUP_STATUS_KEY } from '@/components/BootstrapGate';

/** Server-wide, user-independent queries kept across a sign-out (no refetch flash on /login). */
const PUBLIC_QUERY_KEYS: QueryKey[] = [SETUP_STATUS_KEY, ['auth', 'config']];

/**
 * Session side effects that do not belong to any page:
 * - follow sign-in / sign-out in other tabs (`storage` events);
 * - when the session ends (sign-out, expiry, another tab), drop every cached
 *   query and the user's local data so the next user starts clean.
 * Navigation is the route gates' job: they react to the same store change.
 */
export function SessionSync() {
  const qc = useQueryClient();

  useEffect(() => installAuthStorageSync(), []);

  useEffect(
    () =>
      useAuthStore.subscribe((s, prev) => {
        const had = !!(prev.accessToken || prev.refreshToken);
        const has = !!(s.accessToken || s.refreshToken);
        if (!had || has) return;
        clearUserStorage();
        const kept = PUBLIC_QUERY_KEYS.map((k) => [k, qc.getQueryData(k)] as const);
        // Next tick: the gates have unmounted the signed-in tree by then, so
        // no observer refetches with a dead session.
        setTimeout(() => {
          qc.clear();
          for (const [k, data] of kept) if (data !== undefined) qc.setQueryData(k, data);
        }, 0);
      }),
    [qc],
  );

  return null;
}
