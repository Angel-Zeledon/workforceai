/** The saved summaries of a dataset: schedule, status, latest result, run now, pause, delete. */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { CalendarClock, ChevronDown, ChevronRight, Pause, Play, RefreshCw, Trash2 } from 'lucide-react';
import { driversApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import type { DriverDigest } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { StatusChip } from '@/components/deploy/StatusChip';
import { describeTimetable } from '@/components/predsched/describe';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { formatDateTime, intlLocale } from '@/i18n/format';
import { DriversResultView } from './DriversResultView';

export function DigestList({
  wsId,
  dataSourceId,
  canWrite,
}: {
  wsId: string;
  dataSourceId: string;
  canWrite: boolean;
}) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const key = ['drivers', 'digests', wsId, dataSourceId];
  const list = useQuery({
    queryKey: key,
    queryFn: () => driversApi.listDigests(wsId, dataSourceId),
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ['drivers', 'digests', wsId] });
  const [open, setOpen] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<DriverDigest | null>(null);

  const runNow = useMutation({ mutationFn: (id: string) => driversApi.runDigest(id), onSuccess: refresh });
  const toggle = useMutation({
    mutationFn: (d: DriverDigest) => driversApi.patchDigest(d.id, { enabled: !d.enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: string) => driversApi.deleteDigest(id),
    onSuccess: () => {
      setToDelete(null);
      refresh();
    },
  });

  if (list.isError) return <RetryErrorCard error={list.error} onRetry={() => void list.refetch()} />;
  const items = list.data?.items ?? [];
  if (!list.data || items.length === 0) return null;

  return (
    <Card header={<span>{t('drivers.digest.listTitle')}</span>}>
      <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
        {items.map((d) => (
          <DigestRow
            key={d.id}
            d={d}
            canWrite={canWrite}
            expanded={open === d.id}
            onExpand={() => setOpen(open === d.id ? null : d.id)}
            onRun={() => runNow.mutate(d.id)}
            onToggle={() => toggle.mutate(d)}
            onDelete={() => setToDelete(d)}
            busy={runNow.isPending || toggle.isPending}
          />
        ))}
      </ul>
      {(runNow.error || toggle.error) && (
        <p role="alert" className="mt-2 text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(runNow.error ?? toggle.error)}
        </p>
      )}
      <ConfirmDialog
        open={toDelete !== null}
        title={t('drivers.digest.deleteTitle')}
        body={t('drivers.digest.deleteBody')}
        confirmLabel={t('drivers.digest.delete')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => toDelete && remove.mutate(toDelete.id)}
        onClose={() => setToDelete(null)}
      />
    </Card>
  );
}

function DigestRow({
  d,
  canWrite,
  expanded,
  onExpand,
  onRun,
  onToggle,
  onDelete,
  busy,
}: {
  d: DriverDigest;
  canWrite: boolean;
  expanded: boolean;
  onExpand: () => void;
  onRun: () => void;
  onToggle: () => void;
  onDelete: () => void;
  busy: boolean;
}) {
  const { t } = useTranslation('data');
  const { t: td } = useTranslation('deploy');
  const failed = d.last_status === 'failed';
  const Chevron = expanded ? ChevronDown : ChevronRight;
  return (
    <li className="py-2.5">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <button
          type="button"
          onClick={onExpand}
          aria-expanded={expanded}
          className="inline-flex min-w-0 items-center gap-1 text-left text-sm font-medium text-ink-900 dark:text-ink-50"
        >
          <Chevron className="h-4 w-4 shrink-0" aria-hidden />
          <span className="truncate" data-i18n-ignore>
            {d.name}
          </span>
        </button>
        {!d.enabled ? (
          <StatusChip tone="neutral">{t('drivers.digest.paused')}</StatusChip>
        ) : failed ? (
          <StatusChip tone="danger">{t('drivers.digest.failed')}</StatusChip>
        ) : (
          <StatusChip tone="success">{t('drivers.digest.active')}</StatusChip>
        )}
        {d.use_llm ? <span className="pill-neutral">{t('drivers.byAi')}</span> : null}
        <span className="inline-flex items-center gap-1 text-[12px] text-ink-500">
          <CalendarClock className="h-3.5 w-3.5" aria-hidden />
          {describeTimetable(td, intlLocale(), d.timetable, d.timezone)}
        </span>
        <span className="text-[12px] text-ink-500">
          {d.last_run_at ? t('drivers.digest.lastRun', { when: formatDateTime(d.last_run_at) }) : t('drivers.digest.neverRun')}
        </span>
        {canWrite && (
          <span className="ml-auto flex items-center gap-1.5">
            <Button icon={RefreshCw} disabled={busy} onClick={onRun}>
              {t('drivers.digest.runNow')}
            </Button>
            <Button icon={d.enabled ? Pause : Play} disabled={busy} onClick={onToggle}>
              {d.enabled ? t('drivers.digest.pause') : t('drivers.digest.resume')}
            </Button>
            <Button icon={Trash2} aria-label={t('drivers.digest.delete')} onClick={onDelete} />
          </span>
        )}
      </div>
      {failed && d.last_error_code ? (
        <p role="alert" className="mt-1 text-[12px] text-danger-700 dark:text-danger-400">
          {localizeCode(d.last_error_code, d.last_error_params, null) ?? t('drivers.digest.failedGeneric')}
        </p>
      ) : null}
      {expanded && (
        <div className="mt-3">
          {d.latest ? (
            <DriversResultView result={d.latest} idPrefix={`dg-${d.id.slice(0, 8)}`} />
          ) : (
            <p className="text-sm text-ink-500">{t('drivers.digest.noResult')}</p>
          )}
        </div>
      )}
    </li>
  );
}
