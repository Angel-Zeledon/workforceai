/**
 * Human review of labeling / extraction results.
 *
 * Shows the rows a person should check (every Low row and a random sample of the rest), lets
 * them confirm or correct each one, and states how often each confidence level was right in the
 * rows reviewed so far. That observed accuracy is the only "how sure" figure we show.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Download } from 'lucide-react';
import { extractApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { ExtractCalibration, ExtractJob, ReviewItem, ReviewQueue } from '@/api/extractTypes';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { bandSummary } from './labelExtract.helpers';
import { BandBadge, Reasons } from './ExtractBand';

export function CalibrationSummary({ calibration }: { calibration: ExtractCalibration }) {
  const { t } = useTranslation('data');
  return (
    <ul className="space-y-1 text-sm" aria-label={t('extract.calTitle')}>
      {(['high', 'medium', 'low'] as const).map((band) => {
        const s = bandSummary(calibration.bands[band]);
        const name = t(`extract.band.${band}`);
        return (
          <li key={band} className="flex flex-wrap items-center gap-2">
            <BandBadge band={band} />
            <span>
              {s
                ? t('extract.calSentence', { band: name, pct: s.pct, n: s.reviewed, low: s.low, high: s.high })
                : t('extract.calNone', { band: name })}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function ReviewRow({
  item,
  queue,
  onSave,
  busy,
}: {
  item: ReviewItem;
  queue: ReviewQueue;
  onSave: (verdict: 'correct' | 'incorrect', values?: Record<string, string | number | null>) => void;
  busy: boolean;
}) {
  const { t } = useTranslation('data');
  const [wrong, setWrong] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const classify = queue.mode === 'classify';
  const shown = Object.entries(item.values)
    .map(([k, v]) => (classify ? String(v ?? '') : `${k}: ${v ?? '-'}`))
    .join(', ');
  return (
    <li className="space-y-1 py-2 text-sm">
      <div className="flex flex-wrap items-center gap-2 text-xs text-ink-500">
        <span className="tabular-nums">{`#${item.row}`}</span>
        <BandBadge band={item.band} />
        <span>{t(`extract.kind.${item.kind}`)}</span>
        <Reasons reasons={item.reasons} />
      </div>
      <p className="whitespace-pre-wrap break-words">{item.text ?? t('extract.reviewNoText')}</p>
      <p className="font-medium">{item.undetermined && Object.values(item.values).every((v) => v === null)
          ? t('extract.undetermined')
          : shown}</p>
      {!wrong ? (
        <div className="flex gap-2">
          <button type="button" className="btn-primary !py-1 text-xs" disabled={busy} onClick={() => onSave('correct')}>
            {t('extract.reviewCorrect')}
          </button>
          <button type="button" className="btn-secondary !py-1 text-xs" disabled={busy} onClick={() => setWrong(true)}>
            {t('extract.reviewWrong')}
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap items-end gap-2">
          {classify ? (
            <Select
              aria-label={t('extract.reviewPick')}
              className="w-56"
              value={draft.label ?? ''}
              onChange={(v) => setDraft({ label: v })}
              options={[
                { value: '', label: t('extract.reviewNone') },
                ...queue.labels.map((l) => ({ value: l, label: l })),
              ]}
            />
          ) : (
            queue.fields.map((f) => (
              <input
                key={f.name}
                aria-label={f.name}
                className="input w-40"
                placeholder={f.name}
                value={draft[f.name] ?? ''}
                onChange={(e) => setDraft((d) => ({ ...d, [f.name]: e.target.value }))}
              />
            ))
          )}
          <button
            type="button"
            className="btn-primary !py-1 text-xs"
            disabled={busy}
            onClick={() =>
              onSave(
                'incorrect',
                Object.fromEntries(Object.entries(draft).map(([k, v]) => [k, v.trim() === '' ? null : v.trim()])),
              )
            }
          >
            {t('extract.reviewSave')}
          </button>
          <button type="button" className="btn-ghost !py-1 text-xs" onClick={() => setWrong(false)}>
            {t('extract.reviewClose')}
          </button>
        </div>
      )}
    </li>
  );
}

export function ExtractReviewPanel({ job }: { job: ExtractJob }) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const key = ['extract-review', job.id];
  const queue = useQuery({ queryKey: key, queryFn: () => extractApi.reviewQueue(job.id), retry: false });
  const save = useMutation({
    mutationFn: (a: { row: number; verdict: 'correct' | 'incorrect'; values?: Record<string, string | number | null> }) =>
      extractApi.reviewRow(job.id, a.row, a.verdict, a.values),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: key });
      void qc.invalidateQueries({ queryKey: ['extract-job', job.id] });
    },
  });
  const download = useMutation({ mutationFn: () => extractApi.exportCsv(job.id, 'labeled.csv') });
  const error = queue.error ?? save.error ?? download.error;
  const q = queue.data;
  return (
    <Card
      header={
        <>
          <span>{t('extract.reviewTitle')}</span>
          <HelpTip id="data.extractReview" />
        </>
      }
    >
      <p className="mb-3 text-sm text-ink-600 dark:text-ink-300">{t('extract.reviewIntro')}</p>
      {error && (
        <p role="alert" className="mb-2 text-sm text-red-600 dark:text-red-400">
          {errorMessage(error)}
        </p>
      )}
      {q && (
        <>
          <p className="mb-2 text-xs text-ink-500">
            {t('extract.reviewProgress', { done: q.pool_reviewed, total: q.pool_total, low: q.pool_low })}
          </p>
          <CalibrationSummary calibration={q.calibration} />
          {q.items.length === 0 ? (
            <p className="mt-3 text-sm text-ink-500">{t('extract.reviewEmpty')}</p>
          ) : (
            <ul className="mt-3 divide-y divide-ink-100 dark:divide-ink-800">
              {q.items.map((item) => (
                <ReviewRow
                  key={item.row}
                  item={item}
                  queue={q}
                  busy={save.isPending}
                  onSave={(verdict, values) => save.mutate({ row: item.row, verdict, values })}
                />
              ))}
            </ul>
          )}
        </>
      )}
      <div className="mt-3 flex items-center gap-2">
        <button type="button" className="btn-secondary" disabled={download.isPending} onClick={() => download.mutate()}>
          <Download className="h-4 w-4" aria-hidden /> {t('extract.export')}
        </button>
        <span className="text-xs text-ink-500">{t('extract.exportDone')}</span>
      </div>
    </Card>
  );
}
