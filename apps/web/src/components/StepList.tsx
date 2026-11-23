/**
 * "Steps in order": the pipeline as a short numbered list. Pressing a step
 * opens it; the menu duplicates, turns off, moves or deletes it. Reorder also
 * with Alt + Up / Down on a focused step, or by dragging.
 */

import { useEffect, useId, useRef, useState, type DragEvent, type KeyboardEvent } from 'react';
import { ArrowDown, ArrowUp, ChevronDown, ChevronUp, CircleAlert, Copy, Power, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { PipelineSpecStep } from '@/api/types';
import { OverflowMenu } from '@/components/ui/OverflowMenu';
import type { OpText } from './useOpText';

const REORDER_MIME = 'application/x-pipeline-reorder';

export interface StepListProps {
  steps: PipelineSpecStep[];
  text: OpText;
  /** Step open in the editor. */
  activeStepId: string | null;
  problems: Record<string, string>;
  /** Steps with changes that are not finished yet. */
  unfinished: ReadonlySet<string>;
  onOpen: (stepId: string) => void;
  onMove: (fromIndex: number, toIndex: number) => void;
  onRemove: (stepId: string) => void;
  onDuplicate: (stepId: string) => void;
  onToggleEnabled: (stepId: string) => void;
  disabled?: boolean;
}

export function StepList({
  steps,
  text,
  activeStepId,
  problems,
  unfinished,
  onOpen,
  onMove,
  onRemove,
  onDuplicate,
  onToggleEnabled,
  disabled,
}: StepListProps) {
  const { t } = useTranslation('studio');
  const uid = useId();
  const listRef = useRef<HTMLOListElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [overIndex, setOverIndex] = useState<number | null>(null);
  const focusAfterMove = useRef<string | null>(null);

  useEffect(() => {
    if (!focusAfterMove.current) return;
    const id = focusAfterMove.current;
    focusAfterMove.current = null;
    [...(listRef.current?.querySelectorAll<HTMLElement>('[data-step]') ?? [])]
      .find((el) => el.dataset.step === id)
      ?.focus();
  }, [steps]);

  function onKey(e: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
    const to = index + (e.key === 'ArrowUp' ? -1 : 1);
    e.preventDefault();
    if (to < 0 || to >= steps.length) return;
    if (e.altKey) {
      if (disabled) return;
      focusAfterMove.current = steps[index]!.id;
      onMove(index, to);
      return;
    }
    listRef.current?.querySelectorAll<HTMLElement>('[data-step]')[to]?.focus();
  }

  function onDrop(e: DragEvent<HTMLElement>, index: number) {
    e.preventDefault();
    setOverIndex(null);
    const raw = e.dataTransfer.getData(REORDER_MIME);
    if (disabled || raw === '' || Number.isNaN(Number(raw))) return;
    onMove(Number(raw), index);
  }

  return (
    <section
      aria-labelledby={`${uid}-title`}
      className="rounded-[12px] border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900"
      data-testid="step-list"
    >
      <div className="flex items-start justify-between gap-2 px-3.5 pb-2 pt-3">
        <div className="min-w-0">
          <h2 id={`${uid}-title`} className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">
            {t('stepList.title')}
            {steps.length > 0 && (
              <span className="ml-1.5 text-[12.5px] font-normal text-ink-500 dark:text-ink-400">
                {t('stepList.count', { count: steps.length })}
              </span>
            )}
          </h2>
          <p id={`${uid}-lead`} className="mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400">
            {steps.length === 0 ? t('stepList.empty') : t('stepList.lead')}
          </p>
        </div>
        {steps.length > 0 && (
          <button
            type="button"
            aria-expanded={expanded}
            aria-controls={`${uid}-list`}
            onClick={() => setExpanded((v) => !v)}
            className="inline-flex shrink-0 items-center gap-1 rounded-[8px] px-2 py-1 text-[12.5px] font-medium text-accent-700 hover:bg-accent-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-accent-300 dark:hover:bg-accent-500/10 xl:hidden"
          >
            {expanded ? t('stepList.hide') : t('stepList.show')}
            {expanded ? <ChevronUp size={14} aria-hidden /> : <ChevronDown size={14} aria-hidden />}
          </button>
        )}
      </div>
      {steps.length > 0 && (
        <ol
          ref={listRef}
          id={`${uid}-list`}
          className={`px-1.5 pb-2 ${expanded ? '' : 'hidden xl:block'}`}
          aria-describedby={`${uid}-lead`}
        >
          {steps.map((step, index) => {
            const name = text.chip(step, step.columns[0]);
            const problem = problems[step.id];
            const active = step.id === activeStepId;
            const problemId = `${uid}-p${index}`;
            return (
              <li
                key={step.id}
                data-testid="step-list-item"
                draggable={!disabled}
                onDragStart={(e) => {
                  e.dataTransfer.setData(REORDER_MIME, String(index));
                  e.dataTransfer.effectAllowed = 'move';
                }}
                onDragOver={(e) => {
                  if (disabled || !e.dataTransfer.types.includes(REORDER_MIME)) return;
                  e.preventDefault();
                  setOverIndex(index);
                }}
                onDragLeave={() => setOverIndex(null)}
                onDragEnd={() => setOverIndex(null)}
                onDrop={(e) => onDrop(e, index)}
                className={`flex flex-wrap items-start gap-1 rounded-[9px] ${
                  overIndex === index
                    ? 'ring-2 ring-accent-500'
                    : active
                      ? 'bg-accent-50 ring-1 ring-inset ring-accent-500 dark:bg-accent-500/15'
                      : 'hover:bg-ink-50 dark:hover:bg-ink-800/60'
                }`}
              >
                <button
                  type="button"
                  data-step={step.id}
                  aria-current={active ? 'true' : undefined}
                  aria-label={t('stepList.open', { index: index + 1, name })}
                  aria-describedby={problem ? problemId : undefined}
                  aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"
                  title={t('stepList.keyboard')}
                  onClick={() => onOpen(step.id)}
                  onKeyDown={(e) => onKey(e, index)}
                  className="flex min-w-0 flex-1 items-start gap-2.5 rounded-[9px] px-2 py-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent-500"
                >
                  <span
                    aria-hidden
                    className={`mt-px flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full text-[11.5px] font-semibold ${
                      problem
                        ? 'bg-danger-100 text-danger-700 dark:bg-danger-500/20 dark:text-danger-300'
                        : active
                          ? 'bg-accent-600 text-white'
                          : 'bg-ink-100 text-ink-700 dark:bg-ink-800 dark:text-ink-200'
                    }`}
                  >
                    {index + 1}
                  </span>
                  <span className={`min-w-0 flex-1 ${step.enabled ? '' : 'opacity-60'}`}>
                    <span className="block text-[13px] font-medium leading-snug text-ink-900 dark:text-ink-50">
                      {name}
                    </span>
                    <span className="mt-0.5 block truncate font-mono text-[11.5px] text-ink-500 dark:text-ink-400">
                      {step.columns.length === 0 ? (
                        <span className="font-sans">{t('stepList.noColumns')}</span>
                      ) : step.columns.length <= 2 ? (
                        step.columns.join(', ')
                      ) : (
                        <>
                          {step.columns.slice(0, 2).join(', ')}{' '}
                          <span className="font-sans">
                            {t('stepList.moreColumns', { count: step.columns.length - 2 })}
                          </span>
                        </>
                      )}
                    </span>
                    {(!step.enabled || unfinished.has(step.id)) && (
                      <span className="mt-1 flex flex-wrap gap-1">
                        {!step.enabled && (
                          <span className="pill-neutral !text-[11px]">{t('stepList.off')}</span>
                        )}
                        {unfinished.has(step.id) && (
                          <span className="pill-warn !text-[11px]">{t('stepList.unfinished')}</span>
                        )}
                      </span>
                    )}
                    {problem && (
                      <span
                        id={problemId}
                        className="mt-1 flex items-start gap-1 text-[12px] leading-snug text-danger-700 dark:text-danger-400"
                      >
                        <CircleAlert size={12} className="mt-0.5 shrink-0" aria-hidden />
                        <span>{problem}</span>
                      </span>
                    )}
                  </span>
                </button>
                <OverflowMenu
                  aria-label={t('stepList.menu', { index: index + 1 })}
                  className="shrink-0 pr-1 pt-1.5 [&>button]:!border-transparent [&>button]:!bg-transparent"
                  items={[
                    {
                      label: t('stepList.earlier'),
                      icon: ArrowUp,
                      disabled: disabled || index === 0,
                      onSelect: () => onMove(index, index - 1),
                    },
                    {
                      label: t('stepList.later'),
                      icon: ArrowDown,
                      disabled: disabled || index === steps.length - 1,
                      onSelect: () => onMove(index, index + 1),
                    },
                    {
                      label: t('stepList.duplicate'),
                      icon: Copy,
                      disabled,
                      onSelect: () => onDuplicate(step.id),
                    },
                    {
                      label: step.enabled ? t('stepList.disable') : t('stepList.enable'),
                      icon: Power,
                      disabled,
                      onSelect: () => onToggleEnabled(step.id),
                    },
                    {
                      label: t('stepList.remove'),
                      icon: Trash2,
                      disabled,
                      destructive: true,
                      onSelect: () => onRemove(step.id),
                    },
                  ]}
                />
                {problem && (
                  <div className="flex basis-full flex-wrap gap-2 pb-2 pl-[42px] pr-2">
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={() => onOpen(step.id)}
                      className="rounded-[8px] border border-[#ececef] px-2.5 py-1 text-[12.5px] font-medium text-accent-700 hover:bg-accent-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 disabled:opacity-50 dark:border-ink-700 dark:text-accent-300 dark:hover:bg-accent-500/10"
                    >
                      {t('stepList.fixColumns')}
                    </button>
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={() => onRemove(step.id)}
                      className="rounded-[8px] border border-danger-200 px-2.5 py-1 text-[12.5px] font-medium text-danger-700 hover:bg-danger-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-danger-500 disabled:opacity-50 dark:border-danger-500/40 dark:text-danger-300 dark:hover:bg-danger-500/10"
                    >
                      {t('stepList.fixRemove')}
                    </button>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
