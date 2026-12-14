/**
 * Online evaluation: judges that score a share of new traces in the background.
 * Every member reads the rules, their scores and alerts; workspace admins add, change and
 * delete rules (the API enforces it). Verdicts are advice stored as feedback on the traces.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Gauge, Pencil, Plus, Trash2 } from 'lucide-react';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import { ONLINE_HEURISTICS, genaiApi } from '@/api/genai';
import type { OnlineHeuristic, OnlineRule, OnlineSeries, SeriesBucket, TraceSource } from '@/api/genai';
import { llmApi } from '@/api/llmEndpoints';
import { formatDateTime } from '@/i18n/format';
import { HEURISTIC_PARAM, onlineRuleBody, onlineRuleForm, percent } from './helpers';
import type { OnlineRuleForm } from './helpers';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

const SOURCES: TraceSource[] = ['otlp', 'sdk', 'platform', 'gateway'];
type TT = (key: string, opts?: Record<string, unknown>) => string;

function seriesFigure(s: OnlineSeries, labels: { mean: string; pass: string }) {
  const x = s.points.map((p) => p.t);
  return {
    data: [
      { type: 'scatter', mode: 'lines+markers', name: labels.mean, x, y: s.points.map((p) => p.mean_score) },
      { type: 'scatter', mode: 'lines+markers', name: labels.pass, x, y: s.points.map((p) => p.pass_rate) },
    ],
    layout: { yaxis: { range: [0, 1], tickformat: '.0%' }, margin: { t: 16 } },
  };
}

function SeriesChart({ rule }: { rule: OnlineRule }) {
  const { t } = useTranslation('genai');
  const [bucket, setBucket] = useState<SeriesBucket>('day');
  const q = useQuery({
    queryKey: ['genai-online-series', rule.id, bucket],
    queryFn: () => genaiApi.onlineSeries(rule.id, bucket, bucket === 'hour' ? 2 : 14),
  });
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-medium">{t('online.seriesTitle')}</p>
        <select
          className="input w-auto text-xs"
          aria-label={t('online.seriesTitle')}
          value={bucket}
          onChange={(e) => setBucket(e.target.value as SeriesBucket)}
        >
          <option value="day">{t('online.bucketDay')}</option>
          <option value="hour">{t('online.bucketHour')}</option>
        </select>
      </div>
      {q.data && q.data.points.length === 0 && <p className="hint">{t('online.noPoints')}</p>}
      {q.data && q.data.points.length > 0 && (
        <PlotlyFigure
          figure={seriesFigure(q.data, { mean: t('online.mean'), pass: t('online.passRate') })}
          ariaLabel={t('online.chartLabel')}
          height={220}
          hideToolbar
        />
      )}
      {q.isError && <ErrorBanner error={q.error} />}
    </div>
  );
}

function RuleDialog({ wsId, rule, onClose }: { wsId: string; rule: OnlineRule | null; onClose: () => void }) {
  const { t } = useTranslation('genai');
  const tt = t as unknown as TT;
  const qc = useQueryClient();
  const config = useQuery({ queryKey: ['genai-config', wsId], queryFn: () => genaiApi.config(wsId) });
  const llmOn = config.data?.llm_endpoints_enabled ?? false;
  const endpoints = useQuery({ queryKey: ['llm-endpoints', wsId], queryFn: () => llmApi.endpoints(wsId), enabled: llmOn });
  const services = useQuery({ queryKey: ['genai-services', wsId], queryFn: () => genaiApi.services(wsId) });
  const eps = (endpoints.data ?? []).filter((e) => e.enabled);
  const maxBudget = config.data?.judge_max_budget_usd ?? 20;
  const [form, setForm] = useState<OnlineRuleForm>(() =>
    onlineRuleForm(rule, config.data?.judge_default_budget_usd ?? 1, eps[0]?.name ?? ''),
  );
  const set = (patch: Partial<OnlineRuleForm>) => setForm((cur) => ({ ...cur, ...patch }));
  const built = onlineRuleBody({ ...form, endpoint: form.endpoint || eps[0]?.name || '' }, maxBudget);
  const save = useMutation({
    mutationFn: () => {
      if (!('body' in built)) throw new Error('invalid');
      return rule ? genaiApi.patchOnlineRule(rule.id, built.body) : genaiApi.createOnlineRule(wsId, built.body);
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['genai-online-rules', wsId] });
      onClose();
    },
  });
  const need = HEURISTIC_PARAM[form.heuristic];
  const error = 'error' in built ? built.error : null;
  return (
    <Dialog
      open
      onClose={onClose}
      size="lg"
      title={rule ? t('online.editTitle') : t('online.addTitle')}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('actions.cancel')}
          </button>
          <button type="button" className="btn-primary" disabled={!!error || save.isPending} onClick={() => save.mutate()}>
            {t('online.save')}
          </button>
        </>
      }
    >
      <div className="space-y-3">
        <HelpLabel help="deploy.genaiOnlineName" label={t('online.name')} className="block text-xs">
          <input className="input mt-1 w-full" value={form.name} maxLength={60} onChange={(e) => set({ name: e.target.value })} />
        </HelpLabel>
        <fieldset className="space-y-1" disabled={!!rule}>
          <legend className="text-xs font-medium">{t('online.kind')}</legend>
          <div className="flex flex-wrap gap-3 text-sm">
            <label className="inline-flex items-center gap-1.5">
              <input type="radio" name="online-kind" checked={form.kind === 'llm'} onChange={() => set({ kind: 'llm' })} />
              {t('online.kindLlm')}
            </label>
            <span className="inline-flex items-center gap-1"><label className="inline-flex items-center gap-1.5">
              <input type="radio" name="online-kind" checked={form.kind === 'heuristic'} onChange={() => set({ kind: 'heuristic' })} />
              {t('online.kindHeuristic')}</label><HelpTip id="workspace.genaiHeuristic" /></span>
          </div>
          {rule && <p className="hint">{t('online.kindFixed')}</p>}
        </fieldset>

        {form.kind === 'llm' ? (
          <>
            {!llmOn && <p className="hint">{t('online.unavailable')}</p>}
            {llmOn && endpoints.data && eps.length === 0 && <p className="hint">{t('online.noEndpoints')}</p>}
            <HelpLabel help="workspace.llmEndpoint" label={t('online.endpoint')} className="block text-xs">
              <select
                className="input mt-1 w-full"
                value={form.endpoint || eps[0]?.name || ''}
                onChange={(e) => set({ endpoint: e.target.value })}
              >
                {eps.map((e) => (
                  <option key={e.id} value={e.name}>
                    {e.name}
                  </option>
                ))}
              </select>
            </HelpLabel>
            <HelpLabel help="workspace.genaiJudge" label={<>{t('online.rubric')}</>} className="block text-xs">
<textarea
                className="input mt-1 min-h-[5rem] w-full"
                value={form.rubric}
                maxLength={2000}
                placeholder={t('online.rubricPlaceholder')}
                onChange={(e) => set({ rubric: e.target.value })}
              />
</HelpLabel>
            <HelpLabel help="workspace.genaiOnlineBudget" label={<span className="inline-flex items-center gap-1">
                {t('online.budget')} 
              </span>} className="block text-xs">
<input className="input mt-1 w-full" inputMode="decimal" value={form.budget} onChange={(e) => set({ budget: e.target.value })} />
</HelpLabel>
          </>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <HelpLabel help="workspace.genaiHeuristic" label={t('online.heuristic')} className="block text-xs">
              <select
                className="input mt-1 w-full"
                value={form.heuristic}
                onChange={(e) => set({ heuristic: e.target.value as OnlineHeuristic })}
              >
                {ONLINE_HEURISTICS.map((h) => (
                  <option key={h} value={h}>
                    {tt(`online.checks.${h}`)}
                  </option>
                ))}
              </select>
            </HelpLabel>
            {need !== 'none' && (
              <HelpLabel help="deploy.genaiHeuristicParam" label={t('online.param')} className="block text-xs">
                <input
                  className="input mt-1 w-full"
                  value={form.param}
                  maxLength={300}
                  placeholder={need === 'number' ? t('online.paramNumber') : need === 'pattern' ? t('online.paramPattern') : t('online.paramText')}
                  onChange={(e) => set({ param: e.target.value })}
                />
              </HelpLabel>
            )}
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <HelpLabel help="workspace.genaiSampleRate" label={<span className="inline-flex items-center gap-1">
              {t('online.sample')} 
            </span>} className="block text-xs">
<input className="input mt-1 w-full" inputMode="decimal" value={form.samplePct} onChange={(e) => set({ samplePct: e.target.value })} />
</HelpLabel>
          <HelpLabel help="workspace.genaiPassScore" label={<span className="inline-flex items-center gap-1">
              {t('online.passScore')} 
            </span>} className="block text-xs">
<input className="input mt-1 w-full" inputMode="decimal" value={form.passScore} onChange={(e) => set({ passScore: e.target.value })} />
</HelpLabel>
          <HelpLabel help="deploy.genaiService" label={t('online.service')} className="block text-xs">
            <input
              className="input mt-1 w-full"
              list="genai-online-services"
              value={form.service}
              maxLength={120}
              placeholder={t('settings.allApps')}
              onChange={(e) => set({ service: e.target.value })}
            />
            <datalist id="genai-online-services">
              {(services.data ?? []).map((s) => (
                <option key={s} value={s} />
              ))}
            </datalist>
          </HelpLabel>
          <HelpLabel help="deploy.genaiSource" label={t('online.source')} className="block text-xs">
            <select className="input mt-1 w-full" value={form.source} onChange={(e) => set({ source: e.target.value as '' | TraceSource })}>
              <option value="">{t('online.anySource')}</option>
              {SOURCES.map((s) => (
                <option key={s} value={s}>
                  {tt(`source.${s}`)}
                </option>
              ))}
            </select>
          </HelpLabel>
          <HelpLabel help="workspace.genaiOnlineAlert" label={<span className="inline-flex items-center gap-1">
              {t('online.alertBelow')} 
            </span>} className="block text-xs">
<input className="input mt-1 w-full" inputMode="decimal" value={form.alertBelow} onChange={(e) => set({ alertBelow: e.target.value })} />
            <span className="hint mt-1 block">{t('online.alertBelowHint')}</span>
</HelpLabel>
          <HelpLabel help="deploy.genaiMinSamples" label={t('online.minSamples')} className="block text-xs">
            <input className="input mt-1 w-full" inputMode="numeric" value={form.minSamples} onChange={(e) => set({ minSamples: e.target.value })} />
          </HelpLabel>
        </div>
        <div className="flex items-center gap-1">
          <label className="inline-flex items-center gap-2 text-sm">
          <input type="checkbox" checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
          {t('online.enabled')}
        </label>
          <HelpTip id="deploy.genaiOnlineEnabled" />
        </div>
        {error && <p className="hint">{tt(`online.errors.${error === 'minSamples' ? 'minSamples' : error}`, { max: maxBudget })}</p>}
        {save.isError && (
          <p role="alert" className="error">
            {errorMessage(save.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}

function RuleCard({ rule, canManage, onEdit, onDelete, wsId }: { rule: OnlineRule; canManage: boolean; onEdit: () => void; onDelete: () => void; wsId: string }) {
  const { t } = useTranslation('genai');
  const tt = t as unknown as TT;
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const toggle = useMutation({
    mutationFn: () => genaiApi.patchOnlineRule(rule.id, { enabled: !rule.enabled }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['genai-online-rules', wsId] }),
  });
  const s = rule.stats_24h;
  const what =
    rule.kind === 'heuristic'
      ? `${tt(`online.checks.${rule.heuristic ?? 'answer_present'}`)}${rule.heuristic_param ? `: ${rule.heuristic_param}` : ''}`
      : (rule.endpoint ?? '');
  return (
    <div className="card space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-medium">
            <span data-i18n-ignore>{rule.name}</span>
          </p>
          <p className="hint">
            <span data-i18n-ignore>{what}</span> · {percent(rule.sample_rate)} ·{' '}
            {rule.service ? <span data-i18n-ignore>{rule.service}</span> : t('settings.allApps')}
          </p>
        </div>
        {canManage && (
          <div className="flex items-center gap-1">
            <button
              type="button"
              role="switch"
              aria-checked={rule.enabled}
              aria-label={t('online.toggle', { name: rule.name })}
              className="btn-ghost text-xs"
              disabled={toggle.isPending}
              onClick={() => toggle.mutate()}
            >
              {rule.enabled ? t('online.on') : t('online.off')}
            </button>
            <button type="button" className="btn-ghost" aria-label={t('online.edit', { name: rule.name })} onClick={onEdit}>
              <Pencil className="h-4 w-4" aria-hidden />
            </button>
            <button type="button" className="btn-ghost" aria-label={t('online.delete', { name: rule.name })} onClick={onDelete}>
              <Trash2 className="h-4 w-4" aria-hidden />
            </button>
          </div>
        )}
      </div>
      <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
        <div>
          <dt className="text-xs text-ink-500">{t('online.last24')}</dt>
          <dd>{t('online.samples', { count: s.samples })}</dd>
        </div>
        <div>
          <dt className="text-xs text-ink-500">{t('online.mean')}</dt>
          <dd className="tabular-nums">{s.mean_score == null ? '-' : s.mean_score.toFixed(2)}</dd>
        </div>
        <div>
          <dt className="text-xs text-ink-500">{t('online.passRate')}</dt>
          <dd className="tabular-nums">{percent(s.pass_rate)}</dd>
        </div>
        <div>
          <dt className="text-xs text-ink-500">{rule.kind === 'llm' ? t('online.spent') : t('online.lastRun')}</dt>
          <dd className="tabular-nums">
            {rule.kind === 'llm'
              ? `${rule.spent_today_usd.toFixed(4)} / ${rule.daily_budget_usd} USD`
              : rule.last_run_at
                ? formatDateTime(rule.last_run_at)
                : t('online.never')}
          </dd>
        </div>
      </dl>
      {rule.open_alert && (
        <p role="status" className="flex items-center gap-1.5 text-sm text-amber-700 dark:text-amber-400">
          <AlertTriangle className="h-4 w-4" aria-hidden />
          {t('online.alertOpen', { score: rule.open_alert.mean_score.toFixed(2) })}
        </p>
      )}
      {rule.last_error && (
        <p className="hint">{t('online.lastError', { error: localizeCode(rule.last_error, null, rule.last_error) ?? rule.last_error })}</p>
      )}
      <button type="button" className="btn-ghost text-xs" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <Gauge className="mr-1 inline h-3.5 w-3.5" aria-hidden />
        {t('online.seriesTitle')}
      </button>
      {open && <SeriesChart rule={rule} />}
    </div>
  );
}

function Alerts({ wsId, canManage }: { wsId: string; canManage: boolean }) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const alerts = useQuery({ queryKey: ['genai-online-alerts', wsId], queryFn: () => genaiApi.onlineAlerts(wsId, 'open') });
  const resolve = useMutation({
    mutationFn: (id: string) => genaiApi.resolveOnlineAlert(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['genai-online-alerts', wsId] });
      void qc.invalidateQueries({ queryKey: ['genai-online-rules', wsId] });
    },
  });
  const list = alerts.data ?? [];
  return (
    <section className="card space-y-2" aria-label={t('online.alertsTitle')}>
      <h3 className="text-sm font-semibold">{t('online.alertsTitle')}</h3>
      {alerts.data && list.length === 0 && <p className="hint">{t('online.alertsEmpty')}</p>}
      {list.map((a) => (
        <div key={a.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span>
            {t('online.alertLine', { rule: a.rule_name, mean: a.mean_score.toFixed(2), threshold: a.threshold, count: a.samples })}{' '}
            <span className="text-xs text-ink-500">{formatDateTime(a.opened_at)}</span>
          </span>
          {canManage && (
            <button type="button" className="btn-secondary text-xs" disabled={resolve.isPending} onClick={() => resolve.mutate(a.id)}>
              {t('online.resolve')}
            </button>
          )}
        </div>
      ))}
      {resolve.isError && <ErrorBanner error={resolve.error} />}
    </section>
  );
}

export function OnlineEvalPanel({ wsId, canManage }: { wsId: string; canManage: boolean }) {
  const { t } = useTranslation('genai');
  const qc = useQueryClient();
  const rules = useQuery({ queryKey: ['genai-online-rules', wsId], queryFn: () => genaiApi.onlineRules(wsId) });
  const [editing, setEditing] = useState<OnlineRule | 'new' | null>(null);
  const [removing, setRemoving] = useState<OnlineRule | null>(null);
  const remove = useMutation({
    mutationFn: (id: string) => genaiApi.deleteOnlineRule(id),
    onSuccess: () => {
      setRemoving(null);
      void qc.invalidateQueries({ queryKey: ['genai-online-rules', wsId] });
      void qc.invalidateQueries({ queryKey: ['genai-online-alerts', wsId] });
    },
  });
  const list = rules.data ?? [];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">
            {t('online.title')} <HelpTip id="workspace.genaiOnline" />
          </h2>
          <p className="hint max-w-3xl">{t('online.intro')}</p>
        </div>
        {canManage && (
          <button type="button" className="btn-primary" onClick={() => setEditing('new')}>
            <Plus className="mr-1 inline h-4 w-4" aria-hidden />
            {t('online.add')}
          </button>
        )}
      </div>
      {rules.isError && (
        <div className="card space-y-3" role="alert">
          <ErrorBanner error={rules.error} />
          <button type="button" className="btn-secondary" onClick={() => void rules.refetch()}>
            {t('actions.retry')}
          </button>
        </div>
      )}
      {rules.data && list.length === 0 && <EmptyState icon={Gauge} title={t('online.title')} description={t('online.empty')} />}
      <Alerts wsId={wsId} canManage={canManage} />
      <div className="grid gap-3 lg:grid-cols-2">
        {list.map((r) => (
          <RuleCard key={r.id} wsId={wsId} rule={r} canManage={canManage} onEdit={() => setEditing(r)} onDelete={() => setRemoving(r)} />
        ))}
      </div>
      {editing && <RuleDialog wsId={wsId} rule={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
      <ConfirmDialog
        open={removing !== null}
        title={t('online.deleteTitle')}
        body={t('online.deleteBody')}
        confirmLabel={t('online.deleteConfirm')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing.id)}
        onClose={() => {
          setRemoving(null);
          remove.reset();
        }}
      />
    </div>
  );
}
