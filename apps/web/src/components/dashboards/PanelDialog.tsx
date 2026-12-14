/** Add or edit one panel: kind, data source, an approved metric or a saved query plan, grouping and layout. */
import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { askDataApi, dataSourcesApi } from '@/api/endpoints';
import { metricsApi } from '@/api/metrics';
import type { DashboardPanelSpec, DatePart, PanelKind, PanelSort } from '@/api/dashboardTypes';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import {
  PANEL_KINDS,
  WIDTHS,
  defaultPanel,
  panelProblems,
  parsePlan,
  slugId,
} from '@/components/dashboards/dashboards.helpers';

const PARTS: DatePart[] = ['year', 'quarter', 'month', 'day', 'weekday', 'hour'];
const SORTS: PanelSort[] = ['value_desc', 'value_asc', 'label_asc'];
const FIELD = 'block text-sm font-medium text-ink-700 dark:text-ink-200';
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
  const [mode, setMode] = useState<'metric' | 'plan'>('metric');
  const [planText, setPlanText] = useState('');
  const [planBad, setPlanBad] = useState(false);

  useEffect(() => {
    if (!open) return;
    const start = initial ?? defaultPanel('kpi', slugId('panel', takenIds));
    setPanel(start);
    setMode(start.plan ? 'plan' : 'metric');
    setPlanText(start.plan ? JSON.stringify(start.plan, null, 2) : '');
    setPlanBad(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when the dialog opens
  }, [open]);

  const isText = panel.kind === 'text';
  const sources = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
    enabled: open && !isText,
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
    enabled: open && !isText && !!dsId,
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
    });
  };

  const draft = useMemo<DashboardPanelSpec>(() => {
    const out: DashboardPanelSpec = { ...panel };
    if (isText) return out;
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
            <label htmlFor="dp-kind" className={FIELD}>
              {t('panel.kind')} <HelpTip id="data.dashboardPanel" />
            </label>
            <Select
              id="dp-kind"
              value={panel.kind}
              onChange={(v) => setKind(v as PanelKind)}
              options={PANEL_KINDS.map((k) => ({ value: k, label: t(`kinds.${k}`) }))}
            />
          </div>
          <div>
            <label htmlFor="dp-width" className={FIELD}>
              {t('panel.width')}
            </label>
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
            <label htmlFor="dp-text" className={FIELD}>
              {t('panel.text')}
            </label>
            <textarea id="dp-text" rows={5} maxLength={2000} className={INPUT} value={panel.text ?? ''} onChange={(e) => set({ text: e.target.value })} />
            <p className="mt-1 text-xs text-ink-500">{t('panel.textHint')}</p>
          </div>
        ) : (
          <>
            <div>
              <label htmlFor="dp-title" className={FIELD}>
                {t('panel.title')}
              </label>
              <input id="dp-title" maxLength={120} className={INPUT} value={panel.title} onChange={(e) => set({ title: e.target.value })} />
            </div>
            <div>
              <label htmlFor="dp-source" className={FIELD}>
                {t('panel.source')}
              </label>
              <Select
                id="dp-source"
                value={dsId}
                onChange={(v) => set({ data_source_id: v, metric: '', group_by: grouped ? { column: '' } : undefined, date_column: undefined })}
                options={sourceOptions}
              />
            </div>
            <div>
              <label htmlFor="dp-mode" className={FIELD}>
                {t('panel.mode')}
              </label>
              <Select
                id="dp-mode"
                value={mode}
                onChange={(v) => setMode(v as 'metric' | 'plan')}
                options={[
                  { value: 'metric', label: t('panel.modeMetric') },
                  { value: 'plan', label: t('panel.modePlan') },
                ]}
              />
            </div>

            {mode === 'metric' ? (
              <>
                <div>
                  <label htmlFor="dp-metric" className={FIELD}>
                    {t('panel.metric')}
                  </label>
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
                      <label htmlFor="dp-group" className={FIELD}>
                        {t('panel.groupBy')}
                      </label>
                      <Select
                        id="dp-group"
                        value={panel.group_by?.column ?? ''}
                        onChange={(v) => set({ group_by: { column: v } })}
                        options={[{ value: '', label: t('panel.pickColumn') }, ...columns.map((c) => ({ value: c.name, label: c.name }))]}
                      />
                    </div>
                    {groupCol?.kind === 'datetime' ? (
                      <div>
                        <label htmlFor="dp-part" className={FIELD}>
                          {t('panel.part')}
                        </label>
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
                    <label htmlFor="dp-sort" className={FIELD}>
                      {t('panel.sort')}
                    </label>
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
            ) : (
              <div>
                <label htmlFor="dp-plan" className={FIELD}>
                  {t('panel.plan')} <HelpTip id="data.dashboardPlan" />
                </label>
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

            {panel.kind !== 'kpi' ? (
              <div>
                <label htmlFor="dp-limit" className={FIELD}>
                  {t('panel.limit')}
                </label>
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
            {dateColumns.length > 0 ? (
              <div>
                <label htmlFor="dp-date" className={FIELD}>
                  {t('panel.dateColumn')}
                </label>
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
