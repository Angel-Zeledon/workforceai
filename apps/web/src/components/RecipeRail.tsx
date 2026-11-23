/**
 * The pipeline as a horizontal "recipe rail": Dataset -> step cards in
 * order -> Add step -> Model selection. Replaces the vertical canvas.
 *
 * The rail scrolls sideways only (`overflow-x-auto`, no vertical overflow),
 * so a vertical wheel or swipe over it keeps scrolling the page: no nested
 * vertical scroll box can trap it.
 *
 * Reorder three ways, all through `onMove`: drag a card, the earlier /
 * later buttons, or Alt + Left / Right on a focused card. Left / Right move
 * focus between cards; Enter opens the step in the wizard.
 */

import { useEffect, useId, useRef, useState, type DragEvent, type KeyboardEvent, type ReactNode } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import {
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Copy,
  Database,
  Eye,
  EyeOff,
  Plus,
  Sparkles,
  Trash2,
} from 'lucide-react';
import type { PipelineSpecStep, StepCard } from '@/api/types';
import { formatInteger } from '@/i18n/format';
import { useCatalogLocalizer } from '@/i18n/hyperparams';
import { getCategoryMeta } from './stepCategoryStyle';

const REORDER_MIME = 'application/x-pipeline-reorder';

export interface RailDataset {
  name: string;
  rows?: number | null;
  cols?: number | null;
}

export interface RecipeRailProps {
  steps: PipelineSpecStep[];
  catalogById: Map<string, StepCard>;
  dataset: RailDataset | null;
  modelSummary: string;
  errorsByStepId: Record<string, string>;
  /** Step open in the wizard (highlighted), if any. */
  activeStepId?: string | null;
  onAdd: () => void;
  onEdit: (stepId: string) => void;
  onMove: (fromIndex: number, toIndex: number) => void;
  onRemove: (stepId: string) => void;
  onDuplicate: (stepId: string) => void;
  onToggleEnabled: (stepId: string) => void;
  onOpenModel: () => void;
  disabled?: boolean;
}

const CARD_ATTR = 'data-rail-card';

