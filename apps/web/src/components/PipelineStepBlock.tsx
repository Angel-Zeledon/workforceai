/**
 * One block card in the Pipeline Studio canvas — a single
 * `PipelineSpecStep` instance. Presentational only: all state lives in
 * `PipelineStudioCanvas`'s caller.
 *
 * Shows (per `PORPUSE.md`'s block spec): icon + name + description,
 * a param/column summary, validation state (from the last `/validate`
 * call), and reorder/duplicate/delete/disable affordances. Real
 * per-block execution status/duration isn't available at this
 * granularity from the engine — see design doc §2.3 — so this card
 * intentionally does not fabricate it.
 */

import { useId, type DragEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useCatalogLocalizer } from '@/i18n/hyperparams';
import type { PipelineSpecStep, StepCard } from '@/api/types';
import { categoryLabel, getCategoryMeta } from './stepCategoryStyle';

export interface PipelineStepBlockProps {
  step: PipelineSpecStep;
  card?: StepCard;
  selected: boolean;
  error?: string;
  onSelect: () => void;
  onDuplicate: () => void;
  onDelete: () => void;
  onToggleEnabled: () => void;
  /** Keyboard-accessible alternative to HTML5 drag-and-drop reordering.
   *  Both call back into the same `onReorder`/`moveStep` path the drag
   *  handlers use — see `PipelineStudioCanvas` — so there is only one
   *  reorder algorithm, reached from two input modalities. */
  onMoveUp?: () => void;
  onMoveDown?: () => void;
  canMoveUp?: boolean;
  canMoveDown?: boolean;
  draggable?: boolean;
  onDragStart?: (e: DragEvent<HTMLElement>) => void;
  onDragOver?: (e: DragEvent<HTMLElement>) => void;
  onDrop?: (e: DragEvent<HTMLElement>) => void;
  onDragEnd?: (e: DragEvent<HTMLElement>) => void;
  isDropTarget?: boolean;
}

