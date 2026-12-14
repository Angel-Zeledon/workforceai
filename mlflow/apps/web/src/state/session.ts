/**
 * Session lifecycle helpers that sit above the auth store: signing out and
 * wiping what belonged to the signed-out user.
 */
import { authApi } from '@/api/endpoints';
import { COOKIE_NOTICE_KEY } from '@/components/CookieNotice';
import { LANGUAGE_STORAGE_KEY } from '@/i18n';
import { forgetPlacesInMemory as resetPlaces } from '@/nav/pipelinePlaces';
import { REFRESH_KEY, useAuthStore } from '@/state/auth';
import { runBeforeSignOut } from '@/state/beforeSignOut';
import { useDownloads } from '@/state/downloads';
import { useMfaNotice } from '@/state/mfaNotice';
import { UI_PREFS_KEY } from '@/state/uiPrefs';

/** Device-level keys that survive a sign-out (theme, language, cookie notice). */
const DEVICE_KEYS = new Set<string>([UI_PREFS_KEY, LANGUAGE_STORAGE_KEY, COOKIE_NOTICE_KEY]);

/** App-owned localStorage keys use one of these prefixes. */
const APP_PREFIXES = ['pycaret.', 'pycaret-', 'mlflow.draft.', 'mlflow.pipelines.', 'mlflow.flow.'];

/**
 * Remove the signed-out user's local data: every app-owned localStorage key
 * except device preferences, and all of sessionStorage.
 */
export function clearUserStorage(): void {
  useDownloads.getState().reset();
  useMfaNotice.getState().dismiss();
  resetPlaces();
  try {
    const doomed: string[] = [];
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (!key || DEVICE_KEYS.has(key) || key === REFRESH_KEY) continue;
      if (APP_PREFIXES.some((p) => key.startsWith(p))) doomed.push(key);
    }
    doomed.forEach((k) => localStorage.removeItem(k));
  } catch {
    /* storage unavailable: nothing to clear */
  }
  try {
    sessionStorage.clear();
  } catch {
    /* storage unavailable */
  }
}

/**
 * Sign out: revoke the refresh token server-side (best effort, bounded by the
 * request timeout), then drop the session locally. Clearing the store removes
 * the token from storage, which signs out every other tab; the route gate
 * sends this tab to /login and `<SessionSync>` wipes the query cache.
 */
export async function signOut(): Promise<void> {
  await runBeforeSignOut();
  const refreshToken = useAuthStore.getState().refreshToken;
  let redirect: string | null = null;
  if (refreshToken) {
    try {
      // Also ends the session at a SAML identity provider when it started there.
      redirect = (await authApi.logoutSso(refreshToken)).redirect_url ?? null;
    } catch {
      try {
        await authApi.logout(refreshToken);
      } catch {
        /* offline or already revoked: signing out locally is what matters */
      }
    }
  }
  useAuthStore.getState().clear('signedOut');
  // The IdP's logout page; it sends the browser back to /login?signed_out=1.
  if (redirect && /^https?:\/\//i.test(redirect)) window.location.assign(redirect);
}
