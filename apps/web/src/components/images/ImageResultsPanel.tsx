import { useId, useMemo, useState, type CSSProperties } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ImageOff } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { imageResultsApi, type ImageCell, type ImageExample, type ImageResults } from '@/api/imageEndpoints';
import { Select } from '@/components/ui/Select';
import { WithHelp } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { formatInteger, formatPercent } from '@/i18n/format';
import { ImageLightbox, type LightboxImage } from './ImageLightbox';
import { ImageThumb } from './ImageThumb';

// ───────────────────────────────────────────────────────────── helpers

/** Share of an actual class that landed in a cell (0 to 1). */
// eslint-disable-next-line react-refresh/only-export-components
export function cellShare(count: number, rowTotal: number): number {
  return rowTotal > 0 ? Math.min(1, count / rowTotal) : 0;
}

/** Shade of a cell: blue on the diagonal (right), red off it (mistakes), darker = bigger share. */
// eslint-disable-next-line react-refresh/only-export-components
export function cellStyle(share: number, diagonal: boolean): CSSProperties {
  if (share <= 0) return {};
  const rgb = diagonal ? '37, 99, 235' : '220, 38, 38';
  return {
    backgroundColor: `rgba(${rgb}, ${(0.1 + 0.8 * share).toFixed(2)})`,
    color: share > 0.45 ? '#ffffff' : undefined,
  };
}

/** The mistake seen most often, for the text alternative. */
// eslint-disable-next-line react-refresh/only-export-components
export function biggestMistake(r: Pick<ImageResults, 'classes' | 'matrix'>): { actual: string; predicted: string; count: number } | null {
  let best: { actual: string; predicted: string; count: number } | null = null;
  for (let i = 0; i < r.matrix.length; i++) {
    const row = r.matrix[i] ?? [];
    for (let j = 0; j < row.length; j++) {
      const n = row[j] ?? 0;
      if (i !== j && n > 0 && (best === null || n > best.count)) {
        best = { actual: r.classes[i] ?? String(i), predicted: r.classes[j] ?? String(j), count: n };
      }
    }
  }
  return best;
}

// ───────────────────────────────────────────────────────────── panel

export interface TrialChoice {
  id: string;
  label: string;
}

/** "Images" tab of an image run: confusion matrix with the photos behind each mistake. */
export function ImageResultsPanel({
  runId,
  trials,
  defaultTrialId,
}: {
  runId: string;
  trials: readonly TrialChoice[];
  defaultTrialId: string | undefined;
}) {
  const { t } = useTranslation('images');
  const selectId = useId();
  const [picked, setPicked] = useState<string | null>(null);
  const trialId = picked && trials.some((x) => x.id === picked) ? picked : (defaultTrialId ?? trials[0]?.id ?? null);

  const q = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'image-results'],
    queryFn: () => imageResultsApi.get(runId, trialId as string),
    enabled: !!trialId,
    staleTime: 5 * 60 * 1000,
  });

  if (!trialId) {
    return <p className="text-sm text-ink-500">{t('results.noModel')}</p>;
  }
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
        <p className="text-sm text-ink-500" role="status">
          {t('results.loading')}
        </p>
      ) : q.isError ? (
        <RetryErrorCard title={t('results.errorTitle')} error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <ImageResultsView data={q.data} />
      )}
    </div>
  );
}

