/**
 * One whole step on one screen: what it does (which can be changed for
 * another operation), its columns, its settings and before / after, with Save
 * and Cancel. The draft belongs to the page, so leaving does not lose it.
 */

import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react';
import { ArrowLeft, Check, Search, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, PipelineStepPreviewResponse, StepCard } from '@/api/types';
import { formatInteger, formatPercent } from '@/i18n/format';
import { Button } from '@/components/ui/Button';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { KindIcon, KindLabel } from './ColumnKind';
import { isAcrossColumns, operationVariants, opGroup, opKey } from './columnBoard.helpers';
import { OperationSelect, type SelectableOperation } from './OperationSelect';
import { StepParamsForm } from './StepParamsForm';
import { Note, StepPreview, type PreviewFn } from './StepPreview';
import {
  columnsForStep,
  defaultParams,
  normalizeParams,
  paramErrors,
  pruneIncompatible,
  stepBlockFor,
  stepsWithDraft,
  withDtypeBlocks,
  type ColumnBlock,
  type WizardColumn,
  type WizardContext,
} from './stepWizard.helpers';
import type { OpText } from './useOpText';

export interface StepEditorProps {
  /** The step as saved in the pipeline. */
  step: PipelineSpecStep;
  /** What is being edited (equal to `step` until something changes). */
  draft: PipelineSpecStep;
  steps: PipelineSpecStep[];
  catalog: StepCard[];
  catalogById: Map<string, StepCard>;
  profileColumns: DatasetColumn[];
  ctx: WizardContext;
  text: OpText;
  /** Why the draft cannot be saved, in words; null when it can. */
  problem: string | null;
  modelIds?: string[];
  metricIds?: string[];
  onPreview?: PreviewFn;
  onPreviewResult?: (stepId: string, column: string, result: PipelineStepPreviewResponse) => void;
  onDraft: (draft: PipelineSpecStep) => void;
  onSave: () => void;
  onCancel: () => void;
  /** Leave without deciding (the draft is kept by the page). */
  onBack: () => void;
  onRemove: () => void;
  disabled?: boolean;
}

