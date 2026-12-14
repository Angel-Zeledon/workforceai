/**
 * The "Traces" tab of the Models section: what LLM apps sent over OpenTelemetry
 * (and the platform's own LLM calls), with filters, feedback, judges, test sets
 * and export. A trace's detail is `?trace=<id>`. Viewers read and export;
 * workspace writers give feedback, start judges and delete (the API enforces it).
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Activity, Download, FlaskConical, Gavel, Send, ThumbsDown, ThumbsUp, X } from 'lucide-react';
import { CopyField } from '@/components/deploy/CopyField';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { Pagination } from '@/components/ui/Pagination';
import { errorMessage } from '@/api/client';
import { fetchFile, saveBlob } from '@/api/downloads';
import { SPAN_KINDS, genaiApi, traceExportPath, traceParams } from '@/api/genai';
import type { JudgeJob, TraceFilters, TraceSource } from '@/api/genai';
import { formatDateTime, formatDuration, formatInteger } from '@/i18n/format';
import { EvalSetDialog, JudgeDialog, JudgeProgress, JudgeRuns } from './TraceActions';
import { RestrictedBadge, StatusPill, TraceDetailView } from './TraceDetailView';
import { OnlineEvalPanel } from './OnlineEvalPanel';
import { TraceSettingsPanel } from './TraceSettingsPanel';
import { exportFilename, otelEnv, score, usd } from './helpers';
import { useDebounced } from './useDebounced';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

const PAGE = 50;
const EMPTY: TraceFilters = { q: '', status: '', source: '', kind: '', feedback: '', from: '', to: '', min_ms: '' };
const SOURCES: TraceSource[] = ['otlp', 'sdk', 'platform', 'gateway'];
const FEEDBACK = ['up', 'down', 'any', 'none', 'judged'] as const;

function Stat({ label, value, children }: { label: ReactNode; value: ReactNode; children?: ReactNode }) {
  return (
    <div className="rounded-xl border border-ink-200 bg-white p-3 dark:border-ink-800 dark:bg-ink-900">
      <p className="text-xs text-ink-500 dark:text-ink-400">{label}</p>
      <p className="mt-0.5 text-lg font-semibold tabular-nums text-ink-900 dark:text-ink-50">{value}</p>
      {children}
    </div>
  );
}

function Overview({ wsId }: { wsId: string }) {
  const { t } = useTranslation('genai');
  const config = useQuery({ queryKey: ['genai-config', wsId], queryFn: () => genaiApi.config(wsId) });
  const stats = useQuery({ queryKey: ['genai-trace-stats', wsId], queryFn: () => genaiApi.stats(wsId, 7) });
  const c = config.data;
  const days = stats.data ?? [];
  const sum = (k: 'traces' | 'errors' | 'cost_usd') => days.reduce((acc, d) => acc + (d[k] ?? 0), 0);
  const p95s = days.map((d) => d.p95_ms).filter((v): v is number => v != null);
  const peak = Math.max(1, ...days.map((d) => d.traces));
  const cap = c?.max_traces_per_day ?? null;
  const ratio = c && cap ? Math.min(1, c.traces_today / Math.max(cap, 1)) : 0;
  return (
    <div className="space-y-2">
      {(config.isError || stats.isError) && (
        <p role="alert" className="error">
          {errorMessage(config.error ?? stats.error)}
        </p>
      )}
      <div className="grid grid-cols-2 gap-2 lg:grid-cols-6">
        <Stat
          label={
            <span className="inline-flex items-center gap-1">
              {t('traces.today')} <HelpTip id="workspace.genaiDailyCap" />
            </span>
          }
          value={c ? (cap != null ? t('traces.todayOf', { current: formatInteger(c.traces_today), max: formatInteger(cap) }) : formatInteger(c.traces_today)) : '-'}
        >
          {c && cap != null && (
            <div
              role="meter"
              aria-label={t('traces.today')}
              aria-valuemin={0}
              aria-valuemax={cap}
              aria-valuenow={c.traces_today}
              className="mt-2 h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
            >
              <div
                className={`h-full rounded-full ${ratio >= 1 ? 'bg-danger-500' : ratio >= 0.8 ? 'bg-warn-500' : 'bg-accent-600'}`}
                style={{ width: `${Math.round(ratio * 100)}%` }}
              />
            </div>
          )}
        </Stat>
        <Stat
          label={
            <span className="inline-flex items-center gap-1">
              {t('traces.retention')} <HelpTip id="workspace.genaiRetention" />
            </span>
          }
          value={c?.retention_days != null ? t('traces.retentionDays', { count: c.retention_days }) : '-'}
        />
        <Stat label={t('traces.weekTraces')} value={stats.data ? formatInteger(sum('traces')) : '-'} />
        <Stat label={t('traces.weekErrors')} value={stats.data ? formatInteger(sum('errors')) : '-'} />
        <Stat
          label={
            <span className="inline-flex items-center gap-1">
              {t('traces.weekP95')} <HelpTip id="workspace.llmP95" />
            </span>
          }
          value={p95s.length ? formatDuration(Math.max(...p95s)) : '-'}
        />
        <Stat label={t('traces.weekCost')} value={stats.data ? usd(sum('cost_usd')) : '-'} />
      </div>
      {days.length > 0 && (
        <div className="flex items-end gap-2">
          <p className="text-xs text-ink-500">{t('traces.week')}</p>
          <div role="img" aria-label={t('traces.chartLabel')} className="flex h-8 flex-1 items-end gap-1">
            {days.map((d) => (
              <span
                key={d.day}
                title={t('traces.dayBar', { day: d.day, traces: d.traces, errors: d.errors })}
                className="relative flex-1 rounded-sm bg-accent-500/70 dark:bg-accent-400/60"
                style={{ height: `${Math.max(4, (d.traces / peak) * 100)}%` }}
              >
                {d.errors > 0 && (
                  <span
                    className="absolute inset-x-0 bottom-0 rounded-sm bg-danger-500"
                    style={{ height: `${Math.max(8, (d.errors / Math.max(d.traces, 1)) * 100)}%` }}
                  />
                )}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function SendTraces({ wsId }: { wsId: string }) {
  const { t } = useTranslation('genai');
  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  return (
    <section aria-labelledby="genai-send-h" className="card space-y-3">
      <div>
        <h3 id="genai-send-h" className="text-sm font-semibold">
          {t('send.title')} <HelpTip id="workspace.genaiOtlp" />
        </h3>
        <p className="hint">{t('send.intro')}</p>
      </div>
      <CopyField label={t('send.endpoint')} value={`${origin}/api/v1/tracking/otlp`} />
      <div className="space-y-1 text-xs">
        <p className="font-medium">{t('send.headers')}</p>
        <ul className="list-disc space-y-0.5 pl-5 text-ink-700 dark:text-ink-300">
          <li>{t('send.headerKey')}</li>
          <li>{t('send.headerWs', { wsId })}</li>
        </ul>
      </div>
      <CopyField label={t('send.env')} value={otelEnv(origin, wsId, false)} multiline />
      <p className="hint">{t('send.envHint')}</p>
      <div className="space-y-1 text-xs">
        <p className="inline-flex items-center gap-1 font-medium">
          {t('send.prompt')} <HelpTip id="workspace.genaiPromptAttribute" />
        </p>
        <p className="text-ink-700 dark:text-ink-300">{t('send.promptBody')}</p>
      </div>
    </section>
  );
}

function Filters({ value, onChange }: { value: TraceFilters; onChange: (f: TraceFilters) => void }) {
  const { t } = useTranslation('genai');
  const set = (patch: Partial<TraceFilters>) => onChange({ ...value, ...patch });
  const active = Object.keys(traceParams(value)).length > 0;
  return (
    <form
      aria-label={t('filters.label')}
      className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8"
      onSubmit={(e) => e.preventDefault()}
    >
      <HelpLabel help="deploy.trcSearch" label={t('filters.q')} className="col-span-2 block text-xs">
        <input
          type="search"
          className="input mt-1 w-full"
          value={value.q ?? ''}
          maxLength={200}
          placeholder={t('filters.qPlaceholder')}
          onChange={(e) => set({ q: e.target.value })}
        />
      </HelpLabel>
      <HelpLabel help="deploy.trcStatus" label={t('filters.status')} className="block text-xs">
        <select className="input mt-1 w-full" value={value.status ?? ''} onChange={(e) => set({ status: e.target.value as TraceFilters['status'] })}>
          <option value="">{t('filters.any')}</option>
          <option value="ok">{t('status.ok')}</option>
          <option value="error">{t('status.error')}</option>
        </select>
      </HelpLabel>
      <HelpLabel help="deploy.trcSource" label={t('filters.source')} className="block text-xs">
        <select className="input mt-1 w-full" value={value.source ?? ''} onChange={(e) => set({ source: e.target.value as TraceFilters['source'] })}>
          <option value="">{t('filters.any')}</option>
          {SOURCES.map((s) => (
            <option key={s} value={s}>
              {t(`source.${s}`)}
            </option>
          ))}
        </select>
      </HelpLabel>
      <HelpLabel help="deploy.trcKind" label={t('filters.kind')} className="block text-xs">
        <select className="input mt-1 w-full" value={value.kind ?? ''} onChange={(e) => set({ kind: e.target.value as TraceFilters['kind'] })}>
          <option value="">{t('filters.any')}</option>
          {SPAN_KINDS.map((k) => (
            <option key={k} value={k}>
              {t(`spanKind.${k}`)}
            </option>
          ))}
        </select>
      </HelpLabel>
      <HelpLabel help="deploy.trcFeedback" label={t('filters.feedback')} className="block text-xs">
        <select
          className="input mt-1 w-full"
          value={value.feedback ?? ''}
          onChange={(e) => set({ feedback: e.target.value as TraceFilters['feedback'] })}
        >
          <option value="">{t('filters.any')}</option>
          {FEEDBACK.map((f) => (
            <option key={f} value={f}>
              {t(`filters.feedbackOpt.${f}`)}
            </option>
          ))}
        </select>
      </HelpLabel>
      <HelpLabel help="deploy.trcRange" label={t('filters.from')} className="block text-xs">
        <input type="date" className="input mt-1 w-full" value={value.from ?? ''} onChange={(e) => set({ from: e.target.value })} />
      </HelpLabel>
      <HelpLabel help="deploy.trcRange" label={t('filters.to')} className="block text-xs">
        <input type="date" className="input mt-1 w-full" value={value.to ?? ''} onChange={(e) => set({ to: e.target.value })} />
      </HelpLabel>
      <HelpLabel help="deploy.trcMinMs" label={t('filters.minMs')} className="block text-xs">
        <input
          type="number"
          inputMode="numeric"
          min={0}
          className="input mt-1 w-full"
          value={value.min_ms ?? ''}
          onChange={(e) => set({ min_ms: e.target.value })}
        />
      </HelpLabel>
      {active && (
        <div className="col-span-2 flex items-end sm:col-span-1">
          <button type="button" className="btn-ghost text-xs" onClick={() => onChange(EMPTY)}>
            <X className="mr-1 inline h-3.5 w-3.5" aria-hidden />
            {t('filters.reset')}
          </button>
        </div>
      )}
    </form>
  );
}

const VIEWS = ['traces', 'online', 'settings'] as const;
type View = (typeof VIEWS)[number];

/** Traces | Online evaluation | Settings, kept in `?view=` so a reload stays on the same section. */
function ViewTabs({ view, onChange }: { view: View; onChange: (v: View) => void }) {
  const { t } = useTranslation('genai');
  return (
    <div role="tablist" aria-label={t('views.label')} className="flex gap-1 border-b border-ink-200 dark:border-ink-800">
      {VIEWS.map((v) => (
        <button
          key={v}
          type="button"
          role="tab"
          aria-selected={view === v}
          className={`-mb-px border-b-2 px-3 py-1.5 text-sm ${view === v ? 'border-brand-500 font-medium' : 'border-transparent text-ink-500'}`}
          onClick={() => onChange(v)}
        >
          {t(`views.${v}`)}
        </button>
      ))}
    </div>
  );
}

