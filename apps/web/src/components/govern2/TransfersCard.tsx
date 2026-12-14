import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { saveBlob } from '@/api/downloads';
import { workspacesApi } from '@/api/endpoints';
import { govern2Api, type BundleInspection, type ImportResult } from '@/api/govern2';
import type { RegisteredModelVersion } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Select } from '@/components/ui/Select';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { StatusChip } from '@/components/deploy/StatusChip';
import { formatBytes, formatDateTime } from '@/i18n/format';
import { bundleFileName, trustTone, validationTone } from './govern2.helpers';

/** Copy a version to another workspace, export it as a signed bundle, import one, and the history. */
export function TransfersCard({
  wsId,
  modelId,
  modelName,
  versions,
  canWrite,
}: {
  wsId: string;
  modelId: string;
  modelName: string;
  versions: RegisteredModelVersion[];
  canWrite: boolean;
}) {
  const { t } = useTranslation('models');
  const qc = useQueryClient();
  const [versionId, setVersionId] = useState('');
  const [copyOpen, setCopyOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const chosen = versions.find((v) => v.id === versionId) ?? versions[0];

  const history = useQuery({
    queryKey: ['model-transfers', wsId, modelId],
    queryFn: () => govern2Api.transfers.list(wsId, modelId),
  });
  const exporting = useMutation({
    mutationFn: async (v: RegisteredModelVersion) => {
      const blob = await govern2Api.transfers.exportBundle(modelId, v.id);
      saveBlob(blob, bundleFileName(modelName, v.version));
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['model-transfers', wsId] }),
  });

  return (
    <section aria-labelledby="g2-transfers" className="space-y-3">
      <SectionHeader id="g2-transfers" title={t('govern2.transfers.title')} description={t('govern2.transfers.subtitle')} />
      {canWrite && (
        <div className="flex flex-wrap items-end gap-2">
          {versions.length > 0 && (
            <div>
              <label className="field" htmlFor="g2-tr-version">{t('govern2.transfers.versionLabel')}</label>
              <Select
                id="g2-tr-version"
                className="w-40"
                options={versions.map((v) => ({ value: v.id, label: `v${v.version}` }))}
                value={chosen?.id ?? ''}
                onChange={setVersionId}
              />
            </div>
          )}
          <Button disabled={!chosen} onClick={() => setCopyOpen(true)}>{t('govern2.transfers.copy')}</Button>
          <Button disabled={!chosen || exporting.isPending} onClick={() => chosen && exporting.mutate(chosen)}>
            {exporting.isPending ? t('govern2.transfers.exporting') : t('govern2.transfers.export')}
          </Button>
          <Button onClick={() => setImportOpen(true)}>{t('govern2.transfers.importTitle')}</Button>
        </div>
      )}
      {exporting.error && (
        <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
          {t('govern2.transfers.exportFailed')} {errorMessage(exporting.error)}
        </p>
      )}

      <h3 className="text-[13px] font-medium">{t('govern2.transfers.historyTitle')}</h3>
      {history.data && history.data.length === 0 && (
        <p className="text-sm text-ink-500">{t('govern2.transfers.historyEmpty')}</p>
      )}
      {history.error && <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">{errorMessage(history.error)}</p>}
      {history.data && history.data.length > 0 && (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-left text-[13px]">
            <thead className="text-xs text-ink-500">
              <tr>
                <th scope="col" className="px-3 py-2">{t('govern2.transfers.col.direction')}</th>
                <th scope="col" className="px-3 py-2">{t('govern2.transfers.col.peer')}</th>
                <th scope="col" className="px-3 py-2">{t('govern2.transfers.col.version')}</th>
                <th scope="col" className="px-3 py-2">{t('govern2.transfers.col.validation')}</th>
                <th scope="col" className="px-3 py-2">{t('govern2.transfers.col.when')}</th>
              </tr>
            </thead>
            <tbody>
              {history.data.map((r) => (
                <tr key={r.id} className="border-t border-[#ececef] dark:border-ink-800">
                  <td className="px-3 py-2">{t(`govern2.transfers.direction.${r.direction}`)}</td>
                  <td className="px-3 py-2">{t(`govern2.transfers.peer.${r.peer_kind}`)}</td>
                  <td className="px-3 py-2 font-mono">{r.peer_version ?? '–'}</td>
                  <td className="px-3 py-2">
                    <StatusChip tone={validationTone(r.validation)}>{t(`govern2.transfers.validation.${r.validation}`)}</StatusChip>
                  </td>
                  <td className="px-3 py-2">{r.created_at ? formatDateTime(r.created_at) : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {copyOpen && chosen && (
        <CopyDialog wsId={wsId} modelId={modelId} modelName={modelName} version={chosen} onClose={() => setCopyOpen(false)} />
      )}
      {importOpen && <ImportDialog wsId={wsId} onClose={() => setImportOpen(false)} />}
    </section>
  );
}

function CopyDialog({
  wsId,
  modelId,
  modelName,
  version,
  onClose,
}: {
  wsId: string;
  modelId: string;
  modelName: string;
  version: RegisteredModelVersion;
  onClose: () => void;
}) {
  const { t } = useTranslation('models');
  const qc = useQueryClient();
  const all = useQuery({ queryKey: ['workspaces'], queryFn: () => workspacesApi.list() });
  const others = (all.data ?? []).filter((w) => w.id !== wsId);
  const [target, setTarget] = useState('');
  const [name, setName] = useState('');
  const dest = target || others[0]?.id || '';
  const copy = useMutation({
    mutationFn: () => govern2Api.transfers.copy(modelId, version.id, { workspace_id: dest, name: name.trim() || undefined }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['model-transfers'] }),
  });
  const result = copy.data;

  return (
    <Dialog
      open
      onClose={onClose}
      size="md"
      title={t('govern2.transfers.copyTitle', { version: version.version })}
      description={t('govern2.transfers.copyDescription')}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          {!result && (
            <Button variant="primary" disabled={!dest || copy.isPending} onClick={() => copy.mutate()}>
              {t('govern2.transfers.copyAction')}
            </Button>
          )}
        </>
      }
    >
      {others.length === 0 && !all.isLoading ? (
        <p className="text-sm text-ink-500">{t('govern2.transfers.noOtherWorkspace')}</p>
      ) : (
        <div className="space-y-3">
          <div>
            <label className="field" htmlFor="g2-copy-ws">{t('govern2.transfers.targetWorkspace')}</label>
            <Select id="g2-copy-ws" options={others.map((w) => ({ value: w.id, label: w.name }))} value={dest} onChange={setTarget} />
          </div>
          <div>
            <label className="field" htmlFor="g2-copy-name">{t('govern2.transfers.newName')}</label>
            <input id="g2-copy-name" className="input" value={name} onChange={(e) => setName(e.target.value)} />
            <p className="hint mt-1">{t('govern2.transfers.newNameHint', { name: modelName })}</p>
          </div>
        </div>
      )}
      {copy.error && <p role="alert" className="mt-3 text-[12.5px] text-red-600 dark:text-red-400">{errorMessage(copy.error)}</p>}
      {result && (
        <div role="status" className="mt-3 space-y-1 text-sm">
          <p>{t('govern2.transfers.copyDone', { model: result.model_name, version: result.version })}</p>
          {result.validation === 'requested' && <p>{t('govern2.transfers.copyValidation')}</p>}
        </div>
      )}
    </Dialog>
  );
}

function ImportDialog({ wsId, onClose }: { wsId: string; onClose: () => void }) {
  const { t } = useTranslation('models');
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [info, setInfo] = useState<BundleInspection | null>(null);
  const [done, setDone] = useState<ImportResult | null>(null);
  const inspect = useMutation({ mutationFn: (f: File) => govern2Api.transfers.inspect(wsId, f), onSuccess: setInfo });
  const run = useMutation({
    mutationFn: (f: File) => govern2Api.transfers.importBundle(wsId, f),
    onSuccess: (r) => {
      setDone(r);
      void qc.invalidateQueries({ queryKey: ['registered-models'] });
      void qc.invalidateQueries({ queryKey: ['model-transfers'] });
    },
  });

  return (
    <Dialog
      open
      onClose={onClose}
      size="lg"
      title={t('govern2.transfers.importTitle')}
      description={t('govern2.transfers.importHelp')}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>{t('actions.close', { ns: 'common', defaultValue: 'Close' })}</Button>
          <Button disabled={!file || inspect.isPending} onClick={() => file && inspect.mutate(file)}>
            {t('govern2.transfers.inspect')}
          </Button>
          <Button variant="primary" disabled={!file || !info?.would_import || run.isPending || !!done} onClick={() => file && run.mutate(file)}>
            {t('govern2.transfers.importAction')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div>
          <label className="field" htmlFor="g2-import-file">{t('govern2.transfers.chooseFile')}</label>
          <input
            id="g2-import-file"
            type="file"
            accept=".zip,application/zip"
            className="block text-sm"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setInfo(null);
              setDone(null);
              inspect.reset();
              run.reset();
            }}
          />
        </div>
        {info && <InspectionView info={info} />}
        {(inspect.error || run.error) && (
          <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">{errorMessage(inspect.error ?? run.error)}</p>
        )}
        {done && (
          <p role="status" className="text-sm">
            {t('govern2.transfers.importDone', { model: done.model_name, version: done.version })}
          </p>
        )}
      </div>
    </Dialog>
  );
}

export function InspectionView({ info }: { info: BundleInspection }) {
  const { t } = useTranslation('models');
  return (
    <div className="space-y-2 rounded-xl border border-[#ececef] p-3 dark:border-ink-800" aria-label={t('govern2.transfers.inspectResult')} role="group">
      <p className="text-sm font-medium">
        {t('govern2.transfers.modelLine', { name: info.model?.name ?? '?', version: info.version?.number ?? '?' })}
      </p>
      <div className="flex flex-wrap gap-1.5">
        <StatusChip tone={info.signature_valid ? 'success' : 'danger'}>
          {info.signature_valid
            ? t('govern2.transfers.signatureOk')
            : t('govern2.transfers.signatureBad', { reason: info.signature_error ?? '' })}
        </StatusChip>
        <StatusChip tone={trustTone(info.trust)}>{t(`govern2.transfers.trust.${info.trust}`)}</StatusChip>
        <StatusChip tone={info.evidence.validated ? 'success' : 'warn'}>
          {info.evidence.validated ? t('govern2.transfers.validatedSource') : t('govern2.transfers.notValidatedSource')}
        </StatusChip>
      </div>
      <p className="text-xs text-ink-500">
        {t('govern2.transfers.keyId', { id: info.key_id })}
        {info.file?.size_bytes ? ` · ${formatBytes(info.file.size_bytes)}` : ''}
        {info.evidence.git_commit ? ` · ${t('govern2.transfers.commit', { sha: info.evidence.git_commit.slice(0, 7) })}` : ''}
      </p>
      {info.requires_validated_source && <p className="text-xs">{t('govern2.transfers.requireSourceNote')}</p>}
      <p role="status" className={`text-sm ${info.would_import ? 'text-success-700 dark:text-success-500' : 'text-red-600 dark:text-red-400'}`}>
        {info.would_import ? t('govern2.transfers.wouldImport') : t('govern2.transfers.wouldNotImport')}
      </p>
    </div>
  );
}
