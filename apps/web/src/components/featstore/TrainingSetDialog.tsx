/**
 * "Build a training set": a label table joined with feature views as of each
 * row's time (no future values), saved as a new dataset. Also opened from the
 * pipeline builder, which then selects the new dataset.
 */
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dataSourcesApi, featureStoreApi } from '@/api/endpoints';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatInteger } from '@/i18n/format';
import { featPlatformApi, type JoinEngine, type TrainingSetSql } from '@/api/featPlatform';
import type { TrainingSet, TrainingSetBody, TrainingSetPreview } from './featstoreTypes';

const PREVIEW_COLUMNS = 12;

export function TrainingSetDialog({
  open,
  onClose,
  wsId,
  projectId,
  onBuilt,
}: {
  open: boolean;
  onClose: () => void;
  wsId: string;
  /** Set when opened inside a project (the pipeline builder). */
  projectId?: string;
  onBuilt: (set: TrainingSet) => void;
}) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const [name, setName] = useState('');
  const [labelsId, setLabelsId] = useState('');
  const [viewIds, setViewIds] = useState<string[]>([]);
  const [keyMap, setKeyMap] = useState<Record<string, string>>({});
  const [timeColumn, setTimeColumn] = useState('');
  const [preview, setPreview] = useState<TrainingSetPreview | null>(null);
  const [engine, setEngine] = useState<JoinEngine>('auto');
  const [sqlPlan, setSqlPlan] = useState<TrainingSetSql | null>(null);

  const views = useQuery({
    queryKey: ['feature-views', wsId, ''],
    queryFn: () => featureStoreApi.list(wsId),
    enabled: open && !!wsId,
  });
  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: open && !!wsId,
  });
  const labels = useQuery({
    queryKey: ['data-sources', labelsId, 'profile-for-features'],
    queryFn: () => dataSourcesApi.profile(labelsId, 1),
    enabled: open && !!labelsId,
    staleTime: 60_000,
    retry: false,
  });
  const labelColumns = useMemo(() => (labels.data?.columns ?? []).map((c) => c.name), [labels.data]);

  const chosen = (views.data ?? []).filter((v) => viewIds.includes(v.id));
  const entityKeys = [...new Set(chosen.flatMap((v) => v.entity_keys))];

  // Keys map to the label column of the same name when there is one.
  useEffect(() => {
    setKeyMap((m) => {
      const next: Record<string, string> = {};
      for (const k of entityKeys) next[k] = m[k] ?? (labelColumns.includes(k) ? k : '');
      return next;
    });
    // entityKeys is derived from chosen views; its string form is a stable dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entityKeys.join('|'), labelColumns]);

  useEffect(() => {
    const firstDate = labels.data?.columns.find((c) => c.kind === 'datetime')?.name ?? '';
    setTimeColumn(firstDate);
  }, [labels.data]);

  const body = (): TrainingSetBody => ({
    name: name.trim() || 'training_set',
    project_id: projectId ?? null,
    label_data_source_id: labelsId,
    key_map: Object.fromEntries(Object.entries(keyMap).filter(([, v]) => v)),
    timestamp_column: timeColumn || null,
    features: viewIds.map((id) => ({ feature_view_id: id })),
    engine,
  });
  const sqlRun = useMutation({
    mutationFn: () => {
      const b = body();
      return featPlatformApi.trainingSetSql(wsId, {
        label_data_source_id: b.label_data_source_id,
        key_map: b.key_map,
        timestamp_column: b.timestamp_column,
        features: b.features,
      });
    },
    onSuccess: setSqlPlan,
  });

  const previewRun = useMutation({
    mutationFn: () => featureStoreApi.previewTrainingSet(wsId, body()),
    onSuccess: setPreview,
  });
  const build = useMutation({
    mutationFn: () => featureStoreApi.buildTrainingSet(wsId, body()),
    onSuccess: (set) => {
      void qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
      void qc.invalidateQueries({ queryKey: ['training-sets', wsId] });
      setPreview(null);
      setName('');
      onBuilt(set);
    },
  });
  const resetPreview = previewRun.reset;
  const resetBuild = build.reset;
  useEffect(() => {
    if (open) {
      resetPreview();
      resetBuild();
    }
  }, [open, resetPreview, resetBuild]);
  // Any change makes the preview out of date.
  useEffect(() => {
    setPreview(null);
    setSqlPlan(null);
  }, [labelsId, viewIds, keyMap, timeColumn]);

  const missing = !name.trim()
    ? t('featureStore.set.needName')
    : !labelsId
      ? t('featureStore.set.needLabels')
      : viewIds.length === 0
        ? t('featureStore.set.needViews')
        : entityKeys.some((k) => !keyMap[k])
          ? t('featureStore.set.needKeys')
          : null;
  const busy = previewRun.isPending || build.isPending;
  const rows = preview?.summary.rows ?? 0;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="xl"
      title={t('featureStore.set.title')}
      description={t('featureStore.set.body')}
      footer={
        <div className="flex w-full flex-wrap items-center justify-end gap-2">
          {missing ? <span className="mr-auto text-xs text-ink-500">{missing}</span> : null}
          <Button onClick={onClose} data-dialog-close>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button disabled={!!missing || busy} onClick={() => previewRun.mutate()}>
            {previewRun.isPending ? t('featureStore.set.previewing') : t('featureStore.set.preview')}
          </Button>
          <Button variant="primary" disabled={!!missing || busy} onClick={() => build.mutate()}>
            {build.isPending ? t('featureStore.set.building') : t('featureStore.set.build')}
          </Button>
        </div>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <div className="flex items-center gap-1">
              <label className="field" htmlFor="ts-name">
              {t('featureStore.set.name')}
            </label>
              <HelpTip id="data.fsSetName" />
            </div>
            <input
              id="ts-name"
              className="input"
              value={name}
              maxLength={200}
              placeholder={t('featureStore.set.namePlaceholder')}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label className="field" htmlFor="ts-labels">
              {t('featureStore.set.labels')}
            </label>
              <HelpTip id="data.fsLabels" />
            </div>
            <Select
              id="ts-labels"
              value={labelsId}
              onChange={setLabelsId}
              options={[
                { value: '', label: t('featureStore.set.pickLabels') },
                ...(sources.data ?? []).map((d) => ({ value: d.id, label: d.name })),
              ]}
            />
          </div>
        </div>

        <fieldset>
          <legend className="field">{t('featureStore.set.views')}</legend>
          {(views.data ?? []).length === 0 ? (
            <p className="text-xs text-ink-500">{t('featureStore.set.noViews')}</p>
          ) : (
            <div className="grid max-h-44 grid-cols-1 gap-1.5 overflow-y-auto rounded-lg border border-ink-200 p-2 dark:border-ink-700 sm:grid-cols-2">
              {(views.data ?? []).map((v) => (
                <label key={v.id} className="flex min-w-0 items-center gap-2 text-[13px]">
                  <Checkbox
                    checked={viewIds.includes(v.id)}
                    onChange={(on) =>
                      setViewIds((ids) => (on ? [...ids, v.id] : ids.filter((x) => x !== v.id)))
                    }
                    aria-label={v.name}
                  />
                  <span className="truncate">
                    {v.name} <span className="text-ink-500">v{v.version}</span>
                  </span>
                </label>
              ))}
            </div>
          )}
        </fieldset>

        {labelsId && entityKeys.length > 0 ? (
          <div className="grid gap-4 sm:grid-cols-2">
            {entityKeys.map((k) => (
              <div key={k}>
                <div className="flex items-center gap-1">
                  <label className="field" htmlFor={`ts-key-${k}`}>
                  {t('featureStore.set.keyFor', { key: k })}
                </label>
                  <HelpTip id="data.entityKey" />
                </div>
                <Select
                  id={`ts-key-${k}`}
                  value={keyMap[k] ?? ''}
                  onChange={(v) => setKeyMap((m) => ({ ...m, [k]: v }))}
                  options={[
                    { value: '', label: t('featureStore.set.pickColumn') },
                    ...labelColumns.map((c) => ({ value: c, label: c })),
                  ]}
                />
              </div>
            ))}
          </div>
        ) : null}

        {labelsId ? (
          <div>
            <WithHelp id="data.pointInTime">
              <label className="field" htmlFor="ts-time">
                {t('featureStore.set.time')}
              </label>
            </WithHelp>
            <Select
              id="ts-time"
              value={timeColumn}
              onChange={setTimeColumn}
              options={[
                { value: '', label: t('featureStore.set.timeNone') },
                ...labelColumns.map((c) => ({ value: c, label: c })),
              ]}
            />
          </div>
        ) : null}

        {labelsId ? (
          <div className="space-y-2" data-testid="join-engine">
            <WithHelp id="data.warehouseJoin">
              <label className="field" htmlFor="ts-engine">
                {t('featureStore.platform.engine.label')}
              </label>
            </WithHelp>
            <div className="flex flex-wrap items-center gap-2">
              <Select
                id="ts-engine"
                className="w-64"
                value={engine}
                onChange={(v) => setEngine(v as JoinEngine)}
                options={[
                  { value: 'auto', label: t('featureStore.platform.engine.auto') },
                  { value: 'local', label: t('featureStore.platform.engine.local') },
                  { value: 'warehouse', label: t('featureStore.platform.engine.warehouse') },
                ]}
              />
              <Button disabled={!!missing || sqlRun.isPending} onClick={() => sqlRun.mutate()}>
                {t('featureStore.platform.engine.showSql')}
              </Button>
            </div>
            {sqlRun.isError ? <p className="error">{errorMessage(sqlRun.error)}</p> : null}
            {sqlPlan ? (
              sqlPlan.pushable && sqlPlan.sql ? (
                <pre className="max-h-48 overflow-auto rounded bg-ink-50 p-2 text-[12px] dark:bg-ink-800" data-testid="warehouse-sql">
                  {sqlPlan.sql}
                </pre>
              ) : (
                <p className="text-xs text-ink-500" data-testid="warehouse-sql-reason">
                  {t('featureStore.platform.engine.notPushable', {
                    reason: t(`featureStore.platform.engine.reasons.${sqlPlan.reason ?? 'unknown'}`, { defaultValue: sqlPlan.detail ?? '' }),
                  })}
                </p>
              )
            ) : null}
          </div>
        ) : null}

        {preview ? (
          <div className="space-y-2" data-testid="training-set-preview">
            {preview.summary.engine === 'warehouse' ? (
              <p className="text-xs text-ink-500">{t('featureStore.platform.engine.ranInWarehouse')}</p>
            ) : null}
            <ul className="space-y-0.5 text-xs text-ink-600 dark:text-ink-300">
              {preview.summary.views.map((v) => (
                <li key={v.feature_view_id}>
                  {t('featureStore.set.matched', {
                    name: v.name,
                    version: v.version,
                    matched: formatInteger(v.matched),
                    rows: formatInteger(rows),
                  })}
                  {Object.keys(v.renamed).length > 0
                    ? ` ${t('featureStore.set.renamed', { names: Object.values(v.renamed).join(', ') })}`
                    : ''}
                </li>
              ))}
              {preview.summary.rows_without_time > 0 ? (
                <li>{t('featureStore.set.withoutTime', { n: formatInteger(preview.summary.rows_without_time) })}</li>
              ) : null}
              {preview.summary.rows_without_key > 0 ? (
                <li>{t('featureStore.set.withoutKey', { n: formatInteger(preview.summary.rows_without_key) })}</li>
              ) : null}
            </ul>
            <div className="overflow-x-auto rounded-lg border border-ink-200 dark:border-ink-700">
              <table className="min-w-full text-left text-[12px]">
                <thead className="bg-ink-50 dark:bg-ink-800">
                  <tr>
                    {preview.columns.slice(0, PREVIEW_COLUMNS).map((c) => (
                      <th key={c} className="whitespace-nowrap px-2 py-1 font-medium">
                        {c}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.map((r, i) => (
                    <tr key={i} className="border-t border-ink-100 dark:border-ink-800">
                      {preview.columns.slice(0, PREVIEW_COLUMNS).map((c) => (
                        <td key={c} className="whitespace-nowrap px-2 py-1 tabular-nums">
                          {r[c] === null || r[c] === undefined ? '—' : String(r[c])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}

        {previewRun.isError ? <p className="error">{errorMessage(previewRun.error)}</p> : null}
        {build.isError ? <p className="error">{errorMessage(build.error)}</p> : null}
      </div>
    </Dialog>
  );
}
