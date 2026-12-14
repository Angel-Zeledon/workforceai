/** What a check on new data needs: minimum rows per kind of model, the margin of the verdict, the row cap. */

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { backtestApi } from '@/api/backtest';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDecimal, formatInteger } from '@/i18n/format';

export function BacktestLimits() {
  const { t } = useTranslation('monitoring');
  const tx = t as unknown as (key: string, o?: Record<string, unknown>) => string;
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ['backtest', 'limits'], queryFn: () => backtestApi.limits(), enabled: open, retry: false });
  const d = q.data;
  return (
    <div className="text-[12.5px]" data-testid="backtest-limits">
      <div className="flex items-center gap-1">
        <button
          type="button"
          className="text-accent-600 underline dark:text-accent-400"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          {t('backtest.limits.toggle')}
        </button>
        <HelpTip id="data.backtestLimits" />
      </div>
      {open && d ? (
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          {Object.entries(d.min_rows).map(([task, n]) => (
            <li key={task}>
              {tx('backtest.limits.minRows', { task: tx(`backtest.limits.tasks.${task}`), rows: formatInteger(n) })}
            </li>
          ))}
          <li>{t('backtest.limits.perClass', { rows: formatInteger(d.min_per_class) })}</li>
          <li>{t('backtest.limits.margin', { pct: formatDecimal(d.margin_pct, 1) })}</li>
          <li>{t('backtest.limits.maxRows', { rows: formatInteger(d.max_rows) })}</li>
        </ul>
      ) : null}
    </div>
  );
}
