import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { FileDown } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { fetchFile, saveBlob } from '@/api/downloads';
import { complianceApi, compliancePaths } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { formatInteger } from '@/i18n/format';
import { INPUT, LABEL, MUTED_ERROR, type SectionProps } from './shared';

const RETENTION_CHOICES = [30, 90, 180, 365, 730, 1095];

interface Draft {
  log_inputs: boolean;
  log_outputs: boolean;
  retention_days: number | null;
  masked: string;
}

/** Record keeping of predictions: what is stored, for how long, and the export. */
export function RecordsSection({ deploymentId, state, lang }: SectionProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const rk = state.record_keeping;
  const [draft, setDraft] = useState<Draft>({
    log_inputs: rk.log_inputs,
    log_outputs: rk.log_outputs,
    retention_days: rk.retention_days,
    masked: rk.masked_columns.join(', '),
  });
  const [saved, setSaved] = useState(false);
  const [format, setFormat] = useState<'csv' | 'jsonl'>('csv');
  const [exportError, setExportError] = useState<unknown>(null);
  const save = useMutation({
    mutationFn: () =>
      complianceApi.saveRecordKeeping(
        deploymentId,
        {
          log_inputs: draft.log_inputs,
          log_outputs: draft.log_outputs,
          retention_days: draft.retention_days,
          masked_columns: draft.masked
            .split(',')
            .map((c) => c.trim())
            .filter(Boolean),
        },
        lang,
      ),
    onSuccess: () => {
      setSaved(true);
      void qc.invalidateQueries({ queryKey: ['compliance', deploymentId] });
    },
  });
  const days = new Set(RETENTION_CHOICES.filter((d) => d <= rk.max_retention_days));
  if (draft.retention_days) days.add(draft.retention_days);
  const retentionOptions = [
    { value: '', label: t('compliance.records.retentionForever') },
    ...[...days]
      .sort((a, b) => a - b)
      .map((d) => ({ value: String(d), label: t('compliance.records.retentionDays', { n: d }) })),
  ];
  const change = (patch: Partial<Draft>) => {
    setSaved(false);
    setDraft({ ...draft, ...patch });
  };
  const exportRecords = async () => {
    setExportError(null);
    try {
      const { blob } = await fetchFile(compliancePaths.records(deploymentId, format));
      saveBlob(blob, `prediction-records.${format}`);
    } catch (err) {
      setExportError(err);
    }
  };
  const admin = state.can_admin;
  return (
    <Card
      header={
        <WithHelp id="deploy.recordKeeping">
          <span>{t('compliance.records.title')}</span>
        </WithHelp>
      }
    >
      <div className="space-y-4">
        <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">
          {t('compliance.records.intro')}
        </p>
        <div className="grid gap-3 md:grid-cols-2">
          <label className="flex items-center gap-2 text-[13px] text-ink-800 dark:text-ink-100">
            <Switch
              checked={draft.log_inputs}
              disabled={!admin}
              aria-label={t('compliance.records.logInputs')}
              onChange={(v) => change({ log_inputs: v })}
            />
            {t('compliance.records.logInputs')}
          </label>
          <label className="flex items-center gap-2 text-[13px] text-ink-800 dark:text-ink-100">
            <Switch
              checked={draft.log_outputs}
              disabled={!admin}
              aria-label={t('compliance.records.logOutputs')}
              onChange={(v) => change({ log_outputs: v })}
            />
            {t('compliance.records.logOutputs')}
          </label>
          <div>
            <span className="inline-flex items-center gap-1"><label htmlFor="rk-retention" className={LABEL}>
              {t('compliance.records.retention')}</label><HelpTip id="deploy.retention" /></span>
            <Select
              id="rk-retention"
              disabled={!admin}
              options={retentionOptions}
              value={draft.retention_days ? String(draft.retention_days) : ''}
              onChange={(v) => change({ retention_days: v ? Number(v) : null })}
            />
            <p className="mt-1 text-[12px] text-ink-500">
              {t('compliance.records.retentionHint', { max: rk.max_retention_days })}
            </p>
          </div>
          <div>
            <span className="inline-flex items-center gap-1"><label htmlFor="rk-masked" className={LABEL}>
              {t('compliance.records.masked')}</label><HelpTip id="deploy.piiMasking" /></span>
            <input
              id="rk-masked"
              className={INPUT}
              disabled={!admin}
              value={draft.masked}
              placeholder={t('compliance.records.maskedPlaceholder')}
              onChange={(e) => change({ masked: e.target.value })}
            />
            <p className="mt-1 text-[12px] text-ink-500">{t('compliance.records.maskedHint')}</p>
          </div>
        </div>
        {(!draft.log_inputs || draft.masked.trim() !== '') && (
          <p className="text-[12.5px] text-warn-700 dark:text-warn-500">
            {t('compliance.records.driftWarning')}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {admin ? (
            <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>
              {save.isPending ? t('compliance.records.saving') : t('compliance.records.save')}
            </Button>
          ) : (
            <span className="text-[12.5px] text-ink-500">{t('compliance.records.adminOnly')}</span>
          )}
          {saved && (
            <span role="status" className="text-[12.5px] text-success-700 dark:text-success-500">
              {t('compliance.saved')}
            </span>
          )}
          {save.error != null && (
            <span role="alert" className={MUTED_ERROR}>
              {errorMessage(save.error)}
            </span>
          )}
        </div>
        {admin && (
          <div className="space-y-2 border-t border-[#f1f1f3] pt-3 dark:border-ink-800">
            <h4 className="text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">
              {t('compliance.records.exportTitle')}
            </h4>
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="rk-format" className="text-[12.5px] text-ink-600 dark:text-ink-300">
                {t('compliance.records.format')}
              </label>
              <Select
                id="rk-format"
                className="w-36"
                options={[
                  { value: 'csv', label: t('compliance.records.csv') },
                  { value: 'jsonl', label: t('compliance.records.jsonl') },
                ]}
                value={format}
                onChange={(v) => setFormat(v === 'jsonl' ? 'jsonl' : 'csv')}
              />
              <Button icon={FileDown} onClick={() => void exportRecords()}>
                {t('compliance.records.download')}
              </Button>
            </div>
            <p className="text-[12px] text-ink-500">
              {t('compliance.records.exportHint', { max: formatInteger(rk.export_max_rows) })}
            </p>
            {exportError != null && (
              <p role="alert" className={MUTED_ERROR}>
                {t('compliance.records.exportError')}: {errorMessage(exportError)}
              </p>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}
