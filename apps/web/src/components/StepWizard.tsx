/**
 * Guided editor for one Pipeline Studio transformation step, in four
 * horizontal slides: 1) columns, 2) transformation, 3) settings,
 * 4) preview -> Add / Save.
 *
 * Replaces the old catalog + canvas + config-drawer trio, whose nested
 * scroll boxes trapped the wheel (see `task-stepui-report.md`). This panel
 * never scrolls on its own on desktop: it grows with its content and the
 * page scrolls. Below `md` it is a full-screen sheet whose body is the one
 * scroll area while it is open (the page behind is locked).
 *
 * Choices the server would reject are ruled out up front with a reason
 * (`stepWizard.helpers.ts`): the target / date index / already-consumed
 * columns, transformations that do not fit the selected column types or a
 * forecasting pipeline, and out-of-range settings. The step dict it emits
 * has the unchanged `PipelineSpecStep` shape.
 */

import { useQuery } from '@tanstack/react-query';
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CircleAlert,
  Info,
  Loader2,
  RotateCcw,
  Search,
  X,
} from 'lucide-react';
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { errorMessage } from '@/api/client';
import type { DatasetColumn } from '@/api/endpoints';
import type {
  PipelineSpecStep,
  PipelineStepPreviewResponse,
  StepCard,
  StepParameterCard,
} from '@/api/types';
import { useIsDesktop } from '@/hooks/useMediaQuery';
import { formatDecimal, formatInteger, formatPercent } from '@/i18n/format';
import { stepParamKey, useCatalogLocalizer, useHyperparamLocalizer } from '@/i18n/hyperparams';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { buttonClass } from '@/components/ui/buttonStyles';
import { newStepId } from './PipelineStudio.helpers';
import { StepParamInput } from './StepParamInput';
import { categoryLabel, getCategoryMeta } from './stepCategoryStyle';
import {
  columnSelectionIssue,
  columnsForStep,
  defaultParams,
  formatDefault,
  paramErrors,
  selectedKinds,
  stepBlockFor,
  withDtypeBlocks,
  pruneIncompatible,
  fitParamsToKinds,
  stepsWithDraft,
  type ColumnBlock,
  type StepBlock,
  type WizardColumn,
  type WizardContext,
} from './stepWizard.helpers';
import { acceptedKindsAnyParams } from './stepCompatibility';

export const WIZARD_STEPS = ['columns', 'transform', 'params', 'preview'] as const;
export type WizardStepName = (typeof WIZARD_STEPS)[number];

export interface StepWizardProps {
  /** `edit` replaces the step with `initial.id`; `add` appends a new one. */
  mode: 'add' | 'edit';
  /** Prefill: the step being edited, or a recommended step to adjust. */
  initial: PipelineSpecStep | null;
  /** The pipeline as edited so far (the draft is not in it yet when adding). */
  steps: PipelineSpecStep[];
  /** Transformations offered (already filtered for forecasting). */
  catalog: StepCard[];
  catalogById: Map<string, StepCard>;
  /** Every profiled column, target included: the wizard explains exclusions. */
  profileColumns: DatasetColumn[];
  ctx: WizardContext;
  modelIds?: string[];
  metricIds?: string[];
  startAt?: WizardStepName;
  /** Before/after sample of the draft; omitted when there is no data source. */
  onPreview?: (steps: PipelineSpecStep[], stepId: string) => Promise<PipelineStepPreviewResponse>;
  onSubmit: (step: PipelineSpecStep) => void;
  onCancel: () => void;
}

interface Draft {
  id: string;
  type: string | null;
  columns: string[];
  params: Record<string, unknown>;
  enabled: boolean;
}

const KIND_BADGE: Record<string, string> = {
  numeric: 'bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-300',
  categorical: 'bg-violet-50 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300',
  datetime: 'bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300',
  boolean: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300',
  text: 'bg-pink-50 text-pink-700 dark:bg-pink-500/15 dark:text-pink-300',
  derived: 'bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-300',
};

type KindKey = 'numeric' | 'categorical' | 'datetime' | 'boolean' | 'text' | 'any' | 'derived';

function kindLabel(kind: string, t: TFunction<'studio'>): string {
  const known: KindKey[] = ['numeric', 'categorical', 'datetime', 'boolean', 'text', 'any', 'derived'];
  return known.includes(kind as KindKey) ? t(`wizard.kinds.${kind as KindKey}`) : kind;
}

export function KindBadge({ kind }: { kind: string | null }) {
  const { t } = useTranslation('studio');
  const k = kind ?? 'derived';
  return (
    <span
      className={`inline-flex items-center rounded-[6px] px-1.5 py-px text-[10.5px] font-medium ${
        KIND_BADGE[k] ?? KIND_BADGE.derived
      }`}
    >
      {kindLabel(k, t)}
    </span>
  );
}

function listFormat(items: string[]): string {
  return items.join(', ');
}

function blockReason(
  block: ColumnBlock,
  steps: PipelineSpecStep[],
  stepName: (type: string) => string,
  t: TFunction<'studio'>,
): string {
  if (block.reason === 'target') return t('wizard.columns.blocked.target');
  if (block.reason === 'dateIndex') return t('wizard.columns.blocked.dateIndex');
  if (block.reason === 'dtype') {
    return t('wizard.columns.blocked.dtype', {
      step: stepName(block.stepType),
      allowed: listFormat(block.allowed.map((k) => kindLabel(k, t))),
      kind: kindLabel(block.kind, t),
    });
  }
  const index = steps.findIndex((s) => s.id === block.byStepId) + 1;
  return t('wizard.columns.blocked.consumed', { index, step: stepName(block.byStepType) });
}

