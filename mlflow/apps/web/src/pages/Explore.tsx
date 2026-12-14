/**
 * /workspaces/:wsId/explore: slice a dataset without code. Pick a dataset,
 * pick fields from lists (no drag and drop, no JSON), run, read the grid.
 * Four shapes: pivot, segment comparison, cohorts and funnels; a pivot can
 * use the workspace's approved metrics as measures. Saved explorations are
 * specs only, so they always show the data as it is now.
 */
import { AccessButton } from '@/components/access/AccessPanel';
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams, useSearchParams } from 'react-router-dom';
import { Copy, Download, Play, Save, Table2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dataSourcesApi } from '@/api/endpoints';
import { pivotApi, type PivotKind, type PivotRun, type SavedPivot } from '@/api/pivot';
import { DimList, FilterList, MeasureList } from '@/components/explore/Editors';
import { columnOptions } from '@/components/explore/columnOptions';
import { PivotGrid } from '@/components/explore/PivotGrid';
import { PivotChart } from '@/components/explore/PivotChart';
import { SavedPivots } from '@/components/explore/SavedPivots';
import { parseHandoff } from '@/components/explore/exploreHandoff';
import { CHART_TYPES, chartKindOf, hasChart, isChartType, pivotChartData, type ChartType } from '@/components/explore/pivotChart';
import { AskDataScienceButton } from '@/components/requests/AskDataScienceButton';
import { gridToCsv } from '@/components/explore/gridFormat';
import {
  buildSpec,
  initialState,
  missingPiece,
  stateFromSpec,
  type ExploreState,
  type SegmentState,
} from '@/components/explore/exploreSpec';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatInteger } from '@/i18n/format';
import { useConfirmAction } from '@/components/useConfirmAction';

