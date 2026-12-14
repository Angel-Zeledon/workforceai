/**
 * Set when the API refuses a request because two-step verification is
 * required (403 `workspace_requires_mfa` / `installation_requires_mfa`), so
 * the shell can show one banner linking to the setup instead of every page
 * failing on its own. Cleared when the person dismisses it or signs in again.
 *
 * Imported by the axios interceptor (`api/client.ts`): no imports from there.
 */
import { create } from 'zustand';

export const MFA_REQUIRED_CODES = ['workspace_requires_mfa', 'installation_requires_mfa'] as const;
export type MfaRequiredCode = (typeof MFA_REQUIRED_CODES)[number];

interface MfaNoticeState {
  code: MfaRequiredCode | null;
  /** True when the account already has a factor (it only needs to sign in again with it). */
  enrolled: boolean;
  flag: (code: MfaRequiredCode, enrolled: boolean) => void;
  dismiss: () => void;
}

export const useMfaNotice = create<MfaNoticeState>((set) => ({
  code: null,
  enrolled: false,
  flag: (code, enrolled) => set({ code, enrolled }),
  dismiss: () => set({ code: null, enrolled: false }),
}));

/** Flag the notice when an axios-like error is a "two-step verification required" refusal. */
export function noteMfaRequired(err: unknown): void {
  const resp = (err as { response?: { status?: number; data?: unknown } } | null)?.response;
  if (resp?.status !== 403 || !resp.data || typeof resp.data !== 'object') return;
  const data = resp.data as { code?: unknown; params?: { enrolled?: unknown }; detail?: { code?: unknown } };
  const code = typeof data.code === 'string' ? data.code : typeof data.detail?.code === 'string' ? data.detail.code : null;
  if (code && (MFA_REQUIRED_CODES as readonly string[]).includes(code)) {
    useMfaNotice.getState().flag(code as MfaRequiredCode, data.params?.enrolled === true);
  }
}
