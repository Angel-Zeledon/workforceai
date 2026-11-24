/**
 * The heart of the pipeline editor: one row per dataset column, with what it
 * looks like and the transformations it goes through, in order. Choosing,
 * changing and removing happen inside the row (one row open at a time);
 * several rows can be ticked to choose for all of them.
 *
 * It never scrolls on its own: the page does. Below `md` rows become cards.
 */

import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react';
import { ChevronRight, CircleAlert, Lightbulb, Plus, Search, SlidersHorizontal, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { DatasetColumn } from '@/api/endpoints';
import type {
  PipelineSpecStep,
  PipelineStepPreviewResponse,
  StepCard,
  StepRecommendation,
} from '@/api/types';
import { formatInteger, formatPercent } from '@/i18n/format';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { useIsDesktop } from '@/hooks/useMediaQuery';
import { KindIcon, KindLabel } from './ColumnKind';
import { KIND_KEYS, kindKey, type KindKey } from './columnKind.helpers';
import { ColumnOpPanel } from './ColumnOpPanel';
import {
  applyOperation,
  applyRecommendations,
  boardRows,
  clearColumns,
  columnSuggestions,
  operationOptions,
  newColumnsKey,
  operationParams,
  opKey,
  type BoardRow,
  type ColumnOp,
  type OperationOption,
} from './columnBoard.helpers';
import { OperationPicker } from './OperationPicker';
import { newStepId } from './PipelineStudio.helpers';
import { recommendationReasonText } from './recommendationText';
import type { PreviewFn } from './StepPreview';
import type { WizardContext } from './stepWizard.helpers';
import type { OpText } from './useOpText';
import { WithHelp } from '@/components/ui/HelpTip';

export interface ColumnBoardProps {
  steps: PipelineSpecStep[];
  profileColumns: DatasetColumn[];
  /** Operations offered (already limited to forecasting ones if needed). */
  catalog: StepCard[];
  catalogById: Map<string, StepCard>;
  ctx: WizardContext;
  text: OpText;
  recommendations: StepRecommendation[];
  /** Message per step that would fail. */
  problems: Record<string, string>;
  /** New columns a step is known to make of a column (`newColumnsKey`), from
   *  the previews seen so far. */
  newColumns: Record<string, string[]>;
  modelIds?: string[];
  metricIds?: string[];
  onPreview?: PreviewFn;
  onPreviewResult?: (stepId: string, column: string, result: PipelineStepPreviewResponse) => void;
  /** New pipeline; `undo` is the message of the undo notice, if any. */
  onChange: (steps: PipelineSpecStep[], undo?: string) => void;
  onOpenStep: (stepId: string) => void;
  disabled?: boolean;
}

type OpenRow = { column: string; seq: number } & ({ mode: 'choose' } | { mode: 'op'; stepId: string });

/** Where the keyboard focus goes after a panel closes. */
type FocusTarget = 'bulk' | { column: string; stepId?: string };

/** Operations that need the user to type something: open them when picked. */
const NEEDS_INPUT = new Set(['rename_columns', 'change_dtype', 'imputation:constant']);
const MAX_SAMPLES = 3;

export function ColumnBoard({
  steps,
  profileColumns,
  catalog,
  catalogById,
  ctx,
  text,
  recommendations,
  problems,
  newColumns,
  modelIds,
  metricIds,
  onPreview,
  onPreviewResult,
  onChange,
  onOpenStep,
  disabled,
}: ColumnBoardProps) {
  const { t } = useTranslation('studio');
  const desktop = useIsDesktop();
  const uid = useId();
  const rootRef = useRef<HTMLElement>(null);
  const [query, setQuery] = useState('');
  const [kind, setKind] = useState<KindKey | 'all'>('all');
  const [selected, setSelected] = useState<string[]>([]);
  const [bulkOpen, setBulkOpen] = useState(false);
  const [open, setOpen] = useState<OpenRow | null>(null);
  const seq = useRef(0);
  const focusNext = useRef<FocusTarget | null>(null);

  const rows = useMemo(
    () => boardRows(profileColumns, steps, catalogById, ctx),
    [profileColumns, steps, catalogById, ctx],
  );
  const suggestions = useMemo(
    () =>
      new Map(
        rows.map((r) => [r.name, columnSuggestions(r, recommendations, catalogById, ctx)] as const),
      ),
    [rows, recommendations, catalogById, ctx],
  );
  const suggestionCount = [...suggestions.values()].reduce((n, s) => n + s.length, 0);

  const kinds = KIND_KEYS.map(
    (k) => [k, rows.filter((r) => kindKey(r.column.kind) === k).length] as const,
  ).filter(([, n]) => n > 0);
  const q = query.trim().toLowerCase();
  const shown = rows.filter(
    (r) =>
      (kind === 'all' || kindKey(r.column.kind) === kind) &&
      (q === '' || r.name.toLowerCase().includes(q) || r.current.toLowerCase().includes(q)),
  );
  const selectable = shown.filter((r) => !r.block);
  const picked = rows.filter((r) => selected.includes(r.name) && !r.block);
  const allShownPicked = selectable.length > 0 && selectable.every((r) => selected.includes(r.name));

  // Put the focus back where the user was after a panel closes.
  useEffect(() => {
    const target = focusNext.current;
    const root = rootRef.current;
    if (!target || !root) return;
    focusNext.current = null;
    const find = (scope: ParentNode, selector: string, test?: (el: HTMLElement) => boolean) =>
      [...scope.querySelectorAll<HTMLElement>(selector)].find((el) => !test || test(el));
    if (target === 'bulk') {
      find(root, '[data-bulk-choose]')?.focus({ preventScroll: true });
      return;
    }
    const row = find(root, '[data-row]', (el) => el.dataset.row === target.column);
    if (!row) return;
    const chip = target.stepId
      ? find(row, '[data-chip]', (el) => el.dataset.chip === target.stepId)
      : undefined;
    (chip ?? find(row, '[data-choose]'))?.focus({ preventScroll: true });
  });

  function openChoose(column: string) {
    setBulkOpen(false);
    setOpen((o) =>
      o?.column === column && o.mode === 'choose' ? null : { column, mode: 'choose', seq: ++seq.current },
    );
  }

  function openOp(column: string, stepId: string) {
    setBulkOpen(false);
    setOpen((o) =>
      o?.column === column && o.mode === 'op' && o.stepId === stepId
        ? null
        : { column, mode: 'op', stepId, seq: ++seq.current },
    );
  }

  function closeRow() {
    if (open) {
      focusNext.current = {
        column: open.column,
        stepId: open.mode === 'op' ? open.stepId : undefined,
      };
    }
    setOpen(null);
  }

  function pick(row: BoardRow, option: OperationOption) {
    const r = applyOperation(
      steps,
      [row.name],
      { type: option.type, params: operationParams(option.card, option.preset, row.current) },
      { catalogById, ctx, newId: newStepId },
    );
    onChange(
      r.steps,
      option.replaces
        ? t('undo.replaced', {
            op: text.name({ type: option.type, params: option.preset }),
            previous: text.name(option.replaces.step),
            name: row.name,
          })
        : undefined,
    );
    const stepId = r.stepIdByColumn[row.name];
    if (stepId && NEEDS_INPUT.has(option.key)) {
      setOpen({ column: row.name, mode: 'op', stepId, seq: ++seq.current });
      return;
    }
    if (stepId) focusNext.current = { column: row.name, stepId };
    setOpen(null);
  }

  function applySuggestion(row: BoardRow, rec: StepRecommendation) {
    const r = applyOperation(steps, [row.name], rec.step, {
      catalogById,
      ctx,
      newId: newStepId,
      // The id is the recommendation's own only when it covers this column alone.
      preferredId: rec.step.columns.length === 1 ? rec.step.id : undefined,
    });
    onChange(r.steps);
    const stepId = r.stepIdByColumn[row.name];
    if (stepId) focusNext.current = { column: row.name, stepId };
  }

  function applyAll() {
    const r = applyRecommendations(steps, recommendations, profileColumns, {
      catalogById,
      ctx,
      newId: newStepId,
    });
    if (r.columns.length === 0) return;
    setOpen(null);
    onChange(r.steps, t('undo.applied', { count: r.columns.length }));
  }

  function pickMany(option: OperationOption) {
    const r = applyOperation(
      steps,
      option.columns,
      { type: option.type, params: operationParams(option.card, option.preset, '') },
      { catalogById, ctx, newId: newStepId },
    );
    onChange(r.steps, t('undo.applied', { count: option.columns.length }));
    setBulkOpen(false);
    focusNext.current = 'bulk';
  }

  function clearMany() {
    setBulkOpen(false);
    setOpen(null);
    onChange(
      clearColumns(
        steps,
        picked.map((r) => r.name),
        catalogById,
      ),
      t('undo.cleared', { count: picked.length }),
    );
  }

  function clearRow(row: BoardRow) {
    if (row.ops.length > 0) {
      onChange(clearColumns(steps, [row.name], catalogById), t('undo.cleared', { count: 1 }));
    }
    focusNext.current = { column: row.name };
    setOpen(null);
  }

  function toggle(name: string) {
    setSelected((s) => (s.includes(name) ? s.filter((x) => x !== name) : [...s, name]));
  }

  function toggleAllShown() {
    const names = selectable.map((r) => r.name);
    setSelected((s) =>
      allShownPicked ? s.filter((x) => !names.includes(x)) : [...new Set([...s, ...names])],
    );
  }

  const bulkOptions = bulkOpen ? operationOptions(picked, catalog, catalogById, ctx) : [];

  return (
    <section ref={rootRef} aria-labelledby={`${uid}-title`} className="min-w-0" data-testid="column-board">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-72">
          <h2
            id={`${uid}-title`}
            tabIndex={-1}
            data-stage-heading
            className="text-[17px] font-semibold text-ink-900 focus:outline-none dark:text-ink-50"
          >
            {t('board.title')}
          </h2>
          <p className="mt-0.5 text-[13px] text-ink-600 dark:text-ink-300">{t('board.lead')}</p>
        </div>
        {suggestionCount > 0 && (
          <Button icon={Lightbulb} disabled={disabled} onClick={applyAll}>
            {t('board.applyAll', { count: suggestionCount })}
          </Button>
        )}
      </div>

      <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
        <label className="relative block sm:w-56">
          <span className="sr-only">{t('board.searchAria')}</span>
          <Search
            size={14}
            aria-hidden
            className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-500 dark:text-ink-400"
          />
          <input
            type="search"
            className="input !py-1.5 pl-8 text-[13px]"
            placeholder={t('board.search')}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        {kinds.length > 1 && (
          <div role="group" aria-label={t('board.filterAria')} className="flex flex-wrap items-center gap-1">
            <FilterChip active={kind === 'all'} onClick={() => setKind('all')} count={rows.length}>
              {t('board.filterAll')}
            </FilterChip>
            {kinds.map(([k, n]) => (
              <FilterChip key={k} active={kind === k} onClick={() => setKind(k)} count={n}>
                {t(`board.kindsPlural.${k}`)}
              </FilterChip>
            ))}
          </div>
        )}
      </div>

      {picked.length > 0 && (
        <div
          role="region"
          aria-label={t('board.bulkBarAria')}
          data-testid="bulk-bar"
          className={`z-[5] mt-3 rounded-[12px] border border-accent-300 bg-accent-50 px-3 py-2.5 shadow-soft-2 dark:border-accent-800 dark:bg-accent-950 ${
            bulkOpen ? '' : 'sticky top-[calc(var(--pipe-top,0px)+8px)]'
          }`}
        >
          <div className="flex flex-wrap items-center gap-2">
            <span className="mr-auto text-[13px] font-semibold text-accent-900 dark:text-accent-100" aria-live="polite">
              {t('board.selected', { count: picked.length })}
            </span>
            <Button
              variant="primary"
              data-bulk-choose
              aria-expanded={bulkOpen}
              disabled={disabled}
              onClick={() => {
                setOpen(null);
                setBulkOpen((v) => !v);
              }}
            >
              {t('board.bulkChoose', { count: picked.length })}
            </Button>
            {picked.some((r) => r.ops.length > 0) && (
              <Button disabled={disabled} onClick={clearMany}>
                {t('board.bulkClear')}
              </Button>
            )}
            <Button
              variant="ghost"
              icon={X}
              onClick={() => {
                setSelected([]);
                setBulkOpen(false);
              }}
            >
              {t('board.bulkCancel')}
            </Button>
          </div>
          {bulkOpen && (
            <div className="mt-3 rounded-[10px] bg-white p-3 dark:bg-ink-900">
              <OperationPicker
                title={t('picker.titleMany', { count: picked.length })}
                options={bulkOptions}
                recommended={[]}
                total={picked.length}
                text={text}
                onPick={pickMany}
                onClose={() => {
                  setBulkOpen(false);
                  focusNext.current = 'bulk';
                }}
              />
            </div>
          )}
        </div>
      )}

      <div className="mt-3 rounded-[12px] border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
        {!desktop && (
          <label className="flex items-center gap-2.5 border-b border-[#ececef] px-3 py-2 text-[12.5px] text-ink-600 dark:border-ink-800 dark:text-ink-300">
            <Checkbox
              checked={allShownPicked}
              disabled={selectable.length === 0}
              onChange={toggleAllShown}
              aria-label={t('board.selectAll', { count: selectable.length })}
            />
            {t('board.selectAll', { count: selectable.length })}
          </label>
        )}
        <table className="block w-full md:table md:table-fixed" aria-label={t('board.tableAria')}>
          <colgroup className="hidden md:table-column-group">
            <col className="w-[40px]" />
            <col className="w-[26%]" />
            <col className="w-[23%]" />
            <col />
          </colgroup>
          <thead className="hidden md:table-header-group">
            <tr className="border-b border-[#ececef] text-left text-[12px] font-medium text-ink-500 dark:border-ink-800 dark:text-ink-400">
              <th scope="col" className="py-2 pl-3 align-middle">
                <Checkbox
                  checked={allShownPicked}
                  disabled={selectable.length === 0}
                  onChange={toggleAllShown}
                  aria-label={t('board.selectAll', { count: selectable.length })}
                />
              </th>
              <th scope="col" className="px-2 py-2 font-medium">{t('board.headColumn')}</th>
              <th scope="col" className="px-2 py-2 font-medium">
                <WithHelp id="studio.valuesColumn">{t('board.headValues')}</WithHelp>
              </th>
              <th scope="col" className="px-2 py-2 font-medium">
                <WithHelp id="studio.columnOperations">{t('board.headOps')}</WithHelp>
              </th>
            </tr>
          </thead>
          <tbody className="block divide-y divide-[#ececef] dark:divide-ink-800 md:table-row-group">
            {shown.length === 0 && (
              <tr className="block md:table-row">
                <td colSpan={4} className="block px-3 py-6 text-center text-[13px] text-ink-500 dark:text-ink-400 md:table-cell">
                  {t('board.noMatches')}
                </td>
              </tr>
            )}
            {shown.map((row) => {
              const isOpen = open?.column === row.name;
              const openStepId = isOpen && open.mode === 'op' ? open.stepId : null;
              const panelId = `${uid}-panel-${rows.indexOf(row)}`;
              return (
                <RowGroup
                  key={row.name}
                  row={row}
                  selected={selected.includes(row.name)}
                  isOpen={isOpen}
                  openStepId={openStepId}
                  chooseOpen={isOpen && open.mode === 'choose'}
                  panelId={panelId}
                  suggestions={suggestions.get(row.name) ?? []}
                  text={text}
                  catalogById={catalogById}
                  problems={problems}
                  newColumns={newColumns}
                  disabled={disabled}
                  onToggle={() => toggle(row.name)}
                  onChoose={() => openChoose(row.name)}
                  onChip={(id) => openOp(row.name, id)}
                  onSuggestion={(rec) => applySuggestion(row, rec)}
                >
                  {isOpen && open.mode === 'choose' && (
                    <OperationPicker
                      key={open.seq}
                      title={t('picker.title', { name: row.name })}
                      options={operationOptions([row], catalog, catalogById, ctx)}
                      recommended={(suggestions.get(row.name) ?? []).map((r) => opKey(r.step))}
                      total={1}
                      text={text}
                      noneActive={row.ops.length === 0}
                      onNone={() => clearRow(row)}
                      onPick={(o) => pick(row, o)}
                      onClose={closeRow}
                    />
                  )}
                  {isOpen && open.mode === 'op' && (
                    <ColumnOpPanel
                      key={open.seq}
                      row={row}
                      stepId={open.stepId}
                      steps={steps}
                      catalog={catalog}
                      catalogById={catalogById}
                      profileColumns={profileColumns}
                      ctx={ctx}
                      text={text}
                      problem={problems[open.stepId]}
                      modelIds={modelIds}
                      metricIds={metricIds}
                      onPreview={onPreview}
                      onPreviewResult={onPreviewResult}
                      onChange={onChange}
                      onStepId={(stepId) => setOpen({ ...open, stepId })}
                      onOpenStep={onOpenStep}
                      onClose={closeRow}
                      disabled={disabled}
                    />
                  )}
                </RowGroup>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function FilterChip({
  active,
  count,
  onClick,
  children,
}: {
  active: boolean;
  count: number;
  onClick: () => void;
  children: string;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={`rounded-full border px-2.5 py-1 text-[12.5px] font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
        active
          ? 'border-ink-900 bg-ink-900 text-white dark:border-ink-100 dark:bg-ink-100 dark:text-ink-900'
          : 'border-ink-200 bg-white text-ink-700 hover:bg-ink-50 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-200 dark:hover:bg-ink-800'
      }`}
    >
      {children} <span className={active ? 'opacity-80' : 'text-ink-500 dark:text-ink-400'}>{count}</span>
    </button>
  );
}

interface RowGroupProps {
  row: BoardRow;
  selected: boolean;
  isOpen: boolean;
  openStepId: string | null;
  chooseOpen: boolean;
  panelId: string;
  suggestions: StepRecommendation[];
  text: OpText;
  catalogById: Map<string, StepCard>;
  problems: Record<string, string>;
  newColumns: Record<string, string[]>;
  disabled?: boolean;
  onToggle: () => void;
  onChoose: () => void;
  onChip: (stepId: string) => void;
  onSuggestion: (rec: StepRecommendation) => void;
  /** The open panel, if any. */
  children?: ReactNode;
}

function RowGroup({
  row,
  selected,
  isOpen,
  openStepId,
  chooseOpen,
  panelId,
  suggestions,
  text,
  catalogById,
  problems,
  newColumns,
  disabled,
  onToggle,
  onChoose,
  onChip,
  onSuggestion,
  children,
}: RowGroupProps) {
  const { t } = useTranslation('studio');
  const { t: tRuns } = useTranslation('runs');
  const c = row.column;
  const samples = c.sample_values
    .filter((v) => v !== null && v !== '')
    .filter((v, i, all) => all.findIndex((x) => x === v) === i)
    .slice(0, MAX_SAMPLES)
    .map(String);
  const ownNew = row.consumedBy
    ? (newColumns[newColumnsKey(row.consumedBy.step.id, row.consumedBy.name)] ?? [])
    : [];
  const tone = isOpen
    ? 'bg-accent-50/50 dark:bg-accent-500/5'
    : selected
      ? 'bg-accent-50/40 dark:bg-accent-500/5'
      : row.block
        ? 'bg-ink-50/70 dark:bg-ink-950/30'
        : '';

  return (
    <>
      <tr
        data-row={row.name}
        className={`grid grid-cols-[28px_minmax(0,1fr)] gap-y-2 px-3 py-3 md:table-row md:p-0 ${tone}`}
      >
        <td className="block pt-1.5 md:table-cell md:py-3 md:pl-3 md:align-top">
          {!row.block && (
            <Checkbox
              checked={selected}
              disabled={disabled}
              onChange={onToggle}
              aria-label={t('board.selectRow', { name: row.name })}
            />
          )}
        </td>
        <th
          scope="row"
          className="block text-left font-normal md:table-cell md:px-2 md:py-2.5 md:align-top"
        >
          <span className="flex items-start gap-2.5">
            <KindIcon kind={c.kind} />
            <span className="min-w-0">
              <span className="block break-words font-mono text-[13px] font-semibold text-ink-900 dark:text-ink-50">
                {row.name}
              </span>
              <span className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[12px] text-ink-500 dark:text-ink-400">
                <KindLabel kind={c.kind} />
                {row.block === 'target' && (
                  <WithHelp id="terms.target">
                    <span className="pill-accent !text-[11px]">{t('board.badges.target')}</span>
                  </WithHelp>
                )}
                {row.isTargetSeries && (
                  <WithHelp id="studio.targetSeries">
                    <span className="pill-accent !text-[11px]">{t('board.badges.targetSeries')}</span>
                  </WithHelp>
                )}
                {row.block === 'dateIndex' && (
                  <WithHelp id="studio.dateIndex">
                    <span className="pill-accent !text-[11px]">{t('board.badges.dateIndex')}</span>
                  </WithHelp>
                )}
                {c.is_id_like && !row.block && (
                  <WithHelp id="studio.idLikeColumn">
                    <span className="pill-warn !text-[11px]">{t('board.badges.idLike')}</span>
                  </WithHelp>
                )}
                {c.is_constant && !row.block && (
                  <WithHelp id="studio.constantColumn">
                    <span className="pill-warn !text-[11px]">{t('board.badges.constant')}</span>
                  </WithHelp>
                )}
              </span>
            </span>
          </span>
        </th>
        <td className="col-start-2 block min-w-0 md:table-cell md:px-2 md:py-3 md:align-top">
          <p
            className="truncate text-[12.5px] text-ink-700 dark:text-ink-200"
            title={samples.join(', ') || undefined}
          >
            {samples.length > 0 ? (
              <span className="font-mono">{samples.join(', ')}</span>
            ) : (
              <span className="text-ink-500 dark:text-ink-400">{t('board.noSample')}</span>
            )}
          </p>
          <p className="mt-0.5 flex flex-wrap gap-x-2 text-[12px] text-ink-500 dark:text-ink-400">
            <span>{t('board.distinct', { count: c.unique, formatted: formatInteger(c.unique) })}</span>
            {c.missing_pct > 0 && (
              <span className="font-medium text-warn-700 dark:text-warn-400">
                {t('board.missing', { pct: formatPercent(c.missing_pct, c.missing_pct < 0.01 ? 1 : 0) })}
              </span>
            )}
          </p>
        </td>
        <td className="col-start-2 block min-w-0 md:table-cell md:px-2 md:py-2.5 md:pr-3 md:align-top">
          {row.block ? (
            <p className="pt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400">
              {t(`board.blocked.${row.block}`)}
            </p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-x-1 gap-y-1.5">
                {row.ops.length === 0 && (
                  <span className="mr-1.5 text-[12.5px] text-ink-500 dark:text-ink-400">
                    {t('board.noChanges')}
                  </span>
                )}
                {row.ops.map((op, i) => (
                  <OpChip
                    key={op.step.id}
                    op={op}
                    first={i === 0}
                    open={openStepId === op.step.id}
                    panelId={panelId}
                    label={text.chip(op.step, op.name)}
                    aria={t('board.chipAria', {
                      op: text.chip(op.step, op.name),
                      index: op.index + 1,
                      name: row.name,
                    })}
                    problem={problems[op.step.id]}
                    onClick={() => onChip(op.step.id)}
                  />
                ))}
                <button
                  type="button"
                  data-choose
                  aria-expanded={chooseOpen}
                  aria-controls={chooseOpen ? panelId : undefined}
                  aria-label={t('board.chooseAria', { name: row.name })}
                  disabled={disabled}
                  onClick={onChoose}
                  className={`inline-flex items-center gap-1 rounded-[8px] border px-2 py-1 text-[12.5px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 disabled:opacity-50 ${
                    chooseOpen
                      ? 'border-accent-600 bg-accent-600 text-white'
                      : row.ops.length === 0
                        ? 'border-ink-300 bg-white text-ink-800 hover:border-accent-500 hover:text-accent-700 dark:border-ink-600 dark:bg-ink-900 dark:text-ink-100 dark:hover:border-accent-400 dark:hover:text-accent-300'
                        : 'border-transparent text-accent-700 hover:bg-accent-50 dark:text-accent-300 dark:hover:bg-accent-500/10'
                  }`}
                >
                  {row.ops.length > 0 && <Plus size={13} aria-hidden />}
                  {row.ops.length === 0 ? t('board.choose') : t('board.another')}
                </button>
              </div>
              {ownNew.length > 0 && (
                <p className="mt-1.5 break-words text-[12px] text-ink-500 dark:text-ink-400">
                  {ownNew.length <= 4
                    ? t('board.replacedBy', { names: ownNew.join(', ') })
                    : t('board.replacedByMany', {
                        count: ownNew.length,
                        names: ownNew.slice(0, 4).join(', '),
                      })}
                </p>
              )}
              {suggestions.map((rec) => {
                const card = catalogById.get(rec.step.type);
                const name = text.name(rec.step);
                return (
                  <p
                    key={rec.rule}
                    data-testid="row-suggestion"
                    className="mt-1.5 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[12.5px] text-ink-600 dark:text-ink-300"
                  >
                    <Lightbulb size={13} aria-hidden className="shrink-0 text-accent-600 dark:text-accent-400" />
                    <span>
                      {t('board.suggested')} <span className="font-medium">{name}</span>
                    </span>
                    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
                      <button
                        type="button"
                        disabled={disabled || !card}
                        aria-label={t('board.applyAria', { op: name, name: row.name })}
                        onClick={() => onSuggestion(rec)}
                        className="rounded-[6px] px-1.5 py-0.5 font-semibold text-accent-700 hover:bg-accent-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 disabled:opacity-50 dark:text-accent-300 dark:hover:bg-accent-500/10"
                      >
                        {t('board.apply')}
                      </button>
                      <InfoTooltip label={t('board.whyAria', { op: name })}>
                        {recommendationReasonText(rec, tRuns)}
                      </InfoTooltip>
                    </span>
                  </p>
                );
              })}
            </>
          )}
        </td>
      </tr>
      {isOpen && (
        <tr className="block md:table-row">
          <td colSpan={4} id={panelId} className="block bg-accent-50/50 p-2 pt-0 dark:bg-accent-500/5 md:table-cell md:p-3 md:pt-0">
            <div className="rounded-[10px] border border-accent-300 bg-white p-3 sm:p-4 dark:border-accent-800 dark:bg-ink-900">
              {children}
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

function OpChip({
  op,
  first,
  open,
  panelId,
  label,
  aria,
  problem,
  onClick,
}: {
  op: ColumnOp;
  first: boolean;
  open: boolean;
  panelId: string;
  label: string;
  aria: string;
  problem?: string;
  onClick: () => void;
}) {
  const { t } = useTranslation('studio');
  const off = !op.step.enabled;
  return (
    <span className="inline-flex max-w-full items-center gap-1">
      {!first && <ChevronRight size={13} aria-hidden className="shrink-0 text-ink-400 dark:text-ink-500" />}
      <button
        type="button"
        data-chip={op.step.id}
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        aria-label={[aria, off ? t('board.chipOff') : null, problem ? t('board.chipProblem') : null]
          .filter(Boolean)
          .join(', ')}
        onClick={onClick}
        className={`inline-flex min-w-0 items-center gap-1.5 rounded-[8px] border px-2 py-1 text-[12.5px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
          open
            ? 'border-accent-600 bg-accent-600 text-white'
            : problem
              ? 'border-danger-300 bg-danger-50 text-danger-700 hover:border-danger-500 dark:border-danger-500/50 dark:bg-danger-500/10 dark:text-danger-300'
              : off
                ? 'border-dashed border-ink-300 bg-white text-ink-500 hover:border-ink-500 dark:border-ink-600 dark:bg-ink-900 dark:text-ink-400'
                : 'border-accent-200 bg-accent-50 text-accent-800 hover:border-accent-500 dark:border-accent-800 dark:bg-accent-500/15 dark:text-accent-200 dark:hover:border-accent-400'
        }`}
      >
        {problem ? (
          <CircleAlert size={13} aria-hidden className="shrink-0" />
        ) : (
          <SlidersHorizontal size={12} aria-hidden className="shrink-0 opacity-70" />
        )}
        <span className={`truncate ${off ? 'line-through' : ''}`}>{label}</span>
      </button>
    </span>
  );
}
