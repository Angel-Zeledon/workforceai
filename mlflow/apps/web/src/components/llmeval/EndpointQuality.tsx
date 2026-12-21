/** "Quality" section of an endpoint: live traffic charts, alerts, settings and samples. */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { evalApi } from '@/api/llmEval';
import type { MonitorSettings } from '@/api/llmEval';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { rate } from './format';
import { readNumber, readWhole } from '@/lib/numberText';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

type Tt = (key: string, options?: Record<string, unknown>) => string;

function Stat({ label, value }: { label: ReactNode; value: string }) {
  return (
    <div className="card-tight">
      <dt className="text-xs text-ink-500 dark:text-ink-400">{label}</dt>
      <dd className="mt-0.5 text-lg font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

const THRESHOLDS = ['error_pct', 'p95_ms', 'refusal_pct', 'empty_pct', 'schema_fail_pct'] as const;

function SettingsForm({ endpointId, s, isAdmin }: { endpointId: string; s: MonitorSettings; isAdmin: boolean }) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const [sampling, setSampling] = useState(s.sample_rate > 0);
  const [rateStr, setRateStr] = useState(String(s.sample_rate > 0 ? s.sample_rate : 0.05));
  const [days, setDays] = useState(String(s.sample_retention_days));
  const [schema, setSchema] = useState(s.json_schema ? JSON.stringify(s.json_schema, null, 2) : '');
  const [th, setTh] = useState<Record<string, string>>(
    Object.fromEntries(THRESHOLDS.map((k) => [k, s[k] == null ? '' : String(s[k])])),
  );
  const [minCalls, setMinCalls] = useState(String(s.min_calls));
  const [localError, setLocalError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async () => {
      let json_schema: Record<string, unknown> | null = null;
      if (schema.trim()) {
        try {
          json_schema = JSON.parse(schema) as Record<string, unknown>;
        } catch {
          throw new Error(t('quality.settings.schemaBad'));
        }
      }
      return evalApi.putSettings(endpointId, {
        json_schema,
        sample_rate: sampling ? (readNumber(rateStr, t('quality.settings.rate')) ?? 0) : 0,
        sample_retention_days: readWhole(days, t('quality.settings.retention')) ?? 7,
        min_calls: readWhole(minCalls, t('quality.settings.minCalls')) ?? 20,
        ...Object.fromEntries(THRESHOLDS.map((k) => [k, readNumber(th[k] ?? '', t(`quality.settings.${k}`))])),
      });
    },
    onSuccess: () => {
      setLocalError(null);
      void qc.invalidateQueries({ queryKey: ['llm-monitor', endpointId] });
      void qc.invalidateQueries({ queryKey: ['llm-samples', endpointId] });
    },
    onError: (e) => setLocalError(errorMessage(e)),
  });
  const ro = !isAdmin;
  return (
    <form className="card space-y-3" onSubmit={(e) => { e.preventDefault(); setLocalError(null); save.mutate(); }}>
      <h4 className="text-sm font-semibold">{t('quality.settings.title')}</h4>
      {ro && <p className="hint">{t('quality.settings.adminOnly')}</p>}
      <fieldset className="space-y-2" disabled={ro}>
        <legend className="text-xs font-semibold">{t('quality.settings.alerts')} <HelpTip id="workspace.llmAlertRule" /></legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {THRESHOLDS.map((k) => (
            <label key={k} className="text-xs">
              {t(`quality.settings.${k}`)}
              <input className="input mt-1" inputMode="decimal" value={th[k] ?? ''} onChange={(e) => setTh({ ...th, [k]: e.target.value })} />
            </label>
          ))}
          <div className="flex items-center gap-1">
            <label className="text-xs">
            {t('quality.settings.minCalls')}
            <input className="input mt-1" inputMode="numeric" value={minCalls} onChange={(e) => setMinCalls(e.target.value)} />
          </label>
            <HelpTip id="workspace.eqMinCalls" />
          </div>
        </div>
        <p className="hint">{t('quality.settings.alertsHint')}</p>
        <HelpLabel help="workspace.llmSchemaFail" label={<>{t('quality.settings.schema')}</>} className="block text-xs">
<textarea className="input mt-1 font-mono" rows={3} value={schema} onChange={(e) => setSchema(e.target.value)} />
</HelpLabel>
      </fieldset>
      <fieldset className="space-y-2" disabled={ro}>
        <legend className="text-xs font-semibold">{t('quality.settings.sampling')} <HelpTip id="workspace.llmSampling" /></legend>
        <div className="flex items-center gap-1">
          <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={sampling} onChange={(e) => setSampling(e.target.checked)} />
          {t('quality.settings.samplingOn')}
        </label>
          <HelpTip id="workspace.llmSampling" />
        </div>
        <p className="hint">{t('quality.settings.samplingHint', { max: s.max_sample_rate, samples: s.max_samples })}</p>
        {sampling && (
          <div className="grid max-w-md grid-cols-2 gap-2">
            <div className="flex items-center gap-1">
              <label className="text-xs">{t('quality.settings.rate')}
              <input className="input mt-1" inputMode="decimal" value={rateStr} onChange={(e) => setRateStr(e.target.value)} />
            </label>
              <HelpTip id="workspace.llmSampling" />
            </div>
            <HelpLabel help="workspace.llmRetention" label={<>{t('quality.settings.retention')}</>} className="text-xs">
<input className="input mt-1" inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
</HelpLabel>
          </div>
        )}
      </fieldset>
      {localError && <p role="alert" className="error">{localError}</p>}
      {isAdmin && (
        <button type="submit" className="btn-primary" disabled={save.isPending}>{t('quality.settings.save')}</button>
      )}
    </form>
  );
}

