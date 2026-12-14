/**
 * Step 2 of "Start with a question": what the data needs, where it comes from
 * (example, file, shop, a table already here), which column holds what, the
 * data doctor for questions that train a model, then "Get my answer".
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { CircleAlert, CircleCheck, Download, Loader2, Play, Sparkles, Store, Upload, Wand2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import {
  customersApi,
  dataSourcesApi,
  sampleDatasetsApi,
  useCaseTemplatesApi,
  type UseCaseTemplate,
} from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { saveBlob } from '@/api/downloads';
import type { DoctorFix } from '@/api/doctor';
import type { CalendarCountry } from '@/api/types';
import { AddDataDialog, type AddDataTab } from '@/components/AddDataDialog';
import { DataDoctor } from '@/components/doctor/DataDoctor';
import { useDoctor } from '@/components/doctor/useDoctor';
import { CALENDAR_COUNTRIES } from '@/components/ForecastSettings.helpers';
import { isFixApplied } from '@/components/preflight/preflightFixes';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { settingsPath } from '@/nav/settingsSections';
import {
  EXAMPLE_CAMPAIGN_CSV,
  EXAMPLE_ORDERS_CSV,
  buildOwnPipeline,
  duplicateRoles,
  matchColumns,
  missingRoles,
  trainsModel,
  type ColumnMap,
  type Question,
  type RoleId,
} from './questions';
import { datasetColumns, latestDataset, withFixes, withFreeName } from './startActions';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

/** Doctor fixes that only edit the pipeline we are about to create. */
const AUTO_FIXES = new Set(['drop_columns', 'add_step', 'set_class_weight', 'drop_rare_classes', 'set_folds']);

export interface DataChoice {
  dataSourceId: string;
  datasetId: string;
  map: ColumnMap;
  columns: string[];
  pipeline: ReturnType<typeof buildOwnPipeline> | null;
  sourceName: string;
}