export interface TracesPanelProps {
  wsId: string;
  canWrite: boolean;
  isAdmin: boolean;
}

export function TracesPanel({ wsId, canWrite, isAdmin }: TracesPanelProps) {
  const { t } = useTranslation('genai');
  const [params, setParams] = useSearchParams();
  const [filters, setFilters] = useState<TraceFilters>(EMPTY);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [showSend, setShowSend] = useState(false);
  const [dialog, setDialog] = useState<'judge' | 'set' | null>(null);
  const [watching, setWatching] = useState<string | null>(null);
  const settled = useDebounced(filters, 300);
  const query = traceParams(settled);
  const config = useQuery({ queryKey: ['genai-config', wsId], queryFn: () => genaiApi.config(wsId) });
  const list = useQuery({
    queryKey: ['genai-traces', wsId, query, offset],
    queryFn: () => genaiApi.traces(wsId, settled, offset, PAGE),
    enabled: !!wsId,
    placeholderData: (prev) => prev,
  });
  const exporter = useMutation({
    mutationFn: async (format: 'jsonl' | 'csv') => {
      const { blob } = await fetchFile(traceExportPath(wsId, settled, format));
      saveBlob(blob, exportFilename(format));
    },
  });

  const traceId = params.get('trace');
  const open = (id: string | null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (id) next.set('trace', id);
        else next.delete('trace');
        return next;
      },
      { replace: true },
    );

  const raw = params.get('view');
  const view: View = VIEWS.find((v) => v === raw) ?? 'traces';
  const setView = (v: View) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (v === 'traces') next.delete('view');
        else next.set('view', v);
        next.delete('trace');
        return next;
      },
      { replace: true },
    );
  if (!traceId && view !== 'traces') {
    return (
      <div className="space-y-5">
        <ViewTabs view={view} onChange={setView} />
        {view === 'online' ? <OnlineEvalPanel wsId={wsId} canManage={isAdmin} /> : <TraceSettingsPanel wsId={wsId} />}
      </div>
    );
  }

  if (traceId) {
    return <TraceDetailView key={traceId} traceId={traceId} canWrite={canWrite} isAdmin={isAdmin} onBack={() => open(null)} />;
  }

  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const filtered = Object.keys(query).length > 0;
  const pageIds = items.map((i) => i.id);
  const allOnPage = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const toggle = (id: string) =>
    setSelected((cur) => {
      const next = new Set(cur);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const togglePage = () =>
    setSelected((cur) => {
      const next = new Set(cur);
      for (const id of pageIds) {
        if (allOnPage) next.delete(id);
        else next.add(id);
      }
      return next;
    });
  const ids = [...selected];

  return (
    <div className="space-y-5">
      <ViewTabs view={view} onChange={setView} />
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">
            {t('traces.title')} <HelpTip id="workspace.genaiTrace" />
          </h2>
          <p className="hint max-w-3xl">{t('traces.intro')}</p>
        </div>
        <button type="button" className="btn-secondary" aria-expanded={showSend} onClick={() => setShowSend((v) => !v)}>
          <Send className="mr-1 inline h-4 w-4" aria-hidden />
          {showSend ? t('traces.hideSend') : t('traces.send')}
        </button>
      </div>

      <Overview wsId={wsId} />
      {showSend && <SendTraces wsId={wsId} />}

      {watching && <JudgeProgress jobId={watching} canWrite={canWrite} onDismiss={() => setWatching(null)} />}

      <Filters
        value={filters}
        onChange={(f) => {
          setFilters(f);
          setOffset(0);
        }}
      />

      <div className="flex flex-wrap items-center gap-2">
        {canWrite && selected.size > 0 && (
          <>
            <span className="text-sm font-medium">{t('bulk.selected', { count: selected.size })}</span>
            <button type="button" className="btn-primary text-xs" disabled={!config.data} onClick={() => setDialog('judge')}>
              <Gavel className="mr-1 inline h-3.5 w-3.5" aria-hidden />
              {t('bulk.judge')}
            </button>
            <button type="button" className="btn-secondary text-xs" onClick={() => setDialog('set')}>
              <FlaskConical className="mr-1 inline h-3.5 w-3.5" aria-hidden />
              {t('bulk.toSet')}
            </button>
            <button type="button" className="btn-ghost text-xs" onClick={() => setSelected(new Set())}>
              {t('bulk.clear')}
            </button>
          </>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <span className="hidden text-xs text-ink-500 md:inline">{t('bulk.exportHint')}</span>
          <button type="button" className="btn-secondary text-xs" disabled={exporter.isPending} onClick={() => exporter.mutate('jsonl')}>
            <Download className="mr-1 inline h-3.5 w-3.5" aria-hidden />
            {t('bulk.exportJsonl')}
          </button>
          <button type="button" className="btn-secondary text-xs" disabled={exporter.isPending} onClick={() => exporter.mutate('csv')}>
            <Download className="mr-1 inline h-3.5 w-3.5" aria-hidden />
            {t('bulk.exportCsv')}
          </button>
        </div>
      </div>
      {exporter.isError && (
        <p role="alert" className="error">
          {errorMessage(exporter.error)}
        </p>
      )}

      {list.isError && (
        <div className="card space-y-3" role="alert">
          <ErrorBanner error={list.error} />
          <button type="button" className="btn-secondary" onClick={() => void list.refetch()}>
            {t('actions.retry')}
          </button>
        </div>
      )}
      {list.isLoading && <p className="hint">{t('traces.loading')}</p>}
      {list.data && items.length === 0 && !filtered && (
        <EmptyState
          icon={Activity}
          title={t('traces.emptyTitle')}
          description={t('traces.emptyBody')}
          action={showSend ? undefined : { label: t('traces.send'), onClick: () => setShowSend(true) }}
        />
      )}
      {list.data && items.length === 0 && filtered && <p className="hint">{t('traces.noMatch')}</p>}

      {items.length > 0 && (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm" aria-label={t('table.label')}>
              <thead className="border-b border-ink-200 bg-white text-xs text-ink-500 dark:border-ink-800 dark:bg-ink-900">
                <tr>
                  {canWrite && (
                    <th scope="col" className="w-8 px-3 py-2">
                      <input type="checkbox" aria-label={t('table.selectPage')} checked={allOnPage} onChange={togglePage} />
                    </th>
                  )}
                  <th scope="col" className="px-3 py-2 text-left font-medium">{t('table.name')}</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">{t('table.started')}</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">{t('table.duration')}</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">{t('table.status')}</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">{t('table.tokens')}</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">{t('table.cost')}</th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">{t('table.feedback')}</th>
                  <th scope="col" className="px-3 py-2 text-right font-medium">
                    <span className="inline-flex items-center gap-1">
                      {t('table.judge')} <HelpTip id="workspace.genaiJudge" />
                    </span>
                  </th>
                  <th scope="col" className="px-3 py-2 text-left font-medium">{t('table.origin')}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((tr) => {
                  const label = tr.name || tr.trace_id;
                  return (
                    <tr
                      key={tr.id}
                      className={`border-t border-ink-200 align-top hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-950/40 ${selected.has(tr.id) ? 'bg-accent-50/50 dark:bg-accent-950/20' : ''}`}
                    >
                      {canWrite && (
                        <td className="px-3 py-2">
                          <input
                            type="checkbox"
                            aria-label={t('table.select', { name: label })}
                            checked={selected.has(tr.id)}
                            onChange={() => toggle(tr.id)}
                          />
                        </td>
                      )}
                      <td className="max-w-[18rem] px-3 py-2">
                        <button type="button" className="text-left font-medium hover:underline" onClick={() => open(tr.id)}>
                          <span className="break-all" data-i18n-ignore>
                            {tr.name || t('table.unnamed')}
                          </span>
                        </button>
                        {tr.project_id && (
                          <span className="ml-2 align-middle">
                            <RestrictedBadge projectId={tr.project_id} />
                          </span>
                        )}
                        {tr.input_preview && (
                          <p className="truncate text-xs text-ink-500 dark:text-ink-400" data-i18n-ignore>
                            {tr.input_preview}
                          </p>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-ink-600 dark:text-ink-300">{formatDateTime(tr.started_at)}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{formatDuration(tr.duration_ms)}</td>
                      <td className="px-3 py-2">
                        <StatusPill status={tr.status} />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-right text-xs tabular-nums">
                        {t('table.tokensValue', { tin: formatInteger(tr.tokens_in), tout: formatInteger(tr.tokens_out) })}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{usd(tr.cost_usd)}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs">
                        {tr.thumbs_up > 0 && (
                          <span className="mr-2 inline-flex items-center gap-0.5 text-success-700 dark:text-success-400">
                            <ThumbsUp className="h-3.5 w-3.5" aria-hidden />
                            <span className="sr-only">{t('feedback.up')}</span>
                            {tr.thumbs_up}
                          </span>
                        )}
                        {tr.thumbs_down > 0 && (
                          <span className="inline-flex items-center gap-0.5 text-danger-700 dark:text-danger-400">
                            <ThumbsDown className="h-3.5 w-3.5" aria-hidden />
                            <span className="sr-only">{t('feedback.down')}</span>
                            {tr.thumbs_down}
                          </span>
                        )}
                        {tr.thumbs_up === 0 && tr.thumbs_down === 0 && <span className="text-ink-400">-</span>}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">{score(tr.judge_score)}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-ink-600 dark:text-ink-300">
                        {t(`source.${tr.source}`)}
                        {tr.service && (
                          <span className="block text-ink-500" data-i18n-ignore>
                            {tr.service}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Pagination
            page={Math.floor(offset / PAGE)}
            total={total}
            pageSize={PAGE}
            onPage={(p) => setOffset(p * PAGE)}
            className="border-t border-ink-200 px-4 py-2 dark:border-ink-800"
          />
        </div>
      )}

      <JudgeRuns wsId={wsId} canWrite={canWrite} />

      {dialog === 'judge' && config.data && (
        <JudgeDialog
          open
          onClose={() => setDialog(null)}
          wsId={wsId}
          traceIds={ids}
          config={config.data}
          onStarted={(job: JudgeJob) => {
            setWatching(job.id);
            setSelected(new Set());
          }}
        />
      )}
      {dialog === 'set' && <EvalSetDialog open onClose={() => setDialog(null)} wsId={wsId} traceIds={ids} />}
    </div>
  );
}
