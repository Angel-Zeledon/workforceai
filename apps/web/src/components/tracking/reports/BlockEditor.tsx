/** One block of the report in the editor: header actions, its settings, and the live preview. */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, Trash2, Users } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { CompareData, ReportBlock } from '@/api/trackingReports';
import { AxisChecklist, AxisSelect } from '@/components/tracking/compare/compareViews';
import { buildAxes, isSystemKey } from '@/components/tracking/compare/compareData';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { blockRunIds, withDefaults } from './blockUtils';
import { ReportBlockView, useBlockData } from './ReportBlockView';
import { RunPickerDialog } from './RunPickerDialog';

export interface BlockEditorProps {
  block: ReportBlock;
  index: number;
  count: number;
  wsId: string;
  projectId: string | null;
  readOnly: boolean;
  onChange: (b: ReportBlock) => void;
  onMove: (to: number) => void;
  onRemove: () => void;
}

export function BlockEditor({ block, index, count, wsId, projectId, readOnly, onChange, onMove, onRemove }: BlockEditorProps) {
  const { t } = useTranslation('reports');
  const [picking, setPicking] = useState(false);
  const runIds = blockRunIds(block);
  const data = useBlockData(runIds);
  const typeLabel = t(`blocks.types.${block.type}`);

  // Fill empty fields (first metric, default axes) once the runs' data is known.
  useEffect(() => {
    if (readOnly || !data.data) return;
    const next = withDefaults(block, data.data);
    if (next !== block) onChange(next);
    // `block` changes only through onChange.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.data, readOnly, block.type]);

  return (
    <section aria-label={`${t('blocks.block')} ${index + 1}: ${typeLabel}`} className="card space-y-3">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">
          {index + 1}. {typeLabel}
        </h2>
        {!readOnly && (
          <div className="flex items-center gap-1">
            <IconBtn label={t('blocks.moveUp')} disabled={index === 0} onClick={() => onMove(index - 1)} icon={ArrowUp} />
            <IconBtn label={t('blocks.moveDown')} disabled={index === count - 1} onClick={() => onMove(index + 1)} icon={ArrowDown} />
            <IconBtn label={t('blocks.remove')} onClick={onRemove} icon={Trash2} />
          </div>
        )}
      </header>

      {!readOnly && block.type === 'markdown' && (
        <HelpLabel help="runs.beText" label={t('blocks.text')} className="block text-xs text-ink-500">
          
          <textarea
            className="input mt-1 min-h-[7rem] w-full font-mono text-sm"
            value={block.text}
            maxLength={20000}
            onChange={(e) => onChange({ ...block, text: e.target.value })}
          />
        </HelpLabel>
      )}

      {!readOnly && block.type !== 'markdown' && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="btn-secondary inline-flex items-center gap-1.5" onClick={() => setPicking(true)}>
              <Users className="h-4 w-4" aria-hidden />
              {t('blocks.chooseRuns')}
            </button>
            <span className="text-sm text-ink-500">{t('blocks.runCount', { count: runIds.length })}</span>
          </div>
          {data.data && <Settings block={block} d={data.data} onChange={onChange} />}
          <RunPickerDialog
            open={picking}
            wsId={wsId}
            selected={runIds}
            defaultProjectId={projectId}
            onClose={() => setPicking(false)}
            onConfirm={(ids) => {
              setPicking(false);
              onChange({ ...block, run_ids: ids } as ReportBlock);
            }}
          />
        </div>
      )}

      <ReportBlockView block={block} />
    </section>
  );
}

function IconBtn({
  label,
  icon: Icon,
  onClick,
  disabled,
}: {
  label: string;
  icon: typeof Trash2;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className="rounded p-1.5 text-ink-600 hover:bg-ink-100 disabled:opacity-40 dark:text-ink-300 dark:hover:bg-ink-800"
    >
      <Icon className="h-4 w-4" aria-hidden />
    </button>
  );
}

function Settings({ block, d, onChange }: { block: ReportBlock; d: CompareData; onChange: (b: ReportBlock) => void }) {
  const { t } = useTranslation('reports');
  const axes = buildAxes(d);
  switch (block.type) {
    case 'chart': {
      const keys = Object.keys(d.series).filter((k) => !isSystemKey(k));
      return (
        <div className="flex flex-wrap items-end gap-x-5 gap-y-3">
          <div className="min-w-[10rem]">
            <HelpLabel htmlFor={`m-${block.run_ids.join('')}`} help="runs.trackingMetric">
              {t('blocks.metric')}
            </HelpLabel>
            <Select
              id={`m-${block.run_ids.join('')}`}
              value={block.metric}
              onChange={(metric) => onChange({ ...block, metric })}
              options={keys.map((k) => ({ value: k, label: k }))}
            />
          </div>
          <div className="min-w-[8rem]">
            <HelpLabel htmlFor={`x-${block.run_ids.join('')}`} help="runs.trackingXAxis">
              {t('chart.xAxis')}
            </HelpLabel>
            <Select
              id={`x-${block.run_ids.join('')}`}
              value={block.x}
              onChange={(x) => onChange({ ...block, x: x as 'step' | 'time' })}
              options={[
                { value: 'step', label: t('chart.xStep') },
                { value: 'time', label: t('chart.xTime') },
              ]}
            />
          </div>
          <HelpLabel help="workspace.trkSmoothing" label={<span className="mb-1">{t('chart.smoothing')}</span>} className="text-xs text-ink-500">
            <input
              type="range"
              min={0}
              max={0.95}
              step={0.05}
              value={block.smoothing}
              aria-label={t('chart.smoothing')}
              onChange={(e) => onChange({ ...block, smoothing: Number(e.target.value) })}
            />
          </HelpLabel>
          <div className="flex items-center gap-2 text-sm">
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={block.log_y} onChange={(e) => onChange({ ...block, log_y: e.target.checked })} />
              {t('chart.logY')}
            </label>
            <HelpTip id="workspace.trkLogY" />
          </div>
        </div>
      );
    }
    case 'table':
      return (
        <AxisChecklist axes={axes} selected={block.columns} onChange={(columns) => onChange({ ...block, columns })} legend={t('blocks.columns')} />
      );
    case 'parallel':
      return (
        <AxisChecklist axes={axes} selected={block.columns} onChange={(columns) => onChange({ ...block, columns })} legend={t('parallel.axes')} />
      );
    case 'scatter':
      return (
        <div className="flex flex-wrap gap-4">
          <AxisSelect axes={axes} value={block.x} onChange={(x) => onChange({ ...block, x })} label={t('scatter.x')} />
          <AxisSelect axes={axes} value={block.y} onChange={(y) => onChange({ ...block, y })} label={t('scatter.y')} />
        </div>
      );
    default:
      return null;
  }
}
