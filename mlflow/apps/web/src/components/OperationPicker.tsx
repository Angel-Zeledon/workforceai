/**
 * Choosing a transformation, in place (not a dialog): the operations that are
 * valid for the column(s), grouped by what they are for, recommended first,
 * each with one line of what it does. Picking one applies it at once.
 */

import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { Check, Lightbulb, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { OP_GROUPS, type OperationOption } from './columnBoard.helpers';
import type { OpText } from './useOpText';

export interface OperationPickerProps {
  title: string;
  options: OperationOption[];
  /** Keys of `options` to show first. */
  recommended: string[];
  /** How many columns were asked for (to say when one fits only some). */
  total: number;
  text: OpText;
  /** Offers "No changes" when given; `noneActive` marks it as the current state. */
  onNone?: () => void;
  noneActive?: boolean;
  onPick: (option: OperationOption) => void;
  onClose: () => void;
}

export function OperationPicker({
  title,
  options,
  recommended,
  total,
  text,
  onNone,
  noneActive = false,
  onPick,
  onClose,
}: OperationPickerProps) {
  const { t } = useTranslation('studio');
  const headingId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    rootRef.current?.querySelector<HTMLElement>('[data-op-option]')?.focus({ preventScroll: true });
  }, []);

  const first = options.filter((o) => recommended.includes(o.key) && !o.applied);
  const firstKeys = new Set(first.map((o) => o.key));
  const rest = options.filter((o) => !firstKeys.has(o.key));
  const unusual = rest.filter((o) => !o.usual);
  const shown = showAll ? rest : rest.filter((o) => o.usual);
  const groups = OP_GROUPS.map((g) => [g, shown.filter((o) => o.group === g)] as const).filter(
    ([, list]) => list.length > 0,
  );

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      onClose();
      return;
    }
    const all = [...(rootRef.current?.querySelectorAll<HTMLElement>('[data-op-option]') ?? [])];
    const i = all.indexOf(document.activeElement as HTMLElement);
    if (i < 0) return;
    let to = -1;
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight') to = (i + 1) % all.length;
    else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') to = (i - 1 + all.length) % all.length;
    else if (e.key === 'Home') to = 0;
    else if (e.key === 'End') to = all.length - 1;
    if (to < 0) return;
    e.preventDefault();
    all[to]!.focus();
  }

  /** What picking any of these would take the place of, said once per group. */
  function swapNote(list: OperationOption[]): string | undefined {
    const swapped = list.find((o) => o.replaces)?.replaces;
    return swapped ? t('picker.replaces', { op: text.name(swapped.step) }) : undefined;
  }

  const optionButton = (o: OperationOption, star = false) => (
    <OptionButton
      key={o.key}
      name={text.name({ type: o.type, params: o.preset })}
      what={text.what({ type: o.type, params: o.preset })}
      active={o.applied}
      star={star}
      note={
        total > 1 && o.columns.length < total
          ? t('picker.partial', { count: o.columns.length, total })
          : null
      }
      onClick={() => (o.applied ? onClose() : onPick(o))}
    />
  );

  return (
    <div
      ref={rootRef}
      role="group"
      aria-labelledby={headingId}
      data-testid="operation-picker"
      onKeyDown={onKeyDown}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 id={headingId} className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">
            {title}
          </h3>
          <p className="mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400">{t('picker.lead')}</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="inline-flex shrink-0 items-center gap-1 rounded-[8px] px-2 py-1.5 text-[12.5px] font-medium text-ink-600 hover:bg-ink-100 hover:text-ink-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-ink-300 dark:hover:bg-ink-800 dark:hover:text-ink-50"
        >
          <X size={14} aria-hidden />
          {t('picker.close')}
        </button>
      </div>

      {options.length === 0 && (
        <p className="mt-3 text-[13px] text-ink-500 dark:text-ink-400">{t('picker.none')}</p>
      )}

      {first.length > 0 && (
        <Group label={t('picker.recommended')} star>
          {first.map((o) => optionButton(o, true))}
        </Group>
      )}
      {onNone && (
        <div className="mt-3">
          <OptionButton
            name={t('board.noChanges')}
            what={t('board.noChangesWhat')}
            active={noneActive}
            onClick={onNone}
          />
        </div>
      )}
      {groups.map(([group, list]) => (
        <Group key={group} label={t(`picker.groups.${group}`)} note={swapNote(list)}>
          {list.map((o) => optionButton(o))}
        </Group>
      ))}

      {unusual.length > 0 && (
        <button
          type="button"
          aria-expanded={showAll}
          onClick={() => setShowAll((v) => !v)}
          className="mt-3 rounded-[8px] px-2 py-1.5 text-[12.5px] font-medium text-accent-700 hover:bg-accent-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-accent-300 dark:hover:bg-accent-500/10"
        >
          {showAll ? t('picker.less') : t('picker.more', { count: unusual.length })}
        </button>
      )}
    </div>
  );
}

function Group({
  label,
  note,
  star,
  children,
}: {
  label: string;
  note?: string;
  star?: boolean;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div role="group" aria-labelledby={id} className="mt-3">
      <p
        id={id}
        className={`mb-1.5 flex items-center gap-1.5 text-[12px] font-semibold ${
          star ? 'text-accent-700 dark:text-accent-300' : 'text-ink-600 dark:text-ink-300'
        }`}
      >
        {star && <Lightbulb size={13} aria-hidden />}
        {label}
        {note && <span className="font-normal text-ink-500 dark:text-ink-400">{note}</span>}
      </p>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 2xl:grid-cols-3">{children}</div>
    </div>
  );
}

function OptionButton({
  name,
  what,
  active,
  star,
  note,
  onClick,
}: {
  name: string;
  what: string;
  active: boolean;
  star?: boolean;
  note?: string | null;
  onClick: () => void;
}) {
  const { t } = useTranslation('studio');
  return (
    <button
      type="button"
      data-op-option
      aria-pressed={active}
      onClick={onClick}
      className={`flex w-full items-start gap-2 rounded-[10px] border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
        active
          ? 'border-accent-500 bg-accent-50 dark:border-accent-500 dark:bg-accent-500/10'
          : star
            ? 'border-accent-200 bg-accent-50/50 hover:border-accent-500 dark:border-accent-900 dark:bg-accent-500/5 dark:hover:border-accent-500'
            : 'border-[#ececef] bg-white hover:border-accent-400 hover:bg-accent-50/40 dark:border-ink-700 dark:bg-ink-900 dark:hover:border-accent-500 dark:hover:bg-accent-500/5'
      }`}
    >
      <span className="min-w-0 flex-1">
        <span className="block text-[13px] font-medium text-ink-900 dark:text-ink-50">{name}</span>
        <span className="mt-0.5 block text-[12px] leading-snug text-ink-500 dark:text-ink-400">
          {what}
        </span>
        {note && (
          <span className="mt-1 block text-[12px] leading-snug text-accent-700 dark:text-accent-300">
            {note}
          </span>
        )}
      </span>
      {active && (
        <span className="mt-0.5 inline-flex shrink-0 items-center gap-1 text-[11.5px] font-medium text-accent-700 dark:text-accent-300">
          <Check size={13} aria-hidden />
          {t('picker.applied')}
        </span>
      )}
    </button>
  );
}
