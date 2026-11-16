/**
 * /workspaces/:wsId/projects/:projectId/analyses — Phase 11
 * statistical computing surface.
 *
 * Three modes in one page:
 *
 * 1. **List** (default) — every saved Analysis in this project + a
 *    "Quick run" launcher that drops you into mode 2.
 * 2. **Wizard** — pick a kind, fill in a typed form (column pickers
 *    + alpha + procedure-specific knobs), preview against a transient
 *    run, save when happy.
 * 3. **Result** — for an executed Analysis, render the uniform
 *    envelope (test statistic / p-value / effect size + interpretation
 *    + table + Plotly figure).
 */

import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, ChevronRight } from 'lucide-react';
import {
  analysesApi,
  dataSourcesApi,
} from '@/api/endpoints';
import { BackButton } from '@/components/BackButton';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import type { AnalysisKind, AnalysisResult } from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { EMPTY_VALUE, formatDateTime, formatFixed, formatInteger, formatNumber } from '@/i18n/format';

const KINDS: AnalysisKind[] = [
  'ttest',
  'welch_ttest',
  'paired_ttest',
  'mannwhitney',
  'anova_oneway',
  'kruskal',
  'chi2',
  'ols',
  'kaplan_meier',
  'logrank',
  'cox_ph',
  'arima',
  'prophet',
];

const KIND_CATEGORIES: {
  id: 'compareTwo' | 'compareMany' | 'categorical' | 'regression' | 'survival' | 'forecasting';
  kinds: AnalysisKind[];
}[] = [
  { id: 'compareTwo', kinds: ['ttest', 'welch_ttest', 'paired_ttest', 'mannwhitney'] },
  { id: 'compareMany', kinds: ['anova_oneway', 'kruskal'] },
  { id: 'categorical', kinds: ['chi2'] },
  { id: 'regression', kinds: ['ols'] },
  { id: 'survival', kinds: ['kaplan_meier', 'logrank', 'cox_ph'] },
  { id: 'forecasting', kinds: ['arima', 'prophet'] },
];

type Mode =
  | { kind: 'list' }
  | { kind: 'wizard'; analysisKind: AnalysisKind | null }
  | { kind: 'result'; analysisId: string };

export function Analyses() {
  const { wsId = '', projectId = '' } = useParams<{
    wsId: string;
    projectId: string;
  }>();
  const { t } = useTranslation('workspaces');
  const [mode, setMode] = useState<Mode>({ kind: 'list' });

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('analyses.title')}
        subtitle={t('analyses.subtitle')}
        breadcrumb={<BackButton />}
      />

      {mode.kind === 'list' && (
        <AnalysisList
          projectId={projectId}
          onNew={(k) => setMode({ kind: 'wizard', analysisKind: k })}
          onOpen={(id) => setMode({ kind: 'result', analysisId: id })}
        />
      )}
      {mode.kind === 'wizard' && (
        <AnalysisWizard
          projectId={projectId}
          wsId={wsId}
          initialKind={mode.analysisKind}
          onCancel={() => setMode({ kind: 'list' })}
          onSaved={(id) => setMode({ kind: 'result', analysisId: id })}
        />
      )}
      {mode.kind === 'result' && (
        <AnalysisResultPane
          analysisId={mode.analysisId}
          onBack={() => setMode({ kind: 'list' })}
        />
      )}
    </div>
  );
}

// ─────────────────────────────────────────── list

