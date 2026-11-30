/** A model's charts inside the ranking: pick a kind, see it without leaving Results. */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Select } from '@/components/ui/Select';
import { chartKindsFor } from './chartKinds';
import { TrialChart } from './TrialChart';
import { useKindTitle } from './useKindTitle';

export function TrialQuickCharts({
  runId,
  trialId,
  task,
  name,
  href,
}: {
  runId: string;
  trialId: string;
  task: string | undefined;
  name: string;
  href: string;
}) {
  const { t } = useTranslation('runs');
  const kindTitle = useKindTitle();
  const kinds = chartKindsFor(task);
  const [kind, setKind] = useState(kinds[0] ?? '');
  if (!kind) return <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('charts.noKinds')}</p>;
  return (
    <div className="space-y-2" data-testid="quick-charts">
      <div className="flex flex-wrap items-center gap-2">
        <Select
          aria-label={t('charts.quickAria', { model: name })}
          className="w-full sm:w-64"
          value={kind}
          onChange={setKind}
          options={kinds.map((k) => ({ value: k, label: kindTitle(k) }))}
        />
        <Link
          to={href}
          className="text-[12.5px] font-medium text-accent-700 hover:underline dark:text-accent-300 sm:ml-auto"
        >
          {t('charts.openModel', { model: name })}
        </Link>
      </div>
      <div className="max-w-3xl">
        <TrialChart key={kind} runId={runId} trialId={trialId} kind={kind} model={name} height={320} />
      </div>
    </div>
  );
}
