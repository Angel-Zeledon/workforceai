/** Which run of this pipeline is on screen (Train, Results and Deploy share it). */
import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { Run } from '@/api/types';
import { RunStatusPill } from '@/components/ui/StatusPill';
import { Select } from '@/components/ui/Select';
import { formatDateTime } from '@/i18n/format';

export function PipelineRunPicker({
  runs,
  runId,
  onRun,
}: {
  /** Newest first. */
  runs: readonly Run[];
  runId: string;
  onRun: (runId: string) => void;
}) {
  const { t } = useTranslation('studio');
  const id = useId();
  const shown = runs.find((r) => r.id === runId);
  return (
    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
      <label htmlFor={id} className="text-[13px] text-ink-600 dark:text-ink-300">
        {t('runPicker.label', { count: runs.length })}
      </label>
      <Select
        id={id}
        className="w-full sm:w-[440px]"
        value={runId}
        onChange={onRun}
        options={[
          ...(shown ? [] : [{ value: runId, label: t('runPicker.unknown') }]),
          ...runs.map((r, i) => ({
            value: r.id,
            label: [
              t('runPicker.run', { n: runs.length - i }),
              i === 0 ? t('runPicker.newest') : null,
              formatDateTime(r.started_at ?? r.created_at),
              r.pipeline_spec_version != null ? t('list.version', { version: r.pipeline_spec_version }) : null,
              t(`runStatus.status.${r.status}`),
            ]
              .filter(Boolean)
              .join(' · '),
          })),
        ]}
      />
      {shown && <RunStatusPill status={shown.status} />}
    </div>
  );
}
