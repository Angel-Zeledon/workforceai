/** Try a custom metric expression on a few made-up answers before saving it (nothing is stored). */
import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { modelBreadthApi } from '@/api/modelBreadth';
import { HelpField } from '@/components/HelpField';
import { Button } from '@/components/ui/Button';
import { formatDecimal } from '@/i18n/format';

/** `"1, 0, 1"` -> `[1, 0, 1]`; null when empty or not numbers. */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function parseNumbers(text: string): number[] | null {
  const parts = text.split(/[;,\s]+/).filter(Boolean);
  if (parts.length === 0 || parts.length > 1000) return null;
  const nums = parts.map((p) => Number(p.replace(',', '.')));
  return nums.every((n) => Number.isFinite(n)) ? nums : null;
}

export function MetricPreview({ wsId, expression }: { wsId: string; expression: string }) {
  const { t } = useTranslation('settings');
  const [truth, setTruth] = useState('1, 0, 1, 1, 0');
  const [pred, setPred] = useState('1, 0, 0, 1, 1');
  const y_true = parseNumbers(truth);
  const y_pred = parseNumbers(pred);
  const same = !!y_true && !!y_pred && y_true.length === y_pred.length;
  const run = useMutation({
    mutationFn: () => modelBreadthApi.previewMetric(wsId, { expression, y_true: y_true as number[], y_pred: y_pred as number[] }),
  });
  return (
    <fieldset className="space-y-2 rounded-lg border border-ink-200 p-3 dark:border-ink-800">
      <legend className="px-1 text-sm font-medium">{t('breadth.metrics.previewTitle')}</legend>
      <div className="grid gap-3 sm:grid-cols-2">
        <HelpField label={t('breadth.metrics.previewTrue')} help="runs.metricPreview">
          {(id) => <input id={id} className="input w-full font-mono" value={truth} onChange={(e) => setTruth(e.target.value)} />}
        </HelpField>
        <HelpField label={t('breadth.metrics.previewPred')} help="runs.metricPreview">
          {(id) => <input id={id} className="input w-full font-mono" value={pred} onChange={(e) => setPred(e.target.value)} />}
        </HelpField>
      </div>
      {!same ? <p className="text-xs text-warn-700 dark:text-warn-400">{t('breadth.metrics.previewSame')}</p> : null}
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => run.mutate()} disabled={!expression.trim() || !same || run.isPending}>{t('breadth.metrics.previewRun')}</Button>
        {run.isSuccess ? (
          <span role="status" className="text-sm">
            {t('breadth.metrics.previewValue')}{' '}
            <strong data-i18n-ignore>{run.data == null ? '—' : formatDecimal(run.data, 6)}</strong>
          </span>
        ) : null}
        {run.error ? <span role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(run.error)}</span> : null}
      </div>
    </fieldset>
  );
}
