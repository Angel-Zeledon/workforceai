/**
 * The guided start on a persona's home: first steps that tick from the workspace's real
 * data, a "Learn how" link per step into the learning site, a sample pack, and the track.
 */
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { Check, ExternalLink, FlaskConical, GraduationCap, Sparkles } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import type { PackItem } from '@/api/onboardingPersonas';
import { useUiPersonaName } from '@/components/onboarding/personaName';
import { usePersonaOnboarding } from '@/components/onboarding/useOnboarding';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import type { Persona } from '@/nav/personas';
import { learnUrl } from '@/onboarding/learn';
import { PERSONA_ONBOARDING } from '@/onboarding/personaConfig';

const FOCUS =
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 focus-visible:ring-offset-1 dark:focus-visible:ring-offset-ink-900';

/** Where an item of a sample pack opens. */
// eslint-disable-next-line react-refresh/only-export-components
export function packItemPath(w: string, item: PackItem): string | null {
  if (!item.id || item.status === 'failed') return null;
  const x = item.extra ?? {};
  switch (item.kind) {
    case 'data_source':
      return `${w}/datasets/${item.id}`;
    case 'suite':
    case 'pivot':
      return x.data_source_id ? `${w}/datasets/${x.data_source_id}` : `${w}/datasets`;
    case 'project':
      return `${w}/projects/${item.id}`;
    case 'pipeline':
      return x.project_id ? `${w}/projects/${x.project_id}/pipeline-studio/${item.id}` : null;
    case 'prompt':
      return `${w}/prompts`;
    default:
      return null;
  }
}

