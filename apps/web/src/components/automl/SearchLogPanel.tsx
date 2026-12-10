/** What the AutoML search tried, by stage, and why each candidate stopped where it did. */

import { useQuery } from '@tanstack/react-query';
import { ListTree } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { automlApi, type LogEntry } from '@/api/automl';
import { Card } from '@/components/ui/Card';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { formatDecimal, formatDuration, formatInteger, formatPercent } from '@/i18n/format';

export function SearchLogPanel({ runId }: { runId: string }) {
  const { t } = useTranslation('automl');
  const tt = (t as unknown) as (key: string, options?: Record<string, unknown>) => string;
  const [open, setOpen] = useState(false);
  const q = useQuery({
    queryKey: ['automl', 'log', runId],
    queryFn: () => automlApi.log(runId),
    enabled: open,
  });
  const log = q.data;
  const stages = log ? [...new Set(log.entries.map((e) => e.stage))].sort() : [];
  return (
    <Card
      header={
        <>
          <ListTree className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <span className="inline-flex items-center gap-1.5">
            {t('log.title')}
            <HelpTip id={'automl.searchLog' as HelpId} />
          </span>
          <button
            type="button"
            className="btn-ghost ml-auto text-[12.5px]"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? t('log.hide') : t('log.show')}
          </button>
        </>
      }
    >
      {!open && <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('log.closed')}</p>}
      {open && q.isLoading && <p className="text-[13px]">{t('loading')}</p>}
      {open && log && (
        <div className="space-y-3 text-[12.5px]" data-testid="search-log">
          <p className="text-ink-600 dark:text-ink-300">
            {t('log.summary', {
              mode: tt(`mode.${log.settings?.mode ?? 'manual'}.name`),
              stages: log.settings?.stages ?? 1,
              minutes: log.budget_used_minutes == null ? '-' : formatDecimal(log.budget_used_minutes, 1),
            })}
          </p>
          {log.settings?.capped_by_account && Object.keys(log.settings.capped_by_account).length > 0 && (
            <p data-testid="log-capped" className="text-ink-600 dark:text-ink-300">
              {t('log.capped', {
                models: formatInteger(log.settings.capped_by_account.max_models ?? log.settings.max_models),
                minutes: formatInteger(log.settings.capped_by_account.max_minutes ?? log.settings.max_minutes),
              })}
            </p>
          )}
          {stages.map((s) => (
            <div key={s}>
              <h4 className="mb-1 font-semibold text-ink-900 dark:text-ink-50">{t('log.stage', { n: s })}</h4>
              <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
                {log.entries
                  .filter((e) => e.stage === s)
                  .map((e, i) => (
                    <LogRow key={`${e.trial_id ?? e.model_id}-${i}`} e={e} />
                  ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function LogRow({ e }: { e: LogEntry }) {
  const { t } = useTranslation('automl');
  const tt = (t as unknown) as (key: string, options?: Record<string, unknown>) => string;
  return (
    <li className="flex flex-wrap items-baseline gap-x-3 py-1">
      <span className="min-w-[8rem] font-medium" data-i18n-ignore>
        {e.name}
      </span>
      <span className="tabular-nums">{formatDecimal(e.score)}</span>
      <span className="text-ink-500 dark:text-ink-400">{formatDuration(e.duration_ms)}</span>
      {e.sample != null && <span className="text-ink-500 dark:text-ink-400">{formatPercent(e.sample, 0)}</span>}
      <span className="ml-auto text-ink-600 dark:text-ink-300">
        {tt(`log.decision.${e.decision ?? e.status}`, { defaultValue: t('log.decision.other') })}
      </span>
    </li>
  );
}
