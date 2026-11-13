/** Shared display helpers for deployment status and auth mode. */

import type { Deployment } from '@/api/types';

export const DEPLOYMENT_STATUS_PILL: Record<Deployment['status'], string> = {
  active: 'pill-success',
  paused: 'pill-warn',
  archived: 'pill-neutral',
};

export const DEPLOYMENT_STATUS_LABEL: Record<Deployment['status'], string> = {
  active: 'Active',
  paused: 'Paused',
  archived: 'Archived',
};

export const AUTH_MODE_LABEL: Record<Deployment['auth_mode'], string> = {
  workspace: 'Workspace members',
  'api-key': 'API key',
  public: 'Public',
};

export function statusPill(status: string): string {
  return DEPLOYMENT_STATUS_PILL[status as Deployment['status']] ?? 'pill-neutral';
}

export function statusLabel(status: string): string {
  return DEPLOYMENT_STATUS_LABEL[status as Deployment['status']] ?? status;
}

export function authLabel(mode: string): string {
  return AUTH_MODE_LABEL[mode as Deployment['auth_mode']] ?? mode;
}

/** "12.3 ms", or a dash when the server has no samples yet. */
export function formatLatency(ms: number | null | undefined): string {
  return ms == null ? '-' : `${ms.toFixed(1)} ms`;
}
