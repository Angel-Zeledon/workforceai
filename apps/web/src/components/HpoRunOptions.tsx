/** Where a study runs (this server or a compute agent) and whether to train the best settings when it ends. */
import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import { ComputeTargetPicker } from '@/components/ComputeTargetPicker';
import { HelpTip } from '@/components/ui/HelpTip';

export interface HpoRunOptionsProps {
  wsId: string;
  /** Compute agent id, or '' for the server. */
  agentId: string;
  onAgent: (id: string) => void;
  trainBest: boolean;
  onTrainBest: (on: boolean) => void;
  /** Only a model study with one goal can train its best settings. */
  canTrainBest?: boolean;
  /** Only a model study can run on an agent. */
  canUseAgent?: boolean;
}

export function HpoRunOptions({
  wsId,
  agentId,
  onAgent,
  trainBest,
  onTrainBest,
  canTrainBest = true,
  canUseAgent = true,
}: HpoRunOptionsProps) {
  const { t } = useTranslation('hpo');
  const id = useId();
  return (
    <div className="space-y-2">
      {canUseAgent ? (
        <div>
          <ComputeTargetPicker wsId={wsId} value={agentId} onChange={onAgent} />
        </div>
      ) : null}
      {canTrainBest ? (
        <div className="flex items-start gap-2 text-sm">
          <input
            id={id}
            type="checkbox"
            className="mt-1"
            checked={trainBest}
            onChange={(e) => onTrainBest(e.target.checked)}
          />
          <div className="flex items-center gap-1">
            <label htmlFor={id} className="inline-flex flex-wrap items-center gap-1">
              {t('run.trainBest')}
            </label>
            <HelpTip id="runs.hpoTrainBest" />
          </div>
        </div>
      ) : null}
    </div>
  );
}
