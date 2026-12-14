/**
 * Which node's output the log shows. A distributed job (several nodes, each a
 * machine or a pod) writes one interleaved log; these chips narrow it to one
 * node, named by the machine it runs on and its state.
 */
import { useTranslation } from 'react-i18next';
import type { TrainingJobNode } from '@/api/training';
import { HelpTip } from '@/components/ui/HelpTip';

export interface NodeLogFilterProps {
  nodes: readonly TrainingJobNode[];
  value: number | null;
  onChange: (rank: number | null) => void;
}

export function NodeLogFilter({ nodes, value, onChange }: NodeLogFilterProps) {
  const { t } = useTranslation('training');
  if (nodes.length < 2) return null;
  const chip = (active: boolean) =>
    `rounded-full border px-2.5 py-1 text-xs ${
      active
        ? 'border-accent-600 bg-accent-600 text-white'
        : 'border-ink-200 text-ink-700 hover:bg-ink-50 dark:border-ink-700 dark:text-ink-200 dark:hover:bg-ink-800'
    }`;
  return (
    <div role="group" aria-label={t('detail.nodeFilter')} className="flex flex-wrap items-center gap-2">
      <span className="flex items-center gap-1 text-xs font-medium text-ink-600 dark:text-ink-300">
        {t('detail.nodeFilter')} <HelpTip id="training.nodeLogs" />
      </span>
      <button type="button" aria-pressed={value === null} className={chip(value === null)} onClick={() => onChange(null)}>
        {t('detail.allNodes')}
      </button>
      {nodes.map((n) => (
        <button
          key={`${n.rank}-${n.job_id}`}
          type="button"
          aria-pressed={value === n.rank}
          className={chip(value === n.rank)}
          onClick={() => onChange(n.rank)}
        >
          {t('detail.nodeChip', { rank: n.rank })}
          {n.agent_name ? <span data-i18n-ignore>{` · ${n.agent_name}`}</span> : null}
          {` · ${t(`detail.nodeState.${(['queued', 'running', 'succeeded', 'failed', 'cancelled'].includes(n.status) ? n.status : 'unknown') as 'queued'}`)}`}
        </button>
      ))}
    </div>
  );
}
