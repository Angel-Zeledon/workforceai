/**
 * The linear pipeline chain: Dataset → [step block]* → Model selection
 * → Result. Visually extends `PipelineDiagram.tsx`'s vocabulary (vertical
 * flow, small SVG connector, endpoint pills) so the *editable* pipeline
 * reads as a sibling of the *fitted* pipeline diagram shown elsewhere in
 * the app — see design doc §2.1 for why this isn't a node-graph library.
 *
 * Purely presentational: all step-array mutation happens in the caller
 * (via `PipelineStudio.helpers.ts`) and is fed back in as new props.
 * Two ways to add a step from the catalog panel land here as one drop
 * target per gap between blocks (native HTML5 DnD); reordering existing
 * blocks uses the same drop targets with a second `dataTransfer` MIME
 * key so the two interactions can share one drop handler.
 */

import { useState, type DragEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { formatInteger } from '@/i18n/format';
import type { PipelineSpecStep, StepCard } from '@/api/types';
import { PipelineStepBlock } from './PipelineStepBlock';
import { STEP_DND_MIME } from './PipelineStudio.helpers';

const REORDER_MIME = 'application/x-pipeline-reorder';

export interface DatasetSummary {
  name: string;
  rows?: number | null;
  cols?: number | null;
}

export interface PipelineStudioCanvasProps {
  steps: PipelineSpecStep[];
  catalogById: Map<string, StepCard>;
  dataset: DatasetSummary | null;
  modelSelectionSummary: string;
  /** `'model'` selects the model-selection node; any other value is a
   *  step id; `null` means nothing is selected. */
  selectedBlockId: string | null;
  errorsByStepId: Record<string, string>;
  onSelectBlock: (id: string) => void;
  onReorder: (fromIndex: number, toIndex: number) => void;
  onDuplicate: (stepId: string) => void;
  onDelete: (stepId: string) => void;
  onToggleEnabled: (stepId: string) => void;
  onDropNewStep: (stepTypeId: string, atIndex: number) => void;
  /** Rendered inside the model-selection block, directly under the
   *  selector. The Pipeline Studio page fills it with the live
   *  execution status of the run it launched. It's a slot rather than a
   *  `runId` prop so this canvas stays purely presentational — the data
   *  fetching stays with the caller, as it is for every other prop here. */
  modelStatusSlot?: ReactNode;
  disabled?: boolean;
}

export function PipelineStudioCanvas({
  steps,
  catalogById,
  dataset,
  modelSelectionSummary,
  selectedBlockId,
  errorsByStepId,
  onSelectBlock,
  onReorder,
  onDuplicate,
  onDelete,
  onToggleEnabled,
  onDropNewStep,
  modelStatusSlot,
  disabled,
}: PipelineStudioCanvasProps) {
  const { t } = useTranslation('studio');
  const [dragOverIndex, setDragOverIndex] = useState<number | null>(null);

  function acceptsDrag(e: DragEvent) {
    return (
      e.dataTransfer.types.includes(STEP_DND_MIME) ||
      e.dataTransfer.types.includes(REORDER_MIME)
    );
  }

  function handleDragOver(e: DragEvent<HTMLElement>, index: number) {
    if (disabled || !acceptsDrag(e)) return;
    e.preventDefault();
    setDragOverIndex(index);
  }

  function handleDrop(e: DragEvent<HTMLElement>, index: number) {
    if (disabled) return;
    e.preventDefault();
    setDragOverIndex(null);
    const newStepType = e.dataTransfer.getData(STEP_DND_MIME);
    if (newStepType) {
      onDropNewStep(newStepType, index);
      return;
    }
    const rawFrom = e.dataTransfer.getData(REORDER_MIME);
    if (rawFrom === '') return;
    const fromIndex = Number(rawFrom);
    if (Number.isNaN(fromIndex)) return;
    // Reordering targets an existing index in the (unchanged-length)
    // array — clamp the one-past-end "append" position used by the
    // trailing drop zone back onto the last real slot.
    const toIndex = Math.min(index, steps.length - 1);
    onReorder(fromIndex, toIndex);
  }

  return (
    <div className="space-y-1">
      <DatasetNode dataset={dataset} />
      <Connector />

      {steps.length === 0 && (
        <DropZone
          label={t('canvas.emptyDropZone')}
          highlighted={dragOverIndex === 0}
          onDragOver={(e) => handleDragOver(e, 0)}
          onDragLeave={() => setDragOverIndex(null)}
          onDrop={(e) => handleDrop(e, 0)}
        />
      )}

      {steps.map((step, index) => (
        <div key={step.id}>
          <PipelineStepBlock
            step={step}
            card={catalogById.get(step.type)}
            selected={selectedBlockId === step.id}
            error={errorsByStepId[step.id]}
            onSelect={() => onSelectBlock(step.id)}
            onDuplicate={() => onDuplicate(step.id)}
            onDelete={() => onDelete(step.id)}
            onToggleEnabled={() => onToggleEnabled(step.id)}
            onMoveUp={() => onReorder(index, index - 1)}
            onMoveDown={() => onReorder(index, index + 1)}
            canMoveUp={!disabled && index > 0}
            canMoveDown={!disabled && index < steps.length - 1}
            draggable={!disabled}
            onDragStart={(e) => {
              e.dataTransfer.setData(REORDER_MIME, String(index));
              e.dataTransfer.effectAllowed = 'move';
            }}
            onDragOver={(e) => handleDragOver(e, index)}
            onDrop={(e) => handleDrop(e, index)}
            onDragEnd={() => setDragOverIndex(null)}
            isDropTarget={dragOverIndex === index}
          />
          <Connector />
        </div>
      ))}

      {steps.length > 0 && (
        <DropZone
          label={t('canvas.appendDropZone')}
          compact
          highlighted={dragOverIndex === steps.length}
          onDragOver={(e) => handleDragOver(e, steps.length)}
          onDragLeave={() => setDragOverIndex(null)}
          onDrop={(e) => handleDrop(e, steps.length)}
        />
      )}

      <Connector />
      <ModelNode
        summary={modelSelectionSummary}
        selected={selectedBlockId === 'model'}
        onSelect={() => onSelectBlock('model')}
        statusSlot={modelStatusSlot}
      />
      <Connector />
      <ResultNode />
    </div>
  );
}

// ─── Endpoint / connector primitives ──────────────────────────────

function Connector() {
  return (
    <div aria-hidden className="flex justify-center py-1">
      <svg width="16" height="18" viewBox="0 0 16 18" className="text-ink-300 dark:text-ink-700">
        <line x1="8" y1="0" x2="8" y2="12" stroke="currentColor" strokeWidth="1.5" />
        <polyline
          points="3 10 8 16 13 10"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </div>
  );
}

function DatasetNode({ dataset }: { dataset: DatasetSummary | null }) {
  const { t } = useTranslation('studio');
  return (
    <div className="rounded-lg border border-ink-200 dark:border-ink-800 bg-ink-900 dark:bg-white text-white dark:text-ink-900 px-4 py-3">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[10px] uppercase tracking-wider opacity-70">{t('canvas.datasetLabel')}</p>
          <p className="text-sm font-semibold truncate">
            {dataset?.name ?? t('canvas.noDataset')}
          </p>
        </div>
        {dataset && (dataset.rows != null || dataset.cols != null) && (
          <p className="text-xs opacity-80 tabular-nums shrink-0">
            {dataset.rows != null && t('canvas.rows', { count: dataset.rows, formatted: formatInteger(dataset.rows) })}
            {dataset.rows != null && dataset.cols != null && ' · '}
            {dataset.cols != null && t('canvas.cols', { count: dataset.cols, formatted: formatInteger(dataset.cols) })}
          </p>
        )}
      </div>
    </div>
  );
}

function ModelNode({
  summary,
  selected,
  onSelect,
  statusSlot,
}: {
  summary: string;
  selected: boolean;
  onSelect: () => void;
  statusSlot?: ReactNode;
}) {
  const { t } = useTranslation('studio');
  return (
    // The status slot sits *outside* the button — it carries its own
    // links and must not become part of the selector's hit area (nor
    // nest interactive elements inside a <button>).
    <div className="space-y-2">
      <button
        type="button"
        onClick={onSelect}
        aria-pressed={selected}
        className={`w-full text-left rounded-lg border-2 px-4 py-3 transition-colors ${
          selected
            ? 'border-accent-500 bg-accent-50 dark:bg-accent-500/10'
            : 'border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 hover:border-ink-300 dark:hover:border-ink-700'
        }`}
      >
        <p className="text-[10px] uppercase tracking-wider text-ink-500 dark:text-ink-400">{t('canvas.modelSelection')}</p>
        <p className="text-sm font-semibold text-ink-900 dark:text-ink-50">{summary}</p>
      </button>
      {statusSlot}
    </div>
  );
}

function ResultNode() {
  const { t } = useTranslation('studio');
  return (
    <div className="flex justify-center">
      <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-ink-900 dark:bg-white text-white dark:text-ink-900 text-xs font-medium tracking-wide">
        {t('canvas.result')}
      </div>
    </div>
  );
}

function DropZone({
  label,
  highlighted,
  compact,
  onDragOver,
  onDragLeave,
  onDrop,
}: {
  label: string;
  highlighted?: boolean;
  compact?: boolean;
  onDragOver: (e: DragEvent<HTMLDivElement>) => void;
  onDragLeave: () => void;
  onDrop: (e: DragEvent<HTMLDivElement>) => void;
}) {
  return (
    <div
      data-testid="pipeline-drop-zone"
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
      className={`rounded-lg border-2 border-dashed flex items-center justify-center text-center text-xs transition-colors ${
        compact ? 'py-2' : 'py-6'
      } ${
        highlighted
          ? 'border-accent-500 bg-accent-50 dark:bg-accent-500/10 text-accent-700 dark:text-accent-300'
          : 'border-ink-200 dark:border-ink-800 text-ink-500 dark:text-ink-400'
      }`}
    >
      {label}
    </div>
  );
}
