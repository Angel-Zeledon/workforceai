import { useId, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { textResultsApi, type TextResults, type TextSample } from '@/api/textEndpoints';
import { biggestMistake, cellShare, cellStyle } from '@/components/images/ImageResultsPanel';
import { WithHelp } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { formatInteger, formatPercent } from '@/i18n/format';
import { prepNotes } from './text.helpers';

export interface TrialChoice {
  id: string;
  label: string;
}

/** "Text" tab of a text run: accuracy, confusion matrix, sample predictions with their top classes. */
export function TextResultsPanel({
  runId,
  trials,
  defaultTrialId,
}: {
  runId: string;
  trials: readonly TrialChoice[];
  defaultTrialId: string | undefined;
}) {
  const { t } = useTranslation('text');
  const selectId = useId();
  const [picked, setPicked] = useState<string | null>(null);
  const trialId = picked && trials.some((x) => x.id === picked) ? picked : (defaultTrialId ?? trials[0]?.id ?? null);
  const q = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'text-results'],
    queryFn: () => textResultsApi.get(runId, trialId as string),
    enabled: !!trialId,
    staleTime: 5 * 60 * 1000,
  });
  if (!trialId) return <p className="text-sm text-ink-500">{t('results.noModel')}</p>;
  return (
    <div className="space-y-5">
      {trials.length > 1 && (
        <div className="max-w-sm">
          <label htmlFor={selectId} className="field">
            {t('results.model')}
          </label>
          <Select
            id={selectId}
            value={trialId}
            onChange={setPicked}
            options={trials.map((x) => ({ value: x.id, label: x.label }))}
          />
        </div>
      )}
      {q.isPending ? (
        <p className="text-sm text-ink-500" role="status">{t('results.loading')}</p>
      ) : q.isError ? (
        <RetryErrorCard title={t('results.errorTitle')} error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <TextResultsView data={q.data} />
      )}
    </div>
  );
}

export function TextResultsView({ data }: { data: TextResults }) {
  const { t } = useTranslation('text');
  const worst = biggestMistake(data);
  const notes = prepNotes(data.prep);
  return (
    <div className="space-y-5">
      <section className="space-y-2">
        <h2 className="h-section">
          <WithHelp id="data.textTopClasses">{t('results.samplesTitle')}</WithHelp>
        </h2>
        <p className="text-xs text-ink-500">{t('results.samplesHow')}</p>
        {!data.source_available && (
          <p role="status" className="rounded-xl bg-ink-50 px-3.5 py-2.5 text-sm text-ink-600 dark:bg-ink-900 dark:text-ink-300">
            {t('results.sourceGone')}
          </p>
        )}
        <ul className="space-y-2" data-testid="text-samples">
          {data.samples.map((s, i) => (
            <SampleRow key={i} s={s} />
          ))}
        </ul>
      </section>

      <section className="space-y-2">
        <h2 className="h-section">{t('results.matrixTitle')}</h2>
        <p className="text-sm text-ink-600 dark:text-ink-300">
          {t('results.summary', { accuracy: formatPercent(data.accuracy, 1), rows: formatInteger(data.rows) })}
        </p>
        <p className="sr-only" data-testid="text-matrix-summary">
          {worst
            ? t('results.matrixText', { actual: worst.actual, predicted: worst.predicted, count: worst.count })
            : t('results.matrixTextClean')}
        </p>
        <div className="overflow-x-auto rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
          <table className="w-full min-w-max border-collapse text-xs">
            <caption className="sr-only">{t('results.matrixCaption')}</caption>
            <thead>
              <tr>
                <th scope="col" className="px-2 py-2 text-left font-medium text-ink-500">
                  <span className="block">{t('results.actualDown')}</span>
                  <span className="block">{t('results.predictedAcross')}</span>
                </th>
                {data.classes.map((c) => (
                  <th key={c} scope="col" className="max-w-[8rem] truncate px-2 py-2 text-center font-medium" title={c}>
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.matrix.map((row, i) => {
                const total = row.reduce((a, b) => a + b, 0);
                return (
                  <tr key={data.classes[i]} className="border-t border-[#f1f1f3] dark:border-ink-800">
                    <th scope="row" className="max-w-[10rem] truncate px-2 py-1.5 text-left font-medium" title={data.classes[i]}>
                      {data.classes[i]}
                    </th>
                    {row.map((n, j) => (
                      <td key={data.classes[j]} className="p-0.5 text-center">
                        <span
                          style={cellStyle(cellShare(n, total), i === j)}
                          className={`flex h-9 min-w-[2.5rem] items-center justify-center rounded-md tabular-nums ${n === 0 ? 'text-ink-300 dark:text-ink-600' : ''}`}
                        >
                          {formatInteger(n)}
                        </span>
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {notes.length > 0 && (
        <section className="space-y-1">
          <h2 className="h-section">{t('results.notesTitle')}</h2>
          <ul className="space-y-0.5 text-sm text-ink-600 dark:text-ink-300" data-testid="text-results-notes">
            {notes.map((n) => (
              <li key={n.key}>{t(`notes.${n.key}`, { count: n.count, n: formatInteger(n.count), max: data.prep?.max_chars ?? 0 })}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function SampleRow({ s }: { s: TextSample }) {
  const { t } = useTranslation('text');
  return (
    <li
      className={`rounded-xl border px-3.5 py-2.5 text-sm ${
        s.correct
          ? 'border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900'
          : 'border-danger-200 bg-danger-50/50 dark:border-danger-500/30 dark:bg-danger-500/10'
      }`}
    >
      <p className="break-words text-ink-800 dark:text-ink-100" data-i18n-ignore>
        {s.text ?? <span className="text-ink-400">{t('results.noExcerpt')}</span>}
      </p>
      <p className="mt-1 text-xs text-ink-500">
        {s.correct ? t('results.right', { actual: s.actual }) : t('results.wrong', { actual: s.actual, predicted: s.predicted })}
      </p>
      <ul className="mt-1.5 flex flex-wrap gap-1.5">
        {s.top.map((c) => (
          <li key={c.label} className="pill-neutral tabular-nums" data-i18n-ignore>
            {c.label} {formatPercent(c.p, 0)}
          </li>
        ))}
      </ul>
    </li>
  );
}
