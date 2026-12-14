/**
 * "Challengers" tab of a deployment: models that run next to the champion
 * (shadow copies or an A/B split), their comparison with the champion, and
 * the one-click promotion (an approval request for non-admins).
 */

import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ArrowRight, FlaskConical, Plus, Trophy } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { challengersApi, pipelinesApi } from '@/api/endpoints';
import type {
  Challenger,
  ChallengerComparison,
  ChallengerMode,
  ChallengerStats,
  ChallengerVerdict,
} from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { modelSummary } from '@/components/deploy/modelIdentity';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { formatInteger } from '@/i18n/format';

const INPUT =
  'w-24 rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const TH = 'px-3 py-2 text-left text-[11.5px] font-medium text-ink-500';
const TD = 'px-3 py-2 align-top text-[13px] text-ink-800 dark:text-ink-100';

const pct = (v: number | null | undefined) =>
  v == null ? '-' : `${(v * 100).toFixed(v === 1 || v === 0 ? 0 : 1)}%`;
const ms = (v: number | null | undefined) => (v == null ? '-' : `${Math.round(v)} ms`);

export interface ChallengersPanelProps {
  deploymentId: string;
  workspaceId: string;
  championPipelineId: string | null;
  canWrite: boolean;
  isAdmin: boolean;
}

