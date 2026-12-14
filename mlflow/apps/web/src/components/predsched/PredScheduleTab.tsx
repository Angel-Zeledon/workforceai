/**
 * The "Schedule" tab of a deployment: its scheduled predictions, each with its
 * timetable, last result, private link (with the Google Sheets formula) and
 * run history. Viewers see everything and change nothing.
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { CalendarClock, CircleAlert, Download, Pencil, Play, Plus, Trash2 } from 'lucide-react';
import { predSchedulesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import type { PredLink, PredRun, PredSchedule } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { CopyField } from '@/components/deploy/CopyField';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { formatDateTime, formatInteger, intlLocale } from '@/i18n/format';
import { describeTimetable } from './describe';
import { PredScheduleWizard } from './PredScheduleWizard';

const RUN_TONE: Record<PredRun['status'], ChipTone> = {
  queued: 'neutral',
  running: 'accent',
  succeeded: 'success',
  failed: 'danger',
};

export interface PredScheduleTabProps {
  deploymentId: string;
  workspaceId: string;
  /** Only active deployments can run schedules. */
  active: boolean;
  canWrite: boolean;
  /** Control group a new schedule starts with (10 for retention cases). */
  defaultControlPct?: number;
}

export function PredScheduleTab({
  deploymentId,
  workspaceId,
  active,
  canWrite,
  defaultControlPct = 0,
}: PredScheduleTabProps) {
  const { t } = useTranslation('deploy');
  const [wizard, setWizard] = useState<{ open: boolean; schedule: PredSchedule | null }>({
    open: false,
    schedule: null,
  });
  // A new private link is shown once, right after it was made.
  const [fresh, setFresh] = useState<{ id: string; link: PredLink } | null>(null);

  const list = useQuery({
    queryKey: ['pred-schedules', 'deployment', deploymentId],
    queryFn: () => predSchedulesApi.listForDeployment(deploymentId),
    // Keep a running result moving.
    refetchInterval: (q) =>
      q.state.data?.some((s) => s.last_run && ['queued', 'running'].includes(s.last_run.status))
        ? 2000
        : false,
  });

  return (
    <div className="space-y-4">
      <Card
        header={
          <>
            <CalendarClock className="h-4 w-4" />
            <span>{t('predSchedule.title')}</span>
            <HelpTip id="deploy.predSchedule" />
            {canWrite && (
              <Button
                variant="primary"
                icon={Plus}
                className="ml-auto"
                onClick={() => setWizard({ open: true, schedule: null })}
              >
                {t('predSchedule.new')}
              </Button>
            )}
          </>
        }
      >
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('predSchedule.intro')}</p>
        {!active && (
          <p className="mt-2 text-[13px] text-warn-700 dark:text-warn-500">{t('predSchedule.inactive')}</p>
        )}
        {!canWrite && <p className="mt-2 text-[12px] text-ink-500">{t('predSchedule.readOnly')}</p>}
      </Card>

      {list.isError && (
        <RetryErrorCard
          error={list.error}
          title={t('predSchedule.loadError')}
          onRetry={() => void list.refetch()}
        />
      )}
      {list.data && list.data.length === 0 && (
        <Card>
          <p className="text-[14px] font-medium">{t('predSchedule.empty')}</p>
          <p className="mt-1 text-[13px] text-ink-500">{t('predSchedule.emptyHint')}</p>
        </Card>
      )}
      {(list.data ?? []).map((s) => (
        <ScheduleCard
          key={s.id}
          schedule={s}
          canWrite={canWrite}
          freshLink={fresh?.id === s.id ? fresh.link : null}
          onFreshLink={(link) => setFresh(link ? { id: s.id, link } : null)}
          onEdit={() => setWizard({ open: true, schedule: s })}
        />
      ))}

      <PredScheduleWizard
        open={wizard.open}
        onClose={() => setWizard({ open: false, schedule: null })}
        workspaceId={workspaceId}
        deploymentId={deploymentId}
        defaultControlPct={defaultControlPct}
        schedule={wizard.schedule}
        onSaved={(saved, link) => {
          setWizard({ open: false, schedule: null });
          setFresh(link ? { id: saved.id, link } : null);
        }}
      />
    </div>
  );
}

