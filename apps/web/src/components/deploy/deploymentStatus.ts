/** Shared display helpers for deployment status and auth mode. */

import type { TFunction } from 'i18next';
import type { Deployment } from '@/api/types';
import { formatFixed } from '@/i18n/format';

export const DEPLOYMENT_STATUS_PILL: Record<Deployment['status'], string> = {
  active: 'pill-success',
  paused: 'pill-warn',
  archived: 'pill-neutral',
};

/** Catalogue keys (ns `deploy`) for each status; translate at render time. */
export const DEPLOYMENT_STATUS_LABEL = {
  active: 'status.active',
  paused: 'status.paused',
  archived: 'status.archived',
} as const satisfies Record<Deployment['status'], string>;

/** Catalogue keys (ns `deploy`) for each auth mode. */
export const AUTH_MODE_LABEL = {
  workspace: 'auth.workspace',
  'api-key': 'auth.apiKey',
  public: 'auth.public',
} as const satisfies Record<Deployment['auth_mode'], string>;

export function statusPill(status: string): string {
  return DEPLOYMENT_STATUS_PILL[status as Deployment['status']] ?? 'pill-neutral';
}

export function statusLabel(t: TFunction<'deploy'>, status: string): string {
  const key = DEPLOYMENT_STATUS_LABEL[status as Deployment['status']];
  return key ? t(key) : status;
}

export function authLabel(t: TFunction<'deploy'>, mode: string): string {
  const key = AUTH_MODE_LABEL[mode as Deployment['auth_mode']];
  return key ? t(key) : mode;
}

/** "12.3 ms", or a dash when the server has no samples yet. */
export function formatLatency(t: TFunction<'deploy'>, ms: number | null | undefined): string {
  return ms == null ? '-' : t('latency', { value: formatFixed(ms, 1) });
}