export function ChallengersPanel({
  deploymentId,
  workspaceId,
  championPipelineId,
  canWrite,
  isAdmin,
}: ChallengersPanelProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [promoting, setPromoting] = useState<Challenger | null>(null);
  const [removing, setRemoving] = useState<Challenger | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const list = useQuery({
    queryKey: ['challengers', deploymentId],
    queryFn: () => challengersApi.list(deploymentId),
  });
  const comparison = useQuery({
    queryKey: ['challengers', deploymentId, 'comparison'],
    queryFn: () => challengersApi.comparison(deploymentId),
    refetchInterval: 15000,
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['challengers', deploymentId] });
    void qc.invalidateQueries({ queryKey: ['deployments', deploymentId] });
  };

  const update = useMutation({
    mutationFn: (v: { id: string; mode?: ChallengerMode; split_percent?: number }) =>
      challengersApi.update(deploymentId, v.id, {
        mode: v.mode,
        split_percent: v.split_percent,
      }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: string) => challengersApi.remove(deploymentId, id),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
  });
  const promote = useMutation({
    mutationFn: (id: string) => challengersApi.promote(deploymentId, id),
    onSuccess: (r) => {
      setPromoting(null);
      setNotice(r.promoted ? t('challengers.promoted') : t('challengers.requested'));
      refresh();
    },
  });

  if (list.isError) {
    return (
      <RetryErrorCard
        title={t('challengers.loadError')}
        error={list.error}
        onRetry={() => void list.refetch()}
      />
    );
  }
  if (!list.data) return <p className="text-[13px] text-ink-500">…</p>;
  const { items, limits, champion } = list.data;
  const cap = limits.max_challengers;
  const full = cap != null && limits.challengers >= cap;

  return (
    <div className="space-y-5">
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">
        <WithHelp id="deploy.challenger">{t('challengers.intro')}</WithHelp>
      </p>
      {notice && (
        <p role="status" className="text-[13px] text-success-700 dark:text-success-500">
          {notice}{' '}
          <Link to={`/workspaces/${workspaceId}/models?tab=approvals`} className="text-accent-600 hover:underline dark:text-accent-400">
            {t('challengers.openApprovals')}
          </Link>
        </p>
      )}

      <Card
        header={
          <>
            <Trophy className="h-4 w-4 text-ink-500" aria-hidden />
            <span>{t('challengers.championTitle')}</span>
            <span className="min-w-0 truncate text-[13px] font-normal text-ink-600 dark:text-ink-300">
              {modelSummary(t, champion) || champion?.name || ''}
            </span>
            {canWrite && (
              <Button
                                className="ml-auto"
                disabled={full}
                onClick={() => setAdding(true)}
              >
                <Plus className="h-3.5 w-3.5" aria-hidden />
                {t('challengers.add')}
              </Button>
            )}
          </>
        }
      >
        <p className="text-[12px] text-ink-500">
          {cap != null
            ? t('challengers.limits', {
                count: limits.challengers,
                max: cap,
                used: limits.split_used,
                cap: limits.max_split_percent,
              })
            : t('challengers.limitsUnlimited', {
                count: limits.challengers,
                used: limits.split_used,
                cap: limits.max_split_percent,
              })}
        </p>
        {!canWrite && <p className="mt-1 text-[12px] text-ink-500">{t('challengers.viewOnly')}</p>}
      </Card>

      {items.length === 0 ? (
        <EmptyState
          icon={FlaskConical}
          title={t('challengers.title')}
          description={t('challengers.empty')}
          action={
            canWrite
              ? { label: t('challengers.add'), onClick: () => setAdding(true), icon: Plus }
              : undefined
          }
        />
      ) : (
        <ul className="space-y-2.5" aria-label={t('challengers.title')}>
          {items.map((c) => (
            <ChallengerRow
              key={c.id}
              c={c}
              canWrite={canWrite}
              busy={update.isPending}
              onMode={(mode, split_percent) => update.mutate({ id: c.id, mode, split_percent })}
              onPromote={() => {
                promote.reset();
                setPromoting(c);
              }}
              onRemove={() => {
                remove.reset();
                setRemoving(c);
              }}
            />
          ))}
        </ul>
      )}
      {update.error && (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {errorMessage(update.error)}
        </p>
      )}

      {items.length > 0 && (
        <ComparisonCard
          data={comparison.data}
          loading={comparison.isLoading}
          error={comparison.error}
        />
      )}
      <p className="text-[12px] text-ink-500">
        <WithHelp id="deploy.routingKey">{t('challengers.stickyNote')}</WithHelp>
      </p>

      {adding && (
        <AddDialog
          deploymentId={deploymentId}
          workspaceId={workspaceId}
          championPipelineId={championPipelineId}
          taken={items.map((c) => c.pipeline_id)}
          onClose={() => setAdding(false)}
          onDone={() => {
            setAdding(false);
            refresh();
          }}
        />
      )}

      <Dialog
        open={promoting !== null}
        onClose={() => setPromoting(null)}
        title={t('challengers.promoteTitle')}
                footer={
          <>
            <Button onClick={() => setPromoting(null)}>
              {t('actions.cancel', { ns: 'common' })}
            </Button>
            <Button
              variant="primary"
              disabled={promote.isPending}
              onClick={() => promoting && promote.mutate(promoting.id)}
            >
              {promote.isPending ? t('challengers.promoting') : t('challengers.promote')}
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-700 dark:text-ink-200">
          {t(isAdmin ? 'challengers.promoteBody' : 'challengers.promoteApprovalBody', {
            name: promoting ? challengerName(t, promoting) : '',
          })}
        </p>
        {promote.error && (
          <p role="alert" className="mt-2 text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(promote.error)}
          </p>
        )}
      </Dialog>

      <Dialog
        open={removing !== null}
        onClose={() => setRemoving(null)}
        title={t('challengers.removeTitle')}
                footer={
          <>
            <Button onClick={() => setRemoving(null)}>
              {t('actions.cancel', { ns: 'common' })}
            </Button>
            <Button
              variant="primary"
              disabled={remove.isPending}
              onClick={() => removing && remove.mutate(removing.id)}
            >
              {t('challengers.remove')}
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-700 dark:text-ink-200">{t('challengers.removeBody')}</p>
        {remove.error && (
          <p role="alert" className="mt-2 text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(remove.error)}
          </p>
        )}
      </Dialog>
    </div>
  );
}

function challengerName(t: ReturnType<typeof useTranslation<'deploy'>>['t'], c: Challenger) {
  return c.label || modelSummary(t, c.model) || c.model?.name || c.pipeline_id.slice(0, 8);
}

function ChallengerRow({
  c,
  canWrite,
  busy,
  onMode,
  onPromote,
  onRemove,
}: {
  c: Challenger;
  canWrite: boolean;
  busy: boolean;
  onMode: (mode: ChallengerMode, split?: number) => void;
  onPromote: () => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [share, setShare] = useState(String(c.split_percent || 10));
  const tone = c.mode === 'split' ? 'accent' : c.mode === 'shadow' ? 'neutral' : 'warn';
  return (
    <li className="rounded-xl border border-[#ececef] bg-white p-3 dark:border-ink-800 dark:bg-ink-900">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <span className="min-w-0 break-words text-[13.5px] font-medium text-ink-900 dark:text-ink-50">
          {challengerName(t, c)}
        </span>
        <StatusChip tone={tone}>
          {t(`challengers.modeLabel.${c.mode}`, { percent: c.split_percent })}
        </StatusChip>
        {c.former_champion && (
          <span className="text-[12px] text-ink-500">
            <WithHelp id="deploy.formerChampion">{t('challengers.former')}</WithHelp>
          </span>
        )}
        {c.dropped_count > 0 && (
          <span className="text-[12px] text-warn-700 dark:text-warn-500">
            {t('challengers.dropped', { count: c.dropped_count })}
          </span>
        )}
      </div>
      {canWrite && (
        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          <Select
            aria-label={t('challengers.mode')}
            className="w-40"
            value={c.mode}
            disabled={busy}
            options={[
              { value: 'shadow', label: t('challengers.modeShadow') },
              { value: 'split', label: t('challengers.modeSplit') },
              { value: 'paused', label: t('challengers.modePaused') },
            ]}
            onChange={(v) => {
              const mode = v as ChallengerMode;
              onMode(mode, mode === 'split' ? Number(share) || 10 : undefined);
            }}
          />
          {c.mode === 'split' && (
            <>
              <input
                type="number"
                min={1}
                max={100}
                aria-label={t('challengers.share')}
                className={INPUT}
                value={share}
                onChange={(e) => setShare(e.target.value)}
              />
              <Button
                                disabled={busy || Number(share) === c.split_percent}
                onClick={() => onMode('split', Number(share))}
              >
                {t('challengers.saveShare')}
              </Button>
            </>
          )}
          <Button variant="primary" onClick={onPromote}>
            <Trophy className="h-3.5 w-3.5" aria-hidden />
            {t('challengers.promote')}
          </Button>
          <Button variant="ghost" onClick={onRemove}>
            {t('challengers.remove')}
          </Button>
        </div>
      )}
    </li>
  );
}

function ComparisonCard({
  data,
  loading,
  error,
}: {
  data: ChallengerComparison | undefined;
  loading: boolean;
  error: unknown;
}) {
  const { t } = useTranslation('deploy');
  if (error)
    return (
      <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
        {errorMessage(error)}
      </p>
    );
  if (loading || !data) return <p className="text-[13px] text-ink-500">…</p>;
  const mae = data.metric === 'mae';
  const fmtMetric = (v: number | null) =>
    v == null ? '-' : mae ? v.toFixed(3) : pct(v);
  const rows: { key: string; name: string; role: string; s: Row }[] = [
    {
      key: 'champion',
      name: modelSummary(t, data.champion.model) || data.champion.model?.name || '',
      role: t('challengers.champion'),
      s: {
        requests: data.champion.requests,
        agreement: null,
        p50: data.champion.p50_latency_ms,
        p95: data.champion.p95_latency_ms,
        errors: data.champion.error_rate,
        metric: data.champion.with_actuals,
        delta: null,
        verdict: undefined,
        enough: data.champion.with_actuals.n >= data.min_actuals,
      },
    },
    ...data.challengers
      .filter((c) => !c.former_champion || c.requests > 0)
      .map((c: ChallengerStats) => ({
        key: c.id,
        name: challengerName(t, c),
        role: t('challengers.challenger'),
        s: {
          requests: c.requests,
          agreement: c.agreement_rate,
          p50: c.p50_latency_ms,
          p95: c.p95_latency_ms,
          errors: c.error_rate,
          metric: c.with_actuals,
          delta: c.delta,
          verdict: c.verdict,
          enough: c.enough_actuals,
        },
      })),
  ];
  // The server's verdict (same requests, past a 1% margin, enough outcomes);
  // older servers only send the raw difference.
  const better = (s: Row): boolean | null | undefined => {
    if (s.verdict === 'not_enough_data') return undefined;
    if (s.verdict) return s.verdict === 'no_clear_difference' ? null : s.verdict === 'better';
    const d = s.delta;
    return d == null || d === 0 ? null : (d > 0) === data.higher_is_better;
  };
  return (
    <Card
      header={
        <>
          <span>{t('challengers.comparisonTitle')}</span>
          <span className="text-[12px] font-normal text-ink-500">
            {t('challengers.days', { days: data.days })}
          </span>
        </>
      }
    >
      <div className="-mx-3.5 overflow-x-auto px-3.5">
        <table className="w-full min-w-[40rem] text-sm">
          <thead>
            <tr>
              <th className={TH}>{t('challengers.colModel')}</th>
              <th className={TH}>{t('challengers.colRequests')}</th>
              <th className={TH}>
                <WithHelp id="deploy.agreement">{t('challengers.colAgreement')}</WithHelp>
              </th>
              <th className={TH}>{t('challengers.colLatency')}</th>
              <th className={TH}>{t('challengers.colErrors')}</th>
              <th className={TH}>
                <WithHelp id="deploy.actuals">
                  {t(mae ? 'challengers.colMae' : 'challengers.colAccuracy')}
                </WithHelp>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const b = better(r.s);
              return (
                <tr key={r.key} className="border-t border-[#f1f1f3] dark:border-ink-800">
                  <td className={TD}>
                    <div className="font-medium">{r.name}</div>
                    <div className="text-[11.5px] text-ink-500">{r.role}</div>
                  </td>
                  <td className={`${TD} font-mono tabular-nums`}>{formatInteger(r.s.requests)}</td>
                  <td className={`${TD} font-mono tabular-nums`}>{pct(r.s.agreement)}</td>
                  <td className={`${TD} font-mono tabular-nums`}>
                    {ms(r.s.p50)} / {ms(r.s.p95)}
                  </td>
                  <td className={`${TD} font-mono tabular-nums`}>{pct(r.s.errors)}</td>
                  <td className={TD}>
                    {r.s.metric.n === 0 ? (
                      <span className="text-ink-500">{t('challengers.noData')}</span>
                    ) : (
                      <>
                        <span className="font-mono tabular-nums">{fmtMetric(r.s.metric.value)}</span>{' '}
                        <span className="text-[11.5px] text-ink-500">
                          {t('challengers.actualsCount', { n: r.s.metric.n })}
                        </span>
                        {r.key !== 'champion' && r.s.delta != null && b !== undefined && (
                          <div
                            className={`text-[11.5px] ${
                              b == null
                                ? 'text-ink-500'
                                : b
                                  ? 'text-success-700 dark:text-success-500'
                                  : 'text-danger-700 dark:text-danger-500'
                            }`}
                          >
                            {b == null
                              ? t('challengers.sameQuality')
                              : b
                                ? t('challengers.better')
                                : t('challengers.worse')}
                          </div>
                        )}
                        {!r.s.enough && (
                          <div className="text-[11.5px] text-ink-500">
                            {t('challengers.fewActuals', { min: data.min_actuals })}
                          </div>
                        )}
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-2 flex items-start gap-1.5 text-[12px] text-ink-500">
        <ArrowRight className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
        <span>{t('challengers.actualsHint')}</span>
      </p>
    </Card>
  );
}

type Row = {
  requests: number;
  agreement: number | null;
  p50: number | null;
  p95: number | null;
  errors: number | null;
  metric: { n: number; value: number | null };
  delta: number | null;
  verdict: ChallengerVerdict | undefined;
  enough: boolean;
};

function AddDialog({
  deploymentId,
  workspaceId,
  championPipelineId,
  taken,
  onClose,
  onDone,
}: {
  deploymentId: string;
  workspaceId: string;
  championPipelineId: string | null;
  taken: string[];
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [pipelineId, setPipelineId] = useState('');
  const [mode, setMode] = useState<'shadow' | 'split'>('shadow');
  const [share, setShare] = useState('10');
  const [label, setLabel] = useState('');
  const pipelines = useQuery({
    queryKey: ['pipelines', workspaceId],
    queryFn: () => pipelinesApi.list(workspaceId),
  });
  const options = (pipelines.data ?? [])
    .filter((p) => p.id !== championPipelineId && !taken.includes(p.id))
    .map((p) => ({ value: p.id, label: `${p.name} v${p.version}` }));
  const add = useMutation({
    mutationFn: () =>
      challengersApi.add(deploymentId, {
        pipeline_id: pipelineId,
        mode,
        split_percent: mode === 'split' ? Number(share) : undefined,
        label: label.trim() || undefined,
      }),
    onSuccess: onDone,
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('challengers.addTitle')}
            footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button
            variant="primary"
            disabled={!pipelineId || add.isPending}
            onClick={() => add.mutate()}
          >
            {add.isPending ? t('challengers.adding') : t('challengers.add')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="space-y-1">
          <div className="flex items-center gap-1">
            <label htmlFor="ch-model" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
            {t('challengers.model')}
          </label>
            <HelpTip id="deploy.challenger" />
          </div>
          {options.length === 0 && !pipelines.isLoading ? (
            <p className="text-[13px] text-ink-500">{t('challengers.noModels')}</p>
          ) : (
            <Select
              id="ch-model"
              value={pipelineId}
              onChange={setPipelineId}
              options={[{ value: '', label: t('challengers.modelPlaceholder') }, ...options]}
            />
          )}
        </div>
        <div className="space-y-1">
          <span className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
            <WithHelp id={mode === 'split' ? 'deploy.splitMode' : 'deploy.shadowMode'}>
              {t('challengers.mode')}
            </WithHelp>
          </span>
          <SegmentedControl
            aria-label={t('challengers.mode')}
            value={mode}
            onChange={setMode}
            options={[
              { value: 'shadow', label: t('challengers.modeShadow') },
              { value: 'split', label: t('challengers.modeSplit') },
            ]}
          />
          <p className="text-[12px] text-ink-500">
            {t(mode === 'split' ? 'challengers.modeSplitHint' : 'challengers.modeShadowHint')}
          </p>
        </div>
        {mode === 'split' && (
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="ch-share" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
              {t('challengers.share')}
            </label>
              <HelpTip id="deploy.splitMode" />
            </div>
            <input
              id="ch-share"
              type="number"
              min={1}
              max={100}
              className={INPUT}
              value={share}
              onChange={(e) => setShare(e.target.value)}
            />
          </div>
        )}
        <div className="space-y-1">
          <div className="flex items-center gap-1">
            <label htmlFor="ch-label" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
            {t('challengers.label')}
          </label>
            <HelpTip id="deploy.chLabel" />
          </div>
          <input
            id="ch-label"
            maxLength={80}
            placeholder={t('challengers.labelPlaceholder')}
            className="w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
        </div>
        {add.error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(add.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}