export function OnboardingCard({ wsId, persona }: { wsId: string; persona: Persona }) {
  const { t, i18n } = useTranslation('onboarding');
  const { canWrite } = useWorkspaceAccess(wsId);
  const personaName = useUiPersonaName(persona);
  const { progress, patch, pack } = usePersonaOnboarding(wsId, persona, canWrite);
  const cfg = PERSONA_ONBOARDING[persona];
  const w = `/workspaces/${wsId}`;
  const byKey = useMemo(() => new Map((progress?.steps ?? []).map((s) => [s.key, s])), [progress]);

  // Read-only members can neither load samples nor create the things the steps ask for.
  if (!canWrite) return null;
  // A failed load shows nothing: the guided start never breaks Home.
  if (!progress) return null;

  const learnLabel = t('card.track', { persona: personaName });
  const trackHref = learnUrl(cfg.track, i18n.language);

  if (progress.dismissed) {
    return (
      <div className="flex justify-end">
        <button
          type="button"
          onClick={() => patch.mutate({ dismissed: false })}
          className={`rounded text-xs font-medium text-accent-700 hover:underline dark:text-accent-400 ${FOCUS}`}
        >
          {t('card.show')}
        </button>
      </div>
    );
  }

  const ctx = { w, refs: progress.refs };
  const packItems = progress.sample_pack?.items ?? [];

  if (progress.complete) {
    return (
      <section className="card flex flex-wrap items-center gap-3" aria-label={t('card.title', { persona: personaName })}>
        <Check className="h-5 w-5 text-accent-600" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('card.complete')}</p>
          <p className="text-xs text-ink-500">{t('card.completeHint')}</p>
        </div>
        <a href={trackHref} target="_blank" rel="noreferrer" className={`inline-flex items-center gap-1 text-sm font-medium text-accent-700 hover:underline dark:text-accent-400 ${FOCUS}`}>
          <GraduationCap size={14} aria-hidden />
          {learnLabel}
        </a>
        <Button variant="ghost" onClick={() => patch.mutate({ dismissed: true })}>
          {t('card.dismiss')}
        </Button>
      </section>
    );
  }

  return (
    <section className="card space-y-3" aria-label={t('card.title', { persona: personaName })}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="inline-flex items-center gap-1 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('card.title', { persona: personaName })}
          <HelpTip id="onboarding.guide" />
        </h2>
        <span className="text-xs tabular-nums text-ink-500 dark:text-ink-400">
          {t('card.progress', { done: progress.done, total: progress.total })}
        </span>
      </div>
      <div
        role="progressbar"
        aria-label={t('card.progressAria')}
        aria-valuemin={0}
        aria-valuemax={progress.total}
        aria-valuenow={progress.done}
        className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
      >
        <div className="h-full bg-accent-600 transition-all" style={{ width: `${(progress.done / Math.max(progress.total, 1)) * 100}%` }} />
      </div>
      <p className="text-xs text-ink-500">{t(`personas.${persona}.intro`)}</p>

      <ol className="space-y-1" aria-label={t('card.listAria')}>
        {cfg.steps.map((s) => {
          const st = byKey.get(s.key);
          const done = st?.done ?? false;
          const skipped = st?.skipped ?? false;
          const isNext = progress.next_step === s.key;
          const Icon = s.icon;
          return (
            <li
              key={s.key}
              className={`flex items-start gap-3 rounded-[9px] px-2 py-1.5 ${isNext ? 'bg-accent-50/60 dark:bg-accent-500/10' : ''}`}
            >
              <span
                data-testid={`persona-step-${s.key}`}
                data-done={done}
                data-skipped={skipped}
                className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border ${
                  done
                    ? 'border-accent-600 bg-accent-600 text-white'
                    : 'border-ink-400 text-ink-500 dark:border-ink-500 dark:text-ink-400'
                }`}
              >
                {done ? <Check className="h-3.5 w-3.5" aria-hidden /> : <Icon className="h-3.5 w-3.5" aria-hidden />}
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1">
                  <Link
                    to={s.to(ctx)}
                    className={`rounded text-sm font-medium hover:underline ${FOCUS} ${
                      done || skipped ? 'text-ink-500 line-through dark:text-ink-400' : 'text-ink-900 dark:text-ink-50'
                    }`}
                  >
                    {t(`personas.${persona}.steps.${s.key}.title` as 'personas.de.steps.source.title')}
                    {done ? <span className="sr-only"> {t('card.doneSr')}</span> : null}
                    {skipped ? <span className="sr-only"> {t('card.skippedSr')}</span> : null}
                  </Link>
                  <HelpTip id={s.help} />
                </div>
                {done || skipped ? null : (
                  <p className="text-xs text-ink-500">{t(`personas.${persona}.steps.${s.key}.hint` as 'personas.de.steps.source.hint')}</p>
                )}
              </div>
              {done ? null : (
                <div className="flex shrink-0 items-center gap-2 text-xs">
                  <a
                    href={learnUrl(s.learn, i18n.language)}
                    target="_blank"
                    rel="noreferrer"
                    className={`inline-flex items-center gap-0.5 rounded font-medium text-accent-700 hover:underline dark:text-accent-400 ${FOCUS}`}
                  >
                    {t('card.learn')}
                    <ExternalLink size={11} aria-hidden />
                    <span className="sr-only"> {t(`personas.${persona}.steps.${s.key}.title` as 'personas.de.steps.source.title')}</span>
                  </a>
                  <button
                    type="button"
                    disabled={patch.isPending}
                    onClick={() => patch.mutate(skipped ? { unskip: [s.key] } : { skip: [s.key] })}
                    className={`rounded text-ink-500 hover:text-ink-900 hover:underline dark:hover:text-ink-50 ${FOCUS}`}
                  >
                    {skipped ? t('card.unskip') : t('card.skip')}
                    <span className="sr-only"> {t(`personas.${persona}.steps.${s.key}.title` as 'personas.de.steps.source.title')}</span>
                  </button>
                </div>
              )}
            </li>
          );
        })}
      </ol>

      <div className="space-y-2 border-t border-[#f1f1f3] pt-3 dark:border-ink-800">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-ink-500">
            <FlaskConical size={12} aria-hidden />
            {t('pack.title')}
            <HelpTip id="onboarding.samplePack" />
          </span>
          <Button
            variant={progress.sample_pack ? 'ghost' : 'primary'}
            icon={Sparkles}
            disabled={pack.isPending}
            onClick={() => pack.mutate()}
          >
            {pack.isPending ? t('pack.loading') : progress.sample_pack ? t('pack.again') : t('pack.load')}
          </Button>
        </div>
        <p className="text-xs text-ink-500">{t(`personas.${persona}.pack`)}</p>
        {pack.error ? (
          <p role="alert" className="text-xs text-danger-600">
            {errorMessage(pack.error)}
          </p>
        ) : null}
        {packItems.length > 0 ? (
          <ul aria-label={t('pack.loaded')} className="space-y-0.5 text-xs">
            {packItems.map((it) => {
              const to = packItemPath(w, it);
              return (
                <li key={`${it.key}:${it.id ?? it.status}`} className="flex flex-wrap items-center gap-2">
                  <span className="text-ink-500">{t(`pack.kind.${it.kind}` as 'pack.kind.project', { defaultValue: it.kind })}</span>
                  <span className="font-medium text-ink-900 dark:text-ink-50">{it.name}</span>
                  <span className={it.status === 'failed' ? 'text-danger-600' : 'text-ink-500'}>
                    {t(`pack.status.${it.status}`)}
                    {it.status === 'failed' && it.code ? `: ${localizeCode(it.code, null, it.code)}` : ''}
                  </span>
                  {to ? (
                    <Link to={to} className={`rounded font-medium text-accent-700 hover:underline dark:text-accent-400 ${FOCUS}`}>
                      {t('pack.open')}
                    </Link>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : null}
        <p className="text-[11px] text-ink-500">{t('pack.note')}</p>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <a href={trackHref} target="_blank" rel="noreferrer" className={`inline-flex items-center gap-1 text-sm font-medium text-accent-700 hover:underline dark:text-accent-400 ${FOCUS}`}>
          <GraduationCap size={14} aria-hidden />
          {learnLabel}
        </a>
        <Button variant="ghost" onClick={() => patch.mutate({ dismissed: true })}>
          {t('card.dismiss')}
        </Button>
      </div>
    </section>
  );
}
