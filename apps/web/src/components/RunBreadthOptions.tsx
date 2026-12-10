/** New-run form extras: custom metrics, neural networks, your own estimators (+ the compute agent they need). */

import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { computeAgentsApi } from '@/api/endpoints';
import { modelBreadthApi } from '@/api/modelBreadth';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';

export interface BreadthChoice {
  planParams: Record<string, unknown>;
  computeAgentId: string | null;
  /** True when the choice needs an agent and none is picked. */
  blocked: boolean;
}

function Check({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <div className="flex items-center gap-2 text-sm">
      <Checkbox checked={checked} onChange={onChange} aria-label={label} />
      <span>{label}</span>
    </div>
  );
}

export function RunBreadthOptions({ wsId, onChange }: { wsId: string; onChange: (c: BreadthChoice) => void }) {
  const { t } = useTranslation('settings');
  const metrics = useQuery({ queryKey: ['model-metrics', wsId], queryFn: () => modelBreadthApi.metrics(wsId), enabled: !!wsId });
  const neural = useQuery({ queryKey: ['neural', wsId], queryFn: () => modelBreadthApi.neural(wsId), enabled: !!wsId });
  const estimators = useQuery({ queryKey: ['custom-estimators', wsId], queryFn: () => modelBreadthApi.estimators(wsId), enabled: !!wsId });
  const agents = useQuery({ queryKey: ['compute-agents', wsId], queryFn: () => computeAgentsApi.list(wsId), enabled: !!wsId });
  const [pickedMetrics, setMetrics] = useState<string[]>([]);
  const [pickedEst, setEst] = useState<string[]>([]);
  const [useNeural, setNeural] = useState(false);
  const [agent, setAgent] = useState('');

  const needsAgent =
    pickedEst.length > 0 || (metrics.data ?? []).some((m) => pickedMetrics.includes(m.id) && m.kind === 'python');
  useEffect(() => {
    const planParams: Record<string, unknown> = {};
    if (pickedMetrics.length) planParams.custom_metrics = pickedMetrics;
    if (useNeural) planParams.neural = true;
    if (pickedEst.length) planParams.custom_estimators = pickedEst;
    onChange({ planParams, computeAgentId: agent || null, blocked: needsAgent && !agent });
  }, [pickedMetrics, pickedEst, useNeural, agent, needsAgent, onChange]);

  const showNeural = !!neural.data?.available;
  const anyMetric = (metrics.data ?? []).length > 0;
  const anyEst = (estimators.data ?? []).length > 0;
  if (!showNeural && !anyMetric && !anyEst) return null;
  const toggle = (list: string[], id: string) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);

  return (
    <fieldset className="space-y-2 rounded-lg border border-ink-200 p-3 dark:border-ink-800">
      <legend className="px-1 text-sm font-medium">{t('breadth.runOptions.title')}</legend>
      {showNeural ? (
        <div className="flex items-center gap-2">
          <Check checked={useNeural} onChange={setNeural} label={t('breadth.runOptions.neural')} />
          <HelpTip id="runs.neural" />
        </div>
      ) : null}
      {anyMetric ? (
        <div>
          <p className="flex items-center gap-1 text-sm">{t('breadth.runOptions.metrics')} <HelpTip id="runs.customMetric" /></p>
          {(metrics.data ?? []).map((m) => (
            <Check key={m.id} checked={pickedMetrics.includes(m.id)} onChange={() => setMetrics(toggle(pickedMetrics, m.id))} label={m.name} />
          ))}
        </div>
      ) : null}
      {anyEst ? (
        <div>
          <p className="flex items-center gap-1 text-sm">{t('breadth.runOptions.estimators')} <HelpTip id="runs.ownEstimator" /></p>
          {(estimators.data ?? []).map((e) => (
            <Check key={e.id} checked={pickedEst.includes(e.id)} onChange={() => setEst(toggle(pickedEst, e.id))} label={e.name} />
          ))}
        </div>
      ) : null}
      {needsAgent || (agents.data ?? []).length > 0 ? (
        <label className="block text-sm">
          {t('breadth.runOptions.agent')}
          <select className="input mt-1" value={agent} onChange={(e) => setAgent(e.target.value)}>
            <option value="">{t('breadth.runOptions.agentNone')}</option>
            {(agents.data ?? []).filter((a) => a.status !== 'revoked').map((a) => (
              <option key={a.id} value={a.id}>{a.name}</option>
            ))}
          </select>
        </label>
      ) : null}
      {needsAgent && !agent ? <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{t('breadth.runOptions.agentNeeded')}</p> : null}
    </fieldset>
  );
}
