/**
 * A short tour of a page: a quiet offer at the top ("New to this page?"), then a few cards.
 * No new dependency and nothing is dimmed or blocked: the cards sit in a corner and the page
 * stays usable. Finishing or closing remembers it (per person, workspace and persona) so
 * it is not offered again.
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router-dom';
import { Compass, X } from 'lucide-react';
import { usePersonaOnboarding } from '@/components/onboarding/useOnboarding';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { TOURS, type TourId } from '@/onboarding/tours';
import { usePersonas } from '@/state/uiState';

export function PageTour({ id, wsId: wsProp }: { id: TourId; wsId?: string }) {
  const { t } = useTranslation('onboarding');
  const params = useParams<{ wsId?: string; id?: string }>();
  const wsId = wsProp ?? params.wsId ?? params.id;
  const { personas } = usePersonas();
  const persona = personas[0];
  const { canWrite } = useWorkspaceAccess(wsId);
  const { progress, markTour } = usePersonaOnboarding(wsId, persona, canWrite);
  const [open, setOpen] = useState(false);
  const [i, setI] = useState(0);
  const cardRef = useRef<HTMLDivElement>(null);
  const steps = TOURS[id].steps;

  useEffect(() => {
    if (open) cardRef.current?.focus();
  }, [open, i]);

  // Offered only to someone who said what they do, on a page they have not toured yet.
  if (!persona || !progress || !canWrite) return null;
  const seen = progress.tours[id];

  const close = (status: 'done' | 'dismissed') => {
    setOpen(false);
    setI(0);
    markTour(id, status);
  };

  if (!open) {
    if (seen) return null;
    return (
      <div
        role="region"
        aria-label={t('tours.dialog')}
        className="flex flex-wrap items-center gap-2 rounded-[10px] border border-accent-200 bg-accent-50/60 px-3 py-2 text-sm dark:border-accent-500/30 dark:bg-accent-500/10"
      >
        <Compass size={15} className="text-accent-600" aria-hidden />
        <span className="inline-flex flex-1 items-center gap-1 text-ink-800 dark:text-ink-100">
          {t('tours.offer')}
          <HelpTip id="onboarding.tour" />
        </span>
        <Button variant="primary" onClick={() => setOpen(true)}>
          {t('tours.start')}
        </Button>
        <Button variant="ghost" onClick={() => close('dismissed')}>
          {t('tours.later')}
        </Button>
      </div>
    );
  }

  const step = steps[i]!;
  const last = i === steps.length - 1;
  const base = `tours.${id}.steps.${step.id}` as `tours.datasets.steps.what`;
  return (
    <div
      ref={cardRef}
      tabIndex={-1}
      role="dialog"
      aria-modal="false"
      aria-label={t('tours.dialog')}
      onKeyDown={(e) => {
        if (e.key === 'Escape') close('dismissed');
      }}
      className="fixed bottom-4 right-4 z-40 w-[min(22rem,calc(100vw-2rem))] rounded-xl border border-ink-200 bg-white p-4 shadow-lg focus-visible:outline-none dark:border-ink-700 dark:bg-ink-900"
    >
      <div className="flex items-start justify-between gap-2">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-ink-500">
          {t('tours.step', { n: i + 1, total: steps.length })}
        </p>
        <button
          type="button"
          aria-label={t('tours.close')}
          onClick={() => close('dismissed')}
          className="rounded p-0.5 text-ink-500 hover:text-ink-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:hover:text-ink-50"
        >
          <X size={14} aria-hidden />
        </button>
      </div>
      <h3 className="mt-1 text-sm font-semibold text-ink-900 dark:text-ink-50">{t(`${base}.title` as 'tours.datasets.steps.what.title')}</h3>
      <p className="mt-1 text-sm text-ink-600 dark:text-ink-300">{t(`${base}.body` as 'tours.datasets.steps.what.body')}</p>
      <div className="mt-3 flex items-center justify-between gap-2">
        <Button variant="ghost" disabled={i === 0} onClick={() => setI(i - 1)}>
          {t('tours.back')}
        </Button>
        {last ? (
          <Button variant="primary" onClick={() => close('done')}>
            {t('tours.done')}
          </Button>
        ) : (
          <Button variant="primary" onClick={() => setI(i + 1)}>
            {t('tours.next')}
          </Button>
        )}
      </div>
    </div>
  );
}
