/**
 * Search methods and early-stopping rules the Algorithms step and the Tune dialog offer
 * for the optimization engine. Names are the engine's; the server validates them (and says
 * when one is not installed), so the list is a convenience, not a second source of truth.
 */
export const HPO_SAMPLERS = ['tpe', 'random', 'cmaes', 'nsga2'] as const;
export const HPO_PRUNERS = ['none', 'median', 'percentile', 'asha', 'hyperband'] as const;

export type HpoSamplerName = (typeof HPO_SAMPLERS)[number];
export type HpoPrunerName = (typeof HPO_PRUNERS)[number];

export const DEFAULT_HPO_SAMPLER: HpoSamplerName = 'tpe';

/** `pruner` as stored in a tuning block: no early stopping is simply absent. */
export function prunerValue(name: string): string | undefined {
  return name === 'none' ? undefined : name;
}
