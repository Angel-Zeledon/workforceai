/**
 * /workspaces/:wsId/projects/:projectId/analyses — Phase 11
 * statistical computing surface.
 *
 * Three modes in one page, kept in the URL (`?mode=new&kind=ttest`,
 * `?mode=result&id=…`) so Back and a refresh keep the view:
 *
 * 1. **List** (default) — every saved Analysis in this project + a
 *    "Start a new analysis" launcher that drops you into mode 2.
 * 2. **Wizard** — pick a kind, fill in a typed form (column pickers
 *    + procedure-specific knobs), preview against a transient
 *    run, save when happy.
 * 3. **Result** — for an executed Analysis, render the uniform
 *    envelope (test statistic / p-value / effect size + interpretation
 *    + table + Plotly figure).
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMemo, useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, ChevronRight, Pencil, Trash2 } from 'lucide-react';
import { analysesApi, dataSourcesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import type { AnalysisKind, AnalysisResult } from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { WithHelp, type HelpId } from '@/components/ui/HelpTip';

import { OverflowMenu } from '@/components/ui/OverflowMenu';
import { Pagination } from '@/components/ui/Pagination';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { clampPage, paginate } from '@/components/ui/paginate';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { i18n } from '@/i18n';
import { EMPTY_VALUE, formatDateTime, formatFixed, formatInteger } from '@/i18n/format';
import {
  KIND_PARAM_FIELDS,
  TABULAR_SOURCE_KINDS,
  analysisInterpretation,
  buildParams,
  fieldsToFix,
  formatScientific,
  type FieldValue,
  type ParamField,
  type Translate,
} from './Analyses.helpers';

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

export function Analyses() {
  const { wsId = '', projectId = '' } = useParams<{
    wsId: string;
    projectId: string;
  }>();
  const { t } = useTranslation('workspaces');
  const [params, setParams] = useSearchParams();

  const modeParam = params.get('mode');
  const kindParam = params.get('kind') as AnalysisKind | null;
  const idParam = params.get('id');
  const initialKind = kindParam && KINDS.includes(kindParam) ? kindParam : null;

  const go = (next: Record<string, string> | null, replace = false) =>
    setParams(next ?? {}, { replace });

  return (
    <div className="space-y-6">
      <PageHeader title={t('analyses.title')} meta={t('analyses.subtitle')} />

      {modeParam === 'new' && (
        <AnalysisWizard
          projectId={projectId}
          wsId={wsId}
          initialKind={initialKind}
          onCancel={() => go(null)}
          onSaved={(id) => go({ mode: 'result', id }, true)}
        />
      )}
      {modeParam === 'result' && idParam && (
        <AnalysisResultPane
          analysisId={idParam}
          projectId={projectId}
          onBack={() => go(null)}
        />
      )}
      {modeParam !== 'new' && !(modeParam === 'result' && idParam) && (
        <AnalysisList
          projectId={projectId}
          onNew={(k) => go(k ? { mode: 'new', kind: k } : { mode: 'new' })}
          onOpen={(id) => go({ mode: 'result', id })}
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
  const { canEdit } = useProjectAccess(projectId);
  const list = useQuery({
    queryKey: ['analyses', 'for-project', projectId],
    queryFn: () => analysesApi.forProject(projectId),
    enabled: !!projectId,
  });
  const [pageRaw, setPage] = useState(0);
  const total = list.data?.length ?? 0;
  const page = clampPage(pageRaw, total);

  return (
    <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <section>
        <h2 className="h-section mb-3">{t('analyses.startTitle')}</h2>
        {!canEdit && (
          <p className="mb-3 text-sm text-ink-500 dark:text-ink-400">{t('analyses.viewerNote')}</p>
        )}
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-1">
          {KIND_CATEGORIES.map((cat) => (
            <div key={cat.id} className="card">
              <p className="mb-2 text-sm font-semibold">{t(`analyses.categories.${cat.id}`)}</p>
              <div className="flex flex-wrap gap-2">
                {cat.kinds.map((k) => (
                  <button
                    key={k}
                    type="button"
                    disabled={!canEdit}
                    className="pill-neutral hover:bg-accent-50 hover:text-accent-700 disabled:cursor-not-allowed disabled:opacity-60 dark:hover:bg-accent-500/15 dark:hover:text-accent-300"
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
          {t('analyses.savedTitle', { total: formatInteger(total) })}
        </h2>
        {list.isLoading && (
          <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
        )}
        {list.isError && (
          <RetryErrorCard
            title={t('analyses.listFailed')}
            error={list.error}
            onRetry={() => void list.refetch()}
          />
        )}
        {list.data && list.data.length === 0 && (
          <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
            <p className="text-sm text-ink-500">{t('analyses.savedEmpty')}</p>
          </div>
        )}
        {list.data && list.data.length > 0 && (
          <div className="card overflow-hidden p-0">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b border-ink-200 bg-white text-ink-500 dark:border-ink-800 dark:bg-ink-900">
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
                      className="cursor-pointer border-t border-ink-200 hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-950/40"
                      onClick={() => onOpen(a.id)}
                    >
                      <td className="px-4 py-2 font-medium">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onOpen(a.id);
                          }}
                          className="text-left text-ink-900 hover:underline focus-visible:underline dark:text-ink-100"
                        >
                          {a.name}
                        </button>
                      </td>
                      <td className="px-4 py-2">
                        <span className="pill-neutral">
                          {t(`analyses.kinds.${a.kind}`, { defaultValue: a.kind })}
                        </span>
                      </td>
                      <td className="px-4 py-2 text-xs text-ink-500">
                        {a.created_at ? formatDateTime(a.created_at) : EMPTY_VALUE}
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
        <Pagination page={page} total={total} onPage={setPage} className="mt-3" />
      </section>
    </div>
  );
}

// ─────────────────────────────────────────── wizard

const PARAM_HELP: Record<string, HelpId> = {
  groupingColumn: 'analysis.anGroupingColumn',
  measureColumn: 'analysis.anMeasureColumn',
  columnA: 'analysis.anColumnPair',
  columnB: 'analysis.anColumnPair',
  responseColumn: 'analysis.anResponse',
  predictors: 'analysis.anPredictors',
  timeColumn: 'analysis.anTimeColumn',
  eventColumn: 'analysis.anEventColumn',
  groupColumnOptional: 'analysis.anGroupColumn',
  groupColumn: 'analysis.anGroupColumn',
  covariates: 'analysis.anCovariates',
  seriesColumn: 'analysis.anSeriesColumn',
  order: 'analysis.anOrder',
  horizon: 'analysis.anHorizon',
  horizonDays: 'analysis.anHorizon',
  dateColumn: 'analysis.anDateColumn',
  valueColumn: 'analysis.anValueColumn',
};

/** A parameter's label with its "?" when the parameter is known. */
function ParamLabel({ help, label, children }: { help?: HelpId; label: string; children: ReactNode }) {
  if (help) {
    return (
      <HelpLabel help={help} label={<span className="muted small">{label}</span>} className="field">
        {children}
      </HelpLabel>
    );
  }
  return (
    <label className="field">
      <span className="muted small">{label}</span>
      {children}
    </label>
  );
}

