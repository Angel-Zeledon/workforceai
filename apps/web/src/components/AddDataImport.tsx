/**
 * The three ways to get data without a file at hand, as tabs of the "Add data"
 * dialog: a public link, a sample dataset, and a synthetic copy of your own.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { FlaskConical, Link2, Loader2, ShieldAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import {
  dataImportApi,
  dataSourcesApi,
  datasetsApi,
  pipelineSpecsApi,
} from '@/api/endpoints';
import type { GalleryDataset, GalleryTask } from '@/api/endpoints';
import type { DataSource } from '@/api/types';
import { errorMessage } from '@/api/client';
import { planLimitFromError } from '@/api/planLimit';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { HelpTip } from '@/components/ui/HelpTip';
import { Button } from './ui/Button';
import { Checkbox } from './ui/Checkbox';
import { Select } from './ui/Select';
import { SegmentedControl } from './ui/SegmentedControl';
import { MAX_NAME_LENGTH, nameProblemFor } from './addData.helpers';
import { formatInteger } from '@/i18n/format';

/** Mirrors the server's default `PYCARET_SYNTHETIC_MAX_ROWS`. */
export const SYNTHETIC_MAX_ROWS = 100_000;
const SYNTHETIC_MIN_ROWS = 10;

function useExistingNames(workspaceId: string) {
  return useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
  });
}

/** `base`, or `base 2`, `base 3` ... the first name not taken yet. */
export function freeName(base: string, taken: ReadonlySet<string>): string {
  const clean = base.slice(0, MAX_NAME_LENGTH);
  if (!taken.has(clean)) return clean;
  for (let n = 2; ; n += 1) {
    const suffix = ` ${n}`;
    const candidate = clean.slice(0, MAX_NAME_LENGTH - suffix.length) + suffix;
    if (!taken.has(candidate)) return candidate;
  }
}

/** The server adds "(synthetic)" to a name that does not say it; mirror that for the preview. */
export function syntheticName(requested: string, sourceName: string): string {
  const base = requested.trim() || sourceName;
  const labelled = /synthetic|sint/i.test(base) ? base : `${base} (synthetic)`;
  return labelled.length > MAX_NAME_LENGTH
    ? `${labelled.slice(0, MAX_NAME_LENGTH - 12).trimEnd()} (synthetic)`
    : labelled;
}

function Footer({
  onCancel,
  submitLabel,
  pending,
  disabled,
  title,
}: {
  onCancel: () => void;
  submitLabel: string;
  pending: boolean;
  disabled: boolean;
  title?: string;
}) {
  const { t } = useTranslation('data');
  return (
    <div className="flex items-center justify-end gap-2 pt-2">
      <Button variant="ghost" onClick={onCancel}>
        {t('actions.cancel', { ns: 'common' })}
      </Button>
      <Button type="submit" variant="primary" disabled={disabled || pending} title={title}>
        {submitLabel}
      </Button>
    </div>
  );
}

function MutationError({ error, workspaceId }: { error: unknown; workspaceId: string }) {
  if (!error) return null;
  return planLimitFromError(error) ? (
    <PlanLimitNotice error={error} workspaceId={workspaceId} />
  ) : (
    <p className="error" role="alert">
      {errorMessage(error)}
    </p>
  );
}

// ------------------------------------------------------------------ from URL