export function ScheduleCard({
  schedule: s,
  canWrite,
  freshLink,
  onFreshLink,
  onEdit,
}: {
  schedule: PredSchedule;
  canWrite: boolean;
  freshLink: PredLink | null;
  onFreshLink: (link: PredLink | null) => void;
  onEdit: () => void;
}) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const refresh = () => void qc.invalidateQueries({ queryKey: ['pred-schedules'] });

  const toggle = useMutation({
    mutationFn: () => predSchedulesApi.patch(s.id, { enabled: !s.enabled }),
    onSuccess: refresh,
  });
  const run = useMutation({
    mutationFn: () => predSchedulesApi.runNow(s.id),
    onSuccess: () => {
      setNotice(t('predSchedule.runQueued'));
      refresh();
      void qc.invalidateQueries({ queryKey: ['pred-runs', s.id] });
    },
    onError: (e) => setNotice(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => predSchedulesApi.remove(s.id),
    onSuccess: () => {
      setConfirmDelete(false);
      refresh();
    },
  });

  const last = s.last_run;
  const failing = s.consecutive_failures > 0;
  return (
    <Card
      header={
        <>
          <span className="min-w-0 truncate">{s.name}</span>
          {!s.enabled && <StatusChip tone="neutral">{t('predSchedule.pausedChip')}</StatusChip>}
          {last && (
            <StatusChip tone={RUN_TONE[last.status]}>{t(`predSchedule.status.${last.status}`)}</StatusChip>
          )}
        </>
      }
    >
      <div className="space-y-3">
        <p className="text-[13px] text-ink-700 dark:text-ink-200">
          {describeTimetable(t, intlLocale(), s.timetable, s.timezone)}
        </p>
        <p className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-ink-500">
          <span>{t('predSchedule.source', { name: s.data_source_name ?? t('predSchedule.unnamedSource') })}</span>
          {s.enabled && s.next_run_at && (
            <span>{t('predSchedule.nextRun', { when: formatDateTime(s.next_run_at) })}</span>
          )}
          <span>
            {s.last_run_at
              ? t('predSchedule.lastRun', { when: formatDateTime(s.last_run_at) })
              : t('predSchedule.neverRun')}
          </span>
        </p>
        {last?.summary && <RunSummary run={last} />}
        {last?.status === 'failed' && last.error_code && (
          <p role="alert" className="flex items-start gap-1.5 text-[13px] text-danger-700 dark:text-danger-500">
            <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{runErrorText(last)}</span>
          </p>
        )}
        {failing && (
          <p className="text-[12px] text-ink-500">
            {t('predSchedule.failedHint', { count: s.consecutive_failures })}
          </p>
        )}
        {notice && (
          <p role="status" className="text-[12px] text-ink-600 dark:text-ink-300">
            {notice}
          </p>
        )}
        {canWrite && (
          <div className="flex flex-wrap gap-2">
            <Button icon={Play} disabled={run.isPending} onClick={() => run.mutate()}>
              {t('predSchedule.runNow')}
            </Button>
            <Button icon={Pencil} onClick={onEdit}>
              {t('predSchedule.edit')}
            </Button>
            <Button disabled={toggle.isPending} onClick={() => toggle.mutate()}>
              {s.enabled ? t('predSchedule.pause') : t('predSchedule.resume')}
            </Button>
            <Button variant="ghost" icon={Trash2} onClick={() => setConfirmDelete(true)}>
              {t('predSchedule.delete')}
            </Button>
          </div>
        )}
        <PredLinkCard schedule={s} canWrite={canWrite} freshLink={freshLink} onFreshLink={onFreshLink} />
        <RunHistory scheduleId={s.id} />
      </div>
      <ConfirmDialog
        open={confirmDelete}
        title={t('predSchedule.deleteTitle')}
        body={t('predSchedule.deleteBody')}
        confirmLabel={t('predSchedule.delete')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => remove.mutate()}
        onClose={() => setConfirmDelete(false)}
      />
    </Card>
  );
}

