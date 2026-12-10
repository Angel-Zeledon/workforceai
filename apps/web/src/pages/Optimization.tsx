/**
 * Project > Optimization: the hyperparameter studies of a project and the form that starts one.
 * A study tunes one trained model (opened from the model page with `?run=&trial=`) or hands
 * candidates to the user's own code (no model).
 */
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Plus, Trash2 } from 'lucide-react';
import { hpoApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { HpoConstraint, HpoDefaults, HpoOptions, HpoParam, HpoSpec, HpoStudy } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime, formatNumber } from '@/i18n/format';

const FIELD =
  'w-full rounded-md border border-ink-200 bg-white px-2 py-1.5 text-sm dark:border-ink-700 dark:bg-ink-900';

export function studyPath(wsId: string, projectId: string, studyId: string): string {
  return `/workspaces/${wsId}/projects/${projectId}/optimization/${studyId}`;
}

export function StatusPill({ status }: { status: HpoStudy['status'] }) {
  const { t } = useTranslation('hpo');
  const tone =
    status === 'completed'
      ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300'
      : status === 'failed'
        ? 'bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300'
        : 'bg-ink-100 text-ink-700 dark:bg-ink-800 dark:text-ink-200';
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${tone}`}>{t(`status.${status}`)}</span>;
}

/** One searchable setting: type, range or choices, log scale and an optional "only when" condition. */
function ParamRow({
  param,
  others,
  onChange,
  onRemove,
}: {
  param: HpoParam;
  others: string[];
  onChange: (p: HpoParam) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation('hpo');
  const numeric = param.type === 'float' || param.type === 'int';
  const choices = (param.choices ?? []).join(', ');
  return (
    <li className="grid grid-cols-12 items-end gap-2 rounded-md border border-ink-100 p-2 dark:border-ink-800">
      <label className="col-span-3 text-xs">
        {t('dialog.paramName')}
        <input className={FIELD} value={param.name} onChange={(e) => onChange({ ...param, name: e.target.value })} />
      </label>
      <label className="col-span-2 text-xs">
        {t('dialog.paramType')}
        <select
          className={FIELD}
          value={param.type}
          onChange={(e) => onChange({ ...param, type: e.target.value as HpoParam['type'] })}
        >
          {(['float', 'int', 'categorical', 'bool'] as const).map((k) => (
            <option key={k} value={k}>
              {t(`dialog.types.${k}`)}
            </option>
          ))}
        </select>
      </label>
      {numeric ? (
        <>
          <label className="col-span-2 text-xs">
            {t('dialog.low')}
            <input
              type="number"
              className={FIELD}
              value={param.low ?? ''}
              onChange={(e) => onChange({ ...param, low: Number(e.target.value) })}
            />
          </label>
          <label className="col-span-2 text-xs">
            {t('dialog.high')}
            <input
              type="number"
              className={FIELD}
              value={param.high ?? ''}
              onChange={(e) => onChange({ ...param, high: Number(e.target.value) })}
            />
          </label>
          <label className="col-span-2 flex items-center gap-1.5 pb-1.5 text-xs">
            <input
              type="checkbox"
              checked={!!param.log}
              onChange={(e) => onChange({ ...param, log: e.target.checked })}
            />
            {t('dialog.log')}
          </label>
        </>
      ) : param.type === 'categorical' ? (
        <label className="col-span-6 text-xs">
          {t('dialog.choices')}
          <input
            className={FIELD}
            defaultValue={choices}
            onBlur={(e) =>
              onChange({
                ...param,
                choices: e.target.value
                  .split(',')
                  .map((c) => c.trim())
                  .filter(Boolean)
                  .map((c) => (!Number.isNaN(Number(c)) ? Number(c) : c)),
              })
            }
          />
        </label>
      ) : (
        <span className="col-span-6" />
      )}
      <div className="col-span-1 flex justify-end pb-1">
        <button
          type="button"
          aria-label={t('dialog.removeParam')}
          className="rounded p-1 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
          onClick={onRemove}
        >
          <Trash2 className="h-4 w-4" />
        </button>
      </div>
      {others.length > 0 ? (
        <div className="col-span-12 flex flex-wrap items-center gap-2 text-xs text-ink-600 dark:text-ink-300">
          <span>{t('dialog.when')}</span>
          <select
            className="rounded-md border border-ink-200 bg-white px-1.5 py-1 dark:border-ink-700 dark:bg-ink-900"
            value={param.when?.param ?? ''}
            aria-label={t('dialog.when')}
            onChange={(e) =>
              onChange({ ...param, when: e.target.value ? { param: e.target.value, in: param.when?.in ?? [] } : null })
            }
          >
            <option value="">{t('dialog.none')}</option>
            {others.map((o) => (
              <option key={o} value={o}>
                {o}
              </option>
            ))}
          </select>
          {param.when ? (
            <>
              <span>{t('dialog.whenIn')}</span>
              <input
                className="w-40 rounded-md border border-ink-200 bg-white px-1.5 py-1 dark:border-ink-700 dark:bg-ink-900"
                defaultValue={param.when.in.join(', ')}
                onBlur={(e) =>
                  onChange({
                    ...param,
                    when: {
                      param: param.when!.param,
                      in: e.target.value
                        .split(',')
                        .map((c) => c.trim())
                        .filter(Boolean),
                    },
                  })
                }
              />
            </>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

export function NewStudyDialog({
  open,
  onClose,
  wsId,
  projectId,
  runId,
  trialId,
}: {
  open: boolean;
  onClose: () => void;
  wsId: string;
  projectId: string;
  runId: string | null;
  trialId: string | null;
}) {
  const { t } = useTranslation('hpo');
  const nav = useNavigate();
  const qc = useQueryClient();
  const model = !!runId && !!trialId;
  const defaults = useQuery({
    queryKey: ['hpo', 'defaults', runId, trialId],
    queryFn: () => hpoApi.defaults(runId!, trialId!),
    enabled: open && model,
  });
  const task = (defaults.data?.task === 'regression' ? 'regression' : 'classification') as
    | 'classification'
    | 'regression';
  const options = useQuery({
    queryKey: ['hpo', 'options', wsId, task],
    queryFn: () => hpoApi.options(wsId, task),
    enabled: open,
  });
  return (
    <Dialog open={open} onClose={onClose} title={t('dialog.title')} size="lg">
      {model && defaults.isPending ? <p className="text-sm">{t('dialog.loading')}</p> : null}
      {model && defaults.data && !defaults.data.supported ? <p className="text-sm">{t('dialog.unsupported')}</p> : null}
      {options.data && (!model || defaults.data?.supported) ? (
        <StudyForm
          key={`${runId}/${trialId}`}
          options={options.data}
          defaults={model ? (defaults.data ?? null) : null}
          onCreated={(s) => {
            void qc.invalidateQueries({ queryKey: ['hpo', 'studies', projectId] });
            onClose();
            nav(studyPath(wsId, projectId, s.id));
          }}
          create={(body) =>
            hpoApi.create(projectId, { ...body, source_trial_id: model ? (trialId ?? undefined) : undefined })
          }
        />
      ) : null}
    </Dialog>
  );
}

function StudyForm({
  options,
  defaults,
  create,
  onCreated,
}: {
  options: HpoOptions;
  defaults: HpoDefaults | null;
  create: (body: { name?: string; spec: Partial<HpoSpec> }) => Promise<HpoStudy>;
  onCreated: (s: HpoStudy) => void;
}) {
  const { t } = useTranslation('hpo');
  const [name, setName] = useState('');
  const [space, setSpace] = useState<HpoParam[]>(
    defaults?.space ?? [{ name: 'x', type: 'float', low: 0, high: 1, log: false }],
  );
  const firstMetric = defaults?.objectives[0]?.metric ?? options.metrics[0]?.metric ?? 'score';
  const [metric, setMetric] = useState(firstMetric);
  const metricInfo = options.metrics.find((m) => m.metric === metric);
  const [direction, setDirection] = useState<'maximize' | 'minimize'>(
    defaults?.objectives[0]?.direction ?? metricInfo?.direction ?? 'maximize',
  );
  const [sampler, setSampler] = useState(defaults?.sampler ?? 'tpe');
  const [pruner, setPruner] = useState('none');
  const [maxTrials, setMaxTrials] = useState(defaults?.max_trials ?? options.defaults.max_trials);
  const [parallelism, setParallelism] = useState(options.defaults.parallelism);
  const [timeoutMin, setTimeoutMin] = useState<number | ''>('');
  const [folds, setFolds] = useState(defaults?.folds ?? options.limits.folds.default);
  const [limitMetric, setLimitMetric] = useState('');
  const [limitValue, setLimitValue] = useState(0);
  const names = useMemo(() => space.map((p) => p.name), [space]);
  const save = useMutation({
    mutationFn: () => {
      const constraints: HpoConstraint[] = limitMetric ? [{ metric: limitMetric, op: '<=', value: limitValue }] : [];
      return create({
        name: name || undefined,
        spec: {
          space,
          objectives: [{ metric, direction }],
          constraints,
          sampler: { name: sampler },
          pruner: pruner === 'none' ? null : { name: pruner },
          budget: {
            max_trials: maxTrials,
            parallelism,
            ...(timeoutMin ? { timeout_s: Number(timeoutMin) * 60 } : {}),
          },
          ...(defaults ? { cv: { folds } } : {}),
        },
      });
    },
    onSuccess: onCreated,
  });
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      {!defaults ? <p className="text-sm text-ink-600 dark:text-ink-300">{t('dialog.external')}</p> : null}
      <label className="block text-sm">
        {t('dialog.name')}
        <input className={FIELD} value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <div className="grid grid-cols-2 gap-3 text-sm">
        <label>
          {t('dialog.metric')}
          {defaults ? (
            <select
              className={FIELD}
              value={metric}
              onChange={(e) => {
                setMetric(e.target.value);
                const m = options.metrics.find((x) => x.metric === e.target.value);
                if (m) setDirection(m.direction);
              }}
            >
              {options.metrics.map((m) => (
                <option key={m.metric} value={m.metric}>
                  {m.metric}
                </option>
              ))}
            </select>
          ) : (
            <input className={FIELD} value={metric} onChange={(e) => setMetric(e.target.value)} />
          )}
        </label>
        <label>
          {t('dialog.direction')}
          <select
            className={FIELD}
            value={direction}
            onChange={(e) => setDirection(e.target.value as 'maximize' | 'minimize')}
          >
            <option value="maximize">{t('dialog.maximize')}</option>
            <option value="minimize">{t('dialog.minimize')}</option>
          </select>
        </label>
        <label>
          <span className="inline-flex items-center gap-1">
            {t('dialog.sampler')} <HelpTip id="runs.hpoSampler" />
          </span>
          <select className={FIELD} value={sampler} onChange={(e) => setSampler(e.target.value)}>
            {options.samplers.map((s) => (
              <option key={s.name} value={s.name} disabled={!s.available}>
                {s.name}
                {s.available ? '' : ` (${t('dialog.samplerOff')})`}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="inline-flex items-center gap-1">
            {t('dialog.pruner')} <HelpTip id="runs.hpoPruner" />
          </span>
          <select className={FIELD} value={pruner} onChange={(e) => setPruner(e.target.value)}>
            <option value="none">{t('dialog.pruner_none')}</option>
            {options.pruners.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t('dialog.maxTrials')}
          <input
            type="number"
            min={1}
            max={options.limits.max_trials}
            className={FIELD}
            value={maxTrials}
            onChange={(e) => setMaxTrials(Number(e.target.value))}
          />
        </label>
        <label>
          {t('dialog.parallelism')}
          <input
            type="number"
            min={1}
            max={options.limits.parallelism}
            className={FIELD}
            value={parallelism}
            onChange={(e) => setParallelism(Number(e.target.value))}
          />
        </label>
        <label>
          {t('dialog.timeout')}
          <input
            type="number"
            min={1}
            className={FIELD}
            value={timeoutMin}
            onChange={(e) => setTimeoutMin(e.target.value ? Number(e.target.value) : '')}
          />
        </label>
        {defaults ? (
          <label>
            {t('dialog.folds')}
            <input
              type="number"
              min={options.limits.folds.min}
              max={options.limits.folds.max}
              className={FIELD}
              value={folds}
              onChange={(e) => setFolds(Number(e.target.value))}
            />
          </label>
        ) : null}
        <label>
          <span className="inline-flex items-center gap-1">
            {t('dialog.constraint')} <HelpTip id="runs.hpoConstraint" />
          </span>
          <select className={FIELD} value={limitMetric} onChange={(e) => setLimitMetric(e.target.value)}>
            <option value="">{t('dialog.constraintNone')}</option>
            {options.measured_metrics.map((m) => (
              <option key={m} value={m}>
                {m} &le;
              </option>
            ))}
          </select>
        </label>
        {limitMetric ? (
          <label>
            {t('dialog.constraintValue')}
            <input
              type="number"
              className={FIELD}
              value={limitValue}
              onChange={(e) => setLimitValue(Number(e.target.value))}
            />
          </label>
        ) : null}
      </div>
      <fieldset className="space-y-2">
        <legend className="mb-1 text-sm font-medium">{t('dialog.space')}</legend>
        <ul className="space-y-2">
          {space.map((p, i) => (
            <ParamRow
              key={i}
              param={p}
              others={names.filter((_, j) => j < i)}
              onChange={(next) => setSpace(space.map((q, j) => (j === i ? next : q)))}
              onRemove={() => setSpace(space.filter((_, j) => j !== i))}
            />
          ))}
        </ul>
        <Button
          icon={Plus}
          onClick={() => setSpace([...space, { name: `p${space.length + 1}`, type: 'float', low: 0, high: 1 }])}
        >
          {t('dialog.addParam')}
        </Button>
      </fieldset>
      {save.isError ? (
        <p role="alert" className="text-sm text-red-600">
          {errorMessage(save.error)}
        </p>
      ) : null}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" disabled={save.isPending || space.length === 0}>
          {t('dialog.create')}
        </Button>
      </div>
    </form>
  );
}

export function Optimization() {
  const { t } = useTranslation('hpo');
  const { wsId = '', projectId = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const access = useWorkspaceAccess(wsId);
  const runId = params.get('run');
  const trialId = params.get('trial');
  const [open, setOpen] = useState(!!(runId && trialId));
  const studies = useQuery({
    queryKey: ['hpo', 'studies', projectId],
    queryFn: () => hpoApi.list(projectId),
    refetchInterval: (q) => (q.state.data?.some((s) => ['queued', 'running'].includes(s.status)) ? 4000 : false),
  });
  const close = () => {
    setOpen(false);
    if (runId || trialId) setParams({}, { replace: true });
  };
  return (
    <div className="space-y-4">
      <SectionHeader
        title={t('title')}
        description={t('subtitle')}
        action={
          access.canWrite ? (
            <Button variant="primary" icon={Plus} onClick={() => setOpen(true)}>
              {t('newStudy')}
            </Button>
          ) : undefined
        }
      />
      <Card>
        {studies.data && studies.data.length === 0 ? <p className="text-sm">{t('empty')}</p> : null}
        {studies.data && studies.data.length > 0 ? (
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-ink-500">
              <tr>
                <th>{t('columns.name')}</th>
                <th>{t('columns.status')}</th>
                <th>{t('columns.trials')}</th>
                <th>{t('columns.best')}</th>
                <th>{t('columns.created')}</th>
              </tr>
            </thead>
            <tbody>
              {studies.data.map((s) => (
                <tr key={s.id} className="border-t border-ink-100 dark:border-ink-800">
                  <td className="py-1.5">
                    <Link className="font-medium text-brand-600 hover:underline" to={studyPath(wsId, projectId, s.id)}>
                      {s.name}
                    </Link>
                    <span className="ml-2 text-xs text-ink-500">{t(`kind.${s.kind}`)}</span>
                  </td>
                  <td>
                    <StatusPill status={s.status} />
                  </td>
                  <td>{formatNumber(s.counts.total)}</td>
                  <td>{s.best ? formatNumber(s.best.value, { maximumFractionDigits: 4 }) : '-'}</td>
                  <td>{formatDateTime(s.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </Card>
      <NewStudyDialog open={open} onClose={close} wsId={wsId} projectId={projectId} runId={runId} trialId={trialId} />
    </div>
  );
}
