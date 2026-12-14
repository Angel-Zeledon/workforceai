/** Shared bits of the fleet screens: tones, number formats, field styles. */
import type { BudgetState, DriftLevel, FleetActionState, FleetHealth } from '@/api/fleet';
import type { ChipTone } from '@/components/deploy/StatusChip';

export { HINT, INPUT, LABEL, NUM_INPUT, TD, TH, fmtMs, fmtPct, numOrNull } from '@/components/serving/servingUi';

export const healthTone: Record<FleetHealth, ChipTone> = {
  critical: 'danger',
  degraded: 'warn',
  healthy: 'success',
  idle: 'neutral',
  paused: 'neutral',
};

export const budgetTone: Record<BudgetState, ChipTone> = {
  no_slo: 'neutral',
  no_data: 'neutral',
  ok: 'success',
  warning: 'warn',
  critical: 'danger',
  exhausted: 'danger',
};

export const driftTone: Record<DriftLevel, ChipTone> = {
  no_data: 'neutral',
  stable: 'success',
  moderate: 'warn',
  high: 'danger',
};

export const actionTone: Record<FleetActionState, ChipTone> = {
  pending_approval: 'warn',
  running: 'accent',
  done: 'success',
  partial: 'warn',
  failed: 'danger',
  rejected: 'neutral',
  cancelled: 'neutral',
};

export const HEALTHS: readonly FleetHealth[] = ['critical', 'degraded', 'healthy', 'idle', 'paused'];

/** `1234.5` as money in the workspace currency; "-" when nothing was priced. */
export function fmtMoney(v: number, currency: string, priced: boolean): string {
  if (!priced) return '-';
  try {
    return new Intl.NumberFormat(undefined, { style: 'currency', currency, maximumFractionDigits: 2 }).format(v);
  } catch {
    return `${v.toFixed(2)} ${currency}`;
  }
}

/** Remaining error budget as a bar width (0 to 100) and a label like "62%". */
export function budgetBar(remaining: number | null): { width: number; label: string } {
  if (remaining == null) return { width: 0, label: '-' };
  return { width: Math.max(0, Math.min(100, remaining)), label: `${Math.round(remaining)}%` };
}