function FieldInput({
  field,
  columns,
  value,
  onChange,
}: {
  field: ParamField;
  /** Column names of the chosen data source, or null when they are unknown (typing instead). */
  columns: string[] | null;
  value: FieldValue | undefined;
  onChange: (v: FieldValue) => void;
}) {
  const { t } = useTranslation('workspaces');
  const label = t(`analyses.params.${field.label}`);
  const help = PARAM_HELP[field.label];
  const typedList = typeof value === 'string' ? value : ((value as string[] | undefined) ?? []).join(',');

  if (field.type === 'columns' && columns) {
    const picked = new Set(Array.isArray(value) ? value : []);
    return (
      <fieldset className="field">
        <legend className="muted small">{help ? <WithHelp id={help}>{label}</WithHelp> : label}</legend>
        <div className="mt-1 max-h-40 space-y-1 overflow-y-auto rounded-lg border border-ink-200 p-2 dark:border-ink-800">
          {columns.map((c) => (
            <label key={c} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={picked.has(c)}
                onChange={(e) => {
                  const next = new Set(picked);
                  if (e.target.checked) next.add(c);
                  else next.delete(c);
                  onChange(columns.filter((x) => next.has(x)));
                }}
              />
              <span className="break-all">{c}</span>
            </label>
          ))}
        </div>
      </fieldset>
    );
  }

  if (field.type === 'column' && columns) {
    return (
      <ParamLabel help={help} label={label}>
        <select
          className="input w-full"
          value={typeof value === 'string' ? value : ''}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="">
            {field.required ? t('analyses.pickColumn') : t('analyses.optionalNone')}
          </option>
          {columns.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </ParamLabel>
    );
  }

  // Free text: order / integer knobs, or column names when they could not be read.
  const isList = field.type === 'columns';
  return (
    <ParamLabel help={help} label={label}>
      <input
        className="input w-full"
        inputMode={field.type === 'int' ? 'numeric' : undefined}
        value={isList ? typedList : typeof value === 'string' ? value : ''}
        placeholder={field.placeholder}
        onChange={(e) =>
          onChange(
            isList
              ? e.target.value
                  .split(',')
                  .map((s) => s.trim())
                  .filter(Boolean)
              : e.target.value,
          )
        }
      />
    </ParamLabel>
  );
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
  const qc = useQueryClient();
  const { canEdit } = useProjectAccess(projectId);
  const [kind, setKind] = useState<AnalysisKind>(initialKind ?? 'ttest');
  const [name, setName] = useState('');
  const [dataSourceId, setDataSourceId] = useState('');
  const [fieldValues, setFieldValues] = useState<Record<string, FieldValue>>({});
  const [preview, setPreview] = useState<AnalysisResult | null>(null);

  const dataSources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });
  const sources = useMemo(
    () => (dataSources.data ?? []).filter((d) => TABULAR_SOURCE_KINDS.includes(d.kind)),
    [dataSources.data],
  );

  // Column names of the chosen source, so parameters are pickers, not free text.
  const profile = useQuery({
    queryKey: ['analyses', 'columns', dataSourceId],
    queryFn: () => dataSourcesApi.profile(dataSourceId, 1),
    enabled: !!dataSourceId,
    staleTime: 60_000,
    retry: false,
  });
  const columns = useMemo(
    () => (profile.data ? profile.data.columns.map((c) => c.name) : null),
    [profile.data],
  );

  const fields = KIND_PARAM_FIELDS[kind];
  const params = useMemo(() => buildParams(fields, fieldValues), [fields, fieldValues]);
  const toFix = useMemo(() => fieldsToFix(fields, fieldValues), [fields, fieldValues]);

  const previewMutation = useMutation({
    mutationFn: () => analysesApi.runOnce({ kind, params, data_source_id: dataSourceId || undefined }),
    onSuccess: (data) => setPreview(data.result),
    onError: () => setPreview(null),
  });

  const saveMutation = useMutation({
    mutationFn: () =>
      analysesApi.create(projectId, {
        name: name.trim(),
        kind,
        params,
        data_source_id: dataSourceId || undefined,
      }),
    onSuccess: (data) => {
      void qc.invalidateQueries({ queryKey: ['analyses', 'for-project', projectId] });
      onSaved(data.id);
    },
  });

  const waitingForColumns = !!dataSourceId && profile.isLoading;
  const previewReason = !dataSourceId
    ? t('analyses.reason.noSource')
    : toFix.length > 0
      ? t('analyses.reason.fields', {
          fields: toFix.map((f) => t(`analyses.params.${f.label}`)).join(', '),
        })
      : null;
  const saveReason = previewReason ?? (!name.trim() ? t('analyses.reason.noName') : null);
  const reason = saveReason;
  const previewDisabled = !canEdit || previewReason !== null || previewMutation.isPending;
  const saveDisabled = !canEdit || saveReason !== null || saveMutation.isPending;
  const error = previewMutation.isError
    ? errorMessage(previewMutation.error)
    : saveMutation.isError
      ? errorMessage(saveMutation.error)
      : null;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="h-section">
          {t('analyses.wizardTitle', { kind: t(`analyses.kinds.${kind}`) })}
        </h2>
        <button type="button" className="btn-secondary" onClick={onCancel}>
          {t('actions.cancel', { ns: 'common' })}
        </button>
      </header>

      {!canEdit && <p className="text-sm text-ink-500 dark:text-ink-400">{t('analyses.viewerNote')}</p>}

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <section className="card space-y-4">
<HelpLabel help="data.procedure" label={<span className="muted small">{t('analyses.procedure')}</span>} className="field">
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
          </HelpLabel>

