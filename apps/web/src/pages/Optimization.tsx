/**
 * Project > Optimization: the hyperparameter studies of a project and the form that starts one.
 * A study tunes one trained model (opened from the model page with `?run=&trial=`) or hands
 * candidates to the user's own code (no model).
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Plus } from 'lucide-react';
import { hpoApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { HpoConstraint, HpoDefaults, HpoOptions, HpoParam, HpoSpec, HpoStudy } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { HpoRunOptions } from '@/components/HpoRunOptions';
import { HpoSpaceEditor } from '@/components/HpoSpaceEditor';
import { cleanSpace, validateSpace } from '@/components/hpoSpace';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime, formatNumber } from '@/i18n/format';

const FIELD =
  'w-full rounded-md border border-ink-200 bg-white px-2 py-1.5 text-sm dark:border-ink-700 dark:bg-ink-900';

// eslint-disable-next-line react-refresh/only-export-components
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
          wsId={wsId}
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
  wsId,
  onCreated,
}: {
  options: HpoOptions;
  defaults: HpoDefaults | null;
  create: (body: { name?: string; spec: Partial<HpoSpec>; agent_id?: string; train_best?: boolean }) => Promise<HpoStudy>;
  wsId: string;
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
  const [agentId, setAgentId] = useState('');
  const [trainBest, setTrainBest] = useState(false);
  const [sampler, setSampler] = useState(defaults?.sampler ?? 'tpe');
  const [pruner, setPruner] = useState('none');
  const [maxTrials, setMaxTrials] = useState(defaults?.max_trials ?? options.defaults.max_trials);
  const [parallelism, setParallelism] = useState(options.defaults.parallelism);
  const [timeoutMin, setTimeoutMin] = useState<number | ''>('');
  const [folds, setFolds] = useState(defaults?.folds ?? options.limits.folds.default);
  const [limitMetric, setLimitMetric] = useState('');
  const [limitValue, setLimitValue] = useState(0);
  const spaceErrors = validateSpace(space);
  const save = useMutation({
    mutationFn: () => {
      const constraints: HpoConstraint[] = limitMetric ? [{ metric: limitMetric, op: '<=', value: limitValue }] : [];
      return create({
        ...(agentId ? { agent_id: agentId } : {}),
        ...(defaults && trainBest ? { train_best: true } : {}),
        name: name || undefined,
        spec: {
          space: cleanSpace(space),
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
<HelpLabel help="analysis.optName" label={t('dialog.name')} className="block text-sm">
        <input className={FIELD} value={name} onChange={(e) => setName(e.target.value)} />
      </HelpLabel>
      <div className="grid grid-cols-2 gap-3 text-sm">
<HelpLabel help="analysis.optMetric" label={t('dialog.metric')} className="">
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
        </HelpLabel>
<HelpLabel help="analysis.optDirection" label={t('dialog.direction')} className="">
          <select
            className={FIELD}
            value={direction}
            onChange={(e) => setDirection(e.target.value as 'maximize' | 'minimize')}
          >
            <option value="maximize">{t('dialog.maximize')}</option>
            <option value="minimize">{t('dialog.minimize')}</option>
          </select>
        </HelpLabel>
<HelpLabel help="runs.hpoSampler" label={t('dialog.sampler')} className="">
          <select className={FIELD} value={sampler} onChange={(e) => setSampler(e.target.value)}>
            {options.samplers.map((s) => (
              <option key={s.name} value={s.name} disabled={!s.available}>
                {s.name}
                {s.available ? '' : ` (${t('dialog.samplerOff')})`}
              </option>
            ))}
          </select>
        </HelpLabel>
<HelpLabel help="runs.hpoPruner" label={t('dialog.pruner')} className="">
          <select className={FIELD} value={pruner} onChange={(e) => setPruner(e.target.value)}>
            <option value="none">{t('dialog.pruner_none')}</option>
            {options.pruners.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </HelpLabel>
<HelpLabel help="analysis.optMaxTrials" label={t('dialog.maxTrials')} className="">
          <input
            type="number"
            min={1}
            max={options.limits.max_trials}
            className={FIELD}
            value={maxTrials}
            onChange={(e) => setMaxTrials(Number(e.target.value))}
          />
        </HelpLabel>
<HelpLabel help="analysis.optParallelism" label={t('dialog.parallelism')} className="">
          <input
            type="number"
            min={1}
            max={options.limits.parallelism}
            className={FIELD}
            value={parallelism}
            onChange={(e) => setParallelism(Number(e.target.value))}
          />
        </HelpLabel>
<HelpLabel help="analysis.optTimeout" label={t('dialog.timeout')} className="">
          <input
            type="number"
            min={1}
            className={FIELD}
            value={timeoutMin}
            onChange={(e) => setTimeoutMin(e.target.value ? Number(e.target.value) : '')}
          />
        </HelpLabel>
        {defaults ? (
<HelpLabel help="terms.cross_validation" label={t('dialog.folds')} className="">
            <input
              type="number"
              min={options.limits.folds.min}
              max={options.limits.folds.max}
              className={FIELD}
              value={folds}
              onChange={(e) => setFolds(Number(e.target.value))}
            />
          </HelpLabel>
        ) : null}
<HelpLabel help="runs.hpoConstraint" label={t('dialog.constraint')} className="">
          <select className={FIELD} value={limitMetric} onChange={(e) => setLimitMetric(e.target.value)}>
            <option value="">{t('dialog.constraintNone')}</option>
            {options.measured_metrics.map((m) => (
              <option key={m} value={m}>
                {m} &le;
              </option>
            ))}
          </select>
        </HelpLabel>
        {limitMetric ? (
<HelpLabel help="analysis.optConstraintValue" label={t('dialog.constraintValue')} className="">
            <input
              type="number"
              className={FIELD}
              value={limitValue}
              onChange={(e) => setLimitValue(Number(e.target.value))}
            />
          </HelpLabel>
        ) : null}
      </div>
      <HpoSpaceEditor space={space} onChange={setSpace} />
      {defaults ? (
        <HpoRunOptions wsId={wsId} agentId={agentId} onAgent={setAgentId} trainBest={trainBest} onTrainBest={setTrainBest} />
      ) : null}
      {save.isError ? (
        <p role="alert" className="text-sm text-red-600">
          {errorMessage(save.error)}
        </p>
      ) : null}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" disabled={save.isPending || space.length === 0 || spaceErrors.length > 0}>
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