const LABEL = 'text-sm font-semibold';
const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export function Explore() {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('explore');
  // Some keys are built from server lists (units, operators, missing pieces): checked by explore.i18n.test.
  const tx = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { canWrite } = useWorkspaceAccess(wsId);
  const qc = useQueryClient();
  // Deep link from a dashboard drill: `?dataset=<id>&filter=<column>:<value>` (repeatable).
  const [search] = useSearchParams();
  const [handoff] = useState(() => parseHandoff(search));
  const [dataSourceId, setDataSourceId] = useState(handoff.dataset);
  const [state, setState] = useState<ExploreState>(() => ({ ...initialState(), filters: handoff.filters }));
  const [view, setView] = useState<'table' | 'chart'>('table');
  const [note, setNote] = useState<string | null>(null);
  const [run, setRun] = useState<PivotRun | null>(null);
  const [saveName, setSaveName] = useState('');
  // The saved exploration the grid shows (so a request or a dataset recipe can point at it).
  const [activePivot, setActivePivot] = useState<SavedPivot | null>(null);

  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId), enabled: !!wsId });
  const schema = useQuery({
    queryKey: ['pivot-schema', wsId, dataSourceId],
    queryFn: () => pivotApi.schema(wsId, dataSourceId),
    enabled: !!wsId && !!dataSourceId,
  });
  const saved = useQuery({
    queryKey: ['pivots', wsId, dataSourceId],
    queryFn: () => pivotApi.list(wsId, dataSourceId),
    enabled: !!wsId && !!dataSourceId,
  });

  // The first dataset is the starting point; a changed dataset clears the old result.
  useEffect(() => {
    if (!dataSourceId && sources.data?.length) setDataSourceId(sources.data[0]!.id);
  }, [dataSourceId, sources.data]);

  const columns = useMemo(() => schema.data?.columns ?? [], [schema.data]);
  const missing = schema.data ? missingPiece(state, columns) : 'dataset';

  const exec = useMutation({
    mutationFn: (spec: Record<string, unknown>) => pivotApi.run(wsId, dataSourceId, spec),
    onSuccess: (r) => setRun(r),
  });
  const save = useMutation({
    mutationFn: () => pivotApi.create(wsId, { name: saveName.trim(), data_source_id: dataSourceId, spec: buildSpec(state, columns) }),
    onSuccess: (p) => {
      setNote(null);
      setSaveName('');
      setActivePivot(p);
      void qc.invalidateQueries({ queryKey: ['pivots', wsId] });
    },
  });
  const update = useMutation({
    mutationFn: () => pivotApi.update(wsId, activePivot!.id, { spec: buildSpec(state, columns) }),
    onSuccess: (p) => {
      setActivePivot(p);
      setNote(t('save.updatedNote', { name: p.name }));
      void qc.invalidateQueries({ queryKey: ['pivots', wsId] });
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => pivotApi.remove(wsId, id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['pivots', wsId] }),
  });

  const patch = (p: Partial<ExploreState>) => setState((s) => ({ ...s, ...p }));
  const openSaved = (p: SavedPivot) => {
    setActivePivot(p);
    setNote(null);
    update.reset();
    const next = stateFromSpec(p.spec);
    setState(next);
    if (next.chartType) setView('chart');
    exec.mutate(p.spec);
  };
  // Deep link from search / lineage (`?pivot=<id>`): switch to its dataset, then open it once.
  const deepPivot = search.get('pivot');
  const [deepDone, setDeepDone] = useState<string | null>(null);
  useEffect(() => {
    if (!deepPivot || deepDone === deepPivot || !wsId) return;
    let live = true;
    void pivotApi
      .get(wsId, deepPivot)
      .then((p) => {
        if (!live) return;
        setDeepDone(deepPivot);
        if (p.data_source_id !== dataSourceId) setDataSourceId(p.data_source_id);
        setState(stateFromSpec(p.spec));
      })
      .catch(() => setDeepDone(deepPivot));
    return () => {
      live = false;
    };
  }, [deepPivot, deepDone, wsId, dataSourceId]);
  const download = () => {
    if (!run) return;
    const blob = new Blob([gridToCsv(run.result, t('grid.total'))], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'explore.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  const lim = schema.data?.limits;
  const chartKind = run ? chartKindOf(run.result, state.chartType || null) : ('bar' as ChartType);
  const dates = columnOptions(columns, ['datetime']);
  const numeric = columnOptions(columns, ['numeric']);
  const all = columnOptions(columns);
  const segmentBlock = (kind: 'segments' | 'funnel', list: SegmentState[], set: (n: SegmentState[]) => void) =>
    list.map((g, i) => (
      <div key={i} className="space-y-2 rounded-lg border border-ink-200 p-3 dark:border-ink-700">
        <HelpLabel htmlFor={`${kind}-name-${i}`} help={kind === 'segments' ? 'data.exploreSegments' : 'data.exploreFunnelSteps'}>
          {kind === 'segments' ? t('segments.name', { n: i + 1 }) : t('funnel.stepName', { n: i + 1 })}
        </HelpLabel>
        <input
            id={`${kind}-name-${i}`}
            className={INPUT}
            value={g.name}
            onChange={(e) => set(list.map((x, k) => (k === i ? { ...x, name: e.target.value } : x)))}
          />
        {schema.data ? (
          <FilterList
            help={kind === 'segments' ? 'data.exploreSegments' : 'data.exploreFunnelSteps'}
            title={kind === 'segments' ? t('segments.filters', { n: i + 1, name: g.name }) : t('funnel.stepFilters', { n: i + 1, name: g.name })}
            list={g.filters}
            schema={schema.data}
            max={lim?.max_filters ?? 8}
            onChange={(f) => set(list.map((x, k) => (k === i ? { ...x, filters: f } : x)))}
          />
        ) : null}
      </div>
    ));

  return (
    <>
      {dialog}
    <div className="space-y-6">
      <PageHeader title={t('title')} meta={<WithHelp id="data.exploreWhat">{t('subtitle')}</WithHelp>} />

      {sources.isError ? (
        <RetryErrorCard error={sources.error} onRetry={() => void sources.refetch()} />
      ) : sources.data && sources.data.length === 0 ? (
        <EmptyState icon={Table2} title={t('empty.title')} description={t('empty.body')} action={{ label: t('empty.action'), to: `/workspaces/${wsId}/datasets` }} />
      ) : (
        <>
          <div className="card space-y-4">
            <div className="flex flex-wrap items-end gap-4">
              <div className="min-w-[14rem] flex-1">
                <HelpLabel htmlFor="explore-ds" help="data.exploreDataset">
                  {t('dataset')}
                </HelpLabel>
                <Select
                  id="explore-ds"
                  value={dataSourceId}
                  onChange={(v) => {
                    setDataSourceId(v);
                    setActivePivot(null);
                    setRun(null);
                    setState(initialState());
                  }}
                  options={(sources.data ?? []).map((d) => ({ value: d.id, label: d.name }))}
                />
              </div>
              <div>
                <div className="mb-1.5 text-sm font-semibold">
                  <WithHelp id="data.exploreShape">{t('shape')}</WithHelp>
                </div>
              <SegmentedControl<PivotKind>
                aria-label={t('shape')}
                value={state.kind}
                onChange={(kind) => {
                  patch({ kind });
                  setRun(null);
                }}
                options={[
                  { value: 'pivot', label: t('kinds.pivot') },
                  { value: 'segment_compare', label: t('kinds.segment_compare') },
                  { value: 'cohort', label: t('kinds.cohort') },
                  { value: 'funnel', label: t('kinds.funnel') },
                ]}
              />
              </div>
            </div>

            {schema.isError ? <RetryErrorCard error={schema.error} onRetry={() => void schema.refetch()} /> : null}
            {schema.isLoading ? <p role="status">{t('loading')}</p> : null}
            {schema.data ? (
              <p className="text-xs text-ink-500 dark:text-ink-400">
                {t('rowsRead', { count: schema.data.rows, rows: formatInteger(schema.data.rows) })}
                {schema.data.truncated ? ` ${t('rowsTruncated', { max: formatInteger(lim?.max_rows_read) })}` : ''}
              </p>
            ) : null}
          </div>

          {schema.data ? (
            <div className="card space-y-5">
              {state.kind === 'pivot' ? (
                <>
                  <DimList title={t('rows')} help="data.exploreRows" list={state.rows} onChange={(rows) => patch({ rows })} schema={schema.data} max={lim!.max_row_dims} addLabel={t('addRow')} />
                  <DimList title={t('columns')} help="data.exploreColumns" list={state.columns} onChange={(c) => patch({ columns: c })} schema={schema.data} max={lim!.max_column_dims} addLabel={t('addColumn')} />
                  <MeasureList list={state.measures} onChange={(measures) => patch({ measures })} schema={schema.data} />
                  <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-[13px]">
                    <div className="inline-flex items-center gap-2">
                      <span className={LABEL}>
                        <WithHelp id="data.explorePercent">{t('percent.label')}</WithHelp>
                      </span>
                      <Select
                        className="w-44"
                        aria-label={t('percent.label')}
                        value={state.percentOf}
                        onChange={(v) => patch({ percentOf: v as ExploreState['percentOf'] })}
                        options={[
                          { value: '', label: t('percent.none') },
                          { value: 'row', label: t('percent.row') },
                          { value: 'column', label: t('percent.column') },
                          { value: 'total', label: t('percent.total') },
                        ]}
                      />
                    </div>
                    <span className={LABEL}>
                      <WithHelp id="data.exploreTotals">{t('totals.title')}</WithHelp>
                    </span>
                    <label className="inline-flex items-center gap-1.5">
                      <input type="checkbox" checked={state.totalRows} onChange={(e) => patch({ totalRows: e.target.checked })} />
                      {t('totals.rows')}
                    </label>
                    <label className="inline-flex items-center gap-1.5">
                      <input type="checkbox" checked={state.totalColumns} onChange={(e) => patch({ totalColumns: e.target.checked })} />
                      {t('totals.columns')}
                    </label>
                    <label className="inline-flex items-center gap-1.5">
                      <input type="checkbox" checked={state.subtotals} disabled={state.rows.length < 2} onChange={(e) => patch({ subtotals: e.target.checked })} />
                      {t('totals.subtotals')}
                    </label>
                  </div>
                </>
              ) : null}

              {state.kind === 'segment_compare' ? (
                <>
                  <div className="grid gap-3 md:grid-cols-2">
                    {segmentBlock('segments', state.segments, (n) => patch({ segments: [n[0]!, n[1]!] }))}
                  </div>
                  <DimList title={t('segments.by')} help="data.exploreRows" list={state.rows} onChange={(rows) => patch({ rows })} schema={schema.data} max={lim!.max_row_dims} addLabel={t('addRow')} />
                  <MeasureList list={state.measures} onChange={(measures) => patch({ measures })} schema={schema.data} />
                </>
              ) : null}

              {state.kind === 'cohort' ? (
                <div className="grid gap-4 md:grid-cols-2">
                  <div>
                    <HelpLabel htmlFor="cohort-entity" help="data.exploreEntity">{t('cohort.entity')}</HelpLabel>
                    <Select id="cohort-entity" value={state.entity} onChange={(entity) => patch({ entity })} options={[{ value: '', label: t('dim.pick') }, ...all]} />
                  </div>
                  <div>
                    <HelpLabel htmlFor="cohort-date" help="data.exploreCohortPeriod">{t('cohort.date')}</HelpLabel>
                    <Select id="cohort-date" value={state.date} onChange={(date) => patch({ date })} options={[{ value: '', label: t('dim.pick') }, ...dates]} />
                  </div>
                  <div>
                    <HelpLabel htmlFor="cohort-period" help="data.exploreCohortPeriod">{t('cohort.period')}</HelpLabel>
                    <Select
                      id="cohort-period"
                      value={state.period}
                      onChange={(period) => patch({ period })}
                      options={schema.data.cohort_periods.map((p) => ({ value: p, label: tx(`units.${p}`, { defaultValue: p }) }))}
                    />
                  </div>
                  <div>
                    <HelpLabel htmlFor="cohort-periods" help="data.exploreCohortPeriods">{t('cohort.periods')}</HelpLabel>
                    <input
                      id="cohort-periods"
                      type="number"
                      min={1}
                      max={lim!.max_periods}
                      className={INPUT}
                      value={state.periods}
                      onChange={(e) => patch({ periods: Math.min(Math.max(Number(e.target.value) || 1, 1), lim!.max_periods) })}
                    />
                  </div>
                  <div>
                    <HelpLabel htmlFor="cohort-value" help="data.exploreCohortValue">{t('cohort.value')}</HelpLabel>
                    <Select id="cohort-value" value={state.cohortValue} onChange={(cohortValue) => patch({ cohortValue })} options={[{ value: '', label: t('cohort.valueNone') }, ...numeric]} />
                  </div>
                  <label className="inline-flex items-center gap-2 self-end text-[13px]">
                    <input type="checkbox" checked={state.cohortPercent} onChange={(e) => patch({ cohortPercent: e.target.checked })} />
                    {t('cohort.percent')}
                  </label>
                </div>
              ) : null}

              {state.kind === 'funnel' ? (
                <>
                  <div className="grid gap-4 md:grid-cols-2">
                    <div>
                      <HelpLabel htmlFor="funnel-entity" help="data.exploreEntity">{t('funnel.entity')}</HelpLabel>
                      <Select id="funnel-entity" value={state.entity} onChange={(entity) => patch({ entity })} options={[{ value: '', label: t('dim.pick') }, ...all]} />
                    </div>
                    <div>
                      <HelpLabel htmlFor="funnel-date" help="data.exploreFunnelDate">{t('funnel.date')}</HelpLabel>
                      <Select id="funnel-date" value={state.date} onChange={(date) => patch({ date })} options={[{ value: '', label: t('funnel.dateNone') }, ...dates]} />
                    </div>
                  </div>
                  <p className="text-sm font-semibold">
                    <WithHelp id="data.exploreFunnelSteps">{t('funnel.steps')}</WithHelp>
                  </p>
                  <div className="grid gap-3 md:grid-cols-2">
                    {segmentBlock('funnel', state.steps, (steps) => patch({ steps }))}
                  </div>
                  <div className="flex gap-2">
                    <button type="button" className="btn-secondary" disabled={state.steps.length >= lim!.max_steps} onClick={() => patch({ steps: [...state.steps, { name: String(state.steps.length + 1), filters: [] }] })}>
                      {t('funnel.addStep')}
                    </button>
                    <button type="button" className="btn-secondary" disabled={state.steps.length <= 2} onClick={() => patch({ steps: state.steps.slice(0, -1) })}>
                      {t('funnel.removeStep')}
                    </button>
                  </div>
                </>
              ) : null}

              <FilterList title={t('filter.title')} help="data.exploreFilters" list={state.filters} onChange={(filters) => patch({ filters })} schema={schema.data} max={lim!.max_filters} />

              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  className="btn-primary inline-flex items-center gap-1.5"
                  disabled={missing !== null || exec.isPending}
                  onClick={() => exec.mutate(buildSpec(state, columns))}
                >
                  <Play className="h-4 w-4" aria-hidden />
                  {exec.isPending ? t('running') : t('run')}
                </button>
                {missing ? <span className="text-[13px] text-ink-500 dark:text-ink-400">{tx(`missing.${missing}`)}</span> : null}
              </div>
            </div>
          ) : null}

          {exec.isError ? (
            <div role="alert" className="card border-danger-200 text-sm dark:border-danger-500/40">
              {errorMessage(exec.error)}
            </div>
          ) : null}

          {run ? (
            <section className="space-y-3" aria-label={t('result.title')}>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-1">
                <p className="text-[13px] text-ink-600 dark:text-ink-400" data-testid="explore-meta">
                  {t('result.meta', {
                    matched: formatInteger(run.result.meta.matched_rows),
                    total: formatInteger(run.result.meta.input_rows),
                  })}
                  {run.result.meta.truncated_input ? ` ${t('result.truncated')}` : ''}
                  {run.result.meta.metrics.length
                    ? ` ${t('result.metrics', { list: run.result.meta.metrics.map((m) => `${m.name} v${m.version}`).join(', ') })}`
                    : ''}
                </p>
                <HelpTip id="data.exploreMatched" />
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button type="button" className="btn-secondary inline-flex items-center gap-1.5" onClick={download}>
                    <Download className="h-4 w-4" aria-hidden />
                    {t('result.csv')}
                  </button>
                  <AskDataScienceButton
                    wsId={wsId}
                    context={
                      activePivot
                        ? { kind: 'pivot', id: activePivot.id, name: activePivot.name }
                        : { kind: 'dataset', id: dataSourceId, name: sources.data?.find((d) => d.id === dataSourceId)?.name }
                    }
                  />
                  {activePivot ? <AccessButton wsId={wsId} kind="pivot" resourceId={activePivot.id} /> : null}
                  {canWrite ? (
                    <>
                      {activePivot ? (
                        <span className="inline-flex items-center gap-1">
                          <button type="button" className="btn-secondary inline-flex items-center gap-1.5" disabled={missing !== null || update.isPending} onClick={() => update.mutate()}>
                            <Save className="h-4 w-4" aria-hidden />
                            {t('save.update')}
                          </button>
                          <HelpTip id="bisem.exploreUpdate" />
                        </span>
                      ) : null}
                      <input className={`${INPUT} w-44`} aria-label={t('save.name')} placeholder={t('save.name')} value={saveName} maxLength={80} onChange={(e) => setSaveName(e.target.value)} />
                      <button type="button" className="btn-secondary inline-flex items-center gap-1.5" disabled={!saveName.trim() || save.isPending} onClick={() => save.mutate()}>
                        {activePivot ? <Copy className="h-4 w-4" aria-hidden /> : <Save className="h-4 w-4" aria-hidden />}
                        {activePivot ? t('save.copy') : t('save.action')}
                      </button>
                      {activePivot ? <HelpTip id="bisem.exploreCopy" /> : null}
                    </>
                  ) : null}
                </div>
              </div>
              {save.isError || update.isError ? (
                <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
                  {errorMessage(save.isError ? save.error : update.error)}
                </p>
              ) : null}
              {note ? (
                <p role="status" className="text-sm text-emerald-700 dark:text-emerald-400">
                  {note}
                </p>
              ) : null}
              <div className="flex flex-wrap items-center gap-3">
                <p className="text-sm font-semibold">
                  <WithHelp id="data.exploreResult">{t('grid.help')}</WithHelp>
                </p>
                <span className="inline-flex items-center gap-1">
                  <SegmentedControl<'table' | 'chart'>
                    aria-label={t('view.label')}
                    value={view}
                    onChange={setView}
                    options={[
                      { value: 'table', label: t('view.table') },
                      { value: 'chart', label: t('view.chart'), disabled: !hasChart(run.result) },
                    ]}
                  />
                  <HelpTip id="bisem.exploreView" />
                </span>
                {view === 'chart' && (run.result.kind === 'pivot' || run.result.kind === 'segment_compare') ? (
                  <span className="inline-flex items-center gap-1">
                    <Select
                      className="w-40"
                      aria-label={t('chart.typeLabel')}
                      value={chartKind}
                      onChange={(v) => {
                        if (isChartType(v)) patch({ chartType: v });
                      }}
                      options={CHART_TYPES.map((c) => ({ value: c, label: t(`chart.types.${c}`) }))}
                    />
                    <HelpTip id="bisem.exploreChartType" />
                  </span>
                ) : null}
              </div>
              {view === 'chart' ? (
                <PivotChart data={pivotChartData(run.result)} type={chartKind} title={activePivot?.name} />
              ) : (
                <PivotGrid result={run.result} />
              )}
            </section>
          ) : null}

          {dataSourceId && (saved.data?.length ?? 0) > 0 ? (
            <SavedPivots
              wsId={wsId}
              items={saved.data!}
              canWrite={canWrite}
              onOpen={openSaved}
              onRenamed={(p) => setActivePivot((cur) => (cur && cur.id === p.id ? p : cur))}
              onRemove={(id) =>
                ask({
                  kind: 'delete',
                  name: saved.data!.find((x) => x.id === id)?.name ?? '',
                  onConfirm: () => remove.mutate(id),
                })
              }
            />
          ) : null}
        </>
      )}
    </div>
    </>
  );
}
