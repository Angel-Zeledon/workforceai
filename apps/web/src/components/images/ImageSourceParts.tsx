import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Check, ChevronDown, Info, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { imageSourcesApi, type ImageClassInfo, type ImageWarning } from '@/api/imageEndpoints';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Pagination } from '@/components/ui/Pagination';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { formatInteger } from '@/i18n/format';
import { ImageLightbox, type LightboxImage } from './ImageLightbox';
import { ImageThumb } from './ImageThumb';
import { exampleList, sortWarnings, warningHelp, warningSeverity, type WizardStep } from './imageSource.helpers';

// ───────────────────────────────────────────────────────────── step strip

const STEPS = ['upload', 'prepare', 'train'] as const;

export function StepStrip({ step }: { step: WizardStep }) {
  const { t } = useTranslation('images');
  // Index of the step the user is on (the upload is always done).
  const active = step === 'train' ? 2 : 1;
  return (
    <ol aria-label={t('steps.aria')} className="grid gap-2 sm:grid-cols-3">
      {STEPS.map((id, i) => {
        const done = i < active;
        const current = i === active;
        return (
          <li
            key={id}
            aria-current={current ? 'step' : undefined}
            className={`flex items-center gap-2.5 rounded-xl border px-3 py-2.5 text-sm ${
              current
                ? 'border-accent-300 bg-accent-50 text-ink-900 dark:border-accent-500/40 dark:bg-accent-500/10 dark:text-ink-50'
                : 'border-[#ececef] bg-white text-ink-600 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-300'
            }`}
          >
            <span
              aria-hidden
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                done
                  ? 'bg-success-500 text-white'
                  : current
                    ? 'bg-accent-600 text-white'
                    : 'bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-300'
              }`}
            >
              {done ? <Check className="h-3.5 w-3.5" /> : i + 1}
            </span>
            <span className="min-w-0 font-medium">
              {t(`steps.${id}`)}
              {done && <span className="sr-only"> ({t('steps.done')})</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

// ───────────────────────────────────────────────────────────── warnings

type ImagesT = ReturnType<typeof useTranslation<'images'>>['t'];

function warningText(t: ImagesT, w: ImageWarning): string {
  const key = `warnings.${w.code}` as 'warnings.unreadable';
  return t(key, {
    count: w.count,
    n: formatInteger(w.count),
    min: w.min ?? 0,
    ratio: typeof w.ratio === 'number' ? Math.round(w.ratio * 10) / 10 : 0,
    defaultValue: t('warnings.other', { count: w.count, n: formatInteger(w.count) }),
  });
}

export function WarningsPanel({ warnings, ignored }: { warnings: readonly ImageWarning[]; ignored: number }) {
  const { t } = useTranslation('images');
  const sorted = sortWarnings(warnings);
  const attention = sorted.filter((w) => warningSeverity(w) === 'attention').length;
  const [open, setOpen] = useState(attention > 0);
  if (sorted.length === 0 && ignored === 0) {
    return (
      <p className="flex items-center gap-2 text-sm text-success-700 dark:text-success-400" data-testid="no-warnings">
        <Check className="h-4 w-4" aria-hidden />
        {t('warnings.none')}
      </p>
    );
  }
  return (
    <section className="rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
      <button
        type="button"
        aria-expanded={open}
        aria-controls="image-warnings"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between gap-3 px-3.5 py-3 text-left text-sm font-semibold text-ink-900 dark:text-ink-50"
      >
        <span className="flex flex-wrap items-center gap-2">
          <TriangleAlert
            className={`h-4 w-4 ${attention > 0 ? 'text-warn-600 dark:text-warn-400' : 'text-ink-500'}`}
            aria-hidden
          />
          {t('warnings.title', { count: sorted.length + (ignored > 0 ? 1 : 0) })}
          {attention > 0 && <span className="pill-warn">{t('warnings.needAttention', { count: attention })}</span>}
        </span>
        <ChevronDown className={`h-4 w-4 shrink-0 transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden />
      </button>
      <div id="image-warnings" hidden={!open}>
        {open && (
          <ul className="divide-y divide-[#f1f1f3] border-t border-[#f1f1f3] dark:divide-ink-800 dark:border-ink-800">
            {sorted.map((w) => {
              const sev = warningSeverity(w);
              const help = warningHelp(w.code);
              const ex = exampleList(w);
              return (
                <li key={w.code} className="flex gap-2.5 px-3.5 py-2.5 text-sm" data-severity={sev}>
                  {sev === 'attention' ? (
                    <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-warn-600 dark:text-warn-400" aria-hidden />
                  ) : (
                    <Info className="mt-0.5 h-4 w-4 shrink-0 text-ink-400" aria-hidden />
                  )}
                  <div className="min-w-0">
                    <p className="text-ink-800 dark:text-ink-100">
                      <span className="sr-only">
                        {sev === 'attention' ? t('warnings.severityAttention') : t('warnings.severityInfo')}:{' '}
                      </span>
                      {warningText(t, w)}
                      {help && <HelpTip id={help} className="ml-1" />}
                    </p>
                    {ex && (
                      <p className="mt-0.5 break-words text-xs text-ink-500">{t('warnings.examples', { list: ex })}</p>
                    )}
                  </div>
                </li>
              );
            })}
            {ignored > 0 && (
              <li className="flex gap-2.5 px-3.5 py-2.5 text-sm">
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-ink-400" aria-hidden />
                <p className="text-ink-800 dark:text-ink-100">
                  {t('warnings.ignored', { count: ignored, n: formatInteger(ignored) })}
                </p>
              </li>
            )}
          </ul>
        )}
      </div>
    </section>
  );
}

// ───────────────────────────────────────────────────────────── classes

export function ClassGrid({ sourceId, classes }: { sourceId: string; classes: readonly ImageClassInfo[] }) {
  const { t } = useTranslation('images');
  const [light, setLight] = useState<LightboxImage | null>(null);
  const [all, setAll] = useState<string | null>(null);
  return (
    <section aria-label={t('classes.aria')} className="space-y-3">
      <h2 className="h-section">
        <WithHelp id="data.imageClasses">{t('classes.title', { count: classes.length })}</WithHelp>
      </h2>
      <ul className="space-y-3">
        {classes.map((c) => (
          <li
            key={c.label}
            className="rounded-xl border border-[#ececef] bg-white p-3.5 dark:border-ink-800 dark:bg-ink-900"
          >
            <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
              <h3 className="min-w-0 truncate text-sm font-semibold text-ink-900 dark:text-ink-50">
                {c.label}
                <span className="ml-2 font-normal text-ink-500">
                  {t('classes.count', { count: c.count, n: formatInteger(c.count) })}
                </span>
              </h3>
              {c.count > c.preview.length && (
                <Button onClick={() => setAll(c.label)} aria-label={t('classes.showAllAria', { label: c.label })}>
                  {t('classes.showAll')}
                </Button>
              )}
            </div>
            <ul className="grid grid-cols-4 gap-2 sm:grid-cols-8">
              {c.preview.map((sha) => (
                <li key={sha}>
                  <ImageThumb
                    sourceId={sourceId}
                    sha256={sha}
                    alt={c.label}
                    onOpen={() => setLight({ sourceId, sha256: sha, caption: c.label })}
                  />
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
      {all !== null && (
        <ClassDialog sourceId={sourceId} label={all} onClose={() => setAll(null)} onOpenImage={setLight} />
      )}
      <ImageLightbox image={light} onClose={() => setLight(null)} />
    </section>
  );
}

const PAGE = 48;

function ClassDialog({
  sourceId,
  label,
  onClose,
  onOpenImage,
}: {
  sourceId: string;
  label: string;
  onClose: () => void;
  onOpenImage: (i: LightboxImage) => void;
}) {
  const { t } = useTranslation('images');
  const [page, setPage] = useState(0);
  const q = useQuery({
    queryKey: ['image-source', sourceId, 'images', label, page],
    queryFn: () => imageSourcesApi.images(sourceId, { label, offset: page * PAGE, limit: PAGE }),
    placeholderData: (prev) => prev,
  });
  return (
    <Dialog open onClose={onClose} title={t('classes.dialogTitle', { label })} size="xl">
      {q.isError && !q.data ? (
        <RetryErrorCard error={q.error} onRetry={() => void q.refetch()} />
      ) : !q.data ? (
        <p className="text-sm text-ink-500">{t('classes.loading')}</p>
      ) : (
        <div className="space-y-3">
          <ul className="grid grid-cols-3 gap-2 sm:grid-cols-6 lg:grid-cols-8">
            {q.data.items.map((it) => (
              <li key={it.sha256}>
                <ImageThumb
                  sourceId={sourceId}
                  sha256={it.sha256}
                  alt={it.name}
                  onOpen={() => onOpenImage({ sourceId, sha256: it.sha256, caption: `${label} · ${it.name}` })}
                />
              </li>
            ))}
          </ul>
          {q.isError && (
            <p role="alert" className="error">
              {errorMessage(q.error)}
            </p>
          )}
          <Pagination page={page} total={q.data.total} pageSize={PAGE} onPage={setPage} />
        </div>
      )}
    </Dialog>
  );
}
