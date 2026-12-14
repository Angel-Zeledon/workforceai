/**
 * Fine-tune an image classifier or an object detector in four steps: base
 * model (with its licence, checked), the images (an uploaded archive), the
 * settings (ranges come from the server) and a review. It starts a training
 * job on a compute agent; the list underneath follows each one.
 */
import { useState, type ChangeEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ExternalLink } from 'lucide-react';
import { computeAgentsApi, projectsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { modelBreadthApi, type VisionFinetune } from '@/api/modelBreadth';
import { MAX_CODE_BUNDLE_BYTES, trainingCodeApi } from '@/api/training';
import { HelpField } from '@/components/HelpField';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip, WithHelp, type HelpId } from '@/components/ui/HelpTip';
import { formatBytes } from '@/i18n/format';
import { VisionFinetuneList } from './VisionFinetuneList';
import {
  HYPER_KEYS,
  INITIAL,
  STEPS,
  buildBody,
  modelsFor,
  pickedModel,
  stepProblem,
  type HyperKey,
  type Step,
  type VisionTask,
  type WizardState,
} from './visionft.helpers';

const HYPER_HELP: Record<HyperKey, HelpId> = {
  epochs: 'runs.visionEpochs',
  batch_size: 'runs.visionBatch',
  image_size: 'runs.visionImageSize',
  learning_rate: 'runs.visionLearningRate',
  val_fraction: 'runs.visionValFraction',
  seed: 'runs.visionSeed',
};

