/** Add or edit one panel: kind, data source, an approved metric, a saved query plan or a saved SQL query, grouping and layout. */
import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { askDataApi, dataSourcesApi, deploymentsApi, queriesApi } from '@/api/endpoints';
import { HEALTH_MEASURES } from '@/api/predSinkTypes';
import { metricsApi } from '@/api/metrics';
import type { DashboardPanelSpec, DatePart, PanelKind, PanelSort } from '@/api/dashboardTypes';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { Select } from '@/components/ui/Select';
import {
  PANEL_KINDS,
  WIDTHS,
  defaultPanel,
  panelProblems,
  parsePlan,
  slugId,
  type PanelMode,
} from '@/components/dashboards/dashboards.helpers';

const PARTS: DatePart[] = ['year', 'quarter', 'month', 'day', 'weekday', 'hour'];
const SORTS: PanelSort[] = ['value_desc', 'value_asc', 'label_asc'];
const INPUT =
  'mt-1 w-full rounded-lg border border-ink-300 bg-white px-3 py-2 text-sm dark:border-ink-600 dark:bg-ink-900';

export interface PanelDialogProps {
  open: boolean;
  workspaceId: string;
  /** The panel being edited; `null` adds a new one. */
  initial: DashboardPanelSpec | null;
  takenIds: readonly string[];
  onSave: (panel: DashboardPanelSpec) => void;
  onClose: () => void;
}