export function UrlPanel({
  workspaceId,
  onDone,
  onCancel,
}: {
  workspaceId: string;
  onDone: (name: string, created: DataSource) => void;
  onCancel: () => void;
}) {
  const qc = useQueryClient();
  const { t } = useTranslation('data');
  const [url, setUrl] = useState('');
  const [name, setName] = useState('');
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => () => abortRef.current?.abort(), []);
  const existing = useExistingNames(workspaceId);

  const trimmed = url.trim();
  const schemeOk = /^https?:\/\//i.test(trimmed);
  const urlProblem = trimmed && !schemeOk ? t('addData.url.needHttp') : null;
  const nameProblem = name.trim() ? nameProblemFor(name.trim(), existing.data, t) : null;

  const fetchIt = useMutation({
    mutationFn: () => {
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      return dataImportApi.fromUrl(
        workspaceId,
        { url: trimmed, name: name.trim() || undefined },
        ctrl.signal,
      );
    },
    onSuccess: (created) => {
      void qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
      onDone(created.name, created);
    },
  });

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (trimmed && !urlProblem && !nameProblem && !fetchIt.isPending) fetchIt.mutate();
      }}
    >
      <div>
        <div className="flex items-center gap-1">
          <label className="field" htmlFor="add-data-url">
            {t('addData.url.label')}
          </label>
          <HelpTip id="data.urlImport" />
        </div>
        <div className="relative">
          <Link2
            className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400"
            aria-hidden
          />
          <input
            id="add-data-url"
            className="input w-full pl-8"
            type="url"
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder={t('addData.url.placeholder')}
            aria-invalid={urlProblem ? true : undefined}
            aria-describedby="add-data-url-hint"
          />
        </div>
        {urlProblem && <p className="error mt-1">{urlProblem}</p>}
        <p id="add-data-url-hint" className="mt-1 text-xs text-ink-500">
          {t('addData.url.hint')}
        </p>
      </div>

      <div>
        <label className="field" htmlFor="add-data-url-name">
          {t('addData.url.nameLabel')}
        </label>
        <input
          id="add-data-url-name"
          className="input w-full"
          value={name}
          maxLength={MAX_NAME_LENGTH}
          onChange={(e) => setName(e.target.value)}
          placeholder={t('addData.url.namePlaceholder')}
          aria-invalid={nameProblem ? true : undefined}
        />
        {nameProblem && <p className="error mt-1">{nameProblem}</p>}
      </div>

      <p className="rounded-lg bg-ink-50 px-3 py-2 text-xs text-ink-600 dark:bg-ink-800 dark:text-ink-300">
        {t('addData.url.privateHint')}
      </p>

      {fetchIt.isPending && (
        <p className="flex items-center gap-2 text-xs text-ink-500" role="status">
          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
          {t('addData.url.downloading')}
        </p>
      )}
      <MutationError error={fetchIt.error} workspaceId={workspaceId} />

      <Footer
        onCancel={() => {
          abortRef.current?.abort();
          onCancel();
        }}
        submitLabel={fetchIt.isPending ? t('addData.url.fetching') : t('addData.url.fetch')}
        pending={fetchIt.isPending}
        disabled={!trimmed || !!urlProblem || !!nameProblem}
        title={!trimmed ? t('addData.url.pasteFirst') : (urlProblem ?? nameProblem ?? undefined)}
      />
    </form>
  );
}

// ------------------------------------------------------------------- samples

const TASKS: GalleryTask[] = [
  'classification',
  'regression',
  'time_series',
  'anomaly',
  'clustering',
  'text',
];

