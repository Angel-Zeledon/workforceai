/** Two to six models of a run side by side, with the difference to the first. */

import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { automlApi } from '@/api/automl';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { formatBytes, formatDecimal, formatDuration } from '@/i18n/format';

export function ModelCompare({ runId, trialIds, onClose }: { runId: string; trialIds: string[]; onClose: () => void }) {
  const { t } = useTranslation('automl');
  const q = useQuery({
    queryKey: ['automl', 'compare', runId, trialIds],
    queryFn: () => automlApi.compare(runId, trialIds),
  });
  const data = q.data;
  return (
    <Dialog
      open
      onClose={onClose}
      size="xl"
      title={
        <span className="inline-flex items-center gap-1.5">
          {t('compare.title')}
          <HelpTip id={'automl.compare' as HelpId} />
        </span>
      }
    >
      {q.isLoading && <p className="text-[13px]">{t('loading')}</p>}
      {q.error && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(q.error)}
        </p>
      )}
      {data && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[12.5px]" data-testid="compare-table">
            <thead className="text-ink-500 dark:text-ink-400">
              <tr>
                <th className="py-1 pr-3">{t('compare.metric')}</th>
                {data.trials.map((r) => (
                  <th key={r.trial_id} className="py-1 pr-3 font-semibold text-ink-900 dark:text-ink-50">
                    <span data-i18n-ignore>{r.name}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.metrics.map((m) => (
                <tr key={m} className="border-t border-[#f1f1f3] dark:border-ink-800">
                  <th scope="row" className="py-1 pr-3 font-medium">
                    {m}
                  </th>
                  {data.trials.map((r, i) => {
                    const diff = r.diff_to_first[m];
                    const better = diff != null && diff !== 0 && (diff > 0) === (data.higher_is_better[m] ?? true);
                    return (
                      <td key={r.trial_id} className="py-1 pr-3 tabular-nums">
                        {formatDecimal(r.metrics[m])}
                        {i > 0 && diff != null && diff !== 0 && (
                          <span
                            className={`ml-1.5 text-[11.5px] ${
                              better ? 'text-success-700 dark:text-success-400' : 'text-danger-700 dark:text-danger-400'
                            }`}
                          >
                            {diff > 0 ? '+' : ''}
                            {formatDecimal(diff)}
                          </span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
              <Extra label={t('insights.col.train')} cells={data.trials.map((r) => formatDuration(r.train_ms))} />
              <Extra
                label={t('insights.col.latency')}
                cells={data.trials.map((r) => (r.latency_ms_1k == null ? '-' : `${formatDecimal(r.latency_ms_1k, 1)} ms`))}
              />
              <Extra label={t('insights.col.size')} cells={data.trials.map((r) => formatBytes(r.size_bytes))} />
              <Extra
                label={t('compare.overfit')}
                cells={data.trials.map((r) => (r.overfit ? t('compare.yes') : t('compare.no')))}
              />
            </tbody>
          </table>
        </div>
      )}
    </Dialog>
  );
}

function Extra({ label, cells }: { label: string; cells: string[] }) {
  return (
    <tr className="border-t border-[#f1f1f3] dark:border-ink-800">
      <th scope="row" className="py-1 pr-3 font-medium">
        {label}
      </th>
      {cells.map((c, i) => (
        <td key={i} className="py-1 pr-3 tabular-nums">
          {c}
        </td>
      ))}
    </tr>
  );
}
