/** Says that unsaved edits were brought back (or wait on another version), with Discard. */
import { History } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import { formatDateTime } from '@/i18n/format';

const BOX =
  'flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-[12px] border border-accent-200 bg-accent-50/60 px-3.5 py-2.5 text-[13px] text-ink-800 dark:border-accent-900 dark:bg-accent-950/30 dark:text-ink-100';

export function RestoredDraftBanner({
  at,
  version,
  newest,
  onDiscard,
}: {
  at: number;
  version: number;
  /** Newest saved version of the pipeline. */
  newest: number;
  onDiscard: () => void;
}) {
  const { t } = useTranslation('studio');
  return (
    <div role="status" data-testid="draft-restored" className={BOX}>
      <span className="flex min-w-0 items-start gap-2">
        <History aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" />
        <span>
          <span className="font-semibold">{t('draft.restored')}</span>{' '}
          <span className="text-ink-600 dark:text-ink-300">
            {t('draft.from', { date: formatDateTime(new Date(at).toISOString()) })}
          </span>
          {newest > version && (
            <details className="mt-1 text-[12.5px] text-ink-600 dark:text-ink-300">
              <summary className="cursor-pointer select-none">{t('draft.details')}</summary>
              <span className="mt-1 block">{t('draft.newerSaved', { version, newest })}</span>
            </details>
          )}
        </span>
      </span>
      <Button onClick={onDiscard}>{t('draft.discard')}</Button>
    </div>
  );
}

/** Another tab (or window) of this browser changed the same pipeline: say so before one overwrites the other. */
export function OtherTabBanner({
  canLoad,
  onLoad,
  onKeep,
}: {
  /** The other tab left edits that can be brought here. */
  canLoad: boolean;
  onLoad: () => void;
  onKeep: () => void;
}) {
  const { t } = useTranslation('studio');
  return (
    <div role="alert" data-testid="draft-other-tab" className={BOX}>
      <span className="flex min-w-0 items-start gap-2">
        <History aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" />
        <span>
          <span className="font-semibold">{t('draft.otherTab')}</span>{' '}
          <span className="text-ink-600 dark:text-ink-300">
            {canLoad ? t('draft.otherTabBody') : t('draft.otherTabGone')}
          </span>
        </span>
      </span>
      <span className="flex flex-wrap gap-2">
        {canLoad && <Button onClick={onLoad}>{t('draft.otherTabLoad')}</Button>}
        <Button variant="ghost" onClick={onKeep}>
          {t('draft.otherTabKeep')}
        </Button>
      </span>
    </div>
  );
}

export function OtherDraftBanner({
  at,
  version,
  onOpen,
  onDiscard,
}: {
  at: number;
  version: number;
  onOpen: () => void;
  onDiscard: () => void;
}) {
  const { t } = useTranslation('studio');
  return (
    <div role="status" data-testid="draft-other" className={BOX}>
      <span className="flex min-w-0 items-start gap-2">
        <History aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" />
        <span>
          {t('draft.other', { version, date: formatDateTime(new Date(at).toISOString()) })}
        </span>
      </span>
      <span className="flex flex-wrap gap-2">
        <Button onClick={onOpen}>{t('draft.openOther')}</Button>
        <Button variant="ghost" onClick={onDiscard}>
          {t('draft.discard')}
        </Button>
      </span>
    </div>
  );
}
