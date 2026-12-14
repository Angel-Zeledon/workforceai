/**
 * Modal that drives the experiment-designer LLM consultation.
 *
 * Inputs:
 *  - a dataset picker (workspace's CSV uploads — mandatory, since the LLM
 *    reads the column profile)
 *  - a free-text goal ("predict churn", "baseline regression on prices")
 *
 * Output: renders the standard `LLMAdvice` envelope + the suggested
 * `RunConfig`-shaped JSON. No one-click apply in v1 (waits on the canonical
 * `RunConfig` Pydantic model, MVP-1 exit criterion).
 */

import { WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useId, useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { dataSourcesApi, llmApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { formatInteger } from '@/i18n/format';
import { CodeBox } from '@/components/ui/CodeBox';
import { Dialog } from '@/components/Dialog';
import { RiskFlagPills } from '@/components/RiskFlagPills';

export interface ExperimentDesignerModalProps {
  workspaceId: string;
  open: boolean;
  onClose: () => void;
}

export function ExperimentDesignerModal({
  workspaceId,
  open,
  onClose,
}: ExperimentDesignerModalProps) {
  const { t } = useTranslation('experiments');
  // Only CSV uploads can be analysed — the consultation needs a column profile.
  const sources = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
    enabled: open && !!workspaceId,
  });
  const csvs = useMemo(
    () => (sources.data ?? []).filter((d) => d.kind === 'csv_upload'),
    [sources.data],
  );

  const hiddenCount = (sources.data?.length ?? 0) - csvs.length;

  const dsId = useId();
  const goalId = useId();
  const [dataSourceId, setDataSourceId] = useState('');
  const [goal, setGoal] = useState('');

  const design = useMutation({
    mutationFn: () =>
      llmApi.designExperiment({
        workspace_id: workspaceId,
        data_source_id: dataSourceId,
        goal: goal.trim(),
      }),
  });

  const advice = design.data?.response_json;
  const canSubmit =
    dataSourceId.length > 0 && goal.trim().length > 0 && !design.isPending;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('designer.title')}
      description={t('designer.intro')}
      size="lg"
      footer={
        <button type="button" onClick={onClose} className="btn-secondary">
          {t('actions.close', { ns: 'common' })}
        </button>
      }
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (canSubmit) design.mutate();
        }}
        className="space-y-4"
      >
        <div>
          <HelpLabel htmlFor={dsId} help="analysis.designerDataset">
            {t('designer.datasetLabel')} <span className="text-danger-500" aria-hidden="true">*</span>
          </HelpLabel>
          <select
            id={dsId}
            className="input"
            value={dataSourceId}
            onChange={(e) => setDataSourceId(e.target.value)}
            required
          >
            <option value="">{t('designer.datasetPlaceholder')}</option>
            {csvs.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
          {csvs.length === 0 && sources.isFetched && (
            <p className="hint mt-1">
              {t('designer.noCsvs')}
            </p>
          )}
          {hiddenCount > 0 && (
            <p className="hint mt-1">{t('designer.hiddenSources', { count: hiddenCount })}</p>
          )}
        </div>

        <div>
          <HelpLabel htmlFor={goalId} help="analysis.designerGoal">
            {t('designer.goalLabel')} <span className="text-danger-500" aria-hidden="true">*</span>
          </HelpLabel>
          <textarea
            id={goalId}
            rows={3}
            className="input"
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            placeholder={t('designer.goalPlaceholder')}
            required
          />
        </div>

        {design.error && <p className="error" role="alert">{errorMessage(design.error)}</p>}

        <button type="submit" className="btn-primary w-full" disabled={!canSubmit}>
          {design.isPending ? t('designer.submitting') : t('designer.submit')}
        </button>
      </form>

      {advice && (
        <section className="mt-6 space-y-5 border-t border-ink-200 dark:border-ink-800 pt-6">
          {advice.suggested_action && (
            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
                <WithHelp id="analysis.designerAction">{t('designer.suggestedAction')}</WithHelp>
              </h3>
              <p className="text-ink-900 dark:text-ink-100">{advice.suggested_action}</p>
            </div>
          )}

          {advice.reasoning_summary && (
            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
                <WithHelp id="analysis.designerReasoning">{t('designer.reasoning')}</WithHelp>
              </h3>
              <p className="text-sm text-ink-600 dark:text-ink-300 whitespace-pre-wrap">
                {advice.reasoning_summary}
              </p>
            </div>
          )}

          {advice.risk_flags.length > 0 && (
            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
                <WithHelp id="analysis.designerRisk">{t('designer.riskFlags')}</WithHelp>
              </h3>
              <RiskFlagPills flags={advice.risk_flags} />
            </div>
          )}

          <div>
            <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
              <WithHelp id="analysis.designerConfig">{t('designer.suggestedConfig')}</WithHelp>
            </h3>
            <CodeBox raw>
              {JSON.stringify(advice.suggested_config_json, null, 2)}
            </CodeBox>
            <p className="hint mt-2">
              <Trans
                t={t}
                i18nKey="designer.advisoryNote"
                components={{ code: <code className="font-mono" /> }}
              />
            </p>
          </div>

          {design.data && (
            <p className="hint">
              {t('designer.meta', {
                provider: design.data.provider,
                model: design.data.model_name,
                latency: formatInteger(design.data.latency_ms),
              })}
            </p>
          )}
        </section>
      )}
    </Dialog>
  );
}
