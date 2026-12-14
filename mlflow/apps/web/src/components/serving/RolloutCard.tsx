/**
 * Gradual rollout of a challenger: canary steps (a growing share of the
 * traffic) or blue/green (all at once), each watched by a guard that rolls
 * back on its own when errors or latency go past the limits.
 */
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { GitBranch, Pause, Play, SkipForward, Undo2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { challengersApi, servingApi } from '@/api/endpoints';
import type { Rollout, RolloutAction, RolloutGuard, RolloutStartBody, RolloutStrategy } from '@/api/types';
import { modelSummary } from '@/components/deploy/modelIdentity';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { formatDateTime, formatInteger } from '@/i18n/format';
import {
  ACTIVE_ROLLOUT_STATES,
  HINT,
  INPUT,
  LABEL,
  NUM_INPUT,
  fmtMs,
  fmtPct,
  numOrNull,
  parseSteps,
  rolloutTone,
} from './servingUi';

export interface RolloutCardProps {
  deploymentId: string;
  rollout: Rollout | null;
  canWrite: boolean;
  isAdmin: boolean;
  onChanged: () => void;
}

export function RolloutCard({ deploymentId, rollout, canWrite, isAdmin, onChanged }: RolloutCardProps) {
  const { t } = useTranslation('deploy');
  const active = rollout != null && ACTIVE_ROLLOUT_STATES.has(rollout.state);
  const action = useMutation({
    mutationFn: (v: { id: string; action: RolloutAction }) => servingApi.rolloutAction(v.id, v.action),
    onSuccess: onChanged,
  });

  return (
    <Card
      header={
        <>
          <GitBranch className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="deploy.rollout">{t('serving.rollout.title')}</WithHelp>
          {rollout && (
            <span className="ml-auto">
              <StatusChip tone={rolloutTone[rollout.state]}>
                {t(`serving.rolloutState.${rollout.state}`)}
              </StatusChip>
            </span>
          )}
        </>
      }
    >
      {active && rollout ? (
        <ActiveRollout
          rollout={rollout}
          canWrite={canWrite}
          isAdmin={isAdmin}
          busy={action.isPending}
          onAction={(a) => action.mutate({ id: rollout.id, action: a })}
        />
      ) : (
        <div className="space-y-4">
          {rollout && <LastRollout rollout={rollout} />}
          {canWrite && isAdmin ? (
            <StartForm deploymentId={deploymentId} onStarted={onChanged} />
          ) : (
            <p className={HINT}>{t(canWrite ? 'serving.rollout.adminOnly' : 'serving.viewOnly')}</p>
          )}
        </div>
      )}
      {action.error && (
        <p role="alert" className="mt-2 text-[13px] text-danger-700 dark:text-danger-500">
          {errorMessage(action.error)}
        </p>
      )}
    </Card>
  );
}

function ActiveRollout({
  rollout: r,
  canWrite,
  isAdmin,
  busy,
  onAction,
}: {
  rollout: Rollout;
  canWrite: boolean;
  isAdmin: boolean;
  busy: boolean;
  onAction: (a: RolloutAction) => void;
}) {
  const { t } = useTranslation('deploy');
  const pct = Math.max(0, Math.min(100, r.current_percent));
  return (
    <div className="space-y-3">
      <p className="text-[13px] text-ink-700 dark:text-ink-200">
        {t(`serving.rollout.strategyLabel.${r.strategy}`)}
        {' · '}
        {r.strategy === 'canary' && r.steps.length > 0
          ? t('serving.rollout.stepOf', { step: Math.min(r.step_index + 1, r.steps.length), total: r.steps.length })
          : t('serving.rollout.allAtOnce')}
      </p>
      <div>
        <div className="mb-1 flex justify-between text-[12px] text-ink-500">
          <span>{t('serving.rollout.challengerShare')}</span>
          <span className="font-mono tabular-nums">{pct}%</span>
        </div>
        <div
          role="progressbar"
          aria-label={t('serving.rollout.challengerShare')}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          className="h-2 w-full overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
        >
          <div className="h-full rounded-full bg-accent-600" style={{ width: `${pct}%` }} />
        </div>
      </div>
      <GuardLine guard={r.guard} />
      {r.last_check && (
        <p className={HINT}>
          {t('serving.rollout.lastCheck', {
            requests: formatInteger(r.last_check.requests),
            errors: fmtPct(r.last_check.error_rate),
            p95: fmtMs(r.last_check.p95_ms),
            date: formatDateTime(r.last_check.at),
          })}
        </p>
      )}
      {r.step_started_at && (
        <p className={HINT}>
          {t('serving.rollout.stepSince', {
            date: formatDateTime(r.step_started_at),
            minutes: Math.max(1, Math.round(r.step_seconds / 60)),
          })}
        </p>
      )}
      {canWrite && (
        <div className="flex flex-wrap gap-2">
          {r.state === 'paused' ? (
            <Button icon={Play} disabled={busy} onClick={() => onAction('resume')}>
              {t('serving.rollout.resume')}
            </Button>
          ) : (
            <Button icon={Pause} disabled={busy} onClick={() => onAction('pause')}>
              {t('serving.rollout.pause')}
            </Button>
          )}
          {isAdmin && (
            <Button icon={SkipForward} disabled={busy} onClick={() => onAction('advance')}>
              {t('serving.rollout.advance')}
            </Button>
          )}
          <Button icon={Undo2} variant="ghost" disabled={busy} onClick={() => onAction('rollback')}>
            {t('serving.rollout.rollback')}
          </Button>
        </div>
      )}
      <History rollout={r} />
    </div>
  );
}

function GuardLine({ guard }: { guard: RolloutGuard }) {
  const { t } = useTranslation('deploy');
  return (
    <p className={HINT}>
      <WithHelp id="deploy.rolloutGuard">
        {t('serving.rollout.guardLine', {
          errors: guard.max_error_rate == null ? '-' : fmtPct(guard.max_error_rate),
          p95: guard.max_p95_ms == null ? '-' : fmtMs(guard.max_p95_ms),
          min: formatInteger(guard.min_requests),
        })}
      </WithHelp>
    </p>
  );
}

function LastRollout({ rollout: r }: { rollout: Rollout }) {
  const { t } = useTranslation('deploy');
  return (
    <div className="space-y-2 rounded-lg border border-[#ececef] px-3 py-2.5 dark:border-ink-800">
      <p className="text-[13px] text-ink-700 dark:text-ink-200">
        {t('serving.rollout.last', {
          strategy: t(`serving.rollout.strategyLabel.${r.strategy}`),
          date: formatDateTime(r.finished_at ?? r.created_at),
        })}
      </p>
      {r.reason && (
        <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{t(`serving.rolloutReason.${r.reason}`)}</p>
      )}
      <History rollout={r} />
    </div>
  );
}

function History({ rollout }: { rollout: Rollout }) {
  const { t } = useTranslation('deploy');
  if (rollout.history.length === 0) return null;
  return (
    <ol className="space-y-1 border-l border-ink-200 pl-3 dark:border-ink-700" aria-label={t('serving.rollout.history')}>
      {rollout.history.map((h, i) => (
        <li key={`${h.at}-${i}`} className="text-[12px] text-ink-600 dark:text-ink-300">
          <span className="font-mono tabular-nums text-ink-500">{formatDateTime(h.at)}</span>{' '}
          {t(`serving.rolloutEvent.${h.event}`)}
          {h.percent != null ? ` (${h.percent}%)` : ''}
          {h.detail ? ` · ${h.detail}` : ''}
        </li>
      ))}
    </ol>
  );
}

function StartForm({ deploymentId, onStarted }: { deploymentId: string; onStarted: () => void }) {
  const { t } = useTranslation('deploy');
  const [challengerId, setChallengerId] = useState('');
  const [strategy, setStrategy] = useState<RolloutStrategy>('canary');
  const [steps, setSteps] = useState('10, 25, 50');
  const [minutes, setMinutes] = useState('10');
  const [maxErr, setMaxErr] = useState('');
  const [maxP95, setMaxP95] = useState('');
  const [minReq, setMinReq] = useState('');
  const challengers = useQuery({
    queryKey: ['challengers', deploymentId],
    queryFn: () => challengersApi.list(deploymentId),
  });
  const options = (challengers.data?.items ?? [])
    .filter((c) => !c.former_champion)
    .map((c) => ({
      value: c.id,
      label: c.label || modelSummary(t, c.model) || c.model?.name || c.pipeline_id.slice(0, 8),
    }));
  const parsedSteps = parseSteps(steps);
  const min = numOrNull(minutes);
  const stepsOk =
    strategy === 'blue_green' ||
    (parsedSteps != null &&
      parsedSteps.every((s, i) => s >= 1 && s <= 99 && (i === 0 || s > parsedSteps[i - 1]!)));
  const valid = !!challengerId && stepsOk && min != null && min >= 1;

  const start = useMutation({
    mutationFn: () => {
      const guard: Partial<RolloutGuard> = {};
      const e = numOrNull(maxErr);
      const p = numOrNull(maxP95);
      const m = numOrNull(minReq);
      if (e != null) guard.max_error_rate = e / 100;
      if (p != null) guard.max_p95_ms = p;
      if (m != null) guard.min_requests = Math.round(m);
      const body: RolloutStartBody = {
        challenger_id: challengerId,
        strategy,
        step_seconds: Math.round((min as number) * 60),
      };
      if (strategy === 'canary' && parsedSteps) body.steps = parsedSteps;
      if (Object.keys(guard).length > 0) body.guard = guard;
      return servingApi.startRollout(deploymentId, body);
    },
    onSuccess: onStarted,
  });

  return (
    <div className="space-y-3">
      <p className={HINT}>{t('serving.rollout.intro')}</p>
      <div className="space-y-1">
        <div className="flex items-center gap-1">
          <label htmlFor="ro-challenger" className={LABEL}>
          {t('serving.rollout.challenger')}
        </label>
          <HelpTip id="deploy.challenger" />
        </div>
        {options.length === 0 && !challengers.isLoading ? (
          <p className={HINT}>{t('serving.rollout.noChallengers')}</p>
        ) : (
          <Select
            id="ro-challenger"
            className="max-w-sm"
            value={challengerId}
            onChange={setChallengerId}
            options={[{ value: '', label: t('serving.rollout.challengerPlaceholder') }, ...options]}
          />
        )}
      </div>
      <div className="space-y-1">
        <span className={LABEL}>
          <WithHelp id={strategy === 'canary' ? 'deploy.canary' : 'deploy.blueGreen'}>
            {t('serving.rollout.strategy')}
          </WithHelp>
        </span>
        <SegmentedControl
          aria-label={t('serving.rollout.strategy')}
          value={strategy}
          onChange={setStrategy}
          options={[
            { value: 'canary', label: t('serving.rollout.strategyLabel.canary') },
            { value: 'blue_green', label: t('serving.rollout.strategyLabel.blue_green') },
          ]}
        />
        <p className={HINT}>
          {t(strategy === 'canary' ? 'serving.rollout.canaryHint' : 'serving.rollout.blueGreenHint')}
        </p>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {strategy === 'canary' && (
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="ro-steps" className={LABEL}>
              {t('serving.rollout.steps')}
            </label>
              <HelpTip id="deploy.rollout" />
            </div>
            <input
              id="ro-steps"
              className={INPUT}
              value={steps}
              onChange={(e) => setSteps(e.target.value)}
              aria-invalid={!stepsOk}
            />
            <p className={HINT}>{t('serving.rollout.stepsHint')}</p>
          </div>
        )}
        <div className="space-y-1">
          <div className="flex items-center gap-1">
            <label htmlFor="ro-minutes" className={LABEL}>
            {t('serving.rollout.stepMinutes')}
          </label>
            <HelpTip id="data.srvStepMinutes" />
          </div>
          <input
            id="ro-minutes"
            type="number"
            min={1}
            className={NUM_INPUT}
            value={minutes}
            onChange={(e) => setMinutes(e.target.value)}
          />
        </div>
      </div>
      <fieldset className="space-y-2">
        <legend className={LABEL}>
          <WithHelp id="deploy.rolloutGuard">{t('serving.rollout.guard')}</WithHelp>
        </legend>
        <p className={HINT}>{t('serving.rollout.guardHint')}</p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="ro-err" className={LABEL}>
              {t('serving.rollout.maxErrors')}
            </label>
              <HelpTip id="deploy.rolloutGuard" />
            </div>
            <input
              id="ro-err"
              type="number"
              min={0}
              max={100}
              step="0.1"
              className={NUM_INPUT}
              value={maxErr}
              onChange={(e) => setMaxErr(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="ro-p95" className={LABEL}>
              {t('serving.rollout.maxP95')}
            </label>
              <HelpTip id="deploy.rolloutGuard" />
            </div>
            <input
              id="ro-p95"
              type="number"
              min={1}
              className={NUM_INPUT}
              value={maxP95}
              onChange={(e) => setMaxP95(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="ro-min" className={LABEL}>
              {t('serving.rollout.minRequests')}
            </label>
              <HelpTip id="data.srvMinRequests" />
            </div>
            <input
              id="ro-min"
              type="number"
              min={1}
              className={NUM_INPUT}
              value={minReq}
              onChange={(e) => setMinReq(e.target.value)}
            />
          </div>
        </div>
      </fieldset>
      <Button variant="primary" disabled={!valid || start.isPending} onClick={() => start.mutate()}>
        {start.isPending ? t('serving.rollout.starting') : t('serving.rollout.start')}
      </Button>
      {start.error && (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {errorMessage(start.error)}
        </p>
      )}
    </div>
  );
}
