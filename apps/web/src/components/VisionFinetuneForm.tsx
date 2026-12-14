/** Fine-tune an image classifier or detector on a compute agent (Settings > Metrics > image models). */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { computeAgentsApi, projectsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { modelBreadthApi } from '@/api/modelBreadth';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';

export function VisionFinetuneForm({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const models = useQuery({ queryKey: ['vision-models', wsId], queryFn: () => modelBreadthApi.visionModels(wsId) });
  const agents = useQuery({ queryKey: ['compute-agents', wsId], queryFn: () => computeAgentsApi.list(wsId) });
  const runs = useQuery({ queryKey: ['vision-finetunes', wsId], queryFn: () => modelBreadthApi.finetunes(wsId), refetchInterval: 10_000 });
  const projects = useQuery({ queryKey: ['projects', wsId], queryFn: () => projectsApi.list(wsId) });
  const [projectId, setProjectId] = useState('');
  const [name, setName] = useState('');
  const [task, setTask] = useState<'classification' | 'detection'>('classification');
  const [base, setBase] = useState('');
  const [bundle, setBundle] = useState('');
  const [agent, setAgent] = useState('');
  const [epochs, setEpochs] = useState(5);
  const options = (models.data ?? []).filter((m) => m.task === task);
  const start = useMutation({
    mutationFn: () =>
      modelBreadthApi.startFinetune(wsId, {
        project_id: projectId || projects.data?.[0]?.id,
        name,
        task,
        base_model: base || options[0]?.slug,
        dataset_bundle_id: bundle,
        agent_id: agent || undefined,
        config: { epochs },
      }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['vision-finetunes', wsId] }),
  });
  return (
    <section className="space-y-3">
      <h3 className="font-medium">{t('breadth.finetune.title')}</h3>
      <form
        className="grid gap-2 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          start.mutate();
        }}
      >
        <input className="input" aria-label={t('breadth.finetune.name')} placeholder={t('breadth.finetune.name')} value={name} onChange={(e) => setName(e.target.value)} />
        <select className="input" aria-label={t('breadth.finetune.project')} value={projectId || projects.data?.[0]?.id || ''} onChange={(e) => setProjectId(e.target.value)}>
          {(projects.data ?? []).map((p) => (
            <option key={p.id} value={p.id}>{p.name}</option>
          ))}
        </select>
        <select className="input" aria-label={t('breadth.finetune.task')} value={task} onChange={(e) => { setTask(e.target.value as typeof task); setBase(''); }}>
          <option value="classification">{t('breadth.vision.task.classification')}</option>
          <option value="detection">{t('breadth.vision.task.detection')}</option>
        </select>
        <label className="text-sm">
          <span className="flex items-center gap-1">{t('breadth.finetune.model')} <HelpTip id="runs.visionLicense" /></span>
          <select className="input mt-1 w-full" value={base || options[0]?.slug || ''} onChange={(e) => setBase(e.target.value)}>
            {options.map((m) => (
              <option key={m.slug} value={m.slug}>{`${m.name} (${m.license})`}</option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          {t('breadth.finetune.epochs')}
          <input className="input mt-1 w-full" type="number" min={1} max={100} value={epochs} onChange={(e) => setEpochs(Number(e.target.value))} />
        </label>
        <label className="text-sm sm:col-span-2">
          {t('breadth.finetune.dataset')}
          <input className="input mt-1 w-full font-mono" value={bundle} onChange={(e) => setBundle(e.target.value)} />
          <span className="text-xs text-ink-500">{t('breadth.finetune.datasetHelp')}</span>
        </label>
        <select className="input" aria-label={t('breadth.runOptions.agent')} value={agent} onChange={(e) => setAgent(e.target.value)}>
          <option value="">{t('breadth.runOptions.agentNone')}</option>
          {(agents.data ?? []).filter((a) => a.status !== 'revoked').map((a) => (
            <option key={a.id} value={a.id}>{a.name}</option>
          ))}
        </select>
        <Button type="submit" disabled={!name || !bundle || start.isPending}>{t('breadth.finetune.start')}</Button>
      </form>
      {start.error ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(start.error)}</p> : null}
      {(runs.data ?? []).length ? (
        <ul className="divide-y divide-ink-200 text-sm dark:divide-ink-800">
          {(runs.data ?? []).map((r) => (
            <li key={r.id} className="py-2"><strong>{r.name}</strong> {r.base_model_name} - {r.status}</li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-ink-500">{t('breadth.finetune.none')}</p>
      )}
    </section>
  );
}