export function SamplesPanel({
  workspaceId,
  projectId,
  onDone,
  onPipelineCreated,
  onCancel,
}: {
  workspaceId: string;
  projectId?: string;
  onDone: (name: string, created: DataSource) => void;
  onPipelineCreated: (specId: string) => void;
  onCancel: () => void;
}) {
  const qc = useQueryClient();
  const { t, i18n } = useTranslation('data');
  const lang = i18n.language?.startsWith('es') ? 'es' : 'en';
  const [task, setTask] = useState<'all' | GalleryTask>('all');
  const [makePipeline, setMakePipeline] = useState(true);
  const existing = useExistingNames(workspaceId);
  const gallery = useQuery({
    queryKey: ['dataset-gallery'],
    queryFn: () => dataImportApi.gallery(),
    staleTime: Infinity,
  });
  const taken = useMemo(() => new Set((existing.data ?? []).map((d) => d.name)), [existing.data]);
  const shown = (gallery.data ?? []).filter((g) => task === 'all' || g.task === task);

  const add = useMutation({
    mutationFn: async (g: GalleryDataset) => {
      const title = g.title[lang];
      const created = await dataImportApi.fromGallery(workspaceId, g.id, freeName(title, taken));
      let specId: string | null = null;
      if (makePipeline && projectId) {
        // A pipeline points at a dataset snapshot, not at the data source.
        let datasets = await datasetsApi.list(created.id);
        if (datasets.length === 0) {
          await datasetsApi.refresh(created.id);
          datasets = await datasetsApi.list(created.id);
        }
        const dataset = datasets[datasets.length - 1];
        if (dataset) {
          const spec = await pipelineSpecsApi.create(projectId, {
            name: title.slice(0, 100),
            task: created.suggested_task,
            target_column: created.suggested_target,
            dataset_id: dataset.id,
            steps: [],
            model_selection: { mode: 'single' },
          });
          specId = spec.id;
        }
      }
      return { created, specId };
    },
    onSuccess: ({ created, specId }) => {
      void qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
      if (specId) {
        void qc.invalidateQueries({ queryKey: ['pipeline-specs', projectId] });
        onPipelineCreated(specId);
      } else {
        onDone(created.name, created);
      }
    },
  });
  const pendingId = add.isPending ? add.variables?.id : null;

  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-600 dark:text-ink-300">{t('addData.samples.intro')}</p>
      <SegmentedControl<'all' | GalleryTask>
        aria-label={t('addData.samples.filterAria')}
        className="max-w-full overflow-x-auto"
        buttonClassName="shrink-0"
        value={task}
        onChange={setTask}
        options={[
          { value: 'all', label: t('addData.samples.all') },
          ...TASKS.map((k) => ({ value: k, label: t(`addData.samples.tasks.${k}`) })),
        ]}
      />
      {projectId && (
        <label className="flex cursor-pointer items-center gap-2 text-sm text-ink-700 dark:text-ink-200">
          <Checkbox
            checked={makePipeline}
            onChange={setMakePipeline}
            aria-label={t('addData.samples.alsoPipeline')}
          />
          <span>{t('addData.samples.alsoPipeline')}</span>
        </label>
      )}
      {gallery.isLoading && <p className="text-sm text-ink-500">{t('addData.samples.loading')}</p>}
      {gallery.error && <p className="error">{errorMessage(gallery.error)}</p>}
      <ul
        className="max-h-[22rem] divide-y divide-[#f1f1f3] overflow-y-auto rounded-xl border border-[#ececef] dark:divide-ink-800 dark:border-ink-800"
        aria-label={t('addData.samples.listAria')}
      >
        {shown.map((g) => (
          <li key={g.id} className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2 px-3 py-2.5">
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm font-medium text-ink-900 dark:text-ink-50">
                {g.title[lang]}
                <span className="rounded-full bg-accent-50 px-2 py-px text-[11px] font-medium text-accent-700 dark:bg-accent-500/15 dark:text-accent-300">
                  {t(`addData.samples.tasks.${g.task}`)}
                </span>
              </p>
              <p className="mt-0.5 text-xs text-ink-600 dark:text-ink-300">{g.description[lang]}</p>
              <p className="mt-0.5 text-xs text-ink-500">
                {t('addData.samples.meta', {
                  rows: formatInteger(g.rows),
                  columns: formatInteger(g.columns),
                })}
                {' · '}
                {g.target
                  ? t('addData.samples.target', { target: g.target })
                  : t('addData.samples.noTarget')}
              </p>
              <p className="mt-0.5 text-[11px] text-ink-400">
                {t('addData.samples.sourceLine', { source: g.source, licence: g.licence })}
              </p>
            </div>
            <Button
              onClick={() => add.mutate(g)}
              disabled={add.isPending}
              aria-label={t('addData.samples.useAria', { name: g.title[lang] })}
            >
              {pendingId === g.id ? t('addData.samples.adding') : t('addData.samples.use')}
            </Button>
          </li>
        ))}
        {gallery.data && shown.length === 0 && (
          <li className="px-3 py-4 text-sm text-ink-500">{t('addData.samples.empty')}</li>
        )}
      </ul>
      <MutationError error={add.error} workspaceId={workspaceId} />
      <div className="flex items-center justify-end pt-2">
        <Button variant="ghost" onClick={onCancel}>
          {t('actions.cancel', { ns: 'common' })}
        </Button>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------- synthetic

export function SyntheticPanel({
  workspaceId,
  onDone,
  onCancel,
}: {
  workspaceId: string;
  onDone: (name: string, created: DataSource) => void;
  onCancel: () => void;
}) {
  const qc = useQueryClient();
  const { t } = useTranslation('data');
  const existing = useExistingNames(workspaceId);
  const sources = useMemo(
    () => (existing.data ?? []).filter((d) => d.kind === 'csv_upload'),
    [existing.data],
  );
  const [sourceId, setSourceId] = useState('');
  const [rows, setRows] = useState('');
  const [name, setName] = useState('');
  const source = sources.find((d) => d.id === sourceId);
  const sourceRows = Number((source?.config as { rows?: number } | undefined)?.rows ?? 0);

  const pick = (id: string) => {
    setSourceId(id);
    const found = sources.find((d) => d.id === id);
    const n = Number((found?.config as { rows?: number } | undefined)?.rows ?? 0);
    setRows(n > 0 ? String(Math.min(n, SYNTHETIC_MAX_ROWS)) : '');
  };

  const rowsNumber = Number(rows);
  const rowsProblem =
    rows !== '' &&
    (!Number.isInteger(rowsNumber) ||
      rowsNumber < SYNTHETIC_MIN_ROWS ||
      rowsNumber > SYNTHETIC_MAX_ROWS)
      ? t('addData.synthetic.rowsHint', {
          min: formatInteger(SYNTHETIC_MIN_ROWS),
          max: formatInteger(SYNTHETIC_MAX_ROWS),
        })
      : null;
  const tooSmall = !!source && sourceRows > 0 && sourceRows < SYNTHETIC_MIN_ROWS;
  const finalName = source ? syntheticName(name, source.name) : '';
  const nameProblem =
    source && name.trim() ? nameProblemFor(finalName, existing.data, t) : null;

  const make = useMutation({
    mutationFn: () =>
      dataImportApi.synthetic(sourceId, {
        rows: rows ? rowsNumber : undefined,
        name: name.trim() || undefined,
      }),
    onSuccess: (created) => {
      void qc.invalidateQueries({ queryKey: ['data-sources', workspaceId] });
      onDone(created.name, created);
    },
  });

  if (existing.data && sources.length === 0) {
    return (
      <div className="space-y-4">
        <p className="text-sm text-ink-600 dark:text-ink-300">{t('addData.synthetic.noSources')}</p>
        <div className="flex justify-end">
          <Button variant="ghost" onClick={onCancel}>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (source && !rowsProblem && !nameProblem && !tooSmall && !make.isPending) make.mutate();
      }}
    >
      <p className="text-sm text-ink-600 dark:text-ink-300">{t('addData.synthetic.intro')}</p>
      <div>
        <div className="flex items-center gap-1">
          <label className="field" htmlFor="add-data-synth-source">
            {t('addData.synthetic.sourceLabel')}
          </label>
          <HelpTip id="data.syntheticCopy" />
        </div>
        <Select
          id="add-data-synth-source"
          value={sourceId}
          onChange={pick}
          options={[
            { value: '', label: t('addData.synthetic.pickSource') },
            ...sources.map((d) => ({ value: d.id, label: d.name })),
          ]}
        />
        {tooSmall && (
          <p className="error mt-1">
            {t('addData.synthetic.tooSmall', { min: formatInteger(SYNTHETIC_MIN_ROWS) })}
          </p>
        )}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label className="field" htmlFor="add-data-synth-rows">
            {t('addData.synthetic.rowsLabel')}
          </label>
          <input
            id="add-data-synth-rows"
            className="input w-full"
            type="number"
            inputMode="numeric"
            min={SYNTHETIC_MIN_ROWS}
            max={SYNTHETIC_MAX_ROWS}
            value={rows}
            onChange={(e) => setRows(e.target.value)}
            aria-invalid={rowsProblem ? true : undefined}
          />
          <p className={`mt-1 text-xs ${rowsProblem ? 'error' : 'text-ink-500'}`}>
            {t('addData.synthetic.rowsHint', {
              min: formatInteger(SYNTHETIC_MIN_ROWS),
              max: formatInteger(SYNTHETIC_MAX_ROWS),
            })}
          </p>
        </div>
        <div>
          <label className="field" htmlFor="add-data-synth-name">
            {t('addData.synthetic.nameLabel')}
          </label>
          <input
            id="add-data-synth-name"
            className="input w-full"
            value={name}
            maxLength={MAX_NAME_LENGTH}
            onChange={(e) => setName(e.target.value)}
            placeholder={source ? syntheticName('', source.name) : t('addData.synthetic.namePlaceholder')}
            aria-invalid={nameProblem ? true : undefined}
          />
          {nameProblem && <p className="error mt-1">{nameProblem}</p>}
        </div>
      </div>
      <div
        role="note"
        className="flex gap-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:bg-amber-500/10 dark:text-amber-200"
      >
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
        <p>{t('addData.synthetic.privacy')}</p>
      </div>
      <MutationError error={make.error} workspaceId={workspaceId} />
      <Footer
        onCancel={onCancel}
        submitLabel={make.isPending ? t('addData.synthetic.creating') : t('addData.synthetic.create')}
        pending={make.isPending}
        disabled={!source || !!rowsProblem || !!nameProblem || tooSmall}
        title={!source ? t('addData.synthetic.pickSource') : (rowsProblem ?? nameProblem ?? undefined)}
      />
    </form>
  );
}

/** Small "Synthetic" / "Sample" tag for a data source row, or null for an ordinary one. */
export function SourceOriginBadge({ config }: { config: Record<string, unknown> }) {
  const { t } = useTranslation('data');
  const origin = config.source;
  if (origin !== 'synthetic' && origin !== 'gallery') return null;
  const synthetic = origin === 'synthetic';
  return (
    <span
      className={`ml-2 inline-flex items-center gap-1 rounded-full px-2 py-px align-middle text-[11px] font-medium ${
        synthetic
          ? 'bg-amber-50 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300'
          : 'bg-ink-100 text-ink-700 dark:bg-ink-800 dark:text-ink-200'
      }`}
    >
      {synthetic && <FlaskConical className="h-3 w-3" aria-hidden />}
      {synthetic ? t('sources.badgeSynthetic') : t('sources.badgeSample')}
    </span>
  );
}