export function PipelineStepBlock({
  step,
  card,
  selected,
  error,
  onSelect,
  onDuplicate,
  onDelete,
  onToggleEnabled,
  onMoveUp,
  onMoveDown,
  canMoveUp,
  canMoveDown,
  draggable,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
  isDropTarget,
}: PipelineStepBlockProps) {
  const { t } = useTranslation('studio');
  const { stepCard } = useCatalogLocalizer();
  const meta = getCategoryMeta(card?.category ?? '');
  const localized = card ? stepCard(card) : undefined;
  const name = localized?.name ?? step.type;
  const description = localized?.description ?? '';
  const paramCount = Object.keys(step.params).length;
  const uid = useId();
  const nameId = `${uid}-name`;
  const paramsId = `${uid}-params`;
  const descId = description ? `${uid}-desc ${paramsId}` : paramsId;

  return (
    // The card itself is not interactive for assistive tech: selection lives
    // on the name button below and the actions are sibling buttons, so no
    // control is nested inside another. The card click is a mouse shortcut.
    <article
      aria-labelledby={nameId}
      onClick={onSelect}
      draggable={draggable}
      onDragStart={onDragStart}
      onDragOver={onDragOver}
      onDrop={onDrop}
      onDragEnd={onDragEnd}
      className={`w-full text-left rounded-lg border p-3 transition-all cursor-pointer ${
        error
          ? 'border-danger-400 dark:border-danger-500/60'
          : selected
            ? 'border-accent-500 ring-1 ring-accent-500/30'
            : 'border-ink-200 dark:border-ink-800 hover:border-ink-300 dark:hover:border-ink-700'
      } ${isDropTarget ? 'border-dashed border-accent-500 bg-accent-50 dark:bg-accent-500/10' : 'bg-white dark:bg-ink-900'} ${
        step.enabled ? '' : 'opacity-50'
      }`}
    >
      <div className="flex items-start gap-3">
        <span
          className={`h-8 w-8 rounded-md flex items-center justify-center shrink-0 ${meta.iconBg} ${meta.iconFg}`}
        >
          {meta.icon}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-baseline gap-2 min-w-0">
              <button
                type="button"
                id={nameId}
                aria-pressed={selected}
                aria-describedby={descId}
                onClick={(e) => {
                  e.stopPropagation();
                  onSelect();
                }}
                className="min-w-0 truncate rounded text-left text-sm font-semibold text-ink-900 dark:text-ink-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500"
              >
                {name}
              </button>
              <span className={`text-[10px] uppercase tracking-wide font-medium px-1.5 py-0.5 rounded shrink-0 ${meta.chip}`}>
                {categoryLabel(meta, t)}
              </span>
              {!step.enabled && (
                <span className="text-[10px] uppercase tracking-wide font-medium px-1.5 py-0.5 rounded bg-ink-100 dark:bg-ink-800 text-ink-600 dark:text-ink-300 shrink-0">
                  {t('block.disabledBadge')}
                </span>
              )}
            </div>
            <div className="flex items-center gap-1 shrink-0">
              {(onMoveUp || onMoveDown) && (
                <>
                  <IconButton label={t('block.moveUp')} onClick={onMoveUp ?? (() => {})} disabled={!canMoveUp}>
                    <MoveUpIcon />
                  </IconButton>
                  <IconButton
                    label={t('block.moveDown')}
                    onClick={onMoveDown ?? (() => {})}
                    disabled={!canMoveDown}
                  >
                    <MoveDownIcon />
                  </IconButton>
                </>
              )}
              <IconButton label={t('block.duplicate')} onClick={onDuplicate}>
                <DuplicateIcon />
              </IconButton>
              <IconButton
                label={step.enabled ? t('block.disable') : t('block.enable')}
                onClick={onToggleEnabled}
              >
                {step.enabled ? <PauseIcon /> : <PlayIcon />}
              </IconButton>
              <IconButton label={t('actions.delete', { ns: 'common' })} onClick={onDelete} danger>
                <TrashIcon />
              </IconButton>
            </div>
          </div>
          {description && (
            <p id={`${uid}-desc`} className="text-[11px] text-ink-500 dark:text-ink-400 mt-0.5 line-clamp-2">{description}</p>
          )}
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px] text-ink-500 dark:text-ink-400">
            <span id={paramsId}>
              {t('block.paramsConfigured', { count: paramCount })}
            </span>
            {step.columns.length > 0 && (
              <>
                <span aria-hidden>·</span>
                <span className="flex flex-wrap gap-1">
                  {step.columns.slice(0, 3).map((c) => (
                    <span
                      key={c}
                      className="px-1 py-0.5 rounded bg-ink-100 dark:bg-ink-800 font-mono text-[10px]"
                    >
                      {c}
                    </span>
                  ))}
                  {step.columns.length > 3 && <span>{t('block.moreColumns', { count: step.columns.length - 3 })}</span>}
                </span>
              </>
            )}
          </div>
          {error && (
            <p className="mt-1.5 text-[11px] text-danger-600 dark:text-danger-500 bg-danger-50 dark:bg-danger-500/10 rounded px-2 py-1">
              {error}
            </p>
          )}
        </div>
      </div>
    </article>
  );
}

function IconButton({
  label,
  onClick,
  danger,
  disabled,
  children,
}: {
  label: string;
  onClick: () => void;
  danger?: boolean;
  disabled?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
      className={`h-6 w-6 rounded flex items-center justify-center transition-colors ${
        disabled
          ? 'text-ink-300 dark:text-ink-700 cursor-not-allowed'
          : danger
            ? 'text-ink-500 dark:text-ink-400 hover:text-danger-600 hover:bg-danger-50 dark:hover:bg-danger-500/10'
            : 'text-ink-500 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50 hover:bg-ink-100 dark:hover:bg-ink-800'
      }`}
    >
      {children}
    </button>
  );
}

const sx = {
  width: '13',
  height: '13',
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: '2',
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
};

function MoveUpIcon() {
  return (
    <svg {...sx}>
      <path d="M12 19V5M5 12l7-7 7 7" />
    </svg>
  );
}
function MoveDownIcon() {
  return (
    <svg {...sx}>
      <path d="M12 5v14M5 12l7 7 7-7" />
    </svg>
  );
}
function DuplicateIcon() {
  return (
    <svg {...sx}>
      <rect x="9" y="9" width="12" height="12" rx="1.5" />
      <path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" />
    </svg>
  );
}
function PauseIcon() {
  return (
    <svg {...sx}>
      <rect x="6" y="4" width="4" height="16" rx="1" />
      <rect x="14" y="4" width="4" height="16" rx="1" />
    </svg>
  );
}
function PlayIcon() {
  return (
    <svg {...sx}>
      <polygon points="6 3 20 12 6 21 6 3" />
    </svg>
  );
}
function TrashIcon() {
  return (
    <svg {...sx}>
      <path d="M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2m3 0-1 14a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1L5 6" />
    </svg>
  );
}
