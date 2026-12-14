/** Shared display helpers for deployment status and auth mode. */

import type { TFunction } from 'i18next';
import type { Deployment } from '@/api/types';
import { formatFixed } from '@/i18n/format';
import type { ChipTone } from './StatusChip';

/** Chip tone per status; render with `<StatusChip>` (label + icon, not colour alone). */
export const DEPLOYMENT_STATUS_TONE: Record<Deployment['status'], ChipTone> = {
  active: 'success',
  paused: 'warn',
  archived: 'neutral',
  pending_approval: 'warn',
  rejected: 'danger',
};

/** Catalogue keys (ns `deploy`) for each status; translate at render time. */
export const DEPLOYMENT_STATUS_LABEL = {
  active: 'status.active',
  paused: 'status.paused',
  archived: 'status.archived',
  pending_approval: 'status.pendingApproval',
  rejected: 'status.rejected',
} as const satisfies Record<Deployment['status'], string>;

/** Catalogue keys (ns `deploy`) for each auth mode. */
export const AUTH_MODE_LABEL = {
  workspace: 'auth.workspace',
  'api-key': 'auth.apiKey',
  public: 'auth.public',
} as const satisfies Record<Deployment['auth_mode'], string>;

export function statusTone(status: string): ChipTone {
  return DEPLOYMENT_STATUS_TONE[status as Deployment['status']] ?? 'neutral';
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