function stepBlockReason(block: StepBlock, card: StepCard, t: TFunction<'studio'>): string {
  switch (block.reason) {
    case 'unavailable':
      // Only name a pip command when the server says which extra is missing.
      return card.requires_extra
        ? t('catalog.notInstalledHint', { command: `pip install 'pycaret[${card.requires_extra}]'` })
        : t('wizard.transform.blocked.unavailable');
    case 'notForTimeSeries':
      return t('wizard.transform.blocked.notForTimeSeries');
    case 'notForTarget':
      return t('wizard.transform.blocked.notForTarget');
    case 'dtype':
      return t('wizard.transform.blocked.dtype', {
        allowed: listFormat(block.allowed.map((k) => kindLabel(k, t))),
        offending: listFormat(block.offending.map((k) => kindLabel(k, t))),
      });
  }
}

export function StepWizard({
  mode,
  initial,
  steps,
  catalog,
  catalogById,
  profileColumns,
  ctx,
  modelIds,
  metricIds,
  startAt = 'columns',
  onPreview,
  onSubmit,
  onCancel,
}: StepWizardProps) {
  const { t } = useTranslation('studio');
  const { stepCard } = useCatalogLocalizer();
  const isDesktop = useIsDesktop();
  const titleId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  const [draft, setDraft] = useState<Draft>(() => ({
    id: initial?.id ?? newStepId(),
    type: initial?.type ?? null,
    columns: [...(initial?.columns ?? [])],
    params: { ...(initial?.params ?? {}) },
    enabled: initial?.enabled ?? true,
  }));
  const [current, setCurrent] = useState(() => WIZARD_STEPS.indexOf(startAt));
  const [direction, setDirection] = useState<'next' | 'back'>('next');
  const [attempted, setAttempted] = useState(false);

  const editingIndex = mode === 'edit' ? steps.findIndex((s) => s.id === draft.id) : -1;
  const position = editingIndex >= 0 ? editingIndex : steps.length;

  const columns = useMemo(
    () => columnsForStep(profileColumns, steps, position, catalogById, ctx),
    [profileColumns, steps, position, catalogById, ctx],
  );
  const kinds = useMemo(() => selectedKinds(columns, draft.columns), [columns, draft.columns]);
  const onTarget = ctx.isForecast && draft.columns.length === 1 && draft.columns[0] === ctx.target;
  const columnIssue = columnSelectionIssue(columns, draft.columns);
  const card = draft.type ? catalogById.get(draft.type) : undefined;
  const cardBlock = card ? stepBlockFor(card, kinds, ctx, onTarget, draft.params) : null;
  // Columns the chosen transformation (with its settings) cannot run on.
  const pickerColumns = useMemo(
    () => withDtypeBlocks(columns, card, draft.params),
    [columns, card, draft.params],
  );
  const errors = useMemo(() => paramErrors(card, draft.params), [card, draft.params]);
  const hasParamErrors = Object.keys(errors).length > 0;

  /** Furthest slide the current choices allow (0-based). */
  const reachable = columnIssue
    ? 0
    : !card || cardBlock
      ? 1
      : hasParamErrors
        ? 2
        : 3;

  const stepName = (type: string) => {
    const c = catalogById.get(type);
    return c ? stepCard(c).name : type;
  };

  const draftStep: PipelineSpecStep = {
    id: draft.id,
    type: draft.type ?? '',
    columns: draft.columns,
    params: draft.params,
    enabled: draft.enabled,
  };
  const previewSteps = stepsWithDraft(steps, { ...draftStep, enabled: true }, mode === 'edit' ? draft.id : null);
  const previewKey = JSON.stringify(previewSteps);
  const preview = useQuery({
    queryKey: ['pipeline-step-preview', draft.id, previewKey],
    queryFn: () => onPreview!(previewSteps, draft.id),
    enabled: !!onPreview && current === 3 && reachable >= 3,
    retry: false,
    staleTime: 60_000,
  });
  const previewInvalid = preview.data?.status === 'invalid';
  const canSubmit = reachable >= 3 && !previewInvalid;

  // ── Focus: in on open, onto each slide's heading, back to the opener on close.
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const root = rootRef.current;
    return () => {
      const active = document.activeElement;
      const lost = !active || active === document.body || !!root?.contains(active);
      if (lost && opener && document.contains(opener)) opener.focus();
    };
  }, []);
  useEffect(() => {
    headingRef.current?.focus({ preventScroll: true });
    const top = rootRef.current?.getBoundingClientRect().top ?? 0;
    if (isDesktop && top < 0) rootRef.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' });
  }, [current, isDesktop]);

  // ── Below md the wizard is a full-screen sheet: lock the page behind it.
  useEffect(() => {
    if (isDesktop) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prev;
    };
  }, [isDesktop]);

  function goTo(index: number) {
    if (index === current || index < 0 || index > WIZARD_STEPS.length - 1) return;
    if (index > reachable) {
      setAttempted(true);
      return;
    }
    setDirection(index > current ? 'next' : 'back');
    setAttempted(false);
    setCurrent(index);
  }

  function submit() {
    if (!canSubmit) {
      setAttempted(true);
      return;
    }
    onSubmit(draftStep);
  }

  function next() {
    if (current === WIZARD_STEPS.length - 1) submit();
    else goTo(current + 1);
  }

  function onKeyDown(e: ReactKeyboardEvent<HTMLDivElement>) {
    if (e.defaultPrevented) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      onCancel();
      return;
    }
    if (e.key !== 'Enter' || e.shiftKey || e.altKey || e.metaKey || e.ctrlKey) return;
    const el = e.target as HTMLElement;
    const tag = el.tagName;
    if (tag === 'BUTTON' || tag === 'A' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    if (el.getAttribute('role') === 'radio') return; // handled by the radio group
    if (tag === 'INPUT' && (el as HTMLInputElement).type === 'search') return;
    e.preventDefault();
    next();
  }

  function setColumns(next: string[]) {
    setDraft((d) => ({ ...d, columns: next }));
  }

  function pickType(type: string) {
    setDraft((d) => {
      if (d.type === type) return d;
      const c = catalogById.get(type);
      const params =
        initial && initial.type === type ? { ...initial.params } : c ? defaultParams(c) : {};
      const fitted = c ? fitParamsToKinds(c, params, kinds) : params;
      return { ...d, type, params: fitted };
    });
  }

  const issue: string | null = (() => {
    if (current === 0 && columnIssue === 'none') return t('wizard.columns.issues.none');
    if (current === 0 && columnIssue === 'targetMixed')
      return t('wizard.columns.issues.targetMixed', { target: ctx.target ?? '' });
    if (current === 1 && (!card || cardBlock)) return t('wizard.transform.pickFirst');
    if (current === 2 && hasParamErrors) return t('wizard.params.fixFirst');
    return null;
  })();
  // "None selected" is the normal empty state; only flag it after a try.
  const showIssue = issue !== null && (attempted || columnIssue === 'targetMixed' || current === 2);

  const title =
    mode === 'edit' && card
      ? t('wizard.editTitle', { index: position + 1, name: stepCard(card).name })
      : t('wizard.addTitle');
  const isLast = current === WIZARD_STEPS.length - 1;
  const primaryLabel = isLast ? (mode === 'edit' ? t('wizard.save') : t('wizard.add')) : t('wizard.next');

  return (
    <div
      ref={rootRef}
      role="dialog"
      aria-modal={isDesktop ? undefined : true}
      aria-labelledby={titleId}
      data-testid="step-wizard"
      onKeyDown={onKeyDown}
      className="flex flex-col bg-white dark:bg-ink-900 max-md:fixed max-md:inset-0 max-md:z-50 md:rounded-[14px] md:border md:border-[#ececef] md:dark:border-ink-800 md:shadow-soft-2"
    >
      <header className="shrink-0 flex items-start justify-between gap-3 border-b border-[#ececef] dark:border-ink-800 px-4 pt-3.5 pb-3 md:px-5">
        <div className="min-w-0">
          <h2 id={titleId} className="text-[15px] font-semibold text-ink-900 dark:text-ink-50 truncate">
            {title}
          </h2>
          <p className="mt-0.5 text-[12px] text-ink-500 dark:text-ink-400 truncate">
            <DraftSummary draft={draft} card={card} />
          </p>
        </div>
        <button
          type="button"
          onClick={onCancel}
          aria-label={t('actions.close', { ns: 'common' })}
          className="h-8 w-8 shrink-0 rounded-[8px] flex items-center justify-center text-ink-500 hover:bg-ink-100 hover:text-ink-900 dark:text-ink-400 dark:hover:bg-ink-800 dark:hover:text-ink-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500"
        >
          <X size={16} aria-hidden />
        </button>
      </header>

      <Progress current={current} reachable={reachable} onGo={goTo} />

      <div className="max-md:flex-1 max-md:min-h-0 max-md:overflow-y-auto overflow-x-clip">
        <div
          key={current}
          className={`px-4 py-4 md:px-5 md:py-5 ${direction === 'next' ? 'wizard-slide-next' : 'wizard-slide-back'}`}
        >
          {current === 0 && (
            <ColumnsSlide
              headingRef={headingRef}
              columns={pickerColumns}
              selected={draft.columns}
              steps={steps}
              stepName={stepName}
              onChange={setColumns}
            />
          )}
          {current === 1 && (
            <TransformSlide
              headingRef={headingRef}
              catalog={catalog}
              kinds={kinds}
              ctx={ctx}
              onTarget={onTarget}
              selected={draft.type}
              onPick={pickType}
              onConfirm={() => goTo(2)}
            />
          )}
          {current === 2 && (
            <ParamsSlide
              headingRef={headingRef}
              card={card}
              params={draft.params}
              errors={errors}
              columns={columns.filter((c) => !c.block).map((c) => c.name)}
              modelIds={modelIds}
              metricIds={metricIds}
              onChange={(params) =>
                setDraft((d) => ({
                  ...d,
                  params,
                  // A setting can narrow the kinds the step takes: drop the
                  // columns it can no longer run on.
                  columns: pruneIncompatible(card, d.columns, columns, params),
                }))
              }
            />
          )}
          {current === 3 && (
            <PreviewSlide
              headingRef={headingRef}
              enabled={!!onPreview}
              loading={preview.isFetching}
              data={preview.data}
              error={preview.error}
              onRetry={() => void preview.refetch()}
            />
          )}
        </div>
      </div>

      <footer className="shrink-0 border-t border-[#ececef] dark:border-ink-800 px-4 py-3 md:px-5 max-md:pb-[calc(0.75rem+env(safe-area-inset-bottom))]">
        <p role="status" aria-live="polite" className="min-h-0 text-[12px] text-danger-600 dark:text-danger-400 empty:hidden mb-2">
          {showIssue ? issue : ''}
        </p>
        <div className="flex items-center justify-between gap-2">
          {current === 0 ? (
            <button type="button" className={buttonClass('ghost')} onClick={onCancel}>
              {t('wizard.cancel')}
            </button>
          ) : (
            <button type="button" className={buttonClass('secondary')} onClick={() => goTo(current - 1)}>
              <ArrowLeft size={14} aria-hidden />
              {t('wizard.back')}
            </button>
          )}
          <div className="flex items-center gap-2">
            <span className="hidden lg:inline text-[11.5px] text-ink-500 dark:text-ink-400">
              {t('wizard.keyboardHint')}
            </span>
            {mode === 'edit' && !isLast && reachable >= 3 && (
              <button type="button" className={buttonClass('secondary')} onClick={submit}>
                {t('wizard.save')}
              </button>
            )}
            <button
              type="button"
              className={buttonClass('primary')}
              onClick={next}
              aria-disabled={(isLast ? !canSubmit : current >= reachable) || undefined}
            >
              {primaryLabel}
              {isLast ? <Check size={14} aria-hidden /> : <ArrowRight size={14} aria-hidden />}
            </button>
          </div>
        </div>
      </footer>
    </div>
  );
}