export function PanelDialog({ open, workspaceId, initial, takenIds, onSave, onClose }: PanelDialogProps) {
  const { t } = useTranslation('dashboards');
  const { t: tc } = useTranslation('common');
  const [panel, setPanel] = useState<DashboardPanelSpec>(() => initial ?? defaultPanel('kpi', 'panel'));
  const [mode, setMode] = useState<PanelMode>('metric');
  const { t: tpRaw } = useTranslation('predsink');
  const tp = tpRaw as unknown as (key: string) => string;
  const [planText, setPlanText] = useState('');
  const [planBad, setPlanBad] = useState(false);

  useEffect(() => {
    if (!open) return;
    const start = initial ?? defaultPanel('kpi', slugId('panel', takenIds));
    setPanel(start);
    setMode(start.saved_query_id ? 'query' : start.kpi_source ? 'deployment' : start.plan ? 'plan' : 'metric');
    setPlanText(start.plan ? JSON.stringify(start.plan, null, 2) : '');
    setPlanBad(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when the dialog opens
  }, [open]);

  const isText = panel.kind === 'text';
  const sources = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
    enabled: open && !isText && mode !== 'deployment',
  });
  const deployments = useQuery({
    queryKey: ['deployments', workspaceId],
    queryFn: () => deploymentsApi.list(workspaceId),
    enabled: open && mode === 'deployment',
  });
  const savedQueries = useQuery({
    queryKey: ['saved-queries', workspaceId],
    queryFn: () => queriesApi.saved.list(workspaceId),
    enabled: open && !isText && mode === 'query',
  });
  const dsId = panel.data_source_id ?? '';
  const metrics = useQuery({
    queryKey: ['metric-definitions', workspaceId, dsId],
    queryFn: () => metricsApi.list(workspaceId, dsId),
    enabled: open && !isText && !!dsId && mode === 'metric',
  });
  const schema = useQuery({
    queryKey: ['ask-schema', dsId],
    queryFn: () => askDataApi.schema(dsId),
    enabled: open && !isText && !!dsId && mode !== 'query',
  });
  const approved = useMemo(() => (metrics.data?.items ?? []).filter((m) => m.status === 'approved'), [metrics.data]);
  const columns = schema.data?.columns ?? [];
  const dateColumns = columns.filter((c) => c.kind === 'datetime');
  const grouped = panel.kind === 'bar' || panel.kind === 'line' || panel.kind === 'pie';
  const groupCol = columns.find((c) => c.name === panel.group_by?.column);

  const set = (patch: Partial<DashboardPanelSpec>) => setPanel((p) => ({ ...p, ...patch }));
  const setKind = (kind: PanelKind) => {
    const base = defaultPanel(kind, panel.id, panel.data_source_id ?? '');
    setPanel({
      ...base,
      title: panel.title,
      text: kind === 'text' ? (panel.text ?? '') : undefined,
      data_source_id: kind === 'text' ? undefined : panel.data_source_id,
      metric: panel.metric,
      group_by: kind === 'bar' || kind === 'line' || kind === 'pie' ? (panel.group_by ?? { column: '' }) : undefined,
      plan: panel.plan,
      kpi_source: panel.kpi_source,
    });
  };

  const draft = useMemo<DashboardPanelSpec>(() => {
    const out: DashboardPanelSpec = { ...panel };
    if (isText) return out;
    if (mode === 'query') {
      for (const k of ['data_source_id', 'metric', 'plan', 'group_by', 'sort', 'date_column', 'kpi_source'] as const) delete out[k];
      return out;
    }
    if (mode === 'deployment') {
      for (const k of ['metric', 'plan', 'group_by', 'sort', 'data_source_id', 'date_column', 'saved_query_id'] as const) delete out[k];
      out.kpi_source = panel.kpi_source ?? { deployment_id: '', measure: 'volume', days: 30 };
      return out;
    }
    delete out.saved_query_id;
    delete out.kpi_source;
    if (mode === 'metric') {
      delete out.plan;
      if (!grouped && panel.kind !== 'table') delete out.group_by;
      else if (!out.group_by?.column) delete out.group_by;
    } else {
      delete out.metric;
      delete out.group_by;
      delete out.sort;
      const parsed = parsePlan(planText);
      if (parsed.ok) out.plan = parsed.plan;
      else delete out.plan;
    }
    if (!out.date_column) delete out.date_column;
    return out;
  }, [panel, mode, planText, grouped, isText]);

  const problems = panelProblems(draft, mode);
  const sourceOptions = [
    { value: '', label: t('panel.pickSource') },
    ...(sources.data ?? []).map((s) => ({ value: s.id, label: s.name })),
  ];

  const submit = () => {
    if (mode === 'deployment' && !problems.length) {
      onSave({ ...draft, limit: draft.kind === 'kpi' ? 1 : (draft.limit ?? 30) });
      return;
    }
    if (mode === 'plan' && !parsePlan(planText).ok) {
      setPlanBad(true);
      return;
    }
    if (problems.length) return;
    const cleaned = { ...draft };
    if (cleaned.kind !== 'text' && mode === 'metric' && cleaned.kind === 'kpi') cleaned.limit = 1;
    onSave(cleaned);
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={initial ? t('editPanel') : t('addPanel')}
      footer={
        <div className="flex w-full items-center justify-between gap-3">
          <p className="text-xs text-ink-500" role="status">
            {problems.length ? t('panel.missing', { fields: problems.map((f) => t(`panel.fields.${f}` as 'panel.fields.title')).join(', ') }) : ''}
          </p>
          <div className="flex gap-2">
            <Button variant="secondary" onClick={onClose}>
              {tc('actions.cancel')}
            </Button>
            <Button onClick={submit} disabled={problems.length > 0}>
              {t('panel.save')}
            </Button>
          </div>
        </div>
      }
    >
      <div className="space-y-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <HelpLabel htmlFor="dp-kind" help="data.dashboardPanelKind">
{t('panel.kind')}
</HelpLabel>
            <Select
              id="dp-kind"
              value={panel.kind}
              onChange={(v) => setKind(v as PanelKind)}
              options={PANEL_KINDS.map((k) => ({ value: k, label: t(`kinds.${k}`) }))}
            />
          </div>
          <div>
            <HelpLabel htmlFor="dp-width" help="data.dashboardWidth">
{t('panel.width')}
</HelpLabel>
            <Select
              id="dp-width"
              value={String(panel.width)}
              onChange={(v) => set({ width: Number(v) })}
              options={WIDTHS.map((w) => ({ value: String(w), label: t('panel.widthOption', { cols: w }) }))}
            />
          </div>
        </div>

        {isText ? (
          <div>
            <HelpLabel htmlFor="dp-text" help="data.dashboardText">
{t('panel.text')}
</HelpLabel>
            <textarea id="dp-text" rows={5} maxLength={2000} className={INPUT} value={panel.text ?? ''} onChange={(e) => set({ text: e.target.value })} />
            <p className="mt-1 text-xs text-ink-500">{t('panel.textHint')}</p>
          </div>
        ) : (
          <>
            <div>
              <HelpLabel htmlFor="dp-title" help="data.dashboardPanelTitle">
{t('panel.title')}
</HelpLabel>
              <input id="dp-title" maxLength={120} className={INPUT} value={panel.title} onChange={(e) => set({ title: e.target.value })} />
            </div>
            {mode !== 'query' && mode !== 'deployment' ? (
            <div>
              <HelpLabel htmlFor="dp-source" help="data.dashboardSource">
{t('panel.source')}
</HelpLabel>
              <Select
                id="dp-source"
                value={dsId}
                onChange={(v) => set({ data_source_id: v, metric: '', group_by: grouped ? { column: '' } : undefined, date_column: undefined })}
                options={sourceOptions}
              />
            </div>
            ) : null}
            <div>
              <HelpLabel htmlFor="dp-mode" help="data.dashboardMode">
{t('panel.mode')}
</HelpLabel>
              <Select
                id="dp-mode"
                value={mode}
                onChange={(v) => {
                  setMode(v as PanelMode);
                  if (v === 'deployment' && !panel.kpi_source) set({ kpi_source: { deployment_id: '', measure: 'volume', days: 30 } });
                }}
                options={[
                  { value: 'metric', label: t('panel.modeMetric') },
                  { value: 'plan', label: t('panel.modePlan') },
                  { value: 'query', label: t('panel.modeQuery') },
                  { value: 'deployment', label: tp('kpi.kind') },
                ]}
              />
            </div>

            {mode === 'deployment' ? (
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div>
                  <HelpLabel htmlFor="dp-dep" help="deploy.predKpiDeployment">
                    {tp('kpi.deployment')}
                  </HelpLabel>
                  <Select
                    id="dp-dep"
                    value={panel.kpi_source?.deployment_id ?? ''}
                    onChange={(v) => set({ kpi_source: { measure: 'volume', days: 30, ...panel.kpi_source, deployment_id: v } })}
                    options={[
                      { value: '', label: tp('kpi.pick') },
                      ...(deployments.data ?? []).map((d) => ({ value: d.id, label: d.endpoint_slug })),
                    ]}
                  />
                </div>
                <div>
                  <HelpLabel htmlFor="dp-measure" help="deploy.predKpiMeasure">
                    {tp('kpi.measure')}
                  </HelpLabel>
                  <Select
                    id="dp-measure"
                    value={panel.kpi_source?.measure ?? 'volume'}
                    onChange={(v) => set({ kpi_source: { deployment_id: '', days: 30, ...panel.kpi_source, measure: v } })}
                    options={HEALTH_MEASURES.map((m) => ({ value: m, label: tp(`measure.${m}`) }))}
                  />
                </div>
                <div>
                  <HelpLabel htmlFor="dp-days" help="deploy.predKpiDays">
                    {tp('kpi.days')}
                  </HelpLabel>
                  <input
                    id="dp-days"
                    type="number"
                    min={1}
                    max={365}
                    className={INPUT}
                    value={panel.kpi_source?.days ?? 30}
                    onChange={(e) =>
                      set({ kpi_source: { deployment_id: '', measure: 'volume', ...panel.kpi_source, days: Math.floor(Number(e.target.value) || 0) } })
                    }
                  />
                </div>
              </div>
            ) : mode === 'metric' ? (
              <>
                <div>
                  <HelpLabel htmlFor="dp-metric" help="data.dashboardMetric">
{t('panel.metric')}
</HelpLabel>
                  <Select
                    id="dp-metric"
                    value={panel.metric ?? ''}
                    onChange={(v) => set({ metric: v })}
                    options={[{ value: '', label: t('panel.pickMetric') }, ...approved.map((m) => ({ value: m.slug, label: m.name }))]}
                  />
                  {dsId && metrics.isSuccess && approved.length === 0 ? (
                    <p className="mt-1 text-xs text-warn-700 dark:text-warn-400">{t('panel.noMetrics')}</p>
                  ) : null}
                </div>
                {grouped || panel.kind === 'table' ? (
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <HelpLabel htmlFor="dp-group" help="data.dashboardGroup">
{t('panel.groupBy')}
</HelpLabel>
                      <Select
                        id="dp-group"
                        value={panel.group_by?.column ?? ''}
                        onChange={(v) => set({ group_by: { column: v } })}
                        options={[{ value: '', label: t('panel.pickColumn') }, ...columns.map((c) => ({ value: c.name, label: c.name }))]}
                      />
                    </div>
                    {groupCol?.kind === 'datetime' ? (
                      <div>
                        <HelpLabel htmlFor="dp-part" help="data.dashboardDatePart">
{t('panel.part')}
</HelpLabel>
                        <Select
                          id="dp-part"
                          value={panel.group_by?.part ?? ''}
                          onChange={(v) => set({ group_by: { column: panel.group_by?.column ?? '', ...(v ? { part: v as DatePart } : {}) } })}
                          options={[{ value: '', label: t('panel.partNone') }, ...PARTS.map((p) => ({ value: p, label: p }))]}
                        />
                      </div>
                    ) : null}
                  </div>
                ) : null}
                {panel.kind !== 'kpi' ? (
                  <div>
                    <HelpLabel htmlFor="dp-sort" help="data.dashboardSort">
{t('panel.sort')}
</HelpLabel>
                    <Select
                      id="dp-sort"
                      value={panel.sort ?? 'value_desc'}
                      onChange={(v) => set({ sort: v as PanelSort })}
                      options={SORTS.map((s) => ({
                        value: s,
                        label: t(`panel.sort${s === 'value_desc' ? 'ValueDesc' : s === 'value_asc' ? 'ValueAsc' : 'LabelAsc'}` as 'panel.sortValueDesc'),
                      }))}
                    />
                  </div>
                ) : null}
              </>
            ) : mode === 'query' ? (
              <div>
                <HelpLabel htmlFor="dp-saved-query" help="data.dashboardSavedQuery">
{t('panel.savedQuery')}
</HelpLabel>
                <Select
                  id="dp-saved-query"
                  value={panel.saved_query_id ?? ''}
                  onChange={(v) => set({ saved_query_id: v || undefined })}
                  options={[
                    { value: '', label: t('panel.pickSavedQuery') },
                    ...(savedQueries.data?.items ?? []).map((q) => ({ value: q.id, label: q.name })),
                  ]}
                />
                {savedQueries.isSuccess && savedQueries.data.items.length === 0 ? (
                  <p className="mt-1 text-xs text-warn-700 dark:text-warn-400">{t('panel.noSavedQueries')}</p>
                ) : (
                  <p className="mt-1 text-xs text-ink-500">{t('panel.savedQueryHint')}</p>
                )}
              </div>
            ) : (
              <div>
                <HelpLabel htmlFor="dp-plan" help="data.dashboardPlan">
{t('panel.plan')}
</HelpLabel>
                <textarea
                  id="dp-plan"
                  rows={8}
                  spellCheck={false}
                  className={`${INPUT} font-mono`}
                  value={planText}
                  onChange={(e) => {
                    setPlanText(e.target.value);
                    setPlanBad(false);
                  }}
                />
                <p className="mt-1 text-xs text-ink-500">{t('panel.planHint')}</p>
                {planBad ? (
                  <p role="alert" className="mt-1 text-xs text-danger-700 dark:text-danger-400">
                    {t('panel.planInvalid')}
                  </p>
                ) : null}
              </div>
            )}

            {panel.kind !== 'kpi' && mode !== 'deployment' ? (
              <div>
                <HelpLabel htmlFor="dp-limit" help="data.dashboardRows">
{t('panel.limit')}
</HelpLabel>
                <input
                  id="dp-limit"
                  type="number"
                  min={1}
                  max={panel.kind === 'pie' ? 12 : 100}
                  className={INPUT}
                  value={panel.limit ?? 12}
                  onChange={(e) => set({ limit: Math.max(1, Math.floor(Number(e.target.value) || 1)) })}
                />
              </div>
            ) : null}
            {mode !== 'query' && dateColumns.length > 0 ? (
              <div>
                <HelpLabel htmlFor="dp-date" help="data.dashboardDateColumn">
{t('panel.dateColumn')}
</HelpLabel>
                <Select
                  id="dp-date"
                  value={panel.date_column ?? ''}
                  onChange={(v) => set({ date_column: v || undefined })}
                  options={[{ value: '', label: t('filterColumnAuto') }, ...dateColumns.map((c) => ({ value: c.name, label: c.name }))]}
                />
              </div>
            ) : null}
          </>
        )}
      </div>
    </Dialog>
  );
}
