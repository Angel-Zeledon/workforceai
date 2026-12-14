/** Pure helpers of the pre-launch estimates: money from seconds and the ceiling of a training job. */

import type { CostPrice } from '@/api/costs';

/** First configured price of the targets, most specific first (`server` then `default`). */
export function priceFor(prices: readonly CostPrice[] | undefined, targets: readonly string[]): CostPrice | null {
  if (!prices) return null;
  for (const target of targets) {
    const hit = prices.find((p) => p.target === target);
    if (hit) return hit;
  }
  return null;
}

/** Money for `seconds` of one server worker (its default cores and memory). */
export function serverCost(seconds: number, price: CostPrice): number {
  const hours = Math.max(0, seconds) / 3600;
  return hours * (price.cpu_hour * price.default_cpu_cores + price.mem_gb_hour * price.default_mem_gb);
}

export interface JobShape {
  nodes: number;
  gpuCount: number;
  cpu: number | null;
  memoryGb: number | null;
  timeoutMinutes: number;
}

export interface JobCeiling {
  gpuHours: number;
  cpuHours: number;
  /** Null when no price is configured. */
  cost: number | null;
  currency: string | null;
}

/** The most a job can use: every node held for the whole timeout. A ceiling, never a prediction. */
export function jobCeiling(shape: JobShape, price: CostPrice | null): JobCeiling {
  const hours = Math.max(0, shape.timeoutMinutes) / 60;
  const nodes = Math.max(1, shape.nodes);
  const gpuHours = nodes * Math.max(0, shape.gpuCount) * hours;
  const cores = shape.cpu ?? price?.default_cpu_cores ?? 1;
  const mem = shape.memoryGb ?? price?.default_mem_gb ?? 1;
  const cpuHours = nodes * cores * hours;
  const cost = price
    ? gpuHours * price.gpu_hour + cpuHours * price.cpu_hour + nodes * mem * hours * price.mem_gb_hour
    : null;
  return { gpuHours, cpuHours, cost, currency: price?.currency ?? null };
}

/** `"12"` -> 12; blank or not a positive number -> null. */
export function positiveNumber(text: string): number | null {
  const n = Number(text.trim().replace(',', '.'));
  return text.trim() !== '' && Number.isFinite(n) && n > 0 ? n : null;
}