function runErrorText(run: PredRun): string {
  return localizeCode(run.error_code, run.error_params, run.error) ?? '';
}

function RunSummary({ run }: { run: PredRun }) {
  const { t } = useTranslation('deploy');
  const s = run.summary;
  if (!s) return null;
  return (
    <p className="text-[13px] text-ink-700 dark:text-ink-200">
      {t('predSchedule.wizard.counts', {
        rows: formatInteger(s.rows_in),
        matched: formatInteger(s.rows_matched),
        out: formatInteger(s.rows_out),
      })}
      {s.change !== null && s.change !== undefined
        ? ` - ${t('predSchedule.detail.change', { change: `${s.change > 0 ? '+' : ''}${s.change}` })}`
        : ''}
      {s.new_in_list ? ` - ${t('predSchedule.detail.newInList', { count: s.new_in_list })}` : ''}
    </p>
  );
}

function PredLinkCard({
  schedule: s,
  canWrite,
  freshLink,
  onFreshLink,
}: {
  schedule: PredSchedule;
  canWrite: boolean;
  freshLink: PredLink | null;
  onFreshLink: (l: PredLink | null) => void;
}) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState<'rotate' | 'revoke' | null>(null);
  const done = () => void qc.invalidateQueries({ queryKey: ['pred-schedules'] });
  const make = useMutation({
    mutationFn: () => predSchedulesApi.createLink(s.id),
    onSuccess: (link) => {
      onFreshLink(link);
      setConfirm(null);
      done();
    },
  });
  const revoke = useMutation({
    mutationFn: () => predSchedulesApi.revokeLink(s.id),
    onSuccess: () => {
      onFreshLink(null);
      setConfirm(null);
      done();
    },
  });
  const err = make.error ?? revoke.error;
  return (
    <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-800">
      <h3 className="flex items-center gap-1.5 text-[13px] font-semibold">
        {t('predSchedule.link.title')}
        <HelpTip id="deploy.predLink" />
      </h3>
      <p className="mt-1 text-[12px] text-ink-500">{t('predSchedule.link.intro')}</p>
      {freshLink && (
        <div className="mt-3 space-y-3">
          <p role="status" className="text-[12px] font-medium text-warn-700 dark:text-warn-500">
            {t('predSchedule.link.once')}
          </p>
          <CopyField label={t('predSchedule.link.urlLabel')} value={freshLink.url} />
          <CopyField label={t('predSchedule.link.sheetsLabel')} value={freshLink.importdata} />
          <p className="text-[12px] text-ink-500">{t('predSchedule.link.sheetsHelp')}</p>
          <p className="text-[12px] text-ink-500">{t('predSchedule.link.formulaWarning')}</p>
        </div>
      )}
      {!freshLink && (
        <p className="mt-2 text-[13px]">
          {s.link.enabled
            ? s.link.rotated_at
              ? t('predSchedule.link.rotatedOn', { when: formatDateTime(s.link.rotated_at) })
              : t('predSchedule.link.on', { when: formatDateTime(s.link.created_at) })
            : t('predSchedule.link.off')}
        </p>
      )}
      {err != null && (
        <p role="alert" className="mt-2 text-[12px] text-danger-700 dark:text-danger-500">
          {errorMessage(err)}
        </p>
      )}
      {canWrite ? (
        <div className="mt-3 flex flex-wrap gap-2">
          {!s.link.enabled ? (
            <Button disabled={make.isPending} onClick={() => make.mutate()}>
              {t('predSchedule.link.create')}
            </Button>
          ) : (
            <>
              <Button onClick={() => setConfirm('rotate')}>{t('predSchedule.link.rotate')}</Button>
              <Button variant="ghost" onClick={() => setConfirm('revoke')}>
                {t('predSchedule.link.revoke')}
              </Button>
            </>
          )}
        </div>
      ) : (
        <p className="mt-2 text-[12px] text-ink-500">{t('predSchedule.link.needsEditor')}</p>
      )}
      <ConfirmDialog
        open={confirm !== null}
        title={confirm === 'rotate' ? t('predSchedule.link.rotate') : t('predSchedule.link.revoke')}
        body={confirm === 'rotate' ? t('predSchedule.link.rotateConfirm') : t('predSchedule.link.revokeConfirm')}
        confirmLabel={confirm === 'rotate' ? t('predSchedule.link.rotate') : t('predSchedule.link.revoke')}
        pending={make.isPending || revoke.isPending}
        onConfirm={() => (confirm === 'rotate' ? make.mutate() : revoke.mutate())}
        onClose={() => setConfirm(null)}
      />
    </div>
  );
}

