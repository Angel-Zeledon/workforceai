/**
 * /workspaces/:wsId/image-sources/:sourceId — one set of photos: what is in
 * it (a preview per class, warnings) and the three steps to a classifier:
 * upload (done), prepare the images, train. Training opens the normal run page.
 */
import { WithHelp } from '@/components/ui/HelpTip';
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { Trash2, TriangleAlert } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { describeApi } from '@/api/endpoints';
import { imageSourcesApi, type ImageSource as ImageSourceRow } from '@/api/imageEndpoints';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { ResourceLoadError } from '@/components/ResourceLoadError';
import { ClassGrid, StepStrip, WarningsPanel } from '@/components/images/ImageSourceParts';
import { ImageStepPanel } from '@/components/images/ImageStepPanel';
import { currentStep, isPreparing } from '@/components/images/imageSource.helpers';
import { PageHeader } from '@/components/ui/PageHeader';
import { useImageCapabilities } from '@/hooks/useImageCapabilities';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatBytes, formatInteger } from '@/i18n/format';

/** How often the source is re-read while its images are being prepared. */
export const PREPARE_POLL_MS = 1500;

export function ImageSource() {
  const { wsId = '', sourceId = '' } = useParams<{ wsId: string; sourceId: string }>();
  const { t } = useTranslation('images');
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { canWrite } = useWorkspaceAccess(wsId);
  const { caps, available, isLoading: capsLoading } = useImageCapabilities(wsId);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const source = useQuery<ImageSourceRow>({
    queryKey: ['image-source', sourceId],
    queryFn: () => imageSourcesApi.get(sourceId),
    enabled: !!sourceId,
    // Stops by itself once the job is no longer queued or running, and on unmount.
    refetchInterval: (q) => (isPreparing(q.state.data?.features) ? PREPARE_POLL_MS : false),
  });

  const models = useQuery({
    queryKey: ['describe', 'models', 'classification'],
    queryFn: () => describeApi.models('classification'),
    staleTime: 10 * 60 * 1000,
  });
  const algorithms = useMemo(
    () => (caps?.algorithms ?? []).map((id) => models.data?.find((m) => m.id === id)?.name ?? id),
    [caps, models.data],
  );

  const prepare = useMutation({
    mutationFn: () => imageSourcesApi.startFeatures(sourceId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['image-source', sourceId] }),
  });
  const train = useMutation({
    mutationFn: () => imageSourcesApi.train(sourceId),
    onSuccess: async (res) => {
      await qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
      navigate(`/runs/${res.run_id}`);
    },
  });
  const remove = useMutation({
    mutationFn: () => imageSourcesApi.remove(sourceId),
    onSuccess: async () => {
      qc.removeQueries({ queryKey: ['image-source', sourceId] });
      await qc.invalidateQueries({ queryKey: ['data-sources', wsId] });
      navigate(`/workspaces/${wsId}/datasets`);
    },
  });

  const status = (source.error as { response?: { status?: number } } | null)?.response?.status;
  if (source.isError && !source.data) {
    return (
      <ResourceLoadError
        title={status === 404 ? t('page.goneTitle') : t('page.errorTitle')}
        error={source.error}
        backTo={`/workspaces/${wsId}/datasets`}
        backLabel={t('page.back')}
        onRetry={status === 404 ? undefined : () => void source.refetch()}
      />
    );
  }
  if (!source.data) {
    return <p className="py-6 text-sm text-ink-500">{t('page.loading')}</p>;
  }

  const s = source.data;
  const step = currentStep(s);
  const actionError = prepare.error ? errorMessage(prepare.error) : train.error ? errorMessage(train.error) : null;

  return (
    <div className="space-y-5">
      <PageHeader
        title={s.name}
        meta={
          <>
            <span>{t('page.images', { count: s.n_images, n: formatInteger(s.n_images) })}</span>
            <span aria-hidden> · </span>
            <WithHelp id="data.imageClasses">{t('page.classes', { count: s.classes.length, n: formatInteger(s.classes.length) })}</WithHelp>
            <span aria-hidden> · </span>
            <span>{formatBytes(s.size_bytes)}</span>
          </>
        }
        overflow={
          canWrite
            ? [{ label: t('page.delete'), icon: Trash2, destructive: true, onSelect: () => setConfirmDelete(true) }]
            : undefined
        }
      />

      {!capsLoading && !available && (
        <p
          role="status"
          className="flex items-start gap-2 rounded-xl border border-warn-200 bg-warn-50 px-3.5 py-2.5 text-sm text-warn-800 dark:border-warn-500/30 dark:bg-warn-500/10 dark:text-warn-200"
        >
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {t('unavailable')}
        </p>
      )}

      {s.description?.startsWith('Synthetic patterns') && (
        <p className="text-sm text-ink-600 dark:text-ink-300">
          <Trans t={t} i18nKey="page.sampleNote" components={{ b: <strong /> }} />
        </p>
      )}

      <StepStrip step={step} />

      <ImageStepPanel
        step={step}
        features={s.features}
        nImages={s.n_images}
        algorithms={algorithms}
        canWrite={canWrite}
        available={available}
        busy={prepare.isPending || train.isPending}
        error={actionError}
        onPrepare={() => prepare.mutate()}
        onTrain={() => train.mutate()}
      />

      <WarningsPanel warnings={s.warnings} ignored={s.ignored_entries} />
      <ClassGrid sourceId={s.id} classes={s.classes} />

      <ConfirmDialog
        open={confirmDelete}
        title={t('delete.title')}
        body={t('delete.body', { name: s.name })}
        confirmLabel={t('delete.confirm')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => remove.mutate()}
        onClose={() => {
          remove.reset();
          setConfirmDelete(false);
        }}
      />
    </div>
  );
}