export function StepEditor({
  step,
  draft,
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
  onDraft,
  onSave,
  onCancel,
  onBack,
  onRemove,
  disabled,
}: StepEditorProps) {
  const { t } = useTranslation('studio');
  const uid = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const rootRef = useRef<HTMLElement>(null);
  /** The columns the user chose, kept while an operation cannot use them all,
   *  so trying another one and coming back loses nothing. */
  const [wanted, setWanted] = useState<string[]>(draft.columns);
  // The step changed underneath (undo, the board, the list): start again from
  // what it has now.
  const stepKey = JSON.stringify(step);
  const [seenKey, setSeenKey] = useState(stepKey);
  if (seenKey !== stepKey) {
    setSeenKey(stepKey);
    setWanted(draft.columns);
  }
  const leftOut = wanted.filter((c) => !draft.columns.includes(c));
  const [rejected, setRejected] = useState(false);
  const index = steps.findIndex((s) => s.id === step.id);

  useEffect(() => {
    headingRef.current?.focus({ preventScroll: true });
    const top = rootRef.current?.getBoundingClientRect().top ?? 0;
    if (top < 0) rootRef.current?.scrollIntoView?.({ block: 'start' });
  }, [step.id]);

  const card = catalogById.get(draft.type);
  const columns = useMemo(
    () => columnsForStep(profileColumns, steps, index, catalogById, ctx),
    [profileColumns, steps, index, catalogById, ctx],
  );
  const pickable = useMemo(
    () => withDtypeBlocks(columns, card, draft.params),
    [columns, card, draft.params],
  );
  const errors = paramErrors(card, draft.params);
  const dirty = JSON.stringify(step) !== JSON.stringify(draft);
  const onTarget = ctx.isForecast && draft.columns.length === 1 && draft.columns[0] === ctx.target;

  // What the step can become: anything that works on at least one of its columns.
  const operations = useMemo<SelectableOperation[]>(() => {
    const selected = columns.filter((c) => wanted.includes(c.name) && !c.block);
    return catalog.flatMap((c) =>
      operationVariants(c).flatMap((preset) => {
        const params = { ...defaultParams(c), ...preset };
        const fits =
          selected.length === 0
            ? stepBlockFor(c, new Set(), ctx, onTarget, params) === null
            : selected.some(
                (col) =>
                  stepBlockFor(c, new Set(col.kind ? [col.kind] : []), ctx, col.isTarget, params) === null,
              );
        if (!fits) return [];
        return [
          {
            key: opKey({ type: c.id, params: preset }),
            type: c.id,
            preset,
            group: opGroup(c),
            across: isAcrossColumns(c),
          },
        ];
      }),
    );
  }, [catalog, columns, wanted, ctx, onTarget]);

  function changeOperation(type: string, preset: Record<string, unknown>) {
    const next = catalogById.get(type);
    if (!next) return;
    let params = { ...defaultParams(next), ...preset };
    if (type === step.type && opKey(step) === opKey({ type, params: preset })) params = { ...step.params };
    const kept = pruneIncompatible(next, wanted, columns, params);
    if (type === 'rename_columns') {
      const mapping = (params.mapping ?? {}) as Record<string, unknown>;
      params.mapping = Object.fromEntries(kept.map((c) => [c, mapping[c] ?? c]));
    }
    setRejected(false);
    onDraft({ ...draft, type, params, columns: kept });
  }

  function changeParams(params: Record<string, unknown>) {
    const kept = pruneIncompatible(card, wanted, columns, params);
    setRejected(false);
    onDraft({ ...draft, params, columns: kept });
  }

  function changeColumns(next: string[]) {
    // Ticking one column does not forget the ones left out; "none" does.
    setWanted((w) => [...w.filter((c) => next.includes(c) || leftOut.includes(c)), ...next.filter((c) => !w.includes(c))]);
    if (next.length === 0) setWanted([]);
    setRejected(false);
    const params =
      draft.type === 'rename_columns'
        ? {
            ...draft.params,
            mapping: Object.fromEntries(
              next.map((c) => [c, ((draft.params.mapping ?? {}) as Record<string, unknown>)[c] ?? c]),
            ),
          }
        : draft.params;
    onDraft({ ...draft, columns: next, params });
  }

  const stored = { ...draft, params: normalizeParams(card, draft.params) };
  const blockedReason = problem ?? (rejected ? t('stepEditor.previewInvalid') : null);

  return (
    <section
      ref={rootRef}
      aria-labelledby={`${uid}-title`}
      data-testid="step-editor"
      className="min-w-0 scroll-mt-[calc(var(--pipe-top,0px)+12px)]"
      onKeyDown={(e) => {
        if (e.key === 'Escape' && !e.defaultPrevented) {
          e.preventDefault();
          onBack();
        }
      }}
    >
      <button
        type="button"
        onClick={onBack}
        className="-ml-2 inline-flex items-center gap-1.5 rounded-[8px] px-2 py-1 text-[13px] font-medium text-accent-700 hover:bg-accent-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-accent-300 dark:hover:bg-accent-500/10"
      >
        <ArrowLeft size={14} aria-hidden />
        {t('stepEditor.back')}
      </button>
      <div className="mt-1.5 rounded-[12px] border border-accent-300 bg-white dark:border-accent-800 dark:bg-ink-900">
        <div className="border-b border-[#ececef] px-4 py-3 dark:border-ink-800">
          <p className="text-[12.5px] text-ink-500 dark:text-ink-400">
            {t('stepEditor.title', { index: index + 1, total: steps.length })}
          </p>
          <h2
            ref={headingRef}
            id={`${uid}-title`}
            tabIndex={-1}
            className="text-[17px] font-semibold text-ink-900 focus:outline-none dark:text-ink-50"
          >
            {text.name(draft)}
          </h2>
          {!draft.enabled && (
            <p className="mt-1 text-[12.5px] text-warn-700 dark:text-warn-400">{t('stepEditor.off')}</p>
          )}
        </div>

        <div className="divide-y divide-[#ececef] dark:divide-ink-800">
          <Part help="studio.stepOperation" label={t('stepEditor.operation')} id={`${uid}-op-h`}>
            <div className="max-w-md">
              <OperationSelect
                id={`${uid}-op`}
                value={{
                  key: opKey(draft),
                  type: draft.type,
                  preset: draft.params,
                  group: card ? opGroup(card) : 'other',
                  across: card ? isAcrossColumns(card) : false,
                }}
                options={operations}
                text={text}
                disabled={disabled}
                describedBy={`${uid}-op-what`}
                labelledBy={`${uid}-op-h`}
                onChange={(o) => changeOperation(o.type, o.preset)}
              />
            </div>
            <p id={`${uid}-op-what`} className="mt-1.5 text-[12.5px] text-ink-600 dark:text-ink-300">
              {text.what(draft)}{' '}
              <span className="text-ink-500 dark:text-ink-400">{t('stepEditor.operationHelp')}</span>
            </p>
            {leftOut.length > 0 && (
              <div className="mt-2">
                <Note tone="warn">
                  {t('stepEditor.dropped', { count: leftOut.length, columns: leftOut.join(', ') })}
                </Note>
              </div>
            )}
          </Part>

          <Part help="studio.stepColumns" label={t('stepEditor.columns')} id={`${uid}-col-h`}>
            <ColumnChecks
              columns={pickable}
              selected={draft.columns}
              steps={steps}
              stepName={(type) => text.name({ type, params: {} })}
              disabled={disabled}
              onChange={changeColumns}
            />
          </Part>

          <Part help="studio.stepSettings" label={t('stepEditor.settings')} id={`${uid}-set-h`}>
            <StepParamsForm
              card={card}
              params={draft.params}
              errors={errors}
              stepColumns={draft.columns}
              columns={columns.filter((c) => !c.block).map((c) => c.name)}
              modelIds={modelIds}
              metricIds={metricIds}
              disabled={disabled}
              onChange={changeParams}
            />
          </Part>

          <Part help="studio.stepResult" label={t('stepEditor.result')} id={`${uid}-prev-h`}>
            <StepPreview
              onPreview={onPreview}
              stepId={step.id}
              steps={stepsWithDraft(steps, { ...stored, enabled: true }, step.id)}
              ready={problem === null}
              onResult={(r) => {
                setRejected(r.status === 'invalid');
                if (draft.columns.length === 1) onPreviewResult?.(step.id, draft.columns[0]!, r);
              }}
            />
          </Part>
        </div>

        <div className="flex flex-wrap items-center gap-2 border-t border-[#ececef] px-4 py-3 dark:border-ink-800">
          <Button
            icon={Trash2}
            disabled={disabled}
            onClick={onRemove}
            className="text-danger-700 dark:text-danger-400"
          >
            {t('stepEditor.remove')}
          </Button>
          <p
            id={`${uid}-why`}
            role="status"
            className={`min-w-0 flex-1 basis-40 text-[12.5px] sm:text-right ${
              blockedReason ? 'text-danger-700 dark:text-danger-400' : 'text-ink-500 dark:text-ink-400'
            }`}
          >
            {blockedReason ?? (dirty ? '' : t('stepEditor.unchanged'))}
          </p>
          <Button onClick={onCancel}>{t('stepEditor.cancel')}</Button>
          <Button
            variant="primary"
            icon={Check}
            disabled={disabled || blockedReason !== null}
            aria-describedby={blockedReason ? `${uid}-why` : undefined}
            onClick={onSave}
          >
            {t('stepEditor.save')}
          </Button>
        </div>
      </div>
    </section>
  );
}

