import type { ComputeAgent } from '@/api/types';
import { formatInteger } from '@/i18n/format';

export type T = (key: string, options?: Record<string, unknown>) => string;

/** "8 CPU · 32 GB RAM · RTX 4090" from what the agent reported. */
export function hardwareLine(a: ComputeAgent, t: T): string {
  const parts: string[] = [];
  if (a.cpu_count) parts.push(t('compute.cpu', { count: a.cpu_count }));
  if (a.ram_gb) parts.push(t('compute.ram', { value: formatInteger(Math.round(a.ram_gb)) }));
  parts.push(a.has_gpu ? a.gpus.map((g) => g.name || t('compute.gpu')).join(', ') : t('compute.noGpu'));
  return parts.join(' · ');
}

/** The mymlflow server as a training target ('' is its value in the picker). */
export const SERVER_TARGET = '';

/** Agents that can take work now. */
export function usableAgents(agents: readonly ComputeAgent[]): ComputeAgent[] {
  return agents.filter((x) => x.status === 'online');
}