function DraftSummary({ draft, card }: { draft: Draft; card: StepCard | undefined }) {
  const { t } = useTranslation('studio');
  const { stepCard } = useCatalogLocalizer();
  const parts: string[] = [];
  if (card) parts.push(stepCard(card).name);
  if (draft.columns.length > 0) {
    parts.push(
      draft.columns.length <= 3
        ? draft.columns.join(', ')
        : t('wizard.summaryColumns', { count: draft.columns.length }),
    );
  }
  return parts.length > 0 ? <>{parts.join(' · ')}</> : <>{t('wizard.keyboardHint')}</>;
}

// ─── Progress ────────────────────────────────────────────────────────

function Progress({
  current,
  reachable,
  onGo,
}: {
  current: number;
  reachable: number;
  onGo: (index: number) => void;
}) {
  const { t } = useTranslation('studio');
  const total = WIZARD_STEPS.length;
  return (
    <nav aria-label={t('wizard.progressAria')} className="shrink-0 border-b border-[#ececef] dark:border-ink-800 px-4 py-2.5 md:px-5">
      {/* Phone: a compact "Step n of 4" bar. */}
      <div className="md:hidden">
        <p className="text-[12px] font-medium text-ink-700 dark:text-ink-200">
          {t('wizard.stepOf', { current: current + 1, total })}
          <span className="text-ink-500 dark:text-ink-400"> · {t(`wizard.steps.${WIZARD_STEPS[current]}`)}</span>
        </p>
        <div className="mt-1.5 grid grid-cols-4 gap-1" aria-hidden>
          {WIZARD_STEPS.map((s, i) => (
            <span
              key={s}
              className={`h-1 rounded-full ${i <= current ? 'bg-accent-600' : 'bg-ink-200 dark:bg-ink-700'}`}
            />
          ))}
        </div>
      </div>
      <ol className="hidden md:flex items-center gap-1">
        {WIZARD_STEPS.map((s, i) => {
          const done = i < current;
          const active = i === current;
          const blocked = i > reachable;
          return (
            <li key={s} className="flex items-center gap-1 min-w-0">
              {i > 0 && <span aria-hidden className="h-px w-6 lg:w-10 bg-ink-200 dark:bg-ink-700" />}
              <button
                type="button"
                onClick={() => onGo(i)}
                aria-current={active ? 'step' : undefined}
                aria-disabled={blocked || undefined}
                className={`inline-flex items-center gap-2 rounded-[8px] px-2 py-1 text-[12.5px] font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
                  active
                    ? 'text-accent-700 dark:text-accent-300'
                    : blocked
                      ? 'text-ink-400 dark:text-ink-500 cursor-not-allowed'
                      : 'text-ink-700 hover:bg-ink-100 dark:text-ink-200 dark:hover:bg-ink-800'
                }`}
              >
                <span
                  aria-hidden
                  className={`h-5 w-5 rounded-full flex items-center justify-center text-[11px] ${
                    active
                      ? 'bg-accent-600 text-white'
                      : done
                        ? 'bg-accent-100 text-accent-700 dark:bg-accent-500/20 dark:text-accent-300'
                        : 'bg-ink-100 text-ink-500 dark:bg-ink-800 dark:text-ink-400'
                  }`}
                >
                  {done ? <Check size={12} /> : i + 1}
                </span>
                {t(`wizard.steps.${s}`)}
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

function SlideHeading({
  headingRef,
  title,
  about,
  help,
}: {
  headingRef: RefObject<HTMLHeadingElement>;
  title: string;
  about: string;
  help: string;
}) {
  return (
    <div className="mb-3 flex items-start gap-1.5">
      <h3
        ref={headingRef}
        tabIndex={-1}
        className="text-[14px] font-semibold text-ink-900 dark:text-ink-50 focus:outline-none"
      >
        {title}
      </h3>
      <InfoTooltip label={about} className="mt-0.5">
        {help}
      </InfoTooltip>
    </div>
  );
}

// ─── 1. Columns ──────────────────────────────────────────────────────

function ColumnsSlide({
  headingRef,
  columns,
  selected,
  steps,
  stepName,
  onChange,
}: {
  headingRef: RefObject<HTMLHeadingElement>;
  columns: WizardColumn[];
  selected: string[];
  steps: PipelineSpecStep[];
  stepName: (type: string) => string;
  onChange: (next: string[]) => void;
}) {
  const { t } = useTranslation('studio');
  const uid = useId();
  const [filter, setFilter] = useState('');
  const q = filter.trim().toLowerCase();
  const shown = q ? columns.filter((c) => c.name.toLowerCase().includes(q)) : columns;
  const pickable = columns.filter((c) => !c.block);
  const kindCounts = new Map<string, number>();
  for (const c of pickable) {
    if (c.kind && !c.isTarget) kindCounts.set(c.kind, (kindCounts.get(c.kind) ?? 0) + 1);
  }

  function toggle(name: string) {
    onChange(selected.includes(name) ? selected.filter((c) => c !== name) : [...selected, name]);
  }

  function selectKind(kind: string) {
    const names = pickable.filter((c) => c.kind === kind && !c.isTarget).map((c) => c.name);
    onChange([...new Set([...selected.filter((s) => !names.includes(s)), ...names])]);
  }

  return (
    <section>
      <SlideHeading
        headingRef={headingRef}
        title={t('wizard.columns.heading')}
        about={t('wizard.columns.about')}
        help={t('wizard.columns.help')}
      />
      {columns.length === 0 ? (
        <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('wizard.columns.none')}</p>
      ) : (
        <>
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <label className="relative block sm:w-64">
              <span className="sr-only">{t('wizard.columns.searchAria')}</span>
              <Search size={14} aria-hidden className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-400" />
              <input
                type="search"
                className="input pl-8 text-[13px]"
                placeholder={t('wizard.columns.search')}
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              />
            </label>
            <div className="flex flex-wrap items-center gap-1.5">
              {[...kindCounts.entries()].map(([kind, count]) => (
                <button
                  key={kind}
                  type="button"
                  onClick={() => selectKind(kind)}
                  className="rounded-full border border-[#ececef] px-2.5 py-1 text-[11.5px] font-medium text-ink-700 hover:bg-ink-50 dark:border-ink-700 dark:text-ink-200 dark:hover:bg-ink-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500"
                >
                  {t('wizard.columns.allOfKind', { kind: kindLabel(kind, t), count })}
                </button>
              ))}
              {selected.length > 0 && (
                <button
                  type="button"
                  onClick={() => onChange([])}
                  className="rounded-full px-2.5 py-1 text-[11.5px] font-medium text-ink-500 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500"
                >
                  {t('wizard.columns.clear')}
                </button>
              )}
            </div>
          </div>
          <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400" aria-live="polite">
            {t('wizard.columns.selected', { count: selected.length })}
          </p>
          {shown.length === 0 ? (
            <p className="mt-3 text-[13px] text-ink-500 dark:text-ink-400">{t('wizard.columns.noMatches')}</p>
          ) : (
            <ul className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {shown.map((c, i) => {
                const checked = selected.includes(c.name);
                const inputId = `${uid}-c${i}`;
                const reasonId = `${uid}-r${i}`;
                const reason = c.block ? blockReason(c.block, steps, stepName, t) : null;
                return (
                  <li
                    key={c.name}
                    className={`relative flex items-start gap-2.5 rounded-[9px] border px-3 py-2 transition-colors ${
                      checked
                        ? 'border-accent-500 bg-accent-50/70 dark:border-accent-500 dark:bg-accent-500/10'
                        : 'border-[#ececef] bg-white hover:border-ink-300 dark:border-ink-800 dark:bg-ink-900 dark:hover:border-ink-700'
                    } ${c.block ? 'opacity-60' : ''}`}
                  >
                    <input
                      id={inputId}
                      type="checkbox"
                      className="mt-0.5 h-4 w-4 shrink-0 accent-accent-600"
                      checked={checked}
                      disabled={!!c.block}
                      aria-describedby={reason ? reasonId : undefined}
                      onChange={() => toggle(c.name)}
                    />
                    <label htmlFor={inputId} className={`min-w-0 flex-1 ${c.block ? 'cursor-not-allowed' : 'cursor-pointer'}`}>
                      <span className="block truncate font-mono text-[12.5px] text-ink-900 dark:text-ink-50">{c.name}</span>
                      <span className="mt-1 flex flex-wrap items-center gap-1">
                        <KindBadge kind={c.kind} />
                        {c.isTarget && (
                          <span className="pill-accent text-[10.5px]">{t('wizard.columns.targetBadge')}</span>
                        )}
                        {c.missingPct !== null && c.missingPct > 0 && (
                          <span className="text-[11px] text-warn-700 dark:text-warn-400">
                            {t('wizard.columns.missing', { pct: formatPercent(c.missingPct, 0) })}
                          </span>
                        )}
                      </span>
                      {reason && (
                        <span id={reasonId} className="mt-1 block text-[11.5px] leading-snug text-ink-600 dark:text-ink-300">
                          {reason}
                        </span>
                      )}
                    </label>
                    <InfoTooltip label={t('wizard.columns.aboutColumn', { name: c.name })} className="mt-0.5">
                      <ColumnFacts column={c} />
                    </InfoTooltip>
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

function ColumnFacts({ column }: { column: WizardColumn }) {
  const { t } = useTranslation('studio');
  const sample = column.sample.filter((v) => v !== null).slice(0, 5).map(String);
  return (
    <span className="block space-y-1">
      <span className="block font-mono font-medium">{column.name}</span>
      {column.unique !== null && (
        <span className="block">{t('wizard.columns.unique', { count: column.unique, formatted: formatInteger(column.unique) })}</span>
      )}
      {column.missingPct !== null && (
        <span className="block">{t('wizard.columns.missing', { pct: formatPercent(column.missingPct, 1) })}</span>
      )}
      <span className="block">
        {sample.length > 0 ? t('wizard.columns.sample', { values: sample.join(', ') }) : t('wizard.columns.noSample')}
      </span>
    </span>
  );
}

// ─── 2. Transformation ───────────────────────────────────────────────

function TransformSlide({
  headingRef,
  catalog,
  kinds,
  ctx,
  onTarget,
  selected,
  onPick,
  onConfirm,
}: {
  headingRef: RefObject<HTMLHeadingElement>;
  catalog: StepCard[];
  kinds: Set<string>;
  ctx: WizardContext;
  onTarget: boolean;
  selected: string | null;
  onPick: (type: string) => void;
  onConfirm: () => void;
}) {
  const { t } = useTranslation('studio');
  const { stepCard } = useCatalogLocalizer();
  const [search, setSearch] = useState('');
  const radioRefs = useRef(new Map<string, HTMLButtonElement>());

  const { groups, flat, blocked } = useMemo(() => {
    const q = search.trim().toLowerCase();
    const localized = catalog.map(stepCard);
    const matching = q
      ? localized.filter(
          (c) =>
            c.name.toLowerCase().includes(q) ||
            c.id.toLowerCase().includes(q) ||
            c.description.toLowerCase().includes(q),
        )
      : localized;
    const ok: StepCard[] = [];
    const no: Array<{ card: StepCard; block: StepBlock }> = [];
    for (const c of matching) {
      const b = stepBlockFor(c, kinds, ctx, onTarget);
      if (b) no.push({ card: c, block: b });
      else ok.push(c);
    }
    const byCategory = new Map<string, StepCard[]>();
    for (const c of ok) byCategory.set(c.category, [...(byCategory.get(c.category) ?? []), c]);
    const grouped = [...byCategory.entries()];
    return { groups: grouped, flat: grouped.flatMap(([, cards]) => cards), blocked: no };
  }, [catalog, stepCard, search, kinds, ctx, onTarget]);

  const focusId = flat.some((c) => c.id === selected) ? selected : (flat[0]?.id ?? null);

  function onRadioKey(e: ReactKeyboardEvent<HTMLButtonElement>, id: string) {
    const i = flat.findIndex((c) => c.id === id);
    let to = -1;
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight') to = (i + 1) % flat.length;
    else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') to = (i - 1 + flat.length) % flat.length;
    else if (e.key === 'Home') to = 0;
    else if (e.key === 'End') to = flat.length - 1;
    else if (e.key === 'Enter') {
      e.preventDefault();
      onPick(id);
      onConfirm();
      return;
    }
    if (to < 0) return;
    e.preventDefault();
    const target = flat[to]!;
    onPick(target.id);
    radioRefs.current.get(target.id)?.focus();
  }

  return (
    <section>
      <SlideHeading
        headingRef={headingRef}
        title={t('wizard.transform.heading')}
        about={t('wizard.transform.about')}
        help={t('wizard.transform.help')}
      />
      <label className="relative block sm:w-72">
        <span className="sr-only">{t('wizard.transform.searchAria')}</span>
        <Search size={14} aria-hidden className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-400" />
        <input
          type="search"
          className="input pl-8 text-[13px]"
          placeholder={t('wizard.transform.search')}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </label>

      {flat.length === 0 ? (
        <p className="mt-3 text-[13px] text-ink-500 dark:text-ink-400">{t('wizard.transform.noMatches')}</p>
      ) : (
        <div role="radiogroup" aria-label={t('wizard.transform.listAria')} className="mt-3 space-y-4">
          {groups.map(([category, cards]) => {
            const meta = getCategoryMeta(category);
            const label = categoryLabel(meta, t);
            return (
              <div key={category} role="group" aria-label={label}>
                <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
                  {label}
                </p>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {cards.map((c) => {
                    const checked = c.id === selected;
                    return (
                      <div key={c.id} className="relative">
                        <button
                          ref={(el) => {
                            if (el) radioRefs.current.set(c.id, el);
                            else radioRefs.current.delete(c.id);
                          }}
                          type="button"
                          role="radio"
                          aria-checked={checked}
                          tabIndex={c.id === focusId ? 0 : -1}
                          onClick={() => onPick(c.id)}
                          onDoubleClick={() => {
                            onPick(c.id);
                            onConfirm();
                          }}
                          onKeyDown={(e) => onRadioKey(e, c.id)}
                          className={`flex h-full w-full items-start gap-2.5 rounded-[12px] border px-3 py-2.5 pr-8 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
                            checked
                              ? 'border-accent-500 bg-accent-50/70 ring-1 ring-accent-500 dark:bg-accent-500/10'
                              : 'border-[#ececef] bg-white hover:border-ink-300 dark:border-ink-800 dark:bg-ink-900 dark:hover:border-ink-700'
                          }`}
                        >
                          <span className={`mt-0.5 h-7 w-7 shrink-0 rounded-[8px] flex items-center justify-center ${meta.iconBg} ${meta.iconFg}`}>
                            {meta.icon}
                          </span>
                          <span className="min-w-0">
                            <span className="block text-[13px] font-medium text-ink-900 dark:text-ink-50">{c.name}</span>
                            <span className="mt-0.5 block text-[11.5px] leading-snug text-ink-500 dark:text-ink-400 line-clamp-2">
                              {c.description}
                            </span>
                          </span>
                        </button>
                        <span className="absolute right-2 top-2.5">
                          <InfoTooltip label={t('wizard.transform.aboutStep', { name: c.name })}>
                            <span className="block">{c.description}</span>
                            <span className="mt-1 block font-medium">
                              {t('wizard.transform.worksOn', {
                                kinds: listFormat([...(acceptedKindsAnyParams(c) ?? ['any'])].map((k) => kindLabel(k, t))),
                              })}
                            </span>
                          </InfoTooltip>
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {blocked.length > 0 && (
        <details className="mt-4 rounded-[12px] border border-dashed border-ink-200 dark:border-ink-700 px-3 py-2">
          <summary className="cursor-pointer select-none text-[12.5px] font-medium text-ink-600 dark:text-ink-300">
            {t('wizard.transform.blockedHeading', { count: blocked.length })}
          </summary>
          <ul className="mt-2 space-y-1.5">
            {blocked.map(({ card: c, block }) => (
              <li key={c.id} className="text-[12px] text-ink-600 dark:text-ink-300">
                <span className="font-medium text-ink-800 dark:text-ink-100">{c.name}</span>
                <span className="text-ink-500 dark:text-ink-400"> · {stepBlockReason(block, c, t)}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

// ─── 3. Settings ─────────────────────────────────────────────────────

function ParamsSlide({
  headingRef,
  card,
  params,
  errors,
  columns,
  modelIds,
  metricIds,
  onChange,
}: {
  headingRef: RefObject<HTMLHeadingElement>;
  card: StepCard | undefined;
  params: Record<string, unknown>;
  errors: ReturnType<typeof paramErrors>;
  columns: string[];
  modelIds?: string[];
  metricIds?: string[];
  onChange: (params: Record<string, unknown>) => void;
}) {
  const { t } = useTranslation('studio');
  const uid = useId();
  const localize = useHyperparamLocalizer();
  const schema = useMemo(() => card?.param_schema ?? [], [card]);
  const groups = useMemo(() => {
    const byGroup = new Map<string, StepParameterCard[]>();
    for (const p of schema) byGroup.set(p.group, [...(byGroup.get(p.group) ?? []), p]);
    return [...byGroup.entries()];
  }, [schema]);

  return (
    <section>
      <SlideHeading
        headingRef={headingRef}
        title={t('wizard.params.heading')}
        about={t('wizard.params.about')}
        help={t('wizard.params.help')}
      />
      {schema.length === 0 ? (
        <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('wizard.params.none')}</p>
      ) : (
        <>
          <div className="space-y-5">
            {groups.map(([group, ps]) => (
              <fieldset key={group || '_'} className="space-y-4">
                {group && (
                  <legend className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
                    {group}
                  </legend>
                )}
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  {ps.map((p) => {
                    const id = `${uid}-${p.name}`;
                    const errId = `${id}-err`;
                    const err = errors[p.name];
                    const desc = card ? localize(p, stepParamKey(card.id, p.name)).description : p.description;
                    const def = formatDefault(p);
                    return (
                      <div key={p.name} className={p.kind === 'columns' || p.kind === 'list' ? 'md:col-span-2' : ''}>
                        <div className="mb-1 flex items-center gap-1.5">
                          <label htmlFor={p.kind === 'columns' ? undefined : id} className="font-mono text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
                            {p.name}
                          </label>
                          {p.required && (
                            <span className="text-danger-500" aria-label={t('wizard.params.requiredAria')}>
                              *
                            </span>
                          )}
                          <InfoTooltip label={t('wizard.params.aboutParam', { name: p.name })}>
                            <span className="block">{desc || t('wizard.params.noDescription')}</span>
                            <span className="mt-1 block font-medium">
                              {def !== null ? t('wizard.params.default', { value: def }) : t('wizard.params.noDefault')}
                            </span>
                          </InfoTooltip>
                        </div>
                        <StepParamInput
                          id={id}
                          param={p}
                          value={p.name in params ? params[p.name] : (p.default ?? null)}
                          onChange={(v) => onChange({ ...params, [p.name]: v })}
                          columns={columns}
                          modelIds={modelIds}
                          metricIds={metricIds}
                          invalid={!!err}
                          describedBy={err ? errId : undefined}
                        />
                        {err && (
                          <p id={errId} className="mt-1 flex items-center gap-1 text-[11.5px] text-danger-600 dark:text-danger-400">
                            <CircleAlert size={12} aria-hidden />
                            {t(`wizard.params.errors.${err.key}`, err.values ?? {})}
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              </fieldset>
            ))}
          </div>
          <button
            type="button"
            onClick={() => card && onChange(defaultParams(card))}
            className={`${buttonClass('ghost')} mt-4`}
          >
            <RotateCcw size={13} aria-hidden />
            {t('wizard.params.reset')}
          </button>
        </>
      )}
    </section>
  );
}

// ─── 4. Preview ──────────────────────────────────────────────────────

function PreviewSlide({
  headingRef,
  enabled,
  loading,
  data,
  error,
  onRetry,
}: {
  headingRef: RefObject<HTMLHeadingElement>;
  enabled: boolean;
  loading: boolean;
  data: PipelineStepPreviewResponse | undefined;
  error: unknown;
  onRetry: () => void;
}) {
  const { t } = useTranslation('studio');
  let body: ReactNode;
  if (!enabled || data?.status === 'unavailable') {
    body = <Note tone="info">{t('wizard.preview.unavailable')}</Note>;
  } else if (loading && !data) {
    body = (
      <p className="flex items-center gap-2 text-[13px] text-ink-600 dark:text-ink-300" role="status">
        <Loader2 size={14} className="animate-spin" aria-hidden />
        {t('wizard.preview.loading')}
      </p>
    );
  } else if (error && statusOf(error) === 404) {
    // An API older than the preview endpoint: say so instead of an error.
    body = <Note tone="info">{t('wizard.preview.unsupported')}</Note>;
  } else if (error) {
    body = (
      <Note tone="warn">
        {t('wizard.preview.failed')} {errorMessage(error)}
        <button type="button" onClick={onRetry} className="ml-2 font-medium underline underline-offset-2">
          {t('wizard.preview.retry')}
        </button>
      </Note>
    );
  } else if (data?.status === 'invalid') {
    body = (
      <Note tone="danger">
        <span className="font-medium">{t('wizard.preview.invalid')}</span> {data.error?.message}
      </Note>
    );
  } else if (data) {
    const changed = data.added_columns.length > 0 || data.removed_columns.length > 0;
    body = (
      <div className="space-y-4">
        <p className="text-[12px] text-ink-500 dark:text-ink-400">
          {t('wizard.preview.sampleRows', { count: data.sample_rows, formatted: formatInteger(data.sample_rows) })}
        </p>
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          <SampleTable label={t('wizard.preview.before')} sample={data.before} />
          <SampleTable label={t('wizard.preview.after')} sample={data.after} highlight={data.added_columns} />
        </div>
        {changed ? (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <ColumnChips
              title={t('wizard.preview.newColumns', { count: data.added_columns.length })}
              items={data.added_columns}
              tone="added"
            />
            <ColumnChips
              title={t('wizard.preview.removedColumns', { count: data.removed_columns.length })}
              items={data.removed_columns}
              tone="removed"
            />
          </div>
        ) : (
          <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{t('wizard.preview.noColumnChange')}</p>
        )}
      </div>
    );
  }
  return (
    <section aria-busy={loading || undefined}>
      <SlideHeading
        headingRef={headingRef}
        title={t('wizard.preview.heading')}
        about={t('wizard.preview.about')}
        help={t('wizard.preview.help')}
      />
      {body}
    </section>
  );
}

function statusOf(err: unknown): number | undefined {
  return (err as { response?: { status?: number } } | null)?.response?.status;
}

function Note({ tone, children }: { tone: 'info' | 'warn' | 'danger'; children: ReactNode }) {
  const cls = {
    info: 'border-accent-200 bg-accent-50/60 text-ink-700 dark:border-accent-900 dark:bg-accent-950/30 dark:text-ink-200',
    warn: 'border-warn-200 bg-warn-50 text-warn-800 dark:border-warn-500/30 dark:bg-warn-500/10 dark:text-warn-300',
    danger: 'border-danger-200 bg-danger-50 text-danger-700 dark:border-danger-500/30 dark:bg-danger-500/10 dark:text-danger-300',
  }[tone];
  const Icon = tone === 'info' ? Info : CircleAlert;
  return (
    <div role={tone === 'danger' ? 'alert' : undefined} className={`flex items-start gap-2 rounded-[9px] border px-3 py-2 text-[12.5px] ${cls}`}>
      <Icon size={14} className="mt-0.5 shrink-0" aria-hidden />
      <p className="min-w-0 break-words">{children}</p>
    </div>
  );
}

function formatCell(v: unknown, empty: string): ReactNode {
  if (v === null || v === undefined) return <span className="italic text-ink-400 dark:text-ink-500">{empty}</span>;
  if (typeof v === 'number') return formatDecimal(v, 4);
  if (typeof v === 'boolean') return String(v);
  return String(v);
}

function SampleTable({
  label,
  sample,
  highlight = [],
}: {
  label: string;
  sample: PipelineStepPreviewResponse['before'];
  highlight?: string[];
}) {
  const { t } = useTranslation('studio');
  return (
    <figure className="min-w-0 rounded-[12px] border border-[#ececef] dark:border-ink-800">
      <figcaption className="border-b border-[#ececef] dark:border-ink-800 px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
        {label}
      </figcaption>
      {sample.columns.length === 0 || sample.rows.length === 0 ? (
        <p className="px-3 py-3 text-[12px] text-ink-500 dark:text-ink-400">{t('wizard.preview.empty')}</p>
      ) : (
        // Horizontal overflow only: a vertical wheel still scrolls the page.
        <div className="overflow-x-auto">
          <table className="w-full text-[12px] tabular-nums" aria-label={t('wizard.preview.tableAria', { label })}>
            <thead>
              <tr>
                {sample.columns.map((c) => (
                  <th
                    key={c}
                    scope="col"
                    className={`whitespace-nowrap px-3 py-1.5 text-left font-mono font-medium ${
                      highlight.includes(c) ? 'text-success-700 dark:text-success-400' : 'text-ink-700 dark:text-ink-200'
                    }`}
                  >
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-100 dark:divide-ink-800">
              {sample.rows.map((row, i) => (
                <tr key={i}>
                  {row.map((v, j) => (
                    <td key={j} className="whitespace-nowrap px-3 py-1.5 font-mono text-ink-800 dark:text-ink-100">
                      {formatCell(v, t('wizard.preview.nullValue'))}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </figure>
  );
}

function ColumnChips({ title, items, tone }: { title: string; items: string[]; tone: 'added' | 'removed' }) {
  const cls =
    tone === 'added'
      ? 'bg-success-50 text-success-700 dark:bg-success-500/15 dark:text-success-400'
      : 'bg-ink-100 text-ink-600 line-through dark:bg-ink-800 dark:text-ink-300';
  return (
    <div>
      <p className="mb-1 text-[12px] font-medium text-ink-700 dark:text-ink-200">{title}</p>
      <ul className="flex flex-wrap gap-1">
        {items.map((c) => (
          <li key={c} className={`rounded-[6px] px-1.5 py-0.5 font-mono text-[11px] ${cls}`}>
            {c}
          </li>
        ))}
      </ul>
    </div>
  );
}
