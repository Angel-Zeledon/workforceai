/**
 * One transformation of one column, opened in place under its row: change it
 * for another, its settings, before / after, earlier / later, remove. Every
 * valid change applies at once; a step shared with other columns is split so
 * only this column changes.
 */

import { useEffect, useId, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Check, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, PipelineStepPreviewResponse, StepCard } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { newStepId, toggleEnabled } from './PipelineStudio.helpers';
import {
  canMoveColumnOp,
  editColumnStep,
  isAcrossColumns,
  moveColumnOp,
  operationOptions,
  operationParams,
  opGroup,
  opKey,
  removeColumnFromStep,
  replaceOperation,
  stepProblems,
  stepsForColumnPreview,
  type BoardRow,
} from './columnBoard.helpers';
import { OperationSelect } from './OperationSelect';
import { StepParamsForm } from './StepParamsForm';
import { Note, StepPreview, type PreviewFn } from './StepPreview';
import { normalizeParams, paramErrors, type WizardContext } from './stepWizard.helpers';
import type { OpText } from './useOpText';

export interface ColumnOpPanelProps {
  row: BoardRow;
  stepId: string;
  steps: PipelineSpecStep[];
  catalog: StepCard[];
  catalogById: Map<string, StepCard>;
  profileColumns: DatasetColumn[];
  ctx: WizardContext;
  text: OpText;
  problem?: string;
  modelIds?: string[];
  metricIds?: string[];
  onPreview?: PreviewFn;
  onPreviewResult?: (stepId: string, column: string, result: PipelineStepPreviewResponse) => void;
  /** New pipeline; `undo` is the message of the undo notice, if any. */
  onChange: (steps: PipelineSpecStep[], undo?: string) => void;
  /** The operation now lives in another step (it was split off). */
  onStepId: (stepId: string) => void;
  onOpenStep: (stepId: string) => void;
  onClose: () => void;
  /** Read-only: nothing can be changed. */
  disabled?: boolean;
}