export function VisionFinetuneWizard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const catalog = useQuery({ queryKey: ['vision-catalog', wsId], queryFn: () => modelBreadthApi.visionCatalog(wsId) });
  const agents = useQuery({ queryKey: ['compute-agents', wsId], queryFn: () => computeAgentsApi.list(wsId) });
  const projects = useQuery({ queryKey: ['projects', wsId], queryFn: () => projectsApi.list(wsId) });
  const [s, setS] = useState<WizardState>(INITIAL);
  const [step, setStep] = useState<Step>('model');
  const [tried, setTried] = useState(false);
  const [started, setStarted] = useState<{ f: VisionFinetune; projectId: string } | null>(null);
  const [fileError, setFileError] = useState<'big' | null>(null);
  const set = (patch: Partial<WizardState>) => setS((p) => ({ ...p, ...patch }));

  const c = catalog.data;
  const model = pickedModel(c, s);
  const projectId = s.projectId || projects.data?.[0]?.id || '';
  const state: WizardState = { ...s, projectId, baseModel: model?.slug ?? '' };
  const problem = stepProblem(step, state, c);
  const idx = STEPS.indexOf(step);

  const upload = useMutation({
    mutationFn: (file: File) => trainingCodeApi.upload(wsId, file),
    onSuccess: (b) => set({ bundleId: b.id, bundleName: `${b.filename} (${formatBytes(b.size_bytes)})` }),
  });
  const start = useMutation({
    mutationFn: () => modelBreadthApi.startFinetune(wsId, buildBody(state, c)),
    onSuccess: (f) => {
      setStarted({ f, projectId });
      setS(INITIAL);
      setStep('model');
      setTried(false);
      void qc.invalidateQueries({ queryKey: ['vision-finetunes', wsId] });
    },
  });

  function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > MAX_CODE_BUNDLE_BYTES) {
      setFileError('big');
      return;
    }
    setFileError(null);
    upload.mutate(file);
  }

  function next() {
    if (problem) {
      setTried(true);
      return;
    }
    setTried(false);
    setStep(STEPS[Math.min(idx + 1, STEPS.length - 1)]!);
  }

  const ranges = c?.hyperparameters[s.task] ?? {};
  const liveAgents = (agents.data ?? []).filter((a) => a.status !== 'revoked');

  return (
    <section className="space-y-4" aria-labelledby="vft-title">
      <div>
        <h3 id="vft-title" className="flex items-center gap-1 font-medium">
          <WithHelp id="runs.visionFinetune">{t('breadth.finetune.title')}</WithHelp>
        </h3>
        <p className="text-sm text-ink-600 dark:text-ink-400">{t('breadth.finetune.lead')}</p>
      </div>

      {started ? (
        <p role="status" className="rounded-lg border border-success-200 bg-success-50 px-3 py-2 text-sm text-success-800 dark:border-success-900 dark:bg-success-950/30 dark:text-success-200">
          {t('breadth.finetune.started', { name: started.f.name })}{' '}
          {started.f.training_job_id ? (
            <Link
              className="underline"
              to={`/workspaces/${wsId}/projects/${started.projectId}/training-jobs/${started.f.training_job_id}`}
            >
              {t('breadth.finetune.openJob')}
            </Link>
          ) : null}
        </p>
      ) : null}

      <ol className="flex flex-wrap gap-2 text-xs" aria-label={t('breadth.finetune.stepsAria')}>
        {STEPS.map((k, i) => (
          <li
            key={k}
            aria-current={k === step ? 'step' : undefined}
            className={`rounded-full px-2.5 py-1 ${k === step ? 'bg-accent-600 text-white' : i < idx ? 'bg-ink-100 text-ink-700 dark:bg-ink-800 dark:text-ink-200' : 'text-ink-500'}`}
          >
            {i + 1}. {t(`breadth.finetune.step.${k}`)}
          </li>
        ))}
      </ol>

      {catalog.isError ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(catalog.error)}</p> : null}

      {step === 'model' && c ? (
        <fieldset className="space-y-3">
          <legend className="sr-only">{t('breadth.finetune.step.model')}</legend>
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <span className="flex items-center gap-1">{t('breadth.finetune.task')} <HelpTip id="runs.visionTask" /></span>
            {(['classification', 'detection'] as VisionTask[]).map((k) => (
              <label key={k} className="flex items-center gap-1.5">
                <input
                  type="radio"
                  name="vft-task"
                  checked={s.task === k}
                  onChange={() => set({ task: k, baseModel: '', acceptTerms: false, hyper: {} })}
                />
                {t(`breadth.vision.task.${k}`)}
              </label>
            ))}
          </div>
          <div className="space-y-2">
            {modelsFor(c, s.task).map((m) => (
              <label key={m.slug} className="flex cursor-pointer items-start gap-2 rounded-lg border border-ink-200 p-3 text-sm dark:border-ink-800">
                <input
                  type="radio"
                  name="vft-model"
                  className="mt-1"
                  checked={model?.slug === m.slug}
                  onChange={() => set({ baseModel: m.slug, acceptTerms: false })}
                />
                <span className="min-w-0 space-y-0.5">
                  <span className="block font-medium" data-i18n-ignore>{m.name}</span>
                  <span className="block text-xs text-ink-600 dark:text-ink-300">
                    {m.params_m != null ? t('breadth.finetune.params', { value: m.params_m }) : null}
                    {m.vram_gb != null ? ` · ${t('breadth.finetune.vram', { value: m.vram_gb })}` : null}
                    {m.weights === 'scratch' ? ` · ${t('breadth.finetune.scratch')}` : ''}
                  </span>
                  <span className="block text-xs text-ink-600 dark:text-ink-300">
                    {t('breadth.finetune.codeLicense')}: <span data-i18n-ignore>{m.license}</span> · {t('breadth.finetune.weightsLicense')}:{' '}
                    <span data-i18n-ignore>{m.weights_license}</span>{' '}
                    <span className={m.requires_ack ? 'pill-warn' : 'pill-success'}>
                      {m.requires_ack ? t('breadth.vision.conditions') : t('breadth.vision.permissive')}
                    </span>{' '}
                    <a className="inline-flex items-center gap-0.5 text-accent-700 hover:underline dark:text-accent-300" href={m.license_url} target="_blank" rel="noopener noreferrer">
                      {t('breadth.finetune.licenseLink')} <ExternalLink className="h-3 w-3" aria-hidden />
                    </a>
                  </span>
                </span>
              </label>
            ))}
          </div>
          <p className="text-xs text-ink-500 dark:text-ink-400">
            {t('breadth.finetune.checkedAt', { date: c.checked_at })} <HelpTip id="runs.visionLicense" />
          </p>
          {model?.requires_ack ? (
            <div className="flex items-start gap-2 text-sm">
              <Checkbox checked={s.acceptTerms} onChange={(v) => set({ acceptTerms: v })} aria-label={t('breadth.finetune.accept')} className="mt-0.5" />
              <span className="flex items-center gap-1">{t('breadth.finetune.accept')} <HelpTip id="runs.visionAck" /></span>
            </div>
          ) : null}
        </fieldset>
      ) : null}

      {step === 'data' ? (
        <fieldset className="space-y-3 text-sm">
          <legend className="font-medium">{t('breadth.finetune.step.data')}</legend>
          <p className="text-ink-600 dark:text-ink-300">
            {s.task === 'classification' ? t('breadth.finetune.layoutClassification') : t('breadth.finetune.layoutDetection')}
          </p>
          <HelpField label={t('breadth.finetune.archive')} help="runs.visionDataset">
            {(id) => (
              <input
                id={id}
                type="file"
                className="block text-sm"
                accept=".zip,.tar.gz,.tgz,application/zip,application/gzip"
                onChange={onFile}
              />
            )}
          </HelpField>
          {upload.isPending ? <p className="text-ink-500">{t('breadth.finetune.uploading')}</p> : null}
          {fileError === 'big' ? (
            <p role="alert" className="text-danger-700 dark:text-danger-400">{t('breadth.finetune.tooBig', { size: formatBytes(MAX_CODE_BUNDLE_BYTES) })}</p>
          ) : null}
          {upload.error ? <p role="alert" className="text-danger-700 dark:text-danger-400">{errorMessage(upload.error)}</p> : null}
          {s.bundleId ? (
            <p className="text-success-700 dark:text-success-400">
              {t('breadth.finetune.uploaded')} <span data-i18n-ignore>{s.bundleName}</span>
            </p>
          ) : null}
        </fieldset>
      ) : null}

      {step === 'options' && c ? (
        <fieldset className="grid gap-3 text-sm sm:grid-cols-2">
          <legend className="sr-only">{t('breadth.finetune.step.options')}</legend>
          <HelpField label={t('breadth.finetune.name')} help="runs.visionName">
            {(id) => <input id={id} className="input w-full" value={s.name} maxLength={128} onChange={(e) => set({ name: e.target.value })} />}
          </HelpField>
          <HelpField label={t('breadth.finetune.project')} help="runs.visionProject">
            {(id) => (
              <select id={id} className="input w-full" value={projectId} onChange={(e) => set({ projectId: e.target.value })}>
                {(projects.data ?? []).map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            )}
          </HelpField>
          {HYPER_KEYS.map((k) => {
            const r = ranges[k];
            return (
              <HelpField
                key={k}
                label={t(`breadth.finetune.hyper.${k}`)}
                help={HYPER_HELP[k]}
                hint={r ? t('breadth.finetune.range', { min: r.min, max: r.max }) : undefined}
              >
                {(id) => (
                  <input
                    id={id}
                    className="input w-full font-mono"
                    inputMode="decimal"
                    value={s.hyper[k] ?? ''}
                    placeholder={r ? String(r.default) : ''}
                    onChange={(e) => set({ hyper: { ...s.hyper, [k]: e.target.value } })}
                  />
                )}
              </HelpField>
            );
          })}
          <div className="flex items-center gap-2">
            <Checkbox checked={s.useGpu} onChange={(v) => set({ useGpu: v })} aria-label={t('breadth.finetune.useGpu')} />
            <span>{t('breadth.finetune.useGpu')}</span>
            <HelpTip id="runs.visionGpu" />
          </div>
          <HelpField label={t('breadth.runOptions.agent')} help="runs.visionAgent">
            {(id) => (
              <select id={id} className="input w-full" value={s.agentId} onChange={(e) => set({ agentId: e.target.value })}>
                <option value="">{t('breadth.finetune.anyAgent')}</option>
                {liveAgents.map((a) => (
                  <option key={a.id} value={a.id}>{a.name}</option>
                ))}
              </select>
            )}
          </HelpField>
          <HelpField label={t('breadth.finetune.register')} help="runs.visionRegister">
            {(id) => <input id={id} className="input w-full" value={s.registerName} maxLength={128} onChange={(e) => set({ registerName: e.target.value })} />}
          </HelpField>
          <HelpField label={t('breadth.finetune.timeout')} help="runs.visionTimeout">
            {(id) => <input id={id} className="input w-full" inputMode="numeric" value={s.timeoutMinutes} placeholder="60" onChange={(e) => set({ timeoutMinutes: e.target.value })} />}
          </HelpField>
        </fieldset>
      ) : null}

      {step === 'review' ? (
        <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[10rem_1fr]" data-testid="finetune-review">
          <dt className="text-ink-500">{t('breadth.finetune.task')}</dt>
          <dd>{t(`breadth.vision.task.${s.task}`)}</dd>
          <dt className="text-ink-500">{t('breadth.finetune.model')}</dt>
          <dd data-i18n-ignore>{model ? `${model.name} (${model.license})` : '—'}</dd>
          <dt className="text-ink-500">{t('breadth.finetune.archive')}</dt>
          <dd data-i18n-ignore>{s.bundleName}</dd>
          <dt className="text-ink-500">{t('breadth.finetune.name')}</dt>
          <dd data-i18n-ignore>{s.name}</dd>
          {HYPER_KEYS.filter((k) => (s.hyper[k] ?? '').trim() !== '').map((k) => (
            <div key={k} className="contents">
              <dt className="text-ink-500">{t(`breadth.finetune.hyper.${k}`)}</dt>
              <dd className="font-mono">{s.hyper[k]}</dd>
            </div>
          ))}
          <dt className="text-ink-500">{t('breadth.finetune.useGpu')}</dt>
          <dd>{s.useGpu ? t('breadth.finetune.yes') : t('breadth.finetune.no')}</dd>
        </dl>
      ) : null}

      {tried && problem ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{t(`breadth.finetune.problem.${problem}`)}</p> : null}
      {start.error ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(start.error)}</p> : null}

      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => setStep(STEPS[Math.max(idx - 1, 0)]!)} disabled={idx === 0}>{t('breadth.finetune.back')}</Button>
        {step !== 'review' ? (
          <Button variant="primary" onClick={next}>{t('breadth.finetune.next')}</Button>
        ) : (
          <Button variant="primary" onClick={() => start.mutate()} disabled={start.isPending}>
            {start.isPending ? t('breadth.finetune.starting') : t('breadth.finetune.start')}
          </Button>
        )}
      </div>

      <div className="pt-2">
        <h4 className="mb-1 text-sm font-medium">{t('breadth.finetune.runs')}</h4>
        <VisionFinetuneList wsId={wsId} />
      </div>
    </section>
  );
}