function Part({ label, id, help, children }: { label: string; id: string; help: HelpId; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="px-4 py-3.5">
      <div className="mb-2 flex items-center gap-1.5">
        <h3 id={id} className="text-[13px] font-semibold text-ink-800 dark:text-ink-100">
          {label}
        </h3>
        <HelpTip id={help} />
      </div>
      {children}
    </section>
  );
}

function blockReason(
  block: ColumnBlock,
  steps: PipelineSpecStep[],
  stepName: (type: string) => string,
  t: TFunction<'studio'>,
): string {
  if (block.reason === 'target') return t('stepForm.columns.blocked.target');
  if (block.reason === 'dateIndex') return t('stepForm.columns.blocked.dateIndex');
  if (block.reason === 'dtype') return t('stepForm.columns.blocked.dtype');
  return t('stepForm.columns.blocked.consumed', {
    index: steps.findIndex((s) => s.id === block.byStepId) + 1,
    step: stepName(block.byStepType),
  });
}

/** The step's columns as check boxes; the ones it cannot use say why. */
function ColumnChecks({
  columns,
  selected,
  steps,
  stepName,
  disabled,
  onChange,
}: {
  columns: WizardColumn[];
  selected: string[];
  steps: PipelineSpecStep[];
  stepName: (type: string) => string;
  disabled?: boolean;
  onChange: (next: string[]) => void;
}) {
  const { t } = useTranslation('studio');
  const uid = useId();
  const [filter, setFilter] = useState('');
  const [showBlocked, setShowBlocked] = useState(false);
  const q = filter.trim().toLowerCase();
  const match = (c: WizardColumn) => q === '' || c.name.toLowerCase().includes(q);
  // A selected column that is now blocked stays visible so it can be unticked.
  const usable = columns.filter((c) => (!c.block || selected.includes(c.name)) && match(c));
  const blocked = columns.filter((c) => c.block && !selected.includes(c.name) && match(c));
  const free = columns.filter((c) => !c.block && !c.isTarget);
  // Ticked columns the dataset does not have: they can only be unticked.
  const gone = columns.length > 0 ? selected.filter((n) => !columns.some((c) => c.name === n)) : [];
  const toggle = (name: string) =>
    onChange(selected.includes(name) ? selected.filter((c) => c !== name) : [...selected, name]);

  if (columns.length === 0) {
    return <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('stepForm.columns.none')}</p>;
  }
  return (
    <>
      <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-2">
        {columns.length > 8 && (
          <label className="relative block w-full sm:w-52">
            <span className="sr-only">{t('stepForm.columns.searchAria')}</span>
            <Search
              size={14}
              aria-hidden
              className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-500 dark:text-ink-400"
            />
            <input
              type="search"
              className="input !py-1.5 pl-8 text-[13px]"
              placeholder={t('stepForm.columns.search')}
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
          </label>
        )}
        <span className="text-[12.5px] text-ink-600 dark:text-ink-300" aria-live="polite">
          {t('stepForm.columns.selected', { count: selected.length })}
        </span>
        {free.length > 1 && !free.every((c) => selected.includes(c.name)) && (
          <LinkButton disabled={disabled} onClick={() => onChange([...new Set([...selected, ...free.map((c) => c.name)])])}>
            {t('stepForm.columns.all', { count: free.length })}
          </LinkButton>
        )}
        {selected.length > 0 && (
          <LinkButton disabled={disabled} onClick={() => onChange([])}>
            {t('stepForm.columns.clear')}
          </LinkButton>
        )}
      </div>
      <ul className="grid grid-cols-1 gap-1.5 sm:grid-cols-2 2xl:grid-cols-3">
        {usable.map((c) => (
          <ColumnCheck
            key={c.name}
            id={`${uid}-${c.name}`}
            column={c}
            checked={selected.includes(c.name)}
            reason={c.block ? blockReason(c.block, steps, stepName, t) : null}
            disabled={disabled}
            onToggle={() => toggle(c.name)}
          />
        ))}
      </ul>
      {gone.length > 0 && (
        <ul className="mt-1.5 grid grid-cols-1 gap-1.5 sm:grid-cols-2 2xl:grid-cols-3">
          {gone.map((name) => (
            <GoneColumn
              key={name}
              id={`${uid}-gone-${name}`}
              name={name}
              disabled={disabled}
              onToggle={() => toggle(name)}
            />
          ))}
        </ul>
      )}
      {usable.length === 0 && gone.length === 0 && (
        <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('stepForm.columns.noMatches')}</p>
      )}
      {blocked.length > 0 && (
        <div className="mt-2">
          <LinkButton expanded={showBlocked} onClick={() => setShowBlocked((v) => !v)}>
            {showBlocked
              ? t('stepForm.columns.hideBlocked')
              : t('stepForm.columns.showBlocked', { count: blocked.length })}
          </LinkButton>
          {showBlocked && (
            <ul className="mt-1.5 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
              {blocked.map((c) => (
                <ColumnCheck
                  key={c.name}
                  id={`${uid}-${c.name}`}
                  column={c}
                  checked={false}
                  reason={blockReason(c.block!, steps, stepName, t)}
                  disabled
                  onToggle={() => undefined}
                />
              ))}
            </ul>
          )}
        </div>
      )}
    </>
  );
}

