/**
 * "Import a model": one model file (or a .zip / .tar.gz folder) sent as the
 * raw request body, with name, framework, optional signature JSON, GPU flag
 * and whether to add it to the registry in the query (API contract).
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { EnvironmentPicker } from './EnvironmentPicker';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ShieldCheck } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { HelpTip } from '@/components/ui/HelpTip';
import { PACKAGE_FLAVORS, modelPackagesApi, type ModelPackage, type PackageFlavor } from '@/api/training';
import { formatBytes } from '@/i18n/format';
import { flavorFromFilename, isSignatureJson } from './training.helpers';

export interface ImportPackageDialogProps {
  open: boolean;
  wsId: string;
  onClose: () => void;
  onImported: (pkg: ModelPackage) => void;
}

export function ImportPackageDialog({ open, wsId, onClose, onImported }: ImportPackageDialogProps) {
  const { t } = useTranslation('training');
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [flavor, setFlavor] = useState<PackageFlavor | ''>('');
  const [signature, setSignature] = useState('');
  const [gpu, setGpu] = useState(false);
  const [envId, setEnvId] = useState('');
  const [register, setRegister] = useState(true);
  const [tried, setTried] = useState(false);

  const errors = {
    file: !file ? t('pkg.importDialog.errors.file') : null,
    name: !name.trim() ? t('pkg.importDialog.errors.name') : null,
    signature: !isSignatureJson(signature) ? t('pkg.importDialog.errors.signature') : null,
  };
  const valid = !errors.file && !errors.name && !errors.signature;
  const shown = (k: keyof typeof errors) => (tried ? errors[k] : null);

  const send = useMutation({
    mutationFn: () =>
      modelPackagesApi.import(wsId, file as File, {
        name: name.trim(),
        flavor: flavor || undefined,
        filename: (file as File).name,
        register,
        signature: signature.trim() ? JSON.stringify(JSON.parse(signature)) : undefined,
        gpu,
        environment_id: envId || undefined,
      }),
    onSuccess: (pkg) => {
      void qc.invalidateQueries({ queryKey: ['model-packages', wsId] });
      onImported(pkg);
    },
  });

  const onFile = (f: File | null) => {
    setFile(f);
    if (!f) return;
    if (!name.trim()) setName(f.name.replace(/\.(tar\.gz|tgz|[^.]+)$/i, ''));
    if (!flavor) setFlavor(flavorFromFilename(f.name));
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('pkg.importDialog.title')}
      description={t('pkg.importDialog.description')}
      size="lg"
    >
      <form
        className="space-y-4"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          setTried(true);
          if (valid && !send.isPending) send.mutate();
        }}
      >
        <div>
          <div className="flex items-center gap-1">
            <label className="field" htmlFor="pkg-file">
              {t('pkg.importDialog.file')}
            </label>
            <HelpTip id="training.importModel" className="mb-1.5" />
          </div>
          <input
            id="pkg-file"
            type="file"
            className="input"
            onChange={(e) => onFile(e.target.files?.[0] ?? null)}
          />
          <p className="hint mt-1">
            {file ? `${file.name} (${formatBytes(file.size)})` : t('pkg.importDialog.fileHint')}
          </p>
          {shown('file') ? <p className="error">{shown('file')}</p> : null}
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <HelpLabel htmlFor="pkg-name" help="training.trnPkgName">
              {t('pkg.importDialog.name')}
            </HelpLabel>
            <input
              id="pkg-name"
              className="input"
              value={name}
              maxLength={128}
              placeholder={t('pkg.importDialog.namePlaceholder')}
              onChange={(e) => setName(e.target.value)}
            />
            {shown('name') ? <p className="error">{shown('name')}</p> : null}
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label className="field" htmlFor="pkg-flavor">
                {t('pkg.importDialog.flavor')}
              </label>
              <HelpTip id="training.flavor" className="mb-1.5" />
            </div>
            <select
              id="pkg-flavor"
              className="input"
              value={flavor}
              onChange={(e) => setFlavor(e.target.value as PackageFlavor | '')}
            >
              <option value="">{t('pkg.importDialog.flavorAuto')}</option>
              {PACKAGE_FLAVORS.map((f) => (
                <option key={f} value={f}>
                  {t(`pkg.flavors.${f}`)}
                </option>
              ))}
            </select>
          </div>
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label className="field" htmlFor="pkg-signature">
              {t('pkg.importDialog.signature')}
            </label>
            <HelpTip id="training.signature" className="mb-1.5" />
          </div>
          <textarea
            id="pkg-signature"
            className="input min-h-[5rem] font-mono text-xs"
            value={signature}
            spellCheck={false}
            placeholder={t('pkg.importDialog.signaturePlaceholder')}
            onChange={(e) => setSignature(e.target.value)}
          />
          {shown('signature') ? <p className="error">{shown('signature')}</p> : null}
        </div>
        <div className="flex flex-col gap-2 text-sm text-ink-800 dark:text-ink-100">
          <div>
            <HelpLabel htmlFor="pkg-env" help="training.environment">
              {t('env.picker.servePick')}
            </HelpLabel>
            <EnvironmentPicker
              wsId={wsId}
              id="pkg-env"
              value={envId}
              onChange={setEnvId}
              emptyLabel={t('env.picker.serveNone')}
            />
          </div>
          <span className="inline-flex items-center gap-1.5"><label className="flex items-center gap-2">
            <input type="checkbox" checked={gpu} onChange={(e) => setGpu(e.target.checked)} />
            {t('pkg.importDialog.gpu')}
          </label><HelpTip id="training.trnPkgGpu" /></span>
          <span className="inline-flex items-center gap-1.5"><label className="flex items-center gap-2">
            <input type="checkbox" checked={register} onChange={(e) => setRegister(e.target.checked)} />
            {t('pkg.importDialog.register')}
          </label><HelpTip id="training.trnPkgRegister" /></span>
        </div>
        <p className="flex items-start gap-2 text-xs text-ink-500 dark:text-ink-400">
          <ShieldCheck size={14} className="mt-0.5 shrink-0" aria-hidden />
          {t('pkg.importDialog.trust')}
        </p>
        {send.error ? <PlanLimitNotice error={send.error} workspaceId={wsId} /> : null}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-ghost" onClick={onClose}>
            {t('pkg.importDialog.cancel')}
          </button>
          <button type="submit" className="btn-primary" disabled={send.isPending}>
            {send.isPending ? t('pkg.importDialog.submitting') : t('pkg.importDialog.submit')}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
