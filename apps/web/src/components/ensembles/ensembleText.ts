/**
 * Interface-language text for Blend / Stack ensembles.
 *
 * The API sends English prose plus stable `reason_code` / `params`
 * (`services/api/pycaret_server/runs/ensembles.py`); the strings live in
 * `runs:ensembles.*`. Anything with an unknown code (an API newer than this
 * build) falls back to the server's own English text so nothing is lost.
 */
import type { TFunction } from 'i18next';
import { localizeError, taskPhrase } from '@/api/errors';

type Params = Record<string, unknown> | null | undefined;
// Keys are built from server codes, so they can't be checked against the catalogue types.
type LooseT = (key: string, options?: Record<string, unknown>) => string;
const loose = (t: TFunction<'runs'>): LooseT => t as unknown as LooseT;

/** Text for a reason code, or `fallback` when this build has no string for it. */
export function ensembleReasonText(
  t: TFunction<'runs'>,
  code: string | null | undefined,
  params: Params,
  fallback: string | null | undefined,
): string {
  if (!code) return fallback ?? '';
  const p: Record<string, unknown> = { ...(params ?? {}) };
  if (typeof p.task === 'string') p.task = taskPhrase(p.task);
  if (code === 'ensemble_member_ineligible') {
    p.reason = ensembleReasonText(t, String(p.member_code ?? ''), {}, '');
  }
  if (Array.isArray(p.allowed)) p.allowed = p.allowed.join(', ');
  return loose(t)(`ensembles.reason.${code}`, { ...p, defaultValue: fallback ?? '' });
}

/** Localized `{label, description}` of a blend method id (`soft`, `hard`, `average`). */
export function blendMethodText(
  t: TFunction<'runs'>,
  m: { id: string; label: string; description: string },
): { label: string; description: string } {
  return {
    label: loose(t)(`ensembles.method_${m.id}.label`, { defaultValue: m.label }),
    description: loose(t)(`ensembles.method_${m.id}.description`, { defaultValue: m.description }),
  };
}

/** Message for a failed ensemble request: the specific reason when the server coded it. */
export function ensembleErrorMessage(t: TFunction<'runs'>, err: unknown): string {
  const params = (err as { response?: { data?: { params?: Record<string, unknown> } } } | null)
    ?.response?.data?.params;
  const code = typeof params?.reason_code === 'string' ? params.reason_code : null;
  if (code) {
    const text = ensembleReasonText(t, code, params, '');
    if (text) return text;
  }
  return localizeError(err).message;
}

/**
 * Display name of a trial. Blend / stack trials store an English name
 * ("Stack (3 models, meta: Random Forest)") but also `params._ensemble`, so the
 * name is composed here in the interface language; the stored name is the
 * fallback (returned as `null` here) for old rows without that record.
 */
export function ensembleTrialName(
  t: TFunction<'runs'>,
  trial: {
    kind?: string | null;
    params?: Record<string, unknown> | null;
    parent_trial_ids?: string[] | null;
  },
  metaName: (id: string) => string,
): string | null {
  if (trial.kind !== 'blended' && trial.kind !== 'stacked') return null;
  const e = (trial.params?._ensemble ?? null) as {
    method?: string | null;
    meta_learner?: string | null;
    member_trial_ids?: string[];
  } | null;
  const count = e?.member_trial_ids?.length ?? trial.parent_trial_ids?.length ?? 0;
  if (!e || count < 2) return null;
  if (trial.kind === 'blended') {
    if (!e.method) return null;
    const method = blendMethodText(t, { id: e.method, label: e.method, description: '' }).label;
    return loose(t)('ensembles.name.blend', { count, method: method.toLocaleLowerCase() });
  }
  if (!e.meta_learner) return null;
  return loose(t)('ensembles.name.stack', { count, meta: metaName(e.meta_learner) });
}