export function ColumnOpPanel({
  row,
  stepId,
  steps,
  catalog,
  catalogById,
  profileColumns,
  ctx,
  text,
  problem,
  modelIds,
  metricIds,
  onPreview,
  onPreviewResult,
  onChange,
  onStepId,
  onOpenStep,
  onClose,
  disabled,
}: ColumnOpPanelProps) {
  const { t } = useTranslation('studio');
  const uid = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  /** What is typed, kept even while it is not valid (and so not applied). */
  const [typed, setTyped] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    headingRef.current?.focus({ preventScroll: true });
  }, []);

  const op = row.ops.find((o) => o.step.id === stepId);
  if (!op) return null;
  const { step, index, name } = op;
  const card = catalogById.get(step.type);
  const across = card ? isAcrossColumns(card) : false;
  const params = typed ?? step.params;
  const errors = paramErrors(card, params);
  /** Typed new name that another column already has: kept on screen, not applied. */
  const clash = typed ? renameClash(typed) : null;
  const hasErrors = Object.keys(errors).length > 0 || clash !== null;
  const others = step.columns.length - 1;
  const opName = text.name(step);

  const options = operationOptions([row], catalog, catalogById, ctx).map((o) => ({
    key: o.key,
    type: o.type,
    preset: o.preset,
    group: o.group,
  }));
  const current = {
    key: opKey(step),
    type: step.type,
    preset: step.params,
    group: card ? opGroup(card) : ('other' as const),
  };

  function apply(next: { steps: PipelineSpecStep[]; stepId: string }, undo?: string) {
    onChange(next.steps, undo);
    if (next.stepId !== stepId) onStepId(next.stepId);
  }

  function edited(next: Record<string, unknown>) {
    return editColumnStep(steps, stepId, name, normalizeParams(card, next), newStepId);
  }

  function renameClash(next: Record<string, unknown>): string | null {
    if (step.type !== 'rename_columns') return null;
    const r = edited(next);
    const found = stepProblems(r.steps, profileColumns, catalogById, ctx)[r.stepId];
    return found?.kind === 'rename' ? t('problems.rename', { columns: found.columns.join(', ') }) : null;
  }

  function changeParams(next: Record<string, unknown>) {
    setTyped(next);
    if (Object.keys(paramErrors(card, next)).length > 0 || renameClash(next)) return;
    apply(edited(next));
  }

  function changeOperation(type: string, preset: Record<string, unknown>) {
    const nextCard = catalogById.get(type);
    if (!nextCard) return;
    setTyped(null);
    const op = { type, params: operationParams(nextCard, preset, name) };
    // The old settings are gone with the old operation: offer the way back.
    apply(
      replaceOperation(steps, stepId, [name], op, newStepId, catalogById),
      t('undo.replaced', { op: text.name(op), previous: opName, name: row.name }),
    );
  }

  function remove() {
    onChange(
      removeColumnFromStep(steps, stepId, name),
      t('undo.removed', { op: opName, name: row.name }),
    );
    onClose();
  }

  const move = (direction: -1 | 1) =>
    onChange(moveColumnOp(steps, row.name, stepId, direction, catalogById));
  const canMove = (direction: -1 | 1) =>
    canMoveColumnOp(steps, row.name, stepId, direction, profileColumns, catalogById, ctx);

  return (
    <section
      aria-labelledby={`${uid}-title`}
      data-testid="column-op-panel"
      onKeyDown={(e) => {
        if (e.key === 'Escape' && !e.defaultPrevented) {
          e.preventDefault();
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div className="min-w-0">
          <h3
            ref={headingRef}
            id={`${uid}-title`}
            tabIndex={-1}
            className="text-[14px] font-semibold text-ink-900 focus:outline-none dark:text-ink-50"
          >
            {t('opPanel.title', { op: opName, name: row.name })}
          </h3>
          <p className="mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400">
            {t('opPanel.where', { index: index + 1, total: steps.length })}
            {' · '}
            <button
              type="button"
              onClick={() => onOpenStep(stepId)}
              className="font-medium text-accent-700 underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-accent-300"
            >
              {others > 0 ? t('opPanel.editAll') : t('opPanel.openStep')}
            </button>
          </p>
        </div>
        <Button variant="primary" icon={Check} onClick={onClose}>
          {t('opPanel.done')}
        </Button>
      </div>

      <fieldset disabled={disabled} className="contents">
      {!step.enabled && (
        <div className="mt-3 flex flex-wrap items-center gap-2 rounded-[9px] border border-warn-200 bg-warn-50 px-3 py-2 text-[12.5px] text-warn-800 dark:border-warn-500/30 dark:bg-warn-500/10 dark:text-warn-300">
          {t('opPanel.off')}
          <button
            type="button"
            className="font-medium underline underline-offset-2"
            onClick={() => onChange(toggleEnabled(steps, stepId))}
          >
            {t('opPanel.turnOn')}
          </button>
        </div>
      )}
      {problem && (
        <div className="mt-3">
          <Note tone="danger">{problem}</Note>
        </div>
      )}

      <div className="mt-3 grid grid-cols-1 gap-5 lg:grid-cols-2">
        <div className="min-w-0 space-y-4">
          <div>
            <label
              htmlFor={`${uid}-op`}
              className="mb-1 block text-[12.5px] font-semibold text-ink-700 dark:text-ink-200"
            >
              {t('opPanel.operation')}
            </label>
            <OperationSelect
              id={`${uid}-op`}
              value={current}
              options={across ? [] : options}
              text={text}
              describedBy={`${uid}-what`}
              onChange={(o) => changeOperation(o.type, o.preset)}
            />
            <p id={`${uid}-what`} className="hint mt-1">
              {text.what(step)}
            </p>
          </div>
          <div>
            <p className="mb-1.5 text-[12.5px] font-semibold text-ink-700 dark:text-ink-200">
              {t('stepEditor.settings')}
            </p>
            <StepParamsForm
              card={card}
              params={params}
              errors={errors}
              stepColumns={[name]}
              columns={profileColumns.map((c) => c.name)}
              modelIds={modelIds}
              metricIds={metricIds}
              onChange={changeParams}
            />
            {hasErrors && typed && (
              <p role="status" className="error">
                {clash ?? t('opPanel.notSaved')}
              </p>
            )}
            {others > 0 && (
              <p className="hint mt-2">
                {t('opPanel.shared', { count: others, name: row.name })}
              </p>
            )}
          </div>
        </div>
        <div className="min-w-0">
          <p className="mb-1.5 text-[12.5px] font-semibold text-ink-700 dark:text-ink-200">
            {t('stepEditor.result')}
          </p>
          <StepPreview
            onPreview={onPreview}
            stepId={stepId}
            steps={stepsForColumnPreview(
              steps,
              stepId,
              name,
              normalizeParams(card, params),
            )}
            ready={!hasErrors}
            onResult={(r) => onPreviewResult?.(stepId, name, r)}
          />
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-[#ececef] pt-3 dark:border-ink-800">
        <Button
          icon={Trash2}
          onClick={remove}
          aria-label={t('opPanel.removeAria', { op: opName, name: row.name })}
          className="text-danger-700 dark:text-danger-400"
        >
          {t('opPanel.remove')}
        </Button>
        {row.ops.length > 1 && (
          <>
            <Button icon={ArrowLeft} disabled={!canMove(-1)} onClick={() => move(-1)}>
              {t('opPanel.earlier')}
            </Button>
            <Button icon={ArrowRight} disabled={!canMove(1)} onClick={() => move(1)}>
              {t('opPanel.later')}
            </Button>
          </>
        )}
      </div>
      </fieldset>
    </section>
  );
}
