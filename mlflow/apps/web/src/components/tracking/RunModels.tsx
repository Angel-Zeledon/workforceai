/** Models logged by a run: flavor, status, signature, files, and registering one in the registry. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, FileText, Rocket } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { trackingV2Api, type TrackingLoggedModel, type TrackingRunV2 } from '@/api/tracking';
import { Dialog } from '@/components/Dialog';
import { saveBlob } from '@/components/tracking/saveBlob';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatBytes } from '@/i18n/format';

const TONE: Record<TrackingLoggedModel['status'], string> = {
  pending: 'pill-neutral',
  ready: 'pill-success',
  failed: 'pill-danger',
};

export function RunModels({ run, canEdit }: { run: TrackingRunV2; canEdit: boolean }) {
  const { t } = useTranslation('tracking');
  const [registering, setRegistering] = useState<TrackingLoggedModel | null>(null);
  const models = run.models ?? [];
  if (models.length === 0)
    return (
      <div className="rounded-xl border border-dashed border-ink-300 p-8 text-center dark:border-ink-700">
        <p className="text-sm font-semibold">{t('models.emptyTitle')}</p>
        <p className="mt-1 text-sm text-ink-500">{t('models.emptyBody')}</p>
      </div>
    );
  return (
    <div className="space-y-3">
      {models.map((m) => (
        <ModelCard key={m.id} model={m} canEdit={canEdit} onRegister={() => setRegistering(m)} />
      ))}
      {registering && <RegisterLoggedDialog run={run} model={registering} onClose={() => setRegistering(null)} />}
    </div>
  );
}

function ModelCard({ model, canEdit, onRegister }: { model: TrackingLoggedModel; canEdit: boolean; onRegister: () => void }) {
  const { t } = useTranslation('tracking');
  const [showSig, setShowSig] = useState(false);
  const [showFiles, setShowFiles] = useState(false);
  const sig = model.signature;
  return (
    <article className="card space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="break-all text-sm font-semibold">{model.name}</h3>
          <p className="flex flex-wrap items-center gap-x-3 text-xs text-ink-500">
            <span>{t('models.flavor', { flavor: model.flavor })}</span>
            {model.file_count != null && <span>{t('models.files', { count: model.file_count })}</span>}
            {model.file_bytes != null && <span>{formatBytes(model.file_bytes)}</span>}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className={TONE[model.status] ?? 'pill-neutral'}>{t(`models.status.${model.status}`)}</span>
          {sig && (
            <span className="inline-flex items-center gap-1">
              <Button aria-expanded={showSig} onClick={() => setShowSig((v) => !v)}>
                {t('models.signature')}
              </Button>
              <HelpTip id="runs.trackingSignature" />
            </span>
          )}
          <Button icon={FileText} aria-expanded={showFiles} onClick={() => setShowFiles((v) => !v)}>
            {t('models.filesButton')}
          </Button>
          {canEdit && (
            <Button icon={Rocket} disabled={model.status !== 'ready'} onClick={onRegister}>
              {t('models.register')}
            </Button>
          )}
        </div>
      </div>
      {showSig && sig && (
        <div role="region" aria-label={t('models.signature')} className="grid gap-3 rounded-lg bg-ink-50 p-3 text-xs dark:bg-ink-900 sm:grid-cols-2">
          {(['inputs', 'outputs'] as const).map((side) => (
            <div key={side}>
              <p className="mb-1 font-semibold">{t(`models.${side}`)}</p>
              {(sig[side] ?? []).length === 0 ? (
                <p className="text-ink-500">{t('models.noFields')}</p>
              ) : (
                <ul className="space-y-0.5 font-mono">
                  {(sig[side] ?? []).map((f, i) => (
                    <li key={i}>
                      {f.name ? `${f.name}: ` : ''}
                      {f.type}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      )}
      {showFiles && <ModelFiles id={model.id} />}
    </article>
  );
}

function ModelFiles({ id }: { id: string }) {
  const { t } = useTranslation('tracking');
  const q = useQuery({ queryKey: ['tracking-model-files', id], queryFn: () => trackingV2Api.modelArtifacts(id) });
  const [failed, setFailed] = useState<string | null>(null);
  if (q.isLoading) return <p className="text-xs text-ink-500">{t('artifacts.loadingPreview')}</p>;
  if (q.isError)
    return (
      <p role="alert" className="text-xs text-danger-600 dark:text-danger-400">
        {errorMessage(q.error)}
      </p>
    );
  const files = (q.data?.entries ?? []).filter((e) => !e.is_dir);
  return (
    <div className="space-y-1">
      {failed && (
        <p role="alert" className="text-xs text-danger-600 dark:text-danger-400">
          {failed}
        </p>
      )}
      {files.length === 0 && <p className="text-xs text-ink-500">{t('models.noFiles')}</p>}
      {files.map((f) => (
        <div key={f.path} className="flex items-center justify-between gap-2 text-xs">
          <span className="break-all font-mono">{f.path}</span>
          <Button
            icon={Download}
            aria-label={t('models.downloadFile', { name: f.path })}
            onClick={() =>
              void trackingV2Api
                .modelFileBlob(id, f.path)
                .then((b) => saveBlob(b, f.path))
                .catch((e) => setFailed(errorMessage(e)))
            }
          >
            {t('artifacts.download')}
          </Button>
        </div>
      ))}
    </div>
  );
}

function RegisterLoggedDialog({ run, model, onClose }: { run: TrackingRunV2; model: TrackingLoggedModel; onClose: () => void }) {
  const { t } = useTranslation('tracking');
  const { t: tc } = useTranslation('common');
  const qc = useQueryClient();
  const [name, setName] = useState(model.name.slice(0, 128));
  const [description, setDescription] = useState('');
  const m = useMutation({
    mutationFn: () =>
      trackingV2Api.registerModel(model.id, {
        registered_model_name: name.trim(),
        ...(description.trim() ? { description: description.trim() } : {}),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['tracking-run', run.id] });
      void qc.invalidateQueries({ queryKey: ['registered-models'] });
    },
  });
  const notDeployable = m.isSuccess ? m.data.deployable === false : model.flavor !== 'onnx';
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('models.registerTitle')}
      description={t('models.registerBody')}
      footer={
        m.isSuccess ? (
          <Link className="btn-primary" to={`/workspaces/${run.workspace_id}/models`}>
            {t('models.openRegistry')}
          </Link>
        ) : (
          <>
            <Button onClick={onClose}>{tc('actions.cancel')}</Button>
            <Button variant="primary" disabled={!name.trim() || m.isPending} onClick={() => m.mutate()}>
              {m.isPending ? t('models.registering') : t('models.register')}
            </Button>
          </>
        )
      }
    >
      <div className="space-y-3">
        {m.isSuccess ? (
          <p className="text-sm">{t('models.registered', { name: m.data.registered_model_name ?? m.data.name ?? name, version: m.data.version })}</p>
        ) : (
          <>
            <label className="field">
              <span className="muted small">{t('models.registeredName')}</span>
              <input className="input" value={name} maxLength={128} onChange={(e) => setName(e.target.value)} />
            </label>
            <label className="field">
              <span className="muted small">{t('models.description')}</span>
              <input className="input" value={description} onChange={(e) => setDescription(e.target.value)} />
            </label>
          </>
        )}
        {notDeployable && (
          <p className="text-sm text-ink-600 dark:text-ink-300">
            <WithHelp id="runs.trackingNotDeployable">{t('models.notDeployable')}</WithHelp>
          </p>
        )}
        {m.isError && (
          <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
            {errorMessage(m.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}