export function EndpointQuality({ wsId, endpointId, isAdmin, canWrite }: { wsId: string; endpointId: string; isAdmin: boolean; canWrite: boolean }) {
  const { t } = useTranslation('llm');
  const tt = t as unknown as Tt;
  const qc = useQueryClient();
  const mon = useQuery({ queryKey: ['llm-monitor', endpointId], queryFn: () => evalApi.monitor(endpointId, 14) });
  const alerts = useQuery({ queryKey: ['llm-alerts', wsId, endpointId], queryFn: () => evalApi.alerts(wsId, endpointId) });
  const samples = useQuery({
    queryKey: ['llm-samples', endpointId],
    queryFn: () => evalApi.samples(endpointId),
    enabled: isAdmin && (mon.data?.settings.sample_rate ?? 0) > 0,
  });
  const ack = useMutation({
    mutationFn: (id: string) => evalApi.ackAlert(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['llm-alerts', wsId, endpointId] }),
  });
  const wipe = useMutation({
    mutationFn: () => evalApi.deleteSamples(endpointId),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['llm-samples', endpointId] }),
  });
  const d = mon.data;
  const days = d?.daily.map((x) => x.day) ?? [];
  const latency = d && {
    data: [
      { type: 'scatter', mode: 'lines+markers', name: t('quality.chart.p50'), x: days, y: d.daily.map((x) => x.p50_latency_ms) },
      { type: 'scatter', mode: 'lines+markers', name: t('quality.chart.p95'), x: days, y: d.daily.map((x) => x.p95_latency_ms) },
    ],
    layout: { title: { text: t('quality.chart.latency') }, height: 240 },
  };
  const rates = d && {
    data: [
      { type: 'scatter', mode: 'lines+markers', name: t('quality.chart.empty'), x: days, y: d.daily.map((x) => x.empty_rate) },
      { type: 'scatter', mode: 'lines+markers', name: t('quality.chart.refusal'), x: days, y: d.daily.map((x) => x.refusal_rate) },
      { type: 'scatter', mode: 'lines+markers', name: t('quality.chart.schema'), x: days, y: d.daily.map((x) => x.schema_fail_rate) },
    ],
    layout: { title: { text: t('quality.chart.rates') }, height: 240, yaxis: { ticksuffix: '%' } },
  };
  const calls = d && {
    data: [
      { type: 'bar', name: t('quality.chart.ok'), x: days, y: d.daily.map((x) => x.calls - x.errors) },
      { type: 'bar', name: t('quality.chart.errors'), x: days, y: d.daily.map((x) => x.errors) },
    ],
    layout: { barmode: 'stack', title: { text: t('quality.chart.calls') }, height: 240 },
  };
  return (
    <section aria-labelledby="llm-quality-h" className="space-y-3">
      <h3 id="llm-quality-h" className="text-sm font-semibold">{t('quality.title')}</h3>
      <p className="hint">{t('quality.intro')}</p>
      {mon.isError && <ErrorBanner error={mon.error} />}
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-6">
        <Stat label={t('quality.stat.calls')} value={formatInteger(d?.totals.calls ?? 0)} />
        <Stat label={t('quality.stat.errorRate')} value={rate(d?.totals.error_rate)} />
        <Stat label={<>{t('quality.stat.p95')} <HelpTip id="workspace.llmP95" /></>} value={d?.totals.p95_latency_ms != null ? `${formatInteger(d.totals.p95_latency_ms)} ms` : '-'} />
        <Stat label={t('quality.stat.empty')} value={rate(d?.totals.empty_rate)} />
        <Stat label={<>{t('quality.stat.refusal')} <HelpTip id="workspace.llmRefusal" /></>} value={rate(d?.totals.refusal_rate)} />
        <Stat label={<>{t('quality.stat.schema')} <HelpTip id="workspace.llmSchemaFail" /></>} value={rate(d?.totals.schema_fail_rate)} />
      </dl>
      <div className="grid gap-3 lg:grid-cols-3">
        <PlotlyFigure figure={calls} loading={mon.isLoading} ariaLabel={t('quality.chart.calls')} hideToolbar height={240} />
        <PlotlyFigure figure={latency} loading={mon.isLoading} ariaLabel={t('quality.chart.latency')} hideToolbar height={240} />
        <PlotlyFigure figure={rates} loading={mon.isLoading} ariaLabel={t('quality.chart.rates')} hideToolbar height={240} />
      </div>
      <p className="hint">{t('quality.rateNote', { count: d?.totals.inspected_calls ?? 0 })}</p>

      <div className="space-y-2">
        <h4 className="text-sm font-semibold">{t('quality.alerts.title')}</h4>
        {alerts.data && alerts.data.length === 0 && <p className="hint">{t('quality.alerts.empty')}</p>}
        <ul className="space-y-1">
          {(alerts.data ?? []).map((a) => (
            <li key={a.id} className="card-tight flex flex-wrap items-center justify-between gap-2 text-sm">
              <span>
                {a.day}: {tt(`quality.alerts.kind.${a.kind}`, { defaultValue: a.kind })}{' '}
                <span className="tabular-nums">{a.value.toFixed(1)} {'>'} {a.threshold}</span>{' '}
                <span className="text-xs text-ink-500">{t('quality.alerts.calls', { count: a.calls })}</span>
              </span>
              {a.status === 'open' && canWrite ? (
                <button type="button" className="btn-secondary text-xs" onClick={() => ack.mutate(a.id)}>{t('quality.alerts.ack')}</button>
              ) : (
                <span className="text-xs text-ink-500">{tt(`quality.alerts.status.${a.status}`)}</span>
              )}
            </li>
          ))}
        </ul>
        <p className="hint">{t('quality.alerts.webhook')}</p>
      </div>

      {d && <SettingsForm key={JSON.stringify(d.settings)} endpointId={endpointId} s={d.settings} isAdmin={isAdmin} />}

      {isAdmin && (d?.settings.sample_rate ?? 0) > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <h4 className="text-sm font-semibold">{t('quality.samples.title')}</h4>
            <button type="button" className="btn-ghost text-xs text-danger-700 dark:text-danger-400" disabled={wipe.isPending} onClick={() => wipe.mutate()}>{t('quality.samples.wipe')}</button>
          </div>
          {samples.data && samples.data.length === 0 && <p className="hint">{t('quality.samples.empty')}</p>}
          <ul className="space-y-2">
            {(samples.data ?? []).map((s) => (
              <li key={s.id} className="card-tight space-y-1 text-xs">
                <p className="text-ink-500">{formatDateTime(s.created_at)} {s.flags.length > 0 && `- ${s.flags.join(', ')}`}</p>
                <p className="max-h-20 overflow-y-auto whitespace-pre-wrap break-words" data-i18n-ignore>{s.prompt}</p>
                <p className="max-h-20 overflow-y-auto whitespace-pre-wrap break-words font-medium" data-i18n-ignore>{s.answer}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