export function RecipeRail({
  steps,
  catalogById,
  dataset,
  modelSummary,
  errorsByStepId,
  activeStepId = null,
  onAdd,
  onEdit,
  onMove,
  onRemove,
  onDuplicate,
  onToggleEnabled,
  onOpenModel,
  disabled,
}: RecipeRailProps) {
  const { t } = useTranslation('studio');
  const { stepCard } = useCatalogLocalizer();
  const headingId = useId();
  const listRef = useRef<HTMLOListElement>(null);
  const [overIndex, setOverIndex] = useState<number | null>(null);
  const focusAfterMove = useRef<string | null>(null);
  const prevCount = useRef(steps.length);

  // Keep a just-moved card focused, and bring a just-added card into view.
  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    if (focusAfterMove.current) {
      list.querySelector<HTMLElement>(`[${CARD_ATTR}="${focusAfterMove.current}"]`)?.focus();
      focusAfterMove.current = null;
    }
    if (steps.length > prevCount.current) {
      const last = steps[steps.length - 1];
      list
        .querySelector<HTMLElement>(`[${CARD_ATTR}="${last?.id ?? ''}"]`)
        ?.scrollIntoView?.({ inline: 'nearest', block: 'nearest' });
    }
    prevCount.current = steps.length;
  }, [steps]);

  function cards(): HTMLElement[] {
    return [...(listRef.current?.querySelectorAll<HTMLElement>(`[${CARD_ATTR}]`) ?? [])];
  }

  function onCardKey(e: KeyboardEvent<HTMLButtonElement>, stepIndex: number | null) {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight' && e.key !== 'Home' && e.key !== 'End') return;
    if (e.altKey && stepIndex !== null && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
      e.preventDefault();
      const to = stepIndex + (e.key === 'ArrowLeft' ? -1 : 1);
      if (disabled || to < 0 || to >= steps.length) return;
      focusAfterMove.current = steps[stepIndex]!.id;
      onMove(stepIndex, to);
      return;
    }
    const all = cards();
    const i = all.indexOf(e.currentTarget);
    const to =
      e.key === 'Home' ? 0 : e.key === 'End' ? all.length - 1 : i + (e.key === 'ArrowLeft' ? -1 : 1);
    if (to < 0 || to >= all.length) return;
    e.preventDefault();
    all[to]!.focus();
  }

  function onDragOver(e: DragEvent<HTMLElement>, index: number) {
    if (disabled || !e.dataTransfer.types.includes(REORDER_MIME)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    setOverIndex(index);
  }

  function onDrop(e: DragEvent<HTMLElement>, index: number) {
    if (disabled) return;
    e.preventDefault();
    setOverIndex(null);
    const from = Number(e.dataTransfer.getData(REORDER_MIME));
    if (e.dataTransfer.getData(REORDER_MIME) === '' || Number.isNaN(from)) return;
    onMove(from, Math.min(index, steps.length - 1));
  }

  return (
    <section
      aria-labelledby={headingId}
      className="rounded-[14px] border border-[#ececef] bg-white shadow-soft-1 dark:border-ink-800 dark:bg-ink-900"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 px-4 pt-3">
        <h2 id={headingId} className="text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
          <Trans
            t={t}
            i18nKey="editor.pipelineHeading"
            count={steps.length}
            components={{ muted: <span className="font-normal text-ink-500 dark:text-ink-400" /> }}
          />
        </h2>
        {steps.length > 0 && (
          <p className="hidden text-[11.5px] text-ink-500 dark:text-ink-400 sm:block">{t('rail.keyboardHint')}</p>
        )}
      </div>

      <ol
        ref={listRef}
        aria-label={t('rail.aria')}
        className="flex items-stretch gap-2 overflow-x-auto px-4 pb-4 pt-3 snap-x scroll-px-4"
      >
        <li className="snap-start shrink-0 flex">
          <div className="flex w-[168px] flex-col justify-center rounded-[12px] bg-ink-900 px-3 py-2.5 text-white dark:bg-white dark:text-ink-900">
            <p className="flex items-center gap-1.5 text-[10px] uppercase tracking-wider opacity-70">
              <Database size={12} aria-hidden />
              {t('canvas.datasetLabel')}
            </p>
            <p className="mt-0.5 truncate text-[13px] font-semibold">{dataset?.name ?? t('canvas.noDataset')}</p>
            {dataset && (dataset.rows != null || dataset.cols != null) && (
              <p className="text-[11px] opacity-80 tabular-nums">
                {dataset.rows != null &&
                  t('canvas.rows', { count: dataset.rows, formatted: formatInteger(dataset.rows) })}
                {dataset.rows != null && dataset.cols != null && ' · '}
                {dataset.cols != null &&
                  t('canvas.cols', { count: dataset.cols, formatted: formatInteger(dataset.cols) })}
              </p>
            )}
          </div>
        </li>

        {steps.map((step, index) => {
          const card = catalogById.get(step.type);
          const name = card ? stepCard(card).name : step.type;
          const meta = getCategoryMeta(card?.category ?? '');
          const error = errorsByStepId[step.id];
          const errorId = `${headingId}-e${index}`;
          const active = step.id === activeStepId;
          return (
            <li
              key={step.id}
              className="snap-start shrink-0 flex items-center gap-2"
              draggable={!disabled}
              onDragStart={(e) => {
                e.dataTransfer.setData(REORDER_MIME, String(index));
                e.dataTransfer.effectAllowed = 'move';
              }}
              onDragOver={(e) => onDragOver(e, index)}
              onDragLeave={() => setOverIndex(null)}
              onDrop={(e) => onDrop(e, index)}
              onDragEnd={() => setOverIndex(null)}
              data-testid="rail-step"
            >
              <Connector />
              <div
                className={`flex w-[220px] flex-col rounded-[12px] border bg-white transition-colors dark:bg-ink-900 ${
                  overIndex === index
                    ? 'border-accent-500 ring-2 ring-accent-500/30'
                    : active
                      ? 'border-accent-500 ring-1 ring-accent-500'
                      : error
                        ? 'border-danger-300 dark:border-danger-500/50'
                        : 'border-[#ececef] hover:border-ink-300 dark:border-ink-800 dark:hover:border-ink-700'
                } ${step.enabled ? '' : 'opacity-60'} ${disabled ? '' : 'cursor-grab active:cursor-grabbing'}`}
              >
                <button
                  type="button"
                  {...{ [CARD_ATTR]: step.id }}
                  onClick={() => onEdit(step.id)}
                  onKeyDown={(e) => onCardKey(e, index)}
                  aria-label={t('rail.edit', { index: index + 1, name })}
                  aria-describedby={error ? errorId : undefined}
                  aria-keyshortcuts="Alt+ArrowLeft Alt+ArrowRight"
                  className="block w-full flex-1 rounded-t-[12px] px-3 pb-2 pt-2.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent-500"
                >
                  <span className="flex items-center gap-2">
                    <span className="h-5 w-5 shrink-0 rounded-full bg-ink-100 text-[11px] font-semibold text-ink-600 flex items-center justify-center dark:bg-ink-800 dark:text-ink-300">
                      {index + 1}
                    </span>
                    <span className={`h-6 w-6 shrink-0 rounded-[7px] flex items-center justify-center ${meta.iconBg} ${meta.iconFg}`}>
                      {meta.icon}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink-900 dark:text-ink-50">
                      {card ? name : t('rail.unknownStep')}
                    </span>
                  </span>
                  <span className="mt-1.5 block truncate font-mono text-[11.5px] text-ink-600 dark:text-ink-300">
                    {step.columns.length === 0
                      ? t('rail.noColumns')
                      : step.columns.length <= 2
                        ? step.columns.join(', ')
                        : `${step.columns.slice(0, 2).join(', ')} ${t('block.moreColumns', { count: step.columns.length - 2 })}`}
                  </span>
                  {!step.enabled && (
                    <span className="mt-1 inline-block pill-neutral text-[10px]">{t('rail.disabled')}</span>
                  )}
                  {error && (
                    <span id={errorId} className="mt-1 flex items-start gap-1 text-[11px] leading-snug text-danger-600 dark:text-danger-400">
                      <CircleAlert size={12} className="mt-px shrink-0" aria-hidden />
                      <span className="line-clamp-2">{error}</span>
                    </span>
                  )}
                </button>
                <div className="flex items-center justify-between border-t border-[#ececef] px-1 py-1 dark:border-ink-800">
                  <span className="flex items-center">
                    <IconButton
                      label={t('rail.moveEarlier', { name })}
                      disabled={disabled || index === 0}
                      onClick={() => onMove(index, index - 1)}
                    >
                      <ChevronLeft size={15} aria-hidden />
                    </IconButton>
                    <IconButton
                      label={t('rail.moveLater', { name })}
                      disabled={disabled || index === steps.length - 1}
                      onClick={() => onMove(index, index + 1)}
                    >
                      <ChevronRight size={15} aria-hidden />
                    </IconButton>
                  </span>
                  <span className="flex items-center">
                    <IconButton label={t('rail.duplicate', { name })} disabled={disabled} onClick={() => onDuplicate(step.id)}>
                      <Copy size={14} aria-hidden />
                    </IconButton>
                    <IconButton
                      label={step.enabled ? t('rail.disable', { name }) : t('rail.enable', { name })}
                      disabled={disabled}
                      onClick={() => onToggleEnabled(step.id)}
                    >
                      {step.enabled ? <Eye size={14} aria-hidden /> : <EyeOff size={14} aria-hidden />}
                    </IconButton>
                    <IconButton label={t('rail.remove', { name })} disabled={disabled} onClick={() => onRemove(step.id)} danger>
                      <Trash2 size={14} aria-hidden />
                    </IconButton>
                  </span>
                </div>
              </div>
            </li>
          );
        })}

        <li className="snap-start shrink-0 flex items-center gap-2">
          <Connector />
          <button
            type="button"
            {...{ [CARD_ATTR]: 'add' }}
            onClick={onAdd}
            onKeyDown={(e) => onCardKey(e, null)}
            disabled={disabled}
            className={`flex h-full flex-col items-start justify-center gap-1 rounded-[12px] border-2 border-dashed border-accent-300 px-3 py-2.5 text-left text-accent-700 hover:border-accent-500 hover:bg-accent-50/60 disabled:opacity-50 dark:border-accent-800 dark:text-accent-300 dark:hover:bg-accent-500/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
              steps.length === 0 ? 'w-[220px]' : 'w-[140px]'
            }`}
          >
            <span className="flex items-center gap-1.5 text-[13px] font-semibold">
              <Plus size={15} aria-hidden />
              {steps.length === 0 ? t('rail.addFirst') : t('rail.addStep')}
            </span>
            {steps.length === 0 && (
              <span className="text-[11.5px] text-ink-500 dark:text-ink-400">{t('rail.addFirstHint')}</span>
            )}
          </button>
        </li>

        <li className="snap-start shrink-0 flex items-center gap-2">
          <Connector />
          <button
            type="button"
            {...{ [CARD_ATTR]: 'model' }}
            onClick={onOpenModel}
            onKeyDown={(e) => onCardKey(e, null)}
            className="flex h-full w-[200px] flex-col justify-center rounded-[12px] border-2 border-ink-200 bg-white px-3 py-2.5 text-left hover:border-accent-400 dark:border-ink-700 dark:bg-ink-900 dark:hover:border-accent-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500"
          >
            <span className="flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-ink-500 dark:text-ink-400">
              <Sparkles size={12} aria-hidden />
              {t('canvas.modelSelection')}
            </span>
            <span className="mt-0.5 block truncate text-[13px] font-semibold text-ink-900 dark:text-ink-50">{modelSummary}</span>
            <span className="text-[11px] text-ink-500 dark:text-ink-400">{t('rail.modelHint')}</span>
          </button>
        </li>
      </ol>
    </section>
  );
}

function Connector() {
  return (
    <span aria-hidden className="text-ink-300 dark:text-ink-600">
      <ChevronRight size={16} />
    </span>
  );
}

function IconButton({
  label,
  onClick,
  disabled,
  danger,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className={`h-8 w-8 rounded-[8px] flex items-center justify-center text-ink-500 hover:bg-ink-100 dark:text-ink-400 dark:hover:bg-ink-800 disabled:opacity-40 disabled:hover:bg-transparent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
        danger ? 'hover:text-danger-600 dark:hover:text-danger-400' : 'hover:text-ink-900 dark:hover:text-ink-50'
      }`}
    >
      {children}
    </button>
  );
}
