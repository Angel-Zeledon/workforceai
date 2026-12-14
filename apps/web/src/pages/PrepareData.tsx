/**
 * /workspaces/:wsId/prepare[/:dataSourceId] — "Prepare data".
 *
 * A step list that combines and reshapes existing datasets into a new, derived
 * dataset (join, stack, filter, group, pivot, formulas...). Every step shows
 * the rows it keeps and the first rows it produces (server-side preview on a
 * sample); saving builds the real table in the background. These steps run once,
 * before training: they are not the training-time steps of a pipeline.
 */
import { useEffect, useMemo, useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Database, Loader2, Plus, RefreshCw, Save, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { dataPrepApi, type PrepOp, type Recipe } from '@/api/dataprep';
import { dataSourcesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { ErrorLine, PreviewTable, StepCard, WarningLine } from '@/components/dataprep/StepCard';
import { OP_ICONS } from '@/components/dataprep/stepMeta';
import { INPUT, Field } from '@/components/dataprep/StepForms';
import { useTt } from '@/components/dataprep/tt';
import {
  MAX_INPUTS,
  MAX_STEPS,
  OPS,
  aliasFor,
  emptyRecipe,
  newStep,
  recipeComplete,
  removeInput,
  removeStep,
  sourcesFor,
  stepComplete,
  toPayload,
} from '@/components/dataprep/recipe.helpers';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { ScalePrepareCard } from '@/components/scale/ScalePrepareCard';
import { formatInteger } from '@/i18n/format';

const FILE_KINDS = new Set(['csv_upload', 'excel_upload', 'parquet_upload', 'derived']);

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return v;
}

export function PrepareData() {
  const { wsId = '', dataSourceId } = useParams<{ wsId: string; dataSourceId?: string }>();
  const editing = !!dataSourceId;
  const tt = useTt();
  const { t } = useTranslation('data');
  const nav = useNavigate();
  const qc = useQueryClient();
  const { canWrite } = useWorkspaceAccess(wsId);

  const [recipe, setRecipe] = useState<Recipe>(emptyRecipe);
  const [name, setName] = useState('');
  const [autoRecompute, setAutoRecompute] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(!editing);

  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });
  const existing = useQuery({
    queryKey: ['derivation', dataSourceId],
    queryFn: () => dataPrepApi.derivation(dataSourceId as string),
    enabled: editing,
  });
  const selfSource = useQuery({
    queryKey: ['data-source', dataSourceId],
    queryFn: () => dataSourcesApi.get(dataSourceId as string),
    enabled: editing,
  });

  // Load the stored recipe once.
  useEffect(() => {
    if (!editing || loaded || !existing.data || !selfSource.data) return;
    if (existing.data.recipe) setRecipe(existing.data.recipe);
    setName(selfSource.data.name);
    setAutoRecompute(!!existing.data.auto_recompute);
    setLoaded(true);
  }, [editing, loaded, existing.data, selfSource.data]);

  const choices = useMemo(
    () =>
      (sources.data ?? []).filter(
        (d) =>
          FILE_KINDS.has(d.kind) &&
          d.id !== dataSourceId &&
          (d.kind !== 'derived' || (d.config as { status?: string }).status === 'ready'),
      ),
    [sources.data, dataSourceId],
  );
  const byId = useMemo(() => new Map((sources.data ?? []).map((d) => [d.id, d])), [sources.data]);

  // Preview only the steps that are filled in, in order.
  const firstIncomplete = recipe.steps.findIndex((s) => !stepComplete(s));
  const ready = firstIncomplete === -1 ? recipe.steps : recipe.steps.slice(0, firstIncomplete);
  const previewRecipe = useMemo(() => toPayload({ ...recipe, steps: ready }), [recipe, ready]);
  const debounced = useDebounced(JSON.stringify(previewRecipe), 450);
  const preview = useQuery({
    queryKey: ['prep-preview', wsId, debounced],
    queryFn: ({ signal }) => dataPrepApi.preview(wsId, JSON.parse(debounced) as Recipe, signal),
    enabled:
      !!wsId && loaded && recipe.inputs.length > 0 && ready.length > 0 && debounced === JSON.stringify(previewRecipe),
    placeholderData: keepPreviousData,
    staleTime: 30_000,
    retry: false,
  });
  const reports = useMemo(() => new Map((preview.data?.steps ?? []).map((s) => [s.id, s])), [preview.data]);
  const pending = preview.isFetching || debounced !== JSON.stringify(previewRecipe);

  const columnsOf = (ref: string): string[] => {
    const input = recipe.inputs.find((i) => i.alias === ref);
    if (input) {
      const cols = (byId.get(input.data_source_id)?.config as { columns?: string[] } | undefined)?.columns;
      return Array.isArray(cols) ? cols : [];
    }
    return reports.get(ref)?.columns.map((c) => c.name) ?? [];
  };

  const patchRecipe = (patch: Partial<Recipe>) => setRecipe((r) => ({ ...r, ...patch }));
  const patchStep = (id: string, patch: Partial<Recipe['steps'][number]>) =>
    setRecipe((r) => ({ ...r, steps: r.steps.map((s) => (s.id === id ? { ...s, ...patch } : s)) }));

  const addInput = (id: string) => {
    const ds = byId.get(id);
    if (!ds) return;
    setRecipe((r) => ({
      ...r,
      inputs: [...r.inputs, { alias: aliasFor(ds.name, r.inputs.map((i) => i.alias)), data_source_id: id }],
    }));
  };
  const addStep = (op: PrepOp) => {
    const step = newStep(op, recipe);
    setRecipe((r) => ({ ...r, steps: [...r.steps, step] }));
    setOpen(step.id);
  };

  const save = useMutation({
    mutationFn: () => {
      const body = toPayload(recipe);
      return editing
        ? dataPrepApi.updateRecipe(dataSourceId as string, { recipe: body, auto_recompute: autoRecompute })
        : dataPrepApi.create(wsId, { name: name.trim(), recipe: body, auto_recompute: autoRecompute });
    },
    onSuccess: (ds) => {
      qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
      qc.invalidateQueries({ queryKey: ['derivation', ds.id] });
      qc.invalidateQueries({ queryKey: ['data-source', ds.id] });
      nav(`/workspaces/${wsId}/datasets/${ds.id}`);
    },
  });

  const complete = recipeComplete(recipe);
  const previewOk = !!preview.data && !preview.data.error && ready.length === recipe.steps.length && !pending;
  const canSave = canWrite && complete && previewOk && (editing || name.trim().length > 0) && !save.isPending;
  const finalColumns = preview.data?.columns ?? [];
  const finalReport = reports.get(recipe.steps.at(-1)?.id ?? '');
  const unusedChoices = choices.filter((d) => !recipe.inputs.some((i) => i.data_source_id === d.id));

  if (!loaded) {
    return (
      <p role="status" className="py-10 text-center text-sm text-ink-500">
        {t('prepare.loading')}
      </p>
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title={editing ? t('prepare.editTitle', { name: selfSource.data?.name ?? '' }) : t('prepare.title')}
        meta={<span>{t('prepare.subtitle')}</span>}
      />

      <p className="flex items-start gap-2 rounded-[12px] border border-accent-200 bg-accent-50/60 px-3.5 py-2.5 text-[12.5px] text-ink-700 dark:border-accent-900 dark:bg-accent-950/30 dark:text-ink-200">
        <Database className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden />
        <span>
          {t('prepare.note')} <HelpTip id="data.derivedDataset" className="align-middle" />
        </span>
      </p>

      {editing && existing.data?.status === 'failed' && existing.data.error && <ErrorLine e={existing.data.error} />}
      {editing && existing.data?.stale && (
        <p className="rounded-[12px] border border-amber-200 bg-amber-50 px-3.5 py-2 text-[12.5px] text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
          {t('prepare.stale')}
        </p>
      )}

      {/* ------------------------------------------------------------ datasets */}
      <Card header={<span>{t('prepare.inputs.title')}</span>}>
        {sources.isLoading ? (
          <p role="status" className="text-sm text-ink-500">{t('prepare.loading')}</p>
        ) : choices.length === 0 && recipe.inputs.length === 0 ? (
          <EmptyState
            icon={Database}
            title={t('prepare.inputs.noneTitle')}
            description={t('prepare.inputs.noneBody')}
            action={{ label: t('prepare.inputs.goData'), to: `/workspaces/${wsId}/datasets` }}
          />
        ) : (
          <div className="space-y-2.5">
            <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{t('prepare.inputs.hint')}</p>
            <ul className="space-y-2">
              {recipe.inputs.map((i) => {
                const ds = byId.get(i.data_source_id);
                const rows = (ds?.config as { rows?: number } | undefined)?.rows;
                return (
                  <li key={i.alias} className="flex items-center gap-2 rounded-lg border border-[#ececef] px-3 py-2 dark:border-ink-800">
                    <Database className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-medium text-ink-900 dark:text-ink-50">{ds?.name ?? i.alias}</span>
                      <span className="block truncate text-[11.5px] text-ink-500 dark:text-ink-400">
                        {t('prepare.inputs.calledAs', { alias: i.alias })}
                        {rows != null ? ` · ${t('prepare.inputs.rows', { count: rows, formatted: formatInteger(rows) })}` : ''}
                      </span>
                    </span>
                    <button
                      type="button"
                      aria-label={t('prepare.inputs.remove', { name: ds?.name ?? i.alias })}
                      disabled={!canWrite}
                      onClick={() => setRecipe((r) => removeInput(r, i.alias))}
                      className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-ink-500 hover:bg-ink-100 disabled:opacity-40 dark:hover:bg-ink-800"
                    >
                      <Trash2 className="h-4 w-4" aria-hidden />
                    </button>
                  </li>
                );
              })}
            </ul>
            {recipe.inputs.length < MAX_INPUTS && unusedChoices.length > 0 && (
              <div className="flex items-center gap-1.5">
              <Select
                aria-label={t('prepare.inputs.add')}
                value=""
                disabled={!canWrite}
                onChange={(v) => v && addInput(v)}
                options={[
                  { value: '', label: t('prepare.inputs.add') },
                  ...unusedChoices.map((d) => ({ value: d.id, label: d.name })),
                ]}
                className="sm:max-w-xs"
              />
              <HelpTip id="data.prepAddInput" />
              </div>
            )}
          </div>
        )}
      </Card>

      {/* --------------------------------------------------------------- steps */}
      {recipe.inputs.length > 0 && (
        <section aria-labelledby="prep-steps">
          <h2 id="prep-steps" className="h-section mb-2">{t('prepare.steps.title')}</h2>
          {recipe.steps.length === 0 && (
            <p className="mb-3 text-[12.5px] text-ink-500 dark:text-ink-400">{t('prepare.steps.empty')}</p>
          )}
          <ol className="space-y-2.5">
            {recipe.steps.map((s, i) => (
              <StepCard
                key={s.id}
                step={s}
                index={i}
                report={reports.get(s.id)}
                pending={pending}
                open={open === s.id}
                disabled={!canWrite}
                sources={sourcesFor(recipe, s.id)}
                columnsOf={columnsOf}
                onToggle={() => setOpen(open === s.id ? null : s.id)}
                onChange={(p) => patchStep(s.id, p)}
                onRemove={() => {
                  setRecipe((r) => removeStep(r, s.id));
                  setOpen(null);
                }}
              />
            ))}
          </ol>
          {canWrite && recipe.steps.length < MAX_STEPS && (
            <div className="mt-3">
              <div className="mb-1.5 text-[12px] font-medium text-ink-600 dark:text-ink-300">{t('prepare.steps.add')}</div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
                {OPS.map((op) => {
                  const Icon = OP_ICONS[op];
                  return (
                    <button
                      key={op}
                      type="button"
                      onClick={() => addStep(op)}
                      title={tt(`prepare.ops.${op}.desc`)}
                      className="flex items-center gap-2 rounded-[10px] border border-[#ececef] bg-white px-2.5 py-2 text-left text-[12.5px] font-medium text-ink-800 hover:border-accent-300 hover:bg-accent-50/50 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-100 dark:hover:bg-ink-800"
                    >
                      <Icon className="h-4 w-4 shrink-0 text-accent-600" aria-hidden />
                      <span className="min-w-0 truncate">{tt(`prepare.ops.${op}.name`)}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </section>
      )}

      {/* -------------------------------------------------------------- result */}
      {recipe.steps.length > 0 && (
        <Card header={<span>{t('prepare.result.title')}</span>}>
          <div className="space-y-3">
            {preview.isError && <p role="alert" className="text-[12.5px] text-red-700 dark:text-red-300">{errorMessage(preview.error)}</p>}
            {preview.data?.error && <ErrorLine e={preview.data.error} />}
            {!complete && <p className="text-[12.5px] text-ink-500">{t('prepare.result.finish')}</p>}
            {preview.data?.sampled && (
              <p className="text-[12px] text-ink-500 dark:text-ink-400">
                {t('prepare.result.sampled', { rows: formatInteger(Object.values(preview.data.inputs)[0]?.used_rows ?? 0) })}
              </p>
            )}
            {previewOk && preview.data && (
              <>
                <p className="text-[13px] font-medium text-ink-900 dark:text-ink-50">
                  {t('prepare.result.shape', {
                    rows: formatInteger(preview.data.rows ?? 0),
                    cols: formatInteger(finalColumns.length),
                  })}
                </p>
                {finalReport && <PreviewTable columns={finalReport.columns} rows={finalReport.preview} />}
              </>
            )}
            {preview.data && preview.data.warnings.length > 0 && (
              <ul className="space-y-1.5" aria-label={t('prepare.warnings')}>
                {preview.data.warnings.map((w, i) => (
                  <WarningLine key={`${w.code}-${w.step}-${i}`} w={w} />
                ))}
              </ul>
            )}
            <Field label={t('prepare.result.target')} help="data.leakage">
              <input
                className={INPUT}
                aria-label={t('prepare.result.target')}
                disabled={!canWrite}
                value={recipe.target ?? ''}
                placeholder={t('prepare.result.targetPlaceholder')}
                onChange={(e) => patchRecipe({ target: e.target.value || null })}
              />
              <p className="mt-1 text-[11.5px] text-ink-500 dark:text-ink-400">{t('prepare.result.targetHint')}</p>
            </Field>
          </div>
        </Card>
      )}

      {recipe.steps.length > 0 && (
        <ScalePrepareCard workspaceId={wsId} recipe={toPayload(recipe)} canWrite={canWrite} complete={complete} />
      )}

      {/* ---------------------------------------------------------------- save */}
      {recipe.steps.length > 0 && (
        <Card>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_auto] sm:items-end">
            <div className="space-y-3">
              {!editing && (
                <Field label={t('prepare.save.name')} help="data.prepSaveName">
                  <input
                    className={INPUT}
                    aria-label={t('prepare.save.name')}
                    maxLength={128}
                    disabled={!canWrite}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                </Field>
              )}
              <div className="flex items-center gap-2.5 text-[12.5px] text-ink-700 dark:text-ink-200">
                <label className="flex items-center gap-2.5">
                  <Switch checked={autoRecompute} onChange={setAutoRecompute} disabled={!canWrite} aria-label={t('prepare.save.auto')} />
                  <span>{t('prepare.save.auto')}</span>
                </label>
                <HelpTip id="data.autoRecompute" />
              </div>
            </div>
            <Button
              variant="primary"
              icon={save.isPending ? Loader2 : editing ? RefreshCw : Save}
              disabled={!canSave}
              onClick={() => save.mutate()}
              title={!canWrite ? t('prepare.save.readOnly') : undefined}
            >
              {editing ? t('prepare.save.update') : t('prepare.save.create')}
            </Button>
          </div>
          {save.isError && <p role="alert" className="mt-2 text-[12.5px] text-red-700 dark:text-red-300">{errorMessage(save.error)}</p>}
          {!canWrite && <p className="mt-2 text-[12px] text-ink-500">{t('prepare.save.readOnly')}</p>}
          <p className="mt-2 text-[11.5px] text-ink-500 dark:text-ink-400">
            <Plus className="mr-1 inline h-3 w-3" aria-hidden />
            {t('prepare.save.footnote')}{' '}
            <Link className="text-accent-700 underline dark:text-accent-300" to={`/workspaces/${wsId}/datasets`}>
              {t('prepare.save.back')}
            </Link>
          </p>
        </Card>
      )}
    </div>
  );
}
