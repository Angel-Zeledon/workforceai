/**
 * Recognise the server's structured quota refusal (HTTP 402,
 * `detail.code === "plan_limit"`) so screens can offer the limits page and a license link
 * instead of a bare error string (and a way to buy a license).
 */

import axios from 'axios';
import type { PlanLimitDetail } from '@/api/types';

export function planLimitFromError(err: unknown): PlanLimitDetail | null {
  if (!axios.isAxiosError(err) || err.response?.status !== 402) return null;
  const detail = (err.response.data as { detail?: unknown } | undefined)?.detail;
  if (!detail || typeof detail !== 'object') return null;
  const d = detail as Partial<PlanLimitDetail>;
  if (d.code !== 'plan_limit' || typeof d.message !== 'string') return null;
  return d as PlanLimitDetail;
}

/** Route of the Usage & limits page for a workspace. */
export function usagePlanPath(workspaceId: string): string {
  return `/workspaces/${workspaceId}/billing`;
}
