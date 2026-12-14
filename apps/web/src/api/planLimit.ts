/**
 * Recognise the server's structured quota refusal (HTTP 402,
 * `detail.code === "plan_limit"`) so screens can offer the limits page and a license link
 * instead of a bare error string (and a way to buy a license).
 */

import axios from 'axios';
import { errorMessage } from '@/api/client';
import type { PlanLimitDetail } from '@/api/types';

/** Other refusals that are evaluation volume limits (each has its own coded message). */
const LIMIT_CODES = new Set([
  'client_limit_reached',
  'deployment_limit_reached',
  'monthly_prediction_limit_reached',
  'training_minutes_limit_reached',
  'deploy_target_limit_reached',
  'target_deployment_limit_reached',
  'target_replicas_limit',
  'gpu_pool_limit_reached',
  'automl_daily_runs_reached',
  'automl_daily_minutes_reached',
]);

export function planLimitFromError(err: unknown): PlanLimitDetail | null {
  if (!axios.isAxiosError(err)) return null;
  const status = err.response?.status;
  if (status !== 402 && status !== 409 && status !== 429) return null;
  const detail = (err.response?.data as { detail?: unknown } | undefined)?.detail;
  if (!detail || typeof detail !== 'object') return null;
  const d = detail as Partial<PlanLimitDetail> & { code?: string };
  if (status === 402 && d.code === 'plan_limit' && typeof d.message === 'string') {
    return d as PlanLimitDetail;
  }
  if (typeof d.code === 'string' && LIMIT_CODES.has(d.code)) {
    return { ...(d as PlanLimitDetail), code: 'plan_limit', message: errorMessage(err) };
  }
  return null;
}

/** Route of the Usage & limits page for a workspace. */
export function usagePlanPath(workspaceId: string): string {
  return `/workspaces/${workspaceId}/billing`;
}
