import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { Rocket } from 'lucide-react';
import { useTranslation } from 'react-i18next';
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
  initialTab = 'download',
}: {
  runId: string;
  workspaceId: string | null | undefined;
  trials: PanelTrial[];
  defaultTrialId?: string | null;
  initialTab?: TabId;
}) {
  const { t } = useTranslation('deploy');
  const [tab, setTab] = useState<TabId>(initialTab);
  const [chosen, setChosen] = useState<string | null>(null);
  const candidates = selectCandidates(trials);
  const trial =
    candidates.find((c) => c.id === chosen) ?? pickDefaultTrial(trials, defaultTrialId);

  const labelOf = (p: PanelTrial) => p.name ?? p.model_id;

  return (
    <Card
      header={
        <>
          <Rocket className="h-4 w-4 text-accent-600" aria-hidden />
          <span>{t('exportPanel.title')}</span>
        </>
      }
    >
      {!trial ? (
        <p className="text-sm text-ink-500">
          {trials.some((p) => p.is_baseline)
            ? t('exportPanel.baselineOnly')
            : t('exportPanel.noArtifact')}
        </p>
      ) : (
        <div className="space-y-3">
          {candidates.length > 1 && (
            <HelpLabel help="deploy.exportModel" label={t('exportPanel.modelLabel')} className="block max-w-sm text-[12px] font-medium text-ink-600 dark:text-ink-300">
              <Select
                className="mt-1"
                aria-label={t('exportPanel.modelAria')}
                options={candidates.map((c) => ({ value: c.id, label: labelOf(c) }))}
                value={trial.id}
                onChange={setChosen}
              />
            </HelpLabel>
          )}
          <Tabs<TabId>
            aria-label={t('exportPanel.tabsAria')}
            value={tab}
            onChange={setTab}
            tabs={[
              { value: 'download', label: t('exportPanel.tabs.download') },
              { value: 'deploy', label: t('exportPanel.tabs.deploy') },
              { value: 'monitor', label: t('exportPanel.tabs.monitor') },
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