function RunHistory({ scheduleId }: { scheduleId: string }) {
  const { t } = useTranslation('deploy');
  const runs = useQuery({
    queryKey: ['pred-runs', scheduleId],
    queryFn: () => predSchedulesApi.runs(scheduleId, 15),
    refetchInterval: (q) =>
      q.state.data?.some((r) => r.status === 'queued' || r.status === 'running') ? 2000 : false,
  });
  const [error, setError] = useState<string | null>(null);
  const download = async (r: PredRun) => {
    setError(null);
    try {
      await predSchedulesApi.download(r.id, `predictions-${(r.created_at ?? '').slice(0, 10)}.csv`);
    } catch (e) {
      setError(errorMessage(e));
    }
  };
  return (
    <div>
      <h3 className="mb-1 text-[13px] font-semibold">{t('predSchedule.detail.history')}</h3>
      {runs.data && runs.data.length === 0 && (
        <p className="text-[12px] text-ink-500">{t('predSchedule.detail.historyEmpty')}</p>
      )}
      {error && (
        <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-500">
          {error}
        </p>
      )}
      <ul className="divide-y divide-ink-100 text-[12px] dark:divide-ink-800">
        {(runs.data ?? []).map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
            <StatusChip tone={RUN_TONE[r.status]}>{t(`predSchedule.status.${r.status}`)}</StatusChip>
            <span className="tabular-nums">{formatDateTime(r.created_at)}</span>
            <span className="text-ink-500">{t(`predSchedule.detail.trigger.${r.trigger}`)}</span>
            {r.rows_out !== null && (
              <span>
                {t('predSchedule.detail.rows', {
                  out: formatInteger(r.rows_out),
                  in: formatInteger(r.rows_in),
                })}
              </span>
            )}
            {r.duration_ms !== null && (
              <span className="text-ink-500">
                {t('predSchedule.detail.took', { seconds: (r.duration_ms / 1000).toFixed(1) })}
              </span>
            )}
            <EmailLine run={r} />
            {r.status === 'failed' && r.error_code && (
              <span className="text-danger-700 dark:text-danger-500">{runErrorText(r)}</span>
            )}
            <span className="ml-auto">
              {r.downloadable ? (
                <Button variant="ghost" icon={Download} className="!px-2 !py-0.5" onClick={() => void download(r)}>
                  {t('predSchedule.detail.download')}
                </Button>
              ) : r.status === 'succeeded' ? (
                <span className="text-ink-400">{t('predSchedule.detail.expired')}</span>
              ) : null}
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-1 text-[11px] text-ink-400">{t('predSchedule.detail.retentionNote')}</p>
    </div>
  );
}

function EmailLine({ run }: { run: PredRun }) {
  const { t } = useTranslation('deploy');
  const e = run.delivery?.email;
  if (!e || e.status === 'off') return null;
  if (e.status === 'sent') {
    return <span className="text-ink-500">{t('predSchedule.detail.delivered', { count: e.sent })}</span>;
  }
  return (
    <span className="text-warn-700 dark:text-warn-500">
      {t('predSchedule.detail.emailNotSent', {
        status: t(`predSchedule.detail.emailStatus.${e.status as 'failed'}`, { defaultValue: e.status }),
      })}
    </span>
  );
}
