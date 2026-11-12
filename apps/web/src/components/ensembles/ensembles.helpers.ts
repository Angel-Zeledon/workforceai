import type { EnsembleCreate, EnsembleKind, EnsembleOptions } from '@/api/types';

export interface EnsembleMember {
  id: string;
  name: string;
}

/**
 * Why soft voting can't be used for `members`, or null when it can. Only
 * classification reports probability support; the server re-validates.
 */
export function softVotingBlocker(
  options: EnsembleOptions,
  members: EnsembleMember[],
): string | null {
  const byId = new Map(options.trials.map((t) => [t.id, t]));
  const lacking = members.filter((m) => byId.get(m.id)?.supports_proba === false);
  if (lacking.length === 0) return null;
  return `Soft voting needs class probabilities, which ${lacking
    .map((m) => m.name)
    .join(', ')} ${lacking.length === 1 ? "doesn't" : "don't"} provide.`;
}

/** Initial blend method: soft when every member allows it, else the next option. */
export function defaultBlendMethod(options: EnsembleOptions, members: EnsembleMember[]): string {
  const ids = options.blend_methods.map((m) => m.id);
  if (ids.includes('soft') && softVotingBlocker(options, members) === null) return 'soft';
  return ids.find((id) => id !== 'soft') ?? ids[0] ?? '';
}

/** Request body for `POST /runs/{id}/ensembles`. */
export function buildEnsemblePayload(
  kind: EnsembleKind,
  members: EnsembleMember[],
  choice: { method?: string; metaLearner?: string },
): EnsembleCreate {
  const body: EnsembleCreate = { kind, trial_ids: members.map((m) => m.id) };
  if (kind === 'blend' && choice.method) body.method = choice.method;
  if (kind === 'stack' && choice.metaLearner) body.meta_learner = choice.metaLearner;
  return body;
}