function ImageResultsView({ data }: { data: ImageResults }) {
  const { t } = useTranslation('images');
  const [selected, setSelected] = useState<{ actual: string; predicted: string } | null>(null);
  const [light, setLight] = useState<LightboxImage | null>(null);
  const worst = useMemo(() => biggestMistake(data), [data]);
  const cell: ImageCell | undefined = selected
    ? data.cells.find((c) => c.actual === selected.actual && c.predicted === selected.predicted)
    : undefined;
  const sourceId = data.source_available ? data.source_id : null;
  const open = (e: ImageExample) =>
    sourceId &&
    setLight({
      sourceId,
      sha256: e.sha256,
      caption: t('results.exampleCaption', { predicted: e.predicted, actual: e.actual, confidence: formatPercent(e.confidence, 0) }),
    });

  return (
    <div className="space-y-5">
      <section className="space-y-2">
        <h2 className="h-section">
          <WithHelp id="runs.imageMatrix">{t('results.matrixTitle')}</WithHelp>
        </h2>
        <p className="text-sm text-ink-600 dark:text-ink-300">
          {t('results.summary', { accuracy: formatPercent(data.accuracy, 1), rows: formatInteger(data.rows) })}
        </p>
        <p className="text-xs text-ink-500">{t('results.matrixHow')}</p>
        <p className="sr-only" data-testid="matrix-summary">
          {worst
            ? t('results.matrixText', {
                accuracy: formatPercent(data.accuracy, 1),
                rows: formatInteger(data.rows),
                actual: worst.actual,
                predicted: worst.predicted,
                count: worst.count,
              })
            : t('results.matrixTextClean', { accuracy: formatPercent(data.accuracy, 1), rows: formatInteger(data.rows) })}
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
                  <th key={c} scope="col" className="max-w-[8rem] truncate px-2 py-2 text-center font-medium text-ink-700 dark:text-ink-200" title={c}>
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.matrix.map((row, i) => {
                const actual = data.classes[i] ?? String(i);
                const total = row.reduce((a, b) => a + b, 0);
                return (
                  <tr key={actual} className="border-t border-[#f1f1f3] dark:border-ink-800">
                    <th scope="row" className="max-w-[10rem] truncate px-2 py-1.5 text-left font-medium text-ink-700 dark:text-ink-200" title={actual}>
                      {actual}
                    </th>
                    {row.map((n, j) => {
                      const predicted = data.classes[j] ?? String(j);
                      const diag = i === j;
                      const hasExamples = !diag && data.cells.some((c) => c.actual === actual && c.predicted === predicted);
                      const isSel = selected?.actual === actual && selected.predicted === predicted;
                      const style = cellStyle(cellShare(n, total), diag);
                      return (
                        <td key={predicted} className="p-0.5 text-center">
                          {hasExamples ? (
                            <button
                              type="button"
                              style={style}
                              aria-pressed={isSel}
                              aria-label={t('results.cellAria', { actual, predicted, count: n })}
                              onClick={() => setSelected(isSel ? null : { actual, predicted })}
                              className={`h-9 w-full min-w-[2.5rem] rounded-md font-medium tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
                                isSel ? 'ring-2 ring-ink-900 dark:ring-ink-50' : ''
                              }`}
                            >
                              {formatInteger(n)}
                            </button>
                          ) : (
                            <span
                              style={style}
                              className={`flex h-9 min-w-[2.5rem] items-center justify-center rounded-md tabular-nums ${n === 0 ? 'text-ink-300 dark:text-ink-600' : ''}`}
                            >
                              {formatInteger(n)}
                            </span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {!data.source_available && (
        <p role="status" className="flex items-start gap-2 rounded-xl bg-ink-50 px-3.5 py-2.5 text-sm text-ink-600 dark:bg-ink-900 dark:text-ink-300">
          <ImageOff className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {t('results.sourceGone')}
        </p>
      )}

      {selected && (
        <section aria-live="polite" className="space-y-2" data-testid="cell-examples">
          <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">
            {t('results.cellTitle', { actual: selected.actual, predicted: selected.predicted })}
          </h3>
          {cell ? (
            <>
              <p className="text-xs text-ink-500">{t('results.cellCount', { count: cell.count, shown: cell.examples.length })}</p>
              <ExampleList examples={cell.examples} sourceId={sourceId} onOpen={open} />
            </>
          ) : (
            <p className="text-sm text-ink-500">{t('results.cellNone')}</p>
          )}
        </section>
      )}

      <section className="space-y-2">
        <h2 className="h-section">
          <WithHelp id="runs.imageMistakes">{t('results.topTitle')}</WithHelp>
        </h2>
        {data.top_mistakes.length === 0 ? (
          <p className="text-sm text-ink-500">{t('results.noMistakes')}</p>
        ) : (
          <ExampleList examples={data.top_mistakes} sourceId={sourceId} onOpen={open} />
        )}
      </section>
      <ImageLightbox image={light} onClose={() => setLight(null)} />
    </div>
  );
}

function ExampleList({
  examples,
  sourceId,
  onOpen,
}: {
  examples: readonly ImageExample[];
  sourceId: string | null;
  onOpen: (e: ImageExample) => void;
}) {
  const { t } = useTranslation('images');
  return (
    <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {examples.map((e, i) => {
        const text = t('results.example', { predicted: e.predicted, actual: e.actual, confidence: formatPercent(e.confidence, 0) });
        return (
          <li key={`${e.sha256}-${i}`} className="space-y-1.5">
            {sourceId && (
              <ImageThumb sourceId={sourceId} sha256={e.sha256} size={160} alt={text} onOpen={() => onOpen(e)} />
            )}
            <p className="text-xs leading-snug text-ink-700 dark:text-ink-200">{text}</p>
          </li>
        );
      })}
    </ul>
  );
}
