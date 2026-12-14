/**
 * "Validation report": a model validation report of one exact model file, for
 * credit-scoring and fraud models. The server computes every test; the person
 * writes the scope, limitations and conclusion, runs the tests, reads the
 * traffic lights, finalizes (frozen, hashed) and exports PDF / JSON.
 * Used on the trial page and on a deployment (with its monitoring card).
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { FileCheck2, FileDown, Lock, Play, Plus, ShieldCheck, Trash2 } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage, localizeCode } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { currentLanguage } from '@/i18n';
import { formatDate } from '@/i18n/format';
import { JobProgress } from './JobProgress';
import { LightPill } from './LightPill';
import { MonitoringCard } from './MonitoringCard';
import { ResultsView } from './ResultsView';
import { useReportJob } from './useReportJob';
import { valreportApi, type ReportPatch } from './valreportApi';
import {
  TEXT_KEYS,
  type Report,
  type ReportConfig,
  type ReportJob,
  type ReportOptions,
  type ReportSummary,
  type TestKey,
  type TextKey,
} from './valreportTypes';
import { useConfirmAction } from '@/components/useConfirmAction';

export type ReportScope =
  | { kind: 'trial'; runId: string; trialId: string }
  | { kind: 'deployment'; deploymentId: string };

const scopeKey = (s: ReportScope) =>
  s.kind === 'trial' ? ['valreport', 'trial', s.runId, s.trialId] : ['valreport', 'deployment', s.deploymentId];

interface ListData {
  items: ReportSummary[];
  options: ReportOptions | null;
  canWrite: boolean;
  canAdmin: boolean;
  modelName: string | null;
  monitoringJob: ReportJob | null;
}

async function loadList(scope: ReportScope): Promise<ListData> {
  if (scope.kind === 'trial') {
    const r = await valreportApi.trialReports(scope.runId, scope.trialId);
    return {
      items: r.items,
      options: r.options,
      canWrite: r.can_write,
      canAdmin: false,
      modelName: null,
      monitoringJob: null,
    };
  }
  const r = await valreportApi.deploymentReports(scope.deploymentId);
  return {
    items: r.items,
    options: r.options,
    canWrite: r.can_write,
    canAdmin: r.can_admin,
    modelName: r.model?.name ?? null,
    monitoringJob: r.monitoring_job ?? null,
  };
}

export function ValidationReportPanel({ scope }: { scope: ReportScope }) {
  const { t } = useTranslation('valreport');
  const qc = useQueryClient();
  const key = scopeKey(scope);
  const list = useQuery({ queryKey: key, queryFn: () => loadList(scope), retry: false });
  const [selected, setSelected] = useState<string | null>(null);
  const items = list.data?.items ?? [];
  const current = selected && items.some((i) => i.id === selected) ? selected : (items[0]?.id ?? null);

  const create = useMutation({
    mutationFn: (from?: string) => {
      const body = from ? { from_report_id: from } : {};
      return scope.kind === 'trial'
        ? valreportApi.createForTrial(scope.runId, scope.trialId, body)
        : valreportApi.createForDeployment(scope.deploymentId, body);
    },
    onSuccess: (r) => {
      setSelected(r.id);
      qc.setQueryData(['valreport', 'report', r.id], r);
      void qc.invalidateQueries({ queryKey: key });
    },
  });

  if (list.isPending) return <p className="text-sm text-ink-500 dark:text-ink-400">{t('loading')}</p>;
  if (list.error) {
    return (
      <p role="alert" className="text-sm text-red-600 dark:text-red-400">
        {errorMessage(list.error)}
      </p>
    );
  }
  const data = list.data;
  const options = data.options;
  const supported = !!options?.supported;

  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">
        {t('lead')} <HelpTip id="valreport.report" />
      </p>
      {scope.kind === 'deployment' && (
        <p className="text-xs text-ink-500 dark:text-ink-400">
          {data.modelName ? t('deploymentModel', { name: data.modelName }) : t('noModel')}
        </p>
      )}
      {options && !supported && (
        <p role="status" className="text-[13px] text-amber-700 dark:text-amber-300">
          {t('notSupported', {
            reason: localizeCode(options.reason, options.reason_params, options.reason) ?? '',
          })}
        </p>
      )}

      <Card
        header={
          <>
            <FileCheck2 className="h-4 w-4 text-ink-500" aria-hidden />
            {t('versions')}
            {data.canWrite && supported && (
              <Button
                className="ml-auto"
                variant="primary"
                disabled={create.isPending}
                onClick={() => create.mutate(undefined)}
              >
                <Plus className="h-3.5 w-3.5" aria-hidden />
                {create.isPending ? t('creating') : t('new')}
              </Button>
            )}
          </>
        }
      >
        {create.error && (
          <p role="alert" className="mb-2 text-sm text-red-600 dark:text-red-400">
            {errorMessage(create.error)}
          </p>
        )}
        {items.length === 0 ? (
          <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('none')}</p>
        ) : (
          <ul className="divide-y divide-ink-100 dark:divide-ink-800" aria-label={t('versions')}>
            {items.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  onClick={() => setSelected(r.id)}
                  aria-current={r.id === current ? 'true' : undefined}
                  className={`flex w-full flex-wrap items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] ${
                    r.id === current ? 'bg-ink-100 dark:bg-ink-800' : 'hover:bg-ink-50 dark:hover:bg-ink-800/60'
                  }`}
                >
                  <span className="font-medium">{t('version', { version: r.version })}</span>
                  <span className="pill-neutral">{t(`kind.${r.kind}`)}</span>
                  <span className={r.status === 'final' ? 'pill-accent' : 'pill-neutral'}>
                    {t(`status.${r.status}`)}
                  </span>
                  {r.overall && <LightPill light={r.overall} />}
                  {r.title && <span className="min-w-0 truncate text-ink-700 dark:text-ink-200">{r.title}</span>}
                  <span className="ml-auto text-xs text-ink-500 dark:text-ink-400">
                    {r.computed_at ? formatDate(r.computed_at) : t('notComputed')}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {current && options && (
        <ReportEditor
          key={current}
          reportId={current}
          options={options}
          canWrite={data.canWrite}
          listKey={key}
          onNewVersion={(from) => create.mutate(from)}
          onDeleted={() => setSelected(null)}
        />
      )}

      {scope.kind === 'deployment' && (
        <MonitoringCard
          deploymentId={scope.deploymentId}
          canAdmin={data.canAdmin}
          options={options}
          listKey={key}
          job={data.monitoringJob}
        />
      )}

      <div
        role="note"
        className="flex items-start gap-2 rounded-lg border border-ink-200 bg-ink-50 px-3 py-2 text-[12.5px] text-ink-700 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-200"
      >
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
        <span>{t('disclaimer')}</span>
      </div>
    </div>
  );
}

const TEXT_HELP: Partial<Record<TextKey, HelpId>> = { conclusion: 'valreport.final' };

function ReportEditor({
  reportId,
  options,
  canWrite,
  listKey,
  onNewVersion,
  onDeleted,
}: {
  reportId: string;
  options: ReportOptions;
  canWrite: boolean;
  listKey: unknown[];
  onNewVersion: (from: string) => void;
  onDeleted: () => void;
}) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('valreport');
  const qc = useQueryClient();
  const rkey = ['valreport', 'report', reportId];
  const report = useQuery({ queryKey: rkey, queryFn: () => valreportApi.get(reportId), retry: false });
  const r = report.data;
  const [title, setTitle] = useState('');
  const [texts, setTexts] = useState<Record<TextKey, string>>(emptyTexts());
  const [config, setConfig] = useState<ReportConfig>({});
  const [dirty, setDirty] = useState(false);
  const [exportError, setExportError] = useState<unknown>(null);

  useEffect(() => {
    if (!r) return;
    setTitle(r.title ?? '');
    setTexts(Object.fromEntries(TEXT_KEYS.map((k) => [k, r.texts[k] ?? ''])) as Record<TextKey, string>);
    setConfig(r.config ?? {});
    setDirty(false);
  }, [r]);

  const stored = (next: Report) => {
    qc.setQueryData(rkey, next);
    void qc.invalidateQueries({ queryKey: listKey });
  };
  const patchBody = (): ReportPatch => ({
    title: title.trim() || null,
    texts,
    config: {
      positive_class: config.positive_class ?? null,
      oot_data_source_id: config.oot_data_source_id ?? null,
      oot_target_column: config.oot_target_column ?? null,
      segment_columns: config.segment_columns ?? null,
      thresholds: config.thresholds && Object.keys(config.thresholds).length ? config.thresholds : null,
    },
  });
  const save = useMutation({
    mutationFn: () => valreportApi.patch(reportId, patchBody()),
    onSuccess: (next) => {
      stored(next);
      setDirty(false);
    },
  });
  const computing = useReportJob(r?.job, () => {
    void qc.invalidateQueries({ queryKey: rkey });
    void qc.invalidateQueries({ queryKey: listKey });
  });
  const run = useMutation({
    mutationFn: async () => {
      if (dirty) {
        stored(await valreportApi.patch(reportId, patchBody()));
        setDirty(false);
      }
      return valreportApi.run(reportId, currentLanguage());
    },
    onSuccess: (job) => computing.start(job),
  });
  const finalize = useMutation({
    mutationFn: async () => {
      if (dirty) await valreportApi.patch(reportId, patchBody());
      return valreportApi.finalize(reportId);
    },
    onSuccess: stored,
  });
  const remove = useMutation({
    mutationFn: () => valreportApi.remove(reportId),
    onSuccess: () => {
      qc.removeQueries({ queryKey: rkey });
      void qc.invalidateQueries({ queryKey: listKey });
      onDeleted();
    },
  });
  const exporting = useMutation({
    mutationFn: (format: 'pdf' | 'json') => {
      const lang = currentLanguage();
      const name = `${r?.kind ?? 'validation'}_report_v${r?.version ?? 1}_${lang}.${format}`;
      return valreportApi.exportFile(reportId, format, lang, name);
    },
    onMutate: () => setExportError(null),
    onError: (e) => setExportError(e),
  });

  if (report.isPending) return <p className="text-sm text-ink-500 dark:text-ink-400">{t('loading')}</p>;
  if (report.error || !r) {
    return (
      <p role="alert" className="text-sm text-red-600 dark:text-red-400">
        {errorMessage(report.error)}
      </p>
    );
  }
  const editable = canWrite && r.status === 'draft' && r.kind === 'validation';
  const busy = save.isPending || run.isPending || finalize.isPending || remove.isPending || computing.active;
  const err = save.error ?? run.error ?? finalize.error ?? remove.error ?? computing.cancel.error ?? exportError;
  const change = <K extends keyof ReportConfig>(k: K, v: ReportConfig[K]) => {
    setConfig((c) => ({ ...c, [k]: v }));
    setDirty(true);
  };

  return (
    <>
      {dialog}
    <div className="space-y-4">
      <Card
        header={
          <>
            {r.status === 'final' ? (
              <Lock className="h-4 w-4 text-ink-500" aria-hidden />
            ) : (
              <FileCheck2 className="h-4 w-4 text-ink-500" aria-hidden />
            )}
            <span>
              {t(`kind.${r.kind}`)} {t('version', { version: r.version })}
            </span>
            <span className={r.status === 'final' ? 'pill-accent' : 'pill-neutral'}>{t(`status.${r.status}`)}</span>
            {r.overall && (
              <span className="inline-flex items-center gap-1 text-xs font-normal">
                {t('overall')} <LightPill light={r.overall} /> <HelpTip id="valreport.lights" />
              </span>
            )}
          </>
        }
      >
        <div className="flex flex-wrap items-center gap-2">
          {editable && (
            <>
              <Button variant="primary" disabled={busy} onClick={() => run.mutate()}>
                <Play className="h-3.5 w-3.5" aria-hidden />
                {run.isPending || computing.active ? t('running') : r.results ? t('rerun') : t('run')}
              </Button>
              <Button disabled={busy || !dirty} onClick={() => save.mutate()}>
                {save.isPending ? t('saving') : t('save')}
              </Button>
              <Button
                disabled={busy || !r.results || !texts.conclusion.trim()}
                onClick={() => {
                  ask({ title: t('finalize'), body: t('finalizeConfirm'), confirmLabel: t('finalize'), danger: false, onConfirm: () => finalize.mutate() });
                }}
              >
                <Lock className="h-3.5 w-3.5" aria-hidden />
                {finalize.isPending ? t('finalizing') : t('finalize')}
              </Button>
              <HelpTip id="valreport.final" />
            </>
          )}
          {r.results && (
            <>
              <Button disabled={exporting.isPending} onClick={() => exporting.mutate('pdf')}>
                <FileDown className="h-3.5 w-3.5" aria-hidden />
                {t('exportPdf')}
              </Button>
              <Button disabled={exporting.isPending} onClick={() => exporting.mutate('json')}>
                <FileDown className="h-3.5 w-3.5" aria-hidden />
                {t('exportJson')}
              </Button>
            </>
          )}
          {canWrite && r.kind === 'validation' && r.status === 'final' && (
            <Button disabled={busy} onClick={() => onNewVersion(r.id)}>
              <Plus className="h-3.5 w-3.5" aria-hidden />
              {t('newVersion')}
            </Button>
          )}
          {editable && (
            <Button
              variant="ghost"
              className="ml-auto"
              disabled={busy}
              onClick={() => {
                ask({ kind: 'delete', body: t('deleteConfirm'), onConfirm: () => remove.mutate() });
              }}
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden />
              {t('delete')}
            </Button>
          )}
        </div>
        {r.kind === 'validation' && (
          <JobProgress
            job={computing.job}
            canCancel={editable}
            cancelling={computing.cancel.isPending}
            onCancel={() => computing.cancel.mutate()}
          />
        )}
        {err ? (
          <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-400">
            {errorMessage(err)}
          </p>
        ) : null}
        {save.isSuccess && !dirty && !busy && (
          <p role="status" className="mt-2 text-xs text-ink-500 dark:text-ink-400">
            {t('saved')}
          </p>
        )}
        <dl className="mt-3 grid gap-x-4 gap-y-1 text-xs text-ink-600 dark:text-ink-300 sm:grid-cols-[auto_1fr]">
          <dt>{t('artifact')}</dt>
          <dd className="break-all font-mono">{r.artifact_sha256 ?? '-'}</dd>
          {r.content_sha256 && (
            <>
              <dt>{t('hash')}</dt>
              <dd className="break-all font-mono">
                {r.content_sha256}{' '}
                <span className={r.integrity_ok ? 'pill-success' : 'pill-danger'}>
                  {r.integrity_ok ? t('integrityOk') : t('integrityBad')}
                </span>
              </dd>
            </>
          )}
        </dl>
        {r.finalized_at && (
          <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">
            {t('finalized', { who: r.finalized_by ?? '-', date: formatDate(r.finalized_at) })}
          </p>
        )}
        {r.status === 'final' && r.kind === 'validation' && (
          <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">{t('readOnly')}</p>
        )}
      </Card>

      {r.kind === 'validation' && (
        <Card header={<>{t('title')}</>}>
          <label className="block text-[13px]">
            <span className="sr-only">{t('title')}</span>
            <input
              className="input w-full"
              value={title}
              maxLength={200}
              disabled={!editable}
              placeholder={t('titlePlaceholder')}
              onChange={(e) => {
                setTitle(e.target.value);
                setDirty(true);
              }}
            />
          </label>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {TEXT_KEYS.map((k) => (
              <label key={k} className={`block text-[13px] ${k === 'conclusion' ? 'md:col-span-2' : ''}`}>
                <span className="mb-1 flex items-center gap-1 font-medium">
                  {t(`sections.${k}`)}
                  <TextHelp k={k} />
                </span>
                <textarea
                  className="input min-h-[5rem] w-full"
                  value={texts[k]}
                  maxLength={options.max_text}
                  disabled={!editable}
                  placeholder={t(`placeholders.${k}`)}
                  onChange={(e) => {
                    const v = e.target.value;
                    setTexts((x) => ({ ...x, [k]: v }));
                    setDirty(true);
                  }}
                />
                {texts[k].length > options.max_text * 0.8 && (
                  <span className="text-xs text-ink-500">
                    {t('chars', { count: texts[k].length, max: options.max_text })}
                  </span>
                )}
              </label>
            ))}
          </div>
        </Card>
      )}

      {r.kind === 'validation' && (
        <SettingsCard options={options} config={config} editable={editable} change={change} />
      )}

      {r.results ? (
        <ResultsView results={r.results} />
      ) : (
        <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
          {t('notComputed')}
        </p>
      )}
    </div>
    </>
  );
}

function TextHelp({ k }: { k: TextKey }) {
  const id = TEXT_HELP[k];
  return id ? <HelpTip id={id} /> : null;
}

function emptyTexts(): Record<TextKey, string> {
  return Object.fromEntries(TEXT_KEYS.map((k) => [k, ''])) as Record<TextKey, string>;
}

function SettingsCard({
  options,
  config,
  editable,
  change,
}: {
  options: ReportOptions;
  config: ReportConfig;
  editable: boolean;
  change: <K extends keyof ReportConfig>(k: K, v: ReportConfig[K]) => void;
}) {
  const { t } = useTranslation('valreport');
  const segs = config.segment_columns ?? [];
  const max = options.max_segment_columns;
  const task = options.task ?? 'classification';
  const keys: TestKey[] = options.tests[task];
  const overrides = config.thresholds ?? {};
  const columns = useMemo(() => (options.columns ?? []).slice(0, 60), [options.columns]);

  const setLimit = (k: TestKey, side: 'green' | 'amber', raw: string) => {
    const base = overrides[k] ?? { green: options.thresholds[k]!.green, amber: options.thresholds[k]!.amber };
    const v = Number(raw);
    if (raw === '' || !Number.isFinite(v)) return;
    change('thresholds', { ...overrides, [k]: { ...base, [side]: v } });
  };

  return (
    <Card header={<>{t('settings')}</>}>
      <div className="grid gap-3 text-[13px] md:grid-cols-2">
        {task === 'classification' && (options.classes?.length ?? 0) > 0 && (
          <HelpLabel help="data.btPositive" label=<span className="mb-1 block font-medium">{t('positive')}</span> className="block">
            <select
              className="input w-full"
              disabled={!editable}
              value={config.positive_class ?? options.default_positive_class ?? ''}
              onChange={(e) => change('positive_class', e.target.value)}
            >
              {options.classes?.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </HelpLabel>
        )}
        <HelpLabel help="valreport.oot" label={<span className="mb-1 flex items-center gap-1 font-medium">
            {t('oot')} 
          </span>} className="block">
<select
            className="input w-full"
            disabled={!editable}
            value={config.oot_data_source_id ?? ''}
            onChange={(e) => change('oot_data_source_id', e.target.value || undefined)}
          >
            <option value="">{t('ootNone')}</option>
            {options.data_sources.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
</HelpLabel>
        {config.oot_data_source_id && (
          <label className="block">
            <span className="mb-1 block font-medium">{t('ootTarget')}</span>
            <input
              className="input w-full"
              disabled={!editable}
              maxLength={200}
              value={config.oot_target_column ?? ''}
              placeholder={options.target}
              onChange={(e) => change('oot_target_column', e.target.value || undefined)}
            />
          </label>
        )}
      </div>

      <fieldset className="mt-4">
        <legend className="mb-1 flex items-center gap-1 text-[13px] font-medium">
          {t('segments')} <HelpTip id="valreport.segments" />
        </legend>
        <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">{t('segmentsHint', { count: max })}</p>
        <div className="flex flex-wrap gap-x-4 gap-y-2">
          {columns.map((c) => (
            <label key={c.column} className="inline-flex items-center gap-2 text-sm">
              <Checkbox
                checked={segs.includes(c.column)}
                disabled={!editable || (!segs.includes(c.column) && segs.length >= max)}
                onChange={(on) =>
                  change(
                    'segment_columns',
                    on ? [...segs, c.column].slice(0, max) : segs.filter((x) => x !== c.column),
                  )
                }
                aria-label={c.column}
              />
              <span>{c.column}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="mt-4">
        <h4 className="mb-1 flex items-center gap-1 text-[13px] font-medium">
          {t('thresholds')} <HelpTip id="valreport.lights" />
        </h4>
        <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">{t('thresholdsHint')}</p>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[22rem] text-left text-[13px]">
            <thead className="text-xs text-ink-500 dark:text-ink-400">
              <tr>
                <th scope="col" className="py-1 pr-3 font-medium">{t('test')}</th>
                <th scope="col" className="py-1 pr-3 font-medium">{t('green')}</th>
                <th scope="col" className="py-1 font-medium">{t('amber')}</th>
              </tr>
            </thead>
            <tbody>
              {keys.map((k) => {
                const lim = overrides[k] ?? options.thresholds[k];
                if (!lim) return null;
                const op = options.thresholds[k]?.direction === 'higher' ? '>=' : '<=';
                return (
                  <tr key={k} className="border-t border-ink-100 dark:border-ink-800">
                    <td className="py-1 pr-3">{t(`tests.${k}`)}</td>
                    {(['green', 'amber'] as const).map((side) => (
                      <td key={side} className="py-1 pr-3">
                        <span className="inline-flex items-center gap-1">
                          <span className="text-xs text-ink-500">{op}</span>
                          <input
                            type="number"
                            step="any"
                            className="input w-20 py-0.5 text-[13px]"
                            aria-label={`${t(`tests.${k}`)} ${t(side)}`}
                            disabled={!editable}
                            value={lim[side]}
                            onChange={(e) => setLimit(k, side, e.target.value)}
                          />
                        </span>
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {editable && Object.keys(overrides).length > 0 && (
          <Button variant="ghost" className="mt-2" onClick={() => change('thresholds', undefined)}>
            {t('reset')}
          </Button>
        )}
      </div>
    </Card>
  );
}
