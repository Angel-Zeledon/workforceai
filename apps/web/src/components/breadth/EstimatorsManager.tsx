/**
 * Your own estimators (Settings > Metrics): register a scikit-learn compatible
 * class by its `package.module:ClassName`, then check it on a compute agent.
 * The API server never imports your code; it only runs on the agent.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { computeAgentsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { modelBreadthApi, type CustomEstimator } from '@/api/modelBreadth';
import { HelpField } from '@/components/HelpField';
import { EnvironmentPicker } from '@/components/training/EnvironmentPicker';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { EMPTY, buildEstimator, estimatorProblem, type EstimatorForm } from './estimators.helpers';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

function Check({ e, wsId }: { e: CustomEstimator; wsId: string }) {
  const { t } = useTranslation('settings');
  const agents = useQuery({ queryKey: ['compute-agents', wsId], queryFn: () => computeAgentsApi.list(wsId) });
  const [agent, setAgent] = useState('');
  const check = useMutation({ mutationFn: () => modelBreadthApi.checkEstimator(e.id, agent ? { agent_id: agent } : {}) });
  const live = (agents.data ?? []).filter((a) => a.status !== 'revoked');
  return (
    <div className="mt-1 flex flex-wrap items-center gap-2">
      <select className="input text-xs" aria-label={t('breadth.estimators.checkAgent', { name: e.name })} value={agent} onChange={(ev) => setAgent(ev.target.value)}>
        <option value="">{t('breadth.finetune.anyAgent')}</option>
        {live.map((a) => (
          <option key={a.id} value={a.id}>{a.name}</option>
        ))}
      </select>
      <Button onClick={() => check.mutate()} disabled={check.isPending}>{t('breadth.estimators.check', { name: e.name })}</Button>
      <HelpTip id="runs.estimatorCheck" />
      {check.data ? <span role="status" className="text-xs text-ink-600 dark:text-ink-300">{t('breadth.estimators.checkQueued')}</span> : null}
      {check.error ? <span role="alert" className="text-xs text-danger-700 dark:text-danger-400">{errorMessage(check.error)}</span> : null}
    </div>
  );
}

export function EstimatorsManager({ wsId }: { wsId: string }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ['custom-estimators', wsId], queryFn: () => modelBreadthApi.estimators(wsId) });
  const [f, setF] = useState<EstimatorForm>(EMPTY);
  const [tried, setTried] = useState(false);
  const problem = estimatorProblem(f);
  const refresh = () => void qc.invalidateQueries({ queryKey: ['custom-estimators', wsId] });
  const create = useMutation({
    mutationFn: () => modelBreadthApi.createEstimator(wsId, buildEstimator(f)),
    onSuccess: () => {
      setF(EMPTY);
      setTried(false);
      refresh();
    },
  });
  const archive = useMutation({ mutationFn: (id: string) => modelBreadthApi.archiveEstimator(id), onSuccess: refresh });
  const set = (patch: Partial<EstimatorForm>) => setF((p) => ({ ...p, ...patch }));

  return (
    <>
      {dialog}
    <div className="space-y-3">
      <h3 className="flex items-center gap-1 font-medium">
        {t('breadth.estimators.title')} <HelpTip id="runs.ownEstimator" />
      </h3>
      <p className="text-sm text-ink-600 dark:text-ink-400">{t('breadth.estimators.help')}</p>
      {list.data?.length ? (
        <ul className="divide-y divide-ink-200 text-sm dark:divide-ink-800">
          {list.data.map((e) => (
            <li key={e.id} className="py-2">
              <div className="flex flex-wrap items-center gap-2">
                <strong>{e.display_name ?? e.name}</strong>
                <code className="text-xs" data-i18n-ignore>{e.entrypoint}</code>
                <span className="text-xs text-ink-500">{t(`breadth.vision.task.${e.task as 'classification'}`)}</span>
                {e.last_check?.ok === true ? <span className="pill-success">{t('breadth.estimators.checkOk')}</span> : null}
                {e.last_check?.ok === false ? <span className="pill-danger">{t('breadth.estimators.checkFailed')}</span> : null}
                <Button variant="ghost" onClick={() => ask({ kind: 'archive', name: e.name, onConfirm: () => archive.mutate(e.id) })} disabled={archive.isPending}>{t('breadth.metrics.archive')}</Button>
              </div>
              {e.last_check?.ok === false && e.last_check.error ? (
                <p className="text-xs text-danger-700 dark:text-danger-400" data-i18n-ignore>{e.last_check.error}</p>
              ) : null}
              <Check e={e} wsId={wsId} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-ink-500">{t('breadth.estimators.empty')}</p>
      )}

      <form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(ev) => {
          ev.preventDefault();
          if (problem) {
            setTried(true);
            return;
          }
          create.mutate();
        }}
      >
        <HelpField label={t('breadth.estimators.name')} help="runs.estimatorName">
          {(id) => <input id={id} className="input w-full font-mono" value={f.name} maxLength={32} onChange={(e) => set({ name: e.target.value })} />}
        </HelpField>
        <HelpField label={t('breadth.estimators.displayName')} help="runs.estimatorDisplay">
          {(id) => <input id={id} className="input w-full" value={f.displayName} maxLength={80} onChange={(e) => set({ displayName: e.target.value })} />}
        </HelpField>
        <HelpField label={t('breadth.estimators.task')} help="runs.estimatorTask">
          {(id) => (
            <select id={id} className="input w-full" value={f.task} onChange={(e) => set({ task: e.target.value as EstimatorForm['task'] })}>
              <option value="classification">{t('breadth.vision.task.classification')}</option>
              <option value="regression">{t('breadth.estimators.regression')}</option>
            </select>
          )}
        </HelpField>
        <HelpField label={t('breadth.estimators.entrypoint')} help="runs.estimatorEntry">
          {(id) => <input id={id} className="input w-full font-mono" placeholder="mypackage.models:MyForest" value={f.entrypoint} onChange={(e) => set({ entrypoint: e.target.value })} />}
        </HelpField>
        <HelpField label={t('breadth.estimators.environment')} help="runs.estimatorEnv">
          {(id) => <EnvironmentPicker wsId={wsId} id={id} value={f.environmentId} onChange={(v) => set({ environmentId: v })} emptyLabel={t('breadth.estimators.noEnvironment')} />}
        </HelpField>
        <HelpField label={t('breadth.estimators.params')} help="runs.estimatorParams">
          {(id) => <input id={id} className="input w-full font-mono" placeholder='{"n_estimators": 200}' value={f.params} onChange={(e) => set({ params: e.target.value })} />}
        </HelpField>
        {tried && problem ? (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400 sm:col-span-2">{t(`breadth.estimators.problem.${problem}`)}</p>
        ) : null}
        {create.error ? <ErrorBanner error={create.error} /> : null}
        <div className="sm:col-span-2">
          <Button type="submit" variant="primary" disabled={create.isPending}>{t('breadth.estimators.add')}</Button>
        </div>
      </form>
    </div>
    </>
  );
}