function AnalysisList({
  projectId,
  onNew,
  onOpen,
}: {
  projectId: string;
  onNew: (k: AnalysisKind | null) => void;
  onOpen: (id: string) => void;
}) {
  const { t } = useTranslation('workspaces');
  const list = useQuery({
    queryKey: ['analyses', 'for-project', projectId],
    queryFn: () => analysesApi.forProject(projectId),
    enabled: !!projectId,
  });
  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, list.data?.length ?? 0);

  return (
    <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <section>
        <h2 className="h-section mb-3">{t('analyses.startTitle')}</h2>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-1">
          {KIND_CATEGORIES.map((cat) => (
            <div
              key={cat.id}
              className="card"
            >
              <p className="text-sm font-semibold mb-2">{t(`analyses.categories.${cat.id}`)}</p>
              <div className="flex flex-wrap gap-2">
                {cat.kinds.map((k) => (
                  <button
                    key={k}
                    type="button"
                    className="pill-neutral hover:bg-accent-50 dark:hover:bg-accent-500/15 hover:text-accent-700 dark:hover:text-accent-300"
                    onClick={() => onNew(k)}
                  >
                    {t(`analyses.kinds.${k}`)}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>

      <section>
        <h2 className="h-section mb-3">
          {t('analyses.savedTitle', { total: list.data?.length ?? 0 })}
        </h2>
        {list.isLoading && (
          <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
        )}
        {list.data && list.data.length === 0 && (
          <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-8 text-center">
            <p className="text-sm text-ink-500">
              {t('analyses.savedEmpty')}
            </p>
          </div>
        )}
        {list.data && list.data.length > 0 && (
          <div className="card overflow-hidden p-0">
            <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('fields.name', { ns: 'common' })}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('analyses.kindColumn')}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('fields.created', { ns: 'common' })}</th>
                  <th className="px-4 py-2 text-right" />
                </tr>
              </thead>
              <tbody>
                {paginate(list.data, page).map((a) => (
                  <tr
                    key={a.id}
                    className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40 cursor-pointer"
                    onClick={() => onOpen(a.id)}
                  >
                    <td className="px-4 py-2 font-medium">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpen(a.id);
                        }}
                        className="text-left text-ink-900 dark:text-ink-100 hover:underline focus-visible:underline"
                      >
                        {a.name}
                      </button>
                    </td>
                    <td className="px-4 py-2">
                      <span className="pill-neutral">{t(`analyses.kinds.${a.kind}`, { defaultValue: a.kind })}</span>
                    </td>
                    <td className="px-4 py-2 text-xs text-ink-500">
                      {a.created_at
                        ? formatDateTime(a.created_at)
                        : EMPTY_VALUE}
                    </td>
                    <td className="px-4 py-2 text-right">
                      <ChevronRight size={16} className="inline text-ink-500 dark:text-ink-400" aria-hidden />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        )}
        <Pagination page={page} total={list.data?.length ?? 0} onPage={setPage} className="mt-3" />
      </section>
    </div>
  );
}

// ─────────────────────────────────────────── wizard

type ParamLabel =
  | 'groupingColumn'
  | 'measureColumn'
  | 'columnA'
  | 'columnB'
  | 'responseColumn'
  | 'predictors'
  | 'timeColumn'
  | 'eventColumn'
  | 'groupColumnOptional'
  | 'groupColumn'
  | 'covariates'
  | 'seriesColumn'
  | 'order'
  | 'horizon'
  | 'dateColumn'
  | 'valueColumn'
  | 'horizonDays';

const KIND_PARAM_FIELDS: Record<AnalysisKind, { name: string; label: ParamLabel; placeholder?: string }[]> = {
  ttest: [
    { name: 'grouping_column', label: 'groupingColumn' },
    { name: 'measure_column', label: 'measureColumn' },
  ],
  welch_ttest: [
    { name: 'grouping_column', label: 'groupingColumn' },
    { name: 'measure_column', label: 'measureColumn' },
  ],
  paired_ttest: [
    { name: 'column_a', label: 'columnA' },
    { name: 'column_b', label: 'columnB' },
  ],
  mannwhitney: [
    { name: 'grouping_column', label: 'groupingColumn' },
    { name: 'measure_column', label: 'measureColumn' },
  ],
  anova_oneway: [
    { name: 'grouping_column', label: 'groupingColumn' },
    { name: 'measure_column', label: 'measureColumn' },
  ],
  kruskal: [
    { name: 'grouping_column', label: 'groupingColumn' },
    { name: 'measure_column', label: 'measureColumn' },
  ],
  chi2: [
    { name: 'column_a', label: 'columnA' },
    { name: 'column_b', label: 'columnB' },
  ],
  ols: [
    { name: 'response', label: 'responseColumn' },
    { name: 'predictors', label: 'predictors' },
  ],
  kaplan_meier: [
    { name: 'time_column', label: 'timeColumn' },
    { name: 'event_column', label: 'eventColumn' },
    { name: 'group_column', label: 'groupColumnOptional' },
  ],
  logrank: [
    { name: 'time_column', label: 'timeColumn' },
    { name: 'event_column', label: 'eventColumn' },
    { name: 'group_column', label: 'groupColumn' },
  ],
  cox_ph: [
    { name: 'time_column', label: 'timeColumn' },
    { name: 'event_column', label: 'eventColumn' },
    { name: 'covariates', label: 'covariates' },
  ],
  arima: [
    { name: 'column', label: 'seriesColumn' },
    { name: 'order', label: 'order', placeholder: '1,1,1' },
    { name: 'horizon', label: 'horizon', placeholder: '10' },
  ],
  prophet: [
    { name: 'date_column', label: 'dateColumn' },
    { name: 'value_column', label: 'valueColumn' },
    { name: 'horizon_days', label: 'horizonDays', placeholder: '30' },
  ],
};

function parseParam(name: string, raw: string): unknown {
  // Comma-separated lists.
  if (name === 'predictors' || name === 'covariates') {
    return raw
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
  }
  if (name === 'order') {
    return raw
      .split(',')
      .map((s) => parseInt(s.trim(), 10))
      .filter((v) => !Number.isNaN(v));
  }
  if (name === 'horizon' || name === 'horizon_days') {
    const n = Number(raw);
    return Number.isFinite(n) ? n : raw;
  }
  return raw;
}

function AnalysisWizard({
  projectId,
  wsId,
  initialKind,
  onCancel,
  onSaved,
}: {
  projectId: string;
  wsId: string;
  initialKind: AnalysisKind | null;
  onCancel: () => void;
  onSaved: (id: string) => void;
}) {
  const { t } = useTranslation('workspaces');
  const [kind, setKind] = useState<AnalysisKind>(initialKind ?? 'ttest');
  const [name, setName] = useState('');
  const [dataSourceId, setDataSourceId] = useState('');
  const [fieldValues, setFieldValues] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<AnalysisResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const dataSources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });

  const fields = KIND_PARAM_FIELDS[kind];
  const params = useMemo<Record<string, unknown>>(
    () =>
      Object.fromEntries(
        fields.map((f) => [f.name, parseParam(f.name, fieldValues[f.name] ?? '')]),
      ),
    [fields, fieldValues],
  );

  const previewMutation = useMutation({
    mutationFn: async () =>
      analysesApi.runOnce({
        kind,
        params,
        data_source_id: dataSourceId || undefined,
      }),
    onSuccess: (data) => {
      setPreview(data.result);
      setError(null);
    },
    onError: (e) => {
      setError((e as Error).message);
      setPreview(null);
    },
  });

  const saveMutation = useMutation({
    mutationFn: async () =>
      analysesApi.create(projectId, {
        name: name.trim(),
        kind,
        params,
        data_source_id: dataSourceId || undefined,
      }),
    onSuccess: (data) => onSaved(data.id),
  });

  const csvs = useMemo(
    () => (dataSources.data ?? []).filter((d) => d.kind === 'csv_upload'),
    [dataSources.data],
  );

  return (
    <div className="space-y-6">
      <header className="flex items-baseline justify-between">
        <h2 className="h-section">
          {t('analyses.wizardTitle', { kind: t(`analyses.kinds.${kind}`) })}
        </h2>
        <button type="button" className="btn-secondary" onClick={onCancel}>
          {t('actions.cancel', { ns: 'common' })}
        </button>
      </header>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <section className="card space-y-4">
          <label className="field">
            <span className="muted small">{t('analyses.procedure')}</span>
            <select
              className="input w-full"
              value={kind}
              onChange={(e) => {
                setKind(e.target.value as AnalysisKind);
                setFieldValues({});
                setPreview(null);
              }}
            >
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`analyses.kinds.${k}`)}
                </option>
              ))}
            </select>
          </label>

          <label className="field">
            <span className="muted small">{t('fields.name', { ns: 'common' })}</span>
            <input
              className="input w-full"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t('analyses.namePlaceholder')}
            />
          </label>

          <label className="field">
            <span className="muted small">{t('analyses.dataSource')}</span>
            <select
              className="input w-full"
              value={dataSourceId}
              onChange={(e) => setDataSourceId(e.target.value)}
            >
              <option value="">{t('analyses.dataSourcePlaceholder')}</option>
              {csvs.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </label>

          <div className="border-t border-ink-200 dark:border-ink-800 pt-3">
            <p className="muted small mb-2">{t('analyses.parameters')}</p>
            <div className="space-y-2">
              {fields.map((f) => (
                <label key={f.name} className="field">
                  <span className="muted small">{t(`analyses.params.${f.label}`)}</span>
                  <input
                    className="input w-full"
                    value={fieldValues[f.name] ?? ''}
                    placeholder={f.placeholder}
                    onChange={(e) =>
                      setFieldValues((s) => ({
                        ...s,
                        [f.name]: e.target.value,
                      }))
                    }
                  />
                </label>
              ))}
            </div>
          </div>

          <div className="flex gap-2 pt-2">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => previewMutation.mutate()}
              disabled={!dataSourceId || previewMutation.isPending}
            >
              {previewMutation.isPending ? t('analyses.running') : t('analyses.preview')}
            </button>
            <button
              type="button"
              className="btn-primary"
              onClick={() => saveMutation.mutate()}
              disabled={
                !name.trim() ||
                !dataSourceId ||
                saveMutation.isPending
              }
            >
              {saveMutation.isPending ? t('states.saving', { ns: 'common' }) : t('actions.save', { ns: 'common' })}
            </button>
          </div>

          {error && (
            <div className="text-xs text-danger-600">{error}</div>
          )}
        </section>

        <section>
          {preview ? (
            <AnalysisResultCard result={preview} />
          ) : (
            <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-8 text-center">
              <p className="text-sm text-ink-500">
                {t('analyses.previewEmpty')}
              </p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

// ─────────────────────────────────────────── result pane

function AnalysisResultPane({
  analysisId,
  onBack,
}: {
  analysisId: string;
  onBack: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const analysis = useQuery({
    queryKey: ['analyses', 'detail', analysisId],
    queryFn: () => analysesApi.get(analysisId),
  });
  const results = useQuery({
    queryKey: ['analyses', 'results', analysisId],
    queryFn: () => analysesApi.results(analysisId),
  });
  const run = useMutation({
    mutationFn: () => analysesApi.run(analysisId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['analyses', 'results', analysisId] });
    },
  });

  const latest = results.data?.[0]?.metrics ?? null;

  return (
    <div className="space-y-6">
      <header className="flex items-baseline justify-between">
        <div>
          <button
            type="button"
            className="text-sm text-ink-500 hover:text-ink-900 dark:hover:text-ink-50"
            onClick={onBack}
          >
            <ArrowLeft className="mr-1 inline h-3.5 w-3.5" aria-hidden />
            {t('analyses.backToList')}
          </button>
          <h2 className="h-section mt-1">
            {analysis.data?.name ?? '…'}{' '}
            <span className="text-ink-500 dark:text-ink-400 font-normal">
              · {t(`analyses.kinds.${analysis.data?.kind ?? 'ttest'}`)}
            </span>
          </h2>
        </div>
        <button
          type="button"
          className="btn-primary"
          onClick={() => run.mutate()}
          disabled={run.isPending}
        >
          {run.isPending ? t('analyses.running') : t('analyses.runAgain')}
        </button>
      </header>

      {latest ? (
        <AnalysisResultCard result={latest} />
      ) : (
        <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-8 text-center">
          <p className="text-sm text-ink-500">
            {t('analyses.resultsEmpty')}
          </p>
        </div>
      )}

      <section>
        <h3 className="h-section mb-3">
          {t('analyses.historyTitle', { total: results.data?.length ?? 0 })}
        </h3>
        {results.data && results.data.length > 0 && (
          <div className="card overflow-hidden p-0">
            <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('analyses.historyWhen')}</th>
                  <th className="px-4 py-2 text-right font-medium">{t('analyses.historyStat')}</th>
                  <th className="px-4 py-2 text-right font-medium">{t('analyses.pValue')}</th>
                  <th className="px-4 py-2 text-right font-medium">
                    {t('analyses.historyDuration')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {results.data.map((r) => (
                  <tr
                    key={r.run_id}
                    className="border-t border-ink-200 dark:border-ink-800"
                  >
                    <td className="px-4 py-2 text-xs text-ink-500">
                      {r.started_at
                        ? formatDateTime(r.started_at)
                        : EMPTY_VALUE}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {r.metrics?.test_statistic !== null && r.metrics?.test_statistic !== undefined
                        ? formatFixed(r.metrics.test_statistic, 4)
                        : EMPTY_VALUE}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {r.metrics?.p_value !== null && r.metrics?.p_value !== undefined
                        ? formatScientific(r.metrics.p_value)
                        : EMPTY_VALUE}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {r.duration_ms ? t('analyses.durationMs', { value: formatInteger(r.duration_ms) }) : EMPTY_VALUE}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

// ─────────────────────────────────────────── result card

function AnalysisResultCard({ result }: { result: AnalysisResult }) {
  const { t } = useTranslation('workspaces');
  return (
    <div className="card space-y-4">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Stat label={t('analyses.testStatistic')} value={result.test_statistic} />
        <Stat
          label={t('analyses.pValue')}
          value={result.p_value}
          format={(v) => (v < 0.001 ? formatScientific(v) : formatFixed(v, 4))}
        />
        <Stat
          label={result.effect_size_name ?? t('analyses.effectSize')}
          value={result.effect_size}
        />
        <Stat
          label={t('analyses.confidenceInterval')}
          value={
            result.ci_low !== null && result.ci_high !== null
              ? `${formatFixed(result.ci_low, 3)} … ${formatFixed(result.ci_high, 3)}`
              : null
          }
        />
      </div>
      {result.interpretation && (
        <p className="text-sm border-l-2 border-accent-500 pl-3 text-ink-700 dark:text-ink-300">
          {result.interpretation}
        </p>
      )}
      {result.figure && (
        <div className="rounded-lg border border-ink-200 dark:border-ink-800 p-2">
          <PlotlyFigure figure={result.figure} showDataTable={false} />
        </div>
      )}
      {result.table.length > 0 && (
        <div className="overflow-x-auto" data-i18n-ignore>
          <table className="w-full text-xs">
            <thead className="text-ink-500">
              <tr>
                {Object.keys(result.table[0]).map((c) => (
                  <th key={c} className="px-2 py-1 text-left font-medium">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.table.map((row, i) => (
                <tr key={i} className="border-t border-ink-200 dark:border-ink-800">
                  {Object.keys(result.table[0]).map((c) => (
                    <td key={c} className="px-2 py-1 tabular-nums">
                      {formatCell(row[c])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Stat({
  label,
  value,
  format,
}: {
  label: string;
  value: number | string | null;
  format?: (v: number) => string;
}) {
  return (
    <div>
      <p className="muted small">{label}</p>
      <p className="text-base font-semibold tabular-nums mt-1">
        {value === null || value === undefined
          ? EMPTY_VALUE
          : typeof value === 'number'
            ? format
              ? format(value)
              : formatFixed(value, 4)
            : value}
      </p>
    </div>
  );
}

function formatCell(v: unknown): string {
  if (v === null || v === undefined) return EMPTY_VALUE;
  if (typeof v === 'number') return formatFixed(v, 4);
  return String(v);
}

/** p-values and other tiny numbers: `1.23E-5` in the interface locale. */
function formatScientific(v: number): string {
  return formatNumber(v, { notation: 'scientific', maximumFractionDigits: 2 });
}
