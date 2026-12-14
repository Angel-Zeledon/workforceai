/** Service level objective: the latency and error targets, and how the last window measures up. */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Target } from 'lucide-react';
import type { DeploymentServing, DeploymentServingConfigUpdate } from '@/api/types';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { HINT, LABEL, NUM_INPUT, fmtMs, fmtPct, numOrNull, sloTone } from './servingUi';

export interface SloCardProps {
  data: DeploymentServing;
  canWrite: boolean;
  saving: boolean;
  onSave: (body: DeploymentServingConfigUpdate) => void;
}

export function SloCard({ data, canWrite, saving, onSave }: SloCardProps) {
  const { t } = useTranslation('deploy');
  const targets = data.config.slo;
  const s = data.slo;
  const [p95, setP95] = useState(targets.p95_ms == null ? '' : String(targets.p95_ms));
  const [errPct, setErrPct] = useState(
    targets.error_rate == null ? '' : String(+(targets.error_rate * 100).toFixed(4)),
  );
  const [minutes, setMinutes] = useState(String(Math.max(1, Math.round(targets.window_seconds / 60))));

  const p95n = numOrNull(p95);
  const errN = numOrNull(errPct);
  const minN = numOrNull(minutes);
  const valid =
    (p95.trim() === '' || (p95n != null && p95n > 0)) &&
    (errPct.trim() === '' || (errN != null && errN >= 0 && errN <= 100)) &&
    minN != null &&
    minN >= 1;

  const stat = (k: string, v: string) => (
    <div className="rounded-lg border border-[#ececef] px-2.5 py-2 dark:border-ink-800">
      <dt className="text-[11.5px] text-ink-500">{k}</dt>
      <dd className="mt-0.5 font-mono text-[15px] tabular-nums text-ink-900 dark:text-ink-50">{v}</dd>
    </div>
  );

  return (
    <Card
      header={
        <>
          <Target className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="deploy.slo">{t('serving.slo.title')}</WithHelp>
          <span className="ml-auto">
            <StatusChip tone={sloTone[s.state]}>{t(`serving.sloState.${s.state}`)}</StatusChip>
          </span>
        </>
      }
    >
      <div className="space-y-3">
        <p className={HINT}>
          {t('serving.slo.window', { minutes: Math.max(1, Math.round(s.window_seconds / 60)) })}
          {s.state === 'breach' && s.breached_at
            ? ` ${t('serving.slo.breachedAt', { date: formatDateTime(s.breached_at) })}`
            : ''}
        </p>
        <dl className="grid grid-cols-2 gap-2 sm:grid-cols-5" aria-label={t('serving.slo.title')}>
          {stat(t('serving.slo.requests'), formatInteger(s.requests))}
          {stat(t('serving.slo.errorRate'), fmtPct(s.error_rate))}
          {stat(t('serving.slo.p50'), fmtMs(s.p50_ms))}
          {stat(t('serving.slo.p95'), fmtMs(s.p95_ms))}
          {stat(t('serving.slo.p99'), fmtMs(s.p99_ms))}
        </dl>
        <p className={HINT}>
          <WithHelp id="deploy.latencyP99">{t('serving.slo.percentilesHint')}</WithHelp>
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="srv-slo-p95" className={LABEL}>
              {t('serving.slo.targetP95')}
            </label>
              <HelpTip id="deploy.slo" />
            </div>
            <input
              id="srv-slo-p95"
              type="number"
              min={1}
              placeholder={t('serving.slo.noTarget')}
              className={NUM_INPUT}
              value={p95}
              disabled={!canWrite}
              onChange={(e) => setP95(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="srv-slo-err" className={LABEL}>
              {t('serving.slo.targetErrors')}
            </label>
              <HelpTip id="deploy.slo" />
            </div>
            <input
              id="srv-slo-err"
              type="number"
              min={0}
              max={100}
              step="0.1"
              placeholder={t('serving.slo.noTarget')}
              className={NUM_INPUT}
              value={errPct}
              disabled={!canWrite}
              onChange={(e) => setErrPct(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="srv-slo-window" className={LABEL}>
              {t('serving.slo.windowMinutes')}
            </label>
              <HelpTip id="deploy.slo" />
            </div>
            <input
              id="srv-slo-window"
              type="number"
              min={1}
              className={NUM_INPUT}
              value={minutes}
              disabled={!canWrite}
              onChange={(e) => setMinutes(e.target.value)}
            />
          </div>
        </div>
        <p className={HINT}>{t('serving.slo.alertHint')}</p>
        {canWrite && (
          <Button
            variant="primary"
            disabled={!valid || saving}
            onClick={() =>
              onSave({
                slo: {
                  p95_ms: p95n,
                  error_rate: errN == null ? null : errN / 100,
                  window_seconds: Math.round((minN as number) * 60),
                },
              })
            }
          >
            {saving ? t('serving.saving') : t('serving.slo.save')}
          </Button>
        )}
      </div>
    </Card>
  );
}