function GoneColumn({
  id,
  name,
  disabled,
  onToggle,
}: {
  id: string;
  name: string;
  disabled?: boolean;
  onToggle: () => void;
}) {
  const { t } = useTranslation('studio');
  return (
    <li className="flex items-start gap-2 rounded-[9px] border border-danger-200 bg-danger-50/50 px-2.5 py-1.5 dark:border-danger-500/40 dark:bg-danger-500/10">
      <input
        id={id}
        type="checkbox"
        className="mt-1 h-4 w-4 shrink-0 accent-accent-600 dark:[color-scheme:dark]"
        checked
        disabled={disabled}
        aria-describedby={`${id}-why`}
        onChange={onToggle}
      />
      <label htmlFor={id} className={`min-w-0 flex-1 ${disabled ? '' : 'cursor-pointer'}`}>
        <span className="block truncate font-mono text-[12.5px] text-ink-900 dark:text-ink-50">{name}</span>
        <span id={`${id}-why`} className="mt-0.5 block text-[12px] leading-snug text-danger-700 dark:text-danger-300">
          {t('stepForm.columns.gone')}
        </span>
      </label>
    </li>
  );
}

function LinkButton({
  onClick,
  disabled,
  expanded,
  children,
}: {
  onClick: () => void;
  disabled?: boolean;
  expanded?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-expanded={expanded}
      className="rounded-[6px] px-1.5 py-0.5 text-[12.5px] font-medium text-accent-700 hover:bg-accent-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 disabled:opacity-50 dark:text-accent-300 dark:hover:bg-accent-500/10"
    >
      {children}
    </button>
  );
}

