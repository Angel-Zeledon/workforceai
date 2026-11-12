import { useState } from 'react';
import { Rocket } from 'lucide-react';
import { Card } from '@/components/ui/Card';
import { Select } from '@/components/ui/Select';
import { Tabs } from '@/components/ui/Tabs';
import { DeployAnywhereTab } from './DeployAnywhereTab';
import { DownloadTab } from './DownloadTab';
import { MonitorTab } from './MonitorTab';
import { pickDefaultTrial, selectCandidates } from './deployExport.helpers';
import type { PanelTrial } from './deployExport.helpers';

type TabId = 'download' | 'deploy' | 'monitor';

/**
 * Every way of using a trained model in one place: download it, get a
 * deployment kit, deploy on this server, or register an external
 * deployment for monitoring. Baseline trials are never offered.
 */
export function DeployExportPanel({
  runId,
  workspaceId,
  trials,
  defaultTrialId,
}: {
  runId: string;
  workspaceId: string | null | undefined;
  trials: PanelTrial[];
  defaultTrialId?: string | null;
}) {
  const [tab, setTab] = useState<TabId>('download');
  const [chosen, setChosen] = useState<string | null>(null);
  const candidates = selectCandidates(trials);
  const trial =
    candidates.find((t) => t.id === chosen) ?? pickDefaultTrial(trials, defaultTrialId);

  const labelOf = (t: PanelTrial) => t.name ?? t.model_id;

  return (
    <Card
      header={
        <>
          <Rocket className="h-4 w-4 text-accent-600" aria-hidden />
          <span>Deploy &amp; export</span>
        </>
      }
    >
      {!trial ? (
        <p className="text-sm text-ink-500">
          {trials.some((t) => t.is_baseline)
            ? 'Baseline models are reference points only and cannot be exported or deployed.'
            : 'No stored model is available to export yet (the trial has no artifact or has not succeeded).'}
        </p>
      ) : (
        <div className="space-y-3">
          {candidates.length > 1 && (
            <label className="block max-w-sm text-[12px] font-medium text-ink-600 dark:text-ink-300">
              Model
              <Select
                className="mt-1"
                aria-label="Model to export"
                options={candidates.map((t) => ({ value: t.id, label: labelOf(t) }))}
                value={trial.id}
                onChange={setChosen}
              />
            </label>
          )}
          <Tabs<TabId>
            aria-label="Deploy and export"
            value={tab}
            onChange={setTab}
            tabs={[
              { value: 'download', label: 'Download' },
              { value: 'deploy', label: 'Deploy anywhere' },
              { value: 'monitor', label: 'Monitor it' },
            ]}
          >
            {tab === 'download' && (
              <DownloadTab runId={runId} trialId={trial.id} modelId={trial.model_id} />
            )}
            {tab === 'deploy' && (
              <DeployAnywhereTab
                runId={runId}
                trialId={trial.id}
                modelId={trial.model_id}
                displayName={labelOf(trial)}
              />
            )}
            {tab === 'monitor' && (
              <MonitorTab
                key={trial.id}
                workspaceId={workspaceId ?? null}
                trialId={trial.id}
                defaultName={labelOf(trial)}
              />
            )}
          </Tabs>
        </div>
      )}
    </Card>
  );
}
