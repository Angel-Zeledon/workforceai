/**
 * "Import model": upload a model trained elsewhere, read the sandbox's check,
 * fix task / columns / classes if needed, register it, then deploy it.
 */
import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { AlertTriangle, ShieldAlert } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { errorMessage } from '@/api/client';
import { registryApi } from '@/api/endpoints';
import {
  modelUploadsApi,
  splitList,
  type ModelTask,
  type ModelUpload,
  type ModelUploadDetails,
  type ModelUploadWarning,
  type RegisteredUpload,
} from '@/api/modelUploads';

const PICKLE_EXT = ['.pkl', '.pickle', '.joblib', '.sav'];

function isPickleName(name: string): boolean {
  const lower = name.toLowerCase();
  return PICKLE_EXT.some((e) => lower.endsWith(e));
}

function slugOf(name: string): string {
  const s = name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60);
  return s.length >= 3 ? s : `model-${s || 'import'}`;
}

function details(task: string, columns: string, classes: string): ModelUploadDetails {
  const out: ModelUploadDetails = {};
  if (task === 'classification' || task === 'regression') out.task = task;
  const cols = splitList(columns);
  if (cols.length) out.columns = cols;
  const cls = splitList(classes);
  if (cls.length) out.classes = cls;
  return out;
}

