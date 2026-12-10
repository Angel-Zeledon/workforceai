/** Blueprint and "add as challenger" for one trained model (Trial detail, overview). */

import { Swords } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import { AutodocButtons } from './AutodocButtons';
import { BlueprintView } from './BlueprintView';
import { ChallengerDialog } from './ChallengerDialog';

export interface TrialToolsProps {
  runId: string;
  trialId: string;
  workspaceId: string | null;
  /** Writers may promote and add challengers. */
  canEdit: boolean;
  /** Only yes/no and number models can be served as challengers of a live endpoint. */
  canChallenge: boolean;
  /** Algorithm id, used in the names of the downloaded files. */
  modelId?: string;
}

export function TrialTools({ runId, trialId, workspaceId, canEdit, canChallenge, modelId = 'model' }: TrialToolsProps) {
  const { t } = useTranslation('automl');
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-3" data-testid="automl-trial-tools">
      {canChallenge && canEdit && workspaceId && (
        <div className="flex items-center gap-2">
          <Button icon={Swords} onClick={() => setOpen(true)}>
            {t('challenger.open')}
          </Button>
        </div>
      )}
      <AutodocButtons runId={runId} trialId={trialId} modelId={modelId} />
      <BlueprintView runId={runId} trialId={trialId} />
      {open && workspaceId && (
        <ChallengerDialog runId={runId} trialId={trialId} workspaceId={workspaceId} onClose={() => setOpen(false)} />
      )}
    </div>
  );
}
