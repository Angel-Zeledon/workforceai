/** Datasets page: the latest result of every validation suite of the workspace, failing ones first. */
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ListChecks } from 'lucide-react';
import { restGapsApi, type ValidationSummary } from '@/api/restGaps';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';

type Key = keyof ValidationSummary['counts'];
const KEYS: Key[] = ['pass', 'warn', 'fail', 'error', 'never'];
const TONE: Record<Key, ChipTone> = { pass: 'success', warn: 'warn', fail: 'danger', error: 'danger', never: 'neutral' };
const ORDER: Record<string, number> = { fail: 0, error: 1, warn: 2, never: 3, pass: 4 };

export function DataQualityOverviewCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('restgaps');
  const q = useQuery({
    queryKey: ['validation', 'summary', wsId],
    queryFn: () => restGapsApi.validationSummary(wsId),
    retry: false,
  });
  // Nothing to say while loading, on an error, or when no suite exists: the page keeps its own empty state.
  if (!q.data || q.data.suites.length === 0) return null;
  const d = q.data;
  const attention = d.suites
    .filter((s) => ['fail', 'error', 'warn'].includes(s.last_run?.status ?? 'never'))
    .sort((a, b) => ORDER[a.last_run?.status ?? 'never'] - ORDER[b.last_run?.status ?? 'never']);
  const u = d.usage;
  return (
    <Card
      header={
        <>
          <ListChecks className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="platform.validationOverview">{t('quality.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-3 text-sm text-ink-700 dark:text-ink-200" data-testid="data-quality-overview">
        <p>{t('quality.lead')}</p>
        <div className="flex flex-wrap gap-2">
          {KEYS.map((k) => (
            <StatusChip key={k} tone={TONE[k]}>
              {t(`quality.${k}`)}: {formatInteger(d.counts[k])}
            </StatusChip>
          ))}
        </div>
        {attention.length > 0 ? (
          <div>
            <p className="flex items-center gap-1 text-xs font-medium text-ink-500 dark:text-ink-400">
              {t('quality.attention')}
              <HelpTip id="platform.validationOverview" />
            </p>
            <ul className="mt-1 space-y-1">
              {attention.map((s) => (
                <li key={s.id} className="flex flex-wrap items-center gap-2">
                  <StatusChip tone={TONE[(s.last_run?.status ?? 'never') as Key]}>
                    {t(`quality.${s.last_run?.status ?? 'never'}`)}
                  </StatusChip>
                  <span className="font-medium">{s.name}</span>
                  <span className="text-ink-500 dark:text-ink-400">{s.data_source_name ?? ''}</span>
                  {s.quarantined_open > 0 ? (
                    <span className="text-xs">{t('quality.quarantined', { n: formatInteger(s.quarantined_open) })}</span>
                  ) : null}
                  <Link
                    className="text-accent-700 hover:underline dark:text-accent-300"
                    to={`/workspaces/${wsId}/datasets/${s.data_source_id}/profile`}
                  >
                    {t('quality.open')}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        <p className="text-xs text-ink-500 dark:text-ink-400">
          {u.suites_max != null || u.runs_per_day_max != null
            ? t('quality.usageMax', {
                suites: formatInteger(u.suites),
                max: u.suites_max != null ? formatInteger(u.suites_max) : '-',
                runs: formatInteger(u.runs_today),
                runsMax: u.runs_per_day_max != null ? formatInteger(u.runs_per_day_max) : '-',
              })
            : t('quality.usage', { suites: formatInteger(u.suites), runs: formatInteger(u.runs_today) })}
        </p>
      </div>
    </Card>
  );
}