export function DataStep({
  wsId,
  question: q,
  template,
  dataSourceId,
  savedMap,
  canWrite,
  busy,
  error,
  onSource,
  onMap,
  onUseExample,
  onGo,
}: {
  wsId: string;
  question: Question;
  template: UseCaseTemplate | undefined;
  dataSourceId: string | undefined;
  savedMap: ColumnMap | undefined;
  canWrite: boolean;
  busy: boolean;
  error: unknown;
  onSource: (id: string) => void;
  onMap: (map: ColumnMap) => void;
  /** Template questions: train on the template's own example data. */
  onUseExample: () => void;
  onGo: (choice: DataChoice) => void;
}) {
  const { t, i18n } = useTranslation('workspaces');
  const { t: tx } = useTranslation('experiments');
  const lang = i18n.language?.startsWith('es') ? 'es' : 'en';
  const qc = useQueryClient();
  const [dialog, setDialog] = useState<AddDataTab | null>(null);
  const [country, setCountry] = useState<CalendarCountry | ''>('');
  const [fixes, setFixes] = useState<DoctorFix[]>([]);
  const [downloadFailed, setDownloadFailed] = useState(false);

  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });
  const dataset = useQuery({
    queryKey: ['start-dataset', dataSourceId],
    queryFn: () => latestDataset(dataSourceId!),
    enabled: !!dataSourceId,
    retry: false,
  });
  const columns = useMemo(() => datasetColumns(dataset.data), [dataset.data]);
  const guessed = useMemo(() => matchColumns(q, columns, template), [q, columns, template]);
  // The person's choice wins where it still names a column of this table ('' = "not in my file").
  const map: ColumnMap = useMemo(() => {
    const out: ColumnMap = { ...guessed };
    for (const [role, col] of Object.entries(savedMap ?? {}) as [RoleId, string][]) {
      if (col === '') delete out[role];
      else if (columns.includes(col)) out[role] = col;
    }
    return out;
  }, [guessed, savedMap, columns]);

  const trains = trainsModel(q);
  const target = map.outcome ?? null;
  const wantsRecommended = !!dataSourceId && trains && template?.task !== 'time_series' && !!target;
  const recommended = useQuery({
    queryKey: ['start-recommended', dataSourceId, target],
    queryFn: () => dataSourcesApi.recommendations(dataSourceId!, { target_column: target ?? '' }),
    enabled: wantsRecommended,
    retry: false,
  });
  // Without the recommended steps the pipeline would train on raw columns: wait for them (or their failure).
  const stepsReady = !wantsRecommended || !recommended.isPending;
  const doctor = useDoctor(trains && target ? dataSourceId : null, target, template?.task);

  const pipeline = useMemo(() => {
    if (!trains || !template || !target) return null;
    const base = buildOwnPipeline({
      template,
      map,
      columns,
      recommended: (recommended.data?.recommendations ?? []).map((r) => r.step),
      country,
    });
    return withFixes(base, fixes);
  }, [trains, template, target, map, columns, recommended.data, country, fixes]);

  const example = useMutation({
    mutationFn: () =>
      q.example === 'sample' && q.sample
        ? addSample(wsId, q.sample, t('start.data.sampleName'), sources.data ?? [])
        : customersApi.example(wsId),
    onSuccess: (ds) => {
      void qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
      onSource(ds.id);
    },
  });

  const missing = dataSourceId && dataset.data ? missingRoles(q, map) : [];
  const dup = duplicateRoles(map);
  const suggested = (doctor.data?.findings ?? [])
    .filter((f) => !f.dismissed && (f.severity === 'blocker' || f.severity === 'warning'))
    .map((f) => f.fixes.find((x) => AUTO_FIXES.has(x.action)))
    .filter((x): x is DoctorFix => !!x)
    .filter((x) => !pipeline || !isFixApplied(x, pipeline.steps, pipeline.selection));
  const ready =
    !!dataSourceId &&
    !!dataset.data &&
    missing.length === 0 &&
    dup.length === 0 &&
    (!trains || (!!pipeline && stepsReady));
  const sourceName = sources.data?.find((d) => d.id === dataSourceId)?.name ?? '';

  const downloadExample = async () => {
    setDownloadFailed(false);
    try {
      if (q.example === 'template' && template) {
        await useCaseTemplatesApi.downloadTemplate(template.id, 'csv', lang);
      } else {
        const csv = q.id === 'discount' ? EXAMPLE_CAMPAIGN_CSV : EXAMPLE_ORDERS_CSV;
        saveBlob(new Blob([csv], { type: 'text/csv' }), `${q.id}-example.csv`);
      }
    } catch {
      setDownloadFailed(true);
    }
  };

  // The outcome is named by the question ("Paid late?"); other roles read the same everywhere.
  const roleLabel = (role: RoleId) =>
    role === 'outcome' ? t(`start.outcome.${q.id}`) : t(`start.roles.${role}`);

  return (
    <div className="space-y-4">
      <Card header={t('start.data.needsTitle')}>
        <p className="text-[13px] text-ink-700 dark:text-ink-200">{t(`start.questions.${q.id}.rows`)}</p>
        <ul className="mt-2 space-y-1.5" aria-label={t('start.data.needsAria')}>
          {q.requirements.map((r) => (
            <li key={r.role} className="flex flex-wrap items-baseline gap-x-2 text-[13px] text-ink-800 dark:text-ink-100">
              <span className="font-medium">{roleLabel(r.role)}</span>
              <span
                className={`rounded-full px-1.5 py-px text-[11px] font-medium ${
                  r.required
                    ? 'bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-300'
                    : 'bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-300'
                }`}
              >
                {r.required ? t('start.data.required') : t('start.data.optional')}
              </span>
            </li>
          ))}
        </ul>
        {q.id === 'discount' ? (
          <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-[13px] text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
            <WithHelp id="data.customersControlGroup">{t('start.data.discountNoTest')}</WithHelp>{' '}
            <Link className="font-medium underline" to={`/workspaces/${wsId}/customers`}>
              {t('start.data.discountStartTest')}
            </Link>
          </p>
        ) : null}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="ghost" icon={Download} onClick={() => void downloadExample()}>
            {t('start.data.downloadExample')}
          </Button>
          {downloadFailed ? (
            <span role="alert" className="text-[12px] text-danger-600">
              {t('start.data.downloadFailed')}
            </span>
          ) : null}
        </div>
      </Card>

      <Card header={t('start.data.bringTitle')}>
        {!canWrite ? (
          <p className="mb-2 text-[13px] text-ink-600 dark:text-ink-300">{t('start.readOnly')}</p>
        ) : null}
        <div className="flex flex-wrap items-center gap-2">
          {q.example === 'template' ? (
            <Button
              variant="primary"
              icon={busy ? Loader2 : Sparkles}
              disabled={!canWrite || busy || !template}
              onClick={onUseExample}
            >
              {t('start.data.useExample')}
            </Button>
          ) : null}
          {q.example === 'orders' || q.example === 'sample' ? (
            <Button
              variant="primary"
              icon={example.isPending ? Loader2 : Sparkles}
              disabled={!canWrite || example.isPending}
              onClick={() => example.mutate()}
            >
              {t('start.data.useExample')}
            </Button>
          ) : null}
          <Button icon={Upload} disabled={!canWrite} onClick={() => setDialog('file')}>
            {t('start.data.upload')}
          </Button>
          <Button icon={Store} disabled={!canWrite} onClick={() => setDialog('database')}>
            {t('start.data.connect')}
          </Button>
        </div>
        <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">
          {t('start.data.connectHint')}{' '}
          <Link className="text-accent-700 hover:underline dark:text-accent-400" to={settingsPath(wsId, 'connections')}>
            {t('start.data.connectSettings')}
          </Link>
        </p>
        {q.example === 'sample' ? (
          <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">{t('start.data.sampleIs')}</p>
        ) : null}
        {q.example === 'template' && template ? (
          <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">
            {t('start.data.exampleIs', { name: template.title, minutes: template.minutes })}
          </p>
        ) : null}
        <HelpLabel help="data.dataSource" className="mt-3 block max-w-md text-[13px] text-ink-700 dark:text-ink-200" label={<span className="mb-1 block">{t('start.data.pickExisting')}</span>}>
          <Select
            aria-label={t('start.data.pickExisting')}
            value={dataSourceId ?? ''}
            onChange={(v) => {
              setFixes([]);
              onSource(v);
            }}
            options={[
              { value: '', label: t('start.data.pickPlaceholder') },
              ...(sources.data ?? []).map((d) => ({ value: d.id, label: d.name })),
            ]}
          />
        </HelpLabel>
        {example.error ? <ErrorBanner error={example.error} className="mt-2" /> : null}
      </Card>

      {dataSourceId ? (
        <Card header={t('start.data.checkTitle', { name: sourceName })}>
          {dataset.isPending ? (
            <p role="status" className="text-[13px] text-ink-600 dark:text-ink-300">
              {t('start.data.reading')}
            </p>
          ) : dataset.isError || !dataset.data ? (
            <p role="alert" className="text-[13px] text-danger-600">
              {dataset.error ? errorMessage(dataset.error) : t('start.data.noSnapshot')}
            </p>
          ) : (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {q.requirements.map((r) => {
                  const col = map[r.role];
                  const ok = !!col && !dup.includes(r.role);
                  return (
                    <HelpLabel key={r.role} help="analysis.startColumnRole" className="block text-[13px] text-ink-700 dark:text-ink-200" label={
                      <span className="mb-1 flex items-center gap-1.5">
                        {ok ? (
                          <CircleCheck className="h-3.5 w-3.5 text-success-600" aria-hidden />
                        ) : r.required ? (
                          <CircleAlert className="h-3.5 w-3.5 text-danger-600" aria-hidden />
                        ) : null}
                        {roleLabel(r.role)}
                      </span>}>
                      <Select
                        aria-label={roleLabel(r.role)}
                        value={col ?? ''}
                        onChange={(v) => {
                          setFixes([]);
                          onMap({ ...(savedMap ?? {}), ...map, [r.role]: v });
                        }}
                        options={[
                          { value: '', label: r.required ? t('start.data.pickColumn') : t('start.data.notInFile') },
                          ...columns.map((c) => ({ value: c, label: c })),
                        ]}
                      />
                    </HelpLabel>
                  );
                })}
              </div>
              {missing.length > 0 ? (
                <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-300">
                  {t('start.data.missing', { what: missing.map(roleLabel).join(', ') })}
                </p>
              ) : null}
              {dup.length > 0 ? (
                <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-300">
                  {t('start.data.duplicate')}
                </p>
              ) : null}
              {template?.task === 'time_series' ? (
                <HelpLabel help="workspace.startHolidays" className="block max-w-xs text-[13px] text-ink-700 dark:text-ink-200" label={<span className="mb-1 block">{t('start.data.country')}</span>}>
                  <Select
                    aria-label={t('start.data.country')}
                    value={country}
                    onChange={(v) => setCountry(v as CalendarCountry | '')}
                    options={[
                      { value: '', label: t('start.data.noCountry') },
                      ...CALENDAR_COUNTRIES.map((c) => ({
                        value: c,
                        label: tx(`forecast.countries.${c}`),
                      })),
                    ]}
                  />
                </HelpLabel>
              ) : null}
              {trains && target && missing.length === 0 ? (
                <div className="space-y-2 border-t border-[#f1f1f3] pt-3 dark:border-ink-800">
                  <DataDoctor
                    dataSourceId={dataSourceId}
                    target={target}
                    task={template?.task}
                    readOnly={!canWrite}
                    onFix={(fix) => setFixes((f) => [...f, fix])}
                    isApplied={(fix) => !!pipeline && isFixApplied(fix, pipeline.steps, pipeline.selection)}
                  />
                  {canWrite && suggested.length > 0 ? (
                    <Button icon={Wand2} onClick={() => setFixes((f) => [...f, ...suggested])}>
                      {t('start.data.applyFixes', { count: suggested.length })}
                    </Button>
                  ) : null}
                </div>
              ) : null}
              <div className="flex flex-wrap items-center gap-3 border-t border-[#f1f1f3] pt-3 dark:border-ink-800">
                <Button
                  variant="primary"
                  icon={busy ? Loader2 : Play}
                  disabled={!canWrite || !ready || busy}
                  onClick={() =>
                    onGo({
                      dataSourceId,
                      datasetId: dataset.data!.id,
                      map,
                      columns,
                      pipeline,
                      sourceName,
                    })
                  }
                >
                  {busy ? t('start.data.going') : t(`start.go.${q.engine}`)}
                </Button>
                <span className="text-[12px] text-ink-500 dark:text-ink-400">{t(`start.goHint.${q.engine}`)}</span>
              </div>
            </div>
          )}
        </Card>
      ) : null}

      {error ? (
        <p role="alert" className="error">
          {errorMessage(error)}
        </p>
      ) : null}

      {dialog ? (
        <AddDataDialog
          workspaceId={wsId}
          open
          initialTab={dialog}
          onClose={() => setDialog(null)}
          onAdded={(_name, created) => {
            if (created) {
              setFixes([]);
              onSource(created.id);
            }
          }}
        />
      ) : null}
    </div>
  );
}

/**
 * The bundled sample table for a question, added once: an earlier copy
 * (registered from the same sample) is reused, otherwise a new one under a
 * free name ("… (2)").
 */
async function addSample(
  wsId: string,
  sample: string,
  name: string,
  sources: readonly { id: string; config?: Record<string, unknown> | null }[],
): Promise<{ id: string }> {
  const earlier = sources.find((d) => d.config?.source === 'sample' && d.config?.sample_name === sample);
  if (earlier) return earlier;
  return withFreeName(name, 'data_source_display_name_already_exists_in', (n) =>
    sampleDatasetsApi.register(wsId, sample, n),
  );
}
