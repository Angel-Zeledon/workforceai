/** Your own metrics: a short formula over one window of logged rows, checked on the server. */
import { useMutation } from '@tanstack/react-query';
import { CheckCircle2, Plus, Trash2 } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { modelMonitorApi, type CustomMetric, type FormulaCheck, type MonitorLimits } from '@/api/modelMonitor';
import { Button } from '@/components/ui/Button';
import { CodeBox } from '@/components/ui/CodeBox';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatNumber } from '@/i18n/format';

const NAME = /^[A-Za-z][A-Za-z0-9_]{0,39}$/;

export function CustomMetricEditor({
  deploymentId,
  metrics,
  limits,
  disabled,
  onChange,
}: {
  deploymentId: string;
  metrics: CustomMetric[];
  limits: MonitorLimits;
  disabled: boolean;
  onChange: (m: CustomMetric[]) => void;
}) {
  const { t } = useTranslation('modelmonitor');
  const set = (i: number, patch: Partial<CustomMetric>) => onChange(metrics.map((m, j) => (j === i ? { ...m, ...patch } : m)));
  return (
    <div className="space-y-3" data-testid="custom-metric-editor">
      <p className="max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('custom.lead')}</p>
      <ul className="space-y-3">
        {metrics.map((m, i) => (
          <MetricRow
            key={i}
            deploymentId={deploymentId}
            metric={m}
            maxLength={limits.formula_max_length}
            taken={metrics.some((o, j) => j !== i && o.name === m.name)}
            disabled={disabled}
            onChange={(p) => set(i, p)}
            onRemove={() => onChange(metrics.filter((_, j) => j !== i))}
          />
        ))}
      </ul>
      <Button icon={Plus} disabled={disabled || metrics.length >= limits.max_custom_metrics} onClick={() => onChange([...metrics, { name: '', formula: '' }])}>
        {t('custom.add')}
      </Button>
      <details className="text-[12.5px] text-ink-600 dark:text-ink-300">
        <summary className="cursor-pointer font-medium">{t('custom.helpTitle')}</summary>
        <div className="mt-2 space-y-2">
          <p>{t('custom.helpMetrics')}</p>
          <p>{t('custom.helpAggregates')}</p>
          <p>{t('custom.helpColumns')}</p>
          <CodeBox raw compact>
            {`rate(prediction == "yes")\nmean(income) / 1000\nrate(prediction != label) * 100\nmissing(age)`}
          </CodeBox>
        </div>
      </details>
    </div>
  );
}

function MetricRow({
  deploymentId,
  metric,
  maxLength,
  taken,
  disabled,
  onChange,
  onRemove,
}: {
  deploymentId: string;
  metric: CustomMetric;
  maxLength: number;
  taken: boolean;
  disabled: boolean;
  onChange: (p: Partial<CustomMetric>) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation('modelmonitor');
  const id = useId();
  const [result, setResult] = useState<FormulaCheck | null>(null);
  const check = useMutation({
    mutationFn: () => modelMonitorApi.validateFormula(deploymentId, metric.formula),
    onSuccess: setResult,
    onMutate: () => setResult(null),
  });
  const badName = metric.name !== '' && (!NAME.test(metric.name) || taken);
  return (
    <li className="space-y-2 rounded-lg border border-[#ececef] p-3 dark:border-ink-800" data-testid="custom-metric-row">
      <div className="grid gap-3 md:grid-cols-[12rem_1fr]">
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor={`${id}-n`} className="mb-1 block text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
            {t('custom.name')}
          </label>
            <HelpTip id="deploy.customMetric" />
          </div>
          <input id={`${id}-n`} className="input w-full font-mono" maxLength={40} disabled={disabled} value={metric.name} onChange={(e) => onChange({ name: e.target.value })} aria-invalid={badName} />
          {badName && <p className="mt-1 text-[11.5px] text-danger-600 dark:text-danger-400">{t(taken ? 'custom.nameTaken' : 'custom.nameRule')}</p>}
        </div>
        <div>
          <span className="inline-flex items-center gap-1"><label htmlFor={`${id}-f`} className="mb-1 flex items-center gap-1 text-[12.5px] font-medium text-ink-700 dark:text-ink-300">
            {t('custom.formula')}</label><HelpTip id="deploy.customMetric" /></span>
          <input
            id={`${id}-f`}
            className="input w-full font-mono"
            maxLength={maxLength}
            disabled={disabled}
            spellCheck={false}
            value={metric.formula}
            onChange={(e) => {
              setResult(null);
              onChange({ formula: e.target.value });
            }}
          />
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button icon={CheckCircle2} disabled={!metric.formula.trim() || check.isPending} onClick={() => check.mutate()}>
          {check.isPending ? t('custom.checking') : t('custom.check')}
        </Button>
        <Button variant="ghost" icon={Trash2} disabled={disabled} onClick={onRemove}>
          {t('custom.remove')}
        </Button>
      </div>
      <div aria-live="polite">
        {check.isError && (
          <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400" data-testid="formula-error">
            {errorMessage(check.error)}
          </p>
        )}
        {result && (
          <p role="status" className="text-[12.5px] text-success-700 dark:text-success-400" data-testid="formula-ok">
            {t('custom.valid')}
            {result.preview !== null
              ? ` ${t('custom.preview', { value: formatNumber(result.preview, { maximumSignificantDigits: 4 }) })}`
              : ` ${t('custom.noPreview')}`}
            {result.uses_labels && ` ${t('custom.usesAnswers')}`}
          </p>
        )}
      </div>
    </li>
  );
}
