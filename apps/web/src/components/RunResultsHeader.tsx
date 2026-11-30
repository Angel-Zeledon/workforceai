/**
 * What the run page used to put in its header, now at the top of the
 * pipeline's Results step: the run's state and facts (task, target, models,
 * duration, start), and the actions on it (download, register, model card,
 * event log, cancel).
 */
import { useState, type ReactNode } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { BookMarked, Download, FileArchive, FileText, ListTree, XCircle } from 'lucide-react';
import { modelsZipFilename, modelsZipPath } from '@/api/downloads';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { EventLogDrawer } from '@/components/EventLogDrawer';
import { OverflowMenu, type MenuEntry } from '@/components/ui/OverflowMenu';
import { useModelFormats } from '@/hooks/useModelDownload';
import { useOnnxSupport } from '@/hooks/useOnnxSupport';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import { formatDateTime, formatDuration, formatInteger } from '@/i18n/format';
import { displayExperimentName } from '@/nav/routes';
import { useDownloads } from '@/state/downloads';
import { RegisterBestDialog } from '@/components/RunExtras';
import { forecastSummary, isRunPending, type RunResultsData } from '@/pages/useRunResults';

const STATUS_PILL: Record<string, string> = {
  queued: 'pill-neutral',
  running: 'pill-accent',
  succeeded: 'pill-success',
  failed: 'pill-danger',
  cancelled: 'pill-warn',
};

export function RunResultsHeader({
  data,
  logOpen,
  onLogOpen,
}: {
  data: RunResultsData;
  logOpen: boolean;
  onLogOpen: (open: boolean) => void;
}) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const { runId, run, experiment, snap, task, items, best } = data;
  const r = run.data;
  const { canEdit } = useProjectAccess(r?.project_id);
  const startDownload = useDownloads((s) => s.start);
  const modelFormats = useModelFormats();
  const bestOnnx = useOnnxSupport(runId, best?.id ?? '', !!best?.has_artifact);
  const [registerOpen, setRegisterOpen] = useState(false);
  const cancel = useMutation({
    mutationFn: () => runsApi.cancel(runId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['runs'] }),
  });
  if (!r) return null;
  const pending = isRunPending(r.status);
  const succeeded = r.status === 'succeeded';
  const target =
    snap.sklearn_dataset ??
    (experiment.data?.target ? t('runResults.target', { target: experiment.data.target }) : null);
  const parts: ReactNode[] = [
    task ? t(`taskType.${task}`, { defaultValue: task }) : null,
    target,
    task === 'time_series' ? forecastSummary(snap.setup_params, t) : null,
    items.length > 0 ? t('runPage.models', { count: items.length, n: formatInteger(items.length) }) : null,
    r.duration_ms != null ? (
      <Trans
        t={t}
        i18nKey="runDetail.ranFor"
        values={{ duration: formatDuration(r.duration_ms) }}
        components={{ d: <span className="font-mono text-ink-700 dark:text-ink-300" /> }}
      />
    ) : null,
    r.started_at ? t('runResults.started', { date: formatDateTime(r.started_at) }) : null,
  ].filter((p) => p !== null && p !== undefined && p !== '');

  const withFile = items.filter((x) => x.has_artifact);
  const download: MenuEntry[] =
    withFile.length > 0
      ? [
          {
            label: t('downloads.all', { n: withFile.length }),
            icon: FileArchive,
            onSelect: () =>
              void startDownload({
                key: `${runId}:zip:all`,
                label: t('downloads.allLabel', { count: withFile.length, n: withFile.length }),
                path: modelsZipPath(runId),
                filename: modelsZipFilename(
                  experiment.data ? displayExperimentName(experiment.data.name) : null,
                  runId,
                ),
                expectedBytes: withFile.reduce((sum, x) => sum + (x.size_bytes ?? 0), 0) || null,
              }),
          },
          ...(best
            ? [
                { type: 'heading' as const, label: t('runPage.downloadBest') },
                ...modelFormats(
                  {
                    runId,
                    trialId: best.id,
                    modelId: best.model_id,
                    name: data.nameOf(best),
                    isBaseline: best.is_baseline,
                    status: best.status,
                    hasArtifact: best.has_artifact,
                    sizeBytes: best.size_bytes,
                  },
                  bestOnnx,
                ),
              ]
            : []),
        ]
      : [];
  const more: MenuEntry[] = [
    ...(!pending ? [{ label: t('runPage.eventLog'), icon: FileText, onSelect: () => onLogOpen(true) }] : []),
    ...(succeeded ? [{ label: t('runPage.modelCard'), icon: ListTree, to: `/runs/${runId}/model-card` }] : []),
    ...(succeeded && best && canEdit
      ? [{ label: t('runPage.registerBest'), icon: BookMarked, onSelect: () => setRegisterOpen(true) }]
      : []),
    ...(canEdit && pending
      ? [
          {
            label: cancel.isPending ? t('runDetail.cancelling') : t('runPage.cancelRun'),
            icon: XCircle,
            destructive: true,
            disabled: cancel.isPending,
            onSelect: () => cancel.mutate(),
            confirm: {
              title: t('runPage.cancelTitle'),
              body: t('runPage.cancelBody'),
              confirmLabel: t('runPage.cancelRun'),
            },
          },
        ]
      : []),
  ];
  return (
    <div data-testid="run-results-header" className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2">
      <span className={`${STATUS_PILL[r.status] ?? 'pill-neutral'}`}>{t(`runStatus.${r.status}`)}</span>
      <p className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 text-[13px] text-ink-600 dark:text-ink-300">
        {parts.map((p, i) => (
          <span key={i} className="inline-flex items-center gap-x-2">
            {i > 0 && (
              <span aria-hidden className="text-ink-300 dark:text-ink-600">
                ·
              </span>
            )}
            <span>{p}</span>
          </span>
        ))}
      </p>
      <span className="flex items-center gap-2">
        {download.length > 0 && (
          <OverflowMenu items={download} label={t('actions.download', { ns: 'common' })} icon={Download} />
        )}
        {more.length > 0 && <OverflowMenu items={more} aria-label={t('runPage.moreActions')} />}
      </span>
      {cancel.error && (
        <p role="alert" className="error w-full">
          {errorMessage(cancel.error)}
        </p>
      )}
      {best && (
        <RegisterBestDialog
          runId={runId}
          trialId={best.id}
          open={registerOpen}
          onClose={() => setRegisterOpen(false)}
        />
      )}
      <EventLogDrawer runId={runId} open={logOpen} onClose={() => onLogOpen(false)} />
    </div>
  );
}
