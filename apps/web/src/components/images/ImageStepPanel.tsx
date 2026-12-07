import { Cpu, GraduationCap, RotateCcw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { ImageFeatures } from '@/api/imageEndpoints';
import { localizeCode } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatFixed, formatInteger } from '@/i18n/format';
import { minutesLeft, type WizardStep } from './imageSource.helpers';

/** The action of the current step: prepare, watch the progress, or train. */
export function ImageStepPanel({
  step,
  features,
  nImages,
  algorithms,
  canWrite,
  available,
  busy,
  error,
  onPrepare,
  onTrain,
}: {
  step: WizardStep;
  features: ImageFeatures | null;
  nImages: number;
  /** Display names of the algorithms that will be ranked. */
  algorithms: readonly string[];
  canWrite: boolean;
  /** Images work on this server. */
  available: boolean;
  busy: boolean;
  /** Message of the last failed click. */
  error: string | null;
  onPrepare: () => void;
  onTrain: () => void;
}) {
  const { t } = useTranslation('images');
  const failed = features?.status === 'failed' ? features : null;
  const failure = failed?.error
    ? (localizeCode(failed.error.code, failed.error, failed.error.message ?? null) ?? t('prepare.failedGeneric'))
    : failed
      ? t('prepare.failedGeneric')
      : null;
  const budget = failed?.error?.code === 'image_embed_time_budget';

  return (
    <section
      aria-live="polite"
      className="space-y-3 rounded-xl border border-[#ececef] bg-white p-4 dark:border-ink-800 dark:bg-ink-900"
    >
      {step === 'prepare' && (
        <>
          <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">
            <WithHelp id="data.imageEmbedding">{t('prepare.title')}</WithHelp>
          </h2>
          <p className="text-sm text-ink-600 dark:text-ink-300">{t('prepare.body', { count: nImages, n: formatInteger(nImages) })}</p>
          {failure && (
            <div role="alert" className="rounded-lg bg-danger-50 px-3 py-2 text-sm text-danger-700 dark:bg-danger-500/15 dark:text-danger-300">
              <p>{failure}</p>
              <p className="mt-1 text-xs">{t('prepare.resumable')}</p>
            </div>
          )}
          {error && <p role="alert" className="error">{error}</p>}
          {canWrite ? (
            <Button
              variant="primary"
              icon={failed ? RotateCcw : Cpu}
              disabled={busy || !available}
              onClick={onPrepare}
            >
              {busy ? t('prepare.starting') : failed ? (budget ? t('prepare.continue') : t('prepare.retry')) : t('prepare.action')}
            </Button>
          ) : (
            <p className="hint">{t('readOnly')}</p>
          )}
        </>
      )}

      {step === 'preparing' && features && <Progress features={features} />}

      {step === 'train' && (
        <>
          <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('train.title')}</h2>
          <p className="text-sm text-ink-600 dark:text-ink-300">
            {features?.seconds != null && features.embedded != null
              ? t('train.readyDetail', {
                  count: features.embedded,
                  n: formatInteger(features.embedded),
                  seconds: formatFixed(features.seconds, 0),
                })
              : t('train.ready')}
          </p>
          {features && (features.skipped ?? 0) > 0 && (
            <p className="hint">{t('train.skipped', { count: features.skipped, n: formatInteger(features.skipped) })}</p>
          )}
          {algorithms.length > 0 && (
            <div>
              <p className="text-xs font-medium text-ink-600 dark:text-ink-300">
                <WithHelp id="data.imageAlgorithms">{t('train.algorithms')}</WithHelp>
              </p>
              <ul className="mt-1.5 flex flex-wrap gap-1.5">
                {algorithms.map((a) => (
                  <li key={a} className="pill-neutral">{a}</li>
                ))}
              </ul>
            </div>
          )}
          {error && <p role="alert" className="error">{error}</p>}
          {canWrite ? (
            <Button variant="primary" icon={GraduationCap} disabled={busy || !available} onClick={onTrain}>
              {busy ? t('train.starting') : t('train.action')}
            </Button>
          ) : (
            <p className="hint">{t('readOnly')}</p>
          )}
        </>
      )}
    </section>
  );
}

function Progress({ features }: { features: ImageFeatures }) {
  const { t } = useTranslation('images');
  const pct = features.total > 0 ? Math.min(100, Math.round((features.done / features.total) * 100)) : 0;
  const mins = minutesLeft(features);
  return (
    <div className="space-y-2">
      <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">
        <WithHelp id="data.imageEmbedding">{t('progress.title')}</WithHelp>
      </h2>
      <div
        role="progressbar"
        aria-label={t('progress.aria')}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        className="h-2 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
      >
        <div className="h-full bg-accent-600 transition-all" style={{ width: `${pct}%` }} />
      </div>
      <p className="text-sm text-ink-700 dark:text-ink-200" data-testid="progress-count">
        {features.status === 'queued'
          ? t('progress.queued')
          : t('progress.count', { done: formatInteger(features.done), total: formatInteger(features.total) })}
      </p>
      {features.images_per_s != null && features.images_per_s > 0 && (
        <p className="hint">{t('progress.speed', { rate: formatFixed(features.images_per_s, 1) })}</p>
      )}
      {mins != null && <p className="hint">{t('progress.eta', { count: mins })}</p>}
      <p className="hint">{t('progress.stay')}</p>
    </div>
  );
}