<HelpLabel help="analysis.anName" label={<span className="muted small">{t('fields.name', { ns: 'common' })}</span>} className="field">
            <input
              className="input w-full"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t('analyses.namePlaceholder')}
            />
          </HelpLabel>

<HelpLabel help="data.dataSource" label={<span className="muted small">{t('analyses.dataSource')}</span>} className="field">
            <select
              className="input w-full"
              value={dataSourceId}
              onChange={(e) => {
                setDataSourceId(e.target.value);
                setFieldValues({});
                setPreview(null);
              }}
            >
              <option value="">{t('analyses.dataSourcePlaceholder')}</option>
              {sources.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </HelpLabel>
          {dataSources.isError && (
            <RetryErrorCard error={dataSources.error} onRetry={() => void dataSources.refetch()} />
          )}
          {dataSources.data && sources.length === 0 && (
            <p className="text-sm text-ink-500 dark:text-ink-400">{t('analyses.dataSourceEmpty')}</p>
          )}

          <div className="border-t border-ink-200 pt-3 dark:border-ink-800">
            <p className="muted small mb-2">
              <WithHelp id="analysis.anParameters">{t('analyses.parameters')}</WithHelp>
            </p>
            {waitingForColumns && (
              <p className="text-sm text-ink-500" role="status">
                {t('analyses.columnsLoading')}
              </p>
            )}
            {profile.isError && (
              <p className="mb-2 text-sm text-ink-500 dark:text-ink-400">{t('analyses.columnsFailed')}</p>
            )}
            <div className="space-y-2">
              {fields.map((f) => (
                <FieldInput
                  key={f.name}
                  field={f}
                  columns={columns}
                  value={fieldValues[f.name]}
                  onChange={(v) => setFieldValues((s) => ({ ...s, [f.name]: v }))}
                />
              ))}
            </div>
          </div>

          <div className="flex flex-wrap gap-2 pt-2">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                saveMutation.reset();
                previewMutation.mutate();
              }}
              disabled={previewDisabled}
            >
              {previewMutation.isPending ? t('analyses.running') : t('analyses.preview')}
            </button>
            <button
              type="button"
              className="btn-primary"
              onClick={() => {
                previewMutation.reset();
                saveMutation.mutate();
              }}
              disabled={saveDisabled}
            >
              {saveMutation.isPending ? t('states.saving', { ns: 'common' }) : t('actions.save', { ns: 'common' })}
            </button>
          </div>
          {canEdit && reason && (
            <p className="text-xs text-ink-500 dark:text-ink-400" data-testid="wizard-reason">
              {reason}
            </p>
          )}

          {error && (
            <div role="alert" className="text-sm text-danger-700 dark:text-danger-400">
              {error}
            </div>
          )}
        </section>

        <section>
          {preview ? (
            <AnalysisResultCard result={preview} />
          ) : (
            <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
              <p className="text-sm text-ink-500">{t('analyses.previewEmpty')}</p>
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
  projectId,
  onBack,
}: {
  analysisId: string;
  projectId: string;
  onBack: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const { canEdit } = useProjectAccess(projectId);
  const [renameOpen, setRenameOpen] = useState(false);
  const [newName, setNewName] = useState('');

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
      void qc.invalidateQueries({ queryKey: ['analyses', 'results', analysisId] });
    },
  });
  const rename = useMutation({
    mutationFn: (name: string) => analysesApi.patch(analysisId, { name }),
    onSuccess: () => {
      setRenameOpen(false);
      void qc.invalidateQueries({ queryKey: ['analyses', 'detail', analysisId] });
      void qc.invalidateQueries({ queryKey: ['analyses', 'for-project', projectId] });
    },
  });
  const remove = useMutation({
    mutationFn: () => analysesApi.delete(analysisId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['analyses', 'for-project', projectId] });
      qc.removeQueries({ queryKey: ['analyses', 'detail', analysisId] });
      qc.removeQueries({ queryKey: ['analyses', 'results', analysisId] });
      onBack();
    },
  });

  const latest = results.data?.[0]?.metrics ?? null;
  const loaded = analysis.data;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <button
            type="button"
            className="text-sm text-ink-500 hover:text-ink-900 dark:hover:text-ink-50"
            onClick={onBack}
          >
            <ArrowLeft className="mr-1 inline h-3.5 w-3.5" aria-hidden />
            {t('analyses.backToList')}
          </button>
          <h2 className="h-section mt-1 break-words">
            {loaded ? loaded.name : EMPTY_VALUE}
            {loaded && (
              <span className="font-normal text-ink-500 dark:text-ink-400">
                {' · '}
                {t(`analyses.kinds.${loaded.kind}`, { defaultValue: loaded.kind })}
              </span>
            )}
          </h2>
        </div>
        {canEdit && loaded && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              className="btn-primary"
              onClick={() => run.mutate()}
              disabled={run.isPending}
            >
              {run.isPending ? t('analyses.running') : t('analyses.runAgain')}
            </button>
            <OverflowMenu
              aria-label={t('analyses.menuLabel')}
              items={[
                {
                  label: t('actions.rename', { ns: 'common' }),
                  icon: Pencil,
                  onSelect: () => {
                    setNewName(loaded.name);
                    rename.reset();
                    setRenameOpen(true);
                  },
                },
                {
                  label: t('actions.delete', { ns: 'common' }),
                  icon: Trash2,
                  destructive: true,
                  onSelect: () => remove.mutate(),
                  confirm: {
                    title: t('analyses.deleteTitle'),
                    body: t('analyses.deleteBody'),
                    confirmLabel: t('actions.delete', { ns: 'common' }),
                  },
                },
              ]}
            />
          </div>
        )}
      </header>

      {analysis.isError && (
        <RetryErrorCard
          title={t('analyses.detailFailed')}
          error={analysis.error}
          onRetry={() => void analysis.refetch()}
        />
      )}
      {run.isError && (
        <div role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(run.error)}
        </div>
      )}
      {remove.isError && (
        <div role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(remove.error)}
        </div>
      )}

      {results.isError ? (
        <RetryErrorCard
          title={t('analyses.resultsFailed')}
          error={results.error}
          onRetry={() => void results.refetch()}
        />
      ) : latest ? (
        <AnalysisResultCard result={latest} />
      ) : (
        !results.isLoading && (
          <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
            <p className="text-sm text-ink-500">{t('analyses.resultsEmpty')}</p>
          </div>
        )
      )}

      <section>
        <h3 className="h-section mb-3">
          {t('analyses.historyTitle', { total: formatInteger(results.data?.length ?? 0) })}
        </h3>
        {results.data && results.data.length > 0 && (
          <div className="card overflow-hidden p-0">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b border-ink-200 bg-white text-ink-500 dark:border-ink-800 dark:bg-ink-900">
                  <tr>
                    <th className="px-4 py-2 text-left font-medium">{t('analyses.historyWhen')}</th>
                    <th className="px-4 py-2 text-right font-medium">{t('analyses.historyStat')}</th>
                    <th className="px-4 py-2 text-right font-medium">
                      <WithHelp id="data.pValue">{t('analyses.pValue')}</WithHelp>
                    </th>
                    <th className="px-4 py-2 text-right font-medium">{t('analyses.historyDuration')}</th>
                  </tr>
                </thead>
                <tbody>
                  {results.data.map((r) => (
                    <tr key={r.run_id} className="border-t border-ink-200 dark:border-ink-800">
                      <td className="px-4 py-2 text-xs text-ink-500">
                        {r.started_at ? formatDateTime(r.started_at) : EMPTY_VALUE}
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
                        {r.duration_ms
                          ? t('analyses.durationMs', { value: formatInteger(r.duration_ms) })
                          : EMPTY_VALUE}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      <Dialog
        open={renameOpen}
        onClose={() => setRenameOpen(false)}
        title={t('analyses.renameTitle')}
        size="sm"
      >
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (newName.trim()) rename.mutate(newName.trim());
          }}
        >
          <label className="field">
            <span className="muted small">{t('analyses.renameField')}</span>
            <input
              className="input w-full"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              autoFocus
            />
          </label>
          {rename.isError && (
            <div role="alert" className="text-sm text-danger-700 dark:text-danger-400">
              {errorMessage(rename.error)}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button type="button" className="btn-secondary" onClick={() => setRenameOpen(false)}>
              {t('actions.cancel', { ns: 'common' })}
            </button>
            <button type="submit" className="btn-primary" disabled={!newName.trim() || rename.isPending}>
              {rename.isPending ? t('states.saving', { ns: 'common' }) : t('actions.save', { ns: 'common' })}
            </button>
          </div>
        </form>
      </Dialog>
    </div>
  );
}

// ─────────────────────────────────────────── result card

function AnalysisResultCard({ result }: { result: AnalysisResult }) {
  const { t } = useTranslation('workspaces');
  const interpretation = analysisInterpretation(
    result,
    t as unknown as Translate,
    (key) => i18n.exists(`workspaces:${key}`),
  );
  const effectName = result.effect_size_name
    ? t(`analyses.effectSizeNames.${result.effect_size_name}`, { defaultValue: result.effect_size_name })
    : t('analyses.effectSize');
  return (
    <div className="card space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label={t('analyses.testStatistic')} help="data.testStatistic" value={result.test_statistic} />
        <Stat
          label={t('analyses.pValue')}
          help="data.pValue"
          value={result.p_value}
          format={(v) => (v < 0.001 ? formatScientific(v) : formatFixed(v, 4))}
        />
        <Stat label={effectName} help="data.effectSize" value={result.effect_size} />
        <Stat
          label={t('analyses.confidenceInterval')}
          help="data.confidenceInterval"
          value={
            result.ci_low !== null && result.ci_high !== null
              ? `${formatFixed(result.ci_low, 3)} … ${formatFixed(result.ci_high, 3)}`
              : null
          }
        />
      </div>
      {interpretation && (
        <p className="border-l-2 border-accent-500 pl-3 text-sm text-ink-700 dark:text-ink-300">
          {interpretation}
        </p>
      )}
      {result.figure && (
        <div className="rounded-lg border border-ink-200 p-2 dark:border-ink-800">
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
                    {t(`analyses.columns.${c}`, { defaultValue: c })}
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
  help,
  value,
  format,
}: {
  label: string;
  help?: HelpId;
  value: number | string | null;
  format?: (v: number) => string;
}) {
  return (
    <div>
      <p className="muted small">{help ? <WithHelp id={help}>{label}</WithHelp> : label}</p>
      <p className="mt-1 text-base font-semibold tabular-nums">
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
