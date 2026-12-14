/** Dynamic batching: group requests that arrive close together into one model call. */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Layers } from 'lucide-react';
import type { DeploymentServing, DeploymentServingConfigUpdate } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { Switch } from '@/components/ui/Switch';
import { HINT, LABEL, NUM_INPUT, numOrNull } from './servingUi';

export interface BatchingCardProps {
  data: DeploymentServing;
  canWrite: boolean;
  saving: boolean;
  onSave: (body: DeploymentServingConfigUpdate) => void;
}

export function BatchingCard({ data, canWrite, saving, onSave }: BatchingCardProps) {
  const { t } = useTranslation('deploy');
  const b = data.config.batching;
  const [enabled, setEnabled] = useState(b.enabled);
  const [maxRows, setMaxRows] = useState(String(b.max_rows));
  const [windowMs, setWindowMs] = useState(String(b.window_ms));
  const rows = numOrNull(maxRows);
  const wait = numOrNull(windowMs);
  const valid = rows != null && rows >= 1 && wait != null && wait >= 0;
  const dirty = enabled !== b.enabled || rows !== b.max_rows || wait !== b.window_ms;
  const inProcess = data.config.mode === 'in_process';

  return (
    <Card
      header={
        <>
          <Layers className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="deploy.dynamicBatching">{t('serving.batching.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-3">
        <div className="flex items-start gap-2.5">
          <Switch
            checked={enabled}
            disabled={!canWrite}
            onChange={setEnabled}
            aria-label={t('serving.batching.enable')}
          />
          <div>
            <span className="text-[13px] text-ink-800 dark:text-ink-100">{t('serving.batching.enable')}</span>
            <p className={HINT}>{t('serving.batching.hint')}</p>
          </div>
        </div>
        {inProcess && enabled && (
          <p className="text-[12px] text-warn-700 dark:text-warn-500">{t('serving.batching.onlyDedicated')}</p>
        )}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="srv-batch-rows" className={LABEL}>
              {t('serving.batching.maxRows')}
            </label>
              <HelpTip id="deploy.dynamicBatching" />
            </div>
            <input
              id="srv-batch-rows"
              type="number"
              min={1}
              className={NUM_INPUT}
              value={maxRows}
              disabled={!canWrite || !enabled}
              onChange={(e) => setMaxRows(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="srv-batch-window" className={LABEL}>
              {t('serving.batching.windowMs')}
            </label>
              <HelpTip id="deploy.dynamicBatching" />
            </div>
            <input
              id="srv-batch-window"
              type="number"
              min={0}
              className={NUM_INPUT}
              value={windowMs}
              disabled={!canWrite || !enabled}
              onChange={(e) => setWindowMs(e.target.value)}
            />
          </div>
        </div>
        {canWrite && (
          <Button
            variant="primary"
            disabled={!dirty || !valid || saving}
            onClick={() =>
              onSave({ batching: { enabled, max_rows: rows as number, window_ms: wait as number } })
            }
          >
            {saving ? t('serving.saving') : t('serving.save')}
          </Button>
        )}
      </div>
    </Card>
  );
}