export function ImportModelDialog({
  wsId,
  projectId,
  open,
  onClose,
}: {
  wsId: string;
  projectId?: string | null;
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation('models');
  const qc = useQueryClient();
  const ids = { file: useId(), sample: useId(), task: useId(), cols: useId(), classes: useId(), name: useId(), slug: useId() };
  const [file, setFile] = useState<File | null>(null);
  const [sample, setSample] = useState<File | null>(null);
  const [task, setTask] = useState('');
  const [columns, setColumns] = useState('');
  const [classes, setClasses] = useState('');
  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [upload, setUpload] = useState<ModelUpload | null>(null);
  const [registered, setRegistered] = useState<RegisteredUpload | null>(null);

  const options = useQuery({
    queryKey: ['model-upload-options', wsId],
    queryFn: () => modelUploadsApi.options(wsId),
    enabled: open && !!wsId,
  });

  // Auto-fill the editable details from what the check found.
  useEffect(() => {
    const rep = upload?.report;
    if (!rep) return;
    if (rep.task) setTask(rep.task);
    if (rep.columns?.length) setColumns(rep.columns.join(', '));
    if (rep.classes?.length) setClasses(rep.classes.map(String).join(', '));
  }, [upload]);

  const reset = () => {
    setFile(null);
    setSample(null);
    setTask('');
    setColumns('');
    setClasses('');
    setName('');
    setSlug('');
    setUpload(null);
    setRegistered(null);
    check.reset();
    register.reset();
    deploy.reset();
  };
  const close = () => {
    reset();
    onClose();
  };

  const check = useMutation({
    mutationFn: () => modelUploadsApi.create(wsId, file as File, sample, details(task, columns, classes)),
    onSuccess: (u) => {
      setUpload(u);
      const base = (file?.name ?? 'model').replace(/\.[^.]+$/, '');
      setName((n) => n || base);
      qc.invalidateQueries({ queryKey: ['model-upload-options', wsId] });
    },
  });
  const recheck = useMutation({
    mutationFn: () => modelUploadsApi.check((upload as ModelUpload).id, details(task, columns, classes)),
    onSuccess: (u) => setUpload(u),
  });
  const register = useMutation({
    mutationFn: () =>
      modelUploadsApi.register((upload as ModelUpload).id, {
        name: name.trim(),
        project_id: projectId ?? undefined,
        ...details(task, columns, classes),
      }),
    onSuccess: (r) => {
      setRegistered(r);
      setSlug(slugOf(name));
      qc.invalidateQueries({ queryKey: ['registered-models', wsId] });
    },
  });
  const deploy = useMutation({
    mutationFn: () =>
      registryApi.deploy((registered as RegisteredUpload).registered_model_id, (registered as RegisteredUpload).registered_model_version_id, {
        endpoint_slug: slug.trim(),
        auth_mode: 'workspace',
      }),
  });

  const opts = options.data;
  const picked = file?.name ?? '';
  const pickle = isPickleName(picked);
  const pickleBlocked = pickle && !!opts && !opts.can_upload_executable;
  const mb = opts ? Math.max(1, Math.round(opts.max_bytes / (1024 * 1024))) : null;
  const rep = upload?.report;
  const warnings: ModelUploadWarning[] = rep?.warnings ?? [];
  const mismatches = warnings.filter((w) => w.code === 'version_mismatch');
  const warnText = (w: ModelUploadWarning) =>
    t(`importModel.warnings.${w.code}` as 'importModel.warnings.sample_zeros', {
      ...w.params,
      defaultValue: w.code,
    } as Record<string, unknown>);
  const busy = check.isPending || recheck.isPending || register.isPending || deploy.isPending;
  const error = check.error ?? recheck.error ?? register.error ?? deploy.error;

  return (
    <Dialog open={open} onClose={close} title={t('importModel.title')} size="lg">
      <div className="space-y-4">
        {!upload && (
          <>
            <p className="text-sm text-ink-600 dark:text-ink-300">{t('importModel.intro')}</p>
            {mb !== null && opts && (
              <p className="text-xs text-ink-500" data-testid="import-limits">
                {opts.per_day > 0
                  ? t('importModel.limits', { mb, used: opts.used_today, max: opts.per_day })
                  : t('importModel.limitsNoDaily', { mb })}
              </p>
            )}
            <div>
              <HelpLabel htmlFor={ids.file} help="deploy.byoFile">
                {t('importModel.fileLabel')}
              </HelpLabel>
              <input
                id={ids.file}
                type="file"
                className="input w-full"
                accept=".onnx,.pkl,.pickle,.joblib,.sav,.json,.ubj,.txt,.cbm"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </div>
            {pickle && (
              <div
                role="alert"
                className="rounded-md border border-amber-400/60 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-600/40 dark:bg-amber-950/30 dark:text-amber-200"
              >
                <p className="flex items-center gap-1 font-medium">
                  <ShieldAlert className="h-4 w-4" aria-hidden />
                  {t('importModel.pickleWarningTitle')}
                  <HelpTip id="deploy.byoPermission" />
                </p>
                <p className="mt-1">{t('importModel.pickleWarningBody')}</p>
                {pickleBlocked && (
                  <p className="mt-1 font-medium">
                    {opts?.pickle_mode === 'off' ? t('importModel.pickleOff') : t('importModel.pickleNotAllowed')}
                  </p>
                )}
              </div>
            )}
            <div>
              <HelpLabel htmlFor={ids.sample} help="deploy.byoSample">
                {t('importModel.sampleLabel')}
              </HelpLabel>
              <input
                id={ids.sample}
                type="file"
                className="input w-full"
                accept=".csv,.json"
                onChange={(e) => setSample(e.target.files?.[0] ?? null)}
              />
            </div>
          </>
        )}

        {upload && rep && (
          <section aria-label={t('importModel.reportTitle')} className="space-y-3">
            <p className="font-medium text-success-700 dark:text-success-400">{t('importModel.reportTitle')}</p>
            <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-1 text-sm">
              <dt><WithHelp id="deploy.byoFormat">{t('importModel.format')}</WithHelp></dt>
              <dd>{t(`importModel.formats.${upload.format}` as 'importModel.formats.onnx')}</dd>
              <dt><WithHelp id="deploy.byoFramework">{t('importModel.framework')}</WithHelp></dt>
              <dd>
                {rep.framework} {rep.estimator ? <span className="text-ink-500">· {rep.estimator}</span> : null}
              </dd>
              <dt><WithHelp id="deploy.byoSandbox">{t('importModel.sandbox')}</WithHelp></dt>
              <dd>{t('importModel.sandboxValue')}</dd>
              <dt><WithHelp id="deploy.byoOnnx">{t('importModel.onnxLabel')}</WithHelp></dt>
              <dd>{t(`importModel.onnx.${rep.onnx?.status ?? 'skipped'}` as 'importModel.onnx.skipped', { defaultValue: rep.onnx?.status })}</dd>
              <dt><WithHelp id="deploy.byoServedAs">{t('importModel.servedAs')}</WithHelp></dt>
              <dd data-testid="served-as">{t(`importModel.served.${rep.served_format ?? 'original'}` as 'importModel.served.onnx')}</dd>
              <dt><WithHelp id="deploy.byoVersionMismatch">{t('importModel.versionsLabel')}</WithHelp></dt>
              <dd>
                {mismatches.length === 0
                  ? t('importModel.noVersionMismatch')
                  : mismatches.map((w) => (
                      <span key={String(w.params.library)} className="block">
                        {t('importModel.versionLine', { library: String(w.params.library ?? ''), file: String(w.params.file ?? ''), installed: String(w.params.installed ?? '') })}
                      </span>
                    ))}
              </dd>
            </dl>
            {rep.sample?.pred && rep.sample.pred.length > 0 && (
              <p className="text-sm">
                <span className="text-ink-500">{t('importModel.samplePreds')}: </span>
                <code>{rep.sample.pred.map(String).join(', ')}</code>
              </p>
            )}
            {warnings.length > 0 && (
              <div>
                <p className="text-sm font-medium">
                  <WithHelp id="deploy.byoWarnings">{t('importModel.warningsLabel')}</WithHelp>
                </p>
                <ul className="mt-1 space-y-1 text-sm">
                  {warnings.map((w, i) => (
                    <li key={`${w.code}-${i}`} className="flex gap-1">
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" aria-hidden />
                      <span>{warnText(w)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        )}

        {!registered && (
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <HelpLabel htmlFor={ids.task} help="deploy.byoTask">
                {t('importModel.taskLabel')}
              </HelpLabel>
              <select id={ids.task} className="input w-full" value={task} onChange={(e) => setTask(e.target.value)}>
                <option value="">{t('importModel.taskAuto')}</option>
                {(['classification', 'regression'] as ModelTask[]).map((k) => (
                  <option key={k} value={k}>
                    {t(`importModel.task.${k}`)}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <HelpLabel htmlFor={ids.classes} help="deploy.byoClasses">
                {t('importModel.classesLabel')}
              </HelpLabel>
              <input
                id={ids.classes}
                className="input w-full"
                value={classes}
                placeholder={t('importModel.classesPlaceholder')}
                onChange={(e) => setClasses(e.target.value)}
              />
            </div>
            <div className="sm:col-span-2">
              <HelpLabel htmlFor={ids.cols} help="deploy.byoSchema">
                {t('importModel.columnsLabel')}
              </HelpLabel>
              <input
                id={ids.cols}
                className="input w-full"
                value={columns}
                placeholder={t('importModel.columnsPlaceholder')}
                onChange={(e) => setColumns(e.target.value)}
              />
            </div>
          </div>
        )}

        {upload && !registered && (
          <div>
            <HelpLabel htmlFor={ids.name} help="runs.registry">
              {t('importModel.nameLabel')}
            </HelpLabel>
            <input
              id={ids.name}
              className="input w-full"
              value={name}
              placeholder={t('importModel.namePlaceholder')}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
        )}

        {registered && (
          <div className="space-y-3">
            <p className="text-sm">
              {t('importModel.registered', { version: registered.version })}{' '}
              <Link className="text-accent-700 hover:underline dark:text-accent-300" to={`/workspaces/${wsId}/models/${registered.registered_model_id}`}>
                {t('importModel.openModel')}
              </Link>
            </p>
            {!deploy.data && (
              <div>
                <HelpLabel htmlFor={ids.slug} help="deploy.endpoint">
                  {t('importModel.slugLabel')}
                </HelpLabel>
                <input id={ids.slug} className="input w-full" value={slug} onChange={(e) => setSlug(e.target.value)} />
              </div>
            )}
            {deploy.data && (
              <p className="text-sm text-success-700 dark:text-success-400">
                {t('importModel.deployed')}{' '}
                <Link className="text-accent-700 hover:underline dark:text-accent-300" to={`/deployments/${deploy.data.id}`}>
                  {t('importModel.openDeployment')}
                </Link>
              </p>
            )}
          </div>
        )}

        {error ? (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(error)}
          </p>
        ) : null}

        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn-secondary" onClick={close}>
            {t('actions.cancel', { ns: 'common' })}
          </button>
          {!upload && (
            <button
              type="button"
              className="btn-primary"
              disabled={!file || pickleBlocked || busy}
              onClick={() => check.mutate()}
            >
              {check.isPending ? t('importModel.checking') : t('importModel.check')}
            </button>
          )}
          {upload && !registered && (
            <>
              <button type="button" className="btn-secondary" disabled={busy} onClick={() => recheck.mutate()}>
                {t('importModel.recheck')}
              </button>
              <button
                type="button"
                className="btn-primary"
                disabled={!name.trim() || busy}
                onClick={() => register.mutate()}
              >
                {register.isPending ? t('importModel.registering') : t('importModel.register')}
              </button>
            </>
          )}
          {registered && !deploy.data && (
            <button
              type="button"
              className="btn-primary"
              disabled={slug.trim().length < 3 || busy}
              onClick={() => deploy.mutate()}
            >
              {deploy.isPending ? t('importModel.deploying') : t('importModel.deploy')}
            </button>
          )}
        </div>
      </div>
    </Dialog>
  );
}