function ColumnCheck({
  id,
  column: c,
  checked,
  reason,
  disabled,
  onToggle,
}: {
  id: string;
  column: WizardColumn;
  checked: boolean;
  reason: string | null;
  disabled?: boolean;
  onToggle: () => void;
}) {
  const { t } = useTranslation('studio');
  const sample = c.sample.filter((v) => v !== null).slice(0, 5).map(String);
  return (
    <li
      className={`flex items-start gap-2 rounded-[9px] border px-2.5 py-1.5 ${
        checked
          ? 'border-accent-500 bg-accent-50/70 dark:bg-accent-500/10'
          : 'border-[#ececef] dark:border-ink-800'
      } ${disabled && !checked ? 'opacity-70' : ''}`}
    >
      <input
        id={id}
        type="checkbox"
        className="mt-1 h-4 w-4 shrink-0 accent-accent-600 dark:[color-scheme:dark]"
        checked={checked}
        disabled={disabled}
        aria-describedby={reason ? `${id}-why` : undefined}
        onChange={onToggle}
      />
      <label htmlFor={id} className={`min-w-0 flex-1 ${disabled ? '' : 'cursor-pointer'}`}>
        <span className="flex items-center gap-1.5">
          {c.kind && <KindIcon kind={c.kind} size="sm" />}
          <span className="truncate font-mono text-[12.5px] text-ink-900 dark:text-ink-50">{c.name}</span>
        </span>
        {c.isTarget && (
          <span className="pill-accent mt-1 !text-[11px]">{t('stepForm.columns.targetBadge')}</span>
        )}
        {reason && (
          <span id={`${id}-why`} className="mt-0.5 block text-[12px] leading-snug text-ink-600 dark:text-ink-300">
            {reason}
          </span>
        )}
      </label>
      <InfoTooltip label={t('stepForm.columns.aboutColumn', { name: c.name })} className="mt-1">
        <span className="block space-y-1">
          <span className="block font-mono font-medium">{c.name}</span>
          {c.kind && (
            <span className="block">
              <KindLabel kind={c.kind} />
            </span>
          )}
          {c.unique !== null && (
            <span className="block">
              {t('stepForm.columns.unique', { count: c.unique, formatted: formatInteger(c.unique) })}
            </span>
          )}
          {c.missingPct !== null && (
            <span className="block">
              {t('stepForm.columns.missing', { pct: formatPercent(c.missingPct, 1) })}
            </span>
          )}
          <span className="block">
            {sample.length > 0
              ? t('stepForm.columns.sample', { values: sample.join(', ') })
              : t('stepForm.columns.noSample')}
          </span>
        </span>
      </InfoTooltip>
    </li>
  );
}
